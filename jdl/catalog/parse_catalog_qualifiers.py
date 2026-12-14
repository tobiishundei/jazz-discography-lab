import re
from collections import Counter, defaultdict



from jdl.catalog.parse_labels import (
    load_labels,
    build_label_patterns,
)
from jdl.catalog.validate_catalog_number import (
    validate_catalog_number,
)


REGION_CODES = frozenset({
    "E",
    "It",
    "F",
    "D",
    "J",
    "US",
    "G",
    "Swd",
    "Sp",
    "Eu",
})

ANNOTATION_PATTERN = re.compile(
    r"(?:alt\.(?:\s+[0-9]+)?|later)"
)

LEADING_REGION_PATTERN = re.compile(
    r"^\(([^()]+)\)\s*"
)

TRAILING_ANNOTATION_PATTERN = re.compile(
    r"\s*\(([^()]+)\)$"
)

TARGET_REASONS = frozenset({
    "Region notation",
    "Annotation notation",
})

PARSED_STATUSES = frozenset({
    "parsed_single",
    "parsed_qualified",
})


def require_review(result, reason):
    return {
        **result,
        "catalog_status": "review_required",
        "catalog_numbers": [],
        "catalog_count": 0,
        "catalog_parse_reason": reason,
    }


def parse_catalog_qualifier(result, patterns=None):
    if result["catalog_status"] != "deferred":
        return result

    if result["catalog_parse_reason"] not in TARGET_REASONS:
        return result

    remainder = result.get("remainder_raw")

    if not remainder:
        return require_review(
            result,
            "Missing identifier remainder",
        )

    if "," in remainder or "/" in remainder:
        return result

    if ";" in remainder:
        return require_review(
            result,
            "Unexpected semicolon",
        )

    body = remainder.strip()

    region = None
    annotations = []

    # Extract a leading region token.
    region_match = LEADING_REGION_PATTERN.match(body)

    if region_match is not None:
        region_candidate = region_match.group(1)

        if region_candidate not in REGION_CODES:
            return require_review(
                result,
                "Unknown leading region token",
            )

        region = region_candidate

        body = body[region_match.end():].strip()

    # Extract trailing annotation tokens.
    while True:
        annotation_match = (
            TRAILING_ANNOTATION_PATTERN.search(body)
        )

        if annotation_match is None:
            break

        annotation = annotation_match.group(1)

        if ANNOTATION_PATTERN.fullmatch(annotation) is None:
            return require_review(
                result,
                "Unknown trailing annotation token",
            )

        annotations.insert(0, annotation)

        body = body[:annotation_match.start()].strip()

    # Parentheses must not remain in the catalog body.
    if "(" in body or ")" in body:
        return require_review(
            result,
            "Unexpected remaining parentheses",
        )

    if region is None and not annotations:
        return require_review(
            result,
            "No supported qualifier found",
        )

    # Validate the extracted catalog number.
    if patterns is None:
        _, labels = load_labels()
        patterns = build_label_patterns(labels)

    validation = validate_catalog_number(
        result.get("label"),
        body,
        patterns,
    )

    if validation["validation_status"] != "accepted":
        reasons = "; ".join(
            f"{finding['code']}: {finding['reason']}"
            for finding in validation["findings"]
        )

        reviewed = require_review(
            result,
            f"Catalog validation failed: {reasons}",
        )

        reviewed["catalog_validation"] = validation

        return reviewed

    return {
        **result,
        "catalog_status": "parsed_qualified",
        "catalog_numbers": [
            {
                "catalog_number_raw": body,
                "region_raw": region,
                "annotations_raw": annotations,
            }
        ],
        "catalog_count": 1,
        "catalog_parse_reason": None,
    }


def parse_catalog_qualifiers(results, patterns=None):
    if patterns is None:
        _, labels = load_labels()
        patterns = build_label_patterns(labels)

    return [
        parse_catalog_qualifier(result, patterns)
        for result in results
    ]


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

    parsed = [
        result
        for result in results
        if result["catalog_status"] in PARSED_STATUSES
    ]

    qualified = [
        result
        for result in results
        if result["catalog_status"] == "parsed_qualified"
    ]

    deferred = [
        result
        for result in results
        if result["catalog_status"] == "deferred"
    ]

    reviews = [
        result
        for result in results
        if result["catalog_status"] == "review_required"
    ]

    print("=== CATALOG QUALIFIER PARSING ===")
    print(f"Identifier parts: {len(results)}")
    print(f"Parsed single: {statuses['parsed_single']}")
    print(f"Parsed qualified: {len(qualified)}")
    print(f"Total parsed: {len(parsed)}")
    print(f"Deferred: {len(deferred)}")
    print(f"Review required: {len(reviews)}")

    rate = (
        len(parsed) / len(results) * 100
        if results else 0
    )

    print(f"Parsing rate: {rate:.2f}%")

    print_counter(
        "CATALOG STATUSES",
        statuses,
    )

    print_counter(
        "REGION CODES",
        Counter(
            number["region_raw"]
            for result in qualified
            for number in result["catalog_numbers"]
            if number["region_raw"] is not None
        ),
    )

    print_counter(
        "ANNOTATIONS",
        Counter(
            annotation
            for result in qualified
            for number in result["catalog_numbers"]
            for annotation in number["annotations_raw"]
        ),
    )

    print_counter(
        "DEFERRED REASONS",
        Counter(
            result["catalog_parse_reason"]
            for result in deferred
        ),
    )

    print_counter(
        "REVIEW REASONS",
        Counter(
            result["catalog_parse_reason"]
            for result in reviews
        ),
    )


def print_results(results, status):
    grouped = defaultdict(list)

    for result in results:
        if result["catalog_status"] == status:
            grouped[result["part_raw"]].append(result)

    print(f"\n=== {status.upper()} RESULTS ===")

    print(
        "Occurrences:",
        sum(len(items) for items in grouped.values()),
    )

    print(f"Unique values: {len(grouped)}")

    for text, items in sorted(grouped.items()):
        result = items[0]

        print(f"\nOccurrences: {len(items)}")
        print(f"  Original: {text!r}")
        print(
            f"  Remainder: "
            f"{result.get('remainder_raw')!r}"
        )
        print(
            f"  Catalog status: "
            f"{result['catalog_status']}"
        )
        print(
            f"  Catalog count: "
            f"{result['catalog_count']}"
        )
        print(
            f"  Catalog numbers: "
            f"{result['catalog_numbers']!r}"
        )
        print(
            f"  Reason: "
            f"{result['catalog_parse_reason']!r}"
        )


def validate_results(before, after):
    if len(before) != len(after):
        raise ValueError("Identifier part count mismatch")

    mutable_fields = {
        "catalog_status",
        "catalog_numbers",
        "catalog_count",
        "catalog_parse_reason",
    }

    valid_statuses = {
        "parsed_single",
        "parsed_qualified",
        "deferred",
        "review_required",
    }

    identities = set()
    signatures = {}

    for original, result in zip(before, after):
        key = (
            result["source_id"],
            result["block_number"],
            result["line_number"],
            result["part_number"],
        )

        if key in identities:
            raise ValueError(
                f"Duplicate identifier identity: {key}"
            )

        identities.add(key)

        for field, value in original.items():
            if field in mutable_fields:
                continue

            if result.get(field) != value:
                raise ValueError(
                    f"Original field changed: {key}, {field}"
                )

        status = result["catalog_status"]
        numbers = result["catalog_numbers"]

        if status not in valid_statuses:
            raise ValueError(
                f"Invalid catalog status: {key}"
            )

        if result["catalog_count"] != len(numbers):
            raise ValueError(
                f"Catalog count mismatch: {key}"
            )

        is_target = (
            original["catalog_status"] == "deferred"
            and original["catalog_parse_reason"]
            in TARGET_REASONS
        )

        if not is_target and original != result:
            raise ValueError(
                f"Non-target result changed: {key}"
            )

        if original["catalog_status"] == "parsed_single":
            if original != result:
                raise ValueError(
                    f"Single catalog changed: {key}"
                )

        if status in {"deferred", "review_required"}:
            if numbers:
                raise ValueError(
                    f"Unexpected catalog numbers: {key}"
                )

            if not result["catalog_parse_reason"]:
                raise ValueError(
                    f"Missing parse reason: {key}"
                )

        if status == "parsed_qualified":
            if not is_target:
                raise ValueError(
                    f"Unexpected qualified result: {key}"
                )

            if len(numbers) != 1:
                raise ValueError(
                    f"Invalid qualified count: {key}"
                )

            number = numbers[0]

            catalog = number["catalog_number_raw"]
            region = number["region_raw"]
            annotations = number["annotations_raw"]

            if not catalog:
                raise ValueError(
                    f"Missing catalog number: {key}"
                )

            if result["catalog_parse_reason"] is not None:
                raise ValueError(
                    f"Unexpected parse reason: {key}"
                )

            if region is None and not annotations:
                raise ValueError(
                    f"Missing qualifier: {key}"
                )

            if region is not None:
                if region not in REGION_CODES:
                    raise ValueError(
                        f"Invalid region: {key}"
                    )

            for annotation in annotations:
                if ANNOTATION_PATTERN.fullmatch(
                    annotation
                ) is None:
                    raise ValueError(
                        f"Invalid annotation: {key}"
                    )

            if any(
                symbol in catalog
                for symbol in "(),/;"
            ):
                raise ValueError(
                    f"Complex catalog accepted: {key}"
                )

            reconstructed = catalog

            if region is not None:
                reconstructed = (
                    f"({region}) {reconstructed}"
                )

            for annotation in annotations:
                reconstructed += f" ({annotation})"

            def compact_qualifier_spacing(text):
                text = re.sub(r"\)\s*", ")", text)
                text = re.sub(r"\s*\(", "(", text)
                return text

            if (
                compact_qualifier_spacing(reconstructed)
                != compact_qualifier_spacing(
                    result["remainder_raw"]
                )
            ):
                raise ValueError(
                    f"Identifier reconstruction failed: {key}"
                )

            original_zeros = re.findall(
                r"(?<![0-9])0[0-9]+",
                result["remainder_raw"],
            )

            parsed_zeros = re.findall(
                r"(?<![0-9])0[0-9]+",
                reconstructed,
            )

            if original_zeros != parsed_zeros:
                raise ValueError(
                    f"Leading zero mismatch: {key}"
                )

        signature = (
            status,
            numbers,
            result["catalog_count"],
            result["catalog_parse_reason"],
        )

        text = result["part_raw"]

        if text in signatures:
            if signatures[text] != signature:
                raise ValueError(
                    f"Inconsistent repeated identifier: {key}"
                )

        signatures[text] = signature

    print("\n=== INTEGRITY CHECK ===")
    print("Identifier part count: OK")
    print("Identifier identities unique: OK")
    print("Original fields preserved: OK")
    print("Catalog statuses valid: OK")
    print("Catalog counts consistent: OK")
    print("Non-target results unchanged: OK")
    print("Single catalog results unchanged: OK")
    print("Region codes valid: OK")
    print("Annotations valid: OK")
    print("Complex notation excluded: OK")
    print("Identifier reconstruction: OK")
    print("Leading zero sequences preserved: OK")
    print("Deferred and review reasons present: OK")
    print("Repeated identifiers consistent: OK")


if __name__ == "__main__":
    raise SystemExit("This module is an analysis library. Use python -m common_json --help.")
