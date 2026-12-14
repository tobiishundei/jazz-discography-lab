import re
from collections import Counter, defaultdict




REGION_PATTERN = re.compile(r"\(([^()]+)\)")

CATALOG_START_PATTERN = re.compile(
    r"(?<!\S)"
    r"(?:"
    r"[0-9][^\s]*"
    r"|"
    r"[A-Za-z][A-Za-z0-9./'-]*[0-9][^\s]*"
    r")"
)

MAX_PREFIX_WORDS = 5


def extract_identifier_parts(results):
    parts = []

    for result in results:
        identifier = result.get("identifier_raw")

        if not identifier:
            continue

        for part_number, part in enumerate(
            identifier.split(";"),
            start=1,
        ):
            part = part.strip()

            parts.append({
                "source_id": result["source_id"],
                "block_number": result["block_number"],
                "line_number": result["line_number"],
                "part_number": part_number,
                "identifier_raw": identifier,
                "part_raw": part,
            })

    return parts


def analyze_label_part(part):
    text = part["part_raw"]

    region_matches = list(
        REGION_PATTERN.finditer(text)
    )

    catalog_match = CATALOG_START_PATTERN.search(text)

    region_candidate = None
    catalog_candidate = None

    if region_matches:
        region_candidate = text[
            :region_matches[0].start()
        ].strip()

    if catalog_match is not None:
        catalog_candidate = text[
            :catalog_match.start()
        ].strip()

    words = text.split()

    prefixes = [
        " ".join(words[:length])
        for length in range(
            1,
            min(len(words), MAX_PREFIX_WORDS) + 1,
        )
    ]

    return {
        **part,
        "first_word": words[0] if words else None,
        "prefixes": prefixes,
        "region_tokens": [
            match.group(1)
            for match in region_matches
        ],
        "before_region_candidate": region_candidate,
        "before_catalog_candidate": catalog_candidate,
    }


def analyze_label_parts(parts):
    return [
        analyze_label_part(part)
        for part in parts
    ]


def print_counter(title, counter, limit=None):
    print(f"\n--- {title} ---")
    print(f"Unique values: {len(counter)}")

    for value, count in counter.most_common(limit):
        print(f"{count:5}  {value}")


def print_summary(results, inspected):
    identifiers = {
        result["identifier_raw"]
        for result in results
        if result.get("identifier_raw")
    }

    unique_parts = {
        part["part_raw"]
        for part in inspected
    }

    print("=== LABEL STRUCTURE SUMMARY ===")
    print(f"Release lines: {len(results)}")
    print(f"Unique identifiers: {len(identifiers)}")
    print(f"Identifier parts: {len(inspected)}")
    print(f"Unique identifier parts: {len(unique_parts)}")

    print(
        "Identifiers containing semicolon: "
        f"{sum(';' in value for value in identifiers)}"
    )

    print(
        "Parts containing parentheses: "
        f"{sum(bool(part['region_tokens']) for part in inspected)}"
    )

    print(
        "Parts without catalog-start candidate: "
        f"{sum(part['before_catalog_candidate'] is None for part in inspected)}"
    )

    print(
        "Parts with empty catalog-start prefix: "
        f"{sum(part['before_catalog_candidate'] == '' for part in inspected)}"
    )


def print_first_words(inspected):
    counter = Counter(
        part["first_word"]
        for part in inspected
        if part["first_word"]
    )

    print_counter(
        "FIRST WORDS",
        counter,
    )


def print_prefixes(inspected):
    for length in range(2, MAX_PREFIX_WORDS + 1):
        counter = Counter(
            part["prefixes"][length - 1]
            for part in inspected
            if len(part["prefixes"]) >= length
        )

        repeated = Counter({
            prefix: count
            for prefix, count in counter.items()
            if count >= 2
        })

        print_counter(
            f"REPEATED {length}-WORD PREFIXES",
            repeated,
        )


def print_region_tokens(inspected):
    counter = Counter(
        token
        for part in inspected
        for token in part["region_tokens"]
    )

    print_counter(
        "PARENTHESIZED TOKENS",
        counter,
    )


def print_region_candidates(inspected):
    counter = Counter(
        part["before_region_candidate"]
        for part in inspected
        if part["before_region_candidate"]
    )

    print_counter(
        "PREFIXES BEFORE PARENTHESES",
        counter,
    )


def print_catalog_candidates(inspected):
    counter = Counter(
        part["before_catalog_candidate"]
        for part in inspected
        if part["before_catalog_candidate"]
    )

    print_counter(
        "PREFIXES BEFORE CATALOG-LIKE TOKENS",
        counter,
    )


def print_candidate_examples(inspected):
    examples = defaultdict(set)

    for part in inspected:
        candidate = part["before_catalog_candidate"]

        if candidate:
            examples[candidate].add(
                part["part_raw"]
            )

    print("\n=== CANDIDATE EXAMPLES ===")

    for candidate in sorted(
        examples,
        key=str.casefold,
    ):
        print(f"\nCandidate: {candidate!r}")

        for example in sorted(
            examples[candidate],
            key=str.casefold,
        )[:5]:
            print(f"  {example}")


def print_multiple_parts(results):
    identifiers = sorted({
        result["identifier_raw"]
        for result in results
        if result.get("identifier_raw")
        and ";" in result["identifier_raw"]
    })

    print("\n=== MULTI-PART IDENTIFIERS ===")
    print(f"Unique identifiers: {len(identifiers)}")

    for identifier in identifiers:
        print(identifier)


def print_special_cases(inspected):
    cases = defaultdict(set)

    for part in inspected:
        text = part["part_raw"]
        candidate = part["before_catalog_candidate"]

        if candidate is None:
            cases["No catalog-start candidate"].add(text)

        elif candidate == "":
            cases["Empty prefix"].add(text)

        if text.startswith("("):
            cases["Leading parenthesis"].add(text)

        if "," in text:
            cases["Contains comma"].add(text)

        if "/" in text:
            cases["Contains slash"].add(text)

        if len(part["region_tokens"]) > 1:
            cases["Multiple parenthesized tokens"].add(text)

        if (
            candidate
            and len(candidate.split()) >= 3
        ):
            cases["Long prefix candidate"].add(text)

    print("\n=== SPECIAL CASES ===")

    for category, values in cases.items():
        print(f"\n--- {category} ---")
        print(f"Unique values: {len(values)}")

        for value in sorted(
            values,
            key=str.casefold,
        ):
            print(value)


def print_unique_parts(inspected):
    counter = Counter(
        part["part_raw"]
        for part in inspected
    )

    print("\n=== ALL UNIQUE IDENTIFIER PARTS ===")
    print(f"Unique values: {len(counter)}")

    for value in sorted(
        counter,
        key=str.casefold,
    ):
        print(f"{counter[value]:5}  {value}")


def validate_results(results, parts, inspected):
    if len(parts) != len(inspected):
        raise ValueError("Identifier part count mismatch")

    grouped = defaultdict(list)

    for original, result in zip(
        parts,
        inspected,
        strict=True,
    ):
        for key, value in original.items():
            if result[key] != value:
                raise ValueError(
                    f"Original field changed: {key}"
                )

        identity = (
            result["source_id"],
            result["block_number"],
            result["line_number"],
        )

        grouped[identity].append(result)

    expected = {}

    for result in results:
        identifier = result.get("identifier_raw")

        if not identifier:
            continue

        identity = (
            result["source_id"],
            result["block_number"],
            result["line_number"],
        )

        if identity in expected:
            raise ValueError(
                f"Duplicate release identity: {identity}"
            )

        expected[identity] = identifier

    if set(grouped) != set(expected):
        raise ValueError("Release identity coverage mismatch")

    for identity, identifier in expected.items():
        items = grouped[identity]

        numbers = [
            item["part_number"]
            for item in items
        ]

        if numbers != list(range(1, len(items) + 1)):
            raise ValueError(
                f"Invalid part numbering: {identity}"
            )

        expected_parts = [
            part.strip()
            for part in identifier.split(";")
        ]

        actual_parts = [
            item["part_raw"]
            for item in items
        ]

        if actual_parts != expected_parts:
            raise ValueError(
                f"Identifier part mismatch: {identity}"
            )

        if any(
            item["identifier_raw"] != identifier
            for item in items
        ):
            raise ValueError(
                f"Original identifier changed: {identity}"
            )

    print("\n=== INTEGRITY CHECK ===")
    print("Identifier part count: OK")
    print("Original fields preserved: OK")
    print("Release identity coverage: OK")
    print("Part numbering: OK")
    print("Identifier part contents: OK")
    print("Original identifiers preserved: OK")


if __name__ == "__main__":
    raise SystemExit("This module is an analysis library. Use python -m common_json --help.")
