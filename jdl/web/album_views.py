"""Album page analysis for review. Results stay in memory until they are registered."""
from hashlib import sha256
from pathlib import Path
import secrets
from threading import Lock

from flask import abort, current_app, redirect, render_template, request, url_for

from jdl.album_research import AlbumPageError, load_vocabulary
from jdl.album_research.analysis import (analyze_page, check_albums, dictionary_info, read_sessions,
                                         with_checks)
from jdl.album_research.registered import session_sources
from .album_library_views import registered_check, registration_choices
from .i18n import t
from .management_views import _local_owner, csrf_token, require_csrf

FILES = ("catalog", "sessions", "index")
VIEWS = ("all", "review", "several_sessions", "reference", "conditions", "releases")
PAGE_SIZE = 50


class AlbumPreviews:
    """The latest result of each browser session, for a few sessions only."""

    def __init__(self, limit=4):
        self.limit, self.lock, self.entries = limit, Lock(), {}

    def put(self, owner, result):
        with self.lock:
            self.entries.pop(owner, None)
            self.entries[owner] = result
            while len(self.entries) > self.limit:
                del self.entries[next(iter(self.entries))]

    def discard(self, owner):
        with self.lock:
            self.entries.pop(owner, None)

    def get(self, owner):
        with self.lock:
            return self.entries.get(owner)


def _form(error=None, status=200):
    sources = session_sources(current_app.config["DATABASE"]).values()
    return render_template("album_analyze.html", csrf=csrf_token(), error=error, session_sources=sources,
                           chosen=request.form.get("session_source", "")), status


def _upload(name):
    """Bytes of one optional HTML file; None when it was not chosen."""
    files = request.files.getlist(name)
    if len(files) > 1:
        raise AlbumPageError("file_invalid")
    if not files or not files[0].filename:
        return None
    filename = files[0].filename
    if (len(filename) > 255 or any(c in "/\\" or ord(c) < 32 for c in filename)
            or Path(filename).suffix.lower() not in (".html", ".htm")):
        raise AlbumPageError("file_invalid")
    return files[0].read()


def album_analyze():
    if request.method != "POST":
        return _form()
    require_csrf()
    owner = _local_owner()
    if set(request.files) - set(FILES):
        abort(400)
    try:
        uploads = {name: _upload(name) for name in FILES}
        if uploads["catalog"] is None:
            raise AlbumPageError("catalog_required")
        chosen = request.form.get("session_source", "")
        unused = False
        if uploads["sessions"] is not None:
            # A saved page that is already registered is checked through its source,
            # so the results can be registered. A chosen source always comes first.
            digest = sha256(uploads["sessions"]).hexdigest()
            sources = session_sources(current_app.config["DATABASE"])
            same = [key for key, row in sources.items() if row["content_sha256"] == digest]
            unused = bool(chosen) and chosen not in same
            chosen = chosen or (same[0] if len(same) == 1 else "")
        paths = current_app.config["APP_PATHS"]
        roles = load_vocabulary(paths)
        page = analyze_page(uploads["catalog"], index=uploads["index"], roles=roles)
        result, check = page, None
        if chosen:
            check = registered_check(chosen, page["albums"], roles)
            result = with_checks(page, check["results"], check["source_name"])
        elif uploads["sessions"] is not None:
            title, tables = read_sessions(uploads["sessions"])
            result = with_checks(page, check_albums(page["albums"], tables, roles=roles), title)
        entry = dict(page=page, result=result, check=check, sessions_unused=unused, raw=uploads["catalog"], token=secrets.token_hex(16),
                     sha256=sha256(uploads["catalog"]).hexdigest(), dictionaries=dictionary_info(paths),
                     filename=request.files["catalog"].filename)
    except AlbumPageError as exc:
        current_app.logger.warning("Album analysis refused: %s", exc)
        return _form(t("album.error." + exc.code), 400)
    except (ValueError, KeyError, TypeError, IndexError, OSError):
        current_app.logger.exception("Album analysis failed")
        return _form(t("album.error.failed"), 400)
    current_app.extensions["jdl_albums"].put(owner, entry)
    return redirect(url_for("web.album_preview"), 303)


def _result():
    entry = current_app.extensions["jdl_albums"].get(csrf_token())
    return entry and entry["result"]


def _has_condition(album):
    return any(i["condition_raw"] for s in album["sessions"] for track in s["tracks"]
               for person in track["participants"] for i in person["instruments"])


def _matches(album, view):
    return {"all": True, "review": bool(album["all_review_reasons"]),
            "several_sessions": len(album["sessions"]) > 1,
            "reference": any(s["personnel_reference"] for s in album["sessions"]),
            "conditions": _has_condition(album),
            "releases": bool(album["related_releases"])}[view]


def album_preview():
    result = _result()
    if result is None:
        return _form(t("album.error.expired"), 404)
    q = request.args.get("q", "").strip()[:200]
    view = request.args.get("view", "all")
    if view not in VIEWS:
        abort(400)
    named = [a for a in result["albums"] if q.casefold() in a["heading_raw"].casefold()]
    counts = {name: sum(_matches(a, name) for a in named) for name in VIEWS}
    rows = [a for a in named if _matches(a, view)]
    pages = max(1, (len(rows) + PAGE_SIZE - 1) // PAGE_SIZE)
    number = request.args.get("page", "1")
    page = min(max(int(number), 1), pages) if number.isdecimal() and len(number) < 10 else 1

    def link(**changes):
        values = {"q": q or None, "view": view if view != "all" else None} | changes
        return url_for("web.album_preview", **{k: v for k, v in values.items() if v})
    entry = current_app.extensions["jdl_albums"].get(csrf_token())
    return render_template("album_preview.html", entry=entry, csrf=csrf_token(), registered=registration_choices(),
                           result=result, summary=result["summary"], q=q, view=view,
                           views=VIEWS, counts=counts, rows=rows[(page - 1) * PAGE_SIZE:page * PAGE_SIZE],
                           total=len(rows), page=page, pages=pages, page_size=PAGE_SIZE, link=link)


def album_preview_detail(position):
    result = _result()
    if result is None:
        return _form(t("album.error.expired"), 404)
    if not 1 <= position <= len(result["albums"]):
        abort(404)
    titles = {a["anchor"]: a for a in result["albums"]}
    return render_template("album_preview_detail.html", album=result["albums"][position - 1], titles=titles,
                           album_url=lambda key: url_for("web.album_preview_detail", position=titles[key]["position"]),
                           recording_url=None, checked=result["summary"]["checked"], total=len(result["albums"]))
