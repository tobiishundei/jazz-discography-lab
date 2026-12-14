from collections import Counter, defaultdict
from copy import deepcopy


from jdl.extraction.extract_recordings import extract_recordings
from jdl.catalog.parse_labels import load_labels, build_label_patterns
from jdl.catalog.parse_catalog_slashes import load_slash_rules
from jdl.release.parse_recording_releases import (
    parse_recording_releases,
    resolve_recording_release_contexts,
)
from jdl.release.resolve_release_context import (
    build_release_context_index,
)


INTEGRATION_VERSION = 1

RECORDING_IDENTITY_FIELDS = (
    "source_id",
    "block_number",
    "table_number",
    "row_number",
)

REFERENCE_IDENTITY_FIELDS = (
    *RECORDING_IDENTITY_FIELDS,
    "reference_number",
)

NUMBERED_IDENTITY_FIELDS = (
    *REFERENCE_IDENTITY_FIELDS,
    "number_index",
)

RELEASE_IDENTITY_FIELDS = (
    "source_id",
    "block_number",
    "line_number",
    "part_number",
)

RELEASE_NUMBER_IDENTITY_FIELDS = (
    *RELEASE_IDENTITY_FIELDS,
    "number_index",
)

SPECIAL_STATUSES = {
    "parsed_numberless",
    "parsed_title_reference",
    "parsed_unissued",
    "parsed_rejected",
    "review_required",
    "deferred",
}


def get_identity(entry, fields):
    return tuple(
        entry[field]
        for field in fields
    )


def get_recording_identity(entry):
    return get_identity(
        entry,
        RECORDING_IDENTITY_FIELDS,
    )


def get_reference_identity(entry):
    return get_identity(
        entry,
        REFERENCE_IDENTITY_FIELDS,
    )


def get_numbered_identity(entry):
    return get_identity(
        entry,
        NUMBERED_IDENTITY_FIELDS,
    )


def build_unique_index(entries, fields):
    index = {}

    for entry in entries:
        identity = get_identity(entry, fields)

        if identity in index:
            raise ValueError(
                f"Duplicate identity: {identity}"
            )

        index[identity] = entry

    return index


def build_recording_results(*, sessions):
    if sessions is None:
        raise ValueError("Explicit sessions are required")

    recordings, warnings = extract_recordings(
        sessions
    )

    if warnings:
        raise RuntimeError(
            f"Recording extraction warnings: {warnings}"
        )

    _, labels = load_labels()

    patterns = build_label_patterns(labels)

    _, _, slash_rules = load_slash_rules()

    results = parse_recording_releases(
        recordings,
        patterns,
        slash_rules,
    )

    context_index = build_release_context_index(
        sessions,
        patterns,
    )

    return resolve_recording_release_contexts(
        results,
        context_index,
        patterns,
    )


def build_link_indexes(
    numbered_links,
    special_links,
):
    numbered_index = build_unique_index(
        numbered_links,
        NUMBERED_IDENTITY_FIELDS,
    )

    special_index = build_unique_index(
        special_links,
        REFERENCE_IDENTITY_FIELDS,
    )

    numbered_reference_ids = {
        get_reference_identity(entry)
        for entry in numbered_links
    }

    overlap = (
        numbered_reference_ids
        & set(special_index)
    )

    if overlap:
        raise ValueError(
            f"Numbered and special reference overlap: "
            f"{overlap}"
        )

    return numbered_index, special_index


def validate_reference_match(reference, link):
    identity = get_reference_identity(reference)

    if get_reference_identity(link) != identity:
        raise ValueError(
            f"Reference identity mismatch: {identity}"
        )

    for field in (
        "reference_raw",
        "catalog_status",
    ):
        if reference[field] != link[field]:
            raise ValueError(
                f"Reference field mismatch: "
                f"{identity} | {field}"
            )


def validate_number_match(
    reference,
    number,
    link,
):
    identity = get_numbered_identity(link)

    expected_label = number.get(
        "label",
        reference["label"],
    )

    expected_fields = {
        "label": expected_label,
        "catalog_number_raw": (
            number["catalog_number_raw"]
        ),
        "region_raw": number["region_raw"],
        "annotations_raw": (
            number["annotations_raw"]
        ),
    }

    for field, expected in expected_fields.items():
        if link[field] != expected:
            raise ValueError(
                f"Catalog field mismatch: "
                f"{identity} | {field}"
            )


def summarize_links(links):
    return {
        "link_count": len(links),
        "adopted_link_count": sum(
            link["source_link_adopted"]
            for link in links
        ),
        "review_link_count": sum(
            link["review_required"]
            for link in links
        ),
        "candidate_count": sum(
            link["link_candidate_count"]
            for link in links
        ),
        "adopted_candidate_count": sum(
            link["adopted_candidate_count"]
            for link in links
        ),
        "status_only_count": sum(
            link["link_status"] in {
                "release_status_only",
                "recording_status_only",
            }
            for link in links
        ),
    }


def integrate_reference(
    reference,
    numbered_index,
    special_index,
    used_numbered,
    used_special,
):
    identity = get_reference_identity(reference)

    status = reference["catalog_status"]

    links = []

    if status in SPECIAL_STATUSES:
        if reference["catalog_numbers"]:
            raise ValueError(
                f"Special reference contains numbers: "
                f"{identity}"
            )

        if identity in used_special:
            raise ValueError(
                f"Special link reused: {identity}"
            )

        if identity not in special_index:
            raise ValueError(
                f"Missing special link: {identity}"
            )

        link = special_index[identity]

        validate_reference_match(
            reference,
            link,
        )

        if reference["label"] != link["label"]:
            raise ValueError(
                f"Special label mismatch: {identity}"
            )

        links.append(deepcopy(link))

        used_special.add(identity)

    else:
        numbers = reference["catalog_numbers"]

        if not numbers:
            raise ValueError(
                f"Reference has no catalog numbers: "
                f"{identity}"
            )

        if reference["catalog_count"] != len(numbers):
            raise ValueError(
                f"Catalog count mismatch: {identity}"
            )

        for number_index, number in enumerate(
            numbers,
            start=1,
        ):
            number_identity = (
                *identity,
                number_index,
            )

            if number_identity in used_numbered:
                raise ValueError(
                    f"Numbered link reused: "
                    f"{number_identity}"
                )

            if number_identity not in numbered_index:
                raise ValueError(
                    f"Missing numbered link: "
                    f"{number_identity}"
                )

            link = numbered_index[number_identity]

            validate_reference_match(
                reference,
                link,
            )

            validate_number_match(
                reference,
                number,
                link,
            )

            links.append(deepcopy(link))

            used_numbered.add(number_identity)

    return {
        **deepcopy(reference),
        "release_links": links,
        "release_link_summary": summarize_links(
            links
        ),
    }


def integrate_recordings(
    recordings,
    numbered_links,
    special_links,
):
    build_unique_index(
        recordings,
        RECORDING_IDENTITY_FIELDS,
    )

    numbered_index, special_index = (
        build_link_indexes(
            numbered_links,
            special_links,
        )
    )

    used_numbered = set()
    used_special = set()

    results = []

    for recording in recordings:
        identity = get_recording_identity(
            recording
        )

        references = recording["release_references"]

        integrated_references = []

        for reference in references:
            if (
                get_recording_identity(reference)
                != identity
            ):
                raise ValueError(
                    f"Reference parent mismatch: "
                    f"{identity}"
                )

            integrated_references.append(
                integrate_reference(
                    reference,
                    numbered_index,
                    special_index,
                    used_numbered,
                    used_special,
                )
            )

        links = [
            link
            for reference in integrated_references
            for link in reference["release_links"]
        ]

        if (
            recording["release_field_status"]
            in {"dash", "empty"}
            and links
        ):
            raise ValueError(
                f"Unexpected inferred links: {identity}"
            )

        results.append({
            **deepcopy(recording),
            "release_references": (
                integrated_references
            ),
            "release_integration_version": (
                INTEGRATION_VERSION
            ),
            "release_link_summary": (
                summarize_links(links)
            ),
        })

    unused_numbered = (
        set(numbered_index) - used_numbered
    )

    unused_special = (
        set(special_index) - used_special
    )

    if unused_numbered or unused_special:
        raise ValueError(
            f"Unused numbered links: "
            f"{len(unused_numbered)}; "
            f"unused special links: "
            f"{len(unused_special)}"
        )

    return results


def iter_references(recordings):
    for recording in recordings:
        yield from recording["release_references"]


def iter_links(recordings):
    for reference in iter_references(recordings):
        yield from reference["release_links"]


def restore_original_recording(recording):
    restored = deepcopy(recording)

    restored.pop("release_integration_version")
    restored.pop("release_link_summary")

    for reference in restored["release_references"]:
        reference.pop("release_links")
        reference.pop("release_link_summary")

    return restored


def build_release_reverse_index(recordings):
    index = defaultdict(list)

    for link in iter_links(recordings):
        for candidate in link["link_candidates"]:
            if "number_index" in candidate:
                release_identity = get_identity(
                    candidate,
                    RELEASE_NUMBER_IDENTITY_FIELDS,
                )
                identity_kind = "numbered"
            else:
                release_identity = get_identity(
                    candidate,
                    RELEASE_IDENTITY_FIELDS,
                )
                identity_kind = "special"

            key = (
                identity_kind,
                *release_identity,
            )

            index[key].append({
                "recording_identity": list(
                    get_recording_identity(link)
                ),
                "reference_number": (
                    link["reference_number"]
                ),
                "number_index": link.get(
                    "number_index"
                ),
                "link_status": link["link_status"],
                "source_link_adopted": (
                    link["source_link_adopted"]
                ),
                "review_required": (
                    link["review_required"]
                ),
            })

    return [
        {
            "identity_kind": key[0],
            "release_identity": list(key[1:]),
            "recording_links": links,
            "recording_link_count": len(links),
        }
        for key, links in sorted(index.items())
    ]


def validate_release_targets(
    recordings,
    release_entries,
    special_release_entries,
):
    numbered_index = build_unique_index(
        release_entries,
        RELEASE_NUMBER_IDENTITY_FIELDS,
    )

    special_index = build_unique_index(
        special_release_entries,
        RELEASE_IDENTITY_FIELDS,
    )

    for link in iter_links(recordings):
        for field in (
            "link_candidates",
            "adopted_candidates",
            "exact_candidates",
            "session_candidates",
            "cross_session_candidates",
        ):
            for candidate in link.get(field, []):
                if "number_index" in candidate:
                    identity = get_identity(
                        candidate,
                        RELEASE_NUMBER_IDENTITY_FIELDS,
                    )

                    target = numbered_index.get(
                        identity
                    )
                else:
                    identity = get_identity(
                        candidate,
                        RELEASE_IDENTITY_FIELDS,
                    )

                    target = special_index.get(
                        identity
                    )

                if target is None:
                    return False

                if not all(
                    candidate.get(key) == value
                    for key, value in target.items()
                ):
                    return False

    return True


def print_summary(recordings, reverse_index):
    references = list(
        iter_references(recordings)
    )

    links = list(iter_links(recordings))

    print("=== RECORDING INTEGRATION SUMMARY ===")
    print(f"Recordings: {len(recordings)}")
    print(f"References: {len(references)}")
    print(f"Link results: {len(links)}")

    print()
    print("=== RECORDING FIELD STATUSES ===")

    for status, count in sorted(
        Counter(
            recording["release_field_status"]
            for recording in recordings
        ).items()
    ):
        print(f"{status}: {count}")

    print()
    print("=== LINK STATUSES ===")

    for status, count in sorted(
        Counter(
            link["link_status"]
            for link in links
        ).items()
    ):
        print(f"{status}: {count}")

    print()
    print("=== LINK TOTALS ===")

    for key, value in summarize_links(links).items():
        print(f"{key}: {value}")

    print()
    print("=== RECORDING LEVEL TOTALS ===")

    print(
        "Recordings with adopted links:",
        sum(
            recording["release_link_summary"]
            ["adopted_link_count"] > 0
            for recording in recordings
        ),
    )

    print(
        "Recordings requiring review:",
        sum(
            recording["release_link_summary"]
            ["review_link_count"] > 0
            for recording in recordings
        ),
    )

    print(
        "Recordings with status-only references:",
        sum(
            recording["release_link_summary"]
            ["status_only_count"] > 0
            for recording in recordings
        ),
    )

    print()
    print("=== REVERSE INDEX ===")

    print(
        "Unique release targets:",
        len(reverse_index),
    )

    print(
        "Candidate associations:",
        sum(
            entry["recording_link_count"]
            for entry in reverse_index
        ),
    )


def validate_results(
    original_recordings,
    numbered_links,
    special_links,
    release_entries,
    special_release_entries,
    unlinked_special_releases,
    integrated,
    reverse_index,
    original_snapshot,
):
    references = list(
        iter_references(integrated)
    )

    links = list(iter_links(integrated))

    integrated_numbered = [
        link
        for link in links
        if "number_index" in link
    ]

    integrated_special = [
        link
        for link in links
        if "number_index" not in link
    ]

    summary = summarize_links(links)

    checks = {
        "Input data unchanged": (
            (
                original_recordings,
                numbered_links,
                special_links,
                release_entries,
                special_release_entries,
                unlinked_special_releases,
            ) == original_snapshot
        ),
        "Recording count preserved": (
            len(integrated)
            == len(original_recordings)
            == 1203
        ),
        "Recording identities and order preserved": (
            [
                get_recording_identity(entry)
                for entry in integrated
            ] == [
                get_recording_identity(entry)
                for entry in original_recordings
            ]
        ),
        "Original recording data reconstructable": (
            [
                restore_original_recording(entry)
                for entry in integrated
            ] == original_recordings
        ),
        "Expected field statuses": (
            Counter(
                entry["release_field_status"]
                for entry in integrated
            ) == Counter({
                "text": 672,
                "dash": 513,
                "empty": 18,
            })
        ),
        "Reference count preserved": (
            len(references) == 1118
        ),
        "Reference identities unique": (
            len({
                get_reference_identity(reference)
                for reference in references
            }) == len(references)
        ),
        "Numbered link count preserved": (
            len(integrated_numbered) == 1976
        ),
        "Special link count preserved": (
            len(integrated_special) == 12
        ),
        "Numbered link data preserved": (
            integrated_numbered == numbered_links
        ),
        "Special link data preserved": (
            integrated_special == special_links
        ),
        "No inferred dash or empty links": all(
            entry["release_link_summary"]
            ["link_count"] == 0
            for entry in integrated
            if entry["release_field_status"]
            in {"dash", "empty"}
        ),
        "All text fields retain links": all(
            entry["release_link_summary"]
            ["link_count"] > 0
            for entry in integrated
            if entry["release_field_status"] == "text"
        ),
        "Reference parent identities preserved": all(
            get_recording_identity(reference)
            == get_recording_identity(recording)
            for recording in integrated
            for reference in recording[
                "release_references"
            ]
        ),
        "Link parent identities preserved": all(
            get_reference_identity(link)
            == get_reference_identity(reference)
            for reference in references
            for link in reference["release_links"]
        ),
        "Reference summaries consistent": all(
            reference["release_link_summary"]
            == summarize_links(
                reference["release_links"]
            )
            for reference in references
        ),
        "Recording summaries consistent": all(
            recording["release_link_summary"]
            == summarize_links(
                list(iter_links([recording]))
            )
            for recording in integrated
        ),
        "Expected total link count": (
            summary["link_count"] == 1988
        ),
        "Expected adopted link count": (
            summary["adopted_link_count"] == 1972
        ),
        "Expected review link count": (
            summary["review_link_count"] == 11
        ),
        "Expected status-only count": (
            summary["status_only_count"] == 5
        ),
        "Expected candidate count": (
            summary["candidate_count"] == 1998
        ),
        "Expected adopted candidate count": (
            summary["adopted_candidate_count"] == 1972
        ),
        "All release targets exist and match": (
            validate_release_targets(
                integrated,
                release_entries,
                special_release_entries,
            )
        ),
        "Reverse index associations preserved": (
            sum(
                entry["recording_link_count"]
                for entry in reverse_index
            ) == 1998
        ),
        "Reverse index adopted count preserved": (
            sum(
                link["source_link_adopted"]
                for entry in reverse_index
                for link in entry["recording_links"]
            ) == 1972
        ),
        "Reverse index review candidates preserved": (
            sum(
                link["review_required"]
                for entry in reverse_index
                for link in entry["recording_links"]
            ) == 26
        ),
        "Unlinked special releases preserved": (
            len(unlinked_special_releases) == 3
            and all(
                entry["label"] == "Dial"
                and entry["catalog_status"]
                == "parsed_numberless"
                for entry in unlinked_special_releases
            )
        ),
        "Review links not adopted": all(
            not link["source_link_adopted"]
            for link in links
            if link["review_required"]
        ),
        "No external identity inferred": all(
            link["external_identity_verified"] is False
            for link in links
        ),
        "No physical release identity inferred": all(
            link["physical_release_verified"] is False
            for link in links
        ),
        "No recording assignment inferred": all(
            link["recording_assignment_verified"]
            is False
            for link in links
        ),
        "Deterministic integration": (
            integrate_recordings(
                original_recordings,
                numbered_links,
                special_links,
            ) == integrated
        ),
        "Deterministic reverse index": (
            build_release_reverse_index(integrated)
            == reverse_index
        ),
    }

    print()
    print("=== INTEGRITY CHECK ===")

    for name, passed in checks.items():
        print(
            f"{name}: "
            f"{'OK' if passed else 'FAILED'}"
        )

    passed_count = sum(checks.values())

    print()
    print(
        f"Passed checks: "
        f"{passed_count}/{len(checks)}"
    )

    if not all(checks.values()):
        raise RuntimeError(
            "Recording integration checks failed"
        )

    print("RESULT: OK")


if __name__ == "__main__":
    raise SystemExit("This module is an analysis library. Use python -m common_json --help.")
