"""Media research CRUD. All media locators are inert user-entered strings."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import unicodedata
import logging
import re
from urllib.parse import urlsplit

from .database import MediaResearchError, initialize_media, media_path, transaction, upgrade_media
from .references import capture_recording, reference_state


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _text(value, *, required=False, limit=4096):
    if value is None and not required:
        return None
    if (not isinstance(value, str) or len(value) > limit or "\x00" in value
            or (required and not value.strip())):
        raise MediaResearchError("Invalid text")
    return value


def _positive(value, *, optional=False, maximum=2**63-1):
    if value is None and optional:
        return None
    if type(value) is not int or not 1 <= value <= maximum:
        raise MediaResearchError("Invalid positive integer")
    return value


def validate_locator(kind, locator):
    """Validation only: never opens, reads, copies, or changes the media."""
    locator = _text(locator, required=True)
    if any(ord(c) < 32 or ord(c) == 127 for c in locator):
        raise MediaResearchError("Control character in media locator")
    if kind == "local_file":
        path = Path(locator)
        if not path.is_absolute() or ".." in path.parts or path == Path("/"):
            raise MediaResearchError("Expected absolute local file path")
    elif kind == "external_url":
        if any(c.isspace() for c in locator) or "\\" in locator:
            raise MediaResearchError("Invalid URL")
        try:
            parsed = urlsplit(locator)
            if (parsed.scheme not in ("http", "https") or not parsed.hostname
                    or parsed.username is not None or parsed.password is not None):
                raise MediaResearchError("Expected HTTP(S) URL without credentials")
            parsed.port  # validate range
        except ValueError as exc:
            raise MediaResearchError("Invalid URL") from exc
    elif kind == "spotify_uri":
        if re.fullmatch(r"spotify:track:[A-Za-z0-9]{22}", locator) is None:
            raise MediaResearchError("Expected Spotify track URI")
    elif kind != "physical":
        raise MediaResearchError("Unsupported media kind")
    return locator


def _spotify_track_uri(locator):
    """Normalize direct Spotify track share URLs on write, without network access."""
    locator = _text(locator, required=True)
    if re.fullmatch(r"spotify:track:[A-Za-z0-9]{22}", locator):
        return locator
    error = "Expected Spotify track URI or HTTPS open.spotify.com track URL"
    if any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in locator) or "\\" in locator:
        raise MediaResearchError(error)
    try:
        parsed = urlsplit(locator)
    except ValueError as exc:
        raise MediaResearchError(error) from exc
    match = re.fullmatch(
        r"/(?:intl-[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*/)?track/([A-Za-z0-9]{22})/?",
        parsed.path)
    if parsed.scheme != "https" or parsed.netloc.lower() != "open.spotify.com" or not match:
        raise MediaResearchError(error)
    return "spotify:track:" + match.group(1)


MAX_BULK_URLS = 300


def track_order(track):
    """The order in which an edition lists its tracks."""
    return (track["disc_side"] is not None, track["disc_side"] or "", track["disc_number"] or 1,
            track["track_number"] or 0, track["track_id"])


def spotify_track_uris(text):
    """The tracks of a pasted list in its order, and how many other entries it has."""
    uris, ignored = [], 0
    for word in text.split():
        try:
            uris.append(_spotify_track_uri(word))
        except MediaResearchError:
            ignored += 1
    return uris, ignored


def suggested_numbers(tracks, count):
    """List positions by track number, or nothing: an unnumbered or different list is never guessed."""
    places = [(t["disc_side"], t["disc_number"] or 1, t["track_number"]) for t in tracks]
    if len(tracks) != count or len(set(places)) != len(places) or any(t["track_number"] is None for t in tracks):
        return {}
    return {t["track_id"]: n for n, t in enumerate(sorted(tracks, key=track_order), 1)}


def matching_numbers(tracks, uris):
    """List positions of tracks that already have exactly one of the pasted URIs; doubtful ones are left out."""
    found = {}
    for track in tracks:
        places = [n for n, uri in enumerate(uris, 1)
                  if any(m["kind"] == "spotify_uri" and m["locator"] == uri for m in track["sources"])]
        if len(places) == 1:
            found[track["track_id"]] = places[0]
    used = list(found.values())
    return {key: number for key, number in found.items() if used.count(number) == 1}


def numbered_places(entries):
    """{key: (disc or side, track number)} for (key, start, number, removed) in list order.

    A start applies until the next one, and a new disc or side begins at 1. A given
    number is kept and the following tracks continue from it. Removed tracks are not
    counted, but a start on one still applies to the tracks below it.
    """
    disc, last, places = None, 0, {}
    for key, start, number, removed in entries:
        if start is not None and start != disc:
            disc, last = start, 0
        if not removed:
            last = number or last + 1
            places[key] = (disc, last)
    return places


class ChangedEditionError(MediaResearchError):
    """The tracks or sources changed after the confirmation page was shown."""


_EDITABLE = {
    "editions": ("edition_id", ("title", "artist", "label", "catalog_number", "medium", "release_year", "notes")),
    "edition_tracks": ("track_id", ("edition_id", "title", "disc_number", "disc_side", "track_number", "notes")),
    "media_sources": ("media_id", ("track_id", "kind", "locator", "notes")),
    "recording_media_links": ("link_id", ("confirmation", "evidence", "notes")),
}


def _dicts(cursor):
    names = [d[0] for d in cursor.description]
    return [dict(zip(names, row)) for row in cursor]


def _row(db, table, pk, key):
    rows = _dicts(db.execute(f"SELECT * FROM {table} WHERE {pk}=?", (_positive(key),)))
    if not rows:
        raise MediaResearchError("Research record not found")
    return rows[0]


def parse_disc(value):
    """A disc number, or one letter for an LP side. Full-width input is accepted."""
    if not isinstance(value, str):
        return value
    text = unicodedata.normalize("NFKC", value).strip().upper()
    if not text:
        return None
    if re.fullmatch(r"[A-Z]", text):
        return text
    if re.fullmatch(r"[1-9][0-9]{0,8}", text):
        return int(text)
    raise MediaResearchError("Disc must be a number or one letter from A to Z")


def _split_disc(data):
    """Store a letter in disc_side and a number in disc_number, never both."""
    disc = parse_disc(data.get("disc_number"))
    side = data.get("disc_side")
    if isinstance(disc, str):
        disc, side = None, disc
    elif disc is not None:
        side = None
    return dict(data, disc_number=disc, disc_side=side)


def _values(table, data):
    if table == "editions":
        return {key: (_positive(value, optional=True, maximum=9999) if key == "release_year"
                      else _text(value, required=(key == "title"))) for key, value in data.items()}
    if table == "edition_tracks":
        data = _split_disc(data)
        return {key: (value if key == "disc_side" else
                      _positive(value, optional=True) if key in
                      ("edition_id", "disc_number", "track_number") else
                      _text(value, required=(key == "title"))) for key, value in data.items()}
    if table == "media_sources":
        locator = (_spotify_track_uri(data["locator"]) if data["kind"] == "spotify_uri"
                   else data["locator"])
        return dict(track_id=_positive(data["track_id"]), kind=data["kind"],
                    locator=validate_locator(data["kind"], locator),
                    notes=_text(data["notes"]))
    if table == "recording_media_links":
        if data["confirmation"] not in ("confirmed", "needs_review"):
            raise MediaResearchError("Invalid confirmation state")
        return dict(confirmation=data["confirmation"], evidence=_text(data["evidence"]),
                    notes=_text(data["notes"]))
    raise MediaResearchError("Unknown research table")


class MediaRepository:
    """Independent repository for one selected core database.

    Reads from a missing sidecar return empty lists. All writes require explicit
    initialize(). No reference can be registered without checking current core
    evidence. The UI should catch failures without disabling core search.
    """
    def __init__(self, paths):
        self.core_path = Path(paths.database_path)
        self.path = media_path(paths)
        try:
            upgrade_media(self.path)
        except MediaResearchError:
            # The original file is untouched; later reads report it as unavailable.
            logging.getLogger(__name__).warning("Media database upgrade failed", exc_info=True)

    def initialize(self):
        return initialize_media(self.path)

    def _insert(self, table, values, db):
        stamp = _now()
        values = dict(values, created_at=stamp, updated_at=stamp)
        if table == "recording_media_links":
            values["confirmed_at"] = stamp if values["confirmation"] == "confirmed" else None
        return db.execute(
            f"INSERT INTO {table} ({','.join(values)}) VALUES ({','.join('?' for _ in values)})",
            tuple(values.values())).lastrowid

    def _create(self, table, values):
        with transaction(self.path, write=True) as db:
            return self._insert(table, _values(table, values), db)

    def create_edition(self, title, *, artist=None, label=None, catalog_number=None,
                       medium=None, release_year=None, notes=None):
        return self._create("editions", dict(title=title, artist=artist, label=label,
            catalog_number=catalog_number, medium=medium, release_year=release_year, notes=notes))

    def create_track(self, title, *, edition_id=None, disc_number=None, track_number=None, notes=None):
        return self._create("edition_tracks", dict(title=title, edition_id=edition_id,
            disc_number=disc_number, track_number=track_number, notes=notes))

    def create_media(self, track_id, kind, locator, *, notes=None):
        return self._create("media_sources", dict(track_id=track_id, kind=kind,
                                                  locator=locator, notes=notes))

    @staticmethod
    def _edition_sources(db, edition_id):
        _row(db, "editions", "edition_id", edition_id)
        tracks = _dicts(db.execute(
            "SELECT * FROM edition_tracks WHERE edition_id=? ORDER BY track_id", (edition_id,)))
        sources = _dicts(db.execute(
            "SELECT m.* FROM media_sources m JOIN edition_tracks t USING (track_id) "
            "WHERE t.edition_id=? ORDER BY m.media_id", (edition_id,)))
        state = json.dumps([tracks, sources], sort_keys=True).encode("ascii")
        return tracks, sources, hashlib.sha256(state).hexdigest()

    def edition_sources(self, edition_id):
        """The tracks of an edition in order with their sources, and a fingerprint of that state."""
        with transaction(self.path) as db:
            tracks, sources, fingerprint = self._edition_sources(db, edition_id)
        return [dict(t, sources=[m for m in sources if m["track_id"] == t["track_id"]])
                for t in sorted(tracks, key=track_order)], fingerprint

    def add_spotify_sources(self, edition_id, chosen, fingerprint):
        """Add {track_id: URI} as a whole to the state that was confirmed. Nothing is replaced."""
        with transaction(self.path, write=True) as db:
            tracks, sources, current = self._edition_sources(db, edition_id)
            if current != fingerprint or set(chosen) - {t["track_id"] for t in tracks}:
                raise ChangedEditionError("The edition changed; check it again")
            known = {(m["track_id"], m["kind"], m["locator"]) for m in sources}
            added = 0
            for track_id, uri in chosen.items():
                values = _values("media_sources", dict(track_id=track_id, kind="spotify_uri", locator=uri, notes=None))
                if (track_id, "spotify_uri", values["locator"]) not in known:
                    self._insert("media_sources", values, db)
                    added += 1
            return added

    @staticmethod
    def _edition_tracks(db, edition_id):
        _row(db, "editions", "edition_id", edition_id)
        tracks = _dicts(db.execute(
            "SELECT * FROM edition_tracks WHERE edition_id=? ORDER BY track_id", (edition_id,)))
        fingerprint = hashlib.sha256(json.dumps(tracks, sort_keys=True).encode("ascii")).hexdigest()
        in_use = {row[0] for row in db.execute(
            "SELECT t.track_id FROM edition_tracks t WHERE t.edition_id=? AND "
            "(EXISTS (SELECT 1 FROM media_sources m WHERE m.track_id=t.track_id) OR "
            "EXISTS (SELECT 1 FROM recording_media_links l WHERE l.track_id=t.track_id))", (edition_id,))}
        return tracks, in_use, fingerprint

    def edition_tracks(self, edition_id):
        """The tracks of an edition in order, whether each is in use, and a fingerprint of the tracks."""
        with transaction(self.path) as db:
            tracks, in_use, fingerprint = self._edition_tracks(db, edition_id)
        return [dict(t, in_use=t["track_id"] in in_use) for t in sorted(tracks, key=track_order)], fingerprint

    def save_edition_tracks(self, edition_id, changes, deleted, fingerprint):
        """Save {track_id: title, disc_number, track_number} and deletions as a whole.

        Every track of the confirmed state must be named once. Unchanged tracks are
        not written. A track with a source or a recording link is never deleted.
        Returns how many tracks were changed and deleted.
        """
        deleted = set(deleted)
        with transaction(self.path, write=True) as db:
            tracks, in_use, current = self._edition_tracks(db, edition_id)
            if (current != fingerprint or deleted & in_use or deleted & set(changes)
                    or deleted | set(changes) != {t["track_id"] for t in tracks}):
                raise ChangedEditionError("The edition changed; check it again")
            updated = 0
            for track in tracks:
                key = track["track_id"]
                if key in deleted:
                    db.execute("DELETE FROM edition_tracks WHERE track_id=?", (key,))
                    continue
                values = _values("edition_tracks", {
                    name: changes[key][name] for name in ("title", "disc_number", "track_number")})
                if any(track[name] != value for name, value in values.items()):
                    db.execute("UPDATE edition_tracks SET " + ",".join(f"{name}=?" for name in values)
                               + ", updated_at=? WHERE track_id=?", (*values.values(), _now(), key))
                    updated += 1
            return updated, len(deleted)

    def _link_recording(self, db, track_id, *, source_document_id, artifact_id,
                        payload_sha256, recording_id, confirmation, evidence=None, notes=None):
        values = _values("recording_media_links", dict(confirmation=confirmation,
                                                      evidence=evidence, notes=notes))
        _row(db, "edition_tracks", "track_id", track_id)
        ref = capture_recording(self.core_path, source_document_id=source_document_id,
            artifact_id=artifact_id, payload_sha256=payload_sha256, recording_id=recording_id)
        return self._insert_link(db, track_id, ref, values)

    def _insert_link(self, db, track_id, ref, values):
        """Link one track to captured evidence; `values` are already checked."""
        db.execute("""
            INSERT INTO recording_references
            (source_document_id,source_snapshot_id,payload_sha256,recording_id,evidence_json,created_at)
            VALUES (?,?,?,?,?,?)
            ON CONFLICT(source_document_id,source_snapshot_id,payload_sha256,recording_id) DO NOTHING
            """, (*ref.values(), _now()))
        ref_id = db.execute("""
            SELECT reference_id FROM recording_references
            WHERE source_document_id=? AND source_snapshot_id=? AND payload_sha256=? AND recording_id=?
            """, (ref["source_document_id"], ref["source_snapshot_id"],
                  ref["payload_sha256"], ref["recording_id"])).fetchone()[0]
        return self._insert("recording_media_links", dict(values, reference_id=ref_id,
                                                          track_id=track_id), db)

    def link_recording(self, track_id, **reference):
        """Atomically add exact immutable reference and user-confirmed link."""
        with transaction(self.path, write=True) as db:
            return self._link_recording(db, track_id, **reference)

    def create_linked_track(self, *, title, edition_id=None, new_edition=None,
                            disc_number=None, track_number=None, media=None, **reference):
        """A failed reference or locator rolls back the newly created edition and track."""
        with transaction(self.path, write=True) as db:
            track = self._new_track(db, title=title, edition_id=edition_id, new_edition=new_edition,
                                    disc_number=disc_number, track_number=track_number, media=media)
            return track, self._link_recording(db, track, **reference)

    def _new_track(self, db, *, title, edition_id=None, new_edition=None, disc_number=None,
                   track_number=None, media=None):
        """A track with its first source, on an existing, a new or no edition."""
        if new_edition is not None:
            if edition_id is not None:
                raise MediaResearchError("Choose an existing or a new edition")
            fields = dict(title=new_edition, artist=None, label=None,
                          catalog_number=None, medium=None, release_year=None, notes=None)
            edition_id = self._insert("editions", _values("editions", fields), db)
        track = self._insert("edition_tracks", _values("edition_tracks", dict(
            title=title, edition_id=edition_id, disc_number=disc_number,
            track_number=track_number, notes=None)), db)
        if media is not None:
            self._insert("media_sources", _values("media_sources", dict(
                track_id=track, kind=media[0], locator=media[1], notes=None)), db)
        return track

    def assign_track_edition(self, track_id, *, edition_id=None, new_edition=None):
        """Assign only an unassigned track; preserve media, links and their confirmation.

        Creating a new edition and assigning the track share one transaction.
        A stale form cannot move an already assigned track or create a stray edition.
        """
        if (edition_id is None) == (new_edition is None):
            raise MediaResearchError("Choose exactly one existing or new edition")
        with transaction(self.path, write=True) as db:
            track = _row(db, "edition_tracks", "track_id", track_id)
            if track["edition_id"] is not None:
                raise MediaResearchError("Track already assigned; refresh the page")
            if new_edition is not None:
                allowed = _EDITABLE["editions"][1]
                if (not isinstance(new_edition, dict) or "title" not in new_edition
                        or set(new_edition) - set(allowed)):
                    raise MediaResearchError("Invalid new edition")
                fields = {key: new_edition.get(key) for key in allowed}
                edition_id = self._insert("editions", _values("editions", fields), db)
            else:
                _row(db, "editions", "edition_id", edition_id)
            db.execute("UPDATE edition_tracks SET edition_id=?, updated_at=? WHERE track_id=?",
                       (edition_id, _now(), track_id))
            return edition_id

    def _update(self, table, key, changes):
        pk, fields = _EDITABLE[table]
        if not changes or set(changes) - set(fields):
            raise MediaResearchError("Invalid update fields")
        # Moving a media locator to a different track would silently change the
        # subject of a confirmed recording link; use explicit create/delete.
        if table == "media_sources" and "track_id" in changes:
            raise MediaResearchError("Media track is immutable")
        with transaction(self.path, write=True) as db:
            prior = _row(db, table, pk, key)
            merged = {f: changes.get(f, prior[f]) for f in fields}
            if "disc_number" in changes:
                merged["disc_side"] = None  # the new entry replaces number and side together
            values = _values(table, merged)
            values["updated_at"] = _now()
            if table == "recording_media_links":
                values["confirmed_at"] = (prior["confirmed_at"] or values["updated_at"]
                                          if values["confirmation"] == "confirmed" else None)
            db.execute(f"UPDATE {table} SET " + ",".join(f"{f}=?" for f in values) +
                       f" WHERE {pk}=?", (*values.values(), key))

    def update_edition(self, edition_id, **changes):
        self._update("editions", edition_id, changes)

    def update_track(self, track_id, **changes):
        self._update("edition_tracks", track_id, changes)

    def update_media(self, media_id, **changes):
        self._update("media_sources", media_id, changes)

    def update_link(self, link_id, **changes):
        self._update("recording_media_links", link_id, changes)

    def _delete(self, table, key):
        pk = _EDITABLE[table][0]
        with transaction(self.path, write=True) as db:
            _row(db, table, pk, key)
            db.execute(f"DELETE FROM {table} WHERE {pk}=?", (key,))

    def delete_edition(self, edition_id):
        self._delete("editions", edition_id)

    def delete_track(self, track_id):
        self._delete("edition_tracks", track_id)

    def delete_media(self, media_id):
        self._delete("media_sources", media_id)

    def unlink(self, link_id):
        # Preserve immutable original evidence even after deliberate unlinking.
        self._delete("recording_media_links", link_id)

    def _list(self, table):
        if not self.path.exists() and not self.path.is_symlink():
            # Revalidate ancestors even for the empty-library case.
            from jdl.paths import validate_local_path
            validate_local_path(self.path)
            return []
        with transaction(self.path) as db:
            return _dicts(db.execute(f"SELECT * FROM {table} ORDER BY 1"))

    def list_editions(self):
        return self._list("editions")

    def list_tracks(self):
        return self._list("edition_tracks")

    def list_media(self):
        return self._list("media_sources")

    def list_links(self):
        return self._list("recording_media_links")

    def list_references(self):
        return [dict(row, state=reference_state(self.core_path, row))
                for row in self._list("recording_references")]

    def links_for_recording(self, *, source_document_id, source_snapshot_id, payload_sha256,
                            recording_id):
        """Exact match only, including historical links (with current state)."""
        if not self.path.exists() and not self.path.is_symlink():
            from jdl.paths import validate_local_path
            validate_local_path(self.path)
            return []
        with transaction(self.path) as db:
            rows = _dicts(db.execute("""
                SELECT l.*,r.source_document_id,r.source_snapshot_id,r.payload_sha256,
                       r.recording_id,r.evidence_json
                FROM recording_media_links l JOIN recording_references r USING(reference_id)
                WHERE r.source_document_id=? AND r.source_snapshot_id=? AND r.payload_sha256=?
                  AND r.recording_id=? ORDER BY l.link_id
                """, (source_document_id,source_snapshot_id,payload_sha256,recording_id)))
        return [dict(row, state=reference_state(self.core_path, row)) for row in rows]
