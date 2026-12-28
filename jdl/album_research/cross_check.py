"""Compare album sessions with the session page and the index.

Results are evidence beside the album page's own statements. They never fill
in or replace anything read from the album page.
"""
from collections import defaultdict
import re

from jdl.extraction.extract_metadata import extract_metadata
from jdl.extraction.extract_recordings import extract_recordings
from jdl.extraction.extract_sessions import extract_sessions
from jdl.linking.link_recording_personnel import build_recording_personnel_links
from jdl.linking.resolve_references import resolve_references
from .page import AlbumPageError, clean
from .personnel import effective_text, people

_NUMBER = re.compile(r"^[0-9]+\.\s*")


def key(text):
    return clean(text or "").casefold()


def _matrix(text):
    return key(_NUMBER.sub("", clean(text)))


def recording_row(row, recording_id=None):
    number = _NUMBER.match(row["matrix_raw"])
    return dict(matrix=_matrix(row["matrix_raw"]), title=key(row["title_raw"]),
                number=int(number[0].rstrip(". ")) if number else None,
                releases=row["releases_raw"], recording_id=recording_id)


def read_session_page(soup):
    """One row per recording table of the session page, using its own parser."""
    if soup.select_one("#discography-data") is None:
        raise AlbumPageError("sessions_missing")
    try:
        sessions = extract_sessions(soup)
        metadata = extract_metadata(sessions)
        recordings, warnings = extract_recordings(sessions)
        links = build_recording_personnel_links(metadata, resolve_references(sessions, metadata))
    except (ValueError, KeyError, TypeError) as exc:
        raise AlbumPageError("sessions_structure", str(exc)) from exc
    if warnings or not recordings:
        raise AlbumPageError("sessions_structure", str(warnings[:1]))
    blocks = {(row["source_id"], row["block_number"]): row["text_raw"] for row in metadata}
    releases = defaultdict(list)
    for row in metadata:
        if row["block_type"] == "releases":
            releases[row["source_id"]].append(clean(row["text_raw"]))
    rows = defaultdict(list)
    for row in recordings:
        rows[row["source_id"], row["block_number"]].append(recording_row(row))
    return [dict(source_id=link["source_id"], title_raw=link["session_title"],
                 table_number=link["table_number"],
                 date_place_raw=blocks.get((link["source_id"], link["date_block_number"])),
                 personnel_text=link["target_text_raw"], personnel_status=link["link_status"],
                 releases=releases[link["source_id"]],
                 recordings=rows[link["source_id"], link["recording_block_number"]])
            for link in links]


def _same_title(track, table):
    title = key(track["title_raw"])
    return [row for row in table["recordings"] if row["title"] == title]


def _candidates(track, table):
    matrix = key(track["matrix_raw"])
    return [row for row in _same_title(track, table)
            if not matrix or not row["matrix"] or row["matrix"] == matrix]


def _names(text, statements, present=None):
    """Comparable people, or None when any part of the statement is unresolved.

    `present` are the session page's numbers of the album's tracks: a player
    stated only for other numbers is not missing from the album.
    """
    found = set()
    for segment in statements.get(text, []):
        entries, reason = people(segment)
        if reason:
            return None
        for entry in entries:
            who = entry["name"] or " / ".join(entry["alternative_names"]) or entry["group_raw"] or "unknown"
            for role in entry["roles"] or [None]:
                numbers = (role or {}).get("numbers") or entry["numbers"]
                if present is not None and numbers and not present & set(numbers):
                    continue
                found.add((clean(who).rstrip("."), role["role"] if role else "", entry["certainty"]))
    return found


def _statement(text):
    return key(text).rstrip(". ")


def compare_personnel(session, table, statements):
    ours, theirs = effective_text(session), table["personnel_text"]
    result = dict(status="unavailable", text_raw=theirs, source_status=table["personnel_status"],
                  only_album=[], only_sessions=[])
    if not ours or not theirs:
        return result
    if _statement(ours) == _statement(theirs):
        return dict(result, status="same_text")
    numbers = {row["number"] for track in session["tracks"] for row in _candidates(track, table)}
    # Numbers restart in every session, so an inherited statement cannot be narrowed.
    usable = table["personnel_status"] == "direct" and None not in numbers
    left, right = _names(ours, statements), _names(theirs, statements, numbers if usable else None)
    if left is None or right is None:
        return dict(result, status="not_comparable")

    def show(rows):
        return [", ".join(part for part in row[:2] if part) + ("" if row[2] == "stated" else f" ({row[2]})")
                for row in sorted(rows)]
    return dict(result, status="same_people" if left == right else "different",
                only_album=show(left - right), only_sessions=show(right - left))


def _mentions(identifier, texts):
    pattern = re.compile(r"(?<![\w-])" + re.escape(key(identifier)) + r"(?![\w/-])")
    return any(pattern.search(key(text)) for text in texts)


def _recording(track, table, identifier):
    """The one registered recording of this track, with what supports it."""
    rows = _candidates(track, table)
    if len(rows) != 1 or not rows[0]["recording_id"]:
        return None
    row = rows[0]
    number = ("none" if not identifier else "row" if _mentions(identifier, [row["releases"]]) else
              "heading" if _mentions(identifier, table["releases"]) else "none")
    same = bool(track["matrix_raw"]) and key(track["matrix_raw"]) == row["matrix"]
    return dict(recording_id=row["recording_id"], number_basis=number,
                matrix_basis="same" if same else "not_compared")


def check_sessions(albums, tables, statements):
    by_date = defaultdict(list)
    for table in tables:
        if table["date_place_raw"]:
            by_date[key(table["date_place_raw"])].append(table)
    for album in albums:
        matched = []
        for session in album["sessions"]:
            dated = by_date.get(key(session["date_place_raw"]), []) if session["date_place_raw"] else []
            whole = [table for table in dated if all(_candidates(t, table) for t in session["tracks"])]
            basis = "tracks"
            if len(whole) > 1 and album["identifier_raw"]:
                named = [table for table in whole if _mentions(album["identifier_raw"], table["releases"])]
                if len(named) == 1:
                    whole, basis = named, "tracks_and_number"
            status = ("matched" if len(whole) == 1 else "several" if whole else
                      "partial" if any(_candidates(t, table) for t in session["tracks"] for table in dated) else "none")
            check = session["session_check"] = dict(status=status, basis=basis if status == "matched" else None, source_id=None, title_raw=None,
                                                    table_number=None, personnel=None)
            for track in session["tracks"]:
                hits = sum(len(_candidates(track, table)) for table in (whole or dated))
                track["session_check"] = (
                    "one" if hits == 1 else "several" if hits else
                    "matrix_differs" if any(_same_title(track, table) for table in dated) else "none")
                track["session_recording"] = (_recording(track, whole[0], album["identifier_raw"])
                                              if status == "matched" else None)
            if status == "matched":
                table = whole[0]
                matched.append(table)
                check.update({name: table[name] for name in ("source_id", "title_raw", "table_number")},
                             personnel=compare_personnel(session, table, statements))
        album["number_check"] = ("unavailable" if not matched or not album["identifier_raw"] else
                                 "found" if _mentions(album["identifier_raw"], [
                                     text for table in matched for text in table["releases"]]) else "not_found")


def _index_title(text):
    # The index abbreviates this one phrase.
    return re.sub(r"^v\.a\.(?= - )", "various artists", key(text))


def check_index(albums, index):
    ours = {row["anchor"]: row for row in albums}
    # An entry without a link repeats the whole heading of its album.
    headings = {row["heading_raw"]: row["anchor"] for row in albums}
    order = [row["anchor"] or headings.get(row["text_raw"], row["text_raw"]) for row in index]
    listed = set(order)
    theirs = {row["anchor"]: row for row in index if row["anchor"]}
    differences = []
    for anchor, row in ours.items():
        other = theirs.get(anchor)
        if other is None:
            continue
        for field in ("title_raw", "identifier_raw", "year_raw", "section_raw"):
            same = (_index_title(row[field]) == _index_title(other[field]) if field == "title_raw"
                    else key(row[field]) == key(other[field]))
            if not same:
                differences.append(dict(anchor=anchor, field=field, album=row[field], index=other[field]))
    return dict(count=len(index), only_album=[a for a in ours if a not in listed],
                only_index=[a for a in dict.fromkeys(order) if a not in ours], differences=differences,
                same_order=list(ours) == order)
