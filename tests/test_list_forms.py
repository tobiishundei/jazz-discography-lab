"""One search layout for every list, and one menu entry for releases and media."""
from pathlib import Path
import re
import unittest

import test_media_gallery as gallery_tests

try:
    from bs4 import BeautifulSoup
    from jdl.web.i18n import translate
except ModuleNotFoundError as exc:
    if exc.name in ("flask", "werkzeug", "jinja2", "bs4", "markupsafe"):
        raise unittest.SkipTest("Web dependencies unavailable in verification runtime")
    raise


class ButtonStyleTests(unittest.TestCase):
    """One set of button styles: a kind and a size, the same names in every template."""
    WEB = Path(__file__).resolve().parents[1] / "jdl" / "web"

    def test_templates_use_only_the_shared_button_styles(self):
        kinds = {"button-primary", "button-danger", "button-delete", "button-text"}
        known = kinds | {"button", "button-small", "source-detail-toggle"}
        found = 0
        for path in sorted((self.WEB / "templates").glob("*.html")):
            text = re.sub(r"\{\{.*?\}\}|\{%.*?%\}", lambda m: "".join(" " + x for x in re.findall(r"button-[a-z]+", m[0])),
                          path.read_text(encoding="utf-8"), flags=re.S)
            for tag, attributes in re.findall(r"<(button|a)\b([^>]*)", text):
                match = re.search(r'class="([^"]*)"', attributes)
                names = set(match[1].split()) if match else set()
                if tag == "a" and not any(name.startswith("button") for name in names):
                    continue
                found += 1
                with self.subTest(template=path.name, names=names):
                    self.assertLessEqual(names, known)
                    self.assertLessEqual(len(names & kinds), 1)
                    if tag == "a":
                        self.assertEqual("button" in names, "button-text" not in names)
        self.assertGreater(found, 80)
        css = (self.WEB / "static" / "css" / "app.css").read_text(encoding="utf-8")
        for name in known - {"source-detail-toggle"}:
            self.assertRegex(css, rf"\.{name}(?![\w-])[^{{}}]*\{{")

    def test_only_a_final_deletion_is_filled_with_the_warning_colour(self):
        used = [p.name for p in (self.WEB / "templates").glob("*.html") if "button-delete" in p.read_text(encoding="utf-8")]
        self.assertEqual(sorted(used), ["album_delete.html", "delete_confirm.html", "media_edition_delete.html",
                                        "recording_note_delete.html"])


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

    def test_menu_shows_every_entry_under_its_heading(self):
        for lang in ("ja", "en"):
            self.client.set_cookie("jdl_language", lang, domain="127.0.0.1")
            nav = self.page("/").nav
            self.assertFalse(nav.select("details"))
            shown = [a["href"] if a.name == "a" else a.get_text(strip=True) for a in nav.select("a, .nav-heading")]
            self.assertEqual([entry for entry in shown if entry != "/shutdown"], [
                "/", "/guide",
                translate(lang, "nav.research"), "/recordings", "/sessions", "/personnel", "/albums",
                translate(lang, "nav.own_research"), "/recording-notes", "/media/gallery",
                translate(lang, "nav.prepare"), "/sources", "/reviews", "/dictionaries/roles"])

    def test_menu_marks_exactly_one_current_entry(self):
        self.add_link()
        for path, args, expected in (
                ("/", {}, "/"), ("/recordings", {}, "/recordings"), ("/search/sessions", {}, "/sessions"),
                ("/recordings/detail", self.ref, "/recordings"), ("/reviews", {}, "/reviews"),
                ("/media/gallery", {}, "/media/gallery"), ("/media", {}, "/media/gallery"), ("/media/carry-over", {}, "/media/gallery"),
                ("/media/edition/1", {}, "/media/gallery"), ("/media/track/1", {}, "/media/gallery"),
                ("/media/edition/1", {"origin": "library?q=S"}, "/media/gallery"),
                ("/media/track/1", {"origin": "gallery?q=S"}, "/media/gallery"),
                ("/albums", {}, "/albums"),
                ("/sources", {}, "/sources"), ("/sources/import", {}, "/sources"),
                ("/sources/albums", {}, "/sources"), ("/sources/backups", {}, "/sources"), ("/dictionaries/modifiers", {}, "/dictionaries/roles"),
                ("/guide", {}, "/guide")):
            with self.subTest(path=path, args=args):
                current = self.page(path, **args).select("nav [aria-current]")
                self.assertEqual([a["href"] for a in current], [expected])
                self.assertEqual(current[0]["aria-current"], "page" if path == expected else "location")

    def test_guide_shows_the_flows_without_changing_anything(self):
        def files():
            return {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        before = files()
        for lang in ("ja", "en"):
            self.client.set_cookie("jdl_language", lang, domain="127.0.0.1")
            self.assertEqual(self.page("/").select_one('main a[href="/guide"]').get_text(strip=True),
                             translate(lang, "home.guide_link"))
            page = self.page("/guide")
            flows = page.select("#guide-flows > details")
            self.assertEqual([len(flow.select("ol > li")) for flow in flows], [4, 4, 3, 4, 3, 4, 3])
            self.assertFalse(page.select("main details[open]"))  # Sources are registered.
            self.assertEqual(len(page.select("#guide-terms tbody tr")), 5)
            self.assertEqual(len(page.select("#guide-know > details")), 4)
            text = page.main.get_text(" ", strip=True)
            self.assertNotRegex(text, r"[{}<>]|(?<!-)\bguide\.[a-z]")
            for caption in ("import.title", "media.bulk_title", "note_compare.title", "management.full_backup"):
                self.assertIn(translate(lang, caption), text)
            links = {a["href"] for a in page.select("main a")}
            self.assertEqual(links, {"/sources", "/sources/import", "/sources/backups", "/recordings", "/personnel",
                                     "/albums", "/media/gallery", "/media", "/recording-notes", "/media/carry-over",
                                     "/reviews", "/dictionaries/roles"})
            for link in links:
                self.page(link)
        self.assertEqual(files(), before)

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
            for path in ("/sessions", "/recordings", "/personnel", "/media/gallery", "/recording-notes", "/reviews",
                         "/dictionaries/roles"):
                with self.subTest(lang=lang, path=path):
                    page = self.page(path, page=1)
                    form = page.select_one("form#list-form.search-form")
                    self.assertEqual(form.select_one("button[type=submit]").get_text(strip=True),
                                     translate(lang, "research.search"))
                    self.assertEqual(form.select_one(".search-actions .button-text").get_text(strip=True),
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
        path, prefix = "/media/gallery", "gallery_"
        for view, selector in (("", ".media-gallery-card h3"), ("list", ".media-editions strong")):
            for direction, expected in (("asc", titles), ("desc", reverse)):
                for sort in expected:
                    with self.subTest(view=view, sort=sort, direction=direction):
                        page = self.page(path, view=view, **{prefix + "sort": sort, prefix + "direction": direction})
                        self.assertEqual([e.get_text() for e in page.select(selector)], expected[sort])
            for key, value in (("sort", "invalid"), ("direction", "up"), ("page_size", "7"), ("page_size", "x")):
                self.page(path, 400, view=view, **{prefix + key: value})
        self.page(path, 400, view="unknown")

    def test_page_links_and_return_links_keep_the_order(self):
        self.repo.initialize()
        for number in range(60):
            self.repo.create_edition(f"Release {number:02d}")
        path, prefix, size = "/media/gallery", "gallery_", "48"
        for view, selector in (("", ".media-gallery-card"), ("list", ".media-editions li a")):
            args = {"q": "Release", "view": view, prefix + "direction": "desc", prefix + "page_size": size}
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

    def test_the_view_changes_nothing_but_the_layout(self):
        self.add_link()
        for number in range(30):
            self.repo.create_edition(f"Release {number:02d}")
        for lang in ("ja", "en"):
            self.client.set_cookie("jdl_language", lang, domain="127.0.0.1")
            covers = self.page("/media/gallery", q="release", gallery_sort="added", gallery_page=2)
            switch = covers.select(".view-switch a")
            self.assertEqual([a.get_text() for a in switch], [translate(lang, "media.view_" + v) for v in ("covers", "list")])
            self.assertEqual([a.get("aria-current") for a in switch], ["true", None])
            listed = BeautifulSoup(self.get(switch[1]["href"]).data, "html.parser")
            self.assertEqual([a.get_text() for a in listed.select(".media-editions strong")],
                             [h.get_text() for h in covers.select(".media-gallery-card h3")])
            self.assertEqual(len(listed.select(".media-editions strong")), 6)
            form = listed.select_one("#list-form")
            self.assertEqual(form.select_one("[name=view]")["value"], "list")
            self.assertEqual(form.select_one(".button-text")["href"], "/media/gallery?view=list")
            again = listed.select(".view-switch a")[0]["href"]
            self.assertNotIn("view=", again)
            self.assertIn("gallery_sort=added", again)
        # The numbers of matching recordings are shown in both views.
        for view in ("", "list"):
            page = self.page("/media/gallery", scope="recordings", view=view)
            self.assertEqual(len(page.select(".media-gallery-counts")), 1)
            self.assertEqual(len(page.select(".media-card-tags .media-tag")), 1)

    def test_both_tabs_belong_to_one_page(self):
        self.repo.initialize()
        self.repo.create_track("Loose track")
        for lang in ("ja", "en"):
            self.client.set_cookie("jdl_language", lang, domain="127.0.0.1")
            for path in ("/media/gallery", "/media"):
                page = self.page(path)
                self.assertEqual(page.h1.get_text(strip=True), translate(lang, "media.gallery"))
                tabs = page.select(".dictionary-tabs a")
                self.assertEqual([a["href"] for a in tabs], ["/media/gallery", "/media"])
                self.assertEqual([a["href"] for a in tabs if a.get("aria-current") == "page"], [path])
                self.assertEqual([c.get_text() for c in page.select(".dictionary-tabs .tab-count")], ["1"])
                self.assertIn(translate(lang, "media.gallery"), page.title.get_text())
        self.assertIn("Loose track", self.page("/media").select_one("details.media-unassigned[open]").get_text())

    def test_the_former_release_list_opens_in_its_new_place(self):
        for args, kept in (({"q": "x", "page": "3"}, {"q": "x"}), ({"page": "1"}, {}),
                           ({"sort": "artist", "direction": "desc", "page_size": "50"},
                            {"gallery_sort": "artist", "gallery_direction": "desc", "gallery_page_size": "48"}),
                           ({"sort": "unknown", "direction": "up", "page_size": "7"}, {})):
            with self.subTest(args=args):
                response = self.get("/media", query_string=args)
                self.assertEqual(response.status_code, 302)
                address, _, query = response.location.partition("?")
                self.assertEqual(address, "/media/gallery")
                self.assertEqual(dict(part.split("=") for part in query.split("&")), {"view": "list"} | kept)
                self.assertEqual(self.get(response.location).status_code, 200)
        self.assertFalse(self.repo.path.exists())

    def test_removing_an_entry_returns_to_where_it_was_listed(self):
        self.repo.initialize()
        edition = self.repo.create_edition("Release")
        inside, loose = self.repo.create_track("A", edition_id=edition), self.repo.create_track("B")
        def remove(action, **data):
            response = self.post("/media/action", action=action, confirm="1", **data)
            self.assertEqual(response.status_code, 303)
            return response.location
        self.assertEqual(remove("delete_track", track_id=str(inside)), f"/media/edition/{edition}")
        self.assertEqual(remove("delete_track", track_id=str(loose)), "/media")
        def remove_edition(key, **data):
            path = f"/media/edition/{key}/delete"
            fingerprint = self.page(path).select_one("[name=fingerprint]")["value"]
            response = self.post(path, confirm="1", fingerprint=fingerprint, **data)
            self.assertEqual(response.status_code, 303)
            return response.location
        self.assertEqual(remove_edition(edition, origin="gallery?q=Rel&view=list&gallery_page=2"),
                         "/media/gallery?q=Rel&view=list&gallery_page=2")
        self.page("/media/gallery", q="Rel", view="list", gallery_page=2)  # The page is gone; the nearest one is shown.
        self.assertEqual(remove_edition(self.repo.create_edition("Other")), "/media/gallery")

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
                           ("/media/gallery", {"scope": "recordings", "sort": "date", "direction": "asc", "page": "2"})):
            self.page(path, **args)
        self.page("/reviews", 400, source="unknown")
        self.page("/reviews", 400, direction="up")


class ReviewOrderTests(unittest.TestCase):
    def test_a_dictionary_entry_makes_an_unread_instrument_readable(self):
        """What the pages promise: unknown words are listed, lead to the dictionaries, and are read once registered."""
        import dataclasses
        import json
        from unittest import mock
        from jdl.personnel import role_dictionary
        from jdl.search.review_queries import segment_reviews
        from jdl.web.review_views import FIXABLE
        from test_album_library import SESSIONS, session_document
        load = role_dictionary.load_role_dictionary

        def with_kazoo(**options):
            found = load(**options)
            return dataclasses.replace(found, roles=dict(found.roles, kazoo=dict(role="kazoo", category="woodwind")))

        def codes(raw):
            segments = json.loads(session_document.__wrapped__(raw))["personnel_segments"]
            return {item["code"] for segment in segments for item in segment_reviews(segment)}
        for text, expected in ((b"kazoo", {"other"}), (b"kazoo #1", {"other", "unknown_role"})):
            raw = SESSIONS.replace(b"trumpet", text, 1)
            self.assertEqual(codes(raw), expected)
            self.assertLessEqual(expected, set(FIXABLE))
            with mock.patch.object(role_dictionary, "load_role_dictionary", with_kazoo):
                self.assertEqual(codes(raw), set())

    def test_analysis_check_and_dictionaries_explain_themselves(self):
        from test_search import RecordingBlockTests
        from jdl.search.queries import COLLECTIONS
        from jdl.search.review_queries import CODES
        from jdl.web import create_app
        fixture = RecordingBlockTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        for collection in COLLECTIONS:
            fixture.data.setdefault(collection, [])
        fixture.table(3, 1, fixture.date(1), fixture.people(2, "A"), 2)
        fixture.data["personnel_segments"][0]["review_items"] = [
            dict(code="syntax", text_raw="x"), dict(code="other", text_raw="y")]
        db = fixture.search_db()
        fixture.store_search_fixture(db)
        app = create_app(db)
        app.testing = True
        client = app.test_client()
        for lang in ("ja", "en"):
            client.set_cookie("jdl_language", lang, domain="127.0.0.1")

            def page(path):
                return BeautifulSoup(client.get(path, base_url="http://127.0.0.1").data, "html.parser").main
            found = page("/reviews")
            self.assertEqual(len(found.select("#review-use > ol > li")), 3)
            meanings = [[cell.get_text() for cell in row.select("td")] for row in found.select("#review-use tbody tr")]
            self.assertEqual([row[:2] for row in meanings],
                             [[translate(lang, "review." + code), translate(lang, "review.meaning_" + code)] for code in CODES])
            links = {row.select("td")[1].contents[0].strip(): [a["href"].split("?")[0] for a in row.select("a")]
                     for row in found.select(".review-table tbody tr")}
            offered = ["/dictionaries/roles", "/dictionaries/modifiers", "/dictionaries/modifiers/person"]
            self.assertEqual(links[translate(lang, "review.other")][-3:], offered)
            self.assertFalse(set(links[translate(lang, "review.syntax")]) & set(offered))
            for path in offered:
                notice = page(path).select_one(".dictionary-notice")
                self.assertEqual(len(notice.select("ol > li")), 4)
                self.assertFalse(notice.select("details"))
                self.assertEqual([a["href"] for a in notice.select("a")], ["/reviews", "/sources"])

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
