from collections import Counter




PERSONNEL_BLOCK_TYPES = {
    "unclassified_text",
    "personnel_reference",
    "session_reference",
    "other_reference",
}


def build_recording_personnel_links(metadata, references):
    reference_index = {
        (
            reference["source_id"],
            reference["block_number"],
        ): reference
        for reference in references
    }

    links = []

    current_source_id = None
    current_personnel = None
    current_date = None
    table_number = 0

    for block in metadata:
        source_id = block["source_id"]
        block_type = block["block_type"]

        if source_id != current_source_id:
            current_source_id = source_id
            current_personnel = None
            current_date = None
            table_number = 0

        if block_type in PERSONNEL_BLOCK_TYPES:
            current_personnel = block
            continue

        if block_type == "date":
            current_date = block
            continue

        if block_type != "recordings":
            continue

        table_number += 1

        link = {
            "source_id": source_id,
            "section": block["section"],
            "session_title": block["session_title"],
            "table_number": table_number,
            "recording_block_number": block["block_number"],
            "date_block_number": (
                current_date["block_number"]
                if current_date is not None
                else None
            ),
            "personnel_block_number": None,
            "personnel_block_type": None,
            "personnel_text_raw": None,
            "target_source_id": None,
            "target_block_number": None,
            "target_text_raw": None,
            "reference_type": None,
            "reference_status": None,
            "candidate_count": None,
            "review_reasons": [],
            "link_status": "unresolved",
        }

        if current_personnel is None:
            link["review_reasons"].append(
                "Missing personnel block"
            )
            links.append(link)
            continue

        personnel_block_number = (
            current_personnel["block_number"]
        )

        personnel_block_type = (
            current_personnel["block_type"]
        )

        link.update({
            "personnel_block_number": (
                personnel_block_number
            ),
            "personnel_block_type": (
                personnel_block_type
            ),
            "personnel_text_raw": (
                current_personnel["text_raw"]
            ),
        })

        if personnel_block_type == "unclassified_text":
            link.update({
                "target_source_id": source_id,
                "target_block_number": (
                    personnel_block_number
                ),
                "target_text_raw": (
                    current_personnel["text_raw"]
                ),
                "link_status": "direct",
            })

            links.append(link)
            continue

        reference = reference_index.get(
            (source_id, personnel_block_number)
        )

        if reference is None:
            link["review_reasons"].append(
                "Missing reference resolution"
            )
            links.append(link)
            continue

        link.update({
            "target_source_id": (
                reference.get("target_source_id")
            ),
            "target_block_number": (
                reference.get("target_block_number")
            ),
            "target_text_raw": (
                reference.get("target_text_raw")
            ),
            "reference_type": (
                reference.get("reference_type")
            ),
            "reference_status": (
                reference.get("status")
            ),
            "candidate_count": (
                reference.get("candidate_count")
            ),
            "review_reasons": list(
                reference.get("review_reasons") or []
            ),
        })

        if (
            link["target_source_id"] is None
            or link["target_block_number"] is None
        ):
            link["link_status"] = "unresolved"

        elif reference["status"] == "candidate":
            link["link_status"] = "reference_candidate"

        else:
            link["link_status"] = "review_required"

        links.append(link)

    return links


def validate_links(metadata, links):
    block_index = {
        (
            block["source_id"],
            block["block_number"],
        ): block
        for block in metadata
    }

    expected_tables = [
        (
            block["source_id"],
            block["block_number"],
        )
        for block in metadata
        if block["block_type"] == "recordings"
    ]

    actual_tables = [
        (
            link["source_id"],
            link["recording_block_number"],
        )
        for link in links
    ]

    if expected_tables != actual_tables:
        raise ValueError(
            "Recording table identities or order changed"
        )

    if len(actual_tables) != len(set(actual_tables)):
        raise ValueError(
            "Duplicate recording table links"
        )

    table_counts = Counter()

    for link in links:
        source_id = link["source_id"]
        recording_number = link["recording_block_number"]

        table_counts[source_id] += 1

        if link["table_number"] != table_counts[source_id]:
            raise ValueError(
                "Invalid table number"
            )

        personnel_number = link["personnel_block_number"]

        if personnel_number is not None:
            personnel = block_index[
                (source_id, personnel_number)
            ]

            if personnel_number >= recording_number:
                raise ValueError(
                    "Invalid personnel block position"
                )

            if personnel["block_type"] not in PERSONNEL_BLOCK_TYPES:
                raise ValueError(
                    "Invalid personnel block type"
                )

            if personnel["text_raw"] != link["personnel_text_raw"]:
                raise ValueError(
                    "Personnel source text changed"
                )

        date_number = link["date_block_number"]

        if date_number is not None:
            date_block = block_index[
                (source_id, date_number)
            ]

            if (
                date_block["block_type"] != "date"
                or date_number >= recording_number
            ):
                raise ValueError(
                    "Invalid date block"
                )

        target_source = link["target_source_id"]
        target_number = link["target_block_number"]

        if (
            target_source is None
            or target_number is None
        ):
            if link["link_status"] != "unresolved":
                raise ValueError(
                    "Missing target for resolved link"
                )
            continue

        target = block_index[
            (target_source, target_number)
        ]

        if target["block_type"] != "unclassified_text":
            raise ValueError(
                "Invalid target block type"
            )

        if target["text_raw"] != link["target_text_raw"]:
            raise ValueError(
                "Target source text changed"
            )

        if link["link_status"] == "direct":
            if (
                target_source != source_id
                or target_number != personnel_number
            ):
                raise ValueError(
                    "Invalid direct link"
                )

    print("\n=== INTEGRITY CHECK ===")
    print("Recording table identities preserved: OK")
    print("Recording table order preserved: OK")
    print("Recording table links unique: OK")
    print("Table numbering validated: OK")
    print("Personnel block positions validated: OK")
    print("Date block positions validated: OK")
    print("Personnel source text preserved: OK")
    print("Target blocks validated: OK")
    print("Target source text preserved: OK")


def print_summary(links):
    status_counts = Counter(
        link["link_status"]
        for link in links
    )

    type_counts = Counter(
        link["personnel_block_type"]
        for link in links
    )

    print("=== RECORDING PERSONNEL LINK SUMMARY ===")
    print(f"Total links: {len(links)}")

    print("\n--- LINK STATUS ---")

    for status, count in sorted(status_counts.items()):
        print(f"{status:25s} {count:5d}")

    print("\n--- PERSONNEL BLOCK TYPES ---")

    for block_type, count in sorted(
        type_counts.items(),
        key=lambda item: str(item[0]),
    ):
        print(f"{str(block_type):25s} {count:5d}")

    targets = {
        (
            link["target_source_id"],
            link["target_block_number"],
        )
        for link in links
        if link["target_source_id"] is not None
        and link["target_block_number"] is not None
    }

    print(f"\nUnique target blocks: {len(targets)}")


def print_link(link):
    print("\n" + "-" * 64)

    print(
        f'{link["source_id"]}'
        f' / Table {link["table_number"]}'
        f' / Block {link["recording_block_number"]}'
    )

    print(f'Title: {link["session_title"]}')
    print(f'Status: {link["link_status"]}')

    print(
        "Personnel block: "
        f'{link["personnel_block_number"]}'
    )

    print(
        "Personnel type: "
        f'{link["personnel_block_type"]}'
    )

    print(
        "Personnel raw: "
        f'{link["personnel_text_raw"]}'
    )

    print(
        "Date block: "
        f'{link["date_block_number"]}'
    )

    print(
        "Target: "
        f'{link["target_source_id"]}'
        f' / Block {link["target_block_number"]}'
    )

    print(
        "Target raw: "
        f'{link["target_text_raw"]}'
    )

    print(
        "Reference status: "
        f'{link["reference_status"]}'
    )

    print(
        "Candidate count: "
        f'{link["candidate_count"]}'
    )

    print(
        "Review reasons: "
        f'{link["review_reasons"]}'
    )


def print_session(links, source_id):
    print("\n" + "=" * 72)
    print(f"=== SESSION {source_id} ===")

    for link in links:
        if link["source_id"] == source_id:
            print_link(link)


def print_reference_links(links):
    print("\n=== REFERENCE LINKS ===")

    for link in links:
        if link["link_status"] != "direct":
            print_link(link)


if __name__ == "__main__":
    raise SystemExit("This module is an analysis library. Use python -m common_json --help.")
