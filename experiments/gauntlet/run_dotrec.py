"""Run one dotrec UIA trial against a newly launched Gauntlet on Windows."""
import argparse
import ctypes
from ctypes import wintypes
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import time
from uuid import uuid4


def hash_file(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def wait_for_gauntlet(app: subprocess.Popen, count: Path) -> None:
    user32 = ctypes.WinDLL("user32")
    callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = (callback, wintypes.LPARAM)
    user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    found = False

    @callback
    def visit(window, _):
        nonlocal found
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(window, ctypes.byref(pid))
        if pid.value == app.pid:
            title = ctypes.create_unicode_buffer(32)
            user32.GetWindowTextW(window, title, len(title))
            found = title.value == "Gauntlet"
        return not found

    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if app.poll() is not None:
            raise RuntimeError(f"Gauntlet exited with status {app.returncode}")
        if count.is_file():
            user32.EnumWindows(visit, 0)
            if found:
                return
        time.sleep(0.01)
    raise TimeoutError("Gauntlet window did not appear")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gauntlet", type=Path, required=True)
    parser.add_argument("--dotnet", type=Path, required=True)
    parser.add_argument("--cli", type=Path, required=True)
    parser.add_argument("--ir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--mode", action="append", choices=("late-button", "recreate", "duplicate-first"),
                        help="Gauntlet mode, repeatable (default: plain, or late-button with --delay-ms)")
    parser.add_argument("--delay-ms", type=int, help="Delay before creation or between replacements")
    parser.add_argument("--observe-after-ms", type=int, default=0,
                        help="Keep Gauntlet running this long after the replay exits")
    args = parser.parse_args(argv)
    if sys.platform != "win32":
        parser.error("run in an interactive Windows session")
    if args.delay_ms is not None and args.delay_ms <= 0:
        parser.error("--delay-ms must be positive")
    if args.observe_after_ms < 0:
        parser.error("--observe-after-ms must be nonnegative")
    for path in (args.gauntlet, args.dotnet, args.cli, args.ir):
        if not path.is_file():
            parser.error(f"file not found: {path}")

    args.output.mkdir(parents=True, exist_ok=True)
    trial = args.output.resolve() / uuid4().hex
    trial.mkdir()
    count = trial / "count.tsv"
    trace = trial / "trace.json"
    console = trial / "console.log"
    report_path = trial / "report.json"
    gauntlet = args.gauntlet.resolve()
    command = [str(gauntlet), "--count-file", str(count)]
    modes = args.mode or (["late-button"] if args.delay_ms is not None else [])
    if modes:
        command.extend(["--mode", ",".join(modes)])
    if args.delay_ms is not None:
        command.extend(["--delay-ms", str(args.delay_ms)])
    report = {
        "count_file": str(count), "trace_file": str(trace), "console_log": str(console),
        "report_file": str(report_path), "gauntlet_command": command,
    }
    try:
        dotnet = args.dotnet.resolve()
        cli = args.cli.resolve()
        ir = args.ir.resolve()
        inputs = [gauntlet, dotnet, cli, ir]
        for name in ("dotrec-dsl.dll", "dotrec-uia.dll"):
            library = cli.with_name(name)
            if library.is_file():
                inputs.append(library)
        report["input_sha256"] = {str(path): hash_file(path) for path in dict.fromkeys(inputs)}
        with (
            console.open("wb") as log,
            subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT) as app,
        ):
            report["gauntlet_pid"] = app.pid
            try:
                wait_for_gauntlet(app, count)
                dotrec_command = [
                    str(dotnet), str(cli), "run-graph", str(ir),
                    "--pid", str(app.pid), "--backends", "uia", "--accept-unverified", "--trace", str(trace),
                ]
                report["dotrec_command"] = dotrec_command
                result = subprocess.run(dotrec_command, timeout=45, check=False, stdout=log, stderr=subprocess.STDOUT)
                report["dotrec_finished_at"] = datetime.now(timezone.utc).isoformat()
                report["dotrec_exit"] = result.returncode
                if args.observe_after_ms:
                    try:
                        app.wait(timeout=args.observe_after_ms / 1000)
                    except subprocess.TimeoutExpired:
                        report["observed_after_ms"] = args.observe_after_ms
            finally:
                app_exit = app.poll()
                if app_exit is None:
                    app.terminate()
                else:
                    report["gauntlet_exit"] = app_exit
            if app_exit is not None:
                raise RuntimeError(f"Gauntlet exited with status {app_exit} during the trial")
        exit_code = result.returncode
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
        report["runner_error"] = str(error)
        exit_code = 2
    try:
        button_events = count.with_name("count.tsv.button-events.tsv")
        report["artifact_sha256"] = {
            path.name: hash_file(path) for path in (count, trace, button_events, console) if path.is_file()
        }
        missing = [path.name for path in (count, trace) if path.name not in report["artifact_sha256"]]
        if missing and "runner_error" not in report:
            report["runner_error"] = f"Missing trial artifacts: {', '.join(missing)}"
            exit_code = 2
    except OSError as error:
        report["artifact_hash_error"] = str(error)
        exit_code = 2
    report = {"exit": exit_code, **report}
    payload = json.dumps(report)
    try:
        pending_report = report_path.with_suffix(".json.tmp")
        pending_report.write_text(payload + "\n", encoding="utf-8")
        pending_report.replace(report_path)
    except OSError as error:
        report["exit"] = 2
        report["report_write_error"] = str(error)
        payload = json.dumps(report)
    print(payload)
    return report["exit"]


if __name__ == "__main__":
    raise SystemExit(main())
