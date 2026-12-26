"""`--layout package`: ワークフロー 1 本を 1 モジュールにし、実行の部品は `pad2py_runtime` から import する。

部品の正は `runtime/src/pad2py_runtime/*.py`。`--runtime vendor` は使うモジュールのファイルをそのまま同梱し(研修用)、
`--runtime package` は同梱せず `uv add` で入れたものを使う(本番用)。import はどちらも同じなので、
vendor から package へはフォルダを消して `uv add` するだけで移れる。
"""

from __future__ import annotations

import ast
import importlib.util
import re
import shutil
import subprocess
import symtable
import sys
import tempfile
import tokenize
import unicodedata
import warnings
from pathlib import Path

from . import _project_entry, _render_project
from .runtime_source import module_body, module_source, public_names, runtime_version

RUNTIME = "pad2py_runtime"
RUNTIME_DIST = "pad2py-runtime"
RUNTIME_MODULES = ("vb", "web", "excel", "credentials")
LINE_LENGTH = 120  # 研修のテンプレートの ruff の設定
# 部品のモジュールが中で import するライブラリ(web は関数の中で import するので、ここに書く)
_RUNTIME_MODULE_DISTS = {"web": ["playwright"], "excel": ["openpyxl"], "credentials": ["pywin32; sys_platform == 'win32'"]}
# import の名前と配布の名前が違うもの
_DISTS = {
    "PIL": "pillow", "docx": "python-docx", "pptx": "python-pptx", "dateutil": "python-dateutil", "yaml": "pyyaml",
    **dict.fromkeys(
        ["win32com", "win32cred", "pywintypes", "win32api", "win32con", "win32gui", "win32clipboard"],
        "pywin32; sys_platform == 'win32'",
    ),
}


def generate_project_package(
    project_dir: str | Path, package: str | None = None, runtime: str = "vendor"
) -> dict[str, str]:
    """`project.json` のプロジェクトを、相対パス → ソースの辞書にする。

    `package` はワークフローのモジュールを入れるパッケージの名前(既定はプロジェクトのフォルダ名を小文字にしたもの)。
    入口は `python -m <package>` で動く。`runtime` は "vendor"(部品を同梱)か "package"(同梱しない)。
    """
    if runtime not in ("vendor", "package"):
        raise ValueError(f"runtime must be 'vendor' or 'package': {runtime!r}")
    project_dir = Path(project_dir)
    if not package:
        package = re.sub(r"\W", "_", project_dir.resolve().name).lower().lstrip("_0123456789") or "workflows"
        if package in sys.stdlib_module_names or package == RUNTIME:  # `python -m` の cwd が標準のモジュールを隠す
            package += "_"
    entry_name, workflows = _render_project(_project_entry(project_dir), project_dir, typed=True)
    # Python は識別子を NFKC にする(`処理１` → `処理1`)。モジュールのファイル名と import もそれに揃える。
    workflows = [(unicodedata.normalize("NFKC", name), imports, function) for name, imports, function in workflows]
    entry_name = unicodedata.normalize("NFKC", entry_name)
    functions = {name: function for name, _, function in workflows}
    runtime_names = {module: _top_level_names(module_body(module)) for module in RUNTIME_MODULES}

    files = {}
    for name, imports, function in workflows:
        files[f"{package}/{name}.py"] = _module_source(name, imports, function, functions, runtime_names)
    # Out 引数のある入口は Out の値を返すが、使わない(reportUnusedCallResult)
    returns = re.search(rf"^def {re.escape(entry_name)}\(.*\) -> ", files[f"{package}/{entry_name}.py"], re.MULTILINE)
    call = f"{'_ = ' if returns else ''}{entry_name}()"
    # 知見362: 入口。ロボットの既定は Info 以上を記録する(知見341、Trace は記録されない)。
    files[f"{package}/__main__.py"] = (
        "import logging\n\n"
        f"from .{entry_name} import {entry_name}\n\n"
        'if __name__ == "__main__":\n'
        '    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")\n'
        f"    {call}\n"
    )
    used_modules = [
        module
        for module in RUNTIME_MODULES
        if any(re.search(rf"^from {RUNTIME} import .*\b{module}\b", source, re.MULTILINE) for source in files.values())
    ]
    version = runtime_version()
    dists = sorted(
        {dist for module in used_modules for dist in _RUNTIME_MODULE_DISTS.get(module, [])}
        | {dist for source in files.values() for dist in _third_party_dists(source, package)}
    )
    # pad2py-runtime は PyPI に無い(同じ名前を他人が登録しうる)ので、取得元を明示して入れる
    runtime_add = (
        f'uv add "{RUNTIME_DIST} @ git+<pad2py のリポジトリ>@<版 {version} のタグ>#subdirectory=runtime"'
        f"(社内の index に置いたなら uv add --index <index> {RUNTIME_DIST}=={version})"
    )
    files[f"{package}/__init__.py"] = (
        '"""pad2py が UiPath のプロジェクトから出力したワークフロー。\n\n'
        f"実行の部品: {RUNTIME} {version}"
        + ("(このフォルダの隣に同梱。本番では消して uv add で入れる)" if runtime == "vendor" else "")
        + "\n"
        + (f"部品の入れ方: {runtime_add}\n" if runtime == "package" else "")
        + (f"要るライブラリ: {uv_add_line(dists)}\n" if dists else "")
        + '"""\n\n'
        f'PAD2PY_RUNTIME_VERSION = "{version}"\n'
    )
    # vendor の部品はワークフローと同じ src の中にあるので、ruff は first-party と見る
    files = _ruff_tidy(files, first_party=runtime == "vendor")
    if runtime == "vendor":
        files[f"{RUNTIME}/__init__.py"] = module_source("__init__")
        files |= {f"{RUNTIME}/{module}.py": module_source(module) for module in used_modules}
    return files


def uv_add_line(dists: list[str]) -> str:
    return "uv add " + " ".join(f'"{dist}"' if " " in dist else dist for dist in dists)


def _third_party_dists(source: str, package: str) -> set[str]:
    """モジュールの import のうち、標準のライブラリ・部品・同じパッケージでないものの配布の名前。"""
    tops = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            tops.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            tops.add(node.module.split(".")[0])
    tops -= {RUNTIME, package, *sys.stdlib_module_names}
    return {_DISTS.get(top, top) for top in tops}


def write_project_package(
    project_dir: str | Path, out_dir: str | Path, package: str | None = None, runtime: str = "vendor"
) -> list[Path]:
    """`generate_project_package` の結果を `out_dir` に書き、書いたパスを返す。"""
    written = []
    for rel, source in generate_project_package(project_dir, package, runtime).items():
        path = Path(out_dir) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")
        written.append(path)
    return written


def _module_source(
    name: str,
    imports: list[str],
    function: list[str],
    functions: dict[str, list[str]],
    runtime_names: dict[str, set[str]],
) -> str:
    function = _unshadow_types(_dsl_calls(function))
    table = symtable.symtable("\n".join(function), name, "exec")
    used = _global_names(table)
    renames: dict[str, str] = {}
    modules = []
    for module, names in runtime_names.items():
        if not names & used - {"_web_re"}:
            renames |= {"_web_re": "re"} if "_web_re" in used else {}
            continue
        # ワークフローの変数に同じ名前(`web` など)があれば、部品のモジュールは別の名前で読む
        alias = module
        while alias in _all_names(table):
            alias += "_rt" if alias == module else "_"
        modules.append(module if alias == module else f"{module} as {alias}")
        for ref in names & used:
            public = ref if not ref.startswith("_") else public_names(module).get(ref)
            assert public, f"{module}.{ref} に公開の名前が無い(生成コードが部品の内部の名前を使っている)"
            # shortcut: `re` という変数のあるワークフローでは `re.compile` が隠れる(`os` なども同じ)。コーパスには無い。
            renames[ref] = "re" if ref == "_web_re" else f"{alias}.{public}"
    if renames:
        function = _rename(function, renames)
        # Python 3.11 までの tokenize は f 文字列の中の名前を分けないので、書き換えが漏れる
        left = set(renames) & _global_names(symtable.symtable("\n".join(function), name, "exec"))
        assert not left, f"部品の名前 {sorted(left)} を書き換えられなかった(Python 3.12 以上で変換する)"
        if "_web_re" in renames:
            imports = [*imports, "import re"]
            used.add("re")
    used -= set(renames)
    head = sorted({item for item in imports if _is_import_line(item) and _bound_name(item) in used})
    blocks = ["\n".join(head)] if head else []
    used -= {_bound_name(item) for item in head}
    if modules:
        blocks.append(f"from {RUNTIME} import {', '.join(modules)}")
    # shortcut: 呼び出しが輪になるワークフロー(A→B→A)は、先頭の import では読み込めない。コーパスには無い。
    calls = [f"from .{other} import {other}" for other in sorted(functions) if other != name and other in used]
    if calls:
        blocks.append("\n".join(calls))
    return "\n\n".join(blocks) + ("\n\n\n" if blocks else "") + "\n".join(_wrap_comments(_mark_unused(function))) + "\n"


def _unshadow_types(lines: list[str]) -> list[str]:
    """`_vb_nothing(型)`・`_vb_todo(式, 型)` は型の式を実行時に読む。関数に同じ名前の変数(`list`・ForEach の `str`
    など)があると UnboundLocalError になるので、その関数では型を渡さない(`None`・`_vb_todo(式)`)。
    そうした関数は注釈の型の名前も隠れていて、型の点検はもともと通らない。"""
    tree = ast.parse("\n".join(lines))
    edits: list[tuple[int, int, int, int, str]] = []  # (行, 始まりの byte, 終わりの行, 終わりの byte, 入れる文字)
    for function in tree.body:
        if not isinstance(function, ast.FunctionDef):
            continue
        nodes = list(ast.walk(function))
        local = {n.id for n in nodes if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
        local |= {a.arg for n in nodes if isinstance(n, ast.arguments) for a in [*n.posonlyargs, *n.args, *n.kwonlyargs]}
        for call in nodes:
            if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
                    and call.func.id in ("_vb_nothing", "_vb_todo") and call.args):
                continue
            kind = call.args[-1] if call.func.id == "_vb_nothing" or len(call.args) == 2 else None
            if kind is None or not {n.id for n in ast.walk(kind) if isinstance(n, ast.Name)} & local:
                continue
            new = "None" if call.func.id == "_vb_nothing" else f"_vb_todo({ast.unparse(call.args[0])})"
            assert call.end_lineno is not None and call.end_col_offset is not None
            edits.append((call.lineno, call.col_offset, call.end_lineno, call.end_col_offset, new))
    out = list(lines)
    for lineno, start, end_lineno, end, text in sorted(edits, reverse=True):
        head, tail = out[lineno - 1].encode()[:start], out[end_lineno - 1].encode()[end:]
        out[lineno - 1:end_lineno] = [(head + text.encode() + tail).decode()]
    return out


def _mark_unused(lines: list[str]) -> list[str]:
    """読まれない変数と引数を型の点検(reportUnusedVariable・reportUnusedParameter)と ruff(F841・B007)に知らせる。
    多くは TODO に残った活動が読むはずのもの(例: Send Outlook Mail の `subject`)なので消さない。
    変数は頭に `_` を付けた名前にし、引数(呼ぶ側が名前で渡すので変えない)は関数の先頭で `del` する。"""
    tree = ast.parse("\n".join(lines))
    edits: list[tuple[int, int, int, str]] = []  # (行, 始まりの byte, 終わりの byte, 入れる文字)
    inserts: dict[int, list[str]] = {}  # 行 → その前に入れる行
    for function in tree.body:
        if not isinstance(function, ast.FunctionDef):
            continue
        nodes = list(ast.walk(function))
        loaded = {n.id for n in nodes if isinstance(n, ast.Name) and not isinstance(n.ctx, ast.Store)}
        loaded |= {n.target.id for n in nodes if isinstance(n, ast.AugAssign) and isinstance(n.target, ast.Name)}
        stores = [n for n in nodes if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)]
        all_names = loaded | {n.id for n in stores} | {a.arg for n in nodes if isinstance(n, ast.arguments)
                                                        for a in [*n.posonlyargs, *n.args, *n.kwonlyargs]}
        unused = sorted({n.id for n in stores} - loaded, key=lambda name: min(n.lineno for n in stores if n.id == name))
        unused = [name for name in unused if not name.startswith("_") and f"_{name}" not in all_names]
        first = function.body[0]
        indent = lines[first.lineno - 1][: first.col_offset]
        params = [a.arg for a in function.args.args if a.arg not in loaded]
        if params:
            inserts.setdefault(first.lineno, []).extend([
                f"{indent}# 読まれない引数(呼ぶ側が名前で渡すので残す)。TODO を直して使うときは、この del を消す",
                f"{indent}del {', '.join(params)}",
            ])
        for name in unused:
            for node in stores:
                if node.id == name:
                    edits.append((node.lineno, node.col_offset, node.end_col_offset, f"_{name}"))
        if unused:
            line = min(n.lineno for n in stores if n.id in unused)
            text = lines[line - 1]
            names = "・".join(f"_{name}" for name in unused)
            inserts.setdefault(line, []).append(
                f"{text[: len(text) - len(text.lstrip())]}# 読まれない変数 {names}。TODO を直して使うときは、頭の _ を外す"
            )
    out = list(lines)
    for lineno, start, end, text in sorted(edits, reverse=True):
        raw = out[lineno - 1].encode()
        out[lineno - 1] = (raw[:start] + text.encode() + raw[end:]).decode()
    for lineno in sorted(inserts, reverse=True):
        out[lineno - 1:lineno - 1] = inserts[lineno]
    return out


_CMP_NAMES = {"==": "eq", "!=": "ne", "<": "lt", "<=": "le", ">": "gt", ">=": "ge"}
_NOT_LAMBDA = "lambda _x: not _x if isinstance(_x, bool) else ~round(_vb_num(_x))"
# 値が必ず bool の部品(`_vb_bool` で包まなくてよい)
_BOOL_CALLS = {"_vb_bool", "bool", "isinstance", *(f"_vb_{n}" for n in _CMP_NAMES.values())}
# 値が bool でない数(int・float)の部品。`_vb_cmp` は数どうしを変えないので、素の演算子で比べてよい
_NUMBER_CALLS = {"_vb_count", "_vb_dt_count", "len"}


def _dsl_calls(lines: list[str]) -> list[str]:
    """依頼 4: 部品の呼び出しを読める形にする(意味は同じ)。内側から順に、変わらなくなるまで書き換える。

    `_vb_dt_count(t, "Rows")` → `_vb_count(t)`、`(lambda _t: _t[0] > _t[1])(_vb_cmp(a, b))` → `_vb_gt(a, b)`
    (a・b がどちらも数なら `a > b`)、Not の lambda → `_vb_not(x)`、値が bool の式を包む `_vb_bool(...)` は外す。
    """
    while True:
        source = "\n".join(lines)
        tree = ast.parse(source)
        parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
        comments = {tok.start[0] for tok in _tokens(lines) if tok.type == tokenize.COMMENT}
        edits = []
        for node in ast.walk(tree):
            new = _dsl_call(node, source)
            if new is None or any(_dsl_call(d, source) for d in ast.walk(node) if d is not node):
                continue
            assert node.end_lineno is not None and node.end_col_offset is not None
            if comments & set(range(node.lineno, node.end_lineno)):  # 式の中のコメントを失わない
                continue
            new, kind = new
            if kind is not None and ("\n" in new or not _bare_ok(node, parents.get(node), kind)):
                new = f"({new})"  # 演算子の式は、置く場所によって括弧で包む
            edits.append((node.lineno, node.col_offset, node.end_lineno, node.end_col_offset, new))
        if not edits:
            return lines
        out = list(lines)
        for row, col, end_row, end_col, new in sorted(edits, reverse=True):  # 後ろから(入れ子は無い)
            head = out[row - 1].encode()[:col].decode()
            tail = out[end_row - 1].encode()[end_col:].decode()
            # `not(...)`・`if(...)else` のように空白なしで続いていた所に名前・数が来るなら空白を挟む
            head += " " if _word(head[-1:]) and _word(new[:1]) else ""
            tail = (" " if _word(new[-1:]) and _word(tail[:1]) else "") + tail
            out[row - 1 : end_row] = [head + new + tail]
        lines = "\n".join(out).split("\n")


def _word(char: str) -> bool:
    return char.isalnum() or char == "_"


def _tokens(lines: list[str]) -> list[tokenize.TokenInfo]:
    return list(tokenize.generate_tokens(iter(line + "\n" for line in lines).__next__))


def _dsl_call(node: ast.AST, source: str) -> tuple[str, type[ast.expr] | None] | None:
    """`node` の書き換え先の (式の文字列, 演算子の式なら種類)。書き換えないなら None。"""
    if not isinstance(node, ast.Call) or node.keywords:
        return None
    seg = [ast.get_source_segment(source, arg) for arg in node.args]
    callee = node.func.id if isinstance(node.func, ast.Name) else ast.unparse(node.func)
    if callee == "_vb_dt_count" and len(node.args) == 2 and _is_const(node.args[1], "Rows"):
        return f"_vb_count({seg[0]})", None
    if callee == _NOT_LAMBDA and len(node.args) == 1:  # VB の Not は Boolean なら論理の否定
        arg = node.args[0]
        if isinstance(arg, ast.UnaryOp) and isinstance(arg.op, ast.Not):  # `not not x` は `bool(x)`
            return f"bool({ast.get_source_segment(source, arg.operand)})", None
        return (f"not {_operand(node.args[0], seg[0])}", ast.UnaryOp) if _is_bool(node.args[0]) else (f"_vb_not({seg[0]})", None)
    if callee == "_vb_bool" and len(node.args) == 1 and _is_bool(node.args[0]):
        arg = node.args[0]
        return seg[0] or "", None if isinstance(arg, (ast.Call, ast.Constant)) else type(arg)
    op = next((op for op in _CMP_NAMES if callee == f"lambda _t: _t[0] {op} _t[1]"), None)
    inner = node.args[0] if len(node.args) == 1 else None
    if op is None or not (isinstance(inner, ast.Call) and isinstance(inner.func, ast.Name)):
        return None
    if inner.func.id != "_vb_cmp" or len(inner.args) != 2 or inner.keywords:
        return None
    a, b = (ast.get_source_segment(source, arg) or "" for arg in inner.args)
    if all(_is_number(arg) for arg in inner.args):
        return f"{a} {op} {b}", ast.Compare
    return f"_vb_{_CMP_NAMES[op]}({a}, {b})", None


def _operand(node: ast.expr, text: str | None) -> str:
    """`not` の後ろに置く文字列(and/or は括弧で包む)。"""
    return f"({text})" if isinstance(node, ast.BoolOp) else text or ""


def _is_const(node: ast.expr, value: object) -> bool:
    return isinstance(node, ast.Constant) and type(node.value) is type(value) and node.value == value


def _is_bool(node: ast.expr) -> bool:
    # shortcut: 比較は組み込みの値なら bool(VB の値は組み込みの型)。比較を変える型が来るなら、ここで外す
    if isinstance(node, ast.Compare) or (isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not)):
        return True
    if isinstance(node, ast.BoolOp):
        return all(_is_bool(value) for value in node.values)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        return node.func.id in _BOOL_CALLS
    return isinstance(node, ast.Constant) and isinstance(node.value, bool)


def _is_number(node: ast.expr) -> bool:
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        node = node.operand
    if isinstance(node, ast.Constant):
        return type(node.value) in (int, float)
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _NUMBER_CALLS


def _bare_ok(node: ast.AST, parent: ast.AST | None, kind: type[ast.expr]) -> bool:
    """比較・not・and/or の式(`kind`)を、`node` の場所に括弧なしで置けるか。"""
    if kind is ast.BoolOp and isinstance(parent, (ast.BoolOp, ast.UnaryOp)):
        return False
    if isinstance(parent, (ast.stmt, ast.keyword, ast.IfExp, ast.List, ast.Tuple)):
        return True
    if isinstance(parent, ast.Call):
        return node is not parent.func
    return isinstance(parent, ast.BoolOp) or (isinstance(parent, ast.UnaryOp) and isinstance(parent.op, ast.Not))


def _rename(lines: list[str], renames: dict[str, str]) -> list[str]:
    """名前のトークン(属性の `.x` でないもの)を置き換える。文字列やコメントの中は変えない。"""
    out = [list(line) for line in lines]
    prev = None
    edits = []
    for tok in tokenize.generate_tokens(iter(line + "\n" for line in lines).__next__):
        if tok.type == tokenize.NAME and tok.string in renames and not (prev and prev.string == "."):
            edits.append(tok)
        if tok.type not in (tokenize.NL, tokenize.COMMENT):
            prev = tok
    for tok in reversed(edits):  # 同じ行の後ろから置き換えるので、前の位置はずれない
        (row, col), (_, end) = tok.start, tok.end
        out[row - 1][col:end] = renames[tok.string]
    return ["".join(chars) for chars in out]


def _all_names(table: symtable.SymbolTable) -> set[str]:
    """関数(と中の lambda など)に現れる名前のすべて。"""
    names = {s.get_name() for s in table.get_symbols()}
    for child in table.get_children():
        names |= _all_names(child)
    return names


def _wrap_comments(lines: list[str]) -> list[str]:
    """行の長さを超えるコメントの行を折り返す(ruff format はコメントを折り返さない)。"""
    out = []
    for line in lines:
        indent = line[: len(line) - len(line.lstrip())]
        if _width(line) <= LINE_LENGTH or not line.lstrip().startswith("#"):
            out.append(line)
            continue
        wrapped = _wrap(line.lstrip()[1:].strip(), max(LINE_LENGTH - len(indent) - 4, 40))
        out.append(f"{indent}# {wrapped[0]}")
        out.extend(f"{indent}#   {rest}" for rest in wrapped[1:])
    return out


def _width(text: str) -> int:
    """ruff と同じく、全角の字を 2 桁と数える。"""
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)


def _wrap(text: str, width: int) -> list[str]:
    """空白で折り返す。1 語が幅を超えるとき(日本語の文など)は字の途中で切る。"""
    lines = [""]
    for word in text.split():
        candidate = f"{lines[-1]} {word}" if lines[-1] else word
        if _width(candidate) <= width:
            lines[-1] = candidate
            continue
        if lines[-1]:
            lines.append("")
        for ch in word:
            if _width(lines[-1] + ch) > width:
                lines.append("")
            lines[-1] += ch
    return lines


def _ruff_tidy(files: dict[str, str], first_party: bool = False) -> dict[str, str]:
    """import の並び・余分な括弧・`zip(..., strict=False)`・ruff format を ruff に任せる。
    使わない変数と、折り返せない長い行(文字列のデータ)には `# noqa` を付ける。

    使わない変数(F841・B007)は、TODO に残った活動が使うはずのもの(例: Send Outlook Mail の `subject`)なので消さない。
    ruff が無ければ整えずに返す。"""
    if importlib.util.find_spec("ruff") is not None:
        ruff = [sys.executable, "-m", "ruff"]
    elif shutil.which("ruff"):
        ruff = ["ruff"]
    else:
        warnings.warn("ruff が見つからないので、出力を整えない", stacklevel=2)
        return files
    common = ["--isolated", f"--line-length={LINE_LENGTH}", "--target-version=py312", "--quiet"]
    if first_party:
        common.append(f"--config=lint.isort.known-first-party = ['{RUNTIME}']")
    with tempfile.TemporaryDirectory() as tmp:
        for rel, source in files.items():
            (Path(tmp) / rel).parent.mkdir(parents=True, exist_ok=True)
            (Path(tmp) / rel).write_text(source, encoding="utf-8")
        for args in (
            ["check", "--select=I,UP034", "--fix", "--exit-zero"],
            ["check", "--select=B905", "--fix", "--unsafe-fixes", "--exit-zero"],  # zip の既定の strict=False を書くだけ
            ["format"],
            ["check", "--select=F841,B007,E501", "--add-noqa"],
            ["format"],
        ):
            run = subprocess.run([*ruff, *args, *common, "."], cwd=tmp, capture_output=True, text=True)
            if run.returncode != 0:  # 構文エラーなど。出力を失わないよう、整えずに返す
                warnings.warn(f"ruff {args[0]} が失敗したので、出力を整えない: {run.stderr.strip()}", stacklevel=2)
                return files
        return {rel: (Path(tmp) / rel).read_text(encoding="utf-8") for rel in files}


def _global_names(table: symtable.SymbolTable) -> set[str]:
    """関数(と中の lambda など)が外から読む名前。同じ名前のローカル変数は外さない。"""
    names = {s.get_name() for s in table.get_symbols() if s.is_global() and s.is_referenced()}
    for child in table.get_children():
        names |= _global_names(child)
    return names


def _is_import_line(item: str) -> bool:
    return "\n" not in item and item.startswith(("import ", "from "))


def _bound_name(import_line: str) -> str:
    """`import a.b` → `a`、`import a as b` → `b`、`from a import b` → `b`。"""
    words = import_line.split()
    return words[-1] if " as " in import_line or words[0] == "from" else words[1].split(".")[0]


def _top_level_names(source: str) -> set[str]:
    names: set[str] = set()
    for node in ast.parse(source).body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            names.update(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):  # 生成コードは `_web_re` なども直に使う
            names.update(a.asname for a in node.names if a.asname and a.asname.startswith("_"))
    return names
