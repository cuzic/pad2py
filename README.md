# truestep(旧 pad2py)

> 名前を truestep に変えて組み替えている途中です。README の書き直しは後で行います。下の説明は旧い名前のままの所があり、置き場所は次のように変わりました。
>
> | 旧 | 新 |
> |---|---|
> | `dump_daemon/pad_dsl`・`pad_expr`・`control_repository`・`pad_clipboard_syntax`・`rpa_ir` | `src/truestep/pad/`(`dsl`・`expr`・`control_repository`・`clipboard_syntax`・`rpa_ir`) |
> | `dump_daemon/uipath_dsl`・`uipath_expr`・`uipath_selector` | `src/truestep/uipath/`(`dsl`・`expr`・`selector`) |
> | `dump_daemon/pad_codegen`・`uipath_codegen` | `src/truestep/codegen/`(`pad`・`uipath`) |
> | `dump_daemon/pad2py_cli.py` | `src/truestep/cli.py`(`truestep codegen`。`pad2py` も別名として使える) |
> | `dump_daemon/pad_action_lib`・`pad_ui_helpers.py`・`uipath_ui_helpers.py` | `packages/truestep-actions/`(`truestep_actions`。生成コードが実行のときに使う) |
> | `dump_daemon/daemon.py` など制御 dump の道具 | `tools/capture/`(配布しない) |
>
> 本体の `truestep` の依存は lark と lxml だけで、Linux でも入ります。`src/truestep/flow/` はフローの IR(旧 flowir)の置き場所で、`truestep.codegen` はこれを import しません。

Power Automate Desktop (PAD) のフローを pywinauto / pyautogui ベースの Python スクリプトへ変換するための調査・設計・技術検証リポジトリ。

## 構成

- `research_notes/`, `reports/` — deep research による技術調査結果(フロー形式、アクションマッピング、セレクタ対応、トランスパイラ設計、画面状態IR、複数トレース統合、LLM活用方式)
- `design/` — アーキテクチャ設計・実機検証knowledge一式(下記「主要ドキュメント」参照)
- `dump_daemon/` — 制御dumpスクリプトのプロトタイプ実装。`pad_dsl_parser.py`/`pad_codegen.py`という単一ファイルだったものは、FCIS(Functional Core, Imperative Shell)的に疎結合・高凝集な4つのcoreパッケージへ分割済み
  - `pad_dsl/` — PADクリップボードDSLの字句・構文解析core(実データで検証済み)。`parse_dsl()`がSET/IF+ELSE IF+ELSE(ネスト対応)/LOOP(カウント・FOREACH・WHILE)/EXIT・NEXT LOOPを`indent`情報付きのフラットな`Record`列に変換し、`build_block_tree()`で`BlockNode`/`ConditionalNode`の木構造に組み立てる(`tokens`/`types`/`line_parser`/`block_tree`に内部分割)
  - `control_repository/` — UI要素リポジトリJSON(`# [ControlRepository]...`節、知見44)のパース。`pad_dsl`のテキスト解析とは完全独立のフォーマットで、`pad_dsl`の型に一切依存しない
  - `pad_codegen/` — ブロック木から Python ソースを生成する codegen core。`generate_python()`が唯一の公開エントリポイント(`context`=呼び出し1回分の外部情報、`render`=値・条件式の文字列化、`selectors`=UI要素リポジトリからのpywinautoセレクタ組み立て、`actions/`=`ActionRecord`/`WaitActionRecord`/`IfActionRecord`ごとのchain-of-responsibility型ディスパッチに内部分割)。未対応のアクションは架空のAPI呼び出しをでっち上げず`# TODO`コメントを出力する
  - `pad_action_lib/` — PAD Tier1(Text/DateTime/Variables/File/Folder/Compression/Cryptography)・Tier2(Database/Web/XML/Cmd/Clipboard)・Tier3(Excel/Word/PowerPoint/PDF)アクションの変換ロジック(FCIS的な純粋関数コア)。`pad_codegen/actions/`のaction_idディスパッチとは独立したレイヤーで、知見62〜72の実機DSLキャプチャで確認済みのaction_id/パラメータ名へ知見73で結線済み(`src/truestep/codegen/pad_coverage.py`で計測、82%)
  - `pad_expr/` — `SET ... TO`の複合式(知見53)をLarkで構文解析する実験的モジュール。演算子の優先順位・結合性が実機未検証のため、`pad_codegen`はまだこの構文木を使わずTODOコメントへ安全側に倒している
  - `uia_capture.py` / `screenshot.py` / `daemon.py` — UIAツリー走査・スクリーンショット・常駐HTTPデーモン
  - `raw_fallback.py` — comtypes経由のUIA3 Rawフォールバック
  - `trace_compare.py` — 複数トレース比較(ループ本体・ループ変数抽出)
  - `clipwire_client.py` — clipwire(対話的セッション内実行デーモン)のHTTPクライアント
  - `capture_coverage.py` / `codegen_coverage.py` — Tier1/2対象アクションの実機DSLキャプチャ網羅率・`pad_codegen`の分岐網羅率をそれぞれ計測するレポートツール(`uv run python3 -m truestep.codegen.pad_coverage`等で実行)
  - `pad2py_cli.py` — `parse_dsl()`→`build_block_tree()`→`generate_python()`を1コマンドで結ぶCLIエントリポイント(下記「CLIの使い方」参照)
  - `pad_ui_helpers.py` — PAD UI自動化のための pywinauto ヘルパー(G1/G2検証で実証済み)
  - `uipath_ui_helpers.py` — UiPath Studio UI自動化のための pywinauto ヘルパー(design/uipath_xaml_findings.md知見1〜12の調査で実証済み、将来のUiPath本格調査用)
  - `uipath_dsl/` — UiPath `.xaml`(WFアクティビティ木のXML)を構造化IRへ変換するパーサー core。`.xaml`はただのXMLなので`pad_dsl`のような2段階パース(トークン列→ブロック木)は不要で、`lxml`で直接XML木を`parse_workflow_file()`一発でIRへ変換する1段階構成(`types.py`=IRノード型定義、`xaml_tree.py`=ウォーカー本体)。design/uipath_transpiler_roadmap.md Phase 1で確定したv1スコープ(Sequence/Flowchartのみ・Processプロジェクトのみ)のTier1アクティビティ一式(Assign/If/ForEach/TryCatch/Switch/While/DoWhile/Break/Parallel/MessageBox/HttpClient/Excel Application Scope+Write Cell/Send Outlook Mail/Click/Invoke Workflow File/Append Line/Read Text File/Invoke Code/Set To Clipboard)に対応、未対応アクティビティ(Library呼び出し含む)は`UnknownActivityNode`へ架空の変換をでっち上げず素通しする(`pad_codegen`の`# TODO`方針を踏襲)。design/evidence/uipath_xaml_probe/の実機XAMLフィクスチャで検証済み(`tests/test_uipath_dsl.py`)
  - `uipath_expr/` — `uipath_dsl.types.VbExpr`の中身(`[...]`角括弧式のテキスト)をLarkで構文解析するモジュール(`pad_expr`のUiPath版、同じ設計方針——演算子の優先順位は公開VB.NET仕様(Microsoft Learn「Operator Precedence - Visual Basic」)に基づく、構文解析失敗時はテキストを失わずフォールバック)。`And`/`Or`/`Xor`の相対優先順位が公式仕様と逆だった実装バグを発見・修正済み(混在式の実機データが無く長らく未検出だった)。知見32・36で実機確認済みの構文(9演算子・型変換関数・比較演算子・三項`If`・文字列補間・ドット区切り静的メソッド呼び出し・配列/コレクションリテラル`{a,b,c}`等)を全てカバー、`uipath_dsl`とは意図的に疎結合(IRノードへの事前埋め込みはせず、利用側が`.text`を渡して呼ぶ想定)。`tests/test_uipath_expr.py`で検証済み
  - `uipath_codegen/` — `uipath_dsl`のIR→Pythonソースを生成する codegen core(`pad_codegen`のUiPath版)。単一ファイル用の`generate_python()`、`Invoke Workflow File`を実際に辿って複数`.xaml`を1モジュールへ結線する`generate_project_python()`、`project.json`の`"main"`フィールドからエントリポイントを自動発見する`generate_project_from_json()`(Processプロジェクト以外は`ValueError`で拒否)の3つが公開エントリポイント(`render.py`=式のPython文字列化、`uipath_expr`をその場で呼び出す)。制御フロー一式・単純な入出力系(MessageBox→`print()`/Append Line/Read Text File/Set To Clipboard→`pyperclip`)・Click(`uipath_selector`経由でセレクタ解決)・`Invoke Workflow File`(`generate_project_python()`経由時のみ関数呼び出しへ解決、単体`generate_python()`では`# TODO`)は実コード生成、インラインコード・ライブExcel/Outlook連携が未解決の活動は`# TODO`へ正直に倒す。`And`/`Or`/`Xor`→`&`/`|`/`^`変換(両オペランド括弧必須)・`Sequence`/`TryCatch`の`<Container.Variables>`を各スコープ先頭での初期化文(`Default`属性か`.NET`の型既定値)へ変換する処理も実装済み。`tests/test_uipath_codegen.py`で検証済み
  - `uipath_selector/` — UiPathのClassic Selector文字列(`<wnd .../><ctrl .../>`形式)をpywinautoの検索条件(`Desktop(backend="uia").window(...).child_window(...)`連鎖)へマッピングする。design/uipath_xaml_findings.md知見37(公式ドキュメント調査)に基づく属性「名前」対応の机上推定——`role`属性の「値」がUIAの`ControlType`語彙と一致する保証は無く、生成コードには常に`# WARNING`コメントを付す。マッピング不能な属性のみのセレクタは`# TODO`に倒す(でっち上げない)。`tests/test_uipath_selector.py`で検証済み
- `tests/` — GitHub Actions (windows-latest) 上で技術的な裏付けを検証するpytestスイート

## CLIの使い方

PADのデザイナーで変換したいアクション群を選択して**コピー**し、そのクリップボードテキストを`pad2py`コマンドに渡す(PADのフロー定義ファイルを直接読む機能ではない——理由は後述の「v1スコープ」参照)。

```bash
uv sync --all-groups

# クリップボードテキストをファイルに保存して変換
uv run pad2py flow_snippet.txt -o converted.py

# 標準入力・標準出力でパイプ処理(macOS/Linuxでクリップボードから直接流し込む例)
pbpaste | uv run pad2py > converted.py   # macOS
xclip -o -selection clipboard | uv run pad2py > converted.py   # Linux
```

変換できない構文・アクション(知見18-2の関数呼び出し条件等)は例外を送出し、変換できないアクション(UI要素セレクタが必要なもの等、下記「v1スコープ」参照)は出力中に`# TODO`コメントとして残る——いずれも、架空のPython APIをでっち上げて出力することは無い。

入力ファイルとパイプ経由の標準入力は UTF-8（BOM の有無を問わない）と BOM 付き UTF-16 に対応する。

変換漏れがある場合に出力を止めるには `uv run pad2py --strict flow_snippet.txt -o converted.py` を使う。変換器が残した TODO の内容と生成コード上の行番号を標準エラーに表示し、終了コード1を返す。 `--strict` は標準出力への変換でも埋め込み画像を検査する。

CI などで出力せず検査するには `uv run pad2py --check flow_snippet.txt` を使う。Python の構文、未変換の操作、埋め込み画像を検査する。成功時は何も出力せず終了コード0を返す。

### 画像条件を含む出力

`-o` でファイルに出力すると、PAD の埋め込み画像はスクリプトの隣の `images/` に保存される。生成スクリプトは起動時の作業ディレクトリにかかわらず、この画像を参照する。 出力先がシンボリックリンクの場合は、リンク先のスクリプトと同じディレクトリに画像を置く。 同じ画像ディレクトリに別プロセスが書き出している間は、出力を変更せずロックのエラーを返す。画面キャプチャには PyAutoGUI と Pillow が必要。Windows では `desktop-input` を指定すると PyAutoGUI が入り、Pillow は pad2py の基本依存に含まれる。

画像条件の `Tolerance: 0` は RGB の完全一致で確認する。許容差が正の場合、単色画像は RGB 各チャンネルの差で判定し、複数色の画像は OpenCV を使って近似照合する。後者を実行する環境には `opencv-python` も入れる。正の許容差と PAD の判定の対応は近似。

2026-11-23 に Windows の対話セッションで、別ディレクトリから生成スクリプトを実行し、テスト画像を表示した場合は条件が真、非表示にした場合は偽になることを確認した。

## UI要素セレクタについて(v1時点の状況)

PADのUI automationアクション(`Click UI element in window`等)は、DSLクリップボードテキスト上では`appmask['<表示名>']`というUI要素リポジトリへの名前参照でしか現れない(design/dsl_format_findings.md 知見38)。**1〜4個程度のアクションだけを個別にコピーした場合**、実際に自動化を動かすために必要なセレクタの実体はクリップボードに含まれず、PADデザイナーUI・ローカルキャッシュ・クラウド保存後のポータルのいずれからも取得できなかった(知見39・42・43)。

しかし知見44で判明した通り、**対象アクションを含む範囲を一括選択してコピーすると、クリップボードテキストの末尾にUI要素リポジトリ全体(`# [ControlRepository][PowerAutomateDesktop]`セクション)がJSONとして同梱される**。`pad_dsl_parser.py`の`parse_control_repository()`でこれをパースでき、`parse_dsl()`自身もこのセクションを自動的に読み飛ばすため、一括コピーしたテキストをそのまま`pad2py`に渡しても壊れない。**変換したいアクションは、単体ではなく周囲を含めてまとめてコピーすることを推奨する**(個別コピーだと今でもセレクタ無しのTODOになる)。

知見46で、一般的なアプリ内コントロール(メモ帳のテキスト編集領域)の`Attributes`配列の中身も実機確認できた(`Class`/`Name`/`Process`等、pywinautoの`class_name`/`title`等にほぼ1対1対応する語彙)。対象が別ウィンドウの子孫の場合は`appmask['<祖先>']['<対象>']`のように`['...']`セグメントが複数連なる(`UiElementRef.path`で保持)。

知見56で、この`Attributes`データから組み立てたpywinautoセレクタ(`Desktop(backend="uia").window(title=...).child_window(class_name=...)`)が実際に実機の対象要素を一意に特定できることを実行して確認した(1つの`ControlRepositoryEntry`自体が複数階層の内部チェーンを持つ場合——電卓のボタンで実例確認——は各階層をそれぞれ別の`.child_window(...)`として連ねる)。知見57で`GetWindow`(`UIAutomation.GetWindow.GetUseTimeout`)と`CloseWindow`(by instance/handle、`UIAutomation.CloseWindow.CloseByInstanceOrHandle`)の実機DSLを確認し、「window instance」がDSL上ただの裸の変数参照であることが判明した。知見58で`[ConditionAction]`カテゴリ最後の未検証項目「If image」(`UIAutomation.IfImage.ExistsOnScreen`)を確認し、知見44以来ずっと空だった`imgrepo`シンボルの初の実データと、角括弧リスト構文(`[imgrepo['...']]`)を発見した。知見59で`VariableTrailer`(知見55)最後の未検証項目「Slice構文」を確認し、Pythonのスライス構文`[start:end]`と字面上完全に一致することを確認した。知見60で、知見51のLOOP range確認と同じ実機実行による検証手法で、`[Index]`/Slice構文が**0始まり・終端排除というPythonと寸分違わぬ意味論**であることを決着させた。これを受けて`pad_codegen.py`は、一括コピーの入力に`# [ControlRepository][PowerAutomateDesktop]`セクションが含まれる場合、UI要素アクションの`# TODO`コメントに検証済みのセレクタ式を**提案として追記する**ようになった(`_build_pywinauto_selector_expr()`)。あくまで`# TODO`コメント内の提案であり、生成される実行コード自体を変えることは無い——リポジトリに情報が無い・使える属性が1つも無い場合は何も付け足さず、でっち上げたセレクタ文字列を埋め込むことは無い(詳細は知見56)。

Windows の対話セッションで、WinForms のボタンを切り替え、`WaitForWindowContent.WindowToContainElementInState` から生成した Python の有効・無効待機を確認した。両方向とも3秒の指定で完了した。有効化を待つ0.2秒の試行はタイムアウトし、後続の処理に進まなかった。UIA の照会時間を含む実測は約0.45秒だった。

## 主要ドキュメント

| ドキュメント | 内容 |
| --- | --- |
| [design/control_dump_tech_selection.md](design/control_dump_tech_selection.md) | 制御dumpスクリプトの技術選定・アーキテクチャ |
| [design/ci_verification_findings.md](design/ci_verification_findings.md) | GitHub Actions・実機GCP VM双方での検証知見(知見1〜11) |
| [design/dsl_format_findings.md](design/dsl_format_findings.md) | PADクリップボードDSLの実データによる文法確認(知見1〜138: SET/IF/LOOP系・ネスト構造・UI automationアクションのpywinauto/pyautoguiマッピング・複数出力のバグ修正・文字列エスケープのバグ修正・複数行コメント対応(実機検証済み)・SWITCH/CASE対応(実機検証で構造を訂正)・IN/NOT IN対応・UI要素セレクタの文字列フォーマット解明・Focus/Close window対応・WaitActionカテゴリ発見・ON ERRORブロックの実機検証(構造を訂正)・名前付きケース/複数アーム対応(パーサーバグを修正)・REPEAT ACTION対応・UI要素参照`appmask[...]`の発見(パーサーバグを修正)・PAD「Inspect UI elements」ピッカーで取得したUI要素のPublic Attributes完全一覧・BLOCK/ON BLOCK ERROR/NEXT ACTIONの実機検証とパーサー/codegen実装・THROW ERRORの実機検証・UI要素セレクタ取得の非2FA経路を全て潰し2FA解消が前提条件と確定・2FA承認後クラウド保存に成功するも個人MSAはPower Platformメーカーポータルにアクセス不可と判明(前提の訂正)・一括コピーでUI要素リポジトリJSON(実セレクタ)を発見(本プロジェクト最大の発見)・ネストしたBLOCKのON BLOCK ERRORインデント不一致を発見・UI要素参照の複数階層連結とふつうのコントロールのAttributes語彙を確認(パーサーバグを修正)・LABEL/GOTO(Go to label)の実機検証でON ERROR/ON BLOCK ERROR系の未検証項目を全て解消・IN/NOT IN演算子は標準Ifアクションには存在しないと実機確認・WaitActionカテゴリ(Wait for window)の`WAIT (...) FOR <秒数>`構文を発見しパーサーバグを修正(FOR句省略・ToCloseバリアントも確認)・LOOPのrangeは両端を含まない(Pythonのrange()と同じ終端排除セマンティクス)と実機確認し長年の誤った前提(`range(start, end+1, step)`)を修正・「Wait for window」とは別の新アクション「Wait for window content」(`WindowToContainElement`)を発見しコード変更無しで対応できることを確認・AND/OR/XOR/NOT複合条件と算術式(mod含む)の実機DSL表現を確認し、`SET ... TO`が複数トークンの右辺をサイレントに切り捨てていた重大なパーサーバグを`RawExpr`型で修正・`[ConditionAction]`カテゴリ(「If window」等)が`WAIT (...)`と同じ丸括弧構文を条件式に使うと発見し`IfRecord`への誤パースを`IfActionRecord`型で修正・変数のドット付きプロパティアクセス(`VariableTrailer`、例: `InnerVar.SomeProperty`)が`EnumRef`に誤分類され文字列リテラルへすり替わる重大なバグを発見しEnumRef判定を3セグメント以上に限定して修正・「If service」が`UIAutomation.*`とは別の`Services.*`名前空間を使うと確認・「Wait for service」(`Services.WaitForService.Started`)も同じ名前空間でコード変更無しに対応できることを確認・「Wait for window to」の残り2選択肢(Become focused/Lose focus)を確認し`[WaitAction]`カテゴリのWaitForWindowActionファミリーを完全制覇・知見46のAttributes(Class/Name)から組み立てたpywinautoセレクタが実機で対象要素を一意に特定できることを実証し、`generate_python()`がTODOコメントに検証済みセレクタ提案を付記できるようにまで・`codegen_coverage.py`の開発過程で実機再検証し、`ON ERROR`/`ON BLOCK ERROR`のインデント規則に知見34/36とは別のもう一方の形(ヘッダーが保護対象より1段深い)が実在すると判明した、木構造破壊バグの修正・UIAutomationによるPADデザイナー自動操作を確立しTier1/2系アクション(Text/Variables等)の実機DSLキャプチャに着手・汎用バッチ自動化で一括14アクションを実機キャプチャし既存の汎用`ActionRecord`パーサーで無修正対応できることを確認・DateTime/Folder/Clipboard系9件をキャプチャし`SubstractDate`のtypoがそのまま直列化されると確認・`Sensitive`扱いの引数(暗号化キー等)が`$'''...'''`とは別の`P'<DPAPI暗号化Base64>'`構文で直列化されると発見・Variables.List系10件・DataTable系17件をバッチキャプチャし`[Mutable]`な引数のみで出力束縛`=>`を持たないアクションが多数存在すると確認・Text/Variables残り11件をキャプチャし「ダイアログが閉じ残る」自動化上のバグと第3の空文字列構文(バックティック)を発見・Folderモジュール残り9件をキャプチャしモジュール完了・Fileモジュール14件をキャプチャし検索語の類似による誤検出と挿入位置残留の問題を発見・File残り2件・Cryptography全8件・Database一部をキャプチャし名前の曖昧一致による別モジュール誤検出を発見・Database/Compression/Web/XML計15件を事前UIプローブと完全一致優先の自動化修正で一度に成功・Cmdモジュール全5件をキャプチャしTier1/2対象116件の実機DSLキャプチャが完了(100%)・decompileベースの推定実装`pad_action_lib`を実機確認済みのaction_id/パラメータ名へ結線し`pad_codegen.py`のカバレッジを31%→80%へ引き上げ・知見72で発見した3つのパーサー未対応構文のうち空のバックティック文字列と空の`{ }`配列リテラルをパーサーに実装しカバレッジを80%→82%へ引き上げ(VM実機操作無しで完結)・`IfFunctionRecord`(Contains/NotContains/IsEmpty/IsNotEmpty)を実機確認し結線、PADデザイナーのアクションリストがクリップボードのペースト(Ctrl+V)を書き込み経路として受け付けることを発見しRDP不要の新しい実機検証手法を確立・ユーザー提案でRobin.Engine.dll等を再デコンパイルし、action_id構築の一般式(AssemblyTitle.Action.Id[.セレクタ名])をText.Trimで実証・Robin.Core.dll等も追加デコンパイルして式をソースレベルで完全裏付けしPADデザイナー自身のUI要素(AutomationId)からも同じ値を確認したが、それでもクリップボードのペースト取り込みが拒否するという矛盾が残り持ち越し・ユーザー提案(VKのsend key)で検索結果への`.set_focus()`+`{ENTER}`キーボード追加が実際にアクションを追加できると発見し、ペースト取り込みの矛盾を実質解消して`Pdf.ExtractTextFromPDF`を`pad_codegen`に結線・同じ技法でPDFモジュール残り4アクション(ExtractImagesFromPDF/ExtractTablesFromPDF/ExtractPages/MergeFiles)のaction_idも確認し結線、PDFモジュール5アクション全件が完了・検索結果TreeItemのAutomationIdを1件ずつでなく検索語1つで一括読み取りする、さらに安価な確認手法を発見しExcel/Word/PowerPointモジュール全体のaction_idカタログを一括確認、Excelモジュール14アクション全件を`pad_codegen`に結線・同じaction_id確認をもとにWord(5関数)・PowerPoint(7関数)も結線し、PDF/Excel/Word/PowerPointのTier3スコープ内アクション全件のcodegen結線が完了・「Run」ボタンを`.invoke()`で呼ぶだけでRDP接続無しでも実際にフローを実行できるという新手法を発見し、これを使ってpad_exprの演算子優先順位(OR<XOR<AND<NOT<比較<算術)を実機確認、SET複合式を実際のPython式に変換するよう結線・知見57の「window instance」も単なる変数参照として扱えると気づき`UIAutomation.GetWindow.GetUseTimeout`を実コード化、続けて消費側の`UIAutomation.CloseWindow.CloseByInstanceOrHandle`も結線し`GetWindow`→変数→`CloseWindow`の一連の流れが完結・Tier3アクションの設定ダイアログへの値書き込みを試みたが依然RDPが必要と再確認、副産物として固まったダイアログをハング無しに閉じるWindowPattern.Close()を発見・`/`は常にPythonの`/`と一致、`mod`はPythonの`%`ではなく符号が被除数と一致するmath.fmod()と一致すると実機確認し、SET複合式の値の意味論に関する未解決課題を全て解消・CSVヘッダー無し時の既定列名が"Column#1"等(#付き)だと実機確認し、File/Variablesの該当4アクションを結線・SubtractLists/FindCommonListItemsが使う比較エンジンが文字列は大文字小文字区別・数値文字列と数値は型をまたいで等価と実機確認し結線・型混在の+(数値+文字列)は両辺が数値なら加算、そうでなければ文字列結合と実機確認し専用ヘルパーexpr_runtime.pad_add()に結線、pad_exprの演算子優先順位・値の意味論が全て解決・ON ERROR構文はペースト経由での新規作成が原則不可能(読み取り専用)と3段階の切り分け実験で確定、Tier3ダイアログ設定(知見82)と同じRDP必要カテゴリへ再分類、副産物として「未保存の変更」確認ダイアログがトップレベルウィンドウでなくデザイナー自身の埋め込みオーバーレイだと判明し`.invoke()`で確実に閉じられることを発見・IF/SETの=/<>演算子も同じ比較エンジンと同じ型変換規則(数値文字列と数値は型をまたいで等価)に従うと実機確認し`expr_runtime.pad_equal()`に統一結線、知見85の留保事項を解消・FindOrReplaceInDataTable.FindItemInDataTableEverywhereの出力契約(行,列のペアのリスト)をTier1アクションの組み合わせだけでRDP不要で実機確認し結線・decompile(ilspycmd)とRun実行検証を組み合わせてFilterDataTableのFilterParametersスキーマ(COLUMN/OPERATOR/VALUE/RULE列)を特定し結線・同じ手法でJoinDataTableのJoinParametersスキーマ("COLUMN 1"/OPERATOR/"COLUMN 2"列)も特定し、Inner/Left/Full全3種を実機確認して結線——A節のDataTableスキーマ未確認ブロッカーを両方解消・GenerateDataTableFromCSVのReadFieldsAsText: Falseが数値らしきフィールドを実際の数値型に変換する(先頭ゼロ消失)と実機確認し結線・TrimFieldsが単純な前後空白除去と実機確認し、従来値を読み取らず無視していたCSV読み込み系2アクションに結線・Web.*のUserAgent/FollowRedirectionが同種のサイレントな無視バグだったと既存フィクスチャの再点検(VM不要)で発見し修正・全フィクスチャとcodegen分岐を機械的に突き合わせ、InvokeSoapServiceの3パラメータ欠落とFolder.GetFiles/GetSubfoldersのSortBy2/3ゲート漏れを追加発見・修正・decompileでEncodeRequestBody(HttpUtility.UrlEncode相当)を解明し結線、副産物としてClearCookiesがフロー全体で共有される永続Cookieジャーだと確定・JoinDataTableの順序比較演算子が数値変換せず文字列の辞書順で比較すると実機確認し、知見91で実装していた数値変換バグを発見・修正・FilterDataTableのEqual型不一致挙動(型が食い違えば常に不一致)・RULE: Orのグループ分割ロジックも実機確認し知見90の留保事項を全て解消・CSVの小数/負数/指数表記変換を実機確認し、指数表記の整数値が小数点付き("100.0")で誤表示されるバグを発見・修正・+/=演算子の数値文字列判定が指数表記を含まない(CSV読み込み系とは別規則)と実機確認し、pad_add/pad_equalが指数表記を誤って数値扱いしていたバグを修正・桁区切りコンマ("1,000")は数値として認識されると実機確認し、知見101の修正が生んだコンマ非対応の回帰バグを即座に発見・修正・CSV読み込みサブシステムも桁区切りコンマを数値認識すると確認し_csv_as_number()の同種の見逃しを修正・前後の空白/明示的な+符号/先頭ゼロ省略の小数も数値として認識されると実機確認し_NUMERIC_STRING_REの見逃しを修正・XORの数値オペランドはPAD自身が静的検証エラーにすると確認して知見81の持ち越し課題を解消、副産物として+演算子がBooleanリテラルを数値扱いしないバグを発見・修正・ヘッダー行もTrimFields対象になると実機確認し知見93の留保事項を解消・NotEqualの型不一致挙動も実機確認し知見98の鏡像が正しいと確定・IncreaseVariable/DecreaseVariableの加減算方向を実機確認し既存実装が正しいと確定・Compression.ZipFiles/UnzipFilesのパスワード省略ケースを合成DSLで実行確認し既存実装が正しいと確定・UIAutomation.Click.Clickの「Start Button」特殊擬似セレクタをWinキー押下へ結線・Cryptography.*の鍵省略(DPAPI以外)ケースを合成DSLで実行確認し6件を新規結線・decompile+リフレクションでDPAPI保護値(P'<base64>')自体の復号entropy定数を特定し実際の復号に成功、恒久的に非対応ではなく元のWindowsユーザー自身の実行時のみ対応可能と判明・GetWindowの他モード/ByInstanceOrHandle系の選別子確認を試みたが依然RDP必要と再確認・Folder.GetSpecialFolderがWindows実行環境では常にクラッシュする潜在バグを発見・修正・AddSequentialSuffixの命名規則が推測していた"(1)"開始ではなく"(2)"開始だったとリフレクション直接呼び出しで確認・修正・DateTime.GetCurrentDateTimeのWindowsタイムゾーンモードをPAD自身の埋め込み対応表のdecompileで解決・UIAutomation.GetWindowの他モード(Get/GetForegroundWindow)をdecompileされたUseName()呼び出しの直接読み取りで解決・同じ手法をCloseWindow/FocusWindowにも適用しGetWindowと同じ3セレクタ構造の未結線分を解決・MoveWindow/ResizeWindow/SetWindowStateにも同じ構造を発見、その過程でpywinautoにmove_window()メソッド自体が無いという既存の出荷済みコードのバグを発見・修正・完全に未結線だったUIAutomation.SetWindowVisibility(Windowsカテゴリ7アクション目)を発見・結線・同じ手法を条件式アクションUIAutomation.IfWindowにも適用し未結線の兄弟セレクタ8個を解決・同じ手法をVariables.Actions.dllにも適用しGenerateRandomNumberの兄弟セレクタListOfRandomNumbersを発見・結線・FindOrReplaceInDataTableの安全な兄弟セレクタ2つを結線・AddRowToDataTableのRowToAddが実はListで既存実装がクラッシュする潜在バグを発見し、Tier1アクションのみでDataTableを組み立てる手法がPythonポート経由では未検証だったと確定・FilterDataTable/JoinDataTableのpad_codegen→pad_action_lib end-to-end実行テストを初めて追加しパイプライン全体の健全性を確認・ModifyDataTableItemのColumnNameOrIndexも実機では列名/列インデックス両対応だが、知見123と同じIsZeroBased未確認を理由に数値入力を明示的エラーにするガードがpad_action_lib側に無かったサイレントなバグの芽を発見・修正・GenerateDataTableFromCSV/ConvertDataTableToCSVのColumnsSeparatorがSystemDefault以外(Comma/Semicolon/Tab)で常にTODOへ倒れていたゲート漏れをVM上のリフレクション直接呼び出しで実区切り文字を確認して解消、両方のCustomColumnsSeparator兄弟セレクタも新規結線・File.ReadFromCSVFile/WriteToCSVFileも同じCSVColumnsSeparator列挙型を使っていると確認し同種のゲート漏れとCustomSeparator兄弟セレクタを解消(ActionSelectorBase.ActionNameプロパティの直接読み取りでdecompile無しにセレクタ接尾辞を特定する新手法を発見)・Compression.ZipFilesのZipFile出力がzip_files()の戻り値None化により常にNoneになる潜在バグをVM上の直接呼び出しで発見・修正(実際にexec()するテストでも代入先の値を見ていなければ検出できない死角と確定)・同種バグの機械的横展開でFolder.Copyにより重大な2段のバグ(CopiedFolder出力のNone化に加えDestinationパラメータの意味論自体がコピー先の正確なパスではなく既存の親フォルダだったと実機確認)を発見・修正・Folder.Moveも同じDestination意味論の誤りを実機確認して修正(MovedFolder出力自体はNone化バグ無しと確認)・File.Copy/Moveは元から正しい実装だったと確認・知見122/127/128で繰り返し見送っていたReadFixedColumnWidths/ReadCSVWithFixedColumnWidths(固定長カラムCSV)をCSVUtilitiesのVM上直接呼び出しで仕様を完全解明して新規結線、CSV読み込み系の未結線セレクタを一掃・知見123/126で「IsZeroBased未確認」として見送っていた数値列インデックス対応を、IListIndexServiceの実装クラスをVM上で直接確認してRobin DSLは常に0始まりと確定、ModifyDataTableItem/FindItemInDataTableByColumnIndex/RetrieveDataTableColumnIntoListの数値インデックス対応とSortDataTableの未結線セレクタSortWithColumnIndexを新規結線・SortList.SortListByProperty(最大3キー・各キー独立方向の多キーソート)を実機のCustomObject型をVM上で直接構築して仕様確認し新規結線・Variables.Actions.dllの全ActionSelectorサブクラスをVM上で一括列挙する手法を確立し、TruncateNumber.GetDecimalPart/RoundNumber・RemoveItemFromListByValue・FindItemInDataTableWithRegexByColumnIndex・DeleteColumnWithIndex・InsertItemToDataTable・InsertColumnToDataTableの7件を新規結線(AppendXxx系セレクタが常に末尾固定であり潜在バグでなかったことも確認・同じ監査手法をFile.Actions.dllにも適用しReadTextAsList/IfFile.DoesNotExist/WaitForFile.Deleted/RenameAddText/RenameRemoveText/RenameReplaceText/RenameChangeExtensionの6件を新規結線、その過程でrename_add_text()が実在しない列挙値名(Prefix/Suffix、実機はBeforeName/AfterName)を仮定していた未出荷の潜在バグも発見・修正・Folder.Actions.dllにも同じ監査を適用しFolder.IfFolderExists.DoesNotExistを発見・結線、型名の部分一致では見逃すことを確認して監査手法をBaseType正式列挙に統一・DateTime.GetCurrentDateTimeの未結線セレクタ4件(Current/Windows/CustomOffset/CustomTimeZone)を新規結線、CustomTimeZoneがルックアップテーブルを経由しない別経路だったと発見)) |
| [design/g1_g2_verification_protocol.md](design/g1_g2_verification_protocol.md) | G1/G2検証の手順書 |
| [design/g1_g2_verification_result.md](design/g1_g2_verification_result.md) | G1/G2検証の結果(PADの「Run Python script」からのマーカー同期に成功) |
| [design/uipath_migration_priorities.md](design/uipath_migration_priorities.md) | (将来のUiPath→Python検討に向けた予備調査)調査・リバースエンジニアリング項目の優先順位付きリストと進捗状況(P0〜P3) |
| [design/uipath_xaml_findings.md](design/uipath_xaml_findings.md) | (将来のUiPath→Python検討に向けた予備調査)UiPath Studio実機での`.xaml`/`project.json`構造確認(知見1〜40: XAMLはPADのクリップボードDSLよりIR取得が容易・VB式の`[...]`角括弧記法・名前空間/アセンブリ参照のパッケージ単位自動増加・If/ForEach/TryCatch+Catch/Switchの実構造・「空」の3種類の直列化形式・Variable.Defaultの`<Literal>`要素・変数スコープの`<Container.Variables>`配下配置・Switchの型推論フォールバックとブロッキングダイアログ・`ui:Click`の実UI Automationセレクタ構造・Invoke Workflow Fileとワークフロー引数(Arguments)の`<x:Members>`宣言・`<Literal>`要素/生テキスト/`[...]`角括弧式の使い分けを確定・Whileの実体が`ui:InterruptibleWhile`で角括弧式の正体が`VisualBasicValue`の省略記法だと判明・`Append Line`で文字列リテラルの第4の直列化形(生の属性値)を発見・`Read Text File`で`OutArgument`も`[VarName]`角括弧形で直列化されると判明、Propertiesパネルの出力欄のIntelliSense確定罠も記録・`Invoke Code`でインラインVB.NETコードはプレーンな文字列属性になり引数コレクションは`Invoke Workflow File`とは別型の`scg:Dictionary`だと判明、SequenceスコープのVariableをクロージャ参照できずコンパイルエラーになる意味論も発見・`Break`が属性なしの自己終了タグだと確認・`Parallel`が`ui:`プレフィックスを持たない素のWFアクティビティだと判明し制御フロー一式の単体確認が全項目完了・ドロップゾーンへの真のドラッグ&ドロップ自動化に成功し`Parallel`のブランチ構造(直接の子Activity要素)と`Switch`のcase構造(`x:Key`はアクティビティ要素自身の属性)を確定、P0の制御フロー一式が完全に完了・`Excel Application Scope`でスコープ系アクティビティの構造が`ForEach`と同じ`ActivityAction`+`DelegateInArgument`だと判明・`Invoke Code`のArgumentsに値を1つ追加すると`scg:Dictionary`が消えて`x:Key`付き要素列になると判明、式値のネスト要素形も確認・`Send Outlook Mail Message`で添付ファイルの空コレクションが`scg:List`(`Arguments`の`scg:Dictionary`とは別型)だと確認・新規Libraryプロジェクトを作成してProcessとの`project.json`構造差分4点(`main`既定ファイル名・`dependencies`バージョン記法・`outputType`・`entryPoints`の有無)を確定・Libraryのワークフローに引数を追加すると`x:Class`が消えて`ActivityBuilder`型・`this:`エイリアス経由のメンバーバインディングに変わる(Sub1.xamlの通常ワークフローとは別構造)と判明・実際にLibraryを公開してxaml_probeから参照し、Library参照経由の呼び出しが`ui:InvokeWorkflowFile`とは全く別のCLR名前空間経由の単一要素+属性パターンになると確定、P1 #8完結・`.nupkg`を展開し、公開されたLibraryには元の`.xaml`ソースが含まれず外部Library依存ロジックの移行には.NETデコンパイルが必要という移行戦略上の重大な制約を発見・`HTTP Request`で裏のCLR要素名が`ui:HttpClient`でDisplayNameと不一致だと判明、未設定引数が`{x:Null}`/`[Nothing]`の2通りで直列化される使い分けも発見しP1 #7の主要アクティビティを一巡・REFrameworkテンプレートを実機確認し`targetFramework: "Portable"`の実例・State Machine(`StateMachine`/`State`/`Transition`、`x:Name`/`x:Reference`によるグラフ参照)の構造・`Portable`と`Legacy`で名前空間アセンブリが`System.Private.CoreLib`/`mscorlib`に分かれることを確定、さらにUiPath公式テンプレートが`uip`統一CLIとコーディングエージェント向けSkillを前提にした`AGENTS.md`/`CLAUDE.md`を同梱している事実を発見・Object Repositoryの有効化条件(UIAutomationパッケージのアップグレード+Modern Design Experienceトグルの両方が必要、トグル変更はプロジェクト全体リロードを要する)を確認・VB.NET演算子9種(`Mod`/`\`/`^`/`And`/`AndAlso`/`Or`/`OrElse`/`Xor`/`Not`)を1つの複合式にまとめて実機コンパイル確認し、全て`[...]`角括弧式のまま変換無しで直列化されると確定・より新しいStudio(26.0.204-cloud)をサイドバイサイドで追加インストールし、配布形態がper-user SquirrelからマシンレベルのConnected Platform(`UiPathPlatform.msi`→バックグラウンド更新サービス→対話的GUIで実ペイロード取得)方式に刷新されていたことを確認、Studio/Robotバージョン不整合エラーによりVM再起動待ちでCoded Workflows/C#式言語/Object Repository続行調査は次回へ・VM再起動後に新Studioインストールが消失し、Connected Platformの「ダウンロード完了」表示は実インストール(配置・サービス登録)とは別物だと判明、MSI再実行による`Error 1500`衝突やRobotサービスの登録パス更新だけでは実行中プロセスが入れ替わらない制約も確認し2回目のVM再起動待ちへ・2回目の再起動後もファイル配置/サービス登録は新バージョンになっているのに起動時エラーが再現し、非管理者execセッションの権限・可視性ではこれ以上解決できないと判断してこの経路の調査を一旦終了・セレクタ(Selector)の意味論を公式ドキュメントで調査しClassic(WND/CTRL/WEBCTRL)の属性語彙・Dynamic Selector`{{Value}}`・Anchor Baseを把握、ただしModern活動の`Fuzzy selector`/`Strict selector`の実XAML直列化形は公式ドキュメントに記載が無く未確認と判明・`uipath_selector`の`role`→`control_type`マッピングを実機Notepadで検証し`KeyError`になると確定、`cls`→`class_name`/`name`→`title`は正しいと確認・Modern Design Experienceを有効化しModern版`Click`を実機ターゲット指定、`uix:`名前空間・`uix:NApplicationCard`/`uix:NClick`・セレクタの「スコープ」+「ターゲット」2層分離・`SearchSteps="Selector, FuzzySelector, Image"`という実行時フォールバック順序を確定・`Switch`のDefaultアームが`x:Key`付き辞書エントリとは別の`<Switch.Default>`プロパティ要素だと実機確認し、これを無言で読み捨てていたパーサーのデータ消失バグを発見・修正) |
| [design/uipath_vb_expression_mapping.md](design/uipath_vb_expression_mapping.md) | (将来のUiPath→Python検討に向けた予備調査)VB.NET式→Python式の変換ルール整理(演算子・型変換関数・三項If・文字列補間・`String.IsNullOrEmpty`・クォートエスケープまで知見32・36で実機コンパイル確認完了、残るは`And`/`Or`非短絡評価の変換アルゴリズム設計のみ) |
| [design/uipath_transpiler_roadmap.md](design/uipath_transpiler_roadmap.md) | (将来のUiPath→Python検討に向けた予備調査)研究フェーズ(知見1〜40)から実装フェーズへ移行するための全体ロードマップ。Phase 2〜6(XAMLツリーウォーカー・VB式パーサー・codegen・セレクタ解決・複数ファイル結線・変数既定値)まで実装完了、知見37(Modern selector)・セレクタマッピングの実機検証も完了し研究フェーズに残る大きな未解決点は無い(新Studio側の長期ブロック項目を除く) |
| [design/schemas/](design/schemas/) | IR/UIツリーのJSON Schema |
| [design/common_rpa_framework_roadmap.md](design/common_rpa_framework_roadmap.md) | PAD/UiPath両トラックを「共通RPA変換フレームワーク」へ発展させる場合の理想像・現状評価・フェーズ分けしたギャップ分析(計画書、未着手) |

## G1/G2検証: PAD実機での動作確認(成功)

GCP上のWindows VM(`pad2py-pad-host`)にPower Automate Desktopをインストール・サインインし、実際のフロー(Display message → Run Python script → Wait → Run Python script)を作成・実行して、`dump_daemon`の`/capture`エンドポイントへのマーカー同期が機能することを確認した。自動化は`clipwire`(対話的RDPセッション内で動くリモート実行デーモン、`~/powershell-clipd`)経由でpywinautoを駆動して行った。詳細は[design/g1_g2_verification_result.md](design/g1_g2_verification_result.md)。

**運用上の注意**: GUI操作・スクリーンショットを伴う自動化(clipwire経由であっても)は、**RDPクライアントが実際に接続中であること**に依存する(`design/ci_verification_findings.md`知見11)。セッションが切断されると`click_input()`やスクリーンショットが失敗する。ただし切断セッションをSYSTEM権限の`tscon <ID> /dest:console`でコンソールへ付け替えれば、RDP無しでキーボード入力(`type_keys`・paste・コピー読み戻し)が機能すると確認済み(`design/dsl_format_findings.md`知見212)。`click_input()`・スクリーンショットは未確認。

## CI検証の位置づけ

`.github/workflows/ci.yml` の Windows のジョブは実際のWindows環境で以下を検証する。最終結果: **33 passed, 3 skipped**(詳細は[design/ci_verification_findings.md](design/ci_verification_findings.md)参照)。

| 優先度 | 検証項目 | 対応テストファイル | 結果 |
| --- | --- | --- | --- |
| P0 | 依存パッケージのインストール(uv) | `tests/test_env.py` | PASS |
| P0 | 対話的デスクトップセッションの存在・画面キャプチャ | `tests/test_screenshot.py` | PASS |
| P0 | pywinautoによる実アプリUIツリー走査 | `tests/test_uia_capture.py` | PASS |
| P0 | 常駐デーモンのHTTP受信・非同期処理 | `tests/test_daemon.py` | PASS |
| P0 | 実キャプチャデータのJSON Schema適合 | `tests/test_schema_validation.py`, `tests/test_daemon.py` | PASS |
| P1 | uia/win32バックエンド差異、安定element_id、UIA3 Rawフォールバック、フォーカス変化イベント | `tests/test_uia_capture.py`, `tests/test_raw_fallback.py` | PASS |
| P1 | 同一実行内でのセレクタ再検出、複数トレース比較ロジック | `tests/test_round_trip.py`, `tests/test_trace_generalization.py` | PASS |
| P1 | キャプチャレイテンシの実測 | `tests/test_latency.py` | PASS(平均103ms) |
| P1 | 大規模ツリーでのスキーマ頑健性 | `tests/test_large_tree.py` | PASS(199要素) |
| P2 | プロセス再起動後のセレクタ再検出 | `tests/test_round_trip.py` | PASS |
| P2 | Electron/Chromium系アプリでの標準View検証 | `tests/test_electron_app.py` | SKIP(対象アプリがランナーに無い) |
| P2 | pytesseract OCRフォールバック | `tests/test_ocr_fallback.py` | SKIP(tesseractバイナリがランナーに無い) |
| G1-G3 | PAD本体連携・マルチモニタ | — | CI不可(ライセンス/単一ディスプレイの制約) |

詳細な知見(間欠的な失敗の原因調査、comtypes COMシグネチャの誤りなど)は[design/ci_verification_findings.md](design/ci_verification_findings.md)を参照。

## ローカルでの実行

```bash
uv sync --all-groups
uv run pytest -v
```

Windows以外の環境では大半のテストがスキップされる(`pytest.mark.skipif`)。
