"""Independent synthetic fixtures; each setup creates fresh data."""
import copy, json, unittest
from pathlib import Path
from jsonschema import Draft202012Validator
from common_json.transform import transform_session_recording
from common_json.domains.session_recording import reconstruct as reconstruct_session_recording
from common_json.serialization import check
from common_json.errors import CommonJSONError
import copy
import hashlib
import unittest
from common_json.transform import transform_personnel
from common_json.domains.personnel import reconstruct as reconstruct_personnel, PAIRS
from common_json.references import SnapshotScope
from common_json.transform import transform_release_statements
from common_json.domains.release.statements import reconstruct as reconstruct_release_statements
from common_json.transform import transform_release_catalog
from common_json.domains.release import catalog
from common_json.transform import transform_release_special
from common_json.domains.release import special, catalog
from common_json.transform import transform_release_links
from common_json.domains.release import links, candidates, catalog, special
from common_json.domains.derived import integrated
from common_json.domains.release import links
from common_json.transform import transform_integrated
from common_json.domains.derived import integrated, reverse_index
from common_json.transform import transform_reverse_index
from common_json.domains.derived import integrated, reverse_index, review
from common_json.transform import transform_review

class SessionRecordingFixture:
    def setUp(self):

        c=dict(source_id='001:%日本',section='s',session_title='t')
        b=dict(tag='table',classes=[],text='',html='<table></table>')
        r=dict(row_number=1,session_row_number=1,explicit_number=None,matrix_raw='',title_raw='-',releases_raw='')
        self.data=dict(sessions=[dict(source_id=c['source_id'],section='s',title='t',blocks=[b])],metadata=[dict(**c,block_number=1,block_type='recordings',text_raw='',html_raw=b['html'])],recording_tables=[dict(**c,block_number=1,table_number=1,date_candidate=None,personnel_candidate=None,recordings=[r])],recordings=[dict(**c,block_number=1,table_number=1,row_number=1,matrix_raw='',title_raw='-',releases_raw='')])
    def convert(self): return transform_session_recording(self.data,raw=b'fixture',document_key='fixture',name='Fixture')

class PersonnelFixture:
    def setUp(self):
        fixture = SessionRecordingFixture(); fixture.setUp()
        self.data = fixture.data
        self.data.update({k: [] for k in PAIRS})
        self.scope = SnapshotScope('fixture', hashlib.sha256(b'fixture').hexdigest())
        s = self.data['sessions'][0]['source_id']
        self.data['personnel'] = [dict(source_id=s, block_number=1, segment_number=1, section='s', session_title='t', text_raw='example', names=[], roles=[], reason=None, status='unclassified')]
    def convert(self):
        return transform_personnel(self.data, raw=b'fixture', document_key='fixture', name='Fixture')

class ReleaseStatementsFixture:
    def setUp(self):
        f = PersonnelFixture(); f.setUp()
        self.data, self.scope = f.data, f.scope
        s = self.data['sessions'][0]['source_id']
        line = dict(source_id=s, block_number=1, line_number=1, section='s', session_title='t', body_raw='ABC', html_raw='ABC', italic_texts=[], marker=None, tags=[], text_raw='ABC')
        self.data.update(release_lines=[line], parsed_release_lines=[dict(line, status='parsed')], release_identifiers=[dict(source_id=s, block_number=1, line_number=1, part_number=1, catalog_numbers=[dict(catalog_number_raw='001', region_raw=None, annotations_raw=[])])])
        self.data["parsed_release_lines"][0].update({k: None for k in ("identifier_raw", "prefix_raw", "release_status", "suffix_raw", "title_raw", "title_status", "year", "year_max", "year_min", "year_qualifier", "year_raw", "year_status")}, review_reasons=[])
        self.data["release_identifiers"][0].update({k: [] for k in ("annotation_tokens", "leading_zero_sequences", "matched_labels", "parenthesized_tokens", "region_tokens", "review_reasons", "review_reasons_catalog", "symbols", "unknown_tokens")} | {k: False for k in ("has_comma", "has_digits", "has_letters", "has_slash")} | {k: None for k in ("catalog_parse_reason", "character_shape", "identifier_body_candidate", "label", "label_raw", "remainder_raw")}, catalog_count=1, catalog_status="parsed", identifier_raw="001", identifier_type="catalog", part_raw="001", status="matched")
    def convert(self):
        return transform_release_statements(self.data, raw=b'fixture', document_key='fixture', name='Fixture')

class ReleaseCatalogFixture:
    def setUp(self):
        f=ReleaseStatementsFixture(); f.setUp()
        self.data,self.scope=f.data,f.scope
        self.data['release_identifiers'][0]['label']='Test'
        row=self.data['recordings'][0]
        k={k:row[k] for k in catalog.RKEY[:-1]}; k['reference_number']=1
        number=dict(catalog_number_raw='001',region_raw=None,annotations_raw=[])
        ref=dict(**k,part_raw='001',reference_raw='001',reference_kind='catalog',label='Test',catalog_status='parsed',catalog_numbers=[number],catalog_count=1,catalog_parse_reason=None,release_status='issued')
        self.results=[dict(row,release_references=[ref])]
        self.data[catalog.REC]=[dict(**k,number_index=1,label='Test',reference_label='Test',**number,catalog_status='parsed',reference_raw='001',matrix_raw=row['matrix_raw'],title_raw=row['title_raw'],mixed_labels=False,mixed_catalog=False,slash_identifier_assignment_verified=None)]
        self.data[catalog.REL]=[dict(source_id=k['source_id'],block_number=1,line_number=1,part_number=1,number_index=1,label='Test',**number,catalog_status='parsed',part_raw='001',slash_identifier_assignment_verified=None)]
    def convert(self):
        return transform_release_catalog(self.data,recording_results=self.results,raw=b'fixture',document_key='fixture',name='Fixture')

class ReleaseSpecialFixture:
    def setUp(self):
        f = ReleaseCatalogFixture(); f.setUp()
        self.data, self.scope, self.results = f.data, f.scope, f.results
        ref = copy.deepcopy(self.results[0]['release_references'][0])
        ref.update(reference_number=2, catalog_numbers=[], catalog_count=0,
                   reference_kind='release_status', release_status='unissued',
                   catalog_status='parsed_unissued', reference_raw='Test unissued',
                   part_raw='Test unissued')
        self.results[0]['release_references'].append(ref)
        rel = copy.deepcopy(self.data['release_identifiers'][0])
        rel.update(part_number=2, catalog_numbers=[], catalog_count=0,
                   catalog_status='parsed_numberless', identifier_type='numberless')
        self.data['release_identifiers'].append(rel)
        self.data[special.SPECIAL] = {'recording': [copy.deepcopy(ref)], 'release': [copy.deepcopy(rel)]}
    def convert(self):
        return transform_release_special(self.data, recording_results=self.results,
                                         raw=b'fixture', document_key='fixture', name='Fixture')

class ReleaseLinksFixture:
    def setUp(self):
        f=ReleaseSpecialFixture(); f.setUp()
        self.data,self.scope,self.results=f.data,f.scope,f.results
        target=dict(self.data[catalog.REL][0],same_session=True,region_status='equal',annotation_status='equal')
        row=copy.deepcopy(self.data[catalog.REC][0])
        row.update(match_status='exact_unique',link_confirmed=False,external_identity_verified=False)
        for field in candidates.ARRAYS:
            row[field]=[] if field=='cross_session_candidates' else [copy.deepcopy(target)]
            row[field[:-1]+'_count']=len(row[field])
        self.data[candidates.DATASET]=[row]
        def result(source, status, selected):
            return dict(copy.deepcopy(source),link_rule_version=1,link_status=status,link_reason='Fixture',link_candidates=copy.deepcopy(selected),adopted_candidates=copy.deepcopy(selected),link_candidate_count=len(selected),adopted_candidate_count=len(selected),source_link_adopted=bool(selected),review_required=False,external_identity_verified=False,physical_release_verified=False,recording_assignment_verified=False)
        self.data[links.NUMBERED]=[result(row,'linked_exact',[target])]
        self.data[links.SPECIAL]=[result(self.data[special.SPECIAL]['recording'][0],'release_status_only',[])]
    def convert(self):
        return transform_release_links(self.data,recording_results=self.results,raw=b'fixture',document_key='fixture',name='Fixture')

class IntegratedFixture:
    def setUp(self):
        f=ReleaseLinksFixture(); f.setUp()
        self.data,self.scope,self.results=f.data,f.scope,f.results
        rows=copy.deepcopy(self.results)
        for row in rows:
            all_links=[]
            for ref in row['release_references']:
                selected=[copy.deepcopy(x) for x in self.data[links.NUMBERED]+self.data[links.SPECIAL] if x['reference_number']==ref['reference_number']]
                ref['release_links']=selected
                ref['release_link_summary']=integrated.summarize(selected)
                all_links.extend(selected)
            row['release_integration_version']=1
            row['release_link_summary']=integrated.summarize(all_links)
        self.data[integrated.DATASET]=rows
    def convert(self):
        return transform_integrated(self.data,recording_results=self.results,raw=b'fixture',document_key='fixture',name='Fixture')

class ReverseIndexFixture:
    def setUp(self):
        f = IntegratedFixture(); f.setUp()
        self.data, self.scope, self.results = f.data, f.scope, f.results
        self.data[reverse_index.DATASET] = reverse_index.expected_index(self.data[integrated.DATASET])
    def convert(self):
        return transform_reverse_index(self.data, recording_results=self.results, raw=b'fixture', document_key='fixture', name='Fixture')

class ReviewFixture:
    def setUp(self):
        f=ReverseIndexFixture(); f.setUp()
        self.data,self.scope,self.results=f.data,f.scope,f.results
        self.data.update(copy.deepcopy(review.selection(self.data)))
    def convert(self):
        return transform_review(self.data,recording_results=self.results,raw=b'fixture',document_key='fixture',name='Fixture')
