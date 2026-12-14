import re
from collections import Counter



from jdl.personnel.parse_personnel import (
    SPECIAL_PATTERN,
    parse_candidate,
)

from jdl.personnel.parse_personnel_conditions import (
    build_role_pattern,
    parse_condition_candidate,
)

from jdl.personnel.parse_personnel_uncertainty import (
    PARSED_STATUSES,
)


UNKNOWN_COUNT_PATTERN = re.compile(
    r"^(?P<minimum>[0-9]+)"
    r"(?:\s+or\s+(?P<maximum>[0-9]+))?"
    r"\s+unknown\s*,\s*(?P<roles>.+)$",
    re.IGNORECASE,
)

ALTERNATIVE_PATTERN = re.compile(
    r"^(?:(?P<qualifier>probably|possibly)\s+)?"
    r"(?P<first>[^,]+?)"
    r"\s+or\s+"
    r"(?P<second>[^,]+?)"
    r",\s*(?P<roles>.+)$",
    re.IGNORECASE,
)


def parse_role_text(result, role_text, roles, pattern):
    temporary = {
        **result,
        "text_raw": (
            "__PERSONNEL_PLACEHOLDER__, "
            + role_text
        ),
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

    if parsed["names"] != [
        "__PERSONNEL_PLACEHOLDER__"
    ]:
        return None

    return parsed["roles"]


def parse_unknown_count(result, roles, pattern):
    text = result["text_raw"].strip()

    match = UNKNOWN_COUNT_PATTERN.fullmatch(text)

    if match is None:
        return result

    minimum = int(match.group("minimum"))

    maximum = (
        int(match.group("maximum"))
        if match.group("maximum")
        else minimum
    )

    if not 1 <= minimum <= maximum <= 10000:
        return result

    parsed_roles = parse_role_text(
        result,
        match.group("roles"),
        roles,
        pattern,
    )

    if parsed_roles is None:
        return result

    return {
        **result,
        "status": "parsed_unknown_count",
        "reason": None,
        "names": [],
        "roles": parsed_roles,
        "certainty": "unknown",
        "identity_type": "unknown_group",
        "count_min": minimum,
        "count_max": maximum,
    }


def parse_alternative(result, roles, pattern):
    text = result["text_raw"].strip()

    match = ALTERNATIVE_PATTERN.fullmatch(text)

    if match is None:
        return result

    names = [
        match.group("first").strip(),
        match.group("second").strip(),
    ]

    from .personnel_syntax import unsupported_person_name

    if any(
        not name
        or unsupported_person_name(name, roles)
        or SPECIAL_PATTERN.search(name)
        or ":" in name
        or "#" in name
        for name in names
    ):
        return result

    if names[0].casefold() == names[1].casefold():
        return result

    parsed_roles = parse_role_text(
        result,
        match.group("roles"),
        roles,
        pattern,
    )

    if parsed_roles is None:
        return result

    qualifier = match.group("qualifier")

    return {
        **result,
        "status": "parsed_alternative",
        "reason": None,
        "names": [],
        "alternative_names": names,
        "roles": parsed_roles,
        "certainty": "possible",
        "identity_type": "alternative",
        "selection_type": "one_of",
        "qualifier_raw": qualifier,
    }


def parse_complex_candidate(result, roles, pattern):
    if result["status"] != "deferred":
        return result

    parsed = parse_unknown_count(
        result,
        roles,
        pattern,
    )

    if parsed["status"] != "deferred":
        return parsed

    return parse_alternative(
        result,
        roles,
        pattern,
    )


def parse_alternatives(results, roles):
    pattern = build_role_pattern(roles)

    return [
        parse_complex_candidate(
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

    parsed_statuses = PARSED_STATUSES | {
        "parsed_alternative",
        "parsed_unknown_count",
    }

    parsed_total = sum(
        counts[status]
        for status in parsed_statuses
    )

    previously_deferred = sum(
        result["status"] == "deferred"
        for result in before
    )

    print("=== COMPLEX PERSONNEL SUMMARY ===")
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
        "deferred",
        "unparsed",
    ):
        print(f"{status:24} {counts[status]:5}")

    print(f"Partially parsed: {counts['parsed_partial']}")
    print(f"Total parsed: {parsed_total}")

    if after:
        print(
            f"Parsed rate: "
            f"{parsed_total / len(after):.2%}"
        )


def print_newly_parsed(results):
    print("\n=== NEWLY PARSED SEGMENTS ===")

    for result in results:
        if result["status"] not in {
            "parsed_alternative",
            "parsed_unknown_count",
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

        if result["status"] == "parsed_alternative":
            print(
                "Alternatives: "
                f"{result['alternative_names']}"
            )
            print(
                "Selection: "
                f"{result['selection_type']}"
            )
            print(
                "Qualifier: "
                f"{result['qualifier_raw']!r}"
            )

        else:
            print(
                f"Count minimum: "
                f"{result['count_min']}"
            )
            print(
                f"Count maximum: "
                f"{result['count_max']}"
            )

        for role in result["roles"]:
            print(f"  Role: {role['role']}")
            print(
                f"  Numbers: "
                f"{role.get('numbers')}"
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


if __name__ == "__main__":
    raise SystemExit("This module is an analysis library. Use python -m common_json --help.")
