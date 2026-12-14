"""Independent G-4 C audit of link evidence and occurrences."""
from collections import Counter, defaultdict
import json
from ..identifiers import decode
from ..errors import CommonJSONError

KINDS = dict(candidate_evidence='link-candidates', numbered_link_result='numbered-links', special_link_result='special-links', integrated_link_result='integrated-recordings', reverse_index='release-reverse-index', review_required_link='review-required-links', review_required_recording_link='review-required-recordings')
ARRAYS = ('exact_candidates','session_candidates','cross_session_candidates','link_candidates','adopted_candidates')

def canonical(x):
    return json.dumps(x, sort_keys=True, ensure_ascii=False, allow_nan=False)

def validate_link_occurrences(out):
    counts = Counter()
    def require(ok, message):
        if not ok: raise CommonJSONError('Link integrity: '+message)
    def parts(i, ns=None): return decode(i, ns)[1]
    def coords(p): return (p[2], *(int(x) for x in p[3:]))
    def raw(payload, prefix):
        x = dict(payload)
        if 'recording_id' in x:
            p = parts(x.pop('recording_id'),'recording')
            require(parts(x.pop('session_id'),'session')==p[:3], 'recording session')
            require(parts(x.pop('recording_table_id'),'recording_table')==p[:-1], 'recording table')
            require(p[:2]==prefix,'recording snapshot')
            x.update(zip(('source_id','block_number','table_number','row_number'),coords(p)))
        for field in ARRAYS:
            if field not in x: continue
            items=[]
            for v in x[field]:
                v=dict(v)
                if 'release_statement_id' in v:
                    p=parts(v.pop('release_statement_id'),'release_statement')
                    require(parts(v.pop('session_id'),'session')==p[:3],'candidate session')
                    require(parts(v.pop('metadata_block_id'),'metadata_block')==p[:-1],'candidate block')
                    require(p[:2]==prefix,'candidate snapshot')
                    v.update(zip(('source_id','block_number','line_number'),coords(p)))
                items.append(v)
            x[field]=items
        return x
    targets={}
    for r in out['release_identifiers']:
        p=parts(r['release_identifier_id'],'release_identifier')
        if not r['catalog_numbers']: targets[('special',*p)]=r
        for n,v in enumerate(r['catalog_numbers'],1): targets[('numbered',*p,str(n))]=(r,v)
    groups=defaultdict(list); seen=set(); primary={}; evidence={}; copies=defaultdict(list)
    for w in out['recording_release_links']:
        k=w['record_kind']; o=w['origin']; pos=o['positions']
        require(k in KINDS,'unknown kind')
        require(o['dataset']=='generated/'+KINDS[k],'origin dataset')
        require(len(pos)==(3 if k in ('integrated_link_result','review_required_recording_link') else 1) and all(type(n) is int and n>=0 for n in pos),'origin positions')
        key=(k,tuple(pos)); require(key not in seen,'duplicate occurrence'); seen.add(key); groups[k].append(tuple(pos))
        counts['occurrences']+=1
        if k=='reverse_index': continue
        i=w['recording_release_link_id']; p=parts(i,'recording_release_link'); x=raw(w[k],p[1:3]); numbered=p[0]=='numbered'
        fields=('source_id','block_number','table_number','row_number','reference_number')+ (('number_index',) if numbered else ())
        require(tuple(x[f] for f in fields)==coords(p[1:]),i+' coordinates')
        require(('number_index' in x)==numbered,i+' number presence')
        for field in ARRAYS:
            if field not in x: continue
            require(type(x[field[:-1]+'_count']) is int and x[field[:-1]+'_count']==len(x[field]),i+' candidate count')
            for v in x[field]:
                q=(*p[1:3],v['source_id'],*(str(v[f]) for f in ('block_number','line_number','part_number')))
                target=('numbered',*q,str(v['number_index'])) if numbered else ('special',*q)
                require(target in targets,i+' candidate target')
                require(('number_index' in v)==numbered,i+' target number presence')
                if numbered:
                    r,n=targets[target]
                    for f in ('catalog_number_raw','region_raw','annotations_raw'):
                        require(canonical(v[f])==canonical(n.get(f,[] if f=='annotations_raw' else None)),i+' target '+f)
                    require(v['label']==n.get('label',r['label']),i+' target label')
                    require(v['same_session']==(v['source_id']==x['source_id']),i+' same session')
                    if field=='cross_session_candidates': require(not v['same_session'],i+' cross session')
                    if field in ('exact_candidates','session_candidates'): require(v['same_session'],i+' session candidate')
                counts['candidate_occurrences']+=1
        if k=='candidate_evidence':
            require(i not in evidence,i+' duplicate evidence'); evidence[i]=x; continue
        if k in ('numbered_link_result','special_link_result'):
            require(i not in primary,i+' duplicate result'); primary[i]=x
            require(numbered==(k=='numbered_link_result'),i+' kind')
            status=x['link_status']; adopted=x['adopted_candidates']; selected=x['link_candidates']
            require(not (Counter(map(canonical,adopted))-Counter(map(canonical,selected))),i+' adopted subset')
            a=status in ('linked_exact','linked_region_missing','linked_title_reference'); r=status in ('review_multiple_exact','review_multiple_numberless','review_multiple_title_reference','review_session_candidates','review_cross_session','unmatched'); s=status in ('release_status_only','recording_status_only')
            require(a or r or s,i+' unknown status')
            require(x['source_link_adopted'] is a and x['review_required'] is r,i+' flags')
            require(len(adopted)==int(a),i+' adopted cardinality')
            if s: require(not selected and not numbered,i+' status only')
            counts['adopted' if a else 'review' if r else 'status_only']+=1
            counts['selected_candidates']+=len(selected)
        else: copies[k].append((i,x))
    for k,positions in groups.items():
        if positions and len(positions[0])==1: require(sorted(positions)==[(n,) for n in range(len(positions))],k+' position coverage')
    require(set(evidence)=={i for i in primary if parts(i)[0]=='numbered'},'evidence coverage')
    for i,x in evidence.items(): require(all(f in primary[i] and canonical(v)==canonical(primary[i][f]) for f,v in x.items()),i+' evidence copy')
    for k,rows in copies.items():
        for i,x in rows: require(i in primary and canonical(x)==canonical(primary[i]),i+' '+k+' copy')
    require(Counter(i for i,x in copies['integrated_link_result'])==Counter(primary.keys()),'integrated coverage')
    require(Counter(i for i,x in copies['review_required_link'])==Counter(i for i,x in primary.items() if x['review_required']),'review coverage')
    return dict(sorted(counts.items()))
