"""Read-only date expressions derived from existing source notation.

Stage 8-C / 9-C: no persistence, no inferred calendar dates, no place parsing.
The original string is kept verbatim. Only fully recognized expressions
produce related date values; unresolved tokens never imply combinations.
"""
from dataclasses import dataclass, replace
from datetime import date
from functools import lru_cache
import re

_MONTH_NAMES = ('January', 'February', 'March', 'April', 'May', 'June',
                'July', 'August', 'September', 'October', 'November', 'December')
_MONTHS = {name.lower(): n for n, name in enumerate(_MONTH_NAMES, 1)}
_MONTH = '(?:' + '|'.join(_MONTH_NAMES) + ')'
_SEASONS = {'spring': 'spring', 'summer': 'summer', 'fall': 'autumn',
            'autumn': 'autumn', 'winter': 'winter'}
_SEASON = '(?:' + '|'.join(_SEASONS) + ')'
_QUALIFIERS = {'probably': 'probable', 'possibly': 'possible', 'circa': 'approximate',
               'ca.': 'approximate', 'approx.': 'approximate', 'approximately': 'approximate'}
_QUALIFIER = re.compile(r'^(probably|possibly|circa|ca\.|approx\.|approximately)\s+', re.I)
_PERIOD = re.compile(r'^(early|mid(?:dle)?|late)[ -]+', re.I)
_FLAGS = re.I
_YEAR = r'[0-9]{4}'
_DAY = r'[0-9]{1,2}'


@dataclass(frozen=True, slots=True)
class DateValue:
    year: int | None = None
    month: int | None = None
    day: int | None = None
    season: str | None = None
    period: str | None = None
    qualifier: str = 'unqualified'

    @property
    def precision(self):
        if self.day is not None:
            return 'day'
        if self.month is not None:
            return 'month'
        if self.season is not None:
            return 'season'
        return 'year' if self.year is not None else 'unknown'


@dataclass(frozen=True, slots=True)
class DateExpression:
    kind: str
    values: tuple[DateValue, ...] = ()
    qualifier: str = 'unqualified'
    # Only lexical evidence, without assertions about relationships.
    unresolved_tokens: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class DateFact:
    raw: str | None
    parse_status: str
    expression: DateExpression | None = None


def _value(year, month=None, day=None, *, season=None, period=None,
           qualifier='unqualified'):
    y = int(year)
    m = _MONTHS[month.lower()] if isinstance(month, str) else month
    d = int(day) if day is not None else None
    # Validate using temporary values only; do not store invented components.
    date(y, m if m is not None else 1, d if d is not None else 1)
    return DateValue(y, m, d, season, period, qualifier)


def _single(text, *, local_qualifier=False):
    qualifier = 'unqualified'
    if local_qualifier and (match := _QUALIFIER.match(text)):
        qualifier = _QUALIFIERS[match[1].lower()]
        text = text[match.end():]
    period = None
    if match := _PERIOD.match(text):
        period = 'middle' if match[1].lower() in ('mid', 'middle') else match[1].lower()
        text = text[match.end():]
    if match := re.fullmatch(rf'({_YEAR})-([0-9]{{2}})-([0-9]{{2}})', text):
        value = _value(match[1], int(match[2]), match[3])
    elif match := re.fullmatch(rf'({_YEAR})-([0-9]{{2}})', text):
        value = _value(match[1], int(match[2]))
    elif match := re.fullmatch(rf'({_MONTH})\s+({_DAY}),?\s+({_YEAR})', text, _FLAGS):
        value = _value(match[3], match[1], match[2])
    elif match := re.fullmatch(rf'({_MONTH}),?\s+({_YEAR})', text, _FLAGS):
        value = _value(match[2], match[1])
    elif match := re.fullmatch(rf'({_SEASON}),?\s+({_YEAR})', text, _FLAGS):
        value = _value(match[2], season=_SEASONS[match[1].lower()])
    elif re.fullmatch(_YEAR, text):
        value = _value(text)
    else:
        return None
    # Do not reinterpret an early/late qualifier on an exact calendar day.
    if period and value.precision not in ('year', 'month', 'season'):
        return None
    return replace(value, period=period, qualifier=qualifier)


def _sequence(text, token):
    """A list with explicit and/or, or comma-only multiple notation."""
    has_or = bool(re.search(r'\bor\b', text, _FLAGS))
    has_and = bool(re.search(r'\band\b', text, _FLAGS))
    if has_or and has_and:
        return None
    # A comma after an explicit conjunction can leave the scope ambiguous.
    if has_or and re.search(r'\bor\b[^,]*,', text, _FLAGS):
        return None
    parts = re.split(r'\s*,\s*(?:(?:and|or)\s+)?|\s+(?:and|or)\s+', text, flags=_FLAGS)
    if len(parts) < 2 or not all(re.fullmatch(token, p, _FLAGS) for p in parts):
        return None
    return ('alternatives' if has_or else 'multiple', parts)


def _range(values, qualifier):
    left, right = values
    if (any(v.precision not in ('day', 'month', 'year') for v in values)
            or left.period or right.period):
        return None
    # Compare only the shared explicit precision; never invent an endpoint.
    size = min({'year': 1, 'month': 2, 'day': 3}[v.precision] for v in values)
    def key(v):
        return (v.year, v.month, v.day)[:size]
    if key(left) > key(right):
        raise ValueError('Reversed date range')
    return DateExpression('range', values, qualifier)


def _parse(text, qualifier):
    between = bool(re.match(r'^between\s+', text, _FLAGS))
    body = re.sub(r'^between\s+', '', text, count=1, flags=_FLAGS) if between else text
    # A range with a shared month and year or shared year.
    join = r'\s*(?:-|to|and)\s*' if between else r'\s*(?:-|\bto\b)\s*'
    if match := re.fullmatch(rf'({_MONTH})\s+({_DAY}){join}({_DAY}),?\s+({_YEAR})', body, _FLAGS):
        return _range((_value(match[4], match[1], match[2]),
                       _value(match[4], match[1], match[3])), qualifier)
    if match := re.fullmatch(rf'({_MONTH}){join}({_MONTH}),?\s+({_YEAR})', body, _FLAGS):
        return _range((_value(match[3], match[1]), _value(match[3], match[2])), qualifier)
    if match := re.fullmatch(rf'({_YEAR}){join}({_YEAR})', body, _FLAGS):
        return _range((_value(match[1]), _value(match[2])), qualifier)
    # Shared year across explicitly named months; day precision can differ.
    # Do not infer a year rollover for reversed month order.
    if match := re.fullmatch(rf'({_MONTH})(?:\s+({_DAY}))?{join}({_MONTH})(?:\s+({_DAY}))?,?\s+({_YEAR})', body, _FLAGS):
        return _range((_value(match[5], match[1], match[2]),
                       _value(match[5], match[3], match[4])), qualifier)
    # Explicit years on both endpoints, including an unspaced dash.
    if match := re.fullmatch(rf'({_MONTH})(?:\s+({_DAY}))?,?\s+({_YEAR}){join}({_MONTH})(?:\s+({_DAY}))?,?\s+({_YEAR})', body, _FLAGS):
        return _range((_value(match[3], match[1], match[2]),
                       _value(match[6], match[4], match[5])), qualifier)
    # Explicit endpoints: whitespace-delimited dash/to; and only with between.
    split = r'\s+(?:-|to|and)\s+' if between else r'\s+(?:-|to)\s+'
    parts = re.split(split, body, flags=_FLAGS)
    if len(parts) == 2:
        values = tuple(_single(p, local_qualifier=True) for p in parts)
        if all(v is not None for v in values):
            return _range(values, qualifier)
    if between:
        return None
    # Shared month and year: preserve multiple vs alternative day relations.
    if match := re.fullmatch(rf'({_MONTH})\s+(.+?),?\s+({_YEAR})', text, _FLAGS):
        if seq := _sequence(match[2], _DAY):
            kind, parts = seq
            return DateExpression(kind, tuple(_value(match[3], match[1], p) for p in parts), qualifier)
    # Day lists across named months, with one explicitly shared final year.
    # Require a month/day anchor and forbid ambiguous or/mixed relations.
    if (match := re.fullmatch(rf'(.+?),?\s+({_YEAR})', text, _FLAGS)) and not re.search(r'\bor\b', match[1], _FLAGS):
        seq = _sequence(match[1], rf'(?:{_MONTH}\s+)?{_DAY}')
        if seq and seq[0] == 'multiple':
            month = None
            values = []
            for part in seq[1]:
                if item := re.fullmatch(rf'({_MONTH})\s+({_DAY})', part, _FLAGS):
                    month, day = item[1], item[2]
                elif month and re.fullmatch(_DAY, part):
                    day = part
                else:
                    break
                values.append(_value(match[2], month, day))
            else:
                # A shared year cannot imply a rollover.
                if len({v.month for v in values}) > 1 and all(a.month <= b.month for a, b in zip(values, values[1:])):
                    return DateExpression('multiple', tuple(values), qualifier)
    # Shared year: month lists or explicit alternatives.
    if match := re.fullmatch(rf'(.+?),?\s+({_YEAR})', text, _FLAGS):
        if seq := _sequence(match[1], _MONTH):
            kind, parts = seq
            return DateExpression(kind, tuple(_value(match[2], p) for p in parts), qualifier)
    # Explicit complete components joined with a single kind of conjunction.
    if not (re.search(r'\band\b', text, _FLAGS) and re.search(r'\bor\b', text, _FLAGS)):
        parts = re.split(r'\s+(and|or)\s+', text, flags=_FLAGS)
        if len(parts) > 1 and len({p.lower() for p in parts[1::2]}) == 1:
            # A leading/trailing qualifier with independent full clauses
            # may apply to one clause or the whole expression. Do not guess.
            if qualifier != 'unqualified':
                return None
            values = tuple(_single(p, local_qualifier=True) for p in parts[::2])
            if all(v is not None for v in values):
                return DateExpression('alternatives' if parts[1].lower() == 'or' else 'multiple', values, qualifier)
    if value := _single(text):
        return DateExpression('single', (value,), qualifier)
    return None


# Strictly lexical fallback for ambiguous *date-only* expressions. No inferred
# year/month association; arbitrary text (including place names) stays unparsed.
_TOKEN = re.compile(rf'{_MONTH}\b|{_SEASON}\b|{_YEAR}(?![0-9])|{_DAY}(?![0-9])|and\b|or\b|to\b|between\b|early\b|mid\b|middle\b|late\b|[,?\-]|\s+', _FLAGS)


def _unresolved(text):
    tokens = []
    offset = 0
    while offset < len(text):
        match = _TOKEN.match(text, offset)
        if match is None:
            return ()
        if not match[0].isspace():
            tokens.append(match[0])
        offset = match.end()
    if (any(re.fullmatch(_YEAR, t) for t in tokens)
            and (any(t.lower() in ('and', 'or', 'to', 'between') for t in tokens)
                 or ('-' in tokens and any(t.lower() in _MONTHS for t in tokens)))):
        return tuple(tokens)
    return ()


@lru_cache(maxsize=4096)
def parse_date(raw: str | None) -> DateFact:
    """Parse date-only notation, retaining exact source text and uncertainty.

    A partial expression contains lexical tokens only. Callers must not treat
    them as matched dates, nor derive a location boundary from them alone.
    """
    if raw is None or not raw.strip():
        return DateFact(raw, 'missing')
    text = ' '.join(raw.strip().split()).replace('\u2013', '-').replace('\u2014', '-')
    qualifier = 'unqualified'
    if match := _QUALIFIER.match(text):
        qualifier = _QUALIFIERS[match[1].lower()]
        text = text[match.end():]
    # A trailing question mark has unspecified uncertainty, not probability.
    # Keep combined/unclear qualifier scopes unresolved rather than overwrite.
    if text.endswith('?') and qualifier == 'unqualified':
        qualifier = 'unclear'
        text = text[:-1].rstrip()
    try:
        expression = _parse(text, qualifier)
    except ValueError:
        return DateFact(raw, 'unparsed')
    if expression is not None:
        return DateFact(raw, 'parsed', expression)
    if tokens := _unresolved(text):
        return DateFact(raw, 'partial', DateExpression('unresolved', qualifier=qualifier,
                                                       unresolved_tokens=tokens))
    return DateFact(raw, 'unparsed')


def date_sort_key(fact):
    """A presentation-only position, never an inferred calendar date."""
    if fact.parse_status != 'parsed':
        return None
    def position(v):
        # Separate ordinal slots from actual calendar components. Seasons
        # and early/middle/late are ordering conventions, not date ranges.
        month = v.month or {'winter': 1, 'spring': 3, 'summer': 6, 'autumn': 9}.get(v.season, 0)
        if v.precision == 'year' and v.period:
            month = {'early': 1, 'middle': 6, 'late': 12}[v.period]
        day = v.day or {'early': 1, 'middle': 15, 'late': 25}.get(v.period, 0)
        return (v.year, month, day)
    values = fact.expression.values
    if fact.expression.kind == 'range':
        return position(values[0])
    return min(map(position, values)) if values else None


def structured_date_match(fact, term):
    """Return match category for a numeric year/month/day query, or None.

    No expansion of approximate dates, seasons or partial dates to finer
    precision. A range can match at its own or coarser precision only.
    """
    if fact.parse_status != 'parsed':
        return None
    query = parse_date(term)
    if query.parse_status != 'parsed':
        return None
    if (query.expression.kind != 'single' or query.expression.qualifier != 'unqualified'
            or query.expression.values[0].precision not in ('year', 'month', 'day')
            or query.expression.values[0].period):
        return None
    q, = query.expression.values
    size = {'year': 1, 'month': 2, 'day': 3}[q.precision]
    def components(v):
        return (v.year, v.month, v.day)[:size]
    def sufficient(v):
        return all(n is not None for n in components(v))
    expression = fact.expression
    values = expression.values
    target = components(q)
    if expression.kind == 'range':
        a, b = values
        if sufficient(a) and sufficient(b) and components(a) <= target <= components(b):
            return 'range'
        if any(sufficient(v) and components(v) == target for v in values):
            return 'endpoint'
    elif any(sufficient(v) and components(v) == target for v in values):
        return {'single': 'explicit', 'multiple': 'multiple', 'alternatives': 'candidate'}[expression.kind]
    return None
