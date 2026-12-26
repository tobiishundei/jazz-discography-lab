"""Read-only search over active source documents."""
import json
import hashlib
import re
from contextlib import closing
from collections import defaultdict
from jdl.storage import connect_database
from .models import SearchPage, SearchError
from .session_facts import session_date_fact, fact_date_sort_key, fact_pair_matches
from .session_blocks import BLOCK_COLLECTIONS, recording_blocks
from .recording_facts import session_recording_rows, recording_personnel_rows
from .matching import matches, normalized, terms, personnel_matches, release_matches

IDS = dict(sessions='session_id', recordings='recording_id', personnel_segments='personnel_segment_id', release_identifiers='release_identifier_id', recording_release_references='recording_release_reference_id')
COLLECTIONS = ('sessions','metadata_blocks','recording_tables','recordings','personnel_segments','personnel_references','personnel_links','personnel_conditions','personnel_condition_links','reference_impacts','release_statements','release_identifiers','recording_release_references','recording_release_links','sources','source_snapshots','subjects')

class Document:
    def __init__(self, context, data):
        self.context, self.data = context, data
        self.index = {}
    def by(self, collection, field, value):
        key = collection, field
        if key not in self.index:
            index = defaultdict(list)
            for row in self.data[collection]:
                index[row.get(field)].append(row)
            self.index[key] = index
        return self.index[key].get(value, [])
    def item(self, collection, row, evidence):
        return dict(**self.context, record_id=row[IDS[collection]], record=row, matches=evidence)
    def personnel(self, session_id, table_id=None):
        if table_id is None:
            for row in self.by('personnel_segments','session_id',session_id):
                yield row, None
        for link in self.by('personnel_links','session_id',session_id):
            if table_id is not None and link['recording_table_id'] != table_id:
                continue
            block = link.get('target_metadata_block_id')
            if block is not None:
                for row in self.by('personnel_segments','metadata_block_id',block):
                    yield row, link

def documents(db_path, source_ids=(), collections=COLLECTIONS, *, include_disabled=False, include_payload_hash=False):
    source_ids = terms(source_ids)
    with closing(connect_database(db_path, read_only=True)) as conn:
        conn.execute('PRAGMA query_only = ON')
        conn.execute('BEGIN')
        # JSON paths are bound parameters, not interpolated user input.
        fields = ', '.join('json_extract(d.payload, ?)' for _ in collections)
        hash_field = 'd.payload_sha256,d.payload,' if include_payload_hash else ''
        sql = ('SELECT s.source_document_id,COALESCE(m.display_name,s.name),d.source_snapshot_id,d.common_json_document_id,m.display_subject_name,' + hash_field + fields +
               ' FROM source_documents s JOIN common_json_documents d ON d.source_document_id=s.source_document_id AND d.common_json_document_id=s.active_common_json_document_id LEFT JOIN source_management m ON m.source_document_id=s.source_document_id')
        args = ['$.'+c for c in collections]
        sql += ' WHERE 1=1' if include_disabled else ' WHERE COALESCE(m.is_enabled,1)=1'
        if source_ids:
            sql += ' AND s.source_document_id IN (' + ','.join('?' for _ in source_ids) + ')'
            args.extend(source_ids)
        for row in conn.execute(sql+' ORDER BY s.source_document_id', args):
            keys = ('source_document_id','source_name','source_snapshot_id','common_json_document_id','display_subject_name')
            if include_payload_hash:
                keys += ('payload_sha256',)
            offset = len(keys)
            context = dict(zip(keys,row[:offset]))
            if include_payload_hash:
                if hashlib.sha256(row[offset].encode('utf-8')).hexdigest() != context['payload_sha256']:
                    raise SearchError('Core payload hash mismatch')
                offset += 1
            yield Document(context, dict(zip(collections,map(json.loads,row[offset:]))))

def search(db_path, collection, predicate, *, source_ids=(), match='partial', page=1, page_size=50, sort='source', descending=False, collections=None, result_projection=None):
    if match not in ('exact','partial') or type(page) is not int or page<1 or type(page_size) is not int or not 1<=page_size<=200 or type(descending) is not bool:
        raise SearchError('Invalid search options')
    fields = {'source':None,'id':None,'title':'title_raw','matrix':'matrix_raw','name':'names','label':'label','catalog':'catalog_numbers'}
    allowed = {'sessions':('title','date'),'recordings':('title','matrix','date'),'personnel_segments':('name',),'release_identifiers':('label','catalog'),'recording_release_references':('label','catalog')}
    if sort not in ('source','id',*allowed[collection]):
        raise SearchError('Invalid sort field')
    items=[]
    for doc in documents(db_path,source_ids,collections or (collection,), include_payload_hash=result_projection is not None):
        for row in doc.data[collection]:
            if collection == 'sessions':
                blocks = recording_blocks(doc, row['session_id'])
                for ordinal, block in enumerate(blocks, 1):
                    evidence = predicate(doc, row, match, block)
                    if evidence is not None:
                        item = _session_item(doc, row, evidence, block, ordinal, len(blocks))
                        if result_projection is not None:
                            # Track-title criteria narrow the projection to matching rows.
                            item['projection_recording_ids'] = ([r['recording_id'] for r in evidence['recordings']]
                                if 'recordings' in evidence else [r['recording_id'] for r in block['recordings']])
                        items.append(item)
                continue
            evidence=predicate(doc,row,match)
            if evidence is not None:
                item = doc.item(collection,row,evidence)
                if collection == "recordings":
                    item["display_title"] = evidence["display_title"]
                    item["display_matrix"] = evidence["display_matrix"]
                    item["session_facts"] = evidence["session_facts"]
                    item["date_place_sources"] = evidence["date_place_sources"]
                items.append(item)
    def tie(item):
        return (item['source_document_id'], item['record_id'], item.get('block_ordinal', 0))
    def key(item):
        value = (item.get('display_subject_name') or item['source_name']) if sort=='source' else item['record_id'] if sort=='id' else item['record'].get(fields[sort])
        if collection == "sessions" and sort == "source" and not item.get("display_subject_name"):
            value = re.sub(r"\s+Discography(?=\s+[0-9]{4}-[0-9]{4}$|$)", "", item["source_name"]) or item["source_name"]
        if collection == "recordings" and sort == "title":
            value = item["display_title"]
        if isinstance(value,list):
            value = (value[0].get('catalog_number_raw') if isinstance(value[0],dict) else value[0]) if value else None
        return (value is None, normalized(value) if isinstance(value,str) else '', *tie(item))
    if sort == 'date':
        known, unknown = [], []
        for item in items:
            keys = [k for f in item['date_place_sources'] if (k := fact_date_sort_key(f)) is not None]
            if keys:
                known.append((min(keys), item))
            else:
                unknown.append(item)
        # Stable tie ordering independent of direction; unknowns always last.
        known.sort(key=lambda pair: tie(pair[1]))
        known.sort(key=lambda pair: pair[0], reverse=descending)
        unknown.sort(key=tie)
        items = [item for _, item in known] + unknown
    else:
        items.sort(key=key,reverse=descending)
    if result_projection is not None:
        # Opt-in internal consumer: all matches from one query snapshot, before paging.
        return result_projection(items)
    total=len(items)
    unseparated = sum(any(d == "未分離（原表記）" for d, _ in i["session_facts"]) for i in items) if collection in ("sessions", "recordings") else 0
    counts = {}
    if collection == 'sessions':
        counts = dict(session_heading_count=len({(i['source_document_id'], i['common_json_document_id'], i['record_id']) for i in items}),
                      recording_block_count=total,
                      recording_count=sum(i['recording_count'] for i in items))
    return SearchPage(items[(page-1)*page_size:page*page_size],total,page,page_size,(total+page_size-1)//page_size,unseparated,**counts)

def validate(*values):
    if any(v is not None and (not isinstance(v,str) or not v.strip()) for v in values):
        raise SearchError('Expected nonempty string or None')

def _session_item(doc, row, evidence, block, ordinal, block_count):
    facts = [c['date_place'] for c in block['table_contexts']]
    # Merged tables may share the same display date/place, but keep every
    # source reference separately. IDs continue to identify the parent row.
    return dict(doc.item('sessions', row, evidence),
                first_recording_table_id=block['first_recording_table_id'],
                recording_table_ids=block['recording_table_ids'],
                block_ordinal=ordinal, session_block_count=block_count,
                session_facts=list(dict.fromkeys((f['date'], f['place']) for f in facts)),
                date_place_sources=facts,
                recording_count=block['recording_count'])


def _block_reviews(block):
    # Reuse Stage 7 review classification, without duplicating its rules.
    from .review_queries import segment_reviews
    evidence = []
    seen = set()
    for candidate in block['personnel_candidates']:
        segment = candidate['segment']
        sid = segment['personnel_segment_id']
        if sid not in seen:
            seen.add(sid)
            evidence.extend(dict(kind='segment', segment_id=sid, review=r)
                            for r in segment_reviews(segment))
    table_ids = set(block['recording_table_ids'])
    for link in block['personnel_condition_links']:
        scope = {r['recording_table_id'] for r in link.get('applicable_tables', [])}
        scope.update(r['recording_table_id'] for r in link.get('recording_candidates', []))
        if (not scope or scope & table_ids) and any(link.get(k) for k in ('missing_numbers', 'ambiguous_numbers', 'context_review_required', 'review_reasons')):
            # An unscoped review belongs to the linked candidate segment,
            # not to a proven recording assignment.
            evidence.append(dict(kind='condition_link', link=link, scope='related' if scope else 'unresolved'))
    for context in block['table_contexts']:
        evidence.extend(dict(kind='personnel_link', link=l) for l in context['personnel_links'] if l.get('review_reasons'))
    evidence.extend(dict(kind='reference_impact', impact=r) for r in block['reference_impacts'] if r.get('review_reasons'))
    return evidence


def search_sessions(db_path, *, title=None, date=None, place=None, personnel_names=(), section=None,
                    recording_title=None, review_required=None, **options):
    """Search logical recording blocks; parent heading IDs remain unchanged.

    All filters apply to a single block. Personnel hits are candidate evidence,
    not claims of participation in every recording of the block.
    """
    validate(title,date,place,section,recording_title)
    if review_required is not None and type(review_required) is not bool:
        raise SearchError('Invalid review filter')
    names=terms(personnel_names)
    def predicate(doc,row,mode,block):
        evidence={}
        if not matches(row['title_raw'],title,mode) or not matches(row['section'],section,mode): return None
        if date is not None or place is not None:
            hits = [(c['date_place'], hit) for c in block['table_contexts']
                    if (hit := fact_pair_matches(c['date_place'], date, place, mode))]
            if not hits:
                return None
            for index, (field, term) in enumerate((('date', date), ('place', place))):
                if term is not None:
                    evidence[field] = [dict(fact, match_kind=hit[index]) for fact, hit in hits]
        for name in names:
            found=[dict(segment_id=p['segment']['personnel_segment_id'],link=p['link'],
                        recording_table_id=p['recording_table_id'],matches=m)
                   for p in block['personnel_candidates'] if (m:=personnel_matches(p['segment'],name,None,mode))]
            if not found: return None
            evidence.setdefault('personnel',[]).append(dict(term=name,evidence=found))
        if recording_title is not None:
            evidence['recordings']=[dict(recording_id=r['recording']['recording_id'], recording_table_id=r['recording']['recording_table_id'], display_title=r['title'])
                                    for r in session_recording_rows(block['recordings'])
                                    if matches(r['title'],recording_title,mode) or matches(r['recording']['title_raw'],recording_title,mode)]
            if not evidence['recordings']: return None
        evidence['reviews'] = _block_reviews(block)
        if review_required is not None and bool(evidence['reviews']) != review_required:
            return None
        return evidence
    return search(db_path,'sessions',predicate,collections=BLOCK_COLLECTIONS,**options)

def search_recordings(db_path, *, title=None, matrix=None, session_id=None, date=None, place=None, personnel_names=(), **options):
    validate(title,matrix,session_id,date,place)
    names=terms(personnel_names)
    def predicate(doc,row,mode):
        sid=row['session_id']; tid=row['recording_table_id']
        if session_id is not None and sid != session_id: return None
        if not matches(row['matrix_raw'],matrix,mode): return None
        if not hasattr(doc,'recording_display'):
            doc.recording_display={}
            for table in doc.data['recording_tables']:
                rows=doc.by('recordings','recording_table_id',table['recording_table_id'])
                for display in session_recording_rows(rows):
                    doc.recording_display[display['recording']['recording_id']]=display
        display=doc.recording_display.get(row['recording_id']) or session_recording_rows([row])[0]
        if not (matches(display['title'],title,mode) or matches(row['title_raw'],title,mode)): return None
        tables=doc.by('recording_tables','recording_table_id',tid)
        raw=(tables[0].get('date_candidate') or {}).get('text_raw') if tables else None
        fact = session_date_fact(raw)
        pair = fact_pair_matches(fact, date, place, mode)
        if pair is None: return None
        date_match, place_match = pair
        evidence=dict(display_title=display['title'], display_matrix=display['matrix'],
                      session_facts=[(fact['date'], fact['place'])], date_place_sources=[fact])
        if date is not None:
            evidence['date'] = [dict(fact, match_kind=date_match)]
        if place is not None:
            evidence['place'] = [dict(fact, match_kind=place_match)]
        if names:
            candidates=[dict(segment=p,link=l) for p,l in doc.personnel(sid,tid)]
            eligible=list(recording_personnel_rows(dict(record=row,related=dict(personnel_candidates=candidates))))
            for name in names:
                found=[dict(segment_id=p['segment']['personnel_segment_id'],state=p['state']) for p in eligible if personnel_matches(p['segment'],name,None,mode)]
                if not found: return None
                evidence.setdefault('personnel',[]).append(dict(term=name,evidence=found))
        return evidence
    return search(db_path,'recordings',predicate,collections=('recordings','recording_tables','personnel_segments','personnel_links'),**options)

def search_personnel(db_path, *, name=None, role=None, **options):
    validate(name,role)
    return search(db_path,'personnel_segments',lambda d,r,m: personnel_matches(r,name,role,m) or None,**options)

def _release(db_path,collection,label,catalog,options):
    validate(label,catalog)
    return search(db_path,collection,lambda d,r,m: release_matches(r,label,catalog,m) or None,**options)

def search_releases(db_path, *, label=None, catalog=None, **options):
    return _release(db_path,'release_identifiers',label,catalog,options)

def search_release_references(db_path, *, label=None, catalog=None, **options):
    return _release(db_path,'recording_release_references',label,catalog,options)
