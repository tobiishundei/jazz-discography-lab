"""Registered album pages: analyses, checks, and links to recordings.

The page's own statements, the checks against session sources, and the links
are stored apart. A new analysis never replaces the one in use by itself.
"""
from datetime import datetime, timezone
from hashlib import sha256
import json
import tomllib

from jdl.paths import APP_ROOT
from .backup import backup_locked, create_backup, fingerprint
from .database import (AlbumLibraryError, album_path, connect_albums, initialize_albums,
                       transaction)
from .saved_pages import subject_type


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def software_version():
    try:
        return tomllib.loads((APP_ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    except (OSError, KeyError, ValueError):
        return None


def _rows(db, sql, values=()):
    cursor = db.execute(sql, values)
    names = [column[0] for column in cursor.description]
    return [dict(zip(names, row)) for row in cursor]


def _source(db, source_id, revision=None):
    rows = _rows(db, "SELECT * FROM album_sources WHERE album_source_id=?", (source_id,))
    if not rows:
        raise AlbumLibraryError("Unknown album source", "source_missing")
    if revision is not None and rows[0]["revision"] != revision:
        raise AlbumLibraryError("The album source changed", "changed")
    return rows[0]


# The latest check of each (analysis, session source) pair is the one in use.
_LATEST = ("c.check_id = (SELECT max(n.check_id) FROM album_checks n WHERE n.analysis_id = c.analysis_id "
           "AND n.source_document_id = c.source_document_id)")


class AlbumLibrary:
    def __init__(self, paths):
        self.path = album_path(paths)

    def exists(self):
        return self.path.exists()

    def register(self, page, *, raw, filename, dictionaries, source_id=None, name=None,
                 artist=None, url=None, check=None):
        """Add one reviewed analysis, creating its source when no id is given.

        `page` is the result without any check; `check` is described at
        `_add_check`. Returns the source id, analysis id, and what happened.
        """
        if any("session_check" in s for a in page["albums"] for s in a["sessions"]):
            raise ValueError("Register the page's own analysis, not a checked copy")
        initialize_albums(self.path)
        digest, result = sha256(raw).hexdigest(), sha256(_json(page).encode("utf-8")).hexdigest()
        now = _now()
        with transaction(self.path, write=True) as db:
            if source_id is None:
                if db.execute("SELECT 1 FROM album_sources WHERE name=?", (name,)).fetchone():
                    raise AlbumLibraryError("The name is already used", "name_used")
                source_id = db.execute("SELECT coalesce(max(album_source_id),0)+1 FROM album_sources").fetchone()[0]
                analysis_id = db.execute("SELECT coalesce(max(analysis_id),0)+1 FROM album_analyses").fetchone()[0]
                db.execute("INSERT INTO album_sources VALUES (?,?,?,?,1,?,1,?,?)",
                           (source_id, name, artist, url, analysis_id, now, now))
                status = "created"
            else:
                _source(db, source_id)
                known = db.execute("SELECT analysis_id FROM album_analyses WHERE album_source_id=? "
                                   "AND content_sha256=? AND result_sha256=?", (source_id, digest, result)).fetchone()
                analysis_id = known[0] if known else db.execute(
                    "SELECT max(analysis_id)+1 FROM album_analyses").fetchone()[0]
                status = "unchanged" if known else "added"
            if status != "unchanged":
                db.execute("INSERT INTO album_analyses VALUES (?,?,?,?,?,?,?,?,?,?)", (
                    analysis_id, source_id, digest, len(raw), filename, software_version(), _json(dictionaries),
                    result, _json({k: v for k, v in page.items() if k != "albums"}), now))
                db.executemany("INSERT INTO albums VALUES (?,?,?,?,?,?,?,?)", [
                    (analysis_id, a["anchor"], a["position"], a["title_raw"], a["label"],
                     a["catalog_number"], a["year"], _json(a)) for a in page["albums"]])
            if check is not None:
                self._add_check(db, analysis_id, **check)
        return dict(source_id=source_id, analysis_id=analysis_id, status=status)

    @staticmethod
    def _add_check(db, analysis_id, *, source_document_id, source_name, payload_sha256, results):
        """Record one check against a registered session analysis, unless it is already the latest."""
        payload = _json(results)
        latest = db.execute("SELECT payload_sha256, payload FROM album_checks WHERE analysis_id=? AND "
                            "source_document_id=? ORDER BY check_id DESC LIMIT 1",
                            (analysis_id, source_document_id)).fetchone()
        if latest == (payload_sha256, payload):
            return False
        check_id = db.execute(
            "INSERT INTO album_checks (analysis_id, source_document_id, source_name, payload_sha256, "
            "software_version, payload, checked_at) VALUES (?,?,?,?,?,?,?)",
            (analysis_id, source_document_id, source_name, payload_sha256, software_version(), payload,
             _now())).lastrowid
        db.executemany("INSERT INTO album_recording_links VALUES (?,?,?,?,?,?,?,?)", [
            (check_id, analysis_id, anchor, number, position, link["recording_id"], link["number_basis"],
             link["matrix_basis"])
            for anchor, album in results.items() for number, session in enumerate(album["sessions"], 1)
            for position, track in enumerate(session["tracks"], 1) if (link := track["recording"])])
        return True

    def add_check(self, source_id, revision, **check):
        """Check the analysis in use again; its own contents stay unchanged."""
        with transaction(self.path, write=True) as db:
            return self._add_check(db, _source(db, source_id, revision)["active_analysis_id"], **check)

    def activate(self, source_id, revision, analysis_id):
        with transaction(self.path, write=True) as db:
            _source(db, source_id, revision)
            if not db.execute("SELECT 1 FROM album_analyses WHERE album_source_id=? AND analysis_id=?",
                              (source_id, analysis_id)).fetchone():
                raise AlbumLibraryError("Unknown analysis", "source_missing")
            db.execute("UPDATE album_sources SET active_analysis_id=?, revision=revision+1, updated_at=? "
                       "WHERE album_source_id=?", (analysis_id, _now(), source_id))

    def set_enabled(self, source_id, revision, enabled):
        with transaction(self.path, write=True) as db:
            _source(db, source_id, revision)
            db.execute("UPDATE album_sources SET is_enabled=?, revision=revision+1, updated_at=? "
                       "WHERE album_source_id=?", (int(enabled), _now(), source_id))

    def delete(self, source_id, revision, typed_name):
        """Delete one source left out of search, after a verified backup."""
        with transaction(self.path, write=True) as db:
            source = _source(db, source_id, revision)
            if source["is_enabled"]:
                raise AlbumLibraryError("Exclude the source from search first", "still_enabled")
            if typed_name != source["name"]:
                raise AlbumLibraryError("The typed name differs", "name_differs")
            remaining = fingerprint(db, except_source=source_id)
            saved = backup_locked(self.path, db, reason="before-delete")
            owned = "analysis_id IN (SELECT analysis_id FROM album_analyses WHERE album_source_id=?)"
            for table in ("album_recording_links", "album_checks", "albums"):
                db.execute(f"DELETE FROM {table} WHERE {owned}", (source_id,))
            db.execute("DELETE FROM album_analyses WHERE album_source_id=?", (source_id,))
            db.execute("DELETE FROM album_sources WHERE album_source_id=?", (source_id,))
            if fingerprint(db) != remaining:
                raise AlbumLibraryError("Unexpected changes to other album sources")
        return saved

    def backup(self):
        return create_backup(self.path)

    def sources(self):
        """Sources with their analyses and the checks in use; no album contents."""
        if not self.exists():
            return []
        with transaction(self.path) as db:
            sources = _rows(db, "SELECT * FROM album_sources")
            analyses = _rows(db, "SELECT a.analysis_id, a.album_source_id, a.content_sha256, a.result_sha256, "
                                 "a.content_size_bytes, "
                                 "a.source_filename, a.software_version, a.registered_at, "
                                 "json_extract(a.page_payload, '$.index') AS album_index, "
                                 "json_extract(a.page_payload, '$.session_index') AS session_index, "
                                 "json_extract(a.page_payload, '$.subject_type') AS subject_type, "
                                 "(SELECT count(*) FROM albums b WHERE b.analysis_id=a.analysis_id) AS albums "
                                 "FROM album_analyses a ORDER BY a.analysis_id DESC")
            checks = _rows(db, "SELECT c.check_id, c.analysis_id, c.source_document_id, c.source_name, "
                               "c.payload_sha256, c.checked_at, (SELECT count(*) FROM album_recording_links l "
                               f"WHERE l.check_id=c.check_id) AS links FROM album_checks c WHERE {_LATEST} "
                               "ORDER BY c.check_id")
        for analysis in analyses:
            for name in ("album_index", "session_index"):
                analysis[name] = json.loads(analysis[name]) if analysis[name] else None
            analysis["checks"] = [c for c in checks if c["analysis_id"] == analysis["analysis_id"]]
        for source in sources:
            source["analyses"] = [a for a in analyses if a["album_source_id"] == source["album_source_id"]]
            source["active"] = next(a for a in source["analyses"]
                                    if a["analysis_id"] == source["active_analysis_id"])
            # Analyses registered before the type was recorded tell it by their address.
            source["kind"] = source["active"]["subject_type"] or subject_type(source["source_url"])
        return sorted(sources, key=lambda s: (s["name"].casefold(), s["album_source_id"]))

    def albums(self, analysis_id, anchor=None):
        """(albums in page order, checks in use) of one analysis."""
        with transaction(self.path) as db:
            where, values = ("analysis_id=?", [analysis_id]) if anchor is None else (
                "analysis_id=? AND anchor=?", [analysis_id, anchor])
            albums = [json.loads(row[0]) for row in db.execute(
                f"SELECT payload FROM albums WHERE {where} ORDER BY position", values)]
            checks = _rows(db, "SELECT c.check_id, c.source_document_id, c.source_name, c.payload_sha256, "
                               f"c.checked_at, c.payload FROM album_checks c WHERE c.analysis_id=? AND {_LATEST} "
                               "ORDER BY c.check_id", (analysis_id,))
        for check in checks:
            check["results"] = json.loads(check.pop("payload"))
        return albums, checks

    def license(self, analysis_id):
        """The page's own license lines; None for analyses made before they were read."""
        with transaction(self.path) as db:
            row = db.execute("SELECT page_payload FROM album_analyses WHERE analysis_id=?", (analysis_id,)).fetchone()
        return json.loads(row[0]).get("license") if row else None

    def titles(self, analysis_id):
        with transaction(self.path) as db:
            return {row["anchor"]: row for row in _rows(
                db, "SELECT anchor, position, title_raw FROM albums WHERE analysis_id=? ORDER BY position",
                (analysis_id,))}

    def for_recording(self, source_document_id, payload_sha256, recording_id):
        """Albums in search whose current check names this exact recording."""
        if not self.exists():
            return []
        with transaction(self.path) as db:
            return _rows(db, "SELECT DISTINCT a.analysis_id, a.anchor, a.position, a.title_raw, "
                             "json_extract(a.payload, '$.identifier_raw') AS identifier_raw, "
                             "json_extract(a.payload, '$.year_raw') AS year_raw, l.number_basis, l.matrix_basis, "
                             "s.album_source_id, s.name AS source_name "
                             "FROM album_recording_links l JOIN album_checks c USING (check_id, analysis_id) "
                             "JOIN albums a USING (analysis_id, anchor) "
                             "JOIN album_sources s ON s.active_analysis_id=a.analysis_id "
                             "WHERE l.recording_id=? AND c.source_document_id=? AND c.payload_sha256=? "
                             f"AND s.is_enabled=1 AND {_LATEST} ORDER BY s.name, a.position",
                         (recording_id, source_document_id, payload_sha256))


__all__ = ["AlbumLibrary", "AlbumLibraryError", "connect_albums", "software_version"]
