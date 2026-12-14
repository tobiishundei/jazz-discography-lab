"""Validated role dictionaries and deterministic analysis snapshots."""
import hashlib
import json
from dataclasses import dataclass
from types import MappingProxyType

from jdl.paths import dictionary_root


class DictionaryError(ValueError):
    """Invalid dictionary or conflicting definition."""


def normalize_role_key(value):
    if not isinstance(value, str) or not value.strip():
        raise DictionaryError("Role must be a nonempty string")
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise DictionaryError("Control characters are not allowed")
    return " ".join(value.split()).casefold()


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise DictionaryError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def decode_dictionary(raw):
    try:
        return json.loads(raw.decode('utf-8'), object_pairs_hook=_unique)
    except (UnicodeError, ValueError) as exc:
        raise DictionaryError(str(exc)) from exc


def canonical_bytes(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(',', ':'), allow_nan=False).encode('utf-8')


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def load_standard_dictionary():
    data = decode_dictionary((dictionary_root() / 'roles.json').read_bytes())
    _standard_map(data)
    return data


def _standard_map(data):
    if not isinstance(data, dict) or set(data) != {'version', 'categories'} or type(data['version']) is not int or data['version'] != 2 or not isinstance(data['categories'], dict):
        raise DictionaryError('Invalid standard dictionary')
    result = {}
    for category, roles in data['categories'].items():
        if not isinstance(roles, list):
            raise DictionaryError('Invalid category')
        for role in roles:
            key = normalize_role_key(role)
            if key in result:
                raise DictionaryError(f'Duplicate standard role: {role}')
            result[key] = {'role': role, 'category': category}
    return result


def validate_user_dictionary(data, standard):
    if not isinstance(data, dict) or set(data) != {'version', 'entries'} or type(data['version']) is not int or data['version'] != 1 or not isinstance(data['entries'], list):
        raise DictionaryError('Invalid user dictionary format/version')
    seen = set()
    for entry in data['entries']:
        if not isinstance(entry, dict) or set(entry) != {'role', 'category', 'aliases'}:
            raise DictionaryError('Invalid entry fields')
        if not isinstance(entry['category'], str) or entry['category'] not in standard['categories'] or not isinstance(entry['aliases'], list):
            raise DictionaryError('Invalid category or aliases')
        for value in [entry['role'], *entry['aliases']]:
            key = normalize_role_key(value)
            if key in seen:
                raise DictionaryError(f'Duplicate user key: {value}')
            seen.add(key)
    return data


def merge_role_dictionaries(standard, user):
    result = _standard_map(standard)
    validate_user_dictionary(user, standard)
    for entry in user['entries']:
        key = normalize_role_key(entry['role'])
        target = result.get(key, {'role': ' '.join(entry['role'].split()), 'category': entry['category']})
        if target['category'] != entry['category']:
            raise DictionaryError(f'Category conflict: {key}')
        result[key] = target
        for alias in entry['aliases']:
            alias_key = normalize_role_key(alias)
            if alias_key in result and result[alias_key] != target:
                raise DictionaryError(f'Alias conflict: {alias}')
            result[alias_key] = target
    return result


def build_dictionary_snapshot(standard_raw, user_raw):
    standard = decode_dictionary(standard_raw)
    user = decode_dictionary(user_raw) if user_raw is not None else {'version': 1, 'entries': []}
    effective = merge_role_dictionaries(standard, user)
    standard_content = {'version': 2, 'categories': {k: sorted(v, key=normalize_role_key) for k,v in standard['categories'].items()}}
    user_content = {'version': 1, 'entries': sorted([{**e, 'aliases': sorted(e['aliases'], key=normalize_role_key)} for e in user['entries']], key=lambda e: normalize_role_key(e['role']))}
    def record(raw, content):
        return {'version': content['version'], 'raw_sha256': digest(raw), 'sha256': digest(canonical_bytes(content)), 'content': content}
    return {'snapshot_version': 1, 'standard': record(standard_raw, standard_content), 'user': {'present': False} if user_raw is None else {'present': True, **record(user_raw, user_content)}, 'effective_sha256': digest(canonical_bytes(effective))}


@dataclass(frozen=True)
class RoleDictionary:
    roles: object
    snapshot_json: bytes

    def snapshot(self):
        return decode_dictionary(self.snapshot_json)


def load_role_dictionary(*, paths=None, standard_only=False):
    from .user_role_dictionary import read_user_bytes
    raw = (dictionary_root() / 'roles.json').read_bytes()
    user_raw = None if standard_only else read_user_bytes(paths)
    snapshot = build_dictionary_snapshot(raw, user_raw)
    roles = merge_role_dictionaries(decode_dictionary(raw), decode_dictionary(user_raw) if user_raw is not None else {'version': 1, 'entries': []})
    return RoleDictionary(MappingProxyType({k: MappingProxyType(v) for k,v in roles.items()}), canonical_bytes(snapshot))
