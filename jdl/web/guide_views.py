"""The page that shows which menus to use, in which order, for each purpose."""
from contextlib import closing

from flask import current_app, render_template, url_for
from markupsafe import Markup, escape

from jdl.album_research.library import AlbumLibraryError
from jdl.storage import connect_database
from .album_library_views import library
from .i18n import CATALOGS, t, ui_language

# Names in the steps come from the captions of the screens themselves, so a
# renamed button is renamed here too. name: (caption, endpoint, endpoint values)
SCREENS = {
    "sources": ("nav.sources", "web.sources_view", {}),
    "import": ("import.title", "web.import_view", {}),
    "backups": ("management.tab_backups", "web.backups_view", {}),
    "recordings": ("nav.recordings", "web.pending", {"section": "recordings"}),
    "people": ("nav.musicians", "web.pending", {"section": "personnel"}),
    "albums": ("nav.albums", "web.album_search", {}),
    "releases": ("media.gallery", "web.media_gallery", {}),
    "arrange": ("media.library", "web.media_library", {}),
    "notes": ("recording_note.title", "web.recording_notes", {}),
    "reviews": ("review.title", "web.review_view", {}),
    "dictionaries": ("nav.dictionaries", "web.dictionary_view", {}),
    "carry": ("media.carry_title", "web.carry_over", {}),
}
BUTTONS = {
    "analyze": "management.analyze_and_review",
    "register": "import.register",
    "back": "media.back_search",
    "add_audio": "media.register_source",
    "playing": "media.playing_button",
    "as_release": "album.edition.title",
    "track_urls": "media.bulk_title",
    "add_note": "recording_note.add_title",
    "compare": "note_compare.title",
    "conclusions": "recording_note.edit",
    "backup_all": "management.full_backup",
    "keep": "guide.keep",
}
# (flow, icon, number of steps, note under the steps)
FLOWS = (("import", "file-up", 4, "home.guide_import_body"), ("search", "recording", 4, None),
         ("listen", "list-music", 3, None), ("releases", "release", 4, None),
         ("notes", "notebook", 3, None), ("improve", "book", 4, None), ("keep", "backup", 3, None))
TERMS = (("nav.recordings", "recording", "stated"), ("nav.sessions", "session", "stated"),
         ("nav.albums", "album", "stated"), ("media.edition", "edition", "own"),
         ("recording_note.title", "note", "own"))


def _nothing_registered():
    with closing(connect_database(current_app.config["DATABASE"], read_only=True)) as db:
        if db.execute("SELECT 1 FROM source_documents LIMIT 1").fetchone():
            return False
    try:
        return not library().sources()
    except (AlbumLibraryError, OSError, ValueError):
        current_app.logger.warning("Album library unavailable", exc_info=True)
        return False


def guide():
    names = {name: Markup('<a href="{}">{}</a>').format(url_for(endpoint, **values), t(caption))
             for name, (caption, endpoint, values) in SCREENS.items()}
    names |= {name: Markup("<strong>{}</strong>").format(t(caption)) for name, caption in BUTTONS.items()}
    catalog = CATALOGS[ui_language()]
    flows = [dict(title=t(f"guide.{flow}"), icon=icon, note=note,
                  steps=[escape(catalog[f"guide.{flow}_{step}"]).format(**names) for step in range(1, count + 1)])
             for flow, icon, count, note in FLOWS]
    return render_template("guide.html", flows=flows, terms=TERMS, first=_nothing_registered())
