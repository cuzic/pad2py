"""The UI side of the runner (spec/ui.md): pins, `$ui` resolution, expect + provenance, U1-U6, wait bound.

A fake `ui` MCP server records the arguments it receives, so the tests assert what the runner SENDS.
The companion files are the Gauntlet examples of the spec."""
import asyncio
import copy
import hashlib
import json
import pathlib
import sys

import pytest

pytest.importorskip("mcp")
from truestep_pywinauto.runner import interp, uiside  # noqa: E402
from truestep_pywinauto.runner.__main__ import run_file  # noqa: E402
from truestep_pywinauto.runner.binding import load_binding  # noqa: E402
from truestep_pywinauto.runner.errors import LoadError  # noqa: E402

HERE = pathlib.Path(__file__).resolve().parent
SPEC = HERE.parent / "spec"
EX = SPEC / "examples" / "ui"
FAKE = HERE / "fixtures" / "ui" / "fake_ui_server.py"

FOCUS, SEND, WAIT, PRESS = ("pad.uiAutomation.focusTextField", "pad.mouseAndKeyboard.sendKeys.focusAndSendKeys",
                            "pad.uiAutomation.waitForWindowContent.windowToContainElement", "pad.uiAutomation.pressButton")
NAME, SAVE = {"$ui": "Gauntlet/Name field"}, {"$ui": "Gauntlet/Save button"}
INT = lambda n: {"$int": str(n)}  # noqa: E731


def sha(b):
    return hashlib.sha256(b).hexdigest()


def src_action(cap, **kw):
    return {"id": cap, "safety": {"effect": "Destructive", "idempotent": False}, "requiresCallId": True, **kw}


def tool_action(name, call_id, **kw):
    props = {k: {} for k in ("target", "context", "text", "timeoutMs", "callId") + (("expect",) if kw.get("expectKinds") else ())}
    return {"id": name, "requiresCallId": call_id, "inputSchema": {"type": "object", "properties": props, "required": []}, **kw}


KINDS = ["elementAppears", "windowAppears", "valueEquals"]
CATALOG = {"actions": [
    src_action(FOCUS, setsFocus=True), src_action(SEND, implicitTarget=True), src_action(WAIT), src_action(PRESS),
    tool_action("ui.focus_element", False), tool_action("ui.send_keys", True, expectKinds=KINDS),
    tool_action("ui.wait_element", False, poll={"intervalMs": 50, "probeMaxMs": 50}),
    tool_action("ui.press_button", True, expectKinds=KINDS)]}
ERR = {"otherwise": "pad.uiAutomation.ActionFailed"}
ADAPTERS = {"adapters": [
    {"capability": FOCUS, "tool": "ui.focus_element", "args": {"target": {"selector": "TextField"}}, "result": {}, "errors": ERR},
    {"capability": SEND, "tool": "ui.send_keys", "args": {"text": {"from": "TextToSend"}, "context": {"selector": "uiContext"}},
     "result": {}, "errors": ERR},
    {"capability": WAIT, "tool": "ui.wait_element", "args": {
        "target": {"selector": "Element"}, "timeoutMs": {"expr": {"op": "mul", "args": [{"var": "TimeoutSeconds"}, 1000]}}},
     "result": {}, "errors": ERR},
    {"capability": PRESS, "tool": "ui.press_button", "args": {"target": {"selector": "Button"}}, "result": {}, "errors": ERR}]}
TOOL_OF = {FOCUS: "ui.focus_element", SEND: "ui.send_keys", WAIT: "ui.wait_element", PRESS: "ui.press_button"}


def call(cap, **args):
    s = {"kind": "call", "capability": cap, "args": args}
    if cap == SEND:
        s["uiContext"] = NAME
    return s


def gauntlet_body():
    return [call(FOCUS, TextField=NAME), call(SEND, TextToSend="Alice"),
            call(WAIT, Element=SAVE, TimeoutSeconds=INT(1)), call(PRESS, Button=SAVE)]


def program(body=None):
    return {"truestepFlow": "0.1", "entry": "main", "flows": {"main": {"body": body or gauntlet_body()}}}


class Env:
    """A temp directory with catalog, adapters, selectors, expectations, binding and program written and pinned."""

    def __init__(self, tmp, monkeypatch):
        self.dir, self.mp = tmp, monkeypatch
        self.sel = json.loads((EX / "valid" / "gauntlet.selectors.json").read_text(encoding="utf-8"))
        self.exp = json.loads((EX / "valid" / "gauntlet.expectations.json").read_text(encoding="utf-8"))
        self.catalog, self.prog = copy.deepcopy(CATALOG), program()
        self.floor, self.use_exp, self.log = None, True, tmp / "calls.jsonl"
        monkeypatch.setenv("FAKE_UI_LOG", str(self.log))
        self.sel_bytes = self.exp_bytes = None

    def put(self, name, doc):
        b = json.dumps(doc, ensure_ascii=False, indent=1).encode("utf-8")
        (self.dir / name).write_bytes(b)
        return b

    def build(self, tamper=None):
        d = self.dir
        self.put("ui.catalog.json", self.catalog)
        self.put("ui.adapters.json", ADAPTERS)
        sel = self.put("g.selectors.json", self.sel)
        ui = {"selectors": {"path": "g.selectors.json", "sha256": sha(sel)}}
        if self.use_exp:
            ui["expectations"] = {"path": "g.expectations.json", "sha256": sha(self.put("g.expectations.json", self.exp))}
        if self.floor is not None:
            ui["expectFloorMs"] = self.floor
        if tamper:
            tamper(ui)
        b = {"flowBinding": "0.1", "name": "t", "catalogs": [{"path": "ui.catalog.json"}], "adapters": [{"path": "ui.adapters.json"}],
             "servers": {"ui": {"transport": "stdio", "command": [sys.executable, str(FAKE)], "version": "test"}},
             "capabilities": {c: {"server": "ui", "tool": t, "adapter": f"{c}/{t}"} for c, t in TOOL_OF.items()}, "ui": ui}
        (d / "binding.json").write_text(json.dumps(b))
        (d / "program.json").write_text(json.dumps(self.prog))
        return d / "binding.json"

    def run(self, **kw):
        lines = []
        code, res = asyncio.run(run_file(self.dir / "program.json", self.build(kw.pop("tamper", None)), None, self.dir / "state",
                                         out=lines.append, **kw))
        return code, res, lines

    def sent(self):
        if not self.log.exists():
            return []
        return [json.loads(x) for x in self.log.read_text(encoding="utf-8").splitlines()]


@pytest.fixture
def env(tmp_path, monkeypatch):
    return Env(tmp_path, monkeypatch)


def refused(lines):
    assert lines.count("REFUSED at load time:") == 1, lines
    return "\n".join(lines)


# ---------------------------------------------------------------- static positions

@pytest.mark.parametrize("v", json.loads((SPEC / "data" / "ui-static-position-vectors.json").read_text())["vectors"],
                         ids=lambda v: v["position"])
def test_static_position_vectors(v):
    assert uiside.static_position(v["position"]) == v["static"]


# ---------------------------------------------------------------- what the runner sends

def test_gauntlet_run_sends_target_context_and_expect_only_when_approved(env):
    code, res, lines = env.run()
    assert code == 0 and res.outcome == "succeeded", lines
    sent = env.sent()
    assert [s["tool"] for s in sent] == ["ui.focus_element", "ui.send_keys", "ui.wait_element", "ui.press_button"]
    focus, send, wait, press = (s["args"] for s in sent)
    assert focus["target"]["ref"] == "Gauntlet/Name field" and focus["target"]["path"] and "expect" not in focus
    assert send["text"] == "Alice" and send["context"] == focus["target"] and "target" not in send and "expect" not in send
    assert wait["target"]["ref"] == "Gauntlet/Save button" and wait["timeoutMs"] == 1000 and "expect" not in wait
    assert press["target"]["controlType"] == "Button"
    assert press["expect"]["kind"] == "elementAppears" and press["expect"]["withinMs"] == 5026
    assert press["expect"]["provenance"] == {"position": "main.3", "state": "approved"}
    assert press["callId"].endswith("/main.3")
    assert any(l.startswith("UI: expectState") and '"approved": 1' in l and '"none": 3' in l for l in lines)


@pytest.mark.parametrize("floor,want", [(8000, 8026), (3000, 5026), (5000, 5026)])
def test_effective_within_derived_binding_only_raises(env, floor, want):
    env.floor = floor
    assert env.run()[0] == 0
    assert env.sent()[3]["args"]["expect"]["withinMs"] == want


def test_effective_within_manual(env):
    env.exp["positions"]["main.3"]["origin"] = "manual"
    env.exp["positions"]["main.3"]["expect"]["withinMs"] = 6000
    env.exp["positions"]["main.3"].pop("evidence", None)
    for floor, want in ((None, 6000), (8000, 9000), (2000, 6000)):
        env.floor = floor
        env.log.unlink(missing_ok=True)
        assert env.run()[0] == 0
        assert env.sent()[3]["args"]["expect"]["withinMs"] == want


@pytest.mark.parametrize("state", ["proposed", "rejected"])
def test_unapproved_position_gets_no_expect(env, state):
    a = env.exp["positions"]["main.3"]["approval"]
    a["state"] = state
    if state == "proposed":
        a.pop("by"), a.pop("at")
    code, _, lines = env.run()
    assert code == 0 and "expect" not in env.sent()[3]["args"]
    assert any(l.startswith("UI: expectState") and f'"{state}": 1' in l for l in lines)


def test_no_entry_and_no_file_are_absent(env):
    del env.exp["positions"]["main.3"]
    code, _, lines = env.run()
    assert code == 0 and "expect" not in env.sent()[3]["args"] and any('"absent": 1' in l for l in lines)
    env.log.unlink()
    env.use_exp = False
    code, _, lines = env.run()
    assert code == 0 and all("expect" not in s["args"] for s in env.sent()) and any('"absent": 4' in l for l in lines)


def test_position_key_is_static_inside_a_loop(env):
    env.prog = program([{"kind": "forRange", "var": "i", "from": INT(0), "to": INT(2), "max": 5, "body": [call(PRESS, Button=SAVE)]}])
    env.prog["globals"] = {"i": {"type": "int"}}
    env.exp["positions"] = {"main.0.0": env.exp["positions"]["main.3"]}
    code, _, lines = env.run()
    assert code == 0, lines
    sent = env.sent()
    assert len(sent) == 3
    assert {s["args"]["expect"]["provenance"]["position"] for s in sent} == {"main.0.0"}
    assert [s["args"]["callId"].rsplit("/", 1)[1] for s in sent] == ["main.0[0].0", "main.0[1].0", "main.0[2].0"]


# ---------------------------------------------------------------- the wait bound and ExpectAlreadyTrue

def test_wait_is_cancelled_after_timeout_plus_grace(env, monkeypatch):
    monkeypatch.setattr(interp, "GRACE_SLACK_MS", 100)
    monkeypatch.setenv("FAKE_WAIT_SLEEP", "3")
    code, res, lines = env.run()
    assert code == 1 and res.outcome == "failed" and res.error["code"] == "Cancelled", lines
    assert res.error["position"] == "main.2"


def test_expect_already_true_is_counted_and_can_halt(env, monkeypatch):
    monkeypatch.setenv("FAKE_ALREADY_TRUE", "1")
    code, res, lines = env.run()
    assert code == 0 and any("ExpectAlreadyTrue 1" in l for l in lines)
    env.log.unlink()
    code, res, lines = env.run(max_already_true=0)
    assert code == 1 and res.outcome == "halted" and res.error["code"] == "ExpectAlreadyTrueLimit"


def test_expect_already_true_limit_from_the_binding_and_the_command_line_override(env, monkeypatch):
    monkeypatch.setenv("FAKE_UI_LOG", str(env.log))
    monkeypatch.setenv("FAKE_ALREADY_TRUE", "1")
    code, res, lines = env.run(tamper=lambda ui: ui.update(maxExpectAlreadyTrue=0))
    assert code == 1 and res.outcome == "halted" and res.error["code"] == "ExpectAlreadyTrueLimit", lines
    assert res.error["timing"] == "MaybeAfterEffect"
    code, res, lines = env.run(tamper=lambda ui: ui.update(maxExpectAlreadyTrue=0), max_already_true=1)   # the option wins
    assert code == 0 and res.outcome == "succeeded", lines
    code, _, lines = env.run(tamper=lambda ui: ui.update(maxExpectAlreadyTrue=-1))                         # the schema refuses it
    assert code == 2 and any("U1" in l for l in lines)


# ---------------------------------------------------------------- load-time checks

def test_u1_hash_mismatch_and_missing_file(env):
    def bad_hash(ui):
        ui["selectors"]["sha256"] = "0" * 64
    assert "U1" in refused(env.run(tamper=bad_hash)[2])
    assert env.sent() == []

    def swap(ui):                                   # the expectations file is rewritten after it was pinned
        (env.dir / "g.expectations.json").write_text((env.dir / "g.expectations.json").read_text() + " ")
    assert "U1" in refused(env.run(tamper=swap)[2])          # the pin was computed before the rewrite
    assert env.sent() == []

    def gone(ui):
        ui["selectors"]["path"] = "nope.json"
    assert "cannot read" in refused(env.run(tamper=gone)[2])


def test_u1_schema_invalid_companion_files(env):
    env.sel = json.loads((EX / "invalid" / "regex-operator.selectors.json").read_text(encoding="utf-8"))
    assert "U1" in refused(env.run()[2])
    env.sel = json.loads((EX / "valid" / "gauntlet.selectors.json").read_text(encoding="utf-8"))
    env.exp = json.loads((EX / "invalid" / "approved-without-approver.expectations.json").read_text(encoding="utf-8"))
    assert "U1" in refused(env.run()[2])


def test_u1_binding_without_selectors_file(env):
    def drop(ui):
        del ui["selectors"]
    with pytest.raises(LoadError):
        env.build(tamper=drop)
        load_binding(env.dir / "binding.json")


def test_u2_unknown_reference_and_no_ui_section(env):
    env.prog = program([call(PRESS, Button={"$ui": "Gauntlet/Nope"})])
    text = refused(env.run()[2])
    assert "U2" in text and "Gauntlet/Nope" in text
    env.prog = program([call(PRESS, Button=SAVE)])
    env.use_exp = False
    b = json.loads(env.build().read_text())
    del b["ui"]
    (env.dir / "binding.json").write_text(json.dumps(b))
    from truestep_pywinauto.runner.check import check
    from truestep_pywinauto.runner.binding import Binding
    P, _ = check(env.prog, Binding(b, env.dir))
    assert any("U2" in p and "no ui section" in p for p in P)


def test_u2_uicontext_must_exist(env):
    env.prog["flows"]["main"]["body"][1]["uiContext"] = {"$ui": "Gauntlet/Gone"}
    assert "Gauntlet/Gone" in refused(env.run()[2])


def test_u3_stale_expectations(env):
    # a position that is not a call of the program (positions shifted)
    env.exp["positions"]["main.7"] = env.exp["positions"]["main.3"]
    assert "U3" in refused(env.run()[2])
    del env.exp["positions"]["main.7"]
    # another capability at the position
    env.exp["positions"]["main.3"]["capability"] = FOCUS
    assert "capability" in refused(env.run()[2])
    env.exp["positions"]["main.3"]["capability"] = PRESS
    # another target
    env.exp["positions"]["main.3"]["target"] = "Gauntlet/Name field"
    assert "target" in refused(env.run()[2])
    env.exp["positions"]["main.3"]["target"] = "Gauntlet/Save button"
    assert env.run()[0] == 0
    assert env.sent()                               # nothing ran in the refused attempts: only the final run wrote the log


def test_u3_target_selector_difference(env):
    env.sel["screens"]["Gauntlet"]["controls"]["Save button"]["path"][1]["match"]["Name"]["eq"] = "Other"
    text = refused(env.run()[2])
    assert "targetSelector" in text and "ExpectationsStale" in text
    assert env.sent() == []


def test_u3_refuses_before_the_first_call(env):
    env.exp["positions"]["main.3"]["capability"] = FOCUS
    refused(env.run()[2])
    assert env.sent() == []                         # main.0 would have run before main.3 if U3 were checked at call time


def test_u4_tool_must_declare_expect_and_kind(env):
    for a in env.catalog["actions"]:
        if a["id"] == "ui.press_button":
            a["expectKinds"] = ["windowAppears"]
    assert "U4" in refused(env.run()[2])
    for a in env.catalog["actions"]:
        if a["id"] == "ui.press_button":
            del a["expectKinds"]
            del a["inputSchema"]["properties"]["expect"]
    assert "does not declare an expect" in refused(env.run()[2])


def test_u5_implicit_target_needs_uicontext(env):
    del env.prog["flows"]["main"]["body"][1]["uiContext"]
    text = refused(env.run()[2])
    assert "U5" in text and "main.1" in text


# ---------------------------------------------------------------- U6 report

def test_u6_report_lists_windows_counts_and_strengths(env):
    env.floor = 8000
    env.prog["flows"]["main"]["body"][1]["args"]["TextToSend"] = "x{Tab}"
    code, _, lines = env.run()
    assert code == 0
    text = "\n".join(lines)
    assert "UI report (load time):" in text
    assert "approved=1, none=2, proposed=0, rejected=0, absent=0" in text      # the wait is not an effectful call
    assert "uiContext strength: element=1, screen=0" in text
    assert "main.3  " in text and "withinMs=8026" in text
    assert "Unverifiable: special key without an approved expect" in text


def test_command_line_prints_one_call_line_per_tool_call(env):
    code, res, lines = env.run()
    assert code == 0, lines
    calls = [l.split()[:4] for l in lines if l.startswith("CALL ")]
    assert [c[1:3] for c in calls] == [["main.0", "ui.focus_element"], ["main.1", "ui.send_keys"],
                                       ["main.2", "ui.wait_element"], ["main.3", "ui.press_button"]]
    assert all(c[3] for c in calls)
    assert lines.index(next(l for l in lines if l.startswith("OUTCOME"))) > lines.index(next(l for l in lines if l.startswith("CALL ")))
