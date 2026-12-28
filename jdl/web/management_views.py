from .i18n import t
"""Explicit local source management; uploaded HTML is never served."""
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import re
import os
from functools import wraps
import json
import subprocess
import threading
import unicodedata
import secrets
import tempfile
from urllib.parse import urlsplit
from werkzeug.exceptions import HTTPException

from jdl.paths import validate_local_path

from flask import abort, current_app, g, jsonify, render_template, request, session, url_for
from jdl.source_archive import archive_name, archive_status, local_directory, preserve_original, read_local_file
from common_json.source_config import SourceConfig
from common_json.generation import generate_document
from common_json.serialization import canonical
from common_json.validation import validate
from jdl.storage import (list_sources, list_snapshots, list_documents,
                         activate_document, import_document, ManagementError, connect_database)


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


def import_view():
    """The form for choosing saved HTML, optionally for one registered source."""
    from .metadata_views import display_sources
    rows = sorted(display_sources(db()), key=lambda row: (row['name'].casefold(), row['source_document_id']))
    chosen = request.args.get('source')
    if chosen is not None and all(row['source_document_id'] != chosen for row in rows):
        abort(404)
    return render_template('source_import.html', rows=rows, chosen=chosen, csrf=csrf_token(),
                           html_root=current_app.config['APP_PATHS'].html_root)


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


def source_config(filename):
    key = request.form.get('source', '')
    if key.startswith('registered:'):
        source_id = key.removeprefix('registered:')
        with closing(connect_database(db())) as conn:
            row = conn.execute("SELECT s.source_document_key, s.name, s.source_url, json_extract(d.payload, '$.subjects') FROM source_documents s JOIN common_json_documents d ON d.common_json_document_id=s.active_common_json_document_id AND d.source_document_id=s.source_document_id WHERE s.source_document_id=?", (source_id,)).fetchone()
        if row is None:
            raise ValueError('Unknown source')
        subjects = json.loads(row[3])
        if len(subjects) != 1 or not safe_url(row[2]):
            raise ValueError('Unsupported source metadata')
        subject = subjects[0]
        return SourceConfig(row[0], row[0], row[1], subject['subject_key'], subject['name_raw'], subject['subject_type'], Path(filename), row[2])
    if key != 'new':
        raise ValueError('Unknown source')
    key = request.form.get('document_key', '').strip()
    name = request.form.get('name', '').strip()
    subject_key = request.form.get('subject_key', '').strip()
    subject_name = request.form.get('subject_name', '').strip()
    subject_type = request.form.get('subject_type', '')
    url = safe_url(request.form.get('source_url', ''))
    key = key or slug(name)
    subject_key = subject_key or slug(subject_name)
    if not key or not subject_key:
        raise ValueError('Specify ASCII keys in advanced settings')
    if not all(re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', k) and len(k) <= 100 for k in (key, subject_key)) or not name or not subject_name or max(len(name), len(subject_name)) > 300 or not url or subject_type not in ('artist', 'label'):
        raise ValueError('Invalid source metadata')
    if key in {s['source_document_key'] for s in list_sources(db())}:
        raise ValueError('Existing source key')
    return SourceConfig(key, key, name, subject_key, subject_name, subject_type, Path(filename), url)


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


def _render_operation_result(template, context, status):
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
    if template == 'import_preview.html':
        # Never reintroduce an obsolete/consumed preview into a signed cookie.
        preview = session.get('preview')
        if not preview or preview.get('folder') != context['preview_id']:
            return message(t('management.progress_preview_unavailable'), 409)
        try:
            with local_directory(current_app.config['IMPORT_ROOT'] / preview['folder']) as fd:
                if _preview_closed(fd):
                    return message(t('management.progress_preview_unavailable'), 409)
        except (OSError, ValueError):
            return message(t('management.progress_preview_unavailable'), 409)
    if template == 'management_result.html' and context.get('registration') is not None:
        context = dict(context, progress_result_snapshot=True)
    return _render_operation_result(template, context, status)


def _preview_closed(fd):
    for name in ('registration-accepted', 'preview-superseded'):
        try:
            os.stat(name, dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            continue
        return True
    return False


def _close_preview(fd, name):
    marker = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                     0o600, dir_fd=fd)
    os.close(marker)


def _supersede_preview(preview):
    if not preview:
        return
    if not re.fullmatch(r'preview-[a-z0-9_]+', preview.get('folder', '')):
        raise ValueError('Invalid previous preview')
    try:
        with local_directory(current_app.config['IMPORT_ROOT'] / preview['folder']) as fd:
            if not _preview_closed(fd):
                _close_preview(fd, 'preview-superseded')
    except (FileNotFoundError, FileExistsError):
        pass


def _claim_preview(folder):
    with local_directory(folder) as fd:
        if _preview_closed(fd):
            raise FileExistsError('Preview already closed')
        _close_preview(fd, 'registration-accepted')


@_operation('analysis')
def preview_view(notify):
    notify('AP-01')
    if set(request.files) != {'html'} or len(request.files.getlist('html')) != 1:
        return _operation_message('management.single_html_required', 400)
    upload = request.files['html']
    filename = upload.filename or ''
    if not filename or len(filename) > 255 or '/' in filename or '\\' in filename or any(ord(c) < 32 for c in filename) or Path(filename).suffix.lower() not in ('.html', '.htm'):
        return _operation_message('management.invalid_html_filename', 400)
    try:
        _supersede_preview(session.get('preview'))
    except (OSError, ValueError):
        return _operation_message('management.progress_preview_unavailable', 409)
    session.pop('preview', None)
    try:
        config = source_config(filename)
    except (ValueError, KeyError, TypeError):
        return _operation_message('management.invalid_source_information_or_source_key_already_registered_check_input_and_advanced_settings', 400)
    try:
        raw = upload.read()
        document = generate_document(raw, config, paths=current_app.config['APP_PATHS'], progress=notify)
        notify('AP-06')
        validate(document)
        if not document['sessions'] or not document['recordings']:
            raise ValueError('No sessions or recordings')
        payload = canonical(document).encode('utf-8')
    except (ValueError, KeyError, TypeError, IndexError, UnicodeError):
        return _operation_message('management.analysis_or_validation_failed_check_the_source_format_and_input_information', 400)
    # A private, server-selected directory; never accept a filesystem path from the browser.
    root = current_app.config['IMPORT_ROOT']
    validate_local_path(root)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix='preview-', dir=root))
    (folder / 'source.html').write_bytes(raw)
    (folder / 'common.json').write_bytes(payload)
    session['preview'] = {'folder': folder.name, 'html_sha': sha256(raw).hexdigest(), 'json_sha': sha256(payload).hexdigest()}
    return _operation_result('import_preview.html', config=config, filename=filename, digest=sha256(raw).hexdigest(), counts=document['quality']['collection_counts'], csrf=csrf_token(), preview_id=folder.name, reanalysis=request.form.get('source', '').startswith('registered:'))


@_operation('registration')
def register_view(notify):
    notify('RP-01')
    preview = session.get('preview')
    if not preview or request.form.get('preview_id') != preview['folder'] or not re.fullmatch(r'preview-[a-z0-9_]+', preview['folder']):
        return _operation_message('management.progress_preview_unavailable', 400)
    archive_values = request.form.getlist('preserve_original')
    if archive_values not in ([], ['1']):
        return _operation_message('management.progress_invalid', 400)
    session.pop('preview', None)
    folder = current_app.config['IMPORT_ROOT'] / preview['folder']
    try:
        _claim_preview(folder)
        raw = read_local_file(folder / 'source.html')
        payload = read_local_file(folder / 'common.json')
        if sha256(raw).hexdigest() != preview['html_sha'] or sha256(payload).hexdigest() != preview['json_sha']:
            return _operation_message('management.reviewed_data_has_changed', 409)
    except FileExistsError:
        return _operation_message('management.progress_preview_unavailable', 409)
    except (OSError, ValueError):
        return _operation_message('management.reviewed_data_was_not_found', 409)
    archive_result = 'skipped'
    archive_path = None
    notify('RP-02', skip=not archive_values)
    if archive_values:
        try:
            snapshot = json.loads(payload)['source_snapshots'][0]
            html_root = current_app.config['APP_PATHS'].html_root
            archive_result = preserve_original(html_root, raw, snapshot['content_sha256'], snapshot['content_size_bytes'])
            archive_path = html_root / 'archive' / archive_name(snapshot['content_sha256'], snapshot['content_size_bytes'])
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            current_app.logger.warning('Original preservation failed', exc_info=True)
            return _operation_result('management_result.html', 409, message_key='management.archive_failed',
                                     archive_result='failed')
    # Register exactly the checked payload, not a second read of the preview file.
    # The private temporary directory is removed after the existing importer returns.
    notify('RP-03')
    staging = None
    try:
        staging = tempfile.TemporaryDirectory(prefix='register-', dir=folder.parent)
        checked = Path(staging.name) / 'common.json'
        checked.write_bytes(payload)
    except OSError:
        current_app.logger.warning('Could not stage reviewed registration', exc_info=True)
        if staging is not None:
            try:
                staging.cleanup()
            except OSError:
                current_app.logger.warning('Could not clean registration cache', exc_info=True)
        return _operation_result('management_result.html', 409, message_key='management.database_registration_failed',
                                 archive_result=archive_result, archive_path=archive_path, archive_db_failed=True,
                                 csrf=csrf_token())
    try:
        result = import_document(db(), checked, progress=notify)
    finally:
        try:
            staging.cleanup()
        except OSError:
            # Cache cleanup must not turn a committed DB transaction into a failure.
            current_app.logger.warning('Could not clean registration cache', exc_info=True)
    labels = {'imported_new_source': 'management.new_source_registered', 'imported_new_snapshot': 'management.new_source_snapshot_registered', 'imported_new_document': 'management.new_parsed_dataset_registered', 'skipped_duplicate': 'management.registration_skipped_because_identical_data_is_already_registered', 'rejected_invalid': 'management.parsed_data_validation_failed', 'rejected_unsupported': 'management.unsupported_source_format', 'rejected_conflict': 'management.registration_failed_due_to_a_conflict_with_existing_information', 'failed_storage': 'management.database_registration_failed'}
    success = result.status.startswith('imported_') or result.status == 'skipped_duplicate'
    source_enabled = None
    if success:
        from jdl.storage.metadata import get_metadata
        from jdl.storage import StorageError
        from sqlite3 import Error as SQLiteError
        try:
            source_enabled = bool(get_metadata(db(), result.source_document_id)['is_enabled'])
        except (ManagementError, StorageError, SQLiteError):
            # Registration has already finished. Do not report it as failed merely
            # because the current display status could not be read.
            current_app.logger.warning('Could not read registered source status', exc_info=True)
    return _operation_result('management_result.html', 200 if success else 409,
                           message_key=labels.get(result.status, 'management.registration_failed'),
                           code=result.status, registration=result if success else None, source_enabled=source_enabled,
                           archive_result=archive_result, archive_path=archive_path, archive_db_failed=not success,
                           csrf=csrf_token())


def activate_view():
    require_csrf()
    try:
        activate_document(db(), request.form.get('source_id', ''), int(request.form.get('document_id', '')))
    except (ValueError, ManagementError):
        return message(t('management.could_not_switch_the_specified_source_or_dataset'), 400)
    from .carry_over_views import waiting_links  # That module builds on this one.
    return _operation_result('management_result.html', message=t('management.active_dataset_changed'),
                             waiting_links=waiting_links(request.form['source_id']))
