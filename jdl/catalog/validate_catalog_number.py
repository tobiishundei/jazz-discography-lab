"""Validate extracted catalog numbers without modifying source data."""

import re

from jdl.catalog.parse_labels import parse_label


VALIDATION_RULE_VERSION = 1

CATALOG_PATTERN = re.compile(
    r"[A-Za-z0-9#][A-Za-z0-9 .#-]*"
)

UNCERTAINTY_PATTERN = re.compile(
    r"(?<![A-Za-z_])"
    r"(?:probably|possibly|unknown|unidentified)"
    r"(?![A-Za-z_])",
    re.IGNORECASE,
)

NUMBERLESS_PATTERN = re.compile(
    r"(?<![A-Za-z_])"
    r"(?:no[\s-]+numbers?|unnumbered)"
    r"(?![A-Za-z_])",
    re.IGNORECASE,
)

RELEASE_STATUS_PATTERN = re.compile(
    r"(?<![A-Za-z_])"
    r"(?:unissued|unreleased|not\s+released)"
    r"(?![A-Za-z_])",
    re.IGNORECASE,
)

TITLE_REFERENCE_PATTERNS = {
    "Mercury": re.compile(
        r"(?<![A-Za-z_])"
        r"jazz\s+scene"
        r"(?![A-Za-z_])",
        re.IGNORECASE,
    ),
}

REPEATED_SYMBOL_PATTERN = re.compile(
    r"[-.#]{2,}"
)

TRAILING_SYMBOL_PATTERN = re.compile(
    r"[-.#]\s*$"
)

VALIDATION_RULES = {
    "V01": {
        "severity": "invalid",
        "reason": "Missing or invalid catalog number",
    },
    "V02": {
        "severity": "invalid",
        "reason": "Catalog number contains no digits",
    },
    "V03": {
        "severity": "invalid",
        "reason": "Unsupported catalog characters",
    },
    "V04": {
        "severity": "review_required",
        "reason": "Uncertainty notation",
    },
    "V05": {
        "severity": "review_required",
        "reason": "Numberless notation mixed with number",
    },
    "V06": {
        "severity": "review_required",
        "reason": "Release status mixed with number",
    },
    "V07": {
        "severity": "review_required",
        "reason": "Known title reference mixed with number",
    },
    "V08": {
        "severity": "review_required",
        "reason": "Unexpected label",
    },
    "V09": {
        "severity": "review_required",
        "reason": "Repeated catalog symbols",
    },
    "V10": {
        "severity": "review_required",
        "reason": "Trailing catalog symbol",
    },
}


def build_finding(code, detail=None):
    """Create an independent finding from a registered rule."""

    rule = VALIDATION_RULES[code]
    reason = rule["reason"]

    if detail is not None:
        reason = f"{reason}: {detail}"

    return {
        "code": code,
        "severity": rule["severity"],
        "reason": reason,
    }


def get_validation_status(findings):
    """Return the highest severity represented by findings."""

    severities = {
        finding["severity"]
        for finding in findings
    }

    if "invalid" in severities:
        return "invalid"

    if "review_required" in severities:
        return "review_required"

    return "accepted"


def build_validation_result(findings):
    """Build a validation result without modifying findings."""

    return {
        "validation_status": get_validation_status(
            findings
        ),
        "findings": [
            dict(finding)
            for finding in findings
        ],
    }


def validate_catalog_number(
    label,
    catalog_number,
    label_patterns,
):
    """Validate one extracted catalog number.

    The label must exactly match a registered canonical
    label name in the supplied label patterns.

    A non-canonical or unregistered label raises ValueError.

    The catalog number must not include region notation
    or annotations.

    Leading and trailing whitespace is not permitted.
    Internal ASCII spaces are preserved.

    This function does not normalize, correct, expand,
    or otherwise modify the supplied catalog number.

    An accepted result does not establish that a catalog
    number corresponds to an actual release.
    """

    if not isinstance(label, str) or not label.strip():
        raise ValueError(
            "A non-empty canonical label is required"
        )

    if not any(
        item["label"] == label
        for item in label_patterns
    ):
        raise ValueError(
            f"A registered canonical label is required: {label!r}"
        )

    findings = []

    # V01: Missing or invalid catalog number.
    if (
        not isinstance(catalog_number, str)
        or not catalog_number.strip()
    ):
        findings.append(
            build_finding("V01")
        )

        return build_validation_result(findings)

    # V02: Missing ASCII digits.
    if re.search(r"[0-9]", catalog_number) is None:
        findings.append(
            build_finding("V02")
        )

    # V03: Unsupported characters or trailing ASCII spaces.
    if (
        CATALOG_PATTERN.fullmatch(catalog_number) is None
        or catalog_number.endswith(" ")
    ):
        findings.append(
            build_finding("V03")
        )

    # V04: Uncertainty notation.
    if UNCERTAINTY_PATTERN.search(catalog_number):
        findings.append(
            build_finding("V04")
        )

    # V05: Numberless notation.
    if NUMBERLESS_PATTERN.search(catalog_number):
        findings.append(
            build_finding("V05")
        )

    # V06: Release status notation.
    if RELEASE_STATUS_PATTERN.search(catalog_number):
        findings.append(
            build_finding("V06")
        )

    # V07: Known title reference notation.
    title_pattern = TITLE_REFERENCE_PATTERNS.get(
        label
    )

    if (
        title_pattern is not None
        and title_pattern.search(catalog_number)
    ):
        findings.append(
            build_finding("V07")
        )

    # V08: Unexpected label prefix.
    label_result = parse_label(
        {"part_raw": catalog_number},
        label_patterns,
    )

    detected_label = label_result.get("label")

    if (
        detected_label is not None
        and detected_label != label
    ):
        findings.append(
            build_finding(
                "V08",
                detail=detected_label,
            )
        )

    # V09: Repeated catalog symbols.
    if REPEATED_SYMBOL_PATTERN.search(
        catalog_number
    ):
        findings.append(
            build_finding("V09")
        )

    # V10: Trailing catalog symbol.
    if TRAILING_SYMBOL_PATTERN.search(
        catalog_number
    ):
        findings.append(
            build_finding("V10")
        )

    return build_validation_result(findings)
