"""Exercise correlated saves in one Gauntlet process with an out-of-order commit."""
from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

from dump_daemon.pad_action_lib.fcis_runtime import Expectation, Flow, Live, Replay, WindowsBackend, run, ui, window
from experiments.gauntlet.eventpipe_observer import EventPipeObserver
from experiments.gauntlet.save_oracle import observe

VALUE = "Mori"

CASES = (
    ("foreign-first", "", "complete", "confirmed", "matching_closed_operation", (5,), 2),
    ("foreign-only", "foreign-only", "complete", "unobserved", "no_matching_commit", (), 1),
    ("duplicate", "correlated-duplicate", "complete", "refuted", "commit_count_or_value_mismatch", (5, 6), 3),
    ("wrong-target", "foreign-target", "complete", "refuted", "wrong_target", (5,), 2),
    ("lost-reply", "", "unknown", "confirmed", "matching_closed_operation", (5,), 2),
)


TRANSMITTED_CASE = ("rewritten-id", "rewrite-operation-id", "complete", "unobserved",
                    "operation_boundary_missing", (), 2)


def plan(operation_ids=None):
    main = window(title="Gauntlet")
    field = main.child(auto_id="txtName", control_type="Edit")
    button = main.child(auto_id="savePanel").child(auto_id="btnPrimary", control_type="Button")
    primary = operation_ids[0] if operation_ids else "op-a"
    actions = [ui.focus_and_type(field, VALUE, step_id="input", interval=0.01)]
    if operation_ids:
        for role, operation in zip(("Primary", "Foreign"), operation_ids):
            locator = main.child(auto_id=f"txt{role}Operation", control_type="Edit")
            actions.append(ui.set_text(locator, operation, step_id=f"operation-{role.lower()}"))
    actions.append(ui.press_button(button, step_id="send"))
    flow = Flow(*actions)
    expectations = (Expectation("verify-a", "operation-events", json.dumps([primary, "record-a"]), (VALUE,)),)
    return flow, expectations


def read_operation_ledger(path: Path) -> list[dict]:
    records = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        sequence, phase, operation, target, value = line.split("\t")
        records.append(dict(kind="correlated", sequence=int(sequence), phase=phase,
                            operation=operation, target=target, value=value))
    return records


def recorded_events(path: Path) -> list[dict]:
    for line in path.read_text(encoding="utf-8").splitlines():
        fact = json.loads(line).get("fact", {})
        if fact.get("status") == "observed":
            return [json.loads(payload) for payload in fact["values"]]
    raise ValueError("Missing completed capture")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gauntlet", type=Path)
    parser.add_argument("collector", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--dotnet", default="dotnet")
    parser.add_argument("--transmit-ids", action="store_true")
    args = parser.parse_args()
    if sys.platform != "win32":
        parser.error("Use an interactive Windows Gauntlet session")
    os.environ.setdefault("DOTNET_ROLL_FORWARD", "Major")

    from pywinauto import Desktop
    from pywinauto.timings import TimeoutError as UIATimeout

    desktop = Desktop(backend="uia")
    args.output.mkdir(parents=True, exist_ok=False)
    cases = (*CASES, TRANSMITTED_CASE) if args.transmit_ids else CASES
    for case, extra, dispatch, verdict, reason, sequences, save_count in cases:
        operation_ids = (uuid4().hex, uuid4().hex) if args.transmit_ids else None
        primary, foreign = operation_ids or ("op-a", "op-b")
        flow, expectations = plan(operation_ids)
        if desktop.windows(title="Gauntlet"):
            raise RuntimeError("Another Gauntlet window already exists")
        count = (args.output / f"{case}.tsv").resolve()
        journal = args.output / f"{case}.jsonl"
        modes = ["correlated"]
        if args.transmit_ids:
            modes.append("transmitted-ids")
        if extra:
            modes.append(extra)
        app = subprocess.Popen([str(args.gauntlet.resolve()), "--count-file", str(count),
                                "--mode", ",".join(modes)])
        sends = []
        try:
            main_window = desktop.window(title="Gauntlet", process=app.pid)
            main_window.wait("visible", timeout=10)

            def prepare(action, element):
                invoke = WindowsBackend._prepare(action, element)
                if action.operation != "press_button":
                    return invoke

                def queue_both():
                    sends.append(primary)
                    invoke()
                    sends.append(foreign)
                    main_window.child_window(auto_id="btnForeign", control_type="Button").invoke()
                    if case == "lost-reply":
                        raise TimeoutError("Injected after both operations were queued")

                return queue_both

            with EventPipeObserver([args.dotnet, str(args.collector.resolve())], app.pid) as collector:
                if not collector.ready():
                    raise RuntimeError("The collector was not ready before sending")
                def observe_closed_batch(subject):
                    completion = main_window.child_window(
                        auto_id="lblStatus", title="Operations finished", control_type="Text",
                    )
                    try:
                        completion.wait("visible", timeout=5)
                    except UIATimeout:
                        return None
                    return collector.observe_operations(subject)

                observers = {"operation-events": observe_closed_batch}
                with journal.open("x", encoding="utf-8") as stream:
                    result = run(flow, Live(WindowsBackend(prepare=prepare), stream, observers=observers),
                                 expectations=expectations)
            assert result.status == dispatch
            judgment, = result.judgments
            assert (judgment.verdict, judgment.reason, judgment.commit_sequences) == (verdict, reason, sequences), judgment
            assert sends == [primary, foreign]
            events = recorded_events(journal)
            assert events == read_operation_ledger(Path(str(count) + ".operations.tsv"))
            first, second, third, *_ = events
            assert first["phase"] == "started" and first["target"] == "record-a"
            if case == "rewritten-id":
                assert first["operation"] not in (primary, foreign)
                assert any(event["operation"] == first["operation"]
                           and event["phase"] == "committed" for event in events)
            else:
                assert first["operation"] == primary
            assert (second["phase"], second["operation"]) == ("started", foreign)
            assert (third["phase"], third["operation"], third["value"]) == ("committed", foreign, VALUE)
            totals = observe(b"", count.read_bytes())
            assert totals is not None and totals.saved == (VALUE,) * save_count and totals.wrong == 0
            with journal.open(encoding="utf-8") as stream:
                assert run(flow, Replay(stream), expectations=expectations) == result
            report = dict(case=case, dispatch=result.status, sends=sends, judgment=asdict(judgment),
                          total_saves=save_count, first_commit=third["operation"])
            if operation_ids:
                report["operation_ids"] = operation_ids
                report["app_primary_id"] = first["operation"]
            (args.output / f"{case}.report.json").write_text(json.dumps(report) + "\n", encoding="utf-8")
            print(json.dumps(report), flush=True)
        finally:
            app.terminate()
            app.wait(timeout=5)


if __name__ == "__main__":
    main()
