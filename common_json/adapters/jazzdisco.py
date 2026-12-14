"""Build common JSON datasets from one Jazz Discography Project source."""

from bs4 import BeautifulSoup

from jdl.extraction.extract_sessions import extract_sessions
from jdl.extraction.extract_metadata import extract_metadata
from jdl.extraction.extract_recordings import extract_recordings
from jdl.extraction.recording_link_analysis import analyze_recording_tables

from jdl.personnel.personnel_quality_analysis import build_personnel_results
from jdl.personnel.refine_personnel import refine_personnel
from jdl.linking.resolve_references import resolve_references
from jdl.linking.link_recording_personnel import build_recording_personnel_links

from jdl.linking.link_personnel_conditions import (
    collect_conditions,
    build_condition_links,
)

from jdl.release.release_field_extraction import extract_release_lines
from jdl.release.parse_release_lines import parse_release_lines

from jdl.catalog.parse_catalog_title_references import (
    build_numberless_results,
    parse_catalog_title_references,
)

from jdl.linking.release_link_candidates import (
    build_recording_entries,
    build_release_entries,
    build_release_link_candidates,
    collect_special_references,
)

from jdl.linking.link_recording_releases import (
    link_numbered_references,
    link_special_references,
    get_unlinked_special_releases,
)

from jdl.linking.integrate_recording_releases import (
    build_recording_results,
    integrate_recordings,
    build_release_reverse_index,
    validate_release_targets,
)

from ..domains.derived.review import SCOPE
from ..errors import CommonJSONError
from .existing_datasets import normalize_existing_datasets


def add_personnel_reviews(node, roles_dictionary=None):
    """Preserve local review evidence without changing participation certainty."""
    items = list(node.get("review_items", [])) if node.get("status") == "parsed_partial" else []
    roles = node.get("roles", [])
    scoped = getattr(roles_dictionary, 'scoped_modifiers', False)
    recognized_modifiers = set(roles_dictionary.modifiers.values()) if scoped else set()
    for index, role in enumerate(roles):
        for value in role.get("additional_information", []):
            if value not in recognized_modifiers:
                items.append(dict(code="additional_information", text_raw=value, role_index=index))
        # A suffix completion next to a modified role does not establish
        # whether the two notations denote the same instrument.
        if (roles_dictionary is not None and role.get("role_raw") and
                index + 1 < len(roles) and roles[index + 1].get("additional_information")):
            from jdl.personnel.role_recognition import recognize_role
            if (recognize_role(role["role_raw"], roles_dictionary) is None and
                    role["role"].casefold().startswith(role["role_raw"].casefold() + " ")):
                items.append(dict(code="role_completion_ambiguous", text_raw=role["role_raw"], role_index=index))
    scoped = [role.get("numbers") is not None for role in roles]
    if any(scoped) and not all(scoped):
        for index, assigned in enumerate(scoped):
            if not assigned:
                items.append(dict(code="condition_scope", text_raw=roles[index].get("role_raw", roles[index]["role"]), role_index=index))
    if node.get("status") in {"unparsed", "deferred"} and node.get("text_raw"):
        from jdl.personnel.personnel_syntax import unknown_condition_roles

        candidates = (unknown_condition_roles(node["text_raw"], roles_dictionary)
                      if roles_dictionary is not None else [])
        for label in candidates:
            items.append(dict(code="unknown_role", text_raw=label))
        if 'boundary' in (node.get('reason') or '').casefold() or 'person modifier' in (node.get('reason') or '').casefold():
            items.append(dict(code="personnel_boundary", text_raw=node["text_raw"]))
        items.append(dict(code="other", text_raw=node["text_raw"]))
    if items:
        node["review_items"] = items
    for component in node.get("components", []):
        add_personnel_reviews(component, roles_dictionary)


def build_datasets(raw, *, roles=None, structured_reviews=False, progress=None):
    """Build all 24 datasets and recording references from source bytes.

    No previously generated JSON files are read.
    The source bytes are not modified.
    """
    if type(raw) is not bytes or not raw:
        raise CommonJSONError(
            "Expected nonempty HTML source bytes"
        )

    if progress is not None:
        progress('AP-02')
    soup = BeautifulSoup(
        raw.decode("utf-8"),
        "lxml",
    )

    sessions = extract_sessions(soup)

    if not sessions:
        raise CommonJSONError(
            "No sessions found in source"
        )

    metadata = extract_metadata(sessions)

    recordings, warnings = extract_recordings(
        sessions
    )

    if warnings:
        raise CommonJSONError(
            f"Recording extraction warnings: {warnings}"
        )

    tables = analyze_recording_tables(sessions)

    if progress is not None:
        progress('AP-03')
    personnel, roles = build_personnel_results(
        sessions,
        metadata,
        roles=roles,
    )

    personnel = refine_personnel(
        personnel,
        roles,
    )

    if structured_reviews:
        for segment in personnel:
            add_personnel_reviews(segment, roles)

    references = resolve_references(
        sessions,
        metadata,
    )

    personnel_links = build_recording_personnel_links(
        metadata,
        references,
    )

    conditions = collect_conditions(personnel, include_positions=structured_reviews)

    condition_links, reference_impacts = (
        build_condition_links(
            conditions,
            tables,
            personnel_links,
        )
    )

    if progress is not None:
        progress('AP-04')
    release_lines = extract_release_lines(
        metadata
    )

    parsed_release_lines = parse_release_lines(
        release_lines
    )

    release_identifiers = (
        parse_catalog_title_references(
            build_numberless_results(
                sessions=sessions,
            )
        )
    )

    recording_results = build_recording_results(
        sessions=sessions,
    )

    recording_entries = build_recording_entries(
        recording_results
    )

    release_entries = build_release_entries(
        release_identifiers
    )

    candidates = build_release_link_candidates(
        recording_entries,
        release_entries,
    )

    recording_special, release_special = (
        collect_special_references(
            recording_results,
            release_identifiers,
        )
    )

    numbered_links = link_numbered_references(
        candidates
    )

    special_links = link_special_references(
        recording_special,
        release_special,
    )

    unlinked_special_releases = (
        get_unlinked_special_releases(
            release_special,
            special_links,
        )
    )

    integrated = integrate_recordings(
        recording_results,
        numbered_links,
        special_links,
    )

    validate_release_targets(
        integrated,
        release_entries,
        release_special,
    )

    reverse_index = build_release_reverse_index(
        integrated
    )

    review_required_links = [
        result
        for result in numbered_links + special_links
        if result["review_required"]
    ]

    review_required_recordings = [
        recording
        for recording in integrated
        if recording["release_link_summary"]
        ["review_link_count"] > 0
    ]

    datasets = {
        "sessions": sessions,
        "metadata": metadata,
        "recording_tables": tables,
        "recordings": recordings,
        "personnel": personnel,
        "references": references,
        "personnel_links": personnel_links,
        "personnel_conditions": conditions,
        "condition_links": condition_links,
        "reference_impacts": reference_impacts,
        "release_lines": release_lines,
        "parsed_release_lines": parsed_release_lines,
        "release_identifiers": release_identifiers,
        "generated/recording-catalog-entries": (
            recording_entries
        ),
        "generated/release-catalog-entries": (
            release_entries
        ),
        "generated/special-references": {
            "recording": recording_special,
            "release": release_special,
        },
        "generated/link-candidates": candidates,
        "generated/numbered-links": numbered_links,
        "generated/special-links": special_links,
        "generated/integrated-recordings": integrated,
        "generated/release-reverse-index": reverse_index,
        "generated/review-required-links": (
            review_required_links
        ),
        "generated/review-required-recordings": (
            review_required_recordings
        ),
        "generated/unlinked-special-releases": (
            unlinked_special_releases
        ),
    }

    if set(datasets) != set(SCOPE):
        raise CommonJSONError(
            "Generated dataset scope mismatch"
        )

    return (
        normalize_existing_datasets(datasets),
        normalize_existing_datasets(recording_results),
    )
