"""The human step (ui.md section 7.4): list positions, show the chosen Expect with its evidence, approve or reject, re-pin."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path

from . import fileio, privacy
from .derive import DeriveError, RunSpec
from .events import EventFormatError, read_events


class ReviewError(ValueError):
    pass


def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def position_flags(p: dict, input_values: list[str], names: dict[str, str] | None = None) -> list[str]:
    text = privacy.match_text(p.get("expect"))
    return privacy.flags(text, input_values, names) if text else []


def set_approval(doc: dict, pos: str, state: str, by: str, at: str, flagged: list[str] | None = None, allow_flagged: bool = False) -> None:
    if pos not in doc["positions"]:
        raise ReviewError(f"no position {pos!r}")
    if state not in ("approved", "rejected"):
        raise ReviewError(f"bad state {state!r}")
    if not by:
        raise ReviewError("a reviewer name is required (--by)")
    if state == "approved" and flagged and not allow_flagged:
        raise ReviewError(f"{pos}: the match text may hold personal data ({', '.join(flagged)}); reject it, "
                          "or approve with --allow-flagged after checking")
    doc["positions"][pos]["approval"] = {"state": state, "by": by, "at": at}


def describe(pos: str, p: dict, flags: list[str]) -> list[str]:
    """Lines for the terminal. The match text of the chosen Expect only; dropped candidates show kind and class."""
    e = p.get("expect")
    lines = [f"{pos}  {p['capability']}  target {p['target']}  [{p['approval']['state']}]"]
    if e:
        m = e["match"].get("name") or e["match"].get("title")
        lines.append(f"    expect {e['kind']} match {m!r} within {e['withinMs']} ms")
        ev = p.get("evidence", {})
        lines.append(f"    evidence verb {ev.get('verb')} latency {ev.get('latencyMs')} ms over {ev.get('runs')} runs, cause {ev.get('cause')}")
    else:
        lines.append(f"    expect none ({p.get('none', 'manual')})" + (f"  note: {p['note']}" if p.get("note") else ""))
    for d in p.get("dropped", []):
        lines.append(f"    dropped {d['kind']} ({d['class']})")
    if flags:
        lines.append(f"    FLAG may hold personal data: {', '.join(flags)}")
    return lines


def dropped_texts(program: dict, selectors: dict, runs: list[RunSpec], doc: dict, tail_ms: int) -> dict[str, list[str]]:
    """The wording of the dropped candidates, re-read from the local logs for display. Never written to a file."""
    from .analysis import analyze_run
    from .program import collect_calls

    sites = collect_calls(program)
    out: dict[str, list[str]] = {}
    for r in runs:
        try:
            events = read_events(r.events_path, r.fmt)
            rows = analyze_run(sites, selectors, events, r.start_time(events), r.input_value, tail_ms)
        except (OSError, EventFormatError, DeriveError) as e:
            raise ReviewError(f"run {r.id}: {e}") from None
        for pos, row in rows.items():
            chosen = (doc["positions"].get(pos, {}).get("expect") or {}).get("match") or {}
            chosen_text = chosen.get("name") or chosen.get("title")
            for c in row.cands:
                if c.text is not None and c.text != chosen_text:
                    out.setdefault(pos, []).append(f"{r.id}: {c.kind} {c.text!r}")
    return out


def pin(binding_path: Path, expectations_path: Path, sha: str) -> None:
    """Point the binding's `ui.expectations` at the file and its new hash."""
    b = fileio.load(binding_path)
    ui = b.setdefault("ui", {})
    old = ui.get("expectations") or {}
    rel = old.get("path") or Path(os.path.relpath(Path(expectations_path).resolve(), Path(binding_path).resolve().parent)).as_posix()
    ui["expectations"] = {"path": rel, "sha256": sha}
    Path(binding_path).write_bytes(fileio.dumps(b))
