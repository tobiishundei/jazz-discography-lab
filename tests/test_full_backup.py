"""One archive of every research asset. All data is invented."""
from collections import namedtuple
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest import mock
from zipfile import ZipFile

from test_album_library import LibraryCase

from PIL import Image
from jdl import full_backup
from jdl.album_research.backup import restore_backup as restore_albums
from jdl.full_backup import ALBUM_NAME, FullBackupError, MANIFEST, MEDIA_NAME, contents, create_full_backup, verify_archive
from jdl.media_research import ArtworkRepository, MediaRepository, restore_media_bundle
from jdl.paths import resolve_paths
from jdl.storage import list_sources
from jdl.storage.restore import restore_database
from jdl.web.i18n import translate

CORE_NAME = "database/jazz-discography-lab.sqlite3"


class FullBackupCase(LibraryCase):
    def setUp(self):
        config = tempfile.TemporaryDirectory()
        self.addCleanup(config.cleanup)
        patcher = mock.patch.dict(os.environ, {"JDL_CONFIG_ROOT": config.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        super().setUp()

    def fill(self):
        self.register()
        self.media = MediaRepository(self.paths)
        self.media.initialize()
        edition = self.media.create_edition("Invented edition")
        image = self.root / "cover.png"
        Image.new("RGB", (60, 40), (10, 60, 90)).save(image)
        ArtworkRepository(self.media).register(image, edition_id=edition, primary=True)
        archive = self.paths.html_root / "archive"
        archive.mkdir(parents=True, exist_ok=True)
        (self.paths.html_root / "ジャズ sample.html").write_bytes(b"<p>first</p>")
        (archive / ("a" * 64 + ".html")).write_bytes(b"<p>second</p>")
        (archive / ".pending-1").write_bytes(b"unfinished")
        self.dictionary = b'{"version": 1, "entries": []}\n'
        self.paths.user_role_dictionary_path.parent.mkdir(parents=True, exist_ok=True)
        self.paths.user_role_dictionary_path.write_bytes(self.dictionary)

    def originals(self):
        """Every file of the library and settings, apart from saved archives."""
        return {path: path.read_bytes() for root in (self.root, self.paths.config_root)
                for path in root.rglob("*") if path.is_file() and path.parent != self.paths.backup_root}

    def assert_nothing_left(self):
        self.assertEqual(list(self.paths.backup_root.iterdir()) if self.paths.backup_root.exists() else [], [])

    def extract(self, result):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        with ZipFile(result.path) as archive:
            archive.extractall(folder.name)
        return Path(folder.name)


class FullBackupTests(FullBackupCase):
    def test_archive_holds_every_part_and_changes_nothing(self):
        self.fill()
        before = self.originals()
        result = create_full_backup(self.paths)
        self.assertEqual(self.originals(), before)
        self.assertEqual([p.name for p in self.paths.backup_root.iterdir()], [result.path.name])
        self.assertRegex(result.path.name, r"^jdl-all-manual-\d{8}-\d{6}-\d{6}Z\.zip$")
        self.assertEqual(result.path.stat().st_mode & 0o777, 0o600)
        manifest = verify_archive(result.path)
        html = {"html/ジャズ sample.html": b"<p>first</p>", "html/archive/" + "a" * 64 + ".html": b"<p>second</p>"}
        self.assertEqual(set(manifest["files"]), {CORE_NAME, MEDIA_NAME, ALBUM_NAME, "dictionaries/user-roles.json", *html})
        with ZipFile(result.path) as archive:
            for name, raw in {**html, "dictionaries/user-roles.json": self.dictionary}.items():
                self.assertEqual(archive.read(name), raw)
                self.assertEqual(manifest["files"][name], {"sha256": hashlib.sha256(raw).hexdigest(), "size": len(raw)})
        self.assertEqual({part: value["state"] for part, value in manifest["parts"].items()},
                         dict.fromkeys(full_backup.PARTS, "present"))
        self.assertEqual(manifest["parts"]["core"]["rows"]["source_documents"], 1)
        self.assertEqual(manifest["parts"]["media"]["rows"]["editions"], 1)
        self.assertEqual(manifest["parts"]["album"]["rows"]["album_sources"], 1)

    def test_missing_parts_are_recorded_and_not_created(self):
        manifest = verify_archive(create_full_backup(self.paths).path)
        self.assertEqual(set(manifest["files"]), {CORE_NAME})
        self.assertEqual([p for p, v in manifest["parts"].items() if v["state"] == "absent"],
                         ["media", "album", "html", "dictionaries"])
        self.assertFalse((self.root / "media-research").exists())
        self.assertFalse((self.root / "album-research").exists())

    def test_each_part_can_be_restored_with_the_existing_commands(self):
        self.fill()
        folder = self.extract(create_full_backup(self.paths))
        albums = self.state()
        self.media.create_edition("Added later")
        self.register(name="Later catalog", artist="Alan Example", url="https://example.test/later/")
        with sqlite3.connect(self.paths.database_path) as db:
            db.execute("UPDATE source_documents SET name='Changed later'")
        db.close()
        restore_database(self.paths.database_path, folder / CORE_NAME)
        restore_media_bundle(self.media.path, folder / MEDIA_NAME)
        restore_albums(self.store.path, folder / ALBUM_NAME)
        self.assertEqual([row["title"] for row in self.media.list_editions()], ["Invented edition"])
        self.assertEqual(self.state(), albums)
        self.assertEqual([row["name"] for row in list_sources(self.paths.database_path)], ["Sample Discography"])

    def test_all_databases_are_reserved_together(self):
        self.fill()
        seen = []
        real = full_backup.core_backup.snapshot_locked

        def snapshot(*args):
            for path in (self.paths.database_path, self.media.path, self.store.path):
                db = sqlite3.connect(path, timeout=0, isolation_level=None)
                with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                    db.execute("BEGIN IMMEDIATE")
                db.close()
                seen.append(path)
            return real(*args)

        with mock.patch.object(full_backup.core_backup, "snapshot_locked", side_effect=snapshot):
            create_full_backup(self.paths)
        self.assertEqual(len(seen), 3)

    def test_a_busy_or_broken_part_leaves_no_archive(self):
        self.fill()
        self.store.path.write_bytes(b"not a database")
        before = self.originals()
        with self.assertRaises(FullBackupError) as caught:
            create_full_backup(self.paths)
        self.assertEqual(caught.exception.code, "album")
        self.assertEqual(self.originals(), before)
        self.assert_nothing_left()
        self.assertEqual(contents(self.paths)["items"][2]["state"], "present")

    def test_a_missing_managed_image_is_reported(self):
        self.fill()
        next((self.media.path.parent / "artworks" / "originals").rglob("*.png")).unlink()
        with self.assertRaises(FullBackupError) as caught:
            create_full_backup(self.paths)
        self.assertEqual(caught.exception.code, "media")
        self.assert_nothing_left()

    def test_a_damaged_archive_is_not_kept(self):
        self.fill()
        real = full_backup._add

        def damaged(archive, name, path):
            record = real(archive, name, path)
            return dict(record, sha256="0" * 64) if name.startswith("html/") else record

        with mock.patch.object(full_backup, "_add", side_effect=damaged), self.assertRaises(FullBackupError):
            create_full_backup(self.paths)
        self.assert_nothing_left()

    def test_a_file_changed_while_reading_is_refused(self):
        self.fill()
        real = os.fstat
        changed = self.paths.html_root / "ジャズ sample.html"
        inode, calls = changed.stat().st_ino, []

        def fstat(fd):
            result = real(fd)
            if result.st_ino == inode:
                calls.append(fd)
                if len(calls) == 1:
                    changed.write_bytes(b"<p>longer than before</p>")
            return result

        with mock.patch.object(full_backup.os, "fstat", side_effect=fstat), self.assertRaises(FullBackupError) as caught:
            create_full_backup(self.paths)
        self.assertEqual(caught.exception.code, "html")
        self.assert_nothing_left()

    def test_links_are_not_followed_but_are_recorded(self):
        self.fill()
        with tempfile.TemporaryDirectory() as outside:
            (Path(outside) / "private.html").write_text("outside")
            (self.paths.html_root / "file.html").symlink_to(Path(outside) / "private.html")
            (self.paths.html_root / "folder").symlink_to(outside, target_is_directory=True)
            result = create_full_backup(self.paths)
        self.assertEqual(result.skipped, ("html/file.html", "html/folder"))
        manifest = verify_archive(result.path)
        self.assertEqual(manifest["skipped"], list(result.skipped))
        self.assertFalse({"html/file.html", "html/folder/private.html"} & set(manifest["files"]))

    def test_too_little_space_stops_before_writing(self):
        usage = namedtuple("usage", "total used free")(10, 9, 1)
        with mock.patch.object(full_backup.shutil, "disk_usage", return_value=usage):
            with self.assertRaises(FullBackupError) as caught:
                create_full_backup(self.paths)
        self.assertEqual(caught.exception.code, "space")
        self.assert_nothing_left()

    def test_only_the_selected_database_is_included(self):
        other = resolve_paths(library_root=self.root, database_path=self.root / "other.sqlite3")
        other.database_path.write_bytes(self.original)
        self.fill()
        manifest = verify_archive(create_full_backup(other).path)
        self.assertIn("database/other.sqlite3", manifest["files"])
        self.assertEqual(manifest["parts"]["media"], {"state": "absent"})


class FullBackupPageTests(FullBackupCase):
    def post(self, **data):
        return self.client.post("/sources/backup/all", data=data, base_url=self.BASE)

    def test_page_shows_contents_and_creates_a_backup(self):
        self.fill()
        page = self.client.get("/sources/backups", base_url=self.BASE).get_data(as_text=True)
        section = page.split('id="full-backup"')[1].split("</section>")[0]
        for part in full_backup.PARTS:
            self.assertIn(translate("en", "management.full_backup_part_" + part), section)
        self.assertNotIn(translate("en", "management.full_backup_state_absent") + "</td>", section)
        response = self.post(csrf="fixture-token")
        self.assertEqual(response.status_code, 200)
        saved, = self.paths.backup_root.glob("*.zip")
        self.assertIn(saved.name, response.get_data(as_text=True))
        self.assertIn('href="/sources/backups"', response.get_data(as_text=True))
        page = self.client.get("/sources/backups", base_url=self.BASE).get_data(as_text=True)
        self.assertEqual(page.count(saved.name), 1)

    def test_request_needs_the_form_token(self):
        self.assertEqual(self.post().status_code, 400)
        self.assertEqual(self.client.get("/sources/backup/all", base_url=self.BASE).status_code, 405)
        self.assert_nothing_left()

    def test_failure_names_the_part(self):
        self.fill()
        self.store.path.write_bytes(b"not a database")
        with self.assertLogs(level="ERROR"):
            response = self.post(csrf="fixture-token")
        self.assertEqual(response.status_code, 409)
        self.assertIn(translate("en", "management.full_backup_part_album"), response.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
