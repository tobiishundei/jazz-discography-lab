"""Read-only name-label summaries; no person identity inference."""
from .queries import documents
from .matching import personnel_matches, normalized
from .recording_facts import recording_personnel_rows
from .models import SearchPage, SearchError


def search_personnel_summary(db_path, *, name=None, role=None, source_ids=(), match='partial', sort='name', descending=False, page=1, page_size=50):
    if match not in ('exact','partial') or sort not in ('name','role','sessions') or page < 1 or page_size not in (25,50,100,200):
        raise SearchError('Invalid summary options')
    rows = {}
    selected = set()
    for doc in documents(db_path, source_ids, ('sessions','recording_tables','recordings','personnel_segments','personnel_links')):
        source = doc.context['source_document_id']
        groups = {}
        for p in doc.data['personnel_segments']:
            pid = p['personnel_segment_id']
            groups[pid] = {normalized(g['name']) for g in personnel_matches(p,None,None,'exact') if g['name']}
            for g in personnel_matches(p,None,None,'exact'):
                n = g['name']
                if not n: continue
                k = normalized(n)
                row = rows.setdefault(k, dict(name=n, anchor=doc.item('personnel_segments',p,[]), roles=set(), sources=set(), sessions=set(), recordings=set()))
                row['roles'].update(r['role'] for r in g['roles'] if r.get('role'))
                row['sources'].add(source)
            selected.update(normalized(g['name']) for g in personnel_matches(p,name,role,match) if g['name'])
        for s in doc.data['sessions']:
            sid = s['session_id']
            for p,_ in doc.personnel(sid):
                for k in groups[p['personnel_segment_id']]:
                    rows[k]['sessions'].add((source,sid))
            for t in doc.by('recording_tables','session_id',sid):
                tid = t['recording_table_id']
                people = [dict(segment=p,link=l) for p,l in doc.personnel(sid,tid)]
                for r in doc.by('recordings','recording_table_id',tid):
                    for p in recording_personnel_rows(dict(record=r,related=dict(personnel_candidates=people))):
                        for k in groups[p['segment']['personnel_segment_id']]:
                            rows[k]['recordings'].add((source,r['recording_id']))
    items = []
    for k in selected:
        row = rows[k]
        items.append(dict(name=row['name'],anchor=row['anchor'],roles=sorted(row['roles']),sessions=len(row['sessions']),recordings=len(row['recordings']),sources=len(row['sources'])))
    def key(row):
        value = normalized(row['name']) if sort=='name' else normalized(' / '.join(row['roles'])) if sort=='role' else row['sessions']
        return value, normalized(row['name'])
    items.sort(key=key,reverse=descending)
    total = len(items)
    return SearchPage(items[(page-1)*page_size:page*page_size],total,page,page_size,max(1,(total+page_size-1)//page_size))
