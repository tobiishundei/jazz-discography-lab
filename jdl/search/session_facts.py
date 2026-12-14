import re
from datetime import date
from functools import lru_cache
from .date_facts import DateFact, parse_date, date_sort_key, structured_date_match
from .matching import matches

_MONTHS = {name: index for index, name in enumerate(
    ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"), 1
)}
_DATE_SUFFIX = re.compile(r"(?:(?P<place>.+),\s+)?(?P<month>" + "|".join(_MONTHS) + r") (?P<day>[0-9]{1,2}), (?P<year>[0-9]{4})")


def legacy_session_date_place(raw):
    """Stage 8-B merge eligibility; intentionally frozen."""
    if not raw:
        return "記述なし", "記述なし"
    match = _DATE_SUFFIX.fullmatch(raw.strip())
    if match:
        place = match.group("place") or "記述なし"
        # Do not normalize a potentially qualified or multi-date statement.
        if not re.search(r"[?~]|\b(?:circa|ca\.|possibly|probably|or|before|after)\b|\b[0-9]{4}\b|\b(?:" + "|".join(_MONTHS) + r")\b", place, re.IGNORECASE):
            try:
                return date(int(match.group("year")), _MONTHS[match.group("month")], int(match.group("day"))).isoformat(), place
            except ValueError:
                pass
    return "未分離（原表記）", raw


MISSING = '記述なし'
UNSEPARATED = '未分離（原表記）'
PARTIAL = '部分解析（関係未解決）'
# A candidate location prefix must not contain apparent date fragments.
# Prefer leaving unusual venue names unseparated to dropping date evidence.
_DATE_FRAGMENT = re.compile(
    r'[?~]|\b[0-9]{4}\b|(?:^|,\s*)[0-9]{1,2}$|\b(?:ca|approx)\.|'
    r'\b(?:circa|approximately|possibly|probably|or|before|after|between|early|mid|middle|late|spring|summer|autumn|fall|winter|'
    r'Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec|'
    + '|'.join(_MONTHS) + r')\b', re.I)
_NUMERIC_QUERY = re.compile(r'[0-9]{4}(?:-[0-9]{1,2}(?:-[0-9]{1,2})?)?')


# Permit only explicit place contexts for terms that are also date syntax.
_PLACE_QUALIFIER = re.compile(r'^(probably|possibly)\s+', re.I)
_REGION_OR = re.compile(r',\s*OR(?=\s*(?:,|$))')
_BROADCAST_TITLE = re.compile(r'^(television broadcast,\s*)Late(?=\s+Night\b)', re.I)
_RELEASE = re.compile(r'\breleased\s+', re.I)
_DATE_START = re.compile(r'^(?:[0-9]{4}\b|(?:' + '|'.join(_MONTHS) + r'|probably|possibly|circa|approximately|between|early|mid|middle|late|spring|summer|autumn|fall|winter)\b|(?:ca|approx)\.)', re.I)


def _place_prefix(prefix):
    """Recognize bounded exceptions without weakening the legacy merge parser."""
    check = _REGION_OR.sub(', REGION', prefix)
    check = _BROADCAST_TITLE.sub(r'\1PROGRAM', check)
    qualifier = 'unqualified'
    if m := _PLACE_QUALIFIER.match(check):
        qualifier = {'probably': 'probable', 'possibly': 'possible'}[m[1].lower()]
        check = check[m.end():]
    if not check.strip() or _DATE_FRAGMENT.search(check):
        return None
    return qualifier


@lru_cache(maxsize=4096)
def _separate(raw):
    """Return (date fact, place, boundary status, place qualifier).

    Consider every eligible comma boundary, not a truncated final date.
    A date-only lexical partial is not a location. A unique date-only suffix
    plus a separately recognizable place prefix can establish a boundary.
    """
    whole = parse_date(raw)
    if whole.parse_status in ('missing', 'parsed'):
        return whole, MISSING, 'missing' if whole.parse_status == 'missing' else 'date_only', 'unqualified'
    if whole.parse_status == 'partial':
        return whole, raw, 'unseparated', 'unqualified'
    candidates = []
    for match in re.finditer(r',\s*', raw):
        prefix = raw[:match.start()].strip()
        suffix = raw[match.end():].strip()
        qualifier = _place_prefix(prefix)
        if qualifier is None:
            continue
        candidate = parse_date(suffix)
        if candidate.parse_status == 'parsed' or (candidate.parse_status == 'partial' and _DATE_START.match(suffix)):
            candidates.append((candidate, prefix, 'separated', qualifier))
    if len(candidates) == 1:
        return candidates[0]
    return whole, raw, 'unseparated', 'unqualified'


def _compound(raw):
    """Conservative handling of explicit release markers and semicolon clauses.

    A recording date is adopted only when exactly one clause supplies it and
    no other clause contains unresolved date evidence. Locations remain scoped
    to their clauses. Never infer a release-to-catalogue relation.
    """
    if not raw:
        return None
    markers = [m for m in _RELEASE.finditer(raw)
               if _DATE_START.match(raw[m.end():]) or raw[:m.start()].rstrip().endswith((',', ';'))]
    if not markers and ';' not in raw:
        return None
    release = parse_date(raw[markers[-1].end():].strip()) if markers else parse_date(None)
    head = raw[:markers[-1].start()].rstrip(' ,;') if markers else raw
    clauses = tuple(part.strip() for part in head.split(';') if part.strip())
    places, dated, unresolved = [], [], []
    qualifiers = []
    for clause in clauses:
        fact, place, boundary, qualifier = _separate(clause)
        if boundary in ('separated', 'date_only'):
            dated.append((fact, place if boundary == 'separated' else None))
            if boundary == 'separated':
                places.append(place)
                qualifiers.append(qualifier)
        elif boundary == 'unseparated':
            qualifier = _place_prefix(clause)
            if qualifier is not None:
                places.append(clause)
                qualifiers.append(qualifier)
            else:
                unresolved.append(clause)
    fact, dated_place = parse_date(None), None
    if len(dated) == 1 and not unresolved and len(markers) <= 1:
        fact, dated_place = dated[0]
    elif dated or unresolved or len(markers) > 1:
        # A missing date is not the same as an unresolved date relation.
        fact = DateFact(head, 'unparsed')
        unresolved = list(clauses)
        if len(markers) > 1:
            places, qualifiers = [], []
    qualifier = qualifiers[0] if qualifiers and len(set(qualifiers)) == 1 else 'unqualified'
    return fact, tuple(places), dated_place, qualifier, release, clauses, tuple(unresolved)


def session_date_fact(raw):
    """Read-only serializable evidence; full source notation remains in raw."""
    compound = _compound(raw)
    if compound:
        fact, places, dated_place, qualifier, release, clauses, unresolved = compound
        place = '; '.join(places) if places else MISSING
        boundary = 'compound'
    else:
        fact, place, boundary, qualifier = _separate(raw)
        places = (place,) if boundary == 'separated' else ()
        dated_place = place if boundary == 'separated' else None
        release, clauses, unresolved = parse_date(None), (), ()
    if fact.parse_status == 'missing':
        display = MISSING
    elif fact.parse_status != 'parsed':
        display = PARTIAL if fact.parse_status == 'partial' and boundary != 'unseparated' else UNSEPARATED
    else:
        expr = fact.expression
        value = expr.values[0]
        if (expr.kind == 'single' and expr.qualifier == value.qualifier == 'unqualified'
                and not value.period and not value.season):
            display = f'{value.year:04d}'
            if value.month is not None:
                display += f'-{value.month:02d}'
            if value.day is not None:
                display += f'-{value.day:02d}'
        else:
            display = fact.raw
    return dict(raw=raw, date=display, place=place, date_raw=fact.raw,
                date_parse_status=fact.parse_status,
                date_expression_kind=fact.expression.kind if fact.expression else None,
                date_qualifier=fact.expression.qualifier if fact.expression else None,
                boundary_status=boundary, place_qualifier=qualifier,
                place_candidates=places, dated_place=dated_place,
                release_date_raw=release.raw, release_parse_status=release.parse_status,
                source_clauses=clauses, unresolved_clauses=unresolved)


def session_date_place(raw):
    fact = session_date_fact(raw)
    return fact['date'], fact['place']


def fact_date_sort_key(fact):
    return date_sort_key(parse_date(fact['date_raw'])) if fact['date_parse_status'] == 'parsed' else None


def fact_match(fact, field, term, mode):
    """Return a match category, keeping structured and text queries distinct."""
    if term is None:
        return 'unfiltered'
    if not fact['raw']:
        return None
    if field == 'date' and _NUMERIC_QUERY.fullmatch(term.strip()):
        return (structured_date_match(parse_date(fact['date_raw']), term.strip())
                if fact['date_parse_status'] == 'parsed' else None)
    boundary = fact.get('boundary_status', 'unseparated' if fact['date'] == UNSEPARATED else 'separated')
    if boundary == 'unseparated':
        return 'unseparated_text' if matches(fact['raw'], term, mode) else None
    if field == 'date' and boundary == 'compound' and fact['date_parse_status'] == 'unparsed':
        return None
    if field == 'place' and boundary == 'compound':
        return 'place_candidate' if any(matches(p, term, mode) for p in fact['place_candidates']) else None
    value = fact[field]
    if value == MISSING:
        return None
    if matches(value, term, mode) or (field == 'date' and matches(fact['date_raw'], term, mode)):
        return 'text'
    return None


def fact_pair_matches(fact, date_term, place_term, mode):
    """Both filters must refer to the same evidenced date/place clause."""
    date_match = fact_match(fact, 'date', date_term, mode)
    place_match = fact_match(fact, 'place', place_term, mode)
    if not date_match or not place_match:
        return None
    if date_term is not None and place_term is not None:
        if fact.get('boundary_status') == 'unseparated':
            return None
        if fact.get('boundary_status') == 'compound':
            if not matches(fact.get('dated_place'), place_term, mode):
                return None
    return date_match, place_match
