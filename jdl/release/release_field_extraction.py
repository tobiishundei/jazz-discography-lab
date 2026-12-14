import re
from collections import Counter, defaultdict

from bs4 import BeautifulSoup, Comment, NavigableString, Tag



MARKER_PATTERN = re.compile(r"^\s*([*=])\s*")

SEPARATORS = {
    "comma": ",",
    "semicolon": ";",
    "slash": "/",
    "vertical_bar": "|",
    "equals": "=",
    "asterisk": "*",
    "hyphen": "-",
    "en_dash": "–",
    "em_dash": "—",
    "parentheses": "(",
    "square_brackets": "[",
}


def split_release_lines(html):
    soup = BeautifulSoup(html, "lxml")
    paragraph = soup.find("p")

    if paragraph is None:
        raise ValueError("Release paragraph not found")

    lines = []
    current = []

    def flush():
        if not current:
            return

        html_raw = "".join(current)
        fragment = BeautifulSoup(html_raw, "lxml")
        text_raw = fragment.get_text(" ", strip=True)

        if text_raw:
            lines.append({
                "text_raw": text_raw,
                "html_raw": html_raw,
                "tags": [
                    tag.name
                    for tag in fragment.find_all(True)
                    if tag.name not in {"html", "body"}
                ],
                "italic_texts": [
                    tag.get_text(" ", strip=True)
                    for tag in fragment.find_all(["i", "em"])
                ],
            })

        current.clear()

    for node in paragraph.children:
        if isinstance(node, Comment):
            continue

        if isinstance(node, Tag) and node.name == "br":
            flush()
        elif isinstance(node, (Tag, NavigableString)):
            current.append(str(node))

    flush()

    return lines


def extract_release_lines(metadata):
    releases = []

    for block in metadata:
        if block["block_type"] != "releases":
            continue

        lines = split_release_lines(block["html_raw"])

        for line_number, line in enumerate(lines, start=1):
            match = MARKER_PATTERN.match(line["text_raw"])

            marker = (
                match.group(1)
                if match is not None
                else None
            )

            body_raw = (
                line["text_raw"][match.end():]
                if match is not None
                else line["text_raw"]
            )

            releases.append({
                "source_id": block["source_id"],
                "section": block["section"],
                "session_title": block["session_title"],
                "block_number": block["block_number"],
                "line_number": line_number,
                "marker": marker,
                "body_raw": body_raw,
                **line,
            })

    return releases


def extract_recording_release_fields(tables):
    fields = []

    for table in tables:
        for recording in table["recordings"]:
            text = recording["releases_raw"]

            if not text:
                status = "empty"
            elif text == "-":
                status = "dash"
            else:
                status = "text"

            fields.append({
                "source_id": table["source_id"],
                "section": table["section"],
                "session_title": table["session_title"],
                "block_number": table["block_number"],
                "table_number": table["table_number"],
                "row_number": recording["row_number"],
                "matrix_raw": recording["matrix_raw"],
                "title_raw": recording["title_raw"],
                "releases_raw": text,
                "status": status,
            })

    return fields


def count_separators(values):
    counts = Counter()

    for value in values:
        for name, separator in SEPARATORS.items():
            if separator in value:
                counts[name] += 1

    return counts


def print_counter(title, counts):
    print(f"\n--- {title} ---")

    for name, count in counts.most_common():
        print(f"{str(name):25} {count}")


def print_summary(metadata, releases, fields):
    release_blocks = [
        block
        for block in metadata
        if block["block_type"] == "releases"
    ]

    print("=== RELEASE STRUCTURE SUMMARY ===")

    print(f"Release blocks: {len(release_blocks)}")
    print(f"Release lines: {len(releases)}")
    print(
        "Sessions with release blocks: "
        f"{len({block['source_id'] for block in release_blocks})}"
    )

    print(f"Recording release fields: {len(fields)}")

    print_counter(
        "RELEASE LINE MARKERS",
        Counter(
            release["marker"] or "(none)"
            for release in releases
        ),
    )

    print_counter(
        "RELEASE LINE HTML TAGS",
        Counter(
            tag
            for release in releases
            for tag in release["tags"]
        ),
    )

    print_counter(
        "ITALIC TEXT COUNTS PER LINE",
        Counter(
            len(release["italic_texts"])
            for release in releases
        ),
    )

    print_counter(
        "RELEASE LINE SEPARATORS",
        count_separators(
            release["body_raw"]
            for release in releases
        ),
    )

    print_counter(
        "RECORDING RELEASE FIELD STATUS",
        Counter(field["status"] for field in fields),
    )

    print_counter(
        "RECORDING RELEASE FIELD SEPARATORS",
        count_separators(
            field["releases_raw"]
            for field in fields
            if field["status"] == "text"
        ),
    )


def print_release_line(release):
    print(
        f"{release['source_id']} / "
        f"Block {release['block_number']} / "
        f"Line {release['line_number']}"
    )

    print(f"Marker: {release['marker']!r}")
    print(f"Raw: {release['text_raw']}")
    print(f"Body: {release['body_raw']}")
    print(f"Tags: {release['tags']}")
    print(f"Italic texts: {release['italic_texts']}")
    print(f"HTML: {release['html_raw']}")
    print()


def print_marker_samples(releases, limit=15):
    print("\n=== RELEASE MARKER SAMPLES ===")

    grouped = defaultdict(list)

    for release in releases:
        grouped[release["marker"]].append(release)

    for marker, items in grouped.items():
        print(f"\n--- Marker: {marker!r} ---")
        print(f"Total: {len(items)}")

        for release in items[:limit]:
            print_release_line(release)


def print_italic_samples(releases, limit=15):
    print("\n=== ITALIC STRUCTURE SAMPLES ===")

    grouped = defaultdict(list)

    for release in releases:
        count = len(release["italic_texts"])

        category = (
            "no_italic"
            if count == 0
            else "single_italic"
            if count == 1
            else "multiple_italics"
        )

        grouped[category].append(release)

    for category, items in grouped.items():
        print(f"\n--- {category} ---")
        print(f"Total: {len(items)}")

        for release in items[:limit]:
            print_release_line(release)


def print_recording_field_samples(fields, limit=25):
    print("\n=== RECORDING RELEASE FIELD SAMPLES ===")

    grouped = defaultdict(list)

    for field in fields:
        if field["status"] != "text":
            continue

        text = field["releases_raw"]

        if ";" in text:
            category = "contains_semicolon"
        elif "," in text:
            category = "contains_comma"
        else:
            category = "other_text"

        grouped[category].append(field)

    for category, items in grouped.items():
        print(f"\n--- {category} ---")
        print(f"Total: {len(items)}")

        seen = set()
        printed = 0

        for field in items:
            text = field["releases_raw"]

            if text in seen:
                continue

            seen.add(text)

            print(
                f"{field['source_id']} / "
                f"Table {field['table_number']} / "
                f"Row {field['row_number']}"
            )
            print(f"Title: {field['title_raw']}")
            print(f"Release: {text}")
            print()

            printed += 1

            if printed >= limit:
                break


def print_repeated_values(releases, fields, limit=30):
    print("\n=== REPEATED RELEASE LINE VALUES ===")

    release_counts = Counter(
        release["text_raw"]
        for release in releases
    )

    for text, count in release_counts.most_common(limit):
        if count < 2:
            break

        print(f"{count:4} | {text}")

    print("\n=== REPEATED RECORDING RELEASE VALUES ===")

    field_counts = Counter(
        field["releases_raw"]
        for field in fields
        if field["status"] == "text"
    )

    for text, count in field_counts.most_common(limit):
        if count < 2:
            break

        print(f"{count:4} | {text}")


def print_session(source_id, sessions, releases, fields):
    session = next(
        (
            session
            for session in sessions
            if session["source_id"] == source_id
        ),
        None,
    )

    if session is None:
        return

    print("\n" + "=" * 72)
    print(f"SESSION: {source_id}")
    print(f"Title: {session['title']}")

    print("\n--- RECORDINGS ---")

    for field in fields:
        if field["source_id"] != source_id:
            continue

        print(
            f"Table {field['table_number']} / "
            f"Row {field['row_number']}"
        )
        print(f"Matrix: {field['matrix_raw']!r}")
        print(f"Title: {field['title_raw']}")
        print(f"Release: {field['releases_raw']!r}")
        print()

    print("\n--- RELEASE LINES ---")

    for release in releases:
        if release["source_id"] == source_id:
            print_release_line(release)


def validate_results(metadata, tables, releases, fields):
    expected_blocks = {
        (block["source_id"], block["block_number"])
        for block in metadata
        if block["block_type"] == "releases"
    }

    actual_blocks = {
        (release["source_id"], release["block_number"])
        for release in releases
    }

    if expected_blocks != actual_blocks:
        raise ValueError("Release block coverage mismatch")

    release_keys = [
        (
            release["source_id"],
            release["block_number"],
            release["line_number"],
        )
        for release in releases
    ]

    if len(release_keys) != len(set(release_keys)):
        raise ValueError("Duplicate release line identity")

    expected_recordings = [
        (
            table["source_id"],
            table["table_number"],
            recording["row_number"],
            recording["releases_raw"],
        )
        for table in tables
        for recording in table["recordings"]
    ]

    actual_recordings = [
        (
            field["source_id"],
            field["table_number"],
            field["row_number"],
            field["releases_raw"],
        )
        for field in fields
    ]

    if expected_recordings != actual_recordings:
        raise ValueError("Recording release field mismatch")

    for release in releases:
        if not release["text_raw"]:
            raise ValueError("Empty release line")

        if not release["html_raw"]:
            raise ValueError("Missing release line HTML")

    print("\n=== INTEGRITY CHECK ===")
    print("Release block coverage: OK")
    print("Release line identities: OK")
    print("Recording release fields preserved: OK")
    print("Release line text retained: OK")
    print("Release line HTML retained: OK")


if __name__ == "__main__":
    raise SystemExit("This module is an analysis library. Use python -m common_json --help.")
