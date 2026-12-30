"""Detail retrieval retains original evidence and link status."""
from .queries import documents, IDS, validate, _session_item, _block_reviews
from .session_blocks import recording_blocks

def _detail(db_path, collection, record_id, source_id, *, include_disabled=False, first_recording_table_id=None):
    validate(record_id, source_id, first_recording_table_id)
    for doc in documents(db_path, (source_id,) if source_id else (), include_disabled=include_disabled):
        found = _in_document(doc, collection, record_id, first_recording_table_id)
        if found is not None:
            return found
    return None


def _in_document(doc, collection, record_id, first_recording_table_id=None):
    rows=doc.by(collection,IDS[collection],record_id)
    if not rows: return None
    row=rows[0]; sid=row.get('session_id'); tid=row.get('recording_table_id')
    related={}
    if sid:
        for c in ('sessions','metadata_blocks','recording_tables','recordings','personnel_segments','personnel_references','personnel_links','personnel_conditions','personnel_condition_links','release_statements','release_identifiers','recording_release_references'):
            related[c]=doc.by(c,'session_id',sid)
    blocks = recording_blocks(doc, sid) if collection in ('sessions', 'recordings') and sid else []
    block = None
    if first_recording_table_id is not None:
        block = next((b for b in blocks if b['first_recording_table_id'] == first_recording_table_id), None)
        if block is None:
            return None
        related = _block_related(doc, row, block)
    elif collection=='recordings':
        related['recording_release_references']=doc.by('recording_release_references','recording_id',record_id)
        related['personnel_candidates']=[dict(segment=p,link=l) for p,l in doc.personnel(sid,tid)]
    else:
        related['personnel_candidates']=[dict(segment=p,link=l) for p,l in doc.personnel(sid)]
    segment_ids={p['personnel_segment_id'] for p in related.get('personnel_segments',[])} | {p['segment']['personnel_segment_id'] for p in related['personnel_candidates']}
    for c in ('personnel_conditions','personnel_condition_links'):
        related[c]=[r for r in doc.data[c] if r['personnel_segment_id'] in segment_ids]
    condition_ids={r['personnel_condition_id'] for r in related['personnel_conditions']}
    if block is None:
        related['reference_impacts']=[r for r in doc.data['reference_impacts'] if r['personnel_condition_id'] in condition_ids]
    recording_ids={record_id} if collection=='recordings' else {r['recording_id'] for r in related.get('recordings',[])}
    if collection=='release_identifiers':
        targets={record_id}|{n.get('release_catalog_number_id') for n in row['catalog_numbers']}; targets.discard(None)
        reverse=[r for r in doc.data['recording_release_links'] if r['record_kind']=='reverse_index' and r['reverse_index']['target_id'] in targets]
        related['reverse_index']=reverse
        recording_ids={l['recording_id'] for r in reverse for l in r['reverse_index']['recording_links']}
        related['linked_recordings']=[r for r in doc.data['recordings'] if r['recording_id'] in recording_ids]
    links=doc.data['recording_release_links']
    ids={r['recording_release_link_id'] for r in links if r.get(r['record_kind'],{}).get('recording_id') in recording_ids and 'recording_release_link_id' in r}
    related['recording_release_links']=[r for r in links if r.get('recording_release_link_id') in ids]
    statements={v['release_statement_id'] for r in related['recording_release_links'] for v in r.get(r['record_kind'],{}).get('link_candidates',[]) if 'release_statement_id' in v}
    related['linked_release_identifiers']=[r for r in doc.data['release_identifiers'] if r['release_statement_id'] in statements]
    if block is not None:
        # Release statements are candidates, not asserted assignments.
        related['release_statements'] = [r for r in doc.data['release_statements'] if r['release_statement_id'] in statements]
        related['release_identifiers'] = list(related['linked_release_identifiers'])
        item = _session_item(doc, row, dict(reviews=_block_reviews(block)), block, blocks.index(block) + 1, len(blocks))
    else:
        item = doc.item(collection, row, [])
    if collection in ('sessions', 'recordings') and block is None:
        item['date_place_sources'] = [c['date_place'] for b in blocks for c in b['table_contexts']
                                      if collection == 'sessions' or c['table']['recording_table_id'] == tid]
    if collection == 'sessions':
        item['session_blocks'] = [dict(first_recording_table_id=b['first_recording_table_id'], ordinal=i, recording_count=b['recording_count']) for i, b in enumerate(blocks, 1)]
    return dict(**item,related=related,source=doc.data['sources'],snapshot=doc.data['source_snapshots'])

def _block_related(doc, row, block):
    """Keep original evidence, scoped to the selected logical block.

    Conditions retain their original scope (including references elsewhere).
    Unlinked heading-wide release statements remain on the parent detail.
    """
    table_ids = set(block['recording_table_ids'])
    recording_ids = {r['recording_id'] for r in block['recordings']}
    candidates = list(block['personnel_candidates'])
    segments = {p['segment']['personnel_segment_id']: p['segment'] for p in candidates}
    links = [l for c in block['table_contexts'] for l in c['personnel_links']]
    metadata_ids = {t['metadata_block_id'] for t in block['recording_tables']}
    metadata_ids.update(p['metadata_block_id'] for p in segments.values())
    for c in block['table_contexts']:
        facts = c['date_place']
        metadata_ids.add(facts['source_metadata_block_id'])
        metadata_ids.update(facts['linked_metadata_block_ids'])
    for link in links:
        metadata_ids.update(link.get(key) for key in ('personnel_metadata_block_id', 'target_metadata_block_id'))
    metadata_ids.discard(None)
    return dict(sessions=[row],
                metadata_blocks=[r for r in doc.data['metadata_blocks'] if r['metadata_block_id'] in metadata_ids],
                recording_tables=list(block['recording_tables']), recordings=list(block['recordings']),
                personnel_segments=list(segments.values()), personnel_candidates=candidates,
                personnel_links=links,
                personnel_references=[r for r in doc.data['personnel_references'] if r.get('metadata_block_id') in metadata_ids or r.get('recording_table_id') in table_ids],
                personnel_conditions=list(block['personnel_conditions']),
                personnel_condition_links=list(block['personnel_condition_links']),
                reference_impacts=list(block['reference_impacts']),
                recording_release_references=[r for r in doc.data['recording_release_references'] if r['recording_id'] in recording_ids])


def get_session(db_path, record_id, *, source_id=None, include_disabled=False, first_recording_table_id=None):
    return _detail(db_path, 'sessions', record_id, source_id, include_disabled=include_disabled, first_recording_table_id=first_recording_table_id)
def get_recording(db_path, record_id, *, source_id=None): return _detail(db_path,'recordings',record_id,source_id)
def get_recordings(db_path, record_ids, *, source_id):
    """{record_id: detail} of several recordings of one source, which is read only once."""
    validate(source_id, *record_ids)
    for doc in documents(db_path, (source_id,)):
        return {key: item for key in record_ids if (item := _in_document(doc, 'recordings', key)) is not None}
    return {}
def get_personnel(db_path, record_id, *, source_id=None): return _detail(db_path,'personnel_segments',record_id,source_id)
def get_release(db_path, record_id, *, source_id=None): return _detail(db_path,'release_identifiers',record_id,source_id)
