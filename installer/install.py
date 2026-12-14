"""Generation transaction core. CLI and distribution integration follow separately."""
import hashlib
import stat
import shutil
import os
import tempfile
import re
import subprocess
import uuid
from dataclasses import dataclass
from pathlib import Path

from .common import (PROJECT, atomic_json, exclusive_lock, read_json,
                     safe_path, validate_separation, verify_payload, RecoveryRequired, read_only_lock)
from .runtime import build_runtime, run_logged
from .ownership import inventory, verify_inventory
from .registration import (registration_plan, register, verify_registration,
                           registration_paths, registration_snapshot, restore_registration)


@dataclass(frozen=True)
class Layout:
    app: Path
    runtime: Path
    management: Path
    library: Path
    config: Path
    cache: Path
    state: Path
    lock: Path

    @classmethod
    def resolve(cls, home, env):
        home = safe_path(home)
        def xdg(key, default):
            value = Path(env.get(key, ''))
            return safe_path(value if value.is_absolute() else home / default)
        def override(key, default):
            return safe_path(Path(env[key]).expanduser() if key in env else default)
        data = xdg('XDG_DATA_HOME', '.local/share') / PROJECT
        config = override('JDL_CONFIG_ROOT', xdg('XDG_CONFIG_HOME', '.config') / PROJECT)
        cache = override('JDL_CACHE_ROOT', xdg('XDG_CACHE_HOME', '.cache') / PROJECT)
        state = override('JDL_STATE_ROOT', xdg('XDG_STATE_HOME', '.local/state') / PROJECT)
        library = override('JDL_LIBRARY_ROOT', data / 'library')
        # Lock identity is independent of JDL_STATE_ROOT overrides.
        lock = home / '.local/state' / PROJECT / 'installation.lock'
        result = cls(data / 'app', data / 'runtime', data / 'installation',
                     library, config, cache, state, lock)
        result.validate()
        return result

    def validate(self):
        managed = [self.app, self.runtime, self.management, self.cache / 'uv']
        protected = [self.library, self.config, self.state, self.cache / 'web-imports', self.lock]
        validate_separation(managed, protected)
        for i, path in enumerate(managed):
            validate_separation([path], managed[i+1:])
        for path in managed + protected[:-1]:
            if safe_path(path).exists() and not path.is_dir():
                raise ValueError(f'Expected directory: {path}')

    @property
    def info(self):
        return self.management / 'installation-info.json'

    @property
    def transaction(self):
        return self.management / 'transaction.json'

    def generation(self, name):
        if not isinstance(name, str) or not re.fullmatch(r'g-[0-9a-f]{32}', name):
            raise ValueError('Invalid generation identifier')
        return safe_path(self.app / 'generations' / name)


def load_active(layout):
    if not layout.info.exists():
        return None
    info = read_json(layout.info)
    if info.get('format_version') != 1 or info.get('project') != PROJECT or info.get('status') != 'installed':
        raise ValueError('Invalid installation information')
    for key in ('active_generation', 'previous_generation'):
        name = info.get(key)
        if key == 'previous_generation' and name is None:
            continue
        if not layout.generation(name).is_dir():
            raise ValueError('Missing recorded generation')
    if info.get('previous_generation') == info['active_generation']:
        raise ValueError('Duplicate generation')
    return info


def check_database(executable, generation, library):
    db = safe_path(library / 'jazz-discography-lab.sqlite3')
    if not db.exists():
        return False
    if not db.is_file():
        raise ValueError('Invalid database path')
    run_logged([str(executable), '-B', '-I', '-c',
                    'import sys; sys.path.insert(0,sys.argv[1]); '
                    'from jdl.storage.database import connect_database; '
                    'c=connect_database(sys.argv[2],read_only=True); c.close()',
                    str(generation), str(db)])
    return True


def initialize_library(executable, generation, library):
    library = safe_path(library)
    library.mkdir(parents=True, exist_ok=True, mode=0o700)
    db = safe_path(library / 'jazz-discography-lab.sqlite3')
    if db.exists():
        return check_database(executable, generation, library)
    with tempfile.TemporaryDirectory(dir=library) as tmp:
        candidate = Path(tmp) / 'database.sqlite3'
        run_logged([str(executable), '-B', '-I', '-c',
                        'import sys; sys.path.insert(0,sys.argv[1]); '
                        'from jdl.storage.database import initialize_database; '
                        'initialize_database(sys.argv[2])', str(generation), str(candidate)])
        candidate.chmod(0o600)
        os.link(candidate, db)
    return check_database(executable, generation, library)


def _reject_shared_links(roots):
    # Reject even links to paths outside the managed roots.
    for root in roots:
        for path in root.rglob('*'):
            entry = path.lstat()
            if stat.S_ISREG(entry.st_mode) and entry.st_nlink > 1:
                raise ValueError('Hardlinked managed file; uninstall and reinstall while preserving research assets: ' + str(path))


def _file_modes(root):
    if not root.exists():
        return {}
    return {p.relative_to(root).as_posix(): stat.S_IMODE(p.lstat().st_mode)
            for p in (root, *root.rglob('*')) if not p.is_symlink()}


def _backup_shared(layout, journal):
    """Independent copies: never hardlink backup files to live files."""
    owned = journal['old_inventory']['ownership']
    for root, label in ((layout.runtime, 'runtime'), (layout.cache / 'uv', 'uv')):
        backup = safe_path(root.parent / ('.jdl-backup-' + journal['generation'] + '-' + label))
        if backup.exists():
            raise ValueError('Backup collision')
        if root.exists():
            size = sum(p.stat().st_size for p in root.rglob('*') if not p.is_symlink() and p.is_file())
            if shutil.disk_usage(root.parent).free < size + 1024**3:
                raise ValueError('Insufficient backup space')
            shutil.copytree(root, backup, symlinks=True)
            modes = journal['shared_modes'][label]
            if _file_modes(backup) != modes or _file_modes(root) != modes:
                raise ValueError('Shared backup mode mismatch')
            if inventory(backup) != owned[str(root)] or inventory(root) != owned[str(root)]:
                raise ValueError('Shared backup verification failed')
    journal['phase'] = 'preparing'
    atomic_json(layout.transaction, journal)


def _shared_backups(layout, journal, *, restore=False):
    owned = journal['old_inventory']['ownership']
    for root, label in ((layout.runtime, 'runtime'), (layout.cache / 'uv', 'uv')):
        backup = safe_path(root.parent / ('.jdl-backup-' + journal['generation'] + '-' + label))
        expected = owned[str(root)]
        modes = journal.get('shared_modes', {}).get(label)
        if restore and (inventory(root) != expected or (modes is not None and _file_modes(root) != modes)):
            if not backup.is_dir() or inventory(backup) != expected or (modes is not None and _file_modes(backup) != modes):
                raise ValueError('Verified shared backup unavailable')
            quarantine = safe_path(root.parent / ('.jdl-failed-' + journal['generation'] + '-' + label))
            if root.exists():
                if quarantine.exists():
                    raise ValueError('Shared quarantine collision')
                os.rename(root, quarantine)
            os.rename(backup, root)
        if restore and (inventory(root) != expected or (modes is not None and _file_modes(root) != modes)):
            raise ValueError('Shared restoration mismatch')
        if backup.exists():
            from .ownership import remove_verified_tree
            actual = inventory(backup)
            if actual != expected or (modes is not None and _file_modes(backup) != modes):
                raise ValueError('Backup mismatch; preserved')
            remove_verified_tree(backup, actual)


def recover_transaction(layout):
    """Restore the prior inventory or reconcile a committed activation.

    Failed generation contents are retained for inspection, never deleted here.
    """
    layout.validate()
    with exclusive_lock(layout.lock):
        journal = read_json(layout.transaction)
        if journal.get('phase') == 'uninstalling':
            from .uninstall import resume_uninstall
            resume_uninstall(layout, journal)
            return None
        active = load_active(layout)
        if journal.get('phase') == 'pruning':
            _resume_prune(layout, journal)
            return active
        name = journal['generation']
        layout.generation(name)
        old = journal['old']
        phase = journal['phase']
        inventory_path = layout.management / 'installed-files.json'
        if phase == 'backing-up' and old is not None and active == old:
            # No runtime mutation has started. Preserve partial backup for review.
            for root in (layout.app, layout.runtime, layout.cache / 'uv'):
                if inventory(root) != journal['old_inventory']['ownership'][str(root)]:
                    raise ValueError('Prior ownership mismatch')
        elif phase == 'activating' and active and active['active_generation'] == name:
            saved_inventory = read_json(inventory_path)
            if saved_inventory.get('generation') != name:
                raise RuntimeError('Inventory mismatch; manual review required')
            owned = saved_inventory.get('ownership')
            roots = (layout.app, layout.runtime, layout.cache / 'uv')
            if not isinstance(owned, dict) or set(owned) != {str(p) for p in roots}:
                raise ValueError('Missing committed ownership')
            for root in roots:
                if inventory(root) != owned[str(root)]:
                    raise ValueError('Committed ownership mismatch')
            restore_registration(registration_paths(layout), journal.get('registration', {}), committed=True)
            if old is not None and journal.get('shared_backup'):
                _shared_backups(layout, journal)
        elif phase in ('preparing', 'activating') and old is not None and active == old:
            previous = journal.get('old_inventory')
            if not isinstance(previous, dict) or previous.get('generation') != old['active_generation']:
                raise RuntimeError('Missing prior inventory; manual review required')
            owned = previous.get('ownership')
            roots = (layout.app, layout.runtime, layout.cache / 'uv')
            if not isinstance(owned, dict) or set(owned) != {str(p) for p in roots}:
                raise ValueError('Missing prior ownership; manual review required')
            if journal.get('shared_backup'):
                _shared_backups(layout, journal, restore=True)
            for root in roots[1:]:
                if inventory(root) != owned[str(root)]:
                    raise ValueError('Shared runtime changed; manual review required')
            if name in previous['retained_generations']:
                raise ValueError('Failed generation overlaps prior generation')
            prefix = 'generations/' + name
            actual = inventory(layout.app)
            remaining = {k: v for k, v in actual.items()
                         if k != prefix and not k.startswith(prefix + '/')}
            if remaining != owned[str(layout.app)]:
                raise ValueError('Prior application ownership mismatch')
            failed = layout.generation(name)
            quarantine = safe_path(layout.state / 'recovery' / name)
            if failed.exists() and quarantine.exists():
                raise ValueError('Recovery quarantine collision')
            restore_registration(registration_paths(layout), journal.get('registration', {}))
            if failed.exists():
                quarantine.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                # Rename only; never copy/delete on cross-filesystem failure.
                os.rename(failed, quarantine)
            if inventory(layout.app) != owned[str(layout.app)]:
                raise ValueError('Post-recovery application ownership mismatch')
            atomic_json(inventory_path, previous)
        elif phase in ('preparing', 'activating') and old is None and active is None:
            if journal.get('fresh_roots') is not True:
                raise ValueError('Unverified first-install ownership; manual review required')
            restore_registration(registration_paths(layout), journal.get('registration', {}))
            if inventory_path.exists():
                saved_inventory = read_json(inventory_path)
                if saved_inventory.get('generation') != name:
                    raise RuntimeError('Unexpected inventory; manual review required')
            quarantine = safe_path(layout.state / 'recovery' / name)
            quarantine.mkdir(parents=True, exist_ok=True, mode=0o700)
            roots = ((layout.app, 'app'), (layout.runtime, 'runtime'), (layout.cache / 'uv', 'uv'))
            for root, label in roots:
                target = safe_path(quarantine / label)
                if root.exists() and target.exists():
                    raise ValueError('Recovery quarantine collision')
                if root.exists() and root.stat().st_dev != quarantine.stat().st_dev:
                    raise ValueError('Cross-filesystem recovery requires manual review')
            for root, label in roots:
                if root.exists():
                    os.rename(root, quarantine / label)
            if inventory_path.exists():
                inventory_path.unlink()
        else:
            raise RuntimeError('Ambiguous transaction; manual review required')
        archive_root = layout.state / 'recovery'
        archive_root = safe_path(archive_root)
        archive_root.mkdir(parents=True, exist_ok=True, mode=0o700)
        archive = safe_path(archive_root / ('recovered-' + name + '.json'))
        if archive.exists():
            if read_json(archive) != journal:
                raise RuntimeError('Recovery archive mismatch')
        else:
            atomic_json(archive, journal)
        layout.transaction.unlink()
        if active is None and not any(layout.management.iterdir()):
            layout.management.rmdir()
        return active


def install_preflight(layout, payload, allowed, *, reinstall=False):
    """Read-only install/update plan; repeat under the lock before mutation."""
    layout.validate()
    payload = safe_path(payload)
    roots = (layout.app, layout.runtime, layout.cache / 'uv')
    validate_separation([*roots, layout.management], [payload])
    if layout.transaction.exists():
        raise RecoveryRequired('Unfinished transaction; review install.sh --recover')
    info = verify_payload(payload, allowed)
    fingerprint = hashlib.sha256((payload / 'distribution-info.json').read_bytes()).hexdigest()
    old = load_active(layout)
    if old is None:
        for path in (*roots, layout.management):
            if path.exists():
                raise ValueError(f'Unmanaged existing directory: {path}')
    prior = read_json(layout.management / 'installed-files.json') if old else None
    if old:
        owned = prior.get('ownership')
        if (prior.get('generation') != old['active_generation']
                or not isinstance(owned, dict) or set(owned) != {str(path) for path in roots}):
            raise ValueError('Missing or mismatched ownership record; installation preserved')
        if set(p.name for p in layout.management.iterdir()) != {'installation-info.json', 'installed-files.json'}:
            raise ValueError('Unexpected management files; preserved')
        for path in roots:
            if inventory(path) != owned[str(path)]:
                raise ValueError(f'Ownership inventory mismatch: {path}')
    registration = registration_plan(layout, payload) if 'launcher/jazz-discography-lab' in allowed else {}
    if registration:
        verify_registration(registration, prior.get('registration', {}) if prior else {})
    same = bool(old and old.get('payload_fingerprint') == fingerprint and not reinstall)
    if same:
        active = layout.generation(old['active_generation'])
        verify_payload(active, allowed, installed=True)
        if hashlib.sha256((active / 'distribution-info.json').read_bytes()).hexdigest() != fingerprint:
            raise ValueError('Installed metadata mismatch')
        if not (active / '.venv/bin/python').is_file():
            raise ValueError('Installed Python missing; use --reinstall')
    elif old:
        _reject_shared_links(roots)
    return {'old': old, 'prior': prior, 'info': info, 'fingerprint': fingerprint,
            'same': same, 'registration': registration}


def install_generation(layout, payload, allowed, *, confirmed=False, reinstall=False,
                       runtime_builder=build_runtime, database_checker=check_database, initialize=False,
                       expected_plan=None):
    """Build and activate only after explicit confirmation."""
    if not confirmed:
        raise ValueError('Explicit confirmation required')
    layout.validate()
    payload = safe_path(payload)
    validate_separation([layout.app, layout.runtime, layout.management, layout.cache / 'uv'], [payload])
    verify_payload(payload, allowed)
    layout.lock.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with exclusive_lock(layout.lock):
        current = install_preflight(layout, payload, allowed, reinstall=reinstall)
        if expected_plan is not None and current != expected_plan:
            raise ValueError('Installation plan changed; review again')
        old, prior, info = current['old'], current['prior'], current['info']
        fingerprint, registration = current['fingerprint'], current['registration']
        roots = (layout.app, layout.runtime, layout.cache / 'uv')
        tracked = True
        if current['same']:
            return old
        name = 'g-' + uuid.uuid4().hex
        generation = layout.generation(name)
        layout.management.mkdir(parents=True, exist_ok=True, mode=0o700)
        journal = {'generation': name, 'old': old, 'phase': 'preparing',
                   'old_inventory': prior,
                   'fresh_roots': old is None}
        if old is not None:
            journal['phase'] = 'backing-up'
            journal['shared_backup'] = True
            journal['shared_modes'] = {label: _file_modes(path) for path, label in
                                       ((layout.runtime, 'runtime'), (layout.cache / 'uv', 'uv'))}
        atomic_json(layout.transaction, journal)
        if old is not None:
            _backup_shared(layout, journal)
        try:
            generation.mkdir(parents=True, mode=0o700)
            for relative in sorted(set(allowed) | {'distribution-info.json'}):
                source = safe_path(payload / relative)
                target = safe_path(generation / relative)
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open('xb') as stream:
                    stream.write(source.read_bytes())
                target.chmod(source.stat().st_mode & 0o755)
            verify_payload(generation, allowed)
            executable = runtime_builder(layout.runtime, layout.cache, generation)
            _reject_shared_links(roots)
            initialized = database_checker(executable, generation, layout.library)
            if initialize and not initialized:
                initialized = initialize_library(executable, generation, layout.library)
            new = {'format_version': 1, 'project': PROJECT, 'status': 'installed',
                   'active_generation': name, 'previous_generation': old['active_generation'] if old else None,
                   'payload_fingerprint': fingerprint, 'version': info['version'],
                   'source_commit': info['source_commit'], 'library_initialized': initialized}
            journal['registration'] = registration_snapshot(registration, prior.get('registration', {}) if prior else {})
            journal['phase'] = 'activating'
            atomic_json(layout.transaction, journal)
            registered = register(registration, prior.get('registration', {}) if prior else {})
            atomic_json(layout.management / 'installed-files.json', {'format_version': 1, 'generation': name, 'files': info['files'], 'previous_generation': new['previous_generation'],
                         'managed_roots': [str(layout.app), str(layout.runtime), str(layout.management), str(layout.cache / 'uv')],
                         'retained_generations': sorted(p.name for p in (layout.app / 'generations').iterdir()),
                         'ownership': {str(p): inventory(p) for p in roots} if tracked else None, 'registration': registered})
            atomic_json(layout.info, new)
        except BaseException:
            # Never remove a generation here: activation may have reached disk.
            # Persistent journal blocks further mutation until reviewed.
            raise
        if old is not None:
            _shared_backups(layout, journal)
        layout.transaction.unlink()
        return new


def _generation_plan(layout):
    layout.validate()
    if layout.transaction.exists():
        raise RecoveryRequired('Unfinished transaction; review install.sh --recover')
    active = load_active(layout)
    if not active:
        raise ValueError('No complete installation')
    record = read_json(layout.management / 'installed-files.json')
    if record.get('generation') != active['active_generation'] or record.get('previous_generation') != active.get('previous_generation'):
        raise ValueError('Generation metadata mismatch')
    roots = (layout.app, layout.runtime, layout.cache / 'uv')
    owned = record.get('ownership')
    if not isinstance(owned, dict) or set(owned) != {str(p) for p in roots}:
        raise ValueError('Missing ownership records')
    for root in roots:
        if inventory(root) != owned[str(root)]:
            raise ValueError(f'Ownership mismatch: {root}')
    names = record['retained_generations']
    actual = sorted(p.name for p in safe_path(layout.app / 'generations').iterdir())
    if sorted(names) != actual or len(set(names)) != len(names):
        raise ValueError('Generation list mismatch')
    keep = {active['active_generation'], active.get('previous_generation')}
    rows = []
    for name in actual:
        path = layout.generation(name)
        if not path.is_dir():
            raise ValueError('Invalid generation directory')
        rows.append((name, 'active' if name == active['active_generation'] else 'previous' if name in keep else 'candidate'))
    return record, rows


def list_generations(layout):
    with read_only_lock(layout.lock):
        return _generation_plan(layout)[1]


def prune_generations(layout, *, confirmed=False, expected=None):
    from .ownership import remove_verified_tree
    if not confirmed:
        raise ValueError('Explicit confirmation required')
    with exclusive_lock(layout.lock):
        record, rows = _generation_plan(layout)
        candidates = [name for name, status in rows if status == 'candidate']
        if candidates != expected:
            raise ValueError('Prune plan changed; review again')
        if not candidates:
            return []
        # Persistent marker blocks launch, install and uninstall after interruption.
        atomic_json(layout.transaction, {'phase': 'pruning', 'generation': record['generation'], 'candidates': candidates, 'old_inventory': record})
        _resume_prune(layout, read_json(layout.transaction))
        return candidates


def _resume_prune(layout, journal):
    """Resume only previously authorized removals; reject unexpected changes."""
    from copy import deepcopy
    from .ownership import remove_verified_tree
    old = journal['old_inventory']
    active = load_active(layout)
    candidates = journal['candidates']
    if not active or old['generation'] != active['active_generation'] or journal['generation'] != old['generation']:
        raise ValueError('Prune generation mismatch')
    if old.get('previous_generation') != active.get('previous_generation'):
        raise ValueError('Previous generation mismatch')
    if not candidates or len(set(candidates)) != len(candidates):
        raise ValueError('Invalid prune candidates')
    record = deepcopy(old)
    entries = record['ownership'][str(layout.app)]
    original = dict(entries)
    for name in candidates:
        layout.generation(name)
        if name not in record['retained_generations'] or name in (active['active_generation'], active.get('previous_generation')):
            raise ValueError('Protected or unknown generation')
        prefix = 'generations/' + name
        if entries.get(prefix) != ['directory']:
            raise ValueError('Missing generation ownership')
        for key in list(entries):
            if key == prefix or key.startswith(prefix + '/'):
                del entries[key]
        record['retained_generations'].remove(name)
    inventory_path = layout.management / 'installed-files.json'
    current = read_json(inventory_path)
    if current not in (old, record):
        raise ValueError('Unexpected prune inventory')
    for root in (layout.runtime, layout.cache / 'uv'):
        if inventory(root) != old['ownership'][str(root)]:
            raise ValueError('Shared ownership mismatch')
    actual = inventory(layout.app)
    if any(actual.get(key) != value for key, value in entries.items()) or any(original.get(key) != value for key, value in actual.items()):
        raise ValueError('Unexpected change during prune')
    if current == record and actual != entries:
        raise ValueError('Committed prune mismatch')
    for name in candidates:
        path = layout.generation(name)
        if path.exists():
            prefix = 'generations/' + name + '/'
            remaining = inventory(path)
            if any(original.get(prefix + key) != value for key, value in remaining.items()):
                raise ValueError('Unexpected candidate content')
            remove_verified_tree(path, remaining)
    if inventory(layout.app) != entries:
        raise ValueError('Post-prune ownership mismatch')
    atomic_json(inventory_path, record)
    layout.transaction.unlink()
