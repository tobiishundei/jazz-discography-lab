"""Recording notes: what the user concluded and wrote about one performance.

Statements of several sources are put on one note only by the user. What a
source stated at that time is kept with the decision, so the text, the decision
and the audio outlive a new analysis or the deletion of the source.
"""
import hashlib
import json

from .bundle import _bundle_locked
from .database import MediaResearchError, transaction
from .repository import _dicts, _now, _row, _text

MAX_BODY = 50000
MAX_ITEM = 200
MAX_CONCLUSIONS = 40
CONFIRMATIONS = ("confirmed", "needs_review")
_PLACE = ("source_key", "snapshot", "version", "locator")


class AlreadyNotedError(MediaResearchError):
    """The statement is already on a note, or the track is already on this note."""


class NoteLimitError(MediaResearchError):
    """Two notes hold more text or conclusions than one note can."""


class ChangedNoteError(MediaResearchError):
    """The note changed after the page was shown."""


def _judged(basis, confirmation):
    """(basis, confirmation, confirmed_at) as stored."""
    if confirmation not in CONFIRMATIONS:
        raise MediaResearchError("Invalid confirmation state")
    return _text(basis), confirmation, _now() if confirmation == "confirmed" else None


def _fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode("ascii")).hexdigest()


def recording_place(reference):
    """The exact stated recording: the identity that recording references use."""
    return dict(kind="recording", source_key=reference["source_document_id"], snapshot=reference["source_snapshot_id"],
                version=reference["payload_sha256"], locator=reference["recording_id"])


def place_key(place):
    return tuple(place[key] for key in _PLACE)


class SharedTracks:
    """Tracks of every note: tied to the note itself, or registered for a recording on it."""
    def __init__(self, members=(), tied=(), linked=()):
        self.notes, self._tracks = {}, {}
        for note_id, *place, confirmation in members:
            self.notes[tuple(place)] = note_id, confirmation != "confirmed"
        for note_id, track_id, confirmation in tied:
            self._add(note_id, track_id, confirmation != "confirmed", None)
        for *place, track_id, confirmation in linked:
            note_id, review = self.notes[tuple(place)]
            self._add(note_id, track_id, review or confirmation != "confirmed", tuple(place))

    def _add(self, note_id, track_id, review, place):
        self._tracks.setdefault(note_id, {}).setdefault(track_id, []).append((review, place))

    def of_note(self, note_id):
        """{track_id: whether every way to it still needs review}"""
        return {track_id: all(review for review, _ in ways)
                for track_id, ways in self._tracks.get(note_id, {}).items()}

    def places(self, note_id, track_id):
        """The stated recordings a track was registered for; None stands for the note itself."""
        return [place for _, place in self._tracks.get(note_id, {}).get(track_id, ())]

    def of_recording(self, place):
        """The same for one stated recording, whose own place on the note must be sure as well."""
        if place not in self.notes:
            return {}
        note_id, review = self.notes[place]
        return {track_id: review or unsure for track_id, unsure in self.of_note(note_id).items()}


class RecordingNotes:
    def __init__(self, repository):
        self.path, self.repository = repository.path, repository

    # Reading. A missing database holds nothing and is not created.

    @staticmethod
    def _written(db, key):
        """What the editing page changes: fields and conclusions, and their fingerprint."""
        note = _row(db, "recording_notes", "note_id", key)
        conclusions = _dicts(db.execute(
            "SELECT item, value, basis, confirmation FROM recording_note_conclusions WHERE note_id=? ORDER BY position",
            (key,)))
        return note, conclusions, _fingerprint([note["title"], note["artist"], note["body"], conclusions])

    @classmethod
    def _load(cls, db, key):
        note, conclusions, written = cls._written(db, key)
        members = _dicts(db.execute("SELECT * FROM recording_note_members WHERE note_id=? ORDER BY member_id", (key,)))
        for row in members:
            row["evidence"] = json.loads(row.pop("evidence_json"))
        tracks = _dicts(db.execute("SELECT * FROM recording_note_tracks WHERE note_id=? ORDER BY link_id", (key,)))
        return dict(note, conclusions=conclusions, members=members, tracks=tracks, written=written,
                    fingerprint=_fingerprint([written, members, tracks]))

    def get(self, key):
        """One note with everything on it, or None."""
        if not self.path.exists():
            return None
        with transaction(self.path) as db:
            if not db.execute("SELECT 1 FROM recording_notes WHERE note_id=?", (key,)).fetchone():
                return None
            return self._load(db, key)

    def all(self):
        if not self.path.exists():
            return []
        with transaction(self.path) as db:
            return [self._load(db, key) for key, in db.execute(
                "SELECT note_id FROM recording_notes ORDER BY note_id").fetchall()]

    def count(self):
        if not self.path.exists():
            return 0
        with transaction(self.path) as db:
            return db.execute("SELECT count(*) FROM recording_notes").fetchone()[0]

    def for_place(self, place):
        """The note one exact statement is on, with that decision, or None."""
        if not self.path.exists():
            return None
        with transaction(self.path) as db:
            rows = _dicts(db.execute(
                "SELECT n.note_id, n.title, n.artist, m.member_id, m.confirmation FROM recording_note_members m "
                "JOIN recording_notes n USING (note_id) WHERE m.kind=? AND m.source_key=? AND m.snapshot=? "
                "AND m.version=? AND m.locator=?", (place["kind"], *(place[key] for key in _PLACE))))
        return rows[0] if rows else None

    def noted_places(self):
        """{exact statement: the note it is on}"""
        if not self.path.exists():
            return {}
        with transaction(self.path) as db:
            rows = _dicts(db.execute(
                "SELECT m.source_key, m.snapshot, m.version, m.locator, n.note_id, n.title "
                "FROM recording_note_members m JOIN recording_notes n USING (note_id)"))
        return {place_key(row): dict(note_id=row["note_id"], title=row["title"]) for row in rows}

    def for_tracks(self, track_ids):
        """Notes that tracks are tied to directly."""
        if not self.path.exists():
            return []
        wanted = set(track_ids)
        with transaction(self.path) as db:
            rows = _dicts(db.execute(
                "SELECT n.note_id, n.title, n.artist, l.link_id, l.track_id, l.confirmation FROM recording_note_tracks l "
                "JOIN recording_notes n USING (note_id) ORDER BY n.note_id, l.link_id"))
        return [row for row in rows if row["track_id"] in wanted]

    def shared_tracks(self):
        if not self.path.exists():
            return SharedTracks()
        with transaction(self.path) as db:
            return SharedTracks(
                db.execute("SELECT note_id, source_key, snapshot, version, locator, confirmation "
                           "FROM recording_note_members").fetchall(),
                db.execute("SELECT note_id, track_id, confirmation FROM recording_note_tracks").fetchall(),
                db.execute("SELECT m.source_key, m.snapshot, m.version, m.locator, l.track_id, l.confirmation "
                           "FROM recording_note_members m JOIN recording_references r ON r.source_document_id=m.source_key "
                           "AND r.source_snapshot_id=m.snapshot AND r.payload_sha256=m.version AND r.recording_id=m.locator "
                           "JOIN recording_media_links l USING (reference_id) WHERE m.kind='recording'").fetchall())

    # Writing. Every change is one transaction.

    @staticmethod
    def _fields(title, artist, body):
        if not isinstance(body, str) or len(body) > MAX_BODY or "\x00" in body:
            raise MediaResearchError("Invalid text")
        return _text(title, required=True), _text(artist), body

    @staticmethod
    def _write_conclusions(db, key, conclusions):
        if len(conclusions) > MAX_CONCLUSIONS:
            raise MediaResearchError("Too many conclusions")
        db.execute("DELETE FROM recording_note_conclusions WHERE note_id=?", (key,))
        db.executemany(
            "INSERT INTO recording_note_conclusions (note_id,position,item,value,basis,confirmation) VALUES (?,?,?,?,?,?)",
            [(key, position, _text(row["item"], required=True, limit=MAX_ITEM), _text(row["value"], required=True),
              *_judged(row["basis"], row["confirmation"])[:2]) for position, row in enumerate(conclusions, 1)])

    @staticmethod
    def _touch(db, key):
        db.execute("UPDATE recording_notes SET updated_at=? WHERE note_id=?", (_now(), key))

    @staticmethod
    def _add_member(db, key, *, place, evidence, basis, confirmation):
        found = db.execute("SELECT note_id FROM recording_note_members WHERE kind=? AND source_key=? AND snapshot=? "
                           "AND version=? AND locator=?", (place["kind"], *(place[name] for name in _PLACE))).fetchone()
        if found:
            raise AlreadyNotedError("This statement is already on a note")
        stamp = _now()
        return db.execute(
            "INSERT INTO recording_note_members (note_id,kind,source_key,snapshot,version,locator,evidence_json,basis,"
            "confirmation,confirmed_at,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (key, place["kind"], *(place[name] for name in _PLACE),
             json.dumps(evidence, ensure_ascii=False, sort_keys=True), *_judged(basis, confirmation), stamp, stamp)).lastrowid

    @staticmethod
    def _insert_note(db, fields):
        stamp = _now()
        return db.execute("INSERT INTO recording_notes (title,artist,body,created_at,updated_at) VALUES (?,?,?,?,?)",
                          (*fields, stamp, stamp)).lastrowid

    def create(self, title, *, artist=None, body="", conclusions=(), member=None):
        """Create a note, with the statement it starts from, or nothing."""
        fields = self._fields(title, artist, body)
        if not self.path.exists():
            self.repository.initialize()
        with transaction(self.path, write=True) as db:
            key = self._insert_note(db, fields)
            self._write_conclusions(db, key, conclusions)
            if member is not None:
                self._add_member(db, key, **member)
            return key

    def save(self, key, title, *, artist, body, conclusions, written):
        """Replace the text and conclusions the page showed, never a later version of them."""
        fields = self._fields(title, artist, body)
        with transaction(self.path, write=True) as db:
            if self._written(db, key)[2] != written:
                raise ChangedNoteError("The note changed; review it again")
            db.execute("UPDATE recording_notes SET title=?,artist=?,body=? WHERE note_id=?", (*fields, key))
            self._write_conclusions(db, key, conclusions)
            self._touch(db, key)

    def add_member(self, key, **member):
        with transaction(self.path, write=True) as db:
            _row(db, "recording_notes", "note_id", key)
            self._add_member(db, key, **member)
            self._touch(db, key)

    def match(self, groups, *, basis, confirmation):
        """Put each group of statements on its note, or on a new one; all groups or none."""
        if not self.path.exists():
            self.repository.initialize()
        with transaction(self.path, write=True) as db:
            for group in groups:
                key = group["note_id"]
                if key is None:
                    key = self._insert_note(db, self._fields(group["title"], group["artist"], ""))
                else:
                    _row(db, "recording_notes", "note_id", key)
                    self._touch(db, key)
                for member in group["members"]:
                    self._add_member(db, key, **member, basis=basis, confirmation=confirmation)

    def carry(self, rows):
        """Back up, then add the present statement beside each earlier one. Returns their number."""
        with transaction(self.path, write=True) as db:
            _bundle_locked(self.path, db, reason="before-carry-over")
            for row in rows:
                prior = _row(db, "recording_note_members", "member_id", row["member_id"])
                if prior["updated_at"] != row["updated_at"]:
                    raise ChangedNoteError("The note changed; review it again")
                state = prior["confirmation"] if row["sure"] else "needs_review"
                member_id = self._add_member(db, prior["note_id"], place=row["place"], evidence=row["evidence"],
                                             basis=prior["basis"], confirmation=state)
                if state == "confirmed":
                    # The user confirmed it then, not now.
                    db.execute("UPDATE recording_note_members SET confirmed_at=? WHERE member_id=?",
                               (prior["confirmed_at"], member_id))
                self._touch(db, prior["note_id"])
        return len(rows)

    def merge(self, key, other, fingerprints, *, heading):
        """Move everything of another note here after a verified backup. No text is dropped."""
        with transaction(self.path, write=True) as db:
            mine, theirs = self._load(db, key), self._load(db, other)
            if key == other or (mine["fingerprint"], theirs["fingerprint"]) != tuple(fingerprints):
                raise ChangedNoteError("A note changed; review both again")
            artist = mine["artist"] or theirs["artist"]
            about = heading + (f" ({theirs['artist']})" if theirs["artist"] not in (None, artist) else "")
            different = theirs["title"] != mine["title"] or theirs["artist"] not in (None, artist)
            body = mine["body"]
            if theirs["body"] or different:
                body = "\n\n".join(filter(None, (body, about, theirs["body"])))
            conclusions = mine["conclusions"] + [row for row in theirs["conclusions"] if row not in mine["conclusions"]]
            if len(body) > MAX_BODY or len(conclusions) > MAX_CONCLUSIONS:
                raise NoteLimitError("The joined note would be too long")
            tied, both = {row["track_id"]: row for row in mine["tracks"]}, {}
            for row in theirs["tracks"]:
                kept = tied.get(row["track_id"])
                if kept and row["basis"] and row["basis"] != kept["basis"]:
                    both[kept["link_id"]] = "\n".join(filter(None, (kept["basis"], row["basis"])))
            if any(len(basis) > 4096 for basis in both.values()):
                raise NoteLimitError("The joined basis would be too long")
            saved = _bundle_locked(self.path, db, reason="before-merge")
            db.execute("UPDATE recording_notes SET artist=?, body=? WHERE note_id=?", (artist, body, key))
            self._write_conclusions(db, key, conclusions)
            db.execute("UPDATE recording_note_members SET note_id=? WHERE note_id=?", (key, other))
            for row in theirs["tracks"]:
                if row["track_id"] not in tied:
                    db.execute("UPDATE recording_note_tracks SET note_id=? WHERE link_id=?", (key, row["link_id"]))
            for link_id, basis in both.items():
                db.execute("UPDATE recording_note_tracks SET basis=? WHERE link_id=?", (basis, link_id))
            db.execute("DELETE FROM recording_notes WHERE note_id=?", (other,))
            self._touch(db, key)
            return saved

    def _judge(self, table, pk, row_id, basis, confirmation):
        with transaction(self.path, write=True) as db:
            row = _row(db, table, pk, row_id)
            basis, confirmation, stamp = _judged(basis, confirmation)
            if row["confirmation"] == confirmation:
                stamp = row["confirmed_at"]
            db.execute(f"UPDATE {table} SET basis=?,confirmation=?,confirmed_at=?,updated_at=? WHERE {pk}=?",
                       (basis, confirmation, stamp, _now(), row_id))
            self._touch(db, row["note_id"])
            return row["note_id"]

    def _remove(self, table, pk, row_id):
        with transaction(self.path, write=True) as db:
            key = _row(db, table, pk, row_id)["note_id"]
            db.execute(f"DELETE FROM {table} WHERE {pk}=?", (row_id,))
            self._touch(db, key)
            return key

    def update_member(self, member_id, *, basis, confirmation):
        return self._judge("recording_note_members", "member_id", member_id, basis, confirmation)

    def remove_member(self, member_id):
        return self._remove("recording_note_members", "member_id", member_id)

    def update_track(self, link_id, *, basis, confirmation):
        return self._judge("recording_note_tracks", "link_id", link_id, basis, confirmation)

    def remove_track(self, link_id):
        """Forget only the tie; the track and its sources stay."""
        return self._remove("recording_note_tracks", "link_id", link_id)

    @staticmethod
    def _tie_track(db, key, track_id, basis, confirmation):
        _row(db, "edition_tracks", "track_id", track_id)
        if db.execute("SELECT 1 FROM recording_note_tracks WHERE note_id=? AND track_id=?", (key, track_id)).fetchone():
            raise AlreadyNotedError("This track is already on the note")
        stamp = _now()
        db.execute("INSERT INTO recording_note_tracks (note_id,track_id,basis,confirmation,confirmed_at,created_at,"
                   "updated_at) VALUES (?,?,?,?,?,?,?)", (key, track_id, *_judged(basis, confirmation), stamp, stamp))

    def add_track(self, key, track_id, *, basis, confirmation):
        with transaction(self.path, write=True) as db:
            _row(db, "recording_notes", "note_id", key)
            self._tie_track(db, key, track_id, basis, confirmation)
            self._touch(db, key)

    def create_track(self, key, *, basis, confirmation, **track):
        """Register a track with its source for the note, or nothing at all."""
        with transaction(self.path, write=True) as db:
            _row(db, "recording_notes", "note_id", key)
            track_id = self.repository._new_track(db, **track)
            self._tie_track(db, key, track_id, basis, confirmation)
            self._touch(db, key)
            return track_id

    def delete(self, key, fingerprint):
        """Delete exactly what was confirmed after a verified backup. Audio and sources stay."""
        with transaction(self.path, write=True) as db:
            if self._load(db, key)["fingerprint"] != fingerprint:
                raise ChangedNoteError("The note changed; review it again")
            saved = _bundle_locked(self.path, db, reason="before-delete")
            db.execute("DELETE FROM recording_notes WHERE note_id=?", (key,))
            return saved
