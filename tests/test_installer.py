import tempfile
import unittest
from pathlib import Path
from installer.common import atomic_json, read_json, safe_path, validate_separation, exclusive_lock, relative_name


class InstallerTests(unittest.TestCase):
    def test_json_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'info.json'
            atomic_json(path, {'active': 'A'})
            self.assertEqual(read_json(path), {'active': 'A'})
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_duplicate_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'info.json'
            path.write_text('{"a":1,"a":2}')
            with self.assertRaises(ValueError):
                read_json(path)

    def test_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'link').symlink_to(root / 'missing')
            with self.assertRaises(ValueError):
                safe_path(root / 'link' / 'child')

    def test_overlap(self):
        with self.assertRaises(ValueError):
            validate_separation([Path('/tmp/app')], [Path('/tmp/app/library')])

    def test_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'lock'
            with exclusive_lock(path):
                with self.assertRaises(BlockingIOError):
                    with exclusive_lock(path):
                        pass
            self.assertTrue(path.exists())

    def test_relative_names(self):
        for name in ('../x', '/x', 'a//b', '.', 'a\\b'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                relative_name(name)

    def test_runtime_environment(self):
        from installer.runtime import runtime_env
        env = runtime_env(Path('/tmp/runtime'), Path('/tmp/cache'), Path('/tmp/generation'))
        self.assertEqual(env['UV_PYTHON_PREFERENCE'], 'only-managed')
        self.assertEqual(env['UV_PROJECT_ENVIRONMENT'], '/tmp/generation/.venv')
        self.assertEqual(env['UV_NO_MODIFY_PATH'], '1')
        self.assertNotIn('VIRTUAL_ENV', env)

    def test_runtime_rejects_invalid_archive(self):
        from installer.runtime import extract_uv
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / 'uv.tar.gz'
            archive.write_bytes(b'invalid')
            with self.assertRaisesRegex(ValueError, 'checksum'):
                extract_uv(archive)

    def test_runtime_rejects_existing_venv(self):
        from installer.runtime import build_runtime
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'generation/.venv').mkdir(parents=True)
            with self.assertRaisesRegex(ValueError, 'already has'):
                build_runtime(root / 'runtime', root / 'cache', root / 'generation')

    def test_layout_override_overlap(self):
        from installer.install import Layout
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            with self.assertRaises(ValueError):
                Layout.resolve(home, {'JDL_LIBRARY_ROOT': str(home / '.local/share/jazz-discography-lab/app/library')})

    def test_generation_identifier(self):
        from installer.install import Layout
        with tempfile.TemporaryDirectory() as tmp:
            layout = Layout.resolve(Path(tmp), {})
            with self.assertRaises(ValueError):
                layout.generation('../library')

    def test_generation_transaction(self):
        import hashlib
        from installer.install import Layout, install_generation, load_active
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            layout = Layout.resolve(root / 'home', {})
            payload = root / 'payload'
            payload.mkdir()
            raw = b'example'
            (payload / 'example').write_bytes(raw)
            atomic_json(payload / 'distribution-info.json', {
                'project': 'jazz-discography-lab', 'distribution_type': 'user',
                'manifest_version': 1, 'version': '0.1.0', 'source_commit': 'test',
                'file_count': 1, 'files': [{'path': 'example', 'size': len(raw),
                                           'sha256': hashlib.sha256(raw).hexdigest()}]})
            def build(runtime, cache, generation):
                return generation / 'python'
            def check(*args):
                return False
            args = dict(confirmed=True, runtime_builder=build, database_checker=check)
            first = install_generation(layout, payload, {'example'}, **args)
            second = install_generation(layout, payload, {'example'}, reinstall=True, **args)
            self.assertEqual(second['previous_generation'], first['active_generation'])
            from installer.install import list_generations, prune_generations
            third = install_generation(layout, payload, {'example'}, reinstall=True, **args)
            candidates = [name for name, status in list_generations(layout) if status == 'candidate']
            self.assertEqual(candidates, [first['active_generation']])
            with self.assertRaises(ValueError):
                prune_generations(layout, expected=candidates)
            with self.assertRaises(ValueError):
                prune_generations(layout, confirmed=True, expected=[])
            from unittest.mock import patch
            from installer.install import recover_transaction
            def interrupted(path, expected):
                (path / 'example').unlink()
                raise RuntimeError('interrupted prune')
            with patch('installer.ownership.remove_verified_tree', side_effect=interrupted):
                with self.assertRaisesRegex(RuntimeError, 'interrupted prune'):
                    prune_generations(layout, confirmed=True, expected=candidates)
            self.assertTrue(layout.transaction.exists())
            candidate = layout.generation(first['active_generation'])
            (candidate / 'foreign').write_bytes(b'foreign')
            with self.assertRaisesRegex(ValueError, 'Unexpected change'):
                recover_transaction(layout)
            self.assertEqual((candidate / 'foreign').read_bytes(), b'foreign')
            (candidate / 'foreign').unlink()
            self.assertEqual(recover_transaction(layout), third)
            self.assertFalse(layout.transaction.exists())
            self.assertFalse(layout.generation(first['active_generation']).exists())
            self.assertTrue(layout.generation(second['active_generation']).exists())
            self.assertTrue(layout.generation(third['active_generation']).exists())
            self.assertEqual(len(list_generations(layout)), 2)
            second = third
            def fail(*args):
                raise RuntimeError('simulated failure')
            args['runtime_builder'] = fail
            with self.assertRaisesRegex(RuntimeError, 'simulated failure'):
                install_generation(layout, payload, {'example'}, reinstall=True, **args)
            self.assertEqual(load_active(layout), second)
            self.assertTrue(layout.transaction.exists())
            self.assertFalse(layout.library.exists())
            from installer.install import recover_transaction
            self.assertEqual(recover_transaction(layout), second)
            self.assertFalse(layout.transaction.exists())
            self.assertEqual(read_json(layout.management / 'installed-files.json')['generation'], second['active_generation'])
            self.assertEqual(len(list_generations(layout)), 2)
            self.assertEqual(len(list((layout.state / 'recovery').glob('recovered-*.json'))), 1)
            self.assertEqual(len(list((layout.state / 'recovery').glob('g-*'))), 1)

            # First-install failure: recover without deleting the failed generation.
            fresh = Layout.resolve(root / 'fresh-home', {})
            with self.assertRaisesRegex(RuntimeError, 'simulated failure'):
                install_generation(fresh, payload, {'example'}, **args)
            failed = read_json(fresh.transaction)['generation']
            self.assertIsNone(recover_transaction(fresh))
            self.assertFalse(fresh.generation(failed).exists())
            self.assertTrue((fresh.state / "recovery" / failed / "app" / "generations" / failed).is_dir())
            args['runtime_builder'] = build
            result = install_generation(fresh, payload, {'example'}, **args)
            self.assertNotEqual(result['active_generation'], failed)
            self.assertTrue(read_json(fresh.management / 'installed-files.json')['ownership'])
            self.assertFalse(fresh.generation(failed).exists())
            self.assertTrue((fresh.state / "recovery" / failed / "app" / "generations" / failed).is_dir())


class OwnershipInventoryTests(unittest.TestCase):
    def test_inventory_preserves_link_identity_and_rejects_unknown_files(self):
        from installer.ownership import inventory, verify_inventory
        import os
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / 'managed'
            root.mkdir()
            outside = base / 'protected'
            outside.write_bytes(b'research')
            (root / 'link').symlink_to(outside)
            os.link(outside, root / 'hardlink')
            expected = inventory(root)
            self.assertEqual(expected['link'], ['link', str(outside)])
            verify_inventory(root, expected)
            (root / 'unknown').write_bytes(b'unknown')
            with self.assertRaises(ValueError):
                verify_inventory(root, expected)
            self.assertEqual(outside.read_bytes(), b'research')

    def test_verified_removal_preserves_external_links(self):
        from installer.ownership import inventory, remove_verified_tree
        import os
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / 'managed'
            root.mkdir()
            outside = base / 'protected'
            outside.mkdir()
            original = outside / 'research'
            original.write_bytes(b'research')
            (root / 'link').symlink_to(outside, target_is_directory=True)
            os.link(original, root / 'hardlink')
            expected = inventory(root)
            (root / 'unknown').write_bytes(b'unknown')
            with self.assertRaises(ValueError):
                remove_verified_tree(root, expected)
            self.assertTrue((root / 'unknown').exists())
            (root / 'unknown').unlink()
            remove_verified_tree(root, expected)
            self.assertFalse(root.exists())
            self.assertEqual(original.read_bytes(), b'research')

    def test_uninstall_complete_inventory(self):
        from installer.install import Layout
        from installer.uninstall import uninstall, plan
        from installer.ownership import inventory
        with tempfile.TemporaryDirectory() as tmp:
            layout = Layout.resolve(Path(tmp), {})
            name = 'g-' + 'a' * 32
            layout.generation(name).mkdir(parents=True)
            roots = (layout.app, layout.runtime, layout.cache / 'uv')
            for root in roots:
                root.mkdir(parents=True, exist_ok=True)
                (root / 'owned').write_text('owned')
            layout.management.mkdir(parents=True)
            layout.lock.parent.mkdir(parents=True)
            layout.library.mkdir(parents=True)
            protected = layout.library / 'research'
            protected.write_bytes(b'research')
            atomic_json(layout.info, {'format_version': 1, 'project': 'jazz-discography-lab', 'status': 'installed', 'active_generation': name, 'previous_generation': None})
            record = {'generation': name, 'ownership': {str(p): inventory(p) for p in roots}}
            atomic_json(layout.management / 'installed-files.json', record)
            self.assertEqual(len(plan(layout)), 4)
            with self.assertRaises(ValueError):
                uninstall(layout)
            unknown = layout.runtime / 'unknown'
            unknown.touch()
            with self.assertRaises(ValueError):
                uninstall(layout, confirmed=True)
            self.assertTrue(unknown.exists())
            unknown.unlink()
            uninstall(layout, confirmed=True)
            self.assertFalse(layout.app.exists())
            self.assertFalse(layout.management.exists())
            self.assertEqual(protected.read_bytes(), b'research')


class RegistrationUpdateTests(unittest.TestCase):
    def test_owned_replacement_and_unmanaged_refusal(self):
        from installer.registration import register
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'launcher'
            plan = {str(path): b'old'}
            prior = register(plan)
            with self.assertRaises(ValueError):
                register({str(path): b'new'})
            self.assertEqual(path.read_bytes(), b'old')
            updated = register({str(path): b'new'}, prior)
            self.assertEqual(path.read_bytes(), b'new')
            self.assertNotEqual(updated, prior)
            path.write_bytes(b'foreign')
            with self.assertRaises(ValueError):
                register(plan, updated)
            self.assertEqual(path.read_bytes(), b'foreign')


class RegistrationRecoveryTests(unittest.TestCase):
    def test_partial_registration_recovery(self):
        from installer.registration import register, registration_snapshot, restore_registration
        with tempfile.TemporaryDirectory() as tmp:
            a, b = (str(Path(tmp) / name) for name in ('a', 'b'))
            prior = register({a: b'old'})
            plan = {a: b'new', b: b'created'}
            snapshot = registration_snapshot(plan, prior)
            register({a: b'new'}, prior)
            restore_registration(plan, snapshot)
            self.assertEqual(Path(a).read_bytes(), b'old')
            self.assertFalse(Path(b).exists())
            register(plan, prior)
            restore_registration(plan, snapshot, committed=True)
            Path(b).write_bytes(b'foreign')
            with self.assertRaises(ValueError):
                restore_registration(plan, snapshot)
            self.assertEqual(Path(a).read_bytes(), b'new')
            self.assertEqual(Path(b).read_bytes(), b'foreign')
            Path(b).write_bytes(b'created')
            restore_registration(plan, snapshot)
            restore_registration(plan, snapshot)
            self.assertEqual(Path(a).read_bytes(), b'old')
            self.assertFalse(Path(b).exists())


class ManagementSafetyTests(unittest.TestCase):
    """Management preflights use isolated trees, never real user assets."""

    def setUp(self):
        from installer.install import Layout
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.home = self.root / 'home'
        self.home.mkdir()
        self.layout = Layout.resolve(self.home, {})
        self.payload = self.root / 'payload'
        self.payload.mkdir()
        self.allowed = {'example', 'jdl/__init__.py', 'jdl/web.py'}
        self.layout.library.mkdir(parents=True)
        self.research = self.layout.library / 'jazz-discography-lab.sqlite3'
        self.research.write_bytes(b'protected mock research bytes')
        self.write_payload('old')

    def write_payload(self, commit):
        import hashlib
        contents = {'example': commit.encode(), 'jdl/__init__.py': b'',
                    'jdl/web.py': b'import time\nwhile True: time.sleep(0.1)\n'}
        for name, raw in contents.items():
            path = self.payload / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
        atomic_json(self.payload / 'distribution-info.json', {
            'project': 'jazz-discography-lab', 'distribution_type': 'user',
            'manifest_version': 1, 'version': '0.1.0', 'source_commit': commit,
            'file_count': len(contents), 'files': [{'path': name, 'size': len(raw),
                    'sha256': hashlib.sha256(raw).hexdigest()} for name, raw in sorted(contents.items())]})

    def build_runtime(self, runtime, cache, generation):
        # Test-only interpreter. Symlink the standard library, not user research.
        import sys
        import shutil
        base = runtime / 'python' / 'test'
        executable = base / 'bin/python'
        if not executable.exists():
            executable.parent.mkdir(parents=True)
            shutil.copy2(Path(sys.executable).resolve(), executable)
            for name in ('lib', 'lib64'):
                source = Path(sys.base_prefix) / name
                if source.is_dir():
                    (base / name).symlink_to(source, target_is_directory=True)
        target = generation / '.venv/bin/python'
        target.parent.mkdir(parents=True)
        target.symlink_to(executable)
        cache.mkdir(parents=True, exist_ok=True)
        (cache / 'uv').mkdir(exist_ok=True)
        return target

    def install(self, **kwargs):
        from installer.install import install_generation
        return install_generation(self.layout, self.payload, self.allowed, confirmed=True,
                                  runtime_builder=self.build_runtime, database_checker=lambda *args: True, **kwargs)

    def launch(self):
        import os
        import subprocess
        import sys
        import time
        import socket
        from installer.launcher import management_server
        from installer.common import LockBusy
        # A real worker execs the isolated interpreter with the real inherited flock.
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            port = probe.getsockname()[1]
        project = str(Path(__file__).resolve().parents[1])
        code = ('import sys; from pathlib import Path; '
                'sys.path.insert(0, sys.argv[1]); from installer.launcher import worker; '
                'from installer.install import Layout; worker(Layout.resolve(Path(sys.argv[2]), {}), int(sys.argv[3]))')
        env = {k: v for k, v in os.environ.items() if k not in ('PYTHONPATH', 'PYTHONHOME', 'PYTHONSTARTUP')}
        child = subprocess.Popen([sys.executable, '-B', '-I', '-c', code, project, str(self.home), str(port)],
                                 env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        def cleanup():
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
            child.stderr.close()
        self.addCleanup(cleanup)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if child.poll() is not None:
                self.fail('Fixture worker failed: ' + child.stderr.read().decode(errors='replace'))
            try:
                record = management_server(self.layout)
                if record and record['pid'] == child.pid:
                    return child, record
            except LockBusy:
                pass
            time.sleep(0.05)
        self.fail('Fixture worker did not become identifiable')

    def cli(self, operation, answers=(), *, check=False, lang='en', interactive=True, extra=()):
        import contextlib
        import io
        from unittest.mock import patch
        from installer import cli, uninstall, allowed
        from installer.install import install_generation
        from functools import partial
        module = cli if operation == 'install' else uninstall
        output = io.StringIO()
        with contextlib.ExitStack() as stack:
            for target, value in [('os.geteuid', 1000), ('platform.machine', 'x86_64')]:
                stack.enter_context(patch(target, return_value=value))
            stack.enter_context(patch('platform.freedesktop_os_release', return_value={'ID': 'ubuntu'}))
            stack.enter_context(patch('installer.install.Layout.resolve', return_value=self.layout))
            stack.enter_context(patch.object(allowed, 'ALLOWED', self.allowed))
            stack.enter_context(patch.object(module, '__file__', str(self.payload / 'installer' / f'{operation}.py')))
            stack.enter_context(patch.object(cli, 'install_generation', side_effect=partial(
                install_generation, runtime_builder=self.build_runtime, database_checker=lambda *args: True)))
            stack.enter_context(patch('sys.stdin.isatty', return_value=interactive))
            stack.enter_context(patch('builtins.input', side_effect=list(answers)))
            stack.enter_context(contextlib.redirect_stdout(output))
            stack.enter_context(contextlib.redirect_stderr(output))
            code = module.main(['--lang', lang, *(['--check'] if check else []), *extra])
        return code, output.getvalue()

    def protected(self):
        self.assertEqual(self.research.read_bytes(), b'protected mock research bytes')

    def test_read_only_lock_and_error_scope(self):
        from installer.common import lock_busy, read_only_lock, LockBusy
        self.assertFalse(lock_busy(self.layout.lock))
        self.assertFalse(self.layout.lock.exists())
        self.layout.lock.parent.mkdir(parents=True)
        with exclusive_lock(self.layout.lock):
            self.assertTrue(lock_busy(self.layout.lock))
            with self.assertRaises(LockBusy):
                with read_only_lock(self.layout.lock):
                    pass
        self.assertFalse(lock_busy(self.layout.lock))
        with self.assertRaises(BlockingIOError) as raised:
            with exclusive_lock(self.layout.lock):
                raise BlockingIOError('unrelated I/O error')
        self.assertNotIsInstance(raised.exception, LockBusy)

    def test_clean_absence_self_removal_and_remnants(self):
        from installer.uninstall import prepare_uninstall
        from installer.ownership import inventory
        before = inventory(self.home)
        self.assertEqual(self.cli('uninstall', check=True)[0], 0)
        self.assertEqual(inventory(self.home), before)
        self.assertEqual(prepare_uninstall(self.layout, self.payload), [])
        self.layout.app.mkdir(parents=True)
        with self.assertRaisesRegex(ValueError, 'inside the installed application'):
            prepare_uninstall(self.layout, self.layout.app)
        with self.assertRaisesRegex(ValueError, 'remnants'):
            prepare_uninstall(self.layout, self.payload)
        self.assertTrue(self.layout.app.exists())
        self.protected()

    def test_preflight_noop_update_and_ownership_mismatch(self):
        from installer.install import install_preflight, load_active
        from installer.ownership import inventory
        old = self.install()
        before = inventory(self.home)
        self.assertTrue(install_preflight(self.layout, self.payload, self.allowed)['same'])
        self.assertEqual(inventory(self.home), before)
        self.write_payload('new')
        plan = install_preflight(self.layout, self.payload, self.allowed)
        self.assertFalse(plan['same'])
        path = self.layout.generation(old['active_generation']) / 'example'
        path.write_bytes(b'foreign')
        code, text = self.cli('install', check=True)
        self.assertEqual(code, 5)
        self.assertIn('Ownership inventory mismatch', text)
        self.assertEqual(load_active(self.layout), old)
        self.assertEqual(path.read_bytes(), b'foreign')
        self.protected()

    def test_stopped_update_and_reinstall(self):
        from installer.install import load_active
        old = self.install()
        self.write_payload('new')
        code, text = self.cli('install', ('y',))
        self.assertEqual(code, 0, text)
        new = load_active(self.layout)
        self.assertEqual(new['source_commit'], 'new')
        self.assertEqual(new['previous_generation'], old['active_generation'])
        code, text = self.cli('install', ('y',), extra=('--reinstall',))
        self.assertEqual(code, 0, text)
        self.assertNotEqual(load_active(self.layout)['active_generation'], new['active_generation'])
        self.protected()

    def test_update_and_downgrade_preserve_independent_media_library(self):
        import hashlib
        from installer.install import install_generation, load_active
        old = self.install()
        media = self.layout.library / "media-research"
        (media / "artworks/originals").mkdir(parents=True)
        db = media / "media.sqlite3"
        image = media / "artworks/originals/sample.png"
        db.write_bytes(b"independent research database fixture")
        image.write_bytes(b"managed image fixture")
        before = {p: p.read_bytes() for p in (self.research, db, image)}
        # Update with an expanded explicit allowlist, not an in-place mutation
        # of the installed generation. The test runtime is isolated.
        self.write_payload("new")
        new_file = "jdl/media_research/schema.sql"
        added = self.payload / new_file
        added.parent.mkdir()
        raw = b"synthetic new schema"
        added.write_bytes(raw)
        metadata = read_json(self.payload / "distribution-info.json")
        metadata["version"] = "0.2.0"
        metadata["file_count"] += 1
        metadata["files"].append(dict(path=new_file, size=len(raw),
                                      sha256=hashlib.sha256(raw).hexdigest()))
        atomic_json(self.payload / "distribution-info.json", metadata)
        args = dict(confirmed=True, runtime_builder=self.build_runtime,
                    database_checker=lambda *args: True)
        new = install_generation(self.layout, self.payload, self.allowed | {new_file}, **args)
        self.assertEqual(new["previous_generation"], old["active_generation"])
        self.assertEqual(load_active(self.layout)["version"], "0.2.0")
        self.assertEqual({p: p.read_bytes() for p in before}, before)
        # Reinstall the old distribution with its original exact allowlist.
        added.unlink()
        added.parent.rmdir()
        self.write_payload("old")
        downgraded = install_generation(self.layout, self.payload, self.allowed, **args)
        self.assertEqual(downgraded["previous_generation"], new["active_generation"])
        self.assertEqual(load_active(self.layout)["version"], "0.1.0")
        self.assertEqual({p: p.read_bytes() for p in before}, before)

    def test_running_check_decline_and_noninteractive(self):
        from installer.ownership import inventory
        from installer.launcher import management_server
        self.install()
        child, server = self.launch()
        self.write_payload('new')
        before = inventory(self.home)
        for operation in ('install', 'uninstall'):
            code, text = self.cli(operation, check=True)
            self.assertEqual(code, 0, text)
            self.assertIn('running (identity verified)', text)
            self.assertEqual(inventory(self.home), before)
        for operation, interactive in (('install', False), ('uninstall', True)):
            code, text = self.cli(operation, ('n',), interactive=interactive)
            self.assertEqual(code, 9, text)
            self.assertEqual(management_server(self.layout), server)
            self.assertIsNone(child.poll())
        self.protected()

    def test_running_update_noop_and_uninstall(self):
        from installer.install import load_active
        from installer.launcher import management_server
        old = self.install()
        child, _ = self.launch()
        self.write_payload('new')
        code, text = self.cli('install', ('y',))
        self.assertEqual(code, 0, text)
        child.wait(timeout=5)
        self.assertEqual(load_active(self.layout)['source_commit'], 'new')
        self.assertEqual(load_active(self.layout)['previous_generation'], old['active_generation'])
        child, server = self.launch()
        code, text = self.cli('install', interactive=False)
        self.assertEqual(code, 0, text)
        self.assertIn('no change or stop', text)
        self.assertEqual(management_server(self.layout), server)
        code, text = self.cli('uninstall', ('y',), lang='ja')
        self.assertEqual(code, 0, text)
        child.wait(timeout=5)
        self.assertFalse(self.layout.app.exists())
        self.assertFalse(self.layout.runtime.exists())
        self.assertFalse(self.layout.management.exists())
        self.assertFalse((self.layout.cache / 'uv').exists())
        self.protected()

    def btrfs_lock_fixture(self, child):
        """Keep real fd/stat identity, emulate Fedora's different lock device."""
        import os
        proc = Path(f'/proc/{child.pid}')
        lock = self.layout.lock.stat()
        matched = [path for path in (proc / 'fdinfo').iterdir()
                   if os.path.samestat((proc / 'fd' / path.name).stat(), lock)]
        self.assertEqual(len(matched), 1)
        fdinfo = matched[0]
        original = fdinfo.read_text()
        mount_id = next(line.split(':', 1)[1].strip() for line in original.splitlines()
                        if line.startswith('mnt_id:'))
        # As in Fedora: same fd/stat inode, different superblock device in fdinfo.
        device = (os.major(lock.st_dev), os.minor(lock.st_dev) + 1)
        lines = original.splitlines()
        row = next(line for line in lines if line.startswith('lock:'))
        fields = row.split()
        self.assertEqual(fields[2:6], ['FLOCK', 'ADVISORY', 'WRITE', str(child.pid)])
        fields[6] = f'{device[0]:02x}:{device[1]:02x}:{lock.st_ino}'
        new_row = ' '.join(fields)
        simulated = original.replace(row, new_row)
        mountinfo = (f'{mount_id} 1 {device[0]}:{device[1]} /home /home rw - '
                     'btrfs /dev/test rw\n')
        return proc, fdinfo, simulated, mountinfo, new_row, mount_id, device

    def test_btrfs_lock_device_running_update(self):
        from unittest.mock import patch
        from installer.launcher import management_server
        from installer.install import load_active
        old = self.install()
        child, server = self.launch()
        proc, fdinfo, simulated, mountinfo, _, _, _ = self.btrfs_lock_fixture(child)
        read_text = Path.read_text
        def read(path, *args, **kwargs):
            if path == fdinfo:
                return simulated
            if path == proc / 'mountinfo':
                return mountinfo
            return read_text(path, *args, **kwargs)
        self.write_payload('new')
        with patch.object(Path, 'read_text', read):
            self.assertEqual(management_server(self.layout), server)
            code, output = self.cli('install', check=True)
            self.assertEqual(code, 0, output)
            self.assertIsNone(child.poll())
            code, output = self.cli('install', ('y',))
            self.assertEqual(code, 0, output)
        child.wait(timeout=5)
        active = load_active(self.layout)
        self.assertEqual(active['source_commit'], 'new')
        self.assertEqual(active['previous_generation'], old['active_generation'])
        self.protected()

    def test_btrfs_lock_device_rejects_unverified_alternatives(self):
        from unittest.mock import patch
        from installer.launcher import management_server, _holds_lock
        from installer.common import LockBusy
        self.install()
        child, server = self.launch()
        proc, fdinfo, simulated, mountinfo, row, mount_id, device = self.btrfs_lock_fixture(child)
        read_text = Path.read_text
        def change_row(index, value):
            fields = row.split()
            fields[index] = value
            return simulated.replace(row, ' '.join(fields))
        wrong_inode = f'{device[0]:02x}:{device[1]:02x}:{self.layout.lock.stat().st_ino + 1}'
        cases = [
            ('wrong filesystem', simulated, mountinfo.replace('btrfs', 'ext4')),
            ('wrong mount id', simulated, mountinfo.replace(mount_id + ' ', str(int(mount_id)+1) + ' ', 1)),
            ('wrong mount device', simulated, mountinfo.replace(f'{device[0]}:{device[1]}', f'{device[0]}:{device[1]+1}')),
            ('missing mount', simulated, ''),
            ('ambiguous mount', simulated, mountinfo + mountinfo),
            ('missing fd mount id', '\n'.join(line for line in simulated.splitlines() if not line.startswith('mnt_id:')), mountinfo),
            ('wrong PID', change_row(5, str(child.pid + 1)), mountinfo),
            ('wrong inode', change_row(6, wrong_inode), mountinfo),
            ('wrong mode', change_row(4, 'READ'), mountinfo),
            ('wrong kind', change_row(2, 'POSIX'), mountinfo),
            ('wrong range', change_row(7, '1'), mountinfo),
        ]
        self.write_payload('new')
        for name, data, mounts in cases:
            with self.subTest(name=name):
                def read(path, *args, **kwargs):
                    if path == fdinfo:
                        return data
                    if path == proc / 'mountinfo':
                        return mounts
                    return read_text(path, *args, **kwargs)
                with patch.object(Path, 'read_text', read), patch('signal.pidfd_send_signal') as send:
                    self.assertFalse(_holds_lock(self.layout, child.pid))
                    with self.assertRaises(LockBusy):
                        management_server(self.layout)
                    code, output = self.cli('uninstall', ('y',))
                    self.assertEqual(code, 8, output)
                    send.assert_not_called()
                self.assertIsNone(child.poll())
        self.assertEqual(management_server(self.layout), server)
        self.assertFalse(self.layout.transaction.exists())
        self.protected()

    def test_unknown_lock_and_diagnostic_logs(self):
        self.install()
        self.write_payload('new')
        with exclusive_lock(self.layout.lock):
            for operation, lang in (('install', 'en'), ('uninstall', 'ja')):
                code, text = self.cli(operation, lang=lang)
                self.assertEqual(code, 8, text)
                self.assertIn('ERROR [8]', text)
                log = next((self.layout.state / 'logs').glob(operation + '-*.log'))
                self.assertIn('ERROR [8]', log.read_text())
                self.assertIn('Exit code: 8', log.read_text())
        self.assertFalse(self.layout.transaction.exists())
        self.protected()

    def test_identity_mismatch_refuses_signal(self):
        from unittest.mock import patch
        from installer.launcher import state_path
        self.install()
        child, record = self.launch()
        invalid = dict(record, start='invalid')
        atomic_json(state_path(self.layout), invalid)
        with patch('signal.pidfd_send_signal') as signal:
            code, text = self.cli('uninstall', ('y',))
            self.assertEqual(code, 8, text)
            signal.assert_not_called()
        self.assertIsNone(child.poll())
        atomic_json(state_path(self.layout), record)
        self.protected()

    def test_stop_timeout_and_signal_failure(self):
        from unittest.mock import patch
        from installer.common import LockBusy
        from installer.launcher import stop_verified_server
        self.install()
        child, record = self.launch()
        with patch('signal.pidfd_send_signal', side_effect=PermissionError('test failure')):
            with self.assertRaisesRegex(LockBusy, 'test failure'):
                stop_verified_server(self.layout, record)
        with patch('signal.pidfd_send_signal'), patch('select.poll') as poll:
            poll.return_value.poll.return_value = []
            with self.assertRaisesRegex(LockBusy, '10 seconds'):
                stop_verified_server(self.layout, record)
            poll.return_value.poll.assert_called_once_with(10000)
        self.assertIsNone(child.poll())
        self.assertFalse(self.layout.transaction.exists())
        self.protected()

    def test_plan_changed_and_lock_reacquired(self):
        from installer.install import install_preflight, load_active
        from installer.uninstall import plan, uninstall
        from installer.common import LockBusy
        self.install()
        self.write_payload('new')
        approved = install_preflight(self.layout, self.payload, self.allowed)
        targets = plan(self.layout)
        active = load_active(self.layout)
        changed = dict(active, version='changed')
        atomic_json(self.layout.info, changed)
        with self.assertRaisesRegex(ValueError, 'plan changed'):
            self.install(expected_plan=approved)
        with self.assertRaisesRegex(ValueError, 'plan changed'):
            uninstall(self.layout, confirmed=True, expected_targets=targets)
        atomic_json(self.layout.info, active)
        with exclusive_lock(self.layout.lock):
            with self.assertRaises(LockBusy):
                self.install(expected_plan=approved)
            with self.assertRaises(LockBusy):
                uninstall(self.layout, confirmed=True, expected_targets=targets)
        self.assertFalse(self.layout.transaction.exists())
        self.protected()

    def test_recovery_required_and_other_io_error(self):
        from installer.cli import Dialogue, manage
        import contextlib
        import io
        self.install()
        atomic_json(self.layout.transaction, {'phase': 'unfinished'})
        for operation in ('install', 'uninstall'):
            code, text = self.cli(operation, check=True)
            self.assertEqual(code, 10, text)
        self.layout.transaction.unlink()
        with contextlib.redirect_stderr(io.StringIO()) as output:
            def fail():
                raise BlockingIOError('unrelated I/O')
            self.assertEqual(manage(self.layout, Dialogue('en'), 'install', True, fail), 5)
            self.assertIn('unrelated I/O', output.getvalue())
        self.protected()

    def test_contention_immediately_after_approved_stop(self):
        import contextlib
        from unittest.mock import patch
        from installer.install import load_active
        from installer.launcher import stop_verified_server
        old = self.install()
        child, _ = self.launch()
        self.write_payload('new')
        with contextlib.ExitStack() as held:
            def stop_then_contend(layout, record):
                stop_verified_server(layout, record)
                held.enter_context(exclusive_lock(layout.lock))
            with patch('installer.cli.stop_verified_server', side_effect=stop_then_contend):
                code, text = self.cli('install', ('y',))
                self.assertEqual(code, 8, text)
                self.assertIn('Application stop confirmed.', text)
        child.wait(timeout=5)
        self.assertEqual(load_active(self.layout), old)
        self.assertFalse(self.layout.transaction.exists())
        self.protected()

    def test_self_location_check_explains_external_distribution(self):
        from installer.ownership import inventory
        old = self.install()
        before = inventory(self.home)
        external = self.payload
        self.payload = self.layout.generation(old['active_generation'])
        try:
            code, text = self.cli('uninstall', check=True, lang='ja')
            self.assertEqual(code, 5, text)
            self.assertIn('uninstall.sh', text)
            self.assertIn('ERROR [5]', text)
            self.assertEqual(inventory(self.home), before)
        finally:
            self.payload = external
        self.protected()
