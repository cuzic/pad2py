"""The UI side of the runner (spec/ui.md): companion files, `$ui` resolution, `expect` insertion, load-time checks.

What is here:
  static_position(pos)      call position without iteration/attempt selectors and fan-out suffixes (ui.md 6)
  UiFiles / load_ui         the binding's `ui` section: both companion files, schema-validated, pinned by SHA-256 (U1)
  UiSide                    resolution of `Screen/Control` references (2.2, 2.5), the effective `withinMs` (10),
                            the `expect` + `provenance` a call receives (9.1: only for `approved` positions)
  check_program             load-time checks U2 to U5 and U7 (U3 is static: it compares contents, never hashes)
  u7_warnings               launches with a non-literal path (a warning; the server enforces the allowlist)
  runner_tool_args          the `allow` / `ownPids` arguments the runner supplies to the launcher and the closer
  report / format_report    the U6 load report (U7 warnings surface through check(), not here)

Not implemented: signatures on `provenance` (9.3), reconciliation of `Pre` (9.4: the runner has no resume).
"""
from __future__ import annotations

import copy
import hashlib
import json
import pathlib
import re

from . import position
from .errors import BEFORE, FlowError

SPEC = pathlib.Path(__file__).resolve().parents[5] / "flow" / "spec"
FLOOR_DEFAULT_MS = 5000
STATES = ("approved", "none", "proposed", "rejected", "absent")


# ---------------------------------------------------------------- positions

_ITER = re.compile(r"\[[0-9]+\]|#[0-9]+")


def static_position(pos):
    """`main.2[3].c0.1` -> `main.2.c0.1`: every `[n]` and `#k` removed; nothing else changes (ui.md 6)."""
    return _ITER.sub("", pos)


def jcs(v):
    """RFC 8785 canonical JSON text (the values compared here are strings, integers, lists, objects)."""
    return json.dumps(v, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


# ---------------------------------------------------------------- references

def parse_ref(ref):
    """`Screen/Control` or `Screen` -> (screen, control or None). `%2F` is `/`, `%25` is `%` (ui.md 2.2)."""
    def un(s):
        return re.sub(r"%(2F|25)", lambda m: "/" if m.group(1) == "2F" else "%", s)
    screen, sep, ctrl = ref.partition("/")
    return un(screen), (un(ctrl) if sep else None)


def is_ui_ref(v):
    return isinstance(v, dict) and set(v) == {"$ui"} and isinstance(v["$ui"], str)


def find_refs(o, out=None):
    """Every `{"$ui": ...}` literal anywhere in a JSON value (program statements, uiContext)."""
    out = [] if out is None else out
    if is_ui_ref(o):
        out.append(o["$ui"])
    elif isinstance(o, dict):
        for v in o.values():
            find_refs(v, out)
    elif isinstance(o, list):
        for v in o:
            find_refs(v, out)
    return out


# ---------------------------------------------------------------- files (U1)

def _schemas():
    try:
        import jsonschema
        from referencing import Registry, Resource
        schemas = {p.name: json.loads(p.read_text(encoding="utf-8")) for p in (SPEC / "schema").glob("*.schema.json")}
    except (ImportError, OSError):
        return None, None
    reg = Registry().with_resources((u, Resource.from_contents(s)) for n, s in schemas.items() for u in (n, s["$id"]))
    return jsonschema, (schemas, reg)


def _validate(kind, doc):
    jsonschema, bundle = _schemas()
    if jsonschema is None:
        return []          # installed without the spec: structural validation is skipped
    schemas, reg = bundle
    v = jsonschema.Draft202012Validator(schemas[f"{kind}.schema.json"], registry=reg)
    return [f"{'/'.join(map(str, e.absolute_path)) or '(root)'}: {e.message[:140]}" for e in list(v.iter_errors(doc))[:6]]


def load_ui(cfg, base, problems):
    """Read and check the two pinned files named by the binding's `ui` section. Returns a UiSide or None."""
    if not cfg:
        return None
    docs = {}
    for kind in ("selectors", "expectations"):
        ref = cfg.get(kind)
        if ref is None:
            continue
        p = (pathlib.Path(base) / ref["path"]).resolve()
        try:
            data = p.read_bytes()
        except OSError as e:
            problems.append(f"U1: cannot read {kind} file {ref['path']}: {e.strerror}")
            continue
        if hashlib.sha256(data).hexdigest() != ref.get("sha256"):
            problems.append(f"U1: sha256 of the {kind} file {ref['path']} does not match the binding")
            continue
        try:
            doc = json.loads(data.decode("utf-8"))
        except ValueError as e:
            problems.append(f"U1: {kind} file {ref['path']} is not JSON: {e}")
            continue
        bad = _validate(kind, doc)
        if bad:
            problems += [f"U1: {kind} file {ref['path']} does not validate: {b}" for b in bad]
            continue
        docs[kind] = doc
    for k in ("expectFloorMs", "maxExpectAlreadyTrue"):
        v = cfg.get(k)
        if k in cfg and (not isinstance(v, int) or isinstance(v, bool) or v < 0):
            problems.append(f"U1: the binding's ui.{k} must be a non-negative integer")
    if "selectors" not in cfg:
        problems.append("U1: the binding's ui section has no selectors file")
    if problems:
        return None
    return UiSide(docs.get("selectors"), docs.get("expectations"), cfg.get("expectFloorMs"), cfg.get("maxExpectAlreadyTrue"))


# ---------------------------------------------------------------- the UI side

class UiSide:
    def __init__(self, selectors, expectations, floor_ms=None, max_already_true=None):
        self.selectors, self.expectations, self.floor_ms = selectors, expectations, floor_ms
        self.max_already_true = max_already_true          # the binding's ui.maxExpectAlreadyTrue (None: only count)
        self.positions = (expectations or {}).get("positions", {})
        self.derivation_floor = ((expectations or {}).get("derivation") or {}).get("floorMs", FLOOR_DEFAULT_MS)

    # --- resolution (2.5)
    def resolve_ref(self, ref):
        """The resolved record of a reference, or None when the selectors file has no such entry."""
        screen, ctrl = parse_ref(ref)
        sc = self.selectors.get("screens", {}).get(screen)
        if sc is None:
            return None
        if ctrl is None:
            return {"ref": ref, "window": copy.deepcopy(sc["window"])}
        c = (sc.get("controls") or {}).get(ctrl)
        if c is None:
            return None
        rec = {"ref": ref, "window": copy.deepcopy(sc["window"]), "path": copy.deepcopy(c["path"])}
        if "controlType" in c:
            rec["controlType"] = c["controlType"]
        return rec

    def resolve(self, value):
        """The value of a `$ui` argument -> resolved record (used by the `selector` adapter form)."""
        if not is_ui_ref(value):
            raise FlowError("InvalidArgument", f"selector argument is not a $ui reference: {value!r}", BEFORE)
        rec = self.resolve_ref(value["$ui"])
        if rec is None:
            raise FlowError("InvalidArgument", f"{value['$ui']} is not in the selectors file", BEFORE)
        return rec

    # --- the effective window (10)
    def effective_within(self, entry):
        w, up = entry["expect"]["withinMs"], self.floor_ms
        if up is None:
            return w
        if entry["origin"] == "manual":
            return w + max(0, up - FLOOR_DEFAULT_MS)
        fl = self.derivation_floor
        return w - fl + max(fl, up)

    # --- the expect of a call (9.1)
    def expect_for(self, spos, ad):
        """-> (expect dict or None, expectState). Only an `approved` position with an Expect yields one."""
        e = self.positions.get(spos)
        if e is None:
            return None, "absent"
        st = e["approval"]["state"]
        if st != "approved":
            return None, st
        if e["expect"] is None:
            return None, "none"
        ex = copy.deepcopy(e["expect"])
        ex["withinMs"] = self.effective_within(e)
        if ex.get("element"):
            ex["element"] = self.resolve(({"$ui": ex["element"]}))
        if ex["kind"] == "valueEquals":
            ex["value"] = {"arg": value_tool_arg(ad, ex["value"]["arg"])}
        ex["provenance"] = {"position": spos, "state": "approved"}
        return ex, "approved"


def value_tool_arg(ad, src_arg):
    """The tool argument that carries source argument `src_arg` unchanged (a plain `from`), or None."""
    for t, d in ((ad or {}).get("args") or {}).items():
        if d.get("from") == src_arg and not ({"map", "asList"} & set(d)):
            return t
    return None


# ---------------------------------------------------------------- static view of the program

def static_calls(prog):
    """[(static position, call statement)] for every call reachable from the entry flow (sub-flows per call site)."""
    out = []

    def block(stmts, base, stack):
        for i, s in enumerate(stmts):
            pos = position.stmt(base, i)
            k = s["kind"]
            if k == "call":
                out.append((static_position(pos), s))
            elif k == "callFlow":
                f = s["flow"]
                if f in prog["flows"] and f not in stack:
                    block(prog["flows"][f]["body"], position.callee(pos, f), stack | {f})
            elif k == "if":
                block(s["then"], position.branch(pos, "t"), stack)
                block(s.get("else") or [], position.branch(pos, "e"), stack)
            elif k in ("forEach", "forRange", "while", "retry"):
                block(s["body"], pos, stack)
            elif k == "try":
                block(s["body"], position.branch(pos, "b"), stack)
                for ai, arm in enumerate(s.get("catch", [])):
                    block(arm["body"], position.catch_arm(pos, ai), stack)
                block(s.get("finally") or [], position.branch(pos, "f"), stack)
    entry = prog["entry"]
    if entry in prog.get("flows", {}):
        block(prog["flows"][entry]["body"], position.entry(entry), {entry})
    return out


def selector_args(ad):
    """{tool arg: source arg or "uiContext"} of the adapter's `{"selector": ...}` entries."""
    return {t: d["selector"] for t, d in ((ad or {}).get("args") or {}).items() if "selector" in d}


def is_implicit(binding, cap):
    return bool((binding.tools.get(cap) or {}).get("implicitTarget"))


def call_target(s, ad, binding):
    """The target of a call (ui.md 3.3): the `$ui` reference string, or None; and whether it is an implicit one.
    `uiContext` wins when present, even beside an explicit `$ui`."""
    ctx = s.get("uiContext")
    if is_ui_ref(ctx):
        return ctx["$ui"], True
    sel = selector_args(ad)
    explicit = [(t, a) for t, a in sel.items() if a != "uiContext"]
    explicit.sort(key=lambda ta: ta[0] != "target")          # the tool argument `target` first
    for _t, a in explicit:
        v = s.get("args", {}).get(a)
        if is_ui_ref(v):
            return v["$ui"], False
    return None, False


def uses_ui(prog):
    return bool(find_refs(prog))


# ---------------------------------------------------------------- launches (U7) and the arguments the runner supplies

RUN_APPLICATION_TOOL = "ui.run_application"
CLOSE_WINDOW_TOOL = "ui.close_window"


def normalize_exe(path):
    """`C:\\Windows\\System32\\notepad.exe` -> `notepad`: the base name, minus a trailing `.exe`, lowercased.
    The same rule as the derivation's (ui.md 12); anything without a name yields `""` and never matches."""
    if not isinstance(path, str):
        return ""
    base = path.replace("/", "\\").rsplit("\\", 1)[-1]
    if base.lower().endswith(".exe"):
        base = base[:-len(".exe")]
    return base.lower()


def _normalize_win_path(path):
    return path.replace("/", "\\").lower()


def _is_literal(v):
    return not (isinstance(v, dict) and ("var" in v or "op" in v or "list" in v or "record" in v))


def _tool_value(ad, tool_arg, args):
    """(known, value) of a tool argument at load time. Only `from` (without `map`/`asList`) and `const`
    of literals are known; `expr`, `selector`, a mapped value and a non-literal stay unknown."""
    if ad is None:
        v = args.get(tool_arg)
        return (True, v) if _is_literal(v) else (False, None)
    d = (ad.get("args") or {}).get(tool_arg)
    if d is None or "from" not in d and "const" not in d:
        return False, None
    if "const" in d:
        return True, d["const"]
    if "map" in d or "asList" in d:
        return False, None
    name = d["from"]
    if name in args:
        v = args[name]
        return (True, v) if _is_literal(v) else (False, None)
    return True, d.get("ifAbsent")


def _allow_entries(binding):
    raw = getattr(binding, "raw", None) or {}
    allow = ((raw.get("ui") or {}).get("launch") or {}).get("allow")
    return allow if isinstance(allow, list) else []


def allow_entry_matches(entry, path, args_known, command_args):
    """Whether a `ui.launch.allow` entry covers `path`. `sha256` is checked by the server at run time, never here."""
    if not isinstance(entry, dict) or not isinstance(path, str):
        return False
    exe = normalize_exe(path)
    name, epath = entry.get("name"), entry.get("path")
    by_name = isinstance(name, str) and bool(name) and bool(exe) and normalize_exe(name) == exe
    by_path = isinstance(epath, str) and bool(epath) and _normalize_win_path(epath) == _normalize_win_path(path)
    if not (by_name or by_path):
        return False
    rule = entry.get("args", "none")
    if rule == "any":
        return True
    if rule == "none":
        return not args_known or command_args is None or command_args == ""
    return False


def _launch_calls(prog, binding):
    """(static position, call, path known, path, args known, commandArgs) of every bound `ui.run_application` call."""
    out = []
    for spos, s in static_calls(prog):
        if (binding.entry(s["capability"]) or {}).get("tool") != RUN_APPLICATION_TOOL:
            continue
        ad = binding.adapter_for(s["capability"])
        args = s.get("args", {})
        known_p, path = _tool_value(ad, "path", args)
        known_a, cargs = _tool_value(ad, "commandArgs", args)
        out.append((spos, s, known_p, path, known_a, cargs))
    return out


def u7_problems(prog, binding):
    """U7 refusals (ui.md 11): no allowlist while the program launches, or a literal path no entry covers."""
    calls = _launch_calls(prog, binding)
    if not calls:
        return []
    allow = _allow_entries(binding)
    if not allow:
        return [f"U7: {spos} ({s['capability']}): the program launches an application but the binding's "
                f"ui.launch.allow list is missing or empty" for spos, s, *_ in calls]
    P = []
    for spos, s, known_p, path, known_a, cargs in calls:
        if not known_p:
            continue            # a warning, not a refusal: the server enforces the list at run time
        if not any(allow_entry_matches(e, path, known_a, cargs) for e in allow):
            P.append(f"U7: {spos} ({s['capability']}): runApplication path {path!r} matches no ui.launch.allow entry")
    return P


def u7_warnings(prog, binding):
    """U7 warnings: a launch whose path is not a literal (the server enforces the allowlist at run time)."""
    calls = _launch_calls(prog, binding)
    if not calls or not _allow_entries(binding):
        return []
    return [f"U7: {spos} ({s['capability']}): non-literal runApplication path; "
            f"the server enforces ui.launch.allow at run time" for spos, s, known_p, *_ in calls if not known_p]


def launch_allow_list(binding):
    """A copy of the binding's `ui.launch.allow` entries (the runner hands them to the launcher)."""
    return copy.deepcopy(_allow_entries(binding))


def close_own_pids_only(binding):
    """Whether the binding's `ui.close.ownPidsOnly` flag is set (default false)."""
    raw = getattr(binding, "raw", None) or {}
    return ((raw.get("ui") or {}).get("close") or {}).get("ownPidsOnly") is True


def runner_tool_args(binding, tool, own_pids=()):
    """The tool arguments the runner supplies on top of the adapter's: `allow` to the launcher, `ownPids`
    to the closer when the binding asks for it. The program and the adapters never write these."""
    if tool == RUN_APPLICATION_TOOL:
        allow = launch_allow_list(binding)
        return {"allow": allow} if allow else {}
    if tool == CLOSE_WINDOW_TOOL and close_own_pids_only(binding):
        return {"ownPids": [p for p in own_pids if isinstance(p, int) and not isinstance(p, bool)]}
    return {}


def record_launch_pid(own_pids, tool, tool_result):
    """Remember the `pid` a `ui.run_application` call of this run returned (for `ownPids`)."""
    if tool == RUN_APPLICATION_TOOL and isinstance(tool_result, dict):
        pid = tool_result.get("pid")
        if isinstance(pid, int) and not isinstance(pid, bool):
            own_pids.append(pid)


# ---------------------------------------------------------------- load-time checks U2 to U5 and U7

def check_program(prog, binding):
    """Problems of U2 (references), U3 (expectations against the program), U4 (expectKinds), U5 (uiContext),
    U7 (the launch allowlist). U7 warnings come from u7_warnings (check() appends them to its warnings)."""
    P = []
    ui = binding.ui
    refs = find_refs(prog)
    if ui is None:
        if refs:
            P.append("U2: the program uses $ui references but the binding has no ui section")
        # U5 below still applies: an implicit-target call with no uiContext
    else:
        for r in sorted(set(refs)):
            if ui.resolve_ref(r) is None:
                P.append(f"U2: {r} is not in the selectors file")
    calls = static_calls(prog)
    for spos, s in calls:
        cap = s["capability"]
        ad = binding.adapter_for(cap)
        if is_implicit(binding, cap) and not is_ui_ref(s.get("uiContext")):
            P.append(f"U5: {spos} ({cap}) acts on the focus and has no uiContext (ImplicitTargetUnresolved)")
        if is_implicit(binding, cap) and ad is not None and "uiContext" not in selector_args(ad).values():
            P.append(f"U5: the adapter of {cap} does not pass uiContext to the tool")
        for a, v in s.get("args", {}).items():
            if is_ui_ref(v) and ad is not None and a not in selector_args(ad).values():
                P.append(f"U2: {spos}: $ui argument {a} of {cap} is not passed with a selector entry of the adapter")
        for t, a in selector_args(ad).items():
            if a != "uiContext" and a in s.get("args", {}) and not is_ui_ref(s["args"][a]):
                P.append(f"U2: {spos}: argument {a} is passed with a selector entry and must be a $ui literal")
    if ui is not None and ui.expectations is not None:
        P += _check_expectations(ui, binding, calls)
    P += u7_problems(prog, binding)
    return P


def _check_expectations(ui, binding, calls):
    P = []
    by_pos = {}
    for spos, s in calls:
        by_pos.setdefault(spos, s)
    for spos, e in ui.positions.items():
        s = by_pos.get(spos)
        if s is None:
            P.append(f"U3: {spos} is not the static position of a call of the program (ExpectationsStale)")
            continue
        cap = s["capability"]
        if e["capability"] != cap:
            P.append(f"U3: {spos}: capability {e['capability']} differs from the call's {cap} (ExpectationsStale)")
        ad = binding.adapter_for(cap)
        tgt, _ = call_target(s, ad, binding)
        if tgt is None:
            P.append(f"U3: {spos}: the call has no UI target but the expectations file has an entry (ExpectationsStale)")
            continue
        if e["target"] != tgt:
            P.append(f"U3: {spos}: target {e['target']} differs from the call's {tgt} (ExpectationsStale)")
            continue
        rec = ui.resolve_ref(tgt)
        if rec is not None and jcs(rec) != jcs(e["targetSelector"]):
            P.append(f"U3: {spos}: targetSelector differs from what {tgt} resolves to now (ExpectationsStale)")
        if e["approval"]["state"] != "approved" or e["expect"] is None:
            continue
        ex = e["expect"]
        tool = (binding.entry(cap) or {}).get("tool")
        tdef = binding.tools.get(tool)
        if tdef is None or "expect" not in (((tdef.get("inputSchema") or {}).get("properties")) or {}):
            P.append(f"U4: {spos}: tool {tool} does not declare an expect argument")
        elif ex["kind"] not in (tdef.get("expectKinds") or []):
            P.append(f"U4: {spos}: tool {tool} does not list {ex['kind']} in expectKinds")
        if ex.get("element") and ui.resolve_ref(ex["element"]) is None:
            P.append(f"U2: {spos}: expect element {ex['element']} is not in the selectors file")
        if ex["kind"] == "valueEquals" and value_tool_arg(ad, ex["value"]["arg"]) is None:
            P.append(f"U4: {spos}: valueEquals argument {ex['value']['arg']} is not passed to the tool by a plain from entry")
    return P


# ---------------------------------------------------------------- U6 report

_SPECIAL_KEY = re.compile(r"\{[^{}]+\}")


def _special_keys(s, ad):
    """Whether the literal `text` a call sends contains a key (`{Enter}`, ...): a lower bound of Unverifiable."""
    t = (ad or {}).get("args", {}).get("text") or {}
    v = s.get("args", {}).get(t.get("from"))
    return isinstance(v, str) and bool(_SPECIAL_KEY.search(v.replace("{{}", "").replace("{}}", "")))


def report(prog, binding):
    """The U6 report: per effectful UI call the expectState, the uiContext strength and the effective withinMs."""
    ui = binding.ui
    rows, counts = [], dict.fromkeys(STATES, 0)
    strengths = {"element": 0, "screen": 0}
    for spos, s in static_calls(prog):
        cap = s["capability"]
        ad = binding.adapter_for(cap)
        tgt, implicit = call_target(s, ad, binding)
        if tgt is None:
            continue
        tool = (binding.entry(cap) or {}).get("tool")
        if (binding.tools.get(tool) or {}).get("poll") or ((binding.tools.get(cap) or {}).get("safety") or {}).get("effect") == "ReadOnly":
            continue              # a wait or a read: nothing to confirm
        ex, state = ui.expect_for(spos, ad) if ui else (None, "absent")
        counts[state] += 1
        row = {"position": spos, "capability": cap, "target": tgt, "expectState": state,
               "withinMs": ex["withinMs"] if ex else None}
        if implicit:
            row["strength"] = "element" if "/" in parse_ref_for_strength(tgt) else "screen"
            strengths[row["strength"]] += 1
        if ex is None and _special_keys(s, ad):
            row["unverifiable"] = "special key without an approved expect"
        rows.append(row)
    return {"positions": rows, "expectStates": counts, "uiContextStrength": strengths}


def parse_ref_for_strength(ref):
    screen, ctrl = parse_ref(ref)
    return "x/y" if ctrl is not None else "x"


def format_report(rep):
    c, st = rep["expectStates"], rep["uiContextStrength"]
    lines = ["UI report (load time):",
             "  expectState: " + ", ".join(f"{k}={c[k]}" for k in STATES),
             f"  uiContext strength: element={st['element']}, screen={st['screen']}"]
    for r in rep["positions"]:
        bits = [r["expectState"]]
        if r["withinMs"] is not None:
            bits.append(f"withinMs={r['withinMs']}")
        if "strength" in r:
            bits.append(f"uiContext={r['strength']}")
        if "unverifiable" in r:
            bits.append(f"Unverifiable: {r['unverifiable']}")
        lines.append(f"  {r['position']}  {r['capability']}  {r['target']}  " + "  ".join(bits))
    n = c["proposed"] + c["rejected"] + c["absent"]
    if n:
        lines.append(f"  {n} position(s) not approved: the call runs with its own check only")
    return lines
