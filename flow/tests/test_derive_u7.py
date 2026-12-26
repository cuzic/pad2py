"""Window-target anchors, tool-observed positions and launch checks (spec/ui.md 3.3, 7, 11, 12).

A synthetic application "Life": one window, one document. Reference runs are built in code
(no fixture files): key events carry the `app.exe` of the process that received them, and the
programs mix launches, window-target sends, get/close windows and a target-less call.
"""

from __future__ import annotations

import asyncio
import copy
import json
from pathlib import Path
from types import SimpleNamespace

import expect_synth as syn
import pytest

from truestep.flow.expect import derive as derive_mod
from truestep.flow.expect.analysis import analyze_run
from truestep.flow.expect.derive import RunSpec, derive
from truestep.flow.expect.events import EventFormatError, read_events
from truestep.flow.expect.program import collect_calls, target_of
from truestep.flow.expect.readers import wintrail
from truestep.flow.expect.selectors import resolve
from truestep_pywinauto.runner import adapters as runner_adapters
from truestep_pywinauto.runner import errors, uiside
from truestep_pywinauto.runner.check import check
from truestep_pywinauto.runner.interp import Runner

SPEC = Path(__file__).parent.parent / "spec"

RUNAPP = "pad.system.runApplication.runApplication"
FOCUS = "pad.uiAutomation.focusTextField"
SEND = "pad.mouseAndKeyboard.sendKeys.focusAndSendKeys"
SEND_BY_INST = "pad.mouseAndKeyboard.sendKeys.focusAndSendKeysByInstanceOrHandle"
GETWIN = "pad.uiAutomation.getWindow.getUseTimeout"
CLOSEWIN = "pad.uiAutomation.closeWindow.closeByTitleClass"
SETTEXT = "pad.uiAutomation.populateTextField.simulatePopulateTextField"

NOTEPAD_PATH = "C:\\Windows\\System32\\notepad.exe"

DOC = {"kind": "Element", "ref": "e1", "name": "Text Editor", "controlType": "Document", "className": "Edit"}
WIN = {"kind": "Window", "ref": "w1", "name": "Untitled - Notepad", "className": "Notepad"}


def call(cap, args=None, ui_context=None):
    s = {"kind": "call", "capability": cap, "args": args or {}}
    if ui_context is not None:
        s["uiContext"] = {"$ui": ui_context}
    return s


def program(*stmts):
    return {"truestepFlow": "0.1", "name": "life", "entry": "main", "flows": {"main": {"body": list(stmts)}}}


def screen(window_match, controls=True):
    s = {"window": [{"controlType": "Window", "match": window_match}]}
    if controls:
        s["controls"] = {"Doc": {"controlType": "Document",
                                 "path": [{"controlType": "Document", "match": {"ClassName": {"eq": "Edit"}}}]}}
    return s


def selectors(note_win, extra_screens=None):
    screens = {"NoteWin": screen(note_win)}
    for name, match in (extra_screens or {}).items():
        screens[name] = screen(match)
    return {"flowSelectors": "0.1", "screens": screens}


NOTE_WIN = {"Name": {"eq": "Untitled - Notepad"}, "ClassName": {"eq": "Notepad"}, "ProcessName": {"eq": "Notepad"}}
SYNTH_WIN = {"Name": {"eq": "Untitled - Notepad"}, "ClassName": {"eq": "Notepad"}}


def key(rec, ms, exe="notepad.exe", subject=DOC, **kw):
    n = rec.add(ms, "key", dict(subject), actor="user", payload={"kind": "Input"}, **kw)
    if exe is None:
        del rec.events[n - 1]["app"]
    else:
        rec.events[n - 1]["app"] = {"pid": syn.PID, "exe": exe}
    return n


def title_starred(rec, ms, caused_by, latency=None, before="Untitled - Notepad", after="*Untitled - Notepad"):
    rec.add(ms, "title_change", {**WIN, "name": after}, causedBy=caused_by, causeConfidence="sameProcess",
            before=syn.text(before), after=syn.text(after))


def rows_of(tmp, prog, sel, rec, name="r1"):
    p = tmp / f"{name}.jsonl"
    rec.write(p)
    return analyze_run(collect_calls(prog), sel, read_events(p, "wintrail"), syn.T0, "v1")


def derive_two(tmp, prog, sel, recs, values=("v1", "v2")):
    runs = []
    for i, (rec, v) in enumerate(zip(recs, values), 1):
        p = tmp / f"r{i}.jsonl"
        rec.write(p)
        runs.append(RunSpec(id=f"r{i}", events_path=p, fmt="wintrail", start=syn.T0, start_label=None,
                            input_id=chr(64 + i), input_value=v, values_window=False))
    return derive(prog, sel, runs)


def life_rec(latency, first_exe="notepad.exe"):
    """Launch, one window-target send, get, instance send, close, set_text, one target-less send."""
    r = syn.Rec()
    r.add(-1500, "foreground", dict(WIN))
    k1 = key(r, 500, first_exe)
    title_starred(r, 500 + latency, k1)
    k3 = key(r, 1500, "notepad.exe")
    title_starred(r, 1520, k3, before="*Untitled - Notepad", after="*Untitled - Notepad")
    return r


def life_program():
    return program(
        call(RUNAPP, {"ApplicationPath": NOTEPAD_PATH}),
        call(SEND, {"TextToSend": "Hello"}, "NoteWin"),
        call(GETWIN, {"Control": {"$ui": "NoteWin"}}),
        call(SEND_BY_INST, {"WindowInstance": {"var": "w"}, "TextToSend": "xy"}, "NoteWin"),
        call(CLOSEWIN, {"Control": {"$ui": "NoteWin"}}),
        call(SETTEXT, {"TextField": {"$ui": "NoteWin/Doc"}, "Text": "xy"}),
        call(SEND_BY_INST, {"WindowInstance": {"var": "w"}, "TextToSend": "z"}),
    )


# --- rule 1: the exe of the nearest preceding RunApplication in the same block --------------------


def test_rule1_skips_mismatched_and_appless_keys(tmp_path):
    prog = program(call(RUNAPP, {"ApplicationPath": NOTEPAD_PATH}), call(SEND, {"TextToSend": "Hi"}, "NoteWin"))
    sel = selectors(NOTE_WIN)
    r = syn.Rec()
    r.add(-1500, "foreground", dict(WIN))
    key(r, 500, "other.exe")
    key(r, 600, None)
    k = key(r, 700, "C:\\Windows\\System32\\NOTEPAD.EXE")
    rows = rows_of(tmp_path, prog, sel, r)
    assert rows["main.1"].anchor is not None and rows["main.1"].anchor.seq == k


def test_rule1_beats_the_screen_process_name(tmp_path):
    prog = program(call(RUNAPP, {"ApplicationPath": "C:\\Windows\\System32\\calc.exe"}),
                   call(SEND, {"TextToSend": "Hi"}, "NoteWin"))
    sel = selectors(NOTE_WIN)                       # ProcessName eq Notepad must lose to rule 1
    r = syn.Rec()
    r.add(-1500, "foreground", dict(WIN))
    key(r, 500, "notepad.exe")
    k = key(r, 700, "calc.exe")
    rows = rows_of(tmp_path, prog, sel, r)
    assert rows["main.1"].anchor is not None and rows["main.1"].anchor.seq == k


def test_rule1_exe_without_a_match_does_not_fall_through_to_rule2(tmp_path):
    prog = program(call(FOCUS, {"TextField": {"$ui": "NoteWin/Doc"}}),
                   call(RUNAPP, {"ApplicationPath": "C:\\Tools\\missing.exe"}),
                   call(SEND, {"TextToSend": "Hi"}, "NoteWin"))
    sel = selectors(NOTE_WIN)
    recs = []
    for _ in (1, 2):
        r = syn.Rec()
        r.add(-1500, "foreground", dict(WIN))
        r.add(300, "focus", dict(DOC), actor="app")
        key(r, 500, "notepad.exe")                  # matches rule 2 and rule 3; neither must be used
        recs.append(r)
    doc = derive_two(tmp_path, prog, sel, recs)
    assert (doc["positions"]["main.2"]["expect"], doc["positions"]["main.2"]["none"]) == (None, "AlignmentFailed")


def test_rule1_skips_a_non_literal_launch(tmp_path):
    prog = program(call(RUNAPP, {"ApplicationPath": {"var": "P"}}),
                   call(RUNAPP, {"ApplicationPath": "C:\\Tools\\real.exe"}),
                   call(SEND, {"TextToSend": "Hi"}, "NoteWin"))
    sel = selectors(SYNTH_WIN)
    r = syn.Rec()
    r.add(-1500, "foreground", dict(WIN))
    k = key(r, 500, "real.exe")
    rows = rows_of(tmp_path, prog, sel, r)
    assert rows["main.2"].anchor is not None and rows["main.2"].anchor.seq == k


def test_launch_in_another_block_is_not_used():
    prog = {"truestepFlow": "0.1", "name": "life", "entry": "main", "flows": {"main": {"body": [
        call(RUNAPP, {"ApplicationPath": NOTEPAD_PATH}),
        {"kind": "if", "cond": True, "then": [call(SEND, {"TextToSend": "Hi"}, "NoteWin")]},
    ]}}}
    by_pos = {s.position: s for s in collect_calls(prog)}
    assert by_pos["main.1.t.0"].run_app_exe is None
    same = program(call(RUNAPP, {"ApplicationPath": NOTEPAD_PATH}), call(SEND, {"TextToSend": "Hi"}, "NoteWin"))
    assert {s.position: s for s in collect_calls(same)}["main.1"].run_app_exe == "notepad"


# --- rule 2: the screen window's ProcessName --------------------------------------------------------


def test_rule2_anchors_without_a_launch(tmp_path):
    prog = program(call(SEND, {"TextToSend": "Hi"}, "NoteWin"))
    sel = selectors(NOTE_WIN)
    recs = []
    for lat in (27, 7):
        r = syn.Rec()
        r.add(-1500, "foreground", dict(WIN))
        key(r, 500, "other.exe")
        k = key(r, 700, "NOTEPAD.EXE")
        title_starred(r, 700 + lat, k)
        recs.append(r)
    doc = derive_two(tmp_path, prog, sel, recs)
    p = doc["positions"]["main.0"]
    assert p["expect"] == {"kind": "elementAppears", "scope": "targetWindow", "match": {"name": "*Untitled - Notepad"},
                           "element": None, "withinMs": 5027}
    assert p["evidence"] == {"verb": "title_change", "latencyMs": [27, 7], "cause": "sameProcess", "runs": 2, "proxy": True}


def test_two_process_names_fall_back_to_rule3(tmp_path):
    sel = {"flowSelectors": "0.1", "screens": {"NoteWin": {
        "window": [{"controlType": "Window", "match": {"Name": {"eq": "W"}, "ProcessName": {"eq": "Notepad"}}},
                   {"controlType": "Window", "match": {"ProcessName": {"eq": "calc"}}}],
        "controls": {"Doc": {"controlType": "Document",
                             "path": [{"controlType": "Document", "match": {"ClassName": {"eq": "Edit"}}}]}}}}}
    prog = program(call(FOCUS, {"TextField": {"$ui": "NoteWin/Doc"}}), call(SEND, {"TextToSend": "Hi"}, "NoteWin"))
    r = syn.Rec()
    r.add(-1500, "foreground", dict(WIN))
    r.add(300, "focus", dict(DOC), actor="app")
    k = key(r, 500, "other.exe")                    # matches neither name; rule 3 must still align
    rows = rows_of(tmp_path, prog, sel, r)
    assert rows["main.1"].anchor is not None and rows["main.1"].anchor.seq == k


def test_non_eq_process_name_is_ignored(tmp_path):
    sel = selectors({"Name": {"eq": "W"}, "ProcessName": {"contains": "note"}})
    prog = program(call(FOCUS, {"TextField": {"$ui": "NoteWin/Doc"}}), call(SEND, {"TextToSend": "Hi"}, "NoteWin"))
    r = syn.Rec()
    r.add(-1500, "foreground", dict(WIN))
    r.add(300, "focus", dict(DOC), actor="app")
    k = key(r, 500, "other.exe")
    rows = rows_of(tmp_path, prog, sel, r)
    assert rows["main.1"].anchor is not None and rows["main.1"].anchor.seq == k


# --- rule 3: the element the flow touched last -----------------------------------------------------


def test_rule3_uses_the_last_touched_element(tmp_path):
    prog = program(call(FOCUS, {"TextField": {"$ui": "NoteWin/Doc"}}), call(SEND, {"TextToSend": "Hi"}, "NoteWin"))
    sel = selectors(SYNTH_WIN)
    r = syn.Rec()
    r.add(-1500, "foreground", dict(WIN))
    r.add(300, "focus", dict(DOC), actor="app")
    k = key(r, 500, "other.exe")
    rows = rows_of(tmp_path, prog, sel, r)
    assert rows["main.1"].anchor is not None and rows["main.1"].anchor.seq == k


def test_rule3_without_a_touch_is_alignment_failed(tmp_path):
    prog = program(call(SEND, {"TextToSend": "Hi"}, "NoteWin"))
    sel = selectors(SYNTH_WIN)
    recs = []
    for _ in (1, 2):
        r = syn.Rec()
        r.add(-1500, "foreground", dict(WIN))
        key(r, 500, "other.exe")
        recs.append(r)
    doc = derive_two(tmp_path, prog, sel, recs)
    assert (doc["positions"]["main.0"]["expect"], doc["positions"]["main.0"]["none"]) == (None, "AlignmentFailed")


def test_an_exe_anchored_send_keeps_the_last_touched_element(tmp_path):
    sel = selectors({"Name": {"eq": "A"}, "ProcessName": {"eq": "aaa"}},
                    {"NoteWinB": {"Name": {"eq": "B"}, "ClassName": {"eq": "Notepad"}}})
    prog = program(call(FOCUS, {"TextField": {"$ui": "NoteWin/Doc"}}),
                   call(SEND, {"Control": {"$ui": "NoteWin"}, "TextToSend": "1"}),   # explicit window target
                   call(SEND, {"TextToSend": "2"}, "NoteWinB"))
    r = syn.Rec()
    r.add(-1500, "foreground", dict(WIN))
    r.add(300, "focus", dict(DOC), actor="app")
    key(r, 400, "other.exe")
    k1 = key(r, 500, "aaa.exe")
    k2 = key(r, 700, "other.exe")
    rows = rows_of(tmp_path, prog, sel, r)
    assert rows["main.1"].anchor is not None and rows["main.1"].anchor.seq == k1
    assert rows["main.2"].anchor is not None and rows["main.2"].anchor.seq == k2


# --- the full life program: anchors, tool entries, set_text, target-less calls --------------------


def test_life_program_positions(tmp_path):
    doc = derive_two(tmp_path, life_program(), selectors(NOTE_WIN), [life_rec(27), life_rec(7)])
    p = doc["positions"]
    assert set(p) == {"main.1", "main.2", "main.3", "main.4", "main.5"}      # no launch, no target-less send
    assert p["main.1"]["expect"]["match"] == {"name": "*Untitled - Notepad"}
    for pos in ("main.2", "main.4"):
        assert p[pos]["expect"] is None and p[pos]["none"] == "VerifiedByTool", pos
        assert p[pos]["approval"] == {"state": "proposed"} and p[pos]["origin"] == "derived"
        assert "note" not in p[pos] and "dropped" not in p[pos]
    assert p["main.2"]["target"] == "NoteWin"
    assert p["main.2"]["targetSelector"] == resolve(selectors(NOTE_WIN), "NoteWin")
    assert (p["main.5"]["expect"], p["main.5"]["none"]) == (None, "NotDerivable")
    assert (p["main.3"]["expect"], p["main.3"]["none"]) == (None, "NoEffectObserved")   # anchored, title already changed


def test_life_program_anchors(tmp_path):
    prog, sel = life_program(), selectors(NOTE_WIN)
    r = life_rec(27)
    rows = rows_of(tmp_path, prog, sel, r)
    assert rows["main.1"].anchor is not None and rows["main.1"].anchor.verb == "key"
    assert rows["main.3"].anchor is not None and rows["main.3"].anchor.verb == "key"
    assert rows["main.3"].anchor.seq > rows["main.1"].anchor.seq
    assert all(rows[pos].tool_verified for pos in ("main.2", "main.4"))
    assert rows["main.5"].unknown is True


def test_targetless_calls_have_no_position(tmp_path):
    prog = program(call(RUNAPP, {"ApplicationPath": NOTEPAD_PATH}),
                   call(SEND_BY_INST, {"WindowInstance": {"var": "w"}, "TextToSend": "z"}))
    r = syn.Rec()
    r.add(-1500, "foreground", dict(WIN))
    key(r, 500, "notepad.exe")
    doc = derive_two(tmp_path, prog, selectors(NOTE_WIN), [r, r])
    assert doc["positions"] == {}


# --- uiContext wins (derive and runner agree) -------------------------------------------------------


def test_target_of_prefers_uicontext():
    s = {"kind": "call", "capability": SEND, "args": {"TextField": {"$ui": "S/A"}}, "uiContext": {"$ui": "S/B"}}
    assert target_of(s) == ("S/B", True)
    assert target_of({"kind": "call", "capability": SEND, "args": {"TextField": {"$ui": "S/A"}}}) == ("S/A", False)


def test_call_target_prefers_uicontext():
    binding = SimpleNamespace(tools={})
    ad = {"args": {"target": {"selector": "TextField"}}}
    s = {"kind": "call", "capability": SEND, "args": {"TextField": {"$ui": "S/A"}}, "uiContext": {"$ui": "S/B"}}
    assert uiside.call_target(s, ad, binding) == ("S/B", True)
    assert uiside.call_target({"kind": "call", "capability": SEND, "args": {"TextField": {"$ui": "S/A"}}},
                              ad, binding) == ("S/A", False)
    assert uiside.call_target({"kind": "call", "capability": SEND, "args": {}, "uiContext": {"$ui": "S/B"}},
                              ad, binding) == ("S/B", True)     # no implicitTarget flag needed
    assert uiside.call_target({"kind": "call", "capability": SEND, "args": {}}, ad, binding) == (None, False)


# --- the neutral event's app -----------------------------------------------------------------------


def test_wintrail_maps_app_pid_exe_title():
    obj = {"t": "2026-11-25T15:18:25.563+00:00", "seq": 3, "verb": "key",
           "app": {"pid": 7, "exe": "notepad.exe", "title": "Untitled - Notepad"},
           "subject": {"kind": "Element", "ref": "e1", "controlType": "Document"}}
    e = wintrail.map_event(obj)
    assert e.app == {"pid": 7, "exe": "notepad.exe", "title": "Untitled - Notepad"}
    assert e.subject["processId"] == 7


def test_wintrail_without_app_maps_none():
    obj = {"t": "2026-11-25T15:18:25.563+00:00", "seq": 3, "verb": "key",
           "subject": {"kind": "Element", "ref": "e1"}}
    e = wintrail.map_event(obj)
    assert e.app is None and "processId" not in e.subject


def test_neutral_app_must_be_an_object():
    from truestep.flow.expect.events import from_neutral

    obj = {"t": "2026-11-25T15:18:25.563+00:00", "seq": 1, "verb": "key", "app": {"pid": 1, "exe": "a.exe"}}
    assert from_neutral(obj).app == {"pid": 1, "exe": "a.exe"}
    with pytest.raises(EventFormatError):
        from_neutral({**obj, "app": "a.exe"})


# --- U7: the launch allowlist ----------------------------------------------------------------------

RUNAPP_AD = {"capability": RUNAPP, "tool": "ui.run_application",
             "args": {"path": {"from": "ApplicationPath"}, "commandArgs": {"from": "Arguments"}},
             "result": {}, "errors": {}}


class StubBinding:
    def __init__(self, raw=None, entries=None, adapters=None, tools=None, ui=None):
        self.raw = raw or {}
        self._entries, self._adapters, self.tools, self.ui = entries or {}, adapters or {}, tools or {}, ui
        self.servers = {"s": {"transport": "stdio", "command": ["x"]}}

    def entry(self, cap):
        return self._entries.get(cap)

    def adapter_for(self, cap):
        return self._adapters.get(cap)

    def requires_call_id(self, tool):
        return False


def runapp_binding(ui, adapter=RUNAPP_AD):
    entries = {RUNAPP: {"server": "s", "tool": "ui.run_application"}}
    adapters = {} if adapter is None else {RUNAPP: adapter}
    return StubBinding({"ui": ui} if ui is not None else {}, entries, adapters)


@pytest.mark.parametrize("ui", [None, {}, {"selectors": {"path": "s", "sha256": "0" * 64}},
                                   {"launch": {}}, {"launch": {"allow": []}}])
def test_u7_refuses_without_an_allowlist(ui):
    b = runapp_binding(ui)
    prog = program(call(RUNAPP, {"ApplicationPath": NOTEPAD_PATH}))
    problems = uiside.check_program(prog, b)
    assert len(problems) == 1 and problems[0].startswith("U7: main.0") and "ui.launch.allow" in problems[0]
    assert uiside.u7_warnings(prog, b) == []


@pytest.mark.parametrize(("entry", "args", "ok"), [
    ({"name": "notepad"}, {"ApplicationPath": NOTEPAD_PATH}, True),
    ({"name": "notepad"}, {"ApplicationPath": "C:/Tools/NOTEPAD.EXE"}, True),
    ({"name": "notepad.exe"}, {"ApplicationPath": NOTEPAD_PATH}, True),
    ({"path": "C:\\Windows\\System32\\notepad.exe"}, {"ApplicationPath": "c:/windows/system32/NOTEPAD.exe"}, True),
    ({"name": "notepad", "sha256": "0" * 64}, {"ApplicationPath": NOTEPAD_PATH}, True),   # sha256 is runtime-only
    ({"name": "calc"}, {"ApplicationPath": NOTEPAD_PATH}, False),
    ({"path": "C:\\Tools\\app.exe"}, {"ApplicationPath": NOTEPAD_PATH}, False),
    ({"args": "any"}, {"ApplicationPath": NOTEPAD_PATH}, False),                          # no name, no path
    ({"name": "notepad", "args": "maybe"}, {"ApplicationPath": NOTEPAD_PATH}, False),     # unknown rule fails closed
    ({"name": "notepad"}, {"ApplicationPath": NOTEPAD_PATH, "Arguments": "--flag"}, False),
    ({"name": "notepad"}, {"ApplicationPath": NOTEPAD_PATH, "Arguments": ""}, True),
    ({"name": "notepad"}, {"ApplicationPath": NOTEPAD_PATH}, True),
    ({"name": "notepad", "args": "any"}, {"ApplicationPath": NOTEPAD_PATH, "Arguments": "--flag"}, True),
    ({"name": "notepad"}, {"ApplicationPath": 5}, False),                                 # a non-string matches nothing
    ({"name": "notepad"}, {}, False),                                                    # no path at all
])
def test_u7_literal_match(entry, args, ok):
    b = runapp_binding({"launch": {"allow": [entry]}})
    prog = program(call(RUNAPP, dict(args)))
    problems = [p for p in uiside.check_program(prog, b) if p.startswith("U7")]
    assert (problems == []) == ok, problems
    assert uiside.u7_warnings(prog, b) == []


def test_u7_checks_every_call():
    b = runapp_binding({"launch": {"allow": [{"name": "notepad"}]}})
    prog = program(call(RUNAPP, {"ApplicationPath": NOTEPAD_PATH}),
                   call(RUNAPP, {"ApplicationPath": "C:\\Tools\\other.exe"}))
    problems = [p for p in uiside.check_program(prog, b) if p.startswith("U7")]
    assert len(problems) == 1 and problems[0].startswith("U7: main.1")


def test_u7_non_literal_path_warns_and_passes():
    b = runapp_binding({"launch": {"allow": [{"name": "notepad"}]}})
    prog = program(call(RUNAPP, {"ApplicationPath": {"var": "P"}}))
    assert [p for p in uiside.check_program(prog, b) if p.startswith("U7")] == []
    warnings = uiside.u7_warnings(prog, b)
    assert len(warnings) == 1 and warnings[0].startswith("U7: main.0") and "non-literal" in warnings[0]


def test_u7_warnings_surface_exactly_once_through_check():
    b = runapp_binding({"launch": {"allow": [{"name": "notepad"}]}})
    prog = program(call(RUNAPP, {"ApplicationPath": {"var": "P"}}))
    prog["globals"] = {"P": {"type": "any"}}
    P, W = check(prog, b)
    assert P == []
    assert W == uiside.u7_warnings(prog, b) and len(W) == 1
    assert "U7" not in "\n".join(uiside.format_report(uiside.report(prog, b)))   # no report-side duplicate


def test_u7_unknown_command_args_pass_for_none():
    b = runapp_binding({"launch": {"allow": [{"name": "notepad"}]}})     # args defaults to "none"
    prog = program(call(RUNAPP, {"ApplicationPath": NOTEPAD_PATH, "Arguments": {"var": "A"}}))
    assert [p for p in uiside.check_program(prog, b) if p.startswith("U7")] == []   # the server enforces it


def test_u7_identity_adapter_const_and_expr():
    b = runapp_binding({"launch": {"allow": [{"name": "notepad"}]}}, adapter=None)
    assert [p for p in uiside.check_program(program(call(RUNAPP, {"path": NOTEPAD_PATH})), b)
            if p.startswith("U7")] == []
    assert len([p for p in uiside.check_program(program(call(RUNAPP, {"path": "C:\\x\\y.exe"})), b)
                if p.startswith("U7")]) == 1
    const_ad = {"capability": RUNAPP, "tool": "ui.run_application", "args": {"path": {"const": NOTEPAD_PATH}},
                "result": {}, "errors": {}}
    b = runapp_binding({"launch": {"allow": [{"name": "notepad"}]}}, adapter=const_ad)
    assert [p for p in uiside.check_program(program(call(RUNAPP, {})), b) if p.startswith("U7")] == []
    expr_ad = {"capability": RUNAPP, "tool": "ui.run_application",
               "args": {"path": {"expr": {"op": "?", "args": []}}}, "result": {}, "errors": {}}
    b = runapp_binding({"launch": {"allow": [{"name": "notepad"}]}}, adapter=expr_ad)
    prog = program(call(RUNAPP, {"ApplicationPath": NOTEPAD_PATH}))
    assert [p for p in uiside.check_program(prog, b) if p.startswith("U7")] == []
    assert len(uiside.u7_warnings(prog, b)) == 1


def test_u7_ignores_other_tools():
    b = StubBinding({}, {FOCUS: {"server": "s", "tool": "ui.focus_element"}}, {}, {})
    prog = program(call(FOCUS, {}))
    assert uiside.check_program(prog, b) == [] and uiside.u7_warnings(prog, b) == []


# --- the arguments the runner supplies -------------------------------------------------------------

ALLOW = [{"name": "notepad", "args": "none"}]


def allow_binding(**ui_extra):
    ui = {"launch": {"allow": copy.deepcopy(ALLOW)}}
    ui.update(ui_extra)
    return StubBinding({"ui": ui})


def test_runner_hands_allow_to_run_application():
    b = allow_binding()
    assert uiside.runner_tool_args(b, "ui.run_application", []) == {"allow": ALLOW}
    got = uiside.runner_tool_args(b, "ui.run_application", [])
    got["allow"].append({"name": "evil"})                       # a copy: the binding is untouched
    assert b.raw["ui"]["launch"]["allow"] == ALLOW
    assert uiside.runner_tool_args(StubBinding({}), "ui.run_application", []) == {}


def test_runner_hands_own_pids_to_close_window_only_when_flagged():
    b = allow_binding(close={"ownPidsOnly": True})
    assert uiside.runner_tool_args(b, "ui.close_window", [12, 34]) == {"ownPids": [12, 34]}
    assert uiside.runner_tool_args(allow_binding(close={"ownPidsOnly": False}), "ui.close_window", [12]) == {}
    assert uiside.runner_tool_args(allow_binding(), "ui.close_window", [12]) == {}
    assert uiside.runner_tool_args(b, "ui.send_keys", [12]) == {}


def test_runner_collects_pids_of_launched_applications():
    pids: list = []
    uiside.record_launch_pid(pids, "ui.run_application", {"pid": 7})
    uiside.record_launch_pid(pids, "ui.run_application", {"pid": "7"})
    uiside.record_launch_pid(pids, "ui.run_application", {})
    uiside.record_launch_pid(pids, "ui.run_application", {"pid": True})
    uiside.record_launch_pid(pids, "ui.send_keys", {"pid": 9})
    assert pids == [7]


class FakeServers:
    """Stands in for client.Servers: records the arguments of every tool call, then answers from the script."""

    def __init__(self, script):
        self.script, self.calls = script, []

    async def call(self, server, tool, args, call_id, cap, pos, send_call_id, **kw):
        self.calls.append({"tool": tool, "args": dict(args)})
        return self.script[tool].pop(0)


def test_runner_merges_allow_and_own_pids_into_sent_tool_args():
    entries = {RUNAPP: {"server": "s", "tool": "ui.run_application"},
               CLOSEWIN: {"server": "s", "tool": "ui.close_window"},
               FOCUS: {"server": "s", "tool": "ui.focus_element"}}
    b = StubBinding({"ui": {"launch": {"allow": copy.deepcopy(ALLOW)}, "close": {"ownPidsOnly": True}}},
                    entries, {RUNAPP: RUNAPP_AD})
    prog = program(call(RUNAPP, {"ApplicationPath": NOTEPAD_PATH}),
                   call(CLOSEWIN, {}),
                   call(FOCUS, {"TextField": "t"}))
    srv = FakeServers({"ui.run_application": [{"pid": 7}], "ui.close_window": [{}], "ui.focus_element": [{}]})
    res = asyncio.run(Runner(prog, b, srv, "r-" + "0" * 26).run())
    assert res.outcome == "succeeded", res.error
    sent = {c["tool"]: c["args"] for c in srv.calls}
    assert sent["ui.run_application"]["allow"] == ALLOW
    assert sent["ui.run_application"]["path"] == NOTEPAD_PATH
    assert sent["ui.close_window"] == {"ownPids": [7]}
    assert sent["ui.focus_element"] == {"TextField": "t"}      # a non-UI call is untouched


@pytest.mark.parametrize("forged", ["allow", "ownPids", "expect"])
def test_adapter_must_not_forge_runner_supplied_args(forged):
    ad = {"capability": RUNAPP, "tool": "ui.run_application",
          "args": {"path": {"from": "ApplicationPath"}, forged: {"const": []}},
          "result": {}, "errors": {}}
    assert any(forged in p for p in runner_adapters.shape_problems(ad))
    b = runapp_binding({"launch": {"allow": [{"name": "notepad"}]}}, adapter=ad)
    P, _ = check(program(call(RUNAPP, {"ApplicationPath": NOTEPAD_PATH})), b)
    assert any(forged in p for p in P), P


# --- LaunchDenied / CloseDenied --------------------------------------------------------------------

def test_launch_and_close_denied_are_uncatchable_terminal_passthrough():
    halting = json.loads((SPEC / "data" / "halting-codes.json").read_text(encoding="utf-8"))
    passthrough = json.loads((SPEC / "data" / "passthrough-codes.json").read_text(encoding="utf-8"))
    for code in ("LaunchDenied", "CloseDenied"):
        assert code in halting["uncatchableTerminal"]
        assert code in passthrough["passthrough"]
        assert code in errors._FALLBACK_TERMINAL and code in errors.UNCATCHABLE_TERMINAL
        assert code in runner_adapters._FALLBACK_PASSTHROUGH and code in runner_adapters.PASSTHROUGH
    assert "AdapterUnmapped" in errors._FALLBACK_TERMINAL             # kept from the adapter work
