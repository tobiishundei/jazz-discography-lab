"""Registered albums: storage, checks, links, recovery and pages. All data is invented."""
from contextlib import redirect_stderr, redirect_stdout
from functools import lru_cache
from io import BytesIO, StringIO
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
import unittest
from unittest import mock

import test_media_gallery as gallery_tests

try:
    from bs4 import BeautifulSoup
    from test_album_research import DAY1 as DAY, SAMPLE, SESSIONS
    from common_json.generation import generate_document
    from common_json.source_config import SourceConfig
    from jdl.album_research import load_vocabulary
    from jdl.album_research.__main__ import main as restore_main
    from jdl.album_research.analysis import analyze_page, check_albums, with_check
    from jdl.album_research.backup import fingerprint, restore_backup
    from jdl.album_research.export import VALUES, export_document
    from jdl.album_research.database import AlbumLibraryError, album_path, connect_albums, transaction
    from jdl.album_research.library import AlbumLibrary
    from jdl.album_research.registered import read_registered, session_sources
    from jdl.album_research.search import checked_album, search_albums
    from jdl.paths import resolve_paths
    from jdl.storage import import_document, initialize_database, list_documents, list_sources
    from jdl.web.app import create_app
    from jdl.web.i18n import translate
except ModuleNotFoundError as exc:
    if exc.name in ("flask", "werkzeug", "jinja2", "bs4", "markupsafe"):
        raise unittest.SkipTest("Web dependencies unavailable in verification runtime")
    raise

URL = "https://example.test/catalog/"


@lru_cache(maxsize=None)
def session_document(raw):
    config = SourceConfig("sample", "sample", "Sample Discography", "alan-example", "Alan Example", "artist",
                          Path("sample.html"), "https://example.test/discography/")
    return json.dumps(generate_document(raw, config, standard_only=True))


@lru_cache(maxsize=None)
def core_database():
    """Bytes of a core database holding only the sample session source."""
    with tempfile.TemporaryDirectory() as folder:
        database, path = Path(folder) / "core.sqlite3", Path(folder) / "sample.json"
        initialize_database(database)
        path.write_text(session_document(SESSIONS), encoding="utf-8")
        assert import_document(database, path).status == "imported_new_source"
        return database.read_bytes()


class LibraryCase(unittest.TestCase):
    BASE = gallery_tests.MediaWebTests.BASE
    get = gallery_tests.MediaWebTests.get

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.paths = resolve_paths(library_root=self.root)
        self.paths.database_path.write_bytes(core_database())
        app = create_app(paths=self.paths)
        app.testing = True
        self.client = app.test_client()
        with self.client.session_transaction(base_url=self.BASE) as session:
            session["csrf"] = "fixture-token"
        self.roles = load_vocabulary(standard_only=True)
        self.session_id = list_sources(self.paths.database_path)[0]["source_document_id"]
        self.original = self.paths.database_path.read_bytes()
        self.store = AlbumLibrary(self.paths)
        self.page = analyze_page(SAMPLE, roles=self.roles)

    def add_sessions(self, raw):
        path = self.root / "sample.json"
        path.write_text(session_document(raw), encoding="utf-8")
        self.assertIn("imported", import_document(self.paths.database_path, path).status)
        return next(r["source_document_id"] for r in list_sources(self.paths.database_path)
                    if r["source_document_key"] == "sample")

    def check(self, albums=None):
        digest, tables = read_registered(self.paths.database_path, self.session_id)
        return dict(source_document_id=self.session_id, source_name="Sample Discography", payload_sha256=digest,
                    results=check_albums(albums or self.page["albums"], tables, roles=self.roles))

    def register(self, page=None, raw=SAMPLE, *, check=True, **target):
        target = target or dict(name="Sample Catalog", artist="Alan Example", url=URL)
        return self.store.register(page or self.page, raw=raw, filename="Sample.html", dictionaries={},
                                   check=self.check((page or self.page)["albums"]) if check else None, **target)

    def sessions(self):
        return session_sources(self.paths.database_path)

    def state(self):
        with transaction(self.store.path) as db:
            return fingerprint(db)


class AlbumOnlyHomeTests(LibraryCase):
    def test_home_knows_albums_without_any_session_source(self):
        # The fixture has a session source; the page is shown as if it had none.
        none = dict.fromkeys(("registered", "enabled", "disabled", "sessions", "recordings", "personnel"), 0)
        patch = mock.patch("jdl.web.routes.home_overview", return_value=none)
        patch.start()
        self.addCleanup(patch.stop)
        def step():
            return BeautifulSoup(self.get("/").data, "html.parser").select_one(".home-next")
        for lang in ("ja", "en"):
            self.client.set_cookie("jdl_language", lang, domain="127.0.0.1")
            self.assertEqual(step().h2.get_text(strip=True), translate(lang, "home.empty_title"))
        self.register()
        for lang in ("ja", "en"):
            self.client.set_cookie("jdl_language", lang, domain="127.0.0.1")
            self.assertEqual(step().h2.get_text(strip=True), translate(lang, "home.albums_title"))
            self.assertEqual([a["href"] for a in step().select("a")], ["/albums", "/sources/import"])
        with transaction(self.store.path, write=True) as db:
            db.execute("UPDATE album_sources SET is_enabled=0")
        self.assertEqual(step().h2.get_text(strip=True), translate("en", "home.disabled_title"))
        self.assertEqual([a["href"] for a in step().select("a")], ["/sources/albums"])


class AlbumLibraryTests(LibraryCase):
    def test_page_checks_and_links_are_stored_apart(self):
        self.assertFalse(self.store.exists())
        self.register()
        with transaction(self.store.path) as db:
            stored = [json.loads(r[0]) for r in db.execute("SELECT payload FROM albums ORDER BY position")]
            links = db.execute("SELECT anchor, session_number, position_in_table, number_basis, matrix_basis "
                               "FROM album_recording_links ORDER BY anchor, session_number, position_in_table").fetchall()
            everything = "".join(db.iterdump())
        self.assertEqual(stored, self.page["albums"])
        self.assertNotIn("session_check", json.dumps(stored))
        self.assertNotIn("<td>", everything)
        self.assertEqual(links, [("first", 1, 1, "row", "same"), ("first", 1, 2, "heading", "same"),
                                 ("first", 1, 3, "heading", "not_compared"), ("first", 2, 1, "none", "same"),
                                 ("second", 1, 1, "heading", "same")])
        self.assertEqual(self.paths.database_path.read_bytes(), self.original)
        self.assertFalse((self.root / "media-research").exists())

    def test_registered_sessions_give_the_same_check_as_their_html(self):
        from jdl.album_research import analyze_albums
        albums, checks = self.register() and self.store.albums(1)
        from_html = analyze_albums(SAMPLE, sessions=SESSIONS, roles=self.roles)["albums"]
        for album, expected in zip(albums, from_html):
            found = with_check(album, checks[0]["results"][album["anchor"]])
            for session in found["sessions"]:
                for track in session["tracks"]:
                    track["session_recording"] = None
            self.assertEqual(found, expected)

    def test_ambiguous_tracks_are_never_linked(self):
        repeated = SESSIONS.replace(b"3.</td><td>Third Tune", b"3.</td><td>Second Tune")
        page = analyze_page(SAMPLE.replace(b"3.</td><td>Third Tune", b"3.</td><td>Second Tune"), roles=self.roles)
        self.session_id = self.add_sessions(repeated)
        from jdl.storage import activate_document
        newest = list_documents(self.paths.database_path, self.session_id)[-1]["common_json_document_id"]
        activate_document(self.paths.database_path, self.session_id, newest)
        tracks = self.check(page["albums"])["results"]["first"]["sessions"][0]["tracks"]
        self.assertEqual([(t["status"], bool(t["recording"])) for t in tracks],
                         [("one", True), ("several", False), ("several", False)])

    def test_reanalysis_is_added_without_switching(self):
        self.register()
        self.assertEqual(self.register(source_id=1)["status"], "unchanged")
        other = SAMPLE.replace(b"Imaginary Album", b"Renamed Album")
        added = self.register(analyze_page(other, roles=self.roles), other, source_id=1)
        self.assertEqual((added["status"], added["analysis_id"]), ("added", 2))
        source = self.store.sources()[0]
        self.assertEqual((source["active_analysis_id"], len(source["analyses"])), (1, 2))
        self.assertEqual(len(search_albums(self.store, self.sessions(), title="Renamed")), 0)
        self.store.activate(1, source["revision"], 2)
        self.assertEqual(len(search_albums(self.store, self.sessions(), title="Renamed")), 1)
        with self.assertRaises(AlbumLibraryError) as caught:
            self.store.activate(1, source["revision"], 1)
        self.assertEqual(caught.exception.code, "changed")
        with self.assertRaises(AlbumLibraryError) as caught:
            self.register()
        self.assertEqual(caught.exception.code, "name_used")

    def test_a_changed_session_analysis_makes_the_check_old(self):
        self.register()
        recording = self.recording("First Tune")
        self.assertEqual([r["anchor"] for r in self.store.for_recording(*recording)], ["first"])
        self.assertFalse(self.store.add_check(1, 1, **self.check()))
        self.add_sessions(SESSIONS.replace(b"Fifth Tune", b"Other Tune"))
        from jdl.storage import activate_document
        newest = list_documents(self.paths.database_path, self.session_id)[-1]["common_json_document_id"]
        activate_document(self.paths.database_path, self.session_id, newest)
        albums, checks = self.store.albums(1)
        self.assertEqual(checked_album(albums[0], checks, self.sessions())[1]["state"], "old")
        self.assertEqual(self.store.for_recording(*self.recording("First Tune")), [])
        self.assertTrue(self.store.add_check(1, 1, **self.check()))
        albums, checks = self.store.albums(1)
        self.assertEqual((len(checks), checked_album(albums[0], checks, self.sessions())[1]["state"]), (1, "current"))
        self.assertEqual(len(self.store.for_recording(*self.recording("First Tune"))), 1)
        self.assertEqual(self.store.for_recording(*recording), [])
        self.assertEqual(checked_album(albums[0], checks, {})[1]["state"], "missing")

    def recording(self, title):
        from jdl.search import search_recordings
        row = search_recordings(self.paths.database_path, title=title, source_ids=[self.session_id]).items[0]
        return self.session_id, self.sessions()[self.session_id]["payload_sha256"], row["record_id"]

    def test_search(self):
        self.register()
        def found(**kw):
            return [r["album"]["anchor"] for r in search_albums(self.store, self.sessions(), **kw)]
        for conditions, expected in (
                ({}, ["first", "second"]), (dict(descending=True), ["second", "first"]),
                (dict(title="anthology"), ["second"]), (dict(number="blp 9001"), ["first"]),
                (dict(number="PRCD-7001-2"), ["first"]), (dict(number="PRCD", mode="exact"), []),
                (dict(year="1961"), ["first"]), (dict(track_title="fourth"), ["first"]),
                (dict(people=["alan example", "ben"]), ["first", "second"]), (dict(people=["Nobody"]), []),
                (dict(sort="year", descending=True), ["first", "second"]), (dict(sort="year"), ["first", "second"]),
                (dict(sort="title", descending=True), ["second", "first"]), (dict(sources=[2]), [])):
            with self.subTest(conditions):
                self.assertEqual(found(**conditions), expected)
        self.assertEqual(found(review="yes") + found(review="no"), ["first", "second"])
        self.store.set_enabled(1, 1, False)
        self.assertEqual(found(), [])
        self.assertEqual(self.store.for_recording(*self.recording("First Tune")), [])

    def test_deletion_needs_exclusion_name_and_backup(self):
        self.register()
        self.register(name="Other Catalog", artist="Ben Sample", url=URL)
        with transaction(self.store.path) as db:
            others = fingerprint(db, except_source=1)
        for revision, name, code in ((1, "Sample Catalog", "still_enabled"), (9, "Sample Catalog", "changed")):
            with self.assertRaises(AlbumLibraryError) as caught:
                self.store.delete(1, revision, name)
            self.assertEqual(caught.exception.code, code)
        self.store.set_enabled(1, 1, False)
        before = self.state()
        with self.assertRaises(AlbumLibraryError) as caught:
            self.store.delete(1, 2, "Sample")
        self.assertEqual(caught.exception.code, "name_differs")
        with mock.patch("jdl.album_research.library.backup_locked", side_effect=OSError("disk full")):
            with self.assertRaises(AlbumLibraryError):
                self.store.delete(1, 2, "Sample Catalog")
        self.assertEqual(self.state(), before)
        saved = self.store.delete(1, 2, "Sample Catalog")
        self.assertEqual(self.state(), others)
        restore_backup(self.store.path, saved)
        self.assertEqual(self.state(), before)

    def test_failed_registration_leaves_nothing_behind(self):
        self.register()
        before = self.state()
        broken = self.check()
        broken["results"]["first"]["sessions"][0]["tracks"][0]["recording"]["number_basis"] = "guess"
        with self.assertRaises(AlbumLibraryError):
            self.store.register(self.page, raw=b"x", filename="x.html", dictionaries={}, name="Third", artist="A",
                                url=URL, check=broken)
        self.assertEqual(self.state(), before)
        checked = dict(self.page, albums=[with_check(a, self.check()["results"][a["anchor"]]) for a in self.page["albums"]])
        with self.assertRaises(ValueError):
            self.register(checked, check=False)

    def test_backup_and_restore(self):
        self.register()
        saved, before = self.store.backup(), self.state()
        self.store.set_enabled(1, 1, False)
        changed = self.state()
        damaged = self.root / "damaged.sqlite3"
        damaged.write_bytes(saved.read_bytes()[:8192])
        for wrong in (damaged, self.paths.database_path, self.store.path, self.root / "missing.sqlite3"):
            with self.subTest(wrong.name), self.assertRaises(AlbumLibraryError):
                restore_backup(self.store.path, wrong)
            self.assertEqual(self.state(), changed)
        output = StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            code = restore_main(["--db", str(self.paths.database_path), "--backup", str(saved), "--confirm", "RESTORE"])
        self.assertEqual(code, 0, output.getvalue())
        self.assertEqual(self.state(), before)
        earlier = list(saved.parent.glob("before-restore-*.sqlite3"))
        self.assertEqual(len(earlier), 1)
        with connect_albums(earlier[0]) as db:
            self.assertEqual(fingerprint(db), changed)
        self.assertEqual(self.paths.database_path.read_bytes(), self.original)

    def test_foreign_or_changed_databases_are_refused(self):
        self.register()
        with sqlite3.connect(self.store.path) as db:
            db.execute("CREATE TABLE extra (x)")
        with self.assertRaises(AlbumLibraryError):
            self.store.sources()
        shutil.copyfile(self.paths.database_path, self.store.path)
        with self.assertRaises(AlbumLibraryError):
            self.register()

    def test_other_core_names_have_their_own_library(self):
        import dataclasses
        other = dataclasses.replace(self.paths, database_path=self.root / "other.sqlite3")
        self.assertEqual(album_path(other), self.root / "album-research/by-database/other.sqlite3/albums.sqlite3")


def closed_values(document):
    """Every (field, value) of the fields that promise a fixed set of values."""
    def many(field, values):
        return [(field, value) for value in values]
    if document["checked_against"]:
        yield "checked_against.state", document["checked_against"]["state"]
    for album in document["albums"]:
        for name in ("label_basis", "track_order", "number_check"):
            yield "album." + name, album[name]
        yield from many("album.review_reasons", album["review_reasons"])
        for release in album["related_releases"]:
            for name in ("relation", "kind", "label_basis"):
                yield "related_release." + name, release[name]
            yield from many("related_release.review_reasons", release["review_reasons"])
        for session in album["sessions"]:
            yield from many("session.review_reasons", session["review_reasons"])
            yield from many("unresolved_personnel.reason", [u["reason"] for u in session["unresolved_personnel"]])
            if session["date"]:
                yield "date.kind", session["date"]["kind"]
                yield "date.qualifier", session["date"]["qualifier"]
                for value in session["date"]["values"]:
                    for name in ("precision", "season", "period", "qualifier"):
                        yield "date_value." + name, value[name]
            if session["personnel_reference"]:
                for name in ("kind", "status", "scope"):
                    yield "personnel_reference." + name, session["personnel_reference"][name]
                yield from many("personnel_reference.review_reasons", session["personnel_reference"]["review_reasons"])
            if session["session_check"]:
                for name in ("status", "basis"):
                    yield "session.session_check." + name, session["session_check"][name]
                if session["session_check"]["personnel"]:
                    yield "session.session_check.personnel.status", session["session_check"]["personnel"]["status"]
            for track in session["tracks"]:
                yield "track.session_check", track["session_check"]
                for person in track["participants"]:
                    yield "participant.participation", person["participation"]
                    yield "participant.certainty", person["certainty"]
                    yield from many("participant.review_reasons", person["review_reasons"])
                    yield from many("instrument.participation", [i["participation"] for i in person["instruments"]])


# The only fields of a fixed set that may be null when their parent is stated.
NULLABLE = {"album.label_basis", "album.number_check", "related_release.label_basis", "date_value.season",
            "date_value.period", "personnel_reference.scope", "session.session_check.basis", "track.session_check"}


class AlbumExportTests(LibraryCase):
    FOOTER = ('<div id="footer"><p>Copyright (c) 2020 <a href="/">Sample Project</a>.<br>\nPermission is granted under '
              "the Sample License.<!-- hidden --></p></div>").encode()

    def export(self, albums, check=None, license=None):
        source = dict(name="Sample Catalog", artist_name="Alan Example", source_url=URL,
                      active=dict(content_sha256="0" * 64, registered_at="2026-01-01T00:00:00+00:00"))
        document = export_document(albums, source=source, license=license, check=check, version="0", exported_at="now")
        for field, value in closed_values(document):
            self.assertTrue(value in VALUES[field] or value is None and field in NULLABLE, (field, value))
        return document

    def checked(self):
        results = self.check()["results"]
        return [with_check(a, results[a["anchor"]]) for a in self.page["albums"]]

    def test_statements_results_and_checks_stay_apart(self):
        first, second = self.export(self.checked())["albums"]
        self.assertEqual((first["album_id"], first["label_catalog_raw"], first["track_order"]),
                         (URL + "#first", "Blue Note BLP 9001", "session_tables"))
        inherited = first["sessions"][1]
        self.assertEqual(inherited["personnel_raw"], "same personnel.")
        self.assertEqual(inherited["personnel_reference"]["target_album_id"], URL + "#first")
        ben = {p["name"]: p for p in inherited["tracks"][0]["participants"]}["Ben Sample"]
        self.assertEqual((ben["participation"], ben["inherited"]), ("unresolved", True))
        self.assertFalse(inherited["tracks"][0]["participants_complete"])  # One person's participation is unknown.
        self.assertTrue(first["sessions"][0]["tracks"][0]["participants_complete"])
        self.assertEqual(second["sessions"][0]["personnel_reference"]["target_album_id"], URL + "#first")
        self.assertEqual([r["catalog_number"] for r in first["related_releases"]], ["PRLP 7001", "PRCD-7001-2"])
        text = json.dumps(self.export(self.checked()))
        for private in ("recording_id", "jdl:v1", "<td>", "anchor", "session_recording"):
            self.assertNotIn(private, text)

    def test_unchecked_albums_have_null_checks(self):
        document = self.export(self.page["albums"])
        self.assertIsNone(document["checked_against"])
        for album in document["albums"]:
            self.assertIsNone(album["number_check"])
            for session in album["sessions"]:
                self.assertEqual({session["session_check"], *(t["session_check"] for t in session["tracks"])}, {None})

    def test_every_notation_keeps_to_the_documented_values(self):
        from test_album_research import album, catalog, group
        dates = ("January 5 and 6, 1960", "January 5 or 6, 1960", "January 5-7, 1960", "probably March, 1960",
                 "early Summer, 1960", "circa 1960", "1960?", "unknown date", "Hall, NYC, January 5, 1960, and May 6, 1961")
        people = ("possibly Ben Sample, piano", "Ben Sample or Carl Mock, piano", "unknown, drums", "unknown orchestra",
                  "Ben Sample, piano #1, bass", "Ben Sample, piano #1,9", "Ben Sample, imaginarium", "same rhythm section.",
                  "same session.", None)
        notes = "".join(f"<p>** {n}</p>" for n in (
            "originally released on Prestige PRLP 7001", "also scheduled on Prestige PRLP 7002", "same as Unheard Of 5",
            "part of <i>Box</i> Prestige PRLP 7003 + 2 bonus tracks", "a rumour"))
        page = catalog(*(album(f"d{i}", "D", "Blue Note BLP 9001", group("Alan Example, trumpet", d, ("1. A", "T")))
                         for i, d in enumerate(dates)),
                       *(album(f"p{i}", "P", "Prestige", group(p, DAY, ("1. A", "T"), ("B", "U")), notes, year="soon")
                         for i, p in enumerate(people)))
        albums = analyze_page(page, roles=self.roles)["albums"]
        seen = {row for row in closed_values(self.export(albums)) if row[1] is not None}
        results = self.check(albums)["results"]
        seen |= set(closed_values(self.export([with_check(a, results[a["anchor"]]) for a in albums])))
        for expected in (("date.kind", "multiple"), ("date.kind", "alternatives"), ("date.kind", "range"),
                         ("date.qualifier", "unclear"), ("date_value.season", "summer"), ("participant.certainty", "unknown"),
                         ("participant.certainty", "possible"), ("participant.review_reasons", "condition_scope"),
                         ("participant.review_reasons", "number_not_in_table"), ("related_release.kind", "bonus_tracks"),
                         ("personnel_reference.kind", "other_reference"), ("personnel_reference.status", "unresolved"),
                         ("unresolved_personnel.reason", "notation_unresolved"), ("album.review_reasons", "number_missing"),
                         ("session.review_reasons", "date_place_unseparated")):
            self.assertIn(expected, seen)

    def test_the_specification_lists_every_value(self):
        import re
        root = Path(__file__).resolve().parents[1]
        text = (root / "development/specifications/album-export.md").read_text(encoding="utf-8")
        listed = set(re.findall(r"`([a-z_]+)`", text))
        self.assertEqual({v for values in VALUES.values() for v in values} - listed, set())
        locale = json.loads((root / "jdl/web/locales/ja.json").read_text(encoding="utf-8"))
        shown = {k.removeprefix("album.reason.") for k in locale if k.startswith("album.reason.")}
        self.assertEqual(set(VALUES["album.review_reasons"]) - shown, set())

    def test_license_lines_are_read_from_the_page_and_stored(self):
        self.assertIsNone(self.page["license"])
        page = analyze_page(SAMPLE + self.FOOTER, roles=self.roles)
        expected = dict(copyright_raw=["Copyright (c) 2020 Sample Project."],
                        notice_raw="Permission is granted under the Sample License.")
        self.assertEqual(page["license"], expected)
        self.register()
        self.assertEqual(self.register(page, SAMPLE + self.FOOTER, source_id=1)["analysis_id"], 2)
        self.assertEqual((self.store.license(1), self.store.license(2)), (None, expected))


class AlbumLibraryPageTests(LibraryCase):
    def soup(self, path, status=200):
        response = self.get(path)
        self.assertEqual(response.status_code, status, path)
        return BeautifulSoup(response.data, "html.parser")

    def send(self, path, **data):
        with self.client.session_transaction(base_url=self.BASE) as session:
            data.setdefault("csrf", session["csrf"])
        return self.client.post(path, data=data, base_url=self.BASE)

    def upload(self, raw=SAMPLE, url=URL, **data):
        saved = f'<link rel="canonical" href="{url}">'.encode() + raw
        return self.send("/sources/import", pages=(BytesIO(saved), "Sample.html"), **data)

    def analyze(self, raw=SAMPLE, url=URL, **data):
        response = self.upload(raw, url, **data)
        self.assertEqual(response.status_code, 303, response.data[:300])
        return self.soup("/sources/import/review").select_one("[name=token]")["value"]

    def test_register_search_and_move_between_album_and_recording(self):
        for lang in ("ja", "en"):
            self.client.set_cookie("jdl_language", lang, domain="127.0.0.1")
            self.assertIn(translate(lang, "album.none_registered"), self.soup("/albums").get_text())
            self.soup("/sources/albums")
        token = self.analyze()  # The session source of the same address is found and compared.
        self.assertFalse(self.store.exists())
        data = dict(token=token, album_name="Sample Catalog", subject="Alan Example", preserve_original="1")
        self.assertEqual(self.send("/sources/register", **data).status_code, 409)
        self.assertFalse(self.store.exists())  # The original could not be kept, so nothing was registered.
        (self.root / "html").mkdir()
        response = self.send("/sources/register", **data)
        self.assertEqual((response.status_code, response.location), (303, "/sources/import/review"))
        self.assertEqual([p.read_bytes() for p in (self.root / "html/archive").glob("*.html")],
                         [f'<link rel="canonical" href="{URL}">'.encode() + SAMPLE])
        self.assertEqual((self.store.sources()[0]["artist_name"], self.store.sources()[0]["source_url"]), ("Alan Example", URL))
        self.assertEqual(self.send("/sources/register", token=token).status_code, 409)
        for lang in ("ja", "en"):
            self.client.set_cookie("jdl_language", lang, domain="127.0.0.1")
            row = self.soup("/sources/albums").select_one("#album-sources #source-rows tr[data-name]")
            self.assertEqual((row["data-name"], row["data-kind"], row["data-enabled"]), ("Sample Catalog", "artist", "1"))
            self.assertEqual([td.get_text(strip=True) for td in row.select("td")][:2],
                             ["Sample Catalog", translate(lang, "management.artist")])
            results = self.soup("/albums?number=PRCD&direction=desc")
            self.assertEqual(results.select_one("nav a[aria-current]")["href"], "/albums")
            detail = self.soup(results.select_one("tbody a")["href"])
            self.assertEqual(detail.select_one("nav a[aria-current]")["href"], "/albums")
            self.assertEqual(detail.select_one(".back-nav a")["href"], "/albums?number=PRCD&direction=desc")
            links = [a["href"] for a in detail.select("main table a") if a["href"].startswith("/recordings/detail")]
            self.assertEqual(len(links), 4)
            panel = self.soup(links[0]).select_one("#recording-albums")
            self.assertIn(translate(lang, "album.number_basis.row"), panel.get_text())
            self.assertIn("anchor=first", panel.select_one("a")["href"])
            self.assertIn(translate(lang, "album.number_basis.none"),
                          self.soup(links[3]).select_one("#recording-albums").get_text())
        self.assertEqual(self.paths.database_path.read_bytes(), self.original)

    def test_export_downloads_only_the_chosen_albums(self):
        self.register()
        self.register(name="Other Catalog", artist="Ben Sample", url=URL)
        before = self.state()
        page = self.soup("/albums?title=")
        boxes = [b["value"] for b in page.select("input[name=album]")]
        self.assertEqual(sorted(boxes), ["1:first", "1:second", "2:first", "2:second"])
        response = self.send("/albums/export", album=["1:second", "1:first"])
        self.assertRegex(response.headers["Content-Disposition"], r'^attachment; filename="jdl-albums-\d{8}-\d{6}\.json"$')
        document = json.loads(response.data.decode("utf-8"))
        self.assertEqual([a["album_id"] for a in document["albums"]], [URL + "#first", URL + "#second"])
        self.assertEqual((document["format"], document["format_version"]), ("jdl-album-export", "1.0"))
        self.assertEqual({k: document["checked_against"][k] for k in ("name", "url", "state")},
                         dict(name="Sample Discography", url="https://example.test/discography/", state="current"))
        self.assertNotIn(str(self.root), response.text)
        single = self.soup("/albums/detail?analysis=1&anchor=second").select_one("form input[name=album]")["value"]
        response = self.send("/albums/export", album=single)
        self.assertIn('filename="jdl-albums-second-', response.headers["Content-Disposition"])
        self.assertEqual(len(json.loads(response.data)["albums"]), 1)
        for data, status in ((dict(), 400), (dict(album=["1:first", "2:first"]), 409), (dict(album="9:first"), 409),
                             (dict(album="1:absent"), 404), (dict(album="first"), 400),
                             (dict(album="1:first", csrf="wrong"), 400)):
            with self.subTest(data):
                refused = self.send("/albums/export", **data)
                self.assertEqual((refused.status_code, refused.headers.get("Content-Disposition")), (status, None))
        self.assertEqual(self.state(), before)
        self.store.set_enabled(1, 1, False)
        self.assertEqual(self.send("/albums/export", album="1:first").status_code, 409)

    def test_albums_without_a_session_source_are_compared_later(self):
        token = self.analyze(url="https://example.test/other/catalog/")
        self.send("/sources/register", token=token)
        self.assertEqual(self.store.sources()[0]["active"]["checks"], [])
        response = self.send("/albums/manage", action="check", source="1", revision="1", session_source=self.session_id)
        self.assertEqual(response.status_code, 303)
        self.assertEqual(self.store.sources()[0]["active"]["checks"][0]["links"], 5)
        self.soup("/sources/albums")

    def test_management(self):
        self.register()
        other = SAMPLE.replace(b"Imaginary Album", b"Renamed Album")
        token = self.analyze(other)
        self.send("/sources/register", token=token)
        self.soup("/albums/detail?analysis=2&anchor=first", 409)
        self.assertEqual(self.send("/albums/manage", action="activate", source="1", revision="1", analysis="2").status_code, 303)
        self.assertIn("Renamed Album", self.soup("/albums/detail?analysis=2&anchor=first").get_text())
        self.assertEqual(self.send("/albums/manage", action="disable", source="1", revision="1").status_code, 409)
        self.soup("/albums/delete?source=1", 409)
        self.assertEqual(self.send("/albums/manage", action="disable", source="1", revision="2").status_code, 303)
        self.soup("/albums/detail?analysis=2&anchor=first", 409)
        response = self.send("/albums/manage", action="backup")
        self.assertEqual((response.status_code, response.location), (303, "/sources/backups"))
        self.assertIn("manual-", self.soup("/sources/backups").select_one("main").get_text())
        page = self.soup("/albums/delete?source=1")
        data = {i["name"]: i.get("value", "") for i in page.select("main form input") if i["name"] != "typed_name"}
        self.assertEqual(self.send("/albums/manage", **(data | {"acknowledged": ""}), typed_name="Sample Catalog").status_code, 400)
        self.assertEqual(self.send("/albums/manage", **data, typed_name="Sample Catalog").status_code, 303)
        self.assertEqual(self.store.sources(), [])

    def test_refusals(self):
        self.register()
        before = self.state()
        for path, data in (("/albums/manage", dict(action="disable", source="1", revision="1")),
                           ("/sources/register", dict(token="x"))):
            self.assertEqual(self.send(path, csrf="wrong", **data).status_code, 400)
        self.assertEqual(self.send("/albums/manage", action="other").status_code, 400)
        for query in ("sort=x", "direction=x", "match=x", "review=x", "page=0", "page_size=7", "source=9", "source=x"):
            self.soup("/albums?" + query, 400)
        for query, status in (("", 400), ("analysis=9&anchor=first", 404), ("analysis=1&anchor=x", 404)):
            self.soup("/albums/detail?" + query, status)
        renamed = SAMPLE.replace(b"Sample Catalog", b"Another Catalog")
        self.assertEqual(self.upload(renamed, "javascript:x").status_code, 400)
        token = self.analyze(renamed, "https://example.test/other/catalog/")
        for change in (dict(album_name=""), dict(album_name="x" * 301), dict(subject="a\nb"), dict(subject_type="other")):
            data = dict(token=token, album_name="N", subject="A") | change
            self.assertEqual(self.send("/sources/register", **data).status_code, 400)
        self.assertEqual(self.state(), before)

    def test_an_unusable_album_database_does_not_stop_other_pages(self):
        self.register()
        recording = self.soup("/recordings?title=First").select_one("tbody a[href*='/recordings/detail']")["href"]
        self.store.path.write_bytes(b"damaged")
        self.soup("/sources")
        for path in ("/sources/albums", "/sources/backups"):
            self.assertIsNotNone(self.soup(path).select_one("main [role=alert]"))
        self.assertIsNotNone(self.soup(recording).select_one("#recording-albums [role=alert]"))
        self.soup("/albums?title=x", 409)
        self.assertEqual(self.store.path.read_bytes(), b"damaged")


if __name__ == "__main__":
    unittest.main()
