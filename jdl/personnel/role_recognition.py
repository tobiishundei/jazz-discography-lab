"""Conservative recognition of role labels and dictionary-backed modifiers."""
from functools import lru_cache
from types import MappingProxyType
from collections.abc import Mapping

from jdl.personnel.role_dictionary import normalize_role_key
from .modifier_dictionary import load_standard_dictionary, merge_modifier_dictionaries, empty_user_dictionary


@lru_cache(maxsize=1)
def standard_modifiers():
    return MappingProxyType(merge_modifier_dictionaries(
        load_standard_dictionary(), empty_user_dictionary()))


class RoleVocabulary(Mapping):
    """One analysis vocabulary; modifier keys do not enter the role mapping."""
    def __init__(self, roles, modifiers, person_modifiers=None):
        self._roles = MappingProxyType({k: MappingProxyType(dict(v)) for k, v in roles.items()})
        self.modifiers = MappingProxyType(dict(modifiers))
        self.person_modifiers = MappingProxyType(dict(person_modifiers or {}))
        self.scoped_modifiers = person_modifiers is not None

    def __getitem__(self, key):
        return self._roles[key]

    def __iter__(self):
        return iter(self._roles)

    def __len__(self):
        return len(self._roles)


def modifier_map(roles):
    if isinstance(roles, RoleVocabulary):
        return roles.modifiers
    return standard_modifiers()


def person_modifier_map(roles):
    return roles.person_modifiers if isinstance(roles, RoleVocabulary) else {}


def recognize_role(text, roles):
    key = normalize_role_key(text)
    if key in roles:
        result = dict(roles[key])
        if key != normalize_role_key(result['role']):
            result['role_raw'] = text
        return result
    modifiers = modifier_map(roles)
    words = key.split()
    # A complete dictionary role always wins. Prefer the longest remaining
    # role, and then the longest modifier at each position. Do not guess
    # between distinct valid modifier segmentations.
    @lru_cache(maxsize=None)
    def prefixes(end):
        if end == 0:
            return ((),)
        found = set()
        for start in range(end):
            label = ' '.join(words[start:end])
            if label in modifiers:
                for previous in prefixes(start):
                    found.add((*previous, modifiers[label]))
                    if len(found) > 1:
                        return tuple(sorted(found))
        return tuple(found)
    for index in range(1, len(words)):
        remainder = ' '.join(words[index:])
        if remainder not in roles:
            continue
        matches = prefixes(index)
        if len(matches) > 1:
            return None
        if matches:
            return {**roles[remainder], 'role_raw': text,
                    'additional_information': list(matches[0])}
    return None


def completion_candidates(text, following, roles, *, modified=False):
    """Return distinct dictionary-backed suffix completions, not a decision."""
    words = normalize_role_key(following).split()
    found = {}
    # A modified single-word suffix (e.g. solo sax) can supply the suffix
    # of a preceding known abbreviation, but not a condition scope.
    indices = range(0 if modified and len(words) == 1 else 1, len(words))
    for index in indices:
        key = normalize_role_key(text) + ' ' + ' '.join(words[index:])
        if key in roles:
            role = dict(roles[key])
            found[(role['role'], role['category'])] = {**role, 'role_raw': text}
    return list(found.values())


def role_like_fragment(text, roles):
    """Known modifier/role fragment is not automatically another person."""
    key = normalize_role_key(text)
    return (key in modifier_map(roles) or
            any(key.startswith(m + ' ') for m in modifier_map(roles)) or
            any(role.startswith(key + ' ') for role in roles))
