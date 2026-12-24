"""`--layout package`: ワークフロー 1 本を 1 モジュールにし、実行の部品を `pad2py_runtime` に出す。

部品の正は今までどおり `render.py`・`web.py` の文字列。プロジェクトで使われた部品だけを
`pad2py_runtime/vb.py`・`web.py` に書き、各モジュールは使う名前だけを import する。
1 ファイルの出力では部品がワークフローごとに重ねて定義され、後の定義が残っていた。ここでは 1 つだけ定義する
(部品の文字列はワークフローによらず同じなので、意味は変わらない)。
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
import unicodedata
import warnings
from pathlib import Path

from . import WEB_HELPER_SOURCE, _collect_imports, _project_entry, _render_project

RUNTIME = "pad2py_runtime"
LINE_LENGTH = 120  # 研修のテンプレートの ruff の設定


def generate_project_package(project_dir: str | Path, package: str | None = None) -> dict[str, str]:
    """`project.json` のプロジェクトを、相対パス → ソースの辞書にする。

    `package` はワークフローのモジュールを入れるパッケージの名前(既定はプロジェクトのフォルダ名を小文字にしたもの)。
    入口は `python -m <package>` で動く。
    """
    project_dir = Path(project_dir)
    if not package:
        package = re.sub(r"\W", "_", project_dir.resolve().name).lower().lstrip("_0123456789") or "workflows"
        if package in sys.stdlib_module_names or package == RUNTIME:  # `python -m` の cwd が標準のモジュールを隠す
            package += "_"
    entry_name, workflows = _render_project(_project_entry(project_dir), project_dir)
    # Python は識別子を NFKC にする(`処理１` → `処理1`)。モジュールのファイル名と import もそれに揃える。
    workflows = [(unicodedata.normalize("NFKC", name), imports, function) for name, imports, function in workflows]
    entry_name = unicodedata.normalize("NFKC", entry_name)
    functions = {name: function for name, _, function in workflows}
    uses_web = any(WEB_HELPER_SOURCE in imports for _, imports, _ in workflows)

    # 部品の定義は、全ワークフローの関数をまとめて `_collect_imports` に通すと、登録の順に 1 つずつ並ぶ。
    helpers = [
        item
        for item in _collect_imports([line for _, _, function in workflows for line in function])
        if item != WEB_HELPER_SOURCE and not _is_import_line(item)
    ]
    helper_lines = "\n\n\n".join(helpers).splitlines()
    vb_imports = sorted(
        {
            item
            for _, imports, _ in workflows
            for item in [*imports, *_collect_imports(helper_lines)]
            if _is_import_line(item)
        }
    )
    vb_source = "\n".join(vb_imports) + "\n\n\n" + "\n\n\n".join(helpers) + "\n" if helpers else ""
    vb_names = _top_level_names(vb_source)
    web_names = _top_level_names(WEB_HELPER_SOURCE) if uses_web else set()

    files = {f"{RUNTIME}/__init__.py": '"""pad2py が出力した実行の部品。"""\n'}
    if helpers:
        files[f"{RUNTIME}/vb.py"] = '"""VB.NET の規則の部品。"""\n\n' + vb_source
    if uses_web:
        # 既定のプロファイルは 1 ファイルの出力と同じく、動かしたスクリプト(ここでは `__main__`)の隣に置く。
        files[f"{RUNTIME}/web.py"] = '"""Web 操作の部品(Playwright)。"""\n' + _replace_once(
            WEB_HELPER_SOURCE,
            'globals().get("__file__", "workflow.py")',
            'getattr(__import__("sys").modules.get("__main__"), "__file__", None) or "workflow.py"',
        )
    files[f"{package}/__init__.py"] = '"""pad2py が UiPath のプロジェクトから出力したワークフロー。"""\n'
    for name, imports, function in workflows:
        files[f"{package}/{name}.py"] = _module_source(name, imports, function, functions, vb_names, web_names)
    # 知見362: 入口。ロボットの既定は Info 以上を記録する(知見341、Trace は記録されない)。
    files[f"{package}/__main__.py"] = (
        "import logging\n\n"
        f"from .{entry_name} import {entry_name}\n\n"
        'if __name__ == "__main__":\n'
        '    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")\n'
        f"    {entry_name}()\n"
    )
    return files | _ruff_tidy({rel: source for rel, source in files.items() if rel.startswith(f"{package}/")})


def write_project_package(project_dir: str | Path, out_dir: str | Path, package: str | None = None) -> list[Path]:
    """`generate_project_package` の結果を `out_dir` に書き、書いたパスを返す。"""
    written = []
    for rel, source in generate_project_package(project_dir, package).items():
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
    vb_names: set[str],
    web_names: set[str],
) -> str:
    used = _global_names(symtable.symtable("\n".join(function), name, "exec"))
    head = sorted({item for item in imports if _is_import_line(item) and _bound_name(item) in used})
    blocks = ["\n".join(head)] if head else []
    used -= {_bound_name(item) for item in head}
    runtime = [
        f"from {RUNTIME}.{module} import {', '.join(sorted(names & used))}"
        for module, names in (("vb", vb_names), ("web", web_names))
        if names & used
    ]
    if runtime:
        blocks.append("\n".join(runtime))
    # shortcut: 呼び出しが輪になるワークフロー(A→B→A)は、先頭の import では読み込めない。コーパスには無い。
    calls = [f"from .{other} import {other}" for other in sorted(functions) if other != name and other in used]
    if calls:
        blocks.append("\n".join(calls))
    return "\n\n".join(blocks) + ("\n\n\n" if blocks else "") + "\n".join(_wrap_comments(function)) + "\n"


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


def _ruff_tidy(files: dict[str, str]) -> dict[str, str]:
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


def _replace_once(text: str, old: str, new: str) -> str:
    assert text.count(old) == 1, old
    return text.replace(old, new)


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
        elif isinstance(node, (ast.Import, ast.ImportFrom)):  # 生成コードは `_web_re` なども直に使う
            names.update(a.asname or a.name.split(".")[0] for a in node.names)
    return names
