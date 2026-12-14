"""Consolidated catalog validation regression tests."""

import io

import unittest

from contextlib import redirect_stdout

from copy import deepcopy

from jdl.catalog.parse_labels import (
    load_labels,
    build_label_patterns,
    parse_label,
)

from jdl.catalog.catalog_number_analysis import analyze_catalog_result

from jdl.catalog.parse_catalog_numbers import parse_single_catalog

from jdl.catalog.parse_catalog_qualifiers import parse_catalog_qualifiers

from jdl.catalog.parse_catalog_commas import (
    parse_catalog_comma,
    validate_results,
)

from pathlib import Path

from unittest.mock import patch

from jdl.catalog.catalog_number_analysis import (
    analyze_catalog_result,
)

from jdl.catalog.parse_catalog_numbers import (
    parse_single_catalog,
)

from jdl.catalog.parse_catalog_slashes import (
    load_slash_rules,
    parse_catalog_slash,
    parse_catalog_slashes,
)

from jdl.catalog.validate_catalog_number import (
    validate_catalog_number,
)

from jdl.catalog.parse_labels import (
    load_labels,
    build_label_patterns,
)

from jdl.catalog.validate_catalog_number import (
    VALIDATION_RULE_VERSION,
    VALIDATION_RULES,
    validate_catalog_number,
)

from jdl.catalog.validate_catalog_number import (
    VALIDATION_RULES,
    validate_catalog_number,
)

from jdl.catalog.parse_labels import (
    build_label_patterns,
    load_labels,
)

from itertools import permutations

import jdl.catalog.validate_catalog_number as validator


class CatalogCommaValidationTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        _, labels = load_labels()
        cls.patterns = build_label_patterns(labels)

    def build_input(self, part_raw, line_number=1):
        part = {
            "source_id": "test-comma-validation",
            "block_number": 1,
            "line_number": line_number,
            "part_number": 1,
            "identifier_raw": part_raw,
            "part_raw": part_raw,
        }

        labeled = parse_label(
            part,
            self.patterns,
        )

        inspected = analyze_catalog_result(labeled)
        single = parse_single_catalog(inspected)

        return parse_catalog_qualifiers([single])[0]

    def build_pair(self, part_raw="Savoy 541, 597"):
        before = [self.build_input(part_raw)]

        after = [
            parse_catalog_comma(
                deepcopy(before[0]),
                self.patterns,
            )
        ]

        return before, after

    def assert_validation_passes(self, before, after):
        output = io.StringIO()

        with redirect_stdout(output):
            validate_results(before, after)

        lines = output.getvalue().splitlines()

        self.assertNotIn("FAIL", output.getvalue())

        passed = [
            line
            for line in lines
            if line.endswith(": OK")
        ]

        self.assertEqual(len(passed), 16)

    def assert_validation_fails(
        self,
        before,
        after,
        expected_check,
    ):
        output = io.StringIO()

        with redirect_stdout(output):
            with self.assertRaises(SystemExit) as caught:
                validate_results(before, after)

        self.assertEqual(caught.exception.code, 1)

        self.assertIn(
            f"{expected_check}: FAIL",
            output.getvalue().splitlines(),
        )

    def assert_invalid_count(self, value):
        before, after = self.build_pair()

        after[0]["catalog_count"] = value

        self.assert_validation_fails(
            before,
            after,
            "Catalog counts consistent",
        )

    # ----------------------------------------
    # Normal validation
    # ----------------------------------------

    def test_empty_results(self):
        self.assert_validation_passes([], [])




    def test_qualified_catalog_unchanged(self):
        before, after = self.build_pair(
            "Vogue (E) LDE 032"
        )

        self.assert_validation_passes(before, after)



    # ----------------------------------------
    # Catalog count validation
    # ----------------------------------------


    def test_catalog_count_too_large(self):
        self.assert_invalid_count(3)




    def test_float_catalog_count(self):
        self.assert_invalid_count(2.0)




    # ----------------------------------------
    # Status validation
    # ----------------------------------------

    def test_unknown_catalog_status(self):
        before, after = self.build_pair()

        after[0]["catalog_status"] = "unknown_status"

        self.assert_validation_fails(
            before,
            after,
            "Catalog statuses valid",
        )




    def test_deferred_status_with_numbers(self):
        before, after = self.build_pair()

        after[0]["catalog_status"] = "deferred"
        after[0]["catalog_parse_reason"] = "Test reason"

        self.assert_validation_fails(
            before,
            after,
            "Catalog counts consistent",
        )




    # ----------------------------------------
    # Original data preservation
    # ----------------------------------------

    def test_modified_original_part(self):
        before, after = self.build_pair()

        after[0]["part_raw"] = "Savoy 541, 999"

        self.assert_validation_fails(
            before,
            after,
            "Original fields preserved",
        )




    def test_modified_previously_parsed_result(self):
        before, after = self.build_pair(
            "Savoy 541"
        )

        after[0]["catalog_numbers"][0][
            "catalog_number_raw"
        ] = "999"

        self.assert_validation_fails(
            before,
            after,
            "Previously parsed results unchanged",
        )

    # ----------------------------------------
    # Identity and order validation
    # ----------------------------------------




    def test_result_order_changed(self):
        before = [
            self.build_input(
                "Savoy 541, 597",
                line_number=1,
            ),
            self.build_input(
                "Savoy 900, 901",
                line_number=2,
            ),
        ]

        after = [
            parse_catalog_comma(
                deepcopy(result),
                self.patterns,
            )
            for result in before
        ]

        after.reverse()

        self.assert_validation_fails(
            before,
            after,
            "Identifier order preserved",
        )

    # ----------------------------------------
    # Component validation
    # ----------------------------------------




    def test_leading_zero_removed(self):
        before, after = self.build_pair(
            "Vogue LDE 032, LD 038"
        )

        after[0]["catalog_numbers"][0][
            "catalog_number_raw"
        ] = "LDE 32"

        self.assert_validation_fails(
            before,
            after,
            "Leading zero sequences preserved",
        )



    # ----------------------------------------
    # Validation safety
    # ----------------------------------------


    def test_failed_validation_does_not_modify_results(self):
        before, after = self.build_pair()

        after[0]["catalog_count"] = 999

        before_snapshot = deepcopy(before)
        after_snapshot = deepcopy(after)

        self.assert_validation_fails(
            before,
            after,
            "Catalog counts consistent",
        )

        self.assertEqual(before, before_snapshot)
        self.assertEqual(after, after_snapshot)


class CatalogSlashValidatorIntegrationTests(unittest.TestCase):

    RANGE_RAW = "Verve (J) J00J 29001/10"

    RANGE_NUMBERS = [
        f"J00J {number}"
        for number in range(29001, 29011)
    ]

    VALIDATOR_PATH = (
        'jdl.catalog.parse_catalog_slashes.validate_catalog_number'
    )

    @classmethod
    def setUpClass(cls):
        _, labels = load_labels()
        cls.patterns = build_label_patterns(labels)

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

    def build_input(self, part_raw):
        part = {
            "source_id": "slash-validator-integration-test",
            "block_number": 1,
            "line_number": 1,
            "part_number": 1,
            "part_raw": part_raw,
        }

        labeled = parse_label(
            part,
            self.patterns,
        )

        inspected = analyze_catalog_result(
            labeled,
        )

        return parse_single_catalog(
            inspected,
            self.patterns,
        )

    def build_range_input(self):
        return self.build_input(
            self.RANGE_RAW,
        )

    def make_invalid_validation(self):
        return validate_catalog_number(
            "Verve",
            "541?",
            self.patterns,
        )

    def make_review_validation(self):
        return validate_catalog_number(
            "Verve",
            "UNKNOWN541",
            self.patterns,
        )

    def make_compound_validation(self):
        return validate_catalog_number(
            "Verve",
            "UNKNOWN541---",
            self.patterns,
        )

    def parse_with_failures(self, original, failures):
        def injected_validator(
            label,
            catalog_number,
            patterns,
        ):
            if catalog_number in failures:
                return deepcopy(
                    failures[catalog_number]
                )

            return validate_catalog_number(
                label,
                catalog_number,
                patterns,
            )

        with patch(
            self.VALIDATOR_PATH,
            side_effect=injected_validator,
        ) as mocked_validator:
            result = parse_catalog_slash(
                original,
                self.rules,
                self.patterns,
            )

            calls = list(
                mocked_validator.call_args_list
            )

        return result, calls

    def assert_rejected(self, result):
        self.assertEqual(
            result["catalog_status"],
            "review_required",
        )

        self.assertEqual(
            result["slash_rule_status"],
            "catalog_validation_failed",
        )

        self.assertEqual(
            result["catalog_numbers"],
            [],
        )

        self.assertEqual(
            result["catalog_count"],
            0,
        )

        self.assertIs(
            result["slash_semantics_verified"],
            False,
        )

        self.assertIs(
            result[
                "slash_identifier_assignment_verified"
            ],
            False,
        )

        self.assertTrue(
            result["catalog_parse_reason"]
        )

    def assert_all_range_candidates_validated(self, calls):
        self.assertEqual(
            len(calls),
            10,
        )

        self.assertEqual(
            [
                call.args[1]
                for call in calls
            ],
            self.RANGE_NUMBERS,
        )

        for call in calls:
            self.assertEqual(
                call.args[0],
                "Verve",
            )

            self.assertIs(
                call.args[2],
                self.patterns,
            )

    def assert_candidate_error(
        self,
        result,
        candidate_number,
        expected_validation,
    ):
        errors = [
            error
            for error in result["slash_candidate_errors"]
            if error["candidate_number"]
            == candidate_number
        ]

        self.assertEqual(
            len(errors),
            1,
        )

        self.assertEqual(
            errors[0]["candidate_raw"],
            self.RANGE_NUMBERS[
                candidate_number - 1
            ],
        )

        self.assertEqual(
            errors[0]["catalog_validation"],
            expected_validation,
        )

    # Atomic adoption

    def test_first_candidate_failure_blocks_all_numbers(self):
        validation = self.make_invalid_validation()

        result, calls = self.parse_with_failures(
            self.build_range_input(),
            {
                self.RANGE_NUMBERS[0]: validation,
            },
        )

        self.assert_rejected(result)
        self.assert_all_range_candidates_validated(calls)
        self.assert_candidate_error(
            result,
            1,
            validation,
        )

    def test_middle_candidate_failure_blocks_all_numbers(self):
        validation = self.make_invalid_validation()

        result, calls = self.parse_with_failures(
            self.build_range_input(),
            {
                self.RANGE_NUMBERS[4]: validation,
            },
        )

        self.assert_rejected(result)
        self.assert_all_range_candidates_validated(calls)
        self.assert_candidate_error(
            result,
            5,
            validation,
        )

    def test_last_candidate_failure_blocks_all_numbers(self):
        validation = self.make_invalid_validation()

        result, calls = self.parse_with_failures(
            self.build_range_input(),
            {
                self.RANGE_NUMBERS[9]: validation,
            },
        )

        self.assert_rejected(result)
        self.assert_all_range_candidates_validated(calls)
        self.assert_candidate_error(
            result,
            10,
            validation,
        )


    def test_all_candidate_failures_are_preserved(self):
        validation = self.make_invalid_validation()

        result, calls = self.parse_with_failures(
            self.build_range_input(),
            {
                number: validation
                for number in self.RANGE_NUMBERS
            },
        )

        self.assert_rejected(result)
        self.assert_all_range_candidates_validated(calls)

        self.assertEqual(
            len(result["slash_candidate_errors"]),
            10,
        )

        self.assertEqual(
            [
                error["candidate_number"]
                for error in result["slash_candidate_errors"]
            ],
            list(range(1, 11)),
        )

    # Validation information




    def test_compound_findings_are_preserved(self):
        validation = self.make_compound_validation()

        result, _ = self.parse_with_failures(
            self.build_range_input(),
            {
                self.RANGE_NUMBERS[4]: validation,
            },
        )

        self.assert_rejected(result)
        self.assert_candidate_error(
            result,
            5,
            validation,
        )

        findings = result[
            "slash_candidate_errors"
        ][0]["catalog_validation"]["findings"]

        self.assertEqual(
            [
                finding["code"]
                for finding in findings
            ],
            ["V04", "V09", "V10"],
        )


    # Source and evidence preservation



    def test_evidence_metadata_is_preserved(self):
        original = self.build_range_input()

        accepted = parse_catalog_slash(
            original,
            self.rules,
            self.patterns,
        )

        self.assertEqual(
            accepted["catalog_status"],
            "parsed_slash",
        )

        rejected, _ = self.parse_with_failures(
            original,
            {
                self.RANGE_NUMBERS[0]:
                    self.make_invalid_validation(),
            },
        )

        self.assert_rejected(rejected)

        for field in (
            "slash_rule_id",
            "slash_interpretation",
            "slash_release_relationship",
            "slash_evidence_status",
            "slash_source_ids",
            "slash_notes",
            "slash_catalog_candidates",
            "slash_physical_media_count",
            "slash_media_format",
        ):
            self.assertEqual(
                rejected[field],
                accepted[field],
            )


    # Evidence gate and structural rejection

    def test_partial_evidence_does_not_invoke_validator(self):
        original = self.build_input(
            "Verve VSP/VSPS-19",
        )

        with patch(
            self.VALIDATOR_PATH,
            side_effect=AssertionError(
                "Partial evidence must not be validated"
            ),
        ) as mocked_validator:
            result = parse_catalog_slash(
                original,
                self.rules,
                self.patterns,
            )

        mocked_validator.assert_not_called()

        self.assertEqual(
            result["catalog_status"],
            "deferred",
        )

        self.assertEqual(
            result["slash_rule_status"],
            "candidate_only",
        )

        self.assertEqual(
            result["catalog_numbers"],
            [],
        )

        self.assertEqual(
            result["catalog_count"],
            0,
        )

        self.assertNotIn(
            "slash_candidate_errors",
            result,
        )


    def test_unmatched_rule_does_not_invoke_validator(self):
        original = self.build_range_input()

        with patch(
            self.VALIDATOR_PATH,
        ) as mocked_validator:
            result = parse_catalog_slash(
                original,
                {},
                self.patterns,
            )

        mocked_validator.assert_not_called()

        self.assertEqual(
            result["catalog_status"],
            "deferred",
        )

        self.assertEqual(
            result["slash_rule_status"],
            "unmatched",
        )

        self.assertNotIn(
            "slash_candidate_errors",
            result,
        )


    # Nonmutation and independence



    def test_failed_validation_does_not_modify_patterns(self):
        snapshot = deepcopy(self.patterns)

        self.parse_with_failures(
            self.build_range_input(),
            {
                self.RANGE_NUMBERS[0]:
                    self.make_invalid_validation(),
            },
        )

        self.assertEqual(
            self.patterns,
            snapshot,
        )

    def test_failed_result_does_not_affect_later_success(self):
        original = self.build_range_input()

        rejected, _ = self.parse_with_failures(
            original,
            {
                self.RANGE_NUMBERS[0]:
                    self.make_invalid_validation(),
            },
        )

        self.assert_rejected(rejected)

        accepted = parse_catalog_slash(
            original,
            self.rules,
            self.patterns,
        )

        self.assertEqual(
            accepted["catalog_status"],
            "parsed_slash",
        )

        self.assertEqual(
            accepted["catalog_count"],
            10,
        )

        self.assertNotIn(
            "slash_candidate_errors",
            accepted,
        )

    def test_failed_result_is_idempotent(self):
        result, _ = self.parse_with_failures(
            self.build_range_input(),
            {
                self.RANGE_NUMBERS[0]:
                    self.make_invalid_validation(),
            },
        )

        self.assert_rejected(result)

        with patch(
            self.VALIDATOR_PATH,
        ) as mocked_validator:
            repeated = parse_catalog_slash(
                result,
                self.rules,
                self.patterns,
            )

        mocked_validator.assert_not_called()

        self.assertEqual(
            repeated,
            result,
        )

    def test_failed_result_is_deterministic(self):
        original = self.build_range_input()

        failures = {
            self.RANGE_NUMBERS[0]:
                self.make_invalid_validation(),
            self.RANGE_NUMBERS[4]:
                self.make_compound_validation(),
        }

        first, first_calls = self.parse_with_failures(
            original,
            failures,
        )

        second, second_calls = self.parse_with_failures(
            original,
            failures,
        )

        self.assertEqual(
            first,
            second,
        )

        self.assertEqual(
            first_calls,
            second_calls,
        )

    def test_batch_failure_does_not_block_other_results(self):
        inputs = [
            self.build_range_input(),
            self.build_input(
                "Verve V/V6-8409",
            ),
            self.build_input(
                "Verve VSP/VSPS-19",
            ),
        ]

        snapshot = deepcopy(inputs)

        def injected_validator(
            label,
            catalog_number,
            patterns,
        ):
            if catalog_number == self.RANGE_NUMBERS[4]:
                return self.make_invalid_validation()

            return validate_catalog_number(
                label,
                catalog_number,
                patterns,
            )

        with patch(
            self.VALIDATOR_PATH,
            side_effect=injected_validator,
        ) as mocked_validator:
            results = parse_catalog_slashes(
                inputs,
                self.rules,
                self.patterns,
            )

        self.assertEqual(
            len(results),
            3,
        )

        self.assert_rejected(results[0])

        self.assertEqual(
            results[1]["catalog_status"],
            "parsed_slash",
        )

        self.assertEqual(
            results[1]["catalog_count"],
            2,
        )

        self.assertEqual(
            results[2]["catalog_status"],
            "deferred",
        )

        self.assertEqual(
            results[2]["catalog_count"],
            0,
        )

        self.assertEqual(
            mocked_validator.call_count,
            12,
        )

        self.assertEqual(
            inputs,
            snapshot,
        )


class CatalogSlashValidatorNormalTests(unittest.TestCase):

    VALIDATOR_PATH = (
        'jdl.catalog.parse_catalog_slashes.validate_catalog_number'
    )

    LOADER_PATH = (
        'jdl.catalog.parse_catalog_slashes.load_labels'
    )

    CASES = (
        (
            "Jazz Up (It) JUTB 3001/02/03",
            "Jazz Up",
            "It",
            (
                "JUTB 3001",
                "JUTB 3002",
                "JUTB 3003",
            ),
        ),
        (
            "Spotlite (E) LP 124/125",
            "Spotlite",
            "E",
            (
                "LP 124",
                "LP 125",
            ),
        ),
        (
            "Verve (J) J00J 29001/10",
            "Verve",
            "J",
            tuple(
                f"J00J {number}"
                for number in range(29001, 29011)
            ),
        ),
        (
            "Verve V/V6-8409",
            "Verve",
            None,
            (
                "V-8409",
                "V6-8409",
            ),
        ),
    )

    @classmethod
    def setUpClass(cls):
        _, labels = load_labels()
        cls.patterns = build_label_patterns(labels)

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

    def build_input(self, part_raw):
        part = {
            "source_id": "slash-validator-normal-test",
            "block_number": 1,
            "line_number": 1,
            "part_number": 1,
            "part_raw": part_raw,
        }

        labeled = parse_label(
            part,
            self.patterns,
        )

        inspected = analyze_catalog_result(
            labeled,
        )

        return parse_single_catalog(
            inspected,
            self.patterns,
        )

    def build_supported_inputs(self):
        return [
            self.build_input(case[0])
            for case in self.CASES
        ]

    def build_mixed_inputs(self):
        return [
            self.build_input("Savoy 541"),
            self.build_input(self.CASES[0][0]),
            self.build_input("Verve VSP/VSPS-19"),
            self.build_input(self.CASES[1][0]),
            self.build_input("Verve VSP/VSPS-41"),
            self.build_input(self.CASES[2][0]),
            self.build_input(self.CASES[3][0]),
            self.build_input("Dial no number"),
            self.build_input("Mercury Jazz Scene"),
        ]

    def parse_supported(self, original):
        return parse_catalog_slash(
            original,
            self.rules,
            self.patterns,
        )

    def assert_supported_result(self, result, case):
        part_raw, label, region, numbers = case

        self.assertEqual(
            result["part_raw"],
            part_raw,
        )

        self.assertEqual(
            result["label"],
            label,
        )

        self.assertEqual(
            result["catalog_status"],
            "parsed_slash",
        )

        self.assertEqual(
            result["slash_rule_status"],
            "applied",
        )

        self.assertEqual(
            result["slash_evidence_status"],
            "supported",
        )

        self.assertIs(
            result["slash_semantics_verified"],
            True,
        )

        self.assertIs(
            result["slash_identifier_assignment_verified"],
            False,
        )

        self.assertEqual(
            result["catalog_count"],
            len(numbers),
        )

        self.assertEqual(
            result["catalog_numbers"],
            [
                {
                    "catalog_number_raw": number,
                    "region_raw": region,
                    "annotations_raw": [],
                }
                for number in numbers
            ],
        )

        self.assertEqual(
            result["slash_catalog_candidates"],
            list(numbers),
        )

        self.assertIsNone(
            result["catalog_parse_reason"]
        )

        self.assertNotIn(
            "slash_candidate_errors",
            result,
        )

    def assert_case_validation(self, case):
        part_raw, label, region, numbers = case

        original = self.build_input(part_raw)

        with patch(
            self.VALIDATOR_PATH,
            wraps=validate_catalog_number,
        ) as mocked_validator:
            result = self.parse_supported(original)

        self.assert_supported_result(
            result,
            case,
        )

        self.assertEqual(
            mocked_validator.call_count,
            len(numbers),
        )

        self.assertEqual(
            [
                call.args[1]
                for call in mocked_validator.call_args_list
            ],
            list(numbers),
        )

        for call in mocked_validator.call_args_list:
            self.assertEqual(
                call.args[0],
                label,
            )

            self.assertIs(
                call.args[2],
                self.patterns,
            )

        for number in numbers:
            validation = validate_catalog_number(
                label,
                number,
                self.patterns,
            )

            self.assertEqual(
                validation["validation_status"],
                "accepted",
            )

            self.assertEqual(
                validation["findings"],
                [],
            )

    # Supported expansion types

    def test_abbreviated_sequence_validation(self):
        self.assert_case_validation(
            self.CASES[0]
        )




    # Validator calls and ordering

    def test_supported_batch_validates_17_numbers(self):
        inputs = self.build_supported_inputs()

        with patch(
            self.VALIDATOR_PATH,
            wraps=validate_catalog_number,
        ) as mocked_validator:
            results = parse_catalog_slashes(
                inputs,
                self.rules,
                self.patterns,
            )

        self.assertEqual(
            mocked_validator.call_count,
            17,
        )

        self.assertEqual(
            sum(
                result["catalog_count"]
                for result in results
            ),
            17,
        )




    def test_duplicate_occurrences_are_validated_separately(self):
        original = self.build_input(
            self.CASES[3][0]
        )

        inputs = [
            deepcopy(original),
            deepcopy(original),
        ]

        inputs[1]["line_number"] = 2

        with patch(
            self.VALIDATOR_PATH,
            wraps=validate_catalog_number,
        ) as mocked_validator:
            results = parse_catalog_slashes(
                inputs,
                self.rules,
                self.patterns,
            )

        self.assertEqual(
            mocked_validator.call_count,
            4,
        )

        self.assertEqual(
            [
                call.args[1]
                for call in mocked_validator.call_args_list
            ],
            [
                "V-8409",
                "V6-8409",
                "V-8409",
                "V6-8409",
            ],
        )

        self.assertEqual(
            [
                result["line_number"]
                for result in results
            ],
            [1, 2],
        )


    # Dictionary loading



    def test_explicit_batch_patterns_avoid_reload(self):
        inputs = self.build_supported_inputs()

        with patch(
            self.LOADER_PATH,
            wraps=load_labels,
        ) as mocked_loader:
            parse_catalog_slashes(
                inputs,
                self.rules,
                self.patterns,
            )

        mocked_loader.assert_not_called()


    def test_partial_evidence_individual_avoids_loading(self):
        original = self.build_input(
            "Verve VSP/VSPS-19"
        )

        with patch(
            self.LOADER_PATH,
            wraps=load_labels,
        ) as mocked_loader:
            result = parse_catalog_slash(
                original,
                self.rules,
            )

        mocked_loader.assert_not_called()

        self.assertEqual(
            result["catalog_status"],
            "deferred",
        )

        self.assertEqual(
            result["slash_rule_status"],
            "candidate_only",
        )


    # Result compatibility

    def test_explicit_and_implicit_results_match(self):
        inputs = self.build_mixed_inputs()

        explicit = parse_catalog_slashes(
            inputs,
            self.rules,
            self.patterns,
        )

        implicit = parse_catalog_slashes(
            inputs,
            self.rules,
        )

        self.assertEqual(
            explicit,
            implicit,
        )




    # Nonmutation

    def test_supported_batch_does_not_modify_inputs(self):
        inputs = self.build_supported_inputs()
        snapshot = deepcopy(inputs)

        parse_catalog_slashes(
            inputs,
            self.rules,
            self.patterns,
        )

        self.assertEqual(
            inputs,
            snapshot,
        )



    # Object independence

    def test_catalog_number_lists_are_independent(self):
        original = self.build_input(
            self.CASES[3][0]
        )

        first = self.parse_supported(original)
        second = self.parse_supported(original)

        snapshot = deepcopy(second)

        self.assertIsNot(
            first["catalog_numbers"],
            second["catalog_numbers"],
        )

        first["catalog_numbers"].clear()

        self.assertEqual(
            second,
            snapshot,
        )

    def test_catalog_number_objects_are_independent(self):
        original = self.build_input(
            self.CASES[3][0]
        )

        first = self.parse_supported(original)
        second = self.parse_supported(original)

        snapshot = deepcopy(second)

        self.assertIsNot(
            first["catalog_numbers"][0],
            second["catalog_numbers"][0],
        )

        first["catalog_numbers"][0][
            "catalog_number_raw"
        ] = "CHANGED"

        self.assertEqual(
            second,
            snapshot,
        )

    def test_annotation_lists_are_independent(self):
        original = self.build_input(
            self.CASES[3][0]
        )

        result = self.parse_supported(original)

        first = result["catalog_numbers"][0]
        second = result["catalog_numbers"][1]

        self.assertIsNot(
            first["annotations_raw"],
            second["annotations_raw"],
        )

        first["annotations_raw"].append(
            "test annotation"
        )

        self.assertEqual(
            second["annotations_raw"],
            [],
        )

    def test_candidate_lists_are_independent(self):
        original = self.build_input(
            self.CASES[3][0]
        )

        rules_snapshot = deepcopy(self.rules)

        first = self.parse_supported(original)
        second = self.parse_supported(original)

        snapshot = deepcopy(second)

        self.assertIsNot(
            first["slash_catalog_candidates"],
            second["slash_catalog_candidates"],
        )

        first["slash_catalog_candidates"].clear()

        self.assertEqual(
            second,
            snapshot,
        )

        self.assertEqual(
            self.rules,
            rules_snapshot,
        )

    def test_evidence_lists_are_independent(self):
        original = self.build_input(
            self.CASES[3][0]
        )

        rules_snapshot = deepcopy(self.rules)

        first = self.parse_supported(original)
        second = self.parse_supported(original)

        snapshot = deepcopy(second)

        for field in (
            "slash_source_ids",
            "slash_notes",
        ):
            self.assertIsNot(
                first[field],
                second[field],
            )

            first[field].append(
                "test mutation"
            )

        self.assertEqual(
            second,
            snapshot,
        )

        self.assertEqual(
            self.rules,
            rules_snapshot,
        )

    def test_validation_error_objects_are_independent(self):
        original = self.build_input(
            self.CASES[3][0]
        )

        def injected_validator(
            label,
            catalog_number,
            patterns,
        ):
            return validate_catalog_number(
                label,
                "UNKNOWN541---",
                patterns,
            )

        with patch(
            self.VALIDATOR_PATH,
            side_effect=injected_validator,
        ):
            first = self.parse_supported(original)
            second = self.parse_supported(original)

        self.assertEqual(
            first["catalog_status"],
            "review_required",
        )

        self.assertEqual(
            second["catalog_status"],
            "review_required",
        )

        snapshot = deepcopy(second)

        first_errors = first["slash_candidate_errors"]
        second_errors = second["slash_candidate_errors"]

        self.assertEqual(
            len(first_errors),
            2,
        )

        self.assertEqual(
            len(second_errors),
            2,
        )

        self.assertIsNot(
            first_errors,
            second_errors,
        )

        self.assertIsNot(
            first_errors[0]["catalog_validation"],
            first_errors[1]["catalog_validation"],
        )

        self.assertIsNot(
            first_errors[0]["catalog_validation"],
            second_errors[0]["catalog_validation"],
        )

        first_errors[0]["catalog_validation"][
            "findings"
        ][0]["reason"] = "CHANGED"

        self.assertNotEqual(
            first_errors[0]["catalog_validation"],
            first_errors[1]["catalog_validation"],
        )

        self.assertEqual(
            second,
            snapshot,
        )

    # Determinism


    def test_repeated_batch_has_identical_results(self):
        inputs = self.build_mixed_inputs()

        first = parse_catalog_slashes(
            inputs,
            self.rules,
            self.patterns,
        )

        second = parse_catalog_slashes(
            inputs,
            self.rules,
            self.patterns,
        )

        self.assertEqual(
            first,
            second,
        )


class CatalogValidatorNormalTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.label_version, cls.labels = load_labels()

        cls.patterns = build_label_patterns(
            cls.labels
        )

    def validate(self, label, number):
        return validate_catalog_number(
            label,
            number,
            self.patterns,
        )

    def assert_accepted(self, label, number):
        result = self.validate(label, number)

        self.assertEqual(
            result,
            {
                "validation_status": "accepted",
                "findings": [],
            },
        )

        return result

    # --------------------------------------------------
    # Basic numeric and alphanumeric catalog numbers
    # --------------------------------------------------

    def test_numeric_catalog_number(self):
        self.assert_accepted("Savoy", "541")



    def test_leading_zero_catalog_number(self):
        self.assert_accepted("Vogue", "032")

    def test_multiple_leading_zeros(self):
        self.assert_accepted("Vogue", "000032")




    # --------------------------------------------------
    # Special catalog number formats
    # --------------------------------------------------

    def test_region_free_catalog_body(self):
        self.assert_accepted("Vogue", "LDE 032")




    def test_period_and_lowercase_letter(self):
        self.assert_accepted(
            "Mercury",
            "MG VOL.12x45",
        )




    def test_alphabet_between_numeric_groups(self):
        self.assert_accepted(
            "Philology",
            "214 W 5",
        )




    # --------------------------------------------------
    # Case and label handling
    # --------------------------------------------------

    def test_uppercase_catalog_prefix(self):
        self.assert_accepted(
            "Verve",
            "MGV-8001",
        )




    def test_same_label_name_lowercase(self):
        self.assert_accepted(
            "Savoy",
            "savoy 12186",
        )


    # --------------------------------------------------
    # Protection against excessive restrictions
    # --------------------------------------------------



    def test_long_alphabetic_prefix(self):
        self.assert_accepted(
            "Verve",
            "ABCDEFGHIJKLMN-123",
        )




    # --------------------------------------------------
    # Validation result structure and independence
    # --------------------------------------------------

    def test_validation_rule_version(self):
        self.assertIs(
            type(VALIDATION_RULE_VERSION),
            int,
        )

        self.assertEqual(
            VALIDATION_RULE_VERSION,
            1,
        )



    def test_accepted_results_are_independent(self):
        first = self.assert_accepted(
            "Savoy",
            "541",
        )

        second = self.assert_accepted(
            "Savoy",
            "541",
        )

        self.assertIsNot(first, second)

        self.assertIsNot(
            first["findings"],
            second["findings"],
        )

        first["validation_status"] = "modified"

        first["findings"].append({
            "code": "TEST",
            "severity": "invalid",
            "reason": "Test mutation",
        })

        self.assertEqual(
            second,
            {
                "validation_status": "accepted",
                "findings": [],
            },
        )

        self.assert_accepted("Savoy", "541")


class CatalogValidatorBoundaryTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        _, cls.labels = load_labels()

        cls.patterns = build_label_patterns(
            cls.labels
        )

    def validate(self, label, number):
        return validate_catalog_number(
            label,
            number,
            self.patterns,
        )

    def assert_accepted(self, label, number):
        result = self.validate(
            label,
            number,
        )

        self.assertEqual(
            result,
            {
                "validation_status": "accepted",
                "findings": [],
            },
        )

    def assert_invalid(
        self,
        label,
        number,
        expected_codes,
    ):
        result = self.validate(
            label,
            number,
        )

        self.assertEqual(
            result["validation_status"],
            "invalid",
        )

        self.assertEqual(
            [
                finding["code"]
                for finding in result["findings"]
            ],
            expected_codes,
        )

    def assert_review(
        self,
        label,
        number,
        expected_codes,
    ):
        result = self.validate(
            label,
            number,
        )

        self.assertEqual(
            result["validation_status"],
            "review_required",
        )

        self.assertEqual(
            [
                finding["code"]
                for finding in result["findings"]
            ],
            expected_codes,
        )

    # --------------------------------------------------
    # Unicode digits and numeric characters
    # --------------------------------------------------

    def test_fullwidth_digits(self):
        self.assert_invalid(
            "Savoy",
            "\uff15\uff14\uff11",
            ["V02", "V03"],
        )




    def test_superscript_digits(self):
        self.assert_invalid(
            "Savoy",
            "\u2075\u2074\u00b9",
            ["V02", "V03"],
        )




    def test_ascii_and_arabic_indic_digits(self):
        self.assert_invalid(
            "Savoy",
            "54\u0661",
            ["V03"],
        )


    # --------------------------------------------------
    # Control and invisible characters
    # --------------------------------------------------



    def test_delete_character(self):
        self.assert_invalid(
            "Savoy",
            "54\x7f1",
            ["V03"],
        )




    def test_byte_order_mark(self):
        self.assert_invalid(
            "Savoy",
            "\ufeff541",
            ["V03"],
        )




    # --------------------------------------------------
    # Whitespace boundaries
    # --------------------------------------------------

    def test_leading_ascii_space(self):
        self.assert_invalid(
            "Savoy",
            " 541",
            ["V03"],
        )




    def test_internal_newline(self):
        self.assert_invalid(
            "Verve",
            "MGV\n8001",
            ["V03"],
        )




    def test_narrow_non_breaking_space(self):
        self.assert_invalid(
            "Verve",
            "MGV\u202f8001",
            ["V03"],
        )


    # --------------------------------------------------
    # Invalid label argument boundaries
    # --------------------------------------------------



    def test_whitespace_only_label(self):
        with self.assertRaises(ValueError):
            self.validate("   ", "541")




    def test_boolean_label(self):
        with self.assertRaises(ValueError):
            self.validate(True, "541")




    # --------------------------------------------------
    # Word boundaries and excessive detection
    # --------------------------------------------------

    def test_uncertainty_separated_by_hyphen(self):
        self.assert_review(
            "Savoy",
            "UNKNOWN-541",
            ["V04"],
        )




    def test_release_status_inside_longer_word(self):
        self.assert_accepted(
            "Savoy",
            "UNISSUEDX-541",
        )




    # --------------------------------------------------
    # Length and numeric boundaries
    # --------------------------------------------------

    def test_single_ascii_zero(self):
        self.assert_accepted(
            "Savoy",
            "0",
        )


    def test_many_leading_zeros(self):
        self.assert_accepted(
            "Savoy",
            "0" * 128 + "541",
        )


    def test_long_alphanumeric_string(self):
        self.assert_accepted(
            "Savoy",
            "A" * 128 + "541",
        )


    # --------------------------------------------------
    # Determinism and non-destructive behavior
    # --------------------------------------------------

    def test_unicode_validation_is_deterministic(self):
        number = "54\uff11"

        first = self.validate(
            "Savoy",
            number,
        )

        second = self.validate(
            "Savoy",
            number,
        )

        self.assertEqual(
            first,
            second,
        )


    def test_unicode_failure_does_not_affect_ascii_number(self):
        self.assert_invalid(
            "Savoy",
            "\uff15\uff14\uff11",
            ["V02", "V03"],
        )

        self.assert_accepted(
            "Savoy",
            "541",
        )

    def test_invalid_label_does_not_affect_valid_label(self):
        with self.assertRaises(ValueError):
            self.validate(None, "541")

        self.assert_accepted(
            "Savoy",
            "541",
        )


    def test_boundary_validation_preserves_dictionary(self):
        labels_snapshot = deepcopy(
            self.labels
        )

        patterns_snapshot = deepcopy(
            self.patterns
        )

        self.validate(
            "Savoy",
            "54\u202e1",
        )

        self.validate(
            "Verve",
            "MGV  8001",
        )

        self.assertEqual(
            self.labels,
            labels_snapshot,
        )

        self.assertEqual(
            self.patterns,
            patterns_snapshot,
        )


class CatalogValidatorCompoundTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        _, cls.labels = load_labels()

        cls.patterns = build_label_patterns(
            cls.labels
        )

    def validate(self, label, number):
        return validate_catalog_number(
            label,
            number,
            self.patterns,
        )

    def assert_findings(
        self,
        label,
        number,
        expected_status,
        expected_codes,
    ):
        result = self.validate(
            label,
            number,
        )

        self.assertEqual(
            set(result),
            {
                "validation_status",
                "findings",
            },
        )

        self.assertEqual(
            result["validation_status"],
            expected_status,
        )

        findings = result["findings"]

        self.assertIsInstance(
            findings,
            list,
        )

        actual_codes = [
            finding["code"]
            for finding in findings
        ]

        self.assertEqual(
            actual_codes,
            expected_codes,
        )

        self.assertEqual(
            len(actual_codes),
            len(set(actual_codes)),
        )

        for finding in findings:
            self.assertEqual(
                set(finding),
                {
                    "code",
                    "severity",
                    "reason",
                },
            )

            rule = VALIDATION_RULES[
                finding["code"]
            ]

            self.assertEqual(
                finding["severity"],
                rule["severity"],
            )

            self.assertIsInstance(
                finding["reason"],
                str,
            )

            self.assertTrue(
                finding["reason"].strip()
            )

        return result

    # --------------------------------------------------
    # Compound cases confirmed by boundary inspection
    # --------------------------------------------------

    def test_uncertainty_and_trailing_repeated_symbols(self):
        self.assert_findings(
            "Savoy",
            "probably 541---",
            "review_required",
            ["V04", "V09", "V10"],
        )




    def test_uncertainty_and_release_status(self):
        self.assert_findings(
            "Savoy",
            "probably unissued 541",
            "review_required",
            ["V04", "V06"],
        )




    def test_title_reference_and_trailing_symbols(self):
        self.assert_findings(
            "Mercury",
            "Jazz Scene 1950---",
            "review_required",
            ["V07", "V09", "V10"],
        )




    def test_unexpected_label_and_unsupported_character(self):
        self.assert_findings(
            "Savoy",
            "Dial 1015?",
            "invalid",
            ["V03", "V08"],
        )




    def test_release_status_and_trailing_symbols(self):
        self.assert_findings(
            "Savoy",
            "not released 541---",
            "review_required",
            ["V06", "V09", "V10"],
        )




    # --------------------------------------------------
    # Severity priority and finding preservation
    # --------------------------------------------------

    def test_invalid_has_priority_over_review_required(self):
        result = self.assert_findings(
            "Mercury",
            "probably no number Jazz Scene 1950?",
            "invalid",
            ["V03", "V04", "V05", "V07"],
        )

        severities = [
            finding["severity"]
            for finding in result["findings"]
        ]

        self.assertEqual(
            severities,
            [
                "invalid",
                "review_required",
                "review_required",
                "review_required",
            ],
        )




    def test_missing_number_stops_further_validation(self):
        self.assert_findings(
            "Savoy",
            None,
            "invalid",
            ["V01"],
        )


    # --------------------------------------------------
    # Result independence and non-destructive behavior
    # --------------------------------------------------

    def test_compound_validation_is_deterministic(self):
        first = self.validate(
            "Mercury",
            "probably no number Jazz Scene 1950?",
        )

        second = self.validate(
            "Mercury",
            "probably no number Jazz Scene 1950?",
        )

        self.assertEqual(
            first,
            second,
        )

    def test_compound_results_are_independent(self):
        first = self.validate(
            "Savoy",
            "probably 541---",
        )

        second = self.validate(
            "Savoy",
            "probably 541---",
        )

        self.assertEqual(
            first,
            second,
        )

        self.assertIsNot(
            first,
            second,
        )

        self.assertIsNot(
            first["findings"],
            second["findings"],
        )

        for first_finding, second_finding in zip(
            first["findings"],
            second["findings"],
        ):
            self.assertIsNot(
                first_finding,
                second_finding,
            )

    def test_mutating_result_does_not_affect_other_results(self):
        first = self.validate(
            "Savoy",
            "probably 541---",
        )

        second = self.validate(
            "Savoy",
            "probably 541---",
        )

        snapshot = deepcopy(second)

        first["validation_status"] = "accepted"

        first["findings"][0]["reason"] = "Modified"

        first["findings"].clear()

        self.assertEqual(
            second,
            snapshot,
        )

        third = self.validate(
            "Savoy",
            "probably 541---",
        )

        self.assertEqual(
            third,
            snapshot,
        )

    def test_compound_failure_does_not_affect_valid_number(self):
        self.assert_findings(
            "Savoy",
            "probably 541---",
            "review_required",
            ["V04", "V09", "V10"],
        )

        self.assert_findings(
            "Savoy",
            "541",
            "accepted",
            [],
        )

    def test_compound_failure_does_not_affect_other_failure(self):
        self.assert_findings(
            "Mercury",
            "probably no number Jazz Scene 1950?",
            "invalid",
            ["V03", "V04", "V05", "V07"],
        )

        self.assert_findings(
            "Savoy",
            "541---",
            "review_required",
            ["V09", "V10"],
        )


    def test_label_dictionary_and_patterns_remain_unchanged(self):
        labels_snapshot = deepcopy(
            self.labels
        )

        patterns_snapshot = deepcopy(
            self.patterns
        )

        self.validate(
            "Savoy",
            "Dial probably 1015---",
        )

        self.validate(
            "Mercury",
            "probably no number Jazz Scene 1950?",
        )

        self.assertEqual(
            self.labels,
            labels_snapshot,
        )

        self.assertEqual(
            self.patterns,
            patterns_snapshot,
        )


class CatalogValidatorDeterminismTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _, cls.labels = load_labels()
        cls.patterns = build_label_patterns(cls.labels)

    def validate(self, label, number):
        return validate_catalog_number(
            label,
            number,
            self.patterns,
        )

    def assert_deterministic(
        self,
        label,
        number,
        expected_status,
        expected_codes,
        repetitions=100,
    ):
        expected = deepcopy(
            self.validate(label, number)
        )

        self.assertEqual(
            expected["validation_status"],
            expected_status,
        )

        self.assertEqual(
            [
                finding["code"]
                for finding in expected["findings"]
            ],
            expected_codes,
        )

        for iteration in range(repetitions):
            with self.subTest(iteration=iteration):
                actual = self.validate(
                    label,
                    number,
                )

                self.assertEqual(
                    actual,
                    expected,
                )

    def test_accepted_result_is_deterministic(self):
        self.assert_deterministic(
            "Savoy",
            "541",
            "accepted",
            [],
        )

    def test_invalid_result_is_deterministic(self):
        self.assert_deterministic(
            "Savoy",
            "541?",
            "invalid",
            ["V03"],
        )

    def test_review_result_is_deterministic(self):
        self.assert_deterministic(
            "Savoy",
            "UNKNOWN541",
            "review_required",
            ["V04"],
        )

    def test_multiple_review_findings_are_deterministic(self):
        self.assert_deterministic(
            "Savoy",
            "UNKNOWN541---",
            "review_required",
            ["V04", "V09", "V10"],
        )

    def test_mixed_severity_findings_are_deterministic(self):
        self.assert_deterministic(
            "Savoy",
            "UNKNOWN541--- ",
            "invalid",
            ["V03", "V04", "V09", "V10"],
        )

    def test_missing_number_result_is_deterministic(self):
        self.assert_deterministic(
            "Savoy",
            None,
            "invalid",
            ["V01"],
        )

    def test_label_error_is_deterministic(self):
        with self.assertRaises(ValueError) as first:
            self.validate(
                "savoy",
                "541",
            )

        expected_type = type(first.exception)
        expected_message = str(first.exception)

        for iteration in range(100):
            with self.subTest(iteration=iteration):
                with self.assertRaises(ValueError) as actual:
                    self.validate(
                        "savoy",
                        "541",
                    )

                self.assertIs(
                    type(actual.exception),
                    expected_type,
                )

                self.assertEqual(
                    str(actual.exception),
                    expected_message,
                )

    def test_rebuilt_label_patterns_produce_same_results(self):
        cases = (
            ("Savoy", "541"),
            ("Savoy", "541?"),
            ("Savoy", "UNKNOWN541"),
            ("Savoy", "UNKNOWN541--- "),
            ("Savoy", "Dial 1015"),
            ("Savoy", "SAVOY 12186"),
            ("Mercury", "Jazz Scene1950"),
            ("Verve", "Jazz Scene1950"),
            ("Norgran", "MG JC #1"),
            ("Dial", "UNNUMBERED123"),
        )

        expected_results = [
            deepcopy(self.validate(label, number))
            for label, number in cases
        ]

        for iteration in range(10):
            _, labels = load_labels()
            patterns = build_label_patterns(labels)

            actual_results = [
                validate_catalog_number(
                    label,
                    number,
                    patterns,
                )
                for label, number in cases
            ]

            with self.subTest(iteration=iteration):
                self.assertEqual(
                    actual_results,
                    expected_results,
                )


class CatalogValidatorImprovementTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _, cls.labels = load_labels()
        cls.patterns = build_label_patterns(cls.labels)

    def assert_validation(
        self,
        label,
        number,
        expected_status,
        expected_codes,
    ):
        result = validate_catalog_number(
            label,
            number,
            self.patterns,
        )

        self.assertEqual(
            result["validation_status"],
            expected_status,
        )

        self.assertEqual(
            [
                finding["code"]
                for finding in result["findings"]
            ],
            expected_codes,
        )

    def assert_accepted(self, label, number):
        self.assert_validation(
            label,
            number,
            "accepted",
            [],
        )

    def assert_invalid(self, label, number, codes):
        self.assert_validation(
            label,
            number,
            "invalid",
            codes,
        )

    def assert_review(self, label, number, codes):
        self.assert_validation(
            label,
            number,
            "review_required",
            codes,
        )

    # Canonical label validation.

    def test_registered_canonical_label(self):
        self.assert_accepted("Savoy", "541")




    def test_uppercase_label_rejected(self):
        with self.assertRaises(ValueError):
            validate_catalog_number(
                "SAVOY", "541", self.patterns
            )




    def test_partial_label_rejected(self):
        with self.assertRaises(ValueError):
            validate_catalog_number(
                "Savo", "541", self.patterns
            )




    # V03: Whitespace validation.

    def test_single_trailing_ascii_space(self):
        self.assert_invalid(
            "Savoy", "541 ", ["V03"]
        )




    def test_internal_multiple_ascii_spaces(self):
        self.assert_accepted(
            "Verve", "MGV  8001"
        )




    # V04: Uncertainty notation boundaries.

    def test_unknown_adjacent_to_following_digits(self):
        self.assert_review(
            "Savoy", "UNKNOWN541", ["V04"]
        )




    def test_unidentified_adjacent_to_digits(self):
        self.assert_review(
            "Savoy", "UNIDENTIFIED541", ["V04"]
        )




    def test_unknown_with_alphabetic_prefix(self):
        self.assert_accepted(
            "Savoy", "XUNKNOWN-541"
        )


    # V05: Numberless notation boundaries.



    def test_no_number_adjacent_to_following_digits(self):
        self.assert_review(
            "Dial", "NO NUMBER123", ["V05"]
        )




    def test_unnumbered_with_alphabetic_suffix(self):
        self.assert_accepted(
            "Dial", "UNNUMBEREDX-123"
        )


    # V06: Release status boundaries.



    def test_unreleased_adjacent_to_following_digits(self):
        self.assert_review(
            "Savoy", "UNRELEASED541", ["V06"]
        )




    def test_unissued_with_alphabetic_suffix(self):
        self.assert_accepted(
            "Savoy", "UNISSUEDX-541"
        )


    # V07: Known title reference boundaries.



    def test_title_between_digits(self):
        self.assert_review(
            "Mercury", "19Jazz Scene50", ["V07"]
        )




    def test_title_with_alphabetic_prefix(self):
        self.assert_accepted(
            "Mercury", "XJazz Scene1950"
        )


    # V10: Trailing symbols followed by whitespace.



    def test_trailing_hash_followed_by_space(self):
        self.assert_invalid(
            "Savoy", "541# ", ["V03", "V10"]
        )




    def test_trailing_hyphen_followed_by_non_breaking_space(self):
        self.assert_invalid(
            "Savoy", "541-\u00a0", ["V03", "V10"]
        )


    # Compound findings and preserved behavior.



    def test_uncertainty_with_adjacent_title_reference(self):
        self.assert_invalid(
            "Mercury",
            "probably Jazz Scene1950?",
            ["V03", "V04", "V07"],
        )




    def test_existing_unexpected_label_detection(self):
        self.assert_review(
            "Savoy", "Dial 1015", ["V08"]
        )

    def test_extended_label_detection_remains_deferred(self):
        for number in (
            "Dial1015",
            "Dial-1015",
            "541 Dial 1015",
        ):
            with self.subTest(number=number):
                self.assert_accepted(
                    "Savoy", number
                )


class CatalogValidatorIndependenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _, cls.labels = load_labels()
        cls.patterns = build_label_patterns(cls.labels)

    def validate(self, label, number, patterns=None):
        if patterns is None:
            patterns = self.patterns

        return validate_catalog_number(
            label,
            number,
            patterns,
        )

    def assert_validation(
        self,
        result,
        expected_status,
        expected_codes,
    ):
        self.assertEqual(
            result["validation_status"],
            expected_status,
        )

        self.assertEqual(
            [
                finding["code"]
                for finding in result["findings"]
            ],
            expected_codes,
        )

    def test_accepted_result_is_independent_of_invalid_result(self):
        before = self.validate("Savoy", "541")
        snapshot = deepcopy(before)

        invalid = self.validate("Savoy", "541?")

        self.assert_validation(
            invalid,
            "invalid",
            ["V03"],
        )

        after = self.validate("Savoy", "541")

        self.assert_validation(
            after,
            "accepted",
            [],
        )

        self.assertEqual(before, snapshot)
        self.assertEqual(after, snapshot)

    def test_invalid_result_is_independent_of_review_result(self):
        before = self.validate("Savoy", "541?")
        snapshot = deepcopy(before)

        review = self.validate("Savoy", "UNKNOWN541")

        self.assert_validation(
            review,
            "review_required",
            ["V04"],
        )

        after = self.validate("Savoy", "541?")

        self.assert_validation(
            after,
            "invalid",
            ["V03"],
        )

        self.assertEqual(before, snapshot)
        self.assertEqual(after, snapshot)

    def test_review_result_is_independent_of_accepted_result(self):
        before = self.validate("Savoy", "UNKNOWN541")
        snapshot = deepcopy(before)

        accepted = self.validate("Savoy", "541")

        self.assert_validation(
            accepted,
            "accepted",
            [],
        )

        after = self.validate("Savoy", "UNKNOWN541")

        self.assert_validation(
            after,
            "review_required",
            ["V04"],
        )

        self.assertEqual(before, snapshot)
        self.assertEqual(after, snapshot)

    def test_different_labels_are_independent(self):
        cases = (
            ("Mercury", "Jazz Scene1950", "review_required", ["V07"]),
            ("Verve", "Jazz Scene1950", "accepted", []),
            ("Savoy", "Dial 1015", "review_required", ["V08"]),
            ("Dial", "Dial 1015", "accepted", []),
        )

        original_results = []
        snapshots = []

        for label, number, status, codes in cases:
            result = self.validate(label, number)

            self.assert_validation(
                result,
                status,
                codes,
            )

            original_results.append(result)
            snapshots.append(deepcopy(result))

        for iteration in range(20):
            for index in reversed(range(len(cases))):
                label, number, status, codes = cases[index]

                with self.subTest(
                    iteration=iteration,
                    label=label,
                    number=number,
                ):
                    result = self.validate(label, number)

                    self.assert_validation(
                        result,
                        status,
                        codes,
                    )

                    self.assertEqual(
                        result,
                        snapshots[index],
                    )

        self.assertEqual(original_results, snapshots)

    def test_exception_does_not_affect_other_results(self):
        cases = (
            ("Savoy", "541", "accepted", []),
            ("Savoy", "541?", "invalid", ["V03"]),
            ("Savoy", "UNKNOWN541", "review_required", ["V04"]),
        )

        invalid_labels = (
            None,
            "",
            "savoy",
            "SAVOY",
            " Savoy",
            "Savoy ",
            "Unregistered Label",
        )

        for label, number, status, codes in cases:
            before = self.validate(label, number)
            snapshot = deepcopy(before)

            self.assert_validation(
                before,
                status,
                codes,
            )

            for invalid_label in invalid_labels:
                with self.subTest(
                    label=label,
                    number=number,
                    invalid_label=invalid_label,
                ):
                    with self.assertRaises(ValueError):
                        self.validate(
                            invalid_label,
                            number,
                        )

                    after = self.validate(label, number)

                    self.assertEqual(before, snapshot)
                    self.assertEqual(after, snapshot)

    def test_validation_is_independent_of_input_order(self):
        cases = (
            ("Savoy", "541", "accepted", []),
            ("Savoy", "541?", "invalid", ["V03"]),
            ("Savoy", "UNKNOWN541", "review_required", ["V04"]),
            ("Mercury", "Jazz Scene1950", "review_required", ["V07"]),
            ("Savoy", "UNKNOWN541--- ", "invalid", ["V03", "V04", "V09", "V10"]),
        )

        expected_results = []

        for label, number, status, codes in cases:
            result = self.validate(label, number)

            self.assert_validation(
                result,
                status,
                codes,
            )

            expected_results.append(deepcopy(result))

        order_count = 0

        for order in permutations(range(len(cases))):
            actual_results = {}

            for index in order:
                label, number, status, codes = cases[index]

                actual_results[index] = self.validate(
                    label,
                    number,
                )

            with self.subTest(order=order):
                for index in range(len(cases)):
                    self.assertEqual(
                        actual_results[index],
                        expected_results[index],
                    )

            order_count += 1

        self.assertEqual(order_count, 120)


    def test_different_label_patterns_are_independent(self):
        full_patterns = self.patterns

        savoy_patterns = build_label_patterns(
            ["Savoy"]
        )

        dial_patterns = build_label_patterns(
            ["Dial"]
        )

        full_before = self.validate(
            "Savoy",
            "Dial 1015",
            full_patterns,
        )

        full_snapshot = deepcopy(full_before)

        self.assert_validation(
            full_before,
            "review_required",
            ["V08"],
        )

        for iteration in range(20):
            with self.subTest(iteration=iteration):
                restricted = self.validate(
                    "Savoy",
                    "Dial 1015",
                    savoy_patterns,
                )

                self.assert_validation(
                    restricted,
                    "accepted",
                    [],
                )

                dial_result = self.validate(
                    "Dial",
                    "Dial 1015",
                    dial_patterns,
                )

                self.assert_validation(
                    dial_result,
                    "accepted",
                    [],
                )

                with self.assertRaises(ValueError):
                    self.validate(
                        "Dial",
                        "1015",
                        savoy_patterns,
                    )

                with self.assertRaises(ValueError):
                    self.validate(
                        "Savoy",
                        "541",
                        dial_patterns,
                    )

                full_after = self.validate(
                    "Savoy",
                    "Dial 1015",
                    full_patterns,
                )

                self.assertEqual(
                    full_before,
                    full_snapshot,
                )

                self.assertEqual(
                    full_after,
                    full_snapshot,
                )


class CatalogValidatorInvalidTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.label_version, cls.labels = load_labels()

        cls.patterns = build_label_patterns(
            cls.labels
        )

    def validate(self, label, number):
        return validate_catalog_number(
            label,
            number,
            self.patterns,
        )

    def assert_single_finding(
        self,
        label,
        number,
        expected_code,
        expected_severity,
        expected_reason,
    ):
        result = self.validate(label, number)

        self.assertEqual(
            result,
            {
                "validation_status": expected_severity,
                "findings": [
                    {
                        "code": expected_code,
                        "severity": expected_severity,
                        "reason": expected_reason,
                    },
                ],
            },
        )

        return result

    def assert_invalid(
        self,
        label,
        number,
        code,
        reason,
    ):
        return self.assert_single_finding(
            label,
            number,
            code,
            "invalid",
            reason,
        )

    def assert_review_required(
        self,
        label,
        number,
        code,
        reason,
    ):
        return self.assert_single_finding(
            label,
            number,
            code,
            "review_required",
            reason,
        )

    # --------------------------------------------------
    # V01: Missing or invalid catalog number
    # --------------------------------------------------

    def assert_v01(self, number):
        self.assert_invalid(
            "Savoy",
            number,
            "V01",
            "Missing or invalid catalog number",
        )

    def test_empty_catalog_number(self):
        self.assert_v01("")




    def test_float_catalog_number(self):
        self.assert_v01(541.0)




    # --------------------------------------------------
    # V02: Catalog number contains no digits
    # --------------------------------------------------

    def assert_v02(self, number):
        self.assert_invalid(
            "Savoy",
            number,
            "V02",
            "Catalog number contains no digits",
        )

    def test_alphabetic_only_catalog_number(self):
        self.assert_v02("ABC")



    # --------------------------------------------------
    # V03: Unsupported catalog characters
    # --------------------------------------------------

    def assert_v03(self, number):
        self.assert_invalid(
            "Savoy",
            number,
            "V03",
            "Unsupported catalog characters",
        )


    def test_leading_question_mark(self):
        self.assert_v03("?541")




    def test_underscore_in_catalog_body(self):
        self.assert_v03("ABC_541")



    # --------------------------------------------------
    # V04: Uncertainty notation
    # --------------------------------------------------

    def assert_v04(self, number):
        self.assert_review_required(
            "Savoy",
            number,
            "V04",
            "Uncertainty notation",
        )


    def test_probably_suffix(self):
        self.assert_v04("541 probably")




    def test_uppercase_uncertainty(self):
        self.assert_v04("PROBABLY 541")

    # --------------------------------------------------
    # V05: Numberless notation mixed with number
    # --------------------------------------------------

    def assert_v05(self, number):
        self.assert_review_required(
            "Dial",
            number,
            "V05",
            "Numberless notation mixed with number",
        )




    def test_unnumbered_suffix(self):
        self.assert_v05("123 unnumbered")



    # --------------------------------------------------
    # V06: Release status mixed with number
    # --------------------------------------------------

    def assert_v06(self, number):
        self.assert_review_required(
            "Savoy",
            number,
            "V06",
            "Release status mixed with number",
        )


    def test_unissued_suffix(self):
        self.assert_v06("541 unissued")




    def test_not_released_suffix(self):
        self.assert_v06("541 not released")

    # --------------------------------------------------
    # V07: Known title reference mixed with number
    # --------------------------------------------------

    def assert_v07(self, number):
        self.assert_review_required(
            "Mercury",
            number,
            "V07",
            "Known title reference mixed with number",
        )




    def test_title_reference_with_alternative_year(self):
        self.assert_v07("Jazz Scene 1949")



    # --------------------------------------------------
    # V08: Unexpected label
    # --------------------------------------------------

    def assert_v08(
        self,
        label,
        number,
        detected_label,
    ):
        self.assert_review_required(
            label,
            number,
            "V08",
            f"Unexpected label: {detected_label}",
        )


    def test_verve_inside_savoy_catalog(self):
        self.assert_v08(
            "Savoy",
            "Verve MGV-8001",
            "Verve",
        )




    # --------------------------------------------------
    # V09: Repeated catalog symbols
    # --------------------------------------------------

    def assert_v09(self, number):
        self.assert_review_required(
            "Savoy",
            number,
            "V09",
            "Repeated catalog symbols",
        )

    def test_repeated_internal_hyphens(self):
        self.assert_v09("541--597")




    # --------------------------------------------------
    # V10: Trailing catalog symbol
    # --------------------------------------------------

    def assert_v10(self, number):
        self.assert_review_required(
            "Savoy",
            number,
            "V10",
            "Trailing catalog symbol",
        )

    def test_trailing_hyphen(self):
        self.assert_v10("541-")


    def test_trailing_hash_symbol(self):
        self.assert_v10("541#")


class CatalogValidatorNonmutationTests(unittest.TestCase):
    VALIDATION_CASES = (
        ("Savoy", "541", "accepted", []),
        ("Savoy", "SAVOY 12186", "accepted", []),
        ("Verve", "MGV-8001", "accepted", []),
        ("Original Jazz Classics", "OJC-044", "accepted", []),
        ("Savoy", None, "invalid", ["V01"]),
        ("Savoy", "ABC", "invalid", ["V02"]),
        ("Savoy", "541?", "invalid", ["V03"]),
        ("Savoy", "UNKNOWN541", "review_required", ["V04"]),
        ("Savoy", "UNNUMBERED123", "review_required", ["V05"]),
        ("Savoy", "UNISSUED541", "review_required", ["V06"]),
        ("Mercury", "Jazz Scene1950", "review_required", ["V07"]),
        ("Savoy", "Dial 1015", "review_required", ["V08"]),
        ("Savoy", "541--123", "review_required", ["V09"]),
        ("Savoy", "541-", "review_required", ["V10"]),
        (
            "Savoy",
            "UNKNOWN541--- ",
            "invalid",
            ["V03", "V04", "V09", "V10"],
        ),
        (
            "Mercury",
            "probably Jazz Scene1950?",
            "invalid",
            ["V03", "V04", "V07"],
        ),
    )

    INVALID_LABELS = (
        None,
        "",
        " ",
        "savoy",
        "SAVOY",
        " Savoy",
        "Savoy ",
        "Unknown Label",
        123,
        [],
        {},
    )

    REGEX_NAMES = (
        "CATALOG_PATTERN",
        "UNCERTAINTY_PATTERN",
        "NUMBERLESS_PATTERN",
        "RELEASE_STATUS_PATTERN",
        "REPEATED_SYMBOL_PATTERN",
        "TRAILING_SYMBOL_PATTERN",
    )

    def setUp(self):
        self.dictionary_version, self.labels = load_labels()
        self.patterns = build_label_patterns(self.labels)

    def validate(self, label, number):
        return validator.validate_catalog_number(
            label,
            number,
            self.patterns,
        )

    def assert_validation(
        self,
        label,
        number,
        expected_status,
        expected_codes,
    ):
        result = self.validate(label, number)

        self.assertEqual(
            result["validation_status"],
            expected_status,
        )

        self.assertEqual(
            [
                finding["code"]
                for finding in result["findings"]
            ],
            expected_codes,
        )

        return result

    def run_validation_cases(self):
        observed_codes = set()

        for label, number, status, codes in self.VALIDATION_CASES:
            with self.subTest(label=label, number=number):
                result = self.assert_validation(
                    label,
                    number,
                    status,
                    codes,
                )

                observed_codes.update(
                    finding["code"]
                    for finding in result["findings"]
                )

        self.assertEqual(
            observed_codes,
            {
                "V01",
                "V02",
                "V03",
                "V04",
                "V05",
                "V06",
                "V07",
                "V08",
                "V09",
                "V10",
            },
        )

    def get_regex_snapshot(self):
        return {
            name: {
                "object": getattr(validator, name),
                "pattern": getattr(validator, name).pattern,
                "flags": getattr(validator, name).flags,
            }
            for name in self.REGEX_NAMES
        }

    def assert_regex_snapshot(self, snapshot):
        for name, original in snapshot.items():
            with self.subTest(regex=name):
                current = getattr(validator, name)

                self.assertIs(
                    current,
                    original["object"],
                )

                self.assertEqual(
                    current.pattern,
                    original["pattern"],
                )

                self.assertEqual(
                    current.flags,
                    original["flags"],
                )

    def get_title_pattern_snapshot(self):
        registry = validator.TITLE_REFERENCE_PATTERNS

        return {
            "registry": registry,
            "keys": tuple(registry),
            "patterns": {
                label: {
                    "object": pattern,
                    "pattern": pattern.pattern,
                    "flags": pattern.flags,
                }
                for label, pattern in registry.items()
            },
        }

    def assert_title_pattern_snapshot(self, snapshot):
        registry = validator.TITLE_REFERENCE_PATTERNS

        self.assertIs(
            registry,
            snapshot["registry"],
        )

        self.assertEqual(
            tuple(registry),
            snapshot["keys"],
        )

        for label, original in snapshot["patterns"].items():
            with self.subTest(title_label=label):
                current = registry[label]

                self.assertIs(
                    current,
                    original["object"],
                )

                self.assertEqual(
                    current.pattern,
                    original["pattern"],
                )

                self.assertEqual(
                    current.flags,
                    original["flags"],
                )

    def get_complete_snapshot(self):
        return {
            "labels": deepcopy(self.labels),
            "labels_object": self.labels,
            "patterns": deepcopy(self.patterns),
            "patterns_object": self.patterns,
            "pattern_entries": tuple(self.patterns),
            "compiled_patterns": tuple(
                item["pattern"]
                for item in self.patterns
            ),
            "rules": deepcopy(validator.VALIDATION_RULES),
            "rules_object": validator.VALIDATION_RULES,
            "rule_entries": dict(validator.VALIDATION_RULES),
            "rule_version": validator.VALIDATION_RULE_VERSION,
            "regexes": self.get_regex_snapshot(),
            "title_patterns": self.get_title_pattern_snapshot(),
        }

    def assert_complete_snapshot(self, snapshot):
        self.assertIs(
            self.labels,
            snapshot["labels_object"],
        )

        self.assertEqual(
            self.labels,
            snapshot["labels"],
        )

        self.assertIs(
            self.patterns,
            snapshot["patterns_object"],
        )

        self.assertEqual(
            self.patterns,
            snapshot["patterns"],
        )

        self.assertEqual(
            len(self.patterns),
            len(snapshot["pattern_entries"]),
        )

        for index, item in enumerate(self.patterns):
            self.assertIs(
                item,
                snapshot["pattern_entries"][index],
            )

            self.assertIs(
                item["pattern"],
                snapshot["compiled_patterns"][index],
            )

        self.assertIs(
            validator.VALIDATION_RULES,
            snapshot["rules_object"],
        )

        self.assertEqual(
            validator.VALIDATION_RULES,
            snapshot["rules"],
        )

        self.assertEqual(
            tuple(validator.VALIDATION_RULES),
            tuple(snapshot["rule_entries"]),
        )

        for code, original in snapshot["rule_entries"].items():
            self.assertIs(
                validator.VALIDATION_RULES[code],
                original,
            )

        self.assertEqual(
            validator.VALIDATION_RULE_VERSION,
            snapshot["rule_version"],
        )

        self.assert_regex_snapshot(
            snapshot["regexes"],
        )

        self.assert_title_pattern_snapshot(
            snapshot["title_patterns"],
        )

    def test_label_dictionary_is_not_modified(self):
        dictionary_path = Path("dictionaries/labels.json")

        original_bytes = dictionary_path.read_bytes()
        original_labels = deepcopy(self.labels)
        original_version = self.dictionary_version

        self.run_validation_cases()

        self.assertEqual(
            self.labels,
            original_labels,
        )

        self.assertEqual(
            dictionary_path.read_bytes(),
            original_bytes,
        )

        version, labels = load_labels()

        self.assertEqual(version, original_version)
        self.assertEqual(labels, original_labels)



    def test_validation_rules_are_not_modified(self):
        original_rules = validator.VALIDATION_RULES
        original_contents = deepcopy(original_rules)
        original_entries = dict(original_rules)
        original_version = validator.VALIDATION_RULE_VERSION

        self.run_validation_cases()

        self.assertIs(
            validator.VALIDATION_RULES,
            original_rules,
        )

        self.assertEqual(
            validator.VALIDATION_RULES,
            original_contents,
        )

        self.assertEqual(
            tuple(validator.VALIDATION_RULES),
            tuple(original_entries),
        )

        for code, original in original_entries.items():
            with self.subTest(code=code):
                self.assertIs(
                    validator.VALIDATION_RULES[code],
                    original,
                )

        self.assertEqual(
            validator.VALIDATION_RULE_VERSION,
            original_version,
        )

    def test_internal_regex_definitions_are_preserved(self):
        snapshot = self.get_regex_snapshot()

        self.run_validation_cases()

        self.assert_regex_snapshot(snapshot)



    def test_repeated_mixed_validation_preserves_all_resources(self):
        snapshot = self.get_complete_snapshot()

        dictionary_paths = (
            Path("dictionaries/labels.json"),
            Path("dictionaries/roles.json"),
            Path("dictionaries/catalog_slash_rules.json"),
        )

        dictionary_snapshots = {
            path: path.read_bytes()
            for path in dictionary_paths
        }

        for iteration in range(10):
            cases = self.VALIDATION_CASES

            if iteration % 2:
                cases = tuple(reversed(cases))

            for label, number, status, codes in cases:
                with self.subTest(
                    iteration=iteration,
                    label=label,
                    number=number,
                ):
                    result = self.assert_validation(
                        label,
                        number,
                        status,
                        codes,
                    )

                    self.assert_complete_snapshot(
                        snapshot,
                    )

                    for finding in result["findings"]:
                        finding.clear()

                    result["findings"].clear()
                    result.clear()

                    self.assert_complete_snapshot(
                        snapshot,
                    )

            with self.assertRaises(ValueError):
                self.validate("Unknown Label", "541")

            self.assert_complete_snapshot(
                snapshot,
            )

        for path, original_bytes in dictionary_snapshots.items():
            with self.subTest(dictionary=str(path)):
                self.assertEqual(
                    path.read_bytes(),
                    original_bytes,
                )

        version, labels = load_labels()

        self.assertEqual(
            version,
            self.dictionary_version,
        )

        self.assertEqual(
            labels,
            snapshot["labels"],
        )


class CatalogValidatorNonsharingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _, cls.labels = load_labels()
        cls.patterns = build_label_patterns(cls.labels)

    def validate(self, label, number):
        return validate_catalog_number(
            label,
            number,
            self.patterns,
        )

    def assert_validation(
        self,
        result,
        expected_status,
        expected_codes,
    ):
        self.assertEqual(
            result["validation_status"],
            expected_status,
        )

        self.assertEqual(
            [
                finding["code"]
                for finding in result["findings"]
            ],
            expected_codes,
        )

    def test_top_level_result_dictionaries_are_not_shared(self):
        cases = (
            ("Savoy", "541", "accepted", []),
            ("Savoy", "541?", "invalid", ["V03"]),
            ("Savoy", "UNKNOWN541", "review_required", ["V04"]),
            ("Savoy", None, "invalid", ["V01"]),
            (
                "Savoy",
                "UNKNOWN541--- ",
                "invalid",
                ["V03", "V04", "V09", "V10"],
            ),
        )

        for label, number, status, codes in cases:
            with self.subTest(label=label, number=number):
                first = self.validate(label, number)
                second = self.validate(label, number)

                self.assert_validation(first, status, codes)
                self.assert_validation(second, status, codes)

                self.assertEqual(first, second)
                self.assertIsNot(first, second)

    def test_empty_findings_lists_are_not_shared(self):
        first = self.validate("Savoy", "541")
        second = self.validate("Savoy", "541")
        third = self.validate("Dial", "1015")

        results = (first, second, third)

        for result in results:
            self.assert_validation(
                result,
                "accepted",
                [],
            )

        for index, left in enumerate(results):
            for right in results[index + 1:]:
                self.assertIsNot(
                    left["findings"],
                    right["findings"],
                )

        first["findings"].append(
            {
                "code": "TEST",
                "severity": "test",
                "reason": "Injected finding",
            }
        )

        self.assertEqual(second["findings"], [])
        self.assertEqual(third["findings"], [])

        fresh = self.validate("Savoy", "541")

        self.assert_validation(
            fresh,
            "accepted",
            [],
        )

    def test_nonempty_findings_lists_are_not_shared(self):
        cases = (
            ("Savoy", None),
            ("Savoy", "541?"),
            ("Savoy", "UNKNOWN541"),
            ("Savoy", "UNKNOWN541--- "),
            ("Mercury", "probably Jazz Scene1950?"),
        )

        for label, number in cases:
            with self.subTest(label=label, number=number):
                first = self.validate(label, number)
                second = self.validate(label, number)

                self.assertTrue(first["findings"])
                self.assertEqual(first, second)

                self.assertIsNot(
                    first["findings"],
                    second["findings"],
                )

                snapshot = deepcopy(second)

                first["findings"].clear()

                self.assertEqual(second, snapshot)

                fresh = self.validate(label, number)

                self.assertEqual(fresh, snapshot)

    def test_individual_finding_dictionaries_are_not_shared(self):
        first = self.validate(
            "Savoy",
            "UNKNOWN541--- ",
        )

        second = self.validate(
            "Savoy",
            "UNKNOWN541--- ",
        )

        self.assert_validation(
            first,
            "invalid",
            ["V03", "V04", "V09", "V10"],
        )

        self.assertEqual(first, second)

        findings = (
            first["findings"]
            + second["findings"]
        )

        for index, left in enumerate(findings):
            for right in findings[index + 1:]:
                self.assertIsNot(left, right)

        for finding in findings:
            self.assertIsNot(
                finding,
                VALIDATION_RULES[finding["code"]],
            )

        other = self.validate("Savoy", "UNKNOWN541")

        self.assert_validation(
            other,
            "review_required",
            ["V04"],
        )

        self.assertIsNot(
            first["findings"][1],
            other["findings"][0],
        )

        self.assertIsNot(
            second["findings"][1],
            other["findings"][0],
        )

    def test_status_mutation_does_not_affect_other_results(self):
        cases = (
            ("Savoy", "541", "accepted", []),
            ("Savoy", "541?", "invalid", ["V03"]),
            ("Savoy", "UNKNOWN541", "review_required", ["V04"]),
        )

        for label, number, status, codes in cases:
            with self.subTest(label=label, number=number):
                first = self.validate(label, number)
                second = self.validate(label, number)
                snapshot = deepcopy(second)

                self.assert_validation(
                    second,
                    status,
                    codes,
                )

                first["validation_status"] = "modified"
                first["unexpected_field"] = "injected"

                self.assertEqual(second, snapshot)

                fresh = self.validate(label, number)

                self.assertEqual(fresh, snapshot)

                self.assertNotIn(
                    "unexpected_field",
                    fresh,
                )



    def test_destructive_mutation_does_not_affect_revalidation(self):
        cases = (
            ("Savoy", "541", "accepted", []),
            ("Savoy", None, "invalid", ["V01"]),
            ("Savoy", "541?", "invalid", ["V03"]),
            ("Savoy", "UNKNOWN541", "review_required", ["V04"]),
            ("Savoy", "Dial 1015", "review_required", ["V08"]),
            (
                "Savoy",
                "UNKNOWN541--- ",
                "invalid",
                ["V03", "V04", "V09", "V10"],
            ),
            (
                "Mercury",
                "probably Jazz Scene1950?",
                "invalid",
                ["V03", "V04", "V07"],
            ),
        )

        retained_results = []
        snapshots = []

        for label, number, status, codes in cases:
            result = self.validate(label, number)

            self.assert_validation(
                result,
                status,
                codes,
            )

            retained_results.append(result)
            snapshots.append(deepcopy(result))

        rules_snapshot = deepcopy(VALIDATION_RULES)

        for iteration in range(10):
            for index, case in enumerate(cases):
                label, number, status, codes = case

                with self.subTest(
                    iteration=iteration,
                    label=label,
                    number=number,
                ):
                    damaged = self.validate(label, number)

                    self.assertEqual(
                        damaged,
                        snapshots[index],
                    )

                    for finding in damaged["findings"]:
                        finding.clear()

                    damaged["findings"].clear()
                    damaged.clear()

                    self.assertEqual(damaged, {})

                    fresh = self.validate(label, number)

                    self.assert_validation(
                        fresh,
                        status,
                        codes,
                    )

                    self.assertEqual(
                        fresh,
                        snapshots[index],
                    )

                    self.assertEqual(
                        retained_results,
                        snapshots,
                    )

                    self.assertEqual(
                        VALIDATION_RULES,
                        rules_snapshot,
                    )
