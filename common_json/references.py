"""Snapshot-scoped coordinate resolution for common JSON records."""
from copy import deepcopy
from dataclasses import dataclass
from .identifiers import identifier, decode
from .errors import CommonJSONError


class ReferenceError(CommonJSONError):
    """Missing, duplicate or inconsistent reference."""


@dataclass(frozen=True)
class SnapshotScope:
    document_key: str
    content_sha256: str

    def __post_init__(self):
        identifier('source_snapshot', self.document_key, self.content_sha256)

    @property
    def snapshot_id(self):
        return identifier('source_snapshot', self.document_key, self.content_sha256)

    def id(self, namespace, *coordinates):
        prefix = (self.document_key, self.content_sha256)
        if namespace == 'recording_release_link':
            return identifier(namespace, *coordinates[:1], *prefix, *coordinates[1:])
        return identifier(namespace, *prefix, *coordinates)


class CoordinateIndex:
    """Read-only snapshot of core records; explicit scope for forward lookup."""

    def __init__(self, document, scope):
        self.scope = scope
        self._rows = {}
        for collection, ns in [('sources', 'source_document'),
                               ('source_snapshots', 'source_snapshot'),
                               ('sessions', 'session'),
                               ('metadata_blocks', 'metadata_block'),
                               ('recording_tables', 'recording_table'),
                               ('recordings', 'recording')]:
            for row in document[collection]:
                key = row[ns + '_id']
                decode(key, ns)
                if key in self._rows:
                    raise ReferenceError(f'Duplicate ID: {key}')
                self._rows[key] = deepcopy(row)
        source = self._get(identifier('source_document', scope.document_key))
        snapshot = self._get(scope.snapshot_id)
        self._equal(source['source_document_key'], scope.document_key)
        self._equal(snapshot['source_document_id'], source['source_document_id'])
        self._equal(snapshot['content_sha256'], scope.content_sha256)

    @staticmethod
    def _equal(actual, expected):
        if type(actual) is not type(expected) or actual != expected:
            raise ReferenceError('Reference coordinate or parent mismatch')

    def _get(self, key):
        if key not in self._rows:
            raise ReferenceError(f'Missing reference: {key}')
        return self._rows[key]

    def session(self, source_id):
        key = self.scope.id('session', source_id)
        row = self._get(key)
        self._equal(row['source_snapshot_id'], self.scope.snapshot_id)
        self._equal(row['source_session_id'], source_id)
        return key

    def block(self, source_id, block_number):
        parent = self.session(source_id)
        key = self.scope.id('metadata_block', source_id, block_number)
        row = self._get(key)
        self._equal(row['session_id'], parent)
        self._equal(row['block_number'], block_number)
        return key

    def table(self, source_id, block_number, table_number):
        block = self.block(source_id, block_number)
        key = self.scope.id('recording_table', source_id, block_number, table_number)
        row = self._get(key)
        self._equal(self._get(block)['block_type'], 'recordings')
        self._equal(row['metadata_block_id'], block)
        self._equal(row['session_id'], self.session(source_id))
        self._equal(row['block_number'], block_number)
        self._equal(row['table_number'], table_number)
        return key

    def recording(self, source_id, block_number, table_number, row_number):
        table = self.table(source_id, block_number, table_number)
        key = self.scope.id('recording', source_id, block_number, table_number, row_number)
        row = self._get(key)
        self._equal(row['recording_table_id'], table)
        self._equal(row['session_id'], self.session(source_id))
        self._equal(row['row_number'], row_number)
        return key

    def coordinates(self, key):
        ns, parts = decode(key)
        methods = {'session': self.session, 'metadata_block': self.block,
                   'recording_table': self.table, 'recording': self.recording}
        if ns not in methods or parts[:2] != (self.scope.document_key, self.scope.content_sha256):
            raise ReferenceError('Wrong namespace or snapshot scope')
        coords = (parts[2], *(int(p) for p in parts[3:]))
        self._equal(methods[ns](*coords), key)
        return coords

    def resolve(self, key):
        self.coordinates(key)
        return deepcopy(self._get(key))

    def target(self, source_id, block_number):
        if source_id is None and block_number is None:
            return None, None
        if source_id is None or block_number is None:
            raise ReferenceError('Partial target coordinates')
        return self.session(source_id), self.block(source_id, block_number)
