"""Metadata-only queries and explicit active-document selection."""
from contextlib import closing
from .database import connect_database, StorageError, SCHEMA_VERSION, APPLICATION_ID
from .models import ManagementError


def _rows(db, sql, params=()):
    cursor = db.execute(sql, params)
    return [dict(zip((c[0] for c in cursor.description), row)) for row in cursor]


def get_database_status(db_path):
    with closing(connect_database(db_path)) as db:
        db.execute('BEGIN')
        return dict(path=str(db_path), schema_version=SCHEMA_VERSION, application_id=APPLICATION_ID, counts={table: db.execute('SELECT COUNT(*) FROM ' + table).fetchone()[0] for table in ('source_documents', 'source_snapshots', 'common_json_documents')})


def list_sources(db_path):
    with closing(connect_database(db_path)) as db:
        return _rows(db, 'SELECT * FROM source_documents ORDER BY source_document_id')


def list_snapshots(db_path, source_document_id):
    with closing(connect_database(db_path)) as db:
        return _rows(db, 'SELECT * FROM source_snapshots WHERE source_document_id=? ORDER BY source_snapshot_id', (source_document_id,))


def list_documents(db_path, source_document_id):
    with closing(connect_database(db_path)) as db:
        return _rows(db, 'SELECT d.common_json_document_id, d.source_snapshot_id, d.source_document_id, d.schema_version, d.identifier_encoding_version, d.payload_sha256, d.payload_size_bytes, d.software_version, d.generator_revision, d.registered_at, (d.common_json_document_id=s.active_common_json_document_id) AS active FROM common_json_documents d JOIN source_documents s USING(source_document_id) WHERE d.source_document_id=? ORDER BY d.common_json_document_id', (source_document_id,))


def activate_document(db_path, source_document_id, common_json_document_id):
    if type(common_json_document_id) is not int or not 1 <= common_json_document_id <= 2**63-1:
        raise ManagementError('Invalid document ID')
    with closing(connect_database(db_path, read_only=False)) as db:
        db.execute('BEGIN IMMEDIATE')
        try:
            row = db.execute('SELECT active_common_json_document_id FROM source_documents WHERE source_document_id=?', (source_document_id,)).fetchone()
            if row is None or not db.execute('SELECT 1 FROM common_json_documents WHERE source_document_id=? AND common_json_document_id=?', (source_document_id, common_json_document_id)).fetchone():
                raise ManagementError('Unknown source or document not owned by source')
            changed = row[0] != common_json_document_id
            if changed:
                db.execute('UPDATE source_documents SET active_common_json_document_id=? WHERE source_document_id=?', (common_json_document_id, source_document_id))
            actual = db.execute('SELECT active_common_json_document_id FROM source_documents WHERE source_document_id=?', (source_document_id,)).fetchone()
            if actual != (common_json_document_id,):
                raise StorageError('Active document readback mismatch')
            db.commit()
            return dict(source_document_id=source_document_id, previous_document_id=row[0], common_json_document_id=common_json_document_id, changed=changed)
        except BaseException:
            db.rollback()
            raise
