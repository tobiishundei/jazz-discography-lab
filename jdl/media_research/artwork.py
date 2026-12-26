"""Manually registered images; immutable managed copies and thumbnails."""
from dataclasses import dataclass
from io import BytesIO
import hashlib
import os
import re
from pathlib import Path
import stat
import struct
import tempfile
import warnings

from PIL import Image, ImageOps, ImageFile

from jdl.paths import validate_local_path
from .database import MediaResearchError, transaction
from .repository import _dicts, _now, _positive, _row, _text

MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_THUMB_BYTES = 1024 * 1024
MAX_DIMENSION = 10000
MAX_PIXELS = 24_000_000
THUMB_SIZE = 384
EXTENSIONS = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}
UNCHANGED = object()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def _sha(value):
    if (not isinstance(value, str) or len(value) != 64
            or any(c not in "0123456789abcdef" for c in value)):
        raise MediaResearchError("Invalid artwork digest")
    return value


def _read_file(path, limit):
    """Regular, bounded, non-symlink file. No original file mutation."""
    path = Path(path)
    try:
        validate_local_path(path)
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= limit:
                raise MediaResearchError("Invalid artwork file or size")
            data = stream.read(limit + 1)
            if len(data) != info.st_size or len(data) > limit:
                raise MediaResearchError("Artwork file changed or exceeded size limit")
            return data
    except (OSError, ValueError) as exc:
        raise MediaResearchError("Cannot read artwork file") from exc


def _inspect(data, *, thumbnail=False, make_thumbnail=False):
    """Decode, verify and load one static raster image; no SVG or animation."""
    if not data or len(data) > (MAX_THUMB_BYTES if thumbnail else MAX_IMAGE_BYTES):
        raise MediaResearchError("Artwork exceeds size limit")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            if ImageFile.LOAD_TRUNCATED_IMAGES:
                raise MediaResearchError("Unsafe image decoder configuration")
            with Image.open(BytesIO(data), formats=list(EXTENSIONS)) as image:
                fmt = image.format
                width, height = image.size
                if (fmt not in EXTENSIONS or not 0 < width <= MAX_DIMENSION
                        or not 0 < height <= MAX_DIMENSION or width * height > MAX_PIXELS
                        or getattr(image, "n_frames", 1) != 1):
                    raise MediaResearchError("Unsupported artwork format, animation or dimensions")
                if thumbnail and (fmt != "PNG" or max(width, height) > THUMB_SIZE):
                    raise MediaResearchError("Invalid managed thumbnail")
                image.verify()
            with Image.open(BytesIO(data), formats=list(EXTENSIONS)) as image:
                image.load()
                if not make_thumbnail:
                    return fmt, width, height, None
                oriented = ImageOps.exif_transpose(image)
                converted = oriented.convert("RGBA")
                converted.thumbnail((THUMB_SIZE, THUMB_SIZE), Image.Resampling.LANCZOS)
                # Do not propagate EXIF, source text or other metadata.
                clean = Image.new("RGBA", converted.size)
                clean.paste(converted)
                buffer = BytesIO()
                clean.save(buffer, format="PNG")
                thumb = buffer.getvalue()
                if len(thumb) > MAX_THUMB_BYTES:
                    raise MediaResearchError("Thumbnail exceeds size limit")
                return fmt, width, height, thumb
    except (OSError, ValueError, SyntaxError, OverflowError, struct.error, Image.DecompressionBombError,
            Image.DecompressionBombWarning) as exc:
        raise MediaResearchError("Invalid or unsafe raster image") from exc


@dataclass(frozen=True)
class AssetFile:
    relative: str
    sha256: str
    size: int
    limit: int


def asset_files(asset):
    original_sha = _sha(asset["sha256"])
    thumb_sha = _sha(asset["thumbnail_sha256"])
    try:
        extension = EXTENSIONS[asset["format"]]
    except KeyError as exc:
        raise MediaResearchError("Invalid artwork format") from exc
    return (AssetFile(f"artworks/originals/{original_sha}.{extension}", original_sha,
                      asset["byte_size"], MAX_IMAGE_BYTES),
            AssetFile(f"artworks/thumbnails/{thumb_sha}.png", thumb_sha,
                      asset["thumbnail_size"], MAX_THUMB_BYTES))


def all_asset_files(db):
    result = {}
    for asset in _dicts(db.execute("SELECT * FROM artwork_assets ORDER BY sha256")):
        for entry in asset_files(asset):
            if entry.relative in result and result[entry.relative] != entry:
                raise MediaResearchError("Conflicting artwork metadata")
            result[entry.relative] = entry
    return result


def read_managed(root, entry):
    data = _read_file(Path(root) / entry.relative, entry.limit)
    if len(data) != entry.size or digest(data) != entry.sha256:
        raise MediaResearchError("Managed artwork hash mismatch")
    return data


def check_asset(root, asset, *, decode=False):
    original, thumbnail = asset_files(asset)
    original_data = read_managed(root, original)
    thumb_data = read_managed(root, thumbnail)
    if decode:
        fmt, width, height, _ = _inspect(original_data)
        if (fmt, width, height) != (asset["format"], asset["width"], asset["height"]):
            raise MediaResearchError("Managed artwork metadata mismatch")
        _inspect(thumb_data, thumbnail=True)


def publish_file(root, entry, data):
    """Publish without replacement. A crash can leave an inert orphan, never a
    DB reference to an unpublished file. Caller holds the sidecar writer lock."""
    if len(data) != entry.size or len(data) > entry.limit or digest(data) != entry.sha256:
        raise MediaResearchError("Invalid managed artwork data")
    path = Path(root) / entry.relative
    try:
        validate_local_path(path)
        path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        validate_local_path(path)
        if path.exists():
            read_managed(root, entry)
            return
        fd, temporary = tempfile.mkstemp(prefix=".image-", dir=path.parent)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                os.link(temporary, path)
            except FileExistsError:
                read_managed(root, entry)
            # Ensure the directory entry is durable before committing the DB.
            for directory in (path.parent, path.parent.parent, Path(root)):
                directory_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(directory_fd)
                finally:
                    os.close(directory_fd)
        finally:
            Path(temporary).unlink(missing_ok=True)
    except (OSError, ValueError) as exc:
        raise MediaResearchError("Cannot publish managed artwork") from exc


class ArtworkRepository:
    """Artwork CRUD for exactly one independent media DB."""
    def __init__(self, media_repository):
        self.path = media_repository.path
        self.root = self.path.parent

    def list_artworks(self, *, edition_id=UNCHANGED):
        validate_local_path(self.path)
        if not self.path.exists():
            return []
        with transaction(self.path) as db:
            query = """SELECT a.*,b.format,b.byte_size,b.width,b.height,
                       b.thumbnail_sha256,b.thumbnail_size
                       FROM artworks a JOIN artwork_assets b ON b.sha256=a.asset_sha256"""
            args = ()
            if edition_id is None:
                query += " WHERE a.edition_id IS NULL"
            elif edition_id is not UNCHANGED:
                query += " WHERE a.edition_id=?"
                args = (_positive(edition_id),)
            return _dicts(db.execute(query + " ORDER BY a.is_primary DESC,a.artwork_id", args))

    def _set_primary(self, db, artwork_id, edition_id, primary):
        if type(primary) is not bool or (primary and edition_id is None):
            raise MediaResearchError("Primary artwork requires an edition")
        if primary:
            db.execute("UPDATE artworks SET is_primary=0,updated_at=? WHERE edition_id=? AND artwork_id<>? AND is_primary=1",
                       (_now(), edition_id, artwork_id))
        db.execute("UPDATE artworks SET is_primary=?,updated_at=? WHERE artwork_id=?",
                   (int(primary), _now(), artwork_id))

    def _register_asset(self, db, data):
        fmt, width, height, thumb = _inspect(data, make_thumbnail=True)
        sha = digest(data)
        rows = _dicts(db.execute("SELECT * FROM artwork_assets WHERE sha256=?", (sha,)))
        if rows:
            # Same source bytes share one physical asset, including thumbnail.
            check_asset(self.root, rows[0])
            return sha
        asset = dict(sha256=sha, format=fmt, byte_size=len(data), width=width, height=height,
                     thumbnail_sha256=digest(thumb), thumbnail_size=len(thumb))
        original, thumbnail = asset_files(asset)
        publish_file(self.root, original, data)
        publish_file(self.root, thumbnail, thumb)
        db.execute("INSERT INTO artwork_assets VALUES(?,?,?,?,?,?,?)", tuple(asset.values()))
        return sha

    def register(self, original_path, *, edition_id=None, primary=False, source=None, rights_note=None, notes=None):
        original_path = Path(original_path)
        data = _read_file(original_path, MAX_IMAGE_BYTES)
        # The filename is metadata only; no original path is retained or used for serving.
        name = _text(original_path.name, required=True, limit=255)
        edition_id = _positive(edition_id, optional=True)
        source, rights_note, notes = map(_text, (source, rights_note, notes))
        if type(primary) is not bool or (primary and edition_id is None):
            raise MediaResearchError("Primary artwork requires an edition")
        with transaction(self.path, write=True) as db:
            if edition_id is not None:
                _row(db, "editions", "edition_id", edition_id)
            sha = self._register_asset(db, data)
            stamp = _now()
            artwork_id = db.execute("INSERT INTO artworks (edition_id,asset_sha256,is_primary,source,rights_note,notes,original_filename,created_at,updated_at) VALUES(?,?,0,?,?,?,?,?,?)",
                (edition_id, sha, source, rights_note, notes, name, stamp, stamp)).lastrowid
            self._set_primary(db, artwork_id, edition_id, primary)
            return artwork_id

    def update(self, artwork_id, *, edition_id=UNCHANGED, primary=UNCHANGED, source=UNCHANGED,
               rights_note=UNCHANGED, notes=UNCHANGED):
        with transaction(self.path, write=True) as db:
            prior = _row(db, "artworks", "artwork_id", artwork_id)
            edition = prior["edition_id"] if edition_id is UNCHANGED else _positive(edition_id, optional=True)
            if edition is not None:
                _row(db, "editions", "edition_id", edition)
            selected = (bool(prior["is_primary"]) if edition == prior["edition_id"] else False) if primary is UNCHANGED else primary
            values = [prior[key] if value is UNCHANGED else _text(value)
                      for key, value in (("source", source), ("rights_note", rights_note), ("notes", notes))]
            db.execute("UPDATE artworks SET edition_id=?,is_primary=0,source=?,rights_note=?,notes=?,updated_at=? WHERE artwork_id=?",
                       (edition, *values, _now(), artwork_id))
            self._set_primary(db, artwork_id, edition, selected)

    def replace_image(self, artwork_id, original_path):
        """Keep registration metadata; change only the managed-copy reference."""
        original_path = Path(original_path)
        data = _read_file(original_path, MAX_IMAGE_BYTES)
        name = _text(original_path.name, required=True, limit=255)
        with transaction(self.path, write=True) as db:
            prior = _row(db, "artworks", "artwork_id", artwork_id)
            sha = self._register_asset(db, data)
            db.execute("UPDATE artworks SET asset_sha256=?,original_filename=?,updated_at=? WHERE artwork_id=?",
                       (sha, name, _now(), artwork_id))
            self._forget_unused(db, prior["asset_sha256"])

    @staticmethod
    def _forget_unused(db, sha):
        # Retain unindexed immutable files as crash-safe orphans, not DB assets.
        db.execute("DELETE FROM artwork_assets WHERE sha256=? AND NOT EXISTS(SELECT 1 FROM artworks WHERE asset_sha256=?)",
                   (sha, sha))

    def delete(self, artwork_id):
        """Remove registration, never the user's original or another registration."""
        with transaction(self.path, write=True) as db:
            row = _row(db, "artworks", "artwork_id", artwork_id)
            db.execute("DELETE FROM artworks WHERE artwork_id=?", (artwork_id,))
            self._forget_unused(db, row["asset_sha256"])

    def purge_unused(self):
        """Explicit cleanup of verified unreferenced managed files only.

        Do not scan other directories. Unknown, modified, symlink or hardlinked
        files are reported, never removed. Active shared references are kept.
        """
        removed, skipped = [], []
        with transaction(self.path, write=True) as db:
            active = all_asset_files(db)
            for folder, pattern, limit in (
                    ("originals", r"([0-9a-f]{64})\.(jpg|png|webp)", MAX_IMAGE_BYTES),
                    ("thumbnails", r"([0-9a-f]{64})\.png", MAX_THUMB_BYTES)):
                directory = self.root / "artworks" / folder
                validate_local_path(directory)
                if not directory.exists():
                    continue
                if not directory.is_dir():
                    raise MediaResearchError("Invalid artwork storage directory")
                for path in sorted(directory.iterdir()):
                    relative = path.relative_to(self.root).as_posix()
                    if relative in active:
                        continue
                    match = re.fullmatch(pattern, path.name)
                    try:
                        if (not match or path.is_symlink() or not path.is_file()
                                or path.stat().st_nlink != 1
                                or digest(_read_file(path, limit)) != match.group(1)):
                            skipped.append(relative)
                            continue
                        path.unlink()
                        removed.append(relative)
                    except (OSError, ValueError, MediaResearchError):
                        skipped.append(relative)
        return {"removed": removed, "skipped": skipped}

    def read_image(self, artwork_id, *, thumbnail=True):
        """Return verified bytes plus MIME type. No arbitrary filesystem path."""
        with transaction(self.path) as db:
            row = _row(db, "artworks", "artwork_id", artwork_id)
            asset = _row_for_sha(db, row["asset_sha256"])
            original, thumb = asset_files(asset)
            return (read_managed(self.root, thumb if thumbnail else original),
                    "image/png" if thumbnail else "image/" + {"JPEG":"jpeg","PNG":"png","WEBP":"webp"}[asset["format"]])


def _row_for_sha(db, sha):
    rows = _dicts(db.execute("SELECT * FROM artwork_assets WHERE sha256=?", (_sha(sha),)))
    if len(rows) != 1:
        raise MediaResearchError("Artwork asset unavailable")
    return rows[0]
