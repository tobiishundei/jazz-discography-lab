"""Verified complete media backup: DB plus referenced immutable artwork files.

The core DB, source materials, original images and audio are never included.
Restoration stages files before one target DB transaction. Unreferenced managed
files may remain after failure or restoration; they are not served or backed up.
"""
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile
import zlib
from zipfile import ZipFile, ZIP_STORED, BadZipFile

from jdl.paths import validate_local_path
from .artwork import all_asset_files, check_asset, publish_file, read_managed
from .backup import _replace_rows, _snapshot_locked
from .database import MediaResearchError, connect_media, transaction, upgrade_media, validate
from .repository import _dicts

DB_NAME = "media.sqlite3"
MANIFEST = "manifest.json"
BUNDLE_VERSION = 1
MAX_DB = 512 * 1024 * 1024
MAX_MANIFEST = 8 * 1024 * 1024
MAX_FILES = 10000
MAX_TOTAL = 4 * 1024 * 1024 * 1024


def _hash_file(path, limit):
    h = hashlib.sha256()
    size = 0
    with Path(path).open("rb") as stream:
        while block := stream.read(1024 * 1024):
            size += len(block)
            if size > limit:
                raise MediaResearchError("Bundle file exceeds size limit")
            h.update(block)
    return {"sha256": h.hexdigest(), "size": size}


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise MediaResearchError("Duplicate manifest key")
        result[key] = value
    return result


def _check_total(records):
    if len(records) + 1 > MAX_FILES or sum(r["size"] for r in records.values()) > MAX_TOTAL:
        raise MediaResearchError("Media bundle exceeds total size limit")


def build_bundle_locked(path, db, tmp):
    """Build a verified, synced archive in tmp; the caller holds BEGIN IMMEDIATE."""
    files = all_asset_files(db)
    if len(files) + 2 > MAX_FILES:
        raise MediaResearchError("Too many artwork files")
    snapshot = tmp / DB_NAME
    _snapshot_locked(path, db, snapshot)
    records = {DB_NAME: _hash_file(snapshot, MAX_DB)}
    records.update({name: {"sha256": e.sha256, "size": e.size}
                    for name, e in files.items()})
    _check_total(records)
    manifest = json.dumps({"version": BUNDLE_VERSION, "files": records},
                          ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if len(manifest) > MAX_MANIFEST:
        raise MediaResearchError("Media bundle manifest exceeds size limit")
    archive = tmp / "bundle.zip"
    # JPEG, PNG and WEBP are already compressed; no nested archives.
    with ZipFile(archive, "w", compression=ZIP_STORED) as z:
        z.write(snapshot, DB_NAME)
        for name, entry in sorted(files.items()):
            z.writestr(name, read_managed(path.parent, entry))
        z.writestr(MANIFEST, manifest)
    with ZipFile(archive) as z:
        if z.testzip() is not None or set(z.namelist()) != set(records) | {MANIFEST}:
            raise MediaResearchError("Failed to verify created media bundle")
    with archive.open("rb") as stream:
        os.fsync(stream.fileno())
    return archive


def _bundle_locked(path, db, *, reason):
    """Caller holds a clean BEGIN IMMEDIATE, including asset writes."""
    directory = path.parent / "backups"
    validate_local_path(directory)
    directory.mkdir(mode=0o700, exist_ok=True)
    validate_local_path(directory)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%fZ")
    final = directory / f"media-{reason}-{stamp}.zip"
    with tempfile.TemporaryDirectory(prefix=".bundle-", dir=directory) as tmp:
        archive = build_bundle_locked(path, db, Path(tmp))
        os.link(archive, final)
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        return final


def create_media_bundle(path):
    """Create a complete independent media backup."""
    path = Path(path)
    with transaction(path, write=True) as db:
        return _bundle_locked(path, db, reason="manual")


def _entry_info(z, name, limit):
    try:
        item = z.getinfo(name)
    except KeyError as exc:
        raise MediaResearchError("Missing media bundle member") from exc
    mode = item.external_attr >> 16
    if (item.is_dir() or stat.S_ISLNK(mode) or item.flag_bits & 1
            or not 0 < item.file_size <= limit):
        raise MediaResearchError("Invalid media bundle member")
    return item


def _extract_verified(z, name, destination, expected, limit):
    info = _entry_info(z, name, limit)
    if info.file_size != expected["size"]:
        raise MediaResearchError("Media bundle size mismatch")
    h = hashlib.sha256()
    size = 0
    destination.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    with z.open(info) as stream, destination.open("xb") as out:
        while block := stream.read(1024 * 1024):
            size += len(block)
            if size > info.file_size or size > limit:
                raise MediaResearchError("Media bundle member exceeds size limit")
            h.update(block)
            out.write(block)
    if size != expected["size"] or h.hexdigest() != expected["sha256"]:
        raise MediaResearchError("Media bundle member hash mismatch")


def _stage_bundle(bundle, directory):
    """Only known names derived from a validated DB are ever written."""
    try:
        validate_local_path(bundle)
        if not bundle.is_file() or bundle.stat().st_size > MAX_TOTAL + MAX_MANIFEST + 32*1024*1024:
            raise MediaResearchError("Not a regular media bundle")
        with ZipFile(bundle) as z:
            names = z.namelist()
            if len(names) > MAX_FILES or len(set(names)) != len(names):
                raise MediaResearchError("Unexpected or duplicate media bundle members")
            manifest_info = _entry_info(z, MANIFEST, MAX_MANIFEST)
            content = z.read(manifest_info)
            manifest = json.loads(content.decode("utf-8"), object_pairs_hook=_unique_object)
            if (not isinstance(manifest, dict) or set(manifest) != {"version", "files"}
                    or type(manifest["version"]) is not int or manifest["version"] != BUNDLE_VERSION
                    or not isinstance(manifest["files"], dict)):
                raise MediaResearchError("Unsupported media bundle manifest")
            records = manifest["files"]
            if set(names) != set(records) | {MANIFEST} or MANIFEST in records or DB_NAME not in records:
                raise MediaResearchError("Unexpected media bundle member set")
            for value in records.values():
                if (not isinstance(value, dict) or set(value) != {"size", "sha256"}
                        or type(value["size"]) is not int or not 0 < value["size"] <= MAX_DB
                        or not isinstance(value["sha256"], str) or len(value["sha256"]) != 64
                        or any(c not in "0123456789abcdef" for c in value["sha256"])):
                    raise MediaResearchError("Invalid media bundle entry metadata")
            _check_total(records)
            staged_db = directory / DB_NAME
            _extract_verified(z, DB_NAME, staged_db, records[DB_NAME], MAX_DB)
            upgrade_media(staged_db, keep_original=False)  # backups made by older versions
            with closing(connect_media(staged_db)) as db:
                validate(db, full=True)
                files = all_asset_files(db)
                if set(records) != set(files) | {DB_NAME}:
                    raise MediaResearchError("Media bundle does not match DB artwork records")
                for name, entry in files.items():
                    expected = {"sha256": entry.sha256, "size": entry.size}
                    if records[name] != expected:
                        raise MediaResearchError("Media bundle artwork metadata mismatch")
                    _extract_verified(z, name, directory / name, expected, entry.limit)
                for asset in _dicts(db.execute("SELECT * FROM artwork_assets")):
                    check_asset(directory, asset, decode=True)
            return staged_db
    except (OSError, ValueError, RuntimeError, BadZipFile, UnicodeError, KeyError, TypeError, EOFError, zlib.error) as exc:
        if isinstance(exc, MediaResearchError):
            raise
        raise MediaResearchError("Cannot validate media bundle") from exc


def restore_media_bundle(path, bundle_path):
    """Restore into an existing initialized media DB, with verified prior ZIP.

    Stop JDL before recovery. Never overwrites or removes a managed image.
    An unsuccessful DB transaction leaves all prior references intact.
    """
    path, bundle_path = Path(path), Path(bundle_path)
    validate_local_path(path)
    validate_local_path(bundle_path)
    with tempfile.TemporaryDirectory(prefix=".media-restore-", dir=path.parent) as tmp:
        root = Path(tmp)
        staged_db = _stage_bundle(bundle_path, root)
        with closing(connect_media(staged_db)) as source:
            source.execute("BEGIN")
            with transaction(path, write=True) as target:
                prior = _bundle_locked(path, target, reason="before-restore")
                for entry in all_asset_files(source).values():
                    publish_file(path.parent, entry, read_managed(root, entry))
                _replace_rows(target, source)
                return prior
