"""実 UiPath コーパスを「変換の単位」ごとに変換し、変換し終えた単位の数と、
TODO の種類ごとに「それだけを直すと変換し終わる単位の数」を出す。

単位: `project.json` があり `main` のファイルが実在するディレクトリは
プロジェクト 1 つ（`generate_project_from_json`、Invoke Workflow File を結線する）。
どの main からも辿れない .xaml（プロジェクトの外、main が欠けたか拒否されたプロジェクトの中、
main から呼ばれない部品）は、ファイル 1 つ（`generate_project_python` をそのファイルから呼ぶ。
呼び出し先は結線されるので、部品の TODO は呼ぶ側の単位にも数えられる）。
拒否（例外）も 1 つの TODO の種類として数える。

    uv run python -W ignore -m tools.uipath_todo_rank ~/flowir-corpus/uipath
"""
from __future__ import annotations

import collections
import json
import re
import sys
from pathlib import Path

from dump_daemon.uipath_codegen.render import VB_SOURCE_MARK
from dump_daemon.uipath_codegen import (
    ObjectRepository,
    _discover_workflow_files,
    generate_project_from_json,
    generate_project_python,
)

_TODO = "# TODO:"
_CSHARP_NOTE = "this workflow writes expressions in C#"
# (ContinueOnError) や [DelayBefore, Timeout] のような属性名だけの並び
_KEEP = re.compile(r"[(\[][A-Z]\w*(?:, [A-Z]\w*)*[)\]]")
_HIDE = str.maketrans("()[]", "\x03\x04\x05\x06")  # 潰す対象から外す印
_SHOW = str.maketrans("\x03\x04\x05\x06", "()[]")


def todo_kind(text: str) -> str:
    """TODO の文から、値の違い（引用・数・括弧の中身・名前空間）を除いた種類を作る。"""
    text = text.split(" attrs=", 1)[0].split(" " + VB_SOURCE_MARK, 1)[0]  # 元の式で割らない
    if text.startswith("unresolved Invoke Workflow File:"):  # 呼び出し先の名前で割らない
        return "unresolved Invoke Workflow File"
    text = re.sub(r"^unknown activity \(.*?\): (?=\{)", "unknown activity: ", text)  # 表示名
    text = re.sub(r"\{[^{}]*\}(?=\w)", "", text)  # {名前空間}Local → Local
    text = re.sub(  # ['DelayBefore'] の引用を外して、属性名として残す
        r"\[('[A-Z]\w*'(?:, '[A-Z]\w*')*)\]", lambda m: m[0].replace("'", ""), text
    )
    text = re.sub(r"'[^']*'|\"[^\"]*\"", "'…'", text)
    text = re.sub(r"^argument\(s\) .+? are ", "argument(s) … are ", text)  # 引数名
    while True:  # 入れ子の括弧を内側から潰す（潰した印は括弧を含まない文字にしておく）
        new = _KEEP.sub(lambda m: m[0].translate(_HIDE), text)
        new = re.sub(r"\([^()]*\)", "\x01", re.sub(r"\[[^\[\]]*\]", "\x02", new))
        if new == text:
            break
        text = new
    text = text.replace("\x01", "(…)").replace("\x02", "[…]").translate(_SHOW)
    return re.sub(r"\d+", "…", text).strip()[:120]


def todo_kinds(code: str) -> set[str]:
    return {
        todo_kind(line.strip()[len(_TODO):].strip())
        for line in code.splitlines()
        if line.strip().startswith(_TODO) and _CSHARP_NOTE not in line  # 理由の説明で、足りないものではない
    }


def _reached(entry: Path, project_dir: Path) -> set[Path]:
    cache: dict = {}
    order: list[Path] = []
    try:
        _discover_workflow_files(entry, cache, order, project_dir, ObjectRepository(project_dir))
    except Exception:  # noqa: BLE001 — main の拒否はプロジェクトの単位で数える
        pass
    return {entry, *order}


def iter_units(corpus: Path):
    """(単位の名前, 変換する関数) を返す。"""
    covered: set[Path] = set()
    for pj in sorted(corpus.rglob("project.json")):
        main = json.loads(pj.read_text(encoding="utf-8-sig")).get("main")
        if main and (pj.parent / main).is_file():
            covered |= _reached((pj.parent / main).resolve(), pj.parent.resolve())
            yield pj.parent.relative_to(corpus).as_posix() + "/", lambda d=pj.parent: generate_project_from_json(d)
    for xaml in sorted(corpus.rglob("*.xaml")):
        if xaml.resolve() not in covered:
            yield xaml.relative_to(corpus).as_posix(), lambda f=xaml: generate_project_python(f)


def unit_kinds(convert) -> set[str]:
    try:
        return todo_kinds(convert())
    except Exception as e:  # noqa: BLE001 — 拒否も種類の 1 つとして数える
        return {todo_kind(f"refused: {type(e).__name__}: {str(e).splitlines()[0] if str(e) else ''}")}


def rank(units: dict[str, set[str]]) -> list[tuple[str, int, int]]:
    """(種類, それだけが残る単位の数, それを含む単位の数) を前者・後者の降順で。"""
    sole = collections.Counter(next(iter(k)) for k in units.values() if len(k) == 1)
    total = collections.Counter(kind for k in units.values() for kind in k)
    return sorted(((k, sole[k], n) for k, n in total.items()), key=lambda r: (-r[1], -r[2], r[0]))


def main(corpus: str) -> int:
    units = {name: unit_kinds(convert) for name, convert in iter_units(Path(corpus))}
    done = sorted(n for n, k in units.items() if not k)
    refused = sum(1 for k in units.values() if any(x.startswith("refused:") for x in k))
    print(f"units {len(units)}  done {len(done)}  refused {refused}  "
          f"todo {len(units) - len(done) - refused}")
    print("only  units  kind")
    for kind, sole, total in rank(units):
        print(f"{sole:4}  {total:5}  {kind}")
        for name in sorted(n for n, k in units.items() if k == {kind}):
            print(f"            {name}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
