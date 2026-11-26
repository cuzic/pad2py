"""Experimental sequential UI plan, pure transitions, and offline strict replay."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from time import monotonic, sleep

from dump_daemon.pad_action_lib.ui_dispatch import _find, _prepare_invoke
from dump_daemon.pad_action_lib.ui_selector_actions import (
    _UIA_E_ELEMENTNOTAVAILABLE,
    validate_wait_timeout,
)

VERSION = 1


@dataclass(frozen=True)
class Locator:
    path: tuple[tuple[tuple[str, str], ...], ...]

    def child(self, **criteria: str) -> Locator:
        if not criteria or any(not isinstance(value, str) for value in criteria.values()):
            raise ValueError("A locator stage needs string criteria")
        return Locator(self.path + (tuple(sorted(criteria.items())),))


def window(**criteria: str) -> Locator:
    return Locator(()).child(**criteria)


@dataclass(frozen=True)
class Action:
    step_id: str
    operation: str
    target: Locator
    timeout: float | None
    value: str | None = None
    interval: float = 0


@dataclass(frozen=True)
class IfPresent:
    target: Locator
    then: Action
    step_id: str


class UI:
    def set_text(self, target: Locator, value: str, *, step_id: str, timeout=5) -> Action:
        return Action(step_id, "set_text", target, timeout, value)

    def focus_and_type(self, target: Locator, value: str, *, step_id: str, interval: float, timeout=5) -> Action:
        return Action(step_id, "focus_and_type", target, timeout, value, interval)

    def wait_for_element(self, target: Locator, *, step_id: str, timeout: float | None) -> Action:
        return Action(step_id, "wait_for_element", target, timeout)

    def if_present(self, target: Locator, *, then: Action, step_id: str) -> IfPresent:
        return IfPresent(target, then, step_id)

    def press_button(self, target: Locator, *, step_id: str, timeout=5) -> Action:
        return Action(step_id, "press_button", target, timeout)


ui = UI()


@dataclass(frozen=True)
class Flow:
    actions: tuple[Action, ...]

    def __init__(self, *actions: Action | IfPresent):
        steps = []
        for action in actions:
            if isinstance(action, IfPresent):
                if not isinstance(action.then, Action) or action.then.operation != "press_button":
                    raise ValueError("IfPresent requires one button press")
                steps.extend((Action(action.step_id, "if_present", action.target, 0), action.then))
            else:
                if action.operation == "if_present":
                    raise ValueError("Use ui.if_present for conditional execution")
                steps.append(action)
        ids = set()
        for action in steps:
            if action.step_id in ids or not action.step_id:
                raise ValueError("Step IDs must be nonempty and unique")
            ids.add(action.step_id)
            if action.operation != "wait_for_element" or action.timeout is not None:
                validate_wait_timeout(action.timeout)
            if not action.target.path or any(not stage for stage in action.target.path):
                raise ValueError("Action requires a locator")
            if action.operation == "focus_and_type":
                validate_wait_timeout(action.interval)
            if action.operation in ("set_text", "focus_and_type") and isinstance(action.value, str):
                continue
            if action.operation not in ("press_button", "wait_for_element", "if_present") or action.value is not None:
                raise ValueError("Unsupported action")
        object.__setattr__(self, "actions", tuple(steps))


@dataclass(frozen=True)
class Expectation:
    id: str
    channel: str
    subject: str
    values: tuple[str, ...]


@dataclass(frozen=True)
class Observed:
    values: tuple[str, ...]
    unexpected_events: int = 0


@dataclass(frozen=True)
class Judgment:
    expectation_id: str
    verdict: str


@dataclass(frozen=True)
class CorrelatedJudgment(Judgment):
    reason: str
    commit_sequences: tuple[int, ...] = ()


@dataclass(frozen=True)
class State:
    index: int = 0
    deadline: float | None = None
    status: str = "running"
    reason: str | None = None
    judgments: tuple[Judgment, ...] = ()


@dataclass(frozen=True)
class Request:
    kind: str
    deadline: float | None = None
    identity: str | None = None
    delay: float | None = None


def step(flow: Flow, state: State, request: Request | None, fact: dict) -> tuple[State, Request | None]:
    """Compute the next transition from the previous request and its recorded fact."""
    if state.index == len(flow.actions):
        return replace(state, status="complete"), None
    if request is None:
        return state, Request("clock")

    action = flow.actions[state.index]
    at = fact["at"]
    if request.kind == "clock":
        deadline = at + action.timeout if action.timeout else None
        return replace(state, deadline=deadline), Request("resolve", deadline)

    outcome = fact["status"]
    if action.operation == "if_present" and request.kind == "resolve":
        if outcome == "unique":
            return step(flow, State(index=state.index + 1), None, {})
        if outcome == "missing" and fact.get("stage", 0) > 1:
            return step(flow, State(index=state.index + 2), None, {})
        return replace(state, status="not_sent", reason=fact.get("reason", outcome)), None
    action_complete = (
        request.kind == "send" and outcome == "sent"
        or action.operation == "wait_for_element" and request.kind == "resolve" and outcome == "unique"
        and (state.deadline is None or at < state.deadline)
    )
    if action_complete:
        next_state = State(index=state.index + 1)
        return step(flow, next_state, None, {})
    if outcome == "unknown":
        return replace(state, status="unknown", reason=fact["reason"]), None
    if state.deadline is not None and at >= state.deadline:
        return replace(state, status="not_sent", reason="deadline"), None
    if request.kind == "wait" and outcome == "ready":
        return state, Request("resolve", state.deadline)
    if request.kind == "resolve" and outcome == "unique":
        return state, Request("send", state.deadline, identity=fact["identity"])
    if outcome in ("missing", "stale", "changed") and (state.deadline is not None or action.timeout is None):
        delay = 0.05 if state.deadline is None else min(0.05, state.deadline - at)
        return state, Request("wait", state.deadline, delay=delay)
    return replace(state, status="not_sent", reason=fact.get("reason", outcome)), None


def _json(value) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def _header(flow: Flow, expectations: tuple[Expectation, ...]) -> dict:
    plan = asdict(flow)
    for action in plan["actions"]:
        if action["operation"] != "focus_and_type":
            del action["interval"]
    if expectations:
        plan["expectations"] = [asdict(item) for item in expectations]
    return {
        "version": VERSION,
        "plan_sha256": hashlib.sha256(_json(plan).encode("utf-8")).hexdigest(),
    }


def state_record(state: State) -> dict:
    data = asdict(state)
    if not state.judgments:
        del data["judgments"]
    return data


def _operation_key(subject: str) -> tuple[str, str]:
    try:
        key = json.loads(subject)
    except (TypeError, ValueError) as error:
        raise ValueError("Expected an operation and target ID") from error
    if not isinstance(key, list) or len(key) != 2 or any(not isinstance(item, str) or not item for item in key):
        raise ValueError("Expected an operation and target ID")
    return key[0], key[1]


def judge_operation(expectation: Expectation, fact: dict) -> CorrelatedJudgment:
    operation, target = _operation_key(expectation.subject)

    def result(verdict, reason, commits=()):
        return CorrelatedJudgment(expectation.id, verdict, reason, tuple(item["sequence"] for item in commits))

    if fact["status"] == "unavailable":
        return result("unobserved", "capture_incomplete")
    try:
        events = [json.loads(payload) for payload in fact["values"]]
    except (TypeError, ValueError):
        return result("unobserved", "invalid_event")
    for number, event in enumerate(events, 1):
        if (
            not isinstance(event, dict) or type(event.get("sequence")) is not int or event["sequence"] != number
            or event.get("phase") not in ("started", "committed", "finished", "batch_finished")
            or any(not isinstance(event.get(field), str) for field in ("operation", "target", "value"))
        ):
            return result("unobserved", "invalid_event")
    if not events or events[-1]["phase"] != "batch_finished":
        return result("unobserved", "capture_incomplete")
    matching = [event for event in events if event["operation"] == operation]
    commits = [event for event in matching if event["phase"] == "committed"]
    if any(event["target"] != target for event in matching):
        return result("refuted", "wrong_target", commits)
    phases = [event["phase"] for event in matching]
    if phases != ["started", *(["committed"] * len(commits)), "finished"]:
        return result("unobserved", "operation_boundary_missing", commits)
    if not commits:
        return result("unobserved", "no_matching_commit")
    if tuple(event["value"] for event in commits) != expectation.values:
        return result("refuted", "commit_count_or_value_mismatch", commits)
    return result("confirmed", "matching_closed_operation", commits)


def judge(expectation: Expectation, fact: dict) -> Judgment:
    if expectation.channel == "operation-events":
        return judge_operation(expectation, fact)
    if fact["status"] == "unavailable":
        return Judgment(expectation.id, "unobserved")
    values = tuple(fact["values"])
    if fact["unexpected_events"]:
        verdict = "refuted"
    elif not values and expectation.values:
        verdict = "unobserved"
    else:
        verdict = "confirmed" if values == expectation.values else "refuted"
    return Judgment(expectation.id, verdict)


class Live:
    def __init__(self, backend, journal, *, observers=None):
        self.backend = backend
        self.observers = dict(observers or {})
        self.journal = journal

    def _write(self, event):
        self.journal.write(_json(event) + "\n")
        self.journal.flush()

    def begin(self, header):
        self._write(header)

    def exchange(self, envelope, action, request):
        try:
            self._write({"request": envelope})
        except OSError as error:
            raise JournalError("Could not record request. Request was not executed.") from error
        fact = self._observe(action) if request.kind == "observe" else self.backend.execute(action, request)
        try:
            self._write({"for": envelope["id"], "fact": fact})
        except OSError as error:
            raise JournalError("Could not record response. Execution stopped.") from error
        return fact

    def _observe(self, expectation):
        observer = self.observers.get(expectation.channel)
        observation = observer(expectation.subject) if observer else None
        if observation is None:
            return {"at": self.backend.clock(), "status": "unavailable"}
        return {"at": self.backend.clock(), "status": "observed", **asdict(observation)}

    def transition(self, sequence, state):
        self._write({"after": sequence, "state": state_record(state)})

    def finish(self, state):
        self._write({"result": state_record(state)})


class JournalError(RuntimeError):
    pass


class Replay:
    def __init__(self, journal):
        self.lines = iter(journal)

    def _read(self):
        try:
            return json.loads(next(self.lines))
        except (StopIteration, ValueError) as error:
            raise JournalError("Missing or invalid journal event") from error

    def _expect(self, expected):
        actual = self._read()
        if _json(actual) != _json(expected):
            raise JournalError(f"Journal mismatch. Expected {expected!r}, got {actual!r}")

    def begin(self, header):
        self._expect(header)

    def exchange(self, envelope, action, request):
        self._expect({"request": envelope})
        event = self._read()
        if not isinstance(event, dict) or set(event) != {"for", "fact"} or event["for"] != envelope["id"]:
            raise JournalError("Expected correlated fact")
        fact = event["fact"]
        if not isinstance(fact, dict):
            raise JournalError("Expected fact object")
        at = fact.get("at")
        if type(at) not in (int, float) or not math.isfinite(at):
            raise JournalError("Expected finite fact timestamp")
        status = fact.get("status")
        possible = {
            "observe": ("observed", "unavailable"),
            "clock": ("ready",),
            "wait": ("ready",),
            "resolve": ("unique", "missing", "stale", "ambiguous", "guard_failed", "deadline"),
            "send": ("sent", "unknown", "changed", "missing", "stale", "ambiguous", "guard_failed", "deadline"),
        }
        if status not in possible[request.kind]:
            raise JournalError("Invalid fact status for request")
        if status == "observed":
            values = fact.get("values")
            wrong = fact.get("unexpected_events")
            if not isinstance(values, list) or not all(isinstance(value, str) for value in values):
                raise JournalError("Invalid observed values")
            if type(wrong) is not int or wrong < 0:
                raise JournalError("Invalid unexpected event count")
        if status == "unique" and action.operation not in ("wait_for_element", "if_present") and not isinstance(fact.get("identity"), str):
            raise JournalError("Missing target identity")
        if status == "unknown" and not isinstance(fact.get("reason"), str):
            raise JournalError("Missing unknown outcome reason")
        return fact

    def transition(self, sequence, state):
        self._expect({"after": sequence, "state": state_record(state)})

    def finish(self, state):
        self._expect({"result": state_record(state)})
        if next(self.lines, None) is not None:
            raise JournalError("Unconsumed journal events")


def run(flow: Flow, effects: Live | Replay, *, expectations: tuple[Expectation, ...] = ()) -> State:
    ids = {action.step_id for action in flow.actions}
    for expectation in expectations:
        if not expectation.id or expectation.id in ids:
            raise ValueError("Expectation IDs must be nonempty and unique within the plan")
        ids.add(expectation.id)
        if expectation.channel == "operation-events":
            _operation_key(expectation.subject)
    effects.begin(_header(flow, expectations))
    state, request = step(flow, State(), None, {})
    sequence = 0
    while request is not None:
        sequence += 1
        action = flow.actions[state.index]
        envelope = {"id": sequence, "step_id": action.step_id, "effect": asdict(request)}
        fact = effects.exchange(envelope, action, request)
        state, request = step(flow, state, request, fact)
        effects.transition(sequence, state)
    if state.status in ("complete", "unknown"):
        for expectation in expectations:
            sequence += 1
            request = Request("observe")
            envelope = {"id": sequence, "step_id": expectation.id, "effect": asdict(request),
                        "channel": expectation.channel, "subject": expectation.subject}
            fact = effects.exchange(envelope, expectation, request)
            state = replace(state, judgments=(*state.judgments, judge(expectation, fact)))
            effects.transition(sequence, state)
    effects.finish(state)
    return state


class WindowsBackend:
    def __init__(self, *, clock=monotonic, pause=sleep, find=_find, prepare=None):
        self.clock = clock
        self.pause = pause
        self.find = find
        self.prepare = prepare or self._prepare

    @staticmethod
    def _prepare(action, element):
        if action.operation == "press_button":
            return _prepare_invoke(element)
        from pywinauto.controls.uiawrapper import UIAWrapper

        wrapper = UIAWrapper(element)
        if action.operation == "focus_and_type":
            import pyautogui

            def focus_and_type():
                wrapper.set_focus()
                pyautogui.typewrite(action.value, interval=action.interval)

            return focus_and_type
        set_value = wrapper.iface_value.SetValue
        return lambda: set_value(action.value)

    def _resolve(self, locator, expired):
        parent = None
        for stage, criteria in enumerate(locator.path, 1):
            if expired():
                return None, {"status": "deadline", "stage": stage}
            matches = self.find(dict(criteria), parent)
            if expired():
                return None, {"status": "deadline", "stage": stage}
            if len(matches) != 1:
                return None, {
                    "status": "missing" if not matches else "ambiguous",
                    "stage": stage,
                    "candidates": len(matches),
                }
            parent = matches[0]
        return parent, None

    def execute(self, action: Action, request: Request) -> dict:
        def fact(status, **details):
            return {"at": self.clock(), "status": status, **details}

        def expired():
            return request.deadline is not None and self.clock() >= request.deadline

        if request.kind == "clock":
            return fact("ready")
        if request.kind == "wait":
            if not expired():
                delay = request.delay if request.deadline is None else min(request.delay, request.deadline - self.clock())
                self.pause(max(0, delay))
            return fact("ready")

        try:
            element, failure = self._resolve(action.target, expired)
            if failure:
                return {**failure, "at": self.clock()}
            if action.operation in ("wait_for_element", "if_present"):
                return fact("unique")
            runtime_id = element.runtime_id
            if not runtime_id:
                return fact("guard_failed", reason="missing_runtime_id")
            identity = _json([element.process_id, element.handle, list(runtime_id)])
            if request.kind == "resolve":
                return fact("unique", identity=identity)
            if identity != request.identity:
                return fact("changed")
            invoke = self.prepare(action, element)
        except Exception as error:
            if getattr(error, "hresult", None) == _UIA_E_ELEMENTNOTAVAILABLE:
                return fact("stale")
            return fact("guard_failed", reason=type(error).__name__)
        if expired():
            return fact("deadline")
        try:
            invoke()
        except Exception as error:
            return fact("unknown", reason=type(error).__name__)
        return fact("sent")


def gauntlet(name: str, *, title: str = "Gauntlet", timeout: float = 5) -> Flow:
    main = window(title=title)
    return Flow(
        ui.set_text(main.child(auto_id="txtName"), name, step_id="S20", timeout=timeout),
        ui.press_button(
            main.child(control_type="Pane").child(auto_id="btnSave"), step_id="S21", timeout=timeout,
        ),
    )


def run_plan(flow: Flow, *, before=None, after=None) -> int:
    return _main(flow, before=before, after=after)


def _main(flow: Flow | None = None, *, before=None, after=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("live", "replay"))
    parser.add_argument("journal", type=Path)
    if flow is None:
        parser.add_argument("--name", default="Yamada", help="Use synthetic fixture data")
        parser.add_argument("--title", default="Gauntlet")
        parser.add_argument("--timeout", type=float, default=5)
    args = parser.parse_args()
    if flow is None:
        flow = gauntlet(args.name, title=args.title, timeout=args.timeout)
    if args.mode == "live" and sys.platform != "win32":
        parser.error("Live mode requires the Windows Gauntlet fixture")
    try:
        with args.journal.open("x" if args.mode == "live" else "r", encoding="utf-8") as journal:
            effect = Live(WindowsBackend(), journal) if args.mode == "live" else Replay(journal)
            if args.mode == "live" and before is not None:
                before()
            result = run(flow, effect)
            if args.mode == "live" and result.status == "complete" and after is not None:
                after()
    except (OSError, JournalError) as error:
        print(str(error), file=sys.stderr)
        return 2
    print(_json(state_record(result)))
    return 0 if result.status == "complete" else 1


if __name__ == "__main__":
    raise SystemExit(_main())
