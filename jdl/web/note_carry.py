"""Statements on recording notes that another analysis in use left behind.

As with links to audio, nothing is moved: the earlier statement stays on the
note, and the present one is added after the user has reviewed it.
"""
from collections import Counter, defaultdict
import hashlib
import json

from jdl.album_research.library import AlbumLibraryError
from jdl.album_research.registered import session_sources
from jdl.album_research.search import checked_album
from jdl.media_research import CarryOver, RecordingNotes, StaleRecordingError
from jdl.media_research.carry_over import CarryOverChangedError
from jdl.media_research.recording_notes import place_key
from jdl.media_research.references import _core_read
from .album_edition_views import base_url
from .album_library_views import _core, library
from .media_views import repo
from .note_statements import album_places, album_statements, recording_statements

# "checked" is a track that the check has tied to a recording since; "elsewhere" is on another note.
GROUPS = ("same", "changed", "checked", "elsewhere", "several", "none")
CHOOSABLE = ("same", "changed", "checked")


def _recordings(members, sources):
    """The comparison for audio links, with the note in the place of the track."""
    rows = defaultdict(list)
    for member in members:
        if member["kind"] == "recording" and (sources.get(member["source_key"]) or {}).get("is_enabled"):
            rows[member["source_key"]].append(dict(
                link_id=member["member_id"], track_id=member["note_id"], edition_title=member["note_title"],
                payload_sha256=member["version"], recording_id=member["locator"], member=member,
                evidence_json=json.dumps(member["evidence"])))
    if not rows:
        return
    with _core_read(_core()) as core:
        for key, links in rows.items():
            source = sources[key]
            for item in CarryOver._pending(core, key, source["payload_sha256"], links):
                found = item["recording"]
                yield dict(item["member"], group=item["group"], now=found and dict(
                    title=found["title_raw"], matrix=found["matrix_raw"], source_name=source["name"],
                    session=found["session_title_raw"], releases=found["releases_raw"]),
                    target=found and dict(kind="recording", source_key=key, snapshot=source["source_snapshot_id"],
                                          version=source["payload_sha256"], locator=found["recording_id"]))


def _stated(track):
    return tuple(" ".join((track[key] or "").split()) for key in ("matrix_raw", "title_raw"))


def _album_now(store, sources, analysis, anchor):
    """(rows, session source) of one album of one analysis, or no rows."""
    albums, checks = store.albums(analysis["analysis_id"], anchor)
    if not albums:
        return [], None, None
    album, check = checked_album(albums[0], checks, sources)
    compared = sources.get(check["source_document_id"]) if check and check["state"] == "current" else None
    return album, compared if compared and compared["is_enabled"] else None, True


def _tracks(members, sources):
    store = library()
    rows = [member for member in members if member["kind"] == "album_track"]
    pages = [s for s in store.sources() if s["is_enabled"]] if rows else []
    for member in rows:
        source = next((s for s in pages if base_url(s["source_url"]) == member["source_key"]), None)
        if source is None:
            continue
        anchor, session_number, position = member["locator"].rsplit("#", 2)
        active = source["active"]
        current = (member["snapshot"], member["version"]) == (active["content_sha256"], active["result_sha256"])
        album, compared, found = _album_now(store, sources, active, anchor)
        tracks = album_places(source, album, compared) if found else []
        on_note = [m for m in rows if m["note_id"] == member["note_id"] and m["source_key"] == member["source_key"]
                   and m["locator"].rsplit("#", 2)[0] == anchor]
        if current:
            match = [row for row in tracks if (str(row[0]["session_number"]), str(row[1]["position_in_table"]))
                     == (session_number, position) and row[2]["kind"] == "recording"]
            if not match:
                continue
            group = "checked"
        else:
            # Only the latest set describes the user's judgement, and a present one settles it.
            latest = max(on_note, key=lambda m: m["member_id"])
            if (latest["snapshot"], latest["version"]) != (member["snapshot"], member["version"]):
                continue
            stated = _stated(member["evidence"])
            match = [row for row in tracks if _stated(row[1]) == stated] if stated[1] else []
            former = next((a for a in source["analyses"] if (a["content_sha256"], a["result_sha256"])
                           == (member["snapshot"], member["version"])), None)
            before = store.albums(former["analysis_id"], anchor)[0] if former else []
            repeated = before and sum(_stated(track) == stated for s in before[0]["sessions"] for track in s["tracks"]) > 1
            if not match:
                group = "none"
            elif len(match) > 1 or repeated:
                group, match = "several", []
            elif match[0][2]["kind"] == "recording":
                group = "checked"
            else:
                raw = next((d["raw"] for d in member["evidence"]["dates"]), None)
                same = before and raw == match[0][0]["date_place_raw"]
                group = "same" if same else "changed"
        target = match[0] if match else None
        yield dict(member, group=group, target=target and target[2], album=(source, album, compared), now=target and dict(
            title=target[1]["title_raw"], matrix=target[1]["matrix_raw"], source_name=source["name"],
            session=target[0]["date_place_raw"], releases=album["title_raw"]))


def note_plan():
    """Statements left behind on notes. Reads every database and changes nothing."""
    store = RecordingNotes(repo())
    members = [dict(row, note_title=note["title"]) for note in store.all() for row in note["members"]]
    if not members:
        return dict(items=[], counts=Counter(), waiting=0, fingerprint=None)
    sources, noted, items = session_sources(_core()), store.noted_places(), []
    for item in (*_recordings(members, sources), *_tracks(members, sources)):
        there = item["target"] and noted.get(place_key(item["target"]))
        if there:
            if there["note_id"] == item["note_id"]:
                continue
            item.update(group="elsewhere", elsewhere=there)
        items.append(item)
    items.sort(key=lambda i: (GROUPS.index(i["group"]), i["note_title"].casefold(), i["member_id"]))
    counts = Counter(item["group"] for item in items)
    shown = [(i["member_id"], i["updated_at"], i["group"], i["target"]) for i in items]
    return dict(items=items, counts=counts, waiting=sum(counts[group] for group in CHOOSABLE),
                fingerprint=hashlib.sha256(json.dumps(shown).encode("ascii")).hexdigest())


def _statement(item, sources):
    if item["target"]["kind"] == "recording":
        source = sources[item["target"]["source_key"]]
        return recording_statements(source["source_document_id"], source["artifact"], [item["target"]["locator"]])[0]
    return next(row for row in album_statements(*item["album"])
                if place_key(row["place"]) == place_key(item["target"]))


def apply_notes(member_ids, fingerprint):
    """Back up, then add the present statement of every chosen one, or none. Returns their number."""
    plan = note_plan()
    if not fingerprint or plan["fingerprint"] != fingerprint:
        raise CarryOverChangedError("Notes or analyses changed; review again")
    chosen = [i for i in plan["items"] if i["member_id"] in member_ids and i["group"] in CHOOSABLE]
    if not chosen or len(chosen) != len(member_ids):
        raise CarryOverChangedError("Choose statements that can be carried over")
    if len({place_key(i["target"]) for i in chosen}) != len(chosen):
        raise CarryOverChangedError("One statement was chosen twice")
    sources, rows = session_sources(_core()), []
    for item in chosen:
        try:
            statement = _statement(item, sources)
        except StopIteration:
            raise StaleRecordingError("Statement changed") from None
        if place_key(statement["place"]) != place_key(item["target"]):
            raise CarryOverChangedError("Analysis changed; review again")
        rows.append(dict(member_id=item["member_id"], updated_at=item["updated_at"], place=statement["place"],
                         evidence=statement["evidence"], sure=item["group"] == "same"))
    return RecordingNotes(repo()).carry(rows)


__all__ = ["CHOOSABLE", "GROUPS", "AlbumLibraryError", "apply_notes", "note_plan"]
