import json
import tempfile
import unittest
from pathlib import Path
from contextlib import closing
from unittest.mock import patch
from common_json_fixtures import ReviewFixture
from jdl.storage import *


class ImportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root / 'test.db'
        initialize_database(self.db)
        f = ReviewFixture(); f.setUp()
        self.document = f.convert()
        self.document['source_snapshots'][0]['media_type'] = 'text/html'
        self.path = self.root / 'input.json'
        self.write()

    def write(self, indent=None):
        self.path.write_bytes(json.dumps(self.document, ensure_ascii=False, indent=indent).encode('utf-8'))

    def test_import_duplicate_and_history(self):
        first = import_document(self.db, self.path)
        self.assertEqual(first.status, 'imported_new_source', first)
        before = self.db.read_bytes()
        self.assertEqual(import_document(self.db, self.path).status, 'skipped_duplicate')
        self.assertEqual(before, self.db.read_bytes())
        self.write(2)
        second = import_document(self.db, self.path)
        self.assertEqual(second.status, 'imported_new_document')
        self.assertFalse(second.active)
        with closing(connect_database(self.db)) as db:
            self.assertEqual(db.execute('SELECT payload FROM common_json_documents WHERE common_json_document_id=2').fetchone()[0].encode(), self.path.read_bytes())

    def test_invalid(self):
        for raw in (b'\xff', b'\xef\xbb\xbf{}', b'{"a":1,"a":2}', b'{"a":NaN}', b'{"a":1e999}', b'[]'):
            with self.subTest(raw=raw):
                self.path.write_bytes(raw)
                self.assertEqual(import_document(self.db, self.path).status, 'rejected_invalid')
        self.assertEqual(get_database_status(self.db)['counts']['source_documents'], 0)

    def test_unsupported(self):
        self.document['schema_version'] = '9.0.0'; self.write()
        self.assertEqual(import_document(self.db, self.path).status, 'rejected_unsupported')

    def test_conflict(self):
        self.assertEqual(import_document(self.db, self.path).status, 'imported_new_source')
        self.document['sources'][0]['name'] = 'Different'; self.write()
        self.assertEqual(import_document(self.db, self.path).status, 'rejected_conflict')

    def test_rollback(self):
        from jdl.storage import importer
        original = importer._register
        def fail(*args):
            original(*args)
            raise StorageError('Injected failure')
        with patch.object(importer, '_register', fail):
            self.assertEqual(import_document(self.db, self.path).status, 'failed_storage')
        self.assertEqual(list_sources(self.db), [])

    def test_batch(self):
        result = import_documents(self.db, [self.root/'missing', self.path, self.path])
        self.assertEqual([r.status for r in result.results], ['rejected_invalid', 'imported_new_source', 'skipped_duplicate'])
        self.assertEqual(result.exit_code, 1)

    def test_surrogates(self):
        for raw in (b'{"\\ud800":1}', b'{"x":["\\udfff"]}'):
            self.path.write_bytes(raw)
            self.assertEqual(import_document(self.db, self.path).status, 'rejected_invalid')

    def test_internal_validator_error(self):
        with patch('jdl.storage.document_input.validate', side_effect=ValueError('internal')):
            result = import_documents(self.db, [self.path, self.path])
        self.assertEqual(result.exit_code, 4)
        self.assertEqual(len(result.not_processed), 2)
        self.assertEqual(list_sources(self.db), [])

    def test_payload_corruption_stops_batch(self):
        first = import_document(self.db, self.path)
        self.assertEqual(first.status, 'imported_new_source')
        with closing(connect_database(self.db, read_only=False)) as db:
            db.execute('UPDATE common_json_documents SET payload_sha256=?', ('0'*64,))
            # Preserve the lookup hash but alter the payload without changing its size.
            db.execute('UPDATE common_json_documents SET payload_sha256=?, payload=replace(payload, ?, ?)', (first.payload_sha256, 'Fixture', 'FixturE'))
        result = import_documents(self.db, [self.path, self.path])
        self.assertEqual(result.exit_code, 3)
        self.assertEqual(result.results[0].status, 'failed_storage')
        self.assertEqual(result.not_processed, [str(self.path)])

    def test_byte_preservation_crlf(self):
        self.write(2)
        raw = b' \r\n' + self.path.read_bytes().replace(b'\n', b'\r\n') + b'\r\n'
        self.path.write_bytes(raw)
        first = import_document(self.db, self.path)
        self.assertEqual(first.status, 'imported_new_source')
        with closing(connect_database(self.db)) as db:
            self.assertEqual(db.execute('SELECT payload FROM common_json_documents').fetchone()[0].encode(), raw)

    def test_storage_metadata_bounds(self):
        for value in (-1, 2**63, True):
            self.document['source_snapshots'][0]['content_size_bytes'] = value
            self.write()
            self.assertEqual(import_document(self.db, self.path).status, 'rejected_invalid')
        self.assertEqual(list_sources(self.db), [])
