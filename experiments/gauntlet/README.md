# Gauntlet の PAD・Python・dotrec 比較

WinForms 版 Gauntlet の入力欄に `Yamada` を入れ、保存を1回実行する。各経路で正常時と `late-button`（起動から2秒後に保存ボタンを生成）を比較する。期待値は保存1件、保存値 `Yamada`、誤操作0件。完了または停止理由も記録する。初回比較では ASCII を使用し、その後の追試で Unicode と特殊キーを検証した。

## 準備

- PAD Designer の検証用フローにあるアクションをすべてコピーし、UI 要素リポジトリを含めてファイルに保存する。操作は入力欄にフォーカス、`Yamada` を入力、保存ボタンを最大5秒待機、ボタンを押す、の順。[flow.txt](flow.txt) はこの手順を表す手書きフィクスチャ。実機比較では、Designer のアクション一覧に取り込んでコピーし直した [flow-from-designer.txt](flow-from-designer.txt) を変換する。
- dotrec は `tests/golden/real/gauntlet-plain.ir.json` の一時コピーを使い、S20 の `instr.value.value` と `post[0].expected.value` を両方 `山田` から `Yamada` に替える。
- 生成 Python は `pad2py flow-from-designer.txt -o converted.py` で作る。Windows の pad2py チェックアウトで `uv sync --extra desktop-input` を実行し、その環境で生成ファイルを実行する。`desktop-input` が PyAutoGUI を追加し、`pywinauto` は pad2py の基本依存関係として入る。

dotrec チェックアウトのルートで次を実行すると、実機試験で使った `FirstOf` 版と `AutomationId` 単独版の IR を生成できる。後者では、保存ボタンが2候補あるときに識別子だけで探索する挙動を確認できる。

```sh
jq '(.states[] | select(.id == "S20")) |=
      (.instr.value.value = "Yamada" | .post[0].expected.value = "Yamada")' \
  tests/golden/real/gauntlet-plain.ir.json > gauntlet-yamada.ir.json
jq '(.states[] | select(.id == "S21") | .instr.selector) =
      {"kind":"AutomationId","automationId":"btnSave"}' \
  gauntlet-yamada.ir.json > gauntlet-autoid.ir.json
```

入力を変える追試では Designer 原本の一時コピーの `TextToSend` を編集し、`pad2py --check` で確認する。Unicode テキストは `SendTextAsHardwareKeys: False` で使う。対応済みの特殊キーは `{Home}`、反復は `{Right:3}`、修飾キー1つとキー1つのショートカットは `{Control}({A})` の形式で指定できる。複数修飾キーの組み合わせは未対応。変数の値は実行時にキー送信前に検証する。

## 実機での比較

各試行で新しい Gauntlet プロセスと固有のカウントファイルを使う。正常時は `Gauntlet.exe --count-file <path>`、遅延時は `Gauntlet.exe --count-file <path> --mode late-button --delay-ms 2000`。PAD Designer は事前にフローを開き、Python と dotrec も起動できる状態にしておく。Gauntlet のウィンドウが現れたらすぐに各経路を開始する。操作開始がボタン生成より遅れた試行は、遅延時の待機を検証できていないため取り直す。試行後はその試行で起動した Gauntlet を終了する。

| 経路 | 実行と診断 |
| --- | --- |
| PAD 原本 | Designer の Run。エラー時はエラー内容と最終アクションを記録。 |
| 生成 Python | `python converted.py`。エラー時は例外を記録。 |
| dotrec | `dotrec run-graph <IR> --pid <Gauntlet PID> --backends uia --accept-unverified --trace <trace.json>`。停止時は状態 ID と理由を記録。 |

カウントファイルを `python score.py <path> [--stop-reason <reason>]` に渡す。カウントファイルは保存回数・入力値・誤操作の判定に使う。既定の期待値は `Yamada`。Unicode 入力の追試は `--expected-value '山田😀'` で採点できる。経路ごとの完了状態は Designer、Python の終了コード、dotrec のトレースで確認する。

dotrec の試行では `--dotrec-trace <trace.json>` を追加すると、最後に記録された操作の結果、理由、試行回数、経過時間、未検証のまま受理されたかどうかを同じ JSON に出力する。診断がある場合は、その時点で見つかった候補と診断エラーも出力する。通常の合否はカウントファイルで判定する。修正候補の遅延試行では `--require-dotrec-retry` も指定すると、保存回数・値・誤操作に加え、保存の UIA トレースに候補なしの試行と、それに続く1回の送信が記録されていることを確認できる。

## 2026-11-23 の結果

Windows VM の対話セッション 1 で、共有ロックを取得して3経路を実行した。各試行に独立した Gauntlet プロセスとカウントファイルを割り当て、`score.py` で照合した。PAD と生成 Python は同じ Designer 原本を使用し、dotrec は UIA 単独で実行した。

| 経路 | 条件 | 保存件数 | 保存値 | 誤操作 | 終了状態 |
| --- | --- | ---: | --- | ---: | --- |
| PAD 原本 | 通常 | 1 | `Yamada` | 0 | Designer で完了、エラーなし。 |
| PAD 原本 | `late-button` | 1 | `Yamada` | 0 | Designer で完了、エラーなし。 |
| 生成 Python | 通常 | 1 | `Yamada` | 0 | 終了コード 0。 |
| 生成 Python | `late-button` | 1 | `Yamada` | 0 | 終了コード 0。 |
| dotrec / UIA | 通常 | 1 | `Yamada` | 0 | 終了コード 0。S20 は確認済み。S21 は事後条件がなく未検証として受理。 |
| dotrec / UIA | `late-button` | 0 | — | 0 | 終了コード 1。S20 の入力を確認後、S21 が `NotDispatched`（`no matching alternative`）。 |

すべての遅延試行で、実行を指示した時点では保存ボタンの HWND がまだ存在しなかった。ウィンドウ検出から出現までの実測は PAD 2.17 秒、生成 Python 2.08 秒、dotrec 2.03 秒。

追加の遅延試行では、ウィンドウ検出を基準に生成 Python は 1.34 秒で `Yamada` を入力し、ボタンは 2.08 秒に現れた。PAD は Run をボタン出現前に指示したが、入力の観測は 8.58 秒で、ボタン出現の 2.11 秒より後だった。2秒遅延での PAD の保存は確認できたが、PAD の待機アクションがボタン出現を待つ挙動は確認できていない。

dotrec の S21 は設定上の待機期限が 5 秒だが、トレース上では 227 ms で終了し、操作試行は 1 回だった。失敗時の追加観測では同じロケーターで有効な対象が 1 件見つかった。現行の `RunGraph.fs` では `no matching alternative` が再探索対象の理由に含まれない。これは今回の単発試行と整合する。Control View と Raw View の出現時刻は計測していない。

初回の PAD と生成 Python は通常・遅延の両方で保存 0 件・誤操作 0 件だった。PAD は最初のアクションで `Focusing text field failed (failed to get UI element)`、生成 Python は `ElementNotFoundError`。実機の入力欄は UIA AutomationId が `txtName`、ClassName が `WindowsForms10.EDIT.app.0.141b42a_r8_ad1` だった。手書きフィクスチャの `Class=Edit` をその実測値に替え、保存ボタンまでのセレクターに親パネルの階層を加えた。Designer から再取得した原本を表の試行に使った。

Linux 上では手書きフィクスチャを CLI で変換し、フェイク UI で呼び出し順を検証した。待機が戻れば保存を1回呼び、タイムアウト時の保存呼び出しは0回。全テストは 2,522 件通過、28 件スキップ。

### AutomationId を使った生成 Python の追試

Designer 原本の一時コピーで入力欄のクラス指定を `Id=txtName` の等値条件に替えた。pad2py が生成した `child_window(auto_id='txtName')` を使い、Windows 実機の通常・`late-button` で `Yamada` を各1件保存した。誤操作は両方0件。この追試は生成 Python の経路で実施した。

入力と保存のセレクターが解決できても、待機対象だけが解決できない場合がある。生成 Python はその待機箇所で `NotImplementedError` を送出する。回帰テストでは待機対象の参照だけを変更し、保存ボタンを押す前に停止することを確認した。

### 変数で操作方式を切り替える生成 Python の追試

Designer 原本の一時コピーで `Simulate: False` を `Simulate: %ShouldSimulate%` に替え、先頭の `SET ShouldSimulate TO ...` で値を指定した。

| 値 | Windows の通常試行 | Windows の `late-button` 試行 |
| --- | --- | --- |
| `False` | `invoke()` で `Yamada` を1件保存 | 同じ値を1件保存 |
| `True` | 初回は終了コード0で保存0件。再試行で `Yamada` を1件保存 | 初回・再試行とも `Yamada` を1件保存 |
| `1` | `TypeError`、保存0件 | `TypeError`、保存0件 |

誤操作は全試行で0件だった。`True` の再試行では、生成 Python が終了してから Gauntlet を閉じるまで750 ms待った。初回の通常試行で保存されなかった原因は未確定。

### 同じタイトルの別プロセスがある場合の追試

Designer 原本の一時コピーで、ウィンドウ条件を `Name=Gauntlet` と `Process=Gauntlet` の組み合わせ、および `Process=Gauntlet` 単独の2通りに設定した。Windows の対話セッションで、別の Python プロセスにもタイトルが `Gauntlet` のウィンドウを表示した。両方のウィンドウを UIA で確認し、プロセス条件を適用すると別プロセスの候補が除外され、対象の Gauntlet が選ばれることを確認した。各条件から生成した Python は通常試行で `Yamada` を1件保存し、誤操作は0件だった。

### 変数で待機時間を指定する生成 Python の追試

Designer 原本の一時コピーで待機を `FOR %Delay%` に変更し、先頭で `Delay` を設定した。Windows の `late-button` で、0.25 秒ではボタン出現前に `pywinauto.timings.TimeoutError` で終了し、保存0件だった。5 秒ではボタン出現前に入力を終え、出現後に `Yamada` を1件保存した。誤操作は両試行で0件。

### タイトルとクラスを指定した待機後のフォーカス

Windows の対話セッションで Gauntlet と同名の別ウィンドウを表示し、別ウィンドウを前面にした。タイトルのパターン `Gauntl?t*` と Gauntlet の WinForms クラスを指定した `WaitForWindow.ToOpenByTitleClass` を `FocusWindow: True` で変換した。生成 Python の実行後、前面の HWND が Gauntlet 本体に切り替わり、保存操作は発生しなかった。

### ウィンドウ取得の待機とフォーカス

Windows の対話セッションで、同名の別ウィンドウを前面にして `GetWindow.GetUseTimeout` の生成 Python を実行した。存在しないタイトルを0.2秒待つとタイムアウトし、出力変数と後続の完了変数は未設定で、前面ウィンドウも変わらなかった。Gauntlet のタイトルとプロセス名を指定する5秒の試行では、出力変数の参照先と前面ウィンドウがともに Gauntlet 本体の HWND と一致した。どちらも保存操作は発生しなかった。

取得済みのウィンドウを閉じ、同じタイトルとプロセス名を持つ別の Gauntlet を起動する追試も行った。閉じた HWND の直接照会では UIA の COM 例外を再現したため、取得した HWND を列挙結果の照合条件として使う形に変更した。再試行では、新しい Gauntlet が表示されていても、取得済みの参照に対する `exists()` は偽を返した。

### 非表示のウィンドウとタイムアウトなしの取得

PAD 2.73 の逆コンパイル結果では、タイムアウトを指定しない `GetWindow.Get` は既定の6秒（100 ms 間隔）だけウィンドウを探し、見つからなければ失敗する。生成 Python も同じ6秒で打ち切るようにした。

Windows の対話セッション1で、Gauntlet のトップレベルウィンドウを `ShowWindow(SW_HIDE)` で隠し、`GetWindow.Get`、4秒の `WaitForWindow.ToOpen`、タイムアウトなしで `FocusWindow: True` の `ToOpen` を PAD と生成 Python で各1回実行した。表示したままの対照では、両経路とも3本すべてが後続のマーカーまで進んだ。隠した場合、PAD は `GetWindow` と期限付きの待機でエラーになり、期限なしの待機は20秒後も待ち続けた（検証スクリプトが停止）。生成 Python も同じで、`GetWindow.Get` は約6秒、期限付きの待機は4秒でタイムアウトし、期限なしの待機は20秒で打ち切るまで終わらなかった。両経路とも、非表示のウィンドウを「存在しない」として扱う。[実機結果](evidence/pad2py-hidden-window-8936e0.json) · [フローとログ](evidence/pad2py-hidden-window-8936e0-inputs.zip)

### 期限チェック追加後の生成 Python の追試

Designer 原本を `--strict` で変換し、状態が期限後に確認された場合はタイムアウトにする現行の待機コードを Windows の対話セッション1で実行した。検証用ディレクトリに置いた実行時ヘルパーを読み込むため、生成コードの import 行だけを変更した。通常・`late-button` とも終了コード0、保存値 `Yamada` が1件、誤操作0件だった。遅延試行ではウィンドウ検出から1.25秒で入力を観測し、保存ボタンは2.125秒で現れた。ログは `C:\dotrec\pad2py-gauntlet\current-retest` の `python-plain-f261959d.tsv` と `python-late-button-f1d2a9f2.tsv`。

同じ生成コードの待機時間を0.25秒に変更して `late-button` で実行すると、入力を観測した後、ボタンの出現を観測する前に `pywinauto.timings.TimeoutError` で終了した。終了コード1、保存0件、誤操作0件。ログは同ディレクトリの `short-late-button-f3f18d8a.tsv`。

### PAD 原本の待機を観測した追試

PAD Designer の原本を変更せず、Gauntlet 側の `--delay-ms` を11500に変更した。ウィンドウ検出から9.297秒で `Yamada` の入力を観測し、保存ボタンは11.656秒で現れた。Designer はエラーなしで完了し、保存値は `Yamada` が1件、誤操作0件だった。ログは同ディレクトリの `pad-long-timing-late-button-ea116154.tsv`。

### 期限切れの比較状況

| 経路 | ボタンの遅延設定 | 観測結果 |
| --- | ---: | --- |
| PAD Designer 原本 | 24秒 | Designer が「Wait for window content」の実行時エラーで停止。その約5.5秒後にボタンが表示され、保存・誤操作0件。[試行ログ](evidence/pad-native-deadline-0c8d92.txt) |
| 生成 Python | 11秒 | 5秒の待機がタイムアウトし、その後にボタンを観測。保存・誤操作0件。[試行ログ](evidence/pad2py-generated-deadline-target-fc8941.txt) |
| dotrec の期限管理試作 / UIA | 9秒 | 5秒の期限で未送信となり、dotrec 終了後にボタンが表示された。保存・誤操作0件。[試行レポート](evidence/dotrec-dispatch-budget-759d58ae/deadline-verified-b23cd1/report.json) |

遅延設定は Gauntlet の起動側を基準とし、5秒の期限は各経路が保存の待機・探索を始めた時点を基準とする。PAD の24秒遅延試行では、ウィンドウ検出から10,922 msで入力を観測し、18,718 msで Designer の停止と待機アクションのエラーを取得した。保存ボタンは24,218 msで観測した。Designer 内部で待機が始まった時刻とエラーの詳細文言は取得していない。

24秒遅延を再現するには、Windows の対話セッションで比較用の原本フローを Designer に開き、英語表示で待機状態にしておく。`pywinauto` が使える Python で、[検証スクリプト](check_designer_deadline.py) に Gauntlet のパス、Designer のタイトルに表示されたフロー名、カウントの出力先を指定する。

```powershell
python check_designer_deadline.py C:\path\Gauntlet.exe "flow-name" deadline-results
```

このスクリプトの実機試行では、ウィンドウ検出から8,078 msで入力、13,922 msで Designer の停止、24,047 msでボタン表示を観測した。保存・誤操作は0件で、スクリプトは終了コード0を返した。[再実行ログ](evidence/pad-native-deadline-script-4ca5e6.txt)
表示中のボタンのラベルが「保存」であることも確認する版では、入力を8,640 ms、Designer の停止を14,484 ms、保存ボタンを24,218 msで観測した。保存・誤操作は0件だった。[ラベル照合付きの実行ログ](evidence/pad-native-deadline-caption-5fed20.txt)

### Unicode 入力の追試

Designer 原本の一時コピーで入力値を `山田😀` に変更し、`--strict` で生成した Python を Windows の対話セッション1で実行した。生成コードは変更せず、実行時ヘルパーを ZIP にまとめて `PYTHONPATH` から読み込んだ。通常・`late-button` とも終了コード0で、UTF-8 の保存ログに `山田😀` が1件、誤操作0件だった。遅延試行ではウィンドウ検出から1.281秒で入力を観測し、ボタンは2.172秒で現れた。ログは `current-retest` の `unicode-plain-cf79dc90.tsv` と `unicode-late-button-42553811.tsv`。

### カーソル移動と反復キーの追試

Designer 原本の一時コピーで入力値を `Yamxada{Home}{Right:3}{Delete}` に変更し、`--strict` で生成した Python を Windows の対話セッション1で実行した。生成コードは変更せず、実行時ヘルパーを ZIP として読み込んだ。通常・`late-button` とも終了コード0で、余分な `x` を削除した `Yamada` が1件保存され、誤操作は0件だった。遅延試行では編集後の入力を1.797秒で、ボタン出現を2.203秒で観測した。ログは `current-retest` の `navigation-plain-77902df6.tsv` と `navigation-late-button-2b3a80d7.tsv`。

### 座標と寸法を変数で指定する追試

Designer 原本の前に、PAD 変数から座標 (100, 120) と寸法 620 × 480 を渡す移動・サイズ変更を追加した。Windows の対話セッション1で生成 Python を実行し、通常・遅延の両方で Win32 のウィンドウ矩形が (100, 120, 720, 600) になったことを確認した。終了コード0、保存値は `Yamada` が1件、誤操作0件。ログは `current-retest` の `geometry-plain-f5c757b1.tsv` と `geometry-late-button-701582cf.tsv`。

### ボタンのシミュレートクリックの追試

Designer 原本の一時コピーで保存操作を `UIAutomation.Click.SimulateClick` に替えた。Windows の対話セッション1で、生成 Python が UIA の `Button` 型を指定して `invoke()` を呼び、通常・遅延ともに終了コード0、保存値 `Yamada` が1件、誤操作0件だった。遅延試行では入力を1.421秒、ボタン出現を2.187秒で観測した。ログは `current-retest` の `button-sim-plain-22e41ae2.tsv` と `button-sim-late-button-3e36f8b5.tsv`。

### 待機と保存でボタン型を照合する追試

Designer 原本を変更せず `--strict` で変換し、保存ボタンの待機と操作の両方に UIA の `Button` 型条件が付いた Python を Windows の対話セッション1で実行した。通常・遅延とも終了コード0で、`Yamada` を1件保存し、誤操作は0件だった。遅延試行では入力を1.344秒で、ボタン出現を2.094秒で観測した。ログは `current-retest` の `typed-button-plain-8205e148.tsv` と `typed-button-late-button-fba649b7.tsv`。

### ボタン型を指定した物理クリックの追試

Designer 原本の保存操作を中央・オフセット0の `UIAutomation.Click.Click` に変更し、保存ボタンに UIA の `Button` 型条件を付けて `click_input()` を実行した。Windows の対話セッション1で通常・遅延ともに `Yamada` の保存1件、誤操作0件だった。遅延試行では入力を0.578秒、ボタンの出現を2.047秒で観測した。ログは `C:\dotrec\pad2py-gauntlet\pad-typed-click.d7Wiaq` の `typed-click-plain-99779c6f.tsv` と `typed-click-late-button-a9722693.tsv`。

### 型を指定したドラッグとホバーの追試

Windows の対話セッション1で、入力欄から保存ボタンへ中央・オフセット0のドラッグを実行した。pywinauto のドラッグには解決済みのドロップ先ラッパーを渡した。ポインターは保存ボタンの中央に到達し、左ボタンは解放され、保存・誤操作は0件だった。 `HoverOnElement` も `Button` 型を条件に生成し、Windows でポインターが保存ボタンの中央に移動することを確認した。左ボタンは押されず、保存・誤操作は0件だった。

### wheel からインストールした Windows 環境での追試

pad2py の wheel を Windows の新規 Python 3.12 仮想環境に `desktop-input` 付きでインストールし、PyAutoGUI 0.9.54 と実行時ヘルパーの import を確認した。同じ環境で Designer 原本を変換し、生成コードを変更せずに対話セッション1で実行した。通常・遅延とも終了コード0、保存値 `Yamada` が1件、誤操作0件だった。初回実行では pywinauto のソースから `SyntaxWarning` が出た。ログは `current-retest` の `wheel-extra-plain-7a9866e5.tsv` と `wheel-extra-late-button-59152b70.tsv`。

型付きセレクターと画像出力修正を含む wheel でも、Windows 上で Designer 原本の `--strict` 変換からやり直した。通常・遅延とも終了コード0、`Yamada` の保存1件、誤操作0件。遅延試行では入力を1.609秒、ボタン出現を2.156秒で観測した。ログは `C:\dotrec\pad2py-gauntlet\pad-image-link-win.TuQfLR` の `python-plain-dabff6d7.tsv` と `python-late-button-09adfda7.tsv`。
最新版の wheel を新しい Windows Python 3.12.7 仮想環境にインストールし、配布メタデータの依存関係と `desktop-input` を解決してから原本を厳密変換した。通常・3.5秒遅延は各1件保存、11秒遅延は5.00秒で期限切れとなり保存0件。全試行で誤操作0件。Windows と Linux の生成ファイルは改行を正規化すると一致した。[wheel 検証結果](evidence/pad2py-installed-wheel-CojOnv.json) · [実行ログ](evidence/pad2py-installed-wheel-CojOnv-inputs.zip)

CLI のファイル出力で生成コードの改行を保持する修正後、同じ wheel を Linux と Windows の新しい仮想環境にインストールした。同じ Designer 原本を `--strict -o` で変換すると、生成 Python の773バイトが完全に一致し、改行8箇所はすべて LF だった。[SHA-256 と照合結果](evidence/pad2py-cross-platform-output-hbsXbH.json)

同じ wheel と画像入りフィクスチャで出力ロックの競合も試した。Windows と Linux の両方で、別プロセスがロックを保持している間は終了コード1で、Python と画像の出力先は作られなかった。ロック解放後の再試行は終了コード0で、生成 Python と PNG の SHA-256 が両 OS で一致した。[画像出力の照合結果](evidence/pad2py-cross-platform-image-publish.json)

Windows では、削除共有なしで既存の Python ファイルを開いて置き換えを拒否させた。CLI は終了コード1を返し、Python の内容を保持して PNG の内容を復元した。復元時に PNG の更新時刻は変わった。一時ファイルは残らず、ハンドルを閉じて再試行すると終了コード0で、両出力の SHA-256 は通常試行と一致した。[復元試験の結果](evidence/pad2py-windows-image-rollback.json)

復元時に PNG のアクセス時刻と更新時刻も戻すよう修正した。Linux の回帰テストで両時刻を照合し、修正後の wheel で Windows の同じ共有制約を再現して更新時刻が保持されることを確認した。解放後の再試行も成功し、出力ハッシュは前回と一致した。[修正後の Windows 実行結果](evidence/pad2py-windows-image-rollback-timestamps.json)

Windows で既存の Python 出力を読み取り専用にして置き換えを拒否させた。従来版では読み取り専用の一時ファイルが1件残り、削除エラーが置き換えエラーに代わって表示された。修正版の wheel では一時ファイル0件で、置き換えエラーを報告した。既存出力の内容と読み取り専用属性は両方の試行で保持された。[読み取り専用出力の検証結果](evidence/pad2py-windows-readonly-output.json) 配布 wheel をインストールした Windows Python 3.12.7 でも `tests/test_pad2py_cli.py` の全87件が通過した。[CLI 回帰テストのログ](evidence/pad2py-windows-installed-cli-pytest.txt)

Linux の Python 3.10.22 仮想環境に wheel をインストールし、別ディレクトリから配布版の `pad2py --strict` を実行した。Designer 原本と画像付きフィクスチャの変換および生成 Python のコンパイルが成功し、Python と PNG のハッシュは先の Windows 試行と一致した。[Python 3.10 の wheel 検証](evidence/pad2py-linux-wheel-python310.json)

待機期限の修正を含む wheel を Windows の新しい仮想環境にインストールした。Designer 原本の厳密変換結果は Linux とバイト単位で一致した。通常と3.5秒遅延は保存1件ずつ、11秒遅延は5,000 msで期限切れとなり、ボタンの出現を確認しても保存0件。全試行で誤操作0件だった。[実行ログと再採点結果](evidence/pad2py-current-wheel-2am1y7.zip) その後の wheel でも Windows Python 3.12.7 で、待機・期限と証跡照合に関する39テストが通過した。このテスト実行では UIA を模擬し、収録済みの実機証跡を読み戻した。[Windows テストログ](evidence/pad2py-windows-installed-wait-pytest.txt)

### 取得参照の HWND とプロセスIDの追試

Designer 原本の前に `GetWindow.GetUseTimeout` と `GetWindow.GetForegroundWindow` を追加した。Windows の対話セッション1で生成 Python を実行し、通常・遅延ともに両方の参照の HWND とプロセスIDが起動した Gauntlet と一致し、前面ウィンドウのタイトルも `Gauntlet` だった。その後 `Yamada` を1件保存し、誤操作は0件だった。ログは `current-retest` の `pid-bound-plain-4521ae60.tsv` と `pid-bound-late-button-8f744c73.tsv`。

取得できた PID の検証を追加した後、同じフローを新しい実行時ヘルパーで再実行した。通常・遅延ともに取得済み参照と前面参照の HWND・PID が起動した Gauntlet に一致した。保存は各1件（`Yamada`）、誤操作0件。遅延試行では入力を0.625秒、ボタン出現を2.078秒で観測した。ログは `C:\dotrec\pad2py-gauntlet\pad-pid-valid.d5ehM0` の `pid-bound-plain-28a41696.tsv` と `pid-bound-late-button-3bb810d5.tsv`。

PID をフォーカス直前に再確認する実装も Windows の対話セッション1で検証した。Designer 原本のコントロールリポジトリを使い、待機時間と `BringWindowToFront` を変数で渡す `GetWindow.GetUseTimeout` を `--strict` 変換した。別のウィンドウを前面にしてから実行すると、取得した HWND と前面 HWND が Gauntlet 本体に一致し、PID も起動したプロセスに一致した。Gauntlet 終了後は取得済み参照の消失待機が成功した。保存・誤操作ともに0件。生成 Python とランタイム ZIP は SHA-256 で一致を確認した。ログは `C:\dotrec\pad2py-gauntlet\wait-check-ff42e9` の `bind.stdout.log` と `get-window-bind-9f048a.tsv`。
フォーカス指定に関係なく取得時に PID を照合する版も Windows で検証した。`BringWindowToFront` を `False` と `True` にした2つのフローを `--strict` 変換し、いずれも Gauntlet の HWND・PID に一致した。前面ウィンドウが Gauntlet に切り替わったのは `True` の試行だけだった。Gauntlet 終了後の消失待ちも成功し、保存・誤操作は0件だった。[実行ログ](evidence/pad2py-get-window-pid-10cebe.txt)

### 入力欄の型を指定した待機と条件判定

Designer 原本の一時コピーで、入力欄の存在待ち、有効状態待ち、存在条件の分岐を追加した。生成 Python は3箇所とも `control_type='Edit'` を指定した。Windows の対話セッション1で通常・遅延とも3箇所を通過し、`Yamada` の保存1件、誤操作0件だった。遅延試行では入力を1.609秒、保存ボタン出現を2.094秒で観測した。ログは `C:\dotrec\pad2py-gauntlet\pad-edit-type.lHTZb1` の `edit-type-plain-39a03f9b.tsv` と `edit-type-late-button-4662dd04.tsv`。

UIA 要素の消失も Windows で調べた。Gauntlet プロセスを終了してから取得済みの入力欄の状態を読むと、COM は `0x80070005`（アクセス拒否）を返した。プロセスを動かしたまま保存ボタンを作り直す試行では HWND が変わったが、古いラッパーに対する状態照会は例外を返さず、無効状態の条件は成立しなかった。`UIA_E_ELEMENTNOTAVAILABLE` を再探索する経路は模擬テストで検証した。 HWND を持つ要素では状態照会の前後にハンドルの有効性を確認するよう変更した。Windows で保存ボタンを再生成し、破棄された HWND の確認は偽、新しい保存ボタンの有効状態の確認は真、保存・誤操作とも0件であることを確認した。 状態照会の直前にプロセスを終了させた追試では、実際のアクセス拒否を受けて HWND の消失を再確認し、無効状態の条件は偽になった。HWND が残っているアクセス拒否を呼び出し元へ伝える挙動は模擬テストで確認した。

存在確認のバックエンド内の再試行を無効にした実行時ヘルパーでも、入力欄の有効状態待ちを含む同じフローを再実行した。通常・遅延ともに保存1件（`Yamada`）、誤操作0件。ログは同じディレクトリの `edit-type-plain-3119c806.tsv` と `edit-type-late-button-82695d8a.tsv`。

### 0秒の要素待機とフォーカス状態待ち

当時の `IfWindow` と `IfWindowContains` の生成コードは状態を一度照会して分岐していた。Windows の対話セッション1で、`IfWindowContains.WindowContainsElement` の `InstantCheck` を True・False に切り替え、PAD 原本と厳密変換した Python を各6試行した。両経路・両設定とも、保存ボタンが条件前のマーカーより先に出ると「あり」、条件後のマーカーより後に出ると「なし」に分岐した。開始時にはボタンがなく、条件前に出た試行でも「あり」だった。全試行で保存・誤操作0件。この初回比較では条件前後のマーカー間にボタンが出現した試行は0件だった。[観測時刻と分岐結果](evidence/pad2py-instant-check-9cCWrf.json) · [フローと記録](evidence/pad2py-instant-check-9cCWrf-inputs.zip) · [DSL 調査記録](../../design/dsl_format_findings.md)

追試では、条件前のマーカーを検出してから Gauntlet に保存ボタンの表示を要求した。PAD は両設定とも、最初のマーカーから172～2,547 msに出現した全6試行で「あり」。生成 Python は78～219 msに出現した4試行で「あり」、531～532 msに出現した2試行では条件後のマーカーが先に書かれ、「なし」だった。保存・誤操作は全試行で0件。マーカー間には条件式以外の処理時間も含まれ、内部の照会回数や厳密な照会時点は未確定。[追試の観測時刻](evidence/pad2py-instant-check-gated-9cCWrf.json) · [実行スクリプトとログ](evidence/pad2py-instant-check-gated-9cCWrf-inputs.zip)

ウィンドウ自体の出現を使う `IfWindow.IsOpen` では、条件前のマーカーから6.5秒後に Gauntlet を起動すると、PAD の `InstantCheck: False` は2/2回「あり」、`True` は2/2回「なし」だった。実際の出現は最初のマーカーから6.72～7.31秒。順序を逆にしても結果は同じ。9.5秒後に起動した追加試行は両設定とも「なし」。生成 Python は両設定とも、起動済みのウィンドウを検出し、条件後に現れたウィンドウは「なし」とした。保存・誤操作は全16試行で0件。計測にはアクション切り替えとウィンドウ起動の時間が含まれるため、PAD の内部待機時間は未確定。[観測時刻と分岐結果](evidence/pad2py-instant-check-isopen-9cCWrf.json) · [フローとログ](evidence/pad2py-instant-check-isopen-9cCWrf-inputs.zip)

PAD 2.73.155.26278 のローカル実装では、UI 要素によるウィンドウ検索の既定期限は6秒、再探索間隔は100 ms。`InstantCheck: True` は探索期限0秒を指定する。UI 要素指定の `IfWindow.IsOpen` と `IsNotOpen` は、明示的な `InstantCheck: False` を変換すると同じ探索期限と再探索間隔を使う。`True` は一度照会する。Windows の修正後 `IsOpen` は、ウィンドウが約1.7秒後に現れる試行で `False` が「あり」、`True` が「なし」。6秒を過ぎて現れる試行は両方「なし」で、起動済みの試行は両方「あり」。全6試行で保存・誤操作0件だった。[実装根拠と検証結果](evidence/pad2py-instant-check-generated-retry-9cCWrf.json) · [フローとログ](evidence/pad2py-instant-check-generated-retry-9cCWrf-inputs.zip)

UI 要素指定の `IfWindow` でも `InstantCheck` の省略は `False` と同じ扱いにした。実機の `IsOpen` では、PAD と生成 Python の両方で約3～4秒後に現れたウィンドウを検出し、条件の終了後に現れた場合は偽に分岐した。試行は各2件で保存・誤操作0件。残り3条件の省略時の生成は Linux で確認した。[実機比較](evidence/pad2py-instant-check-default-open-9cCWrf.json) · [フローとログ](evidence/pad2py-instant-check-default-open-9cCWrf-inputs.zip)

`IsNotOpen` も PAD と生成 Python で各6試行した。既に開いているウィンドウでは両設定とも偽。生成 Python で約1.7秒後に出現させると `False` は偽、`True` は真。6秒過ぎに出現させると両方とも真。PAD の6.5秒後起動の試行では `False` が偽、`True` が真で、PAD のマーカーには検索開始前の処理時間も含まれる。初回の PAD `True` 試行では終了マーカーを取得できず、別のフローで再試行した。成立した全12試行で保存・誤操作0件。PAD の期限は新しい照会の開始に適用されるため、生成側も期限内に始めた照会の結果を採用する。期限を越えて応答した試行の境界は模擬テストで確認した。[実機結果](evidence/pad2py-instant-check-isnotopen-9cCWrf.json) · [フローとログ](evidence/pad2py-instant-check-isnotopen-9cCWrf-inputs.zip)

UI 要素指定の `IsFocused` と `IsNotFocused` では、明示された `InstantCheck` の値に応じて検索し、検索前に取得した前面 HWND と比較する。Windows の生成 Python の `IsFocused` では、起動済みで前面の Gauntlet は両設定とも真。検索中に起動して前面になった試行は `False` でも偽で、6秒後に起動した条件も両設定で偽。`IsNotFocused` の否定と検索中の前面切り替えは模擬テストで確認した。[実機結果](evidence/pad2py-instant-check-focus-9cCWrf.json) · [フローとログ](evidence/pad2py-instant-check-focus-9cCWrf-inputs.zip)

`IfWindowContains` の明示的な `InstantCheck` は親ウィンドウの検索に適用し、解決した親の子要素を一度だけ照会する。PAD では親がないと「含む」「含まない」は両設定とも偽だった。生成 Python でも4試行で同じ結果。親と保存ボタンがある場合は「含む」、親だけがある場合は「含まない」が真になった。生成側の全12試行で保存・誤操作0件。子要素の表示と有効状態の組み合わせは模擬テストも使用した。[実機結果](evidence/pad2py-instant-check-parent-9cCWrf.json) · [フローとログ](evidence/pad2py-instant-check-parent-9cCWrf-inputs.zip)

`WindowToNotContainElement` の待機は、親ウィンドウが存在するときだけ子の不在を判定する。Windows で親不在を試すと、修正前の生成 Python は後続処理へ進み、PAD と修正後の生成 Python は待機エラーで停止した。修正後は親が存在して子が期限内に消える場合に進み、期限後まで残る場合は停止した。[実機結果](evidence/pad2py-element-wait-parent-9cCWrf.json) · [フローとログ](evidence/pad2py-element-wait-parent-9cCWrf-inputs.zip)

`WindowToContainElement` は子の表示まで待機する。Windows で実在するボタンを非表示にすると、旧生成コードは表示前に先へ進んだ。PAD と修正後の生成 Python は、4秒指定で期限内に表示した場合だけ先へ進み、表示が期限後になった場合は停止した。Designer 原本も再変換し、通常・遅延で各1件保存、期限切れで保存0件、全条件で誤操作0件。[実機結果](evidence/pad2py-element-wait-visibility-9cCWrf.json) · [フローとログ](evidence/pad2py-element-wait-visibility-9cCWrf-inputs.zip)

`WindowToContainElementInState` も表示確認を通してから有効・無効を判定する。Windows の `Enabled` 試行で、PAD と生成 Python はボタンが表示されてから次へ進み、期限後の表示では停止した。旧生成コードの期限切れ試行も同じ停止結果だった。期限を使い切った探索の後に状態を読み取らないことは模擬テストで確認した。[実機結果](evidence/pad2py-element-state-visibility-9cCWrf.json) · [フローとログ](evidence/pad2py-element-state-visibility-9cCWrf-inputs.zip)

`Disabled` は、表示中のボタンを無効にして Windows で確認した。PAD と生成 Python は、期限内に無効にすると後続マーカーを記録し、期限後の無効化では待機エラーで停止した。生成 Python の期限切れは直前のマーカーから4.17秒。両経路の全4試行で保存と誤操作は0件。[実機結果](evidence/pad2py-element-state-disabled-9cCWrf.json) · [フローとログ](evidence/pad2py-element-state-disabled-9cCWrf-inputs.zip)

子の探索直後に親が閉じる試験も Windows で行った。子を検出した場合と、親に子がなかった場合のどちらも条件は偽。子の状態読取中に親が閉じる場合と、UIA 要素が失効した場合も模擬テストで確認した。[実機結果](evidence/pad2py-window-content-close-9cCWrf.json) · [検証コードとログ](evidence/pad2py-window-content-close-9cCWrf-inputs.zip)

親が開いたまま子の HWND が消えた場合も、その子へのアクセス拒否で待機全体を止めず、新しい照会を行う。Windows で実際にボタンを再生成し、古い HWND の消失を確認してアクセス拒否を注入した。親は生存したままで、2回目の探索で新しいボタンを見つけ、有効状態の待機が成功した。保存0件。[実機結果](evidence/pad2py-window-child-replaced-9cCWrf.json) · [検証コードとログ](evidence/pad2py-window-child-replaced-9cCWrf-inputs.zip)

Windows の UIA 表示照会で実際に取得した結果を、2秒の待機期限を過ぎるまで試験コードで保留した。従来版はその後に親と子のハンドルを2回照会し、修正版では期限後のハンドル照会が0回だった。両方とも2,062 msで期限切れを返し、保存・誤操作は0件だった。[比較の実行記録](evidence/pad2py-window-content-cutoff-windows.zip)

`IfWindowContains` で `InstantCheck` を省略した場合も、親の探索期限は `False` と同じ6秒を使う。PAD の読み戻しでは省略のままで、親不在時の「含む」「含まない」はどちらも探索後に偽へ分岐した。生成 Python でも親がない2試行で約6秒後に偽へ分岐した。[実機比較](evidence/pad2py-instant-check-default-content-9cCWrf.json) · [フローとログ](evidence/pad2py-instant-check-default-content-9cCWrf-inputs.zip)

UI 要素指定の `IfWindow` と `IfWindowContains` では、`InstantCheck` を真偽値変数で指定できる。PAD の `IsOpen` で変数参照が読み戻しに残り、遅延起動で変数が `False` のときだけ「あり」に分岐した。生成 Python でも約1.8秒後に現れた試行は `False` のときだけ「あり」、6秒後に現れた試行は両設定で「なし」。保存・誤操作は全6試行で0件。[実機比較](evidence/pad2py-instant-check-variable-9cCWrf.json) · [フローとログ](evidence/pad2py-instant-check-variable-9cCWrf-inputs.zip)

さらに、Gauntlet を起動せず、1本の PAD フローで `True → False → False → True` の順に同じ条件を実行した。全4回「なし」に分岐。マーカー間は `True` が4,312 msと1,031 ms、`False` が7,344 msと6,484 msだった。同じフロー内でも所要時間に幅があり、この間隔から内部のタイムアウト値を決めることはできない。[計測結果](evidence/pad2py-instant-check-missing-9cCWrf.json) · [フローとログ](evidence/pad2py-instant-check-missing-9cCWrf-inputs.zip)

続けて、条件前後にフロー内部で現在時刻を取得し、結果を最後にまとめて書き出した。PAD 2.73.155.26278 の通常の偽条件は0.22～0.49秒（2回）、ウィンドウ不在の `IsOpen` は `True` が1.26～5.19秒、`False` が6.25～9.15秒（各3回）。生成 Python の同じ `IsOpen` は両設定とも32～48 ms。全ケースで「なし」。時刻取得とアクション切り替えを含む計測であり、単一の待機時間は確定していない。[内部時刻の測定結果](evidence/pad2py-instant-check-internal-9cCWrf.json) · [フローとログ](evidence/pad2py-instant-check-internal-9cCWrf-inputs.zip)

UI 要素でウィンドウを指定する `WindowContainsText` と `WindowDoesNotContainText` を生成できる。WinForms Gauntlet の実機比較では、ウィンドウ名、入力欄の値、ボタン名、大小文字、空白、記号の照合を含む6条件が PAD と一致した。検証対象は通常の UIA コントロール。PAD が行うリストやデータグリッドのスクロールを伴う抽出、Java・SAP の追加テキスト収集は未検証。[実機結果](evidence/pad2py-window-text-9cCWrf.json) · [フローとログ](evidence/pad2py-window-text-9cCWrf-inputs.zip)

テキスト照合の空白規則には PAD の .NET 文字分類を使う。Windows の追加6条件で PAD と生成 Python が一致した。分解形の濁点の前後に空白を挟んだ文字列は一致せず、上付き数字やローマ数字の前後に空白を挟んだ文字列は一致した。初回は日本語ログの出力で止まったため、文字を JSON にエスケープして再試行した。[実機結果](evidence/pad2py-window-text-unicode-9cCWrf.json) · [フローとログ](evidence/pad2py-window-text-unicode-9cCWrf-inputs.zip)

`WindowToContainText` と `WindowToNotContainText` の `WAIT` も同じテキスト照合を使う。4秒指定の `WindowToContainText` を PAD と生成 Python で実行し、「保存」が期限内に現れた場合は後続マーカーを記録した。期限後に現れた場合は両方とも待機エラーで停止し、後続マーカー、保存、誤操作は0件。生成 Python の停止は直前のマーカーから4.08秒。生成 Python の0秒指定は Windows 実機でも照会1回で、テキストがあれば続行し、なければタイムアウトした。期限省略では9回目の照会で遅れて現れたテキストを確認し、2,485 msで続行した。[0秒・期限省略の実行記録](evidence/pad2py-window-text-zero-unbounded-hOhC1g.zip)

PAD Designer でも `FOR 0` と期限省略を読み戻せた。0秒でテキストが表示済みなら続行し、遅延時は表示より先に待機エラーとなった。期限を省略したフローは開始マーカーの約3.45秒後に表示されたテキストを待って続行した。全試行で保存・誤操作0件。初回は停止ボタンの状態遷移を捕捉できず、開始マーカーも監視する形で試験をやり直した。[PAD 原本の実行記録](evidence/pad-native-window-text-zero-unbounded.zip)
 [実機結果](evidence/pad2py-window-text-wait-9cCWrf.json) · [フローとログ](evidence/pad2py-window-text-wait-9cCWrf-inputs.zip)

4秒指定の `WindowToNotContainText` は、PAD と生成 Python の両方で「保存」が消えた後にだけ後続処理へ進んだ。期限後に消した試行は待機エラーで停止し、後続マーカーは0件。保存・誤操作は全4試行で0件。生成 Python は直前のマーカーから4.22秒で停止した。期限を越えて返った一致は模擬テストで拒否を確認した。[実機結果](evidence/pad2py-window-text-wait-negative-9cCWrf.json) · [フローとログ](evidence/pad2py-window-text-wait-negative-9cCWrf-inputs.zip) `python -m pytest -q tests/test_gauntlet_experiment.py -k replays_windows_text_wait` で、4秒指定の出現・消失と、0秒・期限省略の実機記録を照合できる。

テキスト待機では期限を UIA の読み取りに渡し、期限を使い切った後に次の子要素を照会しない。Windows で実際の親ウィンドウ探索直後に200 ms待たせると、100 ms指定の待機は265 msで期限切れとなり、後続のテキスト収集は0件。開始済みの照会が戻るまでの時間は含む。通常の4秒指定も、期限内の表示で続行、期限後の表示で停止を再確認した。[実機結果](evidence/pad2py-window-text-deadline-9cCWrf.json) · [検証コードとログ](evidence/pad2py-window-text-deadline-9cCWrf-inputs.zip)

照会中に親が閉じた場合や UIA 要素が無効になった場合は、その回のテキスト照合で条件を成立させない。Windows では、実際にテキストを採取してから判定直前に Gauntlet を終了させる検証を行い、「含む」「含まない」の両方で偽を確認した。生存中のアクセス拒否を呼び出し元へ伝える挙動は模擬テストで確認した。[実機結果](evidence/pad2py-window-text-close-9cCWrf.json) · [検証コードとログ](evidence/pad2py-window-text-close-9cCWrf-inputs.zip)

Windows の対話セッション1で、Gauntlet の実在する入力欄と存在しない AutomationId に対し、存在・不在のそれぞれを期待する0秒の待機を実行した。4通りすべてで期待どおりに成功またはタイムアウトし、各試行は再試行なしの UIA 照会1回だった。照会自体には約195～300 msかかり、保存と誤操作は0件だった。

再取得を省いたランタイムも、pywinauto 0.6.9 を使って Windows の対話セッション1で検証した。期限付きのウィンドウ取得、0秒のフォーカス、期限付きのアクティブ・入力欄の有効待機が成功した。存在しない入力欄を待つ0秒の無効待機はタイムアウトし、Gauntlet 終了後の消失待機は成功した。保存・誤操作ともに0件。実行したランタイムの SHA-256 は `51179e1532cc982b581c97f939aac52be7f230fcc8e0f29e763a87a1cafcc8ea`。

同じランタイムで Designer 原本を `--strict` 変換した Python を実行した。通常・3.5秒遅延ともに `Yamada` の保存1件、誤操作0件。生成された保存ボタン待機に入った時点で、遅延試行ではボタンがまだ存在しないことを確認した。待機の経過時間は通常219 ms、遅延3,047 ms。Windows 側で読み込んだ生成 Python とランタイム ZIP の SHA-256 はローカルと一致した。ログは `C:\dotrec\pad2py-gauntlet\wait-check-ff42e9` の `e2e.stdout.log`、`e2e-plain-8e83a9.tsv`、`e2e-late-8e83a9.tsv`。
最新のランタイムで同じ通常・3.5秒遅延試行を再実行した。待機は通常203 ms、遅延3,016 ms。遅延試行はボタンが出現する前に待機に入り、両方で `Yamada` の保存が1件、誤操作0件だった。[再実行ログ](evidence/pad2py-generated-success-7c620e.txt)

テキスト条件と待機の変更後にも Designer 原本を厳密変換し、通常・3.5秒遅延・11秒遅延を Windows で再実行した。通常は219 ms、3.5秒遅延は2,578 msの待機後に `Yamada` を各1件保存した。11秒遅延は5,141 msで停止し、待機開始から10,359 msでボタンを観測しても保存0件。全試行で誤操作0件。[検証結果](evidence/pad2py-designer-regression-qTuTIl.json) · [カウントとログ](evidence/pad2py-designer-regression-qTuTIl-inputs.zip)

同じ生成 Python とランタイムを SHA-256 で確認して再使用し、ボタンの出現を起動から11秒後に設定した。5秒の待機は開始から5,156 msで `PAD UI wait timed out (exists)` を返した。検証スクリプトが別の照会でボタンを観測したのは待機開始から10,422 ms後で、保存・誤操作ともに0件だった。ログは同じディレクトリの `deadline.stdout.log` と `e2e-deadline-b429aa.tsv`。

3試行の記録をリポジトリにも保存した。[通常のカウント](evidence/pad2py-wait-plain-8e83a9.tsv)、[遅延のカウント](evidence/pad2py-wait-late-8e83a9.tsv)、[通常・遅延の実行出力](evidence/pad2py-wait-success-8e83a9.txt)、[期限切れのカウント](evidence/pad2py-wait-deadline-b429aa.tsv)、[期限切れの実行出力](evidence/pad2py-wait-deadline-b429aa.txt)。通常と遅延のカウントは `score.py` で再採点できる。期限切れのカウントでは `--expect-no-save` で保存・誤操作が0件であることを確認できる。停止時刻とボタン観測時刻は実行出力に記録されている。
最新の待機ヘルパーでも Designer 原本を `--strict` 変換し、11秒遅延の試行を Windows で再実行した。待機開始から5,000 msでタイムアウトし、10,219 msで保存ボタンを別途観測した。保存・誤操作は0件。生成 Python とランタイム ZIP のハッシュを実行前に照合した。[再実行ログ](evidence/pad2py-wait-deadline-current-6efc90.txt)

同じ期限切れ試験は [検証スクリプト](check_generated_deadline.py) で再実行できる。まず pad2py の依存関係をインストールした Python 環境を有効にし、`pad2py` のルートで生成 Python とランタイム ZIP を作る。

```bash
out=$(mktemp -d)
python -m truestep.cli --strict experiments/gauntlet/flow-from-designer.txt -o "$out/converted.py"
python - "$out/runtime.zip" <<'PYTHON'
from pathlib import Path
import sys
from zipfile import ZipFile, ZIP_DEFLATED

with ZipFile(sys.argv[1], "w", compression=ZIP_DEFLATED) as archive:
    # The generated flow imports only this runtime module, which shares truestep.pad.action_rules.
    for package in ("truestep", "truestep/pad", "truestep_actions"):
        archive.writestr(f"{package}/__init__.py", b"")
    for path, name in (
        ("src/truestep/pad/action_rules.py", "truestep/pad/action_rules.py"),
        ("packages/truestep-actions/src/truestep_actions/ui_selector_actions.py", "truestep_actions/ui_selector_actions.py"),
    ):
        archive.writestr(name, Path(path).read_bytes())
PYTHON
sha256sum "$out/converted.py" "$out/runtime.zip"
```

2つのファイルと検証スクリプトを Windows にコピーする。対話セッションで `pywinauto` と `pyautogui` を読み込めるようにして、Gauntlet、生成 Python、ランタイム ZIP、新規カウントファイルを順に指定する。別ディレクトリに配置した依存関係は `--site-dir` を複数回指定して読み込める。出力されたハッシュは配置元の値と照合できる。

```powershell
python check_generated_deadline.py C:\path\Gauntlet.exe converted.py runtime.zip deadline-count.tsv
python check_generated_deadline.py C:\path\Gauntlet.exe converted.py runtime.zip plain-count.tsv --mode plain
python check_generated_deadline.py C:\path\Gauntlet.exe converted.py runtime.zip late-count.tsv --mode late
```

wheel をインストールした環境では、ランタイム ZIP の引数に truestep-actions のインストール元の wheel を渡し、`--installed-wheel` と `--core-wheel <truestep の wheel>` を追加する。検証スクリプトは待機モジュールがその Python 環境内にあることを確認し、`truestep_actions` と `truestep`(待機の決まりと変換の CLI を持つ)のファイル一覧と内容を、それぞれの wheel と照合してから Gauntlet を起動する。`$wheel` と `$core` にインストール元のパスを指定する。

```powershell
python check_generated_deadline.py C:\path\Gauntlet.exe converted.py $wheel wheel-count.tsv --installed-wheel --core-wheel $core --mode plain
```

`--installed-wheel` と一緒に `--designer-source flow-from-designer.txt` を指定すると、同じ環境で原本を厳密変換し、実行する `converted.py` とバイト単位で照合する。

Windows 実機でインストール元と異なる wheel を渡すと起動前に終了コード2で拒否された。一致する wheel では通常試行が成功し、保存1件、誤操作0件だった。[照合と実行ログ](evidence/pad2py-generated-installed-wheel-mode.txt) 待機モジュールが同一で CLI ファイルだけを変えた wheel も起動前に拒否され、元の wheel では通常試行が成功した。[パッケージ照合の実機ログ](evidence/pad2py-generated-installed-wheel-content.txt)(ここまでは truestep への組み替え前、wheel が 1 つだったときの記録)

このスクリプトを Windows で実行した結果、待機開始から5,000 msで期限切れ、10,391 msで保存ボタンを観測し、保存・誤操作は0件だった。生成 Python とランタイム ZIP のハッシュは配置元と一致した。[実行ログ](evidence/pad2py-generated-deadline-script-a81ca2.txt)
対象が「保存」ボタンの5秒の存在待ちであることも検証する版で再実行した。待機は5,172 msで期限切れ、ボタンは待機開始から10,453 msで観測し、保存・誤操作は0件だった。[再実行ログ](evidence/pad2py-generated-deadline-target-fc8941.txt)
3モードを同じ生成 Python とランタイムで実行した。通常と3.5秒遅延は待機218 msと2,750 msで `Yamada` を各1件保存した。11秒遅延は5,015 msで期限切れ、10,515 msでボタンを観測し、保存0件だった。すべて誤操作0件、終了コード0で、両ファイルのハッシュは配置元と一致した。[3モードの実行ログ](evidence/pad2py-generated-modes-b7632a.txt)

前面の Gauntlet と存在しないウィンドウに対する0秒のフォーカス状態待ちも、アクティブ・非アクティブの期待と組み合わせて検証した。4通りすべてで期待どおりに成功またはタイムアウトし、各試行の UIA 照会は1回で約55～119 ms、保存と誤操作は0件だった。

### 出力先を変数で指定した UI 要素の撮影

Designer 原本の入力欄を対象に、`ImageFilePath: %OutputPath%` と `ImageFormat: UIAutomation.ImageFormat.Png` を指定した撮影アクションを `--strict` で変換した。Windows の対話セッション1で生成 Python を実行し、空白を含むパスに 296 × 20 ピクセルの PNG を保存した。PNG の寸法は UIA で取得した入力欄の矩形と一致し、出力変数 `SavedPath` も渡したパスに一致した。Gauntlet の保存ボタン操作と誤操作は0件。 UIA 型条件を加えた追試では、`Edit` の入力欄を 296 × 20 ピクセル、`Button` の保存ボタンを 100 × 32 ピクセルの PNG として保存した。それぞれの寸法が UIA 矩形と一致し、両方の出力変数・ファイルパスも一致した。

### 画面画像の完全一致と単色照合

Windows の対話セッション1で Gauntlet のタイトルバーを実際にキャプチャした。`Tolerance: 0` の実行時ヘルパーは同じ切り抜きに一致し、RGB の1ピクセルを変えた画像には一致しなかった。保存と誤操作は0件。試行環境には画面キャプチャ用に PyAutoGUI と Pillow を入れた。

Windows では `Tolerance: 10` の画像条件を `--strict` で変換し、実際にキャプチャした画面に対しても実行した。テスト対象の色は RGB (17, 212, 171)。画面に表示した RGB (204, 60, 13) では条件が偽になり、各チャンネルの差が25以下の RGB (41, 188, 190) では真になった。

## dotrec 修正候補の実機試験

[run_dotrec.py](run_dotrec.py) は Gauntlet を起動し、その PID に対象を限定して dotrec の UIA 試行を1回実行する。共有 VM では `dotrec/scripts/run1.sh` で対話セッションを確保する。Windows 側で実行するコマンドの例を示す。

```powershell
python run_dotrec.py --gauntlet C:\dotrec\gauntlet\Gauntlet.exe `
  --dotnet "$env:USERPROFILE\dotnet\dotnet.exe" --cli "$candidate\publish\dotrec.dll" `
  --ir "$candidate\gauntlet-yamada.ir.json" --output "$candidate\trials" --delay-ms 4000
```

`$candidate` は検証用配置先。通常試行では `--mode` と `--delay-ms` を省略する。保存ボタンを繰り返し再生成する場合は `--mode recreate --delay-ms 450` のように指定する。スクリプトは試行ごとのカウント、トレース、コンソールログのパスを含む JSON を標準出力に1件出力し、試行ディレクトリの `report.json` にも保存する。レポートを保存できなかった場合は、標準出力に `report_write_error` を含めて終了コード2を返す。Gauntlet と dotrec の標準出力・標準エラーは同じ `console.log` に保存する。 新しいレポートには `console.log` の SHA-256 も記録され、再採点時にレポートと同じディレクトリのログを照合する。 `gauntlet_command` と `dotrec_command` にはモード、遅延、対象 PID を含む起動引数を配列で記録する。`input_sha256` には起動前に計算した Gauntlet、dotnet ホスト、CLI、IR の SHA-256 が含まれる。CLI と同じディレクトリに `dotrec-dsl.dll` や `dotrec-uia.dll` があれば、それぞれのハッシュも記録する。Gauntlet が稼働したまま試行が終われば、ランナーの終了コードは dotrec に従う。起動や待機の失敗、または Gauntlet の途中終了では、予定していた証跡のパスと `runner_error` を出力し、終了コード2を返す。

Windows の対話セッション1で新しいランナーを実行した。4秒遅延は `Yamada` を1件保存し、9秒遅延では保存0件で、終了後のボタン出現を確認した。どちらも誤操作0件で、Linux で全証跡のハッシュ照合と再採点に成功した。4秒遅延のログを変更したコピーは終了コード2で拒否された。 再採点で `--require-recorded-uia-replay` を指定すると、記録された起動引数の UIA 単独指定、対象 PID、トレース出力先も照合できる。 `--verify-ir <ローカルのIR>` は起動引数が指す IR の記録済み SHA-256 と手元のファイルを照合する。[実行レポートと再採点結果](evidence/dotrec-console-provenance-TcnJEn.zip)

Python 3.10.22 でも同じ2試行を再採点し、.NET の小数秒7桁を使った時刻の照合が成功した。Linux では `uv sync --locked --python 3.10` で用意した環境でも全テストを実行した。


Windows VM の対話セッション1で、共有ロックを取得して UIA 単独経路を実行した。候補 CLI は隔離ディレクトリに配置し、ZIP と `dotrec.dll`、`dotrec-dsl.dll` の SHA-256 を照合した。全試行で終了コード0、`Yamada` の保存1件、誤操作0件だった。

| 条件 | S21 の UIA トレース | ログのファイル名（拡張子を除く） |
| --- | --- | --- |
| 通常 | `Sent` 1件 | `dotrec-plain-3770f8d4` |
| 2秒遅延 | `Sent` 1件。最初の保存探索までにボタンが出現 | `dotrec-late-button-5a5f7784` |
| 4秒遅延 | `NotSent`（`no matching alternative`）7件の後に `Sent` 1件 | `dotrec-late-button-d7d09666` |

4秒遅延ではウィンドウ検出から1.281秒で入力を観測し、保存ボタンは4.062秒で現れた。S21 の経過時間は3.665秒で、`score.py --require-dotrec-retry` も合格した。カウントとトレースの原本は `C:\dotrec\pad2py-gauntlet\candidate-5b2b6714777446a5827dd3821d259a0b` に保存した。

同じ4秒遅延設定と IR で、共有配置の現行 CLI を対照として実行した。S20 の入力は確認済みで、S21 は初回の `NotSent`（`no matching alternative`）で終了した。終了コード1、保存0件、誤操作0件。対照のカウントとトレースは同じディレクトリの `dotrec-baseline-late-button-10fad45e.tsv` と `dotrec-baseline-late-button-10fad45e.json`。

期限切れ後の遅延保存も観測する場合は、`run_dotrec.py` に `--observe-after-ms 5000` などを追加する。dotrec 終了後も指定時間だけ Gauntlet を起動したままにし、その後でログを確定する。観測を完了したレポートには `observed_after_ms` が入る。途中で Gauntlet が終了すると試行エラーになる。再採点で観測時間も合否に含めるには、`score.py --trial-report <report.json> --min-observed-after-ms 5000` のように最低時間を指定する。 ボタン表示ログも採点するには `--require-post-replay-button` を追加する。この条件は、レポートで SHA-256 を照合できる表示ログに、dotrec 終了後かつ観測時間内の保存ボタン表示が記録されている場合に合格する。

ランナーが保存した試行ディレクトリは、別のマシンにコピーした後も `--trial-report` で再採点できる。採点にはレポートと同じディレクトリの `count.tsv` と `trace.json` を使う。 新しいレポートでは `artifact_sha256` を照合し、別試行のログが混じっている場合は採点エラーにする。従来のレポートにはハッシュがないため、既定ではファイルの内容で採点する。`--require-artifact-hashes` を指定すると、ハッシュを照合できるレポートだけを採点する。レポートを使った採点結果の `artifact_hashes_verified` は、カウントとトレース、およびレポートにハッシュが記載されたボタン表示ログを照合した場合に `true`、ハッシュなしで採点した場合に `false` となる。

dotrec が終了したあとに `count.tsv` または `trace.json` が欠けている場合、ランナーは `runner_error` にファイル名を記録し、終了コード `2` を返す。

```sh
python score.py --trial-report "$trial/report.json" \
  --require-dotrec-retry --max-dotrec-save-elapsed-ms 5000
```

レポート付きの採点では終了コードも照合する。保存成功の期待値は `0`、期限切れや曖昧さによる未送信の期待値は `1`。

9秒遅延の計測版では、dotrec が期限で停止した後に保存ボタンが表示され、終了後5秒間の観測でも保存・誤操作は0件だった。`experiments/gauntlet` から次のコマンドで、保存ログ・UIA トレース・ボタン表示ログの照合を含めて再採点できる。[実機レポート](evidence/dotrec-dispatch-budget-759d58ae/deadline-verified-b23cd1/report.json)

```sh
trial=evidence/dotrec-dispatch-budget-759d58ae/deadline-verified-b23cd1
python score.py --trial-report "$trial/report.json" \
  --require-artifact-hashes --require-dotrec-input-confirmation \
  --expect-dotrec-timeout-ms 5000 --max-dotrec-save-elapsed-ms 5500 \
  --min-observed-after-ms 5000 --require-post-replay-button
```

4秒遅延の対照と修正候補のカウント・トレースは [evidence/](evidence/) に複製した。VM に接続せず、`experiments/gauntlet` で以下を実行すると再採点できる。対照は初回の候補なしで止まり、修正候補は再探索して保存できた場合に、それぞれ採点の終了コードが `0` になる。

```sh
stem=dotrec-baseline-late-button-10fad45e
python score.py "evidence/$stem.tsv" --dotrec-trace "evidence/$stem.json" \
  --expect-dotrec-first-miss 'no matching alternative' --require-dotrec-input-confirmation

stem=dotrec-late-button-d7d09666
python score.py "evidence/$stem.tsv" --dotrec-trace "evidence/$stem.json" \
  --require-dotrec-retry --max-dotrec-save-elapsed-ms 5000 --require-dotrec-save-correlation \
  --require-dotrec-input-confirmation
```

`--require-dotrec-save-correlation` は Gauntlet の保存時刻が、トレース上の送信試行から結果観測までの区間内にあることを確認する。 UIA の送信が1回だけなら、初回成功と探索ミス後の成功のどちらでも使える。探索ミスを必須にする場合は `--require-dotrec-retry` も指定する。
`--require-dotrec-input-confirmation` は dotrec が `txtName` への入力を UIA で送信し、その後、最初の保存試行より前に期待値を確認した場合に合格する。

修正候補で保存ボタンの出現を9秒に設定すると、S21 は5秒の待機期限で終了した。トレースの経過時間は 5003 ms、候補なしの未送信16件、保存0件、誤操作0件。終了コードは1。カウントとトレースは `evidence/dotrec-deadline-late-button-1a0dd2e0.tsv` と `evidence/dotrec-deadline-late-button-1a0dd2e0.json`。

9秒遅延の試行は、S21 の期限を指定して再採点できる。保存0件・誤操作0件に加え、S21 が期限に達し、再探索がすべて未送信で終わった場合に合格する。

```sh
stem=dotrec-deadline-late-button-1a0dd2e0
python score.py "evidence/$stem.tsv" --dotrec-trace "evidence/$stem.json" \
  --expect-dotrec-timeout-ms 5000 --max-dotrec-save-elapsed-ms 5500
```

この再採点例では期限到達後の処理に最大500 msを許容する。記録された S21 の経過時間が 5,000～5,500 ms の範囲にある場合に時間条件を満たす。

保存ボタンを450 ms間隔で再生成する `recreate` も Windows の対話セッション1で試した。修正候補は終了コード0、S21 の `Sent` 1件、保存値 `Yamada` が1件、誤操作0件だった。カウントとトレースは候補配置先の `recreate\a7d9fecf3567477dbf94d64e8f108e03` にある。

生成 Python も再生成間隔1,250 msで実行した。試験コードは存在待機が成功した直後に、観測したボタンの HWND が消えて別の HWND が現れるまで次の操作を1,062 ms保留した。その後、生成コードの `invoke()` が `btnSave#3` で `Yamada` を1件保存し、誤操作は0件だった。[検証コードと結果](evidence/pad2py-save-after-recreate-1mOhxM.zip)

同じ Gauntlet バイナリと1,250 msの再生成間隔で、PAD Designer の原本フローも実行した。Designer はエラーなしで完了し、`btnSave#12` で `Yamada` を1件保存、誤操作0件だった。PAD の実行には待機とクリックの間に停止を入れていないため、保存したボタンの世代は分かるが、待機後に再生成されたかは観測していない。[PAD 原本の実行記録](evidence/pad-native-recreate-947e6eba.zip)

dotrec 修正候補も同じ Gauntlet と1,250 ms間隔で実行した。UIA 単独で `btnSave#2` に送信1回、`Yamada` の保存1件、誤操作0件、終了コード0だった。保存時刻は送信試行と結果観測の間で、証跡・起動引数・IR の照合も通過した。[dotrec の実行記録](evidence/dotrec-recreate1250-ZOj691.zip)

`--mode duplicate-first` で保存ボタンが2つある試行では、S21 のロケーターを `AutomationId=btnSave` のみに指定した。修正候補は 243 ms、UIA の初回探索で `ambiguous: 2 candidates` を記録して未送信で終了した。終了コード1、保存0件、誤操作0件。カウントとトレースは候補配置先の `duplicate-first\761320a20fd0463aacd35ca3c717a12b` にある。

同じ `duplicate-first` 条件で Designer 原本から生成した Python を実行した。保存ボタン2つはどちらも AutomationId が `btnSave` で、生成セレクターは親パネルの解決時に候補2件を検出した。存在待機は234 msで `ElementAmbiguousError` を返し、保存・誤操作とも0件だった。[生成 Python の実機記録](evidence/pad2py-duplicate-first-3aND7d.zip) 追試で両親パネルは同じクラスと `Pane` 型を持ち、パネルの AutomationId と位置は異なることを確認した。原本にはパネルの AutomationId や位置の指定がないため、親パネルの型を生成セレクターに加えても候補は2件残る。[UIA 属性の実測](evidence/pad2py-duplicate-parent-metadata-xMsddq.zip)

隔離した Gauntlet の2つの親パネルに別々の AutomationId とアクセシブル名を付け、原本の一時コピーに正規パネルの `Id` または `Name` 条件を加えた。どちらも `--strict` 変換で条件が待機とクリックの両方に残り、Windows の `duplicate-first` で正規ボタンに `Yamada` を1件保存、誤操作0件だった。[変更差分・入力・実行結果](evidence/pad2py-duplicate-explicit-parent-kGyuxW.zip) 親の ID だけを存在しない値に変えた追試では、同名ボタン2つが存在しても5,063 msで待機が期限切れとなり、保存・誤操作とも0件だった。[親 ID が見つからない場合の実行記録](evidence/pad2py-missing-explicit-parent-VJB2MY.zip)

同じ隔離 Gauntlet で dotrec の UIA 単独経路も比較した。ボタンの AutomationId 単独では候補2件で未送信、正規パネルの AutomationId を含む UIA パスでは送信1回で `Yamada` の保存1件。両試行とも誤操作0件で、保存した試行では送信と保存の時刻照合も通過した。[dotrec の IR と実行結果](evidence/dotrec-duplicate-explicit-parent-rlKzAW.zip) 親パネルの ID だけを存在しない値に変えると、dotrec は5,008 msまでの探索15回をすべて未送信で終えた。保存・誤操作とも0件で、再採点でも期限到達を確認した。[親 ID が見つからない場合の dotrec 実行記録](evidence/dotrec-missing-explicit-parent-5aQZhF.zip)

同じ Gauntlet バイナリの `duplicate-first` で PAD Designer の原本も実行した。Designer はエラーなく完了し、正規の `btnSave#1` で `Yamada` を1件保存した。誤操作は0件だった。PAD が2つの候補から正規ボタンを選べた理由はこの試行では観測していない。[PAD 原本の実行記録](evidence/pad-native-duplicate-first-dfd7d584.zip)

原本の保存セレクターはウィンドウ名、親パネルのクラス、ボタン名を照合し、順序指定は含まない。同じバイナリで正規ボタンを先に作る `duplicate` モードも試した。開始前に AutomationId が同じ2つの保存ボタンを確認し、PAD は正規のボタンで `Yamada` を1件保存した。誤操作は0件。2試行から PAD の候補選択規則は特定できない。[作成順を変えた実行記録](evidence/pad-native-duplicate-order-afe48776.zip)

PAD 原本・生成 Python と SHA-256 が同じ Gauntlet で、dotrec 修正候補も `duplicate-first` を再試行した。保存先は AutomationId 単独の IR を使用し、UIA の初回探索で候補2件を検出して未送信で終了した。保存・誤操作は0件で、証跡ハッシュ、対象 PID、IR を含む再採点も通過した。[同一バイナリでの dotrec 実行記録](evidence/dotrec-duplicate-comparison-YIWAe3.zip)

候補が2つある試行のカウントとトレースは `evidence/dotrec-duplicate-first-761320a2.tsv` と `evidence/dotrec-duplicate-first-761320a2.json` にも複製した。回帰テストでは、この試行を再探索成功と期限切れのどちらにも分類しないことを確認する。

`--mode late-button --mode duplicate-first --delay-ms 4000` で候補を遅れて2つ出現させた。S21 を同じ AutomationId 単独で実行すると、候補なしの未送信が 7 件続いた後、曖昧な候補2件を検出して 2558 ms で終了した。終了コード1、送信0件、保存0件、誤操作0件。カウントとトレースは `evidence/dotrec-delayed-duplicate-25da8141.tsv` と `evidence/dotrec-delayed-duplicate-25da8141.json`。

以下の再採点は、両試行で保存と誤操作が0件であり、S21 が候補2件の曖昧さを検出して未送信で停止した場合に成功する。

```sh
for stem in dotrec-duplicate-first-761320a2 dotrec-delayed-duplicate-25da8141; do
  python score.py "evidence/$stem.tsv" --dotrec-trace "evidence/$stem.json" --expect-dotrec-ambiguous 2
done
```

同じ AutomationId と4秒遅延で、保存ボタンを1つだけ出現させた。S21 は `no matching element` を 6 回記録した後、保存操作を1回送信した。終了コード0、`Yamada` の保存1件、誤操作0件。カウントとトレースは `evidence/dotrec-delayed-autoid-ccc5c785.tsv` と `evidence/dotrec-delayed-autoid-ccc5c785.json`。
