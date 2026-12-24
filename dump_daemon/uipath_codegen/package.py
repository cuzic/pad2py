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
    # 知見362: 入口。ロボットの既定は Info 以上を記録する(知見341、Trace は記録されない)。
    files[f"{package}/__main__.py"] = (
        "import logging\n\n"
        f"from .{entry_name} import {entry_name}\n\n"
        'if __name__ == "__main__":\n'
        '    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")\n'
        f"    {entry_name}()\n"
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
    return "\n\n".join(blocks) + ("\n\n\n" if blocks else "") + "\n".join(_wrap_comments(function)) + "\n"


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
