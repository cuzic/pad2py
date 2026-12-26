"""Shared pieces of the converters ``pad2flowir`` and ``uipath2flowir``.

* ``Report``: the conversion report (spec/conversion-report.md). Every source construct visited by a
  converter gets exactly one *item*; nothing is dropped without an item.
* small constructors for flowir expressions and literals (spec/expressions.md section 2 and 3).
* name helpers: flowir names, capability names (spec/schema/program.schema.json).

The module has no dependency on the parsers; it only builds JSON-compatible values.
"""
from __future__ import annotations

import dataclasses
import json
import re
from decimal import Decimal
from typing import Any

REPORT_VERSION = "0.1"
CONVERTER_VERSION = "0.1.0"

DEFAULT_LOOP_MAX = 100_000
MAX_LOOP_MAX = 10_000_000

MAYBE_AFTER_EFFECT_NOTE = ("MaybeAfterEffect errors are not handled (program.md section 4.1: an arm or retry handles "
                           "only BeforeEffect errors unless it opts in); the source handled all errors")

STATUSES = ("converted", "approximated", "unsupported", "ignored")

_NAME_BAD = re.compile(r"[\s.\[\]:/~%$]")
_CAP_SEGMENT = re.compile(r"^[a-z][A-Za-z0-9_]*$")


# Safety net: ONLY unambiguous secret material, in the exact syntactic forms PAD / UiPath serialize it
# (a DPAPI literal, an encrypted-value token ``P'<base64>'``). Never heuristic ``key: value`` text: a program
# string such as "Hotkey: Ctrl+S" must survive unchanged. Plaintext passwords are found structurally at
# conversion time, for arguments known to be password/credential parameters.
_SECRET_PATTERNS = (
    (re.compile(r"DpapiSensitiveLiteral\([^)]*\)"), "<secret>"),
    (re.compile(r"(?<![\w'])P'[A-Za-z0-9+/=]+'"), "P'<secret>'"),
    # the bare DPAPI blob UiPath serializes (fixed header of a CryptProtectData blob, base64)
    (re.compile(r"AQAAANCMnd8BFdERjHoAwE/Cl\+s[A-Za-z0-9+/=]*"), "<secret>"),
)

# Connection-string credentials, found structurally by key syntax (never by heuristics on free text): a key
# token (a run of name characters right before ``=``, so it starts at the beginning, after ``;`` or after a quote
# or bracket) whose name holds password/passwd/pwd/passphrase, or whose last word is ``pass``. ``passed = 1`` in SQL
# and ``?bypass=1`` in a URL are not keys of that kind; ``Jet OLEDB:Database Password=x`` and ``PWD=x`` are.
_KEY_RUN = re.compile(r"([\w\s.:\-]*)=")
_CRED_KEY_WORD = re.compile(r"password|passwd|passphrase|pwd")
_PASS_WORD = re.compile(r"(?:^|[\s:.\-_])pass$")


def is_cred_key(key: str) -> bool:
    k = re.sub(r"[\s.:\-]", "", key.lower())
    return "pass" in k or "pwd" in k


def cred_pairs(text: str) -> list[tuple[str, str]]:
    """(key, value) of every ``key=value`` whose key is a credential key; the value runs up to the next ``;``."""
    out: list[tuple[str, str]] = []
    for m in _KEY_RUN.finditer(text):
        if is_cred_key(m.group(1)):
            end = text.find(";", m.end())
            out.append((m.group(1), text[m.end(): end if end >= 0 else None]))
    return out


# One list of credential words, shared by parameter names and the ``raw`` check.
CRED_WORDS = r"password|passphrase|pwd|encryptionkey|secret|apikey|token|credential"
VAR_MARK = "\x00"     # a pure single variable read in a marked string
OTHER_MARK = "\x02"   # any other non-literal part (call, conditional, ...) in a marked string
REDACTED = "<redacted>"
INLINE_CREDENTIAL_REASON = ("inline credential in connection string/value; move the credential into the binding "
                            "as a secret")


def has_cred_key(text: str) -> bool:
    """True when ``text`` (source text of any argument, expressions included) contains a ``key=`` whose key name
    is a credential key (see ``is_cred_key``). Decides which statements are credential-bearing."""
    return bool(cred_pairs(text))


def source_strings(v: Any) -> list[str]:
    """Every source string reachable inside an argument value (text, expressions, nested records/lists, numbers)."""
    out: list[str] = []

    def walk(x: Any, depth: int = 0) -> None:
        if depth > 40 or x is None:
            return
        if isinstance(x, str):
            out.append(str(getattr(x, "raw", x)))
        elif isinstance(x, (bool, int, float)):
            out.append(str(x))
        elif isinstance(x, dict):
            for k, y in x.items():
                walk(k, depth + 1)
                walk(y, depth + 1)
        elif isinstance(x, (list, tuple)):
            for y in x:
                walk(y, depth + 1)
        elif dataclasses.is_dataclass(x) and not isinstance(x, type):
            for f in dataclasses.fields(x):
                walk(getattr(x, f.name, None), depth + 1)
    walk(v)
    return out


_INLINE_CHILD_FIELDS = {"else_ifs", "assignments"}   # children converted by their parent, not through the dispatcher


def _stmt_like(x: Any) -> bool:
    return dataclasses.is_dataclass(x) and not isinstance(x, type) and type(x).__name__.endswith(("Node", "Record"))


def own_fields(n: Any) -> list[tuple[str, Any]]:
    """The generic walk behind the one credential choke point: every (field name, value) of the node's own source
    representation, found by walking the parsed node recursively, so a new node kind is covered by default.
    Child statements (bodies, flowchart links) are left out: they are checked when they are dispatched. Headers of
    arms (conditions, case values), unknown attributes and variable-free records are included."""
    out: list[tuple[str, Any]] = []

    def visit(x: Any, fname: str, depth: int = 0) -> None:
        if x is None or depth > 20:
            return
        if dataclasses.is_dataclass(x) and not isinstance(x, type):
            cn = type(x).__name__
            if cn == "GuardedNode" or (cn == "VariableDecl" and depth > 0):
                return
            if cn.endswith("Node") and fname not in _INLINE_CHILD_FIELDS and depth > 0:
                return
            if cn.endswith(("Node", "Record", "Arm")):
                for f in dataclasses.fields(x):
                    visit(getattr(x, f.name, None), f.name, depth + 1)
                return
            out.append((fname, x))
        elif isinstance(x, tuple):
            for y in x:
                visit(y, fname, depth + 1)
        elif isinstance(x, list):
            if x and all(_stmt_like(y) for y in x) and fname not in _INLINE_CHILD_FIELDS:
                return   # a body: dispatched statement by statement
            if x and all(dataclasses.is_dataclass(y) and type(y).__name__ == "VariableDecl" for y in x):
                return
            if any(isinstance(y, tuple) or (dataclasses.is_dataclass(y) and type(y).__name__.endswith(("Arm", "Node", "Record")))
                   for y in x):
                for y in x:
                    visit(y, fname, depth + 1)
            else:
                out.append((fname, x))
        else:
            out.append((fname, x))

    visit(n, "")
    return out


def conn_credential(marked: str) -> str:
    """Classify a connection string whose non-literal parts are replaced by ``VAR_MARK`` (a pure variable read) or
    ``OTHER_MARK`` (anything else): ``"inline"`` when a password key carries anything but a single variable read,
    ``"variable"`` when a password key is exactly one variable read, else ``"none"``."""
    result = "none"
    for _key, val in cred_pairs(marked):
        val = val.strip()
        if not val:
            continue
        if val == VAR_MARK:
            result = "variable"
        else:
            return "inline"
    return result


# Source-text excerpts only (the ``raw`` of an unrecognised line, which cannot be parsed into key and value):
# a line naming a credential key is replaced as a whole. Never applied to program values.
_SOURCE_CRED_KEY = re.compile(r"(?i)\b[\w.]*(?:" + CRED_WORDS + r")\w*\s*[:=]")


def redact(text: str) -> str:
    """Safety-net redaction: DPAPI literals and encrypted-value tokens only."""
    for pat, rep in _SECRET_PATTERNS:
        text = pat.sub(rep, text)
    return text


def redact_source_text(text: str) -> str:
    """``redact()``, and the whole excerpt replaced by ``<redacted>`` when it names a credential key."""
    text = redact(text)
    return REDACTED if _SOURCE_CRED_KEY.search(text) else text


def redact_tree(value: Any, hits: list[str | None] | None = None, _path: str | None = None) -> Any:
    """Final choke point: ``redact()`` applied to every string (keys and values) of a program or report
    object before it leaves a converter. Only unambiguous secret shapes match, so a firing is a converter
    bug or an unforeseen source form: each firing appends the nearest enclosing item path (or None) to
    ``hits`` so the caller can mark that item ``approximated`` and report it."""
    if isinstance(value, str):
        new = redact(str(value))
        if new != value and hits is not None:
            hits.append(_path)
        return new
    if isinstance(value, dict):
        path = _path
        origin = value.get("origin")
        if isinstance(origin, dict) and isinstance(origin.get("path"), str):
            path = origin["path"]
        elif isinstance(value.get("path"), str):
            path = value["path"]
        return {(redact_tree(k, hits, path) if isinstance(k, str) else k): redact_tree(v, hits, path)
                for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_tree(v, hits, _path) for v in value]
    return value


def scrub_tree(value: Any, texts: list[str]) -> Any:
    """Replace every occurrence of a tainted credential-value text (in keys and values) by ``<redacted>``."""
    if not texts:
        return value
    order = sorted(texts, key=len, reverse=True)

    def sc(x: Any) -> Any:
        if isinstance(x, str):
            for t in order:
                x = x.replace(t, REDACTED)
            return x
        if isinstance(x, dict):
            return {sc(k): sc(v) for k, v in x.items()}
        if isinstance(x, (list, tuple)):
            return [sc(v) for v in x]
        return x
    return sc(value)


SAFETY_NET_NOTE = ("a secret-shaped token (DPAPI / encrypted value) reached the output and was removed by the final "
                   "safety net; check this item")


def finish_redaction(report: "Report", program: Any) -> tuple[Any, dict[str, Any]]:
    """Run the safety net over program and report. A firing marks its item ``approximated`` with a note and adds an
    assumption (``secret-redacted``); text is never altered silently."""
    hits: list[str | None] = []
    prog = scrub_tree(redact_tree(program, hits), report.tainted)
    if hits:
        report.mark_redacted(hits)
    rep_hits: list[str | None] = []
    rep = scrub_tree(redact_tree(report.to_json(), rep_hits), report.tainted)
    if rep_hits:
        rep["notes"] = [*rep["notes"], SAFETY_NET_NOTE]
    return prog, rep


PLAINTEXT_SECRET_DETAIL = ("plaintext password in source; provision as secret: the value of '{field}' is replaced by a "
                           "secret reference; provision it with `flowir secret set {sid}`")
CREDENTIAL_OUTPUT_DETAIL = ("credential output: the variable bound to '{field}' is assigned from a secret reference; "
                            "provision it with `flowir secret set {sid}`")
SECRET_EXPR_NOTE = ("argument '{field}' is a password/credential parameter computed from variables or an expression; "
                    "the expression is kept as is: the variable carries a secret and should be bound to a `$secret` "
                    "at its source")


class Unsupported(Exception):
    """Raised inside a converter when a construct cannot be expressed in flowir v0."""

    def __init__(self, reason: str, taint: list[str] | None = None):
        taint = [t for t in (taint or []) if t]
        if has_cred_key(reason) or _SOURCE_CRED_KEY.search(reason):
            # by construction: a reason that quotes a credential key never reaches an output
            taint.append(reason)
            reason = INLINE_CREDENTIAL_REASON
        reason = redact(reason)
        super().__init__(reason)
        self.reason = reason
        self.taint = taint   # source texts of credential values: never emitted


class Report:
    """Collects the items, assumptions and notes of one conversion; renders the report JSON."""

    def __init__(self, tool: str, converter: str, file: str, program: str):
        self.tool = tool
        self.converter = converter
        self.file = file
        self.program = program
        self.items: list[dict[str, Any]] = []
        self.assumptions: list[dict[str, Any]] = []
        self.secrets: list[str] = []
        self.notes: list[str] = []
        self.tainted: list[str] = []

    def item(self, path: str, action: str, kind: str, status: str, emits: str,
             reason: str | None = None, notes: list[str] | None = None) -> dict[str, Any]:
        assert status in STATUSES, status
        entry: dict[str, Any] = {"path": path, "action": action, "kind": kind, "status": status, "emits": emits}
        if reason:
            entry["reason"] = reason
        if notes:
            entry["notes"] = list(notes)
        self.items.append(entry)
        return entry

    def assume(self, code: str, path: str, detail: str, value: Any = None) -> None:
        entry: dict[str, Any] = {"code": code, "path": path, "detail": detail}
        if value is not None:
            entry["value"] = value
        self.assumptions.append(entry)

    def mark_redacted(self, paths: list[str | None]) -> None:
        """The safety net fired on these item paths: mark the items approximated, with a note and an assumption."""
        for path in dict.fromkeys(paths):
            hit = [it for it in self.items if it["path"] == path] if path else []
            for it in hit:
                if it["status"] == "converted":
                    it["status"] = "approximated"
                it["notes"] = [*it.get("notes", []), SAFETY_NET_NOTE]
            self.assume("secret-redacted", path or "", SAFETY_NET_NOTE)
            if not hit:
                self.note(SAFETY_NET_NOTE)

    def taint(self, texts: list[str]) -> None:
        for t in texts:
            if t and t not in self.tainted:
                self.tainted.append(t)

    def secret(self, secret_id: str) -> None:
        if secret_id not in self.secrets:
            self.secrets.append(secret_id)

    def note(self, text: str) -> None:
        if text not in self.notes:
            self.notes.append(text)

    def snapshot(self) -> tuple[int, int, list[str]]:
        return len(self.items), len(self.assumptions), list(self.secrets)

    def restore(self, mark: tuple[int, int, list[str]]) -> None:
        """Forget everything recorded since ``snapshot()`` (a construct that turned out unsupported)."""
        del self.items[mark[0]:]
        del self.assumptions[mark[1]:]
        self.secrets[:] = mark[2]

    def to_json(self) -> dict[str, Any]:
        def zero() -> dict[str, int]:
            return {s: 0 for s in STATUSES}

        total = zero()
        by_kind: dict[str, dict[str, int]] = {}
        for it in self.items:
            total[it["status"]] += 1
            by_kind.setdefault(it["kind"], zero())[it["status"]] += 1
        summary = {"items": len(self.items), **total, "byKind": {k: by_kind[k] for k in sorted(by_kind)}}
        return {
            "flowirReport": REPORT_VERSION,
            "converter": self.converter,
            "source": {"tool": self.tool, "file": self.file},
            "program": self.program,
            "summary": summary,
            "items": self.items,
            "unsupported": [
                {"path": it["path"], "action": it["action"], "reason": it.get("reason", "")}
                for it in self.items if it["status"] == "unsupported"
            ],
            "assumptions": self.assumptions,
            "secrets": sorted(self.secrets),
            "notes": self.notes,
        }


def dumps(value: Any) -> str:
    """Deterministic JSON text (insertion order, 2-space indent, no ASCII escaping, final newline)."""
    return json.dumps(value, indent=2, ensure_ascii=False) + "\n"


# ---------------------------------------------------------------- names

def valid_name(name: str) -> bool:
    return 1 <= len(name) <= 64 and not _NAME_BAD.search(name)


def safe_name(name: str, fallback: str = "v") -> str:
    """A flowir name derived from ``name`` (forbidden characters become ``_``, 64 code points max)."""
    s = _NAME_BAD.sub("_", name)[:64]
    return s or fallback


def lower_camel(segment: str) -> str:
    """``UIAutomation`` -> ``uiAutomation``, ``XML`` -> ``xml``, ``CropText`` -> ``cropText``."""
    if not segment:
        return segment
    if segment.isupper():
        return segment.lower()
    m = re.match(r"^([A-Z]+)(?=[A-Z][a-z])", segment)
    if m:
        return m.group(1).lower() + segment[len(m.group(1)):]
    return segment[0].lower() + segment[1:]


def capability_name(namespace: str, source_id: str) -> str:
    """``pad`` + ``Text.CropText.CropTextBeforeFlag`` -> ``pad.text.cropText.cropTextBeforeFlag``.

    The program schema requires every capability segment to start with a lower-case letter, so each
    dotted segment of the source id is lower-camel-cased (the mapping is reversible by a catalog)."""
    segs = [lower_camel(re.sub(r"[^A-Za-z0-9_]", "_", s)) for s in source_id.split(".") if s]
    segs = [s if _CAP_SEGMENT.match(s) else "x" + s for s in segs]
    return ".".join([namespace, *segs])


def slug_secret_id(*parts: str) -> str:
    s = ".".join(p for p in parts if p)
    s = re.sub(r"[^a-z0-9._-]", "-", s.lower()).strip("._-") or "secret"
    return s[:128]


# ---------------------------------------------------------------- literals and expressions

def lit_int(n: int) -> dict[str, str]:
    return {"$int": str(n)}


def lit_number(x: float | Decimal | int | str) -> dict[str, str]:
    """Canonical numeric literal: ``$int`` for integral values, ``$number`` otherwise (expressions.md 2)."""
    d = Decimal(str(x))
    if d == d.to_integral_value():
        return {"$int": str(int(d))}
    text = format(d.normalize(), "f")
    if "." not in text:
        return {"$int": text}
    return {"$number": text}


def var(name: str) -> dict[str, str]:
    return {"var": name}


def op(name: str, *args: Any) -> dict[str, Any]:
    return {"op": name, "args": list(args)}


def lst(*items: Any) -> dict[str, Any]:
    return {"list": list(items)}


def record(**fields: Any) -> dict[str, Any]:
    return {"record": dict(fields)}


def literal_concat(parts: list[Any]) -> Any:
    """Concatenate string parts; merges adjacent string literals."""
    merged: list[Any] = []
    for p in parts:
        if isinstance(p, str) and merged and isinstance(merged[-1], str):
            merged[-1] += p
        else:
            merged.append(p)
    if not merged:
        return ""
    if len(merged) == 1:
        return merged[0]
    return op("concat", *merged)


def loop_bound(requested: int | None, default: int) -> tuple[int, bool]:
    """Returns (max, chosen_by_default)."""
    if requested is None:
        return default, True
    return max(1, min(requested, MAX_LOOP_MAX)), False


def count_vars(expr: Any) -> set[str]:
    """Names of the variables read by an expression."""
    out: set[str] = set()

    def walk(e: Any) -> None:
        if isinstance(e, dict):
            if "var" in e and len(e) == 1:
                out.add(e["var"])
            for v in e.values():
                walk(v)
        elif isinstance(e, list):
            for v in e:
                walk(v)

    walk(expr)
    return out


def walk_statements(block: list[dict[str, Any]]):
    """All statements of a block, depth first (used by tests and by variable collection)."""
    for st in block:
        yield st
        for key in ("then", "else", "body", "finally"):
            if isinstance(st.get(key), list):
                yield from walk_statements(st[key])
        for arm in st.get("catch", []) or []:
            yield from walk_statements(arm["body"])
