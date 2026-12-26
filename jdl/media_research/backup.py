"""Dedicated DB-only recovery for media DBs without registered artwork."""
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import os
import shutil
from pathlib import Path
import sqlite3
import tempfile

from jdl.paths import validate_local_path
from .database import (TABLES, MediaResearchError, connect_media, transaction, upgrade_media,
                       validate)


def fingerprint(db):
    results = []
    for table in TABLES:
        h = hashlib.sha256()
        count = 0
        for row in db.execute(f"SELECT * FROM {table} ORDER BY 1"):
            for value in row:
                raw = repr(value).encode("utf-8")
                h.update(len(raw).to_bytes(8, "big"))
                h.update(raw)
            count += 1
        results.append((table, count, h.hexdigest()))
    return tuple(results)


def _snapshot_locked(path, db, temporary):
    """Create a validated copy while caller reserves the media DB writer."""
    expected = fingerprint(db)
    with closing(connect_media(path)) as reader, closing(sqlite3.connect(temporary)) as dest:
        reader.backup(dest)
        validate(dest, full=True)
        if fingerprint(dest) != expected:
            raise MediaResearchError("Media backup fingerprint mismatch")
    with Path(temporary).open("rb") as stream:
        os.fsync(stream.fileno())


def _replace_rows(target, source):
    expected = fingerprint(source)
    for table in reversed(TABLES):
        target.execute(f"DELETE FROM {table}")
    for table in TABLES:
        cursor = source.execute(f"SELECT * FROM {table} ORDER BY 1")
        columns = ",".join(item[0] for item in cursor.description)
        placeholders = ",".join("?" for _ in cursor.description)
        target.executemany(f"INSERT INTO {table} ({columns}) VALUES ({placeholders})", cursor)
    validate(target, full=True)
    if fingerprint(target) != expected:
        raise MediaResearchError("Restored media data mismatch")


def _require_no_artwork(db):
    if db.execute("SELECT 1 FROM artwork_assets LIMIT 1").fetchone():
        raise MediaResearchError("Use the complete media bundle for artwork data")


def _backup_locked(path, db, *, reason):
    """Caller holds a clean BEGIN IMMEDIATE, excluding other writers."""
    directory = path.parent / "backups"
    validate_local_path(directory)
    directory.mkdir(mode=0o700, exist_ok=True)
    validate_local_path(directory)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%fZ")
    final = directory / f"{reason}-{stamp}.sqlite3"
    _require_no_artwork(db)
    fd, name = tempfile.mkstemp(prefix=".media-backup-", dir=directory)
    os.close(fd)
    temporary = Path(name)
    try:
        _snapshot_locked(path, db, temporary)
        os.link(temporary, final)  # no replacement of existing backups
        return final
    finally:
        temporary.unlink(missing_ok=True)


def create_backup(path):
    path = Path(path)
    with transaction(path, write=True) as db:
        return _backup_locked(path, db, reason="manual")


def _safe_copy(source, destination):
    if not source.is_file():
        raise MediaResearchError("Cannot open media database")
    shutil.copyfile(source, destination)


def restore_backup(path, backup_path):
    """Restore an existing sidecar explicitly, with a pre-restore backup.

    Stop JDL during restore. One target transaction; no core DB access.
    A missing or corrupt target must be dealt with explicitly, not overwritten.
    Returns the pre-restore backup path.
    """
    path, backup_path = Path(path), Path(backup_path)
    validate_local_path(path)
    validate_local_path(backup_path)
    if path.exists() and backup_path.exists() and path.samefile(backup_path):
        raise MediaResearchError("Cannot restore database from itself")
    # A version 1 backup is upgraded in a private copy; the backup stays as it is.
    with tempfile.TemporaryDirectory(prefix=".media-restore-", dir=path.parent) as tmp:
        staged = Path(tmp) / "media.sqlite3"
        _safe_copy(backup_path, staged)
        upgrade_media(staged, keep_original=False)
        with closing(connect_media(staged)) as source:
            source.execute("BEGIN")
            validate(source, full=True)
            _require_no_artwork(source)
            with transaction(path, write=True) as target:
                prior = _backup_locked(path, target, reason="before-restore")
                _replace_rows(target, source)
                return prior
