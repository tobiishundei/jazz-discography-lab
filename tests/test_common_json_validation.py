"""Common JSON validation tests."""
import copy
import unittest
from common_json.validation import validate
from common_json.errors import CommonJSONError
from common_json.serialization import check
from common_json.validation.identifiers import validate_identifiers
from common_json.validation.link_occurrences import validate_link_occurrences
from common_json.validation.link_summaries import validate_link_summaries
from common_json.validation.references import validate_references
from common_json.identifiers import identifier, decode
from common_json_fixtures import ReviewFixture

class ValidationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture = ReviewFixture(); fixture.setUp()
        cls.document = fixture.convert()

    def test_valid(self):
        before = copy.deepcopy(self.document)
        self.assertEqual(set(validate(self.document)), {'identifiers','references','link_occurrences','link_summaries','review_positions'})
        check(before, self.document, 'validation nonmutation')

    def test_counts(self):
        doc = copy.deepcopy(self.document)
        doc['quality']['collection_counts']['recordings'] += 1
        with self.assertRaises(CommonJSONError): validate(doc)

    def test_multiple_snapshots(self):
        doc = copy.deepcopy(self.document)
        doc['source_snapshots'].append(copy.deepcopy(doc['source_snapshots'][0]))
        with self.assertRaises(CommonJSONError): validate(doc)

class IdentifierAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture = ReviewFixture()
        fixture.setUp()
        cls.document = fixture.convert()

    def test_valid(self):
        counts = validate_identifiers(self.document)
        self.assertGreater(counts['recording'], 0)

    def test_duplicate(self):
        doc = copy.deepcopy(self.document)
        doc['sessions'].append(copy.deepcopy(doc['sessions'][0]))
        with self.assertRaises(CommonJSONError):
            validate_identifiers(doc)

    def test_wrong_namespace(self):
        doc = copy.deepcopy(self.document)
        doc['sessions'][0]['session_id'] = doc['sources'][0]['source_document_id']
        with self.assertRaises(CommonJSONError):
            validate_identifiers(doc)

    def test_noncanonical(self):
        doc = copy.deepcopy(self.document)
        doc['sessions'][0]['session_id'] += ':'
        with self.assertRaises(CommonJSONError):
            validate_identifiers(doc)

    def test_nonmutation(self):
        before = copy.deepcopy(self.document)
        validate_identifiers(self.document)
        check(before, self.document, 'audit input')

class LinkOccurrenceAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture = ReviewFixture()
        fixture.setUp()
        cls.document = fixture.convert()

    def test_valid(self):
        self.assertGreater(validate_link_occurrences(self.document)['occurrences'], 0)

    def test_duplicate_origin(self):
        doc = copy.deepcopy(self.document)
        doc['recording_release_links'].append(copy.deepcopy(doc['recording_release_links'][0]))
        with self.assertRaises(CommonJSONError):
            validate_link_occurrences(doc)

    def test_candidate_count(self):
        doc = copy.deepcopy(self.document)
        row = next(w['candidate_evidence'] for w in doc['recording_release_links'] if w['record_kind'] == 'candidate_evidence')
        row['exact_candidate_count'] += 1
        with self.assertRaises(CommonJSONError):
            validate_link_occurrences(doc)

    def test_integrated_copy(self):
        doc = copy.deepcopy(self.document)
        row = next(w['integrated_link_result'] for w in doc['recording_release_links'] if w['record_kind'] == 'integrated_link_result')
        row['link_reason'] = 'conflicting evidence'
        with self.assertRaises(CommonJSONError):
            validate_link_occurrences(doc)

    def test_nonmutation(self):
        before = copy.deepcopy(self.document)
        validate_link_occurrences(self.document)
        check(before, self.document, 'audit input')

class SummaryAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture = ReviewFixture()
        fixture.setUp()
        cls.document = fixture.convert()

    def test_valid(self):
        self.assertGreater(validate_link_summaries(self.document)['summary_objects'], 0)

    def test_summary(self):
        doc = copy.deepcopy(self.document)
        doc['recordings'][0]['release_link_summary']['link_count'] += 1
        with self.assertRaises(CommonJSONError):
            validate_link_summaries(doc)

    def test_reverse_count(self):
        doc = copy.deepcopy(self.document)
        row = next(w['reverse_index'] for w in doc['recording_release_links'] if w['record_kind'] == 'reverse_index')
        row['recording_link_count'] += 1
        with self.assertRaises(CommonJSONError):
            validate_link_summaries(doc)

    def test_nested_position(self):
        doc = copy.deepcopy(self.document)
        row = next(w for w in doc['recording_release_links'] if w['record_kind'] == 'integrated_link_result')
        row['origin']['positions'][2] += 10
        with self.assertRaises(CommonJSONError):
            validate_link_summaries(doc)

    def test_nonmutation(self):
        before = copy.deepcopy(self.document)
        validate_link_summaries(self.document)
        check(before, self.document, 'audit input')

class ReferenceAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture = ReviewFixture()
        fixture.setUp()
        cls.document = fixture.convert()

    def test_valid(self):
        self.assertGreater(validate_references(self.document)['coordinate_checks'], 0)

    def test_dangling(self):
        doc = copy.deepcopy(self.document)
        row = doc['metadata_blocks'][0]
        parts = decode(row['session_id'])[1]
        row['session_id'] = identifier('session', *parts[:-1], 'missing-session')
        with self.assertRaises(CommonJSONError):
            validate_references(doc)

    def test_coordinate(self):
        doc = copy.deepcopy(self.document)
        doc['recordings'][0]['row_number'] += 1
        with self.assertRaises(CommonJSONError):
            validate_references(doc)

    def test_duplicate(self):
        doc = copy.deepcopy(self.document)
        doc['sessions'].append(copy.deepcopy(doc['sessions'][0]))
        with self.assertRaises(CommonJSONError):
            validate_references(doc)

    def test_nonmutation(self):
        before = copy.deepcopy(self.document)
        validate_references(self.document)
        check(before, self.document, 'audit input')
