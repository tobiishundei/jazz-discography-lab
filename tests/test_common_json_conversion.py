"""Common JSON conversion tests."""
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
from common_json.domains.derived import integrated
from common_json.domains.release import links
from common_json.transform import transform_integrated
from common_json_fixtures import SessionRecordingFixture, PersonnelFixture, ReleaseStatementsFixture, ReleaseCatalogFixture, IntegratedFixture

class PrototypeTests(SessionRecordingFixture, unittest.TestCase):
    def test_roundtrip(self):
        o=self.convert(); check(self.data,reconstruct_session_recording(o),'fixture'); check(o,self.convert(),'determinism')
    def test_conflict(self):
        self.data['recordings'][0]['title_raw']='conflict'
        with self.assertRaises(CommonJSONError): check(self.data,reconstruct_session_recording(self.convert()),'conflict')
    def test_duplicate(self):
        self.data['sessions']*=2
        with self.assertRaises(CommonJSONError): self.convert()
    def test_dangling(self):
        o=self.convert(); o['recordings'][0]['recording_table_id']='missing'
        with self.assertRaises(KeyError): reconstruct_session_recording(o)
    def test_nonmutation(self):
        before=copy.deepcopy(self.data)
        out=self.convert()
        restored=reconstruct_session_recording(out)
        restored['sessions'][0]['blocks'][0]['classes'].append('changed')
        check(self.data,before,'input')
        check(out,self.convert(),'output')
    def test_type(self):
        with self.assertRaises(CommonJSONError): check(True,1,'type')

class PersonnelTests(PersonnelFixture, unittest.TestCase):
    def test_roundtrip(self):
        out = self.convert()
        check(self.data, reconstruct_personnel(out, self.scope), 'roundtrip')
        check(out, self.convert(), 'determinism')
    def test_duplicate(self):
        self.data['personnel'] *= 2
        with self.assertRaises(CommonJSONError): self.convert()
    def test_missing_parent(self):
        self.data['personnel'][0]['block_number'] = 2
        with self.assertRaises(CommonJSONError): self.convert()
    def test_context_conflict(self):
        self.data['personnel'][0]['section'] = 'wrong'
        with self.assertRaises(CommonJSONError): self.convert()
    def test_nonmutation(self):
        before = copy.deepcopy(self.data)
        out = self.convert()
        out['personnel_segments'][0]['text_raw'] = 'changed'
        check(before, self.data, 'input')

class ReleaseStatementTests(ReleaseStatementsFixture, unittest.TestCase):
    def test_roundtrip(self):
        out = self.convert(); check(self.data, reconstruct_release_statements(out,self.scope),'roundtrip'); check(out,self.convert(),'determinism')
    def test_conflict(self):
        self.data['parsed_release_lines'][0]['text_raw']='wrong'
        with self.assertRaises(CommonJSONError): self.convert()
    def test_duplicate(self):
        self.data['release_identifiers'] *= 2
        with self.assertRaises(CommonJSONError): self.convert()
    def test_missing_parent(self):
        self.data['release_identifiers'][0]['line_number']=2
        with self.assertRaises(CommonJSONError): self.convert()
    def test_nonmutation(self):
        before=copy.deepcopy(self.data); out=self.convert(); out['release_identifiers'][0]['catalog_numbers'].clear(); check(before,self.data,'input')

class CatalogTests(ReleaseCatalogFixture, unittest.TestCase):
    def test_roundtrip(self):
        out=self.convert(); check(self.data,catalog.reconstruct(out,self.scope),'roundtrip'); check(out,self.convert(),'determinism')
    def test_conflict(self):
        self.data[catalog.REC][0]['catalog_number_raw']='1'
        with self.assertRaises(CommonJSONError): self.convert()
    def test_duplicate(self):
        self.data[catalog.REC]*=2
        with self.assertRaises(CommonJSONError): self.convert()
    def test_missing(self):
        self.data[catalog.REC]=[]
        with self.assertRaises(CommonJSONError): self.convert()
    def test_nonmutation(self):
        before=copy.deepcopy([self.data,self.results]); out=self.convert(); out['recording_release_references'][0]['catalog_numbers'].clear(); check(before,[self.data,self.results],'input')

class IntegratedTests(IntegratedFixture, unittest.TestCase):
    def test_roundtrip(self):
        out=self.convert(); check(self.data,integrated.reconstruct(out,self.scope),'roundtrip'); check(out,self.convert(),'determinism')
    def test_summary(self):
        self.data[integrated.DATASET][0]['release_link_summary']['link_count']=99
        with self.assertRaises(CommonJSONError): self.convert()
    def test_evidence(self):
        self.data[integrated.DATASET][0]['release_references'][0]['release_links'][0]['link_reason']='changed'
        with self.assertRaises(CommonJSONError): self.convert()
    def test_missing(self):
        self.data[integrated.DATASET].clear()
        with self.assertRaises(CommonJSONError): self.convert()
    def test_nonmutation(self):
        before=copy.deepcopy([self.data,self.results]); out=self.convert(); restored=integrated.reconstruct(out,self.scope); restored[integrated.DATASET].clear(); check(before,[self.data,self.results],'input'); check(self.data,integrated.reconstruct(out,self.scope),'independence')
