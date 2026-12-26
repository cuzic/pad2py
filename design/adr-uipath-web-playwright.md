# ADR — UiPath の Web 操作を Playwright で置き換える

状態 — 採用（2026-11-30）

## 背景

UiPath の変換は、UI 操作をすべて pywinauto（UIA backend）のコードに変換してきた。デスクトップアプリにはこれで足りるが、ブラウザー内の要素は UIA からは安定して扱えない（[セレクタ対応の調査](../research_notes/Power%20Automate%20Desktop%20Python変換調査/04_selector_mapping.md)）。そのため Web 操作は次の状態にある。

- Web 用のセレクタ（`<html .../><webctrl .../>`）は `uipath_selector` で変換できない。Classic の Click/TypeInto/GetText なども、Modern の `uix:` 活動も、ターゲットが Web なら `# TODO` になる。公開 Modern XAML 25 件の計測（知見293）では、対応済み活動が TODO になった理由で最も多かったのがこれだった（43 件）。
- ブラウザーの操作は近似にとどまる。`ui:OpenBrowser` は `webbrowser.open`、`ui:NavigateTo` は Ctrl+L と URL の入力、`ui:GoBack` は Alt+←（知見168・242）。どのタブを操作するかは前面のウィンドウ任せで、Use Browser（`uix:NApplicationCard`）が開いたブラウザーとの結び付けや Go To URL は TODO のまま（知見290・292）。
- 未対応の活動の上位（`NGetAttributeGeneric`、`NExtractData`）も Web 専用である（知見293）。

Playwright は、ブラウザーを DevTools のプロトコル経由で直接操作し、DOM の要素を CSS などのロケーターで指定できる。さらに、操作前に要素が見えて有効になるまで自動で待ち、ロケーターが複数の要素に一致すると操作を拒否する（strict mode）。後者は UiPath の「セレクタは一意の要素に一致しなければならない」という前提と合う。

参照 — [Modern 対応の ADR](adr-uipath-modern-ui.md) · [知見293（公開 XAML の計測）](uipath_xaml_findings.md) · [セレクタ変換](../dump_daemon/uipath_selector/__init__.py) · [Classic のブラウザー活動の生成](../dump_daemon/uipath_codegen/__init__.py) · [任意依存の方針（知見209）](../pyproject.toml)

## 決定

UiPath の Web 操作（Classic と Modern の両方）を、Playwright の同期 API を呼ぶ Python コードに変換する。デスクトップの操作は今までどおり pywinauto に変換する。1 つのワークフローの中で両方が混ざってよい。

### 1. デスクトップか Web かの振り分け

活動ごとに、最終的に解決したセレクタ（Modern では Scope と Full を連結した後、Object Repository で補った後のもの）の**先頭ノードのタグ**で振り分ける。

- 先頭が `<html` なら Web とし、Playwright のコードを生成する。
- 先頭が `<wnd` なら今までどおり pywinauto のコードを生成する。
- それ以外（`<java`、`<sap`、`<uia` など）は今までどおり TODO。

ターゲットを持たないブラウザー活動（NavigateTo、GoBack、Refresh、CloseTab、Go To URL など）は、それを囲むブラウザーのスコープ（Classic の `ui:BrowserScope`、`ui:OpenBrowser` の本体、Modern の Use Browser カード）に属するものとして Web に振り分ける。囲むスコープが無い場合は、「現在のページ」（後述）を対象にする。これは Classic の `Browser` が `{x:Null}` のとき「アタッチ中のブラウザー」を対象にする意味論（知見242）に合わせたもの。

### 2. ブラウザーとページの管理

生成コードは、ファイル先頭にインラインで埋め込む小さなヘルパー（既存の `_vb_*` ヘルパーと同じ方式で、使われたときだけ出力する）を通じて Playwright を使う。ヘルパーの責務は次のとおり。

- **ブラウザーの起動**：最初に Web 操作が必要になったときに、`sync_playwright()` を起動する。そのうえで、永続コンテキスト（`launch_persistent_context`）を 1 つ開く。表示ありで起動し、headless にはしない。RPA として人が見る画面と同じ挙動にするため。
  - `BrowserType` の対応：Chrome は `channel="chrome"`、Edge は `channel="msedge"`、Firefox は `firefox` を使う。未指定か未知の値なら Chromium（同梱版）を使い、WARNING を出す。
  - ユーザーデータのディレクトリは、環境変数で指定できるようにし、既定はスクリプトの隣の専用ディレクトリにする。利用者の普段のブラウザープロファイルは**既定では使わない**。Chrome は起動中のプロファイルを他のプロセスと共有できないため。
- **既存のブラウザーへの接続**：環境変数で CDP のエンドポイントが指定されていれば、起動する代わりに `connect_over_cdp` で接続する。利用者が `--remote-debugging-port` 付きで起動したブラウザーを操作でき、ログイン済みのセッションを引き継げる。
- **現在のページ**：ヘルパーは「現在のページ」を 1 つ持つ。ブラウザーを開く活動、アタッチする活動、タブを閉じる活動のたびに更新する。
- **ページの選択**：`<html>` ノードの属性（`title`、`url`）で、開いているページから対象を選ぶ。一致するページが 0 件または 2 件以上なら、例外を送出して停止する。UiPath の「セレクタが見つからない」と同じ扱い。
- **終了**：Python のプロセスが終わるとブラウザーも閉じる。UiPath ではロボット終了後もブラウザーが残ることがあるが、それは再現しない。永続コンテキストを使っているので、Cookie などは次回の実行に引き継がれる。この違いは生成コードの NOTE とドキュメントに明記する。

### 3. Web セレクタから Playwright ロケーターへの変換

`uipath_selector` に Web 用の変換（`selector_text_to_playwright`）を追加する。属性の意味は UiPath の公式ドキュメントで確認し、確認できた属性だけを写す。写せない属性は既存のデスクトップの変換と同じく WARNING に残し、検索条件が 1 つも作れないノードがあれば TODO にする。

- `<html>`：ページの選択に使う（上記）。`app` は `BrowserType` の確認にだけ使う。
- `<webctrl>`：1 ノードを 1 つの CSS セレクタに変換する。
  - `tag` は要素名にする。
  - `id`、`name`、`type`、`class`、`href`、`src` などの HTML 属性は、属性セレクタ（`[id="..."]` など）の完全一致にする。`class` は class 属性の文字列全体との完全一致(大文字小文字を区別)と実機で確認した(知見304)。`type` は HTML 属性の値と比べ、属性の無い要素は `type=''` に一致する(知見304)。
  - `css-selector` は、意味（UiPath が記録時に生成する CSS パス）を確認できたら、そのまま CSS として使う。
  - `aaname`、`innertext` などテキストに基づく属性は、UiPath の照合方法（完全一致か、空白の正規化をするか）を確認できるまでは写さず WARNING にする。
- **複数の `<webctrl>`**：ロケーターの連鎖（`page.locator(a).locator(b)`）にする。親の配下を探す意味になる。
- **`idx`**：一致した要素の中の順番として `.nth()` に写す。実機で、同じノードの全属性に一致した要素を文書順に 1 から数え、非表示・入れ子の要素も数えると確認した(知見304)。属性を無視したノードや、2 つ目以降の webctrl の `idx` は TODO にする。
- **ワイルドカード（`*`、`?`）を含む値**：CSS では表せないため、最初の段階では TODO にする。後の段階で正規表現のフィルター（`filter(has_text=...)` や属性の正規表現）による対応を検討する。
- **iframe（`<webctrl tag='IFRAME'>` の配下）**：`frame_locator` で対応できる見込みだが、XAML 上の表現を実例で確認するまで TODO にする。
- **一意性**：Playwright のロケーターは strict mode なので、複数に一致すれば操作時にエラーになる。UiPath は最初の要素を使う(知見304)が、無視した属性で一致が広がったときに別の要素を操作しないよう、strict mode のままにする。
- **Fuzzy セレクタ、画像による一致判定（`SearchSteps` の `FuzzySelector`、`Image`）**：Modern ADR の段階 A と同じく再現せず、NOTE を出す。

### 4. 活動の対応

既存のノード型（Classic の解析結果と、Modern の `ModernTargetInfo` 付きのもの）はそのまま使い、生成側で Web 用の分岐を追加する。列挙値は、Classic と Modern のそれぞれで実例を確認した値だけを写す方針を続ける。主な対応は次のとおり。

| UiPath の活動 | Playwright |
| --- | --- |
| Click / NClick | `locator.click()`。ボタン、ダブルクリック、修飾キーは確認済みの値だけ写す |
| Type Into / NTypeInto | 入力欄を空にする指定と入力方式に応じて `fill()` または `press_sequentially()`。Classic の特殊キー(`[k()]`・`[d()]`・`[u()]`)はキー操作に変換する(知見306) |
| Get Text / NGetText | Classic は `text_content()`(知見306)、Modern は `inner_text()` |
| Hover / NHover | `locator.hover()` |
| Select Item / NSelectItem | `select_option(label=...)` |
| Check / NCheck | `check()`、`uncheck()`、Toggle は状態を読んでから反転 |
| Element Exists、Check App State | `locator.wait_for(state=...)` と、そのタイムアウトによる分岐 |
| Get Attribute / NGetAttribute | 属性名の対応表（UiPath の属性名から DOM の属性・プロパティへ）を作って `get_attribute()` など |
| Open Browser / Use Browser（ブラウザーを開く場合） | 新しいページを開いて `goto(url)` し、現在のページにする |
| Navigate To / Go To URL | `page.goto(url)` |
| Go Back / Refresh / Close Tab | `page.go_back()` / `page.reload()` / `page.close()` |
| Browser Scope / Use Browser（アタッチする場合） | `<html>` の属性でページを選び、現在のページにする |

既存の Classic の近似（`webbrowser.open`、Ctrl+L、Alt+←）は、Playwright の生成に置き換える。これは Classic の生成結果を変える変更なので、既存テストの期待値の変更は理由とともにテストに記録する。

タイムアウト：UiPath の `TimeoutMS`（既定 30000）が指定されていれば、各操作の `timeout` に写す。Playwright の既定も 30 秒なので、未指定の場合は何も渡さない。`DelayBefore` などの待機は、今の生成と同じく `time.sleep` にする。

### 5. 依存関係

Playwright は、`pyproject.toml` の任意依存のグループ `web` に入れる（知見209の方針）。pad2py 本体は Playwright を import しない。生成コードが文字列として呼び出すだけである。ブラウザー本体のインストール（`playwright install`）は利用者の手順としてドキュメントに書く。

### 6. 段階

- **段階 W1**：振り分け、ページ管理のヘルパー、セレクタ変換（`tag`、`id`、`name`、`type`、属性の完全一致、`idx`）を作る。そのうえで Click、Type Into、Get Text、Open Browser、Navigate To / Go To URL、Use Browser と Browser Scope によるページの選択に対応する。
- **段階 W2**：Hover、Select Item、Check、Element Exists と Check App State、Get Attribute、Go Back、Refresh、Close Tab、テキスト系の属性（`aaname` など）、iframe に対応する。
- **段階 W3**：ワイルドカード、`NGetAttributeGeneric`、`NExtractData`（Data Scraping）に対応する。抽出の定義（ExtractMetadata）の形を実例で確かめてから設計する。

各段階で、セレクタの属性の意味と活動の列挙値を実例と公式ドキュメントで確認し、知見ログに記録する。確認できない値は TODO にする方針は Modern 対応と同じ。

### 7. 段階 W4（2026-12-07 追加）

W3 の後、知見293の標本を取り直して再計測した。標本24は元のリポジトリが削除されていたため 24 件である。今の版で変換すると TODO は 141 行で、生成例外は VB 式による 2 件（標本18・20）。このうち、Windows や UiPath の実行環境を使わずに Playwright だけで減らせる見込みのものが約 55 行ある。W4 はこれを対象にする。VB 式、Log Message、Invoke Workflow File、Out 引数など、Web と関係しない TODO は対象外。

W1〜W3 と同じく、意味は UiPath の公式ドキュメントと公開 XAML の実例で確認し、確認できないものは TODO のまま残す。根拠と再計測の結果は知見ログ（新しい番号）に記録する。グループの順に実装し、グループごとにテストを追加する。

**W4a ブラウザーの開閉**（Use Browser カード、約 10 行）

- `CloseMode`：標本の値は `Never` 5、`Always` 3、`IfOpenedByAppBrowser` 1、プロパティ要素 1。`Never` は何もしない。`Always` はカードの本体が終わったあとに、カードが結び付けたページを閉じる。`IfOpenedByAppBrowser` は、そのカードが自分でページを開いた場合だけ閉じる。閉じる単位がタブかブラウザーのウィンドウか、また本体が例外で終わった場合にも閉じるかは、公式ドキュメントで確認してから決める。確認できなければ、正常終了の場合だけタブを閉じ、違いを NOTE に書く。
- `OpenMode` の省略（3 行）：公式ドキュメントで既定値を確認し、その値として扱う（`IfNotOpen` のはず）。確認できなければ TODO のまま。
- プロパティ要素の形（`<uix:NApplicationCard.OpenMode>` など）と、`TargetApp.Url` が VB 式の場合：中身がリテラルなら属性と同じに扱い、式なら実行時に評価する。列挙値を式で選ぶ形は TODO のまま。

**W4b Web の入力方式**（InteractionMode、約 8 行）

- Web の要素に対する Click、Type Into、Keyboard Shortcuts の `InteractionMode` を写す。標本の値は `DebuggerApi`（Chromium API）、`HardwareEvents`、`Simulate`、`SameAsCard`。
- `DebuggerApi` と `HardwareEvents` は、Playwright の通常の操作（`click()`、`press_sequentially()`、`keyboard.press()`）にする。Playwright 自体が DevTools のプロトコルで入力を送るので、`DebuggerApi` と同じ仕組みにあたる。`HardwareEvents` との違い（実際のマウスやキーボードを使わない）は WARNING に書く。
- `Simulate` は、公式ドキュメントの説明（JavaScript でイベントを送る、要素が見えていなくてもよい、など）を確認してから決める。候補は、Click は `dispatch_event("click")`、Type Into は `fill()`。確認できなければ TODO のまま。
- `SameAsCard` は、囲むカードの `InteractionMode` がリテラルで分かればその値を使う。分からなければ TODO。
- デスクトップ（pywinauto）側の扱いは変えない。

**W4c セレクタの属性**（約 17 行）

- `type`（7 行）：標本では `type=''` が 96 回、`button`、`text`、`submit`、`password`、`email` などが続く。`SPAN` や `P` にも `type=''` が付いているので、UiPath は DOM のプロパティを読んでいる可能性がある。その場合、`type` 属性の無い `INPUT` は `type='text'` として記録される。公式ドキュメントと実例で、HTML の属性とプロパティのどちらと照合するかを確認する。確認できた規則を CSS で表す（たとえば、プロパティ規則なら `type='text'` を `[type="text" i], input:not([type])` にする）。CSS で表せない組み合わせは TODO のまま。
- `parentid`（4 行）：直接の親の id か、id を持つ最も近い祖先の id かを、W2 では決められなかった。今回は「両方の解釈で同じ要素に一致した場合だけ操作し、結果が違えば例外にする」ように実行時に確かめる。どちらの解釈を選んでも、別の要素を黙って操作することは起きない。公式資料でどちらかに決まれば、そちらを優先する。
- 存在確認（Element Exists、Check App State）で無視できない属性（`aaname`、`class`、`parentclass`、約 4 行）：`aaname` と `class` の照合方法（完全一致か、空白を正規化するか、クラスの一部でよいか）を公式資料で確認する。確認できた属性は、操作と存在確認の両方で検索条件にする。確認できない属性は、存在確認では TODO のまま、操作では従来どおり WARNING にする。
- 途中に入るワイルドカード、`Get Text` の入力欄、`idx` は W1〜W3 の判断のまま変えない。

**W4d セレクタが無い・式の場合と、引数の形**（約 20 行）

- Scope selector が無く、Full selector が `<html` で始まる場合（標本19 の 3 行）：Full selector だけで完全なセレクタになっているので、そのまま使う。祖先のカードの Selector を連結して補うことはしない（知見294 の判断を守る）。Full の `<html>` でページを選ぶので、カードと違うページを指していても、そのページを操作する。
- Full selector が VB 式の場合（約 5 行）：`String.Format("…{0}…", x)` と、リテラルと変数を `+` / `&` でつないだ形だけを扱う。式から取り出したひな形が、静的に解析できるセレクタになり、可変の部分が属性値の中だけにあるときに限る。属性値は実行時に組み立て、CSS 用にエスケープしてロケーターに渡す。可変部分がタグや属性名にかかる場合や、その他の式は TODO のまま。標本の式で使われている `aaname`、`tableRow`、`visibleinnertext` が W4c で扱えないままなら、この形でも TODO になる。
- プロパティ要素の形の引数（Set Text の `Text`、Select Item の `Item`、Go to URL の `Url`、Keyboard Shortcuts の `Shortcuts`）：`<活動名.引数><InArgument …>[式]</InArgument></活動名.引数>` の形を、属性の形と同じ値として読む。形は標本の XAML で確かめる。
- Mouse Scroll の `SearchedElement`（3 行）：要素が見つかるまでスクロールする指定である。公式ドキュメントで意味を確認し、Web なら `scroll_into_view_if_needed()` に写す。確認できなければ TODO のまま。
- Object Repository の記述子が無い場合（4 行）、Navigate Browser の Go Home（1 行）、Get Attribute の `OutUiElement`（1 行）、表抽出の次ページ（1 行）は対象外とする。

**検証**

- 生成のテスト（文字列と `compile()`）と、ローカルの HTML に対して headless の Chromium で生成コードを実行するテストを、グループごとに追加する。特に、`CloseMode` でページが閉じること、`Simulate` と通常の入力で DOM が同じように変わること、`parentid` の 2 つの解釈が食い違ったときに例外になること、`type` の規則で属性の無い `INPUT` に一致すること、を実ブラウザーで確かめる。
- 24 標本を再計測する。TODO の行数をグループごとに、W4 の前後で記録する。
- デスクトップの 15 組の出力が `031a2e9` と同じであること、リポジトリ全体のテストがすべて通ることを確かめる。
- Windows の実機は使わない。UiPath が実際にどう動くか（`Simulate` が何をするか、など）は公式ドキュメントで確かめ、文書に書かれていないことは TODO または WARNING に残す。

## 検証

- **生成のテスト**：今までどおり、生成されたコードの文字列と `compile()` を確かめる。Playwright が無い環境でも通る。
- **実ブラウザーでのテスト**：`pytest.importorskip("playwright")` を付け、ローカルの HTML ファイルに対して、生成コードを headless の Chromium で実際に実行する。このテストのときだけ、ヘルパーの headless を環境変数で有効にする。フィクスチャの HTML はテスト用に自作する。具体的には、入力欄、ボタン、リンク、選択肢、チェックボックス、同じ条件に一致する要素が複数ある場合、遅れて出現する要素を含める。そのうえで、UiPath の XAML から変換したコードが期待どおりに DOM を変えることを確認する。Windows の VM を使わずに Linux 上で動作まで検証できる。
- **回帰**：既存の UiPath のテストとリポジトリ全体のテストがすべて通ること。知見293の 25 件を再計測し、Web セレクタが原因の TODO がどれだけ減ったかを記録する。
- **Windows の実機**：Chrome と Edge の channel での起動と、CDP による既存ブラウザーへの接続は、Windows の VM で確認する。段階の完了条件には含めない。

## 結果

- 良い点 — Web のターゲットを持つ UiPath の活動が、実際に動くコードに変換されるようになる。Use Browser が開いたブラウザーとの結び付けや Go To URL など、これまで TODO だった操作も扱える。Playwright の自動待機と strict mode が UiPath の挙動に近く、Linux 上で実ブラウザーを使って検証できる。
- 悪い点 — 生成コードの実行に Playwright とブラウザー本体が必要になる。利用者がふだん使っているブラウザーのセッションは、CDP で接続しない限り引き継がれない。UiPath ではロボット終了後もブラウザーが残るが、生成コードではプロセスの終了とともに閉じる。Classic の Web 活動の生成結果が変わる。
- 代替案
  - (1) Selenium：WebDriver 経由で同じことはできるが、自動待機と strict mode が無い。UiPath の待機の挙動を自分で書く必要があるので採らない。
  - (2) pywinauto で Chromium の UIA ツリーをたどる：Chrome 138 以降は UIA 対応が改善しているが、DOM の属性（`id`、`class`、`css-selector`）が UIA に出ないので、UiPath の Web セレクタを写せない。
  - (3) 今の近似（キー操作、`webbrowser.open`）を続ける：どのタブを操作するか保証できず、要素の操作に対応できないので採らない。
