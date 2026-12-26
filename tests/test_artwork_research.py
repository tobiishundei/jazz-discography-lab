"""Stage 12-C: synthetic static raster files, never real user data."""
from contextlib import closing
from io import BytesIO
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZIP_STORED

from PIL import Image
from jdl.paths import resolve_paths
from jdl.storage import initialize_database
from jdl.media_research import (ArtworkRepository, MediaRepository, MediaResearchError,
    connect_media, create_backup, restore_backup, create_media_bundle, restore_media_bundle)
from jdl.media_research.artwork import MAX_IMAGE_BYTES, asset_files


class ArtworkTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.paths = resolve_paths(library_root=self.root)
        initialize_database(self.paths.database_path)
        self.original_core = self.paths.database_path.read_bytes()
        self.media = MediaRepository(self.paths)
        self.art = ArtworkRepository(self.media)
        self.media.initialize()
        self.edition = self.media.create_edition("Test edition")
        self.other = self.media.create_edition("Other edition")
        self.image = self.make_image("test.png", "PNG", size=(900, 600))
        self.other_image = self.make_image("other.jpg", "JPEG", color=(50, 80, 120))

    def make_image(self, name, fmt, *, size=(100, 100), color=(10, 60, 90)):
        path = self.root / name
        with Image.new("RGB", size, color) as image:
            image.save(path, format=fmt)
        return path

    def asset_count(self):
        with closing(connect_media(self.media.path)) as db:
            return db.execute("SELECT count(*) FROM artwork_assets").fetchone()[0]

    def entries(self):
        with closing(connect_media(self.media.path)) as db:
            rows = db.execute("SELECT * FROM artwork_assets ORDER BY sha256")
            columns = [d[0] for d in rows.description]
            return [entry for r in rows for entry in asset_files(dict(zip(columns, r)))]

    def test_missing_storage_list_does_not_create(self):
        path = resolve_paths(library_root=self.root, database_path=self.root/"uninitialized.db")
        repo = MediaRepository(path)
        self.assertEqual(ArtworkRepository(repo).list_artworks(), [])
        self.assertFalse(repo.path.exists())

    def test_register_copy_thumbnail_and_provenance(self):
        before = self.image.read_bytes()
        artwork_id = self.art.register(self.image, edition_id=self.edition, primary=True,
                                       source="Personal collection", rights_note="User metadata")
        info = self.art.list_artworks()[0]
        self.assertEqual(info["asset_sha256"], hashlib.sha256(before).hexdigest())
        self.assertEqual(info["format"], "PNG")
        self.assertEqual((info["width"], info["height"]), (900,600))
        self.assertEqual(info["source"], "Personal collection")
        self.assertEqual(info["rights_note"], "User metadata")
        self.assertEqual(info["original_filename"], "test.png")
        self.assertEqual(info["is_primary"], 1)
        self.assertEqual(self.art.read_image(artwork_id, thumbnail=False), (before,"image/png"))
        thumbnail, mime = self.art.read_image(artwork_id)
        self.assertEqual(mime, "image/png")
        with Image.open(BytesIO(thumbnail)) as image:
            self.assertEqual(image.size,(384,256))
            self.assertFalse(image.getexif())
        self.assertEqual(self.image.read_bytes(), before)
        self.assertEqual(self.paths.database_path.read_bytes(), self.original_core)

    def test_formats_identified_by_bytes(self):
        for name, fmt, mime in (("looks.png","JPEG","image/jpeg"),("name.jpg","WEBP","image/webp")):
            with self.subTest(fmt=fmt):
                path = self.make_image(name,fmt)
                aid = self.art.register(path)
                self.assertEqual(self.art.read_image(aid,thumbnail=False)[1],mime)
        self.assertEqual(len(self.art.list_artworks(edition_id=None)),2)

    def test_transparency_preserved(self):
        path = self.root/"transparent.png"
        Image.new("RGBA",(20,20),(0,0,0,0)).save(path)
        aid = self.art.register(path)
        with Image.open(BytesIO(self.art.read_image(aid)[0])) as thumb:
            self.assertEqual(thumb.getpixel((0,0))[3],0)

    def test_primary_switch_and_move(self):
        a = self.art.register(self.image,edition_id=self.edition,primary=True)
        b = self.art.register(self.other_image,edition_id=self.edition,primary=True)
        self.assertEqual([row["artwork_id"] for row in self.art.list_artworks(edition_id=self.edition)],[b,a])
        self.assertEqual([row["is_primary"] for row in self.art.list_artworks(edition_id=self.edition)],[1,0])
        self.art.update(b,edition_id=self.other,primary=True,notes="Edited")
        self.assertEqual(self.art.list_artworks(edition_id=self.other)[0]["notes"],"Edited")
        self.art.update(b,edition_id=None)
        self.assertEqual(self.art.list_artworks(edition_id=None)[0]["is_primary"],0)
        with self.assertRaises(MediaResearchError):
            self.art.update(b,primary=True)
        with self.assertRaises(MediaResearchError):
            self.art.register(self.image,primary=True)

    def test_shared_copy_delete_and_cleanup(self):
        a = self.art.register(self.image,edition_id=self.edition)
        b = self.art.register(self.image,edition_id=self.other)
        self.assertEqual(self.asset_count(),1)
        before = self.entries()
        self.art.delete(a)
        self.assertEqual(self.asset_count(),1)
        self.assertEqual(self.art.purge_unused()["removed"],[])
        self.assertEqual(self.art.read_image(b,thumbnail=False)[0],self.image.read_bytes())
        self.art.delete(b)
        self.assertEqual(self.asset_count(),0)
        self.assertEqual(len(self.art.purge_unused()["removed"]),2)
        self.assertTrue(all(not (self.media.path.parent/e.relative).exists() for e in before))
        self.assertTrue(self.image.exists())

    def test_replace_preserves_other_references(self):
        a = self.art.register(self.image,edition_id=self.edition,primary=True,notes="retain")
        b = self.art.register(self.image,edition_id=self.other)
        self.art.replace_image(a,self.other_image)
        self.assertEqual(self.asset_count(),2)
        self.assertEqual(self.art.read_image(a,thumbnail=False)[0],self.other_image.read_bytes())
        self.assertEqual(self.art.read_image(b,thumbnail=False)[0],self.image.read_bytes())
        self.assertEqual(self.art.list_artworks(edition_id=self.edition)[0]["notes"],"retain")
        self.assertEqual(self.art.list_artworks(edition_id=self.edition)[0]["is_primary"],1)
        self.art.delete(b)
        self.assertEqual(self.asset_count(),1)

    def test_restrict_edition_delete(self):
        aid = self.art.register(self.image,edition_id=self.edition)
        with self.assertRaises(MediaResearchError):
            self.media.delete_edition(self.edition)
        self.art.delete(aid)
        self.media.delete_edition(self.edition)

    def test_invalid_images_and_symlinks(self):
        text = self.root/"fake.png"
        text.write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
        truncated = self.root/"bad.png"
        truncated.write_bytes(self.image.read_bytes()[:50])
        link = self.root/"link.png"
        link.symlink_to(self.image)
        large = self.root/"large.png"
        with large.open("wb") as stream:
            stream.truncate(MAX_IMAGE_BYTES+1)
        animated = self.root/"animated.webp"
        Image.new("RGB",(10,10),"black").save(animated,save_all=True,
            append_images=[Image.new("RGB",(10,10),"white")],duration=100,loop=0)
        for path in (text,truncated,link,large,animated):
            with self.subTest(path=path.name), self.assertRaises(MediaResearchError):
                self.art.register(path)
        self.assertEqual(self.art.list_artworks(),[])
        self.assertEqual(self.asset_count(),0)

    def test_dimension_cap(self):
        path = self.make_image("wide.png","PNG",size=(10001,1))
        with self.assertRaises(MediaResearchError):
            self.art.register(path)

    def test_pixel_cap(self):
        path = self.make_image("pixels.png","PNG",size=(5000,5000))
        with self.assertRaises(MediaResearchError):
            self.art.register(path)

    def test_managed_tamper_detected(self):
        aid = self.art.register(self.image)
        original = self.entries()[0]
        path = self.media.path.parent/original.relative
        path.write_bytes(b"tampered")
        with self.assertRaises(MediaResearchError):
            self.art.read_image(aid,thumbnail=False)
        with self.assertRaises(MediaResearchError):
            create_media_bundle(self.media.path)
        with self.assertRaises(MediaResearchError):
            self.art.register(self.image)

    def test_managed_symlink_rejected(self):
        root = self.media.path.parent/"artworks"
        outside = self.root/"outside"
        outside.mkdir()
        root.symlink_to(outside)
        with self.assertRaises(MediaResearchError):
            self.art.register(self.image)
        self.assertEqual(list(outside.iterdir()),[])
        self.assertEqual(self.asset_count(),0)

    def test_cleanup_ignores_unknown_and_symlink(self):
        aid = self.art.register(self.image)
        entry = self.entries()[0]
        directory = (self.media.path.parent/entry.relative).parent
        unknown = directory/"unknown.txt"
        unknown.write_text("keep")
        symlink = directory/("a"*64+".png")
        symlink.symlink_to(self.image)
        self.art.delete(aid)
        result = self.art.purge_unused()
        self.assertEqual(len(result["removed"]),2)
        self.assertEqual(len(result["skipped"]),2)
        self.assertTrue(unknown.exists())
        self.assertTrue(symlink.is_symlink())
        self.assertTrue(self.image.exists())

    def test_full_backup_restore_and_originals_untouched(self):
        original = self.image.read_bytes()
        before_core = self.paths.database_path.read_bytes()
        aid = self.art.register(self.image,edition_id=self.edition,primary=True)
        self.media.create_track("A",edition_id=self.edition)
        backup = create_media_bundle(self.media.path)
        with ZipFile(backup) as z:
            self.assertEqual(len(z.namelist()),4)
            self.assertIn("manifest.json",z.namelist())
            self.assertIn("media.sqlite3",z.namelist())
            self.assertEqual(z.testzip(),None)
        self.art.replace_image(aid,self.other_image)
        self.art.purge_unused()
        self.media.update_edition(self.edition,title="Changed")
        prior = restore_media_bundle(self.media.path,backup)
        self.assertEqual(self.art.read_image(aid,thumbnail=False)[0],original)
        self.assertEqual(self.media.list_editions()[0]["title"],"Test edition")
        self.assertEqual(self.image.read_bytes(),original)
        self.assertEqual(self.paths.database_path.read_bytes(),before_core)
        self.assertTrue(prior.exists())
        restore_media_bundle(self.media.path,prior)
        self.assertEqual(self.art.read_image(aid,thumbnail=False)[0],self.other_image.read_bytes())
        self.assertEqual(self.media.list_editions()[0]["title"],"Changed")

    def test_db_only_backup_refuses_artworks(self):
        old = create_backup(self.media.path)
        self.art.register(self.image)
        with self.assertRaises(MediaResearchError):
            create_backup(self.media.path)
        with self.assertRaises(MediaResearchError):
            restore_backup(self.media.path,old)
        self.assertEqual(len(self.art.list_artworks()),1)

    def rewrite(self, backup, callback):
        target = self.root/"modified.zip"
        with ZipFile(backup) as z, ZipFile(target,"w",compression=ZIP_STORED) as out:
            entries = {name:z.read(name) for name in z.namelist()}
            callback(entries)
            for name,data in entries.items():
                out.writestr(name,data)
        return target

    def test_bundle_traversal_member_rejected(self):
        self.art.register(self.image)
        backup = create_media_bundle(self.media.path)
        fake = self.rewrite(backup,lambda entries: entries.update({"../evil":b"evil"}))
        before = self.media.path.read_bytes()
        with self.assertRaises(MediaResearchError):
            restore_media_bundle(self.media.path,fake)
        self.assertEqual(self.media.path.read_bytes(),before)
        self.assertFalse((self.media.path.parent/"evil").exists())

    def test_bundle_hash_mismatch_rejected(self):
        self.art.register(self.image)
        backup = create_media_bundle(self.media.path)
        def change(entries):
            name = next(name for name in entries if name.startswith("artworks/originals"))
            entries[name] = b"X" * len(entries[name])
        fake = self.rewrite(backup,change)
        before = self.media.path.read_bytes()
        with self.assertRaises(MediaResearchError):
            restore_media_bundle(self.media.path,fake)
        self.assertEqual(self.media.path.read_bytes(),before)

    def test_bundle_missing_file_rejected(self):
        self.art.register(self.image)
        backup = create_media_bundle(self.media.path)
        def remove(entries):
            name = next(name for name in entries if name.startswith("artworks/thumbnails"))
            entries.pop(name)
        fake = self.rewrite(backup,remove)
        with self.assertRaises(MediaResearchError):
            restore_media_bundle(self.media.path,fake)
        self.assertEqual(len(self.art.list_artworks()),1)

    def test_bundle_restore_transaction_rollback(self):
        aid = self.art.register(self.image)
        backup = create_media_bundle(self.media.path)
        self.art.replace_image(aid,self.other_image)
        from jdl.media_research import bundle
        real = bundle._replace_rows
        def fail(target, source):
            real(target,source)
            raise MediaResearchError("Injected failure before DB commit")
        with patch.object(bundle,"_replace_rows",side_effect=fail):
            with self.assertRaises(MediaResearchError):
                restore_media_bundle(self.media.path,backup)
        self.assertEqual(self.art.read_image(aid,thumbnail=False)[0],self.other_image.read_bytes())

    def test_restore_into_initialized_empty_db(self):
        self.art.register(self.image,edition_id=self.edition)
        backup = create_media_bundle(self.media.path)
        paths = resolve_paths(library_root=self.root,database_path=self.root/"separate.db")
        other = MediaRepository(paths)
        other.initialize()
        restore_media_bundle(other.path,backup)
        art = ArtworkRepository(other)
        self.assertEqual(len(art.list_artworks()),1)
        self.assertEqual(art.read_image(1,thumbnail=False)[0],self.image.read_bytes())


if __name__ == "__main__":
    unittest.main()
