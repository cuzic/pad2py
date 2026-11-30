"""Compare target-file evidence across PAD and generated Notepad saves."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
from time import monotonic, sleep
from threading import Thread

from dump_daemon.pad_action_lib import keyboard_actions
from dump_daemon.pad_action_lib.fcis_runtime import Expectation, Flow, Live, Observed, Replay, WindowsBackend, run
from experiments.gauntlet.eventpipe.capture_pad import error_items, open_trial, run_designer, wait_for

REFERENCE_VALUE = "Mori"
VALIDATION_VALUE = "Suzuki"
ACTIONS = ("UIAutomation.FocusWindow.FocusByTitleClass ", "MouseAndKeyboard.SendKeys.FocusAndSendKeys ")


def keys(value):
    return f"{{Control}}({{A}}){value}{{Control}}({{S}})"


def source(stem, value):
    return (
        f"UIAutomation.FocusWindow.FocusByTitleClass Title: $'''*{stem}*''' Class: $'''Notepad'''\n"
        f"MouseAndKeyboard.SendKeys.FocusAndSendKeys TextToSend: $'''{keys(value)}''' "
        "DelayBetweenKeystrokes: 10 SendTextAsHardwareKeys: False\n"
    )


def read(path):
    return path.read_text(encoding="utf-8-sig")


def file_state(before, after):
    return Observed((after,)) if before != after else Observed(())


def attribution(file_verdict, *, exclusive):
    return file_verdict if exclusive else "unobserved"


def waits_for_change(path, previous, *, timeout=2):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        value = read(path)
        if value != previous:
            return value
        sleep(0.05)
    return read(path)


@contextmanager
def opened_notepad(path, desktop):
    exe = Path(os.environ["WINDIR"]) / "System32" / "notepad.exe"
    process = subprocess.Popen([str(exe), str(path)])
    try:
        def find():
            matches = desktop.windows(title_re=f".*{path.stem}.*", class_name="Notepad")
            if len(matches) == 1:
                return matches[0]
            if len(matches) > 1:
                raise RuntimeError("Ambiguous test Notepad window")
            return None

        window = wait_for(find, f"Notepad {path.stem}", timeout=15)
        if window.element_info.process_id != process.pid:
            raise RuntimeError("Notepad reused another process. Cannot safely close the test document")
        yield window
    finally:
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=5)


def observe_journal(path, before, after, journal, expected):
    flow = Flow()
    conditions = (Expectation("target-content", "target-file", str(path), (expected,)),)
    with journal.open("x", encoding="utf-8") as stream:
        observer = lambda subject: file_state(before, after) if subject == str(path) else None
        result = run(flow, Live(WindowsBackend(), stream, observers={"target-file": observer}),
                     expectations=conditions)
    with journal.open(encoding="utf-8") as stream:
        assert run(flow, Replay(stream), expectations=conditions) == result
    return result.judgments[0].verdict


def fresh_pad(path, output, desktop):
    from dump_daemon import pad_ui_helpers as pad

    output.mkdir()
    path.write_text("baseline", encoding="utf-8")
    with opened_notepad(path, desktop):
        designer_source = source(path.stem, REFERENCE_VALUE)
        (output / "source.txt").write_text(designer_source, encoding="utf-8")
        name, designer = open_trial(designer_source, keys(REFERENCE_VALUE), output,
                                   action_prefixes=ACTIONS, name_prefix="pad2py_notepad")
        start = wait_for(lambda: pad.find_descendant(designer, "Button", name="Run"), "Designer Run")
        stop = wait_for(lambda: pad.find_descendant(designer, "Button", name="Stop"), "Designer Stop")
        before = read(path)
        designer.set_focus()
        running_seen = run_designer(start, stop, completed=lambda: read(path) != before)
        after = waits_for_change(path, before)
        errors = error_items(designer)
        if errors or before != "baseline" or after != REFERENCE_VALUE:
            raise RuntimeError(f"PAD Notepad save mismatch: {errors}, saved={after!r}")
    return {"designer": name, "target": str(path), "before": before, "after": after, "errors": errors,
            "designer_running_seen": running_seen}


class ResponseLost(RuntimeError):
    pass


def generated_save(path: Path, script: Path, desktop, *, lose_response=False, competing_write=None):
    with opened_notepad(path, desktop):
        before_mtime = path.stat().st_mtime_ns
        original = keyboard_actions.send_text

        def send(*args, **kwargs):
            if competing_write is None:
                original(*args, **kwargs)
            else:
                starts = monotonic()
                writer = Thread(target=competing_write)
                writer.start()
                try:
                    original(*args, **kwargs)
                    finished = monotonic()
                finally:
                    writer.join(timeout=5)
                assert not writer.is_alive()
                assert starts < competing_write.at < finished, "The other writer must overlap dispatch"
            if lose_response:
                raise ResponseLost

        keyboard_actions.send_text = send
        dispatch = "complete"
        try:
            runpy.run_path(str(script))
        except ResponseLost:
            dispatch = "unknown"
        finally:
            keyboard_actions.send_text = original
        wait_for(lambda: True if path.stat().st_mtime_ns != before_mtime else None,
                 f"Notepad write for {path.stem}", timeout=5)
        return dispatch


def compare(output, scripts, desktop):
    for case in ("normal", "foreign-first", "wrong-target", "duplicate", "same-target", "same-target-overlap", "lost-reply"):
        base = output / case
        base.mkdir()
        a = base / f"pad2py-oracle-{case}-a.txt"
        b = base / f"pad2py-oracle-{case}-b.txt"
        for path in (a, b):
            path.write_text("baseline", encoding="utf-8")
        before = read(a)
        sends = []
        if case in ("wrong-target", "foreign-first"):
            sends.append("b")
            generated_save(b, scripts / f"{case}-b.py", desktop)
        dispatch = "not_sent"
        intermediate = None
        foreign_write = None
        competing_write = None
        if case == "same-target":
            # A different process can make the same content visible at the same path.
            subprocess.run([sys.executable, "-c", "from pathlib import Path; import sys; "
                            "Path(sys.argv[1]).write_text(sys.argv[2], encoding='utf-8')",
                            str(a), VALIDATION_VALUE], check=True)
            foreign_write = read(a)
        if case == "same-target-overlap":
            def competing_write():
                sleep(0.08)
                a.write_text(VALIDATION_VALUE, encoding="utf-8")
                competing_write.at = monotonic()
        if case not in ("wrong-target", "same-target"):
            sends.append("a")
            dispatch = generated_save(a, scripts / f"{case}-a.py", desktop, lose_response=case == "lost-reply",
                                      competing_write=competing_write)
        if case == "duplicate":
            intermediate = {"content": read(a), "mtime_ns": a.stat().st_mtime_ns}
            sends.append("a")
            generated_save(a, scripts / f"{case}-a.py", desktop)
        after = read(a)
        verdict = observe_journal(a, before, after, base / "observe.jsonl", VALIDATION_VALUE)
        assert verdict == ("unobserved" if case == "wrong-target" else "confirmed"), (case, after)
        assert read(b) == (VALIDATION_VALUE if case in ("wrong-target", "foreign-first") else "baseline")
        exact_attribution = attribution(verdict, exclusive=case not in ("same-target", "same-target-overlap", "duplicate"))
        assert dispatch == {"wrong-target": "not_sent", "same-target": "not_sent",
                            "lost-reply": "unknown"}.get(case, "complete")
        report = dict(case=case, target=str(a), before=before, after=after, foreign=read(b),
                      dispatch=dispatch, sends=sends, content=verdict, attribution=exact_attribution,
                      intermediate=intermediate, after_mtime_ns=a.stat().st_mtime_ns, foreign_write=foreign_write,
                      overlapping_writer=competing_write is not None)
        (base / "report.json").write_text(json.dumps(report) + "\n", encoding="utf-8")
        print(json.dumps(report), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("scripts", type=Path)
    args = parser.parse_args()
    if sys.platform != "win32":
        parser.error("Use a Windows interactive session")

    from pywinauto import Desktop

    desktop = Desktop(backend="uia")
    if desktop.windows(class_name="Notepad"):
        raise RuntimeError("Close existing Notepad windows before the isolated fixture")
    root = args.output.resolve()
    root.mkdir(parents=True, exist_ok=False)
    references = []
    for role in ("a", "b"):
        try:
            refs = fresh_pad(root / f"pad2py-oracle-native-{role}.txt", root / f"pad-{role}", desktop)
            references.append(refs)
            (root / f"pad-{role}" / "report.json").write_text(json.dumps(refs) + "\n", encoding="utf-8")
            print(json.dumps(refs), flush=True)
        except Exception as error:
            print(json.dumps({"native_blocker": repr(error), "fresh_trials_completed": len(references)}), flush=True)
            break
    compare(root, args.scripts, desktop)
    if len(references) != 2:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
