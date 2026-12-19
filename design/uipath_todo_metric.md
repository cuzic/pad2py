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
