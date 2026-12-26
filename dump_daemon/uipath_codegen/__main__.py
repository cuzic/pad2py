"""UiPath のプロジェクトを Python にする。

    python -m dump_daemon.uipath_codegen PROJECT_DIR                      # 1 ファイル(標準出力)
    python -m dump_daemon.uipath_codegen PROJECT_DIR --layout package -o OUT_DIR [--package NAME] [--runtime vendor|package]
"""

import argparse

from . import generate_project_from_json
from .package import write_project_package

parser = argparse.ArgumentParser(prog="python -m dump_daemon.uipath_codegen")
parser.add_argument("project_dir")
parser.add_argument("--layout", choices=["file", "package"], default="file")
parser.add_argument("-o", "--out", help="package では出力先のフォルダ(必須)、file では出力先のファイル")
parser.add_argument("--package", help="ワークフローを入れるパッケージの名前(package のとき)")
parser.add_argument(
    "--runtime",
    choices=["vendor", "package"],
    default="vendor",
    help="package のとき: vendor は部品 pad2py_runtime を同梱する、package は同梱せず uv add で入れる",
)
args = parser.parse_args()
if args.layout == "package":
    if not args.out:
        parser.error("--layout package needs -o OUT_DIR")
    for path in write_project_package(args.project_dir, args.out, args.package, args.runtime):
        print(path)
elif args.out:
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(generate_project_from_json(args.project_dir))
else:
    print(generate_project_from_json(args.project_dir), end="")
