import argparse
from contextlib import closing
from pathlib import Path
from shlex import quote
from jdl.storage import connect_database, StorageError
from .app import create_app
from .lifecycle import RequestLifecycle, serve_local
from .library_paths import prepare_library
from jdl.paths import resolve_paths, validate_library_paths


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, help="Override the research database path")
    parser.add_argument("--mode", choices=("development", "user"))
    parser.add_argument("--library-root", type=Path)
    parser.add_argument("--port", type=int, default=17565)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("invalid port")
    try:
        paths = resolve_paths(mode=args.mode, library_root=args.library_root, database_path=args.db)
        validate_library_paths(paths)
        db = paths.database_path
        if args.db is None:
            prepare_library(paths)
        if not db.is_file():
            parser.exit(3, f"Database not found: {db}\nInitialize explicitly if this is a new library:\nuv run --locked -m jdl.storage --db {quote(str(db))} init\n")
        with closing(connect_database(db, read_only=True)):
            pass
    except (StorageError, OSError, ValueError) as exc:
        parser.exit(3, f"Cannot open compatible database or prepare library: {exc}\n")
    print(f"Research database: {db}", flush=True)
    lifecycle = RequestLifecycle()
    serve_local(create_app(paths=paths, lifecycle=lifecycle), args.port, lifecycle)


if __name__ == "__main__":
    main()
