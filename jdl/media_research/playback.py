"""Explicit handoff of registered audio references to the Linux desktop.

No player, download, server-side streaming, or file modification is implemented.
"""
import hashlib
import json
import os
import re
import unicodedata
from pathlib import Path
import stat
import subprocess
import threading

from jdl.paths import validate_local_path
from .repository import _spotify_track_uri, validate_locator
from .database import MediaResearchError


OPENABLE_KINDS = frozenset(("local_file", "external_url", "spotify_uri"))
LAUNCHER = "/usr/bin/xdg-open"
# Reach a running Spotify through MPRIS on the session bus; never start it this way.
_BUS = ("/usr/bin/busctl", "--user", "--auto-start=no", "--timeout=3")
_SPOTIFY = ("org.mpris.MediaPlayer2.spotify", "/org/mpris/MediaPlayer2", "org.mpris.MediaPlayer2.Player")
SPOTIFY_PLAY = (*_BUS, "call", *_SPOTIFY, "OpenUri", "s")
SPOTIFY_PLAYING = (*_BUS, "--json=short", "get-property", *_SPOTIFY, "Metadata")


class MediaOpenError(MediaResearchError):
    """A stable locale key, without exposing OS error details."""
    def __init__(self, reason):
        self.reason = reason
        super().__init__(reason)


def source_fingerprint(source):
    """Prevent launching a different locator from a stale rendered form."""
    data = [source[k] for k in ("media_id", "track_id", "kind", "locator", "updated_at")]
    return hashlib.sha256(json.dumps(data, ensure_ascii=True).encode("ascii")).hexdigest()


def _audio_header(suffix, head):
    """Conservative format identification, not a complete audio decoder."""
    if suffix == ".flac":
        return head.startswith(b"fLaC")
    if suffix in (".wav", ".wave"):
        return head[:4] in (b"RIFF", b"RF64", b"BW64") and head[8:12] == b"WAVE"
    if suffix in (".aiff", ".aif", ".aifc"):
        return head[:4] == b"FORM" and head[8:12] in (b"AIFF", b"AIFC")
    if suffix in (".ogg", ".oga", ".opus"):
        return head.startswith(b"OggS") and any(
            marker in head for marker in (b"OpusHead", b"\x01vorbis", b"\x7fFLAC", b"Speex   "))
    if suffix == ".mp3":
        return (head.startswith(b"ID3") and len(head) >= 10 and head[3] in (2, 3, 4)
                or len(head) >= 4 and head[0] == 0xff and head[1] & 0xe0 == 0xe0
                and head[1] & 0x18 != 0x08 and head[1] & 0x06 != 0
                and head[2] & 0xf0 not in (0, 0xf0) and head[2] & 0x0c != 0x0c)
    if suffix in (".m4a", ".m4b", ".alac"):
        return head[4:8] == b"ftyp" and any(
            head[offset:offset+4] in (b"M4A ", b"M4B ", b"mp42", b"mp41", b"isom", b"iso2")
            for offset in (8, *range(16, min(len(head), 64), 4)))
    if suffix == ".aac":
        return len(head) >= 7 and head[0] == 0xff and head[1] & 0xf6 == 0xf0
    if suffix == ".wma":
        return head.startswith(bytes.fromhex("3026b2758e66cf11a6d900aa0062ce6c"))
    if suffix == ".ape":
        return head.startswith(b"MAC ")
    if suffix == ".wv":
        return head.startswith(b"wvpk")
    if suffix == ".tta":
        return head.startswith(b"TTA1")
    return False


def _local_target(locator):
    path = Path(locator)
    try:
        validate_local_path(path)
        # O_NONBLOCK prevents a replaced FIFO from blocking this request.
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise MediaOpenError("open_file_unavailable")
            head = os.read(fd, 256)
        finally:
            os.close(fd)
    except (OSError, ValueError) as exc:
        raise MediaOpenError("open_file_unavailable") from exc
    if not _audio_header(path.suffix.casefold(), head):
        raise MediaOpenError("open_unsupported_file")
    return path.as_uri()


def _play_in_spotify(uri):
    """Whether a running Spotify accepted the track.

    Opening the link alone does not replace the playing track in the Snap package.
    False (not running, refused, or no session bus) leaves the link as the fallback.
    """
    try:
        return subprocess.run([*SPOTIFY_PLAY, uri], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=5, shell=False).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _shown(value):
    """One line of text that Spotify states about the track, for display only."""
    if isinstance(value, list):
        value = ", ".join(v for v in value if isinstance(v, str))
    return " ".join(value.split())[:300] if isinstance(value, str) else ""


def playing_track():
    """The Spotify track that is playing or paused now, read once on request.

    Nothing is stored and nothing leaves this computer.
    """
    try:
        answer = subprocess.run(SPOTIFY_PLAYING, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, timeout=5, shell=False)
    except FileNotFoundError as exc:
        raise MediaOpenError("playing_unsupported") from exc
    except (OSError, subprocess.SubprocessError) as exc:
        raise MediaOpenError("playing_unavailable") from exc
    if answer.returncode != 0:
        raise MediaOpenError("playing_unavailable")
    try:
        data = {name: value["data"] for name, value in json.loads(answer.stdout)["data"].items()}
        # Advertisements, podcasts and local files have other addresses.
        uri = _spotify_track_uri(data["xesam:url"])
    except (KeyError, TypeError, ValueError, AttributeError, MediaResearchError) as exc:
        raise MediaOpenError("playing_not_a_track") from exc
    return dict(uri=uri, title=_shown(data.get("xesam:title")), artist=_shown(data.get("xesam:artist")),
                album=_shown(data.get("xesam:album")))


def titles_differ(ours, theirs):
    """Whether two titles clearly differ; additions such as "(take 2)" or "- Remastered" do not count."""
    def plain(text):
        text = re.sub(r"\([^()]*\)|\[[^\[\]]*\]", " ", text or "")
        return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())
    ours, theirs = plain(ours), plain(theirs)
    return bool(ours and theirs) and not (ours.startswith(theirs) or theirs.startswith(ours))


def launch_source(source):
    """Request an external open; success is not confirmation of playback."""
    kind = source["kind"]
    if kind not in OPENABLE_KINDS:
        raise MediaOpenError("open_unsupported_kind")
    try:
        locator = validate_locator(kind, source["locator"])
    except MediaResearchError as exc:
        raise MediaOpenError("open_invalid_locator") from exc
    if kind == "spotify_uri" and _play_in_spotify(locator):
        return
    target = _local_target(locator) if kind == "local_file" else locator
    try:
        # Match the existing local folder launcher. No shell or custom commands.
        child = subprocess.Popen([LAUNCHER, target], stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 start_new_session=True, shell=False)
        try:
            if child.wait(timeout=0.4) != 0:
                raise MediaOpenError("open_failed")
        except subprocess.TimeoutExpired:
            threading.Thread(target=child.wait, daemon=True).start()
    except (OSError, ValueError) as exc:
        raise MediaOpenError("open_failed") from exc
