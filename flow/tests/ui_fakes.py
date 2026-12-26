"""A fake UIA tree, backend and clock for the UI server tests (no platform library)."""
from __future__ import annotations

import heapq
import itertools

from truestep_pywinauto.ui_server.model import Backend, Clock, Node
from truestep_pywinauto.ui_server.selectors import walk

_ids = itertools.count(1)


def N(name="", ct="Pane", children=(), pid=100, **kw) -> Node:
    n = Node(name=name, control_type=ct, process_id=pid, runtime_id=(42, next(_ids)), process_name=kw.pop("process_name", "app"),
             children=list(children), **kw)
    return n


class FakeClock(Clock):
    """Time only moves when something sleeps or a fake probe 'takes time'. Scheduled actions run when their time has come."""

    def __init__(self):
        self.t = 0.0
        self._q: list = []
        self._seq = itertools.count()

    def now(self):
        return self.t

    def wall(self):
        return 1000.0 + self.t

    def at(self, t, fn):
        heapq.heappush(self._q, (t, next(self._seq), fn))

    def advance(self, dt):
        end = self.t + dt
        while self._q and self._q[0][0] <= end:
            t, _, fn = heapq.heappop(self._q)
            self.t = max(self.t, t)
            fn()
        self.t = end

    def sleep(self, s):
        self.advance(s)


class FakeBackend(Backend):  # type: ignore[misc]
    def __init__(self, clock: FakeClock, windows: list[Node]):
        self.clock, self.windows = clock, windows
        self.focus: Node = windows[0]
        self.fg: Node = windows[0]
        self.values: dict = {}            # runtime_id -> str (nodes with a Value pattern)
        self.caret: dict = {}             # runtime_id -> 'end' | 'other' | 'selection' | None
        self.sent: list = []              # (keys, delay)
        self.clicked: list = []
        self.invoked: list = []
        self.on_send = None               # fn(keys) run when keys are sent
        self.on_click = None
        self.raise_on = {}                # method -> exception
        self.probe_cost = 0.0             # seconds each tree search takes

    def _maybe_raise(self, m):
        if m in self.raise_on:
            raise self.raise_on[m]

    # tree
    def top_windows(self):
        self._maybe_raise("top_windows"); self.clock.advance(self.probe_cost); return list(self.windows)

    def descendants(self, root, step):
        self.clock.advance(self.probe_cost); return walk(root)

    def focused(self): return self.focus
    def foreground(self): return self.fg

    def top_of(self, node):
        for w in self.windows:
            if w.same(node) or any(d.same(node) for d in walk(w)):
                return w
        raise LookupError("not in the tree")

    def find_named(self, top, name):
        if top.name == name:
            return top
        return next((d for d in walk(top) if d.name == name), None)

    def windows_of(self, pid): return {w.runtime_id: w.name for w in self.windows if w.process_id == pid}
    def name_of(self, node): return node.name
    def value_of(self, node): return self.values.get(node.runtime_id)
    def caret_state(self, node): return self.caret.get(node.runtime_id)

    def set_focus(self, node):
        self._maybe_raise("set_focus"); self.focus = node

    def has_keyboard_focus(self, node): return self.focus.same(node)

    def invoke(self, node):
        self._maybe_raise("invoke"); self.invoked.append(node)
        if self.on_click: self.on_click(node)

    def click(self, node):
        self._maybe_raise("click"); self.clicked.append(node)
        if self.on_click: self.on_click(node)

    def send_keys(self, keys, delay_ms):
        self._maybe_raise("send_keys"); self.sent.append((keys, delay_ms))
        if self.on_send: self.on_send(keys)


def sel(ref, *window, path=None):
    d = {"ref": ref, "window": list(window)}
    if path is not None:
        d["path"] = path
    return d


def step(name=None, ct=None, index=None, **match):
    m = {k: {"eq": v} for k, v in match.items()}
    if name is not None:
        m["Name"] = {"eq": name}
    s = {"match": m}
    if ct: s["controlType"] = ct
    if index is not None: s["index"] = index
    return s
