"""実コーパスの生成コードが呼ぶ Web ヘルパー(`_web_*`)のうち、実機 probe の run
(tests/test_uipath_probe_runs.py の EXPECTED)で、ラベルを書く try ブロック(ロボットの出力とラベルごとに比べる範囲)の
中で一度も呼ばれないものを出す。空でも、各ヘルパーが一度は比べた範囲で動いたというだけで、
引数の組み合わせや、そのラベルで効果を読んだかまでは見ない。

    uv run python -W ignore -m tools.uipath_web_probe_coverage ~/flowir-corpus/uipath
"""
from __future__ import annotations

import collections
import re
import sys
import tempfile
from pathlib import Path

from dump_daemon.uipath_codegen import WEB_HELPER_SOURCE
from tools.uipath_todo_rank import iter_units

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
import test_uipath_probe_runs as probe  # noqa: E402

CALL = re.compile(r"\b(_web_\w+)\(")


def web_calls(code: str) -> set[str]:
    """生成コード(埋め込んだヘルパーの定義を除く)が呼ぶ `_web_*`。Web を使わないなら空。"""
    if WEB_HELPER_SOURCE not in code:
        return set()
    body = code.replace(WEB_HELPER_SOURCE, "")
    return {name for line in body.splitlines() if not line.lstrip().startswith("#") for name in CALL.findall(line)}


def guarded_web_calls(code: str) -> set[str]:
    """try の本体(except より前)が `'label|OK` を書く try ブロックの中の `_web_*` 呼び出し。"""
    lines, names = code.replace(WEB_HELPER_SOURCE, "").splitlines(), set()
    for i, line in enumerate(lines):
        if line.strip() != "try:":
            continue
        indent = len(line) - len(line.lstrip())
        body = []
        for inner in lines[i + 1:probe._try_end(lines, i)]:
            if len(inner) - len(inner.lstrip()) == indent and inner.lstrip().startswith("except"):
                break
            body.append(inner)
        if re.search(r"'[^'|]+\|OK", "\n".join(body)):
            names |= {name for inner in body if not inner.lstrip().startswith("#") for name in CALL.findall(inner)}
    return names


def main(corpus: str) -> int:
    used: collections.Counter[str] = collections.Counter()
    for _name, convert in iter_units(Path(corpus)):
        try:
            used.update(web_calls(convert()))
        except Exception:  # noqa: BLE001 — 拒否した単位は Web の経路を生成しない
            continue
    with tempfile.TemporaryDirectory() as work:
        covered = set().union(*(guarded_web_calls(probe._convert(n, "http://127.0.0.1:1/", Path(work)))
                                for n in probe.EXPECTED))
    missing = sorted(set(used) - covered)
    for name in missing:
        print(f"{name}\t{used[name]} units")
    print(f"web helpers in corpus {len(used)}, not compared in probe runs {len(missing)}")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
