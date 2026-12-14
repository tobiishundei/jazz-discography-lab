"""Consolidated catalog parsing regression tests."""

import unittest

from copy import deepcopy

from jdl.catalog.catalog_number_analysis import (
    analyze_catalog_result,
)

from jdl.catalog.parse_labels import (
    load_labels,
    build_label_patterns,
    parse_label,
)

from jdl.catalog.parse_catalog_numbers import (
    parse_single_catalog,
)

from jdl.catalog.parse_catalog_qualifiers import (
    parse_catalog_qualifier,
)

from jdl.catalog.parse_catalog_commas import (
    parse_catalog_comma,
    parse_catalog_commas,
)

from jdl.catalog.validate_catalog_number import (
    validate_catalog_number,
)

from jdl.catalog.parse_catalog_qualifiers import (
    parse_catalog_qualifiers,
)

from jdl.catalog.parse_catalog_commas import (
    split_catalog_commas,
    parse_catalog_comma,
    parse_catalog_commas,
)

from pathlib import Path

from jdl.catalog.parse_catalog_commas import (
    parse_catalog_comma,
)

from jdl.catalog.parse_catalog_slashes import (
    load_slash_rules,
    parse_catalog_slash,
)

from jdl.catalog.parse_catalog_numberless import (
    MUTABLE_FIELDS,
    get_identity,
    is_numberless_target,
    parse_catalog_numberless,
    parse_catalog_numberless_batch,
)

import json

import tempfile

from jdl.catalog.parse_catalog_slashes import (
    RULES_PATH,
    load_slash_rules,
    parse_catalog_slash,
)

from jdl.catalog.parse_catalog_slashes import (
    load_slash_rules,
    parse_catalog_slash,
    parse_catalog_slashes,
)

from collections import Counter

from jdl.catalog.catalog_number_analysis import (
    TITLE_REFERENCE_CANDIDATES,
    analyze_catalog_result,
)

from jdl.catalog.parse_catalog_numberless import (
    MUTABLE_FIELDS,
    NUMBERLESS_NOTATIONS,
    get_identity,
    is_numberless_target,
    parse_catalog_numberless,
    parse_catalog_numberless_batch,
)

from jdl.catalog.parse_catalog_title_references import (
    is_title_reference_target,
    parse_catalog_title_reference,
    parse_catalog_title_references,
)

from jdl.catalog.parse_catalog_numberless import (
    MUTABLE_FIELDS,
    get_identity,
    parse_catalog_numberless,
)


class CatalogCommaIntegrationTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        _, labels = load_labels()
        cls.patterns = build_label_patterns(labels)

    def make_result(self, label, remainder):
        return {
            "source_id": "comma-integration-test",
            "block_number": 1,
            "line_number": 1,
            "part_number": 1,
            "label": label,
            "part_raw": f"{label} {remainder}",
            "remainder_raw": remainder,
            "catalog_status": "deferred",
            "catalog_numbers": [],
            "catalog_count": 0,
            "catalog_parse_reason": "Comma notation",
        }

    def parse(self, label, remainder):
        return parse_catalog_comma(
            self.make_result(label, remainder),
            self.patterns,
        )

    def assert_rejected(self, result):
        self.assertEqual(
            result["catalog_status"],
            "review_required",
        )
        self.assertEqual(
            result["catalog_numbers"],
            [],
        )
        self.assertEqual(
            result["catalog_count"],
            0,
        )
        self.assertTrue(
            result["catalog_parse_reason"]
        )

    def assert_validation(
        self,
        result,
        component_number,
        label,
        catalog_number,
    ):
        errors = [
            error
            for error in result["comma_component_errors"]
            if error["component_number"]
            == component_number
        ]

        self.assertEqual(len(errors), 1)

        expected = validate_catalog_number(
            label,
            catalog_number,
            self.patterns,
        )

        self.assertNotEqual(
            expected["validation_status"],
            "accepted",
        )

        self.assertEqual(
            errors[0]["catalog_validation"],
            expected,
        )

    # Normal integration

    def test_valid_numeric_components(self):
        result = self.parse(
            "Savoy",
            "541, 542",
        )

        self.assertEqual(
            result["catalog_status"],
            "parsed_multiple",
        )
        self.assertEqual(
            result["catalog_count"],
            2,
        )

    def test_valid_leading_zero_components(self):
        result = self.parse(
            "Savoy",
            "001, 002",
        )

        self.assertEqual(
            [
                number["catalog_number_raw"]
                for number in result["catalog_numbers"]
            ],
            ["001", "002"],
        )



    def test_valid_mixed_components(self):
        result = self.parse(
            "Savoy",
            "541, (E) 542, 543",
        )

        self.assertEqual(
            result["catalog_status"],
            "parsed_multiple",
        )
        self.assertEqual(
            [
                number["region_raw"]
                for number in result["catalog_numbers"]
            ],
            [None, "E", None],
        )


    # Validation propagation



    def test_qualified_invalid_validation_propagated(self):
        result = self.parse(
            "Savoy",
            "541, (E) 542?",
        )

        self.assert_rejected(result)
        self.assert_validation(
            result,
            2,
            "Savoy",
            "542?",
        )




    def test_qualified_compound_validation_propagated(self):
        result = self.parse(
            "Savoy",
            "541, (E) UNKNOWN542---",
        )

        self.assert_rejected(result)
        self.assert_validation(
            result,
            2,
            "Savoy",
            "UNKNOWN542---",
        )




    def test_component_raw_text_preserved(self):
        result = self.parse(
            "Savoy",
            "541, (E) UNKNOWN542",
        )

        self.assert_rejected(result)

        self.assertEqual(
            result["comma_component_errors"][0][
                "component_raw"
            ],
            "(E) UNKNOWN542",
        )



    # Atomic adoption

    def test_invalid_first_component_blocks_all_numbers(self):
        result = self.parse(
            "Savoy",
            "541?, 542, 543",
        )

        self.assert_rejected(result)

    def test_invalid_middle_component_blocks_all_numbers(self):
        result = self.parse(
            "Savoy",
            "541, 542?, 543",
        )

        self.assert_rejected(result)

    def test_invalid_last_component_blocks_all_numbers(self):
        result = self.parse(
            "Savoy",
            "541, 542, 543?",
        )

        self.assert_rejected(result)

    def test_review_component_blocks_all_numbers(self):
        result = self.parse(
            "Savoy",
            "541, UNKNOWN542, 543",
        )

        self.assert_rejected(result)


    # Structural failures

    def test_different_label_is_structural_error(self):
        result = self.parse(
            "Savoy",
            "541, Dial 1015",
        )

        self.assert_rejected(result)

        error = result["comma_component_errors"][0]

        self.assertNotIn(
            "catalog_validation",
            error,
        )




    def test_structural_and_validation_errors_coexist(self):
        result = self.parse(
            "Savoy",
            "541?, Dial 1015, UNKNOWN542",
        )

        self.assert_rejected(result)

        errors = result["comma_component_errors"]

        self.assertEqual(
            [
                error["component_number"]
                for error in errors
            ],
            [1, 2, 3],
        )

        self.assertIn(
            "catalog_validation",
            errors[0],
        )
        self.assertNotIn(
            "catalog_validation",
            errors[1],
        )
        self.assertIn(
            "catalog_validation",
            errors[2],
        )

    # Stability and isolation

    def test_input_data_is_not_modified(self):
        original = self.make_result(
            "Savoy",
            "541, UNKNOWN542",
        )

        snapshot = deepcopy(original)

        parse_catalog_comma(
            original,
            self.patterns,
        )

        self.assertEqual(
            original,
            snapshot,
        )

    def test_label_patterns_are_not_modified(self):
        snapshot = deepcopy(self.patterns)

        self.parse(
            "Savoy",
            "541?, (E) UNKNOWN542",
        )

        self.assertEqual(
            self.patterns,
            snapshot,
        )


    def test_batch_matches_individual_results(self):
        inputs = [
            self.make_result("Savoy", "541, 542"),
            self.make_result("Savoy", "541, 542?"),
            self.make_result("Savoy", "541, (E) UNKNOWN542"),
        ]

        expected = [
            parse_catalog_comma(
                result,
                self.patterns,
            )
            for result in inputs
        ]

        self.assertEqual(
            parse_catalog_commas(
                inputs,
                self.patterns,
            ),
            expected,
        )

    def test_invalid_result_does_not_affect_valid_result(self):
        valid = self.make_result(
            "Savoy",
            "541, 542",
        )

        invalid = self.make_result(
            "Savoy",
            "541?, UNKNOWN542",
        )

        expected = parse_catalog_comma(
            valid,
            self.patterns,
        )

        results = parse_catalog_commas(
            [invalid, valid],
            self.patterns,
        )

        self.assert_rejected(results[0])
        self.assertEqual(
            results[1],
            expected,
        )

    def test_validation_findings_are_independent(self):
        first = self.parse(
            "Savoy",
            "541, UNKNOWN542",
        )

        second = self.parse(
            "Savoy",
            "541, UNKNOWN542",
        )

        snapshot = deepcopy(second)

        first["comma_component_errors"][0][
            "catalog_validation"
        ]["findings"].clear()

        self.assertEqual(
            second,
            snapshot,
        )

    def test_integration_is_deterministic(self):
        first = self.parse(
            "Savoy",
            "541?, 542, (E) UNKNOWN543",
        )

        second = self.parse(
            "Savoy",
            "541?, 542, (E) UNKNOWN543",
        )

        self.assertEqual(first, second)

    def test_successful_integration_is_idempotent(self):
        result = self.parse(
            "Savoy",
            "541, (E) 542",
        )

        self.assertEqual(
            parse_catalog_comma(
                result,
                self.patterns,
            ),
            result,
        )

    def test_failed_integration_is_idempotent(self):
        result = self.parse(
            "Savoy",
            "541, (E) UNKNOWN542",
        )

        self.assertEqual(
            parse_catalog_comma(
                result,
                self.patterns,
            ),
            result,
        )


    def test_empty_batch_is_preserved(self):
        self.assertEqual(
            parse_catalog_commas(
                [],
                self.patterns,
            ),
            [],
        )


class CatalogCommaTests(unittest.TestCase):

    MUTABLE_FIELDS = {
        "catalog_status",
        "catalog_numbers",
        "catalog_count",
        "catalog_parse_reason",
    }

    @classmethod
    def setUpClass(cls):
        _, labels = load_labels()

        cls.patterns = build_label_patterns(
            labels
        )

    def build_input(self, part_raw):
        part = {
            "source_id": "test-comma-session",
            "block_number": 1,
            "line_number": 1,
            "part_number": 1,
            "identifier_raw": part_raw,
            "part_raw": part_raw,
        }

        label_result = parse_label(
            part,
            self.patterns,
        )

        self.assertEqual(
            label_result["status"],
            "matched",
        )

        inspection = analyze_catalog_result(
            label_result
        )

        single = parse_single_catalog(
            inspection
        )

        return parse_catalog_qualifiers(
            [single]
        )[0]

    def parse_comma(self, part_raw):
        before = self.build_input(
            part_raw
        )

        snapshot = deepcopy(
            before
        )

        result = parse_catalog_comma(
            before,
            self.patterns,
        )

        self.assertEqual(
            before,
            snapshot,
        )

        self.assert_original_fields(
            snapshot,
            result,
        )

        self.assertEqual(
            result["catalog_count"],
            len(result["catalog_numbers"]),
        )

        return result

    def assert_original_fields(
        self,
        before,
        after,
    ):
        for key, value in before.items():
            if key in self.MUTABLE_FIELDS:
                continue

            self.assertIn(
                key,
                after,
            )

            self.assertEqual(
                after[key],
                value,
                f"Original field changed: {key}",
            )

    def assert_parsed(
        self,
        part_raw,
        expected_numbers,
        expected_regions=None,
        expected_annotations=None,
    ):
        result = self.parse_comma(
            part_raw
        )

        self.assertEqual(
            result["catalog_status"],
            "parsed_multiple",
        )

        self.assertIsNone(
            result["catalog_parse_reason"]
        )

        self.assertEqual(
            result["catalog_count"],
            len(expected_numbers),
        )

        self.assertEqual(
            [
                number["catalog_number_raw"]
                for number in result[
                    "catalog_numbers"
                ]
            ],
            expected_numbers,
        )

        self.assertEqual(
            result["comma_component_errors"],
            [],
        )

        if expected_regions is not None:
            self.assertEqual(
                [
                    number["region_raw"]
                    for number in result[
                        "catalog_numbers"
                    ]
                ],
                expected_regions,
            )

        if expected_annotations is not None:
            self.assertEqual(
                [
                    number["annotations_raw"]
                    for number in result[
                        "catalog_numbers"
                    ]
                ],
                expected_annotations,
            )

        return result

    def assert_rejected(self, part_raw):
        result = self.parse_comma(
            part_raw
        )

        self.assertEqual(
            result["catalog_status"],
            "review_required",
        )

        self.assertEqual(
            result["catalog_numbers"],
            [],
        )

        self.assertEqual(
            result["catalog_count"],
            0,
        )

        self.assertTrue(
            result["catalog_parse_reason"]
        )

        return result

    # ----------------------------------------
    # Normal catalog number parsing
    # ----------------------------------------

    def test_two_numeric_catalog_numbers(self):
        self.assert_parsed(
            "Savoy 541, 542",
            ["541", "542"],
        )




    def test_mixed_catalog_formats(self):
        self.assert_parsed(
            "Savoy 915, 45-600",
            ["915", "45-600"],
        )


    def test_leading_zero_preservation(self):
        self.assert_parsed(
            "Savoy 001, 002",
            ["001", "002"],
        )


    def test_catalog_number_with_letter_suffix(self):
        self.assert_parsed(
            "Mercury 11040, 11040x45",
            ["11040", "11040x45"],
        )



    # ----------------------------------------
    # Region and annotation handling
    # ----------------------------------------


    def test_region_is_not_inherited(self):
        self.assert_parsed(
            "Debut (D) DEP 32, 12DCD-4402-2",
            ["DEP 32", "12DCD-4402-2"],
            expected_regions=["D", None],
        )




    def test_annotation_is_not_inherited(self):
        self.assert_parsed(
            "Dial 1015 (alt. 1), 1016",
            ["1015", "1016"],
            expected_annotations=[
                ["alt. 1"],
                [],
            ],
        )


    # ----------------------------------------
    # Comma splitting
    # ----------------------------------------



    def test_split_preserves_parenthesized_comma(self):
        self.assertEqual(
            split_catalog_commas(
                "541 (a, b), 542"
            ),
            ["541 (a, b)", "542"],
        )



    # ----------------------------------------
    # Invalid catalog components
    # ----------------------------------------


    def test_lowercase_different_label_is_rejected(self):
        self.assert_rejected(
            "Savoy 541, dial 1015"
        )




    def test_empty_middle_component(self):
        self.assert_rejected(
            "Savoy 541,,542"
        )




    def test_component_without_digits(self):
        self.assert_rejected(
            "Savoy 541, ABC"
        )




    def test_slash_component_is_not_partially_accepted(self):
        self.assert_rejected(
            "Savoy 541, 542/543"
        )



    # ----------------------------------------
    # Catalog count regression
    # ----------------------------------------


    def test_catalog_count_matches_three_numbers(self):
        result = self.assert_parsed(
            "Savoy 541, 542, 543",
            ["541", "542", "543"],
        )

        self.assertEqual(
            result["catalog_count"],
            3,
        )



    # ----------------------------------------
    # Non-target result preservation
    # ----------------------------------------


    def test_qualified_catalog_is_unchanged(self):
        before = self.build_input(
            "Vogue (E) LDE 032"
        )

        snapshot = deepcopy(
            before
        )

        result = parse_catalog_comma(
            before,
            self.patterns,
        )

        self.assertEqual(
            result,
            snapshot,
        )




    # ----------------------------------------
    # Reproducibility and batch processing
    # ----------------------------------------

    def test_success_is_deterministic(self):
        first = self.parse_comma(
            "Savoy 541, 542"
        )

        second = self.parse_comma(
            "Savoy 541, 542"
        )

        self.assertEqual(
            first,
            second,
        )

    def test_failure_is_deterministic(self):
        first = self.parse_comma(
            "Savoy 541, Dial 1015"
        )

        second = self.parse_comma(
            "Savoy 541, Dial 1015"
        )

        self.assertEqual(
            first,
            second,
        )

    def test_success_is_idempotent(self):
        first = self.parse_comma(
            "Savoy 541, 542"
        )

        snapshot = deepcopy(
            first
        )

        second = parse_catalog_comma(
            first,
            self.patterns,
        )

        self.assertEqual(
            first,
            snapshot,
        )

        self.assertEqual(
            second,
            snapshot,
        )

    def test_failure_is_idempotent(self):
        first = self.parse_comma(
            "Savoy 541, Dial 1015"
        )

        snapshot = deepcopy(
            first
        )

        second = parse_catalog_comma(
            first,
            self.patterns,
        )

        self.assertEqual(
            first,
            snapshot,
        )

        self.assertEqual(
            second,
            snapshot,
        )

    def test_batch_processing_preserves_order(self):
        inputs = [
            self.build_input(
                "Savoy 541, 542"
            ),
            self.build_input(
                "Verve MGV-8001, VE-2-2501"
            ),
            self.build_input(
                "Vogue (E) LDE 032, (F) LD 038"
            ),
        ]

        snapshot = deepcopy(
            inputs
        )

        results = parse_catalog_commas(
            inputs,
            self.patterns,
        )

        self.assertEqual(
            len(results),
            len(inputs),
        )

        self.assertEqual(
            [
                result["part_raw"]
                for result in results
            ],
            [
                result["part_raw"]
                for result in inputs
            ],
        )

        self.assertEqual(
            inputs,
            snapshot,
        )

        for result in results:
            self.assertEqual(
                result["catalog_count"],
                len(result["catalog_numbers"]),
            )

    def test_invalid_result_does_not_affect_valid_result(self):
        inputs = [
            self.build_input(
                "Savoy 541, Dial 1015"
            ),
            self.build_input(
                "Savoy 541, 542"
            ),
        ]

        results = parse_catalog_commas(
            inputs,
            self.patterns,
        )

        self.assertEqual(
            results[0]["catalog_status"],
            "review_required",
        )

        self.assertEqual(
            results[0]["catalog_count"],
            0,
        )

        self.assertEqual(
            results[1]["catalog_status"],
            "parsed_multiple",
        )

        self.assertEqual(
            results[1]["catalog_count"],
            2,
        )

    def test_empty_batch(self):
        self.assertEqual(
            parse_catalog_commas(
                [],
                self.patterns,
            ),
            [],
        )


class CatalogNumberlessNormalTests(
    unittest.TestCase
):
    @classmethod
    def setUpClass(cls):
        _, labels = load_labels()

        cls.patterns = build_label_patterns(
            labels
        )

        cls.rules_path = (
            Path(__file__).resolve().parent
            / "fixtures"
            / "catalog_slash_rules_v1.json"
        )

        version, _, cls.rules = load_slash_rules(
            cls.rules_path
        )

        if version != 1:
            raise AssertionError(
                "Expected fixed slash rule dictionary version 1"
            )

    def build_input(
        self,
        part_raw,
        source_id="test-numberless-session",
        block_number=1,
        line_number=1,
        part_number=1,
    ):
        part = {
            "source_id": source_id,
            "block_number": block_number,
            "line_number": line_number,
            "part_number": part_number,
            "identifier_raw": part_raw,
            "part_raw": part_raw,
        }

        label_result = parse_label(
            part,
            self.patterns,
        )

        self.assertEqual(
            label_result["status"],
            "matched",
        )

        inspection = analyze_catalog_result(
            label_result
        )

        single = parse_single_catalog(
            inspection
        )

        qualified = parse_catalog_qualifiers(
            [single]
        )[0]

        comma = parse_catalog_comma(
            qualified,
            self.patterns,
        )

        return parse_catalog_slash(
            comma,
            self.rules,
        )

    def assert_original_fields(
        self,
        before,
        after,
    ):
        for key, value in before.items():
            if key in MUTABLE_FIELDS:
                continue

            self.assertIn(
                key,
                after,
            )

            self.assertEqual(
                after[key],
                value,
                msg=f"Original field changed: {key}",
            )

    def assert_numberless(
        self,
        part_raw,
        expected_label,
        expected_notation,
    ):
        before = self.build_input(
            part_raw
        )

        snapshot = deepcopy(before)

        self.assertTrue(
            is_numberless_target(before)
        )

        self.assertEqual(
            before["catalog_status"],
            "deferred",
        )

        self.assertEqual(
            before["catalog_parse_reason"],
            "Numberless identifier",
        )

        after = parse_catalog_numberless(
            before
        )

        self.assertEqual(
            before,
            snapshot,
        )

        self.assert_original_fields(
            before,
            after,
        )

        self.assertEqual(
            after["catalog_status"],
            "parsed_numberless",
        )

        self.assertEqual(
            after["label"],
            expected_label,
        )

        self.assertEqual(
            after["identifier_kind"],
            "numberless",
        )

        self.assertEqual(
            after["numberless_notation_raw"],
            expected_notation,
        )

        self.assertEqual(
            after["catalog_number_presence"],
            "explicitly_absent",
        )

        self.assertEqual(
            after["catalog_numbers"],
            [],
        )

        self.assertEqual(
            after["catalog_count"],
            0,
        )

        self.assertIsNone(
            after["catalog_parse_reason"]
        )

        self.assertEqual(
            after["part_raw"],
            part_raw,
        )

        self.assertEqual(
            get_identity(before),
            get_identity(after),
        )

        return before, after

    def assert_unchanged(
        self,
        part_raw,
        expected_status,
    ):
        before = self.build_input(
            part_raw
        )

        snapshot = deepcopy(before)

        self.assertEqual(
            before["catalog_status"],
            expected_status,
        )

        self.assertFalse(
            is_numberless_target(before)
        )

        after = parse_catalog_numberless(
            before
        )

        self.assertEqual(
            before,
            snapshot,
        )

        self.assertEqual(
            after,
            snapshot,
        )

        return before, after

    # Basic parsing: 6 tests

    def test_dial_no_number(self):
        self.assert_numberless(
            "Dial no number",
            "Dial",
            "no number",
        )




    def test_other_registered_label(self):
        self.assert_numberless(
            "Savoy no number",
            "Savoy",
            "no number",
        )


    # Notation variations: 5 tests



    def test_mixed_case_no_number(self):
        self.assert_numberless(
            "Dial No Number",
            "Dial",
            "No Number",
        )



    # Data structure: 5 tests


    def test_no_synthetic_catalog_numbers(self):
        _, after = self.assert_numberless(
            "Black Deuce unnumbered",
            "Black Deuce",
            "unnumbered",
        )

        self.assertEqual(
            after["catalog_numbers"],
            [],
        )




    # Non-target results: 6 tests

    def test_single_catalog_unchanged(self):
        self.assert_unchanged(
            "Savoy 541",
            "parsed_single",
        )




    def test_deferred_slash_catalog_unchanged(self):
        before, after = self.assert_unchanged(
            "Verve VSP/VSPS-23",
            "deferred",
        )

        self.assertEqual(
            after["catalog_parse_reason"],
            "Slash notation has partial evidence",
        )

        self.assertEqual(
            after["slash_catalog_candidates"],
            before["slash_catalog_candidates"],
        )


    # Reproducibility and batch processing: 6 tests

    def test_success_is_deterministic(self):
        before = self.build_input(
            "Dial no number"
        )

        snapshot = deepcopy(before)

        first = parse_catalog_numberless(
            before
        )

        second = parse_catalog_numberless(
            before
        )

        self.assertEqual(
            first,
            second,
        )

        self.assertEqual(
            before,
            snapshot,
        )

    def test_success_is_idempotent(self):
        before = self.build_input(
            "Black Deuce unnumbered"
        )

        first = parse_catalog_numberless(
            before
        )

        second = parse_catalog_numberless(
            first
        )

        self.assertEqual(
            first["catalog_status"],
            "parsed_numberless",
        )

        self.assertEqual(
            first,
            second,
        )

        self.assertFalse(
            is_numberless_target(first)
        )

    def test_empty_batch(self):
        self.assertEqual(
            parse_catalog_numberless_batch([]),
            [],
        )



    def test_batch_is_deterministic_and_idempotent(self):
        before = [
            self.build_input(
                "Dial no number",
                line_number=1,
            ),
            self.build_input(
                "Black Deuce unnumbered",
                line_number=2,
            ),
            self.build_input(
                "Mercury Jazz Scene",
                line_number=3,
            ),
            self.build_input(
                "Verve VSP/VSPS-23",
                line_number=4,
            ),
        ]

        snapshot = deepcopy(before)

        first = parse_catalog_numberless_batch(
            before
        )

        second = parse_catalog_numberless_batch(
            before
        )

        third = parse_catalog_numberless_batch(
            first
        )

        self.assertEqual(
            first,
            second,
        )

        self.assertEqual(
            first,
            third,
        )

        self.assertEqual(
            before,
            snapshot,
        )


class CatalogNumberlessInvalidTests(
    unittest.TestCase
):
    @classmethod
    def setUpClass(cls):
        _, labels = load_labels()

        cls.patterns = build_label_patterns(
            labels
        )

        _, _, cls.rules = load_slash_rules()

    def build_input(
        self,
        part_raw,
        source_id="test-numberless-invalid",
        block_number=1,
        line_number=1,
        part_number=1,
    ):
        part = {
            "source_id": source_id,
            "block_number": block_number,
            "line_number": line_number,
            "part_number": part_number,
            "identifier_raw": part_raw,
            "part_raw": part_raw,
        }

        label_result = parse_label(
            part,
            self.patterns,
        )

        inspection = analyze_catalog_result(
            label_result
        )

        single = parse_single_catalog(
            inspection
        )

        qualified = parse_catalog_qualifiers(
            [single]
        )[0]

        comma = parse_catalog_comma(
            qualified,
            self.patterns,
        )

        return parse_catalog_slash(
            comma,
            self.rules,
        )

    def build_valid_target(self):
        before = self.build_input(
            "Dial no number"
        )

        self.assertTrue(
            is_numberless_target(before)
        )

        self.assertEqual(
            before["catalog_status"],
            "deferred",
        )

        self.assertEqual(
            before["catalog_parse_reason"],
            "Numberless identifier",
        )

        return before

    def assert_original_fields(
        self,
        before,
        after,
    ):
        for key, value in before.items():
            if key in MUTABLE_FIELDS:
                continue

            self.assertIn(
                key,
                after,
            )

            self.assertEqual(
                after[key],
                value,
                msg=f"Original field changed: {key}",
            )

    def assert_not_numberless(self, result):
        self.assertNotEqual(
            result["catalog_status"],
            "parsed_numberless",
        )

        self.assertNotEqual(
            result.get("identifier_kind"),
            "numberless",
        )

        self.assertNotEqual(
            result.get("catalog_number_presence"),
            "explicitly_absent",
        )

        self.assertNotIn(
            "numberless_notation_raw",
            result,
        )

    def assert_no_accepted_numbers(self, result):
        self.assertEqual(
            result["catalog_numbers"],
            [],
        )

        self.assertEqual(
            result["catalog_count"],
            0,
        )

    def assert_pipeline_rejected(
        self,
        part_raw,
    ):
        before = self.build_input(
            part_raw
        )

        snapshot = deepcopy(before)

        after = parse_catalog_numberless(
            before
        )

        self.assertEqual(
            before,
            snapshot,
        )

        self.assert_not_numberless(
            after
        )

        self.assert_original_fields(
            before,
            after,
        )

        self.assertEqual(
            get_identity(before),
            get_identity(after),
        )

        self.assertEqual(
            after["part_raw"],
            part_raw,
        )

        if not is_numberless_target(before):
            self.assertEqual(
                after,
                snapshot,
            )

        else:
            self.assertEqual(
                after["catalog_status"],
                "review_required",
            )

            self.assert_no_accepted_numbers(
                after
            )

            self.assertTrue(
                after["catalog_parse_reason"]
            )

        return before, after

    def assert_invalid_target(
        self,
        changes,
    ):
        before = self.build_valid_target()

        before.update(
            deepcopy(changes)
        )

        self.assertTrue(
            is_numberless_target(before)
        )

        snapshot = deepcopy(before)

        after = parse_catalog_numberless(
            before
        )

        self.assertEqual(
            before,
            snapshot,
        )

        self.assertEqual(
            after["catalog_status"],
            "review_required",
        )

        self.assert_not_numberless(
            after
        )

        self.assert_no_accepted_numbers(
            after
        )

        self.assertTrue(
            after["catalog_parse_reason"]
        )

        self.assert_original_fields(
            before,
            after,
        )

        self.assertEqual(
            get_identity(before),
            get_identity(after),
        )

        return before, after

    # Unsupported or uncertain notation: 8 tests

    def test_plural_no_numbers(self):
        self.assert_pipeline_rejected(
            "Dial no numbers"
        )




    def test_unknown_abbreviation(self):
        self.assert_pipeline_rejected(
            "Dial N/N"
        )




    # Qualifiers and compound notation: 8 tests

    def test_region_before_no_number(self):
        self.assert_pipeline_rejected(
            "Dial (E) no number"
        )




    def test_unbalanced_parentheses(self):
        self.assert_pipeline_rejected(
            "Dial no number ("
        )




    # Unregistered label: 1 test

    def test_unregistered_label(self):
        before, after = (
            self.assert_pipeline_rejected(
                "Unknown Label no number"
            )
        )

        self.assertNotEqual(
            before["status"],
            "matched",
        )

        self.assert_not_numberless(
            after
        )

        self.assert_no_accepted_numbers(
            after
        )

    # Inconsistent internal data: 13 tests




    def test_empty_label(self):
        self.assert_invalid_target({
            "label": "",
        })




    def test_unexpected_unknown_token(self):
        self.assert_invalid_target({
            "unknown_tokens": ["XYZ"],
        })




    def test_unregistered_numberless_notation(self):
        self.assert_invalid_target({
            "remainder_raw": "no numbers",
            "identifier_body_candidate": (
                "no numbers"
            ),
        })


    # Reproducibility and isolation: 4 tests

    def test_failure_is_deterministic(self):
        before = self.build_valid_target()

        before["region_tokens"] = ["E"]

        snapshot = deepcopy(before)

        first = parse_catalog_numberless(
            before
        )

        second = parse_catalog_numberless(
            before
        )

        self.assertEqual(
            first["catalog_status"],
            "review_required",
        )

        self.assertEqual(
            first,
            second,
        )

        self.assertEqual(
            before,
            snapshot,
        )

        self.assert_no_accepted_numbers(
            first
        )

    def test_failure_is_idempotent(self):
        before = self.build_valid_target()

        before["annotation_tokens"] = [
            "alt. 1",
        ]

        first = parse_catalog_numberless(
            before
        )

        second = parse_catalog_numberless(
            first
        )

        self.assertEqual(
            first["catalog_status"],
            "review_required",
        )

        self.assertEqual(
            first,
            second,
        )

        self.assertFalse(
            is_numberless_target(first)
        )

        self.assert_no_accepted_numbers(
            second
        )

    def test_invalid_result_does_not_affect_valid_result(self):
        invalid = self.build_input(
            "Dial no number",
            line_number=1,
        )

        invalid["region_tokens"] = ["E"]

        valid = self.build_input(
            "Black Deuce unnumbered",
            line_number=2,
        )

        before = [
            invalid,
            valid,
        ]

        snapshot = deepcopy(before)

        after = parse_catalog_numberless_batch(
            before
        )

        self.assertEqual(
            len(after),
            2,
        )

        self.assertEqual(
            after[0]["catalog_status"],
            "review_required",
        )

        self.assertEqual(
            after[1]["catalog_status"],
            "parsed_numberless",
        )

        self.assertEqual(
            after[1]["catalog_number_presence"],
            "explicitly_absent",
        )

        self.assert_no_accepted_numbers(
            after[0]
        )

        self.assert_no_accepted_numbers(
            after[1]
        )

        self.assertEqual(
            [
                get_identity(result)
                for result in before
            ],
            [
                get_identity(result)
                for result in after
            ],
        )

        self.assertEqual(
            before,
            snapshot,
        )

    def test_invalid_result_does_not_affect_non_target(self):
        invalid = self.build_input(
            "Dial no number",
            line_number=1,
        )

        invalid["unknown_tokens"] = [
            "XYZ",
        ]

        numbered = self.build_input(
            "Savoy 541",
            line_number=2,
        )

        title_reference = self.build_input(
            "Mercury Jazz Scene",
            line_number=3,
        )

        deferred_slash = self.build_input(
            "Verve VSP/VSPS-23",
            line_number=4,
        )

        before = [
            invalid,
            numbered,
            title_reference,
            deferred_slash,
        ]

        snapshot = deepcopy(before)

        after = parse_catalog_numberless_batch(
            before
        )

        self.assertEqual(
            len(after),
            len(before),
        )

        self.assertEqual(
            after[0]["catalog_status"],
            "review_required",
        )

        self.assertEqual(
            after[1:],
            snapshot[1:],
        )

        self.assertEqual(
            before,
            snapshot,
        )

        self.assert_no_accepted_numbers(
            after[0]
        )


class CatalogSlashRuleTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.fixture_path = (
            Path(__file__).resolve().parent
            / "fixtures"
            / "catalog_slash_rules_v1.json"
        )

        cls.original_bytes = (
            cls.fixture_path.read_bytes()
        )

        cls.production_bytes = (
            RULES_PATH.read_bytes()
        )

        cls.original_data = json.loads(
            cls.original_bytes.decode("utf-8")
        )

        if cls.original_data["version"] != 1:
            raise AssertionError(
                "Expected fixed slash rule dictionary version 1"
            )

        _, labels = load_labels()

        cls.patterns = build_label_patterns(
            labels
        )

    def setUp(self):
        self.data = deepcopy(
            self.original_data
        )

        self.temp_directory = (
            tempfile.TemporaryDirectory()
        )

        self.addCleanup(
            self.temp_directory.cleanup
        )

        self.addCleanup(
            self.assert_original_dictionary_unchanged
        )

        self.temp_path = (
            Path(self.temp_directory.name)
            / "catalog_slash_rules.json"
        )

    def assert_original_dictionary_unchanged(self):
        self.assertEqual(
            self.fixture_path.read_bytes(),
            self.original_bytes,
            "Fixed test dictionary was modified",
        )

        self.assertEqual(
            RULES_PATH.read_bytes(),
            self.production_bytes,
            "Production dictionary was modified",
        )

    def write_dictionary(self):
        self.temp_path.write_text(
            json.dumps(
                self.data,
                ensure_ascii=False,
                indent=2,
            ) + "\n",
            encoding="utf-8",
        )

    def load_dictionary(self):
        self.write_dictionary()

        return load_slash_rules(
            self.temp_path
        )

    def assert_dictionary_rejected(self):
        self.write_dictionary()

        with self.assertRaises(ValueError):
            load_slash_rules(
                self.temp_path
            )

    def get_rule(self, rule_id):
        matches = [
            rule
            for rule in self.data["rules"]
            if rule["rule_id"] == rule_id
        ]

        self.assertEqual(
            len(matches),
            1,
        )

        return matches[0]

    def get_variant_rule(self):
        return self.get_rule(
            "slash-verve-v-v6-8409"
        )

    def get_multi_disc_rule(self):
        return self.get_rule(
            "slash-jazz-up-jutb-3001-3003"
        )

    def build_input(self, part_raw):
        part = {
            "source_id": "test-rule-session",
            "block_number": 1,
            "line_number": 1,
            "part_number": 1,
            "identifier_raw": part_raw,
            "part_raw": part_raw,
        }

        labeled = parse_label(
            part,
            self.patterns,
        )

        self.assertEqual(
            labeled["status"],
            "matched",
        )

        inspected = analyze_catalog_result(
            labeled
        )

        single = parse_single_catalog(
            inspected
        )

        qualified = parse_catalog_qualifiers(
            [single]
        )[0]

        return parse_catalog_comma(
            qualified,
            self.patterns,
        )

    def assert_no_accepted_numbers(self, result):
        self.assertIn(
            result["catalog_status"],
            {
                "deferred",
                "review_required",
            },
        )

        self.assertEqual(
            result["catalog_numbers"],
            [],
        )

        self.assertEqual(
            result["catalog_count"],
            0,
        )

        self.assertTrue(
            result["catalog_parse_reason"]
        )

        self.assertFalse(
            result.get(
                "slash_semantics_verified",
                False,
            )
        )

        self.assertFalse(
            result.get(
                "slash_identifier_assignment_verified",
                False,
            )
        )

    def assert_candidate_mismatch(
        self,
        part_raw,
    ):
        _, _, rules = self.load_dictionary()

        before = self.build_input(
            part_raw
        )

        snapshot = deepcopy(before)
        rules_snapshot = deepcopy(rules)

        after = parse_catalog_slash(
            before,
            rules,
        )

        self.assertEqual(
            before,
            snapshot,
        )

        self.assertEqual(
            rules,
            rules_snapshot,
        )

        self.assert_no_accepted_numbers(
            after
        )

        self.assertEqual(
            after["catalog_status"],
            "review_required",
        )

        self.assertEqual(
            after["slash_rule_status"],
            "rule_candidate_mismatch",
        )

        self.assertEqual(
            after["part_raw"],
            part_raw,
        )

        self.assertEqual(
            after["identifier_raw"],
            part_raw,
        )

        return after

    # ----------------------------------------
    # Valid dictionary loading
    # ----------------------------------------

    def test_valid_dictionary_copy(self):
        version, sources, rules = (
            self.load_dictionary()
        )

        self.assertEqual(
            version,
            1,
        )

        self.assertEqual(
            len(sources),
            13,
        )

        self.assertEqual(
            len(rules),
            9,
        )

        original = load_slash_rules(
            self.fixture_path
        )

        self.assertEqual(
            (version, sources, rules),
            original,
        )

    def test_dictionary_loading_is_deterministic(self):
        first = self.load_dictionary()

        second = self.load_dictionary()

        self.assertEqual(
            first,
            second,
        )

    # ----------------------------------------
    # File-level failures
    # ----------------------------------------



    def test_invalid_json_syntax(self):
        self.temp_path.write_text(
            '{"version": 1, "rules": [',
            encoding="utf-8",
        )

        with self.assertRaises(
            json.JSONDecodeError
        ):
            load_slash_rules(
                self.temp_path
            )


    # ----------------------------------------
    # Dictionary-level failures
    # ----------------------------------------



    def test_invalid_sources_type(self):
        self.data["sources"] = []

        self.assert_dictionary_rejected()




    def test_duplicate_rule_key(self):
        duplicate = deepcopy(
            self.data["rules"][0]
        )

        duplicate["rule_id"] = (
            "test-duplicate-rule-key"
        )

        self.data["rules"].append(
            duplicate
        )

        self.assert_dictionary_rejected()

    # ----------------------------------------
    # Source validation
    # ----------------------------------------




    def test_unknown_source_id(self):
        rule = self.get_variant_rule()

        rule["source_ids"] = [
            "nonexistent-test-source"
        ]

        self.assert_dictionary_rejected()



    # ----------------------------------------
    # Rule field validation
    # ----------------------------------------


    def test_empty_label(self):
        rule = self.get_variant_rule()

        rule["label"] = ""

        self.assert_dictionary_rejected()




    def test_unclassified_slash_type(self):
        rule = self.get_variant_rule()

        rule["slash_type"] = (
            "unclassified_slash"
        )

        self.assert_dictionary_rejected()




    def test_supported_candidate_relationship(self):
        rule = self.get_variant_rule()

        rule["release_relationship"] = (
            "release_variants_candidate"
        )

        self.assert_dictionary_rejected()


    # ----------------------------------------
    # Catalog candidate validation
    # ----------------------------------------



    def test_duplicate_catalog_candidates(self):
        rule = self.get_variant_rule()

        rule["catalog_number_candidates"] = [
            "V-8409",
            "V-8409",
        ]

        self.assert_dictionary_rejected()




    def test_too_many_catalog_candidates(self):
        rule = self.get_variant_rule()

        rule["catalog_number_candidates"] = [
            f"V-{number}"
            for number in range(1, 102)
        ]

        self.assert_dictionary_rejected()

    # ----------------------------------------
    # Physical media validation
    # ----------------------------------------




    def test_fractional_physical_media_count(self):
        rule = self.get_multi_disc_rule()

        rule["physical_media_count"] = 2.5

        self.assert_dictionary_rejected()



    # ----------------------------------------
    # Semantic mismatch validation
    # ----------------------------------------


    def test_reversed_catalog_candidates(self):
        rule = self.get_variant_rule()

        rule["catalog_number_candidates"] = [
            "V6-8409",
            "V-8409",
        ]

        self.assert_candidate_mismatch(
            "Verve V/V6-8409"
        )




    def test_incompatible_interpretation(self):
        rule = self.get_variant_rule()

        rule["interpretation"] = (
            "numbered_range"
        )

        self.assert_candidate_mismatch(
            "Verve V/V6-8409"
        )

    # ----------------------------------------
    # Rule removal and evidence changes
    # ----------------------------------------



    def test_modified_rule_does_not_affect_other_rule(self):
        rule = self.get_variant_rule()

        rule["catalog_number_candidates"] = [
            "V-8409",
            "V6-9999",
        ]

        _, _, rules = self.load_dictionary()

        invalid = self.build_input(
            "Verve V/V6-8409"
        )

        valid = self.build_input(
            "Spotlite (E) LP 124/125"
        )

        invalid_result = parse_catalog_slash(
            invalid,
            rules,
        )

        valid_result = parse_catalog_slash(
            valid,
            rules,
        )

        self.assert_no_accepted_numbers(
            invalid_result
        )

        self.assertEqual(
            valid_result["catalog_status"],
            "parsed_slash",
        )

        self.assertEqual(
            valid_result["catalog_count"],
            2,
        )

        self.assertEqual(
            valid_result["catalog_numbers"],
            [
                {
                    "catalog_number_raw": "LP 124",
                    "region_raw": "E",
                    "annotations_raw": [],
                },
                {
                    "catalog_number_raw": "LP 125",
                    "region_raw": "E",
                    "annotations_raw": [],
                },
            ],
        )


class CatalogSlashNormalTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        _, labels = load_labels()

        cls.patterns = build_label_patterns(
            labels
        )

        cls.rules_path = (
            Path(__file__).resolve().parent
            / "fixtures"
            / "catalog_slash_rules_v1.json"
        )

        (
            cls.version,
            cls.sources,
            cls.rules,
        ) = load_slash_rules(
            cls.rules_path
        )

        if cls.version != 1:
            raise AssertionError(
                "Expected fixed slash rule dictionary version 1"
            )

    def build_input(self, part_raw):
        part = {
            "source_id": "test-session",
            "block_number": 1,
            "line_number": 1,
            "part_number": 1,
            "identifier_raw": part_raw,
            "part_raw": part_raw,
        }

        labeled = parse_label(
            part,
            self.patterns,
        )

        self.assertEqual(
            labeled["status"],
            "matched",
        )

        inspected = analyze_catalog_result(
            labeled
        )

        single = parse_single_catalog(
            inspected
        )

        qualified = parse_catalog_qualifiers(
            [single]
        )[0]

        return parse_catalog_comma(
            qualified,
            self.patterns,
        )

    def parse_slash(self, part_raw):
        before = self.build_input(
            part_raw
        )

        self.assertEqual(
            before["catalog_status"],
            "deferred",
        )

        self.assertEqual(
            before["catalog_parse_reason"],
            "Slash notation",
        )

        snapshot = deepcopy(before)

        after = parse_catalog_slash(
            before,
            self.rules,
        )

        self.assertEqual(
            before,
            snapshot,
            "Input result was modified",
        )

        return before, after

    def assert_supported(
        self,
        part_raw,
        expected_numbers,
        expected_region,
        expected_interpretation,
        expected_relationship,
        expected_media_count,
        expected_media_format,
        expected_rule_id,
    ):
        before, after = self.parse_slash(
            part_raw
        )

        self.assertEqual(
            after["catalog_status"],
            "parsed_slash",
        )

        self.assertEqual(
            after["slash_rule_status"],
            "applied",
        )

        self.assertEqual(
            after["slash_rule_id"],
            expected_rule_id,
        )

        self.assertEqual(
            after["slash_evidence_status"],
            "supported",
        )

        self.assertEqual(
            after["slash_interpretation"],
            expected_interpretation,
        )

        self.assertEqual(
            after["slash_release_relationship"],
            expected_relationship,
        )

        self.assertEqual(
            after["slash_catalog_candidates"],
            expected_numbers,
        )

        self.assertEqual(
            after["catalog_count"],
            len(expected_numbers),
        )

        self.assertEqual(
            after["catalog_numbers"],
            [
                {
                    "catalog_number_raw": number,
                    "region_raw": expected_region,
                    "annotations_raw": [],
                }
                for number in expected_numbers
            ],
        )

        self.assertEqual(
            after["slash_physical_media_count"],
            expected_media_count,
        )

        self.assertEqual(
            after["slash_media_format"],
            expected_media_format,
        )

        self.assertIsNone(
            after["catalog_parse_reason"]
        )

        self.assertIs(
            after["slash_semantics_verified"],
            True,
        )

        self.assertIs(
            after[
                "slash_identifier_assignment_verified"
            ],
            False,
        )

        self.assertTrue(
            after["slash_source_ids"]
        )

        self.assertTrue(
            after["slash_notes"]
        )

        for source_id in after["slash_source_ids"]:
            self.assertIn(
                source_id,
                self.sources,
            )

        self.assert_original_fields(
            before,
            after,
        )

        return after

    def assert_candidate_only(
        self,
        part_raw,
        expected_numbers,
        expected_evidence,
        expected_rule_id,
    ):
        before, after = self.parse_slash(
            part_raw
        )

        self.assertEqual(
            after["catalog_status"],
            "deferred",
        )

        self.assertEqual(
            after["slash_rule_status"],
            "candidate_only",
        )

        self.assertEqual(
            after["slash_rule_id"],
            expected_rule_id,
        )

        self.assertEqual(
            after["slash_evidence_status"],
            expected_evidence,
        )

        self.assertEqual(
            after["slash_interpretation"],
            "alternative_prefixes",
        )

        self.assertEqual(
            after["slash_release_relationship"],
            "release_variants_candidate",
        )

        self.assertEqual(
            after["slash_catalog_candidates"],
            expected_numbers,
        )

        self.assertEqual(
            after["catalog_numbers"],
            [],
        )

        self.assertEqual(
            after["catalog_count"],
            0,
        )

        self.assertEqual(
            after["catalog_parse_reason"],
            "Slash notation has partial evidence",
        )

        self.assertIsNone(
            after["slash_physical_media_count"]
        )

        self.assertEqual(
            after["slash_media_format"],
            "LP",
        )

        self.assertIs(
            after["slash_semantics_verified"],
            False,
        )

        self.assertIs(
            after[
                "slash_identifier_assignment_verified"
            ],
            False,
        )

        self.assertTrue(
            after["slash_source_ids"]
        )

        self.assertTrue(
            after["slash_notes"]
        )

        for source_id in after["slash_source_ids"]:
            self.assertIn(
                source_id,
                self.sources,
            )

        self.assert_original_fields(
            before,
            after,
        )

        return after

    def assert_original_fields(
        self,
        before,
        after,
    ):
        mutable_fields = {
            "catalog_status",
            "catalog_numbers",
            "catalog_count",
            "catalog_parse_reason",
        }

        for key, value in before.items():
            if key in mutable_fields:
                continue

            self.assertIn(
                key,
                after,
            )

            self.assertEqual(
                after[key],
                value,
                f"Original field changed: {key}",
            )

    def test_jazz_up_abbreviated_sequence(self):
        self.assert_supported(
            part_raw="Jazz Up (It) JUTB 3001/02/03",
            expected_numbers=[
                "JUTB 3001",
                "JUTB 3002",
                "JUTB 3003",
            ],
            expected_region="It",
            expected_interpretation=(
                "abbreviated_number_list"
            ),
            expected_relationship="multi_disc_set",
            expected_media_count=3,
            expected_media_format="CD",
            expected_rule_id=(
                "slash-jazz-up-jutb-3001-3003"
            ),
        )




    def test_verve_vsp_19_partial_evidence(self):
        self.assert_candidate_only(
            part_raw="Verve VSP/VSPS-19",
            expected_numbers=[
                "VSP-19",
                "VSPS-19",
            ],
            expected_evidence="partial",
            expected_rule_id=(
                "slash-verve-vsp-vsps-19"
            ),
        )

    def test_verve_vsp_23_partial_evidence(self):
        self.assert_candidate_only(
            part_raw="Verve VSP/VSPS-23",
            expected_numbers=[
                "VSP-23",
                "VSPS-23",
            ],
            expected_evidence="partial",
            expected_rule_id=(
                "slash-verve-vsp-vsps-23"
            ),
        )

    def test_verve_vsp_38_partial_evidence(self):
        self.assert_candidate_only(
            part_raw="Verve VSP/VSPS-38",
            expected_numbers=[
                "VSP-38",
                "VSPS-38",
            ],
            expected_evidence="partial",
            expected_rule_id=(
                "slash-verve-vsp-vsps-38"
            ),
        )


    def test_verve_vsp_43_series_evidence(self):
        self.assert_candidate_only(
            part_raw="Verve VSP/VSPS-43",
            expected_numbers=[
                "VSP-43",
                "VSPS-43",
            ],
            expected_evidence="series_supported",
            expected_rule_id=(
                "slash-verve-vsp-vsps-43"
            ),
        )




    def test_qualified_catalog_unchanged(self):
        before = self.build_input(
            "Spotlite (E) LP 124"
        )

        self.assertEqual(
            before["catalog_status"],
            "parsed_qualified",
        )

        snapshot = deepcopy(before)

        after = parse_catalog_slash(
            before,
            self.rules,
        )

        self.assertEqual(
            before,
            snapshot,
        )

        self.assertEqual(
            after,
            snapshot,
        )




    def test_batch_processing_preserves_order(self):
        raw_parts = [
            "Savoy 541",
            "Jazz Up (It) JUTB 3001/02/03",
            "Spotlite (E) LP 124",
            "Verve VSP/VSPS-23",
            "Verve 602468047346, 602468047353",
            "Verve (J) J00J 29001/10",
            "Dial no number",
            "Mercury Jazz Scene",
        ]

        before = [
            self.build_input(part_raw)
            for part_raw in raw_parts
        ]

        for number, result in enumerate(
            before,
            1,
        ):
            result["part_number"] = number

        snapshot = deepcopy(before)

        after = parse_catalog_slashes(
            before,
            self.rules,
        )

        self.assertEqual(
            before,
            snapshot,
        )

        self.assertEqual(
            len(after),
            len(before),
        )

        self.assertEqual(
            [
                result["part_raw"]
                for result in after
            ],
            raw_parts,
        )

        self.assertEqual(
            [
                result["part_number"]
                for result in after
            ],
            list(range(1, 9)),
        )

        self.assertEqual(
            [
                result["catalog_status"]
                for result in after
            ],
            [
                "parsed_single",
                "parsed_slash",
                "parsed_qualified",
                "deferred",
                "parsed_multiple",
                "parsed_slash",
                "deferred",
                "deferred",
            ],
        )

    def test_repeated_parsing_is_deterministic(self):
        before = self.build_input(
            "Verve (J) J00J 29001/10"
        )

        first = parse_catalog_slash(
            deepcopy(before),
            self.rules,
        )

        second = parse_catalog_slash(
            deepcopy(before),
            self.rules,
        )

        self.assertEqual(
            first,
            second,
        )

    def test_applied_result_is_idempotent(self):
        _, first = self.parse_slash(
            "Jazz Up (It) JUTB 3001/02/03"
        )

        snapshot = deepcopy(first)

        second = parse_catalog_slash(
            first,
            self.rules,
        )

        self.assertEqual(
            first,
            snapshot,
        )

        self.assertEqual(
            second,
            snapshot,
        )

    def test_candidate_result_is_idempotent(self):
        _, first = self.parse_slash(
            "Verve VSP/VSPS-23"
        )

        snapshot = deepcopy(first)

        second = parse_catalog_slash(
            first,
            self.rules,
        )

        self.assertEqual(
            first,
            snapshot,
        )

        self.assertEqual(
            second,
            snapshot,
        )


class CatalogSlashInvalidTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        _, labels = load_labels()

        cls.patterns = build_label_patterns(
            labels
        )

        (
            cls.version,
            cls.sources,
            cls.rules,
        ) = load_slash_rules()

    def build_input(self, part_raw):
        part = {
            "source_id": "test-invalid-session",
            "block_number": 1,
            "line_number": 1,
            "part_number": 1,
            "identifier_raw": part_raw,
            "part_raw": part_raw,
        }

        labeled = parse_label(
            part,
            self.patterns,
        )

        self.assertEqual(
            labeled["status"],
            "matched",
        )

        inspected = analyze_catalog_result(
            labeled
        )

        single = parse_single_catalog(
            inspected
        )

        qualified = parse_catalog_qualifiers(
            [single]
        )[0]

        return parse_catalog_comma(
            qualified,
            self.patterns,
        )

    def assert_original_fields(
        self,
        before,
        after,
    ):
        mutable_fields = {
            "catalog_status",
            "catalog_numbers",
            "catalog_count",
            "catalog_parse_reason",
        }

        for key, value in before.items():
            if key in mutable_fields:
                continue

            self.assertIn(
                key,
                after,
            )

            self.assertEqual(
                after[key],
                value,
                f"Original field changed: {key}",
            )

    def assert_no_accepted_numbers(self, result):
        self.assertIn(
            result["catalog_status"],
            {
                "deferred",
                "review_required",
            },
        )

        self.assertEqual(
            result["catalog_numbers"],
            [],
        )

        self.assertEqual(
            result["catalog_count"],
            0,
        )

        self.assertTrue(
            result["catalog_parse_reason"]
        )

        self.assertFalse(
            result.get(
                "slash_semantics_verified",
                False,
            )
        )

        self.assertFalse(
            result.get(
                "slash_identifier_assignment_verified",
                False,
            )
        )

    def assert_rejected(
        self,
        part_raw,
        expected_rule_status=None,
        expected_slash_type=None,
    ):
        before = self.build_input(
            part_raw
        )

        snapshot = deepcopy(before)
        rules_snapshot = deepcopy(self.rules)

        after = parse_catalog_slash(
            before,
            self.rules,
        )

        self.assertEqual(
            before,
            snapshot,
            "Input result was modified",
        )

        self.assertEqual(
            self.rules,
            rules_snapshot,
            "Rule dictionary was modified",
        )

        self.assert_no_accepted_numbers(
            after
        )

        self.assert_original_fields(
            before,
            after,
        )

        self.assertEqual(
            after.get(
                "slash_catalog_candidates",
                [],
            ),
            [],
        )

        self.assertIsNone(
            after.get("slash_rule_id")
        )

        self.assertIsNone(
            after.get("slash_evidence_status")
        )

        self.assertEqual(
            after.get("slash_source_ids", []),
            [],
        )

        if expected_rule_status is not None:
            self.assertEqual(
                after.get("slash_rule_status"),
                expected_rule_status,
            )

        if expected_slash_type is not None:
            self.assertEqual(
                after.get("slash_type"),
                expected_slash_type,
            )

        return before, after

    # ----------------------------------------
    # Unknown identifiers
    # ----------------------------------------

    def test_unknown_shared_suffix(self):
        self.assert_rejected(
            "Verve V/V6-9999",
            expected_rule_status="unmatched",
            expected_slash_type=(
                "shared_suffix_prefixes"
            ),
        )




    def test_unknown_vsp_variant(self):
        self.assert_rejected(
            "Verve VSP/VSPS-999",
            expected_rule_status="unmatched",
            expected_slash_type=(
                "shared_suffix_prefixes"
            ),
        )

    # ----------------------------------------
    # Rule key mismatches
    # ----------------------------------------




    def test_unexpected_region(self):
        self.assert_rejected(
            "Verve (US) V/V6-8409",
            expected_rule_status="unmatched",
        )




    # ----------------------------------------
    # Invalid or unsupported structures
    # ----------------------------------------

    def test_double_slash(self):
        self.assert_rejected(
            "Savoy 541//542",
            expected_rule_status=(
                "unsupported_structure"
            ),
            expected_slash_type=(
                "unclassified_slash"
            ),
        )




    def test_mixed_numeric_and_alphabetic(self):
        self.assert_rejected(
            "Savoy 541/ABC",
            expected_rule_status=(
                "unsupported_structure"
            ),
            expected_slash_type=(
                "unclassified_slash"
            ),
        )




    # ----------------------------------------
    # Unsupported qualifiers
    # ----------------------------------------

    def test_annotation_on_known_identifier(self):
        self.assert_rejected(
            "Verve V/V6-8409 (alt.)",
            expected_rule_status=(
                "unsupported_qualifiers"
            ),
        )




    def test_unbalanced_parentheses(self):
        before, after = self.assert_rejected(
            "Verve (J J00J 29001/10"
        )

        self.assertEqual(
            before["catalog_status"],
            "review_required",
        )

        self.assertEqual(
            after,
            before,
        )


    # ----------------------------------------
    # Raw notation preservation
    # ----------------------------------------


    # ----------------------------------------
    # Safety and reproducibility
    # ----------------------------------------


    def test_unknown_result_is_deterministic(self):
        before = self.build_input(
            "Verve V/V6-9999"
        )

        first = parse_catalog_slash(
            deepcopy(before),
            self.rules,
        )

        second = parse_catalog_slash(
            deepcopy(before),
            self.rules,
        )

        self.assertEqual(
            first,
            second,
        )

        self.assert_no_accepted_numbers(
            first
        )

    def test_unknown_result_is_idempotent(self):
        _, first = self.assert_rejected(
            "Verve V/V6-9999"
        )

        snapshot = deepcopy(first)

        second = parse_catalog_slash(
            first,
            self.rules,
        )

        self.assertEqual(
            first,
            snapshot,
        )

        self.assertEqual(
            second,
            snapshot,
        )

    def test_invalid_result_does_not_affect_valid_result(self):
        invalid = self.build_input(
            "Savoy 541//542"
        )

        valid = self.build_input(
            "Verve V/V6-8409"
        )

        invalid["part_number"] = 1
        valid["part_number"] = 2

        before = [
            invalid,
            valid,
        ]

        snapshot = deepcopy(before)
        rules_snapshot = deepcopy(self.rules)

        after = parse_catalog_slashes(
            before,
            self.rules,
        )

        self.assertEqual(
            before,
            snapshot,
        )

        self.assertEqual(
            self.rules,
            rules_snapshot,
        )

        self.assertEqual(
            len(after),
            2,
        )

        self.assert_no_accepted_numbers(
            after[0]
        )

        self.assertEqual(
            after[1]["catalog_status"],
            "parsed_slash",
        )

        self.assertEqual(
            [
                number["catalog_number_raw"]
                for number in after[1]["catalog_numbers"]
            ],
            [
                "V-8409",
                "V6-8409",
            ],
        )

        self.assertEqual(
            [
                result["part_number"]
                for result in after
            ],
            [1, 2],
        )

    def test_empty_batch(self):
        self.assertEqual(
            parse_catalog_slashes(
                [],
                self.rules,
            ),
            [],
        )


class CatalogSpecialIntegrationTests(
    unittest.TestCase
):
    @classmethod
    def setUpClass(cls):
        _, labels = load_labels()

        cls.patterns = build_label_patterns(
            labels
        )

        cls.rules_path = (
            Path(__file__).resolve().parent
            / "fixtures"
            / "catalog_slash_rules_v1.json"
        )

        version, _, cls.rules = load_slash_rules(
            cls.rules_path
        )

        if version != 1:
            raise AssertionError(
                "Expected fixed slash rule dictionary version 1"
            )

    def build_input(
        self,
        part_raw,
        source_id="test-special-integration",
        block_number=1,
        line_number=1,
        part_number=1,
    ):
        part = {
            "source_id": source_id,
            "block_number": block_number,
            "line_number": line_number,
            "part_number": part_number,
            "identifier_raw": part_raw,
            "part_raw": part_raw,
        }

        label_result = parse_label(
            part,
            self.patterns,
        )

        inspection = analyze_catalog_result(
            label_result
        )

        single = parse_single_catalog(
            inspection
        )

        qualified = parse_catalog_qualifiers(
            [single]
        )[0]

        comma = parse_catalog_comma(
            qualified,
            self.patterns,
        )

        return parse_catalog_slash(
            comma,
            self.rules,
        )

    def build_mixed_batch(self):
        inputs = [
            "Savoy 541",
            "Vogue (E) LDE 032",
            "Savoy 541, 597",
            "Verve V/V6-8409",
            "Verve VSP/VSPS-23",
            "Dial no number",
            "Black Deuce unnumbered",
            "Mercury Jazz Scene",
        ]

        return [
            self.build_input(
                part_raw,
                line_number=index,
            )
            for index, part_raw in enumerate(
                inputs,
                start=1,
            )
        ]

    def run_pipeline(self, results):
        numberless = (
            parse_catalog_numberless_batch(
                results
            )
        )

        return parse_catalog_title_references(
            numberless
        )

    def assert_original_fields(
        self,
        before,
        after,
    ):
        for key, value in before.items():
            if key in MUTABLE_FIELDS:
                continue

            self.assertIn(
                key,
                after,
            )

            self.assertEqual(
                after[key],
                value,
                msg=f"Original field changed: {key}",
            )

    def assert_no_numbers(self, result):
        self.assertEqual(
            result["catalog_numbers"],
            [],
        )

        self.assertEqual(
            result["catalog_count"],
            0,
        )

        self.assertIs(
            type(result["catalog_count"]),
            int,
        )

    def assert_numberless(self, result):
        self.assertEqual(
            result["catalog_status"],
            "parsed_numberless",
        )

        self.assertEqual(
            result["identifier_kind"],
            "numberless",
        )

        self.assertEqual(
            result["catalog_number_presence"],
            "explicitly_absent",
        )

        self.assertIn(
            result[
                "numberless_notation_raw"
            ].casefold(),
            NUMBERLESS_NOTATIONS,
        )

        self.assertNotIn(
            "title_reference_raw",
            result,
        )

        self.assertNotIn(
            "title_reference_identity_verified",
            result,
        )

        self.assertIsNone(
            result["catalog_parse_reason"]
        )

        self.assert_no_numbers(
            result
        )

    def assert_title_reference(self, result):
        self.assertEqual(
            result["catalog_status"],
            "parsed_title_reference",
        )

        self.assertEqual(
            result["identifier_kind"],
            "title_reference",
        )

        self.assertEqual(
            result["label"],
            "Mercury",
        )

        self.assertEqual(
            result["title_reference_raw"],
            "Jazz Scene",
        )

        self.assertEqual(
            result["catalog_number_presence"],
            "unknown",
        )

        self.assertIs(
            result[
                "title_reference_identity_verified"
            ],
            False,
        )

        self.assertNotIn(
            "numberless_notation_raw",
            result,
        )

        self.assertIsNone(
            result["catalog_parse_reason"]
        )

        self.assert_no_numbers(
            result
        )

    def assert_review_required(self, result):
        self.assertEqual(
            result["catalog_status"],
            "review_required",
        )

        self.assertTrue(
            result["catalog_parse_reason"]
        )

        self.assertNotIn(
            "identifier_kind",
            result,
        )

        self.assertNotIn(
            "numberless_notation_raw",
            result,
        )

        self.assertNotIn(
            "title_reference_raw",
            result,
        )

        self.assertNotIn(
            "catalog_number_presence",
            result,
        )

        self.assertNotIn(
            "title_reference_identity_verified",
            result,
        )

        self.assert_no_numbers(
            result
        )

    # Target separation: 6 tests

    def test_numberless_target_is_exclusive(self):
        before = self.build_input(
            "Dial no number"
        )

        self.assertTrue(
            is_numberless_target(before)
        )

        self.assertFalse(
            is_title_reference_target(before)
        )




    def test_numberless_stage_preserves_title_candidate(self):
        before = self.build_input(
            "Mercury Jazz Scene"
        )

        snapshot = deepcopy(before)

        after = parse_catalog_numberless(
            before
        )

        self.assertEqual(
            after,
            snapshot,
        )

        self.assertEqual(
            before,
            snapshot,
        )

        self.assertTrue(
            is_title_reference_target(after)
        )


    # Integration and semantic preservation: 8 tests



    def test_title_reference_through_pipeline(self):
        before = self.build_input(
            "Mercury Jazz Scene"
        )

        after = self.run_pipeline(
            [before]
        )[0]

        self.assert_title_reference(
            after
        )

    def test_catalog_number_presence_is_distinct(self):
        before = [
            self.build_input(
                "Dial no number",
                line_number=1,
            ),
            self.build_input(
                "Mercury Jazz Scene",
                line_number=2,
            ),
        ]

        after = self.run_pipeline(
            before
        )

        self.assertEqual(
            [
                result[
                    "catalog_number_presence"
                ]
                for result in after
            ],
            [
                "explicitly_absent",
                "unknown",
            ],
        )

        self.assert_no_numbers(
            after[0]
        )

        self.assert_no_numbers(
            after[1]
        )



    def test_mixed_batch_status_distribution(self):
        after = self.run_pipeline(
            self.build_mixed_batch()
        )

        counts = Counter(
            result["catalog_status"]
            for result in after
        )

        self.assertEqual(
            counts,
            Counter({
                "parsed_single": 1,
                "parsed_qualified": 1,
                "parsed_multiple": 1,
                "parsed_slash": 1,
                "deferred": 1,
                "parsed_numberless": 2,
                "parsed_title_reference": 1,
            }),
        )


    # Existing results and provenance: 6 tests



    def test_original_fields_are_preserved(self):
        before = self.build_mixed_batch()

        snapshot = deepcopy(before)

        after = self.run_pipeline(
            before
        )

        for original, parsed in zip(
            snapshot,
            after,
        ):
            with self.subTest(
                identity=get_identity(original)
            ):
                self.assert_original_fields(
                    original,
                    parsed,
                )




    # Invalid result isolation: 6 tests

    def test_invalid_numberless_does_not_affect_title(self):
        invalid = self.build_input(
            "Dial no number",
            line_number=1,
        )

        invalid["region_tokens"] = [
            "J",
        ]

        valid = self.build_input(
            "Mercury Jazz Scene",
            line_number=2,
        )

        before = [
            invalid,
            valid,
        ]

        snapshot = deepcopy(before)

        after = self.run_pipeline(
            before
        )

        self.assert_review_required(
            after[0]
        )

        self.assert_title_reference(
            after[1]
        )

        self.assertEqual(
            before,
            snapshot,
        )

    def test_invalid_title_does_not_affect_numberless(self):
        invalid = self.build_input(
            "Mercury Jazz Scene",
            line_number=1,
        )

        invalid["annotation_tokens"] = [
            "alt. 1",
        ]

        valid = self.build_input(
            "Dial no number",
            line_number=2,
        )

        before = [
            invalid,
            valid,
        ]

        snapshot = deepcopy(before)

        after = self.run_pipeline(
            before
        )

        self.assert_review_required(
            after[0]
        )

        self.assert_numberless(
            after[1]
        )

        self.assertEqual(
            before,
            snapshot,
        )



    def test_title_review_result_is_not_reprocessed(self):
        before = self.build_input(
            "Mercury Jazz Scene"
        )

        before["region_tokens"] = [
            "J",
        ]

        reviewed = parse_catalog_title_reference(
            before
        )

        snapshot = deepcopy(reviewed)

        self.assert_review_required(
            reviewed
        )

        after = parse_catalog_numberless(
            reviewed
        )

        self.assertEqual(
            after,
            snapshot,
        )

        self.assertFalse(
            is_numberless_target(
                after
            )
        )


    # Reproducibility and ordering: 6 tests



    def test_pipeline_does_not_modify_input(self):
        before = self.build_mixed_batch()

        snapshot = deepcopy(before)

        self.run_pipeline(
            before
        )

        self.assertEqual(
            before,
            snapshot,
        )

    def test_pipeline_is_deterministic(self):
        before = self.build_mixed_batch()

        snapshot = deepcopy(before)

        first = self.run_pipeline(
            before
        )

        second = self.run_pipeline(
            before
        )

        self.assertEqual(
            first,
            second,
        )

        self.assertEqual(
            before,
            snapshot,
        )

    def test_pipeline_is_idempotent(self):
        before = self.build_mixed_batch()

        first = self.run_pipeline(
            before
        )

        snapshot = deepcopy(first)

        second = self.run_pipeline(
            first
        )

        self.assertEqual(
            first,
            snapshot,
        )

        self.assertEqual(
            second,
            snapshot,
        )

    def test_pipeline_order_independence(self):
        before = self.build_mixed_batch()

        snapshot = deepcopy(before)

        normal = self.run_pipeline(
            before
        )

        title_first = (
            parse_catalog_title_references(
                before
            )
        )

        reversed_pipeline = (
            parse_catalog_numberless_batch(
                title_first
            )
        )

        self.assertEqual(
            normal,
            reversed_pipeline,
        )

        self.assertEqual(
            before,
            snapshot,
        )


class CatalogTitleReferenceNormalTests(
    unittest.TestCase
):
    @classmethod
    def setUpClass(cls):
        _, labels = load_labels()

        cls.patterns = build_label_patterns(
            labels
        )

        cls.rules_path = (
            Path(__file__).resolve().parent
            / "fixtures"
            / "catalog_slash_rules_v1.json"
        )

        version, _, cls.rules = load_slash_rules(
            cls.rules_path
        )

        if version != 1:
            raise AssertionError(
                "Expected fixed slash rule dictionary version 1"
            )

    def build_input(
        self,
        part_raw,
        source_id="test-title-reference",
        block_number=1,
        line_number=1,
        part_number=1,
    ):
        part = {
            "source_id": source_id,
            "block_number": block_number,
            "line_number": line_number,
            "part_number": part_number,
            "identifier_raw": part_raw,
            "part_raw": part_raw,
        }

        label_result = parse_label(
            part,
            self.patterns,
        )

        self.assertEqual(
            label_result["status"],
            "matched",
        )

        inspection = analyze_catalog_result(
            label_result
        )

        single = parse_single_catalog(
            inspection
        )

        qualified = parse_catalog_qualifiers(
            [single]
        )[0]

        comma = parse_catalog_comma(
            qualified,
            self.patterns,
        )

        slash = parse_catalog_slash(
            comma,
            self.rules,
        )

        return parse_catalog_numberless(
            slash
        )

    def assert_original_fields(
        self,
        before,
        after,
    ):
        for key, value in before.items():
            if key in MUTABLE_FIELDS:
                continue

            self.assertIn(
                key,
                after,
            )

            self.assertEqual(
                after[key],
                value,
                msg=f"Original field changed: {key}",
            )

    def assert_title_reference(
        self,
        part_raw="Mercury Jazz Scene",
        source_id="test-title-reference",
        block_number=1,
        line_number=1,
        part_number=1,
    ):
        before = self.build_input(
            part_raw,
            source_id=source_id,
            block_number=block_number,
            line_number=line_number,
            part_number=part_number,
        )

        snapshot = deepcopy(before)

        self.assertTrue(
            is_title_reference_target(before)
        )

        self.assertEqual(
            before["catalog_status"],
            "deferred",
        )

        self.assertEqual(
            before["catalog_parse_reason"],
            "Title reference candidate",
        )

        after = parse_catalog_title_reference(
            before
        )

        self.assertEqual(
            before,
            snapshot,
        )

        self.assert_original_fields(
            before,
            after,
        )

        self.assertEqual(
            after["catalog_status"],
            "parsed_title_reference",
        )

        self.assertEqual(
            after["label"],
            "Mercury",
        )

        self.assertEqual(
            after["identifier_kind"],
            "title_reference",
        )

        self.assertEqual(
            after["title_reference_raw"],
            "Jazz Scene",
        )

        self.assertEqual(
            after["catalog_number_presence"],
            "unknown",
        )

        self.assertIs(
            after["title_reference_identity_verified"],
            False,
        )

        self.assertEqual(
            after["catalog_numbers"],
            [],
        )

        self.assertEqual(
            after["catalog_count"],
            0,
        )

        self.assertIsNone(
            after["catalog_parse_reason"]
        )

        self.assertEqual(
            after["part_raw"],
            part_raw,
        )

        self.assertEqual(
            get_identity(before),
            get_identity(after),
        )

        return before, after

    def assert_unchanged(
        self,
        part_raw,
        expected_status,
    ):
        before = self.build_input(
            part_raw
        )

        snapshot = deepcopy(before)

        self.assertEqual(
            before["catalog_status"],
            expected_status,
        )

        self.assertFalse(
            is_title_reference_target(before)
        )

        after = parse_catalog_title_reference(
            before
        )

        self.assertEqual(
            before,
            snapshot,
        )

        self.assertEqual(
            after,
            snapshot,
        )

        return before, after

    # Basic parsing and original notation: 6 tests

    def test_mercury_jazz_scene(self):
        self.assert_title_reference()




    def test_original_label_case_preserved(self):
        _, after = self.assert_title_reference(
            "mercury Jazz Scene"
        )

        self.assertEqual(
            after["label_raw"],
            "mercury",
        )

        self.assertEqual(
            after["label"],
            "Mercury",
        )


    # Data structure and semantics: 8 tests



    def test_catalog_number_presence_remains_unknown(self):
        _, after = self.assert_title_reference()

        self.assertEqual(
            after["catalog_number_presence"],
            "unknown",
        )

        self.assertNotEqual(
            after["catalog_number_presence"],
            "explicitly_absent",
        )


    def test_no_synthetic_catalog_numbers(self):
        _, after = self.assert_title_reference()

        self.assertEqual(
            after["catalog_numbers"],
            [],
        )


    def test_no_numberless_fields(self):
        _, after = self.assert_title_reference()

        self.assertNotIn(
            "numberless_notation_raw",
            after,
        )


    # Non-target results: 7 tests



    def test_multiple_catalogs_unchanged(self):
        self.assert_unchanged(
            "Savoy 541, 597",
            "parsed_multiple",
        )




    def test_unnumbered_notation_unchanged(self):
        _, after = self.assert_unchanged(
            "Black Deuce unnumbered",
            "parsed_numberless",
        )

        self.assertEqual(
            after["numberless_notation_raw"],
            "unnumbered",
        )

        self.assertNotIn(
            "title_reference_identity_verified",
            after,
        )

    # Reproducibility and batch processing: 7 tests

    def test_success_is_deterministic(self):
        before = self.build_input(
            "Mercury Jazz Scene"
        )

        snapshot = deepcopy(before)

        first = parse_catalog_title_reference(
            before
        )

        second = parse_catalog_title_reference(
            before
        )

        self.assertEqual(
            first,
            second,
        )

        self.assertEqual(
            before,
            snapshot,
        )

    def test_success_is_idempotent(self):
        before = self.build_input(
            "Mercury Jazz Scene"
        )

        first = parse_catalog_title_reference(
            before
        )

        second = parse_catalog_title_reference(
            first
        )

        self.assertEqual(
            first["catalog_status"],
            "parsed_title_reference",
        )

        self.assertEqual(
            first,
            second,
        )

        self.assertFalse(
            is_title_reference_target(first)
        )


    def test_batch_processing_preserves_order(self):
        before = [
            self.build_input(
                "Mercury Jazz Scene",
                line_number=1,
            ),
            self.build_input(
                "Savoy 541",
                line_number=2,
            ),
            self.build_input(
                "Dial no number",
                line_number=3,
            ),
            self.build_input(
                "Verve VSP/VSPS-23",
                line_number=4,
            ),
        ]

        snapshot = deepcopy(before)

        after = parse_catalog_title_references(
            before
        )

        self.assertEqual(
            len(after),
            len(before),
        )

        self.assertEqual(
            [
                get_identity(result)
                for result in after
            ],
            [
                get_identity(result)
                for result in before
            ],
        )

        self.assertEqual(
            [
                result["catalog_status"]
                for result in after
            ],
            [
                "parsed_title_reference",
                "parsed_single",
                "parsed_numberless",
                "deferred",
            ],
        )

        self.assertEqual(
            after[1:],
            snapshot[1:],
        )

        self.assertEqual(
            before,
            snapshot,
        )


    def test_batch_is_deterministic_and_idempotent(self):
        before = [
            self.build_input(
                "Mercury Jazz Scene",
                line_number=1,
            ),
            self.build_input(
                "Black Deuce unnumbered",
                line_number=2,
            ),
            self.build_input(
                "Verve VSP/VSPS-23",
                line_number=3,
            ),
        ]

        snapshot = deepcopy(before)

        first = parse_catalog_title_references(
            before
        )

        second = parse_catalog_title_references(
            before
        )

        third = parse_catalog_title_references(
            first
        )

        self.assertEqual(
            first,
            second,
        )

        self.assertEqual(
            first,
            third,
        )

        self.assertEqual(
            before,
            snapshot,
        )

    def test_candidate_registry_is_unchanged(self):
        snapshot = deepcopy(
            TITLE_REFERENCE_CANDIDATES
        )

        before = [
            self.build_input(
                "Mercury Jazz Scene",
                line_number=1,
            ),
            self.build_input(
                "Dial no number",
                line_number=2,
            ),
            self.build_input(
                "Savoy 541",
                line_number=3,
            ),
        ]

        after = parse_catalog_title_references(
            before
        )

        self.assertEqual(
            after[0]["catalog_status"],
            "parsed_title_reference",
        )

        self.assertEqual(
            TITLE_REFERENCE_CANDIDATES,
            snapshot,
        )


class CatalogTitleReferenceInvalidTests(
    unittest.TestCase
):
    @classmethod
    def setUpClass(cls):
        _, labels = load_labels()

        cls.patterns = build_label_patterns(
            labels
        )

        _, _, cls.rules = load_slash_rules()

    def build_input(
        self,
        part_raw,
        source_id="test-title-reference-invalid",
        block_number=1,
        line_number=1,
        part_number=1,
    ):
        part = {
            "source_id": source_id,
            "block_number": block_number,
            "line_number": line_number,
            "part_number": part_number,
            "identifier_raw": part_raw,
            "part_raw": part_raw,
        }

        label_result = parse_label(
            part,
            self.patterns,
        )

        inspection = analyze_catalog_result(
            label_result
        )

        single = parse_single_catalog(
            inspection
        )

        qualified = parse_catalog_qualifiers(
            [single]
        )[0]

        comma = parse_catalog_comma(
            qualified,
            self.patterns,
        )

        slash = parse_catalog_slash(
            comma,
            self.rules,
        )

        return parse_catalog_numberless(
            slash
        )

    def build_valid_target(self):
        before = self.build_input(
            "Mercury Jazz Scene"
        )

        self.assertTrue(
            is_title_reference_target(before)
        )

        self.assertEqual(
            before["catalog_status"],
            "deferred",
        )

        self.assertEqual(
            before["catalog_parse_reason"],
            "Title reference candidate",
        )

        return before

    def assert_original_fields(
        self,
        before,
        after,
    ):
        for key, value in before.items():
            if key in MUTABLE_FIELDS:
                continue

            self.assertIn(
                key,
                after,
            )

            self.assertEqual(
                after[key],
                value,
                msg=f"Original field changed: {key}",
            )

    def assert_not_title_reference(
        self,
        result,
    ):
        self.assertNotEqual(
            result["catalog_status"],
            "parsed_title_reference",
        )

        self.assertNotEqual(
            result.get("identifier_kind"),
            "title_reference",
        )

        self.assertNotIn(
            "title_reference_raw",
            result,
        )

        self.assertNotIn(
            "title_reference_identity_verified",
            result,
        )

    def assert_no_accepted_numbers(
        self,
        result,
    ):
        self.assertEqual(
            result["catalog_numbers"],
            [],
        )

        self.assertEqual(
            result["catalog_count"],
            0,
        )

    def assert_pipeline_rejected(
        self,
        part_raw,
    ):
        before = self.build_input(
            part_raw
        )

        snapshot = deepcopy(before)

        candidates_snapshot = deepcopy(
            TITLE_REFERENCE_CANDIDATES
        )

        after = parse_catalog_title_reference(
            before
        )

        self.assertEqual(
            before,
            snapshot,
        )

        self.assert_not_title_reference(
            after
        )

        self.assert_original_fields(
            before,
            after,
        )

        self.assertEqual(
            get_identity(before),
            get_identity(after),
        )

        self.assertEqual(
            after["part_raw"],
            part_raw,
        )

        self.assertEqual(
            TITLE_REFERENCE_CANDIDATES,
            candidates_snapshot,
        )

        if not is_title_reference_target(before):
            self.assertEqual(
                after,
                snapshot,
            )

        else:
            self.assertEqual(
                after["catalog_status"],
                "review_required",
            )

            self.assert_no_accepted_numbers(
                after
            )

            self.assertTrue(
                after["catalog_parse_reason"]
            )

        return before, after

    def assert_invalid_target(
        self,
        changes,
    ):
        before = self.build_valid_target()

        before.update(
            deepcopy(changes)
        )

        self.assertTrue(
            is_title_reference_target(before)
        )

        snapshot = deepcopy(before)

        candidates_snapshot = deepcopy(
            TITLE_REFERENCE_CANDIDATES
        )

        after = parse_catalog_title_reference(
            before
        )

        self.assertEqual(
            before,
            snapshot,
        )

        self.assertEqual(
            after["catalog_status"],
            "review_required",
        )

        self.assert_not_title_reference(
            after
        )

        self.assert_no_accepted_numbers(
            after
        )

        self.assertTrue(
            after["catalog_parse_reason"]
        )

        self.assert_original_fields(
            before,
            after,
        )

        self.assertEqual(
            get_identity(before),
            get_identity(after),
        )

        self.assertEqual(
            TITLE_REFERENCE_CANDIDATES,
            candidates_snapshot,
        )

        return before, after

    # Unsupported or uncertain titles: 8 tests

    def test_lowercase_title(self):
        self.assert_pipeline_rejected(
            "Mercury jazz scene"
        )




    def test_title_with_year(self):
        self.assert_pipeline_rejected(
            "Mercury Jazz Scene 1950"
        )




    # Different labels: 3 tests

    def test_verve_jazz_scene(self):
        self.assert_pipeline_rejected(
            "Verve Jazz Scene"
        )



    # Qualifiers and compound notation: 8 tests


    def test_region_after_title(self):
        self.assert_pipeline_rejected(
            "Mercury Jazz Scene (US)"
        )




    def test_title_and_numbered_comma(self):
        self.assert_pipeline_rejected(
            "Mercury Jazz Scene, 1015"
        )



    # Inconsistent internal data: 13 tests


    def test_unmatched_label_status(self):
        self.assert_invalid_target({
            "status": "unmatched",
        })




    def test_invalid_identifier_type(self):
        self.assert_invalid_target({
            "identifier_type": "numberless",
        })




    def test_missing_title_reference(self):
        self.assert_invalid_target({
            "remainder_raw": None,
        })




    # Reproducibility and isolation: 4 tests

    def test_failure_is_deterministic(self):
        before = self.build_valid_target()

        before["region_tokens"] = ["J"]

        snapshot = deepcopy(before)

        first = parse_catalog_title_reference(
            before
        )

        second = parse_catalog_title_reference(
            before
        )

        self.assertEqual(
            first["catalog_status"],
            "review_required",
        )

        self.assertEqual(
            first,
            second,
        )

        self.assertEqual(
            before,
            snapshot,
        )

        self.assert_not_title_reference(
            first
        )

        self.assert_no_accepted_numbers(
            first
        )

    def test_failure_is_idempotent(self):
        before = self.build_valid_target()

        before["annotation_tokens"] = [
            "alt. 1",
        ]

        first = parse_catalog_title_reference(
            before
        )

        second = parse_catalog_title_reference(
            first
        )

        self.assertEqual(
            first["catalog_status"],
            "review_required",
        )

        self.assertEqual(
            first,
            second,
        )

        self.assertFalse(
            is_title_reference_target(first)
        )

        self.assert_no_accepted_numbers(
            second
        )

    def test_invalid_result_does_not_affect_valid_result(self):
        invalid = self.build_input(
            "Mercury Jazz Scene",
            source_id="471200",
            line_number=1,
        )

        invalid["region_tokens"] = ["J"]

        valid = self.build_input(
            "Mercury Jazz Scene",
            source_id="490210",
            line_number=2,
        )

        before = [
            invalid,
            valid,
        ]

        snapshot = deepcopy(before)

        after = parse_catalog_title_references(
            before
        )

        self.assertEqual(
            len(after),
            2,
        )

        self.assertEqual(
            after[0]["catalog_status"],
            "review_required",
        )

        self.assertEqual(
            after[1]["catalog_status"],
            "parsed_title_reference",
        )

        self.assertEqual(
            after[1]["catalog_number_presence"],
            "unknown",
        )

        self.assertIs(
            after[1][
                "title_reference_identity_verified"
            ],
            False,
        )

        self.assert_not_title_reference(
            after[0]
        )

        self.assert_no_accepted_numbers(
            after[0]
        )

        self.assert_no_accepted_numbers(
            after[1]
        )

        self.assertEqual(
            [
                get_identity(result)
                for result in before
            ],
            [
                get_identity(result)
                for result in after
            ],
        )

        self.assertEqual(
            before,
            snapshot,
        )

    def test_invalid_result_does_not_affect_non_target(self):
        invalid = self.build_input(
            "Mercury Jazz Scene",
            line_number=1,
        )

        invalid["unknown_tokens"] = [
            "XYZ",
        ]

        numbered = self.build_input(
            "Savoy 541",
            line_number=2,
        )

        numberless = self.build_input(
            "Dial no number",
            line_number=3,
        )

        deferred_slash = self.build_input(
            "Verve VSP/VSPS-23",
            line_number=4,
        )

        before = [
            invalid,
            numbered,
            numberless,
            deferred_slash,
        ]

        snapshot = deepcopy(before)

        after = parse_catalog_title_references(
            before
        )

        self.assertEqual(
            len(after),
            len(before),
        )

        self.assertEqual(
            after[0]["catalog_status"],
            "review_required",
        )

        self.assertEqual(
            after[1:],
            snapshot[1:],
        )

        self.assertEqual(
            before,
            snapshot,
        )

        self.assertEqual(
            after[2]["catalog_status"],
            "parsed_numberless",
        )

        self.assertEqual(
            after[2]["catalog_number_presence"],
            "explicitly_absent",
        )

        self.assert_no_accepted_numbers(
            after[0]
        )
