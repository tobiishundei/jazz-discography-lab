"""Deleting an edition with everything registered under it. All data is invented."""
from contextlib import closing
from io import BytesIO
import sqlite3
from unittest import mock

from PIL import Image

from test_album_editions import EditionCase

from jdl.media_research import ArtworkRepository, EditionDeletion, MediaResearchError, RecordingNotes, restore_media_bundle
from jdl.media_research import edition_deletion
from jdl.media_research.repository import ChangedEditionError
from jdl.web.i18n import translate

PARTS = ("edition_tracks", "media_sources", "recording_media_links", "artworks", "edition_album_origins",
         "recording_note_tracks")


class DeletionCase(EditionCase):
    def setUp(self):
        super().setUp()
        self.submit()  # Edition 1 with tracks, recording links and its album.
        self.art = ArtworkRepository(self.media)
        self.deletion = EditionDeletion(self.media)
        self.picture = self.root / "cover.png"
        data = BytesIO()
        Image.new("RGB", (20, 20)).save(data, "PNG")
        self.picture.write_bytes(data.getvalue())
        self.song = self.root / "song.flac"
        self.song.write_bytes(b"music")
        self.media.create_media(self.media.list_tracks()[0]["track_id"], "local_file", str(self.song))
        self.art.register(self.picture, edition_id=1, primary=True)
        RecordingNotes(self.media).add_track(RecordingNotes(self.media).create("Mine"), 1, basis=None, confirmation="confirmed")
        self.other = self.media.create_edition("Other")
        self.other_track = self.media.create_track("Kept", edition_id=self.other)
        self.loose = self.media.create_track("Loose")
        self.media.create_media(self.other_track, "physical", "Shelf")

    def backups(self):
        return list((self.media.path.parent / "backups").glob("media-before-delete-*.zip"))

    def rows(self):
        with closing(sqlite3.connect(self.media.path)) as db:
            ties = [dict(track_id=row[0]) for row in db.execute("SELECT track_id FROM recording_note_tracks")]
        return super().rows() | {"recording_note_tracks": ties}

    def expected(self):
        rows = self.rows()
        tracks = {row["track_id"] for row in rows["edition_tracks"] if row["edition_id"] == 1}
        return {name: sum(row["track_id"] in tracks if name in ("media_sources", "recording_media_links",
                                                                 "recording_note_tracks")
                          else row["edition_id"] == 1 for row in rows[name]) for name in PARTS}


class DeletionTests(DeletionCase):
    def test_everything_under_the_edition_goes_and_nothing_else(self):
        core = self.paths.database_path.read_bytes()
        references = self.media.list_references()
        counts, fingerprint = self.deletion.preview(1)
        self.assertEqual(counts, self.expected())
        self.assertTrue(all(counts.values()), counts)
        self.deletion.delete(1, fingerprint)
        rows = self.rows()
        self.assertEqual([row["edition_id"] for row in rows["editions"]], [self.other])
        self.assertEqual([row["track_id"] for row in rows["edition_tracks"]], [self.other_track, self.loose])
        self.assertEqual([row["locator"] for row in rows["media_sources"]], ["Shelf"])
        for name in ("recording_media_links", "artworks", "edition_album_origins", "recording_note_tracks"):
            self.assertEqual(rows[name], [], name)
        self.assertEqual(self.media.list_references(), references)
        self.assertTrue(references)
        self.assertEqual(self.song.read_bytes(), b"music")
        self.assertTrue(self.picture.exists())
        self.assertEqual(self.paths.database_path.read_bytes(), core)

    def test_the_backup_restores_the_state_before(self):
        before = self.media_state()
        saved = self.deletion.delete(1, self.deletion.preview(1)[1])
        self.assertEqual(self.backups(), [saved])
        self.assertNotEqual(self.media_state(), before)
        self.assertEqual(len(self.art.purge_unused()["removed"]), 2)  # The managed copy and its thumbnail.
        restore_media_bundle(self.media.path, saved)
        self.assertEqual(self.media_state(), before)
        self.assertEqual(self.art.read_image(1, thumbnail=False)[0], self.picture.read_bytes())

    def test_an_image_another_edition_uses_stays(self):
        kept = self.art.register(self.picture, edition_id=self.other)
        self.deletion.delete(1, self.deletion.preview(1)[1])
        self.assertEqual(self.art.purge_unused(), {"removed": [], "skipped": []})
        self.assertEqual(self.art.read_image(kept, thumbnail=False)[0], self.picture.read_bytes())

    def test_any_change_after_the_confirmation_stops_the_deletion(self):
        track = self.media.list_tracks()[0]["track_id"]
        changes = (lambda: self.media.update_edition(1, notes="Mine"),
                   lambda: self.media.create_track("More", edition_id=1),
                   lambda: self.media.create_media(track, "physical", "Box"),
                   lambda: self.media.update_link(self.media.list_links()[0]["link_id"], confirmation="confirmed"),
                   lambda: self.art.register(self.picture, edition_id=1),
                   lambda: self.origins.unlink(1))
        for number, change in enumerate(changes):
            with self.subTest(change=number):
                fingerprint = self.deletion.preview(1)[1]
                change()
                before = self.media_state()
                with self.assertRaises(ChangedEditionError):
                    self.deletion.delete(1, fingerprint)
                self.assertEqual(self.media_state(), before)
        fingerprint = self.deletion.preview(1)[1]
        self.media.create_track("Elsewhere", edition_id=self.other)
        self.assertEqual(self.deletion.preview(1)[1], fingerprint)
        self.assertEqual(self.backups(), [])

    def test_nothing_is_deleted_without_a_backup_or_halfway(self):
        before = self.media_state()
        fingerprint = self.deletion.preview(1)[1]
        with mock.patch.object(edition_deletion, "_bundle_locked", side_effect=OSError("full")):
            with self.assertRaises(OSError):
                self.deletion.delete(1, fingerprint)
        self.assertEqual(self.media_state(), before)
        with mock.patch.object(ArtworkRepository, "_forget_unused", side_effect=MediaResearchError("late")):
            with self.assertRaises(MediaResearchError):
                self.deletion.delete(1, fingerprint)
        self.assertEqual(self.media_state(), before)


class DeletionPageTests(DeletionCase):
    PATH = "/media/edition/1/delete"

    def fields(self, path=PATH):
        form = self.soup(path).select_one("main form")
        return {field["name"]: field["value"] for field in form.select("input[name]")}

    def test_from_the_edition_to_the_list_it_was_opened_from(self):
        origin = "gallery?q=First&view=list"
        for lang in ("ja", "en"):
            self.client.set_cookie("jdl_language", lang, domain="127.0.0.1")
            edition = self.soup("/media/edition/1?origin=gallery?q%3DFirst%26view%3Dlist")
            link = edition.select_one("main a.button-danger")
            self.assertEqual(link.get_text(strip=True), translate(lang, "media.edition_delete_title"))
            self.assertIsNone(link.find_parent("details"))
            page = self.soup(link["href"])
            shown = {row.th.get_text(): row.td.get_text() for row in page.select("main table tr")}
            self.assertEqual(shown, {translate(lang, "media.edition_delete_" + name): str(count)
                                     for name, count in self.expected().items()})
            self.assertTrue(page.select_one("[name=confirm]").has_attr("required"))
        self.assertEqual(self.backups(), [])  # Looking does not change anything.
        fields = self.fields(link["href"])
        self.assertEqual(fields["origin"], origin)
        response = self.send(self.PATH, **fields)
        self.assertEqual((response.status_code, response.location), (303, "/media/gallery?q=First&view=list"))
        saved, = self.backups()
        self.assertIn(saved.name, self.soup("/media/gallery").get_text())
        self.assertIn(translate("en", "management.before_deletion"),
                      self.soup("/sources/backups").select_one("#media-backup").get_text())
        self.soup(self.PATH, 404)
        self.assertEqual(self.send(self.PATH, **fields).status_code, 404)

    def test_unconfirmed_changed_or_forged_requests_delete_nothing(self):
        self.client.set_cookie("jdl_language", "en", domain="127.0.0.1")
        fields = self.fields()
        unconfirmed = {key: value for key, value in fields.items() if key != "confirm"}
        response = self.send(self.PATH, **unconfirmed)
        self.assertEqual(response.status_code, 400)
        self.assertIn(translate("en", "media.edition_delete_unconfirmed"), response.get_data(as_text=True))
        self.media.create_track("More", edition_id=1)
        response = self.send(self.PATH, **fields)
        self.assertEqual(response.status_code, 400)
        self.assertIn(translate("en", "media.edition_delete_changed"), response.get_data(as_text=True))
        self.assertEqual(self.send(self.PATH, **dict(fields, csrf="x")).status_code, 400)
        self.assertEqual(self.send("/media/action", action="delete_edition", edition_id="1", confirm="1").status_code, 400)
        self.assertEqual(len(self.media.list_editions()), 2)
        self.assertEqual(self.backups(), [])

    def test_a_failed_backup_is_reported(self):
        fields = self.fields()
        with mock.patch.object(edition_deletion, "_bundle_locked", side_effect=OSError("full")):
            self.assertEqual(self.send(self.PATH, **fields).status_code, 400)
        self.assertEqual(len(self.media.list_editions()), 2)
