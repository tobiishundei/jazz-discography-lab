"""Bounded, process-local progress for synchronous source operations.

No worker, database, source bytes or Flask session cookie is stored here.
"""
from dataclasses import dataclass, field
from threading import Lock
from time import monotonic
import re

STAGES = {'analysis': tuple(f'AP-{n:02d}' for n in range(1, 7)),
          'registration': tuple(f'RP-{n:02d}' for n in range(1, 5))}


@dataclass
class Operation:
    owner: str
    kind: str
    started: float
    updated: float
    tracked: bool
    stages: dict = field(default_factory=dict)
    state: str = 'running'
    ended: float | None = None
    result: tuple | None = None


class Progress:
    def __init__(self, *, clock=monotonic, ttl=900, limit=16):
        self.clock, self.ttl, self.limit = clock, ttl, limit
        self.lock = Lock()
        self.entries = {}
        self.active = None

    def _prune(self, now):
        for key, op in list(self.entries.items()):
            if op.ended is not None and now - op.ended >= self.ttl:
                del self.entries[key]
        done = sorted((op.ended, key) for key, op in self.entries.items()
                      if op.ended is not None)
        for _, key in done[:max(0, len(done) - self.limit)]:
            del self.entries[key]

    def begin(self, key, owner, kind, *, tracked):
        if not isinstance(key, str) or not re.fullmatch(r'[0-9a-f]{32}', key):
            return 'invalid'
        with self.lock:
            now = self.clock()
            self._prune(now)
            if key in self.entries:
                return 'duplicate'
            if self.active is not None:
                return 'busy'
            op = Operation(owner, kind, now, now, tracked,
                           dict.fromkeys(STAGES[kind], 'pending'))
            self.entries[key] = op
            self.active = key
            return None

    def stage(self, key, stage, *, skip=False):
        with self.lock:
            op = self.entries[key]
            if op.state != 'running' or stage not in op.stages:
                return
            # Only explicit forward transitions; a prior active stage completed
            # when the next real processing boundary is reached.
            if next((name for name, value in op.stages.items() if value == 'pending'), None) != stage:
                return
            for name in op.stages:
                if name == stage:
                    break
                if op.stages[name] == 'running':
                    op.stages[name] = 'done'
            op.stages[stage] = 'skipped' if skip else 'running'
            op.updated = self.clock()

    def finish(self, key, state, result=None):
        with self.lock:
            op = self.entries[key]
            if op.state != 'running':
                return
            for name, value in op.stages.items():
                if value == 'running':
                    op.stages[name] = {'completed': 'done', 'failed': 'failed'}.get(state, 'unknown')
            op.state, op.result = state, result
            op.ended = op.updated = self.clock()
            self.active = None
            if not op.tracked:
                del self.entries[key]
            self._prune(op.ended)

    def snapshot(self, key, owner):
        with self.lock:
            now = self.clock()
            self._prune(now)
            op = self.entries.get(key)
            if not op or not op.tracked or op.owner != owner:
                return None
            return dict(kind=op.kind, state=op.state, stages=dict(op.stages),
                        elapsed=int((op.ended if op.ended is not None else now) - op.started),
                        result_available=op.result is not None)

    def result(self, key, owner):
        with self.lock:
            self._prune(self.clock())
            op = self.entries.get(key)
            if op and op.tracked and op.owner == owner:
                return op.result
            return None
