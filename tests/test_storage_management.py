import unittest
import test_storage_import as fixtures
from jdl.storage import import_document, list_sources, list_snapshots, list_documents, activate_document, ManagementError


class ManagementTests(unittest.TestCase):
    setUp = fixtures.ImportTests.setUp
    write = fixtures.ImportTests.write

    def test_activation(self):
        first = import_document(self.db, self.path)
        self.write(2)
        second = import_document(self.db, self.path)
        source = first.source_document_id
        self.assertEqual(len(list_sources(self.db)), 1)
        self.assertEqual(len(list_snapshots(self.db, source)), 1)
        self.assertTrue(activate_document(self.db, source, second.common_json_document_id)['changed'])
        self.assertFalse(activate_document(self.db, source, second.common_json_document_id)['changed'])
        rows = list_documents(self.db, source)
        self.assertEqual([r['active'] for r in rows], [0, 1])
        self.assertNotIn('payload', rows[0])
        with self.assertRaises(ManagementError):
            activate_document(self.db, 'other', 2)

    def test_missing_and_invalid_document(self):
        first = import_document(self.db, self.path)
        before = list_sources(self.db)
        for number in (0, True, 2**63, 999):
            with self.assertRaises(ManagementError):
                activate_document(self.db, first.source_document_id, number)
        self.assertEqual(list_sources(self.db), before)
