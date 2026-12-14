import re
from collections import Counter, defaultdict



from jdl.catalog.catalog_number_analysis import (
    analyze_catalog_result,
)

from jdl.catalog.parse_labels import (
    parse_label,
)

from jdl.catalog.parse_catalog_numbers import (
    parse_single_catalog,
)

from jdl.catalog.parse_catalog_qualifiers import (
    parse_catalog_qualifiers,
)


PARSED_STATUSES = {
    "parsed_single",
    "parsed_qualified",
    "parsed_multiple",
}

VALID_STATUSES = PARSED_STATUSES | {
    "deferred",
    "review_required",
}

LEADING_ZERO_PATTERN = re.compile(
    r"(?<![0-9])0[0-9]+"
)

IDENTITY_FIELDS = (
    "source_id",
    "block_number",
    "line_number",
    "part_number",
)


def split_catalog_commas(text):
    parts = []
    current = []
    depth = 0

    for character in text:
        if character == "(":
            depth += 1

        elif character == ")":
            depth -= 1

            if depth < 0:
                raise ValueError(
                    "Unbalanced closing parenthesis"
                )

        if character == "," and depth == 0:
            part = "".join(current).strip()

            if not part:
                raise ValueError(
                    "Empty comma-separated component"
                )

            parts.append(part)
            current.clear()

        else:
            current.append(character)

    if depth != 0:
        raise ValueError(
            "Unbalanced parentheses"
        )

    part = "".join(current).strip()

    if not part:
        raise ValueError(
            "Empty final comma-separated component"
        )

    parts.append(part)

    return parts


def parse_comma_component(
    label,
    component,
    patterns,
    *,
    include_validation=False,
):
    def build_result(
        number,
        error,
        validation=None,
    ):
        if include_validation:
            return number, error, validation

        return number, error

    # Check for an unexpected label before
    # attaching the shared label.

    label_candidate_text = component

    region_match = re.match(
        r"^\((?:E|F|D|G|It|J|US|Swd|Sp|Eu)\)\s*",
        label_candidate_text,
    )

    if region_match is not None:
        label_candidate_text = (
            label_candidate_text[
                region_match.end():
            ].strip()
        )

    component_label_result = parse_label(
        {
            "part_raw": label_candidate_text,
        },
        patterns,
    )

    detected_label = (
        component_label_result.get("label")
    )

    if (
        detected_label is not None
        and detected_label != label
    ):
        return build_result(
            None,
            (
                "Unexpected label candidate "
                "in comma component: "
                f"{detected_label!r}; "
                f"expected shared label: {label!r}"
            ),
        )

    # Continue with the existing parser.

    synthetic_part = {
        "part_raw": f"{label} {component}",
    }

    label_result = parse_label(
        synthetic_part,
        patterns,
    )

    if label_result["status"] != "matched":
        return build_result(
            None,
            "Component label could not be parsed",
        )

    if label_result["label"] != label:
        return build_result(
            None,
            "Component label changed",
        )

    if label_result["remainder_raw"] != component:
        return build_result(
            None,
            "Component remainder changed",
        )

    inspected = analyze_catalog_result(
        label_result
    )

    single = parse_single_catalog(
        inspected,
        patterns,
    )

    qualified = parse_catalog_qualifiers(
        [single],
        patterns,
    )[0]

    status = qualified["catalog_status"]

    if status not in {
        "parsed_single",
        "parsed_qualified",
    }:
        reason = qualified.get(
            "catalog_parse_reason"
        )

        return build_result(
            None,
            (
                f"Component status: {status}; "
                f"reason: {reason}"
            ),
            qualified.get("catalog_validation"),
        )

    numbers = qualified["catalog_numbers"]

    if len(numbers) != 1:
        return build_result(
            None,
            (
                "Component did not produce "
                "exactly one catalog number"
            ),
        )

    return build_result(
        dict(numbers[0]),
        None,
    )


def parse_catalog_comma(result, patterns):
    if (
        result["catalog_status"] != "deferred"
        or result["catalog_parse_reason"]
        != "Comma notation"
    ):
        return result

    parsed = {
        **result,
        "catalog_numbers": [],
        "catalog_count": 0,
        "comma_components_raw": [],
        "comma_component_errors": [],
    }

    text = result["remainder_raw"]
    label = result["label"]

    try:
        components = split_catalog_commas(
            text
        )

    except ValueError as error:
        parsed["catalog_status"] = (
            "review_required"
        )

        parsed["catalog_parse_reason"] = (
            str(error)
        )

        return parsed

    parsed["comma_components_raw"] = (
        components
    )

    if len(components) < 2:
        parsed["catalog_status"] = (
            "review_required"
        )

        parsed["catalog_parse_reason"] = (
            "Expected multiple comma components"
        )

        return parsed

    numbers = []
    errors = []

    for component_number, component in enumerate(
        components,
        start=1,
    ):
        number, error, validation = (
            parse_comma_component(
                label,
                component,
                patterns,
                include_validation=True,
            )
        )

        if error is not None:
            component_error = {
                "component_number": (
                    component_number
                ),
                "component_raw": component,
                "reason": error,
            }

            if validation is not None:
                component_error[
                    "catalog_validation"
                ] = validation

            errors.append(component_error)

            continue

        numbers.append(number)

    if errors:
        parsed["catalog_status"] = (
            "review_required"
        )

        parsed["catalog_parse_reason"] = (
            "One or more comma components "
            "could not be parsed"
        )

        parsed["comma_component_errors"] = (
            errors
        )

        return parsed

    parsed["catalog_status"] = (
        "parsed_multiple"
    )

    parsed["catalog_numbers"] = numbers
    parsed["catalog_count"] = len(numbers)
    parsed["catalog_parse_reason"] = None

    return parsed


def parse_catalog_commas(results, patterns):
    return [
        parse_catalog_comma(
            result,
            patterns,
        )
        for result in results
    ]


def reconstruct_component(number):
    parts = []

    region = number["region_raw"]

    if region is not None:
        parts.append(f"({region})")

    parts.append(
        number["catalog_number_raw"]
    )

    for annotation in number[
        "annotations_raw"
    ]:
        parts.append(
            f"({annotation})"
        )

    return " ".join(parts)


def normalize_whitespace(text):
    return " ".join(text.split())


def get_identity(result):
    return tuple(
        result[field]
        for field in IDENTITY_FIELDS
    )


def is_comma_target(result):
    return (
        result["catalog_status"] == "deferred"
        and result["catalog_parse_reason"]
        == "Comma notation"
    )


def print_counter(title, counter):
    print(f"\n--- {title} ---")
    print(f"Unique values: {len(counter)}")

    for value, count in counter.most_common():
        print(f"{count:5}  {value}")


def print_summary(results):
    statuses = Counter(
        result["catalog_status"]
        for result in results
    )

    parsed_count = sum(
        statuses[status]
        for status in PARSED_STATUSES
    )

    total = len(results)

    rate = (
        parsed_count / total * 100
        if total
        else 0.0
    )

    multiple = [
        result
        for result in results
        if result["catalog_status"]
        == "parsed_multiple"
    ]

    print("=== CATALOG COMMA PARSING ===")

    print(f"Identifier parts: {total}")

    print(
        "Parsed single: "
        f"{statuses['parsed_single']}"
    )

    print(
        "Parsed qualified: "
        f"{statuses['parsed_qualified']}"
    )

    print(
        "Parsed multiple: "
        f"{statuses['parsed_multiple']}"
    )

    print(f"Total parsed: {parsed_count}")

    print(
        f"Deferred: {statuses['deferred']}"
    )

    print(
        "Review required: "
        f"{statuses['review_required']}"
    )

    print(f"Parsing rate: {rate:.2f}%")

    print(
        "Catalog numbers from comma notation: "
        f"{sum(len(r['catalog_numbers']) for r in multiple)}"
    )

    print(
        "Total extracted catalog numbers: "
        f"{sum(len(r['catalog_numbers']) for r in results)}"
    )

    print_counter(
        "CATALOG STATUSES",
        statuses,
    )

    print_counter(
        "MULTIPLE CATALOG COUNTS",
        Counter(
            len(result["catalog_numbers"])
            for result in multiple
        ),
    )

    print_counter(
        "DEFERRED REASONS",
        Counter(
            result["catalog_parse_reason"]
            for result in results
            if result["catalog_status"]
            == "deferred"
        ),
    )

    print_counter(
        "REVIEW REASONS",
        Counter(
            result["catalog_parse_reason"]
            for result in results
            if result["catalog_status"]
            == "review_required"
        ),
    )


def print_results(results, status):
    selected = [
        result
        for result in results
        if result["catalog_status"] == status
    ]

    grouped = defaultdict(list)

    for result in selected:
        grouped[result["part_raw"]].append(
            result
        )

    print(f"\n=== {status.upper()} RESULTS ===")

    print(
        f"Occurrences: {len(selected)}"
    )

    print(
        f"Unique values: {len(grouped)}"
    )

    for original in sorted(
        grouped,
        key=str.casefold,
    ):
        group = grouped[original]
        result = group[0]

        print(f"\nOccurrences: {len(group)}")
        print(f"  Original: {original!r}")

        print(
            "  Remainder: "
            f"{result['remainder_raw']!r}"
        )

        print(
            "  Catalog status: "
            f"{result['catalog_status']}"
        )

        print(
            "  Catalog count: "
            f"{len(result['catalog_numbers'])}"
        )

        print(
            "  Components: "
            f"{result.get('comma_components_raw', [])!r}"
        )

        print(
            "  Catalog numbers: "
            f"{result['catalog_numbers']!r}"
        )

        print(
            "  Reason: "
            f"{result['catalog_parse_reason']!r}"
        )

        errors = result.get(
            "comma_component_errors",
            [],
        )

        if errors:
            print(
                f"  Component errors: {errors!r}"
            )


def validate_results(before, after):
    pairs = list(zip(before, after))

    multiple = [
        result
        for result in after
        if result["catalog_status"]
        == "parsed_multiple"
    ]

    mutable_fields = {
        "catalog_status",
        "catalog_numbers",
        "catalog_count",
        "catalog_parse_reason",
    }

    original_fields_preserved = all(
        all(
            new.get(key) == value
            for key, value in old.items()
            if key not in mutable_fields
        )
        for old, new in pairs
    )

    counts_consistent = all(
        (
            type(result["catalog_count"]) is int
            and result["catalog_count"]
            == len(result["catalog_numbers"])
            and (
                len(result["catalog_numbers"]) == 1
                if result["catalog_status"] in {
                    "parsed_single",
                    "parsed_qualified",
                }
                else len(result["catalog_numbers"]) >= 2
                if result["catalog_status"]
                == "parsed_multiple"
                else not result["catalog_numbers"]
            )
        )
        for result in after
    )

    reconstruction_valid = all(
        [
            normalize_whitespace(
                reconstruct_component(number)
            )
            for number in result[
                "catalog_numbers"
            ]
        ]
        ==
        [
            normalize_whitespace(component)
            for component in result[
                "comma_components_raw"
            ]
        ]
        for result in multiple
    )

    component_splits_valid = all(
        split_catalog_commas(
            result["remainder_raw"]
        )
        == result["comma_components_raw"]
        for result in multiple
    )

    leading_zeros_preserved = all(
        all(
            LEADING_ZERO_PATTERN.findall(
                component
            )
            ==
            LEADING_ZERO_PATTERN.findall(
                reconstruct_component(number)
            )
            for component, number in zip(
                result["comma_components_raw"],
                result["catalog_numbers"],
            )
        )
        for result in multiple
    )

    repeated_signatures = defaultdict(set)

    for result in after:
        signature = (
            result["catalog_status"],
            tuple(
                (
                    number["catalog_number_raw"],
                    number["region_raw"],
                    tuple(
                        number["annotations_raw"]
                    ),
                )
                for number in result[
                    "catalog_numbers"
                ]
            ),
            result["catalog_parse_reason"],
        )

        repeated_signatures[
            result["part_raw"]
        ].add(signature)

    checks = {
        "Identifier part count": (
            len(before) == len(after)
        ),

        "Identifier identities unique": (
            len({
                get_identity(result)
                for result in after
            }) == len(after)
        ),

        "Identifier order preserved": (
            [
                get_identity(result)
                for result in before
            ]
            ==
            [
                get_identity(result)
                for result in after
            ]
        ),

        "Original fields preserved": (
            original_fields_preserved
        ),

        "Catalog statuses valid": all(
            result["catalog_status"]
            in VALID_STATUSES
            for result in after
        ),

        "Catalog counts consistent": (
            counts_consistent
        ),

        "Non-target results unchanged": all(
            old == new
            for old, new in pairs
            if not is_comma_target(old)
        ),

        "Previously parsed results unchanged": all(
            old == new
            for old, new in pairs
            if old["catalog_status"]
            in PARSED_STATUSES
        ),

        "Comma targets accounted for": all(
            new["catalog_status"] in {
                "parsed_multiple",
                "review_required",
            }
            for old, new in pairs
            if is_comma_target(old)
        ),

        "Component counts consistent": all(
            len(result["comma_components_raw"])
            == len(result["catalog_numbers"])
            for result in multiple
        ),

        "Original component splits preserved": (
            component_splits_valid
        ),

        "Component reconstruction": (
            reconstruction_valid
        ),

        "Leading zero sequences preserved": (
            leading_zeros_preserved
        ),

        "No partial parsing results": all(
            not result["catalog_numbers"]
            for result in after
            if result["catalog_status"]
            == "review_required"
        ),

        "Deferred and review reasons present": all(
            bool(result["catalog_parse_reason"])
            for result in after
            if result["catalog_status"] in {
                "deferred",
                "review_required",
            }
        ),

        "Repeated identifiers consistent": all(
            len(signatures) == 1
            for signatures in (
                repeated_signatures.values()
            )
        ),
    }

    print("\n=== INTEGRITY CHECK ===")

    for name, passed in checks.items():
        print(
            f"{name}: "
            f"{'OK' if passed else 'FAIL'}"
        )

    if not all(checks.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    raise SystemExit("This module is an analysis library. Use python -m common_json --help.")
