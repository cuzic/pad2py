"""The lifecycle tools (run/get/close/set) over a fake backend: allowlist, resolution, waits, read-back, journal."""
from __future__ import annotations

import hashlib
import itertools
import json
import os
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from truestep_pywinauto.ui_server import catalog
from truestep_pywinauto.ui_server.journal import Journal
from truestep_pywinauto.ui_server.model import ToolError
from truestep_pywinauto.ui_server.server import handle
from truestep_pywinauto.ui_server.tools import UiTools
from ui_fakes import FakeBackend, FakeClock, N, sel, step

PROV = {"position": "main.0", "state": "approved"}
SPEC = Path(__file__).resolve().parents[1] / "spec"


class LifeBackend(FakeBackend):
    """A FakeBackend that can also launch processes, close windows and set values."""

    def __init__(self, clock, windows):
        super().__init__(clock, windows)
        self.procs = {}                 # pid -> {"alive": bool, "image": str}
        self._pids = itertools.count(1000)
        self.launches = []              # (path, command_args, window_style)
        self.on_launch = None           # fn(pid) run when a process starts
        self.closed = []                # nodes asked to close, in order
        self.close_removes = True       # False: the window ignores the close (CloseTimeout)
        self.brought = []
        self.bring_works = True         # False: bring_to_front leaves the foreground alone
        self.sets = []                  # (node, text)
        self.window_visible = True      # False: launched processes show no window (the soft timeout)

    def launch(self, path, command_args, window_style):
        self._maybe_raise("launch")
        self.launches.append((path, command_args, window_style))
        pid = next(self._pids)
        self.procs[pid] = {"alive": True, "image": os.path.basename(path)}
        if self.on_launch:
            self.on_launch(pid)
        return pid

    def process_alive(self, pid):
        return self.procs.get(pid, {"alive": False})["alive"]

    def process_image(self, pid):
        return self.procs.get(pid, {}).get("image", "")

    def has_window(self, pid):
        return self.window_visible

    def bring_to_front(self, node):
        self._maybe_raise("bring_to_front")
        self.brought.append(node)
        if self.bring_works:
            self.fg = node

    def close_window(self, node):
        self._maybe_raise("close_window")
        self.closed.append(node)
        if self.close_removes:
            self.windows = [w for w in self.windows if not w.same(node)]

    def set_value(self, node, text):
        self._maybe_raise("set_value")
        self.sets.append((node, text))
        self.values[node.runtime_id] = text


class App:
    """An app window with a text field, plus a second window of another process."""

    def __init__(self, tmp_path, be_cls=LifeBackend):
        self.clock = FakeClock()
        self.field = N("", "Edit", class_name="Edit1", automation_id="name")
        self.win = N("App", "Window", [self.field], process_name="app")
        self.other = N("Other", "Window", pid=500, process_name="other")
        self.be = be_cls(self.clock, [self.win, self.other])
        self.be.focus = self.field
        self.be.fg = self.win
        self.be.values[self.field.runtime_id] = ""
        self.j = Journal(str(tmp_path), self.clock, owner=lambda: {"pid": 1, "start": "s"}, alive=lambda o: True)
        self.tools = UiTools(self.be, self.j, self.clock)
        self.screen = sel("App", step("App", "Window"))
        self.field_sel = sel("App/Name field", step("App", "Window"), path=[step(AutomationId="name")])
        self.counter = 0

    def cid(self):
        self.counter += 1
        return f"c{self.counter}"

    def rows(self):
        try:
            return [json.loads(l) for l in open(self.j.path)]
        except FileNotFoundError:
            return []


@pytest.fixture
def app(tmp_path):
    return App(tmp_path)


def fails(fn, *a, **kw) -> ToolError:
    with pytest.raises(ToolError) as e:
        fn(*a, **kw)
    return e.value


def exe(tmp_path, name="myapp.exe", content=b"fake-image"):
    p = tmp_path / name
    p.write_bytes(content)
    return str(p)


def sha_of(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def run(app, path, allow="dflt", **kw):
    args = {"path": path, "callId": app.cid(), **kw}
    if allow != "dflt":
        args["allow"] = allow
    return app.tools.call("ui.run_application", args)


# ------------------------------------------------------------------ run_application: the allowlist
def test_launch_allowed_by_name_returns_pid_and_verified(app, tmp_path):
    p = exe(tmp_path)
    r = run(app, p, allow=[{"name": "myapp"}])
    assert isinstance(r["pid"], int) and r["verification"]["status"] == "Verified"
    assert r["verification"]["evidence"]["image"] == "myapp"
    assert app.be.launches == [(os.path.abspath(p), "", "normal")]
    assert [row["ev"] for row in app.rows()] == ["Started", "Finished"]
    assert app.rows()[0]["pre"] == {"image": "myapp"}
    assert str(tmp_path) not in open(app.j.path).read()      # the resolved path is never journaled


def test_launch_name_match_ignores_case_and_exe_suffix(app, tmp_path):
    p = exe(tmp_path)
    assert run(app, p, allow=[{"name": "MYAPP.EXE"}])["verification"]["status"] == "Verified"


def test_launch_path_match_unifies_separators_and_case(app, tmp_path):
    p = exe(tmp_path)
    backslashed = p.replace("/", "\\").upper()
    assert run(app, p, allow=[{"path": backslashed}])["verification"]["status"] == "Verified"
    e = fails(run, app, p, allow=[{"path": backslashed + "X"}])
    assert e.code == "LaunchDenied" and e.timing == "BeforeEffect" and len(app.be.launches) == 1


def test_launch_args_none_by_default_and_any_when_listed(app, tmp_path):
    p = exe(tmp_path)
    assert run(app, p, allow=[{"name": "myapp"}], commandArgs="")["pid"]
    e = fails(run, app, p, allow=[{"name": "myapp"}], commandArgs="--x")
    assert e.code == "LaunchDenied" and len(app.be.launches) == 1
    r = run(app, p, allow=[{"name": "myapp", "args": "any"}], commandArgs="--x --y")
    assert app.be.launches[-1][1] == "--x --y" and r["verification"]["status"] == "Verified"


def test_launch_sha256_of_the_resolved_exe(app, tmp_path):
    p = exe(tmp_path)
    assert run(app, p, allow=[{"name": "myapp", "sha256": sha_of(p)}])["pid"]
    e = fails(run, app, p, allow=[{"name": "myapp", "sha256": "0" * 64}])
    assert e.code == "LaunchDenied" and len(app.be.launches) == 1


def test_launch_denied_without_an_allowlist(app, tmp_path):
    p = exe(tmp_path)
    e = fails(run, app, p)                                   # no allow argument at all
    assert e.code == "LaunchDenied" and e.timing == "BeforeEffect"
    e = fails(run, app, p, allow=[])                         # an empty allowlist denies everything
    assert e.code == "LaunchDenied"
    assert app.be.launches == [] and app.rows() == []


@pytest.mark.parametrize("allow", [[{"nickname": "myapp"}], [{"name": "", "path": ""}], ["myapp"],
                                   [{"name": "myapp", "sha256": "xyz"}], [{"name": "myapp", "args": "sometimes"}],
                                   [{"name": "myapp", "users": ["a"]}], [{"name": 5, "path": "x"}]])
def test_launch_malformed_allowlist_is_invalid_argument(app, tmp_path, allow):
    e = fails(run, app, exe(tmp_path), allow=allow)
    assert e.code == "InvalidArgument" and e.timing == "BeforeEffect" and "allow" in e.message
    assert app.be.launches == []


def test_launch_allow_is_not_a_list_is_invalid_argument(app, tmp_path):
    e = fails(run, app, exe(tmp_path), allow={"name": "myapp"})
    assert e.code == "InvalidArgument" and "argument allow" in e.message and app.be.launches == []


# ------------------------------------------------------------------ run_application: path resolution
def test_launch_separator_path_used_as_is(app, tmp_path):
    p = exe(tmp_path)
    assert run(app, p, allow=[{"name": "myapp"}])["pid"]
    assert app.be.launches == [(os.path.abspath(p), "", "normal")]


def test_launch_relative_path_resolves_against_the_cwd(app, tmp_path, monkeypatch):
    (tmp_path / "sub").mkdir()
    p = exe(tmp_path / "sub", "tool.exe")
    monkeypatch.chdir(tmp_path)
    assert run(app, os.path.join("sub", "tool.exe"), allow=[{"name": "tool"}])["pid"]
    assert app.be.launches[0][0] == os.path.abspath(p)


def test_launch_bare_name_searches_path_and_adds_exe(app, tmp_path, monkeypatch):
    exe(tmp_path, "tool.exe")
    monkeypatch.setenv("PATH", str(tmp_path))
    assert run(app, "tool", allow=[{"name": "tool"}])["pid"]
    assert app.be.launches[0][0] == os.path.abspath(str(tmp_path / "tool.exe"))


def test_launch_bare_name_with_extension_searches_as_is(app, tmp_path, monkeypatch):
    exe(tmp_path, "tool.exe")
    monkeypatch.setenv("PATH", str(tmp_path))
    assert run(app, "tool.exe", allow=[{"name": "tool"}])["pid"]
    e = fails(run, app, "tool.bat", allow=[{"name": "tool"}])
    assert e.code == "AppNotFound"                            # no .bat fallback: .exe only


def test_launch_bare_name_does_not_search_the_cwd(app, tmp_path, monkeypatch):
    exe(tmp_path, "lonely.exe")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", os.pathsep.join(x for x in os.environ.get("PATH", "").split(os.pathsep) if x))
    if str(tmp_path) in os.environ.get("PATH", "").split(os.pathsep):
        pytest.skip("the test directory is on PATH")
    e = fails(run, app, "lonely", allow=[{"name": "lonely"}])
    assert e.code == "AppNotFound" and app.be.launches == []


def test_launch_missing_path_is_app_not_found(app, tmp_path):
    e = fails(run, app, str(tmp_path / "nope.exe"), allow=[{"name": "nope"}])
    assert e.code == "AppNotFound" and e.timing == "BeforeEffect" and app.be.launches == [] and app.rows() == []


# ------------------------------------------------------------------ run_application: launch and settle
def test_launch_failure_is_launch_failed_before_effect(app, tmp_path):
    app.be.raise_on["launch"] = OSError("noexec")
    e = fails(run, app, exe(tmp_path), allow=[{"name": "myapp"}])
    assert e.code == "LaunchFailed" and e.timing == "BeforeEffect"
    assert [r["ev"] for r in app.rows()] == ["Started", "Finished"] and "error" in app.rows()[-1]


def test_launch_window_style_default_and_passthrough(app, tmp_path):
    p = exe(tmp_path)
    run(app, p, allow=[{"name": "myapp"}])
    run(app, p, allow=[{"name": "myapp"}], windowStyle="maximized")
    assert [s for _, _, s in app.be.launches] == ["normal", "maximized"]


def test_launch_settle_returns_at_once_when_healthy(app, tmp_path):
    run(app, exe(tmp_path), allow=[{"name": "myapp"}])
    assert app.clock.now() == 0                               # no waiting on the happy path


def test_launch_process_exited_early(app, tmp_path):
    app.be.on_launch = lambda pid: app.be.procs.__setitem__(pid, {"alive": False, "image": "myapp.exe"})
    e = fails(run, app, exe(tmp_path), allow=[{"name": "myapp"}])
    assert e.code == "ProcessExitedEarly" and e.timing == "MaybeAfterEffect" and "exited" in e.message


def test_launch_image_mismatch_is_process_exited_early(app, tmp_path):
    app.be.on_launch = lambda pid: app.be.procs.__setitem__(pid, {"alive": True, "image": "other.exe"})
    e = fails(run, app, exe(tmp_path), allow=[{"name": "myapp"}], timeoutMs=300)
    assert e.code == "ProcessExitedEarly" and e.timing == "MaybeAfterEffect" and "not confirmed" in e.message
    assert 300 <= app.clock.now() * 1000 <= 500


def test_launch_same_callid_is_replayed_without_launching_again(app, tmp_path):
    args = {"path": exe(tmp_path), "allow": [{"name": "myapp"}], "callId": "same"}
    r1 = app.tools.call("ui.run_application", args)
    r2 = app.tools.call("ui.run_application", args)
    assert r2["replayed"] is True and r2["pid"] == r1["pid"] and len(app.be.launches) == 1
    other = {**args, "windowStyle": "maximized"}          # resolves and is allowed, but reuses the key
    assert fails(app.tools.call, "ui.run_application", other).code == "IdempotencyKeyReused"


# ------------------------------------------------------------------ run_application: the direct launch (no job anywhere, ui.md 5.6)
def test_launch_pid_comes_straight_from_the_spawn(app, tmp_path):
    p = exe(tmp_path)
    r = run(app, p, allow=[{"name": "myapp"}])
    assert r["pid"] == 1000 and r["verification"]["status"] == "Verified"
    assert r["verification"]["evidence"] == {"image": "myapp", "window": True}
    assert app.be.launches == [(os.path.abspath(p), "", "normal")]
    assert [row["ev"] for row in app.rows()] == ["Started", "Finished"]
    assert app.rows()[0]["pre"] == {"image": "myapp"}


def test_launch_no_shell_seam_left():
    """FI34 deleted the COM/snapshot escape: no backend seam and no discovery helper may linger."""
    from truestep_pywinauto.ui_server import uia_backend
    assert not hasattr(uia_backend.UiaBackend, "shell_launch")
    assert not hasattr(uia_backend.UiaBackend, "snapshot_pids")
    assert not hasattr(UiTools, "_shell_discover")


def test_launch_dead_during_settle_is_process_exited_early(app, tmp_path):
    app.be.window_visible = False                           # the settle loops, so the death lands inside it
    app.clock.at(0.05, lambda: app.be.procs.__setitem__(1000, {"alive": False, "image": "myapp.exe"}))
    e = fails(run, app, exe(tmp_path), allow=[{"name": "myapp"}], timeoutMs=1000)
    assert e.code == "ProcessExitedEarly" and e.timing == "MaybeAfterEffect" and "exited" in e.message


# ------------------------------------------------------------------ run_application: the window-aware settle
def test_settle_waits_for_the_window(app, tmp_path):
    app.be.window_visible = False                           # the window appears late, as a real application does
    app.clock.at(0.25, lambda: setattr(app.be, "window_visible", True))
    r = run(app, exe(tmp_path), allow=[{"name": "myapp"}], timeoutMs=2000)
    assert r["verification"]["status"] == "Verified"
    assert r["verification"]["evidence"] == {"image": "myapp", "window": True}
    assert 250 <= app.clock.now() * 1000 <= 500


def test_settle_windowless_is_soft_verified(app, tmp_path):
    app.be.window_visible = False                           # a console launch: alive is enough
    r = run(app, exe(tmp_path), allow=[{"name": "myapp"}], timeoutMs=300)
    assert r["pid"] and r["verification"]["status"] == "Verified"
    assert r["verification"]["evidence"] == {"image": "myapp", "window": False}
    assert 300 <= app.clock.now() * 1000 <= 500


# ------------------------------------------------------------------ ui.get_window
def get(app, target=None, timeout=5000, **kw):
    return app.tools.call("ui.get_window", {"target": target or app.screen, "timeoutMs": timeout, **kw})


def test_get_window_found_returns_the_normalized_record(app):
    r = get(app)
    assert r["window"] == {"ref": "App", "window": [{"controlType": "Window", "match": {"Name": {"eq": "App"}}}]}
    assert list(r["window"]) == ["ref", "window"]                     # keys sorted: stable bytes even dumped naively
    assert list(r["window"]["window"][0]) == ["controlType", "match"]
    assert r["verification"]["status"] == "Verified"
    assert r["verification"]["evidence"]["polls"] == 1
    assert app.rows() == []


def test_get_window_waits_then_finds(app):
    late = sel("Late", step("Late", "Window"))
    app.clock.at(0.45, lambda: app.be.windows.append(N("Late", "Window")))
    r = get(app, late)
    assert r["window"]["ref"] == "Late" and r["verification"]["evidence"]["polls"] >= 2
    assert 400 <= r["verification"]["evidence"]["waitedMs"] <= 700


def test_get_window_timeout_reports_polls(app):
    e = fails(get, app, sel("Never", step("Never", "Window")), 1000)
    assert e.code == "ElementWaitTimeout" and e.timing == "BeforeEffect"
    assert e.extra["polls"] in (1000 // catalog.POLL["intervalMs"] + 1, 1000 // catalog.POLL["intervalMs"] + 2)


def test_get_window_timeout_overshoots_by_at_most_one_probe(app):
    app.be.probe_cost = 0.4
    e = fails(get, app, sel("Never", step("Never", "Window")), 2000)
    assert e.code == "ElementWaitTimeout"
    assert 2000 <= app.clock.now() * 1000 <= 2000 + 1000


def test_get_window_timeout_zero_is_a_single_probe(app):
    e = fails(get, app, sel("Never", step("Never", "Window")), 0)
    assert e.code == "ElementWaitTimeout" and e.extra["polls"] == 1
    assert get(app, timeout=0)["window"]["ref"] == "App"      # ... but a present window is still found


def test_get_window_ambiguity_is_raised_not_waited_out(app):
    app.be.windows.append(N("App", "Window"))
    e = fails(get, app, timeout=5000)
    assert e.code == "ElementAmbiguous" and app.clock.now() < 1


def test_get_window_rejects_an_element_path(app):
    e = fails(get, app, app.field_sel)
    assert e.code == "InvalidArgument" and e.timing == "BeforeEffect" and "window record" in e.message
    e = fails(get, app, "not-a-record")
    assert e.code == "InvalidArgument" and "argument target" in e.message


def test_get_window_hidden_window_is_not_found(app):
    app.win.visible = False
    assert fails(get, app, timeout=300).code == "ElementWaitTimeout"


def test_get_window_bring_to_front_verified(app):
    app.be.fg = app.other
    r = get(app, bringToFront=True)
    assert r["verification"]["status"] == "Verified" and app.be.fg is app.win and app.be.brought == [app.win]


def test_get_window_bring_to_front_failed(app):
    app.be.bring_works = False
    app.be.fg = app.other
    e = fails(get, app, bringToFront=True)
    assert e.code == "VerificationFailed" and e.timing == "MaybeAfterEffect"


def test_get_window_slow_probes_are_counted(app):
    app.be.probe_cost = 2.0                                   # over probeMaxMs (1.5 s)
    r = get(app)
    assert r["verification"]["evidence"]["slowProbes"] == 1 and r["verification"]["status"] == "Verified"


# ------------------------------------------------------------------ ui.close_window
def close(app, target=None, **kw):
    return app.tools.call("ui.close_window", {"target": target or app.screen, **kw})


def test_close_one_window_verified(app):
    r = close(app)
    assert r == {"closed": True, "verification": r["verification"]}
    assert r["verification"]["status"] == "Verified" and app.be.closed == [app.win]
    assert [w.name for w in app.be.windows] == ["Other"] and app.rows() == []


def test_close_zero_matches_closes_nothing(app):
    e = fails(close, app, sel("Never", step("Never", "Window")))
    assert e.code == "ElementNotFound" and e.timing == "BeforeEffect" and app.be.closed == []


def test_close_two_matches_closes_nothing(app):
    app.be.windows.append(N("App", "Window"))
    e = fails(close, app)
    assert e.code == "ElementAmbiguous" and e.timing == "BeforeEffect" and app.be.closed == []


def test_close_own_pids_match_and_mismatch(app):
    assert close(app, ownPids=[100])["closed"] is True
    app.be.windows.append(N("App2", "Window", pid=700, process_name="app2"))
    scr2 = sel("App2", step("App2", "Window"))
    e = fails(close, app, scr2, ownPids=[100])
    assert e.code == "CloseDenied" and e.timing == "BeforeEffect" and len(app.be.closed) == 1


def test_close_own_pids_malformed(app):
    e = fails(close, app, ownPids=["100"])
    assert e.code == "InvalidArgument" and "ownPids" in e.message
    e = fails(close, app, ownPids="100")
    assert e.code == "InvalidArgument" and "ownPids" in e.message and app.be.closed == []


def test_close_timeout_when_the_window_stays(app):
    app.be.close_removes = False
    e = fails(close, app)
    assert e.code == "CloseTimeout" and e.timing == "MaybeAfterEffect" and app.be.closed == [app.win]
    assert e.extra["polls"] >= 2


def test_close_default_timeout_is_5000(app):
    app.be.close_removes = False
    fails(close, app)
    assert 5000 <= app.clock.now() * 1000 <= 5100


def test_close_never_kills(app, tmp_path):
    pid = run(app, exe(tmp_path), allow=[{"name": "myapp"}])["pid"]
    close(app)
    assert app.be.closed == [app.win]                         # only the polite close was sent ...
    assert app.be.process_alive(pid)                          # ... and no process was touched
    assert not hasattr(app.be, "kill") and not hasattr(app.be, "terminate")


def test_close_rejects_an_element_path(app):
    e = fails(close, app, app.field_sel)
    assert e.code == "InvalidArgument" and "window record" in e.message and app.be.closed == []


def test_close_exception_is_outcome_unknown(app):
    app.be.raise_on["close_window"] = OSError("x")
    assert fails(close, app).code == "OutcomeUnknown"


# ------------------------------------------------------------------ ui.set_text
def set_text(app, text="hello", target=None, **kw):
    return app.tools.call("ui.set_text", {"target": target or app.field_sel, "text": text, "mode": "replace",
                                          "callId": app.cid(), **kw})


def test_set_text_replace_is_verified_with_length_and_hash_only(app):
    r = set_text(app, "Yamada")
    v = r["verification"]
    assert r["set"] is True and v["status"] == "Verified"
    assert app.be.values[app.field.runtime_id] == "Yamada"
    assert v["evidence"]["valueLenAfter"] == 6 and v["evidence"]["valueLenBefore"] == 0 and "valueHash" in v["evidence"]
    assert "Yamada" not in json.dumps(r) and "Yamada" not in open(app.j.path).read()
    assert [row["ev"] for row in app.rows()] == ["Started", "Finished"]


def test_set_text_readback_failure(app):
    orig = app.be.set_value

    def upper(node, text):
        orig(node, text.upper())
    app.be.set_value = upper
    e = fails(set_text, app, "abc")
    assert e.code == "VerificationFailed" and e.timing == "MaybeAfterEffect"
    assert "differs from the text" in e.message and "ABC" not in json.dumps(e.to_dict())


def test_set_text_without_a_value_pattern(app):
    del app.be.values[app.field.runtime_id]
    e = fails(set_text, app, "x")
    assert e.code == "ElementNotEditable" and e.timing == "BeforeEffect"
    assert app.be.sets == [] and app.rows() == []


@pytest.mark.parametrize("mode", ["append", "", "REPLACE"])
def test_set_text_mode_must_be_replace(app, mode):
    args = {"target": app.field_sel, "text": "x", "mode": mode, "callId": app.cid()}
    e = fails(app.tools.call, "ui.set_text", args)
    assert e.code == "InvalidArgument" and e.timing == "BeforeEffect" and "argument mode" in e.message
    assert app.be.sets == [] and app.rows() == []


def test_set_text_missing_mode_is_invalid_argument(app):
    args = {"target": app.field_sel, "text": "x", "callId": app.cid()}
    e = fails(app.tools.call, "ui.set_text", args)
    assert e.code == "InvalidArgument" and "missing argument mode" in e.message and app.be.sets == []


def test_set_text_with_an_approved_expect(app):
    ex = {"kind": "elementAppears", "scope": "targetWindow", "match": {"name": "Saved"}, "element": None,
          "withinMs": 2000, "provenance": PROV}
    app.clock.at(0.1, lambda: setattr(app.win._children[0], "name", "Saved"))
    v = set_text(app, "x", expect=ex)["verification"]
    assert v["status"] == "Verified"


def test_set_text_expect_not_observed_is_verification_failed(app):
    ex = {"kind": "elementAppears", "scope": "targetWindow", "match": {"name": "Saved"}, "element": None,
          "withinMs": 300, "provenance": PROV}
    assert fails(set_text, app, "x", expect=ex).code == "VerificationFailed"


def test_set_text_exception_is_outcome_unknown_and_replayed(app):
    app.be.raise_on["set_value"] = OSError("x")
    args = {"target": app.field_sel, "text": "v", "mode": "replace", "callId": "k"}
    assert fails(app.tools.call, "ui.set_text", args).code == "OutcomeUnknown"
    del app.be.raise_on["set_value"]
    e = fails(app.tools.call, "ui.set_text", args)
    assert e.code == "OutcomeUnknown" and e.extra["replayed"] and app.be.sets == []


def test_set_text_same_callid_is_replayed(app):
    args = {"target": app.field_sel, "text": "v", "mode": "replace", "callId": "same"}
    app.tools.call("ui.set_text", args)
    assert app.tools.call("ui.set_text", args)["replayed"] is True and len(app.be.sets) == 1


def test_set_text_record_validation(app):
    e = fails(app.tools.call, "ui.set_text", {"target": 42, "text": "x", "mode": "replace", "callId": "a"})
    assert e.code == "InvalidArgument" and "argument target" in e.message
    e = fails(app.tools.call, "ui.set_text", {"target": {"window": []}, "text": "x", "mode": "replace", "callId": "b"})
    assert e.code == "InvalidArgument" and "selector" in e.message
    assert app.be.sets == []


# ------------------------------------------------------------------ send_keys with a window record (a value passed through)
def test_send_keys_integer_context_is_invalid_argument(app):
    e = fails(app.tools.call, "ui.send_keys", {"text": "x", "context": 42, "callId": "i"})
    assert e.code == "InvalidArgument" and e.timing == "BeforeEffect" and app.be.sent == [] and app.rows() == []


def test_send_keys_window_record_is_resolved_at_send_time(app):
    rec = dict(app.screen)                                # the record names the App window ...
    app.be.windows.remove(app.win)
    app.be.windows.append(N("App", "Window", pid=100, process_name="app"))
    app.be.fg = app.be.windows[-1]                        # ... which is now a new window object
    r = app.tools.call("ui.send_keys", {"text": "a{Tab}", "context": rec, "callId": "r"})
    assert r["sent"] is True and app.be.sent == [("a{TAB}", 0)]


def test_send_keys_window_record_checks_foreground_and_process(app):
    send = lambda ctx: app.tools.call("ui.send_keys", {"text": "a{Tab}", "context": ctx, "callId": app.cid()})
    assert send(app.screen)["sent"] is True
    app.be.fg = app.other                               # another window, another process
    assert fails(send, app.screen).code == "FocusLost"
    app.be.fg = N("App", "Window", pid=500)             # the same name, another process
    assert fails(send, app.screen).code == "FocusLost" and len(app.be.sent) == 1 and len(app.rows()) == 2


# ------------------------------------------------------------------ dispatch, catalog, server
def test_lifecycle_argument_validation(app, tmp_path):
    p = exe(tmp_path)
    assert fails(app.tools.call, "ui.nope", {}).code == "InvalidArgument"
    e = fails(app.tools.call, "ui.run_application", {"path": p, "allow": []})
    assert e.code == "InvalidArgument" and "missing argument callId" in e.message
    e = fails(app.tools.call, "ui.run_application", {"path": p, "allow": [], "callId": "x", "windowStyle": "tiny"})
    assert e.code == "InvalidArgument" and "argument windowStyle" in e.message
    e = fails(app.tools.call, "ui.run_application", {"path": p, "allow": [], "callId": "x", "timeoutMs": -1})
    assert e.code == "InvalidArgument" and "argument timeoutMs" in e.message
    e = fails(app.tools.call, "ui.get_window", {"target": app.screen})
    assert e.code == "InvalidArgument" and "missing argument timeoutMs" in e.message
    e = fails(app.tools.call, "ui.close_window", {"target": app.screen, "ownPids": {}})
    assert e.code == "InvalidArgument" and "argument ownPids" in e.message
    e = fails(app.tools.call, "ui.set_text", {"target": app.field_sel, "text": "x", "mode": "replace"})
    assert e.code == "InvalidArgument" and "missing argument callId" in e.message


def test_lifecycle_catalog_entries():
    cat = catalog.build()
    schema = json.loads((SPEC / "schema" / "catalog.schema.json").read_text(encoding="utf-8"))
    errs = list(Draft202012Validator(schema).iter_errors(cat))
    assert not errs, errs[0].message
    acts = {a["id"]: a for a in cat["actions"]}
    assert {"ui.run_application", "ui.get_window", "ui.close_window", "ui.set_text"} <= set(acts)
    run_a, get_a, close_a, set_a = (acts[t] for t in ("ui.run_application", "ui.get_window", "ui.close_window", "ui.set_text"))
    assert run_a["safety"] == {"effect": "Destructive", "idempotent": False} and run_a["requiresCallId"]
    assert get_a["safety"] == {"effect": "Additive", "idempotent": True} and not get_a["requiresCallId"]
    assert close_a["safety"] == {"effect": "Destructive", "idempotent": True} and not close_a["requiresCallId"]
    assert set_a["safety"] == {"effect": "Destructive", "idempotent": False} and set_a["requiresCallId"]
    for a in (run_a, get_a, close_a, set_a):                # requiresCallId iff the worst case is not idempotent
        assert a["requiresCallId"] == (not a["safety"]["idempotent"])
        assert a["verification"]["verifiable"] is True
    assert set_a["expectKinds"] == catalog.EXPECT_KINDS and "expect" in set_a["inputSchema"]["properties"]
    assert "expectKinds" not in run_a and "expectKinds" not in get_a and "expectKinds" not in close_a
    assert get_a["poll"] == {"intervalMs": catalog.POLL["intervalMs"], "probeMaxMs": catalog.POLL["probeMaxMs"]}
    assert close_a["poll"] == get_a["poll"]                 # the same UIA search cost as ui.wait_element
    assert "poll" not in run_a and "poll" not in set_a
    codes = {a["id"]: {e["code"]: e["timing"] for e in a["errors"]} for a in (run_a, get_a, close_a, set_a)}
    assert codes["ui.run_application"] == {"InvalidArgument": "BeforeEffect", "AppNotFound": "BeforeEffect",
                                            "LaunchFailed": "BeforeEffect", "LaunchDenied": "BeforeEffect",
                                            "IdempotencyKeyReused": "BeforeEffect", "InFlight": "BeforeEffect",
                                            "ProcessExitedEarly": "MaybeAfterEffect", "OutcomeUnknown": "MaybeAfterEffect",
                                            "InternalError": "MaybeAfterEffect"}
    assert codes["ui.get_window"] == {"InvalidArgument": "BeforeEffect", "ElementAmbiguous": "BeforeEffect",
                                       "ElementWaitTimeout": "BeforeEffect", "VerificationFailed": "MaybeAfterEffect",
                                       "InternalError": "MaybeAfterEffect"}
    assert codes["ui.close_window"] == {"InvalidArgument": "BeforeEffect", "ElementNotFound": "BeforeEffect",
                                         "ElementAmbiguous": "BeforeEffect", "CloseDenied": "BeforeEffect",
                                         "CloseTimeout": "MaybeAfterEffect", "OutcomeUnknown": "MaybeAfterEffect",
                                         "InternalError": "MaybeAfterEffect"}
    assert codes["ui.set_text"]["ElementNotEditable"] == "BeforeEffect"
    assert codes["ui.set_text"]["VerificationFailed"] == "MaybeAfterEffect"
    for t, field in (("ui.run_application", "pid"), ("ui.get_window", "window"), ("ui.close_window", "closed"),
                     ("ui.set_text", "set")):
        assert field in acts[t]["outputSchema"]["properties"] and field in acts[t]["outputSchema"]["required"]


def test_handle_dispatches_the_lifecycle_tools(app, tmp_path):
    err, p = handle(app.tools, "ui.get_window", {"target": app.screen, "timeoutMs": 100})
    assert not err and p["window"]["ref"] == "App"
    err, p = handle(app.tools, "ui.close_window", {"target": app.screen})
    assert not err and p["closed"] is True
    err, p = handle(app.tools, "ui.set_text", {"target": app.field_sel, "text": "v", "mode": "nope", "callId": "h"})
    assert err and p["code"] == "InvalidArgument" and p["timing"] == "BeforeEffect"
    p = exe(tmp_path)
    err, r = handle(app.tools, "ui.run_application", {"path": p, "allow": [{"name": "myapp"}], "callId": "h2"})
    assert not err and isinstance(r["pid"], int)
