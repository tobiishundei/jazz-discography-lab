"""Saved pages of one artist or label imported together. All data is invented."""
from io import BytesIO
from pathlib import Path
import re
import unittest
from unittest import mock

import test_media_gallery  # noqa: F401  (skips without the web dependencies)
from bs4 import BeautifulSoup
from test_album_library import LibraryCase
from test_album_research import SAMPLE, SESSIONS
from common_json.generation import generate_document
from common_json.serialization import canonical
from common_json.source_config import SourceConfig
from jdl.album_research.saved_pages import address, check_session_index, subject_type
from jdl.album_research.database import AlbumLibraryError
from jdl.album_research.library import AlbumLibrary
from jdl.storage import list_documents, list_sources
from jdl.storage.models import ImportResult
from jdl.web import import_views as views
from jdl.web.i18n import CATALOGS, translate

PATHS = {"discography": "discography/", "session_index": "discography/session-index/",
         "catalog": "catalog/", "album_index": "catalog/album-index/"}


def saved(kind, body, artist="alan-example/"):
    return f'<link rel="canonical" href="https://www.example.test/{artist}{PATHS[kind]}">'.encode() + body


def index(container, *items, section="1960"):
    return (f'<title>Sample</title><div id="{container}"><h2>{section}</h2><ul>' + "".join(
        f'<li><a href="../#{a}" name="{a}">{title}</a> &nbsp; {rest}</li>' for a, title, rest in items)
        + "</ul></div>").encode()


SESSION_INDEX = index("session-data", ("600105", "Alan Example 4", "NYC, Jan. 5, 1960"),
                      ("600300", "Alan Example 4", "same location, Mar., 1960"))
ALBUM_INDEX = index("record-data", ("first", "Imaginary Album", "<i>Blue Note BLP 9001 &nbsp; 1961</i>"),
                    ("second", "Imaginary Anthology", "<i>Nowhere (J) NW 7</i>"))
BODIES = {"discography": SESSIONS, "session_index": SESSION_INDEX, "catalog": SAMPLE, "album_index": ALBUM_INDEX}
PAGES = {kind: saved(kind, body) for kind, body in BODIES.items()}


class SourceImportTests(LibraryCase):
    def send(self, *pages, names=None, **changes):
        chosen = {kind: changes.get(kind, PAGES[kind]) for kind in pages or PAGES}
        files = [(BytesIO(raw), (names or {}).get(kind, f"{number}.html"))
                 for number, (kind, raw) in enumerate(reversed(chosen.items()))]
        return self.client.post("/sources/import", data=dict(csrf="fixture-token", pages=files), base_url=self.BASE)

    def review(self):
        response = self.client.get("/sources/import/review", base_url=self.BASE)
        self.assertEqual(response.status_code, 200)
        return BeautifulSoup(response.data, "html.parser")

    def analyze(self, *pages, **changes):
        response = self.send(*pages, **changes)
        self.assertEqual((response.status_code, response.location), (303, "/sources/import/review"), response.get_data(True)[-1500:])
        return self.review()

    def confirm(self, page=None, **data):
        token = (page or self.review()).select_one("[name=token]")["value"]
        return self.client.post("/sources/register", base_url=self.BASE,
                                data=dict(csrf="fixture-token", token=token) | data)

    def entry(self):
        return self.client.application.extensions["jdl_imports"].get("fixture-token")

    def states(self):
        return tuple(self.entry()[name] and self.entry()[name]["state"] for name in ("sessions", "albums"))

    def session_rows(self):
        return {r["name"]: r for r in list_sources(self.paths.database_path)}

    def assert_untouched(self):
        self.assertEqual(self.paths.database_path.read_bytes(), self.original)
        self.assertFalse(self.store.exists())

    def test_four_pages_are_reviewed_and_registered_together(self):
        page = self.analyze()
        self.assert_untouched()
        text = page.get_text()
        for key in ("import.session_index_complete", "album.index_complete"):
            self.assertIn(translate("en", key), text)
        self.assertEqual(len(page.select("main .button-primary")), 1)
        self.assertEqual(self.confirm(page).status_code, 303)
        self.assertEqual(self.states(), ("created", "created"))
        self.assertFalse(self.review().select("[name=token]"))
        row = self.session_rows()["Sample Discography"]
        added = next(r for r in list_sources(self.paths.database_path) if r["source_document_key"] == "sample-discography")
        self.assertEqual(added["source_url"], "https://www.example.test/alan-example/discography/")
        self.assertTrue(row)
        source, = self.store.sources()
        self.assertEqual((source["name"], source["artist_name"], source["source_url"]),
                         ("Sample Catalog", "Sample", "https://www.example.test/alan-example/catalog/"))
        self.assertEqual([c["source_document_id"] for c in source["active"]["checks"]], [added["source_document_id"]])
        self.assertGreater(source["active"]["checks"][0]["links"], 0)
        self.assertEqual((source["active"]["session_index"]["count"], source["active"]["album_index"]["count"]), (2, 2))
        self.assertFalse((self.root / "html/archive").exists())

    def test_every_page_renders_in_both_languages(self):
        for lang in ("ja", "en"):
            self.client.set_cookie("jdl_language", lang, domain="127.0.0.1")
            form = BeautifulSoup(self.get("/sources/import").data, "html.parser")
            self.assertEqual([r["data-page"] for r in form.select("tr[data-page]")],
                             ["discography-data", "session-data", "catalog-data", "record-data"])
            self.assertTrue(form.select_one("#import-pages[multiple]"))
            page = self.analyze()
            self.assertIn(translate(lang, "import.register"), page.get_text())
            self.confirm(page)
            self.assertIn(translate(lang, "import.finished"), self.review().get_text())
            detail = BeautifulSoup(self.get("/sources/albums").data, "html.parser").select_one(".source-detail-panel")
            self.assertIn(translate(lang, "import.session_index_complete"), detail.get_text())
            self.assertIn(translate(lang, "album.index_complete"), detail.get_text())

    def test_the_same_pages_again_add_nothing_even_under_other_names(self):
        self.confirm(self.analyze())
        core, albums = self.paths.database_path.read_bytes(), self.state()
        page = self.analyze(names={kind: f"renamed {kind}.html" for kind in PAGES})
        self.assertNotIn(translate("en", "import.checked_in_use"), page.get_text())
        self.assertIn("Sample Catalog", page.select_one("#import-albums").get_text())
        self.confirm(page)
        self.assertEqual(self.states(), ("unchanged", "unchanged"))
        self.assertEqual(self.paths.database_path.read_bytes(), core)
        self.assertEqual(self.state(), albums)

    def test_a_changed_page_is_added_without_replacing_the_one_in_use(self):
        self.confirm(self.analyze())
        source = next(r["source_document_id"] for r in list_sources(self.paths.database_path)
                      if r["source_document_key"] == "sample-discography")
        changed = PAGES["discography"].replace(b"Fifth Tune", b"Sixth Tune")
        page = self.analyze(discography=changed)
        self.assertIn(translate("en", "import.checked_in_use"), page.get_text())
        self.confirm(page)
        self.assertEqual(self.states(), ("added", "unchanged"))
        self.assertIn(translate("en", "management.registration_inactive"), self.review().select_one("#import-sessions").get_text())
        self.assertEqual([d["active"] for d in list_documents(self.paths.database_path, source)], [1, 0])

    def test_missing_pages_only_skip_their_checks(self):
        page = self.analyze("catalog")
        self.assertIn(translate("en", "import.not_checked"), page.get_text())
        self.assertIn(translate("en", "import.no_discography"), page.get_text())
        self.confirm(page)
        self.assertEqual(self.states(), (None, "created"))
        active = self.store.sources()[0]["active"]
        self.assertEqual((active["checks"], active["session_index"], active["album_index"]), ([], None, None))
        page = self.analyze("discography", "session_index")
        self.assertIn(translate("en", "import.session_index_complete"), page.get_text())
        self.assertIn(translate("en", "import.no_catalog"), page.get_text())
        self.confirm(page)
        self.assertEqual(self.states(), ("created", None))
        self.analyze("catalog", "album_index")  # Now the registered sessions of this artist are used.
        self.assertEqual(self.entry()["check"]["name"], "Sample Discography")

    def test_pages_that_do_not_belong_together_are_refused(self):
        plain = {"catalog": SAMPLE}
        cases = [
            ("page_unknown", dict(catalog=b"<p>Something else</p>")), ("page_unknown", dict(catalog=b"\xff\xfe")),
            ("page_address", plain),
            ("page_address", dict(catalog=saved("album_index", SAMPLE))),
            ("page_address", dict(catalog=PAGES["catalog"].replace(b"https:", b"ftp:"))),
            ("page_repeated", dict(album_index=PAGES["catalog"])),
            ("owner_differs", dict(catalog=saved("catalog", SAMPLE, "other-example/")))]
        for code, changes in cases:
            with self.subTest(code=code, changes=list(changes)):
                response = self.send(**changes)
                self.assertEqual(response.status_code, 400)
                alert = BeautifulSoup(response.data, "html.parser").select_one("[role=alert]").get_text()
                self.assertIn(translate("en", "import.error." + code), alert)
                self.assertIn(".html", alert)
        for pages in (("session_index",), ("session_index", "album_index")):
            self.assertIn(translate("en", "import.error.pages_required"), self.send(*pages).get_data(True))
        self.assertIn(translate("en", "import.error.file_invalid"),
                      self.send("catalog", names={"catalog": "page.txt"}).get_data(True))
        many = dict(csrf="fixture-token", pages=[(BytesIO(SAMPLE), f"{n}.html") for n in range(5)])
        self.assertIn(translate("en", "import.error.too_many"),
                      self.client.post("/sources/import", data=many, base_url=self.BASE).get_data(True))
        self.assertIsNone(self.entry())
        self.assert_untouched()

    def test_index_differences_are_shown_and_do_not_stop_registration(self):
        other = index("session-data", ("600300", "Alan Example 4", ""), ("610000", "Lost Session", ""), section="1961")
        page = self.analyze(session_index=saved("session_index", other))
        text = page.select_one("#import-sessions").get_text()
        for expected in ("Lost Session", "610000", "600105", "1961", translate("en", "import.only_page")):
            self.assertIn(expected, text)
        self.confirm(page)
        self.assertEqual(self.states(), ("created", "created"))
        self.assertEqual(len(self.store.sources()[0]["active"]["session_index"]["only_index"]), 1)

    def test_shortened_names_are_not_reported_but_order_is(self):
        same = check_session_index(SESSIONS, SESSION_INDEX)
        self.assertEqual((same["only_page"], same["only_index"], same["section_differs"], same["same_order"]),
                         ([], [], [], True))
        turned = index("session-data", ("600300", "B", ""), ("600105", "A", ""))
        self.assertFalse(check_session_index(SESSIONS, turned)["same_order"])

    def test_albums_that_fail_are_tried_again_alone(self):
        page = self.analyze()
        with mock.patch.object(AlbumLibrary, "register", side_effect=AlbumLibraryError("fixture", "failed")):
            self.confirm(page)
        self.assertEqual(self.states(), ("created", "failed"))
        review = self.review()
        self.assertIn(translate("en", "import.part_failed"), review.get_text())
        self.assertIn(translate("en", "album.library_error.failed"), review.select_one("#import-albums").get_text())
        core = self.paths.database_path.read_bytes()
        with mock.patch.object(views, "import_document", side_effect=AssertionError("registered twice")):
            self.confirm(review)
        self.assertEqual(self.states(), ("created", "created"))
        self.assertEqual(self.paths.database_path.read_bytes(), core)
        self.assertGreater(self.store.sources()[0]["active"]["checks"][0]["links"], 0)

    def test_albums_wait_for_sessions_that_fail(self):
        page = self.analyze()
        with mock.patch.object(views, "import_document", return_value=ImportResult("failed_storage", "x")):
            self.confirm(page)
        self.assertEqual(self.states(), ("failed", "pending"))
        self.assert_untouched()
        self.assertIn(translate("en", "import.waiting", name="Sample Catalog"), self.review().get_text())
        self.confirm()
        self.assertEqual(self.states(), ("created", "created"))

    def test_originals_are_kept_only_on_request_and_before_registration(self):
        page = self.analyze()
        self.assertEqual(self.confirm(page, preserve_original="1").status_code, 409)  # No html folder yet.
        self.assertEqual(self.states(), ("pending", "pending"))
        self.assert_untouched()
        (self.root / "html").mkdir()
        self.assertEqual(self.confirm(preserve_original="1").status_code, 303)
        self.assertEqual({p.read_bytes() for p in (self.root / "html/archive").glob("*.html")}, set(PAGES.values()))

    def test_several_sources_of_one_page_are_chosen_before_the_analysis(self):
        for name in ("One", "Two"):
            self.register(name=name, artist="Other", url="http://example.test/alan-example/catalog", check=False)
        with mock.patch.object(views, "analyze_page", side_effect=AssertionError("analyzed too early")):
            page = self.analyze()
        form = page.select_one("#choose-target form")
        self.assertEqual([o.get_text() for o in form.select("select[name=album_target] option")][1:], ["One", "Two"])
        self.assertFalse(form.select("select[name=target]") + page.select("#register"))
        self.assertEqual(self.client.get("/albums/preview", base_url=self.BASE).status_code, 303)
        token = form.select_one("[name=token]")["value"]
        self.assertEqual(self.confirm(page).status_code, 409)  # Nothing was analyzed yet.
        send = lambda **data: self.client.post("/sources/import", base_url=self.BASE, data=dict(csrf="fixture-token") | data)
        self.assertEqual(send(token="other", album_target="2").status_code, 409)
        self.assertIn(translate("en", "import.error.target_missing"), send(token=token, album_target="9").get_data(True))
        self.assertEqual(send(token=token, album_target="2").status_code, 303)
        self.confirm()
        self.assertEqual(self.states(), ("created", "added"))
        self.assertEqual([(s["name"], len(s["analyses"])) for s in self.store.sources()], [("One", 1), ("Two", 2)])

    def test_a_source_of_the_same_name_is_used_with_a_warning(self):
        self.register(name="Sample Catalog", artist="Other", url="https://example.test/elsewhere/catalog/", check=False)
        page = self.analyze("catalog")
        warning = translate("en", "import.other_address", name="Sample Catalog")
        self.assertIn(warning, [p.get_text() for p in page.select("#import-albums [role=alert]")])
        self.confirm(page)
        self.assertEqual(self.states(), (None, "added"))
        self.assertNotIn(warning, self.review().get_text())
        self.assertNotIn(warning, self.analyze("discography").get_text())

    def test_reanalysis_adds_to_the_named_source(self):
        url = "/sources/import?source=" + self.session_id
        self.assertEqual(BeautifulSoup(self.get(url).data, "html.parser").select_one("[name=target]")["value"], self.session_id)
        for query in ("source=x", "album=1", "album=x"):
            self.assertEqual(self.get("/sources/import?" + query).status_code, 404)
        send = lambda kind, **data: self.client.post("/sources/import", base_url=self.BASE, data=dict(
            csrf="fixture-token", pages=(BytesIO(PAGES[kind]), "a.html")) | data)
        refused = send("catalog", target=self.session_id)
        page = BeautifulSoup(refused.data, "html.parser")
        self.assertIn(translate("en", "import.error.target_page"), page.get_text())
        self.assertEqual((refused.status_code, page.select_one("[name=target]")["value"]), (400, self.session_id))
        self.assertEqual(send("discography", target=self.session_id).status_code, 303)
        self.assertIn(translate("en", "import.other_address", name="Sample Discography"), self.review().get_text())
        self.confirm()
        self.assertEqual((self.states(), self.entry()["sessions"]["source_id"]), (("added", None), self.session_id))
        self.register(name="Mine", artist="Other", url="https://example.test/mine/catalog/", check=False)
        self.assertEqual(BeautifulSoup(self.get("/sources/import?album=1").data, "html.parser").select_one(
            "[name=album_target]")["value"], "1")
        self.assertEqual(send("catalog", album_target="1").status_code, 303)
        self.confirm()
        self.assertEqual([(s["name"], len(s["analyses"])) for s in self.store.sources()], [("Mine", 2)])

    def test_an_added_analysis_can_be_used_from_the_result(self):
        self.confirm(self.analyze())
        self.analyze(discography=PAGES["discography"].replace(b"Fifth Tune", b"Sixth Tune"),
                     catalog=PAGES["catalog"].replace(b"Imaginary Album", b"Renamed Album"))
        self.confirm()
        self.assertEqual(self.states(), ("added", "added"))
        for part, path in (("sessions", "/sources/activate"), ("albums", "/albums/manage")):
            form = self.review().select_one(f'#import-{part} form[action="{path}"]')
            data = {i["name"]: i["value"] for i in form.select("input")}
            self.assertLess(self.client.post(path, data=data, base_url=self.BASE).status_code, 400)
            section = self.review().select_one("#import-" + part)
            self.assertFalse(section.select("form"))
            self.assertIn(translate("en", "management.registration_active"), section.get_text())

    def test_names_can_be_corrected_before_registration(self):
        page = self.analyze()
        fields = {i["name"]: i["value"] for i in page.select("#register .search-grid input")}
        self.assertEqual(fields, dict(session_name="Sample Discography", album_name="Sample Catalog", subject="Sample"))
        core = self.paths.database_path.read_bytes()
        refused = self.confirm(page, session_name=" ")
        self.assertEqual(refused.status_code, 400)
        self.assertIn(translate("en", "import.error.names_invalid"), refused.get_data(True))
        self.assertEqual(self.paths.database_path.read_bytes(), core)
        names = dict(session_name="My sessions", album_name="My albums", subject="Alan \u4f8b", subject_type="label")
        self.confirm(page, **names)
        self.assertEqual(self.states(), ("created", "created"))
        added = next(r for r in list_sources(self.paths.database_path) if r["source_document_key"] == "sample-discography")
        self.assertEqual(added["name"], "My sessions")
        source, = self.store.sources()
        self.assertEqual((source["name"], source["artist_name"], source["kind"]), ("My albums", "Alan \u4f8b", "label"))
        rows = BeautifulSoup(self.get("/sources").data, "html.parser").select("#source-rows tr[data-kind=label]")
        self.assertEqual([r["data-name"] for r in rows], ["My sessions"])
        self.confirm(self.analyze())  # The names stay with the sources, so nothing new is added.
        self.assertEqual(self.states(), ("unchanged", "unchanged"))

    def test_corrected_names_give_the_same_document_as_an_analysis_with_them(self):
        self.analyze()
        entry = self.entry()
        plain = entry["sessions"]["payload"]
        self.assertIs(views._named_payload(entry), plain)
        entry["sessions"]["name"], entry["subject"], entry["subject_type"] = "Other name", "Other", "label"
        page = entry["pages"]["discography"]
        config = SourceConfig("sample-discography", "sample-discography", "Other name", "sample", "Other", "label",
                              Path(page["filename"]), page["url"])
        expected = generate_document(page["raw"], config, paths=self.paths)
        self.assertEqual(views._named_payload(entry), canonical(expected).encode("utf-8"))

    def test_label_pages_come_in_pairs(self):
        def label(kind, section, body, name="sample-records/"):
            index = {"session_index": "session-index/", "album_index": "single-index/"}.get(kind, "")
            title = f"Sample Records {'Discography' if 'disc' in section else 'Catalog'}: 1960 part".encode()
            body = re.sub(rb"<title>.*?</title>", b"<title>" + title + b"</title>", body)
            return f'<link rel="canonical" href="https://www.example.test/{name}{section}/{index}">'.encode() + body
        pages = {kind: label(kind, section, BODIES[kind]) for kind, section in (
            ("discography", "discography-1960-1961"), ("session_index", "discography-1960-1961"),
            ("catalog", "catalog-9000-series"), ("album_index", "catalog-9000-series"))}
        self.assertIn(translate("en", "import.error.label_pairs"), self.send(**pages).get_data(True))
        other = label("session_index", "discography-1962", SESSION_INDEX)
        self.assertIn(translate("en", "import.error.label_pairs"),
                      self.send("discography", "session_index", discography=pages["discography"],
                                session_index=other).get_data(True))
        for kinds, state in ((("discography", "session_index"), ("created", None)), (("catalog", "album_index"), (None, "created"))):
            page = self.analyze(*kinds, **{kind: pages[kind] for kind in kinds})
            self.assertEqual(len(page.select("main table")[0].select("tbody tr")), 2)
            self.assertEqual(page.select_one("[name=subject_type] [selected]")["value"], "label")
            self.assertEqual(page.select_one("[name=subject]")["value"], "Sample Records")
            self.confirm(page)
            self.assertEqual(self.states(), state)
        for path in ("/sources", "/sources/albums"):
            rows = BeautifulSoup(self.get(path).data, "html.parser").select("#source-rows tr[data-kind=label]")
            self.assertEqual(len(rows), 1, path)
            self.assertIn(translate("en", "management.label"), rows[0].get_text())

    def test_every_refusal_has_a_caption(self):
        root = Path(__file__).resolve().parents[1] / "jdl"
        source = "".join((root / name).read_text(encoding="utf-8")
                         for name in ("album_research/saved_pages.py", "web/import_views.py"))
        codes = set(re.findall(r'SavedPageError\("(\w+)"', source))
        self.assertGreater(len(codes), 9)
        for code in codes:
            self.assertTrue({"import.error." + code, "album.error." + code} & CATALOGS["ja"].keys(), code)
        broken = PAGES["session_index"].replace(b"<li>", b"<li>No link</li><li>", 1)
        self.assertIn(translate("en", "import.error.session_index_structure"),
                      self.send(session_index=broken).get_data(True))

    def test_requests_are_guarded(self):
        page = self.analyze()
        self.assertEqual(self.confirm(page, token="other").status_code, 409)
        self.assertEqual(self.confirm(page, csrf="other").status_code, 400)
        self.assertEqual(self.confirm(page, preserve_original="2").status_code, 400)
        self.assertEqual(self.client.post("/sources/import", data=dict(csrf="other"), base_url=self.BASE).status_code, 400)
        self.assert_untouched()
        self.client.application.extensions["jdl_imports"].discard("fixture-token")
        self.assertEqual(self.client.get("/sources/import/review", base_url=self.BASE).status_code, 404)

    def test_addresses_of_the_same_page_compare_equal(self):
        spellings = ("https://www.jazzdisco.org/a/catalog/", "http://jazzdisco.org/a/catalog",
                     "https://WWW.jazzdisco.org/a/catalog/index.html#x")
        self.assertEqual({address(url) for url in spellings}, {"jazzdisco.org/a/catalog"})
        for url, kind in (("https://a.test/blue-note-records/catalog-1500-series/", "label"), ("https://a.test/x/discography-1939-1944", "label"),
                          ("https://a.test/x/catalog/", "artist"), ("https://a.test/x/discography/session-index/", "artist"), (None, "artist")):
            self.assertEqual(subject_type(url), kind)
        self.assertIsNone(address(None))
        self.assertIsNone(address("https://[broken"))


if __name__ == "__main__":
    unittest.main()
