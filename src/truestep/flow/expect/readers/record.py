"""Reader for the truestep-record export (`truestep-record export`, JSONL, event schema 0.2). Read only.

Mapping: `app.pid` -> `subject.processId` and `app` (`pid`, `exe`, `title`) as is;
`subject.{name, automationId, className, controlType, ref}` as is, with `controlType` `Window` for window and dialog
subjects that carry none and the dialog title as the name when the subject has no name; `mark` events keep
`payload.label`. Everything else the derivation does not use is dropped.
"""

from __future__ import annotations

from pathlib import Path

from ..events import Event, EventFormatError, parse_time, read_jsonl

_WINDOW_KINDS = {"Window", "Dialog"}


def _value(v):
    """ValueRepr -> {"kind", "text"?}. `NotRead` / `Empty` are bare strings in the export."""
    if isinstance(v, str):
        return {"kind": v}
    if isinstance(v, dict) and "kind" in v:
        out = {"kind": v["kind"]}
        if v["kind"] == "Text" and isinstance(v.get("text"), str):
            out["text"] = v["text"]
        return out
    return None


def map_event(obj: dict, where: str = "event") -> Event:
    for k in ("t", "seq", "verb"):
        if k not in obj:
            raise EventFormatError(f"{where}: missing {k!r}")
    s = obj.get("subject") or {}
    payload = obj.get("payload") or {}
    subject = {k: s[k] for k in ("name", "automationId", "className", "controlType", "ref") if s.get(k) is not None}
    if "controlType" not in subject and s.get("kind") in _WINDOW_KINDS:
        subject["controlType"] = "Window"
    if "name" not in subject and isinstance(payload.get("title"), str):
        subject["name"] = payload["title"]
    app = obj.get("app") or {}
    if app.get("pid") is not None:
        subject["processId"] = app["pid"]
    event_app = {k: app[k] for k in ("pid", "exe", "title") if app.get(k) is not None} or None
    return Event(
        t=parse_time(obj["t"]), seq=int(obj["seq"]), verb=str(obj["verb"]), subject=subject, actor=obj.get("actor"),
        caused_by=obj.get("causedBy"), cause_confidence=obj.get("causeConfidence"),
        before=_value(obj.get("before")), after=_value(obj.get("after")),
        label=payload.get("label") if obj["verb"] == "mark" else None, app=event_app,
    )


def read(path: Path) -> list[Event]:
    return read_jsonl(path, map_event)
