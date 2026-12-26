"""Selector resolution on a snapshot tree (ui.md sections 2.1, 2.4, 2.5). Pure: works on ``Node`` and a ``Backend``.

A resolved record (``target``) is ``{"ref", "window": [steps], "path": [steps], "controlType"?}``. The first ``window`` step
finds a top-level window, every further step of ``window`` and of ``path`` searches the descendants of the previous
element. A step that matches more than one element and has no ``index`` is ``ElementAmbiguous``; no match is
``ElementNotFound``. There is no first-match fallback.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .data import load_table
from .model import Backend, Node, ToolError

ATTRS = ("Name", "ClassName", "AutomationId", "ProcessName")
OPS = ("eq", "ne", "contains", "startsWith", "endsWith")


def _op(op: str, actual: str, want: str) -> bool:
    return {"eq": actual == want, "ne": actual != want, "contains": want in actual,
            "startsWith": actual.startswith(want), "endsWith": actual.endswith(want)}[op]


def _attr(node: Node, attr: str) -> str:
    return {"Name": node.name, "ClassName": node.class_name, "AutomationId": node.automation_id,
            "ProcessName": node.process_name}[attr]


def step_matches(node: Node, step: dict) -> bool:
    """Attributes only (``controlType`` is a hint, not a condition). ``ProcessName`` is compared case-insensitively."""
    for attr, conds in step["match"].items():
        actual = _attr(node, attr)
        for op, want in conds.items():
            if attr == "ProcessName":
                ok = _op(op, actual.lower(), want.lower())
            else:
                ok = _op(op, actual, want)
            if not ok:
                return False
    return True


def validate_selector(sel, *, need_path: bool = False) -> None:
    """Structure check of a resolved record the server received as an argument (InvalidArgument, BeforeEffect)."""
    def bad(m):
        raise ToolError("InvalidArgument", f"selector: {m}")
    if not isinstance(sel, dict) or not isinstance(sel.get("ref"), str):
        bad("a resolved record with 'ref' is required")
    win = sel.get("window")
    if not isinstance(win, list) or not win:
        bad("'window' must be a non-empty list of steps")
    path = sel.get("path", [])
    if not isinstance(path, list) or (need_path and "path" not in sel):
        bad("'path' must be a list")
    for where, steps in (("window", win), ("path", path)):
        for k, st in enumerate(steps):
            if not isinstance(st, dict) or not isinstance(st.get("match"), dict) or not st["match"]:
                bad(f"{where}[{k}] needs a non-empty 'match'")
            for attr, conds in st["match"].items():
                if attr not in ATTRS or (attr == "ProcessName" and where != "window"):
                    bad(f"{where}[{k}]: attribute {attr} is not allowed")
                if not isinstance(conds, dict) or not conds or any(o not in OPS or not isinstance(v, str) for o, v in conds.items()):
                    bad(f"{where}[{k}].{attr}: bad condition")
            if "index" in st and (not isinstance(st["index"], int) or isinstance(st["index"], bool) or st["index"] < 0):
                bad(f"{where}[{k}]: index must be an integer >= 0")


@dataclass
class Resolved:
    node: Node
    mismatches: list = field(default_factory=list)   # step controlType hints that did not match (evidence, never a failure)


def _hint_set(control_type: str) -> set:
    ent = load_table("pad-element-tags.json")["tags"].get(control_type.lower())
    return set(ent["controlTypes"]) if ent else {control_type}


def _pick(cands: list[Node], step: dict, ref: str, what: str) -> Node:
    if not cands:
        raise ToolError("ElementNotFound", f"{ref}: no match for {what}")
    if "index" in step:
        if step["index"] >= len(cands):
            raise ToolError("ElementNotFound", f"{ref}: index {step['index']} of {len(cands)} for {what}")
        return cands[step["index"]]
    if len(cands) > 1:
        raise ToolError("ElementAmbiguous", f"{ref}: {len(cands)} matches and no index for {what}")
    return cands[0]


def _note(res: Resolved, node: Node, step: dict) -> None:
    ct = step.get("controlType")
    if ct and node.control_type not in _hint_set(ct):
        res.mismatches.append({"expected": ct, "actual": node.control_type})


def resolve_window(backend: Backend, sel: dict) -> Resolved:
    """Only the first window step: the top-level window."""
    st = sel["window"][0]
    node = _pick([w for w in backend.top_windows() if step_matches(w, st)], st, sel["ref"], "window")
    res = Resolved(node)
    _note(res, node, st)
    return res


def resolve(backend: Backend, sel: dict) -> Resolved:
    """The element a record designates (window steps, then path steps).

    The window is unique (two matching windows are ambiguous). Below it a step may match several elements as long as the WHOLE
    path leads to one: the steps are followed from every element the previous step matched, and only the number of distinct
    elements at the end counts (a PAD path through two panes of the same class, one inside the other, is the usual case). A step
    with ``index`` takes that element of the combined matches of the step, in discovery order."""
    res = resolve_window(backend, sel)
    cur = [res.node]
    steps = sel["window"][1:] + sel.get("path", [])
    for st in steps:
        nxt, seen = [], set()
        for parent in cur:
            for c in backend.descendants(parent, st):
                if c.runtime_id not in seen and step_matches(c, st):
                    seen.add(c.runtime_id)
                    nxt.append(c)
        if not nxt:
            raise ToolError("ElementNotFound", f"{sel['ref']}: no match for step")
        if "index" in st:
            if st["index"] >= len(nxt):
                raise ToolError("ElementNotFound", f"{sel['ref']}: index {st['index']} of {len(nxt)} for step")
            nxt = [nxt[st["index"]]]
        cur = nxt
        if len(cur) == 1:
            _note(res, cur[0], st)
    if len(cur) > 1:
        raise ToolError("ElementAmbiguous", f"{sel['ref']}: {len(cur)} matches and no index for step")
    res.node = cur[0]
    return res


def walk(node: Node):
    """All descendants in tree order (the default of ``Backend.descendants``)."""
    for c in node.children():
        yield c
        yield from walk(c)
