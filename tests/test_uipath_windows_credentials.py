"""Windows の本物の資格情報マネージャーで、GetSecureCredential の生成コードを 1 ファイル・vendor・package の形で走らせる。

pywin32 の無い所(Linux)では飛ばす。Windows CI で、模擬ではない win32cred と、pywin32 が入った環境での
basedpyright(知見381 で Linux では可とした reportMissingModuleSource が出ないこと)を確かめる。
"""

import os
import re
import shutil
import subprocess
import sys
import uuid

import pytest

win32cred = pytest.importorskip("win32cred")

from dump_daemon.uipath_codegen import generate_project_from_json
from dump_daemon.uipath_codegen.package import write_project_package
from dump_daemon.uipath_codegen.runtime_source import RUNTIME_DIR

_NS = (
    'xmlns="http://schemas.microsoft.com/netfx/2009/xaml/activities" '
    'xmlns:ui="http://schemas.uipath.com/workflow/activities" '
    'xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"'
)


def _project(path, target):
    path.mkdir()
    (path / "Main.xaml").write_text(
        f'<Activity {_NS} x:Class="Main"><Sequence><Sequence.Variables>'
        '<Variable x:TypeArguments="x:Boolean" Name="found" />'
        '<Variable x:TypeArguments="x:String" Name="u" />'
        '<Variable x:TypeArguments="x:String" Name="p" />'
        "</Sequence.Variables>"
        f'<ui:GetSecureCredential Target="{target}" CredentialType="Generic" PersistanceType="Enterprise" '
        'Result="[found]" Username="[u]" Password="[p]" />'
        '<ui:LogMessage Level="Info" Message="[found.ToString &amp; &quot;|&quot; &amp; u &amp; &quot;|&quot; &amp; p]" />'
        "</Sequence></Activity>",
        encoding="utf-8",
    )
    (path / "project.json").write_text('{"main": "Main.xaml"}', encoding="utf-8")
    return path


def _logged(run):
    assert run.returncode == 0, run.stderr
    return run.stderr.split(" INFO ", 1)[1].strip()


def _run_all_layouts(tmp_path, target):
    project = _project(tmp_path / "Cred-Proj", target)
    single = tmp_path / "single.py"
    single.write_text(generate_project_from_json(project), encoding="utf-8")
    write_project_package(project, tmp_path / "vendor")
    write_project_package(project, tmp_path / "package", runtime="package")
    env = {**os.environ, "PYTHONPATH": str(RUNTIME_DIR.parent)}

    def run(args, cwd=None, env=None):
        return subprocess.run(args, capture_output=True, text=True, timeout=60, cwd=cwd, env=env)

    return [
        _logged(run([sys.executable, str(single)])),
        _logged(run([sys.executable, "-m", "cred_proj"], cwd=tmp_path / "vendor")),
        _logged(run([sys.executable, "-m", "cred_proj"], cwd=tmp_path / "package", env=env)),
    ]


def test_get_secure_credential_reads_the_real_credential_manager_in_every_layout(tmp_path):
    target = f"pad2py-ci:{uuid.uuid4()}"
    win32cred.CredWrite(
        {
            "Type": win32cred.CRED_TYPE_GENERIC,
            "TargetName": target,
            "UserName": "bob",
            "CredentialBlob": "s3cr3t-日本語",
            "Persist": win32cred.CRED_PERSIST_ENTERPRISE,
        },
        0,
    )
    try:
        assert _run_all_layouts(tmp_path, target) == ["True|bob|s3cr3t-日本語"] * 3
    finally:
        win32cred.CredDelete(target, win32cred.CRED_TYPE_GENERIC, 0)


def test_get_secure_credential_missing_target_is_false_in_every_layout(tmp_path):
    assert _run_all_layouts(tmp_path, f"pad2py-ci-missing:{uuid.uuid4()}") == ["False||"] * 3


@pytest.mark.skipif(shutil.which("basedpyright") is None, reason="basedpyright が無い")
def test_package_output_has_no_basedpyright_errors_with_pywin32(tmp_path):
    project = _project(tmp_path / "Cred-Proj", "x")
    write_project_package(project, tmp_path / "src", runtime="package")
    (tmp_path / "pyproject.toml").write_text(
        # jan27 の研修テンプレートの basedpyright の設定と同じ
        '[tool.basedpyright]\ninclude = ["src"]\n'
        f'executionEnvironments = [{{ root = ".", extraPaths = ["src", "{RUNTIME_DIR.parent.as_posix()}"] }}]\n'
        'pythonVersion = "3.12"\n',
        encoding="utf-8",
    )
    run = subprocess.run(
        ["basedpyright", "--pythonpath", sys.executable],
        capture_output=True,
        text=True,
        timeout=300,
        cwd=tmp_path,
    )
    assert re.search(r"\b0 errors", run.stdout), run.stdout
