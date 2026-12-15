"""実コーパス(GitHub 由来の UiPath プロジェクト 115 件・.xaml 1035 件)を一括変換して
見つかった、想定外の例外と生成コードの構文エラーの回帰テスト。

ゴール: どの入力でも「compile できる Python」か「文書化された拒否
(ValueError / NotImplementedError / FileNotFoundError)」のどちらかで終わる。
"""
from __future__ import annotations

import pytest

from dump_daemon.uipath_codegen import generate_project_from_json, generate_python
from dump_daemon.uipath_dsl import parse_workflow_file
from dump_daemon.uipath_selector import parse_selector


def _convert(tmp_path, body: str, variables: str = "") -> str:
    xaml = tmp_path / "T.xaml"
    xaml.write_text(
        '<Activity x:Class="T" '
        'xmlns="http://schemas.microsoft.com/netfx/2009/xaml/activities" '
        'xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml" '
        'xmlns:ui="http://schemas.uipath.com/workflow/activities">'
        f"<Sequence><Sequence.Variables>{variables}</Sequence.Variables>{body}</Sequence>"
        "</Activity>",
        encoding="utf-8",
    )
    code = generate_python(parse_workflow_file(xaml))
    compile(code, "<generated>", "exec")
    return code


def test_xml_comment_nodes_are_ignored(tmp_path):
    """コメントノードの tag は文字列ではなく、全要素走査が AttributeError で落ちていた。"""
    code = _convert(tmp_path, '<!-- note --><WriteLine Text="hi" />')
    assert "print(" in code


def test_read_text_file_with_null_content_is_todo_not_none_assignment(tmp_path):
    """Content="{x:Null}" で `None = open(...)` という構文エラーを生成していた。"""
    code = _convert(tmp_path, '<ui:ReadTextFile Content="{x:Null}" FileName="a.txt" />')
    assert "None = open(" not in code
    assert "# TODO: output target 'None'" in code


def test_assign_to_non_assignable_render_is_todo(tmp_path):
    """`[f.Name]` は `os.path.basename(f)` に描画され、代入先にできない。"""
    code = _convert(
        tmp_path,
        "<Assign><Assign.To>"
        '<OutArgument x:TypeArguments="x:String">[f.Name]</OutArgument>'
        '</Assign.To><Assign.Value><InArgument x:TypeArguments="x:String">x</InArgument>'
        "</Assign.Value></Assign>",
        variables='<Variable x:TypeArguments="x:String" Name="f" />',
    )
    assert "# TODO: output target 'os.path.basename(f)'" in code


def test_python_keyword_variable_is_renamed_with_references(tmp_path):
    """VB では合法な変数名 `pass` が `pass = None` という構文エラーになっていた。"""
    code = _convert(
        tmp_path,
        '<WriteLine Text="[pass]" />',
        variables='<Variable x:TypeArguments="x:String" Name="pass" />',
    )
    assert "pass_ = None" in code
    assert "pass_" in code.split("pass_ = None", 1)[1]


def test_multiline_selector_in_todo_comment_stays_one_line(tmp_path):
    """セレクタ中の改行が TODO コメントから生のコード行として漏れていた。"""
    code = _convert(
        tmp_path,
        '<ui:Click><ui:Click.Target><ui:Target Selector="'
        "&lt;html app='chrome.exe' /&gt;&#xA;&lt;webctrl tag='A' /&gt;"
        '" /></ui:Click.Target></ui:Click>',
    )
    assert "\\n<webctrl" in code


def test_selector_omit_prefixed_attributes_are_dropped():
    """`omit:` 接頭辞が未宣言で XMLSyntaxError になっていた。照合に使われない属性なので捨てる。"""
    nodes = parse_selector("<wnd app='notepad.exe' omit:title='x' /><ctrl omit:name='y' role='button' />")
    assert [n.attrs for n in nodes] == [{"app": "notepad.exe"}, {"role": "button"}]


def test_project_json_missing_main_file_raises_file_not_found(tmp_path):
    (tmp_path / "project.json").write_text('{"main": "Main.xaml"}', encoding="utf-8")
    with pytest.raises(FileNotFoundError, match="main"):
        generate_project_from_json(tmp_path)


def test_crlf_selector_in_todo_comment_stays_one_line(tmp_path):
    """Python は単独の CR も改行とみなすため、CRLF も退避しないとコメント外へ漏れる。"""
    code = _convert(
        tmp_path,
        '<ui:Click><ui:Click.Target><ui:Target Selector="'
        "&lt;html app='chrome.exe' /&gt;&#xD;&#xA;&lt;webctrl tag='A' /&gt;"
        '" /></ui:Click.Target></ui:Click>',
    )
    assert "\\r\\n<webctrl" in code


def test_other_output_targets_are_checked_for_assignability(tmp_path):
    code = _convert(
        tmp_path,
        '<ui:GetFromClipboard Result="[f.Name]" />',
        variables='<Variable x:TypeArguments="x:String" Name="f" />',
    )
    assert "= pyperclip.paste()" not in code
    assert "# TODO: output target 'os.path.basename(f)'" in code


def test_python_keyword_argument_is_refused(tmp_path):
    """引数名は呼び出し元の引数キーでもあり片側だけ改名できないため、拒否する。"""
    xaml = tmp_path / "T.xaml"
    xaml.write_text(
        '<Activity x:Class="T" '
        'xmlns="http://schemas.microsoft.com/netfx/2009/xaml/activities" '
        'xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml">'
        '<x:Members><x:Property Name="pass" Type="InArgument(x:String)" /></x:Members>'
        '<Sequence><WriteLine Text="[pass]" /></Sequence></Activity>',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="keyword"):
        parse_workflow_file(xaml)
