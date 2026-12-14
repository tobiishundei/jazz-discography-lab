"""Resolve application and user paths without creating directories."""
from dataclasses import dataclass
import os
from pathlib import Path


APP_ROOT = Path(__file__).resolve().parent.parent
PROJECT = "jazz-discography-lab"


def dictionary_root() -> Path:
    return APP_ROOT / "dictionaries"


@dataclass(frozen=True, slots=True)
class AppPaths:
    app_root: Path
    dictionary_root: Path
    library_root: Path
    database_path: Path
    html_root: Path
    backup_root: Path
    config_root: Path
    cache_root: Path
    state_root: Path
    import_root: Path


    @property
    def user_role_dictionary_path(self) -> Path:
        return self.config_root / "dictionaries" / "user-roles.json"

    @property
    def role_dictionary_backup_root(self) -> Path:
        return self.user_role_dictionary_path.parent / "backups"

    @property
    def user_modifier_dictionary_path(self) -> Path:
        return self.config_root / "dictionaries" / "user-modifiers.json"

    @property
    def modifier_dictionary_backup_root(self) -> Path:
        return self.user_modifier_dictionary_path.parent / "modifier-backups"


def _absolute(value, name):
    path = Path(value).expanduser()
    if not path.is_absolute():
        raise ValueError(f"{name} must be an absolute path")
    return path


def _xdg(name, default):
    value = os.environ.get(name, "")
    path = Path(value)
    return path if value and path.is_absolute() else default


def _root(name, default, explicit=None):
    if explicit is not None:
        return _absolute(explicit, name)
    if name in os.environ:
        return _absolute(os.environ[name], name)
    return default


def resolve_paths(*, mode=None, library_root=None, database_path=None) -> AppPaths:
    """Resolve roots; callers must validate and initialize before writing."""
    mode = os.environ.get("JDL_MODE", "development") if mode is None else mode
    if mode not in ("development", "user"):
        raise ValueError(f"Unknown JDL mode: {mode!r}")
    home = Path.home()
    if mode == "development":
        library = APP_ROOT / "library"
        config = APP_ROOT / ".work/config"
        cache = APP_ROOT / ".work/cache"
        state = APP_ROOT / ".work/state"
    else:
        library = _xdg("XDG_DATA_HOME", home / ".local/share") / PROJECT / "library"
        config = _xdg("XDG_CONFIG_HOME", home / ".config") / PROJECT
        cache = _xdg("XDG_CACHE_HOME", home / ".cache") / PROJECT
        state = _xdg("XDG_STATE_HOME", home / ".local/state") / PROJECT
    library = _root("JDL_LIBRARY_ROOT", library, library_root)
    database = library / "jazz-discography-lab.sqlite3"
    if database_path is not None:
        database = Path(os.path.abspath(Path(database_path).expanduser()))
        if library_root is not None or "JDL_LIBRARY_ROOT" in os.environ:
            if database.parent != library:
                raise ValueError("Database must be directly inside the specified library")
        else:
            library = database.parent
    config = _root("JDL_CONFIG_ROOT", config)
    cache = _root("JDL_CACHE_ROOT", cache)
    state = _root("JDL_STATE_ROOT", state)
    return AppPaths(APP_ROOT, dictionary_root(), library,
                    database,
                    library / "html", library / "backups", config, cache,
                    state, cache / "web-imports")


def validate_local_path(path: Path) -> None:
    """Reject symlink components and non-directory ancestors before local I/O."""
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError(f"Unsafe path: {path}")
    for part in (path, *path.parents):
        if part.is_symlink():
            raise OSError(f"Unexpected symbolic link: {part}")
        if part != path and part.exists() and not part.is_dir():
            raise OSError(f"Not a directory: {part}")


def validate_library_paths(paths: AppPaths) -> None:
    if paths.database_path.parent != paths.library_root:
        raise ValueError("Database and library roots differ")
    if paths.html_root != paths.library_root / "html" or paths.backup_root != paths.library_root / "backups":
        raise ValueError("Library resource roots differ")
    for path in (paths.library_root, paths.html_root, paths.backup_root, paths.import_root):
        validate_local_path(path)
        if path.exists() and not path.is_dir():
            raise OSError(f"Not a directory: {path}")
    validate_local_path(paths.database_path)
    if paths.import_root.is_relative_to(paths.library_root) or paths.library_root.is_relative_to(paths.import_root):
        raise ValueError("Import and library roots must be separate")
