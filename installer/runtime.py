"""Build a dedicated runtime at its final path; caller holds installation lock."""
import hashlib
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import sys

from .common import safe_path

UV_VERSION = '0.13.15'
PYTHON_VERSION = '3.14.11'
ASSET = 'uv-x86_64-unknown-linux-gnu.tar.gz'
ARCHIVE_SHA = '0bfe1e1319fcf977189b2cae1e39de6525f9412714a580b5c6d209d03e7dceab'
BINARY_SHA = '47c768c92ed361f861eb2dad29f78737499b32cb5c4580cbac094fcba02d68b4'
URL = f'https://github.com/astral-sh/uv/releases/download/{UV_VERSION}/{ASSET}'


def run_logged(command, **kwargs):
    """Forward child output through the CLI tee, including stderr."""
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, errors='replace', **kwargs) as process:
        try:
            for line in process.stdout:
                print(line, end='', flush=True)
        except BaseException:
            process.terminate()
            raise
        code = process.wait()
    if code:
        raise subprocess.CalledProcessError(code, command)


def digest(path):
    with path.open('rb') as stream:
        result = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(block)
        return result.hexdigest()


def extract_uv(archive):
    if digest(archive) != ARCHIVE_SHA:
        raise ValueError('uv archive checksum mismatch')
    with tarfile.open(archive, 'r:gz') as tar:
        members = [m for m in tar.getmembers() if m.name == 'uv-x86_64-unknown-linux-gnu/uv']
        if len(members) != 1 or not members[0].isfile() or not 0 < members[0].size <= 100 * 1024 * 1024:
            raise ValueError('Invalid uv archive member')
        with tar.extractfile(members[0]) as stream:
            raw = stream.read()
    if hashlib.sha256(raw).hexdigest() != BINARY_SHA:
        raise ValueError('uv binary checksum mismatch')
    return raw


def prepare_uv(runtime):
    directory = safe_path(runtime / 'uv' / UV_VERSION)
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    binary = safe_path(directory / 'uv')
    if not binary.exists():
        with tempfile.TemporaryDirectory(dir=directory) as tmp:
            archive = Path(tmp) / ASSET
            run_logged(['/usr/bin/curl', '--fail', '--location', '--silent', '--show-error', '--proto', '=https', '--proto-redir', '=https', '--output', str(archive), URL])
            raw = extract_uv(archive)
            candidate = Path(tmp) / 'uv'
            candidate.write_bytes(raw)
            candidate.chmod(0o755)
            os.link(candidate, binary)
    if not binary.is_file() or digest(binary) != BINARY_SHA:
        raise ValueError('Existing dedicated uv is invalid')
    version = subprocess.check_output([str(binary), '--version'], text=True).split()
    if version[:2] != ['uv', UV_VERSION]:
        raise ValueError('Unexpected uv version')
    return binary


def runtime_env(runtime, cache, generation):
    runtime, cache, generation = map(safe_path, (runtime, cache, generation))
    return {
        'HOME': str(runtime / 'home'), 'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8',
        'XDG_CONFIG_HOME': str(runtime / 'config'), 'XDG_DATA_HOME': str(runtime / 'data'),
        'XDG_STATE_HOME': str(runtime / 'state'), 'XDG_CACHE_HOME': str(cache),
        'UV_CACHE_DIR': str(cache / 'uv'), 'UV_PYTHON_INSTALL_DIR': str(runtime / 'python'),
        'UV_PYTHON_BIN_DIR': str(runtime / 'bin'), 'UV_PROJECT_ENVIRONMENT': str(generation / '.venv'),
        'UV_PYTHON_PREFERENCE': 'only-managed', 'UV_NO_MODIFY_PATH': '1',
    }


def build_runtime(runtime, cache, generation):
    """Only for a new, installer-owned generation; never mutate an active venv."""
    runtime, cache, generation = map(safe_path, (runtime, cache, generation))
    from .common import validate_separation
    validate_separation([runtime, cache], [generation])
    validate_separation([runtime], [cache])
    if (generation / '.venv').exists() or (generation / '.venv').is_symlink():
        raise ValueError('Generation already has a virtual environment')
    files = [safe_path(generation / name) for name in ('uv.lock', 'pyproject.toml', '.python-version')]
    before = [digest(p) for p in files]
    env = runtime_env(runtime, cache, generation)
    for key in ('HOME', 'XDG_CONFIG_HOME', 'XDG_DATA_HOME', 'XDG_STATE_HOME', 'XDG_CACHE_HOME', 'UV_CACHE_DIR', 'UV_PYTHON_INSTALL_DIR', 'UV_PYTHON_BIN_DIR'):
        safe_path(env[key]).mkdir(parents=True, exist_ok=True, mode=0o700)
    uv = prepare_uv(runtime)
    command = [str(uv), '--no-config']
    run_logged(command + ['python', 'install', PYTHON_VERSION], cwd=generation, env=env)
    python = Path(subprocess.check_output(command + ['python', 'find', PYTHON_VERSION], cwd=generation, env=env, text=True).strip())
    if not python.is_absolute() or not python.resolve().is_relative_to(runtime / 'python'):
        raise ValueError('Python outside dedicated runtime')
    run_logged(command + ['sync', '--locked', '--no-dev', '--no-install-project', '--no-build', '--link-mode', 'copy', '--python', str(python)], cwd=generation, env=env)
    if [digest(p) for p in files] != before:
        raise ValueError('Dependency configuration changed')
    executable = generation / '.venv/bin/python'
    run_logged([str(executable), '-B', '-I', '-c', _SMOKE, str(generation), str(runtime)], cwd=generation, env=env)
    return executable


_SMOKE = '''import platform, re, sqlite3, ssl, sys
from pathlib import Path
from importlib.metadata import distributions
import bs4, flask, jsonschema, lxml.etree, werkzeug
from PIL import Image
if platform.python_version() != "3.14.11" or Path(sys.prefix).resolve() != Path(sys.argv[1]) / ".venv" or not Path(sys.base_prefix).resolve().is_relative_to(Path(sys.argv[2]) / "python"):
    raise RuntimeError("Unexpected Python environment")
packages = {re.sub(r"[-_.]+", "-", d.metadata["Name"].lower()) for d in distributions()}
expected = {"attrs", "beautifulsoup4", "blinker", "click", "flask",
            "itsdangerous", "jinja2", "jsonschema", "jsonschema-specifications",
            "lxml", "markupsafe", "pillow", "referencing", "rpds-py",
            "soupsieve", "typing-extensions", "werkzeug"}
if packages != expected:
    raise RuntimeError("Unexpected dependencies")
with sqlite3.connect(":memory:") as conn:
    if conn.execute("SELECT json_valid(?)", ("{}",)).fetchone() != (1,):
        raise RuntimeError("SQLite JSON unavailable")
app = flask.Flask(__name__)
app.add_url_rule("/", view_func=lambda: "OK")
with app.test_client() as client:
    if client.get("/").data != b"OK":
        raise RuntimeError("Flask smoke test failed")
import tempfile
import sys, os
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    for key, name in (("JDL_LIBRARY_ROOT", "library"), ("JDL_CONFIG_ROOT", "config"), ("JDL_CACHE_ROOT", "cache"), ("JDL_STATE_ROOT", "state")):
        os.environ[key] = str(root / name)
    sys.path.insert(0, sys.argv[1])
    from jdl.paths import resolve_paths
    from jdl.storage.database import initialize_database
    from jdl.web.app import create_app
    paths = resolve_paths(mode="user")
    paths.library_root.mkdir()
    initialize_database(paths.database_path)
    from jdl.media_research import MediaRepository, ArtworkRepository, create_media_bundle
    repository = MediaRepository(paths)
    core_before = paths.database_path.read_bytes()
    with create_app(paths=paths).test_client() as client:
        response = client.get("/", base_url="http://127.0.0.1")
        if response.status_code != 200:
            raise RuntimeError("JDL home smoke test failed")
        if client.get("/media/gallery", base_url="http://127.0.0.1").status_code != 200 or repository.path.exists():
            raise RuntimeError("JDL media gallery read-only smoke test failed")
        repository.initialize()
        edition = repository.create_edition("Synthetic install smoke test")
        image = root / "test.png"
        Image.new("RGB", (16, 16), "navy").save(image, format="PNG")
        aid = ArtworkRepository(repository).register(image, edition_id=edition, primary=True)
        if client.get(f"/media/image/{aid}", base_url="http://127.0.0.1").status_code != 200:
            raise RuntimeError("JDL managed artwork smoke test failed")
        if not create_media_bundle(repository.path).is_file():
            raise RuntimeError("JDL media backup smoke test failed")
        if paths.database_path.read_bytes() != core_before:
            raise RuntimeError("Core database changed during media smoke test")
print("Runtime verified:", platform.python_version(), sqlite3.sqlite_version, ssl.OPENSSL_VERSION)
'''
