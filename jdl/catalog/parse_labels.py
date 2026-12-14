import json
import re
from collections import Counter, defaultdict
from pathlib import Path


from jdl.paths import dictionary_root



LABELS_PATH = dictionary_root() / "labels.json"


def load_labels():
    data = json.loads(
        LABELS_PATH.read_text(encoding="utf-8")
    )

    version = data["version"]
    labels = data["labels"]

    if type(version) is not int or version < 1:
        raise ValueError(
            "Invalid label dictionary version"
        )

    if not isinstance(labels, list) or not labels:
        raise ValueError(
            "Invalid label dictionary"
        )

    normalized = set()

    for label in labels:
        if not isinstance(label, str):
            raise ValueError(
                "Label must be a string"
            )

        if not label or label != label.strip():
            raise ValueError(
                f"Invalid label: {label!r}"
            )

        key = label.casefold()

        if key in normalized:
            raise ValueError(
                f"Duplicate label: {label}"
            )

        normalized.add(key)

    labels = sorted(
        labels,
        key=lambda label: (
            -len(label),
            label.casefold(),
        ),
    )

    return version, labels


def build_label_patterns(labels):
    patterns = []

    for label in labels:
        pattern = re.compile(
            r"^"
            + re.escape(label)
            + r"(?=\s|\(|$)",
            re.IGNORECASE,
        )

        patterns.append({
            "label": label,
            "pattern": pattern,
        })

    return patterns


def parse_label(part, patterns):
    result = {
        **part,
        "status": "unmatched",
        "label": None,
        "label_raw": None,
        "remainder_raw": None,
        "matched_labels": [],
        "review_reasons": [],
    }

    text = part["part_raw"]

    if not text:
        result["status"] = "review_required"

        result["review_reasons"].append(
            "Empty identifier part"
        )

        return result

    matches = []

    for item in patterns:
        match = item["pattern"].match(text)

        if match is not None:
            matches.append({
                "label": item["label"],
                "label_raw": match.group(0),
                "end": match.end(),
            })

    if not matches:
        result["review_reasons"].append(
            "No matching label"
        )

        return result

    matches.sort(
        key=lambda item: (
            -item["end"],
            item["label"].casefold(),
        )
    )

    result["matched_labels"] = [
        item["label"]
        for item in matches
    ]

    selected = matches[0]

    longest_matches = [
        item
        for item in matches
        if item["end"] == selected["end"]
    ]

    if len(longest_matches) > 1:
        result["status"] = "review_required"

        result["review_reasons"].append(
            "Ambiguous longest label match"
        )

        return result

    result["label"] = selected["label"]
    result["label_raw"] = selected["label_raw"]

    result["remainder_raw"] = text[
        selected["end"]:
    ].strip()

    if not result["remainder_raw"]:
        result["status"] = "review_required"

        result["review_reasons"].append(
            "Missing identifier remainder"
        )

        return result

    result["status"] = "matched"

    return result


def parse_labels(parts, patterns):
    return [
        parse_label(part, patterns)
        for part in parts
    ]


def print_counter(title, counter):
    print(f"\n--- {title} ---")
    print(f"Unique values: {len(counter)}")

    for value, count in counter.most_common():
        print(f"{count:5}  {value}")


def print_summary(version, labels, results):
    statuses = Counter(
        result["status"]
        for result in results
    )

    matched = statuses["matched"]
    total = len(results)

    rate = (
        matched / total * 100
        if total
        else 0
    )

    used_labels = {
        result["label"]
        for result in results
        if result["status"] == "matched"
    }

    unique_parts = {
        result["part_raw"]
        for result in results
    }

    unique_matched_parts = {
        result["part_raw"]
        for result in results
        if result["status"] == "matched"
    }

    print("=== LABEL PARSING SUMMARY ===")

    print(f"Dictionary version: {version}")
    print(f"Registered labels: {len(labels)}")
    print(f"Used labels: {len(used_labels)}")

    print(
        "Unused labels: "
        f"{len(set(labels) - used_labels)}"
    )

    print(f"Identifier parts: {total}")
    print(f"Matched: {matched}")
    print(f"Matching rate: {rate:.2f}%")

    print(f"Unique identifier parts: {len(unique_parts)}")

    print(
        "Unique matched identifier parts: "
        f"{len(unique_matched_parts)}"
    )

    print(
        "Multiple label candidates: "
        f"{sum(len(result['matched_labels']) > 1 for result in results)}"
    )

    print_counter(
        "PARSING STATUS",
        statuses,
    )

    print_counter(
        "MATCHED LABELS",
        Counter(
            result["label"]
            for result in results
            if result["status"] == "matched"
        ),
    )

    print_counter(
        "REVIEW REASONS",
        Counter(
            reason
            for result in results
            for reason in result["review_reasons"]
        ),
    )


def print_result(result):
    print(
        f"{result['source_id']} / "
        f"Block {result['block_number']} / "
        f"Line {result['line_number']} / "
        f"Part {result['part_number']}"
    )

    print(f"Status: {result['status']}")

    print(
        "Original identifier: "
        f"{result['identifier_raw']}"
    )

    print(f"Part raw: {result['part_raw']!r}")
    print(f"Label: {result['label']!r}")
    print(f"Label raw: {result['label_raw']!r}")

    print(
        "Remainder raw: "
        f"{result['remainder_raw']!r}"
    )

    print(
        "Matched labels: "
        f"{result['matched_labels']}"
    )

    if result["review_reasons"]:
        print(
            "Review reasons: "
            f"{result['review_reasons']}"
        )

    print()


def print_unmatched(results):
    unmatched = [
        result
        for result in results
        if result["status"] != "matched"
    ]

    print("\n=== RESULTS REQUIRING REVIEW ===")
    print(f"Total: {len(unmatched)}")

    for result in unmatched:
        print_result(result)

    print_counter(
        "UNMATCHED OR REVIEW IDENTIFIER PARTS",
        Counter(
            result["part_raw"]
            for result in unmatched
        ),
    )


def print_unused_labels(labels, results):
    used = {
        result["label"]
        for result in results
        if result["status"] == "matched"
    }

    unused = sorted(
        set(labels) - used,
        key=str.casefold,
    )

    print("\n=== UNUSED DICTIONARY LABELS ===")
    print(f"Total: {len(unused)}")

    for label in unused:
        print(label)


def print_multiple_matches(results):
    multiple = [
        result
        for result in results
        if len(result["matched_labels"]) > 1
    ]

    print("\n=== MULTIPLE LABEL CANDIDATES ===")
    print(f"Total: {len(multiple)}")

    for result in multiple:
        print_result(result)


def print_label_examples(results):
    grouped = defaultdict(list)
    seen = set()

    for result in results:
        if result["status"] != "matched":
            continue

        key = (
            result["label"],
            result["part_raw"],
        )

        if key in seen:
            continue

        seen.add(key)

        grouped[result["label"]].append(result)

    print("\n=== LABEL EXAMPLES ===")

    for label in sorted(
        grouped,
        key=str.casefold,
    ):
        items = sorted(
            grouped[label],
            key=lambda item: item["part_raw"].casefold(),
        )

        print(f"\n--- {label} ---")
        print(f"Unique identifier parts: {len(items)}")

        for result in items[:5]:
            print_result(result)


def print_special_cases(results):
    targets = {
        "Mercury Jazz Scene",
        "Dial no number",
        "Black Deuce unnumbered",
        "Norgran MG JC #1",
        "Savoy Jazz SJL 1177",
    }

    print("\n=== SELECTED SPECIAL CASES ===")

    for result in results:
        if result["part_raw"] in targets:
            print_result(result)


def print_all_unique_parts(results):
    grouped = defaultdict(list)

    for result in results:
        grouped[result["part_raw"]].append(result)

    print("\n=== ALL UNIQUE PARSED IDENTIFIER PARTS ===")
    print(f"Total: {len(grouped)}")

    for text in sorted(
        grouped,
        key=str.casefold,
    ):
        items = grouped[text]
        result = items[0]

        print(
            f"{len(items):5}  "
            f"{text!r}"
        )

        print(
            f"       status={result['status']!r}, "
            f"label={result['label']!r}, "
            f"remainder={result['remainder_raw']!r}"
        )


def validate_results(parts, results, labels, patterns):
    if len(parts) != len(results):
        raise ValueError(
            "Identifier part count mismatch"
        )

    valid_labels = set(labels)

    keys = []
    signatures = {}

    for original, result in zip(
        parts,
        results,
        strict=True,
    ):
        for field, value in original.items():
            if result[field] != value:
                raise ValueError(
                    f"Original field changed: {field}"
                )

        key = (
            result["source_id"],
            result["block_number"],
            result["line_number"],
            result["part_number"],
        )

        keys.append(key)

        status = result["status"]
        text = result["part_raw"]

        if status not in {
            "matched",
            "unmatched",
            "review_required",
        }:
            raise ValueError(
                f"Invalid parsing status: {key}"
            )

        expected_matches = []

        for item in patterns:
            match = item["pattern"].match(text)

            if match is not None:
                expected_matches.append(
                    (item["label"], match.end())
                )

        expected_matches.sort(
            key=lambda item: (
                -item[1],
                item[0].casefold(),
            )
        )

        expected_labels = [
            item[0]
            for item in expected_matches
        ]

        if result["matched_labels"] != expected_labels:
            raise ValueError(
                f"Label candidate mismatch: {key}"
            )

        signature = (
            status,
            result["label"],
            result["label_raw"],
            result["remainder_raw"],
            tuple(result["matched_labels"]),
            tuple(result["review_reasons"]),
        )

        if (
            text in signatures
            and signatures[text] != signature
        ):
            raise ValueError(
                f"Inconsistent parsing result: {key}"
            )

        signatures[text] = signature

        if status != "matched":
            if not result["review_reasons"]:
                raise ValueError(
                    f"Missing review reason: {key}"
                )

            continue

        if result["review_reasons"]:
            raise ValueError(
                f"Unexpected review reason: {key}"
            )

        label = result["label"]
        label_raw = result["label_raw"]
        remainder = result["remainder_raw"]

        if label not in valid_labels:
            raise ValueError(
                f"Unregistered matched label: {key}"
            )

        if not label_raw or not remainder:
            raise ValueError(
                f"Missing structured field: {key}"
            )

        if not expected_matches:
            raise ValueError(
                f"Matched without candidate: {key}"
            )

        if label != expected_matches[0][0]:
            raise ValueError(
                f"Longest match not selected: {key}"
            )

        if (
            len(expected_matches) > 1
            and expected_matches[0][1]
            == expected_matches[1][1]
        ):
            raise ValueError(
                f"Ambiguous match accepted: {key}"
            )

        if label.casefold() != label_raw.casefold():
            raise ValueError(
                f"Label text mismatch: {key}"
            )

        if not text.startswith(label_raw):
            raise ValueError(
                f"Label prefix mismatch: {key}"
            )

        suffix = text[len(label_raw):]

        if suffix and not (
            suffix[0].isspace()
            or suffix[0] == "("
        ):
            raise ValueError(
                f"Invalid label boundary: {key}"
            )

        if suffix.strip() != remainder:
            raise ValueError(
                f"Remainder mismatch: {key}"
            )

    if len(keys) != len(set(keys)):
        raise ValueError(
            "Duplicate identifier part identity"
        )

    print("\n=== INTEGRITY CHECK ===")
    print("Identifier part count: OK")
    print("Identifier part identities: OK")
    print("Original fields preserved: OK")
    print("Parsing statuses valid: OK")
    print("Label candidates consistent: OK")
    print("Registered labels only: OK")
    print("Longest match selection: OK")
    print("Label boundaries valid: OK")
    print("Identifier remainder preserved: OK")
    print("Repeated identifiers consistent: OK")
    print("Review reasons retained: OK")


if __name__ == "__main__":
    raise SystemExit("This module is an analysis library. Use python -m common_json --help.")
