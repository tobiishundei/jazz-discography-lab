"""G-4 B: independent existence and coordinate checks on common JSON."""
from collections import Counter
from ..identifiers import decode
from ..errors import CommonJSONError
from .identifiers import PRIMARY, FIELDS


def validate_references(out):
    registry = {}
    counts = Counter()
    def require(ok, path):
        if not ok:
            raise CommonJSONError('Reference integrity: ' + path)
    def parts(value, ns=None):
        return decode(value, ns)[1]
    def register(row, key):
        value = row[key]
        require(value not in registry, 'duplicate ' + value)
        registry[value] = row
    for col, key in PRIMARY.items():
        for row in out[col]:
            register(row, key)
    for col, field, key in [('release_identifiers','catalog_numbers','release_catalog_number_id'), ('recording_release_references','catalog_entries','recording_catalog_number_id')]:
        for row in out[col]:
            for item in row[field]:
                register(item, key)
    for row in out['recording_release_links']:
        if row['record_kind'] in ('numbered_link_result','special_link_result'):
            register(row, 'recording_release_link_id')
    def lookup(value, path):
        require(value in registry, path + ': missing ' + str(value))
        counts['resolved_id_occurrences'] += 1
        return registry[value]
    def walk(obj, path):
        if isinstance(obj, dict):
            for key, value in obj.items():
                p = path + '.' + key
                if key in FIELDS and value is not None:
                    decode(value, FIELDS[key]); lookup(value,p)
                elif key == 'target_id' and 'identity_kind' in obj:
                    decode(value, {'numbered':'release_catalog_number','special':'release_identifier'}.get(obj['identity_kind'],'invalid')); lookup(value,p)
                elif isinstance(value,(dict,list)):
                    walk(value,p)
            for child, parent in [('metadata_block_id','session_id'),('recording_table_id','session_id'),('recording_id','recording_table_id'),('release_statement_id','metadata_block_id'),('personnel_segment_id','metadata_block_id'),('personnel_condition_id','personnel_segment_id'),('target_metadata_block_id','target_session_id'),('date_metadata_block_id','session_id'),('personnel_metadata_block_id','session_id')]:
                if child in obj and parent in obj and obj[child] is not None:
                    require(obj[parent] is not None,path+': missing parent'); a,b=parts(obj[child]),parts(obj[parent]); require(a[:len(b)]==b,path+': '+child+' / '+parent); counts['parent_pairs']+=1
            if 'target_metadata_block_id' in obj and 'target_session_id' in obj:
                require((obj['target_metadata_block_id'] is None)==(obj['target_session_id'] is None),path+': partial target')
        elif isinstance(obj,list):
            for i,value in enumerate(obj): walk(value,f'{path}[{i}]')
    walk(out,'$')
    def same(value, expected, path):
        require(parts(value)==tuple(expected),path); counts['coordinate_checks']+=1
    def coord(row,key):
        v=row[key]; require(type(v) is int and v>0,key); return str(v)
    for col,key in PRIMARY.items():
        for r in out[col]:
            i=r[key]; p=parts(i)
            if col=='sources': expected=(r['source_document_key'],)
            elif col=='source_snapshots': expected=parts(r['source_document_id'])+(r['content_sha256'],)
            elif col=='subjects': expected=parts(r['source_document_id'])+(r['subject_key'],)
            elif col=='sessions': expected=parts(r['source_snapshot_id'])+(r['source_session_id'],)
            elif col=='metadata_blocks': expected=parts(r['session_id'])+(coord(r,'block_number'),)
            elif col=='recording_tables':
                expected=parts(r['metadata_block_id'])+(coord(r,'table_number'),)
                require(expected[-2]==coord(r,'block_number'),i+' block'); require(registry[r['metadata_block_id']]['block_type']=='recordings',i+' block type')
            elif col=='recordings': expected=parts(r['recording_table_id'])+(coord(r,'row_number'),)
            elif col=='personnel_segments': expected=parts(r['metadata_block_id'])+(coord(r,'segment_number'),)
            elif col=='personnel_references': expected=parts(r['metadata_block_id'])
            elif col=='personnel_links': expected=parts(r['recording_table_id'])
            elif col=='personnel_conditions': expected=parts(r['personnel_segment_id'])+(coord(r,'condition_number'),)
            elif col=='personnel_condition_links': expected=parts(r['personnel_condition_id'])
            elif col=='reference_impacts':
                expected=(r['personnel_condition_id'],r['personnel_link_id'])
                condition=registry[r['personnel_condition_id']]; link=registry[r['personnel_link_id']]
                require(link['target_metadata_block_id']==condition['metadata_block_id'],i+' impact target')
            elif col=='release_statements': expected=parts(r['metadata_block_id'])+(coord(r,'line_number'),)
            elif col=='release_identifiers': expected=parts(r['release_statement_id'])+(coord(r,'part_number'),)
            elif col=='recording_release_references': expected=parts(r['recording_id'])+(coord(r,'reference_number'),)
            else: raise ValueError(col)
            same(i,expected,i)
            for field,k in [('catalog_numbers','release_catalog_number_id'),('catalog_entries','recording_catalog_number_id')]:
                if (col,field) not in [('release_identifiers','catalog_numbers'),('recording_release_references','catalog_entries')]: continue
                for n,item in enumerate(r[field],1):
                    same(item[k],p+(str(n),),k)
                    if 'number_index' in item: require(coord(item,'number_index')==str(n),k+' index')
    # Logical link IDs must resolve to the actual reference or numbered catalog entry.
    identities={(decode(i)[0],parts(i)):i for i in registry}
    for i in registry:
        ns,p=decode(i)
        if ns=='recording_release_link':
            target='recording_catalog_number' if p[0]=='numbered' else 'recording_release_reference'
            require((target,p[1:]) in identities,i+' recording parent'); counts['logical_link_parents']+=1
    return dict(sorted(counts.items()))
