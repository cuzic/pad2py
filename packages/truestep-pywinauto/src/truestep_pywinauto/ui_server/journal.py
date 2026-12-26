"""The L0 call journal: one append-only file, ``Started`` before the effect, ``Finished`` after (ui.md section 5.4, 9.4).

L0 never resumes a run and never re-executes a call. A ``callId`` seen again is answered from the journal:

* same ``callId``, other arguments: ``IdempotencyKeyReused`` (BeforeEffect);
* ``Finished``: the recorded result (or the recorded error), marked ``replayed``;
* ``Started`` only, owner alive (this process or another one): ``InFlight`` (BeforeEffect);
* ``Started`` only, owner dead: ``OutcomeUnknown`` (MaybeAfterEffect). The input may or may not have arrived: a person decides.

Argument values are never stored: the fingerprint is an HMAC of the canonical arguments with a key kept in the journal
directory (file mode 0600). A row is one JSON line, written with ``fsync``.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sys
import threading
from typing import Callable, Optional

from .model import Clock, ToolError

JOURNAL_FILE = "ui-journal.jsonl"
KEY_FILE = "ui-journal.key"


def canonical(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _start_time(pid: int) -> Optional[str]:
    """A token that changes when the pid is reused, or None when it cannot be read."""
    try:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes
            k = ctypes.windll.kernel32
            h = k.OpenProcess(0x1000, False, pid)
            if not h:
                return None
            try:
                c, e, kt, ut = (wintypes.FILETIME() for _ in range(4))
                if not k.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(e), ctypes.byref(kt), ctypes.byref(ut)):
                    return None
                return str((c.dwHighDateTime << 32) | c.dwLowDateTime)
            finally:
                k.CloseHandle(h)
        with open(f"/proc/{pid}/stat", "rb") as f:
            return f.read().rsplit(b")", 1)[1].split()[19].decode()
    except Exception:
        return None


def current_owner() -> dict:
    pid = os.getpid()
    return {"pid": pid, "start": _start_time(pid)}


def win_pid_gone(pid: int, kernel32=None, last_error=None) -> bool:
    """Windows: True only on evidence that no live process has this pid. OpenProcess fails with ERROR_INVALID_PARAMETER (87) for a
    pid that does not exist (and with ERROR_ACCESS_DENIED for one that does but is not ours); a handle to a process that has
    exited still opens, so the exit code is read too. Both parameters are for tests."""
    import ctypes
    if kernel32 is None:
        kernel32, last_error = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.get_last_error
    h = kernel32.OpenProcess(0x1000, False, pid)
    if not h:
        return last_error() == 87
    try:
        code = ctypes.c_ulong()
        return bool(kernel32.GetExitCodeProcess(h, ctypes.byref(code))) and code.value != 259     # STILL_ACTIVE
    finally:
        kernel32.CloseHandle(h)


def owner_alive(owner: dict) -> bool:
    """Dead only on evidence (the process is gone, or its start time differs: the pid was reused). Doubt means alive."""
    pid, start = owner.get("pid"), owner.get("start")
    if pid == os.getpid():
        return True
    now = _start_time(pid)
    if now is None:
        # cannot read it: dead only if the pid does not exist at all
        try:
            if sys.platform == "win32":
                return not win_pid_gone(pid)
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
        except Exception:
            return True
    return start is None or now == start


class Journal:
    def __init__(self, directory: str, clock: Clock | None = None,
                 owner: Callable[[], dict] = current_owner, alive: Callable[[dict], bool] = owner_alive):
        os.makedirs(directory, exist_ok=True)
        self.dir = directory
        self.path = os.path.join(directory, JOURNAL_FILE)
        self.clock, self._owner, self._alive = clock or Clock(), owner, alive
        self._lock = threading.Lock()
        self._key = self._load_key(os.path.join(directory, KEY_FILE))

    @staticmethod
    def _load_key(p: str) -> bytes:
        if os.path.exists(p):
            with open(p, "rb") as f:
                return f.read()
        key = secrets.token_bytes(32)
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(key)
        return key

    def fingerprint(self, tool: str, args: dict) -> str:
        a = {k: v for k, v in args.items() if k != "callId"}
        return hmac.new(self._key, canonical([tool, a]), hashlib.sha256).hexdigest()[:32]

    def rows(self, call_id: str) -> list[dict]:
        if not os.path.exists(self.path):
            return []
        out = []
        with open(self.path, encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                try:
                    r = json.loads(line)
                except ValueError:
                    continue            # a torn last line: the effect was never started after it
                if r.get("callId") == call_id:
                    out.append(r)
        return out

    def _append(self, row: dict) -> None:
        with open(self.path, "ab") as f:
            f.write(canonical(row) + b"\n")
            f.flush()
            os.fsync(f.fileno())

    def begin(self, tool: str, args: dict) -> "Call":
        """Look the ``callId`` up. Returns a ``Call`` to run, or raises / returns the recorded answer through ``Replay``."""
        cid = args["callId"]
        fp = self.fingerprint(tool, args)
        with self._lock:
            rows = self.rows(cid)
            for r in rows:
                if r.get("fp") != fp:
                    raise ToolError("IdempotencyKeyReused", f"callId {cid} was used with other arguments")
            fin = [r for r in rows if r["ev"] == "Finished"]
            if fin:
                raise Replay(fin[-1])
            unknown = ToolError("OutcomeUnknown", f"callId {cid}: started by a process that is gone and never finished",
                                "MaybeAfterEffect")
            if any(r["ev"] == "Unknown" for r in rows):
                raise unknown                       # decided once: stays unknown
            started = [r for r in rows if r["ev"] == "Started"]
            if started:
                if self._alive(started[-1]["owner"]):
                    raise ToolError("InFlight", f"callId {cid} is still running")
                self._append({"ev": "Unknown", "callId": cid, "fp": fp, "t": self.clock.wall()})
                raise unknown
        return Call(self, cid, tool, fp)


class Replay(Exception):
    def __init__(self, row: dict):
        self.row = row


class Call:
    def __init__(self, j: Journal, cid: str, tool: str, fp: str):
        self.j, self.cid, self.tool, self.fp = j, cid, tool, fp
        self.state = "new"          # new -> started -> finished

    def started(self, pre: Optional[dict]) -> None:
        """Durable BEFORE the effect. ``pre`` is what the verification of this call needs (no values)."""
        self.j._append({"ev": "Started", "callId": self.cid, "fp": self.fp, "tool": self.tool, "owner": self.j._owner(),
                        "t": self.j.clock.wall(), "pre": pre})
        self.state = "started"

    def finished(self, result: Optional[dict] = None, error: Optional[dict] = None) -> None:
        """Durable AFTER the effect and before the reply."""
        row = {"ev": "Finished", "callId": self.cid, "fp": self.fp, "t": self.j.clock.wall()}
        if error is not None:
            row["error"] = error
        else:
            row["result"] = result
        self.j._append(row)
        self.state = "finished"
