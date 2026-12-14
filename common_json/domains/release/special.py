"""Preserve numberless reference occurrences without inventing catalog IDs."""
import copy
import hashlib
from . import catalog
from .. import personnel, session_recording as base
from ...references import SnapshotScope
from ...serialization import check

SPECIAL = 'generated/special-references'
SCOPE = catalog.SCOPE + (SPECIAL,)


def reconstruct(out, scope):
    result = catalog.reconstruct(out, scope)
    c = personnel.Coordinates(out, scope)
    recording = []
    for row in out['recording_release_references']:
        if row['catalog_numbers']:
            continue
        x = copy.deepcopy(row)
        si = x.pop('session_id')
        ti = x.pop('recording_table_id')
        ri = x.pop('recording_id')
        table, parent = c.t[ti], c.r[ri]
        check(table['session_id'], si, 'special table session')
        check(parent['recording_table_id'], ti, 'special recording parent')
        k = (c.source(si), table['block_number'], table['table_number'],
             parent['row_number'], x['reference_number'])
        check(x.pop('recording_release_reference_id'),
              c.id('recording_release_reference', *k), 'special reference ID')
        check(x.pop('catalog_entries'), [], 'special catalog entries')
        check(x['catalog_count'], 0, 'special catalog count')
        x.update(zip(catalog.RKEY, k))
        recording.append(x)
    releases = []
    for row in result['release_identifiers']:
        if not row['catalog_numbers']:
            check(row['catalog_count'], 0, 'special release catalog count')
            releases.append(copy.deepcopy(row))
    base.index(recording, lambda x: catalog.coords(x, catalog.RKEY))
    base.index(releases, lambda x: catalog.coords(x, catalog.LKEY))
    result[SPECIAL] = {'recording': recording, 'release': releases}
    return result


def convert(data, recording_results, schema, raw, key, name):
    scope = SnapshotScope(key, hashlib.sha256(raw).hexdigest())
    out = catalog.convert({k: data[k] for k in catalog.SCOPE},
                          recording_results, schema, raw, key, name)
    out['manifest']['dataset_scope'] = list(SCOPE)
    check(data, reconstruct(out, scope), 'special reference source consistency')
    return out
