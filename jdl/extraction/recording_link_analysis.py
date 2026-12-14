import re
from collections import Counter, defaultdict

from bs4 import BeautifulSoup


from jdl.extraction.extract_metadata import (
    classify_block,
)





EXPLICIT_NUMBER_PATTERN = re.compile(
    r"^(?P<number>[0-9]+)\.\s*"
)

PERSONNEL_TYPES = {
    "unclassified_text",
    "personnel_reference",
    "session_reference",
    "other_reference",
}


def iter_number_conditions(result, *, include_positions=False, component_path=()):
    numbers = result.get("numbers")

    if numbers is not None:
        yield {
            "role": None,
            "number_spec_raw": result.get(
                "number_spec_raw"
            ),
            "numbers": numbers,
        }

    for role_index, role in enumerate(result.get("roles", [])):
        numbers = role.get("numbers")

        if numbers is None:
            continue

        yield {
            "role": role["role"],
            **({"role_index": role_index, "component_path": list(component_path),
                **({"condition_group_number": role["condition_group_number"]} if "condition_group_number" in role else {})} if include_positions else {}),
            "number_spec_raw": role.get(
                "number_spec_raw"
            ),
            "numbers": numbers,
        }

    for index, component in enumerate(result.get("components", [])):
        yield from iter_number_conditions(
            component, include_positions=include_positions, component_path=(*component_path, index)
        )


def collect_number_conditions(results):
    conditions = defaultdict(list)

    for result in results:
        for condition in iter_number_conditions(
            result
        ):
            conditions[result["source_id"]].append({
                "block_number": result["block_number"],
                "segment_number": result["segment_number"],
                "text_raw": result["text_raw"],
                **condition,
            })

    return conditions


def analyze_recording_table(block):
    soup = BeautifulSoup(
        block["html"],
        "lxml",
    )

    recordings = []

    for row_number, row in enumerate(
        soup.find_all("tr"),
        start=1,
    ):
        cells = row.find_all(
            ["td", "th"],
            recursive=False,
        )

        values = [
            cell.get_text(" ", strip=True)
            for cell in cells
        ]

        if len(values) != 3:
            raise ValueError(
                f"Unexpected table row: {values}"
            )

        matrix_raw, title_raw, releases_raw = values

        match = EXPLICIT_NUMBER_PATTERN.match(
            matrix_raw
        )

        explicit_number = (
            int(match.group("number"))
            if match is not None
            else None
        )

        recordings.append({
            "row_number": row_number,
            "explicit_number": explicit_number,
            "matrix_raw": matrix_raw,
            "title_raw": title_raw,
            "releases_raw": releases_raw,
        })

    return recordings


def analyze_recording_tables(sessions):
    tables = []

    for session in sessions:
        current_personnel = None
        current_date = None

        table_number = 0
        session_row_number = 0

        for block_number, block in enumerate(
            session["blocks"],
            start=1,
        ):
            block_type = classify_block(block)

            if block_type in PERSONNEL_TYPES:
                current_personnel = {
                    "block_number": block_number,
                    "block_type": block_type,
                    "text_raw": block["text"],
                }

            elif block_type == "date":
                current_date = {
                    "block_number": block_number,
                    "text_raw": block["text"],
                }

            elif block_type == "recordings":
                table_number += 1

                recordings = analyze_recording_table(block)

                for recording in recordings:
                    session_row_number += 1

                    recording["session_row_number"] = (
                        session_row_number
                    )

                tables.append({
                    "source_id": session["source_id"],
                    "section": session["section"],
                    "session_title": session["title"],
                    "block_number": block_number,
                    "table_number": table_number,
                    "personnel_candidate": current_personnel,
                    "date_candidate": current_date,
                    "recordings": recordings,
                })

    return tables


def print_summary(
    sessions,
    tables,
    conditions,
    references,
):
    table_counts = Counter(
        table["source_id"]
        for table in tables
    )

    recording_count = sum(
        len(table["recordings"])
        for table in tables
    )

    explicit_count = sum(
        recording["explicit_number"] is not None
        for table in tables
        for recording in table["recordings"]
    )

    personnel_counts = Counter(
        table["personnel_candidate"]["block_type"]
        if table["personnel_candidate"] is not None
        else "missing"
        for table in tables
    )

    print("=== RECORDING LINK SUMMARY ===")
    print(f"Total sessions: {len(sessions)}")
    print(f"Total tables: {len(tables)}")
    print(f"Total recording rows: {recording_count}")

    print(
        f"Sessions with multiple tables: "
        f"{sum(count > 1 for count in table_counts.values())}"
    )

    print(
        f"Rows with explicit numbers: "
        f"{explicit_count}"
    )

    print(
        f"Rows without explicit numbers: "
        f"{recording_count - explicit_count}"
    )

    print(
        f"Sessions with number conditions: "
        f"{len(conditions)}"
    )

    print(
        f"Total number conditions: "
        f"{sum(map(len, conditions.values()))}"
    )

    print(f"Total references: {len(references)}")

    print("\n=== PERSONNEL CANDIDATE TYPES ===")

    for kind, count in sorted(
        personnel_counts.items()
    ):
        print(f"{kind:24} {count:5}")


def print_session_details(
    session,
    tables,
    conditions,
    references,
):
    source_id = session["source_id"]

    print("\n" + "=" * 72)
    print(f"Session: {source_id}")
    print(f"Title: {session['title']}")
    print(f"Section: {session['section']}")

    print("\n--- BLOCK STRUCTURE ---")

    for block_number, block in enumerate(
        session["blocks"],
        start=1,
    ):
        block_type = classify_block(block)

        print(
            f"Block {block_number:02d}: "
            f"{block_type}"
        )

        if block_type not in {
            "recordings",
            "releases",
        }:
            print(f"  {block['text']}")

    print("\n--- NUMBER CONDITIONS ---")

    for condition in conditions.get(
        source_id,
        [],
    ):
        print(
            f"Block {condition['block_number']} / "
            f"Segment {condition['segment_number']}"
        )

        print(f"  Raw: {condition['text_raw']}")
        print(f"  Role: {condition['role']}")

        print(
            f"  Number spec: "
            f"{condition['number_spec_raw']}"
        )

        print(
            f"  Numbers: "
            f"{condition['numbers']}"
        )

    print("\n--- REFERENCES ---")

    for reference in references:
        if reference["source_id"] != source_id:
            continue

        print(
            f"Block {reference['block_number']}: "
            f"{reference['text_raw']}"
        )

        print(
            f"  Target: "
            f"{reference['target_source_id']} / "
            f"Block {reference['target_block_number']}"
        )

        print(
            f"  Status: {reference['status']}"
        )

    print("\n--- RECORDING TABLES ---")

    for table in tables:
        if table["source_id"] != source_id:
            continue

        print(
            f"\nTable {table['table_number']} / "
            f"Block {table['block_number']}"
        )

        personnel = table["personnel_candidate"]

        if personnel is None:
            print("  Personnel candidate: None")

        else:
            print(
                f"  Personnel candidate: "
                f"Block {personnel['block_number']} "
                f"[{personnel['block_type']}]"
            )

        date = table["date_candidate"]

        if date is not None:
            print(
                f"  Date candidate: "
                f"Block {date['block_number']}"
            )

            print(f"  Date raw: {date['text_raw']}")

        for recording in table["recordings"]:
            print(
                f"  Row {recording['row_number']:3} | "
                f"Session row "
                f"{recording['session_row_number']:3} | "
                f"Explicit "
                f"{str(recording['explicit_number']):4} | "
                f"Matrix "
                f"{recording['matrix_raw']!r} | "
                f"{recording['title_raw']}"
            )


def print_missing_personnel(tables):
    print("\n=== MISSING PERSONNEL CANDIDATES ===")

    missing = [
        table
        for table in tables
        if table["personnel_candidate"] is None
    ]

    print(f"Total: {len(missing)}")

    for table in missing:
        print(
            f"{table['source_id']} / "
            f"Block {table['block_number']} / "
            f"Table {table['table_number']}"
        )


def validate_tables(tables, metadata):
    expected_keys = [
        (
            block["source_id"],
            block["block_number"],
        )
        for block in metadata
        if block["block_type"] == "recordings"
    ]

    actual_keys = [
        (
            table["source_id"],
            table["block_number"],
        )
        for table in tables
    ]

    if expected_keys != actual_keys:
        raise ValueError(
            "Recording table identity mismatch"
        )

    for table in tables:
        candidate = table["personnel_candidate"]

        if candidate is None:
            continue

        if (
            candidate["block_number"]
            >= table["block_number"]
        ):
            raise ValueError(
                "Invalid personnel candidate position"
            )

    print("\n=== INTEGRITY CHECK ===")
    print("Recording table identities preserved: OK")
    print("Recording table order preserved: OK")
    print("Personnel candidate positions validated: OK")


if __name__ == "__main__":
    raise SystemExit("This module is an analysis library. Use python -m common_json --help.")
