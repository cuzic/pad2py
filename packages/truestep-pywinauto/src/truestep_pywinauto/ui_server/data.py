"""Loader of the spec data tables the server needs (``pad-keys.json``, ``pad-element-tags.json``).

An installed wheel carries the files next to this module (see ``pyproject.toml``); a source checkout reads them from
``flow/spec/data``.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_SPEC_DATA = _HERE.parents[4] / "flow" / "spec" / "data"


@lru_cache(maxsize=None)
def load_table(name: str) -> dict:
    for base in (_HERE / "data", _SPEC_DATA):
        p = base / name
        if p.is_file():
            return json.loads(p.read_text(encoding="utf-8"))
    raise FileNotFoundError(f"spec data table {name} not found")
