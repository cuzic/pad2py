"""Gauntlet end to end on Linux (spec/ui.md): designer text -> converter -> derived expectations -> review and pin -> runner ->
the real UI tool logic over a fake UIA tree.

Nothing is stubbed between the pieces except the platform: the UI tools (`truestep_pywinauto.ui_server`) run in this process over the
fake backend of `ui_fakes`, and the runner reaches them through the reply objects the MCP server builds
(`ui_server.server.handle` and `to_result`), so the runner's own client code parses real replies.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import pathlib
import sys

import pytest

pytest.importorskip("mcp")
import expect_synth as syn  # noqa: E402
from truestep.flow import pad2flowir  # noqa: E402
from truestep.flow.expect import cli as expect_cli  # noqa: E402
from truestep.flow.expect import review  # noqa: E402
from truestep_pywinauto.runner.binding import load_binding  # noqa: E402
from truestep_pywinauto.runner.check import check  # noqa: E402
from truestep_pywinauto.runner.client import Servers  # noqa: E402
from truestep_pywinauto.runner.interp import Runner  # noqa: E402
from truestep_pywinauto.ui_server import catalog as ui_catalog  # noqa: E402
from truestep_pywinauto.ui_server.journal import Journal  # noqa: E402
from truestep_pywinauto.ui_server.server import handle, to_result  # noqa: E402
from truestep_pywinauto.ui_server.tools import UiTools  # noqa: E402
from ui_fakes import FakeBackend, FakeClock, N  # noqa: E402

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
FOCUS, SEND, WAIT, PRESS = ("pad.uiAutomation.focusTextField", "pad.mouseAndKeyboard.sendKeys.focusAndSendKeys",
                            "pad.uiAutomation.waitForWindowContent.windowToContainElement", "pad.uiAutomation.pressButton")
ERR = {"otherwise": "pad.uiAutomation.ActionFailed"}
ADAPTERS = {"flowirAdapters": "0.1", "adapters": [
    {"capability": FOCUS, "tool": "ui.focus_element", "args": {"target": {"selector": "TextField"}}, "result": {}, "errors": ERR},
    {"capability": SEND, "tool": "ui.send_keys", "args": {
        "text": {"from": "TextToSend"}, "delayMs": {"from": "DelayBetweenKeystrokes"}, "context": {"selector": "uiContext"}},
     "ignore": {"SendTextAsHardwareKeys": {"when": [False]}}, "result": {}, "errors": ERR},
    {"capability": WAIT, "tool": "ui.wait_element", "args": {
        "target": {"selector": "Element"}, "timeoutMs": {"expr": {"op": "mul", "args": [{"var": "TimeoutSeconds"}, 1000]}}},
     "result": {}, "errors": ERR},
    {"capability": PRESS, "tool": "ui.press_button", "args": {"target": {"selector": "Button"}, "simulate": {"from": "Simulate"}},
     "result": {}, "errors": ERR}]}
TOOL_OF = {FOCUS: "ui.focus_element", SEND: "ui.send_keys", WAIT: "ui.wait_element", PRESS: "ui.press_button"}
SAVED = "保存しました"


class InProcessServers(Servers):
    """The runner's client with the stdio session replaced by the UI tools of this process."""

    def __init__(self, binding, state, tools):
        super().__init__(binding, state)
        self.tools = tools

    async def _session(self, name):
        tools = self.tools

        class Session:
            async def call_tool(self, tool, payload):
                return to_result(*handle(tools, tool, dict(payload)))
        return Session()


class GauntletApp:
    """The fake Gauntlet window: a name field, a Save panel with the 保存 button, a status label. Pressing Save sets the label."""

    def __init__(self, journal_dir, label="Ready", saves=True, latency=0.02):
        self.clock = FakeClock()
        self.field = N("", "Edit", class_name="WindowsForms10.EDIT.app.0.141b42a_r8_ad1")
        self.button = N("保存", "Button")
        self.panel = N("Save panel", "Pane", [self.button], class_name="WindowsForms10.Window.8.app.0.141b42a_r8_ad1")
        self.label = N(label, "Text", automation_id="lblStatus")
        self.window = N("Gauntlet", "Window", [self.field, self.panel, self.label], process_name="Gauntlet")
        self.be = FakeBackend(self.clock, [self.window])
        self.be.focus = self.be.fg = self.window
        self.be.values[self.field.runtime_id] = ""
        self.be.caret[self.field.runtime_id] = "end"

        def on_send(keys):                       # keys typed as plain text land in the focused field
            if self.be.focus.same(self.field) and "{" not in keys and "^" not in keys:
                self.be.values[self.field.runtime_id] += keys
        self.be.on_send = on_send
        if saves:
            self.be.on_click = lambda n: self.clock.at(self.clock.now() + latency, lambda: setattr(self.label, "name", SAVED))
        journal = Journal(str(journal_dir), self.clock, owner=lambda: {"pid": 1, "start": "s"}, alive=lambda o: True)
        self.tools = UiTools(self.be, journal, self.clock)


class Pipeline:
    """The tool chain in one directory: convert, derive, review, pin, run."""

    def __init__(self, tmp):
        self.dir = tmp
        d = tmp
        assert pad2flowir.main([str(HERE / "fixtures" / "gauntlet_designer.txt"), "-o", str(d / "g.program.json"),
                                "--report", str(d / "g.report.json"), "--selectors", str(d / "g.selectors.json")]) == 0
        self.program = json.loads((d / "g.program.json").read_text(encoding="utf-8"))
        (d / "pad.catalog.json").write_bytes((ROOT / "catalogs" / "pad.catalog.json").read_bytes())
        (d / "ui.catalog.json").write_text(json.dumps(ui_catalog.build()), encoding="utf-8")
        (d / "ui.adapters.json").write_text(json.dumps(ADAPTERS), encoding="utf-8")
        self.binding_path = d / "binding.json"
        sel_bytes = (d / "g.selectors.json").read_bytes()
        b = {"flowirBinding": "0.1", "name": "gauntlet", "catalogs": [{"path": "pad.catalog.json"}, {"path": "ui.catalog.json"}],
             "adapters": [{"path": "ui.adapters.json"}],
             "servers": {"ui": {"transport": "stdio", "command": [sys.executable, "-c", "pass"], "version": "test"}},
             "capabilities": {c: {"server": "ui", "tool": t, "adapter": f"{c}/{t}"} for c, t in TOOL_OF.items()},
             "ui": {"selectors": {"path": "g.selectors.json", "sha256": hashlib.sha256(sel_bytes).hexdigest()}}}
        self.set_binding(b)

    def set_binding(self, b):
        self.binding_path.write_text(json.dumps(b, indent=1), encoding="utf-8")

    def binding_doc(self):
        return json.loads(self.binding_path.read_text(encoding="utf-8"))

    def derive(self):
        d = self.dir
        runs = []
        for i, (value, latency, iid) in enumerate((("Alpha", 20, "A"), ("Beta", 26, "B")), 1):
            syn.gauntlet_run(value, latency=latency).write(d / f"r{i}.jsonl")
            runs += ["--run", str(syn.meta(d / f"r{i}.run.json", f"r{i}", iid, value, f"r{i}.jsonl"))]
        assert expect_cli.main(["derive", "--program", str(d / "g.program.json"), "--selectors", str(d / "g.selectors.json"),
                                "--out", str(d / "g.expectations.json"), *runs]) == 0
        return json.loads((d / "g.expectations.json").read_text(encoding="utf-8"))

    def review(self, *flags):
        return expect_cli.main(["review", str(self.dir / "g.expectations.json"), "--by", "reviewer", "--pin", str(self.binding_path), *flags])

    def run(self, app, run_id="run1", **runner_kw):
        binding = load_binding(self.binding_path)
        problems, _warnings = check(self.program, binding)
        assert problems == []
        srv = InProcessServers(binding, self.dir / "state", app.tools)
        runner = Runner(self.program, binding, srv, run_id, **runner_kw)
        res = asyncio.run(runner.run({}))
        return res, srv, runner


@pytest.fixture
def pipe(tmp_path):
    return Pipeline(tmp_path)


def verdicts(srv):
    return [(r["tool"], r["status"], r["reason"]) for r in srv.records]


def test_shipped_catalog_has_the_ui_flags_the_runner_reads(pipe):
    b = load_binding(pipe.binding_path)
    assert b.tools[SEND]["implicitTarget"] is True and b.tools[FOCUS]["setsFocus"] is True
    assert not b.tools[PRESS].get("implicitTarget") and not b.tools[WAIT].get("setsFocus")
    # the converter put the uiContext that the flag demands on the send, and nowhere else
    ctx = [(s["capability"], s["uiContext"]) for s in pipe.program["flows"]["main"]["body"] if "uiContext" in s]
    assert ctx == [(SEND, {"$ui": "Gauntlet/Name field"})]


def test_gauntlet_from_designer_text_to_verified_calls(pipe, tmp_path):
    doc = pipe.derive()
    assert set(doc["positions"]) == {"main.0", "main.1", "main.2", "main.3"}
    assert doc["positions"]["main.3"]["expect"]["match"] == {"name": SAVED}
    assert all(p["approval"] == {"state": "proposed"} for p in doc["positions"].values())
    assert pipe.review("--approve-all") == 0
    pin = pipe.binding_doc()["ui"]["expectations"]
    assert pin["path"] == "g.expectations.json"

    app = GauntletApp(tmp_path / "journal")
    res, srv, runner = pipe.run(app)
    assert res.outcome == "succeeded", res.error
    assert verdicts(srv) == [("ui.focus_element", "Verified", None),
                             ("ui.send_keys", "Verified", None),                  # the tool's own read-back
                             ("ui.wait_element", "Unverifiable", "Declared"),
                             ("ui.press_button", "Verified", None)]                # the approved expectation, observed
    assert app.be.values[app.field.runtime_id] == "Yamada"
    assert len(app.be.clicked) == 1 and app.label.name == SAVED
    states = {c["staticPosition"]: c["expectState"] for c in runner.ui_calls}
    assert states == {"main.0": "none", "main.1": "none", "main.2": "none", "main.3": "approved"}
    assert runner.already_true() == 0


def test_unapproved_expectation_is_unverifiable_and_still_runs(pipe, tmp_path):
    pipe.derive()
    assert pipe.review("--reject", "main.3", "--approve", "main.0", "--approve", "main.1", "--approve", "main.2") == 0
    res, srv, runner = pipe.run(GauntletApp(tmp_path / "journal"))
    assert res.outcome == "succeeded"
    assert verdicts(srv)[3] == ("ui.press_button", "Unverifiable", "NoValidatedExpect")
    assert [c["expectState"] for c in runner.ui_calls if c["staticPosition"] == "main.3"] == ["rejected"]
    assert verdicts(srv)[1][1] == "Verified"                                      # the own check does not need the file


def test_proposed_only_is_not_applied(pipe, tmp_path):
    pipe.derive()
    path = pipe.dir / "g.expectations.json"
    review.pin(pipe.binding_path, path, hashlib.sha256(path.read_bytes()).hexdigest())      # pinned but nobody approved it
    res, srv, runner = pipe.run(GauntletApp(tmp_path / "journal"))
    assert res.outcome == "succeeded"
    assert verdicts(srv)[3] == ("ui.press_button", "Unverifiable", "NoValidatedExpect")
    assert {c["expectState"] for c in runner.ui_calls} == {"proposed"}


def test_stale_label_is_expect_already_true_and_the_binding_limit_halts(pipe, tmp_path):
    pipe.derive()
    assert pipe.review("--approve-all") == 0
    stale = GauntletApp(tmp_path / "j1", label=SAVED)                              # the previous run's label is still there
    res, srv, runner = pipe.run(stale)
    assert res.outcome == "succeeded"
    assert verdicts(srv)[3] == ("ui.press_button", "Unverifiable", "ExpectAlreadyTrue")
    assert runner.already_true() == 1
    b = pipe.binding_doc()
    b["ui"]["maxExpectAlreadyTrue"] = 0                                            # ui.md 8.2: halt instead of counting
    pipe.set_binding(b)
    res, srv, runner = pipe.run(GauntletApp(tmp_path / "j2", label=SAVED), run_id="run2")
    assert res.outcome == "halted" and res.error["code"] == "ExpectAlreadyTrueLimit"


def test_label_that_never_appears_halts_with_verification_failed(pipe, tmp_path):
    pipe.derive()
    assert pipe.review("--approve-all") == 0
    res, srv, _ = pipe.run(GauntletApp(tmp_path / "journal", saves=False))
    assert res.outcome == "halted" and res.error["code"] == "VerificationFailed" and res.error["position"] == "main.3"
