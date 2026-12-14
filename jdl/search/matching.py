"""Comparison only; never modify source values."""
import unicodedata
from .models import SearchError

def normalized(value):
    return unicodedata.normalize('NFC', unicodedata.normalize('NFC', value).casefold())

def matches(value, term, mode):
    if term is None:
        return True
    if not isinstance(value, str):
        return False
    a, b = normalized(value), normalized(term)
    return a == b if mode == 'exact' else b in a

def terms(values):
    if isinstance(values, str):
        raise SearchError('Expected a sequence of strings')
    result = tuple(values)
    if any(not isinstance(v, str) or not v.strip() for v in result):
        raise SearchError('Expected nonempty strings')
    return result

def personnel_matches(row, name, role, mode):
    groups = [(row, 'name', row.get('names', [])),
              (row, 'alternative_name', row.get('alternative_names', []))]
    groups += [(p, 'participant', [p['name']]) for p in row.get('participants', [])]
    groups += [(p, 'component', p['names']) for p in row.get('components', [])]
    result = []
    for group, kind, names in groups:
        roles = group.get('roles', [])
        if role is not None and not any(matches(r.get(k), role, mode) for r in roles for k in ('role', 'category')):
            continue
        for value in names or [None]:
            if matches(value, name, mode) or (value is not None and kind != 'alternative_name'
                    and any(a.get('name') == value and matches(a.get('alias'), name, mode)
                            for a in group.get('person_aliases', []))):
                result.append(dict(kind=kind, name=value, roles=roles, evidence=group))
    return result

def release_matches(row, label, catalog, mode):
    numbers = row.get('catalog_numbers', [])
    return [dict(label=n.get('label', row.get('label')), catalog_number_raw=n.get('catalog_number_raw'))
            for n in numbers or [{}]
            if matches(n.get('label', row.get('label')), label, mode)
            and matches(n.get('catalog_number_raw'), catalog, mode)]
