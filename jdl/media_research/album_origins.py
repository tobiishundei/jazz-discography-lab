"""Editions registered from, or tied to, a release stated on an album page.

An origin records what the page stated at that time. It stays when the album
source is changed or deleted, and it never changes the edition by itself.
"""
import json

from .database import MediaResearchError, transaction
from .references import capture_recordings
from .repository import _dicts, _now, _row, _text, _values

_FIELDS = ("title", "artist", "label", "catalog_number", "medium", "release_year", "notes")


class AlreadyRegisteredError(MediaResearchError):
    """The same stated release already has an edition."""


class RegistrationChangedError(MediaResearchError):
    """Something was added or edited after the registration."""


class AlbumOrigins:
    def __init__(self, media_repository):
        self.repository = media_repository
        self.path = media_repository.path

    @staticmethod
    def _insert(db, edition_id, *, source_url, anchor, release_kind, release_raw, content_sha256, evidence):
        return db.execute(
            "INSERT INTO edition_album_origins (edition_id,source_url,anchor,release_kind,release_raw,"
            "content_sha256,evidence_json,created_at) VALUES (?,?,?,?,?,?,?,?)",
            (edition_id, _text(source_url, required=True), _text(anchor, required=True), release_kind,
             _text(release_raw), content_sha256,
             json.dumps(evidence, ensure_ascii=False, sort_keys=True), _now())).lastrowid

    def for_album(self, source_url, anchor):
        """Origins of one album with their editions."""
        if not self.path.exists():
            return []
        with transaction(self.path) as db:
            return _dicts(db.execute(
                "SELECT o.*, e.title, e.artist, e.label, e.catalog_number FROM edition_album_origins o "
                "JOIN editions e USING (edition_id) WHERE o.source_url=? AND o.anchor=? ORDER BY o.origin_id",
                (source_url, anchor)))

    def register(self, edition, origin, *, tracks=(), artifact=None, again=False):
        """Create an edition, its tracks and candidate links in one transaction.

        `tracks` are (title, notes, recording id or None, evidence text). Disc and
        track numbers stay empty, because the page does not state the album's order.
        Every link needs review; none is confirmed here.
        """
        if set(edition) - set(_FIELDS) or "title" not in edition:
            raise MediaResearchError("Invalid new edition")
        repository = self.repository
        linked = [row[2] for row in tracks if row[2]]
        references = {ref["recording_id"]: ref for ref in capture_recordings(
            repository.core_path, recording_ids=linked, **artifact)} if linked else {}
        with transaction(self.path, write=True) as db:
            if not again and db.execute(
                    "SELECT 1 FROM edition_album_origins WHERE source_url=? AND anchor=? AND release_kind=? "
                    "AND release_raw IS ?", (origin["source_url"], origin["anchor"], origin["release_kind"],
                                             origin["release_raw"])).fetchone():
                raise AlreadyRegisteredError("This release is already registered")
            edition_id = repository._insert("editions", _values(
                "editions", {key: edition.get(key) for key in _FIELDS}), db)
            track_ids = []
            for title, notes, recording_id, evidence in tracks:
                track_ids.append(repository._insert("edition_tracks", _values("edition_tracks", dict(
                    title=title, edition_id=edition_id, disc_number=None, track_number=None, notes=notes)), db))
                if recording_id:
                    repository._insert_link(db, track_ids[-1], references[recording_id], _values(
                        "recording_media_links", dict(confirmation="needs_review", evidence=evidence, notes=None)))
            self._insert(db, edition_id, **dict(origin, evidence=dict(
                origin["evidence"], created=True, track_ids=track_ids)))
            return edition_id

    def link(self, edition_id, origin):
        """Tie an existing edition to an album. The edition is not changed."""
        with transaction(self.path, write=True) as db:
            _row(db, "editions", "edition_id", edition_id)
            if db.execute("SELECT 1 FROM edition_album_origins WHERE edition_id=? AND source_url=? AND anchor=?",
                          (edition_id, origin["source_url"], origin["anchor"])).fetchone():
                raise AlreadyRegisteredError("This edition is already tied to the album")
            return self._insert(db, edition_id, **dict(origin, evidence=dict(origin["evidence"], created=False)))

    def unlink(self, origin_id):
        """Forget only the tie; the edition, tracks and recording links stay."""
        with transaction(self.path, write=True) as db:
            row = _row(db, "edition_album_origins", "origin_id", origin_id)
            db.execute("DELETE FROM edition_album_origins WHERE origin_id=?", (origin_id,))
            return row["edition_id"]

    @staticmethod
    def _untouched(db, edition_id):
        """The registered track ids, or None once anything was added or edited."""
        origins = _dicts(db.execute("SELECT * FROM edition_album_origins WHERE edition_id=?", (edition_id,)))
        if len(origins) != 1:
            return None
        origin, evidence = origins[0], json.loads(origins[0]["evidence_json"])
        if evidence.get("created") is not True:
            return None
        edition = _row(db, "editions", "edition_id", edition_id)
        tracks = _dicts(db.execute("SELECT * FROM edition_tracks WHERE edition_id=? ORDER BY track_id", (edition_id,)))
        ids = [track["track_id"] for track in tracks]
        changed = (ids != evidence["track_ids"]
                   or any(row["updated_at"] != row["created_at"] or row["created_at"] > origin["created_at"]
                          for row in (edition, *tracks))
                   or db.execute("SELECT 1 FROM artworks WHERE edition_id=?", (edition_id,)).fetchone()
                   or db.execute("SELECT 1 FROM recording_note_tracks JOIN edition_tracks USING (track_id) "
                                 "WHERE edition_id=?", (edition_id,)).fetchone()
                   or db.execute("SELECT 1 FROM media_sources JOIN edition_tracks USING (track_id) "
                                 "WHERE edition_id=?", (edition_id,)).fetchone()
                   or db.execute("SELECT 1 FROM recording_media_links l JOIN edition_tracks t USING (track_id) "
                                 "WHERE t.edition_id=? AND (l.updated_at!=l.created_at OR l.created_at>?)",
                                 (edition_id, origin["created_at"])).fetchone())
        return None if changed else ids

    def can_cancel(self, edition_id):
        with transaction(self.path) as db:
            return self._untouched(db, edition_id) is not None

    def cancel(self, edition_id):
        """Remove an unchanged registration as a whole. Captured evidence is kept, as in unlinking."""
        with transaction(self.path, write=True) as db:
            ids = self._untouched(db, edition_id)
            if ids is None:
                raise RegistrationChangedError("The registration was changed afterwards")
            db.executemany("DELETE FROM recording_media_links WHERE track_id=?", [(key,) for key in ids])
            db.executemany("DELETE FROM edition_tracks WHERE track_id=?", [(key,) for key in ids])
            db.execute("DELETE FROM editions WHERE edition_id=?", (edition_id,))
