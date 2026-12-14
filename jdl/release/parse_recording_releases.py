from collections import Counter
from copy import deepcopy


from jdl.catalog.parse_labels import (
    parse_label,
)
from jdl.catalog.catalog_number_analysis import (
    analyze_catalog_result,
)
from jdl.catalog.parse_catalog_numbers import (
    parse_single_catalog,
)
from jdl.catalog.parse_catalog_qualifiers import (
    parse_catalog_qualifier,
)
from jdl.catalog.parse_catalog_commas import (
    parse_catalog_comma,
    parse_comma_component,
    split_catalog_commas,
)
from jdl.catalog.parse_catalog_slashes import (
    parse_catalog_slash,
)
from jdl.catalog.parse_catalog_numberless import (
    parse_catalog_numberless,
)
from jdl.catalog.parse_catalog_title_references import (
    STRUCTURED_STATUSES,
    parse_catalog_title_reference,
)
from jdl.release.resolve_release_context import (
    resolve_release_context,
)


RECORDING_IDENTITY_FIELDS = (
    "source_id",
    "block_number",
    "table_number",
    "row_number",
)

UNISSUED_NOTATIONS = {
    "unissued",
}

REJECTED_NOTATIONS = {
    "rejected",
}

RESOLVED_REFERENCE_STATUSES = (
    STRUCTURED_STATUSES
    | {
        "parsed_unissued",
        "parsed_rejected",
    }
)


def get_recording_identity(recording):
    return tuple(
        recording[field]
        for field in RECORDING_IDENTITY_FIELDS
    )


def classify_release_field(raw):
    if not raw.strip():
        return "empty"

    if raw.strip() == "-":
        return "dash"

    return "text"


def build_reference(recording, part_number, raw):
    return {
        **{
            field: recording[field]
            for field in RECORDING_IDENTITY_FIELDS
        },
        "reference_number": part_number,
        "part_raw": raw.strip(),
        "reference_raw": raw,
        "reference_kind": None,
        "label": None,
        "catalog_status": "deferred",
        "catalog_numbers": [],
        "catalog_count": 0,
        "catalog_parse_reason": None,
        "release_status": "unspecified",
    }


def require_review(reference, reason):
    return {
        **reference,
        "catalog_status": "review_required",
        "catalog_numbers": [],
        "catalog_count": 0,
        "catalog_parse_reason": reason,
    }


def split_release_references(raw):
    parts = []
    current = []
    depth = 0

    for character in raw:
        if character == "(":
            depth += 1

        elif character == ")":
            depth -= 1

            if depth < 0:
                raise ValueError(
                    "Unbalanced closing parenthesis"
                )

        if character == ";" and depth == 0:
            parts.append("".join(current))
            current.clear()

        else:
            current.append(character)

    if depth != 0:
        raise ValueError(
            "Unbalanced parentheses"
        )

    parts.append("".join(current))

    return parts


def build_unissued_reference(reference):
    return {
        **reference,
        "reference_kind": "release_status",
        "catalog_status": "parsed_unissued",
        "catalog_numbers": [],
        "catalog_count": 0,
        "catalog_parse_reason": None,
        "release_status": "unissued",
        "catalog_number_presence": "unknown",
    }


def build_rejected_reference(reference):
    return {
        **reference,
        "reference_kind": "recording_status",
        "catalog_status": "parsed_rejected",
        "catalog_numbers": [],
        "catalog_count": 0,
        "catalog_parse_reason": None,
        "release_status": "unspecified",
        "recording_status": "rejected",
        "catalog_number_presence": "unknown",
    }


def find_context_review_reason(reference):
    label = reference.get("label")
    remainder = reference.get("remainder_raw")

    if not isinstance(remainder, str):
        return None

    if label != "Savoy":
        return None

    try:
        components = split_catalog_commas(
            remainder
        )

    except ValueError:
        return None

    for component in components:
        if component.casefold().startswith(
            "jazz "
        ):
            return (
                "Possible abbreviated Savoy Jazz "
                "label in catalog component"
            )

    return None


def parse_mixed_catalog_component(
    label,
    component,
    patterns,
    slash_rules,
):
    number, error, validation = (
        parse_comma_component(
            label,
            component,
            patterns,
            include_validation=True,
        )
    )

    if error is None:
        return {
            "component_raw": component,
            "catalog_status": "parsed",
            "catalog_numbers": [number],
            "catalog_count": 1,
            "catalog_parse_reason": None,
        }

    result = {
        "component_raw": component,
        "catalog_status": "review_required",
        "catalog_numbers": [],
        "catalog_count": 0,
        "catalog_parse_reason": error,
    }

    if validation is not None:
        result["catalog_validation"] = (
            validation
        )

    if error != (
        "Component status: deferred; "
        "reason: Slash notation"
    ):
        return result

    synthetic_part = {
        "part_raw": f"{label} {component}",
    }

    labeled = parse_label(
        synthetic_part,
        patterns,
    )

    if (
        labeled["status"] != "matched"
        or labeled["label"] != label
        or labeled["remainder_raw"] != component
    ):
        return {
            **result,
            "catalog_parse_reason": (
                "Slash component label or "
                "remainder changed"
            ),
        }

    inspected = analyze_catalog_result(
        labeled
    )

    single = parse_single_catalog(
        inspected,
        patterns,
    )

    qualified = parse_catalog_qualifier(
        single,
        patterns,
    )

    parsed = parse_catalog_slash(
        qualified,
        slash_rules,
        patterns,
    )

    return {
        **parsed,
        "component_raw": component,
    }


def parse_mixed_catalog(
    result,
    patterns,
    slash_rules,
):
    if (
        result["catalog_status"] != "deferred"
        or result["catalog_parse_reason"]
        != "Comma notation"
    ):
        return result

    remainder = result["remainder_raw"]

    if "/" not in remainder:
        return result

    try:
        components = split_catalog_commas(
            remainder
        )

    except ValueError as error:
        return require_review(
            result,
            str(error),
        )

    if len(components) < 2:
        return require_review(
            result,
            "Expected multiple comma components",
        )

    label = result["label"]

    component_results = []
    numbers = []
    errors = []

    for component_number, component in enumerate(
        components,
        start=1,
    ):
        parsed = parse_mixed_catalog_component(
            label,
            component,
            patterns,
            slash_rules,
        )

        component_result = {
            **parsed,
            "component_number": component_number,
        }

        component_results.append(
            component_result
        )

        status = parsed["catalog_status"]

        if status not in {
            "parsed",
            "parsed_slash",
        }:
            error = {
                "component_number": component_number,
                "component_raw": component,
                "status": status,
                "reason": parsed.get(
                    "catalog_parse_reason"
                ),
            }

            for field in (
                "catalog_validation",
                "slash_rule_status",
                "slash_evidence_status",
                "slash_candidate_errors",
            ):
                if field in parsed:
                    error[field] = deepcopy(
                        parsed[field]
                    )

            errors.append(error)

            continue

        component_numbers = parsed[
            "catalog_numbers"
        ]

        if (
            not component_numbers
            or parsed["catalog_count"]
            != len(component_numbers)
        ):
            errors.append({
                "component_number": component_number,
                "component_raw": component,
                "status": "review_required",
                "reason": (
                    "Inconsistent component "
                    "catalog count"
                ),
            })

            continue

        numbers.extend(
            deepcopy(component_numbers)
        )

    parsed = {
        **result,
        "mixed_catalog": True,
        "comma_components_raw": components,
        "mixed_component_results": (
            component_results
        ),
        "comma_component_errors": errors,
        "catalog_numbers": [],
        "catalog_count": 0,
    }

    if errors:
        return require_review(
            parsed,
            "One or more mixed catalog "
            "components could not be parsed",
        )

    return {
        **parsed,
        "catalog_status": "parsed_multiple",
        "catalog_numbers": numbers,
        "catalog_count": len(numbers),
        "catalog_parse_reason": None,
    }


def parse_release_reference(
    reference,
    patterns,
    slash_rules,
):
    raw = reference["part_raw"]

    if not raw:
        return require_review(
            reference,
            "Empty release reference",
        )

    if raw.casefold() in UNISSUED_NOTATIONS:
        return build_unissued_reference(
            reference
        )

    if raw.casefold() in REJECTED_NOTATIONS:
        return build_rejected_reference(
            reference
        )

    labeled = parse_label(
        reference,
        patterns,
    )

    if labeled["status"] != "matched":
        return require_review(
            labeled,
            "Release reference label "
            "could not be resolved",
        )

    remainder = labeled.get(
        "remainder_raw"
    )

    if (
        isinstance(remainder, str)
        and remainder.casefold()
        in UNISSUED_NOTATIONS
    ):
        return build_unissued_reference(
            labeled
        )

    if (
        isinstance(remainder, str)
        and "rejected" in remainder.casefold()
    ):
        return require_review(
            labeled,
            "Rejected notation mixed with "
            "label or catalog information",
        )

    context_reason = (
        find_context_review_reason(labeled)
    )

    if context_reason is not None:
        return require_review(
            labeled,
            context_reason,
        )

    inspected = analyze_catalog_result(
        labeled
    )

    parsed = parse_single_catalog(
        inspected,
        patterns,
    )

    parsed = parse_catalog_qualifier(
        parsed,
        patterns,
    )

    parsed = parse_mixed_catalog(
        parsed,
        patterns,
        slash_rules,
    )

    parsed = parse_catalog_comma(
        parsed,
        patterns,
    )

    parsed = parse_catalog_slash(
        parsed,
        slash_rules,
        patterns,
    )

    parsed = parse_catalog_numberless(
        parsed
    )

    parsed = parse_catalog_title_reference(
        parsed
    )

    status = parsed["catalog_status"]

    if status == "parsed_numberless":
        reference_kind = "numberless"

    elif status == "parsed_title_reference":
        reference_kind = "title_reference"

    elif status in STRUCTURED_STATUSES:
        reference_kind = "catalog_number"

    else:
        reference_kind = "unresolved"

    return {
        **parsed,
        "reference_kind": reference_kind,
    }


def parse_recording_release(
    recording,
    patterns,
    slash_rules,
):
    raw = recording["releases_raw"]

    field_status = classify_release_field(
        raw
    )

    result = {
        **recording,
        "release_field_status": field_status,
        "release_parse_status": field_status,
        "release_references": [],
        "release_reference_count": 0,
        "resolved_reference_count": 0,
        "unresolved_reference_count": 0,
        "release_parse_reason": None,
    }

    if field_status != "text":
        return result

    try:
        parts = split_release_references(
            raw
        )

    except ValueError as error:
        reference = build_reference(
            recording,
            1,
            raw,
        )

        result.update({
            "release_parse_status": (
                "review_required"
            ),
            "release_references": [
                require_review(
                    reference,
                    str(error),
                )
            ],
            "release_reference_count": 1,
            "unresolved_reference_count": 1,
            "release_parse_reason": str(error),
        })

        return result

    references = []

    for part_number, part in enumerate(
        parts,
        start=1,
    ):
        reference = build_reference(
            recording,
            part_number,
            part,
        )

        parsed = parse_release_reference(
            reference,
            patterns,
            slash_rules,
        )

        references.append(parsed)

    resolved_count = sum(
        reference["catalog_status"]
        in RESOLVED_REFERENCE_STATUSES
        for reference in references
    )

    unresolved_count = (
        len(references) - resolved_count
    )

    if unresolved_count == 0:
        parse_status = "parsed"

    elif resolved_count > 0:
        parse_status = "partially_parsed"

    else:
        parse_status = "review_required"

    result.update({
        "release_parse_status": parse_status,
        "release_references": references,
        "release_reference_count": len(
            references
        ),
        "resolved_reference_count": (
            resolved_count
        ),
        "unresolved_reference_count": (
            unresolved_count
        ),
    })

    return result


def parse_recording_releases(
    recordings,
    patterns,
    slash_rules,
):
    return [
        parse_recording_release(
            recording,
            patterns,
            slash_rules,
        )
        for recording in recordings
    ]


def resolve_recording_release_contexts(
    results,
    context_index,
    patterns,
):
    resolved_results = []

    for result in results:
        references = result["release_references"]

        resolved_references = [
            resolve_release_context(
                reference,
                context_index,
                patterns,
            )
            for reference in references
        ]

        if resolved_references == references:
            resolved_results.append(result)
            continue

        resolved_count = sum(
            reference["catalog_status"]
            in RESOLVED_REFERENCE_STATUSES
            for reference in resolved_references
        )

        reference_count = len(
            resolved_references
        )

        unresolved_count = (
            reference_count - resolved_count
        )

        if unresolved_count == 0:
            status = "parsed"

        elif resolved_count:
            status = "partially_parsed"

        else:
            status = "review_required"

        resolved_results.append({
            **result,
            "release_references": (
                resolved_references
            ),
            "release_reference_count": (
                reference_count
            ),
            "resolved_reference_count": (
                resolved_count
            ),
            "unresolved_reference_count": (
                unresolved_count
            ),
            "release_parse_status": status,
        })

    return resolved_results


def print_summary(results):
    field_statuses = Counter(
        result["release_field_status"]
        for result in results
    )

    parse_statuses = Counter(
        result["release_parse_status"]
        for result in results
    )

    references = [
        reference
        for result in results
        for reference in result[
            "release_references"
        ]
    ]

    reference_statuses = Counter(
        reference["catalog_status"]
        for reference in references
    )

    resolved_count = sum(
        reference["catalog_status"]
        in RESOLVED_REFERENCE_STATUSES
        for reference in references
    )

    catalog_count = sum(
        reference["catalog_count"]
        for reference in references
    )

    print("=== RECORDING RELEASE SUMMARY ===")
    print(f"Recording rows: {len(results)}")
    print(f"Text fields: {field_statuses['text']}")
    print(f"Dash fields: {field_statuses['dash']}")
    print(f"Empty fields: {field_statuses['empty']}")

    print()
    print("=== RECORDING PARSE STATUSES ===")

    for status, count in sorted(
        parse_statuses.items()
    ):
        print(f"{status}: {count}")

    print()
    print("=== REFERENCE STATUSES ===")

    for status, count in sorted(
        reference_statuses.items()
    ):
        print(f"{status}: {count}")

    print()
    print("=== REFERENCE TOTALS ===")
    print(f"Total references: {len(references)}")
    print(f"Resolved references: {resolved_count}")
    print(
        "Unresolved references:",
        len(references) - resolved_count,
    )
    print(f"Catalog numbers: {catalog_count}")

    if references:
        rate = (
            resolved_count
            / len(references)
            * 100
        )

        print(f"Structured reference rate: {rate:.2f}%")


def print_unresolved_references(results):
    print()
    print("=== UNRESOLVED REFERENCES ===")

    for result in results:
        for reference in result[
            "release_references"
        ]:
            if (
                reference["catalog_status"]
                in RESOLVED_REFERENCE_STATUSES
            ):
                continue

            print()
            print(
                "Identity:",
                get_recording_identity(result),
            )
            print(
                "Reference:",
                reference["reference_number"],
            )
            print(
                "Matrix:",
                repr(result["matrix_raw"]),
            )
            print(
                "Title:",
                repr(result["title_raw"]),
            )
            print(
                "Field:",
                repr(result["releases_raw"]),
            )
            print(
                "Part:",
                repr(reference["part_raw"]),
            )
            print(
                "Label:",
                repr(reference.get("label")),
            )
            print(
                "Status:",
                reference["catalog_status"],
            )
            print(
                "Reason:",
                reference["catalog_parse_reason"],
            )

            if reference.get(
                "comma_component_errors"
            ):
                print(
                    "Comma errors:",
                    reference[
                        "comma_component_errors"
                    ],
                )


def validate_results(
    recordings,
    results,
    original_snapshot,
):
    references = [
        reference
        for result in results
        for reference in result[
            "release_references"
        ]
    ]

    field_counts = Counter(
        result["release_field_status"]
        for result in results
    )

    reference_identities = [
        (
            *get_recording_identity(reference),
            reference["reference_number"],
        )
        for reference in references
    ]

    checks = {
        "Input recordings unchanged": (
            recordings == original_snapshot
        ),
        "Recording count preserved": (
            len(recordings) == len(results)
        ),
        "Recording identities preserved": (
            [
                get_recording_identity(recording)
                for recording in recordings
            ]
            == [
                get_recording_identity(result)
                for result in results
            ]
        ),
        "Original recording fields preserved": (
            all(
                all(
                    key in result
                    and result[key] == value
                    for key, value
                    in recording.items()
                )
                for recording, result
                in zip(recordings, results)
            )
        ),
        "Expected text fields": (
            field_counts["text"] == 672
        ),
        "Expected dash fields": (
            field_counts["dash"] == 513
        ),
        "Expected empty fields": (
            field_counts["empty"] == 18
        ),
        "No inferred dash or empty references": (
            all(
                not result["release_references"]
                for result in results
                if result["release_field_status"]
                in {"dash", "empty"}
            )
        ),
        "Reference counts consistent": (
            all(
                result["release_reference_count"]
                == len(result["release_references"])
                for result in results
            )
        ),
        "Resolved counts consistent": (
            all(
                result["resolved_reference_count"]
                + result["unresolved_reference_count"]
                == result["release_reference_count"]
                for result in results
            )
        ),
        "Reference identities unique": (
            len(reference_identities)
            == len(set(reference_identities))
        ),
        "Reference parent identities preserved": (
            all(
                get_recording_identity(reference)
                == get_recording_identity(result)
                for result in results
                for reference in result[
                    "release_references"
                ]
            )
        ),
        "Reference order preserved": (
            all(
                [
                    reference["reference_number"]
                    for reference in result[
                        "release_references"
                    ]
                ]
                == list(
                    range(
                        1,
                        result["release_reference_count"]
                        + 1,
                    )
                )
                for result in results
            )
        ),
        "Original release text reconstructable": (
            all(
                ";".join(
                    reference["reference_raw"]
                    for reference in result[
                        "release_references"
                    ]
                )
                == result["releases_raw"]
                for result in results
                if result["release_field_status"]
                == "text"
            )
        ),
        "Catalog counts consistent": (
            all(
                reference["catalog_count"]
                == len(reference["catalog_numbers"])
                for reference in references
            )
        ),
        "No unresolved catalog adoption": (
            all(
                not reference["catalog_numbers"]
                for reference in references
                if reference["catalog_status"]
                not in RESOLVED_REFERENCE_STATUSES
            )
        ),
        "Expected unissued references": (
            sum(
                reference["catalog_status"]
                == "parsed_unissued"
                for reference in references
            ) == 4
        ),
        "Expected numberless references": (
            sum(
                reference["catalog_status"]
                == "parsed_numberless"
                for reference in references
            ) == 4
        ),
        "Expected title references": (
            sum(
                reference["catalog_status"]
                == "parsed_title_reference"
                for reference in references
            ) == 3
        ),
        "Expected rejected references": (
            sum(
                reference["catalog_status"]
                == "parsed_rejected"
                for reference in references
            ) == 1
        ),
        "Rejected reference identity preserved": (
            [
                (
                    *get_recording_identity(reference),
                    reference["reference_number"],
                )
                for reference in references
                if reference["catalog_status"]
                == "parsed_rejected"
            ]
            == [
                ("500600", 3, 1, 1, 1),
            ]
        ),
        "Rejected reference semantics preserved": (
            all(
                reference["part_raw"].casefold()
                in REJECTED_NOTATIONS
                and reference["reference_kind"]
                == "recording_status"
                and reference["recording_status"]
                == "rejected"
                and reference["release_status"]
                == "unspecified"
                and reference["label"] is None
                and reference["catalog_numbers"] == []
                and reference["catalog_count"] == 0
                and reference["catalog_parse_reason"]
                is None
                and reference["catalog_number_presence"]
                == "unknown"
                for reference in references
                if reference["catalog_status"]
                == "parsed_rejected"
            )
        ),
        "Unissued and rejected remain distinct": (
            all(
                reference["release_status"]
                == "unissued"
                and reference.get("recording_status")
                != "rejected"
                for reference in references
                if reference["catalog_status"]
                == "parsed_unissued"
            )
        ),
        "Expected context-resolved references": (
            sum(
                reference.get("context_status")
                == "matched"
                for reference in references
            ) == 4
        ),
        "Expected context catalog count": (
            sum(
                reference["catalog_count"]
                for reference in references
                if reference.get("context_status")
                == "matched"
            ) == 14
        ),
        "Context catalog labels preserved": (
            all(
                number.get("label")
                in {"Savoy", "Savoy Jazz"}
                for reference in references
                if reference.get("context_status")
                == "matched"
                for number in reference[
                    "catalog_numbers"
                ]
            )
        ),
        "Context evidence present": (
            all(
                bool(number.get("context_evidence"))
                for reference in references
                if reference.get("context_status")
                == "matched"
                for number in reference[
                    "catalog_numbers"
                ]
            )
        ),
        "Context evidence remains same-session": (
            all(
                evidence["source_id"]
                == reference["source_id"]
                and evidence["label"]
                == number["label"]
                and evidence["catalog_number_raw"]
                == number["catalog_number_raw"]
                for reference in references
                if reference.get("context_status")
                == "matched"
                for number in reference[
                    "catalog_numbers"
                ]
                for evidence in number[
                    "context_evidence"
                ]
            )
        ),
        "Context evidence not externally verified": (
            all(
                reference.get(
                    "external_identity_verified"
                ) is False
                for reference in references
                if reference.get("context_status")
                == "matched"
            )
        ),
    }

    print()
    print("=== INTEGRITY CHECK ===")

    for name, passed in checks.items():
        print(
            f"{name}: "
            f"{'OK' if passed else 'FAIL'}"
        )

    print()
    print(
        f"Passed checks: "
        f"{sum(checks.values())}/{len(checks)}"
    )

    print(
        f"RESULT: "
        f"{'OK' if all(checks.values()) else 'FAIL'}"
    )

    if not all(checks.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    raise SystemExit("This module is an analysis library. Use python -m common_json --help.")
