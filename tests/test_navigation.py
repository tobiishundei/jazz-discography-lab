"""Return links, optional table columns, note links and page order."""
from pathlib import Path
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import test_media_gallery as gallery_tests

try:
    from bs4 import BeautifulSoup
    from jdl.web.i18n import translate
    from jdl.web.navigation import MAX_ORIGIN, note_links
except ModuleNotFoundError as exc:
    if exc.name in ("flask", "werkzeug", "jinja2", "bs4", "markupsafe"):
        raise unittest.SkipTest("Web dependencies unavailable in verification runtime")
    raise


def query(address):
    return parse_qs(urlsplit(address).query)


class ReturnLinkTests(unittest.TestCase):
    BASE = gallery_tests.MediaWebTests.BASE
    setUp = gallery_tests.MediaWebTests.setUp
    get = gallery_tests.MediaWebTests.get
    post = gallery_tests.MediaWebTests.post
    add_link = gallery_tests.MediaWebTests.add_link

    def page(self, path, status=200, **kw):
        response = self.get(path, **kw)
        self.assertEqual(response.status_code, status, path)
        return BeautifulSoup(response.data, "html.parser")

    def back(self, page):
        return page.select_one(".back-nav a")

    def test_every_page_shows_the_application_icon(self):
        for path in ("/", "/sources", "/media"):
            icon = self.page(path).select_one('link[rel="icon"]')
            self.assertEqual((icon["href"], icon["type"]), ("/static/icon.svg", "image/svg+xml"), path)
        response = self.get("/static/icon.svg")
        self.addCleanup(response.close)
        self.assertEqual((response.status_code, response.mimetype), (200, "image/svg+xml"))
        launcher = Path(__file__).resolve().parents[1] / "launcher/jazz-discography-lab.svg"
        self.assertEqual(response.data, launcher.read_bytes())  # The same picture as in the application list.

    def test_conditions_survive_a_chain_of_detail_pages(self):
        for lang in ("ja", "en"):
            self.client.set_cookie("jdl_language", lang, domain="127.0.0.1")
            conditions = dict(sort="title", direction="desc", page="1", page_size="25",
                              source=self.ref["source_id"], title="")
            results = self.page("/search/recordings", query_string=conditions)
            recording = self.page(results.select_one("tbody a")["href"])
            session = self.page(recording.select_one('.session-heading a[href*="/sessions/detail"]')["href"])
            for page in (recording, session):
                link = self.back(page)
                self.assertEqual(link.get_text(), "← " + translate(lang, "media.back_search"))
                self.assertEqual(urlsplit(link["href"]).path, "/search/recordings")
                self.assertEqual(query(link["href"]), {k: [v] for k, v in conditions.items() if v})
            self.assertTrue(self.page(self.back(recording)["href"]).select("tbody a"))

    def test_search_without_conditions_returns_to_its_results(self):
        results = self.page("/recordings", query_string={"title": ""})
        link = self.back(self.page(results.select_one("tbody a")["href"]))
        self.assertTrue(self.page(link["href"]).select("tbody a"))

    def test_direct_and_rejected_origins_fall_back(self):
        for origin in (None, "https://example.invalid/", "//example.invalid?q=1", "recordings",
                       "unknown?title=a", "?title=a", "recordings?title=" + "a" * MAX_ORIGIN,
                       ["recordings?title=a", "recordings?title=b"]):
            with self.subTest(origin=str(origin)[:40]):
                page = self.page("/recordings/detail", query_string=self.ref | ({"origin": origin} if origin else {}))
                self.assertEqual(self.back(page)["href"], "/recordings")
                self.assertNotIn("origin=", str(page.main))
        page = self.page("/recordings/detail", query_string=self.ref | {
            "origin": "recordings?title=a&next=https://example.invalid&record_id=x"})
        self.assertEqual(self.back(page)["href"], "/search/recordings?title=a")
        self.assertNotIn("example.invalid", str(page.main))

    def test_gallery_edition_track_and_recording(self):
        self.add_link()
        gallery = self.page("/media/gallery", query_string={"q": "Synthetic", "gallery_page": "1"})
        edition = self.page(gallery.select_one(".media-gallery-card")["href"])
        track = self.page(edition.select_one(".media-compact-title a")["href"])
        recording = self.page(track.select_one(".media-recording-link")["href"])
        for page in (edition, track, recording):
            self.assertEqual(self.back(page)["href"], "/media/gallery?q=Synthetic&gallery_page=1")
        # Without an origin each page still offers a way back.
        self.assertEqual(self.back(self.page("/media/edition/1"))["href"], "/media/gallery")
        self.assertEqual(self.back(self.page("/media/track/1"))["href"], "/media/gallery")
        loose = self.repo.create_track("Loose")
        self.assertEqual(self.back(self.page(f"/media/track/{loose}"))["href"], "/media")

    def test_registration_editing_and_playback_keep_the_origin(self):
        origin = "recordings?title=a&page=2"
        form = self.page("/recordings/detail", query_string=self.ref | {"origin": origin}).select_one(
            '#register-source form')
        self.assertEqual(form.select_one("[name=origin]")["value"], origin)
        response = self.post("/media/link", mode="new", title="Track", kind="external_url",
                             locator="https://example.invalid", confirmation="confirmed", origin=origin, **self.ref)
        self.assertEqual(response.status_code, 303)
        self.assertEqual(query(response.location)["origin"], [origin])
        page = self.page(response.location)
        fields = {i["name"]: i["value"] for i in page.select(".media-quick-actions .media-open input")}
        self.assertEqual(fields["origin"], origin)
        fields.pop("csrf")
        with patch("jdl.web.media_views.launch_source"):
            response = self.post("/media/open", **fields)
            self.assertEqual(query(response.location)["origin"], [origin])
            fields.pop("link_id")
            response = self.post("/media/open", **(fields | {"back": "library", "origin": "library?q=x&page=2"}))
            self.assertEqual(response.location, "/media")
            response = self.post("/media/open", **(fields | {"origin": "https://example.invalid/"}))
            self.assertEqual(response.location, "/media/track/1")
        response = self.post("/media/action", action="update_track", track_id="1", title="Renamed", origin=origin)
        self.assertEqual(query(response.location)["origin"], [origin])

    def test_edition_note_address_is_short_and_unchanged_in_storage(self):
        address = "https://www.example.invalid/a/very/long/path/that/keeps/going/release-12345"
        self.add_link()
        self.repo.update_edition(1, title="E", notes="See " + address)
        note = self.page("/media/edition/1").select_one("p.media-notes a")
        self.assertEqual((note["href"], note["title"]), (address, address))
        self.assertEqual(note.get_text(), "example.invalid/…elease-12345")
        self.assertEqual(self.repo.list_editions()[0]["notes"], "See " + address)

    def test_entry_examples_are_hints_and_never_values(self):
        self.add_link()
        mid = self.repo.create_media(1, "external_url", "https://example.invalid")
        for lang in ("ja", "en"):
            self.client.set_cookie("jdl_language", lang, domain="127.0.0.1")
            for path, args in (("/media/edition/1", {}), ("/media/track/1", {}), ("/recordings/detail", self.ref)):
                page = self.page(path, query_string=args)
                discs = page.select("[name=disc_number]")
                self.assertTrue(discs, path)
                for disc in discs:
                    self.assertEqual(disc["placeholder"], translate(lang, "media.example_disc_number"))
                    self.assertEqual(disc["value"], "")
                    self.assertEqual(disc.parent.get_text(strip=True), translate(lang, "media.disc_number"))
            track = self.page("/media/track/1")
            saved = track.select_one(f'[name=media_id][value="{mid}"] ~ .media-source-grid [name=locator]')
            self.assertEqual(saved["value"], "https://example.invalid")
            self.assertEqual(saved["placeholder"], translate(lang, "media.example_locator_external_url"))
            for select in track.select("select[name=kind]"):
                for option in select.select("option"):
                    self.assertEqual(option["data-example"],
                                     translate(lang, "media.example_locator_" + option["value"]))
            edition = self.page("/media/edition/1")
            for name in ("label", "catalog_number", "medium", "release_year"):
                self.assertEqual(edition.select_one(f"[name={name}]")["placeholder"],
                                 translate(lang, "media.example_" + name))
            self.assertFalse(edition.select_one("[name=title]").has_attr("placeholder"))

    def test_source_management_has_one_purpose_per_page(self):
        tabs = ["/sources", "/sources/albums", "/sources/backups"]
        for lang in ("ja", "en"):
            self.client.set_cookie("jdl_language", lang, domain="127.0.0.1")
            for path in tabs:
                with self.subTest(lang=lang, path=path):
                    page = self.page(path)
                    links = page.select(".dictionary-tabs a")
                    self.assertEqual([a["href"] for a in links], tabs)
                    self.assertEqual([a["href"] for a in links if a.get("aria-current") == "page"], [path])
                    # One filled button names the main action of the page.
                    self.assertEqual(len(page.select("main .media-primary-link, main .media-primary, main .session-submit")), 1)
                    self.assertFalse(page.select("#source-import, main details details[open]"))
            page = self.page("/sources")
            self.assertTrue(page.select_one("#source-rows"))
            self.assertEqual([a["href"] for a in page.select(".media-quick-actions a")], ["/sources/import"])
            self.assertEqual([a["href"] for a in self.page("/sources/albums").select(".media-quick-actions a")],
                             ["/sources/import"])
            backups = self.page("/sources/backups")
            self.assertEqual({f["action"] for f in backups.select("main form")}, {"/sources/backup/all", "/sources/backup"})
            self.assertTrue(backups.select_one("#copy-backup-path"))

    def test_media_backups_are_kept_with_the_others(self):
        self.assertFalse(self.page("/sources/backups").select("#media-backup"))  # Nothing to back up yet.
        self.repo.initialize()
        response = self.post("/media/action", action="create_backup")
        self.assertEqual((response.status_code, response.location), (303, "/sources/backups#media-backup"))
        directory = self.repo.path.parent / "backups"
        saved, = directory.glob("media-manual-*.zip")
        (directory / "media-before-carry-over-x.zip").write_bytes(b"x")
        (directory / "media-link.zip").symlink_to(saved)
        for lang in ("ja", "en"):
            self.client.set_cookie("jdl_language", lang, domain="127.0.0.1")
            section = self.page("/sources/backups").select_one("#media-backup")
            rows = {r.td.get_text(): r.select("td")[2].get_text() for r in section.select("tbody tr")}
            self.assertEqual(rows, {saved.name: translate(lang, "management.manual"),
                                    "media-before-carry-over-x.zip": translate(lang, "management.before_carry_over")})
            self.assertEqual(section.form["action"], "/media/action")
            self.assertFalse(self.page("/media").select("[value=create_backup]"))

    def test_reanalysis_opens_the_form_for_that_source(self):
        source = self.ref["source_id"]
        link = next(a["href"] for a in self.page("/sources").select(".source-detail-panel a") if "/sources/import" in a["href"])
        self.assertEqual(link, "/sources/import?source=" + source)
        page = self.page("/sources/import?source=" + source)
        self.assertEqual([r["value"] for r in page.select("[name=target]")], [source])
        self.assertIn(translate(page.html["lang"], "import.target_session", name=self.page("/sources").select_one("#source-rows td").get_text()),
                      page.get_text())
        self.assertEqual(page.select_one(".back-nav a")["href"], "/sources")
        page = self.page("/sources/import")
        self.assertFalse(page.select("[name=target], .source-flow-panel[open]"))
        self.assertEqual(self.client.get("/sources/import?source=unknown", base_url=self.BASE).status_code, 404)


class BlockFixtureTests(unittest.TestCase):
    def test_person_tabs_and_research_notes_return(self):
        from test_search import RecordingBlockTests
        from jdl.search.queries import COLLECTIONS
        from jdl.web import create_app
        fixture = RecordingBlockTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        for collection in COLLECTIONS:
            fixture.data.setdefault(collection, [])
        fixture.table(3, 1, fixture.date(1), fixture.people(2, "A"), 2)
        fixture.data["personnel_segments"][0]["review_items"] = [dict(code="syntax", text_raw="x")]
        db = fixture.search_db()
        fixture.store_search_fixture(db, "a", 1)
        client = create_app(db).test_client()

        def page(address):
            response = client.get(address, base_url="http://127.0.0.1")
            self.assertEqual(response.status_code, 200, address)
            return BeautifulSoup(response.data, "html.parser")

        def back(document):
            return document.select_one(".back-nav a")["href"]

        session = page(page("/sessions?title=Birdland&page_size=25").select_one("tbody a")["href"])
        person = page(session.select_one('.personnel-table a[href*="/personnel/detail"]')["href"])
        tabs = person.select(".research-tabs a")
        self.assertEqual(len(tabs), 4)
        for document in [session, person, *(page(tab["href"]) for tab in tabs)]:
            self.assertEqual(back(document), "/search/sessions?title=Birdland&page_size=25")
        for tab in tabs:
            self.assertEqual(tab.select_one(".tab-count").get_text(),
                             str(len(page(tab["href"]).select(".research-section tbody tr"))))
        self.assertIn(translate("en", "research.identity_note"), person.main.get_text())
        notes = page("/reviews?disabled=1&sort=reason")
        link = notes.select_one('tbody a[href*="/sessions/detail"]')
        self.assertEqual(back(page(link["href"])), "/reviews?disabled=1&sort=reason")

    def test_columns_are_left_out_only_when_every_row_is_empty(self):
        from test_search import RecordingBlockTests
        from jdl.search.queries import COLLECTIONS
        from jdl.web import create_app
        for numbers, matrices in (((None, None), ("", "")), ((1, None), ("", "")),
                                  ((None, None), ("", "M-2")), ((1, 2), ("M-1", "M-2"))):
            with self.subTest(numbers=numbers, matrices=matrices):
                fixture = RecordingBlockTests()
                fixture.setUp()
                self.addCleanup(fixture.doCleanups)
                for collection in COLLECTIONS:
                    fixture.data.setdefault(collection, [])
                fixture.table(3, 1, fixture.date(1), fixture.people(2, "A"), 2)
                for row, number, matrix in zip(fixture.data["recordings"], numbers, matrices):
                    row.update(explicit_number=number, matrix_raw=matrix)
                db = fixture.search_db()
                fixture.store_search_fixture(db, "a", 1)
                client = create_app(db).test_client()
                for path, record in (("/sessions/detail", "s"), ("/recordings/detail", "s-t1-r1")):
                    response = client.get(path, base_url="http://127.0.0.1",
                                          query_string=dict(record_id=record, source_id="a", artifact=1))
                    self.assertEqual(response.status_code, 200)
                    page = BeautifulSoup(response.data, "html.parser")
                    rows = page.select(".recording-list tbody tr")
                    self.assertEqual(len(rows), 2)
                    self.assertEqual([c.get_text(strip=True) for c in page.select("td.number-col")],
                                     [str(n) if n else "—" for n in numbers] if any(numbers) else [])
                    self.assertEqual([c.get_text(strip=True) for c in page.select("td.matrix-col")],
                                     [m or "—" for m in matrices] if any(matrices) else [])
                    widths = {len(r.find_all(["th", "td"])) for r in page.select(".recording-list tr")}
                    self.assertEqual(len(widths), 1)
                    folded = page.select("details.source-technical")
                    self.assertEqual(len(folded), 1)
                    text = folded[0].get_text(" ", strip=True)
                    for key in ("research.related", "research.source_dataset", "research.structured"):
                        self.assertIn(translate("en", key), text)


class NoteLinkTests(unittest.TestCase):
    def test_note_links(self):
        self.assertEqual(note_links(None), "")
        self.assertEqual(note_links("<b>javascript:alert(1) & x"), "&lt;b&gt;javascript:alert(1) &amp; x")
        for text, address, rest in (
                ("（https://example.invalid/a）を参照", "https://example.invalid/a", "）を参照"),
                ("(https://example.invalid/a).", "https://example.invalid/a", ")."),
                ("https://example.invalid/a_(b), c", "https://example.invalid/a_(b)", ", c")):
            page = BeautifulSoup(str(note_links(text)), "html.parser")
            self.assertEqual(page.a["href"], address)
            self.assertEqual(page.a["rel"], ["noopener", "noreferrer"])
            self.assertEqual(page.a.next_sibling, rest)
        self.assertEqual(note_links("http://"), "http://")
        self.assertNotIn('"onclick', str(note_links('https://example.invalid/"onclick="x')).replace("&#34;", ""))


if __name__ == "__main__":
    unittest.main()
