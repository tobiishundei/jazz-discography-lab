"""Catalog evidence conversion; parsed recording references are auxiliary input."""
import copy
import hashlib
from . import statements
from .. import personnel, session_recording as base
from ...references import SnapshotScope
from ...serialization import check
from ...errors import CommonJSONError

REC = 'generated/recording-catalog-entries'
REL = 'generated/release-catalog-entries'
SCOPE = statements.SCOPE + (REC, REL)
RKEY = ('source_id','block_number','table_number','row_number','reference_number')
LKEY = ('source_id','block_number','line_number','part_number')

def coords(row, keys):
    return tuple(row[k] for k in keys)

def release_entries(out, scope):
    c = personnel.Coordinates(out, scope)
    statements = base.index(out['release_statements'], lambda x:x['release_statement_id'])
    result = []
    for x in out['release_identifiers']:
        s = c.source(x['session_id']); b = c.blocknum(x['metadata_block_id'], x['session_id'])
        l = statements[x['release_statement_id']]['line_number']; p = x['part_number']
        for n, v in enumerate(x['catalog_numbers'],1):
            check(v['release_catalog_number_id'], c.id('release_catalog_number',s,b,l,p,n),'release catalog ID')
            result.append(dict(source_id=s,block_number=b,line_number=l,part_number=p,number_index=n,label=v.get('label',x['label']),catalog_number_raw=v['catalog_number_raw'],region_raw=v.get('region_raw'),annotations_raw=copy.deepcopy(v.get('annotations_raw',[])),catalog_status=x['catalog_status'],part_raw=x['part_raw'],slash_identifier_assignment_verified=x.get('slash_identifier_assignment_verified')))
    return result

def attach(out, recordings, entries, scope):
    c = personnel.Coordinates(out, scope)
    groups = {}
    base.index(entries,lambda x:coords(x,RKEY)+ (x['number_index'],))
    for x in entries:
        groups.setdefault(coords(x,RKEY),[]).append(x)
    for recording in recordings:
        for original in recording['release_references']:
            k = coords(original,RKEY); s,b,t,r,f = k
            check(list(k[:4]),list(coords(recording,RKEY[:4])),'reference parent')
            ri=c.core.recording(s,b,t,r); parent=c.r[ri]
            ti=c.table(s,b,t); si=c.session(s)
            check(parent['recording_table_id'],ti,'recording table')
            x=copy.deepcopy(original)
            for field in RKEY[:-1]: x.pop(field)
            x.update(recording_id=ri,recording_table_id=ti,session_id=si,recording_release_reference_id=c.id('recording_release_reference',*k))
            x['catalog_entries']=[]
            group=groups.pop(k,[])
            check(len(group),len(x['catalog_numbers']),'catalog count')
            for n,(entry,number) in enumerate(zip(group,x['catalog_numbers']),1):
                expected=dict(zip(RKEY,k)); expected.update(number_index=n,label=number.get('label',x['label']),reference_label=x['label'],catalog_number_raw=number['catalog_number_raw'],region_raw=number.get('region_raw'),annotations_raw=number.get('annotations_raw',[]),catalog_status=x['catalog_status'],reference_raw=x['reference_raw'],matrix_raw=parent['matrix_raw'],title_raw=parent['title_raw'],mixed_labels=x.get('mixed_labels',False),mixed_catalog=x.get('mixed_catalog',False),slash_identifier_assignment_verified=x.get('slash_identifier_assignment_verified'))
                check(entry,expected,'recording catalog evidence')
                v=copy.deepcopy(entry)
                for field in (*RKEY,'reference_label','reference_raw','matrix_raw','title_raw'): v.pop(field)
                v['recording_catalog_number_id']=c.id('recording_catalog_number',*k,n)
                x['catalog_entries'].append(v)
            if group: x['reference_label']=x['label']
            out['recording_release_references'].append(x)
    if groups: raise CommonJSONError('Unconsumed catalog entries')
    base.index(out['recording_release_references'],lambda x:x['recording_release_reference_id'])

def recording_entries(out, scope):
    c=personnel.Coordinates(out, scope); result=[]
    for x in out['recording_release_references']:
        si=x['session_id']; s=c.source(si); t=c.t[x['recording_table_id']]; r=c.r[x['recording_id']]
        check(t['session_id'],si,'table session'); check(r['recording_table_id'],x['recording_table_id'],'recording parent')
        k=(s,t['block_number'],t['table_number'],r['row_number'],x['reference_number'])
        check(x['recording_release_reference_id'],c.id('recording_release_reference',*k),'reference ID')
        for n,v in enumerate(x['catalog_entries'],1):
            e=copy.deepcopy(v); check(e.pop('recording_catalog_number_id'),c.id('recording_catalog_number',*k,n),'catalog ID'); check(e['number_index'],n,'number index')
            e.update(zip(RKEY,k)); e.update(reference_label=x['reference_label'],reference_raw=x['reference_raw'],matrix_raw=r['matrix_raw'],title_raw=r['title_raw']); result.append(e)
    return result


def convert(data, recording_results, schema, raw, key, name):
    scope = SnapshotScope(key, hashlib.sha256(raw).hexdigest())
    out = statements.convert({k:data[k] for k in statements.SCOPE}, schema, raw, key, name)
    check([list(coords(r,RKEY[:-1])) for r in recording_results], [list(coords(r,RKEY[:-1])) for r in data['recordings']], 'recording result order')
    for r, original in zip(recording_results, data['recordings']):
        check({k:r[k] for k in original}, original, 'recording source fields')
    attach(out, recording_results, data[REC], scope)
    out['manifest']['dataset_scope'] = list(SCOPE)
    out['quality']['collection_counts'] = {k:len(v) for k,v in out.items() if isinstance(v,list)}
    check(data, reconstruct(out, scope), 'catalog source consistency')
    return out

def reconstruct(out, scope):
    result = statements.reconstruct(out, scope)
    result[REC] = recording_entries(out, scope)
    result[REL] = release_entries(out, scope)
    return result
