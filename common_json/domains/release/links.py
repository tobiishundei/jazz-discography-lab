"""G-4 reversible numbered and special link results."""
import copy
import hashlib
from . import catalog, special, statements as release
from .. import personnel, session_recording as base
from ...serialization import check
from ...references import SnapshotScope
from ...errors import CommonJSONError
from . import candidates as candidate

NUMBERED='generated/numbered-links'
SPECIAL='generated/special-links'
SCOPE=candidate.SCOPE+(NUMBERED,SPECIAL)
KINDS={NUMBERED:'numbered_link_result',SPECIAL:'special_link_result'}


def attach(out, rows, dataset, evidence, targets, scope):
    c=personnel.Coordinates(out, scope)
    numbered=dataset==NUMBERED
    rk=candidate.RK if numbered else catalog.RKEY
    lk=candidate.LK if numbered else catalog.LKEY
    arrays=(candidate.ARRAYS if numbered else ())+('link_candidates','adopted_candidates')
    src=base.index(evidence,lambda x:catalog.coords(x,rk))
    dst=base.index(targets,lambda x:catalog.coords(x,lk))
    check(sorted(map(list,src)),sorted(map(list,base.index(rows,lambda x:catalog.coords(x,rk)))),'link coverage')
    kind=KINDS[dataset]
    for pos,original in enumerate(rows):
        x=copy.deepcopy(original); k=catalog.coords(x,rk); s,b,t,r=k[:4]
        check(src[k],{key:x[key] for key in src[k]},'source evidence')
        for key in rk[:4]: x.pop(key)
        x.update(session_id=c.session(s),recording_table_id=c.table(s,b,t),recording_id=c.core.recording(s,b,t,r))
        for field in arrays:
            check(x[field[:-1]+'_count'],len(x[field]),field+' count')
            for v in x[field]:
                q=catalog.coords(v,lk); a,h,l,p=q[:4]
                check(dst[q],{key:v[key] for key in dst[q]},'target evidence')
                if numbered: check(v['same_session'],a==s,'session flag')
                for key in lk[:3]: v.pop(key)
                v.update(session_id=c.session(a),metadata_block_id=c.block(a,h),release_statement_id=c.id('release_statement',a,h,l))
        if any(v not in x['link_candidates'] for v in x['adopted_candidates']): raise CommonJSONError('Adopted candidate absent from selected candidates')
        out['recording_release_links'].append(dict(record_kind=kind,recording_release_link_id=c.id('recording_release_link','numbered' if numbered else 'special',*k),origin=dict(dataset=dataset,positions=[pos]),**{kind:x}))


def reconstruct_rows(out,dataset,evidence,targets,scope):
    c=personnel.Coordinates(out, scope); kind=KINDS[dataset]; numbered=dataset==NUMBERED
    arrays=(candidate.ARRAYS if numbered else ())+('link_candidates','adopted_candidates')
    statements=base.index(out['release_statements'],lambda x:x['release_statement_id']); result=[]
    selected=[r for r in out['recording_release_links'] if r['record_kind']==kind]
    for row in selected:
        x=copy.deepcopy(row[kind]); si,ti,ri=(x.pop(k) for k in ('session_id','recording_table_id','recording_id'))
        t,r=c.t[ti],c.r[ri]; check(t['session_id'],si,'table session'); check(r['recording_table_id'],ti,'recording parent')
        x.update(source_id=c.source(si),block_number=t['block_number'],table_number=t['table_number'],row_number=r['row_number'])
        for field in arrays:
            for v in x[field]:
                si,bi,st=(v.pop(k) for k in ('session_id','metadata_block_id','release_statement_id')); statement=statements[st]
                check(statement['session_id'],si,'statement session'); check(statement['metadata_block_id'],bi,'statement block')
                v.update(source_id=c.source(si),block_number=c.blocknum(bi,si),line_number=statement['line_number'])
        result.append(x)
    probe=dict(out,recording_release_links=[]); attach(probe,result,dataset,evidence,targets,scope)
    check(probe['recording_release_links'],selected,'link reconstruction integrity')
    return result


def reconstruct(out, scope):
    result = special.reconstruct(out, scope)
    result[candidate.DATASET] = candidate.reconstruct(out, scope)
    result[NUMBERED] = reconstruct_rows(out, NUMBERED, result[candidate.DATASET], result[catalog.REL], scope)
    result[SPECIAL] = reconstruct_rows(out, SPECIAL, result[special.SPECIAL]['recording'], result[special.SPECIAL]['release'], scope)
    return result


def convert(data, recording_results, schema, raw, key, name):
    scope = SnapshotScope(key, hashlib.sha256(raw).hexdigest())
    out = special.convert({k:data[k] for k in special.SCOPE}, recording_results, schema, raw, key, name)
    candidate.attach(out, data[candidate.DATASET], scope)
    attach(out, data[NUMBERED], NUMBERED, data[candidate.DATASET], data[catalog.REL], scope)
    attach(out, data[SPECIAL], SPECIAL, data[special.SPECIAL]['recording'], data[special.SPECIAL]['release'], scope)
    out['manifest']['dataset_scope'] = list(SCOPE)
    out['quality']['collection_counts'] = {k:len(v) for k,v in out.items() if isinstance(v,list)}
    check(data, reconstruct(out, scope), 'link source consistency')
    return out
