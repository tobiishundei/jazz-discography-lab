"""Offline restore of an independent media research bundle."""
import argparse
from contextlib import closing
from pathlib import Path
import sys

from jdl.paths import resolve_paths, validate_library_paths
from jdl.storage import connect_database, StorageError
from . import MediaRepository, MediaResearchError, restore_media_bundle


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Restore a media research ZIP. Stop JDL and all other database users first.")
    parser.add_argument("--db", required=True, type=Path,
                        help="Existing core DB identifying the destination media library")
    parser.add_argument("--backup", required=True, type=Path, help="Verified media bundle ZIP")
    parser.add_argument("--confirm", required=True, choices=["RESTORE"])
    args = parser.parse_args(argv)
    try:
        # Do not select an implicit user DB, initialize either DB, or alter the core.
        paths = resolve_paths(database_path=args.db)
        validate_library_paths(paths)
        with closing(connect_database(paths.database_path)):
            pass
        repository = MediaRepository(paths)
        print(f"Core DB (read only): {repository.core_path}")
        print(f"Destination: {repository.path}")
        print(f"Restore source: {args.backup.absolute()}")
        prior = restore_media_bundle(repository.path, args.backup.absolute())
    except (MediaResearchError, StorageError, OSError, ValueError) as exc:
        print(f"Restore failed: {exc}", file=sys.stderr)
        return 1
    print(f"Pre-restore media backup: {prior}")
    print("Media restore PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
