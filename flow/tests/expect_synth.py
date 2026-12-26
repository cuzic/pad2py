"""Synthetic recordings of two reference runs per application, in the truestep-record export shape (event schema 0.2).

Gauntlet (a small form app): focus the name field, type a text, wait for the save button, press it; the status label then
shows a saved message. Notepad: click the document, type; the title gets a leading `*`.
Every effect is knobbed so a test can make the label slow, volatile, already present, and so on.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

T0 = datetime(2026, 11, 25, 15, 18, 25, 563000, tzinfo=timezone(timedelta(0)))
PID = 4120


def iso(dt: datetime) -> str:
    return dt.isoformat(timespec="milliseconds")


class Rec:
    def __init__(self, start: datetime = T0):
        self.start, self.events, self.n = start, [], 0

    def add(self, dt_ms: int, verb: str, subject: dict | None = None, **kw) -> int:
        self.n += 1
        ev = {"schemaVersion": "0.2", "seq": self.n, "t": iso(self.start + timedelta(milliseconds=dt_ms)), "session": "rec-20261125-151818-0549",
              "source": ["Uia"], "app": {"pid": PID, "exe": "App.exe"}, "verb": verb}
        if subject is not None:
            ev["subject"] = subject
        ev.update({k: v for k, v in kw.items() if v is not None})
        self.events.append(ev)
        return self.n

    def write(self, path: Path) -> None:
        # export order: by seq, which is write order and may differ from time order
        path.write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in self.events) + "\n", encoding="utf-8")


def text(s: str) -> dict:
    return {"kind": "Text", "text": s}


EDIT = {"kind": "Element", "ref": "e1", "name": "Name", "controlType": "Edit", "automationId": "txtName", "className": "WindowsForms10.EDIT.app.0.141b42a_r8_ad1"}
BUTTON = {"kind": "Element", "ref": "e2", "name": "保存", "controlType": "Button", "automationId": "btnSave", "className": "WindowsForms10.BUTTON.app.0.141b42a_r8_ad1"}
LABEL = {"kind": "Element", "ref": "e3", "controlType": "Text", "automationId": "lblStatus", "className": "WindowsForms10.STATIC.app.0.141b42a_r8_ad1"}
SCROLL = {"kind": "Element", "ref": "e4", "name": "Vertical", "controlType": "ScrollBar", "automationId": "NonClientVerticalScrollBar"}
WINDOW = {"kind": "Window", "ref": "w1", "name": "Gauntlet", "className": "WindowsForms10.Window.8.app.0.141b42a_r8_ad1"}


def gauntlet_run(value: str, label: str | list[str] | None = "保存しました", latency: int = 20, label_cause: bool = True,
                 before_label: str | None = "Ready", label_has_before: bool = True, scrollbar: bool = True, click: bool = True, dialog: str | None = None,
                 start: datetime = T0) -> Rec:
    """`label`: the text the status label shows after the press (a list: an intermediate text first)."""
    r = Rec(start)
    r.add(-2000, "foreground", WINDOW)
    r.add(-1900, "focus", EDIT)                                       # start-up focus, before the start mark
    if before_label is not None:
        r.add(-1800, "name_change", {**LABEL, "name": before_label}, after=text(before_label))
    r.add(300, "focus", EDIT, actor="app")                              # main.0
    if scrollbar:
        r.add(310, "value_change", SCROLL, after=text("0"))
    key = r.add(800, "key", EDIT, actor="user", payload={"kind": "Input"})   # main.1
    r.add(830, "value_change", EDIT, actor="user", causedBy=key, causeConfidence="sameElement", before="Empty", after=text(value))
    if click:
        c = r.add(3000, "click", BUTTON, actor="user", payload={"kind": "Input"})   # main.3
        r.add(3005, "invoke", BUTTON, causedBy=c, causeConfidence="sameElement")
        if scrollbar:
            r.add(3015, "value_change", SCROLL, causedBy=c, causeConfidence="sameProcess", after=text("0"))
        if dialog:
            r.add(3040, "dialog_open", {"kind": "Dialog", "ref": "d1", "name": dialog}, causedBy=c, causeConfidence="sameProcess",
                  payload={"kind": "Dialog", "title": dialog})
        labels = [label] if isinstance(label, str) else list(label or [])
        for i, t in enumerate(labels):
            lat = latency if i == len(labels) - 1 else latency // 2
            kw = {"causedBy": c, "causeConfidence": "sameProcess"} if label_cause else {}
            r.add(3000 + lat, "name_change", {**LABEL, "name": t}, after=text(t), before=text(before_label) if before_label and label_has_before else None, **kw)
    return r


NOTE_WIN = {"kind": "Window", "ref": "w1", "name": "Untitled - Notepad", "className": "Notepad"}
NOTE_DOC = {"kind": "Element", "ref": "e1", "name": "Text Editor", "controlType": "Document", "className": "Edit"}


def notepad_run(value: str, latency: int = 27, start: datetime = T0) -> Rec:
    r = Rec(start)
    r.add(-1500, "foreground", NOTE_WIN)
    r.add(-1400, "focus", NOTE_DOC)
    c = r.add(500, "click", NOTE_DOC, actor="user", payload={"kind": "Input"})      # main.1
    k = r.add(1200, "key", NOTE_DOC, actor="user", payload={"kind": "Input"})       # main.2 (screen context: the document)
    r.add(1200 + latency, "title_change", {**NOTE_WIN, "name": "*Untitled - Notepad"}, causedBy=k, causeConfidence="sameProcess",
          before=text("Untitled - Notepad"), after=text("*Untitled - Notepad"))
    r.add(1230, "value_change", NOTE_DOC, causedBy=k, causeConfidence="sameElement", after=text(value + "\r\n"))
    return r


def meta(path: Path, run_id: str, input_id: str, value: str, events: str, start: datetime | None = T0, **extra) -> Path:
    d = {"id": run_id, "events": events, "format": "record", "input": {"id": input_id, "value": value}, **extra}
    if start is not None:
        d["startMark"] = iso(start)
    path.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    return path
