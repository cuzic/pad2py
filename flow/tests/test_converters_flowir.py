"""pad2flowir / uipath2flowir: golden programs and reports, schema validity, "nothing silently dropped".

Golden files: tests/golden/flowir/{pad,uipath}/<fixture>.program.json and .report.json.
Regenerate them deterministically with ``pytest tests/test_converters_flowir.py --update``;
without the flag a difference fails the test.
"""
from __future__ import annotations

import dataclasses
import json
from collections import Counter
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from truestep.flow import pad2flowir, uipath2flowir
from truestep.flow.convert_common import dumps, walk_statements
from truestep.pad.dsl import (
    ActionRecord, BlockNode, CallRecord, CommentRecord, ConditionalNode, ElseIfActionRecord, FunctionNode,
    IfActionRecord, IgnoredLineRecord, KeywordRecord,
    OnErrorNode, RawRecord, SetVariableRecord, SwitchNode, WaitActionRecord, build_block_tree, parse_dsl,
)
from truestep.uipath.dsl import parse_workflow_file

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"
GOLDEN = ROOT / "tests" / "golden" / "flowir"
SCHEMA_DIR = ROOT / "spec" / "schema"

PAD_FIXTURES = sorted(FIXTURES.glob("*.txt"))
UIPATH_FIXTURES = sorted([FIXTURES / "uipath_xaml_probe", *sorted((FIXTURES / "uipath_conv").iterdir())])

_schemas = {p.name: json.loads(p.read_text(encoding="utf-8")) for p in SCHEMA_DIR.glob("*.schema.json")}
_registry = Registry().with_resources((uri, Resource.from_contents(s)) for n, s in _schemas.items() for uri in (n, s["$id"]))
PROGRAM_V = Draft202012Validator(_schemas["program.schema.json"], registry=_registry)
REPORT_V = Draft202012Validator(_schemas["conversion-report.schema.json"], registry=_registry)


def convert_pad(path: Path):
    return pad2flowir.convert_file(path)


def convert_uipath(path: Path):
    return uipath2flowir.convert_path(path)


CASES = [("pad", p, convert_pad) for p in PAD_FIXTURES] + [("uipath", p, convert_uipath) for p in UIPATH_FIXTURES]
IDS = [f"{t}-{p.stem if p.is_file() else p.name}" for t, p, _ in CASES]


def golden_paths(tool: str, src: Path) -> tuple[Path, Path]:
    stem = src.stem if src.is_file() else src.name
    return GOLDEN / tool / f"{stem}.program.json", GOLDEN / tool / f"{stem}.report.json"


@pytest.mark.parametrize("tool,src,conv", CASES, ids=IDS)
def test_golden(tool, src, conv, request):
    program, report = conv(src)
    gp, gr = golden_paths(tool, src)
    if request.config.getoption("--update"):
        gp.parent.mkdir(parents=True, exist_ok=True)
        gp.write_text(dumps(program), encoding="utf-8")
        gr.write_text(dumps(report), encoding="utf-8")
        return
    assert gp.is_file() and gr.is_file(), "golden file missing: run pytest --update"
    assert dumps(program) == gp.read_text(encoding="utf-8"), f"program drifted from {gp.name} (pytest --update to accept)"
    assert dumps(report) == gr.read_text(encoding="utf-8"), f"report drifted from {gr.name} (pytest --update to accept)"


@pytest.mark.parametrize("tool,src,conv", CASES, ids=IDS)
def test_conversion_is_deterministic_and_schema_valid(tool, src, conv):
    program, report = conv(src)
    again_program, again_report = conv(src)
    assert dumps(program) == dumps(again_program) and dumps(report) == dumps(again_report)
    errors = sorted(PROGRAM_V.iter_errors(program), key=lambda e: list(e.path))
    assert not errors, [f"{list(e.path)}: {e.message}" for e in errors[:3]]
    errors = sorted(REPORT_V.iter_errors(report), key=lambda e: list(e.path))
    assert not errors, [f"{list(e.path)}: {e.message}" for e in errors[:3]]
    text = dumps(program) + dumps(report)
    assert str(ROOT) not in text and "/ho" + "me/" not in text


def all_statements(program):
    for flow in program["flows"].values():
        yield from walk_statements(flow["body"])


@pytest.mark.parametrize("tool,src,conv", CASES, ids=IDS)
def test_report_matches_program(tool, src, conv):
    """Every unsupported statement is in the report; the report's counts add up; no secret value leaks."""
    program, report = conv(src)
    s = report["summary"]
    assert s["items"] == len(report["items"]) == s["converted"] + s["approximated"] + s["unsupported"] + s["ignored"]
    assert [u["path"] for u in report["unsupported"]] == [i["path"] for i in report["items"] if i["status"] == "unsupported"]
    unsupported_paths = {i["path"] for i in report["items"] if i["status"] == "unsupported"}
    stmt_unsupported = [st for st in all_statements(program) if st["kind"] == "unsupported"]
    for st in stmt_unsupported:
        assert st["origin"]["path"] in unsupported_paths, st
    # every statement that comes from a source construct carries a path that has a report item
    paths = {i["path"] for i in report["items"]}
    for st in all_statements(program):
        assert st["origin"]["path"] in paths, st["origin"]
    assert s["unsupported"] >= len(stmt_unsupported)
    # no gap hides: unsupported items without a statement are nested in an unsupported construct
    stmt_paths = {st["origin"]["path"] for st in stmt_unsupported}
    for i in report["items"]:
        if i["status"] == "unsupported" and i["path"] not in stmt_paths:
            assert i["reason"].startswith(("inside unsupported", "protected statement")), i


def _pad_units(nodes):
    """Independent count of the source constructs of a PAD block tree."""
    counts: Counter = Counter()
    actions: Counter = Counter()

    def walk(o):
        if isinstance(o, (list, tuple)):
            for x in o:
                walk(x)
            return
        if not dataclasses.is_dataclass(o):
            return
        if isinstance(o, (ActionRecord, WaitActionRecord, IfActionRecord, ElseIfActionRecord)):
            actions[o.action_id] += 1
            counts["unit"] += 1
        elif isinstance(o, KeywordRecord):
            # a consumed END/ELSE has no item, but a stray END FUNCTION does (it is not consumed)
            if o.name not in ("ELSE", "END") or (o.name == "END" and o.args == ["FUNCTION"]):
                counts["unit"] += 1
        elif isinstance(o, (SetVariableRecord, CommentRecord, RawRecord, ConditionalNode, SwitchNode, BlockNode,
                            OnErrorNode, IgnoredLineRecord, CallRecord, FunctionNode)):
            counts["unit"] += 1
        for f in dataclasses.fields(o):
            walk(getattr(o, f.name))

    walk(nodes)
    return counts["unit"], actions


@pytest.mark.parametrize("src", PAD_FIXTURES, ids=[p.stem for p in PAD_FIXTURES])
def test_pad_nothing_dropped_silently(src):
    tree = build_block_tree(parse_dsl(src.read_text(encoding="utf-8")))
    units, actions = _pad_units(tree)
    _, report = convert_pad(src)
    assert len(report["items"]) == units
    got = Counter(i["action"] for i in report["items"] if i["kind"] in ("action", "wait-action", "condition-action"))
    assert got == actions
    assert len({i["path"] + "|" + i["kind"] for i in report["items"]}) == len(report["items"])


def _uipath_units(wf) -> int:
    n = 0

    def walk(o, stack):
        nonlocal n
        if isinstance(o, (list, tuple)):
            for x in o:
                walk(x, stack)
            return
        if isinstance(o, dict):
            return
        if not dataclasses.is_dataclass(o) or isinstance(o, type) or id(o) in stack:
            return
        if type(o).__name__.endswith("Node"):
            n += 1
        for f in dataclasses.fields(o):
            if f.name in ("variables", "arguments", "extra"):
                continue
            walk(getattr(o, f.name), (*stack, id(o)))

    walk(wf.root, ())
    return n


@pytest.mark.parametrize("src", UIPATH_FIXTURES, ids=[p.name for p in UIPATH_FIXTURES])
def test_uipath_nothing_dropped_silently(src):
    expected = 0
    files = sorted(src.rglob("*.xaml"))
    for f in files:
        expected += 1 + _uipath_units(parse_workflow_file(f))
    _, report = convert_uipath(src)
    got = [i for i in report["items"] if i["kind"] != "VariableDecl"]
    assert len(got) == expected


def test_summary_totals_across_fixtures():
    """Mapping coverage over all fixtures (printed with -s; also guards against a collapse of the mapping)."""
    tot: Counter = Counter()
    for tool, src, conv in CASES:
        _, report = conv(src)
        for k in ("converted", "approximated", "unsupported", "ignored"):
            tot[(tool, k)] += report["summary"][k]
    assert tot[("pad", "converted")] > 150
    assert tot[("uipath", "converted")] > 50
    print(dict(tot))


# ------------------------------------------------------------------ targeted mapping tests (PAD)

def pad(text: str, **cfg):
    program, report = pad2flowir.convert_text(text, "t.txt", pad2flowir.Config(**cfg) if cfg else None)
    assert not list(PROGRAM_V.iter_errors(program)), list(PROGRAM_V.iter_errors(program))[:2]
    assert not list(REPORT_V.iter_errors(report))
    return program["flows"]["main"]["body"], report, program


def test_pad_loop_bounds_literal_and_default():
    body, report, _ = pad("LOOP i FROM 1 TO 10 STEP 3\n    SET x TO 1\nEND\nLOOP FOREACH it IN items\nEND")
    assert body[0]["kind"] == "forRange" and body[0]["max"] == 4
    assert body[1]["kind"] == "forEach" and body[1]["max"] == 100_000
    assert [a["code"] for a in report["assumptions"]] == ["loop-max-default"]
    body, _, _ = pad("LOOP FOREACH it IN items\nEND", loop_max=50)
    assert body[0]["max"] == 50


def test_pad_unsupported_expression_is_in_place_and_reported():
    body, report, _ = pad("IF a = b THEN\n    SET x TO 1\nELSE IF a IN b THEN\n    SET y TO 2\nEND")
    assert [b["kind"] for b in body] == ["unsupported"]  # the whole IF: the ELSE IF operator cannot be expressed
    assert report["summary"]["unsupported"] == 3  # if + both nested SETs
    assert any("inside unsupported" in i["reason"] for i in report["items"] if i["status"] == "unsupported")


def test_pad_interpolation_secret_and_enum():
    body, report, program = pad("Text.Trim Text: $'''hi %Name%!''' TrimOption: Text.TrimOption.Both Out=> T\n"
                                "Cryptography.EncryptText.EncryptTextWithAES Text: $'''a''' Key: P'AAAA' Out=> E")
    call = body[0]
    assert call["args"]["TrimOption"] == "Both"
    assert call["args"]["Text"] == {"op": "concat", "args": ["hi ", {"op": "text", "args": [{"var": "Name"}]}, "!"]}
    assert body[1]["args"]["Key"] == {"$secret": {"id": "t.cryptography.encrypttext.encrypttextwithaes.key.1"}} or "$secret" in body[1]["args"]["Key"]
    assert program["secrets"] and "AAAA" not in dumps(program) + dumps(report)
    assert "Name" in program["inputs"] and "T" in program["globals"]


def test_pad_error_handling_try_retry_and_block():
    body, report, _ = pad("Web.DownloadFromWeb.Download Url: $'''u'''\nON ERROR\n    REPEAT ACTION\nEND\n"
                          "Folder.Create Path: $'''p'''\nON ERROR Boom\n    SET e TO 1\nON ERROR\n    NEXT ACTION\nEND")
    assert body[0]["kind"] == "retry" and body[0]["max"] == 3 and body[0]["on"] == ["*"]
    assert body[1]["kind"] == "try" and [c["codes"] for c in body[1]["catch"]] == [["pad.folder.Boom"], ["*"]]
    assert body[1]["catch"][1]["body"] == []
    assert {a["code"] for a in report["assumptions"]} == {"repeat-action-defaults", "catch-before-effect-only"}


def test_pad_action_condition_and_switch_lowering():
    body, _, _ = pad("IF (File.IfFile.Exists File: $'''f''') THEN\n    WAIT 2\nEND\n"
                     "SWITCH x\n    CASE = $'''a'''\n        SET y TO 1\n    DEFAULT\n        SET y TO 2\nEND")
    assert body[0]["kind"] == "call" and body[0]["into"].startswith("_cond")
    assert body[1]["kind"] == "if" and body[1]["then"][0]["ms"] == {"$int": "2000"}
    assert body[2]["kind"] == "if" and body[2]["else"][0]["value"] == {"$int": "2"}


def test_pad_labels_and_inplace_actions_are_unsupported():
    body, report, _ = pad("LABEL L\nGOTO L\nVariables.SortList.SortList List: l")
    assert [b["kind"] for b in body] == ["unsupported"] * 3
    assert report["summary"]["unsupported"] == 3


def pad_raw(text: str):
    program, report = pad2flowir.convert_text(text, "t.txt")
    assert not list(PROGRAM_V.iter_errors(program)), list(PROGRAM_V.iter_errors(program))[:2]
    assert not list(REPORT_V.iter_errors(report))
    return program, report


def _sans_origin(body):
    return [{k: v for k, v in s.items() if k != "origin"} for s in body]


def test_pad_fi32_ignored_lines_are_ignored_and_neighbours_unchanged():
    body, report, _ = pad("SET A TO 1\nDISABLE SET B TO 2\n**REGION r\n@@source: 'x'\n**ENDREGION\nSET C TO 3\n")
    assert [b["kind"] for b in body] == ["assign", "assign"]
    items = {i["path"]: i for i in report["items"]}
    assert [items[f"main/{k}"]["status"] for k in range(6)] == (
        ["converted", "ignored", "ignored", "ignored", "ignored", "converted"])
    assert [items[f"main/{k}"]["kind"] for k in (1, 2, 3, 4)] == ["disabled", "region", "metadata", "region"]
    plain, _, _ = pad("SET A TO 1\nSET C TO 3\n")
    assert _sans_origin(body) == _sans_origin(plain)


def test_pad_fi32_subflows_and_callflow():
    body, report, program = pad("CALL Helper\nCALL 'Quoted Name'\n"
                                "FUNCTION Helper GLOBAL\n    SET Y TO 1\nEND FUNCTION\n"
                                "FUNCTION 'Quoted Name' GLOBAL\n    SET Z TO 2\nEND FUNCTION\n")
    assert [b["kind"] for b in body] == ["callFlow", "callFlow"]
    assert body[0]["flow"] == "Helper" and body[1]["flow"] == "Quoted_Name"
    assert set(program["flows"]) == {"main", "Helper", "Quoted_Name"}
    assert program["flows"]["Helper"]["body"][0]["var"] == "Y"
    assert report["summary"]["unsupported"] == 0
    roots = {i["path"]: i for i in report["items"] if i["path"] in ("Helper", "Quoted_Name")}
    assert all(i["status"] == "converted" and i["emits"] == "flow" for i in roots.values())


def test_pad_fi32_call_arguments_are_assignments_around_a_bare_call():
    body, report, program = pad("CALL Work in_a: 2 out_b=> Y\n"
                                "FUNCTION Work GLOBAL\n    SET Z TO 1\nEND FUNCTION\n")
    assert [(b["kind"], b.get("var")) for b in body] == [("assign", "in_a"), ("callFlow", None), ("assign", "Y")]
    assert body[0]["value"] == {"$int": "2"} and body[1]["args"] == {}
    assert body[2]["value"] == {"var": "out_b"}
    assert {"in_a", "Y"} <= set(program["globals"]) and "out_b" in program["inputs"]
    assert report["summary"]["unsupported"] == 0


def test_pad_fi32_unknown_callee_and_nested_function_are_unsupported():
    body, report, _ = pad("CALL Missing\nIF A = 1 THEN\n    FUNCTION Nested GLOBAL\n    END FUNCTION\nEND\n")
    assert [b["kind"] for b in body] == ["unsupported", "if"]
    assert body[1]["then"][0]["kind"] == "unsupported"
    reasons = [i["reason"] for i in report["items"] if i["status"] == "unsupported"]
    assert any("unknown subflow 'Missing'" in r for r in reasons)
    assert any("nested" in r for r in reasons)


def test_pad_fi32_lone_function_is_the_entry():
    program, report = pad_raw("FUNCTION Helper GLOBAL\n    SET Y TO 1\nEND FUNCTION\n")
    assert program["entry"] == "Helper" and set(program["flows"]) == {"Helper"}
    assert program["flows"]["Helper"]["body"][0]["var"] == "Y"
    assert report["summary"]["unsupported"] == 0


def test_pad_fi32_duplicate_subflow_first_wins():
    program, report = pad_raw("CALL A\nFUNCTION A GLOBAL\n    SET X TO 1\nEND FUNCTION\n"
                              "FUNCTION A GLOBAL\n    SET X TO 2\nEND FUNCTION\n")
    assert program["flows"]["main"]["body"][0] == {
        "kind": "callFlow", "flow": "A", "args": {},
        "origin": {"tool": "pad", "file": "t.txt", "path": "main/0", "action": "CALL A"}}
    assert set(program["flows"]) == {"main", "A", "A_2"}
    assert any("duplicate subflow" in n for n in report["notes"])


def test_pad_fi32_on_error_repeat_retry_only():
    body, report, _ = pad("SET A TO 1\nON ERROR REPEAT 3 TIMES WAIT 5\nEND\n")
    assert len(body) == 1 and body[0]["kind"] == "retry"
    assert body[0]["max"] == 3 and body[0]["delayMs"] == 5000 and body[0]["on"] == ["*"]
    assert body[0]["body"][0]["var"] == "A"
    assert [a["code"] for a in report["assumptions"]] == ["on-error-repeat"]
    assert report["items"][-1]["action"] == "ON ERROR REPEAT"


def test_pad_fi32_on_error_repeat_then_arms():
    body, report, _ = pad("SET A TO 1\n    ON ERROR REPEAT 2 TIMES WAIT 1\n    ON ERROR\n        SET B TO 2\n    END\n")
    assert len(body) == 1 and body[0]["kind"] == "try"
    inner = body[0]["body"][0]
    assert inner["kind"] == "retry" and inner["max"] == 2 and inner["delayMs"] == 1000
    assert body[0]["catch"][0]["codes"] == ["*"]
    assert "on-error-repeat" in [a["code"] for a in report["assumptions"]]


def test_pad_fi32_on_block_error_repeat():
    body, report, _ = pad("BLOCK\n    SET A TO 1\nON BLOCK ERROR REPEAT 2 TIMES WAIT 3\nEND\n")
    assert len(body) == 1 and body[0]["kind"] == "retry"
    assert body[0]["max"] == 2 and body[0]["delayMs"] == 3000
    assert report["items"][-1]["action"] == "ON BLOCK ERROR REPEAT"


def test_pad_fi32_stray_end_function_is_unsupported():
    body, report, _ = pad("SET A TO 1\nEND FUNCTION\n")
    assert [b["kind"] for b in body] == ["assign", "unsupported"]
    assert "stray subflow end" in body[1]["reason"]


def test_pad_fi32_dedented_handler_guards_last_function_statement():
    program, report = pad_raw("FUNCTION A GLOBAL\n    SET X TO 1\nON ERROR\n    SET Y TO 2\nEND\nEND FUNCTION\n")
    assert program["entry"] == "A"
    (stmt,) = program["flows"]["A"]["body"]
    assert stmt["kind"] == "try" and stmt["body"][0]["var"] == "X"
    assert report["summary"]["unsupported"] == 0


def test_pad_fi32_on_error_repeat_misuse_is_unsupported():
    body, report, _ = pad("ON ERROR REPEAT 3 TIMES WAIT 1\nEND\n")
    assert body[0]["kind"] == "unsupported" and "without a protected statement" in body[0]["reason"]
    # a bad handler keeps the protected statement and appends a visible gap
    body, _, _ = pad("SET A TO 1\nON ERROR REPEAT 0 TIMES WAIT 1\nEND\n")
    assert [b["kind"] for b in body] == ["assign", "unsupported"]
    assert "outside 1..100" in body[1]["reason"]
    body, _, _ = pad("SET A TO 1\nON ERROR\n    SET B TO 2\nON ERROR REPEAT 3 TIMES WAIT 1\nEND\n")
    assert "first and only repeat arm" in body[1]["reason"]
    body, _, _ = pad("SET A TO 1\nON ERROR REPEAT 2 TIMES WAIT 1\nON ERROR\n    REPEAT ACTION\nEND\n")
    assert "combined with REPEAT ACTION" in body[1]["reason"]


def test_pad_fi32_multiline_bare_string_converts():
    body, report, _ = pad("Display.ShowCustomDialog CardTemplateJson: '''{\n\"a\": 1\n}'''\n")
    assert len(body) == 1 and body[0]["kind"] == "call"
    assert body[0]["args"]["CardTemplateJson"] == '{\n"a": 1\n}'
    assert report["summary"]["unsupported"] == 0


def test_pad_fi32_unclosed_bare_string_is_unsupported_not_hung():
    body, report, _ = pad("''' dangling opener\nSET X TO 1\n")
    assert [b["kind"] for b in body] == ["unsupported", "assign"]


# ------------------------------------------------------------------ targeted mapping tests (UiPath)

def test_uipath_control_fixture_maps_flow_constructs():
    program, report = convert_uipath(FIXTURES / "uipath_conv" / "control")
    assert program["entry"] == "Main" and set(program["flows"]) == {"Main", "Helper"}
    kinds = [s["kind"] for s in program["flows"]["Main"]["body"]]
    assert kinds == ["assign", "if", "forEach", "while", "try", "retry", "if", "callFlow", "assign", "while"]
    assert report["summary"]["unsupported"] == 0
    assert program["flows"]["Main"]["body"][-1]["testAfter"] is True
    assert {a["code"] for a in report["assumptions"]} == {"loop-max-default", "catch-before-effect-only"}


def test_uipath_flowchart_tree_is_structured_and_graph_is_not():
    program, report = convert_uipath(FIXTURES / "uipath_conv" / "flowchart")
    assert [s["kind"] for s in program["flows"]["Main"]["body"]] == ["assign", "if"]
    assert report["summary"]["unsupported"] == 0
    program, report = convert_uipath(FIXTURES / "uipath_conv" / "flowchart_graph")
    assert program["flows"]["Main"]["body"][0]["kind"] == "unsupported"
    assert report["summary"]["unsupported"] == 6


def test_uipath_office_scope_becomes_resource_scope_and_containers_are_reported():
    program, report = convert_uipath(FIXTURES / "uipath_conv" / "office")
    scope = program["flows"]["Main"]["body"][0]
    assert scope["kind"] == "scope" and scope["resource"]["kind"] == "uipath.excel_workbook"
    inner = scope["body"][0]
    assert inner["capability"] == "uipath.excelWriteCell" and inner["args"]["workbook"] == {"$resource": scope["resource"]["name"]}
    assert program["flows"]["Main"]["body"][1]["kind"] == "unsupported"
    assert [i["reason"] for i in report["unsupported"]][0].startswith("container activity OpenBrowser")


def test_uipath_fi32_xml_comments_do_not_crash():
    d = FIXTURES / "uipath_conv" / "fi32_comments"
    # parser level: used to raise AttributeError on comment nodes
    parse_workflow_file(d / "Main.xaml")
    parse_workflow_file(d / "Flow.xaml")
    program, report = convert_uipath(d)
    assert report["summary"]["unsupported"] == 0
    assert [s["kind"] for s in program["flows"]["Main"]["body"]] == ["assign", "log"]
    assert program["flows"]["Flow"]["body"][0]["kind"] == "log"


def test_uipath_fi32_builtins_report_accurately():
    _, report = convert_uipath(FIXTURES / "uipath_conv" / "fi32_builtins")
    reasons = [i["reason"] for i in report["items"] if i["status"] == "unsupported"]
    assert len(reasons) == 6
    assert reasons[0] == "VB/.NET built-in 'Now' is not supported: 'Now.ToString'"
    assert reasons[1] == "VB/.NET built-in 'Environment' is not supported: 'Environment.CurrentDirectory'"
    assert reasons[2] == "VB/.NET built-in 'DateTime' is not supported: 'DateTime.Now'"
    assert reasons[3] == "VB/.NET built-in 'StringSplitOptions' is not supported: 'StringSplitOptions.None'"
    assert reasons[4] == "VB/.NET built-in 'System' is not supported: 'System.Guid.NewGuid.ToString'"
    assert reasons[5] == "name 'typoVar123' is not a declared variable or argument"


def test_uipath_fi32_loop_body_variables_are_preserved():
    program, report = convert_uipath(FIXTURES / "uipath_conv" / "fi32_loopvars")
    assert report["summary"]["unsupported"] == 0
    loops = program["flows"]["Main"]["body"]
    assert [s["kind"] for s in loops] == ["forEach", "forEach"]
    # the wrapper Sequence with variables stays a node (its uses resolve); without variables
    # the body stays flat, exactly as before.
    assert [s["kind"] for s in loops[0]["body"]] == ["assign", "assign", "log"]
    assert loops[0]["body"][1]["value"] == {"op": "text.upper", "args": [{"var": "item"}]}
    assert [s["kind"] for s in loops[1]["body"]] == ["log"]
    assert "loopTmp" in program["flows"]["Main"].get("locals", {})


def test_cli_entry_points(tmp_path):
    out, rep = tmp_path / "p.json", tmp_path / "r.json"
    assert pad2flowir.main([str(PAD_FIXTURES[0]), "-o", str(out), "--report", str(rep)]) == 0
    gp, gr = golden_paths("pad", PAD_FIXTURES[0])
    assert out.read_text(encoding="utf-8") == gp.read_text(encoding="utf-8")
    assert rep.read_text(encoding="utf-8") == gr.read_text(encoding="utf-8")
    d = FIXTURES / "uipath_conv" / "control"
    assert uipath2flowir.main([str(d), "-o", str(out), "--report", str(rep)]) == 0
    gp, gr = golden_paths("uipath", d)
    assert out.read_text(encoding="utf-8") == gp.read_text(encoding="utf-8")
