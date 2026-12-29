"""Build a reviewed user source distribution without installing it."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import stat
import subprocess
import tempfile
import tomllib
from datetime import datetime, timezone
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = 'development/distribution/user-manifest.json'
PROJECT = 'jazz-discography-lab'
ROOT_FILES = {'README.md', 'LICENSE', 'DATA_POLICY.md', 'THIRD_PARTY_NOTICES.md',
              'pyproject.toml', 'uv.lock', '.python-version'}
INSTALLER_FILES = {'installer/launcher.py','installer/registration.py','launcher/jazz-discography-lab','launcher/jazz-discography-lab.desktop','launcher/jazz-discography-lab.svg', 'installer/ownership.py', 'installer/uninstall.py', 'uninstall.sh', 'installer/__init__.py', 'installer/runtime.py', 'installer/common.py', 'installer/allowed.py', 'install.sh', 'installer/install.py', 'installer/cli.py'}
EXECUTABLE_FILES = {'launcher/jazz-discography-lab', 'install.sh', 'uninstall.sh'}
CATEGORIES = {'runtime', 'resource', 'environment', 'documentation'}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT)


def git_paths(*args):
    return {os.fsdecode(x) for x in git(*args, '-z').split(b'\0') if x}


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'Duplicate JSON key: {key}')
        result[key] = value
    return result


def safe_name(name):
    if not isinstance(name, str) or not name or '\\' in name or any(ord(c) < 32 for c in name):
        raise ValueError(f'Invalid path: {name!r}')
    p = PurePosixPath(name)
    if p.is_absolute() or p.as_posix() != name or '..' in p.parts:
        raise ValueError(f'Invalid path: {name}')
    if name in ROOT_FILES or name in INSTALLER_FILES:
        return p
    if any(x.startswith('.') or x in {'data', 'library', 'tests', 'development', '__pycache__', 'backups'} for x in p.parts):
        raise ValueError(f'Protected path: {name}')
    allowed = ((p.parts[0] in {'jdl', 'common_json'} and p.suffix == '.py')
               or (p.parts[0] == 'dictionaries' and len(p.parts) == 2 and p.suffix == '.json')
               or (p.parts[:2] == ('common_json', 'schemas') and p.suffix == '.json')
               or (p.parts[:2] in (('jdl', 'storage'), ('jdl', 'media_research'), ('jdl', 'album_research')) and p.suffix == '.sql')
               or (p.parts[:3] == ('jdl', 'web', 'locales') and p.suffix == '.json')
               or (p.parts[:3] == ('jdl', 'web', 'templates') and p.suffix == '.html')
               or (p.parts[:4] == ('jdl', 'web', 'static', 'css') and p.suffix == '.css')
               or (p.parts[:4] == ('jdl', 'web', 'static', 'js') and p.suffix == '.js')
               or name == 'jdl/web/static/icon.svg'
               or (p.parts[0] == 'docs' and p.suffix == '.md'))
    if not allowed:
        raise ValueError(f'Unapproved file type or location: {name}')
    return p


def read_regular(name):
    path = ROOT / name
    for part in (path, *path.parents):
        if part == ROOT:
            break
        if part.is_symlink():
            raise ValueError(f'Symbolic link: {name}')
    if not stat.S_ISREG(path.stat().st_mode):
        raise ValueError(f'Not a regular file: {name}')
    return path.read_bytes()


def collect(development):
    commit = git('rev-parse', 'HEAD').decode().strip()
    dirty = bool(git('status', '--porcelain=v1', '-z'))
    if dirty and not development:
        raise ValueError('Formal build requires a clean Git worktree')
    tracked = git_paths('ls-files')
    candidates = tracked | git_paths('ls-files', '--others', '--exclude-standard')
    def read(name):
        data = read_regular(name)
        if not development:
            if name not in tracked:
                raise ValueError(f'Untracked file: {name}')
            committed = git('show', f'{commit}:{name}')
            if data != committed:
                raise ValueError(f'Committed content mismatch: {name}')
        return data
    raw = read(MANIFEST)
    manifest = json.loads(raw, object_pairs_hook=unique_object)
    if (manifest.get('manifest_version') != 1 or manifest.get('project') != PROJECT
            or manifest.get('distribution_type') != 'user' or not isinstance(manifest.get('files'), list)):
        raise ValueError('Invalid manifest header')
    payload = {}
    for entry in manifest['files']:
        name = entry['path']
        safe_name(name)
        if name in payload or entry['category'] not in CATEGORIES:
            raise ValueError(f'Duplicate path or invalid category: {name}')
        if name not in candidates:
            raise ValueError(f'Ignored or unknown source: {name}')
        payload[name] = read(name)
    if not (ROOT_FILES | INSTALLER_FILES) <= payload.keys():
        raise ValueError('Required root files missing')
    import ast
    tree = ast.parse(payload['installer/allowed.py'].decode())
    assignment = tree.body[-1]
    if set(ast.literal_eval(assignment.value.args[0])) != set(payload):
        raise ValueError('Installer allowlist mismatch')
    missing = []
    for name in sorted(candidates - payload.keys()):
        try:
            safe_name(name)
        except ValueError:
            continue
        if (ROOT / name).exists() or (ROOT / name).is_symlink():
            missing.append(name)
    if missing:
        raise ValueError('Unregistered distribution candidates: ' + ', '.join(missing))
    if git('rev-parse', 'HEAD').decode().strip() != commit or (not development and git('status', '--porcelain=v1', '-z')):
        raise ValueError('Git state changed during collection')
    config = tomllib.loads(payload['pyproject.toml'].decode())
    version = config['project']['version']
    if not isinstance(version, str) or not version or any(c not in '0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ.-+' for c in version):
        raise ValueError('Unsafe project version')
    info = {'project': PROJECT, 'version': version, 'distribution_type': 'user',
            'build_mode': 'development' if development else 'formal', 'source_commit': commit,
            'worktree': 'dirty' if dirty else 'clean', 'manifest_version': 1,
            'manifest_sha256': digest(raw), 'file_count': len(payload),
            'runtime_requirements': {'python': payload['.python-version'].decode().strip(),
                                     'requires_python': config['project']['requires-python'],
                                     'uv': '0.13.15', 'sqlite': '3.55.0', 'openssl': '3.5.10'},
            'files': [{'path': n, 'size': len(b), 'sha256': digest(b)} for n, b in sorted(payload.items())]}
    return payload, info


def build(payload, info, output):
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    suffix = 'dev-' + stamp if info['build_mode'] == 'development' else info['source_commit'][:7]
    name = f'{PROJECT}-{info["version"]}-user-{suffix}.zip'
    output = output.expanduser().absolute()
    if output.is_relative_to(ROOT) and not output.is_relative_to(ROOT / '.work' / 'distribution'):
        raise ValueError('Output inside source tree must be under .work/distribution')
    for p in (output, *output.parents):
        if p.is_symlink():
            raise ValueError(f'Symbolic link in output path: {p}')
    output.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix='user-build-', dir=output))
    tree = work / PROJECT
    entries = dict(payload)
    entries['distribution-info.json'] = (json.dumps(info, indent=2, sort_keys=True) + '\n').encode()
    for n, data in sorted(entries.items()):
        p = tree / n
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        p.chmod(0o755 if n in EXECUTABLE_FILES else 0o644)
        if p.read_bytes() != data:
            raise ValueError(f'Copy mismatch: {n}')
    epoch = int(git('show', '-s', '--format=%ct', info['source_commit']))
    dt = datetime.fromtimestamp(epoch, timezone.utc)
    if not 1980 <= dt.year <= 2107:
        raise ValueError('Commit timestamp outside ZIP range')
    archive = work / name
    with ZipFile(archive, 'x', compression=ZIP_DEFLATED, compresslevel=9) as z:
        for n, data in sorted(entries.items()):
            item = ZipInfo(f'{PROJECT}/{n}', dt.timetuple()[:6])
            item.create_system = 3
            item.external_attr = (stat.S_IFREG | (0o755 if n in EXECUTABLE_FILES else 0o644)) << 16
            z.writestr(item, data, compress_type=ZIP_DEFLATED, compresslevel=9)
    with ZipFile(archive) as z:
        if z.testzip() is not None or z.namelist() != [f'{PROJECT}/{n}' for n in sorted(entries)]:
            raise ValueError('ZIP integrity or coverage mismatch')
        for n, data in entries.items():
            if z.read(f'{PROJECT}/{n}') != data:
                raise ValueError(f'ZIP content mismatch: {n}')
    checksum = digest(archive.read_bytes())
    archive.with_suffix('.zip.sha256').write_text(f'{checksum}  {name}\n', encoding='ascii')
    print(f'Archive: {archive}\nSHA-256: {checksum}\nPayload files: {len(payload)}')
    return archive


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--development-build', action='store_true')
    parser.add_argument('--output-dir', type=Path, default=ROOT / '.work/distribution')
    args = parser.parse_args()
    try:
        payload, info = collect(args.development_build or args.check)
        print(f'Manifest verification: PASS ({len(payload)} files)')
        if not args.check:
            build(payload, info, args.output_dir)
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f'ERROR: {exc}\n')


if __name__ == '__main__':
    main()
