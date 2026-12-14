"""Preserve reviewed HTML as content-addressed local files, never serve it.

Linux directory descriptors and O_NOFOLLOW prevent following symlinks during
I/O. A completed temporary file is linked into place without replacement.
"""
from contextlib import contextmanager
from hashlib import sha256
import os
from pathlib import Path
import re
import stat
import uuid


@contextmanager
def local_directory(path, *, create_leaf=False):
    path = Path(path)
    if not path.is_absolute() or '..' in path.parts or path.anchor != '/':
        raise ValueError('Unsafe local directory')
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open('/', flags)
    try:
        for i, part in enumerate(path.parts[1:]):
            if create_leaf and i == len(path.parts) - 2:
                try:
                    os.mkdir(part, 0o700, dir_fd=fd)
                    os.fsync(fd)
                except FileExistsError:
                    pass
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


@contextmanager
def regular_reader(directory_fd, name):
    # Avoid opening devices, sockets, and FIFOs; recheck after opening.
    if not stat.S_ISREG(os.stat(name, dir_fd=directory_fd, follow_symlinks=False).st_mode):
        raise OSError('Not a regular file')
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                 dir_fd=directory_fd)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise OSError('Not a regular file')
        with os.fdopen(fd, 'rb', closefd=False) as stream:
            yield stream, info
    finally:
        os.close(fd)


def read_local_file(path):
    path = Path(path)
    with local_directory(path.parent) as fd:
        with regular_reader(fd, path.name) as (stream, _):
            return stream.read()


def archive_name(digest, size):
    if (not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest)
            or type(size) is not int or size < 0):
        raise ValueError('Invalid original source metadata')
    return digest + '.html'


def archive_status(html_root, digest, size):
    """Metadata-only check; presence is not a content integrity guarantee."""
    try:
        name = archive_name(digest, size)
        with local_directory(Path(html_root) / 'archive') as fd:
            with regular_reader(fd, name) as (_, info):
                return 'present' if info.st_size == size else 'unknown'
    except FileNotFoundError:
        return 'missing'
    except (OSError, ValueError):
        return 'unknown'


def preserve_original(html_root, raw, digest, size):
    """Return created/reused. On failure never remove a published original."""
    name = archive_name(digest, size)
    if len(raw) != size or sha256(raw).hexdigest() != digest:
        raise ValueError('Reviewed original does not match snapshot metadata')
    with local_directory(Path(html_root) / 'archive', create_leaf=True) as fd:
        def reuse():
            with regular_reader(fd, name) as (stream, info):
                if info.st_size != size or stream.read(size + 1) != raw:
                    raise OSError('Archived original differs from reviewed bytes')
            # An existing entry may have been published by a concurrent request.
            os.fsync(fd)
            return 'reused'

        try:
            return reuse()
        except FileNotFoundError:
            pass
        temp = '.pending-' + uuid.uuid4().hex
        temp_fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                          0o600, dir_fd=fd)
        try:
            with os.fdopen(temp_fd, 'wb') as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                os.link(temp, name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
            except FileExistsError:
                return reuse()
            os.fsync(fd)
            return 'created'
        finally:
            os.unlink(temp, dir_fd=fd)
