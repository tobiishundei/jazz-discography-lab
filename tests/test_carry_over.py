"""Recording links carried over to the analysis in use, and the home map. All data is invented."""
import dataclasses
import json
import sqlite3
import unittest
from unittest import mock

from test_album_editions import EditionCase
from test_album_library import SESSIONS, session_document

from jdl.media_research import AlbumOrigins, CarryOver, MediaResearchError, restore_media_bundle
from jdl.media_research import carry_over, references
from jdl.media_research.carry_over import CarryOverChangedError
from jdl.personnel import role_dictionary
from jdl.storage import activate_document, import_document, list_documents
from jdl.storage.metadata import set_enabled
from jdl.web.i18n import translate


def dictionary_change(raw):
    """The analysis of the same HTML with a user dictionary that lacks one role."""
    load = role_dictionary.load_role_dictionary

    def changed(**options):
        found = load(**options)
        return dataclasses.replace(found, roles={k: v for k, v in found.roles.items() if k != "piano"})
    with mock.patch.object(role_dictionary, "load_role_dictionary", changed):
        return session_document.__wrapped__(raw)


class CarryCase(EditionCase):
    SPOTIFY = "spotify:track:" + "a" * 22

    def setUp(self):
        super().setUp()
        self.media.initialize()
        self.carry = CarryOver(self.media)
        self.first = self.newest()

    def newest(self):
        return list_documents(self.paths.database_path, self.session_id)[-1]["common_json_document_id"]

    def use(self, document):
        """Register another analysis of the same source and put it in use."""
        path = self.root / "again.json"
        path.write_text(document, encoding="utf-8")
        self.assertIn("imported", import_document(self.paths.database_path, path).status)
        activate_document(self.paths.database_path, self.session_id, max(
            row["common_json_document_id"] for row in list_documents(self.paths.database_path, self.session_id)))

    def use_page(self, *changes):
        raw = SESSIONS
        for old, new in changes:
            self.assertIn(old, raw)
            raw = raw.replace(old, new)
        self.use(session_document(raw))

    def recording(self, title, number=0):
        source = self.sessions()[self.session_id]
        with sqlite3.connect(self.paths.database_path) as db:
            payload = json.loads(db.execute("SELECT payload FROM common_json_documents WHERE common_json_document_id=?",
                                            (source["artifact"],)).fetchone()[0])
        db.close()
        rows = [r["recording_id"] for r in payload["recordings"] if r["title_raw"] == title]
        return dict(source_document_id=self.session_id, artifact_id=source["artifact"],
                    payload_sha256=source["payload_sha256"], recording_id=rows[number])

    def link(self, title, confirmation="confirmed", number=0):
        track, link = self.media.create_linked_track(
            title=title, media=("spotify_uri", self.SPOTIFY), confirmation=confirmation, evidence="heard it",
            notes="mine", **self.recording(title, number))
        return track, link

    def groups(self):
        return {i["track_title"]: i["group"] for s in self.carry.plan()["sources"] for i in s["items"]}

    def buttons(self, title):
        page = self.soup("/recordings?title=" + title.replace(" ", "+"))
        return [b["value"] for b in page.select("input[name=media_id]")]

    def carry_all(self):
        plan = self.carry.plan()
        chosen = [i["link_id"] for s in plan["sources"] for i in s["items"] if i["group"] == "same"]
        return self.carry.apply(chosen, plan["fingerprint"])


class CarryOverTests(CarryCase):
    def test_a_dictionary_change_keeps_every_link(self):
        for title, state in (("First Tune", "confirmed"), ("Fourth Tune", "needs_review")):
            self.link(title, state)
        self.assertEqual(self.carry.plan()["total"], 0)
        before = self.media.list_links()
        self.assertEqual(len(self.buttons("First Tune")), 1)
        self.use(dictionary_change(SESSIONS))
        self.assertEqual(self.buttons("First Tune"), [])
        self.assertEqual(self.groups(), {"First Tune": "same", "Fourth Tune": "same"})
        core = self.paths.database_path.read_bytes()
        self.assertEqual(self.carry_all(), 2)
        self.assertEqual(self.paths.database_path.read_bytes(), core)
        links = self.media.list_links()
        self.assertEqual(links[:2], before)  # The earlier links stay as they were.
        for old, new in zip(before, links[2:]):
            for key in ("track_id", "confirmation", "evidence", "notes", "confirmed_at"):
                self.assertEqual(new[key], old[key], key)
        self.assertEqual([r["state"] for r in self.media.list_references()], ["historical"] * 2 + ["active"] * 2)
        self.assertEqual(self.carry.plan()["total"], 0)
        self.assertEqual(len(self.buttons("First Tune")), 1)
        activate_document(self.paths.database_path, self.session_id, self.first)
        self.assertEqual(len(self.buttons("First Tune")), 1)  # Both directions keep working.
        self.assertEqual(self.carry.plan()["total"], 0)

    def test_a_newer_page_is_matched_by_session_and_statement(self):
        for title in ("First Tune", "Second Tune", "Third Tune", "Fourth Tune", "Fifth Tune"):
            self.link(title)
        self.use_page(
            # Rows and sessions move; one title is corrected; one release is added; one row is doubled.
            (b"<table><tr><td>1. SR-1<", b"<table><tr><td>SR-0</td><td>New Tune</td><td>-</td></tr><tr><td>1. SR-1<"),
            (b"Second Tune</td><td>-", b"Second Tune</td><td>Prestige PRLP 1"),
            (b"Third Tune", b"3rd Tune"),
            (b"<tr><td>2. SR-10</td>", b"<tr><td>2. SR-10</td><td>Fifth Tune</td><td>-</td></tr><tr><td>2. SR-10</td>"))
        self.assertEqual(self.groups(), {"First Tune": "same", "Second Tune": "changed", "Third Tune": "none",
                                         "Fourth Tune": "same", "Fifth Tune": "several"})
        plan = self.carry.plan()
        items = {i["track_title"]: i for i in plan["sources"][0]["items"]}
        for title in ("Third Tune", "Fifth Tune"):
            with self.assertRaises(MediaResearchError):
                self.carry.apply([items["First Tune"]["link_id"], items[title]["link_id"]], plan["fingerprint"])
        self.assertEqual(len(self.media.list_links()), 5)
        self.carry.apply([items[t]["link_id"] for t in ("First Tune", "Second Tune", "Fourth Tune")], plan["fingerprint"])
        new = sorted(self.media.list_links()[5:], key=lambda link: link["track_id"])
        self.assertEqual([l["confirmation"] for l in new], ["confirmed", "needs_review", "confirmed"])
        self.assertIsNone(new[1]["confirmed_at"])
        titles = {r["reference_id"]: json.loads(r["evidence_json"])["title_raw"] for r in self.media.list_references()}
        self.assertEqual([titles[l["reference_id"]] for l in new], ["First Tune", "Second Tune", "Fourth Tune"])
        # A link made by hand settles what could not be matched.
        self.media.link_recording(items["Third Tune"]["track_id"], confirmation="confirmed", **self.recording("3rd Tune"))
        self.assertEqual(self.groups(), {"Fifth Tune": "several"})

    def test_the_same_title_in_another_session_is_not_a_counterpart(self):
        self.link("Fourth Tune")
        self.use_page((b'name="600300"', b'name="600400"'))
        self.assertEqual(self.groups(), {"Fourth Tune": "none"})

    def test_repeated_rows_are_told_apart_only_on_the_same_page(self):
        doubled = SESSIONS.replace(b"2. SR-10</td><td>Fifth Tune", b"1. SR-9</td><td>Fourth Tune")
        self.use(session_document(doubled))
        self.link("Fourth Tune", number=1)
        wanted = self.recording("Fourth Tune", 1)["recording_id"]
        self.use(dictionary_change(doubled))
        self.assertEqual(self.carry_all(), 1)
        self.assertEqual({r["recording_id"] for r in self.media.list_references()}, {wanted})
        self.use(session_document(doubled.replace(b"First Tune", b"1st Tune")))
        self.assertEqual(self.groups(), {"Fourth Tune": "several"})

    def test_only_the_latest_judgement_is_carried(self):
        self.link("First Tune")
        self.use(dictionary_change(SESSIONS))
        self.carry_all()
        self.media.update_link(2, confirmation="needs_review")
        self.use_page((b"Fifth Tune", b"5th Tune"))
        self.assertEqual(self.carry_all(), 1)
        self.assertEqual([l["confirmation"] for l in self.media.list_links()],
                         ["confirmed", "needs_review", "needs_review"])

    def test_without_the_earlier_analysis_nothing_is_preselected(self):
        self.link("First Tune")
        self.use_page((b"Fifth Tune", b"5th Tune"))
        real = carry_over._recordings
        gone = lambda db, source, digest: real(db, source, digest) if digest == self.sessions()[
            self.session_id]["payload_sha256"] else None
        with mock.patch.object(carry_over, "_recordings", gone):
            self.assertEqual(self.groups(), {"First Tune": "changed"})

    def test_sources_out_of_search_are_left_alone(self):
        self.link("First Tune")
        self.use(dictionary_change(SESSIONS))
        set_enabled(self.paths.database_path, self.session_id, 0, False)
        self.assertEqual(self.carry.plan()["sources"], [])

    def test_a_changed_or_failed_run_adds_nothing(self):
        self.link("First Tune")
        self.link("Fourth Tune")
        self.use(dictionary_change(SESSIONS))
        plan = self.carry.plan()
        before = self.media_state()
        insert = self.media._insert_link
        calls = []

        def second_fails(*args):
            calls.append(1)
            if len(calls) == 2:
                raise MediaResearchError("stop")
            return insert(*args)
        with mock.patch.object(self.media, "_insert_link", second_fails), self.assertRaises(MediaResearchError):
            self.carry.apply([1, 2], plan["fingerprint"])
        self.assertEqual(len(calls), 2)
        self.assertEqual(self.media_state(), before)
        for ids, fingerprint in (([1], ""), ([1], "0" * 64)):
            with self.assertRaises(CarryOverChangedError):
                self.carry.apply(ids, fingerprint)
        for ids in ([], [9]):
            with self.assertRaises(MediaResearchError):
                self.carry.apply(ids, plan["fingerprint"])
        self.media.update_link(1, confirmation="needs_review")
        with self.assertRaises(CarryOverChangedError):
            self.carry.apply([1], plan["fingerprint"])
        activate_document(self.paths.database_path, self.session_id, self.first)
        with self.assertRaises(CarryOverChangedError):
            self.carry.apply([1], plan["fingerprint"])
        self.assertEqual(len(self.media.list_links()), 2)

    def test_the_backup_restores_the_state_before(self):
        self.link("First Tune")
        self.use(dictionary_change(SESSIONS))
        before = self.media_state()
        self.carry_all()
        saved, = (self.media.path.parent / "backups").glob("media-before-carry-over-*.zip")
        restore_media_bundle(self.media.path, saved)
        self.assertEqual(self.media_state(), before)

    def test_a_carried_registration_is_no_longer_undone_as_a_whole(self):
        self.submit()
        origins = AlbumOrigins(self.media)
        self.assertTrue(origins.can_cancel(1))
        self.use(dictionary_change(SESSIONS))
        self.assertEqual(self.carry_all(), 4)
        self.assertFalse(origins.can_cancel(1))


class CarryPageTests(CarryCase):
    def test_from_switching_to_carrying_over(self):
        self.link("First Tune")
        self.assertIn(translate("en", "media.carry_empty"), self.soup("/media/carry-over").get_text())
        path = self.root / "again.json"
        path.write_text(dictionary_change(SESSIONS), encoding="utf-8")
        import_document(self.paths.database_path, path)
        self.assertNotIn("/media/carry-over", str(self.soup("/media").select(".panel[role=status]")))
        response = self.send("/sources/activate", source_id=self.session_id, document_id=str(self.newest_id()))
        self.assertIn('href="/media/carry-over"', response.get_data(as_text=True))
        for lang in ("ja", "en"):
            self.client.set_cookie("jdl_language", lang, domain="127.0.0.1")
            notice = self.soup("/media").select_one(".panel[role=status]").get_text()
            self.assertIn(translate(lang, "media.carry_waiting", count=1), notice)
            page = self.soup("/media/carry-over")
            self.assertEqual(page.select_one("nav a[aria-current]")["href"], "/media/gallery")
            self.assertEqual([b["value"] for b in page.select("input[name=link][checked]")], ["1"])
        fingerprint = page.select_one("[name=fingerprint]")["value"]
        response = self.send("/media/carry-over", fingerprint=fingerprint)
        self.assertEqual((response.status_code, response.location), (303, "/media/carry-over"))
        page = self.soup("/media/carry-over")  # The reminder appears on the same page, and nothing was added.
        self.assertIn(translate("en", "media.carry_none_chosen"), page.select_one(".media-flash").get_text())
        self.assertEqual(len(self.media.list_links()), 1)
        self.assertEqual(self.send("/media/carry-over", fingerprint=fingerprint, link="1", csrf="x").status_code, 400)
        self.assertEqual(self.send("/media/carry-over", fingerprint=fingerprint, link="x").status_code, 400)
        self.assertEqual(self.send("/media/carry-over", fingerprint="0" * 64, link="1").status_code, 409)
        response = self.send("/media/carry-over", fingerprint=fingerprint, link=["1"])
        self.assertEqual((response.status_code, response.location), (303, "/media/carry-over"))
        self.assertIsNone(self.soup("/media").select_one(".panel[role=status] a"))
        track = self.soup("/media/track/1")
        self.assertIn(translate("en", "media.earlier_links", count=1), track.get_text())
        self.assertEqual(len(self.soup("/media").select(".media-evidence-summary")), 1)  # One line, not two.

    def newest_id(self):
        return max(r["common_json_document_id"] for r in list_documents(self.paths.database_path, self.session_id))


class ListenButtonTests(CarryCase):
    def test_a_list_reads_each_analysis_once(self):
        for title in ("First Tune", "Second Tune", "Fourth Tune"):
            self.link(title)
        with mock.patch.object(references, "_document", wraps=references._document) as read:
            page = self.soup("/recordings?page=1")
        self.assertEqual(sorted(b["value"] for b in page.select("input[name=media_id]")), ["1", "2", "3"])
        self.assertEqual(read.call_count, 1)

    def test_one_unusable_recording_hides_only_its_own_button(self):
        for title in ("First Tune", "Second Tune", "Fourth Tune"):
            self.link(title)
        bad, real = self.recording("Second Tune")["recording_id"], references._recording

        def checked(document, recording_id, *rest):
            if recording_id == bad:
                raise MediaResearchError("unusable")
            return real(document, recording_id, *rest)
        with mock.patch.object(references, "_recording", checked):
            page = self.soup("/recordings?page=1")
        self.assertEqual(sorted(b["value"] for b in page.select("input[name=media_id]")), ["1", "3"])


class HomeTests(EditionCase):
    def test_the_map_names_every_area_with_its_count(self):
        self.submit()
        self.media.create_media(1, "physical", "Shelf")
        for lang in ("ja", "en"):
            self.client.set_cookie("jdl_language", lang, domain="127.0.0.1")
            home = self.soup("/")
            links = {a["href"]: a.strong.get_text() for a in home.select(".home-map a")}
            self.assertEqual(links, {
                "/sources": "1", "/sources/albums": "1", "/sessions?page=1": "2", "/recordings?page=1": "5",
                "/personnel?page=1": links["/personnel?page=1"], "/albums": "2", "/recording-notes": "0", "/media/gallery": "1", "/media/gallery?view=list": "1"})
            # With media registered, the next step introduces the other ways in.
            step = home.select_one(".home-next")
            self.assertEqual(step.h2.get_text(strip=True), translate(lang, "home.further_title"))
            self.assertEqual([a["href"] for a in step.select("a")],
                             ["/personnel", "/albums", "/sessions", "/dictionaries/roles"])
        self.assertIsNotNone(self.soup("/sources/albums").select_one("#album-sources"))

    def test_the_home_page_leads_to_a_first_media_registration(self):
        for lang in ("ja", "en"):
            self.client.set_cookie("jdl_language", lang, domain="127.0.0.1")
            steps = self.soup("/").select(".home-next")
            self.assertEqual(len(steps), 1)
            self.assertEqual(steps[0].h2.get_text(strip=True), translate(lang, "home.listen_title"))
            self.assertEqual([a["href"] for a in steps[0].select("a")], ["/recordings"])
            # The step names the button exactly as the recording page shows it.
            self.assertIn(translate(lang, "media.register_source"), steps[0].get_text())

    def test_the_home_page_survives_unreadable_libraries(self):
        self.media.path.parent.mkdir()
        self.media.path.write_bytes(b"broken")
        self.store.path.write_bytes(b"broken")
        with self.assertLogs(level="WARNING"):
            home = self.soup("/")
        self.assertEqual(home.select_one('.home-map a[href="/albums"] strong').get_text(),
                         translate("en", "home.map_unavailable"))
        # Unknown is not "none registered".
        self.assertEqual(home.select_one(".home-next h2").get_text(strip=True), translate("en", "home.further_title"))


if __name__ == "__main__":
    unittest.main()
