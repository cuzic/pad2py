"""`truestep-expect derive` and `truestep-expect review`."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Iterable

from . import fileio, privacy, review
from .analysis import DEFAULT_TAIL_MS
from .derive import DeriveError, RunSpec, carry_over, derive, summary_lines


def _derive(a) -> int:
    try:
        program, selectors = fileio.load(a.program), fileio.load(a.selectors)
        runs = [RunSpec.load(Path(p), i) for i, p in enumerate(a.run)]
        doc = derive(program, selectors, runs, a.floor_ms, a.tail_ms, a.allow_same_input)
        report: list[str] = []
        if a.previous:
            report = carry_over(doc, fileio.load(a.previous))
    except (DeriveError, OSError, ValueError) as e:
        print(f"truestep-expect derive: {e}", file=sys.stderr)
        return 2
    sha = fileio.write(a.out, doc)
    print("\n".join(summary_lines(doc)))
    if report:
        print("\ncarry-over from the previous file:")
        print("\n".join("  " + r for r in report))
    print(f"\nwrote {a.out}\nsha256 {sha}")
    return 0


def _review(a) -> int:
    path = Path(a.file)
    try:
        doc = fileio.load(path)
    except (OSError, ValueError) as e:
        print(f"truestep-expect review: {e}", file=sys.stderr)
        return 2
    values = list(a.input_value or [])
    runs: list[RunSpec] = []
    try:
        for i, p in enumerate(a.run or []):
            r = RunSpec.load(Path(p), i)
            runs.append(r)
            if r.input_value:
                values.append(r.input_value)
        names = privacy.os_names()
        names.update({f"name-{i}": n for i, n in enumerate(a.name or [])})
        flagged = {pos: review.position_flags(p, values, names) for pos, p in doc["positions"].items()}
        texts = {}
        if runs:
            if not (a.program and a.selectors):
                raise review.ReviewError("--run needs --program and --selectors")
            texts = review.dropped_texts(fileio.load(a.program), fileio.load(a.selectors), runs, doc, a.tail_ms)
        at = a.at or review.now_utc()
        status = 0
        wanted = [(p, "approved") for p in a.approve] + [(p, "rejected") for p in a.reject]
        if a.approve_all:
            wanted += [(p, "approved") for p, v in doc["positions"].items() if v["approval"]["state"] == "proposed" and p not in a.reject]
        for pos, state in wanted:
            try:
                review.set_approval(doc, pos, state, a.by, at, flagged.get(pos), a.allow_flagged)
            except review.ReviewError as e:
                if not a.approve_all or pos in a.approve:
                    raise
                print(f"skipped {e}", file=sys.stderr)
                status = 1
        for pos, p in doc["positions"].items():
            print("\n".join(review.describe(pos, p, flagged[pos])))
            for t in texts.get(pos, []):
                print(f"    candidate (local log) {t}")
        changed = bool(wanted)
        if changed:
            out = Path(a.out) if a.out else path
            sha = fileio.write(out, doc)
        else:
            out, sha = path, fileio.sha256(path.read_bytes())
        if a.pin:
            review.pin(Path(a.pin), out, sha)
            print(f"\nbinding {a.pin} now pins {out.name}")
        counts = {s: sum(1 for p in doc["positions"].values() if p["approval"]["state"] == s) for s in ("proposed", "approved", "rejected")}
        print(f"\n{counts['approved']} approved, {counts['rejected']} rejected, {counts['proposed']} not reviewed")
        print(f"sha256 {sha}" + ("" if changed else "  (file unchanged)"))
        return status
    except (review.ReviewError, DeriveError, OSError, ValueError) as e:
        print(f"truestep-expect review: {e}", file=sys.stderr)
        return 2


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="truestep-expect", description="Derive and review UI expectations files.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("derive", help="derive a proposed expectations file from reference runs")
    d.add_argument("--program", required=True)
    d.add_argument("--selectors", required=True)
    d.add_argument("--run", action="append", required=True, metavar="RUN.json", help="a reference run (repeat; two or more)")
    d.add_argument("--out", required=True)
    d.add_argument("--previous", help="an earlier expectations file whose approvals carry over")
    d.add_argument("--floor-ms", type=int, default=5000)
    d.add_argument("--tail-ms", type=int, default=DEFAULT_TAIL_MS, help="how long after the last anchor effects are looked for")
    d.add_argument("--allow-same-input", action="store_true")
    d.set_defaults(run_cmd=_derive)
    r = sub.add_parser("review", help="list, approve or reject positions; re-pin the binding")
    r.add_argument("file")
    r.add_argument("--approve", action="append", default=[], metavar="POSITION")
    r.add_argument("--reject", action="append", default=[], metavar="POSITION")
    r.add_argument("--approve-all", action="store_true", help="approve every proposed position that is not flagged")
    r.add_argument("--allow-flagged", action="store_true", help="approve a position whose match text is flagged")
    r.add_argument("--by", help="the reviewer's name, written to the file")
    r.add_argument("--at", help=argparse.SUPPRESS)
    r.add_argument("--out", help="write here instead of changing the file")
    r.add_argument("--pin", metavar="BINDING.json", help="update the binding's ui.expectations hash")
    r.add_argument("--run", action="append", metavar="RUN.json", help="a reference run: its input value feeds the flags, and with --program/--selectors dropped candidates are shown")
    r.add_argument("--program")
    r.add_argument("--selectors")
    r.add_argument("--tail-ms", type=int, default=DEFAULT_TAIL_MS)
    r.add_argument("--input-value", action="append", help="an input value of a reference run (flagged in match texts)")
    r.add_argument("--name", action="append", help="another name to flag in match texts")
    r.set_defaults(run_cmd=_review)
    return ap


def main(argv: Iterable[str] | None = None) -> int:
    a = build_parser().parse_args(list(argv) if argv is not None else None)
    return a.run_cmd(a)


if __name__ == "__main__":
    sys.exit(main())
