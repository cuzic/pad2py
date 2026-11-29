# Gauntlet 比較の引き継ぎ（2026-11-24 更新）

WinForms Gauntlet への入力と保存を PAD 原本、pad2py 生成 Python、dotrec の UIA 単独経路で比較する。初回は通常時と起動約2秒後に保存ボタンが現れる `late-button` を試した。保存成功の期待値は `Yamada` 1件、誤操作0件。現在は期限切れ、再生成、候補の曖昧さも検証している。[手順と実行結果](README.md)

- 対話試行は Windows VM のセッション1で `dotrec/scripts/run1.sh` の共有ロックを使用した。再実行時も `pad2py/design/pad_todo.md` 末尾と `dotrec/AGENTS.md` の協調ルールに従う。
- 比較用の原本は [flow-from-designer.txt](flow-from-designer.txt)。手書きの [flow.txt](flow.txt) は変換用フィクスチャとして保持。dotrec の IR は `tests/golden/real/gauntlet-plain.ir.json` の一時コピーで S20 の入力と事後条件を両方 `Yamada` に替えた。
- 初回の dotrec 遅延試行では、S21 の最初の探索が `no matching alternative` で終了し、その後に保存ボタンが現れた。共有 CLI に対する再探索の修正候補と検証結果は下記を参照。[実機検証と取り込み状況](#実機検証と取り込み状況)
- 初回の6試行のうち5試行が期待値を満たし、すべて誤操作0件だった。PAD 原本の追試では Gauntlet の遅延を11.5秒に延ばし、入力がボタン出現に先行した上で保存1件、誤操作0件を確認した。
- 24秒遅延の PAD 原本は待機アクションの実行時エラーで停止し、その後ボタンが表示されても保存・誤操作は0件だった。生成 Python と dotrec 試作でも期限後のボタン表示と保存・誤操作0件まで実機で確認した。[期限切れの比較状況](README.md#期限切れの比較状況)
- Windows のカウントファイルと dotrec のトレースは `C:\dotrec\pad2py-gauntlet` に保管した。初回比較には当時の実装を使用した。

- `IfWindowContains` の `InstantCheck` 比較は PAD と生成 Python で各6試行。条件前から存在する場合と条件後に出現する場合の分岐が一致した。追試ではマーカー間に出現した保存ボタンを PAD と生成 Python の両設定で検出した。[時刻と分岐結果](README.md#0秒の要素待機とフォーカス状態待ち)
- `IfWindow.IsOpen` は条件前のマーカーから6.5秒後にウィンドウを起動した PAD 実機試行で、`False` が「あり」、`True` が「なし」と2組とも分岐した。UI 要素指定の `IsOpen` と `IsNotOpen` の明示的な `False` は、PAD のローカル実装で確認した6秒の期限と100 ms間隔で再探索するよう更新した。[比較結果](README.md#0秒の要素待機とフォーカス状態待ち)

## 共通形式でのオフライン再採点

`python experiments/gauntlet/replay_baseline.py` は、PAD・生成 Python・dotrec の収録済み試行を `score.py` で再採点し、保存値、誤操作数、証跡ハッシュを版付き JSON に出力する。対象は [ベースライン定義](baseline.json) に列挙した13試行。`--scenario deadline` のように条件を選択できる。出力の `evaluation: archived_replay` は収録済み証跡の評価を表し、Windows で新しく実行した結果と区別する。送信結果を観測できる場合は3分類で集計し、観測できない場合は `null` とする。

## 新規試行を共通形式に変換する

Windows で各ランナーを実行し、収録したカウントファイルまたは実行レポートを [trial_evidence.py](trial_evidence.py) に渡す。出力の `evaluation` は `new_execution`。どの経路もアーカイブ再採点と同じ採点を使う。以下は期限切れの例。PAD の内部送信数は観測不可として扱う。

```powershell
python trial_evidence.py pad deadline pad-count.tsv --expect-no-save
python trial_evidence.py pad2py deadline generated.tsv --expect-no-save --dispatch-report dispatch.json --artifact converted.py
python trial_evidence.py dotrec deadline report.json --timeout-ms 5000 --ir gauntlet-yamada.ir.json
```

PAD のカウントは [check_designer_deadline.py](check_designer_deadline.py) の出力ディレクトリにある。生成 Python では [check_generated_deadline.py](check_generated_deadline.py) に `--installed-wheel --dispatch-report dispatch.json` を追加する。`--designer-source flow-from-designer.txt` も渡すと、試験用フラグで厳密変換したコードと照合してから実行する。dotrec の `report.json` は [run_dotrec.py](run_dotrec.py) が生成する。カウント、トレース、コンソールログはレポートと同じ試行ディレクトリに置く。

Windows の隔離環境で同じ Gauntlet バイナリを使い、PAD は24秒、生成 Python は11秒、dotrec は9秒遅延の期限切れを新規実行した。全経路でボタンの後出現を確認し、保存・誤操作とも0件だった。Windows で出力した共通 JSON と、持ち帰った証跡を Linux で同じ採点にかけた結果が3経路とも一致した。画面上の測定とエンジンの内部照会数は分けて扱う。[3経路の新規実行証跡](evidence/gauntlet-common-live-deadline-ACqXfu.zip)

## 保存操作の期限付き送信試作

`pad2py --strict --experimental-ui-dispatch experiments/gauntlet/flow-from-designer.txt -o converted.py` で、トップレベルで隣接する同じボタンへの存在待機と UIA `PressButton` を、構造化セレクターと一つの期限で実行する。期限は数値リテラルの試作に限定する。対象の異なる待機、テキスト待機、物理クリックは従来どおり独立して変換する。既定の変換も従来のまま。

実行時は各階層で一意性を確認し、待機で見た対象を送信前に再解決する。複数候補は該当階層と候補数を返して未送信で終了する。送信開始後の例外は結果不明として扱い、再送しない。同期 UIA が期限を超えて戻る場合があり、期限判定は次の照会や送信の開始を抑止する。`python -m pytest -q tests/test_ui_dispatch.py` で模擬時計および変換を検証できる。Windows の隔離試行では通常と3.5秒遅延が各1件保存し、11秒遅延は期限切れでその後ボタンが現れても保存0件、起動時の2候補は親パネルの段階で未送信だった。全試行で誤操作0件。追試では再生成後のボタンに1回、明示した親パネルの下のボタンに1回送信し、それぞれ保存1件だった。欠落親では未送信。UIA Invoke が実行された直後に試験コードで応答喪失を注入すると、結果不明を返し、送信と保存は各1件だった。 `replay_baseline.py --include-pilot` は既存13試行と試作8試行を共通形式で再採点する。dotrec の試行列と試作の操作結果の粒度は区別する。[追試の入力と証跡](evidence/pad2py-structured-dispatch-edge.zip) · [試作の Windows 証跡](evidence/pad2py-structured-dispatch-pilot-wdpQsH.zip)

## 実機検証と取り込み状況

dotrec の修正候補は、2種類の UIA 検索失敗から再探索して Windows で保存できた。修正は [dotrec-retry-candidate.patch](dotrec-retry-candidate.patch) にあり、dotrec 本体の HEAD `cfee4f7` と共有 CLI への取り込みは未実施。候補は隔離ディレクトリから実行した。

| Windows の試行 | S21 の結果 | UIA 試行 | 保存 | 誤操作 |
| --- | --- | ---: | ---: | ---: |
| 現行 CLI・`FirstOf`・4秒遅延 | [初回で候補なし](evidence/dotrec-baseline-late-button-10fad45e.json) | 1 | 0 | 0 |
| 修正候補・`FirstOf`・4秒遅延 | [候補なしの後に保存](evidence/dotrec-uia-path-7bfe40cf/firstof/report.json) | 3 | 1 | 0 |
| 修正候補・`AutomationId`・4秒遅延 | [候補なしの後に保存](evidence/dotrec-uia-path-7bfe40cf/autoid/report.json) | 8 | 1 | 0 |
| 修正候補・`FirstOf`・9秒遅延 | [5秒の期限に達して終了](evidence/dotrec-uia-path-7bfe40cf/deadline/report.json) | 16 | 0 | 0 |
| 修正候補・`AutomationId`・起動時に2候補 | [初回で曖昧さを検出](evidence/dotrec-uia-path-7bfe40cf/duplicate-first/report.json) | 1 | 0 | 0 |
| 修正候補・`AutomationId`・4秒後に2候補 | [再探索後に曖昧さを検出](evidence/dotrec-uia-path-7bfe40cf/duplicate-late/report.json) | 8 | 0 | 0 |

実行には [run_dotrec.py](run_dotrec.py)、カウントとトレースの照合には [score.py](score.py) を使用できる。[再実行と再採点の手順](README.md#dotrec-修正候補の実機試験)

上表の修正候補5試行は、pad2py のルートで次のコマンドを実行すると VM に接続せず再確認できる。保存結果に加え、CLI・DSL・IR のハッシュ、UIA 単独指定、対象 PID とログのハッシュを照合する。

```sh
python -m pytest -q tests/test_gauntlet_experiment.py -k packaged_uia_path_candidate
```

再実行に使う IR も同じディレクトリに保存した。保存ロケーターが [FirstOf の IR](evidence/dotrec-uia-path-7bfe40cf/gauntlet-yamada.ir.json) は4秒遅延と9秒遅延で使用した。[AutomationId の IR](evidence/dotrec-uia-path-7bfe40cf/gauntlet-duplicate.ir.json) は、候補1件の4秒遅延と候補2件の両試行で共通。上のコマンドは保存した IR のバイト列を試行レポートのハッシュと照合する。

ハッシュ記録を追加したランナーで4秒遅延を再試行し、CLI と DSL の DLL、IR の SHA-256 がローカルの配置元と一致した。[実行報告](evidence/dotrec-runner-provenance-5aa6daf4.report.json) · [カウント](evidence/dotrec-runner-provenance-5aa6daf4.tsv) · [UIA トレース](evidence/dotrec-runner-provenance-5aa6daf4.json)

コンソールログまで照合するランナーで4秒・9秒遅延を再試行した。4秒では `Yamada` の保存1件、9秒では期限切れ後にボタンが現れても保存0件で、どちらも誤操作0件だった。`python -m pytest -q tests/test_gauntlet_experiment.py -k windows_console_evidence` で、収録した実機証跡を再採点し、ログの変更が拒否されることも確認できる。[実機証跡 ZIP](evidence/dotrec-console-provenance-TcnJEn.zip)

1,250 msごとに保存ボタンを再生成する条件では、同じ Gauntlet バイナリを使った PAD 原本・生成 Python・dotrec の全3経路で保存1件、値 `Yamada`、誤操作0件だった。dotrec の試行は初回送信で保存し、`--require-dotrec-save-correlation` で保存時刻を再照合できる。 `python -m pytest -q tests/test_gauntlet_experiment.py -k three_windows_recreate_paths` で3経路の Gauntlet バイナリのハッシュ、ボタンの世代、保存結果を照合できる。[3経路の実行記録](README.md#dotrec-修正候補の実機試験)

同じ Gauntlet バイナリで保存ボタンを最初から2つ置くと、PAD 原本は正規ボタンで保存1件、生成 Python は存在待機で曖昧さを検出して保存0件、dotrec の AutomationId 単独の IR は初回探索で候補2件を検出して未送信だった。全試行で誤操作0件。
`python -m pytest -q tests/test_gauntlet_experiment.py -k three_windows_duplicate_paths` で実機証跡を再確認できる。[実機比較](README.md#dotrec-修正候補の実機試験)

別々の識別子を付けた親パネルで、正規パネルの `Id` または `Name` を明示した試行はどちらも保存1件、誤操作0件だった。 `python -m pytest -q tests/test_gauntlet_experiment.py -k explicit_save_parent` で、実行した Python と現在の変換結果の一致および保存結果を確認できる。[試行入力と実機証跡](evidence/pad2py-duplicate-explicit-parent-kGyuxW.zip)

同じ隔離 Gauntlet で dotrec を比較すると、ボタンの ID 単独では候補2件で未送信、親パネルの ID を含む UIA パスでは正規ボタンで保存1件、存在しない親 ID では5秒の期限まで未送信だった。 `python -m pytest -q tests/test_gauntlet_experiment.py -k dotrec_explicit_save_parent` で、S21 のセレクターだけが異なる IR と実機証跡を再照合できる。[dotrec の比較記録](evidence/dotrec-duplicate-explicit-parent-rlKzAW.zip)

待機期限の修正を含む wheel の Windows 試行では、通常と3.5秒遅延で保存1件ずつ、11秒遅延では5秒で期限切れとなり、その後ボタンが表示されても保存0件だった。全試行で誤操作0件。 `python -m pytest -q tests/test_gauntlet_experiment.py -k installed_windows_wheel_trials` で現在の厳密変換結果と実機生成物の一致を確かめ、3試行を再採点できる。[wheel の実機証跡](evidence/pad2py-current-wheel-2am1y7.zip)

テキスト待機の4秒指定、0秒指定、期限省略は `python -m pytest -q tests/test_gauntlet_experiment.py -k replays_windows_text_wait` で PAD と生成 Python の実機証跡を照合できる。[実機試験と計測範囲](README.md#0秒の要素待機とフォーカス状態待ち)

## dotrec 取り込み時の確認事項

基準は dotrec の `cfee4f7`。各パッチは表の順に適用する。Windows の試行は隔離ビルドを使った。採用する段階は上流のタスク仕様で決める。

| 段階 | 変更する挙動 | 確認した結果 |
| --- | --- | --- |
| [UIA 再探索](dotrec-retry-candidate.patch) | UIA の候補なし2理由を完全一致で再探索対象に加える。 | 遅延後の一意な候補で保存1回。曖昧な候補では送信なし。[Windows レポート](evidence/dotrec-uia-path-7bfe40cf/firstof/report.json) |
| [UIA 再探索の期限](dotrec-dispatch-budget-prototype.patch) | 対象の UIA 検索失敗を受けた後の再探索に残り時間を渡す。ComboBox は項目選択を送信開始として扱う。 | 期限後に保存ボタンが表示されても保存0回。選択前の期限切れは未送信、選択後は送信結果不明。[保存のレポート](evidence/dotrec-dispatch-budget-759d58ae/deadline-verified-b23cd1/report.json) · [ComboBox のログ](evidence/dotrec-combo-integrated-4be7ac.txt) |
| [全再探索への期限適用](dotrec-all-retry-budget-experiment.patch) | Agent の `not found` など、既存の理由による再探索にも残り時間を渡す。 | Agent の応答を模擬し、実 UIA による ComboBox の期限後の選択を防いだ。[時刻照合ログ](evidence/dotrec-combo-mixed-timing-106bed.txt) |
| [Agent の送信前チェック](dotrec-agent-dispatch-guard-experiment.patch) | 対象照会の前と操作要求を通信層へ渡す前に期限を確認する。 | 模擬サーバーとの通信で、照会中に期限が切れるとクリック要求0回。[比較プローブ](dotrec-agent-dispatch-guard-probe.fsx) |
| [Agent 通信の期限](dotrec-agent-pipe-budget-experiment.patch) | 残り時間の範囲で接続と応答を待ち、書き込み開始前の期限切れと開始後の結果不明を区別する。 | Windows の実 CLI と模擬サーバーで、要求受領後の応答なしは送信結果不明。RunGraph は同じ操作を再送しなかった。[Windows ログ](evidence/dotrec-agent-pipe-unified-bc06e4.txt) |

期限の適用対象は再探索。初回の操作、回復、事後条件の観測、事後確認後の再送には既存の時間管理が適用される。Agent のサーバー側で操作を取り消す処理は試作に含まれない。実際の Agent で応答を遅延させる試験では、CLI が送信結果不明を返す前に保存が完了した。

dotrec の main は引き続き `cfee4f7`。現在の HEAD を新たに展開した隔離コピーで、5パッチを順に `git apply --check` で照合して適用し、`scripts/check.sh` が `ALL OK` になることを再確認した。作業中の `0100-journal-runtime` には `RunGraph.fs` の同じ再探索分岐に変更があり、追跡ファイルの差分を隔離コピーに再現すると、第1パッチの `git apply --check` がその分岐で失敗した。0100 の分岐でも再探索の条件は従来の接頭辞リストのまま。0100 の後に取り込む場合は、`attempt.Path = UiaPattern` と2種類の候補なし理由の完全一致を既存の条件に加え、`elapsed ()` と `sleep` による時計・待機の記録を維持する。下の移植差分は 0100 の既存の期限スコープで UIA の再探索を時間制限し、厳密再生を試す。Agent 通信の期限は別途検証が必要。適用後は候補なしからの再探索、曖昧候補での停止、送信結果不明時の再送なしに加え、ジャーナルの記録・再生を確認する。

## dotrec N5 の調査結果

[0100 用の移植差分](dotrec-n5-journal-runtime-experiment.patch) は、`0100-journal-runtime` の作業ツリーを複製して作成した。0100 の時計・待機を使い、UIA の候補なし2理由を既存の再探索条件に追加する。再探索の経路選択中は `JournalContext.withDeadline` で残り時間を渡し、UIA の既存アダプターが操作の待機時間を制限する。初回の送信はこのスコープの外にある。各理由について、候補が見つかる、曖昧な候補で停止する、送信結果不明で停止する、候補なしのまま期限に達する、再探索中に送信前タイムアウトする、の5ケースを仮想時計と模擬 UIA で検証した。初回は期限指定なし、再探索は残り100 ms、両期限切れケースは開始から200 ms。10ケースすべてで厳密再生が元の結果と一致し、記録を最後まで消費した。 隔離コピーの `scripts/check.sh` は `ALL OK`。Agent の接続・応答待ちへの期限適用は、下の追加差分で行う。この差分の適用対象は 0100 のスナップショットで、上の5パッチは `cfee4f7` 用。

0100 の隔離コピーで `git apply --check <パッチの絶対パス>`、`git apply <パッチの絶対パス>`、`scripts/check.sh` の順で実行できる。元の2ファイルの SHA-256 は以下のとおり。

```text
3bd3c537ab70628113b516c2796a4d075aee1f3ffca1d9b6c3004e5298b5917f  dsl/RunGraph.fs
79d1b5a74666b2ffe8269970344d6aea090d5da06726d868a0ccc6d42a9be6a8  dsl/Journal.fs
```

[0100 用の Agent 通信差分](dotrec-n5-journal-agent-pipe-experiment.patch) はその移植差分に重ねる。再探索では `DotRec.Pipe.send` の接続と応答待ちを残り時間で制限し、書き込み開始前のタイムアウトを未送信、開始後を送信結果不明として返す。対象照会から戻った時点で期限に達していれば操作要求を送らない。Linux では実 CLI と模擬 Agent を使い、初回の候補なしに続く2回目のクリック要求を受領して応答を保留した。CLI は保存ステップの開始から1,013 msで `OutcomeUnknown` を返し、再送はなかった。 追加差分込みの `scripts/check.sh` は `ALL OK`。同じ試行をジャーナル付きで実行した追試では、保存ステップは1,015 ms。模擬 Agent を停止してから `replay --strict --verify` を実行し、ライブ試行のトレース全体と一致し、未消費の送信記録も0件だった。Windows のヘッドレスセッションでも実 CLI と模擬 Agent で試し、保存ステップは1,024 ms、クリック要求は2回。厳密再生のトレースは一致し、未消費の送信記録は0件だった。CLI、DSL、プローブ、F# 依存 DLL のハッシュは配置元と一致した。実際の Agent と画面操作を組み合わせた結果は下記。[Linux 実行ログ](evidence/dotrec-n5-journal-agent-pipe-linux.txt) · [Windows 実行ログ](evidence/dotrec-n5-journal-agent-pipe-windows.txt)

```bash
build="$candidate/cli/bin/Release/net8.0-windows"
dotnet fsi --define:JOURNAL_RUNTIME --reference:"$build/FSharp.SystemTextJson.dll" \
  --reference:"$build/dotrec-dsl.dll" \
  "$gauntlet/dotrec-agent-pipe-cli-probe.fsx" "$build/dotrec.dll"
```

Windows 用には `dotnet build "$gauntlet/agent-pipe-budget-probe" -c Release -p:DotrecRoot="$candidate" -p:DefineConstants=JOURNAL_RUNTIME` でプロジェクト版をビルドする。同じビルドの CLI 一式をプローブの出力先に置き、`dotnet AgentPipeBudgetProbe.dll --cli-entry dotrec.dll` を実行する。


Windows の対話セッションで 0100 の CLI と実 Agent を組み合わせた。`check_agent_gauntlet.py --verify-journal` でジャーナルを記録し、試行後に厳密再生とトレースを照合する。期限切れ試行は4,006 msで36回とも未送信、保存0件。応答遅延試行は4,032 msで `MaybeSent "timeout"`、保存1件。いずれも誤操作0件だった。対話セッションの厳密再生では期限切れ試行が `UnrecordedRead(agent, Modal)` で停止した。応答遅延の再生は終了コード0だったがトレース照合に失敗した。同じ記録を Windows のヘッドレスセッションで再生すると両方が終了コード0となり、JSON のアクション名は `click 保存` から `click ??` に変わった。Linux では両記録の厳密再生がトレースと一致し、期限切れの記録は同じ入力で16回とも終了コード0だった。[UTF-8 出力差分](dotrec-n5-journal-replay-utf8.patch) はリダイレクトされた `replay` の標準出力を UTF-8 にする。Windows のヘッドレス試験で両記録をそれぞれ5回ずつ再生し、修正前は10回とも `click ??`、修正後は10回とも `click 保存` が維持され、トレース全体が一致した。[Windows 文字コード比較](evidence/dotrec-n5-replay-utf8-windows.json)[実行ログ](evidence/dotrec-n5-real-agent-journal-706cd/run.txt) · [期限切れの記録](evidence/dotrec-n5-real-agent-journal-706cd/deadline/failed-replay.journal.jsonl) · [応答遅延の記録](evidence/dotrec-n5-real-agent-journal-706cd/reply-timeout/failed-replay.journal.jsonl)


UTF-8 差分だけで対話セッションを再試行すると、応答遅延は保存1件で直接の厳密再生も一致した。期限切れでは `UnrecordedRead(agent, Modal)` が再発した。Linux の全検証でも同じ観測経路の時計順序がずれ、`readWithin` のワーカーが `ClockMismatch` で停止した。親の待機時間の読み取りをタスク起動前に移す[観測順序の試作差分](dotrec-n5-journal-observation-order-experiment.patch)を追加。差分込みで `journal-selftest` は12回連続で通過した。 Linux の `scripts/check.sh` は `ALL OK`。両差分を含む CLI を Windows の対話セッションで実 Agent と再試行した。期限切れは4,005 msで34回とも未送信、ボタンの出現から1秒観測しても保存0件。応答遅延は4,017 msで `OutcomeUnknown`、保存1件で再送なし。誤操作は両試行とも0件。ジャーナルの厳密再生は両方とも2ステートのトレース全体と一致し、未消費の送信記録は0件だった。[実行ログ](evidence/dotrec-n5-real-agent-journal-ordered-b4af3/run.txt)


[観測待機打ち切りプローブ](dotrec-journal-late-observation-probe.fsx) で、観測順序の差分を適用しても残る厳密再生の問題を Linux で再現した。模擬バックエンドがモーダル照会に入った後、ランナーの戻りを待って応答を解放する。ライブ実行は `NotDispatched`。打ち切り直後のスナップショットには進行中のモーダル照会がなく、厳密再生は `UnrecordedRead`。遅延応答を含むスナップショットは `ClockMismatch` になった。[打ち切り記録の試作差分](dotrec-n5-journal-abandoned-observation-experiment.patch) を観測順序の差分に重ねた。待機内に終えた観測は記録し、打ち切った観測は途中の時計・読み取りを破棄して `ObservationAbandoned` を1件残す。厳密再生はこの位置で待機打ち切りを再現する。模擬バックエンドを解放する前後の両スナップショットで、ライブの結果と厳密再生が一致した。遅延応答を解放しても記録は変わらなかった。 隔離コピーの `scripts/check.sh` は `ALL OK`。[修正後の Linux 実行ログ](evidence/dotrec-n5-journal-abandoned-observation-linux.txt) 新しいイベントの JSON Lines 往復テストを追加した。旧 CLI の `journal-stats` は同じヘッダーとステート開始記録を読めたが、`ObservationAbandoned` を足すと未知の種別として終了コード2を返した。新 CLI は同じファイルを読めた。模擬バックエンドの記録は Strict で一致する一方、Regression は `UnrecordedRead(delayed, Modal)` で停止した。[互換性の検証ログ](evidence/dotrec-n5-journal-abandoned-compat-linux.txt)[Linux 実行ログ](evidence/dotrec-n5-journal-late-observation-linux.txt)

```bash
build="$candidate/cli/bin/Release/net8.0-windows"
dotnet fsi --reference:"$build/FSharp.SystemTextJson.dll" \
  --reference:"$build/dotrec-dsl.dll" "$gauntlet/dotrec-journal-late-observation-probe.fsx"
```

試作適用後のプローブには `dotnet fsi --define:ABANDONED_OBSERVATION` を指定する。

`--define:OBSERVATION_TIMELINE` も指定すると、保留したモーダル応答を解放する前後に別の読み取りを記録し、再生時刻を比較する。最初の試作では、破棄した応答に費やした1,003 msが次の読み取りの再生時刻に加算された。再生用の経過時間も観測単位で一時保存し、待機内に完了した観測の分だけ反映するようにした。修正後は遅延応答による再生時刻のずれが0 msで、厳密再生も一致した。[再生時刻の検証ログ](evidence/dotrec-n5-journal-abandoned-timeline-linux.txt)



再生時刻の修正を含むビルドを Windows の対話セッションで実 Agent と組み合わせた。期限切れは4,003 msで35回すべて未送信、保存0件。応答遅延は3,650 msで保存1件、再送なし。誤操作はともに0件。厳密再生は両試行でトレース全体が一致し、未消費の送信記録は0件だった。別途ヘッドレスセッションの模擬バックエンドで観測を打ち切り、遅延応答を解放しても再生時刻のずれは0 ms、厳密再生は一致、Regression は `UnrecordedRead` と確認した。[実 Agent のログ](evidence/dotrec-n5-real-agent-journal-timeline-97a42/run.txt) · [打ち切りプローブのログ](evidence/dotrec-n5-journal-abandoned-timeline-windows.txt)

0100 の作業ツリーから、標準33差分を適用した検証用コピーを作成できる。スクリプトは Git の追跡ファイルと無視指定のない未追跡ファイルを複製する。パッチと変更対象9ファイルの適用前後を SHA-256 で照合し、パッチごとに適用可能か確認する。検証で使った元の 0100 作業ツリーと、新規のコピー先を指定する。差分順とハッシュは [マニフェスト](dotrec-n5-stack.json) を参照。

```bash
gauntlet=/path/to/pad2py/experiments/gauntlet
source=/path/to/dotrec-wt/0100-journal-runtime
candidate="$(mktemp -d)/dotrec"
python3 "$gauntlet/prepare_dotrec_n5_stack.py" "$source" "$candidate"
bash "$candidate/scripts/check.sh"
```

新しい隔離コピーで33差分の適用とファイル照合に成功し、Linux の全体検証は `ALL OK` だった。通常のビルドでは、DLL に作業ディレクトリごとの PDB パスが埋め込まれる。別ディレクトリ同士で生成物を照合する場合は、Linux の同じ .NET SDK 10.0.115 と依存関係を使い、準備直後のコピーで次のようにビルドする。

```bash
dotnet build "$candidate/cli" -c Release \
  -p:PathMap="$candidate=/dotrec" -p:ProduceReferenceAssembly=false
```

パス正規化だけでは F# の参照アセンブリと C# の CLI に差が残った。参照アセンブリの生成も無効にすると、独立した2回のビルドで CLI 出力32ファイルすべてがバイト単位で一致した。同じ生成物を Windows に配置し、標準ビルドで採取済みの保護記録52本を再生した。Strict・Regression は各52/52件で採取時の判定と試行列に一致し、未消費送信0件。Linux では値ありの既存52本を Regression で再生し、全件通過した。[ビルドと再生の SHA-256](evidence/dotrec-n5-reproducible-cli.json)


保存済みの実 Agent 記録を Linux で Regression 再生した。応答遅延は `Confirmed` → `OutcomeUnknown`、未消費の送信記録0件。期限切れの記録は、仮想時間で再探索がもう1回必要になり、未記録の保存クリックを `UnrecordedDispatch` として拒否した。[期待する差の照合パッチ](dotrec-n5-journal-expected-divergence-experiment.patch) を隔離コピーの検証スクリプトに適用すると、終了コード1と差の JSON 全体が一致する場合だけ、そのケースを合格とする。期待するバックエンド名を変えた負の試験は終了コード1だった。打ち切りを含む Regression の実装はこの試作の対象外。[試行 manifest](evidence/dotrec-n5-journal-regression-cases.json) · [検証ログ](evidence/dotrec-n5-journal-regression-linux.txt)

```bash
python3 "$candidate/scripts/journal_replay_check.py" \
  "$gauntlet/evidence/dotrec-n5-journal-regression-cases.json" \
  dotnet "$candidate/cli/bin/Release/net8.0-windows/dotrec.dll"
```


[打ち切りの Regression 再生差分](dotrec-n5-journal-regression-observation-experiment.patch) は、打ち切り記録の試作に重ねる。新しい `ObservationAbandonedAt` では、観測箇所、その箇所での呼び出し順、設定期限、待機時間、再生時刻を記録する。Regression は同じ送信エポック内で、再生時刻のオフセット、観測箇所、呼び出し順、設定期限が一致した場合に打ち切りを使う。仮想時計は再生時点の残り待機時間を進める。模擬バックエンドでは Strict と Regression ともにライブの結果と一致した。オフセットを1 msずらすと Regression は記録を流用せず `UnrecordedRead` で停止した。旧試作のイベントは引き続き Strict で利用できる。Linux と Windows のヘッドレスセッションで合成試験を3回ずつ実行し、両モードの一致と1 msずらした場合の拒否を確認した。Windows に配置したプローブと DLL のハッシュは配置元と一致した。[Windows 検証ログ](evidence/dotrec-n5-journal-regression-observation-windows.txt)遅延応答には下の診断記録差分を重ねる。[検証ログ](evidence/dotrec-n5-journal-regression-observation-linux.txt)

再現時は打ち切りプローブの定義に `--define:REGRESSION_OBSERVATION` を加える。

[遅延応答の診断記録差分](dotrec-n5-journal-late-diagnostics-experiment.patch) は、打ち切り後に完了した照会を `LateObservationResponse` として残し、対応する打ち切りの連番に結び付ける。保護ジャーナルでは他の応答と同じ規則を適用する。Strict と Regression はこの診断イベントを判断に使わない。プローブに `--define:LATE_OBSERVATION_DIAGNOSTICS` を追加し、遅延応答1件、再生時刻のずれ0 ms、再生結果の一致を確認した。ファイル保存時点までに記録された応答が対象で、保存完了後の応答の永続化は未実装。Windows のヘッドレスセッションでも3回実行し、診断応答1件、再生時刻のずれ0 ms、両再生の一致を確認した。Windows の `journal-selftest` で JSON Lines 往復と保護記録も通過した。[Linux 検証ログ](evidence/dotrec-n5-journal-late-diagnostics-linux.txt) · [Windows 検証ログ](evidence/dotrec-n5-journal-late-diagnostics-windows.txt)



[保存前の診断待機差分](dotrec-n5-journal-late-flush-experiment.patch) を遅延応答の診断記録差分に重ねた。実行結果が出た後、ジャーナルのスナップショットを取る直前に、まだ進行中の打ち切り済み観測を合計25 msまで待つ。プローブに `--define:LATE_OBSERVATION_FLUSH` を追加し、応答を保留した場合は待機がタイムアウトし、解放した場合は診断イベントが追加されてから待機が戻ることを確認した。保存後に届く応答は永続化されない。Windows のヘッドレスセッションでも3試行を実行し、保留時のタイムアウト、解放時の診断記録、両再生の一致を確認した。配置した DLL のハッシュはローカルのビルドと一致した。長時間ベンチは未実施。[Linux 検証ログ](evidence/dotrec-n5-journal-late-flush-linux.txt) · [Windows 検証ログ](evidence/dotrec-n5-journal-late-flush-windows.txt)


同一ビルドと実 Agent を用い、通常・期限切れの各モードでジャーナル有無を3組ずつ交互に実行した。計測区間は CLI の起動から終了までで、厳密再生とボタン出現の観測は含めない。期限切れは計16.485秒から16.531秒（+0.28%）。通常は計7.046秒から6.345秒（−9.95%）だが、記録なしの1試行が3.015秒、ほかの5試行は1.906〜2.141秒で、短い比較から性能改善は判断できない。全12試行で通常は保存1件、期限切れは保存0件、誤操作0件。記録付き6試行の厳密再生は全件一致した。対象はこの2モードのみで、長時間ベンチと全モードの性能条件は未検証。[測定データ](evidence/dotrec-n5-journal-perf-windows-91b4f.json)


実 Agent の保存済みジャーナル2件を種類別に計測した。時計の読み取りが全体の45〜48%を占めた。連続する時計読み取りの時刻の共通部分をまとめる[可逆圧縮プローブ](check_journal_clock_compaction.py)を作成し、展開すると全 JSON レコードが元と同じ順・値に戻ることを確認した。期限切れは69,003 → 45,377 B（34.2%減）、応答遅延は40,939 → 27,785 B（32.1%減）。操作あたりのサイズ中央値は22,688.5 Bと13,892.5 Bで、どちらも ADR 0005 の10 KB条件を上回った。元のサイズ・操作数・中央値は `journal-stats` と一致した。ネイティブ圧縮での再生は下記。[測定データ](evidence/dotrec-n5-journal-clock-compaction.json)


[ネイティブ時計圧縮の試作差分](dotrec-n5-journal-clock-batch-experiment.patch) は、保存前の診断待機差分に重ねる。UTC オフセットが同じ連続読み取りを先頭の時計記録と連番・時刻の差分 `ClockBatch` にまとめる。新リーダーは従来形式も読み、圧縮イベントを再生前に元の時計記録へ戻す。[再パックプローブ](dotrec-journal-clock-batch-probe.fsx) で実 Agent の2件を変換し、ヘッダーおよび全イベントの一致を確認した。期限切れは44,009 B、応答遅延は27,240 Bとなり、変換前後の Regression は終了コードと JSON 全体が一致した。操作あたりの中央値は22,004.5 Bと13,620 B。旧リーダーは `ClockBatch` を未知のイベントとして拒否する。Windows の対話セッションで実 Agent を使い、通常、ボタン遅延、期限切れ、応答遅延の4モードで圧縮ジャーナルを直接生成した。全モードで `ClockBatch` があり、厳密再生は2ステートのトレース全体と一致した。未消費の送信記録は0件。期限切れは保存0件、ほかは各1件、誤操作は全件0だった。[Windows 実行ログ](evidence/dotrec-n5-real-agent-clock-batch-2c987/run.txt)[Linux 検証ログ](evidence/dotrec-n5-journal-clock-batch-linux.txt)


同じ実 Agent ジャーナル2件をステート開始行で区切り、各操作を gzip で圧縮して Base64 の JSON Lines に入れる方式を計測した。ヘッダーは最初の操作に含め、展開すると元のファイルとバイト単位で一致した。Base64 と外側の JSON の容量を含めても最速設定の中央値は期限切れ4,913 B、応答遅延3,501 B。最大圧縮では3,871 Bと2,945 Bだった。この試作は容量の測定であり、dotrec の読み書きと再生、圧縮時間、全試行での10 KB条件は未検証。[測定データ](evidence/dotrec-n5-journal-gzip-operation-linux.json)

```bash
python3 "$gauntlet/check_journal_clock_compaction.py" --gzip-operations \
  "$gauntlet"/evidence/dotrec-n5-real-agent-journal-706cd/{deadline,reply-timeout}/failed-replay.journal.jsonl
```


[操作単位の gzip 差分](dotrec-n5-journal-gzip-operation-experiment.patch) はネイティブ時計圧縮に重ねる。ヘッダーを先頭の平文行に置き、各操作の物理行を最大4 MiBのブロックにまとめ、短くなる場合に `GzipOperation` を出力する。新リーダーは圧縮行を展開し、従来の物理行と同じ検証に通す。`journal-stats` は実際に保存された行のバイト数を集計する。実 Agent の2件を[再パックプローブ](dotrec-journal-clock-batch-probe.fsx) で再パックし、各402件・233件のイベントとヘッダーの一致を確認した。Regression の終了コードと結果 JSON は元の記録と一致。操作あたりの中央値は期限切れ3,863 B、応答遅延3,025.5 Bだった。切り詰めた gzip 行は拒否された。圧縮行の読み込みにはこの差分が必要。Windows の対話セッションで実 Agent を使用し、通常・ボタン遅延・期限切れ・応答遅延の4試行すべてで gzip 付きジャーナルを生成した。厳密再生は全トレースと一致し、未消費の送信は0件。操作あたりの中央値は順に1,892 B、3,029.5 B、3,694 B、3,000.5 Bだった。期限切れは保存0件、ほかは各1件、誤操作は全件0。[Windows 実行ログ](evidence/dotrec-n5-real-agent-gzip-118bd/run.txt)

Linux のメモリ上の書き出し計測では、時計圧縮だけのビルドと gzip 圧縮込みを比較した。各ケースはウォームアップ50回・計測501回。中央値の増分は期限切れ0.338 ms、応答遅延0.046 ms。ディスク書き出しと Windows での全体性能比較はこの計測に含まない。[計測プローブ](dotrec-journal-writer-timing-probe.fsx) · [計測ログ](evidence/dotrec-n5-journal-writer-timing-linux.txt)[Linux 検証ログ](evidence/dotrec-n5-journal-gzip-native-linux.txt)


gzip 版を実 Agent でジャーナルあり・なしの各2試行、計16試行で比較した。CLI の合計は33.828秒から35.404秒（+4.66%）。内訳は通常+12.29%、ボタン遅延+5.43%、期限切れは計測精度で差なし、応答遅延+6.07%。記録付き8試行はすべて厳密再生と一致し、操作あたりの中央値はどれも10 KB以下、誤操作は全件0だった。応答遅延の予備2組では CLI の戻り順の検証により記録付き試行が停止したため、集計に含めず、`--measure-reply-timing` で順序を測る独立した2組を実行した。そのうち記録付き1試行で CLI が遅延応答の終了から62 ms後に戻ったが、トレースは `MaybeSent`、保存1件、再送なしだった。全体の5%条件をこの少数試行から一般化できない。[測定データ](evidence/dotrec-n5-journal-gzip-perf-windows-1c69f.json)


[保存処理の段階計測差分](dotrec-n5-journal-timing-experiment.patch) は gzip 差分に重ねる。`DOTREC_JOURNAL_TIMING=1` で準備、実行、保存前の診断待機、物理ジャーナルの書き出し、ディスクへの同期、公開を計測する。Windows 実 Agent の4モードでは、実行区間外に248〜357 msかかり、そのうち212〜319 msが物理ジャーナル書き出しだった。ディスク同期は3.0〜4.2 ms、診断待機は0.35 ms未満。書き出し区間にはイベント取得・保護変換・JSON 化・gzip とストリームへの書き込みが含まれるため、前の温まったメモリ計測だけではこのコストを説明できない。全試行で厳密再生は一致し、誤操作0件だった。[Windows 段階別計測](evidence/dotrec-n5-journal-phase-timing-windows-fe2d8.json)


[書き出し内訳の計測差分](dotrec-n5-journal-write-timing-experiment.patch) は段階計測差分に重ねる。同じ環境変数で物理ジャーナル内の整形、JSON 化、gzip と Base64、ストリーム出力を測る。Windows の通常・期限切れでは JSON 化が順に212.6 msと171.0 ms、整形が26.4 msと27.4 ms、gzip と Base64 が5.4 msと5.7 ms。両試行とも厳密再生が一致した。Linux の保存済み記録の再パックでは JSON 化が約19 msと小さく、読み取り後に書き出した計測なので Windows の新規 CLI と直接比較できない。JSON 化の中で初回のメタデータ生成が占める時間は未計測。[Windows 内訳](evidence/dotrec-n5-journal-write-timing-windows-3e8f9.json) · [Linux 内訳](evidence/dotrec-n5-journal-write-timing-linux.txt)


[JSON 行別計測差分](dotrec-n5-journal-json-cold-timing-experiment.patch) は書き出し内訳の差分に重ねる。Windows の通常試行はヘッダー・最初の行が計40.7 ms、後続24行が計176.4 msで、最も遅い後続行は81.5 ms。期限切れは計59.7 ms、後続89行が計247.2 msで、最も遅い後続行は143.4 ms。後続の1行にも大きなコストが集中しており、先頭の行だけの事前初期化では効果を判断できない。この計測はシリアライズ呼び出し全体を測るため、型メタデータ生成の時間は直接測っていない。両試行で厳密再生は一致した。[Windows 行別計測](evidence/dotrec-n5-journal-json-cold-timing-windows-2dfac.json) · [Linux 行別計測](evidence/dotrec-n5-journal-json-cold-timing-linux.txt)


[JSON 種類別計測差分](dotrec-n5-journal-json-kind-timing-experiment.patch) は行別計測に重ねる。Windows の通常・期限切れで最も遅かったのは、どちらも最初の `backendResolve`（87.3 ms、148.1 ms）。2番目の Resolve は0.13 ms以下。最初の `backendEval` も36〜38 msだった。保存済み記録を先に読み込んだ Linux の再パックでは最初の Resolve は約0.9 msだった。差は初回の処理に集中するが、シリアライザー初期化の内訳は未特定。Windows の両試行で厳密再生は一致した。[Windows 種類別計測](evidence/dotrec-n5-journal-json-kind-timing-windows-d8b00.json) · [Linux 計測](evidence/dotrec-n5-journal-json-kind-timing-linux.txt)


[JSON 事前初期化の試作差分](dotrec-n5-journal-json-prewarm-experiment.patch) は種類別計測に重ねる。`DOTREC_JOURNAL_PREWARM=1` で、実行と並行して合成イベントを JSON 化し、保存前に完了を待つ。Windows の通常・期限切れ各2組では、ジャーナルあり同士の On/Off 比較で CLI 合計が16.078秒から15.047秒、書き出し合計が1,010.2 msから246.6 msに減った。一方、実行区間は11,421.6 msから11,676.9 msに増えた。Resolve の JSON 化は合計約290.2 msから1.1 msだった。全8試行で厳密再生は一致し、誤操作0件。事前初期化は既定無効。残り2モードでは、同じビルドで記録なし・初期化なし・初期化ありを各2試行実行した。ボタン遅延の CLI 合計は8.062／8.515／8.156秒、応答遅延は10.969／11.266／10.875秒。2モードの合計は記録なしと初期化ありがどちらも19.031秒、初期化なしは19.781秒だった。全12試行で保存1件、誤操作0件。記録付き8試行は厳密再生が一致し、応答遅延の全6試行で CLI 終了が応答遅延区間内だった。同一ビルドで通常と期限切れも同じ3条件で追加検証した。通常の CLI 合計は3.906／4.140／3.906秒、期限切れは10.828／11.015／10.875秒。2回の検証を合わせた計24試行の CLI 合計は記録なし33.765秒、初期化なし34.936秒（+3.47%）、初期化あり33.812秒（+0.14%）。どれか1組を除いた感度分析の範囲は初期化ありで−0.60〜+1.28%。記録付き16試行で厳密再生は一致し、操作あたりの中央値は10 KB以下。通常・遅延2モードでは各試行で保存1件、期限切れでは保存0件、誤操作は全件0。これは Gauntlet の4モードでの小規模比較で、M7 の10記録については下記。[通常・期限切れの比較](evidence/dotrec-n5-journal-prewarm-base-windows-e51cd.json) · [4モードの集計](evidence/dotrec-n5-journal-prewarm-all-windows-summary.json)[遅延2モードの比較](evidence/dotrec-n5-journal-prewarm-late-windows-f62eb.json)[Windows ペア比較](evidence/dotrec-n5-journal-prewarm-windows-693f9.json)


M7 の10記録も、同じ隔離 CLI・共有の .NET 8 Agent・`agent,uia` 経路で記録なしと gzip＋事前初期化ありを1組ずつ試した。[ペア実行ドライバー](run_dotrec_m7_pairs.py) は dotrec の `replay_bench.py`、`user_sim.py`、`journal_cases.py`、実記録と IR を置いた隔離ディレクトリで、ケースごとに実行順を反転する。Windows の20試行で全件 Agent 接続・カウント取得に成功し、記録有無で保存数・停止状態・自動応答の照合分類は全10組で一致した。元記録との保存回数の一致は9/10、異なる応答は0件、照合結果が不明だった応答は両条件合計6件。CLI の合計は112.829秒から116.469秒（+3.23%）、記録した77操作のサイズ中央値は1,858 B。採取した10記録を Linux で同じビルドに渡すと Strict は10/10、Regression は9/10だった。`wt-winforms` の Regression は保存ボタンの Agent `Resolve` を `UnrecordedRead` として拒否した。ADR の全 Gauntlet モードと Regression 全件一致はまだ満たしていない。[M7 集計](evidence/dotrec-n5-m7-windows-812af/summary.json) · [Regression 停止の再現](evidence/dotrec-n5-m7-windows-812af/wt-winforms.regression-divergence.json)


[`wt-winforms` の Regression 修正差分](dotrec-n5-journal-regression-window-experiment.patch) は事前初期化差分に重ねる。停止した S77 の保存ボタン照会は送信区間19の5,644 ms地点で、同じ観測箇所の打ち切り記録は5,188 msから983 msの待機を記録していた。Regression が同じ送信区間・観測箇所・呼び出し順・設定期限を照合した上で、記録の待機区間内なら打ち切りを再現するようにした。模擬試験は区間内の再生に成功し、開始前と終了後は `UnrecordedRead` で停止した。採取済み M7 ジャーナル10件は Linux で Strict・Regression とも全件が検証を通過し、未消費の送信記録は0件だった。保存済みジャーナルを再生した結果で、全 Gauntlet モードの検証は残る。[M7 再検証ログ](evidence/dotrec-n5-m7-regression-window-linux.txt) · [境界試験](evidence/dotrec-n5-journal-regression-window-boundaries-linux.txt)

新しい境界試験には `--define:REGRESSION_OBSERVATION_WINDOW` を追加する。照会と打ち切りの時刻診断は `DOTREC_JOURNAL_REPLAY_TIMING=1` で有効になる。


ADR 対象の Gauntlet 13組を `agent,uia` と `uia` で各1回、計26試行採取した。保存2件以上と誤操作はいずれも0件。元記録と同じ保存1件は18/26で、従来は失敗した `gauntlet-plain / late-button / uia` も保存1件だった。ジャーナル52操作のサイズ中央値は2,000 B。Linux の Strict は26/26、Regression は25/26で、通過したすべての試行の未消費送信は0件だった。残る `gauntlet-plain / modal / uia` では、同じ観測の待機開始より1,036 ms後に仮想時刻が到達し、待機区間外の保存ボタン照会が `UnrecordedRead` となった。[26試行の集計](evidence/dotrec-n5-gauntlet-all-windows-a2af7/summary.json) · [再生 manifest](evidence/dotrec-n5-gauntlet-all-windows-a2af7/cases.json) · [残る Regression の診断](evidence/dotrec-n5-gauntlet-all-windows-a2af7/gauntlet-plain-modal-uia.regression.txt)


[Regression 照会目的の試作差分](dotrec-n5-journal-regression-purpose-experiment.patch) は待機区間差分に重ねる。Regression の読み取り照合キーに目的を加え、同じ引数でも証拠収集の応答を通常観測に使わないことを模擬試験で確認した。M7 は10/10、Gauntlet は Strict 26/26、Regression 25/26で、この変更による追加の不一致はなかった。`DOTREC_JOURNAL_REPLAY_TIMING=trace` は照会ごとの採用サンプルと時間を出す。残る `gauntlet-plain / modal / uia` では、最後の通常モーダル照会が仮想オフセット4,716〜5,747 msで12回再利用され、その後の証拠収集は5,749 msで保存ボタンを照会した。記録ではその照会を4,713 msから待って打ち切っており、再生は待機区間外の照会を引き続き拒否する。さらに、ライブで証拠収集を開始した時点は前回の送信から物理時刻で約5,786 ms、記録した論理時刻で約4,712 msだった。この差を解消するための時間モデル変更は未実施。[診断と模擬試験](evidence/dotrec-n5-gauntlet-regression-purpose-linux.txt)


[直前応答による Regression 照合差分](dotrec-n5-journal-regression-anchor-experiment.patch) は照会目的の差分に重ねる。記録の待機区間を過ぎた場合でも、同じ送信区間・箇所・呼び出し順・設定期限に加え、打ち切り直前の読み取りと同じ記録を同じ目的で消費し、その後に仮想時刻が進んでいない場合に限り打ち切りを再現する。残っていた `gauntlet-plain / modal / uia` が2ステート・送信2件・未消費0件で通過した。直前の応答と打ち切りの連続性を1 ms崩したコピーは `UnrecordedRead` のままだった。保存済みの Gauntlet 26件は Linux の Strict と Regression で全件一致。採取済み記録を用いた再生の結果。[検証ログ](evidence/dotrec-n5-gauntlet-regression-anchor-linux.txt)


[旧再探索条件の Regression プローブ](dotrec-journal-retry-regression-probe.fsx) は、実機で確認した UIA の `no matching alternative` と、ボタン出現後の送信を合成した。同じ物理列を、現在のソースから2種類の UIA 候補なし理由だけを再探索条件から外したビルドと、修正済みビルドに渡した。旧条件は初回で `NotDispatched`、送信0件、未消費1件。修正済みは2試行で送信1件、未消費0件。ADR の旧版比較から独立した記録1件の検証で、旧正式版の実行ではない。26試行の既存ジャーナルの `late-button / uia` では初回から送信済みで、この差は出なかった。[比較ログ](evidence/dotrec-n5-retry-regression-baseline-linux.txt)

[状態をまたぐ確認応答の Regression プローブ](dotrec-journal-scoped-recovery-probe.fsx) は、0077 の不具合を手書きの物理列で再現した。同じジャーナルを、現在の実験版から `compileModalRules` の状態 ID 照合だけを外したビルドと、現行ビルドで再生した。どちらも主操作の送信は1件。照合を外すと S99 で S79 専用の承認を送信し、現行では承認を送信せず、回復候補を提示した。旧再探索条件と合わせて2種類の誤判断を再現した。両方とも現行のジャーナル対応ソースに旧条件を戻した比較で、当時の正式ビルドの検証は残る。[比較ログ](evidence/dotrec-n5-scoped-recovery-regression-linux.txt)

Gauntlet の採取ドライバーに `--baseline` を追加し、同じ隔離 CLI で記録と事前初期化を外して26条件を実行できるようにした。Windows で基準試行が26/26完了し、誤操作0件、保存は各試行最大1件。記録の有無で保存値・停止理由・最終判定が全件一致した。`gauntlet-plain / recreate / uia` のみ、記録なしでは古くなった UIA 要素への送信を中止して1回再試行した。CLI 所要時間の合計は記録なし147.768秒、記録あり132.481秒。操作の試行列まで一致する25条件では140.362秒と128.340秒。測定は別セッションで各条件1回なので、記録の性能ゲートの判定には同一セッションで交互に実行する測定を使う。[ドライバー](run_dotrec_gauntlet_journals.py) · [比較コード](compare_dotrec_gauntlet_journals.py) · [26条件の比較](evidence/dotrec-n5-gauntlet-baseline-windows-c8e9d.json)

同じ4バイナリで、`--paired` により同一 Windows セッションで26条件を記録あり・なし各1回、計52試行した。両設定とも全26条件で誤操作0件、保存は各試行最大1件。保存値・停止理由・最終判定は全件一致し、`gauntlet-plain / late-button / uia` の記録なしで未送信後に1回再試行した。CLI 合計は記録なし130.889秒、記録あり139.765秒（+6.78%）。試行列まで一致する25組では+7.39%。記録なし先行13組は+5.09%、記録あり先行13組は+8.55%で、この測定は ADR 0003 の5%目安を超えた。差が大きかった `gauntlet-plain` の `modal / uia`、`sometimes-modal / agent,uia`、`reject / uia` の3条件で合計+5.454秒。各条件1組で測定した。[52試行の比較](evidence/dotrec-n5-gauntlet-paired-windows-f64b1.json)

同じ4バイナリで上位3条件を各4組、計24試行した。`--profile` は実行順を条件内で2組ずつ入れ替え、状態時間とジャーナルの段階別時間を保存する。操作の試行列・最終判定・保存値は12組すべて一致し、誤操作0件。CLI 合計は94.373秒から97.500秒（+3.31%）。条件別は `sometimes-modal / agent,uia` +1.68%、`modal / uia` +4.67%、`reject / uia` +3.32%。記録なし先行では−2.11%、記録あり先行では+8.78%で、単発比較の上位差は反復結果と揃わなかった。ジャーナル実行区間外は中央値122.0 msで、書き出し51.9 ms、うち JSON 化9.4 ms、ディスク同期4.0 ms（各段階の中央値）。同じ `modal / uia` の CLI 時間差が−2.016秒から+2.374秒まで動いたため、書き出しだけでは変動を説明できない。全26条件の反復結果は下記。[段階別の24試行](evidence/dotrec-n5-gauntlet-profile-windows-e2f9c.json)

同じ4バイナリで `--paired --repeat` を実行し、26条件を2巡、計104試行した。各条件で記録なし先行と記録あり先行を1組ずつ測定。CLI 合計は263.666秒から267.644秒（+1.51%）、操作の試行列まで同じ50組でも+1.53%。1巡目は+4.57%、2巡目は−1.35%で、この反復試験の両巡とも5%以内だった。前の52試行は+6.78%だったため、性能差は測定間で変動する。保存値・停止理由・最終判定は全52組で一致し、`late-button / uia` のみ両巡で候補なし後の再試行回数に差があった。誤操作と重複保存は0件。[104試行の比較](evidence/dotrec-n5-gauntlet-repeat-windows-a326e.json)

反復測定の記録あり52本を Linux で検証した。同じ採取ビルドの Strict と、直前応答で待機打ち切りを照合する修正済みビルドの Regression は52/52で一致。両モードとも各2ステート、未消費送信0件。全104操作の記録サイズ中央値は2,002.5 B。[再生・サイズ集計](evidence/dotrec-n5-gauntlet-repeat-replays-a326e.json)

反復測定のログと52本の合成アプリ用ジャーナルを同梱した。採取版の CLI DLL 一式は Windows に配置した `gauntlet-all-a2af7.zip` の `cli` にある。修正済み CLI は上の差分順でビルドする。検証コマンドは採取時の2 DLL と IR の SHA-256 を確認し、Strict は採取版、Regression は修正済み版で実行する。[採取データ](evidence/dotrec-n5-gauntlet-repeat-inputs-a326e.zip) · [再生検証コード](check_dotrec_gauntlet_replays.py)

```bash
python3 -m zipfile -e "$gauntlet/evidence/dotrec-n5-gauntlet-repeat-inputs-a326e.zip" "$capture"
python3 "$gauntlet/compare_dotrec_gauntlet_journals.py" --repeat "$capture/repeat.log"
python3 "$gauntlet/check_dotrec_gauntlet_replays.py" \
  "$capture/repeat.log" "$capture/journals" \
  "$gauntlet/evidence/dotrec-n5-gauntlet-all-windows-a2af7" \
  "$capture_cli/dotrec.dll" "$candidate/cli/bin/Release/net8.0-windows/dotrec.dll"
```


Windows の `gauntlet-modal / modal` を `agent,uia` と `uia` で既定の `--journal` を使って記録した。両試行とも保存1件、誤操作0件。gzip を展開して入力値、読み取り値、ダイアログのタイトルと本文に HMAC が付くことを確認し、検査対象の平文3値は0件だった。値ありの対照記録では同じ3値を検出した。Linux の自己テストでも `secret*` の値を HMAC 前に消し、値ありでもマスクすることを確認した。採取環境に鍵がある状態でも、両経路の Strict と Regression はマスク確認の対象解決で `ValueWithheld` となった。鍵で照会引数を比較できるが、対象の応答を HMAC から復元できない。実機で全ステートを再生した既存の比較には値ありの記録を使用している。[検証結果と保護ジャーナル](evidence/dotrec-n5-gauntlet-protected-windows-d46eb/summary.json) · [検査コード](check_dotrec_gauntlet_privacy.py)

[マスク判定の再生差分](dotrec-n5-journal-mask-replay-experiment.patch) は、`Mask` 目的の `Resolve` に限って保護された応答を再生に渡す。この照会の利用側が参照するのは `Masked` の真偽だけで、ファイル形式や保護対象は維持する。Linux の自己テストで真・偽の両方が Strict と Regression で一致し、別の用途で保護値が必要な応答は引き続き拒否した。Windows では既存の保護ジャーナル2本をヘッドレスで各モード再生し、マスク確認を通過した後、保存された対象情報を含む最初の値入力送信の応答で `ValueWithheld` になった。値ありの反復測定52本は採取版の Strict と修正済み版の Regression で引き続き全件一致した。[検証結果](evidence/dotrec-n5-journal-mask-replay.json)

[送信済み入力の再生差分](dotrec-n5-journal-sent-input-replay-experiment.patch) は、`SetValue` の送信済み応答で、保護対象が診断用の対象情報だけの場合に再生を進める。ランナーは送信済みの経路を切り替えず、トレースの対象情報は HMAC のままになる。Linux では送信済みの応答が両モードで通過し、未送信の保護応答は引き続き拒否された。Windows の保護ジャーナル2本は入力送信を通過し、読み取り値を含む `Observe / Eval Prop` で `ValueWithheld` となった。値あり52本の再生結果に差はなかった。[検証結果](evidence/dotrec-n5-journal-sent-input-replay.json)

[プロパティ判定と送信済み Invoke の再生差分](dotrec-n5-journal-prop-verdict-replay-experiment.patch) は、同じ `Observe / Eval Prop` 照会で記録した真偽を使い、観測値は HMAC のまま扱う。`Unknown` の理由が保護されている場合は引き続き `ValueWithheld` となる。実送信済みの `Invoke` も、保護対象が診断用の対象情報・パターンに限られる場合は再生する。Windows の UIA 単独は Strict と Regression の両方で2ステート一致、未消費送信0件。Agent＋UIA は両モードとも回復の `Invoke` が `NotSent` となった応答（連番42）で停止した。値ありの対照記録では同じ経路に `dialog button unavailable` があり、未送信理由を比較する処理の検証が残る。[検証結果](evidence/dotrec-n5-journal-prop-verdict-replay.json)

[ダイアログ未送信理由の再生差分](dotrec-n5-journal-dialog-fallback-replay-experiment.patch) は、記録鍵を用いてランナーの固定理由 `dialog button unavailable` を照合する。ダイアログを対象とする `Invoke / Edit` の未送信応答で、対象・詳細・別の理由が含まれない場合だけ、その固定理由で別経路へ進む。未知の理由は両モードで引き続き `ValueWithheld`。同じ Windows 保護ジャーナルを再生し、Agent＋UIA と UIA 単独の両方で Strict と Regression が2ステート一致、未消費送信0件だった。対象は `gauntlet-modal / modal` の2本。保存形式と HMAC 保護は維持した。[検証結果](evidence/dotrec-n5-journal-dialog-fallback-replay.json)

同じ修正済み DSL を採取と再生に用いて、全26条件を既定の値保護で測定した。誤操作0件、保存は各試行最大1件。gzip 展開後のジャーナルで、検査対象の平文3値は0件。Windows ヘッドレスの Strict と Regression はそれぞれ4/26件が一致し、成功した試行の未消費送信は0件。残り22件は両モードで同じ連番の `ValueWithheld`。内訳は証拠収集の未送信 `Resolve` が14件、実送信の `Invoke / NotSent` が4件、回復規則のないモーダル観測が4件。保護記録で全条件を再生するにはこれらの分岐の判断材料を明確にする必要がある。入力 ZIP に鍵は含めず、Windows の採取アカウントで保管している。[26条件の集計](evidence/dotrec-n5-gauntlet-protected-matrix-53ac9.json) · [採取データ](evidence/dotrec-n5-gauntlet-protected-matrix-inputs-53ac9.zip) · [Windows 再生](check_dotrec_protected_matrix.ps1) · [集計コード](summarize_dotrec_protected_matrix.py)

[対象の証拠収集を再生する差分](dotrec-n5-journal-evidence-target-replay-experiment.patch) では、`Evidence / Resolve` に対象があるときは候補1件と判断し、対象文字列と理由は HMAC のまま扱う。有効・表示の `Evidence / Eval` も記録された真偽を使う。対象がなく、件数を理由から判断する必要がある応答は引き続き `ValueWithheld`。同じ26本を修正済み版で再生すると、元の4件に証拠収集で止まっていた14件が加わり、Strict と Regression はともに18/26件が一致した。未消費送信は成功全件で0件。残りは実送信の `Invoke / NotSent` 4件と、回復規則のないモーダル観測4件。[再生比較](evidence/dotrec-n5-journal-evidence-target-replay.json)

[候補の曖昧さを再生する差分](dotrec-n5-journal-ambiguity-replay-experiment.patch) は、UIA のスナップショット上限内の候補数と、Agent が照会したセレクター名から定型理由を作り、記録の HMAC に完全一致した場合に限ってその理由を使う。有効・表示の証拠収集では `Unknown` の理由を HMAC のまま表示する。Windows で同じ26本を再生すると `duplicate` と `duplicate-first` の両経路が加わり、Strict と Regression ともに22/26件一致した。残り4件は回復規則のないモーダル観測で `ValueWithheld`。値あり52本の結果は一致した。[再生比較](evidence/dotrec-n5-journal-ambiguity-replay.json)

[回復規則のないモーダルの再生差分](dotrec-n5-journal-unmatched-modal-replay-experiment.patch) は、埋め込み・外部の回復規則がともに空の保護再生で、観測したダイアログとバックエンド失敗を処理する。文言とエラーの HMAC は維持し、文言を使う回復提案は生成せず、証拠欄に理由を明記する。Windows では同じ保護ジャーナルの Strict と Regression がそれぞれ26/26件で一致し、未消費送信0件。追加で `modal` と `sometimes-modal` の両経路・両モードを確認し、各再生でダイアログ1件、回復提案0件。既存の値あり52本は採取版 Strict と修正済み Regression で従来どおり一致した。値の復元を要する別の操作には引き続き保護再生の制約がある。[再生比較](evidence/dotrec-n5-journal-unmatched-modal-replay.json)

最終候補の DSL で保護ジャーナル26本を新規採取し、同じ DLL で再生した。誤操作・重複保存は0件。検査対象の平文3値は gzip 展開後も0件。Strict と Regression は各25/26件で、成功分はステート ID・判定・未確認受理・送信経路と送信状態の列まで採取時と一致した。未消費送信0件。残る `gauntlet-plain / recreate / agent,uia` は、今回の採取で現れた UIA `Invoke / MaybeSent`（理由は HRESULT 0x80040200）の保護応答を両モードで `ValueWithheld` とした。先の26/26は別の採取セットの結果。[同一ビルドの再生比較](evidence/dotrec-n5-gauntlet-protected-final-605bc.json) · [採取データ](evidence/dotrec-n5-gauntlet-protected-final-inputs-605bc.zip)

[送信成否不明の再生差分](dotrec-n5-journal-maybe-sent-replay-experiment.patch) は、UIA の通常 `Invoke / Pattern` が `MaybeSent` を返した場合に、診断用の理由と対象情報を HMAC のまま再生する。採取済みの同じ26本を修正後に再生し、Strict と Regression はともに26/26件一致した。再生成の試行は S20 の入力送信1件と S21 の `MaybeSent` 1件で終了し、未確認受理なし、S21 の再送なし、未消費送信0件。値ありの既存52本も一致した。[再生比較](evidence/dotrec-n5-journal-maybe-sent-replay.json)

0100 の隔離コピーに記載順で26差分を適用し、CLI と UIA をビルドした。ジャーナル自己テストは123件成功。全体の `scripts/check.sh` は初回に RunGraph の保留状態再開で失敗し、同じソースでの単独再試行と全体再実行はいずれも成功した。[Linux の再構築結果](evidence/dotrec-n5-final-stack-linux.json)

[再開自己テストの時計差分](dotrec-n5-resume-selftest-clock.patch) は、事後条件なしの再開4ケースを仮想時計で実行する。再開の判断を検査するテストなので、チェックポイント I/O にかかったホスト時間を判定に含めない。ランナーの実運用時計は従来のまま。修正後に `scripts/check.sh` は `ALL OK`。模擬回復送信に220 msの遅延を加えた比較では両版とも成功し、初回の失敗は再現しなかった。[検証結果](evidence/dotrec-n5-resume-selftest-clock-linux.json)

保護記録と記録なしを同一 Windows セッションで26条件各1組、計52試行で比較した。記録ありは JSON 事前初期化を有効にした。全組で保存値・停止判定・試行列が一致し、誤操作・重複保存0件。CLI 合計130.403秒から137.361秒（+5.34%）で、今回の計測は5%目安を上回った。記録なし先行13組で+2.69%、記録あり先行13組で+8.03%。記録サイズ中央値は52操作で1,794 B、gzip 展開後の検査対象の平文3値は0件。採取と同じビルドの Strict と Regression は各25/26件で、`gauntlet-modal / plain / agent,uia` のモーダル観測（連番169）だけが両方で `ValueWithheld`。通過分の未消費送信は0件。[性能・再生結果](evidence/dotrec-n5-gauntlet-protected-perf-af39d.json) · [採取データ](evidence/dotrec-n5-gauntlet-protected-perf-inputs-af39d.zip)

[モーダル観測エラーの再生差分](dotrec-n5-journal-modal-error-replay-experiment.patch) は、回復規則がある場合にも `Modal` のバックエンドエラーを HMAC のまま扱う。モーダルの集約が使うのは失敗した事実と後続経路の観測であり、エラー文は診断用。Linux では先行バックエンドが失敗し、別経路で確認ダイアログを回復する試験が両モードで成功した。Windows で性能測定の保護ジャーナル26本を再生し直すと Strict・Regression とも26/26件一致、未消費送信0件。値あり52本も引き続き一致した。性能値は上記の測定時のもの。[再生比較](evidence/dotrec-n5-journal-modal-error-replay.json)

[HMAC 書き出しの試作差分](dotrec-n5-journal-hmac-writer-experiment.patch) は、記録の書き出し中だけ1個の `IncrementalHash` を使い、文字列ごとにリセットする。Linux では試験用の同一鍵で保護あり・値あり各26本の出力がバイト単位で一致した。Windows のメモリ上の計測は各条件・各版を3プロセスで実行し、各50回のウォームアップ後に501回計測した。プロセス中央値の中央値は、通常 UIA が1.045→0.979 ms、モーダル UIA が2.584→2.429 ms、回復付き Agent＋UIA が0.929→0.960 ms。差分はオプションの試作として保管し、標準の適用順には入れていない。Windows の CLI 全体での性能差は測定していない。[計測コード](dotrec-journal-writer-timing-probe.fsx) · [Linux と Windows の計測結果](evidence/dotrec-n5-journal-hmac-writer-6a91c.json)

29差分の候補で保護記録の全26条件を2巡、計104試行した。各条件は先行設定を入れ替え、記録ありでは JSON 事前初期化を有効にした。CLI 合計は255.120→262.061秒（+2.72%）、試行列まで一致した49組では+2.06%。1巡目+0.04%、2巡目+5.47%で、個別の測定にはばらつきが残る。全52組で保存結果と最終判定は一致し、両設定で誤操作・重複保存0件。サイズ中央値は104操作で1,804 B、検査対象の平文は0件。同一ビルドの Strict・Regression は各50/52件で、両巡の `recreate / agent,uia` が UIA `Invoke / NotSent` で `ValueWithheld`。成功分の試行列は採取時と一致し、未消費送信0件。Linux の全体検証は `ALL OK`。[反復結果](evidence/dotrec-n5-gauntlet-protected-repeat-b84c2.json) · [採取データ](evidence/dotrec-n5-gauntlet-protected-repeat-inputs-b84c2.zip)

[古い UIA 対象の再生差分](dotrec-n5-journal-stale-target-replay-experiment.patch) は、新しい保護記録で `Invoke / Pattern` の `stale` 応答に数値のウィンドウハンドルだけを残す。RuntimeId を含む対象 JSON と Agent の不一致理由の詳細は HMAC 化し、再生時は不一致の分類だけを渡す。Linux の模擬試験で同じハンドルを Agent に渡し、UIA 未送信・Agent 未送信・UIA 送信という3経路が両モードで一致した。Windows で再生成を新規4試行し、全件で保存1件・誤操作0件、Strict と Regression は各4/4件。新規4試行では全件初回に送信され、`stale` 分岐の実機検証は残る。判断用の情報がない反復測定の旧2本は、同じ連番26で引き続き `ValueWithheld`。[検証結果](evidence/dotrec-n5-journal-stale-target-replay-f3d28.json)

同じビルドで再生成間隔80、140、230、350、500、750、1,000、1,500 msを各2回試した。16件中11件で `stale` を採取し、保護記録に残ったハンドル44件はすべて直後の Agent 不一致応答の照会引数と一致した。RuntimeId を含む対象情報と不一致理由の詳細は HMAC で、検査対象の平文は0件。保存1件は11試行、安全停止で保存0件は5試行、誤操作・重複保存0件。同一ビルドの Strict は14/16、Regression は13/16で、成功分のステート判定と試行列は一致、未消費送信0件。失敗した再生も最初の `stale` とハンドル照合は通過し、別の未送信理由（HRESULT・タイムアウト）で両モード各2件が `ValueWithheld`、140 msのもう1件で Regression が記録外の送信を `UnrecordedDispatch` とした。[遅延掃引の結果](evidence/dotrec-n5-gauntlet-stale-sweep-58bca.json) · [採取データ](evidence/dotrec-n5-gauntlet-stale-sweep-inputs-58bca.zip)

[UIA の未送信理由の再生差分](dotrec-n5-journal-ui-failure-replay-experiment.patch) は、対象や詳細のない UIA の `Invoke / Pattern / NotSent` で、固定理由 `timeout` と `HRESULT 0x80004005` を HMAC 照合する。Linux の4試験で、タイムアウト後に再探索し、HRESULT を送信済みと扱わないことを確認した。Windows の同じ16本で Strict は16/16、Regression は14/16。成功分の状態判定・試行列は一致、未消費送信0件。残る2件はいずれも140 msの条件で、Regression が採取にない送信を拒否した。2巡目のログでは最後の物理送信照会の後に証拠収集が始まっている一方、Regression は Agent の次の `Invoke / Pattern` を要求した。[再生比較](evidence/dotrec-n5-journal-ui-failure-replay.json)

[期限の診断差分](dotrec-n5-journal-deadline-trace.patch) を適用し、`DOTREC_JOURNAL_REPLAY_TIMING=trace` で Regression の仮想時刻を出力した。140 msの2件で S21 開始から証拠収集直前の実時計は5,152.149 msと5,029.387 ms。Regression の最終送信応答直後は最初の送信照会から4,759 msと4,753 ms。前者の次の要求は Agent の `Edit`、後者は Agent の `Pattern` で、両方とも拒否された。二つの時点は同一の境界ではないため、時間差は未計上時間そのものではない。次の試作では経路内と再探索巡の境界で、同じ送信経路と期限を照合できる情報を採取する。既存の記録外送信拒否は維持する。[期限診断](evidence/dotrec-n5-journal-deadline-trace.json)

[再探索の期限記録差分](dotrec-n5-journal-search-deadline-experiment.patch) は、送信前と再探索待機の期限切れを、新規ジャーナルに記録する。Regression は物理送信の区間、ステート、確認箇所、経路、設定期限、同一箇所の確認順が一致する場合だけ見送りを再現する。Strict は元の時計イベントで判定する。Linux の試験では別の区間・経路・期限の流用を拒否し、記録外送信も拒否した。Windows の140 ms条件を新規6回採取し、Strict・Regression は各5/6件。成功分の試行列は採取時と一致、未消費送信0件。成功した4件に期限切れ記録があり、3件は送信経路の途中、1件は再探索待機後。残る1件は期限切れ処理に達する前に、対象情報が付いた別の未送信応答を `ValueWithheld` とした。旧ジャーナルの2件にはこの期限記録がない。[実機検証](evidence/dotrec-n5-gauntlet-search-deadline-b871c.json) · [採取データ](evidence/dotrec-n5-gauntlet-search-deadline-inputs-b871c.zip)

[対象付きタイムアウト・候補なしの再生差分](dotrec-n5-journal-timeout-target-replay-experiment.patch) は、UIA の対象付き `NotSent timeout` に数値のウィンドウハンドルを残して再生し、対象文字列は HMAC で保護する。これは Linux の模擬試験で両モード通過。Windows の140 ms条件10件の新規採取では対象なしタイムアウト1件で、対象付き分岐は実機では未採取。採取版の再生は各6/10件だったが、固定の候補なし理由を HMAC で照合する再生差分を加えると Strict・Regression 各10/10件となった。全件でステート判定・試行列一致、未消費送信0件。値ありの既存52本も一致した。[検証結果](evidence/dotrec-n5-gauntlet-timeout-target-590be.json) · [採取データ](evidence/dotrec-n5-gauntlet-timeout-target-inputs-590be.zip)

[対象解決後の待機プローブ](dotrec-n5-slow-resolved-invoke-probe.patch) を適用した検証用 UIA DLL で、実機の WinForms Gauntlet を3回実行した。最初の実 `Invoke` で対象が一意に解決された直後、送信前に `timeoutMs + 150 ms` 待たせた。通常のワーカー期限が満了し、3件とも初回は対象付き `NotSent timeout`、再探索で1回送信・保存1件・誤操作0件。保護記録には数値ハンドルと対象の HMAC が残り、検査対象の平文は0件。Strict・Regression 各3/3件で、未消費送信は0件。待機差分は検証専用で標準の適用順に含まない。標準の33差分を適用した Linux 全体検証は `ALL OK`。[実機とビルドの検証](evidence/dotrec-n5-gauntlet-resolved-timeout-2a9ef.json) · [採取データ](evidence/dotrec-n5-gauntlet-resolved-timeout-inputs-2a9ef.zip)

標準33差分のビルドで Windows の26条件を2巡し、保護記録あり・なしを計104試行した。CLI・DSL・UIA の SHA-256 は Linux の検証済みビルドと一致した。保護記録52本の Strict・Regression は各52/52件で、採取時のステート判定と試行列に一致し、未消費送信は0件だった。全52組で最終判定と保存結果が一致し、誤操作・重複保存は0件。再探索の試行列まで一致したのは50組だった。記録ありの CLI 合計は262.859→274.247秒（+4.33%）で、1巡目+6.20%、2巡目+2.44%、試行列まで一致した50組では+4.47%。保護記録の中央値は104操作で1,803 B。gzip 展開後の検査対象の平文は0件。Linux の全体検証は `ALL OK`。既存の値あり52本は採取版 Strict と標準版 Regression で、M7 の10本は標準版の両モードで全件通過した。[集計とハッシュ](evidence/dotrec-n5-gauntlet-standard-matrix-Uyo3Fj.json) · [採取・再生データ](evidence/dotrec-n5-gauntlet-standard-matrix-inputs-Uyo3Fj.zip)

2巡目の記録あり `late-button / uia` で、初回の `NotSent(no matching alternative)` と再探索後の送信を含む実機ジャーナルを採取した。同じ記録を Linux で再生すると、現行ビルドは S20・S21 の結果を返し、未消費送信0件。再探索を旧条件に戻したビルドは初回失敗の証拠収集で `UnrecordedRead(uia, Modal)` となった。旧側が当時の終端判断を返すところまで確かめられたのは、初回失敗時の証拠収集も収録した手書きプローブ。 [実機ジャーナル](evidence/dotrec-n5-gauntlet-late-button-retry-windows-a326e.journal.jsonl) · [Linux 上の比較](evidence/dotrec-n5-gauntlet-late-button-retry-linux-a326e.json)

`dsl/UiaLocator.fs` の `FirstOf` は代替候補がすべて見つからないと `NotFound "no matching alternative"` を返す。`dsl/RunGraph.fs` は失敗時の診断ではこれを候補0件と数えるが、`NotDispatched` 後の再探索は `transientNotSentPrefixes` に一致する理由に限られる。`no matching element` も同じ再探索条件に含まれない。

S21 の IR は `timeoutMs: 5000`、`retries: 2`。遅延試行の `dotrec-late-button.json` では S21 は227 msで終了し、`attempts` は `UiaPattern` の `NotSent` 1件だった。同じ行の失敗時診断 `evidence.target` は `btnSave` 1件、`enabled: True` を記録した。通常試行の `dotrec-plain.json` では S21 の `UiaPattern` は `Sent` 1件で、事後条件がないため `NoPostcondition` として受理された。

現行ソースから dotrec DSL をビルドし、Linux 上で `RunGraph.runState` に模擬 UIA バックエンドを渡して再現した。バックエンドは初回のみ `NotSent`、2回目から `Sent` を返す。初回理由が `no matching alternative` または `no matching element` の場合は初回で終了し、`not found` の場合は同じ条件で2回目まで進んだ。

一時コピーの `RunGraph.fs` で、`NotDispatched` 後の再探索対象に両理由を完全一致で追加した。1.2秒の期限で模擬バックエンドを実行すると、候補が次回に現れる場合は2試行で送信1回、候補なしが続く場合は12試行で送信0回だった。曖昧な候補と `MaybeSent` はどちらも初回で止まり、再送しなかった。この実験には Linux の一時ビルドを使用した。

検証した差分を [dotrec-retry-candidate.patch](dotrec-retry-candidate.patch) に保存した。現行 dotrec ソースに対する `git apply --check` は通過した。標準の `scripts/deploy.sh cli` は共有の CLI ディレクトリを置き換え、関連プロセスを停止するため、この追試では実行していない。

dotrec の `cfee4f7` を一時ディレクトリに展開してパッチを適用し、Linux で `scripts/check.sh` が `ALL OK` になることを確認した。パッチに追加した `RunGraph.selftest` は、2 種類の UIA 検索失敗について、初回の `NotSent` の後に再試行して `Sent` となり、状態が確定することを検証する。このビルドでも下記の `retry` モードは通過した。現行 HEAD を別々に展開して比較したところ、テストの差分だけを適用すると両ケースが初回の `NotSent` で失敗し、実装修正も適用すると両ケースが通過して `scripts/check.sh` が `ALL OK` になった。

同じ一時ソースから `dotnet publish <候補ソース>/cli -c Release --no-self-contained -o <出力先>` で Windows 向け CLI を作成できた。CLI、修正を含む `dotrec-dsl.dll`、S20 の入力と事後条件をともに `Yamada` にした IR を含む ZIP を作成し、ZIP の整合性と記録した SHA-256 を Linux 側で確認した。共有 VM への配置には、dotrec の協調ルールに沿った、既存の CLI と実行中プロセスに影響しない配置先が必要。

WinRM の接続不可を再調査したところ、VM は稼働中で、ローカルの IAP トンネルが停止していた。一時トンネルを開くと共有ロックは `FREE`、コンソールのセッション 1 は `Active` と確認できた。照会後にトンネルを閉じた。

[隔離配置の試作差分](dotrec-isolated-deploy.patch) は、検証用の新規ディレクトリにのみ展開する `cli-candidate` を追加する。既存の CLI 配置に使うプロセス停止やディレクトリ削除を経由しない。模擬 WinRM で ZIP と展開した DLL 2本の照合、およびアップロード破損時の展開前停止を確認した。同じ差分を一時コピーに適用して Windows VM に配置し、ZIP と展開した DLL 2本の SHA-256 が一致した。

dotrec DSL のビルド出力を `build_dir` に指定し、pad2py のルートから [dotrec-retry-probe.fsx](dotrec-retry-probe.fsx) を実行できる。候補の出現、欠落、重複は模擬 UIA スナップショットを `UiaLocator.resolve` に渡して再現する。現行の再探索条件には `baseline`、両理由を追加したビルドには `retry` を指定する。

`cfee4f7` の対照と修正候補を新しい一時ディレクトリで再ビルドし、両モードを再検証した。`no matching alternative: invalid selector` または `no matching element: invalid selector` を模擬バックエンドが返した場合は、どちらのビルドも初回で停止して送信0回だった。再探索の追加条件は理由文字列の完全一致であることを確認した。

同じ2つの非一致例を修正候補の `RunGraph.selftest` に追加した。一時ディレクトリで `scripts/check.sh` は `ALL OK`。比較用に追加条件を前方一致へ変えたビルドでは、両方の非一致例が余分な送信を検出して失敗した。

セルフテストは、初回の候補なしに続いて候補が曖昧になるケースと、送信済みか不明になるケースも確認する。どちらも2試行で止まり、3回目の送信には進まない。結果はそれぞれ `NotDispatched` と `OutcomeUnknown`。この追加後も隔離環境で `scripts/check.sh` が `ALL OK` になった。

候補なしが続くケースも両理由についてセルフテストに含めた。400 ms の期限まで複数回探索し、すべて未送信のまま元の理由を伴う `NotDispatched` で終わることを確認する。

再探索の追加条件は `UiaPattern` 経路に限定した。Windows の UIA バックエンドは候補なしの試行も `UiaPattern` として記録する。模擬 `InProcEdit` 経路が同じ理由を返した場合は、両理由とも初回で停止し送信0回になることをセルフテストで確認する。

経路を限定した最新版を Windows 用にビルドし、隔離配置で試行した。CLI・DSL DLL・各 IR のハッシュはローカルと一致した。[FirstOf の4秒遅延](evidence/dotrec-uia-path-7bfe40cf/firstof/report.json) は3試行、2,010 msで保存1件。[AutomationId の4秒遅延](evidence/dotrec-uia-path-7bfe40cf/autoid/report.json) は8試行、3,840 msで保存1件。[9秒遅延](evidence/dotrec-uia-path-7bfe40cf/deadline/report.json) は16試行、5,030 msで期限切れ、保存0件。全試行で誤操作0件。レポートと同じディレクトリにカウントとトレースを保存し、`score.py --trial-report` でハッシュ・結果・入力確認を照合した。保存成功の2件は保存時刻も照合した。

同じ隔離 CLI と `AutomationId` の IR で、[起動直後の重複](evidence/dotrec-uia-path-7bfe40cf/duplicate-first/report.json) と [4秒遅延後の重複](evidence/dotrec-uia-path-7bfe40cf/duplicate-late/report.json) を再実行した。前者は初回、239 msで停止した。後者は候補なしを7回記録し、8回目の探索で候補2件を検出して2,565 msで停止した。両方で送信・保存・誤操作は0件。レポートの再採点は通常のテストでも実行する。

```sh
dotnet fsi --reference:"$build_dir/FSharp.SystemTextJson.dll" \
  --reference:"$build_dir/dotrec-dsl.dll" experiments/gauntlet/dotrec-retry-probe.fsx baseline
```

`retry` の代わりに `deadline-overrun` を指定すると、修正候補で実行中のバックエンド呼び出しが期限をまたぐケースを再現できる。模擬バックエンドの2回目は開始から802 msで呼び出され、1,200 msの期限を過ぎた1,300 msで `Sent` を返した。`RunGraph` は次の試行を開始する前に期限を確認するが、Windows の `uia/RunGraphBackend.fs` は個々の `Act` にステートのタイムアウトと2,000 msの小さい方を渡している。再探索時の残り時間は渡されない。期限後の送信は模擬バックエンドでの再現であり、Windows 実機の発生結果は未確認。

`deadline-capped` モードでは、バックエンドが送信直前に期限を確認する場合の契約を模擬する。期限までに送信を開始していなければ `NotSent "timeout"`、開始済みで結果が分からなければ `MaybeSent "timeout"` が返り、どちらも3回目の試行には進まない。残り時間を渡す試作 DLL に対しては、同じプローブに `--define:DISPATCH_BUDGET` を付けて `deadline-capped` を実行する。この組み合わせは、初回の候補なしで代替バックエンドを1回照会し、2回目の UIA 試行で期限を超えた後は代替バックエンドを呼ばないことも検証する。Windows 実装では、`RunGraph` の単調時計による送信期限を再探索時の `TryDispatch` に渡し、UIA ワーカーの待機と操作開始の両方で参照できる契約が必要になる。`Backend.Act` の送信状態は準備中・送信開始済み・送信前タイムアウトを区別できる。`SetValue` には選択前に ComboBox を展開する経路もあるため、その状態変更を含めて送信開始点の扱いを決める必要がある。

修正候補と期限付きの試作を Linux でまとめて検証するには、`pad2py` のルートから次を実行する。`dotrec_repo` には隣の dotrec リポジトリを指定する。

```bash
dotrec_repo=../dotrec
gauntlet="$PWD/experiments/gauntlet"
candidate=$(mktemp -d)
git -C "$dotrec_repo" archive cfee4f7 | tar -x -C "$candidate"
git -C "$candidate" apply "$gauntlet/dotrec-retry-candidate.patch"
git -C "$candidate" apply "$gauntlet/dotrec-dispatch-budget-prototype.patch"
(cd "$candidate" && bash scripts/check.sh)
build="$candidate/dsl/bin/Release/net8.0"
dotnet fsi --define:DISPATCH_BUDGET \
  --reference:"$build/FSharp.SystemTextJson.dll" \
  --reference:"$build/dotrec-dsl.dll" \
  "$gauntlet/dotrec-retry-probe.fsx" deadline-capped
dotnet "$candidate/uia/bin/Release/net8.0-windows/dotrec-uia.dll" combobox-selftest
```

[残り時間を渡す試作差分](dotrec-dispatch-budget-prototype.patch) は、再探索パッチを適用済みの一時コピーに重ねる。`TryDispatch` に残り時間を返す任意の関数を追加し、UIA の `Act` ではワーカーの待機時間をその値で制限し、送信開始直前に再確認する。セルフテストは UIA 再探索の開始時に残り時間が正、期限後の送信判定では0となり、未送信で止まることを確認する。Linux のビルドと模擬バックエンドで検証した。ComboBox 展開に伴う副作用は別途確認が必要。

試作では残り時間を使い切った時点でバックエンドの選択も打ち切る。セルフテストでは再探索中の UIA が期限切れを返したあと、次のバックエンドが呼ばれないことと、トレースに実際の2試行だけが残ることを確認した。`--define:DISPATCH_BUDGET` で `deadline-non-uia` を実行すると、期限内に開始済みの非 UIA 呼び出しを模擬できる。初回の照会には残り時間のコールバックがなく、候補なしで代替経路も送信しなかった。再探索時に代替バックエンドが504 msで開始し、コールバックは残り697 msを返した。1,200 msの期限を過ぎ、残り時間が0となった1,300 msで模擬バックエンドは `Sent` を返した。トレースには UIA の候補なし2回と代替経路の送信1回が残った。同じモードで、製品コードの `agentBackend.TryDispatch` に模擬通信を渡す試験も行った。残り時間のコールバックを渡しても、100 msの期限を過ぎた160 msで返った応答は `Sent` として扱われた。CLI の Agent 通信は `Program.WithAgentPipe` で接続を5秒に制限し、応答には同期 `ReadLine()` を使う。試験で観測したのは応答の時刻で、実際の Agent 操作の送信・適用時刻は未計測。

`dotrec-retry-probe.fsx mixed-routes` は、同じ修正候補で UIA と Agent を併用した場合の経路順を比較する。UIA 探索は初回だけ候補なし、Agent は模擬通信で `NotSent "unsupported control"` を返す。`[Pattern; Edit]` では最後の Agent 失敗が採用され、UIA 探索は1回で終了した。`[Edit; Pattern]` では最後の UIA 候補なしを受けて再探索し、2回目の UIA 試行で `Sent` となった。期限管理の試作では、この `[Edit; Pattern]` の2回目の UIA 試行に残り時間が渡った。`[Pattern; Edit]` で Agent が既存の再試行対象である `NotSent "not found"` を返す場合も再探索したが、判定の起点が Agent の理由なので2回目の UIA に残り時間は渡らなかった。Windows の実機レポートは UIA 単独経路であり、混在経路の再探索条件は別途採用範囲を決める必要がある。

[全再探索に残り時間を渡す実験差分](dotrec-all-retry-budget-experiment.patch) は、期限管理の試作を適用した隔離コピーに重ねる。`mixed-routes` に `--define:DISPATCH_BUDGET --define:ALL_RETRY_BUDGET` を指定した試験では、Agent の `not found` で再探索した場合にも、2回目の UIA に残り時間が渡った。候補が見つかったケースの送信回数は1回で、`deadline-capped` も通過した。隔離コピーの `scripts/check.sh` も `ALL OK` だった。この実験は既存の再探索理由すべてに適用されるため、Windows の確認済み成果物とは差分がある。

比較用プローブでは Agent の `not found` の後の UIA 再探索を模擬し、1,200 ms の期限を越えてから送信を判定した。従来の試作では残り時間が渡らず、模擬バックエンドが `Sent` を返した。全再探索の実験差分を重ねると、同じバックエンドが残り時間0を読み取って `NotSent "timeout"` を返し、代替経路も再度呼ばれなかった。期限内に処理が終わるケースでは両ビルドとも1回送信した。

同じ比較を実 UIA に接続するため、`ComboCutoffProbe.dll` に `graph-uncapped` と `graph-capped` を追加した。従来の期限管理試作には前者、全再探索の実験差分を重ねたビルドには後者を使う。初回の UIA 候補なしと Agent の `not found` は模擬し、2回目の UIA は実際の WPF ComboBox を操作する。フィクスチャは `slow-combo.ps1 <events.tsv> open 900` で起動し、プローブに PID とモードを渡す。両プロジェクトを Linux でビルドした。Windows では前者が `Sent` で「至急」を1回選択し、後者は `NotSent "timeout"` で「通常」のままだった。どちらも終了時は折りたたみ状態で、Agent の模擬要求は1回。値の再送が混ざらないよう `NotIdempotent` と再送回数0を指定した。実行ログの経過時間はワークフロー終了までで、個々の UIA 操作の開始・終了時刻は記録していない。[実行ログ](evidence/dotrec-combo-mixed-3ec4fb.txt)

混在経路も `combobox-provider-check.py` から再実行できる。対話セッションで、従来試作のビルドには `graph-uncapped`、全再探索の実験版には `graph-capped` を指定する。フィクスチャと各プローブ DLL のパスを引数で渡す。

```powershell
python combobox-provider-check.py graph-uncapped slow-combo.ps1 dotnet C:\old\ComboCutoffProbe.dll
python combobox-provider-check.py graph-capped slow-combo.ps1 dotnet C:\new\ComboCutoffProbe.dll
```

統合スクリプトで選択前・選択後の期限切れと混在経路の2条件を Windows で再実行し、4モードすべてが終了コード0になった。混在経路では「至急」への変更は従来の試作で1回、全再探索の実験版で0回だった。[4モードの実行ログ](evidence/dotrec-combo-integrated-4be7ac.txt)

その後、混在経路に初回の UIA 呼び出し時刻から計算した期限の上限と、実 UIA の返却時刻を記録するようにした。事前条件のないプローブなので、実際のワークフロー期限はこの上限より遅くならない。スクリプトは従来試作では上限より後に選択が発生すること、全再探索版では開く処理の途中で未送信が返り選択変更がないことを照合する。Windows では、従来試作の選択変更イベントは期限の上限から約732 ms後だった。全再探索版では UIA が `NotSent "timeout"` を返した約615 ms後まで展開処理が続き、選択変更は発生しなかった。両ケースとも終了コード0で、最終状態は折りたたみ済み。[時刻照合ログ](evidence/dotrec-combo-mixed-timing-106bed.txt)

[Agent 送信前の期限確認を追加する実験差分](dotrec-agent-dispatch-guard-experiment.patch) は全再探索の実験差分の上に適用する。Agent アダプターが対象を照会する前と、操作を通信層に渡す直前に残り時間を確認する。[比較プローブ](dotrec-agent-dispatch-guard-probe.fsx) の `baseline` と `guarded` を、それぞれ差分を適用する前後の DSL DLL で実行した。開始時に期限切れなら通信なし、対象照会中に期限切れなら照会1回・操作0回で `NotSent "timeout"`。操作要求を通信層に渡した後で期限を越えた成功応答は、引き続き `Sent` だった。通信を開始してからの接続・書き込み・応答待ちは、この実験では期限で中断しない。

比較プローブのモードの後ろに `dotrec.dll` のパスを渡すと、要求を CLI 本体の `Program.SendTo` からローカルの名前付きパイプへ送る。期限の値は試験で切り替え、サーバーは模擬する。実際の通信経路でも、対象照会の応答時点で残り時間を0にした場合、`baseline` は操作要求まで送り、`guarded` は照会1回・操作要求0回で `NotSent "timeout"` になった。

Linux では [Agent パイププローブ](dotrec-agent-pipe-probe.fsx) で CLI 本体の `Program.SendTo` と Agent アダプターを組み合わせて確認した。プローブ自身の PID に対応する名前付きパイプに模擬サーバーを置いた。応答を返す試行では操作要求が開始から7 msで届き、1,000 msの期限を過ぎた1,160 msで CLI が応答を受け取ると `Sent` になった。要求を読んだ後にサーバーが応答を返さず切断する試行では、1,152 msで `MaybeSent` になった。応答を失うケースを `RunGraph.runState` に通すと、再試行を2回指定した状態でもクリック要求は1回、結果は `OutcomeUnknown` となり、再送は許可されなかった。診断用の `resolve` にはローカルの模擬応答を返した。操作を適用する Agent や UI はこの試験に含まれない。上記の隔離ビルドで再実行できる。

```bash
build="$candidate/cli/bin/Release/net8.0-windows"
dotnet fsi --reference:"$build/FSharp.SystemTextJson.dll" \
  --reference:"$build/dotrec-dsl.dll" \
  "$gauntlet/dotrec-agent-pipe-probe.fsx" "$build/dotrec.dll"
```

[Agent の接続・応答待ちを期限で制限する実験差分](dotrec-agent-pipe-budget-experiment.patch) は送信前の期限確認の上に適用する。`run-graph` が再探索用の残り時間を持つときだけ期限付きのパイプ通信を使う。[検証プローブ](dotrec-agent-pipe-budget-probe.fsx) では、接続先がない場合は300 msの予算で306 ms後に `NotSent "timeout"`、要求受領後に応答がない場合は500 msの予算で502 ms後に `MaybeSent "timeout"`、期限内の応答は `Sent` だった。CLI のビルドと Linux のローカルパイプで確認し、隔離コピーの `scripts/check.sh` は `ALL OK` だった。この試験のサーバーは模擬で、Windows の Agent 実機は未検証。送信開始後のタイムアウトは、受信側の操作が中断されたことを示さない。

同じプローブを `RunGraph.runState` に通し、初回の UIA 候補なしと Agent の `not found` を模擬した。再探索時に期限付き通信で操作要求が1回届き、応答がないまま1,000 msの期限を迎えて `MaybeSent "timeout"`、ワークフローは `OutcomeUnknown` で再送を許可しなかった。プログラムの経過時間は1,045 ms。UIA と初回の Agent 応答を模擬し、再探索時のパイプ通信は CLI 本体の実装を使った。

```bash
build="$candidate/cli/bin/Release/net8.0-windows"
dotnet fsi --reference:"$build/FSharp.SystemTextJson.dll" \
  --reference:"$build/dotrec-dsl.dll" \
  "$gauntlet/dotrec-agent-pipe-budget-probe.fsx" "$build/dotrec.dll"
```

同じ Agent 通信プローブを対象の DSL DLL と同じ SDK で実行ファイルにビルドし、Windows のヘッドレスセッションで再実行した。接続先なしは330 msで未送信、要求受領後の応答なしは495 msで送信結果不明、期限内の応答は6 msで送信済み。RunGraph 経由の応答なしも1,066 msで送信結果不明となり、再送しなかった。5条件すべて合格し、プローブ・CLI・DSL DLL の SHA-256 は配置元と一致した。パイプのサーバーは模擬で、Agent が実際に UI 操作を適用したかはこの試験の対象外。[Windows 実行ログ](evidence/dotrec-agent-pipe-budget-cd91a7.txt)

Agent 通信までの実験を別の隔離ディレクトリに作るには、`pad2py` のルートから次を実行する。再探索と UIA 期限管理だけを検証する場合は、上記の2パッチの手順を使う。

```bash
set -euo pipefail
dotrec_repo=../dotrec
gauntlet="$PWD/experiments/gauntlet"
candidate=$(mktemp -d)
git -C "$dotrec_repo" archive cfee4f7 | tar -x -C "$candidate"
for patch in dotrec-retry-candidate dotrec-dispatch-budget-prototype \
  dotrec-all-retry-budget-experiment dotrec-agent-dispatch-guard-experiment \
  dotrec-agent-pipe-budget-experiment; do
    git -C "$candidate" apply "$gauntlet/$patch.patch"
done
(cd "$candidate" && bash scripts/check.sh)
```

5パッチを新しい隔離コピーに順に適用し、変更対象の DSL・UIA・CLI ソース5ファイルが検証済みのビルド元と一致した。


[CLI 起動プローブ](dotrec-agent-pipe-cli-probe.fsx) は、通常の `dotrec run-graph --backends agent` を子プロセスで起動し、ローカルの模擬 Agent に接続する。初回のクリック要求は `NotSent "not found"`、2回目はサーバーが要求を受領して応答を保留する。Linux では CLI が終了コード1と `OutcomeUnknown` を返し、トレースで2回目が `MaybeSent "timeout"`、再送禁止、3回目のクリック要求なしと確認した。Windows のヘッドレスセッションでも同じ CLI を起動し、終了コード1、`OutcomeUnknown`、再探索の `MaybeSent "timeout"`、クリック要求が初回と再探索の2回だけだったことを確認した。コマンド起動から終了まで1,790 ms。プローブと CLI・DSL・UIA DLL は配置元のハッシュと一致した。[Windows 実行ログ](evidence/dotrec-agent-pipe-cli-523ebd.txt)

```bash
build="$candidate/cli/bin/Release/net8.0-windows"
dotnet fsi --reference:"$build/FSharp.SystemTextJson.dll" \
  --reference:"$build/dotrec-dsl.dll" \
  "$gauntlet/dotrec-agent-pipe-cli-probe.fsx" "$build/dotrec.dll"
```

Windows 用の実行ファイルは [プローブのプロジェクト](agent-pipe-budget-probe/AgentPipeBudgetProbe.fsproj) から作成できる。期限付き Agent 通信までの実験差分を重ねた `$candidate` を指定する。出力先と同じビルドの `dotrec.dll` を Windows の隔離ディレクトリへ転送し、`dotnet AgentPipeBudgetProbe.dll dotrec.dll` で実行する。プロジェクト版と FSI 版が同じソースで5条件を通過することを Linux で確認した。プロジェクト版を Windows の対話画面を使わずに実行した場合も5条件が通過し、プローブ・CLI・DSL と F# 依存 DLL のハッシュは配置元と一致した。[Windows 実行ログ](evidence/dotrec-agent-pipe-project-4b5b79.txt)

```bash
dotnet build "$gauntlet/agent-pipe-budget-probe/AgentPipeBudgetProbe.fsproj" -c Release \
  -p:DotrecRoot="$candidate" -o "$candidate/agent-pipe-probe"
cp "$candidate/cli/bin/Release/net8.0-windows/dotrec.dll" "$candidate/agent-pipe-probe/"
```
同じプロジェクトで通常の CLI 起動試験を行うには、`dotnet AgentPipeBudgetProbe.dll --cli-entry dotrec.dll` を使う。このモードは CLI を子プロセスとして起動するので、`dotnet` を PATH に入れ、同じビルドの CLI の `dotrec.runtimeconfig.json`、`dotrec.deps.json`、`dotrec-uia.dll`、`Interop.UIAutomationClient.dll` もプローブの出力先へコピーする。


統合プロジェクト版を Windows で起動し、通常モードの5条件と `--cli-entry` を同じビルドで検証した。6条件すべて合格し、プローブ・CLI・DSL・UIA DLL の SHA-256 は配置元と一致した。[統合プローブの Windows ログ](evidence/dotrec-agent-pipe-unified-bc06e4.txt)

実際の Agent を検証するため、Windows で .NET 8 の隔離 Gauntlet だけを `DOTNET_STARTUP_HOOKS` 経由で起動し、同じ実験 CLI を `--backends agent` で実行した。`InProcModel` で入力を確定し、通常試行は `InProcEdit` の初回で保存。3.2秒遅延の試行は候補なし20回の後に送信1回だった。いずれも `Yamada` の保存1件、誤操作0件をカウントで確認した。[実行ログ](evidence/dotrec-real-agent-f56d0a/run.txt) · [遅延試行のトレース](evidence/dotrec-real-agent-f56d0a/python-late.json)

[応答遅延フィクスチャ](dotrec-agent-delay-save-reply-fixture.patch) を隔離 Agent に適用し、受理済みの保存クリックの応答だけを約2.5秒遅らせた。3.2秒遅延の Gauntlet で、クリックは候補なし21回の後に1回受理され、`Yamada` を保存した。CLI は保存の約1.726秒後、応答待ちの途中で `MaybeSent "timeout"` と終了コード1を返した。再試行回数2の設定でも再送は許可されず、保存1件、誤操作0件だった。[実行ログ](evidence/dotrec-real-agent-late-reply-5c626d/run.txt) · [トレース](evidence/dotrec-real-agent-late-reply-5c626d/trace.json)

実機 Agent の試行は [検証スクリプト](check_agent_gauntlet.py) から再実行できる。`run_dotrec.py` と同じディレクトリに置き、Windows の対話セッションで実行する。Gauntlet は `dotnet build gauntlet/Gauntlet.csproj -f net8.0-windows -c Release -p:RuntimeIdentifier=win-x64 -p:PlatformTarget=x64` で用意する。`plain` と `late` は通常の .NET 8 Agent DLL と [通常試行の IR](evidence/dotrec-real-agent-f56d0a/agent-gauntlet.json) を、`reply-timeout` は応答遅延フィクスチャを適用した Agent DLL と [応答遅延試行の IR](evidence/dotrec-real-agent-late-reply-5c626d/agent-gauntlet.json) を使用する。出力先には新規ディレクトリを指定する。

```powershell
python check_agent_gauntlet.py dotnet.exe dotrec.dll Gauntlet.dll DotRec.Agent.dll agent-gauntlet.json agent-reply-results --mode reply-timeout
```

再実行スクリプトの3モードを Windows で実行した。通常・ボタン遅延は CLI 終了コード0、応答遅延は CLI 終了コード1で `MaybeSent "timeout"`。応答遅延では保存後約1.93秒で CLI が終了し、再送なし。全試行で保存1件、誤操作0件、スクリプトの終了コード0だった。[実行ログ](evidence/dotrec-real-agent-unified-90d852.txt)

同じ検証スクリプトに `--mode deadline` を追加した。通常の Agent DLL と通常試行の IR を使い、ボタンを9秒遅延させる。CLI が未送信で期限切れになった後、Agent の読み取り専用の照会で保存ボタンが現れるまで待ち、保存・誤操作0件を確認する。Windows では、保存ステップが4,015 msで `NotDispatched` になり、35回の探索はすべて未送信だった。CLI 終了の約4.24秒後に保存ボタンを読み取り専用の照会で確認し、保存・誤操作は0件だった。[実行ログ](evidence/dotrec-real-agent-deadline-c756b2/run.txt) · [トレース](evidence/dotrec-real-agent-deadline-c756b2/trace.json)

読み取り専用の照会で候補0件から1件への変化も確認した。再試行では保存ステップが4,007 msで `NotDispatched` になり、35回とも未送信だった。CLI 終了の3.70秒後には保存ボタンの候補が0件で、4.11秒後に1件見つかった。保存・誤操作は0件だった。[実行ログ](evidence/dotrec-real-agent-deadline-order-6de47a/run.txt) · [トレース](evidence/dotrec-real-agent-deadline-order-6de47a/trace.json)

追試では、ボタンを観測してから Gauntlet を1秒間動かし続け、観測の終了時刻を `observation_finished_at` に記録した。Windows で保存ステップは4,011 msで終了し、35回とも未送信。CLI 終了の4.31秒後にボタンが見つかり、さらに1.003秒観測しても保存・誤操作は0件だった。[実行ログ](evidence/dotrec-real-agent-deadline-observe-8f90a2/run.txt) · [トレース](evidence/dotrec-real-agent-deadline-observe-8f90a2/trace.json)

試作を隔離配置し、同じ `FirstOf` の IR で Windows 実機を検証した。[4秒遅延](evidence/dotrec-dispatch-budget-759d58ae/firstof/report.json) は再探索後、3,483 msで `Yamada` を1回保存した。[9秒遅延](evidence/dotrec-dispatch-budget-759d58ae/deadline/report.json) は14回の候補なしに続いて UIA が `NotSent "timeout"` を返し、5,033 msで保存0件のまま終了した。両試行とも誤操作0件。CLI・DSL DLL・UIA DLL・IR の SHA-256 はローカルと一致した。`score.py` は UIA の未送信 `timeout` を、前の試行もすべて候補なしで未送信だった場合に期限切れと判定する。

同じ隔離ビルドで9秒遅延を再実行し、`--observe-after-ms 5000` を指定した。保存操作は5,017 msで `NotDispatched` となり、dotrec の終了後も Gauntlet を5秒間起動した。9秒の出現予定時刻を過ぎた観測終了時点で保存・誤操作は0件だった。ボタンの出現そのものはこの試行では計測していない。ログの SHA-256 を照合し、入力の確定と期限切れを再採点した。[実行報告](evidence/dotrec-dispatch-budget-759d58ae/deadline-observed-137ae0/report.json)

次の実機追試用に [ボタン出現の計測パッチ](dotrec-button-appearance.patch) を用意した。dotrec の `cfee4f7` の隔離コピーに適用し、`dotnet build gauntlet -c Release` で net48 と net8.0-windows の両方をビルドした。遅延モードで保存ボタンのウィンドウハンドルが作成され、表示状態になった時点を `count.tsv.button-events.tsv` に記録する。新しいランナーは同じマシンの UTC で `dotrec_finished_at` を記録する。Windows 実機では、9秒遅延の試行が5,010 ms・16回の UIA 探索で `NotDispatched` になった。dotrec の終了を記録した約1.205秒後に `btnSave#1` が表示された。終了後5秒間の観測を終えても保存・誤操作は0件だった。入力、期限切れ、観測時間、ログのハッシュを再採点し、計測用 EXE のハッシュも配置元と照合した。[実行報告](evidence/dotrec-dispatch-budget-759d58ae/deadline-visible-2da410/report.json) · [ボタンの表示記録](evidence/dotrec-dispatch-budget-759d58ae/deadline-visible-2da410/count.tsv.button-events.tsv)

表示ログのハッシュも保存するランナーで再実行した。保存操作は5,009 msで `NotDispatched`、理由は `timeout`。再採点では `--min-observed-after-ms 5000 --require-post-replay-button --require-artifact-hashes` を含め、dotrec 終了後のボタン表示と保存・誤操作0件を確認した。[実行報告](evidence/dotrec-dispatch-budget-759d58ae/deadline-verified-b23cd1/report.json)

この実機試験後、ComboBox の期限判定を試作に追加した。dotrec の既存仕様 0075 に従い、送信点は項目の `SelectionItem.Select()`。展開前・展開後・選択直前に期限を確認し、選択前に期限が切れれば `NotSent "timeout"` を返す。展開に成功していれば後処理で折りたたむ。展開失敗と項目なしも既存どおり未送信として扱う。`combobox-selftest` は展開前の停止、展開後の停止、展開失敗、項目なし、選択成功を模擬する。

Windows の WpfOrderApp で、`cmbKind` を操作する S72 だけを切り出した IR を隔離 CLI から実行した。「通常」から「至急」への変更は `UiaPattern` の `ComboBox SelectionItem` で送信1回、`Confirmed`。存在しない項目は `NotDispatched`、選択は「通常」のままだった。両試行とも終了時に ComboBox が折りたたまれていた。実行した UIA DLL の SHA-256 は `16f112fe55e1ced25e7bd0285d6ba5508eb9ce9bb75e2b184755f8c18b69992f`。ログは `C:\dotrec\pad2py-gauntlet\candidate-a6ef0526938a4c55a65c5172182d79bd` の `combo.stdout.log`、`success.trace.json`、`missing.trace.json`。

[ComboBox 期限プローブ](dotrec-combobox-cutoff-probe.fsx) でも同じ DLL と WpfOrderApp を使用した。実際の UIA バックエンドを直接呼び、展開前、展開直後、選択直前の3か所で個別に期限切れを注入した。各試行で `NotSent "timeout"`、選択は「通常」、終了時は折りたたみ状態。Windows の SDK と DLL で FSharp.Core のバージョンが異なったため、実機では DLL と同じビルド環境でプローブを実行ファイルにした。同じ隔離ディレクトリの `cutoff.stdout.log` に結果を保存した。期限はコールバックで注入した値で、COM の待機が実時間の期限をまたぐ試験は別途必要。

同じプローブの `worker-timeout` では、実際に ComboBox を展開した直後にワーカーを止め、2,500 ms の待機タイマーを自然に満了させた。2,503 msで `NotSent "timeout"` が返った後、ワーカーを解放した。最終選択は「通常」のまま、ComboBox は折りたたまれた。ログは同じ隔離ディレクトリの `worker-timeout.stdout.log`。停止位置は検証用コールバックで、COM 呼び出しそのものの停止は注入していない。

`provider-timeout` では [遅延する WPF ComboBox](slow-combo.ps1) の `DropDownOpened` ハンドラーで UI スレッドを止めた。展開イベントは3,996 ms継続し、その途中で UIA バックエンドは2,572 msで `NotSent "timeout"` を返した。イベント終了後に折りたたまれ、選択は「通常」のまま。選択変更イベントも発生しなかった。2,500 ms の待機タイマーと実際の UIA 呼び出しを使用した隔離試験。[実行ログ](evidence/dotrec-combo-provider-timeout-4c05d0.txt)


同じ隔離 DLL を使った `provider-commit-timeout` では、`slow-combo.ps1` の第2引数に `selection` を渡して、項目選択後の `SelectionChanged` で UI スレッドを止めた。選択イベントは1回だけ発生し、3,994 ms継続した。その途中の2,559 msで UIA バックエンドは `MaybeSent "timeout"` を返した。イベント終了後の UIA 読み取りで「至急」が選択済みで、ComboBox は折りたたまれていた。この実機試験はバックエンドを直接呼び出した。期限後の再試行停止は上記の `deadline-capped` で検証した。[実行ログ](evidence/dotrec-combo-provider-commit-7163ae.txt)

選択前と選択後の実機試験は、対話型 Windows デスクトップで [検証スクリプト](combobox-provider-check.py) を使って再実行できる。Python から `pywinauto` を読み込めるようにする。依存パッケージを別ディレクトリに配置した場合は、モードの前に `--site-dir` で指定できる。`<probe-command>` には対象の UIA DLL と同じビルド環境で作成したプローブの起動コマンドを指定する。スクリプトがフィクスチャの PID と F# プローブのモードを末尾に追加する。

Linux で上記の隔離ソース `$candidate` からプローブをビルドする。出力ディレクトリを Windows の隔離ディレクトリへ一式コピーする。

```bash
dotnet build "$gauntlet/ComboCutoffProbe.fsproj" -c Release \
  -p:DotrecRoot="$candidate" -o "$candidate/combo-probe"
```

Windows ではコピー先の DLL を指定して実行する。

```powershell
python combobox-provider-check.py open slow-combo.ps1 dotnet C:\path\to\combo-probe\ComboCutoffProbe.dll
python combobox-provider-check.py selection slow-combo.ps1 dotnet C:\path\to\combo-probe\ComboCutoffProbe.dll
```

同じ隔離 DLL を使って検証スクリプトの両モードを Windows 実機で再実行し、両方が終了コード0だった。[再実行ログ](evidence/dotrec-combo-provider-check.txt)
新しいプロジェクトでビルドした `ComboCutoffProbe.dll` を、同じハッシュの UIA DLL と並べて Windows で起動した。両モードとも終了コード0で、選択前は未送信、選択開始後は送信結果不明となり、最終選択値と折りたたみ状態も従来の試行と一致した。[プロジェクト版の実行ログ](evidence/dotrec-combo-provider-project-f32e71.txt)

修正を検証する場合は、`RunGraph.selftest` で初回の解決結果を候補なし、次回を一意の候補にして、期限内に再探索し操作を1回だけ送ることを確かめる。候補なしが続く場合は期限で終了して送信0回、曖昧な場合も送信0回を確認する。Windows の UIA 単独経路での検証結果は [README.md の修正候補の実機試験](README.md#dotrec-修正候補の実機試験) を参照。
