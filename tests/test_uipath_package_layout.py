"""`--layout package`(ワークフロー 1 本を 1 モジュール、部品は pad2py_runtime)。"""

import subprocess
import sys

from dump_daemon.uipath_codegen import _render_project, generate_project_from_json
from dump_daemon.uipath_codegen.package import generate_project_package, write_project_package

_NS = (
    'xmlns="http://schemas.microsoft.com/netfx/2009/xaml/activities" '
    'xmlns:ui="http://schemas.uipath.com/workflow/activities" '
    'xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"'
)


def _project(tmp_path):
    tmp_path.mkdir(exist_ok=True)
    (tmp_path / "Main.xaml").write_text(
        f'<Activity {_NS} x:Class="Main"><Sequence>'
        '<Sequence.Variables><Variable x:TypeArguments="x:String" Name="res" /></Sequence.Variables>'
        '<ui:InvokeWorkflowFile WorkflowFileName="Sub.xaml"><ui:InvokeWorkflowFile.Arguments>'
        '<InArgument x:TypeArguments="x:String" x:Key="in_text">abc</InArgument>'
        '<OutArgument x:TypeArguments="x:String" x:Key="out_text">[res]</OutArgument>'
        "</ui:InvokeWorkflowFile.Arguments></ui:InvokeWorkflowFile>"
        '<ui:LogMessage Level="Info" Message="[&quot;got &quot; &amp; res]" />'
        "</Sequence></Activity>",
        encoding="utf-8",
    )
    (tmp_path / "Sub.xaml").write_text(
        f'<Activity {_NS} x:Class="Sub"><x:Members>'
        '<x:Property Name="in_text" Type="InArgument(x:String)" />'
        '<x:Property Name="out_text" Type="OutArgument(x:String)" />'
        "</x:Members><Sequence><Assign>"
        '<Assign.To><OutArgument x:TypeArguments="x:String">[out_text]</OutArgument></Assign.To>'
        '<Assign.Value><InArgument x:TypeArguments="x:String">[in_text &amp; CStr(12)]</InArgument></Assign.Value>'
        "</Assign></Sequence></Activity>",
        encoding="utf-8",
    )
    (tmp_path / "project.json").write_text('{"main": "Main.xaml"}', encoding="utf-8")
    return tmp_path


def test_package_layout_runs_like_the_single_file(tmp_path):
    project = _project(tmp_path / "Demo-Proj")
    single = tmp_path / "single.py"
    single.write_text(generate_project_from_json(project), encoding="utf-8")
    write_project_package(project, tmp_path / "out")
    runs = [
        subprocess.run([sys.executable, str(single)], capture_output=True, text=True, timeout=60),
        subprocess.run(
            [sys.executable, "-m", "demo_proj"], capture_output=True, text=True, timeout=60, cwd=tmp_path / "out"
        ),
    ]
    for run in runs:
        assert run.returncode == 0, run.stderr
    assert [run.stderr.split(" INFO ", 1)[1] for run in runs] == ["got abc12\n"] * 2


def test_package_layout_keeps_function_bodies_and_imports_only_used_names(tmp_path):
    project = _project(tmp_path)
    files = generate_project_package(project, "pkg")
    assert sorted(files) == [
        "pad2py_runtime/__init__.py", "pad2py_runtime/vb.py",
        "pkg/Main.py", "pkg/Sub.py", "pkg/__init__.py", "pkg/__main__.py",
    ]  # Web を使わないので web.py は無い
    _, workflows = _render_project(project / "Main.xaml", project)
    for name, _, function in workflows:  # 関数は 1 ファイルの出力と同じ行
        assert "\n".join(function) in files[f"pkg/{name}.py"]
    assert "def _vb_cstr(" in files["pad2py_runtime/vb.py"]
    assert files["pkg/Main.py"].startswith("import logging\n\nfrom pad2py_runtime.vb import _vb_cstr\n\nfrom .Sub import Sub\n")
    assert files["pkg/Sub.py"].startswith("from pad2py_runtime.vb import _vb_cstr\n\n\ndef Sub(")
    for source in files.values():
        compile(source, "<generated>", "exec")
