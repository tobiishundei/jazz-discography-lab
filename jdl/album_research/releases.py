"""Label, number and related releases, without completing what is not stated."""
import re

from bs4 import BeautifulSoup, NavigableString

from jdl.catalog.parse_labels import build_label_patterns, load_labels, parse_label
from jdl.catalog.validate_catalog_number import validate_catalog_number
from jdl.release.parse_release_lines import parse_year
from .page import clean

# "SteepleChase (D) SCS 1001": the page itself marks where the label ends.
_STATED = re.compile(r"^(?P<label>[^()]*[^()\s])\s+(?P<rest>\([A-Za-z]{1,12}\)\s*\S.*)$")
_REGION = re.compile(r"^\((?P<region>[A-Za-z]{1,12})\)\s*(?P<number>.+)$")
# A number whose label is omitted: an uppercase prefix and digits, nothing else.
_BARE_NUMBER = re.compile(r"(?:\([A-Za-z]{1,12}\)\s*)?(?:[A-Z]{1,8}[ -]?)?[0-9][A-Z0-9 ./-]*")
_YEAR = re.compile(r"^(?P<identifier>.+?)\s+in\s+(?P<year>(?:(?:early|mid|late) )?[0-9]{4}(?:s|[+?])?)$")
_BONUS = re.compile(r"[0-9]+ bonus tracks?", re.I)
_TITLE = re.compile(r"\ue000([0-9]+)\ue001")
RELATIONS = (("also released on", "also_released"), ("originally released on", "originally_released"),
             ("also scheduled on", "also_scheduled"), ("same as", "same_as"), ("part of", "part_of"))


def label_patterns():
    return build_label_patterns(load_labels()[1])


def parse_identifier(text, patterns):
    """Split at a known label or at a stated country; otherwise leave both null."""
    result = dict(label=None, label_basis=None, region_raw=None, catalog_number=None, review_reasons=[])
    if not text:
        result["review_reasons"].append("identifier_missing")
        return result
    parsed = parse_label(dict(part_raw=text), patterns)
    stated = _STATED.match(text)
    if parsed["status"] == "unmatched" and stated:
        result.update(label=stated["label"], label_basis="country_boundary")
        return _number(result, stated["rest"], patterns)
    if parsed["status"] != "matched":
        result["label"] = parsed["label"]
        result["review_reasons"].append("number_missing" if parsed["label"] else "label_unknown")
        return result
    result.update(label=parsed["label"], label_basis="dictionary")
    return _number(result, parsed["remainder_raw"], patterns)


def _number(result, text, patterns):
    region = _REGION.match(text)
    if region:
        result["region_raw"], text = region["region"], region["number"]
    result["catalog_number"] = text
    # A slash is kept as written and never expanded, so it is not a finding here.
    # The dictionary rules cover registered labels only.
    if result["label_basis"] == "country_boundary":
        accepted = any(c.isdigit() for c in text)
    else:
        accepted = validate_catalog_number(result["label"], text.replace("/", "-"),
                                           patterns)["validation_status"] == "accepted"
    if not accepted:
        result["review_reasons"].append("number_unusual")
    return result


def parse_heading(album, patterns):
    result = parse_identifier(album["identifier_raw"], patterns)
    if not album["identifier_separated"]:
        result["review_reasons"].append("identifier_layout")
    year = parse_year(album["year_raw"] or "")
    if year["year_status"] == "unparsed":
        result["review_reasons"].append("year_unparsed")
    # A qualified year ("1960?") is not a stated year.
    return dict(result, year=year["year"] if year["year_status"] == "exact" else None,
                year_status=year["year_status"])


def note_lines(note):
    """Lines of one note; titles (italic) become markers so commas in them are safe."""
    paragraph = BeautifulSoup(note["html"], "lxml").find("p")
    titles, current, lines = [], [], []

    def walk(node):
        for child in node.children:
            if isinstance(child, NavigableString):
                current.append(str(child))
            elif child.name == "br":
                lines.append("".join(current))
                current.clear()
            elif child.name in ("i", "em"):
                titles.append(clean(child.get_text(" ", strip=True)))
                current.append(f"\ue000{len(titles) - 1}\ue001")
            else:
                walk(child)

    walk(paragraph)
    lines.append("".join(current))
    return [clean(line) for line in lines if line.strip()], titles


def _plain(text, titles):
    return clean(_TITLE.sub(lambda m: titles[int(m[1])], text))


def parse_note(note, patterns):
    """Return (releases, unresolved lines). The raw note is always kept elsewhere."""
    releases, unresolved = [], []
    lines, titles = note_lines(note)
    for line in lines:
        body = line.lstrip("* ").rstrip(". ")
        relation = next(((phrase, name) for phrase, name in RELATIONS
                         if body.casefold().startswith(phrase + " ")), None)
        if relation is None:
            unresolved.append(_plain(line, titles))
            continue
        body, label, basis, title = body[len(relation[0]):].strip(), None, None, None
        for part in re.split(r"\.?\s+and on\s+|\s*[,;]\s*|\s+\+\s+", body):
            if not part:
                continue
            marker = _TITLE.fullmatch(part)
            if marker:
                if title is not None:
                    unresolved.append(title)
                title = titles[int(marker[1])]
                continue
            if _BONUS.fullmatch(part):
                releases.append(_release(relation[1], part, None, "bonus_tracks"))
                continue
            row = _release(relation[1], _plain(part, titles), title, "release")
            title = None
            year = _YEAR.match(row["text_raw"])
            identifier = year["identifier"] if year else row["text_raw"]
            parsed = parse_identifier(identifier, patterns)
            if parsed["label"] is None and label and _BARE_NUMBER.fullmatch(identifier):
                carried = _number(dict(parsed, label=label, label_basis=basis,
                                       review_reasons=["label_not_stated"]), identifier, patterns)
                parsed = dict(carried, label_basis="carried_from_previous")
            else:
                basis = parsed["label_basis"]
            row.update(parsed)
            # An unknown label must not hand an older label to the next number.
            label = parsed["label"]
            if year:
                fact = parse_year(year["year"])
                row.update(year_raw=year["year"], year=fact["year"] if fact["year_status"] == "exact" else None)
            releases.append(row)
        if title is not None:
            unresolved.append(title)
    return releases, unresolved


def _release(relation, text, title, kind):
    return dict(relation=relation, kind=kind, text_raw=text, title_raw=title, label=None,
                label_basis=None, region_raw=None, catalog_number=None, year_raw=None, year=None,
                review_reasons=[])
