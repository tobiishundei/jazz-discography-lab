"""G-4 candidate evidence conversion; preserve each candidate occurrence."""
import copy
import hashlib
from . import catalog, special, statements as release
from .. import personnel, session_recording as base
from ...serialization import check
from ...references import SnapshotScope
from ...errors import CommonJSONError

DATASET = 'generated/link-candidates'
KIND = 'candidate_evidence'
SCOPE = special.SCOPE + (DATASET,)
RK = catalog.RKEY + ('number_index',)
LK = catalog.LKEY + ('number_index',)
ARRAYS = ('exact_candidates', 'session_candidates', 'cross_session_candidates')


def attach(out, rows, scope):
    c = personnel.Coordinates(out, scope)
    rec = base.index(catalog.recording_entries(out, scope), lambda x: catalog.coords(x, RK))
    rel = base.index(catalog.release_entries(out, scope), lambda x: catalog.coords(x, LK))
    base.index(rows, lambda x: catalog.coords(x, RK))
    check(set_keys(rows), set_keys(rec.values()), 'candidate coverage')
    for pos, original in enumerate(rows):
        x = copy.deepcopy(original)
        k = catalog.coords(x, RK)
        s,b,t,r,f,n = k
        check(rec[k], {key:x[key] for key in rec[k]}, 'recording evidence')
        for key in RK[:4]: x.pop(key)
        x.update(session_id=c.session(s), recording_table_id=c.table(s,b,t), recording_id=c.core.recording(s,b,t,r))
        for field in ARRAYS:
            check(x[field[:-1]+'_count'], len(x[field]), field+' count')
            for v in x[field]:
                q = catalog.coords(v, LK)
                a,h,l,p,j = q
                check(rel[q], {key:v[key] for key in rel[q]}, 'release evidence')
                check(v['same_session'], a==s, 'candidate session flag')
                for key in LK[:3]: v.pop(key)
                v.update(session_id=c.session(a), metadata_block_id=c.block(a,h), release_statement_id=c.id('release_statement',a,h,l))
        out['recording_release_links'].append(dict(record_kind=KIND, recording_release_link_id=c.id('recording_release_link','numbered',*k), origin=dict(dataset=DATASET,positions=[pos]), candidate_evidence=x))


def set_keys(rows):
    return sorted(list(catalog.coords(x,RK)) for x in rows)


def reconstruct(out, scope):
    c = personnel.Coordinates(out, scope)
    statements = base.index(out['release_statements'], lambda x:x['release_statement_id'])
    result = []
    for row in out['recording_release_links']:
        if row['record_kind'] != KIND: continue
        check(row['origin'],dict(dataset=DATASET,positions=[len(result)]),'candidate origin')
        x = copy.deepcopy(row[KIND])
        si,ti,ri = (x.pop(k) for k in ('session_id','recording_table_id','recording_id'))
        t,r = c.t[ti],c.r[ri]
        check(t['session_id'],si,'table session')
        check(r['recording_table_id'],ti,'recording parent')
        x.update(source_id=c.source(si),block_number=t['block_number'],table_number=t['table_number'],row_number=r['row_number'])
        check(row['recording_release_link_id'],c.id('recording_release_link','numbered',*catalog.coords(x,RK)),'link ID')
        for field in ARRAYS:
            check(x[field[:-1]+'_count'],len(x[field]),field+' count')
            for v in x[field]:
                si,bi,st = (v.pop(k) for k in ('session_id','metadata_block_id','release_statement_id'))
                statement=statements[st]
                check(statement['session_id'],si,'statement session')
                check(statement['metadata_block_id'],bi,'statement block')
                v.update(source_id=c.source(si),block_number=c.blocknum(bi,si),line_number=statement['line_number'])
        result.append(x)
    # Recheck evidence and IDs without modifying the supplied common JSON.
    probe=dict(out,recording_release_links=[])
    attach(probe,result,scope)
    check(probe['recording_release_links'],[r for r in out['recording_release_links'] if r['record_kind']==KIND],'candidate reconstruction integrity')
    return result
