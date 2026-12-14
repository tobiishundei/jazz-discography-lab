"""Independent display metadata; original research rows are never modified."""
import json
from contextlib import closing
from datetime import datetime, timezone
from urllib.parse import urlsplit
from .database import connect_database
from .models import ManagementError

FIELDS = ("display_name", "display_subject_name", "display_subject_type", "display_source_url")

def _state(db, source_id):
    if not db.execute("SELECT 1 FROM source_documents WHERE source_document_id=?", (source_id,)).fetchone():
        raise ManagementError("Unknown source")
    row = db.execute("SELECT " + ",".join(FIELDS) + ",is_enabled,revision FROM source_management WHERE source_document_id=?", (source_id,)).fetchone()
    return dict(zip((*FIELDS, "is_enabled", "revision"), row or (None,None,None,None,1,0)))

def get_metadata(db_path, source_id):
    with closing(connect_database(db_path)) as db:
        return _state(db, source_id)

def list_metadata_history(db_path, source_id):
    with closing(connect_database(db_path)) as db:
        _state(db, source_id)
        return [dict(revision=r[0], operation=r[1], before_state=json.loads(r[2]), after_state=json.loads(r[3]), changed_at=r[4]) for r in db.execute("SELECT revision,operation,before_state,after_state,changed_at FROM source_management_history WHERE source_document_id=? ORDER BY revision DESC", (source_id,))]

def _validate_values(values):
    if not isinstance(values, dict) or not set(values) <= set(FIELDS):
        raise ManagementError("Invalid metadata fields")
    for key, value in values.items():
        if value is None:
            continue
        if not isinstance(value,str) or not value.strip() or len(value)> (4096 if key=="display_source_url" else 300) or any(ord(c)<32 or ord(c)==127 for c in value):
            raise ManagementError("Invalid metadata value")
        if key=="display_subject_type" and value not in ("artist","label"):
            raise ManagementError("Invalid subject type")
        if key=="display_source_url":
            try:
                u=urlsplit(value)
                valid=u.scheme in ("http","https") and bool(u.hostname) and not u.username and not u.password and not any(c.isspace() for c in value)
                _=u.port
            except ValueError:
                valid=False
            if not valid:
                raise ManagementError("Invalid URL")

def _change(db_path, source_id, expected_revision, values=None, restore_revision=None, enabled=None):
    if type(expected_revision) is not int or expected_revision<0:
        raise ManagementError("Invalid expected revision")
    with closing(connect_database(db_path, read_only=False)) as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            before=_state(db,source_id)
            if before["revision"]!=expected_revision:
                raise ManagementError("Stale revision")
            operation="edit"
            if restore_revision is not None:
                operation="restore"
                if type(restore_revision) is not int or not 0<=restore_revision<=expected_revision:
                    raise ManagementError("Invalid restore revision")
                if restore_revision==0:
                    values=dict.fromkeys(FIELDS)
                else:
                    row=db.execute("SELECT after_state FROM source_management_history WHERE source_document_id=? AND revision=?",(source_id,restore_revision)).fetchone()
                    if row is None: raise ManagementError("Unknown revision")
                    state=json.loads(row[0]); values={k:state[k] for k in FIELDS}
            if enabled is not None:
                operation = "enable" if enabled else "disable"
                after = {**before, "is_enabled": int(enabled)}
            else:
                _validate_values(values)
                after={**before,**values}
            if after==before:
                db.commit(); return dict(changed=False, **before)
            after["revision"]+=1
            now=datetime.now(timezone.utc).isoformat()
            db.execute("INSERT INTO source_management VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(source_document_id) DO UPDATE SET display_name=excluded.display_name,display_subject_name=excluded.display_subject_name,display_subject_type=excluded.display_subject_type,display_source_url=excluded.display_source_url,is_enabled=excluded.is_enabled,revision=excluded.revision,updated_at=excluded.updated_at",(source_id,*(after[k] for k in FIELDS),after["is_enabled"],after["revision"],now))
            db.execute("INSERT INTO source_management_history(source_document_id,revision,operation,before_state,after_state,changed_at) VALUES (?,?,?,?,?,?)",(source_id,after["revision"],operation,json.dumps(before,ensure_ascii=False),json.dumps(after,ensure_ascii=False),now))
            if _state(db,source_id)!=after: raise ManagementError("Readback mismatch")
            db.commit(); return dict(changed=True,**after)
        except BaseException:
            db.rollback(); raise

def edit_metadata(db_path, source_id, expected_revision, values):
    return _change(db_path,source_id,expected_revision,values)

def restore_metadata(db_path, source_id, expected_revision, restore_revision):
    if restore_revision is None: raise ManagementError("Missing restore revision")
    return _change(db_path,source_id,expected_revision,restore_revision=restore_revision)

def effective_metadata(db_path, source_id):
    """Return original and effective display metadata in one read transaction."""
    with closing(connect_database(db_path)) as db:
        db.execute('BEGIN')
        state=_state(db,source_id)
        row=db.execute("SELECT s.name,s.source_url,json_extract(d.payload,'$.subjects[0].name_raw'),json_extract(d.payload,'$.subjects[0].subject_type') FROM source_documents s JOIN common_json_documents d ON d.source_document_id=s.source_document_id AND d.common_json_document_id=s.active_common_json_document_id WHERE s.source_document_id=?",(source_id,)).fetchone()
        original=dict(zip(('display_name','display_source_url','display_subject_name','display_subject_type'),row))
        return dict(original=original,effective={k:state[k] if state[k] is not None else original[k] for k in FIELDS},state=state)


def set_enabled(db_path, source_id, expected_revision, enabled):
    if type(enabled) is not bool:
        raise ManagementError("Invalid enabled state")
    return _change(db_path, source_id, expected_revision, enabled=enabled)
