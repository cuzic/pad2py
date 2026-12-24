"""実行の部品の正 `runtime/src/pad2py_runtime/*.py` から、1 ファイルの出力に埋める部品のソースを取り出す。

`--layout package` はこのファイルをそのまま同梱する(`--runtime vendor`)か、入れたものを使う(`--runtime package`)。
"""

from __future__ import annotations

import ast
import functools
import re
from pathlib import Path

RUNTIME_DIR = Path(__file__).resolve().parents[2] / "runtime" / "src" / "pad2py_runtime"


@functools.cache
def module_source(module: str) -> str:
    return (RUNTIME_DIR / f"{module}.py").read_text(encoding="utf-8")


def runtime_version() -> str:
    match = re.search(r'^__version__ = "([^"]+)"$', module_source("__init__"), re.MULTILINE)
    assert match, "runtime/src/pad2py_runtime/__init__.py に __version__ が無い"
    return match.group(1)


@functools.cache
def _nodes(module: str) -> dict[str, ast.stmt]:
    nodes: dict[str, ast.stmt] = {}
    for node in ast.parse(module_source(module)).body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            nodes[node.name] = node
        elif isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            nodes[node.targets[0].id] = node
    return nodes


def runtime_block(module: str, first: str, last: str | None = None) -> str:
    """`first` から `last`(省略時は `first`)までの定義の行。すぐ上のコメントの行も含める。末尾は改行 1 つ。"""
    lines = module_source(module).splitlines()
    head = _nodes(module)[first]
    start = min([head.lineno, *(d.lineno for d in getattr(head, "decorator_list", []))]) - 1
    while start > 0 and lines[start - 1].lstrip().startswith("#"):
        start -= 1
    end = _nodes(module)[last or first].end_lineno
    return "\n".join(lines[start:end]) + "\n"


def module_body(module: str) -> str:
    """モジュールの docstring を除いた本体(末尾の改行なし)。"""
    tree = ast.parse(module_source(module))
    assert isinstance(tree.body[0], ast.Expr), module
    return "\n".join(module_source(module).splitlines()[tree.body[0].end_lineno :]).strip("\n")
