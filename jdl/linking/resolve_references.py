from collections import Counter
import re
import unicodedata



from jdl.extraction.extract_metadata import (
    classify_block,
)


REFERENCE_TYPES = {
    "personnel_reference",
    "session_reference",
    "other_reference",
}


def normalized_title(title):
    """Compare headings only; retain the original titles in source records."""
    title = unicodedata.normalize("NFC", title).casefold()
    return re.sub(r"^the ", "", " ".join(title.split()), count=1)


def resolve_references(sessions, metadata):
    """Resolve backwards in source order to the original explicit block.

    A missing or unresolved preceding reference is a boundary, not an
    invitation to search older headings. Preserve inherited review reasons.
    Do not interpret qualified/modified reference phrases as exact identity.
    """
    if len({s["source_id"] for s in sessions}) != len(sessions):
        raise ValueError("Duplicate session source IDs")

    results = {}
    previous = None
    previous_state = None
    previous_targets = set()
    for session in sessions:
        sid = session["source_id"]
        state = None
        targets = set()
        for number, block in enumerate(session["blocks"], 1):
            kind = classify_block(block)
            if kind == "unclassified_text":
                state = dict(target_source_id=sid, target_block_number=number,
                             target_text_raw=block["text"], review_reasons=[])
                targets.add((sid, number))
                continue
            if kind not in REFERENCE_TYPES:
                continue
            result = dict(source_id=sid, block_number=number,
                          reference_type=kind, text_raw=block["text"],
                          scope=None, status="unresolved", target_source_id=None,
                          target_block_number=None, target_text_raw=None,
                          candidate_count=0, review_reasons=[])
            reasons = result["review_reasons"]
            phrase = " ".join(block["text"].casefold().split())
            if kind == "other_reference":
                reasons.append("Unsupported reference type")
                target = None
            elif phrase not in ("same personnel", "same personnel.",
                                "same session", "same session."):
                reasons.append("Qualified reference requires review")
                target = None
            elif state is not None:
                result["scope"] = "within_session"
                target = state
                result["candidate_count"] = 1 if target.get("target_source_id") else 0
            else:
                result["scope"] = "between_sessions"
                target = None
                if number != 1:
                    reasons.append("No preceding personnel block")
                elif previous is None:
                    reasons.append("No previous session")
                elif previous["section"] != session["section"]:
                    reasons.append("Reference crosses section boundary")
                else:
                    target = previous_state
                    result["candidate_count"] = len(previous_targets)
                    if kind == "personnel_reference" and normalized_title(previous["title"]) != normalized_title(session["title"]):
                        reasons.append("Session titles differ")
                    if kind == "session_reference":
                        reasons.append("Cross-session identity requires review")
                    if len(previous_targets) > 1:
                        reasons.append("Multiple personnel blocks in previous session")
            if target is None or target.get("target_source_id") is None:
                if target is not None:
                    reasons.extend(target["review_reasons"])
                if not reasons:
                    reasons.append("No personnel candidate found")
                elif target is not None:
                    reasons.append("No personnel candidate found")
            else:
                for key in ("target_source_id", "target_block_number", "target_text_raw"):
                    result[key] = target[key]
                reasons.extend(target["review_reasons"])
                if "#" in target["target_text_raw"]:
                    reasons.append("Numbered personnel conditions")
                result["candidate_count"] = max(1, result["candidate_count"])
                targets.add((result["target_source_id"], result["target_block_number"]))
                result["status"] = "review_required" if reasons else "candidate"
            result["review_reasons"] = list(dict.fromkeys(reasons))
            results[sid, number] = result
            # An unresolved reference replaces, rather than bypasses, state.
            state = result
        previous, previous_state, previous_targets = session, state, targets

    return [results[r["source_id"], r["block_number"]]
            for r in metadata if r["block_type"] in REFERENCE_TYPES]


def print_summary(results):
    print("=== REFERENCE RESOLUTION SUMMARY ===")

    print(f"Total references: {len(results)}")

    status_counts = Counter(
        result["status"]
        for result in results
    )

    for status in (
        "candidate",
        "review_required",
        "unresolved",
    ):
        print(
            f"{status:24} "
            f"{status_counts[status]:5}"
        )

    print("\n=== REFERENCE SCOPES ===")

    scope_counts = Counter(
        result["scope"]
        for result in results
    )

    for scope, count in scope_counts.items():
        print(f"{str(scope):24} {count:5}")


def print_results(results):
    print("\n=== REFERENCE DETAILS ===")

    for result in results:
        print("\n" + "-" * 64)

        print(
            f"Source: {result['source_id']} / "
            f"Block {result['block_number']}"
        )

        print(f"Raw: {result['text_raw']}")

        print(
            f"Type: {result['reference_type']}"
        )

        print(f"Scope: {result['scope']}")
        print(f"Status: {result['status']}")

        print(
            f"Candidate count: "
            f"{result['candidate_count']}"
        )

        print(
            f"Target: "
            f"{result['target_source_id']} / "
            f"Block {result['target_block_number']}"
        )

        print(
            f"Target text: "
            f"{result['target_text_raw']}"
        )

        for reason in result["review_reasons"]:
            print(f"Review: {reason}")


def validate_results(sessions, metadata, results):
    expected = [
        block
        for block in metadata
        if block["block_type"] in REFERENCE_TYPES
    ]

    if len(expected) != len(results):
        raise ValueError(
            "Reference count changed"
        )

    session_positions = {
        session["source_id"]: index
        for index, session in enumerate(sessions)
    }

    for original, result in zip(
        expected,
        results,
    ):
        for field in (
            "source_id",
            "block_number",
            "text_raw",
        ):
            if original[field] != result[field]:
                raise ValueError(
                    f"Original field changed: {field}"
                )

        if result["status"] == "unresolved":
            continue

        source_index = session_positions[
            result["source_id"]
        ]

        target_index = session_positions[
            result["target_source_id"]
        ]

        target_session = sessions[target_index]

        target_number = result[
            "target_block_number"
        ]

        if not (
            1 <= target_number
            <= len(target_session["blocks"])
        ):
            raise ValueError(
                "Invalid target block number"
            )

        target_block = target_session["blocks"][
            target_number - 1
        ]

        if (
            classify_block(target_block)
            != "unclassified_text"
        ):
            raise ValueError(
                "Invalid target block type"
            )

        if (
            target_block["text"]
            != result["target_text_raw"]
        ):
            raise ValueError(
                "Target text mismatch"
            )

        if target_index > source_index:
            raise ValueError(
                "Forward reference detected"
            )

        if target_index == source_index:
            if target_number >= result["block_number"]:
                raise ValueError(
                    "Invalid same-session reference"
                )

    print("\n=== INTEGRITY CHECK ===")
    print("Reference count preserved: OK")
    print("Original reference text preserved: OK")
    print("Target blocks validated: OK")
    print("Target text preserved: OK")
    print("Backward references validated: OK")


if __name__ == "__main__":
    raise SystemExit("This module is an analysis library. Use python -m common_json --help.")
