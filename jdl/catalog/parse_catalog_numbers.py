import re
from collections import Counter


from jdl.extraction.extract_metadata import extract_metadata
from jdl.release.release_field_extraction import extract_release_lines
from jdl.release.parse_release_lines import parse_release_lines
from jdl.catalog.label_analysis import extract_identifier_parts
from jdl.catalog.parse_labels import (
    load_labels,
    build_label_patterns,
    parse_label,
)
from jdl.catalog.catalog_number_analysis import (
    analyze_catalog_result,
)
from jdl.catalog.validate_catalog_number import (
    validate_catalog_number,
)


SINGLE_IDENTIFIER_TYPES = {
    "numeric",
    "numeric_with_symbols",
    "alphanumeric",
}

SINGLE_CATALOG_PATTERN = re.compile(
    r"[A-Za-z0-9#]"
    r"[A-Za-z0-9 .#-]*"
)

CATALOG_STATUSES = {
    "parsed_single",
    "deferred",
    "review_required",
}


def parse_single_catalog(result, patterns=None):
    parsed = {
        **result,
        "catalog_status": "deferred",
        "catalog_numbers": [],
        "catalog_count": 0,
        "catalog_parse_reason": None,
    }

    if result["review_reasons_catalog"]:
        parsed["catalog_status"] = "review_required"
        parsed["catalog_parse_reason"] = (
            "Catalog inspection requires review"
        )
        return parsed

    identifier_type = result["identifier_type"]
    body = result["identifier_body_candidate"]

    if identifier_type == "numberless":
        parsed["catalog_parse_reason"] = (
            "Numberless identifier"
        )
        return parsed

    if identifier_type == "title_reference_candidate":
        parsed["catalog_parse_reason"] = (
            "Title reference candidate"
        )
        return parsed

    if identifier_type not in SINGLE_IDENTIFIER_TYPES:
        parsed["catalog_status"] = "review_required"
        parsed["catalog_parse_reason"] = (
            "Unsupported identifier type"
        )
        return parsed

    if not isinstance(body, str) or not body:
        parsed["catalog_status"] = "review_required"
        parsed["catalog_parse_reason"] = (
            "Missing identifier body"
        )
        return parsed

    if "," in body:
        parsed["catalog_parse_reason"] = (
            "Comma notation"
        )
        return parsed

    if "/" in body:
        parsed["catalog_parse_reason"] = (
            "Slash notation"
        )
        return parsed

    if result["region_tokens"]:
        parsed["catalog_parse_reason"] = (
            "Region notation"
        )
        return parsed

    if result["annotation_tokens"]:
        parsed["catalog_parse_reason"] = (
            "Annotation notation"
        )
        return parsed

    if result["unknown_tokens"]:
        parsed["catalog_status"] = "review_required"
        parsed["catalog_parse_reason"] = (
            "Unknown parenthesized token"
        )
        return parsed

    if patterns is None:
        _, labels = load_labels()
        patterns = build_label_patterns(labels)

    validation = validate_catalog_number(
        result["label"],
        body,
        patterns,
    )

    if validation["validation_status"] != "accepted":
        parsed["catalog_status"] = "review_required"
        parsed["catalog_validation"] = validation

        finding_codes = {
            finding["code"]
            for finding in validation["findings"]
        }

        if "V03" in finding_codes:
            parsed["catalog_parse_reason"] = (
                "Unsupported catalog characters"
            )

        elif "V02" in finding_codes:
            parsed["catalog_parse_reason"] = (
                "Catalog number contains no digits"
            )

        else:
            parsed["catalog_parse_reason"] = (
                "Catalog number validation requires review"
            )

        return parsed

    parsed["catalog_status"] = "parsed_single"

    parsed["catalog_numbers"] = [
        {
            "catalog_number_raw": body,
            "region_raw": None,
            "annotations_raw": [],
        }
    ]

    parsed["catalog_count"] = 1

    return parsed


def parse_single_catalogs(results, patterns=None):
    if patterns is None:
        _, labels = load_labels()
        patterns = build_label_patterns(labels)

    return [
        parse_single_catalog(result, patterns)
        for result in results
    ]


def build_catalog_inspections(
    sessions,
    *,
    label_dictionary=None,
    patterns=None,
):
    metadata = extract_metadata(sessions)

    release_lines = extract_release_lines(metadata)

    releases = parse_release_lines(release_lines)

    parts = extract_identifier_parts(releases)

    if label_dictionary is None:
        label_dictionary = load_labels()

    version, labels = label_dictionary

    if patterns is None:
        patterns = build_label_patterns(labels)

    label_results = [
        parse_label(part, patterns)
        for part in parts
    ]

    inspections = [
        analyze_catalog_result(result)
        for result in label_results
    ]

    return version, labels, inspections


def print_counter(title, values):
    counts = Counter(values)

    print(f"\n--- {title} ---")
    print(f"Unique values: {len(counts)}")

    for value, count in counts.most_common():
        print(f"{count:5}  {value}")


def print_summary(version, labels, results):
    total = len(results)

    counts = Counter(
        result["catalog_status"]
        for result in results
    )

    parsed = counts["parsed_single"]

    rate = (
        parsed / total * 100
        if total
        else 0
    )

    unique_parts = {
        result["part_raw"]
        for result in results
    }

    unique_parsed_parts = {
        result["part_raw"]
        for result in results
        if result["catalog_status"] == "parsed_single"
    }

    print("=== SINGLE CATALOG PARSING ===")
    print(f"Dictionary version: {version}")
    print(f"Registered labels: {len(labels)}")
    print(f"Identifier parts: {total}")
    print(f"Unique identifier parts: {len(unique_parts)}")
    print(f"Parsed single catalogs: {parsed}")
    print(
        f"Unique parsed identifier parts: "
        f"{len(unique_parsed_parts)}"
    )
    print(f"Deferred: {counts['deferred']}")
    print(f"Review required: {counts['review_required']}")
    print(f"Parsing rate: {rate:.2f}%")

    print_counter(
        "CATALOG STATUSES",
        (
            result["catalog_status"]
            for result in results
        ),
    )

    print_counter(
        "DEFERRED REASONS",
        (
            result["catalog_parse_reason"]
            for result in results
            if result["catalog_status"] == "deferred"
        ),
    )

    print_counter(
        "PARSED IDENTIFIER TYPES",
        (
            result["identifier_type"]
            for result in results
            if result["catalog_status"] == "parsed_single"
        ),
    )

    print_counter(
        "REVIEW REASONS",
        (
            result["catalog_parse_reason"]
            for result in results
            if result["catalog_status"] == "review_required"
        ),
    )


def print_result(result):
    print(f"  Original: {result['part_raw']!r}")

    print(
        f"  Identifier type: "
        f"{result['identifier_type']}"
    )

    print(
        f"  Body candidate: "
        f"{result['identifier_body_candidate']!r}"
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


def print_status_results(results, status):
    selected = [
        result
        for result in results
        if result["catalog_status"] == status
    ]

    counts = Counter(
        result["part_raw"]
        for result in selected
    )

    unique_results = {}

    for result in selected:
        unique_results.setdefault(
            result["part_raw"],
            result,
        )

    print(f"\n=== {status.upper()} RESULTS ===")
    print(f"Occurrences: {len(selected)}")
    print(f"Unique values: {len(unique_results)}")

    for part_raw in sorted(unique_results):
        print(f"\nOccurrences: {counts[part_raw]}")

        print_result(
            unique_results[part_raw]
        )


def validate_results(inspections, results):
    if len(inspections) != len(results):
        raise ValueError(
            "Identifier part count mismatch"
        )

    for original, result in zip(inspections, results):
        for key, value in original.items():
            if result.get(key) != value:
                raise ValueError(
                    f"Original field changed: {key}"
                )

    identity_keys = [
        (
            result["source_id"],
            result["block_number"],
            result["line_number"],
            result["part_number"],
        )
        for result in results
    ]

    if len(identity_keys) != len(set(identity_keys)):
        raise ValueError(
            "Duplicate identifier identities"
        )

    repeated_results = {}

    for result in results:
        status = result["catalog_status"]
        numbers = result["catalog_numbers"]
        count = result["catalog_count"]
        reason = result["catalog_parse_reason"]

        if status not in CATALOG_STATUSES:
            raise ValueError(
                f"Invalid catalog status: {status}"
            )

        if count != len(numbers):
            raise ValueError(
                "Catalog count mismatch"
            )

        if status == "parsed_single":
            if count != 1:
                raise ValueError(
                    "Single catalog count must be one"
                )

            if reason is not None:
                raise ValueError(
                    "Parsed catalog has a failure reason"
                )

            number = numbers[0]
            body = result["identifier_body_candidate"]

            if number["catalog_number_raw"] != body:
                raise ValueError(
                    "Catalog number text changed"
                )

            if not SINGLE_CATALOG_PATTERN.fullmatch(body):
                raise ValueError(
                    "Invalid parsed catalog characters"
                )

            if not re.search(r"[0-9]", body):
                raise ValueError(
                    "Parsed catalog has no digits"
                )

            if result["identifier_type"] not in (
                SINGLE_IDENTIFIER_TYPES
            ):
                raise ValueError(
                    "Invalid parsed identifier type"
                )

            if (
                result["region_tokens"]
                or result["annotation_tokens"]
                or result["unknown_tokens"]
                or result["review_reasons_catalog"]
                or "," in body
                or "/" in body
            ):
                raise ValueError(
                    "Complex notation parsed as single"
                )

            if number["region_raw"] is not None:
                raise ValueError(
                    "Unexpected region assignment"
                )

            if number["annotations_raw"]:
                raise ValueError(
                    "Unexpected annotation assignment"
                )

            original_zeros = re.findall(
                r"(?<![0-9])0[0-9]+",
                body,
            )

            parsed_zeros = re.findall(
                r"(?<![0-9])0[0-9]+",
                number["catalog_number_raw"],
            )

            if original_zeros != parsed_zeros:
                raise ValueError(
                    "Leading zero sequence changed"
                )

        else:
            if count != 0 or numbers:
                raise ValueError(
                    "Unparsed result contains catalog numbers"
                )

            if not reason:
                raise ValueError(
                    "Missing deferred or review reason"
                )

        signature = {
            "catalog_status": status,
            "catalog_numbers": numbers,
            "catalog_count": count,
            "catalog_parse_reason": reason,
        }

        part_raw = result["part_raw"]

        if part_raw in repeated_results:
            if repeated_results[part_raw] != signature:
                raise ValueError(
                    f"Inconsistent repeated identifier: "
                    f"{part_raw}"
                )
        else:
            repeated_results[part_raw] = signature

    print("\n=== INTEGRITY CHECK ===")
    print("Identifier part count: OK")
    print("Original fields preserved: OK")
    print("Identifier identities unique: OK")
    print("Catalog statuses valid: OK")
    print("Catalog counts consistent: OK")
    print("Single catalog text preserved: OK")
    print("Complex notation excluded: OK")
    print("Leading zero sequences preserved: OK")
    print("Deferred and review reasons present: OK")
    print("Repeated identifiers consistent: OK")


if __name__ == "__main__":
    raise SystemExit("This module is an analysis library. Use python -m common_json --help.")
