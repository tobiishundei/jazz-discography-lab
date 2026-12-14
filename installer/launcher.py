"""Linux launcher core; the server itself retains the installation lock."""
import argparse
import fcntl
import os
import signal
import socket
import stat
import subprocess
import sys
import time
import select
import urllib.request
from pathlib import Path

from .common import atomic_json, read_json, safe_path, lock_busy, LockBusy
from .install import Layout, load_active


def identity(pid):
    if type(pid) is not int or pid <= 1:
        raise ValueError('Invalid PID')
    raw = Path(f'/proc/{pid}/stat').read_text()
    return raw.rsplit(')', 1)[1].split()[19]


def state_path(layout):
    return safe_path(layout.state / 'launcher/server-info.json')


def live(layout):
    path = state_path(layout)
    if not path.exists():
        return None
    record = read_json(path)
    try:
        if identity(record['pid']) != record['start']:
            return None
        proc = Path(f"/proc/{record['pid']}")
        if (proc / 'stat').read_text().rsplit(')', 1)[1].split()[0] in ('Z', 'X', 'x'):
            return None
        if proc.stat().st_uid != os.getuid():
            raise ValueError('Unexpected process owner')
        args = (proc / 'cmdline').read_bytes().split(b'\0')
        if args[:4] != [os.fsencode(record['python']), b'-B', b'-m', b'jdl.web']:
            raise ValueError('Unexpected process command')
        if os.readlink(proc / 'cwd') != record['generation']:
            raise ValueError('Unexpected process directory')
        return record
    except (FileNotFoundError, ProcessLookupError):
        return None


def _btrfs_mount_device_matches(proc, fdinfo, device):
    """Btrfs stat device can differ from the superblock device in lock rows.

    Resolve only the mount of this already matched fd, in its own namespace.
    Never accept an inode-only or arbitrary alternate device match.
    """
    mount_ids = [line.split(':', 1)[1].strip() for line in fdinfo
                 if line.startswith('mnt_id:')]
    if len(mount_ids) != 1 or not mount_ids[0].isdigit():
        return False
    matches = []
    for line in (proc / 'mountinfo').read_text().splitlines():
        left, sep, right = line.partition(' - ')
        fields, fs = left.split(), right.split()
        if fields and fields[0] == mount_ids[0]:
            if not sep or len(fields) < 6 or len(fs) < 3:
                return False
            matches.append((fs[0], fields[2]))
    return matches == [('btrfs', f'{device[0]}:{device[1]}')]


def _holds_lock(layout, pid):
    """Require the server's own exclusive flock on the current lock inode."""
    lock = safe_path(layout.lock).lstat()
    if not stat.S_ISREG(lock.st_mode):
        return False
    key = (lock.st_dev, lock.st_ino)
    stat_device = (os.major(lock.st_dev), os.minor(lock.st_dev))
    proc = Path(f'/proc/{pid}')
    for fd in (proc / 'fdinfo').iterdir():
        try:
            fd_path = proc / 'fd' / fd.name
            target = fd_path.stat()
            if not stat.S_ISREG(target.st_mode) or (target.st_dev, target.st_ino) != key:
                continue
            fdinfo = fd.read_text().splitlines()
            for line in fdinfo:
                fields = line.split()
                if len(fields) != 9 or fields[0] != 'lock:':
                    continue
                if fields[2:6] != ['FLOCK', 'ADVISORY', 'WRITE', str(pid)]:
                    continue
                major, minor, inode = fields[6].split(':')
                device = (int(major, 16), int(minor, 16))
                if int(inode) != lock.st_ino or fields[7:] != ['0', 'EOF']:
                    continue
                if device != stat_device and not _btrfs_mount_device_matches(proc, fdinfo, device):
                    continue
                # Recheck the descriptor, lock path and kernel record, not just the inode.
                current = safe_path(layout.lock).lstat()
                target = fd_path.stat()
                return (stat.S_ISREG(current.st_mode) and stat.S_ISREG(target.st_mode)
                        and (current.st_dev, current.st_ino) == key
                        and (target.st_dev, target.st_ino) == key
                        and fd.read_text().splitlines() == fdinfo)
        except FileNotFoundError:
            continue
    return False


def management_server(layout):
    """Return an exact, stoppable server record, or None when safely stopped.

    Never guess the lock holder from a PID, port or process name alone.
    """
    layout.validate()
    busy = lock_busy(layout.lock)
    try:
        record = live(layout)
        if not busy:
            if record is not None:
                raise ValueError('Live server without its installation lock')
            return None
        if record is None:
            raise ValueError('No matching launcher record')
        active = load_active(layout)
        if not active:
            raise ValueError('No active installation')
        generation = layout.generation(active['active_generation'])
        executable = generation / '.venv/bin/python'
        resolved = executable.resolve(strict=True)
        if (record['generation'] != str(generation) or record['python'] != str(executable)
                or not resolved.is_relative_to(layout.runtime / 'python')):
            raise ValueError('Unexpected active executable or generation')
        pid = record['pid']
        proc = Path(f'/proc/{pid}')
        if type(record['port']) is not int or not 1 <= record['port'] <= 65535:
            raise ValueError('Invalid server port')
        args = [str(executable), '-B', '-m', 'jdl.web', '--mode', 'user', '--port', str(record['port']), '--library-root', str(layout.library)]
        if ((proc / 'cmdline').read_bytes() != b'\0'.join(map(os.fsencode, args)) + b'\0'
                or not os.path.samefile(proc / 'exe', resolved)
                or not _holds_lock(layout, pid)
                or live(layout) != record):
            raise ValueError('Server identity or lock ownership mismatch')
        return record
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError) as exc:
        raise LockBusy('Cannot safely identify installation lock holder: ' + str(exc)) from exc


def stop_verified_server(layout, expected):
    """Stop only the previously approved process, without SIGKILL fallback."""
    try:
        if expected is None or management_server(layout) != expected:
            raise ValueError('Server changed; review operation again')
        fd = os.pidfd_open(expected['pid'])
        try:
            if management_server(layout) != expected:
                raise ValueError('Server identity changed')
            signal.pidfd_send_signal(fd, signal.SIGTERM)
            poll = select.poll()
            poll.register(fd, select.POLLIN)
            if not any(events & select.POLLIN for _, events in poll.poll(10000)):
                raise ValueError('Server did not stop within 10 seconds')
        finally:
            os.close(fd)
        if management_server(layout) is not None:
            raise ValueError('Another server started; review operation again')
    except (OSError, ValueError, KeyError, AttributeError) as exc:
        raise LockBusy('Safe server stop failed: ' + str(exc)) from exc


def worker(layout, port):
    layout.validate()
    layout.lock.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(safe_path(layout.lock), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        raise ValueError('Invalid lock')
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    if layout.transaction.exists():
        raise ValueError('Unfinished installation')
    active = load_active(layout)
    if not active:
        raise ValueError('Not installed')
    generation = layout.generation(active['active_generation'])
    executable = generation / '.venv/bin/python'
    if not executable.is_file() or not (layout.library / 'jazz-discography-lab.sqlite3').is_file():
        raise ValueError('Runtime or research database missing')
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', port))
    path = state_path(layout)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    atomic_json(path, {'pid': os.getpid(), 'start': identity(os.getpid()), 'python': str(executable), 'generation': str(generation), 'port': port})
    os.chdir(generation)
    os.set_inheritable(fd, True)
    env = dict(os.environ)
    for key in ('PYTHONPATH', 'PYTHONHOME', 'PYTHONSTARTUP'):
        env.pop(key, None)
    os.execve(executable, [str(executable), '-B', '-m', 'jdl.web', '--mode', 'user', '--port', str(port), '--library-root', str(layout.library)], env)


def start(layout, port, browser=False):
    record = live(layout)
    child = None
    if record is None:
        logs = safe_path(layout.state / 'logs')
        logs.mkdir(parents=True, exist_ok=True, mode=0o700)
        log = logs / f'web-{time.time_ns()}.log'
        with log.open('xb') as output:
            child = subprocess.Popen(
                [sys.executable, '-B', '-m', 'installer.launcher', 'serve', '--port', str(port)],
                cwd=Path(__file__).resolve().parents[1],
                stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
                start_new_session=True)
    deadline = time.monotonic() + 20
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    while time.monotonic() < deadline:
        if child is not None and child.poll() is not None:
            raise ValueError(f'Server startup failed; see {log}')
        record = live(layout)
        if record and (child is None or record['pid'] == child.pid):
            url = f"http://127.0.0.1:{record['port']}/"
            try:
                with opener.open(url, timeout=1) as response:
                    ready = response.status == 200
            except OSError:
                ready = False
            if ready and live(layout) == record:
                print(url)
                if browser:
                    subprocess.Popen(['xdg-open', url], stdin=subprocess.DEVNULL,
                                     start_new_session=True)
                return 0
        time.sleep(0.1)
    raise ValueError('Server readiness not confirmed; use status and stop to inspect')


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('operation', choices=('serve', 'status', 'stop', 'start', 'open'), default='open', nargs='?')
    parser.add_argument('--port', type=int, default=17565)
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error('Invalid port')
    try:
        layout = Layout.resolve(Path.home(), os.environ)
        if args.operation == 'serve':
            worker(layout, args.port)
        if args.operation in ('start', 'open'):
            return start(layout, args.port, args.operation == 'open')
        record = management_server(layout) if args.operation == 'stop' else live(layout)
        if not record:
            print('Not running')
            return 0
        if args.operation == 'stop':
            stop_verified_server(layout, record)
        print(record)
        return 0
    except (OSError, ValueError, KeyError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
