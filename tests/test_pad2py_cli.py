"""pad2py_cli の単体テスト・結合テスト。

design/dsl_format_findings.md 知見43を踏まえて作った、`parse_dsl()`→
`build_block_tree()`→`generate_python()`を1コマンドで結ぶCLIエントリポイント
(`src/truestep/cli.py`)の入出力経路を検証する。パーサー/codegen自体は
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

from truestep.cli import build_arg_parser, convert, main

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


def test_main_reads_input_file_and_writes_output_file(tmp_path, monkeypatch, capsys) -> None:
    input_path = tmp_path / "in.txt"
    output_path = tmp_path / "out.py"
    input_path.write_text(SIMPLE_DSL, encoding="utf-8")
    monkeypatch.setattr(os, "linesep", "\r\n")

    assert main([str(input_path)]) == 0
    expected = capsys.readouterr().out

    exit_code = main([str(input_path), "-o", str(output_path)])

    assert exit_code == 0
    assert expected.strip() == "TestVar = 'hello'"
    assert output_path.read_bytes() == expected.encode("utf-8")


@pytest.mark.skipif(os.name != "nt", reason="Windows prevents replacing read-only files")
def test_main_cleans_up_after_readonly_output_replace_fails(tmp_path, capsys) -> None:
    source = tmp_path / "input.txt"
    source.write_text(SIMPLE_DSL, encoding="utf-8")
    output = tmp_path / "output.py"
    output.write_bytes(b"previous output")
    output.chmod(stat.S_IREAD)
    try:
        assert main([str(source), "-o", str(output)]) == 1
        assert output.read_bytes() == b"previous output"
        assert not output.stat().st_mode & stat.S_IWRITE
        assert set(tmp_path.iterdir()) == {source, output}
        assert " -> " in capsys.readouterr().err
    finally:
        output.chmod(stat.S_IWRITE)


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


@pytest.mark.parametrize("prefix", ["", "\ufeff"])
def test_main_dash_means_stdin_and_stdout(capsys, monkeypatch, prefix) -> None:
    monkeypatch.setattr(sys, "stdin", _FakeStdin(prefix + SIMPLE_DSL))
    exit_code = main(["-", "-o", "-"])
    assert exit_code == 0
    assert capsys.readouterr().out.strip() == "TestVar = 'hello'"


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16"])
def test_console_script_reads_unicode_from_pipe(encoding) -> None:
    dsl = "SET TestVar TO $'''保存'''\r\n"
    # Force UTF-8 output independently of the Windows runner's console code page.
    result = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "truestep.cli", "--strict", "-"],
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


@pytest.mark.parametrize("damage", [
    "base64", "base64_garbage", "not_png", "truncated_png", "invalid_pixels",
    "null_screenshot", "numeric_screenshot",
])
def test_main_preserves_existing_outputs_if_image_decoding_fails(tmp_path, capsys, damage) -> None:
    marker = "# [ControlRepository][PowerAutomateDesktop]"
    fixture = FIXTURES_DIR / "if_image_exists_on_screen_with_end.txt"
    actions, trailer = fixture.read_text(encoding="utf-8").split(marker)
    metadata = json.loads(trailer)
    symbol = metadata["ImageRepositorySymbol"]
    repository = json.loads(symbol["Repository"])
    image_entry = repository["Images"][0]
    if damage == "base64":
        image_entry["Screenshot"] = "A"
    elif damage == "null_screenshot":
        image_entry["Screenshot"] = None
    elif damage == "numeric_screenshot":
        image_entry["Screenshot"] = 42
    elif damage == "base64_garbage":
        image_entry["Screenshot"] = "!" + image_entry["Screenshot"]
    elif damage == "invalid_pixels":
        from zlib import crc32

        data = base64.b64decode(image_entry["Screenshot"])
        start = data.index(b"IDAT")
        length = int.from_bytes(data[start - 4:start], "big")
        end = start + 4 + length
        corrupt_chunk = b"IDAT" + b"\0" + data[start + 5:end]
        broken = data[:start] + corrupt_chunk + crc32(corrupt_chunk).to_bytes(4, "big") + data[end + 4:]
        image_entry["Screenshot"] = base64.b64encode(broken).decode("ascii")
    else:
        broken = (
            b"not an image" if damage == "not_png"
            else base64.b64decode(image_entry["Screenshot"])[:48]
        )
        image_entry["Screenshot"] = base64.b64encode(broken).decode("ascii")
    symbol["Repository"] = json.dumps(repository)
    source = tmp_path / "input.txt"
    source.write_text(actions + marker + "\n" + json.dumps(metadata), encoding="utf-8")
    output = tmp_path / "out.py"
    output.write_text("previous script", encoding="utf-8")
    image = tmp_path / "images" / "Image.png"
    image.parent.mkdir()
    image.write_bytes(b"previous image")

    assert main([str(source), "-o", str(output)]) == 1
    assert "画像を取り出せません" in capsys.readouterr().err
    assert output.read_text(encoding="utf-8") == "previous script"
    assert image.read_bytes() == b"previous image"


def test_embedded_png_allows_base64_line_wrapping():
    from dataclasses import replace
    from truestep.pad.control_repository import decode_screenshot_png, parse_image_repository

    fixture = FIXTURES_DIR / "if_image_exists_on_screen_with_end.txt"
    entry = parse_image_repository(fixture.read_text(encoding="utf-8"))["Image"]
    value = entry.screenshot_base64
    wrapped = " \r\n\t".join(value[i:i + 16] for i in range(0, len(value), 16))
    assert decode_screenshot_png(replace(entry, screenshot_base64=wrapped)) == decode_screenshot_png(entry)


def test_main_preserves_output_if_publish_fails(tmp_path, capsys, monkeypatch) -> None:
    source = tmp_path / "in.txt"
    target = tmp_path / "out.py"
    source.write_text(SIMPLE_DSL, encoding="utf-8")
    target.write_text("previous script", encoding="utf-8")

    def fail_replace(self, path):
        assert path == target
        assert self.read_text(encoding="utf-8").strip() == "TestVar = 'hello'"
        raise PermissionError("output is locked")

    monkeypatch.setattr(Path, "replace", fail_replace)
    assert main([str(source), "-o", str(target)]) == 1
    assert target.read_text(encoding="utf-8") == "previous script"
    assert set(tmp_path.iterdir()) == {source, target}
    assert "output is locked" in capsys.readouterr().err


def test_main_preserves_existing_image_if_publish_fails(tmp_path, capsys, monkeypatch) -> None:
    fixture = FIXTURES_DIR / "if_image_exists_on_screen_with_end.txt"
    script = tmp_path / "out.py"
    script.write_text("previous script", encoding="utf-8")
    image = tmp_path / "images" / "Image.png"
    image.parent.mkdir()
    image.write_bytes(b"previous image")

    def fail_replace(self, path):
        assert path == image
        assert self.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
        raise PermissionError("image is locked")

    monkeypatch.setattr(Path, "replace", fail_replace)
    assert main([str(fixture), "-o", str(script)]) == 1
    assert script.read_text(encoding="utf-8") == "previous script"
    assert image.read_bytes() == b"previous image"
    assert list(image.parent.iterdir()) == [image]
    assert "image is locked" in capsys.readouterr().err


def test_main_checks_all_image_destinations_before_replacing_any(tmp_path, capsys, monkeypatch):
    from truestep import cli as pad2py_cli

    fixture = FIXTURES_DIR / "if_image_exists_on_screen_with_end.txt"
    image_dir = tmp_path / "images"
    image_dir.mkdir()
    first = image_dir / "Image.png"
    first.write_bytes(b"previous image")
    (image_dir / "Second.png").mkdir()
    png = pad2py_cli.extract_images(fixture.read_text(encoding="utf-8"))["Image.png"]
    monkeypatch.setattr(pad2py_cli, "extract_images", lambda _: {"Image.png": png, "Second.png": png})

    def unexpected_replace(self, path):
        pytest.fail(f"unexpected replacement of {path}")

    monkeypatch.setattr(Path, "replace", unexpected_replace)
    script = tmp_path / "out.py"
    assert main([str(fixture), "-o", str(script)]) == 1
    assert "Second.png" in capsys.readouterr().err
    assert not script.exists()
    assert first.read_bytes() == b"previous image"


def test_main_restores_published_images_if_script_publish_fails(tmp_path, capsys, monkeypatch) -> None:
    from truestep import cli as pad2py_cli

    fixture = FIXTURES_DIR / "if_image_exists_on_screen_with_end.txt"
    script = tmp_path / "out.py"
    script.write_text("previous script", encoding="utf-8")
    image = tmp_path / "images" / "Image.png"
    image.parent.mkdir()
    image.write_bytes(b"previous image")
    added = image.parent / "Second.png"
    os.utime(image, (1_000_000_000, 1_100_000_000))
    original_stat = image.stat()
    png = pad2py_cli.extract_images(fixture.read_text(encoding="utf-8"))["Image.png"]
    monkeypatch.setattr(pad2py_cli, "extract_images", lambda _: {
        "Image.png": png, "Second.png": png,
    })

    replace = Path.replace

    def fail_script_replace(self, path):
        if path == script:
            assert image.read_bytes() == added.read_bytes() == png
            raise PermissionError("script is locked")
        return replace(self, path)

    monkeypatch.setattr(Path, "replace", fail_script_replace)
    assert main([str(fixture), "-o", str(script)]) == 1
    assert script.read_text(encoding="utf-8") == "previous script"
    restored_stat = image.stat()
    assert restored_stat.st_mtime_ns == original_stat.st_mtime_ns
    assert restored_stat.st_atime_ns == original_stat.st_atime_ns
    assert image.read_bytes() == b"previous image"
    assert set(image.parent.iterdir()) == {image}
    assert "script is locked" in capsys.readouterr().err


def test_cli_rejects_concurrent_image_publish_and_allows_retry(tmp_path) -> None:
    from truestep.cli import _image_output_lock

    fixture = FIXTURES_DIR / "if_image_exists_on_screen_with_end.txt"
    script = tmp_path / "out.py"
    args = [sys.executable, "-m", "truestep.cli", str(fixture), "-o", str(script)]
    with _image_output_lock(tmp_path):
        blocked = subprocess.run(args, capture_output=True, text=True, timeout=10)
    assert blocked.returncode == 1
    assert "画像の出力ロックを取得できません" in blocked.stderr
    assert not script.exists()
    assert not (tmp_path / "images").exists()

    retry = subprocess.run(args, capture_output=True, text=True, timeout=10)
    assert retry.returncode == 0, retry.stderr
    assert script.is_file()
    assert (tmp_path / "images" / "Image.png").is_file()


def test_image_output_lock_follows_shared_directory_link(tmp_path):
    from truestep.cli import _image_output_lock

    fixture = FIXTURES_DIR / "if_image_exists_on_screen_with_end.txt"
    shared = tmp_path / "shared" / "images"
    shared.mkdir(parents=True)
    alias_dir = tmp_path / "alias"
    alias_dir.mkdir()
    try:
        (alias_dir / "images").symlink_to(shared, target_is_directory=True)
    except OSError as error:
        pytest.skip(f"symbolic links unavailable: {error}")

    script = alias_dir / "out.py"
    args = [sys.executable, "-m", "truestep.cli", str(fixture), "-o", str(script)]
    with _image_output_lock(shared.parent):
        blocked = subprocess.run(args, capture_output=True, text=True, timeout=10)
    assert blocked.returncode == 1
    assert "画像の出力ロックを取得できません" in blocked.stderr
    assert not script.exists()
    assert not (shared / "Image.png").exists()
    assert main([str(fixture), "-o", str(script)]) == 0
    assert (shared / "Image.png").is_file()


def test_image_export_follows_script_symlink_location(tmp_path, monkeypatch):
    image = pytest.importorskip("PIL.Image")
    fixture = FIXTURES_DIR / "if_image_exists_on_screen_with_end.txt"
    target_dir = tmp_path / "target"
    target_dir.mkdir()
    script = target_dir / "converted.py"
    link = tmp_path / "link.py"
    try:
        link.symlink_to(script)
    except OSError as error:
        pytest.skip(f"symbolic links unavailable: {error}")

    assert main([str(fixture), "-o", str(link)]) == 0
    assert link.is_symlink()
    assert (target_dir / "images" / "Image.png").is_file()
    assert not (tmp_path / "images").exists()
    monkeypatch.setitem(sys.modules, "pyautogui", SimpleNamespace(
        screenshot=lambda: image.new("RGB", (400, 100), "white"),
    ))
    runpy.run_path(str(link))
    runpy.run_path(str(script))


def test_image_export_rejects_destination_alias_to_script(tmp_path, capsys):
    fixture = FIXTURES_DIR / "if_image_exists_on_screen_with_end.txt"
    script = tmp_path / "converted.py"
    script.write_text("previous script", encoding="utf-8")
    images = tmp_path / "images"
    images.mkdir()
    image = images / "Image.png"
    try:
        image.symlink_to(script)
    except OSError as error:
        pytest.skip(f"symbolic links unavailable: {error}")

    assert main([str(fixture), "-o", str(script)]) == 1
    assert "重複" in capsys.readouterr().err
    assert script.read_text(encoding="utf-8") == "previous script"
    assert image.is_symlink()


@pytest.mark.parametrize("destination", ["script", "image"])
def test_output_reports_cyclic_symlink_without_replacing_it(tmp_path, capsys, destination):
    script = tmp_path / "converted.py"
    if destination == "image":
        source = FIXTURES_DIR / "if_image_exists_on_screen_with_end.txt"
        script.write_text("previous script", encoding="utf-8")
        images = tmp_path / "images"
        images.mkdir()
        target = images / "Image.png"
    else:
        source = tmp_path / "flow.txt"
        source.write_text("SET Test TO True", encoding="utf-8")
        target = script
    try:
        target.symlink_to(target.name)
    except OSError as error:
        pytest.skip(f"symbolic links unavailable: {error}")

    assert main([str(source), "-o", str(script)]) == 1
    assert "出力を書き込めません" in capsys.readouterr().err
    assert target.is_symlink()
    if destination == "image":
        assert script.read_text(encoding="utf-8") == "previous script"


def test_main_preserves_script_if_images_directory_cannot_be_created(tmp_path, capsys) -> None:
    fixture = FIXTURES_DIR / "if_image_exists_on_screen_with_end.txt"
    target = tmp_path / "out.py"
    target.write_text("previous script", encoding="utf-8")
    (tmp_path / "images").write_text("blocks directory creation", encoding="utf-8")

    assert main([str(fixture), "-o", str(target)]) == 1
    assert target.read_text(encoding="utf-8") == "previous script"
    assert "出力を書き込めません" in capsys.readouterr().err


@pytest.mark.parametrize("name", ["CON", "saved*image"])
def test_main_rejects_invalid_image_filename(tmp_path, capsys, name) -> None:
    marker = "# [ControlRepository][PowerAutomateDesktop]"
    fixture = FIXTURES_DIR / "if_image_exists_on_screen_with_end.txt"
    actions, trailer = fixture.read_text(encoding="utf-8").split(marker)
    metadata = json.loads(trailer)
    symbol = metadata["ImageRepositorySymbol"]
    repository = json.loads(symbol["Repository"])
    repository["Images"][0]["Name"] = name
    symbol["Repository"] = json.dumps(repository)
    source = tmp_path / "input.txt"
    source.write_text(actions.replace("imgrepo['Image']", f"imgrepo['{name}']") + marker
                      + "\n" + json.dumps(metadata), encoding="utf-8")
    target = tmp_path / "out.py"

    assert main([str(source), "-o", str(target)]) == 1
    assert "画像名をファイル名に変換できません" in capsys.readouterr().err
    assert not target.exists()
    assert not (tmp_path / "images").exists()


def test_main_rejects_image_filenames_that_only_differ_in_case(tmp_path, capsys) -> None:
    marker = "# [ControlRepository][PowerAutomateDesktop]"
    fixture = FIXTURES_DIR / "if_image_exists_on_screen_with_end.txt"
    actions, trailer = fixture.read_text(encoding="utf-8").split(marker)
    metadata = json.loads(trailer)
    symbol = metadata["ImageRepositorySymbol"]
    repository = json.loads(symbol["Repository"])
    repository["Images"].append(dict(repository["Images"][0], Name="image"))
    symbol["Repository"] = json.dumps(repository)
    source = tmp_path / "input.txt"
    source.write_text(actions + marker + "\n" + json.dumps(metadata), encoding="utf-8")
    target = tmp_path / "out.py"

    assert main([str(source), "-o", str(target)]) == 1
    assert "画像の出力ファイル名が重複" in capsys.readouterr().err
    assert not target.exists()
    assert not (tmp_path / "images").exists()


@pytest.mark.parametrize("result", ["found", "missing", "legacy_missing", "capture_failed", "oversized"])
@pytest.mark.parametrize(
    ("tolerance", "expected_confidence"), [(10, 0.9), (10**400, 0.0)],
)
def test_generated_script_finds_exported_image_from_another_directory(
    tmp_path, monkeypatch, result, tolerance, expected_confidence,
) -> None:
    fixture = FIXTURES_DIR / "if_image_exists_on_screen_with_end.txt"
    source = tmp_path / "input.txt"
    source.write_text(
        fixture.read_text(encoding="utf-8").replace("Tolerance: 10", f"Tolerance: {tolerance}", 1)
        .replace("\nEND", "\n    SET Found TO True\nEND", 1),
        encoding="utf-8",
    )
    destination = tmp_path / "converted"
    destination.mkdir()
    script = destination / "out.py"
    assert main([str(source), "-o", str(script)]) == 0
    monkeypatch.chdir(tmp_path)
    image = pytest.importorskip("PIL.Image")
    exported = destination / "images" / "Image.png"
    with image.open(exported) as saved:
        pattern = saved.convert("RGB")
    pattern.putpixel((0, 0), (0, 0, 0))
    pattern.save(exported)

    class ImageNotFoundException(Exception):
        pass

    seen = []
    screen = image.new("RGB", (100, 100) if result == "oversized" else (400, 100))

    def screenshot():
        if result == "capture_failed":
            raise OSError("screen capture failed")
        return screen

    def locate(needle, haystack, *, confidence):
        seen.append(needle.size)
        assert needle.tobytes() == pattern.tobytes()
        assert haystack is screen
        assert confidence == expected_confidence
        if result == "missing":
            raise ImageNotFoundException
        return (0, 0, 20, 20) if result == "found" else None

    fake_backend = SimpleNamespace(screenshot=screenshot, locate=locate)
    if result != "legacy_missing":
        fake_backend.ImageNotFoundException = ImageNotFoundException
    monkeypatch.setitem(sys.modules, "pyautogui", fake_backend)
    if result == "capture_failed":
        with pytest.raises(OSError, match="screen capture failed"):
            runpy.run_path(str(script), run_name="__main__")
    else:
        namespace = runpy.run_path(str(script), run_name="__main__")
        assert namespace.get("Found", False) is (result == "found")
    assert seen == ([] if result in ("capture_failed", "oversized") else [pattern.size])


def test_zero_image_tolerance_requires_equal_rgb_pixels(tmp_path, monkeypatch):
    image = pytest.importorskip("PIL.Image")
    from truestep_actions.ui_image_actions import image_exists_on_screen

    screen = image.new("RGB", (30, 24), "blue")
    target = image.new("RGB", (8, 9), "red")
    path = tmp_path / "target.png"
    target.save(path)
    monkeypatch.setitem(sys.modules, "pyautogui", SimpleNamespace(screenshot=lambda: screen))

    assert not image_exists_on_screen(str(path), tolerance=0)
    screen.paste(target, (22, 15))
    screen.putpixel((29, 23), (254, 0, 0))
    assert not image_exists_on_screen(str(path), tolerance=0)
    screen.putpixel((29, 23), (255, 0, 0))
    assert image_exists_on_screen(str(path), tolerance=0)
    target.putpixel((7, 8), (0, 255, 0))
    target.save(path)
    assert not image_exists_on_screen(str(path), tolerance=0)
    screen.putpixel((29, 23), (0, 255, 0))
    assert image_exists_on_screen(str(path), tolerance=0)


def test_positive_image_tolerance_for_solid_color_checks_every_pixel(tmp_path, monkeypatch):
    image = pytest.importorskip("PIL.Image")
    from truestep_actions.ui_image_actions import image_exists_on_screen

    screen = image.new("RGB", (12, 12), "blue")
    target = tmp_path / "target.png"
    image.new("RGB", (4, 4), "red").save(target)
    monkeypatch.setitem(sys.modules, "pyautogui", SimpleNamespace(screenshot=lambda: screen))

    assert not image_exists_on_screen(str(target), tolerance=10)
    screen.paste((230, 25, 25), (8, 8, 12, 12))
    screen.putpixel((11, 11), (229, 25, 25))
    assert not image_exists_on_screen(str(target), tolerance=10)
    screen.putpixel((11, 11), (230, 25, 25))
    assert image_exists_on_screen(str(target), tolerance=10)


def test_check_rejects_boolean_image_tolerance(tmp_path, capsys):
    fixture = FIXTURES_DIR / "if_image_exists_on_screen_with_end.txt"
    source = tmp_path / "input.txt"
    source.write_text(fixture.read_text(encoding="utf-8").replace("Tolerance: 10", "Tolerance: True", 1))

    assert main(["--check", str(source)]) == 1
    assert "UIAutomation.IfImage.ExistsOnScreen" in capsys.readouterr().err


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
    # サブプロセス経由の実際のコマンド呼び出し(`python -m truestep.cli`)が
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
        [sys.executable, "-m", "truestep.cli"],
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
        "Desktop(backend=\"uia\").window(title='Untitled - Notepad', predicate_func=ui_selector_actions.ProcessPredicate('notepad'))"
        ", 'exists', desired=True, timeout=5)" in code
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
    assert "AutomationWindow2 = ui_selector_actions.bind_window(Desktop(backend=\"uia\").window(title='Untitled - Notepad', predicate_func=ui_selector_actions.ProcessPredicate('notepad'))" in code
    compile(code, "<generated>", "exec")


class _FakeStdin:
    """`monkeypatch.setattr(sys, "stdin", ...)`用の最小限のread()だけ持つスタブ。"""

    def __init__(self, text: str) -> None:
        self._text = text

    def read(self) -> str:
        return self._text


@pytest.mark.parametrize("flags", [(), ("--strict",), ("--check",)])
@pytest.mark.parametrize("instant", ["False", "True", None])
def test_if_window_is_open_preserves_instant_check(tmp_path, capsys, flags, instant):
    source = tmp_path / "input.txt"
    fixture = FIXTURES_DIR / "looptest_whole_subflow_with_if_window.txt"
    text = fixture.read_text(encoding="utf-8")
    setting = "" if instant is None else f" InstantCheck: {instant}"
    source.write_text(text.replace(" InstantCheck: False", setting), encoding="utf-8")

    assert main([*flags, str(source)]) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    if "--check" in flags:
        assert captured.out == ""
    else:
        lookup = "element_exists" if instant == "True" else "window_exists_after_search"
        assert f"ui_selector_actions.{lookup}(" in captured.out


@pytest.mark.skipif(os.name == "nt", reason="POSIX permission bits")
def test_new_output_uses_umask_mode(tmp_path) -> None:
    from truestep.cli import _write_file

    previous = os.umask(0o022)
    try:
        _write_file(tmp_path / "script.py", b"pass\n")
    finally:
        os.umask(previous)
    assert (tmp_path / "script.py").stat().st_mode & 0o777 == 0o644


def test_image_flow_without_pillow_says_how_to_install_it(monkeypatch, capsys, tmp_path):
    from truestep import cli

    source = Path(__file__).resolve().parent / "fixtures" / "if_image_exists_on_screen_with_end.txt"
    monkeypatch.setitem(sys.modules, "PIL", None)
    assert cli.main(["--check", str(source)]) == 1
    assert "truestep[images]" in capsys.readouterr().err
