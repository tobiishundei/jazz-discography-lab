from collections import Counter, defaultdict
from copy import deepcopy




MATCH_STATUSES = (
    "exact_unique",
    "exact_multiple",
    "session_unique",
    "session_multiple",
    "cross_session_only",
    "unmatched",
)

RELEASE_IDENTITY_FIELDS = (
    "source_id",
    "block_number",
    "line_number",
    "part_number",
)

RECORDING_IDENTITY_FIELDS = (
    "source_id",
    "block_number",
    "table_number",
    "row_number",
    "reference_number",
)


def get_identity(result, fields):
    return tuple(
        result[field]
        for field in fields
    )


def build_release_entries(results):
    entries = []

    for result in results:
        for number_index, number in enumerate(
            result["catalog_numbers"],
            start=1,
        ):
            entries.append({
                **{
                    field: result[field]
                    for field in RELEASE_IDENTITY_FIELDS
                },
                "number_index": number_index,
                "label": number.get(
                    "label",
                    result["label"],
                ),
                "catalog_number_raw": (
                    number["catalog_number_raw"]
                ),
                "region_raw": number.get(
                    "region_raw"
                ),
                "annotations_raw": deepcopy(
                    number.get("annotations_raw", [])
                ),
                "catalog_status": (
                    result["catalog_status"]
                ),
                "part_raw": result["part_raw"],
                "slash_identifier_assignment_verified": (
                    result.get(
                        "slash_identifier_assignment_verified"
                    )
                ),
            })

    return entries


def build_recording_entries(results):
    entries = []

    for result in results:
        for reference in result["release_references"]:
            for number_index, number in enumerate(
                reference["catalog_numbers"],
                start=1,
            ):
                entries.append({
                    **{
                        field: reference[field]
                        for field in RECORDING_IDENTITY_FIELDS
                    },
                    "number_index": number_index,
                    "label": number.get(
                        "label",
                        reference["label"],
                    ),
                    "reference_label": reference["label"],
                    "catalog_number_raw": (
                        number["catalog_number_raw"]
                    ),
                    "region_raw": number.get(
                        "region_raw"
                    ),
                    "annotations_raw": deepcopy(
                        number.get("annotations_raw", [])
                    ),
                    "catalog_status": (
                        reference["catalog_status"]
                    ),
                    "reference_raw": (
                        reference["reference_raw"]
                    ),
                    "matrix_raw": result["matrix_raw"],
                    "title_raw": result["title_raw"],
                    "mixed_labels": reference.get(
                        "mixed_labels",
                        False,
                    ),
                    "mixed_catalog": reference.get(
                        "mixed_catalog",
                        False,
                    ),
                    "slash_identifier_assignment_verified": (
                        reference.get(
                            "slash_identifier_assignment_verified"
                        )
                    ),
                })

    return entries


def get_basic_key(entry):
    return (
        entry["label"],
        entry["catalog_number_raw"],
    )


def get_session_key(entry):
    return (
        entry["source_id"],
        *get_basic_key(entry),
    )


def get_exact_key(entry):
    return (
        *get_session_key(entry),
        entry["region_raw"],
        tuple(entry["annotations_raw"]),
    )


def build_indexes(entries):
    indexes = {
        "exact": defaultdict(list),
        "session": defaultdict(list),
        "global": defaultdict(list),
    }

    for entry in entries:
        indexes["exact"][
            get_exact_key(entry)
        ].append(entry)

        indexes["session"][
            get_session_key(entry)
        ].append(entry)

        indexes["global"][
            get_basic_key(entry)
        ].append(entry)

    return indexes


def compare_qualifiers(recording, release):
    recording_region = recording["region_raw"]
    release_region = release["region_raw"]

    if recording_region == release_region:
        region_status = "equal"

    elif (
        recording_region is None
        or release_region is None
    ):
        region_status = "one_side_missing"

    else:
        region_status = "different"

    recording_annotations = (
        recording["annotations_raw"]
    )

    release_annotations = (
        release["annotations_raw"]
    )

    if recording_annotations == release_annotations:
        annotation_status = "equal"

    elif (
        not recording_annotations
        or not release_annotations
    ):
        annotation_status = "one_side_missing"

    else:
        annotation_status = "different"

    return {
        "region_status": region_status,
        "annotation_status": annotation_status,
    }


def build_candidate(recording, release):
    return {
        **deepcopy(release),
        **compare_qualifiers(
            recording,
            release,
        ),
        "same_session": (
            recording["source_id"]
            == release["source_id"]
        ),
    }


def analyze_recording_entry(recording, indexes):
    exact = indexes["exact"].get(
        get_exact_key(recording),
        [],
    )

    session = indexes["session"].get(
        get_session_key(recording),
        [],
    )

    global_matches = indexes["global"].get(
        get_basic_key(recording),
        [],
    )

    cross_session = [
        release
        for release in global_matches
        if release["source_id"]
        != recording["source_id"]
    ]

    if len(exact) == 1:
        status = "exact_unique"

    elif len(exact) > 1:
        status = "exact_multiple"

    elif len(session) == 1:
        status = "session_unique"

    elif len(session) > 1:
        status = "session_multiple"

    elif cross_session:
        status = "cross_session_only"

    else:
        status = "unmatched"

    return {
        **deepcopy(recording),
        "match_status": status,
        "exact_candidate_count": len(exact),
        "session_candidate_count": len(session),
        "cross_session_candidate_count": len(
            cross_session
        ),
        "exact_candidates": [
            build_candidate(recording, release)
            for release in exact
        ],
        "session_candidates": [
            build_candidate(recording, release)
            for release in session
        ],
        "cross_session_candidates": [
            build_candidate(recording, release)
            for release in cross_session
        ],
        "link_confirmed": False,
        "external_identity_verified": False,
    }


def build_release_link_candidates(
    recording_entries,
    release_entries,
):
    indexes = build_indexes(release_entries)

    return [
        analyze_recording_entry(
            recording,
            indexes,
        )
        for recording in recording_entries
    ]


def collect_special_references(
    recording_results,
    release_results,
):
    recording_special = [
        deepcopy(reference)
        for result in recording_results
        for reference in result["release_references"]
        if not reference["catalog_numbers"]
    ]

    release_special = [
        deepcopy(result)
        for result in release_results
        if not result["catalog_numbers"]
    ]

    return recording_special, release_special


def print_summary(
    recording_entries,
    release_entries,
    results,
    recording_special,
    release_special,
):
    print("=== RELEASE LINK SURVEY ===")

    print(
        f"Recording catalog entries: "
        f"{len(recording_entries)}"
    )

    print(
        f"Release catalog entries: "
        f"{len(release_entries)}"
    )

    print(
        f"Unique recording basic keys: "
        f"{len(set(map(get_basic_key, recording_entries)))}"
    )

    print(
        f"Unique release basic keys: "
        f"{len(set(map(get_basic_key, release_entries)))}"
    )

    print()
    print("=== MATCH STATUS DISTRIBUTION ===")

    counts = Counter(
        result["match_status"]
        for result in results
    )

    for status in MATCH_STATUSES:
        count = counts[status]

        rate = (
            count / len(results) * 100
            if results
            else 0
        )

        print(
            f"{status}: {count} ({rate:.2f}%)"
        )

    print()
    print("=== SAME-SESSION CANDIDATE TOTALS ===")

    print(
        "Exact candidate associations: "
        f"{sum(r['exact_candidate_count'] for r in results)}"
    )

    print(
        "Basic candidate associations: "
        f"{sum(r['session_candidate_count'] for r in results)}"
    )

    print()
    print("=== QUALIFIER COMPARISON ===")

    region_counts = Counter()
    annotation_counts = Counter()

    for result in results:
        for candidate in result["session_candidates"]:
            region_counts[
                candidate["region_status"]
            ] += 1

            annotation_counts[
                candidate["annotation_status"]
            ] += 1

    print("Region:")

    for status, count in sorted(
        region_counts.items()
    ):
        print(f"  {status}: {count}")

    print("Annotation:")

    for status, count in sorted(
        annotation_counts.items()
    ):
        print(f"  {status}: {count}")

    print()
    print("=== NON-NUMBERED RECORDING REFERENCES ===")

    for status, count in sorted(
        Counter(
            reference["catalog_status"]
            for reference in recording_special
        ).items()
    ):
        print(f"{status}: {count}")

    print()
    print("=== NON-NUMBERED RELEASE IDENTIFIERS ===")

    for status, count in sorted(
        Counter(
            result["catalog_status"]
            for result in release_special
        ).items()
    ):
        print(f"{status}: {count}")

    print()
    print("=== NON-UNIQUE OR NON-EXACT EXAMPLES ===")

    for status in MATCH_STATUSES:
        if status == "exact_unique":
            continue

        examples = [
            result
            for result in results
            if result["match_status"] == status
        ]

        print()
        print(f"[{status}] Total: {len(examples)}")

        for result in examples[:10]:
            print(
                f"  {result['source_id']} | "
                f"{result['title_raw']} | "
                f"{result['label']} "
                f"{result['catalog_number_raw']}"
            )

            print(
                f"    Raw: {result['reference_raw']}"
            )

            print(
                f"    Exact: "
                f"{result['exact_candidate_count']} | "
                f"Session: "
                f"{result['session_candidate_count']} | "
                f"Cross-session: "
                f"{result['cross_session_candidate_count']}"
            )

            candidates = (
                result["session_candidates"]
                or result["cross_session_candidates"]
            )

            for candidate in candidates[:5]:
                print(
                    f"    Candidate: "
                    f"{candidate['source_id']} | "
                    f"{candidate['part_raw']} | "
                    f"region={candidate['region_status']} | "
                    f"annotation={candidate['annotation_status']}"
                )


def validate_results(
    recording_entries,
    release_entries,
    results,
    recording_snapshot,
    release_snapshot,
    recording_special,
    release_special,
):
    recording_fields = (
        *RECORDING_IDENTITY_FIELDS,
        "number_index",
    )

    release_fields = (
        *RELEASE_IDENTITY_FIELDS,
        "number_index",
    )

    recording_ids = [
        get_identity(entry, recording_fields)
        for entry in recording_entries
    ]

    release_ids = [
        get_identity(entry, release_fields)
        for entry in release_entries
    ]

    result_ids = [
        get_identity(result, recording_fields)
        for result in results
    ]

    checks = {
        "Recording entries unchanged": (
            recording_entries == recording_snapshot
        ),

        "Release entries unchanged": (
            release_entries == release_snapshot
        ),

        "Expected recording entry count": (
            len(recording_entries) == 1976
        ),

        "Expected release entry count": (
            len(release_entries) == 1193
        ),

        "Result count preserved": (
            len(results) == len(recording_entries)
        ),

        "Recording identities unique": (
            len(recording_ids)
            == len(set(recording_ids))
        ),

        "Release identities unique": (
            len(release_ids)
            == len(set(release_ids))
        ),

        "Result identities and order preserved": (
            result_ids == recording_ids
        ),

        "Original recording entry fields preserved": all(
            all(
                result[field] == value
                for field, value in recording.items()
            )
            for recording, result in zip(
                recording_entries,
                results,
            )
        ),

        "Known match statuses only": all(
            result["match_status"] in MATCH_STATUSES
            for result in results
        ),

        "Exact candidate counts consistent": all(
            result["exact_candidate_count"]
            == len(result["exact_candidates"])
            for result in results
        ),

        "Session candidate counts consistent": all(
            result["session_candidate_count"]
            == len(result["session_candidates"])
            for result in results
        ),

        "Cross-session candidate counts consistent": all(
            result["cross_session_candidate_count"]
            == len(result["cross_session_candidates"])
            for result in results
        ),

        "Exact candidate keys equal": all(
            get_exact_key(result)
            == get_exact_key(candidate)
            for result in results
            for candidate in result["exact_candidates"]
        ),

        "Session candidate keys equal": all(
            get_session_key(result)
            == get_session_key(candidate)
            for result in results
            for candidate in result["session_candidates"]
        ),

        "Cross-session basic keys equal": all(
            get_basic_key(result)
            == get_basic_key(candidate)
            for result in results
            for candidate in result[
                "cross_session_candidates"
            ]
        ),

        "Cross-session candidates remain separate": all(
            result["source_id"]
            != candidate["source_id"]
            for result in results
            for candidate in result[
                "cross_session_candidates"
            ]
        ),

        "Expected special recording references": (
            len(recording_special) == 12
        ),

        "Expected special release identifiers": (
            len(release_special) == 8
        ),

        "No confirmed links inferred": all(
            result["link_confirmed"] is False
            for result in results
        ),

        "No external identity inferred": all(
            result["external_identity_verified"] is False
            for result in results
        ),
    }

    print()
    print("=== INTEGRITY CHECK ===")

    for name, passed in checks.items():
        print(
            f"{name}: "
            f"{'OK' if passed else 'FAIL'}"
        )

    passed_count = sum(checks.values())

    print()
    print(
        f"Passed checks: "
        f"{passed_count}/{len(checks)}"
    )

    print(
        f"RESULT: "
        f"{'OK' if all(checks.values()) else 'FAIL'}"
    )

    return all(checks.values())


if __name__ == "__main__":
    raise SystemExit("This module is an analysis library. Use python -m common_json --help.")
