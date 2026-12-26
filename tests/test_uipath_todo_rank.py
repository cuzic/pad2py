"""tools/uipath_todo_rank.py（変換し終えた単位の数と、TODO の種類ごとの優先順位）のテスト。"""
import shutil
from pathlib import Path

from tools.uipath_todo_rank import iter_units, main, rank, todo_kind, todo_kinds, unit_kinds

PROBE = Path(__file__).parent.parent / "design" / "evidence" / "uipath_xaml_probe"


def test_todo_kind_drops_values_but_keeps_what_to_fix():
    assert todo_kind(
        "unknown activity (Anchor Base): {http://schemas.uipath.com/workflow/activities}AnchorBase attrs={'a': 1}"
    ) == "unknown activity: AnchorBase"
    assert todo_kind("Type Into with DelayMS set (Literal(value=200)) — x") == "Type Into with DelayMS set (…) — x"
    assert todo_kind("argument(s) a, b are Out/InOutArgument") == "argument(…) … are Out/InOutArgument"
    assert todo_kind("unresolved Invoke Workflow File: Framework\\Init.xaml") == "unresolved Invoke Workflow File"
    assert todo_kind("unresolved VB expression: unsupported static member: A.B — in VB: (x).A.B") == (
        "unresolved VB expression: unsupported static member: A.B")


def test_todo_kinds_reads_only_todo_comment_lines():
    code = "x = '# TODO: not a comment'\n    # TODO: Click with no selector captured\n# TODO: Click with no selector captured\n"
    assert todo_kinds(code) == {"Click with no selector captured"}
    assert todo_kinds("# TODO: this workflow writes expressions in C# (x)\n") == set()


def test_rank_counts_units_where_the_kind_is_the_only_blocker():
    units = {"a": {"k1"}, "b": {"k1", "k2"}, "c": {"k2"}, "d": {"k2"}, "e": set()}
    assert rank(units) == [("k2", 2, 3), ("k1", 1, 2)]


def test_units_are_projects_when_main_exists_else_files(tmp_path):
    shutil.copytree(PROBE, tmp_path / "proj")
    (tmp_path / "broken").mkdir()
    (tmp_path / "broken" / "project.json").write_text('{"main": "Missing.xaml"}', encoding="utf-8")
    shutil.copy(PROBE / "Sub1.xaml", tmp_path / "broken" / "Sub1.xaml")
    shutil.copy(PROBE / "Sub1.xaml", tmp_path / "Loose.xaml")
    (tmp_path / "proj" / "Unused.xaml").write_bytes((PROBE / "Sub1.xaml").read_bytes())
    units = dict(iter_units(tmp_path))
    # Main から辿れる Sub1 はプロジェクトに含まれ、辿れない Unused は単独の単位になる
    assert sorted(units) == ["Loose.xaml", "broken/Sub1.xaml", "proj/", "proj/Unused.xaml"]
    assert "def Sub1(" in units["proj/"]()  # Main から結線された 1 モジュール


def test_refusal_is_a_kind(tmp_path):
    def convert():
        raise ValueError("no top-level <Sequence> found\nmore")
    assert unit_kinds(convert) == {"refused: ValueError: no top-level <Sequence> found"}


def test_todo_kind_keeps_attribute_names():
    assert todo_kind("Click with unsupported Modern options ['DelayBefore', 'Timeout']") == (
        "Click with unsupported Modern options [DelayBefore, Timeout]"
    )
    assert todo_kind("Select Item with unsupported Modern options (ContinueOnError)") == (
        "Select Item with unsupported Modern options (ContinueOnError)"
    )
    assert todo_kind("unknown activity: {ns}Delay attrs={}") == todo_kind("unknown activity (Wait (1s)): {ns}Delay")


def test_main_counts_done_and_refused(tmp_path, capsys):
    shutil.copytree(PROBE, tmp_path / "proj")  # Main に TODO が残る
    shutil.copy(PROBE / "Sub1.xaml", tmp_path / "Sub1.xaml")  # TODO なし
    (tmp_path / "Bad.xaml").write_text("<Activity/>", encoding="utf-8")  # 拒否
    main(str(tmp_path))
    assert capsys.readouterr().out.splitlines()[0] == "units 3  done 1  refused 1  todo 1"
