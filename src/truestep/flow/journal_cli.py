"""Read-only command line view of a call journal: `truestep-journal list` and `truestep-journal show`.

The journal is the durable record of calls that carry a `callId` (see the servers' README). This tool only reads: it
never writes a row, never takes a lock for longer than a probe and never deletes a file. Standard library only, so it
runs wherever Python does.

Commands that change a journal (`resolve`, `release`, `gc`, `quarantine`, `rotate-key`, `gc-keys`) are not implemented
yet. They are listed in the usage so nobody mistakes the tool for a complete one; running one exits with status 2.
TODO: implement them on top of `scan` below, writing rows under the directory lock like the servers do.

Journal directory: `<state>/truestep/journal/<server>/` with `<state>` = `$XDG_STATE_HOME` or `~/.local/state`.
Segment line: `<JSON> TAB <CRC-32 of the JSON bytes as 8 hex digits> LF`.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

# Rows that decide the state of a key; `Pending` is a note, `Segment` and `Adopted` are bookkeeping.
STATE_TYPES = {"Claimed", "Started", "Finished", "Unknown", "Reconciling", "NotSent", "Resolved", "Abandoned", "Expired"}
IN_FLIGHT = {"Claimed", "NotSent", "Started", "Reconciling"}
MUTATING = ("resolve", "release", "gc", "quarantine", "rotate-key", "gc-keys")


def decode_line(line: bytes) -> dict | None:
    """The row of one line (without its LF), or None when the CRC or the JSON is wrong."""
    tab = line.rfind(b"\t")
    if tab < 0 or len(line) - tab - 1 != 8:
        return None
    if format(zlib.crc32(line[:tab]) & 0xFFFFFFFF, "08x").encode() != line[tab + 1 :]:
        return None
    try:
        row = json.loads(line[:tab].decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    return row if isinstance(row, dict) and "t" in row else None


def encode_row(row: dict) -> bytes:
    """The line a journal writes for `row` (used by tests; the format is shared with the servers)."""
    body = json.dumps(row, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    return body + b"\t" + format(zlib.crc32(body) & 0xFFFFFFFF, "08x").encode() + b"\n"


@dataclass
class Segment:
    name: str
    header: dict | None = None
    rows: list = field(default_factory=list)  # rows that count
    adopted_from: set = field(default_factory=set)
    bad_lines: int = 0


def read_segment(path: Path) -> Segment:
    seg = Segment(path.name)
    pending: dict[str, list] = {}
    data = path.read_bytes()
    # An unterminated last chunk may still be being written: it is not a line yet.
    for raw in data.split(b"\n")[:-1]:
        row = decode_line(raw)
        if row is None:
            seg.bad_lines += 1
            continue
        t = row["t"]
        if t == "Segment":
            seg.header = row
        elif t == "Adopted":
            src = row.get("from")
            seg.adopted_from.add(src)
            seg.rows.extend(pending.pop(src, []))
        elif row.get("adoptedFrom") is not None and row["adoptedFrom"] not in seg.adopted_from:
            pending.setdefault(row["adoptedFrom"], []).append(row)
        else:
            seg.rows.append(row)
    return seg


@dataclass
class Entry:
    key: tuple
    row: dict
    segment: str
    history: list  # every counted row of the key, by rev


def scan(directory: Path) -> tuple[dict, dict]:
    """(entries by (tool, callId), segments by name). A segment that another segment adopted is ignored."""
    segments = {p.name: read_segment(p) for p in sorted(directory.glob("seg-*.jsonl"))}
    adopted = set().union(*(s.adopted_from for s in segments.values())) if segments else set()
    entries: dict = {}
    for name, seg in segments.items():
        if name in adopted:
            continue
        for row in seg.rows:
            if row["t"] not in STATE_TYPES:
                continue
            key = (row.get("tool"), row.get("callId"))
            e = entries.get(key)
            if e is None:
                entries[key] = Entry(key, row, name, [row])
            else:
                e.history.append(row)
                if row.get("rev", 0) > e.row.get("rev", 0):
                    e.row, e.segment = row, name
    for e in entries.values():
        e.history.sort(key=lambda r: r.get("rev", 0))
    return entries, segments


def _probe_lock(fd: int) -> None:
    """Take a non-blocking shared lock and drop it at once; OSError when someone holds it."""
    if os.name == "nt":
        import msvcrt

        # shortcut: msvcrt byte-range lock; the F# journal server locks with libc flock (POSIX only), so on Windows this never sees a live owner, when the server gets a Windows lock
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        fcntl.flock(fd, fcntl.LOCK_UN)


def owner_status(directory: Path, segment: str) -> str:
    """`alive` when something holds the segment's lock, else `dead`. A shared probe, released at once."""
    try:
        fd = os.open(directory / segment, os.O_RDONLY | getattr(os, "O_CLOEXEC", 0))
    except OSError:
        return "gone"
    try:
        try:
            _probe_lock(fd)
        except OSError:
            return "alive"
        return "dead"
    finally:
        os.close(fd)


def state_of(entry: Entry) -> str:
    return entry.row["t"]


def journal_dir(args: argparse.Namespace) -> Path:
    if args.dir:
        return Path(args.dir)
    base = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    return Path(base) / "truestep" / "journal" / (args.server or "fs")


def cmd_list(args: argparse.Namespace) -> int:
    directory = journal_dir(args)
    entries, segments = scan(directory)
    out = []
    for (tool, call_id), e in sorted(entries.items(), key=lambda kv: (kv[0][0] or "", kv[0][1] or "")):
        state = state_of(e)
        if args.tool and tool != args.tool:
            continue
        if args.state == "unknown" and state != "Unknown":
            continue
        if args.state == "inflight" and state not in IN_FLIGHT:
            continue
        item = {"tool": tool, "callId": call_id, "state": state, "cause": e.row.get("cause"), "startedAt": e.row.get("startedAt"), "segment": e.segment}
        if state in IN_FLIGHT:
            header = segments[e.segment].header or {}
            item["owner"] = owner_status(directory, e.segment)
            item["ownerPid"] = header.get("pid") if item["owner"] == "alive" else None
        out.append(item)
    if args.json:
        print(json.dumps(out, indent=2))
    else:
        for i in out:
            owner = f"  owner={i['owner']}" + (f" pid={i['ownerPid']}" if i.get("ownerPid") else "") if "owner" in i else ""
            cause = f"  cause={i['cause']}" if i["cause"] else ""
            print(f"{i['tool']}  {i['callId']}  {i['state']}{cause}  started={i['startedAt']}{owner}")
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    directory = journal_dir(args)
    entries, segments = scan(directory)
    found = [e for (tool, call_id), e in entries.items() if call_id == args.callId and (not args.tool or tool == args.tool)]
    if not found:
        print(f"no call '{args.callId}' in {directory}", file=sys.stderr)
        return 1
    result = []
    for e in found:
        info = {"tool": e.key[0], "callId": e.key[1], "state": state_of(e), "rows": e.history, "segment": e.segment}
        if state_of(e) in IN_FLIGHT:
            header = segments[e.segment].header or {}
            info["owner"] = {"status": owner_status(directory, e.segment), "pid": header.get("pid"), "host": header.get("host"), "bootId": header.get("bootId")}
        notes = [r for s in segments.values() for r in s.rows if r["t"] == "Pending" and (r.get("tool"), r.get("callId")) == e.key]
        if notes:
            info["pendingNotes"] = notes
        result.append(info)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="truestep-journal", description="Look at a flow call journal (read-only for now).")
    p.add_argument("--dir", help="journal directory (default: the state directory of --server)")
    p.add_argument("--server", help="server name, e.g. fs or zip (default fs)")
    sub = p.add_subparsers(dest="command", required=True)
    ls = sub.add_parser("list", help="list the calls in the journal")
    ls.add_argument("--state", choices=["unknown", "inflight", "all"], default="all")
    ls.add_argument("--tool")
    ls.add_argument("--json", action="store_true")
    ls.set_defaults(run=cmd_list)
    sh = sub.add_parser("show", help="show every row of a call")
    sh.add_argument("callId")
    sh.add_argument("--tool")
    sh.set_defaults(run=cmd_show)
    for name in MUTATING:
        todo = sub.add_parser(name, help="not implemented yet")
        todo.add_argument("rest", nargs="*")
        todo.set_defaults(run=lambda a, n=name: _not_implemented(n))
    return p


def _not_implemented(name: str) -> int:
    print(f"truestep-journal {name}: not implemented yet (this tool only lists and shows)", file=sys.stderr)
    return 2


def main(argv: Iterable[str] | None = None) -> int:
    args = build_parser().parse_args(list(argv) if argv is not None else None)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
