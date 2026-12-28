"""Capture exact source evidence and resolve it without mutating core storage."""
from contextlib import closing, contextmanager
import hashlib
import json
from pathlib import Path
import sqlite3

from common_json.identifiers import decode
from common_json.errors import IdentifierError
from jdl.paths import validate_local_path
from jdl.storage.database import connect_database, StorageError
from .database import MediaResearchError


class StaleRecordingError(MediaResearchError):
    """The supplied artifact is no longer the active, enabled recording."""


@contextmanager
def _core_read(path):
    path = Path(path)
    validate_local_path(path)
    with closing(connect_database(path, read_only=True)) as db:
        db.execute("BEGIN")
        yield db


def _document(payload, digest):
    if hashlib.sha256(payload.encode("utf-8")).hexdigest() != digest:
        raise MediaResearchError("Core payload hash mismatch")
    try:
        return json.loads(payload)
    except ValueError as exc:
        raise MediaResearchError("Invalid recording evidence") from exc


def _recording(document, recording_id, source_id, snapshot_id, raw_digest):
    """Check ID components of a verified payload, not a title match."""
    try:
        _, source = decode(source_id, "source_document")
        _, snapshot = decode(snapshot_id, "source_snapshot")
        _, recording = decode(recording_id, "recording")
        if snapshot != (source[0], raw_digest) or recording[:2] != snapshot:
            raise MediaResearchError("Recording identity mismatch")
        matches = [r for r in document["recordings"]
                   if r["recording_id"] == recording_id]
        if len(matches) != 1:
            raise MediaResearchError("Recording absent or ambiguous in payload")
        row = matches[0]
        if decode(row["session_id"], "session")[1] != recording[:3] or decode(
                row["recording_table_id"], "recording_table")[1] != recording[:5] or (
                type(row["row_number"]) is not int or str(row["row_number"]) != recording[5]):
            raise MediaResearchError("Recording coordinates mismatch")
        evidence = {key: row.get(key) for key in (
            "recording_id", "session_id", "recording_table_id", "row_number",
            "session_row_number", "explicit_number", "matrix_raw", "title_raw", "releases_raw")}
        for session in document.get("sessions", []):
            if session.get("session_id") == row["session_id"]:
                evidence["session_title_raw"] = session.get("title_raw")
                break
        for table in document.get("recording_tables", []):
            if table.get("recording_table_id") == row["recording_table_id"]:
                evidence["date_candidate"] = table.get("date_candidate")
                break
        return evidence
    except (IdentifierError, KeyError, TypeError, ValueError) as exc:
        raise MediaResearchError("Invalid recording evidence") from exc


def capture_recording(core_path, *, recording_id, **artifact):
    """Require the current artifact and exact hash from the registration view."""
    return capture_recordings(core_path, recording_ids=[recording_id], **artifact)[0]


def capture_recordings(core_path, *, source_document_id, artifact_id, payload_sha256, recording_ids):
    """Evidence of several recordings of one artifact, which is read only once."""
    if type(artifact_id) is not int or not 1 <= artifact_id <= 2**63-1:
        raise StaleRecordingError("Invalid artifact ID")
    try:
        with _core_read(core_path) as db:
            row = db.execute("""
                SELECT d.source_snapshot_id,d.payload_sha256,d.payload,s.name,
                       p.content_sha256
                FROM source_documents s
                JOIN common_json_documents d ON d.source_document_id=s.source_document_id
                  AND d.common_json_document_id=s.active_common_json_document_id
                JOIN source_snapshots p ON p.source_snapshot_id=d.source_snapshot_id
                LEFT JOIN source_management m ON m.source_document_id=s.source_document_id
                WHERE s.source_document_id=? AND d.common_json_document_id=?
                  AND d.payload_sha256=? AND COALESCE(m.is_enabled,1)=1
                """, (source_document_id, artifact_id, payload_sha256)).fetchone()
            if row is None:
                raise StaleRecordingError("Recording artifact changed or unavailable")
            snapshot, digest, payload, name, raw_digest = row
            document = _document(payload, digest)
            return [dict(source_document_id=source_document_id, source_snapshot_id=snapshot,
                         payload_sha256=digest, recording_id=recording_id,
                         evidence_json=json.dumps(dict(
                             _recording(document, recording_id, source_document_id, snapshot, raw_digest),
                             source_name=name), ensure_ascii=False, sort_keys=True))
                    for recording_id in recording_ids]
    except (StorageError, sqlite3.Error, OSError, ValueError) as exc:
        raise MediaResearchError("Core database unavailable") from exc


def reference_state(core_path, reference):
    """Return active / historical / disabled / missing / core_unavailable.

    Local integer artifact IDs are not durable reference keys.
    """
    try:
        with _core_read(core_path) as db:
            rows = db.execute("""
                SELECT d.common_json_document_id,s.active_common_json_document_id,
                       COALESCE(m.is_enabled,1),d.payload,p.content_sha256
                FROM common_json_documents d
                JOIN source_documents s ON s.source_document_id=d.source_document_id
                JOIN source_snapshots p ON p.source_snapshot_id=d.source_snapshot_id
                LEFT JOIN source_management m ON m.source_document_id=s.source_document_id
                WHERE d.source_document_id=? AND d.source_snapshot_id=? AND d.payload_sha256=?
                """, (reference["source_document_id"], reference["source_snapshot_id"],
                      reference["payload_sha256"])).fetchall()
            if len(rows) != 1:
                return "missing"
            artifact, active, enabled, payload, raw_digest = rows[0]
            _recording(_document(payload, reference["payload_sha256"]), reference["recording_id"],
                       reference["source_document_id"], reference["source_snapshot_id"], raw_digest)
            return "disabled" if not enabled else "active" if artifact == active else "historical"
    except (StorageError, sqlite3.Error, OSError, ValueError, MediaResearchError):
        return "core_unavailable"
