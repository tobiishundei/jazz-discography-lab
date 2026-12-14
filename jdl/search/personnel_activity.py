"""Name-based research view, not a person identity registry."""
from .queries import documents
from .matching import personnel_matches, normalized
from .recording_facts import session_recording_rows, recording_personnel_rows
from .session_facts import session_date_fact, fact_date_sort_key


def _exact_day(fact):
    # A compound source date is a candidate, not a known day for every track.
    d = fact['date']
    return (fact.get('boundary_status') != 'compound' and len(d) == 10
            and d[4] == '-' and d[7] == '-')


def activity(db_path, name):
    sessions, recordings, evidence = [], [], []
    peers = {}
    roles = set()
    for doc in documents(db_path, collections=('sessions','recording_tables','recordings','personnel_segments','personnel_links')):
        def found(p):
            return personnel_matches(p, name, None, 'exact')
        def role_names(groups):
            return {r['role'] for g in groups for r in g['roles'] if r.get('role')}
        for p in doc.data['personnel_segments']:
            groups = found(p)
            if groups:
                roles.update(role_names(groups))
                evidence.append(doc.item('personnel_segments', p, groups))
        for s in doc.data['sessions']:
            sid = s['session_id']
            candidates = list(doc.personnel(sid))
            matched = [p for p, _ in candidates if found(p)]
            if not matched:
                continue
            tables = doc.by('recording_tables','session_id',sid)
            table_facts = {t['recording_table_id']: session_date_fact((t.get('date_candidate') or {}).get('text_raw')) for t in tables}
            facts = list(dict.fromkeys((f['date'], f['place']) for f in table_facts.values()))
            entry = doc.item('sessions',s,[])
            entry.update(facts=facts, date_place_sources=list(table_facts.values()), roles=sorted(set().union(*(role_names(found(p)) for p in matched))), count=0)
            for t in tables:
                tid=t['recording_table_id']
                people=[dict(segment=p,link=l) for p,l in doc.personnel(sid,tid)]
                for display in session_recording_rows(doc.by('recordings','recording_table_id',tid)):
                    r=display['recording']
                    eligible=[p for p in recording_personnel_rows(dict(record=r,related=dict(personnel_candidates=people))) if found(p['segment'])]
                    if not eligible:
                        continue
                    row=doc.item('recordings',r,[])
                    # Only show roles belonging to the matching name group.
                    rr=set().union(*(role_names(found(p['segment'])) & {p['role']} for p in eligible))
                    fact = table_facts[tid]
                    row.update(facts=[(fact['date'], fact['place'])], date_place_sources=[fact], title=display['title'], matrix=display['matrix'], roles=sorted(rr), uncertain=any(p['state'] for p in eligible))
                    recordings.append(row)
                    entry['count']+=1
            sessions.append(entry)
            for p,_ in candidates:
                for g in personnel_matches(p,None,None,'exact'):
                    n=g['name']
                    if not n or normalized(n)==normalized(name): continue
                    if found(p) and g['kind'] in ('name','alternative_name'): continue
                    key=normalized(n)
                    peer=peers.setdefault(key,dict(name=n,roles=set(),sessions=set(),dates=set(),item=doc.item('personnel_segments',p,[])))
                    peer['roles'].update(role_names([g]))
                    peer['sessions'].add((doc.context['source_document_id'],sid))
                    peer['dates'].update(f['date'] for f in table_facts.values() if _exact_day(f))
    def dates(row):
        return sorted(f['date'] for f in row['date_place_sources'] if _exact_day(f))
    def order(row):
        keys = [k for f in row['date_place_sources'] if (k := fact_date_sort_key(f)) is not None]
        return (not keys, min(keys) if keys else (), row['source_document_id'], row['record_id'])
    sessions.sort(key=order); recordings.sort(key=order)
    days=sorted({d for row in recordings for d in dates(row)})
    return dict(sessions=sessions,recordings=recordings,peers=sorted(peers.values(),key=lambda p:(-len(p['sessions']),normalized(p['name']))),evidence=evidence,roles=sorted(roles),days=days,sources=sorted({r['source_name'] for r in evidence}))
