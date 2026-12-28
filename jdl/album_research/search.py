"""Search registered albums. Conditions compare the page's own statements."""
from jdl.search.matching import matches
from .analysis import with_check

SORTS = ("page", "title", "label", "year")


def check_state(check, sessions):
    """Whether a check still describes the session analysis now in use."""
    current = sessions.get(check["source_document_id"])
    return "missing" if current is None else (
        "current" if current["payload_sha256"] == check["payload_sha256"] else "old")


def best_check(albums, checks, sessions):
    """The check that found most of these albums; a current one comes first."""
    def rank(check):
        rows = [row for album in albums for row in check["results"][album["anchor"]]["sessions"]]
        return (check_state(check, sessions) == "current",
                sum(row["status"] == "matched" for row in rows),
                sum(row["status"] in ("partial", "several") for row in rows), check["check_id"])
    return max(checks, key=rank, default=None)


def checked_album(album, checks, sessions):
    """(album with its check beside it, that check without the results)."""
    check = best_check([album], checks, sessions)
    if check is None:
        return album, None
    info = {k: v for k, v in check.items() if k != "results"} | {"state": check_state(check, sessions)}
    return with_check(album, check["results"][album["anchor"]]), info


def checked_albums(albums, checks, sessions):
    """Several albums beside one common check, for a single exported file."""
    check = best_check(albums, checks, sessions)
    if check is None:
        return albums, None
    current = sessions.get(check["source_document_id"])
    info = dict(name=check["source_name"], url=current and current["url"], checked_at=check["checked_at"],
                state=check_state(check, sessions))
    return [with_check(album, check["results"][album["anchor"]]) for album in albums], info


def _people(album):
    for session in album["sessions"]:
        for track in session["tracks"]:
            for person in track["participants"]:
                if person["name"]:
                    yield person["name"]
                yield from person["alternative_names"]


def _any(values, term, mode):
    return any(matches(value, term, mode) for value in values)


def album_matches(album, *, title, number, year, track_title, people, mode):
    releases = album["related_releases"]
    if title and not _any([album["title_raw"], *(r["title_raw"] for r in releases if r["kind"] == "release")],
                          title, mode):
        return False
    if number and not _any([album["identifier_raw"], album["label"], album["catalog_number"],
                            *(value for r in releases if r["kind"] == "release"
                              for value in (r["text_raw"], r["label"], r["catalog_number"]))], number, mode):
        return False
    if year and not matches(album["year_raw"], year, mode):
        return False
    if track_title and not _any((t["title_raw"] for s in album["sessions"] for t in s["tracks"]), track_title, mode):
        return False
    names = set(_people(album)) if people else ()
    return all(_any(names, person, mode) for person in people)


def search_albums(library, sessions, *, sources=(), title="", number="", year="", track_title="", people=(),
                  review="", mode="partial", sort="page", descending=False):
    """Every match in the sources included in search, in the requested order."""
    found = []
    for source in library.sources():
        if not source["is_enabled"] or sources and source["album_source_id"] not in sources:
            continue
        albums, checks = library.albums(source["active_analysis_id"])
        for album in albums:
            if not album_matches(album, title=title, number=number, year=year, track_title=track_title,
                                 people=people, mode=mode):
                continue
            album, check = checked_album(album, checks, sessions)
            if review and bool(album["all_review_reasons"]) != (review == "yes"):
                continue
            found.append(dict(album=album, check=check, source=source))
    if sort != "page":
        def value(row):
            album = row["album"]
            return {"title": album["title_raw"], "label": album["label"], "year": album["year_raw"]}[sort]
        # Python's sort is stable, so equal values stay in page order. Albums
        # without the value come last in both directions.
        stated = sorted((r for r in found if value(r)), key=lambda r: value(r).casefold(), reverse=descending)
        found = stated + [r for r in found if not value(r)]
    elif descending:
        found.reverse()
    return found
