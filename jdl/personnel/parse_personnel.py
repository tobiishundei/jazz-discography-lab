import json
import re
from collections import Counter
from pathlib import Path


from jdl.paths import dictionary_root



ROLES_PATH = dictionary_root() / "roles.json"


SPECIAL_PATTERN = re.compile(
    r"\b("
    r"probably|possibly|unknown|unidentified|"
    r"including|others|or|same|and|with|"
    r"accompanied|as by|personnel"
    r")\b",
    re.IGNORECASE,
)


def load_roles():
    data = json.loads(
        ROLES_PATH.read_text(encoding="utf-8")
    )

    roles = {}

    for category, values in data["categories"].items():
        for role in values:
            roles[role.casefold()] = {
                "role": role,
                "category": category,
            }

    return roles


def parse_candidate(candidate, roles):
    text = candidate["text_raw"]

    result = {
        **candidate,
        "status": "unparsed",
        "reason": None,
        "names": [],
        "roles": [],
    }

    from .personnel_syntax import has_unsafe_special, recognize_partial_sequence

    # Only try the restricted partial parser for otherwise unresolved input;
    # ordinary successful recognition always retains its established result.
    normalized = text.strip().removesuffix(".")
    if (
        "#" in text
        or ":" in text
        or has_unsafe_special(text, roles, SPECIAL_PATTERN)
    ):
        partial = recognize_partial_sequence(normalized, roles, SPECIAL_PATTERN)
        if partial is not None:
            return {**result, **partial}
        result["status"] = "deferred"
        result["reason"] = "Complex personnel notation"
        return result

    from .personnel_syntax import recognize_sequence

    try:
        names, aliases, sequence, person_modifiers = recognize_sequence(
            normalized, roles, include_person_modifiers=True)
    except ValueError as exc:
        partial = recognize_partial_sequence(normalized, roles, SPECIAL_PATTERN)
        if partial is not None:
            return {**result, **partial}
        result["reason"] = str(exc)
        return result

    result["names"] = names
    result["roles"] = [role for role, _ in sequence]
    if aliases:
        result["person_aliases"] = aliases
    if person_modifiers:
        result["person_modifiers"] = person_modifiers

    result["status"] = "parsed"

    return result


def parse_personnel(candidates, roles):
    return [
        parse_candidate(candidate, roles)
        for candidate in candidates
    ]


def print_summary(results, roles):
    counts = Counter(
        result["status"]
        for result in results
    )

    total = len(results)
    parsed = counts["parsed"]

    print("=== PERSONNEL PARSING SUMMARY ===")
    print(f"Dictionary roles: {len(roles)}")
    print(f"Total segments: {total}")
    print(f"Parsed: {parsed}")
    print(f"Partially parsed: {counts['parsed_partial']}")
    print(f"Deferred: {counts['deferred']}")
    print(f"Unparsed: {counts['unparsed']}")

    if total:
        print(f"Parsed rate: {parsed / total:.2%}")

    assignments = sum(
        len(result["names"]) * len(result["roles"])
        for result in results
        if result["status"] == "parsed"
    )

    print(f"Candidate role assignments: {assignments}")

    print("\n=== ROLE ASSIGNMENT COUNTS ===")

    role_counts = Counter()

    for result in results:
        if result["status"] != "parsed":
            continue

        for role in result["roles"]:
            role_counts[role["role"]] += len(
                result["names"]
            )

    for role, count in role_counts.most_common():
        print(f"{role:20} {count:5}")


def print_unparsed(results):
    print("\n=== UNPARSED SEGMENTS ===")

    selected = [
        result
        for result in results
        if result["status"] == "unparsed"
    ]

    if not selected:
        print("None")
        return

    for result in selected:
        print(
            f"{result['source_id']} / "
            f"Block {result['block_number']} / "
            f"Segment {result['segment_number']}"
        )
        print(f"  Raw: {result['text_raw']}")
        print(f"  Reason: {result['reason']}")


def print_session(results, source_id):
    print("\n" + "=" * 60)
    print(f"Session ID: {source_id}")

    for result in results:
        if result["source_id"] != source_id:
            continue

        print(
            f"\nBlock {result['block_number']} / "
            f"Segment {result['segment_number']}"
        )

        print(f"Raw: {result['text_raw']}")
        print(f"Status: {result['status']}")

        if result["status"] == "parsed":
            for name in result["names"]:
                for role in result["roles"]:
                    print(
                        f"  {name} -> "
                        f"{role['role']} "
                        f"({role['category']})"
                    )
        else:
            print(f"Reason: {result['reason']}")


if __name__ == "__main__":
    raise SystemExit("This module is an analysis library. Use python -m common_json --help.")
