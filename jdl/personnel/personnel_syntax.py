"""Shared lexical helpers for personnel notation; no participation inference."""
import re

_ALIAS = re.compile(r'^(?:A/K/A|AKA|a\.k\.a\.|also known as)\s+(.+)$', re.I)
_NUMBER = re.compile(r'\s*[0-9]+(?:-[0-9]+)?\s*(?=,|$)')


def split_personnel(text):
    """Split top-level commas, retaining quoted, parenthesized and numeric lists."""
    parts = []
    start = 0
    stack = []
    quote = None
    for i, char in enumerate(text):
        if quote:
            if char == quote:
                quote = None
            continue
        if char in ('"', '“'):
            quote = '”' if char == '“' else char
        elif char in '([':
            stack.append(')' if char == '(' else ']')
        elif char in ')]':
            if not stack or stack.pop() != char:
                raise ValueError('Unbalanced brackets')
        elif char == ',' and not stack:
            if '#' in text[start:i] and _NUMBER.match(text, i + 1):
                continue
            parts.append(text[start:i].strip())
            start = i + 1
    if quote or stack:
        raise ValueError('Unbalanced quotation or brackets')
    parts.append(text[start:].strip())
    if not all(parts):
        raise ValueError('Empty personnel element')
    return parts


def extract_aliases(parts):
    """Attach explicit aliases only when a single preceding name is available."""
    names = []
    aliases = []
    for part in parts:
        match = _ALIAS.fullmatch(part)
        if not match:
            names.append(part)
            continue
        if len(names) != 1:
            raise ValueError('Ambiguous alias assignment')
        alias = match.group(1).strip()
        if alias.startswith(('"', '“')):
            end = '”' if alias[0] == '“' else '"'
            if not alias.endswith(end):
                raise ValueError('Unbalanced alias quotation')
            alias = alias[1:-1].strip()
        if not alias:
            raise ValueError('Empty alias')
        aliases.append({'name': names[0], 'alias': alias, 'text_raw': part})
    if aliases and len(names) != 1:
        raise ValueError('Ambiguous alias assignment')
    return names, aliases


# Explicit boundary evidence only. These labels do not establish an instrument.
_EQUIPMENT_LABELS = frozenset(('oberheim', 'ppg wave', 'moog bass',
                              'mini moog synthesizer', 'synthesizer brass',
                              'oberheim ob-x-2', 'yamaha gs2', 'korg polysix',
                              'yamaha cp-30'))


def equipment_label(text):
    from .role_dictionary import normalize_role_key
    return normalize_role_key(text) in _EQUIPMENT_LABELS


def _person_prefix(text, roles):
    from .role_recognition import person_modifier_map
    from .role_dictionary import normalize_role_key
    modifiers = person_modifier_map(roles)
    # Use original token offsets so the recorded evidence is not normalized.
    words = list(re.finditer(r'\S+', text))
    for count in range(len(words), 0, -1):
        end = words[count - 1].end()
        raw = text[:end]
        key = normalize_role_key(raw)
        if key in modifiers:
            return raw, modifiers[key], text[end:].strip()
    return None


def unsupported_person_name(text, roles):
    """Complex parsers must not silently consume unsupported new evidence."""
    return equipment_label(text) or _person_prefix(text, roles) is not None


def extract_person_modifiers(names, aliases, roles):
    from .role_recognition import role_like_fragment, recognize_role
    modified = [(name, _person_prefix(name, roles)) for name in names]
    if not any(prefix for _, prefix in modified):
        return names, aliases, []
    if len(names) != 1:
        raise ValueError('Ambiguous person modifier assignment')
    name, prefix = modified[0]
    raw, modifier, remainder = prefix
    if (not remainder or _person_prefix(remainder, roles) or equipment_label(remainder)
            or recognize_role(remainder, roles) is not None
            or role_like_fragment(remainder, roles)
            or any(c in remainder for c in '#:;()[]')
            or re.search(r'\b(?:and|or|with|including|unknown|unidentified|probably|possibly)\b', remainder, re.I)):
        raise ValueError('Ambiguous person modifier assignment')
    # A generic ensemble label is not a named individual.
    if remainder.casefold() in {'band', 'orchestra', 'ensemble', 'choir', 'chorus'}:
        raise ValueError('Ambiguous person modifier assignment')
    return ([remainder], [{**alias, 'name': remainder} for alias in aliases],
            [{'name': remainder, 'modifier': modifier, 'text_raw': raw}])


def role_elements(label, roles, *, allow_completion=True):
    """Recognize a whole role first; otherwise expand a bounded conjunction."""
    from .role_recognition import recognize_role, completion_candidates
    whole = recognize_role(label, roles)
    if whole is not None:
        return [(label, whole)]
    parts = re.split(r'\s+and\s+', label, flags=re.I)
    if len(parts) < 2 or any(not part.strip() for part in parts):
        return []
    recognized = [recognize_role(part, roles) for part in parts]
    scoped = getattr(roles, 'scoped_modifiers', False)
    anchor = recognized[-1]
    if scoped and anchor is not None and not anchor.get('additional_information'):
        for index, (part, role) in enumerate(zip(parts[:-1], recognized[:-1])):
            candidates = completion_candidates(part, anchor['role'], roles)
            if role is not None:
                # A known standalone role and a distinct suffix completion
                # are two interpretations, not evidence for either one.
                if any((c['role'], c['category']) != (role['role'], role['category']) for c in candidates):
                    return []
                continue
            if not allow_completion or len(candidates) != 1:
                return []
            recognized[index] = candidates[0]
    return list(zip(parts, recognized)) if all(role is not None for role in recognized) else []


def has_unsafe_special(text, roles, pattern):
    """Allow only role-local AND; keep other special syntax deferred."""
    if not pattern.search(text):
        return False
    try:
        parts = split_personnel(text.strip().removesuffix('.'))
        for index, part in enumerate(parts):
            matches = list(pattern.finditer(part))
            if not matches:
                continue
            if index == 0 or any(m.group().casefold() != 'and' for m in matches):
                return True
            label, marker, _ = part.partition('#')
            elements = role_elements(label.strip(), roles, allow_completion="#" not in text)
            if not elements or (marker and len(elements) > 1):
                return True
        return False
    except ValueError:
        return True


def recognize_sequence(text, roles, *, include_person_modifiers=False):
    """Recognize a simple personnel sequence without inferring condition scope."""
    from .role_recognition import recognize_role, completion_candidates, role_like_fragment

    parts = split_personnel(text)
    expanded = []
    prepared = []
    for index, part in enumerate(parts):
        label, marker, _ = part.partition('#')
        elements = role_elements(label.strip(), roles, allow_completion="#" not in text) if index else []
        if len(elements) > 1:
            if marker:
                raise ValueError('Ambiguous conjunction condition scope')
            for label, role in elements:
                expanded.append(label)
                prepared.append(role)
        else:
            expanded.append(part)
            prepared.append(None)
    parts = expanded
    labels = [part.partition('#')[0].strip() for part in parts]
    specs = [part.partition('#')[2].strip() if '#' in part else None for part in parts]
    recognized = [role if role is not None else recognize_role(label, roles)
                  for label, role in zip(labels, prepared)]
    for index in range(len(parts) - 2, 0, -1):
        if recognized[index] is not None or recognized[index + 1] is None or specs[index] is not None:
            continue
        candidates = completion_candidates(labels[index], recognized[index + 1]['role'], roles,
            modified=bool(recognized[index + 1].get('additional_information')) and specs[index + 1] is None)
        if len(candidates) > 1:
            raise ValueError('Ambiguous role completion')
        if candidates:
            recognized[index] = candidates[0]
    start = next((i for i, role in enumerate(recognized) if role is not None), None)
    if start is None or start == 0:
        raise ValueError('Missing name or recognized role')
    if any(spec is not None for spec in specs[:start]):
        raise ValueError('Unrecognized role with number condition')
    if any(role is None for role in recognized[start:]):
        raise ValueError('Unrecognized role sequence')
    # A known incomplete role or modifier phrase in the name prefix is
    # evidence of an unresolved boundary, not sufficient proof of a name.
    if any(not _ALIAS.match(label) and role_like_fragment(label, roles)
           for label in labels[1:start]):
        raise ValueError('Ambiguous personnel boundary')
    names, aliases = extract_aliases(parts[:start])
    if any(equipment_label(name) for name in names):
        raise ValueError('Ambiguous equipment/personnel boundary')
    names, aliases, person_modifiers = extract_person_modifiers(names, aliases, roles)
    if not names:
        raise ValueError('Missing musician name')
    sequence = list(zip(recognized[start:], specs[start:]))
    if include_person_modifiers:
        return names, aliases, sequence, person_modifiers
    if person_modifiers:
        raise ValueError('Person modifier requires scoped recognition result')
    return names, aliases, sequence


def recognize_partial_sequence(text, roles, special_pattern):
    """Keep explicit roles of one named person; never infer equipment roles.

    Limited to scoped dictionaries, simple unnumbered comma sequences, and
    either exact equipment labels or a two-part competing suffix completion.
    Unknown names, uncertain membership and numbered scope remain deferred.
    """
    from .role_recognition import recognize_role, completion_candidates, role_like_fragment

    if not getattr(roles, 'scoped_modifiers', False) or any(c in text for c in '#:;()[]\"“”'):
        return None
    try:
        parts = split_personnel(text)
        if len(parts) < 2:
            return None
        first = parts[0]
        names, aliases, person_modifiers = extract_person_modifiers([first], [], roles)
    except ValueError:
        return None
    name = names[0]
    if (special_pattern.search(name) or equipment_label(name) or recognize_role(name, roles)
            or role_like_fragment(name, roles) or _ALIAS.match(name)
            or re.search(r'\b(?:band|orchestra|ensemble|choir|chorus|quartet|quintet|sextet|septet|octet|sidemen|musicians|strings|singers)\b', name, re.I)
            or not re.match(r'[^\W\d_]', name) or len(name.split()) < 2):
        return None
    known, reviews = [], []
    for label in parts[1:]:
        if any(m.group().casefold() != 'and' for m in special_pattern.finditer(label)):
            return None
        role = recognize_role(label, roles)
        if role is not None:
            known.append(role)
            continue
        if equipment_label(label):
            reviews.append(dict(code='personnel_boundary', text_raw=label))
            continue
        expanded = role_elements(label, roles)
        if expanded:
            known.extend(role for _, role in expanded)
            continue
        # An explicitly named anchor is common to both interpretations only
        # when a distinct known standalone role and suffix completion compete.
        conjunction = re.split(r'\s+and\s+', label, flags=re.I)
        if len(conjunction) != 2:
            return None
        left, right = conjunction
        standalone, anchor = recognize_role(left, roles), recognize_role(right, roles)
        if standalone is None or anchor is None or anchor.get('additional_information') or standalone.get('additional_information'):
            return None
        candidates = completion_candidates(left, anchor['role'], roles)
        if not any((c['role'], c['category']) != (standalone['role'], standalone['category']) for c in candidates):
            return None
        known.append(anchor)
        reviews.append(dict(code='role_completion_ambiguous', text_raw=label))
    if not known or not reviews:
        return None
    result = dict(status='parsed_partial', reason='Unresolved equipment or role notation',
                  names=names, roles=known, review_items=reviews)
    if person_modifiers:
        result['person_modifiers'] = person_modifiers
    return result


def unknown_condition_roles(text, roles):
    """Return unrecognized labels with valid explicit number conditions.

    These are review candidates, not confirmed instruments or people.
    """
    from .role_recognition import recognize_role
    from .parse_personnel_conditions import parse_number_spec

    try:
        parts = split_personnel(text.strip().removesuffix("."))
    except ValueError:
        return []
    if len(parts) < 2 or "#" in parts[0]:
        return []
    candidates = []
    for part in parts[1:]:
        label, marker, spec = part.partition("#")
        label = label.strip()
        if not marker or not label or recognize_role(label, roles) is not None:
            continue
        if _ALIAS.match(label) or any(c in label for c in ':()[]"'):
            continue
        try:
            parse_number_spec(spec.strip())
        except ValueError:
            continue
        candidates.append(label)
    return list(dict.fromkeys(candidates))
