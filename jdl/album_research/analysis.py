"""Build one read-only album analysis from saved pages."""
from collections import Counter

from jdl.search.date_facts import parse_date
from jdl.search.session_facts import session_date_fact
from .cross_check import check_index, check_sessions, read_session_page
from .page import extract_albums, extract_index, extract_license, page_title, parse_html
from .personnel import assign_participants, parse_statements, resolve_references
from .releases import label_patterns, parse_heading, parse_note


def load_vocabulary(paths=None, *, standard_only=False):
    """The same dictionaries, including the user's, as the session analysis."""
    from jdl.personnel.modifier_dictionary import load_modifier_dictionary
    from jdl.personnel.role_dictionary import load_role_dictionary
    from jdl.personnel.role_recognition import RoleVocabulary
    roles = load_role_dictionary(paths=paths, standard_only=standard_only)
    modifiers = load_modifier_dictionary(paths=paths, standard_only=standard_only)
    return RoleVocabulary(roles.roles, modifiers.modifiers, modifiers.person_modifiers)


def dictionary_info(paths=None):
    """Which dictionaries an analysis used, as hashes of their full contents."""
    from hashlib import sha256
    from jdl.personnel.modifier_dictionary import load_modifier_dictionary
    from jdl.personnel.role_dictionary import load_role_dictionary
    return dict(roles=sha256(load_role_dictionary(paths=paths).snapshot_json).hexdigest(),
                modifiers=sha256(load_modifier_dictionary(paths=paths).snapshot_json).hexdigest())


def date_place(raw):
    """(date, place), each null when it cannot be separated from the statement."""
    if raw is None:
        return None, None
    fact = session_date_fact(raw)
    place = None
    if fact["boundary_status"] == "separated":
        place = fact["dated_place"]
    elif fact["boundary_status"] == "compound" and len(fact["place_candidates"]) == 1:
        place = fact["place_candidates"][0]
    if fact["date_parse_status"] != "parsed":
        return None, place
    expression = parse_date(fact["date_raw"]).expression
    values = []
    for value in expression.values:
        text = f"{value.year:04d}" if value.year is not None else None
        if text and value.month is not None:
            text += f"-{value.month:02d}" + (f"-{value.day:02d}" if value.day is not None else "")
        values.append(dict(value=text, precision=value.precision, season=value.season,
                           period=value.period, qualifier=value.qualifier))
    return dict(raw=fact["date_raw"], kind=expression.kind, qualifier=expression.qualifier, values=values), place


def session_reviews(session):
    reasons = []
    reference = session["personnel_reference"]
    check = (session.get("session_check") or {})
    personnel = (check.get("personnel") or {}).get("status")
    if len(session["personnel_blocks"]) > 1:
        reasons.append("several_personnel_statements")
    if session["personnel_raw"] is None:
        reasons.append("personnel_missing")
    if session["date_place_raw"] is None:
        reasons.append("date_missing")
    elif session["date"] is None or (session["place"] is None and
                                    session_date_fact(session["date_place_raw"])["boundary_status"] != "date_only"):
        # A date without any place is complete as written, not a parsing problem.
        reasons.append("date_place_unseparated")
    if reference:
        if reference["status"] == "unresolved":
            reasons.append("reference_unresolved")
        elif reference["status"] == "review_required" and personnel not in ("same_text", "same_people"):
            reasons.append("reference_unsupported_by_sessions")
    if session["unresolved_personnel"]:
        reasons.append("personnel_unresolved")
    if any(row["participation"] == "unresolved" or any(i["participation"] == "unresolved" for i in row["instruments"])
           for track in session["tracks"] for row in track["participants"]):
        reasons.append("participation_unresolved")
    if any({"context_review", "number_not_in_table"} & set(row["review_reasons"])
           for track in session["tracks"] for row in track["participants"]):
        reasons.append("participant_review")
    if personnel == "different":
        reasons.append("personnel_differs")
    if check and check["status"] != "matched":
        reasons.append("session_not_matched")
    return reasons


def review_album(album):
    """Refresh the review reasons from the page and any check beside it."""
    for session in album["sessions"]:
        session["review_reasons"] = session_reviews(session)
    reasons = list(album["review_reasons"])
    if not album["sessions"]:
        reasons.append("sessions_missing")
    if album["unattached_raw"]:
        reasons.append("text_unattached")
    if album["unresolved_notes"] or any(set(r["review_reasons"]) - {"label_not_stated"}
                                        for r in album["related_releases"]):
        reasons.append("note_unresolved")
    if album.get("number_check") == "not_found":
        reasons.append("number_not_in_sessions")
    reasons.extend(r for s in album["sessions"] for r in s["review_reasons"])
    album["all_review_reasons"] = list(dict.fromkeys(reasons))
    return album


def analyze_page(catalog, *, index=None, roles):
    """What the album page itself states. The supplied bytes stay unchanged."""
    soup = parse_html(catalog, "catalog_missing")
    albums = extract_albums(soup)
    index_soup = parse_html(index, "index_missing") if index is not None else None
    index_rows = extract_index(index_soup) if index_soup is not None else None
    resolve_references(albums)
    statements = parse_statements([row["personnel_raw"] for album in albums for row in album["sessions"]
                                   if row["personnel_raw"] and row["personnel_reference"] is None], roles)
    patterns = label_patterns()
    for position, album in enumerate(albums, 1):
        album["position"] = position
        album.update(parse_heading(album, patterns))
        album["related_releases"], album["unresolved_notes"] = [], []
        for note in album["notes"]:
            releases, unresolved = parse_note(note, patterns)
            album["related_releases"].extend(releases)
            album["unresolved_notes"].extend(unresolved)
            del note["html"]
        for session in album["sessions"]:
            session["date"], session["place"] = date_place(session["date_place_raw"])
            assign_participants(session, statements)
        review_album(album)
    return dict(title=page_title(soup), sessions_title=None, license=extract_license(soup), albums=albums,
                index=check_index(albums, index_rows) if index_rows else None,
                summary=summarize(albums, False))


def check_albums(albums, tables, *, roles):
    """Results beside the page, by album anchor. `albums` stay unchanged."""
    copies = [dict(a, sessions=[dict(s, tracks=[dict(t) for t in s["tracks"]]) for s in a["sessions"]])
              for a in albums]
    statements = parse_statements(
        [s["personnel_raw"] for a in copies for s in a["sessions"]
         if s["personnel_raw"] and s["personnel_reference"] is None]
        + [t["personnel_text"] for t in tables if t["personnel_text"]], roles)
    check_sessions(copies, tables, statements)
    return {a["anchor"]: dict(number_check=a["number_check"], sessions=[
        dict(s["session_check"], tracks=[dict(status=t["session_check"], recording=t["session_recording"])
                                         for t in s["tracks"]]) for s in a["sessions"]]) for a in copies}


def with_check(album, check):
    """A copy of the page's album with the check results placed beside it."""
    sessions = []
    for session, result in zip(album["sessions"], check["sessions"], strict=True):
        tracks = [dict(track, session_check=row["status"], session_recording=row["recording"])
                  for track, row in zip(session["tracks"], result["tracks"], strict=True)]
        sessions.append(dict(session, tracks=tracks,
                             session_check={k: v for k, v in result.items() if k != "tracks"}))
    return review_album(dict(album, sessions=sessions, number_check=check["number_check"]))


def with_checks(page, checks, title):
    albums = [with_check(album, checks[album["anchor"]]) for album in page["albums"]]
    return dict(page, sessions_title=title, albums=albums, summary=summarize(albums, True))


def read_sessions(raw):
    """(title, tables) of a saved session page."""
    soup = parse_html(raw, "sessions_missing")
    return page_title(soup), read_session_page(soup)


def analyze_albums(catalog, *, sessions=None, index=None, roles):
    """Page analysis, with the check when a session page is supplied."""
    page = analyze_page(catalog, index=index, roles=roles)
    if sessions is None:
        return page
    title, tables = read_sessions(sessions)
    return with_checks(page, check_albums(page["albums"], tables, roles=roles), title)


def summarize(albums, checked):
    sessions = [row for album in albums for row in album["sessions"]]
    tracks = [row for session in sessions for row in session["tracks"]]
    references = [s for s in sessions if s["personnel_reference"]]
    supported = [s for s in references if ((s.get("session_check") or {}).get("personnel") or {}).get("status")
                 in ("same_text", "same_people")]
    return dict(
        albums=len(albums), sessions=len(sessions), tracks=len(tracks),
        review=sum(bool(a["all_review_reasons"]) for a in albums),
        references=len(references), references_supported=len(supported),
        reference_scope=dict(Counter(s["personnel_reference"]["scope"] or "none" for s in references)),
        reviews=dict(Counter(r for a in albums for r in a["all_review_reasons"])),
        checked=checked,
        session_check=dict(Counter(s["session_check"]["status"] for s in sessions)) if checked else {},
        track_check=dict(Counter(t["session_check"] for t in tracks)) if checked else {},
        personnel_check=dict(Counter(s["session_check"]["personnel"]["status"] for s in sessions
                                     if s["session_check"]["personnel"])) if checked else {},
        number_check=dict(Counter(a["number_check"] for a in albums)) if checked else {})
