import re
from copy import deepcopy

from jdl.personnel.parse_personnel import (
    SPECIAL_PATTERN,
    parse_candidate,
)

UNKNOWN_MEMBERSHIP_PATTERN = re.compile(
    r"^(?P<group>"
    r"unidentified musicians"
    r"|personnel unknown"
    r")\s+"
    r"(?P<qualifier>(?:but\s+)?possibly including)"
    r"\s+(?P<body>.+)$",
    re.IGNORECASE,
)

NAMED_MEMBERSHIP_PATTERN = re.compile(
    r"^(?P<group>[^,;:#]+\s+"
    r"(?:Singers|Band|Orchestra|Ensemble|"
    r"Quartet|Quintet|Sextet|Septet|Octet))"
    r",\s*(?P<qualifier>including)"
    r"\s+(?P<body>.+)$",
    re.IGNORECASE,
)

UNKNOWN_COMPOSITE_PATTERN = re.compile(
    r"^(?P<group>unidentified strings)"
    r",\s*(?P<body>.+)$",
    re.IGNORECASE,
)

GROUP_NAME_PATTERN = re.compile(
    r"\b(?:band|orchestra|ensemble|"
    r"quartet|quintet|sextet|septet|octet|"
    r"singers|sidemen|musicians|strings)\b",
    re.IGNORECASE,
)

LEADING_NUMBER_PATTERN = re.compile(
    r"^\d+\s+"
)

MEMBERSHIP_STATUSES = {
    "parsed_group_membership",
    "parsed_composite",
}

def parse_named_component(result, body, roles):
    parsed = parse_candidate(
        {
            **result,
            "text_raw": body,
        },
        roles,
    )

    if parsed["status"] != "parsed":
        return None

    names = parsed.get("names", [])
    parsed_roles = parsed.get("roles", [])

    if len(names) != 1 or not parsed_roles:
        return None

    name = names[0].strip()

    if (
        not name
        or name.casefold() in roles
        or SPECIAL_PATTERN.search(name)
        or GROUP_NAME_PATTERN.search(name)
        or LEADING_NUMBER_PATTERN.search(name)
        or any(symbol in name for symbol in "#;:=")
    ):
        return None

    return {
        "identity_type": "named",
        "certainty": "stated",
        "names": deepcopy(names),
        "roles": deepcopy(parsed_roles),
        **{key: deepcopy(parsed[key]) for key in ("person_aliases", "person_modifiers") if key in parsed},
        "text_raw": body,
    }

def build_group_component(label, *, named=False):
    return {
        "identity_type": (
            "group" if named else "unknown_group"
        ),
        "certainty": (
            "stated" if named else "unknown"
        ),
        "group_type": (
            "named_ensemble"
            if named
            else "unidentified_ensemble"
        ),
        "group_label_raw": label,
        "text_raw": label,
        "names": [],
        "roles": [],
        "count_min": None,
        "count_max": None,
    }

def build_membership_result(
    result,
    group,
    member,
    qualifier,
    *,
    possible,
):
    member = deepcopy(member)

    member["certainty"] = (
        "possible" if possible else "stated"
    )

    member["membership_relation"] = (
        "possibly_included"
        if possible
        else "included"
    )

    member["membership_qualifier_raw"] = qualifier

    return {
        **deepcopy(result),
        "status": "parsed_group_membership",
        "reason": None,
        "identity_type": "group_membership",
        "certainty": (
            "mixed" if possible else "stated"
        ),
        "names": [],
        "roles": [],
        "components": [
            group,
            member,
        ],
        "membership_scope": "session_statement",
        "membership_exhaustive": False,
        "membership_verified": False,
        "context_review_required": True,
    }

def parse_unknown_membership(result, text, roles):
    match = UNKNOWN_MEMBERSHIP_PATTERN.fullmatch(
        text
    )

    if match is None:
        return result

    member = parse_named_component(
        result,
        match.group("body"),
        roles,
    )

    if member is None:
        return result

    group = build_group_component(
        match.group("group")
    )

    return build_membership_result(
        result,
        group,
        member,
        match.group("qualifier"),
        possible=True,
    )

def parse_named_membership(result, text, roles):
    match = NAMED_MEMBERSHIP_PATTERN.fullmatch(
        text
    )

    if match is None:
        return result

    label = match.group("group")

    if SPECIAL_PATTERN.search(label):
        return result

    member = parse_named_component(
        result,
        match.group("body"),
        roles,
    )

    if member is None:
        return result

    group = build_group_component(
        label,
        named=True,
    )

    return build_membership_result(
        result,
        group,
        member,
        match.group("qualifier"),
        possible=False,
    )

def parse_unknown_composite(result, text, roles):
    match = UNKNOWN_COMPOSITE_PATTERN.fullmatch(
        text
    )

    if match is None:
        return result

    member = parse_named_component(
        result,
        match.group("body"),
        roles,
    )

    if member is None:
        return result

    group = build_group_component(
        match.group("group")
    )

    return {
        **deepcopy(result),
        "status": "parsed_composite",
        "reason": None,
        "identity_type": "composite",
        "certainty": "mixed",
        "names": [],
        "roles": [],
        "components": [
            group,
            member,
        ],
    }

def parse_membership_candidate(result, roles):
    if result["status"] != "deferred":
        return result

    text = (
        result["text_raw"]
        .strip()
        .removesuffix(".")
    )

    if any(symbol in text for symbol in "#;:="):
        return result

    for parser in (
        parse_unknown_membership,
        parse_named_membership,
        parse_unknown_composite,
    ):
        parsed = parser(
            result,
            text,
            roles,
        )

        if parsed["status"] != "deferred":
            return parsed

    return result

def parse_personnel_memberships(results, roles):
    return [
        parse_membership_candidate(
            result,
            roles,
        )
        for result in results
    ]
