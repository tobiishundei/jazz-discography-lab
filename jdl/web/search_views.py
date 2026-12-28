"""Translate browser queries into the existing read-only search API."""
from urllib.parse import urlencode

from flask import abort, current_app, render_template, request, url_for

from .i18n import t, ui_label
from jdl import search
from jdl.storage import list_sources
from jdl.search.personnel_summary import search_personnel_summary

CONFIG = {
    'sessions': ('セッション', search.search_sessions, search.get_session, [('title','セッション名'),('date','日付（原資料表記）'),('place','場所（原資料表記）'),('recording_title','Recording title'),('review_required','Review required'),('section','セクション'),('personnel_names','演奏者・共演候補（1行1名）')], ['title','date']),
    'recordings': ('録音曲', search.search_recordings, search.get_recording, [('date','日付'),('place','場所'),('title','曲名'),('personnel_names','人名（1行1名）')], ['title','date']),
    'personnel': ('演奏者', search_personnel_summary, search.get_personnel, [('name','名前・別名'),('role','楽器・役割')], ['name']),
}
SORTS = dict(date='日付（時系列）', source='資料', id='識別子', title='名称', matrix='マトリックス番号', name='名前', label='レーベル', catalog='カタログ番号')
RELATED = dict(sessions=('sessions','関連セッション','session_id'), recordings=('recordings','関連録音曲','recording_id'), personnel_segments=('personnel','演奏者記述','personnel_segment_id'), release_identifiers=('releases','リリース識別子','release_identifier_id'), linked_recordings=('recordings','関連録音候補','recording_id'), linked_release_identifiers=('releases','関連リリース候補','release_identifier_id'))

def summary(row):
    names = row.get('names') or []
    catalogs = row.get('catalog_numbers') or []
    numbers = ', '.join(str(x.get('catalog_number_raw','') if isinstance(x,dict) else x) for x in catalogs)
    return row.get('title_raw') or (' / '.join(names) if names else '') or ' '.join(x for x in (row.get('label') or '', numbers) if x) or row.get('text_raw') or row.get('reference_raw') or row.get('identifier_raw') or t('research.missing_name')

def search_view(section):
    label, operation, detail, fields, sorts = CONFIG[section]
    db = current_app.config['DATABASE']
    from .metadata_views import display_sources
    sources = [r for r in display_sources(db) if r["is_enabled"]]
    selected = request.args.getlist('source')
    if any(s not in {r['source_document_id'] for r in sources} for s in selected): abort(400)
    values = {key: request.args.get(key,'') for key,_ in fields}
    options = dict(source_ids=selected, match=request.args.get('match','partial'), sort=request.args.get('sort','date' if section in ('sessions','recordings') else 'name' if section=='personnel' else 'source'), descending=request.args.get('direction','asc')=='desc')
    if request.args.get('direction','asc') not in ('asc','desc'): abort(400)
    try:
        options.update(page=int(request.args.get('page','1')), page_size=int(request.args.get('page_size','50')))
        if options['page_size'] not in (25,50,100,200): abort(400)
        criteria = {k:(tuple(v.strip() for v in value.splitlines() if v.strip()) if k=='personnel_names' else value if value.strip() else None) for k,value in values.items()}
        if section == 'sessions':
            review = values['review_required']
            if review not in ('', 'yes', 'no'):
                abort(400)
            criteria['review_required'] = None if not review else review == 'yes'
        result = operation(db, **criteria, **options) if request.args else None
    except (ValueError, search.SearchError):
        abort(400)
    def page_url(page):
        args = request.args.to_dict(flat=False)
        args['page'] = [str(page)]
        return request.path + '?' + urlencode(args, doseq=True)
    gallery_url = (url_for('web.media_gallery') + '?' + urlencode(
        [('scope',section), *[(k,v) for k,v in request.args.items(multi=True) if k not in ('scope','gallery_page')]])
        if section in ('sessions','recordings') and result is not None else None)
    return render_template('search.html', gallery_url=gallery_url, section=section,label=label,fields=[(key, ui_label(caption)) for key, caption in fields],values=values,sources=sources,selected=selected,options=options,sorts={key: ui_label(caption) for key, caption in ({'date':SORTS['date'],'title':'曲名','source':'アーティスト・レーベル'} if section=='recordings' else {'date':SORTS['date'],'title':'セッション名','source':'アーティスト・レーベル'} if section=='sessions' else {'name':'名前','role':'楽器・役割','sessions':'関連セッション数'} if section=='personnel' else {k:SORTS[k] for k in ['source','id',*sorts]}).items()},result=result,summary=summary,page_url=page_url,has_detail=detail is not None)

def detail_view(section):
    label, _, operation, _, _ = CONFIG[section]
    if operation is None: abort(404)
    record_id, source_id = request.args.get('record_id'), request.args.get('source_id')
    try:
        artifact = int(request.args.get('artifact',''))
        if not record_id or not source_id or artifact < 1: abort(400)
        from jdl.storage.metadata import get_metadata
        from jdl.storage import ManagementError
        from .management_views import message
        try:
            state = get_metadata(current_app.config['DATABASE'], source_id)
        except ManagementError:
            abort(404)
        allow_disabled = section == 'sessions' and request.args.get('review') == '1'
        if not state['is_enabled'] and not allow_disabled:
            return message(t('research.disabled_source'), 409)
        options = {'include_disabled': True} if allow_disabled else {}
        if 'block' in request.args:
            if section != 'sessions' or not request.args.get('block', '').strip() or len(request.args.getlist('block')) != 1:
                abort(400)
            options['first_recording_table_id'] = request.args['block']
        item = operation(current_app.config['DATABASE'],record_id,source_id=source_id, **options)
    except (ValueError, search.SearchError): abort(400)
    if item is None or item['common_json_document_id'] != artifact:
        return render_template('detail.html', stale=True,section=section,label=label),409
    if section == 'personnel':
        from .personnel_views import personnel_detail
        return personnel_detail(item)
    from .media_views import recording_panel
    media_panel = recording_panel(item) if section == 'recordings' else None
    from .album_library_views import recording_albums
    return render_template('detail.html',album_panel=recording_albums(item) if section == 'recordings' else None,media_panel=media_panel,item=item,section=section,label=label,summary=summary,related_types={key: (target, ui_label(caption), idkey) for key, (target, caption, idkey) in RELATED.items()},stale=False)
