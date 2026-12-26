"""Static positions of the UI calls of a program (spec program.md section 7, ui.md section 6)."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .selectors import normalize_exe

RUN_APPLICATION_ARG = "ApplicationPath"


@dataclass(frozen=True)
class CallSite:
    position: str          # static position
    capability: str
    target: str | None     # `$ui` reference (element, or screen for a screen-strength context)
    implicit: bool         # target comes from `uiContext`
    straight: bool         # on the straight line of the entry flow (the only derivable positions in v0)
    stmt: dict
    run_app_exe: str | None = None    # normalized exe of the nearest preceding literal-exe launch in the same block


def escape_flow(name: str) -> str:
    return "".join(c if re.fullmatch(r"[A-Za-z0-9_-]", c) else "".join(f"%{b:02X}" for b in c.encode()) for c in name)


def _ui(v) -> str | None:
    if isinstance(v, dict) and isinstance(v.get("$ui"), str):
        return v["$ui"]
    return None


def target_of(stmt: dict) -> tuple[str | None, bool]:
    """The target of a call (ui.md 3.3): `uiContext` when present, else the `$ui` passed as an argument."""
    ref = _ui(stmt.get("uiContext"))
    if ref:
        return ref, True
    for v in (stmt.get("args") or {}).values():
        ref = _ui(v)
        if ref:
            return ref, False
    return None, False


def is_run_application(capability) -> bool:
    return "runapplication" in [n.lower() for n in str(capability).split(".")]


def _literal_exe(stmt: dict) -> str | None:
    v = (stmt.get("args") or {}).get(RUN_APPLICATION_ARG)
    return normalize_exe(v) or None if isinstance(v, str) else None


def preceding_run_app_exe(block, index: int) -> str | None:
    """Normalized exe of the nearest preceding launch in the same block with a literal usable path (ui.md 12).
    A launch whose path is not a literal, or yields no exe name, is skipped and the search goes further back."""
    for prev in reversed((block or [])[:index]):
        if prev.get("kind") == "call" and is_run_application(prev.get("capability")):
            exe = _literal_exe(prev)
            if exe is not None:
                return exe
    return None


def collect_calls(program: dict) -> list[CallSite]:
    """Every call with a UI target, in program order, with its static position."""
    flows = program["flows"]
    out: list[CallSite] = []

    def walk(block, prefix: str, straight: bool, stack: tuple[str, ...]) -> None:
        seq = block or []
        for i, st in enumerate(seq):
            p = f"{prefix}.{i}"
            kind = st.get("kind")
            if kind == "call":
                ref, implicit = target_of(st)
                if ref:
                    out.append(CallSite(p, st["capability"], ref, implicit, straight, st, preceding_run_app_exe(seq, i)))
            elif kind == "if":
                walk(st.get("then"), p + ".t", False, stack)
                walk(st.get("else"), p + ".e", False, stack)
            elif kind in ("forEach", "forRange", "while", "retry"):
                walk(st.get("body"), p, False, stack)
            elif kind == "try":
                walk(st.get("body"), p + ".b", False, stack)
                for k, arm in enumerate(st.get("catch") or []):
                    walk(arm.get("body"), p + f".c{k}", False, stack)
                walk(st.get("finally"), p + ".f", False, stack)
            elif kind == "scope":
                walk(st.get("body"), p + ".b", False, stack)
            elif kind == "callFlow":
                name = st.get("flow")
                if name in flows and name not in stack:
                    walk(flows[name].get("body"), f"{p}:{escape_flow(name)}", False, stack + (name,))

    entry = program["entry"]
    walk(flows[entry].get("body"), escape_flow(entry), True, (entry,))
    return out
