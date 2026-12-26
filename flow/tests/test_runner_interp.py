"""Interpreter tests with a scripted fake server (no MCP, no dotnet)."""
import asyncio

import pytest

from truestep_pywinauto.runner.binding import Binding
from truestep_pywinauto.runner.errors import FlowError
from truestep_pywinauto.runner.interp import Runner

RID = "r-" + "0" * 26


class Fake:
    """Stands in for client.Servers: `script` maps a tool name to a list of results/FlowErrors, consumed in order."""

    def __init__(self, script=None):
        self.script, self.calls = script or {}, []

    async def call(self, server, tool, args, call_id, cap, pos, send_call_id):
        self.calls.append({"tool": tool, "args": args, "callId": call_id, "pos": pos, "send": send_call_id})
        q = self.script.get(tool, [])
        r = q.pop(0) if q else {}
        if isinstance(r, FlowError):
            raise FlowError(r.code, r.message, r.timing, cap, pos)
        return r


def binding(caps=None, adapters=None, tools=None):
    raw = {"flowBinding": "0.1", "name": "t", "servers": {"s": {"transport": "stdio", "command": ["x"]}},
           "capabilities": caps or {"fs.read": {"server": "s", "tool": "fs.read"}}}
    b = Binding(raw, ".")
    b.adapter_files = adapters or {}
    b.tools = tools or {}
    return b


def run(body, fake=None, b=None, flows=None, inputs=None, globals_=None, **kw):
    prog = {"truestepFlow": "0.1", "entry": "main", "globals": globals_ or {}, "inputs": kw.pop("inp", {}),
            "flows": {"main": {"body": body}, **(flows or {})}}
    sleeps = []

    async def sleep(s):
        sleeps.append(s)
    r = Runner(prog, b or binding(), fake or Fake(), RID, sleep=sleep)
    res = asyncio.run(r.run(inputs))
    res.sleeps = sleeps
    return res


def G(*names):
    return {n: {"type": "any"} for n in names}


def call(cap="fs.read", **kw):
    return {"kind": "call", "capability": cap, "args": kw.pop("args", {}), **kw}


def test_assign_if_loops_and_positions():
    body = [
        {"kind": "assign", "var": "x", "value": {"$int": "0"}},
        {"kind": "forEach", "var": "i", "in": {"list": [{"$int": "1"}, {"$int": "2"}, {"$int": "3"}]}, "max": 10,
         "body": [{"kind": "if", "cond": {"op": "eq", "args": [{"var": "i"}, {"$int": "2"}]}, "then": [{"kind": "continue"}]},
                  {"kind": "assign", "var": "x", "value": {"op": "add", "args": [{"var": "x"}, {"var": "i"}]}}]},
        {"kind": "forRange", "var": "j", "from": {"$int": "5"}, "to": {"$int": "1"}, "step": {"$int": "-2"}, "max": 10,
         "body": [{"kind": "assign", "var": "x", "value": {"op": "add", "args": [{"var": "x"}, {"var": "j"}]}}]},
        {"kind": "while", "cond": {"op": "lt", "args": [{"var": "x"}, {"$int": "20"}]}, "max": 100,
         "body": [{"kind": "assign", "var": "x", "value": {"op": "add", "args": [{"var": "x"}, {"$int": "5"}]}}, {"kind": "break"}]},
        {"kind": "while", "cond": False, "testAfter": True, "max": 5,
         "body": [{"kind": "assign", "var": "x", "value": {"op": "add", "args": [{"var": "x"}, {"$int": "100"}]}}]}]
    res = run(body, globals_=G("x", "i", "j"))
    assert res.outcome == "succeeded" and res.variables["x"] == 1 + 3 + 5 + 3 + 1 + 5 + 100


def test_call_ids_follow_positions_and_call_id_only_when_required():
    fake = Fake()
    b = binding({"a.x": {"server": "s", "tool": "tool.a"}, "a.y": {"server": "s", "tool": "tool.b"}},
                tools={"tool.a": {"requiresCallId": True}, "tool.b": {"requiresCallId": False}})
    body = [call("a.x"), {"kind": "forRange", "var": "i", "from": {"$int": "0"}, "to": {"$int": "1"}, "max": 5,
                          "body": [call("a.x"), {"kind": "if", "cond": True, "then": [call("a.y")]}]},
            {"kind": "try", "body": [call("a.x")], "catch": [{"codes": ["*"], "body": []}], "finally": [call("a.x")]},
            {"kind": "retry", "max": 2, "on": ["*"], "body": [call("a.x")]}]
    res = run(body, fake, b, globals_=G("i"))
    assert res.outcome == "succeeded"
    assert [c["pos"] for c in fake.calls] == ["main.0", "main.1[0].0", "main.1[0].1.t.0", "main.1[1].0", "main.1[1].1.t.0",
                                              "main.2.b.0", "main.2.f.0", "main.3[0].0"]
    assert fake.calls[0]["callId"] == f"{RID}/main.0" and fake.calls[0]["send"] is True
    assert fake.calls[2]["send"] is False


def test_call_flow_positions_scope_and_outputs():
    fake = Fake({"fs.read": [{"v": 1}]})
    flows = {"sub": {"params": {"p": {"type": "any"}}, "outputs": {"o": {"type": "any"}}, "locals": {"l": {"type": "any"}},
                     "body": [call(args={}, into="l"), {"kind": "assign", "var": "o", "value": {"op": "record.get", "args": [{"var": "l"}, "v"]}},
                              {"kind": "return"}, {"kind": "assign", "var": "o", "value": 99}]}}
    res = run([{"kind": "callFlow", "flow": "sub", "args": {"p": 1}, "bind": {"r": "o"}}], fake, flows=flows,
              globals_=G("r"))
    assert res.variables["r"] == 1 and fake.calls[0]["pos"] == "main.0:sub.0"


def test_throw_catch_as_and_finally_order():
    body = [{"kind": "try", "body": [{"kind": "throw", "code": "Flow.Boom", "message": "m"}],
             "catch": [{"codes": ["Flow.Boom"], "as": "e", "body": [{"kind": "assign", "var": "log", "value": "caught"}]}],
             "finally": [{"kind": "assign", "var": "fin", "value": "yes"}]}]
    res = run(body, globals_=G("e", "log", "fin"))
    assert res.variables["log"] == "caught" and res.variables["fin"] == "yes"
    assert res.variables["e"]["code"] == "Flow.Boom" and res.variables["e"]["position"] == "main.0.b.0"


def test_uncaught_error_is_terminal_failed_and_finally_runs():
    body = [{"kind": "try", "body": [{"kind": "throw", "code": "Flow.X", "message": "m"}],
             "finally": [{"kind": "assign", "var": "fin", "value": "ran"}]}]
    res = run(body, globals_=G("fin"))
    assert res.outcome == "failed" and res.error["code"] == "Flow.X" and res.variables["fin"] == "ran"


def test_expression_error_gets_position():
    res = run([{"kind": "assign", "var": "x", "value": {"op": "idiv", "args": [{"$int": "1"}, {"$int": "0"}]}}], globals_=G("x"))
    assert res.outcome == "failed" and res.error["code"] == "DivideByZero" and res.error["position"] == "main.0"


def test_before_effect_error_caught_by_star_but_maybe_after_effect_needs_opt_in():
    be = FlowError("FileNotFound", "", "BeforeEffect")
    ma = FlowError("DiskFull", "", "MaybeAfterEffect")
    arm = {"codes": ["*"], "body": [{"kind": "assign", "var": "c", "value": True}]}
    r1 = run([{"kind": "try", "body": [call()], "catch": [arm]}], Fake({"fs.read": [be]}), globals_=G("c"))
    assert r1.outcome == "succeeded" and r1.variables["c"] is True
    r2 = run([{"kind": "try", "body": [call()], "catch": [arm]}], Fake({"fs.read": [ma]}), globals_=G("c"))
    assert r2.outcome == "halted" and r2.error["code"] == "DiskFull" and r2.variables["c"] is None
    arm2 = dict(arm, maybeAfterEffect=True)
    r3 = run([{"kind": "try", "body": [call()], "catch": [arm2]}], Fake({"fs.read": [ma]}), globals_=G("c"))
    assert r3.outcome == "succeeded" and r3.variables["c"] is True


def test_halting_error_freezes_without_unwinding():
    for code in ("OutcomeUnknown", "InternalError", "VerificationFailed"):
        body = [{"kind": "try", "body": [call()], "catch": [{"codes": ["*"], "maybeAfterEffect": True, "body": []}],
                 "finally": [{"kind": "assign", "var": "fin", "value": "ran"}]}]
        res = run(body, Fake({"fs.read": [FlowError(code, "", "BeforeEffect")]}), globals_=G("fin"))
        assert res.outcome == "halted" and res.error["code"] == code and res.variables["fin"] is None


def test_registry_timing_overrides_the_catalog_timing():
    res = run([call()], Fake({"fs.read": [FlowError("OutcomeUnknown", "", "BeforeEffect")]}))
    assert res.outcome == "halted" and res.error["timing"] == "MaybeAfterEffect"


def test_retry_attempts_use_own_positions_and_only_retry_before_effect():
    be = FlowError("Busy", "", "BeforeEffect")
    fake = Fake({"fs.read": [be, be, {"ok": 1}]})
    res = run([{"kind": "retry", "max": 3, "delayMs": 50, "on": ["Busy"], "body": [call()]}], fake)
    assert res.outcome == "succeeded" and [c["pos"] for c in fake.calls] == ["main.0[0].0", "main.0[1].0", "main.0[2].0"]
    assert res.sleeps == [0.05, 0.05]
    fake = Fake({"fs.read": [be, be, be]})
    res = run([{"kind": "retry", "max": 2, "on": ["*"], "body": [call()]}], fake)
    assert res.outcome == "failed" and len(fake.calls) == 2
    fake = Fake({"fs.read": [FlowError("Busy", "", "MaybeAfterEffect")]})
    res = run([{"kind": "retry", "max": 3, "on": ["*"], "body": [call()]}], fake)
    assert res.outcome == "halted" and len(fake.calls) == 1


def test_loop_limit_is_uncatchable_but_runs_finally():
    body = [{"kind": "try", "body": [{"kind": "forEach", "var": "i", "in": {"list": [1, 2, 3]}, "max": 2, "body": []}],
             "catch": [{"codes": ["*"], "body": [{"kind": "assign", "var": "c", "value": True}]}],
             "finally": [{"kind": "assign", "var": "fin", "value": True}]}]
    res = run(body, globals_=G("i", "c", "fin"))
    assert res.outcome == "failed" and res.error["code"] == "LoopLimitExceeded"
    assert res.variables["c"] is None and res.variables["fin"] is True


def test_rethrow_and_stop_and_log_and_wait():
    body = [{"kind": "try", "body": [{"kind": "throw", "code": "Flow.A", "message": "m"}],
             "catch": [{"codes": ["*"], "body": [{"kind": "log", "level": "warn", "message": "re"}, {"kind": "rethrow"}]}]}]
    res = run(body)
    assert res.outcome == "failed" and res.error["code"] == "Flow.A" and res.log == [("warn", "re")]
    res = run([{"kind": "wait", "ms": 1500}, {"kind": "try", "body": [{"kind": "stop", "outcome": "failed", "message": "bye"}],
                                               "finally": [{"kind": "assign", "var": "fin", "value": True}]}], globals_=G("fin"))
    assert res.outcome == "failed" and res.message == "bye" and res.sleeps == [1.5] and res.variables["fin"] is None


def test_adapter_fan_out_ids_partial_failure_and_result_record():
    ad = {"capability": "pad.copy", "tool": "fs.copy", "fanOut": "Files",
          "args": {"source": {"from": "Files"}}, "result": {"Copied": {"from": "destination"}},
          "errors": {"otherwise": "pad.ActionFailed"}}
    b = binding({"pad.copy": {"server": "s", "tool": "fs.copy", "adapter": "pad.copy/fs.copy"}},
                {"pad.copy/fs.copy": ad}, {"fs.copy": {"requiresCallId": True}})
    files = {"list": ["/a", "/b"]}
    fake = Fake({"fs.copy": [{"destination": "/x/a"}, {"destination": "/x/b"}]})
    res = run([call("pad.copy", args={"Files": files}, bind={"c": "Copied"})], fake, b, globals_=G("c"))
    assert res.variables["c"] == ["/x/a", "/x/b"]
    assert [c["callId"] for c in fake.calls] == [f"{RID}/main.0#0", f"{RID}/main.0#1"]
    fake = Fake({"fs.copy": [{"destination": "/x/a"}, FlowError("Disk", "", "BeforeEffect")]})
    res = run([call("pad.copy", args={"Files": files}, into="c")], fake, b, globals_=G("c"))
    assert res.outcome == "failed" and res.error["code"] == "pad.ActionFailed" and res.error["toolCode"] == "Disk"
    assert res.error["position"] == "main.0#1" and res.error["fanOut"] == {"index": 1, "count": 2} and res.variables["c"] is None


def test_retry_does_not_repeat_a_partially_done_fan_out():
    ad = {"capability": "pad.copy", "tool": "fs.copy", "fanOut": "Files", "args": {"source": {"from": "Files"}}, "result": {}}
    b = binding({"pad.copy": {"server": "s", "tool": "fs.copy", "adapter": "pad.copy/fs.copy"}},
                {"pad.copy/fs.copy": ad}, {"fs.copy": {"requiresCallId": True}})
    fake = Fake({"fs.copy": [{}, FlowError("Busy", "", "BeforeEffect")]})
    res = run([{"kind": "retry", "max": 3, "on": ["*"], "body": [call("pad.copy", args={"Files": {"list": ["/a", "/b"]}})]}], fake, b)
    assert res.outcome == "failed" and len(fake.calls) == 2
    # a failure at index 0 may be retried
    fake = Fake({"fs.copy": [FlowError("Busy", "", "BeforeEffect"), {}, {}]})
    res = run([{"kind": "retry", "max": 3, "on": ["*"], "body": [call("pad.copy", args={"Files": {"list": ["/a", "/b"]}})]}], fake, b)
    assert res.outcome == "succeeded" and len(fake.calls) == 3


def test_adapter_unmapped_sends_nothing_and_cannot_be_caught():
    ad = {"capability": "pad.w", "tool": "fs.w", "args": {"mode": {"from": "M", "map": [["a", "A"]]}}}
    b = binding({"pad.w": {"server": "s", "tool": "fs.w", "adapter": "pad.w/fs.w"}}, {"pad.w/fs.w": ad})
    fake = Fake()
    body = [{"kind": "try", "body": [call("pad.w", args={"M": "zzz"})], "catch": [{"codes": ["*"], "body": []}]}]
    res = run(body, fake, b)
    assert res.outcome == "failed" and res.error["code"] == "AdapterUnmapped" and fake.calls == []


def test_inputs_are_provided_to_the_program():
    res = run([{"kind": "assign", "var": "o", "value": {"op": "concat", "args": [{"var": "n"}, "!"]}}],
              globals_=G("o"), inp={"n": {"type": "string"}}, inputs={"n": "hi"})
    assert res.variables["o"] == "hi!"
