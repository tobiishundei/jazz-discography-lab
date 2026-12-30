"""Spotify tracks pasted together for one edition. All data is invented; nothing is opened or fetched."""
import unittest
from unittest import mock

import test_media_gallery as gallery_tests
from jdl.media_research import MediaResearchError
from jdl.media_research.repository import (MAX_BULK_URLS, ChangedEditionError, spotify_track_uris,
                                           suggested_numbers)

try:
    from bs4 import BeautifulSoup
    from jdl.web.i18n import translate
except ModuleNotFoundError as exc:
    if exc.name in ("flask", "werkzeug", "jinja2", "bs4", "markupsafe"):
        raise unittest.SkipTest("Web dependencies unavailable in verification runtime")
    raise


def url(letter):
    return f"https://open.spotify.com/track/{letter * 22}?si=x"


def uri(letter):
    return "spotify:track:" + letter * 22


def track(key, number, disc=None, side=None):
    return dict(track_id=key, track_number=number, disc_number=disc, disc_side=side)


class PastedListTests(unittest.TestCase):
    def test_order_and_repeats_are_kept_and_other_entries_counted(self):
        text = f"{url('b')}\n{uri('a')}\r\n https://open.spotify.com/album/{'c' * 22} words {url('b')}"
        self.assertEqual(spotify_track_uris(text), ([uri("b"), uri("a"), uri("b")], 2))
        self.assertEqual(spotify_track_uris(""), ([], 0))

    def test_numbers_are_suggested_only_for_a_complete_matching_list(self):
        numbered = [track(1, 2), track(2, 1), track(3, 1, 2)]
        self.assertEqual(suggested_numbers(numbered, 3), {2: 1, 1: 2, 3: 3})
        self.assertEqual(suggested_numbers([track(1, 1, side="B"), track(2, 1, side="A")], 2), {2: 1, 1: 2})
        for tracks, count in ((numbered, 2), (numbered, 4), ([track(1, 1), track(2, None)], 2),
                              ([track(1, 1), track(2, 1)], 2), ([track(1, 1), track(2, 1, 1)], 2)):
            self.assertEqual(suggested_numbers(tracks, count), {}, (tracks, count))


class BulkSourceTests(unittest.TestCase):
    BASE = gallery_tests.MediaWebTests.BASE
    get = gallery_tests.MediaWebTests.get
    post = gallery_tests.MediaWebTests.post

    def setUp(self):
        gallery_tests.MediaWebTests.setUp(self)
        self.repo.initialize()
        self.edition = self.repo.create_edition("Invented Album")
        self.tracks = [self.repo.create_track(title, edition_id=self.edition) for title in ("One", "Two", "Three")]
        self.other = self.repo.create_track("Elsewhere")
        self.path = f"/media/edition/{self.edition}/sources"
        self.client.set_cookie("jdl_language", "en", domain="127.0.0.1")

    def check(self, *letters, status=200):
        response = self.post(self.path, step="check", urls="\n".join(map(url, letters)))
        self.assertEqual(response.status_code, status, response.get_data(True))
        return BeautifulSoup(response.data, "html.parser")

    def register(self, page, *numbers, **changes):
        form = page.select_one("main form")
        data = {i["name"]: i.get("value", "") for i in form.select("input")
                if i["type"] != "checkbox" or i.has_attr("checked")}  # As a browser sends it.
        data |= {f"track_{key}": str(number) for key, number in zip(self.tracks, numbers)}
        data |= {"compared": "1"} | changes
        return self.client.post(form["action"], data=data, base_url=self.BASE)

    def entered(self, page):
        return [page.select_one(f"[name=track_{key}]")["value"] for key in self.tracks]

    def sources(self):
        return [(m["track_id"], m["kind"], m["locator"]) for m in self.repo.list_media()]

    def assert_refused(self, response, key, **values):
        self.assertEqual(response.status_code, 400)
        page = BeautifulSoup(response.data, "html.parser")
        self.assertEqual(page.select_one("[role=alert]").get_text(), translate("en", key, **values))
        return page

    def test_unnumbered_tracks_are_never_guessed(self):
        page = self.check("a", "b", "c")
        self.assertEqual(self.entered(page), ["", "", ""])
        self.assertIn(translate("en", "media.bulk_enter"), page.get_text())
        self.assertEqual(self.sources(), [])  # Checking registers nothing.
        self.assert_refused(self.register(page), "media.bulk_none")
        response = self.register(page, 3, "", 1)
        self.assertEqual((response.status_code, response.location), (
            303, f"/media/edition/{self.edition}/tracks?order={self.tracks[2]}.{self.tracks[0]}"))  # Not numbered yet.
        self.assertEqual(self.sources(), [(self.tracks[0], "spotify_uri", uri("c")), (self.tracks[2], "spotify_uri", uri("a"))])
        self.assertIn(translate("en", "media.bulk_done", added=2), self.get(f"/media/edition/{self.edition}").get_data(True))

    def test_numbered_tracks_are_filled_in_except_registered_ones(self):
        for key, number in zip(self.tracks, (3, 1, 2)):
            self.repo.update_track(key, track_number=number)
        page = self.check("a", "b", "c")
        self.assertEqual(self.entered(page), ["3", "1", "2"])
        self.assertIn(translate("en", "media.bulk_filled"), page.get_text())
        self.assertEqual(self.entered(self.check("a", "b")), ["", "", ""])
        self.repo.create_media(self.tracks[1], "spotify_uri", uri("z"))
        self.repo.create_media(self.tracks[2], "physical", "Shelf 1")
        self.assertEqual(self.entered(self.check("a", "b", "c")), ["3", "", "2"])

    def test_existing_sources_stay_and_the_same_one_is_skipped(self):
        self.repo.create_media(self.tracks[0], "spotify_uri", uri("a"), notes="mine")
        self.repo.create_media(self.tracks[1], "spotify_uri", uri("z"))
        before = self.repo.list_media()
        self.assertEqual(self.register(self.check("a", "b"), 1, 2).status_code, 303)
        after = self.repo.list_media()
        self.assertEqual([m for m in after if m in before], before)
        self.assertEqual(self.sources()[2:], [(self.tracks[1], "spotify_uri", uri("b"))])
        text = self.get(f"/media/edition/{self.edition}").get_data(True)
        self.assertIn(translate("en", "media.bulk_done", added=1) + " " + translate("en", "media.bulk_skipped", count=1), text)

    def test_wrong_numbers_keep_what_was_entered(self):
        page = self.check("a", "b", "c")
        again = self.assert_refused(self.register(page, 2, 2, 1), "media.bulk_repeated", numbers="2")
        self.assertEqual(self.entered(again), ["2", "2", "1"])
        for key in ("media.bulk_enter", "media.bulk_filled"):  # Neither describes what the person entered.
            self.assertNotIn(translate("en", key), again.get_text())
        for wrong in ("0", "4", "-1", "1.5", "x", "01"):
            again = self.assert_refused(self.register(page, wrong, 2), "media.bulk_range", count=3)
            self.assertEqual(self.entered(again)[:2], [wrong, "2"])
        self.assertEqual(self.sources(), [])
        self.assertEqual(self.register(again, 1, 2, 3).status_code, 303)  # The page can still be corrected.

    def test_order_must_be_compared_before_registration(self):
        page = self.check("a", "b", "c")
        self.assertTrue(page.select_one("[name=compared]").has_attr("required"))
        data = {i["name"]: i.get("value", "") for i in page.select("main form input") if i["type"] != "checkbox"}
        again = self.assert_refused(self.client.post(self.path, data=data | {f"track_{self.tracks[0]}": "2"},
                                                     base_url=self.BASE), "media.bulk_unconfirmed")
        self.assertEqual((self.entered(again), self.sources()), (["2", "", ""], []))

    def test_page_tells_the_script_what_is_provisional(self):
        self.repo.create_media(self.tracks[1], "spotify_uri", uri("z"))
        page = self.check("a", "b", "c")
        self.assertTrue(page.select_one("form[data-place-tracks]").has_attr("data-provisional"))
        self.assertEqual([tr.has_attr("data-has-spotify") for tr in page.select("tbody tr")][:3], [False, True, False])
        again = self.assert_refused(self.register(page, 9), "media.bulk_range", count=3)
        self.assertFalse(again.select_one("form[data-place-tracks]").has_attr("data-provisional"))

    def test_changed_edition_is_checked_again(self):
        page = self.check("a", "b", "c")
        self.repo.create_media(self.tracks[0], "physical", "Shelf 1")
        again = self.assert_refused(self.register(page, 1, 2, 3), "media.bulk_changed")
        self.assertEqual((len(self.sources()), self.entered(again)), (1, ["1", "2", "3"]))
        self.assertEqual(self.register(again).status_code, 303)
        self.assertEqual(len(self.sources()), 4)

    def test_registration_is_all_or_nothing(self):
        _, state = self.repo.edition_sources(self.edition)
        for chosen, error in (({self.tracks[0]: uri("a"), self.tracks[1]: "spotify:track:bad"}, MediaResearchError),
                              ({self.tracks[0]: uri("a"), self.other: uri("b")}, ChangedEditionError)):
            with self.assertRaises(error):
                self.repo.add_spotify_sources(self.edition, chosen, state)
            self.assertEqual(self.sources(), [])
        with self.assertRaises(ChangedEditionError):
            self.repo.add_spotify_sources(self.edition, {self.tracks[0]: uri("a")}, "old")

    def test_lists_that_cannot_be_used(self):
        response = self.post(self.path, step="check", urls="https://open.spotify.com/album/" + "a" * 22)
        page = self.assert_refused(response, "media.bulk_no_urls")
        self.assertIn("/album/", page.select_one("textarea").get_text())
        self.assert_refused(self.post(self.path, step="check", urls=(url("a") + "\n") * (MAX_BULK_URLS + 1)),
                            "media.bulk_too_many", count=MAX_BULK_URLS)
        empty = self.repo.create_edition("Empty")
        self.assert_refused(self.post(f"/media/edition/{empty}/sources", step="check", urls=url("a")), "media.bulk_no_tracks")
        self.assertNotIn("bulk-sources", self.get(f"/media/edition/{empty}").get_data(True))
        self.assertIn(translate("en", "media.bulk_ignored", count=1),
                      BeautifulSoup(self.post(self.path, step="check", urls=url("a") + " x").data, "html.parser").get_text())

    def test_requests_are_protected(self):
        self.assertEqual(self.get(self.path).location, f"/media/edition/{self.edition}#edition-tracks")
        with mock.patch.object(type(self.repo), "add_spotify_sources") as add:
            for path, data in ((self.path, dict(csrf="x", step="check", urls=url("a"))), (self.path, dict(csrf="fixture-token", urls=url("a"))),
                               (self.path + "?a=1", dict(csrf="fixture-token", step="check", urls=url("a"))),
                               (self.path, dict(csrf="fixture-token", step=["check", "register"], urls=url("a")))):
                self.assertEqual(self.client.post(path, data=data, base_url=self.BASE).status_code, 400)
            self.assertEqual(self.post("/media/edition/99/sources", step="check", urls=url("a")).status_code, 404)
            add.assert_not_called()

    def test_both_languages_and_escaping(self):
        self.repo.update_track(self.tracks[0], title="<b>One</b>")
        for lang in ("ja", "en"):
            self.client.set_cookie("jdl_language", lang, domain="127.0.0.1")
            page = self.check("a", "b")
            self.assertFalse(page.select("main b"))
            text = page.get_text()
            for key in ("bulk_title", "bulk_number", "bulk_number_note", "bulk_effect", "bulk_register"):
                self.assertIn(translate(lang, "media." + key), text)
            self.assertIn(translate(lang, "media.bulk_counts", urls=2, tracks=3), text)
            self.assertNotIn(translate(lang, "media.bulk_cancel_note"), text)
            with mock.patch("jdl.web.media_views.AlbumOrigins.can_cancel", return_value=True):
                self.assertIn(translate(lang, "media.bulk_cancel_note"), self.check("a").get_text())


if __name__ == "__main__":
    unittest.main()
