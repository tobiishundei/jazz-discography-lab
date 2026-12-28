"""Album page analysis, its checks, and the review pages. All data is invented."""
from io import BytesIO
import copy
import unittest

import test_media_gallery as gallery_tests

try:
    from bs4 import BeautifulSoup
    from jdl.album_research import AlbumPageError, analyze_albums, load_vocabulary
    from jdl.web.album_views import AlbumPreviews
    from jdl.web.i18n import CATALOGS, translate
except ModuleNotFoundError as exc:
    if exc.name in ("flask", "werkzeug", "jinja2", "bs4", "markupsafe"):
        raise unittest.SkipTest("Web dependencies unavailable in verification runtime")
    raise

DAY1, DAY2 = "Example Studio, NYC, January 5, 1960", "Example Hall, NYC, March, 1960"
FULL = "Alan Example, trumpet; Ben Sample, tenor sax #2,3; probably Gus Demo, drums."


def rows(*cells):
    return "<table>" + "".join("<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in cells) + "</table>"


def group(people, date, *cells):
    return ((f"<p>{people}</p>" if people is not None else "") +
            (f'<p class="date">{date}</p>' if date else "") + rows(*cells))


def album(anchor, title, identifier, *parts, year=None):
    gap = f" &nbsp; {year}" if year else ""
    return (f'<h3><a href="./album-index/#{anchor}" name="{anchor}">{title}</a> &nbsp; '
            f"<i>{identifier}{gap}</i></h3>" + "".join(parts))


def catalog(*albums, section="1960"):
    return (f'<title>Sample Catalog</title><div id="catalog-data"><h2>{section}</h2>' + "".join(albums) + "</div>").encode()


FIRST = (group(FULL, DAY1, ("1. SR-1", "First Tune"), ("2. SR-2", "Second Tune"), ("3.", "Third Tune")),
         group("same personnel.", DAY2, ("1. SR-9", "Fourth Tune")))
NOTE = "<p>** also released on Prestige PRLP 7001 in 1983, PRCD-7001-2 in 1992.</p>"
SAMPLE = catalog(
    album("first", "Imaginary Album", "Blue Note BLP 9001", *FIRST, NOTE, year="1961"),
    album("second", "Imaginary Anthology", "Nowhere (J) NW 7", group("same session.", DAY1, ("SR-2", "Second Tune"))))
SESSIONS = ('<title>Sample Discography</title><div id="discography-data"><h2>1960</h2>'
            '<h3><a name="600105"></a>Alan Example Quartet</h3>' +
            group(FULL, DAY1, ("1. SR-1", "First Tune", "Blue Note BLP 9001"),
                  ("2. SR-2", "Second Tune", "-"), ("3.", "Third Tune", "-")) +
            "<p>** Blue Note BLP 9001 &nbsp; <i>Imaginary Album</i> &nbsp; 1961<br>** Nowhere (J) NW 7 &nbsp; <i>Imaginary Anthology</i></p>"
            '<h3><a name="600300"></a>Alan Example Quartet</h3>' +
            group("Alan Example, trumpet; Carl Mock, piano #2.", DAY2, ("1. SR-9", "Fourth Tune", "-"), ("2. SR-10", "Fifth Tune", "-")) +
            "</div>").encode()


class AlbumAnalysisTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.roles = load_vocabulary(standard_only=True)

    def analyze(self, page, **kw):
        return analyze_albums(page, roles=self.roles, **kw)

    def one(self, *parts, identifier="Blue Note BLP 9001", **kw):
        return self.analyze(catalog(album("a", "Album", identifier, *parts, **kw)))["albums"][0]

    @staticmethod
    def names(track):
        return {p["name"]: p["participation"] for p in track["participants"]}

    def test_sessions_and_original_statements_are_kept(self):
        first = self.analyze(SAMPLE)["albums"][0]
        self.assertEqual([len(s["tracks"]) for s in first["sessions"]], [3, 1])
        self.assertEqual(first["sessions"][0]["personnel_raw"], FULL)
        self.assertEqual(first["sessions"][1]["personnel_raw"], "same personnel.")
        track = first["sessions"][0]["tracks"][0]
        self.assertEqual((track["matrix_cell_raw"], track["number"], track["matrix_raw"], track["position_in_table"]),
                         ("1. SR-1", 1, "SR-1", 1))
        self.assertIsNone(first["sessions"][0]["tracks"][2]["matrix_raw"])
        self.assertEqual((first["label"], first["catalog_number"], first["year"]), ("Blue Note", "BLP 9001", 1961))

    def test_conditions_apply_to_stated_numbers_only(self):
        tracks = self.analyze(SAMPLE)["albums"][0]["sessions"][0]["tracks"]
        self.assertEqual(self.names(tracks[0]), {"Alan Example": "all", "Gus Demo": "all"})
        self.assertEqual(self.names(tracks[1])["Ben Sample"], "listed")
        self.assertEqual([p["certainty"] for p in tracks[0]["participants"]], ["stated", "probable"])

    def test_row_positions_never_replace_missing_numbers(self):
        session = self.one(group(FULL, DAY1, ("SR-1", "First"), ("SR-2", "Second")))["sessions"][0]
        for track in session["tracks"]:
            self.assertEqual(self.names(track)["Ben Sample"], "unresolved")
        self.assertIn("participation_unresolved", session["review_reasons"])

    def test_inherited_numbers_are_not_applied_to_another_session(self):
        second = self.analyze(SAMPLE)["albums"][0]["sessions"][1]
        reference = second["personnel_reference"]
        self.assertEqual((reference["scope"], reference["target_anchor"], reference["target_session_number"],
                          reference["target_text_raw"]), ("same_album", "first", 1, FULL))
        self.assertEqual(reference["review_reasons"], ["reference_numbered_conditions"])
        self.assertEqual(self.names(second["tracks"][0]),
                         {"Alan Example": "all", "Ben Sample": "unresolved", "Gus Demo": "all"})
        self.assertTrue(all(p["inherited"] for p in second["tracks"][0]["participants"]))

    def test_same_session_refers_to_the_matching_date_in_the_previous_album(self):
        reference = self.analyze(SAMPLE)["albums"][1]["sessions"][0]["personnel_reference"]
        self.assertEqual((reference["status"], reference["scope"], reference["target_session_number"]),
                         ("review_required", "previous_album", 1))
        other = SAMPLE.replace(DAY1.encode(), b"NYC, 1959", 1)
        reference = self.analyze(other)["albums"][1]["sessions"][0]["personnel_reference"]
        self.assertEqual((reference["status"], reference["target_text_raw"]), ("unresolved", None))
        self.assertIn("reference_date_differs", reference["review_reasons"])

    def test_references_do_not_pass_boundaries(self):
        start = album("a", "A", "Blue Note BLP 1", group("same personnel.", DAY1, ("", "Tune")))
        result = self.analyze(catalog(start))["albums"][0]["sessions"][0]
        self.assertEqual(result["personnel_reference"]["review_reasons"], ["reference_without_target"])
        self.assertFalse(result["tracks"][0]["participants_complete"])
        first = album("b", "B", "Blue Note BLP 2", group("Alan Example, trumpet.", DAY1, ("", "Tune")))
        crossing = self.analyze(catalog(first + "<h2>1961</h2>" + start))["albums"][1]["sessions"][0]
        self.assertEqual(crossing["personnel_reference"]["review_reasons"], ["reference_crosses_section"])
        missing = self.one(group("Alan Example, trumpet.", DAY1, ("", "One")), group(None, DAY1, ("", "Two")),
                           group("same personnel.", DAY1, ("", "Three")))["sessions"]
        self.assertEqual(missing[1]["tracks"][0]["participants"], [])
        self.assertIsNone(missing[2]["personnel_reference"]["target_text_raw"])
        qualified = self.one(group("Alan Example, trumpet.", DAY1, ("", "One")),
                             group("same personnel except drums.", DAY1, ("", "Two")))["sessions"][1]
        self.assertEqual(qualified["personnel_reference"]["review_reasons"], ["reference_unsupported"])

    def test_unknown_people_and_notation_are_not_filled_in(self):
        text = "unknown, bass; Alan Example or Ben Sample, piano; Carl Mock, piano #1, zorgophone #2."
        session = self.one(group(text, DAY1, ("1.", "Tune")))["sessions"][0]
        track = session["tracks"][0]
        self.assertEqual([p["name"] for p in track["participants"]], [None, None])
        self.assertEqual(track["participants"][1]["alternative_names"], ["Alan Example", "Ben Sample"])
        self.assertEqual([u["text_raw"] for u in session["unresolved_personnel"]], ["Carl Mock, piano #1, zorgophone #2."])
        self.assertFalse(track["participants_complete"])

    def test_dates_and_places(self):
        def parsed(text):
            session = self.one(group("Alan Example, trumpet.", text, ("", "Tune")))["sessions"][0]
            return session["date"] and [v["value"] for v in session["date"]["values"]], session["place"], session["review_reasons"]
        self.assertEqual(parsed(DAY1), (["1960-01-05"], "Example Studio, NYC", []))
        self.assertEqual(parsed(DAY2), (["1960-03"], "Example Hall, NYC", []))
        self.assertEqual(parsed("November 19, 1975"), (["1975-11-19"], None, []))
        self.assertEqual(parsed("unknown location, date"), (None, None, ["date_place_unseparated"]))
        self.assertEqual(parsed(None), (None, None, ["date_missing"]))

    def test_identifiers_are_split_only_where_the_page_or_dictionary_allows(self):
        body = group("Alan Example, trumpet.", DAY1, ("", "Tune"))
        def heading(identifier, year=None):
            a = self.one(body, identifier=identifier, year=year)
            return a["label"], a["region_raw"], a["catalog_number"], a["year"], a["review_reasons"]
        self.assertEqual(heading("Nowhere (J) NW 7", "1970s"), ("Nowhere", "J", "NW 7", None, []))
        self.assertEqual(heading("Nowhere NW 1966"), (None, None, None, None, ["label_unknown"]))
        self.assertEqual(heading("Blue Note BLP 1", "1960?"), ("Blue Note", None, "BLP 1", None, []))
        self.assertEqual(heading("Blue Note BLP 1/2", "not released"), ("Blue Note", None, "BLP 1/2", None, []))

    def notes(self, note):
        a = self.one(group("Alan Example, trumpet.", DAY1, ("", "Tune")), f"<p>{note}</p>")
        return a, [(r["relation"], r["label"], r["catalog_number"], r["year"], r["label_basis"]) for r in a["related_releases"]]

    def test_related_releases(self):
        first = self.analyze(SAMPLE)["albums"][0]
        self.assertEqual(first["notes"][0]["text_raw"], "** also released on Prestige PRLP 7001 in 1983, PRCD-7001-2 in 1992.")
        self.assertEqual([(r["label"], r["catalog_number"], r["year"], r["label_basis"]) for r in first["related_releases"]],
                         [("Prestige", "PRLP 7001", 1983, "dictionary"), ("Prestige", "PRCD-7001-2", 1992, "carried_from_previous")])
        self.assertEqual(first["related_releases"][1]["review_reasons"], ["label_not_stated"])
        a, found = self.notes("** originally released on <i>One, Two</i>, Blue Note BLP 1 in 1958+ + 2 bonus tracks.")
        self.assertEqual(found[0], ("originally_released", "Blue Note", "BLP 1", None, "dictionary"))
        self.assertEqual((a["related_releases"][0]["title_raw"], a["related_releases"][0]["year_raw"]), ("One, Two", "1958+"))
        self.assertEqual((a["related_releases"][1]["kind"], a["related_releases"][1]["text_raw"]), ("bonus_tracks", "2 bonus tracks"))
        _, found = self.notes("** also released on Blue Note BLP 1 in 1960. and on <i>Other</i>, Nowhere (D) NW 3 in 1970, 45 678 in 1980.")
        self.assertEqual([row[1:3] for row in found], [("Blue Note", "BLP 1"), ("Nowhere", "NW 3"), ("Nowhere", "45 678")])

    def test_unknown_label_stops_carrying_and_unknown_notes_stay_raw(self):
        a, found = self.notes("** also released on Blue Note BLP 1 in 1960, Nowhere NW 3 in 1970, NW 4 in 1971.")
        self.assertEqual([row[1] for row in found], ["Blue Note", None, None])
        self.assertIn("note_unresolved", a["all_review_reasons"])
        a, found = self.notes("** a rumoured test pressing.")
        self.assertEqual((found, a["unresolved_notes"]), ([], ["** a rumoured test pressing."]))

    def test_text_without_a_table_is_kept(self):
        a = self.one(group("Alan Example, trumpet.", DAY1, ("", "Tune")), "<p>Ben Sample, bass.</p>")
        self.assertEqual(a["unattached_raw"], ["Ben Sample, bass."])
        self.assertIn("text_unattached", a["all_review_reasons"])

    def test_session_page_supports_but_never_changes_the_album(self):
        plain, checked = self.analyze(SAMPLE), self.analyze(SAMPLE, sessions=SESSIONS)
        for left, right in zip(plain["albums"], checked["albums"]):
            for a, b in zip(left["sessions"], right["sessions"]):
                for key in ("personnel_raw", "date", "place", "personnel_reference", "unresolved_personnel"):
                    self.assertEqual(a[key], b[key])
                self.assertEqual([t["participants"] for t in a["tracks"]], [t["participants"] for t in b["tracks"]])
        first, second = checked["albums"]
        self.assertEqual([s["session_check"]["status"] for s in first["sessions"] + second["sessions"]], ["matched"] * 3)
        self.assertEqual(second["sessions"][0]["session_check"]["personnel"]["status"], "same_text")
        self.assertNotIn("reference_unsupported_by_sessions", second["all_review_reasons"])
        self.assertEqual((first["number_check"], second["number_check"]), ("found", "found"))
        self.assertEqual(checked["summary"]["references_supported"], 1)
        personnel = first["sessions"][1]["session_check"]["personnel"]
        self.assertEqual(personnel["status"], "different")
        # Carl Mock is stated for #2 only, which this album does not contain.
        self.assertEqual(personnel["only_sessions"], [])
        self.assertEqual(personnel["only_album"], ["Ben Sample, tenor sax", "Gus Demo, drums (probable)"])

    def test_track_differences_and_ambiguity(self):
        changed = self.analyze(SAMPLE.replace(b"3.</td><td>Third", b"3. SR-3</td><td>Other"), sessions=SESSIONS)["albums"][0]
        self.assertEqual([t["session_check"] for t in changed["sessions"][0]["tracks"]], ["one", "one", "none"])
        self.assertEqual(changed["sessions"][0]["session_check"]["status"], "partial")
        matrix = self.analyze(SAMPLE.replace(b"1. SR-1<", b"1. SR-7<"), sessions=SESSIONS)["albums"][0]
        self.assertEqual(matrix["sessions"][0]["tracks"][0]["session_check"], "matrix_differs")
        copy_of_first = SESSIONS[SESSIONS.index(b'<h3><a name="600105">'):SESSIONS.index(b'<h3><a name="600300">')]
        extra = copy_of_first.replace(b"600105", b"600105b")
        both = SESSIONS.replace(b"</h2>", b"</h2>" + extra, 1)
        self.assertEqual(self.analyze(SAMPLE, sessions=both)["albums"][0]["sessions"][0]["session_check"]["status"], "several")
        numbered = SESSIONS.replace(b"</h2>", b"</h2>" + extra.replace(b"BLP 9001", b"BLP 90012"), 1)
        check = self.analyze(SAMPLE, sessions=numbered)["albums"][0]["sessions"][0]["session_check"]
        self.assertEqual((check["status"], check["basis"], check["source_id"]), ("matched", "tracks_and_number", "600105"))

    def test_index(self):
        def index(*items):
            return ('<div id="record-data"><h2>1960</h2><ul>' + "".join(
                f'<li><a name="{a}">{t}</a> &nbsp; {rest}</li>' for a, t, rest in items) + "</ul></div>").encode()
        same = ("first", "Imaginary Album", "Blue Note BLP 9001 &nbsp; 1961"), ("second", "Imaginary Anthology", "Nowhere (J) NW 7")
        result = self.analyze(SAMPLE, index=index(*same))["index"]
        self.assertEqual((result["differences"], result["only_index"], result["only_album"], result["same_order"]), ([], [], [], True))
        result = self.analyze(SAMPLE, index=index(("first", "Imaginary Album", "Blue Note BLP 9002 &nbsp; 1961"), ("third", "T", "X 1")))["index"]
        self.assertEqual((result["only_index"], result["only_album"]), (["third"], ["second"]))
        self.assertEqual([d["field"] for d in result["differences"]], ["identifier_raw"])

    def test_label_pages_state_the_number_before_the_title(self):
        page = (b'<title>Sample Records Catalog: 9000 series</title><div id="catalog-data"><h2>9000 series</h2>'
                b'<h3>BLP 9001 &nbsp; <a href="./album-index/#blp-9001" name="blp-9001">Some Title</a> &nbsp; <i>1955</i></h3>'
                b'<h3>BLP 9002 &nbsp; <a name="blp-9002">not used</a></h3>'
                b'<h3>BLP 9003 &nbsp; <a name="blp-9003">Other Title<!-- todo --></a> &nbsp; <i>not released</i></h3></div>')
        rows = (b'<div id="record-data"><h2>9000 series</h2><ul>'
                b'<li>BLP 9001 &nbsp; <a href="../#blp-9001" name="blp-9001">Some Title</a> &nbsp; 1955\n</li>'
                b'<li>BLP 9002 &nbsp; not used\n</li><li>BLP 9003 &nbsp; Other Title<!-- todo --> &nbsp; not released\n</li>%s</ul></div>')
        result = self.analyze(page, index=rows % b"")
        self.assertEqual([(a["identifier_raw"], a["title_raw"], a["year_raw"], a["year"]) for a in result["albums"]],
                         [("BLP 9001", "Some Title", "1955", 1955), ("BLP 9002", "not used", None, None),
                          ("BLP 9003", "Other Title", "not released", None)])
        self.assertEqual(result["index"], dict(count=3, only_album=[], only_index=[], differences=[], same_order=True))
        result = self.analyze(page, index=rows % b"<li>BLP 9004 &nbsp; not used</li>")
        self.assertEqual((result["index"]["only_index"], result["index"]["same_order"]), (["BLP 9004 not used"], False))

    def test_wrong_pages_are_refused(self):
        for kwargs, code in (((SESSIONS, {}), "catalog_missing"), ((b"\xff\xfe", {}), "catalog_missing"),
                             ((SAMPLE, dict(sessions=SAMPLE)), "sessions_missing"), ((SAMPLE, dict(index=SAMPLE)), "index_missing"),
                             ((catalog(), {}), "catalog_empty"),
                             ((SAMPLE.replace(b"<td>First Tune</td>", b""), {}), "catalog_row"),
                             ((SAMPLE.replace(b'name="second"', b'name="first"'), {}), "catalog_heading")):
            with self.subTest(code=code), self.assertRaises(AlbumPageError) as caught:
                self.analyze(kwargs[0], **kwargs[1])
            self.assertEqual(caught.exception.code, code)

    def test_every_code_has_a_caption(self):
        import re
        from pathlib import Path
        root = Path(__file__).resolve().parents[1] / "jdl/album_research"
        source = "\n".join(p.read_text(encoding="utf-8") for p in root.glob("*.py"))
        errors = set(re.findall(r'AlbumPageError\("(\w+)"', source))
        reasons = set(re.findall(r'(?:reasons"?\]?\.append\(|review_reasons=\[)"(\w+)"', source))
        reasons |= {"numbers_inherited", "track_number_unusable", "number_not_in_table", "condition_scope"}
        self.assertGreater(len(reasons), 15)
        for name, group_name in ((errors, "error"), (reasons, "reason")):
            for code in name:
                self.assertIn(f"album.{group_name}.{code}", CATALOGS["ja"])


class AlbumPageTests(unittest.TestCase):
    BASE = gallery_tests.MediaWebTests.BASE
    setUp = gallery_tests.MediaWebTests.setUp
    get = gallery_tests.MediaWebTests.get

    def send(self, *pages, csrf=None):
        """Upload (file name, last part of the address, page) as pages of one invented artist."""
        if csrf is None:
            page = BeautifulSoup(self.get("/sources/import").data, "html.parser")
            csrf = page.select_one("main input[name=csrf]")["value"]
        files = [(BytesIO(f'<link rel="canonical" href="https://example.test/sample/{path}/">'.encode() + raw), name)
                 for name, path, raw in pages]
        return self.client.post("/sources/import", data=dict(csrf=csrf, pages=files), base_url=self.BASE)

    def test_review_pages_without_registration(self):
        library = self.root
        before = {p: p.read_bytes() for p in library.rglob("*") if p.is_file()}
        for lang in ("ja", "en"):
            self.client.set_cookie("jdl_language", lang, domain="127.0.0.1")
            response = self.send(("Catalog.html", "catalog", SAMPLE), ("Sessions.html", "discography", SESSIONS))
            self.assertEqual((response.status_code, response.location), (303, "/sources/import/review"))
            page = BeautifulSoup(self.get("/albums/preview").data, "html.parser")
            self.assertEqual(len(page.select("tbody tr")), 2)
            self.assertEqual(page.select_one("nav a[aria-current]")["href"], "/sources")
            for view, count in (("several_sessions", 1), ("reference", 2), ("conditions", 2), ("releases", 1)):
                rows_found = BeautifulSoup(self.get(f"/albums/preview?view={view}").data, "html.parser").select("tbody tr")
                self.assertEqual(len(rows_found), count, view)
            self.assertEqual(len(BeautifulSoup(self.get("/albums/preview?q=nowhere").data, "html.parser").select("tbody tr")), 1)
            detail = BeautifulSoup(self.get("/albums/preview/1").data, "html.parser").get_text()
            for text in (FULL, "same personnel.", translate(lang, "album.participation_unresolved"),
                         "PRCD-7001-2", translate(lang, "album.order_note")):
                self.assertIn(text, detail)
            self.assertEqual(self.get("/albums/preview/3").status_code, 404)
            self.assertEqual(self.get("/albums/preview?view=other").status_code, 400)
        self.assertEqual(before, {p: p.read_bytes() for p in library.rglob("*") if p.is_file()})

    def test_refusals(self):
        for path in ("/albums/preview", "/albums/preview/1"):
            response = self.get(path)
            self.assertEqual((response.status_code, response.location), (303, "/sources/import/review"))
        self.assertEqual(self.get("/sources/import/review").status_code, 404)
        good = ("a.html", "catalog", SAMPLE)
        self.assertEqual(self.send(good, csrf="wrong").status_code, 400)
        for pages, code in (((("i.html", "catalog/album-index", b'<div id="record-data"></div>'),), "import.error.pages_required"),
                            ((("a.txt", "catalog", SAMPLE),), "import.error.file_invalid"),
                            ((("a.html", "catalog", SESSIONS),), "import.error.page_address"),
                            ((good, ("b.html", "catalog", SAMPLE)), "import.error.page_repeated"),
                            ((("a.html", "catalog", catalog()),), "album.error.catalog_empty")):
            response = self.send(*pages)
            self.assertEqual(response.status_code, 400)
            page = BeautifulSoup(response.data, "html.parser")
            self.assertIn(translate(page.html["lang"], code), page.select_one("[role=alert] strong").get_text())

    def test_page_text_is_escaped(self):
        page = SAMPLE.replace(b"First Tune", b"&lt;script&gt;x&lt;/script&gt;")
        self.send(("a.html", "catalog", page))
        self.assertNotIn(b"<script>x", self.get("/albums/preview/1").data)

    def test_results_are_separate_and_bounded(self):
        store = AlbumPreviews(limit=2)
        for owner in "abc":
            store.put(owner, copy.copy(owner))
        self.assertEqual([store.get(owner) for owner in "abc"], [None, "b", "c"])


if __name__ == "__main__":
    unittest.main()
