from collections import Counter

from bs4 import BeautifulSoup



def extract_recordings(sessions):
    recordings = []
    warnings = []

    for session in sessions:
        table_number = 0

        for block_number, block in enumerate(
            session["blocks"],
            start=1,
        ):
            if block["tag"] != "table":
                continue

            table_number += 1

            table = BeautifulSoup(
                block["html"],
                "lxml",
            ).find("table")

            if table is None:
                warnings.append({
                    "source_id": session["source_id"],
                    "block_number": block_number,
                    "reason": "Table not found",
                })
                continue

            for row_number, row in enumerate(
                table.find_all("tr"),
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
                    warnings.append({
                        "source_id": session["source_id"],
                        "table_number": table_number,
                        "row_number": row_number,
                        "reason": "Unexpected column count",
                        "values": values,
                    })
                    continue

                recordings.append({
                    "source_id": session["source_id"],
                    "section": session["section"],
                    "session_title": session["title"],
                    "block_number": block_number,
                    "table_number": table_number,
                    "row_number": row_number,
                    "matrix_raw": values[0],
                    "title_raw": values[1],
                    "releases_raw": values[2],
                })

    return recordings, warnings


def print_summary(sessions, recordings, warnings):
    print("=== RECORDING EXTRACTION SUMMARY ===")
    print(f"Sessions: {len(sessions)}")
    print(f"Recording rows: {len(recordings)}")
    print(f"Warnings: {len(warnings)}")

    print("\n=== RECORDINGS BY SECTION ===")

    counts = Counter(
        recording["section"]
        for recording in recordings
    )

    for section, count in counts.items():
        print(f"{section:20} {count:5}")

    print("\n=== RAW FIELD CHECK ===")

    for field in (
        "matrix_raw",
        "title_raw",
        "releases_raw",
    ):
        empty_count = sum(
            recording[field] == ""
            for recording in recordings
        )

        dash_count = sum(
            recording[field] == "-"
            for recording in recordings
        )

        print(
            f"{field:15} "
            f"Empty: {empty_count:4} "
            f"Dash: {dash_count:4}"
        )

    print("\n=== WARNINGS ===")

    if warnings:
        for warning in warnings:
            print(warning)
    else:
        print("None")


def print_recordings(recordings, source_id):
    selected = [
        recording
        for recording in recordings
        if recording["source_id"] == source_id
    ]

    if not selected:
        print(f"Session not found: {source_id}")
        return

    print("\n" + "=" * 60)
    print(f"ID: {source_id}")
    print(f"Title: {selected[0]['session_title']}")
    print(f"Recording rows: {len(selected)}")

    for recording in selected:
        print(
            f"\nTable {recording['table_number']} / "
            f"Row {recording['row_number']}"
        )

        print(f"Matrix: {recording['matrix_raw']!r}")
        print(f"Title: {recording['title_raw']!r}")
        print(f"Releases: {recording['releases_raw']!r}")


if __name__ == "__main__":
    raise SystemExit("This module is an analysis library. Use python -m common_json --help.")
