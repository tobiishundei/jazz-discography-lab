"""Atomic document registration and ordered batch processing."""
import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from .database import connect_database, StorageError
from .document_input import read_input, InvalidInput, UnsupportedInput
from .models import ImportResult, BatchResult


class Conflict(ValueError):
    pass


def import_document(db_path, json_path, *, progress=None):
    path = str(json_path)
    if progress is not None:
        progress('RP-03')
    try:
        raw, text, s, t, digest = read_input(json_path)
    except UnsupportedInput as exc:
        return ImportResult('rejected_unsupported', path, error=str(exc))
    except InvalidInput as exc:
        return ImportResult('rejected_invalid', path, error=str(exc))
    if progress is not None:
        progress('RP-04')
    base = dict(path=path, source_document_id=s[0], source_snapshot_id=t[0], payload_sha256=digest, payload_size_bytes=len(raw))
    try:
        with closing(connect_database(db_path, read_only=False)) as db:
            db.execute('BEGIN IMMEDIATE')
            try:
                result = _register(db, raw, text, s, t, digest, base)
                db.commit()
                return result
            except BaseException:
                db.rollback()
                raise
    except Conflict as exc:
        return ImportResult('rejected_conflict', **base, error=str(exc))
    except (sqlite3.Error, StorageError) as exc:
        return ImportResult('failed_storage', **base, error=str(exc))


def _register(db, raw, text, s, t, digest, base):
    source = db.execute('SELECT source_document_id, source_document_key, name, source_url, active_common_json_document_id, registered_at FROM source_documents WHERE source_document_id=?', (s[0],)).fetchone()
    snapshot = db.execute('SELECT source_snapshot_id, source_document_id, content_sha256, content_size_bytes, media_type, source_filename, source_url, registered_at FROM source_snapshots WHERE source_snapshot_id=?', (t[0],)).fetchone()
    if source is not None and source[:4] != s:
        raise Conflict('Source metadata mismatch')
    if snapshot is not None and snapshot[:-1] != t:
        raise Conflict('Snapshot metadata mismatch')
    if db.execute('SELECT 1 FROM source_documents WHERE source_document_key=? AND source_document_id<>?', (s[1], s[0])).fetchone():
        raise Conflict('Source key collision')
    if db.execute('SELECT 1 FROM source_snapshots WHERE source_document_id=? AND content_sha256=? AND source_snapshot_id<>?', (s[0], t[2], t[0])).fetchone():
        raise Conflict('Snapshot hash collision')
    existing = db.execute('SELECT common_json_document_id, source_snapshot_id, source_document_id, schema_version, identifier_encoding_version, payload_sha256, payload_size_bytes, software_version, generator_revision, payload FROM common_json_documents WHERE source_snapshot_id=? AND payload_sha256=?', (t[0], digest)).fetchone()
    expected = (t[0], s[0], json.loads(text)['schema_version'], 'v1', digest, len(raw), None, None, text)
    if existing is not None:
        stored = existing[-1].encode('utf-8')
        if hashlib.sha256(stored).hexdigest() != existing[5] or len(stored) != existing[6]:
            raise StorageError('Stored payload integrity mismatch')
        if existing[1:] != expected or existing[-1].encode('utf-8') != raw:
            raise Conflict('Existing payload or provenance mismatch')
        return ImportResult('skipped_duplicate', **base, common_json_document_id=existing[0], active=source[4] == existing[0])
    maximum = db.execute('SELECT MAX(common_json_document_id) FROM common_json_documents').fetchone()[0]
    number = max(0, maximum or 0) + 1
    if number > 2**63-1:
        raise StorageError('Document ID exhausted')
    now = datetime.now(timezone.utc).isoformat(timespec='microseconds').replace('+00:00', 'Z')
    if source is None:
        db.execute('INSERT INTO source_documents VALUES (?, ?, ?, ?, ?, ?)', (*s, now, number))
    if snapshot is None:
        db.execute('INSERT INTO source_snapshots VALUES (?, ?, ?, ?, ?, ?, ?, ?)', (*t, now))
    db.execute('INSERT INTO common_json_documents VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)', (number, *expected, now))
    actual = db.execute('SELECT * FROM common_json_documents WHERE common_json_document_id=?', (number,)).fetchone()
    if actual != (number, *expected, now) or actual[9].encode('utf-8') != raw or hashlib.sha256(actual[9].encode('utf-8')).hexdigest() != digest:
        raise StorageError('Payload readback mismatch')
    active = number if source is None else source[4]
    if db.execute('SELECT source_document_id, source_document_key, name, source_url, active_common_json_document_id, registered_at FROM source_documents WHERE source_document_id=?', (s[0],)).fetchone() != (*s, active, now if source is None else source[5]):
        raise StorageError('Source readback mismatch')
    if db.execute('SELECT source_snapshot_id, source_document_id, content_sha256, content_size_bytes, media_type, source_filename, source_url, registered_at FROM source_snapshots WHERE source_snapshot_id=?', (t[0],)).fetchone() != (*t, now if snapshot is None else snapshot[-1]):
        raise StorageError('Snapshot readback mismatch')
    status = 'imported_new_source' if source is None else 'imported_new_snapshot' if snapshot is None else 'imported_new_document'
    return ImportResult(status, **base, common_json_document_id=number, active=active == number, inserted=dict(source_documents=int(source is None), source_snapshots=int(snapshot is None), common_json_documents=1))


def import_documents(db_path, json_paths):
    paths = list(json_paths)
    results = []
    for i, path in enumerate(paths):
        try:
            result = import_document(db_path, path)
        except Exception as exc:
            return BatchResult(results, [str(p) for p in paths[i:]], type(exc).__name__)
        results.append(result)
        if result.status == 'failed_storage':
            return BatchResult(results, [str(p) for p in paths[i+1:]])
    return BatchResult(results, [])
