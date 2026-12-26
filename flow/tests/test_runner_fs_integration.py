"""Integration: a small converted-PAD-style file flow against the real Truestep.Flow.Fs server (skipped without dotnet)."""
import asyncio
import json
import pathlib
import shutil
import subprocess
import sys

import pytest

pytest.importorskip("mcp")
from truestep_pywinauto.runner.__main__ import run_file  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures" / "runner"
FS_PROJ = ROOT / "servers" / "Truestep.Flow.Fs"

pytestmark = [pytest.mark.skipif(shutil.which("dotnet") is None, reason="dotnet is not available"),
              pytest.mark.skipif(sys.platform == "win32", reason="the journal server locks with POSIX flock")]


@pytest.fixture(scope="module")
def fs_server(tmp_path_factory):
    r = subprocess.run(["dotnet", "build", str(FS_PROJ), "-c", "Release", "-v", "q", "--nologo"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    # the server refuses a journal on a file system that weakens fsync (some CI /tmp mounts do)
    probe = subprocess.run(["dotnet", "run", "--project", str(FS_PROJ), "-c", "Release", "--no-build", "--",
                            "--journal-dir", str(tmp_path_factory.mktemp("probe")), "--journal-allow-volatile"],
                           capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
    if "journal cannot be used" in probe.stderr:
        pytest.skip(probe.stderr.strip()[:300])
    return FS_PROJ


def make_binding(tmp_path, proj, caps):
    cmd = ["dotnet", "run", "--project", str(proj), "-c", "Release", "--no-build", "--",
           "--journal-dir", "$JOURNAL", "--journal-allow-volatile"]
    b = {"flowBinding": "0.2", "name": "test",
         "catalogs": [{"path": str(ROOT / "servers" / "catalog.json")}],
         "adapters": [{"path": str(FIX / "pad-fs.adapters.json")}],
         "servers": {"fs": {"transport": "stdio", "command": cmd, "version": "test"}},
         "capabilities": {c: {"server": "fs", "tool": t, "adapter": f"{c}/{t}"} for c, t in caps.items()}}
    p = tmp_path / "binding.json"
    p.write_text(json.dumps(b))
    return p


CAPS = {"pad.folder.create": "fs.create_folder", "pad.file.writeText": "fs.write_text",
        "pad.file.ifFile.exists": "fs.file_exists", "pad.file.copy": "fs.copy_file",
        "pad.file.delete": "fs.delete_file", "pad.file.readText": "fs.read_text",
        "pad.folder.getFiles": "fs.list_files"}


def test_file_flow_runs_against_fs_server(fs_server, tmp_path):
    sandbox = tmp_path / "sandbox"
    sandbox.mkdir()
    binding = make_binding(tmp_path, fs_server, CAPS)
    lines = []
    code, res = asyncio.run(run_file(FIX / "f1.program.json", binding, {"Base": str(sandbox)}, tmp_path / "state",
                                     out=lines.append))
    assert code == 0 and res.outcome == "succeeded", lines
    out = sandbox / "out"
    assert (out / "report_copy.txt").read_text() == "  Hello report  "
    assert (out / "upper.txt").read_text() == "HELLO REPORT"
    assert not (out / "report.txt").exists()                      # deleted by the flow
    assert res.variables["Copied"] == [str(out / "report_copy.txt")]
    assert sorted(pathlib.Path(p).name for p in res.variables["Listed"]) == ["report.txt", "report_copy.txt", "upper.txt"]
    assert res.variables["Err"]["code"] == "pad.file.DeleteFileError"       # adapter mapped FileNotFound
    assert res.variables["Err"]["toolCode"] == "FileNotFound"
    assert ("info", "delete failed as expected") in res.log


def test_uncaught_tool_error_fails_the_run_with_exit_1(fs_server, tmp_path):
    binding = make_binding(tmp_path, fs_server, CAPS)
    lines = []
    code, res = asyncio.run(run_file(FIX / "f_fail.program.json", binding, {"Base": str(tmp_path)},
                                     tmp_path / "state", out=lines.append))
    assert code == 1 and res.outcome == "failed"
    assert res.error["code"] == "pad.file.DeleteFileError" and res.error["position"] == "main.0#0"
    assert res.error["fanOut"] == {"index": 0, "count": 1}
