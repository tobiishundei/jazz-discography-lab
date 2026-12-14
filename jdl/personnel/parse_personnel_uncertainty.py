import re
from collections import Counter



from jdl.personnel.parse_personnel import (
    parse_candidate,
)

from jdl.personnel.parse_personnel_conditions import (
    build_role_pattern,
    parse_condition_candidate,
)


INTRO_PATTERN = re.compile(
    r"^(with|accompanied by)\s+",
    re.IGNORECASE,
)

UNCERTAINTY_PATTERN = re.compile(
    r"^(probably|possibly)\s+",
    re.IGNORECASE,
)

UNKNOWN_PATTERN = re.compile(
    r"^unknown\s*,",
    re.IGNORECASE,
)

PARSED_STATUSES = {
    "parsed",
    "parsed_conditions",
    "parsed_uncertainty",
}


def parse_uncertainty_candidate(result, roles, pattern):
    if result["status"] != "deferred":
        return result

    text = result["text_raw"].strip()

    working_text = text
    introduction = None
    qualifier = None
    certainty = "stated"
    identity_type = "named"

    intro_match = INTRO_PATTERN.match(working_text)

    if intro_match:
        introduction = intro_match.group(1)
        working_text = working_text[intro_match.end():]

    uncertainty_match = UNCERTAINTY_PATTERN.match(
        working_text
    )

    if uncertainty_match:
        qualifier = uncertainty_match.group(1)

        certainty = {
            "probably": "probable",
            "possibly": "possible",
        }[qualifier.casefold()]

        working_text = working_text[
            uncertainty_match.end():
        ]

    unknown_match = UNKNOWN_PATTERN.match(working_text)

    if unknown_match:
        if qualifier is not None:
            return result

        certainty = "unknown"
        identity_type = "unknown"

        working_text = (
            "__UNKNOWN_PERSON__"
            + working_text[unknown_match.end() - 1:]
        )

    if (
        introduction is None
        and qualifier is None
        and identity_type != "unknown"
    ):
        return result

    temporary_candidate = {
        **result,
        "text_raw": working_text,
    }

    parsed = parse_candidate(
        temporary_candidate,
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
        return result

    # 複数人物に対する推定表現は、
    # 適用範囲が曖昧なため保留する。
    if qualifier is not None:
        if len(parsed["names"]) != 1:
            return result

    names = parsed["names"]

    if identity_type == "unknown":
        if names != ["__UNKNOWN_PERSON__"]:
            return result

        names = ["unknown"]

    return {
        **result,
        "status": "parsed_uncertainty",
        "reason": None,
        "names": names,
        "roles": parsed["roles"],
        **{key: parsed[key] for key in ("person_aliases", "person_modifiers") if key in parsed},
        "certainty": certainty,
        "identity_type": identity_type,
        "qualifier_raw": qualifier,
        "introduction_raw": introduction,
    }


def parse_uncertainty(results, roles):
    pattern = build_role_pattern(roles)

    return [
        parse_uncertainty_candidate(
            result,
            roles,
            pattern,
        )
        for result in results
    ]


def print_summary(before, after):
    before_counts = Counter(
        result["status"]
        for result in before
    )

    after_counts = Counter(
        result["status"]
        for result in after
    )

    print("=== UNCERTAINTY PARSING SUMMARY ===")
    print(f"Total segments: {len(after)}")

    print(
        "Previously deferred: "
        f"{before_counts['deferred']}"
    )

    for status in (
        "parsed",
        "parsed_conditions",
        "parsed_uncertainty",
        "deferred",
        "unparsed",
    ):
        print(f"{status:24} {after_counts[status]:5}")

    parsed_total = sum(
        after_counts[status]
        for status in PARSED_STATUSES
    )

    print(f"Partially parsed: {after_counts['parsed_partial']}")
    print(f"Total parsed: {parsed_total}")

    if after:
        print(
            f"Parsed rate: "
            f"{parsed_total / len(after):.2%}"
        )

    certainty_counts = Counter(
        result["certainty"]
        for result in after
        if result["status"] == "parsed_uncertainty"
    )

    print("\n=== NEW CERTAINTY COUNTS ===")

    for certainty, count in certainty_counts.most_common():
        print(f"{certainty:15} {count:5}")


def print_newly_parsed(results):
    print("\n=== NEWLY PARSED SEGMENTS ===")

    for result in results:
        if result["status"] != "parsed_uncertainty":
            continue

        print(
            f"\n{result['source_id']} / "
            f"Block {result['block_number']} / "
            f"Segment {result['segment_number']}"
        )

        print(f"Raw: {result['text_raw']}")
        print(f"Certainty: {result['certainty']}")
        print(f"Identity: {result['identity_type']}")
        print(f"Qualifier: {result['qualifier_raw']!r}")
        print(
            f"Introduction: "
            f"{result['introduction_raw']!r}"
        )

        for name in result["names"]:
            for role in result["roles"]:
                print(
                    f"  {name} -> {role['role']}"
                )
                print(
                    f"  Numbers: {role.get('numbers')}"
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
