"""Delete one disabled source after a verified full database backup."""
from contextlib import closing
from .database import connect_database
from .models import ManagementError
from .metadata import _state
from .backup import fingerprint, backup_locked, verify

def _preview(db, source_id):
    state = _state(db, source_id)
    name = db.execute('SELECT name FROM source_documents WHERE source_document_id=?', (source_id,)).fetchone()[0]
    return dict(source_id=source_id, name=state['display_name'] or name,
                enabled=bool(state['is_enabled']), revision=state['revision'],
                fingerprint=fingerprint(db, source_id=source_id))

def deletion_preview(path, source_id):
    with closing(connect_database(path)) as db:
        db.execute('BEGIN')
        return _preview(db, source_id)

def delete_source(path, source_id, *, expected, typed_name, acknowledged):
    with closing(connect_database(path, read_only=False)) as db:
        db.execute('BEGIN IMMEDIATE')
        try:
            current = _preview(db, source_id)
            if current['enabled'] or acknowledged is not True or typed_name != current['name'] or current != expected:
                raise ManagementError('Invalid or stale deletion confirmation')
            remaining = fingerprint(db, source_id=source_id, exclude=True)
            backup = backup_locked(path, db, reason='before-delete')
            for table in ('source_management_history', 'source_management', 'common_json_documents', 'source_snapshots', 'source_documents'):
                db.execute(f'DELETE FROM {table} WHERE source_document_id=?', (source_id,))
            verify(db)
            if fingerprint(db) != remaining:
                raise ManagementError('Unexpected changes to other sources')
            db.commit()
            return backup
        except BaseException:
            db.rollback()
            raise
