"""Extract the album page (#catalog-data) and the album index (#record-data).

The page states albums as h3 headings, followed by one group per session:
personnel p, date p, recording table. Nothing is carried from one group to the
next here; "same personnel." and "same session." stay as they are written.
"""
import re

from bs4 import BeautifulSoup, NavigableString

_NUMBER = re.compile(r"^(?P<number>[0-9]+)\.\s*")
_GAP = re.compile(r"\s*\u00a0\s*")


class AlbumPageError(ValueError):
    """The supplied file is not a page of the expected kind."""

    def __init__(self, code, detail=""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code


def clean(text):
    return " ".join(text.split())


def node_text(node):
    return clean(node.get_text(" ", strip=True))


def parse_html(raw, error):
    if type(raw) is not bytes or not raw.strip():
        raise AlbumPageError(error, "empty file")
    try:
        return BeautifulSoup(raw.decode("utf-8"), "lxml")
    except UnicodeDecodeError as exc:
        raise AlbumPageError(error, "not UTF-8") from exc


def page_title(soup):
    return node_text(soup.title) if soup.title else ""


def extract_license(soup):
    """The page's own copyright and permission lines, or None when it states none."""
    for paragraph in soup.select("#footer p"):
        text = "".join("\n" if getattr(node, "name", None) == "br" else str(node)
                       for node in paragraph.descendants
                       if getattr(node, "name", None) == "br" or type(node) is NavigableString)
        lines = [line for line in map(clean, text.replace("\r", "").split("\n")) if line]
        notice = [line for line in lines if not line.casefold().startswith("copyright")]
        rights = [line for line in lines if line not in notice]
        if rights or any("license" in line.casefold() for line in notice):
            return dict(copyright_raw=rights, notice_raw=" ".join(notice) or None)
    return None


def split_identifier(text):
    """Return (label and number, year) from the page's own no-break-space gap.

    "Mercer M 1966" has no gap, so 1966 stays part of the number.
    """
    parts = [clean(part) for part in _GAP.split(text.strip()) if part.strip()]
    if len(parts) > 2 or not parts:
        return clean(text) or None, None, False
    return parts[0], parts[1] if len(parts) == 2 else None, True


def _leading(node, anchor):
    """The text before the title. Label pages state the number there: "BLP 1501 Title 1955"."""
    text = "".join(str(s) for s in node.find_all(string=True)
                   if type(s) is NavigableString and anchor not in s.parents
                   and anchor in s.next_elements)
    return clean(text) or None


def _heading(node):
    anchor, italic = node.find("a"), node.find("i")
    text = node_text(node)
    if anchor is None or not anchor.get("name") or not node_text(anchor):
        raise AlbumPageError("catalog_heading", text)
    identifier, year, separated = split_identifier(italic.get_text()) if italic else (None, None, False)
    before = _leading(node, anchor)
    if before:
        # The number is complete before the title, so what follows is only the year.
        identifier, year, separated = before, node_text(italic) or None if italic else None, True
    return dict(anchor=anchor["name"], heading_raw=text, title_raw=node_text(anchor),
                identifier_raw=identifier, year_raw=year, identifier_separated=separated)


def _tracks(table, album):
    tracks = []
    for position, row in enumerate(table.find_all("tr"), 1):
        cells = [node_text(cell) for cell in row.find_all(["td", "th"], recursive=False)]
        if len(cells) != 2:
            raise AlbumPageError("catalog_row", f"{album}: {cells}")
        number = _NUMBER.match(cells[0])
        tracks.append(dict(position_in_table=position, matrix_cell_raw=cells[0],
                           number=int(number["number"]) if number else None,
                           matrix_raw=(cells[0][number.end():] if number else cells[0]) or None,
                           title_raw=cells[1]))
    return tracks


def extract_albums(soup):
    container = soup.select_one("#catalog-data")
    if container is None:
        raise AlbumPageError("catalog_missing")
    albums, album, section = [], None, None
    personnel, dates = [], []

    def leftover():
        # A statement without a table is kept, but belongs to no recording.
        if album is not None:
            album["unattached_raw"].extend(personnel + dates)
        personnel.clear()
        dates.clear()

    for node in container.find_all(recursive=False):
        if node.name in ("h2", "h3"):
            leftover()
            album = None
            if node.name == "h2":
                section = node_text(node)
                continue
            album = dict(_heading(node), section_raw=section, sessions=[], notes=[], unattached_raw=[])
            albums.append(album)
        elif album is None:
            if node_text(node):
                raise AlbumPageError("catalog_structure", node_text(node)[:80])
        elif node.name == "table":
            album["sessions"].append(dict(
                session_number=len(album["sessions"]) + 1,
                personnel_blocks=list(personnel),
                personnel_raw="\n".join(personnel) or None,
                date_place_raw="\n".join(dates) or None,
                tracks=_tracks(node, album["anchor"])))
            personnel.clear()
            dates.clear()
        else:
            text = node_text(node)
            if not text:
                continue
            if node.name == "p" and "date" in node.get("class", []):
                dates.append(text)
            elif node.name == "p" and text.startswith("*"):
                album["notes"].append(dict(text_raw=text, html=str(node),
                                           after_session=len(album["sessions"])))
            elif node.name == "p":
                personnel.append(text)
            else:
                album["unattached_raw"].append(text)
    leftover()
    if not albums:
        raise AlbumPageError("catalog_empty")
    anchors = [row["anchor"] for row in albums]
    if len(set(anchors)) != len(anchors):
        raise AlbumPageError("catalog_heading", "duplicate anchor")
    return albums


def extract_index(soup):
    container = soup.select_one("#record-data")
    if container is None:
        raise AlbumPageError("index_missing")
    rows, section = [], None
    for node in container.find_all(recursive=False):
        if node.name == "h2":
            section = node_text(node)
            continue
        for item in node.find_all("li"):
            anchor = item.find("a")
            if anchor is None and node_text(item):
                # Unused numbers and pages still to be written are listed without a link.
                rows.append(dict(anchor=None, text_raw=node_text(item)))
                continue
            if anchor is None or not anchor.get("name"):
                raise AlbumPageError("index_structure", node_text(item)[:80])
            before = _leading(item, anchor)
            rest = "".join(str(s) for s in item.find_all(string=True)
                           if type(s) is NavigableString and anchor not in s.parents)
            identifier, year, _ = split_identifier(rest)
            if before:
                identifier, year = before, clean(rest)[len(before):].strip() or None
            rows.append(dict(anchor=anchor["name"], title_raw=node_text(anchor),
                             identifier_raw=identifier, year_raw=year, section_raw=section))
    if not rows:
        raise AlbumPageError("index_structure", "no albums")
    return rows
