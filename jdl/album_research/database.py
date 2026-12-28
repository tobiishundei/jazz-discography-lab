"""Independent album storage; never writes the core or media databases."""
from contextlib import closing, contextmanager
import os
from pathlib import Path
import sqlite3

from jdl.paths import validate_local_path

APPLICATION_ID = 0x4A444C41
SCHEMA_VERSION = 1
SCHEMA_PATH = Path(__file__).with_name("schema.sql")
# Each table with the key that orders its rows, parents before children.
TABLES = {"album_sources": "album_source_id", "album_analyses": "analysis_id",
          "albums": "analysis_id, anchor", "album_checks": "check_id",
          "album_recording_links": "check_id, anchor, session_number, position_in_table"}


class AlbumLibraryError(RuntimeError):
    """An album library operation could not be completed safely."""

    def __init__(self, message, code="failed"):
        super().__init__(message)
        self.code = code


def album_path(paths):
    """Scope the album database to the selected core filename in its library."""
    core, root = Path(paths.database_path), Path(paths.library_root)
    if core.parent != root:
        raise AlbumLibraryError("Core database must be directly in its library")
    directory = root / "album-research"
    if core.name != "jazz-discography-lab.sqlite3":
        directory = directory / "by-database" / core.name
    return directory / "albums.sqlite3"


def _safe_file(path):
    path = Path(path)
    validate_local_path(path)
    if path.exists() and not path.is_file():
        raise AlbumLibraryError("Not a regular database file")
    for suffix in ("-journal", "-wal", "-shm"):
        validate_local_path(Path(str(path) + suffix))
    return path


def _open(path, mode):
    db = sqlite3.connect(path.as_uri() + "?mode=" + mode, uri=True, isolation_level=None, timeout=5.0)
    try:
        for pragma in ("foreign_keys=ON", "busy_timeout=5000", "synchronous=FULL"):
            db.execute("PRAGMA " + pragma)
        if db.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
            raise AlbumLibraryError("Foreign keys unavailable")
        return db
    except BaseException:
        db.close()
        raise


def _signature(db):
    return db.execute("SELECT type, name, tbl_name, sql FROM sqlite_schema "
                      "WHERE name NOT GLOB 'sqlite_*' ORDER BY type, name").fetchall()


def validate(db, *, full=False):
    for pragma, expected in (("application_id", APPLICATION_ID), ("user_version", SCHEMA_VERSION),
                             ("encoding", "UTF-8"), ("journal_mode", "delete")):
        if db.execute("PRAGMA " + pragma).fetchone()[0] != expected:
            raise AlbumLibraryError("Unexpected album database " + pragma)
    with closing(sqlite3.connect(":memory:")) as reference:
        reference.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        if _signature(db) != _signature(reference):
            raise AlbumLibraryError("Unexpected album database schema")
    if full:
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise AlbumLibraryError("Album database integrity check failed")
        if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise AlbumLibraryError("Album database foreign key check failed")


def connect_albums(path, *, read_only=True):
    """Open an existing validated database. Caller closes it; never creates one."""
    db = None
    try:
        db = _open(_safe_file(path), "ro" if read_only else "rw")
        validate(db, full=not read_only)
        return db
    except BaseException as exc:
        if db is not None:
            db.close()
        if isinstance(exc, (sqlite3.Error, OSError, ValueError)):
            raise AlbumLibraryError("Cannot open album database") from exc
        raise


def initialize_albums(path):
    """Create, or validate what exists; never replace an existing file."""
    try:
        path = _safe_file(path)
        path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        _safe_file(path)
        try:
            os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
        except FileExistsError:
            with closing(connect_albums(path)):
                return False
        with closing(_open(path, "rw")) as db:
            db.execute("PRAGMA encoding='UTF-8'")
            db.execute("PRAGMA journal_mode=DELETE")
            db.executescript("BEGIN IMMEDIATE;\n" + SCHEMA_PATH.read_text(encoding="utf-8") + "\nCOMMIT;")
            validate(db, full=True)
        return True
    except (sqlite3.Error, OSError, ValueError) as exc:
        raise AlbumLibraryError("Cannot initialize album database") from exc


@contextmanager
def transaction(path, *, write=False):
    """One consistent transaction; every failure rolls back completely."""
    with closing(connect_albums(path, read_only=not write)) as db:
        try:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            if write:
                db.commit()
            else:
                db.rollback()
        except BaseException as exc:
            if db.in_transaction:
                db.rollback()
            if isinstance(exc, (sqlite3.Error, OSError)):
                raise AlbumLibraryError("Album database operation failed") from exc
            raise
