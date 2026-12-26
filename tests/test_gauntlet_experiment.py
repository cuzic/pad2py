from contextlib import contextmanager
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path, PureWindowsPath
import re
import runpy
import subprocess
import sys
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

from truestep.cli import main
from fake_pywinauto import FakeControl, FakeElementNotFoundError, FakeRegistry, FakeWrapperObject, fake_pywinauto_desktop


FLOW = Path(__file__).resolve().parents[1] / "experiments" / "gauntlet" / "flow.txt"


def pre_truestep(generated: bytes) -> bytes:
    """truestep への組み替え(pre-truestep タグ)より前に VM で実行した生成コードを、今の名前で書いたもの。

    変わるのは部品の import の名前(dump_daemon.pad_action_lib → truestep_actions)と、
    名前の順で並べる先頭の import の並びだけ。
    """
    text = generated.replace(b"from dump_daemon.pad_action_lib ", b"from truestep_actions ")
    header, blank, body = text.partition(b"\n\n")
    return b"\n".join(sorted(header.split(b"\n"))) + blank + body


@pytest.mark.parametrize("child", [False, True])
def test_element_exists_does_not_mutate_reusable_criteria(monkeypatch, child):
    from truestep_actions.ui_selector_actions import element_exists

    original = [{"title": "Gauntlet", "visible_only": True}]
    if child:
        original.append({"auto_id": "txtName", "enabled_only": True})

    class WindowSpecification:
        criteria = [item.copy() for item in original]

        def __resolve_control(self, criteria, *, timeout, retry_interval):
            assert (timeout, retry_interval) == (0, 0)
            assert criteria == [dict(item, visible_only=False, enabled_only=False) for item in original]
            return (SimpleNamespace(handle=0),)

    monkeypatch.setitem(sys.modules, "pywinauto.controls", SimpleNamespace(
        InvalidElement=type("InvalidElement", (Exception,), {}),
        InvalidWindowHandle=type("InvalidWindowHandle", (Exception,), {}),
    ))
    monkeypatch.setitem(sys.modules, "pywinauto.findbestmatch", SimpleNamespace(MatchError=LookupError))
    selector = WindowSpecification()
    with fake_pywinauto_desktop():
        assert element_exists(selector)
    assert selector.criteria == original


def test_enabled_state_does_not_read_provider_after_wrapper_lookup_expires(monkeypatch):
    from truestep_actions import ui_selector_actions

    clock = 0

    def acquire():
        nonlocal clock
        clock = 1
        return SimpleNamespace(is_enabled=lambda: pytest.fail("read state after the deadline"))

    selector = SimpleNamespace(exists=lambda **_: True, wrapper_object=acquire)
    monkeypatch.setattr(ui_selector_actions, "monotonic", lambda: clock)

    with fake_pywinauto_desktop():
        assert not ui_selector_actions.element_has_enabled_state(selector, enabled=True, deadline=1)


@pytest.mark.parametrize(("state", "enabled", "expected"), [(False, False, True), (None, False, False), (True, True, True)])
def test_enabled_state_resolves_element_once(monkeypatch, state, enabled, expected):
    from truestep_actions.ui_selector_actions import element_has_enabled_state

    calls = []

    class WindowSpecification:
        criteria = [{"title": "Gauntlet"}, {"auto_id": "txtName"}]

        def __resolve_control(self, criteria, *, timeout, retry_interval):
            calls.append((criteria, timeout, retry_interval))
            if state is None:
                raise FakeElementNotFoundError("missing element")
            return (None, SimpleNamespace(is_enabled=lambda: state))

    monkeypatch.setitem(sys.modules, "pywinauto.controls", SimpleNamespace(
        InvalidElement=type("InvalidElement", (Exception,), {}),
        InvalidWindowHandle=type("InvalidWindowHandle", (Exception,), {}),
    ))
    monkeypatch.setitem(sys.modules, "pywinauto.findbestmatch", SimpleNamespace(MatchError=LookupError))
    selector = WindowSpecification()
    with fake_pywinauto_desktop():
        assert element_has_enabled_state(selector, enabled=enabled) is expected
    assert calls == [([
        {"title": "Gauntlet", "enabled_only": False, "visible_only": False},
        {"auto_id": "txtName", "enabled_only": False, "visible_only": False},
    ], 0, 0)]
    assert selector.criteria == [{"title": "Gauntlet"}, {"auto_id": "txtName"}]


@pytest.mark.parametrize(("hresult", "destroyed", "expected"), [
    (-2147220991, False, False), (-2147024891, True, False), (-2147024891, False, None),
])
def test_active_state_treats_only_disappearing_window_as_inactive(monkeypatch, hresult, destroyed, expected):
    from truestep_actions.ui_selector_actions import _window_wrapper_is_active

    alive = True

    def is_active():
        nonlocal alive
        alive = not destroyed
        error = RuntimeError("UIA state read failed")
        error.hresult = hresult
        raise error

    monkeypatch.setitem(sys.modules, "win32gui", SimpleNamespace(IsWindow=lambda handle: alive))
    wrapper = SimpleNamespace(handle=42, is_active=is_active)
    with fake_pywinauto_desktop():
        if expected is None:
            with pytest.raises(RuntimeError, match="UIA state read failed"):
                _window_wrapper_is_active(wrapper)
        else:
            assert _window_wrapper_is_active(wrapper) is expected


@pytest.mark.parametrize("present", [False, True])
def test_foreground_title_does_not_retry_disappearing_window(monkeypatch, present):
    from truestep_actions import ui_selector_actions
    from pywinauto.timings import TimeoutError

    attempts = []

    class WindowSpecification:
        criteria = [{"title": "Gauntlet"}]

        def __resolve_control(self, criteria, *, timeout, retry_interval):
            attempts.append((timeout, retry_interval))
            if not present:
                raise FakeElementNotFoundError("foreground window closed")
            return (SimpleNamespace(handle=0, window_text=lambda: "Gauntlet"),)

    selector = WindowSpecification()
    monkeypatch.setattr(ui_selector_actions, "window_by_handle", lambda handle, process_id: selector)
    monkeypatch.setitem(sys.modules, "win32gui", SimpleNamespace(GetForegroundWindow=lambda: 42))
    monkeypatch.setitem(sys.modules, "win32process", SimpleNamespace(GetWindowThreadProcessId=lambda handle: (1, 17)))
    monkeypatch.setitem(sys.modules, "pywinauto.controls", SimpleNamespace(
        InvalidElement=type("InvalidElement", (Exception,), {}),
        InvalidWindowHandle=type("InvalidWindowHandle", (Exception,), {}),
    ))
    monkeypatch.setitem(sys.modules, "pywinauto.findbestmatch", SimpleNamespace(MatchError=LookupError))
    with fake_pywinauto_desktop():
        if present:
            assert ui_selector_actions.foreground_window(with_title=True) == (selector, "Gauntlet")
        else:
            with pytest.raises(TimeoutError):
                ui_selector_actions.foreground_window(with_title=True)
    assert attempts == [(0, 0)]


def test_focus_wait_skips_window_destroyed_before_focus(monkeypatch):
    from truestep_actions import ui_selector_actions

    focused = []
    sleeps = []
    windows = iter([
        SimpleNamespace(handle=41, set_focus=lambda: focused.append(41)),
        SimpleNamespace(handle=42, set_focus=lambda: focused.append(42)),
    ])
    selector = SimpleNamespace(wrapper_object=lambda: next(windows))
    monkeypatch.setitem(sys.modules, "win32gui", SimpleNamespace(IsWindow=lambda handle: handle == 42))
    monkeypatch.setattr(ui_selector_actions, "sleep", sleeps.append)
    with fake_pywinauto_desktop():
        ui_selector_actions.focus_when_window_opens(selector)
    assert focused == [42]
    assert sleeps == [0.05]


@pytest.mark.parametrize(("timeout", "outcomes", "success", "focus", "require_wrapper"), [
    (0, ["live"], True, False, True), (0, ["live"], True, True, False),
    (0, ["missing"], False, False, True), (0, ["missing"], False, True, False),
    (0, ["destroyed"], False, False, True), (0, ["destroyed"], False, True, False),
    (0, ["live"], True, False, False), (0, ["missing"], False, False, False),
    (0.25, ["missing", "destroyed", "live"], True, False, True),
    (0.25, ["missing", "destroyed", "live"], True, True, False),
    (0.05, ["missing"], False, False, True), (0.05, ["missing"], False, True, False),
    (0.25, ["missing", "destroyed", "live"], True, False, False),
    (0.05, ["late"], False, False, False),
    (0.25, ["interrupted", "live"], True, False, False),
    (0.25, ["denied"], None, False, False),
    (None, ["interrupted", "destroyed", "live"], True, True, False),
])
def test_wait_resolves_pywinauto_window_without_backend_retries(
    monkeypatch, timeout, outcomes, success, focus, require_wrapper,
):
    from truestep_actions import ui_selector_actions

    calls = []
    focused = []
    now = 0.0

    def sleep(delay):
        nonlocal now
        now += delay

    class WindowSpecification:
        criteria = [{"title": "Gauntlet"}]

        def __resolve_control(self, criteria, *, timeout, retry_interval):
            calls.append((criteria, timeout, retry_interval))
            outcome = outcomes[len(calls) - 1]
            if outcome == "missing":
                raise FakeElementNotFoundError("missing window")
            if outcome in {"interrupted", "denied"}:
                error = RuntimeError(outcome)
                error.hresult = -2147220991 if outcome == "interrupted" else -2147024891
                raise error
            if outcome == "late":
                sleep(0.1)
            handle = 41 if outcome == "destroyed" else 42
            return (SimpleNamespace(handle=handle, set_focus=lambda: focused.append(handle)),)

    monkeypatch.setitem(sys.modules, "pywinauto.controls", SimpleNamespace(
        InvalidElement=type("InvalidElement", (Exception,), {}),
        InvalidWindowHandle=type("InvalidWindowHandle", (Exception,), {}),
    ))
    monkeypatch.setitem(sys.modules, "pywinauto.findbestmatch", SimpleNamespace(MatchError=LookupError))
    monkeypatch.setitem(sys.modules, "win32gui", SimpleNamespace(IsWindow=lambda handle: handle == 42))
    monkeypatch.setattr(ui_selector_actions, "monotonic", lambda: now)
    monkeypatch.setattr(ui_selector_actions, "sleep", sleep)
    selector = WindowSpecification()
    with fake_pywinauto_desktop():
        from pywinauto.timings import TimeoutError

        options = {"desired": True, "timeout": timeout, "focus": focus, "require_wrapper": require_wrapper}
        if timeout is None:
            ui_selector_actions.focus_when_window_opens(selector)
        elif success is None:
            with pytest.raises(RuntimeError, match="denied"):
                ui_selector_actions.wait_for_selector(selector, "exists", **options)
        elif success:
            result = ui_selector_actions.wait_for_selector(selector, "exists", **options)
            assert getattr(result, "handle", None) == (42 if timeout or focus or require_wrapper else None)
        else:
            with pytest.raises(TimeoutError):
                ui_selector_actions.wait_for_selector(selector, "exists", **options)
    criteria = {"title": "Gauntlet"}
    if timeout is not None:
        criteria.update(enabled_only=False, visible_only=False)
    assert calls == [([criteria], 0, 0)] * len(outcomes)
    assert selector.criteria == [{"title": "Gauntlet"}]
    assert focused == ([42] if success and focus else [])


@pytest.mark.parametrize("desired", [True, False])
@pytest.mark.parametrize("expires_during", ["lookup", "handle_check", "active", "access denied"])
def test_window_active_wait_does_not_read_state_after_deadline(monkeypatch, desired, expires_during):
    from truestep_actions import ui_selector_actions

    clock = 0

    class Selector:
        def _WindowSpecification__resolve_control(self):
            pytest.fail("the test replaces the resolver")

    def resolve(*args, **kwargs):
        nonlocal clock
        if expires_during == "lookup":
            clock = 1
        return SimpleNamespace(is_active=is_active)

    def is_active():
        nonlocal clock
        assert clock < 1, "read state after the deadline"
        clock = 1
        if expires_during == "access denied":
            error = RuntimeError("access denied")
            error.hresult = ui_selector_actions._E_ACCESSDENIED
            raise error
        return True

    def is_live(wrapper):
        nonlocal clock
        assert clock < 1, "checked handle after the deadline"
        if expires_during == "handle_check":
            clock = 1
        return True

    monkeypatch.setattr(ui_selector_actions, "monotonic", lambda: clock)
    monkeypatch.setattr(ui_selector_actions, "_resolve_without_retry", resolve)
    monkeypatch.setattr(ui_selector_actions, "_window_wrapper_is_live", is_live)
    with fake_pywinauto_desktop():
        from pywinauto.timings import TimeoutError

        with pytest.raises(TimeoutError):
            ui_selector_actions.wait_for_selector(Selector(), "active", desired=desired, timeout=1)


@pytest.mark.parametrize(("timeout", "change_at", "success"), [
    (0.1, 0.05, True), (0.1, 0.11, False), (0, 0, True), (0, 0.05, False),
])
@pytest.mark.parametrize(("criterion", "desired"), [("exists", False), ("active", False), ("active", True)])
def test_window_wait_only_accepts_state_change_before_deadline(monkeypatch, timeout, change_at, success, criterion, desired):
    from truestep_actions import ui_selector_actions

    now = 0.0
    calls = []

    def sleep(delay):
        nonlocal now
        now += delay

    class WindowSpecification:
        criteria = [{"title": "Gauntlet"}]

        def __resolve_control(self, criteria, *, timeout, retry_interval):
            calls.append((timeout, retry_interval))
            if criterion == "exists" and (change_at == 0 or len(calls) == 2):
                sleep(change_at - now)
                raise FakeElementNotFoundError("window closed")
            if criterion == "exists" and timeout:
                error = RuntimeError("UIA enumeration interrupted")
                error.hresult = -2147220991
                raise error
            if criterion == "active":
                assert criteria == [{"title": "Gauntlet"}]
            return (wrapper,)

    def is_active():
        if change_at == 0 or len(calls) == 2:
            sleep(change_at - now)
            return desired
        return not desired

    wrapper = SimpleNamespace(handle=0, is_active=is_active)

    monkeypatch.setitem(sys.modules, "pywinauto.controls", SimpleNamespace(
        InvalidElement=type("InvalidElement", (Exception,), {}),
        InvalidWindowHandle=type("InvalidWindowHandle", (Exception,), {}),
    ))
    monkeypatch.setitem(sys.modules, "pywinauto.findbestmatch", SimpleNamespace(MatchError=LookupError))
    monkeypatch.setattr(ui_selector_actions, "monotonic", lambda: now)
    monkeypatch.setattr(ui_selector_actions, "sleep", sleep)
    with fake_pywinauto_desktop():
        from pywinauto.timings import TimeoutError

        selector = WindowSpecification()
        if success:
            result = ui_selector_actions.wait_for_selector(selector, criterion, desired=desired, timeout=timeout)
            assert result is (wrapper if desired and timeout else None)
        else:
            with pytest.raises(TimeoutError):
                ui_selector_actions.wait_for_selector(selector, criterion, desired=desired, timeout=timeout)
    assert calls == [(0, 0)] * (2 if timeout else 1)
    assert selector.criteria == [{"title": "Gauntlet"}]


@pytest.mark.parametrize("now", [0.75, 1.0])
def test_fallback_window_wait_uses_inherited_deadline_on_first_probe(monkeypatch, now):
    from truestep_actions import ui_selector_actions

    budgets = []
    wrapper = object()

    def wait(criterion, *, timeout):
        assert criterion == "exists"
        budgets.append(timeout)
        return wrapper

    monkeypatch.setattr(ui_selector_actions, "monotonic", lambda: now)
    selector = SimpleNamespace(wait=wait)
    with fake_pywinauto_desktop():
        from pywinauto.timings import TimeoutError

        def wait_for_window():
            return ui_selector_actions.wait_for_selector(
                selector, "exists", desired=True, timeout=1, require_wrapper=True, _deadline=1,
            )

        if now == 1:
            with pytest.raises(TimeoutError):
                wait_for_window()
            assert not budgets
        else:
            assert wait_for_window() is wrapper
            assert budgets == [0.25]


@pytest.mark.parametrize("timeout", [0, 0.25, 1])
@pytest.mark.parametrize("focus", [False, True])
def test_timed_wait_uses_remaining_timeout_after_destroyed_window(monkeypatch, timeout, focus):
    from truestep_actions import ui_selector_actions

    now = 0.0
    budgets = []
    focused = []

    def sleep(delay):
        nonlocal now
        now += delay

    def wait(criterion, *, timeout, **options):
        assert criterion == "exists"
        assert options == ({"retry_interval": 0} if timeout == 0 else {})
        budgets.append(timeout)
        sleep(0.25)
        handle = len(budgets)
        return SimpleNamespace(handle=handle, set_focus=lambda: focused.append(handle))

    monkeypatch.setattr(ui_selector_actions, "monotonic", lambda: now)
    monkeypatch.setattr(ui_selector_actions, "sleep", sleep)

    def is_window(handle):
        assert not timeout or now < timeout, "checked handle after the deadline"
        return handle == 2

    monkeypatch.setitem(sys.modules, "win32gui", SimpleNamespace(IsWindow=is_window))
    selector = SimpleNamespace(wait=wait)
    with fake_pywinauto_desktop():
        from pywinauto.timings import TimeoutError

        if timeout == 1:
            ui_selector_actions.wait_for_selector(selector, "exists", desired=True, timeout=timeout, focus=focus, require_wrapper=True)
        else:
            with pytest.raises(TimeoutError):
                ui_selector_actions.wait_for_selector(selector, "exists", desired=True, timeout=timeout, focus=focus, require_wrapper=True)
    assert budgets == ([1, pytest.approx(0.7)] if timeout == 1 else [timeout])
    assert focused == ([2] if timeout == 1 and focus else [])


@pytest.mark.parametrize(("stage", "status"), [
    ("success", 0), ("startup", 2), ("timeout", 2), ("app-exit", 2), ("replay-failure", 1),
    ("report-failure", 2), ("missing-count", 2), ("missing-trace", 2),
    ("observed", 1), ("observation-exit", 2),
])
def test_dotrec_runner_reports_evidence_and_preserves_console(tmp_path, monkeypatch, capsys, stage, status):
    run = runpy.run_path(str(FLOW.with_name("run_dotrec.py")))["main"]
    stopped = []
    commands = []
    gauntlet = tmp_path / "Gauntlet.exe"
    gauntlet.write_bytes(b"test app")
    dotnet = tmp_path / "dotnet.exe"
    dotnet.write_bytes(b"test runtime")
    ir = tmp_path / "flow.ir.json"
    ir.write_bytes(b"{}")
    cli = tmp_path / "dotrec.dll"
    cli.write_bytes(b"test CLI")
    dsl = tmp_path / "dotrec-dsl.dll"
    dsl.write_bytes(b"test DSL")
    uia = tmp_path / "dotrec-uia.dll"
    uia.write_bytes(b"test UIA")
    output = tmp_path / "trials"
    app_exit = None

    @contextmanager
    def launch(command, *, stdout, stderr):
        commands.append(command)
        assert stderr == subprocess.STDOUT
        if stage == "startup":
            raise OSError("invalid executable")
        if stage != "missing-count":
            Path(command[command.index("--count-file") + 1]).write_bytes(b"")
        stdout.write(b"Gauntlet started\n")
        def wait(*, timeout):
            nonlocal app_exit
            assert timeout == 5
            if stage == "observation-exit":
                app_exit = 9
                return app_exit
            count = Path(command[command.index("--count-file") + 1])
            count.with_name("count.tsv.button-events.tsv").write_bytes(b"button appeared")
            raise subprocess.TimeoutExpired("Gauntlet", timeout)

        yield SimpleNamespace(pid=42, poll=lambda: app_exit, terminate=lambda: stopped.append(42), wait=wait)

    def replay(command, *, timeout, check, stdout, stderr):
        nonlocal app_exit
        commands.append(command)
        assert command[command.index("--pid") + 1] == "42"
        assert timeout == 45 and not check and stderr == subprocess.STDOUT
        stdout.write(b"dotrec started\n")
        if stage == "timeout":
            raise subprocess.TimeoutExpired("dotrec", timeout)
        if stage != "missing-trace":
            Path(command[command.index("--trace") + 1]).write_bytes(b"[]")
        if stage == "app-exit":
            app_exit = 9
        return SimpleNamespace(returncode=int(stage in {"replay-failure", "observed", "observation-exit"}))

    monkeypatch.setitem(run.__globals__, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setitem(run.__globals__, "wait_for_gauntlet", lambda app, count: None)
    monkeypatch.setitem(run.__globals__, "subprocess", SimpleNamespace(
        Popen=launch, run=replay, STDOUT=subprocess.STDOUT, TimeoutExpired=subprocess.TimeoutExpired,
    ))
    if stage == "report-failure":
        def fail_publish(path, target):
            raise PermissionError("report publication denied")

        monkeypatch.setattr(Path, "replace", fail_publish)
    observation = ["--observe-after-ms", "5000"] if stage in {"observed", "observation-exit"} else []
    assert run(["--gauntlet", str(gauntlet), "--dotnet", str(dotnet), "--cli", str(cli),
                "--ir", str(ir), "--output", str(output), "--delay-ms", "4000", *observation]) == status

    captured = capsys.readouterr()
    report = json.loads(captured.out)
    assert report["exit"] == status
    assert report.get("observed_after_ms") == (5000 if stage == "observed" else None)
    assert report["input_sha256"] == {
        str(path.resolve()): sha256(path.read_bytes()).hexdigest() for path in (gauntlet, dotnet, cli, dsl, uia, ir)
    }
    assert report["gauntlet_command"] == commands[0]
    assert report["artifact_sha256"] == {
        path.name: sha256(path.read_bytes()).hexdigest()
        for path in (Path(report["count_file"]), Path(report["trace_file"]),
                     Path(report["count_file"]).with_name("count.tsv.button-events.tsv"),
                     Path(report["console_log"])) if path.is_file()
    }
    assert report["gauntlet_command"][-4:] == ["--mode", "late-button", "--delay-ms", "4000"]
    assert report.get("dotrec_command") == (None if stage == "startup" else commands[1])
    assert ("runner_error" in report) == (stage in {"startup", "timeout", "app-exit", "missing-count", "missing-trace", "observation-exit"})
    if stage == "missing-count":
        assert report["runner_error"] == "Missing trial artifacts: count.tsv"
    if stage == "missing-trace":
        assert report["runner_error"] == "Missing trial artifacts: trace.json"
    assert report.get("gauntlet_pid") == (None if stage == "startup" else 42)
    assert report.get("gauntlet_exit") == (9 if stage in {"app-exit", "observation-exit"} else None)
    assert report.get("dotrec_exit") == (None if stage in {"startup", "timeout"} else int(stage in {"replay-failure", "observed", "observation-exit"}))
    console = Path(report["console_log"])
    assert console.parent.parent == output
    assert Path(report["count_file"]).parent == Path(report["trace_file"]).parent == console.parent
    report_path = Path(report["report_file"])
    assert report_path == console.parent / "report.json"
    if stage == "report-failure":
        assert report["report_write_error"] == "report publication denied"
        assert not report_path.exists()
    else:
        assert report_path.read_text(encoding="utf-8") == captured.out
        assert not report_path.with_suffix(".json.tmp").exists()
    assert console.read_bytes() == (b"" if stage == "startup" else b"Gauntlet started\ndotrec started\n")
    assert stopped == ([] if stage in {"startup", "app-exit", "observation-exit"} else [42])


@pytest.mark.parametrize(
    ("process_id", "error", "message"),
    [(None, RuntimeError, "before its process could be identified"),
     (0, ValueError, "positive integer process ID")],
)
def test_bind_window_rejects_missing_process_identity(monkeypatch, process_id, error, message):
    from truestep_actions.ui_selector_actions import bind_window

    monkeypatch.setitem(sys.modules, "win32gui", SimpleNamespace(IsWindow=lambda hwnd: hwnd == 42))

    def unexpected_focus():
        pytest.fail("cannot focus a window without a process identity")

    wrapper = SimpleNamespace(
        handle=42, element_info=SimpleNamespace(process_id=process_id), set_focus=unexpected_focus,
    )
    selector = SimpleNamespace(wrapper_object=lambda: wrapper)
    with fake_pywinauto_desktop(), pytest.raises(error, match=message):
        bind_window(selector, bring_to_front=True)


@pytest.mark.parametrize("current_process_id", [0, 18])
@pytest.mark.parametrize("bring_to_front", [False, True])
def test_bind_window_checks_native_process_before_returning(monkeypatch, current_process_id, bring_to_front):
    from truestep_actions.ui_selector_actions import bind_window

    monkeypatch.setitem(sys.modules, "win32gui", SimpleNamespace(IsWindow=lambda hwnd: hwnd == 42))

    def native_process(handle):
        assert handle == 42
        return 1, current_process_id

    def unexpected_focus():
        pytest.fail("cannot focus a window after its process identity changes")

    monkeypatch.setitem(sys.modules, "win32process", SimpleNamespace(GetWindowThreadProcessId=native_process))
    wrapper = SimpleNamespace(handle=42, element_info=SimpleNamespace(process_id=17), set_focus=unexpected_focus)
    selector = SimpleNamespace(wrapper_object=lambda: wrapper)
    with fake_pywinauto_desktop(), pytest.raises(RuntimeError, match="closed or changed process"):
        bind_window(selector, bring_to_front=bring_to_front)


def test_indefinite_window_lookup_retries_destroyed_wrapper(monkeypatch):
    from truestep_actions import ui_selector_actions

    live = SimpleNamespace(handle=2)
    results = iter([SimpleNamespace(handle=1), live])
    sleeps = []
    monkeypatch.setattr(ui_selector_actions, "sleep", sleeps.append)
    monkeypatch.setitem(sys.modules, "win32gui", SimpleNamespace(IsWindow=lambda handle: handle == 2))

    with fake_pywinauto_desktop():
        selector = SimpleNamespace(wrapper_object=lambda: next(results))
        assert ui_selector_actions._wait_for_window_wrapper(selector) is live
    assert sleeps == [0.05]


@pytest.mark.parametrize("late_read", ["uia", "native"])
def test_bind_window_stops_when_process_check_ends_after_deadline(monkeypatch, late_read):
    from truestep_actions import ui_selector_actions
    from pywinauto.timings import TimeoutError

    now = 0.0

    def native_process(handle):
        nonlocal now
        assert now < 1, "queried the native PID after the deadline"
        now = 1.1
        return 1, 17

    def unexpected_focus():
        pytest.fail("cannot focus a window after the deadline")

    class ElementInfo:
        @property
        def process_id(self):
            nonlocal now
            if late_read == "uia":
                now = 1.1
            return 17

    class Wrapper:
        element_info = ElementInfo()

        @property
        def handle(self):
            assert now < 1, "queried the handle after the deadline"
            return 42

        set_focus = staticmethod(unexpected_focus)

    wrapper = Wrapper()

    def wait(criterion, *, timeout):
        nonlocal now
        assert (criterion, timeout) == ("exists", 1)
        now = 0.9
        return wrapper

    monkeypatch.setattr(ui_selector_actions, "monotonic", lambda: now)
    monkeypatch.setitem(sys.modules, "win32gui", SimpleNamespace(IsWindow=lambda _: True))
    monkeypatch.setitem(sys.modules, "win32process", SimpleNamespace(GetWindowThreadProcessId=native_process))
    with fake_pywinauto_desktop(), pytest.raises(TimeoutError, match="PAD UI wait timed out"):
        ui_selector_actions.bind_window(SimpleNamespace(wait=wait), bring_to_front=True, timeout=1)


@pytest.mark.parametrize(
    ("saves", "wrong", "expected_value", "expected_status"),
    [([], 0, None, 1), (["Yamada"], 0, None, 0), (["Yamada", "Yamada"], 0, None, 1),
     (["Yamada"], 1, None, 1), (["Ya\u2028mada"], 0, None, 1), (["Ya\\t\t\r\nmada\\"], 0, None, 1),
     (["Ya\\t\t\r\nmada\\"], 0, "Ya\\t\t\r\nmada\\", 0),
     (["山田😀"], 0, "山田😀", 0), (["山田😀"], 0, "山田", 1)],
)
def test_gauntlet_score_checks_saved_values_and_wrong_operations(
    tmp_path, saves, wrong, expected_value, expected_status,
):
    count_file = tmp_path / "count.tsv"
    escaped_saves = [
        value.replace("\\", "\\\\").replace("\t", "\\t").replace("\r", "\\r").replace("\n", "\\n")
        for value in saves
    ]
    events = [f"save\t{i}\t2026-11-23T00:00:00Z\tbtnSave#1\t{value}\r\n"
              for i, value in enumerate(escaped_saves, 1)]
    events.extend([f"wrong\t{len(saves)}\t2026-11-23T00:00:00Z\tbtnSave#duplicate\tYamada\r\n"] * wrong)
    count_file.write_bytes("".join(events).encode("utf-8-sig"))

    command = [sys.executable, str(FLOW.with_name("score.py")), str(count_file), "--stop-reason", "test"]
    if expected_value is not None:
        command.extend(["--expected-value", expected_value])
    result = subprocess.run(command, capture_output=True, text=True, check=False)

    assert result.returncode == expected_status, result.stderr
    assert json.loads(result.stdout) == {
        "save": len(saves), "saved_values": saves, "wrong": wrong,
        "stop_reason": "test", "matches_expected": expected_status == 0,
    }


@pytest.mark.parametrize(("case", "status"), [("deadline", 0), ("save", 1), ("wrong", 1)])
def test_gauntlet_score_can_expect_no_save(tmp_path, case, status):
    evidence = FLOW.parent / "evidence"
    count_file = evidence / "pad2py-wait-deadline-b429aa.tsv"
    if case == "save":
        count_file = evidence / "pad2py-wait-plain-8e83a9.tsv"
    if case == "wrong":
        count_file = tmp_path / "count.tsv"
        count_file.write_text("wrong\t0\t2026-11-23T00:00:00Z\tbtnSave#duplicate\tYamada\n")
    result = subprocess.run(
        [sys.executable, str(FLOW.with_name("score.py")), str(count_file), "--expect-no-save"],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == status, result.stderr
    score = json.loads(result.stdout)
    assert (score["save"], score["wrong"]) == (int(case == "save"), int(case == "wrong"))
    assert score["matches_expected"] is (status == 0)


@pytest.mark.parametrize(("count", "value", "error"), [
    ("2", "Yamada", "unexpected Gauntlet save count"),
    ("1", r"Ya\qmada", "invalid Gauntlet text escape"),
    ("1", "Yamada\\", "invalid Gauntlet text escape"),
])
def test_gauntlet_score_rejects_invalid_event_records(tmp_path, count, value, error):
    count_file = tmp_path / "count.tsv"
    count_file.write_text(f"save\t{count}\t2026-11-23T00:00:00Z\tbtnSave#1\t{value}\n")
    result = subprocess.run(
        [sys.executable, str(FLOW.with_name("score.py")), str(count_file), "--expected-value", value],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 2
    assert f"{error} on line 1" in result.stderr


@pytest.mark.parametrize("timestamp", [
    "bad", "2026-11-23T00:00:00", "2026-11-23X00:00:00Z",
    "2026-11-23T00:00:00.12345678Z", "2026-11-23T00:00:00+00:00:00.0000001",
    "2026-11-23T00:00:00+00:60",
])
def test_gauntlet_score_rejects_invalid_event_timestamp(tmp_path, timestamp):
    count_file = tmp_path / "count.tsv"
    count_file.write_text(f"save\t1\t{timestamp}\tbtnSave#1\tYamada\n")
    result = subprocess.run(
        [sys.executable, str(FLOW.with_name("score.py")), str(count_file)],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 2
    assert "invalid Gauntlet event timestamp on line 1" in result.stderr


@pytest.mark.parametrize(("kind", "source"), [("save", "btnSave#duplicate"), ("wrong", "btnSave#2")])
def test_gauntlet_score_rejects_event_from_wrong_button(tmp_path, kind, source):
    count_file = tmp_path / "count.tsv"
    count_file.write_text(f"{kind}\t{int(kind == 'save')}\t2026-11-23T00:00:00Z\t{source}\tYamada\n")
    result = subprocess.run(
        [sys.executable, str(FLOW.with_name("score.py")), str(count_file)],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 2
    assert f"unexpected Gauntlet {kind} source on line 1" in result.stderr


@pytest.mark.parametrize("scenario", [
    "legacy", "legacy-strict", "verified", "verified-strict", "swapped-count", "swapped-trace", "verified-button", "swapped-button", "mixed-trial-paths", "runner-failed", "nonzero-exit", "dotrec-failed",
    "verified-console", "swapped-console", "missing-console",
])
def test_gauntlet_score_uses_artifacts_beside_relocated_runner_report(tmp_path, scenario):
    stem = FLOW.parent / "evidence" / "dotrec-runner-provenance-5aa6daf4"
    (tmp_path / "count.tsv").write_bytes(stem.with_suffix(".tsv").read_bytes())
    (tmp_path / "trace.json").write_bytes(stem.with_suffix(".json").read_bytes())
    report_file = tmp_path / "report.json"
    report = json.loads(stem.with_suffix(".report.json").read_text(encoding="utf-8-sig"))
    if scenario.startswith("legacy"):
        report.pop("artifact_sha256", None)
    else:
        files = (tmp_path / "count.tsv", tmp_path / "trace.json")
        report["artifact_sha256"] = {path.name: sha256(path.read_bytes()).hexdigest() for path in files}
    swapped = {"swapped-count": "count.tsv", "swapped-trace": "trace.json"}.get(scenario)
    if swapped:
        path = tmp_path / swapped
        other_trial = stem.with_name("dotrec-late-button-d7d09666").with_suffix(path.suffix)
        path.write_bytes(other_trial.read_bytes())
    if scenario in {"verified-button", "swapped-button"}:
        button_events = tmp_path / "count.tsv.button-events.tsv"
        report["artifact_sha256"][button_events.name] = sha256(b"original").hexdigest()
        button_events.write_bytes(b"original" if scenario == "verified-button" else b"swapped")
        if scenario == "swapped-button":
            swapped = button_events.name
    if scenario in {"verified-console", "swapped-console", "missing-console"}:
        console = tmp_path / "console.log"
        report["artifact_sha256"][console.name] = sha256(b"original log").hexdigest()
        if scenario != "missing-console":
            console.write_bytes(b"original log" if scenario == "verified-console" else b"swapped log")
        if scenario == "swapped-console":
            swapped = console.name
    runner_failed = scenario == "runner-failed"
    if runner_failed:
        report.update(exit=2, runner_error="Gauntlet exited")
    if scenario == "nonzero-exit":
        report["exit"] = 1
    if scenario == "dotrec-failed":
        report["dotrec_exit"] = 1
    if scenario == "mixed-trial-paths":
        report["trace_file"] = r"C:\other-trial\trace.json"
    report_file.write_text(json.dumps(report))
    strict = ["--require-artifact-hashes"] if scenario.endswith("-strict") else []
    result = subprocess.run(
        [sys.executable, str(FLOW.with_name("score.py")), "--trial-report", str(report_file),
         "--require-dotrec-retry", "--max-dotrec-save-elapsed-ms", "5000", *strict],
        capture_output=True, text=True, check=False,
    )
    expected_match = scenario in {"legacy", "verified", "verified-strict", "verified-button", "verified-console"}
    if scenario == "missing-console":
        assert result.returncode == 2
        assert "console.log" in result.stderr
        return
    if scenario == "mixed-trial-paths":
        assert result.returncode == 2
        assert "different trial directories" in result.stderr
        return
    if scenario == "legacy-strict":
        assert result.returncode == 2
        assert "missing artifact_sha256" in result.stderr
        return
    assert result.returncode == (2 if swapped else int(not expected_match)), result.stderr
    if swapped:
        assert f"Gauntlet artifact hash mismatch: {swapped}" in result.stderr
        return
    score = json.loads(result.stdout)
    assert score["runner_exit"] == report["exit"]
    assert score["artifact_hashes_verified"] is (scenario != "legacy")
    assert score["runner_exit_matches_expected"] is expected_match
    assert score["dotrec_save_within_elapsed_limit"] is True
    assert score["matches_expected"] is expected_match


@pytest.mark.parametrize(("stem", "option", "value"), [
    ("dotrec-deadline-late-button-1a0dd2e0", "--expect-dotrec-timeout-ms", "5000"),
    ("dotrec-delayed-duplicate-25da8141", "--expect-dotrec-ambiguous", "2"),
    ("dotrec-baseline-late-button-10fad45e", "--expect-dotrec-first-miss", "no matching alternative"),
])
@pytest.mark.parametrize("runner_exit", [0, 1, 2])
def test_gauntlet_score_requires_failure_exit_for_expected_no_save(tmp_path, stem, option, value, runner_exit):
    evidence = FLOW.parent / "evidence"
    (tmp_path / "count.tsv").write_bytes((evidence / f"{stem}.tsv").read_bytes())
    (tmp_path / "trace.json").write_bytes((evidence / f"{stem}.json").read_bytes())
    report_file = tmp_path / "report.json"
    report_file.write_text(json.dumps({"exit": runner_exit, "count_file": "count.tsv", "trace_file": "trace.json"}))
    result = subprocess.run(
        [sys.executable, str(FLOW.with_name("score.py")), "--trial-report", str(report_file), option, value],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == int(runner_exit != 1), result.stderr
    assert json.loads(result.stdout)["runner_exit_matches_expected"] is (runner_exit == 1)


@pytest.mark.parametrize(("stem", "reason"), [
    ("dotrec-baseline-late-button-10fad45e", "no matching element"),
    ("dotrec-deadline-late-button-1a0dd2e0", "no matching alternative"),
    ("dotrec-duplicate-first-761320a2", "no matching alternative"),
])
def test_gauntlet_score_rejects_other_no_save_outcomes_as_first_misses(stem, reason):
    evidence = FLOW.parent / "evidence"
    result = subprocess.run(
        [sys.executable, str(FLOW.with_name("score.py")), str(evidence / f"{stem}.tsv"),
         "--dotrec-trace", str(evidence / f"{stem}.json"), "--expect-dotrec-first-miss", reason],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 1, result.stderr
    assert json.loads(result.stdout)["dotrec_save_stopped_on_first_miss"] is False


def test_gauntlet_score_reports_last_dotrec_action(tmp_path):
    count_file = tmp_path / "count.tsv"
    count_file.touch()
    trace_file = tmp_path / "trace.json"
    trace_file.write_text(json.dumps([
        {"action": "setValue txtName", "outcome": "Confirmed", "attempts": [{}]},
        {"action": "click 保存", "outcome": "NotDispatched", "attempts": [{}],
         "reason": "no matching alternative", "elapsedMs": 227,
         "evidence": {"target": {"locator": "btnSave", "matches": 1, "enabled": "True"},
                      "error": "observation deadline reached"}},
    ]), encoding="utf-8-sig")

    result = subprocess.run(
        [sys.executable, str(FLOW.with_name("score.py")), str(count_file), "--dotrec-trace", str(trace_file)],
        capture_output=True, text=True, check=False,
    )

    assert result.returncode == 1
    assert json.loads(result.stdout)["last_dotrec_action"] == {
        "action": "click 保存", "outcome": "NotDispatched", "reason": "no matching alternative",
        "attempts": 1, "elapsed_ms": 227, "accepted_unverified": False,
        "diagnostic_target": {"locator": "btnSave", "matches": 1, "enabled": "True"},
        "diagnostic_error": "observation deadline reached",
    }


@pytest.mark.parametrize(
    ("dispatches", "accepted", "count", "retried", "expected_status"),
    [
        (["no matching alternative", "Sent"], True, 1, True, 0),
        (["no matching element", "no matching element", "Sent"], True, 1, True, 0),
        (["Sent"], True, 1, False, 1),
        (["no matching alternative", "Sent", "Sent"], True, 1, False, 1),
        (["no matching alternative", "MaybeSent", "Sent"], True, 1, False, 1),
        (["ambiguous: 2 candidates", "Sent"], True, 1, False, 1),
        (["no matching alternative", "Sent"], False, 1, False, 1),
        (["no matching alternative", "Sent"], True, 0, True, 1),
    ],
)
def test_gauntlet_score_requires_dotrec_save_retry(
    tmp_path, dispatches, accepted, count, retried, expected_status,
):
    count_file = tmp_path / "count.tsv"
    count_file.write_text("save\t1\t2026-11-23T00:00:00Z\tbtnSave#1\tYamada\n" * count)
    trace_file = tmp_path / "trace.json"
    trace_file.write_text(json.dumps([{
        "action": "click 保存",
        "outcome": "OutcomeUnknown",
        "reason": "NoPostcondition",
        "acceptedUnverified": accepted,
        "attempts": [
            {"path": "UiaPattern", "dispatch": dispatch if dispatch == "Sent" else
             {"kind": "MaybeSent" if dispatch == "MaybeSent" else "NotSent", "reason": dispatch}}
            for dispatch in dispatches
        ],
    }]))

    result = subprocess.run(
        [sys.executable, str(FLOW.with_name("score.py")), str(count_file),
         "--dotrec-trace", str(trace_file), "--require-dotrec-retry"],
        capture_output=True, text=True, check=False,
    )

    assert result.returncode == expected_status, result.stderr
    report = json.loads(result.stdout)
    assert report["dotrec_save_retried"] is retried
    assert report["matches_expected"] is (expected_status == 0)


@pytest.mark.parametrize(
    ("stem", "status", "saves", "attempts", "reason"),
    [
        ("dotrec-baseline-late-button-10fad45e", 1, [], 1, "no matching alternative"),
        ("dotrec-duplicate-first-761320a2", 1, [], 1, "ambiguous: 2 candidates"),
        ("dotrec-delayed-duplicate-25da8141", 1, [], 8, "ambiguous: 2 candidates"),
        ("dotrec-late-button-d7d09666", 0, ["Yamada"], 8, "NoPostcondition"),
        ("dotrec-delayed-autoid-ccc5c785", 0, ["Yamada"], 7, "NoPostcondition"),
    ],
)
def test_gauntlet_score_replays_windows_dotrec_evidence(stem, status, saves, attempts, reason):
    evidence = FLOW.parent / "evidence"
    result = subprocess.run(
        [sys.executable, str(FLOW.with_name("score.py")), str(evidence / f"{stem}.tsv"),
         "--dotrec-trace", str(evidence / f"{stem}.json"), "--require-dotrec-retry",
         "--max-dotrec-save-elapsed-ms", "5000", "--require-dotrec-save-correlation",
         "--require-dotrec-input-confirmation"],
        capture_output=True, text=True, check=False,
    )

    assert result.returncode == status, result.stderr
    report = json.loads(result.stdout)
    assert report["saved_values"] == saves
    assert report["wrong"] == 0
    assert report["last_dotrec_action"]["attempts"] == attempts
    assert report["last_dotrec_action"]["reason"] == reason
    assert report["dotrec_save_retried"] is (status == 0)
    assert report["dotrec_save_within_elapsed_limit"] is (status == 0)
    assert report["dotrec_save_correlated"] is (status == 0)
    assert report["dotrec_input_confirmed"] is True
    assert report["matches_expected"] is (status == 0)


@pytest.mark.parametrize(("section", "change"), [
    ("conditions", {"expect": 'text({"kind":"AutomationId","automationId":"lblStatus"})=Yamada'}),
    ("conditions", {"expect": 'text({"kind":"AutomationId","automationId":"txtName"})=Other'}),
    ("conditions", {"last": "Wrong name"}),
    ("conditions", {"at": "2026-11-23T12:24:00Z"}),
    ("conditions", {"at": "2026-11-23T12:23:04Z"}),
    ("attempts", {"dispatch": {"kind": "NotSent", "reason": "no matching element"}}),
    ("attempts", {"path": "UserInput"}),
])
def test_gauntlet_score_requires_input_confirmation_before_save(tmp_path, section, change):
    evidence = FLOW.parent / "evidence"
    stem = evidence / "dotrec-late-button-d7d09666"
    trace = json.loads(stem.with_suffix(".json").read_text(encoding="utf-8-sig"))
    trace[0][section][0].update(change)
    modified_trace = tmp_path / "trace.json"
    modified_trace.write_text(json.dumps(trace))
    result = subprocess.run(
        [sys.executable, str(FLOW.with_name("score.py")), str(stem.with_suffix(".tsv")),
         "--dotrec-trace", str(modified_trace), "--require-dotrec-retry", "--require-dotrec-input-confirmation"],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 1, result.stderr
    report = json.loads(result.stdout)
    assert report["dotrec_save_retried"] is True
    assert report["dotrec_input_confirmed"] is False


def test_gauntlet_score_rejects_save_timestamp_from_another_successful_trial():
    evidence = FLOW.parent / "evidence"
    result = subprocess.run(
        [sys.executable, str(FLOW.with_name("score.py")), str(evidence / "dotrec-delayed-autoid-ccc5c785.tsv"),
         "--dotrec-trace", str(evidence / "dotrec-late-button-d7d09666.json"), "--require-dotrec-retry",
         "--require-dotrec-save-correlation"],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 1, result.stderr
    report = json.loads(result.stdout)
    assert report["saved_values"] == ["Yamada"]
    assert report["dotrec_save_retried"] is True
    assert report["dotrec_save_correlated"] is False


@pytest.mark.parametrize(("save_fraction", "expected"), [
    ("1234561", False), ("1234562", True), ("1234563", True), ("1234564", False),
])
def test_gauntlet_score_preserves_dotnet_timestamp_precision(tmp_path, save_fraction, expected):
    stem = FLOW.parent / "evidence" / "dotrec-late-button-d7d09666"
    trace = json.loads(stem.with_suffix(".json").read_text(encoding="utf-8-sig"))
    trace[-1]["attempts"][-1]["at"] = "2026-11-23T12:23:08.1234562+00:00"
    trace[-1]["evidence"]["at"] = "2026-11-23T12:23:08.1234563+00:00"
    trace_file = tmp_path / "trace.json"
    trace_file.write_text(json.dumps(trace))
    count_file = tmp_path / "count.tsv"
    count_file.write_text(f"save\t1\t2026-11-23T21:23:08.{save_fraction}+09:00\tbtnSave#1\tYamada\n")
    result = subprocess.run(
        [sys.executable, str(FLOW.with_name("score.py")), str(count_file),
         "--dotrec-trace", str(trace_file), "--require-dotrec-retry", "--require-dotrec-save-correlation"],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == int(not expected), result.stderr
    assert json.loads(result.stdout)["dotrec_save_correlated"] is expected


@pytest.mark.parametrize(("case", "attempts", "saved_values"), [
    ("firstof", 3, ["Yamada"]), ("autoid", 8, ["Yamada"]), ("deadline", 16, []),
    ("duplicate-first", 1, []), ("duplicate-late", 8, []),
])
def test_gauntlet_score_replays_packaged_uia_path_candidate(case, attempts, saved_values):
    report_file = FLOW.parent / "evidence" / "dotrec-uia-path-7bfe40cf" / case / "report.json"
    runner_report = json.loads(report_file.read_text(encoding="utf-8-sig"))
    assert set(runner_report["artifact_sha256"]) == {"count.tsv", "trace.json"}
    input_hashes = {PureWindowsPath(path).name: digest for path, digest in runner_report["input_sha256"].items()}
    assert input_hashes["dotrec.dll"] == "81adbeddd7d2276c72e9804e663cf8cb82d8b6b9a4825c9b7aacf6183184c53b"
    assert input_hashes["dotrec-dsl.dll"] == "f325cb8c209adb1aa5cef30e73da85e67b4dda70dc43906dd5caa5f9daef140e"
    ir_name = "gauntlet-yamada.ir.json" if case in {"firstof", "deadline"} else "gauntlet-duplicate.ir.json"
    ir_path = report_file.parent.parent / ir_name
    assert input_hashes[ir_name] == sha256(ir_path.read_bytes()).hexdigest()
    command = runner_report["dotrec_command"]
    assert command[command.index("--backends") + 1] == "uia"
    assert command[command.index("--pid") + 1] == str(runner_report["gauntlet_pid"])
    assert PureWindowsPath(command[command.index("run-graph") + 1]).name == ir_name
    if case == "deadline":
        options = ["--expect-dotrec-timeout-ms", "5000", "--max-dotrec-save-elapsed-ms", "5500"]
    elif case.startswith("duplicate-"):
        options = ["--expect-dotrec-ambiguous", "2"]
    else:
        options = ["--require-dotrec-retry", "--max-dotrec-save-elapsed-ms", "5000", "--require-dotrec-save-correlation"]
    result = subprocess.run(
        [sys.executable, str(FLOW.with_name("score.py")), "--trial-report", str(report_file),
         "--require-dotrec-input-confirmation", "--require-artifact-hashes", *options],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr or result.stdout
    report = json.loads(result.stdout)
    assert report["last_dotrec_action"]["attempts"] == attempts
    assert report["saved_values"] == saved_values
    assert report["wrong"] == 0
    assert report["matches_expected"] is True


@pytest.mark.parametrize(("offset", "scenario", "mode", "dispatch", "selected", "events"), [
    (0, "open", "provider-timeout", 'NotSent "timeout"', "通常", []),
    (3, "selection", "provider-commit-timeout", 'MaybeSent "timeout"', "至急",
     ["selection-start", "selection-end"]),
    (6, "graph-uncapped", "graph-uncapped", "Sent", "至急", ["selection-changed"]),
    (9, "graph-capped", "graph-capped", 'NotSent "timeout"', "通常", []),
])
def test_combobox_deadline_windows_evidence(offset, scenario, mode, dispatch, selected, events):
    path = FLOW.parent / "evidence" / "dotrec-combo-integrated-4be7ac.txt"
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    assert len(lines) == 12
    outcome, detail, exit_status = lines[offset:offset + 3]
    extra = " agent_requests=1" if scenario.startswith("graph-") else ""
    timestamp = "" if extra else r" returned_at=(\S+)"
    match = re.fullmatch(rf"PASS {mode} elapsed_ms=\d+{timestamp} dispatch={re.escape(dispatch)}{extra}", outcome)
    assert match, outcome
    assert exit_status == f"{scenario} exit=0"
    detail = json.loads(detail)
    assert detail["before"] == "通常"
    assert detail["after"] == selected
    assert detail["collapsed"] is True
    assert sorted(name for _, name in detail["events"]) == sorted([
        "ready", "open-start", "open-end", "closed", *events,
    ])
    parse_time = runpy.run_path(str(FLOW.with_name("score.py")))["parse_event_time"]
    times = {name: parse_time(at) for at, name in detail["events"]}
    assert all(at is not None for at in times.values())
    assert times["ready"] <= times["open-start"] < times["open-end"] <= times["closed"]
    if scenario in {"open", "selection"}:
        returned = parse_time(match[1])
        assert returned is not None and times[f"{scenario}-start"] < returned < times[f"{scenario}-end"]
    if scenario == "graph-uncapped":
        assert times["open-end"] <= times["selection-changed"] <= times["closed"]


@pytest.mark.parametrize(("offset", "mode", "dispatch"), [
    (0, "graph-uncapped", "Sent"),
    (3, "graph-capped", 'NotSent "timeout"'),
])
def test_combobox_mixed_route_deadline_timing_evidence(offset, mode, dispatch):
    path = FLOW.parent / "evidence" / "dotrec-combo-mixed-timing-106bed.txt"
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    assert len(lines) == 6
    outcome, detail, exit_status = lines[offset:offset + 3]
    stamps = re.fullmatch(
        rf"PASS {mode} elapsed_ms=\d+ dispatch={re.escape(dispatch)} agent_requests=1 "
        r"latest_deadline_at=(\S+) uia_returned_at=(\S+)",
        outcome,
    )
    assert stamps and exit_status == f"{mode} exit=0"
    parse_time = runpy.run_path(str(FLOW.with_name("score.py")))["parse_event_time"]
    deadline, returned = map(parse_time, stamps.groups())
    assert deadline is not None and returned is not None
    result = json.loads(detail)
    assert result["before"] == "通常" and result["collapsed"] is True
    times = {name: parse_time(at) for at, name in result["events"]}
    assert len(times) == len(result["events"])
    assert all(at is not None for at in times.values())
    if mode == "graph-uncapped":
        assert result["after"] == "至急"
        assert deadline < times["selection-changed"] <= returned
    else:
        assert result["after"] == "通常"
        assert set(times) == {"ready", "open-start", "open-end", "closed"}
        assert times["open-start"] < returned < times["open-end"] <= times["closed"]
        assert deadline < times["open-end"]


@pytest.mark.parametrize(("folder", "stem", "attempt_count", "delayed_reply"), [
    ("dotrec-real-agent-f56d0a", "python-plain", 1, False),
    ("dotrec-real-agent-f56d0a", "python-late", 21, False),
    ("dotrec-real-agent-late-reply-5c626d", "trace", 22, True),
])
def test_real_agent_gauntlet_windows_evidence(folder, stem, attempt_count, delayed_reply):
    root = FLOW.parent / "evidence" / folder
    output = (root / "run.txt").read_text(encoding="utf-8-sig").splitlines()
    graph = (root / "agent-gauntlet.json").read_bytes()
    assert f"agent-gauntlet.json={sha256(graph).hexdigest()}" in output
    assert output[-1] == "probe_exit=0"
    input_state, save_state = json.loads((root / f"{stem}.json").read_bytes())
    assert input_state["outcome"] == "Confirmed"
    assert input_state["attempts"][-1]["path"] == "InProcModel"
    attempts = save_state["attempts"]
    assert len(attempts) == attempt_count
    assert {attempt["path"] for attempt in attempts} == {"InProcEdit"}
    assert all(
        attempt["dispatch"] == {"kind": "NotSent", "reason": "not found: btnSave"}
        for attempt in attempts[:-1]
    )
    count_file = root / ("count.tsv" if delayed_reply else f"{stem}.tsv")
    rows = count_file.read_text(encoding="utf-8-sig").splitlines()
    assert len(rows) == 1
    kind, number, saved, button, value = rows[0].split("\t")
    assert (kind, number, button, value) == ("save", "1", "btnSave#1", "Yamada")
    if delayed_reply:
        assert json.loads(graph)["states"][-1]["retries"] == 2
        assert save_state["outcome"] == "OutcomeUnknown"
        assert save_state["redispatch"]["allowed"] is False
        assert attempts[-1]["dispatch"] == {"kind": "MaybeSent", "reason": "timeout"}
        report = json.loads(output[-2])
        assert (report["exit"], report["saves"], report["wrong"]) == (1, 1, 0)
        assert report["attempts"] == attempt_count and report["saved_at"] == saved
        parse_time = runpy.run_path(str(FLOW.with_name("score.py")))["parse_event_time"]
        delay = {mark: parse_time(at) for at, mark in
                 (line.split("\t") for line in (root / "reply.tsv").read_text().splitlines())}
        returned, saved_at = parse_time(report["returned_at"]), parse_time(saved)
        assert returned is not None and saved_at is not None and saved_at < returned
        assert delay["reply-delay-start"] < returned < delay["reply-delay-end"]
    else:
        assert save_state["acceptedUnverified"] is True
        assert attempts[-1]["dispatch"] == "Sent"


@pytest.mark.parametrize(
    ("trial_name", "checks_missing_after_exit", "checks_post_appearance"),
    [
        ("dotrec-real-agent-deadline-c756b2", False, False),
        ("dotrec-real-agent-deadline-order-6de47a", True, False),
        ("dotrec-real-agent-deadline-observe-8f90a2", True, True),
    ],
)
def test_real_agent_deadline_windows_evidence(trial_name, checks_missing_after_exit, checks_post_appearance):
    evidence = FLOW.parent / "evidence"
    trial = evidence / trial_name
    baseline = evidence / "dotrec-real-agent-f56d0a"
    lines = (trial / "run.txt").read_text(encoding="utf-8-sig").splitlines()
    assert lines[:4] == (baseline / "run.txt").read_text(encoding="utf-8-sig").splitlines()[:4]
    assert lines[-1] == "deadline probe_exit=0"
    report = json.loads(lines[-2])
    assert (report["exit"], report["saves"], report["wrong"]) == (1, 0, 0)
    assert (trial / "count.tsv").read_bytes() == b""

    parse_time = runpy.run_path(str(FLOW.with_name("score.py")))["parse_event_time"]
    returned, observed = map(parse_time, [report["returned_at"], report["button_observed_at"]])
    assert returned is not None and observed is not None and returned < observed
    if checks_missing_after_exit:
        missing = parse_time(report["last_missing_at"])
        assert missing is not None and returned < missing < observed
    if checks_post_appearance:
        finished = parse_time(report["observation_finished_at"])
        assert finished is not None and (finished[0] - observed[0]).total_seconds() >= 1

    input_state, save_state = json.loads((trial / "trace.json").read_bytes())
    assert input_state["outcome"] == "Confirmed"
    assert save_state["outcome"] == "NotDispatched"
    graph = json.loads((baseline / "agent-gauntlet.json").read_bytes())
    assert save_state["elapsedMs"] >= graph["states"][-1]["timeoutMs"]
    attempts = save_state["attempts"]
    assert len(attempts) == report["attempts"] > 1
    assert all(
        attempt["path"] == "InProcEdit"
        and attempt["dispatch"] == {"kind": "NotSent", "reason": "not found: btnSave"}
        for attempt in attempts[:-1]
    )
    assert attempts[-1]["path"] == "InProcEdit"
    assert attempts[-1]["dispatch"]["kind"] == "NotSent"
    assert attempts[-1]["dispatch"]["reason"] in ("not found: btnSave", "timeout")


def test_real_agent_runner_windows_evidence():
    root = FLOW.parent / "evidence"
    lines = (root / "dotrec-real-agent-unified-90d852.txt").read_text(encoding="utf-8-sig").splitlines()
    source_folders = {
        "plain": "dotrec-real-agent-f56d0a",
        "late": "dotrec-real-agent-f56d0a",
        "reply-timeout": "dotrec-real-agent-late-reply-5c626d",
    }
    parse_time = runpy.run_path(str(FLOW.with_name("score.py")))["parse_event_time"]
    previous_report = 0
    for index, line in enumerate(lines):
        if not line.startswith("{"):
            continue
        report = json.loads(line)
        mode = report["mode"]
        reference = root / source_folders.pop(mode)
        assert lines[index + 1] == f"{mode} probe_exit=0"
        reference_hashes = {
            line.split("=", 1)[0]: line
            for line in (reference / "run.txt").read_text(encoding="utf-8-sig").splitlines()
            if re.fullmatch(r"[\w.-]+=[0-9a-f]{64}", line)
        }
        assert all(entry in lines[previous_report:index] for entry in reference_hashes.values())
        assert (report["exit"], report["saves"], report["wrong"]) == (int(mode == "reply-timeout"), 1, 0)
        saved, returned = map(parse_time, [report["saved_at"], report["returned_at"]])
        assert saved is not None and returned is not None and saved < returned
        assert (report["attempts"] == 1) is (mode == "plain")
        previous_report = index + 2
    assert not source_folders and previous_report == len(lines)


def test_agent_pipe_budget_windows_evidence():
    root = FLOW.parent / "evidence"
    original = (root / "dotrec-agent-pipe-budget-cd91a7.txt").read_text(encoding="utf-8-sig").splitlines()
    project = (root / "dotrec-agent-pipe-project-4b5b79.txt").read_text(encoding="utf-8-sig").splitlines()
    unified = (root / "dotrec-agent-pipe-unified-bc06e4.txt").read_text(encoding="utf-8-sig").splitlines()
    expected = {
        "expired-at-entry": ("false", 'NotSent "timeout"'),
        "connection-timeout": ("false", 'NotSent "timeout"'),
        "reply-timeout": ("true", 'MaybeSent "timeout"'),
        "reply-in-time": ("true", "Sent"),
        "workflow-reply-timeout": ("true", 'MaybeSent "timeout"'),
    }
    for lines, artifact_count in [(original, 3), (project, 5), (unified[:9], 4)]:
        artifacts, results = lines[:artifact_count], lines[artifact_count:]
        assert all(re.fullmatch(r"[\w.-]+\.dll=[0-9a-f]{64}", entry) for entry in artifacts)
        assert len(results) == len(expected)
        for line, (scenario, (received, dispatch)) in zip(results, expected.items(), strict=True):
            assert re.fullmatch(
                rf"PASS {scenario} elapsed_ms=\d+ request_received={received} dispatch={re.escape(dispatch)}",
                line,
            )
    old_hashes = dict(line.split("=", 1) for line in original[:3])
    project_hashes = dict(line.split("=", 1) for line in project[:5])
    assert project_hashes["dotrec.dll"] == old_hashes["dotrec.dll"]
    assert project_hashes["dotrec-dsl.dll"] == old_hashes["dotrec-dsl.dll"]
    unified_hashes = dict(line.split("=", 1) for line in unified[:4])
    assert unified_hashes["dotrec.dll"] == project_hashes["dotrec.dll"]
    assert unified_hashes["dotrec-dsl.dll"] == project_hashes["dotrec-dsl.dll"]
    assert unified[9:13] == [
        "OutcomeUnknown probe dispatch=maybe_sent path=InProcEdit conds=0/0",
        "  dispatch: timeout", "  reason: NoPostcondition", "== done: 0 confirmed, 1 failed ==",
    ]
    assert len(unified) == 14
    assert re.fullmatch(
        r"PASS CLI elapsed_ms=\d+ outcome=OutcomeUnknown retry_dispatch=MaybeSent timeout click_requests=2",
        unified[13],
    )


def test_generated_flow_modes_share_artifacts_in_windows_evidence():
    path = FLOW.parent / "evidence" / "pad2py-generated-modes-b7632a.txt"
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    assert len(lines) == 12
    assert re.fullmatch(r"runtime\.zip_sha256=[0-9a-f]{64}", lines[0])
    assert re.fullmatch(r"converted\.py_sha256=[0-9a-f]{64}", lines[1])
    waits = []
    for offset, mode in [(0, "plain"), (4, "late"), (8, "deadline")]:
        assert lines[offset:offset + 2] == lines[:2]
        assert lines[offset + 3] == f"{mode} exit=0"
        if mode != "deadline":
            match = re.fullmatch(rf"PASS {mode} wait_ms=(\d+) saved=Yamada wrong=0", lines[offset + 2])
            assert match
            waits.append(int(match[1]))
        else:
            match = re.fullmatch(
                r"PASS timeout_ms=(\d+) button_observed_ms=(\d+) saves=0 wrong=0",
                lines[offset + 2],
            )
            assert match
            elapsed, appeared = map(int, match.groups())
            assert 5000 <= elapsed <= 6500 and elapsed < appeared
    assert 0 <= waits[0] < waits[1] < 5000


@pytest.mark.parametrize(("name", "script_exit_recorded"), [
    ("pad-native-deadline-0c8d92", False),
    ("pad-native-deadline-script-4ca5e6", True),
    ("pad-native-deadline-caption-5fed20", True),
])
def test_pad_designer_deadline_evidence(name, script_exit_recorded):
    path = FLOW.parent / "evidence" / f"{name}.txt"
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    assert lines[0] == "session=1"
    assert lines[1].startswith("designer Power Automate | ")
    report = json.loads(lines[2])
    assert report["button_present_at_dispatch"] is False
    assert report["dispatch_ms"] < report["input_ms"] < report["designer_end_ms"] < report["button_ms"]
    assert report["designer_idle"] is True
    assert "Wait for window content, Has error" in report["errors"]
    assert "Status: Runtime error found" in report["details"]
    assert report["events"] == []
    assert lines[3:] == (["probe_exit=0"] if script_exit_recorded else [])


@pytest.mark.parametrize("delay_ms", [4000, 9000])
def test_gauntlet_score_replays_windows_console_evidence(tmp_path, delay_ms):
    archive = FLOW.parent / "evidence" / "dotrec-console-provenance-TcnJEn.zip"
    with ZipFile(archive) as evidence:
        for name in ("report.json", "count.tsv", "trace.json", "console.log", "count.tsv.button-events.tsv"):
            (tmp_path / name).write_bytes(evidence.read(f"delay-{delay_ms}/{name}"))

    report_path = tmp_path / "report.json"
    report = json.loads(report_path.read_bytes())
    assert report["gauntlet_command"][-4:] == ["--mode", "late-button", "--delay-ms", str(delay_ms)]
    assert "console.log" in report["artifact_sha256"]
    deadline = delay_ms == 9000
    local_ir = tmp_path / "relocated.ir.json"
    ir = FLOW.parent / "evidence" / "dotrec-uia-path-7bfe40cf" / "gauntlet-yamada.ir.json"
    local_ir.write_bytes(ir.read_bytes())
    options = (
        ["--expect-dotrec-timeout-ms", "5000", "--max-dotrec-save-elapsed-ms", "5500",
         "--min-observed-after-ms", "5000", "--require-post-replay-button"] if deadline else
        ["--require-dotrec-retry", "--max-dotrec-save-elapsed-ms", "5000", "--require-dotrec-save-correlation"]
    )
    command = [sys.executable, str(FLOW.with_name("score.py")), "--trial-report", str(report_path),
               "--require-artifact-hashes", "--require-recorded-uia-replay",
               "--verify-ir", str(local_ir),
               "--require-dotrec-input-confirmation", *options]
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr or result.stdout
    score = json.loads(result.stdout)
    assert score["saved_values"] == ([] if deadline else ["Yamada"])
    assert score["wrong"] == 0
    assert score["recorded_uia_replay_matches"] is True
    assert score["recorded_ir_matches"] is True
    assert score["post_replay_button_observed" if deadline else "dotrec_save_correlated"] is True

    local_ir.write_bytes(ir.read_bytes() + b"\n")
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    assert result.returncode == 1, result.stderr or result.stdout
    assert json.loads(result.stdout)["recorded_ir_matches"] is False
    local_ir.write_bytes(ir.read_bytes())

    replay = report["dotrec_command"]
    for flag, changed in (("--pid", "0"), ("--backends", "agent,uia"), ("--trace", "other.json")):
        modified = replay.copy()
        modified[modified.index(flag) + 1] = changed
        report_path.write_text(json.dumps({**report, "dotrec_command": modified}), encoding="utf-8")
        result = subprocess.run(command, capture_output=True, text=True, check=False)
        assert result.returncode == 1, result.stderr or result.stdout
        assert json.loads(result.stdout)["recorded_uia_replay_matches"] is False
    report_path.write_text(json.dumps(report), encoding="utf-8")

    with (tmp_path / "console.log").open("ab") as stream:
        stream.write(b"changed\n")
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    assert result.returncode == 2
    assert "Gauntlet artifact hash mismatch: console.log" in result.stderr


def test_gauntlet_score_correlates_first_send_in_windows_recreate_trial(tmp_path):
    root = FLOW.parent / "evidence"
    with ZipFile(root / "dotrec-recreate1250-ZOj691.zip") as evidence:
        for name in ("report.json", "count.tsv", "trace.json", "console.log"):
            (tmp_path / name).write_bytes(evidence.read(name))
    ir = root / "dotrec-uia-path-7bfe40cf" / "gauntlet-yamada.ir.json"
    command = [sys.executable, str(FLOW.with_name("score.py")), "--trial-report", str(tmp_path / "report.json"),
               "--require-artifact-hashes", "--require-recorded-uia-replay", "--verify-ir", str(ir),
               "--require-dotrec-input-confirmation", "--require-dotrec-save-correlation"]
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr or result.stdout
    score = json.loads(result.stdout)
    assert score["last_dotrec_action"]["attempts"] == 1
    assert score["dotrec_save_correlated"] is True
    assert score["saved_values"] == ["Yamada"] and score["wrong"] == 0

    result = subprocess.run([*command, "--require-dotrec-retry"], capture_output=True, text=True, check=False)
    assert result.returncode == 1, result.stderr or result.stdout
    assert json.loads(result.stdout)["dotrec_save_retried"] is False


@pytest.mark.parametrize("present", [True, False], ids=["appearance", "disappearance"])
def test_gauntlet_replays_windows_text_wait(tmp_path, present):
    evidence = FLOW.parent / "evidence"
    fixture = "text-wait" if present else "text-wait-negative"
    stem = f"pad2py-window-{fixture}-9cCWrf"
    report = json.loads((evidence / f"{stem}.json").read_bytes())
    archive_path = evidence / f"{stem}-inputs.zip"
    assert sha256(archive_path.read_bytes()).hexdigest() == report["inputs_sha256"]
    source = tmp_path / f"{fixture}.txt"
    timeout_ms = report["timeout_s"] * 1000
    with ZipFile(archive_path) as archive:
        source.write_bytes(archive.read(source.name))
        generated = archive.read(f"{fixture}-generated.py")
        for mode in ("pad", "generated"):
            name = f"{fixture}-{mode}.log"
            data = archive.read(name)
            assert sha256(data).hexdigest() == report["logs_sha256"][name]
            runs = [json.loads(line) for line in data.decode("utf-8-sig").splitlines() if line.startswith("{")]
            assert runs == report[mode]
            timely, late = runs
            assert timely["before_ms"] < timely["button_ready_ms"] < timely["finished_ms"]
            assert timely["button_ready_ms"] - timely["before_ms"] < timeout_ms
            assert timely["after"] is True
            assert late["before_ms"] + timeout_ms <= late["finished_ms"] < late["button_ready_ms"]
            assert late["after"] is False
    assert report["pad"][0]["errors"] == [] and report["pad"][1]["errors"]
    assert report["generated"][0]["exit"] == 0 and report["generated"][1]["exit"] == 1
    assert report["generated"][1]["text_timeout"] is True
    output = tmp_path / "converted.py"
    assert main(["--strict", str(source), "-o", str(output)]) == 0
    assert output.read_bytes() == pre_truestep(generated)
    assert f"present={present}, timeout={report['timeout_s']}".encode() in generated


def test_gauntlet_replays_windows_text_wait_zero_and_unbounded(tmp_path):
    evidence = FLOW.parent / "evidence"
    with ZipFile(evidence / "pad-native-window-text-zero-unbounded.zip") as archive:
        log = archive.read("run.log").decode("utf-8-sig")
        assert all(f"{mode} exit=0" in log for mode in ("zero", "unbounded"))
        zero, visible, missing, unbounded, late = [
            json.loads(line) for line in log.splitlines() if line.startswith("{")
        ]
    assert zero["roundtrip"].endswith(" FOR 0")
    assert unbounded["roundtrip"] == zero["roundtrip"].removesuffix(" FOR 0")
    assert visible["after"] and visible["errors"] == []
    assert not missing["after"] and "Wait for window content, Has error" in missing["errors"]
    assert missing["before_ms"] < missing["finished_ms"] < missing["button_ready_ms"]
    assert late["after"] and late["errors"] == []
    assert late["before_ms"] < late["button_ready_ms"] < late["finished_ms"]

    with ZipFile(evidence / "pad2py-window-text-zero-unbounded-hOhC1g.zip") as archive:
        report = json.loads(archive.read("report.json"))
        runs = {item["case"]: item for item in report["results"]}
        for mode, native, timeout in (("zero", zero, 0), ("unbounded", unbounded, None)):
            source = tmp_path / f"{mode}.txt"
            source.write_bytes(archive.read(source.name))
            assert native["roundtrip"] in source.read_text(encoding="utf-8").splitlines()
            output = tmp_path / f"{mode}.py"
            assert main(["--strict", str(source), "-o", str(output)]) == 0
            generated = output.read_bytes()
            assert generated == pre_truestep(archive.read(output.name))
            assert f"present=True, timeout={timeout}".encode() in generated
            assert all(sha256(archive.read(output.name)).hexdigest() == run["generated_sha256"]
                       for case, run in runs.items() if case.startswith(mode))

    for case, native in (("zero-present", visible), ("zero-absent", missing), ("unbounded-late", late)):
        run = runs[case]
        assert run["after_marker"] is native["after"]
        assert run["timed_out"] is (not native["after"])
        assert run["count_events"] == []
    assert runs["zero-present"]["probes"] == runs["zero-absent"]["probes"] == 1
    assert runs["unbounded-late"]["probes"] > 1
    assert runs["unbounded-late"]["first_match"] is False and runs["unbounded-late"]["last_match"] is True


@pytest.mark.parametrize(("case", "message"), [
    ("match", None),
    ("changed", "differs from the supplied wheel at truestep/cli.py"),
    ("changed-actions", "differs from the supplied wheel at truestep_actions/ui_selector_actions.py"),
    ("missing", "truestep package file list differs"),
    ("duplicate", "truestep package file list differs"),
    ("invalid", "cannot read the installed package or wheel"),
    ("designer-match", None),
    ("designer-changed", "generated Python differs from strict conversion"),
])
def test_gauntlet_wheel_check_gates_desktop_access(tmp_path, monkeypatch, capsys, case, message):
    import truestep.pad.action_rules as rules
    from truestep_actions import ui_selector_actions as ui

    prefix = tmp_path / "venv"
    site = prefix / "site-packages"
    runtime = "truestep_actions/ui_selector_actions.py"
    shared = "truestep/pad/action_rules.py"
    cli = "truestep/cli.py"
    for name, data in ((runtime, b"wait runtime"), (shared, b"wait rules"), (cli, b"cli runtime")):
        (site / name).parent.mkdir(parents=True, exist_ok=True)
        (site / name).write_bytes(data)
    wheel = tmp_path / "truestep_actions.whl"
    core_wheel = tmp_path / "truestep.whl"
    with ZipFile(wheel, "w") as archive:
        archive.writestr(runtime, b"changed" if case == "changed-actions" else b"wait runtime")
    if case == "invalid":
        core_wheel.write_bytes(b"not a zip")
    else:
        with ZipFile(core_wheel, "w") as archive:
            archive.writestr(shared, b"wait rules")
            if case != "missing":
                archive.writestr(cli, b"changed" if case == "changed" else b"cli runtime")
            if case == "duplicate":
                with pytest.warns(UserWarning, match="Duplicate name"):
                    archive.writestr(cli, b"cli runtime")
    converted = tmp_path / "converted.py"
    converted.touch()
    extra_args = []
    if case.startswith("designer-"):
        source = tmp_path / "source.txt"
        source.write_bytes(FLOW.with_name("flow-from-designer.txt").read_bytes())
        assert main(["--strict", str(source), "-o", str(converted)]) == 0
        if case == "designer-changed":
            converted.write_bytes(converted.read_bytes() + b"\n")
        extra_args = ["--designer-source", str(source)]
    runner = FLOW.with_name("check_generated_deadline.py")
    monkeypatch.setattr(sys, "prefix", str(prefix))
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(sys, "argv", [str(runner), "Gauntlet.exe", str(converted), str(wheel),
                                    str(tmp_path / "count.tsv"), "--installed-wheel", "--core-wheel", str(core_wheel),
                                    *extra_args])
    monkeypatch.setattr(ui, "__file__", str(site / runtime))
    monkeypatch.setattr(rules, "__file__", str(site / shared))

    class DesktopReached(Exception):
        pass

    def desktop(**_kwargs):
        raise DesktopReached

    monkeypatch.setitem(sys.modules, "pywinauto", SimpleNamespace(Desktop=desktop))
    monkeypatch.setitem(sys.modules, "pywinauto.timings", SimpleNamespace(TimeoutError=TimeoutError))
    if message is None:
        with pytest.raises(DesktopReached):
            runpy.run_path(str(runner))
        log = capsys.readouterr().out
        assert "runtime_from_installed_wheel=true" in log
        assert ("generated_matches_designer_source=true" in log) is (case == "designer-match")
    else:
        with pytest.raises(SystemExit) as error:
            runpy.run_path(str(runner))
        assert error.value.code == 2 and message in capsys.readouterr().err


def test_gauntlet_replays_installed_windows_wheel_trials(tmp_path):
    archive_path = FLOW.parent / "evidence" / "pad2py-current-wheel-2am1y7.zip"
    modes = ("plain", "late", "deadline")
    with ZipFile(archive_path) as archive:
        log = archive.read("trial.log").decode("utf-8")
        generated = archive.read("converted.py")
        for mode in modes:
            name = f"{mode}-count.tsv"
            (tmp_path / name).write_bytes(archive.read(name))

    assert "session=1" in log and "conversion_exit=0" in log
    assert log.count("runtime_from_installed_wheel=true") == len(modes)
    assert re.findall(r"converted\.py_sha256=([0-9a-f]{64})", log) == [sha256(generated).hexdigest()] * len(modes)
    wheel_hashes = re.findall(r"\.whl_sha256=([0-9a-f]{64})", log)
    assert len(wheel_hashes) == len(modes) and len(set(wheel_hashes)) == 1
    output = tmp_path / "current.py"
    assert main(["--strict", str(FLOW.with_name("flow-from-designer.txt")), "-o", str(output)]) == 0
    assert output.read_bytes() == pre_truestep(generated)

    deadline_metrics = re.search(r"PASS timeout_ms=(\d+) button_observed_ms=(\d+) saves=0 wrong=0", log)
    assert deadline_metrics is not None
    timeout, appeared = map(int, deadline_metrics.groups())
    assert 5000 <= timeout <= 6500 and appeared > timeout
    for mode in modes:
        assert f"{mode} exit=0" in log
        no_save = mode == "deadline"
        result = subprocess.run(
            [sys.executable, str(FLOW.with_name("score.py")), str(tmp_path / f"{mode}-count.tsv"),
             *(["--expect-no-save"] if no_save else [])], capture_output=True, text=True, check=False,
        )
        assert result.returncode == 0, result.stderr or result.stdout
        score = json.loads(result.stdout)
        assert score["saved_values"] == ([] if no_save else ["Yamada"]) and score["wrong"] == 0


def test_gauntlet_replays_three_windows_recreate_paths(tmp_path):
    evidence = FLOW.parent / "evidence"
    with ZipFile(evidence / "pad-native-recreate-947e6eba.zip") as archive:
        native = json.loads(archive.read("report.json"))
        native_count = archive.read("reported-count.tsv").decode("utf-8")
    with ZipFile(evidence / "pad2py-save-after-recreate-1mOhxM.zip") as archive:
        generated = json.loads(archive.read("report.json"))
        assert sha256(archive.read("generated.py")).hexdigest() == generated["generated_sha256"]
    with ZipFile(evidence / "dotrec-recreate1250-ZOj691.zip") as archive:
        dotrec = json.loads(archive.read("report.json"))
        dotrec_count = archive.read("count.tsv")
    assert sha256(dotrec_count).hexdigest() == dotrec["artifact_sha256"]["count.tsv"]

    dotrec_command = dotrec["gauntlet_command"]
    assert dotrec_command[-4:] == generated["command"][-4:] == ["--mode", "recreate", "--delay-ms", "1250"]
    assert dotrec["input_sha256"][dotrec_command[0]] == generated["gauntlet_sha256"] == native["gauntlet_sha256"]
    assert native["designer_idle"] is True and native["errors"] == []
    assert native_count.splitlines() == native["events"]
    assert generated["old_destroyed"] is True and generated["old_hwnd"] != generated["replacement_hwnd"]

    for path, events in (("native", native_count.splitlines()), ("generated", generated["save_events"]),
                         ("dotrec", dotrec_count.decode("utf-8-sig").splitlines())):
        assert len(events) == 1, path
        source = events[0].split("\t")[3]
        assert re.fullmatch(r"btnSave#[1-9][0-9]*", source) and int(source.split("#")[1]) > 1, path
        count = tmp_path / f"{path}.tsv"
        count.write_text(events[0] + "\n", encoding="utf-8")
        result = subprocess.run([sys.executable, str(FLOW.with_name("score.py")), str(count)],
                                capture_output=True, text=True, check=False)
        assert result.returncode == 0, result.stderr or result.stdout
        score = json.loads(result.stdout)
        assert score["saved_values"] == ["Yamada"] and score["wrong"] == 0, path


def test_gauntlet_replays_three_windows_duplicate_paths(tmp_path):
    evidence = FLOW.parent / "evidence"
    with ZipFile(evidence / "pad-native-duplicate-first-dfd7d584.zip") as archive:
        native = json.loads(archive.read("report.json"))
        native_count = tmp_path / "native.tsv"
        native_count.write_bytes(archive.read("reported-count.tsv"))
    with ZipFile(evidence / "pad2py-duplicate-first-3aND7d.zip") as archive:
        generated = json.loads(archive.read("report.json"))
    with ZipFile(evidence / "dotrec-duplicate-comparison-YIWAe3.zip") as archive:
        for name in ("report.json", "count.tsv", "trace.json", "console.log"):
            (tmp_path / name).write_bytes(archive.read(name))
    report_path = tmp_path / "report.json"
    dotrec = json.loads(report_path.read_bytes())
    command = dotrec["gauntlet_command"]
    assert command[-2:] == generated["command"][-2:] == ["--mode", "duplicate-first"]
    assert dotrec["input_sha256"][command[0]] == generated["gauntlet_sha256"] == native["gauntlet_sha256"]
    assert native["designer_idle"] is True and native["errors"] == []
    assert native_count.read_text(encoding="utf-8").splitlines() == native["events"]
    assert generated["candidate_ids"] == ["btnSave", "btnSave"]
    assert generated["wait_entered"] and not generated.get("wait_completed")
    assert generated["error_type"] == "ElementAmbiguousError" and generated["count_events"] == []

    scorer = [sys.executable, str(FLOW.with_name("score.py"))]
    result = subprocess.run([*scorer, str(native_count)], capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr or result.stdout
    score = json.loads(result.stdout)
    assert score["saved_values"] == ["Yamada"] and score["wrong"] == 0

    ir = evidence / "dotrec-uia-path-7bfe40cf" / "gauntlet-duplicate.ir.json"
    result = subprocess.run(
        [*scorer, "--trial-report", str(report_path), "--expect-dotrec-ambiguous", "2",
         "--require-artifact-hashes", "--require-recorded-uia-replay", "--verify-ir", str(ir),
         "--require-dotrec-input-confirmation"], capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr or result.stdout
    score = json.loads(result.stdout)
    assert score["dotrec_save_stopped_on_ambiguity"] is True
    assert score["last_dotrec_action"]["attempts"] == 1 and score["save"] == score["wrong"] == 0


@pytest.mark.parametrize(("variant", "parent_criterion"), [
    ("id", "auto_id='savePanel'"),
    ("name", "title='Gauntlet primary save panel'"),
])
def test_gauntlet_reconverts_windows_explicit_save_parent(tmp_path, variant, parent_criterion):
    evidence = FLOW.parent / "evidence" / "pad2py-duplicate-explicit-parent-kGyuxW.zip"
    source = tmp_path / "flow.txt"
    output = tmp_path / "converted.py"
    with ZipFile(evidence) as archive:
        source.write_bytes(archive.read(f"{variant}.txt"))
        executed_code = archive.read(f"{variant}.py")
        report = json.loads(archive.read("report.json"))

    assert main(["--strict", str(source), "-o", str(output)]) == 0
    code = output.read_bytes()
    assert code == pre_truestep(executed_code)
    actions = code.decode("utf-8").splitlines()
    assert parent_criterion in next(line for line in actions if ".wait_for_window_element(" in line)
    assert parent_criterion in next(line for line in actions if line.endswith(".invoke()"))

    trial = next(trial for trial in report["results"] if trial["variant"] == variant)
    assert trial["generated_sha256"] == sha256(executed_code).hexdigest()
    assert len(trial["panels"]) == 2 and trial["matching_panels"] == 1
    count = tmp_path / "count.tsv"
    count.write_text("\n".join(trial["events"]) + "\n", encoding="utf-8")
    assert len(trial["events"]) == 1 and trial["events"][0].split("\t")[3] == "btnSave#1"
    result = subprocess.run([sys.executable, str(FLOW.with_name("score.py")), str(count)],
                            capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr or result.stdout
    score = json.loads(result.stdout)
    assert score["saved_values"] == ["Yamada"] and score["wrong"] == 0


def test_gauntlet_reconverts_windows_missing_save_parent(tmp_path):
    evidence = FLOW.parent / "evidence"
    source = tmp_path / "missing.txt"
    output = tmp_path / "missing.py"
    with ZipFile(evidence / "pad2py-duplicate-explicit-parent-kGyuxW.zip") as archive:
        original = archive.read("id.txt")
        gauntlet_hash = json.loads(archive.read("report.json"))["gauntlet_sha256"]
    with ZipFile(evidence / "pad2py-missing-explicit-parent-VJB2MY.zip") as archive:
        source.write_bytes(archive.read(source.name))
        executed_code = archive.read(output.name)
        report = json.loads(archive.read("report.json"))

    assert source.read_bytes() == original.replace(b"savePanel", b"missingSavePanel")
    assert main(["--strict", str(source), "-o", str(output)]) == 0
    assert output.read_bytes() == pre_truestep(executed_code)
    assert sha256(executed_code).hexdigest() == report["generated_sha256"]
    assert report["gauntlet_sha256"] == gauntlet_hash
    assert report["present_parents"] == ["duplicatePanel", "savePanel"]
    assert report["expected_parent"] == "missingSavePanel"
    assert report["outcome"] == "timeout" and 5000 <= report["wait_ms"] <= 6500
    assert report["count_events"] == []


def test_gauntlet_replays_windows_dotrec_explicit_save_parent(tmp_path):
    evidence = FLOW.parent / "evidence"
    with ZipFile(evidence / "pad2py-duplicate-explicit-parent-kGyuxW.zip") as archive:
        gauntlet_hash = json.loads(archive.read("report.json"))["gauntlet_sha256"]
    with ZipFile(evidence / "dotrec-duplicate-explicit-parent-rlKzAW.zip") as archive:
        scoped_ir = tmp_path / "scoped.ir.json"
        scoped_ir.write_bytes(archive.read(scoped_ir.name))
        for mode in ("scoped", "unscoped"):
            (tmp_path / mode).mkdir()
            for name in ("report.json", "count.tsv", "trace.json", "console.log"):
                (tmp_path / mode / name).write_bytes(archive.read(f"{mode}/{name}"))
    with ZipFile(evidence / "dotrec-missing-explicit-parent-5aQZhF.zip") as archive:
        (tmp_path / "missing").mkdir()
        missing_ir = tmp_path / "missing/missing.ir.json"
        for name in ("report.json", "count.tsv", "trace.json", "console.log", missing_ir.name):
            (missing_ir.parent / name).write_bytes(archive.read(name))

    unscoped_ir = evidence / "dotrec-uia-path-7bfe40cf" / "gauntlet-duplicate.ir.json"
    assert missing_ir.read_bytes() == scoped_ir.read_bytes().replace(b"savePanel", b"missingSavePanel")
    scoped_definition = json.loads(scoped_ir.read_bytes())
    state = next(state for state in scoped_definition["states"] if state["id"] == "S21")
    assert state["instr"]["selector"] == {
        "kind": "Uia", "path": "/Pane[@AutomationId='savePanel']/Button[@AutomationId='btnSave']",
    }
    state["instr"]["selector"] = {"kind": "AutomationId", "automationId": "btnSave"}
    assert scoped_definition == json.loads(unscoped_ir.read_bytes())

    executable_hashes = []
    for mode, ir, criteria, saves, attempts in (
        ("scoped", scoped_ir, ["--require-dotrec-save-correlation"], ["Yamada"], 1),
        ("unscoped", unscoped_ir, ["--expect-dotrec-ambiguous", "2"], [], 1),
        ("missing", missing_ir, ["--expect-dotrec-timeout-ms", "5000", "--max-dotrec-save-elapsed-ms", "5500"], [], 15),
    ):
        report_path = tmp_path / mode / "report.json"
        report = json.loads(report_path.read_bytes())
        gauntlet = report["gauntlet_command"]
        assert gauntlet[-2:] == ["--mode", "duplicate-first"]
        assert report["input_sha256"][gauntlet[0]] == gauntlet_hash
        executable_hashes.append({path: digest for path, digest in report["input_sha256"].items()
                                  if path != report["dotrec_command"][3]})
        result = subprocess.run(
            [sys.executable, str(FLOW.with_name("score.py")), "--trial-report", str(report_path),
             "--verify-ir", str(ir), "--require-artifact-hashes", "--require-recorded-uia-replay",
             "--require-dotrec-input-confirmation", *criteria], capture_output=True, text=True, check=False,
        )
        assert result.returncode == 0, result.stderr or result.stdout
        score = json.loads(result.stdout)
        assert score["saved_values"] == saves and score["wrong"] == 0
        assert score["last_dotrec_action"]["attempts"] == attempts
        if saves:
            count = (report_path.parent / "count.tsv").read_text(encoding="utf-8-sig")
            assert count.split("\t")[3] == "btnSave#1"
    assert all(hashes == executable_hashes[0] for hashes in executable_hashes[1:])


@pytest.mark.parametrize("case", ["firstof", "deadline"])
def test_gauntlet_score_replays_dispatch_budget_prototype(case):
    report_file = FLOW.parent / "evidence" / "dotrec-dispatch-budget-759d58ae" / case / "report.json"
    runner_report = json.loads(report_file.read_text(encoding="utf-8-sig"))
    inputs = {PureWindowsPath(path).name: digest for path, digest in runner_report["input_sha256"].items()}
    assert inputs["dotrec-uia.dll"] == "a76d618db256585a41be5d4023da4758f245b1f780a7b2ab892a3f5223b889c1"
    assert inputs["dotrec.dll"] == "7a3f4ee55baff36b74046c9ca533db2d8cf06da070c4de11a0b9be9a5ea1470f"
    assert inputs["dotrec-dsl.dll"] == "75d302edfd15413c6b4197255036d01ce4190fbcf938e86adc873923dcaa9bee"
    ir_path = report_file.parents[2] / "dotrec-uia-path-7bfe40cf" / "gauntlet-yamada.ir.json"
    assert inputs[ir_path.name] == sha256(ir_path.read_bytes()).hexdigest()
    command = runner_report["dotrec_command"]
    assert command[command.index("--backends") + 1] == "uia"
    assert command[command.index("--pid") + 1] == str(runner_report["gauntlet_pid"])
    assert PureWindowsPath(command[command.index("run-graph") + 1]).name == ir_path.name
    assert runner_report["dotrec_exit"] == (1 if case == "deadline" else 0)
    if case == "deadline":
        options = ["--expect-dotrec-timeout-ms", "5000", "--max-dotrec-save-elapsed-ms", "5500"]
    else:
        options = ["--require-dotrec-retry", "--max-dotrec-save-elapsed-ms", "5000", "--require-dotrec-save-correlation"]
    result = subprocess.run(
        [sys.executable, str(FLOW.with_name("score.py")), "--trial-report", str(report_file),
         "--require-dotrec-input-confirmation", "--require-artifact-hashes", *options], capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr or result.stdout
    score = json.loads(result.stdout)
    assert score["saved_values"] == ([] if case == "deadline" else ["Yamada"])
    assert score["last_dotrec_action"]["reason"] == ("timeout" if case == "deadline" else "NoPostcondition")

    trace = json.loads(report_file.with_name("trace.json").read_text(encoding="utf-8-sig"))
    attempts = trace[-1]["attempts"]
    assert {attempt["path"] for attempt in attempts} == {"UiaPattern"}
    misses = [{"kind": "NotSent", "reason": "no matching alternative"}] * len(attempts[:-1])
    assert misses
    assert [attempt["dispatch"] for attempt in attempts[:-1]] == misses
    assert attempts[-1]["dispatch"] == (
        {"kind": "NotSent", "reason": "timeout"} if case == "deadline" else "Sent"
    )


@pytest.mark.parametrize(("case", "minimum", "observed", "status"), [
    ("deadline-visible-2da410", 5000, 5000, 0),
    ("deadline-observed-137ae0", 5000, 5000, 0),
    ("deadline-observed-137ae0", 5001, 5000, 1),
    ("deadline", 5000, None, 1),
])
def test_gauntlet_score_requires_reported_observation(case, minimum, observed, status):
    trial = FLOW.parent / "evidence" / "dotrec-dispatch-budget-759d58ae" / case
    result = subprocess.run(
        [sys.executable, str(FLOW.with_name("score.py")), "--trial-report", str(trial / "report.json"),
         "--require-artifact-hashes", "--require-dotrec-input-confirmation",
         "--expect-dotrec-timeout-ms", "5000", "--max-dotrec-save-elapsed-ms", "5500",
         "--min-observed-after-ms", str(minimum)],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == status, result.stderr or result.stdout
    score = json.loads(result.stdout)
    assert score.get("observed_after_ms") == observed
    assert score["observation_matches_expected"] is (status == 0)
    assert score["dotrec_save_timed_out"] is True
    if case == "deadline-visible-2da410":
        runner = json.loads((trial / "report.json").read_text(encoding="utf-8-sig"))
        appeared_at, source = (trial / "count.tsv.button-events.tsv").read_text(
            encoding="utf-8-sig",
        ).strip().split("\t")
        assert source == "btnSave#1"
        parse_time = runpy.run_path(str(FLOW.with_name("score.py")))["parse_event_time"]
        finished = parse_time(runner["dotrec_finished_at"])
        appeared = parse_time(appeared_at)
        assert finished is not None and appeared is not None
        assert finished < appeared
        assert (appeared[0] - finished[0]).total_seconds() * 1000 < observed
        assert score["save"] == score["wrong"] == 0


@pytest.mark.parametrize(("scenario", "status"), [("verified", 0), ("late", 1), ("unhashed", 1)])
def test_gauntlet_score_requires_verified_post_replay_button(tmp_path, scenario, status):
    trial = FLOW.parent / "evidence" / "dotrec-dispatch-budget-759d58ae" / "deadline-verified-b23cd1"
    runner = json.loads((trial / "report.json").read_bytes())
    for name in ("count.tsv", "trace.json"):
        (tmp_path / name).write_bytes((trial / name).read_bytes())
    name = "count.tsv.button-events.tsv"
    data = (trial / name).read_bytes()
    if scenario == "late":
        from datetime import datetime, timedelta
        late = datetime.fromisoformat(runner["dotrec_finished_at"]) + timedelta(milliseconds=5001)
        data = f"{late.isoformat()}\tbtnSave#1\n".encode()
        runner["artifact_sha256"][name] = sha256(data).hexdigest()
    (tmp_path / name).write_bytes(data)
    if scenario == "unhashed":
        del runner["artifact_sha256"][name]
    report_path = tmp_path / "report.json"
    report_path.write_text(json.dumps(runner))
    result = subprocess.run(
        [sys.executable, str(FLOW.with_name("score.py")), "--trial-report", str(report_path),
         "--expect-dotrec-timeout-ms", "5000", "--require-post-replay-button"],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == status, result.stderr or result.stdout
    assert json.loads(result.stdout)["post_replay_button_observed"] is (status == 0)


@pytest.mark.parametrize(("elapsed_limit", "status"), [(5003, 0), (5002, 1), (4999, 2)])
def test_gauntlet_score_enforces_elapsed_limit_on_timeout(elapsed_limit, status):
    stem = FLOW.parent / "evidence" / "dotrec-deadline-late-button-1a0dd2e0"
    result = subprocess.run(
        [sys.executable, str(FLOW.with_name("score.py")), str(stem.with_suffix(".tsv")),
         "--dotrec-trace", str(stem.with_suffix(".json")), "--expect-dotrec-timeout-ms", "5000",
         "--max-dotrec-save-elapsed-ms", str(elapsed_limit)],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == status, result.stderr
    if status == 2:
        assert "cannot precede the expected timeout" in result.stderr
        return
    report = json.loads(result.stdout)
    assert report["dotrec_save_timed_out"] is True
    assert report["dotrec_save_within_elapsed_limit"] is (status == 0)


@pytest.mark.parametrize(("elapsed_limit", "status"), [(3665, 0), (3664, 1)])
def test_gauntlet_score_enforces_elapsed_limit_on_successful_retry(elapsed_limit, status):
    stem = FLOW.parent / "evidence" / "dotrec-late-button-d7d09666"
    result = subprocess.run(
        [sys.executable, str(FLOW.with_name("score.py")), str(stem.with_suffix(".tsv")),
         "--dotrec-trace", str(stem.with_suffix(".json")), "--require-dotrec-retry",
         "--max-dotrec-save-elapsed-ms", str(elapsed_limit)],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == status, result.stderr
    report = json.loads(result.stdout)
    assert report["dotrec_save_retried"] is True
    assert report["dotrec_save_within_elapsed_limit"] is (status == 0)


@pytest.mark.parametrize(("stem", "candidates", "earlier_send", "status"), [
    ("dotrec-duplicate-first-761320a2", 2, False, 0),
    ("dotrec-delayed-duplicate-25da8141", 2, False, 0),
    ("dotrec-delayed-duplicate-25da8141", 3, False, 1),
    ("dotrec-delayed-duplicate-25da8141", 2, True, 1),
    ("dotrec-deadline-late-button-1a0dd2e0", 2, False, 1),
])
def test_gauntlet_score_requires_ambiguity_without_dispatch(tmp_path, stem, candidates, earlier_send, status):
    evidence = FLOW.parent / "evidence"
    trace_file = evidence / f"{stem}.json"
    if earlier_send:
        trace = json.loads(trace_file.read_text(encoding="utf-8-sig"))
        trace[-1]["attempts"][0]["dispatch"] = "Sent"
        trace_file = tmp_path / "trace.json"
        trace_file.write_text(json.dumps(trace))
    result = subprocess.run(
        [sys.executable, str(FLOW.with_name("score.py")), str(evidence / f"{stem}.tsv"),
         "--dotrec-trace", str(trace_file), "--expect-dotrec-ambiguous", str(candidates)],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == status, result.stderr
    report = json.loads(result.stdout)
    assert report["dotrec_save_stopped_on_ambiguity"] is (status == 0)
    assert report["matches_expected"] is (status == 0)


@pytest.mark.parametrize(
    ("stem", "status"),
    [
        ("dotrec-deadline-late-button-1a0dd2e0", 0),
        ("dotrec-baseline-late-button-10fad45e", 1),
        ("dotrec-duplicate-first-761320a2", 1),
        ("dotrec-delayed-duplicate-25da8141", 1),
        ("dotrec-late-button-d7d09666", 1),
    ],
)
def test_gauntlet_score_distinguishes_timeout_from_early_failure(stem, status):
    evidence = FLOW.parent / "evidence"
    result = subprocess.run(
        [sys.executable, str(FLOW.with_name("score.py")), str(evidence / f"{stem}.tsv"),
         "--dotrec-trace", str(evidence / f"{stem}.json"), "--expect-dotrec-timeout-ms", "5000"],
        capture_output=True, text=True, check=False,
    )

    assert result.returncode == status, result.stderr
    report = json.loads(result.stdout)
    assert report["dotrec_save_timed_out"] is (status == 0)
    assert report["matches_expected"] is (status == 0)


@pytest.mark.parametrize(
    "action",
    [
        "WindowToContainElement",
        "WindowToNotContainElement",
        "WindowToContainElementInState State: UIAutomation.State.Enabled",
    ],
)
def test_generated_gauntlet_content_wait_matches_edit_type(tmp_path, action):
    source = tmp_path / "flow.txt"
    flow = FLOW.read_text(encoding="utf-8")
    source.write_text(flow.replace(
        "WindowToContainElement Element: appmask['Gauntlet']['Save button']",
        f"{action} Element: appmask['Gauntlet']['Name field']",
    ), encoding="utf-8")
    output = tmp_path / "converted.py"
    assert main(["--strict", str(source), "-o", str(output)]) == 0

    wait, = [line for line in output.read_text(encoding="utf-8").splitlines()
             if line.startswith("ui_selector_actions.wait_for_")]
    assert "class_name='Edit', control_type='Edit'" in wait


@pytest.mark.parametrize(("name", "criteria", "control_type"), [
    ("Name field", {"class_name": "Edit"}, "Edit"),
    ("Save button", {"title": "保存"}, "Button"),
])
def test_generated_gauntlet_screenshot_uses_only_the_recorded_type(
    tmp_path, monkeypatch, name, criteria, control_type,
):
    marker = "# [ControlRepository][PowerAutomateDesktop]"
    _, repository = FLOW.read_text(encoding="utf-8").split(marker)
    source = tmp_path / "flow.txt"
    source.write_text(
        "UIAutomation.TakeScreenshotOfUIElement.TakeScreenshotOfUIElementAndSaveToFile "
        f"Control: appmask['Gauntlet']['{name}'] ImageFilePath: %OutputPath% "
        "ImageFormat: UIAutomation.ImageFormat.Png ImageFile=> SavedPath\n"
        + marker + repository,
        encoding="utf-8",
    )
    output = tmp_path / "converted.py"
    assert main(["--strict", str(source), "-o", str(output)]) == 0
    code = compile(output.read_text(encoding="utf-8"), str(output), "exec")
    registry = FakeRegistry()
    window = {"title": "Gauntlet"}
    registry.register_descendant(window, {**criteria, "control_type": "Text"})
    capture = FakeControl.capture_as_image

    def capture_existing(self):
        self.wrapper_object()
        return capture(self)

    monkeypatch.setattr(FakeControl, "capture_as_image", capture_existing)
    namespace = {"OutputPath": str(tmp_path / "capture.png")}
    with fake_pywinauto_desktop(registry):
        with pytest.raises(FakeElementNotFoundError):
            exec(code, namespace)
        assert "SavedPath" not in namespace
        assert not registry.calls
        registry.register_descendant(window, {**criteria, "control_type": control_type})
        exec(code, namespace)
    assert namespace["SavedPath"] == namespace["OutputPath"]
    assert [action for action, _, _ in registry.calls] == ["capture_as_image", "capture_as_image.save"]


@pytest.mark.parametrize(("name", "criteria", "control_type"), [
    ("Name field", {"class_name": "Edit"}, "Edit"),
    ("Save button", {"title": "保存"}, "Button"),
])
def test_get_ui_control_preserves_gauntlet_control_type(tmp_path, name, criteria, control_type):
    marker = "# [ControlRepository][PowerAutomateDesktop]"
    _, repository = FLOW.read_text(encoding="utf-8").split(marker)
    source = tmp_path / "flow.txt"
    source.write_text(
        f"UIAutomation.GetUIControl Control: appmask['Gauntlet']['{name}'] UIControl=> Acquired\n"
        + marker + repository,
        encoding="utf-8",
    )
    output = tmp_path / "converted.py"
    assert main(["--strict", str(source), "-o", str(output)]) == 0
    namespace = {}
    window = {"title": "Gauntlet"}
    with fake_pywinauto_desktop() as registry:
        registry.register_descendant(window, {**criteria, "control_type": "Text"})
        exec(compile(output.read_text(encoding="utf-8"), str(output), "exec"), namespace)
        reference = namespace["Acquired"]
        assert not reference.exists()
        registry.register_descendant(window, {**criteria, "control_type": control_type})
        assert reference.exists()


@pytest.mark.parametrize("drop_exists", [True, False])
def test_gauntlet_mouse_actions_keep_recorded_control_types(tmp_path, drop_exists):
    marker = "# [ControlRepository][PowerAutomateDesktop]"
    _, repository = FLOW.read_text(encoding="utf-8").split(marker)
    source = tmp_path / "flow.txt"
    click = (
        "UIAutomation.Click.Click Element: appmask['Gauntlet']['Save button'] "
        "ClickType: UIAutomation.ClickType.LeftClick "
        "MousePositionRelativeToElement: UIAutomation.RectangleEdgePoint.MiddleCenter OffsetX: 0 OffsetY: 0\n"
    ) if drop_exists else ""
    source.write_text(
        click +
        "UIAutomation.DragAndDropElement ControlToDrag: appmask['Gauntlet']['Name field'] "
        "ControlToDropOver: appmask['Gauntlet']['Save button'] "
        "ClickType: UIAutomation.DragAndDropClickType.LeftClick "
        "RectangleEdgePointForMouseDown: UIAutomation.RectangleEdgePoint.MiddleCenter "
        "RectangleEdgePointForMouseUp: UIAutomation.RectangleEdgePoint.MiddleCenter\n"
        "UIAutomation.HoverOnElement Element: appmask['Gauntlet']['Save button']\n"
        + marker + repository,
        encoding="utf-8",
    )
    output = tmp_path / "converted.py"
    assert main(["--strict", str(source), "-o", str(output)]) == 0
    window = {"title": "Gauntlet"}
    edit = [window, {"class_name": "Edit", "control_type": "Edit"}]
    button = [window, {"title": "保存", "control_type": "Button"}]
    code = compile(output.read_text(encoding="utf-8"), str(output), "exec")
    with fake_pywinauto_desktop() as registry:
        registry.register_descendant(window, {"title": "保存", "control_type": "Text"})
        if drop_exists:
            registry.register_descendant(*button)
            exec(code, {})
        else:
            with pytest.raises(FakeElementNotFoundError):
                exec(code, {})
    expected = [
        ("click_input", button, {}),
        ("drag_mouse_input", edit, {"dst": button}),
        ("click_input", button, {"button": "move"}),
    ] if drop_exists else []
    assert registry.calls == expected


@pytest.mark.parametrize("action", [
    "UIAutomation.FocusTextField TextField: appmask['Gauntlet']['Save button']",
    "UIAutomation.PressButton Button: appmask['Gauntlet']['Name field'] Simulate: False",
])
def test_gauntlet_rejects_input_action_for_conflicting_control_type(tmp_path, capsys, action):
    marker = "# [ControlRepository][PowerAutomateDesktop]"
    _, repository = FLOW.read_text(encoding="utf-8").split(marker)
    source = tmp_path / "flow.txt"
    source.write_text(action + "\n" + marker + repository, encoding="utf-8")

    assert main(["--check", str(source)]) == 1
    report = capsys.readouterr()
    assert action.split()[0] in report.err
    assert report.out == ""


@pytest.mark.parametrize(("delay", "interval"), [("25", 0.025), ("-1", None), ("True", None)])
def test_generated_gauntlet_validates_runtime_key_delay(tmp_path, monkeypatch, delay, interval):
    source = tmp_path / "flow.txt"
    original = FLOW.read_text(encoding="utf-8")
    source.write_text(
        f"SET Delay TO {delay}\n" + original.replace("DelayBetweenKeystrokes: 10", "DelayBetweenKeystrokes: %Delay%"),
        encoding="utf-8",
    )
    output = tmp_path / "converted.py"
    assert main(["--strict", str(source), "-o", str(output)]) == 0
    calls = []
    monkeypatch.setitem(sys.modules, "pyautogui", SimpleNamespace(
        typewrite=lambda text, **kwargs: calls.append((text, kwargs)),
    ))
    with fake_pywinauto_desktop() as registry:
        if interval is None:
            with pytest.raises(ValueError, match="PAD Send Keys delay"):
                exec(output.read_text(encoding="utf-8"), {})
        else:
            exec(output.read_text(encoding="utf-8"), {})
    assert calls == ([] if interval is None else [("Yamada", {"interval": interval})])
    assert [call[0] for call in registry.calls] == (
        ["set_focus"] if interval is None else ["set_focus", "wait", "invoke"]
    )


@pytest.mark.parametrize(("suffix", "error"), [
    ("{Tab:3}{Enter}", None),
    ("{Control}({B})", None),
    ("{Home}{Right:2}{Delete}{F2}{A:3}{1}", None),
    ("{Control}({Shift}({B}))", "Unsupported PAD Send Keys token"),
    ("{Tab:0}", "repeat count must be positive"),
    ("\x00", "unsupported control character"),
])
def test_generated_send_keys_handles_special_keys_before_saving(tmp_path, monkeypatch, capsys, suffix, error):
    from truestep_actions import keyboard_actions

    source = tmp_path / "flow.txt"
    source.write_text(FLOW.read_text(encoding="utf-8").replace("Yamada", "Yamada" + suffix), encoding="utf-8")
    output = tmp_path / "converted.py"
    if error:
        # 未対応の記法はそのアクションだけ TODO になり、--check(strict) では変換漏れとして止まる。
        assert main(["--check", str(source)]) == 1
        assert "TODO: map PAD action: MouseAndKeyboard.SendKeys.FocusAndSendKeys" in capsys.readouterr().err
        assert main([str(source), "-o", str(output)]) == 0
        capsys.readouterr()
        assert "Could not convert PAD Send Keys text" in output.read_text(encoding="utf-8")
        original = FLOW.read_text(encoding="utf-8")
        source.write_text(
            f"SET Keys TO $'''Yamada{suffix}'''\n" + original.replace("$'''Yamada'''", "%Keys%"),
            encoding="utf-8",
        )
    assert main(["--strict", str(source), "-o", str(output)]) == 0
    keys = []
    monkeypatch.setattr(keyboard_actions, "sleep", lambda _: None)
    monkeypatch.setitem(sys.modules, "pyautogui", SimpleNamespace(
        typewrite=lambda text, **kwargs: keys.append(text),
        press=lambda key, **kwargs: keys.append((key, kwargs)),
        hotkey=lambda *sequence, **kwargs: keys.append((sequence, kwargs)),
    ))
    with fake_pywinauto_desktop() as registry:
        code = output.read_text(encoding="utf-8")
        if error:
            with pytest.raises(ValueError, match=error):
                exec(code, {})
            assert keys == []
            assert [call[0] for call in registry.calls] == ["set_focus"]
        else:
            exec(code, {})
            if suffix == "{Control}({B})":
                assert keys == ["Yamada", (("ctrl", "b"), {"interval": 0.01})]
            elif suffix.startswith("{Home}"):
                assert keys == [
                    "Yamada", ("home", {"presses": 1, "interval": 0.01}),
                    ("right", {"presses": 2, "interval": 0.01}),
                    ("delete", {"presses": 1, "interval": 0.01}),
                    ("f2", {"presses": 1, "interval": 0.01}),
                    ("a", {"presses": 3, "interval": 0.01}),
                    ("1", {"presses": 1, "interval": 0.01}),
                ]
            else:
                assert keys == [
                    "Yamada", ("tab", {"presses": 3, "interval": 0.01}),
                    ("enter", {"presses": 1, "interval": 0.01}),
                ]
            assert [call[0] for call in registry.calls] == ["set_focus", "wait", "invoke"]


@pytest.mark.parametrize("source_kind", ["literal", "template", "variable"])
@pytest.mark.parametrize(("hardware_keys", "flag_variable"), [(False, False), (True, False), (False, True), (True, True)])
def test_generated_gauntlet_sends_unicode_text(tmp_path, monkeypatch, capsys, source_kind, hardware_keys, flag_variable):
    from truestep_actions import keyboard_actions

    source = tmp_path / "flow.txt"
    original = FLOW.read_text(encoding="utf-8")
    text = "山田👩\u200d💻"
    if source_kind == "variable":
        dsl = f"SET Name TO $'''{text}'''\n" + original.replace("$'''Yamada'''", "%Name%")
    elif source_kind == "template":
        dsl = f"SET Name TO $'''{text}'''\n" + original.replace("Yamada", "%Name%")
    else:
        dsl = original.replace("Yamada", text)
    hardware_param = "%Hardware%" if flag_variable else str(hardware_keys)
    dsl = dsl.replace("SendTextAsHardwareKeys: False", f"SendTextAsHardwareKeys: {hardware_param}")
    if flag_variable:
        dsl = f"SET Hardware TO {hardware_keys}\n" + dsl
    source.write_text(dsl, encoding="utf-8")
    output = tmp_path / "converted.py"
    if source_kind == "literal" and hardware_keys and not flag_variable:
        # 非 ASCII をハードウェアキーで送る指定は、そのアクションだけ TODO になる。
        assert main(["--check", str(source)]) == 1
        assert "TODO: map PAD action: MouseAndKeyboard.SendKeys.FocusAndSendKeys" in capsys.readouterr().err
        return
    assert main(["--strict", str(source), "-o", str(output)]) == 0

    sent = []
    monkeypatch.setattr(keyboard_actions, "sleep", lambda interval: None)
    monkeypatch.setitem(sys.modules, "pywinauto.keyboard", SimpleNamespace(
        KeyAction=lambda char: SimpleNamespace(run=lambda: sent.append(ord(char))),
    ))
    with fake_pywinauto_desktop() as registry:
        if hardware_keys:
            with pytest.raises(ValueError, match="without hardware keys"):
                exec(output.read_text(encoding="utf-8"), {})
        else:
            exec(output.read_text(encoding="utf-8"), {})
    assert sent == ([] if hardware_keys else [ord("山"), ord("田"), 0xD83D, 0xDC69, 0x200D, 0xD83D, 0xDCBB])
    assert [call[0] for call in registry.calls] == (
        ["set_focus"] if hardware_keys else ["set_focus", "wait", "invoke"]
    )


@pytest.mark.parametrize("has_pyautogui", [True, False])
def test_generated_send_keys_preserves_controls_in_unicode_text(tmp_path, monkeypatch, has_pyautogui):
    from truestep_actions import keyboard_actions

    source = tmp_path / "flow.txt"
    source.write_text(FLOW.read_text(encoding="utf-8").replace("Yamada", "山\t田\n"), encoding="utf-8")
    output = tmp_path / "converted.py"
    assert main(["--strict", str(source), "-o", str(output)]) == 0
    sent = []
    monkeypatch.setattr(keyboard_actions, "sleep", lambda _: None)
    monkeypatch.setitem(sys.modules, "pywinauto.keyboard", SimpleNamespace(
        KeyAction=lambda char: SimpleNamespace(run=lambda: sent.append(char)),
    ))
    monkeypatch.setitem(sys.modules, "pyautogui", SimpleNamespace(
        press=lambda key, **kwargs: sent.append(key),
    ) if has_pyautogui else None)
    with fake_pywinauto_desktop() as registry:
        code = output.read_text(encoding="utf-8")
        if has_pyautogui:
            exec(code, {})
            assert sent == ["山", "tab", "田", "enter"]
        else:
            with pytest.raises(ModuleNotFoundError, match="pyautogui"):
                exec(code, {})
            assert sent == []
            assert [call[0] for call in registry.calls] == ["set_focus"]


def test_generated_gauntlet_rejects_non_text_send_keys_variable(tmp_path):
    source = tmp_path / "flow.txt"
    original = FLOW.read_text(encoding="utf-8")
    source.write_text("SET Name TO 42\n" + original.replace("$'''Yamada'''", "%Name%"), encoding="utf-8")
    output = tmp_path / "converted.py"
    assert main(["--strict", str(source), "-o", str(output)]) == 0
    with fake_pywinauto_desktop() as registry, pytest.raises(TypeError, match="text must be a string"):
        exec(output.read_text(encoding="utf-8"), {})
    assert [call[0] for call in registry.calls] == ["set_focus"]


def test_send_keys_preserves_unicode_spaces_and_sends_one_enter_for_crlf(monkeypatch):
    from truestep_actions import keyboard_actions

    sent = []
    monkeypatch.setattr(keyboard_actions, "sleep", lambda _: None)
    monkeypatch.setitem(sys.modules, "pywinauto.keyboard", SimpleNamespace(
        KeyAction=lambda char: SimpleNamespace(run=lambda: sent.append(char)),
    ))
    monkeypatch.setitem(sys.modules, "pyautogui", SimpleNamespace(
        press=lambda key, **kwargs: sent.append(key),
    ))
    keyboard_actions.send_text("山\u00a0田\r\n山\u3000田", interval=0.01)
    assert sent == ["山", "\u00a0", "田", "enter", "山", "\u3000", "田"]


@pytest.mark.parametrize("outcome", ["found", "missing", "found_after_deadline"])
@pytest.mark.parametrize(
    ("fixture", "input_class", "save_ancestors"),
    [
        ("flow.txt", "Edit", []),
        ("flow-from-designer.txt", "WindowsForms10.EDIT.app.0.141b42a_r8_ad1",
         [{"class_name": "WindowsForms10.Window.8.app.0.141b42a_r8_ad1"}]),
    ],
    ids=["handwritten", "designer"],
)
def test_generated_gauntlet_waits_before_saving(
    tmp_path, monkeypatch, outcome, fixture, input_class, save_ancestors,
):
    from pywinauto.timings import TimeoutError as UiTimeoutError
    from truestep_actions import ui_selector_actions

    output = tmp_path / "converted.py"
    assert main(["--strict", str(FLOW.with_name(fixture)), "-o", str(output)]) == 0
    source = output.read_text(encoding="utf-8")
    assert "# TODO" not in source

    window = {"title": "Gauntlet"}
    save_path = [window, *save_ancestors, {"title": "保存"}]
    save_button = [*save_path[:-1], {**save_path[-1], "control_type": "Button"}]
    registry = FakeRegistry()
    registry.register_descendant(*save_path[:-1], {**save_path[-1], "control_type": "Text"})
    assert registry.exists(save_path)
    if outcome != "missing":
        registry.register_descendant(*save_button)
    monkeypatch.setitem(
        sys.modules, "pyautogui",
        SimpleNamespace(typewrite=lambda value, **kwargs: registry.record(
            "typewrite", [], {"value": value, **kwargs}
        )),
    )
    original_wait = FakeControl.wait
    now = 0.0
    monkeypatch.setattr(ui_selector_actions, "monotonic", lambda: now)

    def wait(control, criteria, timeout=None):
        nonlocal now
        wrapper = original_wait(control, criteria, timeout)
        if not control.exists(timeout=0):
            raise TimeoutError("save button did not appear")
        if outcome == "found_after_deadline":
            now = 5.1
        return wrapper

    monkeypatch.setattr(FakeControl, "wait", wait)
    with fake_pywinauto_desktop(registry):
        code = compile(source, str(output), "exec")
        if outcome == "found":
            exec(code, {})
        elif outcome == "found_after_deadline":
            with pytest.raises(UiTimeoutError, match="PAD UI wait timed out"):
                exec(code, {})
        else:
            with pytest.raises(TimeoutError, match="save button did not appear"):
                exec(code, {})

    expected = [
        ("set_focus", [window, {"class_name": input_class, "control_type": "Edit"}], {}),
        ("typewrite", [], {"value": "Yamada", "interval": 0.01}),
        ("wait", save_button, {"criteria": "visible", "timeout": 5}),
    ]
    if outcome == "found":
        expected.append(("invoke", save_button, {}))
    assert registry.calls == expected


@pytest.mark.parametrize(
    ("operation", "selector_count", "extra_attribute"),
    [
        ("EqualTo", 1, None),
        ("NotEqualTo", 1, None),
        ("EqualTo", 2, None),
        ("EqualTo", 1, ("Ordinal", 2)),
        ("EqualTo", 1, ("Id", "otherName")),
        ("EqualTo", 1, ("Class", "%class%")),
        ("EqualTo", 1, ("CustomValue", ":unknown")),
        ("EqualTo", 1, ("Ignore", "false")),
        ("EqualTo", 1, ("ElementIgnore", True)),
        ("EqualTo", 1, ("SelectorIgnore", True)),
        ("EqualTo", 1, ("IsImageBased", True)),
        ("EqualTo", 1, ("CustomSelector", ":unsupported")),
        ("EqualTo", 1, ("Properties", [{"Name": "AdditionalCriterion", "Value": "other"}])),
        ("EqualTo", 1, ("IsOrdinal", True)),
        ("EqualTo", 1, ("IsDisabledAttribute", True)),
    ],
)
def test_generated_gauntlet_respects_input_automation_id(
    tmp_path, monkeypatch, operation, selector_count, extra_attribute,
):
    marker = "# [ControlRepository][PowerAutomateDesktop]"
    actions, trailer = FLOW.read_text(encoding="utf-8").split(marker)
    metadata = json.loads(trailer)
    symbol = metadata["ControlRepositorySymbols"][0]
    repository = json.loads(symbol["Repository"])
    name_field = repository["Screens"][0]["Controls"][0]
    name_field["Selectors"][0]["Elements"][0]["Attributes"] = [
        {"Name": "Id", "Operation": operation, "Value": "txtName", "Ignore": False},
    ]
    if extra_attribute is not None:
        attr_name, value = extra_attribute
        element = name_field["Selectors"][0]["Elements"][0]
        if attr_name == "CustomValue":
            element["CustomValue"] = value
        elif attr_name == "ElementIgnore":
            element["Ignore"] = value
        elif attr_name == "SelectorIgnore":
            name_field["Selectors"][0]["Ignore"] = value
        elif attr_name in {"IsImageBased", "CustomSelector", "Properties"}:
            name_field["Selectors"][0][attr_name] = value
        elif attr_name in {"IsOrdinal", "IsDisabledAttribute"}:
            element["Attributes"][0][attr_name] = value
        elif attr_name == "Ignore":
            element["Attributes"].append(
                {"Name": "Class", "Value": "OtherEdit", "Operation": "EqualTo", "Ignore": value},
            )
        else:
            element["Attributes"].append(
                {"Name": attr_name, "Value": value, "Operation": "EqualTo", "Ignore": False},
            )
    if selector_count == 2:
        alternative = deepcopy(name_field["Selectors"][0])
        alternative["Elements"][0]["Attributes"][0]["Value"] = "otherName"
        name_field["Selectors"].append(alternative)
    symbol["Repository"] = json.dumps(repository)
    source = tmp_path / "flow.txt"
    source.write_text(actions + marker + "\n" + json.dumps(metadata), encoding="utf-8")
    output = tmp_path / "converted.py"

    assert main([str(source), "-o", str(output)]) == 0
    code = output.read_text(encoding="utf-8")
    sent_keys = []
    monkeypatch.setitem(
        sys.modules, "pyautogui",
        SimpleNamespace(typewrite=lambda value, **kwargs: sent_keys.append(value)),
    )
    registry = FakeRegistry()
    compiled = compile(code, str(output), "exec")
    if operation == "EqualTo" and selector_count == 1 and extra_attribute is None:
        assert ".child_window(auto_id='txtName', control_type='Edit').set_focus()" in code
        window = {"title": "Gauntlet"}
        decoy = {"auto_id": "txtName", "control_type": "Text"}
        edit = {"auto_id": "txtName", "control_type": "Edit"}
        registry.register_descendant(window, decoy)
        original_focus = FakeControl.set_focus

        def focus(control):
            control.wrapper_object()
            original_focus(control)

        monkeypatch.setattr(FakeControl, "set_focus", focus)
        with fake_pywinauto_desktop(registry):
            with pytest.raises(FakeElementNotFoundError):
                exec(compiled, {})
            assert sent_keys == []
            assert registry.calls == []
            registry.register_descendant(window, edit)
            exec(compiled, {})
        assert sent_keys == ["Yamada"]
        assert registry.calls[0] == ("set_focus", [window, edit], {})
    else:
        assert ".set_focus()" not in code
        assert "# TODO" in code
        with fake_pywinauto_desktop(registry):
            with pytest.raises(NotImplementedError, match="Could not convert PAD UI focus action"):
                exec(compiled, {})
        assert sent_keys == []
        assert registry.calls == []


@pytest.mark.parametrize("target", ["Save button", "Name field"])
def test_generated_gauntlet_simulates_click_on_button(tmp_path, monkeypatch, target):
    source = tmp_path / "flow.txt"
    designer_source = FLOW.with_name("flow-from-designer.txt").read_text(encoding="utf-8")
    actions, marker, repository = designer_source.partition("# [ControlRepository][PowerAutomateDesktop]")
    actions = "\n".join(
        f"UIAutomation.Click.SimulateClick Element: appmask['Gauntlet']['{target}']"
        if line.startswith("UIAutomation.PressButton ") else line
        for line in actions.splitlines()
    )
    source.write_text(actions + "\n" + marker + repository, encoding="utf-8")
    output = tmp_path / "converted.py"
    assert main([str(source), "-o", str(output)]) == 0
    monkeypatch.setitem(sys.modules, "pyautogui", SimpleNamespace(typewrite=lambda *args, **kwargs: None))
    with fake_pywinauto_desktop() as registry:
        code = output.read_text(encoding="utf-8")
        if target == "Save button":
            exec(code, {})
            assert [call[0] for call in registry.calls] == ["set_focus", "wait", "invoke"]
            assert registry.calls[-1][1][-1] == {"title": "保存", "control_type": "Button"}
        else:
            with pytest.raises(NotImplementedError, match="Could not convert PAD UI click action"):
                exec(code, {})
            assert [call[0] for call in registry.calls] == ["set_focus", "wait"]


def test_generated_gauntlet_stops_before_save_if_wait_cannot_be_converted(tmp_path, monkeypatch):
    source = tmp_path / "flow.txt"
    dsl = FLOW.read_text(encoding="utf-8")
    # Leave the save action's selector intact so it would run if the wait were skipped.
    source.write_text(
        dsl.replace(
            "Element: appmask['Gauntlet']['Save button']",
            "Element: appmask['Gauntlet']['Missing wait target']",
        ),
        encoding="utf-8",
    )
    output = tmp_path / "converted.py"
    assert main([str(source), "-o", str(output)]) == 0

    registry = FakeRegistry()
    monkeypatch.setitem(sys.modules, "pyautogui", SimpleNamespace(typewrite=lambda *args, **kwargs: None))
    code = compile(output.read_text(encoding="utf-8"), str(output), "exec")
    with fake_pywinauto_desktop(registry):
        with pytest.raises(NotImplementedError, match="Could not convert PAD UI wait"):
            exec(code, {})
    assert [call[0] for call in registry.calls] == ["set_focus"]


@pytest.mark.parametrize(
    ("source_value", "unsupported_value"),
    [
        ("Button: appmask['Gauntlet']['Save button']", "Button: appmask['Gauntlet']['Missing button']"),
        ("Simulate: False", "Simulate: 1"),
    ],
)
def test_generated_gauntlet_reports_unconverted_save(
    tmp_path, monkeypatch, source_value, unsupported_value,
):
    source = tmp_path / "flow.txt"
    dsl = FLOW.read_text(encoding="utf-8")
    source.write_text(dsl.replace(source_value, unsupported_value), encoding="utf-8")
    output = tmp_path / "converted.py"
    assert main([str(source), "-o", str(output)]) == 0

    registry = FakeRegistry()
    monkeypatch.setitem(sys.modules, "pyautogui", SimpleNamespace(typewrite=lambda *args, **kwargs: None))
    code = compile(output.read_text(encoding="utf-8"), str(output), "exec")
    with fake_pywinauto_desktop(registry):
        with pytest.raises(NotImplementedError, match="Could not convert PAD UI button action"):
            exec(code, {})
    assert [call[0] for call in registry.calls] == ["set_focus", "wait"]

@pytest.mark.parametrize(
    ("value", "method"), [("True", "click_input"), ("False", "invoke"), ("1", None)],
)
def test_generated_gauntlet_uses_runtime_simulate_value(tmp_path, monkeypatch, value, method):
    source = tmp_path / "flow.txt"
    dsl = FLOW.read_text(encoding="utf-8").replace("Simulate: False", "Simulate: %ShouldSimulate%")
    source.write_text(f"SET ShouldSimulate TO {value}\n" + dsl, encoding="utf-8")
    output = tmp_path / "converted.py"
    assert main([str(source), "-o", str(output)]) == 0

    registry = FakeRegistry()
    monkeypatch.setitem(sys.modules, "pyautogui", SimpleNamespace(typewrite=lambda *args, **kwargs: None))
    code = compile(output.read_text(encoding="utf-8"), str(output), "exec")
    with fake_pywinauto_desktop(registry):
        if method is None:
            with pytest.raises(TypeError, match="Simulate must be a boolean"):
                exec(code, {})
        else:
            exec(code, {})
    expected = ["set_focus", "wait"]
    if method is not None:
        expected.append(method)
    assert [call[0] for call in registry.calls] == expected


def test_generated_gauntlet_expands_dynamic_button_name(tmp_path, monkeypatch):
    from truestep_actions import ui_selector_actions

    monkeypatch.setattr(ui_selector_actions, "monotonic", lambda: 0.0)
    marker = "# [ControlRepository][PowerAutomateDesktop]"
    actions, trailer = FLOW.read_text(encoding="utf-8").split(marker)
    metadata = json.loads(trailer)
    symbol = metadata["ControlRepositorySymbols"][0]
    repository = json.loads(symbol["Repository"])
    save_button = repository["Screens"][0]["Controls"][1]
    save_button["Selectors"][0]["Elements"][0]["Attributes"][0]["Value"] = "%ButtonName%"
    symbol["Repository"] = json.dumps(repository)
    source = tmp_path / "flow.txt"
    source.write_text(
        "SET ButtonName TO $'''保存'''\n" + actions + marker + "\n" + json.dumps(metadata),
        encoding="utf-8",
    )
    output = tmp_path / "converted.py"
    assert main([str(source), "-o", str(output)]) == 0

    registry = FakeRegistry()
    monkeypatch.setitem(sys.modules, "pyautogui", SimpleNamespace(typewrite=lambda *args, **kwargs: None))
    code = compile(output.read_text(encoding="utf-8"), str(output), "exec")
    with fake_pywinauto_desktop(registry):
        exec(code, {})
    button = [{"title": "Gauntlet"}, {"title": "保存", "control_type": "Button"}]
    assert registry.calls[-2:] == [
        ("wait", button, {"criteria": "visible", "timeout": 5}),
        ("invoke", button, {}),
    ]


@pytest.mark.parametrize("include_title", [False, True])
def test_generated_gauntlet_matches_process_window_selector(tmp_path, monkeypatch, include_title):
    from truestep_actions import ui_selector_actions

    marker = "# [ControlRepository][PowerAutomateDesktop]"
    actions, trailer = FLOW.read_text(encoding="utf-8").split(marker)
    metadata = json.loads(trailer)
    symbol = metadata["ControlRepositorySymbols"][0]
    repository = json.loads(symbol["Repository"])
    element = repository["Screens"][0]["Selectors"][0]["Elements"][0]
    if not include_title:
        element["Attributes"].clear()
    element["Attributes"].append(
        {"Name": "Process", "Operation": "EqualTo", "Value": "Gauntlet", "Ignore": False},
    )
    symbol["Repository"] = json.dumps(repository)
    source = tmp_path / "flow.txt"
    source.write_text(actions + marker + "\n" + json.dumps(metadata), encoding="utf-8")
    output = tmp_path / "converted.py"
    assert main([str(source), "-o", str(output)]) == 0

    registry = FakeRegistry()
    monkeypatch.setitem(sys.modules, "pyautogui", SimpleNamespace(typewrite=lambda *args, **kwargs: None))
    def fake_process(pid):
        if pid == 33:
            raise ui_selector_actions.psutil.NoSuchProcess(pid)
        return SimpleNamespace(name=lambda: {31: "GAUNTLET.EXE", 32: "Notepad.exe"}[pid])

    monkeypatch.setattr(ui_selector_actions.psutil, "Process", fake_process)
    with fake_pywinauto_desktop(registry):
        exec(compile(output.read_text(encoding="utf-8"), str(output), "exec"), {})
    assert [call[0] for call in registry.calls] == ["set_focus", "wait", "invoke"]
    for _, path, _ in registry.calls:
        assert path[0].get("title") == ("Gauntlet" if include_title else None)
        predicate = path[0]["predicate_func"]
        assert predicate(SimpleNamespace(process_id=31))
        assert not predicate(SimpleNamespace(process_id=32))
        assert not predicate(SimpleNamespace(process_id=33))


@pytest.mark.parametrize("target_exists", [False, True])
@pytest.mark.parametrize(
    ("element", "criteria", "control_type"),
    [
        ("Save button", {"title": "保存"}, "Button"),
        ("Name field", {"class_name": "Edit"}, "Edit"),
    ],
)
@pytest.mark.parametrize(("selector", "expected_when_missing"), [
    ("WindowContainsElement", False),
    ("WindowDoesNotContainElement", True),
    ("WindowContainsElementInState State: UIAutomation.State.Enabled", False),
])
def test_gauntlet_content_condition_excludes_wrong_control_type(
    tmp_path, target_exists, selector, expected_when_missing, element, criteria, control_type,
):
    marker = "# [ControlRepository][PowerAutomateDesktop]"
    _, repository = FLOW.read_text(encoding="utf-8").split(marker)
    text = (
        "SET Matched TO False\n"
        f"IF (UIAutomation.IfWindowContains.{selector} Element: appmask['Gauntlet']['{element}']) THEN\n"
        "    SET Matched TO True\n"
        f"END\n{marker}{repository}"
    )
    source = tmp_path / "flow.txt"
    source.write_text(text, encoding="utf-8")
    output = tmp_path / "converted.py"
    assert main(["--strict", str(source), "-o", str(output)]) == 0
    with fake_pywinauto_desktop() as registry:
        window = {"title": "Gauntlet"}
        registry.register_window(**window)
        registry.register_descendant(window, {**criteria, "control_type": "Text"})
        if target_exists:
            registry.register_descendant(window, {**criteria, "control_type": control_type})
        namespace = {}
        exec(output.read_text(encoding="utf-8"), namespace)
    assert namespace["Matched"] is (target_exists != expected_when_missing)


@pytest.mark.parametrize("declared_count", [2, True])
def test_check_rejects_invalid_gauntlet_selector_count(tmp_path, capsys, declared_count):
    marker = "# [ControlRepository][PowerAutomateDesktop]"
    actions, trailer = FLOW.with_name("flow-from-designer.txt").read_text(encoding="utf-8").split(marker)
    metadata = json.loads(trailer)
    symbol = metadata["ControlRepositorySymbols"][0]
    repository = json.loads(symbol["Repository"])
    repository["Screens"][0]["Controls"][0]["SelectorCount"] = declared_count
    symbol["Repository"] = json.dumps(repository)
    source = tmp_path / "flow.txt"
    source.write_text(actions + marker + "\n" + json.dumps(metadata), encoding="utf-8")

    assert main(["--check", str(source)]) == 1
    report = capsys.readouterr()
    assert "ControlRepository.SelectorCount" in report.err
    assert report.out == ""


@pytest.mark.parametrize("scope", ["window", "element"])
def test_check_rejects_unsupported_gauntlet_selector_protocol(tmp_path, capsys, scope):
    marker = "# [ControlRepository][PowerAutomateDesktop]"
    actions, trailer = FLOW.with_name("flow-from-designer.txt").read_text(encoding="utf-8").split(marker)
    metadata = json.loads(trailer)
    symbol = metadata["ControlRepositorySymbols"][0]
    repository = json.loads(symbol["Repository"])
    screen = repository["Screens"][0]
    entry = screen if scope == "window" else screen["Controls"][0]
    entry["AutomationProtocol"] = "unsupported"
    symbol["Repository"] = json.dumps(repository)
    source = tmp_path / "flow.txt"
    source.write_text(actions + marker + "\n" + json.dumps(metadata), encoding="utf-8")

    output = tmp_path / "converted.py"
    assert main(["--strict", str(source), "-o", str(output)]) == 1
    assert "UIAutomation.FocusTextField" in capsys.readouterr().err
    assert not output.exists()


def test_check_rejects_ambiguous_gauntlet_window_without_second_selector(tmp_path, capsys):
    marker = "# [ControlRepository][PowerAutomateDesktop]"
    actions, trailer = FLOW.read_text(encoding="utf-8").split(marker)
    metadata = json.loads(trailer)
    symbol = metadata["ControlRepositorySymbols"][0]
    repository = json.loads(symbol["Repository"])
    repository["Screens"].append({"Name": "Gauntlet"})
    symbol["Repository"] = json.dumps(repository)
    source = tmp_path / "flow.txt"
    source.write_text(actions + marker + "\n" + json.dumps(metadata), encoding="utf-8")

    assert main(["--check", str(source)]) == 1
    assert "UIAutomation.FocusTextField" in capsys.readouterr().err


def test_generated_focus_uses_control_under_requested_window(tmp_path) -> None:
    marker = "# [ControlRepository][PowerAutomateDesktop]"
    actions, trailer = FLOW.read_text(encoding="utf-8").split(marker)
    metadata = json.loads(trailer)
    symbol = metadata["ControlRepositorySymbols"][0]
    repository = json.loads(symbol["Repository"])
    other_window = deepcopy(repository["Screens"][0])
    other_window["Name"] = "Other window"
    other_window["Selectors"][0]["Elements"][0]["Attributes"][0]["Value"] = "Other window"
    other_field = other_window["Controls"][0]
    other_field["Selectors"][0]["Elements"][0]["Attributes"][0]["Value"] = "OtherEdit"
    repository["Screens"].append(other_window)
    symbol["Repository"] = json.dumps(repository)
    source = tmp_path / "input.txt"
    source.write_text(
        actions + actions.splitlines()[0].replace("['Gauntlet']", "['Other window']") + "\n"
        + marker + "\n" + json.dumps(metadata),
        encoding="utf-8",
    )
    output = tmp_path / "out.py"

    assert main(["--strict", str(source), "-o", str(output)]) == 0
    focus_lines = [
        line for line in output.read_text(encoding="utf-8").splitlines()
        if line.endswith(".set_focus()")
    ]
    assert focus_lines == [
        """Desktop(backend="uia").window(title='Gauntlet').child_window(class_name='Edit', control_type='Edit').set_focus()""",
        """Desktop(backend="uia").window(title='Other window').child_window(class_name='OtherEdit', control_type='Edit').set_focus()""",
    ]


@pytest.mark.parametrize("timeout", ["Delay", "%Delay%"])
def test_generated_gauntlet_uses_runtime_wait_duration(tmp_path, monkeypatch, timeout) -> None:
    from truestep_actions import ui_selector_actions

    monkeypatch.setattr(ui_selector_actions, "monotonic", lambda: 0.0)
    source = tmp_path / "flow.txt"
    dsl = FLOW.read_text(encoding="utf-8").replace("FOR 5", f"FOR {timeout}")
    source.write_text("SET Delay TO 2.5\n" + dsl, encoding="utf-8")
    output = tmp_path / "converted.py"
    assert main(["--strict", str(source), "-o", str(output)]) == 0

    registry = FakeRegistry()
    monkeypatch.setitem(sys.modules, "pyautogui", SimpleNamespace(typewrite=lambda *args, **kwargs: None))
    with fake_pywinauto_desktop(registry):
        exec(compile(output.read_text(encoding="utf-8"), str(output), "exec"), {})
    button = [{"title": "Gauntlet"}, {"title": "保存", "control_type": "Button"}]
    assert registry.calls[-2:] == [
        ("wait", button, {"criteria": "visible", "timeout": 2.5}),
        ("invoke", button, {}),
    ]


@pytest.mark.parametrize("value", ["-1", "True", "$'''five'''", "1" + "0" * 400])
def test_generated_gauntlet_rejects_invalid_runtime_wait_duration(tmp_path, monkeypatch, value) -> None:
    source = tmp_path / "flow.txt"
    dsl = FLOW.read_text(encoding="utf-8").replace("FOR 5", "FOR %Delay%")
    source.write_text(f"SET Delay TO {value}\n" + dsl, encoding="utf-8")
    output = tmp_path / "converted.py"
    assert main(["--strict", str(source), "-o", str(output)]) == 0

    registry = FakeRegistry()
    monkeypatch.setitem(sys.modules, "pyautogui", SimpleNamespace(typewrite=lambda *args, **kwargs: None))
    with fake_pywinauto_desktop(registry):
        with pytest.raises(ValueError, match="finite, nonnegative number"):
            exec(compile(output.read_text(encoding="utf-8"), str(output), "exec"), {})
    assert [call[0] for call in registry.calls] == ["set_focus"]


@pytest.mark.parametrize("duration", ["-1", "1" + "0" * 400])
def test_check_rejects_invalid_literal_wait_duration(tmp_path, capsys, duration) -> None:
    source = tmp_path / "flow.txt"
    source.write_text(FLOW.read_text(encoding="utf-8").replace("FOR 5", f"FOR {duration}"), encoding="utf-8")

    assert main(["--check", str(source)]) == 1
    assert "finite, nonnegative number" in capsys.readouterr().err


@pytest.mark.parametrize("timeout", [float("nan"), float("inf"), -1, True, 10**400])
def test_pad_ui_wait_rejects_invalid_duration_before_polling(monkeypatch, timeout):
    from truestep_actions import ui_selector_actions

    def unexpected_probe(*_args, **_kwargs):
        pytest.fail("invalid duration reached a UIA probe")

    selector = SimpleNamespace(exists=unexpected_probe, wait=unexpected_probe, wrapper_object=unexpected_probe)
    monkeypatch.setattr(ui_selector_actions, "window_content_matches", unexpected_probe)
    monkeypatch.setattr(ui_selector_actions, "window_text_matches", unexpected_probe)
    calls = (
        lambda: ui_selector_actions.wait_for_selector(selector, "exists", desired=True, timeout=timeout),
        lambda: ui_selector_actions.wait_for_enabled_state(selector, enabled=True, timeout=timeout),
        lambda: ui_selector_actions.bind_window(selector, timeout=timeout),
        lambda: ui_selector_actions.wait_for_window_element(selector, selector, present=True, timeout=timeout),
        lambda: ui_selector_actions.wait_for_window_text(selector, "保存", present=True, timeout=timeout),
    )
    with fake_pywinauto_desktop():
        for call in calls:
            with pytest.raises(ValueError, match="finite, nonnegative"):
                call()


@pytest.mark.parametrize("desired", [True, False])
@pytest.mark.parametrize("present", [True, False])
def test_zero_presence_wait_probes_once_without_resolving_wrapper(monkeypatch, desired, present):
    from truestep_actions.ui_selector_actions import wait_for_selector

    probes = []

    def exists(*, timeout, retry_interval):
        probes.append((timeout, retry_interval))
        return present

    monkeypatch.setitem(sys.modules, "pywinauto.timings", SimpleNamespace(TimeoutError=TimeoutError))
    selector = SimpleNamespace(exists=exists)
    if present == desired:
        wait_for_selector(selector, "exists", desired=desired, timeout=0)
    else:
        with pytest.raises(TimeoutError, match="PAD UI wait timed out"):
            wait_for_selector(selector, "exists", desired=desired, timeout=0)
    assert probes == [(0, 0)]


@pytest.mark.parametrize("present", [True, False])
@pytest.mark.parametrize("enabled", [True, False])
def test_zero_state_wait_distinguishes_missing_and_disabled(present, enabled):
    from pywinauto.timings import TimeoutError as UiTimeoutError
    from truestep_actions.ui_selector_actions import wait_for_enabled_state

    calls = []

    def exists(*, timeout, retry_interval):
        assert (timeout, retry_interval) == (0, 0)
        calls.append("exists")
        return present

    def wrapper_object():
        calls.append("resolve")
        return SimpleNamespace(is_enabled=lambda: False)

    selector = SimpleNamespace(exists=exists, wrapper_object=wrapper_object)
    with fake_pywinauto_desktop():
        if present and not enabled:
            wait_for_enabled_state(selector, enabled=enabled, timeout=0)
        else:
            with pytest.raises(UiTimeoutError):
                wait_for_enabled_state(selector, enabled=enabled, timeout=0)
    assert calls == (["exists", "resolve"] if present else ["exists"])


@pytest.mark.parametrize("desired", [True, False])
@pytest.mark.parametrize("active", [True, False])
def test_zero_focus_state_wait_probes_once_without_resolving_wrapper(monkeypatch, desired, active):
    from truestep_actions.ui_selector_actions import wait_for_selector

    probes = []

    def wait_not(criterion, *, timeout, retry_interval):
        probes.append((criterion, timeout, retry_interval))
        if active:
            raise TimeoutError

    monkeypatch.setitem(sys.modules, "pywinauto.timings", SimpleNamespace(TimeoutError=TimeoutError))
    selector = SimpleNamespace(wait_not=wait_not)
    if active == desired:
        wait_for_selector(selector, "active", desired=desired, timeout=0)
    else:
        with pytest.raises(TimeoutError, match="PAD UI wait timed out"):
            wait_for_selector(selector, "active", desired=desired, timeout=0)
    assert probes == [("active", 0, 0)]


@pytest.mark.parametrize("enabled", [True, False])
def test_state_check_rejects_destroyed_window_even_if_state_matches(monkeypatch, enabled):
    from truestep_actions.ui_selector_actions import element_has_enabled_state

    def is_enabled():
        handles.remove(50)
        return enabled

    handles = {50}
    monkeypatch.setitem(sys.modules, "win32gui", SimpleNamespace(IsWindow=handles.__contains__))
    wrapper = SimpleNamespace(handle=50, is_enabled=is_enabled)
    selector = SimpleNamespace(exists=lambda **_: True, wrapper_object=lambda: wrapper)
    with fake_pywinauto_desktop():
        assert element_has_enabled_state(selector, enabled=enabled) is False


@pytest.mark.parametrize("destroyed", [False, True])
def test_state_check_only_retries_access_denied_for_destroyed_window(monkeypatch, destroyed):
    from truestep_actions.ui_selector_actions import element_has_enabled_state

    alive = True

    def is_enabled():
        nonlocal alive
        alive = not destroyed
        error = RuntimeError("UIA access denied")
        error.hresult = -2147024891
        raise error

    monkeypatch.setitem(sys.modules, "win32gui", SimpleNamespace(IsWindow=lambda handle: alive))
    wrapper = SimpleNamespace(handle=50, is_enabled=is_enabled)
    selector = SimpleNamespace(exists=lambda **_: True, wrapper_object=lambda: wrapper)
    with fake_pywinauto_desktop():
        if destroyed:
            assert element_has_enabled_state(selector, enabled=True) is False
        else:
            with pytest.raises(RuntimeError, match="UIA access denied"):
                element_has_enabled_state(selector, enabled=True)


@pytest.mark.parametrize("enabled", [True, False])
@pytest.mark.parametrize(
    "outcome",
    ["matched", "stale_then_matched", "never_matched", "matched_after_deadline", "found_after_deadline"],
)
def test_generated_gauntlet_waits_for_existing_button_state(
    tmp_path, monkeypatch, enabled, outcome,
) -> None:
    source = tmp_path / "flow.txt"
    state = "Enabled" if enabled else "Disabled"
    dsl = FLOW.read_text(encoding="utf-8").replace(
        "WindowToContainElement Element:",
        f"WindowToContainElementInState State: UIAutomation.State.{state} Element:",
    )
    source.write_text(dsl, encoding="utf-8")
    output = tmp_path / "converted.py"
    assert main(["--strict", str(source), "-o", str(output)]) == 0

    registry = FakeRegistry()
    from truestep_actions import ui_selector_actions

    now = 0.0
    monkeypatch.setattr(ui_selector_actions, "monotonic", lambda: now)
    sleeps = []

    def sleep(delay):
        nonlocal now
        sleeps.append(delay)
        now += delay

    monkeypatch.setattr(ui_selector_actions, "sleep", sleep)
    observed = iter([not enabled, enabled if outcome != "never_matched" else not enabled])

    def is_enabled():
        nonlocal now
        value = next(observed)
        if outcome == "stale_then_matched" and value != enabled:
            error = RuntimeError("UIA element disappeared")
            error.hresult = -2147220991
            raise error
        if value == enabled and outcome == "matched_after_deadline":
            now = 5.1
        if outcome == "never_matched" and len(sleeps) == 2:
            now = 4.99
        return value

    def wrapper_object(self):
        assert now < 5, "do not resolve the wrapper after the deadline"
        return SimpleNamespace(is_enabled=is_enabled)

    existence = iter([False, True, True])

    def exists(self, *, timeout, retry_interval):
        nonlocal now
        assert (timeout, retry_interval) == (0, 0)
        if len(self._full_path()) == 1:
            return True
        found = next(existence)
        if found and outcome == "found_after_deadline":
            now = 5.1
        return found

    monkeypatch.setattr(FakeControl, "wrapper_object", wrapper_object)
    monkeypatch.setattr(FakeControl, "exists", exists)

    monkeypatch.setitem(sys.modules, "pywinauto.timings", SimpleNamespace(TimeoutError=TimeoutError))
    monkeypatch.setitem(sys.modules, "pywinauto.findwindows", SimpleNamespace(
        ElementNotFoundError=LookupError,
    ))
    monkeypatch.setitem(sys.modules, "pyautogui", SimpleNamespace(typewrite=lambda *args, **kwargs: None))
    code = compile(output.read_text(encoding="utf-8"), str(output), "exec")
    with fake_pywinauto_desktop(registry):
        if outcome in ("matched", "stale_then_matched"):
            exec(code, {})
        else:
            with pytest.raises(TimeoutError, match="PAD UI wait timed out"):
                exec(code, {})
    if outcome == "never_matched":
        assert sleeps == pytest.approx([0.05, 0.05, 0.01])
    assert [call[0] for call in registry.calls] == (
        ["set_focus", "invoke"] if outcome in ("matched", "stale_then_matched") else ["set_focus"]
    )


@pytest.mark.parametrize("access_denied", [False, True])
def test_enabled_state_wait_does_not_check_handle_after_deadline(monkeypatch, access_denied):
    from truestep_actions import ui_selector_actions as ui

    clock = 0

    def is_enabled():
        nonlocal clock
        clock = 1
        if access_denied:
            error = RuntimeError("access denied")
            error.hresult = ui._E_ACCESSDENIED
            raise error
        return True

    def is_window(handle):
        assert handle == 50 and clock < 1
        return True

    wrapper = SimpleNamespace(handle=50, is_enabled=is_enabled)
    selector = SimpleNamespace(exists=lambda **_: True, wrapper_object=lambda: wrapper)
    monkeypatch.setattr(ui, "monotonic", lambda: clock)
    monkeypatch.setitem(sys.modules, "win32gui", SimpleNamespace(IsWindow=is_window))
    with fake_pywinauto_desktop():
        from pywinauto.timings import TimeoutError

        with pytest.raises(TimeoutError, match="enabled state"):
            ui.wait_for_enabled_state(selector, enabled=True, timeout=1)


@pytest.mark.parametrize(("appears_at", "expected"), [(0.25, True), (6.1, False)])
def test_deferred_window_condition_respects_search_budget(monkeypatch, appears_at, expected):
    from truestep_actions import ui_selector_actions

    clock = 0.0
    probes = []

    def sleep(seconds):
        nonlocal clock
        clock += seconds

    def exists(*, timeout, retry_interval):
        assert (timeout, retry_interval) == (0, 0)
        probes.append(clock)
        return clock >= appears_at

    monkeypatch.setattr(ui_selector_actions, "monotonic", lambda: clock)
    monkeypatch.setattr(ui_selector_actions, "sleep", sleep)
    with fake_pywinauto_desktop():
        assert ui_selector_actions.window_exists_after_search(SimpleNamespace(exists=exists)) is expected

    assert probes[:3] == pytest.approx([0, 0.1, 0.2])
    if expected:
        assert clock == pytest.approx(0.3)
    else:
        assert probes[-1] <= 6 < clock <= 6.1 + 1e-9


@pytest.mark.parametrize("provider_result", [False, True])
def test_deferred_window_condition_uses_result_of_in_flight_probe(monkeypatch, provider_result):
    from truestep_actions import ui_selector_actions

    clock = 0.0

    def resolve(_):
        nonlocal clock
        assert clock == 0.0
        clock = 6.2
        return provider_result

    monkeypatch.setattr(ui_selector_actions, "monotonic", lambda: clock)
    monkeypatch.setattr(ui_selector_actions, "element_exists", resolve)

    assert ui_selector_actions.window_exists_after_search(object()) is provider_result
    assert clock == 6.2


@pytest.mark.parametrize("kind", ["content", "text"])
def test_deferred_parent_search_respects_callers_deadline(monkeypatch, kind):
    from truestep_actions import ui_selector_actions as ui

    clock = 0.0
    probes = []

    def sleep(seconds):
        nonlocal clock
        clock += seconds

    def resolve(*_args, **_kwargs):
        probes.append(clock)
        return None

    class WindowSpecification:
        def __resolve_control(self):
            pytest.fail("lookup must go through the resolver adapter")

    monkeypatch.setattr(ui, "monotonic", lambda: clock)
    monkeypatch.setattr(ui, "sleep", sleep)
    monkeypatch.setattr(ui, "_resolve_without_retry", resolve)
    window = WindowSpecification()
    check = ui.window_content_matches if kind == "content" else ui.window_text_matches
    assert not check(window, "unused", instant_check=False, deadline=0.25)
    assert probes == pytest.approx([0, 0.1, 0.2])
    assert clock == pytest.approx(0.25)


@pytest.mark.parametrize(("initial_foreground", "next_foreground", "expected"), [(42, 99, True), (99, 42, False)])
def test_deferred_focus_uses_foreground_captured_before_search(monkeypatch, initial_foreground, next_foreground, expected):
    from truestep_actions import ui_selector_actions

    clock = 0.0
    foreground = initial_foreground
    reads = []

    def read_foreground():
        reads.append(foreground)
        return foreground

    def resolve():
        if clock == 0:
            raise FakeElementNotFoundError("window not yet visible")
        return SimpleNamespace(handle=42)

    def sleep(seconds):
        nonlocal clock, foreground
        clock += seconds
        foreground = next_foreground

    monkeypatch.setattr(ui_selector_actions, "monotonic", lambda: clock)
    monkeypatch.setattr(ui_selector_actions, "sleep", sleep)
    monkeypatch.setitem(sys.modules, "win32gui", SimpleNamespace(
        GetForegroundWindow=read_foreground,
        IsWindow=lambda hwnd: hwnd == 42,
    ))
    with fake_pywinauto_desktop():
        assert ui_selector_actions.window_matches_initial_foreground(
            SimpleNamespace(wrapper_object=resolve), instant_check=False,
        ) is expected

    assert reads == [initial_foreground]
    assert clock == pytest.approx(0.1)


@pytest.mark.parametrize(("has_parent", "child_visible", "expected"), [
    (False, False, False), (True, False, True), (True, True, False),
])
def test_window_content_negative_requires_parent_and_visible_child(monkeypatch, has_parent, child_visible, expected):
    from truestep_actions import ui_selector_actions

    calls = []

    class WindowSpecification:
        def __init__(self, criteria):
            self.criteria = criteria

        def __resolve_control(self, criteria, *, timeout, retry_interval):
            assert (timeout, retry_interval) == (0, 0)
            calls.append(criteria)
            if len(criteria) == 1:
                if not has_parent:
                    raise FakeElementNotFoundError("missing parent")
                return (SimpleNamespace(handle=42),)
            assert criteria[0]["handle"] == 42
            return (None, SimpleNamespace(handle=0, is_visible=lambda: child_visible))

    monkeypatch.setitem(sys.modules, "win32gui", SimpleNamespace(IsWindow=lambda hwnd: hwnd == 42))
    monkeypatch.setitem(sys.modules, "pywinauto.controls", SimpleNamespace(
        InvalidElement=type("InvalidElement", (Exception,), {}),
        InvalidWindowHandle=type("InvalidWindowHandle", (Exception,), {}),
    ))
    monkeypatch.setitem(sys.modules, "pywinauto.findbestmatch", SimpleNamespace(MatchError=LookupError))
    window = WindowSpecification([{"title": "Gauntlet"}])
    child = WindowSpecification([*window.criteria, {"auto_id": "btnSave"}])

    with fake_pywinauto_desktop():
        assert ui_selector_actions.window_content_matches(
            window, child, instant_check=True, present=False,
        ) is expected
    assert len(calls) == (2 if has_parent else 1)
    assert child.criteria[0] == {"title": "Gauntlet"}


def test_window_is_open_uses_boolean_at_each_evaluation(monkeypatch):
    from truestep_actions import ui_selector_actions

    selector = object()
    calls = []

    def check_once(value):
        calls.append(("instant", value))
        return False

    def search(value):
        calls.append(("deferred", value))
        return True

    monkeypatch.setattr(ui_selector_actions, "element_exists", check_once)
    monkeypatch.setattr(ui_selector_actions, "window_exists_after_search", search)
    assert not ui_selector_actions.window_is_open(selector, instant_check=True)
    assert ui_selector_actions.window_is_open(selector, instant_check=False)
    with pytest.raises(TypeError, match="InstantCheck"):
        ui_selector_actions.window_is_open(selector, instant_check="False")
    assert calls == [("instant", selector), ("deferred", selector)]


@pytest.mark.parametrize(("text", "expected"), [
    ("gaUnTlet", True),
    ("mixed + value 42", True),
    ("mixed.*value", False),
    ("保存", True),
])
def test_window_text_pattern_matches_literal_punctuation_and_flexible_spacing(text, expected):
    from truestep_actions.ui_selector_actions import _window_text_pattern

    assert bool(_window_text_pattern(text).search("Gauntlet\nMiXeD+ Value  42\n保存")) is expected


@pytest.mark.parametrize(("timeout", "match_at", "succeeds"), [
    (0, 0, True), (0, 1, False), (None, 0.1, True), (0.2, 0.1, True), (0.2, 0.2, False),
])
def test_wait_for_window_text_timeout_and_polling(monkeypatch, timeout, match_at, succeeds):
    from truestep_actions import ui_selector_actions

    clock = 0.0
    calls = []

    def probe(window, text, *, instant_check, present, deadline):
        assert (window, text, instant_check, present) == ("window", "保存", True, False)
        calls.append(clock)
        return clock >= match_at

    def sleep(delay):
        nonlocal clock
        clock += delay

    monkeypatch.setattr(ui_selector_actions, "monotonic", lambda: clock)
    monkeypatch.setattr(ui_selector_actions, "sleep", sleep)
    monkeypatch.setattr(ui_selector_actions, "window_text_matches", probe)
    with fake_pywinauto_desktop():
        from pywinauto.timings import TimeoutError

        if succeeds:
            ui_selector_actions.wait_for_window_text("window", "保存", present=False, timeout=timeout)
        else:
            with pytest.raises(TimeoutError, match="window text"):
                ui_selector_actions.wait_for_window_text("window", "保存", present=False, timeout=timeout)
    assert calls[0] == 0
    if timeout == 0:
        assert calls == [0]


def test_wait_for_window_text_refuses_match_returned_after_deadline(monkeypatch):
    from truestep_actions import ui_selector_actions

    clock = 0.0

    def slow_probe(*args, **kwargs):
        nonlocal clock
        assert clock == 0
        clock = 0.25
        return True

    monkeypatch.setattr(ui_selector_actions, "monotonic", lambda: clock)
    monkeypatch.setattr(ui_selector_actions, "window_text_matches", slow_probe)
    with fake_pywinauto_desktop():
        from pywinauto.timings import TimeoutError

        with pytest.raises(TimeoutError, match="window text"):
            ui_selector_actions.wait_for_window_text("window", "保存", present=False, timeout=0.2)


@pytest.mark.parametrize("window", [FakeWrapperObject(), "window"])
def test_window_text_condition_requires_window_specification(window):
    from truestep_actions import ui_selector_actions

    with pytest.raises(TypeError, match="requires a pywinauto WindowSpecification"):
        ui_selector_actions.window_text_matches(window, "保存", instant_check=True)
    with pytest.raises(TypeError, match="requires a pywinauto WindowSpecification"):
        ui_selector_actions.wait_for_window_text(window, "保存", present=True, timeout=0)


@pytest.mark.parametrize("present", [True, False])
@pytest.mark.parametrize("failure", ["closed_after_read", "element_unavailable", "access_denied", "live_access_denied"])
def test_window_text_condition_requires_a_live_snapshot(monkeypatch, present, failure):
    from truestep_actions import ui_selector_actions

    root = object()
    live = True
    error = RuntimeError(failure)
    error.hresult = (
        ui_selector_actions._UIA_E_ELEMENTNOTAVAILABLE if failure == "element_unavailable"
        else ui_selector_actions._E_ACCESSDENIED
    )

    def read_text(wrapper, *, deadline):
        nonlocal live
        assert wrapper is root
        live = failure in ("element_unavailable", "live_access_denied")
        if failure != "closed_after_read":
            raise error
        return ["保存" if present else "Gauntlet"]

    monkeypatch.setattr(ui_selector_actions, "_search_for_window", lambda *_args, **_kwargs: root)
    monkeypatch.setattr(ui_selector_actions, "_window_wrapper_is_live", lambda wrapper: wrapper is root and live)
    monkeypatch.setattr(ui_selector_actions, "_visible_window_text", read_text)

    class WindowSpecification:
        def __resolve_control(self):
            pytest.fail("lookup is stubbed by this test")

    if failure == "live_access_denied":
        with pytest.raises(RuntimeError, match=failure):
            ui_selector_actions.window_text_matches(WindowSpecification(), "保存", instant_check=True, present=present)
    else:
        assert not ui_selector_actions.window_text_matches(
            WindowSpecification(), "保存", instant_check=True, present=present,
        )


@pytest.mark.parametrize(("text", "visible", "expected"), [
    ("か\u3099く", "か \u3099 く", False),
    ("か\u3099く", "か\u3099く", True),
    ("Cafe\u0301", "Cafe \u0301", False),
    ("a\u203fb", "a \u203f b", False),
    ("a²b", "a ² b", True),
    ("aⅠb", "a Ⅰ b", True),
    ("a b", "a\u0085b", True),
    ("a b", "a\x1cb", False),
])
def test_window_text_uses_dotnet_character_classes(text, visible, expected):
    from truestep_actions.ui_selector_actions import _window_text_pattern

    assert bool(_window_text_pattern(text).search(visible)) is expected


@pytest.mark.parametrize("parent_opens", [False, True])
def test_wait_for_missing_element_requires_parent_window(monkeypatch, parent_opens):
    from truestep_actions import ui_selector_actions

    clock = 0.0

    def sleep(seconds):
        nonlocal clock
        clock += seconds

    parent = SimpleNamespace(exists=lambda **_: parent_opens and clock >= 0.1)
    child = SimpleNamespace(exists=lambda **_: False)
    monkeypatch.setattr(ui_selector_actions, "monotonic", lambda: clock)
    monkeypatch.setattr(ui_selector_actions, "sleep", sleep)
    with fake_pywinauto_desktop():
        from pywinauto.timings import TimeoutError

        if parent_opens:
            ui_selector_actions.wait_for_window_without_element(parent, child, timeout=0.3)
            assert clock == pytest.approx(0.1)
        else:
            with pytest.raises(TimeoutError, match="window content"):
                ui_selector_actions.wait_for_window_without_element(parent, child, timeout=0.3)
            assert clock == pytest.approx(0.3)


@pytest.mark.parametrize(("present", "enabled"), [(True, None), (False, None), (True, True)])
@pytest.mark.parametrize("failure", ["parent_closed", "child_stale", "child_closed", "live_access_denied"])
def test_window_content_does_not_use_interrupted_observation(monkeypatch, present, enabled, failure):
    from truestep_actions import ui_selector_actions

    parent = SimpleNamespace(handle=42)
    parent_live = True
    child_live = True

    def check_visibility():
        nonlocal parent_live, child_live
        if failure == "parent_closed":
            parent_live = False
            return present
        if failure == "child_closed":
            child_live = False
        error = RuntimeError(failure)
        error.hresult = (
            ui_selector_actions._UIA_E_ELEMENTNOTAVAILABLE if failure == "child_stale"
            else ui_selector_actions._E_ACCESSDENIED
        )
        raise error

    child = SimpleNamespace(handle=43, is_visible=check_visibility, is_enabled=lambda: pytest.fail("state read after parent closed"))
    monkeypatch.setattr(ui_selector_actions, "_search_for_window", lambda *_args, **_kwargs: parent)
    monkeypatch.setattr(ui_selector_actions, "_resolve_without_retry", lambda *_args, **_kwargs: child)
    monkeypatch.setattr(ui_selector_actions, "_window_wrapper_is_live", lambda wrapper: parent_live if wrapper is parent else child_live)

    class WindowSpecification:
        criteria = [{"title": "Gauntlet"}]

        def __resolve_control(self):
            pytest.fail("lookup is stubbed by this test")

    window, element = WindowSpecification(), WindowSpecification()
    if failure == "live_access_denied":
        with pytest.raises(RuntimeError, match=failure):
            ui_selector_actions.window_content_matches(
                window, element, instant_check=True, present=present, enabled=enabled,
            )
    else:
        assert not ui_selector_actions.window_content_matches(
            window, element, instant_check=True, present=present, enabled=enabled,
        )


@pytest.mark.parametrize("enabled", [True, False])
def test_window_element_state_wait_propagates_the_requested_state(monkeypatch, enabled):
    from truestep_actions import ui_selector_actions as ui

    calls = []

    def content(window, element, *, instant_check, present, enabled, deadline):
        calls.append((window, element, instant_check, present, enabled))
        return True

    monkeypatch.setattr(ui, "window_content_matches", content)
    with fake_pywinauto_desktop():
        ui.wait_for_window_element("window", "child", present=True, enabled=enabled, timeout=0)
    assert calls == [("window", "child", True, True, enabled)]


@pytest.mark.parametrize("expires_after", ["parent lookup", "child handle", "visibility", "enabled", "access denied"])
def test_window_content_wait_stops_issuing_queries_at_deadline(monkeypatch, expires_after):
    from truestep_actions import ui_selector_actions as ui

    clock = 0.0

    def observe(stage):
        nonlocal clock
        assert clock < 5, f"queried {stage} at or after the deadline"
        if stage == expires_after:
            clock = 5
        return True

    class Parent:
        @property
        def handle(self):
            observe("parent handle")
            return 42

    parent = Parent()

    def visibility():
        if expires_after == "access denied":
            observe("access denied")
            error = RuntimeError("access denied")
            error.hresult = ui._E_ACCESSDENIED
            raise error
        return observe("visibility")

    child = SimpleNamespace(is_visible=visibility, is_enabled=lambda: observe("enabled"))
    monkeypatch.setattr(ui, "monotonic", lambda: clock)
    window = None

    def resolve(selector, *_args, **_kwargs):
        observe("parent lookup" if selector is window else "child lookup")
        return parent if selector is window else child

    monkeypatch.setattr(ui, "_resolve_without_retry", resolve)
    monkeypatch.setattr(ui, "_window_wrapper_is_live", lambda obj: observe("child handle" if obj is child else "parent handle"))

    class WindowSpecification:
        criteria = [{"title": "Gauntlet"}]

        def __resolve_control(self):
            pytest.fail("lookup is stubbed by this test")

    window = WindowSpecification()
    with fake_pywinauto_desktop():
        from pywinauto.timings import TimeoutError

        with pytest.raises(TimeoutError, match="window content"):
            ui.wait_for_window_element(window, WindowSpecification(), present=True, timeout=5, enabled=True)
    assert clock == 5


@pytest.mark.parametrize("expires_after", ["lookup", "root_value", "children", "access denied"])
def test_window_text_wait_stops_issuing_queries_at_deadline(monkeypatch, expires_after):
    from truestep_actions import ui_selector_actions as ui

    clock = 0.0
    calls = []

    def advance(stage, result):
        nonlocal clock
        calls.append(stage)
        if expires_after == stage:
            clock = 1.0
        return result

    class Value:
        @property
        def CurrentValue(self):
            if expires_after == "access denied":
                advance("access denied", None)
                error = RuntimeError("access denied")
                error.hresult = ui._E_ACCESSDENIED
                raise error
            return advance("root_value", "Gauntlet")

    child = SimpleNamespace(is_visible=lambda: pytest.fail("child visibility queried after deadline"))
    root = SimpleNamespace(
        element_info=SimpleNamespace(control_type="Window"),
        iface_value=Value(),
        children=lambda: advance("children", [child]),
    )

    class WindowSpecification:
        def __resolve_control(self):
            pytest.fail("lookup must go through the resolver adapter")

    monkeypatch.setattr(ui, "monotonic", lambda: clock)
    monkeypatch.setattr(ui, "_resolve_without_retry", lambda *args, **kwargs: advance("lookup", root))
    def live(_):
        assert clock < 1, "handle queried after deadline"
        return True

    monkeypatch.setattr(ui, "_window_wrapper_is_live", live)
    monkeypatch.setitem(sys.modules, "pywinauto.uia_defines", SimpleNamespace(
        NoPatternInterfaceError=type("NoPatternInterfaceError", (Exception,), {}),
    ))
    with fake_pywinauto_desktop():
        from pywinauto.timings import TimeoutError

        with pytest.raises(TimeoutError, match="window text"):
            ui.wait_for_window_text(WindowSpecification(), "missing", present=False, timeout=1)

    stages = ["lookup", "access denied"] if expires_after == "access denied" else ["lookup", "root_value", "children"]
    assert calls == stages[:stages.index(expires_after) + 1]


@pytest.mark.parametrize("expires_after", ["pattern", "range"])
def test_window_text_does_not_begin_next_text_pattern_query_after_deadline(monkeypatch, expires_after):
    from truestep_actions import ui_selector_actions as ui

    clock = 0
    calls = []

    def query(stage, result):
        nonlocal clock
        assert clock < 1, f"queried {stage} after the deadline"
        calls.append(stage)
        if stage == expires_after:
            clock = 1
        return result

    class TextInterface:
        @property
        def DocumentRange(self):
            return query("range", SimpleNamespace(GetText=lambda _: pytest.fail("read text after the deadline")))

    class Edit:
        element_info = SimpleNamespace(control_type="Edit")

        @property
        def iface_text(self):
            return query("pattern", TextInterface())

    monkeypatch.setattr(ui, "monotonic", lambda: clock)
    monkeypatch.setitem(sys.modules, "pywinauto.uia_defines", SimpleNamespace(
        NoPatternInterfaceError=type("NoPatternInterfaceError", (Exception,), {}),
    ))
    assert list(ui._visible_window_text(Edit(), deadline=1)) == []
    assert calls == (["pattern"] if expires_after == "pattern" else ["pattern", "range"])


def test_gauntlet_replays_shared_baseline():
    command = [sys.executable, str(FLOW.with_name("replay_baseline.py"))]
    replay = subprocess.run(command, capture_output=True, text=True, check=False)
    assert replay.returncode == 0, replay.stderr
    baseline = json.loads(replay.stdout)
    assert baseline["version"] == 1
    assert baseline["evaluation"] == "archived_replay"
    results = {(row["engine"], row["scenario"]): row for row in baseline["results"]}
    assert len(results) == len(baseline["results"]) == 13
    assert results["pad", "duplicate-first"]["observation"]["saved_values"] == ["Yamada"]
    assert results["pad2py", "duplicate-first"]["observation"]["saved_values"] == []
    assert all(results[engine, "recreate"]["observation"]["saved_values"] == ["Yamada"]
               for engine in ("pad", "pad2py", "dotrec"))
    assert results["dotrec", "missing-parent"]["save_dispatch"]["sent"] == 0
    assert results["pad", "duplicate-first"]["save_dispatch"] is None
    assert results["pad2py", "deadline"]["save_dispatch"] is None
    assert results["dotrec", "duplicate-first"]["save_dispatch"] == {
        "not_sent": 1, "sent": 0, "unknown": 0,
    }
    assert results["dotrec", "deadline"]["save_dispatch"]["sent"] == 0
    assert results["dotrec", "late-button"]["save_dispatch"]["sent"] == 1
    assert all(row["score"]["matches_expected"] for row in results.values())


def test_gauntlet_replays_structured_dispatch_alongside_baseline():
    command = [sys.executable, str(FLOW.with_name("replay_baseline.py")), "--include-pilot"]
    replay = subprocess.run(command, capture_output=True, text=True, check=False)
    assert replay.returncode == 0, replay.stderr
    results = json.loads(replay.stdout)["results"]
    pilot = {row["scenario"]: row for row in results if row["implementation"] == "structured_dispatch"}
    assert len(results) - len(pilot) == 13
    assert len(pilot) == 8
    assert pilot["plain"]["save_dispatch"] == {"not_sent": 0, "sent": 1, "unknown": 0}
    assert pilot["deadline"]["observation"] == {"saved_values": [], "wrong": 0}
    assert pilot["duplicate-first"]["dispatch_detail"] == {
        "status": "not_sent", "reason": "ambiguous", "stage": 2, "candidates": 2,
    }
    lost = pilot["lost-response"]
    assert lost["save_dispatch"] == {"not_sent": 0, "sent": 0, "unknown": 1}
    assert lost["dispatch_granularity"] == "operation" and lost["physical_sends"] == 1
    assert lost["observation"] == {"saved_values": ["Yamada"], "wrong": 0}
    assert pilot["recreate"]["physical_sends"] == pilot["explicit-parent"]["physical_sends"] == 1
    assert pilot["missing-parent"]["physical_sends"] == 0
    assert all(row["score"]["matches_expected"] for row in pilot.values())


@pytest.mark.parametrize("engine", ["pad", "pad2py", "dotrec"])
def test_gauntlet_capture_adapters_use_shared_contract(tmp_path, engine):
    root = FLOW.parent
    count = tmp_path / "count.tsv"
    args = []
    if engine == "dotrec":
        with ZipFile(root / "evidence/dotrec-console-provenance-TcnJEn.zip") as archive:
            for name in ("count.tsv", "trace.json", "console.log", "count.tsv.button-events.tsv", "report.json"):
                (tmp_path / name).write_bytes(archive.read(f"delay-9000/{name}"))
        evidence = tmp_path / "report.json"
        args = ["--timeout-ms", "5000"]
    else:
        evidence = count
        with ZipFile(root / "evidence/pad-native-recreate-947e6eba.zip") as archive:
            count.write_bytes(archive.read("reported-count.tsv"))
        if engine == "pad2py":
            generated = tmp_path / "converted.py"
            generated.write_bytes(b"# generated\n")
            dispatch = tmp_path / "dispatch.json"
            dispatch.write_text(json.dumps({
                "dispatch": {"status": "unknown", "reason": "response lost", "stage": 3, "candidates": None},
                "physical_sends": 1,
                "count_sha256": sha256(count.read_bytes()).hexdigest(),
                "generated_sha256": sha256(generated.read_bytes()).hexdigest(),
            }), encoding="utf-8")
            args = ["--dispatch-report", str(dispatch), "--artifact", str(generated)]
    command = [sys.executable, str(root / "trial_evidence.py"), engine, "capture-test", str(evidence), *args]
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr or result.stdout
    payload = json.loads(result.stdout)
    assert payload["version"] == 1 and payload["evaluation"] == "new_execution"
    row, = payload["results"]
    assert row["engine"] == engine and row["scenario"] == "capture-test"
    assert row["observation"] == {"saved_values": [] if engine == "dotrec" else ["Yamada"], "wrong": 0}
    assert row["artifact_sha256"]["count.tsv"] == sha256(count.read_bytes()).hexdigest()
    if engine == "pad":
        assert row["save_dispatch"] is None and row["physical_sends"] is None
    elif engine == "dotrec":
        assert row["save_dispatch"]["sent"] == 0 and row["dispatch_granularity"] == "attempt"
    else:
        assert row["save_dispatch"]["unknown"] == 1 and row["physical_sends"] == 1
        assert row["dispatch_granularity"] == "operation"
        generated.write_bytes(b"# unrelated code\n")
        rejected = subprocess.run(command, capture_output=True, text=True, check=False)
        assert rejected.returncode == 2 and "generated Python hash mismatch" in rejected.stderr
