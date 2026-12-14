from collections import Counter




def classify_block(block):
    if block["tag"] == "table":
        return "recordings"

    if block["tag"] != "p":
        return "unknown"

    text = block["text"].strip()
    normalized = text.lower()

    if "date" in block["classes"]:
        return "date"

    if text.startswith(("*", "=")):
        return "releases"

    if normalized.startswith("same personnel"):
        return "personnel_reference"

    if normalized.startswith("same session"):
        return "session_reference"

    if normalized.startswith("same "):
        return "other_reference"

    if not text:
        return "empty"

    return "unclassified_text"


def extract_metadata(sessions):
    metadata = []

    for session in sessions:
        for block_number, block in enumerate(
            session["blocks"],
            start=1,
        ):
            metadata.append({
                "source_id": session["source_id"],
                "section": session["section"],
                "session_title": session["title"],
                "block_number": block_number,
                "block_type": classify_block(block),
                "text_raw": block["text"],
                "html_raw": block["html"],
            })

    return metadata


def print_summary(metadata):
    counts = Counter(
        block["block_type"]
        for block in metadata
    )

    print("=== METADATA SUMMARY ===")
    print(f"Total blocks: {len(metadata)}")

    print("\n=== BLOCK TYPES ===")

    for block_type, count in counts.most_common():
        print(f"{block_type:24} {count:5}")

    print("\n=== REFERENCE BLOCKS ===")

    for block in metadata:
        if block["block_type"].endswith("_reference"):
            print(
                f"{block['source_id']} / "
                f"Block {block['block_number']}: "
                f"{block['text_raw']}"
            )

    print("\n=== UNCLASSIFIED TEXT SAMPLES ===")

    selected = [
        block
        for block in metadata
        if block["block_type"] == "unclassified_text"
    ]

    for block in selected[:20]:
        print(
            f"{block['source_id']} / "
            f"Block {block['block_number']}: "
            f"{block['text_raw']}"
        )


def print_session(metadata, source_id):
    selected = [
        block
        for block in metadata
        if block["source_id"] == source_id
    ]

    print("\n" + "=" * 60)
    print(f"Session ID: {source_id}")

    for block in selected:
        print(
            f"\nBlock {block['block_number']}: "
            f"{block['block_type']}"
        )

        if block["block_type"] != "recordings":
            print(block["text_raw"])


if __name__ == "__main__":
    raise SystemExit("This module is an analysis library. Use python -m common_json --help.")
