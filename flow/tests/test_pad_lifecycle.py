"""pad2flowir UI lifecycle output: launch resolution, synthetic screens, instance threading.

Covers the converter rules for RunApplication / GetWindow / ByInstanceOrHandle / ByTitleClass /
SimulatePopulateTextField over the hand-written ``synth-lifecycle-*.txt`` fixtures (no sample bodies):
programs, selectors, and report entries. Also checks the regenerated source catalog carries the
post-rewrite input shape (``Control``, no ``Title``/``Class``) for the two rewritten capabilities,
which is what lets a section-9 rule-4 loader refuse a Title/Class-passing program.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from truestep.flow import pad2flowir, pad_ui
from truestep.flow.convert_common import walk_statements

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"
CATALOG = json.loads((ROOT / "catalogs" / "pad.catalog.json").read_text(encoding="utf-8"))
SELECTORS_V = Draft202012Validator(json.loads((ROOT / "spec" / "schema" / "selectors.schema.json").read_text(encoding="utf-8")))

SEND = "pad.mouseAndKeyboard.sendKeys.focusAndSendKeys"
BY_INSTANCE_SEND = "pad.mouseAndKeyboard.sendKeys.focusAndSendKeysByInstanceOrHandle"
BY_TITLE_SEND = "pad.mouseAndKeyboard.sendKeys.focusAndSendKeysByTitleClass"
BY_INSTANCE_CLOSE = "pad.uiAutomation.closeWindow.closeByInstanceOrHandle"
BY_TITLE_CLOSE = "pad.uiAutomation.closeWindow.closeByTitleClass"


def conv(name: str):
    return pad2flowir.convert_file_with_selectors(FIXTURES / name)


def body(program):
    return program["flows"]["main"]["body"]


def calls(program, cap=None):
    out = [s for s in walk_statements(body(program)) if s["kind"] == "call"]
    return [s for s in out if cap is None or s["capability"] == cap]


def item(report, path):
    return next(i for i in report["items"] if i["path"] == path)


def assumes(report, code):
    return [a for a in report["assumptions"] if a["code"] == code]


def refs_resolve(program, selectors):
    for st in walk_statements(body(program)):
        refs = [v["$ui"] for v in st.get("args", {}).values() if isinstance(v, dict) and set(v) == {"$ui"}]
        refs += [st["uiContext"]["$ui"]] if "uiContext" in st else []
        for r in refs:
            screen, _, control = r.partition("/")
            assert screen in selectors["screens"], r
            if control:
                assert control in selectors["screens"][screen]["controls"], r


# ---------------------------------------------------------------- launch resolution

def test_launch_resolves_implicit_send_to_the_lone_screen():
    program, report, _ = conv("synth-lifecycle-10-launch-resolve.txt")
    (send,) = calls(program, SEND)
    assert send["uiContext"] == {"$ui": "Npad"}   # C:\Windows\system32\NOTEPAD.EXE, any case, any .exe
    it = item(report, "main/1")
    assert it["status"] == "approximated" and len(it["notes"]) == 2
    assert "foreground window is screen 'Npad'" in it["notes"][0]
    assert "resolved to screen 'Npad' from the launched application" in it["notes"][1]
    assert [(a["path"], a["value"]) for a in assumes(report, "launch-resolved")] == [("main/1", "Npad")]


def test_launch_ambiguity_skips_to_the_earlier_screen():
    program, report, _ = conv("synth-lifecycle-11-launch-ambiguous.txt")
    (send,) = calls(program, SEND)
    assert send["uiContext"] == {"$ui": "Solo"}   # dupapp.exe matches Dup1 and Dup2: skipped
    assert item(report, "main/2")["status"] == "approximated"
    assert assumes(report, "launch-resolved") == []


def test_launch_skips_nonliteral_unknown_and_empty_paths():
    program, report, _ = conv("synth-lifecycle-12-launch-skipped.txt")
    assert body(program)[1]["kind"] == "unsupported" and "ImplicitTargetUnresolved" in body(program)[1]["reason"]
    for path in ("main/5", "main/7", "main/9"):   # variable, empty, and unknown-exe launches: all skipped
        st = next(s for s in walk_statements(body(program)) if s["origin"]["path"] == path)
        assert st["uiContext"] == {"$ui": "Npad"}, path
    assert assumes(report, "launch-resolved") == []


@pytest.mark.parametrize("path,exe", [
    ("C:\\Windows\\System32\\notepad.exe", "notepad"),
    ("C:/Windows/system32/NOTEPAD.EXE", "notepad"),
    ("notepad.exe", "notepad"),
    ("notepad", "notepad"),
    ("Notepad", "notepad"),
    ("", ""),
    ("C:\\tools\\", ""),
])
def test_exe_name_normalization(path, exe):
    assert pad2flowir._exe_name(path) == exe


def test_launch_uses_eq_only_all_steps_no_synthetics():
    c = pad2flowir.PadConverter("t.txt")
    c.ui = pad_ui.UiRepository(screens={
        "HasEq": {"window": [{"match": {"Name": {"contains": "x"}}}, {"match": {"ProcessName": {"eq": "App"}}}]},
        "HasContainsOnly": {"window": [{"match": {"ProcessName": {"contains": "App"}}}]},
    })
    run = {"args": {"ApplicationPath": "C:\\a\\app.exe"}}
    assert c.launch_screen(run) == "HasEq"   # second step counts; contains does not
    c.ui.screens["HasEq2"] = {"window": [{"match": {"ProcessName": {"eq": "app"}}}]}
    assert c.launch_screen(run) is None      # two screens: no winner
    del c.ui.screens["HasEq2"]
    name = "TitleClass Class=\"C\" Title=\"T\""
    c.synthetic_names.add(name)              # a synthetic screen, even with a ProcessName, never matches
    c.ui.screens[name] = {"window": [{"match": {"ProcessName": {"eq": "App"}}}]}
    del c.ui.screens["HasEq"]
    assert c.launch_screen(run) is None
    assert c.launch_screen({"args": {}}) is None and c.launch_screen({"args": {"ApplicationPath": {"var": "P"}}}) is None


# ---------------------------------------------------------------- synthetic screens

def test_titleclass_send_rewrites_to_control_and_reuses_pairs():
    program, report, selectors = conv("synth-lifecycle-20-titleclass-send.txt")
    sends = calls(program, BY_TITLE_SEND)
    assert len(sends) == 4
    for s in sends:
        assert "Title" not in s["args"] and "Class" not in s["args"], s   # replaced, never both
        assert set(s["args"]["Control"]) == {"$ui"}
    assert sends[0]["args"]["Control"] == sends[1]["args"]["Control"]    # identical pair reused
    assert len({s["args"]["Control"]["$ui"] for s in sends}) == 3
    assert not list(SELECTORS_V.iter_errors(selectors))
    refs_resolve(program, selectors)
    win = selectors["screens"]['TitleClass Class="EditorMain" Title="Doc - Editor"']["window"]
    assert win == [{"controlType": "Window",
                    "match": {"ClassName": {"eq": "EditorMain"}, "Name": {"eq": "Doc - Editor"}}}]
    assert selectors["screens"]['TitleClass Class="" Title="Other"']["window"][0]["match"] == {"Name": {"eq": "Other"}}
    assert selectors["screens"]['TitleClass Class="TrayWnd" Title=""']["window"][0]["match"] == {"ClassName": {"eq": "TrayWnd"}}
    for p in ("main/0", "main/1", "main/2", "main/3"):
        assert item(report, p)["status"] == "approximated", p
    assert "unconfirmed" in item(report, "main/3")["notes"][0]   # empty Title read as any title
    assert "unconfirmed" not in item(report, "main/0")["notes"][0]
    assert {a["path"] for a in assumes(report, "VolatileTitle")} == {"main/0", "main/2"}   # Title-bearing screens
    assert any("synthetic screen" in n for n in report["notes"])


def test_titleclass_close_and_variants():
    program, report, selectors = conv("synth-lifecycle-21-titleclass-close.txt")
    (close,) = calls(program, BY_TITLE_CLOSE)
    assert set(close["args"]) == {"Control"} and set(close["args"]["Control"]) == {"$ui"}
    assert item(report, "main/0")["status"] == "approximated"
    assert not list(SELECTORS_V.iter_errors(selectors))
    refs_resolve(program, selectors)
    assert body(program)[1]["kind"] == "unsupported" and body(program)[1]["reason"].startswith("TitleClassEmpty")
    assert item(report, "main/1")["status"] == "unsupported"
    unthreaded = calls(program, BY_INSTANCE_CLOSE)[0]   # no GetWindow: target-less, still a call
    assert unthreaded["kind"] == "call" and "uiContext" not in unthreaded
    assert calls(program, "pad.uiAutomation.closeWindow.close")[0]["args"] == {"Window": {"var": "W2"}}


def test_titleclass_collision_gets_a_numbered_name():
    program, report, selectors = conv("synth-lifecycle-22-titleclass-collision.txt")
    (close,) = calls(program, BY_TITLE_CLOSE)
    assert close["args"]["Control"] == {"$ui": 'TitleClass Class="C" Title="T" #2'}
    assert set(selectors["screens"]) == {'TitleClass Class="C" Title="T"', 'TitleClass Class="C" Title="T" #2'}
    assert not list(SELECTORS_V.iter_errors(selectors))
    refs_resolve(program, selectors)
    assert item(report, "main/0")["status"] == "approximated"


def test_titleclass_nonliteral_is_unsupported():
    program, report, selectors = conv("synth-lifecycle-23-titleclass-nonliteral.txt")
    for p in ("main/1", "main/2"):
        st = next(s for s in walk_statements(body(program)) if s["origin"]["path"] == p)
        assert st["kind"] == "unsupported" and st["reason"].startswith("TitleClassNotLiteral"), p
    assert selectors is None   # refused calls leave no screen behind


def test_titleclass_synthetic_numbering_skips_taken_names():
    c = pad2flowir.PadConverter("t.txt")
    c.ui = pad_ui.UiRepository(screens={'TitleClass Class="C" Title="T"': {"window": []},
                                        'TitleClass Class="C" Title="T" #2': {"window": []}})
    ref, name = c.synthetic_screen("C", "T", "main/0")
    assert name == 'TitleClass Class="C" Title="T" #3' and ref == name
    assert c.synthetic_screen("C", "T", "main/1") == (ref, name)   # reused, not renumbered


@pytest.mark.parametrize("aid,head", [
    ("MouseAndKeyboard.SendKeys.FocusAndSendKeysByTitleClass", "Title: $'''T''' Class: $'''C'''"),
    ("MouseAndKeyboard.SendKeys.FocusAndSendKeysByInstanceOrHandle", "WindowInstance: W"),
])
def test_lifecycle_key_text_is_checked_statically(aid, head):
    text = f"{aid} {head} TextToSend: $'''{{Foo}}''' DelayBetweenKeystrokes: 10 SendTextAsHardwareKeys: False\n"
    program, report = pad2flowir.convert_text(text, "t.txt")
    (st,) = body(program)
    assert st["kind"] == "unsupported" and st["reason"].startswith("UnknownKeyName"), st
    assert report["summary"]["unsupported"] == 1


# ---------------------------------------------------------------- instance threading

def test_threaded_send_and_close_get_the_screen():
    program, report, _ = conv("synth-lifecycle-30-thread-send.txt")
    sends = calls(program, BY_INSTANCE_SEND)
    assert [s.get("uiContext") for s in sends] == [{"$ui": "Npad"}, {"$ui": "Npad"}]  # window and element Control
    for p in ("main/1", "main/3"):
        it = item(report, p)
        assert it["status"] == "approximated" and "GetWindow call at" in it["notes"][0], p
    program, report, _ = conv("synth-lifecycle-31-thread-close.txt")
    (close,) = calls(program, BY_INSTANCE_CLOSE)
    assert close["uiContext"] == {"$ui": "Calc"}
    assert item(report, "main/1")["status"] == "approximated"


def test_unthreadable_uses_stay_targetless_calls():
    program, report, _ = conv("synth-lifecycle-32-thread-failures.txt")
    got = {}
    for s in walk_statements(body(program)):
        if s["kind"] == "call" and s["capability"] == BY_INSTANCE_SEND:
            got[s["origin"]["path"]] = s.get("uiContext")
    assert got == {
        "main/1": {"$ui": "Npad"},   # control case: threads
        "main/2": None,              # no GetWindow for U1
        "main/5": None,              # D1 bound twice
        "main/8": None,              # intervening SET of A1
        "main/11": None,             # intervening bind of B1 (ProcessId=>)
        "main/12": None,             # E1 used before its GetWindow
        "main/16": None,             # C2 comes from C1 by assignment: one hop only
        "main/18": None,             # V1's GetWindow Control is a variable, not $ui
        "main/20": None,             # N1 bound inside a branch
        "main/22/arm0/0": None,      # M1 used inside a branch
    }
    for p, ctx in got.items():
        assert item(report, p)["status"] == ("approximated" if ctx else "converted"), p


def _threaded(stmts, idx):
    c = pad2flowir.PadConverter("t.txt")
    c.report.items.clear()
    path = stmts[idx]["origin"]["path"]
    c.report.item(path, "a", "action", "converted", "call")
    c.ui_items = {path: c.report.items[-1]}
    writes = [c._stmt_writes(s) for s in stmts]
    flows = [c._has_callflow(s) for s in stmts]
    c.ui_thread(stmts[idx], stmts, idx, writes, flows)
    return stmts[idx].get("uiContext")


def _get(path, var, control=None, field="WindowInstance"):
    return {"kind": "call", "capability": pad2flowir.UI_GET_WINDOW,
            "args": {"Control": {"$ui": control or "S"}}, "bind": {var: field},
            "origin": {"tool": "pad", "file": "t.txt", "path": path, "action": "GetWindow"}}


def _use(path, var):
    return {"kind": "call", "capability": next(iter(pad2flowir.UI_BY_INSTANCE)),
            "args": {"WindowInstance": {"var": var}},
            "origin": {"tool": "pad", "file": "t.txt", "path": path, "action": "ByInstance"}}


def test_threading_refuses_callflow_between_and_into_writes():
    assert _threaded([_get("main/0", "W"), {"kind": "callFlow", "flow": "f", "origin": {"path": "main/1"}}, _use("main/2", "W")], 2) is None
    nested = {"kind": "if", "cond": True, "then": [{"kind": "callFlow", "flow": "f", "origin": {"path": "x"}}],
              "origin": {"path": "main/1"}}
    assert _threaded([_get("main/0", "W"), nested, _use("main/2", "W")], 2) is None
    into = {"kind": "call", "capability": "pad.x.y", "args": {}, "into": "W", "origin": {"path": "main/1"}}
    assert _threaded([_get("main/0", "W"), into, _use("main/2", "W")], 2) is None
    other_field = _get("main/0", "W", field="Other")
    assert _threaded([other_field, _use("main/1", "W")], 1) is None
    assert _threaded([_get("main/0", "W"), _use("main/1", "W")], 1) == {"$ui": "S"}   # control case


# ---------------------------------------------------------------- literal handles, populate, catalog shape

def test_literal_window_handle_is_unsupported():
    program, report, _ = conv("synth-lifecycle-40-volatile-handle.txt")
    for st in walk_statements(body(program)):
        assert st["kind"] == "unsupported" and st["reason"].startswith("VolatileWindowHandle"), st
    assert report["summary"]["unsupported"] == 2


def test_populate_simulate_converts():
    program, report, _ = conv("synth-lifecycle-50-populate-simulate.txt")
    pop = calls(program, "pad.uiAutomation.populateTextField.simulatePopulateTextField")
    assert [s["args"]["Text"] for s in pop] == ["hello", {"var": "NameVar"}]
    assert all(s["args"]["Mode"] == "Replace" for s in pop)
    assert all(set(s["args"]["TextField"]) == {"$ui"} for s in pop)


def test_catalog_input_shape_is_post_rewrite():
    by_id = {a["id"]: a for a in CATALOG["actions"]}
    for cap in (BY_TITLE_SEND, BY_TITLE_CLOSE):
        props = by_id[cap]["inputSchema"]["properties"]
        assert "Control" in props and "Title" not in props and "Class" not in props, cap
    assert set(by_id[BY_TITLE_CLOSE]["inputSchema"]["properties"]) == {"Control"}
    assert set(by_id[BY_INSTANCE_SEND]["inputSchema"]["properties"]) >= {"WindowInstance", "TextToSend"}
    assert set(by_id["pad.system.runApplication.runApplication"]["inputSchema"]["properties"]) >= {"ApplicationPath"}
    pop = by_id["pad.uiAutomation.populateTextField.simulatePopulateTextField"]["inputSchema"]["properties"]
    assert set(pop) == {"Mode", "Text", "TextField"}
    for cap, code in (("pad.system.runApplication.runApplication", "pad.system.ActionFailed"),
                      ("pad.uiAutomation.getWindow.getUseTimeout", "pad.uiAutomation.ActionFailed"),
                      (BY_INSTANCE_SEND, "pad.mouseAndKeyboard.ActionFailed")):
        assert code in [e["code"] for e in by_id[cap]["errors"]], cap


def test_title_class_passing_program_is_refused_by_section_9_rule_4():
    by_id = {a["id"]: a for a in CATALOG["actions"]}
    rewritten, _, _ = conv("synth-lifecycle-20-titleclass-send.txt")

    def refused(call):
        props = by_id[call["capability"]]["inputSchema"]["properties"]   # section 9 rule 4: names in the schema
        return [a for a in call["args"] if a not in props]

    for s in calls(rewritten, BY_TITLE_SEND):
        assert refused(s) == []     # the converter's post-rewrite shape passes
    stale = {"capability": BY_TITLE_SEND, "args": {"Title": "T", "Class": "C", "TextToSend": "hi"}}
    assert refused(stale) == ["Title", "Class"]   # an old Title/Class-passing program is refused
    stale_close = {"capability": BY_TITLE_CLOSE, "args": {"Title": "T", "Class": "C"}}
    assert refused(stale_close) == ["Title", "Class"]
