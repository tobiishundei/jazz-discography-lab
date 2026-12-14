import unittest
from jdl.release.parse_release_lines import parse_year, parse_release_line, validate_year_fields
from copy import deepcopy
from jdl.catalog.parse_labels import (
    load_labels,
    build_label_patterns,
)
from jdl.catalog.parse_catalog_slashes import load_slash_rules
from jdl.release.parse_recording_releases import (
    parse_recording_release,
    resolve_recording_release_contexts,
)
from jdl.release.resolve_release_context import (
    resolve_release_context,
)
from pathlib import Path
from jdl.release.parse_recording_releases import (
    parse_recording_release,
    split_release_references,
)


class QualifiedDecadeTests(unittest.TestCase):
    def test_decades(self):
        for raw, start, qualifier in [('1970s', 1970, None), ('early 2000s', 2000, 'early'), ('mid 1960s', 1960, 'mid'), ('late 1970s', 1970, 'late')]:
            with self.subTest(raw=raw):
                result = parse_year(raw)
                self.assertEqual(result, dict(year_raw=raw, year=None, year_min=start, year_max=start+9, year_qualifier=qualifier, year_status='decade', release_status='unspecified'))
                validate_year_fields(dict(result, status='parsed'), raw)

    def test_unknown_notations(self):
        for raw in ['early 2001', 'late 1971s', 'middle 1960s', 'early 2000s?', 'early late 1970s']:
            with self.subTest(raw=raw):
                result = parse_year(raw)
                self.assertEqual(result['year_status'], 'unparsed')
                validate_year_fields(dict(result, status='review_required'), raw)

    def test_existing_notations(self):
        for raw, status in [('1955', 'exact'), ('1955+', 'qualified'), ('1955?', 'qualified'), ('', 'missing'), ('not released', 'not_applicable')]:
            with self.subTest(raw=raw):
                result = parse_year(raw)
                self.assertEqual(result['year_status'], status)
                validate_year_fields(dict(result, status='parsed'), raw)

    def test_invalid_fields(self):
        result = dict(parse_year('early 2000s'), status='parsed')
        for changes in [dict(year_min=2001), dict(year_max=2003), dict(year_qualifier='late'), dict(year_qualifier=None), dict(year=2000)]:
            with self.subTest(changes=changes):
                with self.assertRaises(ValueError):
                    validate_year_fields(dict(result, **changes), 'invalid')

    def test_release_line(self):
        release = dict(html_raw='* Blue Note 123 <i>Album</i> early 2000s', marker='*', text_raw='* Blue Note 123 Album early 2000s')
        result = parse_release_line(release)
        self.assertEqual(result['status'], 'parsed')
        self.assertEqual(result['review_reasons'], [])
        self.assertEqual(result['year_qualifier'], 'early')
        self.assertEqual({k: result[k] for k in release}, release)


class RecordingReleaseContextTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        _, labels = load_labels()
        cls.patterns = build_label_patterns(labels)
        _, _, cls.rules = load_slash_rules()

    def build_recording(
        self,
        raw="Savoy 541, Jazz SJL 1177",
        source_id="test-session",
    ):
        return {
            "source_id": source_id,
            "section": "Test",
            "session_title": "Test Session",
            "block_number": 3,
            "table_number": 1,
            "row_number": 1,
            "matrix_raw": "TEST-1",
            "title_raw": "Test Recording",
            "releases_raw": raw,
        }

    def build_evidence(
        self,
        label,
        number,
        source_id="test-session",
        region=None,
        annotations=None,
        line_number=1,
    ):
        if annotations is None:
            annotations = []

        return {
            "source_id": source_id,
            "block_number": 4,
            "line_number": line_number,
            "part_number": 1,
            "label": label,
            "catalog_number_raw": number,
            "region_raw": region,
            "annotations_raw": annotations,
            "part_raw": f"{label} {number}",
            "catalog_status": "parsed_single",
        }

    def build_context_index(self):
        return {
            ("test-session", "541"): [
                self.build_evidence(
                    "Savoy",
                    "541",
                ),
            ],
            ("test-session", "SJL 1177"): [
                self.build_evidence(
                    "Savoy Jazz",
                    "SJL 1177",
                    line_number=2,
                ),
            ],
        }

    def parse(self, raw="Savoy 541, Jazz SJL 1177"):
        return parse_recording_release(
            self.build_recording(raw),
            self.patterns,
            self.rules,
        )

    def get_reference(self, raw="Savoy 541, Jazz SJL 1177"):
        return self.parse(raw)["release_references"][0]

    def resolve(self, index, reference=None):
        if reference is None:
            reference = self.get_reference()

        return resolve_release_context(
            reference,
            index,
            self.patterns,
        )

    def assert_unresolved(self, result):
        self.assertEqual(
            result["catalog_status"],
            "review_required",
        )

        self.assertEqual(
            result["context_status"],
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

    # ----------------------------------------
    # Supported context
    # ----------------------------------------

    def test_same_session_evidence(self):
        result = self.resolve(
            self.build_context_index()
        )

        self.assertEqual(
            result["catalog_status"],
            "parsed_multiple",
        )

        self.assertEqual(
            result["context_status"],
            "matched",
        )

        self.assertEqual(
            result["catalog_count"],
            2,
        )

        self.assertEqual(
            [
                (
                    number["label"],
                    number["catalog_number_raw"],
                )
                for number in result["catalog_numbers"]
            ],
            [
                ("Savoy", "541"),
                ("Savoy Jazz", "SJL 1177"),
            ],
        )

    def test_component_label_scope(self):
        result = self.resolve(
            self.build_context_index()
        )

        self.assertEqual(
            result["label"],
            "Savoy",
        )

        self.assertEqual(
            result["label_scope"],
            "component_level",
        )

        self.assertIs(
            result["mixed_labels"],
            True,
        )

        self.assertEqual(
            result["context_labels"],
            ["Savoy", "Savoy Jazz"],
        )

    def test_label_resolution_types(self):
        result = self.resolve(
            self.build_context_index()
        )

        self.assertEqual(
            [
                number["label_resolution"]
                for number in result["catalog_numbers"]
            ],
            [
                "shared_label",
                "abbreviated_label",
            ],
        )

    def test_evidence_preserved(self):
        result = self.resolve(
            self.build_context_index()
        )

        for number in result["catalog_numbers"]:
            self.assertTrue(
                number["context_evidence"]
            )

            for evidence in number["context_evidence"]:
                self.assertEqual(
                    evidence["source_id"],
                    result["source_id"],
                )

                self.assertEqual(
                    evidence["label"],
                    number["label"],
                )

                self.assertEqual(
                    evidence["catalog_number_raw"],
                    number["catalog_number_raw"],
                )

    def test_external_identity_not_inferred(self):
        result = self.resolve(
            self.build_context_index()
        )

        self.assertIs(
            result["external_identity_verified"],
            False,
        )

        self.assertEqual(
            result["context_source"],
            "same_session_release",
        )

    def test_duplicate_consistent_evidence(self):
        index = self.build_context_index()

        index[("test-session", "541")].append(
            self.build_evidence(
                "Savoy",
                "541",
                line_number=3,
            )
        )

        result = self.resolve(index)

        self.assertEqual(
            result["context_status"],
            "matched",
        )

        self.assertEqual(
            len(
                result["catalog_numbers"][0][
                    "context_evidence"
                ]
            ),
            2,
        )

    # ----------------------------------------
    # Missing and conflicting evidence
    # ----------------------------------------

    def test_no_evidence(self):
        result = self.resolve({})

        self.assert_unresolved(result)

        self.assertEqual(
            len(result["context_errors"]),
            2,
        )

    def test_partial_evidence_not_adopted(self):
        index = self.build_context_index()

        del index[("test-session", "SJL 1177")]

        result = self.resolve(index)

        self.assert_unresolved(result)

        self.assertEqual(
            len(result["context_errors"]),
            1,
        )

    def test_other_session_evidence_not_adopted(self):
        index = self.build_context_index()

        del index[("test-session", "SJL 1177")]

        index[("other-session", "SJL 1177")] = [
            self.build_evidence(
                "Savoy Jazz",
                "SJL 1177",
                source_id="other-session",
            ),
        ]

        result = self.resolve(index)

        self.assert_unresolved(result)

        self.assertEqual(
            result["context_errors"][0]["reason"],
            "No same-session release evidence",
        )

    def test_conflicting_labels(self):
        index = self.build_context_index()

        index[("test-session", "541")].append(
            self.build_evidence(
                "Dial",
                "541",
            )
        )

        result = self.resolve(index)

        self.assert_unresolved(result)

        self.assertEqual(
            result["context_errors"][0]["reason"],
            "Conflicting same-session labels",
        )

    def test_wrong_label(self):
        index = self.build_context_index()

        index[("test-session", "SJL 1177")] = [
            self.build_evidence(
                "Savoy",
                "SJL 1177",
            ),
        ]

        result = self.resolve(index)

        self.assert_unresolved(result)

        self.assertEqual(
            result["context_errors"][0]["reason"],
            "Expected label does not match "
            "same-session evidence",
        )

    def test_qualified_evidence_not_adopted(self):
        index = self.build_context_index()

        index[("test-session", "541")] = [
            self.build_evidence(
                "Savoy",
                "541",
                region="E",
            ),
        ]

        result = self.resolve(index)

        self.assert_unresolved(result)

        self.assertEqual(
            result["context_errors"][0]["reason"],
            "No unqualified same-session evidence",
        )

    def test_annotated_evidence_not_adopted(self):
        index = self.build_context_index()

        index[("test-session", "541")] = [
            self.build_evidence(
                "Savoy",
                "541",
                annotations=["alt. 1"],
            ),
        ]

        result = self.resolve(index)

        self.assert_unresolved(result)

        self.assertEqual(
            result["context_errors"][0]["reason"],
            "No unqualified same-session evidence",
        )

    # ----------------------------------------
    # Recording-level context resolution
    # ----------------------------------------

    def test_recording_status_updated(self):
        before = self.parse()

        self.assertEqual(
            before["release_parse_status"],
            "review_required",
        )

        after = resolve_recording_release_contexts(
            [before],
            self.build_context_index(),
            self.patterns,
        )[0]

        self.assertEqual(
            after["release_parse_status"],
            "parsed",
        )

        self.assertEqual(
            after["resolved_reference_count"],
            1,
        )

        self.assertEqual(
            after["unresolved_reference_count"],
            0,
        )

    def test_partially_parsed_recording_updated(self):
        before = self.parse(
            "Savoy 541, Jazz SJL 1177; Dial 1015"
        )

        self.assertEqual(
            before["release_parse_status"],
            "partially_parsed",
        )

        after = resolve_recording_release_contexts(
            [before],
            self.build_context_index(),
            self.patterns,
        )[0]

        self.assertEqual(
            after["release_parse_status"],
            "parsed",
        )

        self.assertEqual(
            after["resolved_reference_count"],
            2,
        )

        self.assertEqual(
            after["unresolved_reference_count"],
            0,
        )

        self.assertEqual(
            before["release_references"][1],
            after["release_references"][1],
        )

    def test_non_target_reference_unchanged(self):
        reference = self.get_reference(
            "Savoy 541"
        )

        result = self.resolve(
            self.build_context_index(),
            reference,
        )

        self.assertEqual(
            result,
            reference,
        )

    # ----------------------------------------
    # Integrity and determinism
    # ----------------------------------------

    def test_reference_not_modified(self):
        reference = self.get_reference()

        snapshot = deepcopy(reference)

        self.resolve(
            self.build_context_index(),
            reference,
        )

        self.assertEqual(
            reference,
            snapshot,
        )

    def test_context_index_not_modified(self):
        index = self.build_context_index()

        snapshot = deepcopy(index)

        self.resolve(index)

        self.assertEqual(
            index,
            snapshot,
        )

    def test_original_reference_fields_preserved(self):
        reference = self.get_reference()

        result = self.resolve(
            self.build_context_index(),
            reference,
        )

        for field in (
            "source_id",
            "block_number",
            "table_number",
            "row_number",
            "reference_number",
            "reference_raw",
            "part_raw",
            "label",
            "remainder_raw",
        ):
            self.assertEqual(
                result[field],
                reference[field],
            )

    def test_evidence_does_not_share_input(self):
        index = self.build_context_index()

        result = self.resolve(index)

        result["catalog_numbers"][0][
            "context_evidence"
        ][0]["label"] = "MODIFIED"

        self.assertEqual(
            index[("test-session", "541")][0]["label"],
            "Savoy",
        )

    def test_deterministic_resolution(self):
        index = self.build_context_index()

        self.assertEqual(
            self.resolve(index),
            self.resolve(index),
        )

    def test_resolution_is_idempotent(self):
        index = self.build_context_index()

        first = self.resolve(index)

        second = self.resolve(
            index,
            first,
        )

        self.assertEqual(
            first,
            second,
        )


class RecordingReleaseTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        _, labels = load_labels()
        cls.patterns = build_label_patterns(labels)

        version, _, cls.rules = load_slash_rules()

        if version != 2:
            raise AssertionError(
                "Expected slash rule dictionary version 2"
            )

        fixture_path = (
            Path(__file__).resolve().parent
            / "fixtures"
            / "catalog_slash_rules_v1.json"
        )

        version, _, cls.legacy_rules = load_slash_rules(
            fixture_path
        )

        if version != 1:
            raise AssertionError(
                "Expected fixed slash rule dictionary version 1"
            )

    def build_recording(self, raw):
        return {
            "source_id": "test-session",
            "section": "Test",
            "session_title": "Test Session",
            "block_number": 3,
            "table_number": 1,
            "row_number": 1,
            "matrix_raw": "TEST-1",
            "title_raw": "Test Recording",
            "releases_raw": raw,
        }

    def parse(self, raw, rules=None):
        recording = self.build_recording(raw)

        if rules is None:
            rules = self.rules

        return parse_recording_release(
            recording,
            self.patterns,
            rules,
        )

    def get_reference(self, raw, rules=None):
        result = self.parse(raw, rules)

        self.assertEqual(
            result["release_reference_count"],
            1,
        )

        return result["release_references"][0]

    def assert_numbers(self, reference, expected):
        self.assertEqual(
            [
                number["catalog_number_raw"]
                for number in reference["catalog_numbers"]
            ],
            expected,
        )

        self.assertEqual(
            reference["catalog_count"],
            len(expected),
        )

    def assert_no_numbers(self, reference):
        self.assertEqual(
            reference["catalog_numbers"],
            [],
        )

        self.assertEqual(
            reference["catalog_count"],
            0,
        )

    # ----------------------------------------
    # Empty and dash fields
    # ----------------------------------------

    def test_empty_fields(self):
        for raw in ("", " ", "\t"):
            with self.subTest(raw=raw):
                result = self.parse(raw)

                self.assertEqual(
                    result["release_field_status"],
                    "empty",
                )

                self.assertEqual(
                    result["release_parse_status"],
                    "empty",
                )

                self.assertEqual(
                    result["release_references"],
                    [],
                )

                self.assertEqual(
                    result["release_reference_count"],
                    0,
                )

    def test_dash_fields(self):
        for raw in ("-", " - "):
            with self.subTest(raw=raw):
                result = self.parse(raw)

                self.assertEqual(
                    result["release_field_status"],
                    "dash",
                )

                self.assertEqual(
                    result["release_parse_status"],
                    "dash",
                )

                self.assertEqual(
                    result["release_references"],
                    [],
                )

                self.assertEqual(
                    result["release_reference_count"],
                    0,
                )

    # ----------------------------------------
    # Normal catalog references
    # ----------------------------------------

    def test_single_catalog(self):
        reference = self.get_reference(
            "Savoy 541"
        )

        self.assertEqual(
            reference["catalog_status"],
            "parsed_single",
        )

        self.assertEqual(
            reference["label"],
            "Savoy",
        )

        self.assertEqual(
            reference["reference_kind"],
            "catalog_number",
        )

        self.assert_numbers(
            reference,
            ["541"],
        )

    def test_qualified_catalog(self):
        reference = self.get_reference(
            "Vogue (E) LDE 032"
        )

        self.assertEqual(
            reference["catalog_status"],
            "parsed_qualified",
        )

        self.assert_numbers(
            reference,
            ["LDE 032"],
        )

        self.assertEqual(
            reference["catalog_numbers"][0]["region_raw"],
            "E",
        )

    def test_multiple_catalogs(self):
        reference = self.get_reference(
            "Savoy 541, 597"
        )

        self.assertEqual(
            reference["catalog_status"],
            "parsed_multiple",
        )

        self.assert_numbers(
            reference,
            ["541", "597"],
        )

    def test_multiple_regions(self):
        reference = self.get_reference(
            "Vogue (E) LDE 032, (F) LD 038"
        )

        self.assert_numbers(
            reference,
            ["LDE 032", "LD 038"],
        )

        self.assertEqual(
            [
                number["region_raw"]
                for number in reference["catalog_numbers"]
            ],
            ["E", "F"],
        )

    def test_multiple_annotations(self):
        reference = self.get_reference(
            "Dial 1015 (alt. 1), 1015 (alt. 2)"
        )

        self.assert_numbers(
            reference,
            ["1015", "1015"],
        )

        self.assertEqual(
            [
                number["annotations_raw"]
                for number in reference["catalog_numbers"]
            ],
            [["alt. 1"], ["alt. 2"]],
        )

    # ----------------------------------------
    # Slash and mixed catalog references
    # ----------------------------------------

    def test_supported_slash(self):
        reference = self.get_reference(
            "Verve V/V6-8409"
        )

        self.assertEqual(
            reference["catalog_status"],
            "parsed_slash",
        )

        self.assert_numbers(
            reference,
            ["V-8409", "V6-8409"],
        )

        self.assertIs(
            reference["slash_semantics_verified"],
            True,
        )

        self.assertIs(
            reference["slash_identifier_assignment_verified"],
            False,
        )

    def test_vsp_vsps_version_2(self):
        for suffix in ("19", "23", "38", "41", "43"):
            with self.subTest(suffix=suffix):
                reference = self.get_reference(
                    f"Verve VSP/VSPS-{suffix}"
                )

                self.assertEqual(
                    reference["catalog_status"],
                    "parsed_slash",
                )

                self.assert_numbers(
                    reference,
                    [
                        f"VSP-{suffix}",
                        f"VSPS-{suffix}",
                    ],
                )

                self.assertEqual(
                    reference["slash_rule_status"],
                    "applied",
                )

                self.assertEqual(
                    reference["slash_evidence_status"],
                    "supported",
                )

                self.assertIs(
                    reference[
                        "slash_identifier_assignment_verified"
                    ],
                    False,
                )

    def test_vsp_vsps_version_1(self):
        for suffix in ("19", "23", "38", "41", "43"):
            with self.subTest(suffix=suffix):
                reference = self.get_reference(
                    f"Verve VSP/VSPS-{suffix}",
                    self.legacy_rules,
                )

                self.assertEqual(
                    reference["catalog_status"],
                    "deferred",
                )

                self.assertEqual(
                    reference["slash_rule_status"],
                    "candidate_only",
                )

                self.assert_no_numbers(reference)

    def test_mixed_catalog(self):
        reference = self.get_reference(
            "Verve MGV-8001, VSP/VSPS-23"
        )

        self.assertEqual(
            reference["catalog_status"],
            "parsed_multiple",
        )

        self.assertIs(
            reference["mixed_catalog"],
            True,
        )

        self.assert_numbers(
            reference,
            ["MGV-8001", "VSP-23", "VSPS-23"],
        )

        self.assertEqual(
            reference["comma_component_errors"],
            [],
        )

    def test_mixed_catalog_order(self):
        reference = self.get_reference(
            "Verve VSP/VSPS-23, MGV-8001"
        )

        self.assert_numbers(
            reference,
            ["VSP-23", "VSPS-23", "MGV-8001"],
        )

    def test_mixed_catalog_legacy_evidence(self):
        reference = self.get_reference(
            "Verve MGV-8001, VSP/VSPS-23",
            self.legacy_rules,
        )

        self.assertEqual(
            reference["catalog_status"],
            "review_required",
        )

        self.assert_no_numbers(reference)

        self.assertTrue(
            reference["comma_component_errors"]
        )

    def test_unknown_slash_not_adopted(self):
        reference = self.get_reference(
            "Verve VSP/VSPS-99999"
        )

        self.assertIn(
            reference["catalog_status"],
            {"deferred", "review_required"},
        )

        self.assert_no_numbers(reference)

    def test_mixed_catalog_unknown_slash(self):
        reference = self.get_reference(
            "Verve MGV-8001, VSP/VSPS-99999"
        )

        self.assertEqual(
            reference["catalog_status"],
            "review_required",
        )

        self.assert_no_numbers(reference)

    def test_mixed_catalog_invalid_component(self):
        reference = self.get_reference(
            "Verve VSP/VSPS-23, unissued"
        )

        self.assertEqual(
            reference["catalog_status"],
            "review_required",
        )

        self.assert_no_numbers(reference)

    # ----------------------------------------
    # Special reference types
    # ----------------------------------------

    def test_unissued_without_label(self):
        reference = self.get_reference(
            "unissued"
        )

        self.assertEqual(
            reference["catalog_status"],
            "parsed_unissued",
        )

        self.assertEqual(
            reference["reference_kind"],
            "release_status",
        )

        self.assertEqual(
            reference["release_status"],
            "unissued",
        )

        self.assertIsNone(
            reference["label"]
        )

        self.assert_no_numbers(reference)

    def test_unissued_with_label(self):
        reference = self.get_reference(
            "Clef unissued"
        )

        self.assertEqual(
            reference["catalog_status"],
            "parsed_unissued",
        )

        self.assertEqual(
            reference["label"],
            "Clef",
        )

        self.assertEqual(
            reference["release_status"],
            "unissued",
        )

        self.assert_no_numbers(reference)

    def test_rejected_recording(self):
        reference = self.get_reference(
            "rejected"
        )

        self.assertEqual(
            reference["catalog_status"],
            "parsed_rejected",
        )

        self.assertEqual(
            reference["reference_kind"],
            "recording_status",
        )

        self.assertEqual(
            reference["recording_status"],
            "rejected",
        )

        self.assertEqual(
            reference["release_status"],
            "unspecified",
        )

        self.assertIsNone(
            reference["label"]
        )

        self.assert_no_numbers(reference)

    def test_rejected_case_and_whitespace(self):
        reference = self.get_reference(
            " ReJeCtEd "
        )

        self.assertEqual(
            reference["catalog_status"],
            "parsed_rejected",
        )

        self.assertEqual(
            reference["reference_raw"],
            " ReJeCtEd ",
        )

    def test_rejected_with_label_requires_review(self):
        reference = self.get_reference(
            "Savoy rejected"
        )

        self.assertEqual(
            reference["catalog_status"],
            "review_required",
        )

        self.assert_no_numbers(reference)

    def test_rejected_with_number_requires_review(self):
        reference = self.get_reference(
            "Savoy 541 rejected"
        )

        self.assertEqual(
            reference["catalog_status"],
            "review_required",
        )

        self.assert_no_numbers(reference)

    def test_numberless_reference(self):
        reference = self.get_reference(
            "Dial no number"
        )

        self.assertEqual(
            reference["catalog_status"],
            "parsed_numberless",
        )

        self.assertEqual(
            reference["reference_kind"],
            "numberless",
        )

        self.assertEqual(
            reference["catalog_number_presence"],
            "explicitly_absent",
        )

        self.assert_no_numbers(reference)

    def test_title_reference(self):
        reference = self.get_reference(
            "Mercury Jazz Scene"
        )

        self.assertEqual(
            reference["catalog_status"],
            "parsed_title_reference",
        )

        self.assertEqual(
            reference["reference_kind"],
            "title_reference",
        )

        self.assertIs(
            reference["title_reference_identity_verified"],
            False,
        )

        self.assert_no_numbers(reference)

    # ----------------------------------------
    # Reference boundaries and invalid input
    # ----------------------------------------

    def test_semicolon_separated_references(self):
        result = self.parse(
            "Savoy 541; Dial 1015"
        )

        self.assertEqual(
            result["release_parse_status"],
            "parsed",
        )

        self.assertEqual(
            result["release_reference_count"],
            2,
        )

        self.assertEqual(
            [
                reference["label"]
                for reference in result["release_references"]
            ],
            ["Savoy", "Dial"],
        )

    def test_independent_partial_parsing(self):
        result = self.parse(
            "Savoy 541; UnknownLabelXYZ 123"
        )

        self.assertEqual(
            result["release_parse_status"],
            "partially_parsed",
        )

        self.assertEqual(
            result["resolved_reference_count"],
            1,
        )

        self.assertEqual(
            result["unresolved_reference_count"],
            1,
        )

        first, second = result["release_references"]

        self.assert_numbers(
            first,
            ["541"],
        )

        self.assert_no_numbers(second)

    def test_empty_reference_is_preserved(self):
        result = self.parse(
            "Savoy 541;; Dial 1015"
        )

        self.assertEqual(
            result["release_reference_count"],
            3,
        )

        self.assertEqual(
            result["release_parse_status"],
            "partially_parsed",
        )

        reference = result["release_references"][1]

        self.assertEqual(
            reference["reference_raw"],
            "",
        )

        self.assertEqual(
            reference["catalog_status"],
            "review_required",
        )

        self.assert_no_numbers(reference)

    def test_unbalanced_parentheses(self):
        for raw in (
            "Savoy 541 (",
            "Savoy 541 )",
        ):
            with self.subTest(raw=raw):
                result = self.parse(raw)

                self.assertEqual(
                    result["release_parse_status"],
                    "review_required",
                )

                reference = result["release_references"][0]

                self.assertEqual(
                    reference["reference_raw"],
                    raw,
                )

                self.assert_no_numbers(reference)

    def test_semicolon_inside_parentheses(self):
        self.assertEqual(
            split_release_references(
                "Dial 1015 (a;b); Savoy 541"
            ),
            [
                "Dial 1015 (a;b)",
                " Savoy 541",
            ],
        )

    def test_unknown_label(self):
        reference = self.get_reference(
            "UnknownLabelXYZ 123"
        )

        self.assertEqual(
            reference["catalog_status"],
            "review_required",
        )

        self.assert_no_numbers(reference)

    def test_context_reference_not_guessed(self):
        reference = self.get_reference(
            "Savoy 541, Jazz SJL 1177"
        )

        self.assertEqual(
            reference["catalog_status"],
            "review_required",
        )

        self.assertEqual(
            reference["catalog_parse_reason"],
            "Possible abbreviated Savoy Jazz "
            "label in catalog component",
        )

        self.assert_no_numbers(reference)

    # ----------------------------------------
    # Integrity and determinism
    # ----------------------------------------

    def test_original_fields_preserved(self):
        raw = " Savoy 541 ; Dial 1015 "

        recording = self.build_recording(raw)

        result = parse_recording_release(
            recording,
            self.patterns,
            self.rules,
        )

        for key, value in recording.items():
            self.assertEqual(
                result[key],
                value,
            )

        self.assertEqual(
            ";".join(
                reference["reference_raw"]
                for reference in result["release_references"]
            ),
            raw,
        )

    def test_input_not_modified(self):
        recording = self.build_recording(
            "Verve MGV-8001, VSP/VSPS-23"
        )

        snapshot = deepcopy(recording)

        parse_recording_release(
            recording,
            self.patterns,
            self.rules,
        )

        self.assertEqual(
            recording,
            snapshot,
        )

    def test_rules_not_modified(self):
        snapshot = deepcopy(self.rules)

        self.parse(
            "Verve MGV-8001, VSP/VSPS-23"
        )

        self.assertEqual(
            self.rules,
            snapshot,
        )

    def test_deterministic_result(self):
        raw = "Verve MGV-8001, VSP/VSPS-23; Dial 1015"

        self.assertEqual(
            self.parse(raw),
            self.parse(raw),
        )

    def test_results_do_not_share_catalog_numbers(self):
        raw = "Verve MGV-8001, VSP/VSPS-23"

        first = self.get_reference(raw)
        second = self.get_reference(raw)

        first["catalog_numbers"][0][
            "catalog_number_raw"
        ] = "MODIFIED"

        self.assert_numbers(
            second,
            ["MGV-8001", "VSP-23", "VSPS-23"],
        )
