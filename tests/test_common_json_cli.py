"""Common JSON cli tests."""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from common_json.__main__ import generate, main, read_document
from common_json.source_config import SourceConfig
from common_json.errors import CommonJSONError
from common_json.serialization import check
from common_json.reconstruct import reconstruct
from bs4 import BeautifulSoup
from bs4.element import AttributeValueList
from common_json.adapters.existing_datasets import normalize_existing_datasets
from common_json.errors import SerializationError
from common_json.serialization import canonical, check
from common_json.transform import transform_session_recording
from common_json_fixtures import SessionRecordingFixture, ReviewFixture

class CLITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture = ReviewFixture(); fixture.setUp()
        cls.document = fixture.convert()

    @staticmethod
    def arguments(html, output, *, standard_only=True):
        return ['generate', '--html', str(html), '--document-key', 'sample-doc',
                '--name', 'Sample Discography', '--subject-key', 'sample-artist',
                '--subject-name', 'Sample Artist', '--subject-type', 'artist',
                '--source-url', 'https://example.invalid/discography/',
                *(['--standard-only'] if standard_only else []), str(output)]

    def test_workflow(self):
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(io.StringIO()):
            html = Path(directory) / 'sample.html'
            source = Path(directory) / 'common.json'
            output = Path(directory) / 'restored.json'
            with patch('common_json.__main__.generate', return_value=self.document):
                self.assertEqual(main(self.arguments(html, source)), 0)
            self.assertEqual(main(['validate', str(source)]), 0)
            self.assertEqual(main(['reconstruct', str(source), str(output)]), 0)
            check(read_document(source), self.document, 'saved document')
            check(read_document(output), reconstruct(self.document), 'restored datasets')

    def test_no_overwrite(self):
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stderr(io.StringIO()):
            path = Path(directory) / 'existing.json'
            path.write_bytes(b'protected')
            with patch('common_json.__main__.generate') as mocked:
                self.assertEqual(main(self.arguments(Path(directory) / 'sample.html', path)), 1)
                mocked.assert_not_called()
            self.assertEqual(path.read_bytes(), b'protected')

    def test_duplicate_keys(self):
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stderr(io.StringIO()):
            path = Path(directory) / 'invalid.json'
            path.write_text('{"x":1,"x":2}', encoding='utf-8')
            self.assertEqual(main(['validate', str(path)]), 1)

    def test_explicit_source(self):
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(io.StringIO()):
            html = Path(directory) / 'sample.html'
            path = Path(directory) / 'common.json'
            with patch('common_json.__main__.generate', return_value=self.document) as mocked:
                self.assertEqual(main(self.arguments(html, path)), 0)
                mocked.assert_called_once_with(SourceConfig('sample-doc', 'sample-doc',
                    'Sample Discography', 'sample-artist', 'Sample Artist', 'artist', html,
                    'https://example.invalid/discography/'), standard_only=True)

    def test_unknown_source(self):
        with contextlib.redirect_stderr(io.StringIO()), patch('common_json.__main__.generate') as mocked:
            with self.assertRaises(SystemExit) as caught:
                main(['generate', '--source', 'unknown', 'unused.json'])
            self.assertEqual(caught.exception.code, 2)
            mocked.assert_not_called()

    def test_invalid_metadata(self):
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stderr(io.StringIO()):
            path = Path(directory) / 'common.json'
            for key, value in [('--document-key', '../bad'), ('--subject-key', 'BAD'),
                               ('--name', ' '), ('--subject-name', ' '),
                               ('--source-url', 'file:///tmp/input.html'),
                               ('--source-url', 'https://user:secret@example.invalid/')]:
                with self.subTest(key=key, value=value), patch('common_json.__main__.generate') as mocked:
                    args = self.arguments(Path(directory) / 'sample.html', path)
                    args[args.index(key) + 1] = value
                    self.assertEqual(main(args), 1)
                    mocked.assert_not_called()
                    self.assertFalse(path.exists())

    def test_missing_input(self):
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stderr(io.StringIO()):
            path = Path(directory) / 'common.json'
            self.assertEqual(main(self.arguments(Path(directory) / 'missing.html', path)), 1)
            self.assertFalse(path.exists())

    def test_generation_uses_explicit_bytes_and_detects_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            html = Path(directory) / 'sample.html'
            html.write_bytes(b'fixture')
            source = SourceConfig('sample-doc', 'sample-doc', 'Sample Discography',
                                  'sample-artist', 'Sample Artist', 'artist', html,
                                  'https://example.invalid/discography/')
            with patch('common_json.generation.generate_document', return_value=self.document) as mocked:
                self.assertIs(generate(source), self.document)
                mocked.assert_called_once_with(b'fixture', source, standard_only=False)
            def mutate(*args, **kwargs):
                html.write_bytes(b'changed')
                return self.document
            with patch('common_json.generation.generate_document', side_effect=mutate):
                with self.assertRaisesRegex(CommonJSONError, 'Source changed'):
                    generate(source)

class AdapterTests(unittest.TestCase):
    def test_analysis_builders_require_explicit_sessions(self):
        from jdl.catalog.parse_catalog_slashes import build_results
        from jdl.catalog.parse_catalog_title_references import build_numberless_results
        from jdl.linking.integrate_recording_releases import build_recording_results
        for builder in (build_results, build_numberless_results, build_recording_results):
            with self.subTest(builder=builder.__name__):
                with self.assertRaises(TypeError):
                    builder()
                with self.assertRaises(ValueError):
                    builder(sessions=None)
                self.assertEqual(builder(sessions=[]), [])

    def test_real_bs4_container(self):
        classes = BeautifulSoup('<p class="date date x"></p>', 'html.parser').p['class']
        self.assertIs(type(classes), AttributeValueList)
        result = normalize_existing_datasets({'classes': classes})
        self.assertIs(type(result['classes']), list)
        check(result, {'classes': ['date', 'date', 'x']}, 'classes')
        result['classes'].append('new')
        self.assertEqual(classes, ['date', 'date', 'x'])

    def test_unknown_types(self):
        class OtherList(list):
            pass
        for value in [(1,), OtherList(), {1: 'x'}, float('nan'), '\ud800']:
            with self.subTest(value=repr(value)), self.assertRaises(SerializationError):
                normalize_existing_datasets({'x': value})

    def test_cycle(self):
        value = []
        value.append(value)
        with self.assertRaises(SerializationError):
            normalize_existing_datasets(value)

    def test_shared_values(self):
        value = AttributeValueList(['x'])
        result = normalize_existing_datasets([value, value])
        self.assertIsNot(result[0], result[1])
        self.assertIsNot(result[0], value)

    def test_strict_serializer_unchanged(self):
        with self.assertRaises(SerializationError):
            canonical(AttributeValueList(['x']))

    def test_transform_boundary(self):
        fixture = SessionRecordingFixture()
        fixture.setUp()
        data = fixture.data
        classes = AttributeValueList(['date', 'date'])
        data['sessions'][0]['blocks'][0]['classes'] = classes
        result = transform_session_recording(data, raw=b'fixture', document_key='fixture', name='Fixture')
        self.assertIs(type(result['metadata_blocks'][0]['classes']), list)
        self.assertIs(data['sessions'][0]['blocks'][0]['classes'], classes)
        self.assertEqual(classes, ['date', 'date'])
