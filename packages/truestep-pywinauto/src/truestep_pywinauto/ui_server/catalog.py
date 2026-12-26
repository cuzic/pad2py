"""The catalog entries of the generic UI tools (catalog-and-binding.md section 1, ui.md section 5).

``build()`` returns a catalog of ``schemaVersion`` 6 with the optional ``server`` identity. ``poll`` is the declared poll
interval and the longest one probe may take (ui.md section 5.4) and is what the wait loop uses.
"""
from __future__ import annotations

from .model import ToolError

VERSION = "0.1.0"
EXPECT_KINDS = ["elementAppears", "windowAppears", "valueEquals"]
POLL = {"intervalMs": 100, "probeMaxMs": 1500}          # a UIA search takes 0.1 to 0.6 s on a real application
INVOKE_WAIT_MS = 1500                                     # how long ui.press_button (simulate) waits for UIA Invoke to return; see ui.md 5.3
SELF_CHECK_TIMEOUT_MS = 1500                              # how long send_keys waits for the value to show the text
LAUNCH_TIMEOUT_MS = 10000                                 # the default settle wait of ui.run_application
CLOSE_TIMEOUT_MS = 5000                                   # the default disappear wait of ui.close_window
WINDOW_STYLES = ["normal", "minimized", "maximized"]

_OBJ = {"type": "object"}
_ID = {"type": "string", "minLength": 1}


def _schema(props: dict, required: list) -> dict:
    return {"type": "object", "properties": props, "required": required, "additionalProperties": False}


_EXPECT = {"type": "object", "description": "elementAppears | windowAppears | valueEquals, with provenance (ui.md section 7.2, 9.3). Supplied by the runner."}
_TARGET = {"type": "object", "description": "A resolved selector record (ui.md section 2.5)."}
_WINDOW_TARGET = {"type": "object", "description": "A resolved window record (no element path). A WindowInstance value the runner passes through is re-resolved when the call runs."}
_ALLOW = {"type": "array", "description": "The launch allowlist the runner supplies from the binding (entries with name and/or path, sha256, args). Supplied by the runner; without it nothing launches."}

INPUT = {
    "ui.focus_element": _schema({"target": _TARGET}, ["target"]),
    "ui.send_keys": _schema({"text": {"type": "string"}, "delayMs": {"type": "integer", "minimum": 0}, "context": _TARGET,
                             "callId": _ID, "expect": _EXPECT}, ["text", "context", "callId"]),
    "ui.wait_element": _schema({"target": _TARGET, "timeoutMs": {"type": "integer", "minimum": 0}}, ["target", "timeoutMs"]),
    "ui.press_button": _schema({"target": _TARGET, "simulate": {"type": "boolean"}, "callId": _ID, "expect": _EXPECT},
                               ["target", "callId"]),
    "ui.click_element": _schema({"target": _TARGET, "clickType": {"type": "string", "enum": ["left"]}, "callId": _ID,
                                 "expect": _EXPECT}, ["target", "callId"]),
    "ui.run_application": _schema({"path": {"type": "string", "minLength": 1}, "commandArgs": {"type": "string"},
                                           "windowStyle": {"type": "string", "enum": WINDOW_STYLES},
                                           "timeoutMs": {"type": "integer", "minimum": 0}, "allow": _ALLOW, "callId": _ID},
                                      ["path", "callId"]),
    "ui.get_window": _schema({"target": _WINDOW_TARGET, "bringToFront": {"type": "boolean"},
                              "timeoutMs": {"type": "integer", "minimum": 0}}, ["target", "timeoutMs"]),
    "ui.close_window": _schema({"target": _WINDOW_TARGET, "timeoutMs": {"type": "integer", "minimum": 0},
                                "ownPids": {"type": "array", "items": {"type": "integer"},
                                            "description": "The pids of this run's launches (the runner supplies it when the binding closes only its own)."}},
                               ["target"]),
    "ui.set_text": _schema({"target": _TARGET, "text": {"type": "string"}, "mode": {"type": "string", "enum": ["replace"]},
                            "callId": _ID, "expect": _EXPECT}, ["target", "text", "mode", "callId"]),
}

_VERIFICATION = {
    "type": "object",
    "properties": {"status": {"type": "string", "enum": ["Verified", "Unverifiable"]},
                   "evidence": {"type": "object"},
                   "reasonCode": {"type": "string"}, "reason": {"type": "string"}},
    "required": ["status"],
}
_ERR = lambda code, timing: {"code": code, "timing": timing}  # noqa: E731
_COMMON = [_ERR("ElementNotFound", "BeforeEffect"), _ERR("ElementAmbiguous", "BeforeEffect"),
           _ERR("InvalidArgument", "BeforeEffect"), _ERR("InternalError", "MaybeAfterEffect")]
_EFFECT = _COMMON + [_ERR("FocusLost", "BeforeEffect"), _ERR("ElementDisabled", "BeforeEffect"),
                     _ERR("OutcomeUnknown", "MaybeAfterEffect"), _ERR("VerificationFailed", "MaybeAfterEffect"),
                     _ERR("IdempotencyKeyReused", "BeforeEffect"), _ERR("InFlight", "BeforeEffect")]
_LAUNCH = [_ERR("InvalidArgument", "BeforeEffect"), _ERR("AppNotFound", "BeforeEffect"),
           _ERR("LaunchFailed", "BeforeEffect"), _ERR("LaunchDenied", "BeforeEffect"),
           _ERR("IdempotencyKeyReused", "BeforeEffect"), _ERR("InFlight", "BeforeEffect"),
           _ERR("ProcessExitedEarly", "MaybeAfterEffect"), _ERR("OutcomeUnknown", "MaybeAfterEffect"),
           _ERR("InternalError", "MaybeAfterEffect")]
_GET = [_ERR("InvalidArgument", "BeforeEffect"), _ERR("ElementAmbiguous", "BeforeEffect"),
       _ERR("ElementWaitTimeout", "BeforeEffect"), _ERR("VerificationFailed", "MaybeAfterEffect"),
       _ERR("InternalError", "MaybeAfterEffect")]
_CLOSE = [_ERR("InvalidArgument", "BeforeEffect"), _ERR("ElementNotFound", "BeforeEffect"),
          _ERR("ElementAmbiguous", "BeforeEffect"), _ERR("CloseDenied", "BeforeEffect"),
          _ERR("CloseTimeout", "MaybeAfterEffect"), _ERR("OutcomeUnknown", "MaybeAfterEffect"),
          _ERR("InternalError", "MaybeAfterEffect")]
_SET = [_ERR("InvalidArgument", "BeforeEffect"), _ERR("ElementNotFound", "BeforeEffect"),
        _ERR("ElementAmbiguous", "BeforeEffect"), _ERR("ElementNotEditable", "BeforeEffect"),
        _ERR("IdempotencyKeyReused", "BeforeEffect"), _ERR("InFlight", "BeforeEffect"),
        _ERR("VerificationFailed", "MaybeAfterEffect"), _ERR("OutcomeUnknown", "MaybeAfterEffect"),
        _ERR("InternalError", "MaybeAfterEffect")]


def _action(id: str, desc: str, effect: str, idempotent: bool, call_id: bool, how: str | None, reason: str | None,
            out: dict, errors: list, out_required: list | None = None, **flags) -> dict:
    ver = ({"verifiable": True, "how": how, "reconcilable": False, "originalProvesNotApplied": False,
            "reasonCodes": ["ObserverFailed", "NoValidatedExpect", "ExpectAlreadyTrue"]} if how else
           {"verifiable": False, "reason": reason, "reconcilable": False, "originalProvesNotApplied": False})
    props = dict(out)
    props["verification"] = _VERIFICATION
    return {"id": id, "description": desc, "safety": {"effect": effect, "idempotent": idempotent}, "requiresCallId": call_id,
            "verification": ver,
            "annotations": {"readOnlyHint": effect == "ReadOnly", "destructiveHint": effect == "Destructive",
                            "idempotentHint": idempotent, "openWorldHint": False},
            "inputSchema": INPUT[id], "outputSchema": _schema(props, ["verification", *(out_required or [])]),
            "errors": errors, **flags}


def build() -> dict:
    return {"schemaVersion": 6,
            "server": {"name": "ui", "version": VERSION},
            "unverifiableReasonCodes": [
                {"code": "Declared", "meaning": "the action cannot be confirmed from here"},
                {"code": "ObserverFailed", "meaning": "the action is verifiable but the observation failed this time"},
                {"code": "NoValidatedExpect", "meaning": "a UI call without an approved Expect"},
                {"code": "ExpectAlreadyTrue", "meaning": "the Expect already held before the call"}],
            "actions": [
                _action("ui.focus_element", "Move the keyboard focus to an element", "Additive", True, False,
                        "re-read the element's keyboard focus", None, {"focused": {"type": "boolean"}}, _COMMON),
                _action("ui.send_keys", "Send keys to the element or window the context names", "Destructive", False, True,
                        "text typed at the caret end is read back from the Value pattern; an expect confirms the rest", None,
                        {"sent": {"type": "boolean"}}, _EFFECT, expectKinds=EXPECT_KINDS, implicitTarget=True),
                _action("ui.wait_element", "Wait until an element exists", "ReadOnly", True, False, None,
                        "waiting is a read; nothing is confirmed", {"found": {"type": "boolean"}, "waitedMs": {"type": "integer"},
                                                                     "polls": {"type": "integer"}},
                        _COMMON + [_ERR("ElementWaitTimeout", "BeforeEffect")], poll=dict(POLL)),
                _action("ui.press_button", "Press a button (UIA Invoke when simulate, else a real click)", "Destructive", False, True,
                        "an approved expect is observed relative to the state before the call", None, {"pressed": {"type": "boolean"}},
                        _EFFECT, expectKinds=EXPECT_KINDS),
                _action("ui.click_element", "Click an element with the mouse", "Destructive", False, True,
                        "an approved expect is observed relative to the state before the call", None, {"clicked": {"type": "boolean"}},
                        _EFFECT, expectKinds=EXPECT_KINDS),
                _action("ui.run_application", "Start an application from the launch allowlist", "Destructive", False, True,
                        "the launched process is alive with the expected image name and a main window (or alive without one: soft)", None, {"pid": {"type": "integer"}},
                        _LAUNCH, out_required=["pid"]),
                _action("ui.get_window", "Wait until a window exists and return its record", "Additive", True, False,
                        "the window was found: the observation itself is the confirmation", None,
                        {"window": {"type": "object"}}, _GET, out_required=["window"], poll=dict(POLL)),
                _action("ui.close_window", "Ask a window to close and wait until it disappears", "Destructive", True, False,
                        "the window disappeared", None, {"closed": {"type": "boolean"}},
                        _CLOSE, out_required=["closed"], poll=dict(POLL)),
                _action("ui.set_text", "Replace an element's value through the Value pattern", "Destructive", False, True,
                        "the value is read back after the set; an expect confirms the rest", None, {"set": {"type": "boolean"}},
                        _SET, out_required=["set"], expectKinds=EXPECT_KINDS)]}


def _scalar_ok(p: dict, v) -> bool:
    t = p["type"]
    ok = ((t == "string" and isinstance(v, str) and (len(v) >= p.get("minLength", 0))) or
          (t == "integer" and isinstance(v, int) and not isinstance(v, bool) and v >= p.get("minimum", v)) or
          (t == "boolean" and isinstance(v, bool)) or (t == "object" and isinstance(v, dict)))
    if ok and "enum" in p:
        ok = v in p["enum"]
    return ok


def check_args(name: str, args: dict) -> None:
    """Minimal check of the arguments against the input schema (InvalidArgument, BeforeEffect)."""
    sch = INPUT[name]
    for k in args:
        if k not in sch["properties"]:
            raise ToolError("InvalidArgument", f"unknown argument {k}")
    for k in sch["required"]:
        if k not in args:
            raise ToolError("InvalidArgument", f"missing argument {k}")
    for k, v in args.items():
        p = sch["properties"][k]
        if p["type"] == "array":
            ok = isinstance(v, list)
            if ok and "items" in p:
                ok = all(_scalar_ok(p["items"], e) for e in v)
        else:
            ok = _scalar_ok(p, v)
        if not ok:
            raise ToolError("InvalidArgument", f"argument {k} has the wrong type or value")
