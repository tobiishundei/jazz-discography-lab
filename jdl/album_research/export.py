"""Albums as one JSON file for other applications (jdl-album-export 1.0).

The format is described in development/specifications/album-export.md. The
stated text and the results stay apart, exactly as they are registered; local
identifiers, paths, and the saved HTML are never included.
"""
FORMAT, FORMAT_VERSION = "jdl-album-export", "1.0"

# Every value each closed field can take. Null is noted in the specification.
_BASIS = ("dictionary", "country_boundary", "carried_from_previous")
_IDENTIFIER = ("number_missing", "label_unknown", "number_unusual")
_SESSION = ("several_personnel_statements", "personnel_missing", "date_missing", "date_place_unseparated",
            "reference_unresolved", "reference_unsupported_by_sessions", "personnel_unresolved",
            "participation_unresolved", "participant_review", "personnel_differs", "session_not_matched")
VALUES = {
    "checked_against.state": ("current", "old", "missing"),
    "album.label_basis": _BASIS[:2],
    "album.track_order": ("session_tables",),
    "album.number_check": ("found", "not_found", "unavailable"),
    "album.review_reasons": ("identifier_missing", *_IDENTIFIER, "identifier_layout", "year_unparsed",
                             "sessions_missing", "text_unattached", "note_unresolved", "number_not_in_sessions",
                             *_SESSION),
    "related_release.relation": ("also_released", "originally_released", "also_scheduled", "same_as", "part_of"),
    "related_release.kind": ("release", "bonus_tracks"),
    "related_release.label_basis": _BASIS,
    "related_release.review_reasons": (*_IDENTIFIER, "label_not_stated"),
    "date.kind": ("single", "multiple", "alternatives", "range"),
    "date.qualifier": ("unqualified", "probable", "possible", "approximate", "unclear"),
    "date_value.precision": ("day", "month", "season", "year"),
    "date_value.season": ("spring", "summer", "autumn", "winter"),
    "date_value.period": ("early", "middle", "late"),
    "date_value.qualifier": ("unqualified", "probable", "possible", "approximate"),
    "personnel_reference.kind": ("same_personnel", "same_session", "other_reference"),
    "personnel_reference.status": ("resolved", "review_required", "unresolved"),
    "personnel_reference.scope": ("same_album", "previous_album"),
    "personnel_reference.review_reasons": (
        "reference_unsupported", "reference_without_target", "reference_crosses_section", "reference_previous_album",
        "reference_several_sessions", "reference_date_differs", "reference_numbered_conditions"),
    "unresolved_personnel.reason": ("notation_unresolved", "notation_partial"),
    "session.review_reasons": _SESSION,
    "session.session_check.status": ("matched", "several", "partial", "none"),
    "session.session_check.basis": ("tracks", "tracks_and_number"),
    "session.session_check.personnel.status": ("same_text", "same_people", "different", "not_comparable",
                                               "unavailable"),
    "track.session_check": ("one", "several", "matrix_differs", "none"),
    "participant.participation": ("all", "listed", "unresolved"),
    "participant.certainty": ("stated", "probable", "possible", "unknown"),
    "participant.review_reasons": ("context_review", "numbers_inherited", "track_number_unusable",
                                   "number_not_in_table", "condition_scope"),
    "instrument.participation": ("all", "listed", "unresolved"),
}


def _pick(row, *names):
    return {name: row[name] for name in names}


def _unknown_participation(person):
    return "unresolved" in (person["participation"], *(i["participation"] for i in person["instruments"]))


def _track(track):
    people = track["participants"]
    return dict(
        _pick(track, "position_in_table", "number", "matrix_cell_raw", "matrix_raw", "title_raw"),
        participants_complete=track["participants_complete"] and not any(map(_unknown_participation, people)),
        participants=[_pick(p, "name", "alternative_names", "group_raw", "segment_raw", "instruments",
                            "participation", "certainty", "inherited", "review_reasons") for p in people],
        session_check=track.get("session_check"))


def _check(check):
    if check is None:
        return None
    people = check["personnel"]
    return dict(_pick(check, "status", "basis", "title_raw"), personnel=people and _pick(
        people, "status", "text_raw", "only_album", "only_sessions"))


def _session(session, album_id):
    reference = session["personnel_reference"]
    if reference is not None:
        target = reference["target_anchor"]
        reference = dict(_pick(reference, "kind", "status", "scope"),
                         target_album_id=album_id(target) if target else None,
                         **_pick(reference, "target_session_number", "target_text_raw", "review_reasons"))
    return dict(
        _pick(session, "session_number", "date_place_raw", "date", "place", "personnel_raw"),
        personnel_reference=reference, **_pick(session, "unresolved_personnel", "review_reasons"),
        session_check=_check(session.get("session_check")), tracks=[_track(t) for t in session["tracks"]])


def _album(album, album_id):
    return dict(
        album_id=album_id(album["anchor"]), position_in_source=album["position"],
        **_pick(album, "section_raw", "title_raw"), label_catalog_raw=album["identifier_raw"],
        **_pick(album, "label", "label_basis", "region_raw", "catalog_number", "year_raw", "year"),
        # The page lists tracks by session, which is not the album's own order.
        track_order="session_tables", notes_raw=[note["text_raw"] for note in album["notes"]],
        **_pick(album, "related_releases", "unresolved_notes", "unattached_raw"),
        number_check=album.get("number_check"), review_reasons=album["all_review_reasons"],
        sessions=[_session(s, album_id) for s in album["sessions"]])


def export_document(albums, *, source, license, check, version, exported_at):
    """`albums` as shown (checks beside them); `check` describes the one used for all."""
    base = source["source_url"].partition("#")[0]
    analysis = source["active"]
    return dict(
        format=FORMAT, format_version=FORMAT_VERSION,
        generator=dict(name="jazz-discography-lab", version=version), exported_at=exported_at,
        source=dict(name=source["name"], artist_name=source["artist_name"], url=source["source_url"],
                    content_sha256=analysis["content_sha256"], analyzed_at=analysis["registered_at"],
                    license=license),
        checked_against=check and _pick(check, "name", "url", "checked_at", "state"),
        albums=[_album(album, lambda anchor: f"{base}#{anchor}") for album in albums])
