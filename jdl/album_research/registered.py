"""Session sources already registered in the core database (read only)."""
from collections import defaultdict
from contextlib import closing
import json

from jdl.storage import connect_database
from .cross_check import recording_row
from .page import AlbumPageError, clean


def session_sources(database):
    """Every registered source with the analysis it currently uses."""
    with closing(connect_database(database)) as db:
        rows = db.execute(
            "SELECT s.source_document_id, COALESCE(m.display_name, s.name), d.common_json_document_id, "
            "d.payload_sha256, COALESCE(m.is_enabled, 1), n.content_sha256, "
            "COALESCE(m.display_source_url, s.source_url), d.source_snapshot_id FROM source_documents s "
            "JOIN common_json_documents d ON d.common_json_document_id=s.active_common_json_document_id "
            "JOIN source_snapshots n ON n.source_snapshot_id=d.source_snapshot_id "
            "LEFT JOIN source_management m ON m.source_document_id=s.source_document_id").fetchall()
    return {row[0]: dict(source_document_id=row[0], name=row[1], artifact=row[2], payload_sha256=row[3],
                         is_enabled=bool(row[4]), content_sha256=row[5], url=row[6],
                         source_snapshot_id=row[7])
            for row in sorted(rows, key=lambda row: row[1].casefold())}


def document_hash(database, document_id):
    with closing(connect_database(database)) as db:
        row = db.execute("SELECT payload_sha256 FROM common_json_documents WHERE common_json_document_id=?",
                         (document_id,)).fetchone()
    return row and row[0]


def read_registered(database, source_id):
    """(payload hash, tables) in the same form as `read_session_page`."""
    with closing(connect_database(database)) as db:
        row = db.execute(
            "SELECT d.payload_sha256, d.payload FROM source_documents s JOIN common_json_documents d "
            "ON d.common_json_document_id=s.active_common_json_document_id "
            "WHERE s.source_document_id=?", (source_id,)).fetchone()
    if row is None:
        raise AlbumPageError("session_source_missing")
    document = json.loads(row[1])
    sessions = {item["session_id"]: item for item in document["sessions"]}
    links = {item["recording_table_id"]: item for item in document["personnel_links"]}
    releases, recordings = defaultdict(list), defaultdict(list)
    for block in document["metadata_blocks"]:
        if block["block_type"] == "releases":
            releases[block["session_id"]].append(clean(block["text_raw"]))
    for item in document["recordings"]:
        recordings[item["recording_table_id"]].append(recording_row(item, item["recording_id"]))
    tables = []
    for table in document["recording_tables"]:
        session = sessions[table["session_id"]]
        link = links.get(table["recording_table_id"], {})
        tables.append(dict(
            source_id=session["source_session_id"], title_raw=session["title_raw"],
            table_number=table["table_number"],
            date_place_raw=(table["date_candidate"] or {}).get("text_raw"),
            personnel_text=link.get("target_text_raw"), personnel_status=link.get("link_status"),
            releases=releases[table["session_id"]], recordings=recordings[table["recording_table_id"]]))
    if not tables:
        raise AlbumPageError("sessions_structure")
    return row[0], tables
