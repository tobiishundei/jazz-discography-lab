"""Audit canonical identifiers and primary uniqueness without transformation."""
from collections import Counter
from ..identifiers import REGISTRY, decode
from ..errors import CommonJSONError

PRIMARY = {c:ns+'_id' for c,ns in [('sources','source_document'),('source_snapshots','source_snapshot'),('subjects','subject'),('sessions','session'),('metadata_blocks','metadata_block'),('recording_tables','recording_table'),('recordings','recording'),('personnel_segments','personnel_segment'),('personnel_references','personnel_reference'),('personnel_links','personnel_link'),('personnel_conditions','personnel_condition'),('personnel_condition_links','personnel_condition_link'),('reference_impacts','reference_impact'),('release_statements','release_statement'),('release_identifiers','release_identifier'),('recording_release_references','recording_release_reference')]}
FIELDS={ns+'_id':ns for ns in (*REGISTRY,'recording_release_link')}
FIELDS.update(target_session_id='session',target_metadata_block_id='metadata_block',date_metadata_block_id='metadata_block',personnel_metadata_block_id='metadata_block')

def validate_identifiers(out):
    counts=Counter(); errors=[]
    def check(value,ns,path):
        try: decode(value,ns); counts[ns]+=1
        except ValueError as exc: errors.append(f'{path}: {exc}')
    def walk(value,path):
        if isinstance(value,dict):
            for k,v in value.items():
                if k in FIELDS and v is not None: check(v,FIELDS[k],f'{path}.{k}')
                elif k=='target_id' and 'identity_kind' in value:
                    kind=value['identity_kind']; check(v,{'numbered':'release_catalog_number','special':'release_identifier'}.get(kind,'invalid'),f'{path}.{k}')
                elif isinstance(v,(dict,list)): walk(v,f'{path}.{k}')
        elif isinstance(value,list):
            for i,v in enumerate(value): walk(v,f'{path}[{i}]')
    for col,key in PRIMARY.items():
        seen=set()
        for i,row in enumerate(out[col]):
            v=row.get(key)
            if not isinstance(v,str): errors.append(f'{col}[{i}]: missing or invalid {key}'); continue
            if v in seen: errors.append(f'{col}[{i}]: duplicate {key}')
            seen.add(v)
    for col,field,key in [('release_identifiers','catalog_numbers','release_catalog_number_id'),('recording_release_references','catalog_entries','recording_catalog_number_id')]:
        seen=set()
        for i,row in enumerate(out[col]):
            for j,item in enumerate(row.get(field,[])):
                v=item.get(key)
                if not isinstance(v,str) or v in seen: errors.append(f'{col}[{i}].{field}[{j}]: missing or duplicate {key}')
                else: seen.add(v)
    walk(out,'$')
    if errors: raise CommonJSONError(f'{len(errors)} identifier errors\n'+'\n'.join(errors[:20]))
    return dict(sorted(counts.items()))
