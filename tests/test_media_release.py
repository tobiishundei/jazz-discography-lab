"""Release coverage and the explicit offline media restore entry point."""
import contextlib
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

from PIL import Image

from development.tools.build_user_distribution import safe_name
from installer.allowed import ALLOWED
from jdl.media_research import ArtworkRepository, MediaRepository, create_media_bundle
from jdl.media_research.__main__ import main
from jdl.paths import resolve_paths
from jdl.storage import initialize_database


class DistributionTests(unittest.TestCase):
    def test_media_runtime_coverage(self):
        root = Path(__file__).resolve().parents[1]
        manifest = json.loads((root / "development/distribution/user-manifest.json").read_text())
        listed = {row["path"] for row in manifest["files"]}
        self.assertEqual(listed, ALLOWED)
        self.assertEqual(len(listed), len(manifest["files"]))
        needed = {p.relative_to(root).as_posix() for p in (root / "jdl/media_research").iterdir()
                  if p.suffix in (".py", ".sql")}
        self.assertTrue(needed <= listed)
        self.assertIn("jdl/web/media_views.py", listed)
        for name in listed:
            self.assertTrue((root / name).is_file(), name)
            safe_name(name)
        for name in ("library/media-research/media.sqlite3", "jdl/media_research/cover.png",
                     "tests/test_media_release.py", "development/tools/media_demo.py"):
            with self.assertRaises(ValueError):
                safe_name(name)


class OfflineRestoreTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.paths = resolve_paths(library_root=self.root)
        initialize_database(self.paths.database_path)
        self.core = self.paths.database_path.read_bytes()
        self.repo = MediaRepository(self.paths)
        self.repo.initialize()
        self.edition = self.repo.create_edition("Synthetic original")
        image = self.root / "image.png"
        Image.new("RGB", (16, 16), "navy").save(image)
        self.image = image
        self.artwork = ArtworkRepository(self.repo).register(image, edition_id=self.edition, primary=True)
        self.bundle = create_media_bundle(self.repo.path)
        self.repo.update_edition(self.edition, title="Modified")

    def run_restore(self, bundle, db=None):
        output = StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            result = main(["--db", str(db or self.paths.database_path),
                           "--backup", str(bundle), "--confirm", "RESTORE"])
        return result, output.getvalue()

    def test_restore_bundle_preserves_core_and_prior_backup(self):
        initial = self.image.read_bytes()
        code, output = self.run_restore(self.bundle)
        self.assertEqual(code, 0, output)
        self.assertIn("Media restore PASS", output)
        self.assertEqual(self.repo.list_editions()[0]["title"], "Synthetic original")
        self.assertEqual(self.image.read_bytes(), initial)
        self.assertEqual(self.paths.database_path.read_bytes(), self.core)
        self.assertEqual(len(list((self.repo.path.parent / "backups").glob("media-before-restore-*.zip"))), 1)

    def test_invalid_zip_does_not_change_research(self):
        broken = self.root / "broken.zip"
        with ZipFile(broken, "w") as archive:
            archive.writestr("bad", b"not a media bundle")
        before = self.repo.path.read_bytes()
        code, text = self.run_restore(broken)
        self.assertEqual(code, 1, text)
        self.assertEqual(self.repo.path.read_bytes(), before)
        self.assertEqual(self.paths.database_path.read_bytes(), self.core)

    def test_missing_destination_core_not_initialized(self):
        missing = self.root / "unknown.sqlite3"
        code, text = self.run_restore(self.bundle, db=missing)
        self.assertEqual(code, 1, text)
        self.assertFalse(missing.exists())
        self.assertFalse((self.root / "media-research/by-database").exists())

    def test_confirmation_required(self):
        with contextlib.redirect_stderr(StringIO()), self.assertRaises(SystemExit) as ctx:
            main(["--db", str(self.paths.database_path), "--backup", str(self.bundle)])
        self.assertEqual(ctx.exception.code, 2)
        self.assertEqual(self.repo.list_editions()[0]["title"], "Modified")


if __name__ == "__main__":
    unittest.main()
