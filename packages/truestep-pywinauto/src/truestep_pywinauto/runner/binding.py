"""Loading a binding: servers, tool catalogs, adapter files (relative paths, optional SHA-256 pins).

Binding shape accepted (a superset of the 0.1 schema; the 0.2 schema with adapters is not final):

  {"flowirBinding": "0.1" | "0.2", "name": ...,
   "catalogs": [{"path": ..., "sha256": ...?}],            # tool catalogs (actions with inputSchema, requiresCallId)
   "adapters": [{"path": ..., "sha256": ...?}],            # {"adapters": [adapter, ...]} files
   "servers":  {name: {"transport": "stdio", "command": [...], "cwd"?, "env"?}},
   "ui": {"selectors": {path, sha256}, "expectations"?: {path, sha256}, "expectFloorMs"?: int},   # ui.md 1; pins required
   "capabilities": {cap: {"server": s, "tool": t, "adapter"?: "<capability>/<tool>" | {inline adapter}}}}

`$JOURNAL` and `$STATE` in a server command are replaced by the run's journal / state directory.
Not implemented: http transport, secrets, connections, binding `safety`, server pinning checks.
"""
from __future__ import annotations

import hashlib
import json
import pathlib

from .errors import LoadError
from .uiside import load_ui

SUPPORTED_VERSIONS = ("0.1", "0.2")


def _read_pinned(base, ref, problems):
    p = (base / ref["path"]).resolve()
    try:
        data = p.read_bytes()
    except OSError as e:
        problems.append(f"cannot read {ref['path']}: {e.strerror}")
        return None
    want = ref.get("sha256")
    if want and hashlib.sha256(data).hexdigest() != want:
        problems.append(f"sha256 of {ref['path']} does not match the binding")
        return None
    try:
        return json.loads(data.decode("utf-8"))
    except ValueError as e:
        problems.append(f"{ref['path']} is not JSON: {e}")
        return None


class Binding:
    def __init__(self, raw, base_dir):
        problems = []
        self.raw, self.base_dir = raw, pathlib.Path(base_dir)
        if raw.get("flowirBinding") not in SUPPORTED_VERSIONS:
            problems.append(f"unsupported binding version {raw.get('flowirBinding')!r}")
        self.servers = raw.get("servers") or {}
        self.capabilities = raw.get("capabilities") or {}
        for n, s in self.servers.items():
            if s.get("transport", "stdio") != "stdio" or not s.get("command"):
                problems.append(f"server {n}: only stdio servers with a command are supported")
        self.tools = {}           # tool name -> catalog action
        for ref in raw.get("catalogs", []):
            cat = _read_pinned(self.base_dir, ref, problems)
            for a in (cat or {}).get("actions", []):
                self.tools[a["id"]] = a
        self.adapter_files = {}   # "capability/tool" -> adapter
        for ref in raw.get("adapters", []):
            f = _read_pinned(self.base_dir, ref, problems)
            for a in (f or {}).get("adapters", []):
                self.adapter_files[f"{a.get('capability')}/{a.get('tool')}"] = a
        self.ui = load_ui(raw.get("ui"), self.base_dir, problems)     # U1: schemas and pins of the two companion files
        if problems:
            raise LoadError(problems)

    def entry(self, cap):
        return self.capabilities.get(cap)

    def adapter_for(self, cap):
        """The adapter dict of a capability or None (identity)."""
        e = self.capabilities.get(cap) or {}
        a = e.get("adapter")
        if isinstance(a, str):
            return self.adapter_files.get(a)
        return a

    def requires_call_id(self, tool):
        a = self.tools.get(tool)
        return True if a is None else bool(a.get("requiresCallId", True))


def load_binding(path):
    path = pathlib.Path(path)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise LoadError([f"cannot read binding {path}: {e}"])
    return Binding(raw, path.parent)
