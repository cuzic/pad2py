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
        "&lt;wnd foo='x' /&gt;&#xA;&lt;ctrl bar='y' /&gt;"
        '" /></ui:Click.Target></ui:Click>',
    )
    assert "\\n<ctrl" in code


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
        "&lt;wnd foo='x' /&gt;&#xD;&#xA;&lt;ctrl bar='y' /&gt;"
        '" /></ui:Click.Target></ui:Click>',
    )
    assert "\\r\\n<ctrl" in code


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


# --- ループ 2: 実コーパスの拒否・取りこぼしを、意味が一致する変換だけで減らす ---

_NS = (
    'xmlns="http://schemas.microsoft.com/netfx/2009/xaml/activities" '
    'xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml" '
    'xmlns:s="clr-namespace:System;assembly=mscorlib" '
    'xmlns:scg="clr-namespace:System.Collections.Generic;assembly=mscorlib" '
    'xmlns:ui="http://schemas.uipath.com/workflow/activities"'
)


def _run(tmp_path, body: str, members: str = "", variables: str = "", **kwargs):
    """変換して exec し、関数 T の戻り値代わりに print 出力を返す。"""
    xaml = tmp_path / "T.xaml"
    xaml.write_text(
        f'<Activity x:Class="T" {_NS}><x:Members>{members}</x:Members>'
        f"<Sequence><Sequence.Variables>{variables}</Sequence.Variables>{body}</Sequence></Activity>",
        encoding="utf-8",
    )
    code = generate_python(parse_workflow_file(xaml))
    ns: dict = {}
    exec(code, ns)
    import contextlib
    import io

    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        ns["T"](**kwargs)
    return code, out.getvalue().splitlines()


def test_dictionary_argument_call_syntax_is_an_indexer(tmp_path):
    """宣言型が Dictionary の引数への `in_Config("k")` は関数呼び出しでなく添字。
    条件式で使われるとファイル全体が拒否されていた(実コーパス 13 件)。"""
    _, out = _run(
        tmp_path,
        '<If Condition="[in_Config(&quot;k&quot;).ToString = &quot;v&quot; AndAlso in_Config.ContainsKey(&quot;k&quot;)]">'
        '<If.Then><WriteLine Text="yes" /></If.Then></If>',
        members='<x:Property Name="in_Config" Type="InArgument(scg:Dictionary(x:String, x:Object))" />',
        in_Config={"k": "v"},
    )
    assert out == ["yes"]


def test_undeclared_call_syntax_is_still_not_converted(tmp_path):
    """宣言の無い識別子の呼び出しは変換しない。条件式なら TODO を残し、実行するとその場で止まる(知見344)。"""
    with pytest.raises(BaseException, match="unresolved VB expression: unsupported function call") as raised:
        _run(tmp_path, '<If Condition="[unknownFunc(&quot;k&quot;) = 1]"><If.Then><WriteLine Text="x" /></If.Then></If>')
    assert not isinstance(raised.value, Exception)


def test_new_generic_collections_split_and_last(tmp_path):
    code, out = _run(
        tmp_path,
        "<Assign><Assign.To><OutArgument x:TypeArguments=\"scg:Dictionary(x:String, x:Object)\">[d]</OutArgument>"
        "</Assign.To><Assign.Value><InArgument x:TypeArguments=\"scg:Dictionary(x:String, x:Object)\">"
        "[New Dictionary(Of String, Object)]</InArgument></Assign.Value></Assign>"
        '<WriteLine Text="[d.Count.ToString]" />'
        '<WriteLine Text="[p.Split(&quot;\\&quot;).Last]" />',
        variables='<Variable x:TypeArguments="scg:Dictionary(x:String, x:Object)" Name="d" />'
        '<Variable x:TypeArguments="x:String" Name="p" Default="C:\\a\\b.txt" />',
    )
    assert out == ["0", "b.txt"]


def test_split_with_multi_char_string_is_refused():
    """VB は複数文字の文字列を Char に暗黙変換して先頭1文字で区切るため、推測しない。"""
    from dump_daemon.uipath_codegen.render import render_expr
    from dump_daemon.uipath_dsl import VbExpr

    with pytest.raises(NotImplementedError):
        render_expr(VbExpr(text='s.Split("ab")'))


def test_convert_to_int32_and_to_boolean_follow_dotnet_rules():
    from dump_daemon.uipath_codegen.render import NET_TO_BOOLEAN_HELPER_SOURCE, NET_TO_INT32_HELPER_SOURCE

    ns: dict = {}
    exec("import re\n" + NET_TO_INT32_HELPER_SOURCE + NET_TO_BOOLEAN_HELPER_SOURCE, ns)
    to_int, to_bool = ns["_net_to_int32"], ns["_net_to_boolean"]
    assert [to_int(" 3 "), to_int(2.5), to_int(3.5), to_int(None), to_int(True)] == [3, 2, 4, 0, 1]
    with pytest.raises(ValueError):
        to_int("1.5")  # Int32.Parse は小数文字列を受け付けない(CInt とは違う)
    assert [to_bool(" TRUE "), to_bool("false"), to_bool(0), to_bool(None)] == [True, False, False, False]
    with pytest.raises(ValueError):
        to_bool("1")  # Boolean.Parse は "1" を受け付けない(CBool とは違う)


def test_file_exists_condition(tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("x")
    _, out = _run(
        tmp_path,
        '<If Condition="[System.IO.File.Exists(p) AndAlso Not File.Exists(q)]">'
        '<If.Then><WriteLine Text="ok" /></If.Then></If>',
        variables=f'<Variable x:TypeArguments="x:String" Name="p" Default="{f}" />'
        f'<Variable x:TypeArguments="x:String" Name="q" Default="{tmp_path}" />',
    )
    assert out == ["ok"]


def _catch(exc_type: str, var: str, body: str) -> str:
    return (
        f'<Catch x:TypeArguments="{exc_type}"><ActivityAction x:TypeArguments="{exc_type}">'
        f'<ActivityAction.Argument><DelegateInArgument x:TypeArguments="{exc_type}" Name="{var}" />'
        f"</ActivityAction.Argument><Sequence>{body}</Sequence></ActivityAction></Catch>"
    )


def test_catch_body_without_handler_wrapper_is_kept(tmp_path):
    """実コーパスの Catch 508 件はすべて `<ActivityAction.Handler>` を書かない形で、
    本体が黙って捨てられていた。"""
    _, out = _run(
        tmp_path,
        '<TryCatch><TryCatch.Try><Throw Exception="[New Exception(&quot;boom&quot;)]" /></TryCatch.Try>'
        "<TryCatch.Catches>"
        + _catch("s:Exception", "ex", '<WriteLine Text="[&quot;caught: &quot; + ex.Message]" />')
        + "</TryCatch.Catches></TryCatch>",
    )
    assert out == ["caught: boom"]


def test_business_rule_exception_is_routed_to_its_own_catch(tmp_path):
    """REFramework は業務例外とシステム例外を別の Catch で扱う。Exception に潰すと
    衝突して TryCatch 全体が TODO になるか、誤った方へ流れる。"""
    catches = (
        "<TryCatch.Catches>"
        + _catch("ui:BusinessRuleException", "be", '<WriteLine Text="[&quot;business: &quot; + be.Message]" />')
        + _catch("s:Exception", "ex", '<WriteLine Text="system" />')
        + "</TryCatch.Catches></TryCatch>"
    )
    _, out = _run(
        tmp_path,
        '<TryCatch><TryCatch.Try><Throw Exception="[New BusinessRuleException(&quot;bad&quot;)]" /></TryCatch.Try>'
        + catches
        + '<TryCatch><TryCatch.Try><Throw Exception="[New Exception(&quot;x&quot;)]" /></TryCatch.Try>'
        + catches,
    )
    assert out == ["business: bad", "system"]


def test_convert_to_int32_rejects_non_ascii_digits_and_overflow(tmp_path):
    """レビュー指摘: Python の int() は全角数字や `_` を受け付けるが Int32.Parse は拒否する。
    生成コード単体で動くこと(`import re` の注入)も確かめる。"""
    code, out = _run(
        tmp_path,
        '<WriteLine Text="[Convert.ToInt32(&quot; 42 &quot;).ToString]" />',
    )
    assert out == ["42"]
    ns: dict = {}
    exec(code, ns)
    for bad in ("１２３", "1_000"):
        with pytest.raises(ValueError):
            ns["_net_to_int32"](bad)
    with pytest.raises(OverflowError):
        ns["_net_to_int32"]("2147483648")
