"""Local dictionary management using the existing revision-checked API."""
from flask import current_app, request, render_template, redirect, url_for, Response, session
from pathlib import Path
from hashlib import sha256
import tempfile
import re
from jdl.paths import validate_local_path
from jdl.personnel.role_dictionary import DictionaryError, load_standard_dictionary, normalize_role_key
from jdl.personnel import user_role_dictionary as role_store, user_modifier_dictionary as modifier_store
from jdl.personnel import modifier_dictionary
from .management_views import csrf_token, require_csrf
from .i18n import t


def dictionary_context(kind, scope=None):
    modifier = kind == "modifiers"
    prefix = "web.modifier_dictionary" if modifier else "web.dictionary"
    if modifier and scope == 'person':
        view_endpoint = 'web.person_modifier_dictionary_view'
    else:
        view_endpoint = prefix + '_view'
    if modifier:
        title_key = 'dictionary.modifier_' + scope + '_title' if scope else 'dictionary.modifier_title'
        description_key = 'dictionary.modifier_' + scope + '_description' if scope else None
        icon = 'contact' if scope == 'person' else 'list-music'
    else:
        title_key = 'dictionary.title'
        description_key = 'dictionary.role_description'
        icon = 'music'
    return dict(modifier=modifier, modifier_scope=scope, view_endpoint=view_endpoint,
                import_endpoint=prefix + "_import", export_endpoint=prefix + "_export",
                title_key=title_key, description_key=description_key, dictionary_icon=icon)


def check_modifier_scope(scope, action, form, user, revision):
    """Check the route's scope against a revision-bound user dictionary.

    The write API rechecks the same revision under its existing lock. No scope
    is taken from an untrusted form field, and cross-scope moves are not allowed.
    Legacy v1 entries have role scope. Imports are separately whole-file operations.
    """
    if scope not in modifier_dictionary.SCOPES:
        raise DictionaryError(t('dictionary.scope_mismatch'))
    if form.get('revision') != revision:
        raise DictionaryError('Dictionary changed; reload before editing')
    supplied = form.getlist('scope')
    if supplied and supplied != [scope]:
        raise DictionaryError(t('dictionary.scope_mismatch'))
    if action in ('edit', 'delete'):
        key = normalize_role_key(form.get('original'))
        old = next((entry for entry in user['entries']
                    if normalize_role_key(entry['modifier']) == key), None)
        if old is None or old.get('scope', 'role') != scope:
            raise DictionaryError(t('dictionary.scope_mismatch'))


def dictionary_view(kind="roles", scope=None):
    if kind == 'modifiers' and scope is None:
        scope = 'role'  # Preserve the original modifier URL as the role tab.
    ctx = dictionary_context(kind, scope)
    modifier = ctx["modifier"]
    store = modifier_store if modifier else role_store
    paths = current_app.config['APP_PATHS']
    error = None
    status = 200
    try:
        if request.method == 'POST':
            require_csrf()
            action = request.form.get('action')
            kwargs = dict(paths=paths, expected_revision=request.form.get('revision'))
            if modifier:
                current, current_revision = store.load_user_dictionary(paths)
                check_modifier_scope(scope, action, request.form, current, current_revision)
            if action == 'delete':
                if request.form.get('confirm') != 'yes':
                    raise DictionaryError('Confirmation required')
                store.delete_user_entry(request.form.get('original'), **kwargs)
            elif action in ('add', 'edit'):
                aliases = [a.strip() for a in request.form.get('aliases', '').splitlines() if a.strip()]
                term = request.form.get('role', '').strip()
                entry = dict(modifier=term, aliases=aliases) if modifier else dict(role=term, category=request.form.get('category', ''), aliases=aliases)
                # A person entry must always carry its route-defined scope.
                # A legacy role-only request without scope retains v1 compatibility.
                if modifier and (scope == 'person' or request.form.get('scope') is not None):
                    entry['scope'] = scope
                if action == 'add':
                    store.add_user_entry(entry, **kwargs)
                else:
                    store.update_user_entry(request.form.get('original'), entry, **kwargs)
            else:
                raise DictionaryError('Unknown operation')
            return redirect(url_for(ctx['view_endpoint']), code=303)
        user, revision = store.load_user_dictionary(paths)
    except (DictionaryError, OSError) as exc:
        error, status = str(exc), 400
        try:
            user, revision = store.load_user_dictionary(paths)
        except (DictionaryError, OSError):
            user, revision = {'entries': []}, None
    standard = modifier_dictionary.load_standard_dictionary() if modifier else load_standard_dictionary()
    key = 'modifier' if modifier else 'role'
    entries = {normalize_role_key(e[key]): e for e in user['entries']}
    rows = []
    categories = {} if modifier else standard['categories']
    scopes = {e['modifier']: e['scope'] for e in modifier_dictionary.standard_entries(standard)} if modifier else {}
    groups = {'': list(scopes)} if modifier else categories
    for category, terms in groups.items():
        for term in terms:
            entry = entries.pop(normalize_role_key(term), None)
            rows.append(dict(role=term, category=category, scope=scopes.get(term, ''), aliases=entry['aliases'] if entry else [], standard=True, editable=entry is not None))
    rows.extend(dict(role=e[key], category=e.get('category', ''), scope=e.get('scope', 'role') if modifier else '', aliases=e['aliases'], standard=False, editable=True) for e in entries.values())
    if modifier:
        rows = [row for row in rows if row['scope'] == scope]
    query = request.args.get('q', '').strip()
    rows = sorted((r for r in rows if query.casefold() in ' '.join([r['role'], r['category'], r['scope'], *r['aliases']]).casefold()), key=lambda r: r['role'].casefold())
    return render_template('role_dictionary.html', rows=rows, categories=categories, revision=revision, csrf=csrf_token(), error=error, query=query, **ctx), status


def dictionary_export(kind="roles"):
    store = modifier_store if kind == "modifiers" else role_store
    try:
        raw = store.export_user_dictionary(current_app.config['APP_PATHS'])
    except (DictionaryError, OSError):
        return '', 400
    return Response(raw, mimetype='application/json', headers={'Content-Disposition': f'attachment; filename="user-{kind}.json"'})


def dictionary_import(kind="roles"):
    ctx = dictionary_context(kind)
    modifier = ctx["modifier"]
    store = modifier_store if modifier else role_store
    preview_key = "modifier_dictionary_preview" if modifier else "dictionary_preview"
    prefix = "modifier-dictionary-" if modifier else "dictionary-"
    pattern = re.escape(prefix) + r"[a-z0-9_]+"
    from jdl.personnel.role_dictionary import decode_dictionary, merge_role_dictionaries
    paths = current_app.config['APP_PATHS']
    error = None
    preview = None
    status = 200
    if request.method == 'POST':
        require_csrf()
        try:
            mode = request.form.get('mode')
            if mode not in ('merge','replace'):
                raise DictionaryError('Invalid import mode')
            user, revision = store.load_user_dictionary(paths)
            if request.form.get('revision') != revision:
                raise DictionaryError('Dictionary changed; reload before editing')
            if request.form.get('action') == 'commit':
                if request.form.get('confirm') != 'yes':
                    raise DictionaryError('Confirmation required')
                if modifier and request.form.getlist('confirm_all_modifiers') != ['yes']:
                    raise DictionaryError(t('dictionary.confirm_scope_required'))
                pending = session.pop(preview_key, None)
                if not pending or request.form.get('preview_id') != pending['id'] or mode != pending['mode'] or revision != pending['revision'] or not re.fullmatch(pattern, pending['id']):
                    raise DictionaryError('Invalid or expired preview')
                path = current_app.config['IMPORT_ROOT'] / pending['id']
                validate_local_path(path)
                raw = path.read_bytes()
                path.unlink()
                if sha256(raw).hexdigest() != pending['sha']:
                    raise DictionaryError('Reviewed data changed')
            else:
                upload = request.files.get('dictionary')
                if upload is None:
                    raise DictionaryError('Select a JSON file')
                raw = upload.stream.read(262145)
            if len(raw) > 262144:
                raise DictionaryError('Dictionary exceeds 256 KiB')
            if modifier:
                proposed = store.preview_import(raw, mode=mode, expected_revision=revision, paths=paths)
            else:
                incoming = decode_dictionary(raw)
                standard = load_standard_dictionary()
                merge_role_dictionaries(standard, incoming)
                proposed = incoming if mode == 'replace' else dict(version=1, entries=user['entries']+incoming['entries'])
                merge_role_dictionaries(standard, proposed)
            if request.form.get('action') == 'commit':
                store.import_user_dictionary(raw, mode=mode, expected_revision=revision, paths=paths)
                return redirect(url_for(ctx['view_endpoint']), code=303)
            root = current_app.config['IMPORT_ROOT']
            validate_local_path(root)
            root.mkdir(mode=0o700, parents=True, exist_ok=True)
            old = session.pop(preview_key, None)
            if old and re.fullmatch(pattern, old['id']):
                old_path = root / old['id']
                validate_local_path(old_path)
                old_path.unlink(missing_ok=True)
            with tempfile.NamedTemporaryFile(dir=root, prefix=prefix, delete=False) as stream:
                stream.write(raw)
                preview_id = Path(stream.name).name
            session[preview_key] = dict(id=preview_id, mode=mode, revision=revision, sha=sha256(raw).hexdigest())
            preview = dict(revision=revision, id=preview_id, mode=mode, before=user['entries'], after=proposed['entries'])
        except (DictionaryError,OSError) as exc:
            error, status = str(exc), 400
    try:
        _, revision = store.load_user_dictionary(paths)
    except (DictionaryError,OSError) as exc:
        revision, error, status = None, str(exc), 400
    return render_template('role_dictionary_import.html', preview=preview, revision=revision, csrf=csrf_token(), error=error, **ctx), status
