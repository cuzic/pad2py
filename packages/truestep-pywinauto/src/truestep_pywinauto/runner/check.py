"""Load-time checks (program.md section 9 and the binding-adapter coverage rules), the cheap subset.

Done: program schema, versions, `unsupported` statements, unsupported statements/operators of THIS
runner (scope, flowir.* capabilities, datetime...), declared/shadowed/assigned-input variables,
break/continue outside loops, rethrow outside catch, jumps directly in finally, callFlow targets
and cycles, names of uncatchable codes in handlers, every capability bound, tool present in the
tool catalogs, adapter coverage of every source argument (per call site), required tool arguments
produced, literal arguments run through the adapter (map/ignore/asList), `callId` never produced.

UI side (ui.md 11): U2-U5 and U7 problems through uiside.check_program, U7 warnings through
uiside.u7_warnings (U1 is done when the binding loads).

Not done: static types (catalog-and-binding.md section 3), secrets, handles, safety strength,
unreachable handler warning, result checks against source catalogs.
Returns (problems, warnings); a non-empty `problems` means: refuse to run.
"""
from __future__ import annotations

import json
import pathlib

from . import adapters, expr, uiside
from .errors import UNCATCHABLE_TERMINAL, FlowError

SPEC = pathlib.Path(__file__).resolve().parents[5] / "flow" / "spec"
SUPPORTED_VERSION = "0.1"
KINDS = {"assign", "call", "callFlow", "if", "forEach", "forRange", "while", "break", "continue", "try",
         "retry", "rethrow", "throw", "return", "stop", "wait", "log", "unsupported"}


def _schema_problems(prog):
    try:
        import jsonschema
        schema = json.loads((SPEC / "schema" / "program.schema.json").read_text(encoding="utf-8"))
    except (ImportError, OSError):
        return []        # installed without the spec: structural validation is skipped
    v = jsonschema.Draft202012Validator(schema)
    return [f"schema: {'/'.join(map(str, e.absolute_path))}: {e.message[:120]}" for e in list(v.iter_errors(prog))[:10]]


def _children(s):
    """(block, flags) pairs of a statement: flags = (loop, catch, finally)."""
    k = s["kind"]
    if k == "if":
        yield s["then"], (0, 0, 0)
        if s.get("else"):
            yield s["else"], (0, 0, 0)
    elif k in ("forEach", "forRange", "while"):
        yield s["body"], (1, 0, 0)
    elif k == "retry":
        yield s["body"], (0, 0, 0)
    elif k == "try":
        yield s["body"], (0, 0, 0)
        for arm in s.get("catch", []):
            yield arm["body"], (0, 1, 0)
        if s.get("finally"):
            yield s["finally"], (0, 0, 1)


def _walk(block, loop=False, catch=False, fin=False):
    for s in block:
        yield s, loop, catch, fin
        for b, (l, c, f) in _children(s):
            yield from _walk(b, loop or bool(l), catch or bool(c), fin or bool(f))


def _exprs(s):
    k = s["kind"]
    if k == "assign":
        yield s["value"]
    elif k == "call" or k == "callFlow":
        yield from s.get("args", {}).values()
    elif k in ("if", "while"):
        yield s["cond"]
    elif k == "forEach":
        yield s["in"]
    elif k == "forRange":
        for f in ("from", "to", "step"):
            if f in s:
                yield s[f]
    elif k in ("throw", "log"):
        yield s["message"]
    elif k == "stop" and "message" in s:
        yield s["message"]
    elif k == "wait":
        yield s["ms"]


def _is_literal(e):
    return not (isinstance(e, dict) and ("var" in e or "op" in e or "list" in e or "record" in e))


def check(prog, binding, require_verified=False, inputs=None):
    P, W = [], []
    P += _schema_problems(prog)
    if prog.get("flowir") != SUPPORTED_VERSION:
        P.append(f"unsupported program version {prog.get('flowir')!r}")
    flows = prog.get("flows", {})
    if prog.get("entry") not in flows:
        P.append("entry flow does not exist")
        return P, W
    inputs_d, globals_d = prog.get("inputs") or {}, prog.get("globals") or {}
    for n, d in inputs_d.items():
        if "init" not in d and inputs is not None and n not in inputs:
            P.append(f"input {n} is required and not provided")
    calls = {}
    ops_ok = expr.supported_ops()
    guessed = 0
    for fname, flow in flows.items():
        decl = {}
        for group in ("params", "outputs", "locals"):
            for n in flow.get(group) or {}:
                if n in decl and {decl[n], group} != {"params", "outputs"}:
                    P.append(f"{fname}: {n} declared twice")
                decl[n] = group
        for n in decl:
            if n in inputs_d or n in globals_d:
                P.append(f"{fname}: {n} shadows an input or global")
        for n in globals_d:
            if n in inputs_d:
                P.append(f"global {n} shadows an input")
        known = set(decl) | set(inputs_d) | set(globals_d)

        def writes(n, what, fname=fname, known=known):
            if n not in known:
                P.append(f"{fname}: {what} writes undeclared variable {n}")
            elif n in inputs_d:
                P.append(f"{fname}: {what} assigns input {n}")
        calls[fname] = set()
        for s, loop, catch, fin in _walk(flow["body"]):
            k = s["kind"]
            where = f"{fname}/{k}"
            if k not in KINDS:
                P.append(f"{where}: statement {k} is not implemented in this runner")
            if k == "unsupported":
                P.append(f"{fname}: unsupported source action {s.get('action')!r}: {s.get('reason')}")
            if k in ("break", "continue") and not loop:
                P.append(f"{where} outside a loop")
            if k == "rethrow" and not catch:
                P.append(f"{where} outside a catch arm")
            if fin and k in ("break", "continue", "return", "rethrow"):
                P.append(f"{where} directly in a finally block")
            for e in _exprs(s):
                for v in expr.used_vars(e):
                    if v not in known:
                        P.append(f"{where}: reads undeclared variable {v}")
                for op in expr.used_ops(e) - ops_ok:
                    P.append(f"{where}: operator {op} is not implemented in this runner")
            if k == "assign":
                writes(s["var"], where)
            elif k in ("forEach", "forRange"):
                writes(s["var"], where)
            elif k == "call":
                if "into" in s:
                    writes(s["into"], where)
                for v in (s.get("bind") or {}):
                    writes(v, where)
            elif k == "callFlow":
                calls[fname].add(s["flow"])
                if s["flow"] not in flows:
                    P.append(f"{where}: unknown flow {s['flow']}")
                else:
                    cp = flows[s["flow"]].get("params") or {}
                    for a in s.get("args", {}):
                        if a not in cp:
                            P.append(f"{where}: callee has no param {a}")
                    for caller_var, out in (s.get("bind") or {}).items():
                        writes(caller_var, where)
                        if out not in (flows[s["flow"]].get("outputs") or {}):
                            P.append(f"{where}: callee has no output {out}")
            elif k == "try":
                for arm in s.get("catch", []):
                    if arm.get("as"):
                        writes(arm["as"], where)
            if k == "try":
                names = [c for arm in s.get("catch", []) for c in arm["codes"]]
            elif k == "retry":
                names = s["on"]
            else:
                names = []
            for c in names:
                if c in UNCATCHABLE_TERMINAL:
                    P.append(f"{where}: handler names uncatchable code {c}")
            if k == "call":
                guessed += _check_call(s, binding, where, P)
    # call graph must be acyclic
    state = {}

    def dfs(f):
        if state.get(f) == 1:
            P.append(f"callFlow cycle through {f}")
            return
        if state.get(f) == 2:
            return
        state[f] = 1
        for g in calls.get(f, ()):
            if g in calls:
                dfs(g)
        state[f] = 2
    dfs(prog["entry"])
    P += uiside.check_program(prog, binding)
    W += uiside.u7_warnings(prog, binding)
    if guessed:
        msg = f"{guessed} call(s) use adapters with provenance 'guessed'"
        (P if require_verified else W).append(msg)
    return sorted(set(P), key=P.index), W


def _check_call(s, binding, where, P):
    cap = s["capability"]
    entry = binding.entry(cap)
    if cap.startswith("flowir."):
        P.append(f"{where}: native capability {cap} is not implemented in this runner")
        return 0
    if entry is None:
        P.append(f"{where}: capability {cap} is not bound")
        return 0
    if entry.get("server") not in binding.servers:
        P.append(f"{where}: capability {cap} names unknown server {entry.get('server')!r}")
    tool = entry.get("tool")
    tdef = binding.tools.get(tool)
    if binding.tools and tdef is None:
        P.append(f"{where}: tool {tool} of {cap} is not in the tool catalogs")
    props = ((tdef or {}).get("inputSchema") or {}).get("properties") or {}
    required = set(((tdef or {}).get("inputSchema") or {}).get("required") or []) - {"callId"}
    call_args = set(s.get("args", {}))
    ad = binding.adapter_for(cap)
    if isinstance(entry.get("adapter"), str) and ad is None:
        P.append(f"{where}: adapter {entry['adapter']} of {cap} not found in the adapter files")
        return 0
    if ad is None:                          # identity binding
        if tdef:
            for a in call_args:
                if a not in props:
                    P.append(f"{where}: argument {a} is not an argument of tool {tool}")
            for r in required - call_args:
                P.append(f"{where}: required argument {r} of tool {tool} is missing")
        return 0
    for p in adapters.shape_problems(ad):
        P.append(f"{where}: adapter {ad.get('capability')}: {p}")
    if ad.get("tool") != tool:
        P.append(f"{where}: adapter tool {ad.get('tool')} differs from bound tool {tool}")
    reads, ign = adapters.source_arg_reads(ad), set(ad.get("ignore", {}))
    for a in call_args:
        if a not in reads and a not in ign:
            P.append(f"{where}: source argument {a} is covered by neither a from/expr nor ignore of the adapter")
    produced = set(ad.get("args", {}))
    for t in produced:
        if t == "callId":
            P.append(f"{where}: adapter produces callId")
        elif tdef and t not in props:
            P.append(f"{where}: adapter produces {t}, which tool {tool} does not have")
    for t in required - produced:
        P.append(f"{where}: required argument {t} of tool {tool} is not produced by the adapter")
    for t in required & produced:             # per call site: a plain `from` needs its source argument
        d = ad["args"][t]
        if "from" in d and "ifAbsent" not in d and d["from"] not in call_args:
            P.append(f"{where}: required source argument {d['from']} is not given")
        if "selector" in d and d["selector"] != "uiContext" and d["selector"] not in call_args:
            P.append(f"{where}: required source argument {d['selector']} is not given")
    if call_args and all(_is_literal(e) for e in s.get("args", {}).values()):
        try:
            adapters.plan(ad, {k: expr.ev(v, {}) for k, v in s.get("args", {}).items()}, binding.ui,
                          s.get("uiContext"))
        except FlowError as e:
            P.append(f"{where}: literal arguments are not mappable: {e.message}")
    return 1 if ad.get("provenance") == "guessed" else 0
