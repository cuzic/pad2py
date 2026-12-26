"""Command line: python -m truestep_pywinauto.runner PROGRAM --binding BINDING [--input NAME=JSON] [--state DIR] [--run-id ID]

Exit status: 0 succeeded, 1 failed or halted (a halt is never 0), 2 refused at load time (problems are printed).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import pathlib
import sys
import tempfile

from . import uiside
from .binding import load_binding
from .check import check
from .client import Servers
from .errors import LoadError
from .interp import Runner


async def run_file(program, binding_path, inputs=None, state=None, run_id=None, require_verified=False, out=print,
                   max_already_true=None):
    """Load, check and run. Returns (exit code, RunResult or None)."""
    try:
        prog = json.loads(pathlib.Path(program).read_text(encoding="utf-8"))
        binding = load_binding(binding_path)
        problems, warnings = check(prog, binding, require_verified, inputs)
    except (LoadError, OSError, ValueError) as e:
        problems, warnings = (e.problems if isinstance(e, LoadError) else [str(e)]), []
    for w in warnings:
        out(f"WARNING: {w}")
    if problems:
        out("REFUSED at load time:")
        for p in problems:
            out(f"  - {p}")
        return 2, None
    if binding.ui is not None or uiside.uses_ui(prog):
        for line in uiside.format_report(uiside.report(prog, binding)):
            out(line)
    state = pathlib.Path(state) if state else pathlib.Path(tempfile.mkdtemp(prefix="truestep-run-"))
    srv = Servers(binding, state)
    runner = Runner(prog, binding, srv, run_id, log_sink=lambda lvl, m: out(f"[{lvl}] {m}"), max_already_true=max_already_true)
    try:
        res = await runner.run(inputs)
    finally:
        await srv.close()
    for r in srv.records:            # one line per tool call: what the tool said about it (the verification status of the call)
        out(f"CALL {r['position']} {r['tool']} {r['status']}{' ' + r['reason'] if r.get('reason') else ''} {round(r['seconds'] * 1000)}ms")
    if runner.ui_calls:
        states = {}
        for c in runner.ui_calls:
            states[c["expectState"]] = states.get(c["expectState"], 0) + 1
        out(f"UI: expectState {json.dumps(states, sort_keys=True)}; ExpectAlreadyTrue {runner.already_true()}")
    where = f" @ {res.error['position']}" if res.error else ""
    code = f" {res.error['code']}" if res.error else ""
    out(f"OUTCOME: {res.outcome}{code}{where} {res.message}".rstrip())
    return (0 if res.outcome == "succeeded" else 1), res


def main(argv=None):
    ap = argparse.ArgumentParser(prog="truestep_pywinauto.runner")
    ap.add_argument("program")
    ap.add_argument("--binding", required=True)
    ap.add_argument("--input", action="append", default=[], metavar="NAME=JSON")
    ap.add_argument("--state")
    ap.add_argument("--run-id")
    ap.add_argument("--require-verified", action="store_true", help="refuse programs that use adapters with provenance 'guessed'")
    ap.add_argument("--max-expect-already-true", type=int, metavar="N", help="halt when more than N calls end ExpectAlreadyTrue (overrides the binding's ui.maxExpectAlreadyTrue)")
    a = ap.parse_args(argv)
    inputs = {}
    for kv in a.input:
        k, _, v = kv.partition("=")
        try:
            inputs[k] = json.loads(v)
        except ValueError:
            inputs[k] = v
    code, _ = asyncio.run(run_file(a.program, a.binding, inputs, a.state, a.run_id, a.require_verified, max_already_true=a.max_expect_already_true))
    return code


if __name__ == "__main__":
    sys.exit(main())
