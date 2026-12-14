from collections import defaultdict
from copy import deepcopy

from jdl.extraction.extract_metadata import extract_metadata
from jdl.release.release_field_extraction import extract_release_lines
from jdl.release.parse_release_lines import parse_release_lines
from jdl.catalog.label_analysis import extract_identifier_parts
from jdl.catalog.parse_labels import parse_label
from jdl.catalog.catalog_number_analysis import analyze_catalog_result
from jdl.catalog.parse_catalog_numbers import parse_single_catalog
from jdl.catalog.parse_catalog_qualifiers import parse_catalog_qualifier
from jdl.catalog.parse_catalog_commas import (
    parse_catalog_comma,
    parse_comma_component,
    split_catalog_commas,
)
from jdl.catalog.validate_catalog_number import validate_catalog_number


CONTEXT_RULE_VERSION = 1

CONTEXT_REVIEW_REASON = (
    "Possible abbreviated Savoy Jazz "
    "label in catalog component"
)

CONTEXT_LABELS = {
    "Savoy",
    "Savoy Jazz",
}

EVIDENCE_IDENTITY_FIELDS = (
    "source_id",
    "block_number",
    "line_number",
    "part_number",
)

EVIDENCE_STATUSES = {
    "parsed_single",
    "parsed_qualified",
    "parsed_multiple",
}


def build_release_context_index(
    sessions,
    patterns,
):
    metadata = extract_metadata(sessions)
    release_lines = extract_release_lines(metadata)
    releases = parse_release_lines(release_lines)
    parts = extract_identifier_parts(releases)

    index = defaultdict(list)

    for part in parts:
        labeled = parse_label(
            part,
            patterns,
        )

        if labeled["status"] != "matched":
            continue

        inspected = analyze_catalog_result(
            labeled
        )

        parsed = parse_single_catalog(
            inspected,
            patterns,
        )

        parsed = parse_catalog_qualifier(
            parsed,
            patterns,
        )

        parsed = parse_catalog_comma(
            parsed,
            patterns,
        )

        if (
            parsed["catalog_status"]
            not in EVIDENCE_STATUSES
        ):
            continue

        for number in parsed["catalog_numbers"]:
            catalog_number = number[
                "catalog_number_raw"
            ]

            key = (
                part["source_id"],
                catalog_number,
            )

            evidence = {
                field: part[field]
                for field in EVIDENCE_IDENTITY_FIELDS
            }

            evidence.update({
                "label": parsed["label"],
                "catalog_number_raw": catalog_number,
                "region_raw": number["region_raw"],
                "annotations_raw": deepcopy(
                    number["annotations_raw"]
                ),
                "part_raw": part["part_raw"],
                "catalog_status": parsed[
                    "catalog_status"
                ],
            })

            index[key].append(evidence)

    return dict(index)


def is_context_target(reference):
    return (
        reference.get("catalog_status")
        == "review_required"
        and reference.get("catalog_parse_reason")
        == CONTEXT_REVIEW_REASON
        and reference.get("label") == "Savoy"
    )


def interpret_context_component(component):
    words = component.split(maxsplit=1)

    if (
        len(words) == 2
        and words[0].casefold() == "jazz"
    ):
        return {
            "label": "Savoy Jazz",
            "catalog_number_raw": words[1],
            "label_resolution": (
                "abbreviated_label"
            ),
        }

    return {
        "label": "Savoy",
        "catalog_number_raw": component,
        "label_resolution": (
            "shared_label"
        ),
    }


def resolve_context_component(
    source_id,
    component,
    component_number,
    context_index,
    patterns,
):
    interpreted = interpret_context_component(
        component
    )

    label = interpreted["label"]

    catalog_number = interpreted[
        "catalog_number_raw"
    ]

    result = {
        "component_number": component_number,
        "component_raw": component,
        **interpreted,
        "context_status": "review_required",
        "context_reason": None,
        "context_evidence": [],
        "context_candidate_labels": [],
        "catalog_validation": None,
        "catalog_number": None,
    }

    if label not in CONTEXT_LABELS:
        result["context_reason"] = (
            "Unsupported context label"
        )
        return result

    number, error, validation = (
        parse_comma_component(
            label,
            catalog_number,
            patterns,
            include_validation=True,
        )
    )

    if error is not None:
        result["context_reason"] = error
        result["catalog_validation"] = validation
        return result

    if (
        number["catalog_number_raw"]
        != catalog_number
        or number["region_raw"] is not None
        or number["annotations_raw"]
    ):
        result["context_reason"] = (
            "Unsupported qualified context component"
        )
        return result

    evidence = deepcopy(
        context_index.get(
            (source_id, catalog_number),
            [],
        )
    )

    result["context_evidence"] = evidence

    candidate_labels = sorted({
        item["label"]
        for item in evidence
    })

    result["context_candidate_labels"] = (
        candidate_labels
    )

    if not evidence:
        result["context_reason"] = (
            "No same-session release evidence"
        )
        return result

    if len(candidate_labels) != 1:
        result["context_reason"] = (
            "Conflicting same-session labels"
        )
        return result

    if candidate_labels[0] != label:
        result["context_reason"] = (
            "Expected label does not match "
            "same-session evidence"
        )
        return result

    exact_evidence = [
        item
        for item in evidence
        if (
            item["region_raw"] is None
            and not item["annotations_raw"]
        )
    ]

    if not exact_evidence:
        result["context_reason"] = (
            "No unqualified same-session evidence"
        )
        return result

    validation = validate_catalog_number(
        label,
        catalog_number,
        patterns,
    )

    result["catalog_validation"] = validation

    if validation["validation_status"] != "accepted":
        result["context_reason"] = (
            "Context catalog validation failed"
        )
        return result

    result.update({
        "context_status": "matched",
        "context_reason": None,
        "catalog_number": {
            **number,
            "label": label,
            "label_resolution": interpreted[
                "label_resolution"
            ],
            "context_evidence": deepcopy(
                exact_evidence
            ),
        },
    })

    return result


def resolve_release_context(
    reference,
    context_index,
    patterns,
):
    if not is_context_target(reference):
        return reference

    result = {
        **reference,
        "context_rule_version": (
            CONTEXT_RULE_VERSION
        ),
        "context_rule": (
            "savoy_jazz_abbreviated_label"
        ),
        "context_status": "review_required",
        "context_reason": None,
        "context_components": [],
        "context_errors": [],
        "catalog_numbers": [],
        "catalog_count": 0,
    }

    remainder = reference.get("remainder_raw")

    if not isinstance(remainder, str):
        result["context_reason"] = (
            "Missing context remainder"
        )
        return result

    try:
        components = split_catalog_commas(
            remainder
        )

    except ValueError as error:
        result["context_reason"] = str(error)
        return result

    if len(components) < 2:
        result["context_reason"] = (
            "Expected multiple context components"
        )
        return result

    interpretations = [
        interpret_context_component(component)
        for component in components
    ]

    if (
        interpretations[0]["label"] != "Savoy"
        or not any(
            item["label"] == "Savoy Jazz"
            for item in interpretations
        )
    ):
        result["context_reason"] = (
            "Unsupported abbreviated label structure"
        )
        return result

    numbers = []
    errors = []
    component_results = []

    for component_number, component in enumerate(
        components,
        start=1,
    ):
        resolved = resolve_context_component(
            reference["source_id"],
            component,
            component_number,
            context_index,
            patterns,
        )

        component_results.append(resolved)

        if resolved["context_status"] != "matched":
            errors.append({
                "component_number": component_number,
                "component_raw": component,
                "reason": resolved["context_reason"],
            })
            continue

        numbers.append(
            deepcopy(
                resolved["catalog_number"]
            )
        )

    result["context_components"] = (
        component_results
    )

    result["context_errors"] = errors

    if errors:
        result["context_reason"] = (
            "One or more context components "
            "could not be resolved"
        )
        return result

    result.update({
        "context_status": "matched",
        "context_reason": None,
        "reference_kind": "catalog_number",
        "catalog_status": "parsed_multiple",
        "catalog_numbers": numbers,
        "catalog_count": len(numbers),
        "catalog_parse_reason": None,
        "mixed_labels": True,
        "context_labels": sorted({
            number["label"]
            for number in numbers
        }),
        "label_scope": "component_level",
        "context_source": "same_session_release",
        "external_identity_verified": False,
    })

    return result
