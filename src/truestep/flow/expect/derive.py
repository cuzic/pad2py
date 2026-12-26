"""Derivation: reference runs -> an expectations file whose positions are all `proposed` (ui.md sections 7, 10, 12)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import TOOL, privacy
from .privacy import has_digit
from .analysis import DEFAULT_TAIL_MS, Cand, Row, analyze_run
from .events import FORMAT_NAMES, Event, EventFormatError, parse_time, read_events
from .fileio import canon, sha256
from .program import CallSite, collect_calls
from .selectors import SelectorError, resolve

KIND_RANK = {"elementAppears": 0, "windowAppears": 1, "valueEquals": 2}
CAUSE_RANK = {"sameElement": 0, "sameProcess": 1, "none": 2}
# A label that carries a number, a time, an id or a placeholder the recorder wrote in is not stable text.
VOLATILE_TEXT = re.compile(r"\d{2,}|\d+:\d+|[0-9a-f]{8}-[0-9a-f]{4}|\[email\]|\[[a-z ]+\]", re.I)
NO_ANCHOR_NOTE = "no anchor event (read-only or invisible to the recorder)"


class DeriveError(ValueError):
    pass


@dataclass
class RunSpec:
    """One reference run: `run.json` next to its event log."""
    id: str
    events_path: Path
    fmt: str
    start: datetime | None
    start_label: str | None
    input_id: str
    input_value: str | None
    values_window: bool

    @staticmethod
    def load(path: Path, index: int) -> "RunSpec":
        meta = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        if "events" not in meta:
            raise DeriveError(f"{path}: no 'events' (the path of the event log, relative to this file)")
        inp = meta.get("input") or {}
        if not inp.get("id"):
            raise DeriveError(f"{path}: no input.id (an identifier of the run's input)")
        return RunSpec(
            id=meta.get("id") or f"r{index + 1}",
            events_path=(Path(path).parent / meta["events"]),
            fmt=meta.get("format", "wintrail"),
            start=parse_time(meta["startMark"]) if meta.get("startMark") else None,
            start_label=meta.get("startMarkLabel"),
            input_id=str(inp["id"]), input_value=inp.get("value"),
            values_window=bool(meta.get("valuesWindow", False)),
        )

    def start_time(self, events: list[Event]) -> datetime:
        if self.start is not None:
            return self.start
        if self.start_label:
            for e in events:
                if e.verb == "mark" and e.label == self.start_label:
                    return e.t
            raise DeriveError(f"run {self.id}: no mark labelled {self.start_label!r} in the event log")
        raise DeriveError(f"run {self.id}: no start mark (startMark or startMarkLabel); "
                          "without it the start-up focus of the application is taken for the flow's first call")


@dataclass
class Group:
    sig: tuple
    kind: str
    text: str | None
    per_run: dict[int, Cand] = field(default_factory=dict)
    cls: str = "stable"


def _classify(groups: list[Group], n_runs: int) -> None:
    kinds_seen: dict[str, set] = {}
    for g in groups:
        kinds_seen.setdefault(g.kind, set()).add(g.sig)
    for g in groups:
        cands = list(g.per_run.values())
        if any(c.cls == "echo" for c in cands):
            g.cls = "echo"
        elif any(c.cls == "unreadable" for c in cands):
            g.cls = "unreadable"
        elif any(c.cls in ("preexisting", "intermediate") for c in cands):
            g.cls = "unconfirmed"          # there before the call, or not the last state, in some run
        elif len(g.per_run) < n_runs:
            g.cls = "volatile" if len(kinds_seen[g.kind]) > 1 else "unconfirmed"
        elif g.text and VOLATILE_TEXT.search(g.text):
            g.cls = "volatile"
        elif g.kind == "valueEquals":
            g.cls = "unconfirmed"          # a constant value cannot be tied to an argument of the call
        else:
            g.cls = "stable"


def _group(rows: list[Row]) -> list[Group]:
    groups: dict[tuple, Group] = {}
    for i, row in enumerate(rows):
        for c in row.cands:
            sig = (c.kind, c.text) if c.cls != "unreadable" else (c.kind, None)
            groups.setdefault(sig, Group(sig, c.kind, sig[1])).per_run[i] = c
    return list(groups.values())


def _choose(stable: list[Group]) -> Group:
    def rank(g: Group):
        cs = g.per_run.values()
        return (max(CAUSE_RANK[c.cause] for c in cs), KIND_RANK[g.kind], max(c.latency_ms for c in cs), g.text or "")
    return min(stable, key=rank)


def _position(site: CallSite, sel: dict, rows: list[Row], floor_ms: int) -> dict:
    p: dict = {"capability": site.capability, "target": site.target, "targetSelector": resolve(sel, site.target),
               "expect": None, "origin": "derived"}
    if not site.straight or any(r.unknown for r in rows):
        p["none"] = "NotDerivable"
    elif all(r.tool_verified for r in rows):
        p["none"] = "VerifiedByTool"        # the tool observes its own effect; approval still applies (ui.md 7)
    elif any(not r.aligned for r in rows):
        p["none"] = "AlignmentFailed"
    elif all(r.waits for r in rows):
        p["none"], p["note"] = "NoEffectObserved", NO_ANCHOR_NOTE
    else:
        groups = _group(rows)
        _classify(groups, len(rows))
        dropped = sorted({(g.kind, g.cls) for g in groups if g.cls != "stable"})
        if dropped:
            p["dropped"] = [{"kind": k, "class": c} for k, c in dropped]
        stable = [g for g in groups if g.cls == "stable"]
        if stable:
            g = _choose(stable)
            lat = [g.per_run[i].latency_ms for i in sorted(g.per_run)]
            within = max(lat) + floor_ms
            if g.kind == "elementAppears":
                p["expect"] = {"kind": g.kind, "scope": "targetWindow", "match": {"name": g.text}, "element": None, "withinMs": within}
            else:
                p["expect"] = {"kind": g.kind, "match": {"title": g.text}, "withinMs": within}
            first = g.per_run[min(g.per_run)]
            p["evidence"] = {"verb": first.verb, "latencyMs": lat,
                             "cause": max((c.cause for c in g.per_run.values()), key=CAUSE_RANK.__getitem__),
                             "runs": len(lat), "proxy": True}
        else:
            classes = {g.cls for g in groups}
            p["none"] = "EchoOnly" if classes == {"echo"} else "NoStableCandidate" if groups else "NoEffectObserved"
    p["approval"] = {"state": "proposed"}
    return p


def derive(program: dict, selectors: dict, runs: list[RunSpec], floor_ms: int = 5000, tail_ms: int = DEFAULT_TAIL_MS,
           allow_same_input: bool = False) -> dict:
    if len(runs) < 2:
        raise DeriveError("at least two reference runs are needed")
    if len({r.input_id for r in runs}) < 2 and not allow_same_input:
        raise DeriveError("at least one run needs a different input (input.id); use --allow-same-input to override")
    try:
        return _derive(program, selectors, runs, floor_ms, tail_ms)
    except SelectorError as e:
        raise DeriveError(str(e)) from None


def _derive(program: dict, selectors: dict, runs: list[RunSpec], floor_ms: int, tail_ms: int) -> dict:
    sites = collect_calls(program)
    per_run_rows: list[dict[str, Row]] = []
    info = []
    for r in runs:
        try:
            events = read_events(r.events_path, r.fmt)
        except OSError as e:
            raise DeriveError(f"run {r.id}: cannot read the event log ({e.strerror})") from None
        except EventFormatError as e:
            raise DeriveError(f"run {r.id}: {e}") from None
        start = r.start_time(events)
        per_run_rows.append(analyze_run(sites, selectors, events, start, r.input_value, tail_ms))
        info.append({"id": r.id, "input": r.input_id, "valuesWindow": r.values_window,
                     "events": {"format": FORMAT_NAMES[r.fmt], "sha256": sha256(r.events_path.read_bytes())}})
    positions = {s.position: _position(s, selectors, [rows[s.position] for rows in per_run_rows], floor_ms) for s in sites}
    return {"flowirUiExpectations": "0.1", "program": {"name": program["name"]},
            "derivation": {"tool": TOOL, "floorMs": floor_ms, "runs": info}, "positions": positions}


def _core(p: dict) -> str:
    x = json.loads(json.dumps(p.get("expect")))
    if x:
        x.pop("withinMs", None)
    return canon([p["capability"], p["target"], p["targetSelector"], x])


def carry_over(new: dict, old: dict) -> list[str]:
    """Copy the approval of `old` to every position of `new` whose capability, target, targetSelector and expect without
    `withinMs` are equal (ui.md section 7.4). Only `approved` positions carry. Returns report lines for a person."""
    report: list[str] = []
    old_pos = old.get("positions", {})
    for pos, p in new["positions"].items():
        o = old_pos.get(pos)
        if o is None or o.get("approval", {}).get("state") != "approved":
            continue
        if _core(o) != _core(p):
            report.append(f"{pos}: not carried over (call, target or expectation changed); review")
            continue
        ow, nw = (o.get("expect") or {}).get("withinMs"), (p.get("expect") or {}).get("withinMs")
        if ow is not None and nw is not None and nw < ow:
            report.append(f"{pos}: not carried over (window narrowed {ow} -> {nw} ms); review")
            continue
        p["approval"] = dict(o["approval"])
        report.append(f"{pos}: approval carried over" + (f" (window {ow} -> {nw} ms)" if ow != nw else ""))
    for pos in old_pos:
        if pos not in new["positions"] and old_pos[pos].get("approval", {}).get("state") == "approved":
            report.append(f"{pos}: approved before, no longer in the program")
    return report


def summary_lines(doc: dict) -> list[str]:
    out = []
    for pos, p in doc["positions"].items():
        e = p["expect"]
        what = f"{e['kind']} within {e['withinMs']} ms" if e else f"none: {p['none']}"
        mark = "  [FLAG digits: may be a counter; review will refuse --approve-all]" if has_digit(privacy.match_text(e) or "") else ""
        out.append(f"{pos:10} {p['capability'].rsplit('.', 1)[-1]:24} {p['approval']['state']:9} {what}{mark}")
    return out
