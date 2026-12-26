"""``expect`` of a UI call: validation, ``Pre``, "appears relative to Pre", the verdict (ui.md section 7). Pure over a Backend.

An Expect states a change relative to the state before the call. ``capture_pre`` runs BEFORE the effect and its result goes into
the journal's ``Started`` row; ``verdict`` runs after the effect. If the condition already holds in ``Pre`` the verdict is
``Unverifiable`` / ``ExpectAlreadyTrue``: the sign could be left over from an earlier run.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Optional

from .model import Backend, Clock, Node, ToolError, verification
from .selectors import resolve, validate_selector

KINDS = ("elementAppears", "windowAppears", "valueEquals")
_ALLOWED = {"kind", "scope", "match", "element", "value", "withinMs", "provenance"}


@dataclass
class Expect:
    kind: str
    within_ms: int
    name: Optional[str] = None            # elementAppears
    title: Optional[str] = None           # windowAppears
    element_ref: Optional[object] = None  # None | "target" | resolved record (dict)
    want: Optional[str] = None            # valueEquals: the call's argument value (never stored)
    provenance: Optional[dict] = None

    @property
    def attested(self) -> bool:
        p = self.provenance
        return isinstance(p, dict) and p.get("state") == "approved" and isinstance(p.get("position"), str)


@dataclass
class Bound:
    """An Expect with its scope and element found (before the effect)."""
    ex: Expect
    top: Node
    element: Optional[Node]
    watch: object = None            # a WindowWatch of a windowAppears expect (started before the effect)

    def close(self) -> None:
        w, self.watch = self.watch, None
        if w is not None:
            try:
                w.close()
            except Exception:
                pass


def parse_expect(expect, allowed_kinds, target_ref: Optional[str], args: dict) -> Expect:
    def bad(m):
        raise ToolError("InvalidArgument", f"expect: {m}")
    if not isinstance(expect, dict):
        bad("must be an object")
    extra = set(expect) - _ALLOWED
    if extra:
        bad(f"field {sorted(extra)[0]} is not part of the expect vocabulary")
    kind = expect.get("kind")
    if kind not in allowed_kinds:
        bad(f"kind {kind!r} is not accepted by this tool")
    w = expect.get("withinMs")
    if not isinstance(w, int) or isinstance(w, bool) or w < 1:
        bad("withinMs must be an integer >= 1")
    prov = expect.get("provenance")
    if prov is not None and not isinstance(prov, dict):
        bad("provenance must be an object")
    ex = Expect(kind=kind, within_ms=w, provenance=prov)
    match = expect.get("match")
    if kind == "elementAppears":
        if expect.get("scope") != "targetWindow":
            bad("scope must be targetWindow")
        if not isinstance(match, dict) or not isinstance(match.get("name"), str) or not match["name"] or set(match) != {"name"}:
            bad("match.name is required")
        ex.name = match["name"]
    elif kind == "windowAppears":
        if not isinstance(match, dict) or not isinstance(match.get("title"), str) or not match["title"] or set(match) != {"title"}:
            bad("match.title is required")
        ex.title = match["title"]
    else:
        v = expect.get("value")
        if not isinstance(v, dict) or set(v) != {"arg"} or not isinstance(v["arg"], str):
            bad("value must be {'arg': <argument name>}")
        if not isinstance(args.get(v["arg"]), str):
            bad(f"value.arg {v['arg']!r} is not a string argument of this call")
        ex.want = args[v["arg"]]
        if expect.get("element") is None:
            bad("element is required")
    el = expect.get("element")
    if isinstance(el, str):
        if el != target_ref:
            bad("an element reference the server cannot resolve: pass the resolved record, or the call's own target")
        ex.element_ref = "target"
    elif isinstance(el, dict):
        validate_selector(el, need_path=True)
        ex.element_ref = el
    elif el is not None:
        bad("element must be null, a reference or a resolved record")
    return ex


def bind(ex: Expect, backend: Backend, top: Node, target_node: Optional[Node]) -> Bound:
    el = None
    if ex.element_ref == "target":
        if target_node is None:
            raise ToolError("InvalidArgument", "expect.element names the call's target, which is a screen here")
        el = target_node
    elif isinstance(ex.element_ref, dict):
        el = resolve(backend, ex.element_ref).node
    return Bound(ex, top, el)


def _find(b: Bound, backend: Backend) -> tuple[bool, Optional[dict]]:
    """elementAppears: is an element named ``name`` in scope now? (scope = the window itself and its descendants)"""
    if b.element is not None:
        ok = backend.name_of(b.element) == b.ex.name
        return ok, ({"automationId": b.element.automation_id, "controlType": b.element.control_type} if ok else None)
    n = backend.find_named(b.top, b.ex.name)
    if n is None:
        return False, None
    if n.same(b.top):
        return True, {"self": True, "controlType": n.control_type}
    return True, {"automationId": n.automation_id, "controlType": n.control_type}


def capture_pre(b: Bound, backend: Backend) -> dict:
    k = b.ex.kind
    if k == "elementAppears":
        return {"kind": k, "present": _find(b, backend)[0]}
    if k == "windowAppears":
        starter = getattr(backend, "watch_windows", None)
        if starter is not None and b.watch is None:
            try:
                b.watch = starter(b.top.process_id)         # BEFORE the effect: a window that is gone again is still seen
            except Exception:
                b.watch = None                              # polling alone then (the limit is stated in ui.md 7.2)
        return {"kind": k, "windows": sorted(list(w) for w in backend.windows_of(b.top.process_id))}
    return {"kind": k, "holds": backend.value_of(b.element) == b.ex.want}


def _observe(b: Bound, pre: dict, backend: Backend) -> tuple[bool, Optional[dict]]:
    k = b.ex.kind
    if k == "elementAppears":
        return _find(b, backend)
    if k == "windowAppears":
        if b.watch is not None and b.ex.title in b.watch.titles():     # first: a poll can stall while a modal dialog is open
            return True, {"windowAppeared": True, "viaEvent": True}
        before = {tuple(w) for w in pre["windows"]}
        for rid, title in backend.windows_of(b.top.process_id).items():
            if tuple(rid) not in before and title == b.ex.title:
                return True, {"windowAppeared": True}
        return False, None
    return (backend.value_of(b.element) == b.ex.want), {"element": "value"}


def _already(pre: dict) -> bool:
    return bool(pre.get("present") or pre.get("holds"))


def verdict(b: Bound, pre: dict, backend: Backend, clock: Clock, interval_ms: int = 30) -> dict:
    """Observe the expect after the call. ``Verified`` needs: attested, absent in Pre, present now, within ``withinMs``."""
    try:
        if _already(pre):
            return verification(U_, "the expected state existed before the call", "ExpectAlreadyTrue", kind=b.ex.kind)
        return _verdict(b, pre, backend, clock, interval_ms)
    finally:
        b.close()


def _verdict(b: Bound, pre: dict, backend: Backend, clock: Clock, interval_ms: int) -> dict:
    ex = b.ex
    t0 = clock.now()
    got: Optional[dict] = None
    try:
        while True:
            ok, got = _observe(b, pre, backend)
            if ok:
                break
            if (clock.now() - t0) * 1000 >= ex.within_ms:
                got = None
                break
            clock.sleep(interval_ms / 1000)
    except ToolError:
        raise
    except Exception as e:  # the observer could not look: not a failure of the call
        return verification(U_, f"observation failed: {type(e).__name__}", "ObserverFailed", kind=ex.kind)
    ms = int((clock.now() - t0) * 1000)
    if not ex.attested:
        return verification(U_, "expect has no provenance (not an approved entry)", "NoValidatedExpect",
                            expectState="unattested", kind=ex.kind, observed=got is not None, ms=ms)
    if got is not None:
        return verification("Verified", kind=ex.kind, ms=ms, provenance=ex.provenance, **got)
    return verification("VerificationFailed", kind=ex.kind, waitedMs=ms, provenance=ex.provenance)


U_ = "Unverifiable"
