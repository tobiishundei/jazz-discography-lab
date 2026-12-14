"""Common JSON relationships tests."""
import unittest
from common_json.references import SnapshotScope, CoordinateIndex, ReferenceError
import copy
from common_json.domains.personnel import reconstruct as reconstruct_personnel
from common_json.validation.identifiers import validate_identifiers
from common_json.validation.references import validate_references
from common_json.identifiers import identifier
from common_json.serialization import check
from common_json.errors import CommonJSONError
from common_json.transform import transform_release_special
from common_json.domains.release import special, catalog
from common_json.transform import transform_release_links
from common_json.domains.release import links, candidates, catalog, special
from common_json.domains.derived import integrated, reverse_index
from common_json.transform import transform_reverse_index
from common_json.domains.derived import integrated, reverse_index, review
from common_json.domains.release import links
from common_json.transform import transform_review
from common_json_fixtures import PersonnelFixture, ReleaseSpecialFixture, ReleaseLinksFixture, ReverseIndexFixture, ReviewFixture

def fixture():
    d = {k: [] for k in ('sources', 'source_snapshots', 'sessions', 'metadata_blocks', 'recording_tables', 'recordings')}
    scopes = [SnapshotScope('doc', h * 64) for h in ('a', 'b')]
    d['sources'].append(dict(source_document_id='jdl:v1:source_document:doc', source_document_key='doc'))
    for s in scopes:
        i = s.id
        si, bi, ti, ri = i('session','001'), i('metadata_block','001',1), i('recording_table','001',1,1), i('recording','001',1,1,1)
        d['source_snapshots'].append(dict(source_snapshot_id=s.snapshot_id, source_document_id='jdl:v1:source_document:doc', content_sha256=s.content_sha256))
        d['sessions'].append(dict(session_id=si, source_snapshot_id=s.snapshot_id, source_session_id='001'))
        d['metadata_blocks'].append(dict(metadata_block_id=bi, session_id=si, block_number=1, block_type='recordings'))
        d['recording_tables'].append(dict(recording_table_id=ti, metadata_block_id=bi, session_id=si, block_number=1, table_number=1))
        d['recordings'].append(dict(recording_id=ri, recording_table_id=ti, session_id=si, row_number=1))
    return d, scopes

class ReferenceTests(unittest.TestCase):
    def setUp(self):
        self.d, self.scopes = fixture()
        self.c = CoordinateIndex(self.d, self.scopes[0])

    def test_roundtrip(self):
        for method, coords in [('session',('001',)), ('block',('001',1)), ('table',('001',1,1)), ('recording',('001',1,1,1))]:
            key = getattr(self.c, method)(*coords)
            self.assertEqual(self.c.coordinates(key), coords)

    def test_scope(self):
        other = CoordinateIndex(self.d, self.scopes[1])
        self.assertNotEqual(other.session('001'), self.c.session('001'))
        with self.assertRaises(ReferenceError): self.c.resolve(other.session('001'))

    def test_duplicate(self):
        self.d['sessions'].append(self.d['sessions'][0])
        with self.assertRaises(ReferenceError): CoordinateIndex(self.d, self.scopes[0])

    def test_missing(self):
        with self.assertRaises(ReferenceError): self.c.block('001',2)

    def test_parent(self):
        self.d['recordings'][0]['recording_table_id'] = self.d['recording_tables'][1]['recording_table_id']
        with self.assertRaises(ReferenceError): CoordinateIndex(self.d,self.scopes[0]).recording('001',1,1,1)

    def test_coordinate_type(self):
        self.d['metadata_blocks'][0]['block_number'] = True
        with self.assertRaises(ReferenceError): CoordinateIndex(self.d,self.scopes[0]).block('001',1)

    def test_target(self):
        self.assertEqual(self.c.target(None,None),(None,None))
        self.assertEqual(self.c.target('001',1),(self.c.session('001'),self.c.block('001',1)))
        with self.assertRaises(ReferenceError): self.c.target('001',None)

    def test_isolation(self):
        key = self.c.session('001')
        self.c.resolve(key)['source_session_id'] = 'changed'
        self.d['sessions'][0]['source_session_id'] = 'changed'
        self.assertEqual(self.c.resolve(key)['source_session_id'],'001')

class ReferenceImpactTests(unittest.TestCase):
    def setUp(self):
        self.fixture = PersonnelFixture()
        self.fixture.setUp()
        self.data = self.fixture.data
        s = self.data['sessions'][0]['source_id']
        self.data['personnel_conditions'] = [dict(source_id=s, block_number=1, segment_number=1, condition_number=1, text_raw='1 only', personnel_status='unclassified', context_review_required=True, role=None, number_spec_raw='1', numbers=[1])]
        self.data['personnel_links'] = [dict(source_id=s, section='s', session_title='t', recording_block_number=1, table_number=1, date_block_number=None, personnel_block_number=1, personnel_block_type='personnel_reference', personnel_text_raw='see above', target_source_id=s, target_block_number=1, target_text_raw='example', reference_type='personnel_reference', reference_status='candidate', candidate_count=1, review_reasons=[], link_status='reference_candidate')]
        self.data['reference_impacts'] = [dict(condition_source_id=s, condition_block_number=1, segment_number=1, condition_number=1, source_id=s, recording_block_number=1, table_number=1, text_raw='1 only', role=None, number_spec_raw='1', numbers=[1], reference_status='candidate', status='review_required', review_reasons=['synthetic'])]
    def test_roundtrip(self):
        out = self.fixture.convert()
        check(reconstruct_personnel(out,self.fixture.scope),self.data,'impact roundtrip')
        validate_identifiers(out)
        validate_references(out)
        r=out['reference_impacts'][0]
        self.assertEqual(r['reference_impact_id'],identifier('reference_impact',r['personnel_condition_id'],r['personnel_link_id']))
        self.assertEqual(r['status'],'review_required')
        self.assertEqual(out['personnel_condition_links'],[])
    def test_missing_condition(self):
        self.data['reference_impacts'][0]['condition_number']=2
        with self.assertRaises(CommonJSONError): self.fixture.convert()
    def test_duplicate(self):
        self.data['reference_impacts'] *= 2
        with self.assertRaises(CommonJSONError): self.fixture.convert()
    def test_dangling(self):
        out=self.fixture.convert()
        out['personnel_conditions'].clear()
        with self.assertRaises(CommonJSONError): validate_references(out)
    def test_nonmutation(self):
        before=copy.deepcopy(self.data)
        out=self.fixture.convert()
        saved=copy.deepcopy(out)
        validate_identifiers(out); validate_references(out)
        check(out,saved,'audit input'); check(self.data,before,'source input')

class SpecialTests(ReleaseSpecialFixture, unittest.TestCase):
    def test_roundtrip(self):
        out = self.convert()
        check(self.data, special.reconstruct(out, self.scope), 'roundtrip')
        check(out, self.convert(), 'determinism')
        check(out['recording_release_references'][1]['catalog_entries'], [], 'no fictional catalog')
    def test_conflict(self):
        self.data[special.SPECIAL]['recording'][0]['reference_raw'] = 'wrong'
        with self.assertRaises(CommonJSONError): self.convert()
    def test_missing(self):
        self.data[special.SPECIAL]['release'].clear()
        with self.assertRaises(CommonJSONError): self.convert()
    def test_duplicate(self):
        self.data[special.SPECIAL]['recording'] *= 2
        with self.assertRaises(CommonJSONError): self.convert()
    def test_nonmutation(self):
        before = copy.deepcopy([self.data, self.results])
        out = self.convert()
        restored = special.reconstruct(out, self.scope)
        restored[special.SPECIAL]['release'][0]['part_raw'] = 'changed'
        check(before, [self.data, self.results], 'input')
        check(self.data, special.reconstruct(out, self.scope), 'output independence')

class LinkTests(ReleaseLinksFixture, unittest.TestCase):
    def test_roundtrip(self):
        out=self.convert(); check(self.data,links.reconstruct(out,self.scope),'roundtrip'); check(out,self.convert(),'determinism')
    def test_missing(self):
        self.data[links.NUMBERED].clear()
        with self.assertRaises(CommonJSONError): self.convert()
    def test_count(self):
        self.data[links.NUMBERED][0]['link_candidate_count']=2
        with self.assertRaises(CommonJSONError): self.convert()
    def test_target(self):
        self.data[candidates.DATASET][0]['exact_candidates'][0]['number_index']=999
        with self.assertRaises(CommonJSONError): self.convert()
    def test_adopted(self):
        self.data[links.NUMBERED][0]['link_candidates']=[]; self.data[links.NUMBERED][0]['link_candidate_count']=0
        with self.assertRaises(CommonJSONError): self.convert()
    def test_nonmutation(self):
        before=copy.deepcopy([self.data,self.results]); out=self.convert(); restored=links.reconstruct(out,self.scope); restored[links.NUMBERED][0]['link_candidates'].clear(); check(before,[self.data,self.results],'input'); check(self.data,links.reconstruct(out,self.scope),'independence')

class ReverseIndexTests(ReverseIndexFixture, unittest.TestCase):
    def test_roundtrip(self):
        out = self.convert(); check(self.data, reverse_index.reconstruct(out,self.scope),'roundtrip'); check(out,self.convert(),'determinism')
    def test_missing(self):
        self.data[reverse_index.DATASET].clear()
        with self.assertRaises(CommonJSONError): self.convert()
    def test_count(self):
        self.data[reverse_index.DATASET][0]['recording_link_count'] += 1
        with self.assertRaises(CommonJSONError): self.convert()
    def test_target(self):
        out = self.convert()
        row = next(x for x in out['recording_release_links'] if x['record_kind']==reverse_index.KIND)
        row[reverse_index.KIND]['target_id'] = 'invalid'
        with self.assertRaises(CommonJSONError): reverse_index.reconstruct(out,self.scope)
    def test_nonmutation(self):
        before=copy.deepcopy([self.data,self.results]); out=self.convert(); restored=reverse_index.reconstruct(out,self.scope); restored[reverse_index.DATASET].clear(); check(before,[self.data,self.results],'input'); check(self.data,reverse_index.reconstruct(out,self.scope),'independence')

class ReviewTests(ReviewFixture, unittest.TestCase):
    def test_roundtrip(self):
        out=self.convert(); check(self.data,review.reconstruct(out,self.scope),'roundtrip'); check(out,self.convert(),'determinism')
    def test_missing_unlinked(self):
        self.assertTrue(self.data[review.UL]); self.data[review.UL].clear()
        with self.assertRaises(CommonJSONError): self.convert()
    def test_false_review(self):
        self.data[review.RL].append(copy.deepcopy(self.data[links.NUMBERED][0]))
        with self.assertRaises(CommonJSONError): self.convert()
    def test_nonmutation(self):
        before=copy.deepcopy([self.data,self.results]); out=self.convert(); restored=review.reconstruct(out,self.scope); restored[review.UL].clear(); check(before,[self.data,self.results],'input'); check(self.data,review.reconstruct(out,self.scope),'independence')
    def test_review_recording_all_links(self):
        row=self.data[links.NUMBERED][0]
        row.update(link_status='review_multiple_exact',review_required=True,source_link_adopted=False,adopted_candidates=[],adopted_candidate_count=0)
        rec=self.data[integrated.DATASET][0]
        fields=dict(release_field_status="present",release_parse_status="parsed",release_parse_reason=None,release_reference_count=2,resolved_reference_count=2,unresolved_reference_count=0)
        rec.update(fields); self.results[0].update(fields)
        for ref in rec['release_references']:
            for i,link in enumerate(ref['release_links']):
                if 'number_index' in link: ref['release_links'][i]=copy.deepcopy(row)
            ref['release_link_summary']=integrated.summarize(ref['release_links'])
        rec['release_link_summary']=integrated.summarize([link for ref in rec['release_references'] for link in ref['release_links']])
        self.data[reverse_index.DATASET]=reverse_index.expected_index(self.data[integrated.DATASET])
        self.data.update(copy.deepcopy(review.selection(self.data)))
        out=self.convert()
        selected=[x for x in out['recording_release_links'] if x['record_kind']==review.KINDS[1]]
        self.assertEqual(len(selected),2)
        check(self.data,review.reconstruct(out,self.scope),'review roundtrip')
        selected[0]['origin']['positions']=[0,99,0]
        with self.assertRaises(CommonJSONError): review.reconstruct(out,self.scope)
