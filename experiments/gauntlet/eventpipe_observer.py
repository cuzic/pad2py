"""Read one isolated Gauntlet trial's SaveCommitted events via the .NET collector."""
from __future__ import annotations

import json
from queue import Empty, Queue
import subprocess
from threading import Thread
from time import monotonic

from dump_daemon.pad_action_lib.fcis_runtime import Observed


class EventPipeObserver:
    def __init__(self, command: list[str], pid: int, *, timeout: float = 10):
        self.process = subprocess.Popen(
            [*command, str(pid)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            text=True, encoding="utf-8",
        )
        self.timeout = timeout
        self.messages: Queue[str | None] = Queue()
        self.events: list[dict] = []
        self.reader = Thread(target=self._read_stdout, daemon=True)
        self.reader.start()

    def _read_stdout(self):
        try:
            for line in self.process.stdout:
                self.messages.put(line)
        finally:
            self.messages.put(None)

    def _next(self, deadline):
        try:
            line = self.messages.get(timeout=max(0, deadline - monotonic()))
            event = json.loads(line) if line is not None else None
        except (Empty, ValueError):
            return None
        return event if isinstance(event, dict) else None

    def ready(self) -> bool:
        return self._next(monotonic() + self.timeout) == {"kind": "ready"}

    def _request_stop(self):
        if self.process.poll() is not None:
            return False
        try:
            self.process.stdin.write("stop\n")
            self.process.stdin.flush()
        except OSError:
            return False
        return True

    def _finished(self, event, deadline):
        if event is None or event.get("kind") != "finished" or event.get("lost") != 0:
            return False
        try:
            return self.process.wait(timeout=max(0, deadline - monotonic())) == 0
        except subprocess.TimeoutExpired:
            return False

    def observe_operations(self, _subject: str) -> Observed | None:
        """Drain the collector after the caller observes the batch boundary."""
        if not self._request_stop():
            return None
        deadline = monotonic() + self.timeout
        events = []
        while (event := self._next(deadline)) is not None:
            if event.get("kind") == "finished":
                return Observed(tuple(events)) if self._finished(event, deadline) else None
            if event.get("kind") != "correlated":
                return None
            events.append(json.dumps(event, sort_keys=True, separators=(",", ":")))
        return None

    def observe(self, subject: str) -> Observed | None:
        if subject != "SaveCommitted" or not self._request_stop():
            return None

        deadline = monotonic() + self.timeout
        while (event := self._next(deadline)) is not None:
            kind = event.get("kind")
            if kind == "finished":
                if self._finished(event, deadline):
                    return Observed(tuple(commit["value"] for commit in self.events))
                return None
            if (
                kind != "commit" or type(event.get("count")) is not int
                or event["count"] != len(self.events) + 1
                or not isinstance(event.get("value"), str)
                or not isinstance(event.get("source"), str)
            ):
                return None
            self.events.append(event)
        return None

    def close(self):
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait()
        self.reader.join()
        if self.process.stdin:
            self.process.stdin.close()
        if self.process.stdout:
            self.process.stdout.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
