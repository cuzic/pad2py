"""PAD key notation (ui.md section 5.3): parse the whole text, translate it to the sender's form.

The table is ``spec/data/pad-keys.json``. ``parse`` is pure and is called BEFORE anything is journaled or sent: a bad text
is ``InvalidArgument`` (``BeforeEffect``).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Union

from .data import load_table
from .model import ToolError


@dataclass(frozen=True)
class Char:
    ch: str


@dataclass(frozen=True)
class Key:
    name: str          # canonical (first) name in the table, lower case
    vk: int
    moves_focus: bool = False


@dataclass(frozen=True)
class Group:
    modifier: str      # canonical modifier name
    vk: int
    body: tuple


Token = Union[Char, Key, Group]


@dataclass(frozen=True)
class KeyTable:
    keys: dict         # lower-case name -> (canonical, vk, category, movesFocus)

    @staticmethod
    def load() -> "KeyTable":
        d: dict = {}
        for e in load_table("pad-keys.json")["keys"]:
            for n in e["names"]:
                d[n.lower()] = (e["names"][0].lower(), int(e["vk"], 16), e["category"], bool(e.get("movesFocus")))
        return KeyTable(d)


_TABLE: list = []


def table() -> KeyTable:
    if not _TABLE:
        _TABLE.append(KeyTable.load())
    return _TABLE[0]


def _bad(msg: str) -> ToolError:
    return ToolError("InvalidArgument", msg)


def parse(text: str, tbl: KeyTable | None = None) -> list[Token]:
    tbl = tbl or table()
    toks, i = _parse(text, 0, tbl, in_group=False)
    return toks


def _parse(t: str, i: int, tbl: KeyTable, in_group: bool):
    out: list[Token] = []
    n = len(t)
    while i < n:
        c = t[i]
        if in_group and c == ")":
            return out, i + 1
        if c != "{":
            out.append(Char(c)); i += 1; continue
        if t.startswith("{{}", i):
            out.append(Char("{")); i += 3; continue
        if t.startswith("{}}", i):
            out.append(Char("}")); i += 3; continue
        j = t.find("}", i + 1)
        if j < 0:
            raise _bad("a '{' is not closed")
        name = t[i + 1:j]
        if not name or any(x in name for x in "{}"):
            raise _bad(f"malformed key token at position {i}")
        ent = tbl.keys.get(name.lower())
        if ent is None and len(name) == 1 and name.isalnum() and in_group:
            out.append(Char(name)); i = j + 1; continue         # {A} inside a group: that character as a key press
        if ent is None:
            raise _bad(f"key name {{{name}}} is not in the key table")
        canon, vk, cat, moves = ent
        i = j + 1
        if cat == "modifier":
            if i >= n or t[i] != "(":
                raise _bad(f"modifier {{{name}}} is not followed by a '(' group")
            body, i = _parse(t, i + 1, tbl, in_group=True)
            if body is None:
                raise _bad("group is not closed")
            out.append(Group(canon, vk, tuple(body)))
        else:
            out.append(Key(canon, vk, moves))
    if in_group:
        raise _bad("a '(' group is not closed")
    return out, i


def is_plain(tokens: list[Token]) -> bool:
    """True when every token is a printable character (no key, no modifier): the only text the self-check may read back."""
    return all(isinstance(t, Char) and t.ch.isprintable() for t in tokens)


def moves_focus(tokens: list[Token]) -> bool:
    for t in tokens:
        if isinstance(t, Key) and t.moves_focus:
            return True
        if isinstance(t, Group) and (t.modifier in ("alt", "lalt", "ralt") or moves_focus(list(t.body))):
            return True
    return False


# --- translation to the sender (pywinauto.keyboard.send_keys syntax)
_PYW_NAMES = {"esc": "ESC", "backspace": "BACKSPACE", "delete": "DELETE", "pageup": "PGUP", "pagedown": "PGDN",
              "insert": "INSERT", "printscreen": "PRTSC", "pause": "BREAK", "space": "SPACE", "capslock": "CAPSLOCK",
              "numlock": "NUMLOCK", "scrolllock": "SCROLLLOCK", "apps": "APPS"}
_PYW_MODS = {"control": "^", "shift": "+", "alt": "%"}
_VK_MODS = {"lcontrol": "VK_LCONTROL", "rcontrol": "VK_RCONTROL", "lshift": "VK_LSHIFT", "rshift": "VK_RSHIFT",
            "lalt": "VK_LMENU", "ralt": "VK_RMENU", "win": "VK_LWIN", "rwin": "VK_RWIN"}
_ESC = "{}()+^%~"


def translate(tokens: list[Token]) -> str:
    """The text in pywinauto's syntax. Literal characters that are special there are escaped with braces."""
    out: list[str] = []
    for t in tokens:
        if isinstance(t, Char):
            out.append("{" + t.ch + "}" if t.ch in _ESC else t.ch)
        elif isinstance(t, Key):
            out.append("{" + _key_name(t) + "}")
        else:
            inner = translate(list(t.body))
            if t.modifier in _PYW_MODS:
                out.append(_PYW_MODS[t.modifier] + "(" + inner + ")")
            else:
                vk = _VK_MODS[t.modifier]
                out.append("{" + vk + " down}" + inner + "{" + vk + " up}")
    return "".join(out)


def _key_name(k: Key) -> str:
    if k.name in _PYW_NAMES:
        return _PYW_NAMES[k.name]
    if k.name.startswith("numpad"):
        return "VK_NUMPAD" + k.name[6:]
    return {"multiply": "VK_MULTIPLY", "add": "VK_ADD", "subtract": "VK_SUBTRACT", "decimal": "VK_DECIMAL",
            "divide": "VK_DIVIDE"}.get(k.name, k.name.upper())
