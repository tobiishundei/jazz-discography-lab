"""Stage 12-B: independent, synthetic data only. No user files or network."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from common_json.identifiers import identifier
from jdl.paths import resolve_paths
from jdl.storage import connect_database, initialize_database
from jdl.media_research import (MediaRepository, MediaResearchError, StaleRecordingError,
    connect_media, initialize_media, create_backup, restore_backup, validate_locator)
from jdl.media_research.backup import fingerprint
from jdl.media_research.database import media_path

STAMP = "2026-01-01T00:00:00Z"


class MediaResearchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.paths = resolve_paths(library_root=self.root)
        self.core = self.paths.database_path
        initialize_database(self.core)
        self.repo = MediaRepository(self.paths)
        self.source_id = identifier("source_document", "fixture")
        self.digest = hashlib.sha256(b"synthetic raw").hexdigest()
        self.snapshot_id = identifier("source_snapshot", "fixture", self.digest)
        self.recording_id = identifier("recording", "fixture", self.digest, "s1", 1, 1, 1)
        self.artifact(1, new_source=True, active=True)

    def artifact(self, key, *, new_source=False, active=False, version=1, digest=None):
        raw_digest = digest or self.digest
        doc_key = "fixture"
        snap = identifier("source_snapshot", doc_key, raw_digest)
        recording = identifier("recording", doc_key, raw_digest, "s1", 1, 1, 1)
        payload = json.dumps({
            "schema_version": "0.3.0", "identifier_encoding_version": "v1",
            "synthetic_analysis": version,
            "recordings": [
                {"recording_id": recording, "session_id": identifier("session", doc_key, raw_digest, "s1"),
                 "recording_table_id": identifier("recording_table", doc_key, raw_digest, "s1", 1, 1),
                 "row_number": 1, "session_row_number": 1, "explicit_number": None,
                 "matrix_raw": "M-1", "title_raw": "原表記", "releases_raw": "A-1"},
                {"recording_id": identifier("recording", doc_key, raw_digest, "s1", 1, 1, 2),
                 "session_id": identifier("session", doc_key, raw_digest, "s1"),
                 "recording_table_id": identifier("recording_table", doc_key, raw_digest, "s1", 1, 1),
                 "row_number": 2, "session_row_number": 2, "explicit_number": None,
                 "matrix_raw": "M-2", "title_raw": "原表記", "releases_raw": "A-2"}
            ]}, ensure_ascii=False)
        raw = payload.encode("utf-8")
        sha = hashlib.sha256(raw).hexdigest()
        with closing(connect_database(self.core, read_only=False)) as db:
            db.execute("BEGIN")
            if new_source:
                db.execute("INSERT INTO source_documents VALUES(?,?,?,NULL,?,?)",
                    (self.source_id, doc_key, "Fixture", STAMP, key))
                db.execute("INSERT INTO source_management VALUES(?,NULL,NULL,NULL,NULL,1,1,?)",
                           (self.source_id, STAMP))
            db.execute("INSERT OR IGNORE INTO source_snapshots VALUES(?,?,?,?,?,NULL,NULL,?)",
                       (snap, self.source_id, raw_digest, 13, "text/html", STAMP))
            db.execute("INSERT INTO common_json_documents VALUES(?,?,?,?,?,?,?,NULL,NULL,?,?)",
                       (key, snap, self.source_id, "0.3.0", "v1", sha, len(raw), payload, STAMP))
            if active:
                db.execute("UPDATE source_documents SET active_common_json_document_id=? WHERE source_document_id=?",
                           (key, self.source_id))
            db.commit()
        if key == 1:
            self.payload_sha = sha
        return sha

    def link(self, track=None, **overrides):
        if track is None:
            track = self.repo.create_track("Unknown edition")
        values = dict(source_document_id=self.source_id, artifact_id=1,
                      payload_sha256=self.payload_sha, recording_id=self.recording_id,
                      confirmation="confirmed", evidence="User confirmed")
        values.update(overrides)
        return self.repo.link_recording(track, **values)

    def states(self):
        return [r["state"] for r in self.repo.list_references()]

    def test_assign_existing_and_new_release_preserves_registered_sources(self):
        self.repo.initialize()
        a = self.repo.create_track("Same title")
        b = self.repo.create_track("Same title")
        self.link(a, confirmation="needs_review")
        self.link(b, confirmation="confirmed")
        self.repo.create_media(a,"spotify_uri","spotify:track:"+"A"*22)
        self.repo.create_media(b,"physical","Shelf 2")
        before = (self.repo.list_media(), self.repo.list_links(), self.repo.list_references())
        core_bytes = self.core.read_bytes()
        edition = self.repo.create_edition("Release A",catalog_number="A-1")
        self.assertEqual(self.repo.assign_track_edition(a,edition_id=edition),edition)
        new = self.repo.assign_track_edition(b,new_edition={"title":"Release B","artist":"Example",
                                                          "catalog_number":"B-2","release_year":1960})
        self.assertNotEqual(edition,new)
        self.assertEqual([(t["track_id"],t["edition_id"]) for t in self.repo.list_tracks()],
                         [(a,edition),(b,new)])
        self.assertEqual(self.repo.list_editions()[1]["catalog_number"],"B-2")
        self.assertEqual((self.repo.list_media(),self.repo.list_links(),self.repo.list_references()),before)
        self.assertEqual(self.core.read_bytes(),core_bytes)
        # Reject stale or contradictory submissions without changing existing assignments
        # or creating an orphan edition.
        for kw in ({"edition_id":new},{"new_edition":{"title":"Orphan"}},
                   {"edition_id":edition,"new_edition":{"title":"Both"}},{}):
            with self.assertRaises(MediaResearchError):
                self.repo.assign_track_edition(a,**kw)
        self.assertEqual(len(self.repo.list_editions()),2)
        self.assertEqual(self.repo.list_tracks()[0]["edition_id"],edition)

    def test_assign_invalid_destination_is_atomic(self):
        self.repo.initialize()
        track = self.repo.create_track("Unassigned")
        old = self.repo.list_tracks()
        for kw in ({"edition_id":99},{"new_edition":{"title":""}},
                   {"new_edition":{"title":"Invalid","release_year":10000}},
                   {"new_edition":{"title":"Wrong","unknown":"field"}}):
            with self.assertRaises(MediaResearchError):
                self.repo.assign_track_edition(track,**kw)
            self.assertEqual(self.repo.list_editions(),[])
            self.assertEqual(self.repo.list_tracks(),old)
        with self.assertRaises(MediaResearchError):
            self.repo.assign_track_edition(99,new_edition={"title":"Orphan"})
        self.assertEqual(self.repo.list_editions(),[])

    def test_missing_reads_do_not_create(self):
        self.assertEqual(self.repo.list_editions(), [])
        self.assertEqual(self.repo.list_references(), [])
        self.assertFalse(self.repo.path.parent.exists())
        with self.assertRaises(MediaResearchError):
            self.repo.create_track("Not initialized")
        self.assertFalse(self.repo.path.exists())

    def test_independent_initialization_and_core_bytes(self):
        original = self.core.read_bytes()
        self.assertTrue(self.repo.initialize())
        sidecar = self.repo.path.read_bytes()
        self.assertFalse(self.repo.initialize())
        self.assertEqual(sidecar, self.repo.path.read_bytes())
        self.assertEqual(original, self.core.read_bytes())
        self.assertEqual(self.repo.path, self.root/"media-research"/"media.sqlite3")
        with closing(connect_media(self.repo.path)) as db:
            self.assertEqual(db.execute("PRAGMA application_id").fetchone(), (0x4A444D31,))
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (4,))
            self.assertEqual(db.execute("PRAGMA foreign_keys").fetchone(), (1,))
            tables = [row for row in db.execute("PRAGMA table_list")
                      if row[0] == "main" and not row[1].startswith("sqlite_")]
            self.assertEqual(len(tables), 12)
            self.assertTrue(all(row[5] == 1 for row in tables))

    def test_custom_paths_isolated(self):
        p2 = resolve_paths(library_root=self.root, database_path=self.root/"other.db")
        p3 = resolve_paths(library_root=self.root, database_path=self.root/"other2.db")
        a, b = MediaRepository(p2), MediaRepository(p3)
        self.repo.initialize()
        a.initialize()
        b.initialize()
        a.create_edition("Only A")
        self.assertEqual(self.repo.list_editions(), [])
        self.assertEqual(b.list_editions(), [])
        self.assertNotEqual(a.path, b.path)

    def test_existing_corrupt_foreign_and_schema_not_replaced(self):
        self.repo.path.parent.mkdir()
        self.repo.path.write_bytes(b"broken")
        with self.assertRaises(MediaResearchError):
            self.repo.initialize()
        self.assertEqual(self.repo.path.read_bytes(), b"broken")
        self.repo.path.unlink()
        original = self.core.read_bytes()
        with self.assertRaises(MediaResearchError):
            initialize_media(self.core)
        self.assertEqual(original, self.core.read_bytes())
        self.repo.initialize()
        with closing(sqlite3.connect(self.repo.path)) as db:
            db.execute("CREATE TABLE unexpected(x)")
        bad = self.repo.path.read_bytes()
        with self.assertRaises(MediaResearchError):
            self.repo.list_tracks()
        self.assertEqual(bad, self.repo.path.read_bytes())

    def test_wrong_version_rejected(self):
        self.repo.initialize()
        with closing(sqlite3.connect(self.repo.path)) as db:
            db.execute("PRAGMA user_version=99")
        with self.assertRaises(MediaResearchError):
            self.repo.initialize()

    def test_symlink_refusal(self):
        self.repo.path.parent.mkdir()
        self.repo.path.symlink_to(self.core)
        old = self.core.read_bytes()
        with self.assertRaises(MediaResearchError):
            self.repo.initialize()
        with self.assertRaises(MediaResearchError):
            self.repo.list_media()
        self.assertEqual(old, self.core.read_bytes())

    def test_multiple_editions_tracks_and_media_crud(self):
        self.repo.initialize()
        core = self.core.read_bytes()
        audio = self.root/"music.flac"
        audio.write_bytes(b"not audio, untouched test marker")
        a = self.repo.create_edition("Same title", medium="LP", release_year=1958)
        b = self.repo.create_edition("Same title", medium="CD")
        self.assertNotEqual(a, b)
        ta = self.repo.create_track("Track", edition_id=a, disc_number=2, track_number=4)
        tb = self.repo.create_track("Track", edition_id=b)
        local = self.repo.create_media(ta, "local_file", str(audio))
        self.repo.create_media(ta, "spotify_uri", "spotify:track:"+"a"*22)
        self.repo.create_media(tb, "external_url", "https://example.invalid/item")
        physical = self.repo.create_media(tb, "physical", "Shelf 12")
        la, lb = self.link(ta), self.link(tb, confirmation="needs_review")
        self.assertNotEqual(la, lb)
        self.assertEqual(len(self.repo.list_references()), 1)
        self.assertEqual(len(self.repo.list_links()), 2)
        self.repo.update_edition(a, catalog_number="0001")
        self.repo.update_track(ta, notes="Disc 2")
        self.repo.update_media(local, notes="File reference")
        self.repo.update_link(lb, confirmation="confirmed")
        self.assertEqual(self.repo.list_editions()[0]["catalog_number"], "0001")
        self.assertEqual(self.repo.list_tracks()[0]["notes"], "Disc 2")
        self.assertEqual(self.repo.list_media()[0]["notes"], "File reference")
        self.assertTrue(self.repo.list_links()[1]["confirmed_at"])
        self.repo.update_link(lb, confirmation="needs_review")
        self.assertIsNone(self.repo.list_links()[1]["confirmed_at"])
        self.repo.delete_media(physical)
        with self.assertRaises(MediaResearchError):
            self.repo.delete_track(ta)
        with self.assertRaises(MediaResearchError):
            self.repo.delete_edition(a)
        self.repo.unlink(la)
        self.assertEqual(len(self.repo.list_references()), 1)
        self.assertEqual(audio.read_bytes(), b"not audio, untouched test marker")
        self.assertEqual(core, self.core.read_bytes())

    def test_spotify_share_url_normalized_on_write_only(self):
        self.repo.initialize()
        original = self.core.read_bytes()
        track = self.repo.create_track("Synthetic track")
        track_id = "Ab0123456789" + "x" * 10
        uri = "spotify:track:" + track_id
        url = "https://open.spotify.com/intl-ja/track/" + track_id + "?si=fixture"
        mid = self.repo.create_media(track, "spotify_uri", url)
        self.assertEqual(self.repo.list_media()[0]["locator"], uri)
        for value in (uri, "https://open.spotify.com/track/" + track_id,
                      "https://OPEN.SPOTIFY.COM/intl-zh-hant/track/" + track_id + "/?x=1#fragment"):
            self.repo.update_media(mid, locator=value)
            self.assertEqual(self.repo.list_media()[0]["locator"], uri)
        external = self.repo.create_media(track, "external_url", url)
        self.assertEqual(self.repo.list_media()[1]["locator"], url)
        with self.assertRaises(MediaResearchError):
            self.repo.create_media(track, "spotify_uri", uri)
        with self.assertRaises(MediaResearchError):
            self.repo.update_media(external, kind="spotify_uri")
        self.assertEqual(self.repo.list_media()[1]["locator"], url)
        self.repo.delete_media(mid)
        self.repo.update_media(external, kind="spotify_uri")
        self.assertEqual(self.repo.list_media()[0]["locator"], uri)
        self.assertEqual(self.core.read_bytes(), original)
        # The opening path remains strict: URLs are accepted only during registration.
        with self.assertRaises(MediaResearchError):
            validate_locator("spotify_uri", url)

    def test_spotify_share_url_rejects_wrong_resource_and_unsafe_input(self):
        self.repo.initialize()
        track = self.repo.create_track("Track")
        tid = "A" * 22
        for value in (
            "https://open.spotify.com/album/" + tid,
            "https://open.spotify.com/playlist/" + tid,
            "https://open.spotify.com/episode/" + tid,
            "https://open.spotify.com.evil.invalid/track/" + tid,
            "https://evil.invalid@open.spotify.com/track/" + tid,
            "https://open.spotify.com:443/track/" + tid,
            "https://spotify.link/" + tid,
            "https://spoti.fi/" + tid,
            "http://open.spotify.com/track/" + tid,
            "https://open.spotify.com/track/" + tid + "x",
            "https://open.spotify.com/track/" + tid[:-1],
            "https://open.spotify.com/track/%41" + tid[1:],
            "https://open.spotify.com/?track=" + tid,
            "https://open.spotify.com/track/" + tid + "/extra",
            "https://open.spotify.com/track/" + tid + "?x=hello world",
            "https://open.spotify.com/track/" + tid + "?x=\\",
            "https://open.spotify.com/track/" + tid + "\n",
            "https://[bad/track/" + tid,
        ):
            with self.subTest(value=value), self.assertRaises(MediaResearchError):
                self.repo.create_media(track, "spotify_uri", value)
        self.assertEqual(self.repo.list_media(), [])

    def test_spotify_share_url_in_atomic_linked_track(self):
        self.repo.initialize()
        original = self.core.read_bytes()
        ref = dict(source_document_id=self.source_id, artifact_id=1,
                   payload_sha256=self.payload_sha, recording_id=self.recording_id,
                   confirmation="confirmed")
        tid = "b" * 22
        with self.assertRaises(MediaResearchError):
            self.repo.create_linked_track(title="Bad", new_edition="Bad release",
                media=("spotify_uri", "https://open.spotify.com/album/" + tid), **ref)
        self.assertEqual(self.repo.list_editions(), [])
        self.assertEqual(self.repo.list_tracks(), [])
        self.assertEqual(self.repo.list_links(), [])
        self.repo.create_linked_track(title="Track", new_edition="Album",
            media=("spotify_uri", "https://open.spotify.com/intl-ja/track/" + tid + "?si=test"), **ref)
        self.assertEqual(self.repo.list_media()[0]["locator"], "spotify:track:" + tid)
        self.assertEqual(self.core.read_bytes(), original)

    def test_duplicate_link_and_media_rollback(self):
        self.repo.initialize()
        t = self.repo.create_track("track")
        self.link(t)
        before = self.repo.list_links()
        with self.assertRaises(MediaResearchError):
            self.link(t)
        self.assertEqual(self.repo.list_links(), before)
        self.repo.create_media(t, "physical", "Shelf 1")
        with self.assertRaises(MediaResearchError):
            self.repo.create_media(t, "physical", "Shelf 1")
        self.assertEqual(len(self.repo.list_media()), 1)

    def test_separate_takes_with_same_title(self):
        self.repo.initialize()
        t = self.repo.create_track("Same title")
        self.link(t)
        other = identifier("recording", "fixture", self.digest, "s1", 1, 1, 2)
        self.link(t, recording_id=other, confirmation="needs_review")
        self.assertEqual(len(self.repo.list_references()), 2)
        self.assertEqual(len(self.repo.links_for_recording(source_document_id=self.source_id,
            source_snapshot_id=self.snapshot_id, payload_sha256=self.payload_sha,
            recording_id=self.recording_id)), 1)

    def test_exact_hash_and_stale_artifact(self):
        self.repo.initialize()
        t = self.repo.create_track("track")
        self.link(t)
        sha = self.artifact(2, active=True, version=2)
        self.assertEqual(self.states(), ["historical"])
        with self.assertRaises(StaleRecordingError):
            self.link(t)
        self.assertEqual(self.repo.links_for_recording(source_document_id=self.source_id,
            source_snapshot_id=self.snapshot_id, payload_sha256=sha, recording_id=self.recording_id), [])
        self.link(t, artifact_id=2, payload_sha256=sha)
        self.assertEqual(self.states(), ["historical", "active"])
        self.assertEqual(len(self.repo.list_links()), 2)

    def test_new_raw_snapshot_not_automatically_linked(self):
        self.repo.initialize()
        self.link()
        raw_digest = hashlib.sha256(b"new raw").hexdigest()
        sha = self.artifact(2, active=True, digest=raw_digest)
        self.assertEqual(self.states(), ["historical"])
        self.assertEqual(self.repo.links_for_recording(source_document_id=self.source_id,
            source_snapshot_id=identifier("source_snapshot","fixture",raw_digest),
            payload_sha256=sha, recording_id=identifier("recording","fixture",raw_digest,"s1",1,1,1)), [])

    def test_disabled_and_reenabled(self):
        self.repo.initialize()
        t = self.repo.create_track("track")
        self.link(t)
        with closing(connect_database(self.core, read_only=False)) as db:
            db.execute("UPDATE source_management SET is_enabled=0")
        self.assertEqual(self.states(), ["disabled"])
        with self.assertRaises(StaleRecordingError):
            self.link(t)
        with closing(connect_database(self.core, read_only=False)) as db:
            db.execute("UPDATE source_management SET is_enabled=1")
        self.assertEqual(self.states(), ["active"])

    def test_deleted_then_restored_with_different_integer_id(self):
        self.repo.initialize()
        self.link()
        before = self.repo.path.read_bytes()
        with closing(connect_database(self.core, read_only=False)) as db:
            db.execute("BEGIN")
            db.execute("DELETE FROM source_management")
            db.execute("DELETE FROM common_json_documents")
            db.execute("DELETE FROM source_snapshots")
            db.execute("DELETE FROM source_documents")
            db.commit()
        self.assertEqual(self.states(), ["missing"])
        self.assertEqual(before, self.repo.path.read_bytes())
        sha = self.artifact(99, new_source=True, active=True)
        self.assertEqual(sha, self.payload_sha)
        self.assertEqual(self.states(), ["active"])
        self.assertEqual(before, self.repo.path.read_bytes())

    def test_missing_core_and_payload_tamper(self):
        self.repo.initialize()
        t = self.repo.create_track("track")
        self.link(t)
        with closing(connect_database(self.core, read_only=False)) as db:
            db.execute("UPDATE common_json_documents SET payload=replace(payload,'M-1','M-X')")
        self.assertEqual(self.states(), ["core_unavailable"])
        with self.assertRaises(MediaResearchError):
            self.link(t)
        self.core.rename(self.root/"removed.sqlite3")
        self.assertEqual(self.states(), ["core_unavailable"])
        self.assertFalse(self.core.exists())
        self.assertEqual(len(self.repo.list_links()), 1)

    def test_bad_recording_no_partial_creation(self):
        self.repo.initialize()
        t = self.repo.create_track("track")
        bogus = identifier("recording","fixture",self.digest,"s1",1,1,99)
        with self.assertRaises(MediaResearchError):
            self.link(t, recording_id=bogus)
        self.assertEqual(self.repo.list_references(), [])
        self.assertEqual(self.repo.list_links(), [])
        with self.assertRaises(StaleRecordingError):
            self.link(t, payload_sha256="0"*64)
        with self.assertRaises(MediaResearchError):
            self.link(999)
        self.assertEqual(self.repo.list_references(), [])

    def test_unsafe_locator_and_invalid_data(self):
        for kind, locator in (
            ("local_file","relative.flac"), ("local_file","/tmp/../music.flac"),
            ("external_url","file:///tmp/test"), ("external_url","https://user:pass@example.invalid"),
            ("external_url","https://example.invalid:99999"), ("external_url","https://x/\n"),
            ("spotify_uri","spotify:album:"+"a"*22), ("spotify_uri","spotify:track:short"),
            ("command","rm -rf"), ("physical",""), ("local_file","/bad\x00file")):
            with self.subTest(kind=kind, locator=locator), self.assertRaises(MediaResearchError):
                validate_locator(kind,locator)
        self.repo.initialize()
        with self.assertRaises(MediaResearchError):
            self.repo.create_track("x", disc_number=True)
        with self.assertRaises(MediaResearchError):
            self.repo.create_track("x", edition_id=777)
        with self.assertRaises(MediaResearchError):
            self.repo.create_edition(" ")
        self.assertEqual(self.repo.list_tracks(), [])

    def test_backup_and_restore(self):
        self.repo.initialize()
        edition = self.repo.create_edition("Album")
        track = self.repo.create_track("Track",edition_id=edition)
        self.repo.create_media(track,"physical","Shelf")
        self.link(track)
        original = self.core.read_bytes()
        with closing(connect_media(self.repo.path)) as db:
            before = fingerprint(db)
        backup = create_backup(self.repo.path)
        self.assertEqual(backup.parent,self.repo.path.parent/"backups")
        self.repo.update_edition(edition,title="Edited")
        with closing(connect_media(self.repo.path)) as db:
            edited = fingerprint(db)
        prior = restore_backup(self.repo.path,backup)
        with closing(connect_media(self.repo.path)) as db:
            self.assertEqual(fingerprint(db),before)
        with closing(connect_media(prior)) as db:
            self.assertEqual(fingerprint(db),edited)
        self.assertEqual(self.core.read_bytes(),original)
        self.assertEqual(self.states(),["active"])

    def test_bad_backup_leaves_target_unchanged(self):
        self.repo.initialize()
        self.link()
        before = self.repo.path.read_bytes()
        with self.assertRaises(MediaResearchError):
            restore_backup(self.repo.path,self.core)
        with self.assertRaises(MediaResearchError):
            restore_backup(self.repo.path,self.repo.path)
        with self.assertRaises(MediaResearchError):
            restore_backup(self.repo.path,self.root/"missing.db")
        self.assertEqual(before,self.repo.path.read_bytes())

    def test_restore_failure_rolls_back(self):
        from unittest.mock import patch
        from jdl.media_research import backup as module
        self.repo.initialize()
        edition = self.repo.create_edition("Initial")
        before_backup = create_backup(self.repo.path)
        self.repo.update_edition(edition, title="Keep this edit")
        before = self.repo.list_editions()
        original_validate = module.validate
        calls = 0
        def fail_last(db, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 3:
                raise MediaResearchError("Injected restore verification failure")
            return original_validate(db, **kwargs)
        with patch.object(module, "validate", side_effect=fail_last):
            with self.assertRaises(MediaResearchError):
                restore_backup(self.repo.path, before_backup)
        self.assertEqual(calls, 3)
        self.assertEqual(self.repo.list_editions(), before)
        self.assertEqual(len(list(before_backup.parent.glob("before-restore-*.sqlite3"))), 1)

    def test_update_and_delete_restrictions(self):
        self.repo.initialize()
        edition = self.repo.create_edition("Album")
        track = self.repo.create_track("Track", edition_id=edition)
        other = self.repo.create_track("Other")
        media = self.repo.create_media(track, "physical", "Shelf")
        link = self.link(track)
        with self.assertRaises(MediaResearchError):
            self.repo.update_media(media, track_id=other)
        with self.assertRaises(MediaResearchError):
            self.repo.update_link(link, track_id=other)
        with self.assertRaises(MediaResearchError):
            self.repo.delete_edition(edition)
        self.repo.unlink(link)
        self.repo.delete_media(media)
        self.repo.delete_track(track)
        self.repo.delete_edition(edition)
        self.assertEqual(self.repo.list_editions(), [])
        self.assertEqual(len(self.repo.list_references()), 1)
        self.assertEqual(self.repo.list_links(), [])

    def test_fk_corruption_detected(self):
        self.repo.initialize()
        with closing(sqlite3.connect(self.repo.path)) as db:
            db.execute("INSERT INTO edition_tracks VALUES(1,999,'x',NULL,NULL,NULL,NULL,'x','x')")
            db.commit()
        with self.assertRaises(MediaResearchError):
            self.repo.list_tracks()


class MediaUpgradeTests(unittest.TestCase):
    """Version 1 databases and backups must survive the disc side column."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.paths = resolve_paths(library_root=Path(temp.name))
        initialize_database(self.paths.database_path)
        self.path = media_path(self.paths)

    def version_1(self):
        from jdl.media_research import database
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("PRAGMA journal_mode=DELETE")
            db.executescript(database.SCHEMA_V1_PATH.read_text(encoding="utf-8"))
            db.execute("INSERT INTO editions VALUES (1,'Old LP',NULL,NULL,NULL,NULL,1958,NULL,'t','t')")
            db.execute("INSERT INTO edition_tracks VALUES (1,1,'Old track',2,3,'note','t','t')")
            db.execute("INSERT INTO media_sources VALUES (1,1,'physical','Shelf',NULL,'t','t')")
            db.commit()
        return self.path.read_bytes()

    def version_2(self):
        from jdl.media_research import database
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("PRAGMA journal_mode=DELETE")
            db.executescript(database.SCHEMA_V2_PATH.read_text(encoding="utf-8"))
            sha = "a" * 64
            for statement in (
                    "recording_references VALUES (1,'s','p','%s','r','{}','t')" % sha,
                    "editions VALUES (1,'Old LP','A','L','N','LP',1958,'n','t','t')",
                    "edition_tracks VALUES (1,1,'Side track',NULL,'B',3,'note','t','t')",
                    "edition_tracks VALUES (2,NULL,'Loose track',2,NULL,NULL,NULL,'t','t')",
                    "media_sources VALUES (1,1,'physical','Shelf',NULL,'t','t')",
                    "recording_media_links VALUES (1,1,1,'confirmed','e',NULL,'t','t','t')",
                    "artwork_assets VALUES ('%s','PNG',1,1,1,'%s',1)" % (sha, sha),
                    "artworks VALUES (1,1,'%s',1,NULL,NULL,NULL,'a.png','t','t')" % sha):
                db.execute("INSERT INTO " + statement)
            db.commit()
        return self.path.read_bytes()

    def test_version_2_keeps_every_row_and_the_original(self):
        from jdl.media_research import database
        from jdl.media_research.gallery import media_snapshot
        original = self.version_2()
        def rows():
            with closing(sqlite3.connect(self.path)) as db:
                return {t: db.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall() for t in database.TABLES
                        if f"CREATE TABLE {t} " in database.SCHEMA_V2_PATH.read_text(encoding="utf-8")}
        before = rows()
        repository = MediaRepository(self.paths)
        self.assertEqual(rows(), before)
        self.assertTrue(all(before.values()))
        self.assertEqual(media_snapshot(repository)["edition_album_origins"], [])
        kept, = (self.path.parent / "backups").glob("before-upgrade-v2-*.sqlite3")
        self.assertEqual(kept.read_bytes(), original)

    def test_failed_version_2_upgrade_leaves_original(self):
        from unittest.mock import patch
        original = self.version_2()
        for target, change in (("os.replace", dict(side_effect=OSError("stop"))),
                               ("_contents", dict(side_effect=[1, 2])), ("os.link", dict(side_effect=OSError("full")))):
            with self.subTest(target), patch("jdl.media_research.database." + target, **change):
                with self.assertLogs("jdl.media_research.repository", "WARNING"):
                    MediaRepository(self.paths)
            self.assertEqual(self.path.read_bytes(), original)
            self.assertEqual(list(self.path.parent.glob(".media-upgrade-*")), [])

    def test_older_backups_can_be_restored(self):
        from jdl.media_research import restore_backup
        for version in (self.version_1, self.version_2):
            with self.subTest(version.__name__):
                self.path.unlink(missing_ok=True)
                version()
                with closing(sqlite3.connect(self.path)) as db:
                    db.execute("DELETE FROM artworks") if version == self.version_2 else None
                    db.execute("DELETE FROM artwork_assets") if version == self.version_2 else None
                    db.commit()
                saved = self.path.with_name("saved.sqlite3")
                saved.write_bytes(self.path.read_bytes())
                raw = saved.read_bytes()
                repository = MediaRepository(self.paths)
                repository.create_edition("Later")
                restore_backup(self.path, saved)
                self.assertEqual([e["title"] for e in repository.list_editions()], ["Old LP"])
                self.assertEqual(saved.read_bytes(), raw)

    def test_unknown_versions_are_left_alone(self):
        self.version_2()
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("PRAGMA user_version=9")
        raw = self.path.read_bytes()
        with self.assertRaises(MediaResearchError):
            MediaRepository(self.paths).list_editions()
        self.assertEqual(self.path.read_bytes(), raw)

    def test_upgrade_preserves_rows_and_original(self):
        original = self.version_1()
        repository = MediaRepository(self.paths)
        track, = repository.list_tracks()
        self.assertEqual((track["disc_number"], track["disc_side"], track["track_number"], track["notes"]),
                         (2, None, 3, "note"))
        self.assertEqual(len(repository.list_media()), 1)
        kept, = (self.path.parent / "backups").glob("before-upgrade-v1-*.sqlite3")
        self.assertEqual(kept.read_bytes(), original)
        upgraded = self.path.read_bytes()
        MediaRepository(self.paths)
        self.assertEqual(self.path.read_bytes(), upgraded)

    def test_failed_upgrade_leaves_original(self):
        from unittest.mock import patch
        original = self.version_1()
        with patch("jdl.media_research.database.os.replace", side_effect=OSError("stop")):
            with self.assertLogs("jdl.media_research.repository", "WARNING"):
                MediaRepository(self.paths)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(list(self.path.parent.glob(".media-upgrade-*")), [])

    def test_side_letters_and_disc_numbers(self):
        repository = MediaRepository(self.paths)
        repository.initialize()
        track = repository.create_track("Side", disc_number="ｂ")
        def disc():
            row, = repository.list_tracks()
            return row["disc_number"], row["disc_side"]
        self.assertEqual(disc(), (None, "B"))
        repository.update_track(track, title="Renamed")
        self.assertEqual(disc(), (None, "B"))
        repository.update_track(track, disc_number="2")
        self.assertEqual(disc(), (2, None))
        repository.update_track(track, disc_number="a")
        self.assertEqual(disc(), (None, "A"))
        repository.update_track(track, disc_number=None)
        self.assertEqual(disc(), (None, None))
        for value in ("AB", "0", "-1", "面"):
            with self.subTest(value=value), self.assertRaises(MediaResearchError):
                repository.update_track(track, disc_number=value)


class RealImporterIntegrationTests(unittest.TestCase):
    def test_existing_importer_output(self):
        try:
            from common_json_fixtures import ReviewFixture
        except ModuleNotFoundError as exc:
            if exc.name == "bs4":
                self.skipTest("beautifulsoup4 unavailable in verification runtime")
            raise
        from jdl.storage import import_document
        fixture = ReviewFixture()
        fixture.setUp()
        document = fixture.convert()
        document["source_snapshots"][0]["media_type"] = "text/html"
        with tempfile.TemporaryDirectory() as tmp:
            paths = resolve_paths(library_root=Path(tmp))
            initialize_database(paths.database_path)
            input_path = Path(tmp)/"fixture.json"
            input_path.write_text(json.dumps(document),encoding="utf-8")
            result = import_document(paths.database_path,input_path)
            self.assertEqual(result.status,"imported_new_source",result)
            repo = MediaRepository(paths)
            repo.initialize()
            track = repo.create_track("Test")
            repo.link_recording(track,source_document_id=document["sources"][0]["source_document_id"],
                artifact_id=1,payload_sha256=result.payload_sha256,
                recording_id=document["recordings"][0]["recording_id"],confirmation="confirmed")
            self.assertEqual(repo.list_references()[0]["state"],"active")


if __name__ == "__main__":
    unittest.main()
