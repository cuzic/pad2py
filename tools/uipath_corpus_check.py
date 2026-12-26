"""実 UiPath コーパスで変換器の頑健性を確かめる。

各 .xaml を単体で変換し、「compile できる」か「文書化された拒否
(ValueError / NotImplementedError)」で終わることを確かめる。想定外の例外と
生成コードの構文エラーがあれば一覧を出して終了コード 1。

    uv run python -m tools.uipath_corpus_check ~/flowir-corpus/uipath
"""
from __future__ import annotations

import collections
import sys
from pathlib import Path

from dump_daemon.uipath_codegen import generate_python
from dump_daemon.uipath_dsl import parse_workflow_file


def main(corpus: str) -> int:
    counts: collections.Counter[str] = collections.Counter()
    failures: list[str] = []
    for path in sorted(Path(corpus).rglob("*.xaml")):
        try:
            compile(generate_python(parse_workflow_file(path)), str(path), "exec")
            counts["ok"] += 1
        except SyntaxError as e:
            counts["syntax_error"] += 1
            failures.append(f"{path}: generated code line {e.lineno}: {e.msg}")
        except (ValueError, NotImplementedError) as e:
            counts[f"refused ({type(e).__name__})"] += 1
        except Exception as e:  # noqa: BLE001 — ここで拾うのが目的
            counts["crash"] += 1
            failures.append(f"{path}: {type(e).__name__}: {e}")
    print(dict(counts))
    print("\n".join(failures))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
