"""Verified copies of the album database, and explicit offline restoration."""
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import os
from pathlib import Path
import sqlite3
import tempfile

from jdl.paths import validate_local_path
from .database import TABLES, AlbumLibraryError, connect_albums, transaction, validate


def fingerprint(db, *, except_source=None):
    """Count and hash of every table, optionally leaving out one source."""
    kept = {"album_sources": "album_source_id != :s", "album_analyses": "album_source_id != :s"}
    others = "analysis_id IN (SELECT analysis_id FROM album_analyses WHERE album_source_id != :s)"
    results = []
    for table, order in TABLES.items():
        where = " WHERE " + kept.get(table, others) if except_source is not None else ""
        digest, count = sha256(), 0
        for row in db.execute(f"SELECT * FROM {table}{where} ORDER BY {order}",
                              {"s": except_source} if where else {}):
            raw = repr(row).encode("utf-8")
            digest.update(len(raw).to_bytes(8, "big") + raw)
            count += 1
        results.append((table, count, digest.hexdigest()))
    return tuple(results)


def snapshot_locked(path, db, temporary):
    """Write a verified copy while the caller holds BEGIN IMMEDIATE."""
    expected = fingerprint(db)
    with closing(connect_albums(path)) as reader, closing(sqlite3.connect(temporary)) as copy:
        reader.backup(copy)
        validate(copy, full=True)
        if fingerprint(copy) != expected:
            raise AlbumLibraryError("Album backup differs from the database")
    with Path(temporary).open("rb") as stream:
        os.fsync(stream.fileno())


def backup_locked(path, db, *, reason):
    """Caller holds a clean BEGIN IMMEDIATE, excluding other writers."""
    if reason not in ("manual", "before-delete", "before-restore") or not db.in_transaction:
        raise AlbumLibraryError("Invalid backup request")
    directory = Path(path).parent / "backups"
    validate_local_path(directory)
    directory.mkdir(mode=0o700, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%fZ")
    final = directory / f"{reason}-{stamp}.sqlite3"
    fd, name = tempfile.mkstemp(prefix=".backup-", dir=directory)
    os.close(fd)
    temporary = Path(name)
    try:
        snapshot_locked(path, db, temporary)
        os.link(temporary, final)  # never replaces an existing backup
        return final
    finally:
        temporary.unlink(missing_ok=True)


def create_backup(path):
    with transaction(path, write=True) as db:
        return backup_locked(path, db, reason="manual")


def restore_backup(path, backup):
    """Replace all rows from a verified backup. Stop JDL first.

    The current contents are backed up before anything changes, and a failure
    leaves them as they were. Returns the path of that backup.
    """
    path, backup = Path(path), Path(backup)
    if path.exists() and backup.exists() and path.samefile(backup):
        raise AlbumLibraryError("Cannot restore the database from itself")
    for item in (path, backup):
        for suffix in ("-journal", "-wal", "-shm"):
            if Path(str(item) + suffix).exists():
                raise AlbumLibraryError(f"SQLite sidecar exists: {item}{suffix}")
    with transaction(backup) as source:
        validate(source, full=True)
        expected = fingerprint(source)
        with transaction(path, write=True) as target:
            saved = backup_locked(path, target, reason="before-restore")
            for table in reversed(TABLES):
                target.execute(f"DELETE FROM {table}")
            for table, order in TABLES.items():
                rows = source.execute(f"SELECT * FROM {table} ORDER BY {order}")
                target.executemany(f"INSERT INTO {table} VALUES ({','.join('?' for _ in rows.description)})", rows)
            validate(target, full=True)
            if fingerprint(target) != expected:
                raise AlbumLibraryError("Restored album data mismatch")
        return saved
