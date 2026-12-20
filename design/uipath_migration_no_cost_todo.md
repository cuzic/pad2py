# UiPath→Python 移行: 追加のソフトウェア費用をかけずにできること（TODO）

2026-12-20 作成。数字は `tools.uipath_todo_rank` を 0d00d34 の生成器で測り直した値
（単位 1000、変換し終えた 127・拒否 109・TODO 764。「含む / だけ」は単位の数、† は「だけ」が上限）。
使うのは変換器・Python と無料のライブラリ・Windows に既にある機能だけ。

## 1. 変換し終える単位を増やす（効果が大きい順）

- [ ] Invoke Workflow File の `\` 区切りのパスを解決する（含む 214・だけ 65†）。
      呼ぶ側から見るかプロジェクトの直下から見るか、大文字小文字の扱いは未確認（→ VM の 1）。
- [ ] Out/InOutArgument の書き戻し（含む 229・だけ 29）。意味（呼び出しが終わったら呼ぶ側の変数に
      書き戻す）は WF の仕様で分かっており、主に生成コードの設計の問題（戻り値で返すなど）。
      呼び出し先が例外で終わったときに書き戻すかは未確認（→ VM の 3）。
- [ ] Log Message の Level（含む 108・だけ 18）。確かめたのは Info・Error だけ。コーパスの Level は
      Info 636・Trace 149・Error 129・Warn 104・Fatal 97 か所（→ VM の 2）。
- [ ] type_keys が改行・空白を落とす既存の問題 (b) を直す。
- [ ] 上記の後に指標を測り直し、次の上位を選ぶ（`tools.uipath_todo_rank`）。

## 2. TODO が残る単位を「人が仕上げる下書き」として使える形にする

- [ ] `# TODO:` の行が、何が足りないかを人が読んで分かる文になっているか見直す。

## 3. Orchestrator の機能を無料のものに置き換える（未実装。まず要否を決める）

| Orchestrator | 置き換え先 |
|---|---|
| スケジュール | Windows のタスク スケジューラ |
| 資格情報（Get Credential など） | Windows の資格情報マネージャー（`keyring`） |
| ログ | `logging` でファイルへ |
| キュー | ファイルか SQLite |

コーパスでの使用（ファイル / プロジェクト）: Get Robot Asset 32 / 17、Get Robot Credential 26 / 12、
Add Queue Item 11 / 6、Get Queue Item 11 / 7、Set Transaction Status 11 / 6。生成器ではどれも
unknown activity（Get Robot Asset は含む 29・だけ 1）。どれも単独では変換し終える単位をほとんど増やさない。

- [ ] 置き換えるか決める（ユーザーの判断）。置き換え先の挙動は設計で決めるもので、実機の測定は要らない。
      Orchestrator の実物で測るなら Orchestrator への接続が要る（無料で使えるかは未確認）。

## 4. Windows なしで挙動を確かめる

- [ ] Web の活動は、ロボットの出力と生成コードを Linux の headless Chromium で比べる
      仕組み（tests/test_uipath_probe_runs.py）を引き続き使う。
- [ ] 実業務で切り替えるときは、UiPath と Python を同じ入力で並行して動かし、結果を比べる
      （手順書だけ。道具はまだ作らない）。

## Windows VM で測ると進むもの（効果の大きい順）

1. Invoke Workflow File の WorkflowFileName の解決規則: `\` と `/`、呼ぶ側のフォルダとプロジェクトの
   直下のどちらが基準か、大文字小文字の違い、`..` を含むパス（含む 214）。
2. Log Message の Trace・Warn・Fatal が、ロボットのログにどの Level で出るか（含む 108・だけ 18）。
3. Invoke Workflow File の Out/InOutArgument: 呼び出し先が例外で終わったとき、書き戻すか（含む 229 の一部）。
4. 小さいもの: Type Into の EmptyField（含む 8・だけ 5）、Check App State の Exists（5 / 3）、
   Web ページ以外の Extract Structured Data（12 / 6）、Target の無い Send Hotkey（25 / 2）。
5. 前のループから残っているもの（効果は小さい）: WaitVisible の境界、ContinueOnError の要素が無い場合
   以外の失敗、Append Line の既定の文字コード（Legacy 時代のプロジェクトは測っていない）。

測っても進まないもの: State Machine のルート（拒否 45。v1 の範囲外という設計の判断）、
DataTable の `.Rows` など（実装の問題）。

## 5. ライセンスを段階的に減らす（運用側の判断）

- 変換し終えた単位から移し、TODO が残る単位は人が仕上げてから移す。

## 注意

- Excel・Outlook を Windows の自動化で操作するコードは Office が要る（既に持っていれば追加費用なし）。
  データの読み書きだけなら無料のライブラリで済む。
- GCP の VM は動かしている間だけ費用がかかる（ソフトウェアではなくインフラの費用）。起動・停止はユーザーが決める。
- UiPath Community 版を測定に使う条件（企業の規模など）は未確認。
- 「変換し終えた 127」は TODO が無いことを数えた値で、実環境で動かしてはいない。
