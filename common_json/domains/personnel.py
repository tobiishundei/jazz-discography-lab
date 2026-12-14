"""Personnel conversion and inverse consistency projection for one snapshot."""
import copy
import hashlib
from . import session_recording as base
from ..identifiers import identifier, decode
from ..references import SnapshotScope, CoordinateIndex
from ..serialization import check
from ..errors import CommonJSONError

PAIRS = dict(personnel='personnel_segments', references='personnel_references', personnel_links='personnel_links', personnel_conditions='personnel_conditions', condition_links='personnel_condition_links', reference_impacts='reference_impacts')
SCOPE = base.DOMAINS + tuple(PAIRS)

class Coordinates:
    def __init__(self, out, scope):
        self.s = base.index(out['sessions'], lambda r:r['session_id'])
        self.b = base.index(out['metadata_blocks'], lambda r:r['metadata_block_id'])
        self.t = base.index(out['recording_tables'], lambda r:r['recording_table_id'])
        self.r = base.index(out['recordings'], lambda r:r['recording_id'])
        self.seg = {}; self.cond = {}; self.link = {}
        self.scope = scope
        self.core = CoordinateIndex(out, scope)
    def id(self, ns, *p):
        return self.scope.id(ns, *p)
    def session(self,s): return self.core.session(s)
    def block(self,s,b): return self.core.block(s,b)
    def table(self,s,b,t): return self.core.table(s,b,t)
    def segment(self,s,b,g):
        i=self.id('personnel_segment',s,b,g); self.seg[i]; return i
    def condition(self,s,b,g,c):
        i=self.id('personnel_condition',s,b,g,c); self.cond[i]; return i
    def source(self,i): return self.s[i]['source_session_id']
    def blocknum(self,i,s):
        b=self.b[i]; check(b['session_id'],s,'block parent'); return b['block_number']
    def tablecoords(self,i,s):
        t=self.t[i]; check(t['session_id'],s,'table parent'); return dict(recording_block_number=t['block_number'],table_number=t['table_number'])

def move(x,old,new,fn): x[new]=fn(x.pop(old))
def target_forward(x,c):
    s=x.pop('target_source_id'); b=x.pop('target_block_number')
    if (s is None)!=(b is None): raise CommonJSONError('Partial target coordinates')
    x['target_session_id']=None if s is None else c.session(s)
    x['target_metadata_block_id']=None if b is None else c.block(s,b)
def target_reverse(x,c):
    s=x.pop('target_session_id'); b=x.pop('target_metadata_block_id')
    if (s is None)!=(b is None): raise CommonJSONError('Partial target IDs')
    x['target_source_id']=None if s is None else c.source(s)
    x['target_block_number']=None if b is None else c.blocknum(b,s)
def table_forward(x,c):
    s=x.pop('source_id'); b=x.pop('recording_block_number'); t=x.pop('table_number'); x.update(session_id=c.session(s),recording_table_id=c.table(s,b,t)); return s,b,t
def table_reverse(x,c):
    s=x.pop('session_id'); x.update(source_id=c.source(s),**c.tablecoords(x.pop('recording_table_id'),s))
def register(index,key,row):
    if key in index: raise CommonJSONError('Duplicate '+key)
    index[key]=row

def convert(data,schema,raw,key,name):
    out=base.convert({k:data[k] for k in base.DOMAINS},schema,raw,key,name); c=Coordinates(out, SnapshotScope(key, hashlib.sha256(raw).hexdigest()))
    for d,col in PAIRS.items():
        seen=set()
        for original in data[d]:
            x=copy.deepcopy(original)
            if d=='reference_impacts':
                ci=c.condition(x.pop('condition_source_id'),x.pop('condition_block_number'),x.pop('segment_number'),x.pop('condition_number'))
                s,b,t=table_forward(x,c); x.pop('session_id'); x.pop('recording_table_id'); li=c.id('personnel_link',s,b,t); c.link[li]
                i=identifier('reference_impact',ci,li); x.update(reference_impact_id=i,personnel_condition_id=ci,personnel_link_id=li)
            elif d=='personnel_links':
                s,b,t=table_forward(x,c); i=c.id('personnel_link',s,b,t); x['personnel_link_id']=i
                for old,new in [('date_block_number','date_metadata_block_id'),('personnel_block_number','personnel_metadata_block_id')]: move(x,old,new,lambda n:None if n is None else c.block(s,n))
                target_forward(x,c); x.pop('section'); x.pop('session_title'); register(c.link,i,x)
            else:
                s=x.pop('source_id'); b=x.pop('block_number'); x.update(session_id=c.session(s),metadata_block_id=c.block(s,b))
                if d=='personnel':
                    i=c.id('personnel_segment',s,b,x['segment_number']); x['personnel_segment_id']=i; x.pop('section'); x.pop('session_title'); register(c.seg,i,x)
                elif d=='references':
                    i=c.id('personnel_reference',s,b); x['personnel_reference_id']=i; target_forward(x,c)
                else:
                    g=x.pop('segment_number'); n=x.pop('condition_number'); x['personnel_segment_id']=c.segment(s,b,g)
                    ci=c.id('personnel_condition',s,b,g,n); x['personnel_condition_id']=ci
                    if d=='personnel_conditions':
                        i=ci; x['condition_number']=n; register(c.cond,i,x)
                    else:
                        c.cond[ci]; i=c.id('personnel_condition_link',s,b,g,n); x['personnel_condition_link_id']=i
                        for a in x['applicable_tables']: table_forward(a,c)
                        for a in x['recording_candidates']:
                            ss,bb,tt=table_forward(a,c); ri=c.id('recording',ss,bb,tt,a.pop('row_number')); c.core.recording(ss,bb,tt, int(decode(ri)[1][-1])); a['recording_id']=ri
            if i in seen: raise CommonJSONError('Duplicate '+i)
            seen.add(i); out[col].append(x)
    out['manifest']['dataset_scope']=list(SCOPE); out['quality']['collection_counts']={k:len(v) for k,v in out.items() if isinstance(v,list)}
    check(data, reconstruct(out, c.scope), "personnel source consistency")
    return out

def reconstruct(out, scope):
    result=base.reconstruct(out); c=Coordinates(out, scope)
    c.seg=base.index(out['personnel_segments'],lambda x:x['personnel_segment_id']); c.cond=base.index(out['personnel_conditions'],lambda x:x['personnel_condition_id']); c.link=base.index(out['personnel_links'],lambda x:x['personnel_link_id'])
    for d,col in PAIRS.items():
        result[d]=[]
        for row in out[col]:
            x=copy.deepcopy(row)
            if d=='reference_impacts':
                x.pop('reference_impact_id'); cond=c.cond[x.pop('personnel_condition_id')]; link=c.link[x.pop('personnel_link_id')]; seg=c.seg[cond['personnel_segment_id']]
                x.update(condition_source_id=c.source(cond['session_id']),condition_block_number=c.blocknum(cond['metadata_block_id'],cond['session_id']),segment_number=seg['segment_number'],condition_number=cond['condition_number'],source_id=c.source(link['session_id']),**c.tablecoords(link['recording_table_id'],link['session_id']))
            elif d=='personnel_links':
                x.pop('personnel_link_id'); s=x['session_id']; table_reverse(x,c)
                for old,new in [('date_metadata_block_id','date_block_number'),('personnel_metadata_block_id','personnel_block_number')]: move(x,old,new,lambda i:None if i is None else c.blocknum(i,s))
                target_reverse(x,c); x.update(base.context(c.s[s]))
            else:
                s=x.pop('session_id'); x.update(source_id=c.source(s),block_number=c.blocknum(x.pop('metadata_block_id'),s))
                if d=='personnel': x.pop('personnel_segment_id'); x.update(base.context(c.s[s]))
                elif d=='references': x.pop('personnel_reference_id'); target_reverse(x,c)
                else:
                    seg=c.seg[x.pop('personnel_segment_id')]; x['segment_number']=seg['segment_number']; cond=c.cond[x.pop('personnel_condition_id')]; x['condition_number']=cond['condition_number']
                    if d=='condition_links':
                        x.pop('personnel_condition_link_id')
                        for a in x['applicable_tables']: table_reverse(a,c)
                        for a in x['recording_candidates']:
                            r=c.r[a.pop('recording_id')]; check(r['recording_table_id'],a['recording_table_id'],'candidate table'); a['row_number']=r['row_number']; table_reverse(a,c)
            result[d].append(x)
    return result
