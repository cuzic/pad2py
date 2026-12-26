"""Exercise the generated Designer flow against Gauntlet."""
import argparse
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import runpy
import site
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic
from zipfile import BadZipFile, ZipFile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("gauntlet", type=Path)
parser.add_argument("converted", type=Path)
parser.add_argument("runtime", type=Path, help="runtime ZIP, or the installed truestep-actions wheel with --installed-wheel")
parser.add_argument("count", type=Path, help="new count file for the trial")
parser.add_argument("--mode", choices=("deadline", "plain", "late"), default="deadline")
parser.add_argument("--site-dir", action="append", default=[])
parser.add_argument("--installed-wheel", action="store_true", help="exercise the runtime installed in this environment")
parser.add_argument("--core-wheel", type=Path, help="with --installed-wheel: the installed truestep wheel")
parser.add_argument("--designer-source", type=Path,
                    help="strictly reconvert this Designer input and verify the generated Python before running")
parser.add_argument("--dispatch-report", type=Path, help="run the experimental dispatch and write its evidence JSON")
args = parser.parse_args()
if args.installed_wheel and args.core_wheel is None:
    parser.error("--installed-wheel requires --core-wheel")
if args.designer_source is not None and not args.installed_wheel:
    parser.error("--designer-source requires --installed-wheel")
if args.dispatch_report is not None:
    if not args.installed_wheel:
        parser.error("--dispatch-report requires --installed-wheel")
    if args.dispatch_report.exists() or args.dispatch_report.resolve() == args.count.resolve():
        parser.error("--dispatch-report requires a separate new output file")
if sys.platform != "win32":
    parser.error("run in an interactive Windows desktop session")
if args.count.exists():
    parser.error("count file already exists")
for directory in args.site_dir:
    site.addsitedir(directory)
if not args.installed_wheel:
    sys.path.insert(0, str(args.runtime.resolve()))
from pywinauto import Desktop
from pywinauto.timings import TimeoutError
from truestep_actions import ui_selector_actions as ui

if args.installed_wheel:
    import truestep.pad.action_rules as rules

    # 生成コードが実行のときに使う部品(truestep_actions)と、待機の決まり・変換の CLI を持つ本体(truestep)の両方を照合する
    for module_file, wheel_path, label in (
        (ui.__file__, args.runtime, "truestep_actions"),
        (rules.__file__, args.core_wheel, "truestep"),
    ):
        installed = Path(module_file).resolve()
        if not installed.is_relative_to(Path(sys.prefix).resolve()):
            parser.error("the wait runtime must be installed in this Python environment")
        package = next(parent for parent in installed.parents if parent.name == label)
        try:
            with ZipFile(wheel_path) as wheel:
                installed_files = {
                    path.relative_to(package.parent).as_posix(): path
                    for path in package.rglob("*")
                    if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc"
                }
                wheel_files = [name for name in wheel.namelist()
                               if name.startswith(f"{label}/") and not name.endswith("/")]
                if len(wheel_files) != len(installed_files) or set(installed_files) != set(wheel_files):
                    parser.error(f"the installed {label} package file list differs from the supplied wheel")
                for name, path in sorted(installed_files.items()):
                    if path.read_bytes() != wheel.read(name):
                        parser.error(f"the installed package differs from the supplied wheel at {name}")
        except (OSError, BadZipFile) as error:
            parser.error(f"cannot read the installed package or wheel: {error}")
    print("runtime_from_installed_wheel=true", flush=True)

if args.designer_source is not None:
    from truestep.cli import main as convert_main

    with TemporaryDirectory() as directory:
        expected = Path(directory) / "converted.py"
        conversion_options = ["--experimental-ui-dispatch"] if args.dispatch_report is not None else []
        if convert_main(["--strict", *conversion_options, str(args.designer_source), "-o", str(expected)]) != 0:
            parser.error("could not strictly convert the Designer source")
        try:
            if args.converted.read_bytes() != expected.read_bytes():
                parser.error("the generated Python differs from strict conversion of the Designer source")
        except OSError as error:
            parser.error(f"cannot read the generated Python: {error}")
    print("generated_matches_designer_source=true", flush=True)

for artifact in (args.runtime, args.converted):
    print(f"{artifact.name}_sha256={sha256(artifact.read_bytes()).hexdigest()}", flush=True)
desktop = Desktop(backend="uia")
if desktop.windows(title="Gauntlet"):
    raise RuntimeError("Existing Gauntlet window found")
count = args.count.resolve()
original_wait = ui.wait_for_selector
original_element_wait = getattr(ui, "wait_for_window_element", None)
timings = {}
wait_errors = (TimeoutError,)
if args.dispatch_report is not None:
    from truestep_actions import ui_dispatch

    original_invoke = ui_dispatch.invoke_button
    wait_errors += (ui_dispatch.ButtonDispatchError,)

    def observe_dispatch(path, *, timeout):
        if timings or timeout != 5 or path[-1].get("title") != "保存" or path[-1].get("control_type") != "Button":
            raise AssertionError("Expected one five-second save dispatch")
        target = window.child_window(title="保存", control_type="Button")
        if args.mode == "late" and ui.element_exists(target):
            raise AssertionError("Delayed button already present before the generated dispatch")
        timings.update(selector=target, started=monotonic())
        try:
            result = original_invoke(path, timeout=timeout)
            timings["dispatch"] = result
            timings["timed_out"] = result.status == "not_sent" and result.reason == "deadline"
            return result
        finally:
            timings["ended"] = monotonic()

command = [str(args.gauntlet.resolve()), "--count-file", str(count)]
if args.mode != "plain":
    command.extend(["--mode", "late-button", "--delay-ms", "11000" if args.mode == "deadline" else "3500"])
with subprocess.Popen(command) as app:
    try:
        window = desktop.window(title="Gauntlet", process=app.pid)
        original_wait(window, "exists", desired=True, timeout=10, require_wrapper=True)

        def observe_wait(selector, criterion, desired, timeout, run):
            if timings:
                raise AssertionError("Expected the generated flow to wait for the save button once")
            target = selector.criteria[-1]
            if (
                target.get("title") != "保存" or target.get("control_type") != "Button"
                or criterion != "exists" or desired is not True or timeout != 5
            ):
                raise AssertionError("Expected the generated five-second save button existence wait")
            if args.mode == "late" and ui.element_exists(selector):
                raise AssertionError("Delayed button already present before the generated wait")
            timings["selector"] = selector
            timings["started"] = monotonic()
            try:
                return run()
            except TimeoutError:
                timings["timed_out"] = True
                raise
            finally:
                timings["ended"] = monotonic()

        def verify_wait(selector, criterion, *, desired, timeout, **options):
            if options:
                raise AssertionError("Unexpected options on generated save button wait")
            return observe_wait(selector, criterion, desired, timeout, lambda: original_wait(
                selector, criterion, desired=desired, timeout=timeout,
            ))

        def verify_element_wait(window, element, *, present, timeout):
            return observe_wait(element, "exists", present, timeout, lambda: original_element_wait(
                window, element, present=present, timeout=timeout,
            ))

        ui.wait_for_selector = verify_wait
        if original_element_wait is not None:
            ui.wait_for_window_element = verify_element_wait
        if args.dispatch_report is not None:
            ui_dispatch.invoke_button = observe_dispatch
        try:
            runpy.run_path(str(args.converted), run_name="__main__")
        except wait_errors as error:
            dispatch_timeout = args.dispatch_report is not None and isinstance(error, ui_dispatch.ButtonDispatchError)
            if args.mode != "deadline" or not timings.get("timed_out") or (
                not dispatch_timeout and str(error) not in (
                    "PAD UI wait timed out (exists)", "PAD UI wait timed out (window content)",
                )
            ):
                raise
        else:
            if args.mode == "deadline":
                raise AssertionError("Expected the generated wait to time out")
        if not timings:
            raise AssertionError("The generated flow did not wait for the save button")
        elapsed = (timings["ended"] - timings["started"]) * 1000
        if args.mode == "deadline":
            assert 5000 <= elapsed <= 6500, elapsed
            original_wait(timings["selector"], "exists", desired=True, timeout=10)
            appears = (monotonic() - timings["started"]) * 1000
            assert appears > elapsed
            assert not count.read_text(encoding="utf-8-sig").strip()
            print(f"PASS timeout_ms={elapsed:.0f} button_observed_ms={appears:.0f} saves=0 wrong=0")
        else:
            events = count.read_text(encoding="utf-8-sig").splitlines()
            assert len(events) == 1, events
            kind, number, _, source, value = events[0].split("\t")
            assert (kind, number, source, value) == ("save", "1", "btnSave#1", "Yamada"), events
            print(f"PASS {args.mode} wait_ms={elapsed:.0f} saved=Yamada wrong=0")
    finally:
        ui.wait_for_selector = original_wait
        if original_element_wait is not None:
            ui.wait_for_window_element = original_element_wait
        if args.dispatch_report is not None:
            ui_dispatch.invoke_button = original_invoke
        if app.poll() is None:
            app.terminate()
        app.wait(timeout=5)

if args.dispatch_report is not None:
    report = {
        "dispatch": asdict(timings["dispatch"]),
        "count_sha256": sha256(count.read_bytes()).hexdigest(),
        "generated_sha256": sha256(args.converted.read_bytes()).hexdigest(),
        "gauntlet_sha256": sha256(args.gauntlet.read_bytes()).hexdigest(),
        "wheel_sha256": sha256(args.runtime.read_bytes()).hexdigest(),
        "post_deadline_button": args.mode == "deadline",
    }
    with args.dispatch_report.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2)
        stream.write("\n")
