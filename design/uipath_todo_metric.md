# UiPath 変換の指標: 変換し終えた単位の数

道具: `uv run python -W ignore -m tools.uipath_todo_rank ~/flowir-corpus/uipath`（約 3 秒）。

- **単位**: `project.json` があり `main` のファイルが実在するディレクトリは、プロジェクト 1 つ
  （`generate_project_from_json`。Invoke Workflow File を結線するので、1 ファイル変換で出る
  「unresolved Invoke Workflow File」は結線できなかった呼び出し先だけが残る）。どの main からも
  辿れない .xaml（プロジェクトの外、main が欠けたか拒否されたプロジェクトの中、main から
  呼ばれない部品）は、ファイル 1 つ（`generate_project_python` をそのファイルから呼ぶ）。
  部品の TODO は、それを呼ぶ単位にも数えられる。
- **変換し終えた**: 生成コードに `# TODO:` の行が無く、拒否（例外）もしない。
  `# WARNING` の行（意味の一部が落ちることがある）は数えない。
- **TODO の種類**: `tools.uipath_todo_rank.todo_kind` が、値（引用・数・括弧の中身・名前空間・
  引数名・unknown activity の表示名・Invoke Workflow File の呼び出し先）を除いて作る。
  属性名だけの並び（`[DelayBefore]`、`(ContinueOnError)`）は残す。拒否は
  `refused: <例外>: <文>` という種類になる。`refused: unsupported chained member access: .Rows`
  のように、VB のメンバー名・式ごとには割れたまま（メンバーごとに実装が要るため）。
- **優先順位**: 種類ごとに「その種類だけが残る単位の数」、次に「その種類を含む単位の数」の降順。
- **「だけ」は上限**: TODO や拒否が先のコードを隠すもの（`refused:`、unresolved Invoke
  Workflow File、本体を出さない unknown activity の While/Flowchart など、TryCatch 全体の TODO）は、
  直すと隠れていた TODO が出てくる。その種類の「だけ」の数は、直すと変換し終わる数の上限で
  しかない。末端の TODO（Log Message の Level など）は、「だけ」がそのまま変換し終わる数になる。

## 2026-12-19 の値（feat/uipath-codegen-systemic、e835349 の生成器）

単位 1000（プロジェクト 90・ファイル 910）、変換し終えた 131（うち 29 に `# WARNING`）、
拒否 101、TODO が残る 768。プロジェクトの中の .xaml 738 のうち、どの main からも辿れない
ためにファイルの単位になったのは 613（1035 − 910 = 125 がプロジェクトの単位に含まれる。
main が読めずに拒否されたプロジェクトでは main だけが含まれる）。

その後の変更（2026-12-19、ラウンド 2）: 確かめた変換の無い .NET の型の静的メンバー
（`Environment.NewLine`・`String.Empty` など）を素通しせず TODO にしたため、変換し終えた 128・
拒否 102・TODO 770 になった。減った 3 単位は、実行すると NameError で落ちるコードを出していた。
実機 probe の比較（tests/test_uipath_probe_runs.py）で見つけた。

続けて（ラウンド 3）: 宣言型が DataTable の変数・引数のメンバー（`.Rows`・`.Columns`、`.Count` の
連鎖も。コーパスには .NET の DataTable に無い `.RowCount` もある）を素通しせず TODO
（種類は `unsupported chained member access: .Rows` など）にしたため、変換し終えた 124・拒否 120・TODO 756 になった。
生成コードの DataTable はどの活動でも `.Rows` を持たない（辞書行のリストなど）ので、素通しは
実行時の AttributeError だった。減った 4 単位はそのコードを出していた。拒否の増えた 18 単位は
If・ForEach などの条件・反復の対象に DataTable のメンバーがあるもの（条件式は設計どおり変換全体を
拒否）。1 ファイル変換で例外になるファイルは 99 → 118。

続けて（ラウンド 4）: DataTable の `.Rows.Count`・`.Columns.Count` を辞書行のリストを数える実行時ヘルパーに、
Output Data Table を実機で測った形にし、TableInfo にデータ行のある Build Data Table を TODO にした（知見 332）
ため、変換し終えた 123・拒否 109・TODO 768 になった。拒否から外れた 11 単位の多くは別の TODO が残る。
減った 2 単位は、Build Data Table の行を捨てた（行数が黙って違う）コードを出していた。
1 ファイル変換で例外になるファイルは 118 → 107。

上位（e835349 の生成器での値。その後の変更で少しずれている。だけが残る数 / 含む数。「だけ」が上限のものは †）:

| だけ | 含む | 種類 |
|---:|---:|---|
| 65† | 217 | unresolved Invoke Workflow File |
| 45† | 45 | refused: State Machine のルート（v1 の範囲外） |
| 29 | 233 | argument(…) … are Out/InOutArgument（ByRef の書き戻し） |
| 17 | 108 | Log Message with unconfirmed Level |
| 12† | 12 | refused: unsupported chained member access: .Rows |
| 9 | 18 | unknown activity: AnchorBase |

「unresolved Invoke Workflow File」の多くは、呼び出し先が `\` 区切りのパス
（`Framework\InitAllSettings.xaml`）であることによる。`_discover_workflow_files`・
`_build_invoke_resolver` は `path.parent / inv.workflow_file` をそのまま使うので、Linux では
`\` を区切りとして扱わない。例: `miyaichi__BatchJobController/_Test.xaml` はプロジェクトの直下に
あり、`Framework/InitAllSettings.xaml` も実在するのに解決されない。独立レビューがコーパスの
WorkflowFileName を数えた結果（正規表現による概算）: そのまま解決 127、`\` を `/` にすれば
呼ぶ側から解決 192、`\` を `/` にすればプロジェクトの直下から解決 490、`/` でプロジェクトの
直下からなら解決 90、どちらでも見つからない 200。大文字と小文字の違いもある
（`framework/` と `Framework\`）。呼ぶ側から見るか、プロジェクトの直下から見るかの
UiPath の規則は未確認。

共通の属性（ContinueOnError・DelayBefore/After・Timeout・DelayMS。TimeoutScope は除く）の
TODO を含む単位は 18、「それだけが残る」単位は 1（KonduitAI…/Close_Notepad.exe.xaml の
CloseWindow の ContinueOnError）。ほかの 17 は 1〜13 種類の別の TODO も残る。共通の属性の
扱いを広げても、この指標はほとんど動かない。共通化（A-1）の価値は生成器の重複を減らす
ことにある。

## C の判断: UiPath の照合規則を JS の照合器で実装するか（2026-12-19、ラウンド 5、6f756fc の生成器）

結論: **作らない**。セレクタに由来する TODO は少なく、残るものの多くは照合器を書いても直らない種類。
直せる 1 種類（id などの `?`・途中の `*`）は、既存のカスタムエンジンの経路に回せば足りる。

- 指標（`tools.uipath_todo_rank`、単位 1000）で、セレクタに由来する TODO の種類
  （`… Web selector: …` と `… selector had no mappable attributes`）を含む単位は 14（種類ごとの延べ 24）。
  セレクタ由来の種類だけが残る単位は 3（spritlesoftware…/datascraping.xaml、mehmetbesli…/ImdbTop250Movie/、
  upenbendre…/System1_Update_Work_Items.xaml）。延べ 24 の内訳:
  - Internet Explorer の htmlwindowname 5（単位 2）。Edge では UiPath 自体が iexplore.exe を探して失敗する（知見 310）。
  - 空白で囲まれた aaname のワイルドカード 5（単位 4。知見 334）。照合の前後の空白の扱いが未測定。
  - `selector had no mappable attributes` 7: Classic の `Selector="[…]"` が VB の式（連結・変数）の Web セレクタ 4
    （`is_web_selector` が偽になり、デスクトップの経路に落ちる）、`<html app=…/>` だけの CloseWindow 1、
    デスクトップの `<wnd ctrlid=…/>` 2。動的なセレクタの組み立ての問題で、照合器では直らない。
  - 変数の記法（`{{…}}`）・動的な属性・未対応のノード・ワイルドカード・外側が Attach Browser でない部分セレクタ・
    webctrl の無いセレクタ 各 1、Extract Structured Data の次ページのリンクが `html` で始まらない（UIA の
    `<ctrl role='document'/>`）1。
- 「selector が取れていない」（`… with no selector captured`、含む単位 42・だけ 6）は、XAML にセレクタが無い
  （変数・Target の UiElement）ものと、Scope の無い Modern の部分セレクタ（`FullSelectorArgument` に
  リテラルがあるのに、囲む Use Application/Browser から Scope を補っていない。grep の概算で 11 単位）。
  どちらも照合器では直らない。後者は Scope を補う変換を足せば進む候補。
- 実機 probe（tests/test_uipath_probe_runs.py、33 run）の生成コードの TODO の行（Catch の `.GetType` を除く 76 行）のうち、
  セレクタ由来は 10 行。どれも results.txt に実機の結果がある:
  - 実機でもエラーになった形（idx0、改行を含む値、htmlwindowname 2、`matching:innertext='exact'`）5 行。
    照合器とは関係なく、「同じく例外にする変換」にできるかの問題。
  - 実測が 1 点だけで、許可するには足りない形（TEXTAREA の Get Text、値が `*` だけの innertext、css-selector の
    `:not`、webctrl の無い Extract Structured Data）4 行。照合の規則ではなく、値の読み方・構文の許可リストの問題。
  - run 1 の `id-wild`（`id` の `?`）1 行: 知見 305 で `?` は 1 文字のワイルドカードと測ってあり、実機は一致した。
    拒否しているのは `_css_web_attribute` が CSS で書けないとき None を返し、class だけをエンジンの条件
    （`("attr", key, value)`）に回して id・name・aria-label は拒否しているため。新しい照合器は要らず、同じ経路に
    回せば直る（コーパスへの影響 0、probe 1 行。shadow root・idx の母集団への影響は未検証）。
- 照合の規則はすでに Playwright のカスタムエンジン（`_web_parent_selector`。ワイルドカード・regex・aaname・
  innertext・idx・tableRow/Col・parentid など）で実機の測定どおりに実装している。残りの障害は、未測定の形・
  動的なセレクタの組み立て・実機でもエラーになる形で、照合器を新しく書いても変わらない。
- 見直す条件: コーパスが増えて、セレクタ由来の種類が「それだけが残る」単位の上位（10 以上）に入ったとき。

## A の残り（共通の包みと確認済みの組み合わせの表）の見送り（2026-12-19、ラウンド 6、cd8b4c5 の生成器）

結論: **入れない**。重複は A の第一歩（719b981、`_unconfirmed_attr_todo`）で文の重複を除いた分で止める。

- 規模: 生成器で `node.continue_on_error` 67 か所・`delay_before` 21・`delay_after` 8・`timeout_ms` 20・`delay_ms` 12。
  確認していない属性の TODO は 34 か所（`_unconfirmed_attr_todo`）で、どれも活動ごとの別の検査（CursorPosition・
  AlterIfDisabled・Output など）と交互に並ぶ。共通の包みで先に検査すると、1 単位に TODO が複数ある活動で
  出る TODO の文が変わり、「生成コードが変わらないことをコーパスの差分で確かめる」原則で検証できない。
- DelayBefore の `time.sleep` は活動ごとに WARNING の行との順序・Web 経路（`_web_action_options`）と
  デスクトップ経路で書く位置が違い、包みにまとめると個別の例外が増えるだけで行は減らない。
- 指標への効果: 共通の属性の TODO を含む単位 18、それだけが残る単位 1（上の節）。表で値ごとに許可しても、
  確かめた（活動・属性・値）が無いので TODO は減らない。
- 見直す条件: VM で ContinueOnError・DelayMS の意味を測り、許可できる組み合わせができたとき。そのときは
  表 `_UNCONFIRMED_ATTR_REASON` を（活動・属性）→ 根拠の知見番号の表に広げる。

## Scope の無い Modern の部分セレクタを囲む Card から補うか(2026-12-19、見送り)

`ScopeSelectorArgument` が無く `FullSelectorArgument` が部分セレクタ(`<webctrl …/>`)の TargetAnchorable は、
コーパス全体で marcelocruzrpa__uipath-ai-skills の 3 ファイル 5 か所だけだった(生成器のスナップショットと lint 用の例で、
Studio が保存したものではない)。囲む Use Application/Browser があるのは ui_automation_login.xaml の 1 ファイルだけ。
効果が高々 1 単位で、Studio の出力でない形の意味を決める根拠も無いので入れない。「no selector captured」の
残りは、セレクタが変数・式・Classic の活動のもの。

## Web の Find Element の WaitVisible="True" を変換するか(2026-12-19、ラウンド 9、見送り)

probe の生成コードの TODO の行で残りが多い(run 24・25 の 8 行)が、入れない。知見321 で測ったのは、
全体が画面に見える要素はすぐ通り、display:none・visibility:hidden・空の div・画面外・一部だけ画面外(左に 50px)・
スクロールが要る要素は時間切れ、後から表示される要素は表示された時点で通る、まで。ほかの要素に覆われた要素、
opacity:0、下端・右端の 1px のはみ出し、overflow で切られた要素などの境界は測っていないので、Playwright の
可視の判定や画面内の判定で近似すると推測の規則になる。見直す条件: VM でこれらの境界を測ったとき。コーパスでは
WaitVisible="True" の Find Element は 1 ファイル 2 か所だけで、効果も小さい。

## Web の Get Attribute の outerHTML を変換するか(2026-12-19、ラウンド 10、見送り)

probe の生成コードの TODO は run 12 の 3 行だけ。ロボットの値(results.txt の `## run 12` の
`SEL placeholder`・`isleaf0`・`isleaf1`)は p12.html の元の文字列と一字一句同じだった。ただし p12.html はもともと
ブラウザの直列化と同じ形(小文字のタグ・二重引用符・属性は書いた順・スクリプトで変えていない要素)なので、
「DOM の outerHTML を返す」のか「元の HTML の文字列を返す」のかを区別できない。区別する測定(単引用符や引用符の無い属性、
`&amp;` などの実体参照、スクリプトで変えた属性、入力後の INPUT、ブール属性)が無いので入れない。コーパスでは
1 ファイル(Uipathtutorials__Usecases/Beginners/FindChildren.xaml)の綴り `outerHtml` だけで、この綴りも測っていない
(属性名は綴りの完全一致で照合する)。その活動のセレクタは `{x:Null}`(Element で指定)なので、変換しても効果は 0。見直す条件: VM で上の区別する測定をしたとき。

## ループのゴールから A を外す(2026-12-20、ユーザーの決定)

A(共通の属性の包み)は上の「入れない」判断の記録をもって、ループのゴールから外して完了とする。D・B・C と合わせてゴールは達成。
見直す条件は上の節のまま(VM で ContinueOnError・DelayMS の意味を測ったとき)。

## outerHTML・WaitVisible を VM で測り直した(2026-12-20、知見340)

outerHTML は DOM の直列化だと分かったので変換した(上の「見送り」を置き換える)。WaitVisible は境界を測ったが、
覆い方・切られ方・大きさの組み合わせを 1 つの規則で説明できず、引き続き変換しない。ContinueOnError は
「要素が見つからないとき」だけ測ったので変換していない。DelayMS は Web の Click・Type Into で「操作の後に待つ時間」と
分かったので変換した(生成コードの TODO の行が 38 行減った。デスクトップ・Send Hotkey などは TODO のまま)。上の A の
節の見直しの条件のうち DelayMS は満たしたが、A の共通化はゴールから外したので行わない。

## Invoke Workflow File をプロジェクトの直下から解決する(2026-12-20、知見341)

呼び出し先を、呼ぶ側のフォルダではなくプロジェクトの直下から探す(`\` と `/` は同じ、大文字小文字は完全一致、
`.`・`..`・空の区切り・絶対パスは解決しない)。`project.json` が無い単位は直下が分からないので解決しない。
呼び出しを探す走査も入れ物の種類を並べるのをやめた(ForEachFileX などの中を見落としていた)。

指標: 単位 1000→976(呼ばれていると分かったファイルがプロジェクトの単位に入った)、変換し終えた 127→126、
拒否 109→147、TODO 764→703。「unresolved Invoke Workflow File」は含む 214→89・だけ 65→13。
拒否が増えたのは、呼び出し先まで届くようになり、その先の State Machine や未対応の式でプロジェクト全体を
拒否するようになったため(呼び出し先の拒否を単位の拒否にする扱いは前からのもの)。
変換し終えた単位の減り 2 件: 1 件はプロジェクトの単位に吸収、1 件(Stoplights - main.xaml)は project.json が無いため。

残りの未解決(91 種の文字列): ファイルが無い 41、`Framework\\X.xaml` のように `\` が 2 つ続く 74 か所(27 単位、
実機で未測定なので解決しない)、式で指定 13、project.json が無い 26、大文字小文字の違い 4。

## Log Message の Level を logging に対応させる(2026-12-20、知見341)

Trace→debug、Info→info、Warn→warning、Error→error、Fatal→critical。実機の実行ログでは Warn が Warning、
Fatal が Fatal(最も重い)で記録され、Trace は既定では記録されなかったので、Fatal は最も重い critical、
Trace は INFO 以上を記録する設定では出ない debug にした。

指標: 変換し終えた 126→144、TODO 703→685(単位 976・拒否 147 は同じ)。「Log Message with unconfirmed Level」は
含む 133・だけ 18 → 0。

## Out/InOutArgument を書き戻す(2026-12-20、知見341・342)

呼び出し先の関数は Out・InOut の値を辞書で返す(本体の最後と Return で)。呼ぶ側は `_invoke_out = F(...)` の後で
束ねた変数へ代入する。例外で終わると代入の行に進まないので書き戻さない(知見341)。Out は呼ぶ側の値を受け取らず
型の既定値から始まり、代入しなければ既定値が書き戻される(知見342、run 37)ので、仮引数にせず既定値で初期化する。
空白だけの束ね先(束ねていない)は書き戻さない。代入できない束ね先は書き戻さず TODO を残す。

指標: 変換し終えた 144→183、TODO 685→646(単位 976・拒否 147 は同じ)。「argument(s) … are Out/InOutArgument」は
含む 275・だけ 39 → 0。コーパスの生成コードに構文エラー・新しい例外は無い。書き戻す呼び出しは 155 か所。
`Return` が Finally のある TryCatch の中(または Finally の中)にあると、Python では Finally での Out への代入が
戻らない・例外を握りつぶすので TODO にした(コーパスに `ui:Return` は 0 か所)。

## Type Into で空白・タブ・改行を落とさない(2026-12-20、知見343)

pywinauto の `type_keys()` は既定で空白・タブ・`\n` を捨てていた。実機の Type Into(run 38)と同じく、空白→Space、
タブ→Tab、vbCr→Enter、vbLf→Ctrl+Enter を送る(`_pywinauto_type_keys_escape` で `{SPACE}`・`{TAB}`・`{ENTER}`・
`^{ENTER}` に変える)。TODO の数は変わらないので指標は同じ(変換し終えた 183・拒否 147・TODO 646)。

## 条件・反復対象の式を変換できないとき、拒否せず TODO にする(2026-12-20、知見344)

拒否 147→58(残りは State Machine 57・outputType 1)、TODO 646→735、変換し終えた 183 は同じ。拒否に隠れていた
TODO が数えられるようになり、「だけ」の数は下がった(例: `.Rows` の拒否 17/17 は、ほかの TODO と同じ単位に入る)。
コーパスの生成コードに構文エラーは無い。測り直した上位(だけ/含む、~/tmp/rank-r3.txt): State Machine 57/57、
GetRobotAsset 33/78、unresolved Invoke 18/119、AnchorBase 9/18、`.ToString(…)` 7/55、Log Message の Message 無し 6/88、
InvokeCode 6/34、GetQueueItem 6/14、Extract Structured Data(Web 以外)6/12。

## `Now`・`Today` の `.ToString(書式)`(2026-12-20、知見345)

カルチャに依らない指定子だけ変換した。変換し終えた 183→185、TODO 735→733(拒否 58 は同じ)。
「unsupported chained method call: .ToString(…)」は 含む 55・だけ 7 → 含む 9・だけ 1(受け手の型が分からないもの)。
新しい種類「DateTime.ToString specifier … depends on the culture」は 含む 19・だけ 4(`/`・`:`・`tt` など)。
コーパスの生成コードに構文エラーは無い。

## `# TODO:` の文面の見直し(2026-12-20、知見346)

単位 976、変換し終えた 185→184、拒否 58、TODO 733→734。減った 1 は If の条件をパーサーが読めず、黙って偽に
進んでいた単位(条件が無いときは止めるようにした)。C# の説明の行は種類に数えない。新しい種類「expression not
captured」含む 40・だけ 1(C# 以外は合成サンプル 3 単位)。TODO 行の長さの 90 パーセンタイル 483→260 字、
デザイナーの配置の属性を含む行 942→0。コーパスの生成コードに構文エラーは無い。

## Web の probe の範囲(2026-12-20、知見347)

変換は変えていない(単位 976、変換し終えた 184、拒否 58、TODO 734 は知見346 のまま)。Web を使う単位 122
(変換し終えた 40)の生成コードが呼ぶ Web ヘルパー 21 種のうち、probe のラベルを書く try の中で一度も動いていないもの
3→0(`_web_browser_page` 5 単位・`_web_close_page` 3 単位・`_web_close_tab` 8 単位を run 39 で比べた)。

## Catch の型(2026-12-20、知見348)

単位 976、変換し終えた 184、拒否 58、TODO 734(どれも変わらない)。知見76 の衝突の TODO は 含む 18・だけ 3 → 0。
新しい種類「TryCatch mixes a catch of System.Exception with …」含む 13・だけ 2、「Catch of <型> not converted」は型ごとに
分かれ WebException 含む 8、ExcelException 6、FileNotFoundException 4 など(だけ はどれも 0)。BusinessRuleException を
Exception より前に出す変更は数に表れない(前から TODO の無い出力だった)。コーパスの生成コードに構文エラーは無い。

## 日時の文字列化(2026-12-20、知見349)

単位 976、変換し終えた 184→188、拒否 58、TODO 734→730。「DateTime.ToString specifier … depends on the culture」は
含む 19・だけ 4 → 含む 2・だけ 0(ja-JP の `/`・`:`・`tt` を変換)。`"a" & Now`・`CStr`・`.ToString`・補間の日時は
前から TODO が付かなかったので数に表れない(出力の値が ja-JP の形に変わった)。コーパスの生成コードに構文エラーは無い。

## 引数と変数の既定値(2026-12-20、知見350)

単位 976、変換し終えた 188→183、拒否 58、TODO 730→735。減った 5 単位は既定値が C# の式の引数(新しい種類
「default value of argument … is not a VB expression」11 種、含む 23)。前は既定値を捨てて変換し終えた扱いだった。
変数の既定値の式を変換するようになり「VB expression failed to parse: New List(…)」など 20 種ほどが増えた(前は式を
文字列やリストにして黙って進んでいた。だけ はほぼ 0)。コーパスの生成コードに構文エラーは無い。
レビュー対応の後も同じ数(変換し終えた 183・TODO 735)。新しい種類「default value of variable … refers to a variable
declared at or after it」47 種、含む 52・だけ 0。

## 残りのずれと再レビュー(2026-12-20、知見351)

単位 976、変換し終えた 183、拒否 58、TODO 735(変わらない)。新しい種類はどれも、ほかの TODO もある単位にだけ出た:
「default value of variable … not read」(C# の既定値)16 種・含む 48、「Invoke Workflow File passes argument …, which …
does not declare」6 種・含む 12。「… refers to a variable declared at or after it」は消えた(先に型の既定値で初期化する)。
Catch の TODO の文面が「any exception in the Try stops the run instead」に変わった。コーパスの生成コードに構文エラーは無い。
レビュー対応の後も同じ数(変換し終えた 183・TODO 735)。

## 変数のスコープと Now・Today(2026-12-20、知見352)

単位 976、変換し終えた 183、拒否 58、TODO 735(変わらない)。コーパスの生成コードに構文エラーは無い。

## Date と文字列の比較(2026-12-20、知見353)

単位 976、変換し終えた 183、拒否 58、TODO 735(変わらない)。構文エラーは無い。

## 本体を包む Sequence の変数(2026-12-20、知見354)

単位 976、変換し終えた 183、拒否 58、TODO 735(数は同じ。種類の内訳は ~/tmp/r5/rank-d354.txt)。構文エラーは無い。

## 研修のサンプルの .NET の式(2026-12-23、知見355)

単位 976、変換し終えた 186、拒否 58、TODO 732(内訳は ~/tmp/r5/rank-d355.txt)。構文エラーは無い。

## 素通しを TODO にする(2026-12-23、知見356)

単位 976、変換し終えた 168、拒否 58、TODO 750(内訳は ~/tmp/r5/rank-356.txt)。構文エラーは無い。
以前の「変換し終えた」には、VB のメンバーをそのまま書いて実行すると AttributeError になる単位が含まれていた。
