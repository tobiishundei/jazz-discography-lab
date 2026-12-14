from collections import Counter




NUMBERLESS_NOTATIONS = {
    "no number",
    "unnumbered",
}

IDENTITY_FIELDS = (
    "source_id",
    "block_number",
    "line_number",
    "part_number",
)

MUTABLE_FIELDS = {
    "catalog_status",
    "catalog_numbers",
    "catalog_count",
    "catalog_parse_reason",
}

NUMBERED_STATUSES = {
    "parsed_single",
    "parsed_qualified",
    "parsed_multiple",
    "parsed_slash",
}

STRUCTURED_STATUSES = (
    NUMBERED_STATUSES
    | {"parsed_numberless"}
)


def get_identity(result):
    return tuple(
        result[field]
        for field in IDENTITY_FIELDS
    )


def is_numberless_target(result):
    return (
        result["catalog_status"] == "deferred"
        and result["catalog_parse_reason"]
        == "Numberless identifier"
    )


def require_review(result, reason):
    return {
        **result,
        "catalog_status": "review_required",
        "catalog_numbers": [],
        "catalog_count": 0,
        "catalog_parse_reason": reason,
    }


def parse_catalog_numberless(result):
    if not is_numberless_target(result):
        return result

    if result.get("review_reasons_catalog"):
        return require_review(
            result,
            "Numberless identifier has "
            "unresolved inspection findings",
        )

    if result.get("status") != "matched":
        return require_review(
            result,
            "Numberless identifier has "
            "no resolved label",
        )

    label = result.get("label")

    if not isinstance(label, str) or not label.strip():
        return require_review(
            result,
            "Missing label for numberless identifier",
        )

    if result.get("identifier_type") != "numberless":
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
            "numberless identifier",
        )

    notation = result.get("remainder_raw")

    if not isinstance(notation, str):
        return require_review(
            result,
            "Missing numberless notation",
        )

    if notation.casefold() not in NUMBERLESS_NOTATIONS:
        return require_review(
            result,
            "Unsupported numberless notation",
        )

    body = result.get(
        "identifier_body_candidate"
    )

    if body != notation:
        return require_review(
            result,
            "Numberless notation does not match "
            "the inspected identifier body",
        )

    if (
        result.get("catalog_numbers") != []
        or result.get("catalog_count") != 0
    ):
        return require_review(
            result,
            "Unexpected catalog numbers on "
            "numberless identifier",
        )

    return {
        **result,
        "catalog_status": "parsed_numberless",
        "catalog_numbers": [],
        "catalog_count": 0,
        "catalog_parse_reason": None,
        "identifier_kind": "numberless",
        "numberless_notation_raw": notation,
        "catalog_number_presence": (
            "explicitly_absent"
        ),
    }


def parse_catalog_numberless_batch(results):
    return [
        parse_catalog_numberless(result)
        for result in results
    ]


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

    numberless = [
        result
        for result in after
        if result["catalog_status"]
        == "parsed_numberless"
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

    print("=== Numberless catalog parsing ===")

    print(
        "Total identifiers:",
        len(after),
    )

    print(
        "Numberless targets:",
        sum(
            is_numberless_target(result)
            for result in before
        ),
    )

    print(
        "Numbered identifiers:",
        len(numbered),
    )

    print(
        "Parsed numberless identifiers:",
        len(numberless),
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

    print("\n=== Numberless notation distribution ===")

    notations = Counter(
        result["numberless_notation_raw"]
        for result in numberless
    )

    for notation, count in sorted(
        notations.items()
    ):
        print(f"  {notation}: {count}")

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
    print("\n=== Numberless identifier details ===")

    index = 0

    for original, result in zip(
        before,
        after,
        strict=True,
    ):
        if not is_numberless_target(original):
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
            "numberless_notation_raw",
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


if __name__ == "__main__":
    raise SystemExit("This module is an analysis library. Use python -m common_json --help.")
