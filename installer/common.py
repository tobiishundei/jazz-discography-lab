"""Installer primitives; no application dependencies or import-time writes."""
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import tempfile

PROJECT = 'jazz-discography-lab'


def safe_path(path):
    path = Path(path)
    if not path.is_absolute() or '..' in path.parts:
        raise ValueError(f'Unsafe path: {path}')
    for part in (path, *path.parents):
        if part.is_symlink():
            raise ValueError(f'Symbolic link: {part}')
        if part != path and part.exists() and not part.is_dir():
            raise ValueError(f'Invalid ancestor: {part}')
    return path


def overlaps(a, b):
    a, b = safe_path(a), safe_path(b)
    return a.is_relative_to(b) or b.is_relative_to(a)


def validate_separation(managed, protected):
    for a in managed:
        for b in protected:
            if overlaps(a, b):
                raise ValueError(f'Overlapping paths: {a}, {b}')


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'Duplicate key: {key}')
        result[key] = value
    return result


def read_json(path):
    path = safe_path(path)
    if not stat.S_ISREG(path.stat().st_mode):
        raise ValueError(f'Not a regular file: {path}')
    return json.loads(path.read_bytes(), object_pairs_hook=unique_object)


def atomic_json(path, value):
    path = safe_path(path)
    if path.exists() and not path.is_file():
        raise ValueError(f'Not a regular file: {path}')
    fd, name = tempfile.mkstemp(prefix='.installer-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(value, stream, ensure_ascii=False, sort_keys=True, indent=2)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(name):
            os.unlink(name)


class LockBusy(BlockingIOError):
    """Only contention on the persistent installation lock."""


class RecoveryRequired(ValueError):
    """A journal must be reviewed before normal management operations."""


def _validate_lock_fd(path, fd):
    actual = os.fstat(fd)
    named = path.lstat()
    if (not stat.S_ISREG(actual.st_mode) or actual.st_uid != os.getuid()
            or actual.st_nlink != 1 or (actual.st_dev, actual.st_ino) != (named.st_dev, named.st_ino)):
        raise ValueError('Invalid or replaced installation lock')
    return actual


def _acquire_lock(fd):
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        raise LockBusy('Installation lock is busy') from exc


@contextlib.contextmanager
def exclusive_lock(path):
    """Caller supplies a persistent lock path outside all removal roots."""
    path = safe_path(path)
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        _validate_lock_fd(path, fd)
        _acquire_lock(fd)
        _validate_lock_fd(path, fd)
        yield
    finally:
        os.close(fd)


@contextlib.contextmanager
def read_only_lock(path):
    """Probe an existing lock without creating or modifying it."""
    path = safe_path(path)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        yield
        return
    try:
        _validate_lock_fd(path, fd)
        _acquire_lock(fd)
        _validate_lock_fd(path, fd)
        yield
    finally:
        os.close(fd)


def lock_busy(path):
    try:
        with read_only_lock(path):
            return False
    except LockBusy:
        return True


def relative_name(name):
    if not isinstance(name, str) or not name or '\\' in name or any(ord(c) < 32 for c in name):
        raise ValueError('Invalid distribution path')
    path = PurePosixPath(name)
    if not path.parts or path.is_absolute() or path.as_posix() != name or '..' in path.parts:
        raise ValueError(f'Invalid distribution path: {name}')
    return path


def verify_payload(root, allowed, *, installed=False):
    """Verify an extracted payload against a caller-supplied exact allowlist."""
    root = safe_path(root)
    info = read_json(root / 'distribution-info.json')
    if info['project'] != PROJECT or info['distribution_type'] != 'user' or info['manifest_version'] != 1:
        raise ValueError('Invalid distribution header')
    records = {}
    for entry in info['files']:
        name = entry['path']
        relative_name(name)
        if name in records or name not in allowed:
            raise ValueError(f'Unexpected or duplicate path: {name}')
        path = safe_path(root / name)
        if not stat.S_ISREG(path.stat().st_mode):
            raise ValueError(f'Not a regular file: {name}')
        raw = path.read_bytes()
        if len(raw) != entry['size'] or hashlib.sha256(raw).hexdigest() != entry['sha256']:
            raise ValueError(f'Payload mismatch: {name}')
        records[name] = entry
    if set(records) != set(allowed) or len(records) != info['file_count']:
        raise ValueError('Payload coverage mismatch')
    actual = set()
    for directory, dirs, files in os.walk(root, followlinks=False):
        if installed and Path(directory) == root:
            if '.venv' in dirs:
                safe_path(root / '.venv')
                dirs.remove('.venv')
        for name in dirs + files:
            path = safe_path(Path(directory) / name)
            if not path.is_dir():
                actual.add(path.relative_to(root).as_posix())
    if actual != set(records) | {'distribution-info.json'}:
        raise ValueError('Unexpected payload files')
    return info
