from collections import Counter
from copy import deepcopy


LINK_RULE_VERSION = 1

RELEASE_IDENTITY_FIELDS = (
    "source_id",
    "block_number",
    "line_number",
    "part_number",
)

ADOPTED_STATUSES = {
    "linked_exact",
    "linked_region_missing",
    "linked_title_reference",
}

REVIEW_STATUSES = {
    "review_multiple_exact",
    "review_multiple_numberless",
    "review_multiple_title_reference",
    "review_session_candidates",
    "review_cross_session",
    "unmatched",
}


def build_link_result(entry, status, reason, candidates):
    candidates = deepcopy(candidates)

    adopted = status in ADOPTED_STATUSES

    if adopted and len(candidates) != 1:
        raise ValueError(
            "Adopted link must have exactly one candidate"
        )

    return {
        **deepcopy(entry),
        "link_rule_version": LINK_RULE_VERSION,
        "link_status": status,
        "link_reason": reason,
        "link_candidates": candidates,
        "link_candidate_count": len(candidates),
        "adopted_candidates": (
            deepcopy(candidates) if adopted else []
        ),
        "adopted_candidate_count": (
            len(candidates) if adopted else 0
        ),
        "source_link_adopted": adopted,
        "review_required": status in REVIEW_STATUSES,
        "external_identity_verified": False,
        "physical_release_verified": False,
        "recording_assignment_verified": False,
    }


def link_numbered_reference(entry):
    session_candidates = entry["session_candidates"]

    exact_candidates = [
        candidate
        for candidate in session_candidates
        if (
            candidate["source_id"] == entry["source_id"]
            and candidate["same_session"] is True
            and candidate["label"] == entry["label"]
            and candidate["catalog_number_raw"]
            == entry["catalog_number_raw"]
            and candidate["region_raw"]
            == entry["region_raw"]
            and candidate["annotations_raw"]
            == entry["annotations_raw"]
            and candidate["region_status"] == "equal"
            and candidate["annotation_status"] == "equal"
        )
    ]

    if len(exact_candidates) == 1:
        return build_link_result(
            entry,
            "linked_exact",
            "Unique exact same-session identifier",
            exact_candidates,
        )

    if len(exact_candidates) > 1:
        return build_link_result(
            entry,
            "review_multiple_exact",
            "Multiple exact same-session identifiers",
            exact_candidates,
        )

    if len(session_candidates) == 1:
        candidate = session_candidates[0]

        if (
            candidate["source_id"] == entry["source_id"]
            and candidate["same_session"] is True
            and candidate["label"] == entry["label"]
            and candidate["catalog_number_raw"]
            == entry["catalog_number_raw"]
            and candidate["region_status"]
            == "one_side_missing"
            and (
                (entry["region_raw"] is None)
                != (candidate["region_raw"] is None)
            )
            and candidate["annotation_status"] == "equal"
            and candidate["annotations_raw"]
            == entry["annotations_raw"]
        ):
            return build_link_result(
                entry,
                "linked_region_missing",
                "Unique same-session identifier with "
                "one missing region",
                session_candidates,
            )

    if session_candidates:
        return build_link_result(
            entry,
            "review_session_candidates",
            "Same-session candidates require review",
            session_candidates,
        )

    cross_session_candidates = entry.get(
        "cross_session_candidates",
        [],
    )

    if cross_session_candidates:
        return build_link_result(
            entry,
            "review_cross_session",
            "Only cross-session candidates available",
            cross_session_candidates,
        )

    return build_link_result(
        entry,
        "unmatched",
        "No compatible release identifier",
        [],
    )


def get_special_candidates(reference, release_entries):
    status = reference["catalog_status"]

    if status == "parsed_numberless":
        comparison_field = "numberless_notation_raw"
    elif status == "parsed_title_reference":
        comparison_field = "title_reference_raw"
    else:
        return []

    comparison_value = reference.get(comparison_field)

    if not isinstance(comparison_value, str):
        return []

    if not comparison_value.strip():
        return []

    return [
        entry
        for entry in release_entries
        if (
            entry["source_id"] == reference["source_id"]
            and entry["catalog_status"] == status
            and entry["label"] == reference["label"]
            and entry.get(comparison_field)
            == comparison_value
        )
    ]


def link_special_reference(reference, release_entries):
    status = reference["catalog_status"]

    if status == "review_required":
        return build_link_result(
            reference,
            "unmatched",
            "Catalog reference requires review before linking",
            [],
        )

    if status == "deferred":
        return build_link_result(
            reference,
            "unmatched",
            "Catalog reference parsing is deferred",
            [],
        )

    if status == "parsed_unissued":
        return build_link_result(
            reference,
            "release_status_only",
            "Explicit unissued notation",
            [],
        )

    if status == "parsed_rejected":
        return build_link_result(
            reference,
            "recording_status_only",
            "Explicit rejected notation",
            [],
        )

    candidates = get_special_candidates(
        reference,
        release_entries,
    )

    if status == "parsed_numberless":
        if candidates:
            return build_link_result(
                reference,
                "review_multiple_numberless",
                "Numberless notation does not establish "
                "individual release identity",
                candidates,
            )

        return build_link_result(
            reference,
            "unmatched",
            "No same-session numberless identifier",
            [],
        )

    if status == "parsed_title_reference":
        if len(candidates) == 1:
            return build_link_result(
                reference,
                "linked_title_reference",
                "Unique same-session title reference",
                candidates,
            )

        if len(candidates) > 1:
            return build_link_result(
                reference,
                "review_multiple_title_reference",
                "Multiple same-session title references",
                candidates,
            )

        return build_link_result(
            reference,
            "unmatched",
            "No same-session title reference",
            [],
        )

    raise ValueError(
        f"Unsupported special reference status: {status}"
    )


def link_numbered_references(entries):
    return [
        link_numbered_reference(entry)
        for entry in entries
    ]


def link_special_references(references, release_entries):
    return [
        link_special_reference(reference, release_entries)
        for reference in references
    ]


def get_release_identity(entry):
    return tuple(
        entry[field]
        for field in RELEASE_IDENTITY_FIELDS
    )


def get_unlinked_special_releases(
    release_entries,
    special_links,
):
    candidate_identities = {
        get_release_identity(candidate)
        for result in special_links
        for candidate in result["link_candidates"]
    }

    return [
        deepcopy(entry)
        for entry in release_entries
        if get_release_identity(entry)
        not in candidate_identities
    ]


def print_summary(numbered_links, special_links):
    print("=== NUMBERED RELEASE LINKS ===")
    print(f"Total: {len(numbered_links)}")

    for status, count in sorted(
        Counter(
            result["link_status"]
            for result in numbered_links
        ).items()
    ):
        print(f"{status}: {count}")

    print()
    print("=== SPECIAL RELEASE LINKS ===")
    print(f"Total: {len(special_links)}")

    for status, count in sorted(
        Counter(
            result["link_status"]
            for result in special_links
        ).items()
    ):
        print(f"{status}: {count}")

    all_links = numbered_links + special_links

    print()
    print("=== COMBINED SUMMARY ===")
    print(f"Total results: {len(all_links)}")

    print(
        "Adopted source links:",
        sum(
            result["source_link_adopted"]
            for result in all_links
        ),
    )

    print(
        "Review required:",
        sum(
            result["review_required"]
            for result in all_links
        ),
    )

    print(
        "Candidate associations:",
        sum(
            result["link_candidate_count"]
            for result in all_links
        ),
    )

    print(
        "Adopted candidate associations:",
        sum(
            result["adopted_candidate_count"]
            for result in all_links
        ),
    )


def validate_results(
    numbered_entries,
    special,
    numbered_links,
    special_links,
    unlinked_special_releases,
    original_snapshot,
):
    all_links = numbered_links + special_links

    numbered_counts = Counter(
        result["link_status"]
        for result in numbered_links
    )

    special_counts = Counter(
        result["link_status"]
        for result in special_links
    )

    original_entries = (
        numbered_entries + special["recording"]
    )

    checks = {
        "Input data unchanged": (
            (numbered_entries, special)
            == original_snapshot
        ),
        "Numbered result count preserved": (
            len(numbered_links)
            == len(numbered_entries)
            == 1976
        ),
        "Special result count preserved": (
            len(special_links)
            == len(special["recording"])
            == 12
        ),
        "Original fields preserved": all(
            all(
                result.get(key) == value
                for key, value in entry.items()
            )
            for entry, result in zip(
                original_entries,
                all_links,
                strict=True,
            )
        ),
        "Expected numbered statuses": (
            numbered_counts == Counter({
                "linked_exact": 1966,
                "review_multiple_exact": 7,
                "linked_region_missing": 3,
            })
        ),
        "Expected special statuses": (
            special_counts == Counter({
                "review_multiple_numberless": 4,
                "linked_title_reference": 3,
                "release_status_only": 4,
                "recording_status_only": 1,
            })
        ),
        "Candidate counts consistent": all(
            result["link_candidate_count"]
            == len(result["link_candidates"])
            for result in all_links
        ),
        "Adopted counts consistent": all(
            result["adopted_candidate_count"]
            == len(result["adopted_candidates"])
            for result in all_links
        ),
        "Adopted links have one candidate": all(
            result["adopted_candidate_count"] == 1
            for result in all_links
            if result["source_link_adopted"]
        ),
        "Non-adopted links have no adopted candidates": all(
            not result["adopted_candidates"]
            for result in all_links
            if not result["source_link_adopted"]
        ),
        "Adopted candidates match retained candidates": all(
            result["adopted_candidates"]
            == result["link_candidates"]
            for result in all_links
            if result["source_link_adopted"]
        ),
        "Review candidates not adopted": all(
            not result["source_link_adopted"]
            for result in all_links
            if result["review_required"]
        ),
        "Adopted links remain within session": all(
            candidate["source_id"] == result["source_id"]
            for result in all_links
            for candidate in result["adopted_candidates"]
        ),
        "Multiple exact candidates preserved": all(
            result["link_candidate_count"] == 2
            for result in numbered_links
            if result["link_status"]
            == "review_multiple_exact"
        ),
        "Numberless candidates preserved": all(
            result["link_candidate_count"] == 3
            for result in special_links
            if result["link_status"]
            == "review_multiple_numberless"
        ),
        "Status-only references have no candidates": all(
            not result["link_candidates"]
            for result in special_links
            if result["link_status"] in {
                "release_status_only",
                "recording_status_only",
            }
        ),
        "Unlinked special releases preserved": (
            len(unlinked_special_releases) == 3
            and all(
                entry["label"] == "Dial"
                and entry["catalog_status"]
                == "parsed_numberless"
                for entry in unlinked_special_releases
            )
        ),
        "Expected adopted source link count": (
            sum(
                result["source_link_adopted"]
                for result in all_links
            ) == 1972
        ),
        "Expected review count": (
            sum(
                result["review_required"]
                for result in all_links
            ) == 11
        ),
        "Expected candidate association count": (
            sum(
                result["link_candidate_count"]
                for result in all_links
            ) == 1998
        ),
        "No external identity inferred": all(
            result["external_identity_verified"] is False
            for result in all_links
        ),
        "No physical release identity inferred": all(
            result["physical_release_verified"] is False
            for result in all_links
        ),
        "No recording assignment inferred": all(
            result["recording_assignment_verified"]
            is False
            for result in all_links
        ),
        "Deterministic numbered results": (
            link_numbered_references(numbered_entries)
            == numbered_links
        ),
        "Deterministic special results": (
            link_special_references(
                special["recording"],
                special["release"],
            ) == special_links
        ),
    }

    print()
    print("=== INTEGRITY CHECK ===")

    for name, passed in checks.items():
        print(f"{name}: {'OK' if passed else 'FAILED'}")

    passed_count = sum(checks.values())

    print()
    print(f"Passed checks: {passed_count}/{len(checks)}")

    if not all(checks.values()):
        raise RuntimeError(
            "Release link integrity checks failed"
        )

    print("RESULT: OK")


if __name__ == "__main__":
    raise SystemExit("This module is an analysis library. Use python -m common_json --help.")
