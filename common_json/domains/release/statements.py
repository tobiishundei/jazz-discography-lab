"""Release statement and identifier conversion for one snapshot."""
import copy
import hashlib
from .. import personnel, session_recording as base
from ...references import SnapshotScope
from ...serialization import check
from ...errors import CommonJSONError

SCOPE = personnel.SCOPE + ('release_lines', 'parsed_release_lines', 'release_identifiers')
RAW_FIELDS = ('body_raw', 'html_raw', 'italic_texts', 'line_number', 'marker', 'tags', 'text_raw')


def line_key(row):
    return tuple(row[k] for k in ('source_id', 'block_number', 'line_number'))


def convert(data, schema, raw, key, name):
    scope = SnapshotScope(key, hashlib.sha256(raw).hexdigest())
    out = personnel.convert({k: data[k] for k in personnel.SCOPE}, schema, raw, key, name)
    c = personnel.Coordinates(out, scope)
    lines = base.index(data['release_lines'], line_key)
    parsed = base.index(data['parsed_release_lines'], line_key)
    check([list(k) for k in lines], [list(k) for k in parsed], 'release line identity and order')
    statements = {}
    for coords, original in lines.items():
        s, b, n = coords
        x = copy.deepcopy(parsed[coords])
        check(original, {k: x[k] for k in original}, 'shared release fields')
        si, bi = c.session(s), c.block(s, b)
        check({k: x[k] for k in base.context(c.s[si])}, base.context(c.s[si]), 'release context')
        for k in ('source_id', 'block_number', 'section', 'session_title'):
            x.pop(k)
        i = c.id('release_statement', s, b, n)
        x.update(session_id=si, metadata_block_id=bi, release_statement_id=i)
        statements[i] = x
        out['release_statements'].append(x)
    seen = set()
    for original in data['release_identifiers']:
        x = copy.deepcopy(original)
        s, b, n = (x.pop(k) for k in ('source_id', 'block_number', 'line_number'))
        si, bi = c.session(s), c.block(s, b)
        st = c.id('release_statement', s, b, n)
        statements[st]
        i = c.id('release_identifier', s, b, n, x['part_number'])
        if i in seen:
            raise CommonJSONError('Duplicate release identifier: ' + i)
        seen.add(i)
        x.update(session_id=si, metadata_block_id=bi, release_statement_id=st, release_identifier_id=i)
        for j, number in enumerate(x['catalog_numbers'], 1):
            if 'release_catalog_number_id' in number:
                raise CommonJSONError('Reserved catalog ID already present')
            number['release_catalog_number_id'] = c.id('release_catalog_number', s, b, n, x['part_number'], j)
        out['release_identifiers'].append(x)
    out['manifest']['dataset_scope'] = list(SCOPE)
    out['quality']['collection_counts'] = {k: len(v) for k, v in out.items() if isinstance(v, list)}
    check(data, reconstruct(out, scope), "release source consistency")
    return out


def reconstruct(out, scope):
    result = personnel.reconstruct(out, scope)
    c = personnel.Coordinates(out, scope)
    statements = base.index(out['release_statements'], lambda x: x['release_statement_id'])
    result.update(release_lines=[], parsed_release_lines=[], release_identifiers=[])
    for i, row in statements.items():
        x = copy.deepcopy(row)
        x.pop('release_statement_id')
        si = x.pop('session_id')
        b = c.blocknum(x.pop('metadata_block_id'), si)
        s = c.source(si)
        check(i, c.id('release_statement', s, b, x['line_number']), 'statement ID')
        x.update(base.context(c.s[si]), block_number=b)
        result['parsed_release_lines'].append(x)
        result['release_lines'].append({k: copy.deepcopy(x[k]) for k in (*RAW_FIELDS, 'source_id', 'block_number', 'section', 'session_title')})
    for i, row in base.index(out['release_identifiers'], lambda x: x['release_identifier_id']).items():
        x = copy.deepcopy(row)
        x.pop('release_identifier_id')
        st = statements[x.pop('release_statement_id')]
        si, bi = x.pop('session_id'), x.pop('metadata_block_id')
        check([si, bi], [st['session_id'], st['metadata_block_id']], 'identifier parent')
        s, b, n = c.source(si), c.blocknum(bi, si), st['line_number']
        check(i, c.id('release_identifier', s, b, n, x['part_number']), 'identifier ID')
        for j, number in enumerate(x['catalog_numbers'], 1):
            check(number.pop('release_catalog_number_id'), c.id('release_catalog_number', s, b, n, x['part_number'], j), 'catalog ID')
        x.update(source_id=s, block_number=b, line_number=n)
        result['release_identifiers'].append(x)
    return result
