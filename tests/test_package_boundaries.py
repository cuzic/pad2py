"""パッケージの境界(ソースの import 文を ast で調べる)。

- truestep.codegen は truestep.flow を import しない(PAD・UiPath から直接書き出す道を残す)
- truestep(本体)は pywinauto・comtypes・win32 を import しない(Linux でも入る)
- truestep(本体)は truestep_actions を import しない(本体の依存を軽く保つ)
"""
import ast
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src" / "truestep"


def _imports(path: Path) -> list[tuple[int, str]]:
    """ファイルの import 先(相対 import は絶対の名前にする)。"""
    module = ".".join(path.relative_to(SRC.parent).with_suffix("").parts)
    package = module if path.name == "__init__.py" else module.rpartition(".")[0]
    if path.name == "__init__.py":
        package = module.removesuffix(".__init__")
    found = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found += [(node.lineno, alias.name) for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package.split(".")[: len(package.split(".")) - node.level + 1]
                name = ".".join(base + ([node.module] if node.module else []))
            else:
                name = node.module or ""
            found.append((node.lineno, name))
    return found


def _violations(folder: Path, forbidden: tuple[str, ...]) -> list[str]:
    return [
        f"{path.relative_to(SRC.parent)}:{line}: {name}"
        for path in sorted(folder.rglob("*.py"))
        for line, name in _imports(path)
        if any(name.startswith(f[:-1]) if f.endswith("*") else name == f or name.startswith(f + ".") for f in forbidden)
    ]


def test_codegen_does_not_import_flow():
    assert _violations(SRC / "codegen", ("truestep.flow",)) == []


@pytest.mark.parametrize("forbidden", ["pywinauto", "comtypes", "win32*", "pywintypes", "truestep_actions"])
def test_core_does_not_import_windows_or_actions(forbidden):
    assert _violations(SRC, (forbidden,)) == []


def test_import_scanner_sees_relative_and_absolute_imports(tmp_path, monkeypatch):
    pkg = tmp_path / "truestep" / "codegen"
    pkg.mkdir(parents=True)
    (pkg / "m.py").write_text("from ..flow import ir\nimport pywinauto.application\nimport win32gui\n")
    monkeypatch.setattr(sys.modules[__name__], "SRC", tmp_path / "truestep")
    assert _violations(tmp_path / "truestep" / "codegen", ("truestep.flow",)) == ["truestep/codegen/m.py:1: truestep.flow"]
    assert _violations(tmp_path / "truestep", ("pywinauto",)) == ["truestep/codegen/m.py:2: pywinauto.application"]
    assert _violations(tmp_path / "truestep", ("win32*",)) == ["truestep/codegen/m.py:3: win32gui"]
