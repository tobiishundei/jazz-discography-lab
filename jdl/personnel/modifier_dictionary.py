"""Validated scoped modifier dictionaries and deterministic analysis snapshots."""
from dataclasses import dataclass
from types import MappingProxyType

from jdl.paths import dictionary_root
from .role_dictionary import (DictionaryError, canonical_bytes, decode_dictionary,
                              digest, normalize_role_key)

SCOPES = frozenset(('person', 'role'))


def empty_user_dictionary():
    # Preserve the historical absent-file behavior; no implicit migration.
    return {'version': 1, 'entries': []}


def _entries(data):
    if (not isinstance(data, dict) or set(data) != {'version', 'entries'}
            or type(data['version']) is not int or data['version'] not in (1, 2)
            or not isinstance(data['entries'], list)):
        raise DictionaryError('Invalid modifier dictionary format/version')
    return data['entries']


def _entry(entry, version):
    fields = {'modifier', 'aliases'} | ({'scope'} if version == 2 else set())
    if (not isinstance(entry, dict) or set(entry) != fields
            or not isinstance(entry['aliases'], list)):
        raise DictionaryError('Invalid modifier entry fields')
    scope = entry.get('scope', 'role')
    if not isinstance(scope, str) or scope not in SCOPES:
        raise DictionaryError('Invalid modifier scope')
    for value in [entry['modifier'], *entry['aliases']]:
        normalize_role_key(value)
    return {**entry, 'scope': scope}


def _normalized_entries(data, *, standard=False):
    result = []
    seen = set()
    for value in _entries(data):
        if standard and data['version'] == 1:
            normalize_role_key(value)
            entry = {'modifier': value, 'aliases': [], 'scope': 'role'}
        else:
            entry = _entry(value, data['version'])
        for label in [entry['modifier'], *entry['aliases']]:
            key = normalize_role_key(label)
            if key in seen:
                raise DictionaryError(f'Duplicate modifier key: {label}')
            seen.add(key)
        result.append(entry)
    return result


def standard_entries(data):
    return _normalized_entries(data, standard=True)


def as_version2(data):
    """Explicit in-memory conversion of a user dictionary, not a write."""
    return {'version': 2, 'entries': _normalized_entries(data)}


def load_standard_dictionary():
    data = decode_dictionary((dictionary_root() / 'modifiers.json').read_bytes())
    standard_entries(data)
    return data


def validate_user_dictionary(data):
    _normalized_entries(data)
    return data


def merge_scoped_modifier_dictionaries(standard, user):
    """Return normalized lookup keys, canonical labels and explicit scopes.

    A lookup key may belong to only one canonical modifier and scope.
    Existing standard aliases and scope cannot be reassigned by a user entry.
    """
    result = {}
    for entry in standard_entries(standard) + _normalized_entries(user):
        key = normalize_role_key(entry['modifier'])
        proposed = {'modifier': ' '.join(entry['modifier'].split()),
                    'scope': entry['scope']}
        target = result.get(key, proposed)
        if (normalize_role_key(target['modifier']) != key or
                target['scope'] != proposed['scope']):
            raise DictionaryError(f'Modifier conflict: {key}')
        result[key] = target
        for alias in entry['aliases']:
            alias_key = normalize_role_key(alias)
            if alias_key in result and result[alias_key] != target:
                raise DictionaryError(f'Modifier alias conflict: {alias}')
            result[alias_key] = target
    return result


def merge_modifier_dictionaries(standard, user):
    """Historical role-only lookup interface; person labels never enter it."""
    return {k: v['modifier'] for k, v in
            merge_scoped_modifier_dictionaries(standard, user).items()
            if v['scope'] == 'role'}


def effective_snapshot_map(standard, user, snapshot_version):
    if snapshot_version == 1:
        if standard['version'] != 1 or user['version'] != 1:
            raise DictionaryError('Legacy snapshot requires version 1 dictionaries')
        return merge_modifier_dictionaries(standard, user)
    if snapshot_version == 2:
        return merge_scoped_modifier_dictionaries(standard, user)
    raise DictionaryError('Invalid modifier snapshot version')


def build_dictionary_snapshot(standard_raw, user_raw, *, snapshot_version=2):
    standard = decode_dictionary(standard_raw)
    user = empty_user_dictionary() if user_raw is None else decode_dictionary(user_raw)
    effective = effective_snapshot_map(standard, user, snapshot_version)

    def normalized(data, *, standard=False):
        if standard and data['version'] == 1:
            entries = sorted(data['entries'], key=normalize_role_key)
        else:
            entries = sorted(
                [{**entry, 'aliases': sorted(entry['aliases'], key=normalize_role_key)}
                 for entry in data['entries']], key=lambda entry: normalize_role_key(entry['modifier']))
        return {'version': data['version'], 'entries': entries}

    def record(raw, content):
        return {'version': content['version'], 'raw_sha256': digest(raw),
                'sha256': digest(canonical_bytes(content)), 'content': content}

    return {'snapshot_version': snapshot_version,
            'standard': record(standard_raw, normalized(standard, standard=True)),
            'user': {'present': False} if user_raw is None else
            {'present': True, **record(user_raw, normalized(user))},
            'effective_sha256': digest(canonical_bytes(effective))}


@dataclass(frozen=True)
class ModifierDictionary:
    modifiers: object
    person_modifiers: object
    snapshot_json: bytes

    def snapshot(self):
        return decode_dictionary(self.snapshot_json)


def load_modifier_dictionary(*, paths=None, standard_only=False):
    from .user_modifier_dictionary import read_user_bytes
    raw = (dictionary_root() / 'modifiers.json').read_bytes()
    user_raw = None if standard_only else read_user_bytes(paths)
    snapshot = build_dictionary_snapshot(raw, user_raw)
    effective = merge_scoped_modifier_dictionaries(decode_dictionary(raw),
        empty_user_dictionary() if user_raw is None else decode_dictionary(user_raw))
    return ModifierDictionary(
        MappingProxyType({k: v['modifier'] for k, v in effective.items() if v['scope'] == 'role'}),
        MappingProxyType({k: v['modifier'] for k, v in effective.items() if v['scope'] == 'person'}),
        canonical_bytes(snapshot))
