"""Independent media research storage; never writes the core database."""
from contextlib import closing, contextmanager
from pathlib import Path
import os
import sqlite3

from jdl.paths import validate_local_path

APPLICATION_ID = 0x4A444D31
SCHEMA_VERSION = 1
SCHEMA_PATH = Path(__file__).with_name("schema.sql")
TABLES = ("recording_references", "editions", "edition_tracks", "media_sources",
          "recording_media_links", "artwork_assets", "artworks")


class MediaResearchError(RuntimeError):
    """A media research operation could not be completed safely."""


def media_path(paths):
    """Scope the sidecar to the selected core filename within its library."""
    core = Path(paths.database_path)
    root = Path(paths.library_root)
    if core.parent != root:
        raise MediaResearchError("Core database must be directly in its library")
    validate_local_path(core)
    directory = root / "media-research"
    if core.name != "jazz-discography-lab.sqlite3":
        directory = directory / "by-database" / core.name
    path = directory / "media.sqlite3"
    validate_local_path(path)
    return path


def _safe_file(path):
    path = Path(path)
    validate_local_path(path)
    if path.exists() and not path.is_file():
        raise MediaResearchError("Not a regular database file")
    # DELETE mode must not be confused with a foreign WAL database.
    for suffix in ("-journal", "-wal", "-shm"):
        validate_local_path(Path(str(path) + suffix))
    return path


def _connect(path, mode):
    db = sqlite3.connect(path.as_uri() + "?mode=" + mode, uri=True,
                         isolation_level=None, timeout=5.0)
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA busy_timeout=5000")
        db.execute("PRAGMA synchronous=FULL")
        if db.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
            raise MediaResearchError("Foreign keys unavailable")
        return db
    except BaseException:
        db.close()
        raise


def _signature(db):
    return db.execute(
        "SELECT type,name,tbl_name,sql FROM sqlite_schema "
        "WHERE name NOT GLOB 'sqlite_*' ORDER BY type,name"
    ).fetchall()


def validate(db, *, full=False):
    for pragma, expected in (("application_id", APPLICATION_ID),
                             ("user_version", SCHEMA_VERSION),
                             ("encoding", "UTF-8"), ("journal_mode", "delete")):
        if db.execute("PRAGMA " + pragma).fetchone()[0] != expected:
            raise MediaResearchError("Unexpected media database " + pragma)
    with closing(sqlite3.connect(":memory:")) as reference:
        reference.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        if _signature(db) != _signature(reference):
            raise MediaResearchError("Unexpected media database schema")
    if db.execute("PRAGMA " + ("integrity_check" if full else "quick_check")).fetchall() != [("ok",)]:
        raise MediaResearchError("Media database integrity check failed")
    if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise MediaResearchError("Media database foreign key check failed")


def connect_media(path, *, read_only=True):
    """Open an existing validated DB. Caller closes it; never creates one."""
    db = None
    try:
        db = _connect(_safe_file(path), "ro" if read_only else "rw")
        validate(db)
        return db
    except BaseException as exc:
        if db is not None:
            db.close()
        if isinstance(exc, (sqlite3.Error, OSError, ValueError)):
            raise MediaResearchError("Cannot open media database") from exc
        raise


def initialize_media(path):
    """Explicitly initialize or validate; never replace an existing file."""
    try:
        path = _safe_file(path)
        path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        _safe_file(path)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            os.close(fd)
        except FileExistsError:
            with closing(connect_media(path)):
                return False
        with closing(_connect(path, "rw")) as db:
            db.execute("PRAGMA encoding='UTF-8'")
            db.execute("PRAGMA journal_mode=DELETE")
            db.executescript("BEGIN IMMEDIATE;\n" + SCHEMA_PATH.read_text(encoding="utf-8") + "\nCOMMIT;")
            validate(db)
        return True
    except (sqlite3.Error, OSError, ValueError) as exc:
        raise MediaResearchError("Cannot initialize media database") from exc


@contextmanager
def transaction(path, *, write=False):
    """Rollback a failed operation; always close the connection."""
    with closing(connect_media(path, read_only=not write)) as db:
        try:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            db.commit()
        except sqlite3.Error as exc:
            db.rollback()
            raise MediaResearchError("Media database operation failed") from exc
        except BaseException:
            db.rollback()
            raise
