"""Presentation of parsed date evidence; no parsing or search policy changes."""
from .date_facts import DateFact, parse_date
from .session_facts import MISSING


def _qualify(text, qualifier, tr):
    return text if qualifier == 'unqualified' else tr('date.qualifier.' + qualifier, value=text)


def _value_text(value, tr):
    year = f'{value.year:04d}'
    if value.season:
        text = tr('date.season', year=year, season=tr('date.season.' + value.season))
    elif value.month is None:
        text = tr('date.year', year=year)
    else:
        text = f'{year}-{value.month:02d}'
        if value.day is not None:
            text += f'-{value.day:02d}'
    if value.period:
        if value.season:
            text = tr('date.period.season.' + value.period, value=text)
        elif value.month is None:
            text = tr('date.period.year.' + value.period, value=year)
        else:
            text = tr('date.period.month.' + value.period, value=text)
    return _qualify(text, value.qualifier, tr)


def format_date(fact, tr):
    """Render a DateFact in the requested locale via its translation function."""
    if fact.parse_status == 'missing':
        return tr('research.missing')
    if fact.parse_status != 'parsed':
        return tr('date.status.' + fact.parse_status)
    expr = fact.expression
    values = expr.values
    texts = [_value_text(v, tr) for v in values]
    if expr.kind == 'single':
        text = texts[0]
    else:
        # Only abbreviate shared explicit components; local qualifiers and
        # seasons must keep their own scope and full notation.
        plain = all(not v.period and not v.season and v.qualifier == 'unqualified' for v in values)
        if plain and all(v.year == values[0].year and v.month is not None for v in values):
            if all(v.month == values[0].month and v.day is not None for v in values):
                texts[1:] = [f'{v.day:02d}' for v in values[1:]]
            elif all(v.day is None for v in values):
                texts[1:] = [f'{v.month:02d}' for v in values[1:]]
        separator = tr('date.join.' + expr.kind)
        text = separator.join(texts)
    return _qualify(text, expr.qualifier, tr)


def date_evidence(fact):
    """Expose real components only; never expose sort positions as dates."""
    parsed = parse_date(fact['date_raw'])
    if fact.get('date_parse_status') == 'unparsed' and parsed.parse_status != 'unparsed':
        return DateFact(fact['date_raw'], 'unparsed')
    return parsed


def format_recording_date(fact, tr):
    parsed = date_evidence(fact)
    label = (tr('date.status.partial_separated') if parsed.parse_status == 'partial'
             and fact.get('boundary_status') != 'unseparated' else format_date(parsed, tr))
    if fact.get('boundary_status') == 'compound' and parsed.parse_status == 'parsed':
        return tr('date.recording_candidate', value=label)
    return label


def format_release_date(fact, tr):
    raw = fact.get('release_date_raw')
    if raw is None:
        return ''
    release = parse_date(raw)
    label = format_date(release, tr) if release.parse_status == 'parsed' else raw
    return tr('date.release_notation', value=label)


def format_place(fact, tr):
    place = fact['place']
    if place == MISSING:
        return tr('research.missing')
    if fact.get('boundary_status') == 'compound':
        return tr('date.places_unresolved', value=place)
    return place


def unique_date_places(facts):
    """Keep distinct date/place rows in source order, preserving raw evidence."""
    seen = set()
    for fact in facts:
        key = (fact['date'], fact['place'], fact['date_raw'], fact.get('release_date_raw'),
               fact.get('boundary_status'), fact.get('dated_place'), fact.get('unresolved_clauses', ()))
        if key not in seen:
            seen.add(key)
            yield fact
