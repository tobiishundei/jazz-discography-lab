"""SQLite storage foundation tests using synthetic records only."""
import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from jdl.storage import StorageError, connect_database, initialize_database


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "test.sqlite3"

    def open_db(self):
        initialize_database(self.path)
        db = connect_database(self.path, read_only=False)
        self.addCleanup(db.close)
        return db

    def insert_source(self, db, key="a", number=1, payload=None):
        if payload is None:
            payload = json.dumps({"schema_version": "0.1.0",
                                  "identifier_encoding_version": "v1",
                                  "example": "日本語"}, ensure_ascii=False)
        raw = payload.encode("utf-8")
        db.execute("INSERT INTO source_documents VALUES (?, ?, ?, NULL, ?, ?)",
                   (key, key, key, "2026-01-01T00:00:00Z", number))
        db.execute("INSERT INTO source_snapshots VALUES (?, ?, ?, 0, ?, NULL, NULL, ?)",
                   (key + "-s", key, "a" * 64, "text/html", "2026-01-01T00:00:00Z"))
        db.execute("INSERT INTO common_json_documents VALUES (?, ?, ?, ?, ?, ?, ?, NULL, NULL, ?, ?)",
                   (number, key + "-s", key, "0.1.0", "v1",
                    hashlib.sha256(raw).hexdigest(), len(raw), payload,
                    "2026-01-01T00:00:00Z"))
        return payload

    def test_initialize_and_reopen(self):
        self.assertTrue(initialize_database(self.path))
        before = self.path.read_bytes()
        self.assertFalse(initialize_database(self.path))
        self.assertEqual(self.path.read_bytes(), before)
        db = connect_database(self.path)
        self.addCleanup(db.close)
        self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (2,))
        self.assertEqual(db.execute("PRAGMA application_id").fetchone(), (0x4A444C31,))
        self.assertEqual(db.execute("PRAGMA foreign_keys").fetchone(), (1,))
        self.assertEqual(db.execute("PRAGMA journal_mode").fetchone(), ("delete",))
        self.assertEqual(db.execute("PRAGMA synchronous").fetchone(), (2,))
        self.assertEqual(db.execute("PRAGMA busy_timeout").fetchone(), (5000,))
        tables = {r[1]: (r[3], r[5]) for r in db.execute("PRAGMA table_list")
                  if r[0] == "main" and not r[1].startswith("sqlite_")}
        self.assertEqual(tables, {"source_documents": (6, 1),
                                  "source_snapshots": (8, 1),
                                  "common_json_documents": (11, 1),
                                  "source_management": (8, 1),
                                  "source_management_history": (7, 1)})
        with self.assertRaises(sqlite3.OperationalError):
            db.execute("DELETE FROM source_documents")

    def test_unexpected_sqlite_prefix_table(self):
        db = self.open_db()
        db.execute("CREATE TABLE sqliteXexample (value TEXT)")
        with self.assertRaises(StorageError):
            connect_database(self.path)

    def test_missing_open_does_not_create(self):
        with self.assertRaises(StorageError):
            connect_database(self.path)
        self.assertFalse(self.path.exists())

    def test_existing_empty_and_non_database_preserved(self):
        for raw in (b"", b"not sqlite"):
            with self.subTest(raw=raw):
                self.path.write_bytes(raw)
                with self.assertRaises(StorageError):
                    initialize_database(self.path)
                self.assertEqual(self.path.read_bytes(), raw)

    def test_foreign_database_preserved(self):
        db = sqlite3.connect(self.path)
        db.execute("CREATE TABLE unrelated (x)")
        db.close()
        before = self.path.read_bytes()
        with self.assertRaises(StorageError):
            initialize_database(self.path)
        self.assertEqual(self.path.read_bytes(), before)

    def test_version_and_schema_rejection(self):
        db = self.open_db()
        db.execute("PRAGMA user_version = 3")
        with self.assertRaisesRegex(StorageError, "Unsupported database schema version"):
            connect_database(self.path).close()
        db.execute("PRAGMA user_version = 2")
        db.execute("CREATE TABLE unexpected (x)")
        with self.assertRaisesRegex(StorageError, "Unexpected database schema"):
            connect_database(self.path).close()

    def test_deferred_reference_and_payload(self):
        db = self.open_db()
        db.execute("BEGIN IMMEDIATE")
        payload = self.insert_source(db)
        db.commit()
        self.assertEqual(db.execute("SELECT payload FROM common_json_documents").fetchone(),
                         (payload,))
        self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_missing_active_reference_rollback(self):
        db = self.open_db()
        db.execute("BEGIN IMMEDIATE")
        db.execute("INSERT INTO source_documents VALUES ('a','a','a',NULL,'now',1)")
        with self.assertRaises(sqlite3.IntegrityError):
            db.commit()
        db.rollback()
        self.assertEqual(db.execute("SELECT count(*) FROM source_documents").fetchone(), (0,))

    def test_cross_source_reference(self):
        db = self.open_db()
        db.execute("BEGIN IMMEDIATE")
        self.insert_source(db)
        self.insert_source(db, "b", 2)
        db.commit()
        db.execute("BEGIN IMMEDIATE")
        db.execute("UPDATE source_documents SET active_common_json_document_id=2 WHERE source_document_id='a'")
        with self.assertRaises(sqlite3.IntegrityError):
            db.commit()
        db.rollback()
        with self.assertRaises(sqlite3.IntegrityError):
            db.execute("UPDATE common_json_documents SET source_snapshot_id='b-s' WHERE common_json_document_id=1")

    def test_invalid_payloads(self):
        db = self.open_db()
        for payload in ("{", "[]", "{}", '{"schema_version":null,"identifier_encoding_version":"v1"}',
                        '{"schema_version":"0.2.0","identifier_encoding_version":"v1"}',
                        '{"schema_version":"0.1.0","identifier_encoding_version":1}'):
            with self.subTest(payload=payload):
                db.execute("BEGIN IMMEDIATE")
                with self.assertRaises(sqlite3.IntegrityError):
                    self.insert_source(db, payload=payload)
                db.rollback()

    def test_constraints_and_history(self):
        db = self.open_db()
        db.execute("BEGIN IMMEDIATE")
        self.insert_source(db)
        db.commit()
        statements = (
            "UPDATE source_documents SET name=NULL",
            "UPDATE source_documents SET active_common_json_document_id=NULL",
            "UPDATE source_snapshots SET content_size_bytes=-1",
            "UPDATE source_snapshots SET content_size_bytes='bad'",
            "UPDATE source_snapshots SET content_sha256='bad'",
            "UPDATE common_json_documents SET payload_size_bytes=1",
            "UPDATE common_json_documents SET payload_sha256='bad'",
            "INSERT INTO source_snapshots SELECT 'other',source_document_id,content_sha256,content_size_bytes,media_type,source_filename,source_url,registered_at FROM source_snapshots",
            "INSERT INTO common_json_documents SELECT 2,source_snapshot_id,source_document_id,schema_version,identifier_encoding_version,payload_sha256,payload_size_bytes,software_version,generator_revision,payload,registered_at FROM common_json_documents",
            "DELETE FROM common_json_documents",
            "DELETE FROM source_snapshots",
        )
        for statement in statements:
            with self.subTest(statement=statement):
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute(statement)
