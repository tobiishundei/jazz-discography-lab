"""Recording notes: text, conclusions, stated recordings and audio of one performance."""
from datetime import datetime
import re
from urllib.parse import urlencode

from flask import Response, abort, current_app, flash, redirect, request, url_for

from jdl import search
from jdl.album_research.library import AlbumLibraryError
from jdl.media_research import RecordingNotes, StaleRecordingError
from jdl.media_research.gallery import media_snapshot
from jdl.media_research.recording_notes import (CONFIRMATIONS, MAX_BODY, MAX_CONCLUSIONS, MAX_ITEM, AlreadyNotedError,
                                                ChangedNoteError, place_key)
from .album_edition_views import _load
from .album_library_views import PAGE_SIZES, _choice, _local_owner, _number, _refused
from .i18n import t
from .management_views import message
from .media_views import (ERRORS, _bool, _error, _i, _open_sources, _post, _render, _s,
                          _track_summaries, member_state, repo)
from .navigation import return_link
from .note_statements import album_member_states, recording_statements, track_statement

SORTS = ("updated", "title", "artist")
SHOWN = ("", "written", "review")
SPARE_ROWS = 3


def _store():
    return RecordingNotes(repo())


def _local_time(stamp):
    return datetime.fromisoformat(stamp).astimezone().strftime("%Y-%m-%d %H:%M")


def _plain(value):
    return " ".join((value or "").split()).casefold()


def _once(values):
    return list(dict.fromkeys(value for value in values if value))


def _summary(note):
    """The stated matrix numbers and dates that tell takes of one title apart."""
    stated = [row["evidence"] for row in note["members"]]
    return dict(matrices=_once(e.get("matrix") for e in stated),
                dates=_once(d["date"] for e in stated for d in e.get("dates", ())),
                sources=len({(row["kind"], row["source_key"]) for row in note["members"]}))


def _searched(note):
    stated = [row["evidence"] for row in note["members"]]
    return "\n".join(filter(None, (
        note["title"], note["artist"], note["body"],
        *(part for c in note["conclusions"] for part in (c["item"], c["value"], c["basis"])),
        *(part for e in stated for part in (e.get("title"), e.get("matrix"), e.get("session_title_raw"),
                                            e.get("source_name"))),
        *(d[key] for e in stated for d in e.get("dates", ()) for key in ("date", "raw"))))).casefold()


def _needs_review(note):
    return any(row["confirmation"] != "confirmed" for name in ("conclusions", "members", "tracks") for row in note[name])


def recording_notes():
    q = request.args.get("q", "").strip()[:200]
    sort, direction = _choice("sort", SORTS, "updated"), _choice("direction", ("asc", "desc"), "desc")
    show = _choice("show", SHOWN, "")
    size, number = _number(request.args.get("page_size", "50")), request.args.get("page", "1")
    if size not in PAGE_SIZES:
        abort(400)
    try:
        store = _store()
        rows, shared = store.all(), store.shared_tracks()
        having_audio = {row["track_id"] for row in media_snapshot(repo())["media_sources"]}
        from .carry_over_views import waiting_notes  # That module builds on this one.
        waiting = waiting_notes() if rows else 0
    except ERRORS as exc:
        return _error(exc)
    registered, needle = len(rows), q.casefold()
    rows = [row for row in rows if needle in _searched(row)
            and (show != "written" or row["body"] or row["conclusions"]) and (show != "review" or _needs_review(row))]
    rows.sort(key=lambda row: (row["title"].casefold(), row["note_id"]))
    key = {"updated": "updated_at"}.get(sort, sort)
    known = [row for row in rows if row[key]]  # Without an artist: last in either direction.
    rows = (sorted(known, key=lambda row: row[key].casefold(), reverse=direction == "desc")
            + [row for row in rows if not row[key]])
    total = len(rows)
    pages = max(1, (total + size - 1) // size)
    page = min(max(int(number), 1), pages) if number.isdecimal() and len(number) < 10 else 1

    def page_url(n):
        return request.path + "?" + urlencode(request.args.to_dict(flat=False) | {"page": [str(n)]}, doseq=True)
    rows = [dict(row, **_summary(row), updated=_local_time(row["updated_at"]),
                 audio=len(having_audio & set(shared.of_note(row["note_id"])))) for row in rows[(page - 1) * size:page * size]]
    return _render("recording_notes.html", rows=rows, registered=registered, total=total, page=page, pages=pages,
                   page_size=size, page_url=page_url, q=q, sort=sort, descending=direction == "desc", show=show, waiting=waiting,
                   shows=[(name, t("recording_note.show." + (name or "all"))) for name in SHOWN],
                   sorts=[(name, t("recording_note.sort." + name)) for name in SORTS])


def _differing(members):
    """Rows whose statements differ between recordings. Releases are listed differently by every source."""
    def several(values):
        return len(set(filter(None, values))) > 1
    stated = [row["evidence"] for row in members]
    found = {name for name in ("title", "matrix") if several(_plain(e.get(name)) for e in stated)}
    for name in ("date", "place"):
        if several("\n".join(sorted({_plain(d[name]) for d in e.get("dates", ()) if d[name]})) for e in stated):
            found.add(name)
    people = [e.get("personnel", ()) for e in stated]
    # Without separate names only the wording could be compared.
    if all(p["names"] for rows in people for p in rows) and several(
            "\n".join(sorted({_plain(name) for p in rows for name in p["names"]})) for rows in people):
        found.add("personnel")
    return found


def _found(key):
    row = _store().get(key)
    if row is None:
        abort(404)
    return row


def _audio(note, data):
    """Tracks of a note with their sources and the ways they belong to it."""
    summaries = {row["track_id"]: row for row in _track_summaries(data)}
    tied = {row["track_id"]: row for row in note["tracks"]}
    names = {place_key(row): row["evidence"]["source_name"] for row in note["members"]}
    shared = _store().shared_tracks()
    return [dict(summaries[track_id], sources=_open_sources(data["media_sources"], track_id), review=review,
                 tie=tied.get(track_id), via=_once(names.get(place) for place in shared.places(note["note_id"], track_id)))
            for track_id, review in sorted(shared.of_note(note["note_id"]).items())]


def recording_note(note_id):
    try:
        note = _found(note_id)
        repository = repo()
        for row in note["members"]:
            if row["kind"] == "recording":
                row.update(member_state(repository, row))
        album_member_states(note["members"])
        # A statement of a former analysis steps back once the present one is on the note.
        current = {row["source_key"] for row in note["members"] if row["state"] == "active"}
        earlier = [row for row in note["members"] if row["state"] == "historical" and row["source_key"] in current]
        members = [row for row in note["members"] if row not in earlier]
        data = media_snapshot(repository)
        audio = _audio(note, data)
        on_note = {row["track_id"] for row in audio}
        return _render("recording_note.html", note=note, updated=_local_time(note["updated_at"]),
                       members=members, earlier=earlier, differing=_differing(members), audio=audio, editions=data["editions"],
                       unlinked_tracks=[row for row in _track_summaries(data) if row["track_id"] not in on_note])
    except ERRORS as exc:
        return _error(exc)


def _entered():
    """(entered values, problem). Nothing that was typed is dropped, however wrong it is."""
    form = request.form
    body = form.get("body", "").replace("\r\n", "\n").replace("\r", "\n")
    entered = dict(title=form.get("title", "").strip(), artist=form.get("artist", "").strip() or None, body=body)
    rows, problem = [], None
    for number in sorted({int(m[1]) for m in map(re.compile(r"item_([0-9]{1,3})").fullmatch, form) if m}):
        row = {name: form.get(f"{name}_{number}", "").strip() for name in ("item", "value", "basis")}
        row["confirmation"] = form.get(f"confirmation_{number}", "")
        if row["confirmation"] not in CONFIRMATIONS:
            abort(400)
        if not (row["item"] or row["value"] or row["basis"]):
            continue
        rows.append(row)
        if not row["item"] or not row["value"]:
            problem = problem or t("recording_note.incomplete_conclusion")
        if len(row["item"]) > MAX_ITEM or max(len(row["value"]), len(row["basis"])) > 4096:
            problem = problem or t("recording_note.too_long")
    if len(rows) > MAX_CONCLUSIONS:
        problem = problem or t("recording_note.too_many", count=MAX_CONCLUSIONS)
    if len(body) > MAX_BODY:
        problem = t("recording_note.body_too_long", count=f"{len(body):,}", limit=f"{MAX_BODY:,}")
    if not entered["title"] or max(len(entered["title"]), len(entered["artist"] or "")) > 4096:
        problem = t("recording_note.title_missing" if not entered["title"] else "recording_note.too_long")
    if "\x00" in "".join(form.values()):
        abort(400)
    return dict(entered, conclusions=rows), problem


def _edit_page(entered, *, key=None, written="", problem=None, stored=None, status=200):
    return _render("recording_note_edit.html", note=entered, note_id=key, written=written, problem=problem,
                   stored=stored, max_body=MAX_BODY, max_item=MAX_ITEM,
                   spare=max(0, min(SPARE_ROWS, MAX_CONCLUSIONS - len(entered["conclusions"]))),
                   items=[t("recording_note.item." + name) for name in ("date", "place", "personnel", "title", "matrix", "take")]), status


def _written_fields(entered):
    return dict(title=entered["title"], artist=entered["artist"], body=entered["body"],
                conclusions=[dict(row, basis=row["basis"] or None) for row in entered["conclusions"]])


def recording_note_new():
    if request.method == "GET":
        return _edit_page(dict(title="", artist=None, body="", conclusions=[]))
    _post()
    entered, problem = _entered()
    if problem:
        return _edit_page(entered, problem=problem, status=400)
    try:
        key = _store().create(**_written_fields(entered))
    except ERRORS as exc:
        return _error(exc)
    flash(t("recording_note.created"))
    return redirect(url_for("web.recording_note", note_id=key), 303)


def recording_note_edit(note_id):
    try:
        if request.method == "GET":
            row = _found(note_id)
            return _edit_page(row, key=note_id, written=row["written"])
        _post()
        _found(note_id)
        entered, problem = _entered()
        written = request.form.get("written", "")
        if problem:
            return _edit_page(entered, key=note_id, written=written, problem=problem, status=400)
        store = _store()
        try:
            store.save(note_id, written=written, **_written_fields(entered))
        except ChangedNoteError:
            # Keep what was typed beside the stored text; saving again is then a decision.
            stored = _found(note_id)
            return _edit_page(entered, key=note_id, written=stored["written"], stored=stored,
                              problem=t("recording_note.changed_elsewhere"), status=409)
    except ERRORS as exc:
        return _error(exc)
    flash(t("recording_note.saved"))
    return redirect(url_for("web.recording_note", note_id=note_id), 303)


def _judgement():
    confirmation = _s("confirmation", required=True)
    if confirmation not in CONFIRMATIONS:
        abort(400)
    return dict(basis=_s("basis"), confirmation=confirmation)


def _statement(values):
    """The recording or the track of an album that a form or link names, only while it is in use."""
    if values.get("analysis"):
        loaded = _load(_number(values["analysis"]), values.get("anchor", ""))
        if loaded is None:
            raise StaleRecordingError("Album analysis changed")
        source, album, _, compared = loaded
        return track_statement(source, album, compared, values.get("track", ""))
    source_id, record_id = values.get("source_id"), values.get("record_id")
    artifact = _number(values.get("artifact", ""))
    if not source_id or not record_id:
        abort(400)
    return recording_statements(source_id, artifact, [record_id])[0]


def alike_notes(notes, stated):
    """Notes in the order of titles, each with whether a stated matrix number or title is on it."""
    matrices = {_plain(e["matrix"]) for e in stated if e["matrix"]}
    titles = {_plain(e["title"]) for e in stated if e["title"]}
    rows = [dict(row, **_summary(row)) for row in notes]
    for row in rows:
        own = {_plain(row["title"]), *(_plain(m["evidence"].get("title")) for m in row["members"])}
        row["alike"] = bool(matrices & set(map(_plain, row["matrices"])) or titles & own)
    return sorted(rows, key=lambda row: (row["title"].casefold(), row["note_id"]))


def recording_note_add():
    """Put a stated recording on a new or an existing note."""
    if request.method == "POST":
        _post()
    try:
        stated, store = _statement(request.form if request.method == "POST" else request.args), _store()
        place, evidence = stated["place"], stated["evidence"]
        if request.method == "GET":
            return _render("recording_note_add.html", stated=stated, evidence=evidence, artist=stated["artist"],
                           mine=alike_notes(store.all(), [evidence]), noted=store.for_place(place))
        mode = _s("mode", required=True)
        if mode not in ("new", "existing"):
            abort(400)
        member = dict(place=place, evidence=evidence, **_judgement())
        if mode == "new":
            key = store.create(_s("title", required=True), artist=_s("artist"), member=member)
        else:
            key = _i("note_id", required=True)
            store.add_member(key, **member)
    except AlbumLibraryError as exc:
        return _refused(exc)
    except StaleRecordingError as exc:
        return _error(exc, 409)
    except AlreadyNotedError:
        return message(t("recording_note.already_noted"), 409)
    except search.SearchError:
        abort(400)
    except ERRORS as exc:
        return _error(exc)
    flash(t("recording_note.recording_added"))
    return redirect(url_for("web.recording_note", note_id=key), 303)


def recording_note_track():
    """Register audio for a note, or tie a registered track to it."""
    _post()
    try:
        store, key, mode = _store(), _i("note_id", required=True), _s("mode", required=True)
        if mode == "existing":
            store.add_track(key, _i("track_id", required=True), **_judgement())
        elif mode == "new":
            locator, edition_id, new_edition = _s("locator"), _i("edition_id"), _s("new_edition")
            store.create_track(key, title=_s("title", required=True), edition_id=edition_id, new_edition=new_edition,
                               disc_number=_s("disc_number"), track_number=_i("track_number"),
                               media=(_s("kind", required=True), locator) if locator else None, **_judgement())
        else:
            abort(400)
    except AlreadyNotedError:
        return message(t("recording_note.already_tied"), 409)
    except ERRORS as exc:
        return _error(exc)
    flash(t("media.saved"))
    return redirect(url_for("web.recording_note", note_id=key, _anchor="note-audio"), 303)


def recording_note_action():
    """Recordings and tracks on a note. The text itself is changed only on its own page."""
    _post()
    action = _s("action", required=True)
    if action in ("remove_member", "remove_track") and not _bool("confirm"):
        abort(400)
    try:
        store = _store()
        if action == "update_member":
            key = store.update_member(_i("member_id", required=True), **_judgement())
        elif action == "remove_member":
            key = store.remove_member(_i("member_id", required=True))
        elif action == "update_track":
            key = store.update_track(_i("link_id", required=True), **_judgement())
        elif action == "remove_track":
            key = store.remove_track(_i("link_id", required=True))
        else:
            abort(400)
    except ERRORS as exc:
        return _error(exc)
    flash(t("recording_note.saved"))
    return redirect(url_for("web.recording_note", note_id=key), 303)


def recording_note_delete(note_id):
    """Show what goes, then delete it as a whole after a backup."""
    try:
        r = repo()
        if request.method == "POST":
            _post()
        row = _found(note_id)

        def page(problem=None, status=200):
            return _render("recording_note_delete.html", note=row, problem=problem,
                           backup_root=r.path.parent / "backups"), status
        if request.method == "GET":
            return page()
        if not _bool("confirm"):
            return page(t("recording_note.delete_unconfirmed"), 400)
        try:
            saved = RecordingNotes(r).delete(note_id, request.form.get("fingerprint"))
        except ChangedNoteError:
            row = _found(note_id)
            return page(t("recording_note.delete_changed"), 400)
    except ERRORS as exc:
        return _error(exc)
    flash(t("recording_note.deleted", title=row["title"], path=str(saved)))
    origin = return_link()
    return redirect(origin["href"] if origin and origin["kind"] == "recording-notes" else url_for("web.recording_notes"), 303)


def _as_text(note, data):
    """One note as plain text that can be read without this application."""
    lines = [note["title"], "=" * 40]
    if note["artist"]:
        lines.append(f"{t('media.artist')}: {note['artist']}")
    lines.append(f"{t('recording_note.sort.updated')}: {_local_time(note['updated_at'])}")

    def judged(entry):
        lines.append(f"  {t('media.confirmation')}: {t('media.' + entry['confirmation'])}")
        if entry["basis"]:
            lines.append(f"  {t('recording_note.basis')}: {entry['basis']}")
    if note["conclusions"]:
        lines += ["", f"[{t('recording_note.conclusions')}]"]
        for entry in note["conclusions"]:
            lines.append(f"- {entry['item']}: {entry['value']}")
            judged(entry)
    if note["body"]:
        lines += ["", f"[{t('recording_note.body')}]", note["body"]]
    if note["members"]:
        lines += ["", f"[{t('recording_note.recordings')}]"]
        for entry in note["members"]:
            stated = entry["evidence"]
            lines.append("- " + " / ".join(filter(None, (stated["title"], stated["matrix"], stated["source_name"]))))
            lines += [f"  {fact['raw']}" for fact in stated["dates"] if fact["raw"]]
            lines += [f"  {person['text_raw']}" for person in stated["personnel"] if person["text_raw"]]
            if stated["releases"]:
                lines.append(f"  {stated['releases']}")
            judged(entry)
    audio = _audio(note, data)
    if audio:
        lines += ["", f"[{t('recording_note.audio')}]"]
        for track in audio:
            lines.append("- " + " / ".join(filter(None, (track["title"], (track["edition"] or {}).get("title")))))
            lines += [f"  {t('media.kind_' + source['kind'])}: {source['locator']}" for source in track["sources"]]
    return "\n".join(lines) + "\n"


def recording_note_export():
    """All notes, or one of them, as one text file."""
    _post()
    _local_owner()
    try:
        key = _i("note_id")
        rows, data = _store().all() if key is None else [_found(key)], media_snapshot(repo())
        text = "\n\n".join(_as_text(row, data) for row in rows)
    except ERRORS as exc:
        return _error(exc)
    if not rows:
        return message(t("recording_note.none"), 409)
    name = "jdl-recording-notes-" + ("" if key is None else f"{key}-") + datetime.now().strftime("%Y%m%d-%H%M%S") + ".txt"
    # The mark lets text editors on any system recognize the encoding.
    return Response("\ufeff" + text, mimetype="text/plain",
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})
