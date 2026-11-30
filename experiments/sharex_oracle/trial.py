"""Capture a PAD Hash checker action, then verify its pad2py conversion."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path
import re
import runpy
import subprocess
import sys
from dataclasses import asdict

from dump_daemon.pad_action_lib.fcis_runtime import Expectation, Flow, Live, Observed, Replay, WindowsBackend, run

from experiments.gauntlet.eventpipe.capture_pad import error_items, open_trial, run_designer, wait_for

TITLE = "ShareX - Hash checker"
CHECK = "btnStartHashCheck"
RESULT = "txtResult"
PREFIXES = ("WAIT (UIAutomation.WaitForWindowContent.WindowToContainElement ", "UIAutomation.PressButton ")


def pad_source(template: str) -> str:
    _, suffix = template.split("\n{", 1)
    outer = json.loads("{" + suffix)
    symbol = next(item for item in outer["ControlRepositorySymbols"] if item["Name"] == "appmask")
    repo = json.loads(symbol["Repository"])
    screen, = repo["Screens"]
    button = next(item for item in screen["Controls"] if item["ElementTypeName"] == "Button")
    screen["Name"] = TITLE
    screen["ScreenShot"] = None
    screen["ScreenshotPath"] = None
    screen["Controls"] = [button]
    screen["Selectors"][0]["Elements"][0]["Attributes"][0].update(Value=TITLE)
    button["Name"] = "Check"
    button["ScreenShot"] = None
    button["ScreenshotPath"] = None
    stage = button["Selectors"][0]["Elements"][-1]
    stage["Name"] = "Check"
    stage["Attributes"][0].update(Name="Id", Value=CHECK)
    button["Selectors"][0]["Elements"] = [stage]
    symbol["Repository"] = json.dumps(repo, ensure_ascii=False)
    control = f"appmask['{TITLE}']['Check']"
    return (f"{PREFIXES[0]}Element: {control}) FOR 8\n\n"
            f"UIAutomation.PressButton Button: {control} Simulate: False\n\n"
            f"# [ControlRepository][PowerAutomateDesktop]\n\n{json.dumps(outer, ensure_ascii=False)}\n")


def match_hash(text: str, digest: str) -> bool:
    return digest in re.findall(r"(?<![0-9a-f])[0-9a-f]{64}(?![0-9a-f])", text.lower())


@contextmanager
def prepared_checker(exe, output, value, *, stale=False):
    from pywinauto import Desktop
    from pywinauto.findwindows import ElementNotFoundError

    desktop = Desktop(backend="uia")
    if desktop.windows(title=TITLE):
        raise RuntimeError("An existing ShareX Hash checker is open")
    seed = (output / "seed.txt").resolve()
    target = (output / "input.txt").resolve()
    seed.write_text("Unrelated seed file", encoding="utf-8")
    target.write_bytes(value.encode("utf-8"))
    digest = sha256(target.read_bytes()).hexdigest()
    app = subprocess.Popen([str(exe), "-portable", "-multi", "-nohotkeys", "-HashCheck", str(seed)],
                           cwd=exe.parent)
    try:
        form = desktop.window(title=TITLE, process=app.pid)
        form.wait("visible", timeout=15)
        algorithm = form.child_window(auto_id="cbHashType", control_type="ComboBox").wrapper_object()
        def sha256_label():
            try:
                combo = Desktop(backend="win32").window(handle=algorithm.handle).wrapper_object()
            except ElementNotFoundError:
                return None
            return next(((combo, index) for index, label in enumerate(combo.item_texts())
                         if "".join(ch for ch in label.upper() if ch.isalnum()) == "SHA256"), None)

        selection = sha256_label()
        if selection is not None:
            combo, index = selection
            combo.select(index)
        field = form.child_window(auto_id="txtFilePath", control_type="Edit").wrapper_object()
        field.set_edit_text(str(target))
        if field.get_value() != str(target):
            raise RuntimeError("ShareX did not accept the synthetic file path")
        result = form.child_window(auto_id=RESULT, control_type="Edit").wrapper_object()
        if stale:
            form.child_window(auto_id=CHECK, control_type="Button").invoke()
            wait_for(lambda: True if match_hash(result.get_value(), digest) else None,
                     "the previous SHA-256", timeout=10)
        elif match_hash(result.get_value(), digest):
            raise RuntimeError("Expected digest already appeared before the tested Check")
        yield result, digest
    finally:
        if app.poll() is None:
            app.terminate()
        app.wait(timeout=5)


def capture_pad(args):
    from dump_daemon import pad_ui_helpers as pad

    source = pad_source(args.input.read_text(encoding="utf-8-sig"))
    (args.output / "created.txt").write_text(source, encoding="utf-8")
    name, designer = open_trial(source, None, args.output, action_prefixes=PREFIXES,
                               name_prefix="pad2py_sharex")
    spec = pad.as_window_specification(designer)
    start = spec.child_window(auto_id="StartFlowButton", control_type="Button").wrapper_object()
    stop = spec.child_window(title="Stop", control_type="Button").wrapper_object()
    with prepared_checker(args.exe, args.output, args.value) as (result, digest):
        before = result.get_value()
        designer.set_focus()
        print(json.dumps({"designer": name, "stage": "running", "before": before}), flush=True)
        try:
            seen = run_designer(start, stop, completed=lambda: match_hash(result.get_value(), digest),
                                activate=None)
        except RuntimeError:
            print(json.dumps({"designer_errors": error_items(designer), "result": result.get_value()},
                             ensure_ascii=False), flush=True)
            raise
        text = wait_for(lambda: result.get_value() if match_hash(result.get_value(), digest) else None,
                        "ShareX SHA-256", timeout=10)
        errors = error_items(designer)
        if errors:
            raise RuntimeError(f"Designer reported errors: {errors}")
        return {"engine": "pad", "designer": name, "running_seen": seen, "digest": digest, "uia": text, "before": before}


def fresh_hash(before: str, after: str) -> Observed:
    hashes = re.findall(r"(?<![0-9a-f])[0-9a-f]{64}(?![0-9a-f])", after.lower())
    if len(hashes) != 1 or match_hash(before, hashes[0]):
        return Observed(())
    return Observed((hashes[0],))


def evaluate(before, text, expected, path):
    flow = Flow()
    expectations = (Expectation("sharex-sha256", "uia", RESULT, (expected,)),)
    with path.open("x", encoding="utf-8") as stream:
        observer = lambda _: fresh_hash(before, text)
        state = run(flow, Live(WindowsBackend(), stream, observers={"uia": observer}), expectations=expectations)
    with path.open(encoding="utf-8") as stream:
        assert run(flow, Replay(stream), expectations=expectations) == state
    return asdict(state.judgments[0])


def verify_python(args):
    value = "Different ShareX input" if args.case == "wrong-file" else args.value
    with prepared_checker(args.exe, args.output, value, stale=args.case == "stale") as (result, digest):
        before = result.get_value()
        runpy.run_path(str(args.input.resolve()))
        text = wait_for(lambda: result.get_value() if match_hash(result.get_value(), digest) else None,
                        "ShareX SHA-256", timeout=10)
        expected = sha256(args.value.encode("utf-8")).hexdigest()
        judgment = evaluate(before, text, expected, args.output / "observe.jsonl")
        assert judgment["verdict"] == {"normal": "confirmed", "wrong-file": "refuted",
                                       "stale": "unobserved"}[args.case]
        return {"engine": "pad2py", "case": args.case, "digest": digest, "uia": text,
                "before": before, "expected": expected, "judgment": judgment}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("pad", "python"))
    parser.add_argument("exe", type=Path)
    parser.add_argument("input", type=Path, help="PAD template or generated Python")
    parser.add_argument("output", type=Path)
    parser.add_argument("--value", default="ShareX synthetic shared input")
    parser.add_argument("--case", choices=("normal", "wrong-file", "stale"), default="normal")
    args = parser.parse_args()
    if sys.platform != "win32":
        parser.error("Use an interactive Windows session")
    args.exe = args.exe.resolve()
    args.output.mkdir(parents=True, exist_ok=False)
    report = capture_pad(args) if args.mode == "pad" else verify_python(args)
    (args.output / "report.json").write_text(json.dumps(report, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
