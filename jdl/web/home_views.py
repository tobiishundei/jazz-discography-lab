"""Counts of the two libraries kept beside the session database."""
from flask import current_app

from jdl.album_research.library import AlbumLibraryError
from jdl.media_research import RecordingNotes
from jdl.media_research.gallery import media_snapshot
from .album_library_views import library
from .media_views import ERRORS, repo


def library_counts():
    """None stands for a library that cannot be read; the home page is shown anyway."""
    counts = dict(album_registered=None, album_sources=None, albums=None, editions=None, media_sources=None, recording_notes=None)
    try:
        registered = library().sources()
        enabled = [source for source in registered if source["is_enabled"]]
        counts.update(album_registered=len(registered), album_sources=len(enabled), albums=sum(source["active"]["albums"] for source in enabled))
    except (AlbumLibraryError, OSError, ValueError):
        current_app.logger.warning("Album library unavailable", exc_info=True)
    try:
        data = media_snapshot(repo())
        counts.update(editions=len(data["editions"]), media_sources=len(data["media_sources"]),
                      recording_notes=RecordingNotes(repo()).count())
    except ERRORS:
        current_app.logger.warning("Media library unavailable", exc_info=True)
    return counts
