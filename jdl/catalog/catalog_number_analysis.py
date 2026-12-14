import re
from collections import Counter, defaultdict






REGION_TOKENS = {
    "E",
    "F",
    "D",
    "G",
    "It",
    "J",
    "US",
    "Swd",
    "Sp",
    "Eu",
}


PARENTHESIS_PATTERN = re.compile(
    r"\(([^()]*)\)"
)

LEADING_ZERO_PATTERN = re.compile(
    r"(?<![0-9])0[0-9]+"
)

DIGIT_PATTERN = re.compile(
    r"[0-9]"
)

LETTER_PATTERN = re.compile(
    r"[A-Za-z]"
)

ANNOTATION_PATTERN = re.compile(
    r"(?:alt\.(?:\s+[0-9]+)?|later)",
    re.IGNORECASE,
)

NUMBERLESS_IDENTIFIERS = {
    "no number",
    "unnumbered",
}

TITLE_REFERENCE_CANDIDATES = {
    ("Mercury", "Jazz Scene"),
}

SYMBOLS = {
    "space": " ",
    "hyphen": "-",
    "slash": "/",
    "comma": ",",
    "period": ".",
    "hash": "#",
    "apostrophe": "'",
    "plus": "+",
    "question_mark": "?",
    "colon": ":",
    "semicolon": ";",
    "equals": "=",
    "asterisk": "*",
    "ampersand": "&",
    "underscore": "_",
    "square_bracket": "[",
}


def classify_parenthesized_token(token):
    if token in REGION_TOKENS:
        return "region"

    if ANNOTATION_PATTERN.fullmatch(token):
        return "annotation"

    return "unknown"


def classify_identifier(
    label,
    text,
):
    if not text:
        return "empty"

    if text.casefold() in NUMBERLESS_IDENTIFIERS:
        return "numberless"

    if (
        label,
        text,
    ) in TITLE_REFERENCE_CANDIDATES:
        return "title_reference_candidate"

    if re.fullmatch(r"[0-9]+", text):
        return "numeric"

    if not DIGIT_PATTERN.search(text):
        return "without_digits"

    if LETTER_PATTERN.search(text):
        return "alphanumeric"

    return "numeric_with_symbols"


def build_character_shape(text):
    shape = []

    for character in text:
        if "0" <= character <= "9":
            token = "9"

        elif character.isalpha():
            token = "A"

        elif character.isspace():
            token = " "

        else:
            token = character

        shape.append(token)

    return "".join(shape)


def analyze_catalog_result(result):
    text = result.get("remainder_raw")

    inspection = {
        **result,
        "identifier_type": None,
        "identifier_body_candidate": None,
        "character_shape": None,
        "region_tokens": [],
        "annotation_tokens": [],
        "unknown_tokens": [],
        "parenthesized_tokens": [],
        "symbols": [],
        "leading_zero_sequences": [],
        "has_digits": False,
        "has_letters": False,
        "has_comma": False,
        "has_slash": False,
        "review_reasons_catalog": [],
    }

    if result["status"] != "matched":
        inspection["identifier_type"] = "unresolved"
        inspection["review_reasons_catalog"].append(
            "Label parsing not completed"
        )
        return inspection

    if not text:
        inspection["identifier_type"] = "empty"
        inspection["review_reasons_catalog"].append(
            "Empty identifier remainder"
        )
        return inspection

    matches = list(
        PARENTHESIS_PATTERN.finditer(text)
    )

    for match in matches:
        token = match.group(1).strip()

        token_type = classify_parenthesized_token(
            token
        )

        inspection["parenthesized_tokens"].append({
            "text_raw": match.group(0),
            "token": token,
            "type": token_type,
            "start": match.start(),
            "end": match.end(),
        })

        if token_type == "region":
            inspection["region_tokens"].append(
                token
            )

        elif token_type == "annotation":
            inspection["annotation_tokens"].append(
                token
            )

        else:
            inspection["unknown_tokens"].append(
                token
            )

    body = text

    for token in reversed(
        inspection["parenthesized_tokens"]
    ):
        if token["type"] not in {
            "region",
            "annotation",
        }:
            continue

        body = (
            body[:token["start"]]
            + " "
            + body[token["end"]:]
        )

    body = " ".join(body.split())

    inspection["identifier_body_candidate"] = body

    inspection["identifier_type"] = (
        classify_identifier(
            result["label"],
            body,
        )
    )

    inspection["character_shape"] = (
        build_character_shape(body)
    )

    inspection["symbols"] = [
        name
        for name, symbol in SYMBOLS.items()
        if symbol in body
    ]

    inspection["leading_zero_sequences"] = (
        LEADING_ZERO_PATTERN.findall(body)
    )

    inspection["has_digits"] = bool(
        DIGIT_PATTERN.search(body)
    )

    inspection["has_letters"] = bool(
        LETTER_PATTERN.search(body)
    )

    inspection["has_comma"] = "," in body
    inspection["has_slash"] = "/" in body

    remaining_parentheses = (
        PARENTHESIS_PATTERN.sub("", text)
    )

    if (
        "(" in remaining_parentheses
        or ")" in remaining_parentheses
    ):
        inspection["review_reasons_catalog"].append(
            "Unbalanced or nested parentheses"
        )

    if inspection["unknown_tokens"]:
        inspection["review_reasons_catalog"].append(
            "Unknown parenthesized token"
        )

    if inspection["identifier_type"] in {
        "empty",
        "without_digits",
        "unresolved",
    }:
        inspection["review_reasons_catalog"].append(
            "Unrecognized identifier structure"
        )

    if ";" in body:
        inspection["review_reasons_catalog"].append(
            "Unexpected semicolon"
        )

    return inspection


def analyze_catalog_results(results):
    return [
        analyze_catalog_result(result)
        for result in results
    ]


def print_counter(
    title,
    counter,
    limit=None,
):
    print(f"\n--- {title} ---")
    print(f"Unique values: {len(counter)}")

    for value, count in counter.most_common(limit):
        print(f"{count:5d}  {value}")


def print_summary(
    inspections,
    version,
    labels,
):
    total = len(inspections)

    unique_parts = {
        result["part_raw"]
        for result in inspections
    }

    review_results = [
        result
        for result in inspections
        if result["review_reasons_catalog"]
    ]

    print("=== CATALOG NUMBER INSPECTION ===")
    print(f"Dictionary version: {version}")
    print(f"Registered labels: {len(labels)}")
    print(f"Identifier parts: {total}")
    print(f"Unique identifier parts: {len(unique_parts)}")

    print(
        "Parts requiring review: "
        f"{len(review_results)}"
    )

    print(
        "Parts with region tokens: "
        f"{sum(bool(r['region_tokens']) for r in inspections)}"
    )

    print(
        "Parts with annotation tokens: "
        f"{sum(bool(r['annotation_tokens']) for r in inspections)}"
    )

    print(
        "Parts with comma notation: "
        f"{sum(r['has_comma'] for r in inspections)}"
    )

    print(
        "Parts with slash notation: "
        f"{sum(r['has_slash'] for r in inspections)}"
    )

    print(
        "Parts with leading zero sequences: "
        f"{sum(bool(r['leading_zero_sequences']) for r in inspections)}"
    )

    print_counter(
        "IDENTIFIER TYPES",
        Counter(
            result["identifier_type"]
            for result in inspections
        ),
    )

    print_counter(
        "REGION TOKENS",
        Counter(
            token
            for result in inspections
            for token in result["region_tokens"]
        ),
    )

    print_counter(
        "ANNOTATION TOKENS",
        Counter(
            token
            for result in inspections
            for token in result["annotation_tokens"]
        ),
    )

    print_counter(
        "UNKNOWN PARENTHESIZED TOKENS",
        Counter(
            token
            for result in inspections
            for token in result["unknown_tokens"]
        ),
    )

    print_counter(
        "SYMBOLS",
        Counter(
            symbol
            for result in inspections
            for symbol in result["symbols"]
        ),
    )

    print_counter(
        "CHARACTER SHAPES",
        Counter(
            result["character_shape"]
            for result in inspections
        ),
    )


def print_result(result):
    print(f"  Original: {result['part_raw']!r}")
    print(f"  Label: {result['label']!r}")
    print(f"  Remainder: {result['remainder_raw']!r}")

    print(
        "  Body candidate: "
        f"{result['identifier_body_candidate']!r}"
    )

    print(
        "  Identifier type: "
        f"{result['identifier_type']}"
    )

    print(
        "  Character shape: "
        f"{result['character_shape']!r}"
    )

    print(f"  Regions: {result['region_tokens']}")
    print(f"  Annotations: {result['annotation_tokens']}")
    print(f"  Unknown tokens: {result['unknown_tokens']}")
    print(f"  Symbols: {result['symbols']}")

    print(
        "  Leading zero sequences: "
        f"{result['leading_zero_sequences']}"
    )

    print(
        "  Review reasons: "
        f"{result['review_reasons_catalog']}"
    )


def print_review_results(inspections):
    print("\n=== REVIEW RESULTS ===")

    selected = [
        result
        for result in inspections
        if result["review_reasons_catalog"]
    ]

    print(f"Total: {len(selected)}")

    for result in selected:
        print(
            f"\n{result['source_id']} / "
            f"Block {result['block_number']} / "
            f"Line {result['line_number']} / "
            f"Part {result['part_number']}"
        )

        print_result(result)


def print_selected_results(
    inspections,
    title,
    predicate,
):
    selected = [
        result
        for result in inspections
        if predicate(result)
    ]

    grouped = defaultdict(list)

    for result in selected:
        grouped[result["part_raw"]].append(
            result
        )

    print(f"\n=== {title} ===")
    print(f"Occurrences: {len(selected)}")
    print(f"Unique values: {len(grouped)}")

    for part_raw in sorted(
        grouped,
        key=str.casefold,
    ):
        group = grouped[part_raw]

        print(f"\nOccurrences: {len(group)}")

        print_result(group[0])


def print_special_results(inspections):
    print_selected_results(
        inspections,
        "COMMA NOTATION",
        lambda result: result["has_comma"],
    )

    print_selected_results(
        inspections,
        "SLASH NOTATION",
        lambda result: result["has_slash"],
    )

    print_selected_results(
        inspections,
        "REGION TOKENS",
        lambda result: bool(
            result["region_tokens"]
        ),
    )

    print_selected_results(
        inspections,
        "ANNOTATION TOKENS",
        lambda result: bool(
            result["annotation_tokens"]
        ),
    )

    print_selected_results(
        inspections,
        "LEADING ZERO SEQUENCES",
        lambda result: bool(
            result["leading_zero_sequences"]
        ),
    )

    print_selected_results(
        inspections,
        "SPECIAL IDENTIFIERS",
        lambda result: (
            result["identifier_type"] in {
                "numberless",
                "title_reference_candidate",
            }
            or "hash" in result["symbols"]
        ),
    )


def validate_results(
    results,
    inspections,
):
    if len(results) != len(inspections):
        raise ValueError(
            "Identifier part count mismatch"
        )

    identities = set()
    repeated = {}

    for original, inspected in zip(
        results,
        inspections,
        strict=True,
    ):
        for key, value in original.items():
            if inspected[key] != value:
                raise ValueError(
                    f"Original field modified: {key}"
                )

        identity = (
            inspected["source_id"],
            inspected["block_number"],
            inspected["line_number"],
            inspected["part_number"],
        )

        if identity in identities:
            raise ValueError(
                f"Duplicate identity: {identity}"
            )

        identities.add(identity)

        text = inspected["remainder_raw"]

        for token in inspected[
            "parenthesized_tokens"
        ]:
            original_token = text[
                token["start"]:token["end"]
            ]

            if original_token != token["text_raw"]:
                raise ValueError(
                    "Parenthesized token mismatch"
                )

        body = inspected[
            "identifier_body_candidate"
        ]

        if body is not None:
            if inspected["character_shape"] != (
                build_character_shape(body)
            ):
                raise ValueError(
                    "Character shape mismatch"
                )

            if inspected["has_comma"] != (
                "," in body
            ):
                raise ValueError(
                    "Comma flag mismatch"
                )

            if inspected["has_slash"] != (
                "/" in body
            ):
                raise ValueError(
                    "Slash flag mismatch"
                )

            if inspected[
                "leading_zero_sequences"
            ] != LEADING_ZERO_PATTERN.findall(body):
                raise ValueError(
                    "Leading zero sequence mismatch"
                )

        signature = {
            key: value
            for key, value in inspected.items()
            if key not in original
        }

        part_raw = inspected["part_raw"]

        if part_raw in repeated:
            if repeated[part_raw] != signature:
                raise ValueError(
                    "Repeated identifier inconsistency"
                )

        else:
            repeated[part_raw] = signature

    print("\n=== INTEGRITY CHECK ===")
    print("Identifier part count: OK")
    print("Original fields preserved: OK")
    print("Identifier identities unique: OK")
    print("Parenthesized token positions: OK")
    print("Character shapes consistent: OK")
    print("Comma and slash flags: OK")
    print("Leading zero sequences: OK")
    print("Repeated identifiers consistent: OK")


if __name__ == "__main__":
    raise SystemExit("This module is an analysis library. Use python -m common_json --help.")
