"""External launcher tests: no real music, network access, or app launches."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from jdl.media_research.playback import (
    LAUNCHER, SPOTIFY_PLAY, MediaOpenError, launch_source, source_fingerprint,
)
import test_media_gallery as gallery_tests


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

    def test_edition_list_opens_and_returns_to_the_edition(self):
        self.prepare()
        track_id = self.tid
        edition_id = self.repo.list_editions()[0]["edition_id"]
        self.client.set_cookie("jdl_language", "ja", domain="127.0.0.1")
        html = self.client.get(f"/media/edition/{edition_id}", base_url=self.BASE).get_data(as_text=True)
        self.assertIn(f'id="track-{track_id}"', html)
        self.assertIn('name="back" value="edition"', html)
        with patch("jdl.web.media_views.launch_source") as launch:
            response = self.post("/media/open", **self.fields, back="edition")
            self.assertEqual(response.status_code, 303)
            self.assertTrue(response.location.endswith(f"/media/edition/{edition_id}#track-{track_id}"))
            launch.assert_called_once()
            self.assertEqual(self.post("/media/open", **self.fields, back="https://example.invalid").status_code, 400)
            launch.assert_called_once()
            response = self.post("/media/open", **self.fields, back="library")
            self.assertEqual(response.status_code, 303)
            self.assertTrue(response.location.endswith("/media"))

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
