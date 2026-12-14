import re
from collections import Counter, defaultdict








NUMERIC_SLASH_PATTERN = re.compile(
    r"(?P<prefix>.*?)"
    r"(?P<numbers>[0-9]+"
    r"(?:/[0-9]+)+)"
)

PREFIX_SLASH_PATTERN = re.compile(
    r"(?P<prefixes>"
    r"[A-Za-z][A-Za-z0-9]*"
    r"(?:/[A-Za-z][A-Za-z0-9]*)+"
    r")"
    r"(?P<suffix>-[0-9]+)"
)


SLASH_TYPES = {
    "abbreviated_numeric_sequence",
    "equal_width_numeric_pair",
    "abbreviated_numeric_pair",
    "shared_suffix_prefixes",
    "unclassified_slash",
}


def is_slash_target(result):
    return (
        result["catalog_status"] == "deferred"
        and result["catalog_parse_reason"]
        == "Slash notation"
    )


def analyze_slash_result(result):
    body = result.get(
        "identifier_body_candidate"
    ) or ""

    inspection = {
        **result,
        "slash_type": "unclassified_slash",
        "slash_count": body.count("/"),
        "slash_components": body.split("/"),
        "slash_prefix_raw": None,
        "slash_suffix_raw": None,
        "slash_numeric_tokens": [],
        "slash_numeric_widths": [],
        "slash_prefix_tokens": [],
        "slash_review_reasons": [],
        "slash_semantics_verified": False,
    }

    if result["review_reasons_catalog"]:
        inspection[
            "slash_review_reasons"
        ].append(
            "Previous catalog inspection "
            "requires review"
        )
        return inspection

    if not body or "/" not in body:
        inspection[
            "slash_review_reasons"
        ].append(
            "Missing slash notation"
        )
        return inspection

    if "," in body or ";" in body:
        inspection[
            "slash_review_reasons"
        ].append(
            "Mixed separator notation"
        )
        return inspection

    if any(
        not component.strip()
        for component in body.split("/")
    ):
        inspection[
            "slash_review_reasons"
        ].append(
            "Empty slash component"
        )
        return inspection

    # Numeric notation.

    numeric_match = (
        NUMERIC_SLASH_PATTERN.fullmatch(body)
    )

    if numeric_match is not None:
        prefix = numeric_match.group(
            "prefix"
        )

        numbers = numeric_match.group(
            "numbers"
        ).split("/")

        widths = [
            len(number)
            for number in numbers
        ]

        inspection[
            "slash_prefix_raw"
        ] = prefix

        inspection[
            "slash_numeric_tokens"
        ] = numbers

        inspection[
            "slash_numeric_widths"
        ] = widths

        if any(
            width > widths[0]
            for width in widths[1:]
        ):
            inspection[
                "slash_review_reasons"
            ].append(
                "Later numeric component "
                "is wider than the first"
            )
            return inspection

        if (
            len(numbers) >= 3
            and all(
                width < widths[0]
                for width in widths[1:]
            )
        ):
            inspection[
                "slash_type"
            ] = (
                "abbreviated_numeric_sequence"
            )

            inspection[
                "slash_review_reasons"
            ].append(
                "Abbreviated numeric sequence; "
                "release structure not verified"
            )

            return inspection

        if (
            len(numbers) == 2
            and widths[0] == widths[1]
        ):
            inspection[
                "slash_type"
            ] = (
                "equal_width_numeric_pair"
            )

            inspection[
                "slash_review_reasons"
            ].append(
                "Separate releases or "
                "multi-disc release not verified"
            )

            return inspection

        if (
            len(numbers) == 2
            and widths[1] < widths[0]
        ):
            inspection[
                "slash_type"
            ] = (
                "abbreviated_numeric_pair"
            )

            inspection[
                "slash_review_reasons"
            ].append(
                "Numeric pair or range "
                "not verified"
            )

            return inspection

    # Prefix alternatives with a shared suffix.

    prefix_match = (
        PREFIX_SLASH_PATTERN.fullmatch(body)
    )

    if prefix_match is not None:
        prefixes = prefix_match.group(
            "prefixes"
        ).split("/")

        suffix = prefix_match.group(
            "suffix"
        )

        inspection[
            "slash_type"
        ] = "shared_suffix_prefixes"

        inspection[
            "slash_prefix_tokens"
        ] = prefixes

        inspection[
            "slash_suffix_raw"
        ] = suffix

        inspection[
            "slash_review_reasons"
        ].append(
            "Shared suffix notation; "
            "release variants not verified"
        )

        return inspection

    inspection[
        "slash_review_reasons"
    ].append(
        "Unsupported slash structure"
    )

    return inspection


def analyze_slash_results(results):
    return [
        analyze_slash_result(result)
        for result in results
        if is_slash_target(result)
    ]


def print_counter(title, values):
    counter = Counter(values)

    print(f"\n--- {title} ---")
    print(f"Unique values: {len(counter)}")

    for value, count in counter.most_common():
        print(f"{count:5d}  {value}")


def print_summary(results, inspections):
    print("=== CATALOG SLASH INSPECTION ===")

    print(
        "Identifier parts: "
        f"{len(results)}"
    )

    print(
        "Slash targets: "
        f"{len(inspections)}"
    )

    print(
        "Unique slash identifiers: "
        f"{len({r['part_raw'] for r in inspections})}"
    )

    classified = sum(
        result["slash_type"]
        != "unclassified_slash"
        for result in inspections
    )

    print(f"Structurally classified: {classified}")

    print(
        "Unclassified: "
        f"{len(inspections) - classified}"
    )

    print(
        "Semantically verified: "
        f"{sum(r['slash_semantics_verified'] for r in inspections)}"
    )

    print_counter(
        "SLASH TYPES",
        [
            result["slash_type"]
            for result in inspections
        ],
    )

    print_counter(
        "SLASH COUNTS",
        [
            result["slash_count"]
            for result in inspections
        ],
    )

    print_counter(
        "LABELS",
        [
            result["label"]
            for result in inspections
        ],
    )

    print_counter(
        "REVIEW REASONS",
        [
            reason
            for result in inspections
            for reason in result[
                "slash_review_reasons"
            ]
        ],
    )


def print_details(inspections):
    grouped = defaultdict(list)

    for result in inspections:
        grouped[
            result["part_raw"]
        ].append(result)

    print("\n=== SLASH IDENTIFIER DETAILS ===")

    for part_raw, group in sorted(
        grouped.items()
    ):
        result = group[0]

        print(f"\nOccurrences: {len(group)}")

        print(
            f"  Original: {part_raw!r}"
        )

        print(
            f"  Label: {result['label']!r}"
        )

        print(
            "  Remainder: "
            f"{result['remainder_raw']!r}"
        )

        print(
            "  Body: "
            f"{result['identifier_body_candidate']!r}"
        )

        print(
            "  Regions: "
            f"{result['region_tokens']!r}"
        )

        print(
            "  Annotations: "
            f"{result['annotation_tokens']!r}"
        )

        print(
            "  Slash type: "
            f"{result['slash_type']}"
        )

        print(
            "  Slash count: "
            f"{result['slash_count']}"
        )

        print(
            "  Components: "
            f"{result['slash_components']!r}"
        )

        print(
            "  Prefix: "
            f"{result['slash_prefix_raw']!r}"
        )

        print(
            "  Suffix: "
            f"{result['slash_suffix_raw']!r}"
        )

        print(
            "  Numeric tokens: "
            f"{result['slash_numeric_tokens']!r}"
        )

        print(
            "  Numeric widths: "
            f"{result['slash_numeric_widths']!r}"
        )

        print(
            "  Prefix tokens: "
            f"{result['slash_prefix_tokens']!r}"
        )

        print(
            "  Review reasons: "
            f"{result['slash_review_reasons']!r}"
        )

        print(
            "  Semantics verified: "
            f"{result['slash_semantics_verified']}"
        )

        print("  Source occurrences:")

        for occurrence in group:
            print(
                "    "
                f"Session: {occurrence['source_id']}; "
                f"Block: {occurrence['block_number']}; "
                f"Line: {occurrence['line_number']}; "
                f"Part: {occurrence['part_number']}"
            )


def get_identity(result):
    return (
        result["source_id"],
        result["block_number"],
        result["line_number"],
        result["part_number"],
    )


def validate_results(results, inspections):
    targets = [
        result
        for result in results
        if is_slash_target(result)
    ]

    checks = {}

    checks["Slash target count"] = (
        len(targets) == len(inspections)
    )

    checks["Slash identities unique"] = (
        len({
            get_identity(result)
            for result in inspections
        }) == len(inspections)
    )

    checks["Slash target order preserved"] = (
        [
            get_identity(result)
            for result in targets
        ]
        ==
        [
            get_identity(result)
            for result in inspections
        ]
    )

    checks["Original fields preserved"] = all(
        all(
            inspected.get(key) == value
            for key, value in original.items()
        )
        for original, inspected
        in zip(targets, inspections)
    )

    checks["Slash types valid"] = all(
        result["slash_type"] in SLASH_TYPES
        for result in inspections
    )

    checks["Slash counts consistent"] = all(
        result["slash_count"]
        ==
        result[
            "identifier_body_candidate"
        ].count("/")
        for result in inspections
    )

    checks["Slash components reconstruct body"] = all(
        "/".join(
            result["slash_components"]
        )
        ==
        result["identifier_body_candidate"]
        for result in inspections
    )

    checks["Numeric widths consistent"] = all(
        result["slash_numeric_widths"]
        ==
        [
            len(token)
            for token in result[
                "slash_numeric_tokens"
            ]
        ]
        for result in inspections
    )

    numeric_results = [
        result
        for result in inspections
        if result["slash_type"] in {
            "abbreviated_numeric_sequence",
            "equal_width_numeric_pair",
            "abbreviated_numeric_pair",
        }
    ]

    checks["Numeric notation reconstructs body"] = all(
        result["slash_prefix_raw"]
        + "/".join(
            result["slash_numeric_tokens"]
        )
        ==
        result["identifier_body_candidate"]
        for result in numeric_results
    )

    prefix_results = [
        result
        for result in inspections
        if result["slash_type"]
        == "shared_suffix_prefixes"
    ]

    checks["Prefix notation reconstructs body"] = all(
        "/".join(
            result["slash_prefix_tokens"]
        )
        + result["slash_suffix_raw"]
        ==
        result["identifier_body_candidate"]
        for result in prefix_results
    )

    checks["Catalog statuses unchanged"] = all(
        result["catalog_status"] == "deferred"
        for result in inspections
    )

    checks["No catalog numbers generated"] = all(
        result["catalog_count"] == 0
        and result["catalog_numbers"] == []
        for result in inspections
    )

    checks["No semantic assumptions accepted"] = all(
        result["slash_semantics_verified"]
        is False
        for result in inspections
    )

    checks["Review reasons present"] = all(
        bool(result["slash_review_reasons"])
        for result in inspections
    )

    signatures = defaultdict(set)

    for result in inspections:
        signature = (
            result["slash_type"],
            result["slash_prefix_raw"],
            result["slash_suffix_raw"],
            tuple(result["slash_numeric_tokens"]),
            tuple(result["slash_numeric_widths"]),
            tuple(result["slash_prefix_tokens"]),
        )

        signatures[
            result["part_raw"]
        ].add(signature)

    checks["Repeated identifiers consistent"] = all(
        len(values) == 1
        for values in signatures.values()
    )

    print("\n=== INTEGRITY CHECK ===")

    for name, passed in checks.items():
        print(
            f"{name}: "
            f"{'OK' if passed else 'FAIL'}"
        )

    if not all(checks.values()):
        raise AssertionError(
            "Slash inspection integrity "
            "check failed"
        )


if __name__ == "__main__":
    raise SystemExit("This module is an analysis library. Use python -m common_json --help.")
