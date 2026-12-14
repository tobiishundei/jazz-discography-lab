from collections import Counter, defaultdict







from jdl.extraction.recording_link_analysis import (
    iter_number_conditions,
)



def collect_conditions(results, *, include_positions=False):
    conditions = []

    for result in results:
        for condition_number, condition in enumerate(
            iter_number_conditions(result, include_positions=include_positions),
            start=1,
        ):
            conditions.append({
                "source_id": result["source_id"],
                "block_number": result["block_number"],
                "segment_number": result["segment_number"],
                "condition_number": condition_number,
                "text_raw": result["text_raw"],
                "personnel_status": result["status"],
                "context_review_required": result.get(
                    "context_review_required",
                    False,
                ),
                "role": condition["role"],
                **{key: condition[key] for key in ("role_index", "component_path", "condition_group_number") if key in condition},
                "number_spec_raw": condition[
                    "number_spec_raw"
                ],
                "numbers": list(condition["numbers"]),
            })

    return conditions


def condition_key(condition):
    return (
        condition["source_id"],
        condition["block_number"],
        condition["segment_number"],
        condition["condition_number"],
    )


def table_key(table):
    return (
        table["source_id"],
        table["block_number"],
    )


def link_table_key(link):
    return (
        link["source_id"],
        link["recording_block_number"],
    )


def build_indexes(tables, links):
    table_index = {
        table_key(table): table
        for table in tables
    }

    if len(table_index) != len(tables):
        raise ValueError(
            "Duplicate recording table identities"
        )

    direct_index = defaultdict(list)
    reference_index = defaultdict(list)

    for link in links:
        key = link_table_key(link)

        if key not in table_index:
            raise ValueError(
                f"Recording table not found: {key}"
            )

        target_key = (
            link["target_source_id"],
            link["target_block_number"],
        )

        if link["link_status"] == "direct":
            direct_index[target_key].append(link)

        elif link["link_status"] in {
            "reference_candidate",
            "review_required",
        }:
            reference_index[target_key].append(link)

    return (
        table_index,
        direct_index,
        reference_index,
    )


def make_recording_candidate(table, recording):
    return {
        "source_id": table["source_id"],
        "table_number": table["table_number"],
        "recording_block_number": table["block_number"],
        "row_number": recording["row_number"],
        "session_row_number": recording[
            "session_row_number"
        ],
        "explicit_number": recording["explicit_number"],
        "matrix_raw": recording["matrix_raw"],
        "title_raw": recording["title_raw"],
    }


def match_condition(
    condition,
    table_index,
    direct_index,
):
    personnel_key = (
        condition["source_id"],
        condition["block_number"],
    )

    applicable_links = direct_index.get(
        personnel_key,
        [],
    )

    result = {
        **condition,
        "status": "unmatched",
        "number_match_status": "unmatched",
        "matched_numbers": [],
        "missing_numbers": [],
        "ambiguous_numbers": [],
        "recording_candidates": [],
        "applicable_tables": [],
        "review_reasons": [],
    }

    if not applicable_links:
        result["status"] = "review_required"

        result["missing_numbers"] = list(
            condition["numbers"]
        )

        result["review_reasons"].append(
            "No directly associated recording table"
        )

        return result

    recordings_by_number = defaultdict(list)

    for link in applicable_links:
        table = table_index[link_table_key(link)]

        result["applicable_tables"].append({
            "source_id": table["source_id"],
            "table_number": table["table_number"],
            "recording_block_number": table[
                "block_number"
            ],
        })

        for recording in table["recordings"]:
            number = recording["explicit_number"]

            if number is None:
                continue

            candidate = make_recording_candidate(
                table,
                recording,
            )

            recordings_by_number[number].append(
                candidate
            )

    for number in condition["numbers"]:
        candidates = recordings_by_number.get(
            number,
            [],
        )

        if not candidates:
            result["missing_numbers"].append(number)

        elif len(candidates) == 1:
            result["matched_numbers"].append(number)

            result["recording_candidates"].extend(
                candidates
            )

        else:
            result["ambiguous_numbers"].append(number)

            result["recording_candidates"].extend(
                candidates
            )

    if result["ambiguous_numbers"]:
        status = "ambiguous"

    elif not result["matched_numbers"]:
        status = "unmatched"

    elif result["missing_numbers"]:
        status = "partial_match"

    else:
        status = "matched"

    result["number_match_status"] = status
    result["status"] = status

    if condition["context_review_required"]:
        result["status"] = "review_required"

        result["review_reasons"].append(
            "Personnel context requires review"
        )

    return result


def collect_reference_impacts(
    conditions,
    reference_index,
):
    impacts = []

    for condition in conditions:
        personnel_key = (
            condition["source_id"],
            condition["block_number"],
        )

        for link in reference_index.get(
            personnel_key,
            [],
        ):
            impacts.append({
                "condition_source_id": condition[
                    "source_id"
                ],
                "condition_block_number": condition[
                    "block_number"
                ],
                "segment_number": condition[
                    "segment_number"
                ],
                "condition_number": condition[
                    "condition_number"
                ],
                "text_raw": condition["text_raw"],
                "role": condition["role"],
                "number_spec_raw": condition[
                    "number_spec_raw"
                ],
                "numbers": list(condition["numbers"]),
                "source_id": link["source_id"],
                "table_number": link["table_number"],
                "recording_block_number": link[
                    "recording_block_number"
                ],
                "reference_status": link[
                    "link_status"
                ],
                "status": "review_required",
                "review_reasons": [
                    "Number conditions are not "
                    "automatically inherited"
                ],
            })

    return impacts


def build_condition_links(
    conditions,
    tables,
    links,
):
    (
        table_index,
        direct_index,
        reference_index,
    ) = build_indexes(tables, links)

    results = [
        match_condition(
            condition,
            table_index,
            direct_index,
        )
        for condition in conditions
    ]

    impacts = collect_reference_impacts(
        conditions,
        reference_index,
    )

    return results, impacts


def validate_results(
    conditions,
    results,
    impacts,
    tables,
    links,
):
    expected_keys = [
        condition_key(condition)
        for condition in conditions
    ]

    actual_keys = [
        condition_key(result)
        for result in results
    ]

    if expected_keys != actual_keys:
        raise ValueError(
            "Condition identities or order changed"
        )

    if len(actual_keys) != len(set(actual_keys)):
        raise ValueError(
            "Duplicate condition identities"
        )

    preserved_fields = (
        "source_id",
        "block_number",
        "segment_number",
        "condition_number",
        "text_raw",
        "personnel_status",
        "context_review_required",
        "role",
        "number_spec_raw",
        "numbers",
    )

    recording_index = {}

    for table in tables:
        for recording in table["recordings"]:
            candidate = make_recording_candidate(
                table,
                recording,
            )

            key = (
                candidate["source_id"],
                candidate["recording_block_number"],
                candidate["row_number"],
            )

            if key in recording_index:
                raise ValueError(
                    "Duplicate recording identity"
                )

            recording_index[key] = candidate

    direct_targets = {
        link_table_key(link): (
            link["target_source_id"],
            link["target_block_number"],
        )
        for link in links
        if link["link_status"] == "direct"
    }

    for condition, result in zip(
        conditions,
        results,
    ):
        for field in preserved_fields:
            if condition[field] != result[field]:
                raise ValueError(
                    f"Original condition changed: {field}"
                )

        requested = set(result["numbers"])
        matched = set(result["matched_numbers"])
        missing = set(result["missing_numbers"])
        ambiguous = set(result["ambiguous_numbers"])

        if matched | missing | ambiguous != requested:
            raise ValueError(
                "Number coverage mismatch"
            )

        if (
            matched & missing
            or matched & ambiguous
            or missing & ambiguous
        ):
            raise ValueError(
                "Overlapping number classifications"
            )

        candidate_counts = Counter()
        candidate_keys = set()

        for candidate in result[
            "recording_candidates"
        ]:
            key = (
                candidate["source_id"],
                candidate["recording_block_number"],
                candidate["row_number"],
            )

            if key in candidate_keys:
                raise ValueError(
                    "Duplicate recording candidate"
                )

            candidate_keys.add(key)

            if recording_index.get(key) != candidate:
                raise ValueError(
                    "Recording candidate changed"
                )

            number = candidate["explicit_number"]

            if number not in requested:
                raise ValueError(
                    "Unexpected explicit number"
                )

            target = direct_targets.get(key[:2])

            expected_target = (
                result["source_id"],
                result["block_number"],
            )

            if target != expected_target:
                raise ValueError(
                    "Candidate outside personnel scope"
                )

            candidate_counts[number] += 1

        for number in matched:
            if candidate_counts[number] != 1:
                raise ValueError(
                    "Invalid unique match"
                )

        for number in ambiguous:
            if candidate_counts[number] < 2:
                raise ValueError(
                    "Invalid ambiguous match"
                )

        for number in missing:
            if candidate_counts[number] != 0:
                raise ValueError(
                    "Unexpected candidate for missing number"
                )

    condition_index = {
        condition_key(condition): condition
        for condition in conditions
    }

    reference_links = {
        link_table_key(link): link
        for link in links
        if link["link_status"] in {
            "reference_candidate",
            "review_required",
        }
    }

    impact_keys = set()

    for impact in impacts:
        key = (
            impact["condition_source_id"],
            impact["condition_block_number"],
            impact["segment_number"],
            impact["condition_number"],
        )

        condition = condition_index.get(key)

        if condition is None:
            raise ValueError(
                "Unknown reference condition"
            )

        reference_key = (
            impact["source_id"],
            impact["recording_block_number"],
        )

        link = reference_links.get(reference_key)

        if link is None:
            raise ValueError(
                "Unknown reference link"
            )

        if (
            link["target_source_id"],
            link["target_block_number"],
        ) != key[:2]:
            raise ValueError(
                "Reference target mismatch"
            )

        if impact["numbers"] != condition["numbers"]:
            raise ValueError(
                "Reference condition changed"
            )

        impact_key = (key, reference_key)

        if impact_key in impact_keys:
            raise ValueError(
                "Duplicate reference impact"
            )

        impact_keys.add(impact_key)

        if impact["status"] != "review_required":
            raise ValueError(
                "Unsafe reference inheritance"
            )

        if "recording_candidates" in impact:
            raise ValueError(
                "Unexpected inherited recording candidates"
            )

    print("\n=== INTEGRITY CHECK ===")
    print("Condition identities preserved: OK")
    print("Condition order preserved: OK")
    print("Original condition data preserved: OK")
    print("Number coverage validated: OK")
    print("Recording identities validated: OK")
    print("Explicit numbers validated: OK")
    print("Personnel scope validated: OK")
    print("Ambiguous matches preserved: OK")
    print("Reference inheritance prevented: OK")


def print_summary(
    conditions,
    results,
    impacts,
):
    print("=== PERSONNEL CONDITION LINK SUMMARY ===")

    print(f"Total conditions: {len(conditions)}")
    print(f"Total condition results: {len(results)}")

    session_ids = {
        condition["source_id"]
        for condition in conditions
    }

    print(f"Sessions with conditions: {len(session_ids)}")

    counts = Counter(
        result["status"]
        for result in results
    )

    print("\n--- FINAL STATUS ---")

    for status, count in sorted(counts.items()):
        print(f"{status:24} {count:5}")

    number_counts = Counter(
        result["number_match_status"]
        for result in results
    )

    print("\n--- NUMBER MATCH STATUS ---")

    for status, count in sorted(
        number_counts.items()
    ):
        print(f"{status:24} {count:5}")

    candidate_count = sum(
        len(result["recording_candidates"])
        for result in results
    )

    unique_recordings = {
        (
            candidate["source_id"],
            candidate["recording_block_number"],
            candidate["row_number"],
        )
        for result in results
        for candidate in result[
            "recording_candidates"
        ]
    }

    print(
        f"\nTotal recording candidates: "
        f"{candidate_count}"
    )

    print(
        f"Unique recording candidates: "
        f"{len(unique_recordings)}"
    )

    print(
        f"Reference impacts requiring review: "
        f"{len(impacts)}"
    )


def print_result(result):
    print("\n" + "-" * 72)

    print(
        f"{result['source_id']} / "
        f"Block {result['block_number']} / "
        f"Segment {result['segment_number']} / "
        f"Condition {result['condition_number']}"
    )

    print(f"Raw: {result['text_raw']}")
    print(f"Role: {result['role']}")
    print(f"Number spec: {result['number_spec_raw']}")
    print(f"Requested: {result['numbers']}")
    print(f"Status: {result['status']}")

    print(
        f"Number match status: "
        f"{result['number_match_status']}"
    )

    print(f"Matched: {result['matched_numbers']}")
    print(f"Missing: {result['missing_numbers']}")
    print(f"Ambiguous: {result['ambiguous_numbers']}")

    print(
        f"Applicable tables: "
        f"{result['applicable_tables']}"
    )

    print(f"Review reasons: {result['review_reasons']}")

    for candidate in result["recording_candidates"]:
        print(
            f"  #{candidate['explicit_number']} | "
            f"Table {candidate['table_number']} | "
            f"Row {candidate['row_number']} | "
            f"Matrix {candidate['matrix_raw']!r} | "
            f"{candidate['title_raw']}"
        )


def print_reference_impacts(impacts):
    print("\n=== REFERENCE IMPACTS ===")
    print(f"Total: {len(impacts)}")

    for impact in impacts:
        print("\n" + "-" * 72)

        print(
            f"Reference table: "
            f"{impact['source_id']} / "
            f"Table {impact['table_number']}"
        )

        print(
            f"Condition source: "
            f"{impact['condition_source_id']} / "
            f"Block {impact['condition_block_number']} / "
            f"Segment {impact['segment_number']}"
        )

        print(f"Raw: {impact['text_raw']}")
        print(f"Numbers: {impact['numbers']}")
        print(f"Status: {impact['status']}")
        print(f"Reasons: {impact['review_reasons']}")


if __name__ == "__main__":
    raise SystemExit("This module is an analysis library. Use python -m common_json --help.")
