"""Flags on a `match` text that may hold personal data (ui.md section 13). Terminal use only; nothing here is written."""

from __future__ import annotations

import getpass
import re
import socket

MIN_NAME = 3  # shorter input values and names are compared for equality only (a substring test would flag everything)


def os_names() -> dict[str, str]:
    """The logged-in user and the machine name of this computer."""
    out: dict[str, str] = {}
    try:
        out["os-user"] = getpass.getuser()
    except Exception:  # no login name available
        pass
    try:
        out["machine-name"] = socket.gethostname()
    except Exception:
        pass
    return {k: v for k, v in out.items() if v}


def _contains(text: str, needle: str) -> bool:
    if not needle:
        return False
    t, n = text.casefold(), needle.casefold()
    return n in t if len(n) >= MIN_NAME else t == n


def has_digit(text: str) -> bool:
    return bool(re.search(r"\d", text))


def flags(text: str, input_values: list[str], names: dict[str, str] | None = None) -> list[str]:
    """Reasons a person should look at `text` before approving it; empty when none."""
    out: list[str] = []
    if re.search(r"\d{4,}", text):
        out.append("digit-run")
    elif has_digit(text):
        out.append("digits")          # a count or a counter ("(1 件)") that two reference runs cannot show to vary (ui.md 13)
    if re.search(r"[^\s@]+@[^\s@]+\.[^\s@]+", text):
        out.append("email")
    if len(text) > 40 or len(text.split()) > 7:
        out.append("long-text")
    if any(_contains(text, v) for v in input_values):
        out.append("run-input")
    for reason, n in (names if names is not None else os_names()).items():
        if _contains(text, n):
            out.append(reason)
    return out


def match_text(expect: dict | None) -> str | None:
    if not expect:
        return None
    m = expect.get("match") or {}
    return m.get("name") or m.get("title")
