"""Bringing recordings of two sources together, joining notes, and later analyses. All data is invented."""
from contextlib import closing
import sqlite3
from unittest import mock

from test_album_library import SAMPLE
from test_recording_notes import NoteCase

from jdl.album_research.analysis import analyze_page
from jdl.album_research.database import transaction as album_transaction
from jdl.media_research import MediaResearchError, RecordingNotes, restore_media_bundle
from jdl.media_research.recording_notes import MAX_BODY, ChangedNoteError, NoteLimitError
from jdl.storage.metadata import get_metadata, set_enabled
from jdl.web import note_carry

OTHER = "https://example.test/other/"


class MatchCase(NoteCase):
    def setUp(self):
        super().setUp()
        # The first source is already registered and checked against the session source.
        self.register_other()

    def register_other(self, *changes):
        """The same albums in an unrelated source that has never been checked."""
        raw = SAMPLE
        for old, new in changes:
            self.assertIn(old, raw)
            raw = raw.replace(old, new)
        found = next((s for s in self.store.sources() if s["source_url"] == OTHER), None)
        target = dict(source_id=found["album_source_id"]) if found else dict(name="Other Catalog", artist="Alan Example", url=OTHER)
        self.register(analyze_page(raw, roles=self.roles), raw, check=False, **target)
        if found:
            now = self.source(OTHER)
            newest = max(a["analysis_id"] for a in now["analyses"])
            if newest != now["active_analysis_id"]:
                self.store.activate(now["album_source_id"], now["revision"], newest)

    def source(self, url=None):
        return next(s for s in self.store.sources() if (s["source_url"] == OTHER) == (url == OTHER))

    def compare(self, anchor="first", other="first"):
        return (f"/recording-notes/compare?analysis={self.source()['active_analysis_id']}&anchor={anchor}"
                f"&with_analysis={self.source(OTHER)['active_analysis_id']}&with_anchor={other}")

    def candidates(self, path):
        return {s["name"]: s["data-candidate"] for s in self.soup(path).select("select[data-candidate]")}

    def review(self, path=None, **chosen):
        path = path or self.compare()
        chosen = chosen or self.candidates(path)
        return self.send("/recording-notes/compare", **self.fields(path, self.t("note_compare.review")) | chosen)

    def fields_of(self, response, submit):
        with mock.patch.object(self, "soup", return_value=self.parsed(response)):
            return self.fields("", submit)

    def parsed(self, response):
        from bs4 import BeautifulSoup
        return BeautifulSoup(response.data, "html.parser")

    def save(self, response, **changes):
        return self.send("/recording-notes/compare", **self.fields_of(response, self.t("note_compare.save")) | changes)

    def kinds(self):
        return {note["title"]: sorted(m["kind"] for m in note["members"]) for note in self.notes.all()}


class CompareTests(MatchCase):
    def test_album_page_leads_to_close_albums_and_sessions(self):
        page = self.soup(f"/albums/detail?analysis={self.source()['active_analysis_id']}&anchor=first")
        link = page.select_one("#album-notes > a.button")["href"]
        choice = self.soup(link)
        self.assertEqual([a.get_text() for a in choice.select("#albums a")], ["Imaginary Album"])
        self.assertIn("with_analysis", choice.select_one("#albums a")["href"])
        self.assertEqual(len(choice.select("#sessions tbody tr")), len(set(a["href"] for a in choice.select("#sessions a"))))
        self.assertTrue(choice.select("#sessions a"))
        found = self.soup(link + "&q=Anthology")
        self.assertEqual([a.get_text() for a in found.select("#albums a")], ["Imaginary Anthology"] * 2)
        self.assertFalse(found.select("#sessions a"))
        self.assertTrue(self.soup(link + "&q=Second+Tune").select("#sessions a"))

    def test_nothing_is_chosen_beforehand(self):
        path = self.compare()
        page = self.soup(path)
        self.assertGreater(len(self.candidates(path)), 2)
        self.assertFalse(page.select("select[name^=pair_] option[selected]"))
        self.assertTrue(page.select_one("[data-choose-candidates]").has_attr("hidden"))
        self.assertEqual(self.send("/recording-notes/compare", **self.fields(path, self.t("note_compare.review"))).status_code, 400)
        self.assertEqual(self.notes.all(), [])

    def test_only_chosen_pairs_are_saved_after_a_review(self):
        chosen = dict(list(self.candidates(self.compare()).items())[:2])
        review = self.review(**chosen)
        self.assertEqual(review.status_code, 200)
        self.assertEqual(self.notes.all(), [])
        self.assertEqual(self.save(review, basis="Same numbers", confirmation="confirmed").status_code, 303)
        self.assertEqual(self.kinds(), {"First Tune": ["album_track", "recording"], "Second Tune": ["album_track", "recording"]})
        for note in self.notes.all():
            self.assertEqual({(m["basis"], m["confirmation"]) for m in note["members"]}, {("Same numbers", "confirmed")})
            self.assertEqual(self.get(f"/recording-notes/{note['note_id']}").status_code, 200)
        # The checked track is the discography recording itself.
        note = self.notes.for_place(self.place("First Tune"))
        self.assertIsNotNone(note)
        shown = self.soup(f"/recording-notes/{note['note_id']}").select("#note-recordings thead a.button")
        self.assertEqual(sorted(a.get_text(strip=True) for a in shown),
                         [self.t("recording_note.open_album"), self.t("album.open_recording")])
        other = self.soup(next(a["href"] for a in shown if "/recordings/" in a["href"])).select_one("#same-recordings li")
        self.assertIn(self.t("recording_note.album_track"), other.get_text())
        self.assertIn("/albums/detail", other.a["href"])
        page = self.soup(self.compare())
        self.assertEqual(page.get_text().count(self.t("note_compare.state.together")), 2)
        self.assertNotIn("pair_0", str(page))

    def test_the_other_side_joins_a_note_that_exists(self):
        key = self.notes.create("Mine", body="Text", member=self.member())
        first = next(iter(self.candidates(self.compare()).items()))
        review = self.review(**dict([first]))
        self.assertIn(self.t("note_compare.action.join"), review.get_data(as_text=True))
        self.save(review)
        self.assertEqual(len(self.notes.all()), 1)
        note = self.notes.get(key)
        self.assertEqual((note["title"], note["body"], [m["kind"] for m in note["members"]]),
                         ("Mine", "Text", ["recording", "album_track"]))
        self.assertEqual(note["members"][0]["confirmation"], "confirmed")
        self.assertEqual(note["members"][1]["confirmation"], "needs_review")

    def test_one_failure_saves_nothing_and_a_changed_note_is_reviewed_again(self):
        review = self.review()
        self.notes.create("Meanwhile", member=self.member("Second Tune"))
        self.assertEqual(self.save(review).status_code, 409)
        self.assertEqual(len(self.notes.all()), 1)
        review, original = self.review(), RecordingNotes._add_member
        calls = []

        def failing(*args, **values):
            calls.append(1)
            if len(calls) == 4:
                raise MediaResearchError("fixture")
            return original(*args, **values)
        with mock.patch.object(RecordingNotes, "_add_member", staticmethod(failing)):
            self.assertGreaterEqual(self.save(review).status_code, 400)
        self.assertEqual(self.kinds(), {"Meanwhile": ["recording"]})

    def test_a_track_twice_a_wrong_number_and_a_changed_page_are_refused(self):
        self.assertEqual(self.review(pair_0="0", pair_1="0").status_code, 400)
        self.assertEqual(self.review(pair_0="99").status_code, 400)
        self.assertEqual(self.review(pair_0="x").status_code, 400)
        self.assertEqual(self.review(pair_0="0", shown="x").status_code, 409)
        old = self.compare()
        self.register_other((b"Third Tune", b"Third Song"))
        self.assertEqual(self.get(old).status_code, 409)
        self.assertEqual(self.notes.all(), [])

    def test_different_numbers_are_never_proposed_by_title(self):
        self.register_other((b"SR-1<", b"SR-77<"))
        page = self.soup(self.compare())
        self.assertNotIn("pair_0", self.candidates(self.compare()))
        self.assertTrue(page.select("select[name=pair_0]"))

    def test_the_same_recording_needs_no_note(self):
        page = self.soup(f"/recording-notes/compare?analysis={self.source()['active_analysis_id']}&anchor=first")
        found = self.soup(page.select_one("#sessions a")["href"])
        self.assertIn(self.t("note_compare.state.same"), found.get_text())
        unchecked = (f"/recording-notes/compare?analysis={self.source(OTHER)['active_analysis_id']}&anchor=first&"
                     + page.select_one("#sessions a")["href"].split("&", 2)[2])
        self.save(self.review(unchecked))
        self.assertEqual(self.kinds()["First Tune"], ["album_track", "recording"])

    def test_two_notes_are_left_to_the_user(self):
        self.save(self.review(**dict([next(iter(self.candidates(self.compare()).items()))])))
        note = self.notes.all()[0]
        other = next(m for m in note["members"] if m["kind"] == "album_track")
        self.notes.remove_member(other["member_id"])
        second = self.notes.create("Separate", member=dict(place={k: other[k] for k in (
            "kind", "source_key", "snapshot", "version", "locator")}, evidence=other["evidence"], basis=None, confirmation="needs_review"))
        page = self.soup(self.compare())
        self.assertTrue(page.select(f'a[href="/recording-notes/{note["note_id"]}/merge?other={second}"]'))
        self.assertNotIn("pair_0", self.candidates(self.compare()))
        review = self.review(pair_0="0")
        self.assertIn(self.t("note_compare.action.separate"), review.get_data(as_text=True))
        self.assertNotIn(self.t("note_compare.save"), [b.get_text(strip=True) for b in self.parsed(review).select("button")])

    def test_audio_opens_from_the_album_track_and_the_single_track_page_works(self):
        address = f"analysis={self.source(OTHER)['active_analysis_id']}&anchor=first"
        path = f"/recording-notes/add?{address}&track=1-1"
        self.assertEqual(self.get(path.replace("1-1", "9-9")).status_code, 404)
        self.assertEqual(self.send("/recording-notes/add", **self.fields(path, self.t("recording_note.create"))).status_code, 303)
        note = self.notes.all()[0]
        self.assertEqual([m["kind"] for m in note["members"]], ["album_track"])
        page = f"/albums/detail?{address}"
        self.assertFalse(self.soup(page).select("#album-notes .media-open"))
        self.notes.create_track(note["note_id"], title="Audio", media=("spotify_uri", self.SPOTIFY), **dict(basis=None, confirmation="confirmed"))
        button = self.soup(page).select("#album-notes .media-open")
        self.assertEqual(len(button), 1)
        with mock.patch("jdl.web.media_views.launch_source"):
            fields = {i["name"]: i["value"] for i in button[0].select("input") if i["name"] != "csrf"}
            self.assertEqual(self.send("/media/open", **fields).status_code, 204)
        source = self.source(OTHER)
        self.store.set_enabled(source["album_source_id"], source["revision"], False)
        text = self.soup(f"/recording-notes/{note['note_id']}").get_text()
        self.assertIn(self.t("recording_note.state.disabled"), text)
        self.assertIn("First Tune", self.send("/recording-notes/export", note_id=note["note_id"]).get_data(as_text=True))


class MergeTests(MatchCase):
    def pair(self, **other):
        first = self.notes.create("First Tune", artist="Alan", body="One", member=self.member(),
                                  conclusions=[dict(item="Date", value="1960", basis=None, confirmation="confirmed")])
        second = self.notes.create(**dict(dict(title="Another", artist="Ben", body="Two", member=self.member("Second Tune"),
                                   conclusions=[dict(item="Take", value="2", basis="Heard", confirmation="needs_review")]), **other))
        return first, second

    def merge(self, first, second, **changes):
        data = self.fields(f"/recording-notes/{first}/merge?other={second}", self.t("note_merge.submit"))
        return self.send(f"/recording-notes/{first}/merge", **data | {"confirm": "1"} | changes)

    def test_everything_moves_and_the_backup_brings_both_back(self):
        first, second = self.pair()
        track = self.notes.create_track(second, title="Audio", media=("spotify_uri", self.SPOTIFY), basis="A", confirmation="confirmed")
        self.notes.add_track(first, track if isinstance(track, int) else track[0], basis="B", confirmation="confirmed")
        choice = self.soup(f"/recording-notes/{first}/merge")
        self.assertEqual([o["value"] for o in choice.select("select[name=other] option")], ["", str(second)])
        self.assertEqual(self.merge(first, second, confirm="").status_code, 400)
        self.assertEqual(len(self.notes.all()), 2)
        self.assertEqual(self.merge(first, second).status_code, 303)
        note, = self.notes.all()
        self.assertEqual((note["note_id"], note["title"], note["artist"]), (first, "First Tune", "Alan"))
        for text in ("One", "Two", "Another", "Ben"):
            self.assertIn(text, note["body"])
        self.assertEqual([c["item"] for c in note["conclusions"]], ["Date", "Take"])
        self.assertEqual([m["evidence"]["title"] for m in note["members"]], ["First Tune", "Second Tune"])
        self.assertEqual([row["basis"] for row in note["tracks"]], ["B\nA"])
        saved, = (self.media.path.parent / "backups").glob("media-before-merge-*.zip")
        self.assertIn(self.t("management.before_merge"), self.soup("/sources/backups").get_text())
        restore_media_bundle(self.media.path, saved)
        with closing(sqlite3.connect(self.media.path)) as db:
            self.assertEqual(db.execute("SELECT title, body FROM recording_notes ORDER BY note_id").fetchall(),
                             [("First Tune", "One"), ("Another", "Two")])

    def test_a_missing_artist_is_taken_over_without_a_heading(self):
        first = self.notes.create("First Tune", member=self.member())
        second = self.notes.create("First Tune", artist="Ben", member=self.member("Second Tune"))
        self.assertEqual(self.merge(first, second).status_code, 303)
        note, = self.notes.all()
        self.assertEqual((note["artist"], note["body"]), ("Ben", ""))

    def test_changed_or_too_long_notes_stay_apart(self):
        first, second = self.pair()
        self.assertEqual(self.merge(first, second, other_fingerprint="x").status_code, 409)
        with self.assertRaises(ChangedNoteError):
            self.notes.merge(first, first, (None, None), heading="x")
        third = self.notes.create("Long", body="x" * (MAX_BODY - 1))
        self.assertEqual(self.merge(first, third).status_code, 400)
        marks = tuple(self.notes.get(key)["fingerprint"] for key in (first, third))
        with self.assertRaises(NoteLimitError):
            self.notes.merge(first, third, marks, heading="x")
        self.assertEqual(len(self.notes.all()), 3)
        self.assertFalse(list((self.media.path.parent / "backups").glob("media-before-merge-*")))
        self.assertEqual(self.get(f"/recording-notes/{first}/merge?other={first}").status_code, 404)


class LaterAnalysisTests(MatchCase):
    def carry_page(self, chosen=None):
        """Submit the page, with the boxes a browser would send or the given ones."""
        page = self.soup("/media/carry-over")
        form = page.select_one("#notes form")
        if chosen is None:
            chosen = [b["value"] for b in form.select("input[name=member][checked]")]
        return self.send("/media/carry-over", kind="notes", member=chosen,
                         fingerprint=form.select_one("[name=fingerprint]")["value"])

    def plan(self):
        with self.client.application.test_request_context(base_url=self.BASE):
            return note_carry.note_plan()

    def group_of(self):
        return {i["note_title"]: i["group"] for i in self.plan()["items"]}

    def test_a_recording_is_added_beside_its_earlier_statement(self):
        for title in ("First Tune", "Second Tune"):
            self.notes.create(title, member=dict(self.stated(title), **dict(basis="Mine", confirmation="confirmed")))
        self.assertEqual(self.group_of(), {})
        self.use_page((b"Third Tune", b"Third Song"))
        self.assertEqual(self.group_of(), {"First Tune": "same", "Second Tune": "same"})
        self.assertIn(self.t("media.carry_notes_waiting", count=2), self.soup("/recording-notes").get_text())
        self.assertEqual(self.carry_page().status_code, 303)
        self.assertEqual(self.group_of(), {})
        self.assertTrue(list((self.media.path.parent / "backups").glob("media-before-carry-over-*.zip")))
        note = self.notes.all()[0]
        before, after = note["members"]
        self.assertEqual((after["basis"], after["confirmation"], after["confirmed_at"]), ("Mine", "confirmed", before["confirmed_at"]))
        page = self.soup(f"/recording-notes/{note['note_id']}")
        self.assertEqual(len(page.select(".recording-note-compared thead th")), 2)
        self.assertEqual(len(page.select(".recording-note-earlier article")), 1)

    def stated(self, title):
        from jdl.web.note_statements import recording_statements
        ref = self.recording(title)
        with self.client.application.test_request_context(base_url=self.BASE):
            row, = recording_statements(ref["source_document_id"], ref["artifact_id"], [ref["recording_id"]])
        return dict(place=row["place"], evidence=row["evidence"])

    def test_a_lost_or_excluded_recording_is_not_guessed(self):
        self.notes.create("Third Tune", member=dict(self.stated("Third Tune"), **dict(basis=None, confirmation="confirmed")))
        self.use_page((b"Third Tune", b"Third Song"))
        self.assertEqual(self.group_of(), {"Third Tune": "none"})
        page = self.soup("/media/carry-over")
        self.assertFalse(page.select("#notes input[type=checkbox]"))
        self.assertEqual(self.carry_page([str(self.notes.all()[0]["members"][0]["member_id"])]).status_code, 409)
        set_enabled(self.paths.database_path, self.session_id, get_metadata(self.paths.database_path, self.session_id)["revision"], False)
        self.assertEqual(self.group_of(), {})

    def ready(self):
        self.save(self.review(), confirmation="confirmed", basis="Mine")
        self.assertEqual(self.group_of(), {})

    def test_album_tracks_follow_a_new_analysis(self):
        self.ready()
        self.register_other((b"Third Tune", b"Third Song"))
        groups = self.group_of()
        self.assertEqual((groups["First Tune"], groups["Second Tune"], groups["Third Tune"]), ("same", "same", "none"))
        self.assertEqual(self.carry_page().status_code, 303)
        self.assertEqual(self.group_of(), {"Third Tune": "none"})
        note = next(n for n in self.notes.all() if n["title"] == "First Tune")
        self.assertEqual([m["kind"] for m in note["members"]], ["recording", "album_track", "album_track"])
        self.assertEqual(note["members"][2]["confirmation"], "confirmed")
        self.assertEqual(len(self.soup(f"/recording-notes/{note['note_id']}").select(".recording-note-earlier article")), 1)

    def test_a_changed_date_is_left_to_the_user(self):
        self.ready()
        self.register_other((b"January 5, 1960", b"January 6, 1960"))
        # The other session of the album keeps its date.
        self.assertEqual(self.group_of(), {"First Tune": "changed", "Second Tune": "changed", "Third Tune": "changed",
                                           "Fourth Tune": "same"})
        self.assertEqual(len(self.soup("/media/carry-over").select("#notes input[checked]")), 1)
        item = next(i for i in self.plan()["items"] if i["group"] == "changed")
        self.assertEqual(self.carry_page([]).status_code, 303)
        self.assertEqual(self.carry_page([str(item["member_id"])]).status_code, 303)
        added = self.notes.get(item["note_id"])["members"][-1]
        self.assertEqual((added["confirmation"], added["basis"]), ("needs_review", "Mine"))
        stale = self.send("/media/carry-over", kind="notes", member=[str(item["member_id"])], fingerprint="x")
        self.assertEqual(stale.status_code, 409)

    def test_a_later_check_is_only_suggested(self):
        address = f"analysis={self.source(OTHER)['active_analysis_id']}&anchor=first"
        self.send("/recording-notes/add", **self.fields(f"/recording-notes/add?{address}&track=1-1", self.t("recording_note.create")))
        source = self.source(OTHER)
        self.store.add_check(source["album_source_id"], source["revision"], **self.check())
        self.assertEqual(self.group_of(), {"First Tune": "checked"})
        self.assertEqual(len(self.notes.all()[0]["members"]), 1)
        self.assertFalse(self.soup("/media/carry-over").select("#notes input[checked]"))
        self.carry_page([str(self.notes.all()[0]["members"][0]["member_id"])])
        note, = self.notes.all()
        self.assertEqual([m["kind"] for m in note["members"]], ["album_track", "recording"])
        self.assertEqual(note["members"][1]["confirmation"], "needs_review")
        self.assertEqual(self.group_of(), {})
        self.assertEqual(self.get(f"/recording-notes/{note['note_id']}").status_code, 200)

    def test_a_recording_on_another_note_leads_to_joining(self):
        address = f"analysis={self.source(OTHER)['active_analysis_id']}&anchor=first"
        self.send("/recording-notes/add", **self.fields(f"/recording-notes/add?{address}&track=1-1", self.t("recording_note.create")))
        other = self.notes.create("Elsewhere", member=self.member())
        source = self.source(OTHER)
        self.store.add_check(source["album_source_id"], source["revision"], **self.check())
        self.assertEqual(self.group_of(), {"First Tune": "elsewhere"})
        page = self.soup("/media/carry-over")
        self.assertTrue(page.select(f'#notes a[href$="/merge?other={other}"]'))
        self.assertFalse(page.select("#notes input[type=checkbox]"))

    def test_an_unreadable_album_library_keeps_the_note_open(self):
        self.ready()
        key = self.notes.all()[0]["note_id"]
        with album_transaction(self.store.path, write=True) as db:
            db.execute("UPDATE album_sources SET is_enabled=0 WHERE source_url=?", (OTHER,))
        self.assertEqual(self.get(f"/recording-notes/{key}").status_code, 200)
        from jdl.album_research.library import AlbumLibraryError
        with mock.patch("jdl.web.note_statements.library", side_effect=AlbumLibraryError("fixture")):
            page = self.get(f"/recording-notes/{key}")
        self.assertEqual(page.status_code, 200)
        self.assertIn(self.t("recording_note.state.core_unavailable"), page.get_data(as_text=True))
