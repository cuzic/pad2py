"""Call positions and callIds (spec/program.md section 7).

    callId   = runId "/" position
    position = flow-name *step ; step = "." index [selector]
    selector = "[" n "]" | ".t" | ".e" | ".b" | ".c" k | ".f" | ".o" | ".r" | ":" flow-name | "#" k (fan-out)
"""
from __future__ import annotations

import hashlib
import os
import re
import time

MAX_CALL_ID = 200
_ULID = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_SAFE = re.compile(r"[A-Za-z0-9_-]")
POSITION_RE = re.compile(
    r"^(?:[A-Za-z0-9_-]|%[0-9A-F]{2})+"                       # flow name
    r"(?:\.[0-9]+(?:\[[0-9]+\]|\.t|\.e|\.b|\.c[0-9]+|\.f|\.o|\.r|:(?:[A-Za-z0-9_-]|%[0-9A-F]{2})+)?)*"
    r"(?:#[0-9]+)?$")


def new_run_id():
    """`r-` + a 26 character ULID (48 bit time, 80 bit randomness)."""
    t = int(time.time() * 1000)
    r = int.from_bytes(os.urandom(10), "big")
    n = (t << 80) | r
    return "r-" + "".join(_ULID[(n >> (5 * i)) & 31] for i in range(25, -1, -1))


def encode_flow_name(name):
    """Every UTF-8 byte outside [A-Za-z0-9_-] is written %XX (uppercase hex)."""
    return "".join(chr(b) if _SAFE.fullmatch(chr(b)) and b < 128 else "%%%02X" % b for b in name.encode("utf-8"))


def entry(flow):
    return encode_flow_name(flow)


def stmt(base, i):
    return f"{base}.{i}"


def iteration(pos, n):
    return f"{pos}[{n}]"


def branch(pos, which):          # "t" | "e" | "b" | "f" | "o" | "r"
    return f"{pos}.{which}"


def catch_arm(pos, k):
    return f"{pos}.c{k}"


def callee(pos, flow):
    return f"{pos}:{encode_flow_name(flow)}"


def fan_out(pos, k):
    return f"{pos}#{k}"


def call_id(run_id, pos):
    """runId/position; a callId longer than 200 characters uses `~` + 32 hex digits of SHA-256(position)."""
    cid = f"{run_id}/{pos}"
    if len(cid) > MAX_CALL_ID:
        cid = f"{run_id}/~" + hashlib.sha256(pos.encode("ascii")).hexdigest()[:32]
    return cid
