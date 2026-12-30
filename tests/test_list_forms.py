"""One search layout for every list, and the separate gallery and library menu entries."""
import unittest

import test_media_gallery as gallery_tests

try:
    from bs4 import BeautifulSoup
    from jdl.web.i18n import translate
except ModuleNotFoundError as exc:
    if exc.name in ("flask", "werkzeug", "jinja2", "bs4", "markupsafe"):
        raise unittest.SkipTest("Web dependencies unavailable in verification runtime")
    raise


class ListFormTests(unittest.TestCase):
    BASE = gallery_tests.MediaWebTests.BASE
    setUp = gallery_tests.MediaWebTests.setUp
    get = gallery_tests.MediaWebTests.get
    post = gallery_tests.MediaWebTests.post
    add_link = gallery_tests.MediaWebTests.add_link

    def page(self, path, status=200, **args):
        response = self.get(path, query_string=args)
        self.assertEqual(response.status_code, status, (path, args))
        return BeautifulSoup(response.data, "html.parser")

    def test_menu_shows_the_usual_entries_and_folds_the_rest(self):
        for lang in ("ja", "en"):
            self.client.set_cookie("jdl_language", lang, domain="127.0.0.1")
            nav = self.page("/").nav
            more = nav.select_one("details#nav-more")
            self.assertEqual(more.summary.get_text(strip=True), translate(lang, "nav.more"))
            folded = [a["href"] for a in more.select("a")]
            self.assertEqual(folded, ["/sessions", "/media", "/reviews", "/dictionaries/roles"])
            self.assertEqual([a["href"] for a in nav.select("a") if a["href"] not in folded and a["href"] != "/shutdown"],
                             ["/", "/recordings", "/personnel", "/albums", "/media/gallery", "/sources"])
            self.assertEqual(nav.select_one('a[href="/media"]').get_text(strip=True), translate(lang, "media.library"))

    def test_menu_marks_exactly_one_current_entry(self):
        self.add_link()
        for path, args, expected in (
                ("/", {}, "/"), ("/recordings", {}, "/recordings"), ("/search/sessions", {}, "/sessions"),
                ("/recordings/detail", self.ref, "/recordings"), ("/reviews", {}, "/reviews"),
                ("/media/gallery", {}, "/media/gallery"), ("/media", {}, "/media"),
                ("/media/edition/1", {}, "/media/gallery"), ("/media/track/1", {}, "/media"),
                ("/media/edition/1", {"origin": "library?q=S"}, "/media"),
                ("/media/track/1", {"origin": "gallery?q=S"}, "/media/gallery"),
                ("/albums", {}, "/albums"),
                ("/sources", {}, "/sources"), ("/sources/import", {}, "/sources"),
                ("/sources/albums", {}, "/sources"), ("/sources/backups", {}, "/sources"), ("/dictionaries/modifiers", {}, "/dictionaries/roles")):
            with self.subTest(path=path, args=args):
                current = self.page(path, **args).select("nav [aria-current]")
                self.assertEqual([a["href"] for a in current], [expected])
                self.assertEqual(current[0]["aria-current"], "page" if path == expected else "location")
                more = current[0].find_parent("nav").select_one("#nav-more")
                self.assertEqual(more.has_attr("open"), current[0].find_parent("details") is more)

    def test_menu_heading_and_browser_tab_share_one_name(self):
        for lang in ("ja", "en"):
            self.client.set_cookie("jdl_language", lang, domain="127.0.0.1")
            entries = {a["href"]: a.get_text(strip=True) for a in self.page("/").select("nav a")}
            self.assertEqual(len(set(entries.values())), len(entries))
            for path, name in entries.items():
                if path in ("/", "/shutdown"):
                    continue
                with self.subTest(lang=lang, path=path):
                    page = self.page(path)
                    self.assertEqual(page.h1.get_text(strip=True), name)
                    self.assertEqual(page.title.get_text(), name + " · jazz-discography-lab")

    def test_every_page_names_itself_in_the_browser_tab(self):
        self.add_link()
        plain = "jazz-discography-lab"
        for path, args in (("/recordings/detail", self.ref), ("/media/edition/1", {}), ("/media/track/1", {}),
                           ("/sources/albums", {}), ("/sources/backups", {}), ("/dictionaries/modifiers", {})):
            with self.subTest(path=path):
                self.assertNotEqual(self.page(path, **args).title.get_text(), plain)
        recording = self.page("/recordings/detail", **self.ref)
        self.assertEqual(recording.title.get_text(), recording.h1.get_text(strip=True) + " · " + plain)
        self.assertNotEqual(self.page("/missing", status=404).title.get_text(), plain)

    def test_every_list_uses_the_same_parts(self):
        self.add_link()
        for lang in ("ja", "en"):
            self.client.set_cookie("jdl_language", lang, domain="127.0.0.1")
            for path in ("/sessions", "/recordings", "/personnel", "/media/gallery", "/media", "/reviews",
                         "/dictionaries/roles"):
                with self.subTest(lang=lang, path=path):
                    page = self.page(path, page=1)
                    form = page.select_one("form#list-form.search-form")
                    self.assertEqual(form.select_one("button[type=submit]").get_text(strip=True),
                                     translate(lang, "research.search"))
                    self.assertEqual(form.select_one(".search-actions .secondary-action").get_text(strip=True),
                                     translate(lang, "research.reset"))
                    self.assertFalse(form.select("select[name$=sort], select[name$=page_size], details details"))
                    if not path.startswith("/dictionaries"):
                        order = page.select(".results-heading .list-order select")
                        self.assertEqual(len(order), 3)
                        self.assertEqual({s["form"] for s in order}, {"list-form"})
            for path in ("/sources", "/sources/albums"):
                with self.subTest(lang=lang, path=path):
                    page = self.page(path)
                    for field in ("source-filter", "kind-filter", "state-filter", "source-reset"):
                        self.assertTrue(page.select_one(f".search-form #{field}"))
                    self.assertTrue(page.select_one(".results-heading #source-sort"))
                    self.assertTrue(page.select_one("#source-rows"))
                    self.assertEqual(len(page.select("#source-empty")), 1)

    def test_more_filters_open_only_while_in_use(self):
        source = self.ref["source_id"]
        cases = (("/recordings", {"title": "x"}, False), ("/recordings", {"match": "exact"}, True),
                 ("/recordings", {"source": source}, True), ("/sessions", {"review_required": "yes"}, True),
                 ("/reviews", {"q": "x", "reason": "syntax"}, False), ("/reviews", {"source": source}, True),
                 ("/reviews", {"disabled": "1"}, True), ("/media/gallery", {"q": "x"}, False),
                 ("/media/gallery", {"date": "1957"}, True), ("/media/gallery", {"section": "x"}, True))
        for path, args, opened in cases:
            with self.subTest(path=path, args=args):
                filters = self.page(path, **args).select("details.search-filters")
                self.assertEqual([f.has_attr("open") for f in filters], [opened])
                self.assertEqual(bool(filters[0].select("[name=source][checked]")), "source" in args)

    def test_release_order_and_page_size(self):
        self.repo.initialize()
        for title, artist, year in (("Bravo", "Zed", 1960), ("alpha", None, None), ("Charlie", "Ann", 1955)):
            self.repo.create_edition(title, artist=artist, release_year=year)
        titles = {"title": ["alpha", "Bravo", "Charlie"], "artist": ["Charlie", "Bravo", "alpha"],
                  "release_year": ["Charlie", "Bravo", "alpha"], "added": ["Bravo", "alpha", "Charlie"]}
        reverse = {"title": ["Charlie", "Bravo", "alpha"], "artist": ["Bravo", "Charlie", "alpha"],
                   "release_year": ["Bravo", "Charlie", "alpha"], "added": ["Charlie", "alpha", "Bravo"]}
        for path, prefix, selector in (("/media/gallery", "gallery_", ".media-gallery-card h3"),
                                       ("/media", "", ".media-editions strong")):
            for direction, expected in (("asc", titles), ("desc", reverse)):
                for sort in expected:
                    with self.subTest(path=path, sort=sort, direction=direction):
                        page = self.page(path, **{prefix + "sort": sort, prefix + "direction": direction})
                        self.assertEqual([e.get_text() for e in page.select(selector)], expected[sort])
            for key, value in (("sort", "invalid"), ("direction", "up"), ("page_size", "7"), ("page_size", "x")):
                self.page(path, 400, **{prefix + key: value})

    def test_page_links_and_return_links_keep_the_order(self):
        self.repo.initialize()
        for number in range(60):
            self.repo.create_edition(f"Release {number:02d}")
        for path, prefix, selector in (("/media/gallery", "gallery_", ".media-gallery-card"),
                                       ("/media", "", ".media-editions li a")):
            size = "48" if prefix else "50"
            args = {"q": "Release", prefix + "direction": "desc", prefix + "page_size": size}
            page = self.page(path, **args)
            self.assertEqual(len(page.select(selector)), int(size))
            following = BeautifulSoup(self.get(page.select_one("a[rel=next]")["href"]).data, "html.parser")
            entries = following.select(selector)
            self.assertEqual(len(entries), 60 - int(size))
            self.assertIn("Release 00", entries[-1].get_text())
            edition = BeautifulSoup(self.get(entries[0]["href"]).data, "html.parser")
            back = edition.select_one(".back-nav a")["href"]
            self.assertIn(prefix + "direction=desc", back)
            again = BeautifulSoup(self.get(back).data, "html.parser")
            self.assertEqual([e.get_text() for e in again.select(selector)], [e.get_text() for e in entries])

    def test_search_order_does_not_disturb_the_gallery(self):
        self.add_link()
        results = self.page("/recordings", sort="date", direction="desc", page_size=200)
        response = self.get(results.select_one(".media-search-action a")["href"])
        self.assertEqual(response.status_code, 200)
        gallery = BeautifulSoup(response.data, "html.parser")
        self.assertEqual(gallery.select_one("[name=gallery_sort] [selected]")["value"], "title")
        back = gallery.select_one('.search-actions a[href^="/search/recordings"]')["href"]
        self.assertIn("sort=date&direction=desc&page_size=200", back)
        self.assertNotIn("gallery", back)

    def test_addresses_from_earlier_versions_still_work(self):
        self.add_link()
        source = self.ref["source_id"]
        for path, args in (("/reviews", {"source": "", "reason": "", "q": "", "sort": "reason", "page_size": "50"}),
                           ("/reviews", {"source": source, "disabled": "0", "page": "1"}),
                           ("/media/gallery", {"q": "Synthetic", "gallery_page": "1"}),
                           ("/media/gallery", {"scope": "recordings", "sort": "date", "direction": "asc", "page": "2"}),
                           ("/media", {"q": "Synthetic", "page": "1"})):
            self.page(path, **args)
        self.page("/reviews", 400, source="unknown")
        self.page("/reviews", 400, direction="up")


class ReviewOrderTests(unittest.TestCase):
    def test_several_sources_and_direction(self):
        from test_search import RecordingBlockTests
        from jdl.search.queries import COLLECTIONS
        from jdl.search.review_queries import search_reviews
        from jdl.storage.metadata import set_enabled
        from jdl.web import create_app
        fixture = RecordingBlockTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        for collection in COLLECTIONS:
            fixture.data.setdefault(collection, [])
        fixture.table(3, 1, fixture.date(1), fixture.people(2, "A"), 2)
        fixture.data["personnel_segments"][0]["review_items"] = [
            dict(code="syntax", text_raw="x"), dict(code="alias_assignment", text_raw="y")]
        db = fixture.search_db()
        for number, name in enumerate("abc", 1):
            fixture.store_search_fixture(db, name, number)
        counts = {name: search_reviews(db, source_ids=[name])["total"] for name in "abc"}
        self.assertTrue(all(counts.values()))
        self.assertEqual(search_reviews(db, source_ids=["a", "c"])["total"], counts["a"] + counts["c"])
        for sort, key in (("reason", "code"), ("source", "source_name")):
            up = [r[key] for r in search_reviews(db, sort=sort)["rows"]]
            down = [r[key] for r in search_reviews(db, sort=sort, descending=True)["rows"]]
            self.assertGreater(len(set(up)), 1)
            self.assertEqual(down, up[::-1])
        rows = search_reviews(db, sort="original")["rows"]
        self.assertEqual(search_reviews(db, sort="original", descending=True)["rows"], rows[::-1])

        client = create_app(db).test_client()

        def page(address):
            response = client.get(address, base_url="http://127.0.0.1")
            self.assertEqual(response.status_code, 200, address)
            return BeautifulSoup(response.data, "html.parser")

        document = page("/reviews?source=a&source=c&direction=desc")
        self.assertEqual([i["value"] for i in document.select("[name=source][checked]")], ["a", "c"])
        self.assertEqual(len(document.select(".review-table tbody tr")), counts["a"] + counts["c"])
        link = document.select_one('tbody a[href*="/sessions/detail"]')["href"]
        self.assertEqual(page(link).select_one(".back-nav a")["href"], "/reviews?source=a&source=c&direction=desc")
        set_enabled(db, "a", 1, False)
        self.assertIn(translate("en", "research.disabled_source"), page("/reviews?source=a").main.get_text())
        self.assertEqual(len(page("/reviews?source=a&source=c").select(".review-table tbody tr")), counts["c"])


if __name__ == "__main__":
    unittest.main()
