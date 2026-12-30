"""Editing the tracks of one edition together. All data is invented."""
import unittest

import test_bulk_sources as bulk
import test_media_gallery as gallery_tests
from jdl.media_research import MediaResearchError
from jdl.media_research.repository import ChangedEditionError, matching_numbers, numbered_places

BeautifulSoup, translate, url, uri = bulk.BeautifulSoup, bulk.translate, bulk.url, bulk.uri


class NumberingTests(unittest.TestCase):
    def test_sides_numbers_and_removed_tracks(self):
        rows = [(1, "A", None, False), (2, None, None, False), (3, "B", None, True), (4, None, None, False),
                (5, None, 5, False), (6, None, None, False), (7, "B", None, False), (8, 2, None, False)]
        self.assertEqual(numbered_places(rows), {1: ("A", 1), 2: ("A", 2), 4: ("B", 1), 5: ("B", 5),
                                                 6: ("B", 6), 7: ("B", 7), 8: (2, 1)})
        self.assertEqual(numbered_places([(1, None, None, False), (2, None, None, False)]), {1: (None, 1), 2: (None, 2)})

    def test_only_unambiguous_registered_uris_match(self):
        def track(key, *letters):
            return dict(track_id=key, sources=[dict(kind="spotify_uri", locator=uri(x)) for x in letters])
        self.assertEqual(matching_numbers([track(1, "b"), track(2, "z"), track(3)], [uri("a"), uri("b")]), {1: 2})
        self.assertEqual(matching_numbers([track(1, "a"), track(2, "a")], [uri("a")]), {})
        self.assertEqual(matching_numbers([track(1, "a")], [uri("a"), uri("a")]), {})
        self.assertEqual(matching_numbers([track(1, "a", "b")], [uri("a"), uri("b")]), {})


class EditionTrackTests(unittest.TestCase):
    BASE = gallery_tests.MediaWebTests.BASE
    get = gallery_tests.MediaWebTests.get
    post = gallery_tests.MediaWebTests.post
    assert_refused = bulk.BulkSourceTests.assert_refused

    def setUp(self):
        bulk.BulkSourceTests.setUp(self)
        self.sources_path, self.path = self.path, f"/media/edition/{self.edition}/tracks"

    def page(self, query="", status=200):
        response = self.get(self.path + query)
        self.assertEqual(response.status_code, status)
        return BeautifulSoup(response.data, "html.parser")

    def fields(self, page, name):
        return [i["value"] for i in page.select(f"main form input[name^={name}_]")]

    def ids(self, page):
        return [int(i["name"][6:]) for i in page.select("main form input[name^=title_]")]

    def save(self, page, order=None, **changes):
        """Send the page as a browser does, with its rows in the given order."""
        data = {i["name"]: i.get("value", "") for i in page.select("main form input")
                if i["type"] != "checkbox" and i["name"].split("_")[0] not in ("title", "start", "number")}
        for key in order or self.ids(page):
            for name in ("start", "title", "number"):
                data[f"{name}_{key}"] = page.select_one(f"[name={name}_{key}]")["value"]
        return self.client.post(self.path, data=data | changes, base_url=self.BASE)

    def stored(self):
        return {t["track_id"]: (t["disc_side"] or t["disc_number"], t["track_number"], t["title"])
                for t in self.repo.list_tracks() if t["edition_id"] == self.edition}

    def test_order_and_sides_are_saved_together(self):
        one, two, three = self.tracks
        self.repo.update_track(one, notes="Take 1")
        response = self.save(self.page(), [three, one, two],
                             **{f"start_{three}": "ａ", f"start_{two}": "B", f"title_{two}": "Two (alternate)"})
        self.assertEqual((response.status_code, response.location), (303, f"/media/edition/{self.edition}#edition-tracks"))
        self.assertEqual(self.stored(), {three: ("A", 1, "Three"), one: ("A", 2, "One"), two: ("B", 1, "Two (alternate)")})
        self.assertEqual(next(t["notes"] for t in self.repo.list_tracks() if t["track_id"] == one), "Take 1")
        self.assertIn(translate("en", "media.arrange_done", count=3), self.get(f"/media/edition/{self.edition}").get_data(True))
        page = self.page()
        self.assertEqual((self.ids(page), self.fields(page, "start"), self.fields(page, "number")),
                         ([three, one, two], ["A", "", "B"], ["", "", ""]))

    def test_unchanged_tracks_are_not_written(self):
        for key, number in zip(self.tracks, (1, 3, 4)):
            self.repo.update_track(key, disc_number="A", track_number=number)
        page, before = self.page(), self.repo.list_tracks()
        self.assertEqual(self.fields(page, "number"), ["", "3", ""])  # A gap stays as it was entered.
        self.assertEqual(self.save(page).status_code, 303)
        self.assertEqual(self.repo.list_tracks(), before)

    def test_problems_keep_the_entries_and_save_nothing(self):
        one, two, three = self.tracks
        before = self.repo.list_tracks()
        for changes, key, values in (
                ({f"start_{one}": "AB"}, "arrange_bad_start", dict(title="One")),
                ({f"number_{two}": "0"}, "arrange_bad_number", dict(title="Two")),
                ({f"title_{three}": " "}, "arrange_bad_title", dict(title="Three")),
                ({f"start_{three}": "A", f"start_{one}": "B", f"start_{two}": "A"}, "arrange_repeated", dict(numbers="A-1")),
                ({f"number_{one}": "2", f"number_{two}": "2"}, "arrange_repeated", dict(numbers="—-2")),
                ({f"delete_{one}": "1"}, "arrange_unconfirmed", {})):
            order = [three, one, two]
            again = self.assert_refused(self.save(self.page(), order, **changes), "media." + key, **values)
            self.assertEqual(self.ids(again), order)
            for name, value in changes.items():
                field = again.select_one(f"[name={name}]")
                self.assertTrue(field.has_attr("checked") if name.startswith("delete") else field["value"] == value.strip())
        self.assertEqual(self.repo.list_tracks(), before)

    def test_deletion_needs_confirmation_and_an_unused_track(self):
        one, two, three = self.tracks
        self.repo.create_media(one, "physical", "Shelf 1")
        page = self.page()
        self.assertIsNone(page.select_one(f"[name=delete_{one}]"))
        self.assertIn(translate("en", "media.arrange_in_use"), page.get_text())
        self.assert_refused(self.save(page, **{f"delete_{one}": "1", "confirm": "1"}), "media.arrange_changed")
        self.repo.create_media(two, "physical", "Shelf 2")  # Added after the page was shown.
        self.assert_refused(self.save(page, **{f"delete_{two}": "1", "confirm": "1"}), "media.arrange_changed")
        self.assertEqual(len(self.stored()), 3)
        self.assertEqual(self.save(page, **{f"delete_{three}": "1", "confirm": "1", f"start_{one}": "1"}).status_code, 303)
        self.assertEqual(self.stored(), {one: (1, 1, "One"), two: (1, 2, "Two")})
        self.assertIn(translate("en", "media.arrange_deleted", count=1), self.get(f"/media/edition/{self.edition}").get_data(True))

    def test_changed_edition_is_checked_again(self):
        page = self.page()
        added = self.repo.create_track("Four", edition_id=self.edition)
        again = self.assert_refused(self.save(page, self.tracks[::-1]), "media.arrange_changed")
        self.assertEqual(self.ids(again), self.tracks[::-1] + [added])
        self.assertEqual(self.stored()[self.tracks[0]], (None, None, "One"))
        self.assertEqual(self.save(again).status_code, 303)
        self.assertEqual(self.stored()[added], (None, 4, "Four"))

    def test_repository_saves_all_or_nothing(self):
        _, state = self.repo.edition_tracks(self.edition)
        good = {key: dict(title="New", disc_number="A", track_number=n) for n, key in enumerate(self.tracks, 1)}
        before = self.repo.list_tracks()
        bad = good | {self.tracks[2]: dict(title="", disc_number=None, track_number=1)}
        for changes, deleted, fingerprint, error in ((bad, [], state, MediaResearchError), (good, [], "old", ChangedEditionError),
                (good, [self.other], state, ChangedEditionError), (good, [self.tracks[0]], state, ChangedEditionError),
                ({self.tracks[0]: good[self.tracks[0]]}, [], state, ChangedEditionError)):
            with self.assertRaises(error):
                self.repo.save_edition_tracks(self.edition, changes, deleted, fingerprint)
            self.assertEqual(self.repo.list_tracks(), before)

    def bulk_page(self, *letters):
        return BeautifulSoup(self.post(self.sources_path, step="check", urls=" ".join(map(url, letters))).data, "html.parser")

    def register(self, page, **changes):
        data = {i["name"]: i.get("value", "") for i in page.select("main form input")
                if i["type"] != "checkbox" or i.has_attr("checked")}
        return self.client.post(self.sources_path, data=data | {"compared": "1"} | changes, base_url=self.BASE)

    def test_spotify_order_is_handed_over_without_being_saved(self):
        one, two, three = self.tracks
        page = self.bulk_page("a", "b")
        self.assertTrue(page.select_one("[name=arrange]").has_attr("checked"))
        response = self.register(page, **{f"track_{three}": "1", f"track_{one}": "2"})
        self.assertEqual((response.status_code, response.location), (303, f"{self.path}?order={three}.{one}"))
        page = self.page(f"?order={three}.{one}")
        self.assertEqual(self.ids(page), [three, one, two])
        self.assertEqual([bool(tr.select(".media-tag")) for tr in page.select("tbody tr")], [False, False, True])
        self.assertIn(translate("en", "media.arrange_from_spotify"), page.get_text())
        self.assertEqual(self.stored()[three], (None, None, "Three"))
        self.assertEqual(self.save(page, **{f"start_{three}": "A", f"start_{one}": "B"}).status_code, 303)
        self.assertEqual({k: v[:2] for k, v in self.stored().items()}, {three: ("A", 1), one: ("B", 1), two: ("B", 2)})
        # Pasting the same list again needs no numbers, and a numbered edition is not reordered unasked.
        page = self.bulk_page("b", "a")
        self.assertEqual([page.select_one(f"[name=track_{key}]")["value"] for key in self.tracks], ["1", "", "2"])
        self.assertIn(translate("en", "media.bulk_matched"), page.get_text())
        self.assertFalse(page.select_one("[name=arrange]").has_attr("checked"))
        self.assertEqual(self.register(page).location, f"/media/edition/{self.edition}#edition-tracks")
        self.assertEqual(self.register(page, arrange="1").location, f"{self.path}?order={one}.{three}")
        self.assertEqual(len(self.repo.list_media()), 2)

    def test_requests_are_protected(self):
        self.page("?order=x", 400)
        self.assertEqual(self.ids(self.page(f"?order=999.{self.tracks[1]}"))[0], self.tracks[1])
        self.assertEqual(self.get("/media/edition/99/tracks").status_code, 404)
        self.assertEqual(self.save(self.page(), csrf="x").status_code, 400)
        self.assertEqual(self.save(self.page(), **{f"start_{self.tracks[0]}": ["A", "B"]}).status_code, 400)
        self.assertEqual(self.stored()[self.tracks[0]], (None, None, "One"))

    def test_both_languages_escaping_and_return(self):
        self.repo.update_track(self.tracks[0], title='<b>"One"</b>', notes="<i>x</i>")
        for lang in ("ja", "en"):
            self.client.set_cookie("jdl_language", lang, domain="127.0.0.1")
            page = self.page()
            self.assertFalse(page.select("main b, main i"))
            for key in ("arrange_title", "arrange_help", "arrange_number_note", "arrange_effect", "arrange_save"):
                self.assertIn(translate(lang, "media." + key), page.get_text())
        origin = "gallery?q=x"
        edition = BeautifulSoup(self.client.get(f"/media/edition/{self.edition}", query_string=dict(origin=origin),
                                               base_url=self.BASE).data, "html.parser")
        link = next(a["href"] for a in edition.select("#edition-tracks a") if "/tracks" in a["href"])
        page = BeautifulSoup(self.get(link).data, "html.parser")
        self.assertEqual(page.select_one("[name=origin]")["value"], origin)
        self.assertIn("origin=", self.save(page).location)


if __name__ == "__main__":
    unittest.main()
