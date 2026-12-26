"""The Windows backend: UI Automation through pywinauto (UIA backend). Import-guarded: nothing here runs off Windows.

It is deliberately thin. Matching, ambiguity, ``Pre``, combination and journaling are in the pure modules; this file only
turns UIA objects into ``Node`` and performs the platform calls. It is exercised by the VM trial script
(``tests/vm/ui_server_trials.py``), not by the Linux tests.
"""
from __future__ import annotations

import os
import sys
from typing import Iterable, Optional

from .model import Backend, Node, ToolError


def _require():
    if sys.platform != "win32":
        raise RuntimeError("the UIA backend runs on Windows only")
    try:
        import pywinauto  # noqa: F401
    except ImportError as e:  # pragma: no cover
        raise RuntimeError("pywinauto is required: pip install pywinauto") from e


def _process_name(pid: int) -> str:
    import ctypes
    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x1000, False, pid)           # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(520)
        n = ctypes.c_uint(520)
        if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
            return os.path.basename(buf.value).rsplit(".", 1)[0]
        return ""
    finally:
        k.CloseHandle(h)


class UiaBackend(Backend):  # type: ignore[misc]
    def __init__(self):
        _require()
        from pywinauto import timings
        from pywinauto.uia_defines import IUIA
        from pywinauto.uia_element_info import UIAElementInfo
        timings.Timings.window_find_timeout = 0.3
        self._IUIA, self._EI = IUIA, UIAElementInfo
        ids = IUIA().UIA_dll
        self._native = {"Name": ids.UIA_NamePropertyId, "ClassName": ids.UIA_ClassNamePropertyId,
                        "AutomationId": ids.UIA_AutomationIdPropertyId}

    # --- conversion
    def node(self, ei) -> Node:
        pid = ei.process_id
        return Node(name=ei.name, class_name=ei.class_name, automation_id=ei.automation_id, control_type=str(ei.control_type),
                    process_id=pid, process_name=_process_name(pid), runtime_id=tuple(ei.runtime_id or ()),
                    visible=bool(ei.visible), enabled=bool(ei.enabled),
                    children=lambda ei=ei: [self.node(c) for c in ei.children()], handle=ei)

    def _wrap(self, n: Node):
        from pywinauto.controls.uiawrapper import UIAWrapper
        return UIAWrapper(n.handle)

    # --- tree
    def _top_infos(self) -> list:
        """Top-level windows as UIA shows them: the children of the desktop PLUS the windows they own. UIA hangs an owned window
        (a message box, a modal form) under its owner and not under the desktop, so a search of the desktop children alone never
        finds a dialog."""
        out = list(self._EI().children())
        win = self._IUIA().iuia.CreatePropertyCondition(30003, 50032)         # ControlType = Window
        for w in list(out):
            try:
                arr = w.element.FindAll(2, win)                              # TreeScope_Children
                out.extend(self._EI(arr.GetElement(i)) for i in range(arr.Length))
            except Exception:
                pass
        return out

    def top_windows(self) -> list[Node]:
        return [self.node(w) for w in self._top_infos()]

    def descendants(self, root: Node, step: dict) -> Iterable[Node]:
        """Native FindAll on the first ``eq`` attribute that UIA can search (tree order is kept); the caller filters the rest."""
        cond = None
        for attr, ops in step["match"].items():
            if attr in self._native and "eq" in ops:
                cond = self._IUIA().iuia.CreatePropertyCondition(self._native[attr], ops["eq"])
                break
        try:
            arr = root.handle.element.FindAll(4, cond or self._IUIA().iuia.CreateTrueCondition())   # TreeScope_Descendants
            return [self.node(self._EI(arr.GetElement(i))) for i in range(arr.Length)]
        except Exception:
            return [self.node(d) for d in root.handle.descendants()]

    def focused(self) -> Node:
        return self.node(self._EI(self._IUIA().get_focused_element()))

    def foreground(self) -> Node:
        import win32gui
        return self.node(self._EI(win32gui.GetForegroundWindow()))

    def top_of(self, node: Node) -> Node:
        return self.node(self._wrap(node).top_level_parent().element_info)

    def find_named(self, top: Node, name: str) -> Optional[Node]:
        if top.handle.name == name:           # the window's CURRENT title: ``top.name`` is a snapshot from before the call
            return top
        arr = top.handle.element.FindAll(4, self._IUIA().iuia.CreatePropertyCondition(self._native["Name"], name))
        return self.node(self._EI(arr.GetElement(0))) if arr.Length else None

    def windows_of(self, process_id: int) -> dict:
        return {tuple(w.runtime_id): w.name for w in self._top_infos() if w.process_id == process_id}

    # --- reads
    def name_of(self, node: Node) -> str:
        return node.handle.name

    def value_of(self, node: Node) -> Optional[str]:
        try:
            return self._wrap(node).iface_value.CurrentValue
        except Exception:
            return None

    def caret_state(self, node: Node) -> Optional[str]:
        try:
            tp = self._wrap(node).iface_text
            sels = tp.GetSelection()
            if sels.Length != 1:
                return None
            r, doc = sels.GetElement(0), tp.DocumentRange
            if r.CompareEndpoints(0, r, 1) != 0:
                return "selection"
            return "end" if r.CompareEndpoints(1, doc, 1) == 0 else "other"
        except Exception:
            return self._caret_win32(node)

    @staticmethod
    def _caret_win32(node: Node) -> Optional[str]:
        """Classic Edit/RichEdit (class name contains 'edit'): EM_GETSEL against WM_GETTEXTLENGTH. A WinForms edit exposes the
        caret to neither TextPattern nor the Value pattern but answers EM_GETSEL."""
        try:
            import ctypes
            h = node.handle.handle
            if not h or "edit" not in (node.class_name or "").lower():
                return None
            u = ctypes.windll.user32
            a, b = ctypes.c_uint(), ctypes.c_uint()
            u.SendMessageW(h, 0xB0, ctypes.byref(a), ctypes.byref(b))        # EM_GETSEL
            n = u.SendMessageW(h, 0x000E, 0, 0)                               # WM_GETTEXTLENGTH
            if a.value != b.value:
                return "selection"
            return "end" if a.value == n else "other"
        except Exception:
            return None

    # --- effects
    def set_focus(self, node: Node) -> None:
        self._wrap(node).set_focus()

    def has_keyboard_focus(self, node: Node) -> bool:
        return bool(node.handle.element.CurrentHasKeyboardFocus)

    def worker_init(self) -> None:
        """A thread that calls UIA needs its own COM apartment (the invoke worker)."""
        try:
            import comtypes
            comtypes.CoInitializeEx()
        except Exception:
            pass

    def watch_windows(self, process_id: int):
        return _WinWatch(process_id)

    def invoke(self, node: Node) -> None:
        self._wrap(node).invoke()

    def click(self, node: Node) -> None:
        self._wrap(node).click_input()

    def send_keys(self, keys: str, delay_ms: int) -> None:
        from pywinauto import keyboard
        keyboard.send_keys(keys, with_spaces=True, with_tabs=True, with_newlines=True, pause=delay_ms / 1000)

    # --- application lifecycle
    def launch(self, path: str, command_args: str, window_style: str) -> int:
        """Start the resolved executable as a plain child process and return its pid.

        Rationale: there is no job object anywhere in this stack — the runner's transport
        (``runner/client.py``) spawns the server as a plain child and tears down only the server
        process, and this launch is a plain Popen — so a launched application outlives the run on
        Windows exactly as on POSIX, and the harness reads its final state after teardown. (FI33's
        out-of-process COM escape failed: the COM server ran in-process, so the child still joined
        the MCP-created KILL_ON_JOB_CLOSE job and died at teardown; FI34 removed the job instead of
        escaping it.) ``command_args`` is appended verbatim (never split); the working directory is
        the server's own. A start failure is ``LaunchFailed`` (``BeforeEffect``)."""
        import subprocess
        show = {"normal": 1, "minimized": 2, "maximized": 3}[window_style]      # SW_SHOWNORMAL / SHOWMINIMIZED / SHOWMAXIMIZED
        cmd = subprocess.list2cmdline([path]) + ((" " + command_args) if command_args else "")
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = show
        try:
            # close_fds: the child must not inherit the server's MCP stdio pipes (a surviving
            # descendant holding a pipe end would disturb EOF semantics at teardown).
            p = subprocess.Popen(cmd, startupinfo=si, close_fds=True)
        except OSError as e:
            raise ToolError("LaunchFailed",
                            f"could not start {os.path.basename(path)}: {type(e).__name__}: {str(e)[:100]}")
        return p.pid

    def has_window(self, pid: int) -> bool:
        """Whether any visible top-level window is owned by ``pid`` (``EnumWindows``: cheap, no UIA tree walk, so the
        settle poll stays near the poll interval)."""
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        found = False
        CB = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def on_window(hwnd, _):
            nonlocal found
            if found or not u.IsWindowVisible(hwnd):
                return True
            p = wintypes.DWORD()
            u.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
            if p.value == pid:
                found = True
            return True

        u.EnumWindows(CB(on_window), 0)
        return found

    def process_alive(self, pid: int) -> bool:
        from .journal import win_pid_gone
        return not win_pid_gone(pid)

    def process_image(self, pid: int) -> str:
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, pid)           # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(520)
            n = ctypes.c_uint(520)
            if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
                return os.path.basename(buf.value)
            return ""
        finally:
            k.CloseHandle(h)

    def bring_to_front(self, node: Node) -> None:
        import ctypes
        ctypes.windll.user32.SetForegroundWindow(self._wrap(node).handle)

    def close_window(self, node: Node) -> None:
        self._wrap(node).close()                        # a polite WM_CLOSE; never a kill

    def set_value(self, node: Node, text: str) -> None:
        self._wrap(node).iface_value.SetValue(text)


class _WinWatch:
    """A WinEvent hook (EVENT_OBJECT_CREATE and EVENT_OBJECT_SHOW, out of context) on a thread of its own with a message loop.
    It records the title of every top-level window of the process that is created or shown, at the moment of the event, so a
    dialog that was answered and closed within a few milliseconds is still seen. Not a poll: the events arrive on the loop."""

    def __init__(self, pid: int):
        import ctypes
        import threading
        from ctypes import wintypes
        self._pid, self._titles, self._lock = pid, [], threading.Lock()
        self._tid = 0
        ready = threading.Event()
        u = ctypes.windll.user32
        CB = ctypes.WINFUNCTYPE(None, wintypes.HANDLE, wintypes.DWORD, wintypes.HWND, wintypes.LONG, wintypes.LONG,
                                wintypes.DWORD, wintypes.DWORD)

        def on_event(hook, event, hwnd, id_obj, id_child, thread, ms):
            try:
                if id_obj != 0 or id_child != 0 or not hwnd or event not in (0x8000, 0x8002):    # OBJID_WINDOW, CREATE, SHOW
                    return
                if u.GetWindowLongW(hwnd, -16) & 0x40000000:                                      # WS_CHILD: a control, not a window
                    return
                p = wintypes.DWORD()
                u.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
                if p.value != self._pid:
                    return
                buf = ctypes.create_unicode_buffer(512)
                u.GetWindowTextW(hwnd, buf, 512)
                if buf.value:
                    with self._lock:
                        self._titles.append(buf.value)
            except Exception:
                pass

        self._cb = CB(on_event)                      # keep a reference: the hook calls it

        def loop():
            self._tid = ctypes.windll.kernel32.GetCurrentThreadId()
            h = u.SetWinEventHook(0x8000, 0x8002, 0, self._cb, 0, 0, 0)                          # WINEVENT_OUTOFCONTEXT
            ready.set()
            msg = wintypes.MSG()
            while h and u.GetMessageW(ctypes.byref(msg), 0, 0, 0) > 0:
                u.TranslateMessage(ctypes.byref(msg))
                u.DispatchMessageW(ctypes.byref(msg))
            if h:
                u.UnhookWinEvent(h)

        self._thread = threading.Thread(target=loop, name="ui-winwatch", daemon=True)
        self._thread.start()
        ready.wait(2)

    def titles(self) -> list:
        with self._lock:
            return list(self._titles)

    def close(self) -> None:
        import ctypes
        if self._tid:
            ctypes.windll.user32.PostThreadMessageW(self._tid, 0x0012, 0, 0)                     # WM_QUIT
        self._thread.join(2)
