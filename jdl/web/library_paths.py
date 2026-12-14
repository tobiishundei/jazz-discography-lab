"""Prepare the selected research library without replacing existing assets."""
from jdl.paths import resolve_paths, validate_library_paths


def library_path():
    return resolve_paths().library_root


def prepare_library(paths=None):
    paths = resolve_paths() if paths is None else paths
    validate_library_paths(paths)
    for path in (paths.library_root, paths.html_root, paths.backup_root):
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return paths.library_root
