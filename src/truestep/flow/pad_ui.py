"""UI selectors of a Power Automate Desktop flow (spec/ui.md sections 2 to 4).

Pure functions with no dependency on the converter:

* ``read_repository``: the PAD control repository (the JSON section of the clipboard text) -> a selectors
  file (``spec/schema/selectors.schema.json``) plus, for every screen and control that v0 cannot express, the
  reason. A converter MUST NOT approximate what v0 does not express (ui.md section 2.3).
* ``parse_keys``: the PAD key syntax of a ``SendKeys`` text (ui.md section 5.3), to check a literal text
  statically and to find the keys that move the keyboard focus (ui.md section 4).

The tables below repeat the normative data files ``spec/data/pad-selector-attributes.json``,
``pad-element-tags.json`` and ``pad-keys.json`` (the package cannot read ``spec/`` at run time);
``tests/test_pad_ui.py`` fails when they differ.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

SELECTORS_VERSION = "0.1"

# PAD attribute -> UIA property (spec/data/pad-selector-attributes.json)
ATTRIBUTES = {"Name": "Name", "Id": "AutomationId", "Class": "ClassName", "Process": "ProcessName"}
# attributes a converter drops when PAD marks them ignored; not marked ignored they make the entry unsupported
IGNORED_WHEN_MARKED = ("Enabled", "Visible", "Password", "IsDefault", "Ordinal")
OPERATORS = {"EqualTo": "eq", "NotEqualTo": "ne", "Contains": "contains", "StartsWith": "startsWith", "EndsWith": "endsWith"}
UNSUPPORTED_OPERATORS = ("RegularExpression", "DoesNotContain", "DoesNotStartWith", "DoesNotEndWith")
# PAD element tag -> the ControlType written as a hint (the first of the ControlTypes of pad-element-tags.json)
TAG_CONTROL_TYPE = {"button": "Button", "edit": "Edit", "text": "Text", "window": "Window", "document": "Document"}

# PAD SendKeys names (spec/data/pad-keys.json): lower-case name -> (category, movesFocus)
_SPECIAL = ("enter tab home end esc escape backspace delete del left right up down pageup pagedown space "
            "insert ins capslock numlock scrolllock printscreen pause apps multiply add subtract decimal divide").split()
KEY_NAMES: dict[str, tuple[str, bool]] = {n: ("special", False) for n in _SPECIAL}
KEY_NAMES.update({f"f{i}": ("special", False) for i in range(1, 25)})
KEY_NAMES.update({f"numpad{i}": ("special", False) for i in range(10)})
KEY_NAMES.update({n: ("modifier", False) for n in
                  "control ctrl lcontrol rcontrol shift lshift rshift alt lalt ralt win lwin rwin".split()})
for _n in ("enter", "tab", "f6"):
    KEY_NAMES[_n] = ("special", True)
ALT_KEYS = ("alt", "lalt", "ralt")

_VOLATILE_ID = re.compile(r"\d+")
_VARIABLE = re.compile(r"%[^%]+%")


class UiRefError(Exception):
    """A UI reference that v0 cannot express; ``str(e)`` is the reason for the conversion report."""


# ------------------------------------------------------------------ the repository


def ref_text(path: tuple[str, ...]) -> str:
    """``Screen/Control`` with ``/`` written ``%2F`` and ``%`` written ``%25`` in a name (ui.md section 2.2)."""
    return "/".join(n.replace("%", "%25").replace("/", "%2F") for n in path)


@dataclass
class UiRepository:
    """The control repository of one flow text."""

    symbol: str | None = None
    screens: dict[str, Any] = field(default_factory=dict)            # the selectors file's "screens"
    problems: dict[tuple[str, ...], str] = field(default_factory=dict)   # (screen,) or (screen, control) -> reason
    warnings: list[tuple[str, tuple[str, ...], str]] = field(default_factory=list)   # (code, entry, detail)
    error: str | None = None

    def selectors(self) -> dict[str, Any] | None:
        """The selectors file, or None when no screen could be expressed (the schema needs one)."""
        if not self.screens:
            return None
        src: dict[str, Any] = {"tool": "pad"}
        if self.symbol:
            src["repository"] = self.symbol
        return {"flowirSelectors": SELECTORS_VERSION, "source": src, "screens": self.screens}

    def resolve(self, path: tuple[str, ...]) -> str:
        """The ``$ui`` text of a repository reference, or ``UiRefError`` (reason) when v0 cannot express it."""
        shown = " / ".join(path)
        if self.error:
            raise UiRefError(f"NoSelector: the control repository of the flow text cannot be read ({self.error})")
        if len(path) not in (1, 2):
            raise UiRefError(f"NoSelector: UI element reference '{shown}' is not a screen or a screen's control")
        screen = path[0]
        if (screen,) in self.problems:
            raise UiRefError(self.problems[(screen,)])
        if screen not in self.screens:
            raise UiRefError(f"NoSelector: '{screen}' is not in the control repository of the flow text")
        if len(path) == 2:
            if path in self.problems:
                raise UiRefError(self.problems[path])
            if path[1] not in self.screens[screen].get("controls", {}):
                raise UiRefError(f"NoSelector: '{shown}' is not in the control repository of the flow text")
        return ref_text(path)


def _step(el: dict[str, Any], where: str, window: bool) -> dict[str, Any]:
    """One selector step from a PAD selector element; ``UiRefError`` when v0 cannot express it."""
    match: dict[str, Any] = {}
    for a in el.get("Attributes") or []:
        name, ignored = a.get("Name"), bool(a.get("Ignore"))
        if ignored:
            continue
        if name == "Ordinal" or a.get("IsOrdinal"):
            raise UiRefError(f"UnsupportedAttribute: {where}: Ordinal (not marked ignored); v0 does not select by position")
        if name not in ATTRIBUTES:
            raise UiRefError(f"UnsupportedAttribute: {where}: attribute {name} is not marked ignored and is not in the "
                             "attribute table")
        if name == "Process" and not window:
            raise UiRefError(f"UnsupportedAttribute: {where}: Process outside the window selector")
        op = a.get("Operation")
        if op not in OPERATORS:
            raise UiRefError(f"UnsupportedOperator: {where}: {name} {op}")
        value = a.get("Value")
        if not isinstance(value, str):
            raise UiRefError(f"UnsupportedValue: {where}: {name} has a value that is not text")
        if _VARIABLE.search(value):
            raise UiRefError(f"UnsupportedValue: {where}: a variable inside the value of {name}")
        prop = ATTRIBUTES[name]
        if prop in match:
            raise UiRefError(f"UnsupportedAttribute: {where}: {name} is given twice")
        match[prop] = {OPERATORS[op]: value}
    if not match:
        raise UiRefError(f"NoMatchAttribute: {where}: no attribute is left to match on (element '{el.get('Tag', '')}')")
    step: dict[str, Any] = {}
    ct = TAG_CONTROL_TYPE.get(str(el.get("Tag", "")))
    if ct:
        step["controlType"] = ct
    step["match"] = match
    return step


def _steps(selectors: Any, where: str, window: bool) -> list[dict[str, Any]]:
    if not isinstance(selectors, list) or not selectors:
        raise UiRefError(f"NoMatchAttribute: {where}: the entry has no selector")
    if len(selectors) > 1:
        raise UiRefError(f"MultipleSelectors: {where}: the entry has {len(selectors)} alternative selectors; v0 takes one")
    elements = [e for e in (selectors[0].get("Elements") or []) if not e.get("Ignore")]
    if not elements:
        raise UiRefError(f"NoMatchAttribute: {where}: every element of the selector is ignored")
    return [_step(e, where, window) for e in elements]


def read_repository(text: str) -> UiRepository:
    """``text`` is the part of the clipboard text after the ``# [ControlRepository][PowerAutomateDesktop]`` line."""
    repo = UiRepository()
    try:
        doc = json.loads(text)
        symbols = doc.get("ControlRepositorySymbols") or []
        inner = [(s.get("Name"), json.loads(s["Repository"])) for s in symbols]
    except (ValueError, KeyError, AttributeError, TypeError) as e:
        repo.error = type(e).__name__
        return repo
    names = [n for n, _ in inner if n]
    repo.symbol = "appmask" if "appmask" in names else (names[0] if names else None)
    for sym_name, body in inner:
        if repo.symbol is not None and sym_name != repo.symbol:
            continue
        for scr in body.get("Screens") or []:
            _screen(repo, scr)
    return repo


def _screen(repo: UiRepository, scr: dict[str, Any]) -> None:
    sname = scr.get("Name", "")
    if sname in repo.screens or (sname,) in repo.problems:
        return
    try:
        window = _steps(scr.get("Selectors"), f"screen '{sname}'", window=True)
    except UiRefError as e:
        repo.problems[(sname,)] = str(e)
        return
    controls: dict[str, Any] = {}
    for c in scr.get("Controls") or []:
        cname = c.get("Name", "")
        where = f"'{sname}' / '{cname}'"
        if cname in controls or (sname, cname) in repo.problems:
            continue
        try:
            path = _steps(c.get("Selectors"), where, window=False)
        except UiRefError as e:
            repo.problems[(sname, cname)] = str(e)
            continue
        entry: dict[str, Any] = {}
        if "controlType" in path[-1]:
            entry["controlType"] = path[-1]["controlType"]
        entry["path"] = path
        controls[cname] = entry
        for st in path:
            ident = st["match"].get("AutomationId", {}).get("eq")
            if ident is not None and _VOLATILE_ID.fullmatch(ident):
                repo.warnings.append(("VolatileSelector", (sname, cname),
                                      f"AutomationId {ident} is only digits; it may be derived from a handle and change between runs"))
    screen: dict[str, Any] = {"window": window}
    if controls:
        screen["controls"] = controls
    repo.screens[sname] = screen


def window_title_is_exact(repo: UiRepository, screen: str) -> bool:
    """True when a window step of the screen compares ``Name`` with ``eq`` (ui.md section 2.6, VolatileTitle)."""
    return any("eq" in (st.get("match", {}).get("Name") or {}) for st in repo.screens.get(screen, {}).get("window", []))


# ------------------------------------------------------------------ keys


def parse_keys(text: str) -> tuple[list[str], tuple[str, str] | None]:
    """Parse a PAD key text (ui.md section 5.3).

    Returns ``(keys, error)``: the lower-case names of every ``{Name}`` token (modifiers included, also inside
    parenthesised groups), and ``None`` or ``(code, detail)`` where ``code`` is ``UnknownKeyName`` (a name
    that is not in the table) or ``InvalidKeySyntax`` (an unclosed ``{``, a modifier with no group).
    """
    keys: list[str] = []
    n = len(text)

    def seq(i: int, group: bool) -> tuple[int, tuple[str, str] | None]:
        while i < n:
            c = text[i]
            if group and c == ")":
                return i + 1, None
            if c != "{":
                i += 1
                continue
            if text.startswith("{{}", i) or text.startswith("{}}", i):
                i += 3
                continue
            j = text.find("}", i + 1)
            if j < 0:
                return i, ("InvalidKeySyntax", f"a '{{' at position {i} is not closed")
            name = text[i + 1:j]
            low = name.lower()
            i = j + 1
            info = KEY_NAMES.get(low)
            if info is None:
                if group and len(name) == 1 and name.isalnum():
                    keys.append(low)
                    continue
                return i, ("UnknownKeyName", f"'{{{name}}}' is not a key name")
            keys.append(low)
            if info[0] == "modifier":
                if i >= n or text[i] != "(":
                    return i, ("InvalidKeySyntax", f"the modifier '{{{name}}}' is not followed by a '(' group")
                i, err = seq(i + 1, True)
                if err:
                    return i, err
        if group:
            return i, ("InvalidKeySyntax", "a '(' group is not closed")
        return i, None

    _, err = seq(0, False)
    return keys, err


def moves_focus(keys: list[str]) -> bool:
    """True when pressing any of the keys can move the keyboard focus (ui.md section 4: the ``movesFocus``
    keys and every combination with Alt)."""
    return any(k in ALT_KEYS or KEY_NAMES.get(k, ("", False))[1] for k in keys)
