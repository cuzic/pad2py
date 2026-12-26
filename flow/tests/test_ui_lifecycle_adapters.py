"""The lifecycle adapter file: schema, census pins, and load checks against a synthetic source catalog.

The real source catalog does not have the new capabilities yet (its regen is separate work), so these tests bind the
shipped adapter file against the real UI tool catalog and synthetic programs shaped like converted calls, and run the
real loader (``check``). The same programs must pass against the regenerated catalog later.
"""
import hashlib
import json
import pathlib

from jsonschema import Draft202012Validator

from truestep_pywinauto.runner import adapters as runner_adapters
from truestep_pywinauto.runner.binding import load_binding
from truestep_pywinauto.runner.check import check
from truestep_pywinauto.ui_server import catalog as ui_catalog

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
SPEC = ROOT / "spec"
FILE = ROOT / "adapters" / "pad-ui-lifecycle.adapters.json"

CAPS = {
    "pad.system.runApplication.runApplication": "ui.run_application",
    "pad.uiAutomation.getWindow.getUseTimeout": "ui.get_window",
    "pad.mouseAndKeyboard.sendKeys.focusAndSendKeysByInstanceOrHandle": "ui.send_keys",
    "pad.mouseAndKeyboard.sendKeys.focusAndSendKeysByTitleClass": "ui.send_keys",
    "pad.uiAutomation.populateTextField.simulatePopulateTextField": "ui.set_text",
    "pad.uiAutomation.closeWindow.closeByTitleClass": "ui.close_window",
    "pad.uiAutomation.closeWindow.closeByInstanceOrHandle": "ui.close_window",
}


def load(p):
    return json.loads(pathlib.Path(p).read_text(encoding="utf-8"))


def doc():
    return load(FILE)


# ------------------------------------------------------------------ the file itself
def test_lifecycle_adapters_validate_and_name_real_tools():
    d = doc()
    Draft202012Validator(load(SPEC / "schema" / "adapters.schema.json")).validate(d)
    assert d["flowAdapters"] == "0.1"
    assert len(d["adapters"]) == 7
    assert {a["capability"]: a["tool"] for a in d["adapters"]} == CAPS
    assert {a["provenance"] for a in d["adapters"]} == {"guessed"}
    have = {a["id"] for a in ui_catalog.build()["actions"]}
    assert set(CAPS.values()) <= have
    for a in d["adapters"]:
        assert "callId" not in a.get("args", {}) and "expect" not in a.get("args", {})


def test_lifecycle_adapters_keep_only_observed_values():
    by_cap = {a["capability"]: a for a in doc()["adapters"]}
    run = by_cap["pad.system.runApplication.runApplication"]
    assert set(run["args"]) == {"path", "windowStyle"}      # no command-argument row: unobserved under that name
    assert run["args"]["windowStyle"]["map"] == [["Normal", "normal"], ["Maximized", "maximized"]]
    assert run["result"] == {"ProcessId": {"from": "pid"}}
    get = by_cap["pad.uiAutomation.getWindow.getUseTimeout"]
    assert get["result"] == {"WindowInstance": {"from": "window"}}
    pop = by_cap["pad.uiAutomation.populateTextField.simulatePopulateTextField"]
    assert pop["args"]["mode"] == {"from": "Mode", "map": [["Replace", "replace"]]}
    text = json.dumps(doc())
    assert "Minimized" not in text and '"Arguments"' not in text


# ------------------------------------------------------------------ synthetic load checks
def _binding_dir(d):
    (d / "tools.json").write_text(json.dumps(ui_catalog.build()), encoding="utf-8")
    (d / FILE.name).write_bytes(FILE.read_bytes())
    sel = (SPEC / "examples" / "ui" / "valid" / "gauntlet.selectors.json").read_bytes()
    (d / "g.selectors.json").write_bytes(sel)
    raw = {"flowBinding": "0.2", "name": "t",
           "servers": {"ui": {"transport": "stdio", "command": ["x"]}},
           "catalogs": [{"path": "tools.json"}], "adapters": [{"path": FILE.name}],
           "capabilities": {c: {"server": "ui", "tool": t, "adapter": f"{c}/{t}"} for c, t in CAPS.items()},
           "ui": {"selectors": {"path": "g.selectors.json", "sha256": hashlib.sha256(sel).hexdigest()},
                  "launch": {"allow": [{"name": "notepad"}]}}}
    (d / "b.json").write_text(json.dumps(raw), encoding="utf-8")
    return d / "b.json"


def _prog(*calls, var=None):
    globs = {"w": {"type": "any"}} if var else {}
    return {"truestepFlow": "0.1", "entry": "main", "globals": globs, "inputs": {},
            "flows": {"main": {"body": [{"kind": "call", "capability": c, "args": a} for c, a in calls]}}}


def test_synthetic_programs_pass_the_load_checks(tmp_path):
    binding = load_binding(_binding_dir(tmp_path))
    calls = [
        ("pad.system.runApplication.runApplication", {"ApplicationPath": "notepad.exe"}),
        ("pad.system.runApplication.runApplication", {"ApplicationPath": "notepad.exe", "WindowStyle": "Maximized"}),
        ("pad.uiAutomation.getWindow.getUseTimeout",
         {"Control": {"$ui": "Gauntlet"}, "BringWindowToFront": False, "Timeout": {"$int": "5"}}),
        ("pad.mouseAndKeyboard.sendKeys.focusAndSendKeysByInstanceOrHandle",
         {"WindowInstance": {"var": "w"}, "TextToSend": "hi", "DelayBetweenKeystrokes": {"$int": "10"},
          "SendTextAsHardwareKeys": False}),
        ("pad.mouseAndKeyboard.sendKeys.focusAndSendKeysByTitleClass",
         {"Control": {"$ui": "Gauntlet"}, "TextToSend": "hi", "DelayBetweenKeystrokes": {"$int": "10"},
          "SendTextAsHardwareKeys": False}),
        ("pad.uiAutomation.populateTextField.simulatePopulateTextField",
         {"TextField": {"$ui": "Gauntlet/Name field"}, "Text": "hi", "Mode": "Replace"}),
        ("pad.uiAutomation.closeWindow.closeByTitleClass", {"Control": {"$ui": "Gauntlet"}}),
        ("pad.uiAutomation.closeWindow.closeByInstanceOrHandle", {"WindowInstance": {"var": "w"}}),
    ]
    P, W = check(_prog(*calls, var=True), binding)
    assert P == []
    assert W == ["8 call(s) use adapters with provenance 'guessed'"]


def test_synthetic_programs_omitted_optionals_pass(tmp_path):
    """DelayBetweenKeystrokes, SendTextAsHardwareKeys, WindowStyle and BringWindowToFront may be absent."""
    binding = load_binding(_binding_dir(tmp_path))
    P, W = check(_prog(
        ("pad.mouseAndKeyboard.sendKeys.focusAndSendKeysByTitleClass",
         {"Control": {"$ui": "Gauntlet"}, "TextToSend": "hi"}),
        ("pad.system.runApplication.runApplication", {"ApplicationPath": "notepad.exe"}),
        ("pad.uiAutomation.getWindow.getUseTimeout", {"Control": {"$ui": "Gauntlet"}, "Timeout": {"$int": "5"}}),
    ), binding)
    assert P == []


def test_synthetic_programs_reject_unmapped_and_unknown(tmp_path):
    binding = load_binding(_binding_dir(tmp_path))
    P, _ = check(_prog(("pad.system.runApplication.runApplication",
                        {"ApplicationPath": "x", "WindowStyle": "Minimized"})), binding)
    assert any("not mappable" in p for p in P)
    P, _ = check(_prog(("pad.system.runApplication.runApplication",
                        {"ApplicationPath": "x", "WorkingDirectory": "y"})), binding)
    assert any("WorkingDirectory" in p and "covered by neither" in p for p in P)
    P, _ = check(_prog(("pad.uiAutomation.getWindow.getUseTimeout", {"Control": {"$ui": "Gauntlet"}})), binding)
    assert any("not mappable" in p for p in P)               # Timeout is required in v0
    P, _ = check(_prog(("pad.uiAutomation.populateTextField.simulatePopulateTextField",
                        {"TextField": {"$ui": "Gauntlet/Name field"}, "Text": "hi", "Mode": "Append"})), binding)
    assert any("not mappable" in p for p in P)
    P, _ = check(_prog(("pad.mouseAndKeyboard.sendKeys.focusAndSendKeysByTitleClass",
                        {"Control": {"$ui": "Gauntlet"}, "TextToSend": "hi",
                         "SendTextAsHardwareKeys": True})), binding)
    assert any("not mappable" in p for p in P)
    P, _ = check(_prog(("pad.uiAutomation.populateTextField.simulatePopulateTextField",
                        {"TextField": {"$ui": "Gauntlet/Name field"}, "Mode": "Replace"})), binding)
    assert any("Text" in p and "not given" in p for p in P)


def test_window_instance_values_pass_through_untouched(tmp_path):
    binding = load_binding(_binding_dir(tmp_path))
    rec = {"ref": "Gauntlet", "window": [{"match": {"Name": {"eq": "Gauntlet"}}}]}
    by_cap = {a["capability"]: a for a in doc()["adapters"]}
    calls, fanned = runner_adapters.plan(by_cap["pad.mouseAndKeyboard.sendKeys.focusAndSendKeysByInstanceOrHandle"],
                                         {"WindowInstance": rec, "TextToSend": "hi",
                                          "DelayBetweenKeystrokes": 10, "SendTextAsHardwareKeys": False})
    assert not fanned and calls == [{"text": "hi", "delayMs": 10, "context": rec}]
    calls, _ = runner_adapters.plan(by_cap["pad.uiAutomation.closeWindow.closeByInstanceOrHandle"],
                                    {"WindowInstance": rec})
    assert calls == [{"target": rec}]
