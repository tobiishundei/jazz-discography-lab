"""Interactive installer and shared management dialogue/logging."""
import argparse
import contextlib
import os
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from installer.common import (safe_path, verify_payload, validate_separation,
                              LockBusy, RecoveryRequired)
from installer.install import (Layout, install_generation, install_preflight,
                               recover_transaction, list_generations, prune_generations)
from installer.launcher import management_server, stop_verified_server


class Tee:
    def __init__(self, terminal, log):
        self.terminal, self.log = terminal, log

    def write(self, text):
        self.terminal.write(text)
        self.log.write(text)
        self.flush()
        return len(text)

    def flush(self):
        self.terminal.flush()
        self.log.flush()


class Dialogue:
    def __init__(self, lang):
        self.lang = lang

    def say(self, ja, en):
        print(ja if self.lang == 'ja' else en, flush=True)

    def confirm(self, ja, en):
        if not sys.stdin.isatty():
            self.say('対話端末での承認が必要です。', 'Interactive terminal confirmation required.')
            return False
        try:
            return input((ja if self.lang == 'ja' else en) + ' [y/N]: ').strip().lower() == 'y'
        except EOFError:
            return False

    def cancelled(self):
        self.say('中止しました。', 'Cancelled.')
        return 9

    def error(self, code, ja, en, detail=None):
        print(f'ERROR [{code}]: ' + (ja if self.lang == 'ja' else en), file=sys.stderr, flush=True)
        if detail is not None:
            print(str(detail), file=sys.stderr, flush=True)
        return code

    def describe_server(self, server):
        if server is None:
            self.say('アプリケーション: 停止中', 'Application: stopped')
        else:
            self.say('アプリケーション: 起動中（安全に識別済み）', 'Application: running (identity verified)')
            self.say('解析・登録・編集などの処理が完了していることを確認してください。',
                     'Ensure analysis, registration and editing operations are complete before stopping.')
            print('PID:', server['pid'], 'Port:', server['port'])

    def stop_approved(self, layout, expected):
        if management_server(layout) != expected:
            raise LockBusy('Server or lock state changed; review operation again')
        if expected is not None:
            self.say('アプリケーションを停止しています...', 'Stopping application...')
            stop_verified_server(layout, expected)
            self.say('停止を確認しました。', 'Application stop confirmed.')

    def describe_installation(self, active):
        if active:
            self.say('現在のインストール:', 'Current installation:')
            print('Version:', active.get('version', '?'))
            print('Source commit:', active.get('source_commit', '?'))
            print('Payload fingerprint:', active.get('payload_fingerprint', '?'))
        else:
            self.say('現在: 未インストール', 'Current: not installed')


@contextlib.contextmanager
def operation_log(layout, operation, check):
    if check:
        yield
        return
    logs = safe_path(layout.state / 'logs')
    logs.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = safe_path(logs / f'{operation}-{time.time_ns()}.log')
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as stream:
        with contextlib.redirect_stdout(Tee(sys.stdout, stream)), contextlib.redirect_stderr(Tee(sys.stderr, stream)):
            print('Log:', path)
            yield


def manage(layout, dialogue, operation, check, action):
    """Every management failure is visible; only actual lock contention is code 8."""
    def invoke():
        try:
            return action()
        except LockBusy as exc:
            return dialogue.error(8, 'ロック競合または安全に停止できない状態です。管理操作を中止しました。',
                                  'Lock busy or safe stop unavailable; management operation stopped.', exc)
        except RecoveryRequired as exc:
            return dialogue.error(10, '未完了処理の復旧確認が必要です。', 'Review recovery of unfinished transaction.', exc)
        except (EOFError, KeyboardInterrupt):
            if not check and layout.transaction.exists():
                return dialogue.error(10, '処理が中断されました。復旧確認が必要です。',
                                      'Operation interrupted; review recovery of unfinished transaction.')
            return dialogue.cancelled()
        except subprocess.CalledProcessError as exc:
            return dialogue.error(6, '外部コマンドの実行に失敗しました。', 'External command failed.', exc)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            code = 10 if not check and layout.transaction.exists() else 5
            return dialogue.error(code, '管理情報・ファイル・実行条件を確認してください。',
                                  'Check management metadata, files and operation conditions.', exc)
        except Exception as exc:
            code = 10 if not check and layout.transaction.exists() else 1
            return dialogue.error(code, '処理に失敗しました。', 'Operation failed.', f'{type(exc).__name__}: {exc}')
    try:
        with operation_log(layout, operation, check):
            result = invoke()
            if not check:
                print('Exit code:', result)
            return result
    except (OSError, ValueError) as exc:
        return dialogue.error(3, '操作ログを作成または出力できません。再実行前に状態を確認してください。',
                              'Cannot create or write operation log; review state before retrying.', exc)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Jazz Discography Lab Installer')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--recover', action='store_true')
    parser.add_argument('--check', action='store_true')
    mode.add_argument('--list-generations', action='store_true')
    mode.add_argument('--prune', action='store_true')
    mode.add_argument('--reinstall', action='store_true')
    parser.add_argument('--lang', choices=('ja', 'en'), default='ja' if os.environ.get('LANG', '').startswith('ja') else 'en')
    args = parser.parse_args(argv)
    if args.check and (args.recover or args.reinstall or args.list_generations):
        parser.error('--check incompatible with selected operation')
    d = Dialogue(args.lang)
    try:
        if os.geteuid() == 0 or platform.machine() != 'x86_64' or sys.version_info < (3, 10):
            return d.error(3, '非対応の実行環境です。', 'Unsupported environment (root, architecture or Python).')
        release = platform.freedesktop_os_release()
        if release.get('ID') not in ('ubuntu', 'fedora') or not Path('/usr/bin/curl').is_file():
            return d.error(3, 'OSまたは必須コマンドが非対応です。', 'Unsupported OS or missing curl.')
        layout = Layout.resolve(Path.home(), os.environ)
    except (OSError, ValueError, KeyError) as exc:
        return d.error(3, '実行環境の確認に失敗しました。', 'Environment validation failed.', exc)

    def action():
        payload = Path(__file__).resolve().parents[1]
        # The trusted allowlist is not derived from untrusted payload metadata.
        from installer.allowed import ALLOWED
        try:
            info = verify_payload(payload, ALLOWED)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            return d.error(4, '配布ファイルの確認に失敗しました。', 'Payload verification failed.', exc)
        validate_separation([layout.app, layout.runtime, layout.management, layout.cache / 'uv'], [payload])
        if args.list_generations or args.prune:
            rows = list_generations(layout)
            for name, status in rows:
                print(name, status)
            candidates = [name for name, status in rows if status == 'candidate']
            if args.list_generations or args.check or not candidates:
                return 0
            if not d.confirm('旧世代を削除しますか？', 'Remove listed candidate generations?'):
                return d.cancelled()
            prune_generations(layout, confirmed=True, expected=candidates)
            return 0
        if args.recover:
            if not d.confirm('未完了処理の復旧を実行しますか？', 'Recover unfinished installation?'):
                return d.cancelled()
            recover_transaction(layout)
            return 0
        if layout.transaction.exists():
            raise RecoveryRequired('Unfinished transaction; review install.sh --recover')
        for path in (layout.app, layout.runtime, layout.management, layout.cache / 'uv'):
            ancestor = path
            while not ancestor.exists():
                ancestor = ancestor.parent
            if not os.access(ancestor, os.W_OK | os.X_OK) or shutil.disk_usage(ancestor).free < 1024**3:
                return d.error(3, '書き込み権限または空き容量が不足しています。', 'Insufficient permissions or free space (1 GiB minimum).')
        plan = install_preflight(layout, payload, ALLOWED, reinstall=args.reinstall)
        old, info = plan['old'], plan['info']
        d.say('配布ファイル・既存管理情報確認成功', 'Payload and existing management verification successful')
        d.describe_installation(old)
        d.say('導入する配布物:', 'Requested distribution:')
        print('Version:', info['version'], '\nSource commit:', info['source_commit'], '\nBuild mode:', info.get('build_mode', '?'), '\nPayload fingerprint:', plan['fingerprint'])
        print('Application:', layout.app, '\nLibrary:', layout.library)
        d.say('既存研究資産は削除しません。', 'Existing research assets will not be deleted.')
        server = management_server(layout)
        if plan['same']:
            d.say('同一配布物です。変更・停止は不要です。', 'Identical distribution; no change or stop required.')
            return 0
        d.say('再インストール' if args.reinstall else '更新' if old else '新規インストール',
              'Reinstall' if args.reinstall else 'Update' if old else 'New installation')
        d.describe_server(server)
        if args.check:
            d.say('確認のみ。停止・導入は実行しません。', 'Check only; no stop or installation performed.')
            return 0
        if server is not None:
            approved = d.confirm('アプリケーションを停止し、外部通信を伴う導入を開始しますか？',
                                 'Stop the application and start installation with network access?')
        else:
            approved = d.confirm('外部通信を伴う導入を開始しますか？', 'Start installation with network access?')
        if not approved:
            return d.cancelled()
        initialize = not (layout.library / 'jazz-discography-lab.sqlite3').exists() and d.confirm('新規研究DBを作成しますか？', 'Initialize a new research database?')
        if server is not None and install_preflight(layout, payload, ALLOWED, reinstall=args.reinstall) != plan:
            raise ValueError('Installation plan changed; review again')
        d.stop_approved(layout, server)
        result = install_generation(layout, payload, ALLOWED, confirmed=True, reinstall=args.reinstall,
                                    initialize=initialize, expected_plan=plan)
        print('Active generation:', result['active_generation'])
        d.say('導入完了。', 'Installation complete.')
        if not result['library_initialized']:
            d.say('研究DBは未初期化です。', 'Research database is not initialized.')
        return 0

    return manage(layout, d, 'install', args.check or args.list_generations, action)


if __name__ == '__main__':
    raise SystemExit(main())
