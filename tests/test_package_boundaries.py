"""パッケージの境界(ソースの import 文を ast で調べる)。

- truestep.codegen は truestep.flow を import しない(PAD・UiPath から直接書き出す道を残す)
- truestep(本体)は pywinauto・comtypes・win32 を import しない(Linux でも入る)
- truestep(本体)は truestep_actions・truestep_pywinauto を import しない(本体の依存を軽く保つ)
- truestep.flow は pywinauto・comtypes・win32 を import しない(本体と同じ規則。上の2つが SRC 全体を調べる)
- truestep_pywinauto の runner は pywinauto・comtypes・win32 を import しない(動かす先が Windows でなくても読める)
- flow/ と、flow の ソース(truestep.flow・truestep_pywinauto)は、その外(旧 dotrec など)を参照しない
  (旧 flowir の scripts/flowir-boundary-check.sh にあたる。公開してよい範囲に閉じる)
"""
import ast
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "truestep"
PYWINAUTO_SRC = ROOT / "packages" / "truestep-pywinauto" / "src"


def _imports(path: Path, root: Path | None = None) -> list[tuple[int, str]]:
    """ファイルの import 先(相対 import は絶対の名前にする)。root はパッケージの置き場(既定は SRC.parent)。"""
    module = ".".join(path.relative_to(root or SRC.parent).with_suffix("").parts)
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
            # `from truestep import flow` は truestep.flow を読む
            found += [(node.lineno, f"{name}.{alias.name}") for alias in node.names if alias.name != "*"]
        elif (
            isinstance(node, ast.Call)
            and (
                (isinstance(node.func, ast.Attribute) and node.func.attr == "import_module")
                or (isinstance(node.func, ast.Name) and node.func.id in {"import_module", "__import__"})
            )
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            found.append((node.lineno, node.args[0].value))
    return found


def _violations(folder: Path, forbidden: tuple[str, ...], root: Path | None = None) -> list[str]:
    root = root or SRC.parent
    return [
        f"{path.relative_to(root).as_posix()}:{line}: {name}"
        for path in sorted(folder.rglob("*.py"))
        for line, name in _imports(path, root)
        if any(name.startswith(f[:-1]) if f.endswith("*") else name == f or name.startswith(f + ".") for f in forbidden)
    ]


def test_codegen_does_not_import_flow():
    assert _violations(SRC / "codegen", ("truestep.flow",)) == []


def test_flow_does_not_import_desktop_packages():
    assert _violations(SRC / "flow", ("truestep_pywinauto", "truestep_actions")) == []


@pytest.mark.parametrize("forbidden", ["pywinauto", "comtypes", "win32*", "pywintypes"])
def test_pywinauto_runner_does_not_import_windows(forbidden):
    runner = PYWINAUTO_SRC / "truestep_pywinauto" / "runner"
    assert runner.is_dir()
    assert _violations(runner, (forbidden,), PYWINAUTO_SRC) == []


@pytest.mark.parametrize(
    "forbidden", ["pywinauto", "comtypes", "win32*", "pywintypes", "truestep_actions", "truestep_pywinauto"]
)
def test_core_does_not_import_windows_or_actions(forbidden):
    assert _violations(SRC, (forbidden,)) == []


def test_import_scanner_sees_relative_and_absolute_imports(tmp_path, monkeypatch):
    pkg = tmp_path / "truestep" / "codegen"
    pkg.mkdir(parents=True)
    (pkg / "m.py").write_text(
        "from ..flow import ir\nimport pywinauto.application\nimport win32gui\n"
        "from .. import flow\nfrom truestep import flow\nimportlib.import_module('truestep.flow')\n"
    )
    monkeypatch.setattr(sys.modules[__name__], "SRC", tmp_path / "truestep")
    assert _violations(tmp_path / "truestep" / "codegen", ("truestep.flow",)) == [
        "truestep/codegen/m.py:1: truestep.flow",
        "truestep/codegen/m.py:1: truestep.flow.ir",
        "truestep/codegen/m.py:4: truestep.flow",
        "truestep/codegen/m.py:5: truestep.flow",
        "truestep/codegen/m.py:6: truestep.flow",
    ]
    assert _violations(tmp_path / "truestep", ("pywinauto",)) == ["truestep/codegen/m.py:2: pywinauto.application"]
    assert _violations(tmp_path / "truestep", ("win32*",)) == ["truestep/codegen/m.py:3: win32gui"]


# ---- flow/ の外を参照しない(旧 scripts/flowir-boundary-check.sh) ----

_FLOW_TREES = (ROOT / "flow", SRC / "flow", PYWINAUTO_SRC / "truestep_pywinauto")
# 出どころを書く場所だけは、旧リポジトリの名前を書いてよい
_PROVENANCE_FILES = {"flow/PROVENANCE.md", "flow/conformance/tools/provenance.json"}
_FORBIDDEN = ("dump_daemon", "dotrec", "docs/adr", "samples/real", "greenshot", "keepass", "screentogif", "sharex")
_MACHINE_PATH = re.compile(r"(^|[^A-Za-z0-9_.])/(home|root)/|[A-Za-z]:\\+Users\\+(?![\\]|<user>|test|user|piyus|SPRITLE)")
_PRIVATE_ID = re.compile(r"ADR[ -]?00[0-9][0-9]|R[0-9]-[MBN][0-9]", re.IGNORECASE)


def _flow_files():
    for tree in _FLOW_TREES:
        for path in sorted(tree.rglob("*")):
            if "__pycache__" in path.parts or "bin" in path.parts or "obj" in path.parts:
                continue
            if path.is_symlink():
                yield path, None
            elif path.is_file():
                yield path, path.read_bytes().decode("utf-8", errors="replace")


def test_flow_tree_stays_inside_itself():
    problems = []
    for path, text in _flow_files():
        rel = path.relative_to(ROOT).as_posix()
        if text is None:
            problems.append(f"{rel}: symlink")
            continue
        lowered = text.lower()
        for word in _FORBIDDEN:
            if word in lowered and rel not in _PROVENANCE_FILES:
                problems.append(f"{rel}: forbidden word {word!r}")
        if _MACHINE_PATH.search(text):
            problems.append(f"{rel}: absolute machine path")
        if _PRIVATE_ID.search(text):
            problems.append(f"{rel}: private ADR or review id")
    assert problems == []


def test_machine_path_pattern():
    assert _MACHINE_PATH.search("open /home/someone/x")
    assert _MACHINE_PATH.search(r"C:\\Users\\alice\\x") and _MACHINE_PATH.search(r"C:\Users\alice\x")
    assert not _MACHINE_PATH.search(r"C:\\Users\\user\\x")
