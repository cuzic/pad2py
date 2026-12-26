"""One reference run against the program: anchors per call, then the effect candidates after each anchor.

Rules (spec ui.md section 12): an anchor is the first later event of the call's verbs on an element that agrees with the
target's selector; calls are taken in program order from the start mark. The effects of an anchor are the events from it
to the next anchor (the last one: `tail_ms`) plus every event whose `causedBy` is the anchor. Decorative elements
(scroll bars and the like) are never candidates.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .events import BOOKKEEPING, Event, ms_between, text_of
from .program import CallSite
from .selectors import anchor_conditions, matches, normalize_exe, resolve, window_process_names

# ControlTypes whose events are noise: a scroll bar's `value_change` "0" looks like a stable candidate.
DECORATIVE = frozenset({"ScrollBar", "Thumb", "Separator", "TitleBar", "ToolTip"})
# Verbs that are inputs or bookkeeping of the focus, never effects.
NOT_EFFECTS = frozenset({"focus", "foreground", "click", "key", "shortcut", "mark"})
DEFAULT_TAIL_MS = 3000


@dataclass(frozen=True)
class AnchorSpec:
    verbs: tuple[str, ...]
    touches: bool = True


def anchor_spec(capability: str) -> AnchorSpec | None | bool:
    """The anchor verbs of a capability; `False` for a wait (no anchor), `True` for a call the tool observes itself
    (no anchor search), `None` for a capability this tool does not know."""
    names = [n.lower() for n in capability.split(".")]
    if any(n.startswith("waitfor") for n in names):
        return False
    if "getwindow" in names or "closewindow" in names:
        return True
    if any(n.startswith("sendkeys") for n in names):
        return AnchorSpec(("key", "value_change"))
    if any(n.startswith("focus") for n in names):
        return AnchorSpec(("focus",))
    if any(n.startswith(("press", "click")) for n in names):
        return AnchorSpec(("click", "invoke"))
    return None


@dataclass
class Cand:
    kind: str                 # elementAppears | windowAppears | valueEquals
    text: str | None
    verb: str
    latency_ms: int
    cause: str                # sameElement | sameProcess | none
    cls: str | None = None    # unreadable | echo | preexisting | intermediate
    sig: tuple = ()


@dataclass
class Row:
    anchor: Event | None = None
    aligned: bool = True      # False: the call has anchor verbs and no matching event was found
    unknown: bool = False     # capability not known to this tool
    waits: bool = False       # no anchor by design
    tool_verified: bool = False   # the tool observes its own effect; no anchor is searched
    cands: list[Cand] = field(default_factory=list)


def _key(e: Event):
    s = e.subject
    return s.get("ref") or (s.get("processId"), s.get("className"), s.get("automationId"), s.get("controlType"))


def _present_texts(events: list[Event], upto: int) -> set[str]:
    """Names and titles on screen just before events[upto], from every event before it (the start mark does not matter)."""
    state: dict = {}
    for e in events[:upto]:
        t = text_of(e.after) if e.verb in ("name_change", "title_change") else None
        if e.verb in ("name_change", "title_change") and e.after is not None and e.after.get("kind") == "Empty":
            t = ""
        if t is None:
            t = e.subject.get("name") if e.verb not in ("name_change", "title_change") else None
        if t is not None:
            state[_key(e)] = t
    return {t for t in state.values() if t}


def _cause(e: Event, anchor: Event) -> str:
    if e.caused_by == anchor.seq and e.cause_confidence in ("sameElement", "sameProcess"):
        return e.cause_confidence
    return "none"


def _candidate(e: Event, anchor: Event, present: set[str], input_value: str | None) -> Cand | None:
    s = e.subject
    if e.verb in NOT_EFFECTS or s.get("controlType") in DECORATIVE:
        return None
    lat = max(0, ms_between(anchor.t, e.t))
    cause = _cause(e, anchor)
    if e.verb in ("name_change", "title_change"):
        text = text_of(e.after)
        if not text or (e.before is not None and e.before == e.after):
            return None
        a = anchor.subject
        if e.verb == "name_change" and text == a.get("name") and s.get("automationId") == a.get("automationId") and s.get("className") == a.get("className"):
            return None   # the anchor element's own caption, unchanged
        c = Cand("elementAppears", text, e.verb, lat, cause)
        if text in present:
            c.cls = "preexisting"
    elif e.verb in ("dialog_open", "window_show") and s.get("controlType") == "Window":
        text = s.get("name")
        if not text:
            return None
        pa, pe = anchor.subject.get("processId"), s.get("processId")
        if pa is not None and pe is not None and pa != pe:
            return None
        c = Cand("windowAppears", text, e.verb, lat, cause)
    elif e.verb == "value_change":
        text = text_of(e.after)
        c = Cand("valueEquals", text, e.verb, lat, cause)
        if text is None:
            c.cls = "unreadable"
        elif input_value is not None and text == input_value:
            c.cls = "echo"
    else:
        return None
    c.sig = (c.kind, c.text)
    return c


def _window_send_exe(site: CallSite, sel: dict) -> str | None:
    """The exe a window-target send must have gone to (ui.md 12): the nearest preceding launch in the same block,
    else the screen window's `ProcessName` when it names exactly one executable, else no exe rule applies."""
    if site.run_app_exe is not None:
        return site.run_app_exe
    names = window_process_names(resolve(sel, site.target)["window"])
    return next(iter(names)) if len(names) == 1 else None


def _app_exe(e: Event) -> str:
    return normalize_exe((e.app or {}).get("exe"))


def analyze_run(calls: list[CallSite], sel: dict, events: list[Event], start: datetime, input_value: str | None,
                tail_ms: int = DEFAULT_TAIL_MS) -> dict[str, Row]:
    events = [e for e in events if e.verb not in BOOKKEEPING]
    after = [e for e in events if e.t >= start]
    rows: dict[str, Row] = {}
    cursor = 0
    prev_touched: str | None = None
    anchors: list[tuple[str, int]] = []   # (position, index into `after`) in call order
    for c in calls:
        row = rows[c.position] = Row()
        if not c.straight:
            continue
        spec = anchor_spec(c.capability)
        if spec is None:
            row.unknown = True
            continue
        if spec is False:
            row.waits = True
            continue
        if spec is True:
            row.tool_verified = True
            continue
        ref = c.target
        if "/" not in ref and "key" in spec.verbs:
            exe = _window_send_exe(c, sel)
            if exe is not None:
                idx = next((i for i in range(cursor, len(after)) if after[i].verb == "key" and _app_exe(after[i]) == exe), None)
                if idx is None:
                    row.aligned = False     # an exe was named and no key went to it: no fallthrough to another rule
                    continue
                row.anchor = after[idx]
                cursor = idx + 1
                anchors.append((c.position, idx))
                continue                    # a window send touches no element: the last touch stands
            ref = prev_touched              # the screen rule: the element the flow touched last
            if ref is None:
                row.aligned = False
                continue
            conds = anchor_conditions(resolve(sel, ref))
            idx = next((i for i in range(cursor, len(after)) if after[i].verb in spec.verbs and matches(conds, after[i].subject)), None)
            if idx is None:
                row.aligned = False
                continue
            row.anchor = after[idx]
            cursor = idx + 1
            anchors.append((c.position, idx))
            continue
        if "/" not in ref and c.implicit:       # screen-strength context: the element the flow touched last
            ref = prev_touched
        if ref is None:
            row.aligned = False
            continue
        if "/" in ref:
            prev_touched = ref              # only an element is a touch; a screen is not
        conds = anchor_conditions(resolve(sel, ref))
        idx = next((i for i in range(cursor, len(after)) if after[i].verb in spec.verbs and matches(conds, after[i].subject)), None)
        if idx is None:
            row.aligned = False
            continue
        row.anchor = after[idx]
        cursor = idx + 1
        anchors.append((c.position, idx))
    tail = timedelta(milliseconds=tail_ms)
    for n, (pos, idx) in enumerate(anchors):
        anchor = after[idx]
        until = after[anchors[n + 1][1]].t if n + 1 < len(anchors) else anchor.t + tail
        present = _present_texts(events, next(i for i, e in enumerate(events) if e is anchor))
        settle = max(until, anchor.t + tail)
        seen: dict[tuple, Cand] = {}
        for e in after:
            if e is anchor or not (anchor.t <= e.t < until or e.caused_by == anchor.seq):
                continue
            cand = _candidate(e, anchor, present, input_value)
            if cand is None:
                continue
            if cand.kind == "elementAppears" and cand.cls is None and any(
                    l.verb in ("name_change", "title_change") and (l.t, l.seq) > (e.t, e.seq) and _key(l) == _key(e)
                    and text_of(l.after) not in (None, cand.text) and (l.t < settle or l.caused_by == anchor.seq) for l in after):
                cand.cls = "intermediate"     # the same element shows something else afterwards: not the last state
            if cand.sig not in seen or cand.latency_ms < seen[cand.sig].latency_ms:
                seen[cand.sig] = cand
        rows[pos].cands = list(seen.values())
    return rows
