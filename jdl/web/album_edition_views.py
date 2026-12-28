"""Register the release stated on an album page as an edition of the media library."""
from flask import abort, current_app, flash, redirect, render_template, request, url_for

from jdl.album_research.library import AlbumLibraryError
from jdl.album_research.registered import session_sources
from jdl.album_research.search import checked_album
from jdl.media_research import AlbumOrigins, StaleRecordingError
from jdl.media_research.album_origins import AlreadyRegisteredError, RegistrationChangedError
from jdl.media_research.gallery import media_snapshot
from .album_library_views import _core, _number, _refused, library
from .i18n import t
from .management_views import csrf_token, message
from .media_views import ERRORS, _bool, _edition_values, _error, _i, _post, repo


def base_url(url):
    return url.partition("#")[0]


def title_parts(title):
    """(artist, title) proposed for "Artist - Title". Anything else stays whole."""
    parts = title.split(" - ")
    return (parts[0].strip(), parts[1].strip()) if len(parts) == 2 and all(p.strip() for p in parts) else (None, title)


def releases(album):
    """The album itself and each release named in its notes, by a stable key."""
    rows = [dict(key="album", kind="album", relation=None, raw=album["identifier_raw"], title_raw=album["title_raw"],
                 label=album["label"], catalog_number=album["catalog_number"], region_raw=album["region_raw"],
                 year_raw=album["year_raw"], year=album["year"])]
    for number, row in enumerate(album["related_releases"], 1):
        if row["kind"] == "release":
            rows.append(dict(key=str(number), kind="related", relation=row["relation"], raw=row["text_raw"],
                             **{k: row[k] for k in ("title_raw", "label", "catalog_number", "region_raw", "year_raw",
                                                    "year")}))
    return rows


def _load(analysis_id, anchor):
    """(source, album, check, session source in use) of an album that can be shown now."""
    store = library()
    source = next((s for s in store.sources() if s["active_analysis_id"] == analysis_id and s["is_enabled"]), None)
    if source is None:
        return None
    albums, checks = store.albums(analysis_id, anchor)
    if not albums:
        abort(404)
    sessions = session_sources(_core())
    album, check = checked_album(albums[0], checks, sessions)
    compared = sessions.get(check["source_document_id"]) if check and check["state"] == "current" else None
    return source, album, check, compared if compared and compared["is_enabled"] else None


def _tracks(album, check, compared):
    """Tracks in session order. Only a current, single match names a recording."""
    rows = []
    for session in album["sessions"]:
        for track in session["tracks"]:
            found = track.get("session_recording") if compared else None
            rows.append((track["title_raw"] or t("research.missing_title"),
                         " · ".join(filter(None, (session["date_place_raw"], track["matrix_cell_raw"]))) or None,
                         found and found["recording_id"],
                         found and t("album.edition.link_evidence", name=check["source_name"],
                                     basis=t("album.number_basis." + found["number_basis"]))))
    return rows


def _number_key(label, number):
    return "".join(f"{label or ''}{number or ''}".casefold().split()) if number else None


def album_edition():
    values = request.form if request.method == "POST" else request.args
    analysis_id, anchor = _number(values.get("analysis", "")), values.get("anchor", "")
    try:
        loaded = _load(analysis_id, anchor)
    except AlbumLibraryError as exc:
        return _refused(exc)
    if loaded is None:
        return message(t("album.analysis_changed"), 409)
    source, album, check, compared = loaded
    choices = releases(album)
    chosen = next((row for row in choices if row["key"] == values.get("release", "album")), None)
    if chosen is None:
        abort(404)
    tracks = _tracks(album, check, compared) if chosen["kind"] == "album" else []
    if request.method == "POST":
        return _register(source, album, chosen, tracks, check, compared)
    try:
        repository = repo()
        registered = AlbumOrigins(repository).for_album(base_url(source["source_url"]), anchor)
        editions = media_snapshot(repository)["editions"]
    except ERRORS as exc:
        return _error(exc)
    artist, title = title_parts(chosen["title_raw"] or album["title_raw"])
    key = _number_key(chosen["label"], chosen["catalog_number"])
    return render_template(
        "album_edition.html", album=album, source=source, choices=choices, chosen=chosen, tracks=tracks,
        linked=sum(bool(row[2]) for row in tracks), check=check, compared=compared, csrf=csrf_token(),
        registered=registered, editions=editions, analysis_id=analysis_id,
        repeated=any(r["release_kind"] == chosen["kind"] and r["release_raw"] == chosen["raw"] for r in registered),
        same_number=[e for e in editions if key and _number_key(e["label"], e["catalog_number"]) == key],
        proposed=dict(title=title, artist=artist, label=chosen["label"], catalog_number=chosen["catalog_number"],
                      release_year=chosen["year"]))


def _register(source, album, chosen, tracks, check, compared):
    _post()
    mode = request.form.get("mode")
    if mode not in ("new", "existing"):
        abort(400)
    # The page showed this check; another one may link other recordings.
    if request.form.get("check", "") != (str(check["check_id"]) if check else ""):
        return message(t("album.edition.changed"), 409)
    origin = dict(
        source_url=base_url(source["source_url"]), anchor=album["anchor"], release_kind=chosen["kind"],
        release_raw=chosen["raw"], content_sha256=source["active"]["content_sha256"],
        evidence=dict(source_name=source["name"], album_title_raw=album["title_raw"],
                      album_identifier_raw=album["identifier_raw"], relation=chosen["relation"],
                      release_title_raw=chosen["title_raw"], year_raw=chosen["year_raw"],
                      notes_raw=[note["text_raw"] for note in album["notes"]]))
    try:
        repository = repo()
        origins = AlbumOrigins(repository)
        if mode == "existing":
            edition_id = _i("edition_id", required=True)
            origins.link(edition_id, origin)
            flash(t("album.edition.linked"))
        else:
            edition = _edition_values()
            if not repository.path.exists():
                repository.initialize()
            edition_id = origins.register(
                edition, origin, tracks=tracks, again=_bool("again"),
                artifact=compared and dict(source_document_id=compared["source_document_id"],
                                           artifact_id=compared["artifact"],
                                           payload_sha256=compared["payload_sha256"]))
            flash(t("album.edition.registered"))
    except AlreadyRegisteredError:
        return message(t("album.edition.already_" + mode), 409)
    except StaleRecordingError as exc:
        return _error(exc, 409)
    except ERRORS as exc:
        return _error(exc)
    return redirect(url_for("web.media_edition", edition_id=edition_id), 303)


def album_editions(source, anchor):
    """Editions tied to one album, or None when the media library cannot be read."""
    try:
        return AlbumOrigins(repo()).for_album(base_url(source["source_url"]), anchor)
    except ERRORS:
        current_app.logger.warning("Media library unavailable", exc_info=True)
        return None


def edition_origins(rows):
    """Origins of an edition with the address of each album that can still be opened."""
    try:
        store = library()
        sources = [s for s in store.sources() if s["is_enabled"]]
        titles = {s["active_analysis_id"]: store.titles(s["active_analysis_id"]) for s in sources
                  if any(base_url(s["source_url"]) == row["source_url"] for row in rows)}
    except AlbumLibraryError:
        current_app.logger.warning("Album library unavailable", exc_info=True)
        sources, titles = [], {}
    for row in rows:
        analysis = next((s["active_analysis_id"] for s in sources if base_url(s["source_url"]) == row["source_url"]
                         and row["anchor"] in titles[s["active_analysis_id"]]), None)
        row["url"] = analysis and url_for("web.album_detail", analysis=analysis, anchor=row["anchor"])
    return rows


def edition_action():
    """Undo an unchanged registration, or forget only the tie to an album."""
    _post()
    action = request.form.get("action")
    if action not in ("cancel", "unlink"):
        abort(400)
    if not _bool("confirm"):
        abort(400)
    try:
        origins = AlbumOrigins(repo())
        if action == "unlink":
            edition_id = origins.unlink(_i("origin_id", required=True))
            flash(t("album.edition.unlinked"))
            return redirect(url_for("web.media_edition", edition_id=edition_id), 303)
        origins.cancel(_i("edition_id", required=True))
    except RegistrationChangedError:
        return message(t("album.edition.cannot_cancel"), 409)
    except ERRORS as exc:
        return _error(exc)
    flash(t("album.edition.cancelled"))
    return redirect(url_for("web.media_library"), 303)
