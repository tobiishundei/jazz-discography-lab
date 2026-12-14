"""Local user dictionary transactions; no research database writes."""
import fcntl
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path

from jdl.paths import resolve_paths, validate_local_path
from .role_dictionary import (DictionaryError, canonical_bytes, decode_dictionary,
                              digest, load_standard_dictionary, merge_role_dictionaries,
                              normalize_role_key, validate_user_dictionary)


def _paths(paths):
    return resolve_paths() if paths is None else paths


def read_user_bytes(paths=None):
    return read_dictionary_bytes(_paths(paths).user_role_dictionary_path)


def read_dictionary_bytes(path):
    validate_local_path(path)
    if path.exists() and not path.is_file():
        raise DictionaryError('Dictionary is not a regular file')
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _decode(raw):
    return {'version': 1, 'entries': []} if raw is None else decode_dictionary(raw)


def revision(raw):
    return 'missing' if raw is None else digest(raw)


def load_user_dictionary(paths=None):
    raw = read_user_bytes(paths)
    data = _decode(raw)
    merge_role_dictionaries(load_standard_dictionary(), data)
    return data, revision(raw)


def list_dictionary_entries(paths=None):
    user, _ = load_user_dictionary(paths)
    standard = load_standard_dictionary()
    return {'standard': standard, 'user': user}


@contextmanager
def _lock(path, stem):
    parent = path.parent
    validate_local_path(parent)
    parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock = parent / f'.{stem}.lock'
    validate_local_path(lock)
    fd = os.open(lock, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        import stat
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise DictionaryError('Invalid lock file')
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _write_temp(parent, raw, prefix):
    fd, name = tempfile.mkstemp(dir=parent, prefix=prefix)
    path = Path(name)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        if path.read_bytes() != raw:
            raise OSError('Write verification failed')
        return path
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def dictionary_transaction(change, expected_revision, *, path, backup, stem, validate):
    """Shared revision-checked, locked and backed-up dictionary write."""
    with _lock(path, stem):
        old = read_dictionary_bytes(path)
        if revision(old) != expected_revision:
            raise DictionaryError('Dictionary changed; reload before editing')
        data = change(_decode(old))
        validate(data)
        raw = canonical_bytes(data) + b'\n'
        if raw == old:
            return revision(old)
        if old is not None:
            validate_local_path(backup)
            backup.mkdir(mode=0o700, exist_ok=True)
            saved = _write_temp(backup, old, f'{stem}-')
            final = saved.with_suffix('.json')
            try:
                os.link(saved, final)
            finally:
                saved.unlink(missing_ok=True)
            _sync_directory(backup)
        temp = _write_temp(path.parent, raw, f'.{stem}-')
        try:
            if read_dictionary_bytes(path) != old:
                raise DictionaryError('Dictionary changed during save')
            os.replace(temp, path)
            _sync_directory(path.parent)
        finally:
            temp.unlink(missing_ok=True)
        return revision(raw)



def _transaction(change, expected_revision, paths):
    paths = _paths(paths)
    return dictionary_transaction(
        change, expected_revision, path=paths.user_role_dictionary_path,
        backup=paths.role_dictionary_backup_root, stem='user-roles',
        validate=lambda data: merge_role_dictionaries(load_standard_dictionary(), data))

def save_user_dictionary(data, *, expected_revision, paths=None):
    return _transaction(lambda _: data, expected_revision, paths)


def add_user_entry(entry, *, expected_revision, paths=None):
    def change(data):
        standard = load_standard_dictionary()
        validate_user_dictionary({'version': 1, 'entries': [entry]}, standard)
        key = normalize_role_key(entry['role'])
        existing = merge_role_dictionaries(standard, data)
        if key in existing and not entry['aliases']:
            raise DictionaryError('Duplicate role')
        for alias in entry['aliases']:
            if normalize_role_key(alias) in existing:
                raise DictionaryError('Duplicate or conflicting alias')
        data['entries'].append(entry)
        return data
    return _transaction(change, expected_revision, paths)


def _edit(role, entry, expected_revision, paths):
    def change(data):
        key = normalize_role_key(role)
        for i, old in enumerate(data['entries']):
            if normalize_role_key(old['role']) == key:
                if entry is None:
                    del data['entries'][i]
                else:
                    data['entries'][i] = entry
                return data
        raise DictionaryError('User entry not found')
    return _transaction(change, expected_revision, paths)


def update_user_entry(role, entry, *, expected_revision, paths=None):
    return _edit(role, entry, expected_revision, paths)


def delete_user_entry(role, *, expected_revision, paths=None):
    return _edit(role, None, expected_revision, paths)


def import_user_dictionary(raw, *, mode, expected_revision, paths=None):
    incoming = decode_dictionary(raw)
    merge_role_dictionaries(load_standard_dictionary(), incoming)
    if mode not in ('merge', 'replace'):
        raise DictionaryError('Invalid import mode')
    def change(data):
        if mode == 'replace':
            return incoming
        data['entries'].extend(incoming['entries'])
        return data
    return _transaction(change, expected_revision, paths)


def export_user_dictionary(paths=None):
    data, _ = load_user_dictionary(paths)
    return canonical_bytes(data) + b'\n'
