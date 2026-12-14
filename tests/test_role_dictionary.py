import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from jdl.paths import resolve_paths
from jdl.personnel.role_dictionary import DictionaryError, load_role_dictionary
from jdl.personnel.user_role_dictionary import (add_user_entry, delete_user_entry,
    export_user_dictionary, import_user_dictionary, load_user_dictionary,
    update_user_entry)


class RoleDictionaryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.paths = replace(resolve_paths(), config_root=Path(self.temp.name))
        self.entry = {'role': 'woodblock', 'category': 'percussion', 'aliases': ['wood block']}

    def add(self):
        return add_user_entry(self.entry, expected_revision='missing', paths=self.paths)

    def test_missing(self):
        d = load_role_dictionary(paths=self.paths)
        self.assertEqual(len(d.roles), 99)
        for label, category in (('horn arrangements', 'other'), ('mini moog synthesizer', 'keyboard'), ('synthesizer brass', 'keyboard')):
            self.assertEqual(d.roles[label]['category'], category)
        for name in ('synthesizer bass', 'string arrangements', 'pro tools editing', 'sound design'):
            self.assertIn(name, d.roles)
        self.assertFalse(d.snapshot()['user']['present'])
        self.assertFalse(self.paths.user_role_dictionary_path.exists())

    def test_edit_delete_snapshot(self):
        rev = self.add()
        old = load_role_dictionary(paths=self.paths)
        self.assertEqual(old.roles['wood block']['role'], 'woodblock')
        rev = update_user_entry('woodblock', {**self.entry, 'aliases': []}, expected_revision=rev, paths=self.paths)
        delete_user_entry('woodblock', expected_revision=rev, paths=self.paths)
        self.assertIn('wood block', old.roles)
        self.assertNotIn('woodblock', load_role_dictionary(paths=self.paths).roles)
        self.assertEqual(len(list(self.paths.role_dictionary_backup_root.glob('*.json'))), 2)

    def test_conflict_and_stale(self):
        rev = self.add()
        for entry in [{'role':'trumpet','category':'strings','aliases':[]}, {**self.entry,'role':'other','aliases':['piano']}]:
            with self.assertRaises(DictionaryError):
                add_user_entry(entry, expected_revision=rev, paths=self.paths)
        with self.assertRaises(DictionaryError):
            delete_user_entry('woodblock', expected_revision='missing', paths=self.paths)
        self.assertEqual(load_user_dictionary(self.paths)[1], rev)

    def test_alias_and_import(self):
        rev = add_user_entry({'role':'trumpet','category':'brass','aliases':['tpt']}, expected_revision='missing', paths=self.paths)
        raw = export_user_dictionary(self.paths)
        self.assertEqual(load_role_dictionary(paths=self.paths).roles['tpt']['role'], 'trumpet')
        with self.assertRaises(DictionaryError):
            import_user_dictionary(raw, mode='merge', expected_revision=rev, paths=self.paths)
        self.assertEqual(import_user_dictionary(raw, mode='replace', expected_revision=rev, paths=self.paths), rev)

    def test_failed_replace(self):
        rev = self.add()
        raw = export_user_dictionary(self.paths)
        with patch('jdl.personnel.user_role_dictionary.os.replace', side_effect=OSError('failure')):
            with self.assertRaises(OSError):
                delete_user_entry('woodblock', expected_revision=rev, paths=self.paths)
        self.assertEqual(export_user_dictionary(self.paths), raw)

    def test_invalid_json(self):
        with self.assertRaises(DictionaryError):
            import_user_dictionary(b'{"version":1,"version":1,"entries":[]}', mode='replace', expected_revision='missing', paths=self.paths)
        self.assertFalse(self.paths.user_role_dictionary_path.exists())


class ModifierDictionaryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.paths = replace(resolve_paths(), config_root=Path(self.temp.name))
        from jdl.personnel import user_modifier_dictionary as store
        from jdl.personnel.modifier_dictionary import load_modifier_dictionary
        self.store = store
        self.load = load_modifier_dictionary
        self.entry = {'modifier': 'overdubbed', 'aliases': ['overdub']}

    def test_missing_and_isolated_storage(self):
        self.assertEqual(set(self.load(paths=self.paths).modifiers),
                         {'left', 'right', 'solo', 'rhythm', 'overdubbed'})
        self.assertEqual(self.store.load_user_dictionary(self.paths),
                         ({'version': 1, 'entries': []}, 'missing'))
        self.assertFalse(self.load(paths=self.paths).snapshot()['user']['present'])
        self.assertFalse(self.paths.user_modifier_dictionary_path.exists())
        add_user_entry({'role': 'wave frame', 'category': 'keyboard', 'aliases': []},
                       expected_revision='missing', paths=self.paths)
        before = self.paths.user_role_dictionary_path.read_bytes()
        self.store.add_user_entry(self.entry, expected_revision='missing', paths=self.paths)
        self.assertEqual(self.paths.user_role_dictionary_path.read_bytes(), before)
        self.assertNotIn('overdub', load_role_dictionary(paths=self.paths).roles)
        self.assertNotIn('wave frame', self.load(paths=self.paths).modifiers)

    def test_edit_delete_backup_and_snapshot(self):
        from jdl.personnel.role_dictionary import canonical_bytes, digest
        rev = self.store.add_user_entry(self.entry, expected_revision='missing', paths=self.paths)
        old = self.load(paths=self.paths)
        old_raw = self.paths.user_modifier_dictionary_path.read_bytes()
        self.assertEqual(old.modifiers['overdub'], 'overdubbed')
        snapshot = old.snapshot()
        self.assertEqual(snapshot['user']['raw_sha256'], digest(old_raw))
        self.assertEqual(snapshot['user']['sha256'], digest(canonical_bytes(snapshot['user']['content'])))
        self.assertEqual(snapshot['snapshot_version'], 2)
        self.assertEqual(snapshot['effective_sha256'], digest(canonical_bytes({key: {'modifier': value, 'scope': 'role'} for key, value in old.modifiers.items()})))
        with self.assertRaises(TypeError):
            old.modifiers['other'] = 'other'
        snapshot['user']['content']['entries'].clear()
        self.assertEqual(old.snapshot()['user']['content']['entries'], [self.entry])
        rev = self.store.update_user_entry('overdubbed', {'modifier': 'overdubbed', 'aliases': ['overdub take']}, expected_revision=rev, paths=self.paths)
        self.assertEqual(self.load(paths=self.paths).modifiers['overdub take'], 'overdubbed')
        self.store.delete_user_entry('overdubbed', expected_revision=rev, paths=self.paths)
        self.assertIn('overdub', old.modifiers)
        self.assertNotIn('overdub', self.load(paths=self.paths).modifiers)
        backups = list(self.paths.modifier_dictionary_backup_root.glob('*.json'))
        self.assertEqual(len(backups), 2)
        self.assertIn(old_raw, [p.read_bytes() for p in backups])
        self.assertFalse(self.paths.role_dictionary_backup_root.exists())

    def test_conflict_stale_and_invalid(self):
        rev = self.store.add_user_entry(self.entry, expected_revision='missing', paths=self.paths)
        before = self.paths.user_modifier_dictionary_path.read_bytes()
        for entry in ({'modifier': 'custom', 'aliases': ['solo']},
                      {'modifier': 'solo', 'aliases': []},
                      {'modifier': 'overdub', 'aliases': ['new alias']},
                      {'modifier': 'custom', 'aliases': ['CUSTOM']},
                      {'modifier': 'bad\nkey', 'aliases': []},
                      {'modifier': 'other', 'aliases': 'not a list'},
                      {'modifier': 'other', 'aliases': [], 'category': 'other'}):
            with self.subTest(entry=entry), self.assertRaises(DictionaryError):
                self.store.add_user_entry(entry, expected_revision=rev, paths=self.paths)
        with self.assertRaises(DictionaryError):
            self.store.delete_user_entry('overdubbed', expected_revision='missing', paths=self.paths)
        with self.assertRaises(DictionaryError):
            self.store.import_user_dictionary(b'{"version":1,"version":1,"entries":[]}', mode='replace', expected_revision=rev, paths=self.paths)
        self.assertEqual(self.paths.user_modifier_dictionary_path.read_bytes(), before)

    def test_import_preview_and_failure(self):
        from jdl.personnel.role_dictionary import canonical_bytes
        incoming = canonical_bytes({'version': 1, 'entries': [self.entry]})
        preview = self.store.preview_import(incoming, mode='merge', expected_revision='missing', paths=self.paths)
        self.assertEqual(preview['entries'], [self.entry])
        self.assertFalse(self.paths.user_modifier_dictionary_path.exists())
        rev = self.store.import_user_dictionary(incoming, mode='merge', expected_revision='missing', paths=self.paths)
        before = self.store.export_user_dictionary(self.paths)
        with self.assertRaises(DictionaryError):
            self.store.preview_import(incoming, mode='merge', expected_revision=rev, paths=self.paths)
        with self.assertRaises(DictionaryError):
            self.store.preview_import(incoming, mode='replace', expected_revision='missing', paths=self.paths)
        self.assertEqual(self.store.import_user_dictionary(before, mode='replace', expected_revision=rev, paths=self.paths), rev)
        with patch('jdl.personnel.user_role_dictionary.os.replace', side_effect=OSError('failure')):
            with self.assertRaises(OSError):
                self.store.delete_user_entry('overdubbed', expected_revision=rev, paths=self.paths)
        self.assertEqual(self.store.export_user_dictionary(self.paths), before)
        self.assertNotIn('overdub', self.load(paths=self.paths, standard_only=True).modifiers)

    def test_snapshot_determinism_and_path_safety(self):
        from jdl.personnel.role_dictionary import canonical_bytes
        from jdl.personnel.modifier_dictionary import build_dictionary_snapshot
        standard = canonical_bytes({'version': 1, 'entries': ['solo', 'rhythm']})
        reversed_standard = canonical_bytes({'version': 1, 'entries': ['rhythm', 'solo']})
        entries = [self.entry, {'modifier': 'custom', 'aliases': ['new b', 'new a']}]
        a = build_dictionary_snapshot(standard, canonical_bytes({'version': 1, 'entries': entries}))
        b = build_dictionary_snapshot(reversed_standard, canonical_bytes({'version': 1, 'entries': list(reversed(entries))}))
        self.assertEqual(a['effective_sha256'], b['effective_sha256'])
        self.assertEqual(a['standard']['sha256'], b['standard']['sha256'])
        self.assertEqual(a['user']['sha256'], b['user']['sha256'])
        self.assertNotEqual(a['standard']['raw_sha256'], b['standard']['raw_sha256'])
        path = self.paths.user_modifier_dictionary_path
        path.parent.mkdir()
        target = Path(self.temp.name) / 'target'
        target.write_text('protected')
        path.symlink_to(target)
        with self.assertRaises(OSError):
            self.store.load_user_dictionary(self.paths)
        with self.assertRaises(OSError):
            self.store.add_user_entry(self.entry, expected_revision='missing', paths=self.paths)
        self.assertEqual(target.read_text(), 'protected')

    def test_web_modifier_dictionary_workflow(self):
        from importlib.util import find_spec
        if find_spec('flask') is None:
            self.skipTest('Flask is not installed in this verification environment')
        import io
        import json
        from jdl.storage import initialize_database
        from jdl.web import create_app
        root = Path(self.temp.name)
        paths = replace(resolve_paths(library_root=root / 'library'),
                        config_root=root / 'config', cache_root=root / 'cache',
                        import_root=root / 'cache' / 'web-imports', state_root=root / 'state')
        paths.library_root.mkdir()
        initialize_database(paths.database_path)
        app = create_app(paths=paths)
        app.testing = True
        client = app.test_client()
        base = 'http://127.0.0.1'
        route = '/dictionaries/modifiers'
        def get(path, **kw):
            return client.get(path, base_url=base, **kw)
        def post(path, **data):
            return client.post(path, base_url=base, data=data)
        for lang, heading in [('ja', '楽器・役割付加情報辞書'), ('en', 'Instrument and Role Modifier Dictionary')]:
            client.set_cookie('jdl_language', lang, domain='127.0.0.1')
            page = get(route, query_string={'from_review': '1', 'review_text': '<unsafe>'})
            self.assertEqual(page.status_code, 200)
            text = page.get_data(as_text=True)
            self.assertIn(heading, text)
            self.assertIn('&lt;unsafe&gt;', text)
            self.assertIn('rhythm', text)
            self.assertNotIn('name="category"', text)
        with client.session_transaction(base_url=base) as sess:
            csrf = sess['csrf']
        self.assertFalse(paths.user_modifier_dictionary_path.exists())
        self.assertEqual(post(route, action='add', revision='missing', role='overdubbed', aliases='overdub').status_code, 400)
        self.assertEqual(post(route, csrf=csrf, action='add', revision='missing', role='overdubbed', aliases='overdub').status_code, 303)
        self.assertFalse(paths.user_role_dictionary_path.exists())
        self.assertIn('overdub', get(route, query_string={'q': 'overdub'}).get_data(as_text=True))
        self.assertNotIn('overdub', get('/dictionaries/roles', query_string={'q': 'overdub'}).get_data(as_text=True).split('<tbody>')[-1])
        _, rev = self.store.load_user_dictionary(paths)
        self.assertEqual(post(route, csrf=csrf, action='edit', revision='missing', original='overdubbed', role='overdubbed', aliases='od').status_code, 400)
        self.assertEqual(post(route, csrf=csrf, action='edit', revision=rev, original='overdubbed', role='overdubbed', aliases='od').status_code, 303)
        raw = get(route + '/export')
        self.assertEqual(raw.status_code, 200)
        self.assertIn('user-modifiers.json', raw.headers['Content-Disposition'])
        self.assertEqual(json.loads(raw.data)['entries'][0]['aliases'], ['od'])
        _, rev = self.store.load_user_dictionary(paths)
        upload = b'{"version":1,"entries":[{"modifier":"solo","aliases":["solo take"]}]}'
        preview = post(route + '/import', csrf=csrf, revision=rev, mode='merge', dictionary=(io.BytesIO(upload), 'mods.json'))
        self.assertEqual(preview.status_code, 200)
        self.assertIn('solo take', preview.get_data(as_text=True))
        self.assertEqual(self.store.load_user_dictionary(paths)[1], rev)
        with client.session_transaction(base_url=base) as sess:
            pending = sess['modifier_dictionary_preview']['id']
        # A modifier preview cannot be committed through the role route.
        self.assertEqual(post('/dictionaries/roles/import', csrf=csrf, revision='missing', action='commit', mode='merge', preview_id=pending, confirm='yes').status_code, 400)
        self.assertEqual(post(route + '/import', csrf=csrf, revision=rev, action='commit', mode='merge', preview_id=pending, confirm='yes').status_code, 400)
        self.assertEqual(self.store.load_user_dictionary(paths)[1], rev)
        self.assertEqual(post(route + '/import', csrf=csrf, revision=rev, action='commit', mode='merge', preview_id=pending, confirm='yes', confirm_all_modifiers='yes').status_code, 303)
        self.assertFalse(paths.user_role_dictionary_path.exists())
        _, rev = self.store.load_user_dictionary(paths)
        self.assertEqual(post(route, csrf=csrf, revision=rev, action='delete', original='overdubbed', confirm='yes').status_code, 303)
        self.assertEqual(self.store.load_user_dictionary(paths)[0]['entries'], [{'modifier': 'solo', 'aliases': ['solo take']}])
        self.assertTrue(paths.modifier_dictionary_backup_root.exists())
        self.assertEqual(get('/reviews').status_code, 200)
        # Explicit scoped save upgrades only the copy in this test environment.
        _, rev = self.store.load_user_dictionary(paths)
        self.assertIn('name="scope" value="role"', get(route).get_data(as_text=True))
        person_route = route + '/person'
        self.assertEqual(post(route, csrf=csrf, action='add', revision=rev,
            role='Featuring', aliases='feat.', scope='person').status_code, 400)
        self.assertEqual(self.store.load_user_dictionary(paths)[1], rev)
        self.assertEqual(post(person_route, csrf=csrf, action='add', revision=rev,
            role='Featuring', aliases='feat.', scope='person').status_code, 303)
        data, rev = self.store.load_user_dictionary(paths)
        self.assertEqual(data['version'], 2)
        self.assertEqual(data['entries'][0]['scope'], 'role')
        self.assertEqual(data['entries'][1]['scope'], 'person')
        self.assertEqual(self.load(paths=paths).person_modifiers['feat.'], 'Featuring')
        self.assertIn('Featuring', get(person_route, query_string={'q':'person'}).get_data(as_text=True))


    def test_web_scoped_modifier_guard_and_shared_import(self):
        from importlib.util import find_spec
        if find_spec('flask') is None:
            self.skipTest('Flask is not installed in this verification environment')
        import io
        import json
        from jdl.storage import initialize_database
        from jdl.web import create_app
        root = Path(self.temp.name)
        paths = replace(resolve_paths(library_root=root / 'library'),
                        config_root=root / 'config', cache_root=root / 'cache',
                        import_root=root / 'cache' / 'web-imports', state_root=root / 'state')
        paths.library_root.mkdir()
        initialize_database(paths.database_path)
        app = create_app(paths=paths)
        app.testing = True
        client = app.test_client()
        base = 'http://127.0.0.1'
        role_route = '/dictionaries/modifiers'
        person_route = role_route + '/person'
        import_route = role_route + '/import'
        initial = {'version': 2, 'entries': [
            {'modifier': 'Test Role Modifier', 'aliases': ['test role alias'], 'scope': 'role'},
            {'modifier': 'Test Person Modifier', 'aliases': ['test person alias'], 'scope': 'person'}]}
        rev = self.store.save_user_dictionary(initial, expected_revision='missing', paths=paths)
        original = paths.user_modifier_dictionary_path.read_bytes()
        def get(path, **kw):
            return client.get(path, base_url=base, **kw)
        def body(path, **kw):
            response = get(path, **kw)
            self.assertEqual(response.status_code, 200)
            return response.get_data(as_text=True)
        for lang in ('ja', 'en'):
            client.set_cookie('jdl_language', lang, domain='127.0.0.1')
            for route, own, other, scope in ((role_route, 'Test Role Modifier', 'Test Person Modifier', 'role'),
                                             (person_route, 'Test Person Modifier', 'Test Role Modifier', 'person')):
                text = body(route)
                self.assertIn(own, text)
                self.assertNotIn(other, text)
                self.assertIn('name="scope" value="'+scope+'"', text)
                self.assertNotIn('<select name="scope"', text)
                self.assertIn('aria-current="page"', text)
                # The input keeps the query text even if there are no matching rows.
                # Inspect the actual dictionary table, not the whole HTML document.
                def result_rows(document):
                    self.assertEqual(document.count('<tbody>'), 1)
                    self.assertEqual(document.count('</tbody>'), 1)
                    return document.split('<tbody>', 1)[1].split('</tbody>', 1)[0]
                from jdl.web.i18n import translate
                for query in (other, 'test ' + ('person' if scope == 'role' else 'role') + ' alias'):
                    document = body(route, query_string={'q': query})
                    self.assertIn('name="q" value="' + query + '"', document)
                    rows = result_rows(document)
                    self.assertIn(translate(lang, 'dictionary.empty'), rows)
                    self.assertNotIn(other, rows)
                    self.assertNotIn(own, rows)
                for query in ('test', own, 'test ' + scope + ' alias'):
                    rows = result_rows(body(route, query_string={'q': query}))
                    self.assertIn('<td>' + own + '</td>', rows)
                    self.assertNotIn(other, rows)
                    self.assertNotIn(translate(lang, 'dictionary.empty'), rows)
                self.assertIn('/dictionaries/modifiers/import', text)
                self.assertIn('/dictionaries/modifiers/export', text)
        self.assertEqual(paths.user_modifier_dictionary_path.read_bytes(), original)
        with client.session_transaction(base_url=base) as sess:
            csrf = sess['csrf']
        def post(path, **data):
            return client.post(path, base_url=base, data={'csrf':csrf, **data})
        # Reject forged scope fields, edits/deletions of the other scope,
        # cross-scope alias conflicts, standard deletion and stale revisions.
        for route, scope, other in ((role_route, 'role', 'person'), (person_route, 'person', 'role')):
            other_term = 'Test '+other.title()+' Modifier'
            own_term = 'Test '+scope.title()+' Modifier'
            for fields in (
                dict(action='add', role='New term', scope=other, aliases=''),
                dict(action='edit', original=other_term, role=other_term, aliases='changed', scope=scope),
                dict(action='delete', original=other_term, confirm='yes'),
                dict(action='edit', original=own_term, role=own_term, aliases='changed', scope=other),
                dict(action='add', role='Another term', scope=scope, aliases='test '+other+' alias'),
                dict(action='delete', original='solo', confirm='yes')):
                self.assertEqual(post(route, revision=rev, **fields).status_code, 400, fields)
                self.assertEqual(paths.user_modifier_dictionary_path.read_bytes(), original)
            self.assertEqual(post(route, revision='missing', action='delete', original=own_term, confirm='yes').status_code, 400)
        self.assertEqual(post(person_route, revision=rev, action='add', role='New Person Modifier', aliases='new person').status_code, 303)
        data, rev = self.store.load_user_dictionary(paths)
        self.assertEqual(data['entries'][:2], initial['entries'])
        self.assertEqual(data['entries'][2]['scope'], 'person')
        self.assertEqual(post(person_route, revision=rev, action='edit', original='New Person Modifier', role='New Person Modifier', aliases='updated person').status_code, 303)
        data, rev = self.store.load_user_dictionary(paths)
        self.assertEqual(data['entries'][:2], initial['entries'])
        self.assertEqual(post(person_route, revision=rev, action='delete', original='New Person Modifier', confirm='yes').status_code, 303)
        data, rev = self.store.load_user_dictionary(paths)
        self.assertEqual(data, initial)
        self.assertEqual(json.loads(get(role_route+'/export').data), initial)
        # Shared preview and replacement include both scopes; a generic
        # confirmation alone is insufficient. A scoped route cannot commit it.
        replacement = {'version':1,'entries':[{'modifier':'New Role Modifier','aliases':[]}]}
        before = paths.user_modifier_dictionary_path.read_bytes()
        response = post(import_route, revision=rev, mode='replace', dictionary=(io.BytesIO(json.dumps(replacement).encode()), 'modifiers.json'))
        self.assertEqual(response.status_code, 200)
        text = response.get_data(as_text=True)
        self.assertIn('Test Role Modifier', text)
        self.assertIn('Test Person Modifier', text)
        self.assertIn('confirm_all_modifiers', text)
        self.assertEqual(paths.user_modifier_dictionary_path.read_bytes(), before)
        with client.session_transaction(base_url=base) as sess:
            pending = sess['modifier_dictionary_preview']['id']
        commit = dict(revision=rev, mode='replace', action='commit', preview_id=pending, confirm='yes')
        self.assertEqual(post(person_route, **commit, confirm_all_modifiers='yes').status_code, 400)
        self.assertEqual(post(import_route, **commit).status_code, 400)
        self.assertEqual(paths.user_modifier_dictionary_path.read_bytes(), before)
        self.assertEqual(post(import_route, **commit, confirm_all_modifiers='yes').status_code, 303)
        self.assertEqual(self.store.load_user_dictionary(paths)[0], replacement)
        self.assertIn(before, [p.read_bytes() for p in paths.modifier_dictionary_backup_root.glob('*.json')])
        self.assertFalse(paths.user_role_dictionary_path.exists())


class Stage9ScopedModifierDictionaryTests(unittest.TestCase):
    def test_explicit_upgrade_preserves_v1_file_and_backup(self):
        from jdl.personnel import user_modifier_dictionary as store
        from jdl.personnel.modifier_dictionary import load_modifier_dictionary
        with tempfile.TemporaryDirectory() as temp:
            paths=replace(resolve_paths(),config_root=Path(temp))
            entry={'modifier':'Featuring','aliases':[]}
            rev=store.add_user_entry(entry,expected_revision='missing',paths=paths)
            old=paths.user_modifier_dictionary_path.read_bytes()
            self.assertIn('featuring', load_modifier_dictionary(paths=paths).modifiers)
            self.assertEqual(paths.user_modifier_dictionary_path.read_bytes(),old)
            rev=store.update_user_entry('Featuring',{**entry,'scope':'person'},expected_revision=rev,paths=paths)
            scoped=load_modifier_dictionary(paths=paths)
            self.assertNotIn('featuring',scoped.modifiers)
            self.assertEqual(scoped.person_modifiers['featuring'],'Featuring')
            self.assertEqual(store.load_user_dictionary(paths)[0]['version'],2)
            self.assertIn(old,[p.read_bytes() for p in paths.modifier_dictionary_backup_root.glob('*.json')])
            self.assertEqual(scoped.snapshot()['snapshot_version'],2)
            # A legacy client must not silently remove an existing person scope.
            rev=store.update_user_entry('Featuring',{'modifier':'Featuring','aliases':['feat.']},expected_revision=rev,paths=paths)
            self.assertEqual(load_modifier_dictionary(paths=paths).person_modifiers['feat.'],'Featuring')
            before=paths.user_modifier_dictionary_path.read_bytes()
            for bad in ({'modifier':'solo','aliases':['solo person'],'scope':'person'},
                        {'modifier':'Other','aliases':['feat.'],'scope':'role'},
                        {'modifier':'Other','aliases':[],'scope':'invalid'}):
                with self.subTest(bad=bad),self.assertRaises(DictionaryError):
                    store.add_user_entry(bad,expected_revision=rev,paths=paths)
            self.assertEqual(paths.user_modifier_dictionary_path.read_bytes(),before)

    def test_legacy_and_scoped_snapshot_hash(self):
        from jdl.personnel.modifier_dictionary import build_dictionary_snapshot
        from jdl.personnel.role_dictionary import canonical_bytes, digest
        standard=canonical_bytes({'version':1,'entries':['solo']})
        user=canonical_bytes({'version':1,'entries':[{'modifier':'Featuring','aliases':[]}]})
        v1=build_dictionary_snapshot(standard,user,snapshot_version=1)
        self.assertEqual(v1['effective_sha256'],digest(canonical_bytes({'solo':'solo','featuring':'Featuring'})))
        v2=build_dictionary_snapshot(standard,user)
        self.assertEqual(v2['effective_sha256'],digest(canonical_bytes({'solo':{'modifier':'solo','scope':'role'},'featuring':{'modifier':'Featuring','scope':'role'}})))
        changed=canonical_bytes({'version':2,'entries':[{'modifier':'Featuring','aliases':[],'scope':'person'}]})
        self.assertNotEqual(v2['effective_sha256'],build_dictionary_snapshot(standard,changed)['effective_sha256'])
        with self.assertRaises(DictionaryError):
            build_dictionary_snapshot(standard,changed,snapshot_version=1)
