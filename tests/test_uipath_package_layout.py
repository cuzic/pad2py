"""`--layout package`(ワークフロー 1 本を 1 モジュール、部品は pad2py_runtime)。"""

import ast
import builtins
import keyword
import runpy
import subprocess
import sys

from dump_daemon.uipath_codegen import (
    _python_type,
    _split_workflow,
    _render_project,
    generate_project_from_json,
)
from dump_daemon.uipath_codegen.package import (
    RUNTIME_MODULES,
    _dsl_calls,
    _mark_unused,
    _top_level_names,
    _unshadow_types,
    generate_project_package,
    write_project_package,
)
from dump_daemon.uipath_codegen.runtime_source import (
    PUBLIC_MARKER,
    RUNTIME_DIR,
    module_body,
    module_source,
    public_block,
    public_names,
)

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
        "pad2py_runtime/__init__.py",
        "pad2py_runtime/vb.py",
        "pkg/Main.py",
        "pkg/Sub.py",
        "pkg/__init__.py",
        "pkg/__main__.py",
    ]  # Web を使わないので web.py は無い
    _, workflows = _render_project(project / "Main.xaml", project, typed=True)
    for name, _, function in workflows:  # 関数は型を付けた出力の部品の名前を `vb.<公開の名前>` にしたもの
        module = ast.parse(files[f"pkg/{name}.py"])
        expected = "\n".join(function).replace("_vb_cstr(", "vb.cstr(").replace("_vb_nothing", "vb.nothing").replace(
            "_vb_not_passed", "vb.not_passed"
        )
        assert ast.dump(module.body[-1]) == ast.dump(ast.parse(expected).body[-1])
    assert "def _vb_cstr(" in files["pad2py_runtime/vb.py"]
    assert files["pkg/Main.py"].startswith(
        "import logging\n\nfrom pad2py_runtime import vb\n\nfrom .Sub import Sub\n"
    )
    assert files["pkg/Sub.py"].startswith(
        "from typing import TypedDict\n\nfrom pad2py_runtime import vb\n\n\nclass SubOut("
    )
    for source in files.values():
        compile(source, "<generated>", "exec")


def test_package_layout_types_arguments_variables_and_out_arguments(tmp_path):
    files = generate_project_package(_project(tmp_path), "pkg")
    assert "from typing import TypedDict" in files["pkg/Sub.py"]
    assert "class SubOut(TypedDict):\n    out_text: str\n" in files["pkg/Sub.py"]
    assert "def Sub(in_text: str = vb.not_passed) -> SubOut:\n    out_text: str = vb.nothing(str)\n" in files["pkg/Sub.py"]
    assert "    res: str = vb.nothing(str)\n" in files["pkg/Main.py"]


def _typed_project(tmp_path):
    """値型の InOut・既定値のある In・呼ぶ側の [Nothing]・Nothing の Assign・変換できない値。"""
    tmp_path.mkdir(exist_ok=True)
    (tmp_path / "Main.xaml").write_text(
        f'<Activity {_NS} x:Class="Main"><Sequence>'
        '<Sequence.Variables><Variable x:TypeArguments="x:Int32" Name="n" />'
        '<Variable x:TypeArguments="x:String" Name="s" /></Sequence.Variables>'
        '<ui:InvokeWorkflowFile WorkflowFileName="Sub.xaml"><ui:InvokeWorkflowFile.Arguments>'
        '<InArgument x:TypeArguments="x:String" x:Key="in_text">[Nothing]</InArgument>'
        '<InOutArgument x:TypeArguments="x:Int32" x:Key="io_count">[n]</InOutArgument>'
        "</ui:InvokeWorkflowFile.Arguments></ui:InvokeWorkflowFile>"
        '<Assign><Assign.To><OutArgument x:TypeArguments="x:String">[s]</OutArgument></Assign.To>'
        '<Assign.Value><InArgument x:TypeArguments="x:String">[Nothing]</InArgument></Assign.Value></Assign>'
        '<Assign><Assign.To><OutArgument x:TypeArguments="x:String">[s]</OutArgument></Assign.To>'
        '<Assign.Value><InArgument x:TypeArguments="x:String">[s.Foo().Bar]</InArgument></Assign.Value></Assign>'
        '<ui:LogMessage Level="Info" Message="[&quot;n=&quot; &amp; n.ToString]" />'
        "</Sequence></Activity>",
        encoding="utf-8",
    )
    (tmp_path / "Sub.xaml").write_text(
        f'<Activity {_NS} x:Class="Sub" this:Sub.in_label="ab" xmlns:this="clr-namespace:"><x:Members>'
        '<x:Property Name="in_text" Type="InArgument(x:String)" />'
        '<x:Property Name="in_label" Type="InArgument(x:String)" />'
        '<x:Property Name="io_count" Type="InOutArgument(x:Int32)" />'
        "</x:Members><Sequence><Assign>"
        '<Assign.To><OutArgument x:TypeArguments="x:Int32">[io_count]</OutArgument></Assign.To>'
        '<Assign.Value><InArgument x:TypeArguments="x:Int32">[io_count + in_label.Length]</InArgument></Assign.Value>'
        "</Assign></Sequence></Activity>",
        encoding="utf-8",
    )
    (tmp_path / "project.json").write_text('{"main": "Main.xaml"}', encoding="utf-8")
    return tmp_path


def test_package_layout_types_defaults_nothing_and_todo(tmp_path):
    project = _typed_project(tmp_path / "Typed")
    files = generate_project_package(project, "pkg")
    sub, main = files["pkg/Sub.py"], files["pkg/Main.py"]
    # 関数の先頭で既定値を入れる引数は `T | None`(入れたあとは `T`)、入れないものは `T = vb.not_passed`
    assert "in_text: str = vb.not_passed, in_label: str | None = None, io_count: int | None = None" in sub
    assert "class SubOut(TypedDict):\n    io_count: int\n" in sub
    assert "    del in_text\n" in sub  # 読まれない引数(呼ぶ側が名前で渡すので名前は変えない)
    assert "in_text=vb.nothing(str)" in main  # 呼ぶ側の [Nothing]
    assert "    _s = vb.nothing(str)\n" in main  # Assign の Nothing
    assert '_s = vb.todo("s.Foo().Bar", str)' in main  # 変換できない値(値は前と同じ None)
    # 1 ファイルの出力には付けない
    single = generate_project_from_json(project)
    assert "_vb_nothing" not in single and "_vb_todo" not in single and "TypedDict" not in single
    assert "def Sub(in_text=None, in_label=None, io_count=None):" in single
    # 動きは同じ
    write_project_package(project, tmp_path / "out", "pkg")
    (tmp_path / "single.py").write_text(single, encoding="utf-8")
    runs = [
        subprocess.run([sys.executable, str(tmp_path / "single.py")], capture_output=True, text=True, timeout=60),
        subprocess.run([sys.executable, "-m", "pkg"], capture_output=True, text=True, timeout=60, cwd=tmp_path / "out"),
    ]
    for run in runs:
        assert run.returncode == 0, run.stderr
    assert [run.stderr.split(" INFO ", 1)[1] for run in runs] == ["n=2\n"] * 2


def test_python_type_follows_the_xaml_declaration():
    cases = {
        "x:String": "str",
        "s:String[]": "list[str]",
        "x:Int32": "int",
        "x:Double": "float",
        "x:Boolean": "bool",
        "s:DateTime": "datetime.datetime",
        "sd1:DataTable": "_vb_DataTable",
        "sd:DataRow": "_vb_DataRow",
        "scg:Dictionary(x:String, scg:List(x:Int32))": "dict[str, list[int]]",
        "x:Object": "object",
        "ss:SecureString": "Any",
        "scg:HashSet(x:String)": "Any",
    }
    assert {t: _python_type(t) for t in cases} == cases


def test_nothing_and_todo_are_none_at_run_time():
    vb = runpy.run_path(str(RUNTIME_DIR / "vb.py"))  # 部品の vb は標準ライブラリだけを使う
    assert vb["nothing"](str) is None and vb["not_passed"] is None
    assert vb["todo"]("x.Select(...)") is None and vb["todo"]("x.Select(...)", list) is None


def _two_workflows(tmp_path, sub_name, sub_body=""):
    """Main が sub_name を呼んで Info を出し、sub_name は sub_body を持つプロジェクト。"""
    tmp_path.mkdir(exist_ok=True)
    (tmp_path / "Main.xaml").write_text(
        f'<Activity {_NS} x:Class="Main"><Sequence>'
        f'<ui:InvokeWorkflowFile WorkflowFileName="{sub_name}.xaml" />'
        '<ui:LogMessage Level="Info" Message="[&quot;done&quot;]" /></Sequence></Activity>',
        encoding="utf-8",
    )
    (tmp_path / f"{sub_name}.xaml").write_text(
        f'<Activity {_NS} x:Class="{sub_name}"><Sequence>{sub_body}</Sequence></Activity>', encoding="utf-8"
    )
    (tmp_path / "project.json").write_text('{"main": "Main.xaml"}', encoding="utf-8")
    return tmp_path


def _run_package(project, out, package):
    write_project_package(project, out, package)
    run = subprocess.run([sys.executable, "-m", package], capture_output=True, text=True, timeout=60, cwd=out)
    assert run.returncode == 0, run.stderr
    assert " INFO done" in run.stderr


def test_package_layout_normalizes_workflow_names_like_python(tmp_path):
    """全角数字などの名前は Python が NFKC にする(`処理１` → `処理1`)。ファイル名と import を揃える。"""
    project = _two_workflows(tmp_path / "p", "処理１")
    _run_package(project, tmp_path / "out", "pkg")
    assert (tmp_path / "out/pkg/処理1.py").is_file()


def test_package_layout_does_not_import_a_workflow_shadowed_by_a_local_variable(tmp_path):
    """呼ばれる側に呼ぶ側と同じ名前の変数があっても、その名前を import しない(輪の import で起動できなくなる)。"""
    body = (
        '<Sequence.Variables><Variable x:TypeArguments="x:String" Name="Main" /></Sequence.Variables>'
        '<Assign><Assign.To><OutArgument x:TypeArguments="x:String">[Main]</OutArgument></Assign.To>'
        '<Assign.Value><InArgument x:TypeArguments="x:String">[Main &amp; "x"]</InArgument></Assign.Value></Assign>'
    )
    project = _two_workflows(tmp_path / "p", "Report", body)
    assert "from .Main" not in generate_project_package(project, "pkg")["pkg/Report.py"]
    _run_package(project, tmp_path / "out", "pkg")


def test_package_layout_reads_the_runtime_under_another_name_when_a_variable_shadows_it(tmp_path):
    """部品は `vb.cstr(...)` と使う。ワークフローに `vb` という変数があれば部品のモジュールは `vb_rt` で読む。"""
    body = (
        '<Sequence.Variables><Variable x:TypeArguments="x:String" Name="vb" /></Sequence.Variables>'
        '<Assign><Assign.To><OutArgument x:TypeArguments="x:String">[vb]</OutArgument></Assign.To>'
        '<Assign.Value><InArgument x:TypeArguments="x:String">[vb &amp; CStr(1)]</InArgument></Assign.Value></Assign>'
    )
    project = _two_workflows(tmp_path / "p", "Report", body)
    source = generate_project_package(project, "pkg")["pkg/Report.py"]
    assert "from pad2py_runtime import vb as vb_rt\n" in source and "vb_rt.cstr(vb)" in source
    _run_package(project, tmp_path / "out", "pkg")
    both = body.replace("</Sequence.Variables>", '<Variable x:TypeArguments="x:String" Name="vb_rt" /></Sequence.Variables>')
    both = both.replace("[vb &amp; CStr(1)]", "[vb &amp; vb_rt &amp; CStr(1)]")
    source = generate_project_package(_two_workflows(tmp_path / "q", "Report", both), "pkg")["pkg/Report.py"]
    assert "from pad2py_runtime import vb as vb_rt_\n" in source


def test_package_layout_renames_runtime_names_inside_f_strings(tmp_path):
    body = '<ui:KillProcess AppliesTo="{x:Null}" Process="{x:Null}" ProcessName="msedge" />'
    source = generate_project_package(_two_workflows(tmp_path / "p", "Report", body), "pkg")["pkg/Report.py"]
    assert "f\"{vb.cstr('msedge')}.exe\"" in source and "_vb_" not in source


def test_runtime_modules_end_with_their_public_names():
    """生成コードが使う部品の名前(`_vb_cstr`)には公開の名前(`vb.cstr`)がある。1 ファイルの出力には入れない。"""
    for module in RUNTIME_MODULES:
        names = public_names(module)
        assert module_source(module).endswith("\n\n\n" + public_block(module)), f"{module}.py の末尾を直す"
        assert len(set(names.values())) == len(names), module
        top = {n.lstrip("_") for n in _top_level_names(module_body(module))} - set(names)
        for name, public in names.items():
            assert not keyword.iskeyword(public) and not hasattr(builtins, public) or public == "re", public
            assert public not in top or public == name.lstrip("_"), (module, public)
    assert PUBLIC_MARKER not in module_body("web")


def test_package_layout_default_name_does_not_hide_the_standard_library(tmp_path):
    project = _two_workflows(tmp_path / "Selectors", "Sub")
    assert "selectors_/__main__.py" in generate_project_package(project)


def test_package_layout_is_tidied_by_ruff(tmp_path):
    """長いコメントは折り返し、TODO に残った活動が使うはずの読まれない変数は消さずに頭に `_` を付ける。"""
    body = (
        '<Sequence.Variables><Variable x:TypeArguments="x:String" Name="subject" /></Sequence.Variables>'
        '<Assign><Assign.To><OutArgument x:TypeArguments="x:String">[subject]</OutArgument></Assign.To>'
        '<Assign.Value><InArgument x:TypeArguments="x:String">[CStr(1)]</InArgument></Assign.Value></Assign>'
        '<ui:SendOutlookMailMessage To="[&quot;someone@example.com&quot;]" Subject="[subject]" '
        f'Body="[&quot;{"word " * 40}&quot;]" />'
    )
    project = _two_workflows(tmp_path / "p", "Sub", body)
    source = generate_project_package(project, "pkg")["pkg/Sub.py"]
    assert "# TODO:" in source and all(len(line) <= 120 for line in source.splitlines())
    assert "    # 読まれない変数 _subject。TODO を直して使うときは、頭の _ を外す\n    _subject: str = " in source
    assert "    _subject = vb.cstr(1)\n" in source and "noqa" not in source
    _run_package(project, tmp_path / "out", "pkg")


def test_comment_wrapping_counts_wide_characters_like_ruff():
    from dump_daemon.uipath_codegen.package import _width, _wrap_comments

    lines = _wrap_comments(["    # " + "日本語のコメント" * 10 + " https://example.com/" + "a" * 150])
    assert len(lines) > 1 and all(_width(line) <= 120 for line in lines)
    assert "".join(line.strip().lstrip("#").strip() for line in lines).replace(" ", "") == (
        "日本語のコメント" * 10 + "https://example.com/" + "a" * 150
    )


def test_ruff_failure_keeps_the_untidied_source():
    import pytest

    from dump_daemon.uipath_codegen.package import _ruff_tidy

    broken = {"pkg/A.py": "def A():\n    x = (\n"}
    with pytest.warns(UserWarning, match="ruff"):
        assert _ruff_tidy(broken) == broken


def test_runtime_package_mode_does_not_vendor_and_records_the_version(tmp_path):
    """`--runtime package` は部品を同梱しない。入れた部品(ここでは PYTHONPATH)で同じに動く。版と uv add の行を残す。"""
    import os
    import tomllib
    from pathlib import Path

    from dump_daemon.uipath_codegen.runtime_source import RUNTIME_DIR, runtime_version

    project = _project(tmp_path / "Demo-Proj")
    files = generate_project_package(project, "pkg", runtime="package")
    assert not any(rel.startswith("pad2py_runtime/") for rel in files)
    version = runtime_version()
    assert version == tomllib.loads((RUNTIME_DIR.parents[1] / "pyproject.toml").read_text())["project"]["version"]
    assert f'PAD2PY_RUNTIME_VERSION = "{version}"' in files["pkg/__init__.py"]
    assert f"#subdirectory=runtime" in files["pkg/__init__.py"]
    # vendor は部品のファイルをそのまま同梱する。import は同じ
    vendored = generate_project_package(project, "pkg")
    assert vendored["pad2py_runtime/vb.py"] == (RUNTIME_DIR / "vb.py").read_text(encoding="utf-8")
    assert vendored["pkg/Sub.py"] == files["pkg/Sub.py"]
    write_project_package(project, tmp_path / "out", "pkg", runtime="package")
    env = {**os.environ, "PYTHONPATH": str(RUNTIME_DIR.parent)}
    run = subprocess.run(
        [sys.executable, "-m", "pkg"], capture_output=True, text=True, timeout=60, cwd=tmp_path / "out", env=env
    )
    assert run.returncode == 0, run.stderr
    assert run.stderr.split(" INFO ", 1)[1] == "got abc12\n"
    assert not Path(tmp_path / "out/pad2py_runtime").exists()


def test_each_runtime_helper_brings_what_it_reads_into_the_single_file():
    """1 ファイルの出力では、部品が読む名前(import・ほかの部品)を `_collect_imports` の表が足す。

    部品の実ファイル(runtime/)に import や型注釈を足したとき、表を直し忘れると 1 ファイルの出力だけが実行時に壊れる。"""
    import builtins
    import symtable

    from dump_daemon.uipath_codegen import _collect_imports
    from dump_daemon.uipath_codegen.runtime_source import _nodes

    def reads(table):
        names = {s.get_name() for s in table.get_symbols() if s.is_global() and s.is_referenced()}
        return names.union(*(reads(child) for child in table.get_children()))

    checked = 0
    for module in ("vb", "excel", "credentials"):
        for name in _nodes(module):
            source = "\n".join(_collect_imports([f"x = {name}(1)"])) + "\nx = 1\n"
            defined = {
                s.get_name()
                for s in symtable.symtable(source, name, "exec").get_symbols()
                if s.is_assigned() or s.is_imported()
            }
            if name not in defined:  # 範囲で取り出す部品の内側の名前(`_VbException` など)は、外側の名前で足される
                continue
            checked += 1
            assert not reads(symtable.symtable(source, name, "exec")) - defined - set(dir(builtins)), name
    assert checked > 60


def _flowchart_project(tmp_path, step_body=""):
    """根が Flowchart の Main: In 引数 in_limit・Out 引数 out_count・変数 count。count を in_limit まで数えて記録する。
    `step_body` は最初の節の Sequence に足す活動。"""
    tmp_path.mkdir(exist_ok=True)
    (tmp_path / "Main.xaml").write_text(
        f'<Activity {_NS} x:Class="Main" this:Main.in_limit="3" xmlns:this="clr-namespace:"><x:Members>'
        '<x:Property Name="in_limit" Type="InArgument(x:Int32)" />'
        '<x:Property Name="out_count" Type="OutArgument(x:Int32)" />'
        "</x:Members><Flowchart>"
        '<Flowchart.Variables><Variable x:TypeArguments="x:Int32" Name="count" /></Flowchart.Variables>'
        '<Flowchart.StartNode><FlowStep x:Name="__ReferenceID0"><Sequence>'
        '<Assign><Assign.To><OutArgument x:TypeArguments="x:Int32">[count]</OutArgument></Assign.To>'
        '<Assign.Value><InArgument x:TypeArguments="x:Int32">[count + 1]</InArgument></Assign.Value></Assign>'
        f"{step_body}</Sequence>"
        '<FlowStep.Next><FlowDecision x:Name="__ReferenceID1" Condition="[count &lt; in_limit]">'
        "<FlowDecision.True><x:Reference>__ReferenceID0</x:Reference></FlowDecision.True>"
        '<FlowDecision.False><FlowStep x:Name="__ReferenceID2"><Sequence>'
        '<Assign><Assign.To><OutArgument x:TypeArguments="x:Int32">[out_count]</OutArgument></Assign.To>'
        '<Assign.Value><InArgument x:TypeArguments="x:Int32">[count]</InArgument></Assign.Value></Assign>'
        '<ui:LogMessage Level="Info" Message="[&quot;count=&quot; &amp; count.ToString]" />'
        "</Sequence></FlowStep></FlowDecision.False></FlowDecision></FlowStep.Next></FlowStep>"
        "</Flowchart.StartNode></Flowchart></Activity>",
        encoding="utf-8",
    )
    (tmp_path / "project.json").write_text('{"main": "Main.xaml"}', encoding="utf-8")
    return tmp_path


def test_package_layout_splits_a_root_flowchart_into_step_functions(tmp_path):
    """依頼 3: 根のフローチャートの節はモジュール直下の関数(入れ子の関数は ruff が親の C901 に数える)、変数は `v`。"""
    project = _flowchart_project(tmp_path / "Flow")
    main = generate_project_package(project, "pkg")["pkg/Main.py"]
    assert "class MainVars:" in main and "    count: int = vb.nothing(int)\n" in main
    # 引数に既定値を入れてから `v` に移す(引数は `int | None`、欄は `int`)
    assert "    if in_limit is None:\n        in_limit = 3\n    v = MainVars()\n    v.in_limit = in_limit\n" in main
    assert "_steps = (_Main_0, _Main_1, _Main_2)" in main
    assert "def _Main_1(v: MainVars) -> int | None:" in main
    assert "while _flow is not None:\n        _flow = _steps[_flow](v)\n" in main
    assert "return {\"out_count\": v.out_count}" in main
    single = generate_project_from_json(project)
    assert "_Main_0" not in single and "_flow == 1" in single  # 1 ファイルの出力は変えない
    write_project_package(project, tmp_path / "out", "pkg")
    (tmp_path / "single.py").write_text(single, encoding="utf-8")
    runs = [
        subprocess.run([sys.executable, str(tmp_path / "single.py")], capture_output=True, text=True, timeout=60),
        subprocess.run([sys.executable, "-m", "pkg"], capture_output=True, text=True, timeout=60, cwd=tmp_path / "out"),
    ]
    for run in runs:
        assert run.returncode == 0, run.stderr
    assert [run.stderr.split(" INFO ", 1)[1] for run in runs] == ["count=3\n"] * 2


def test_package_layout_keeps_the_while_when_a_step_declares_a_shared_name(tmp_path):
    """節の中で同じ名前を宣言する(VB の内側のスコープ)形は、`v.` に書き換えると意味が変わるので while のまま。"""
    inner = (
        '<Sequence><Sequence.Variables><Variable x:TypeArguments="x:Int32" Name="count" /></Sequence.Variables>'
        '<ui:LogMessage Level="Info" Message="[&quot;inner&quot;]" /></Sequence>'
    )
    main = generate_project_package(_flowchart_project(tmp_path / "Flow", inner), "pkg")["pkg/Main.py"]
    assert "MainVars" not in main and "_flow == 1" in main


def test_package_layout_keeps_the_while_when_a_variable_hides_a_type_name(tmp_path):
    """クラスの欄の注釈は import のときに評価されるので、`list: list[str]` の形は分けない(レビュー)。"""
    project = _flowchart_project(tmp_path / "Flow")
    xaml = project / "Main.xaml"
    xaml.write_text(
        xaml.read_text(encoding="utf-8").replace(
            '<Variable x:TypeArguments="x:Int32" Name="count" />',
            '<Variable x:TypeArguments="x:Int32" Name="count" />'
            '<Variable x:TypeArguments="scg:List(x:String)" Name="list" '
            'xmlns:scg="clr-namespace:System.Collections.Generic;assembly=mscorlib" />',
        ),
        encoding="utf-8",
    )
    main = generate_project_package(project, "pkg")["pkg/Main.py"]
    assert "MainVars" not in main and "_flow == 1" in main
    # `vb.nothing(list[str])` は実行時に型の式を読み、変数の `list` に当たって落ちるので、型を渡さない
    assert "    list: list[str] = None" in main
    _run_package_count(project, tmp_path / "out")


def _run_package_count(project, out):
    write_project_package(project, out, "pkg")
    run = subprocess.run([sys.executable, "-m", "pkg"], capture_output=True, text=True, timeout=60, cwd=out)
    assert run.returncode == 0, run.stderr
    assert run.stderr.split(" INFO ", 1)[1] == "count=3\n"


def test_split_workflow_refuses_names_it_cannot_move_to_v():
    """`_steps` という変数・仮引数が `v` の lambda・節をまたぐ一時の変数は分けない(レビュー)。"""
    body = ["    x: int = 0", "    _steps = (_M_0, _M_1)", "    _flow: int | None = 0",
            "    while _flow is not None:", "        _flow = _steps[_flow](v)"]
    ok = [["    x = x + 1", "    return 1"], ["    print(x)", "    return None"]]
    assert _split_workflow("M", [], body, ok, {"x": "int"}) is not None
    for steps in (
        [["    _steps = 1", "    return 1"], ok[1]],
        [["    g = lambda v: x + 1", "    return 1"], ok[1]],
        [["    tmp = 2", "    return 1"], ["    print(tmp)", "    return None"]],
    ):
        assert _split_workflow("M", [], body, steps, {"x": "int"}) is None


def test_package_layout_splits_a_long_sequence_into_part_functions(tmp_path):
    """依頼 3: C901 を超えるシーケンスは、続いた文のかたまりを関数にする。宣言と Out の戻り値は本体に残す。"""
    project = tmp_path / "Seq"
    project.mkdir()
    step = (
        '<If Condition="[n &lt; 100]"><If.Then><Assign>'
        '<Assign.To><OutArgument x:TypeArguments="x:Int32">[n]</OutArgument></Assign.To>'
        '<Assign.Value><InArgument x:TypeArguments="x:Int32">[n + 1]</InArgument></Assign.Value>'
        "</Assign></If.Then></If>"
    )
    (project / "Main.xaml").write_text(
        f'<Activity {_NS} x:Class="Main"><x:Members><x:Property Name="out_n" Type="OutArgument(x:Int32)" />'
        '</x:Members><Sequence><Sequence.Variables><Variable x:TypeArguments="x:Int32" Name="n" /></Sequence.Variables>'
        f"{step * 12}"
        '<Assign><Assign.To><OutArgument x:TypeArguments="x:Int32">[out_n]</OutArgument></Assign.To>'
        '<Assign.Value><InArgument x:TypeArguments="x:Int32">[n]</InArgument></Assign.Value></Assign>'
        '<ui:LogMessage Level="Info" Message="[&quot;count=&quot; &amp; n.ToString]" /></Sequence></Activity>',
        encoding="utf-8",
    )
    (project / "project.json").write_text('{"main": "Main.xaml"}', encoding="utf-8")
    main = generate_project_package(project, "pkg")["pkg/Main.py"]
    assert "    v.n = 0\n    _Main_0(v)\n    _Main_1(v)\n    return {\"out_n\": v.out_n}\n" in main
    assert "def _Main_1(v: MainVars) -> None:" in main and "_Main_2" not in main
    out = tmp_path / "out"
    write_project_package(project, out, "pkg")
    run = subprocess.run([sys.executable, "-m", "pkg"], capture_output=True, text=True, timeout=60, cwd=out)
    assert run.returncode == 0, run.stderr
    assert run.stderr.split(" INFO ", 1)[1] == "count=12\n"
    lint = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--select", "C90", "--line-length", "120", str(out)],
        capture_output=True, text=True, timeout=60,
    )
    assert lint.returncode == 0, lint.stdout


def test_split_workflow_refuses_a_part_reading_the_except_name():
    """except の名前は `v.` に移らないので、それを読むかたまりは分けない(レビュー)。"""
    body = ["    try:", "        x: int = 1 // 0", "    except Exception as exception:", "        _M_0(v)"]
    part = [["    print(exception)"]]
    assert _split_workflow("M", [], body, part, {"x": "int"}, returns="None", v_uses=1, steps_uses=0) is None
    part = [["    print(x)"]]
    assert _split_workflow("M", [], body, part, {"x": "int"}, returns="None", v_uses=1, steps_uses=0) is not None


def test_dsl_calls_rewrites_runtime_calls_into_readable_ones():
    """依頼 4: 比較・行の数・Not・bool を包む CBool を読める形にし、置く場所に要る括弧は残す。"""
    cmp = "(lambda _t: _t[0] {} _t[1])(_vb_cmp({}, {}))"
    not_ = "(lambda _x: (not _x) if isinstance(_x, bool) else ~round(_vb_num(_x)))({})"
    cases = {
        "x = _vb_bool((" + cmp.format(">", '_vb_dt_count(t, "Rows")', "0") + "))": "x = _vb_count(t) > 0",
        "x = " + cmp.format("==", "a", '"T001"'): 'x = _vb_eq(a, "T001")',
        "x = -" + cmp.format("<", "1", "2"): "x = -(1 < 2)",
        "x = " + cmp.format("<", "1", "2") + " == y": "x = (1 < 2) == y",
        "x = " + not_.format("n"): "x = _vb_not(n)",
        "x = " + not_.format("a and b"): "x = _vb_not(a and b)",
        "x = " + not_.format("1 < n and n < 9"): "x = not (1 < n and n < 9)",
        "x = c or " + not_.format(cmp.format("<", "1", "2")): "x = c or not 1 < 2",
        "x = _vb_bool(n > y) + 1": "x = (n > y) + 1",
        "x = not" + cmp.format("<", "1", "2"): "x = not 1 < 2",
        "x = 1 if" + cmp.format("<", "1", "2") + "else 2": "x = 1 if 1 < 2 else 2",
        "x = _vb_bool(" + not_.format("not (a or b)") + ")": "x = bool(a or b)",
        "x = _vb_bool(b)": "x = _vb_bool(b)",
        'x = _vb_dt_count(t, "Columns")': 'x = _vb_dt_count(t, "Columns")',
    }
    for before, after in cases.items():
        assert _dsl_calls([before]) == [after], before
    for before, after in cases.items():  # 意味が同じ(部品の定義で動かす)
        vb = runpy.run_path(str(RUNTIME_DIR / "vb.py"))
        env = {**vb, "t": [{"a": 1}], "a": "T001", "b": False, "c": False, "n": 5, "y": True}
        if before.startswith("x = "):
            assert eval(before[4:], dict(env)) == eval(after[4:], dict(env)), before


def test_unshadow_types_drops_the_type_where_a_local_hides_its_name():
    """`vb.nothing(型)`・`vb.todo(式, 型)` の型の式は実行時に読む。ForEach の変数などが名前を隠す関数では渡さない。"""
    lines = [
        "def f(arr):",
        "    s: str = _vb_nothing(str)",
        '    t: list[str] = _vb_todo("x.Foo", list[str])',
        "    for str in arr:",
        "        print(str, s, t)",
        "",
        "def g():",
        "    u: list[str] = _vb_nothing(list[str])",
        "    return u",
    ]
    out = _unshadow_types(lines)
    assert out[1:3] == ["    s: str = None", "    t: list[str] = _vb_todo('x.Foo')"]
    assert out[7] == lines[7]  # 隠れていない関数はそのまま
    stub = {"_vb_nothing": lambda _t: None, "_vb_todo": lambda *_: None}
    exec("\n".join(out) + "\nf(['a'])\ng()", stub)  # 前は f が UnboundLocalError


def test_mark_unused_renames_unread_locals_and_deletes_unread_parameters():
    lines = [
        "def f(a, b, 名前):",
        "    x: int = 0",
        "    x = 1",
        "    n = 0",
        "    n += 1",
        "    for line in b:",
        "        pass",
        "    return (lambda: 名前)()",
    ]
    assert _mark_unused(lines) == [
        "def f(a, b, 名前):",
        "    # 読まれない引数(呼ぶ側が名前で渡すので残す)。TODO を直して使うときは、この del を消す",
        "    del a",
        "    # 読まれない変数 _x・_line。TODO を直して使うときは、頭の _ を外す",
        "    _x: int = 0",
        "    _x = 1",
        "    n = 0",
        "    n += 1",
        "    for _line in b:",
        "        pass",
        "    return (lambda: 名前)()",
    ]
