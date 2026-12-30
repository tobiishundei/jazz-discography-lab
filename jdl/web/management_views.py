from .i18n import t
"""Explicit local source management; uploaded HTML is never served."""
from contextlib import closing
from pathlib import Path
import re
from functools import wraps
import json
import subprocess
import threading
import unicodedata
import secrets
from urllib.parse import urlsplit
from werkzeug.exceptions import HTTPException

from flask import abort, current_app, g, jsonify, render_template, request, session, url_for
from jdl.source_archive import archive_status, local_directory
from common_json.source_config import SourceConfig
from jdl.storage import (list_sources, list_snapshots, list_documents,
                         activate_document, ManagementError, connect_database)


def csrf_token():
    if 'csrf' not in session:
        session['csrf'] = secrets.token_hex(32)
    return session['csrf']


def require_csrf():
    if not secrets.compare_digest(session.get('csrf', ''), request.form.get('csrf', '')) or not session.get('csrf'):
        abort(400)


def safe_url(value):
    try:
        parsed = urlsplit(value or '')
        return value if parsed.scheme in ('http', 'https') and parsed.hostname and not parsed.username and not parsed.password and '\\' not in value and not any(ord(c) < 33 for c in value) else None
    except ValueError:
        return None


def db():
    return current_app.config['DATABASE']


def sources_view():
    rows = list_sources(db())
    with closing(connect_database(db(), read_only=True)) as conn:
        stats = {r[0]: r[1:] for r in conn.execute("SELECT s.source_document_id, json_extract(d.payload, '$.subjects[0].subject_type'), json_extract(d.payload, '$.subjects[0].name_raw'), json_array_length(d.payload, '$.sessions'), json_array_length(d.payload, '$.recordings') FROM source_documents s JOIN common_json_documents d ON d.common_json_document_id=s.active_common_json_document_id AND d.source_document_id=s.source_document_id")}
    for row in rows:
        row['url'] = safe_url(row['source_url'])
        row['snapshots'] = list_snapshots(db(), row['source_document_id'])
        for snapshot in row['snapshots']:
            snapshot['archive_status'] = archive_status(current_app.config['APP_PATHS'].html_root,
                                                        snapshot['content_sha256'], snapshot['content_size_bytes'])
        row['documents'] = list_documents(db(), row['source_document_id'])
        row['kind'], row['subject'], row['sessions'], row['recordings'] = stats[row['source_document_id']]
        from .metadata_views import apply_display
        apply_display(db(), row)
        row['url'] = safe_url(row['source_url'])
    rows.sort(key=lambda row: (row['name'].casefold(), row['source_document_id']))
    return render_template('sources.html', rows=rows, csrf=csrf_token())


def _return_page():
    """The source management tab an operation was started from."""
    if request.path.startswith('/sources/backup'):
        return url_for('web.backups_view')
    if request.path.startswith('/albums/'):
        return url_for('web.album_sources_view')
    return url_for('web.sources_view')


def message(text, status=200, code=None):
    return _operation_result('management_result.html', status, message=text, code=code, back=_return_page())


def slug(value):
    ascii_name = unicodedata.normalize('NFKD', value).encode('ascii', 'ignore').decode().lower()
    return re.sub(r'[^a-z0-9]+', '-', ascii_name).strip('-')[:100].rstrip('-')


def registered_config(source_id, filename):
    with closing(connect_database(db())) as conn:
        row = conn.execute("SELECT s.source_document_key, s.name, s.source_url, json_extract(d.payload, '$.subjects') FROM source_documents s JOIN common_json_documents d ON d.common_json_document_id=s.active_common_json_document_id AND d.source_document_id=s.source_document_id WHERE s.source_document_id=?", (source_id,)).fetchone()
    if row is None:
        raise ValueError('Unknown source')
    subjects = json.loads(row[3])
    if len(subjects) != 1 or not safe_url(row[2]):
        raise ValueError('Unsupported source metadata')
    subject = subjects[0]
    return SourceConfig(row[0], row[0], row[1], subject['subject_key'], subject['name_raw'], subject['subject_type'], Path(filename), row[2])


def open_html_folder_view():
    return _open_source_folder(archive=False)


def open_archive_folder_view():
    return _open_source_folder(archive=True)


def _open_source_folder(*, archive):
    """Accept only a local, explicit request; the client never supplies a path."""
    require_csrf()
    if (request.remote_addr != '127.0.0.1' or request.args or request.files
            or set(request.form) != {'csrf'} or len(request.form.getlist('csrf')) != 1):
        abort(400)
    paths = current_app.config['APP_PATHS']
    try:
        if paths.html_root != paths.library_root / 'html':
            raise ValueError('Unexpected HTML root')
        target = paths.html_root / 'archive' if archive else paths.html_root
        with local_directory(target):
            child = subprocess.Popen(['/usr/bin/xdg-open', str(target)],
                                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, start_new_session=True)
        try:
            if child.wait(timeout=0.4) != 0:
                raise OSError('Folder launcher failed')
        except subprocess.TimeoutExpired:
            # Some desktop launchers wait for the file manager to close.
            # Reap the process without blocking the Web UI.
            threading.Thread(target=child.wait, daemon=True).start()
    except (OSError, ValueError):
        return jsonify(message=t('management.folder_open_failed')), 409
    return jsonify(message=t('management.folder_open_requested'))


def _progress_registry():
    return current_app.extensions['jdl_progress']


def _local_owner():
    if request.remote_addr != '127.0.0.1' or not session.get('csrf'):
        abort(400)
    return session['csrf']


def _operation(kind):
    """Guard both ordinary HTML forms and enhanced submissions in one place."""
    def decorate(view):
        @wraps(view)
        def run():
            supplied = request.headers.get('X-JDL-Progress-ID')
            tracked = supplied is not None
            try:
                require_csrf()
                owner = _local_owner()
            except HTTPException as exc:
                if tracked and exc.code in (400, 413):
                    return jsonify(accepted=False, reason='too_large' if exc.code == 413 else 'invalid'), exc.code
                raise
            registry = _progress_registry()
            key = supplied if tracked else secrets.token_hex(16)
            reason = registry.begin(key, owner, kind, tracked=tracked)
            if reason:
                status = 400 if reason == 'invalid' else 409
                if tracked:
                    return jsonify(accepted=False, reason=reason), status
                return message(t('management.progress_' + reason), status)
            g.source_operation = (registry, key, tracked)
            g.source_result = None
            def notify(stage, *, skip=False):
                registry.stage(key, stage, skip=skip)
            try:
                response = current_app.make_response(view(notify))
                state = 'completed' if response.status_code < 400 else 'failed'
                # A result descriptor is recorded before rendering. Unexpected
                # failures are not evidence that a registration rolled back.
                registry.finish(key, state, g.source_result)
                return response
            except BaseException:
                registry.finish(key, 'unknown', g.source_result)
                raise
            finally:
                g.pop('source_operation', None)
                g.pop('source_result', None)
        return run
    return decorate


# Pages drawn from the state at the time of viewing, added by the module that owns them.
RESULT_PAGES = {}


def _render_operation_result(template, context, status):
    if template in RESULT_PAGES:
        return RESULT_PAGES[template](status, **context)
    context = dict(context)
    if 'message_key' in context:
        context['message'] = t(context.pop('message_key'))
    return render_template(template, **context), status


def _operation_result(template, status=200, **context):
    operation = getattr(g, 'source_operation', None)
    if operation is not None and operation[2]:
        # Context consists only of result summaries, never raw HTML or JSON.
        g.source_result = (template, status, context)
        return jsonify(accepted=True, result_url=url_for('web.progress_result_view', key=operation[1])), status
    return _render_operation_result(template, context, status)


def _operation_message(key, status):
    return _operation_result('management_result.html', status, message_key=key)


def progress_view(key):
    state = _progress_registry().snapshot(key, _local_owner())
    if state is None:
        abort(404)
    return jsonify(state)


def progress_result_view(key):
    result = _progress_registry().result(key, _local_owner())
    if result is None:
        abort(404)
    template, status, context = result
    return _render_operation_result(template, context, status)


def activate_view():
    require_csrf()
    try:
        activate_document(db(), request.form.get('source_id', ''), int(request.form.get('document_id', '')))
    except (ValueError, ManagementError):
        return message(t('management.could_not_switch_the_specified_source_or_dataset'), 400)
    from .carry_over_views import waiting_links, waiting_notes  # That module builds on this one.
    return _operation_result('management_result.html', message=t('management.active_dataset_changed'),
                             waiting_links=waiting_links(request.form['source_id']),
                             waiting_notes=waiting_notes(request.form['source_id']))
