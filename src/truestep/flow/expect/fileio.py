"""Reading and writing the expectations file; the hash a binding pins is the SHA-256 of the written bytes."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path


def dumps(obj) -> bytes:
    return (json.dumps(obj, ensure_ascii=False, indent=1) + "\n").encode("utf-8")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write(path: Path, obj) -> str:
    data = dumps(obj)
    Path(path).write_bytes(data)
    return sha256(data)


def canon(obj) -> str:
    """Canonical JSON for equality (sorted keys, no spaces, no escaping of non-ASCII)."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
