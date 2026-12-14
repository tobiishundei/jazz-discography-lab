"""Explicit offline restoration of a compatible research database."""
import argparse
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from .backup import TABLES, backup_locked, fingerprint, verify
from .database import StorageError, connect_database


def _check_path(path):
    path = Path(path).absolute()
    if path.is_symlink() or not path.is_file():
        raise StorageError(f'Not a regular database file: {path}')
    for suffix in ('-journal', '-wal', '-shm'):
        sidecar = Path(str(path) + suffix)
        if sidecar.exists() or sidecar.is_symlink():
            raise StorageError(f'SQLite sidecar exists: {sidecar}')
    return path.resolve()


def restore_database(path, backup):
    """Restore all five tables atomically; caller must stop all DB users."""
    path, backup = _check_path(path), _check_path(backup)
    if path.samefile(backup):
        raise StorageError('Source and destination must differ')
    with closing(connect_database(backup)) as source:
        source.execute('BEGIN')
        verify(source)
        expected = fingerprint(source)
        with closing(connect_database(path, read_only=False)) as target:
            target.execute('BEGIN IMMEDIATE')
            try:
                saved = backup_locked(path, target, reason='before-restore')
                print(f'Pre-restore backup: {saved}', flush=True)
                for table in reversed(TABLES):
                    target.execute(f'DELETE FROM {table}')
                for table in TABLES:
                    rows = source.execute(f'SELECT * FROM {table}')
                    placeholders = ','.join('?' for _ in rows.description)
                    target.executemany(f'INSERT INTO {table} VALUES ({placeholders})', rows)
                verify(target)
                if fingerprint(target) != expected:
                    raise StorageError('Restored data mismatch')
                target.commit()
            except BaseException:
                target.rollback()
                raise
    return saved


def main(argv=None):
    parser = argparse.ArgumentParser(description='Restore a schema v2 database. Stop Web UI and all other database users first.')
    parser.add_argument('--db', required=True, type=Path)
    parser.add_argument('--backup', required=True, type=Path)
    parser.add_argument('--confirm', required=True, choices=['RESTORE'])
    args = parser.parse_args(argv)
    try:
        print(f'Destination: {args.db.absolute()}')
        print(f'Restore source: {args.backup.absolute()}')
        restore_database(args.db, args.backup)
    except (StorageError, sqlite3.Error, OSError) as exc:
        print(f'Restore failed: {exc}', file=sys.stderr)
        return 1
    print('Restore PASS')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
