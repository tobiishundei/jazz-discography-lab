import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class StorageCLITests(unittest.TestCase):
    def test_init_status_and_errors(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'db'
            def run(*args):
                return subprocess.run([sys.executable, '-m', 'jdl.storage', '--db', str(path), '--json', *args], capture_output=True, text=True)
            self.assertEqual(run('status').returncode, 3)
            self.assertFalse(path.exists())
            self.assertEqual(run('init').returncode, 0)
            result = run('status')
            self.assertEqual(result.returncode, 0)
            self.assertEqual(json.loads(result.stdout)['counts']['source_documents'], 0)
            self.assertEqual(run('import', str(path.parent/'missing')).returncode, 1)
            self.assertEqual(run('activate').returncode, 2)

    def test_human_output(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'db'
            def run(*args):
                return subprocess.run([sys.executable, '-m', 'jdl.storage', '--db', str(path), *args], capture_output=True, text=True)
            self.assertIn('PASS: init', run('init').stdout)
            self.assertIn('SKIP: init', run('init').stdout)
            self.assertIn('sources: 0 record(s)', run('sources').stdout)
            result = run('import', str(path.parent/'missing'))
            self.assertEqual(result.returncode, 1)
            self.assertIn('REJECT: rejected_invalid', result.stdout)
