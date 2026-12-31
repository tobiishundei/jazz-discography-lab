from contextlib import closing
from flask import Blueprint, current_app, render_template, abort
from jdl.storage import connect_database

bp = Blueprint("web", __name__)
from jdl.search.matching import normalized, personnel_matches
import json


def home_overview(conn):
    registered = enabled = sessions = recordings = 0
    names = set()
    for active, session_count, recording_count, personnel in conn.execute(
        "SELECT COALESCE(m.is_enabled,1), "
        "json_array_length(d.payload, '$.sessions'), "
        "json_array_length(d.payload, '$.recordings'), "
        "json_extract(d.payload, '$.personnel_segments') "
        "FROM source_documents s JOIN common_json_documents d "
        "ON d.common_json_document_id=s.active_common_json_document_id "
        "AND d.source_document_id=s.source_document_id "
        "LEFT JOIN source_management m ON m.source_document_id=s.source_document_id"
    ):
        registered += 1
        if not active:
            continue
        enabled += 1
        sessions += session_count
        recordings += recording_count
        for row in json.loads(personnel):
            names.update(normalized(g['name']) for g in
                         personnel_matches(row, None, None, 'exact') if g['name'])
    return dict(registered=registered, enabled=enabled, disabled=registered-enabled,
                sessions=sessions, recordings=recordings, personnel=len(names))


@bp.get("/")
def home():
    with closing(connect_database(current_app.config["DATABASE"], read_only=True)) as conn:
        conn.execute("PRAGMA query_only = ON")
        conn.execute("BEGIN")
        overview = home_overview(conn)
    from .home_views import library_counts
    return render_template("home.html", overview=overview, library=library_counts())


@bp.get("/<section>")
def pending(section):
    if section in CONFIG:
        return search_view(section)
    labels = {"sessions": "セッション", "recordings": "録音曲", "personnel": "演奏者", "sources": "資料管理"}
    if section not in labels:
        abort(404)
    return render_template("home.html", pending=labels[section])


from .search_views import CONFIG, search_view, detail_view
from .guide_views import guide
bp.add_url_rule('/guide', view_func=guide, methods=['GET'])


@bp.get('/search/<section>')
def search_page(section):
    if section not in CONFIG:
        abort(404)
    return search_view(section)


@bp.get('/<section>/detail')
def detail_page(section):
    if section not in CONFIG:
        abort(404)
    return detail_view(section)


from .management_views import (sources_view, activate_view,
                               open_html_folder_view, open_archive_folder_view,
                               progress_view, progress_result_view)

bp.add_url_rule('/sources', view_func=sources_view, methods=['GET'])
bp.add_url_rule('/sources/open-html-folder', view_func=open_html_folder_view, methods=['POST'])
bp.add_url_rule('/sources/open-archive-folder', view_func=open_archive_folder_view, methods=['POST'])
bp.add_url_rule('/sources/progress/<key>', view_func=progress_view, methods=['GET'])
bp.add_url_rule('/sources/progress/<key>/result', view_func=progress_result_view, methods=['GET'])
bp.add_url_rule('/sources/activate', view_func=activate_view, methods=['POST'])

from .import_views import import_view, analyze_view, review_view, register_view
bp.add_url_rule('/sources/import', view_func=import_view, methods=['GET'])
bp.add_url_rule('/sources/import', view_func=analyze_view, methods=['POST'])
bp.add_url_rule('/sources/import/review', endpoint='import_review', view_func=review_view, methods=['GET'])
bp.add_url_rule('/sources/register', view_func=register_view, methods=['POST'])

from .metadata_views import metadata_view, enabled_view
bp.add_url_rule("/sources/metadata", view_func=metadata_view, methods=["GET", "POST"])

bp.add_url_rule("/sources/enabled", view_func=enabled_view, methods=["POST"])

from .backup_views import backup_view, backups_view, delete_view, full_backup_view
bp.add_url_rule("/sources/backups", view_func=backups_view, methods=["GET"])
bp.add_url_rule("/sources/backup", view_func=backup_view, methods=["POST"])
bp.add_url_rule("/sources/backup/all", view_func=full_backup_view, methods=["POST"])
bp.add_url_rule("/sources/delete", view_func=delete_view, methods=["POST"])

from .dictionary_views import dictionary_view, dictionary_export
bp.add_url_rule('/dictionaries/roles', view_func=dictionary_view, methods=['GET', 'POST'])
bp.add_url_rule('/dictionaries/roles/export', view_func=dictionary_export, methods=['GET'])

from .review_views import review_view
bp.add_url_rule('/reviews', view_func=review_view, methods=['GET'])
from .dictionary_views import dictionary_import
bp.add_url_rule('/dictionaries/roles/import', view_func=dictionary_import, methods=['GET','POST'])

# Separate endpoints prevent cross-dictionary mutations and import commits.
bp.add_url_rule('/dictionaries/modifiers', endpoint='modifier_dictionary_view', view_func=dictionary_view, defaults={'kind': 'modifiers'}, methods=['GET', 'POST'])
bp.add_url_rule('/dictionaries/modifiers/export', endpoint='modifier_dictionary_export', view_func=dictionary_export, defaults={'kind': 'modifiers'}, methods=['GET'])
bp.add_url_rule('/dictionaries/modifiers/import', endpoint='modifier_dictionary_import', view_func=dictionary_import, defaults={'kind': 'modifiers'}, methods=['GET', 'POST'])

# Scope is fixed by the endpoint; shared import/export retain both modifier scopes.
bp.add_url_rule('/dictionaries/modifiers/person', endpoint='person_modifier_dictionary_view', view_func=dictionary_view, defaults={'kind': 'modifiers', 'scope': 'person'}, methods=['GET', 'POST'])

from .media_views import (media_library, media_edition, media_track, media_gallery,
                          media_link, media_action, media_image, media_open, media_playing,
                          media_bulk_sources, media_edition_tracks, media_edition_delete)
bp.add_url_rule('/media', view_func=media_library, methods=['GET'])
bp.add_url_rule('/media/gallery', view_func=media_gallery, methods=['GET'])
bp.add_url_rule('/media/edition/<int:edition_id>', view_func=media_edition, methods=['GET'])
bp.add_url_rule('/media/edition/<int:edition_id>/sources', view_func=media_bulk_sources, methods=['GET', 'POST'])
bp.add_url_rule('/media/edition/<int:edition_id>/tracks', view_func=media_edition_tracks, methods=['GET', 'POST'])
bp.add_url_rule('/media/edition/<int:edition_id>/delete', view_func=media_edition_delete, methods=['GET', 'POST'])
bp.add_url_rule('/media/track/<int:track_id>', view_func=media_track, methods=['GET'])
bp.add_url_rule('/media/link', view_func=media_link, methods=['GET','POST'])
bp.add_url_rule('/media/open', view_func=media_open, methods=['POST'])
bp.add_url_rule('/media/playing', view_func=media_playing, methods=['POST'])
bp.add_url_rule('/media/action', view_func=media_action, methods=['POST'])
bp.add_url_rule('/media/image/<int:artwork_id>', view_func=media_image, methods=['GET'])

from .carry_over_views import carry_over
bp.add_url_rule('/media/carry-over', view_func=carry_over, methods=['GET', 'POST'])

from .album_views import album_preview, album_preview_detail
bp.add_url_rule('/albums/preview', view_func=album_preview, methods=['GET'])
bp.add_url_rule('/albums/preview/<int:position>', view_func=album_preview_detail, methods=['GET'])
from .album_library_views import album_sources_view
bp.add_url_rule('/sources/albums', view_func=album_sources_view, methods=['GET'])
from .album_library_views import album_search, album_detail, album_manage, album_delete
bp.add_url_rule('/albums', view_func=album_search, methods=['GET'])
bp.add_url_rule('/albums/detail', view_func=album_detail, methods=['GET'])
from .album_edition_views import album_edition, edition_action
bp.add_url_rule('/albums/edition', view_func=album_edition, methods=['GET', 'POST'])
bp.add_url_rule('/albums/edition/action', view_func=edition_action, methods=['POST'])
bp.add_url_rule('/albums/manage', view_func=album_manage, methods=['POST'])
bp.add_url_rule('/albums/delete', view_func=album_delete, methods=['GET'])

from .recording_note_views import (recording_note, recording_note_action, recording_note_add, recording_note_delete,
                                   recording_note_edit, recording_note_export, recording_note_new,
                                   recording_note_track, recording_notes)
bp.add_url_rule('/recording-notes', view_func=recording_notes, methods=['GET'])
bp.add_url_rule('/recording-notes/new', view_func=recording_note_new, methods=['GET', 'POST'])
bp.add_url_rule('/recording-notes/add', view_func=recording_note_add, methods=['GET', 'POST'])
bp.add_url_rule('/recording-notes/action', view_func=recording_note_action, methods=['POST'])
bp.add_url_rule('/recording-notes/track', view_func=recording_note_track, methods=['POST'])
bp.add_url_rule('/recording-notes/export', view_func=recording_note_export, methods=['POST'])
bp.add_url_rule('/recording-notes/<int:note_id>', view_func=recording_note, methods=['GET'])
bp.add_url_rule('/recording-notes/<int:note_id>/edit', view_func=recording_note_edit, methods=['GET', 'POST'])
bp.add_url_rule('/recording-notes/<int:note_id>/delete', view_func=recording_note_delete, methods=['GET', 'POST'])

from .note_compare_views import note_compare, note_merge
bp.add_url_rule('/recording-notes/compare', view_func=note_compare, methods=['GET', 'POST'])
bp.add_url_rule('/recording-notes/<int:note_id>/merge', view_func=note_merge, methods=['GET', 'POST'])
