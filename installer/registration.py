"""Individual desktop registration files; never remove shared directories."""
import hashlib
import os
import shlex
import stat
import tempfile
from pathlib import Path
from .common import safe_path, validate_separation


def registration_paths(layout):
    home = layout.lock.parents[3]
    data = layout.app.parent.parent
    paths = (home / '.local/bin/jazz-discography-lab',
             data / 'applications/jazz-discography-lab.desktop',
             data / 'icons/hicolor/scalable/apps/jazz-discography-lab.svg')
    validate_separation(paths, [layout.app, layout.runtime, layout.management,
                               layout.library, layout.config, layout.cache, layout.state, layout.lock])
    return {str(safe_path(p)): None for p in paths}


def registration_plan(layout, payload):
    paths = list(registration_paths(layout))
    # Stable bootstrap selects the active generation without relying on PATH.
    command = (payload / 'launcher/jazz-discography-lab').read_text().replace('@JDL_BOOTSTRAP@', '-c ' + shlex.quote(
        'import json,sys,re; from pathlib import Path; '
        f'base=Path({str(layout.app)!r}); '
        f'info=json.loads(Path({str(layout.info)!r}).read_text()); '
        'name=info["active_generation"]; '
        'assert re.fullmatch(r"g-[0-9a-f]{32}",name); '
        'sys.path.insert(0,str(base/"generations"/name)); '
        'from installer.launcher import main; raise SystemExit(main())'))
    if any(c in paths[0] for c in '\n\r%"\\`$'):
        raise ValueError('Unsupported desktop executable path')
    desktop = (payload / 'launcher/jazz-discography-lab.desktop').read_text().replace('@JDL_EXEC@', '"'+paths[0]+'"')
    return dict(zip(paths, [command.encode(), desktop.encode(), (payload / 'launcher/jazz-discography-lab.svg').read_bytes()]))


def digest(path):
    p = safe_path(Path(path))
    st = p.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid():
        raise ValueError(f'Unsafe registration: {p}')
    return hashlib.sha256(p.read_bytes()).hexdigest()


def verify_registration(paths, prior, *, removal=False):
    if not isinstance(prior, dict) or not set(prior) <= set(paths):
        raise ValueError('Invalid registration record')
    for name in paths:
        p = safe_path(Path(name))
        if p.exists():
            if name not in prior or digest(p) != prior[name]:
                raise ValueError(f'Unmanaged registration: {p}')
        elif name in prior:
            raise ValueError(f'Missing registration: {p}')


def register(plan, prior=None):
    prior = {} if prior is None else prior
    verify_registration(plan, prior)
    result = {}
    for i, (name, raw) in enumerate(plan.items()):
        p = safe_path(Path(name))
        p.parent.mkdir(parents=True, exist_ok=True)
        mode = 0o755 if i == 0 else 0o644
        if p.exists():
            if digest(p) != prior.get(name):
                raise ValueError(f'Registration changed: {p}')
            if p.read_bytes() != raw:
                fd, temporary = tempfile.mkstemp(dir=p.parent)
                try:
                    with os.fdopen(fd, 'wb') as out:
                        out.write(raw)
                        os.fchmod(out.fileno(), mode)
                        out.flush()
                        os.fsync(out.fileno())
                    if digest(p) != prior[name]:
                        raise ValueError(f'Registration changed: {p}')
                    os.replace(temporary, p)
                finally:
                    Path(temporary).unlink(missing_ok=True)
        else:
            with p.open('xb') as out:
                out.write(raw)
            p.chmod(mode)
        result[name] = digest(p)
    return result


def remove_registration(paths, prior):
    verify_registration(paths, prior, removal=True)
    for name in prior:
        safe_path(Path(name)).unlink()


def registration_snapshot(plan, prior):
    """Capture both sides before changing any registration file."""
    verify_registration(plan, prior)
    result = {}
    for i, (name, raw) in enumerate(plan.items()):
        p = safe_path(Path(name))
        old = None
        if p.exists():
            old = {'hex': p.read_bytes().hex(), 'mode': stat.S_IMODE(p.stat().st_mode)}
            if hashlib.sha256(bytes.fromhex(old['hex'])).hexdigest() != prior[name]:
                raise ValueError('Registration changed during snapshot')
        result[name] = {'old': old, 'new': {'hex': raw.hex(), 'mode': 0o755 if i == 0 else 0o644}}
        if old and old['hex'] == raw.hex():
            result[name]['new'] = old
    return result


def restore_registration(paths, snapshot, *, committed=False):
    """Reconcile only known old/new states; never overwrite unknown content."""
    if not isinstance(snapshot, dict) or not set(snapshot) <= set(paths):
        raise ValueError('Invalid registration snapshot')
    def current(p):
        if not p.exists():
            return None
        digest(p)
        return {'hex': p.read_bytes().hex(), 'mode': stat.S_IMODE(p.stat().st_mode)}
    for name, pair in snapshot.items():
        p = safe_path(Path(name))
        actual = current(p)
        if actual not in (pair['old'], pair['new']) or (committed and actual != pair['new']):
            raise ValueError(f'Unexpected registration state: {p}')
    if committed:
        return
    for name, pair in snapshot.items():
        p = safe_path(Path(name))
        actual = current(p)
        if actual == pair['old']:
            continue
        if actual != pair['new']:
            raise ValueError(f'Registration changed: {p}')
        old = pair['old']
        if old is None:
            p.unlink()
            continue
        fd, temporary = tempfile.mkstemp(dir=p.parent)
        try:
            with os.fdopen(fd, 'wb') as out:
                out.write(bytes.fromhex(old['hex']))
                os.fchmod(out.fileno(), old['mode'])
                out.flush()
                os.fsync(out.fileno())
            if current(p) != actual:
                raise ValueError(f'Registration changed: {p}')
            os.replace(temporary, p)
        finally:
            Path(temporary).unlink(missing_ok=True)
