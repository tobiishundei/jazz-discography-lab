import json
import re
from collections import Counter
from pathlib import Path


from jdl.paths import dictionary_root


from jdl.catalog.parse_labels import (
    load_labels,
    build_label_patterns,
)

from jdl.catalog.validate_catalog_number import (
    validate_catalog_number,
)

from jdl.catalog.parse_catalog_numbers import (
    SINGLE_CATALOG_PATTERN,
    build_catalog_inspections,
    parse_single_catalogs,
)

from jdl.catalog.parse_catalog_qualifiers import (
    parse_catalog_qualifiers,
)

from jdl.catalog.parse_catalog_commas import (
    parse_catalog_commas,
)

from jdl.catalog.catalog_slash_analysis import (
    SLASH_TYPES,
    is_slash_target,
    analyze_slash_result,
)


RULES_PATH = dictionary_root() / "catalog_slash_rules.json"

EVIDENCE_STATUSES = {
    "supported",
    "partial",
    "series_supported",
}

RELEASE_RELATIONSHIPS = {
    "multi_disc_set",
    "release_variants",
    "release_variants_candidate",
}

INTERPRETATIONS = {
    "abbreviated_number_list",
    "explicit_number_pair",
    "numbered_range",
    "alternative_prefixes",
}

REGION_CODES = {
    "E", "F", "D", "G", "It",
    "J", "US", "Swd", "Sp", "Eu",
}

PARSED_STATUSES = {
    "parsed_single",
    "parsed_qualified",
    "parsed_multiple",
    "parsed_slash",
}

VALID_STATUSES = PARSED_STATUSES | {
    "deferred",
    "review_required",
}

MAX_RULE_CANDIDATES = 100

IDENTITY_FIELDS = (
    "source_id",
    "block_number",
    "line_number",
    "part_number",
)


def get_rule_key(rule):
    return (
        rule["label"],
        rule["region_raw"],
        rule["identifier_raw"],
        rule["slash_type"],
    )


def validate_rule(rule, sources):
    rule_id = rule["rule_id"]

    if not isinstance(rule_id, str) or not rule_id:
        raise ValueError("Invalid rule ID")

    if not isinstance(rule["label"], str) or not rule["label"]:
        raise ValueError(
            f"{rule_id}: invalid label"
        )

    region = rule["region_raw"]

    if region is not None and region not in REGION_CODES:
        raise ValueError(
            f"{rule_id}: invalid region"
        )

    identifier = rule["identifier_raw"]

    if not isinstance(identifier, str) or "/" not in identifier:
        raise ValueError(
            f"{rule_id}: missing slash identifier"
        )

    if rule["slash_type"] not in SLASH_TYPES - {
        "unclassified_slash"
    }:
        raise ValueError(
            f"{rule_id}: invalid slash type"
        )

    if rule["interpretation"] not in INTERPRETATIONS:
        raise ValueError(
            f"{rule_id}: invalid interpretation"
        )

    if rule["evidence_status"] not in EVIDENCE_STATUSES:
        raise ValueError(
            f"{rule_id}: invalid evidence status"
        )

    relationship = rule["release_relationship"]

    if relationship not in RELEASE_RELATIONSHIPS:
        raise ValueError(
            f"{rule_id}: invalid release relationship"
        )

    supported = (
        rule["evidence_status"] == "supported"
    )

    if (
        supported
        and relationship == "release_variants_candidate"
        and rule.get("evidence_scope")
        != "catalog_number_expansion"
    ):
        raise ValueError(
            f"{rule_id}: missing catalog expansion evidence scope"
        )

    if not supported and relationship != "release_variants_candidate":
        raise ValueError(
            f"{rule_id}: unsupported relationship"
        )

    candidates = rule["catalog_number_candidates"]

    if not isinstance(candidates, list):
        raise ValueError(
            f"{rule_id}: invalid candidate list"
        )

    if not 2 <= len(candidates) <= MAX_RULE_CANDIDATES:
        raise ValueError(
            f"{rule_id}: invalid candidate count"
        )

    for candidate in candidates:
        if not isinstance(candidate, str):
            raise ValueError(
                f"{rule_id}: candidate must be a string"
            )

        if not SINGLE_CATALOG_PATTERN.fullmatch(candidate):
            raise ValueError(
                f"{rule_id}: invalid catalog candidate"
            )

        if not re.search(r"[0-9]", candidate):
            raise ValueError(
                f"{rule_id}: candidate contains no digits"
            )

    if len(candidates) != len(set(candidates)):
        raise ValueError(
            f"{rule_id}: duplicate candidates"
        )

    media_count = rule["physical_media_count"]

    if media_count is not None:
        if type(media_count) is not int or media_count < 1:
            raise ValueError(
                f"{rule_id}: invalid physical media count"
            )

    if relationship != "multi_disc_set" and media_count is not None:
        raise ValueError(
            f"{rule_id}: unexpected physical media count"
        )

    source_ids = rule["source_ids"]

    if not isinstance(source_ids, list) or not source_ids:
        raise ValueError(
            f"{rule_id}: missing evidence sources"
        )

    if len(source_ids) != len(set(source_ids)):
        raise ValueError(
            f"{rule_id}: duplicate source IDs"
        )

    for source_id in source_ids:
        if source_id not in sources:
            raise ValueError(
                f"{rule_id}: unknown source ID {source_id!r}"
            )

    if not isinstance(rule["notes"], list):
        raise ValueError(
            f"{rule_id}: invalid notes"
        )


def load_slash_rules(path=RULES_PATH):
    data = json.loads(
        path.read_text(encoding="utf-8")
    )

    if (
        type(data["version"]) is not int
        or data["version"] not in {1, 2}
    ):
        raise ValueError(
            "Unsupported slash rule dictionary version"
        )

    sources = data["sources"]
    rules = data["rules"]

    if not isinstance(sources, dict) or not sources:
        raise ValueError("Invalid source dictionary")

    if not isinstance(rules, list) or not rules:
        raise ValueError("Invalid slash rule list")

    for source_id, source in sources.items():
        if not source.get("name"):
            raise ValueError(
                f"{source_id}: missing source name"
            )

        url = source.get("url")

        if url is not None:
            if not isinstance(url, str) or not url.startswith(
                ("https://", "http://")
            ):
                raise ValueError(
                    f"{source_id}: invalid source URL"
                )

    index = {}
    rule_ids = set()

    for rule in rules:
        validate_rule(rule, sources)

        rule_id = rule["rule_id"]
        key = get_rule_key(rule)

        if rule_id in rule_ids:
            raise ValueError(
                f"Duplicate rule ID: {rule_id}"
            )

        if key in index:
            raise ValueError(
                f"Duplicate rule key: {key!r}"
            )

        rule_ids.add(rule_id)
        index[key] = rule

    return data["version"], sources, index


def get_inspection_key(inspection):
    regions = inspection["region_tokens"]

    if len(regions) > 1:
        return None

    if inspection["annotation_tokens"]:
        return None

    region = regions[0] if regions else None

    return (
        inspection["label"],
        region,
        inspection["identifier_body_candidate"],
        inspection["slash_type"],
    )


def reconstruct_rule_candidates(inspection, rule):
    slash_type = inspection["slash_type"]
    interpretation = rule["interpretation"]

    if (
        slash_type == "shared_suffix_prefixes"
        and interpretation == "alternative_prefixes"
    ):
        suffix = inspection["slash_suffix_raw"]

        return [
            prefix + suffix
            for prefix in inspection["slash_prefix_tokens"]
        ]

    prefix = inspection["slash_prefix_raw"]
    tokens = inspection["slash_numeric_tokens"]

    if not tokens or prefix is None:
        return None

    first = tokens[0]

    if (
        slash_type == "equal_width_numeric_pair"
        and interpretation == "explicit_number_pair"
    ):
        return [
            prefix + token
            for token in tokens
        ]

    if (
        slash_type == "abbreviated_numeric_sequence"
        and interpretation == "abbreviated_number_list"
    ):
        return [
            prefix + first[:len(first) - len(token)] + token
            for token in tokens
        ]

    if (
        slash_type == "abbreviated_numeric_pair"
        and interpretation == "numbered_range"
    ):
        last_token = tokens[-1]

        end_raw = (
            first[:len(first) - len(last_token)]
            + last_token
        )

        start = int(first)
        end = int(end_raw)

        count = end - start + 1

        if not 2 <= count <= MAX_RULE_CANDIDATES:
            return None

        return [
            prefix + str(number).zfill(len(first))
            for number in range(start, end + 1)
        ]

    return None


def parse_catalog_slash(result, rules, patterns=None):
    if not is_slash_target(result):
        return result

    inspection = analyze_slash_result(result)

    parsed = {
        **inspection,
        "slash_rule_id": None,
        "slash_rule_status": "unmatched",
        "slash_interpretation": None,
        "slash_release_relationship": None,
        "slash_evidence_status": None,
        "slash_source_ids": [],
        "slash_notes": [],
        "slash_catalog_candidates": [],
        "slash_physical_media_count": None,
        "slash_media_format": None,
        "slash_identifier_assignment_verified": False,
    }

    if inspection["slash_type"] == "unclassified_slash":
        parsed["slash_rule_status"] = (
            "unsupported_structure"
        )
        return parsed

    key = get_inspection_key(inspection)

    if key is None:
        parsed["slash_rule_status"] = (
            "unsupported_qualifiers"
        )
        return parsed

    rule = rules.get(key)

    if rule is None:
        return parsed

    region = rule["region_raw"]
    body = rule["identifier_raw"]

    expected_remainder = (
        f"({region}) {body}"
        if region is not None
        else body
    )

    if result["remainder_raw"] != expected_remainder:
        parsed["slash_rule_status"] = (
            "raw_notation_mismatch"
        )
        return parsed

    candidates = reconstruct_rule_candidates(
        inspection,
        rule,
    )

    if candidates != rule["catalog_number_candidates"]:
        parsed["slash_rule_status"] = (
            "rule_candidate_mismatch"
        )

        parsed["catalog_status"] = "review_required"

        parsed["catalog_parse_reason"] = (
            "Slash rule candidates do not reconstruct "
            "from the original notation"
        )

        return parsed

    parsed.update({
        "slash_rule_id": rule["rule_id"],
        "slash_interpretation": rule["interpretation"],
        "slash_release_relationship": (
            rule["release_relationship"]
        ),
        "slash_evidence_status": rule["evidence_status"],
        "slash_source_ids": list(rule["source_ids"]),
        "slash_notes": list(rule["notes"]),
        "slash_catalog_candidates": list(candidates),
        "slash_physical_media_count": (
            rule["physical_media_count"]
        ),
        "slash_media_format": rule["media_format"],
    })

    if rule["evidence_status"] != "supported":
        parsed["slash_rule_status"] = (
            "candidate_only"
        )

        parsed["catalog_parse_reason"] = (
            "Slash notation has partial evidence"
        )

        return parsed

    # Validate every reconstructed catalog number.

    if patterns is None:
        _, labels = load_labels()
        patterns = build_label_patterns(labels)

    errors = []

    for candidate_number, candidate in enumerate(
        candidates,
        start=1,
    ):
        validation = validate_catalog_number(
            result["label"],
            candidate,
            patterns,
        )

        if validation["validation_status"] != "accepted":
            errors.append({
                "candidate_number": candidate_number,
                "candidate_raw": candidate,
                "catalog_validation": validation,
            })

    if errors:
        parsed.update({
            "slash_rule_status": "catalog_validation_failed",
            "slash_semantics_verified": False,
            "catalog_status": "review_required",
            "catalog_numbers": [],
            "catalog_count": 0,
            "catalog_parse_reason": (
                "One or more slash catalog candidates "
                "failed validation"
            ),
            "slash_candidate_errors": errors,
        })

        return parsed

    parsed.update({
        "slash_rule_status": "applied",
        "slash_semantics_verified": True,
        "catalog_status": "parsed_slash",
        "catalog_numbers": [
            {
                "catalog_number_raw": candidate,
                "region_raw": region,
                "annotations_raw": [],
            }
            for candidate in candidates
        ],
        "catalog_count": len(candidates),
        "catalog_parse_reason": None,
    })

    return parsed


def parse_catalog_slashes(results, rules, patterns=None):
    if patterns is None:
        _, labels = load_labels()
        patterns = build_label_patterns(labels)

    return [
        parse_catalog_slash(
            result,
            rules,
            patterns,
        )
        for result in results
    ]


def build_results(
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

    _, _, inspections = build_catalog_inspections(
        sessions,
        label_dictionary=label_dictionary,
        patterns=patterns,
    )

    singles = parse_single_catalogs(
        inspections,
        patterns,
    )

    qualified = parse_catalog_qualifiers(
        singles,
        patterns,
    )

    return parse_catalog_commas(
        qualified,
        patterns,
    )


def get_identity(result):
    return tuple(
        result[field]
        for field in IDENTITY_FIELDS
    )


def print_counter(title, values):
    counter = Counter(values)

    print(f"\n--- {title} ---")
    print(f"Unique values: {len(counter)}")

    for value, count in counter.most_common():
        print(f"{count:5d}  {value}")


def print_summary(version, sources, rules, results):
    statuses = Counter(
        result["catalog_status"]
        for result in results
    )

    slash_results = [
        result
        for result in results
        if "slash_rule_status" in result
    ]

    parsed_count = sum(
        statuses[status]
        for status in PARSED_STATUSES
    )

    total = len(results)

    rate = (
        parsed_count / total * 100
        if total else 0.0
    )

    print("=== CATALOG SLASH PARSING ===")

    print(f"Dictionary version: {version}")
    print(f"Registered rules: {len(rules)}")
    print(f"Registered sources: {len(sources)}")

    print(
        "Sources missing exact URL: "
        f"{sum(not source.get('url') for source in sources.values())}"
    )

    print(f"Identifier parts: {total}")
    print(f"Slash targets: {len(slash_results)}")

    print(f"Parsed single: {statuses['parsed_single']}")
    print(f"Parsed qualified: {statuses['parsed_qualified']}")
    print(f"Parsed multiple: {statuses['parsed_multiple']}")
    print(f"Parsed slash: {statuses['parsed_slash']}")

    print(f"Total parsed: {parsed_count}")
    print(f"Deferred: {statuses['deferred']}")
    print(f"Review required: {statuses['review_required']}")
    print(f"Parsing rate: {rate:.2f}%")

    print(
        "Slash catalog numbers: "
        f"{sum(len(r['catalog_numbers']) for r in slash_results)}"
    )

    print(
        "Slash catalog candidates: "
        f"{sum(len(r['slash_catalog_candidates']) for r in slash_results)}"
    )

    print(
        "Unconfirmed slash candidates: "
        f"{sum(len(r['slash_catalog_candidates']) for r in slash_results if r['slash_rule_status'] == 'candidate_only')}"
    )

    print(
        "Total extracted catalog numbers: "
        f"{sum(len(r['catalog_numbers']) for r in results)}"
    )

    print_counter(
        "SLASH RULE STATUSES",
        [
            result["slash_rule_status"]
            for result in slash_results
        ],
    )

    print_counter(
        "SLASH EVIDENCE STATUSES",
        [
            result["slash_evidence_status"]
            for result in slash_results
        ],
    )

    print_counter(
        "SLASH RELEASE RELATIONSHIPS",
        [
            result["slash_release_relationship"]
            for result in slash_results
        ],
    )

    print_counter(
        "DEFERRED REASONS",
        [
            result["catalog_parse_reason"]
            for result in results
            if result["catalog_status"] == "deferred"
        ],
    )


def print_details(results):
    print("\n=== SLASH PARSING DETAILS ===")

    for result in results:
        if "slash_rule_status" not in result:
            continue

        print(f"\nOriginal: {result['part_raw']!r}")

        print(
            "  Source: "
            f"{get_identity(result)!r}"
        )

        print(
            "  Rule ID: "
            f"{result['slash_rule_id']!r}"
        )

        print(
            "  Rule status: "
            f"{result['slash_rule_status']}"
        )

        print(
            "  Catalog status: "
            f"{result['catalog_status']}"
        )

        print(
            "  Evidence: "
            f"{result['slash_evidence_status']!r}"
        )

        print(
            "  Relationship: "
            f"{result['slash_release_relationship']!r}"
        )

        print(
            "  Candidates: "
            f"{result['slash_catalog_candidates']!r}"
        )

        print(
            "  Catalog numbers: "
            f"{result['catalog_numbers']!r}"
        )

        print(
            "  Physical media count: "
            f"{result['slash_physical_media_count']!r}"
        )

        print(
            "  Sources: "
            f"{result['slash_source_ids']!r}"
        )

        print(
            "  Notes: "
            f"{result['slash_notes']!r}"
        )

        print(
            "  Identifier assignment verified: "
            f"{result['slash_identifier_assignment_verified']}"
        )

        print(
            "  Reason: "
            f"{result['catalog_parse_reason']!r}"
        )


def validate_results(before, after, sources, rules):
    pairs = list(zip(before, after))

    slash_results = [
        result
        for result in after
        if "slash_rule_status" in result
    ]

    applied = [
        result
        for result in slash_results
        if result["slash_rule_status"] == "applied"
    ]

    candidate_only = [
        result
        for result in slash_results
        if result["slash_rule_status"] == "candidate_only"
    ]

    mutable_fields = {
        "catalog_status",
        "catalog_numbers",
        "catalog_count",
        "catalog_parse_reason",
    }

    checks = {
        "Identifier part count": (
            len(before) == len(after)
        ),

        "Identifier identities unique": (
            len({get_identity(r) for r in after})
            == len(after)
        ),

        "Identifier order preserved": (
            [get_identity(r) for r in before]
            == [get_identity(r) for r in after]
        ),

        "Original fields preserved": all(
            all(
                new.get(key) == value
                for key, value in old.items()
                if key not in mutable_fields
            )
            for old, new in pairs
        ),

        "Non-target results unchanged": all(
            old == new
            for old, new in pairs
            if not is_slash_target(old)
        ),

        "All slash targets accounted for": (
            sum(is_slash_target(r) for r in before)
            == len(slash_results)
        ),

        "Catalog statuses valid": all(
            r["catalog_status"] in VALID_STATUSES
            for r in after
        ),

        "Applied rules have supported evidence": all(
            r["slash_evidence_status"] == "supported"
            for r in applied
        ),

        "Applied rules have parsed status": all(
            r["catalog_status"] == "parsed_slash"
            for r in applied
        ),

        "Applied catalog counts consistent": all(
            r["catalog_count"] == len(r["catalog_numbers"])
            for r in applied
        ),

        "Applied numbers match candidates": all(
            [
                number["catalog_number_raw"]
                for number in r["catalog_numbers"]
            ] == r["slash_catalog_candidates"]
            for r in applied
        ),

        "Candidate-only results remain deferred": all(
            r["catalog_status"] == "deferred"
            for r in candidate_only
        ),

        "Candidate-only results have no accepted numbers": all(
            r["catalog_numbers"] == []
            and r["catalog_count"] == 0
            for r in candidate_only
        ),

        "No numbers generated by unapplied rules": all(
            r["catalog_numbers"] == []
            for r in slash_results
            if r["slash_rule_status"] != "applied"
        ),

        "Evidence sources exist": all(
            source_id in sources
            for r in slash_results
            for source_id in r["slash_source_ids"]
        ),

        "Rule IDs exist": all(
            r["slash_rule_id"] in {
                rule["rule_id"]
                for rule in rules.values()
            }
            for r in slash_results
            if r["slash_rule_id"] is not None
        ),

        "Physical identifier assignments not inferred": all(
            r["slash_identifier_assignment_verified"] is False
            for r in slash_results
        ),

        "Semantic verification limited to applied rules": all(
            r["slash_semantics_verified"]
            == (r["slash_rule_status"] == "applied")
            for r in slash_results
        ),

        "Unresolved results retain reasons": all(
            bool(r["catalog_parse_reason"])
            for r in slash_results
            if r["catalog_status"] in {
                "deferred",
                "review_required",
            }
        ),

        "Applied results have no parse error": all(
            r["catalog_parse_reason"] is None
            for r in applied
        ),
    }

    print("\n=== INTEGRITY CHECK ===")

    for name, passed in checks.items():
        print(
            f"{name}: "
            f"{'OK' if passed else 'FAIL'}"
        )

    if not all(checks.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    raise SystemExit("This module is an analysis library. Use python -m common_json --help.")
