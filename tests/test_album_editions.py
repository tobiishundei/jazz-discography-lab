"""Editions registered from album pages: registration, ties, undoing, and pages. All data is invented."""
from contextlib import closing
import json
import sqlite3
import unittest
from unittest import mock

from test_album_library import SAMPLE, SESSIONS, URL, LibraryCase

from bs4 import BeautifulSoup
from jdl.media_research import (AlbumOrigins, ArtworkRepository, MediaRepository, MediaResearchError,
                                StaleRecordingError, create_backup, restore_backup)
from jdl.media_research import references
from jdl.media_research.album_origins import AlreadyRegisteredError, RegistrationChangedError
from jdl.media_research.backup import fingerprint
from jdl.media_research.database import TABLES, connect_media
from jdl.media_research.gallery import media_snapshot
from jdl.web.album_edition_views import releases, title_parts
from jdl.web.i18n import translate


class EditionCase(LibraryCase):
    def setUp(self):
        super().setUp()
        self.register()
        self.media = MediaRepository(self.paths)
        self.origins = AlbumOrigins(self.media)

    def rows(self):
        return media_snapshot(self.media)

    def counts(self):
        rows = self.rows()
        return tuple(len(rows[name]) for name in ("editions", "edition_tracks", "recording_media_links",
                                                  "edition_album_origins"))

    def media_state(self):
        with closing(connect_media(self.media.path)) as db:
            return fingerprint(db)

    def soup(self, path, status=200):
        response = self.get(path)
        self.assertEqual(response.status_code, status, path)
        return BeautifulSoup(response.data, "html.parser")

    def send(self, path, **data):
        with self.client.session_transaction(base_url=self.BASE) as session:
            data.setdefault("csrf", session["csrf"])
        return self.client.post(path, data=data, base_url=self.BASE)

    def form(self, anchor="first", release="album", mode="new", **changes):
        """The fields the page offers, as a browser would submit them."""
        page = self.soup(f"/albums/edition?analysis=1&anchor={anchor}&release={release}")
        form = next(f for f in page.select("form") if f.select_one(f"[name=mode][value={mode}]"))
        data = {field["name"]: field.get("value", "") if field.name == "input" else field.get_text()
                for field in form.select("input[name], textarea[name]") if field.get("type") != "checkbox"}
        return data | changes

    def submit(self, *args, **changes):
        return self.send("/albums/edition", **self.form(*args, **changes))


class RegistrationTests(EditionCase):
    def test_the_album_becomes_an_edition_without_guessing(self):
        self.assertFalse(self.media.path.exists())
        self.assertFalse(self.soup("/albums/edition?analysis=1&anchor=first").select("[name=mode][value=existing]"))
        self.assertFalse(self.media.path.exists())  # Looking does not create anything.
        response = self.submit()
        self.assertEqual((response.status_code, response.location), (303, "/media/edition/1"))
        rows = self.rows()
        edition, = rows["editions"]
        self.assertEqual({k: edition[k] for k in ("title", "artist", "label", "catalog_number", "medium", "release_year")},
                         dict(title="Imaginary Album", artist=None, label="Blue Note", catalog_number="BLP 9001",
                              medium=None, release_year=1961))
        self.assertEqual([t["title"] for t in rows["edition_tracks"]],
                         ["First Tune", "Second Tune", "Third Tune", "Fourth Tune"])
        self.assertEqual({(t["disc_number"], t["disc_side"], t["track_number"]) for t in rows["edition_tracks"]},
                         {(None, None, None)})
        self.assertEqual(rows["edition_tracks"][1]["notes"], "Example Studio, NYC, January 5, 1960 · 2. SR-2")
        self.assertEqual({link["confirmation"] for link in rows["recording_media_links"]}, {"needs_review"})
        evidence = {r["reference_id"]: json.loads(r["evidence_json"])["title_raw"] for r in rows["recording_references"]}
        self.assertEqual([(link["track_id"], evidence[link["reference_id"]]) for link in rows["recording_media_links"]],
                         [(1, "First Tune"), (2, "Second Tune"), (3, "Third Tune"), (4, "Fourth Tune")])
        self.assertEqual({r["state"] for r in self.media.list_references()}, {"active"})
        origin, = rows["edition_album_origins"]
        self.assertEqual((origin["source_url"], origin["anchor"], origin["release_kind"], origin["release_raw"]),
                         (URL, "first", "album", "Blue Note BLP 9001"))
        self.assertEqual(json.loads(origin["evidence_json"])["album_title_raw"], "Imaginary Album")
        self.assertEqual(self.paths.database_path.read_bytes(), self.original)

    def test_a_reissue_is_registered_without_tracks(self):
        data = self.form(release="2")
        self.assertEqual((data["label"], data["catalog_number"], data["release_year"]), ("Prestige", "PRCD-7001-2", "1992"))
        self.assertEqual(self.send("/albums/edition", **data).status_code, 303)
        self.assertEqual(self.counts(), (1, 0, 0, 1))
        self.assertEqual(self.rows()["edition_album_origins"][0]["release_kind"], "related")

    def test_only_a_current_check_links_recordings(self):
        self.store.delete(1, self.store.set_enabled(1, 1, False) or 2, "Sample Catalog")
        self.register(check=False)
        self.assertIn(translate("en", "album.edition.no_check"),
                      self.soup("/albums/edition?analysis=1&anchor=first").get_text())
        self.assertEqual(self.submit().status_code, 303)
        self.assertEqual(self.counts(), (1, 4, 0, 1))
        data = self.form(anchor="second")
        self.assertTrue(self.store.add_check(1, 1, **self.check()))
        self.assertEqual(self.send("/albums/edition", **data).status_code, 409)  # The shown check is gone.
        from jdl.storage import activate_document, list_documents
        self.add_sessions(SESSIONS.replace(b"Fifth Tune", b"Other Tune"))
        newest = list_documents(self.paths.database_path, self.session_id)[-1]["common_json_document_id"]
        activate_document(self.paths.database_path, self.session_id, newest)
        self.assertEqual(self.submit("second").status_code, 303)  # That check is old now.
        self.assertEqual(self.counts(), (2, 5, 0, 2))

    def test_repeating_needs_a_confirmation(self):
        data = self.form()
        self.assertEqual([self.send("/albums/edition", **data).status_code for _ in range(2)], [303, 409])
        self.assertEqual(self.counts()[0], 1)
        self.assertIsNotNone(self.soup("/albums/edition?analysis=1&anchor=first").select_one("[name=again][required]"))
        self.assertEqual(self.submit(again="1").status_code, 303)
        self.assertEqual(self.submit(release="1").status_code, 303)  # Another release of the same album.
        self.assertEqual(self.counts()[0], 3)

    def test_an_existing_edition_is_tied_but_not_changed(self):
        self.media.initialize()
        key = self.media.create_edition("My LP", label="Blue Note", catalog_number="blp9001")
        other = self.media.create_edition("Other", label="Blue Note", catalog_number="BLP 9002")
        before = self.media.list_editions()
        page = self.soup("/albums/edition?analysis=1&anchor=first")
        self.assertIsNone(page.select_one("select[name=edition_id] option[selected]"))
        found = {a["href"].split("?")[0] for a in page.select("main a") if "/media/edition/" in a["href"]}
        self.assertEqual(found, {f"/media/edition/{key}"})
        self.assertLess(page.get_text().index("BLP".lower() + "9001"),
                        page.get_text().index(translate("en", "album.edition.new")))  # Seen before registering.
        self.assertEqual([self.submit(mode="existing", edition_id=str(key)).status_code for _ in range(2)], [303, 409])
        self.assertEqual(self.submit(mode="existing", edition_id="99").status_code, 400)
        self.assertEqual((self.media.list_editions(), self.counts()), (before, (2, 0, 0, 1)))
        self.assertFalse(self.origins.can_cancel(key))
        with self.assertRaises(RegistrationChangedError):
            self.origins.cancel(key)
        self.assertEqual(self.origins.unlink(1), key)
        self.assertEqual((self.media.list_editions(), self.counts()), (before, (2, 0, 0, 0)))
        self.assertNotEqual(key, other)

    def test_a_failure_registers_nothing(self):
        self.media.initialize()
        origin = dict(source_url=URL, anchor="first", release_kind="album", release_raw=None,
                      content_sha256="0" * 64, evidence={})
        artifact = dict(source_document_id=self.session_id, artifact_id=1,
                        payload_sha256=self.sessions()[self.session_id]["payload_sha256"])
        recording = self.check()["results"]["first"]["sessions"][0]["tracks"][0]["recording"]["recording_id"]
        good = ("First Tune", None, recording, None)
        before = self.media_state()
        for tracks, target, changes in (
                ([good, ("", None, None, None)], artifact, {}), ([good, ("X", None, "missing", None)], artifact, {}),
                ([good], artifact | dict(payload_sha256="0" * 64), {}), ([good], artifact, dict(content_sha256="x")),
                ([good], artifact, dict(release_kind="guess"))):
            with self.subTest(changes=changes, target=target["payload_sha256"][:4]), self.assertRaises(MediaResearchError):
                self.origins.register(dict(title="Album"), origin | changes, tracks=tracks, artifact=target)
            self.assertEqual(self.media_state(), before)
        with self.assertRaises(StaleRecordingError):
            self.origins.register(dict(title="A"), origin, tracks=[good], artifact=artifact | dict(artifact_id=9))
        self.origins.register(dict(title="Album"), origin, tracks=[good], artifact=artifact)
        with self.assertRaises(AlreadyRegisteredError):
            self.origins.register(dict(title="Album"), origin)

    def test_many_tracks_read_the_source_once(self):
        with mock.patch("jdl.media_research.references._document", wraps=references._document) as read:
            self.submit()
        self.assertEqual(read.call_count, 1)

    def test_title_proposals(self):
        for title, expected in (("Ann Example - Blue Page", ("Ann Example", "Blue Page")), ("Blue Page", (None, "Blue Page")),
                                ("A - B - C", (None, "A - B - C")), ("Self-Titled", (None, "Self-Titled"))):
            self.assertEqual(title_parts(title), expected)
        self.assertEqual([r["key"] for r in releases(self.page["albums"][0])], ["album", "1", "2"])


class UndoTests(EditionCase):
    def test_an_unchanged_registration_is_undone_as_a_whole(self):
        self.media.initialize()
        kept = self.media.create_edition("Kept")
        self.media.create_track("Kept track", edition_id=kept)
        self.submit()
        page = self.soup("/media/edition/2")
        self.assertIsNotNone(page.select_one("#edition-albums [name=action][value=cancel]"))
        self.assertEqual(self.send("/albums/edition/action", action="cancel", edition_id="2").status_code, 400)
        response = self.send("/albums/edition/action", action="cancel", edition_id="2", confirm="1")
        self.assertEqual((response.status_code, response.location), (303, "/media/gallery"))
        self.assertEqual(self.counts(), (1, 1, 0, 0))
        self.assertEqual(self.submit().status_code, 303)  # It can be registered again.

    def test_any_later_change_prevents_undoing(self):
        def source():
            self.media.create_media(1, "physical", "Shelf")
        def link():
            self.media.update_link(1, confirmation="confirmed")
        changes = dict(
            source=source, confirmed=link, edition=lambda: self.media.update_edition(1, notes="mine"),
            track=lambda: self.media.update_track(2, track_number=5), removed=lambda: self.media.unlink(1) or
            self.media.delete_track(1), added=lambda: self.media.create_track("Mine", edition_id=1),
            tied=lambda: self.origins.link(1, dict(source_url=URL, anchor="second", release_kind="album",
                                                   release_raw=None, content_sha256="0" * 64, evidence={})))
        for name, change in changes.items():
            with self.subTest(name):
                self.media.path.unlink(missing_ok=True)
                self.submit()
                self.assertTrue(self.origins.can_cancel(1))
                change()
                before = self.media_state()
                self.assertFalse(self.origins.can_cancel(1))
                self.assertEqual(self.send("/albums/edition/action", action="cancel", edition_id="1",
                                           confirm="1").status_code, 409)
                self.assertEqual(self.media_state(), before)
                self.assertIsNone(self.soup("/media/edition/1").select_one("[name=action][value=cancel]"))

    def test_artwork_prevents_undoing(self):
        from io import BytesIO
        from PIL import Image
        self.submit()
        picture = self.root / "cover.png"
        data = BytesIO()
        Image.new("RGB", (20, 20)).save(data, "PNG")
        picture.write_bytes(data.getvalue())
        ArtworkRepository(self.media).register(picture, edition_id=1)
        self.assertFalse(self.origins.can_cancel(1))

    def test_deleting_an_edition_removes_its_origin(self):
        self.submit(release="1")
        self.media.delete_edition(1)
        self.assertEqual(self.counts(), (0, 0, 0, 0))


class EditionPageTests(EditionCase):
    def test_moving_between_album_and_edition(self):
        self.submit()
        for lang in ("ja", "en"):
            self.client.set_cookie("jdl_language", lang, domain="127.0.0.1")
            album = self.soup("/albums/detail?analysis=1&anchor=first&origin=albums?number=BLP")
            edition = self.soup(album.select_one("#album-editions li a")["href"])
            self.assertEqual(edition.select_one(".back-nav a")["href"], "/albums?number=BLP")
            back = edition.select_one("#edition-albums a")
            self.assertEqual(back.get_text(), "Imaginary Album")
            self.assertIn("anchor=first", back["href"])
            form = self.soup(album.select_one("#album-editions a.media-primary-link")["href"])
            self.assertEqual(form.select_one("nav a[aria-current]")["href"], "/albums")
            self.assertIn(translate(lang, "album.edition.tracks_line", tracks=4, linked=4), form.get_text())
            self.soup("/albums/edition?analysis=1&anchor=first&release=1")

    def test_origins_outlive_the_album_source(self):
        self.submit()
        self.store.set_enabled(1, 1, False)
        self.store.delete(1, 2, "Sample Catalog")
        section = self.soup("/media/edition/1").select_one("#edition-albums")
        self.assertIn("Blue Note BLP 9001", section.get_text())
        self.assertIsNone(section.select_one("a"))

    def test_an_unreadable_library_hides_nothing_else(self):
        self.media.path.parent.mkdir()
        self.media.path.write_bytes(b"not a database")
        with self.assertLogs(level="WARNING"):
            page = self.soup("/albums/detail?analysis=1&anchor=first")
        self.assertIn(translate("en", "album.edition.unavailable"), page.get_text())
        self.assertIn("First Tune", page.get_text())

    def test_refused_requests(self):
        for query, status in (("analysis=9&anchor=first", 409), ("analysis=1&anchor=none", 404),
                              ("analysis=1&anchor=first&release=9", 404), ("analysis=x&anchor=first", 400)):
            self.assertEqual(self.get("/albums/edition?" + query).status_code, status, query)
        for changes, status in ((dict(csrf="wrong"), 400), (dict(mode="other"), 400), (dict(title=""), 400),
                                (dict(release_year="soon"), 400), (dict(check="9"), 409)):
            self.assertEqual(self.send("/albums/edition", **self.form() | changes).status_code, status, changes)
        self.assertEqual(self.counts(), (0, 0, 0, 0))
        self.assertEqual(self.send("/albums/edition/action", action="other", confirm="1").status_code, 400)
        self.assertEqual(self.send("/albums/edition/action", action="unlink", origin_id="5", confirm="1").status_code, 400)


class RecoveryTests(EditionCase):
    def test_backups_include_origins(self):
        self.submit()
        saved, before = create_backup(self.media.path), self.media_state()
        self.origins.cancel(1)
        self.assertNotEqual(self.media_state(), before)
        restore_backup(self.media.path, saved)
        self.assertEqual(self.media_state(), before)
        self.assertEqual([row[0] for row in before], list(TABLES))

    def test_bundles_include_origins(self):
        from jdl.media_research import create_media_bundle, restore_media_bundle
        self.submit()
        saved, before = create_media_bundle(self.media.path), self.media_state()
        self.origins.unlink(1)
        restore_media_bundle(self.media.path, saved)
        self.assertEqual(self.media_state(), before)


if __name__ == "__main__":
    unittest.main()
