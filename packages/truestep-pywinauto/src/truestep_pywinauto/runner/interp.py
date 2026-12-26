"""Interpreter of flowir programs (spec/program.md).

Implemented: assign, call (through the binding/adapters), callFlow, if, forEach (lists), forRange,
while (testAfter), break, continue, try/catch/finally, retry, rethrow, throw, return, stop, log, wait.
Errors: BeforeEffect/MaybeAfterEffect timing, `maybeAfterEffect` arms, halting codes freeze the run
(no unwinding, no finally), uncaught MaybeAfterEffect errors freeze, terminal errors unwind,
LoopLimitExceeded/AdapterUnmapped are uncatchable. callIds follow the position grammar.

Limitations (see also expr.py): no run history, journal or resume (a run always starts at the first
statement); no scope/resources, secrets, tables, handles, datetime; values are not coerced to
declared types on assignment; an error raised by a `finally` block while unwinding replaces the
pending error.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

from . import adapters, expr, position, uiside
from .errors import (BEFORE, HALTING, MAYBE_AFTER, UNCATCHABLE_TERMINAL, Break, Continue, FlowError, Halt, Return,
                     Stop)


GRACE_SLACK_MS = 1000     # added to one probe and one pause on top of a wait's own timeout


@dataclass
class RunResult:
    outcome: str                      # succeeded | failed | halted
    error: dict | None = None
    message: str = ""
    variables: dict = field(default_factory=dict)
    log: list = field(default_factory=list)
    run_id: str = ""


class Env:
    """Flow-local variables over the shared run variables (inputs and globals)."""

    def __init__(self, shared, local):
        self.shared, self.local = shared, local

    def __contains__(self, k):
        return k in self.local or k in self.shared

    def __getitem__(self, k):
        return self.local[k] if k in self.local else self.shared[k]

    def set(self, k, v):
        (self.local if k in self.local else self.shared)[k] = v


class Runner:
    def __init__(self, prog, binding, servers, run_id=None, sleep=asyncio.sleep, log_sink=None, max_already_true=None):
        self.prog, self.binding, self.srv = prog, binding, servers
        self.run_id = run_id or position.new_run_id()
        self.sleep, self.log, self.log_sink = sleep, [], log_sink
        self._handlers = []           # arms lists of the enclosing try bodies (innermost last)
        self._caught = []             # errors of the enclosing catch arms (for rethrow)
        self.ui_calls = []            # per UI call: {position, staticPosition, capability, expectState, withinMs}
        self.own_pids = []            # pids the ui.run_application calls of this run returned (for ownPids)
        # halt when more calls than this ended ExpectAlreadyTrue: the argument (command line) overrides the binding's ui.maxExpectAlreadyTrue
        ui = getattr(binding, "ui", None)
        self.max_already_true = max_already_true if max_already_true is not None else getattr(ui, "max_already_true", None)

    # ------------------------------------------------------------ run
    async def run(self, inputs=None):
        prog = self.prog
        shared = {}
        for n, d in (prog.get("inputs") or {}).items():
            if inputs and n in inputs:
                shared[n] = inputs[n]
            elif "init" in d:
                shared[n] = expr.ev(d["init"], {})
            else:
                shared[n] = None
        for n, d in (prog.get("globals") or {}).items():
            shared[n] = expr.ev(d["init"], shared) if "init" in d else None
        self.shared = shared
        try:
            await self._flow(prog["entry"], {}, position.entry(prog["entry"]))
            return RunResult("succeeded", variables=dict(shared), log=self.log, run_id=self.run_id)
        except Stop as s:
            return RunResult(s.outcome, message=s.message, variables=dict(shared), log=self.log, run_id=self.run_id)
        except Halt as h:
            return RunResult("halted", h.err.value(), h.err.message, dict(shared), self.log, self.run_id)
        except FlowError as e:
            return RunResult("failed", e.value(), e.message, dict(shared), self.log, self.run_id)

    async def _flow(self, name, args, base):
        flow = self.prog["flows"][name]
        local = {}
        for group in ("params", "outputs", "locals"):
            for n, d in (flow.get(group) or {}).items():
                local[n] = None if "init" not in d else expr.ev(d["init"], self.shared)
        local.update(args)
        env = Env(self.shared, local)
        try:
            await self._block(flow["body"], env, base)
        except Return:
            pass
        return {n: local.get(n) for n in (flow.get("outputs") or {})}

    # ------------------------------------------------------------ statements
    async def _block(self, stmts, env, base):
        for i, s in enumerate(stmts):
            await self._stmt(s, env, position.stmt(base, i))

    async def _stmt(self, s, env, pos):
        try:
            await self._exec(s, env, pos)
        except FlowError as e:
            if e.position is None:
                e.position = pos
            raise

    async def _loop_body(self, s, env, pos, n):
        """Run one iteration; return False when the loop must stop (break)."""
        try:
            await self._block(s["body"], env, position.iteration(pos, n))
        except Break:
            return False
        except Continue:
            pass
        return True

    @staticmethod
    def _limit(s, n):
        if n >= s["max"]:
            raise FlowError("LoopLimitExceeded", f"more than {s['max']} iterations")

    async def _exec(self, s, env, pos):
        k = s["kind"]
        if k == "assign":
            env.set(s["var"], expr.ev(s["value"], env))
        elif k == "call":
            await self._call(s, env, pos)
        elif k == "callFlow":
            args = {a: expr.ev(e, env) for a, e in s.get("args", {}).items()}
            outs = await self._flow(s["flow"], args, position.callee(pos, s["flow"]))
            for var, out in (s.get("bind") or {}).items():
                env.set(var, outs[out])
        elif k == "if":
            c = expr.ev(s["cond"], env)
            if not isinstance(c, bool):
                raise FlowError("TypeMismatch", "if condition is not a bool")
            if c:
                await self._block(s["then"], env, position.branch(pos, "t"))
            elif s.get("else"):
                await self._block(s["else"], env, position.branch(pos, "e"))
        elif k == "forEach":
            items = expr.ev(s["in"], env)
            if not isinstance(items, list):
                raise FlowError("TypeMismatch", "forEach over a non-list")
            for n, it in enumerate(items):
                self._limit(s, n)
                env.set(s["var"], it)
                if not await self._loop_body(s, env, pos, n):
                    break
        elif k == "forRange":
            a, b = expr.ev(s["from"], env), expr.ev(s["to"], env)
            st = expr.ev(s["step"], env) if "step" in s else 1
            if not all(expr.is_int(x) for x in (a, b, st)):
                raise FlowError("TypeMismatch", "forRange takes ints")
            if st == 0:
                raise FlowError("InvalidArgument", "step 0")
            n, v = 0, a
            while (v <= b) if st > 0 else (v >= b):
                self._limit(s, n)
                env.set(s["var"], v)
                if not await self._loop_body(s, env, pos, n):
                    break
                n, v = n + 1, v + st
        elif k == "while":
            await self._while(s, env, pos)
        elif k == "break":
            raise Break()
        elif k == "continue":
            raise Continue()
        elif k == "return":
            raise Return()
        elif k == "try":
            await self._try(s, env, pos)
        elif k == "retry":
            await self._retry(s, env, pos)
        elif k == "rethrow":
            raise self._caught[-1]
        elif k == "throw":
            raise FlowError(s["code"], expr.ev(s["message"], env) if not isinstance(s["message"], str) else s["message"])
        elif k == "stop":
            msg = expr.ev(s["message"], env) if "message" in s else ""
            raise Stop(s["outcome"], msg if isinstance(msg, str) else "")
        elif k == "log":
            entry = (s["level"], expr.ev(s["message"], env))
            self.log.append(entry)
            if self.log_sink:
                self.log_sink(*entry)
        elif k == "wait":
            ms = expr.ev(s["ms"], env)
            if not expr.is_int(ms) or not 0 <= ms <= 3_600_000:
                raise FlowError("InvalidArgument", "wait ms out of range")
            await self.sleep(ms / 1000)
        elif k == "unsupported":
            raise FlowError("UnsupportedStatement", s.get("action", ""))
        else:
            raise FlowError("InternalError", f"statement {k} is not implemented in this runner")

    async def _while(self, s, env, pos):
        n = 0
        test_after = s.get("testAfter", False)
        while True:
            if not test_after:
                c = self._cond(s, env)
                if not c:
                    return
            self._limit(s, n)
            if not await self._loop_body(s, env, pos, n):
                return
            n += 1
            if test_after and not self._cond(s, env):
                return

    @staticmethod
    def _cond(s, env):
        c = expr.ev(s["cond"], env)
        if not isinstance(c, bool):
            raise FlowError("TypeMismatch", "while condition is not a bool")
        return c

    # ------------------------------------------------------------ errors
    @staticmethod
    def _arm_matches(arm, e):
        if e.code in HALTING or e.code in UNCATCHABLE_TERMINAL:
            return False
        if "*" not in arm["codes"] and e.code not in arm["codes"]:
            return False
        return e.timing == BEFORE or bool(arm.get("maybeAfterEffect"))

    def _frozen(self, e):
        """Whether an error raised now freezes the run (decided when raised: handler matching is deterministic)."""
        if e.code in HALTING:
            return True
        if e.timing == MAYBE_AFTER:
            return not any(self._arm_matches(a, e) for arms in self._handlers for a in arms)
        return False

    async def _try(self, s, env, pos):
        arms = s.get("catch", [])
        try:
            try:
                self._handlers.append(arms)
                try:
                    await self._block(s["body"], env, position.branch(pos, "b"))
                finally:
                    self._handlers.pop()
            except FlowError as e:
                for ai, arm in enumerate(arms):
                    if self._arm_matches(arm, e):
                        if arm.get("as"):
                            env.set(arm["as"], e.value())
                        self._caught.append(e)
                        try:
                            await self._block(arm["body"], env, position.catch_arm(pos, ai))
                        finally:
                            self._caught.pop()
                        break
                else:
                    raise
        except (Halt, Stop):
            raise                      # freeze / stop: no finally block runs
        except Exception:
            if s.get("finally"):
                await self._block(s["finally"], env, position.branch(pos, "f"))
            raise
        if s.get("finally"):
            await self._block(s["finally"], env, position.branch(pos, "f"))

    async def _retry(self, s, env, pos):
        for n in range(s["max"]):
            try:
                await self._block(s["body"], env, position.iteration(pos, n))
                return
            except FlowError as e:
                retryable = (e.timing == BEFORE and e.code not in HALTING and e.code not in UNCATCHABLE_TERMINAL
                             and ("*" in s["on"] or e.code in s["on"]) and not getattr(e, "no_retry", False))
                if not retryable or n == s["max"] - 1:
                    raise
                await self.sleep(s.get("delayMs", 0) / 1000)

    # ------------------------------------------------------------ capability calls
    async def _call(self, s, env, pos):
        cap = s["capability"]
        src = {k: expr.ev(v, env) for k, v in s.get("args", {}).items()}
        entry = self.binding.entry(cap)
        if entry is None:
            raise Halt(FlowError("InternalError", f"no binding for {cap}", BEFORE, cap, pos))
        ad = self.binding.adapter_for(cap)
        tool, server = entry["tool"], entry["server"]
        send_id = self.binding.requires_call_id(tool)
        if ad is None:
            plans, fanned = [src], False
        else:
            plans, fanned = adapters.plan(ad, src, self.binding.ui, s.get("uiContext"))   # AdapterUnmapped: nothing sent yet
        ui_expect = self._ui_expect(s, ad, cap, pos)
        results = []
        for k, targs in enumerate(plans):
            if ui_expect is not None:
                targs["expect"] = ui_expect
            targs.update(uiside.runner_tool_args(self.binding, tool, self.own_pids))
            cpos = position.fan_out(pos, k) if fanned else pos
            try:
                results.append(await self.srv.call(server, tool, targs, position.call_id(self.run_id, cpos), cap, cpos, send_id,
                                                   **self._bound(tool, targs)))
                uiside.record_launch_pid(self.own_pids, tool, results[-1])
            except FlowError as e:
                code, timing, extra = (adapters.map_error(ad, e.code, e.timing) if ad
                                       else (e.code, adapters.REGISTRY_TIMING.get(e.code, e.timing), {}))
                err = FlowError(code, e.message, timing, cap, cpos, extra)
                if fanned:
                    err.extra["fanOut"] = {"index": k, "count": len(plans)}
                    err.no_retry = k > 0 and send_id          # earlier effects must not be repeated by a retry
                if self._frozen(err):
                    raise Halt(err)
                raise err
        self._check_already_true(cap, pos)
        res = adapters.map_result(ad, results, fanned) if ad else results[0]
        if "into" in s:
            env.set(s["into"], res)
        for var, fld in (s.get("bind") or {}).items():
            if fld not in res:
                raise FlowError("KeyNotFound", f"result field {fld} of {cap} (has {sorted(res)})", BEFORE, cap, pos)
            env.set(var, res[fld])

    # ------------------------------------------------------------ UI side
    def _ui_expect(self, s, ad, cap, pos):
        """The `expect` (with provenance) of a UI call, only for an approved position; records `expectState`."""
        ui = self.binding.ui
        tgt, _ = uiside.call_target(s, ad, self.binding)
        if ui is None or tgt is None:
            return None
        spos = uiside.static_position(pos)
        ex, state = ui.expect_for(spos, ad)
        self.ui_calls.append({"position": pos, "staticPosition": spos, "capability": cap, "expectState": state,
                              "withinMs": ex["withinMs"] if ex else None})
        return ex

    def _bound(self, tool, targs):
        """Extra keyword for `Servers.call`: the wall-time bound `timeout + grace` of a polling UI tool (ui.md 5.4)."""
        poll = (self.binding.tools.get(tool) or {}).get("poll")
        t = targs.get("timeoutMs")
        if not poll or not isinstance(t, int) or isinstance(t, bool):
            return {}
        grace = poll["probeMaxMs"] + poll["intervalMs"] + GRACE_SLACK_MS
        return {"timeout_s": (t + grace) / 1000}

    def already_true(self):
        return getattr(self.srv, "reason_counts", {}).get("ExpectAlreadyTrue", 0)

    def _check_already_true(self, cap, pos):
        if self.max_already_true is not None and self.already_true() > self.max_already_true:
            raise Halt(FlowError("ExpectAlreadyTrueLimit",
                                 f"{self.already_true()} calls ended ExpectAlreadyTrue (limit {self.max_already_true}): "
                                 "a leftover sign from an earlier run may be confirming the calls", MAYBE_AFTER, cap, pos))
