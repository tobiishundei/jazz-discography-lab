"""Carry recording links over to the analysis now in use.

A link names one recording of one analysis, so another analysis in use leaves it
behind. Nothing is moved: the earlier link stays, and an equal link to the
counterpart is added after the user has reviewed it.
"""
from collections import Counter, defaultdict
import hashlib
import json
import sqlite3

from common_json.errors import IdentifierError
from common_json.identifiers import decode
from jdl.storage.database import StorageError
from .bundle import _bundle_locked
from .database import MediaResearchError, transaction
from .references import _core_read, _document, capture_recordings
from .repository import _dicts, _row, _values

# Only "same" is proposed as selected; the last two are left to the user.
GROUPS = ("same", "changed", "several", "none")


class CarryOverChangedError(MediaResearchError):
    """The links or the analysis in use changed after the page was opened."""


def _plain(value):
    return " ".join((value or "").split())


def _statement(row):
    return _plain(row.get("matrix_raw")), _plain(row.get("title_raw"))


class _Recordings:
    """Recordings of one immutable analysis by the session's own number and statement."""
    def __init__(self, document):
        self.rows, self.exact, self.stated = {}, defaultdict(list), defaultdict(list)
        sessions = {s["session_id"]: s.get("title_raw") for s in document.get("sessions", [])}
        for row in document["recordings"]:
            row = dict({key: row.get(key) for key in ("recording_id", "matrix_raw", "title_raw", "releases_raw")},
                       session_title_raw=sessions.get(row["session_id"]))
            self.rows[row["recording_id"]] = row
            self.exact[self.key(row) + (_plain(row["releases_raw"]),)].append(row)
            self.stated[self.key(row)].append(row)

    @staticmethod
    def key(row):
        # The third part is the number the site gives to the session, not a position.
        return (decode(row["recording_id"], "recording")[1][2],) + _statement(row)


# An analysis never changes under its hash, so its index can be kept.
_CACHE = {}


def _recordings(db, source_id, digest):
    """The index of one analysis, or None when that analysis is no longer stored."""
    key = source_id, digest
    if key not in _CACHE:
        row = db.execute("SELECT payload FROM common_json_documents WHERE source_document_id=? AND payload_sha256=?",
                         key).fetchone()
        if row is None:
            return None
        if len(_CACHE) >= 32:
            _CACHE.clear()
        index = _CACHE[key] = _Recordings(_document(row[0], digest))
        return index
    return _CACHE[key]


def _counterpart(reference, old, new):
    """(group, recording) in the new analysis for one earlier reference."""
    evidence = json.loads(reference["evidence_json"])
    evidence["recording_id"] = reference["recording_id"]
    place = new.rows.get(reference["recording_id"])
    if place and _statement(place) == _statement(evidence):
        # The ID contains the hash of the HTML: the same row of the same page.
        same = _plain(place["releases_raw"]) == _plain(evidence.get("releases_raw"))
        return ("same" if same else "changed"), place
    key = _Recordings.key(evidence)
    exact, stated = key + (_plain(evidence.get("releases_raw")),), new.stated.get(key, ())
    if not stated or not key[2]:
        return "none", None
    if old and len(old.exact.get(exact, ())) == 1 == len(new.exact.get(exact, ())):
        return "same", new.exact[exact][0]
    # Without the earlier analysis nobody can tell whether the statement was unique there.
    if len(stated) == 1 and (old is None or len(old.stated.get(key, ())) == 1):
        return "changed", stated[0]
    return "several", None


class CarryOver:
    def __init__(self, media_repository):
        self.repository = media_repository

    def plan(self):
        """Links left behind, by source. Reads both databases and changes nothing."""
        path = self.repository.path
        if not path.exists():
            return dict(sources=[], total=0, fingerprint=None)
        with transaction(path) as db:
            links = _dicts(db.execute(
                "SELECT l.link_id, l.track_id, l.confirmation, l.updated_at, r.source_document_id, "
                "r.payload_sha256, r.recording_id, r.evidence_json, t.title AS track_title, e.title AS edition_title, "
                "(SELECT count(*) FROM media_sources m WHERE m.track_id=l.track_id) AS media_count "
                "FROM recording_media_links l JOIN recording_references r USING (reference_id) "
                "JOIN edition_tracks t USING (track_id) LEFT JOIN editions e USING (edition_id) ORDER BY l.link_id"))
        by_source = defaultdict(list)
        for link in links:
            by_source[link["source_document_id"]].append(link)
        sources = []
        try:
            with _core_read(self.repository.core_path) as core:
                for source_id, rows in by_source.items():
                    active = core.execute(
                        "SELECT s.name, d.common_json_document_id, d.payload_sha256 FROM source_documents s "
                        "JOIN common_json_documents d ON d.source_document_id=s.source_document_id "
                        "AND d.common_json_document_id=s.active_common_json_document_id "
                        "LEFT JOIN source_management m ON m.source_document_id=s.source_document_id "
                        "WHERE s.source_document_id=? AND COALESCE(m.is_enabled,1)=1", (source_id,)).fetchone()
                    if active:
                        items = self._pending(core, source_id, active[2], rows)
                        if items:
                            sources.append(dict(source_document_id=source_id, name=active[0], artifact_id=active[1],
                                                payload_sha256=active[2], items=items,
                                                counts=Counter(item["group"] for item in items)))
        except (StorageError, sqlite3.Error, OSError, ValueError, KeyError, TypeError, IdentifierError) as exc:
            raise MediaResearchError("Core database unavailable") from exc
        sources.sort(key=lambda s: (s["name"].casefold(), s["source_document_id"]))
        shown = [(s["source_document_id"], s["payload_sha256"], i["link_id"], i["updated_at"], i["group"],
                  i["recording"] and i["recording"]["recording_id"]) for s in sources for i in s["items"]]
        return dict(sources=sources, total=len(shown),
                    fingerprint=hashlib.sha256(json.dumps(shown).encode("utf-8")).hexdigest())

    @staticmethod
    def _pending(core, source_id, digest, rows):
        tracks = defaultdict(list)
        for row in rows:
            tracks[row["track_id"]].append(row)
        items = []
        for links in tracks.values():
            earlier = [link for link in links if link["payload_sha256"] != digest]
            if not earlier:
                continue
            # After several analyses only the latest set of links describes the user's judgement.
            earlier = [link for link in earlier if link["payload_sha256"] == earlier[-1]["payload_sha256"]]
            present = {link["recording_id"] for link in links if link["payload_sha256"] == digest}
            new = _recordings(core, source_id, digest)
            old = _recordings(core, source_id, earlier[0]["payload_sha256"])
            found = [(link, *_counterpart(link, old, new)) for link in earlier]
            # A current link that is no counterpart was chosen by hand and settles an open one.
            by_hand = present - {row["recording_id"] for _, _, row in found if row}
            for link, group, row in found:
                if row["recording_id"] in present if row else by_hand:
                    continue
                items.append(dict(link, group=group, recording=row, evidence=json.loads(link["evidence_json"])))
        items.sort(key=lambda i: (GROUPS.index(i["group"]), (i["edition_title"] or "").casefold(), i["track_id"],
                                  i["link_id"]))
        return items

    def apply(self, link_ids, fingerprint):
        """Back up, then add every selected link, or none. Returns their number."""
        plan = self.plan()
        if not fingerprint or plan["fingerprint"] != fingerprint:
            raise CarryOverChangedError("Links or analyses changed; review again")
        chosen, wanted = [], set(link_ids)
        for source in plan["sources"]:
            items = [i for i in source["items"] if i["link_id"] in wanted and i["recording"]]
            if items:
                references = capture_recordings(
                    self.repository.core_path, source_document_id=source["source_document_id"],
                    artifact_id=source["artifact_id"], payload_sha256=source["payload_sha256"],
                    recording_ids=[i["recording"]["recording_id"] for i in items])
                chosen += zip(items, references)
        if not wanted or {item["link_id"] for item, _ in chosen} != wanted:
            raise MediaResearchError("Choose links that can be carried over")
        with transaction(self.repository.path, write=True) as db:
            _bundle_locked(self.repository.path, db, reason="before-carry-over")
            for item, reference in chosen:
                prior = _row(db, "recording_media_links", "link_id", item["link_id"])
                if prior["updated_at"] != item["updated_at"]:
                    raise CarryOverChangedError("Link changed; review again")
                state = prior["confirmation"] if item["group"] == "same" else "needs_review"
                link_id = self.repository._insert_link(db, prior["track_id"], reference, _values(
                    "recording_media_links", dict(confirmation=state, evidence=prior["evidence"],
                                                  notes=prior["notes"])))
                if state == "confirmed":
                    # The user confirmed it then, not now.
                    db.execute("UPDATE recording_media_links SET confirmed_at=? WHERE link_id=?",
                               (prior["confirmed_at"], link_id))
        return len(chosen)
