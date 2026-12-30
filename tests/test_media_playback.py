"""External launcher tests: no real music, network access, or app launches."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from jdl.media_research.playback import (
    LAUNCHER, SPOTIFY_PLAY, SPOTIFY_PLAYING, MediaOpenError, launch_source, playing_track,
    source_fingerprint, titles_differ,
)
import test_media_gallery as gallery_tests


def metadata(**changes):
    """What busctl prints for the track that Spotify states; invented."""
    values = {"xesam:url": "https://open.spotify.com/track/"+"A"*22, "xesam:title": "Invented Tune",
              "xesam:artist": ["Alan Example", "Ben Other"], "xesam:album": "Invented Album"}
    values |= {"xesam:"+key: value for key, value in changes.items()}
    return json.dumps(dict(type="a{sv}", data={
        key: dict(type="as" if isinstance(value, list) else "s", data=value)
        for key, value in values.items() if value is not None})).encode()


class PlayingTrackTests(unittest.TestCase):
    def setUp(self):
        self.asked = self.enterContext(patch("jdl.media_research.playback.subprocess.run"))
        self.asked.return_value.returncode = 0
        self.asked.return_value.stdout = metadata()

    def assert_reason(self, reason):
        with self.assertRaises(MediaOpenError) as caught:
            playing_track()
        self.assertEqual(caught.exception.reason, reason)

    def test_track_is_read_once_without_starting_spotify(self):
        self.assertEqual(playing_track(), dict(uri="spotify:track:"+"A"*22, title="Invented Tune",
                                               artist="Alan Example, Ben Other", album="Invented Album"))
        self.asked.assert_called_once()
        self.assertEqual(self.asked.call_args.args[0], SPOTIFY_PLAYING)
        self.assertIn("--auto-start=no", SPOTIFY_PLAYING)
        self.assertEqual(SPOTIFY_PLAYING[-1], "Metadata")
        self.assertEqual((self.asked.call_args.kwargs["shell"], self.asked.call_args.kwargs["timeout"]), (False, 5))

    def test_unusual_texts_are_only_shown_when_they_are_texts(self):
        self.asked.return_value.stdout = metadata(title=" a\n b ", artist=[1, "C"], album=5)
        self.assertEqual({k: v for k, v in playing_track().items() if k != "uri"}, dict(title="a b", artist="C", album=""))
        self.asked.return_value.stdout = metadata(title="x"*999, artist=None, album=None)
        self.assertEqual((len(playing_track()["title"]), playing_track()["artist"]), (300, ""))

    def test_other_things_than_tracks(self):
        for url in ("https://open.spotify.com/ad/"+"A"*22, "https://open.spotify.com/episode/"+"A"*22,
                    "spotify:local:a:b:c:1", "https://evil.invalid/track/"+"A"*22, "", None, 5):
            with self.subTest(url=url):
                self.asked.return_value.stdout = metadata(url=url)
                self.assert_reason("playing_not_a_track")
        for answer in (b"", b"broken", b"[]", b"{}", b'{"data": []}', b'{"data": {"xesam:url": 1}}', b"\xff"):
            with self.subTest(answer=answer):
                self.asked.return_value.stdout = answer
                self.assert_reason("playing_not_a_track")

    def test_spotify_that_does_not_answer(self):
        self.asked.return_value.returncode = 1
        self.assert_reason("playing_unavailable")
        for error, reason in ((FileNotFoundError, "playing_unsupported"), (PermissionError, "playing_unavailable"),
                              (subprocess.TimeoutExpired("busctl", 5), "playing_unavailable")):
            with self.subTest(error=error):
                self.asked.side_effect = error
                self.assert_reason(reason)

    def test_only_clearly_different_titles_are_reported(self):
        for ours, theirs in (("Invented Tune", "invented tune - Remastered 2001"), ("Invented Tune (take 2)", "Invented Tune"),
                             ("Invented Tune", "Invented Tune (feat. Ben Other)"), ("Don\u2019t Go", "Don't Go"), ("", "Tune"), ("(x)", "Tune")):
            self.assertFalse(titles_differ(ours, theirs), (ours, theirs))
        self.assertTrue(titles_differ("Invented Tune", "Another Tune"))


class PlaybackTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.launcher = self.enterContext(patch("jdl.media_research.playback.subprocess.Popen"))
        self.launcher.return_value.wait.return_value = 0
        # Spotify is not running unless a test says so; never reach the real one.
        self.asked = self.enterContext(patch("jdl.media_research.playback.subprocess.run"))
        self.asked.return_value.returncode = 1

    def assert_open(self, kind, locator, expected):
        launch_source(dict(kind=kind, locator=str(locator)))
        self.launcher.assert_called_once_with(
            [LAUNCHER, expected], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, start_new_session=True, shell=False)
        self.launcher.reset_mock()

    def assert_rejected(self, reason, kind, locator):
        with self.assertRaises(MediaOpenError) as caught:
            launch_source(dict(kind=kind, locator=str(locator)))
        self.assertEqual(caught.exception.reason, reason)
        self.launcher.assert_not_called()

    def test_local_format_headers_and_uri_escaping(self):
        # Minimal format markers only, not playable audio.
        headers = {
            "flac": b"fLaC", "WAV": b"RIFF0000WAVE",
            "mp3": b"ID3\x04" + bytes(6),
            "opus": b"OggS" + bytes(24) + b"OpusHead",
            "ogg": b"OggS" + bytes(24) + b"\x01vorbis",
            "aiff": b"FORM0000AIFF", "m4a": b"0000ftypM4A ",
            "aac": b"\xff\xf1" + bytes(5), "ape": b"MAC ",
            "wv": b"wvpk", "tta": b"TTA1",
            "wma": bytes.fromhex("3026b2758e66cf11a6d900aa0062ce6c"),
        }
        for suffix, header in headers.items():
            with self.subTest(suffix=suffix):
                path = self.root / ("試験 #;$(echo x)." + suffix)
                path.write_bytes(header)
                self.assert_open("local_file", path, path.as_uri())
                self.assertEqual(path.read_bytes(), header)

    def test_missing_directory_fifo_and_symlinks(self):
        self.assert_rejected("open_file_unavailable", "local_file", self.root/"missing.flac")
        self.assert_rejected("open_file_unavailable", "local_file", self.root)
        fifo = self.root/"fifo.flac"
        os.mkfifo(fifo)
        self.assert_rejected("open_file_unavailable", "local_file", fifo)
        path = self.root/"valid.flac"
        path.write_bytes(b"fLaC")
        link = self.root/"link.flac"
        link.symlink_to(path)
        self.assert_rejected("open_file_unavailable", "local_file", link)
        directory = self.root/"dir"
        directory.mkdir()
        (directory/"file.flac").write_bytes(b"fLaC")
        parent = self.root/"parent"
        parent.symlink_to(directory, target_is_directory=True)
        self.assert_rejected("open_file_unavailable", "local_file", parent/"file.flac")

    def test_renamed_non_audio_and_unapproved_extension(self):
        for name, body in (
            ("malicious.flac", b"[Desktop Entry]\nExec=echo"),
            ("malicious.mp3", b"#!/bin/sh\necho"),
            ("malicious.m4a", b"\x7fELF" + bytes(80)),
            ("fake.ogg", b"OggS"), ("data.desktop", b"fLaC"),
            ("empty.wav", b""),
        ):
            with self.subTest(name=name):
                path = self.root/name
                path.write_bytes(body)
                self.assert_rejected("open_unsupported_file", "local_file", path)

    def test_external_url_and_spotify_pass_single_inert_argument(self):
        for kind, locator in (
            ("external_url", "https://example.invalid/open?x=%24%28echo%29&y=1"),
            ("external_url", "http://example.invalid/path"),
            ("spotify_uri", "spotify:track:"+"A"*22),
        ):
            self.assert_open(kind, locator, locator)

    def test_running_spotify_is_asked_to_play_the_track(self):
        uri = "spotify:track:"+"A"*22
        self.asked.return_value.returncode = 0
        launch_source(dict(kind="spotify_uri", locator=uri))
        self.asked.assert_called_once()
        command = self.asked.call_args.args[0]
        self.assertEqual(command, [*SPOTIFY_PLAY, uri])
        self.assertEqual(command[-3:], ["OpenUri", "s", uri])
        self.assertIn("--auto-start=no", command)
        self.assertEqual((self.asked.call_args.kwargs["shell"], self.asked.call_args.kwargs["timeout"]), (False, 5))
        self.launcher.assert_not_called()  # The link is not opened as well.

    def test_spotify_link_is_opened_when_the_request_fails(self):
        uri = "spotify:track:"+"A"*22
        self.assert_open("spotify_uri", uri, uri)  # Not running or refused.
        for error in (FileNotFoundError, PermissionError, subprocess.TimeoutExpired("busctl", 5)):
            with self.subTest(error=error):
                self.asked.side_effect = error
                self.assert_open("spotify_uri", uri, uri)
        self.launcher.return_value.wait.return_value = 3
        with self.assertRaisesRegex(MediaOpenError, "open_failed"):
            launch_source(dict(kind="spotify_uri", locator=uri))

    def test_only_valid_spotify_tracks_reach_spotify(self):
        path = self.root/"a.flac"
        path.write_bytes(b"fLaC")
        self.assert_open("local_file", path, path.as_uri())
        self.assert_open("external_url", "https://open.spotify.com/track/"+"A"*22, "https://open.spotify.com/track/"+"A"*22)
        self.assert_rejected("open_invalid_locator", "spotify_uri", "spotify:track:bad")
        self.asked.assert_not_called()

    def test_reject_unsafe_locator_and_physical_media(self):
        for kind, locator in (
            ("local_file", "relative.flac"), ("local_file", "/tmp/../a.flac"),
            ("external_url", "file:///tmp/test"), ("external_url", "javascript:alert(1)"),
            ("external_url", "https://user:pass@example.invalid"),
            ("external_url", "https://example.invalid/\n"), ("external_url", "-option"),
            ("spotify_uri", "spotify:album:"+"A"*22), ("spotify_uri", "spotify:track:bad"),
        ):
            with self.subTest(kind=kind, locator=locator):
                self.assert_rejected("open_invalid_locator", kind, locator)
        self.assert_rejected("open_unsupported_kind", "physical", "Shelf")
        self.assert_rejected("open_unsupported_kind", "arbitrary", "anything")

    def test_early_launcher_failure_and_missing_launcher(self):
        self.launcher.return_value.wait.return_value = 3
        with self.assertRaisesRegex(MediaOpenError, "open_failed"):
            launch_source(dict(kind="external_url", locator="https://example.invalid"))
        self.launcher.side_effect = FileNotFoundError
        with self.assertRaisesRegex(MediaOpenError, "open_failed"):
            launch_source(dict(kind="external_url", locator="https://example.invalid"))

    def test_long_running_launcher_is_reaped_without_blocking(self):
        self.launcher.return_value.wait.side_effect = subprocess.TimeoutExpired(LAUNCHER, 0.4)
        with patch("jdl.media_research.playback.threading.Thread") as thread:
            launch_source(dict(kind="external_url", locator="https://example.invalid"))
            thread.assert_called_once_with(target=self.launcher.return_value.wait, daemon=True)
            thread.return_value.start.assert_called_once()


# Reuse the actual Flask fixture helpers without inheriting its test methods
# (the Stage 12-D regression tests are run separately).
class PlaybackWebTests(unittest.TestCase):
    BASE = gallery_tests.MediaWebTests.BASE
    setUp = gallery_tests.MediaWebTests.setUp
    get = gallery_tests.MediaWebTests.get
    post = gallery_tests.MediaWebTests.post
    add_link = gallery_tests.MediaWebTests.add_link

    def prepare(self):
        self.add_link()
        self.tid = self.repo.list_tracks()[0]["track_id"]
        self.link = self.repo.list_links()[0]["link_id"]
        self.mid = self.repo.create_media(self.tid, "external_url", "https://example.invalid")
        self.row = next(s for s in self.repo.list_media() if s["media_id"] == self.mid)
        self.fields = dict(media_id=str(self.mid), fingerprint=source_fingerprint(self.row))
        self.sidecar = self.repo.path.read_bytes()
        self.launcher = self.enterContext(patch("jdl.media_research.playback.subprocess.Popen"))
        self.launcher.return_value.wait.return_value = 0

    def assert_unchanged(self):
        self.assertEqual(self.repo.path.read_bytes(), self.sidecar)
        self.assertEqual(self.paths.database_path.read_bytes(), self.original)

    def test_table_buttons_appear_only_for_registered_recordings_and_stay(self):
        self.client.set_cookie("jdl_language", "ja", domain="127.0.0.1")
        pages = ("/recordings?page=1",)
        for path in pages:
            self.assertNotIn('value="stay"', self.client.get(path, base_url=self.BASE).get_data(as_text=True))
        self.prepare()
        for path in pages:
            html = self.client.get(path, base_url=self.BASE).get_data(as_text=True)
            self.assertEqual(html.count('name="back" value="stay"'), 1, path)
            self.assertNotIn("#register-source", html)
        with patch("jdl.web.media_views.launch_source") as launch:
            response = self.post("/media/open", **self.fields, back="stay")
            self.assertEqual(response.status_code, 204)
            self.assertEqual(response.data, b"")
            launch.assert_called_once()

    def test_playing_track_is_offered_in_every_source_form(self):
        from bs4 import BeautifulSoup
        self.prepare()
        for path, args, count in ((f"/media/track/{self.tid}", {}, 1 + sum(m["track_id"] == self.tid for m in self.repo.list_media())),
                                  ("/recordings/detail", self.ref, 1)):
            page = BeautifulSoup(self.get(path, query_string=args).data, "html.parser")
            boxes = page.select(".media-playing")
            self.assertEqual(len(boxes), count, path)
            for box in boxes:
                self.assertTrue(box.has_attr("hidden"))  # Shown by the script that makes it work.
                self.assertEqual((box["data-url"], box.button["type"]), ("/media/playing", "button"))
                self.assertTrue(box["data-title"])
                self.assertTrue(box.find_parent("form").select_one("[name=locator]"))

    def test_reading_the_playing_track_registers_nothing(self):
        from jdl.web.i18n import translate
        self.prepare()
        for lang in ("ja", "en"):
            self.client.set_cookie("jdl_language", lang, domain="127.0.0.1")
            with patch("jdl.media_research.playback.subprocess.run") as asked:
                asked.return_value.returncode = 0
                asked.return_value.stdout = metadata(title="<b>Invented</b> Tune")
                data = self.post("/media/playing", title="<b>Invented</b> Tune (take 2)").get_json()
                self.assertEqual((data["uri"], data["differs"]), ("spotify:track:"+"A"*22, ""))
                self.assertEqual(data["message"], translate(
                    lang, "media.playing_read", track="<b>Invented</b> Tune ／ Alan Example, Ben Other ／ Invented Album"))
                self.assertEqual(data["note"], translate(lang, "media.playing_check"))
                self.assertEqual(self.post("/media/playing", title="Other").get_json()["differs"],
                                 translate(lang, "media.playing_differs", title="Other"))
                asked.return_value.returncode = 1
                self.assertEqual(self.post("/media/playing", title="").get_json(),
                                 dict(message=translate(lang, "media.playing_unavailable")))
        self.launcher.assert_not_called()
        self.assert_unchanged()

    def test_playing_track_is_read_only_for_a_local_form(self):
        self.prepare()
        with patch("jdl.media_research.playback.subprocess.run") as asked:
            self.assertEqual(self.get("/media/playing").status_code, 405)
            good = dict(csrf="fixture-token", title="T")
            for path, data, extra in (("/media/playing", dict(title="T"), {}), ("/media/playing", dict(good, csrf="x"), {}),
                                      ("/media/playing?a=1", good, {}), ("/media/playing", dict(good, a="1"), {}),
                                      ("/media/playing", dict(good, title=["a", "b"]), {}), ("/media/playing", dict(csrf="fixture-token"), {}),
                                      ("/media/playing", good, dict(environ_overrides={"REMOTE_ADDR": "192.0.2.1"}))):
                self.assertEqual(self.client.post(path, base_url=self.BASE, data=data, **extra).status_code, 400, (path, data))
            asked.assert_not_called()

    def test_track_lists_open_without_moving_the_page(self):
        self.prepare()
        edition_id = self.repo.list_editions()[0]["edition_id"]
        self.client.set_cookie("jdl_language", "ja", domain="127.0.0.1")
        html = self.client.get(f"/media/edition/{edition_id}", base_url=self.BASE).get_data(as_text=True)
        self.assertEqual(html.count('action="/media/open"'), 1)
        self.assertIn('name="back" value="stay"', html)
        with patch("jdl.web.media_views.launch_source") as launch:
            response = self.post("/media/open", **self.fields, back="stay")
            self.assertEqual((response.status_code, response.data, response.location), (204, b"", None))
            launch.assert_called_once()
            self.assertEqual(self.post("/media/open", **self.fields, back="https://example.invalid").status_code, 400)
            launch.assert_called_once()
        loose = self.repo.create_track("Loose")
        self.repo.create_media(loose, "external_url", "https://example.invalid/loose")
        html = self.client.get("/media", base_url=self.BASE).get_data(as_text=True)
        self.assertEqual(html.count('action="/media/open"'), 1)
        self.assertIn('name="back" value="stay"', html)
        # A problem is still explained, on the page of the track.
        response = self.post("/media/open", **(self.fields | {"fingerprint": "0" * 64}), back="stay")
        self.assertEqual((response.status_code, response.location), (303, f"/media/track/{self.tid}"))
        self.assertIn('role="status"', self.get(response.location).get_data(as_text=True))
        self.launcher.assert_not_called()

    def test_track_and_recording_forms_and_redirects(self):
        self.prepare()
        for lang in ("ja", "en"):
            self.client.set_cookie("jdl_language", lang, domain="127.0.0.1")
            for path, args in ((f"/media/track/{self.tid}", {}), ("/recordings/detail", self.ref)):
                response = self.get(path, query_string=args)
                self.assertEqual(response.status_code, 200)
                html = response.get_data(as_text=True)
                # The recording page offers the source at the top, in the list below
                # and in its row of the same-session table.
                self.assertEqual(html.count('action="/media/open"'), 3 if path == "/recordings/detail" else 1)
                self.assertIn(self.fields["fingerprint"], html)
                self.assertIn("リンクを開く" if lang=="ja" else "Open link", html)
        self.launcher.assert_not_called()
        response = self.post("/media/open", **self.fields)
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.location, f"/media/track/{self.tid}")
        self.assertIn("external app open was requested", self.get(response.location).get_data(as_text=True))
        response = self.post("/media/open", **self.fields, link_id=str(self.link))
        self.assertEqual(response.status_code, 303)
        self.assertTrue(response.location.startswith("/recordings/detail?"))
        self.assertEqual(self.get(response.location).status_code, 200)
        self.assertEqual(self.launcher.call_count, 2)
        self.assert_unchanged()

    def test_get_csrf_remote_query_and_arbitrary_form_rejected(self):
        self.prepare()
        self.assertEqual(self.get("/media/open").status_code, 405)
        for path, data, kwargs in (
            ("/media/open", self.fields, {}),
            ("/media/open", dict(csrf="fixture-token", **self.fields),
             dict(environ_overrides={"REMOTE_ADDR":"192.0.2.1"})),
            ("/media/open?locator=https://example.invalid", dict(csrf="fixture-token", **self.fields), {}),
            ("/media/open", dict(csrf="fixture-token", locator="https://example.invalid", **self.fields), {}),
            ("/media/open", dict(csrf="fixture-token", media_id=[str(self.mid), "2"],
                                 fingerprint=self.fields["fingerprint"]), {}),
        ):
            response = self.client.post(path, base_url=self.BASE, data=data, **kwargs)
            self.assertEqual(response.status_code, 400, response.get_data(as_text=True))
        self.launcher.assert_not_called()
        self.assert_unchanged()

    def test_missing_and_wrong_link_id_cannot_open(self):
        self.prepare()
        self.assertEqual(self.post("/media/open", **(self.fields | {"media_id":"999"})).status_code, 404)
        tid2 = self.repo.create_track("Other track")
        mid2 = self.repo.create_media(tid2, "external_url", "https://example.invalid")
        row2 = next(s for s in self.repo.list_media() if s["media_id"] == mid2)
        self.assertEqual(self.post("/media/open", media_id=str(mid2), fingerprint=source_fingerprint(row2),
                                   link_id=str(self.link)).status_code, 400)
        self.launcher.assert_not_called()

    def test_stale_form_and_physical_rejection(self):
        self.prepare()
        self.client.set_cookie("jdl_language","en",domain="127.0.0.1")
        self.repo.update_media(self.mid, locator="https://example.invalid/changed")
        response = self.post("/media/open", **self.fields)
        self.assertEqual(response.status_code, 303)
        self.assertIn("registered source changed", self.get(response.location).get_data(as_text=True))
        row = next(s for s in self.repo.list_media() if s["kind"] == "physical")
        response = self.post("/media/open", media_id=str(row["media_id"]), fingerprint=source_fingerprint(row))
        self.assertEqual(response.status_code, 303)
        self.assertIn("cannot be opened", self.get(response.location).get_data(as_text=True))
        self.launcher.assert_not_called()

    def test_missing_file_is_reported_without_modification(self):
        self.prepare()
        self.client.set_cookie("jdl_language","en",domain="127.0.0.1")
        missing = self.root/"missing.flac"
        self.repo.update_media(self.mid, kind="local_file", locator=str(missing))
        row = next(s for s in self.repo.list_media() if s["media_id"] == self.mid)
        before = self.repo.path.read_bytes()
        response = self.post("/media/open", media_id=str(self.mid), fingerprint=source_fingerprint(row))
        self.assertEqual(response.status_code, 303)
        self.assertIn("file is missing", self.get(response.location).get_data(as_text=True))
        self.launcher.assert_not_called()
        self.assertFalse(missing.exists())
        self.assertEqual(self.repo.path.read_bytes(), before)
        self.assertEqual(self.paths.database_path.read_bytes(),self.original)


if __name__ == "__main__":
    unittest.main()
