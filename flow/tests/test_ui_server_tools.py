"""UI server tools over a fake backend: the order of effects, the journal, FocusLost, self-check, expect, wait, catalog."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from truestep_pywinauto.ui_server import catalog
from truestep_pywinauto.ui_server.journal import Journal
from truestep_pywinauto.ui_server.model import ToolError
from truestep_pywinauto.ui_server.server import handle
from truestep_pywinauto.ui_server.tools import UiTools
from ui_fakes import FakeBackend, FakeClock, N, sel, step

PROV = {"position": "main.3", "state": "approved"}


class App:
    """A window with a name field and a Save button; a label that can be made to say 'Saved'."""

    def __init__(self, tmp_path, alive=lambda o: True):
        self.clock = FakeClock()
        self.field = N("", "Edit", class_name="Edit1", automation_id="name")
        self.btn = N("Save", "Button", automation_id="save")
        self.label = N("", "Text", automation_id="status")
        self.win = N("App", "Window", [N("", "Pane", [self.field, self.btn, self.label])], process_name="app")
        self.other = N("Other", "Window", pid=500, process_name="other")
        self.be = FakeBackend(self.clock, [self.win, self.other])
        self.be.focus = self.field
        self.be.fg = self.win
        self.be.values[self.field.runtime_id] = ""
        self.be.caret[self.field.runtime_id] = "end"
        self.j = Journal(str(tmp_path), self.clock, owner=lambda: {"pid": 1, "start": "s"}, alive=alive)
        self.tools = UiTools(self.be, self.j, self.clock)
        self.field_sel = sel("App/Name field", step("App", "Window"), path=[step(AutomationId="name")])
        self.btn_sel = sel("App/Save button", step("App", "Window"), path=[step(AutomationId="save")])
        self.screen = sel("App", step("App", "Window"))
        self.counter = 0

    def type_into_field(self):
        """The fake application: keys typed as plain text land in the field."""
        def on_send(keys):
            if self.field.runtime_id in self.be.values and "{" not in keys and "^" not in keys:
                self.be.values[self.field.runtime_id] += keys
        self.be.on_send = on_send

    def cid(self):
        self.counter += 1
        return f"c{self.counter}"

    def send(self, text, ctx=None, **kw):
        return self.tools.call("ui.send_keys", {"text": text, "context": ctx or self.field_sel, "callId": self.cid(), **kw})

    def press(self, **kw):
        return self.tools.call("ui.press_button", {"target": self.btn_sel, "callId": self.cid(), **kw})

    def rows(self):
        try:
            return [json.loads(l) for l in open(self.j.path)]
        except FileNotFoundError:
            return []


@pytest.fixture
def app(tmp_path):
    return App(tmp_path)


def ex_label(name="Saved", within=2000, prov=PROV):
    return {"kind": "elementAppears", "scope": "targetWindow", "match": {"name": name}, "element": None, "withinMs": within,
            **({"provenance": prov} if prov else {})}


def fails(fn, *a, **kw) -> ToolError:
    with pytest.raises(ToolError) as e:
        fn(*a, **kw)
    return e.value


# ------------------------------------------------------------------ send_keys: own check
def test_plain_text_at_caret_end_is_verified_with_hash_and_length_only(app):
    app.type_into_field()
    r = app.send("Yamada")
    v = r["verification"]
    assert v["status"] == "Verified" and v["evidence"]["valueLenAfter"] == 6 and v["evidence"]["valueLenBefore"] == 0
    assert "Yamada" not in json.dumps(r) and "Yamada" not in open(app.j.path).read()
    assert app.be.sent == [("Yamada", 0)]


def test_second_send_appends_and_is_verified(app):
    app.type_into_field()
    app.send("ab")
    assert app.send("cd")["verification"]["status"] == "Verified"
    assert app.be.values[app.field.runtime_id] == "abcd"


@pytest.mark.parametrize("caret,why", [("other", "caret was not at the end"), ("selection", "selection"), (None, "caret cannot be read")])
def test_caret_not_at_end_is_sent_then_unverifiable(app, caret, why):
    app.type_into_field()
    app.be.caret[app.field.runtime_id] = caret
    v = app.send("x")["verification"]
    assert v["status"] == "Unverifiable" and v["reasonCode"] == "Declared" and why in v["reason"]
    assert app.be.sent                                            # sent anyway: the tool does not refuse to send


def test_no_value_pattern_is_unverifiable(app):
    app.type_into_field()
    del app.be.values[app.field.runtime_id]
    v = app.send("x")["verification"]
    assert v["status"] == "Unverifiable" and "Value pattern" in v["reason"] and app.be.sent


def test_special_key_is_translated_sent_and_unverifiable(app):
    r = app.send("a{Tab}{Enter}")
    assert app.be.sent == [("a{TAB}{ENTER}", 0)]
    assert r["verification"]["status"] == "Unverifiable" and "special key" in r["verification"]["reason"]


def test_transforming_field_fails_verification_and_halts(app):
    app.be.on_send = lambda keys: app.be.values.__setitem__(app.field.runtime_id, keys.upper())
    e = fails(app.send, "abc")
    assert e.code == "VerificationFailed" and e.timing == "MaybeAfterEffect"
    assert e.extra["verification"]["evidence"]["valueLenAfter"] == 3 and "ABC" not in json.dumps(e.to_dict())


def test_bad_key_text_sends_nothing_and_writes_no_started(app):
    for bad in ("{Nope}", "{Enter", "{Control}a"):
        e = fails(app.send, bad)
        assert e.code == "InvalidArgument" and e.timing == "BeforeEffect"
    assert app.be.sent == [] and app.rows() == []


# ------------------------------------------------------------------ send_keys: FocusLost
def test_focus_lost_element_strength_sends_nothing(app):
    app.be.focus = app.btn
    e = fails(app.send, "x")
    assert e.code == "FocusLost" and e.timing == "BeforeEffect" and app.be.sent == [] and app.rows() == []


def test_focus_lost_other_process_same_runtime_id_is_refused(app):
    app.be.focus = N("", "Edit", pid=500)
    assert fails(app.send, "x").code == "FocusLost" and app.be.sent == []


def test_screen_strength_checks_foreground_window(app):
    ok = app.send("a{Tab}", ctx=app.screen)
    assert ok["sent"] is True
    app.be.fg = app.other
    e = fails(app.send, "b", ctx=app.screen)
    assert e.code == "FocusLost" and len(app.be.sent) == 1


def test_ambiguous_context_is_not_guessed(app):
    app.win._children.append(N("", "Pane", [N("", "Edit", automation_id="name")]))
    e = fails(app.send, "x")
    assert e.code == "ElementAmbiguous" and app.be.sent == []


# ------------------------------------------------------------------ journal order and at-most-once
def test_started_is_durable_before_the_effect_and_finished_after(app):
    seen = {}
    app.be.on_send = lambda keys: seen.update(rows=[r["ev"] for r in app.rows()])
    app.send("a{Tab}")
    assert seen["rows"] == ["Started"] and [r["ev"] for r in app.rows()] == ["Started", "Finished"]


def test_same_callid_returns_the_recorded_result_without_sending_again(app):
    args = {"text": "a{Tab}", "context": app.field_sel, "callId": "same"}
    r1 = app.tools.call("ui.send_keys", args)
    r2 = app.tools.call("ui.send_keys", args)
    assert r2["replayed"] is True and r2["verification"] == r1["verification"] and len(app.be.sent) == 1
    assert fails(app.tools.call, "ui.send_keys", {**args, "text": "other"}).code == "IdempotencyKeyReused"


def test_exception_in_the_sender_is_outcome_unknown_and_stays_so(app):
    app.be.raise_on["send_keys"] = OSError("boom")
    args = {"text": "x{Tab}", "context": app.field_sel, "callId": "k"}
    e = fails(app.tools.call, "ui.send_keys", args)
    assert e.code == "OutcomeUnknown" and e.timing == "MaybeAfterEffect"
    del app.be.raise_on["send_keys"]
    e2 = fails(app.tools.call, "ui.send_keys", args)
    assert e2.code == "OutcomeUnknown" and e2.extra["replayed"] and app.be.sent == []     # never sent a second time


def test_restart_with_started_only_and_dead_owner_is_outcome_unknown(tmp_path):
    a = App(tmp_path)
    args = {"text": "x{Tab}", "context": a.field_sel, "callId": "z"}
    a.be.on_send = lambda keys: (_ for _ in ()).throw(KeyboardInterrupt())      # the process dies in the middle of the send
    with pytest.raises(KeyboardInterrupt):
        a.tools.call("ui.send_keys", args)
    assert [r["ev"] for r in a.rows()] == ["Started"]
    restarted = App(tmp_path, alive=lambda o: False)
    e = fails(restarted.tools.call, "ui.send_keys", args)
    assert e.code == "OutcomeUnknown" and restarted.be.sent == []
    live = App(tmp_path, alive=lambda o: True)
    # (the Unknown row was written by the previous attempt, so it stays unknown for a live process, too)
    assert fails(live.tools.call, "ui.send_keys", args).code == "OutcomeUnknown"


def test_started_only_with_live_owner_is_in_flight(tmp_path):
    a = App(tmp_path)
    args = {"text": "x{Tab}", "context": a.field_sel, "callId": "z"}
    a.be.on_send = lambda keys: (_ for _ in ()).throw(KeyboardInterrupt())
    with pytest.raises(KeyboardInterrupt):
        a.tools.call("ui.send_keys", args)
    assert fails(App(tmp_path).tools.call, "ui.send_keys", args).code == "InFlight"


# ------------------------------------------------------------------ press / click and expect
def click_saves(app, after=0.3, name="Saved"):
    app.be.on_click = lambda n: app.clock.at(app.clock.now() + after, lambda: setattr(app.label, "name", name))


def test_press_without_expect_is_unverifiable_no_validated_expect(app):
    r = app.press()
    assert r["pressed"] is True and r["verification"]["reasonCode"] == "NoValidatedExpect"
    assert app.be.clicked and not app.be.invoked


def test_press_with_approved_expect_is_verified_and_pre_is_journaled(app):
    click_saves(app)
    r = app.press(expect=ex_label())
    v = r["verification"]
    assert v["status"] == "Verified" and v["evidence"]["provenance"] == PROV
    assert app.rows()[0]["pre"]["expect"] == {"kind": "elementAppears", "present": False}


def test_press_expect_already_true_is_unverifiable_but_the_press_happened(app):
    app.label.name = "Saved"
    r = app.press(expect=ex_label())
    assert r["verification"]["reasonCode"] == "ExpectAlreadyTrue" and app.be.clicked
    assert app.rows()[0]["pre"]["expect"]["present"] is True


def test_press_unattested_expect_is_unverifiable_even_when_observed(app):
    click_saves(app)
    v = app.press(expect=ex_label(prov=None))["verification"]
    assert v["reasonCode"] == "NoValidatedExpect" and v["evidence"]["expectState"] == "unattested" and v["evidence"]["observed"]


def test_press_expect_not_observed_is_verification_failed_and_halts(app):
    e = fails(app.press, expect=ex_label(within=500))
    assert e.code == "VerificationFailed" and e.timing == "MaybeAfterEffect" and app.be.clicked
    assert app.rows()[-1]["ev"] == "Finished" and "error" in app.rows()[-1]


def test_press_expect_late_but_inside_window(app):
    click_saves(app, after=1.9)
    assert app.press(expect=ex_label(within=2000))["verification"]["status"] == "Verified"


def test_window_title_change_verifies_with_self_evidence(app):
    app.be.on_click = lambda n: app.clock.at(app.clock.now() + 0.05, lambda: setattr(app.win, "name", "*App"))
    app.win.name = "App"
    v = app.press(expect=ex_label("*App"))["verification"]
    assert v["status"] == "Verified" and v["evidence"]["self"] is True


def test_window_appears_confirm_dialog(app):
    app.be.on_click = lambda n: app.clock.at(app.clock.now() + 0.1, lambda: app.be.windows.append(N("Confirm", "Window")))
    ex = {"kind": "windowAppears", "match": {"title": "Confirm"}, "withinMs": 1000, "provenance": PROV}
    assert app.press(expect=ex)["verification"]["status"] == "Verified"


def test_window_appears_matches_the_title_exactly(app):
    """ui.md 7.2: no substring form in v0; a longer title does not confirm the call."""
    app.be.on_click = lambda n: app.clock.at(app.clock.now() + 0.1, lambda: app.be.windows.append(N("Confirm the save", "Window")))
    ex = {"kind": "windowAppears", "match": {"title": "Confirm"}, "withinMs": 500, "provenance": PROV}
    assert fails(app.press, expect=ex).code == "VerificationFailed"


def test_simulate_uses_invoke_and_skips_the_foreground_check(app):
    app.be.fg = app.other
    r = app.press(simulate=True)
    assert r["pressed"] and app.be.invoked and not app.be.clicked


def test_real_click_requires_the_targets_process_in_front(app):
    app.be.fg = app.other
    e = fails(app.press)
    assert e.code == "FocusLost" and not app.be.clicked and app.rows() == []


def test_click_element_is_a_real_click(app):
    r = app.tools.call("ui.click_element", {"target": app.btn_sel, "callId": "q"})
    assert r["clicked"] and app.be.clicked
    app.be.fg = app.other
    assert fails(app.tools.call, "ui.click_element", {"target": app.btn_sel, "callId": "q2"}).code == "FocusLost"


def test_disabled_target_and_exceptions_while_searching(app):
    app.btn.enabled = False
    assert fails(app.press).code == "ElementDisabled" and not app.be.clicked
    app.btn.enabled = True
    app.be.raise_on["top_windows"] = RuntimeError("COM error")
    e = fails(app.press)
    assert e.code == "InternalError" and e.code != "ElementNotFound" and not app.be.clicked


def test_click_exception_is_outcome_unknown(app):
    app.be.raise_on["click"] = OSError("x")
    assert fails(app.press).code == "OutcomeUnknown"


def test_press_with_declared_expect_kind_check(app):
    e = fails(app.press, expect={"kind": "titleBecomes", "withinMs": 5})
    assert e.code == "InvalidArgument" and app.rows() == [] and not app.be.clicked
    e = fails(app.press, expect={**ex_label(), "element": "Other/ref"})
    assert e.code == "InvalidArgument" and not app.be.clicked


def test_control_type_mismatch_is_evidence_not_failure(app):
    s = sel("App/Save button", step("App", "Window"), path=[step(AutomationId="save", ct="Edit")])
    v = app.tools.call("ui.press_button", {"target": s, "callId": "m"})["verification"]
    assert v["evidence"]["controlTypeMismatch"] is True


# ------------------------------------------------------------------ the self-check x expect table, end to end
def test_special_key_send_is_verified_by_the_expect(app):
    app.be.on_send = lambda keys: app.clock.at(app.clock.now() + 0.1, lambda: setattr(app.win, "name", "*App"))
    v = app.send("Hello{Enter}world", expect=ex_label("*App"))["verification"]
    assert v["status"] == "Verified" and v["evidence"]["selfCheck"]["reasonCode"] == "Declared"


def test_own_verified_expect_already_true_is_unverifiable_with_self_check_noted(app):
    app.type_into_field()
    app.label.name = "Saved"
    v = app.send("abc", expect=ex_label())["verification"]
    assert v["status"] == "Unverifiable" and v["reasonCode"] == "ExpectAlreadyTrue" and v["evidence"]["selfCheck"] == "Verified"


def test_own_verified_expect_failed_is_failed(app):
    app.type_into_field()
    e = fails(app.send, "abc", expect=ex_label(within=300))
    assert e.code == "VerificationFailed"


def test_own_failed_beats_a_verified_expect(app):
    app.be.on_send = lambda keys: (app.be.values.__setitem__(app.field.runtime_id, "zzz"),
                                   app.clock.at(app.clock.now() + 0.05, lambda: setattr(app.label, "name", "Saved")))
    e = fails(app.send, "abc", expect=ex_label())
    assert e.code == "VerificationFailed" and e.extra["verification"]["evidence"]["expect"] == "Verified"


def test_value_equals_on_another_element_with_the_text_argument(app):
    app.be.values[app.label.runtime_id] = ""
    app.be.on_send = lambda keys: app.clock.at(app.clock.now() + 0.1, lambda: app.be.values.__setitem__(app.label.runtime_id, "abc{Tab}"))
    lab = sel("App/Echo", step("App", "Window"), path=[step(AutomationId="status")])
    ex = {"kind": "valueEquals", "element": lab, "value": {"arg": "text"}, "withinMs": 1000, "provenance": PROV}
    v = app.send("abc{Tab}", expect=ex)["verification"]
    assert v["status"] == "Verified" and "abc" not in json.dumps(v)


# ------------------------------------------------------------------ wait_element
def wait(app, timeout, target=None):
    return app.tools.call("ui.wait_element", {"target": target or app.btn_sel, "timeoutMs": timeout})


def late_sel(app):
    return sel("App/Late", step("App", "Window"), path=[step(AutomationId="late")])


def test_wait_finds_after_a_while_and_declares_unverifiable(app):
    app.clock.at(0.45, lambda: app.win._children[0]._children.append(N("", "Button", automation_id="late")))
    r = wait(app, 5000, late_sel(app))
    assert r["found"] and r["polls"] >= 2 and r["verification"]["reasonCode"] == "Declared" and r["verification"]["status"] == "Unverifiable"
    assert 400 <= r["waitedMs"] <= 700


def test_wait_timeout_overshoots_by_at_most_one_probe(app):
    app.be.probe_cost = 0.4                                     # a probe takes 0.4 s (two searches: window and step)
    e = fails(wait, app, 2000, late_sel(app))
    assert e.code == "ElementWaitTimeout" and e.timing == "BeforeEffect"
    waited = app.clock.now() * 1000
    assert 2000 <= waited <= 2000 + 1000                        # one probe is two 0.4 s searches here


def test_wait_ambiguity_is_raised_not_waited_out(app):
    app.win._children.append(N("Save", "Button", automation_id="save"))
    assert fails(wait, app, 5000).code == "ElementAmbiguous" and app.clock.now() < 1


def test_wait_unexpected_exception_is_internal_error(app):
    app.be.raise_on["top_windows"] = RuntimeError("COM")
    assert fails(wait, app, 1000).code == "InternalError"


def test_wait_has_no_journal(app):
    wait(app, 100)
    assert app.rows() == []


def test_wait_polls_at_the_declared_interval(app):
    e = fails(wait, app, 1000, late_sel(app))
    assert e.extra["polls"] in (1000 // catalog.POLL["intervalMs"] + 1, 1000 // catalog.POLL["intervalMs"] + 2)


# ------------------------------------------------------------------ focus_element
def test_focus_element_verified_by_rereading_the_focus(app):
    app.be.focus = app.btn
    r = app.tools.call("ui.focus_element", {"target": app.field_sel})
    assert r["verification"]["status"] == "Verified" and app.be.focus is app.field


def test_focus_element_not_taken_is_verification_failed(app):
    app.be.set_focus = lambda n: None
    app.be.focus = app.btn
    assert fails(app.tools.call, "ui.focus_element", {"target": app.field_sel}).code == "VerificationFailed"


# ------------------------------------------------------------------ dispatch and the reply
def test_unknown_tool_unknown_and_missing_arguments(app):
    assert fails(app.tools.call, "ui.nope", {}).code == "InvalidArgument"
    assert fails(app.tools.call, "ui.send_keys", {"text": "a", "context": app.field_sel}).code == "InvalidArgument"          # no callId
    assert fails(app.tools.call, "ui.press_button", {"target": app.btn_sel, "callId": "x", "extra": 1}).code == "InvalidArgument"
    assert fails(app.tools.call, "ui.wait_element", {"target": app.btn_sel, "timeoutMs": -1}).code == "InvalidArgument"


def test_handle_maps_errors_and_unexpected_exceptions(app):
    err, p = handle(app.tools, "ui.send_keys", {"text": "{Bad}", "context": app.field_sel, "callId": "h"})
    assert err and p["code"] == "InvalidArgument" and p["timing"] == "BeforeEffect"
    app.tools.call = lambda n, a: (_ for _ in ()).throw(ValueError("x"))
    err, p = handle(app.tools, "ui.wait_element", {})
    assert err and p["code"] == "InternalError" and p["timing"] == "MaybeAfterEffect"


# ------------------------------------------------------------------ catalog
SPEC = Path(__file__).resolve().parents[1] / "spec"


def test_catalog_validates_and_declares_poll_and_kinds():
    cat = catalog.build()
    schema = json.loads((SPEC / "schema" / "catalog.schema.json").read_text(encoding="utf-8"))
    errs = list(Draft202012Validator(schema).iter_errors(cat))
    assert not errs, errs[0].message
    acts = {a["id"]: a for a in cat["actions"]}
    assert set(acts) == {"ui.focus_element", "ui.send_keys", "ui.wait_element", "ui.press_button", "ui.click_element",
                         "ui.run_application", "ui.get_window", "ui.close_window", "ui.set_text"}
    w = acts["ui.wait_element"]
    assert w["poll"] == {"intervalMs": catalog.POLL["intervalMs"], "probeMaxMs": catalog.POLL["probeMaxMs"]}
    assert w["safety"] == {"effect": "ReadOnly", "idempotent": True} and not w["requiresCallId"]
    assert w["verification"]["verifiable"] is False
    for t in ("ui.send_keys", "ui.press_button", "ui.click_element", "ui.set_text"):
        assert acts[t]["requiresCallId"] and acts[t]["expectKinds"] == catalog.EXPECT_KINDS and not acts[t]["verification"]["originalProvesNotApplied"]
        assert "expect" in acts[t]["inputSchema"]["properties"]
    assert "expectKinds" not in acts["ui.wait_element"] and acts["ui.send_keys"]["implicitTarget"] is True
    for a in acts.values():                                   # requiresCallId iff the worst case is not idempotent
        assert a["requiresCallId"] == (not a["safety"]["idempotent"])


def test_all_modules_import_without_a_platform_library():
    # 別のプロセスで調べる(同じ pytest の中で他のテストが pywinauto を先に読んでいても影響しない)
    import subprocess
    code = ("import importlib, sys\n"
            "for m in ('uia_backend', 'server', 'tools', 'catalog', 'journal'):\n"
            "    importlib.import_module('truestep_pywinauto.ui_server.' + m)\n"
            "assert 'pywinauto' not in sys.modules\n")
    subprocess.run([sys.executable, "-c", code], check=True, timeout=120)


def test_uia_backend_refuses_to_start_off_windows():
    from truestep_pywinauto.ui_server.uia_backend import UiaBackend
    if sys.platform != "win32":
        with pytest.raises(RuntimeError):
            UiaBackend()


def test_packaged_data_tables_equal_the_spec_tables():
    from truestep_pywinauto.ui_server.data import load_table
    for n in ("pad-keys.json", "pad-element-tags.json"):
        assert load_table(n) == json.loads((SPEC / "data" / n).read_text(encoding="utf-8"))


def test_self_check_compares_the_typed_text_not_the_notation(app):
    """`{{}` and `{}}` are one brace each: the field shows `l{m}n`, and that is what the read-back must expect."""
    def on_send(keys):                       # the platform sender: `{{}` types `{`, `{}}` types `}`
        app.be.values[app.field.runtime_id] += keys.replace("{{}", "{").replace("{}}", "}")
    app.be.on_send = on_send
    r = app.send("l{{}m{}}n")
    assert r["verification"]["status"] == "Verified"
    assert app.be.values[app.field.runtime_id] == "l{m}n"


# --- FI26: Invoke that does not return (modal dialog), and windows that come and go between polls ------------------------

def test_invoke_that_blocks_on_a_modal_is_decided_by_the_expect(app, monkeypatch):
    import threading
    monkeypatch.setattr("truestep_pywinauto.ui_server.tools.INVOKE_WAIT_MS", 100)
    release = threading.Event()

    def blocking_invoke(node):
        app.be.windows.append(N("Confirm", "Window"))          # the handler opened the dialog ...
        release.wait(5)                                         # ... and Invoke does not return until it is closed
    app.be.invoke = blocking_invoke
    ex = {"kind": "windowAppears", "match": {"title": "Confirm"}, "withinMs": 1000, "provenance": PROV}
    try:
        v = app.press(simulate=True, expect=ex)["verification"]
    finally:
        release.set()
    assert v["status"] == "Verified" and v["evidence"]["windowAppeared"]


def test_invoke_that_blocks_without_expect_is_unverifiable_not_unknown(app, monkeypatch):
    import threading
    monkeypatch.setattr("truestep_pywinauto.ui_server.tools.INVOKE_WAIT_MS", 50)
    release = threading.Event()
    app.be.invoke = lambda n: release.wait(5)
    try:
        v = app.press(simulate=True)["verification"]
    finally:
        release.set()
    assert v["status"] == "Unverifiable" and v["evidence"]["invokePending"] is True


def test_invoke_that_raises_quickly_is_still_outcome_unknown(app):
    app.be.raise_on["invoke"] = RuntimeError("boom")
    assert fails(app.press, simulate=True).code == "OutcomeUnknown"


class _Watch:
    def __init__(self):
        self.seen, self.closed = [], False

    def titles(self):
        return list(self.seen)

    def close(self):
        self.closed = True


def test_window_that_came_and_went_is_seen_through_the_watch(app):
    """The dialog is answered before any poll: windows_of never lists it, the event watch does."""
    w = _Watch()
    app.be.watch_windows = lambda pid: w
    app.be.on_click = lambda n: w.seen.append("Confirm")
    ex = {"kind": "windowAppears", "match": {"title": "Confirm"}, "withinMs": 500, "provenance": PROV}
    v = app.press(expect=ex)["verification"]
    assert v["status"] == "Verified" and v["evidence"]["viaEvent"] and w.closed


def test_watch_does_not_confirm_another_title_and_is_closed_on_failure(app):
    w = _Watch()
    app.be.watch_windows = lambda pid: w
    app.be.on_click = lambda n: w.seen.append("Other title")
    ex = {"kind": "windowAppears", "match": {"title": "Confirm"}, "withinMs": 300, "provenance": PROV}
    assert fails(app.press, expect=ex).code == "VerificationFailed" and w.closed


def test_watch_is_closed_when_the_effect_raises(app):
    w = _Watch()
    app.be.watch_windows = lambda pid: w
    app.be.raise_on["click"] = RuntimeError("x")
    ex = {"kind": "windowAppears", "match": {"title": "Confirm"}, "withinMs": 300, "provenance": PROV}
    assert fails(app.press, expect=ex).code == "OutcomeUnknown" and w.closed
