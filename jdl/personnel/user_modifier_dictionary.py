"""Local modifier dictionary management using the role dictionary write mechanism."""
from jdl.paths import resolve_paths
from .role_dictionary import DictionaryError, canonical_bytes, decode_dictionary, normalize_role_key
from .modifier_dictionary import (empty_user_dictionary, load_standard_dictionary,
    merge_scoped_modifier_dictionaries, validate_user_dictionary, as_version2)
from .user_role_dictionary import dictionary_transaction, read_dictionary_bytes, revision


def _paths(paths):
    return resolve_paths() if paths is None else paths


def read_user_bytes(paths=None):
    return read_dictionary_bytes(_paths(paths).user_modifier_dictionary_path)


def _validate(data):
    return merge_scoped_modifier_dictionaries(load_standard_dictionary(), data)


def load_user_dictionary(paths=None):
    raw = read_user_bytes(paths)
    data = empty_user_dictionary() if raw is None else decode_dictionary(raw)
    _validate(data)
    return data, revision(raw)


def list_dictionary_entries(paths=None):
    user, _ = load_user_dictionary(paths)
    return {'standard': load_standard_dictionary(), 'user': user}


def _transaction(change, expected_revision, paths):
    paths = _paths(paths)
    return dictionary_transaction(change, expected_revision,
        path=paths.user_modifier_dictionary_path,
        backup=paths.modifier_dictionary_backup_root, stem='user-modifiers',
        validate=_validate)


def save_user_dictionary(data, *, expected_revision, paths=None):
    return _transaction(lambda _: data, expected_revision, paths)


def _entry_for_write(data, entry, *, previous=None):
    """Upgrade only on an explicit scoped edit, retaining all old terms."""
    if not isinstance(entry, dict):
        raise DictionaryError('Invalid modifier entry')
    if data['version'] == 2 or 'scope' in entry:
        data = as_version2(data)
        entry = {**entry, 'scope': entry.get('scope',
                    previous.get('scope', 'role') if previous else 'role')}
    validate_user_dictionary({'version': data['version'], 'entries': [entry]})
    return data, entry


def add_user_entry(entry, *, expected_revision, paths=None):
    def change(data):
        data, new = _entry_for_write(data, entry)
        existing = _validate(data)
        if normalize_role_key(new['modifier']) in existing and not new['aliases']:
            raise DictionaryError('Duplicate modifier')
        if any(normalize_role_key(alias) in existing for alias in new['aliases']):
            raise DictionaryError('Duplicate or conflicting modifier alias')
        data['entries'].append(new)
        return data
    return _transaction(change, expected_revision, paths)


def _edit(modifier, entry, expected_revision, paths):
    def change(data):
        key = normalize_role_key(modifier)
        for index, old in enumerate(data['entries']):
            if normalize_role_key(old['modifier']) == key:
                if entry is None:
                    del data['entries'][index]
                else:
                    data, new = _entry_for_write(data, entry, previous=old)
                    data['entries'][index] = new
                return data
        raise DictionaryError('User modifier not found')
    return _transaction(change, expected_revision, paths)


def update_user_entry(modifier, entry, *, expected_revision, paths=None):
    return _edit(modifier, entry, expected_revision, paths)


def delete_user_entry(modifier, *, expected_revision, paths=None):
    return _edit(modifier, None, expected_revision, paths)


def preview_import(raw, *, mode, expected_revision, paths=None):
    incoming = decode_dictionary(raw)
    _validate(incoming)
    current, current_revision = load_user_dictionary(paths)
    if current_revision != expected_revision:
        raise DictionaryError('Dictionary changed; reload before editing')
    result = _import_result(current, incoming, mode)
    _validate(result)
    return result


def _import_result(current, incoming, mode):
    if mode == 'replace':
        return incoming
    if mode == 'merge':
        if 2 in (current['version'], incoming['version']):
            current, incoming = as_version2(current), as_version2(incoming)
        return {'version': current['version'], 'entries': [*current['entries'], *incoming['entries']]}
    raise DictionaryError('Invalid import mode')


def import_user_dictionary(raw, *, mode, expected_revision, paths=None):
    incoming = decode_dictionary(raw)
    _validate(incoming)
    return _transaction(lambda current: _import_result(current, incoming, mode),
                        expected_revision, paths)


def export_user_dictionary(paths=None):
    data, _ = load_user_dictionary(paths)
    return canonical_bytes(data) + b'\n'
