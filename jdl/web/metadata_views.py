from .i18n import t
"""Explicit preview and revision-checked metadata changes."""
import secrets
from flask import request, session, render_template, abort, current_app
from jdl.storage import list_sources, ManagementError
from jdl.storage.metadata import effective_metadata, list_metadata_history, edit_metadata, restore_metadata, FIELDS, _validate_values, set_enabled, get_metadata
from .management_views import db, csrf_token, require_csrf, message, safe_url

def apply_display(path, row):
    metadata = effective_metadata(path, row['source_document_id'])
    info = metadata['effective']
    row['is_enabled'] = metadata['state']['is_enabled']
    row['revision'] = metadata['state']['revision']
    for key, field in [('name','display_name'),('subject','display_subject_name'),('kind','display_subject_type'),('source_url','display_source_url')]:
        row[key] = info[field]
    return row

def display_sources(path):
    return [apply_display(path, row) for row in list_sources(path)]

def metadata_view():
    source_id = request.values.get('source_id','')
    try:
        info = effective_metadata(db(), source_id)
        history = list_metadata_history(db(), source_id)
        if request.method == 'POST':
            require_csrf()
            action = request.form.get('action')
            if action == 'commit':
                pending = current_app.config.setdefault('METADATA_PREVIEWS', {}).pop(session.pop('metadata_preview', ''), None)
                if not pending or pending['source_id'] != source_id or pending['token'] != request.form.get('token'):
                    abort(400)
                if pending['restore'] is None:
                    result = edit_metadata(db(), source_id, pending['revision'], pending['values'])
                else:
                    result = restore_metadata(db(), source_id, pending['revision'], pending['restore'])
                return message(t('management.source_information_updated') if result['changed'] else t('management.no_changes'))
            if action not in ('preview','restore'):
                abort(400)
            if int(request.form.get('revision','-1')) != info['state']['revision']:
                return message(t('management.source_information_has_changed_review_it_again'),409)
            restore = None
            if action == 'restore':
                restore = int(request.form['restore_revision'])
                state = dict.fromkeys(FIELDS) if restore == 0 else next((h['after_state'] for h in history if h['revision']==restore),None)
                if state is None: abort(400)
                values = {k:state[k] for k in FIELDS}
            else:
                entered = {k:request.form.get(k,'').strip() for k in FIELDS}
                if not all(entered.values()) or not safe_url(entered['display_source_url']):
                    raise ManagementError('Invalid input')
                values = {k:None if v==info['original'][k] else v for k,v in entered.items()}
            _validate_values(values)
            token = secrets.token_hex(24)
            previews = current_app.config.setdefault('METADATA_PREVIEWS', {})
            previews.pop(session.get('metadata_preview',''),None)
            if len(previews) >= 64: previews.pop(next(iter(previews)),None)
            previews[token] = dict(source_id=source_id,revision=info['state']['revision'],values=values,restore=restore,token=token)
            session['metadata_preview'] = token
            after = {k:values[k] if values[k] is not None else info['original'][k] for k in FIELDS}
            return render_template('metadata_edit.html',source_id=source_id,info=info,history=history,csrf=csrf_token(),after=after,token=token)
        session.pop('metadata_preview',None)
        return render_template('metadata_edit.html',source_id=source_id,info=info,history=history,csrf=csrf_token(),after=None)
    except (ManagementError,ValueError,KeyError):
        return message(t('management.could_not_change_source_information_check_the_input_or_revision_number'),409)


def enabled_view():
    require_csrf()
    source_id = request.form.get('source_id', '')
    try:
        info = effective_metadata(db(), source_id)
        revision = int(request.form.get('revision', '-1'))
        target = request.form.get('enabled')
        if target not in ('0', '1') or revision != info['state']['revision']:
            raise ManagementError('Invalid or stale request')
        action = request.form.get('action')
        if action == 'preview':
            token = secrets.token_hex(24)
            session['enabled_preview'] = dict(source_id=source_id, revision=revision, target=target, token=token)
            return render_template('enabled_confirm.html', info=info, source_id=source_id, revision=revision, target=target, token=token, csrf=csrf_token())
        if action != 'commit':
            abort(400)
        pending = session.pop('enabled_preview', None)
        if pending != dict(source_id=source_id, revision=revision, target=target, token=request.form.get('token')):
            abort(400)
        result = set_enabled(db(), source_id, revision, target == '1')
        return message((t('management.source_re_enabled') if target == '1' else t('management.source_disabled')) if result['changed'] else t('management.no_changes'))
    except (ManagementError, ValueError):
        return message(t('management.could_not_change_source_status_review_it_again'), 409)
