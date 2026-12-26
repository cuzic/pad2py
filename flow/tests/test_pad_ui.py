"""pad2flowir UI output (spec/ui.md): selectors file, $ui references, uiContext, key checks.

Selectors goldens: tests/golden/flowir/pad/<fixture>.selectors.json (regenerate with ``pytest --update``).
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from truestep.flow import pad2flowir, pad_ui
from truestep.flow.convert_common import dumps, walk_statements
from truestep.pad.control_repository import _split_control_repository

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"
GOLDEN = ROOT / "tests" / "golden" / "flowir" / "pad"
SPEC = ROOT / "spec"

_schemas = {p.name: json.loads(p.read_text(encoding="utf-8")) for p in (SPEC / "schema").glob("*.schema.json")}
_registry = Registry().with_resources((uri, Resource.from_contents(s)) for n, s in _schemas.items() for uri in (n, s["$id"]))
SELECTORS_V = Draft202012Validator(_schemas["selectors.schema.json"], registry=_registry)
PROGRAM_V = Draft202012Validator(_schemas["program.schema.json"], registry=_registry)

UI_FIXTURES = sorted([*FIXTURES.glob("looptest_*.txt"), FIXTURES / "gauntlet_designer.txt"])


def data(name: str):
    return json.loads((SPEC / "data" / name).read_text(encoding="utf-8"))


# ---------------------------------------------------------------- tables repeat the spec data files

def test_tables_match_spec_data():
    attrs = data("pad-selector-attributes.json")
    assert {a["pad"]: a["flowir"] for a in attrs["attributes"]} == pad_ui.ATTRIBUTES
    assert tuple(attrs["ignoredWhenMarkedIgnored"]) == pad_ui.IGNORED_WHEN_MARKED
    assert {o["pad"]: o["flowir"] for o in attrs["operators"]} == pad_ui.OPERATORS
    assert tuple(attrs["unsupportedOperators"]) == pad_ui.UNSUPPORTED_OPERATORS
    tags = data("pad-element-tags.json")["tags"]
    assert {t: v["controlTypes"][0] for t, v in tags.items()} == pad_ui.TAG_CONTROL_TYPE
    expect = {}
    for k in data("pad-keys.json")["keys"]:
        for n in k["names"]:
            expect[n] = (k["category"], bool(k.get("movesFocus")))
    assert expect == pad_ui.KEY_NAMES


# ---------------------------------------------------------------- selectors files

def convert(path: Path):
    return pad2flowir.convert_file_with_selectors(path)


@pytest.mark.parametrize("src", UI_FIXTURES, ids=lambda p: p.stem)
def test_selectors_golden_and_schema(src, request):
    program, report, selectors = convert(src)
    gp = GOLDEN / f"{src.stem}.selectors.json"
    if request.config.getoption("--update"):
        if selectors is None:
            gp.unlink(missing_ok=True)
        else:
            gp.write_text(dumps(selectors), encoding="utf-8")
        return
    if selectors is None:
        assert not gp.exists()
        return
    assert dumps(selectors) == gp.read_text(encoding="utf-8")
    errors = sorted(SELECTORS_V.iter_errors(selectors), key=lambda e: list(e.path))
    assert not errors, [f"{list(e.path)}: {e.message}" for e in errors[:3]]
    assert not list(PROGRAM_V.iter_errors(program))
    # every $ui and uiContext of the program is in the selectors file (check U2)
    for st in (s for f in program["flows"].values() for s in walk_statements(f["body"])):
        refs = [v["$ui"] for v in st.get("args", {}).values() if isinstance(v, dict) and set(v) == {"$ui"}]
        refs += [st["uiContext"]["$ui"]] if "uiContext" in st else []
        for r in refs:
            screen, _, control = r.partition("/")
            assert screen in selectors["screens"], r
            if control:
                assert control in selectors["screens"][screen]["controls"], r


def test_looptest_fixture_counts():
    """13 looptest fixtures carry a control repository: 12 convert every UI reference, 1 is unsupported."""
    looptests = sorted(FIXTURES.glob("looptest_*.txt"))
    with_repo = [p for p in looptests if _split_control_repository(p.read_text(encoding="utf-8-sig"))[1] is not None]
    assert len(with_repo) == 13
    converting, unsupported = [], []
    for p in with_repo:
        program, report, selectors = convert(p)
        has_ui = any(isinstance(v, dict) and "$ui" in v for f in program["flows"].values()
                     for s in walk_statements(f["body"]) for v in s.get("args", {}).values())
        gaps = [u for u in report["unsupported"] if u["reason"].split(":")[0] in ("NoMatchAttribute", "NoSelector")]
        (unsupported if gaps else converting).append(p.stem)
        assert has_ui or gaps, p.stem
    assert len(converting) == 12 and unsupported == ["looptest_whole_subflow_with_control_repository"]


def test_gauntlet_selectors():
    program, report, sel = convert(FIXTURES / "gauntlet_designer.txt")
    save = sel["screens"]["Gauntlet"]["controls"]["Save button"]
    assert [list(s["match"]) for s in save["path"]] == [["ClassName"], ["Name"]]
    assert "controlType" not in save["path"][0]            # tag 'pane' is not in the tag table: no hint
    assert save["controlType"] == "Button"
    assert sel["screens"]["Gauntlet"]["window"] == [{"controlType": "Window", "match": {"Name": {"eq": "Gauntlet"}}}]
    codes = {a["code"] for a in report["assumptions"]}
    assert {"ui-context", "VolatileTitle"} <= codes
    send = next(i for i in report["items"] if i["action"].endswith("FocusAndSendKeys"))
    assert send["status"] == "approximated"


def test_notepad_window_has_process_name():
    _, _, sel = convert(FIXTURES / "looptest_whole_subflow_with_notepad_control_selector.txt")
    win = sel["screens"]["Window 'Untitled - Notepad'"]["window"]
    assert win[0]["match"] == {"Name": {"eq": "Untitled - Notepad"}, "ProcessName": {"eq": "notepad"}}
    ctl = sel["screens"]["Window 'Untitled - Notepad'"]["controls"]["Document 'Text Editor'"]
    assert ctl["controlType"] == "Document" and ctl["path"][0]["match"] == {"ClassName": {"eq": "Edit"}}


def test_no_match_attribute_is_unsupported():
    program, report, sel = convert(FIXTURES / "looptest_whole_subflow_with_control_repository.txt")
    assert sel is None
    assert any(u["reason"].startswith("NoMatchAttribute") for u in report["unsupported"])


# ---------------------------------------------------------------- repository rules

def _repo(elements, controls=None, screen="S"):
    def el(tag, attrs):
        return {"Tag": tag, "Ignore": False, "Attributes": [
            {"Name": n, "Operation": op, "Value": v, "Ignore": ign, "IsOrdinal": n == "Ordinal"} for n, op, v, ign in attrs]}
    scr = {"Name": screen, "Selectors": [{"Elements": [el(t, a) for t, a in elements]}],
           "Controls": [{"Name": n, "ElementTypeName": "Button", "Selectors": [{"Elements": [el(t, a) for t, a in els]}]}
                        for n, els in (controls or {}).items()]}
    return pad_ui.read_repository(json.dumps({"ControlRepositorySymbols": [{"Name": "appmask", "Repository": json.dumps({"Screens": [scr]})}]}))


WIN = [("window", [("Name", "EqualTo", "App", False)])]


@pytest.mark.parametrize("attrs,code", [
    ([("Enabled", "EqualTo", True, False)], "UnsupportedAttribute"),            # not marked ignored
    ([("Ordinal", "EqualTo", 1, False)], "UnsupportedAttribute"),
    ([("Name", "RegularExpression", "a.*", False)], "UnsupportedOperator"),
    ([("Name", "EqualTo", "%x%", False)], "UnsupportedValue"),                  # a variable
    ([("Process", "EqualTo", "app", False)], "UnsupportedAttribute"),           # Process outside a window step
    ([("Name", "EqualTo", "x", True)], "NoMatchAttribute"),                     # nothing left
])
def test_unsupported_control_attributes(attrs, code):
    repo = _repo(WIN, {"C": [("button", attrs)]})
    with pytest.raises(pad_ui.UiRefError, match=code):
        repo.resolve(("S", "C"))
    assert repo.resolve(("S",)) == "S"       # the screen itself is fine


def test_ignored_attributes_dropped_and_names_escaped():
    repo = _repo([("window", [("Name", "EqualTo", "App", False), ("Enabled", "EqualTo", True, True), ("Process", "EqualTo", "app", False)])],
                 {"a/b": [("button", [("Id", "StartsWith", "btn", False), ("Visible", "EqualTo", True, True)])]})
    sel = repo.selectors()
    assert not list(SELECTORS_V.iter_errors(sel))
    assert sel["screens"]["S"]["window"][0]["match"] == {"Name": {"eq": "App"}, "ProcessName": {"eq": "app"}}
    assert sel["screens"]["S"]["controls"]["a/b"]["path"][0]["match"] == {"AutomationId": {"startsWith": "btn"}}
    assert repo.resolve(("S", "a/b")) == "S/a%2Fb"


def test_volatile_selector_warning():
    repo = _repo(WIN, {"C": [("button", [("Id", "EqualTo", "40213", False)])]})
    assert [w[0] for w in repo.warnings] == ["VolatileSelector"]


# ---------------------------------------------------------------- keys

@pytest.mark.parametrize("text,keys,err", [
    ("abc", [], None),
    ("{Enter}x{TAB}", ["enter", "tab"], None),
    ("{Control}(a){F5}", ["control", "f5"], None),
    ("{Control}({A}{shift}({B}))", ["control", "a", "shift", "b"], None),
    ("{{}literal{}}", [], None),
    ("{Foo}", ["x"], "UnknownKeyName"),
    ("{Enter", ["x"], "InvalidKeySyntax"),
    ("{Control}a", ["x"], "InvalidKeySyntax"),
    ("{Control}(a", ["x"], "InvalidKeySyntax"),
])
def test_parse_keys(text, keys, err):
    got, e = pad_ui.parse_keys(text)
    assert (e[0] if e else None) == err
    if not err:
        assert got == keys


def test_moves_focus():
    assert pad_ui.moves_focus(["enter"]) and pad_ui.moves_focus(["tab"]) and pad_ui.moves_focus(["f6"])
    assert pad_ui.moves_focus(["alt", "f"]) and pad_ui.moves_focus(["lalt"])
    assert not pad_ui.moves_focus(["f5", "home", "control", "a"])


# ---------------------------------------------------------------- uiContext rules

REPO_TEXT = (FIXTURES / "gauntlet_designer.txt").read_text(encoding="utf-8-sig").split("# [ControlRepository]", 1)[1]


def flow(*lines: str) -> str:
    return "\n".join(lines) + "\n\n# [ControlRepository]" + REPO_TEXT


FOCUS = "UIAutomation.FocusTextField TextField: appmask['Gauntlet']['Name field']"
CLICK = "UIAutomation.PressButton Button: appmask['Gauntlet']['Save button'] Simulate: False"


def send(text: str) -> str:
    return f"MouseAndKeyboard.SendKeys.FocusAndSendKeys TextToSend: $'''{text}''' DelayBetweenKeystrokes: 10 SendTextAsHardwareKeys: False"


def conv(*lines: str):
    program, report, _ = pad2flowir.convert_text_with_selectors(flow(*lines), "t.txt")
    return program, report


def sends(program):
    return [s for s in walk_statements(program["flows"]["main"]["body"]) if s.get("capability", "").endswith("focusAndSendKeys")
            or (s["kind"] == "unsupported" and "SendKeys" in s["action"])]


def ctx(program):
    return [s.get("uiContext") for s in sends(program)]


def test_element_strength_after_focus():
    p, r = conv(FOCUS, send("a"))
    assert ctx(p) == [{"$ui": "Gauntlet/Name field"}]


def test_click_does_not_set_focus_but_gives_screen():
    p, _ = conv(CLICK, send("a"))
    assert ctx(p) == [{"$ui": "Gauntlet"}]
    p, _ = conv(FOCUS, CLICK, send("a"))
    assert ctx(p) == [{"$ui": "Gauntlet/Name field"}]       # a click leaves the text focus where it was


@pytest.mark.parametrize("key", ["{Tab}", "{Enter}", "{F6}", "{Alt}(f)"])
def test_focus_moving_key_drops_to_screen_strength(key):
    p, _ = conv(FOCUS, send("a" + key), send("b"))
    assert ctx(p) == [{"$ui": "Gauntlet/Name field"}, {"$ui": "Gauntlet"}]


def test_plain_keys_keep_element_strength():
    p, _ = conv(FOCUS, send("a{Home}{F5}"), send("b"))
    assert ctx(p) == [{"$ui": "Gauntlet/Name field"}] * 2


def test_computed_text_drops_to_screen_strength():
    p, _ = conv("SET T TO $'''x'''", FOCUS, send("%T%"), send("b"))
    assert ctx(p)[1] == {"$ui": "Gauntlet"}


def test_no_target_is_unsupported():
    p, r = conv(send("a"))
    assert ctx(p) == [None] and sends(p)[0]["kind"] == "unsupported"
    assert r["unsupported"][0]["reason"].startswith("ImplicitTargetUnresolved")
    assert r["summary"]["unsupported"] == 1


def test_screen_strength_and_report_entries():
    p, r = conv(CLICK, send("a"))
    item = next(i for i in r["items"] if i["action"].endswith("FocusAndSendKeys"))
    assert item["status"] == "approximated" and "foreground window" in item["notes"][0]
    assert [a["value"] for a in r["assumptions"] if a["code"] == "ui-context"] == ["screen"]


def test_branch_is_not_crossed_but_loop_screen_is():
    p, _ = conv(CLICK, "IF 1 = 1 THEN", "    " + send("a"), "END")
    assert ctx(p) == [None] and sends(p)[0]["kind"] == "unsupported"
    p, _ = conv(CLICK, "LOOP LoopIndex FROM 1 TO 3 STEP 1", "    " + send("a"), "END")
    assert ctx(p) == [{"$ui": "Gauntlet"}]
    # the element strength does not leave the block: a focus call before the loop gives only the screen inside
    p, _ = conv(FOCUS, "LOOP LoopIndex FROM 1 TO 3 STEP 1", "    " + send("a"), "END")
    assert ctx(p) == [{"$ui": "Gauntlet"}]


def test_unknown_key_name_is_unsupported():
    p, r = conv(FOCUS, send("{Foo}"))
    assert sends(p)[0]["kind"] == "unsupported"
    assert r["unsupported"][0]["reason"].startswith("UnknownKeyName")


def test_no_repository_reference_is_unsupported():
    text = "UIAutomation.PressButton Button: appmask['A']['B'] Simulate: False\n"
    program, report, sel = pad2flowir.convert_text_with_selectors(text, "t.txt")
    assert sel is None and report["unsupported"][0]["reason"].startswith("NoSelector")


def test_volatile_title_only_when_the_flow_edits():
    _, r = conv(CLICK)
    assert "VolatileTitle" not in {a["code"] for a in r["assumptions"]}
    _, r = conv(FOCUS)
    assert "VolatileTitle" in {a["code"] for a in r["assumptions"]}


def test_catalog_flags():
    cat = json.loads((ROOT / "catalogs" / "pad.catalog.json").read_text(encoding="utf-8"))
    flags = {a["id"]: (a.get("setsFocus"), a.get("implicitTarget")) for a in cat["actions"] if a.get("setsFocus") or a.get("implicitTarget")}
    assert flags == {"pad.uiAutomation.focusTextField": (True, None), "pad.mouseAndKeyboard.sendKeys.focusAndSendKeys": (None, True)}
    click = next(a for a in cat["actions"] if a["id"] == "pad.uiAutomation.click.click")
    assert not click.get("setsFocus")


def test_cli_writes_selectors_next_to_program(tmp_path):
    out = tmp_path / "g.json"
    r = subprocess.run([sys.executable, "-m", "truestep.flow.pad2flowir", str(FIXTURES / "gauntlet_designer.txt"), "-o", str(out),
                        "--report", str(tmp_path / "r.json")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    sel = json.loads((tmp_path / "g.selectors.json").read_text(encoding="utf-8"))
    assert not list(SELECTORS_V.iter_errors(sel))
    out2 = tmp_path / "x.selectors.json"
    subprocess.run([sys.executable, "-m", "truestep.flow.pad2flowir", str(FIXTURES / "gauntlet_designer.txt"), "-o", str(tmp_path / "h.json"),
                    "--report", str(tmp_path / "r2.json"), "--selectors", str(out2)], check=True, capture_output=True)
    assert out2.is_file() and not (tmp_path / "h.selectors.json").exists()
