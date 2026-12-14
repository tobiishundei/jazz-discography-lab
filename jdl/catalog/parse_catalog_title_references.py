from collections import Counter
from jdl.catalog.parse_labels import load_labels, build_label_patterns


from jdl.catalog.catalog_number_analysis import (
    TITLE_REFERENCE_CANDIDATES,
)

from jdl.catalog.parse_catalog_slashes import (
    build_results,
    load_slash_rules,
    parse_catalog_slashes,
)

from jdl.catalog.parse_catalog_numberless import (
    NUMBERED_STATUSES,
    get_identity,
    require_review,
    parse_catalog_numberless_batch,
)


STRUCTURED_STATUSES = (
    NUMBERED_STATUSES
    | {
        "parsed_numberless",
        "parsed_title_reference",
    }
)


def is_title_reference_target(result):
    return (
        result["catalog_status"] == "deferred"
        and result["catalog_parse_reason"]
        == "Title reference candidate"
    )


def parse_catalog_title_reference(result):
    if not is_title_reference_target(result):
        return result

    if result.get("review_reasons_catalog"):
        return require_review(
            result,
            "Title reference has "
            "unresolved inspection findings",
        )

    if result.get("status") != "matched":
        return require_review(
            result,
            "Title reference has no resolved label",
        )

    label = result.get("label")

    if not isinstance(label, str) or not label.strip():
        return require_review(
            result,
            "Missing label for title reference",
        )

    if (
        result.get("identifier_type")
        != "title_reference_candidate"
    ):
        return require_review(
            result,
            "Unexpected identifier type",
        )

    if (
        result.get("region_tokens")
        or result.get("annotation_tokens")
        or result.get("unknown_tokens")
    ):
        return require_review(
            result,
            "Unsupported qualifiers on "
            "title reference",
        )

    reference = result.get("remainder_raw")

    if (
        not isinstance(reference, str)
        or not reference.strip()
    ):
        return require_review(
            result,
            "Missing title reference notation",
        )

    body = result.get(
        "identifier_body_candidate"
    )

    if body != reference:
        return require_review(
            result,
            "Title reference does not match "
            "the inspected identifier body",
        )

    if (
        label,
        reference,
    ) not in TITLE_REFERENCE_CANDIDATES:
        return require_review(
            result,
            "Unregistered title reference candidate",
        )

    if (
        result.get("catalog_numbers") != []
        or result.get("catalog_count") != 0
    ):
        return require_review(
            result,
            "Unexpected catalog numbers on "
            "title reference",
        )

    return {
        **result,
        "catalog_status": "parsed_title_reference",
        "catalog_numbers": [],
        "catalog_count": 0,
        "catalog_parse_reason": None,
        "identifier_kind": "title_reference",
        "title_reference_raw": reference,
        "catalog_number_presence": "unknown",
        "title_reference_identity_verified": False,
    }


def parse_catalog_title_references(results):
    return [
        parse_catalog_title_reference(result)
        for result in results
    ]


def build_numberless_results(
    *,
    label_dictionary=None,
    patterns=None,
    sessions,
):
    if sessions is None:
        raise ValueError("Explicit sessions are required")

    if label_dictionary is None:
        label_dictionary = load_labels()

    _, labels = label_dictionary

    if patterns is None:
        patterns = build_label_patterns(labels)

    _, _, rules = load_slash_rules()

    slash_results = parse_catalog_slashes(
        build_results(
            label_dictionary=label_dictionary,
            patterns=patterns,
            sessions=sessions,
        ),
        rules,
        patterns,
    )

    return parse_catalog_numberless_batch(
        slash_results
    )


def print_summary(before, after):
    statuses = Counter(
        result["catalog_status"]
        for result in after
    )

    numbered = [
        result
        for result in after
        if result["catalog_status"]
        in NUMBERED_STATUSES
    ]

    structured = [
        result
        for result in after
        if result["catalog_status"]
        in STRUCTURED_STATUSES
    ]

    deferred = [
        result
        for result in after
        if result["catalog_status"]
        == "deferred"
    ]

    print("=== Title reference parsing ===")

    print(
        "Total identifiers:",
        len(after),
    )

    print(
        "Title reference targets:",
        sum(
            is_title_reference_target(result)
            for result in before
        ),
    )

    print(
        "Numbered identifiers:",
        len(numbered),
    )

    print(
        "Parsed numberless identifiers:",
        statuses["parsed_numberless"],
    )

    print(
        "Parsed title references:",
        statuses["parsed_title_reference"],
    )

    print(
        "Structured identifiers:",
        len(structured),
    )

    print(
        "Deferred identifiers:",
        len(deferred),
    )

    print(
        "Review required:",
        statuses["review_required"],
    )

    print(
        "Catalog numbers:",
        sum(
            result["catalog_count"]
            for result in after
        ),
    )

    print(
        "Numbered identifier rate:",
        f"{len(numbered) / len(after) * 100:.2f}%",
    )

    print(
        "Structured identifier rate:",
        f"{len(structured) / len(after) * 100:.2f}%",
    )

    print("\n=== Status distribution ===")

    for status, count in sorted(
        statuses.items()
    ):
        print(f"  {status}: {count}")

    print("\n=== Title reference distribution ===")

    references = Counter(
        (
            result["label"],
            result["title_reference_raw"],
        )
        for result in after
        if result["catalog_status"]
        == "parsed_title_reference"
    )

    for reference, count in sorted(
        references.items()
    ):
        print(
            f"  {reference!r}: {count}"
        )

    print("\n=== Remaining deferred reasons ===")

    reasons = Counter(
        result["catalog_parse_reason"]
        for result in deferred
    )

    for reason, count in sorted(
        reasons.items()
    ):
        print(f"  {reason}: {count}")


def print_details(before, after):
    print("\n=== Title reference details ===")

    index = 0

    for original, result in zip(
        before,
        after,
        strict=True,
    ):
        if not is_title_reference_target(original):
            continue

        index += 1

        print(f"\n[{index}]")

        print(
            "Identity:",
            get_identity(result),
        )

        fields = (
            "part_raw",
            "label",
            "remainder_raw",
            "identifier_type",
            "identifier_kind",
            "title_reference_raw",
            "title_reference_identity_verified",
            "catalog_number_presence",
            "catalog_status",
            "catalog_numbers",
            "catalog_count",
            "catalog_parse_reason",
        )

        for field in fields:
            print(
                f"  {field}: "
                f"{result.get(field)!r}"
            )

    print("\n=== Remaining deferred identifiers ===")

    for result in after:
        if result["catalog_status"] != "deferred":
            continue

        print(
            f"  {get_identity(result)}: "
            f"{result['part_raw']}"
        )

        print(
            f"    Reason: "
            f"{result['catalog_parse_reason']}"
        )


if __name__ == "__main__":
    raise SystemExit("This module is an analysis library. Use python -m common_json --help.")
