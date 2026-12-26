"""The neutral event shape and its reader (see the package docstring)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Verbs of the recorder's own bookkeeping; never anchors or candidates.
BOOKKEEPING = frozenset({"recording_state", "source_health", "app_seen", "values_on", "values_off"})

_TIME = re.compile(r"^(\d{4})-(\d\d)-(\d\d)[T ](\d\d):(\d\d):(\d\d)(?:\.(\d+))?(Z|[+-]\d\d(?::?\d\d)?)?$")


class EventFormatError(ValueError):
    pass


def parse_time(s: str) -> datetime:
    """ISO 8601 with any number of fraction digits (older Pythons accept only 3 or 6)."""
    m = _TIME.match(s.strip())
    if not m:
        raise EventFormatError(f"bad time: {s!r}")
    y, mo, d, h, mi, sec, frac, tz = m.groups()
    us = int((frac or "0")[:6].ljust(6, "0"))
    if tz in (None, "Z"):
        off = timezone.utc
    else:
        sign = -1 if tz[0] == "-" else 1
        digits = tz[1:].replace(":", "")
        off = timezone(sign * timedelta(hours=int(digits[:2]), minutes=int(digits[2:4] or 0)))
    return datetime(int(y), int(mo), int(d), int(h), int(mi), int(sec), us, tzinfo=off)


def ms_between(a: datetime, b: datetime) -> int:
    return round((b - a).total_seconds() * 1000)


@dataclass(frozen=True)
class Event:
    t: datetime
    seq: int
    verb: str
    subject: dict = field(default_factory=dict)
    actor: str | None = None
    caused_by: int | None = None
    cause_confidence: str | None = None
    before: dict | None = None
    after: dict | None = None
    label: str | None = None
    app: dict | None = None       # {pid, exe?, title?}: the process the event was observed on


def text_of(value: dict | None) -> str | None:
    """The text of a `Text` value, else None (empty, masked and unread values have none)."""
    if isinstance(value, dict) and value.get("kind") == "Text" and isinstance(value.get("text"), str):
        return value["text"]
    return None


def from_neutral(obj: dict, where: str = "event") -> Event:
    for k in ("t", "seq", "verb"):
        if k not in obj:
            raise EventFormatError(f"{where}: missing {k!r}")
    subject = obj.get("subject") or {}
    if not isinstance(subject, dict):
        raise EventFormatError(f"{where}: subject must be an object")
    app = obj.get("app")
    if app is not None and not isinstance(app, dict):
        raise EventFormatError(f"{where}: app must be an object")
    return Event(
        t=parse_time(obj["t"]), seq=int(obj["seq"]), verb=str(obj["verb"]), subject=subject, actor=obj.get("actor"),
        caused_by=obj.get("causedBy"), cause_confidence=obj.get("causeConfidence"),
        before=obj.get("before"), after=obj.get("after"), label=obj.get("label"), app=app,
    )


def sort_events(events: list[Event]) -> list[Event]:
    return sorted(events, key=lambda e: (e.t, e.seq))


def read_jsonl(path: Path, mapper) -> list[Event]:
    out: list[Event] = []
    for n, line in enumerate(Path(path).read_text(encoding="utf-8-sig").splitlines(), 1):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as e:
            raise EventFormatError(f"{path}:{n}: not JSON ({e.msg})") from None
        if not isinstance(obj, dict):
            raise EventFormatError(f"{path}:{n}: not an object")
        out.append(mapper(obj, f"{path}:{n}"))
    return sort_events(out)


def read_events(path: Path, fmt: str) -> list[Event]:
    """fmt: "neutral" or "wintrail"."""
    if fmt == "neutral":
        return read_jsonl(path, from_neutral)
    if fmt == "wintrail":
        from .readers import wintrail

        return wintrail.read(path)
    raise EventFormatError(f"unknown event format {fmt!r} (neutral, wintrail)")


FORMAT_NAMES = {"neutral": "truestep-neutral-jsonl", "wintrail": "wintrail-export-jsonl"}
