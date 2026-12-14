"""Session and recording conversion; inverse projection used for consistency checks."""
import copy
import hashlib
from ..identifiers import identifier
from ..serialization import canonical, check
from ..references import SnapshotScope, CoordinateIndex
from ..errors import CommonJSONError

DOMAINS = ("sessions", "metadata", "recording_tables", "recordings")

def index(rows, key):
    result = {}
    for row in rows:
        k = key(row)
        if k in result:
            raise CommonJSONError(f'Duplicate identity: {k}')
        result[k] = row
    return result

def context(s):
    return dict(source_id=s['source_session_id'], section=s['section'], session_title=s['title_raw'])

def convert(data, schema, raw, document_key, name):
    canonical(data)
    if set(data) != set(DOMAINS):
        raise CommonJSONError("Expected four session/recording datasets")
    h = hashlib.sha256(raw).hexdigest()
    def ident(ns, *parts): return identifier(ns, document_key, h, *parts)
    out = {k: [] if v.get('type') == 'array' else {} for k,v in schema['properties'].items()}
    out.update(schema_version='0.1.0', identifier_encoding_version='v1')
    doc = identifier('source_document', document_key)
    snap = ident('source_snapshot')
    out['sources'] = [dict(source_document_id=doc, source_document_key=document_key, name=name)]
    out['source_snapshots'] = [dict(source_snapshot_id=snap, source_document_id=doc, content_sha256=h, content_size_bytes=len(raw))]
    out['manifest'] = {'dataset_scope': list(DOMAINS), 'status': 'partial_implementation'}
    meta = index(data['metadata'], lambda x:(x['source_id'],x['block_number']))
    sessions = index(data['sessions'], lambda x:x['source_id'])
    for sid,s in sessions.items():
        si = ident('session',sid)
        out['sessions'].append(dict(session_id=si, source_snapshot_id=snap, source_session_id=sid, section=s['section'], title_raw=s['title']))
        for n,b in enumerate(s['blocks'],1):
            m=meta[(sid,n)]
            out['metadata_blocks'].append(dict(metadata_block_id=ident('metadata_block',sid,n),session_id=si,block_number=n,block_type=m['block_type'],tag=b['tag'],classes=copy.deepcopy(b['classes']),html_raw=b['html'],text_raw=b['text']))
    for t in data['recording_tables']:
        sid,b,n=t['source_id'],t['block_number'],t['table_number']
        if meta[(sid,b)]['block_type']!='recordings': raise CommonJSONError('Invalid table parent')
        si=ident('session',sid); ti=ident('recording_table',sid,b,n)
        out['recording_tables'].append(dict(recording_table_id=ti,metadata_block_id=ident('metadata_block',sid,b),session_id=si,block_number=b,table_number=n,date_candidate=copy.deepcopy(t['date_candidate']),personnel_candidate=copy.deepcopy(t['personnel_candidate'])))
        for r in t['recordings']:
            out['recordings'].append(dict(recording_id=ident('recording',sid,b,n,r['row_number']),recording_table_id=ti,session_id=si,**copy.deepcopy(r)))
    out['quality']={'collection_counts':{k:len(v) for k,v in out.items() if isinstance(v,list)}}
    restored = reconstruct(out)
    check(data, restored, "session/recording source consistency")
    scope = SnapshotScope(document_key, h)
    coordinates = CoordinateIndex(out, scope)
    for collection, namespace in (("sessions", "session"), ("metadata_blocks", "metadata_block"), ("recording_tables", "recording_table"), ("recordings", "recording")):
        for row in out[collection]:
            coordinates.coordinates(row[namespace + "_id"])
    return out

def reconstruct(out):
    ss=index(out['sessions'],lambda x:x['session_id']); bs=index(out['metadata_blocks'],lambda x:x['metadata_block_id']); ts=index(out['recording_tables'],lambda x:x['recording_table_id']); index(out['recordings'],lambda x:x['recording_id'])
    result={k:[] for k in DOMAINS}; nested={}; tables={}
    for s in ss.values():
        x=dict(source_id=s['source_session_id'],section=s['section'],title=s['title_raw'],blocks=[]); nested[s['session_id']]=x; result['sessions'].append(x)
    for b in bs.values():
        s=ss[b['session_id']]; blocks=nested[b['session_id']]['blocks']
        check(b['block_number'],len(blocks)+1,'block order')
        blocks.append(dict(tag=b['tag'],classes=b['classes'],text=b['text_raw'],html=b['html_raw']))
        result['metadata'].append(dict(**context(s),**{k:b[k] for k in ('block_number','block_type','text_raw','html_raw')}))
    for t in ts.values():
        s=ss[t['session_id']]; b=bs[t['metadata_block_id']]; check([b['session_id'],b['block_number'],b['block_type']],[t['session_id'],t['block_number'],'recordings'],'table parent')
        x=dict(**context(s),**{k:t[k] for k in ('block_number','table_number','date_candidate','personnel_candidate')},recordings=[]); tables[t['recording_table_id']]=x; result['recording_tables'].append(x)
    for r in out['recordings']:
        t=ts[r['recording_table_id']]; check(r['session_id'],t['session_id'],'recording parent'); s=ss[r['session_id']]
        x={k:r[k] for k in ('row_number','session_row_number','explicit_number','matrix_raw','title_raw','releases_raw')}; tables[r['recording_table_id']]['recordings'].append(x)
        result['recordings'].append(dict(**context(s),block_number=t['block_number'],table_number=t['table_number'],**{k:r[k] for k in ('row_number','matrix_raw','title_raw','releases_raw')}))
    return copy.deepcopy(result)
