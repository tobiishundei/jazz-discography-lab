import re
from collections import Counter, defaultdict

from bs4 import BeautifulSoup, NavigableString, Tag



MARKER_PATTERN = re.compile(r"^\s*([*=])\s*")

YEAR_PATTERN = re.compile(
    r"(?P<year>[0-9]{4})"
    r"(?P<qualifier>[+?])?"
)

DECADE_PATTERN = re.compile(
    r"(?:(?P<qualifier>early|mid|late) )?"
    r"(?P<decade>[0-9]{3}0)s"
)


def normalize_text(text):
    return " ".join(text.split())


def split_html_parts(html):
    soup = BeautifulSoup(html, "lxml")

    container = soup.body

    if container is None:
        container = soup

    italic_tags = container.find_all(["i", "em"])

    if len(italic_tags) != 1:
        raise ValueError(
            "Expected exactly one italic tag"
        )

    italic = italic_tags[0]

    if italic.parent is not container:
        raise ValueError(
            "Italic tag is not a direct child"
        )

    before = []
    after = []

    found_title = False

    for node in container.children:
        if node is italic:
            found_title = True
            continue

        if isinstance(node, NavigableString):
            text = str(node)

        elif isinstance(node, Tag):
            raise ValueError(
                f"Unexpected HTML tag: {node.name}"
            )

        else:
            continue

        if found_title:
            after.append(text)
        else:
            before.append(text)

    return {
        "prefix_raw": normalize_text(
            "".join(before)
        ),
        "title_raw": normalize_text(
            italic.get_text(" ", strip=True)
        ),
        "suffix_raw": normalize_text(
            "".join(after)
        ),
    }


def parse_year(text):
    result = {
        "year_raw": text,
        "year": None,
        "year_min": None,
        "year_max": None,
        "year_qualifier": None,
        "year_status": "unparsed",
        "release_status": "unspecified",
    }

    if not text:
        result["year_status"] = "missing"
        return result

    if text.casefold() == "not released":
        result["year_status"] = "not_applicable"
        result["release_status"] = "not_released"
        return result

    decade_match = DECADE_PATTERN.fullmatch(text)

    if decade_match is not None:
        decade = int(
            decade_match.group("decade")
        )

        result["year_min"] = decade
        result["year_max"] = decade + 9
        result["year_qualifier"] = decade_match.group("qualifier")
        result["year_status"] = "decade"

        return result

    match = YEAR_PATTERN.fullmatch(text)

    if match is None:
        return result

    year = int(match.group("year"))
    qualifier = match.group("qualifier")

    result["year"] = year
    result["year_qualifier"] = qualifier

    if qualifier is not None:
        result["year_status"] = "qualified"

    else:
        result["year_status"] = "exact"
        result["year_min"] = year
        result["year_max"] = year

    return result


def classify_title(text):
    if not text:
        return "missing"

    if text == "-":
        return "dash"

    return "stated"


def parse_release_line(release):
    result = {
        **release,
        "status": "unparsed",
        "prefix_raw": None,
        "suffix_raw": None,
        "identifier_raw": None,
        "title_raw": None,
        "title_status": None,
        "year_raw": None,
        "year": None,
        "year_min": None,
        "year_max": None,
        "year_qualifier": None,
        "year_status": None,
        "release_status": None,
        "review_reasons": [],
    }

    try:
        parts = split_html_parts(
            release["html_raw"]
        )

    except ValueError as error:
        result["review_reasons"].append(
            str(error)
        )
        return result

    result.update(parts)

    result.update(
        parse_year(parts["suffix_raw"])
    )

    result["title_status"] = classify_title(
        parts["title_raw"]
    )

    marker_match = MARKER_PATTERN.match(
        parts["prefix_raw"]
    )

    if marker_match is None:
        result["review_reasons"].append(
            "Missing release marker"
        )
        return result

    marker = marker_match.group(1)

    if marker != release["marker"]:
        result["review_reasons"].append(
            "Release marker mismatch"
        )
        return result

    identifier = parts["prefix_raw"][
        marker_match.end():
    ].strip()

    result["identifier_raw"] = identifier

    if not identifier:
        result["review_reasons"].append(
            "Missing release identifier"
        )
        return result

    if result["title_status"] == "missing":
        result["review_reasons"].append(
            "Missing release title"
        )

    if result["year_status"] == "unparsed":
        result["review_reasons"].append(
            "Unrecognized release year notation"
        )

    result["status"] = (
        "review_required"
        if result["review_reasons"]
        else "parsed"
    )

    return result


def parse_release_lines(releases):
    return [
        parse_release_line(release)
        for release in releases
    ]


def print_counter(title, counts):
    print(f"\n--- {title} ---")

    for name, count in counts.most_common():
        print(f"{str(name):25} {count}")


def print_summary(results):
    total = len(results)

    statuses = Counter(
        result["status"]
        for result in results
    )

    parsed = statuses["parsed"]

    rate = (
        parsed / total * 100
        if total
        else 0
    )

    print("=== RELEASE LINE PARSING SUMMARY ===")

    print(f"Total release lines: {total}")
    print(f"Parsed: {parsed}")
    print(f"Parsing rate: {rate:.2f}%")

    print_counter(
        "PARSING STATUS",
        statuses,
    )

    print_counter(
        "MARKER",
        Counter(
            result["marker"]
            for result in results
        ),
    )

    print_counter(
        "TITLE STATUS",
        Counter(
            result["title_status"]
            for result in results
        ),
    )

    print_counter(
        "YEAR STATUS",
        Counter(
            result["year_status"]
            for result in results
        ),
    )

    print_counter(
        "YEAR QUALIFIERS",
        Counter(
            result["year_qualifier"]
            for result in results
            if result["year_qualifier"] is not None
        ),
    )

    print_counter(
        "RELEASE STATUS",
        Counter(
            result["release_status"]
            for result in results
        ),
    )

    print_counter(
        "DECADE NOTATIONS",
        Counter(
            result["year_raw"]
            for result in results
            if result["year_status"] == "decade"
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

    identifiers = [
        result["identifier_raw"]
        for result in results
        if result["identifier_raw"]
    ]

    print("\n--- IDENTIFIER STRUCTURE ---")

    print(
        "Unique raw identifiers: "
        f"{len(set(identifiers))}"
    )

    print(
        "Identifiers containing comma: "
        f"{sum(',' in value for value in identifiers)}"
    )

    print(
        "Identifiers containing semicolon: "
        f"{sum(';' in value for value in identifiers)}"
    )

    print(
        "Identifiers containing parentheses: "
        f"{sum('(' in value for value in identifiers)}"
    )

    print(
        "Identifiers containing slash: "
        f"{sum('/' in value for value in identifiers)}"
    )


def print_result(result):
    print(
        f"{result['source_id']} / "
        f"Block {result['block_number']} / "
        f"Line {result['line_number']}"
    )

    print(f"Status: {result['status']}")
    print(f"Raw: {result['text_raw']}")
    print(f"HTML: {result['html_raw']}")
    print(f"Marker: {result['marker']!r}")

    print(
        "Identifier: "
        f"{result['identifier_raw']!r}"
    )

    print(f"Title: {result['title_raw']!r}")
    print(f"Title status: {result['title_status']}")
    print(f"Year raw: {result['year_raw']!r}")
    print(f"Year: {result['year']!r}")

    print(f"Year min: {result['year_min']!r}")
    print(f"Year max: {result['year_max']!r}")

    print(
        "Year qualifier: "
        f"{result['year_qualifier']!r}"
    )

    print(f"Year status: {result['year_status']}")

    print(
        "Release status: "
        f"{result['release_status']}"
    )

    if result["review_reasons"]:
        print(
            "Review reasons: "
            f"{result['review_reasons']}"
        )

    print()


def print_review_results(results):
    print("\n=== RESULTS REQUIRING REVIEW ===")

    selected = [
        result
        for result in results
        if result["status"] != "parsed"
    ]

    print(f"Total: {len(selected)}\n")

    for result in selected:
        print_result(result)


def print_year_samples(results, limit=10):
    print("\n=== YEAR NOTATION SAMPLES ===")

    grouped = defaultdict(list)

    for result in results:
        grouped[result["year_status"]].append(
            result
        )

    for status, items in grouped.items():
        print(f"\n--- {status} ---")
        print(f"Total: {len(items)}\n")

        seen = set()
        printed = 0

        for result in items:
            key = result["year_raw"]

            if key in seen:
                continue

            seen.add(key)

            print_result(result)

            printed += 1

            if printed >= limit:
                break


def print_identifier_samples(results, limit=20):
    print("\n=== IDENTIFIER STRUCTURE SAMPLES ===")

    grouped = defaultdict(list)

    for result in results:
        identifier = result["identifier_raw"]

        if not identifier:
            continue

        if ";" in identifier:
            category = "contains_semicolon"

        elif "," in identifier:
            category = "contains_comma"

        elif "(" in identifier:
            category = "contains_parentheses"

        elif "/" in identifier:
            category = "contains_slash"

        else:
            category = "other"

        grouped[category].append(result)

    for category, items in grouped.items():
        print(f"\n--- {category} ---")
        print(f"Total: {len(items)}\n")

        seen = set()
        printed = 0

        for result in items:
            identifier = result["identifier_raw"]

            if identifier in seen:
                continue

            seen.add(identifier)

            print_result(result)

            printed += 1

            if printed >= limit:
                break


def print_session(results, source_id):
    print("\n" + "=" * 72)
    print(f"SESSION: {source_id}\n")

    for result in results:
        if result["source_id"] == source_id:
            print_result(result)


def validate_year_fields(result, key):
    raw = result["year_raw"]
    year = result["year"]
    year_min = result["year_min"]
    year_max = result["year_max"]
    qualifier = result["year_qualifier"]
    year_status = result["year_status"]
    release_status = result["release_status"]

    valid_year_statuses = {
        "exact",
        "qualified",
        "decade",
        "missing",
        "not_applicable",
        "unparsed",
    }

    if year_status not in valid_year_statuses:
        raise ValueError(
            f"Invalid year status: {key}"
        )

    if release_status not in {
        "unspecified",
        "not_released",
    }:
        raise ValueError(
            f"Invalid release status: {key}"
        )

    if year_status in {"exact", "qualified"}:
        if type(year) is not int:
            raise ValueError(
                f"Missing numeric year: {key}"
            )

        reconstructed_year = (
            str(year).zfill(4)
            + (qualifier or "")
        )

        if reconstructed_year != raw:
            raise ValueError(
                f"Year notation mismatch: {key}"
            )

    elif year is not None:
        raise ValueError(
            f"Unexpected numeric year: {key}"
        )

    if year_status == "exact":
        if (
            qualifier is not None
            or year_min != year
            or year_max != year
        ):
            raise ValueError(
                f"Invalid exact year fields: {key}"
            )

    elif year_status == "qualified":
        if (
            qualifier not in {"+", "?"}
            or year_min is not None
            or year_max is not None
        ):
            raise ValueError(
                f"Invalid qualified year fields: {key}"
            )

    elif year_status == "decade":
        if (
            type(year_min) is not int
            or type(year_max) is not int
            or year_min % 10 != 0
            or year_max != year_min + 9
            or qualifier not in {None, "early", "mid", "late"}
        ):
            raise ValueError(
                f"Invalid decade range: {key}"
            )

        reconstructed_decade = (
            (qualifier + " " if qualifier is not None else "")
            + str(year_min).zfill(4) + "s"
        )

        if reconstructed_decade != raw:
            raise ValueError(
                f"Decade notation mismatch: {key}"
            )

    else:
        if (
            year_min is not None
            or year_max is not None
            or qualifier is not None
        ):
            raise ValueError(
                f"Unexpected year range: {key}"
            )

    if year_status == "missing":
        if raw != "":
            raise ValueError(
                f"Invalid missing year notation: {key}"
            )

    if year_status == "not_applicable":
        if (
            raw.casefold() != "not released"
            or release_status != "not_released"
        ):
            raise ValueError(
                f"Invalid unreleased notation: {key}"
            )

    elif release_status != "unspecified":
        raise ValueError(
            f"Unexpected release status: {key}"
        )

    if year_status == "unparsed":
        if result["status"] == "parsed":
            raise ValueError(
                f"Unparsed year accepted: {key}"
            )


def validate_results(releases, results):
    if len(releases) != len(results):
        raise ValueError(
            "Release line count mismatch"
        )

    keys = []

    for release, result in zip(
        releases,
        results,
        strict=True,
    ):
        for field, value in release.items():
            if result[field] != value:
                raise ValueError(
                    f"Original field changed: {field}"
                )

        key = (
            result["source_id"],
            result["block_number"],
            result["line_number"],
        )

        keys.append(key)

        for field in (
            "year_min",
            "year_max",
            "release_status",
        ):
            if field not in result:
                raise ValueError(
                    f"Missing structured field: {field}: {key}"
                )

        if result["status"] == "unparsed":
            continue

        if not result["identifier_raw"]:
            raise ValueError(
                f"Missing identifier: {key}"
            )

        if result["title_raw"] is None:
            raise ValueError(
                f"Missing title field: {key}"
            )

        if result["year_raw"] is None:
            raise ValueError(
                f"Missing year field: {key}"
            )

        validate_year_fields(result, key)

        reconstructed = normalize_text(
            " ".join([
                result["marker"],
                result["identifier_raw"],
                result["title_raw"],
                result["year_raw"],
            ])
        )

        if reconstructed != normalize_text(
            result["text_raw"]
        ):
            raise ValueError(
                f"Release text reconstruction mismatch: {key}"
            )

    if len(keys) != len(set(keys)):
        raise ValueError(
            "Duplicate release line identity"
        )

    print("\n=== INTEGRITY CHECK ===")
    print("Release line count: OK")
    print("Release line identities: OK")
    print("Original fields preserved: OK")
    print("Structured fields retained: OK")
    print("Year notation preserved: OK")
    print("Year ranges consistent: OK")
    print("Release statuses consistent: OK")
    print("Parsed text reconstruction: OK")


if __name__ == "__main__":
    raise SystemExit("This module is an analysis library. Use python -m common_json --help.")
