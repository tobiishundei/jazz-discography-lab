from collections import Counter



def extract_sessions(soup):
    container = soup.select_one("#discography-data")

    if container is None:
        raise ValueError("Discography container not found")

    sessions = []
    current_section = None
    current_session = None

    for node in container.find_all(recursive=False):

        if node.name == "h2":
            current_section = node.get_text(" ", strip=True)
            current_session = None

        elif node.name == "h3":
            anchor = node.find("a")

            source_id = (
                anchor.get("name")
                if anchor is not None
                else None
            )

            current_session = {
                "source_id": source_id,
                "section": current_section,
                "title": node.get_text(" ", strip=True),
                "blocks": [],
            }

            sessions.append(current_session)

        elif current_session is not None:
            current_session["blocks"].append({
                "tag": node.name,
                "classes": node.get("class", []),
                "text": node.get_text(" ", strip=True),
                "html": str(node),
            })

    return sessions


def print_summary(sessions):
    print("=== EXTRACTION SUMMARY ===")
    print(f"Sessions: {len(sessions)}")

    sections = Counter(
        session["section"]
        for session in sessions
    )

    print("\n=== SESSIONS BY SECTION ===")

    for section, count in sections.items():
        print(f"{section:20} {count:4}")

    block_counts = Counter(
        block["tag"]
        for session in sessions
        for block in session["blocks"]
    )

    print("\n=== BLOCK COUNTS ===")

    for tag, count in block_counts.items():
        print(f"{tag:12} {count:5}")

    ids = [
        session["source_id"]
        for session in sessions
        if session["source_id"]
    ]

    duplicates = [
        source_id
        for source_id, count in Counter(ids).items()
        if count > 1
    ]

    print("\n=== ID CHECK ===")
    print(f"Missing IDs: {len(sessions) - len(ids)}")
    print(f"Duplicate IDs: {duplicates}")


def print_session(session):
    print("\n" + "=" * 60)

    print(f"ID: {session['source_id']}")
    print(f"Section: {session['section']}")
    print(f"Title: {session['title']}")

    for index, block in enumerate(
        session["blocks"],
        start=1,
    ):
        print(f"\nBlock {index}: {block['tag']}")
        print(f"Classes: {block['classes']}")
        print(block["text"])


if __name__ == "__main__":
    raise SystemExit("This module is an analysis library. Use python -m common_json --help.")
