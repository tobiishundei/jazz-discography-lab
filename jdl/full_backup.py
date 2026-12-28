"""One verified ZIP of every research asset: databases, images, HTML and dictionaries.

All database writers are reserved together, so the three databases show the same
moment. HTML files are read right after that. Originals are never changed, and
an archive gets its final name only after it has been read back and compared.
"""
from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import tempfile
import time
import zlib
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo

from jdl.album_research import backup as album_backup
from jdl.album_research.database import AlbumLibraryError, album_path
from jdl.album_research.database import transaction as album_transaction
from jdl.album_research.library import software_version
from jdl.media_research import MediaRepository, MediaResearchError
from jdl.media_research.artwork import all_asset_files
from jdl.media_research.backup import fingerprint as media_fingerprint
from jdl.media_research.bundle import build_bundle_locked
from jdl.media_research.database import transaction as media_transaction
from jdl.paths import validate_library_paths, validate_local_path
from jdl.personnel.role_dictionary import DictionaryError
from jdl.personnel.user_role_dictionary import read_dictionary_bytes
from jdl.storage import backup as core_backup
from jdl.storage.database import StorageError, connect_database

FORMAT = "jdl-full-backup"
VERSION = 1
PREFIX = "jdl-all-"
MANIFEST = "manifest.json"
PARTS = ("core", "media", "album", "html", "dictionaries")
MEDIA_NAME = "media-research/media-backup.zip"
ALBUM_NAME = "album-research/albums.sqlite3"
BLOCK = 1024 * 1024
SPARE = 16 * 1024 * 1024

_EXPECTED = (StorageError, MediaResearchError, AlbumLibraryError, DictionaryError, sqlite3.Error,
             OSError, ValueError, RuntimeError, BadZipFile, zlib.error, EOFError)


class FullBackupError(RuntimeError):
    """`code` names the part that failed, or "space" or "failed"."""

    def __init__(self, message, code="failed"):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class FullBackup:
    path: Path
    size: int
    skipped: tuple


@contextmanager
def _part(code):
    try:
        yield
    except FullBackupError:
        raise
    except _EXPECTED as exc:
        raise FullBackupError(f"Full backup failed: {code}", code) from exc


def _html_files(root):
    """Regular files as {archive name: path}, and the entries left out."""
    files, skipped = {}, []
    if not root.exists():
        return files, skipped

    def fail(error):
        raise error

    for folder, directories, names in os.walk(root, onerror=fail):
        directories.sort()
        for name in sorted(directories + names):
            path = Path(folder) / name
            relative = path.relative_to(root)
            if relative.parent == Path("archive") and name.startswith(".pending-"):
                continue  # an unfinished write, not a preserved original
            mode = path.lstat().st_mode
            if stat.S_ISDIR(mode):
                continue
            label = "html/" + relative.as_posix()
            try:
                label.encode("utf-8")
            except UnicodeEncodeError:
                skipped.append(ascii(label))
                continue
            if stat.S_ISREG(mode):
                files[label] = path
            else:  # links are not followed; their targets may be anywhere
                skipped.append(label)
    return files, skipped


def _dictionaries(paths):
    return {"dictionaries/user-roles.json": paths.user_role_dictionary_path,
            "dictionaries/user-modifiers.json": paths.user_modifier_dictionary_path}


def contents(paths):
    """What a backup would hold now, for display and the free space check."""
    def core():
        return [paths.database_path.stat().st_size]

    def media():
        path = MediaRepository(paths).path
        if not path.exists():
            return []
        with media_transaction(path) as db:
            return [path.stat().st_size, *(entry.size for entry in all_asset_files(db).values())]

    def album():
        path = album_path(paths)
        return [path.stat().st_size] if path.exists() else []

    def html():
        return [path.stat().st_size for path in _html_files(paths.html_root)[0].values()]

    def dictionaries():
        return [path.stat().st_size for path in _dictionaries(paths).values() if path.exists()]

    items = []
    for part, measure in zip(PARTS, (core, media, album, html, dictionaries)):
        try:
            sizes = measure()
            items.append(dict(part=part, state="present" if sizes else "absent",
                              files=len(sizes), size=sum(sizes)))
        except _EXPECTED:
            items.append(dict(part=part, state="error", files=0, size=0))
    total = sum(item["size"] for item in items)
    # Verified copies are staged beside the archive before it is complete.
    staged = sum(item["size"] for item in items if item["part"] in ("core", "media", "album"))
    media_size = next(item["size"] for item in items if item["part"] == "media")
    folder = paths.backup_root if paths.backup_root.exists() else paths.library_root
    try:
        free = shutil.disk_usage(folder).free
    except OSError:
        free = None
    required = total + staged + media_size + SPARE
    return dict(items=items, total=total, required=required, free=free,
                enough=free is None or free >= required)


@contextmanager
def _core_writer(path):
    with closing(connect_database(path, read_only=False)) as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            yield db
        finally:
            db.rollback()


def _rows(prints):
    return {table: count for table, count, _ in prints}


def _stage(paths, folder):
    """Copy everything but the HTML while no database can be written."""
    core_path, media_path, albums = paths.database_path, MediaRepository(paths).path, album_path(paths)
    staged, parts = {}, {part: {"state": "absent"} for part in PARTS}
    with ExitStack() as locks:
        with _part("core"):
            core = locks.enter_context(_core_writer(core_path))
        media = album = None
        with _part("media"):
            if media_path.exists():
                media = locks.enter_context(media_transaction(media_path, write=True))
        with _part("album"):
            if albums.exists():
                album = locks.enter_context(album_transaction(albums, write=True))
        with _part("core"):
            copy = folder / "core.sqlite3"
            core_backup.snapshot_locked(core_path, core, copy)
            staged["database/" + core_path.name] = copy
            parts["core"] = {"state": "present", "rows": _rows(core_backup.fingerprint(core))}
        with _part("media"):
            if media is not None:
                work = folder / "media"
                work.mkdir(mode=0o700)
                staged[MEDIA_NAME] = build_bundle_locked(media_path, media, work)
                parts["media"] = {"state": "present", "rows": _rows(media_fingerprint(media)),
                                  "images": len(all_asset_files(media))}
        with _part("album"):
            if album is not None:
                copy = folder / "albums.sqlite3"
                album_backup.snapshot_locked(albums, album, copy)
                staged[ALBUM_NAME] = copy
                parts["album"] = {"state": "present", "rows": _rows(album_backup.fingerprint(album))}
        with _part("dictionaries"):
            for name, path in _dictionaries(paths).items():
                raw = read_dictionary_bytes(path)
                if raw is not None:
                    copy = folder / path.name
                    copy.write_bytes(raw)
                    staged[name] = copy
                    parts["dictionaries"] = {"state": "present"}
    return staged, parts


def _add(archive, name, path):
    """Stream one file, recording exactly the bytes written."""
    digest, size = hashlib.sha256(), 0
    with path.open("rb") as stream:
        before = os.fstat(stream.fileno())
        year = time.localtime(before.st_mtime)[:6]
        info = ZipInfo(name, min(max(year, (1980, 1, 1, 0, 0, 0)), (2107, 12, 31, 23, 59, 58)))
        info.compress_type = ZIP_STORED if name == MEDIA_NAME else ZIP_DEFLATED
        info.external_attr = 0o600 << 16
        with archive.open(info, "w", force_zip64=True) as out:
            while block := stream.read(BLOCK):
                digest.update(block)
                size += len(block)
                out.write(block)
        after = os.fstat(stream.fileno())
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns) or size != after.st_size:
        raise FullBackupError(f"File changed while it was read: {name!r}", "html")
    return {"sha256": digest.hexdigest(), "size": size}


def verify_archive(path):
    """Read every member back and compare it with the manifest; return the manifest."""
    with ZipFile(path) as archive:
        names = archive.namelist()
        manifest = json.loads(archive.read(MANIFEST).decode("utf-8"))
        if manifest.get("format") != FORMAT or manifest.get("version") != VERSION:
            raise FullBackupError("Unsupported full backup")
        files = manifest["files"]
        if len(names) != len(set(names)) or set(names) != set(files) | {MANIFEST}:
            raise FullBackupError("Unexpected full backup members")
        for name, expected in files.items():
            digest, size = hashlib.sha256(), 0
            with archive.open(name) as stream:
                while block := stream.read(BLOCK):
                    digest.update(block)
                    size += len(block)
            if {"sha256": digest.hexdigest(), "size": size} != expected:
                raise FullBackupError(f"Full backup member differs: {name!r}")
    return manifest


def create_full_backup(paths):
    """Create one archive in the library's backups folder."""
    with _part("failed"):
        validate_library_paths(paths)
        if not contents(paths)["enough"]:
            raise FullBackupError("Not enough free space", "space")
        directory = paths.backup_root
        directory.mkdir(mode=0o700, exist_ok=True)
        validate_local_path(directory)
        now = datetime.now(timezone.utc)
        final = directory / f"{PREFIX}manual-{now.strftime('%Y%m%d-%H%M%S-%fZ')}.zip"
        with tempfile.TemporaryDirectory(prefix=".full-backup-", dir=directory) as tmp:
            folder = Path(tmp)
            staged, parts = _stage(paths, folder)
            with _part("html"):
                html, skipped = _html_files(paths.html_root)
            if html:
                parts["html"] = {"state": "present"}
            temporary = folder / "all.zip"
            records = {}
            with ZipFile(temporary, "x") as archive:
                for name, path in staged.items():
                    records[name] = _add(archive, name, path)
                with _part("html"):
                    for name, path in html.items():
                        records[name] = _add(archive, name, path)
                manifest = dict(format=FORMAT, version=VERSION, created_at=now.isoformat(timespec="seconds"),
                                software_version=software_version(), database_name=paths.database_path.name,
                                parts=parts, files=records, skipped=skipped)
                archive.writestr(MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=1).encode("utf-8"),
                                 compress_type=ZIP_DEFLATED)
            if verify_archive(temporary) != manifest:
                raise FullBackupError("Full backup manifest differs")
            temporary.chmod(0o600)
            with temporary.open("rb") as stream:
                os.fsync(stream.fileno())
            os.link(temporary, final)  # never replaces an existing backup
            return FullBackup(final, final.stat().st_size, tuple(skipped))
