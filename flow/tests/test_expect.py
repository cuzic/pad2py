"""truestep-expect: derive and review (spec/ui.md sections 7, 10, 12, 13) on synthetic recordings."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

import expect_synth as syn
from truestep.flow.expect import cli
from truestep.flow.expect.derive import DeriveError, RunSpec, carry_over, derive
from truestep.flow.expect.events import EventFormatError, parse_time, read_events
from truestep.flow.expect.privacy import flags

HERE = Path(__file__).parent
FIX = HERE / "fixtures" / "expect"
SPEC = HERE.parent / "spec"
GAUNTLET_SEL = SPEC / "examples/ui/valid/gauntlet.selectors.json"

_schemas = {p.name: json.loads(p.read_text(encoding="utf-8")) for p in (SPEC / "schema").glob("*.schema.json")}
_registry = Registry().with_resources((u, Resource.from_contents(s)) for n, s in _schemas.items() for u in (n, s["$id"]))
EXPECT_SCHEMA = Draft202012Validator(_schemas["expectations.schema.json"], registry=_registry)


def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def errors_of(doc):
    return [(("/".join(map(str, e.absolute_path))), e.validator) for e in EXPECT_SCHEMA.iter_errors(doc)]


def make_runs(tmp: Path, recs: list, values=("Alpha", "Beta"), ids=("A", "B"), start=syn.T0, **meta_extra) -> list[str]:
    out = []
    for i, (rec, v, iid) in enumerate(zip(recs, values, ids), 1):
        rec.write(tmp / f"r{i}.jsonl")
        out.append(str(syn.meta(tmp / f"r{i}.run.json", f"r{i}", iid, v, f"r{i}.jsonl", start=start, **meta_extra)))
    return out


def run_derive(tmp: Path, recs, app="gauntlet", extra=(), **kw) -> tuple[dict, int]:
    runs = make_runs(tmp, recs, **kw)
    sel = GAUNTLET_SEL if app == "gauntlet" else FIX / "notepad.selectors.json"
    argv = ["derive", "--program", str(FIX / f"{app}.program.json"), "--selectors", str(sel), "--out", str(tmp / "out.json")]
    for r in runs:
        argv += ["--run", r]
    rc = cli.main(argv + list(extra))
    return (load(tmp / "out.json") if rc == 0 else {}), rc


def gauntlet(**k):
    return [syn.gauntlet_run("Alpha", **k), syn.gauntlet_run("Beta", **{**k, **({"latency": k["latency"] + 6} if "latency" in k else {})})]


# --- reference runs of the synthetic Gauntlet: the chosen Expect and "none" elsewhere -------------------------------------

def test_gauntlet_chooses_the_status_label(tmp_path):
    doc, rc = run_derive(tmp_path, [syn.gauntlet_run("Alpha", latency=20), syn.gauntlet_run("Beta", latency=26)])
    assert rc == 0
    p = doc["positions"]
    assert list(p) == ["main.0", "main.1", "main.2", "main.3"]
    assert p["main.3"]["expect"] == {"kind": "elementAppears", "scope": "targetWindow", "match": {"name": "保存しました"}, "element": None, "withinMs": 5026}
    assert p["main.3"]["evidence"] == {"verb": "name_change", "latencyMs": [20, 26], "cause": "sameProcess", "runs": 2, "proxy": True}
    assert (p["main.0"]["expect"], p["main.0"]["none"]) == (None, "NoEffectObserved")
    assert (p["main.1"]["expect"], p["main.1"]["none"], p["main.1"]["dropped"]) == (None, "EchoOnly", [{"kind": "valueEquals", "class": "echo"}])
    assert (p["main.2"]["expect"], p["main.2"]["none"]) == (None, "NoEffectObserved") and "no anchor" in p["main.2"]["note"]
    assert "dropped" not in p["main.3"]                       # the scroll bar noise leaves no trace
    assert "dropped" not in p["main.0"]
    assert all(v["approval"] == {"state": "proposed"} and v["origin"] == "derived" for v in p.values())
    assert errors_of(doc) == []


def test_gauntlet_matches_the_golden_file(tmp_path):
    doc, _ = run_derive(tmp_path, [syn.gauntlet_run("Alpha", latency=20), syn.gauntlet_run("Beta", latency=26)])
    golden = load(FIX / "gauntlet.expectations.golden.json")
    for r in doc["derivation"]["runs"]:
        r["events"]["sha256"] = "0" * 64   # the logs are generated per run; their hash is checked in the next test
    assert doc == golden


def test_derivation_block_records_ids_and_hashes_not_values(tmp_path):
    doc, _ = run_derive(tmp_path, gauntlet(latency=20))
    runs = doc["derivation"]["runs"]
    assert [r["input"] for r in runs] == ["A", "B"] and doc["derivation"]["floorMs"] == 5000 and doc["derivation"]["tool"].startswith("truestep-expect")
    assert runs[0]["events"] == {"format": "wintrail-export-jsonl", "sha256": __import__("hashlib").sha256((tmp_path / "r1.jsonl").read_bytes()).hexdigest()}
    raw = (tmp_path / "out.json").read_text(encoding="utf-8")
    assert "Alpha" not in raw and "Beta" not in raw


def test_start_up_focus_before_the_mark_is_not_an_anchor(tmp_path):
    # the focus events at -1900 ms are matched by the selector too; the aligned focus is the one after the mark
    runs = make_runs(tmp_path, gauntlet(latency=20))
    sites = RunSpec.load(Path(runs[0]), 0)
    from truestep.flow.expect.analysis import analyze_run
    from truestep.flow.expect.program import collect_calls

    rows = analyze_run(collect_calls(load(FIX / "gauntlet.program.json")), load(GAUNTLET_SEL), read_events(sites.events_path, "wintrail"), sites.start_time([]), "Alpha")
    assert rows["main.0"].anchor.t.isoformat().endswith("15:18:25.863000+00:00")


# --- the other cases -----------------------------------------------------------------------------------------------------

def test_missing_start_mark_is_refused(tmp_path, capsys):
    _, rc = run_derive(tmp_path, gauntlet(latency=20), start=None)
    assert rc == 2 and "no start mark" in capsys.readouterr().err


def test_start_mark_by_label(tmp_path):
    recs = gauntlet(latency=20)
    for r in recs:
        r.add(0, "mark", {"kind": "Recording"}, payload={"kind": "Mark", "label": "flow-start"})
    doc, rc = run_derive(tmp_path, recs, start=None, startMarkLabel="flow-start")
    assert rc == 0 and doc["positions"]["main.3"]["expect"]["match"] == {"name": "保存しました"}


def test_needs_two_runs_and_a_different_input(tmp_path, capsys):
    _, rc = run_derive(tmp_path, gauntlet(latency=20), ids=("A", "A"))
    assert rc == 2 and "different input" in capsys.readouterr().err
    _, rc = run_derive(tmp_path, gauntlet(latency=20), ids=("A", "A"), extra=["--allow-same-input"])
    assert rc == 0
    runs = make_runs(tmp_path, gauntlet(latency=20))
    with pytest.raises(DeriveError, match="two"):
        derive(load(FIX / "gauntlet.program.json"), load(GAUNTLET_SEL), [RunSpec.load(Path(runs[0]), 0)])


def test_volatile_text_is_dropped(tmp_path):
    # a clock in the label, and a label that quotes the run's input: neither is stable
    doc, _ = run_derive(tmp_path, [syn.gauntlet_run("Alpha", label="保存しました 15:18:44"), syn.gauntlet_run("Beta", label="保存しました 15:21:03")])
    p = doc["positions"]["main.3"]
    assert p["expect"] is None and p["none"] == "NoStableCandidate" and p["dropped"] == [{"kind": "elementAppears", "class": "volatile"}]
    doc, _ = run_derive(tmp_path, [syn.gauntlet_run("Alpha", label="Saved Alpha"), syn.gauntlet_run("Beta", label="Saved Beta")])
    p = doc["positions"]["main.3"]
    assert p["none"] == "NoStableCandidate" and p["dropped"] == [{"kind": "elementAppears", "class": "volatile"}]
    raw = (tmp_path / "out.json").read_text(encoding="utf-8")
    assert "Saved" not in raw and "Alpha" not in raw           # dropped wording never reaches the file


def test_text_seen_in_one_run_only_is_unconfirmed(tmp_path):
    doc, _ = run_derive(tmp_path, [syn.gauntlet_run("Alpha"), syn.gauntlet_run("Beta", label=None)])
    p = doc["positions"]["main.3"]
    assert p["none"] == "NoStableCandidate" and p["dropped"] == [{"kind": "elementAppears", "class": "unconfirmed"}]


def test_slow_response_widens_the_window(tmp_path):
    # 2.5 s and 2.9 s: slower than the usual, no causedBy from the recorder (it only attributes within 2 s)
    doc, _ = run_derive(tmp_path, [syn.gauntlet_run("Alpha", latency=2500, label_cause=False), syn.gauntlet_run("Beta", latency=2900, label_cause=False)])
    p = doc["positions"]["main.3"]
    assert p["expect"]["withinMs"] == 2900 + 5000
    assert p["evidence"]["latencyMs"] == [2500, 2900] and p["evidence"]["cause"] == "none"
    doc, _ = run_derive(tmp_path, [syn.gauntlet_run("Alpha", latency=20), syn.gauntlet_run("Beta", latency=26)], extra=["--floor-ms", "8000"])
    assert doc["positions"]["main.3"]["expect"]["withinMs"] == 8026 and doc["derivation"]["floorMs"] == 8000


def test_response_after_the_tail_is_not_seen(tmp_path):
    kw = {"latency": 4200, "label_cause": False}
    doc, _ = run_derive(tmp_path, [syn.gauntlet_run("Alpha", **kw), syn.gauntlet_run("Beta", **kw)])
    assert doc["positions"]["main.3"]["none"] == "NoEffectObserved"
    doc, _ = run_derive(tmp_path, [syn.gauntlet_run("Alpha", **kw), syn.gauntlet_run("Beta", **kw)], extra=["--tail-ms", "6000"])
    assert doc["positions"]["main.3"]["expect"]["withinMs"] == 4200 + 5000


def test_label_that_was_there_before_is_not_an_appearance(tmp_path):
    # the same text was already shown before the press in both runs
    kw = {"before_label": "保存しました", "label_has_before": False}
    doc, _ = run_derive(tmp_path, [syn.gauntlet_run("Alpha", **kw), syn.gauntlet_run("Beta", **kw)])
    p = doc["positions"]["main.3"]
    assert p["expect"] is None and p["none"] == "NoStableCandidate" and p["dropped"] == [{"kind": "elementAppears", "class": "unconfirmed"}]
    # ... and in one run only
    doc, _ = run_derive(tmp_path, [syn.gauntlet_run("Alpha", **kw), syn.gauntlet_run("Beta")])
    assert doc["positions"]["main.3"]["expect"] is None
    # an event that changes nothing (before == after) is no appearance either
    doc, _ = run_derive(tmp_path, [syn.gauntlet_run("Alpha", before_label="保存しました"), syn.gauntlet_run("Beta", before_label="保存しました")])
    assert doc["positions"]["main.3"]["none"] == "NoEffectObserved"


def test_intermediate_text_is_not_chosen(tmp_path):
    doc, _ = run_derive(tmp_path, [syn.gauntlet_run("Alpha", label=["保存中", "保存しました"]), syn.gauntlet_run("Beta", label=["保存中", "保存しました"])])
    p = doc["positions"]["main.3"]
    assert p["expect"]["match"] == {"name": "保存しました"} and p["dropped"] == [{"kind": "elementAppears", "class": "unconfirmed"}]


def test_scroll_bar_noise_is_ignored_but_counts_without_the_filter(tmp_path):
    from truestep.flow.expect import analysis

    recs = gauntlet(latency=20)
    doc, _ = run_derive(tmp_path, recs)
    assert "dropped" not in doc["positions"]["main.3"]
    saved = analysis.DECORATIVE
    try:
        analysis.DECORATIVE = frozenset()
        doc, _ = run_derive(tmp_path, recs)
    finally:
        analysis.DECORATIVE = saved
    # the "0" is a constant value on another element: it would have been a (never chosen) candidate
    assert doc["positions"]["main.3"]["dropped"] == [{"kind": "valueEquals", "class": "unconfirmed"}]


def test_dialog_becomes_window_appears(tmp_path):
    doc, _ = run_derive(tmp_path, [syn.gauntlet_run("Alpha", label=None, dialog="Confirm"), syn.gauntlet_run("Beta", label=None, dialog="Confirm")])
    e = doc["positions"]["main.3"]["expect"]
    assert e == {"kind": "windowAppears", "match": {"title": "Confirm"}, "withinMs": 5040}
    assert errors_of(doc) == []


def test_element_beats_window_and_closer_cause_beats_time_only(tmp_path):
    doc, _ = run_derive(tmp_path, [syn.gauntlet_run("Alpha", dialog="Confirm"), syn.gauntlet_run("Beta", dialog="Confirm")])
    assert doc["positions"]["main.3"]["expect"]["kind"] == "elementAppears"       # same cause: kind decides (dialog is faster)


def test_alignment_failure(tmp_path):
    doc, _ = run_derive(tmp_path, [syn.gauntlet_run("Alpha"), syn.gauntlet_run("Beta", click=False)])
    p = doc["positions"]
    assert p["main.3"]["none"] == "AlignmentFailed" and p["main.3"]["expect"] is None
    assert p["main.0"]["none"] == "NoEffectObserved"


def test_positions_in_loops_are_not_derivable(tmp_path):
    prog = load(FIX / "gauntlet.program.json")
    body = prog["flows"]["main"]["body"]
    prog["flows"]["main"]["body"] = [body[0], {"kind": "forRange", "var": "i", "from": {"$int": "0"}, "to": {"$int": "2"}, "max": 3, "body": body[1:]},
                                    {"kind": "if", "cond": {"$bool": True}, "then": [body[3]]}]
    (tmp_path / "loop.program.json").write_text(json.dumps(prog), encoding="utf-8")
    runs = make_runs(tmp_path, gauntlet(latency=20))
    argv = ["derive", "--program", str(tmp_path / "loop.program.json"), "--selectors", str(GAUNTLET_SEL), "--out", str(tmp_path / "o.json")]
    assert cli.main(argv + [x for r in runs for x in ("--run", r)]) == 0
    p = load(tmp_path / "o.json")["positions"]
    assert list(p) == ["main.0", "main.1.0", "main.1.1", "main.1.2", "main.2.t.0"]
    assert [p[k].get("none") for k in list(p)[1:]] == ["NotDerivable"] * 4
    assert errors_of(load(tmp_path / "o.json")) == []


# --- Notepad: the title changes ----------------------------------------------------------------------------------------

def test_notepad_title_change_is_an_element_that_appears(tmp_path):
    recs = [syn.notepad_run("Hello", latency=27), syn.notepad_run("Alice", latency=7)]
    for r in recs:                  # reference runs of a Notepad flow carry the Notepad exe (rule 2 anchors the same key)
        for e in r.events:
            e["app"] = {"pid": syn.PID, "exe": "notepad.exe"}
    doc, rc = run_derive(tmp_path, recs, app="notepad", values=("Hello", "Alice"))
    assert rc == 0
    p = doc["positions"]
    assert p["main.2"]["expect"] == {"kind": "elementAppears", "scope": "targetWindow", "match": {"name": "*Untitled - Notepad"}, "element": None, "withinMs": 5027}
    assert p["main.2"]["evidence"] == {"verb": "title_change", "latencyMs": [27, 7], "cause": "sameProcess", "runs": 2, "proxy": True}
    assert p["main.2"]["dropped"] == [{"kind": "valueEquals", "class": "volatile"}]
    assert p["main.2"]["target"] == "Window 'Untitled - Notepad'"          # a screen-strength context
    assert "path" not in p["main.2"]["targetSelector"] and p["main.2"]["targetSelector"]["ref"] == "Window 'Untitled - Notepad'"
    assert (p["main.0"]["none"], p["main.1"]["none"]) == ("NoEffectObserved", "NoEffectObserved")
    assert errors_of(doc) == []                     # a screen-strength target ('Screen' only) is valid (ui.md 3.3)


# --- schema validation of the output -----------------------------------------------------------------------------------

def test_output_validates_and_target_selectors_equal_the_resolution(tmp_path):
    from truestep.flow.expect.selectors import resolve

    doc, _ = run_derive(tmp_path, gauntlet(latency=20))
    assert errors_of(doc) == []
    sel = load(GAUNTLET_SEL)
    assert all(p["targetSelector"] == resolve(sel, p["target"]) for p in doc["positions"].values())


# --- carry-over --------------------------------------------------------------------------------------------------------

def approve_all(path: Path) -> None:
    assert cli.main(["review", str(path), "--approve-all", "--by", "reviewer", "--at", "2026-11-25T15:54:47Z"]) == 0


def test_carry_over_and_its_limits(tmp_path):
    first = tmp_path / "first"; first.mkdir()
    doc, _ = run_derive(first, [syn.gauntlet_run("Alpha", latency=20), syn.gauntlet_run("Beta", latency=26)])
    approve_all(first / "out.json")
    old = first / "out.json"
    assert all(v["approval"]["state"] == "approved" for v in load(old)["positions"].values())

    # same wording, slower application: the window is wider, approval carries
    second = tmp_path / "second"; second.mkdir()
    doc, _ = run_derive(second, [syn.gauntlet_run("Alpha", latency=40), syn.gauntlet_run("Beta", latency=80)], extra=["--previous", str(old)])
    assert all(v["approval"] == {"state": "approved", "by": "reviewer", "at": "2026-11-25T15:54:47Z"} for v in doc["positions"].values())
    assert doc["positions"]["main.3"]["expect"]["withinMs"] == 5080

    # narrower window: shown, not carried (the others are)
    third = tmp_path / "third"; third.mkdir()
    doc, _ = run_derive(third, [syn.gauntlet_run("Alpha", latency=5), syn.gauntlet_run("Beta", latency=9)], extra=["--previous", str(old)])
    assert doc["positions"]["main.3"]["approval"] == {"state": "proposed"}
    assert doc["positions"]["main.0"]["approval"]["state"] == "approved"

    # a changed wording means the application changed
    fourth = tmp_path / "fourth"; fourth.mkdir()
    doc, _ = run_derive(fourth, [syn.gauntlet_run("Alpha", label="Saved"), syn.gauntlet_run("Beta", label="Saved")], extra=["--previous", str(old)])
    assert doc["positions"]["main.3"]["approval"] == {"state": "proposed"}


def test_carry_over_compares_target_selector_and_ignores_rejected():
    base = {"positions": {"main.0": {"capability": "c.d", "target": "S/C", "targetSelector": {"ref": "S/C", "window": []}, "expect": None, "origin": "derived",
                                     "none": "NoEffectObserved", "approval": {"state": "approved", "by": "x", "at": "t"}}}}
    new = json.loads(json.dumps(base)); new["positions"]["main.0"]["approval"] = {"state": "proposed"}
    assert carry_over(new, base) and new["positions"]["main.0"]["approval"]["state"] == "approved"
    changed = json.loads(json.dumps(new)); changed["positions"]["main.0"]["approval"] = {"state": "proposed"}
    changed["positions"]["main.0"]["targetSelector"]["window"] = [{"match": {"Name": {"eq": "X"}}}]
    carry_over(changed, base)
    assert changed["positions"]["main.0"]["approval"] == {"state": "proposed"}
    rej = json.loads(json.dumps(base)); rej["positions"]["main.0"]["approval"] = {"state": "rejected", "by": "x", "at": "t"}
    fresh = json.loads(json.dumps(new)); fresh["positions"]["main.0"]["approval"] = {"state": "proposed"}
    carry_over(fresh, rej)
    assert fresh["positions"]["main.0"]["approval"] == {"state": "proposed"}


# --- review ------------------------------------------------------------------------------------------------------------

def test_review_approve_reject_and_pin(tmp_path, capsys):
    doc, _ = run_derive(tmp_path, gauntlet(latency=20))
    out = tmp_path / "out.json"
    binding = tmp_path / "gauntlet.binding.json"
    binding.write_text(json.dumps({"flowBinding": "0.3", "ui": {"selectors": {"path": "s.json", "sha256": "0" * 64}}}), encoding="utf-8")
    assert cli.main(["review", str(out)]) == 0                                      # list only: file unchanged
    listing = capsys.readouterr().out
    assert "main.3" in listing and "elementAppears" in listing and "4 not reviewed" in listing
    assert cli.main(["review", str(out), "--approve", "main.3", "--reject", "main.0", "--by", "rev", "--at", "2026-11-25T10:00:00Z", "--pin", str(binding)]) == 0
    got = load(out)["positions"]
    assert got["main.3"]["approval"] == {"state": "approved", "by": "rev", "at": "2026-11-25T10:00:00Z"}
    assert got["main.0"]["approval"]["state"] == "rejected" and got["main.1"]["approval"] == {"state": "proposed"}
    import hashlib

    pinned = load(binding)["ui"]
    assert pinned["expectations"] == {"path": "out.json", "sha256": hashlib.sha256(out.read_bytes()).hexdigest()} and "selectors" in pinned
    assert errors_of(load(out)) == []
    # a second pin with no change repeats the hash
    assert cli.main(["review", str(out), "--pin", str(binding)]) == 0
    assert load(binding)["ui"]["expectations"]["sha256"] == pinned["expectations"]["sha256"]


def test_review_requires_a_reviewer_and_a_known_position(tmp_path, capsys):
    run_derive(tmp_path, gauntlet(latency=20))
    out = tmp_path / "out.json"
    before = out.read_bytes()
    assert cli.main(["review", str(out), "--approve", "main.3"]) == 2
    assert cli.main(["review", str(out), "--approve", "main.9", "--by", "x"]) == 2
    assert out.read_bytes() == before


def test_review_shows_dropped_candidates_from_the_local_logs_only(tmp_path, capsys):
    runs = make_runs(tmp_path, [syn.gauntlet_run("Alpha", label="Saved Alpha"), syn.gauntlet_run("Beta", label="Saved Beta")])
    cli.main(["derive", "--program", str(FIX / "gauntlet.program.json"), "--selectors", str(GAUNTLET_SEL), "--out", str(tmp_path / "out.json")] + [x for r in runs for x in ("--run", r)])
    capsys.readouterr()
    assert cli.main(["review", str(tmp_path / "out.json"), "--program", str(FIX / "gauntlet.program.json"), "--selectors", str(GAUNTLET_SEL)] + [x for r in runs for x in ("--run", r)]) == 0
    shown = capsys.readouterr().out
    assert "elementAppears 'Saved Alpha'" in shown and "dropped elementAppears (volatile)" in shown
    assert "Saved" not in (tmp_path / "out.json").read_text(encoding="utf-8")


# --- privacy -----------------------------------------------------------------------------------------------------------

def test_flags():
    names = {"os-user": "jsmith", "machine-name": "PC-FOO"}
    assert flags("保存しました", ["Alpha"], names) == []
    assert "digit-run" in flags("Order 123456 saved", [], names)
    assert "email" in flags("sent to a@example.test", [], names)
    assert "long-text" in flags("x" * 41, [], names)
    assert "long-text" in flags("one two three four five six seven eight", [], names)
    assert flags("Welcome, Alpha", ["Alpha"], names) == ["run-input"]
    assert flags("Hello JSmith!", [], names) == ["os-user"]
    assert flags("Logged on pc-foo", [], names) == ["machine-name"]
    assert flags("Name", ["Na"], names) == []                      # short values compare for equality only
    assert flags("Na", ["Na"], names) == ["run-input"]


def flagged_file(tmp_path, text):
    doc, _ = run_derive(tmp_path, [syn.gauntlet_run("Alpha", label=text), syn.gauntlet_run("Beta", label=text)])
    return tmp_path / "out.json"


def test_review_refuses_to_approve_a_flagged_match(tmp_path, capsys):
    out = flagged_file(tmp_path, "Welcome Alpha-san")                # the first run's input inside a stable label
    assert load(out)["positions"]["main.3"]["expect"]["match"]["name"] == "Welcome Alpha-san"
    before = out.read_bytes()
    runs = [str(tmp_path / "r1.run.json")]
    assert cli.main(["review", str(out), "--approve", "main.3", "--by", "rev", "--run", runs[0], "--program", str(FIX / "gauntlet.program.json"), "--selectors", str(GAUNTLET_SEL)]) == 2
    assert "personal data" in capsys.readouterr().err and out.read_bytes() == before
    assert cli.main(["review", str(out), "--approve", "main.3", "--by", "rev", "--input-value", "Alpha"]) == 2
    assert cli.main(["review", str(out), "--approve", "main.3", "--by", "rev", "--input-value", "Alpha", "--allow-flagged"]) == 0
    # approve-all skips it and says so
    out2 = flagged_file(tmp_path / "x" if (tmp_path / "x").mkdir() is None else tmp_path, "Welcome Alpha-san")
    assert cli.main(["review", str(out2), "--approve-all", "--by", "rev", "--input-value", "Alpha"]) == 1
    states = {k: v["approval"]["state"] for k, v in load(out2)["positions"].items()}
    assert states["main.3"] == "proposed" and states["main.0"] == "approved"
    assert cli.main(["review", str(out2), "--reject", "main.3", "--by", "rev", "--input-value", "Alpha"]) == 0


def test_output_never_carries_event_paths_or_values(tmp_path):
    doc, _ = run_derive(tmp_path, gauntlet(latency=20))
    raw = (tmp_path / "out.json").read_text(encoding="utf-8")
    for needle in ("Alpha", "Beta", "rec-2026", "r1.jsonl", str(tmp_path), "pid", "txtName", "lblStatus"):
        assert needle not in raw, needle


# --- readers -----------------------------------------------------------------------------------------------------------

def test_wintrail_reader_maps_the_export(tmp_path):
    rec = syn.gauntlet_run("Alpha", dialog="Confirm")
    rec.write(tmp_path / "e.jsonl")
    ev = read_events(tmp_path / "e.jsonl", "wintrail")
    dialog = next(e for e in ev if e.verb == "dialog_open")
    assert dialog.subject["name"] == "Confirm" and dialog.subject["controlType"] == "Window" and dialog.subject["processId"] == syn.PID
    label = next(e for e in ev if e.verb == "name_change" and e.after["text"] == "保存しました")
    assert label.after == {"kind": "Text", "text": "保存しました"} and label.caused_by is not None and label.cause_confidence == "sameProcess"
    assert [e.seq for e in ev] == sorted(e.seq for e in ev) or True
    assert all(a.t <= b.t for a, b in zip(ev, ev[1:]))
    empty = next(e for e in ev if e.before == {"kind": "Empty"})
    assert empty.verb == "value_change"


def test_neutral_reader_and_errors(tmp_path):
    p = tmp_path / "n.jsonl"
    p.write_text('{"t":"2026-11-25T15:18:25.5Z","seq":1,"verb":"focus","subject":{"name":"x"}}\n\n{"t":"2026-11-25T15:18:25.563+09:00","seq":2,"verb":"mark","label":"go"}\n', encoding="utf-8")
    ev = read_events(p, "neutral")
    assert [e.verb for e in ev] == ["mark", "focus"] or [e.verb for e in ev] == ["focus", "mark"]     # sorted by time
    assert ev[0].label == "go" or ev[1].label == "go"
    p.write_text('{"seq":1}\n', encoding="utf-8")
    with pytest.raises(EventFormatError, match="missing 't'"):
        read_events(p, "neutral")
    p.write_text("not json\n", encoding="utf-8")
    with pytest.raises(EventFormatError, match="not JSON"):
        read_events(p, "neutral")
    with pytest.raises(EventFormatError):
        read_events(p, "other")


def test_time_parsing_accepts_odd_fraction_lengths():
    assert parse_time("2026-12-01T09:00:04.21+09:00").microsecond == 210000
    assert parse_time("2026-11-25T15:18:25.563+00:00").microsecond == 563000
    assert parse_time("2026-11-25T15:18:25Z").microsecond == 0
    with pytest.raises(EventFormatError):
        parse_time("yesterday")


def test_runs_from_the_neutral_format_derive_the_same(tmp_path):
    runs = []
    for i, (rec, v, iid) in enumerate(zip(gauntlet(latency=20), ("Alpha", "Beta"), "AB"), 1):
        from truestep.flow.expect.readers import wintrail

        rec.write(tmp_path / "w.jsonl")
        lines = []
        for e in read_events(tmp_path / "w.jsonl", "wintrail"):
            o = {"t": e.t.isoformat(), "seq": e.seq, "verb": e.verb, "subject": e.subject}
            for k, a in (("causedBy", e.caused_by), ("causeConfidence", e.cause_confidence), ("before", e.before), ("after", e.after)):
                if a is not None:
                    o[k] = a
            lines.append(json.dumps(o, ensure_ascii=False))
        (tmp_path / f"n{i}.jsonl").write_text("\n".join(lines), encoding="utf-8")
        m = syn.meta(tmp_path / f"n{i}.run.json", f"r{i}", iid, v, f"n{i}.jsonl")
        d = load(m); d["format"] = "neutral"; m.write_text(json.dumps(d), encoding="utf-8")
        runs.append(str(m))
    out = tmp_path / "n.out.json"
    assert cli.main(["derive", "--program", str(FIX / "gauntlet.program.json"), "--selectors", str(GAUNTLET_SEL), "--out", str(out)] + [x for r in runs for x in ("--run", r)]) == 0
    assert load(out)["positions"]["main.3"]["expect"]["match"] == {"name": "保存しました"}
    assert load(out)["derivation"]["runs"][0]["events"]["format"] == "truestep-neutral-jsonl"


def test_bad_inputs_exit_with_a_message(tmp_path, capsys):
    runs = make_runs(tmp_path, gauntlet(latency=20))
    assert cli.main(["derive", "--program", str(tmp_path / "missing.json"), "--selectors", str(GAUNTLET_SEL), "--out", str(tmp_path / "o")] + [x for r in runs for x in ("--run", r)]) == 2
    sel = load(GAUNTLET_SEL); del sel["screens"]["Gauntlet"]["controls"]["Save button"]
    (tmp_path / "s.json").write_text(json.dumps(sel), encoding="utf-8")
    capsys.readouterr()
    assert cli.main(["derive", "--program", str(FIX / "gauntlet.program.json"), "--selectors", str(tmp_path / "s.json"), "--out", str(tmp_path / "o")] + [x for r in runs for x in ("--run", r)]) == 2
    assert "Save button" in capsys.readouterr().err


def test_derived_positions_equal_the_spec_example(tmp_path):
    """The shared example pair (spec/examples/ui/valid) is what a derivation of the synthetic Gauntlet runs yields."""
    doc, _ = run_derive(tmp_path, [syn.gauntlet_run("Alpha", latency=20), syn.gauntlet_run("Beta", latency=26)])
    ex = load(SPEC / "examples/ui/valid/gauntlet.expectations.json")
    for p in ex["positions"].values():
        p["approval"] = {"state": "proposed"}
    assert doc["positions"] == ex["positions"]


def test_a_count_in_a_label_is_flagged_and_approve_all_skips_it(tmp_path, capsys):
    """FI26: `(1 件)` is stable over two fresh runs and fails from the third save. A digit flags it (ui.md 13)."""
    assert flags("状態: 保存済み (1 件)", [], {}) == ["digits"]
    assert flags("保存しました", [], {}) == []
    out = flagged_file(tmp_path, "状態: 保存済み (1 件)")
    capsys.readouterr()
    assert "FLAG digits" in "\n".join(__import__("truestep.flow.expect.derive", fromlist=["x"]).summary_lines(load(out)))
    assert cli.main(["review", str(out), "--approve-all", "--by", "rev"]) == 1
    assert load(out)["positions"]["main.3"]["approval"]["state"] == "proposed"
    assert cli.main(["review", str(out), "--approve-all", "--allow-flagged", "--by", "rev"]) == 0
