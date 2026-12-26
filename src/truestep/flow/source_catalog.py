"""Minimal capability catalogs of the converters' source namespaces ``pad.*`` and ``uipath.*``.

    python -m truestep.flow.source_catalog [--check]

A program converted by ``pad2flowir`` or ``uipath2flowir`` calls capabilities that no server
defines yet. A runner checks capability names at load time against catalogs (program.md section 9,
3), so these catalogs list every capability the converters can emit, **generated from the
converters' own knowledge**:

* PAD: the action ids of the converter's corpus (``tests/fixtures/*.txt``): the converter has no
  fixed table of PAD actions, a call is named after the action id (``capability_name``).
* UiPath: every generic activity of the parser's node classes (the converter's table of activities
  without a dedicated lowering), their argument names, plus the Office scopes (``open``/``close``).
* Both: the argument names, result fields (``bind``), resource kinds and named error codes that
  the converted corpus actually uses; an argument type is recorded only when every use agrees
  (literal string, boolean or integer).

What the converter cannot know is declared **strictly**: effect ``Destructive``, not idempotent,
not verifiable, and every failure ``MaybeAfterEffect``. These behavior declarations are not used
once the capability is bound to a tool: the tool catalog decides them
(catalog-and-binding.md section 2). The source entry therefore declares the **shape** only: its
``inputSchema`` carries no ``callId`` (a program never writes one, program.md section 5), an
argument named ``Files`` keeps the ``any`` type (a binding may fan such an argument out to one
tool call per element), and an action the converter calls with ``into`` (a condition action, whose
boolean the converter reads from the result field ``result``) declares
``result: boolean`` in its ``outputSchema``.
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from pathlib import Path
from typing import Any

from . import pad2flowir, uipath2flowir
from .convert_common import dumps, lower_camel, walk_statements

ROOT = Path(__file__).resolve().parents[3] / "flow"
FIXTURES = ROOT / "tests" / "fixtures"
OUT_DIR = ROOT / "catalogs"
VERSION = "0.1.0"

_UNKNOWN = "unknown"   # marks an argument whose uses disagree

# Guessed error names for the UI lifecycle adapters' generator input (spec section 9.1, A7: every mapping
# target must be declared in the source catalog's errors of that capability). A 308-flow PAD corpus census
# found no named error cases for these modules (only catch-all, 'all', and web-automation names), so the
# three per-module ActionFailed codes are the whole table. The generic per-module code below already declares
# each of them; this table records the generator input explicitly so a future observed name has a home.
_EXTRA_ERROR_CODES: dict[str, tuple[str, ...]] = {
    "system": ("pad.system.ActionFailed",),
    "uiAutomation": ("pad.uiAutomation.ActionFailed",),
    "mouseAndKeyboard": ("pad.mouseAndKeyboard.ActionFailed",),
}


class _Cap:
    def __init__(self, source: str):
        self.source = source
        self.args: dict[str, str | None] = {}      # name -> type, or None when unknown/conflicting
        self.outs: set[str] = set()
        self.into = False                         # seen called with into: a condition action
        self.resource_args: dict[str, str] = {}    # arg name -> resource kind
        self.acquires: str | None = None
        self.releases: str | None = None

    def arg(self, name: str, t: str | None) -> None:
        if name in self.args and self.args[name] != t:
            t = None
        self.args[name] = t if name not in self.args or self.args[name] == t else None


def _type_of(e: Any) -> str | None:
    if isinstance(e, bool):
        return "boolean"
    if isinstance(e, str):
        return "string"
    if isinstance(e, dict) and set(e) == {"$int"}:
        return "integer"
    return None


class Collector:
    def __init__(self, namespace: str):
        self.ns = namespace
        self.caps: dict[str, _Cap] = {}
        self.codes: dict[str, set[str]] = {}   # module (or "") -> source error codes seen

    def cap(self, name: str, source: str) -> _Cap:
        return self.caps.setdefault(name, _Cap(source))

    def add_call(self, call: dict[str, Any], source: str, resources: dict[str, str]) -> None:
        if not call["capability"].startswith(self.ns + "."):
            return
        c = self.cap(call["capability"], source)
        for k, v in call.get("args", {}).items():
            if isinstance(v, dict) and set(v) == {"$resource"}:
                c.resource_args[k] = resources.get(v["$resource"], "")
                c.arg(k, None)
            else:
                c.arg(k, _type_of(v))
        c.outs.update(call.get("bind", {}).values())
        if "into" in call:
            c.into = True   # only a condition action is called with into (pad2flowir.condition_call)

    def add_program(self, program: dict[str, Any]) -> None:
        for flow in program["flows"].values():
            self._block(flow["body"], {})

    def _block(self, body: list[dict[str, Any]], resources: dict[str, str]) -> None:
        for st in body:
            k = st["kind"]
            if k == "call":
                self.add_call(st, st["origin"]["action"], resources)
            elif k == "scope":
                res = {**resources, st["resource"]["name"]: st["resource"]["kind"]}
                src = st["origin"]["action"]
                for part in ("open", "close"):
                    cap = st[part]["capability"]
                    if cap.startswith(self.ns + "."):
                        c = self.cap(cap, f"{src} ({part})")
                        if part == "open":
                            c.acquires = st["resource"]["kind"]
                        else:
                            c.releases = st["resource"]["kind"]
                        for ak, av in st[part].get("args", {}).items():
                            if isinstance(av, dict) and set(av) == {"$resource"}:
                                c.resource_args[ak] = res.get(av["$resource"], "")
                                c.arg(ak, None)
                            else:
                                c.arg(ak, _type_of(av))
                self._block(st["body"], res)
            for key in ("then", "else", "body", "finally"):
                if k != "scope" and isinstance(st.get(key), list):
                    self._block(st[key], resources)
            for arm in st.get("catch", []) or []:
                for code in arm["codes"]:
                    if code.startswith(self.ns + "."):
                        module = code.split(".")[1] if self.ns == "pad" else ""
                        self.codes.setdefault(module, set()).add(code)
                self._block(arm["body"], resources)


def _module(cap: str, ns: str) -> str:
    return cap.split(".")[1] if ns == "pad" else ""


def build_catalog(ns: str, col: Collector) -> dict[str, Any]:
    actions = []
    for name in sorted(col.caps):
        c = col.caps[name]
        module = _module(name, ns)
        props: dict[str, Any] = {}
        for a in sorted(c.args):
            t = c.args[a]
            p: dict[str, Any] = {}
            if a in c.resource_args and c.resource_args[a]:
                p = {"type": "string", "x-flowir-type": f"resource:{c.resource_args[a]}"}
            elif a == "Files":
                pass   # any: a binding may fan this argument out to one tool call per element
            elif t:
                p = {"type": t}
            props[a] = p
        acquires = c.acquires is not None
        # strictest: an unknown action may do anything and may fail after doing it. (An action that
        # acquires a resource must be idempotent without a callId, catalog.schema.json.) No action
        # carries a callId parameter: bound behavior comes from the tool catalog, and a program
        # never writes callId (catalog-and-binding.md section 2, program.md section 5).
        idempotent = acquires
        outs = {o: {} for o in sorted(c.outs)}
        outs["verification"] = {"type": "object"}
        if c.into:
            outs["result"] = {"type": "boolean"}   # the converter reads the condition bool from here
        generic = f"{ns}.{module}.ActionFailed" if ns == "pad" else "uipath.ActivityFailed"
        extra = _EXTRA_ERROR_CODES.get(module, ()) if ns == "pad" else ()
        codes = sorted({generic, *extra, *col.codes.get(module, set())})
        action: dict[str, Any] = {
            "id": name,
            "description": f"{'PAD action' if ns == 'pad' else 'UiPath activity'} {c.source}: generated placeholder, "
                           "semantics, safety and error codes are not known (strictest assumptions)",
            "aliases": [c.source],
            "safety": {"effect": "Destructive", "idempotent": idempotent},
            "requiresCallId": not idempotent,
            "verification": {"verifiable": False, "reason": "unknown source action: no verification is defined"},
            "annotations": {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": idempotent, "openWorldHint": True},
            "inputSchema": {"type": "object", "properties": props, "additionalProperties": False},
            "outputSchema": {"type": "object", "properties": outs, "required": ["verification"], "additionalProperties": False},
            "errors": [{"code": "InvalidArgument", "timing": "BeforeEffect"},
                       *[{"code": code, "timing": "MaybeAfterEffect",
                          **({"description": "any failure of the action: every failure is assumed to be MaybeAfterEffect"}
                             if code == generic else {})} for code in codes]],
        }
        if ns == "pad":   # UI flags (spec/ui.md section 4): the converter decides uiContext from them
            if name in pad2flowir.UI_SETS_FOCUS:
                action["setsFocus"] = True
            if name in pad2flowir.UI_IMPLICIT_TARGET:
                action["implicitTarget"] = True
        if acquires:
            action["resource"] = {"acquires": c.acquires, "reacquirable": False}
        elif c.releases is not None:
            action["resource"] = {"releases": c.releases}
        actions.append(action)
    return {"schemaVersion": 6, "server": {"name": f"flowir-{ns}-source", "version": VERSION}, "actions": actions}


# ---------------------------------------------------------------- the converters' tables

def pad_collector(files: list[Path]) -> Collector:
    col = Collector("pad")
    for f in files:
        program, _ = pad2flowir.convert_file(f)
        col.add_program(program)
    return col


def uipath_collector(paths: list[Path]) -> Collector:
    from truestep.uipath.dsl import types as T
    col = Collector("uipath")
    # every generic activity the parser knows: argument names from its fields
    for cname, cls in sorted(vars(T).items()):
        if not (isinstance(cls, type) and dataclasses.is_dataclass(cls) and cname.endswith("Node")):
            continue
        if cname == "UnknownActivityNode" or hasattr(uipath2flowir.UiPathConverter, "n_" + cname) or cname in uipath2flowir._SCOPES:
            continue
        if any("Node" in str(f.type) for f in dataclasses.fields(cls)):
            continue   # a container: the converter reports it as unsupported
        act = cname[:-4]
        c = col.cap("uipath." + lower_camel(act), act)
        reader = cname.startswith(uipath2flowir._READER_PREFIXES)
        for f in dataclasses.fields(cls):
            if f.name in ("display_name", "extra_attrs", "has_populated_collections", "has_populated_files"):
                continue
            arg = uipath2flowir.snake_to_camel(f.name)
            c.arg(arg, None)
            if f.name in uipath2flowir._NODE_OUT_NAMES or (reader and f.name in uipath2flowir._READER_OUT_NAMES):
                c.outs.add(arg)
    for p in paths:
        program, _ = uipath2flowir.convert_path(p)
        col.add_program(program)
    return col


def default_corpus() -> tuple[list[Path], list[Path]]:
    pad = sorted(FIXTURES.glob("*.txt"))
    uipath = [FIXTURES / "uipath_xaml_probe", *sorted((FIXTURES / "uipath_conv").iterdir())]
    return pad, uipath


def generate() -> dict[str, dict[str, Any]]:
    pad, uipath = default_corpus()
    return {"pad": build_catalog("pad", pad_collector(pad)), "uipath": build_catalog("uipath", uipath_collector(uipath))}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="truestep.flow.source_catalog", description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true", help="fail if the files in catalogs/ differ from the generated ones")
    a = ap.parse_args(argv)
    ok = True
    for ns, cat in generate().items():
        path = OUT_DIR / f"{ns}.catalog.json"
        text = dumps(cat)
        if a.check:
            if not path.is_file() or path.read_text(encoding="utf-8") != text:
                print(f"{path}: out of date (python -m truestep.flow.source_catalog)", file=sys.stderr)
                ok = False
        else:
            OUT_DIR.mkdir(exist_ok=True)
            path.write_text(text, encoding="utf-8")
            print(f"{path}: {len(cat['actions'])} actions", file=sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
