"""Binding adapters (declarative mapping of a source capability to a tool), v0 subset.

Pure functions: no server, no I/O. The vocabulary implemented here:

  args.<tool arg>   {"selector": src | "uiContext"}   resolved `$ui` record from the pinned selectors file (ui.md 3.2)
  args.<tool arg>   {"from": src, "ifAbsent": lit, "asList": true, "map": [[src value, tool value], ...]}
                    {"const": lit} | {"expr": expression}   (`{"var": X}` reads the SOURCE argument X)
  ignore.<src arg>  {"when": [values]} | {"always": true, "reason": "..."}
  result.<src field> {"from": "<tool result field>"}
  errors            {"map": {tool code: source code}, "otherwise": source code}
  fanOut            "<src arg>": one tool call per element
  provenance        "guessed" | "vm-verified" (informational)

Evaluation order of `from`: source value, else `ifAbsent`, then `asList`, then `map` (a `null` target
means "do not send"). A value outside `map`/`ignore.when`, a `null` for `asList`, or a failing `expr`
is AdapterUnmapped (BeforeEffect, uncatchable terminal). Not implemented: inline adapters in the
binding are accepted but are not checked against schemas; type checks (A4) and result checks against
catalogs (A6) are not done here.
"""
from __future__ import annotations

import json
import pathlib

from . import expr
from .errors import BEFORE, HALTING, MAYBE_AFTER, FlowError

_FALLBACK_PASSTHROUGH = frozenset({
    "TypeMismatch", "NullValue", "Overflow", "DivideByZero", "IndexOutOfRange", "KeyNotFound", "FormatError",
    "InvalidArgument", "PreconditionChanged", "Cancelled", "OutcomeUnknown", "InFlight", "IdempotencyKeyReused",
    "VerificationFailed", "InternalError", "HandleInvalid", "AppliedNoResult", "JournalWriteFailed",
    "ResourceLocked", "ResourceLost", "LaunchDenied", "CloseDenied"})


def _passthrough():
    p = pathlib.Path(__file__).resolve().parents[5] / "flow" / "spec" / "data" / "passthrough-codes.json"
    try:
        return frozenset(json.loads(p.read_text(encoding="utf-8"))["passthrough"])
    except (OSError, KeyError, ValueError):
        return _FALLBACK_PASSTHROUGH


PASSTHROUGH = _passthrough()
# The registry (program.md 4.4) decides timing for these codes, not the tool catalog.
REGISTRY_TIMING = {"OutcomeUnknown": MAYBE_AFTER, "VerificationFailed": MAYBE_AFTER}


def _unmapped(msg, adapter, cap=None, pos=None):
    return FlowError("AdapterUnmapped", f"{msg} (adapter {adapter.get('capability')} -> {adapter.get('tool')})",
                     BEFORE, cap or adapter.get("capability"), pos)


def source_arg_reads(adapter):
    """Source arguments read by `from` / `expr` entries (not by `ignore`)."""
    reads = set()
    for d in adapter.get("args", {}).values():
        if "from" in d:
            reads.add(d["from"])
        if "selector" in d and d["selector"] != "uiContext":
            reads.add(d["selector"])
        if "expr" in d:
            reads |= expr.used_vars(d["expr"])
    return reads


def shape_problems(adapter):
    """Cheap structural checks of one adapter (used at load time)."""
    out = []
    for k in ("capability", "tool"):
        if not isinstance(adapter.get(k), str):
            out.append(f"adapter without {k}")
    reads, ign = source_arg_reads(adapter), set(adapter.get("ignore", {}))
    for tname, d in adapter.get("args", {}).items():
        kinds = [k for k in ("from", "const", "expr", "selector") if k in d]
        if len(kinds) != 1:
            out.append(f"arg {tname}: exactly one of from/const/expr/selector required")
        if tname in ("callId", "expect", "allow", "ownPids"):
            out.append(f"adapter must not produce {tname} (the runner supplies it)")
        if ("map" in d or "ifAbsent" in d or "asList" in d) and "from" not in d:
            out.append(f"arg {tname}: map/ifAbsent/asList need from")
        for ops in expr.used_ops(d.get("expr")) - expr.supported_ops() if "expr" in d else ():
            out.append(f"arg {tname}: operator {ops} is not implemented")
    both = reads & ign
    if both:
        out.append(f"source args both read and ignored: {sorted(both)}")
    fo = adapter.get("fanOut")
    if fo is not None and fo not in reads:
        out.append(f"fanOut {fo!r} is not read by any arg")
    return out


def _same(a, b):
    try:
        return expr._eq(a, b)
    except FlowError:
        return False


def _eval_args(adapter, src, ui=None, context=None):
    """Tool arguments for one source argument set."""
    out = {}
    used = set()
    for tname, d in adapter.get("args", {}).items():
        if "const" in d:
            out[tname] = expr.lit(d["const"])
            continue
        if "selector" in d:
            name = d["selector"]
            if name == "uiContext":
                v = context
            else:
                used.add(name)
                v = src.get(name)
            if v is None:
                continue
            if ui is None:
                raise _unmapped(f"selector entry of {tname} needs the binding's ui selectors file", adapter)
            out[tname] = ui.resolve(v)
            continue
        if "expr" in d:
            env = {v: src.get(v) for v in expr.used_vars(d["expr"])}
            used |= set(env)
            try:
                out[tname] = expr.ev(d["expr"], env)
            except FlowError as e:
                raise _unmapped(f"expr of {tname} failed: {e.code}", adapter)
            continue
        name = d["from"]
        used.add(name)
        if name in src:
            v = src[name]
        elif "ifAbsent" in d:
            v = expr.lit(d["ifAbsent"])
        else:
            continue
        if d.get("asList"):
            if v is None:
                raise _unmapped(f"asList of null for {name}", adapter)
            v = v if isinstance(v, list) else [v]
        if "map" in d:
            hit = [t for s, t in d["map"] if _same(expr.lit(s), v)]
            if not hit:
                raise _unmapped(f"value {v!r} of {name} is not in the map", adapter)
            v = hit[0]
            if v is None:
                continue
        out[tname] = v
    for name, v in src.items():
        ig = adapter.get("ignore", {}).get(name)
        if ig is not None:
            if ig.get("always") or any(_same(v, expr.lit(x)) for x in ig.get("when", [])):
                continue
            raise _unmapped(f"value {v!r} of {name} cannot be dropped", adapter)
        if name not in used:
            raise _unmapped(f"source argument {name} is not read by the adapter", adapter)
    return out


def plan(adapter, src, ui=None, context=None):
    """All tool-argument sets for a source call, evaluated BEFORE anything is sent.

    Returns (calls, fanned): `calls` is a list of tool argument dicts; `fanned` tells whether
    the call is expanded (callIds then carry `#k`). `ui` resolves `{"selector": ...}` entries; `context`
    is the call's `uiContext` (a `$ui` value) for `{"selector": "uiContext"}`."""
    fo = adapter.get("fanOut")
    if fo is None:
        return [_eval_args(adapter, src, ui, context)], False
    v = src.get(fo)
    items = [] if v is None and fo not in src else (v if isinstance(v, list) else [v])
    return [_eval_args(adapter, {**src, fo: item}, ui, context) for item in items], True


def map_result(adapter, tool_results, fanned):
    """The record the program sees: exactly the `result` fields (a list per field with fanOut)."""
    res = adapter.get("result", {})

    def pick(r, field):
        if field not in r:
            raise FlowError("InternalError", f"tool result lacks {field!r}", BEFORE, adapter.get("capability"))
        return r[field]
    if fanned:
        return {k: [pick(r, v["from"]) for r in tool_results] for k, v in res.items()}
    return {k: pick(tool_results[0], v["from"]) for k, v in res.items()}


def map_error(adapter, code, timing):
    """(program-visible code, timing, extra) for a tool error."""
    timing = REGISTRY_TIMING.get(code, timing)
    if code in PASSTHROUGH or code in HALTING:
        return code, timing, {}
    errs = adapter.get("errors", {})
    new = errs.get("map", {}).get(code, errs.get("otherwise"))
    if new is None or new == code:
        return code, timing, {}
    return new, timing, {"toolCode": code}
