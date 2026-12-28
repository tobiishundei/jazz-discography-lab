"""Verified SQLite backups, with the source writer reserved throughout."""
import hashlib
import sqlite3
import tempfile
import os
from contextlib import closing
from pathlib import Path
from datetime import datetime, timezone
from .database import connect_database, _connect, _validate, StorageError

TABLES = ('source_documents', 'source_snapshots', 'common_json_documents', 'source_management', 'source_management_history')

def fingerprint(db, *, source_id=None, exclude=False):
    result = []
    for table in TABLES:
        sql = f'SELECT * FROM {table}'
        args = ()
        if source_id is not None:
            sql += ' WHERE source_document_id ' + ('!=' if exclude else '=') + ' ?'
            args = (source_id,)
        sql += ' ORDER BY 1'
        h = hashlib.sha256(); count = 0
        for row in db.execute(sql, args):
            for value in row:
                data = repr(value).encode('utf-8')
                h.update(len(data).to_bytes(8, 'big')); h.update(data)
            count += 1
        result.append((table, count, h.hexdigest()))
    return tuple(result)

def verify(db):
    _validate(db)
    if db.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
        raise StorageError('Integrity check failed')

def snapshot_locked(path, db, temporary):
    """Write a verified copy while the caller holds BEGIN IMMEDIATE."""
    expected = fingerprint(db)
    with closing(_connect(Path(path), 'ro')) as reader, closing(sqlite3.connect(temporary)) as dest:
        reader.backup(dest)
        verify(dest)
        if fingerprint(dest) != expected:
            raise StorageError('Backup data mismatch')
    with Path(temporary).open('rb') as stream:
        os.fsync(stream.fileno())

def backup_locked(path, db, *, reason):
    """Caller holds BEGIN IMMEDIATE, with no uncommitted changes."""
    if not db.in_transaction or reason not in ('manual', 'before-delete', 'before-restore'):
        raise StorageError('Invalid backup request')
    path = Path(path).resolve()
    directory = path.parent / 'backups'
    directory.mkdir(mode=0o700, exist_ok=True)
    if directory.is_symlink() or not directory.is_dir():
        raise StorageError('Invalid backup directory')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S-%fZ')
    final = directory / f'{reason}-{stamp}.sqlite3'
    fd, name = tempfile.mkstemp(prefix='.backup-', dir=directory)
    os.close(fd)
    temporary = Path(name)
    try:
        snapshot_locked(path, db, temporary)
        os.link(temporary, final)
        return final
    finally:
        temporary.unlink(missing_ok=True)

def create_backup(path):
    with closing(connect_database(path, read_only=False)) as db:
        db.execute('BEGIN IMMEDIATE')
        try:
            return backup_locked(path, db, reason='manual')
        finally:
            db.rollback()
