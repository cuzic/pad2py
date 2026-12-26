"""The generic UI tools (ui.md section 5): the logic over a ``Backend``, a ``Journal`` and a ``Clock``.

``UiTools.call(name, args)`` returns the structured result or raises ``ToolError``. Nothing here imports a platform library.
Order of every effectful call: validate arguments (key text, selector, expect) -> journal lookup (replay) -> resolve and check
the context -> capture ``Pre`` -> ``Started`` (durable) -> the effect (at most once) -> own check and expect verdict ->
``Finished`` (durable) -> reply.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from typing import Callable, Optional

from . import keys as K
from .catalog import CLOSE_TIMEOUT_MS, EXPECT_KINDS, INVOKE_WAIT_MS, LAUNCH_TIMEOUT_MS, POLL, SELF_CHECK_TIMEOUT_MS, check_args
from .combine import combine
from .expect import Bound, bind, capture_pre, parse_expect, verdict
from .journal import Call, Journal, Replay, canonical
from .model import Backend, Clock, Node, ToolError, verification
from .selectors import Resolved, resolve, resolve_window, step_matches, validate_selector


def _h(s: Optional[str]) -> str:
    return hashlib.sha256((s or "").encode("utf-8")).hexdigest()[:12]


_SHA = re.compile(r"[0-9a-f]{64}\Z")
_ALLOW_KEYS = frozenset({"name", "path", "sha256", "args"})


def _exe_name(p: str) -> str:
    """The executable's match name: the base name, one trailing ``.exe`` off, lower-cased."""
    base = p.replace("/", "\\").rsplit("\\", 1)[-1]
    if base.lower().endswith(".exe"):
        base = base[:-4]
    return base.lower()


def _path_key(p: str) -> str:
    """The path's match form: separators unified to ``\\``, lower-cased."""
    return p.replace("/", "\\").lower()


def _check_allow(entries) -> None:
    """Shape check of the launch allowlist (InvalidArgument, BeforeEffect). Unknown keys are refused: a restriction the
    server does not understand must not be silently dropped."""
    for e in entries:
        if not isinstance(e, dict):
            raise ToolError("InvalidArgument", "allow: every entry must be an object")
        if set(e) - _ALLOW_KEYS:
            raise ToolError("InvalidArgument", f"allow: unknown key {sorted(set(e) - _ALLOW_KEYS)[0]}")
        for k in ("name", "path"):
            if k in e and not isinstance(e[k], str):
                raise ToolError("InvalidArgument", f"allow: {k} must be a string")
        if not (e.get("name") or e.get("path")):
            raise ToolError("InvalidArgument", "allow: every entry needs a name and/or a path")
        if "sha256" in e and not (isinstance(e["sha256"], str) and _SHA.match(e["sha256"].lower())):
            raise ToolError("InvalidArgument", "allow: sha256 must be 64 hex digits")
        if e.get("args", "none") not in ("none", "any"):
            raise ToolError("InvalidArgument", 'allow: args must be "none" or "any"')


def _allow_match(entries: list, resolved: str, command_args: str, file_hash: Optional[str]) -> bool:
    """Whether any entry allows launching ``resolved`` with ``command_args``. The default is deny."""
    for e in entries:
        if "name" in e and e["name"] and _exe_name(e["name"]) != _exe_name(resolved):
            continue
        if "path" in e and e["path"] and _path_key(e["path"]) != _path_key(resolved):
            continue
        if "sha256" in e and (file_hash is None or e["sha256"].lower() != file_hash):
            continue
        if e.get("args", "none") != "any" and command_args != "":
            continue
        return True
    return False


def _resolve_launch_path(path: str) -> str:
    """The absolute path to launch (AppNotFound, BeforeEffect). With a separator the path is used as is (a relative one
    against the server's working directory); without one the server's ``PATH`` is searched, trying the name as given and,
    when it has no extension, with ``.exe`` added."""
    if "\\" in path or "/" in path:
        resolved = os.path.abspath(path)
        if not os.path.isfile(resolved):
            raise ToolError("AppNotFound", f"no such application: {path}")
        return resolved
    cands = [path] if os.path.splitext(path)[1] else [path, path + ".exe"]
    for d in os.environ.get("PATH", "").split(os.pathsep):
        if not d:
            continue
        for c in cands:
            p = os.path.join(d, c)
            if os.path.isfile(p):
                return os.path.abspath(p)
    raise ToolError("AppNotFound", f"no such application: {path}")


def _hash_file(path: str) -> Optional[str]:
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


class UiTools:
    def __init__(self, backend: Backend, journal: Journal, clock: Clock | None = None, poll: dict | None = None):
        self.b, self.j, self.clock, self.poll = backend, journal, clock or Clock(), poll or dict(POLL)

    # ------------------------------------------------------------------ dispatch
    def call(self, name: str, args: dict) -> dict:
        if name not in {"ui.focus_element", "ui.send_keys", "ui.wait_element", "ui.press_button", "ui.click_element",
                        "ui.run_application", "ui.get_window", "ui.close_window", "ui.set_text"}:
            raise ToolError("InvalidArgument", f"unknown tool {name}")
        args = dict(args or {})
        check_args(name, args)
        return getattr(self, name.split(".", 1)[1])(args)

    def _guarded(self, tool: str, a: dict, run: Callable[[Call], dict]) -> dict:
        try:
            call = self.j.begin(tool, a)
        except Replay as r:
            row = r.row
            if "error" in row:
                e = dict(row["error"])
                raise ToolError(e.pop("code"), e.pop("message"), e.pop("timing"), replayed=True, **e)
            return dict(row["result"], replayed=True)
        try:
            return run(call)
        except ToolError as e:
            if call.state == "started":
                call.finished(error=e.to_dict())
            raise
        except Exception as e:      # an unexpected exception is never reported as ElementNotFound
            err = ToolError("InternalError", f"{type(e).__name__}: {str(e)[:200]}",
                            "MaybeAfterEffect" if call.state == "started" else "BeforeEffect")
            if call.state == "started":
                call.finished(error=err.to_dict())
            raise err from e

    # ------------------------------------------------------------------ context checks
    def _check_context(self, ctx: dict) -> tuple[Optional[Node], Node, Resolved]:
        """Element strength: the focused element is the target and of its process. Screen strength: the foreground window
        is the screen's window and of its process. Nothing has been sent when this raises FocusLost."""
        b = self.b
        if "path" in ctx:
            r = resolve(b, ctx)
            f = b.focused()
            if not f.same(r.node) or f.process_id != r.node.process_id:
                raise ToolError("FocusLost", f"the focus is not on {ctx['ref']} (focused: {f.control_type}, process {f.process_id})")
            return r.node, b.top_of(r.node), r
        r = resolve_window(b, ctx)
        fg = b.foreground()
        if not fg.same(r.node) or fg.process_id != r.node.process_id:
            raise ToolError("FocusLost", f"the foreground window is not {ctx['ref']} (process {fg.process_id})")
        return None, r.node, r

    @staticmethod
    def _hint(v: dict, r: Resolved) -> dict:
        if r.mismatches:
            v = dict(v, evidence={**(v.get("evidence") or {}), "controlTypeMismatch": True})
        return v

    # ------------------------------------------------------------------ ui.focus_element
    def focus_element(self, a: dict) -> dict:
        validate_selector(a["target"])
        t0 = self.clock.now()
        r = resolve(self.b, a["target"])
        try:
            self.b.set_focus(self.b.top_of(r.node))
            self.b.set_focus(r.node)
            self.clock.sleep(0.05)
            has = self.b.has_keyboard_focus(r.node)
        except ToolError:
            raise
        except Exception as e:
            raise ToolError("InternalError", f"focus failed: {type(e).__name__}: {str(e)[:100]}")
        if not has:
            raise ToolError("VerificationFailed", "the element did not take the keyboard focus", "MaybeAfterEffect")
        return {"focused": True, "verification": self._hint(
            verification("Verified", hasKeyboardFocus=True, ms=int((self.clock.now() - t0) * 1000)), r)}

    # ------------------------------------------------------------------ ui.wait_element
    def wait_element(self, a: dict) -> dict:
        """Read-only. Probes until the element exists; may overshoot ``timeoutMs`` by at most one probe."""
        validate_selector(a["target"])
        interval, probe_max = self.poll["intervalMs"] / 1000, self.poll["probeMaxMs"]
        t0 = self.clock.now(); polls = slow = 0
        while True:
            p0 = self.clock.now(); polls += 1; last = None
            try:
                r = resolve(self.b, a["target"])
                if r.node.visible:
                    return {"found": True, "waitedMs": int((self.clock.now() - t0) * 1000), "polls": polls,
                            "verification": self._hint(verification(
                                "Unverifiable", "waiting is a read; nothing is confirmed", "Declared", slowProbes=slow), r)}
            except ToolError as e:
                if e.code != "ElementNotFound":
                    raise
                last = e
            except Exception as e:
                raise ToolError("InternalError", f"{type(e).__name__}: {str(e)[:200]}")
            if (self.clock.now() - p0) * 1000 > probe_max:
                slow += 1
            elapsed_ms = (self.clock.now() - t0) * 1000
            if elapsed_ms >= a["timeoutMs"]:
                raise ToolError("ElementWaitTimeout", f"{a['target']['ref']} not present after {a['timeoutMs']} ms ({polls} probes)",
                                polls=polls, slowProbes=slow)
            self.clock.sleep(min(interval, max(0.0, (a["timeoutMs"] - elapsed_ms) / 1000)))

    # ------------------------------------------------------------------ ui.send_keys
    def send_keys(self, a: dict) -> dict:
        ctx = a["context"]
        validate_selector(ctx)
        tokens = K.parse(a["text"])                         # InvalidArgument before anything else; nothing is sent
        sender = K.translate(tokens)
        ex = parse_expect(a["expect"], EXPECT_KINDS, ctx["ref"], a) if a.get("expect") is not None else None
        return self._guarded("ui.send_keys", a, lambda call: self._send(call, a, ctx, tokens, sender, ex))

    def _send(self, call: Call, a: dict, ctx: dict, tokens, sender: str, ex) -> dict:
        b = self.b
        tgt, top, r = self._check_context(ctx)
        focused = b.focused()
        bound = bind(ex, b, top, tgt) if ex else None
        plain = K.is_plain(tokens)
        before = b.value_of(focused) if plain else None
        caret = b.caret_state(focused) if plain and before is not None else None
        checkable = plain and before is not None and caret == "end"
        why = None if checkable else (
            "special key: cannot be read back" if not plain else "the element has no Value pattern" if before is None
            else {"selection": "a selection existed before the call", "other": "the caret was not at the end"}.get(
                caret, "the caret cannot be read"))
        pre = capture_pre(bound, b) if bound else None
        try:
            call.started({"expect": pre, "selfCheck": checkable})
            try:
                b.send_keys(sender, a.get("delayMs", 0))
            except Exception as e:
                raise ToolError("OutcomeUnknown", f"the send raised {type(e).__name__}: the keys may or may not have arrived",
                                "MaybeAfterEffect")
            xv = verdict(bound, pre, b, self.clock) if bound else None
        finally:
            if bound:
                bound.close()
        if checkable:
            own = self._read_back(focused, before, "".join(t.ch for t in tokens))      # the text as typed: `{{}` is one `{`
        else:
            own = verification("Unverifiable", why, "Declared")
        v = self._hint(combine(own, xv), r)
        res = {"sent": True, "verification": v}
        return self._finish(call, res, v, ex)

    def _read_back(self, node: Node, before: str, text: str) -> dict:
        want, t0 = before + text, self.clock.now()
        while True:
            post = self.b.value_of(node)
            if post == want or (self.clock.now() - t0) * 1000 >= SELF_CHECK_TIMEOUT_MS:
                break
            self.clock.sleep(0.05)
        if post == want:                                    # evidence: lengths and a hash, never the value
            return verification("Verified", valueLenBefore=len(before), valueLenAfter=len(post), valueHash=_h(post))
        return verification("VerificationFailed", valueLenBefore=len(before), valueLenAfter=len(post or ""),
                            wantHash=_h(want), gotHash=_h(post))

    def _finish(self, call: Call, res: dict, v: dict, ex, own_what: Optional[str] = None) -> dict:
        if v["status"] == "VerificationFailed":
            what = (ex.kind + " not observed" if ex and (v.get("evidence") or {}).get("kind") == ex.kind else
                    own_what or "the value after the send differs from the value before plus the text")
            raise ToolError("VerificationFailed", what, "MaybeAfterEffect", verification=v)
        call.finished(result=res)
        return res

    # ------------------------------------------------------------------ ui.press_button / ui.click_element
    def press_button(self, a: dict) -> dict:
        return self._press("ui.press_button", a, real=not a.get("simulate", False), key="pressed")

    def click_element(self, a: dict) -> dict:
        return self._press("ui.click_element", a, real=True, key="clicked")

    def _invoke_bounded(self, el: Node) -> bool:
        """UIA Invoke on a button whose handler opens a modal dialog does not return until the dialog is closed (about a minute
        and a COMError on the real backend). Run it on a worker and wait ``INVOKE_WAIT_MS``; when it has not returned the press
        was dispatched and the outcome is decided by the expect observation (ui.md 5.3). Returns True when Invoke returned.
        An exception that Invoke raises within the wait propagates (OutcomeUnknown); one raised later is not reported."""
        box: dict = {}
        done = threading.Event()
        init = getattr(self.b, "worker_init", None)

        def work():
            try:
                if init:
                    init()
                self.b.invoke(el)
            except BaseException as e:
                box["err"] = e
            finally:
                done.set()

        threading.Thread(target=work, name="ui-invoke", daemon=True).start()
        if not done.wait(INVOKE_WAIT_MS / 1000):
            return False
        if "err" in box:
            raise box["err"]
        return True

    def _press(self, tool: str, a: dict, real: bool, key: str) -> dict:
        t = a["target"]
        validate_selector(t)
        ex = parse_expect(a["expect"], EXPECT_KINDS, t["ref"], a) if a.get("expect") is not None else None

        def run(call: Call) -> dict:
            b = self.b
            r = resolve(b, t)
            el = r.node
            if not el.enabled:
                raise ToolError("ElementDisabled", f"{t['ref']} is disabled")
            top = b.top_of(el)
            if real:                                         # a real click needs the target's process in front (a UIA Invoke does not)
                fg = b.foreground()
                if fg.process_id != el.process_id:
                    raise ToolError("FocusLost", f"the foreground process {fg.process_id} is not the target's process {el.process_id}")
            bound = bind(ex, b, top, el) if ex else None
            pre = capture_pre(bound, b) if bound else None
            try:
                call.started({"expect": pre})
                pending = False
                try:
                    if real:
                        b.click(el)
                    else:
                        pending = not self._invoke_bounded(el)
                except Exception as e:
                    raise ToolError("OutcomeUnknown", f"the press raised {type(e).__name__}: it may or may not have happened",
                                    "MaybeAfterEffect")
                own = verification("Unverifiable", "a press has no observable effect of its own without an expect", "NoValidatedExpect",
                                   **({"invokePending": True} if pending else {}))
                xv = verdict(bound, pre, b, self.clock) if bound else None
            finally:
                if bound:
                    bound.close()
            v = self._hint(combine(own, xv), r)
            return self._finish(call, {key: True, "verification": v}, v, ex)

        return self._guarded(tool, a, run)

    # ------------------------------------------------------------------ ui.run_application
    def run_application(self, a: dict) -> dict:
        """Resolve the path, enforce the allowlist, launch once, and confirm the process. Refusals (a bad allowlist, an
        unknown path, a denied launch) happen before the journal; the launch itself is journaled like any effect."""
        allow = a.get("allow")
        if allow is None:
            raise ToolError("LaunchDenied", "no launch allowlist was supplied: deny by default")
        _check_allow(allow)
        resolved = _resolve_launch_path(a["path"])
        image = _exe_name(resolved)
        file_hash = _hash_file(resolved) if any("sha256" in e for e in allow) else None
        if not _allow_match(allow, resolved, a.get("commandArgs", ""), file_hash):
            raise ToolError("LaunchDenied", f"{image or a['path']} is not in the launch allowlist")
        return self._guarded("ui.run_application", a,
                             lambda call: self._launch(call, resolved, image, a.get("commandArgs", ""),
                                                       a.get("windowStyle", "normal"), a.get("timeoutMs", LAUNCH_TIMEOUT_MS)))

    def _launch(self, call: Call, resolved: str, image: str, command_args: str, style: str, timeout_ms: int) -> dict:
        # The launch is a direct child process and the pid comes straight from the spawn: with no job
        # object anywhere in the stack (the runner's transport spawns the server as a plain child and
        # tears down only the server process), a plain Popen child outlives the run on Windows exactly
        # as on POSIX, so no discovery and no escape machinery is needed.
        call.started({"image": image})
        seen = getattr(self.b, "has_window", None)
        interval = self.poll["intervalMs"] / 1000
        t0 = self.clock.now()
        try:
            pid = self.b.launch(resolved, command_args, style)
        except ToolError:
            raise
        except Exception as e:
            raise ToolError("LaunchFailed", f"could not start {image}: {type(e).__name__}: {str(e)[:100]}")
        window = None                                   # None: the backend cannot see windows (legacy evidence)
        while True:                                     # the settle wait: alive, the same image, and a main window
            if not self.b.process_alive(pid):
                raise ToolError("ProcessExitedEarly", f"{image} (pid {pid}) exited during the settle wait", "MaybeAfterEffect")
            img_ok = _exe_name(self.b.process_image(pid) or "") == image
            if seen is not None:
                window = bool(seen(pid))
            if img_ok and window is not False:
                break
            if (self.clock.now() - t0) * 1000 >= timeout_ms:
                if not img_ok:
                    raise ToolError("ProcessExitedEarly", f"{image} (pid {pid}) was not confirmed within {timeout_ms} ms",
                                    "MaybeAfterEffect")
                break                                   # alive with the right image but windowless: the soft timeout
            self.clock.sleep(min(interval, max(0.0, (timeout_ms - (self.clock.now() - t0) * 1000) / 1000)))
        ev = {"image": image} if window is None else {"image": image, "window": window}
        res = {"pid": pid, "verification": verification("Verified", **ev)}
        call.finished(result=res)
        return res

    # ------------------------------------------------------------------ ui.get_window
    @staticmethod
    def _window_target(tool: str, t: dict) -> None:
        validate_selector(t)
        if t.get("path"):
            raise ToolError("InvalidArgument", f"{tool} takes a window record (an element path is not accepted)")

    def get_window(self, a: dict) -> dict:
        """Wait until the window exists and return the normalized record. May overshoot ``timeoutMs`` by at most one probe;
        ``0`` is a single probe. Like ui.wait_element this is a read: no journal. Slow probes are counted, not enforced."""
        t = a["target"]
        self._window_target("ui.get_window", t)
        interval, probe_max = self.poll["intervalMs"] / 1000, self.poll["probeMaxMs"]
        t0 = self.clock.now(); polls = slow = 0
        while True:
            p0 = self.clock.now(); polls += 1
            try:
                r = resolve_window(self.b, t)
                node = r.node if r.node.visible else None
            except ToolError as e:
                if e.code != "ElementNotFound":
                    raise
                node = None
            except Exception as e:
                raise ToolError("InternalError", f"{type(e).__name__}: {str(e)[:200]}")
            if (self.clock.now() - p0) * 1000 > probe_max:
                slow += 1
            if node is not None:
                if a.get("bringToFront", False):
                    try:
                        self.b.bring_to_front(node)
                        fg = self.b.foreground()
                    except ToolError:
                        raise
                    except Exception as e:
                        raise ToolError("InternalError", f"bring to front failed: {type(e).__name__}: {str(e)[:100]}")
                    if not fg.same(node) or fg.process_id != node.process_id:
                        raise ToolError("VerificationFailed", f"the foreground window is not {t['ref']} after bring to front",
                                        "MaybeAfterEffect")
                window = json.loads(canonical(t))
                return {"window": window, "verification": self._hint(verification(
                    "Verified", polls=polls, slowProbes=slow, waitedMs=int((self.clock.now() - t0) * 1000)), r)}
            elapsed_ms = (self.clock.now() - t0) * 1000
            if elapsed_ms >= a["timeoutMs"]:
                raise ToolError("ElementWaitTimeout", f"{t['ref']} not present after {a['timeoutMs']} ms ({polls} probes)",
                                polls=polls, slowProbes=slow)
            self.clock.sleep(min(interval, max(0.0, (a["timeoutMs"] - elapsed_ms) / 1000)))

    # ------------------------------------------------------------------ ui.close_window
    def close_window(self, a: dict) -> dict:
        """Close exactly one window of this session with a polite close and wait until it disappears. Anything but one
        match, or a pid outside ``ownPids``, closes nothing. Never kills a process. No journal: idempotent, no callId."""
        t = a["target"]
        self._window_target("ui.close_window", t)
        own = a.get("ownPids")
        if own is not None and (not isinstance(own, list) or
                                any(not isinstance(p, int) or isinstance(p, bool) for p in own)):
            raise ToolError("InvalidArgument", "ownPids must be a list of integers")
        try:
            r = resolve_window(self.b, t)
        except ToolError:
            raise
        except Exception as e:
            raise ToolError("InternalError", f"{type(e).__name__}: {str(e)[:200]}")
        node = r.node
        if own is not None and node.process_id not in own:
            raise ToolError("CloseDenied", f"process {node.process_id} is not in ownPids")
        try:
            self.b.close_window(node)
        except ToolError:
            raise
        except Exception as e:
            raise ToolError("OutcomeUnknown", f"the close raised {type(e).__name__}: the window may or may not close",
                            "MaybeAfterEffect")
        first, timeout_ms = t["window"][0], a.get("timeoutMs", CLOSE_TIMEOUT_MS)
        interval, probe_max = self.poll["intervalMs"] / 1000, self.poll["probeMaxMs"]
        t0 = self.clock.now(); polls = slow = 0
        while True:
            p0 = self.clock.now(); polls += 1
            try:
                present = [w for w in self.b.top_windows() if step_matches(w, first)]
            except Exception as e:
                raise ToolError("InternalError", f"{type(e).__name__}: {str(e)[:200]}")
            if (self.clock.now() - p0) * 1000 > probe_max:
                slow += 1
            if all(not w.same(node) for w in present):
                return {"closed": True, "verification": self._hint(verification(
                    "Verified", polls=polls, slowProbes=slow, waitedMs=int((self.clock.now() - t0) * 1000)), r)}
            elapsed_ms = (self.clock.now() - t0) * 1000
            if elapsed_ms >= timeout_ms:
                raise ToolError("CloseTimeout", f"{t['ref']} still present {timeout_ms} ms after the close ({polls} probes)",
                                "MaybeAfterEffect", polls=polls, slowProbes=slow)
            self.clock.sleep(min(interval, max(0.0, (timeout_ms - elapsed_ms) / 1000)))

    # ------------------------------------------------------------------ ui.set_text
    def set_text(self, a: dict) -> dict:
        t = a["target"]
        validate_selector(t)
        ex = parse_expect(a["expect"], EXPECT_KINDS, t["ref"], a) if a.get("expect") is not None else None
        return self._guarded("ui.set_text", a, lambda call: self._set(call, a, t, ex))

    def _set(self, call: Call, a: dict, t: dict, ex) -> dict:
        b = self.b
        r = resolve(b, t)
        node = r.node
        before = b.value_of(node)
        if before is None:
            raise ToolError("ElementNotEditable", f"{t['ref']} has no Value pattern to set")
        bound = bind(ex, b, b.top_of(node), node) if ex else None
        pre = capture_pre(bound, b) if bound else None
        try:
            call.started({"expect": pre})
            try:
                b.set_value(node, a["text"])
            except ToolError:
                raise
            except Exception as e:
                raise ToolError("OutcomeUnknown", f"the set raised {type(e).__name__}: the value may or may not have changed",
                                "MaybeAfterEffect")
            xv = verdict(bound, pre, b, self.clock) if bound else None
        finally:
            if bound:
                bound.close()
        own = self._read_back_set(node, before, a["text"])
        v = self._hint(combine(own, xv), r)
        return self._finish(call, {"set": True, "verification": v}, v, ex,
                            "the value after the set differs from the text")

    def _read_back_set(self, node: Node, before: str, text: str) -> dict:
        t0 = self.clock.now()
        while True:
            post = self.b.value_of(node)
            if post == text or (self.clock.now() - t0) * 1000 >= SELF_CHECK_TIMEOUT_MS:
                break
            self.clock.sleep(0.05)
        if post == text:                                    # evidence: lengths and a hash, never the value
            return verification("Verified", valueLenBefore=len(before), valueLenAfter=len(post), valueHash=_h(post))
        return verification("VerificationFailed", valueLenBefore=len(before), valueLenAfter=len(post or ""),
                            wantHash=_h(text), gotHash=_h(post))
