"""Statements that a recording note can hold: recordings and tracks of albums, as their pages state them."""
from flask import abort, current_app, url_for

from jdl import search
from jdl.album_research.library import AlbumLibraryError
from jdl.album_research.registered import session_sources
from jdl.media_research import StaleRecordingError
from jdl.media_research.recording_notes import recording_place
from jdl.media_research.references import capture_recordings
from jdl.search.recording_facts import recording_display_row, recording_personnel_rows
from jdl.search.session_facts import MISSING
from .album_edition_views import base_url, title_parts
from .album_library_views import _core, library


def recording_evidence(item):
    """What the source states about a recording, kept with the user's decision."""
    row = recording_display_row(item)
    facts = [dict(raw=fact.get("raw"), date=None if fact["date"] == MISSING else fact["date"],
                  place=None if fact["place"] == MISSING else fact["place"],
                  date_origin=fact.get("date_origin"), place_origin=fact.get("place_origin"))
             for fact in item["date_place_sources"]]
    people = {}
    for entry in recording_personnel_rows(item):
        segment = entry["segment"]
        kept = people.setdefault(segment["personnel_segment_id"], dict(
            text_raw=segment.get("text_raw"), names=segment.get("names") or [], review=False))
        kept["review"] = kept["review"] or bool(entry["state"])
    return dict(source_name=item["source_name"], title=row["title"], matrix=row["matrix"], number=row["number"],
                title_raw=item["record"].get("title_raw"), matrix_raw=item["record"].get("matrix_raw"),
                session_title_raw=next((s.get("title_raw") for s in item["related"].get("sessions", ())), None),
                dates=facts, personnel=list(people.values()), releases=row["releases"],
                releases_raw=item["record"].get("releases_raw"))


def recording_statements(source_id, artifact, recording_ids):
    """Exact recordings of one analysis in use, in the given order. The analysis is read once."""
    source = session_sources(_core()).get(source_id)
    if source is None or not source["is_enabled"] or source["artifact"] != artifact:
        raise StaleRecordingError("Recording artifact changed or unavailable")
    wanted = list(dict.fromkeys(recording_ids))
    references = capture_recordings(_core(), source_document_id=source_id, artifact_id=artifact,
                                    payload_sha256=source["payload_sha256"], recording_ids=wanted)
    items = search.get_recordings(_core(), wanted, source_id=source_id)
    found = {}
    for reference in references:
        item = items.get(reference["recording_id"])
        if item is None or item["common_json_document_id"] != artifact:
            raise StaleRecordingError("Recording artifact changed or unavailable")
        found[reference["recording_id"]] = dict(
            place=recording_place(reference), evidence=recording_evidence(item), artist=item["display_subject_name"],
            url=url_for("web.detail_page", section="recordings", source_id=source_id, artifact=artifact,
                        record_id=reference["recording_id"]),
            fields=dict(source_id=source_id, artifact=artifact, record_id=reference["recording_id"]))
    return [found[key] for key in recording_ids]


def session_statements(source_id, artifact, session_id):
    """(heading, recordings) of one session of a discography."""
    item = search.get_session(_core(), session_id, source_id=source_id)
    if item is None or item["common_json_document_id"] != artifact:
        raise StaleRecordingError("Session changed or unavailable")
    return (dict(title=item["record"].get("title_raw"), source_name=item["source_name"],
                 url=url_for("web.detail_page", section="sessions", source_id=source_id, artifact=artifact,
                             record_id=session_id)),
            recording_statements(source_id, artifact, [r["recording_id"] for r in item["related"]["recordings"]]))


def album_places(source, album, compared, analysis=None):
    """(session, track, place) in page order.

    A track that the check in use ties to one recording stands for that recording;
    any other track is named by its position on the page.
    """
    analysis = analysis or source["active"]
    rows = []
    for session in album["sessions"]:
        for track in session["tracks"]:
            found = track.get("session_recording") if compared else None
            rows.append((session, track, dict(
                kind="recording", source_key=compared["source_document_id"], snapshot=compared["source_snapshot_id"],
                version=compared["payload_sha256"], locator=found["recording_id"]) if found else dict(
                kind="album_track", source_key=base_url(source["source_url"]), snapshot=analysis["content_sha256"],
                version=analysis["result_sha256"],
                locator=f"{album['anchor']}#{session['session_number']}#{track['position_in_table']}")))
    return rows


def _track_evidence(source, album, session, track):
    date = " / ".join(value["value"] for value in (session["date"] or {}).get("values", ()) if value.get("value"))
    return dict(
        source_name=source["name"], title=track["title_raw"], matrix=track["matrix_raw"], number=track["number"],
        title_raw=track["title_raw"], matrix_raw=track["matrix_raw"], session_title_raw=None,
        dates=[dict(raw=session["date_place_raw"], date=date or None, place=session["place"], date_origin="direct",
                    place_origin="direct")] if session["date_place_raw"] else [],
        personnel=[dict(text_raw=p["segment_raw"], names=[p["name"]] if p["name"] else [],
                        review=p["certainty"] != "stated" or p["participation"] == "unresolved" or bool(p["review_reasons"]))
                   for p in track["participants"]],
        releases=" · ".join(filter(None, (album["title_raw"], album["identifier_raw"], album["year_raw"]))),
        releases_raw=album["identifier_raw"])


def album_artist(source, album):
    return title_parts(album["title_raw"])[0] or (source["artist_name"] if source["kind"] == "artist" else None)


def album_statements(source, album, compared):
    """Every track of an album. Those tied to a recording carry the recording's own statement."""
    rows, address = album_places(source, album, compared), dict(
        analysis=source["active_analysis_id"], anchor=album["anchor"])
    ids = [place["locator"] for _, _, place in rows if place["kind"] == "recording"]
    stated = iter(recording_statements(compared["source_document_id"], compared["artifact"], ids) if ids else ())
    return [dict(next(stated) if place["kind"] == "recording" else dict(
        place=place, evidence=_track_evidence(source, album, session, track),
        url=url_for("web.album_detail", **address)), artist=album_artist(source, album),
        fields=dict(address, track=f"{session['session_number']}-{track['position_in_table']}"))
        for session, track, place in rows]


def track_statement(source, album, compared, key):
    """The statement of one track, named as `session-position`."""
    for row in album_statements(source, album, compared):
        if row["fields"]["track"] == key:
            return row
    abort(404)


def album_member_states(members):
    """Whether tracks of albums on a note are still stated by an analysis in use, and their album."""
    rows = [row for row in members if row["kind"] == "album_track"]
    if not rows:
        return
    try:
        store = library()
        sources = store.sources()
        for row in rows:
            found = [s for s in sources if base_url(s["source_url"]) == row["source_key"]]
            now = next((s for s in found if (s["active"]["content_sha256"], s["active"]["result_sha256"])
                        == (row["snapshot"], row["version"])), None)
            row.update(url=None, state="missing" if not found else "historical" if now is None
                       else "active" if now["is_enabled"] else "disabled")
            if row["state"] == "active":
                row["url"] = url_for("web.album_detail", analysis=now["active_analysis_id"],
                                     anchor=row["locator"].rsplit("#", 2)[0])
    except AlbumLibraryError:
        current_app.logger.warning("Album library unavailable", exc_info=True)
        for row in rows:
            row.update(url=None, state="core_unavailable")
