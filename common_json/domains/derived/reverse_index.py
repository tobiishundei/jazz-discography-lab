"""G-4 reverse-index occurrences, with independent forward-link reconciliation."""
import copy
from collections import defaultdict
import hashlib
from . import integrated
from .. import personnel, session_recording as base
from ..release import catalog
from ...serialization import check
from ...references import SnapshotScope
from ...errors import CommonJSONError

DATASET = 'generated/release-reverse-index'
KIND = 'reverse_index'
SCOPE = integrated.SCOPE + (DATASET,)


def expected_index(recordings):
    groups = defaultdict(list)
    for recording in recordings:
        for ref in recording['release_references']:
            for link in ref['release_links']:
                for target in link['link_candidates']:
                    numbered = 'number_index' in target
                    key = ('numbered' if numbered else 'special', *catalog.coords(target, catalog.LKEY))
                    if numbered:
                        key += (target['number_index'],)
                    groups[key].append(dict(recording_identity=list(catalog.coords(link, catalog.RKEY[:4])),
                        reference_number=link['reference_number'], number_index=link.get('number_index'),
                        **{k:link[k] for k in ('link_status','source_link_adopted','review_required')}))
    return [dict(identity_kind=k[0], release_identity=list(k[1:]), recording_links=v,
                 recording_link_count=len(v)) for k,v in sorted(groups.items())]


def encode(rows, recordings, make_id, numbered_targets, special_targets):
    check(rows, expected_index(recordings), 'reverse index versus forward links')
    result = []
    for pos, row in enumerate(rows):
        x = copy.deepcopy(row)
        kind = x['identity_kind']; key = tuple(x['release_identity'])
        if kind == 'numbered' and key in numbered_targets:
            target_id = make_id('release_catalog_number', *key)
        elif kind == 'special' and key in special_targets:
            target_id = make_id('release_identifier', *key)
        else:
            raise CommonJSONError('Unknown reverse target')
        x['target_id'] = target_id
        for link in x['recording_links']:
            rk = tuple(link['recording_identity']); n = link['number_index']
            lk = ('special' if n is None else 'numbered', *rk, link['reference_number'])
            if n is not None: lk += (n,)
            link['recording_id'] = make_id('recording', *rk)
            link['recording_release_link_id'] = make_id('recording_release_link', *lk)
        result.append(dict(record_kind=KIND, origin=dict(dataset=DATASET, positions=[pos]), reverse_index=x))
    return result


def targets(out, scope):
    numbered = {catalog.coords(x,catalog.LKEY)+(x['number_index'],) for x in catalog.release_entries(out, scope)}
    c = personnel.Coordinates(out, scope)
    statements = base.index(out['release_statements'], lambda x:x['release_statement_id'])
    specials = set()
    for x in out['release_identifiers']:
        if not x['catalog_numbers']:
            si=x['session_id']; b=c.blocknum(x['metadata_block_id'],si)
            specials.add((c.source(si),b,statements[x['release_statement_id']]['line_number'],x['part_number']))
    return numbered,specials


def attach(out, rows, scope):
    c=personnel.Coordinates(out, scope)
    out['recording_release_links'].extend(encode(rows,integrated.reconstruct_integrated(out, scope),c.id,*targets(out, scope)))


def decode(selected, recordings, make_id, numbered, specials):
    rows=[]
    for wrapper in selected:
        x=copy.deepcopy(wrapper[KIND]); x.pop('target_id')
        for link in x['recording_links']:
            link.pop('recording_id'); link.pop('recording_release_link_id')
        rows.append(x)
    check(selected,encode(rows,recordings,make_id,numbered,specials),'reverse IDs and origin')
    return rows


def reconstruct_reverse(out, scope):
    c=personnel.Coordinates(out, scope)
    selected=[x for x in out['recording_release_links'] if x['record_kind']==KIND]
    return decode(selected,integrated.reconstruct_integrated(out, scope),c.id,*targets(out, scope))



def reconstruct(out, scope):
    result = integrated.reconstruct(out, scope)
    result[DATASET] = reconstruct_reverse(out, scope)
    return result


def convert(data, recording_results, schema, raw, key, name):
    scope = SnapshotScope(key, hashlib.sha256(raw).hexdigest())
    out = integrated.convert({k:data[k] for k in integrated.SCOPE}, recording_results, schema, raw, key, name)
    attach(out, data[DATASET], scope)
    out['manifest']['dataset_scope'] = list(SCOPE)
    out['quality']['collection_counts'] = {k:len(v) for k,v in out.items() if isinstance(v,list)}
    check(data, reconstruct(out, scope), 'reverse index source consistency')
    return out
