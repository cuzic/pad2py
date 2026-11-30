import io
import json
from types import SimpleNamespace

import pytest

from dump_daemon.pad_action_lib.fcis_runtime import JournalError, Live, Replay, WindowsBackend, gauntlet, run


class Gauntlet:
    def __init__(self, scenario):
        self.scenario = scenario
        self.time = 0.0
        self.button_reads = 0
        self.saves = []
        self.name = None

    def find(self, criteria, parent):
        key = criteria.get("auto_id", criteria.get("title", criteria.get("class_name", criteria.get("control_type"))))
        if key and key.startswith("WindowsForms10.Window"):
            key = "Pane"
        if key in ("btnSave", "保存"):
            assert parent.key == "Pane"
            self.button_reads += 1
            if self.scenario == "deadline" or self.scenario == "late" and self.time < 0.1:
                return []
            if self.scenario == "duplicate":
                return [self.element(key, 1), self.element(key, 2)]
            if self.scenario == "recreate":
                return [self.element(key, 1 if self.button_reads == 1 else 2)]
        return [self.element(key, 1)]

    @staticmethod
    def element(key, generation):
        return SimpleNamespace(key=key, process_id=100, handle=generation, runtime_id=(1, generation))

    def prepare(self, action, element):
        def invoke():
            if action.operation in ("set_text", "focus_and_type"):
                self.name = action.value
                return
            self.saves.append((self.name, element.handle))
            if self.scenario == "lost_reply":
                raise TimeoutError
            if self.scenario == "slow_invoke":
                self.pause(1)
        if self.scenario == "slow_prepare" and action.operation == "press_button":
            self.pause(1)
        return invoke

    def pause(self, seconds):
        self.time += seconds

    def backend(self):
        return WindowsBackend(clock=lambda: self.time, pause=self.pause, find=self.find, prepare=self.prepare)


@pytest.mark.parametrize(("scenario", "status", "reason", "saves"), [
    ("normal", "complete", None, [("山田", 1)]),
    ("late", "complete", None, [("山田", 1)]),
    ("recreate", "complete", None, [("山田", 2)]),
    ("duplicate", "not_sent", "ambiguous", []),
    ("deadline", "not_sent", "deadline", []),
    ("slow_prepare", "not_sent", "deadline", []),
    ("lost_reply", "unknown", "TimeoutError", [("山田", 1)]),
    ("slow_invoke", "complete", None, [("山田", 1)]),
])
def test_gauntlet_live_and_strict_replay(scenario, status, reason, saves):
    fixture = Gauntlet(scenario)
    flow = gauntlet("山田", timeout=0.2)
    journal = io.StringIO()
    result = run(flow, Live(fixture.backend(), journal))
    assert (result.status, result.reason, fixture.saves) == (status, reason, saves)
    for _ in range(2):
        assert run(flow, Replay(io.StringIO(journal.getvalue()))) == result
    assert fixture.saves == saves


@pytest.mark.parametrize("problem", ["missing", "extra", "request", "plan", "transition", "invalid_fact", "correlation"])
def test_strict_replay_detects_divergence(problem):
    fixture = Gauntlet("normal")
    flow = gauntlet("Yamada")
    journal = io.StringIO()
    run(flow, Live(fixture.backend(), journal))
    events = [json.loads(line) for line in journal.getvalue().splitlines()]
    if problem == "missing":
        events.pop()
    elif problem == "extra":
        events.append({})
    elif problem == "request":
        events[1]["request"]["effect"]["kind"] = "send"
    elif problem == "transition":
        events[3]["state"]["index"] = 10
    elif problem == "invalid_fact":
        events[2]["fact"]["at"] = None
    elif problem == "correlation":
        events[2]["for"] = 2
    else:
        flow = gauntlet("Different")
    with pytest.raises(JournalError):
        run(flow, Replay(json.dumps(event) for event in events))


def test_failed_send_intent_write_stops_before_save():
    class FailingJournal(io.StringIO):
        def flush(self):
            last_line = json.loads(self.getvalue().splitlines()[-1])
            request = last_line.get("request")
            if request and request["step_id"] == "S21" and request["effect"]["kind"] == "send":
                raise OSError("disk full")
            super().flush()

    fixture = Gauntlet("normal")
    with pytest.raises(JournalError, match="Request was not executed"):
        run(gauntlet("Yamada"), Live(fixture.backend(), FailingJournal()))
    assert fixture.name == "Yamada"
    assert fixture.saves == []


@pytest.mark.parametrize("scenario", ["normal", "late", "duplicate", "deadline", "lost_reply"])
def test_behavior_matches_existing_dispatch(monkeypatch, scenario):
    from dump_daemon.pad_action_lib import ui_dispatch

    flow = gauntlet("Yamada", timeout=0.2)
    old_fixture = Gauntlet(scenario)
    old_fixture.name = "Yamada"
    save = flow.actions[-1]
    monkeypatch.setattr(ui_dispatch, "_find", old_fixture.find)
    monkeypatch.setattr(ui_dispatch, "_prepare_invoke", lambda element: old_fixture.prepare(save, element))
    monkeypatch.setattr(ui_dispatch, "monotonic", lambda: old_fixture.time)
    monkeypatch.setattr(ui_dispatch, "sleep", old_fixture.pause)
    previous = ui_dispatch.invoke_button(tuple(map(dict, save.target.path)), timeout=save.timeout)

    fixture = Gauntlet(scenario)
    result = run(flow, Live(fixture.backend(), io.StringIO()))
    assert ("sent" if result.status == "complete" else result.status) == previous.status
    assert fixture.saves == old_fixture.saves


def test_convert_designer_plan_and_replay(tmp_path):
    import runpy
    from pathlib import Path

    from dump_daemon.pad2py_cli import main

    source = Path(__file__).resolve().parents[1] / "experiments/gauntlet/flow-from-designer.txt"
    output = tmp_path / "plan.py"
    assert main(["--strict", "--experimental-fcis", str(source), "-o", str(output)]) == 0
    flow = runpy.run_path(str(output))["flow"]
    field, button = flow.actions
    assert (field.operation, field.value, field.interval, field.step_id) == ("focus_and_type", "Yamada", 0.01, "1-2")
    assert dict(field.target.path[-1])["control_type"] == "Edit"
    assert dict(button.target.path[-1]) == {"title": "保存", "control_type": "Button"}
    assert (button.timeout, button.step_id) == (5, "3-4")
    fixture = Gauntlet("normal")
    journal = io.StringIO()
    result = run(flow, Live(fixture.backend(), journal))
    assert fixture.saves == [("Yamada", 1)]
    assert run(flow, Replay(journal.getvalue().splitlines())) == result


def test_fcis_refuses_a_different_wait_target(tmp_path, capsys):
    from pathlib import Path

    from dump_daemon.pad2py_cli import main

    source = Path(__file__).resolve().parents[1] / "experiments/gauntlet/flow-from-designer.txt"
    modified = tmp_path / "unsupported.txt"
    modified.write_text(source.read_text(encoding="utf-8").replace(
        "Element: appmask['Gauntlet']['Save button']", "Element: appmask['Gauntlet']['Name field']",
    ), encoding="utf-8")
    assert main(["--strict", "--experimental-fcis", str(modified)]) == 1
    assert not capsys.readouterr().out


def test_archived_designer_wait_plan_keeps_marker_writes_outside_replay(tmp_path, monkeypatch):
    import runpy
    import sys
    from pathlib import Path
    from zipfile import ZipFile

    from dump_daemon.pad2py_cli import convert

    evidence = Path(__file__).resolve().parents[1] / "experiments/gauntlet/evidence"
    with ZipFile(evidence / "pad2py-element-wait-visibility-9cCWrf-inputs.zip") as archive:
        source = archive.read("visible-wait.txt").decode("utf-8-sig")
    generated = tmp_path / "generated.py"
    generated.write_text(convert(source, experimental_fcis=True), encoding="utf-8")
    module = runpy.run_path(str(generated))
    flow = module["flow"]
    assert [action.operation for action in flow.actions] == ["wait_for_element"]
    assert flow.actions[0].step_id == "3"
    fixture = Gauntlet("late")
    journal = tmp_path / "run.jsonl"
    with journal.open("w", encoding="utf-8") as stream:
        assert run(flow, Live(fixture.backend(), stream)).status == "complete"
    assert not fixture.saves
    assert '"kind":"send"' not in journal.read_text(encoding="utf-8")
    from dump_daemon.pad_action_lib import file_actions

    def forbid_write(*args, **kwargs):
        pytest.fail("Strict replay must not write a marker")

    monkeypatch.setattr(file_actions, "write_text_to_file", forbid_write)
    monkeypatch.setattr(sys, "argv", [str(generated), "replay", str(journal)])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(generated), run_name="__main__")
    assert exit_info.value.code == 0


@pytest.mark.parametrize(("timeout", "status"), [(None, "complete"), (0, "not_sent"), (0.2, "complete")])
def test_standalone_wait_deadline_modes(timeout, status):
    from dump_daemon.pad_action_lib.fcis_runtime import Flow, ui

    target = gauntlet("Yamada").actions[-1].target
    fixture = Gauntlet("late")
    flow = Flow(ui.wait_for_element(target, timeout=timeout, step_id="1"))
    stream = io.StringIO()
    result = run(flow, Live(fixture.backend(), stream))
    assert result.status == status
    assert not fixture.saves
    assert run(flow, Replay(stream.getvalue().splitlines())) == result


def test_convert_standalone_invoke(tmp_path):
    import runpy
    from pathlib import Path

    from dump_daemon.pad2py_cli import convert

    fixture = Path(__file__).resolve().parents[1] / "experiments/gauntlet/flow-from-designer.txt"
    source = fixture.read_text(encoding="utf-8")
    source = source[source.index("UIAutomation.PressButton "):]
    generated = tmp_path / "press.py"
    generated.write_text(convert(source, experimental_fcis=True), encoding="utf-8")
    flow = runpy.run_path(str(generated))["flow"]
    assert len(flow.actions) == 1
    assert flow.actions[0].operation == "press_button"
    assert flow.actions[0].timeout == 0
    fixture = Gauntlet("lost_reply")
    journal = io.StringIO()
    assert run(flow, Live(fixture.backend(), journal)).status == "unknown"
    assert len(fixture.saves) == 1


@pytest.mark.parametrize(("scenario", "expected", "saves"), [
    ("normal", "complete", 1), ("deadline", "complete", 0), ("duplicate", "not_sent", 0),
    ("lost_reply", "unknown", 1),
])
def test_generated_instant_observation_drives_branch(tmp_path, scenario, expected, saves):
    import runpy
    from pathlib import Path

    from dump_daemon.pad2py_cli import convert

    fixture = Path(__file__).resolve().parents[1] / "experiments/gauntlet/flow-from-designer.txt"
    source = fixture.read_text(encoding="utf-8")
    press = next(line for line in source.splitlines() if line.startswith("UIAutomation.PressButton "))
    condition = ("IF (UIAutomation.IfWindowContains.WindowContainsElement "
                 "Element: appmask['Gauntlet']['Save button'] InstantCheck: True) THEN")
    branch = f"{condition}\n    {press}\nEND\n" + source[source.index("# [ControlRepository]"):]
    generated = tmp_path / "branch.py"
    generated.write_text(convert(branch, experimental_fcis=True), encoding="utf-8")
    flow = runpy.run_path(str(generated))["flow"]
    fixture = Gauntlet(scenario)
    journal = io.StringIO()
    result = run(flow, Live(fixture.backend(), journal))
    assert result.status == expected
    assert len(fixture.saves) == saves
    assert run(flow, Replay(journal.getvalue().splitlines())) == result
    requests = [event["request"] for line in journal.getvalue().splitlines()
                if "request" in (event := json.loads(line))]
    assert sum(request["effect"]["kind"] == "send" for request in requests) == saves


@pytest.mark.parametrize("missing_stage", [1, 3])
def test_presence_branch_skips_press_when_parent_or_button_is_missing(missing_stage):
    from dump_daemon.pad_action_lib.fcis_runtime import Flow, ui

    target = gauntlet("Yamada").actions[-1].target
    flow = Flow(ui.if_present(target, then=ui.press_button(target, timeout=0, step_id="1.1"), step_id="1"))
    fixture = Gauntlet("deadline")
    backend = fixture.backend()
    if missing_stage == 1:
        backend.find = lambda criteria, parent: []
    journal = io.StringIO()
    result = run(flow, Live(backend, journal))
    assert result.status == "complete"
    assert not fixture.saves
    events = [json.loads(line) for line in journal.getvalue().splitlines()]
    assert [(event["fact"]["status"], event["fact"].get("stage")) for event in events if "fact" in event] == [
        ("ready", None), ("missing", missing_stage),
    ]
    assert run(flow, Replay(journal.getvalue().splitlines())) == result


@pytest.mark.parametrize(("scenario", "observed", "wanted", "dispatch", "judgment"), [
    ("normal", ("Yamada",), "Yamada", "complete", "confirmed"),
    ("normal", ("Sato",), "Sato", "complete", "confirmed"),
    ("normal", ("Wrong",), "Yamada", "complete", "refuted"),
    ("normal", ("Yamada", "Yamada"), "Yamada", "complete", "refuted"),
    ("normal", None, "Yamada", "complete", "unobserved"),
    ("lost_reply", ("Yamada",), "Yamada", "unknown", "confirmed"),
    ("deadline", None, "Yamada", "not_sent", None),
])
def test_fcis_observers_replay_without_ui_or_resend(scenario, observed, wanted, dispatch, judgment):
    from dump_daemon.pad_action_lib.fcis_runtime import Expectation, Observed

    fixture = Gauntlet(scenario)
    flow = gauntlet(wanted, timeout=0.2)
    expectations = (Expectation("save", "app_ledger", "new-rows", (wanted,)),)
    calls = []

    def observe(subject):
        calls.append(subject)
        return None if observed is None else Observed(observed)

    journal = io.StringIO()
    result = run(flow, Live(fixture.backend(), journal, observers={"app_ledger": observe}),
                 expectations=expectations)
    assert result.status == dispatch
    assert [item.verdict for item in result.judgments] == ([judgment] if judgment else [])
    assert run(flow, Replay(journal.getvalue().splitlines()), expectations=expectations) == result
    assert calls == (["new-rows"] if judgment else [])
    assert len(fixture.saves) == (0 if dispatch == "not_sent" else 1)

    different_channel = (Expectation("save", "uia", "new-rows", (wanted,)),)
    with pytest.raises(JournalError, match="mismatch"):
        run(flow, Replay(journal.getvalue().splitlines()), expectations=different_channel)


def test_marker_text_that_looks_like_todo_is_still_convertible():
    from pathlib import Path
    from zipfile import ZipFile

    from dump_daemon.pad2py_cli import convert

    evidence = Path(__file__).resolve().parents[1] / "experiments/gauntlet/evidence"
    with ZipFile(evidence / "pad2py-element-wait-visibility-9cCWrf-inputs.zip") as archive:
        source = archive.read("visible-wait.txt").decode("utf-8-sig")
    source = source.replace("TextToWrite: $'''done'''", "TextToWrite: $'''# TODO: done'''")
    assert "'# TODO: done'" in convert(source, experimental_fcis=True)
