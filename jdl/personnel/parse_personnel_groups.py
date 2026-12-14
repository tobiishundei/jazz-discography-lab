import re
from collections import Counter



from jdl.personnel.parse_personnel import (
    parse_candidate,
)

from jdl.personnel.parse_personnel_conditions import (
    build_role_pattern,
    parse_condition_candidate,
    parse_number_spec,
)



from jdl.personnel.parse_personnel_mixed import (
    MIXED_STATUSES,
)


GROUP_PATTERN = re.compile(
    r"^(?P<label>"
    r"unidentified\s+[^,;:#]+"
    r"|unknown\s+sidemen"
    r"|and\s+others"
    r")"
    r"(?:,\s*#(?P<numbers>"
    r"[0-9]+(?:-[0-9]+)?"
    r"(?:\s*,\s*[0-9]+(?:-[0-9]+)?)*"
    r"))?$",
    re.IGNORECASE,
)

CREDIT_PATTERN = re.compile(
    r'^as by\s+"(?P<credit>[^"]+)"'
    r'\s*:\s*(?P<body>.+)$',
    re.IGNORECASE,
)

BRIEF_PATTERN = re.compile(
    r"^(?P<introduction>"
    r"Other musicians present and heard briefly"
    r"|Possibly also present and heard briefly"
    r")\s*:\s*(?P<body>.+)$",
    re.IGNORECASE,
)

GROUP_STATUSES = MIXED_STATUSES | {
    "parsed_group",
    "parsed_credit",
    "parsed_annotation",
}


def parse_group(result):
    text = (
        result["text_raw"]
        .strip()
        .removesuffix(".")
    )

    match = GROUP_PATTERN.fullmatch(text)

    if match is None:
        return result

    label = match.group("label")
    normalized = label.casefold()

    if re.search(
        r"\b(probably|possibly|including|or|but)\b",
        normalized,
    ):
        return result

    numbers_raw = match.group("numbers")

    try:
        numbers = (
            parse_number_spec(numbers_raw)
            if numbers_raw is not None
            else None
        )
    except ValueError:
        return result

    if normalized == "and others":
        group_type = "unspecified_others"

    elif normalized == "unknown sidemen":
        group_type = "unknown_sidemen"

    elif normalized.endswith(" band"):
        group_type = "unidentified_band"

    else:
        group_type = "unidentified_ensemble"

    return {
        **result,
        "status": "parsed_group",
        "reason": None,
        "names": [],
        "roles": [],
        "identity_type": "group",
        "group_type": group_type,
        "group_label_raw": label,
        "certainty": "unknown",
        "count_min": None,
        "count_max": None,
        "number_spec_raw": numbers_raw,
        "numbers": numbers,
    }


def parse_body(result, body, roles, pattern):
    temporary = {
        **result,
        "text_raw": body,
    }

    parsed = parse_candidate(
        temporary,
        roles,
    )

    if parsed["status"] == "deferred":
        parsed = parse_condition_candidate(
            parsed,
            roles,
            pattern,
        )

    if parsed["status"] not in {
        "parsed",
        "parsed_conditions",
    }:
        return None

    return parsed


def parse_credit(result, roles, pattern):
    match = CREDIT_PATTERN.fullmatch(
        result["text_raw"].strip()
    )

    if match is None:
        return result

    parsed = parse_body(
        result,
        match.group("body"),
        roles,
        pattern,
    )

    if parsed is None:
        return result

    return {
        **result,
        "status": "parsed_credit",
        "reason": None,
        "names": parsed["names"],
        "roles": parsed["roles"],
        **{key: parsed[key] for key in ("person_aliases", "person_modifiers") if key in parsed},
        "identity_type": "named",
        "certainty": "stated",
        "credit_name_raw": match.group("credit"),
        "credit_type": "as_by",
        "context_review_required": True,
    }


def parse_annotation(result, roles, pattern):
    match = BRIEF_PATTERN.fullmatch(
        result["text_raw"].strip()
    )

    if match is None:
        return result

    parsed = parse_body(
        result,
        match.group("body"),
        roles,
        pattern,
    )

    if parsed is None:
        return result

    introduction = match.group("introduction")

    possible = introduction.casefold().startswith(
        "possibly"
    )

    return {
        **result,
        "status": "parsed_annotation",
        "reason": None,
        "names": parsed["names"],
        "roles": parsed["roles"],
        **{key: parsed[key] for key in ("person_aliases", "person_modifiers") if key in parsed},
        "identity_type": "named",
        "certainty": (
            "possible" if possible else "stated"
        ),
        "annotation_type": "heard_briefly",
        "annotation_raw": introduction,
        "context_review_required": True,
    }


def parse_group_candidate(result, roles, pattern):
    if result["status"] != "deferred":
        return result

    parsed = parse_group(result)

    if parsed["status"] != "deferred":
        return parsed

    parsed = parse_credit(
        result,
        roles,
        pattern,
    )

    if parsed["status"] != "deferred":
        return parsed

    return parse_annotation(
        result,
        roles,
        pattern,
    )


def parse_groups(results, roles):
    pattern = build_role_pattern(roles)

    return [
        parse_group_candidate(
            result,
            roles,
            pattern,
        )
        for result in results
    ]


def print_summary(before, after):
    counts = Counter(
        result["status"]
        for result in after
    )

    parsed_total = sum(
        counts[status]
        for status in GROUP_STATUSES
    )

    previously_deferred = sum(
        result["status"] == "deferred"
        for result in before
    )

    print("=== GROUP PERSONNEL SUMMARY ===")
    print(f"Total segments: {len(after)}")

    print(
        f"Previously deferred: "
        f"{previously_deferred}"
    )

    for status in (
        "parsed",
        "parsed_conditions",
        "parsed_uncertainty",
        "parsed_alternative",
        "parsed_unknown_count",
        "parsed_mixed",
        "parsed_group",
        "parsed_credit",
        "parsed_annotation",
        "deferred",
        "unparsed",
    ):
        print(
            f"{status:24} "
            f"{counts[status]:5}"
        )

    print(f"Partially parsed: {counts['parsed_partial']}")
    print(f"Total parsed: {parsed_total}")

    if after:
        print(
            f"Parsed rate: "
            f"{parsed_total / len(after):.2%}"
        )

    review_count = sum(
        result.get(
            "context_review_required",
            False,
        )
        for result in after
    )

    print(
        f"Context review required: "
        f"{review_count}"
    )


def print_newly_parsed(results):
    print("\n=== NEWLY PARSED SEGMENTS ===")

    for result in results:
        if result["status"] not in {
            "parsed_group",
            "parsed_credit",
            "parsed_annotation",
        }:
            continue

        print(
            f"\n{result['source_id']} / "
            f"Block {result['block_number']} / "
            f"Segment {result['segment_number']}"
        )

        print(f"Raw: {result['text_raw']}")
        print(f"Status: {result['status']}")
        print(f"Identity: {result['identity_type']}")
        print(f"Certainty: {result['certainty']}")

        if result["status"] == "parsed_group":
            print(
                f"Group type: "
                f"{result['group_type']}"
            )

            print(
                f"Group label: "
                f"{result['group_label_raw']}"
            )

            print(
                f"Number spec: "
                f"{result['number_spec_raw']!r}"
            )

            print(
                f"Numbers: "
                f"{result['numbers']}"
            )

        elif result["status"] == "parsed_credit":
            print(
                f"Credit name: "
                f"{result['credit_name_raw']}"
            )

        elif result["status"] == "parsed_annotation":
            print(
                f"Annotation: "
                f"{result['annotation_raw']}"
            )

        for name in result["names"]:
            for role in result["roles"]:
                print(
                    f"  {name} -> {role['role']}"
                )

                print(
                    f"  Numbers: "
                    f"{role.get('numbers')}"
                )

        print(
            f"Context review required: "
            f"{result.get('context_review_required', False)}"
        )


def print_remaining(results):
    print("\n=== REMAINING DEFERRED SEGMENTS ===")

    for result in results:
        if result["status"] != "deferred":
            continue

        print(
            f"{result['source_id']} / "
            f"Block {result['block_number']} / "
            f"Segment {result['segment_number']}: "
            f"{result['text_raw']}"
        )


def validate_results(before, after):
    if len(before) != len(after):
        raise ValueError("Segment count changed")

    preserved_fields = (
        "source_id",
        "section",
        "session_title",
        "block_number",
        "segment_number",
        "text_raw",
    )

    for old, new in zip(before, after):
        for field in preserved_fields:
            if old[field] != new[field]:
                raise ValueError(
                    f"Original field changed: {field}"
                )

        if old["status"] != "deferred":
            if old != new:
                raise ValueError(
                    "Previously parsed segment changed"
                )

    print("\n=== INTEGRITY CHECK ===")
    print("Segment count preserved: OK")
    print("Original text preserved: OK")
    print("Source identifiers preserved: OK")
    print("Previously parsed data preserved: OK")


if __name__ == "__main__":
    raise SystemExit("This module is an analysis library. Use python -m common_json --help.")
