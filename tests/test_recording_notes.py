"""Recording notes: text, decisions, shared audio, recovery and pages. All data is invented."""
from contextlib import closing
import re
import sqlite3
from unittest import mock

from test_carry_over import CarryCase, dictionary_change
from test_album_library import SESSIONS

from jdl.media_research import (EditionDeletion, MediaRepository, MediaResearchError, RecordingNotes,
                                capture_recording, create_media_bundle, database, restore_media_bundle)
from jdl.media_research import recording_notes
from jdl.media_research.recording_notes import (MAX_BODY, AlreadyNotedError, ChangedNoteError, recording_place)
from jdl.storage.metadata import get_metadata, set_enabled
from jdl.web.i18n import translate

DATE = dict(item="Date", value="1 May 1958", basis="Label file", confirmation="confirmed")
PLACE = dict(item="Place", value="Hackensack", basis=None, confirmation="needs_review")
SURE = dict(basis="Same number", confirmation="confirmed")


class NoteCase(CarryCase):
    def setUp(self):
        super().setUp()
        self.notes = RecordingNotes(self.media)
        self.client.set_cookie("jdl_language", "en", domain="127.0.0.1")

    def t(self, key, **values):
        return translate("en", key, **values)

    def place(self, title="First Tune"):
        return recording_place(capture_recording(self.paths.database_path, **self.recording(title)))

    def member(self, title="First Tune", **changes):
        return dict(dict(place=self.place(title), evidence=dict(source_name="Sample", title=title, matrix="SR", dates=[],
                                                                 personnel=[], releases_raw=None), **SURE), **changes)

    def fields(self, path, submit):
        """What a browser would send for the form whose button has this text."""
        page = self.soup(path)
        form = next(f for f in page.select("main form") for b in f.select("button") if b.get_text(strip=True) == submit)
        data = {}
        for field in form.select("[name]"):
            if field.name == "select":
                chosen = field.select_one("option[selected]") or field.select_one("option")
                data[field["name"]] = chosen["value"]
            elif field.name == "textarea":
                data[field["name"]] = field.get_text().removeprefix("\n")
            elif field.get("type") != "checkbox" or field.has_attr("checked"):
                data[field["name"]] = field.get("value", "")
        return data

    def address(self, title, path="/recordings/detail"):
        ref = self.recording(title)
        return (f"{path}?source_id={ref['source_document_id']}&artifact={ref['artifact_id']}"
                f"&record_id={ref['recording_id']}")

    def add(self, title="First Tune", button="recording_note.create", **changes):
        data = self.fields(self.address(title, "/recording-notes/add"), self.t(button))
        return self.send("/recording-notes/add", **data | changes)


class StorageTests(NoteCase):
    def test_reading_creates_nothing(self):
        self.media.path.unlink()
        self.assertEqual((self.notes.all(), self.notes.count(), self.notes.get(1)), ([], 0, None))
        self.assertEqual(self.soup("/recording-notes").h1.get_text(strip=True), self.t("recording_note.title"))
        for path in ("/recording-notes/new", self.address("First Tune"),
                     self.address("First Tune", "/recording-notes/add")):
            self.soup(path)
        self.soup("/recording-notes/1", 404)
        self.assertFalse(self.media.path.exists())
        self.assertEqual(self.add().status_code, 303)  # The first note creates it.
        self.assertEqual(self.notes.count(), 1)

    def test_text_conclusions_and_statements_are_kept_together(self):
        key = self.notes.create("Mine", artist="Alan", body="一行目\n二行目", conclusions=[DATE, PLACE],
                                member=self.member())
        note = self.notes.get(key)
        self.assertEqual((note["title"], note["artist"], note["body"]), ("Mine", "Alan", "一行目\n二行目"))
        self.assertEqual(note["conclusions"], [DATE, PLACE])
        member, = note["members"]
        self.assertEqual((member["basis"], member["evidence"]["title"]), ("Same number", "First Tune"))
        self.assertTrue(member["confirmed_at"])
        self.assertEqual(self.notes.for_place(self.place())["note_id"], key)
        self.assertIsNone(self.notes.for_place(self.place("Second Tune")))

    def test_a_statement_is_on_one_note_and_nothing_is_created_halfway(self):
        self.notes.create("Mine", member=self.member())
        self.notes.create("Other")
        before = self.media_state()
        for action in (lambda: self.notes.create("Third", member=self.member()),
                       lambda: self.notes.add_member(1, **self.member()), lambda: self.notes.add_member(2, **self.member())):
            with self.assertRaises(AlreadyNotedError):
                action()
        for bad in (dict(title=" "), dict(title="x", body="a" * (MAX_BODY + 1)),
                    dict(title="x", conclusions=[dict(DATE, value=" ")]),
                    dict(title="x", conclusions=[dict(DATE, confirmation="sure")]), dict(title="x", conclusions=[DATE] * 41),
                    dict(title="x", member=self.member("Second Tune", confirmation="sure"))):
            with self.subTest(bad=list(bad)), self.assertRaises(MediaResearchError):
                self.notes.create(**bad)
        for bad in (dict(media=("spotify_uri", "nonsense")), dict(edition_id=9), dict(confirmation="sure")):
            with self.subTest(bad=bad), self.assertRaises(MediaResearchError):
                self.notes.create_track(1, **dict(SURE, title="x", new_edition=None) | bad)
        self.assertEqual(self.media_state(), before)

    def test_a_later_text_is_never_overwritten(self):
        key = self.notes.create("Mine", body="first")
        written = self.notes.get(key)["written"]
        self.notes.save(key, "Mine", artist=None, body="second", conclusions=[DATE], written=written)
        with self.assertRaises(ChangedNoteError):
            self.notes.save(key, "Mine", artist=None, body="third", conclusions=[], written=written)
        self.assertEqual((self.notes.get(key)["body"], self.notes.get(key)["conclusions"]), ("second", [DATE]))
        # A recording added on another page does not touch the text being written.
        written = self.notes.get(key)["written"]
        self.notes.add_member(key, **self.member())
        self.notes.save(key, "Mine", artist=None, body="third", conclusions=[], written=written)
        self.assertEqual(self.notes.get(key)["body"], "third")

    def test_deletion_is_backed_up_and_restorable(self):
        key = self.notes.create("Mine", body="text", conclusions=[DATE], member=self.member())
        track = self.notes.create_track(key, title="Audio", media=("spotify_uri", self.SPOTIFY), **SURE)
        other = self.notes.create("Other", member=self.member("Second Tune"))
        before, fingerprint = self.media_state(), self.notes.get(key)["fingerprint"]
        with mock.patch.object(recording_notes, "_bundle_locked", side_effect=OSError("full")):
            with self.assertRaises(OSError):
                self.notes.delete(key, fingerprint)
        self.assertEqual(self.media_state(), before)
        saved = self.notes.delete(key, fingerprint)
        self.assertRegex(saved.name, r"^media-before-delete-.*\.zip$")
        self.assertEqual([row["note_id"] for row in self.notes.all()], [other])
        self.assertEqual([row["track_id"] for row in self.media.list_tracks()], [track])
        self.assertEqual(len(self.media.list_media()), 1)
        restore_media_bundle(self.media.path, saved)
        self.assertEqual(self.media_state(), before)

    def test_deletion_stops_after_any_change(self):
        key = self.notes.create("Mine", member=self.member())
        for change in (lambda: self.notes.create_track(key, title="Audio", **SURE),
                       lambda: self.notes.update_member(1, basis="Other", confirmation="needs_review"),
                       lambda: self.notes.save(key, "New", artist=None, body="", conclusions=[],
                                               written=self.notes.get(key)["written"])):
            fingerprint = self.notes.get(key)["fingerprint"]
            change()
            with self.assertRaises(ChangedNoteError):
                self.notes.delete(key, fingerprint)
        self.assertEqual(self.notes.count(), 1)

    def test_deleting_an_edition_keeps_the_note(self):
        key = self.notes.create("Mine", body="text")
        self.notes.create_track(key, title="Audio", new_edition="Pressing", **SURE)
        deletion = EditionDeletion(self.media)
        counts, fingerprint = deletion.preview(1)
        self.assertEqual(counts["recording_note_tracks"], 1)
        deletion.delete(1, fingerprint)
        self.assertEqual((self.notes.get(key)["body"], self.notes.get(key)["tracks"]), ("text", []))

    def test_a_registration_with_a_noted_track_is_not_undone_as_a_whole(self):
        self.submit()
        self.assertTrue(self.origins.can_cancel(1))
        self.notes.add_track(self.notes.create("Mine"), 1, **SURE)
        self.assertFalse(self.origins.can_cancel(1))


class SharingTests(NoteCase):
    """One registration opens from every recording that the user judged to be the same."""
    def shown(self, title):
        """(media ids of the page's own section, whether the note's audio is unsure)"""
        section = self.soup(self.address(title)).select_one("#recording-media")
        return [int(f["value"]) for f in section.select("article input[name=media_id]")], bool(section.select(".media-review"))

    def test_audio_of_the_note_opens_from_each_recording(self):
        self.assertEqual(self.buttons("First Tune"), [])
        key = self.notes.create("Mine", member=self.member())
        self.notes.add_member(key, **self.member("Second Tune"))
        self.notes.create_track(key, title="Audio", media=("spotify_uri", self.SPOTIFY), **SURE)
        for title in ("First Tune", "Second Tune"):
            self.assertEqual((self.shown(title), self.buttons(title)), (([1], False), ["1"]))
        self.assertEqual((self.shown("Third Tune"), self.buttons("Third Tune")), (([], False), []))
        self.assertEqual(self.media.list_links(), [])  # Nothing is copied.
        self.notes.remove_member(self.notes.get(key)["members"][1]["member_id"])
        self.assertEqual((self.shown("Second Tune"), self.buttons("Second Tune")), (([], False), []))
        self.assertEqual(len(self.media.list_media()), 1)

    def test_audio_registered_for_one_recording_reaches_the_others(self):
        self.link("First Tune")
        key = self.notes.create("Mine", member=self.member())
        self.notes.add_member(key, **self.member("Second Tune"))
        self.assertEqual((self.shown("First Tune"), self.shown("Second Tune")), (([1], False), ([1], False)))
        self.assertEqual(self.buttons("Second Tune"), ["1"])
        audio = self.soup("/recording-notes/1").select_one("#note-audio")
        self.assertIn("Sample Discography", self.soup(self.address("First Tune")).get_text())
        self.assertIn(self.t("recording_note.via", sources="Sample"), audio.get_text())
        self.assertFalse(audio.select("input[value=remove_track]"))  # It belongs to the recording.

    def test_any_unsure_step_is_said(self):
        self.link("First Tune")
        key = self.notes.create("Mine", member=self.member())
        self.notes.add_member(key, **self.member("Second Tune"))
        first, second = (m["member_id"] for m in self.notes.get(key)["members"])
        unsure, sure = dict(basis=None, confirmation="needs_review"), SURE
        for change in (lambda how: self.notes.update_member(first, **how), lambda how: self.notes.update_member(second, **how),
                       lambda how: self.media.update_link(1, confirmation=how["confirmation"])):
            change(unsure)
            self.assertEqual(self.shown("Second Tune"), ([1], True))
            self.assertIn(self.t("media.needs_review"), self.soup("/recordings?title=Second+Tune").select_one(
                ".media-listen").get_text())
            change(sure)
            self.assertEqual(self.shown("Second Tune"), ([1], False))

    def test_the_recordings_own_audio_comes_first(self):
        key = self.notes.create("Mine", member=self.member())
        self.notes.create_track(key, title="Note", media=("spotify_uri", self.SPOTIFY), **SURE)
        self.link("First Tune", "needs_review")
        self.assertEqual(self.buttons("First Tune"), ["2"])
        self.assertEqual(self.shown("First Tune")[0], [2, 1])

    def test_a_track_can_be_tied_to_the_note_and_its_recording(self):
        track, _ = self.link("First Tune", "needs_review")
        key = self.notes.create("Mine", member=self.member())
        self.notes.add_track(key, track, **SURE)
        with self.assertRaises(AlreadyNotedError):
            self.notes.add_track(key, track, **SURE)
        self.assertEqual(self.notes.shared_tracks().of_note(key), {track: False})
        self.assertEqual(self.shown("First Tune")[0], [1])
        self.assertEqual(len(self.soup("/recording-notes/1").select("#note-audio > article")), 1)

    def test_everything_stays_after_a_new_analysis(self):
        key = self.notes.create("Mine", body="kept", member=self.member())
        self.notes.create_track(key, title="Audio", media=("spotify_uri", self.SPOTIFY), **SURE)
        self.use(dictionary_change(SESSIONS))
        page = self.soup("/recording-notes/1")
        self.assertIn(self.t("recording_note.state.historical"), page.get_text())
        self.assertIn("kept", page.select_one("#body").get_text())
        self.assertEqual(len(page.select("#note-audio input[name=media_id]")), 1)
        self.assertFalse(page.select("#note-recordings thead a"))
        # The new statement joins by the user's decision and opens the same audio at once.
        self.assertEqual(self.buttons("First Tune"), [])
        self.assertEqual(self.add(button="recording_note.add_submit", note_id="1").status_code, 303)
        self.assertEqual(self.buttons("First Tune"), ["1"])
        self.assertEqual(len(self.notes.get(key)["members"]), 2)

    def test_a_source_left_out_of_search_leaves_the_statement(self):
        self.add()
        state = get_metadata(self.paths.database_path, self.session_id)
        set_enabled(self.paths.database_path, self.session_id, enabled=False, expected_revision=state["revision"])
        page = self.soup("/recording-notes/1").select_one("#note-recordings")
        self.assertIn(self.t("recording_note.state.disabled"), page.get_text())
        self.assertIn("SR-1", page.get_text())


class UpgradeTests(NoteCase):
    def version_3(self):
        """The present contents as v0.10.0 stored them."""
        self.submit()
        path = self.media.path
        with closing(sqlite3.connect(path)) as db:
            old = [table for table in database.TABLES if f"CREATE TABLE {table} " in
                   database.SCHEMA_V3_PATH.read_text(encoding="utf-8")]
            rows = {table: db.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall() for table in old}
        path.unlink()
        with closing(sqlite3.connect(path)) as db:
            db.executescript(database.SCHEMA_V3_PATH.read_text(encoding="utf-8"))
            for table, found in rows.items():
                for row in found:
                    db.execute(f"INSERT INTO {table} VALUES ({','.join('?' * len(row))})", row)
            db.commit()
        self.assertEqual(len(old), 8)
        self.assertTrue(rows["edition_album_origins"])
        return rows, path.read_bytes()

    def rows_of(self, tables):
        with closing(sqlite3.connect(self.media.path)) as db:
            return {table: db.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall() for table in tables}

    def test_version_3_keeps_every_row_and_the_original(self):
        rows, original = self.version_3()
        self.media = MediaRepository(self.paths)
        self.assertEqual(self.rows_of(rows), rows)
        kept, = (self.media.path.parent / "backups").glob("before-upgrade-v3-*.sqlite3")
        self.assertEqual(kept.read_bytes(), original)
        RecordingNotes(self.media).create("Mine")

    def test_a_failed_upgrade_leaves_the_original(self):
        _, original = self.version_3()
        with mock.patch("jdl.media_research.database.os.replace", side_effect=OSError("stop")):
            with self.assertLogs("jdl.media_research.repository", "WARNING"):
                MediaRepository(self.paths)
        self.assertEqual(self.media.path.read_bytes(), original)

    def test_a_backup_of_the_former_version_can_be_restored(self):
        rows, _ = self.version_3()
        path = self.media.path
        with mock.patch.multiple(database, SCHEMA_VERSION=3, SCHEMA_PATH=database.SCHEMA_V3_PATH,
                                 validate=mock.DEFAULT), \
                mock.patch("jdl.media_research.backup.TABLES", tuple(rows)), \
                mock.patch("jdl.media_research.backup.validate"):
            saved = create_media_bundle(path)
        MediaRepository(self.paths).create_edition("Later")
        restore_media_bundle(path, saved)
        self.assertEqual(self.rows_of(rows), rows)


class PageTests(NoteCase):
    def test_from_a_recording_to_a_note_and_back(self):
        for lang in ("ja", "en"):
            self.client.set_cookie("jdl_language", lang, domain="127.0.0.1")
            link = self.soup(self.address("First Tune")).select_one("#recording-note a")
            self.assertEqual(link.get_text(strip=True), translate(lang, "recording_note.add_title"))
            top = self.soup(self.address("First Tune")).select_one(".session-heading #recording-note-button")
            self.assertEqual((top.get_text(strip=True), top["href"]), (link.get_text(strip=True), link["href"]))
            self.soup(link["href"])
        response = self.add(basis="Same number", confirmation="confirmed")
        self.assertEqual((response.status_code, response.location), (303, "/recording-notes/1"))
        stated = self.notes.get(1)["members"][0]["evidence"]
        self.assertEqual((stated["title"], stated["matrix"], stated["dates"][0]["date"]), ("First Tune", "SR-1", "1960-01-05"))
        self.assertTrue(stated["personnel"])
        for lang in ("ja", "en"):
            self.client.set_cookie("jdl_language", lang, domain="127.0.0.1")
            page = self.soup("/recording-notes/1").select_one("#note-recordings")
            for text in ("SR-1", "1960-01-05", "Example Studio, NYC", "Same number"):
                self.assertIn(text, page.get_text())
            self.assertEqual(self.soup(page.select_one("thead a")["href"]).select_one("#recording-note a")["href"],
                             "/recording-notes/1")
            top = self.soup(self.address("First Tune")).select_one("#recording-note-button")
            self.assertEqual((top.get_text(strip=True), top["href"]),
                             (translate(lang, "recording_note.open"), "/recording-notes/1"))
        self.assertEqual(self.soup(self.address("First Tune", "/recording-notes/add")).select("main form"), [])

    def test_recordings_on_a_note_lead_to_each_other(self):
        self.add(confirmation="confirmed")
        self.assertFalse(self.soup(self.address("First Tune")).select("#same-recordings"))
        self.add("Second Tune", "recording_note.add_submit", note_id="1")
        for lang in ("ja", "en"):
            self.client.set_cookie("jdl_language", lang, domain="127.0.0.1")
            page = self.soup("/recording-notes/1").select_one("#note-recordings")
            buttons = page.select("thead a.button")
            self.assertEqual([b.get_text(strip=True) for b in buttons], [translate(lang, "album.open_recording")] * 2)
            addresses = [b["href"] for b in buttons]
            self.assertEqual([a["href"] for a in page.select("article h3 a")], addresses)
            for own, other, title in ((0, 1, "Second Tune"), (1, 0, "First Tune")):
                links = self.soup(addresses[own]).select("#same-recordings a")
                self.assertEqual([a["href"] for a in links], [addresses[other]])
                self.assertIn(title, links[0].get_text())
        state = get_metadata(self.paths.database_path, self.session_id)
        set_enabled(self.paths.database_path, self.session_id, enabled=False, expected_revision=state["revision"])
        self.assertFalse(self.soup("/recording-notes/1").select("#note-recordings thead a, #note-recordings h3 a"))

    def test_every_play_button_leaves_the_page_where_it_is(self):
        self.add()
        self.add("Second Tune", "recording_note.add_submit", note_id="1")
        self.notes.create_track(1, title="Audio", media=("spotify_uri", self.SPOTIFY), **SURE)
        for path in ("/recording-notes/1", self.address("First Tune"), "/media/track/1", "/media", "/recordings?page=1"):
            forms = self.soup(path).select('form[action="/media/open"]')
            self.assertTrue(forms, path)
            for form in forms:
                fields = {i["name"]: i["value"] for i in form.select("input") if i["name"] != "csrf"}
                with mock.patch("jdl.web.media_views.launch_source") as launch:
                    response = self.send("/media/open", **fields)
                self.assertEqual((response.status_code, response.location), (204, None), path)
                launch.assert_called_once()

    def test_likely_notes_come_first_but_nothing_is_chosen(self):
        self.notes.create("Unrelated")
        self.notes.create("first  tune")
        page = self.soup(self.address("First Tune", "/recording-notes/add"))
        groups = page.select("select[name=note_id] optgroup")
        self.assertEqual([[o["value"] for o in g.select("option")] for g in groups], [["2"], ["1"]])
        self.assertFalse(page.select("select[name=note_id] option[selected]"))
        self.assertEqual(self.add(button="recording_note.add_submit").status_code, 400)
        self.assertEqual(self.add(button="recording_note.add_submit", note_id="2").status_code, 303)
        self.assertEqual(len(self.notes.get(2)["members"]), 1)

    def test_an_outdated_form_adds_nothing(self):
        data = self.fields(self.address("First Tune", "/recording-notes/add"), self.t("recording_note.create"))
        self.use(dictionary_change(SESSIONS))
        self.assertEqual(self.send("/recording-notes/add", **data).status_code, 409)
        self.assertEqual(self.notes.count(), 0)
        for path in ("/recording-notes/add", "/recording-notes/add?source_id=x&artifact=0&record_id=y"):
            self.soup(path, 400)

    def test_differences_are_pointed_out(self):
        self.add()
        self.add("Fourth Tune", "recording_note.add_submit", note_id="1")
        self.notes.save(1, "Mine", artist=None, body="", conclusions=[], written=self.notes.get(1)["written"])
        rows = {tr.th.contents[0].strip(): bool(tr.th.select(".media-review"))
                for tr in self.soup("/recording-notes/1").select("#note-recordings tbody tr")}
        self.assertTrue(rows[self.t("research.title")] and rows[self.t("research.matrix")])
        self.assertFalse(rows[self.t("research.associated")])

    def test_audio_is_registered_on_the_note(self):
        self.add()
        data = self.fields("/recording-notes/1", self.t("recording_note.tie"))
        self.assertEqual(data["title"], "First Tune")
        kinds = dict(kind="spotify_uri", locator=self.SPOTIFY, confirmation="confirmed", new_edition="Pressing")
        response = self.send("/recording-notes/track", **data | kinds)
        self.assertEqual((response.status_code, response.location), (303, "/recording-notes/1#note-audio"))
        self.assertEqual(self.buttons("First Tune"), ["1"])
        for path, place in (("/media/track/1", "#track-notes"), ("/media/edition/1", "#edition-notes")):
            self.assertEqual(self.soup(path).select_one(place + " a")["href"], "/recording-notes/1")
        self.assertEqual(self.send("/recording-notes/track", note_id="1", mode="existing", track_id="1",
                                   confirmation="confirmed").status_code, 409)
        self.send("/recording-notes/action", action="remove_track", link_id="1", confirm="1")
        self.assertEqual((self.buttons("First Tune"), len(self.media.list_media())), ([], 1))
        self.send("/recording-notes/track", note_id="1", mode="existing", track_id="1", confirmation="confirmed")
        self.assertEqual(self.buttons("First Tune"), ["1"])

    def test_writing_and_reading_back(self):
        data = self.fields("/recording-notes/new", self.t("media.save")) | {
            "title": "Mine", "body": "<b>one</b>\r\n\r\nhttps://example.invalid/page", "item_1": "Date", "value_1": "1958"}
        self.assertEqual(self.send("/recording-notes/new", **data).location, "/recording-notes/1")
        self.assertEqual(self.notes.get(1)["body"], "<b>one</b>\n\nhttps://example.invalid/page")
        body = self.soup("/recording-notes/1").select_one("#body")
        self.assertFalse(body.select("b"))
        self.assertEqual(body.a["href"], "https://example.invalid/page")
        data = self.fields("/recording-notes/1/edit", self.t("media.save"))
        self.assertEqual((data["body"], data["item_1"], data["item_4"]),
                         ("<b>one</b>\n\nhttps://example.invalid/page", "Date", ""))
        # An emptied conclusion goes; the others move up.
        self.send("/recording-notes/1/edit", **data | {"item_1": "", "value_1": "", "item_3": "Place", "value_3": "Studio"})
        self.assertEqual([(c["item"], c["value"]) for c in self.notes.get(1)["conclusions"]], [("Place", "Studio")])

    def test_what_was_typed_survives_every_refusal(self):
        self.notes.create("Mine", body="stored")
        data = self.fields("/recording-notes/1/edit", self.t("media.save")) | {"body": "typed", "item_1": "Date"}
        for changes, key in (({}, "incomplete_conclusion"), ({"title": " "}, "title_missing"),
                             ({"value_1": "x" * 4097}, "too_long")):
            response = self.send("/recording-notes/1/edit", **data | changes)
            self.assertEqual(response.status_code, 400)
            text = response.get_data(as_text=True)
            for part in (self.t("recording_note." + key), "typed</textarea>", 'data-keep-text="unsaved"'):
                self.assertIn(part, text)
        response = self.send("/recording-notes/1/edit", **data | {"value_1": "1958", "body": "長" * (MAX_BODY + 1)})
        self.assertEqual(response.status_code, 400)
        self.assertIn("長" * (MAX_BODY + 1), response.get_data(as_text=True))
        self.assertEqual(self.notes.get(1)["body"], "stored")

    def test_a_conflict_shows_both_texts_before_replacing(self):
        self.notes.create("Mine", body="stored")
        data = self.fields("/recording-notes/1/edit", self.t("media.save")) | {"body": "typed"}
        self.notes.save(1, "Mine", artist=None, body="from elsewhere", conclusions=[], written=data["written"])
        response = self.send("/recording-notes/1/edit", **data)
        text = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 409)
        self.assertIn("from elsewhere", text)
        self.assertIn("typed</textarea>", text)
        self.assertEqual(self.notes.get(1)["body"], "from elsewhere")
        again = re.search(r'name="written" value="(\w+)"', text)[1]
        self.assertEqual(self.send("/recording-notes/1/edit", **data | {"written": again}).status_code, 303)
        self.assertEqual(self.notes.get(1)["body"], "typed")

    def test_list_search_order_and_export(self):
        self.notes.create("Bravo", artist="Zed", body="needle in the text")
        self.add(title="First Tune")
        self.notes.save(2, "alpha", artist=None, body="", conclusions=[dict(DATE, basis="needle")],
                        written=self.notes.get(2)["written"])
        self.notes.create("Charlie", artist="Ann")
        self.notes.create_track(3, title="Audio", media=("spotify_uri", self.SPOTIFY), **SURE)

        def names(**args):
            query = "&".join(f"{k}={v}" for k, v in args.items())
            return [a.get_text() for a in self.soup("/recording-notes?" + query).select("table td a")]
        self.assertEqual(names(), ["Charlie", "alpha", "Bravo"])
        self.assertEqual(names(sort="title", direction="asc"), ["alpha", "Bravo", "Charlie"])
        self.assertEqual(names(sort="artist", direction="asc"), ["Charlie", "Bravo", "alpha"])
        self.assertEqual(names(sort="artist"), ["Bravo", "Charlie", "alpha"])
        self.assertEqual(names(q="NEEDLE", sort="title", direction="asc"), ["alpha", "Bravo"])
        self.assertEqual(names(q="sr-1"), ["alpha"])
        self.assertEqual(names(show="written", sort="title", direction="asc"), ["alpha", "Bravo"])
        self.assertEqual(names(show="review"), ["alpha"])
        self.assertEqual(names(q="nothing"), [])
        self.soup("/recording-notes?sort=unknown", 400)
        cells = [[td.get_text() for td in tr.select("td")][2:6] for tr in self.soup("/recording-notes").select("tbody tr")]
        self.assertEqual(cells, [["—", "—", "0", "1"], ["SR-1", "1960-01-05", "1", "0"], ["—", "—", "0", "0"]])
        response = self.send("/recording-notes/export")
        text = response.data.decode("utf-8-sig")
        for part in ("Bravo", "needle in the text", "alpha", "1 May 1958", "First Tune", "SR-1", "Charlie", self.SPOTIFY):
            self.assertIn(part, text)
        self.assertIn("attachment", response.headers["Content-Disposition"])
        one = self.send("/recording-notes/export", note_id="1").data.decode("utf-8-sig")
        self.assertIn("Bravo", one)
        self.assertNotIn("alpha", one)

    def test_deleting_from_the_page(self):
        self.notes.create("Mine", body="text")
        path = "/recording-notes/1/delete"
        data = self.fields(path + "?origin=recording-notes?q%3DMine", self.t("recording_note.delete_submit"))
        self.assertEqual(self.send(path, **data).status_code, 400)
        self.notes.add_member(1, **self.member())
        response = self.send(path, **data | {"confirm": "1"})
        self.assertIn(self.t("recording_note.delete_changed"), response.get_data(as_text=True))
        self.assertEqual(self.notes.count(), 1)
        data["fingerprint"] = self.fields(path, self.t("recording_note.delete_submit"))["fingerprint"]
        self.assertEqual(self.send(path, **data | {"confirm": "1"}).location, "/recording-notes?q=Mine")
        self.assertEqual(self.notes.all(), [])
        self.soup(path, 404)

    def test_forged_or_unconfirmed_requests_change_nothing(self):
        self.notes.create("Mine", member=self.member())
        before = self.media_state()
        for path, data in (("/recording-notes/new", dict(title="x", csrf="bad")),
                           ("/recording-notes/export", dict(csrf="bad")),
                           ("/recording-notes/action", dict(action="remove_member", member_id="1")),
                           ("/recording-notes/action", dict(action="unknown")),
                           ("/recording-notes/action", dict(action="update_member", member_id="1", confirmation="sure")),
                           ("/recording-notes/track", dict(note_id="1", mode="existing", track_id="9",
                                                           confirmation="confirmed")),
                           ("/recording-notes/track", dict(note_id="1", mode="other")),
                           ("/recording-notes/1/delete", dict(confirm="1", fingerprint="x"))):
            with self.subTest(path=path, data=data):
                self.assertEqual(self.send(path, **data).status_code, 400)
        self.assertEqual(self.media_state(), before)


if __name__ == "__main__":
    import unittest
    unittest.main()
