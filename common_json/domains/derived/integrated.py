"""Reversible integrated recording occurrences."""
import copy
import hashlib
from .. import personnel, session_recording as base
from ..release import catalog, candidates as candidate, links
from ...serialization import check
from ...references import SnapshotScope
from ...errors import CommonJSONError

DATASET = 'generated/integrated-recordings'
KIND = 'integrated_link_result'
SCOPE = links.SCOPE + (DATASET,)
FIELDS = ('release_field_status', 'release_parse_status', 'release_reference_count',
          'resolved_reference_count', 'unresolved_reference_count', 'release_parse_reason')


def original_reference(out, row, c):
    x = copy.deepcopy(row)
    si, ti, ri = (x.pop(k) for k in ('session_id', 'recording_table_id', 'recording_id'))
    t, r = c.t[ti], c.r[ri]
    check(t['session_id'], si, 'reference table session')
    check(r['recording_table_id'], ti, 'reference recording parent')
    k = (c.source(si), t['block_number'], t['table_number'], r['row_number'], x['reference_number'])
    check(x.pop('recording_release_reference_id'), c.id('recording_release_reference', *k), 'reference ID')
    x.pop('catalog_entries')
    x.pop('reference_label', None)
    x.pop('release_link_summary', None)
    x.update(zip(catalog.RKEY, k))
    return x


def summarize(rows):
    return dict(link_count=len(rows), adopted_link_count=sum(x['source_link_adopted'] for x in rows),
                review_link_count=sum(x['review_required'] for x in rows),
                candidate_count=sum(x['link_candidate_count'] for x in rows),
                adopted_candidate_count=sum(x['adopted_candidate_count'] for x in rows),
                status_only_count=sum(x['link_status'] in ('release_status_only', 'recording_status_only') for x in rows))


def link_key(x):
    return ('numbered', *catalog.coords(x, candidate.RK)) if 'number_index' in x else ('special', *catalog.coords(x, catalog.RKEY))


def attach(out, rows, original, numbered, specials, scope):
    c = personnel.Coordinates(out, scope)
    originals = base.index(original, lambda x: catalog.coords(x, catalog.RKEY[:4]))
    refs = base.index(out['recording_release_references'], lambda x: x['recording_release_reference_id'])
    evidence = base.index(numbered + specials, link_key)
    used = set()
    check([list(k) for k in originals], [list(catalog.coords(x, catalog.RKEY[:4])) for x in rows], 'integrated order')
    for i, row in enumerate(rows):
        k = catalog.coords(row, catalog.RKEY[:4]); ri = c.id('recording', *k)
        parent = c.r[ri]; old = originals[k]
        stripped = copy.deepcopy(row)
        stripped.pop('release_integration_version'); stripped.pop('release_link_summary')
        all_links = []
        for j, ref in enumerate(row['release_references']):
            plain = stripped['release_references'][j]
            plain.pop('release_links'); plain.pop('release_link_summary')
            rk = catalog.coords(ref, catalog.RKEY)
            check(list(rk[:4]), list(k), 'integrated reference parent')
            target = refs[c.id('recording_release_reference', *rk)]
            check(original_reference(out, target, c), plain, 'full reference evidence')
            check(ref['release_link_summary'], summarize(ref['release_links']), 'reference summary')
            target['release_link_summary'] = copy.deepcopy(ref['release_link_summary'])
            for n, link in enumerate(ref['release_links']):
                lk = link_key(link)
                check(list(lk[1:6]), list(rk), 'integrated link parent')
                if lk in used: raise CommonJSONError('Repeated integrated link')
                used.add(lk)
                check(evidence[lk], link, 'integrated link evidence')
                out['recording_release_links'].append(dict(record_kind=KIND,
                    recording_release_link_id=c.id('recording_release_link', *lk),
                    origin=dict(dataset=DATASET, positions=[i,j,n]),
                    integrated_link_result=copy.deepcopy(link)))
                all_links.append(link)
        check(stripped, old, 'original recording')
        check(row['release_link_summary'], summarize(all_links), 'recording summary')
        for field in (*FIELDS, 'release_integration_version', 'release_link_summary'):
            if field in row: parent[field] = copy.deepcopy(row[field])
    check(sorted(map(list, used)), sorted(map(list, evidence)), 'integrated link coverage')


def reconstruct_integrated(out, scope):
    c = personnel.Coordinates(out, scope)
    groups = {}
    for ref in out['recording_release_references']:
        groups.setdefault(ref['recording_id'], []).append(ref)
    occurrences = base.index([x for x in out['recording_release_links'] if x['record_kind']==KIND], lambda x: tuple(x['origin']['positions']))
    result = []
    for i, r in enumerate(out['recordings']):
        t = c.t[r['recording_table_id']]
        x = dict(**base.context(c.s[r['session_id']]), block_number=t['block_number'], table_number=t['table_number'])
        x.update({k:copy.deepcopy(r[k]) for k in ('row_number','matrix_raw','title_raw','releases_raw', *FIELDS,'release_integration_version','release_link_summary') if k in r})
        x['release_references'] = []
        for j, ref in enumerate(groups.pop(r['recording_id'], [])):
            v = original_reference(out, ref, c)
            v['release_link_summary'] = copy.deepcopy(ref['release_link_summary'])
            v['release_links'] = []
            for n in range(v['release_link_summary']['link_count']):
                row = occurrences.pop((i,j,n))
                link = copy.deepcopy(row[KIND]); lk = link_key(link)
                check(row['origin']['dataset'], DATASET, 'integrated origin')
                check(row['recording_release_link_id'], c.id('recording_release_link', *lk), 'integrated link ID')
                check(list(lk[1:6]), list(catalog.coords(v,catalog.RKEY)), 'integrated parent')
                v['release_links'].append(link)
            check(v['release_link_summary'], summarize(v['release_links']), 'reference summary')
            x['release_references'].append(v)
        check(x['release_link_summary'], summarize([l for v in x['release_references'] for l in v['release_links']]), 'recording summary')
        result.append(x)
    if groups or occurrences: raise CommonJSONError('Unconsumed integrated occurrences')
    return result



def reconstruct(out, scope):
    lower = dict(out, recording_release_references=[
        {k:v for k,v in r.items() if k != 'release_link_summary'}
        for r in out['recording_release_references']])
    result = links.reconstruct(lower, scope)
    result[DATASET] = reconstruct_integrated(out, scope)
    return result


def convert(data, recording_results, schema, raw, key, name):
    scope = SnapshotScope(key, hashlib.sha256(raw).hexdigest())
    out = links.convert({k:data[k] for k in links.SCOPE}, recording_results, schema, raw, key, name)
    attach(out, data[DATASET], recording_results, data[links.NUMBERED], data[links.SPECIAL], scope)
    out['manifest']['dataset_scope'] = list(SCOPE)
    out['quality']['collection_counts'] = {k:len(v) for k,v in out.items() if isinstance(v,list)}
    check(data, reconstruct(out, scope), 'integrated source consistency')
    return out
