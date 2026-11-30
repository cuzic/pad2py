"""Run the generated Gauntlet plan and its independent save oracle on Windows."""
from __future__ import annotations

import argparse
from dataclasses import asdict, replace
import json
from pathlib import Path
import runpy
import subprocess
import sys

from dump_daemon.pad_action_lib.fcis_runtime import Expectation, Live, Observed, Replay, WindowsBackend, run
from experiments.gauntlet.save_oracle import ExpectSave, bind_from_native_runs, bind_saved_input, learn, observe, read_ledger, read_native_archive, record, replay


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gauntlet", type=Path)
    parser.add_argument("generated", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("references", type=Path, nargs="+")
    parser.add_argument("--capture-views", action="store_true")
    parser.add_argument("--fcis-expect", action="store_true", help="Verify planned input and its save using separate observers")
    parser.add_argument("--eventpipe-collector", type=Path, help="Read SaveCommitted via this Collector.dll")
    reference_binding = parser.add_mutually_exclusive_group()
    reference_binding.add_argument("--reference-flow", type=Path,
                                   help="Bind the saved-input candidate against a PAD reference plan")
    reference_binding.add_argument("--varying-native-inputs", action="store_true",
                                   help="Require distinct fresh PAD captures that support the saved-input candidate")
    parser.add_argument("--dotnet", default="dotnet", help="dotnet executable used for the collector")
    args = parser.parse_args()
    if (args.reference_flow or args.varying_native_inputs) and not args.fcis_expect:
        parser.error("PAD reference binding requires --fcis-expect")
    if args.eventpipe_collector and not args.fcis_expect:
        parser.error("--eventpipe-collector requires --fcis-expect")
    if sys.platform != "win32":
        parser.error("Run in the Windows interactive Gauntlet session")

    from pywinauto import Desktop
    from experiments.gauntlet.save_oracle_views import capture
    from experiments.gauntlet.eventpipe_observer import EventPipeObserver

    args.output.mkdir(parents=True, exist_ok=False)
    samples = [read_native_archive(path) for path in args.references]
    expected = None if args.varying_native_inputs else learn(samples)
    flow = runpy.run_path(str(args.generated))["flow"]
    expectations = ()
    if args.fcis_expect:
        input_actions = [action for action in flow.actions if action.operation == "focus_and_type"]
        if len(input_actions) != 1:
            parser.error("FCIS expect needs one planned text input")
        if args.varying_native_inputs:
            expected = bind_from_native_runs(samples, planned_input=input_actions[0].value)
        elif args.reference_flow:
            reference = runpy.run_path(str(args.reference_flow))["flow"]
            reference_inputs = [action.value for action in reference.actions if action.operation == "focus_and_type"]
            if len(reference_inputs) != 1:
                parser.error("The PAD reference plan needs one planned text input")
            expected = bind_saved_input(expected, reference_input=reference_inputs[0],
                                        planned_input=input_actions[0].value)
        else:
            expected = ExpectSave(input_actions[0].value)
        expectations = (
            Expectation("input-value", "uia", "txtName", (expected.value,)),
            Expectation("saved-value", "ledger", "new-saves", (expected.value,)),
        )
    if args.eventpipe_collector:
        expectations += (Expectation("eventpipe-save", "eventpipe", "SaveCommitted", (expected.value,)),)
    desktop = Desktop(backend="uia")
    scenarios = [
        ("normal", [], "complete", "confirmed", 1),
        ("late", ["--mode", "late-button", "--delay-ms", "2000"], "complete", "confirmed", 1),
        ("no_save", ["--mode", "late-button", "--delay-ms", "8000"], "not_sent", "unobserved", 0),
        ("wrong_value", [], "complete", "refuted", 1),
        ("duplicate_save", [], "complete", "refuted", 2),
        ("lost_reply", [], "unknown", "confirmed", 1),
        ("no_ack", ["--mode", "no-ack"], "complete", "confirmed", 1),
    ]
    if args.fcis_expect:
        scenarios.append(("ledger_unavailable", [], "complete", "confirmed", 1))
    if args.eventpipe_collector:
        scenarios.append(("eventpipe_interrupted", [], "complete", "confirmed", 1))
    for scenario, extra, status, expected_verdict, sends_expected in scenarios:
        if desktop.windows(title="Gauntlet"):
            raise RuntimeError("Existing Gauntlet window found")
        count = (args.output / f"{scenario}.tsv").resolve()
        journal = args.output / f"{scenario}.jsonl"
        sends = []
        app = subprocess.Popen([str(args.gauntlet.resolve()), "--count-file", str(count), *extra])
        collector = None
        try:
            window = desktop.window(title="Gauntlet", process=app.pid)
            window.wait("visible", timeout=10)
            before = read_ledger(count)
            before_view = capture(window, args.output, f"{scenario}-before") if args.capture_views else None

            def prepare(action, element):
                if action.operation != "press_button":
                    if scenario == "wrong_value":
                        action = replace(action, value="Wrong" if expected.value != "Wrong" else "Other")
                    return WindowsBackend._prepare(action, element)
                invoke = WindowsBackend._prepare(action, element)

                def send():
                    sends.append(1)
                    invoke()
                    if scenario == "duplicate_save":
                        sends.append(1)
                        invoke()
                    if scenario == "lost_reply":
                        raise TimeoutError("Injected after real Invoke")

                return send

            def ledger(subject):
                if subject != "new-saves":
                    raise ValueError("Unknown ledger observation")
                fact = observe(before, read_ledger(count))
                return None if fact is None else Observed(fact.saved, fact.wrong)

            def uia(subject):
                from pywinauto.findwindows import ElementNotFoundError
                from pywinauto.timings import TimeoutError as UIATimeout

                try:
                    target = window.child_window(auto_id=subject, control_type="Edit").wrapper_object()
                    return Observed((target.get_value(),))
                except (ElementNotFoundError, UIATimeout):
                    return None

            observers = {"uia": uia}
            if scenario != "ledger_unavailable":
                observers["ledger"] = ledger
            if args.eventpipe_collector:
                collector = EventPipeObserver([args.dotnet, str(args.eventpipe_collector.resolve())], app.pid)
                if not collector.ready():
                    raise RuntimeError("EventPipe collector did not start")
                if scenario == "eventpipe_interrupted":
                    collector.close()
                    observers["eventpipe"] = lambda _subject: None
                else:
                    observers["eventpipe"] = collector.observe
            with journal.open("x", encoding="utf-8") as stream:
                state = run(flow, Live(WindowsBackend(prepare=prepare), stream, observers=observers),
                            expectations=expectations)
            after = read_ledger(count)
            observation = observe(before, after)
            if observation is None:
                raise RuntimeError("Gauntlet did not expose a readable append-only ledger")
            result = record(expected, observation, state.status)
            with journal.open(encoding="utf-8") as stream:
                assert run(flow, Replay(stream), expectations=expectations) == state
            assert replay(result) == expected_verdict and state.status == status, result
            assert len(sends) == sends_expected
            if before_view is not None:
                after_view = capture(window, args.output, f"{scenario}-after")
                if read_ledger(count) != after:
                    raise RuntimeError("Gauntlet ledger changed while capturing the screen")
                result["views"] = {"before": before_view, "after": after_view}
            if expectations:
                expected_judgments = [] if scenario == "no_save" else [
                    "refuted" if scenario == "wrong_value" else "confirmed",
                    "unobserved" if scenario == "ledger_unavailable" else expected_verdict,
                ]
                if args.eventpipe_collector:
                    if scenario != "no_save":
                        expected_judgments.append("unobserved" if scenario == "eventpipe_interrupted" else expected_verdict)
                    result["eventpipe_events"] = collector.events
                assert [judgment.verdict for judgment in state.judgments] == expected_judgments, state
                result["fcis_expectations"] = [asdict(item) for item in expectations]
                result["fcis_judgments"] = [asdict(item) for item in state.judgments]
            result["scenario"] = scenario
            result["physical_sends"] = len(sends)
            (args.output / f"{scenario}.oracle.json").write_text(json.dumps(result) + "\n", encoding="utf-8")
            print(json.dumps(result), flush=True)
        finally:
            if collector is not None:
                collector.close()
            app.terminate()
            app.wait(timeout=5)


if __name__ == "__main__":
    main()
