"""G-4 review and unlinked occurrences; preserve source order and full evidence."""
import copy
import hashlib
from . import reverse_index as reverse, integrated
from .. import session_recording as base, personnel
from ..release import catalog, links, special
from ...serialization import check
from ...references import SnapshotScope
from ...errors import CommonJSONError

RL='generated/review-required-links'
RR='generated/review-required-recordings'
UL='generated/unlinked-special-releases'
SCOPE=reverse.SCOPE+(RL,RR,UL)
KINDS=('review_required_link','review_required_recording_link')


def expected(numbered, specials, recordings, releases):
    targets={catalog.coords(t,catalog.LKEY) for x in specials for t in x['link_candidates']}
    return {RL:[x for x in numbered+specials if x['review_required']],
            RR:[x for x in recordings if x['release_link_summary']['review_link_count']>0],
            UL:[x for x in releases if catalog.coords(x,catalog.LKEY) not in targets]}


def encode(rows, make_id):
    wrappers=[]; recs={}; rels={}
    for pos,x in enumerate(rows[RL]):
        k=integrated.link_key(x)
        wrappers.append(dict(record_kind=KINDS[0],origin=dict(dataset=RL,positions=[pos]),recording_release_link_id=make_id('recording_release_link',*k),review_required_link=copy.deepcopy(x)))
    for pos,x in enumerate(rows[RR]):
        rid=make_id('recording',*catalog.coords(x,catalog.RKEY[:4]))
        if rid in recs: raise CommonJSONError('Duplicate review recording')
        recs[rid]=dict(copy.deepcopy({k:v for k,v in x.items() if k!='release_references'}),origin=dict(dataset=RR,positions=[pos]))
        # All links in the selected recording, not just its review links.
        for j,ref in enumerate(x['release_references']):
            for n,link in enumerate(ref['release_links']):
                wrappers.append(dict(record_kind=KINDS[1],origin=dict(dataset=RR,positions=[pos,j,n]),recording_release_link_id=make_id('recording_release_link',*integrated.link_key(link)),review_required_recording_link=copy.deepcopy(link)))
    for pos,x in enumerate(rows[UL]):
        rid=make_id('release_identifier',*catalog.coords(x,catalog.LKEY))
        if rid in rels: raise CommonJSONError('Duplicate unlinked release')
        rels[rid]=dict(copy.deepcopy(x),origin=dict(dataset=UL,positions=[pos]))
    return wrappers,recs,rels


def attach(out, rows, evidence, scope):
    check(rows,evidence,'review and unlinked source selection')
    c=personnel.Coordinates(out, scope)
    wrappers,recs,rels=encode(rows,c.id)
    out['recording_release_links'].extend(wrappers)
    for collection,field,values,key in [('recordings','review_required_recording',recs,'recording_id'),('release_identifiers','unlinked_special_release',rels,'release_identifier_id')]:
        parents=base.index(out[collection],lambda x:x[key])
        for rid,value in values.items():
            if field in parents[rid]: raise CommonJSONError('Reserved review field already present')
            parents[rid][field]=value


def reconstruct_review(out, evidence, scope):
    c=personnel.Coordinates(out, scope)
    wrappers=[x for x in out['recording_release_links'] if x['record_kind'] in KINDS]
    recs={x['recording_id']:x['review_required_recording'] for x in out['recordings'] if 'review_required_recording' in x}
    rels={x['release_identifier_id']:x['unlinked_special_release'] for x in out['release_identifiers'] if 'unlinked_special_release' in x}
    # Rebuild full review recordings from independently reconstructed integrated references.
    parents=base.index(evidence[RR],lambda x:c.id('recording',*catalog.coords(x,catalog.RKEY[:4])))
    rows={RL:[copy.deepcopy(x[KINDS[0]]) for x in wrappers if x['record_kind']==KINDS[0]],RR:[],UL:[]}
    for rid,x in sorted(recs.items(),key=lambda pair:pair[1]['origin']['positions']):
        row=copy.deepcopy(x); row.pop('origin'); row['release_references']=copy.deepcopy(parents[rid]['release_references']); rows[RR].append(row)
    for x in sorted(rels.values(),key=lambda x:x['origin']['positions']):
        row=copy.deepcopy(x); row.pop('origin'); rows[UL].append(row)
    check(rows,evidence,'review reconstruction versus source selection')
    check([wrappers,recs,rels],list(encode(rows,c.id)),'review occurrences and IDs')
    return rows


def strip(out):
    return dict(out, recordings=[{k:v for k,v in x.items() if k!='review_required_recording'} for x in out['recordings']],release_identifiers=[{k:v for k,v in x.items() if k!='unlinked_special_release'} for x in out['release_identifiers']])



def selection(data):
    return expected(data[links.NUMBERED], data[links.SPECIAL], data[integrated.DATASET], data[special.SPECIAL]['release'])


def reconstruct(out, scope):
    result = reverse.reconstruct(strip(out), scope)
    result.update(reconstruct_review(out, selection(result), scope))
    return result


def convert(data, recording_results, schema, raw, key, name):
    scope = SnapshotScope(key, hashlib.sha256(raw).hexdigest())
    out = reverse.convert({k:data[k] for k in reverse.SCOPE}, recording_results, schema, raw, key, name)
    attach(out, {k:data[k] for k in (RL, RR, UL)}, selection(data), scope)
    out['manifest']['dataset_scope'] = list(SCOPE)
    out['quality']['collection_counts'] = {k:len(v) for k,v in out.items() if isinstance(v,list)}
    check(data, reconstruct(out, scope), 'review source consistency')
    return out
