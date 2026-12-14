import re
from collections import Counter, defaultdict


from jdl.extraction.extract_personnel import extract_personnel_candidates

from jdl.personnel.parse_personnel import (
    load_roles,
    parse_personnel,
)

from jdl.personnel.parse_personnel_conditions import parse_conditions
from jdl.personnel.parse_personnel_uncertainty import parse_uncertainty
from jdl.personnel.parse_personnel_alternatives import parse_alternatives
from jdl.personnel.parse_personnel_mixed import parse_mixed
from jdl.personnel.parse_personnel_groups import parse_groups
from jdl.personnel.parse_personnel_membership import parse_personnel_memberships


LEADING_NUMBER_PATTERN = re.compile(
    r"^\d+\s+"
)

GROUP_NAME_PATTERN = re.compile(
    r"\b("
    r"band|orchestra|ensemble|"
    r"quartet|quintet|sextet|"
    r"septet|octet|singers|"
    r"sidemen|musicians|strings"
    r")\b",
    re.IGNORECASE,
)

UNUSUAL_SYMBOL_PATTERN = re.compile(
    r"[#;:=]"
)


def build_personnel_results(sessions, metadata, *, roles=None):
    candidates = extract_personnel_candidates(
        metadata
    )

    roles = load_roles() if roles is None else roles

    results = parse_personnel(
        candidates,
        roles,
    )

    results = parse_conditions(
        results,
        roles,
    )

    results = parse_uncertainty(
        results,
        roles,
    )

    results = parse_alternatives(
        results,
        roles,
    )

    results = parse_mixed(
        results,
        roles,
    )

    results = parse_groups(
        results,
        roles,
    )

    results = parse_personnel_memberships(
        results,
        roles,
    )

    return results, roles


def get_candidate_names(result):
    if "components" in result:
        return [
            name
            for component in result["components"]
            for name in get_candidate_names(component)
        ]

    if "participants" in result:
        return [
            participant["name"]
            for participant in result["participants"]
            if participant["identity_type"] == "named"
        ]

    if "alternative_names" in result:
        return result["alternative_names"]

    if result.get("identity_type") in {
        "unknown",
        "unknown_group",
        "group",
    }:
        return []

    return result.get("names", [])


def make_finding(result, code, value=None):
    return {
        "source_id": result["source_id"],
        "block_number": result["block_number"],
        "segment_number": result["segment_number"],
        "status": result["status"],
        "code": code,
        "value": value,
        "text_raw": result["text_raw"],
    }


def analyze_personnel_quality(results, roles):
    findings = []

    for result in results:
        if result["status"] in {
            "deferred",
            "unparsed",
        }:
            findings.append(
                make_finding(
                    result,
                    "unresolved_statement",
                )
            )
            continue

        if result["status"] == "parsed_partial":
            findings.append(make_finding(result, "partial_statement"))

        if result.get(
            "context_review_required",
            False,
        ):
            findings.append(
                make_finding(
                    result,
                    "context_review",
                )
            )

        for name in get_candidate_names(result):
            normalized = name.strip().casefold()

            if LEADING_NUMBER_PATTERN.search(name):
                findings.append(
                    make_finding(
                        result,
                        "numbered_name",
                        name,
                    )
                )

            if normalized in roles:
                findings.append(
                    make_finding(
                        result,
                        "role_as_name",
                        name,
                    )
                )

            if (
                normalized == "band"
                or GROUP_NAME_PATTERN.search(name)
            ):
                findings.append(
                    make_finding(
                        result,
                        "possible_group_as_name",
                        name,
                    )
                )

            if UNUSUAL_SYMBOL_PATTERN.search(name):
                findings.append(
                    make_finding(
                        result,
                        "unusual_name_symbol",
                        name,
                    )
                )

    return findings


def analyze_reference_impact(
    references,
    findings,
):
    findings_by_block = defaultdict(list)

    for finding in findings:
        key = (
            finding["source_id"],
            finding["block_number"],
        )

        findings_by_block[key].append(
            finding
        )

    affected = []

    for reference in references:
        if reference["status"] == "unresolved":
            continue

        target_key = (
            reference["target_source_id"],
            reference["target_block_number"],
        )

        target_findings = findings_by_block.get(
            target_key,
            [],
        )

        if not target_findings:
            continue

        affected.append({
            "source_id": reference["source_id"],
            "block_number": reference["block_number"],
            "target_source_id": target_key[0],
            "target_block_number": target_key[1],
            "finding_count": len(target_findings),
            "finding_codes": sorted({
                finding["code"]
                for finding in target_findings
            }),
        })

    return affected


def print_summary(results, findings, affected):
    print("=== PERSONNEL QUALITY SUMMARY ===")
    print(f"Total segments: {len(results)}")
    print(f"Partially parsed: {sum(r['status'] == 'parsed_partial' for r in results)}")
    print(f"Total findings: {len(findings)}")

    counts = Counter(
        finding["code"]
        for finding in findings
    )

    for code, count in sorted(counts.items()):
        print(f"{code:30} {count:5}")

    affected_segments = {
        (
            finding["source_id"],
            finding["block_number"],
            finding["segment_number"],
        )
        for finding in findings
    }

    print(
        f"Affected segments: "
        f"{len(affected_segments)}"
    )

    print(
        f"Affected references: "
        f"{len(affected)}"
    )


def print_findings(findings):
    print("\n=== QUALITY FINDINGS ===")

    for finding in findings:
        print("\n" + "-" * 64)

        print(
            f"{finding['source_id']} / "
            f"Block {finding['block_number']} / "
            f"Segment {finding['segment_number']}"
        )

        print(f"Code: {finding['code']}")
        print(f"Status: {finding['status']}")
        print(f"Value: {finding['value']!r}")
        print(f"Raw: {finding['text_raw']}")


def print_reference_impact(affected):
    print("\n=== REFERENCE IMPACT ===")

    for item in affected:
        print("\n" + "-" * 64)

        print(
            f"Source: {item['source_id']} / "
            f"Block {item['block_number']}"
        )

        print(
            f"Target: {item['target_source_id']} / "
            f"Block {item['target_block_number']}"
        )

        print(
            f"Target findings: "
            f"{item['finding_count']}"
        )

        print(
            f"Finding codes: "
            f"{item['finding_codes']}"
        )


def print_session_results(results, source_id):
    print(f"\n=== SESSION {source_id} ===")

    for result in results:
        if result["source_id"] != source_id:
            continue

        print("\n" + "-" * 64)

        print(
            f"Block {result['block_number']} / "
            f"Segment {result['segment_number']}"
        )

        print(f"Raw: {result['text_raw']}")
        print(f"Status: {result['status']}")
        print(f"Names: {result.get('names')}")
        print(f"Roles: {result.get('roles')}")

        if "alternative_names" in result:
            print(
                f"Alternatives: "
                f"{result['alternative_names']}"
            )


if __name__ == "__main__":
    raise SystemExit("This module is an analysis library. Use python -m common_json --help.")
