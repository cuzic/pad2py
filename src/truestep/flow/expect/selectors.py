"""Resolving `$ui` references against a selectors file and matching recorded elements (ui.md section 2)."""

from __future__ import annotations

import re


class SelectorError(KeyError):
    def __str__(self) -> str:
        return str(self.args[0])


def _unescape(s: str) -> str:
    return re.sub(r"%(2F|25)", lambda m: "/" if m.group(1) == "2F" else "%", s)


def split_ref(ref: str) -> tuple[str, str | None]:
    screen, sep, control = ref.partition("/")
    return _unescape(screen), (_unescape(control) if sep else None)


def normalize_exe(path) -> str:
    """`C:\\Windows\\System32\\notepad.exe` -> `notepad`: the base name, minus a trailing `.exe`, lowercased (ui.md 12).
    Anything that is not a string, or yields no name, normalizes to `""` and never matches a real executable."""
    if not isinstance(path, str):
        return ""
    base = path.replace("/", "\\").rsplit("\\", 1)[-1]
    if base.lower().endswith(".exe"):
        base = base[:-len(".exe")]
    return base.lower()


def window_process_names(window) -> set[str]:
    """Normalized `ProcessName` `eq` values over all steps of a window record. Operators other than `eq` are not used."""
    out = set()
    for step in window or []:
        for op, v in ((step.get("match") or {}).get("ProcessName") or {}).items():
            name = normalize_exe(v) if op == "eq" else ""
            if name:
                out.add(name)
    return out


def resolve(sel: dict, ref: str) -> dict:
    """The resolved record of a reference: `{ref, window}` for a screen, plus `path` and `controlType` for a control."""
    screen, control = split_ref(ref)
    try:
        s = sel["screens"][screen]
    except KeyError:
        raise SelectorError(f"{ref!r}: no screen {screen!r} in the selectors file") from None
    rec: dict = {"ref": ref, "window": s["window"]}
    if control is not None:
        try:
            c = s["controls"][control]
        except KeyError:
            raise SelectorError(f"{ref!r}: no control {control!r} in screen {screen!r}") from None
        rec["path"] = c["path"]
        if c.get("controlType"):
            rec["controlType"] = c["controlType"]
    return rec


_SUBJECT_FIELD = {"Name": "name", "ClassName": "className", "AutomationId": "automationId"}


def anchor_conditions(resolved: dict) -> list[tuple[str, str, str]]:
    """(attribute, operator, text) of the last step of the path (of the window for a screen). ProcessName is left out."""
    steps = resolved.get("path") or resolved["window"]
    if not steps:
        return []
    return [(a, op, v) for a, cond in steps[-1].get("match", {}).items() if a in _SUBJECT_FIELD for op, v in cond.items()]


def _holds(op: str, actual: str, wanted: str) -> bool:
    return {"eq": actual == wanted, "ne": actual != wanted, "contains": wanted in actual,
            "startsWith": actual.startswith(wanted), "endsWith": actual.endswith(wanted)}.get(op, False)


def matches(conditions: list[tuple[str, str, str]], subject: dict) -> bool:
    """At least one of Name / ClassName / AutomationId agrees (a positive operator) and none contradicts. An attribute the
    event does not carry neither agrees nor contradicts."""
    positive = 0
    for attr, op, wanted in conditions:
        actual = subject.get(_SUBJECT_FIELD[attr])
        if actual is None:
            continue
        if not _holds(op, actual, wanted):
            return False
        if op != "ne":
            positive += 1
    return positive > 0
