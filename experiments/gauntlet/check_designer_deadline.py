"""Observe the original PAD Designer flow against a 24-second delayed save button."""
import argparse
import ctypes
from ctypes import wintypes
import json
from pathlib import Path
import subprocess
import sys
import threading
import time
import uuid


def run(gauntlet, output, launch):
    user32 = ctypes.windll.user32
    callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.FindWindowW.argtypes = (wintypes.LPCWSTR, wintypes.LPCWSTR)
    user32.FindWindowW.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    user32.GetClassNameW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    user32.SendMessageTimeoutW.argtypes = (
        wintypes.HWND, wintypes.UINT, wintypes.WPARAM, ctypes.c_void_p,
        wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t),
    )
    user32.IsWindowVisible.argtypes = (wintypes.HWND,)
    user32.EnumChildWindows.argtypes = (wintypes.HWND, callback, wintypes.LPARAM)

    if user32.FindWindowW(None, "Gauntlet"):
        raise RuntimeError("Existing Gauntlet window found")

    stem = output / f"pad-native-deadline-{uuid.uuid4().hex[:8]}"
    count = stem.with_suffix(".tsv")
    cmd = [str(gauntlet), "--count-file", str(count), "--mode", "late-button", "--delay-ms", "24000"]
    app = subprocess.Popen(cmd)
    observed = {}
    done = threading.Event()
    try:
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            window = user32.FindWindowW(None, "Gauntlet")
            pid = wintypes.DWORD()
            if window:
                user32.GetWindowThreadProcessId(window, ctypes.byref(pid))
                if pid.value == app.pid and count.exists():
                    break
            time.sleep(.01)
        else:
            raise RuntimeError("Gauntlet window unavailable")
        ready = time.monotonic()

        def survey():
            found = False
            text_seen = False

            @callback
            def visit(handle, _):
                nonlocal found, text_seen
                name = ctypes.create_unicode_buffer(256)
                user32.GetClassNameW(handle, name, len(name))
                kind = name.value.upper()
                is_button = ".BUTTON." in kind and user32.IsWindowVisible(handle)
                is_edit = ".EDIT." in kind
                if is_button or is_edit:
                    value = ctypes.create_unicode_buffer(256)
                    received = ctypes.c_size_t()
                    if user32.SendMessageTimeoutW(
                        handle, 0x000D, len(value), ctypes.cast(value, ctypes.c_void_p),
                        2, 50, ctypes.byref(received),
                    ):
                        found = found or (is_button and value.value == "保存")
                        text_seen = text_seen or (is_edit and value.value == "Yamada")
                return True

            user32.EnumChildWindows(window, visit, 0)
            return found, text_seen

        def observe():
            while not done.is_set():
                button, text_seen = survey()
                now = round((time.monotonic() - ready) * 1000)
                if button:
                    observed.setdefault("button_ms", now)
                if text_seen:
                    observed.setdefault("input_ms", now)
                if button and text_seen:
                    return
                done.wait(.01)

        watcher = threading.Thread(target=observe)
        watcher.start()
        observed["button_present_at_dispatch"] = survey()[0]
        observed["dispatch_ms"] = round((time.monotonic() - ready) * 1000)
        try:
            observed.update(launch())
            watcher.join(timeout=26)
            observed["designer_end_ms"] = round((observed.pop("ended_monotonic") - ready) * 1000)
        finally:
            done.set()
            watcher.join()
    except Exception as exc:
        observed["error"] = repr(exc)
    finally:
        if app.poll() is None:
            app.terminate()
            app.wait(timeout=10)
    observed["count_file"] = count.name
    observed["events"] = count.read_text(encoding="utf-8-sig").splitlines() if count.exists() else None
    print(json.dumps(observed), flush=True)
    if "error" in observed or observed["events"] != [] or observed["button_present_at_dispatch"]:
        return 1
    if not any("Wait for window content" in error for error in observed.get("errors", [])):
        return 1
    times = [observed.get(key) for key in ("input_ms", "designer_end_ms", "button_ms")]
    return 0 if all(type(at) is int for at in times) and times[0] < times[1] < times[2] else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gauntlet", type=Path)
    parser.add_argument("flow", help="name of the open Designer flow")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if sys.platform != "win32":
        parser.error("run in an interactive Windows desktop session")
    args.output.mkdir(parents=True, exist_ok=True)
    from pywinauto import Desktop
    designers = [w for w in Desktop(backend="uia").windows()
                 if w.window_text() == "Power Automate | " + args.flow]
    if len(designers) != 1:
        raise RuntimeError("Expected exactly one matching Designer window")
    designer = designers[0]
    buttons = designer.descendants(control_type="Button")

    def name(button):
        return button.element_info.name

    start = next(button for button in buttons if name(button) == "Run")
    stop = next((button for button in buttons if name(button) == "Stop"), None)
    print("designer", designer.window_text(), "run", start.element_info.automation_id,
          "stop", stop is not None, flush=True)

    def execute():
        if stop is None or stop.is_enabled():
            raise RuntimeError("Designer must be idle before starting the trial")
        start.invoke()
        deadline = time.monotonic() + 35
        running = False
        while time.monotonic() < deadline:
            if stop.is_enabled():
                running = True
            elif running:
                break
            time.sleep(.05)
        else:
            if stop.is_enabled():
                stop.invoke()
            raise RuntimeError("Designer completion not observed")
        ended = time.monotonic()
        errors = [item.element_info.name for item in designer.descendants(control_type="ListItem")
                  if "error" in item.element_info.name.lower()]
        details = [item.element_info.name for item in designer.descendants(control_type="Text")
                   if any(term in item.element_info.name.lower() for term in ("failed", "not found", "error"))]
        return {"designer_idle": True, "ended_monotonic": ended, "errors": errors, "details": details[-10:]}

    return run(args.gauntlet.resolve(), args.output.resolve(), execute)


if __name__ == "__main__":
    raise SystemExit(main())
