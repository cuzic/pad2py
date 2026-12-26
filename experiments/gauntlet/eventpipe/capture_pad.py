"""Capture a fresh, isolated PAD Designer run with UIA, EventPipe, and TSV evidence."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from time import monotonic, sleep
from uuid import uuid4
from zipfile import ZipFile

from experiments.gauntlet.eventpipe_observer import EventPipeObserver
from experiments.gauntlet.save_oracle import learn, observe, read_ledger, rows

PAD_CONSOLE = Path(r"C:\Program Files (x86)\Power Automate Desktop\PAD.Console.Host.exe")
ACTIONS = ("UIAutomation.FocusTextField ", "MouseAndKeyboard.SendKeys.FocusAndSendKeys ",
           "WAIT (UIAutomation.WaitForWindowContent.WindowToContainElement ", "UIAutomation.PressButton ")


def wait_for(probe, description, *, timeout=30):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        value = probe()
        if value is not None:
            return value
        sleep(0.15)
    raise RuntimeError(f"Timed out waiting for {description}")


def pad_window(title):
    """Resolve the exact visible Win32 top-level window, then bind UIA by handle."""
    import win32gui
    from pywinauto import Desktop

    handle = win32gui.FindWindow(None, title)
    if handle and win32gui.IsWindowVisible(handle):
        return Desktop(backend="uia").window(handle=handle).wrapper_object()
    return None


def open_trial(source, expected, output, *, action_prefixes=ACTIONS, name_prefix="pad2py_eventpipe"):
    from truestep_actions import pad_ui_helpers as ui

    console = pad_window("Power Automate")
    if console is None:
        subprocess.Popen([str(PAD_CONSOLE)])
        console = wait_for(lambda: pad_window("Power Automate"), "PAD console")
    find_button = lambda name: ui.find_descendant(console, "Button", name=name)
    wait_for(lambda: find_button("New flow"), "New flow").invoke()
    edit = wait_for(lambda: ui.find_descendant_edit_by_name(console, "Flow name"), "Flow name")
    name = f"{name_prefix}_{uuid4().hex[:8]}"
    edit.set_edit_text(name)
    wait_for(lambda: find_button("Create"), "Create").invoke()
    designer = wait_for(lambda: pad_window(f"Power Automate | {name}"), name, timeout=45)
    wait_for(lambda: ui.find_descendant(designer, "List", name="Actions"), "Designer action list")
    ui.paste_dsl_into_action_list(designer, source)
    sleep(1)
    # A failed copy can leave the pasted clipboard text unchanged.
    ui.set_clipboard_text("pad2py-eventpipe-copy-probe")
    copied = ui.copy_action_list_as_text(designer)
    steps = [line.strip() for line in copied.split("# [ControlRepository]", 1)[0].splitlines() if line.strip()]
    if len(steps) != len(action_prefixes) or any(
        not line.startswith(prefix) for line, prefix in zip(steps, action_prefixes)
    ):
        raise RuntimeError("Designer clipboard round trip did not return the expected actions")
    if expected is not None and f"$'''{expected}'''" not in steps[1]:
        raise RuntimeError("Designer clipboard round trip changed the reference input")
    errors = error_items(designer)
    if errors:
        raise RuntimeError(f"Designer rejected the fixture: {errors}")
    (output / "roundtrip.txt").write_text(copied, encoding="utf-8")
    return name, designer


def error_items(designer):
    return [item.window_text() for item in designer.descendants(control_type="ListItem")
            if "error" in item.window_text().lower()]


def run_designer(start, stop, *, completed=None, activate=None):
    if stop.is_enabled() or not start.is_enabled():
        raise RuntimeError("Designer flow is not idle")
    (activate or start.invoke)()
    try:
        def first_signal():
            if stop.is_enabled():
                return "running"
            if completed is not None and completed():
                return "completed"
            return None

        signal = wait_for(first_signal, "PAD running or a verified effect", timeout=25 if completed else 15)
        if signal == "running":
            wait_for(lambda: True if not stop.is_enabled() else None, "PAD finished", timeout=40)
        return signal == "running"
    finally:
        if stop.is_enabled():
            stop.invoke()


def capture(args):
    from pywinauto import Desktop
    from truestep_actions import pad_ui_helpers as ui

    args.output.mkdir(parents=True, exist_ok=False)
    name, designer = open_trial(args.source.read_text(encoding="utf-8-sig"), args.value, args.output)
    start = wait_for(lambda: ui.find_descendant(designer, "Button", name="Run"), "Designer Run")
    stop = wait_for(lambda: ui.find_descendant(designer, "Button", name="Stop"), "Designer Stop")
    if stop.is_enabled() or not start.is_enabled():
        raise RuntimeError("The newly created Designer flow is not idle")
    desktop = Desktop(backend="uia")
    if desktop.windows(title="Gauntlet"):
        raise RuntimeError("Another Gauntlet window already exists")
    count = (args.output / "count.tsv").resolve()
    app = subprocess.Popen([str(args.gauntlet.resolve()), "--count-file", str(count)])
    try:
        window = desktop.window(title="Gauntlet", process=app.pid)
        window.wait("visible", timeout=10)
        field = window.child_window(auto_id="txtName", control_type="Edit")
        before = read_ledger(count)
        before_input = field.wrapper_object().get_value()
        with EventPipeObserver([args.dotnet, str(args.collector.resolve())], app.pid) as collector:
            if not collector.ready():
                raise RuntimeError("EventPipe was not ready before PAD started")
            run_designer(start, stop)
            errors = error_items(designer)
            after_input = field.wrapper_object().get_value()
            status_labels = [item.window_text() for item in window.descendants(control_type="Text")
                             if item.element_info.automation_id == "lblStatus"]
            observation = collector.observe("SaveCommitted")
            after = read_ledger(count)
            fact = observe(before, after)
            report = {
                "designer": name, "designer_idle": not stop.is_enabled(), "errors": errors,
                "input_before": before_input, "input_after": after_input, "ui_status": status_labels,
                "eventpipe_ready_before_run": True, "eventpipe_events": collector.events,
                "events": rows(after) if after is not None else None,
            }
            (args.output / "report.json").write_text(json.dumps(report, ensure_ascii=False) + "\n", encoding="utf-8")
            if (before_input != "" or after_input != args.value or observation is None
                    or fact is None or observation.values != fact.saved or fact.saved != (args.value,)
                    or fact.wrong or learn([(after, report)]).value != args.value):
                raise RuntimeError("Fresh PAD trial disagreed across input, EventPipe and TSV")
            with ZipFile(args.output / "native-reference.zip", "x") as archive:
                archive.write(count, "reported-count.tsv")
                archive.write(args.output / "report.json", "report.json")
                archive.write(args.output / "roundtrip.txt", "roundtrip.txt")
            print(json.dumps(report, ensure_ascii=False), flush=True)
    finally:
        app.terminate()
        app.wait(timeout=5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gauntlet", type=Path)
    parser.add_argument("collector", type=Path)
    parser.add_argument("source", type=Path)
    parser.add_argument("value")
    parser.add_argument("output", type=Path)
    parser.add_argument("--dotnet", default="dotnet")
    args = parser.parse_args()
    if sys.platform != "win32":
        parser.error("Use an interactive Windows Designer session")
    os.environ.setdefault("DOTNET_ROLL_FORWARD", "Major")
    capture(args)


if __name__ == "__main__":
    main()
