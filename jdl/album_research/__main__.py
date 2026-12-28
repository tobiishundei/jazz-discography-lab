"""Offline restore of the album database."""
import argparse
from contextlib import closing
from pathlib import Path
import sys

from jdl.paths import resolve_paths, validate_library_paths
from jdl.storage import connect_database, StorageError
from .backup import restore_backup
from .database import AlbumLibraryError, album_path


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Restore an album database backup. Stop JDL and all other database users first.")
    parser.add_argument("--db", required=True, type=Path,
                        help="Existing core DB identifying the destination library")
    parser.add_argument("--backup", required=True, type=Path, help="Album database backup (.sqlite3)")
    parser.add_argument("--confirm", required=True, choices=["RESTORE"])
    args = parser.parse_args(argv)
    try:
        paths = resolve_paths(database_path=args.db)
        validate_library_paths(paths)
        with closing(connect_database(paths.database_path)):
            pass  # The core database is only checked, never changed.
        target = album_path(paths)
        print(f"Destination: {target}")
        print(f"Restore source: {args.backup.absolute()}")
        saved = restore_backup(target, args.backup.absolute())
    except (AlbumLibraryError, StorageError, OSError, ValueError) as exc:
        print(f"Restore failed: {exc}", file=sys.stderr)
        return 1
    print(f"Pre-restore album backup: {saved}")
    print("Album restore PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
