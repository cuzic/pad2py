"""VM trials of the UI server against the Gauntlet test application (and Notepad). NOT collected by pytest; Windows only.

Run in an interactive desktop session where nothing else drives the desktop (truestep-pywinauto must be installed):

    python ui_server_trials.py --gauntlet C:\\path\\Gauntlet.exe --out C:\\trial-out [trial ...]

It calls ``UiTools`` in-process with the real ``UiaBackend`` (the same code path as the MCP server, minus the stdio framing)
and prints one JSON line per trial: ``{"trial", "ok", "observed", ...}``. Exit status is non-zero if a trial failed. Trials:

  normal late slowlong noack modal stale unattested proposed focuslost-el focuslost-screen ambiguous caret tab unknownkey
  index contains value-equals window-appears notepad-title restart
(``window-appears`` and ``modal`` use the confirmation dialog; ``stale`` and ``noack`` are the known false-positive/negative cases)

A position the runner does not approve means "no expect is passed": the tool answers NoValidatedExpect (the ``expectState``
is the runner's to add); ``normal`` checks that with a bare press.
Selectors are those of ``spec/examples/ui/valid/gauntlet.selectors.json`` plus the ones written below for Notepad.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPEC = HERE.parents[1] / "spec"

from truestep_pywinauto.ui_server.journal import Journal            # noqa: E402
from truestep_pywinauto.ui_server.model import ToolError            # noqa: E402
from truestep_pywinauto.ui_server.tools import UiTools              # noqa: E402

SEL = json.loads((SPEC / "examples" / "ui" / "valid" / "gauntlet.selectors.json").read_text(encoding="utf-8"))["screens"]["Gauntlet"]
WINDOW = SEL["window"]
SAVED, SAVING = "保存しました", "保存中…"
PROV = {"position": "main.3", "state": "approved"}
state = {"n": 0}


def ref(name):
    c = SEL["controls"][name]
    return {"ref": f"Gauntlet/{name}", "window": WINDOW, "path": c["path"], "controlType": c["controlType"]}


SCREEN = {"ref": "Gauntlet", "window": WINDOW}
FIELD, BUTTON = ref("Name field"), ref("Save button")
LABEL = {"ref": "Gauntlet/Status", "window": WINDOW, "path": [{"match": {"AutomationId": {"eq": "lblStatus"}}}]}


def appears(name, within=5026, prov=PROV):
    d = {"kind": "elementAppears", "scope": "targetWindow", "match": {"name": name}, "element": None, "withinMs": within}
    if prov:
        d["provenance"] = prov
    return d


class Env:
    def __init__(self, exe, out, mode=None, delay=None):
        self.out, self.count = Path(out), Path(out) / f"count-{state['n']}.tsv"
        state["n"] += 1
        args = [exe, "--count-file", str(self.count)] + (["--mode", mode, "--delay-ms", str(delay or 2000)] if mode else [])
        self.p = subprocess.Popen(args)
        from truestep_pywinauto.ui_server.uia_backend import UiaBackend
        self.backend = UiaBackend()
        self.jdir = tempfile.mkdtemp(prefix="ui-journal-", dir=out)
        self.tools = UiTools(self.backend, Journal(self.jdir))
        t0 = time.time()
        while time.time() - t0 < 15:
            try:
                self.tools.call("ui.wait_element", {"target": SCREEN, "timeoutMs": 500}); break
            except ToolError:
                pass

    def call(self, name, **a):
        state["n"] += 1
        if name in ("ui.send_keys", "ui.press_button", "ui.click_element"):
            a.setdefault("callId", f"t{state['n']}")
        try:
            return {"ok": True, **self.tools.call(name, a)}
        except ToolError as e:
            return {"ok": False, **e.to_dict()}

    def field_value(self):
        return self.backend.value_of(self.tools_resolve(FIELD))

    def tools_resolve(self, sel):
        from truestep_pywinauto.ui_server.selectors import resolve
        return resolve(self.backend, sel).node

    def saves(self):
        return sum(1 for l in self.count.read_text(encoding="utf-8").splitlines() if l.startswith("save\t")) if self.count.exists() else 0

    def close(self):
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.p.pid)], capture_output=True)


def status(r):
    return (r.get("verification") or r.get("verification_", {}) or {}).get("status")


def code(r):
    return (r.get("verification") or {}).get("reasonCode")


def focus_name_field(e):
    return e.call("ui.focus_element", target=FIELD)


# --- trials: each returns (ok, observed)
def t_normal(e):
    f = focus_name_field(e)
    s = e.call("ui.send_keys", text="Yamada", context=FIELD)
    w = e.call("ui.wait_element", target=BUTTON, timeoutMs=5000)
    p = e.call("ui.press_button", target=BUTTON, expect=appears(SAVED))
    bare = e.call("ui.press_button", target=BUTTON)
    ok = (status(f) == "Verified" and status(s) == "Verified" and code(w) == "Declared" and status(p) in ("Verified", "Unverifiable")
          and code(bare) == "NoValidatedExpect")
    return ok, {"focus": status(f), "send": status(s), "wait": code(w), "press": [status(p), code(p)], "bare": code(bare),
                "saves": e.saves(), "value": "len%d" % len(e.field_value() or "")}


def t_late(e):
    focus_name_field(e)
    w = e.call("ui.wait_element", target=BUTTON, timeoutMs=9000)
    p = e.call("ui.press_button", target=BUTTON, expect=appears(SAVED))
    return w["ok"] and status(p) == "Verified", {"waitedMs": w.get("waitedMs"), "press": status(p)}


def t_slowlong(e):         # the label comes 5 s after the press: the 5026 ms window is at the edge (known: probes take 0.1-0.6 s)
    focus_name_field(e); e.call("ui.send_keys", text="Yamada", context=FIELD)
    p = e.call("ui.press_button", target=BUTTON, expect=appears(SAVED))
    return status(p) in ("Verified",) or p.get("code") == "VerificationFailed", {"press": p.get("code") or status(p), "ms": (p.get("verification") or {}).get("evidence", {}).get("ms")}


def t_noack(e):
    focus_name_field(e); e.call("ui.send_keys", text="Yamada", context=FIELD)
    p = e.call("ui.press_button", target=BUTTON, expect=appears(SAVED, within=3000))
    return p.get("code") == "VerificationFailed" and p.get("timing") == "MaybeAfterEffect" and e.saves() == 1, {"press": p.get("code"), "saves": e.saves()}


def t_modal(e):            # a confirmation dialog: windowAppears; nothing is saved until "Yes"
    focus_name_field(e); e.call("ui.send_keys", text="Yamada", context=FIELD)
    ex = {"kind": "windowAppears", "match": {"title": "確認"}, "withinMs": 5000, "provenance": PROV}
    p = e.call("ui.press_button", target=BUTTON, expect=ex)
    subprocess.run(["powershell", "-NoProfile", "-Command", "(New-Object -ComObject WScript.Shell).SendKeys('n')"], capture_output=True)
    time.sleep(0.5)
    return status(p) == "Verified" and e.saves() == 0, {"press": status(p), "saves": e.saves()}


def t_stale(e):            # the label already says "saved": ExpectAlreadyTrue, the press still happened
    focus_name_field(e); e.call("ui.send_keys", text="Yamada", context=FIELD)
    e.call("ui.press_button", target=BUTTON)
    time.sleep(0.5)
    p = e.call("ui.press_button", target=BUTTON, expect=appears(SAVED))
    return code(p) == "ExpectAlreadyTrue" and e.saves() == 2, {"press": code(p), "saves": e.saves()}


def t_unattested(e):
    focus_name_field(e); e.call("ui.send_keys", text="Yamada", context=FIELD)
    p = e.call("ui.press_button", target=BUTTON, expect=appears(SAVED, prov=None))
    ev = (p.get("verification") or {}).get("evidence", {})
    return code(p) == "NoValidatedExpect" and ev.get("expectState") == "unattested" and ev.get("observed") is True, {"press": code(p), **ev}


def t_focuslost_el(e):     # focus is on the button: the send with element context on the field must send nothing
    e.call("ui.focus_element", target=BUTTON)
    s = e.call("ui.send_keys", text="X", context=FIELD)
    return s.get("code") == "FocusLost" and not (e.field_value() or ""), {"send": s.get("code")}


def t_focuslost_screen(e):  # another application in front
    n = subprocess.Popen(["notepad.exe"]); time.sleep(2)
    try:
        s = e.call("ui.send_keys", text="X", context=SCREEN)
        return s.get("code") == "FocusLost" and not (e.field_value() or ""), {"send": s.get("code")}
    finally:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(n.pid)], capture_output=True)


def t_ambiguous(e):
    second = subprocess.Popen([e.p.args[0], "--count-file", str(e.out / "second.tsv")]); time.sleep(3)
    try:
        s = e.call("ui.send_keys", text="X", context=FIELD)
        return s.get("code") == "ElementAmbiguous", {"send": s.get("code")}
    finally:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(second.pid)], capture_output=True)


def t_caret(e):            # self-check only for plain text at the caret end; the WinForms Edit answers EM_GETSEL only
    focus_name_field(e)
    a = e.call("ui.send_keys", text="Yamada", context=FIELD)
    h = e.call("ui.send_keys", text="{Home}", context=FIELD)
    x = e.call("ui.send_keys", text="X", context=FIELD)
    return status(a) == "Verified" and status(h) == "Unverifiable" and status(x) == "Unverifiable", \
        {"first": status(a), "home": status(h), "afterHome": [status(x), (x.get("verification") or {}).get("reason")]}


def t_tab(e):
    focus_name_field(e)
    s = e.call("ui.send_keys", text="a{Tab}", context=FIELD)
    return s["ok"] and status(s) == "Unverifiable" and "special key" in s["verification"]["reason"], {"send": status(s)}


def t_unknownkey(e):
    focus_name_field(e)
    s = e.call("ui.send_keys", text="abc{NoSuchKey}", context=FIELD)
    rows = Path(e.jdir, "ui-journal.jsonl")
    return s.get("code") == "InvalidArgument" and not (e.field_value() or "") and not rows.exists(), {"send": s.get("code"), "typed": e.field_value()}


def t_index(e):            # index selects among equal matches; here: the only button, index 0, and index 1 is not found
    b0 = {**BUTTON, "path": BUTTON["path"][:-1] + [{**BUTTON["path"][-1], "index": 0}]}
    b1 = {**BUTTON, "path": BUTTON["path"][:-1] + [{**BUTTON["path"][-1], "index": 1}]}
    r0, r1 = e.call("ui.wait_element", target=b0, timeoutMs=3000), e.call("ui.wait_element", target=b1, timeoutMs=500)
    return r0["ok"] and r1.get("code") == "ElementWaitTimeout", {"index0": r0["ok"], "index1": r1.get("code")}


def t_contains(e):
    b = {**BUTTON, "path": BUTTON["path"][:-1] + [{"match": {"Name": {"contains": "保"}}}]}
    r = e.call("ui.wait_element", target=b, timeoutMs=3000)
    d = {**BUTTON, "path": BUTTON["path"][:-1] + [{"match": {"Name": {"startsWith": "ZZ"}}}]}
    n = e.call("ui.wait_element", target=d, timeoutMs=500)
    return r["ok"] and n.get("code") == "ElementWaitTimeout", {"contains": r["ok"], "startsWith": n.get("code")}


def t_value_equals(e):
    focus_name_field(e)
    ex = {"kind": "valueEquals", "element": "Gauntlet/Name field", "value": {"arg": "text"}, "withinMs": 3000, "provenance": PROV}
    s = e.call("ui.send_keys", text="Suzuki", context=FIELD, expect=ex)
    return status(s) == "Verified", {"send": status(s), "evidence": (s.get("verification") or {}).get("evidence")}


def t_window_appears(e):   # same as modal, with the window set captured in Pre
    return t_modal(e)


NP_WIN = [{"controlType": "Window", "match": {"Name": {"eq": "Untitled - Notepad"}, "ProcessName": {"eq": "notepad"}}}]


def t_notepad_title(e):    # screen strength; the title becomes "*Untitled - Notepad" (the window itself counts)
    n = subprocess.Popen(["notepad.exe"])
    try:
        screen = {"ref": "Notepad", "window": NP_WIN}
        e.tools.call("ui.wait_element", {"target": screen, "timeoutMs": 10000})
        doc = {"ref": "Notepad/Text", "window": NP_WIN, "path": [{"controlType": "Document", "match": {"ClassName": {"eq": "Edit"}}}]}
        e.call("ui.click_element", target=doc)
        ex = {"kind": "elementAppears", "scope": "targetWindow", "match": {"name": "*Untitled - Notepad"}, "element": None,
              "withinMs": 5000, "provenance": PROV}
        s = e.call("ui.send_keys", text="Hello{Enter}world", context=screen, expect=ex)
        ev = (s.get("verification") or {}).get("evidence", {})
        return status(s) == "Verified" and ev.get("self") is True, {"send": status(s), "self": ev.get("self"), "selfCheck": ev.get("selfCheck")}
    finally:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(n.pid)], capture_output=True)


def t_restart(e):          # Started written, the process "dies" (journal edited), a new server says OutcomeUnknown and sends nothing
    focus_name_field(e)
    j = Path(e.jdir, "ui-journal.jsonl")
    cid = "restart-1"
    a = e.call("ui.send_keys", text="Yamada", context=FIELD, callId=cid)
    rows = [json.loads(l) for l in j.read_text(encoding="utf-8").splitlines()]
    started = [r for r in rows if r["ev"] == "Started"][0]
    started["owner"] = {"pid": 2 ** 22 - 1, "start": "gone"}
    j.write_text(json.dumps(started) + "\n", encoding="utf-8")                       # Started only, a dead owner
    again = e.call("ui.send_keys", text="Yamada", context=FIELD, callId=cid)
    return a["ok"] and again.get("code") == "OutcomeUnknown" and e.field_value() == "Yamada", {"again": again.get("code")}


TRIALS = {  # name: (function, gauntlet mode, delay ms, needs a Gauntlet)
    "normal": (t_normal, None, None), "late": (t_late, "late-button", 4000), "slowlong": (t_slowlong, "slow-ack", 5000),
    "noack": (t_noack, "no-ack", 2000), "modal": (t_modal, "modal", 2000), "stale": (t_stale, None, None),
    "unattested": (t_unattested, None, None), "focuslost-el": (t_focuslost_el, None, None),
    "focuslost-screen": (t_focuslost_screen, None, None), "ambiguous": (t_ambiguous, None, None), "caret": (t_caret, None, None),
    "tab": (t_tab, None, None), "unknownkey": (t_unknownkey, None, None), "index": (t_index, None, None),
    "contains": (t_contains, None, None), "value-equals": (t_value_equals, None, None),
    "window-appears": (t_window_appears, "modal", 2000), "notepad-title": (t_notepad_title, None, None), "restart": (t_restart, None, None),
}


def main() -> int:
    if sys.platform != "win32":
        print("Windows only", file=sys.stderr); return 2
    ap = argparse.ArgumentParser()
    ap.add_argument("--gauntlet", default=os.environ.get("GAUNTLET_EXE"), required=os.environ.get("GAUNTLET_EXE") is None)
    ap.add_argument("--out", required=True)
    ap.add_argument("trials", nargs="*")
    a = ap.parse_args()
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    if "Gauntlet.exe" in subprocess.run(["tasklist", "/FI", "IMAGENAME eq Gauntlet.exe"], capture_output=True, text=True).stdout:
        print("a Gauntlet.exe is already running: close it first", file=sys.stderr); return 2
    failed = 0
    for name in a.trials or list(TRIALS):
        fn, mode, delay = TRIALS[name]
        e = Env(a.gauntlet, out, mode, delay)
        try:
            ok, observed = fn(e)
        except Exception as ex:      # a trial that crashes is a failed trial, and the app is still closed
            ok, observed = False, {"exception": f"{type(ex).__name__}: {str(ex)[:200]}"}
        finally:
            e.close()
        failed += not ok
        print(json.dumps({"trial": name, "ok": ok, "observed": observed}, ensure_ascii=False), flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
