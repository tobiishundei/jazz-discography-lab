"""Common JSON foundation tests."""
import unittest
from common_json.identifiers import identifier, decode, REGISTRY
from common_json.serialization import canonical, check
from common_json.errors import IdentifierError, SerializationError
import copy
import json
import tempfile
from pathlib import Path
from common_json.schema import load_schema, validate_structure, SchemaError
from common_json.errors import SerializationError

H = 'a' * 64

class IdentifierTests(unittest.TestCase):
    def test_unicode(self):
        value = identifier('session', '資料:%', H, '001')
        self.assertEqual(decode(value), ('session', ('資料:%', H, '001')))
    def test_registry(self):
        values = dict(D='doc', H=H, S='001', U='subject')
        values.update({k: 1 for k in 'BTRGCLPFN'})
        values['i'] = identifier('personnel_condition', 'doc', H, '001', 1, 1, 1)
        values['j'] = identifier('personnel_link', 'doc', H, '001', 1, 1)
        values['k'] = identifier('recording_release_link', 'numbered', 'doc', H, '001', 1, 1, 1, 1, 1)
        values['q'] = 'numbered'
        values['l'] = identifier('release_catalog_number', 'doc', H, '001', 1, 1, 1, 1)
        for ns, pattern in REGISTRY.items():
            with self.subTest(ns=ns):
                parts = [values[k] for k in pattern]
                self.assertEqual(decode(identifier(ns, *parts)), (ns, tuple(map(str, parts))))
    def test_special(self):
        link = identifier('recording_release_link', 'special', 'doc', H, '001', 1, 1, 1, 1)
        target = identifier('release_identifier', 'doc', H, '001', 1, 1, 1)
        self.assertEqual(decode(identifier('candidate_association', link, 'special', target))[0], 'candidate_association')
    def test_invalid_coordinates(self):
        for x in (True, 0, -1, '1', 1.0):
            with self.subTest(x=x), self.assertRaises(IdentifierError):
                identifier('metadata_block', 'doc', H, '001', x)
    def test_invalid_namespace_arity_hash(self):
        for args in [('unknown', 'doc'), ('session', 'doc'), ('source_snapshot', 'doc', H.upper())]:
            with self.subTest(args=args), self.assertRaises(IdentifierError):
                identifier(*args)
    def test_noncanonical(self):
        for value in ('jdl:v1:source_document:%61', 'jdl:v1:source_document:%ff', 'jdl:v1:source_document:', 'jdl:v1:source_document:%3a'):
            with self.subTest(value=value), self.assertRaises(IdentifierError):
                decode(value)
    def test_wrong_expected_namespace(self):
        with self.assertRaises(IdentifierError):
            decode(identifier('source_document', 'doc'), 'session')

class SerializationTests(unittest.TestCase):
    def test_order(self):
        self.assertEqual(canonical({'b': 1, 'a': '日本'}), canonical({'a': '日本', 'b': 1}))
    def test_distinct_states(self):
        values = [None, '', [], {}, False, 0, 0.0, '-']
        self.assertEqual(len(set(map(canonical, values))), len(values))
    def test_array_order(self):
        with self.assertRaises(SerializationError):
            check([1, 2], [2, 1], 'order')
    def test_invalid_values(self):
        for value in (float('nan'), float('inf'), {1: 'x'}, (1,), '\ud800'):
            with self.subTest(value=repr(value)), self.assertRaises(SerializationError):
                canonical(value)
    def test_cycle(self):
        value = []; value.append(value)
        with self.assertRaises(SerializationError):
            canonical(value)
    def test_shared_noncyclic(self):
        value = []
        self.assertEqual(canonical([value, value]), canonical([[], []]))

class SchemaTests(unittest.TestCase):
    def setUp(self):
        self.schema = load_schema()
        self.document = {key: [] if spec.get('type') == 'array' else
                         spec.get('const', {})
                         for key, spec in self.schema['properties'].items()}

    def test_formal_schema(self):
        self.assertEqual(len(self.schema['required']), 22)
        self.assertEqual(sum(v.get('type') == 'array' for v in self.schema['properties'].values()), 17)
        self.assertIsNone(validate_structure(self.document))

    def test_missing_required(self):
        del self.document['recordings']
        with self.assertRaises(SchemaError):
            validate_structure(self.document)

    def test_version(self):
        self.document['schema_version'] = 'wrong'
        with self.assertRaises(SchemaError):
            validate_structure(self.document)

    def test_wrong_collection_type(self):
        self.document['recordings'] = {}
        with self.assertRaises(SchemaError):
            validate_structure(self.document)

    def test_extra_root(self):
        self.document['unexpected'] = True
        with self.assertRaises(SchemaError):
            validate_structure(self.document)

    def test_invalid_json_value(self):
        self.document['extensions']['bad'] = float('nan')
        with self.assertRaises(SerializationError):
            validate_structure(self.document)

    def test_no_mutation(self):
        before = copy.deepcopy(self.document)
        validate_structure(self.document)
        self.assertEqual(before, self.document)
        self.schema.clear()
        self.assertIn('properties', load_schema())

    def test_invalid_schema_files(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'schema.json'
            with self.assertRaises(SchemaError):
                load_schema(path)
            for content in ('{', '{"a":1,"a":2}', '{}',
                            json.dumps({'$schema': self.schema['$schema'], 'type': 'invalid'})):
                with self.subTest(content=content):
                    path.write_text(content, encoding='utf-8')
                    with self.assertRaises(SchemaError):
                        load_schema(path)
