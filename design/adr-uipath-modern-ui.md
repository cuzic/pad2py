# ADR — UiPath Modern UI Automation 活動（`uix:`）への対応

状態 — 採用（2026-11-30）

## 背景

UiPath の XAML 変換は、これまで Classic UI Automation（`ui:` 名前空間）だけを対象にしてきた。Modern UI Automation（`uix:` 名前空間、Modern Design Experience）は「v1 スコープ外」として Phase 8 に据え置き、`uix:` 名前空間の活動はすべて `UnknownActivityNode` として素通ししてきた。ロードマップ項目192では、`uix:` 名前空間全体を発見パスの候補から除外することも確定している。

一方で、新しい Studio の既定は Modern であり、実務で移行の対象になる XAML の多くは Modern 活動を含む。Modern の XAML 形はすでに実機で確定している（知見39）。

- 活動は `uix:` 名前空間（`http://schemas.uipath.com/workflow/activities/uix`）の別クラスである。Use Application/Browser は `uix:NApplicationCard`、Click は `uix:NClick`。
- Modern の UI 活動は必ず `uix:NApplicationCard` の `.Body` 配下に置かれる。`.Body` は `ActivityAction` と `DelegateInArgument`（`WSSessionData`）の形で、ForEach や ExcelApplicationScope と同じ構造である。
- ターゲットは `<uix:NClick.Target><uix:TargetAnchorable .../>` で表される。セレクタは `ScopeSelectorArgument`（ウィンドウ単位）と `FullSelectorArgument`（ウィンドウ配下の要素単位）の2層に分かれる。知見39の実例では、**どちらも同じ `TargetAnchorable` 要素の属性**として出現した。このほかに `FuzzySelectorArgument` があり、`SearchSteps="Selector, FuzzySelector, Image"` と `ImageBase64` も持つ。
- 列挙値の語彙が Classic と異なる。Modern は `ClickType="Single"` / `MouseButton="Left"`、Classic は `CLICK_SINGLE` / `BTN_LEFT`。

参照 — [知見39](uipath_xaml_findings.md) · [知見37・38（セレクタの意味論と実機検証）](uipath_xaml_findings.md) · [Phase 8 の決定](uipath_transpiler_roadmap.md) · [セレクタ変換](../dump_daemon/uipath_selector/__init__.py) · [Classic Click の生成](../dump_daemon/uipath_codegen/__init__.py) · [AttachWindow の透過ラッパー（知見153）](../dump_daemon/uipath_dsl/types.py)

## 決定

Phase 8 の「Modern はスコープ外」を撤回し、Modern UI Automation 活動を段階的に対応範囲へ加える。Classic のパーサーを拡張するのではなく、`uix:` 名前空間を別のディスパッチ系統として追加する。生成するコードは Classic と同じ pywinauto（UIA backend）の呼び出し連鎖とし、既存のセレクタ変換と値の生成部品を再利用する。

### 段階 A（本 ADR で実装する範囲）

実機で XAML 形を確認済みの `uix:NApplicationCard` と `uix:NClick` だけを対象にする。

1. **名前空間とディスパッチ** — `xaml_tree.py` に `UIX_NS` 定数を追加し、`_DISPATCH` に `(UIX_NS, "NApplicationCard")` と `(UIX_NS, "NClick")` を登録する。そのほかの `uix:` 活動はこれまでどおり `UnknownActivityNode` のまま残す。
2. **`NApplicationCard`** — 新しいノード `ModernApplicationCardNode` を `types.py` に追加する。保持するのは `display_name`、`attach_mode`、`open_mode`、カード側にターゲットアプリのセレクタやファイルパスがあればその生の値、`body` である。`.Body` の `ActivityAction` → `Sequence "Do"` は既存の抽出ヘルパー（OpenApplication/WindowScope と同じ）で展開する。
   - 生成は `AttachWindow`（知見153）と同じ**透過ラッパー**にする。スコープ変数は作らず、カードの情報はコメントとして出し、子は `_generate_body` で再帰的に生成する。透過ラッパーにできるのは、各ターゲットが自分の `ScopeSelectorArgument` を持っていて、自己完結的に解決できるからである。
   - アプリの起動（`OpenMode`/`FilePath` に基づく起動）は段階 A では実装しない。対象アプリが起動済みであることを前提にし、そのことを `# NOTE:` コメントで明示する。起動を必要とする値が明示されていても起動コードは作らず、カードの位置に `# TODO:` を出す。子の生成は続ける。
3. **`NClick`** — 既存の `ClickNode` を再利用し、Classic と同じ `_generate_click_body` を通す。そのためにパーサー側で次の正規化をする。
   - **セレクタの合成**：同じ `TargetAnchorable` の `ScopeSelectorArgument` と `FullSelectorArgument` をこの順に連結し、`ClickNode.selector` にする。連結結果は Classic の1本のセレクタと同じ形（`<wnd .../><wnd .../><ctrl .../>`）になり、`selector_text_to_pywinauto` にそのまま渡せる。どちらかが欠けている場合、値が `{x:Null}` か空の場合、変数参照など文字列リテラルでない場合は、セレクタを `None` にする。その結果、既存の「no selector captured」の `# TODO` に倒れる。`ScopeSelectorArgument` が無いときに祖先カードのセレクタで補うことは、実機で確認できていないので段階 A ではしない。
   - **列挙値の写像**：実機で確認できた値だけを Classic の語彙に写す。`ClickType`: `Single` → `CLICK_SINGLE`、`MouseButton`: `Left` → `BTN_LEFT`、`KeyModifiers`: `None` はそのまま。そのほかの値（`Double`、`Right` など）は写さず、生の値のまま `ClickNode` に入れる。そうすれば、既存の `_CLICK_TYPE_KWARGS` / `_MOUSE_BUTTON_KWARGS` に無い値として `# TODO` に倒れる。
   - **Modern 固有の情報は捨てない**：`ClickNode` に省略可能なフィールド `modern_target`（新しい dataclass `ModernTargetInfo`）を追加し、`FuzzySelectorArgument`、`SearchSteps`、`ElementType`、`FriendlyName`、未知の属性名の一覧を保持する。`ImageBase64` や `DesignTimeRectangle` などのデザイン時メタデータは値を保持せず、属性があったことだけを記録する。Base64 を生成コードやテスト出力に流さないためである。
   - **生成時の扱い**：`modern_target` があるときは、`_generate_click` が次の行を追加する。`# NOTE: Modern target — FuzzySelector/Image fallback (SearchSteps=...) not reproduced; strict selector only` の行と、Fuzzy セレクタ文字列をコメントにした行である。`NClick` と `TargetAnchorable` に既知でない属性があれば、その属性名を `# WARNING:` 行に列挙する。既知かどうかは、段階 A で確認済みの属性の許可リストで判定する。挙動に影響しうる未知の属性があっても `# TODO` にはしない。実際の XAML には版ごとに属性が増えるため、すべてを拒否すると変換が成り立たないからである。その代わり、警告で必ず目に見える形にする。
   - `TargetAnchorable` に Object Repository への参照（`Reference` 属性など）があり、セレクタの値がインラインに無い場合は、上記の規則でセレクタが `None` になり、`# TODO` に倒れる。`.objects/` の解決は段階 A の範囲外とする。
4. **カードの外にある `NClick`** — Studio では配置できない（知見39）。ただ、パーサーは文脈に依存しない作りにする。セレクタの合成は同じ要素の属性だけで完結するので、カードの外でも同じ規則で扱う。

### 段階 B 以降（本 ADR では方針だけを定める）

Classic で対応済みの UI 活動のうち、使われる頻度が高いものの Modern 版（`NTypeInto`、`NGetText`、`NHover`、`NKeyboardShortcuts`、`NSelectItem`、`NCheck`、`NCheckState`、`NGoToUrl` など。名前は推測で未確認）を、**活動ごとに実際の XAML を2件以上確認してから**追加する。確認方法は知見100の GitHub code search か、VM の `xaml_probe` とする。`CommentOut` で無効化されたものは証拠に数えない。属性の名前と列挙値の語彙は Classic から類推せず、確認した値だけを写す。Object Repository の解決、FuzzySelector の近似、アプリの起動は、それぞれ別の段階で扱う。

## 検証

- **フィクスチャ** — 知見39の XAML 抜粋から `NApplicationCard` → `Do` → `NClick` の最小の XAML を再構成し、`tests/fixtures/` に置く。`ImageBase64` は短いダミー値にし、再構成したものであることをファイル先頭のコメントに明記する。可能なら、GitHub 上の実際の Modern XAML（`uix:NClick` を含み、`CommentOut` で無効化されていないもの）を1件以上追加する。取得元の URL と取得日はテストの docstring に記録する。
- **パーサーのテスト（`tests/test_uipath_dsl.py`）**
  - `NApplicationCard` が新しいノードになり、`body` に `ClickNode` を持つこと。
  - セレクタが Scope と Full を連結したものになり、列挙値が Classic の語彙に写ること。
  - `modern_target` に Fuzzy と SearchSteps が入り、Base64 の値が入らないこと。
  - Scope か Full が欠けている場合や `Double`/`Right` の場合に、生の値が保持されること。
  - その他の `uix:` 活動が引き続き `UnknownActivityNode` になること。
- **生成のテスト（`tests/test_uipath_codegen.py`）**
  - 知見39の例から `Desktop(backend="uia").window(class_name='Notepad', title='Untitled - Notepad').child_window(class_name='Edit').child_window(title='Text Editor').click_input()` 相当の連鎖が生成されること。`app`、`aaname`、`role` については既存の WARNING が出ること。
  - NOTE、Fuzzy、WARNING の各コメントが出ること。
  - 欠落や未確認の値で `# TODO` に倒れること。
  - 生成コードが `compile()` を通ること。
- **回帰** — 既存の UiPath テストとリポジトリ全体のテストがすべて通ること。`uipath_codegen_coverage` の集計で、`uix:NApplicationCard`/`uix:NClick` が未対応から外れること。
- **実機での確認** — 段階 A の完了条件には含めない。VM の Notepad で生成コードを実行して確認できたら、新しい知見として記録する。

## ドキュメントの更新

- `uipath_xaml_findings.md` に新しい番号の知見を追記する。内容は、Phase 8 の決定を本 ADR で撤回したこと、セレクタの合成規則、列挙値の写像表、段階 A の範囲。知見39の本文は書き換えない（追記のみの規約）。
- `uipath_transpiler_roadmap.md` の Phase 8 にある「Object Repository / Modern selector」の項と、項目192の「`uix:` 名前空間全体を候補から除外」に、本 ADR への参照を追記して方針の変更を示す。
- `uipath_feature_catalog.md` の Tier E と B3、`uipath_migration_priorities.md` の該当箇所、`uipath_selector` の docstring（「Modern 活動は対象外」）を更新する。

## 結果

- 良い点 — 実務の Modern 製 XAML のうち、Click 系の操作が pywinauto のコードに変換されるようになる。セレクタの変換と Click の生成は Classic と共通のままで、検証済みの部品を再利用できる。
- 悪い点 — FuzzySelector と画像によるフォールバックを再現しないので、Strict セレクタが実行時に一致しない環境では、Classic より失敗しやすい。これは NOTE コメントで利用者に見えるようにする。`ClickNode` に Modern 固有のフィールドが加わるので、Classic のノードがわずかに複雑になる。
- 代替案 — (1) Modern 専用のノード型と生成関数を一から作る。値の写像を生成側に閉じ込められるが、`_generate_click_body` の検証済みの分岐（CursorPosition、DelayBefore、TODO への倒し方）を二重に保守することになるので採らない。(2) 祖先カードのセレクタを文脈として渡して合成する。実例ではターゲット自身が Scope を持っていて不要であり、未確認の推測を持ち込むことになるので段階 A では採らない。
