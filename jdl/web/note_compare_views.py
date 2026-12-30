"""Bring recordings of an album together with those of another source, and join two notes."""
import hashlib
import json

from flask import abort, flash, redirect, request, url_for

from jdl import search
from jdl.album_research.library import AlbumLibraryError
from jdl.album_research.registered import session_sources
from jdl.album_research.search import album_matches
from jdl.media_research import RecordingNotes, StaleRecordingError
from jdl.media_research.recording_notes import (MAX_BODY, MAX_CONCLUSIONS, AlreadyNotedError, ChangedNoteError,
                                                NoteLimitError, place_key)
from .album_edition_views import _load, _number_key, title_parts
from .album_library_views import _core, _number, _refused, library
from .i18n import t
from .management_views import message
from .media_views import ERRORS, _bool, _error, _i, _post, _render, repo
from .note_statements import album_statements, session_statements
from .recording_note_views import _judgement, _plain, alike_notes

SHOWN = 50  # Other albums and sessions offered at once.
_ADDRESS = ("analysis", "anchor", "with_analysis", "with_anchor", "with_source", "with_artifact", "with_session")


def _numbers(album):
    return {key for row in (album, *(r for r in album["related_releases"] if r["kind"] == "release"))
            if (key := _number_key(row["label"], row["catalog_number"]))}


def _other_albums(source, album, q):
    """Albums to compare with: those that match the words, or else the same number or title."""
    numbers, title = _numbers(album), _plain(title_parts(album["title_raw"])[1])
    rows = []
    for other in library().sources():
        if not other["is_enabled"]:
            continue
        for row in library().albums(other["active_analysis_id"])[0]:
            if other["album_source_id"] == source["album_source_id"] and row["anchor"] == album["anchor"]:
                continue
            alike = bool(numbers & _numbers(row)) or _plain(title_parts(row["title_raw"])[1]) == title
            if alike if not q else any(album_matches(row, **dict(dict.fromkeys(
                    ("title", "number", "year", "track_title"), ""), **{name: q}), people=(), mode="partial")
                    for name in ("title", "number", "track_title")):
                rows.append(dict(title=row["title_raw"], source_name=other["name"], alike=alike,
                                 detail=" · ".join(filter(None, (row["identifier_raw"], row["year_raw"]))),
                                 address=dict(with_analysis=other["active_analysis_id"], with_anchor=row["anchor"])))
    rows.sort(key=lambda row: (not row["alike"], row["title"].casefold(), row["source_name"].casefold()))
    return rows


def _other_sessions(album, q):
    """Sessions to compare with: those that match the words, or else the album's own dates."""
    dates = list(dict.fromkeys(value["value"] for s in album["sessions"] for value in (s["date"] or {}).get("values", ())
                               if value.get("value")))
    asked = [dict(title=q), dict(recording_title=q), dict(date=q)] if q else [dict(date=date) for date in dates[:12]]
    rows = {}
    for wanted in asked:
        for item in search.search_sessions(_core(), page_size=SHOWN + 1, **wanted).items:
            rows.setdefault((item["source_document_id"], item["record_id"]), dict(
                title=item["record"].get("title_raw"), source_name=item["source_name"], alike=not q,
                detail=" / ".join(dict.fromkeys(f["raw"] for f in item["date_place_sources"] if f.get("raw"))),
                address=dict(with_source=item["source_document_id"], with_artifact=item["common_json_document_id"],
                             with_session=item["record_id"])))
    return list(rows.values())


def _sides(values):
    """((heading, statements) of the album, the same of the other side or None)."""
    loaded = _load(_number(values.get("analysis", "")), values.get("anchor", ""))
    if loaded is None:
        raise StaleRecordingError("Album analysis changed")
    source, album, _, compared = loaded
    first = _album_side(source, album, compared)
    if values.get("with_analysis"):
        other = _load(_number(values["with_analysis"]), values.get("with_anchor", ""))
        if other is None:
            raise StaleRecordingError("Album analysis changed")
        return loaded, first, _album_side(other[0], other[1], other[3])
    if values.get("with_session"):
        return loaded, first, session_statements(values.get("with_source", ""), _number(values.get("with_artifact", "")),
                                                 values["with_session"])
    return loaded, first, None


def _album_side(source, album, compared):
    return (dict(title=album["title_raw"], source_name=source["name"], url=url_for(
        "web.album_detail", analysis=source["active_analysis_id"], anchor=album["anchor"])),
        album_statements(source, album, compared))


def _only(rows, key):
    """{key: index} of the keys that one row alone has."""
    found = {}
    for index, row in enumerate(rows):
        if key(row):
            found.setdefault(key(row), []).append(index)
    return {value: places[0] for value, places in found.items() if len(places) == 1}


def _matrix(row):
    return "".join(_plain(row["evidence"]["matrix"]).split())


def _title(row):
    return _plain(row["evidence"]["title"])


def candidates(left, right):
    """{left index: (right index, reason)} where the statement is the only equal one on both sides.

    Equal titles with different matrix numbers may be different takes, so they are never proposed.
    """
    found, taken = {}, set()
    for reason, key in (("matrix", _matrix), ("title", _title)):
        mine, theirs = _only(left, key), _only(right, key)
        for value in mine.keys() & theirs.keys():
            i, j = mine[value], theirs[value]
            numbers = {_matrix(left[i]), _matrix(right[j])} - {""}
            if i not in found and j not in taken and len(numbers) < 2:
                found[i] = j, reason
                taken.add(j)
    return found


def _rows(left, right, noted):
    """Every track of the album with what is known about its counterpart."""
    places = {place_key(row["place"]): index for index, row in enumerate(right)}
    proposed, rows = candidates(left, right), []
    for index, row in enumerate(left):
        note = noted.get(place_key(row["place"]))
        same = places.get(place_key(row["place"]))
        together = next((j for key, j in places.items() if note and noted.get(key, {}).get("note_id") == note["note_id"]),
                        None)
        candidate, reason = proposed.get(index, (None, None))
        state = "open"
        if same is not None:
            state, candidate, reason = "same", same, None
        elif together is not None:
            state, candidate, reason = "together", together, None
        elif candidate is not None and note and noted.get(place_key(right[candidate]["place"])):
            state = "separate"
        rows.append(dict(row, index=index, note=note, state=state, candidate=candidate, reason=reason,
                         other=right[candidate] if candidate is not None else None,
                         other_note=noted.get(place_key(right[candidate]["place"])) if candidate is not None else None))
    return rows


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode("ascii")).hexdigest()


def _plan(left, right, noted, chosen):
    """What saving the chosen pairs does to the notes."""
    plan = []
    for i, j in chosen:
        first, second = left[i], right[j]
        notes = [noted.get(place_key(row["place"])) for row in (first, second)]
        ids = {note["note_id"] for note in notes if note}
        action = "separate" if len(ids) == 2 else "together" if all(notes) else "join" if ids else "new"
        if place_key(first["place"]) == place_key(second["place"]):
            action = "same"
        plan.append(dict(first=first, second=second, action=action, note=next(filter(None, notes), None),
                         notes=notes, members=[row for row, note in zip((first, second), notes) if note is None]))
    return plan


def note_compare():
    values = request.form if request.method == "POST" else request.args
    if request.method == "POST":
        _post()
    address = {key: values[key] for key in _ADDRESS if values.get(key)}
    try:
        (source, album, _, _), first, second = _sides(values)
        heading, left = first
        if second is None:
            if request.method == "POST":
                abort(400)
            q = request.args.get("q", "").strip()[:200]
            albums, sessions = _other_albums(source, album, q), _other_sessions(album, q)
            return _render("note_compare_choose.html", heading=heading, address=address, q=q, shown=SHOWN,
                           lists=[("albums", "album", albums), ("sessions", "session", sessions)])
        other, right = second
        store = RecordingNotes(repo())
        noted = store.noted_places()
        shown = _digest([[row["place"] for row in left], [row["place"] for row in right]])
        rows = _rows(left, right, noted)

        def table(problem=None, status=200, chosen=()):
            return _render("note_compare.html", heading=heading, other=other, address=address, rows=rows, right=right,
                           shown=shown, problem=problem, chosen=dict(chosen), hidden={
                               row["candidate"] for row in rows if row["state"] in ("same", "together")}), status
        if request.method == "GET":
            return table()
        if values.get("shown") != shown:
            return table(t("note_compare.changed"), 409)
        chosen = []
        for row in rows:
            value = values.get(f"pair_{row['index']}", "")
            if value:
                if row["state"] in ("same", "together") or not value.isdecimal() or int(value) >= len(right):
                    abort(400)
                chosen.append((row["index"], int(value)))
        keys = [place_key(side["place"]) for i, j in chosen for side in (left[i], right[j])]
        if not chosen:
            return table(t("note_compare.none_chosen"), 400)
        if len(set(keys)) != len(keys):
            return table(t("note_compare.twice"), 400, chosen)
        plan = _plan(left, right, noted, chosen)
        fingerprint = _digest([[row["action"], row["note"], [m["place"] for m in row["members"]]] for row in plan])

        def review(problem=None, status=200):
            return _render("note_compare_review.html", heading=heading, other=other, address=address, shown=shown,
                           plan=plan, chosen=chosen, fingerprint=fingerprint, problem=problem,
                           count=sum(row["action"] in ("new", "join") for row in plan)), status
        if values.get("stage") != "save":
            return review()
        if values.get("fingerprint") != fingerprint:
            return review(t("note_compare.changed"), 409)
        groups = [dict(note_id=row["note"] and row["note"]["note_id"],
                       title=row["first"]["evidence"]["title"] or t("research.missing_title"),
                       artist=row["first"]["artist"],
                       members=[dict(place=m["place"], evidence=m["evidence"]) for m in row["members"]])
                  for row in plan if row["action"] in ("new", "join")]
        if not groups:
            return review(t("note_compare.nothing_to_save"), 400)
        try:
            store.match(groups, **_judgement())
        except AlreadyNotedError:
            return message(t("note_compare.changed"), 409)
    except AlbumLibraryError as exc:
        return _refused(exc)
    except StaleRecordingError:
        return message(t("note_compare.source_changed"), 409)
    except search.SearchError:
        abort(400)
    except ERRORS as exc:
        return _error(exc)
    flash(t("note_compare.saved", count=len(groups)))
    return redirect(url_for("web.note_compare", **address), 303)


def note_merge(note_id):
    """Show two notes, then move everything of the other one here after a backup."""
    if request.method == "POST":
        _post()
    try:
        store = RecordingNotes(repo())
        note = store.get(note_id)
        if note is None:
            abort(404)
        if request.method == "GET" and not request.args.get("other"):
            rows = alike_notes([row for row in store.all() if row["note_id"] != note_id],
                               [m["evidence"] for m in note["members"]] + [dict(title=note["title"], matrix=None)])
            return _render("note_merge.html", note=note, mine=rows, other=None)
        other = store.get(_i("other", required=True) if request.method == "POST" else _number(request.args["other"]))
        if other is None or other["note_id"] == note_id:
            abort(404)

        def page(problem=None, status=200):
            return _render("note_merge.html", note=note, other=other, problem=problem,
                           backup_root=repo().path.parent / "backups"), status
        if request.method == "GET":
            return page()
        if not _bool("confirm"):
            return page(t("note_merge.unconfirmed"), 400)
        try:
            saved = store.merge(note_id, other["note_id"], (request.form.get("fingerprint"),
                                                            request.form.get("other_fingerprint")),
                                heading=t("note_merge.heading", title=other["title"]))
        except ChangedNoteError:
            return page(t("note_merge.changed"), 409)
        except NoteLimitError:
            return page(t("note_merge.too_long", limit=f"{MAX_BODY:,}", count=MAX_CONCLUSIONS), 400)
    except ERRORS as exc:
        return _error(exc)
    flash(t("note_merge.done", title=other["title"], path=str(saved)))
    return redirect(url_for("web.recording_note", note_id=note_id), 303)
