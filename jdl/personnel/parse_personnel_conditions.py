import re
from collections import Counter



from jdl.personnel.parse_personnel import (
    SPECIAL_PATTERN,
)


NUMBER_PATTERN = re.compile(
    r"[0-9]+(?:-[0-9]+)?"
    r"(?:\s*,\s*[0-9]+(?:-[0-9]+)?)*"
)


def parse_number_spec(spec):
    if not NUMBER_PATTERN.fullmatch(spec):
        raise ValueError("Invalid number specification")

    numbers = []

    for part in spec.split(","):
        part = part.strip()

        if "-" in part:
            start, end = map(int, part.split("-"))

            if start < 1 or end < start or end > 10000:
                raise ValueError("Invalid number range")

            numbers.extend(range(start, end + 1))

        else:
            number = int(part)

            if not 1 <= number <= 10000:
                raise ValueError("Invalid number")

            numbers.append(number)

    return sorted(set(numbers))


def build_role_pattern(roles):
    alternatives = "|".join(
        re.escape(role)
        for role in sorted(
            roles,
            key=len,
            reverse=True,
        )
    )

    return re.compile(
        rf"(?P<role>{alternatives})"
        r"(?:\s*#\s*"
        r"(?P<numbers>"
        r"[0-9]+(?:-[0-9]+)?"
        r"(?:\s*,\s*[0-9]+(?:-[0-9]+)?)*"
        r"))?"
        r"\s*(?=,|$)",
        re.IGNORECASE,
    )


def apply_condition_groups(sequence, roles, *, allow_repeated_anchor=False):
    """Resolve suffix-sharing groups; repeated anchors are an opt-in trial.

    Unresolved mixed scope stays unassigned, never becomes all-track scope.
    """
    from .role_recognition import recognize_role

    parsed = [{**role, "number_spec_raw": spec,
               "numbers": parse_number_spec(spec) if spec is not None else None}
              for role, spec in sequence]
    start = 0
    group = 0
    previous = []
    for end, role in enumerate(parsed):
        if role["numbers"] is None:
            continue
        group += 1
        pending = parsed[start:end]
        suffix_shared = bool(pending) and all(
            item.get("role_raw") and
            recognize_role(item["role_raw"], roles) is None and
            role["role"].split()[-1] == item["role"].split()[-1] and
            item["role_raw"].casefold() != item["role"].casefold() and
            item["role"].casefold().startswith(item["role_raw"].casefold() + " ")
            for item in pending
        )
        repeated_anchor = (allow_repeated_anchor and bool(pending) and
            any(item["role"] == role["role"] for item in previous) and
            all(not set(item["numbers"]) & set(role["numbers"]) for item in previous))
        if suffix_shared or repeated_anchor:
            for item in pending:
                item["number_spec_raw"] = role["number_spec_raw"]
                item["numbers"] = list(role["numbers"])
        for item in parsed[start:end + 1]:
            if item["numbers"] is not None:
                item["condition_group_number"] = group
                previous.append(item)
        start = end + 1
    return parsed


def parse_condition_candidate(result, roles, pattern):
    if result["status"] != "deferred":
        return result

    text = result["text_raw"]

    if "#" not in text:
        return result

    from .personnel_syntax import has_unsafe_special

    if ":" in text or has_unsafe_special(text, roles, SPECIAL_PATTERN):
        return result

    normalized = text.strip().removesuffix(".")

    from .personnel_syntax import recognize_sequence

    try:
        names, aliases, sequence, person_modifiers = recognize_sequence(
            normalized, roles, include_person_modifiers=True)
        parsed_roles = apply_condition_groups(sequence, roles)
    except ValueError:
        return result

    updated = {
        **result,
        "status": "parsed_conditions",
        "reason": None,
        "names": names,
        "roles": parsed_roles,
    }
    if aliases:
        updated["person_aliases"] = aliases
    if person_modifiers:
        updated["person_modifiers"] = person_modifiers
    return updated


def parse_conditions(results, roles):
    pattern = build_role_pattern(roles)

    return [
        parse_condition_candidate(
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

    print("=== CONDITION PARSING SUMMARY ===")
    print(f"Total segments: {len(after)}")
    print(f"Previously parsed: {before_counts['parsed']}")
    print(f"Previously deferred: {before_counts['deferred']}")
    print(f"Parsed: {after_counts['parsed']}")
    print(f"Parsed conditions: {after_counts['parsed_conditions']}")
    print(f"Deferred: {after_counts['deferred']}")
    print(f"Unparsed: {after_counts['unparsed']}")

    parsed_total = (
        after_counts["parsed"]
        + after_counts["parsed_conditions"]
    )

    print(f"Partially parsed: {after_counts['parsed_partial']}")
    print(f"Total parsed: {parsed_total}")

    if after:
        print(f"Parsed rate: {parsed_total / len(after):.2%}")

    print("\n=== REMAINING DEFERRED SEGMENTS ===")

    for result in after:
        if result["status"] == "deferred":
            print(
                f"{result['source_id']} / "
                f"Block {result['block_number']} / "
                f"Segment {result['segment_number']}: "
                f"{result['text_raw']}"
            )


def print_session(results, source_id):
    print("\n" + "=" * 60)
    print(f"Session ID: {source_id}")

    for result in results:
        if result["source_id"] != source_id:
            continue

        print(f"\nRaw: {result['text_raw']}")
        print(f"Status: {result['status']}")

        for name in result["names"]:
            for role in result["roles"]:
                print(f"  Name: {name}")
                print(f"  Role: {role['role']}")
                print(
                    "  Number spec: "
                    f"{role.get('number_spec_raw')!r}"
                )
                print(
                    "  Numbers: "
                    f"{role.get('numbers')}"
                )


if __name__ == "__main__":
    raise SystemExit("This module is an analysis library. Use python -m common_json --help.")
