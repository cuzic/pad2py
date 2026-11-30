"""Check UIA deadlines against WPF events and the final ComboBox state."""

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import re
import site
import subprocess
import tempfile
from time import monotonic, sleep


def check(fixture, probe, scenario):
    from pywinauto import Desktop

    graph = scenario.startswith("graph-")
    delay_event = "open" if graph else scenario
    delay_ms = "900" if graph else "4000"
    mode, expected_dispatch, expected_value = {
        "open": ("provider-timeout", 'NotSent "timeout"', "通常"),
        "selection": ("provider-commit-timeout", 'MaybeSent "timeout"', "至急"),
        "graph-uncapped": ("graph-uncapped", "Sent", "至急"),
        "graph-capped": ("graph-capped", 'NotSent "timeout"', "通常"),
    }[scenario]
    with tempfile.TemporaryDirectory(prefix="dotrec-combo-") as folder:
        events = Path(folder) / "events.log"
        console = Path(folder) / "fixture.log"
        with console.open("wb") as log, subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass",
             "-File", str(fixture.resolve()), str(events), delay_event, delay_ms],
            stdout=log, stderr=subprocess.STDOUT,
        ) as app:
            try:
                deadline = monotonic() + 12
                while not events.exists():
                    if app.poll() is not None or monotonic() >= deadline:
                        raise RuntimeError(console.read_text(errors="replace"))
                    sleep(0.05)
                combo = Desktop(backend="uia").window(
                    process=app.pid, title="Slow ComboBox probe",
                ).child_window(auto_id="cmbKind", control_type="ComboBox").wait(
                    "exists", timeout=5,
                )
                before = combo.selected_text()
                assert before == "通常" and combo.iface_expand_collapse.CurrentExpandCollapseState == 0

                result = subprocess.run(
                    [*probe, str(app.pid), mode], capture_output=True, encoding="utf-8", timeout=35,
                )
                if result.returncode:
                    raise RuntimeError(result.stdout + result.stderr)
                output = result.stdout.strip()
                print(output, flush=True)
                prefix = rf"PASS {mode} elapsed_ms=\d+"
                expected_result = f" dispatch={re.escape(expected_dispatch)}"
                if graph:
                    stamp = re.fullmatch(
                        prefix + expected_result + r" agent_requests=1 latest_deadline_at=(\S+) uia_returned_at=(\S+)",
                        output,
                    )
                    assert stamp, output
                    latest_deadline, uia_returned = map(datetime.fromisoformat, stamp.groups())
                else:
                    stamp = re.fullmatch(prefix + r" returned_at=(\S+)" + expected_result, output)
                    assert stamp, output
                    returned = datetime.fromisoformat(stamp[1])
                lines = [line.split(" ", 1) for line in events.read_text().splitlines()]
                expected_events = ["ready", "open-start", "open-end", "closed"]
                if delay_event == "selection":
                    expected_events.extend(["selection-start", "selection-end"])
                if scenario == "graph-uncapped":
                    expected_events.append("selection-changed")
                assert sorted(name for _, name in lines) == sorted(expected_events), lines
                timing = {name: datetime.fromisoformat(at) for at, name in lines}
                assert timing[f"{delay_event}-start"] < timing[f"{delay_event}-end"] <= timing["closed"], lines
                if scenario == "graph-uncapped":
                    assert latest_deadline < timing["selection-changed"] <= uia_returned, lines
                elif scenario == "graph-capped":
                    assert timing["open-start"] < uia_returned < timing["open-end"], lines
                    assert latest_deadline < timing["open-end"], lines
                else:
                    assert timing[f"{delay_event}-start"] < returned < timing[f"{delay_event}-end"], lines
                after = combo.selected_text()
                assert after == expected_value and combo.iface_expand_collapse.CurrentExpandCollapseState == 0
                print(json.dumps(dict(before=before, after=after, collapsed=True, events=lines)), flush=True)
            finally:
                if app.poll() is None:
                    app.terminate()
                app.wait(timeout=5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site-dir", type=Path, help="load dependencies and .pth files from this directory")
    parser.add_argument("scenario", choices=["open", "selection", "graph-uncapped", "graph-capped"])
    parser.add_argument("fixture", type=Path)
    parser.add_argument("probe", nargs=argparse.REMAINDER, help="probe command before PID and mode")
    args = parser.parse_args()
    if not args.probe:
        parser.error("supply the probe command after the fixture path")
    if os.name != "nt":
        parser.error("run in an interactive Windows desktop session")
    if args.site_dir:
        site.addsitedir(str(args.site_dir))
    check(args.fixture, args.probe, args.scenario)


if __name__ == "__main__":
    main()
