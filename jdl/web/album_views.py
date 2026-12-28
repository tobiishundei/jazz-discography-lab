"""Album page analysis for review. Results stay in memory until they are registered."""
from threading import Lock

from flask import abort, current_app, redirect, render_template, request, url_for

from .management_views import csrf_token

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


def _result():
    """The albums under review, or None when nothing is waiting for registration."""
    entry = current_app.extensions["jdl_imports"].get(csrf_token())
    return entry["albums"]["result"] if entry and not entry["choices"] and entry["albums"] else None


def _expired():
    return redirect(url_for("web.import_review"), 303)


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
        return _expired()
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
    return render_template("album_preview.html", result=result, summary=result["summary"], q=q, view=view,
                           views=VIEWS, counts=counts, rows=rows[(page - 1) * PAGE_SIZE:page * PAGE_SIZE],
                           total=len(rows), page=page, pages=pages, page_size=PAGE_SIZE, link=link)


def album_preview_detail(position):
    result = _result()
    if result is None:
        return _expired()
    if not 1 <= position <= len(result["albums"]):
        abort(404)
    titles = {a["anchor"]: a for a in result["albums"]}
    return render_template("album_preview_detail.html", album=result["albums"][position - 1], titles=titles,
                           album_url=lambda key: url_for("web.album_preview_detail", position=titles[key]["position"]),
                           recording_url=None, checked=result["summary"]["checked"], total=len(result["albums"]))
