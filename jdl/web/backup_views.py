from .i18n import t
"""Explicit local backup and deletion operations."""
import secrets
import sqlite3
from datetime import datetime
from pathlib import Path
from contextlib import closing
from flask import current_app, request, session, render_template, abort
from jdl.storage import connect_database, ManagementError
from jdl.storage.database import StorageError
from jdl.storage.backup import create_backup
from jdl import full_backup
from jdl.paths import validate_local_path
from jdl.storage.deletion import deletion_preview, delete_source
from .management_views import db, csrf_token, require_csrf, message


MEDIA_BACKUPS = (('media-manual-', 'management.manual'), ('media-before-restore-', 'management.before_restore'),
                 ('media-before-carry-over-', 'management.before_carry_over'),
                 ('media-before-merge-', 'management.before_merge'),
                 ('media-before-delete-', 'management.before_deletion'))


def backup_listing(path, suffix='.sqlite3'):
    directory = Path(path).resolve().parent / 'backups'
    rows = []
    if directory.is_symlink():
        return directory, rows, t('management.invalid_backup_destination')
    try:
        if directory.exists():
            for item in directory.iterdir():
                if item.is_symlink() or not item.is_file() or item.suffix != suffix or suffix == '.zip' and not item.name.startswith(full_backup.PREFIX) or item.name.startswith('.'):
                    continue
                stat = item.stat()
                kind = next((label for prefix, label in [('manual-', t('management.manual')), (full_backup.PREFIX + 'manual-', t('management.manual')), ('before-delete-', t('management.before_deletion')), ('before-restore-', t('management.before_restore')), ('jazz-discography-lab-v1-', t('management.before_schema_migration'))] if item.name.startswith(prefix)), t('management.other'))
                rows.append(dict(name=item.name, kind=kind, date=datetime.fromtimestamp(stat.st_mtime).strftime('%Y-%m-%d %H:%M:%S'), size=f'{stat.st_size / 1048576:,.1f} MiB', timestamp=stat.st_mtime))
        rows.sort(key=lambda row: (row['timestamp'], row['name']), reverse=True)
        return directory, rows, None
    except OSError:
        return directory, [], t('management.could_not_list_backups')


def media_backup_section():
    """The backups of the media research database, or why they cannot be shown."""
    from .media_views import ERRORS, repo
    try:
        path = repo().path
        directory, rows = path.parent / 'backups', []
        validate_local_path(directory)
        for item in directory.glob('media-*.zip') if directory.is_dir() else ():
            if item.is_symlink() or not item.is_file():
                continue
            stat = item.stat()
            kind = next((t(key) for prefix, key in MEDIA_BACKUPS if item.name.startswith(prefix)), t('management.other'))
            rows.append(dict(name=item.name, kind=kind, date=datetime.fromtimestamp(stat.st_mtime).strftime('%Y-%m-%d %H:%M:%S'), size=_mebibytes(stat.st_size), timestamp=stat.st_mtime))
        rows.sort(key=lambda row: (row['timestamp'], row['name']), reverse=True)
        return dict(initialized=path.exists(), directory=directory, saved=rows, error=False)
    except ERRORS:
        current_app.logger.warning('Media backups unavailable', exc_info=True)
        return dict(initialized=False, saved=[], error=True)


def backup_view():
    require_csrf()
    try:
        path = create_backup(db())
    except (StorageError, ManagementError, OSError, sqlite3.Error):
        current_app.logger.exception('Backup failed')
        return message(t('management.could_not_create_backup'), 409)
    return message(t('management.backup_done', path=str(path)))


def _mebibytes(size):
    return f'{size / 1048576:,.1f} MiB'


def full_backup_section():
    """What one complete backup would hold, and the ones already saved."""
    summary = full_backup.contents(current_app.config['APP_PATHS'])
    for item in summary['items']:
        item['size'] = _mebibytes(item['size'])
    _, saved, error = backup_listing(db(), '.zip')
    return dict(items=summary['items'], enough=summary['enough'], total=_mebibytes(summary['total']),
                required=_mebibytes(summary['required']), saved=saved, error=error,
                free=None if summary['free'] is None else _mebibytes(summary['free']))


def backups_view():
    from .album_library_views import management_section
    paths = current_app.config['APP_PATHS']
    backup_root, backups, backup_error = backup_listing(db())
    return render_template('source_backups.html', full_backup=full_backup_section(), backup_root=backup_root,
                           backups=backups, backup_error=backup_error, album_library=management_section(), media_backup=media_backup_section(),
                           library_root=paths.library_root, html_root=paths.html_root,
                           database_path=Path(db()).resolve(), csrf=csrf_token())


def full_backup_view():
    require_csrf()
    try:
        result = full_backup.create_full_backup(current_app.config['APP_PATHS'])
    except full_backup.FullBackupError as exc:
        current_app.logger.exception('Full backup failed')
        if exc.code == 'space':
            return message(t('management.full_backup_no_space'), 409)
        if exc.code in full_backup.PARTS:
            return message(t('management.full_backup_part_failed', part=t('management.full_backup_part_' + exc.code)), 409)
        return message(t('management.could_not_create_backup'), 409)
    if result.skipped:
        current_app.logger.warning('Left out of the full backup: %s', result.skipped)
    text = t('management.full_backup_done', path=str(result.path), size=_mebibytes(result.size))
    if result.skipped:
        text += t('management.full_backup_skipped', count=len(result.skipped))
    return message(text)


def delete_view():
    require_csrf()
    source_id = request.form.get('source_id', '')
    action = request.form.get('action')
    try:
        if action == 'preview':
            preview = deletion_preview(db(), source_id)
            if preview['enabled']:
                return message(t('management.disable_the_source_first'), 409)
            with closing(connect_database(db())) as conn:
                counts = conn.execute("SELECT json_array_length(d.payload, '$.sessions'), json_array_length(d.payload, '$.recordings') FROM source_documents s JOIN common_json_documents d ON d.source_document_id=s.source_document_id AND d.common_json_document_id=s.active_common_json_document_id WHERE s.source_document_id=?", (source_id,)).fetchone()
            if counts is None or deletion_preview(db(), source_id) != preview:
                return message(t('management.the_source_has_changed_review_it_again'), 409)
            token = secrets.token_hex(32)
            # Signed session contains only compact fingerprints, never research payloads.
            session['delete_preview'] = dict(token=token, preview=preview)
            return render_template('delete_confirm.html', preview=preview, counts=counts, history_counts={t:n for t,n,h in preview['fingerprint']}, token=token, csrf=csrf_token(), backup_root=Path(db()).resolve().parent / 'backups')
        if action != 'commit':
            abort(400)
        pending = session.pop('delete_preview', None)
        if not pending or pending['token'] != request.form.get('token') or pending['preview']['source_id'] != source_id:
            abort(400)
        expected = pending['preview']
        expected['fingerprint'] = tuple(tuple(row) for row in expected['fingerprint'])
        path = delete_source(db(), source_id, expected=expected, typed_name=request.form.get('typed_name', ''), acknowledged=request.form.get('acknowledged') == '1')
    except (StorageError, ManagementError, OSError, sqlite3.Error):
        current_app.logger.exception('Deletion failed')
        return message(t('management.could_not_delete_the_source_check_its_status_confirmation_details_and_backup_destination'), 409)
    return message(t('management.delete_done', path=str(path)))
