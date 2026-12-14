import re





from jdl.personnel.parse_personnel import (
    SPECIAL_PATTERN,
    parse_candidate,
)


COUNTED_ROLE_PATTERN = re.compile(
    r"^(?P<count>[0-9]+)\s+"
    r"(?P<role>.+)$"
)

PLURAL_ROLES = {
    "oboes": "oboe",
    "violins": "violin",
    "violas": "viola",
    "cellos": "cello",
    "harps": "harp",
    "trumpets": "trumpet",
    "trombones": "trombone",
    "clarinets": "clarinet",
    "flutes": "flute",
    "bassoons": "bassoon",
    "guitars": "guitar",
}

GENERIC_GROUP_NAMES = {
    "band",
    "orchestra",
    "ensemble",
    "choir",
    "chorus",
}


def parse_counted_role(text, roles):
    match = COUNTED_ROLE_PATTERN.fullmatch(
        text.strip()
    )

    if match is None:
        return None

    count = int(match.group("count"))

    if not 1 <= count <= 10000:
        return None

    role_raw = match.group("role")
    role_key = role_raw.casefold()

    role_key = PLURAL_ROLES.get(
        role_key,
        role_key,
    )

    if role_key not in roles:
        return None

    return {
        "identity_type": "unknown_group",
        "certainty": "unknown",
        "names": [],
        "count_min": count,
        "count_max": count,
        "text_raw": text,
        "roles": [
            {
                **roles[role_key],
                "role_raw": role_raw,
            }
        ],
    }


def refine_composite(result, roles):
    if result["status"] != "parsed":
        return result

    text = (
        result["text_raw"]
        .strip()
        .removesuffix(".")
    )

    if "#" in text or ":" in text:
        return result

    if SPECIAL_PATTERN.search(text):
        return result

    parts = [
        part.strip()
        for part in text.split(",")
    ]

    components = []
    position = 0

    while position < len(parts):
        component = parse_counted_role(
            parts[position],
            roles,
        )

        if component is None:
            break

        components.append(component)
        position += 1

    if not components:
        return result

    remaining = parts[position:]

    if not remaining:
        return result

    remaining_text = ", ".join(remaining)

    parsed = parse_candidate(
        {
            **result,
            "text_raw": remaining_text,
        },
        roles,
    )

    if parsed["status"] != "parsed":
        return result

    if any(
        COUNTED_ROLE_PATTERN.search(name)
        or name.casefold() in GENERIC_GROUP_NAMES
        for name in parsed["names"]
    ):
        return result

    components.append({
        "identity_type": "named",
        "certainty": "stated",
        "names": parsed["names"],
        "roles": parsed["roles"],
        **{key: parsed[key] for key in ("person_aliases", "person_modifiers") if key in parsed},
        "text_raw": remaining_text,
    })

    return {
        **{key: value for key, value in result.items() if key not in ("person_aliases", "person_modifiers")},
        "status": "parsed_composite",
        "reason": None,
        "identity_type": "composite",
        "certainty": "mixed",
        "names": [],
        "roles": [],
        "components": components,
    }


def refine_group_role(result):
    if result["status"] not in {
        "parsed",
        "parsed_conditions",
    }:
        return result

    names = result.get("names", [])

    if len(names) != 1:
        return result

    name = names[0]

    if name.casefold() not in GENERIC_GROUP_NAMES or result.get("person_modifiers") or result.get("person_aliases"):
        return result

    return {
        **result,
        "status": "parsed_group_role",
        "reason": None,
        "identity_type": "group",
        "certainty": "stated",
        "group_type": "generic_ensemble",
        "group_label_raw": name,
        "names": [],
        "count_min": None,
        "count_max": None,
    }


def refine_candidate(result, roles):
    refined = refine_composite(
        result,
        roles,
    )

    if refined != result:
        return refined

    return refine_group_role(result)


def refine_personnel(results, roles):
    return [
        refine_candidate(result, roles)
        for result in results
    ]


def validate_refinement(before, after):
    if len(before) != len(after):
        raise ValueError(
            "Segment count changed"
        )

    preserved_fields = (
        "source_id",
        "section",
        "session_title",
        "block_number",
        "segment_number",
        "text_raw",
    )

    changed = 0

    for old, new in zip(before, after):
        for field in preserved_fields:
            if old[field] != new[field]:
                raise ValueError(
                    f"Original field changed: {field}"
                )

        if old == new:
            continue

        changed += 1

        if new["status"] not in {
            "parsed_composite",
            "parsed_group_role",
        }:
            raise ValueError(
                "Unexpected refinement status"
            )

        if new["names"]:
            raise ValueError(
                "Unexpected top-level names"
            )

        if new["status"] == "parsed_composite":
            if new["roles"]:
                raise ValueError(
                    "Unexpected top-level roles"
                )

            if not new.get("components"):
                raise ValueError(
                    "Missing composite components"
                )

        elif new["status"] == "parsed_group_role":
            if old["roles"] != new["roles"]:
                raise ValueError(
                    "Group roles changed"
                )

    print("\n=== INTEGRITY CHECK ===")
    print("Segment count preserved: OK")
    print("Original text preserved: OK")
    print("Source identifiers preserved: OK")
    print("Refinement structure validated: OK")
    print(f"Changed segments: {changed}")


def print_refinements(before, after):
    print("\n=== REFINED SEGMENTS ===")

    for old, new in zip(before, after):
        if old == new:
            continue

        print("\n" + "-" * 64)

        print(
            f"{new['source_id']} / "
            f"Block {new['block_number']} / "
            f"Segment {new['segment_number']}"
        )

        print(f"Raw: {new['text_raw']}")
        print(f"Previous status: {old['status']}")
        print(f"New status: {new['status']}")
        print(f"Identity: {new['identity_type']}")

        if new["status"] == "parsed_composite":
            for component in new["components"]:
                print("\n  Component:")
                print(
                    f"    Identity: "
                    f"{component['identity_type']}"
                )
                print(
                    f"    Names: "
                    f"{component['names']}"
                )
                print(
                    f"    Count min: "
                    f"{component.get('count_min')}"
                )
                print(
                    f"    Count max: "
                    f"{component.get('count_max')}"
                )
                print(
                    f"    Roles: "
                    f"{component['roles']}"
                )

        elif new["status"] == "parsed_group_role":
            print(
                f"Group: "
                f"{new['group_label_raw']}"
            )

            print(f"Roles: {new['roles']}")


if __name__ == "__main__":
    raise SystemExit("This module is an analysis library. Use python -m common_json --help.")
