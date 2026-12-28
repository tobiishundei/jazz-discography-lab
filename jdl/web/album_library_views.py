"""Registered albums: search, detail, registration, and management."""
from datetime import datetime
import json
import re
from urllib.parse import urlencode

from flask import Response, abort, current_app, flash, redirect, render_template, request, url_for

from jdl.album_research import AlbumPageError, load_vocabulary
from jdl.album_research.analysis import check_albums
from jdl.album_research.export import export_document
from jdl.album_research.library import AlbumLibrary, AlbumLibraryError, software_version
from jdl.album_research.registered import document_hash, read_registered, session_sources
from jdl.album_research.search import SORTS, check_state, checked_album, checked_albums, search_albums
from jdl.source_archive import preserve_original
from .i18n import t
from .management_views import _local_owner, csrf_token, message, require_csrf, safe_url

FIELDS = ("title", "number", "year", "track_title", "personnel_names", "review")
PAGE_SIZES = (25, 50, 100, 200)


def library():
    return AlbumLibrary(current_app.config["APP_PATHS"])


def _core():
    return current_app.config["DATABASE"]


def _refused(exc, status=409):
    current_app.logger.warning("Album library operation refused", exc_info=exc)
    return message(t("album.library_error." + exc.code), status)


def _choice(name, allowed, default):
    value = request.args.get(name, default)
    if value not in allowed:
        abort(400)
    return value


def _number(value):
    if not value.isdecimal() or not value.isascii() or len(value) > 9 or int(value) < 1:
        abort(400)
    return int(value)


def album_search():
    values = {name: request.args.get(name, "").strip()[:500] for name in FIELDS}
    match = _choice("match", ("partial", "exact"), "partial")
    sort = _choice("sort", SORTS, "page")
    descending = _choice("direction", ("asc", "desc"), "asc") == "desc"
    if values["review"] not in ("", "yes", "no"):
        abort(400)
    page_size, page = _number(request.args.get("page_size", "50")), _number(request.args.get("page", "1"))
    if page_size not in PAGE_SIZES:
        abort(400)
    try:
        registered = library().sources()
        enabled = [s for s in registered if s["is_enabled"]]
        selected = [_number(value) for value in request.args.getlist("source")]
        if set(selected) - {s["album_source_id"] for s in enabled}:
            abort(400)
        found = search_albums(
            library(), session_sources(_core()), sources=selected, title=values["title"], number=values["number"],
            year=values["year"], track_title=values["track_title"], review=values["review"], mode=match, sort=sort,
            people=[name.strip() for name in values["personnel_names"].splitlines() if name.strip()],
            descending=descending) if request.args else None
    except AlbumLibraryError as exc:
        return _refused(exc)
    total = len(found or ())

    def page_url(number):
        return request.path + "?" + urlencode(request.args.to_dict(flat=False) | {"page": [str(number)]}, doseq=True)
    return render_template(
        "albums.html", values=values, match=match, sort=sort, descending=descending, page_size=page_size, page=page,
        pages=max(1, (total + page_size - 1) // page_size), total=total, page_url=page_url, registered=registered,
        rows=found[(page - 1) * page_size:page * page_size] if found is not None else None,
        sorts=[(name, t("album.sort." + name)) for name in SORTS],
        sources=[dict(source_document_id=s["album_source_id"], name=s["name"], is_enabled=True) for s in enabled],
        selected=selected, csrf=csrf_token())


def album_detail():
    analysis_id, anchor = _number(request.args.get("analysis", "")), request.args.get("anchor", "")
    try:
        store = library()
        source = next((s for s in store.sources()
                       if any(a["analysis_id"] == analysis_id for a in s["analyses"])), None)
        if source is None:
            abort(404)
        if not source["is_enabled"]:
            return message(t("research.disabled_source"), 409)
        if source["active_analysis_id"] != analysis_id:
            return message(t("album.analysis_changed"), 409)
        albums, checks = store.albums(analysis_id, anchor)
        if not albums:
            abort(404)
        titles = store.titles(analysis_id)
    except AlbumLibraryError as exc:
        return _refused(exc)
    sessions = session_sources(_core())
    album, check = checked_album(albums[0], checks, sessions)
    compared = sessions.get(check["source_document_id"]) if check and check["state"] == "current" else None

    def recording_url(recording_id):
        return url_for("web.detail_page", section="recordings", record_id=recording_id,
                       source_id=compared["source_document_id"], artifact=compared["artifact"])
    from .album_edition_views import album_editions  # That module builds on this one.
    order = list(titles)
    place = order.index(anchor)
    return render_template(
        "album_detail.html", album=album, titles=titles, csrf=csrf_token(), editions=album_editions(source, anchor), checked=check is not None, check=check, source=source,
        album_url=lambda key: url_for("web.album_detail", analysis=analysis_id, anchor=key),
        recording_url=recording_url if compared and compared["is_enabled"] else None,
        source_url=safe_url(source["source_url"]), previous=order[place - 1] if place else None,
        following=order[place + 1] if place + 1 < len(order) else None)


def album_export():
    """One JSON file with the chosen albums of one registered source."""
    require_csrf()
    _local_owner()
    chosen = [value.partition(":") for value in request.form.getlist("album")]
    if not chosen:
        return message(t("album.export_none"), 400)
    analyses, anchors = {_number(row[0]) for row in chosen}, {row[2] for row in chosen}
    if len(analyses) > 1:
        return message(t("album.export_several_sources"), 409)
    analysis_id = analyses.pop()
    try:
        store = library()
        source = next((s for s in store.sources() if s["active_analysis_id"] == analysis_id), None)
        if source is None:
            return message(t("album.analysis_changed"), 409)
        if not source["is_enabled"]:
            return message(t("research.disabled_source"), 409)
        albums, checks = store.albums(analysis_id)
        license = store.license(analysis_id)
    except AlbumLibraryError as exc:
        return _refused(exc)
    albums = [album for album in albums if album["anchor"] in anchors]
    if len(albums) != len(anchors):
        abort(404)
    albums, check = checked_albums(albums, checks, session_sources(_core()))
    now = datetime.now().astimezone()
    document = export_document(albums, source=source, license=license, check=check, version=software_version(),
                               exported_at=now.isoformat(timespec="seconds"))
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", albums[0]["anchor"])[:80].strip("-.") if len(albums) == 1 else ""
    filename = "-".join(filter(None, ("jdl-albums", name, now.strftime("%Y%m%d-%H%M%S")))) + ".json"
    return Response(json.dumps(document, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                    mimetype="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store"})


def recording_albums(item):
    """Albums for one recording page: None when nothing can be shown."""
    try:
        store = library()
        if not store.exists():
            return None
        digest = document_hash(_core(), item["common_json_document_id"])
        return dict(error=False, rows=store.for_recording(item["source_document_id"], digest, item["record_id"]))
    except AlbumLibraryError:
        current_app.logger.warning("Album library unavailable", exc_info=True)
        return dict(error=True, rows=[])


def registration_choices():
    try:
        return library().sources()
    except AlbumLibraryError:
        current_app.logger.warning("Album library unavailable", exc_info=True)
        return []


def _text(name):
    value = request.form.get(name, "").strip()
    if not value or len(value) > 300 or any(ord(c) < 32 for c in value):
        raise AlbumLibraryError("Invalid " + name, "invalid")
    return value


def album_register():
    require_csrf()
    previews, owner = current_app.extensions["jdl_albums"], _local_owner()
    entry = previews.get(owner)
    if entry is None or entry["token"] != request.form.get("token"):
        return message(t("album.error.expired"), 409)
    mode = request.form.get("mode")
    if mode not in ("new", "update") or request.form.getlist("preserve_original") not in ([], ["1"]):
        abort(400)
    try:
        if mode == "new":
            target = dict(name=_text("name"), artist=_text("artist"), url=safe_url(request.form.get("source_url", "")))
            if not target["url"]:
                raise AlbumLibraryError("Invalid address", "invalid")
        else:
            target = dict(source_id=_number(request.form.get("source", "")))
        if request.form.get("preserve_original"):
            try:
                preserve_original(current_app.config["APP_PATHS"].html_root, entry["raw"],
                                  entry["sha256"], len(entry["raw"]))
            except (OSError, ValueError):
                current_app.logger.warning("Original preservation failed", exc_info=True)
                return message(t("management.archive_failed"), 409)
        result = library().register(entry["page"], raw=entry["raw"], filename=entry["filename"],
                                    dictionaries=entry["dictionaries"], check=entry["check"], **target)
    except AlbumLibraryError as exc:
        return _refused(exc, 400 if exc.code == "invalid" else 409)
    previews.discard(owner)
    flash(t("album.registered." + result["status"]))
    return redirect(url_for("web.album_sources_view"), 303)


def album_manage():
    require_csrf()
    _local_owner()
    action, store, text = request.form.get("action"), library(), None
    if action not in ("activate", "enable", "disable", "check", "backup", "delete"):
        abort(400)
    try:
        if action == "backup":
            text = t("album.backup_done", path=str(store.backup()))
        else:
            source_id, revision = (_number(request.form.get(key, "")) for key in ("source", "revision"))
            if action == "activate":
                store.activate(source_id, revision, _number(request.form.get("analysis", "")))
            elif action in ("enable", "disable"):
                store.set_enabled(source_id, revision, action == "enable")
            elif action == "delete":
                if request.form.get("acknowledged") != "1":
                    abort(400)
                text = t("album.delete_done", path=str(store.delete(source_id, revision, request.form.get("typed_name", ""))))
            elif not store.add_check(source_id, revision, **registered_check(
                    request.form.get("session_source", ""), _active_albums(store, source_id))):
                text = t("album.check_unchanged")
            text = text or t("album.managed." + action)
    except AlbumLibraryError as exc:
        return _refused(exc)
    except AlbumPageError as exc:
        return message(t("album.error." + exc.code), 409)
    except OSError:
        current_app.logger.exception("Album library operation failed")
        return message(t("album.library_error.failed"), 409)
    flash(text)
    return redirect(url_for("web.backups_view" if action == "backup" else "web.album_sources_view"), 303)


def _active_albums(store, source_id):
    source = next((s for s in store.sources() if s["album_source_id"] == source_id), None)
    if source is None:
        raise AlbumLibraryError("Unknown album source", "source_missing")
    return store.albums(source["active_analysis_id"])[0]


def registered_check(source_document_id, albums, roles=None):
    """Compare with one registered session source, ready to be stored."""
    info = session_sources(_core()).get(source_document_id)
    if info is None:
        raise AlbumPageError("session_source_missing")
    digest, tables = read_registered(_core(), source_document_id)
    roles = roles or load_vocabulary(current_app.config["APP_PATHS"])
    return dict(source_document_id=source_document_id, source_name=info["name"], payload_sha256=digest,
                results=check_albums(albums, tables, roles=roles))


def album_delete():
    try:
        source = next((s for s in library().sources()
                       if s["album_source_id"] == _number(request.args.get("source", ""))), None)
    except AlbumLibraryError as exc:
        return _refused(exc)
    if source is None:
        abort(404)
    if source["is_enabled"]:
        return message(t("album.library_error.still_enabled"), 409)
    return render_template("album_delete.html", source=source, csrf=csrf_token(), backup_root=library().path.parent / "backups")


def album_sources_view():
    return render_template("album_sources.html", album_library=management_section(), csrf=csrf_token())


def management_section():
    """What the source management pages show about album pages."""
    store = library()
    sessions = session_sources(_core())
    try:
        sources = store.sources()
    except AlbumLibraryError:
        current_app.logger.warning("Album library unavailable", exc_info=True)
        return dict(error=True, sources=[], sessions=sessions.values(), backups=[], path=store.path)
    for source in sources:
        source["url"] = safe_url(source["source_url"])
        for analysis in source["analyses"]:
            for check in analysis["checks"]:
                check["state"] = check_state(check, sessions)
    backups = []
    directory = store.path.parent / "backups"
    if directory.is_dir() and not directory.is_symlink():
        for item in directory.glob("[!.]*.sqlite3"):
            if item.is_file() and not item.is_symlink():
                stat = item.stat()
                kind = next((label for prefix, label in (
                    ("manual-", "management.manual"), ("before-delete-", "management.before_deletion"),
                    ("before-restore-", "management.before_restore")) if item.name.startswith(prefix)), "management.other")
                backups.append(dict(name=item.name, kind=t(kind), size=f"{stat.st_size / 1048576:,.1f} MiB", time=stat.st_mtime,
                                    date=datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S")))
    return dict(error=False, sources=sources, sessions=sessions.values(), path=store.path, csrf=csrf_token(),
                backups=sorted(backups, key=lambda row: row["time"], reverse=True))
