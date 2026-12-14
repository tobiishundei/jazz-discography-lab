from collections import Counter




def extract_personnel_candidates(metadata):
    candidates = []

    for block in metadata:
        if block["block_type"] != "unclassified_text":
            continue

        text = block["text_raw"]

        segments = [
            segment.strip()
            for segment in text.split(";")
            if segment.strip()
        ]

        for segment_number, segment in enumerate(
            segments,
            start=1,
        ):
            candidates.append({
                "source_id": block["source_id"],
                "section": block["section"],
                "session_title": block["session_title"],
                "block_number": block["block_number"],
                "segment_number": segment_number,
                "text_raw": segment,
            })

    return candidates


def print_summary(candidates):
    print("=== PERSONNEL CANDIDATE SUMMARY ===")
    print(f"Total segments: {len(candidates)}")

    blocks = {
        (
            candidate["source_id"],
            candidate["block_number"],
        )
        for candidate in candidates
    }

    print(f"Source blocks: {len(blocks)}")

    counts = Counter(
        candidate["section"]
        for candidate in candidates
    )

    print("\n=== SEGMENTS BY SECTION ===")

    for section, count in counts.items():
        print(f"{section:20} {count:5}")

    print("\n=== COMMA COUNT DISTRIBUTION ===")

    comma_counts = Counter(
        candidate["text_raw"].count(",")
        for candidate in candidates
    )

    for count, frequency in sorted(
        comma_counts.items()
    ):
        print(f"{count:3} commas: {frequency:5}")


def print_role_candidates(candidates):
    counts = Counter()

    for candidate in candidates:
        text = candidate["text_raw"]

        if "," not in text:
            continue

        suffix = text.rsplit(",", 1)[-1].strip()

        suffix = suffix.rstrip(".")

        counts[suffix] += 1

    print("\n=== POSSIBLE ROLE SUFFIXES ===")

    for suffix, count in counts.most_common():
        print(f"{count:5}  {suffix}")


def print_special_cases(candidates):
    keywords = (
        "probably",
        "possibly",
        "unknown",
        "unidentified",
        "as by",
        "same ",
        "including",
    )

    print("\n=== SPECIAL CASES ===")

    for candidate in candidates:
        text = candidate["text_raw"]

        if (
            any(
                keyword in text.lower()
                for keyword in keywords
            )
            or "#" in text
            or "," not in text
        ):
            print(
                f"{candidate['source_id']} / "
                f"Block {candidate['block_number']} / "
                f"Segment {candidate['segment_number']}: "
                f"{text}"
            )


def print_session(candidates, source_id):
    print("\n" + "=" * 60)
    print(f"Session ID: {source_id}")

    for candidate in candidates:
        if candidate["source_id"] != source_id:
            continue

        print(
            f"Block {candidate['block_number']} / "
            f"Segment {candidate['segment_number']}: "
            f"{candidate['text_raw']}"
        )


if __name__ == "__main__":
    raise SystemExit("This module is an analysis library. Use python -m common_json --help.")
