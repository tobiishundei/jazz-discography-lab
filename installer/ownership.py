"""Inventory primitives for installer-owned trees. Never follow symlinks."""
import hashlib
import os
import stat
from pathlib import Path

from .common import safe_path


def inventory(root):
    """Record paths, types and contents; reject foreign owners and mounts."""
    root = safe_path(root)
    result = {}
    if not root.exists():
        return result
    base = root.lstat()
    if not stat.S_ISDIR(base.st_mode) or base.st_uid != os.getuid() or os.path.ismount(root):
        raise ValueError(f'Unsafe inventory root: {root}')
    def visit(directory):
        for path in sorted(directory.iterdir()):
            info = path.lstat()
            if info.st_uid != os.getuid() or info.st_dev != base.st_dev or os.path.ismount(path):
                raise ValueError(f'Foreign owner or mount: {path}')
            key = path.relative_to(root).as_posix()
            if stat.S_ISLNK(info.st_mode):
                result[key] = ['link', os.readlink(path)]
            elif stat.S_ISDIR(info.st_mode):
                result[key] = ['directory']
                visit(path)
            elif stat.S_ISREG(info.st_mode):
                digest = hashlib.sha256()
                fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                with os.fdopen(fd, 'rb') as stream:
                    actual = os.fstat(stream.fileno())
                    if not stat.S_ISREG(actual.st_mode) or (actual.st_dev, actual.st_ino) != (info.st_dev, info.st_ino):
                        raise ValueError(f'Changed file: {path}')
                    for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                        digest.update(chunk)
                result[key] = ['file', digest.hexdigest()]
            else:
                raise ValueError(f'Unsupported file type: {path}')
    visit(root)
    return result


def verify_inventory(root, expected):
    if not safe_path(root).is_dir() or inventory(root) != expected:
        raise ValueError(f'Ownership inventory mismatch: {root}')


def remove_verified_tree(root, expected):
    """Remove a verified tree without following internal symlinks.

    Caller must hold the installation lock and exclude protected roots.
    Refuse platforms without descriptor-based rmtree support.
    """
    import shutil

    root = safe_path(root)
    if not shutil.rmtree.avoids_symlink_attacks:
        raise RuntimeError('Safe tree removal unavailable')
    if root == root.parent:
        raise ValueError('Cannot remove filesystem root')
    verify_inventory(root, expected)
    # rmtree unlinks symlinks and hardlinks without modifying their targets.
    shutil.rmtree(root)
