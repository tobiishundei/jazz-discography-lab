"""Common JSON reconstruction tests."""
import copy
import unittest
from common_json.reconstruct import reconstruct
from common_json.errors import CommonJSONError
from common_json.serialization import check
from common_json_fixtures import ReviewFixture

class ReconstructionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture = ReviewFixture()
        fixture.setUp()
        cls.data = fixture.data
        cls.document = fixture.convert()

    def test_roundtrip(self):
        check(reconstruct(self.document), self.data, 'public reconstruction')

    def test_independence(self):
        before = copy.deepcopy(self.document)
        result = reconstruct(self.document)
        result['sessions'].clear()
        check(self.document, before, 'document unchanged')
        check(reconstruct(self.document), self.data, 'independent result')

    def test_partial_scope(self):
        doc = copy.deepcopy(self.document)
        doc['manifest']['dataset_scope'].pop()
        with self.assertRaises(CommonJSONError):
            reconstruct(doc)

    def test_multiple_snapshots(self):
        doc = copy.deepcopy(self.document)
        doc['source_snapshots'].append(copy.deepcopy(doc['source_snapshots'][0]))
        with self.assertRaises(CommonJSONError):
            reconstruct(doc)

    def test_snapshot_parent(self):
        doc = copy.deepcopy(self.document)
        doc['source_snapshots'][0]['source_document_id'] = 'jdl:v1:source_document:other'
        with self.assertRaises(CommonJSONError):
            reconstruct(doc)

    def test_invalid_structure(self):
        doc = copy.deepcopy(self.document)
        del doc['schema_version']
        with self.assertRaises(CommonJSONError):
            reconstruct(doc)

    def test_collection_counts(self):
        doc = copy.deepcopy(self.document)
        doc['quality']['collection_counts']['recordings'] += 1
        with self.assertRaises(CommonJSONError):
            reconstruct(doc)

    def test_integrated_evidence_conflict(self):
        doc = copy.deepcopy(self.document)
        row = next(x for x in doc['recording_release_links']
                   if x['record_kind'] == 'integrated_link_result')
        row['integrated_link_result']['link_reason'] += ' altered'
        with self.assertRaises(CommonJSONError):
            reconstruct(doc)

    def test_wrong_source_identity(self):
        doc = copy.deepcopy(self.document)
        doc['sources'][0]['source_document_id'] = 'jdl:v1:source_document:other'
        with self.assertRaises(CommonJSONError):
            reconstruct(doc)

    def test_failure_nonmutation(self):
        doc = copy.deepcopy(self.document)
        doc['quality']['collection_counts']['sessions'] += 1
        before = copy.deepcopy(doc)
        with self.assertRaises(CommonJSONError):
            reconstruct(doc)
        check(doc, before, 'failed reconstruction input unchanged')
