"""pad2py_cli の単体テスト・結合テスト。

design/dsl_format_findings.md 知見43を踏まえて作った、`parse_dsl()`→
`build_block_tree()`→`generate_python()`を1コマンドで結ぶCLIエントリポイント
(`dump_daemon/pad2py_cli.py`)の入出力経路を検証する。パーサー/codegen自体は
`test_pad_dsl_parser.py`/`test_pad_codegen.py`で検証済みのため、ここではCLI固有の
I/O配線(ファイル/標準入出力の切り替え、空入力のエラーハンドリング、
`pad2py`コンソールスクリプトとしての疎通)だけを対象にする。
"""
from __future__ import annotations

import base64
import json
import os
import runpy
import stat
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from dump_daemon.pad2py_cli import build_arg_parser, convert, main

FIXTURES_DIR = Path(__file__).parent / "fixtures"

SIMPLE_DSL = "SET TestVar TO $'''hello'''"


def test_convert_runs_full_pipeline() -> None:
    code = convert(SIMPLE_DSL)
    assert code.strip() == "TestVar = 'hello'"


def test_main_reads_stdin_and_writes_stdout(capsys, monkeypatch) -> None:
    monkeypatch.setattr(sys, "stdin", _FakeStdin(SIMPLE_DSL))
    exit_code = main([])
    assert exit_code == 0
    out = capsys.readouterr().out
    assert out.strip() == "TestVar = 'hello'"


def test_main_reads_input_file_and_writes_output_file(tmp_path) -> None:
    input_path = tmp_path / "in.txt"
    output_path = tmp_path / "out.py"
    input_path.write_text(SIMPLE_DSL, encoding="utf-8")

    exit_code = main([str(input_path), "-o", str(output_path)])

    assert exit_code == 0
    assert output_path.read_text(encoding="utf-8").strip() == "TestVar = 'hello'"


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16-le", "utf-16-be"])
def test_main_reads_files_with_unicode_bom(tmp_path, capsys, encoding) -> None:
    source = tmp_path / "in.txt"
    dsl = "SET TestVar TO $'''保存'''\r\n"
    if encoding != "utf-8-sig":
        dsl = "\ufeff" + dsl
    source.write_bytes(dsl.encode(encoding))

    assert main(["--strict", str(source)]) == 0
    captured = capsys.readouterr()
    assert captured.out.strip() == "TestVar = '保存'"
    assert captured.err == ""


def test_main_reports_read_errors(tmp_path, capsys) -> None:
    source = tmp_path / "in.txt"
    assert main(["--check", str(source)]) == 1
    assert "DSL を読み込めません" in capsys.readouterr().err

    source.write_bytes(b"\xff")
    assert main(["--check", str(source)]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "DSL を読み込めません" in captured.err


def test_main_dash_means_stdin_and_stdout(capsys, monkeypatch) -> None:
    monkeypatch.setattr(sys, "stdin", _FakeStdin(SIMPLE_DSL))
    exit_code = main(["-", "-o", "-"])
    assert exit_code == 0
    assert capsys.readouterr().out.strip() == "TestVar = 'hello'"


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16"])
def test_console_script_reads_unicode_from_pipe(encoding) -> None:
    dsl = "SET TestVar TO $'''保存'''\r\n"
    # Force UTF-8 output independently of the Windows runner's console code page.
    result = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "dump_daemon.pad2py_cli", "--strict", "-"],
        input=dsl.encode(encoding),
        capture_output=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr.decode("utf-8")
    assert result.stdout.decode("utf-8").strip() == "TestVar = '保存'"


def test_main_reports_empty_input_as_error_without_crashing(capsys, monkeypatch) -> None:
    monkeypatch.setattr(sys, "stdin", _FakeStdin("   \n"))
    exit_code = main([])
    assert exit_code == 1
    assert "入力が空です" in capsys.readouterr().err


@pytest.mark.parametrize("dsl", ["SET class TO True", "EXIT LOOP"])
def test_main_rejects_invalid_python_without_replacing_output(tmp_path, capsys, dsl) -> None:
    input_path = tmp_path / "in.txt"
    output_path = tmp_path / "out.py"
    input_path.write_text(dsl, encoding="utf-8")
    output_path.write_text("previous output", encoding="utf-8")

    assert main([str(input_path), "-o", str(output_path)]) == 1
    assert output_path.read_text(encoding="utf-8") == "previous output"
    assert "生成した Python の構文エラー" in capsys.readouterr().err


def test_main_rejects_invalid_python_before_writing_stdout(capsys, monkeypatch) -> None:
    monkeypatch.setattr(sys, "stdin", _FakeStdin("SET class TO True"))

    assert main([]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "生成コード 1 行" in captured.err


def test_main_reports_unsupported_condition_without_writing_output(tmp_path, capsys) -> None:
    fixture = FIXTURES_DIR / "if_function_containskey_count_endswith_startswith_blank_isblank.txt"
    output = tmp_path / "out.py"

    assert main([str(fixture), "-o", str(output)]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "未対応の DSL" in captured.err
    assert "ContainsKey" in captured.err
    assert not output.exists()


def test_strict_mode_rejects_unmapped_action_before_publishing(tmp_path, capsys) -> None:
    source = tmp_path / "input.txt"
    source.write_text("UIAutomation.FocusTextField TextField: appmask['Missing']\n", encoding="utf-8")
    target = tmp_path / "out.py"
    target.write_text("previous output", encoding="utf-8")

    assert main(["--strict", str(source), "-o", str(target)]) == 1
    assert target.read_text(encoding="utf-8") == "previous output"
    assert "UIAutomation.FocusTextField" in capsys.readouterr().err
    assert main([str(source), "-o", str(target)]) == 0
    assert "# TODO:" in target.read_text(encoding="utf-8")


def test_strict_mode_accepts_todo_text_from_original_dsl(capsys, monkeypatch) -> None:
    monkeypatch.setattr(sys, "stdin", _FakeStdin(
        "SET Value TO $'''%Name%\n# TODO: literal text'''\n# TODO: user's comment\n",
    ))
    assert main(["--strict"]) == 0
    captured = capsys.readouterr()
    assert "# TODO: literal text" in captured.out
    assert "TODO: user's comment" in captured.out
    assert captured.err == ""


@pytest.mark.parametrize("flags", [("--check",), ("--strict",), ("--strict", "-o", "-")])
def test_cli_validates_embedded_images_without_writing(tmp_path, monkeypatch, capsys, flags) -> None:
    fixture = FIXTURES_DIR / "if_image_exists_on_screen_with_end.txt"
    monkeypatch.chdir(tmp_path)

    assert main([*flags, str(fixture)]) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    if "--check" in flags:
        assert captured.out == ""
    else:
        assert "ui_image_actions.image_exists_on_screen" in captured.out
    assert list(tmp_path.iterdir()) == []

    invalid_image = fixture.read_text(encoding="utf-8").replace("iVBORw0KGgo", "AAAAAAAAAAA", 1)
    monkeypatch.setattr(sys, "stdin", _FakeStdin(invalid_image))
    assert main(list(flags)) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "画像を取り出せません" in captured.err
    assert list(tmp_path.iterdir()) == []


def test_check_mode_implies_strict_validation(capsys, monkeypatch) -> None:
    monkeypatch.setattr(sys, "stdin", _FakeStdin("UIAutomation.FocusTextField TextField: appmask['Missing']"))
    assert main(["--check"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "UIAutomation.FocusTextField" in captured.err


def test_check_mode_rejects_output_option(capsys) -> None:
    with pytest.raises(SystemExit) as error:
        main(["--check", "-o", "out.py"])
    assert error.value.code == 2
    assert "--check と --output" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("metadata", "field"),
    [
        ([], "ControlRepository"),
        ({"ControlRepositorySymbols": [{"Name": "appmask"}]}, "ControlRepositorySymbols.Repository"),
        ({"ControlRepositorySymbols": [{"Name": "appmask", "Repository": '{"Screens":[null]}'}]}, "Screens"),
        ({"ImageRepositorySymbol": {"Name": "imgrepo", "Repository": "{"}}, "ImageRepositorySymbol.Repository"),
        ({"ImageRepositorySymbol": {"Name": "other", "Repository": "{}"}}, "ImageRepositorySymbol.Name"),
    ],
)
def test_check_reports_incomplete_repository(capsys, monkeypatch, metadata, field) -> None:
    marker = "# [ControlRepository][PowerAutomateDesktop]"
    monkeypatch.setattr(sys, "stdin", _FakeStdin(SIMPLE_DSL + "\n" + marker + "\n" + json.dumps(metadata)))
    assert main(["--check"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert field in captured.err
    assert "DSL を変換できません" in captured.err


@pytest.mark.parametrize("has_repository", [False, True])
def test_convert_preserves_repository_marker_inside_literal(has_repository) -> None:
    marker = "# [ControlRepository][PowerAutomateDesktop]"
    value = f"first {marker}\n{marker}\nlast"
    dsl = f"SET Value TO $'''{value}'''\n"
    if has_repository:
        dsl += marker + "\n{}\n"

    namespace = {}
    exec(convert(dsl), namespace)
    assert namespace["Value"] == value


def test_convert_preserves_comment_delimiters_inside_text() -> None:
    value = "before /# literal text #/ after"
    namespace = {}
    exec(convert(f"SET Value TO $'''{value}'''\n"), namespace)
    assert namespace["Value"] == value


@pytest.mark.parametrize(
    ("metadata", "field"),
    [
        ({"ControlRepositorySymbols": [{"Name": "appmask", "Repository": "{}"}] * 2},
         "ControlRepositorySymbols.Name"),
        ({"ImageRepositorySymbol": {"Repository": json.dumps({"Images": [{"Name": "Image"}] * 2})}},
         "Images.Name"),
    ],
)
def test_check_rejects_duplicate_repository_names(capsys, monkeypatch, metadata, field) -> None:
    marker = "# [ControlRepository][PowerAutomateDesktop]"
    monkeypatch.setattr(sys, "stdin", _FakeStdin(SIMPLE_DSL + "\n" + marker + "\n" + json.dumps(metadata)))
    assert main(["--check"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert field in captured.err
    assert "重複しています" in captured.err


@pytest.mark.parametrize("metadata", [
    '{"ControlRepositorySymbols":[],"ControlRepositorySymbols":[]}',
    json.dumps({"ControlRepositorySymbols": [
        {"Name": "appmask", "Repository": '{"Screens":[],"Screens":[]}'},
    ]}),
])
def test_check_rejects_duplicate_repository_json_keys(capsys, monkeypatch, metadata):
    marker = "# [ControlRepository][PowerAutomateDesktop]"
    monkeypatch.setattr(sys, "stdin", _FakeStdin(SIMPLE_DSL + "\n" + marker + "\n" + metadata))

    assert main(["--check"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "JSON キー" in captured.err
    assert "重複しています" in captured.err


def test_arg_parser_accepts_input_and_output_options() -> None:
    parser = build_arg_parser()
    args = parser.parse_args(["in.txt", "-o", "out.py"])
    assert args.input == "in.txt"
    assert args.output == "out.py"


def test_console_script_end_to_end_via_subprocess() -> None:
    # design/dsl_format_findings.md 知見40の`BLOCK`/`ON BLOCK ERROR`・知見38の
    # `appmask[...]`UI要素参照を含む、実機キャプチャ由来の複合的なDSLで、
    # サブプロセス経由の実際のコマンド呼び出し(`python -m dump_daemon.pad2py_cli`)が
    # 最初から最後まで通ることを確認する——importパスの配線ミス等はこの形でしか
    # 検出できないため、ユニットテストとは別に意図的にsubprocessで実行する。
    dsl = (
        "SET TestVar TO $'''hello'''\n"
        "BLOCK \n"
        "ON BLOCK ERROR\n"
        "NEXT ACTION\n"
        "END\n"
        "UIAutomation.Click.Click Element: appmask['Start Button'] "
        "ClickType: UIAutomation.ClickType.LeftClick "
        "MousePositionRelativeToElement: UIAutomation.RectangleEdgePoint.MiddleCenter "
        "OffsetX: 0 OffsetY: 0"
    )
    result = subprocess.run(
        [sys.executable, "-m", "dump_daemon.pad2py_cli"],
        input=dsl,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert "TestVar = 'hello'" in result.stdout
    assert "try:" in result.stdout
    assert "UI element: 'Start Button'" in result.stdout
    compile(result.stdout, "<generated>", "exec")


def test_cli_handles_real_whole_subflow_capture_with_control_repository_section(tmp_path) -> None:
    # design/dsl_format_findings.md 知見44: サブフロー全体を一括選択してコピーすると
    # UI要素リポジトリのJSONが末尾に同梱される(個別の1〜4アクションコピーとは違う形)。
    # CLIにそのまま渡しても、JSON部分がノイズとして出力に混ざらず、クラッシュせず
    # compileできるPythonを生成することを確認する——「本物のwhole-flow copyをCLIに
    # 渡す」という、これまで一度もテストされていなかった経路そのもの。
    fixture = FIXTURES_DIR / "looptest_whole_subflow_with_control_repository.txt"
    output_path = tmp_path / "out.py"

    exit_code = main([str(fixture), "-o", str(output_path)])

    assert exit_code == 0
    code = output_path.read_text(encoding="utf-8")
    assert "ControlRepositorySymbols" not in code
    assert "appmask" not in code
    compile(code, "<generated>", "exec")


def test_cli_handles_real_goto_label_whole_subflow_capture(tmp_path) -> None:
    # design/dsl_format_findings.md 知見48: LABEL/GOTOを含む実機の一括コピー生データを
    # CLIにそのまま渡しても、compileできるPythonを生成することを確認する。
    fixture = FIXTURES_DIR / "looptest_whole_subflow_with_goto_label.txt"
    output_path = tmp_path / "out.py"

    exit_code = main([str(fixture), "-o", str(output_path)])

    assert exit_code == 0
    code = output_path.read_text(encoding="utf-8")
    assert "# label: MyLabel" in code
    compile(code, "<generated>", "exec")


def test_cli_handles_real_wait_for_window_whole_subflow_capture(tmp_path) -> None:
    # design/dsl_format_findings.md 知見50: `WAIT (<ActionId> ...) FOR <秒数>`構文を含む
    # 実機の一括コピー生データをCLIにそのまま渡しても、compileできるPythonを生成することを
    # 確認する。このフィクスチャは`FOR 5`(タイムアウト指定あり)かつセレクタがリポジトリから
    # 解決できるため、知見56のセレクタ組み立てと組み合わせて`.wait("exists", timeout=5)`と
    # いう実行コードに変換されるようになった(TODOコメントではない)。
    fixture = FIXTURES_DIR / "looptest_whole_subflow_with_wait_for_window.txt"
    output_path = tmp_path / "out.py"

    exit_code = main([str(fixture), "-o", str(output_path)])

    assert exit_code == 0
    code = output_path.read_text(encoding="utf-8")
    assert (
        "Desktop(backend=\"uia\").window(title='Untitled - Notepad')"
        ".wait('exists', timeout=5)" in code
    )
    assert "# TODO: map PAD wait action: UIAutomation.WaitForWindow.ToOpen" not in code
    compile(code, "<generated>", "exec")


def test_cli_converts_get_window_use_timeout_from_control_repository(tmp_path) -> None:
    # design/dsl_format_findings.md 知見56・57・81: convert()がparse_control_repository()の
    # 結果をgenerate_python()へ自動的に橋渡しするようになったため、一括コピーの生データを
    # CLIに渡すだけで(追加の手順無しに)`GetWindow.GetUseTimeout`が実行コード
    # (window instance変数へのDesktop(...).window(...)の代入)に変換されることを確認する
    # ——ユーザーが意識する入出力経路(ファイル→CLI→ファイル)そのもの。
    fixture = FIXTURES_DIR / "looptest_whole_subflow_with_get_window.txt"
    output_path = tmp_path / "out.py"

    exit_code = main([str(fixture), "-o", str(output_path)])

    assert exit_code == 0
    code = output_path.read_text(encoding="utf-8")
    assert "AutomationWindow2 = Desktop(backend=\"uia\").window(title='Untitled - Notepad')" in code
    compile(code, "<generated>", "exec")


class _FakeStdin:
    """`monkeypatch.setattr(sys, "stdin", ...)`用の最小限のread()だけ持つスタブ。"""

    def __init__(self, text: str) -> None:
        self._text = text

    def read(self) -> str:
        return self._text
