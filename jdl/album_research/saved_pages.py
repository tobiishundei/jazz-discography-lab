"""Tell apart the saved pages of one artist or label, and check the session index.

An artist has a discography and a catalog, each with an index: four pages.
A label splits both by years or series, so its pages come in pairs of one page
and its index. A page is recognised by its own container and address, never by
its file name.
"""
from hashlib import sha256
import re
from urllib.parse import urlsplit

from jdl.extraction.extract_sessions import extract_sessions
from .page import AlbumPageError, node_text, page_title, parse_html

# kind: (container, first part of the address, last part of the address)
KINDS = {
    "discography": ("discography-data", "discography", ""),
    "session_index": ("session-data", "discography", "session-index"),
    "catalog": ("catalog-data", "catalog", ""),
    "album_index": ("record-data", "catalog", "(?:album|single)-index"),
}


class SavedPageError(AlbumPageError):
    def __init__(self, code, filename=""):
        super().__init__(code, filename)
        self.filename = filename


def address(url):
    """Host and path in one spelling, to compare addresses of the same page."""
    try:
        parsed = urlsplit(url or "")
        host = (parsed.hostname or "").removeprefix("www.")
    except ValueError:
        return None
    path = parsed.path.removesuffix("index.html").strip("/")
    return f"{host}/{path}" if host and path else None


def subject_type(url):
    """"label" for a page split by years or series, such as /discography-1939-1944/."""
    return "label" if re.search(r"/(?:discography|catalog)-[^/]+(?:/|$)", address(url) or "") else "artist"


def _page(filename, raw):
    soup = parse_html(raw, "page_unknown")
    kinds = [kind for kind, (container, *_) in KINDS.items() if soup.select_one("#" + container)]
    if len(kinds) != 1:
        raise SavedPageError("page_unknown", filename)
    link = soup.select_one('link[rel="canonical"]')
    url = (link.get("href") or "").strip() if link else ""
    _, first, last = KINDS[kinds[0]]
    place = re.fullmatch(rf"(?P<owner>.+)/(?P<section>{first}(?:-[^/]+)?)" + (f"/{last}" if last else ""),
                         address(url) or "")
    if not url.startswith(("https://", "http://")) or not place:
        raise SavedPageError("page_address", filename)
    return kinds[0], dict(filename=filename, raw=raw, sha256=sha256(raw).hexdigest(), url=url,
                          owner=place["owner"], section=place["section"], title=page_title(soup))


def read_pages(files):
    """{kind: page} for (file name, bytes) pairs that belong to one artist or label."""
    pages = {}
    for filename, raw in files:
        try:
            kind, page = _page(filename, raw)
        except SavedPageError:
            raise
        except AlbumPageError as exc:
            raise SavedPageError(exc.code, filename) from exc
        # Different artists explain more than "the same kind twice", so they come first.
        if any(page["owner"] != other["owner"] for other in pages.values()):
            raise SavedPageError("owner_differs", filename)
        if kind in pages:
            raise SavedPageError("page_repeated", filename)
        pages[kind] = page
    if len({page["section"] for page in pages.values()}) > 1 and any(
            subject_type(page["url"]) == "label" for page in pages.values()):
        raise SavedPageError("label_pairs")
    if "discography" not in pages and "catalog" not in pages:
        raise SavedPageError("pages_required")
    return {kind: pages[kind] for kind in KINDS if kind in pages}


def subject_name(pages):
    """"Kenny Drew" from "Kenny Drew Catalog", "Blue Note Records" from "... Catalog: 1500 series"."""
    for kind, word in (("discography", "Discography"), ("catalog", "Catalog")):
        if kind in pages and (name := re.sub(rf"\s+{word}(?::.*)?$", "", pages[kind]["title"]).strip()):
            return name
    raise SavedPageError("page_unknown", next(iter(pages.values()))["filename"])


def extract_session_index(soup):
    container = soup.select_one("#session-data")
    rows, section = [], None
    for node in container.find_all(recursive=False) if container else ():
        if node.name == "h2":
            section = node_text(node)
            continue
        for item in node.find_all("li"):
            anchor = item.find("a")
            if anchor is None or not anchor.get("name"):
                raise SavedPageError("session_index_structure")
            rows.append(dict(anchor=anchor["name"], title_raw=node_text(anchor), section_raw=section))
    if not rows:
        raise SavedPageError("session_index_structure")
    return rows


def check_session_index(discography, index):
    """Compare which sessions both saved pages list, in what order and section.

    The index shortens names ("Quintet" is "5") and dates, so a different
    wording is not evidence of a difference and is not reported.
    """
    try:
        sessions = extract_sessions(parse_html(discography, "sessions_missing"))
    except AlbumPageError:
        raise
    except ValueError as exc:
        raise AlbumPageError("sessions_missing", str(exc)) from exc
    rows = extract_session_index(parse_html(index, "session_index_structure"))
    ours = {row["source_id"]: row for row in sessions}
    theirs = {row["anchor"]: row for row in rows}
    return dict(
        count=len(rows),
        only_page=[dict(anchor=key, title_raw=row["title"]) for key, row in ours.items() if key not in theirs],
        only_index=[dict(anchor=key, title_raw=row["title_raw"]) for key, row in theirs.items() if key not in ours],
        section_differs=[dict(anchor=key, title_raw=row["title"], page=row["section"], index=theirs[key]["section_raw"])
                         for key, row in ours.items() if key in theirs and row["section"] != theirs[key]["section_raw"]],
        same_order=[key for key in ours if key in theirs] == [key for key in theirs if key in ours])
