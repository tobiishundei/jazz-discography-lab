import re
from collections import Counter



from jdl.personnel.parse_personnel import (
    SPECIAL_PATTERN,
)

from jdl.personnel.parse_personnel_conditions import (
    build_role_pattern,
)

from jdl.personnel.parse_personnel_uncertainty import (
    PARSED_STATUSES,
)

from jdl.personnel.parse_personnel_alternatives import (
    parse_role_text,
)


QUALIFIER_PATTERN = re.compile(
    r"^(probably|possibly)\s+",
    re.IGNORECASE,
)

CERTAINTY_MAP = {
    "probably": "probable",
    "possibly": "possible",
}

MIXED_STATUSES = PARSED_STATUSES | {
    "parsed_alternative",
    "parsed_unknown_count",
    "parsed_mixed",
}


def split_names_and_roles(text, pattern):
    normalized = text.strip().removesuffix(".")

    for separator in re.finditer(
        r",\s*",
        normalized,
    ):
        match = pattern.match(
            normalized,
            separator.end(),
        )

        if match is None:
            continue

        names_text = normalized[
            :separator.start()
        ]

        role_text = normalized[
            separator.end():
        ]

        return names_text, role_text

    return None


def parse_participant(text):
    working_text = text.strip()

    qualifier = None
    certainty = "stated"

    match = QUALIFIER_PATTERN.match(
        working_text
    )

    if match:
        qualifier = match.group(1)

        certainty = CERTAINTY_MAP[
            qualifier.casefold()
        ]

        working_text = working_text[
            match.end():
        ].strip()

    if not working_text:
        return None

    if working_text.casefold() == "unknown":
        if qualifier is not None:
            return None

        return {
            "name": "unknown",
            "identity_type": "unknown",
            "certainty": "unknown",
            "qualifier_raw": None,
        }

    if (
        SPECIAL_PATTERN.search(working_text)
        or ":" in working_text
        or "#" in working_text
    ):
        return None

    return {
        "name": working_text,
        "identity_type": "named",
        "certainty": certainty,
        "qualifier_raw": qualifier,
    }


def parse_mixed_candidate(result, roles, pattern):
    if result["status"] != "deferred":
        return result

    text = result["text_raw"].strip()

    if ":" in text:
        return result

    introduction = None

    if text.lower().startswith("and "):
        introduction = text[:3]
        text = text[4:].strip()

    separated = split_names_and_roles(
        text,
        pattern,
    )

    if separated is None:
        return result

    names_text, role_text = separated

    name_parts = [
        part.strip()
        for part in names_text.split(",")
    ]

    if len(name_parts) < 2:
        return result

    participants = []

    from .personnel_syntax import unsupported_person_name
    for name_part in name_parts:
        participant = parse_participant(
            name_part
        )

        if participant is None or unsupported_person_name(participant["name"], roles):
            return result

        participants.append(participant)

    has_special_identity = any(
        participant["certainty"] != "stated"
        for participant in participants
    )

    if not has_special_identity:
        return result

    parsed_roles = parse_role_text(
        result,
        role_text,
        roles,
        pattern,
    )

    if parsed_roles is None:
        return result

    # 修飾語が後続人物にも掛かる可能性を保持する。
    active_qualifier = None
    scope_ambiguous = False

    for participant in participants:
        qualifier = participant["qualifier_raw"]

        if qualifier is not None:
            active_qualifier = qualifier
            continue

        if (
            active_qualifier is not None
            and participant["identity_type"] == "named"
        ):
            participant["certainty"] = (
                "scope_ambiguous"
            )

            participant["possible_qualifier_raw"] = (
                active_qualifier
            )

            scope_ambiguous = True

    # and probably などは後続のセミコロン区切り
    # にも影響する可能性があるため記録する。
    context_review_required = (
        scope_ambiguous
        or introduction is not None
    )

    return {
        **result,
        "status": "parsed_mixed",
        "reason": None,
        "names": [
            participant["name"]
            for participant in participants
        ],
        "participants": participants,
        "roles": parsed_roles,
        "identity_type": "mixed",
        "certainty": "mixed",
        "introduction_raw": introduction,
        "scope_ambiguous": scope_ambiguous,
        "context_review_required": (
            context_review_required
        ),
    }


def parse_mixed(results, roles):
    pattern = build_role_pattern(roles)

    return [
        parse_mixed_candidate(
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
        for status in MIXED_STATUSES
    )

    print("=== MIXED PERSONNEL SUMMARY ===")
    print(f"Total segments: {len(after)}")

    previously_deferred = sum(
        result["status"] == "deferred"
        for result in before
    )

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
        if result["status"] != "parsed_mixed":
            continue

        print(
            f"\n{result['source_id']} / "
            f"Block {result['block_number']} / "
            f"Segment {result['segment_number']}"
        )

        print(f"Raw: {result['text_raw']}")

        print(
            "Scope ambiguous: "
            f"{result['scope_ambiguous']}"
        )

        print(
            "Context review required: "
            f"{result['context_review_required']}"
        )

        for participant in result["participants"]:
            print(
                f"  Name: "
                f"{participant['name']}"
            )

            print(
                f"  Identity: "
                f"{participant['identity_type']}"
            )

            print(
                f"  Certainty: "
                f"{participant['certainty']}"
            )

            print(
                f"  Qualifier: "
                f"{participant['qualifier_raw']!r}"
            )

            print(
                "  Possible qualifier: "
                f"{participant.get('possible_qualifier_raw')!r}"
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
