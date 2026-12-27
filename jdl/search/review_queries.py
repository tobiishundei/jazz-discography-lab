"""Read-only review evidence from active research artifacts."""
from .queries import documents

CODES = ('unknown_role','personnel_boundary','role_completion_ambiguous','alias_assignment','additional_information','condition_scope','recording_reference','syntax','identity_uncertain','other')


def segment_reviews(segment):
    def walk(node, path=()):
        raw = node.get('text_raw') or segment.get('text_raw') or ''
        items = list(node.get('review_items', []))
        codes = {i['code'] for i in items}
        if node.get('status') in ('unparsed','deferred') and 'other' not in codes:
            items.append(dict(code='other', text_raw=raw))
        if node.get('alternative_names') and 'identity_uncertain' not in codes:
            items.append(dict(code='identity_uncertain', text_raw=raw))
        if (node.get('scope_ambiguous') or node.get('context_review_required')) and 'condition_scope' not in codes:
            items.append(dict(code='condition_scope', text_raw=raw))
        for item in items:
            yield dict(item, component_path=path, raw=raw)
        for index, child in enumerate(node.get('components', [])):
            yield from walk(child, path + (index,))
    yield from walk(segment)


def search_reviews(db, *, source_ids=(), reason='', query='', include_disabled=False, page=1, page_size=50, sort='source', descending=False):
    if reason not in ('', *CODES) or page < 1 or page_size not in (25,50,100,200) or sort not in ('source','reason','original'):
        raise ValueError('Invalid review options')
    rows = []
    for doc in documents(db, source_ids, ('personnel_segments','personnel_condition_links','personnel_links'), include_disabled=include_disabled):
        for segment in doc.data['personnel_segments']:
            sid = segment['personnel_segment_id']
            items = list(segment_reviews(segment))
            for link in doc.by('personnel_condition_links','personnel_segment_id',sid):
                if link.get('missing_numbers') or link.get('ambiguous_numbers') or link.get('context_review_required') or link.get('review_reasons'):
                    items.append(dict(code='recording_reference', text_raw=link.get('number_spec_raw') or link.get('text_raw') or '', raw=segment.get('text_raw',''), role_index=link.get('role_index'), component_path=tuple(link.get('component_path',[])), session_id=link.get('session_id')))
            seen = set()
            for item in items:
                key = (item['code'],item.get('text_raw'),item.get('role_index'),item.get('component_path'))
                if key in seen: continue
                seen.add(key)
                if reason and item['code'] != reason: continue
                if query.casefold() not in (str(segment.get('names',[]))+' '+str(segment.get('roles',[]))+' '+str(item)).casefold(): continue
                rows.append(dict(doc.context, **item, segment_id=sid, session_id=item.get('session_id') or segment.get('session_id')) if 'session_id' not in item else dict(doc.context, **item, segment_id=sid))
        for link in doc.data['personnel_links']:
            if not link.get('review_reasons'):
                continue
            raw = link.get('personnel_text_raw') or ''
            detail = ' / '.join(link['review_reasons'])
            if reason and reason != 'recording_reference':
                continue
            if query.casefold() not in (raw + ' ' + detail).casefold():
                continue
            rows.append(dict(doc.context, code='recording_reference', text_raw=detail,
                             raw=raw, segment_id=None, reference_id=link['personnel_link_id'],
                             session_id=link.get('session_id')))
    if sort == 'reason': rows.sort(key=lambda r:r['code'], reverse=descending)
    elif sort == 'source': rows.sort(key=lambda r:r['source_name'].casefold(), reverse=descending)
    elif descending: rows.reverse()
    count = len(rows)
    segments = len({(r['source_document_id'],r['segment_id']) for r in rows if r['segment_id'] is not None})
    return dict(rows=rows[(page-1)*page_size:page*page_size], total=count, segments=segments, pages=max(1,(count+page_size-1)//page_size))
