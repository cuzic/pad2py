"""Load-time checks (no server needed)."""
import json
import pathlib

from truestep_pywinauto.runner import errors
from truestep_pywinauto.runner.__main__ import main
from truestep_pywinauto.runner.binding import Binding
from truestep_pywinauto.runner.check import check

HERE = pathlib.Path(__file__).resolve().parent
FIX = HERE / "fixtures/runner"
ROOT = HERE.parent
TOOLS = {a["id"]: a for a in json.loads((ROOT / "servers/catalog.json").read_text())["actions"]}


def binding(caps=None):
    ads = {f"{a['capability']}/{a['tool']}": a for a in json.loads((FIX / "pad-fs.adapters.json").read_text())["adapters"]}
    caps = caps or {"pad.file.copy": "fs.copy_file", "pad.file.writeText": "fs.write_text", "pad.file.delete": "fs.delete_file",
                    "fs.read_text": "fs.read_text"}
    raw = {"flowBinding": "0.2", "name": "t", "servers": {"fs": {"transport": "stdio", "command": ["x"]}},
           "capabilities": {c: ({"server": "fs", "tool": t, "adapter": f"{c}/{t}"} if f"{c}/{t}" in ads else {"server": "fs", "tool": t})
                            for c, t in caps.items()}}
    b = Binding(raw, ".")
    b.adapter_files, b.tools = ads, TOOLS
    return b


def prog(body, **kw):
    return {"truestepFlow": "0.1", "entry": "main", "globals": kw.get("globals", {"v": {"type": "any"}}), "inputs": kw.get("inputs", {}),
            "flows": {"main": {"body": body}, **kw.get("flows", {})}}


def probs(body, b=None, **kw):
    return check(prog(body, **kw), b or binding(), **{k: v for k, v in kw.items() if k in ("require_verified",)})[0]


def has(ps, text):
    return any(text in p for p in ps)


def copy(**args):
    return {"kind": "call", "capability": "pad.file.copy", "args": {"Files": "/a", "Destination": "/b", **args}}


def test_good_program_passes_and_guessed_adapters_warn():
    P, W = check(prog([copy()]), binding())
    assert P == [] and W and "guessed" in W[0]
    P, _ = check(prog([copy()]), binding(), require_verified=True)
    assert has(P, "guessed")


def test_unsupported_statement_and_unbound_capability():
    ps = probs([{"kind": "unsupported", "tool": "pad", "action": "Foo.Bar", "reason": "r"},
                {"kind": "call", "capability": "pad.nothing.here", "args": {}}])
    assert has(ps, "unsupported source action 'Foo.Bar'") and has(ps, "not bound")


def test_flow_native_capability_and_unimplemented_operator_are_refused():
    ps = probs([{"kind": "call", "capability": "flow.now", "args": {}},
                {"kind": "assign", "var": "v", "value": {"op": "date.make", "args": []}}])
    assert has(ps, "flow.now") and has(ps, "date.make")


def test_adapter_coverage_per_call_site():
    assert has(probs([copy(Colour="red")]), "source argument Colour")
    ps = probs([{"kind": "call", "capability": "pad.file.copy", "args": {"Destination": "/b"}}])
    assert has(ps, "required source argument Files")


def test_literal_arguments_are_run_through_the_adapter():
    assert has(probs([copy(IfFileExists="Fail")]), "not mappable")
    assert probs([copy(IfFileExists="Overwrite")]) == []


def test_variables_scoping_and_control_flow_placement():
    ps = probs([{"kind": "assign", "var": "nope", "value": {"var": "alsoNope"}}, {"kind": "break"}, {"kind": "rethrow"},
                {"kind": "try", "body": [], "finally": [{"kind": "return"}]}], inputs={"i": {"type": "any"}})
    assert has(ps, "undeclared variable nope") and has(ps, "reads undeclared variable alsoNope")
    assert has(ps, "break outside a loop") and has(ps, "rethrow outside a catch") and has(ps, "return directly in a finally")
    assert has(probs([{"kind": "assign", "var": "i", "value": 1}], inputs={"i": {"type": "any"}}), "assigns input i")
    assert has(probs([], globals={"x": {"type": "any"}}, inputs={"x": {"type": "any"}}), "shadows")


def test_uncatchable_codes_in_handlers_and_callflow_graph():
    ps = probs([{"kind": "try", "body": [], "catch": [{"codes": ["LoopLimitExceeded"], "body": []}]},
                {"kind": "retry", "max": 2, "on": ["AdapterUnmapped"], "body": []}])
    assert has(ps, "LoopLimitExceeded") and has(ps, "AdapterUnmapped")
    flows = {"a": {"body": [{"kind": "callFlow", "flow": "b"}]}, "b": {"body": [{"kind": "callFlow", "flow": "a"}]}}
    assert has(probs([{"kind": "callFlow", "flow": "a"}], flows=flows), "cycle")
    assert has(probs([{"kind": "callFlow", "flow": "zzz"}]), "unknown flow")


def test_schema_and_version_and_missing_input():
    assert has(check({"truestepFlow": "0.1", "entry": "main", "flows": {"main": {"body": [{"kind": "nonsense"}]}}}, binding())[0], "schema")
    p = prog([]); p["truestepFlow"] = "9.9"
    assert has(check(p, binding())[0], "version")
    assert has(check(prog([], inputs={"n": {"type": "string"}}), binding(), inputs={})[0], "input n is required")


def test_cli_refuses_with_exit_2_and_prints_problems(tmp_path, capsys):
    p = tmp_path / "p.json"
    p.write_text(json.dumps(prog([{"kind": "call", "capability": "pad.nothing.here", "args": {}}])))
    b = tmp_path / "b.json"
    b.write_text(json.dumps({"flowBinding": "0.2", "name": "x", "servers": {"fs": {"transport": "stdio", "command": ["x"]}}, "capabilities": {}}))
    assert main([str(p), "--binding", str(b)]) == 2
    assert "not bound" in capsys.readouterr().out
    assert main([str(p), "--binding", str(tmp_path / "missing.json")]) == 2


def test_binding_pins_are_verified(tmp_path):
    (tmp_path / "c.json").write_text('{"actions": []}')
    raw = {"flowBinding": "0.2", "servers": {}, "capabilities": {}, "catalogs": [{"path": "c.json", "sha256": "0" * 64}]}
    try:
        Binding(raw, tmp_path)
        raise AssertionError("expected LoadError")
    except errors.LoadError as e:
        assert "sha256" in str(e)


def test_builtin_code_lists_equal_the_spec_data():
    d = json.loads((ROOT / "spec/data/halting-codes.json").read_text())
    assert errors._FALLBACK_HALTING == frozenset(d["halting"]) == errors.HALTING
    assert errors._FALLBACK_TERMINAL == frozenset(d["uncatchableTerminal"])
