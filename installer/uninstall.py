"""Conservative uninstall for installations with complete ownership records."""
import argparse
import os
import sys
from pathlib import Path

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from installer.common import (atomic_json, exclusive_lock, read_json, safe_path,
                              RecoveryRequired, overlaps)
from installer.install import Layout, load_active
from installer.ownership import inventory, remove_verified_tree
from installer.cli import Dialogue, manage
from installer.launcher import management_server
from installer.registration import registration_paths, verify_registration, digest


def plan(layout):
    layout.validate()
    active = load_active(layout)
    if layout.transaction.exists():
        raise RecoveryRequired('Unfinished transaction; review install.sh --recover')
    if not active:
        raise ValueError('No complete installation; remaining files preserved')
    record = read_json(layout.management / 'installed-files.json')
    roots = (layout.app, layout.runtime, layout.cache / 'uv')
    owned = record.get('ownership')
    if record.get('generation') != active['active_generation'] or not isinstance(owned, dict) or set(owned) != {str(p) for p in roots}:
        raise ValueError('Complete ownership inventory required; legacy installation preserved')
    if set(p.name for p in layout.management.iterdir()) != {'installation-info.json', 'installed-files.json'}:
        raise ValueError('Unexpected management files; preserved')
    for root in roots:
        if not root.is_dir() or inventory(root) != owned[str(root)]:
            raise ValueError(f'Ownership mismatch: {root}')
    verify_registration(registration_paths(layout), record.get('registration', {}), removal=True)
    return [(root, owned[str(root)]) for root in roots] + [(layout.management, inventory(layout.management))]


def uninstall(layout, *, confirmed=False, expected_targets=None):
    if not confirmed:
        raise ValueError('Explicit confirmation required')
    with exclusive_lock(layout.lock):
        targets = plan(layout)
        if expected_targets is not None and targets != expected_targets:
            raise ValueError('Uninstall plan changed; review again')
        record = read_json(layout.management / 'installed-files.json')
        journal = {'phase': 'uninstalling', 'generation': record['generation'],
                   'targets': {str(root): expected for root, expected in targets},
                   'registration': record.get('registration', {})}
        atomic_json(layout.transaction, journal)
        resume_uninstall(layout, journal)


def resume_uninstall(layout, journal):
    """Resume the previously confirmed plan under the common lock."""
    layout.validate()
    roots = (layout.app, layout.runtime, layout.cache / 'uv', layout.management)
    targets = journal['targets']
    if set(targets) != {str(p) for p in roots}:
        raise ValueError('Invalid uninstall targets')
    paths = registration_paths(layout)
    prior = journal['registration']
    if not isinstance(prior, dict) or not set(prior) <= set(paths):
        raise ValueError('Invalid registration record')
    for name in paths:
        p = safe_path(Path(name))
        if p.exists() and digest(p) != prior.get(name):
            raise ValueError('Unexpected registration content')
    for root in roots:
        actual = inventory(root)
        if root == layout.management:
            actual.pop('transaction.json', None)
        if any(targets[str(root)].get(k) != v for k, v in actual.items()):
            raise ValueError('Unexpected uninstall content')
    for name in prior:
        p = safe_path(Path(name))
        if p.exists():
            if digest(p) != prior[name]:
                raise ValueError('Registration changed')
            p.unlink()
    for root in roots[:-1]:
        if root.exists():
            actual = inventory(root)
            if any(targets[str(root)].get(k) != v for k, v in actual.items()):
                raise ValueError('Unexpected uninstall content')
            remove_verified_tree(root, actual)
    for name in ('installation-info.json', 'installed-files.json'):
        p = safe_path(layout.management / name)
        if p.exists():
            if inventory(layout.management).get(name) != targets[str(layout.management)].get(name):
                raise ValueError('Management changed')
            p.unlink()
    if set(p.name for p in layout.management.iterdir()) != {'transaction.json'}:
        raise ValueError('Unexpected management files')
    layout.transaction.unlink()
    layout.management.rmdir()


def managed_roots(layout):
    return (layout.app, layout.runtime, layout.cache / 'uv', layout.management)


def prepare_uninstall(layout, source):
    """Distinguish clean absence from incomplete or unmanaged remnants."""
    layout.validate()
    if any(overlaps(root, source) for root in managed_roots(layout)):
        raise ValueError('Cannot uninstall from inside the installed application. Extract a user distribution outside the installation and run its uninstall.sh there.')
    if layout.transaction.exists():
        raise RecoveryRequired('Unfinished transaction; review install.sh --recover')
    if load_active(layout) is None:
        if any(root.exists() for root in managed_roots(layout)) or any(Path(p).exists() for p in registration_paths(layout)):
            raise ValueError('Unmanaged installation remnants; preserved for review')
        return []
    return plan(layout)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Jazz Discography Lab Uninstaller')
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--lang', choices=('ja', 'en'), default='ja' if os.environ.get('LANG', '').startswith('ja') else 'en')
    args = parser.parse_args(argv)
    d = Dialogue(args.lang)
    try:
        if os.geteuid() == 0:
            return d.error(3, 'rootでは実行できません。', 'Do not run as root.')
        layout = Layout.resolve(Path.home(), os.environ)
    except (ValueError, OSError, KeyError) as exc:
        return d.error(3, '実行環境の確認に失敗しました。', 'Environment validation failed.', exc)

    def action():
        source = Path(__file__).resolve().parents[1]
        if any(overlaps(root, source) for root in managed_roots(layout)):
            return d.error(5, 'インストール済みアプリ内部からは削除できません。配布ZIPを管理対象外に展開し、その uninstall.sh を実行してください。',
                           'Cannot uninstall from inside the installed application. Extract a user distribution outside the installation and run its uninstall.sh.', source)
        targets = prepare_uninstall(layout, source)
        d.describe_installation(load_active(layout))
        server = management_server(layout)
        if not targets:
            d.say('削除対象はありません。', 'Nothing to uninstall.')
            return 0
        d.say('削除対象:', 'Removal targets:')
        for path, _ in targets:
            print(path)
        d.say('研究資産・設定・ログは保全します。', 'Research assets, settings and logs are preserved.')
        d.describe_server(server)
        if args.check:
            d.say('確認のみ。停止・削除は実行しません。', 'Check only; no stop or removal performed.')
            return 0
        if server is not None:
            approved = d.confirm('アプリケーションを停止して削除しますか？', 'Stop the application and uninstall?')
        else:
            approved = d.confirm('削除しますか？', 'Uninstall?')
        if not approved:
            return d.cancelled()
        if server is not None and prepare_uninstall(layout, source) != targets:
            raise ValueError('Uninstall plan changed; review again')
        d.stop_approved(layout, server)
        uninstall(layout, confirmed=True, expected_targets=targets)
        d.say('削除完了。研究資産・設定・ログは保全しました。', 'Uninstallation complete. Research assets, settings and logs preserved.')
        return 0

    return manage(layout, d, 'uninstall', args.check, action)


if __name__ == '__main__':
    raise SystemExit(main())
