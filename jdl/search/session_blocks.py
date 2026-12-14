"""Read-only logical recording blocks over existing common JSON references.

A block is a search/display unit, not a new historical session or stored ID.
The rows and links in its evidence are the original records; callers must
not modify them. Date presentation and legacy merge eligibility are separate.
"""
from .session_facts import legacy_session_date_place, session_date_fact

BLOCK_COLLECTIONS = (
    'sessions', 'metadata_blocks', 'recording_tables', 'recordings',
    'personnel_segments', 'personnel_links', 'personnel_conditions',
    'personnel_condition_links', 'reference_impacts',
)

_MISSING = '記述なし'
_UNSEPARATED = '未分離（原表記）'


def _date_place(doc, table, previous_table, links):
    """Resolve the explicit candidate coordinate, not a preceding table value."""
    sid = table['session_id']
    candidate = table.get('date_candidate') or {}
    number = candidate.get('block_number')
    raw = candidate.get('text_raw')
    sources = [b for b in doc.by('metadata_blocks', 'session_id', sid)
               if b['block_number'] == number and b['block_type'] == 'date']
    source = sources[0] if len(sources) == 1 else None
    source_id = source['metadata_block_id'] if source else None
    linked_ids = tuple(l.get('date_metadata_block_id') for l in links)
    origin = 'unknown'
    if candidate or any(linked_ids):
        origin = 'ambiguous'
        if (source and type(number) is int and number < table['block_number']
                and source.get('text_raw') == raw and bool(raw)
                and (not links or linked_ids == (source_id,))):
            # The first table after the referenced date description is direct;
            # later tables using that same earlier description inherit it.
            origin = ('inherited' if previous_table is not None
                      and previous_table['block_number'] > number else 'direct')
    legacy_day, legacy_place = legacy_session_date_place(raw)
    fact = session_date_fact(raw)
    day, place = fact['date'], fact['place']

    def status(value, unresolved=False):
        if unresolved or origin == 'ambiguous' or fact['boundary_status'] == 'unseparated':
            return 'ambiguous'
        return 'unknown' if value == _MISSING else origin

    return dict(**fact, reference_origin=origin,
                legacy_merge_eligible=(origin in ('direct', 'inherited')
                                       and legacy_day not in (_MISSING, _UNSEPARATED)
                                       and legacy_place != _MISSING),
                date_origin=status(day, fact['date_parse_status'] == 'unparsed'), place_origin=status(place),
                source_metadata_block_id=source_id, source_block_number=number,
                linked_metadata_block_ids=linked_ids)


def _table_context(doc, table, previous_table):
    sid, tid = table['session_id'], table['recording_table_id']
    links = tuple(l for l in doc.by('personnel_links', 'recording_table_id', tid)
                  if l['session_id'] == sid)
    facts = _date_place(doc, table, previous_table, links)
    candidates = tuple(dict(segment=p, link=l, recording_table_id=tid)
                       for p, l in doc.personnel(sid, tid))
    # A candidate reference is not a confirmed identity/composition. Even a
    # direct link must agree with the extraction candidate and metadata.
    personnel_source = table.get('personnel_candidate') or {}
    personnel_key = None
    if len(links) == 1:
        link = links[0]
        pid = link.get('personnel_metadata_block_id')
        sources = doc.by('metadata_blocks', 'metadata_block_id', pid) if pid else []
        source = sources[0] if len(sources) == 1 else None
        if (source and source['session_id'] == sid
                and source['block_type'] == 'unclassified_text'
                and source['block_number'] == personnel_source.get('block_number')
                and source['block_number'] < table['block_number']
                and source['block_type'] == personnel_source.get('block_type')
                and source['text_raw'] == personnel_source.get('text_raw')
                and source['text_raw'] == link.get('personnel_text_raw')
                and source['text_raw'] == link.get('target_text_raw')
                and link.get('target_session_id') == sid
                and link.get('target_metadata_block_id') == pid
                and link.get('link_status') == 'direct'
                and not link.get('review_reasons') and candidates):
            personnel_key = pid
    table_sources = doc.by('metadata_blocks', 'metadata_block_id', table['metadata_block_id'])
    valid_table = (len(table_sources) == 1 and table_sources[0]['session_id'] == sid
                   and table_sources[0]['block_type'] == 'recordings'
                   and table_sources[0]['block_number'] == table['block_number'])
    # SP-07: only merge when both date/place and personnel origins are known.
    # Stage 8-C parsing must not expand the Stage 8-B merge eligibility.
    merge_key = None
    if (valid_table and personnel_key and facts['source_metadata_block_id']
            and facts['legacy_merge_eligible']):
        merge_key = (sid, facts['source_metadata_block_id'], personnel_key)
    recordings = tuple(sorted(
        (r for r in doc.by('recordings', 'recording_table_id', tid)
         if r['session_id'] == sid), key=lambda r: r['row_number']))
    return dict(table=table, date_place=facts, personnel_links=links,
                personnel_candidates=candidates, recordings=recordings,
                merge_key=merge_key)


def _can_merge(previous, current):
    """SP-05/06/07/08: same proven sources, immediately adjacent in the source."""
    left, right = previous['table'], current['table']
    return (previous['merge_key'] is not None
            and previous['merge_key'] == current['merge_key']
            and left['session_id'] == right['session_id']
            and left['table_number'] + 1 == right['table_number']
            and left['block_number'] + 1 == right['block_number'])


def _make_block(doc, contexts):
    tables = tuple(c['table'] for c in contexts)
    candidates = tuple(p for c in contexts for p in c['personnel_candidates'])
    segment_ids = tuple(dict.fromkeys(p['segment']['personnel_segment_id'] for p in candidates))
    # Keep complete original condition records and their explicit scope, even
    # where a condition references other tables. They are evidence, not a new
    # assignment to every recording in this block.
    conditions = tuple(r for sid in segment_ids
                       for r in doc.by('personnel_conditions', 'personnel_segment_id', sid))
    condition_links = tuple(r for sid in segment_ids
                            for r in doc.by('personnel_condition_links', 'personnel_segment_id', sid))
    link_ids = tuple(dict.fromkeys(l['personnel_link_id'] for c in contexts
                                  for l in c['personnel_links']))
    impacts = tuple(r for lid in link_ids
                    for r in doc.by('reference_impacts', 'personnel_link_id', lid))
    recordings = tuple(r for c in contexts for r in c['recordings'])
    return dict(session_id=tables[0]['session_id'],
                first_recording_table_id=tables[0]['recording_table_id'],
                recording_table_ids=tuple(t['recording_table_id'] for t in tables),
                recording_tables=tables, table_contexts=tuple(contexts),
                recordings=recordings, recording_count=len(recordings),
                personnel_candidates=candidates, personnel_conditions=conditions,
                personnel_condition_links=condition_links, reference_impacts=impacts)


def recording_blocks(doc, session_id):
    """Build ordered blocks for exactly one parent session (SP-01 to SP-08).

    ``doc`` is a search.queries.Document loaded with BLOCK_COLLECTIONS.
    Empty headings have no recording blocks; a heading-wide detail remains
    available separately. The first table ID is only a navigation anchor
    scoped to the parent, source and active artifact, not a persistent ID.
    """
    tables = sorted(doc.by('recording_tables', 'session_id', session_id),
                    key=lambda t: (t['block_number'], t['table_number']))
    groups = []
    previous = None
    for table in tables:
        context = _table_context(doc, table, previous['table'] if previous else None)
        if previous and _can_merge(previous, context):
            groups[-1].append(context)
        else:
            groups.append([context])
        previous = context
    return [_make_block(doc, group) for group in groups]
