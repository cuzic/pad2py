"""UI server: key parsing, selector matching, the combination table, expect/Pre, journal (pure, no platform library)."""
from __future__ import annotations

import json
import os

import pytest

from truestep_pywinauto.ui_server import keys as K
from truestep_pywinauto.ui_server.combine import combine
from truestep_pywinauto.ui_server.data import load_table
from truestep_pywinauto.ui_server.expect import bind, capture_pre, parse_expect, verdict
from truestep_pywinauto.ui_server.journal import Journal, Replay
from truestep_pywinauto.ui_server.model import ToolError
from truestep_pywinauto.ui_server.selectors import resolve, validate_selector
from ui_fakes import FakeBackend, FakeClock, N, sel, step


def err(fn, *a, **kw) -> ToolError:
    with pytest.raises(ToolError) as e:
        fn(*a, **kw)
    return e.value


# ------------------------------------------------------------------ keys
def test_plain_text_and_keys():
    t = K.parse("Hi{Enter}x{TAB}")
    assert [type(x).__name__ for x in t] == ["Char", "Char", "Key", "Char", "Key"]
    assert K.translate(t) == "Hi{ENTER}x{TAB}"
    assert K.is_plain(K.parse("Hello world")) and not K.is_plain(t)
    assert K.is_plain(K.parse("")) and not K.is_plain(K.parse("a\tb")) and not K.is_plain(K.parse("a\nb"))


def test_names_case_insensitive_and_aliases():
    assert K.parse("{eNtEr}") == K.parse("{Enter}")
    assert K.translate(K.parse("{Escape}{PageDown}{F5}")) == "{ESC}{PGDN}{F5}"
    assert K.parse("{Ctrl}(a)") == K.parse("{Control}(a)")


def test_literal_braces_and_sender_specials():
    t = K.parse("{{}a{}}")
    assert [x.ch for x in t] == ["{", "a", "}"] and K.is_plain(t)
    assert K.translate(K.parse("1+2=(3)^%~")) == "1{+}2={(}3{)}{^}{%}{~}"


def test_modifier_groups():
    t = K.parse("{Control}(a){Shift}({Tab}x)")
    assert K.translate(t) == "^(a)+({TAB}x)"
    assert K.translate(K.parse("{Win}(r)")) == "{VK_LWIN down}r{VK_LWIN up}"
    assert K.translate(K.parse("{Control}({A})")) == "^(A)"        # single character token inside a group
    assert not K.is_plain(t)


@pytest.mark.parametrize("text", ["{Nope}", "{Enter", "{Control}a", "{Control}", "{Control}(a", "{}", "{A}", "{Enter}{Bogus}x"])
def test_bad_key_text_is_invalid_argument_before_effect(text):
    e = err(K.parse, text)
    assert e.code == "InvalidArgument" and e.timing == "BeforeEffect"


def test_moves_focus_flags():
    assert K.moves_focus(K.parse("a{Tab}")) and K.moves_focus(K.parse("{Enter}")) and K.moves_focus(K.parse("{F6}"))
    assert K.moves_focus(K.parse("{Alt}(f)")) and not K.moves_focus(K.parse("{Control}(a){Home}"))


def test_every_table_name_parses():
    for e in load_table("pad-keys.json")["keys"]:
        for n in e["names"]:
            text = "{%s}(x)" % n if e["category"] == "modifier" else "{%s}" % n
            assert K.translate(K.parse(text.upper()))      # case-insensitive and translatable


# ------------------------------------------------------------------ selectors
def tree():
    save1 = N("Save", "Button", automation_id="b1")
    save2 = N("Save", "Button", automation_id="b2")
    edit = N("", "Edit", class_name="WinForms.EDIT.1")
    pane = N("", "Pane", [save1, save2, edit], class_name="Pane1")
    win = N("Gauntlet", "Window", [pane], process_name="Gauntlet")
    return win, pane, save1, save2, edit


def test_resolve_unique_and_operators():
    win, pane, s1, s2, edit = tree()
    be = FakeBackend(FakeClock(), [win])
    t = sel("G/Edit", step("Gauntlet", "Window"), path=[step(ClassName="Pane1"), {"match": {"ClassName": {"startsWith": "WinForms"}}}])
    assert resolve(be, t).node is edit
    t2 = sel("G/B2", step("Gauntlet"), path=[{"match": {"AutomationId": {"endsWith": "2"}}}])
    assert resolve(be, t2).node is s2
    t3 = sel("G/c", {"match": {"Name": {"contains": "aunt"}, "ProcessName": {"eq": "GAUNTLET"}}}, path=[{"match": {"Name": {"ne": "Save"}, "ClassName": {"eq": "Pane1"}}}])
    assert resolve(be, t3).node is pane


def test_ambiguous_is_an_error_not_first_match():
    win, *_ = tree()
    be = FakeBackend(FakeClock(), [win])
    e = err(resolve, be, sel("G/Save", step("Gauntlet"), path=[step("Save")]))
    assert e.code == "ElementAmbiguous" and e.timing == "BeforeEffect"


def test_index_selects_in_tree_order():
    win, pane, s1, s2, _ = tree()
    be = FakeBackend(FakeClock(), [win])
    assert resolve(be, sel("G/Save", step("Gauntlet"), path=[step("Save", index=1)])).node is s2
    assert resolve(be, sel("G/Save", step("Gauntlet"), path=[step("Save", index=0)])).node is s1
    assert err(resolve, be, sel("G/Save", step("Gauntlet"), path=[step("Save", index=2)])).code == "ElementNotFound"


def nested_panes():
    """The shape of a WinForms form: a pane of class P holding the fields and, inside it, a pane of the same class P holding the buttons."""
    edit = N("", "Edit", automation_id="txtCustomer")
    save = N("Save", "Button", automation_id="btnSave")
    inner = N("", "Pane", [save], class_name="P")
    outer = N("", "Pane", [edit, inner], class_name="P")
    return N("Orders", "Window", [outer], process_name="app"), outer, inner, edit, save


def test_a_step_may_match_several_panes_when_the_whole_path_leads_to_one_element():
    win, outer, inner, edit, save = nested_panes()
    be = FakeBackend(FakeClock(), [win])
    assert resolve(be, sel("O/e", step("Orders"), path=[step(ClassName="P"), step(AutomationId="txtCustomer")])).node is edit
    assert resolve(be, sel("O/s", step("Orders"), path=[step(ClassName="P"), step(ClassName="P"), step(AutomationId="btnSave")])).node is save
    assert resolve(be, sel("O/s", step("Orders"), path=[step(ClassName="P"), step(AutomationId="btnSave")])).node is save   # reached through both panes: one element


def test_two_distinct_elements_at_the_end_are_still_ambiguous_and_index_picks():
    a, b = N("Save", "Button", automation_id="x"), N("Save", "Button", automation_id="y")
    p1, p2 = N("", "Pane", [a], class_name="P"), N("", "Pane", [b], class_name="P")
    be = FakeBackend(FakeClock(), [N("W", "Window", [p1, p2])])
    assert err(resolve, be, sel("W/s", step("W"), path=[step(ClassName="P"), step("Save")])).code == "ElementAmbiguous"
    assert resolve(be, sel("W/s", step("W"), path=[step(ClassName="P"), step("Save", index=1)])).node is b
    assert err(resolve, be, sel("W/s", step("W"), path=[step(ClassName="P"), step("Nothing")])).code == "ElementNotFound"


def test_window_ambiguity_and_not_found():
    be = FakeBackend(FakeClock(), [N("App", "Window"), N("App", "Window")])
    assert err(resolve, be, sel("A", step("App"))).code == "ElementAmbiguous"
    assert err(resolve, be, sel("A", step("Other"))).code == "ElementNotFound"


def test_control_type_is_a_hint_only():
    win, pane, s1, s2, edit = tree()
    be = FakeBackend(FakeClock(), [win])
    ok = resolve(be, sel("G/e", step("Gauntlet", "Window"), path=[step(ClassName="WinForms.EDIT.1", ct="Document")]))
    assert ok.node is edit and ok.mismatches == []                      # tag 'document' is known to match Edit
    bad = resolve(be, sel("G/e", step("Gauntlet", "Window"), path=[step(ClassName="WinForms.EDIT.1", ct="Button")]))
    assert bad.node is edit and bad.mismatches == [{"expected": "Button", "actual": "Edit"}]


@pytest.mark.parametrize("s", [
    {"ref": "a", "window": []}, {"ref": "a", "window": [{"match": {"Foo": {"eq": "x"}}}]},
    {"ref": "a", "window": [{"match": {"Name": {"like": "x"}}}]}, {"ref": "a", "window": [{"match": {"Name": {"eq": "x"}}, "index": -1}]},
    {"ref": "a", "window": [{"match": {"Name": {"eq": "x"}}}], "path": [{"match": {"ProcessName": {"eq": "x"}}}]},
    {"window": [{"match": {"Name": {"eq": "x"}}}]},
])
def test_validate_selector_rejects(s):
    assert err(validate_selector, s).code == "InvalidArgument"


# ------------------------------------------------------------------ combination table
V = {"status": "Verified", "evidence": {"x": 1}}
VF = {"status": "VerificationFailed", "evidence": {"y": 2}}
UE = {"status": "Unverifiable", "reasonCode": "ExpectAlreadyTrue", "reason": "r"}
UO = {"status": "Unverifiable", "reasonCode": "Declared", "reason": "own"}
NV = {"status": "Unverifiable", "reasonCode": "NoValidatedExpect", "reason": "own"}


@pytest.mark.parametrize("own,exp,status,code", [
    (V, V, "Verified", None), (V, VF, "VerificationFailed", None), (V, UE, "Unverifiable", "ExpectAlreadyTrue"), (V, None, "Verified", None),
    (UO, V, "Verified", None), (UO, VF, "VerificationFailed", None), (UO, UE, "Unverifiable", "ExpectAlreadyTrue"), (UO, None, "Unverifiable", "Declared"),
    (NV, None, "Unverifiable", "NoValidatedExpect"), (NV, V, "Verified", None),
    (VF, V, "VerificationFailed", None), (VF, VF, "VerificationFailed", None), (VF, UE, "VerificationFailed", None), (VF, None, "VerificationFailed", None),
])
def test_combination_table(own, exp, status, code):
    r = combine(own, exp)
    assert r["status"] == status and r.get("reasonCode") == code


def test_combination_evidence_notes():
    assert combine(V, UE)["evidence"]["selfCheck"] == "Verified"          # an own Verified is not hidden by a weaker expect
    assert combine(UO, V)["evidence"]["selfCheck"]["reasonCode"] == "Declared"
    assert combine(V, V)["evidence"] == {"x": 1}


# ------------------------------------------------------------------ expect and Pre
PROV = {"position": "main.3", "state": "approved"}


def ex_el(name="Saved", within=1000, prov=PROV, **kw):
    return {"kind": "elementAppears", "scope": "targetWindow", "match": {"name": name}, "element": None, "withinMs": within,
            **({"provenance": prov} if prov else {}), **kw}


def setup_expect():
    label = N("", "Text", automation_id="lbl")
    win = N("Doc", "Window", [label])
    clock = FakeClock()
    return clock, FakeBackend(clock, [win]), win, label


def run_verdict(expect, be, win, clock, el=None, args=None):
    ex = parse_expect(expect, ["elementAppears", "windowAppears", "valueEquals"], "G/Btn", args or {})
    b = bind(ex, be, win, el)
    pre = capture_pre(b, be)
    return b, pre, ex


def test_appears_is_relative_to_pre():
    clock, be, win, label = setup_expect()
    b, pre, _ = run_verdict(ex_el(), be, win, clock)
    assert pre["present"] is False
    clock.at(0.3, lambda: setattr(label, "name", "Saved"))
    v = verdict(b, pre, be, clock)
    assert v["status"] == "Verified" and v["evidence"]["provenance"] == PROV and v["evidence"]["automationId"] == "lbl"


def test_already_true_in_pre_is_unverifiable():
    clock, be, win, label = setup_expect()
    label.name = "Saved"
    b, pre, _ = run_verdict(ex_el(), be, win, clock)
    assert pre["present"] is True
    v = verdict(b, pre, be, clock)
    assert v["status"] == "Unverifiable" and v["reasonCode"] == "ExpectAlreadyTrue"


def test_window_itself_counts_title_change():
    clock, be, win, label = setup_expect()
    b, pre, _ = run_verdict(ex_el("*Doc"), be, win, clock)
    clock.at(0.1, lambda: setattr(win, "name", "*Doc"))
    v = verdict(b, pre, be, clock)
    assert v["status"] == "Verified" and v["evidence"]["self"] is True


def test_not_observed_within_window_fails():
    clock, be, win, _ = setup_expect()
    b, pre, _ = run_verdict(ex_el(within=500), be, win, clock)
    v = verdict(b, pre, be, clock)
    assert v["status"] == "VerificationFailed" and v["evidence"]["waitedMs"] >= 500


def test_late_inside_window_verified_late_outside_failed():
    for at, want in ((0.9, "Verified"), (1.2, "VerificationFailed")):
        clock, be, win, label = setup_expect()
        b, pre, _ = run_verdict(ex_el(within=1000), be, win, clock)
        clock.at(at, lambda: setattr(label, "name", "Saved"))
        assert verdict(b, pre, be, clock)["status"] == want


def test_unattested_expect_is_observed_but_unverifiable():
    clock, be, win, label = setup_expect()
    for prov in (None, {"position": "p", "state": "proposed"}):
        b, pre, _ = run_verdict(ex_el(prov=prov), be, win, clock)
        label.name = "Saved"
        v = verdict(b, pre, be, clock)
        label.name = ""
        assert v["reasonCode"] == "NoValidatedExpect" and v["evidence"]["expectState"] == "unattested" and v["evidence"]["observed"] is True


def test_window_appears_uses_the_set_of_the_same_process():
    clock, be, win, _ = setup_expect()
    other_proc = N("Confirm", "Window", pid=999)
    be.windows.append(other_proc)                                 # a window of another process never counts
    ex = {"kind": "windowAppears", "match": {"title": "Confirm"}, "withinMs": 1000, "provenance": PROV}
    b, pre, _ = run_verdict(ex, be, win, clock)
    assert len(pre["windows"]) == 1
    clock.at(0.2, lambda: be.windows.append(N("Confirm", "Window")))
    assert verdict(b, pre, be, clock)["status"] == "Verified"
    # a window with that title that was already there does not count, a new one does
    clock2, be2, win2, _ = setup_expect()
    be2.windows.append(N("Confirm", "Window"))
    b2, pre2, _ = run_verdict(ex, be2, win2, clock2)
    assert verdict(b2, pre2, be2, clock2)["status"] == "VerificationFailed"


def test_value_equals_against_the_call_argument():
    clock, be, win, label = setup_expect()
    field = N("", "Edit"); win._children.append(field)
    be.values[field.runtime_id] = ""
    ex = {"kind": "valueEquals", "element": "G/Btn", "value": {"arg": "text"}, "withinMs": 1000, "provenance": PROV}
    b, pre, _ = run_verdict(ex, be, win, clock, el=field, args={"text": "abc"})
    assert pre["holds"] is False
    clock.at(0.2, lambda: be.values.__setitem__(field.runtime_id, "abc"))
    v = verdict(b, pre, be, clock)
    assert v["status"] == "Verified" and "abc" not in json.dumps(v)
    be.values[field.runtime_id] = "abc"
    b3, pre3, _ = run_verdict(ex, be, win, clock, el=field, args={"text": "abc"})
    assert verdict(b3, pre3, be, clock)["reasonCode"] == "ExpectAlreadyTrue"


def test_observer_failure_is_unverifiable_not_failed():
    clock, be, win, _ = setup_expect()
    b, pre, _ = run_verdict(ex_el(), be, win, clock)
    be.find_named = lambda top, name: (_ for _ in ()).throw(RuntimeError("uia gone"))
    v = verdict(b, pre, be, clock)
    assert v["status"] == "Unverifiable" and v["reasonCode"] == "ObserverFailed"


@pytest.mark.parametrize("ex,args", [
    ({"kind": "elementAppears", "scope": "targetWindow", "match": {"name": "x"}, "withinMs": 5, "absentBefore": True}, {}),  # no 'absent' flag
    ({"kind": "elementAppears", "scope": "window", "match": {"name": "x"}, "withinMs": 5}, {}),
    ({"kind": "elementAppears", "scope": "targetWindow", "match": {"name": "x"}, "withinMs": 0}, {}),
    ({"kind": "elementAppears", "scope": "targetWindow", "match": {"name": "x"}, "withinMs": 5, "element": "Other/ref"}, {}),
    ({"kind": "windowAppears", "match": {"name": "x"}, "withinMs": 5}, {}),
    ({"kind": "valueEquals", "element": "G/Btn", "value": {"arg": "missing"}, "withinMs": 5}, {"text": "a"}),
    ({"kind": "valueEquals", "value": {"arg": "text"}, "withinMs": 5}, {"text": "a"}),
    ({"kind": "titleBecomes", "withinMs": 5}, {}),
    ("not an object", {}),
])
def test_bad_expect_is_invalid_argument(ex, args):
    assert err(parse_expect, ex, ["elementAppears", "windowAppears", "valueEquals"], "G/Btn", args).code == "InvalidArgument"


def test_kind_not_declared_by_the_tool_is_refused():
    e = err(parse_expect, ex_el(), ["windowAppears"], "G/Btn", {})
    assert e.code == "InvalidArgument"


# ------------------------------------------------------------------ journal
def mkj(tmp_path, alive=lambda o: True, pid=1):
    return Journal(str(tmp_path), FakeClock(), owner=lambda: {"pid": pid, "start": "s"}, alive=alive)


def test_started_then_finished_and_replay(tmp_path):
    j = mkj(tmp_path)
    c = j.begin("ui.press_button", {"callId": "c1", "target": {"ref": "a"}})
    c.started({"expect": None})
    rows = [json.loads(l) for l in open(j.path)]
    assert [r["ev"] for r in rows] == ["Started"] and rows[0]["pre"] == {"expect": None}
    c.finished(result={"pressed": True})
    with pytest.raises(Replay) as r:
        j.begin("ui.press_button", {"callId": "c1", "target": {"ref": "a"}})
    assert r.value.row["result"] == {"pressed": True}


def test_same_callid_other_arguments(tmp_path):
    j = mkj(tmp_path)
    j.begin("ui.send_keys", {"callId": "c1", "text": "a"}).started(None)
    assert err(j.begin, "ui.send_keys", {"callId": "c1", "text": "b"}).code == "IdempotencyKeyReused"


def test_started_only_live_owner_is_in_flight_dead_owner_is_outcome_unknown(tmp_path):
    j = mkj(tmp_path, pid=7)
    j.begin("ui.send_keys", {"callId": "c1", "text": "a"}).started(None)
    e = err(j.begin, "ui.send_keys", {"callId": "c1", "text": "a"})
    assert e.code == "InFlight" and e.timing == "BeforeEffect"
    dead = mkj(tmp_path, alive=lambda o: False, pid=8)
    e = err(dead.begin, "ui.send_keys", {"callId": "c1", "text": "a"})
    assert e.code == "OutcomeUnknown" and e.timing == "MaybeAfterEffect"
    assert err(dead.begin, "ui.send_keys", {"callId": "c1", "text": "a"}).code == "OutcomeUnknown"   # and it stays unknown


def test_journal_holds_no_argument_values(tmp_path):
    j = mkj(tmp_path)
    c = j.begin("ui.send_keys", {"callId": "c1", "text": "SECRET-TEXT"})
    c.started(None); c.finished(result={"sent": True})
    assert "SECRET-TEXT" not in open(j.path).read()
    assert oct(os.stat(os.path.join(str(tmp_path), "ui-journal.key")).st_mode & 0o777) == "0o600" or os.name == "nt"
    # the fingerprint is keyed: another journal directory gives another one
    assert mkj(tmp_path / "b").fingerprint("t", {"x": 1}) != j.fingerprint("t", {"x": 1})


def test_torn_last_line_is_ignored(tmp_path):
    j = mkj(tmp_path)
    j.begin("ui.send_keys", {"callId": "c1", "text": "a"}).started(None)
    with open(j.path, "ab") as f:
        f.write(b'{"ev":"Finished","callId":"c1","fp"')
    assert err(j.begin, "ui.send_keys", {"callId": "c1", "text": "a"}).code == "InFlight"


def test_owner_alive_default_probe():
    from truestep_pywinauto.ui_server.journal import current_owner, owner_alive
    assert owner_alive(current_owner())
    assert not owner_alive({"pid": 2 ** 22 + 12345, "start": "1"})


class _K32:
    """kernel32 stand-in: OpenProcess answers a handle or 0, and the error code that GetLastError would hold."""

    def __init__(self, handle, err=0, exit_code=259, ok=True):
        self.handle, self.err, self.exit_code, self.ok, self.closed = handle, err, exit_code, ok, False

    def OpenProcess(self, access, inherit, pid):
        return self.handle

    def GetExitCodeProcess(self, h, ref):
        ref._obj.value = self.exit_code
        return self.ok

    def CloseHandle(self, h):
        self.closed = True


def test_win_pid_gone_distinguishes_missing_denied_exited_and_running():
    import ctypes
    from truestep_pywinauto.ui_server.journal import win_pid_gone
    assert win_pid_gone(7, _K32(0), lambda: 87) is True                 # no such process
    assert win_pid_gone(7, _K32(0), lambda: 5) is False                 # exists, access denied: doubt means alive
    k = _K32(1, exit_code=0)
    assert win_pid_gone(7, k, lambda: 0) is True and k.closed           # exited, a handle still opens
    assert win_pid_gone(7, _K32(1, exit_code=259), lambda: 0) is False  # still active
    assert win_pid_gone(7, _K32(1, ok=False), lambda: 0) is False       # cannot read: alive
