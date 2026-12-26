"""Error values and control-flow exceptions of the runner (program.md section 4)."""
from __future__ import annotations

import json
import pathlib

_FALLBACK_HALTING = frozenset({
    "AppliedNoResult", "ExpectAlreadyTrueLimit", "HandleInvalid", "IdempotencyKeyReused", "InFlight", "InternalError",
    "JournalWriteFailed", "OutcomeUnknown", "ResourceLocked", "ResourceLost", "ResumeExpired",
    "ResumeRefused", "SecretUnavailable", "VerificationFailed"})
_FALLBACK_TERMINAL = frozenset({"AdapterUnmapped", "LoopLimitExceeded", "FocusLost", "ElementAmbiguous",
                                "LaunchDenied", "CloseDenied"})


def _load_codes():
    # In a source checkout the lists live in spec/data (the single source of truth); an installed
    # wheel does not ship the spec, so it falls back to a built-in copy (a test keeps both equal).
    p = pathlib.Path(__file__).resolve().parents[5] / "flow" / "spec" / "data" / "halting-codes.json"
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return frozenset(d["halting"]), frozenset(d["uncatchableTerminal"])
    except (OSError, KeyError, ValueError):
        return _FALLBACK_HALTING, _FALLBACK_TERMINAL


HALTING, UNCATCHABLE_TERMINAL = _load_codes()
# Runner-defined terminal code (adapter-unmapped value; BeforeEffect, never caught).
UNCATCHABLE_TERMINAL = UNCATCHABLE_TERMINAL | {"AdapterUnmapped"}
BEFORE, MAYBE_AFTER = "BeforeEffect", "MaybeAfterEffect"


class FlowError(Exception):
    """A program-visible error value: {code, message, timing, capability, position}."""

    def __init__(self, code, message="", timing=BEFORE, capability=None, position=None, extra=None):
        super().__init__(f"{code}: {message}")
        self.code, self.message, self.timing = code, message, timing
        self.capability, self.position = capability, position
        self.extra = dict(extra or {})

    def value(self):
        v = {"code": self.code, "message": self.message, "timing": self.timing,
             "capability": self.capability, "position": self.position}
        v.update(self.extra)
        return v


class Halt(Exception):
    """The run freezes: no unwinding, no finally, outcome `halted`."""

    def __init__(self, err):
        super().__init__(str(err))
        self.err = err


class LoadError(Exception):
    """Load-time rejection: the program/binding pair is refused before anything runs."""

    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__("; ".join(self.problems))


class Break(Exception):
    pass


class Continue(Exception):
    pass


class Return(Exception):
    pass


class Stop(Exception):
    def __init__(self, outcome, message=""):
        super().__init__(outcome)
        self.outcome, self.message = outcome, message
