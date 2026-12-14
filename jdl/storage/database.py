"""Local SQLite initialization and validated connections."""
import sqlite3
from pathlib import Path

APPLICATION_ID = 0x4A444C31
SCHEMA_VERSION = 2
SCHEMA_PATH = Path(__file__).with_name("schema.sql")


class StorageError(RuntimeError):
    """Database initialization or compatibility failure."""


def _schema_signature(connection):
    return connection.execute(
        "SELECT type, name, tbl_name, sql FROM sqlite_schema "
        "WHERE name NOT GLOB 'sqlite_*' ORDER BY type, name"
    ).fetchall()


def _validate(connection, *, version=SCHEMA_VERSION, schema_path=SCHEMA_PATH):
    if connection.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID:
        raise StorageError("Unexpected application ID")
    if connection.execute("PRAGMA user_version").fetchone()[0] != version:
        raise StorageError("Unsupported database schema version")
    if connection.execute("PRAGMA encoding").fetchone()[0] != "UTF-8":
        raise StorageError("Unexpected database encoding")
    reference = sqlite3.connect(":memory:", isolation_level=None)
    try:
        reference.executescript(schema_path.read_text(encoding="utf-8"))
        if _schema_signature(connection) != _schema_signature(reference):
            raise StorageError("Unexpected database schema")
    finally:
        reference.close()
    if connection.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
        raise StorageError("Database integrity check failed")
    if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise StorageError("Database foreign key check failed")


def _connect(path, mode):
    connection = sqlite3.connect(
        path.absolute().as_uri() + "?mode=" + mode,
        uri=True, isolation_level=None, timeout=5.0,
    )
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 5000")
        connection.execute("PRAGMA synchronous = FULL")
        if connection.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
            raise StorageError("Foreign keys unavailable")
        return connection
    except BaseException:
        connection.close()
        raise


def connect_database(path, *, read_only=True):
    """Open an existing compatible database; caller closes the connection."""
    connection = None
    try:
        connection = _connect(Path(path), "ro" if read_only else "rw")
        _validate(connection)
        if connection.execute("PRAGMA journal_mode").fetchone()[0] != "delete":
            raise StorageError("Unexpected journal mode")
        return connection
    except BaseException as exc:
        if connection is not None:
            connection.close()
        if isinstance(exc, (sqlite3.Error, OSError)):
            raise StorageError("Cannot open database") from exc
        raise


def initialize_database(path):
    """Create exclusively or validate an existing database without replacing it.

    A failed new initialization leaves the reserved file for explicit inspection.
    Parent directory must already exist.
    """
    path = Path(path)
    try:
        with path.open("xb"):
            pass
    except FileExistsError:
        connection = connect_database(path, read_only=True)
        connection.close()
        return False
    except OSError as exc:
        raise StorageError("Cannot reserve database file") from exc

    connection = None
    try:
        connection = _connect(path, "rw")
        connection.execute("PRAGMA encoding = 'UTF-8'")
        connection.execute("PRAGMA journal_mode = DELETE")
        connection.executescript(
            "BEGIN IMMEDIATE;\n" + SCHEMA_PATH.read_text(encoding="utf-8")
            + "\nCOMMIT;"
        )
        _validate(connection)
        return True
    except BaseException as exc:
        if connection is not None and connection.in_transaction:
            connection.rollback()
        if isinstance(exc, (sqlite3.Error, OSError)):
            raise StorageError("Cannot initialize database") from exc
        raise
    finally:
        if connection is not None:
            connection.close()
