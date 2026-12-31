"""Local, explicit media research operations; explicit desktop handoff; no internal playback or network fetches."""
from contextlib import closing
from pathlib import Path
import json
import re
import tempfile
from urllib.parse import urlencode

from flask import abort, current_app, redirect, render_template, request, url_for, Response, flash

from jdl import search
from jdl.media_research import (AlbumOrigins, EditionDeletion, MediaRepository, ArtworkRepository, MediaResearchError,
    RecordingNotes, StaleRecordingError, create_media_bundle, capture_recording, reference_state)
from jdl.media_research.artwork import MAX_IMAGE_BYTES
from jdl.media_research.recording_notes import place_key, recording_place
from jdl.media_research.references import capture_recordings
from jdl.media_research.playback import (OPENABLE_KINDS, MediaOpenError,
    launch_source, playing_track, source_fingerprint, titles_differ)
from jdl.media_research.repository import (MAX_BULK_URLS, ChangedEditionError, matching_numbers, numbered_places,
    parse_disc, spotify_track_uris, suggested_numbers, track_order)
from jdl.media_research.gallery import media_snapshot, matched_recordings, project_gallery, identity
from jdl.paths import validate_local_path
from jdl.storage import connect_database, StorageError
from .management_views import csrf_token, require_csrf
from .i18n import t
from .navigation import return_link, return_origin

ERRORS = (MediaResearchError, StorageError, OSError, ValueError)


def repo():
    return MediaRepository(current_app.config["APP_PATHS"])


def _find(rows, field, key):
    for row in rows:
        if row[field] == key:
            return row
    abort(404)


def _render(template, **data):
    return render_template(template, csrf=csrf_token(), **data)


def _error(exc, status=400):
    return _render("media_error.html", detail=str(exc)), status


def _post():
    require_csrf()
    if any(len(request.form.getlist(key)) != 1 for key in request.form):
        abort(400)
    if any(len(request.files.getlist(key)) != 1 for key in request.files):
        abort(400)


def _s(key, *, required=False):
    value = request.form.get(key, "").strip()
    if (required and not value) or len(value) > 4096 or "\x00" in value:
        raise MediaResearchError("Invalid form input: " + key)
    return value or None


def _i(key, *, required=False):
    value = _s(key, required=required)
    if value is None:
        return None
    if re.fullmatch(r"[1-9][0-9]{0,18}", value) is None or int(value) > 2**63-1:
        raise MediaResearchError("Invalid form number: " + key)
    return int(value)


def _bool(key):
    value = request.form.get(key)
    if value not in (None, "1"):
        abort(400)
    return value == "1"


def _edition_values():
    return dict(title=_s("title", required=True), artist=_s("artist"), label=_s("label"),
                catalog_number=_s("catalog_number"), medium=_s("medium"),
                release_year=_i("release_year"), notes=_s("notes"))


def _track_values():
    return dict(title=_s("title", required=True), edition_id=_i("edition_id"),
                disc_number=_s("disc_number"), track_number=_i("track_number"), notes=_s("notes"))


def _located(repository, row):
    """(state, artifact id) of a stored exact recording; the id only while it is in use."""
    state = reference_state(repository.core_path, row)
    if state != "active":
        return state, None
    try:
        with closing(connect_database(repository.core_path)) as core:
            hit = core.execute("""SELECT d.common_json_document_id FROM common_json_documents d
                JOIN source_documents s ON s.source_document_id=d.source_document_id
                LEFT JOIN source_management m ON m.source_document_id=s.source_document_id
                WHERE d.source_document_id=? AND d.source_snapshot_id=? AND d.payload_sha256=?
                  AND d.common_json_document_id=s.active_common_json_document_id AND COALESCE(m.is_enabled,1)=1""",
                (row["source_document_id"], row["source_snapshot_id"], row["payload_sha256"])).fetchone()
    except ERRORS:
        return "core_unavailable", None
    return ("active", hit[0]) if hit else ("historical", None)


def member_state(repository, member):
    """Whether a recording on a note is still in use, and its page."""
    state, artifact = _located(repository, dict(
        source_document_id=member["source_key"], source_snapshot_id=member["snapshot"],
        payload_sha256=member["version"], recording_id=member["locator"]))
    return dict(state=state, url=artifact and url_for(
        "web.detail_page", section="recordings", source_id=member["source_key"], artifact=artifact,
        record_id=member["locator"]))


def _referenced_links(repository, snapshot, track_id=None):
    refs = {row["reference_id"]:row for row in snapshot["recording_references"]}
    result = []
    cache = {}
    for link in snapshot["recording_media_links"]:
        if track_id is not None and link["track_id"] != track_id:
            continue
        rid = link["reference_id"]
        if rid not in cache:
            row = refs[rid]
            state, artifact = _located(repository, row)
            cache[rid] = dict(row, state=state,artifact_id=artifact,
                              evidence=json.loads(row["evidence_json"]))
        result.append(dict(link, reference=cache[rid]))
    return result


def _recording_context(repository, source_id, artifact, record_id):
    with closing(connect_database(repository.core_path)) as db:
        row = db.execute("SELECT payload_sha256 FROM common_json_documents WHERE source_document_id=? AND common_json_document_id=?",
                         (source_id,artifact)).fetchone()
    if row is None:
        raise StaleRecordingError("Recording artifact unavailable")
    ref = capture_recording(repository.core_path, source_document_id=source_id,
        artifact_id=artifact,payload_sha256=row[0],recording_id=record_id)
    return dict(ref, artifact_id=artifact, evidence=json.loads(ref["evidence_json"]))


def _open_sources(rows, track_id=None):
    return [dict(s, openable=s["kind"] in OPENABLE_KINDS, fingerprint=source_fingerprint(s))
            for s in rows if track_id in (None, s["track_id"])]


def _track_summaries(snapshot):
    """Display source and recording context without resolving or changing associations."""
    sources = {}
    for row in snapshot["media_sources"]:
        sources.setdefault(row["track_id"], []).append(row)
    editions = {row["edition_id"]:row for row in snapshot["editions"]}
    refs = {row["reference_id"]:json.loads(row["evidence_json"])
            for row in snapshot["recording_references"]}
    links = {}
    for row in snapshot["recording_media_links"]:
        evidence = refs[row["reference_id"]]
        # Links carried over to another analysis read the same; the newest one is shown.
        shown = tuple(evidence.get(key) for key in ("source_name", "session_title_raw", "matrix_raw", "title_raw"))
        links.setdefault(row["track_id"], {})[shown] = dict(row, evidence_summary=evidence)
    return [dict(track, edition=editions.get(track["edition_id"]),
                 sources=sources.get(track["track_id"], []),
                 recording_links=list(links.get(track["track_id"], {}).values()))
            for track in snapshot["edition_tracks"]]


def _other_members(repository, notes, note):
    """The other recordings and album tracks on the note of a recording, while their pages can be opened."""
    from .note_statements import album_member_states
    found = notes.get(note["note_id"]) if note else None
    rows = [row for row in found["members"] if row["member_id"] != note["member_id"]] if found else []
    for row in rows:
        if row["kind"] == "recording":
            row.update(member_state(repository, row))
    album_member_states(rows)
    return [row for row in rows if row["url"]]


def recording_panel(item):
    """Failure in the sidecar must never hide original recording details."""
    try:
        repository = repo()
        ref = _recording_context(repository, item["source_document_id"],
                                 item["common_json_document_id"], item["record_id"])
        data = media_snapshot(repository)
        tracks = {row["track_id"]:row for row in data["edition_tracks"]}
        editions = {row["edition_id"]:row for row in data["editions"]}
        ref_ids = {row["reference_id"] for row in data["recording_references"]
                   if identity(row)==identity(ref)}
        links = []
        for link in data["recording_media_links"]:
            if link["reference_id"] in ref_ids:
                track = tracks[link["track_id"]]
                links.append(dict(link, track=track, edition=editions.get(track["edition_id"]),
                    sources=_open_sources(data["media_sources"], track["track_id"])))
        linked_ids = {link["track_id"] for link in links}
        notes = RecordingNotes(repository)
        note = notes.for_place(recording_place(ref))
        shared = [dict(track=tracks[track_id], edition=editions.get(tracks[track_id]["edition_id"]), review=review,
                       sources=_open_sources(data["media_sources"], track_id))
                  for track_id, review in sorted(notes.shared_tracks().of_recording(identity(ref)).items())
                  if track_id not in linked_ids]
        return dict(ref=ref, links=links, unavailable=False, csrf=csrf_token(),
            note=note, same=_other_members(repository, notes, note), shared=shared,
            unlinked_tracks=[track for track in _track_summaries(data) if track["track_id"] not in linked_ids],
            editions=data["editions"], initialized=repository.path.exists())
    except ERRORS:
        return dict(unavailable=True)


def _current_identities(repository, records):
    """Exact identity of each (source, artifact, recording) that is current; each artifact is read once."""
    groups, found = {}, {}
    for source_id, artifact, record_id in records:
        groups.setdefault((source_id, artifact), []).append(record_id)
    for (source_id, artifact), record_ids in groups.items():
        try:
            with closing(connect_database(repository.core_path)) as db:
                row = db.execute("SELECT payload_sha256 FROM common_json_documents WHERE source_document_id=? "
                                 "AND common_json_document_id=?", (source_id, artifact)).fetchone()
            if row is None:
                continue
            references = capture_recordings(repository.core_path, source_document_id=source_id,
                artifact_id=artifact, payload_sha256=row[0], recording_ids=record_ids)
        except ERRORS:
            if len(record_ids) > 1:  # One unusable recording must not hide the buttons of the others.
                for record_id in record_ids:
                    found.update(_current_identities(repository, [(source_id, artifact, record_id)]))
            continue
        found.update({(source_id, artifact, ref["recording_id"]): identity(ref) for ref in references})
    return found


def _note_button(shared, place, sources):
    """The open button that a statement gets through its recording note, or None."""
    found = [(source["kind"] != "spotify_uri", review, track_id, source["media_id"], source)
             for track_id, review in shared.of_recording(place).items()
             for source in sources.get(track_id, ()) if source["openable"]]
    if not found:
        return None
    _, review, _, _, source = min(found, key=lambda row: row[:4])
    return dict(source=source, link_id=None, needs_review=review, csrf=csrf_token())


def noted_statements(places):
    """[(note or None, open button or None)] for exact statements; None when they cannot be read."""
    try:
        repository = repo()
        notes = RecordingNotes(repository)
        noted, shared, sources = notes.noted_places(), notes.shared_tracks(), {}
        for source in _open_sources(media_snapshot(repository)["media_sources"]):
            sources.setdefault(source["track_id"], []).append(source)
        return [(noted.get(place_key(place)), _note_button(shared, place_key(place), sources)) for place in places]
    except ERRORS:
        current_app.logger.warning("Media library unavailable", exc_info=True)
        return None


def recording_buttons(records):
    """One open button per listed recording, for current and exactly matching links only."""
    try:
        repository = repo()
        data = media_snapshot(repository)
        if not data["media_sources"]:
            return {}
        shared = RecordingNotes(repository).shared_tracks()
        noted = {(place[0], place[3]) for place in shared.notes}
        references = {row["reference_id"]: row for row in data["recording_references"]}
        links = {}
        for link in data["recording_media_links"]:
            reference = references[link["reference_id"]]
            links.setdefault((reference["source_document_id"], reference["recording_id"]), []).append(
                (identity(reference), link))
        buttons = {}
        wanted = {record for record in records if (record[0], record[2]) in links or (record[0], record[2]) in noted}
        current_of = _current_identities(repository, wanted)
        sources = {}
        for source in _open_sources(data["media_sources"]):
            sources.setdefault(source["track_id"], []).append(source)
        for source_id, artifact, record_id in wanted:
            current = current_of.get((source_id, artifact, record_id))
            if current is None:
                continue
            found = [(source["kind"] != "spotify_uri", link["confirmation"] != "confirmed",
                      link["link_id"], source["media_id"], source, link)
                     for key, link in links.get((source_id, record_id), ()) if key == current
                     for source in sources.get(link["track_id"], ())
                     if source["openable"]]
            if found:
                source, link = min(found, key=lambda row: row[:4])[4:]
                buttons[(source_id, artifact, record_id)] = dict(source=source, link_id=link["link_id"],
                    needs_review=link["confirmation"] != "confirmed", csrf=csrf_token())
                continue
            # What was registered for this recording itself comes first; the note is next.
            button = _note_button(shared, current, sources)
            if button:
                buttons[(source_id, artifact, record_id)] = button
        return buttons
    except ERRORS:
        # The research tables must stay usable when the media library cannot be read.
        return {}


EDITION_SORTS = ("title", "artist", "label", "release_year", "added")
EDITION_SIZES = (24, 48, 96, 200)
# Page sizes of the list that /media showed up to v0.7.0.
FORMER_SIZES = {"25": 24, "50": 48, "100": 96, "200": 200}


def _edition_order(prefix, sizes):
    """Validated order and page size of a release list."""
    get = lambda key, default: request.args.get(prefix+key, default)
    sort, direction, size = get("sort","title"), get("direction","asc"), get("page_size",str(sizes[0]))
    if sort not in EDITION_SORTS or direction not in ("asc","desc") or size not in map(str,sizes):
        abort(400)
    return dict(sort=sort, descending=direction=="desc", page_size=int(size), sizes=sizes)


def _sorted_editions(rows, order):
    """Releases without the value come last in either direction."""
    rows = sorted(rows, key=lambda e: (e["title"].casefold(), e["edition_id"]))
    key = "edition_id" if order["sort"]=="added" else order["sort"]
    known = [e for e in rows if e[key] not in (None, "")]
    value = (lambda e: e[key]) if key=="edition_id" else (lambda e: str(e[key]).casefold())
    return (sorted(known, key=value, reverse=order["descending"]) +
            [e for e in rows if e[key] in (None, "")])


def _former_list():
    """The release list this address showed before it moved, with its conditions."""
    args = request.args
    kept = {"q": args.get("q", "").strip()[:200]}
    if args.get("sort") in EDITION_SORTS:
        kept["gallery_sort"] = args["sort"]
    if args.get("direction") in ("asc", "desc"):
        kept["gallery_direction"] = args["direction"]
    if args.get("page_size") in FORMER_SIZES:
        kept["gallery_page_size"] = FORMER_SIZES[args["page_size"]]
    return url_for("web.media_gallery", view="list", **{k: v for k, v in kept.items() if v})


def _unsorted(data):
    """Tracks and images that belong to no release yet."""
    return tuple([row for row in data[name] if row["edition_id"] is None] for name in ("edition_tracks", "artworks"))


def media_library():
    """Sorting and registration; the releases themselves are listed by media_gallery."""
    if any(key in request.args for key in ("q", "sort", "direction", "page_size", "page")):
        return redirect(_former_list(), 302)
    try:
        r = repo()
        data = media_snapshot(r)
        tracks, artworks = _unsorted(data)
        from .carry_over_views import waiting_links, waiting_notes  # That module builds on this one.
        return _render("media_library.html", initialized=r.path.exists(), waiting_links=waiting_links(), waiting_notes=waiting_notes(),
            tracks=[dict(x, sources=_open_sources(data["media_sources"], x["track_id"]))
                    for x in _track_summaries(data) if x["edition_id"] is None],
            artworks=artworks, unsorted=len(tracks)+len(artworks), all_editions=data["editions"])
    except ERRORS as exc:
        return _error(exc)


def _notes_of(repository, track_ids):
    """Each note that these tracks were registered for, once."""
    return list({row["note_id"]: row for row in RecordingNotes(repository).for_tracks(track_ids)}.values())


def media_edition(edition_id):
    try:
        r = repo()
        data = media_snapshot(r)
        edition = _find(data["editions"],"edition_id",edition_id)
        summaries = _track_summaries(data)
        from .album_edition_views import edition_origins  # That module builds on this one.
        origins = [dict(row, evidence=json.loads(row["evidence_json"])) for row in data["edition_album_origins"]
                   if row["edition_id"] == edition_id]
        return _render("media_edition.html", edition=edition, origins=edition_origins(origins) if origins else [],
            notes=_notes_of(r, [x["track_id"] for x in summaries if x["edition_id"]==edition_id]),
            can_cancel=bool(origins) and AlbumOrigins(r).can_cancel(edition_id),
            tracks=sorted((dict(x, sources=_open_sources(data["media_sources"], x["track_id"]))
                           for x in summaries if x["edition_id"]==edition_id),
                          key=track_order),
            unassigned_tracks=[x for x in summaries if x["edition_id"] is None],
            artworks=sorted((x for x in data["artworks"] if x["edition_id"]==edition_id),
                            key=lambda x: (-x["is_primary"],x["artwork_id"])), all_editions=data["editions"])
    except ERRORS as exc:
        return _error(exc)


def _bulk_numbers(tracks, count):
    """The entered list positions, as text for showing again, and the problem with them if any."""
    entered = {tr["track_id"]: request.form.get(f"track_{tr['track_id']}", "").strip()[:20] for tr in tracks}
    given = [value for value in entered.values() if value]
    if not given:
        return entered, t("media.bulk_none")
    if any(re.fullmatch(r"[1-9][0-9]{0,3}", value) is None or int(value) > count for value in given):
        return entered, t("media.bulk_range", count=count)
    repeated = sorted({int(value) for value in given if given.count(value) > 1})
    if repeated:
        return entered, t("media.bulk_repeated", numbers=", ".join(map(str, repeated)))
    return entered, None


def media_bulk_sources(edition_id):
    """Add pasted Spotify tracks to an edition, after the person confirmed which track is which."""
    target = url_for("web.media_edition", edition_id=edition_id, _anchor="edition-tracks")
    if request.method == "GET":
        return redirect(target, 303)
    _post()
    step = request.form.get("step")
    if step not in ("check", "register") or request.args or request.files:
        abort(400)
    try:
        r = repo()
        edition = _find(media_snapshot(r)["editions"], "edition_id", edition_id)
        tracks, fingerprint = r.edition_sources(edition_id)
        text = request.form.get("urls", "")
        uris, ignored = spotify_track_uris(text)

        def page(problem=None, status=400, **data):
            return _render("media_bulk_sources.html", edition=edition, tracks=tracks, text=text[:40_000],
                           problem=problem, fingerprint=fingerprint, ignored=ignored,
                           can_cancel=AlbumOrigins(r).can_cancel(edition_id), **data), status
        if not tracks or not uris or len(uris) > MAX_BULK_URLS:
            return page(t("media.bulk_no_tracks") if not tracks else t("media.bulk_no_urls") if not uris
                        else t("media.bulk_too_many", count=MAX_BULK_URLS))
        if step == "check":
            matched = matching_numbers(tracks, uris)
            numbers = suggested_numbers(tracks, len(uris))
            filled = bool(numbers)
            for track in tracks:  # Another Spotify source leaves the track out unless a number is entered.
                if any(m["kind"] == "spotify_uri" for m in track["sources"]):
                    numbers.pop(track["track_id"], None)
            numbers = {key: n for key, n in numbers.items() if n not in matched.values()} | matched
            return page(status=200, uris=uris, numbers=numbers, filled=filled, matched=bool(matched),
                        arrange=all(track["track_number"] is None for track in tracks))
        numbers, problem = _bulk_numbers(tracks, len(uris))
        arrange, compared = _bool("arrange"), _bool("compared")
        if not problem and not compared:
            problem = t("media.bulk_unconfirmed")
        if request.form.get("fingerprint") != fingerprint:
            problem = t("media.bulk_changed")
        if problem:
            return page(problem, uris=uris, numbers=numbers, arrange=arrange)
        chosen = {key: uris[int(value) - 1] for key, value in numbers.items() if value}
        try:
            added = r.add_spotify_sources(edition_id, chosen, fingerprint)
        except ChangedEditionError:
            tracks, fingerprint = r.edition_sources(edition_id)
            return page(t("media.bulk_changed"), uris=uris, numbers=numbers, arrange=arrange)
        flash(t("media.bulk_done", added=added)
              + (" " + t("media.bulk_skipped", count=len(chosen) - added) if len(chosen) > added else ""))
        if arrange:  # Only the order is handed over; it is not stored until the next page is saved.
            order = sorted(chosen, key=lambda key: int(numbers[key]))
            target = url_for("web.media_edition_tracks", edition_id=edition_id, order=".".join(map(str, order)),
                             origin=return_origin())
        return redirect(target, 303)
    except ERRORS as exc:
        return _error(exc)


def _place(disc, number):
    return f"{disc or '—'}-{number}"


def _stored_rows(tracks, order):
    """The rows as stored, or in a provisional order that replaces the stored discs and numbers."""
    if order:
        rank = {key: n for n, key in enumerate(order)}
        return [dict(track, start="", number="", removed=False, missing=track["track_id"] not in rank)
                for track in sorted(tracks, key=lambda x: rank.get(x["track_id"], len(rank)))]
    rows, before, last = [], None, 0
    for track in tracks:
        disc, number = track["disc_side"] or track["disc_number"], track["track_number"]
        start = disc if disc is not None and disc != before else None
        if start is not None:
            before, last = disc, 0
        # Only a number that does not simply follow is shown as a given one.
        rows.append(dict(track, start=start or "", number=number if number not in (None, last + 1) else "",
                         removed=False, missing=False))
        last = number or last + 1
    return rows


def _entered_rows(tracks, order):
    """The submitted rows in their submitted order, and the first problem with them if any."""
    known = {track["track_id"]: track for track in tracks}
    # A form is sent in page order, so the title fields give the order of the rows.
    keys = [int(match[1]) for key in request.form if (match := re.fullmatch(r"title_([1-9][0-9]{0,18})", key))]
    rows, entries, problem = [], [], None
    for key in [key for key in keys if key in known] + [key for key in known if key not in keys]:
        track = known[key]
        title = request.form.get(f"title_{key}", track["title"]).strip()
        if title == track["title"].strip():
            title = track["title"]
        row = dict(track, title=title, start=request.form.get(f"start_{key}", "").strip()[:20],
                   number=request.form.get(f"number_{key}", "").strip()[:20],
                   removed=_bool(f"delete_{key}"), missing=bool(order) and key not in order)
        rows.append(row)
        start = None
        try:
            start = parse_disc(row["start"])
        except MediaResearchError:
            problem = problem or t("media.arrange_bad_start", title=track["title"])
        good = re.fullmatch(r"[1-9][0-9]{0,8}", row["number"])
        if row["number"] and not good:
            problem = problem or t("media.arrange_bad_number", title=track["title"])
        if not title or len(title) > 4096:
            problem = problem or t("media.arrange_bad_title", title=track["title"])
        entries.append((key, start, int(row["number"]) if good else None, row["removed"]))
    places = numbered_places(entries)
    seen = [(disc or 1, number) for disc, number in places.values()]
    repeated = list(dict.fromkeys(_place(*place) for place in places.values()
                                  if seen.count((place[0] or 1, place[1])) > 1))
    if repeated:
        problem = problem or t("media.arrange_repeated", numbers=", ".join(repeated))
    if any(row["removed"] for row in rows) and not _bool("confirm"):
        problem = problem or t("media.arrange_unconfirmed")
    return rows, places, set(keys) == set(known), problem


def media_edition_tracks(edition_id):
    """Order, number, rename and delete the tracks of one edition; everything is saved together."""
    posted = request.method == "POST"
    if posted:
        _post()
        if request.args or request.files:
            abort(400)
    given = (request.form if posted else request.args).get("order", "")
    if given and re.fullmatch(r"[1-9][0-9]{0,18}(\.[1-9][0-9]{0,18})*", given) is None:
        abort(400)
    order = list(dict.fromkeys(int(key) for key in given.split("."))) if given else []
    try:
        r = repo()
        edition = _find(media_snapshot(r)["editions"], "edition_id", edition_id)
        tracks, fingerprint = r.edition_tracks(edition_id)

        def page(rows, problem=None, status=200):
            return _render("media_edition_tracks.html", edition=edition, rows=rows, problem=problem, order=given,
                           fingerprint=fingerprint, can_cancel=AlbumOrigins(r).can_cancel(edition_id)), status
        if not posted:
            return page(_stored_rows(tracks, order))
        rows, places, complete, problem = _entered_rows(tracks, order)
        if request.form.get("fingerprint") != fingerprint or not complete:
            problem = t("media.arrange_changed")
        if problem:
            return page(rows, problem, 400)
        changes = {row["track_id"]: dict(title=row["title"], disc_number=places[row["track_id"]][0],
                                         track_number=places[row["track_id"]][1])
                   for row in rows if not row["removed"]}
        try:
            updated, deleted = r.save_edition_tracks(
                edition_id, changes, [row["track_id"] for row in rows if row["removed"]], fingerprint)
        except ChangedEditionError:
            tracks, fingerprint = r.edition_tracks(edition_id)
            return page(_entered_rows(tracks, order)[0], t("media.arrange_changed"), 400)
        flash(t("media.arrange_done", count=updated) + (" " + t("media.arrange_deleted", count=deleted) if deleted else ""))
        return redirect(url_for("web.media_edition", edition_id=edition_id, _anchor="edition-tracks"), 303)
    except ERRORS as exc:
        return _error(exc)


def media_edition_delete(edition_id):
    """Show what goes with an edition, then delete it as a whole after a backup."""
    posted = request.method == "POST"
    if posted:
        _post()
        if request.args or request.files:
            abort(400)
    try:
        r = repo()
        edition = _find(media_snapshot(r)["editions"], "edition_id", edition_id)
        deletion = EditionDeletion(r)

        def page(problem=None, status=200):
            counts, fingerprint = deletion.preview(edition_id)
            return _render("media_edition_delete.html", edition=edition, counts=counts, fingerprint=fingerprint,
                           backup_root=r.path.parent / "backups", problem=problem), status
        if not posted:
            return page()
        if not _bool("confirm"):
            return page(t("media.edition_delete_unconfirmed"), 400)
        try:
            saved = deletion.delete(edition_id, request.form.get("fingerprint"))
        except ChangedEditionError:
            return page(t("media.edition_delete_changed"), 400)
        flash(t("media.edition_delete_done", title=edition["title"], path=str(saved)))
        origin = return_link()
        return redirect(origin["href"] if origin and origin["kind"] == "gallery" else url_for("web.media_gallery"), 303)
    except ERRORS as exc:
        return _error(exc)


def media_track(track_id):
    try:
        r = repo()
        data = media_snapshot(r)
        track = _find(data["edition_tracks"],"track_id",track_id)
        links = _referenced_links(r,data,track_id)
        current = {x["reference"]["source_document_id"] for x in links if x["reference"]["state"] == "active"}
        def replaced(link):
            return (link["reference"]["state"] == "historical"
                    and link["reference"]["source_document_id"] in current)
        return _render("media_track.html", track=track, all_editions=data["editions"],
            edition=next((e for e in data["editions"] if e["edition_id"]==track["edition_id"]),None),
            sources=_open_sources(data["media_sources"], track_id), notes=_notes_of(r, [track_id]),
            links=[x for x in links if not replaced(x)], earlier_links=[x for x in links if replaced(x)])
    except ERRORS as exc:
        return _error(exc)


def media_open():
    """A local, CSRF-protected POST for a current stored reference only."""
    _post()
    required = {"csrf", "media_id", "fingerprint"}
    if (request.remote_addr != "127.0.0.1" or request.args or request.files
            or set(request.form) - {"link_id", "origin"} != required):
        abort(400)
    try:
        r = repo()
        data = media_snapshot(r)
        source = _find(data["media_sources"], "media_id", _i("media_id", required=True))
        track_id = source["track_id"]
        destination = url_for("web.media_track", track_id=track_id)
        if "link_id" in request.form:
            link_id = _i("link_id", required=True)
            link = _find(data["recording_media_links"], "link_id", link_id)
            if link["track_id"] != track_id:
                abort(400)
            ref = _find(_referenced_links(r, data, track_id), "link_id", link_id)["reference"]
            if ref["state"] == "active" and ref["artifact_id"] is not None:
                destination = url_for("web.detail_page", section="recordings",
                    source_id=ref["source_document_id"], artifact=ref["artifact_id"],
                    record_id=ref["recording_id"])
        try:
            if request.form["fingerprint"] != source_fingerprint(source):
                raise MediaOpenError("open_stale")
            launch_source(source)
        except MediaOpenError as exc:
            flash(t("media." + exc.reason))
        else:
            return "", 204  # The person stays where they are; the page is not loaded again.
        return redirect(destination, code=303)
    except ERRORS as exc:
        return _error(exc)


def media_playing():
    """What Spotify plays now, for filling in a form. Registers nothing."""
    _post()
    if (request.remote_addr != "127.0.0.1" or request.args or request.files
            or set(request.form) != {"csrf", "title"}
            or any(len(request.form.getlist(key)) != 1 for key in request.form)):
        abort(400)
    try:
        track = playing_track()
    except MediaOpenError as exc:
        return dict(message=t("media." + exc.reason))
    names = " ／ ".join(track[key] for key in ("title", "artist", "album") if track[key])
    return dict(uri=track["uri"], message=t("media.playing_read", track=names or track["uri"]),
                replace=t("media.playing_replace", track=track["title"] or track["uri"]),
                kept=t("media.playing_kept"), note=t("media.playing_check"),
                differs=(t("media.playing_differs", title=request.form["title"])
                         if titles_differ(request.form["title"], track["title"]) else ""))


def media_gallery():
    try:
        r = repo()
        data = media_snapshot(r)
        scope = request.args.get("scope","")
        view = request.args.get("view","")
        if view not in ("","list"):
            abort(400)
        criteria = {}
        selected = request.args.getlist("source")
        from .metadata_views import display_sources
        sources = [row for row in display_sources(r.core_path) if row["is_enabled"]]
        if any(value not in {row["source_document_id"] for row in sources} for value in selected):
            abort(400)
        values = {key:request.args.get(key,"") for key in
                  ("title","date","place","personnel_names","section","recording_title","review_required")}
        if any(len(value)>4096 for value in values.values()):
            abort(400)
        match = request.args.get("match","partial")
        if match not in ("exact","partial"):
            abort(400)
        matched = None
        q = request.args.get("q","").strip()[:200]
        # Recording conditions entered without choosing a target still apply.
        if not scope and (selected or any(value.strip() for value in values.values())):
            session_only = any(values[key].strip() for key in ("section","recording_title","review_required"))
            scope = "sessions" if session_only else "recordings"
        if scope in ("recordings","sessions"):
            keys = ("title","date","place","personnel_names")
            if scope == "sessions":
                keys += ("section","recording_title")
                review = values["review_required"]
                if review not in ("","yes","no"):
                    abort(400)
                criteria["review_required"] = None if not review else review=="yes"
            criteria.update({key: (tuple(v.strip() for v in values[key].splitlines() if v.strip())
                                    if key=="personnel_names" else values[key] if values[key].strip() else None)
                             for key in keys})
            operation = search.search_recordings if scope=="recordings" else search.search_sessions
            matched = operation(r.core_path, **criteria, source_ids=selected, match=match,
                               sort="source", result_projection=lambda items:matched_recordings(items,scope))
        elif scope:
            abort(400)
        result = project_gallery(data,matched)
        needle = q.casefold()
        cards = [card for card in result["cards"] if not needle or needle in " ".join(
            str(card.get(key) or "") for key in ("title","artist","label","catalog_number")).casefold()]
        order = _edition_order("gallery_", EDITION_SIZES)
        cards, size = _sorted_editions(cards,order), order["page_size"]
        total = len(cards)
        pages = max(1,(total+size-1)//size)
        number = request.args.get("gallery_page","1")
        # A page that no longer exists (after a deletion, say) shows the nearest one.
        page = min(max(int(number),1),pages) if number.isdecimal() and len(number)<10 else 1
        def address(**changes):
            args=request.args.to_dict(flat=False)
            args.update({key:[str(value)] for key,value in changes.items()})
            args={key:kept for key,values in args.items() if (kept:=[value for value in values if value])}
            return url_for("web.media_gallery")+("?"+urlencode(args,doseq=True) if args else "")
        def page_url(n):
            return address(gallery_page=n)
        back_args = request.args.to_dict(flat=False)
        for key in ("scope","q","view","gallery_page","gallery_sort","gallery_direction","gallery_page_size"):
            back_args.pop(key,None)
        back_url = (url_for("web.search_page",section=scope)+"?"+urlencode(back_args,doseq=True)
                    if scope else None)
        return _render("media_gallery.html",result=result,cards=cards[(page-1)*size:page*size],order=order,
            total=total,page=page,pages=pages,page_url=page_url,initialized=r.path.exists(),
            scope=scope,q=q,view=view,views=[(key,address(view=key)) for key in ("","list")],
            unsorted=sum(map(len,_unsorted(data))),values=values,sources=sources,selected=selected,match=match,back_url=back_url)
    except ERRORS as exc:
        return _error(exc)


def media_link():
    try:
        r = repo()
        if request.method == "GET":
            source_id, record_id=request.args.get("source_id"),request.args.get("record_id")
            artifact=int(request.args.get("artifact",""))
            if not source_id or not record_id or artifact<1:
                abort(400)
            ref=_recording_context(r,source_id,artifact,record_id)
            # There is no separate registration screen: old addresses go to the recording page.
            return redirect(url_for("web.detail_page",section="recordings",source_id=source_id,
                artifact=artifact,record_id=record_id,_anchor="register-source"))
        _post()
        reference=dict(source_document_id=_s("source_id",required=True),artifact_id=_i("artifact",required=True),
            payload_sha256=_s("payload_sha256",required=True),recording_id=_s("record_id",required=True),
            confirmation=_s("confirmation",required=True),evidence=_s("evidence"),notes=_s("notes"))
        # Reject stale or fabricated hidden fields before any initialization.
        capture_recording(r.core_path, **{k:reference[k] for k in (
            "source_document_id","artifact_id","payload_sha256","recording_id")})
        mode=_s("mode",required=True)
        if mode=="existing":
            track_id=_i("track_id",required=True)
            r.link_recording(track_id,**reference)
        elif mode=="new":
            locator=_s("locator")
            media=(_s("kind",required=True),locator) if locator else None
            title=_s("title",required=True)
            edition_id=_i("edition_id")
            new_edition=_s("new_edition")
            if new_edition and edition_id is not None:
                raise MediaResearchError("Choose a new or existing edition")
            if not r.path.exists():
                r.initialize()
            r.create_linked_track(title=title,edition_id=edition_id,new_edition=new_edition,
                disc_number=_s("disc_number"),track_number=_i("track_number"),media=media,**reference)
        else:
            abort(400)
        flash(t("media.saved"))
        return redirect(url_for("web.detail_page",section="recordings",
            source_id=reference["source_document_id"],record_id=reference["recording_id"],
            artifact=reference["artifact_id"]),303)
    except StaleRecordingError as exc:
        return _error(exc,409)
    except ERRORS as exc:
        return _error(exc)


def _uploaded_image(operation):
    item=request.files.get("image")
    if item is None or not item.filename:
        raise MediaResearchError("Select an image")
    name=item.filename.replace("\\","/").rsplit("/",1)[-1]
    if not name or name in (".","..") or "\x00" in name or len(name.encode("utf-8"))>255:
        raise MediaResearchError("Invalid image filename")
    with tempfile.TemporaryDirectory(prefix="jdl-artwork-") as tmp:
        path=Path(tmp)/name
        data=item.stream.read(MAX_IMAGE_BYTES+1)
        if not 0<len(data)<=MAX_IMAGE_BYTES:
            raise MediaResearchError("Invalid image size")
        path.write_bytes(data)
        return operation(path)


def media_action():
    _post()
    try:
        r=repo()
        art=ArtworkRepository(r)
        action=_s("action",required=True)
        target=url_for("web.media_library")
        if action in ("delete_track","delete_media","unlink","delete_artwork","purge_unused") and not _bool("confirm"):
            raise MediaResearchError("Explicit confirmation required")
        if action=="initialize":
            r.initialize()
        elif action=="create_edition":
            key=r.create_edition(**_edition_values())
            target=url_for("web.media_edition",edition_id=key)
        elif action in ("assign_edition","create_edition_and_assign"):
            key=_i("track_id",required=True)
            if action=="assign_edition":
                eid=r.assign_track_edition(key,edition_id=_i("edition_id",required=True))
            else:
                eid=r.assign_track_edition(key,new_edition=_edition_values())
            target=url_for("web.media_edition",edition_id=eid)
            flash(t("media.edition_assigned"))
            return redirect(target,303)
        elif action=="update_edition":
            key=_i("edition_id",required=True)
            r.update_edition(key,**_edition_values())
            target=url_for("web.media_edition",edition_id=key)
        elif action=="create_track":
            key=r.create_track(**_track_values())
            target=url_for("web.media_track",track_id=key)
        elif action=="update_track":
            key=_i("track_id",required=True)
            r.update_track(key,**_track_values())
            target=url_for("web.media_track",track_id=key)
        elif action=="delete_track":
            key=_i("track_id",required=True)
            eid=_find(media_snapshot(r)["edition_tracks"],"track_id",key)["edition_id"]
            r.delete_track(key)
            if eid is not None:
                target=url_for("web.media_edition",edition_id=eid)
        elif action in ("create_media","update_media","delete_media","update_link","unlink"):
            # Obtain the return track from stored records, not an arbitrary redirect.
            data=media_snapshot(r)
            if action=="create_media":
                key=_i("track_id",required=True)
                r.create_media(key,_s("kind",required=True),_s("locator",required=True),notes=_s("notes"))
            elif action in ("update_media","delete_media"):
                mid=_i("media_id",required=True)
                key=_find(data["media_sources"],"media_id",mid)["track_id"]
                if action=="update_media":
                    r.update_media(mid,kind=_s("kind",required=True),locator=_s("locator",required=True),notes=_s("notes"))
                else:
                    r.delete_media(mid)
            else:
                lid=_i("link_id",required=True)
                key=_find(data["recording_media_links"],"link_id",lid)["track_id"]
                if action=="update_link":
                    r.update_link(lid,confirmation=_s("confirmation",required=True),
                                  evidence=_s("evidence"),notes=_s("notes"))
                else:
                    r.unlink(lid)
            target=url_for("web.media_track",track_id=key)
        elif action in ("register_artwork","update_artwork","replace_artwork","delete_artwork"):
            edition_id=_i("edition_id")
            if action=="register_artwork":
                _uploaded_image(lambda path:art.register(path,edition_id=edition_id,primary=_bool("primary"),
                    source=_s("source"),rights_note=_s("rights_note"),notes=_s("notes")))
            else:
                aid=_i("artwork_id",required=True)
                prior=_find(media_snapshot(r)["artworks"],"artwork_id",aid)
                if action=="update_artwork":
                    art.update(aid,edition_id=edition_id,primary=_bool("primary"),
                               source=_s("source"),rights_note=_s("rights_note"),notes=_s("notes"))
                else:
                    edition_id=prior["edition_id"]
                    if action=="replace_artwork":
                        _uploaded_image(lambda path:art.replace_image(aid,path))
                    else:
                        art.delete(aid)
            if edition_id is not None:
                target=url_for("web.media_edition",edition_id=edition_id)
        elif action=="create_backup":
            create_media_bundle(r.path)
            target=url_for("web.backups_view",_anchor="media-backup")
        elif action=="purge_unused":
            result=art.purge_unused()
            flash(t("media.purge_result",removed=len(result["removed"]),skipped=len(result["skipped"])))
            return redirect(target,303)
        else:
            abort(400)
        flash(t("media.saved"))
        return redirect(target,303)
    except ERRORS as exc:
        return _error(exc)


def media_image(artwork_id):
    try:
        data,mime=ArtworkRepository(repo()).read_image(artwork_id,thumbnail=True)
        return Response(data,mimetype=mime)
    except ERRORS:
        abort(404)
