"""Shared types of the UI server: the error, the snapshot node, the backend interface and the clock.

Everything here is platform independent. The Windows backend (``uia_backend``) and the test fakes implement
``Backend``; the rest of the package only sees ``Node`` and ``Backend``.
"""
from __future__ import annotations

import time
from typing import Any, Callable, Iterable, Optional, Protocol, Sequence


class ToolError(Exception):
    """A failure with a code of ui.md section 8.1 and a timing (``BeforeEffect`` or ``MaybeAfterEffect``)."""

    def __init__(self, code: str, message: str, timing: str = "BeforeEffect", **extra: Any):
        super().__init__(message)
        self.code, self.message, self.timing, self.extra = code, message, timing, extra

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "timing": self.timing, **self.extra}


class Node:
    """A UIA element as the pure code sees it. ``handle`` is the backend's own object (opaque here).

    ``runtime_id`` identifies the element for the lifetime of the application. ``process_name`` is the image name without
    ``.exe``. ``children`` is a list or a callable returning one (UIA tree order).
    """

    def __init__(self, *, name: str = "", class_name: str = "", automation_id: str = "", control_type: str = "",
                 process_id: int = 0, process_name: str = "", runtime_id: Sequence[int] = (), visible: bool = True,
                 enabled: bool = True, children: Any = (), handle: Any = None):
        self.name, self.class_name, self.automation_id = name or "", class_name or "", automation_id or ""
        self.control_type, self.process_id, self.process_name = control_type, process_id, process_name
        self.runtime_id = tuple(runtime_id)
        self.visible, self.enabled, self.handle = visible, enabled, handle
        self._children = children

    def children(self) -> list["Node"]:
        c = self._children() if callable(self._children) else self._children
        return list(c)

    def same(self, other: "Node") -> bool:
        return self.runtime_id == other.runtime_id

    def __repr__(self) -> str:  # never used in results: names can be user data
        return f"Node({self.control_type})"


class Backend(Protocol):
    """What the tools need from the platform. Every method may raise; the tools classify the exception.

    Optional methods, probed with ``getattr``: ``has_window`` (any visible top-level window owned by a pid;
    the settle wait, ui.md 5.6) and ``worker_init`` (a thread's COM apartment for the invoke worker). The launch
    itself is always ``launch``: a plain child process whose pid the spawn returns — with no job object anywhere in
    the stack, the child outlives the run on Windows exactly as on POSIX (ui.md 5.6)."""

    def top_windows(self) -> list[Node]: ...
    def descendants(self, root: Node, step: dict) -> Iterable[Node]:
        """Descendants of ``root`` in tree order that MAY match ``step`` (a superset is fine; the caller filters)."""
    def focused(self) -> Node: ...
    def foreground(self) -> Node:
        """The foreground top-level window."""
    def top_of(self, node: Node) -> Node: ...
    def find_named(self, top: Node, name: str) -> Optional[Node]:
        """First element of ``top`` or of its descendants whose Name equals ``name`` (the window itself counts). Names are read now:
        a ``Node`` carries the name it had when it was made, and a window's title changes with the document."""
    def windows_of(self, process_id: int) -> dict[tuple, str]:
        """Top-level windows of the process, including the windows they own (a dialog): runtime id -> title."""
    def watch_windows(self, process_id: int) -> "WindowWatch":
        """OPTIONAL. Start recording the top-level windows of the process that are created or shown from now on (a window event
        subscription), so one that appeared and closed again between two polls still counts (ui.md section 7.2)."""
    def name_of(self, node: Node) -> str:
        """The element's current Name (re-read, not the snapshot's)."""
    def value_of(self, node: Node) -> Optional[str]:
        """The Value pattern's value, or None when the element has no Value pattern."""
    def caret_state(self, node: Node) -> Optional[str]:
        """``'end'``, ``'other'``, ``'selection'`` or None (cannot be read). TextPattern first, then EM_GETSEL for classic Edit."""
    def set_focus(self, node: Node) -> None: ...
    def has_keyboard_focus(self, node: Node) -> bool: ...
    def invoke(self, node: Node) -> None: ...
    def click(self, node: Node) -> None: ...
    def send_keys(self, keys: str, delay_ms: int) -> None:
        """Send keys in the sender's own syntax (the translation of ``keys.translate``)."""
    def launch(self, path: str, command_args: str, window_style: str) -> int:
        """Start ``path`` with ``command_args`` passed verbatim (never split) and return the process id.

        ``window_style`` is ``normal``, ``minimized`` or ``maximized``. Raises when the process cannot be started.
        A plain child process: it outlives the run (no job object constrains it), so the harness can read the
        application's final state after teardown."""
    def process_alive(self, pid: int) -> bool:
        """Whether the process still runs. A probe that cannot tell reports alive; the tools poll until they can."""
    def process_image(self, pid: int) -> str:
        """The process's image file name as the platform reports it (for example ``notepad.exe``), or ``""``."""
    def bring_to_front(self, node: Node) -> None:
        """Bring the window to the foreground. The tools verify the foreground afterwards."""
    def close_window(self, node: Node) -> None:
        """Ask the window to close (a polite close, never a kill). The tools wait for it to disappear."""
    def set_value(self, node: Node, text: str) -> None:
        """Replace the element's value through the Value pattern."""


class WindowWatch(Protocol):
    def titles(self) -> list[str]:
        """Titles of the windows seen since the watch started (also those that are gone again)."""
    def close(self) -> None: ...


class Clock:
    """Real time. Tests replace it with a fake whose ``sleep`` only advances ``now``."""

    def now(self) -> float:
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)

    def wall(self) -> float:
        return time.time()


def verification(status: str, reason: Optional[str] = None, code: Optional[str] = None, **evidence: Any) -> dict:
    d: dict = {"status": status}
    if code:
        d["reasonCode"] = code
    if reason:
        d["reason"] = reason
    if evidence:
        d["evidence"] = evidence
    return d


Probe = Callable[[], Any]
