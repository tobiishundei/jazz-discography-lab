import unittest
from copy import deepcopy
from jdl.linking.integrate_recording_releases import (
    integrate_recordings,
    iter_references,
    iter_links,
    restore_original_recording,
    build_release_reverse_index,
    build_unique_index,
    validate_release_targets,
    RECORDING_IDENTITY_FIELDS,
)
from jdl.linking.link_recording_releases import (
    link_numbered_reference,
    link_special_reference,
)
from jdl.linking.link_recording_releases import (
    link_numbered_reference,
    link_special_reference,
    get_unlinked_special_releases,
)


def make_fixture():
    identity = {
        "source_id": "test-session",
        "block_number": 3,
        "table_number": 1,
        "row_number": 1,
    }

    number = {
        "catalog_number_raw": "541",
        "region_raw": None,
        "annotations_raw": [],
    }

    reference = {
        **identity,
        "reference_number": 1,
        "reference_raw": "Savoy 541",
        "catalog_status": "parsed_single",
        "label": "Savoy",
        "catalog_numbers": [number],
        "catalog_count": 1,
    }

    recording = {
        **identity,
        "title_raw": "Test Recording",
        "matrix_raw": "TEST-1",
        "releases_raw": "Savoy 541",
        "release_field_status": "text",
        "release_references": [reference],
    }

    release = {
        "source_id": "test-session",
        "block_number": 4,
        "line_number": 1,
        "part_number": 1,
        "number_index": 1,
        "label": "Savoy",
        **number,
    }

    candidate = {
        **release,
        "same_session": True,
        "region_status": "equal",
        "annotation_status": "equal",
    }

    entry = {
        **identity,
        "reference_number": 1,
        "number_index": 1,
        "reference_raw": "Savoy 541",
        "catalog_status": "parsed_single",
        "label": "Savoy",
        **number,
        "session_candidates": [candidate],
        "cross_session_candidates": [],
    }

    link = link_numbered_reference(entry)

    return recording, link, release


class RecordingReleaseIntegrationTests(unittest.TestCase):

    def setUp(self):
        self.recording, self.link, self.release = make_fixture()

    def integrate(self):
        return integrate_recordings(
            [self.recording],
            [self.link],
            [],
        )

    def test_single_recording_integration(self):
        results = self.integrate()

        self.assertEqual(len(results), 1)
        self.assertEqual(
            results[0]["release_link_summary"]["link_count"],
            1,
        )
        self.assertEqual(
            list(iter_links(results)),
            [self.link],
        )

    def test_original_recording_reconstructable(self):
        result = self.integrate()[0]

        self.assertEqual(
            restore_original_recording(result),
            self.recording,
        )

    def test_inputs_unchanged(self):
        original = deepcopy((self.recording, self.link))

        self.integrate()

        self.assertEqual(
            (self.recording, self.link),
            original,
        )

    def test_output_objects_independent(self):
        results = self.integrate()

        reference = results[0]["release_references"][0]
        reference["release_links"][0]["label"] = "Changed"

        self.assertEqual(self.link["label"], "Savoy")

    def test_missing_numbered_link_rejected(self):
        with self.assertRaises(ValueError):
            integrate_recordings(
                [self.recording],
                [],
                [],
            )

    def test_duplicate_numbered_link_rejected(self):
        with self.assertRaises(ValueError):
            integrate_recordings(
                [self.recording],
                [self.link, deepcopy(self.link)],
                [],
            )

    def test_unused_numbered_link_rejected(self):
        extra = {
            **deepcopy(self.link),
            "row_number": 99,
        }

        with self.assertRaises(ValueError):
            integrate_recordings(
                [self.recording],
                [self.link, extra],
                [],
            )

    def test_catalog_mismatch_rejected(self):
        self.link["catalog_number_raw"] = "999"

        with self.assertRaises(ValueError):
            self.integrate()

    def test_reference_raw_mismatch_rejected(self):
        self.link["reference_raw"] = "Different source"

        with self.assertRaises(ValueError):
            self.integrate()

    def test_duplicate_recording_identity_rejected(self):
        with self.assertRaises(ValueError):
            build_unique_index(
                [self.recording, deepcopy(self.recording)],
                RECORDING_IDENTITY_FIELDS,
            )

    def test_dash_and_empty_fields_remain_unlinked(self):
        for status, raw in (
            ("dash", "-"),
            ("empty", ""),
        ):
            with self.subTest(status=status):
                recording = {
                    **self.recording,
                    "release_field_status": status,
                    "releases_raw": raw,
                    "release_references": [],
                }

                result = integrate_recordings(
                    [recording],
                    [],
                    [],
                )[0]

                self.assertEqual(
                    result["release_link_summary"]["link_count"],
                    0,
                )
                self.assertEqual(result["releases_raw"], raw)

    def test_reverse_index_preserves_adopted_link(self):
        reverse = build_release_reverse_index(self.integrate())

        self.assertEqual(len(reverse), 1)
        self.assertEqual(
            reverse[0]["release_identity"],
            ["test-session", 4, 1, 1, 1],
        )
        self.assertEqual(reverse[0]["recording_link_count"], 1)
        self.assertTrue(
            reverse[0]["recording_links"][0]
            ["source_link_adopted"]
        )

    def test_reverse_index_preserves_review_candidates(self):
        entry = deepcopy(self.link)

        second = {
            **entry["session_candidates"][0],
            "line_number": 2,
        }

        entry["session_candidates"].append(second)

        link = link_numbered_reference(entry)

        results = integrate_recordings(
            [self.recording],
            [link],
            [],
        )

        reverse = build_release_reverse_index(results)

        self.assertEqual(len(reverse), 2)

        for target in reverse:
            for item in target["recording_links"]:
                self.assertTrue(item["review_required"])
                self.assertFalse(item["source_link_adopted"])

    def test_release_target_validation(self):
        results = self.integrate()

        self.assertTrue(
            validate_release_targets(
                results,
                [self.release],
                [],
            )
        )
        self.assertFalse(
            validate_release_targets(results, [], [])
        )

    def test_special_status_integration(self):
        reference = self.recording["release_references"][0]

        reference.update({
            "catalog_status": "parsed_unissued",
            "reference_raw": "unissued",
            "label": None,
            "catalog_numbers": [],
            "catalog_count": 0,
            "release_status": "unissued",
        })

        self.recording["releases_raw"] = "unissued"

        link = link_special_reference(reference, [])

        results = integrate_recordings(
            [self.recording],
            [],
            [link],
        )

        self.assertEqual(
            results[0]["release_link_summary"]
            ["status_only_count"],
            1,
        )
        self.assertEqual(
            build_release_reverse_index(results),
            [],
        )

    def test_deterministic_integration(self):
        first = self.integrate()
        second = self.integrate()

        self.assertEqual(first, second)
        self.assertEqual(
            list(iter_references(first)),
            list(iter_references(second)),
        )
        self.assertEqual(
            build_release_reverse_index(first),
            build_release_reverse_index(second),
        )


def make_candidate(**overrides):
    return {
        "source_id": "test-session",
        "block_number": 4,
        "line_number": 1,
        "part_number": 1,
        "number_index": 1,
        "label": "Savoy",
        "catalog_number_raw": "541",
        "region_raw": None,
        "annotations_raw": [],
        "same_session": True,
        "region_status": "equal",
        "annotation_status": "equal",
        **overrides,
    }


def make_entry(candidates=None, **overrides):
    return {
        "source_id": "test-session",
        "block_number": 3,
        "table_number": 1,
        "row_number": 1,
        "reference_number": 1,
        "number_index": 1,
        "label": "Savoy",
        "catalog_number_raw": "541",
        "region_raw": None,
        "annotations_raw": [],
        "reference_raw": "Savoy 541",
        "catalog_status": "parsed_single",
        "session_candidates": (
            [make_candidate()]
            if candidates is None
            else candidates
        ),
        "cross_session_candidates": [],
        **overrides,
    }


def make_special_reference(status, **overrides):
    return {
        "source_id": "test-session",
        "block_number": 3,
        "table_number": 1,
        "row_number": 1,
        "reference_number": 1,
        "catalog_status": status,
        "label": "Black Deuce",
        "reference_raw": "Black Deuce unnumbered",
        "numberless_notation_raw": "unnumbered",
        **overrides,
    }


def make_special_release(**overrides):
    return {
        "source_id": "test-session",
        "block_number": 4,
        "line_number": 1,
        "part_number": 1,
        "catalog_status": "parsed_numberless",
        "label": "Black Deuce",
        "numberless_notation_raw": "unnumbered",
        **overrides,
    }


class ReleaseLinkTests(unittest.TestCase):

    def test_unique_exact_candidate(self):
        result = link_numbered_reference(make_entry())

        self.assertEqual(
            result["link_status"],
            "linked_exact",
        )
        self.assertTrue(result["source_link_adopted"])
        self.assertEqual(result["adopted_candidate_count"], 1)

    def test_multiple_exact_candidates(self):
        entry = make_entry([
            make_candidate(),
            make_candidate(line_number=2),
        ])

        result = link_numbered_reference(entry)

        self.assertEqual(
            result["link_status"],
            "review_multiple_exact",
        )
        self.assertEqual(result["link_candidate_count"], 2)
        self.assertFalse(result["source_link_adopted"])
        self.assertEqual(result["adopted_candidates"], [])

    def test_missing_recording_region(self):
        entry = make_entry([
            make_candidate(
                region_raw="E",
                region_status="one_side_missing",
            ),
        ])

        result = link_numbered_reference(entry)

        self.assertEqual(
            result["link_status"],
            "linked_region_missing",
        )
        self.assertIsNone(result["region_raw"])
        self.assertTrue(result["source_link_adopted"])

    def test_missing_release_region(self):
        entry = make_entry(
            [
                make_candidate(
                    region_status="one_side_missing",
                ),
            ],
            region_raw="E",
        )

        result = link_numbered_reference(entry)

        self.assertEqual(
            result["link_status"],
            "linked_region_missing",
        )

    def test_conflicting_regions(self):
        entry = make_entry(
            [
                make_candidate(
                    region_raw="F",
                    region_status="different",
                ),
            ],
            region_raw="E",
        )

        result = link_numbered_reference(entry)

        self.assertEqual(
            result["link_status"],
            "review_session_candidates",
        )
        self.assertFalse(result["source_link_adopted"])

    def test_conflicting_annotations(self):
        entry = make_entry(
            [
                make_candidate(
                    annotations_raw=["alt. 2"],
                    annotation_status="different",
                ),
            ],
            annotations_raw=["alt. 1"],
        )

        result = link_numbered_reference(entry)

        self.assertFalse(result["source_link_adopted"])

    def test_missing_annotation_not_adopted(self):
        entry = make_entry([
            make_candidate(
                annotations_raw=["alt. 1"],
                annotation_status="one_side_missing",
            ),
        ])

        result = link_numbered_reference(entry)

        self.assertFalse(result["source_link_adopted"])

    def test_exact_candidate_preferred(self):
        entry = make_entry([
            make_candidate(),
            make_candidate(
                line_number=2,
                annotations_raw=["alt. 1"],
                annotation_status="one_side_missing",
            ),
        ])

        result = link_numbered_reference(entry)

        self.assertEqual(result["link_status"], "linked_exact")
        self.assertEqual(result["link_candidate_count"], 1)
        self.assertEqual(len(result["session_candidates"]), 2)

    def test_multiple_missing_region_candidates(self):
        entry = make_entry([
            make_candidate(
                region_raw="E",
                region_status="one_side_missing",
            ),
            make_candidate(
                line_number=2,
                region_raw="F",
                region_status="one_side_missing",
            ),
        ])

        result = link_numbered_reference(entry)

        self.assertFalse(result["source_link_adopted"])
        self.assertEqual(result["link_candidate_count"], 2)

    def test_different_label_not_adopted(self):
        entry = make_entry([
            make_candidate(label="Dial"),
        ])

        result = link_numbered_reference(entry)

        self.assertFalse(result["source_link_adopted"])

    def test_different_catalog_not_adopted(self):
        entry = make_entry([
            make_candidate(catalog_number_raw="542"),
        ])

        result = link_numbered_reference(entry)

        self.assertFalse(result["source_link_adopted"])

    def test_cross_session_candidate(self):
        entry = make_entry(
            [],
            cross_session_candidates=[
                make_candidate(
                    source_id="other-session",
                    same_session=False,
                ),
            ],
        )

        result = link_numbered_reference(entry)

        self.assertEqual(
            result["link_status"],
            "review_cross_session",
        )
        self.assertFalse(result["source_link_adopted"])

    def test_unmatched_reference(self):
        result = link_numbered_reference(make_entry([]))

        self.assertEqual(result["link_status"], "unmatched")
        self.assertEqual(result["link_candidate_count"], 0)
        self.assertTrue(result["review_required"])

    def test_numbered_input_unchanged(self):
        entry = make_entry()
        original = deepcopy(entry)

        link_numbered_reference(entry)

        self.assertEqual(entry, original)

    def test_candidate_objects_independent(self):
        entry = make_entry()
        result = link_numbered_reference(entry)

        result["adopted_candidates"][0]["label"] = "Changed"

        self.assertEqual(
            result["link_candidates"][0]["label"],
            "Savoy",
        )
        self.assertEqual(
            entry["session_candidates"][0]["label"],
            "Savoy",
        )

    def test_no_external_verification_inferred(self):
        result = link_numbered_reference(make_entry())

        for field in (
            "external_identity_verified",
            "physical_release_verified",
            "recording_assignment_verified",
        ):
            with self.subTest(field=field):
                self.assertIs(result[field], False)

    def test_numberless_candidates_not_adopted(self):
        reference = make_special_reference("parsed_numberless")

        result = link_special_reference(
            reference,
            [
                make_special_release(),
                make_special_release(line_number=2),
                make_special_release(line_number=3),
            ],
        )

        self.assertEqual(
            result["link_status"],
            "review_multiple_numberless",
        )
        self.assertEqual(result["link_candidate_count"], 3)
        self.assertFalse(result["source_link_adopted"])

    def test_single_numberless_candidate_not_adopted(self):
        result = link_special_reference(
            make_special_reference("parsed_numberless"),
            [make_special_release()],
        )

        self.assertFalse(result["source_link_adopted"])
        self.assertTrue(result["review_required"])

    def test_numberless_cross_session_not_adopted(self):
        result = link_special_reference(
            make_special_reference("parsed_numberless"),
            [
                make_special_release(
                    source_id="other-session",
                ),
            ],
        )

        self.assertEqual(result["link_status"], "unmatched")

    def test_unique_title_reference(self):
        reference = make_special_reference(
            "parsed_title_reference",
            label="Mercury",
            title_reference_raw="Jazz Scene",
        )

        release = make_special_release(
            catalog_status="parsed_title_reference",
            label="Mercury",
            title_reference_raw="Jazz Scene",
        )

        result = link_special_reference(reference, [release])

        self.assertEqual(
            result["link_status"],
            "linked_title_reference",
        )
        self.assertTrue(result["source_link_adopted"])
        self.assertFalse(result["physical_release_verified"])

    def test_multiple_title_references(self):
        reference = make_special_reference(
            "parsed_title_reference",
            label="Mercury",
            title_reference_raw="Jazz Scene",
        )

        release = make_special_release(
            catalog_status="parsed_title_reference",
            label="Mercury",
            title_reference_raw="Jazz Scene",
        )

        result = link_special_reference(
            reference,
            [release, {**release, "line_number": 2}],
        )

        self.assertEqual(
            result["link_status"],
            "review_multiple_title_reference",
        )
        self.assertFalse(result["source_link_adopted"])

    def test_unissued_is_release_status_only(self):
        result = link_special_reference(
            make_special_reference(
                "parsed_unissued",
                release_status="unissued",
            ),
            [],
        )

        self.assertEqual(
            result["link_status"],
            "release_status_only",
        )
        self.assertEqual(result["link_candidates"], [])
        self.assertFalse(result["review_required"])

    def test_rejected_is_recording_status_only(self):
        result = link_special_reference(
            make_special_reference(
                "parsed_rejected",
                recording_status="rejected",
            ),
            [],
        )

        self.assertEqual(
            result["link_status"],
            "recording_status_only",
        )
        self.assertEqual(result["link_candidates"], [])
        self.assertFalse(result["source_link_adopted"])

    def test_unlinked_special_release_preserved(self):
        releases = [
            make_special_release(),
            make_special_release(
                line_number=2,
                label="Dial",
                numberless_notation_raw="no number",
            ),
        ]

        result = link_special_reference(
            make_special_reference("parsed_numberless"),
            releases,
        )

        unlinked = get_unlinked_special_releases(
            releases,
            [result],
        )

        self.assertEqual(unlinked, [releases[1]])
