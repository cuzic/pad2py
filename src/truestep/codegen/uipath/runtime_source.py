"""実行の部品の正 `runtime/src/pad2py_runtime/*.py` から、1 ファイルの出力に埋める部品のソースを取り出す。

`--layout package` はこのファイルをそのまま同梱する(`--runtime vendor`)か、入れたものを使う(`--runtime package`)。
"""

from __future__ import annotations

import ast
import functools
import re
from pathlib import Path

# wheel では hatch の force-include で隣に写す(pyproject.toml)。リポジトリでは runtime/ を読む
_PACKAGED = Path(__file__).resolve().with_name("pad2py_runtime")
RUNTIME_DIR = _PACKAGED if _PACKAGED.is_dir() else Path(__file__).resolve().parents[4] / "runtime/src/pad2py_runtime"


@functools.cache
def module_source(module: str) -> str:
    return (RUNTIME_DIR / f"{module}.py").read_text(encoding="utf-8")


def runtime_version() -> str:
    match = re.search(r'^__version__ = "([^"]+)"$', module_source("__init__"), re.MULTILINE)
    assert match, "runtime/src/pad2py_runtime/__init__.py に __version__ が無い"
    return match.group(1)


@functools.cache
def _tree(module: str) -> ast.Module:
    return ast.parse(module_source(module))


@functools.cache
def _nodes(module: str) -> dict[str, ast.stmt]:
    nodes: dict[str, ast.stmt] = {}
    for node in _tree(module).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            nodes[node.name] = node
        elif isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            nodes[node.targets[0].id] = node
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            nodes[node.target.id] = node
    return nodes


def runtime_block(module: str, *names: str) -> str:
    """`names` の定義(この順に続けて並んでいること)の行。最初の定義のすぐ上のコメントの行も含める。末尾は改行 1 つ。

    部品の区切りのコメントは、次の定義との間に空行を置く(置かないと部品の一部として 1 ファイルの出力に入る)。
    """
    lines = module_source(module).splitlines()
    nodes = [_nodes(module)[name] for name in names]
    body = _tree(module).body
    first = next(i for i, node in enumerate(body) if node is nodes[0])
    assert body[first : first + len(nodes)] == nodes, f"{module}: {names} は続けて並んでいない"
    head = nodes[0]
    start = min([head.lineno, *(d.lineno for d in getattr(head, "decorator_list", []))]) - 1
    while start > 0 and lines[start - 1].lstrip().startswith("#"):
        start -= 1
    return "\n".join(lines[start : nodes[-1].end_lineno]) + "\n"


def module_body(module: str) -> str:
    """モジュールの docstring と末尾の公開の名前の並びを除いた本体(末尾の改行なし)。"""
    tree = ast.parse(module_source(module))
    assert isinstance(tree.body[0], ast.Expr), module
    body = "\n".join(module_source(module).splitlines()[tree.body[0].end_lineno :])
    return body.split(f"\n{PUBLIC_MARKER}")[0].strip("\n")


# 部品のモジュールの末尾にある、公開の名前の並び(`cstr = _vb_cstr`)の始まりの行。1 ファイルの出力には入れない
PUBLIC_MARKER = "# 公開の名前"
# 先頭の `_` とモジュールの名前を外すと、予約語・組み込み・モジュールの名前と重なるもの
_PUBLIC_OVERRIDES = {"_vb_and": "and_", "_vb_or": "or_", "_vb_bool": "cbool", "_vb_not": "not_", "_web_open": "open_browser"}


def public_name(module: str, name: str) -> str:
    """`_vb_cstr` → `cstr`、`_web_click` → `click`、`_TimeSpan` → `TimeSpan`。"""
    if name in _PUBLIC_OVERRIDES:
        return _PUBLIC_OVERRIDES[name]
    bare = name.lstrip("_")
    return bare.removeprefix(f"{module}_")


@functools.cache
def public_names(module: str) -> dict[str, str]:
    """生成コードが使う部品の名前 → 公開の名前。関数・クラスで `_` で始まるもの、vb の `_vb_` で始まる代入
    (`_vb_nothing`・型の別名)、web の `_web_re`。"""
    names = {
        name: public_name(module, name)
        for name, node in _nodes(module).items()
        if name.startswith("_")
        and (isinstance(node, (ast.FunctionDef, ast.ClassDef)) or (module == "vb" and name.startswith("_vb_")))
    }
    if module == "web":
        names["_web_re"] = "re"  # 生成コードの `_web_re.compile(...)` は `import re` の `re.compile(...)` にする
    return names


def public_block(module: str) -> str:
    """部品のモジュールの末尾に置く、公開の名前の並び(tests/test_uipath_package_layout.py が一致を確かめる)。"""
    lines = [f"{PUBLIC_MARKER}(生成コードは `from pad2py_runtime import {module}` で `{module}.<名前>` と使う)"]
    lines += [f"{pub} = {name}" for name, pub in public_names(module).items() if name != "_web_re"]
    return "\n".join(lines) + "\n"
