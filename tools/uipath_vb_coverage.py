"""UiPath の VB の式で書ける項目ごとに、変換器が変換するか(render_expr で試す)と、実コーパスで何個の式に
出るかを数え、design/uipath_vb_expression_coverage.md の表を作る。

    uv run python -W ignore -m tools.uipath_vb_coverage ~/flowir-corpus/uipath > design/uipath_vb_expression_coverage_table.md

項目の一覧は tools/uipath_vb_coverage_items.py(言語仕様・Microsoft.VisualBasic・.NET の型ごと)。
状態は機械的に決める: 例の式がすべて変換できれば done、一部なら partial、どれもできなければ todo。
項目に `fixed` があるとき(UiPath で書けない・意図して変換しない)はそれを使い、変換できてしまったら印を付ける。
"""
from __future__ import annotations

import collections
import json
import re
import sys
from pathlib import Path

import lxml.etree

from dump_daemon.uipath_codegen.render import ScopeInfo, render_expr, use_scope
from dump_daemon.uipath_dsl.types import VbExpr
from tools.uipath_vb_coverage_items import ITEMS, VARIABLES

STATUS_LABEL = {"done": "変換する", "partial": "一部", "passthru": "素通し", "bug": "誤り", "todo": "未対応",
                "out": "対象外", "refuse": "変換しない"}
# 生成コードに残っていてよい大文字で始まるメンバー(Python の名前)
_PY_MEMBERS = {"datetime"}


def is_passthru(form: str, code: str) -> bool:
    """VB のメンバー・名前を変換せずにそのまま書いた(実行すると AttributeError・NameError)。"""
    if re.fullmatch(r"[A-Za-z_]\w*", code) and code not in VARIABLES and code not in ("True", "False", "None"):
        return True
    return any(m not in _PY_MEMBERS for m in re.findall(r"\.([A-Z]\w*)", re.sub(r"'[^']*'|\"[^\"]*\"", "", code)))


def probe_scope() -> ScopeInfo:
    names = {name.lower(): name for name in VARIABLES}
    kinds: dict[str, set[str]] = collections.defaultdict(set)
    for name, kind in VARIABLES.items():
        kinds[kind].add(name.lower())
    return ScopeInfo(
        canonical_names=names,
        variable_names=frozenset(names),
        data_row_vars=frozenset(kinds["row"]),
        data_table_vars=frozenset(kinds["table"]),
        datetime_vars=frozenset(kinds["datetime"]),
        sequence_vars=frozenset(kinds["array"] | kinds["list"]),
        indexable_vars=frozenset(kinds["array"] | kinds["list"] | kinds["dict"]),
        exception_vars=frozenset(kinds["exception"]),
        json_object_vars=frozenset(kinds["json"]),
    )


def try_render(text: str) -> tuple[bool, str]:
    with use_scope(probe_scope()):
        try:
            return True, render_expr(VbExpr(text))
        except NotImplementedError as error:
            return False, str(error).split(" — in VB:", 1)[0]


def corpus_expressions(root: Path) -> list[str]:
    """VB のプロジェクトの XAML から `[...]` の式を集める(C# のプロジェクトは除く)。"""
    csharp_dirs = []
    for project in root.rglob("project.json"):
        try:
            if json.loads(project.read_text(encoding="utf-8-sig")).get("expressionLanguage") == "CSharp":
                csharp_dirs.append(project.parent)
        except (ValueError, OSError):
            pass
    out = []
    for path in root.rglob("*.xaml"):
        if any(d in path.parents for d in csharp_dirs):
            continue
        try:
            tree = lxml.etree.parse(str(path))
        except (lxml.etree.XMLSyntaxError, OSError):
            continue
        for elem in tree.iter():
            if not isinstance(elem.tag, str):
                continue
            values = list(elem.attrib.values())
            if elem.text:
                values.append(elem.text)
            for value in values:
                value = value.strip()
                if value.startswith("[") and value.endswith("]") and len(value) > 2:
                    out.append(value[1:-1])
            if elem.tag.endswith(("VisualBasicValue", "VisualBasicReference")) and elem.get("ExpressionText"):
                out.append(elem.get("ExpressionText"))
    return out


def main(argv: list[str]) -> int:
    expressions = corpus_expressions(Path(argv[1]).expanduser()) if len(argv) > 1 else []
    print(f"<!-- 生成: tools/uipath_vb_coverage.py。コーパスの VB の式 {len(expressions)} 個 -->")
    totals: collections.Counter[str] = collections.Counter()
    section = None
    rows: list[str] = []
    for item in ITEMS:
        if item.section != section:
            section = item.section
            rows.append(f"\n### {section}\n")
            rows.append("| 項目 | 例 | 状態 | コーパス | 変換の結果・理由 |")
            rows.append("|---|---|---|---:|---|")
        forms = [f for f in item.forms if f]
        results = [try_render(form) for form in forms]
        passthru = [good and is_passthru(form, code) for form, (good, code) in zip(forms, results)]
        results = [(good and not bad, code if not bad else "素通し: " + code)
                   for (good, code), bad in zip(results, passthru)]
        ok = sum(r[0] for r in results)
        status = "done" if results and ok == len(results) else "partial" if ok else "todo"
        if any(passthru) and status != "done":
            status = "passthru"
        if item.fixed:
            if ok and item.fixed in ("out", "refuse"):
                status = item.fixed + "?"  # 変換できてしまった。表を見直す
            else:
                status = item.fixed
        totals[status.rstrip("?")] += 1
        count = sum(1 for e in expressions if re.search(item.pattern, e, re.I)) if item.pattern else ""
        detail = []
        for form, (good, text) in zip(forms, results):
            shown = text if len(text) <= 90 else text[:87] + "..."
            if good or shown.startswith("素通し: "):
                detail.append(f"`{form}` → " + (f"`{shown}`" if good else f"素通し `{shown[5:]}`"))
            else:
                detail.append(f"`{form}` → TODO: {shown}")
        if item.note:
            detail.append(item.note)
        label = STATUS_LABEL.get(status.rstrip("?"), status) + ("?" if status.endswith("?") else "")
        cell = "<br>".join(d.replace("|", "\\|") for d in detail)
        example = item.forms[0].replace("|", "\\|") if item.forms else ""
        rows.append(f"| {item.name} | `{example}` | {label} | {count} | {cell} |")
    print("項目の数: " + "、".join(f"{STATUS_LABEL[k]} {totals[k]}" for k in STATUS_LABEL if totals[k]))
    print("\n".join(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
