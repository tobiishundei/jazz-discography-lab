"""Sidecar projections for gallery views. The core search remains authoritative."""
from collections import defaultdict
from jdl.paths import validate_local_path
from .database import transaction
from .repository import _dicts


def media_snapshot(repo):
    """Read all gallery/management rows consistently, without creating a DB."""
    validate_local_path(repo.path)
    names = ("editions", "edition_tracks", "media_sources", "recording_media_links",
             "recording_references", "artworks", "edition_album_origins")
    if not repo.path.exists():
        return {name: [] for name in names}
    with transaction(repo.path) as db:
        return {name: _dicts(db.execute(f"SELECT * FROM {name} ORDER BY 1"))
                for name in names}


def identity(row):
    return (row["source_document_id"], row["source_snapshot_id"],
            row["payload_sha256"], row["recording_id"])


def matched_recordings(items, scope):
    keys = set()
    for item in items:
        ids = (item["projection_recording_ids"] if scope == "sessions" else [item["record_id"]])
        for rid in ids:
            keys.add((item["source_document_id"],item["source_snapshot_id"],
                      item["payload_sha256"],rid))
    return keys


def project_gallery(snapshot, matched=None):
    """Exact version-aware projection, one card per edition, not per track.

    Matched=None is an unfiltered browse of registered editions.
    Review candidates stay separate; missing editions stay in count summary.
    """
    tracks = {r["track_id"]:r for r in snapshot["edition_tracks"]}
    refs = {r["reference_id"]:identity(r) for r in snapshot["recording_references"]}
    art = defaultdict(list)
    for row in snapshot["artworks"]:
        art[row["edition_id"]].append(row)
    track_count = defaultdict(int)
    for track in tracks.values():
        track_count[track["edition_id"]] += 1
    confirmed, review = defaultdict(set), defaultdict(set)
    linked, unassigned, confirmed_any = set(),set(),set()
    if matched is not None:
        for link in snapshot["recording_media_links"]:
            key = refs[link["reference_id"]]
            if key not in matched:
                continue
            linked.add(key)
            edition = tracks[link["track_id"]]["edition_id"]
            if link["confirmation"] == "confirmed":
                confirmed_any.add(key)
                confirmed[edition].add(key)
            else:
                review[edition].add(key)
            if edition is None:
                unassigned.add(key)
    cards = []
    for edition in snapshot["editions"]:
        eid = edition["edition_id"]
        if matched is not None and not (confirmed[eid] or review[eid]):
            continue
        images = sorted(art[eid], key=lambda row: (-row["is_primary"],row["artwork_id"]))
        cards.append(dict(edition, artwork=images[0] if images else None,
            track_count=track_count[eid], confirmed_count=len(confirmed[eid]),
            review_count=len(review[eid])))
    cards.sort(key=lambda row: (row["title"].casefold(), row["edition_id"]))
    return dict(cards=cards, matched_count=None if matched is None else len(matched),
                unlinked_count=None if matched is None else len(matched-linked),
                review_only_count=None if matched is None else len(linked-confirmed_any),
                unassigned_count=None if matched is None else len(unassigned))
