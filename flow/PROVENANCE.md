# Provenance

## truestep.flow の出どころ

- 取り込み元:非公開の実行役のリポジトリ(旧名 dotrec)のコミット `f929b11` の `flowir/`(git で管理しているファイルだけ)
- 取り込み日:2026-12-26。履歴なしでコピーした。
- 置き場所:
  - `flowir/{spec,adapters,catalogs,conformance,servers,tests}` と README → `flow/`
  - `flowir/src/flowir/{convert_common,journal_cli,pad2flowir,pad_ui,source_catalog,uipath2flowir,expect}` → `src/truestep/flow/`
  - `flowir/src/flowir/{runner,ui_server}` → `packages/truestep-pywinauto/src/truestep_pywinauto/`
  - `flowir/src/flowir/{converters,hostlib}` は pad2py 側のコピーなので取り込んでいない(下の「構文解析のズレ」)
- 機械的な変更:import を `flowir.X` → `truestep.flow.X`(runner・ui_server は `truestep_pywinauto.X`)、
  `flowir.converters.*` → `truestep.pad.*` / `truestep.uipath.*`、`hostlib.pad_action_lib` → `truestep_actions` に書き換えた。
  `spec/` を探すパスを新しい配置に合わせた。名前は truestep 側に改めた(非公開のうちに互換なしで):
  形式の版のキー `"flowir": "0.1"` → `"truestepFlow": "0.1"`、`flowirX` のキー → `flowX`、`x-flowir-type` → `x-flow-type`、
  capability 名 `flowir.*` → `flow.*`、`pad2flowir`・`uipath2flowir` → `pad2flow`・`uipath2flow`、`flowir-…` → `truestep-…`、
  F# の `Flowir.*` → `Truestep.Flow.*`。golden・カタログ・ベクトルは生成スクリプトで作り直した。
  旧 `scripts/flowir-boundary-check.sh` の検査は `tests/test_package_boundaries.py` が引き継いでいる。
- 取り込まなかったもの:`tests/test_trial_lib_direct.py` と `tests/test_binding_adapters.py` の bind テスト3件
  (非公開の実行役のリポジトリの `scripts/flowir-vm/` を動かすので、この範囲の外)、`uv.lock`、`pyproject.toml`
  (必要な依存は `packages/truestep-pywinauto/pyproject.toml` に移した)。
- テストの置き換え:コピー元と重なるテスト(`test_pad_dsl_parser`・`test_pad_expr_parser`・`test_pad_action_lib_*`・
  `test_rpa_ir_values`・`test_uipath_*`)は持ってこなかった。flowir 側だけで増えたテスト(FI32)は
  `tests/test_pad_dsl_parser.py` に足した。

### 構文解析のズレの解消

flowir 側の `converters/` は pad2py `fae21e2` のコピー。そこから flowir 側だけで入った変更
(FI9 の round 2〜5 と FI32:`%%` のエスケープ、秘密情報の伏せ字、ループ回数の上限、PadText、PAD の構文解析の頑健化、
UiPath の診断)を、pad2py 側(いまの `truestep.pad.dsl`・`truestep.uipath.dsl`・`truestep_actions.ui_image_actions`)に
3者マージで入れた。衝突は次のとおり直した。

- `pad/dsl/tokens.py`・`pad/dsl/__init__.py`:pad2py 側の1本の正規表現(`pad/clipboard_syntax.py`)に、
  `$` なしの `'''...'''`(Display.ShowCustomDialog の CardTemplateJson)の分岐を足した。`$'''` を先に試し、閉じが無い開きは当てはめない。
- `uipath/dsl/xaml_tree.py`:変数を宣言しているラップ用 Sequence を読み捨てる不具合は、両側で別々に直していた。pad2py 側(`_parse_sequence`、知見354)を採った。

## コピー元の元の出どころ(flowir/PROVENANCE.md より)

Source: cuzic/pad2py, commit `fae21e2` (committed state, not the working tree). Copied without history.

Copied paths (pad2py -> flowir):

- `<pad2py main package>/{pad_dsl,control_repository,pad_expr,uipath_dsl,uipath_expr,uipath_selector,rpa_ir}`
  -> `src/flowir/converters/`
- `<pad2py main package>/pad_action_lib` -> `src/flowir/hostlib/pad_action_lib`
- `tests/test_{pad_dsl_parser,pad_expr_parser,rpa_ir_values,uipath_dsl,uipath_expr,uipath_selector}.py`,
  `tests/test_pad_action_lib_*.py` -> `tests/`
- `tests/fixtures/*` (only the files these tests read) -> `tests/fixtures/`
- `design/evidence/uipath_xaml_probe/` -> `tests/fixtures/uipath_xaml_probe/`

Mechanical changes only: imports of the pad2py main package renamed to `flowir.converters.<pkg>` /
`flowir.hostlib.pad_action_lib`; `test_uipath_dsl.py` fixture directory path; references to
pad2py files outside the copy rewritten as plain text `cuzic/pad2py: <path>@fae21e2`.
Not copied: `pad_codegen`, `uipath_codegen` (split in a later task).

pad2py had no LICENSE file at this commit; the license of flowir was not decided then. In truestep the whole repository is MIT (see `/LICENSE`).
