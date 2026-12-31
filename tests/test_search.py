import unittest
from jdl.search.matching import matches, personnel_matches, release_matches
from jdl.search import SearchError, search_recordings

class SearchTests(unittest.TestCase):
    def test_unicode_and_literal_matching(self):
        self.assertTrue(matches('Jose\u0301','JOSÉ','exact'))
        self.assertFalse(matches('José','Jose','exact'))
        self.assertFalse(matches('0012','12','exact'))
        self.assertFalse(matches('abc','%','partial'))
    def test_personnel_component_scope(self):
        row={'names':['A'],'roles':[{'role':'piano'}], 'components':[{'names':['B'],'roles':[{'role':'bass'}]}]}
        self.assertFalse(personnel_matches(row,'A','bass','exact'))
        self.assertTrue(personnel_matches(row,'B','bass','exact'))
    def test_catalog_label_scope(self):
        row={'label':'A','catalog_numbers':[{'label':'B','catalog_number_raw':'001'}]}
        self.assertFalse(release_matches(row,'A','001','exact'))
        self.assertTrue(release_matches(row,'B','001','exact'))
    def test_invalid_options(self):
        with self.assertRaises(SearchError): search_recordings('missing',page_size=201)

    def test_explicit_alias_matches_owner_only(self):
        row = {'names': ['Darryl Jones', 'Other'], 'roles': [{'role': 'bass'}],
               'person_aliases': [{'name': 'Darryl Jones', 'alias': 'The Munch'}]}
        self.assertEqual([g['name'] for g in personnel_matches(row, 'THE MUNCH', 'bass', 'exact')], ['Darryl Jones'])
        self.assertEqual([g['name'] for g in personnel_matches(row, 'Munch', None, 'partial')], ['Darryl Jones'])
        self.assertEqual([g['name'] for g in personnel_matches(row, None, None, 'exact') if g['name']], ['Darryl Jones', 'Other'])
        self.assertFalse(personnel_matches(row, 'The Munch', 'piano', 'exact'))


class RecordingBlockTests(unittest.TestCase):
    """Synthetic common JSON rows, independent of the user's research library."""

    def setUp(self):
        from jdl.search.queries import Document
        from jdl.search.session_blocks import BLOCK_COLLECTIONS
        self.data = {name: [] for name in BLOCK_COLLECTIONS}
        self.doc = Document({}, self.data)
        self.data['sessions'] = [dict(session_id='s', title_raw='Birdland All Stars', section='Live'),
                                 dict(session_id='other', title_raw='Other Heading', section='Studio')]

    def metadata(self, number, kind, text, session='s'):
        row = dict(metadata_block_id=f'{session}-b{number}', session_id=session,
                   block_number=number, block_type=kind, text_raw=text)
        self.data['metadata_blocks'].append(row)
        return row

    def date(self, number, text='Birdland, NYC, June 30, 1950', session='s'):
        return self.metadata(number, 'date', text, session)

    def people(self, number, name, session='s'):
        block = self.metadata(number, 'unclassified_text', name, session)
        segment = dict(personnel_segment_id=f'{session}-p{number}', session_id=session,
                       metadata_block_id=block['metadata_block_id'], names=[name],
                       roles=[dict(role='piano', numbers=[1], number_spec_raw='#1',
                                   additional_information=['solo'])],
                       person_aliases=[dict(name=name, alias='Alias')])
        self.data['personnel_segments'].append(segment)
        return block

    def table(self, number, ordinal, date=None, people=None, count=1, session='s'):
        block = self.metadata(number, 'recordings', '', session)
        tid = f'{session}-t{ordinal}'
        date_candidate = (dict(block_number=date['block_number'], text_raw=date['text_raw'])
                          if date else None)
        personnel_candidate = (dict(block_number=people['block_number'],
                                    block_type=people['block_type'], text_raw=people['text_raw'])
                               if people else None)
        table = dict(recording_table_id=tid, session_id=session,
                     metadata_block_id=block['metadata_block_id'], block_number=number,
                     table_number=ordinal, date_candidate=date_candidate,
                     personnel_candidate=personnel_candidate)
        self.data['recording_tables'].append(table)
        pid = people['metadata_block_id'] if people else None
        text = people['text_raw'] if people else None
        self.data['personnel_links'].append(dict(
            personnel_link_id=f'{tid}-link', recording_table_id=tid, session_id=session,
            date_metadata_block_id=date['metadata_block_id'] if date else None,
            personnel_metadata_block_id=pid, target_metadata_block_id=pid,
            target_session_id=session if people else None,
            personnel_text_raw=text, target_text_raw=text,
            link_status='direct' if people else 'unresolved',
            review_reasons=[] if people else ['Missing personnel block']))
        for n in range(1, count + 1):
            self.data['recordings'].append(dict(
                recording_id=f'{tid}-r{n}', session_id=session, recording_table_id=tid,
                row_number=n, explicit_number=n, title_raw=f'Track {n}', matrix_raw='', releases_raw='ABC'))
        return table

    def blocks(self, session='s'):
        from jdl.search.session_blocks import recording_blocks
        return recording_blocks(self.doc, session)

    def test_birdland_shape_and_original_evidence(self):
        import copy
        day = self.date(1)
        first = self.people(2, 'Tadd Dameron')
        self.table(3, 1, day, first, 7)
        second = self.people(4, 'Walter Bishop Jr.')
        self.table(5, 2, day, second, 3)
        # The two groups may both use original number 1; their IDs stay distinct.
        condition = dict(personnel_condition_id='c', personnel_segment_id='s-p2', numbers=[1])
        scope = dict(personnel_segment_id='s-p2', personnel_condition_id='c',
                     applicable_tables=[dict(recording_table_id='s-t1')],
                     recording_candidates=[dict(recording_id='s-t1-r1', recording_table_id='s-t1')])
        impact = dict(personnel_link_id='s-t1-link', personnel_condition_id='c')
        self.data['personnel_conditions'].append(condition)
        self.data['personnel_condition_links'].append(scope)
        self.data['reference_impacts'].append(impact)
        before = copy.deepcopy(self.data)
        a, b = self.blocks()
        self.assertEqual([a['recording_count'], b['recording_count']], [7, 3])
        self.assertEqual([x['first_recording_table_id'] for x in (a, b)], ['s-t1', 's-t2'])
        self.assertEqual([x['recordings'][0]['explicit_number'] for x in (a, b)], [1, 1])
        self.assertEqual([x['recordings'][0]['recording_id'] for x in (a, b)], ['s-t1-r1', 's-t2-r1'])
        self.assertEqual([p['segment']['names'][0] for p in a['personnel_candidates']], ['Tadd Dameron'])
        self.assertEqual([p['segment']['names'][0] for p in b['personnel_candidates']], ['Walter Bishop Jr.'])
        af, bf = [x['table_contexts'][0]['date_place'] for x in (a, b)]
        self.assertEqual((af['date'], af['place']), ('1950-06-30', 'Birdland, NYC'))
        self.assertEqual((af['date_origin'], af['place_origin']), ('direct', 'direct'))
        self.assertEqual((bf['date_origin'], bf['place_origin']), ('inherited', 'inherited'))
        self.assertEqual(bf['source_metadata_block_id'], day['metadata_block_id'])
        self.assertEqual(a['personnel_conditions'], (condition,))
        self.assertEqual(a['personnel_condition_links'], (scope,))
        self.assertEqual(a['reference_impacts'], (impact,))
        self.assertEqual(b['personnel_conditions'], ())
        self.assertEqual(b['personnel_condition_links'], ())
        self.assertEqual(a['personnel_candidates'][0]['segment']['person_aliases'][0]['alias'], 'Alias')
        self.assertEqual(a['personnel_candidates'][0]['segment']['roles'][0]['additional_information'], ['solo'])
        self.assertEqual(self.data, before)

    def test_single_table_and_empty_heading(self):
        day, people = self.date(1), self.people(2, 'A')
        self.table(3, 1, day, people)
        self.assertEqual(len(self.blocks()), 1)
        self.assertEqual(self.blocks()[0]['recording_table_ids'], ('s-t1',))
        self.assertEqual(self.blocks('other'), [])

    def test_adjacent_same_references_merge_in_source_order(self):
        day, people = self.date(1), self.people(2, 'A')
        self.table(3, 1, day, people, 2)
        self.table(4, 2, day, people, 3)
        self.data['recording_tables'].reverse()
        self.data['recordings'].reverse()
        block, = self.blocks()
        self.assertEqual(block['recording_table_ids'], ('s-t1', 's-t2'))
        self.assertEqual(block['recording_count'], 5)
        self.assertEqual([r['recording_id'] for r in block['recordings']],
                         ['s-t1-r1', 's-t1-r2', 's-t2-r1', 's-t2-r2', 's-t2-r3'])
        self.assertEqual([c['date_place']['reference_origin'] for c in block['table_contexts']],
                         ['direct', 'inherited'])
        self.assertEqual([p['recording_table_id'] for p in block['personnel_candidates']], ['s-t1', 's-t2'])

    def test_same_text_different_source_and_nonadjacency_split(self):
        day, people = self.date(1), self.people(2, 'A')
        self.table(3, 1, day, people)
        day2 = self.date(4)  # Identical text, a different date source.
        self.table(5, 2, day2, people)
        people2 = self.people(6, 'A')  # Identical text, a different personnel source.
        self.table(7, 3, day2, people2)
        self.metadata(8, 'releases', 'Release')
        self.table(9, 4, day2, people2)
        self.assertEqual([b['recording_table_ids'] for b in self.blocks()],
                         [('s-t1',), ('s-t2',), ('s-t3',), ('s-t4',)])
        self.assertEqual(self.blocks()[1]['table_contexts'][0]['date_place']['reference_origin'], 'direct')

    def test_missing_or_ambiguous_information_keeps_tables_separate(self):
        day, people = self.date(1, 'circa 1950'), self.people(2, 'A')
        self.table(3, 1, day, people)
        self.table(4, 2, day, people)
        self.table(5, 3, None, people)
        self.table(6, 4, None, None)
        self.assertEqual(len(self.blocks()), 4)
        facts = [b['table_contexts'][0]['date_place'] for b in self.blocks()]
        self.assertEqual([f['reference_origin'] for f in facts], ['direct', 'inherited', 'unknown', 'unknown'])
        # CD-11: block membership stays unchanged; CD-06: a now-parsed
        # approximate date has independent reference origin and uncertainty.
        self.assertEqual([f['date_origin'] for f in facts], ['direct', 'inherited', 'unknown', 'unknown'])
        self.assertEqual([f['date_parse_status'] for f in facts], ['parsed', 'parsed', 'missing', 'missing'])
        self.assertFalse(any(f['legacy_merge_eligible'] for f in facts))
        self.assertEqual(facts[0]['raw'], 'circa 1950')
        self.assertEqual(self.blocks()[-1]['personnel_candidates'], ())

    def test_conflicting_reference_and_unresolved_personnel_do_not_merge(self):
        day, people = self.date(1), self.people(2, 'A')
        self.table(3, 1, day, people)
        self.table(4, 2, day, people)
        self.table(5, 3, day, people)
        self.data['personnel_links'][0]['date_metadata_block_id'] = 'wrong'
        self.data['personnel_links'][1].update(link_status='reference_candidate', review_reasons=['Review'])
        blocks = self.blocks()
        self.assertEqual(len(blocks), 3)
        self.assertEqual(blocks[0]['table_contexts'][0]['date_place']['reference_origin'], 'ambiguous')
        self.assertEqual(blocks[1]['personnel_candidates'][0]['link']['review_reasons'], ['Review'])

    def test_cross_session_candidate_remains_evidence_not_merge(self):
        day, people = self.date(1), self.people(2, 'A')
        self.table(3, 1, day, people)
        self.table(4, 2, day, people)
        other_day, other_people = self.date(1, session='other'), self.people(2, 'B', session='other')
        self.table(3, 1, other_day, other_people, session='other')
        self.data['personnel_links'][1].update(
            target_session_id='other', target_metadata_block_id=other_people['metadata_block_id'],
            target_text_raw='B', link_status='reference_candidate', review_reasons=['Review'])
        a, b = self.blocks()
        self.assertEqual([p['segment']['names'][0] for p in a['personnel_candidates']], ['A'])
        self.assertEqual([p['segment']['names'][0] for p in b['personnel_candidates']], ['B'])
        self.assertEqual(b['personnel_candidates'][0]['link']['link_status'], 'reference_candidate')
        self.assertEqual(self.blocks('other')[0]['recording_table_ids'], ('other-t1',))

    def test_different_dates_and_places_and_missing_place(self):
        day, people = self.date(1), self.people(2, 'A')
        self.table(3, 1, day, people)
        day2 = self.date(4, 'Birdland, NYC, July 1, 1950')
        self.table(5, 2, day2, people)
        day3 = self.date(6, 'Other Venue, July 1, 1950')
        self.table(7, 3, day3, people)
        day4 = self.date(8, 'July 1, 1950')
        self.table(9, 4, day4, people)
        self.table(10, 5, day4, people)
        blocks = self.blocks()
        self.assertEqual(len(blocks), 5)
        facts = [b['table_contexts'][0]['date_place'] for b in blocks]
        self.assertEqual([f['date'] for f in facts], ['1950-06-30'] + ['1950-07-01'] * 4)
        self.assertEqual(facts[2]['place'], 'Other Venue')
        self.assertEqual([f['place_origin'] for f in facts[-2:]], ['unknown', 'unknown'])
        self.assertEqual([f['date_origin'] for f in facts[-2:]], ['direct', 'inherited'])


    def search_db(self):
        """Independent SQLite fixture; exercise the actual active-artifact reader.

        Rows are synthetic search inputs, not an importer/schema-validation test.
        """
        import tempfile
        from pathlib import Path
        from jdl.storage import initialize_database
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        path = Path(temp.name) / 'search.sqlite3'
        initialize_database(path)
        return path

    def store_search_fixture(self, db, source='a', artifact=1, *, active=True, enabled=True):
        import hashlib
        import json
        from contextlib import closing
        from jdl.storage import connect_database
        payload = json.dumps(dict(self.data, schema_version='0.2.0', identifier_encoding_version='v1',
                                  fixture_artifact=artifact))
        raw = payload.encode('utf-8')
        with closing(connect_database(db, read_only=False)) as connection:
            connection.execute('BEGIN IMMEDIATE')
            if not connection.execute('SELECT 1 FROM source_documents WHERE source_document_id=?', (source,)).fetchone():
                connection.execute('INSERT INTO source_documents VALUES (?, ?, ?, NULL, ?, ?)',
                                   (source, source, source + ' Discography', 'now', artifact))
                connection.execute('INSERT INTO source_snapshots VALUES (?, ?, ?, 0, ?, NULL, NULL, ?)',
                                   (source + '-snapshot', source, 'a'*64, 'text/html', 'now'))
                connection.execute('INSERT INTO source_management VALUES (?, NULL, NULL, NULL, NULL, ?, 1, ?)',
                                   (source, int(enabled), 'now'))
            connection.execute('INSERT INTO common_json_documents VALUES (?, ?, ?, ?, ?, ?, ?, NULL, NULL, ?, ?)',
                               (artifact, source + '-snapshot', source, '0.2.0', 'v1', hashlib.sha256(raw).hexdigest(),
                                len(raw), payload, 'now'))
            if active:
                connection.execute('UPDATE source_documents SET active_common_json_document_id=? WHERE source_document_id=?',
                                   (artifact, source))
            connection.commit()

    def populate_search_blocks(self):
        day = self.date(1)
        self.table(3, 1, day, self.people(2, 'Tadd Dameron'), 7)
        self.table(5, 2, day, self.people(4, 'Walter Bishop Jr.'), 3)
        self.data['recordings'][-1]['title_raw'] = 'Eronel'
        self.data['recordings'][-2]['title_raw'] = 'Conception'
        self.data['recordings'][0]['title_raw'] = 'Max Is Making Wax'
        self.data['personnel_segments'][1]['review_items'] = [dict(code='unknown_role', text_raw='unknown')]

    def test_block_search_counts_paging_and_navigation_identity(self):
        from jdl.search import search_sessions
        self.populate_search_blocks()
        db = self.search_db()
        self.store_search_fixture(db)
        before = db.read_bytes()
        a = search_sessions(db, sort='date', page_size=1)
        b = search_sessions(db, sort='date', page_size=1, page=2)
        self.assertEqual((a.total_count, a.total_pages, a.session_heading_count,
                          a.recording_block_count, a.recording_count), (2, 2, 1, 2, 10))
        self.assertEqual((b.total_count, b.recording_count), (2, 10))
        self.assertEqual([p.items[0]['recording_count'] for p in (a, b)], [7, 3])
        self.assertEqual([p.items[0]['record_id'] for p in (a, b)], ['s', 's'])
        self.assertEqual([p.items[0]['first_recording_table_id'] for p in (a, b)], ['s-t1', 's-t2'])
        self.assertEqual([p.items[0]['block_ordinal'] for p in (a, b)], [1, 2])
        self.assertEqual(b.items[0]['session_facts'], [('1950-06-30', 'Birdland, NYC')])
        self.assertEqual(b.items[0]['date_place_sources'][0]['date_origin'], 'inherited')
        self.assertEqual(b.items[0]['common_json_document_id'], 1)
        self.assertEqual(search_sessions(db, page_size=1, page=3).items, [])
        self.assertEqual(db.read_bytes(), before)

    def test_block_search_requires_all_criteria_in_one_block(self):
        from jdl.search import search_sessions
        self.populate_search_blocks()
        db = self.search_db(); self.store_search_fixture(db)
        def query(**criteria):
            return search_sessions(db, **criteria)
        self.assertEqual(query(title='Birdland', section='Live', date='June 30, 1950',
                               place='Birdland, NYC', personnel_names=['Tadd']).recording_count, 7)
        self.assertEqual(query(date='1950-06-30', place='Birdland, NYC',
                               personnel_names=['Walter Bishop Jr.'], match='exact').recording_count, 3)
        self.assertEqual(query(personnel_names=['Tadd','Walter']).total_count, 0)
        self.assertEqual(query(personnel_names=['Tadd'], recording_title='Eronel').total_count, 0)
        result = query(personnel_names=['Walter'], recording_title='Eronel')
        self.assertEqual(result.recording_count, 3)
        self.assertEqual(result.items[0]['matches']['recordings'][0]['recording_id'], 's-t2-r3')
        self.assertEqual(result.items[0]['matches']['personnel'][0]['evidence'][0]['recording_table_id'], 's-t2')
        self.assertEqual(query(date='Birdland').total_count, 0)
        self.assertEqual(query(place='1950').total_count, 0)
        self.assertEqual(query(section='Studio').total_count, 0)
        self.assertEqual((query(title='missing').session_heading_count, query(title='missing').recording_count), (0, 0))

    def test_block_search_reviews_respect_link_scope(self):
        from jdl.search import search_sessions
        self.populate_search_blocks()
        # A condition for the first candidate with an explicit different table
        # must not count as a review of the first block.
        self.data['personnel_condition_links'].append(dict(personnel_segment_id='s-p2',
            applicable_tables=[dict(recording_table_id='other-t1')], review_reasons=['other scope']))
        db = self.search_db(); self.store_search_fixture(db)
        result = search_sessions(db, review_required=True)
        self.assertEqual([i['first_recording_table_id'] for i in result.items], ['s-t2'])
        self.assertEqual(result.items[0]['matches']['reviews'][0]['review']['code'], 'unknown_role')
        self.assertEqual(search_sessions(db, review_required=False).recording_count, 7)
        self.data['personnel_condition_links'][0]['applicable_tables'] = []
        self.store_search_fixture(db, artifact=2)
        result = search_sessions(db, personnel_names=['Tadd'], review_required=True)
        self.assertEqual(result.total_count, 1)
        self.assertEqual(result.items[0]['matches']['reviews'][0]['scope'], 'unresolved')
        with self.assertRaises(SearchError): search_sessions(db, review_required='true')

    def test_block_search_date_sort_and_merged_display(self):
        from jdl.search import search_sessions
        day, people = self.date(1), self.people(2, 'A')
        self.table(3, 1, day, people, 2)
        self.table(4, 2, day, people, 3)
        late = self.date(5, 'Other Venue, July 1, 1950')
        self.table(6, 3, late, people)
        unknown = self.date(7, 'circa 1950')
        self.table(8, 4, unknown, people)
        self.table(9, 5, None, people)
        db = self.search_db(); self.store_search_fixture(db)
        asc = search_sessions(db, sort='date')
        desc = search_sessions(db, sort='date', descending=True)
        # DS-04: the approximate year now sorts at the year's position.
        self.assertEqual([i['block_ordinal'] for i in asc.items], [3, 1, 2, 4])
        self.assertEqual([i['block_ordinal'] for i in desc.items], [2, 1, 3, 4])
        self.assertEqual(asc.unseparated_count, 0)
        merged = asc.items[1]
        self.assertEqual(merged['recording_table_ids'], ('s-t1', 's-t2'))
        self.assertEqual(merged['session_facts'], [('1950-06-30', 'Birdland, NYC')])
        self.assertEqual(len(merged['date_place_sources']), 2)
        self.assertEqual(merged['recording_count'], 5)
        self.assertEqual(search_sessions(db, date='circa 1950', match='exact').total_count, 1)
        self.assertEqual(search_sessions(db, date='記述なし').total_count, 0)
        for sort in ('id', 'title', 'source'):
            self.assertEqual([i['block_ordinal'] for i in search_sessions(db, sort=sort).items], [1, 2, 3, 4])

    def test_block_search_active_enabled_sources_and_other_search(self):
        from jdl.search import search_sessions, search_recordings
        self.populate_search_blocks()
        db = self.search_db()
        self.store_search_fixture(db, 'a', 1)
        self.store_search_fixture(db, 'b', 2)
        self.store_search_fixture(db, 'c', 3, enabled=False)
        self.data['sessions'][0]['title_raw'] = 'Inactive heading'
        self.store_search_fixture(db, 'a', 4, active=False)
        result = search_sessions(db, sort='source')
        self.assertEqual((result.total_count, result.session_heading_count, result.recording_count), (4, 2, 20))
        self.assertEqual([i['common_json_document_id'] for i in result.items], [1, 1, 2, 2])
        self.assertEqual(search_sessions(db, source_ids=['b']).recording_count, 10)
        self.assertEqual(search_sessions(db, source_ids=['c']).total_count, 0)
        self.assertEqual(search_sessions(db, title='Inactive').total_count, 0)
        recordings = search_recordings(db, title='Eronel', source_ids=['a'])
        self.assertEqual(recordings.total_count, 1)
        self.assertEqual(recordings.items[0]['record_id'], 's-t2-r3')
        self.assertIsNone(recordings.recording_block_count)
        self.assertIsNone(recordings.session_heading_count)
        self.assertIsNone(recordings.recording_count)

    def test_block_search_recording_title_expansion_stays_in_table(self):
        from jdl.search import search_sessions
        day, people = self.date(1), self.people(2, 'A')
        self.table(3, 1, day, people, 2)
        self.table(4, 2, day, people, 1)
        self.data['recordings'][0]['title_raw'] = 'Theme'
        self.data['recordings'][1]['title_raw'] = '-'
        self.data['recordings'][2]['title_raw'] = '-'
        db = self.search_db(); self.store_search_fixture(db)
        item, = search_sessions(db, recording_title='Theme', match='exact').items
        self.assertEqual([r['recording_id'] for r in item['matches']['recordings']], ['s-t1-r1','s-t1-r2'])
        self.assertEqual(item['recording_count'], 3)

    def populate_detail_blocks(self):
        from jdl.search.queries import COLLECTIONS
        for collection in COLLECTIONS:
            self.data.setdefault(collection, [])
        self.populate_search_blocks()
        self.data['personnel_conditions'].append(dict(personnel_condition_id='c1', personnel_segment_id='s-p2', numbers=[1]))
        self.data['personnel_condition_links'].append(dict(personnel_segment_id='s-p2', personnel_condition_id='c1', applicable_tables=[dict(recording_table_id='s-t1')], recording_candidates=[dict(recording_id='s-t1-r1', recording_table_id='s-t1')]))
        self.data['reference_impacts'].append(dict(personnel_link_id='s-t1-link', personnel_condition_id='c1'))
        for n in (1, 2):
            sid = f'release-{n}'
            rid = f's-t{n}-r1'
            self.data['release_statements'].append(dict(release_statement_id=sid, session_id='s', title_raw=f'Release {n}'))
            self.data['release_identifiers'].append(dict(release_statement_id=sid, release_identifier_id=f'identifier-{n}', session_id='s'))
            self.data['recording_release_references'].append(dict(recording_release_reference_id=f'reference-{n}', recording_id=rid, session_id='s'))
            self.data['recording_release_links'].append(dict(record_kind='numbered_link_result', recording_release_link_id=f'link-{n}', numbered_link_result=dict(recording_id=rid, link_candidates=[dict(release_statement_id=sid)])))
        self.data['release_statements'].append(dict(release_statement_id='unlinked', session_id='s', title_raw='Heading-wide statement'))

    def test_block_detail_scope_provenance_and_parent(self):
        from jdl.search import get_session, search_sessions
        from jdl.search.recording_facts import session_recording_rows
        self.populate_detail_blocks()
        db = self.search_db(); self.store_search_fixture(db)
        before = db.read_bytes()
        hits = search_sessions(db).items
        for n, count, name, origin in [(1, 7, 'Tadd Dameron', 'direct'), (2, 3, 'Walter Bishop Jr.', 'inherited')]:
            hit = hits[n-1]
            item = get_session(db, hit['record_id'], source_id=hit['source_document_id'], first_recording_table_id=hit['first_recording_table_id'])
            rel = item['related']
            self.assertEqual(item['common_json_document_id'], hit['common_json_document_id'])
            self.assertEqual(item['recording_count'], count)
            self.assertEqual(item['date_place_sources'][0]['date_origin'], origin)
            self.assertEqual(item['date_place_sources'][0]['place_origin'], origin)
            self.assertEqual(item['date_place_sources'][0]['source_metadata_block_id'], 's-b1')
            self.assertEqual([p['names'][0] for p in rel['personnel_segments']], [name])
            self.assertEqual([r['recording_id'] for r in rel['recordings']], [f's-t{n}-r{i}' for i in range(1, count+1)])
            self.assertEqual([r['number'] for r in session_recording_rows(rel['recordings'])], list(range(1, count+1)))
            self.assertEqual([r['release_statement_id'] for r in rel['release_statements']], [f'release-{n}'])
            self.assertEqual([r['recording_release_reference_id'] for r in rel['recording_release_references']], [f'reference-{n}'])
            self.assertEqual(len(rel['personnel_conditions']), int(n == 1))
            self.assertEqual(len(rel['reference_impacts']), int(n == 1))
            self.assertEqual(len(item['matches']['reviews']), int(n == 2))
            self.assertEqual([b['recording_count'] for b in item['session_blocks']], [7, 3])
        parent = get_session(db, 's', source_id='a')
        self.assertNotIn('first_recording_table_id', parent)
        self.assertEqual(len(parent['related']['recordings']), 10)
        self.assertEqual(len(parent['related']['release_statements']), 3)
        self.assertEqual(len(parent['related']['personnel_segments']), 2)
        self.assertEqual(db.read_bytes(), before)

    def test_block_detail_anchor_and_active_artifact(self):
        from jdl.search import get_session
        from jdl.storage import activate_document
        from jdl.search.queries import COLLECTIONS
        for c in COLLECTIONS:
            self.data.setdefault(c, [])
        day, people = self.date(1), self.people(2, 'A')
        self.table(3, 1, day, people, 2)
        self.table(4, 2, day, people, 1)
        db = self.search_db(); self.store_search_fixture(db)
        item = get_session(db, 's', source_id='a', first_recording_table_id='s-t1')
        self.assertEqual(item['recording_table_ids'], ('s-t1', 's-t2'))
        self.assertIsNone(get_session(db, 's', source_id='a', first_recording_table_id='s-t2'))
        self.assertIsNone(get_session(db, 'other', source_id='a', first_recording_table_id='s-t1'))
        self.assertEqual(get_session(db, 'other', source_id='a')['session_blocks'], [])
        with self.assertRaises(SearchError):
            get_session(db, 's', source_id='a', first_recording_table_id=' ')
        self.store_search_fixture(db, artifact=2, active=False)
        activate_document(db, 'a', 2)
        self.assertEqual(get_session(db, 's', source_id='a', first_recording_table_id='s-t1')['common_json_document_id'], 2)
        self.store_search_fixture(db, 'b', 3, enabled=False)
        self.assertIsNone(get_session(db, 's', source_id='b', first_recording_table_id='s-t1'))
        self.assertIsNotNone(get_session(db, 's', source_id='b', first_recording_table_id='s-t1', include_disabled=True))

    def test_block_web_navigation_and_filters(self):
        # The supported development environment includes Flask. An isolated
        # search-only runner without it cannot certify HTTP integration.
        from importlib.util import find_spec
        if find_spec('flask') is None:
            self.skipTest('Flask is not installed in this verification environment')
        from jdl.web import create_app
        from jdl.storage import activate_document
        self.populate_detail_blocks()
        db = self.search_db(); self.store_search_fixture(db)
        app = create_app(db)
        app.testing = True
        client = app.test_client()
        base = 'http://127.0.0.1'
        def get(path, **args):
            return client.get(path, query_string=args, base_url=base)
        for lang, headings, inherited in [('en', 'Source headings: 1 / Recording groups: 2 / Recordings: 10', 'Inherited'), ('ja', '原資料見出し 1件 / 録音グループ 2件 / 録音 10件', '\u7d99\u627f')]:
            client.set_cookie('jdl_language', lang, domain='127.0.0.1')
            response = get('/sessions', title='Birdland')
            self.assertEqual(response.status_code, 200)
            body = response.get_data(as_text=True)
            self.assertIn(headings, body)
            self.assertIn('block=s-t1', body)
            self.assertIn('block=s-t2', body)
            body = get('/sessions', recording_title='Eronel', review_required='yes').get_data(as_text=True)
            self.assertIn('block=s-t2', body)
            self.assertNotIn('block=s-t1', body)
            response = get('/sessions/detail', record_id='s', source_id='a', artifact=1, block='s-t2')
            self.assertEqual(response.status_code, 200)
            body = response.get_data(as_text=True)
            self.assertIn('Walter Bishop Jr.', body)
            self.assertNotIn('Tadd Dameron', body)
            self.assertIn(inherited, body)
            self.assertIn('block=s-t1', body)
            self.assertIn('record_id=s-t2-r3', body)
            self.assertNotIn('record_id=s-t1-r1', body)
            parent = get('/sessions/detail', record_id='s', source_id='a', artifact=1).get_data(as_text=True)
            self.assertIn('Tadd Dameron', parent)
            self.assertIn('Walter Bishop Jr.', parent)
        self.assertEqual(get('/sessions', review_required='invalid').status_code, 400)
        self.assertEqual(get('/sessions/detail', record_id='s', source_id='a', artifact=1, block='bad').status_code, 409)
        self.assertEqual(get('/recordings/detail', record_id='s-t1-r1', source_id='a', artifact=1, block='s-t1').status_code, 400)
        self.store_search_fixture(db, artifact=2, active=False)
        activate_document(db, 'a', 2)
        self.assertEqual(get('/sessions/detail', record_id='s', source_id='a', artifact=1, block='s-t2').status_code, 409)
        # Localized partial date evidence across search and detail routes.
        raw = 'Birdland, NYC, probably March, 1946'
        for row in self.data['metadata_blocks']:
            if row['metadata_block_id'] == 's-b1':
                row['text_raw'] = raw
        for table in self.data['recording_tables']:
            table['date_candidate']['text_raw'] = raw
        self.store_search_fixture(db, artifact=3)
        for lang, label, unknown in [('ja', '1946-03（推定）', '日: 不明'), ('en', '1946-03 (probable)', 'Day: Unknown')]:
            client.set_cookie('jdl_language', lang, domain='127.0.0.1')
            for path, args in [('/sessions', dict(date='1946-03')), ('/recordings', dict(date='1946-03')),
                               ('/sessions/detail', dict(record_id='s', source_id='a', artifact=3, block='s-t2')),
                               ('/sessions/detail', dict(record_id='s', source_id='a', artifact=3)),
                               ('/recordings/detail', dict(record_id='s-t2-r1', source_id='a', artifact=3)),
                               ('/personnel/detail', dict(record_id='s-p4', source_id='a', artifact=3, tab='recordings'))]:
                with self.subTest(language=lang, path=path, args=args):
                    response = get(path, **args)
                    self.assertEqual(response.status_code, 200)
                    body = response.get_data(as_text=True)
                    self.assertIn(label, body)
                    if path in ('/sessions/detail', '/recordings/detail'):
                        self.assertIn(raw, body)
                        self.assertIn(unknown, body)


    def test_stage10_presentation_states(self):
        from importlib.util import find_spec
        if find_spec('flask') is None:
            self.skipTest('Flask unavailable in this verification environment')
        from flask import render_template
        from jdl.web import create_app
        from jdl.web.i18n import translate, ui_label, ui_icon
        from jdl.storage.metadata import set_enabled
        from jdl.search.queries import COLLECTIONS
        from bs4 import BeautifulSoup
        from types import SimpleNamespace
        for collection in COLLECTIONS:
            self.data.setdefault(collection, [])
        self.table(3, 1, self.date(1), self.people(2, 'A'), 2)
        db = self.search_db()
        app = create_app(db)
        app.testing = True
        client = app.test_client()
        base = 'http://127.0.0.1'
        def get(path, **query):
            response = client.get(path, query_string=query, base_url=base)
            self.assertEqual(response.status_code, 200, (path, query))
            return BeautifulSoup(response.get_data(as_text=True), 'html.parser')
        for lang in ('ja', 'en'):
            client.set_cookie('jdl_language', lang, domain='127.0.0.1')
            home = get('/')
            self.assertIn(translate(lang, 'home.empty_title'), home.get_text(' ', strip=True))
            self.assertEqual(len(home.select('nav a')), 11)
            self.assertEqual(home.select_one('nav a[href="/recording-notes"]').get_text(strip=True), translate(lang, 'recording_note.title'))
            self.assertEqual(home.select_one('nav a[href="/albums"]').get_text(strip=True), translate(lang, 'nav.albums'))
            self.assertEqual(home.select_one('nav a[href="/reviews"]').get_text(strip=True), translate(lang, 'review.title'))
            self.assertEqual(home.select_one('nav a[href="/media/gallery"]').get_text(strip=True), translate(lang, 'media.gallery'))
            self.assertFalse(home.select('nav a[href="/media"]'))
            self.assertEqual(len(home.select('.source-flow > div')), 3)
            self.assertEqual([a['href'] for a in home.select('.home-next a')], ['/sources/import'])
            opened = [d.has_attr('open') for d in get('/guide').select('#guide-flows > details')]
            self.assertEqual(opened, [True] + [False] * 5)
            self.assertFalse(get('/sources').select_one('#source-empty').has_attr('hidden'))
            sources = get('/sources/import')
            self.assertEqual(len(sources.select('.source-flow > div')), 3)
            self.assertTrue(sources.select_one('.source-flow-panel').has_attr('open'))
            self.assertTrue(sources.select_one('form#source-import input[name=csrf]'))
            self.assertIn(translate(lang, 'management.analyze_and_review'), sources.get_text(' ', strip=True))
            self.assertFalse(sources.select('style, [style]'))
            for path in ('/sessions', '/recordings', '/personnel', '/reviews'):
                empty = get(path)
                self.assertIn(translate(lang, 'research.no_search_sources'), empty.get_text(' ', strip=True))
                self.assertFalse(empty.select('.pagination'))
        self.store_search_fixture(db)
        before = db.read_bytes()
        for lang in ('ja', 'en'):
            client.set_cookie('jdl_language', lang, domain='127.0.0.1')
            home = get('/')
            self.assertFalse(home.select('.home-notice'))
            self.assertIn(translate(lang, 'research.heading_count'), home.get_text(' ', strip=True))
            self.assertEqual(len(home.select('.home-next')), 1)
            initial = get('/search/sessions')
            self.assertTrue(initial.select_one('.search-initial'))
            self.assertEqual(initial.select_one('nav a[aria-current]')['href'], '/sessions')
            self.assertFalse(initial.select('.results-heading'))
            detail = get('/sessions/detail', record_id='s', source_id='a', artifact=1, block='s-t1')
            self.assertNotIn(translate(lang, 'research.block_navigation'), detail.get_text(' ', strip=True))
            self.assertIn(translate(lang, 'research.session_overview'), detail.get_text(' ', strip=True))
            group = detail.select_one('.group-scope a')
            self.assertIsNotNone(group)
            self.assertNotIn('block=', group['href'])
            result = get('/sessions', title='Birdland')
            self.assertEqual(len(result.select('.pagination')), 1)
            self.assertFalse(result.select('.pagination a'))
            self.assertTrue(result.select_one('.result-range'))
            result = get('/sessions', title='Birdland', source='a', page=99, page_size=25, direction='desc')
            self.assertFalse(result.select('.result-range'))
            self.assertEqual(len(result.select('.pagination a')), 1)
            from urllib.parse import parse_qs, urlsplit
            args = parse_qs(urlsplit(result.select_one('.pagination a')['href']).query)
            self.assertEqual(args, {'title':['Birdland'], 'source':['a'], 'page':['1'], 'page_size':['25'], 'direction':['desc']})
            result = get('/personnel/detail', record_id='s-p2', source_id='a', artifact=1, name='A')
            self.assertEqual(len(result.select('.research-tabs a')), 4)
            self.assertEqual(len(result.select('.research-tabs [aria-current=page]')), 1)
            self.assertIn(translate(lang,'research.registered_source_count',count=1), result.select_one('.personnel-source-count').get_text(strip=True))
            result = get('/personnel/detail', record_id='s-p2', source_id='a', artifact=1, name='A', tab='evidence', page=99)
            self.assertFalse(result.select('.result-range'))
            self.assertEqual(len(result.select('.pagination a')), 1)
            result = get('/recordings', title='no-match')
            self.assertFalse(result.select('.pagination'))
            self.assertIn(translate(lang, 'research.empty'), result.get_text(' ', strip=True))
            with app.test_request_context('/sources/import', method='POST', base_url=base,
                                          headers={'Accept-Language': lang}):
                self.assertEqual(ui_label('名前・別名'), translate(lang, 'research.alias'))
                with self.assertRaises(ValueError):
                    ui_icon('<script>')
                for reanalysis in (False, True):
                    body = render_template('import_review.html', csrf='fixture', kinds={}, error=None,
                        session_status=None, album_status=None, archive_root='', started=False, finished=False,
                        entry=dict(token='fixture', pages=dict(discography=dict(sha256='a'*64)), subject='A',
                                   subject_type='artist', choices=None, albums=None, check=None, archive=None,
                                   sessions=dict(name='Example', known=reanalysis, state='pending', error=None,
                                                 counts={'sessions': 1, 'recordings': 2}, keys=('a', 'a'),
                                                 other_address=False, index=None)))
                    body = BeautifulSoup(body, 'html.parser').select_one('main').get_text(' ', strip=True)
                    self.assertIn(translate(lang, 'management.registration_definition'), body)
                    self.assertIn(translate(lang, 'management.registration_update_note' if reanalysis else 'management.registration_new_note'), body)
                    self.assertNotIn(translate(lang, 'management.registration_new_note' if reanalysis else 'management.registration_update_note'), body)
        self.assertEqual(db.read_bytes(), before)
        set_enabled(db, 'a', 1, False)
        for lang in ('ja', 'en'):
            client.set_cookie('jdl_language', lang, domain='127.0.0.1')
            home = get('/')
            self.assertIn(translate(lang, 'home.disabled_title'), home.get_text(' ', strip=True))
            self.assertNotIn(translate(lang, 'home.empty_title'), home.get_text(' ', strip=True))
            self.assertEqual([a['href'] for a in home.select('.home-next a')], ['/sources'])
            for path in ('/sessions', '/recordings', '/personnel', '/reviews'):
                self.assertIn(translate(lang,'research.no_search_sources'), get(path).get_text(' ', strip=True))

    def test_stage10_registration_status(self):
        from importlib.util import find_spec
        if find_spec('flask') is None:
            self.skipTest('Flask unavailable in this verification environment')
        import hashlib
        import json
        import tempfile
        from pathlib import Path
        from bs4 import BeautifulSoup
        from common_json_fixtures import ReviewFixture
        from jdl.web import create_app
        from jdl.web.i18n import translate
        from jdl.storage import list_sources, list_documents
        from jdl.storage.metadata import get_metadata, set_enabled
        db = self.search_db()
        app = create_app(db)
        app.testing = True
        client = app.test_client()
        base = 'http://127.0.0.1'
        fixture = ReviewFixture(); fixture.setUp()
        document = fixture.convert()
        document['source_snapshots'][0]['media_type'] = 'text/html'
        original = b'fixture'
        def register(payload, lang):
            client.set_cookie('jdl_language', lang, domain='127.0.0.1')
            with client.session_transaction(base_url=base) as session:
                session['csrf'] = 'fixture-csrf'
            part = dict(name='Fixture', known=True, state='pending', error=None, source_id=None, document_id=None,
                        other_address=False, payload=payload, counts=dict(sessions=1, recordings=1), keys=('a', 'a'), index=None)
            page = dict(raw=original, sha256=hashlib.sha256(original).hexdigest(), filename='a.html', url='')
            app.extensions['jdl_imports'].put('fixture-csrf', dict(
                token='fixture', pages=dict(discography=page), subject='A', subject_type='artist', error=None,
                choices=None, sessions=part, albums=None, check=None, check_source=None, archive=None))
            response = client.post('/sources/register', base_url=base, follow_redirects=True,
                                   data=dict(csrf='fixture-csrf', token='fixture'))
            self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
            return BeautifulSoup(response.get_data(as_text=True), 'html.parser')
        raw = json.dumps(document, ensure_ascii=False).encode()
        first = register(raw, 'ja')
        self.assertEqual([x.get_text(strip=True) for x in first.select('.status-pair strong')], [translate('ja','management.enabled'),translate('ja','management.in_use')])
        source = list_sources(db)[0]['source_document_id']
        revision = get_metadata(db, source)['revision']
        set_enabled(db, source, revision, False)
        for lang in ('ja','en'):
            before = db.read_bytes()
            duplicate = register(raw, lang)
            self.assertEqual([x.get_text(strip=True) for x in duplicate.select('.status-pair strong')], [translate(lang,'management.disabled'),translate(lang,'management.in_use')])
            self.assertEqual(db.read_bytes(), before)
        second = register(json.dumps(document, ensure_ascii=False, indent=2).encode(), 'en')
        self.assertEqual([x.get_text(strip=True) for x in second.select('.status-pair strong')], [translate('en','management.disabled'),translate('en','management.inactive')])
        self.assertTrue(second.select_one('form[action="/sources/activate"] input[name=csrf]'))
        self.assertEqual(len(list_documents(db, source)), 2)
        self.assertEqual(sum(bool(d['active']) for d in list_documents(db,source)), 1)
        self.assertFalse(get_metadata(db, source)['is_enabled'])

    def test_structured_dates_search_sort_and_block_preservation(self):
        from jdl.search import search_sessions, search_recordings
        from jdl.search.personnel_activity import activity
        people = self.people(1, 'A')
        # Deliberately out of chronological order; all source IDs stay intact.
        cases = (
            ('NYC, probably March, 1946', 'month'),
            ('NYC, March 15, 1946', 'day'),
            ('NYC, circa May-June, 1946', 'month_range'),
            ('NYC, May 9, 12, 14 and 15, 1949', 'multiple'),
            ('NYC, December 4 or 5, 1957', 'candidate'),
            ('NYC, between October 17-30, 1957', 'day_range'),
            ('NYC, fall 1948', 'season'),
            ('1963', 'year'),
            ('March or August, 1946 or 1947 or January, 1949', 'unresolved'),
            (None, 'missing'),
        )
        for n, (raw, label) in enumerate(cases, 1):
            source = self.date(n*3, raw) if raw is not None else None
            self.table(n*3+1, n, source, people)
            self.data['recordings'][-1]['title_raw'] = label
        # Same date and people and adjacent tables, formerly unseparated.
        # They must stay separate even now that the date is parsed.
        source = self.date(40, 'NYC, March, 1946')
        self.table(41, 11, source, people)
        self.table(42, 12, source, people)
        db = self.search_db(); self.store_search_fixture(db)
        before = db.read_bytes()
        def ids(result):
            return [i['block_ordinal'] for i in result.items]
        for mode in ('exact', 'partial'):
            for query, expected in (
                ('1946', [1, 2, 3, 11, 12]),
                ('1946-03', [1, 2, 11, 12]),
                ('1946-03-15', [2]),
                ('1946-06', [3]), ('1946-06-01', []),
                ('1949-05-12', [4]), ('1949-05-10', []),
                ('1957-12-04', [5]), ('1957-10-20', [6]),
                ('1948', [7]), ('1948-09', []),
                ('1963-01', []), ('1957-02-30', []),
            ):
                with self.subTest(mode=mode, query=query):
                    result = search_sessions(db, date=query, match=mode, sort='id')
                    self.assertEqual(ids(result), expected)
                    self.assertEqual(search_recordings(db, date=query, match=mode).total_count, len(expected))
        for query, category in [('1957-12-04', 'candidate'), ('1957-10-20', 'range'), ('1949-05-12', 'multiple')]:
            hit = search_sessions(db, date=query).items[0]['matches']['date'][0]
            self.assertEqual(hit['match_kind'], category)
            self.assertTrue(hit['date_raw'])
        self.assertEqual(ids(search_sessions(db, date='probably')), [1])
        probable = search_sessions(db, date='1946-03').items[0]['matches']['date'][0]
        self.assertEqual((probable['date_qualifier'], probable['date_expression_kind']), ('probable', 'single'))
        self.assertEqual(search_sessions(db, place='1946', title='Birdland').total_count, 1)  # unresolved raw only
        self.assertEqual(search_recordings(db, place='1946', title='month').total_count, 0)
        self.assertEqual(search_recordings(db, date='NYC').total_count, 0)
        self.assertEqual(ids(search_sessions(db, sort='date')), [1, 11, 12, 2, 3, 7, 4, 6, 5, 8, 9, 10])
        self.assertEqual(ids(search_sessions(db, sort='date', descending=True)), [8, 5, 6, 4, 7, 3, 2, 1, 11, 12, 9, 10])
        self.assertEqual([i['recording_table_ids'] for i in search_sessions(db, date='1946-03').items][-2:], [('s-t11',), ('s-t12',)])
        self.assertEqual(search_sessions(db, sort='date', page_size=2).total_count, 12)
        self.assertEqual([i['record']['recording_table_id'] for i in search_recordings(db, sort='date').items],
                         [f's-t{n}' for n in (1, 11, 12, 2, 3, 7, 4, 6, 5, 8, 10, 9)])
        # Activity chronology uses the same keys, but exact-date statistics
        # must not turn sort positions into historical calendar dates.
        result = activity(db, 'A')
        self.assertEqual(result['days'], ['1946-03-15'])
        self.assertEqual(result['recordings'][0]['record']['recording_table_id'], 's-t1')
        self.assertEqual(db.read_bytes(), before)


    def test_date_display_detail_scope(self):
        from jdl.search import get_session, get_recording
        from jdl.search.queries import COLLECTIONS
        for collection in COLLECTIONS:
            self.data.setdefault(collection, [])
        date = self.date(1, 'NYC, probably March, 1946')
        self.table(3, 1, date, self.people(2, 'A'))
        self.table(5, 2, date, self.people(4, 'B'))
        self.table(8, 3, self.date(6, 'NYC, fall 1948'), self.people(7, 'C'))
        db = self.search_db(); self.store_search_fixture(db)
        before = db.read_bytes()
        parent = get_session(db, 's', source_id='a')['date_place_sources']
        self.assertEqual([f['date_origin'] for f in parent], ['direct', 'inherited', 'direct'])
        self.assertEqual([f['source_metadata_block_id'] for f in parent], ['s-b1', 's-b1', 's-b6'])
        recording = get_recording(db, 's-t2-r1', source_id='a')['date_place_sources']
        self.assertEqual(recording, [parent[1]])
        selected = get_session(db, 's', source_id='a', first_recording_table_id='s-t2')
        self.assertEqual(selected['date_place_sources'], recording)
        self.assertEqual(db.read_bytes(), before)


    def test_stage9_compound_search_scope_and_legacy_blocks(self):
        from jdl.search import search_sessions, search_recordings
        from jdl.search.personnel_activity import activity
        source = self.date(1,'NYC, October 22, 1985; Utopia Studios, released April 21, 2018')
        person = self.people(2,'A')
        self.table(3,1,source,person)
        self.table(4,2,source,person)
        source2 = self.date(5,'The Villa; Manor Studio, released 1986')
        self.table(6,3,source2,person)
        source3 = self.date(7,'NYC, January 19-February, 1991')
        self.table(8,4,source3,person)
        db = self.search_db(); self.store_search_fixture(db)
        before = db.read_bytes()
        for search in (search_sessions,search_recordings):
            self.assertEqual(search(db,date='1985-10-22',place='NYC').total_count,2)
            self.assertEqual(search(db,date='1985-10-22',place='Utopia Studios').total_count,0)
            self.assertEqual(search(db,place='Utopia Studios').total_count,2)
            self.assertEqual(search(db,date='2018-04-21').total_count,0)
            self.assertEqual(search(db,date='1986').total_count,0)
            self.assertEqual(search(db,date='1991-01-19').total_count,1)
            self.assertEqual(search(db,date='1991-01-20').total_count,0)
        self.assertEqual([b['recording_table_ids'] for b in self.blocks()],[(f's-t{i}',) for i in range(1,5)])
        self.assertEqual([i['block_ordinal'] for i in search_sessions(db,sort='date').items],[1,2,4,3])
        self.assertEqual(activity(db,'A')['days'],[])
        self.assertEqual(db.read_bytes(),before)


    def test_stage9_compound_web(self):
        from importlib.util import find_spec
        if find_spec('flask') is None:
            self.skipTest('Flask unavailable in this verification environment')
        from jdl.web import create_app
        from jdl.search.queries import COLLECTIONS
        from jdl.web.i18n import translate
        for collection in COLLECTIONS:
            self.data.setdefault(collection, [])
        raw = 'NYC, October 22, 1985; Utopia Studios, released April 21, 2018'
        source = self.date(1,raw)
        self.table(3,1,source,self.people(2,'A'))
        self.table(6,2,self.date(4,'NYC, March or August, 1946 or 1947 or January, 1949'),self.people(5,'B'))
        db = self.search_db(); self.store_search_fixture(db)
        before = db.read_bytes()
        app = create_app(db); app.testing = True
        client = app.test_client()
        for lang in ('ja','en'):
            client.set_cookie('jdl_language',lang,domain='127.0.0.1')
            for path, args in (('/sessions',dict(date='1985-10-22')),
                               ('/recordings',dict(date='1985-10-22')),
                               ('/sessions/detail',dict(record_id='s',source_id='a',artifact=1,block='s-t1')),
                               ('/recordings/detail',dict(record_id='s-t1-r1',source_id='a',artifact=1)),
                               ('/personnel/detail',dict(record_id='s-p2',source_id='a',artifact=1,name='A',tab='recordings'))):
                with self.subTest(lang=lang,path=path):
                    response = client.get(path,query_string=args,base_url='http://127.0.0.1')
                    self.assertEqual(response.status_code,200)
                    body = response.get_data(as_text=True)
                    self.assertIn(translate(lang,'date.recording_candidate',value='1985-10-22'),body)
                    self.assertIn(translate(lang,'date.release_notation',value='2018-04-21'),body)
                    self.assertIn('Utopia Studios',body)
            response=client.get('/sessions',query_string=dict(date='March'),base_url='http://127.0.0.1')
            self.assertEqual(response.status_code,200)
            self.assertIn(translate(lang,'date.status.partial_separated'),response.get_data(as_text=True))
        self.assertEqual(db.read_bytes(),before)

    def test_search_forms_keep_cautions_in_one_help_block(self):
        from importlib.util import find_spec
        if find_spec('flask') is None:
            self.skipTest('Flask unavailable in this verification environment')
        from jdl.web import create_app
        from jdl.search.queries import COLLECTIONS
        from jdl.web.i18n import translate
        for collection in COLLECTIONS:
            self.data.setdefault(collection, [])
        self.table(3, 1, self.date(1), self.people(2, 'A'))
        db = self.search_db(); self.store_search_fixture(db)
        app = create_app(db); app.testing = True
        client = app.test_client()
        cases = (('/reviews', ('review.notice',)),
                 ('/sessions', ('date.search_note', 'research.block_criteria_note', 'research.session_order', 'date.order_note')),
                 ('/recordings', ('date.search_note', 'research.criteria_note', 'research.recording_order', 'date.order_note')),
                 ('/personnel', ('research.personnel_note',)))
        for lang in ('ja', 'en'):
            client.set_cookie('jdl_language', lang, domain='127.0.0.1')
            for path, notes in cases:
                with self.subTest(lang=lang, path=path):
                    response = client.get(path, query_string=dict(match='partial'), base_url='http://127.0.0.1')
                    self.assertEqual(response.status_code, 200)
                    body = response.get_data(as_text=True)
                    help_block = body.split('<details class="search-help">', 1)[1].split('</details>', 1)[0]
                    for key in notes:
                        self.assertIn(translate(lang, key), help_block)
                        self.assertEqual(body.count(translate(lang, key)), 1)


class DateFactTests(unittest.TestCase):
    """Stage 8-C date-only grammar; no source or library writes."""

    def test_single_date_precision_and_qualifiers(self):
        from jdl.search.date_facts import parse_date
        cases = (
            ('June 30, 1950', (1950, 6, 30, None, None, 'day'), 'unqualified'),
            ('1950-06-30', (1950, 6, 30, None, None, 'day'), 'unqualified'),
            ('June, 1947', (1947, 6, None, None, None, 'month'), 'unqualified'),
            ('March, 1948', (1948, 3, None, None, None, 'month'), 'unqualified'),
            ('1963', (1963, None, None, None, None, 'year'), 'unqualified'),
            ('probably March, 1946', (1946, 3, None, None, None, 'month'), 'probable'),
            ('circa 1950', (1950, None, None, None, None, 'year'), 'approximate'),
            ('fall 1948', (1948, None, None, 'autumn', None, 'season'), 'unqualified'),
            ('circa spring 1952', (1952, None, None, 'spring', None, 'season'), 'approximate'),
            ('winter 1952', (1952, None, None, 'winter', None, 'season'), 'unqualified'),
            ('early 1953', (1953, None, None, None, 'early', 'year'), 'unqualified'),
            ('early June, 1963', (1963, 6, None, None, 'early', 'month'), 'unqualified'),
            ('mid June, 1963', (1963, 6, None, None, 'middle', 'month'), 'unqualified'),
            ('late 1963', (1963, None, None, None, 'late', 'year'), 'unqualified'),
            ('possibly November, 1958', (1958, 11, None, None, None, 'month'), 'possible'),
            ('1957?', (1957, None, None, None, None, 'year'), 'unclear'),
        )
        for raw, expected, qualifier in cases:
            with self.subTest(raw=raw):
                fact = parse_date(raw)
                self.assertEqual((fact.raw, fact.parse_status), (raw, 'parsed'))
                self.assertEqual((fact.expression.kind, fact.expression.qualifier), ('single', qualifier))
                v, = fact.expression.values
                self.assertEqual((v.year, v.month, v.day, v.season, v.period, v.precision), expected)

    def test_ranges_multiple_and_alternative_dates(self):
        from jdl.search.date_facts import parse_date
        cases = (
            ('between October 17-30, 1957', 'range', [(1957, 10, 17), (1957, 10, 30)], 'unqualified'),
            ('circa May-June, 1946', 'range', [(1946, 5, None), (1946, 6, None)], 'approximate'),
            ('May 9, 12, 14 and 15, 1949', 'multiple', [(1949, 5, d) for d in (9, 12, 14, 15)], 'unqualified'),
            ('May 9, 12, 14, and 15, 1949', 'multiple', [(1949, 5, d) for d in (9, 12, 14, 15)], 'unqualified'),
            ('November or December, 1957', 'alternatives', [(1957, 11, None), (1957, 12, None)], 'unqualified'),
            ('December 4 and 5, 1957', 'multiple', [(1957, 12, 4), (1957, 12, 5)], 'unqualified'),
            ('December 4 or 5, 1957', 'alternatives', [(1957, 12, 4), (1957, 12, 5)], 'unqualified'),
            ('June 30, 1950 to July 2, 1950', 'range', [(1950, 6, 30), (1950, 7, 2)], 'unqualified'),
            ('1946 or 1947', 'alternatives', [(1946, None, None), (1947, None, None)], 'unqualified'),
            ('March 1946 or probably June 1947', 'alternatives', [(1946, 3, None), (1947, 6, None)], 'unqualified'),
        )
        for raw, kind, values, qualifier in cases:
            with self.subTest(raw=raw):
                fact = parse_date(raw)
                self.assertEqual(fact.parse_status, 'parsed')
                self.assertEqual((fact.expression.kind, fact.expression.qualifier), (kind, qualifier))
                self.assertEqual([(v.year, v.month, v.day) for v in fact.expression.values], values)
        e = parse_date('March 1946 or probably June 1947').expression
        self.assertEqual([v.qualifier for v in e.values], ['unqualified', 'probable'])

    def test_unresolved_and_invalid_date_not_promoted(self):
        from jdl.search.date_facts import parse_date
        raw = 'March or August, 1946 or 1947 or January, 1949'
        fact = parse_date(raw)
        self.assertEqual((fact.raw, fact.parse_status, fact.expression.kind), (raw, 'partial', 'unresolved'))
        self.assertEqual(fact.expression.values, ())
        self.assertEqual(fact.expression.unresolved_tokens,
                         ('March', 'or', 'August', ',', '1946', 'or', '1947', 'or', 'January', ',', '1949'))
        for raw in ('probably March 1946 or June 1947', 'March or May and June, 1946',
                    'May 1 or 2, 3, 1949'):
            with self.subTest(raw=raw):
                fact = parse_date(raw)
                self.assertEqual(fact.parse_status, 'partial')
                self.assertEqual(fact.expression.values, ())
        for raw in ('February 29, 1950', 'April 31, 1950', '1950-00', '1950-123',
                    '0000', 'October 30-17, 1957', 'May 1 and 32, 1949',
                    'NYC, June 30, 1950', 'Studio 1950', 'Marching or May 1950',
                    'June 30, 1950 extra', 'before 1950'):
            with self.subTest(raw=raw):
                fact = parse_date(raw)
                self.assertEqual((fact.raw, fact.parse_status, fact.expression), (raw, 'unparsed', None))
        self.assertEqual(parse_date('February 29, 1948').expression.values[0].day, 29)

    def test_raw_preservation_and_immutable_cached_result(self):
        from dataclasses import FrozenInstanceError
        from jdl.search.date_facts import parse_date
        for raw in (None, '', '  \t'):
            self.assertEqual((parse_date(raw).raw, parse_date(raw).parse_status), (raw, 'missing'))
        raw = '  circa May\u2013June, 1946  '
        fact = parse_date(raw)
        self.assertEqual(fact.raw, raw)
        self.assertEqual(fact.expression.kind, 'range')
        self.assertIs(parse_date(raw), fact)
        with self.assertRaises(FrozenInstanceError):
            fact.expression.values[0].day = 1
        self.assertIsNone(parse_date(raw).expression.values[0].day)


    def test_date_place_separation_and_sort_positions(self):
        from jdl.search.session_facts import session_date_fact, fact_date_sort_key, fact_match
        cases = (
            ('NYC, probably March, 1946', 'NYC', 'probably March, 1946', (1946, 3, 0)),
            ('Birdland, NYC, June 30, 1950', 'Birdland, NYC', 'June 30, 1950', (1950, 6, 30)),
            ('circa spring 1952', '記述なし', 'circa spring 1952', (1952, 3, 0)),
            ('early June, 1963', '記述なし', 'early June, 1963', (1963, 6, 1)),
            ('mid 1963', '記述なし', 'mid 1963', (1963, 6, 15)),
            ('late 1963', '記述なし', 'late 1963', (1963, 12, 25)),
            ('winter 1952', '記述なし', 'winter 1952', (1952, 1, 0)),
        )
        for raw, place, date_raw, key in cases:
            with self.subTest(raw=raw):
                fact = session_date_fact(raw)
                self.assertEqual((fact['raw'], fact['place'], fact['date_raw']), (raw, place, date_raw))
                self.assertEqual(fact_date_sort_key(fact), key)
        for raw in ('NYC, February 30, 1950', 'NYC, Feb 30, 1950',
                    'NYC, early, June 30, 1950', 'NYC, 4, 1950',
                    'Studio 1950', 'June 30, 1950 extra'):
            with self.subTest(raw=raw):
                fact = session_date_fact(raw)
                self.assertEqual((fact['date'], fact['place']), ('未分離（原表記）', raw))
                self.assertIsNone(fact_date_sort_key(fact))
                self.assertIsNone(fact_match(fact, 'date', '1950', 'partial'))
        # Stage 9 permits a proven place boundary for a date-only partial.
        raw = 'NYC, March or August, 1946 or 1947 or January, 1949'
        fact = session_date_fact(raw)
        self.assertEqual((fact['place'], fact['boundary_status'], fact['date_parse_status']), ('NYC', 'separated', 'partial'))
        self.assertIsNone(fact_date_sort_key(fact))
        self.assertIsNone(fact_match(fact, 'date', '1946', 'partial'))
        self.assertIsNone(fact_match(session_date_fact('1963'), 'date', '1963-0', 'partial'))


    def test_localized_date_display_preserves_precision_and_relations(self):
        import json
        from pathlib import Path
        from jdl.search.date_display import format_date, date_evidence, unique_date_places
        from jdl.search.session_facts import session_date_fact
        root = Path(__file__).resolve().parents[1] / 'jdl/web/locales'
        cases = (
            ('June 30, 1950', '1950-06-30', '1950-06-30'),
            ('NYC, probably March, 1946', '1946-03（推定）', '1946-03 (probable)'),
            ('circa May-June, 1946', '1946-05〜06頃', 'Approx. 1946-05 to 06'),
            ('fall 1948', '1948年秋', 'Autumn 1948'),
            ('May 9, 12, 14 and 15, 1949', '1949-05-09・12・14・15', '1949-05-09 / 12 / 14 / 15'),
            ('circa spring 1952', '1952年春頃', 'Approx. Spring 1952'),
            ('early 1953', '1953年初頭', 'Early 1953'),
            ('between October 17-30, 1957', '1957-10-17〜30', '1957-10-17 to 30'),
            ('November or December, 1957', '1957-11 または 12', '1957-11 or 12'),
            ('1963', '1963年', '1963'),
            ('early June, 1963', '1963-06上旬', 'Early 1963-06'),
            ('March or August, 1946 or 1947 or January, 1949', '未分離（関係未解決）', 'Unseparated (relationships unresolved)'),
            ('February 30, 1950', '未分離（原文を保持）', 'Unseparated (Original Text Preserved)'),
        )
        for language, idx in [('ja', 1), ('en', 2)]:
            catalog = json.loads((root / (language + '.json')).read_text())
            def tr(key, **values): return catalog[key].format(**values)
            for case in cases:
                with self.subTest(language=language, raw=case[0]):
                    fact = session_date_fact(case[0]); parsed = date_evidence(fact)
                    self.assertEqual(format_date(parsed, tr), case[idx])
                    self.assertEqual(fact['raw'], case[0])
            fact = session_date_fact(cases[1][0])
            self.assertIsNone(date_evidence(fact).expression.values[0].day)
            self.assertEqual(list(unique_date_places([fact, fact])), [fact])


    def test_stage9_cross_month_and_year_ranges(self):
        from jdl.search.date_facts import parse_date, structured_date_match, date_sort_key
        cases = (
            ('May 1-June, 1980', [(1980, 5, 1), (1980, 6, None)]),
            ('January 31-February 4, 1985', [(1985, 1, 31), (1985, 2, 4)]),
            ('October, 1985-January, 1986', [(1985, 10, None), (1986, 1, None)]),
            ('January 19-February, 1991', [(1991, 1, 19), (1991, 2, None)]),
            ('January 1985 to February 4, 1985', [(1985, 1, None), (1985, 2, 4)]),
        )
        for raw, expected in cases:
            with self.subTest(raw=raw):
                fact = parse_date(raw)
                self.assertEqual(fact.parse_status, 'parsed')
                self.assertEqual(fact.expression.kind, 'range')
                self.assertEqual([(v.year, v.month, v.day) for v in fact.expression.values], expected)
                self.assertEqual(fact.raw, raw)
        mixed = parse_date('January 19-February, 1991')
        for term, expected in [('1991','range'), ('1991-01','range'), ('1991-02','range'),
                               ('1991-01-19','endpoint'), ('1991-01-20',None), ('1991-02-15',None), ('1991-03',None)]:
            self.assertEqual(structured_date_match(mixed, term), expected, term)
        self.assertEqual(date_sort_key(mixed), (1991, 1, 19))
        self.assertEqual(structured_date_match(parse_date('January 31-February 4, 1985'), '1985-02-02'), 'range')
        self.assertEqual(structured_date_match(parse_date('October, 1985-January, 1986'), '1986-01'), 'range')
        for raw in ('December 30-January 2, 1985', 'January 31-February 30, 1985',
                    'June 1986-May 1985', 'December-January, 1985'):
            self.assertNotEqual(parse_date(raw).parse_status, 'parsed', raw)

    def test_stage9_multiple_months_and_boundaries(self):
        from jdl.search.date_facts import parse_date, structured_date_match
        from jdl.search.session_facts import session_date_fact, legacy_session_date_place, fact_match
        fact = parse_date('June 1, 6, and July 7, 1972')
        self.assertEqual(fact.expression.kind, 'multiple')
        self.assertEqual([(v.year,v.month,v.day) for v in fact.expression.values], [(1972,6,1),(1972,6,6),(1972,7,7)])
        self.assertEqual(structured_date_match(fact, '1972-06-06'), 'multiple')
        self.assertIsNone(structured_date_match(fact, '1972-06-07'))
        self.assertNotEqual(parse_date('December 30, and January 2, 1985').parse_status, 'parsed')
        self.assertNotEqual(parse_date('June 1 or 6 and July 7, 1972').parse_status, 'parsed')
        for raw, place, day in (
            ('Portland State College Jazz Festival, Oriental Theatre, Portland, OR, May 21, 1966', 'Portland State College Jazz Festival, Oriental Theatre, Portland, OR', '1966-05-21'),
            ('television broadcast, Late Night With David Letterman, ABC TV Studios, NYC, December 11, 1987', 'television broadcast, Late Night With David Letterman, ABC TV Studios, NYC', '1987-12-11'),
        ):
            f = session_date_fact(raw)
            self.assertEqual((f['raw'], f['place'], f['date'], f['boundary_status']), (raw, place, day, 'separated'))
            self.assertEqual(legacy_session_date_place(raw)[0], '未分離（原表記）' if 'Portland' in raw else day)
        f = session_date_fact('probably Los Angeles, CA area, circa May-June, 1946')
        self.assertEqual((f['place_qualifier'],f['date_qualifier']), ('probable','approximate'))
        self.assertEqual(f['place'], 'probably Los Angeles, CA area')
        f = session_date_fact('Los Angeles, CA, March or August, 1946 or 1947 or January, 1949')
        self.assertEqual((f['boundary_status'],f['date_parse_status']),('separated','partial'))
        self.assertEqual(fact_match(f,'date','March','partial'),'text')
        self.assertIsNone(fact_match(f,'date','1949','partial'))
        self.assertIsNone(fact_match(f,'place','January','partial'))

    def test_stage9_release_and_place_scope(self):
        from jdl.search.session_facts import session_date_fact, fact_pair_matches, fact_match, fact_date_sort_key
        raw = 'Ameraycan Studios, Los Angeles, CA, October 22, 1985; Utopia Studios; The Village, Los Angeles, CA, released April 21, 2018'
        f = session_date_fact(raw)
        self.assertEqual(f['raw'],raw)
        self.assertEqual(f['date'],'1985-10-22')
        self.assertEqual(f['release_date_raw'],'April 21, 2018')
        self.assertEqual(f['place_candidates'],('Ameraycan Studios, Los Angeles, CA','Utopia Studios','The Village, Los Angeles, CA'))
        for mode in ('exact','partial'):
            self.assertIsNotNone(fact_pair_matches(f,'1985-10-22','Ameraycan Studios, Los Angeles, CA',mode))
            self.assertIsNone(fact_pair_matches(f,'1985-10-22','Utopia Studios',mode))
            self.assertIsNone(fact_match(f,'date','2018-04-21',mode))
            self.assertIsNotNone(fact_match(f,'place','Utopia Studios',mode))
        self.assertIsNone(fact_match(f,'date','April','partial'))
        self.assertEqual(fact_date_sort_key(f),(1985,10,22))
        f = session_date_fact('The Villa, North Hollywood, CA; Manor Studio, Los Angeles, CA, released 1986')
        self.assertEqual((f['date_parse_status'],f['release_date_raw']),('missing','1986'))
        self.assertIsNone(fact_date_sort_key(f))
        self.assertIsNone(fact_match(f,'date','1986','partial'))
        self.assertIsNotNone(fact_match(f,'place','Manor Studio','partial'))
        # No date is distributed across clauses, including unsupported notations.
        f = session_date_fact('NYC, June 30, 1950; London, July 1, 1950, released 2000')
        self.assertEqual(f['date_parse_status'],'unparsed')
        self.assertIsNone(fact_match(f,'date','1950','partial'))
        self.assertIsNone(fact_date_sort_key(f))
        self.assertTrue(f['unresolved_clauses'])
        f = session_date_fact('NYC, June 30, 1950; London')
        self.assertIsNone(fact_pair_matches(f,'1950-06-30','London','partial'))
        self.assertIsNotNone(fact_pair_matches(f,'1950-06-30','NYC','exact'))
        f = session_date_fact('Released Studios, June 30, 1950')
        self.assertEqual(f['date'],'1950-06-30')
        self.assertIsNone(f['release_date_raw'])

    def test_stage10_common_pager(self):
        from pathlib import Path
        import json
        from types import SimpleNamespace
        from jinja2 import Environment, FileSystemLoader, select_autoescape
        from bs4 import BeautifulSoup
        from urllib.parse import parse_qs, urlsplit
        root = Path(__file__).resolve().parents[1] / 'jdl/web'
        for lang in ('ja','en'):
            catalog = json.loads((root/'locales'/f'{lang}.json').read_text())
            def tr(key, **values):
                value = catalog[key]
                if isinstance(value, dict): value = value['one' if values['count'] == 1 else 'other']
                return value.format(**{k:f'{v:,}' if type(v) is int else v for k,v in values.items()})
            env = Environment(loader=FileSystemLoader(root/'templates'), autoescape=select_autoescape())
            env.globals.update(t=tr, ui_icon=lambda name:'', ui_language=lambda:lang,
                management_messages=lambda:{}, url_for=lambda endpoint, **kw:'/sources' if endpoint=='web.sources_view' else '/static/'+kw.get('filename',''),
                request=SimpleNamespace(method='GET',path='/sessions'), active_menu=lambda:'/sessions')
            template=env.from_string("{% extends 'base.html' %}{% block content %}{{ ui_range(page,size,shown,total) }}{{ ui_pager(page,pages,total,href) }}{% endblock %}")
            for page,pages,total,shown,links in ((1,1,0,0,[]),(1,1,3,3,[]),(1,3,123,50,[2]),(2,3,123,50,[1,3]),(3,3,123,23,[2]),(9,3,123,0,[3])):
                body=BeautifulSoup(template.render(page=page,pages=pages,total=total,shown=shown,size=50,href=lambda p:f'/sessions?source=a&source=b&title=A%26B&page={p}'),'html.parser')
                self.assertEqual(bool(body.select('.pagination')),bool(total))
                self.assertEqual(bool(body.select('.result-range')),bool(shown))
                self.assertEqual([int(parse_qs(urlsplit(a['href']).query)['page'][0]) for a in body.select('.pagination a')],links)
                for a in body.select('.pagination a'):
                    q=parse_qs(urlsplit(a['href']).query)
                    self.assertEqual(q['source'],['a','b']); self.assertEqual(q['title'],['A&B'])
                if shown:
                    self.assertEqual(body.select_one('.result-range').get_text(strip=True),tr('research.range',first=(page-1)*50+1,last=(page-1)*50+shown,total=total))

    def test_stage9_localized_compound_evidence(self):
        import json
        from pathlib import Path
        from jinja2 import Environment, FileSystemLoader, select_autoescape
        from jdl.search.date_display import format_recording_date, format_release_date, format_place, date_evidence, unique_date_places
        from jdl.search.session_facts import session_date_fact
        root = Path(__file__).resolve().parents[1] / 'jdl/web'
        raw = 'Ameraycan Studios, Los Angeles, CA, October 22, 1985; Utopia Studios; The Village, Los Angeles, CA, released April 21, 2018'
        f = session_date_fact(raw)
        f.update(source_block_number=2, source_metadata_block_id='evidence')
        partial = session_date_fact('NYC, March or August, 1946 or 1947 or January, 1949')
        for lang in ('ja','en'):
            catalog = json.loads((root/'locales'/f'{lang}.json').read_text())
            def tr(key, **values): return catalog[key].format(**values)
            env = Environment(loader=FileSystemLoader(root/'templates'), autoescape=select_autoescape())
            env.globals.update(t=tr, date_evidence=date_evidence, release_date_label=lambda x: format_release_date(x,tr), ui_icon=lambda name: "")
            self.assertIn('1985-10-22',format_recording_date(f,tr))
            self.assertIn('2018-04-21',format_release_date(f,tr))
            self.assertIn('Utopia Studios',format_place(f,tr))
            self.assertEqual(format_recording_date(partial,tr),tr('date.status.partial_separated'))
            rendered = env.get_template('date_evidence.html').module.evidence([f])
            self.assertIn(raw,rendered)
            self.assertIn('April 21, 2018',rendered)
            self.assertIn(tr('date.dated_place'),rendered)
        another = session_date_fact(raw.replace('2018','2019'))
        self.assertEqual(len(list(unique_date_places([f,another]))),2)


class Stage9PersonnelDisplayTests(unittest.TestCase):
    def segment(self):
        return dict(personnel_segment_id='p', session_id='s', names=['Randy Hall'],
                    status='parsed_partial', text_raw='Featuring Randy Hall, solo guitar, rhythm guitar, Oberheim',
                    roles=[dict(role='guitar', additional_information=['solo']),
                           dict(role='guitar', additional_information=['rhythm'])],
                    person_modifiers=[dict(name='Randy Hall', modifier='Featuring', text_raw='Featuring')],
                    review_items=[dict(code='personnel_boundary', text_raw='Oberheim'),
                                  dict(code='additional_information', text_raw='rhythm', role_index=1)])

    def test_saved_review_position_and_display(self):
        from copy import deepcopy
        from pathlib import Path
        import json
        from jinja2 import Environment, FileSystemLoader, select_autoescape
        from importlib.util import find_spec
        from jdl.search.recording_facts import recording_personnel_rows
        root=Path(__file__).resolve().parents[1]/'jdl/web'
        if find_spec('flask') is None:
            # The presentation helper has no Flask dependency of its own.
            from runpy import run_path
            functions=run_path(str(root/'personnel_display.py'))
            session_groups,recording_groups=functions['session_groups'],functions['recording_groups']
        else:
            from jdl.web.personnel_display import session_groups, recording_groups
        p=self.segment(); before=deepcopy(p)
        item=dict(record_id='s', record=dict(session_id='s'), source_document_id='a', common_json_document_id=1,
                  related=dict(personnel_segments=[p],personnel_candidates=[dict(segment=p)]))
        session,=session_groups(item)
        recording,=recording_groups(item,recording_personnel_rows(item))
        for group in (session,recording):
            self.assertEqual([r['modifier_reviews'] for r in group['rows']],[[],['rhythm']])
        env=Environment(loader=FileSystemLoader(root/'templates'),autoescape=select_autoescape(['html']))
        for lang in ('ja','en'):
            labels=json.loads((root/'locales'/f'{lang}.json').read_text())
            env.globals.update(t=lambda key: labels[key], participation_label=lambda x:x, url_for=lambda *a,**k:'/personnel/detail',summary=lambda x:x['text_raw'])
            env.cache.clear()
            template=env.get_template('personnel_names.html')
            for group in (session,recording):
                body=template.module.group_rows(group,item)
                self.assertIn(labels['research.person_modifier']+': Featuring', body)
                self.assertIn(labels['research.partial_personnel'],body)
                self.assertIn(labels['research.review']+': Oberheim',body)
                self.assertIn('<small>solo</small>',body)
                self.assertIn('<small>rhythm ('+labels['research.review']+')</small>',body)
            legacy=deepcopy(p)
            legacy['status']='parsed'
            legacy.pop('person_modifiers')
            legacy['review_items']=[dict(code='additional_information', text_raw='solo', role_index=0)]
            legacy_item=dict(item, related=dict(personnel_segments=[legacy]))
            legacy_group,=session_groups(legacy_item)
            body=template.module.group_rows(legacy_group,legacy_item)
            self.assertIn('<small>solo ('+labels['research.review']+')</small>',body)
            self.assertIn('<small>rhythm</small>',body)
            self.assertNotIn(labels['research.partial_personnel'],body)
            self.assertNotIn(labels['research.person_modifier'],body)
            self.assertNotIn(labels['research.person_modifier'],template.module.node_notes(p,'Other Person'))
        self.assertEqual(p,before)

    def test_reference_inheritance_display_and_condition_scope(self):
        from jdl.search.recording_facts import recording_personnel_rows
        from importlib.util import find_spec
        from pathlib import Path
        from runpy import run_path
        if find_spec('flask') is None:
            functions=run_path(str(Path(__file__).resolve().parents[1]/'jdl/web/personnel_display.py'))
            session_groups, recording_groups = functions['session_groups'], functions['recording_groups']
        else:
            from jdl.web.personnel_display import session_groups, recording_groups
        from copy import deepcopy
        p = dict(personnel_segment_id='p', session_id='original', names=['Example Person'],
                 status='parsed', text_raw='Example Person, piano.', roles=[dict(role='piano')])
        link = dict(link_status='reference_candidate', reference_type='personnel_reference',
                    reference_status='candidate', target_session_id='original', review_reasons=[])
        item = dict(record_id='current', record=dict(session_id='current', explicit_number=2),
                    related=dict(personnel_candidates=[dict(segment=p, link=link)]))
        before = deepcopy(item)
        session, = session_groups(item)
        recording, = recording_groups(item, recording_personnel_rows(item))
        self.assertTrue(session['inherited'] and recording['inherited'])
        self.assertEqual(session['rows'][0]['state'], '')
        self.assertEqual(recording['rows'][0]['state'], '')
        self.assertEqual(item, before)
        # An actual review reason must not be cleared.
        link.update(link_status='review_required', reference_status='review_required', review_reasons=['Session titles differ'])
        self.assertEqual(list(recording_personnel_rows(item))[0]['state'], '要確認')
        # The same numbers in another table are not a confirmed assignment.
        p['roles'][0].update(numbers=[1], number_spec_raw='#1')
        for n in (1, 2):
            item['record']['explicit_number'] = n
            recording, = recording_groups(item, recording_personnel_rows(item))
            self.assertEqual(recording['rows'][0]['state'], '要確認')
        p['roles'][0].pop('numbers'); p['roles'][0].pop('number_spec_raw')
        link.update(link_status='reference_candidate', reference_status='candidate', review_reasons=[])
        p['qualifier_raw'] = 'probably'
        self.assertEqual(list(recording_personnel_rows(item))[0]['state'], '要確認')

    def test_reference_chain_storage_search_and_web(self):
        import tempfile, json
        from pathlib import Path
        from common_json.generation import generate_document
        from common_json.source_config import SourceConfig
        from common_json.validation import validate
        from jdl.storage import initialize_database, import_document
        from jdl.search import search_sessions, search_recordings
        from jdl.search.details import get_recording, get_session
        from jdl.search.personnel_activity import activity
        from jdl.search.recording_facts import recording_personnel_rows
        from importlib.util import find_spec
        from runpy import run_path
        web_root=Path(__file__).resolve().parents[1]/'jdl/web'
        if find_spec('flask') is None:
            functions=run_path(str(web_root/'personnel_display.py'))
            session_groups, recording_groups = functions['session_groups'], functions['recording_groups']
        else:
            from jdl.web.personnel_display import session_groups, recording_groups
        table = '<table><tr><td>M1</td><td>Example Tune</td><td>-</td></tr></table>'
        parts = ['<div id="discography-data"><h2>1940</h2>']
        for n in range(1,4):
            parts.append(f'<h3><a name="40010{n}">Example Trio</a></h3><p>'
                         + ('Example Person, piano; Other Person, bass.' if n == 1 else 'same personnel.')
                         + f'</p><p class="date">NYC, January {n}, 1940</p>' + table)
        parts.append('<p>same session.</p>'+table+'</div>')
        raw = ''.join(parts).encode()
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            source=SourceConfig('test','test','Test','test','Test','artist',root/'unused','https://example.com/test')
            doc=generate_document(raw,source,standard_only=True)
            validate(doc)
            db=root/'test.sqlite3'; initialize_database(db)
            payload=root/'input.json'; payload.write_text(json.dumps(doc),encoding='utf-8')
            imported=import_document(db,payload)
            self.assertEqual(imported.status,'imported_new_source',imported)
            self.assertEqual(len(doc['personnel_segments']),2)
            self.assertEqual(len(doc['personnel_references']),3)
            self.assertEqual(len({l['target_metadata_block_id'] for l in doc['personnel_links']}),1)
            self.assertEqual(search_sessions(db,personnel_names=('Example Person','Other Person'),match='exact').total_count,4)
            self.assertEqual(search_recordings(db,personnel_names=('Example Person','Other Person'),match='exact').total_count,4)
            self.assertEqual(len(activity(db,'Example Person')['recordings']),4)
            self.assertFalse(any(r['uncertain'] for r in activity(db,'Example Person')['recordings']))
            rid=doc['recordings'][-1]['recording_id']; sid=doc['sessions'][-1]['session_id']
            self.assertEqual({r['state'] for r in recording_personnel_rows(get_recording(db,rid))},{''})
            groups=list(session_groups(get_session(db,sid)))
            self.assertEqual(len(groups),2)
            self.assertTrue(all(g['inherited'] for g in groups))
            from jinja2 import Environment, FileSystemLoader, select_autoescape
            env=Environment(loader=FileSystemLoader(web_root/'templates'),autoescape=select_autoescape(['html']))
            session_item=get_session(db,sid)
            recording_item=get_recording(db,rid)
            for lang,label in [('ja','参照先の記述'),('en','Referenced Entry')]:
                labels=json.loads((web_root/'locales'/f'{lang}.json').read_text())
                env.globals.update(t=lambda key: labels[key], participation_label=lambda x:x,
                                   url_for=lambda *a,**k:'/detail',summary=lambda x:x['text_raw'])
                env.cache.clear()
                template=env.get_template('personnel_names.html')
                for item, rows in [(session_item, list(session_groups(session_item))),
                                   (recording_item,recording_groups(recording_item,recording_personnel_rows(recording_item)))]:
                    body=''.join(template.module.group_rows(g,item) for g in rows)
                    self.assertIn('Example Person',body)
                    self.assertIn('Other Person',body)
                    self.assertIn(label,body)
                    self.assertIn('same ',body)
            if find_spec('flask') is not None:
                from jdl.web import create_app
                app=create_app(db); app.testing=True; client=app.test_client()
                for lang,label in [('ja','参照先の記述'),('en','Referenced Entry')]:
                    client.set_cookie('jdl_language',lang,domain='127.0.0.1')
                    for path,record_id in [('/sessions/detail',sid),('/recordings/detail',rid)]:
                        response=client.get(path,query_string=dict(record_id=record_id,source_id=imported.source_document_id,artifact=imported.common_json_document_id),base_url='http://127.0.0.1')
                        self.assertEqual(response.status_code,200)
                        body=response.get_data(as_text=True)
                        self.assertIn('Example Person',body)
                        self.assertIn('Other Person',body)
                        self.assertIn(label,body)

    def stored_fixture(self):
        import tempfile, json
        from dataclasses import replace
        from pathlib import Path
        from common_json.generation import generate_document
        from common_json.source_config import SourceConfig
        from jdl.paths import resolve_paths
        from jdl.personnel import user_modifier_dictionary as store
        from jdl.storage import initialize_database, import_document
        raw=(b'<div id="discography-data"><h2>Test</h2>'
             b'<h3><a name="400101">Test session</a></h3>'
             b'<p>Featuring Randy Hall, solo guitar; Adam Holzman, Oberheim, PPG Wave, sound programming.</p>'
             b'<p class="date">January 1, 1940</p><table><tr><td>1. M1</td><td>Tune</td><td>-</td></tr></table></div>')
        temp=tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        root=Path(temp.name); paths=replace(resolve_paths(),config_root=root/'config')
        store.add_user_entry({'modifier':'Featuring','aliases':[],'scope':'person'},expected_revision='missing',paths=paths)
        source=SourceConfig('test','test','Test','test','Test','artist',root/'unused','https://example.com/test')
        doc=generate_document(raw,source,paths=paths)
        db=root/'test.sqlite3'; initialize_database(db)
        payload=root/'input.json';payload.write_text(json.dumps(doc),encoding='utf-8')
        imported=import_document(db,payload)
        self.assertEqual(imported.status,'imported_new_source',imported)
        return db,doc,imported

    def test_partial_storage_search(self):
        from jdl.search import search_sessions, search_recordings, search_personnel
        from jdl.search.review_queries import search_reviews
        db,doc,imported=self.stored_fixture()
        self.assertEqual(search_personnel(db,name='Adam Holzman',role='sound programming',match='exact').total_count,1)
        self.assertEqual(search_personnel(db,name='Oberheim',match='exact').total_count,0)
        self.assertEqual(search_sessions(db,personnel_names=('Adam Holzman',),review_required=True,match='exact').total_count,1)
        self.assertEqual(search_recordings(db,personnel_names=('Adam Holzman',),match='exact').total_count,1)
        rows=search_reviews(db,reason='personnel_boundary',query='Oberheim')['rows']
        self.assertEqual({r['text_raw'] for r in rows}, {'Oberheim','PPG Wave'})

    def test_partial_web(self):
        from importlib.util import find_spec
        if find_spec('flask') is None:
            self.skipTest('Flask unavailable in this verification environment')
        from jdl.web import create_app
        db,doc,imported=self.stored_fixture()
        app=create_app(db);app.testing=True;client=app.test_client()
        common=dict(source_id=imported.source_document_id,artifact=imported.common_json_document_id)
        for lang, person_label, partial_label in (
                ('ja','人物付加情報','一部未解析'),
                ('en','Person modifier','Partially Unparsed')):
            client.set_cookie('jdl_language',lang,domain='127.0.0.1')
            def get(path,**kw):
                response=client.get(path,query_string=dict(common,**kw),base_url='http://127.0.0.1')
                self.assertEqual(response.status_code,200,(path,kw,response.status_code))
                return response.get_data(as_text=True)
            for path,rid in [('/sessions/detail',doc['sessions'][0]['session_id']),('/recordings/detail',doc['recordings'][0]['recording_id'])]:
                body=get(path,record_id=rid)
                self.assertIn(person_label+': Featuring',body)
                self.assertIn(partial_label,body)
                self.assertIn('sound programming',body)
                self.assertIn('<small>solo</small>',body)
                self.assertIn('Oberheim',body)
            for segment in doc['personnel_segments']:
                body=get('/personnel/detail',record_id=segment['personnel_segment_id'],name=segment['names'][0],tab='evidence')
                self.assertIn(person_label if segment['names']==['Randy Hall'] else partial_label,body)
            response=client.get('/reviews',query_string=dict(reason='personnel_boundary',q='Oberheim'),base_url='http://127.0.0.1')
            self.assertEqual(response.status_code,200)
            review_body=response.get_data(as_text=True)
            self.assertIn('/dictionaries/modifiers?',review_body)
            self.assertIn('/dictionaries/modifiers/person?',review_body)


class Stage10SourceArchiveTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path
        from hashlib import sha256
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.html = Path(temp.name) / 'html'
        self.html.mkdir()
        self.raw = b'<html>\r\n<title>Fixture</title>\r\n</html>'
        self.digest = sha256(self.raw).hexdigest()
        self.archive = self.html / 'archive'
        self.target = self.archive / (self.digest + '.html')

    def save(self):
        from jdl.source_archive import preserve_original
        return preserve_original(self.html, self.raw, self.digest, len(self.raw))

    def status(self):
        from jdl.source_archive import archive_status
        return archive_status(self.html, self.digest, len(self.raw))

    def test_archive_create_reuse_and_new_version(self):
        from hashlib import sha256
        from jdl.source_archive import preserve_original
        manual = self.html / 'Original.html'
        manual.write_bytes(self.raw)
        self.assertEqual(self.status(), 'missing')
        self.assertFalse(self.archive.exists())
        self.assertEqual(self.save(), 'created')
        self.assertEqual(self.target.read_bytes(), self.raw)
        self.assertEqual(self.target.stat().st_mode & 0o777, 0o600)
        inode = self.target.stat().st_ino
        self.assertEqual(self.save(), 'reused')
        self.assertEqual(self.target.stat().st_ino, inode)
        self.assertEqual(self.status(), 'present')
        updated = self.raw + b'\n'
        digest = sha256(updated).hexdigest()
        self.assertEqual(preserve_original(self.html, updated, digest, len(updated)), 'created')
        self.assertEqual((self.archive / (digest + '.html')).read_bytes(), updated)
        self.assertEqual(sorted(p.name for p in self.archive.iterdir()), sorted([self.target.name, digest + '.html']))
        self.assertEqual(manual.read_bytes(), self.raw)
        self.assertEqual(self.target.read_bytes(), self.raw)

    def test_archive_mismatched_bytes_and_metadata(self):
        from jdl.source_archive import preserve_original, archive_status
        for digest, size in [('0'*64, len(self.raw)), (self.digest, len(self.raw)+1), ('../wrong', len(self.raw))]:
            with self.subTest(digest=digest, size=size):
                with self.assertRaises(ValueError):
                    preserve_original(self.html, self.raw, digest, size)
                self.assertFalse(self.archive.exists())
        self.assertEqual(archive_status(self.html, '../wrong', 1), 'unknown')
        self.archive.mkdir()
        for wrong in (b'x', b'x'*len(self.raw)):
            self.target.write_bytes(wrong)
            self.assertEqual(self.status(), 'present' if len(wrong)==len(self.raw) else 'unknown')
            with self.assertRaises(OSError):
                self.save()
            self.assertEqual(self.target.read_bytes(), wrong)
            self.assertEqual(list(self.archive.iterdir()), [self.target])

    def test_archive_rejects_links_and_special_files(self):
        import os
        from jdl.source_archive import read_local_file
        outside = self.html.parent / 'outside'
        outside.mkdir()
        self.archive.symlink_to(outside, target_is_directory=True)
        self.assertEqual(self.status(), 'unknown')
        with self.assertRaises(OSError):
            self.save()
        self.assertEqual(list(outside.iterdir()), [])
        self.archive.unlink()
        self.archive.mkdir()
        protected = outside / 'protected'
        protected.write_bytes(self.raw)
        for kind in ('symlink', 'fifo', 'directory'):
            if kind == 'symlink':
                self.target.symlink_to(protected)
            elif kind == 'fifo':
                os.mkfifo(self.target)
            else:
                self.target.mkdir()
            self.assertEqual(self.status(), 'unknown')
            with self.assertRaises(OSError):
                self.save()
            with self.assertRaises(OSError):
                read_local_file(self.target)
            self.target.rmdir() if kind == 'directory' else self.target.unlink()
        self.assertEqual(protected.read_bytes(), self.raw)
        self.archive.rmdir()
        self.html.rmdir()
        self.html.symlink_to(outside, target_is_directory=True)
        self.assertEqual(self.status(), 'unknown')
        with self.assertRaises(OSError):
            self.save()
        self.assertEqual(list(outside.iterdir()), [protected])

    def test_archive_publication_failure_and_concurrent_reuse(self):
        from concurrent.futures import ThreadPoolExecutor
        from unittest.mock import patch
        with patch('jdl.source_archive.os.link', side_effect=OSError('fixture publication failure')):
            with self.assertRaises(OSError):
                self.save()
        self.assertFalse(self.target.exists())
        self.assertEqual(list(self.archive.iterdir()), [])
        with ThreadPoolExecutor(max_workers=4) as pool:
            outcomes = list(pool.map(lambda _: self.save(), range(8)))
        self.assertEqual(outcomes.count('created'), 1)
        self.assertEqual(outcomes.count('reused'), 7)
        self.assertEqual(list(self.archive.iterdir()), [self.target])
        self.assertEqual(self.target.read_bytes(), self.raw)


class Stage10SourceArchiveWebTests(unittest.TestCase):
    def setUp(self):
        from importlib.util import find_spec
        if find_spec('flask') is None:
            self.skipTest('Flask unavailable in this verification environment')
        import tempfile
        from dataclasses import replace
        from pathlib import Path
        from jdl.paths import resolve_paths
        from jdl.storage import initialize_database
        from jdl.web import create_app
        from jdl.web.library_paths import prepare_library
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.paths = replace(resolve_paths(library_root=root/'library'), config_root=root/'config',
                             cache_root=root/'cache', state_root=root/'state', import_root=root/'cache/imports')
        prepare_library(self.paths)
        self.db = self.paths.database_path
        initialize_database(self.db)
        self.app = create_app(paths=self.paths)
        self.app.testing = True
        self.client = self.app.test_client()
        self.base = 'http://127.0.0.1'
        self.raw = (b'<title>Fixture Discography</title>'
                    b'<link rel="canonical" href="https://example.com/fixture/discography/">'
                    b'<div id="discography-data"><h2>Test</h2>'
                    b'<h3><a name="400101">Test session</a></h3>'
                    b'<p>John Doe, piano.</p><p class="date">January 1, 1940</p>'
                    b'<table><tr><td>1. M1</td><td>Tune</td><td>-</td></tr></table></div>')
        self.source = 'jdl:v1:source_document:fixture-discography'
        self.archive = self.paths.html_root/'archive'
        self.csrf = 'fixture-csrf'
        self.client.set_cookie('jdl_language', 'en', domain='127.0.0.1')
        with self.client.session_transaction(base_url=self.base) as session:
            session['csrf'] = self.csrf

    def upload(self, raw=None, *, update=False, filename='Fixture.html'):
        from io import BytesIO
        data = dict(csrf=self.csrf, pages=(BytesIO(self.raw if raw is None else raw), filename))
        return data | (dict(target=self.source) if update else {})

    def preview(self, raw=None, *, update=False, filename='Fixture.html', status=200):
        from bs4 import BeautifulSoup
        response = self.client.post('/sources/import', base_url=self.base, follow_redirects=True,
                                    data=self.upload(raw, update=update, filename=filename))
        self.assertEqual(response.status_code, status, response.get_data(as_text=True))
        if status == 200:
            page = BeautifulSoup(response.data, 'html.parser')
            self.assertFalse(page.select_one('[name=preserve_original]').has_attr('checked'))
            from jdl.web.i18n import translate
            note = page.select_one('#archive-opt-in-note')
            self.assertEqual(note.get_text(strip=True), translate('en','management.archive_opt_in_note'))
            details = page.select_one('.original-preservation details')
            self.assertFalse(details.has_attr('open'))
            self.assertIn(translate('en','management.archive_default_note'), details.get_text(' ',strip=True))
            return page.select_one('[name=token]')['value']

    def register(self, token, *, preserve=True, status=200):
        data = dict(csrf=self.csrf, token=token)
        if preserve:
            data['preserve_original'] = '1'
        response = self.client.post('/sources/register', base_url=self.base, data=data, follow_redirects=True)
        self.assertEqual(response.status_code, status, response.get_data(as_text=True))
        from bs4 import BeautifulSoup
        page = BeautifulSoup(response.data, 'html.parser')
        self.last_registration_page = page
        return page.get_text(' ', strip=True)

    def assert_preserved_path(self, target):
        page = self.last_registration_page
        self.assertEqual(page.select_one('#archive-file-path').get_text(strip=True), str(target.parent))
        self.assertIn(target.name, [code.get_text(strip=True) for code in page.select('.archive-location code')])
        button = page.select_one('#open-archive-folder')
        self.assertEqual(button['data-url'], '/sources/open-archive-folder')
        self.assertEqual(button['data-csrf'], self.csrf)
        self.assertIsNotNone(page.select_one('#copy-archive-path'))

    def test_archive_opt_in_duplicate_and_version_status(self):
        from hashlib import sha256
        from jdl.storage import list_sources, list_snapshots, list_documents
        from jdl.storage.metadata import get_metadata, set_enabled
        from jdl.web.i18n import translate
        manual = self.paths.html_root/'Fixture.html'
        manual.write_bytes(self.raw)
        before = self.db.read_bytes()
        first = self.preview()
        self.assertFalse(self.archive.exists())
        self.assertEqual(self.db.read_bytes(), before)
        body = self.register(first, preserve=False)
        self.assertIn(translate('en','management.archive_result_skipped'), body)
        self.assertIsNone(self.last_registration_page.select_one('#archive-file-path'))
        self.assertIsNone(self.last_registration_page.select_one('#open-archive-folder'))
        self.assertFalse(self.archive.exists())
        self.assertEqual(len(list_sources(self.db)), 1)
        active = list_sources(self.db)[0]['active_common_json_document_id']
        source = self.source
        # Reanalysis with the same original may create a new result or be a duplicate;
        # neither changes the snapshot count or automatically switches the active one.
        body = self.register(self.preview(update=True))
        self.assertIn(translate('en','management.archive_result_created'), body)
        target = self.archive/(sha256(self.raw).hexdigest()+'.html')
        self.assertEqual(target.read_bytes(), self.raw)
        self.assert_preserved_path(target)
        body = self.register(self.preview(update=True))
        self.assertIn(translate('en','management.archive_result_reused'), body)
        self.assert_preserved_path(target)
        self.assertEqual(len(list_snapshots(self.db,source)), 1)
        self.assertEqual(list(self.archive.iterdir()), [target])
        revision = get_metadata(self.db,source)['revision']
        set_enabled(self.db,source,revision,False)
        updated = self.raw.replace(b'Tune', b'Tune II')
        self.register(self.preview(updated,update=True))
        self.assertEqual(len(list_snapshots(self.db,source)), 2)
        self.assertEqual(len(list(self.archive.iterdir())), 2)
        self.assertEqual((self.archive/(sha256(updated).hexdigest()+'.html')).read_bytes(), updated)
        self.assert_preserved_path(self.archive/(sha256(updated).hexdigest()+'.html'))
        self.assertEqual(target.read_bytes(),self.raw)
        self.assertEqual(manual.read_bytes(),self.raw)
        self.assertEqual(list_sources(self.db)[0]['active_common_json_document_id'],active)
        self.assertFalse(get_metadata(self.db,source)['is_enabled'])
        self.assertEqual(sum(bool(row['active']) for row in list_documents(self.db,source)),1)
        response = self.client.get('/sources',base_url=self.base)
        self.assertEqual(response.status_code,200)
        from bs4 import BeautifulSoup
        self.assertEqual(BeautifulSoup(response.data,'html.parser').get_text(' ',strip=True).count(translate('en','management.archive_status_present')),2)
        target.write_bytes(b'wrong size')
        response = self.client.get('/sources',base_url=self.base)
        self.assertIn(translate('en','management.archive_status_unknown'),BeautifulSoup(response.data,'html.parser').get_text(' ',strip=True))
        self.assertEqual(self.client.get('/html/archive/'+target.name,base_url=self.base).status_code,404)

    def test_archive_failed_preservation_blocks_db(self):
        from hashlib import sha256
        from unittest.mock import patch
        from jdl.web.i18n import translate
        preview = self.preview()
        self.archive.mkdir()
        target = self.archive/(sha256(self.raw).hexdigest()+'.html')
        target.write_bytes(b'conflicting data')
        before = self.db.read_bytes()
        with patch('jdl.web.import_views.import_document') as importer:
            body = self.register(preview,status=409)
            importer.assert_not_called()
        self.assertIn(translate('en','management.archive_failed'),body)
        self.assertIsNone(self.last_registration_page.select_one('#archive-file-path'))
        self.assertEqual(target.read_bytes(),b'conflicting data')
        self.assertEqual(self.db.read_bytes(),before)

    def test_review_leaves_no_files_and_only_its_own_token_registers(self):
        from unittest.mock import patch
        before = self.db.read_bytes()
        old = self.preview()
        # The reviewed data stays in memory, so there is no file that could change before registration.
        self.assertFalse(self.paths.import_root.exists() and list(self.paths.import_root.iterdir()))
        token = self.preview()
        for value in (old, '', token + ' '):
            with self.subTest(token=value), patch('jdl.web.import_views.import_document') as importer:
                self.register(value,status=409)
                importer.assert_not_called()
            self.assertFalse(self.archive.exists())
            self.assertEqual(self.db.read_bytes(),before)
        response = self.client.post('/sources/register',base_url=self.base,
                                    data=dict(csrf=self.csrf,token=token,preserve_original='invalid'))
        self.assertEqual(response.status_code,400)
        self.assertFalse(self.archive.exists())
        self.assertEqual(self.db.read_bytes(),before)

    def test_archive_db_failure_retains_original(self):
        from hashlib import sha256
        from unittest.mock import patch
        from jdl.storage import ImportResult
        from jdl.web.i18n import translate
        before = self.db.read_bytes()
        preview = self.preview()
        with patch('jdl.web.import_views.import_document', return_value=ImportResult('failed_storage','fixture')) as importer:
            body = self.register(preview,status=409)
            importer.assert_called_once()
        self.assertIn(translate('en','management.archive_db_failed_note'),body)
        self.assert_preserved_path(self.archive/(sha256(self.raw).hexdigest()+'.html'))
        self.assertEqual((self.archive/(sha256(self.raw).hexdigest()+'.html')).read_bytes(),self.raw)
        self.assertEqual(self.db.read_bytes(),before)

    def test_html_upload_input_limits(self):
        from io import BytesIO
        from werkzeug.datastructures import MultiDict
        before = self.db.read_bytes()
        self.preview(filename='Fixture.txt',status=400)
        response = self.client.post('/sources/import',base_url=self.base,
                                    data=MultiDict([('csrf',self.csrf),('pages',(BytesIO(self.raw),'a.html')),('pages',(BytesIO(self.raw),'b.html'))]))
        self.assertEqual(response.status_code,400)
        self.app.config['MAX_CONTENT_LENGTH'] = 1024
        response = self.client.post('/sources/import',base_url=self.base,
                                    data=dict(csrf=self.csrf,pages=(BytesIO(b'x'*2048),'a.html')))
        self.assertEqual(response.status_code,413)
        self.assertFalse(self.archive.exists())
        self.assertEqual(self.db.read_bytes(),before)

    def test_folder_open_local_csrf_and_fixed_path(self):
        from unittest.mock import patch
        from subprocess import DEVNULL
        url = '/sources/open-html-folder'
        with patch('jdl.web.management_views.subprocess.Popen') as launch:
            self.assertEqual(self.client.get(url,base_url=self.base).status_code,405)
            self.assertEqual(self.client.post(url,base_url=self.base,data={'csrf':'wrong'}).status_code,400)
            self.assertEqual(self.client.post(url,base_url=self.base,data={'csrf':self.csrf,'path':'/tmp'}).status_code,400)
            self.assertEqual(self.client.post(url,base_url=self.base,data={'csrf':self.csrf},environ_overrides={'REMOTE_ADDR':'192.0.2.1'}).status_code,400)
            launch.assert_not_called()
            launch.return_value.wait.return_value = 0
            response = self.client.post(url,base_url=self.base,data={'csrf':self.csrf})
            self.assertEqual(response.status_code,200)
            launch.assert_called_once_with(['/usr/bin/xdg-open',str(self.paths.html_root)],stdin=DEVNULL,stdout=DEVNULL,stderr=DEVNULL,start_new_session=True)
            launch.reset_mock()
            launch.return_value.wait.return_value = 1
            self.assertEqual(self.client.post(url,base_url=self.base,data={'csrf':self.csrf}).status_code,409)
            launch.reset_mock()
            archive_url = '/sources/open-archive-folder'
            self.assertEqual(self.client.get(archive_url,base_url=self.base).status_code,405)
            for data in ({'csrf':'wrong'}, {'csrf':self.csrf,'path':'/tmp'}):
                self.assertEqual(self.client.post(archive_url,base_url=self.base,data=data).status_code,400)
            self.assertEqual(self.client.post(archive_url,base_url=self.base,data={'csrf':self.csrf},environ_overrides={'REMOTE_ADDR':'192.0.2.1'}).status_code,400)
            self.assertEqual(self.client.post(archive_url+'?path=/tmp',base_url=self.base,data={'csrf':self.csrf}).status_code,400)
            self.assertEqual(self.client.post(archive_url,base_url=self.base,data={'csrf':self.csrf}).status_code,409)
            launch.assert_not_called()
            self.archive.mkdir()
            launch.return_value.wait.return_value = 0
            self.assertEqual(self.client.post(archive_url,base_url=self.base,data={'csrf':self.csrf}).status_code,200)
            launch.assert_called_once_with(['/usr/bin/xdg-open',str(self.archive)],stdin=DEVNULL,stdout=DEVNULL,stderr=DEVNULL,start_new_session=True)
            launch.reset_mock()
            self.archive.rmdir()
            self.archive.symlink_to(self.paths.library_root,target_is_directory=True)
            self.assertEqual(self.client.post(archive_url,base_url=self.base,data={'csrf':self.csrf}).status_code,409)
            launch.assert_not_called()
            self.archive.unlink()
            self.paths.html_root.rmdir()
            self.paths.html_root.symlink_to(self.paths.library_root,target_is_directory=True)
            self.assertEqual(self.client.post(url,base_url=self.base,data={'csrf':self.csrf}).status_code,409)
            launch.assert_not_called()

    def _progress_preview(self, key, *, raw=None, update=False):
        return self.client.post('/sources/import', base_url=self.base,
            headers={'X-JDL-Progress-ID': key}, data=self.upload(raw, update=update))

    def _progress_page(self, response):
        """The page the browser opens after a tracked operation."""
        return self.client.get(response.json['result_url'],base_url=self.base,follow_redirects=True)

    def _progress_state(self, key, client=None):
        return (client or self.client).get('/sources/progress/'+key, base_url=self.base)

    def test_progress_analysis_registration_and_read_only_results(self):
        from bs4 import BeautifulSoup
        from jdl.storage import list_sources, list_documents
        a, r = '1'*32, '2'*32
        before = self.db.read_bytes()
        response = self._progress_preview(a)
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        self.assertEqual(response.json, {'accepted':True,'result_url':'/sources/progress/'+a+'/result'})
        state = self._progress_state(a).json
        self.assertEqual(state['state'], 'completed')
        self.assertEqual(state['stages'], {f'AP-{n:02d}':'done' for n in range(1,7)} | {'AP-07':'skipped'})
        self.assertTrue(state['result_available'])
        page = self._progress_page(response)
        self.assertEqual(page.status_code, 200)
        preview = BeautifulSoup(page.data,'html.parser').select_one('[name=token]')['value']
        self.assertEqual(self.db.read_bytes(), before)
        response = self.client.post('/sources/register',base_url=self.base,
            headers={'X-JDL-Progress-ID':r},data={'csrf':self.csrf,'token':preview})
        self.assertEqual(response.status_code,200,response.get_data(as_text=True))
        state = self._progress_state(r).json
        self.assertEqual(state['state'],'completed')
        self.assertEqual(state['stages'],{'RP-01':'done','RP-02':'skipped','RP-03':'done','RP-04':'done','RP-05':'skipped'})
        self.assertFalse(self.archive.exists())
        self.assertEqual(list(self.paths.import_root.iterdir()),[])
        db_after = self.db.read_bytes()
        for _ in range(2):
            self.assertEqual(self._progress_page(response).status_code,200)
        self.assertEqual(self.db.read_bytes(),db_after)
        self.assertEqual(len(list_sources(self.db)),1)
        self.assertEqual(len(list_documents(self.db,self.source)),1)
        consumed = self.client.get('/sources/progress/'+a+'/result',base_url=self.base,follow_redirects=True)
        self.assertEqual(BeautifulSoup(consumed.data,'html.parser').select('[name=token]'),[])
        again = self.client.post('/sources/register',base_url=self.base,headers={'X-JDL-Progress-ID':'3'*32},data={'csrf':self.csrf,'token':preview,'preserve_original':'1'})
        self.assertEqual(again.status_code,409)
        self.assertFalse(self.archive.exists())
        self.assertEqual(self.db.read_bytes(),db_after)

    def test_progress_registration_preserve_duplicate_and_failure(self):
        from bs4 import BeautifulSoup
        from unittest.mock import patch
        from jdl.storage import ImportResult
        def register(akey,rkey,update=False):
            response=self._progress_preview(akey,update=update)
            self.assertEqual(response.status_code,200)
            page=self._progress_page(response)
            preview=BeautifulSoup(page.data,'html.parser').select_one('[name=token]')['value']
            return self.client.post('/sources/register',base_url=self.base,headers={'X-JDL-Progress-ID':rkey},data={'csrf':self.csrf,'token':preview,'preserve_original':'1'})
        first=register('4'*32,'5'*32)
        self.assertEqual(first.status_code,200)
        self.assertEqual(self._progress_state('5'*32).json['stages'],{f'RP-{n:02d}':'done' for n in range(1,5)} | {'RP-05':'skipped'})
        archived=list(self.archive.glob('*.html'))
        self.assertEqual(len(archived),1)
        self.assertEqual(archived[0].read_bytes(),self.raw)
        before=self.db.read_bytes()
        duplicate=register('6'*32,'7'*32,update=True)
        self.assertEqual(duplicate.status_code,200)
        self.assertEqual(self._progress_state('7'*32).json['state'],'completed')
        self.assertEqual(self.db.read_bytes(),before)
        with patch('jdl.web.import_views.import_document',return_value=ImportResult('failed_storage','fixture')):
            failed=register('8'*32,'9'*32,update=True)
        self.assertEqual(failed.status_code,409)
        state=self._progress_state('9'*32).json
        self.assertEqual(state['state'],'failed')
        self.assertEqual(state['stages']['RP-02'],'done')
        page=self.client.get(failed.json['result_url'],base_url=self.base)
        self.assertEqual(page.status_code,409)
        self.assertIsNotNone(BeautifulSoup(page.data,'html.parser').select_one('#archive-file-path'))
        self.assertEqual(archived[0].read_bytes(),self.raw)
        self.assertEqual(self.db.read_bytes(),before)

    def test_progress_owner_csrf_and_replay(self):
        key='a'*32
        self.assertEqual(self._progress_preview(key).status_code,200)
        self.assertEqual(self._progress_preview(key).json,{'accepted':False,'reason':'duplicate'})
        other=self.app.test_client()
        with other.session_transaction(base_url=self.base) as sess:
            sess['csrf']='other-owner'
        self.assertEqual(self._progress_state(key,other).status_code,404)
        self.assertEqual(other.get('/sources/progress/'+key+'/result',base_url=self.base).status_code,404)
        self.assertEqual(self.client.get('/sources/progress/'+key,base_url=self.base,environ_overrides={'REMOTE_ADDR':'192.0.2.1'}).status_code,400)
        self.assertEqual(self.client.post('/sources/progress/'+key,base_url=self.base).status_code,405)
        self.assertEqual(self._progress_preview('not-an-id').status_code,400)
        bad=self.client.post('/sources/register',base_url=self.base,headers={'X-JDL-Progress-ID':'b'*32},data={'csrf':'bad'})
        self.assertEqual(bad.status_code,400)
        self.assertFalse(bad.json['accepted'])
        self.assertEqual(self._progress_state('b'*32).status_code,404)

    def test_progress_concurrent_poll_and_legacy_gate(self):
        import threading
        from io import BytesIO
        from unittest.mock import patch
        from common_json.generation import generate_document
        entered, release=threading.Event(),threading.Event()
        responses, errors=[],[]
        other=self.app.test_client()
        with other.session_transaction(base_url=self.base) as sess:
            sess['csrf']=self.csrf
        key='c'*32
        def pause(*args, **kwargs):
            kwargs['progress']('AP-02')
            entered.set()
            if not release.wait(15):
                raise RuntimeError('Test synchronization timed out')
            return generate_document(*args,**kwargs)
        def worker():
            try:
                responses.append(self._progress_preview(key))
            except BaseException as exc:
                errors.append(exc)
        with patch('jdl.web.import_views.generate_document',side_effect=pause):
            thread=threading.Thread(target=worker); thread.start()
            try:
                self.assertTrue(entered.wait(10))
                state=self._progress_state(key,other).json
                self.assertEqual(state['state'],'running')
                self.assertEqual(state['stages']['AP-02'],'running')
                self.assertEqual(state['stages']['AP-01'],'done')
                busy=other.post('/sources/import',base_url=self.base,headers={'X-JDL-Progress-ID':'d'*32},data={'csrf':self.csrf})
                self.assertEqual(busy.json,{'accepted':False,'reason':'busy'})
                self.assertEqual(other.post('/sources/register',base_url=self.base,data={'csrf':self.csrf}).status_code,409)
                self.assertEqual(self._progress_state('d'*32,other).status_code,404)
            finally:
                release.set();thread.join(30)
        self.assertFalse(thread.is_alive())
        self.assertFalse(errors,errors)
        self.assertEqual(responses[0].status_code,200)
        self.assertEqual(self._progress_state(key).json['state'],'completed')

    def test_progress_invalidated_preview_and_unknown_exception(self):
        from bs4 import BeautifulSoup
        from unittest.mock import patch
        first=self._progress_preview('e'*32)
        self.assertEqual(first.status_code,200)
        old=BeautifulSoup(self._progress_page(first).data,'html.parser').select_one('[name=token]')['value']
        self.assertEqual(self._progress_preview('f'*32).status_code,200)
        self.assertEqual(self.client.get(first.json['result_url'],base_url=self.base).status_code,409)
        rejected=self.client.post('/sources/register',base_url=self.base,data={'csrf':self.csrf,'token':old})
        self.assertEqual(rejected.status_code,409)
        with patch('jdl.web.import_views.generate_document',side_effect=RuntimeError('fixture')):
            with self.assertRaisesRegex(RuntimeError,'fixture'):
                self._progress_preview('0'*32)
        state=self._progress_state('0'*32).json
        self.assertEqual(state['state'],'unknown')
        self.assertFalse(state['result_available'])
        self.assertEqual(self._progress_preview('01'*16).status_code,200)

    def test_progress_failure_and_result_rendering_are_distinct(self):
        from bs4 import BeautifulSoup
        from unittest.mock import patch
        failed=self._progress_preview('02'*16,raw=b'')
        self.assertEqual(failed.status_code,400)
        self.assertEqual(self._progress_state('02'*16).json['state'],'failed')
        self.assertEqual(self.client.get(failed.json['result_url'],base_url=self.base).status_code,400)
        result=self._progress_preview('03'*16)
        preview=BeautifulSoup(self._progress_page(result).data,'html.parser').select_one('[name=token]')['value']
        registered=self.client.post('/sources/register',base_url=self.base,headers={'X-JDL-Progress-ID':'04'*16},data={'csrf':self.csrf,'token':preview})
        self.assertEqual(registered.status_code,200)
        after=self.db.read_bytes()
        with patch('jdl.web.import_views.render_template',side_effect=RuntimeError('render failure')):
            with self.assertRaisesRegex(RuntimeError,'render failure'):
                self._progress_page(registered)
        self.assertEqual(self._progress_state('04'*16).json['state'],'completed')
        self.assertEqual(self._progress_page(registered).status_code,200)
        self.assertEqual(self.db.read_bytes(),after)

    def test_progress_preservation_failure_and_language(self):
        from bs4 import BeautifulSoup
        from unittest.mock import patch
        from jdl.web.i18n import translate
        result=self._progress_preview('05'*16)
        preview=BeautifulSoup(self._progress_page(result).data,'html.parser').select_one('[name=token]')['value']
        before=self.db.read_bytes()
        with patch('jdl.web.import_views.preserve_original',side_effect=OSError('fixture')), patch('jdl.web.import_views.import_document') as importer:
            failed=self.client.post('/sources/register',base_url=self.base,headers={'X-JDL-Progress-ID':'06'*16},data={'csrf':self.csrf,'token':preview,'preserve_original':'1'})
            importer.assert_not_called()
        self.assertEqual(failed.status_code,409)
        self.assertEqual(self._progress_state('06'*16).json['stages'],{'RP-01':'done','RP-02':'failed','RP-03':'pending','RP-04':'pending','RP-05':'pending'})
        for lang in ('ja','en'):
            self.client.set_cookie('jdl_language',lang,domain='127.0.0.1')
            page=self.client.get(failed.json['result_url'],base_url=self.base)
            self.assertIn(translate(lang,'management.archive_failed'),page.get_data(as_text=True))
        self.assertEqual(self.db.read_bytes(),before)


class Stage10ProgressStateTests(unittest.TestCase):
    def test_bounded_state_and_transitions(self):
        # Load the pure state module without importing the optional Web stack.
        import runpy
        from pathlib import Path
        Progress=runpy.run_path(str(Path(__file__).resolve().parents[1]/'jdl/web/progress.py'))['Progress']
        now=[0.0]
        registry=Progress(clock=lambda:now[0],ttl=900,limit=16)
        key='1'*32
        self.assertIsNone(registry.begin(key,'owner','analysis',tracked=True))
        registry.stage(key,'AP-03')  # out of order: do not invent completed stages
        self.assertEqual(registry.snapshot(key,'owner')['stages']['AP-03'],'pending')
        registry.stage(key,'AP-01')
        now[0]=2000
        self.assertEqual(registry.snapshot(key,'owner')['state'],'running')
        self.assertIsNone(registry.snapshot(key,'other'))
        self.assertEqual(registry.begin('2'*32,'owner','registration',tracked=False),'busy')
        self.assertEqual(registry.begin(key,'owner','analysis',tracked=True),'duplicate')
        registry.finish(key,'unknown')
        self.assertEqual(registry.snapshot(key,'owner')['stages']['AP-01'],'unknown')
        now[0]+=900
        self.assertIsNone(registry.snapshot(key,'owner'))
        for n in range(17):
            k=f'{n+100:032x}'
            now[0]+=1
            self.assertIsNone(registry.begin(k,'owner','registration',tracked=True))
            registry.stage(k,'RP-01');registry.stage(k,'RP-02',skip=True)
            registry.finish(k,'failed')
        self.assertEqual(len(registry.entries),16)
        self.assertIsNone(registry.snapshot(f'{100:032x}','owner'))

    def test_generation_callback_preserves_document(self):
        from pathlib import Path
        from common_json.generation import generate_document
        from common_json.source_config import SourceConfig
        from common_json.serialization import canonical
        raw=(b'<title>Fixture Discography</title><div id="discography-data"><h2>Test</h2>'
             b'<h3><a name="400101">Test session</a></h3><p>John Doe, piano.</p>'
             b'<p class="date">January 1, 1940</p><table><tr><td>1. M1</td><td>Tune</td><td>-</td></tr></table></div>')
        cfg=SourceConfig('fixture','fixture','Fixture Discography','fixture','Fixture','artist',Path('Fixture.html'),'https://example.com/fixture')
        steps=[]
        without=generate_document(raw,cfg,standard_only=True)
        with_progress=generate_document(raw,cfg,standard_only=True,progress=steps.append)
        self.assertEqual(steps,['AP-02','AP-03','AP-04','AP-05'])
        self.assertEqual(canonical(without),canonical(with_progress))


class Stage102LifecycleTests(unittest.TestCase):
    def setUp(self):
        import runpy
        from pathlib import Path
        cls = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'jdl/web/lifecycle.py'))['RequestLifecycle']
        self.gate = cls()
        self.status = []

    def start(self, status, headers):
        self.status.append(status)

    def test_busy_then_exclusive_exit_and_rejection(self):
        def normal(env, start):
            start('200 OK', [])
            yield b'first'
            yield b'last'
        pending = self.gate.wrap(normal)({}, self.start)
        self.assertEqual(next(pending), b'first')
        def quit_view(env, start):
            accepted = self.gate.request_exit()
            start('200 OK' if accepted else '409 Conflict', [])
            return [b'quit' if accepted else b'busy']
        quit_request = self.gate.wrap(quit_view)
        self.assertEqual(list(quit_request({}, self.start)), [b'busy'])
        self.assertFalse(self.gate.drained)
        pending.close()
        accepted = quit_request({}, self.start)
        self.assertEqual(next(accepted), b'quit')
        self.assertFalse(self.gate.drained)
        self.assertIn(b'shutting down', b''.join(self.gate.wrap(normal)({}, self.start)))
        self.assertEqual(self.status[-1], '503 Service Unavailable')
        accepted.close()
        self.assertTrue(self.gate.drained)

    def test_drain_waits_for_cleanup_and_rejects_new_work(self):
        from threading import Event, Thread
        entered, resume, cleaned = Event(), Event(), Event()
        failures = []
        def app(env, start):
            try:
                entered.set()
                if not resume.wait(5):
                    raise RuntimeError('test timed out')
                start('200 OK', [])
                yield b'complete'
            finally:
                cleaned.set()
        def consume():
            try:
                self.assertEqual(list(self.gate.wrap(app)({}, self.start)), [b'complete'])
            except BaseException as exc:
                failures.append(exc)
        thread = Thread(target=consume)
        thread.start()
        try:
            self.assertTrue(entered.wait(5))
            self.gate.drain()
            self.assertFalse(self.gate.drained)
            self.assertIn(b'shutting down', b''.join(self.gate.wrap(app)({}, self.start)))
            self.assertFalse(cleaned.is_set())
        finally:
            resume.set()
            thread.join(6)
        self.assertFalse(thread.is_alive())
        self.assertEqual(failures, [])
        self.assertTrue(cleaned.is_set())
        self.assertTrue(self.gate.drained)

    def test_application_exception_and_iterable_close(self):
        def broken(env, start):
            raise RuntimeError('fixture')
        with self.assertRaisesRegex(RuntimeError, 'fixture'):
            list(self.gate.wrap(broken)({}, self.start))
        closed = []
        def response(env, start):
            try:
                start('200 OK', [])
                yield b'first'
                yield b'last'
            finally:
                closed.append(True)
        it = self.gate.wrap(response)({}, self.start)
        next(it)
        it.close()
        self.assertEqual(closed, [True])
        self.gate.drain()
        self.assertTrue(self.gate.drained)

    def test_shutdown_web_security_and_confirmation(self):
        from importlib.util import find_spec
        if find_spec('flask') is None:
            self.skipTest('Flask unavailable in this verification environment')
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from jdl.web import create_app
        from jdl.web.lifecycle import RequestLifecycle
        from jdl.storage import initialize_database
        from bs4 import BeautifulSoup
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'fixture.sqlite3'
            initialize_database(path)
            before = path.read_bytes()
            gate = RequestLifecycle()
            app = create_app(db_path=path, lifecycle=gate)
            app.testing = True
            client = app.test_client()
            base = 'http://127.0.0.1'
            client.set_cookie('jdl_language', 'ja', domain='127.0.0.1')
            with client.get('/shutdown', base_url=base, buffered=True) as page:
                self.assertIn('<link rel="icon" type="image/svg+xml" href="/static/icon.svg">', page.get_data(as_text=True))
                self.assertEqual(page.status_code, 200)
                token = BeautifulSoup(page.data, 'html.parser').select_one('[name=csrf]')['value']
                self.assertIn('JDLを終了', page.get_data(as_text=True))
            self.assertFalse(gate.drained)
            with client.post('/shutdown', base_url=base, data={'csrf':'bad'}, buffered=True) as page:
                self.assertEqual(page.status_code, 400)
            with client.post('/shutdown', base_url=base, data={'csrf':token,'extra':'1'}, buffered=True) as page:
                self.assertEqual(page.status_code, 400)
            with client.post('/shutdown', base_url=base, data={'csrf':token}, buffered=True, environ_overrides={'REMOTE_ADDR':'192.0.2.1'}) as page:
                self.assertEqual(page.status_code, 400)
            with client.post('/shutdown', base_url='http://example.com', data={'csrf':token}, buffered=True) as page:
                self.assertEqual(page.status_code, 400)
            self.assertFalse(gate.drained)
            with client.get('/', base_url=base, buffered=True) as page:
                self.assertEqual(page.status_code, 200)
                self.assertIn('/shutdown', page.get_data(as_text=True))
            with client.post('/shutdown', base_url=base, data={'csrf':token}, buffered=True) as page:
                self.assertEqual(page.status_code, 200)
                self.assertIn('JDLの終了処理を開始しました。', page.get_data(as_text=True))
                self.assertIn('JDLを開いているすべてのタブを閉じて構いません。再び利用するときは、JDLを起動してください。', page.get_data(as_text=True))
            self.assertTrue(gate.drained)
            with client.get('/', base_url=base, buffered=True) as page:
                self.assertEqual(page.status_code, 503)
            self.assertEqual(path.read_bytes(), before)

    def test_real_server_exit_and_signal_drain(self):
        from importlib.util import find_spec
        if find_spec('flask') is None:
            self.skipTest('Flask unavailable in this verification environment')
        import fcntl
        import http.cookiejar
        import os
        import socket
        import subprocess
        import sys
        import tempfile
        import time
        import urllib.error
        import urllib.parse
        import urllib.request
        from pathlib import Path
        from threading import Thread
        from bs4 import BeautifulSoup
        from jdl.storage import initialize_database
        root = Path(__file__).resolve().parents[1]
        # Use the real HTTP server and a separate synthetic library. The child
        # owns an independent flock until all admitted request handlers finish.
        child_code = '''
import fcntl, sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from jdl.web import create_app
from jdl.web.lifecycle import RequestLifecycle, serve_local
work = Path(sys.argv[2])
gate = RequestLifecycle()
app = create_app(db_path=work/'fixture.sqlite3', lifecycle=gate)
@app.post('/fixture/slow')
def slow():
    (work/'entered').touch()
    limit = time.monotonic() + 15
    while not (work/'release').exists():
        if time.monotonic() >= limit:
            raise RuntimeError('fixture timed out')
        time.sleep(.02)
    (work/'completed').write_text('complete')
    return 'complete'
with (work/'lock').open('rb') as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    serve_local(app, int(sys.argv[3]), gate)
'''
        for stop_mode in ('ui', 'signal'):
            with self.subTest(stop_mode=stop_mode), tempfile.TemporaryDirectory() as directory:
                work = Path(directory)
                (work/'lock').touch()
                initialize_database(work/'fixture.sqlite3')
                before = (work/'fixture.sqlite3').read_bytes()
                with socket.socket() as probe:
                    probe.bind(('127.0.0.1', 0))
                    port = probe.getsockname()[1]
                base = f'http://127.0.0.1:{port}'
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}),
                            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
                def request(path, data=None):
                    try:
                        with opener.open(base+path, data=data, timeout=8) as resp:
                            return resp.status, resp.read()
                    except urllib.error.HTTPError as exc:
                        with exc:
                            return exc.code, exc.read()
                with (work/'server.log').open('w+b') as log:
                    child = subprocess.Popen([sys.executable, '-I', '-B', '-u', '-c', child_code,
                                             str(root), str(work), str(port)],
                                             cwd=root, stdout=log, stderr=subprocess.STDOUT)
                    pending = None
                    outcomes = []
                    try:
                        deadline = time.monotonic()+10
                        while True:
                            if child.poll() is not None or time.monotonic() >= deadline:
                                log.seek(0)
                                self.fail('server did not start: '+log.read().decode(errors='replace'))
                            try:
                                status, body = request('/shutdown')
                                if status == 200:
                                    break
                            except OSError:
                                time.sleep(.05)
                        token = BeautifulSoup(body, 'html.parser').select_one('[name=csrf]')['value']
                        payload = urllib.parse.urlencode({'csrf':token}).encode()
                        def slow_request():
                            try:
                                outcomes.append(request('/fixture/slow', b''))
                            except BaseException as exc:
                                outcomes.append(exc)
                        pending = Thread(target=slow_request)
                        pending.start()
                        deadline = time.monotonic()+5
                        while not (work/'entered').exists() and time.monotonic()<deadline:
                            time.sleep(.02)
                        self.assertTrue((work/'entered').exists())
                        self.assertEqual(request('/shutdown', payload)[0], 409)
                        with (work/'lock').open('rb') as lock:
                            with self.assertRaises(BlockingIOError):
                                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        if stop_mode == 'signal':
                            child.terminate()
                            deadline = time.monotonic()+5
                            while time.monotonic()<deadline:
                                if request('/')[0] == 503:
                                    break
                                time.sleep(.05)
                            else:
                                self.fail('new request was not rejected after SIGTERM')
                            self.assertIsNone(child.poll())
                            self.assertFalse((work/'completed').exists())
                        (work/'release').touch()
                        pending.join(10)
                        self.assertFalse(pending.is_alive())
                        self.assertEqual(outcomes, [(200, b'complete')])
                        if stop_mode == 'ui':
                            # No other operation remains; wait for any final
                            # response cleanup before retrying a busy exit.
                            deadline = time.monotonic()+5
                            while True:
                                status, body = request('/shutdown', payload)
                                if status == 200:
                                    break
                                self.assertEqual(status, 409)
                                if time.monotonic() >= deadline:
                                    self.fail('exit remained busy')
                                time.sleep(.05)
                            self.assertIn(b'JDL is shutting down.', body)
                            self.assertIn(b'You can close all JDL tabs. To use JDL again, launch it.', body)
                        self.assertEqual(child.wait(timeout=10), 0)
                        self.assertEqual((work/'completed').read_text(), 'complete')
                        self.assertEqual((work/'fixture.sqlite3').read_bytes(), before)
                        with (work/'lock').open('rb') as lock:
                            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        with socket.socket() as probe:
                            probe.settimeout(.5)
                            self.assertNotEqual(probe.connect_ex(('127.0.0.1',port)),0)
                    finally:
                        (work/'release').touch(exist_ok=True)
                        if pending is not None:
                            pending.join(10)
                        if child.poll() is None:
                            child.terminate()
                            try:
                                child.wait(timeout=10)
                            except subprocess.TimeoutExpired:
                                # Test fixture only; never signal an installed JDL.
                                child.kill()
                                child.wait(timeout=5)
