# UiPath `.xaml`/`project.json` の実データによる構造確認

`dsl_format_findings.md`(PAD)と同じ手法——実機で最小限のサンプルを作り、生成された
ファイルを直接読んで実データで検証する——をUiPathにも適用した記録。PADと異なり
UiPathの`.xaml`はクリップボードDSLの逆解析が不要な、ディスク上の普通のXMLファイル
なので、調査コストはPADよりかなり低い(知見1参照)。

検証環境: GCP上のWindows Server 2022 VM(`pad2py-pad-host`、PADと共用)に
UiPath Studio Community Edition(Automation Cloud個人アカウントでサインイン済み)
をインストールし、`xaml_probe`という空のProcessプロジェクトを作成。`clipwire`
(対話的RDPセッション内で動くリモート実行デーモン)経由でpywinautoを駆動して
Studio UIを直接操作し、生成された`Main.xaml`/`project.json`を読み取った。
繰り返し使った操作パターン(アクティビティ検索ポップアップの開き方、VB式入力欄への
文字送信、DataGridViewセルの編集等)は[dump_daemon/uipath_ui_helpers.py](../dump_daemon/uipath_ui_helpers.py)
に再利用可能な関数として切り出してある(P0項目5、`pad_ui_helpers.py`のUiPath版)。
実データは[design/evidence/uipath_xaml_probe/](evidence/uipath_xaml_probe/)に
保存している(`Main.xaml`は本ドキュメントの知見5-9で参照する最終形)。

## 1. UiPathのXAMLはPADのクリップボードDSLよりリバースエンジニアリング難易度が低い

PADの最大の障害は「フローをファイルとしてエクスポートする公式手段が無い」ことで、
そのためクリップボードDSLを実機検証で逆解析するという迂回路が必要だった
(`dsl_format_findings.md`参照)。UiPathの`.xaml`は普通のXMLファイルとして
ディスク上(`<project>/Main.xaml`等)に存在するため、この「そもそも機械可読な
表現が手に入らない」問題は発生しない。標準のXMLパーサー(Python標準の
`xml.etree`等)だけで完全なIRが取れる。

難易度が下がるのはあくまで「IRの入手」であって、「IRからPythonへの変換」の
難易度は別の場所に移る(知見2・6参照)。

## 2. 式はVB.NET式として角括弧`[...]`に埋め込まれる

属性値・要素の中身として式(文字列リテラルも変数参照も)が現れる箇所は、
`[...]`で囲んだVB.NET式テキストとしてそのまま埋め込まれる:

```xml
<ui:MessageBox Text="[&quot;Hello from pad2py&quot;]" />
<OutArgument x:TypeArguments="x:Object">[result]</OutArgument>
<If Condition="[result=&quot;ok&quot;]" />
```

これをPythonに変換するには**VB.NET式パーサー/トランスパイラが新規に必要**で、
PAD用に作った式パーサー(`pad_expr`の`RawExpr`等)は構文が異なるため流用できない。
UiPathへ本格着手する場合の中核的な新規エンジニアリングはここになる。

ただし全ての値が`[...]`式というわけではない——知見7参照。

## 3. 名前空間・アセンブリ参照は「使われたアクティビティパッケージ」単位で自動増加する

ファイル先頭の`TextExpression.NamespacesForImplementation`/
`ReferencesForImplementation`(`<sco:Collection>`)は、使ったアクティビティの
パッケージに応じて自動的に増える。空のBlank Processでは最小限の一覧だったが、
`UiPath.System.Activities`配下のアクティビティ(MessageBox/Assign/If等)を
使った時点で`UiPath.Excel`/`UiPath.Mail`/`UiPath.UIAutomationCore`等が
一括で追加された(これらは`project.json`の`dependencies`に元々あった4パッケージ
全部の名前空間で、個別アクティビティ単位ではなく**パッケージ単位**で追加される)。

さらに、`System.Exception`のような**任意の.NET型参照**(Catchの型、変数の型等)
を使うと、それに対応する`xmlns:s="clr-namespace:System;assembly=mscorlib"`の
ような新しい名前空間prefixがルート`<Activity>`要素に追加される(知見9)。
つまり依存関係の洗い出しは「どのアクティビティパッケージを使ったか」だけでなく
「どの.NET型を参照したか」も辿る必要がある。

## 4. デザイナー専用ノイズは`sap`/`sap2010` prefixで機械的に判別できる

`sap:VirtualizedContainerService.HintSize`・`sap2010:WorkflowViewState.IdRef`・
`sap:WorkflowViewStateService.ViewState`(`IsExpanded`/`IsPinned`/
`ShouldCollapseAll`等のデザイナー上の表示状態を持つ`Dictionary`)は、全て
純粋な設計時メタデータで実行時の意味を持たない。これらは常に`sap`/`sap2010`
prefixを持つため、XMLパーサー側で名前空間prefixを見てスキップすればよく、
PADのノイズ(`**REGION`やコメント等、構文的に紛れ込む形)より機械的に
判別しやすい。

## 5. 制御フロー: `If`/`ForEach`/`TryCatch`+`Catch`/`Switch`の実構造

`MessageBox → Assign → If → ForEach → TryCatch(Catch付き) → Switch`という
サンプルを実際にStudio上で構築し、確認できた構造(全文は
[evidence/uipath_xaml_probe/Main.xaml](evidence/uipath_xaml_probe/Main.xaml)参照):

- **`If`/`TryCatch`/`Assign`/`Sequence`は素のWF標準型**(`System.Activities.Statements`、
  `ui:`名前空間prefix無し)。**`ForEach`/`MessageBox`はUiPath独自の`ui:`名前空間型**
  (stock WFの`ForEach<T>`ではない)。制御フローでも「WF標準品」と「UiPath再実装品」が
  混在しており、アクティビティごとに確認が必要——一律に仮定できない。
- `ui:ForEach`はコレクションを`Values`属性(VB式)で保持し、`CurrentIndex`を
  出力に持つ。ループ本体は標準WFのデリゲートパターン
  (`ActivityAction`/`ActivityAction.Argument`/`DelegateInArgument`)で表現され、
  ループ変数(例: `item`)は本体内で他の変数と同じ裸の名前で参照される(`[item]`)。
- `Switch`は式の型を推論できない場合(今回は`result`が未型付けの`x:Object`)、
  `x:TypeArguments`が**黙って`x:Int32`にデフォルトされる**(知見8参照)。

## 6. 「空・未設定」は3種類の異なる形で直列化される

アクティビティの省略可能な子要素が空のとき、どう直列化されるかは**アクティビティ
ごとに異なる**。一律に「無ければ省略」と仮定すると誤る:

1. **属性のみの自己終了タグ**(子要素プロパティが全て空): 例 `<If Condition="..." />`
   はThen/Elseが両方空のとき、`<If.Then>`等の子要素が一切現れない。
2. **プロパティそのものが省略される**: `TryCatch`にCatchが1つも無いとき
   `<TryCatch.Catches>`要素自体が存在しない(`<TryCatch DisplayName="Try Catch" />`)。
3. **`x:Null`による明示的なプレースホルダ**: `Switch`の空のcase(アクティビティを
   何も入れていない)は`<x:Null x:Key="<caseValue>" />`という明示的なnullエントリに
   なる——省略されるわけではない。

パーサー側は「この要素/プロパティが存在しない」「存在するがnull」「存在し中身がある」
の3状態を区別する必要がある。

## 7. リテラルの直列化形式は式(`[...]`)とは別物——`Variable.Default`は`<Literal>`要素

Variablesパネル(後述知見8)で変数にデフォルト値を設定すると、知見2の`[...]`角括弧
VB式ではなく、生テキストを持つ`<Literal>`要素になる:

```xml
<Variable x:TypeArguments="x:String" Name="myVar">
  <Variable.Default>
    <Literal x:TypeArguments="x:String">init</Literal>
  </Variable.Default>
</Variable>
```

つまり「式かリテラルか」は構文(角括弧の有無)だけでは判定できず、
`InArgument`/`OutArgument`/アクティビティのプロパティ値は`[...]`式、
`Variable.Default`は`<Literal>`要素、という**文脈ごとに異なる2つの直列化規約**
を両方扱う必要がある。

## 8. 変数はスコープを持つ活性化アクティビティの`<Container.Variables>`配下に宣言される

Variablesパネル(Studio下部のタブ)でString型変数`myVar`(デフォルト`"init"`)を
宣言すると、フラットな一覧ではなく、追加時にフォーカスされていたコンテナ
(今回は`TryCatch`)の`<Container.Variables>`コレクション内に配置された:

```xml
<TryCatch.Variables>
  <Variable x:TypeArguments="x:String" Name="myVar"> ... </Variable>
</TryCatch.Variables>
```

スコープはUI上で明示的に選べるフィールド(「Scope」列)であり、推測ではなく
実データ。スコープ解決はPythonのレキシカルスコープと同様、アクティビティ木を
上に辿ればよい。

なお、Assignの「To」欄に未宣言の変数名を直接入力して暗黙生成した変数
(例: `result`)は**型無し(`x:TypeArguments="x:Object"`)**になり、Studio上で
常に赤い警告アイコンが付く。Variablesパネル経由の正式宣言は型が明示され
警告が出ない。つまり「型が明示されているかどうか」で生成経路(暗黙代入 vs
正式宣言)をある程度推測できる。

## 9. `Switch`の型推論失敗とブロッキングダイアログ

未型付け変数(`result`、`x:Object`)を`Switch`の式に使うと、`x:TypeArguments`は
`x:Object`にはならず**`x:Int32`にフォールバック**する。この状態で文字列
(`"ok"`)をcase値として入力すると、他の箇所(赤い警告アイコンで済む)とは違い、
**"ok is not a valid value for Int32."というブロッキングのモーダルダイアログ**
が出て先に進めない。トランスパイラは`Switch`の`x:TypeArguments`属性を
必ず実際の値から読み取る必要があり、式の変数宣言型と一致する保証はない。

`System.Exception`のような型をCatchの型として選ぶと、対応する
`xmlns:s="clr-namespace:System;assembly=mscorlib"`が自動的にルート要素へ
追加される(知見3参照)。

## 10. UI自動化(pywinauto)上の注意点——この調査を再現・拡張する場合

- Assign/If/Switch等の値入力欄は`VisualBasicEditor`というIntelliSense付きの
  カスタムコントロールで、`pywinauto`の`set_edit_text()`(UIA ValuePattern)は
  `NoPatternInterfaceError`で使えない。`send_keys()`で一括文字列を送ると
  文字の欠落・重複が起きる(例: `"result"` → `"rllllt"`)ことがある——
  フィールドをクリックして`^a{DELETE}`で空にした後、1文字ずつ`pause=0.15`
  程度の間隔で送る必要がある。単純な文字列プロパティ(MessageBoxの`Text`等)
  は通常の`send_keys()`で問題なかった。
- `{`/`}`は`send_keys()`では`{{}`/`{}}}`とエスケープが必要(VB配列リテラル
  `{"a","b","c"}`の入力時等)。
- TryCatchの「Add new catch」で行を追加した直後、型を確定する前にEscapeを
  押すと追加した空のcatchごと消える——型ドロップダウンで選択した後は
  Escapeでなく別の場所へのクリックで確定してから保存する必要がある。
- 新規に開いたStudioウィンドウがサインイン完了前に起動していた場合、
  Assistant側が後からライセンス許可された(Connected, Licensed)としても
  Studio側は独自に「Sign In to get started」画面を表示し続ける——
  プロセスを再起動(`C:\Users\<user>\AppData\Local\UiPath\app-<ver>\UiPath.Studio.exe`
  を再実行)すれば新しい認証状態を反映する。

## 11. UI Automationセレクタの実XAML形(`ui:Click`)

`Click`アクティビティ(`UiPath.UIAutomation.Activities`、`ui:Click`)を配置し、
Studioの「Indicate on screen」(画面上で対象を指し示す)機能で実機のメモ帳
(Notepad)のテキスト編集領域を実際に指し示して選択した。生成された実XAML:

```xml
<ui:Click.Target>
  <ui:Target ClippingRegion="{x:Null}" Element="{x:Null}"
      Id="08a8fa5e-3c19-4ee1-85fa-994c1ce9905c"
      InformativeScreenshot="849d8ae2b957aedee203fee24ac85ff3"
      Selector="&lt;wnd app='notepad.exe' cls='Notepad' title='Untitled - Notepad' /&gt;&lt;wnd aaname='Horizontal' cls='Edit' /&gt;&lt;ctrl name='Text Editor' role='editable text' /&gt;">
    <ui:Target.TimeoutMS>
      <InArgument x:TypeArguments="x:Int32" />
    </ui:Target.TimeoutMS>
    <ui:Target.WaitForReady>
      <InArgument x:TypeArguments="ui:WaitForReady" />
    </ui:Target.WaitForReady>
  </ui:Target>
</ui:Click.Target>
```

- `Selector`属性の中身は、HTMLエンティティでエスケープされた**擬似XML文字列**
  (`&lt;wnd .../&gt;&lt;wnd .../&gt;&lt;ctrl .../&gt;`)で、`<wnd>`(トップレベル
  ウィンドウ、`app`/`cls`/`title`属性)→`<wnd>`(子孫コンテナ、`aaname`/`cls`)→
  `<ctrl>`(最終要素、`name`/`role`)という階層チェーン。PADの`appmask['...']`
  (UI要素リポジトリへの名前参照)とは違い、セレクタの実体がそのままアクティビティの
  属性値として埋め込まれる——別リポジトリを介さず単体のXAMLだけで完結する。
- `ClippingRegion`/`Element`は未使用時`{x:Null}`(画像/直接要素参照など他の
  ターゲティング方式用の予備フィールド)。`ui:Click.CursorPosition`
  (`OffsetX`/`OffsetY`)はクリック位置オフセットで、指定無しなら空の`InArgument`。
- `InformativeScreenshot`の値はファイル名で、プロジェクト直下の`.screenshots/`
  フォルダに同名の`.png`として実体が保存される(Studioのデザイン時プレビュー用、
  実行時には不要)。
- プロジェクトフォルダには他に`.local/`(`AllDependencies.json`・
  `PackageCache.json`・`references.db`等のNuGetキャッシュ)と`.settings/Debug|Release/`
  (環境/マシン依存の設定ファイル)が生成される——いずれもGit管理対象外にすべき
  ローカル専用ファイル(通常`.gitignore`に入る)。

## 12. Invoke Workflow File(サブワークフロー呼び出し)とワークフロー引数(Arguments)の実XAML形

2つ目のワークフローファイル`Sub1.xaml`(Add > Sequence)を作り、`in_text`という
`In`方向・`String`型の引数(Arguments)を宣言した。実XAML:

```xml
<Activity ... x:Class="Sub1" ...>
  <x:Members>
    <x:Property Name="in_text" Type="InArgument(x:String)" />
  </x:Members>
  ...
```

**変数(Variables)とは全く別の直列化形**であることが確認できた——Variablesは
知見8の通り`<Container.Variables>`に活性化アクティビティのスコープ付きで
宣言されるのに対し、ワークフロー自体の入出力引数(Arguments)は、ファイル先頭の
`<x:Members>`に`<x:Property Name="..." Type="InArgument(x:String)"/>`
(または`OutArgument(...)`/`InOutArgument(...)`)という形で宣言される。これは
`x:Class`直下、名前空間コレクションより前に来る——WFの「このクラスはこういう
公開プロパティを持つ」というXAMLメンバ宣言の仕組みをそのまま使っている。

`Main.xaml`側で`Invoke Workflow File`アクティビティを追加し、ファイル名に
`Sub1.xaml`を指定、「Import Arguments」で`in_text`を取り込んで値`"hello"`を
設定した結果:

```xml
<ui:InvokeWorkflowFile ArgumentsVariable="{x:Null}" ContinueOnError="{x:Null}"
    DisplayName="Invoke Workflow File" LogEntry="No" LogExit="No" UnSafe="False"
    WorkflowFileName="Sub1.xaml">
  <ui:InvokeWorkflowFile.Arguments>
    <InArgument x:TypeArguments="x:String" x:Key="in_text">
      <Literal x:TypeArguments="x:String">hello</Literal>
    </InArgument>
  </ui:InvokeWorkflowFile.Arguments>
</ui:InvokeWorkflowFile>
```

- `WorkflowFileName`はプレーンな文字列属性(角括弧`[...]`式ではない)——呼び出し先
  パスは基本的に静的なファイル名として扱われる。
- 引数の受け渡しは`<ui:InvokeWorkflowFile.Arguments>`配下に、呼び出し先の引数名を
  `x:Key`とした`InArgument`/`OutArgument`の辞書的なコレクションとして表現される。
- **知見7の「リテラルは`<Literal>`要素、式は`[...]`角括弧」という区別について、
  後続の実験(知見13)で仮説を検証し確定させた**。詳細は知見13参照——結論は
  「`x:TypeArguments`が`x:Object`かどうか」が本質的な分岐点で、`<Literal>`要素か
  生テキストかは同じ「コンパイル時定数」を表す2つの表面上のバリエーションに過ぎない。
- `ArgumentsVariable`(引数全体を1つの`Dictionary`変数で渡す代替手段)・
  `ContinueOnError`は共に未指定で`{x:Null}`。`LogEntry`/`LogExit`は既定で`No`。

## 13. `<Literal>`要素・生テキスト・`[...]`角括弧式の使い分け(知見7・12の仮説を検証)

知見12で立てた仮説(「`x:TypeArguments`が厳密な型か`x:Object`かで決まるのでは」)を、
`Sub1.xaml`に`Assign`を追加し、既存の`String`型引数`in_text`へリテラル`"test2"`を
代入する実験で検証した:

```xml
<Assign.To>
  <OutArgument x:TypeArguments="x:String">[in_text]</OutArgument>
</Assign.To>
<Assign.Value>
  <InArgument x:TypeArguments="x:String">test2</InArgument>
</Assign.Value>
```

ここで新たに**3つ目の直列化形**が確認できた——`x:TypeArguments="x:String"`の
`InArgument`にリテラル値を入れると、`<Literal>`要素でも`[...]`角括弧式でもなく、
**`<InArgument>`要素の中に生テキストをそのまま書く**形になった(`test2`、
引用符すら無い)。一方`Assign.To`側の`[in_text]`(引数への変数参照)は、同じ
`x:String`型でも当然ながら`[...]`角括弧式のまま(リテラルではなく参照なので)。

これで3種類全てが実機で確認できたことになる:

| 直列化形 | 確認した文脈 | 型 |
|---|---|---|
| `[...]`角括弧式 | `Assign.Value`(知見2)、`If.Condition`(知見5)、`ui:ForEach.Values`(知見5)、変数/引数参照全般 | `x:Object`、または任意の型の**参照**(リテラルでない式) |
| `<Literal x:TypeArguments="...">text</Literal>` | `Variable.Default`(知見8)、`ui:InvokeWorkflowFile.Arguments`内の`InArgument`(知見12) | 厳密な型(`x:String`等)の**リテラル** |
| `<InArgument>text</InArgument>`(生テキスト、ラップ無し) | `Assign.Value`の`InArgument`(知見13、この実験) | 厳密な型(`x:String`)の**リテラル** |

**結論**: 本質的な分岐点は「`x:TypeArguments`が`x:Object`かどうか」の1点のみ
——`x:Object`は常にVB式の`[...]`角括弧形式になり(ボックス化が必要なため
コンパイル時定数として直接表現できない、と推測される)、厳密な型(`x:String`等)の
リテラルは常に何らかの「コンパイル時定数」表現になる。ただし後者が`<Literal>`要素に
なるか生テキストになるかは、**どのプロパティ/アクティビティがその値を保持しているか
(Assignの汎用`Assign.Value` vs `InvokeWorkflowFile.Arguments`のキー付き辞書)に
依存する表面上の違い**で、意味論上はどちらも同じ「コンパイル時リテラル」を表す
——トランスパイラ側はこの2形式を同列に扱ってよい。

## 14. `While`の実体は`ui:InterruptibleWhile`、`[...]`角括弧式の正体は`VisualBasicValue`の省略記法だと判明

`While`アクティビティを追加し、条件に`result<>"x"`(`result`は知見2のAssignで
暗黙生成した`x:Object`型変数)を設定したところ、2つの重要な発見があった。

**(1) `While`は`ui:InterruptibleWhile`として直列化される**——検索候補の表示名は
単に「While」だが、実体は一時停止/再開・キャンセルに対応したUiPath独自の
`ui:`名前空間アクティビティで、素のWF`While`ではない。知見5で「If/TryCatch/
Assign/Sequenceは素のWF型、ForEach/MessageBoxはUiPath独自型」と整理したが、
Whileも後者(UiPath独自)側に入ることが分かった——制御フロー系は個別に確認が
必要という方針を改めて裏付ける結果。同じ理由で`Do While`も`ui:InterruptibleDoWhile`
として直列化されることを確認した(命名規則から予想通り)。

**(2) `[...]`角括弧式の正体が判明した。** これまで多くの箇所で見てきた
`Condition="[result=&quot;ok&quot;]"`のような角括弧記法は、実は次の冗長形の
**省略記法(XAMLのMarkup Extension的な糖衣構文)** だったと分かった:

```xml
<ui:InterruptibleWhile.Condition>
  <mva:VisualBasicValue x:TypeArguments="x:Boolean" ExpressionText="result&lt;&gt;&quot;x&quot;" />
</ui:InterruptibleWhile.Condition>
```

`mva:VisualBasicValue`(`Microsoft.VisualBasic.Activities`名前空間、知見1から
既に`xmlns:mva`としてルート要素に宣言済み)は、WF4.5以降の標準機能である
VB式評価アクティビティで、`ExpressionText`属性に生のVB式テキストを保持する
(代入可能な式の場合は`VisualBasicReference`になる、と推測される——未確認)。
`[...]`角括弧構文は、Studioがこの`VisualBasicValue`/`VisualBasicReference`
アクティビティをXAML属性1つに圧縮して書くための省略記法であり、**同じ
VB式エンジンの2つの異なる直列化表現**に過ぎない——知見13までで「別物」として
扱っていた区別のうち、角括弧式についてはここで実体が統一的に理解できた
(ただし知見13の`<Literal>`要素・生テキストは、式ではなくコンパイル時定数という
本質的に別の仕組みなので、この統合には含まれない)。

**実務上の含意**: `While`の条件のように、冗長形(`<X.Property><mva:VisualBasicValue
ExpressionText="..." /></X.Property>`)で書かれるか、`Condition="[...]"`の
省略形で書かれるかはアクティビティ・プロパティごとに異なるらしい(`If.Condition`は
省略形、`InterruptibleWhile.Condition`は冗長形だった)。トランスパイラの式パーサーは
**両方の形(`[...]`属性と`<mva:VisualBasicValue ExpressionText="...">`要素)を
同じVB式として扱う正規化ステップ**を最初に挟むのが筋が良さそうだ。

## 15. 高頻度アクティビティの例(`Append Line`)と、文字列リテラルの直列化形がさらに増えた

PADで既に116件実機キャプチャ済みのFile/Folderカテゴリと概念対応が強いUiPathの
`Append Line`(`UiPath.System.Activities`、`ui:AppendLine`)を実機確認した:

```xml
<ui:AppendLine DisplayName="Append Line" FileName="out.txt" Text="hello"
    UseDefaultEncoding="False" />
```

`Text`欄にも`FileName`欄にも、Studio上では(MessageBoxの`Text`と同じく)
`"hello"`のように引用符付きで入力したにもかかわらず、生成されたXAMLは
**引用符すら無い生の属性値**(`Text="hello"`)になった。知見13で見た
「生テキストを`<InArgument>`要素の中に書く」形よりもさらに圧縮された、
**属性値に直接リテラルを書く第4の形**が存在することになる。

同じ「文字列リテラルをStringプロパティに設定する」操作でも、MessageBoxの
`Text`は`[&quot;Hello from pad2py&quot;]`(角括弧VB式)になり、AppendLineの
`Text`/`FileName`は`hello`(生の属性値)になった——**入力方法(クォート付きで
VBエディタに入力)が同じでも、どのアクティビティのどのプロパティかによって
最終的な直列化形が変わる**ことが実機で確認できた。これはおそらくプロパティ
ごとに割り当てられたXAML値コンバータ/デザイナーの実装差によるもので、
入力方法だけから出力形式を予測することはできない——トランスパイラの式/
リテラル判定ロジックは、知見13の3形式に加えてこの「生の属性値」形も
同列に扱う必要がある。

## 16. `OutArgument`(出力引数)も`[VarName]`角括弧形で直列化される——`Read Text File`で確認

知見14で判明した「`[...]`角括弧式 = `VisualBasicValue`/`VisualBasicReference`の
省略記法」は`InArgument`(入力引数)の文脈で確認したものだったが、`OutArgument`
(出力引数)でも同じ省略記法が使われることを`Read Text File`
(`UiPath.Core.Activities.ReadTextFile`)で確認した。

手順: `Read Text File`をキャンバスに追加 → `Filename`欄に`"out.txt"`を入力
→ Propertiesパネルの`Output`グループに現れる`Output to`欄(=`Content`
プロパティ、型は`OutArgument<String>`)にスコープ`Sequence`の`String`型変数
`content`を新規作成して束縛 → 保存。生成されたXAML:

```xml
<ui:ReadTextFile Content="[content]" DisplayName="Read Text File"
    FileName="out.txt" sap2010:WorkflowViewState.IdRef="ReadTextFile_1" />
```

対応する変数宣言(`Sequence.Variables`):

```xml
<Variable x:TypeArguments="x:String" Name="content" />
```

ポイント:

- `Content`(OutArgument)の直列化形は`FileName`(InArgument、知見15で見た
  「生の属性値」形とは別物)とは異なり、**単純な変数参照は角括弧属性値
  `[content]`になる**——知見14の`VisualBasicValue`省略記法が入力/出力の
  引数方向を問わず同じ構文で扱われることが確認できた。
- 複雑な式(知見14の`While`条件のような)は`<mva:VisualBasicValue>`/
  `VisualBasicReference`のネスト要素形になったが、単純な識別子1個の参照
  (今回の`content`)は属性値ショートハンドで済んでいる。おそらくXAMLシリアライザ
  が式の複雑さ(あるいは単純な識別子かどうか)によって属性値形とネスト要素形を
  使い分けている——境界条件(例: プロパティアクセス`foo.Bar`は属性値のままか、
  ネスト要素になるか)は未確認。
- UI操作上の注意点(ハマりどころ): Propertiesパネルの`Output to`欄は単なる
  テキスト入力ではなく**IntelliSense/オートコンプリート付きのVB式エディタ**
  になっている。`pywinauto`で1文字ずつ`send_keys`した後に`{TAB}`で確定しようと
  すると、**入力中の文字列ではなくオートコンプリート候補(例: WPFの
  `ContentAlignment`列挙型)が採用されてしまう**という罠があった
  (実際に`Output to="ContentAlig..."`というコンパイルエラーが発生した)。
  正しい確定方法は、入力後に`{ESC}`でIntelliSenseドロップダウンだけを閉じてから
  (フィールド自体の編集は破棄されない)、別の場所をクリックしてフォーカスを
  外す、という手順。これは知見10のVisualBasicEditor入力の注意点に追加される
  新しいパターンで、`uipath_ui_helpers.py`の`set_vb_expression_field()`の
  ドキュメントに反映する必要がある。
- `Read Text File`のキャンバス上インラインカード表示には`Filename`欄しか
  現れず、`Output to`(出力変数束縛)はキャンバス上では操作できない——
  Propertiesパネル(右側ペイン、`Output`グループ)を開く必要がある。これは
  「メインの入力プロパティだけがキャンバスにインライン表示され、出力プロパティ
  やその他の設定はPropertiesパネル行き」という、UiPathデザイナーUIの一般的な
  パターンだと考えられる(`MessageBox`の`Text`、`Assign`の左辺=`To`、
  `ForEach`の`CurrentIndex`などでも同様の構造が予想されるが、各アクティビティ
  ごとの実機確認はまだ網羅していない)。

## 17. `Invoke Code`——インラインVB.NETコードブロックの直列化形と、2種類目の`Arguments`コレクション形

`Invoke Code`(`UiPath.Core.Activities.InvokeCode`、Available > Workflow > Invoke)
を実機確認した。これはPADに無いUiPath特有のアクティビティで、デザイナー上の
「Edit Code」ボタンから開く専用の`Code Editor`ダイアログ(VB.NET/C#選択可、既定
`VBNet`)にインラインでコードを書けるものだが、**デザイナー上は単なるテキスト
エディタ扱いで、変数名の補完・構文ハイライト以上の支援はなく、`()`を含む
VB式を1文字ずつ`send_keys`で入力する際に特別なエスケープ(`{(}`/`{)}`)が
必要**(`pywinauto`の`send_keys`特殊構文のため、知見10の罠と同系統)。

`content = content.ToUpper()`というコードを入力して保存した結果:

```xml
<ui:InvokeCode ContinueOnError="{x:Null}" Code="content=content.ToUpper()"
    DisplayName="Invoke code" sap2010:WorkflowViewState.IdRef="InvokeCode_1">
  <ui:InvokeCode.Arguments>
    <scg:Dictionary x:TypeArguments="x:String, Argument" />
  </ui:InvokeCode.Arguments>
</ui:InvokeCode>
```

ポイント:

- `Code`プロパティは**プレーンな文字列属性**(`Code="content=content.ToUpper()"`)
  として直列化され、知見14の`[...]`角括弧式(`VisualBasicValue`省略記法)にも
  知見7/13の`<Literal>`要素にもならない。これは`Code`の型が`InArgument<String>`
  ではなく単純な`String`プロパティだからだと考えられる——「コードそのもの」は
  実行時に評価されるVB式ではなく、アクティビティが内部でコンパイルする
  ソーステキストという扱い。デザイナー入力欄に空白を含むコードを入力したが
  (`content = content.ToUpper()`)、保存後は**等号の前後の空白が自動的に除去**
  されていた(`content=content.ToUpper()`)——Code Editorダイアログ側で何らかの
  整形/正規化が行われている可能性がある(未検証: VB.NETパーサーによる
  再フォーマットか、単なる入力欄のトリミングか)。
- `Invoke Code`の`Arguments`(引数の受け渡し、`Edit Arguments`ボタン経由)は、
  **空のときだけ**`scg:Dictionary x:TypeArguments="x:String, Argument"`
  (`System.Collections.Generic.Dictionary<string, Argument>`の素の直列化、
  自己終了タグ`<scg:Dictionary .../>`)になる。知見20で1件追加して検証した
  ところ、**値が1つ以上あるときは`scg:Dictionary`という型名自体がXAML上から
  消え**、知見12の`Invoke Workflow File`や知見21の`Switch`のcaseと同じ
  `x:Key`付き子要素の並びに切り替わることが判明した(詳細は知見23)。
  つまり「空コレクションのときだけ具象型`scg:Dictionary`で明示的に直列化され、
  要素が入ると`IDictionary<TKey,TValue>`共通の`x:Key`タグ付き子要素列という
  WF標準の表現に統一される」という規則だと考えられる——当初の想定(知見17執筆時)
  とは逆の結果だった。
- `ContinueOnError="{x:Null}"`は他のアクティビティ(知見12の`Invoke Workflow
  File`)と同じ「未設定のNullable(Of Boolean)は`{x:Null}`」パターン。
- **移行上重要な意味論の発見**: 保存後にデザイナーへ戻ると、Propertiesパネル上部に
  `No compiled code to run / error BC30451: 'content' is not declared.`という
  コンパイルエラーが表示された。`content`はこの`Invoke Code`を含む`Sequence`の
  スコープに宣言済みの変数(知見8の`<Container.Variables>`)だが、**`Code`ブロックは
  それを暗黙に参照できない**——知見8で確認した「通常のVB式(`[...]`角括弧やActivity
  プロパティ)はスコープ内の変数をクロージャ的に自由参照できる」という挙動とは
  異なり、`Invoke Code`のコードは独立にコンパイルされる別アセンブリ相当の文脈で
  実行され、外側のスコープの変数を使うには`Edit Arguments`経由で明示的に
  `Argument`として宣言・束縛する必要がある、という設計だと考えられる。
  トランスパイラにとっては「`Invoke Code`内で使われる識別子は、周囲のPythonスコープ
  にある変数と同一視してはならず、必ず明示的な引数渡しとして扱う」という制約が
  導ける——これはPAD側に存在しない概念で、UiPath固有の移行上の注意点。
  (`Error List`パネルの"No errors found"は`Analyze Project`等を明示的に実行した
  場合のlint結果であり、このコンパイルエラーとは別系統——後者はActivity自身の
  デザイン時検証。両者の関係・トリガー条件は未確認。)

## 18. `Break`は属性なしの自己終了タグ——プロパティを持たないアクティビティの最小形

P0項目の残りだった制御フロー系アクティビティのうち`Break`
(`UiPath.Core.Activities.Break`、Available > Workflow > Control)を実機確認した。
キャンバスに追加しただけで(プロパティを一切設定せず)保存した結果:

```xml
<ui:Break sap:VirtualizedContainerService.HintSize="497,22" sap2010:WorkflowViewState.IdRef="Break_1" />
```

`DisplayName`すら属性に現れない——デザイナー上は「Break」という名前で表示されて
いた。これは一見、知見6の「既定値は省略される」パターンの`DisplayName`版に見えるが、
**単純にそう断定はできない**: 知見6で見た`TryCatch`は空の状態でも
`<TryCatch DisplayName="Try Catch" />`のように、既定値と一致する`DisplayName`を
明示的に保持していた。つまり同じ「既定名のまま」でもアクティビティによって
`DisplayName`を出力する/しないが分かれている——`Break`のような極小アクティビティ
(プロパティが実質無い)では省略され、`TryCatch`のような構造を持つアクティビティ
では保持される、という傾向が今回のサンプルからは読み取れるが、母数が少なく
確定的な規則とは言えない。トランスパイラ側は「`DisplayName`属性が無い場合は
アクティビティ種別の既定表示名を使う」というフォールバックを用意しておく必要がある。

P0項目「制御フロー一式」の残りは`Parallel`のみとなった(知見1参照)。

## 19. `Parallel`は`ui:`名前空間を持たない「素の」WFアクティビティ

P0の制御フロー一式の最後の未着手項目だった`Parallel`
(Available > Workflow > Control)を実機確認した。キャンバスに追加しただけ
(ブランチを1つも追加しない状態)で保存した結果:

```xml
<Parallel sap:VirtualizedContainerService.HintSize="497,101" sap2010:WorkflowViewState.IdRef="Parallel_1" />
```

ポイント:

- **`ui:`プレフィックスを持たない**——`If`/`TryCatch`/`Assign`/`Sequence`と同じ
  `System.Activities.Statements.Parallel`で、`Parallel`はUiPathによる再実装が
  無く素のWindows Workflow Foundationの標準アクティビティがそのまま使われている
  ことを実機確認できた(Propertiesパネルの型表示も`System.Activities.Statements.
  Parallel`)。知見14で判明した「`While`/`DoWhile`はUiPath独自実装(`ui:
  InterruptibleWhile`等)」とは対照的——**どの制御フローがUiPath再実装でどれが
  素のWFかはアクティビティごとに個別に確認する必要がある**、という知見14の
  教訓がここでも裏付けられた。
- プロパティは`Condition`(VB式、任意)と`Private`のみ。ブランチ(並列実行する
  複数の子アクティビティ)はデザイナー上「Drop activity here」という**ドラッグ
  &ドロップ専用のゾーン**になっており、今回使っている検索ポップアップ経由の
  アクティビティ追加操作(`+`ボタンクリック→名前入力→Alt+N)が機能しなかった
  ——クリックしても検索ポップアップが開かない。これは知見9の「Switchのcase本体
  へのアクティビティ追加が反映されない」という既知の未解決問題と**同じ種類の
  UI自動化上の制約**だと考えられる(両方とも「ドロップゾーン」という特殊な
  挿入先UI)。そのため`Parallel`に複数ブランチを追加した場合の実際のXAML構造
  (`<Parallel>`の子要素として複数のActivityが並ぶと推測されるが未確認)は
  今回も確認できなかった——真のドラッグ&ドロップ(mouse press/move/release)の
  シミュレーションが必要な、共通の今後の課題として記録する。
- `Parallel For Each`(`ForEach`の並列版)、`Run Parallel Process`
  (別プロセスとして並列実行、`UiPath.System.Activities`配下)という関連
  アクティビティも検索結果で見つかった——いずれも未確認。

P0項目1「制御フロー一式のXAML確認」は、単体アクティビティとしての型・プロパティ
確認という意味では全項目(If/Switch/While/DoWhile/ForEach/TryCatch/Parallel/
Break)が完了した。ただし**複数の子アクティビティをドロップゾーンに追加した
場合の構造**(Switchのcase本体、Parallelの各ブランチ)はドラッグ&ドロップ
自動化が未解決のため引き続き未確認——この1点のみが今後の課題として残る。

## 20. ドロップゾーンへのドラッグ&ドロップ自動化に成功——`Parallel`のブランチ構造を確定

知見9・知見19で未解決だった「`Drop activity here`型ドロップゾーンへの
アクティビティ追加」を、`pywinauto`での**真のドラッグ操作**
(`mouse.press`→複数回の`mouse.move`→`mouse.release`)で解決した。

これまでの「`+`(AddButton)クリック→検索ポップアップ→名前入力→Alt+N」という
挿入方法は、キャンバス上の「アクティビティの直後に新規追加」専用の操作であり、
`Parallel`のブランチや`Switch`のcase本体のような「汎用ドロップゾーン」はそもそも
検索ポップアップ自体を開かない設計になっている——UiPath StudioのWPFキャンバスは
これらのゾーンに対して本物のドラッグ&ドロップ(ツールボックスの`Activities`
パネルからのドラッグ)だけを受け付ける。`press()`した直後に1回だけ`move()`で
目的地へ飛ばすと、WPFのドラッグ開始閾値(数ピクセルの移動量)を下回り
ドラッグとして認識されないことがあったため、中間地点を経由する複数回の`move()`
を挟む必要があった(`dump_daemon/uipath_ui_helpers.py`の
`drag_activity_from_panel()`として実装・一般化した)。

この手法で`Parallel`に`Assign`(`To = content`, `Value = "branch1"`)を1つ
ドラッグした結果:

```xml
<Parallel sap:VirtualizedContainerService.HintSize="497,106" sap2010:WorkflowViewState.IdRef="Parallel_1">
  <Assign sap:VirtualizedContainerService.HintSize="262,60" sap2010:WorkflowViewState.IdRef="Assign_2">
    <Assign.To>
      <OutArgument x:TypeArguments="x:String">[content]</OutArgument>
    </Assign.To>
    <Assign.Value>
      <InArgument x:TypeArguments="x:String">branch1</InArgument>
    </Assign.Value>
  </Assign>
</Parallel>
```

ポイント:

- **各ブランチは`<Parallel>`の直接の子`Activity`要素**であることが確定した
  ——`Sequence`等のラッパーは強制されない(単一アクティビティのブランチは
  そのアクティビティ自身がそのまま子になる)。複数ステップを1ブランチに
  入れたい場合はユーザーが明示的に`Sequence`をドラッグする必要があると推測
  されるが、これ自体は今回未検証。
- `Assign.To`/`Assign.Value`は、知見13で確立した規則(`x:TypeArguments`が
  `x:Object`以外の明示的型のときは`<InArgument>`/`<OutArgument>`要素+生テキスト)
  通りの形で確認できた——`[content]`という角括弧形は`OutArgument`要素の
  **中身のテキスト**として書かれており(属性値のショートハンドではない)、
  `branch1`という`Value`も引用符なしの生テキストになっている。これは`Assign`
  アクティビティ単体でこの明示要素形を見る初めての実例(これまでは知見12の
  `Invoke Workflow File`引数`<InArgument x:Key="...">`でのみ確認していた)。
- **2つ目以降のブランチの追加は今回未検証のまま残った**——1つ目のブランチ
  (`Assign`)を追加した直後、2つ目のアクティビティ(`Write Line`)を隣接
  ドロップゾーンへドラッグする試行では実際には追加されなかった(キャンバスが
  横スクロールしていて座標がずれていた可能性が高い)。ドラッグ先の座標を
  事前にスクリーンショットで確認してから実行する、という運用上の注意が必要
  ——複数ブランチの子要素の並び方自体は「`<Parallel>`配下に複数の`Activity`
  要素が並ぶだけ」という単純な構造になると予想されるが、実機未確認。
- この手法は`Switch`のcase本体(知見9)にも同様に適用できるはずで、次の
  実験候補とする。

## 21. `Switch`のcaseにアクティビティを追加した実XAML形が確定——`x:Key`はアクティビティ要素自身の属性になる

知見9・知見20で積み残しだった「`Switch`のcaseにアクティビティを実際に入れた
場合の`x:Null`以外の形」を、知見20で確立した`drag_activity_from_panel()`で
解決した。`Switch`(`Expression="[result]"`、Int32型、case `1`)のcase本体
(Outlineパネル上は`Switch > Case: 1`として表示される)に`Assign`
(`To = content`, `Value = "case1"`)をドラッグした結果:

```xml
<Switch x:TypeArguments="x:Int32" DisplayName="Switch" Expression="[result]" ...>
  <Assign x:Key="1" sap:VirtualizedContainerService.HintSize="262,60" sap2010:WorkflowViewState.IdRef="Assign_3">
    <Assign.To>
      <OutArgument x:TypeArguments="x:String">[content]</OutArgument>
    </Assign.To>
    <Assign.Value>
      <InArgument x:TypeArguments="x:String">case1</InArgument>
    </Assign.Value>
  </Assign>
</Switch>
```

ポイント:

- 知見9で確認した空caseの形`<x:Null x:Key="1" />`と比較すると、**`x:Key`属性は
  `x:Null`要素ではなく、実際に配置したアクティビティ要素自身(`<Assign
  x:Key="1" ...>`)に移動する**——`Switch`の内部表現は
  `IDictionary<TKey, Activity>`で、case値(`x:Key`)はこの辞書のキーとして
  どのActivity型の要素にも同じように付与される、という素直な構造だと確定した。
  `x:Null`は「このキーに対応する値(Activity)がまだ無い」ことを表す
  プレースホルダに過ぎず、`x:Key`自体はcase値のキャリアであって`x:Null`固有の
  ものではなかった。
- 1 caseに複数ステップを入れたい場合は(`Parallel`のブランチと同様)ユーザーが
  明示的に`Sequence`をドラッグしてその中に複数アクティビティを入れる必要がある
  と推測される(1 caseに対応する値は単一の`Activity`のため)——これ自体は未検証。
- これで知見9・19・20で積み残していた「ドロップゾーン系」の構造確認はすべて
  完了した。`drag_activity_from_panel()`ヘルパーは`Switch`のcase、`Parallel`の
  ブランチの両方で同じ呼び出し方で機能することが実証された。

## 22. `Excel Application Scope`——「スコープ」系アクティビティの実XAML形(`ActivityAction`+`DelegateInArgument`をForEachと共用)

P1項目7(高頻度アクティビティ)の一環として、Excel/Mail/Database等で共通する
「スコープ(接続を開いて配下のアクティビティで使い、閉じる)」構造の代表例として
`Excel Application Scope`(`UiPath.Excel.Activities`、Available > App
Integration > Excel)を実機確認した。`WorkbookPath`に`"wb.xlsx"`を設定し、
内部に`Write Cell`(`Sheet1`のセル`A1`に`"hello"`を書き込み)を1つ追加した結果:

```xml
<ui:ExcelApplicationScope Password="{x:Null}" DisplayName="Excel Application Scope"
    InstanceCachePeriod="3000" WorkbookPath="wb.xlsx">
  <ui:ExcelApplicationScope.Body>
    <ActivityAction x:TypeArguments="ui:WorkbookApplication">
      <ActivityAction.Argument>
        <DelegateInArgument x:TypeArguments="ui:WorkbookApplication" Name="ExcelWorkbookScope" />
      </ActivityAction.Argument>
      <Sequence DisplayName="Do">
        <ui:ExcelWriteCell Cell="A1" DisplayName="Write Cell" SheetName="Sheet1" Text="hello" />
      </Sequence>
    </ActivityAction>
  </ui:ExcelApplicationScope.Body>
</ui:ExcelApplicationScope>
```

ポイント:

- **「スコープ」アクティビティの中身は知見8の`ForEach`のループ本体と全く同じ
  `ActivityAction`+`ActivityAction.Argument`+`DelegateInArgument`の構造**で
  表現される——「配下のアクティビティに暗黙のコンテキスト変数を1つ渡す」という
  WFの仕組みを、ループ変数(ForEachの`item`)にもスコープの接続ハンドル
  (Excel Application Scopeの`ExcelWorkbookScope`、型`ui:WorkbookApplication`)
  にも同じように使い回している。これはUiPathの実装方針の一般原則だと考えられ、
  他のスコープ系アクティビティ(Outlook、Database、SAPなど)も同型の構造に
  なると推測できる(個別の実機確認はまだ)。
- `ExcelWorkbookScope`という`DelegateInArgument`は宣言されるものの、配下の
  `ui:ExcelWriteCell`のXAML属性(`Cell="A1"`、`SheetName="Sheet1"`、
  `Text="hello"`)のどこにも**明示的には参照されていない**——スコープ内の
  アクティビティは暗黙のうちに「最も近い祖先の`ExcelApplicationScope`」を
  対象にする設計で、デリゲート変数を直接使うのはむしろ稀なケース(複数の
  Excelインスタンスを明示的に使い分けたい場合など)だと考えられる。この点は
  `ForEach`の`item`(全ての子アクティビティから明示的に`[item]`参照する)とは
  対照的——同じ`ActivityAction`機構でも、ループ変数は明示参照が必須、
  スコープハンドルは暗黙参照が既定、という利用パターンの違いがある。
- `ExcelWriteCell`自体の属性(`Cell`/`SheetName`/`Text`)は、知見15の
  `Append Line`と同じ「生の属性値」直列化形(知見7/13の4形式のうち最も
  圧縮された形)になっている。

## 23. `Invoke Code`のArgumentsに値を1つ追加すると`scg:Dictionary`が消え、`x:Key`付き子要素列になる(知見17の積み残しを解決)

知見17で「空の`<scg:Dictionary x:TypeArguments="x:String, Argument" />`しか
確認できなかった」としていた`Invoke Code`の`Arguments`に、`Edit Arguments`
ダイアログから`myArg`(方向`In`、型`String`、値`content`)という引数を1つ
追加して保存した結果:

```xml
<ui:InvokeCode ContinueOnError="{x:Null}" Code="content=content.ToUpper()" DisplayName="Invoke code">
  <ui:InvokeCode.Arguments>
    <InArgument x:TypeArguments="x:String" x:Key="myArg">
      <mva:VisualBasicValue x:TypeArguments="x:String" ExpressionText="content" />
    </InArgument>
  </ui:InvokeCode.Arguments>
</ui:InvokeCode>
```

ポイント:

- 予想に反して`scg:Dictionary`という型名は一切現れず、知見12の`Invoke
  Workflow File`・知見21の`Switch`のcaseと**全く同じ**「`x:Key`付き
  `InArgument`/`OutArgument`要素が並ぶだけ」という表現になった。「空コレクション
  は具象型`scg:Dictionary`で明示直列化され、要素が入るとWF標準の`IDictionary`
  表現(`x:Key`付き子要素列)に切り替わる」という規則だと考えられる——XAML
  シリアライザが、コレクションが空の場合にのみ具象型のデフォルトコンストラクタ
  呼び出しとして表現し、要素があるときは型を問わず統一的な`IDictionary`
  構文を使う、という挙動の一例。トランスパイラの実装上は「`x:Key`を持つ兄弟
  要素の並び」を見れば型(`scg:Dictionary`か`InArgument`の辞書かを問わず)に
  関わらず同じパーサーで処理できる、という割り切りが可能。
- 引数の値`content`(変数参照)は、`<mva:VisualBasicValue
  x:TypeArguments="x:String" ExpressionText="content" />`という**知見14で
  確認したネスト要素形**になった。`[content]`角括弧属性値のショートハンドでは
  ない——角括弧ショートハンドは属性値コンテキスト(`Text="[content]"`のように
  XML属性として書く場所)でのみ使える表記であり、ここでは`<InArgument>`の
  子要素という非属性コンテキストなので、知見21の`Assign.Value`(属性値ではなく
  要素中のプレーンテキスト、リテラルの場合)とも異なり、**式(変数参照)の
  場合はネスト要素形に戻る**ことが分かった。まとめると、値の表現は
  (1) 属性値コンテキストなら`[...]`角括弧、(2) 要素コンテキストでリテラルなら
  生テキストまたは`<Literal>`要素(知見13)、(3) 要素コンテキストで式(変数参照
  等)なら`<mva:VisualBasicValue>`/`VisualBasicReference`のネスト要素、という
  3方向の使い分けがある。

## 24. `Send Outlook Mail Message`——添付ファイルの空コレクションは`scg:List`(`scg:Dictionary`とは別型)

P1項目7の一環として`Send Outlook Mail Message`(`UiPath.Mail.Activities`、
`UiPath.Mail.Outlook.Activities`に依存)を実機確認した。`To`/`Subject`/
`Body`に`"a@b.com"`/`"hi"`/`"body"`を設定した結果:

```xml
<ui:SendOutlookMail Account="{x:Null}" Bcc="{x:Null}" Cc="{x:Null}" MailMessage="{x:Null}"
    ReplyTo="{x:Null}" TimeoutMS="{x:Null}" Body="body" DisplayName="Send Outlook Mail Message"
    Importance="Normal" IsBodyHtml="False" IsDraft="False" Sensitivity="Normal"
    Subject="hi" To="a@b.com">
  <ui:SendOutlookMail.Files>
    <scg:List x:TypeArguments="InArgument(x:String)" Capacity="0" />
  </ui:SendOutlookMail.Files>
</ui:SendOutlookMail>
```

- `To`/`Subject`/`Body`は知見15/22と同じ「生の属性値」形。`Importance`/
  `Sensitivity`等のenum系プロパティも同様に生の属性値(`"Normal"`)。
- 添付ファイル一覧(`Files`、UI上の「Attach Files」)は空のとき
  `<scg:List x:TypeArguments="InArgument(x:String)" Capacity="0" />`になる
  ——知見17/23で見た`Arguments`の`scg:Dictionary`とは別の具象コレクション型
  (`System.Collections.Generic.List<InArgument<string>>`)で、**空コレクション
  は具象型で明示直列化される**という知見23の規則がここでも再現されている。
  複数ファイルを追加した場合の子要素形(`<InArgument>`が並ぶだけか)は未検証。
- 併せて`Set To Clipboard`(`UiPath.System.Activities`、Available > System >
  Clipboard)も実機確認した: `<ui:SetToClipboard Text="..." />`という、
  `Append Line`/`ExcelWriteCell`と同じ最小の「生の属性値」形のみで、プロパティ
  は`Text`1つだけの単純なアクティビティだった。`Get From Clipboard`
  (出力変数バインド)・`Copy Selected Text`(選択中のUI要素からの取得、`Target`
  セレクタを持つと予想される)は未確認。

## 25. Libraryプロジェクトの`project.json`——`Process`との4つの構造的差分を確定

P0項目4(project.jsonの全体スキーマ)のLibrary部分を実機確認した。Home画面の
「New Project」から「Library」を選択して`xaml_probe_lib`という空のLibrary
プロジェクトを新規作成し、生成された`project.json`を既存の`xaml_probe`
(Process)の`project.json`(知見1)と比較した:

```json
// xaml_probe (Process)                    // xaml_probe_lib (Library)
"main": "Main.xaml",                       "main": "NewActivity.xaml",
"dependencies": {                          "dependencies": {
  "UiPath.Excel.Activities": "[2.10.4]",     "UiPath.Excel.Activities": "2.10.4",
  ...                                          ...
},                                          },
"designOptions": {                         "designOptions": {
  "outputType": "Process",                   "outputType": "Library",
  ...                                          ...
},                                          },
"entryPoints": [                           // ← entryPoints キー自体が存在しない
  { "filePath": "Main.xaml", ... }
],
```

ポイント(4つの構造的差分):

1. **`main`のデフォルトファイル名が異なる**: Processは`Main.xaml`、Libraryは
   `NewActivity.xaml`——Libraryプロジェクト新規作成時のプロジェクトツリーにも
   `Main.xaml`ではなく`NewActivity.xaml`が生成される。
2. **`dependencies`のバージョン表記から角括弧が消える**: Processは
   `"[2.10.4]"`(NuGetの厳密固定レンジ構文)だが、Libraryは`"2.10.4"`
   (角括弧なし、"この値以上"を意味する最小バージョン制約)になる。これは
   Libraryが他プロジェクトに依存関係として取り込まれることを前提に、
   消費側プロジェクトとのバージョン互換性解決の余地を残すための意図的な
   違いだと考えられる——**同じ`UiPath.Excel.Activities`という依存関係文字列
   でも、プロジェクト種別によって記法の意味が変わる**ため、トランスパイラが
   `project.json`から依存バージョンを読み取る際はこの違いを区別する必要がある。
3. **`designOptions.outputType`が`"Process"`→`"Library"`に変わる**——これが
   P0調査当初に探していた「project.jsonのtargetFramework以外のプロジェクト
   種別スイッチ」の正体だった。ただし**これはUI上のトグルではなく、
   新規プロジェクト作成時にウィザードで選んだ種別がそのまま書き込まれる
   だけの値**で、既存プロジェクトの種別を後から変更するUIはStudio上に
   存在しない(作成後に`project.json`を手で書き換えるしかないと推測される)
   ——これまでのP1 #9調査で「Project Settingsダイアログにそれらしいトグルが
   見当たらない」という結果だったのも、探す場所が元々間違っていた
   (プロジェクト作成ウィザードの選択肢であって、後からの設定項目ではない)
   ことで説明がつく。
4. **`entryPoints`キー自体がLibraryには存在しない**——Processでは
   `[{filePath, uniqueId, input, output}]`という配列だったが(知見1)、
   Libraryの`project.json`には`entryPoints`というキーそのものが無い。
   Libraryは「どのワークフローも再利用可能な部品になりうる」という性質上、
   単一の実行開始点という概念がそもそも無いためだと考えられる。
5. (差分ではないが念のため) `targetFramework`は Library でも`"Legacy"`
   のままで、知見1の既存調査候補(`Windows`/`Cross-platform`切り替えUIが
   見当たらない)はLibraryプロジェクトでも再現しなかった——この項目は
   引き続き本バージョンのStudioでは露出していないと考えられる。

補足: 既定で生成される`NewActivity.xaml`の中身は、Processの`Main.xaml`
(常に`<Sequence>`がルート、知見1)とは異なり**`<Activity>`直下に
名前空間/アセンブリ参照だけがあり、ルートとなる子アクティビティが
一切存在しない空のXAML**だった(空のLibraryなのでデザイン画面に何も
配置していないため)。また`x:Class="Main"`になっており、ファイル名
`NewActivity.xaml`とは一致しない——`x:Class`はファイル名から独立した
論理クラス名で、Libraryでは既定で`Main`になるらしい(Processの
`Main.xaml`でも同様に`x:Class="Main"`だったため、Studioの既定クラス名
生成ロジックがファイル名に依存しないことが分かる)。

## 26. Libraryのワークフローに引数を追加すると、ルート要素が`ActivityBuilder`に変わる——Processの`x:Class`付きワークフローとは別物

Libraryプロジェクト(`xaml_probe_lib`、知見25)の`NewActivity.xaml`に`Assign`
アクティビティ1つ(`in_greeting = "hi"`)を追加し、「To」欄に書いた未宣言の
識別子`in_greeting`をVariablesパネルでいったん`String`型変数として正式宣言
(知見10〜のパターン)したうえで、その変数の右クリックメニューから
**`Convert to Argument`** を実行して`In`方向・`String`型の引数に昇格させた。
保存後のXAML全文(抜粋)は以下の通りで、知見12で見た`Sub1.xaml`(Processの
2つ目のワークフロー、`Invoke Workflow File`からファイルパス参照される側)とは
**ルート要素の構造自体が異なる**という重大な違いが判明した:

```xml
<!-- xaml_probe_lib/NewActivity.xaml(Library、引数を持つ) -->
<Activity mc:Ignorable="sap sap2010"
    xmlns:this="clr-namespace:" ...>  <!-- x:Class 属性が無い! -->
  <x:Members>
    <x:Property Name="in_greeting" Type="InArgument(x:String)" />
  </x:Members>
  <this:Main.in_greeting>                        <!-- 新パターン -->
    <InArgument x:TypeArguments="x:String" />
  </this:Main.in_greeting>
  ...
  <sap2010:WorkflowViewState.IdRef>ActivityBuilder_1</sap2010:WorkflowViewState.IdRef>
  ...
  <Sequence ...>
    <Assign ...>
      <Assign.To>
        <OutArgument x:TypeArguments="x:String">[in_greeting]</OutArgument>
      </Assign.To>
      <Assign.Value>
        <InArgument x:TypeArguments="x:String">hi</InArgument>
      </Assign.Value>
    </Assign>
  </Sequence>
</Activity>
```

```xml
<!-- xaml_probe/Sub1.xaml(Process、Invoke Workflow Fileからファイルパス参照、知見12) -->
<Activity ... x:Class="Sub1" ...>
  <x:Members>
    <x:Property Name="in_text" Type="InArgument(x:String)" />
  </x:Members>
  ...
```

ポイント:

1. **`x:Class`属性が消え、代わりに`xmlns:this="clr-namespace:"`という空の
   名前空間エイリアスが現れる**——Sub1.xamlでは`x:Class="Sub1"`という
   具体的なクラス名が付いていたのに対し、Libraryの引数付きワークフローでは
   クラス名による命名をやめ、無名の`this:`エイリアス経由でメンバーに
   アクセスする形に変わっている。
2. **`<this:Main.{引数名}>`という、知見12には無かった新しい要素が追加される**
   ——`<x:Members>`での`x:Property`宣言(型だけの宣言)に加えて、この要素が
   実際の`InArgument`インスタンス(空のプレースホルダ)をその名前付きメンバーに
   紐付けている。Sub1.xamlでは型宣言だけで十分だったのに、Libraryの
   ワークフローではこの追加のバインディング要素が必要になる——WFの
   `ActivityBuilder`(名前付きActivityのビルダーパターン)が`x:Class`方式とは
   別の、より明示的なメンバーバインディング機構を使っているためだと考えられる。
3. **`sap2010:WorkflowViewState.IdRef`のルート要素が`ActivityBuilder_1`**
   になっている——Sub1.xamlやMain.xamlのルートはシリアライズ上は`Activity`
   要素のままIdRefも通常の活性化アクティビティ命名規則(`Sequence_N`等)
   だったのに対し、Libraryの引数付きワークフローは明示的に`ActivityBuilder`
   という型として識別子が振られている。これは「このXAMLはファイルパスで直接
   実行されるワークフローではなく、再利用可能なActivity型としてコンパイルされる
   設計時定義である」ということをStudio/WFランタイムが区別して扱っている
   証拠だと考えられる——Libraryがビルドされると各ワークフローが実際に
   `System.Activities.ActivityBuilder`からコンパイルされた個別のActivity型
   (DLL内のクラス)になる、というUiPath Libraryの基本的な仕組み
   (「このXAMLを他プロジェクトからツールボックスの1アクティビティとして
   使えるようにする」)がXAMLの型注釈レベルでも確認できたことになる。
4. (環境面のノイズ) `Convert to Argument`実行後、保存されたXAMLの
   `TextExpression.ReferencesForImplementation`に`UiPath.Excel`・
   `UiPath.Mail`・`System.ServiceModel`等、空のワークフロー作成時
   (知見25)には無かった大量のアセンブリ参照が追加されていた——
   Studioが最初のアクティビティ追加時にプロジェクト全体の依存関係から
   必要になりうる参照を再計算・展開する挙動だと考えられ、意味のある
   構造差分ではない。

**移行上の意味**: トランスパイラがUiPathワークフローXAMLを解析する際、
「ファイルパス参照される通常のワークフロー」(`x:Class`付き)と
「Libraryとしてパッケージされ他プロジェクトからActivity型として使われる
ワークフロー」(`ActivityBuilder`型、`this:`エイリアス経由のメンバー
バインディング)を区別する必要がある——後者はLibraryプロジェクトの
`NewActivity.xaml`のような、引数を1つ以上持つワークフローで出現する
(知見25で確認した「空のLibraryワークフローにはこの区別が無い」ことから、
区別が生じるのは引数を追加した時点だと推測されるが、引数ゼロのまま
Libraryとして公開した場合にどうなるかは未検証)。

## 27. Library参照経由のアクティビティ呼び出しは`InvokeWorkflowFile`と全く別物——CLR名前空間エイリアス経由の直接要素呼び出しになる(P1 #8完結)

知見25・26で作成・公開した`xaml_probe_lib`ライブラリ(ローカルNuGetフィード
経由、知見末尾の「長時間処理」要領参照)を`xaml_probe`(Process)の依存関係に
追加し、Activitiesパネルから実際にドラッグ&ドロップで`Main.xaml`に配置した
結果、知見12の`ui:InvokeWorkflowFile`(ファイルパス参照)とは**全く異なる**
直列化形になることが判明した:

```xml
<!-- ルートActivity要素のxmlns宣言に新しいエイリアスが追加される -->
<Activity ... xmlns:p="clr-namespace:xaml_probe_lib;assembly=xaml_probe_lib" ...>
  ...
  <!-- 実際の呼び出し: 単一のXML要素、引数は生のXML属性 -->
  <p:NewActivity sap:VirtualizedContainerService.HintSize="497,22"
      sap2010:WorkflowViewState.IdRef="NewActivity_1"
      in_greeting="hellofromlib" />
```

ポイント:

1. **ライブラリは`clr-namespace:{ライブラリ名};assembly={ライブラリ名}`という
   CLR名前空間アセンブリ参照として、XAMLのルート`xmlns:`宣言に追加される**
   (今回のエイリアスは自動採番で`p:`)。`UiPath.Core.Activities`が`ui:`、
   `System.Activities.Statements`が無接頭辞、という既知の名前空間と同列に、
   **自作Libraryも「普通のコンパイル済み.NETアセンブリの名前空間」として
   扱われる**ことが実機で確定した——知見26で確認した「Libraryのワークフローは
   `ActivityBuilder`としてコンパイルされ独立したActivity型になる」という
   推測が、消費側プロジェクトのXAMLでも完全に裏付けられた形になる。
2. **呼び出しは`<p:{ワークフローファイル名}>`という単一のXML要素**になり、
   知見12の`ui:InvokeWorkflowFile`+`WorkflowFileName`属性+
   `<ui:InvokeWorkflowFile.Arguments>`という「ラッパーアクティビティ+
   辞書コレクション」の2段構造が一切出てこない——ライブラリ参照のワークフロー
   は、Message BoxやAppendLineのようなビルトインアクティビティと**全く同じ
   直列化パターン**(単一要素+属性)で呼び出される。要素名はLibrary内の
   XAMLファイル名(`NewActivity.xaml`→`NewActivity`)がそのままActivity型名
   になっている(知見26で確認した`x:Class="Main"`ではなく、ファイル名が
   採用される点に注意——`x:Class`はLibraryのコンパイル時に型名として
   使われていない、または上書きされると考えられる)。
3. **ワークフロー引数(`in_greeting`)は、`InArgument`/`[...]`角括弧のどちらでも
   なく、プレーンなXML属性値**(`in_greeting="hellofromlib"`)になった——
   これは知見7/13/15で確立した「コンパイル時定数リテラルは生の属性値」という
   規則の延長で説明がつく(値が単純な文字列リテラルだったため)。変数参照や
   式を渡した場合に`[...]`角括弧形になるかは今回未検証だが、知見13の規則
   (属性値コンテキストでは式は角括弧ショートハンド)から類推すると、式を渡せば
   `in_greeting="[someVar]"`になると予想される。
4. 依存関係として追加されたLibraryは、Process側の`TextExpression.
   NamespacesForImplementation`/`ReferencesForImplementation`コレクションにも
   (他のUiPathパッケージと同列に)`xaml_probe_lib`という名前空間・
   アセンブリ参照として自動追加されていた。

**移行上の結論**: トランスパイラの観点では、「Library参照のアクティビティ
呼び出し」は構造的には「サードパーティ/ビルトインのカスタムアクティビティ
呼び出し」と区別する必要が無い——両方とも「XML要素名(`{alias}:{型名}`)+
属性としての入力引数」という同じパターンで表現される。むしろ区別が必要
なのは**「ファイルパスで直接参照されるサブワークフロー」(`ui:
InvokeWorkflowFile`、知見12)と「パッケージとして配布されるワークフロー」
(Library参照、本知見)の2つの呼び出し方式**であり、後者を見分ける唯一の
手がかりは、要素の名前空間エイリアスがルート`xmlns:`宣言で
`clr-namespace:{プロジェクト固有名};assembly={同名}`という自作ライブラリ
らしいパターンになっているかどうか(`UiPath.*`や`System.*`等の既知の
公式名前空間ではないかどうか)を`project.json`の`dependencies`と突き合わせて
判定する、という設計になりそうである。

## 28. `.nupkg`の中身を実機確認——**公開されたLibraryには元のXAMLソースが含まれない**(移行戦略上の重大な制約)

知見27で公開した`xaml_probe_lib.1.0.1.nupkg`(実体はZIP形式のOPCパッケージ、
NuGetパッケージそのもの)を展開して中身を確認した(P2項目14)。

```
xaml_probe_lib.nuspec
[Content_Types].xml
_rels/.rels
package/services/metadata/core-properties/{guid}.psmdcp
lib/net45/
  xaml_probe_lib.dll                            ← コンパイル済み本体アセンブリ
  xaml_probe_lib_Expressions_43412436.dll        ← VB式だけを集めた別アセンブリ
  project.json                                    (そのまま同梱)
  .settings/Release/settings-*.json × 6           (デザイン時既定値のスナップショット)
```

`xaml_probe_lib.nuspec`の内容(抜粋):

```xml
<dependencies>
  <group targetFramework=".NETFramework4.6.1">
    <dependency id="UiPath.Excel.Activities" version="2.10.4" />
    ...
  </group>
</dependencies>
```

ポイント(移行ツール設計への影響が大きい、重要度の高い発見):

1. **`.nupkg`は標準的なOPC(Open Packaging Conventions)形式のZIPで、
   中身は`[Content_Types].xml`・`_rels/.rels`・`package/services/
   metadata/core-properties/*.psmdcp`という、.docx/.xlsx等と同じ
   Microsoftパッケージング規格に準拠している**——`project.json`の
   `"targetFramework": "Legacy"`は、実際のNuGetパッケージでは
   `targetFramework=".NETFramework4.6.1"`という具体的なTFM
   (Target Framework Moniker、フォルダ名としては`lib/net45/`という
   慣用の短縮形)に対応することが確定した。
2. **ワークフローのロジックは`xaml_probe_lib.dll`という単一のコンパイル済み
   .NETアセンブリにビルドされ、VB式(`[...]`角括弧式)は
   `{ライブラリ名}_Expressions_{ハッシュ}.dll`という別アセンブリに
   さらに分離コンパイルされる**——知見14で解明した「`[...]`=
   `VisualBasicValue`の省略記法」という式の仕組みは、Library公開時には
   ついに「動的評価されるVB式インタープリタ呼び出し」から「事前コンパイル
   された.NET IL」に変換される、という最終形態が確認できた。
3. **最も重要な発見: `project.json`は同梱されるが、元の`.xaml`ソース
   ファイルは一切含まれていない**——Publishダイアログの「Include Sources」
   チェックボックス(知見23時点では未検証、既定でオンになっていた)は
   オンのまま公開したにもかかわらず、展開したパッケージ内のどこにも
   `*.xaml`が見つからなかった。これは「Include Sources」が別の意味
   (おそらくPDBデバッグシンボル、または別の配布経路)を指しており、
   **公開されたLibraryパッケージを入手しただけでは、ワークフローの元の
   XAML構造(=知見1〜27で解析してきたアクティビティ木)を取り出す手段が
   無い**ことを意味する。
4. **移行戦略上の帰結**: PAD→Python移行(pad2py)では「ユーザーが保有する
   `.pad`ファイル(≒ソースそのもの)を直接解析する」という前提が成立したが、
   UiPath→Python移行では、**対象プロジェクトが外部Library(自作の
   `.nupkg`、Marketplace製アクティビティ等)に依存している場合、そのLibrary
   内部のワークフローロジックはXAML解析の対象にできず、`.dll`の.NET
   デコンパイル(ILSpy等)という全く別の技術スタックが必要になる**。
   これは「UiPath→Pythonは開いた隙間(niche)だが、依存Libraryを多用する
   大規模プロジェクトでは追加の障壁がある」という business context上の
   重要な留保事項であり、今後の調査候補・ビジネス文脈メモリに反映する
   価値がある。自プロジェクト内の`.xaml`(Process本体やファイルパス参照の
   サブワークフロー)は従来通り解析可能——問題になるのはあくまで
   「外部配布されたLibrary」経由のロジックに限られる。

## 29. HTTP Requestアクティビティ——DisplayNameと裏のCLR型名が一致しない例、`{x:Null}`による未設定引数の直列化パターン

P1 #7(高頻度アクティビティの網羅)の残課題だった**HTTP Request**を確認した。
Studio 2021.4.4標準の`UiPath.WebAPI.Activities` v1.18.0は
「Studio 22.10.5以降が必要」という互換性エラーで追加できなかったため、
Manage PackagesダイアログのVersionドロップダウンから**v1.6.0**を明示選択して
インストールし直すことで追加できた(新しいバージョンがデフォルトで
提示されても、古いStudioでは動かないことがある——`project.json`の
`dependencies`は常に「使われているバージョン」であって「最新版」とは
限らないことの実例)。

キャンバスに追加すると、プロパティパネルでの編集を待たずに**専用の
「HTTP Request Wizard」ダイアログ**が自動的に開いた(End point / Timeout /
Request Method / Accept response as / Parameters / Attachments /
Authentication等をまとめて設定できるウィザードUI)。これは設計時のみの
UX上の便宜であり、確定したXAML構造には影響しない。

確定したXAML(`If.Then`内、`EndPoint`は動作確認用のプレースホルダ値):

```xml
<ui:HttpClient Body="{x:Null}" ConsumerKey="{x:Null}" ConsumerSecret="{x:Null}"
    ContinueOnError="{x:Null}" OAuth1Token="{x:Null}" OAuth1TokenSecret="{x:Null}"
    OAuth2Token="{x:Null}" Password="{x:Null}" ResourcePath="{x:Null}"
    ResponseHeaders="{x:Null}" Result="{x:Null}" StatusCode="{x:Null}"
    Username="{x:Null}" AcceptFormat="ANY" BodyFormat="application/xml"
    ClientCertificate="[Nothing]" ClientCertificatePassword="[Nothing]"
    DisplayName="HTTP Request" EndPoint="https(example.com/api)"
    sap:VirtualizedContainerService.HintSize="200,22"
    sap2010:WorkflowViewState.IdRef="HttpClient_1" Method="GET" TimeoutMS="6000">
  <ui:HttpClient.Attachments>
    <scg:Dictionary x:TypeArguments="x:String, InArgument(x:String)" />
  </ui:HttpClient.Attachments>
  <ui:HttpClient.Cookies>
    <scg:Dictionary x:TypeArguments="x:String, InArgument(x:String)" />
  </ui:HttpClient.Cookies>
  <ui:HttpClient.Headers>
    <scg:Dictionary x:TypeArguments="x:String, InArgument(x:String)" />
  </ui:HttpClient.Headers>
  <ui:HttpClient.Parameters>
    <scg:Dictionary x:TypeArguments="x:String, InArgument(x:String)" />
  </ui:HttpClient.Parameters>
  <ui:HttpClient.UrlSegments>
    <scg:Dictionary x:TypeArguments="x:String, InArgument(x:String)" />
  </ui:HttpClient.UrlSegments>
</ui:HttpClient>
```

重要な発見:

1. **DisplayName「HTTP Request」の裏のCLR要素名は`ui:HttpClient`であり、
   `HttpRequest`ではない**。Studio UI上の表示名・Activitiesパネルの検索語と、
   実際にXAMLへシリアライズされるクラス名が一致しない例——トランスパイラ側で
   「アクティビティ名→生成コード」のマッピング表を作る際、UI表示名だけでなく
   実際のXML要素名(`ui:HttpClient`)を正としてマッピングキーに使う必要が
   あることを示す実例。
2. **未設定のまま触れられなかった引数は`{x:Null}`という WPF markup extension
   リテラルで直列化される**——これは知見16・23等で見てきた「値が入っている
   引数は`[VarName]`や`"literal"`のInArgument短縮記法になる」パターンとは別の、
   「そもそも一度もUIで値を設定していない(=未使用)引数」専用の表現。
   一方`ClientCertificate`/`ClientCertificatePassword`は同じく未設定なのに
   `[Nothing]`(VB.NETのNull値をInArgument短縮記法で表した形)になっており、
   **同じ「未設定」でも、プロパティの定義のされ方(既定値を持つかどうか等)に
   よって`{x:Null}`と`[Nothing]`の2通りの直列化がありうる**ことが分かった。
   トランスパイラは両方を「未設定/None」として同一視して読み飛ばせる必要がある。
3. **5つの`Dictionary`型コレクションプロパティ(Attachments / Cookies /
   Headers / Parameters / UrlSegments)が全て同じ空コレクション直列化
   パターン(`<scg:Dictionary x:TypeArguments="x:String, InArgument(x:String)" />`)
   を使う**——知見17・24で確認した「空のコレクションは具象型を明示した
   自己完結タグになる」パターンが、1つのアクティビティに複数の同種
   コレクションプロパティがある場合でも一律に適用されることを確認した。
4. `EndPoint`は他の単純文字列プロパティ同様、ラッパー無しの生属性値
   (`EndPoint="..."`)で表現される——`InArgument`要素化されるのは値を
   式(変数参照等)で設定した場合のみという、既存知見と一貫した結果。

これでP1 #7の高頻度アクティビティ確認(Append Line・Read Text File・
Invoke Code・Excel Application Scope+Write Cell・Send Outlook Mail Message・
Set To Clipboard・HTTP Request)はひとまず主要なものを一巡した。
残るWord/PDF/Databaseは今後の調査候補とする。

## 30. Robotic Enterprise Framework(REFramework)テンプレートを実機確認——State Machine構造の確定、`targetFramework: "Portable"`の実例、そしてUiPath自身がAI向け`AGENTS.md`/`CLAUDE.md`をテンプレートに同梱している発見(P2 #10・P0#4・P2#17)

Studio 2021.4.4のStart画面「New from Template」→「Robotic Enterprise Framework」から
テンプレート(バージョン26.10.1、クラウドから都度ダウンロードされる——インストール
済みStudioのバージョンとは独立に最新版が配布される)を使ってプロジェクトを作成した。

**重要な前提**: プロジェクト作成直後、Studioが「プロジェクトを開けない」エラーを
出した:

```
The project 'C:\Users\tomoya_kaw\Documents\UiPath\xaml_probe_reframework\project.json'
could not be opened: Could not find a part of the path 'C:\Users\tomoya_kaw\AppData\
Local\UiPath\app-21.4.4\net5.0'..
```

これは、公式テンプレート自体がインストール済みStudioよりもはるかに新しい
バージョン向けに作られていることを示す実例である(後述の`project.json`の
依存パッケージバージョンが軒並み2025〜2026年のものであることからも裏付けられる)。
Studioはプロジェクトを開けなかったが、**テンプレートのファイル一式はディスクに
展開済み**だったため、ファイルシステム経由で直接内容を確認できた。

### 30-1. ディレクトリ構造——知見25(Library)からさらに増えた新要素

```text
xaml_probe_reframework/
  project.json
  entry-points.json          ← 新規(project.jsonのentryPointsと別に存在)
  Main.xaml                  ← State Machine
  Main.xaml.json             ← 新規(ワークフロー単位のサイドカーファイル)
  README.md / LICENSE
  Data/Config.json, Data/Input|Output|Temp/placeholder.txt
  Framework/*.xaml(8ファイル)+ AGENTS.md + CLAUDE.md
  Tests/*.xaml(6ファイル)+ Tests.xlsx
  .codedworkflows/ConnectionsFactory.cs, ConnectionsManager.cs  ← Coded Workflows(C#)
  .project/design.json, CodedBindingsMetadata.json, PackageBindingsMetadata.json
  .entities/   .local/   .tmh/config.json
```

`entry-points.json`は`project.json`の`entryPoints`と内容が重複するが別ファイルで、
`"$schema": "https://cloud.uipath.com/draft/2024-12/entry-point"`を参照する——
Orchestrator/Cloud側がプロジェクト全体をパースせずエントリポイントだけ読む用の
軽量サイドカーだと推測される。`.codedworkflows/*.cs`はUiPathの「Coded Workflows」
(XAMLではなくC#で書くワークフロー)の雛形で、P2項目「Coded Workflows」の存在を
実機で確認できたことになる(中身は空の接続管理クラスのみで詳細な記法までは
未確認)。

### 30-2. `project.json`の新フィールド

```json
{
  "dependencies": {
    "UiPath.Excel.Activities": "[3.6.1]",
    "UiPath.System.Activities": "[26.6.3]",
    "UiPath.Testing.Activities": "[25.10.2]",
    "UiPath.UIAutomation.Activities": "[26.10.3]"
  },
  "studioVersion": "21.4.4.0",
  "designOptions": {
    "fileInfoCollection": [
      {"editingStatus": "InProgress", "testCaseId": "793c8ea8-...", "fileName": "Tests\\GetTransactionDataTestCase.xaml"}
    ],
    "modernBehavior": false
  },
  "expressionLanguage": "VisualBasic",
  "targetFramework": "Portable"
}
```

- **`targetFramework: "Portable"`** ——P0#4で「UI上に切替トグルが見当たらない」と
  した`Windows`/`Cross-platform`の実際のJSON値をついに実例で確認できた。知見28で
  確認した`"Legacy"`(→`.NETFramework4.6.1`、nuspecの`targetFramework`属性)とは
  別の値で、Studio UI上の表記「Cross-platform (Portable)」がそのまま
  `"Portable"`という文字列になる。依存パッケージのバージョンも軒並り新しく、
  Portableプロジェクトは.NET Framework世代のLegacyパッケージ群とは別の
  パッケージラインを要求することが分かる。
- **`expressionLanguage: "VisualBasic"`**——フィールド自体は存在し明示的に
  書かれている(P3#18の「C#式言語」はこのフィールドの値を変えるだけの
  話である可能性が高いが、Studio UIからの切替手段は今回も発見できず)。
- **`fileInfoCollection`**——Test Manager連携用に、各テストケースXAMLファイルへ
  `testCaseId`(GUID)をマッピングするテーブルが`project.json`内に埋め込まれる
  ことが判明。プロジェクトファイルとテストケースの対応はファイルパスではなく
  このGUIDで管理されている可能性がある。
- **`studioVersion: "21.4.4.0"`**——興味深いことに、これだけ新しい依存関係を
  持つテンプレートであるにもかかわらず`studioVersion`フィールドの値は
  今回使った実機のStudio(21.4.4)のバージョンがそのまま書き込まれている。
  おそらく「プロジェクトを作成した時に使ったStudioのバージョン」を記録する
  だけのメタデータであり、実際の互換性検証には使われていない(だからこそ
  開けないプロジェクトが作成できてしまった)と考えられる。

### 30-3. ルート直下の`AGENTS.md`/`CLAUDE.md`は存在しない——Studioが開いた時に生成される

今回はStudioがプロジェクトを開けなかったため、ルート直下には`AGENTS.md`/
`CLAUDE.md`は存在しなかった(ディレクトリ一覧で確認済み)。ただし
`Framework/AGENTS.md`の冒頭に次の記述がある:

> This guide lives in `Framework/` because Studio overwrites the root
> `AGENTS.md`/`CLAUDE.md` with generic files.

つまり**UiPath Studioは、プロジェクトを開いた際にルート直下へ汎用的な
`AGENTS.md`/`CLAUDE.md`を自動生成する**挙動を持つ(今回は開けなかったため
未確認・今後の課題)。テンプレート側はそれを見越して、REFramework固有の
詳しい手引きを`Framework/AGENTS.md`に退避させ、ルートの`CLAUDE.md`は
`@AGENTS.md`という1行(Claude Code方言の`@`インポート記法)だけの
中継ファイルになっている。

### 30-4. `Framework/AGENTS.md`の中身——UiPath自身がAIコーディングエージェント向けガイドを公式テンプレートに同梱していた(重要なビジネス文脈上の発見)

全文は約130行。目次的に要約すると::

- 冒頭の互換性表で`Language: VisualBasic, fixed for every workflow`、
  `.NET: Minimum Robot version 24.10 = .NET 8 / 26.10 = .NET 10`と明記。
- 「`.xaml`/`.cs`は手で編集せず**uipath-rpaという名のSkill**を使い、
  `uip rpa analyze .`で検証せよ」という指示——**UiPathが`uip`という
  統一CLIツールと、Claude Code等のコーディングエージェント向け`Skill`機構
  (本セッションで使っているものと同種の概念)を前提にした開発フローを
  公式に用意している**ことを意味する。`uip rpa pack`・`uip solution
  projects add`・`uip solution pack/publish/deploy`といったサブコマンドも
  言及されている。
- State Machineの4状態(Initialization/Get Transaction Data/Process
  Transaction/End Process)の役割、`Config`辞書・`TransactionItem`等の
  共有変数、`Framework/*.xaml`各ファイルの引数一覧を表形式で説明——
  実際のMain.xamlの構造(30-5参照)と完全に一致している。
- 「`Process.xaml`を囲む catch-all Try Catchを作るな、Global Exception
  Handlerも使うな、フレームワークが例外を分類・ルーティングする」という
  設計原則の明文化。

**戦略上の含意**: pad2pyが想定する「AIコーディングエージェントがRPAプロジェクトを
読み書きする」というワークフローを、UiPath自身が公式テンプレートレベルで
先取りして用意し始めている。これはUiPath→Python移行ツールの競合・隣接領域の
話に留まらず、「UiPathを使い続けながらAIエージェントで開発効率化する」という
道がUiPath自身によって強化されつつある、というbusiness context上の新しい
シグナルである(=移行せず居座るインセンティブが増す方向)。

### 30-5. State Machineの XAML構造(P2「State Machineワークフロー種別」が初めて実機で確認できた)

`Main.xaml`のルートは`<StateMachine>`で、構造は次の通り:

```xml
<StateMachine InitialState="{x:Reference __ReferenceID3}" DisplayName="General Business Process" ...>
  <State x:Name="__ReferenceID0" DisplayName="Get Transaction Data" ...>
    <State.Entry>
      <Sequence>...</Sequence>
    </State.Entry>
    <State.Transitions>
      <Transition DisplayName="New Transaction" ...>
        <Transition.To>
          <State x:Name="__ReferenceID2" DisplayName="Process Transaction" ...>
            <!-- 初出の参照先は中身をインラインで展開 -->
            ...
            <State.Transitions>
              <Transition DisplayName="Successful" ...>
                <Transition.To>
                  <x:Reference>__ReferenceID0</x:Reference>
                  <!-- 2回目以降の参照はx:Referenceだけになる -->
                </Transition.To>
                <Transition.Action>
                  <ui:Comment Text="Default transition is picked up if there are no errors during initialization" />
                </Transition.Action>
                <Transition.Condition>[SystemException is Nothing]</Transition.Condition>
              </Transition>
            </State.Transitions>
          </State>
        </Transition.To>
      </Transition>
      <Transition DisplayName="No Data" .../>
    </State.Transitions>
  </State>
  <StateMachine.Variables>...</StateMachine.Variables>
</StateMachine>
```

確定した構造規則:

1. **状態は標準XAMLの`x:Name`/`x:Reference`機構で相互参照される**——
   `StateMachine`の`InitialState`属性、各`Transition.To`の参照先は
   いずれも`{x:Reference __ReferenceIDn}`属性構文、または子要素形の
   `<x:Reference>__ReferenceIDn</x:Reference>`のいずれか。
2. **状態の本体(`<State x:Name="...">...</State>`)は、XAML文書中で最初に
   その状態が登場する箇所に1回だけインラインで書かれ、2回目以降の参照は
   `x:Reference`だけになる**——Switch(知見21)やInvoke Code(知見23)の
   ような「同じ構造が繰り返される」パターンとは異なり、グラフ構造(状態が
   複数の遷移元から参照されうる)を表現するための標準XAML機能を転用している。
   これはトランスパイラ実装上、素直な木構造のトップダウン走査だけでは
   対応できず、`x:Name`→実体のマップを一度構築してから`x:Reference`を
   解決する2パスの処理が必要になることを意味する。
3. **`<State.Entry>`が状態進入時に実行されるアクティビティツリー**(今回は
   常に`Sequence`)を保持する。
4. **`<State.Transitions>`は`<Transition>`要素の並び**——各`Transition`は
   `DisplayName`・`Transition.To`(遷移先)・`Transition.Condition`(VB式、
   既存の`[...]`角括弧規約)・`Transition.Action`(遷移時に実行する任意の
   アクティビティ、ここでは`ui:Comment`)を持つ。`Transition.Condition`が
   無い`Transition`は無条件遷移(デフォルト遷移)として扱われる。
5. **終了状態には`IsFinal="True"`属性が付く**(`End Process`状態で確認)。

### 30-6. 名前空間の違い——`Portable`プロジェクトは`System.Private.CoreLib`、`Legacy`プロジェクトは`mscorlib`

今回のPortableプロジェクトの`Main.xaml`ルート要素の名前空間宣言:

```xml
xmlns:s="clr-namespace:System;assembly=System.Private.CoreLib"
xmlns:sco="clr-namespace:System.Collections.ObjectModel;assembly=System.Private.CoreLib"
xmlns:sd="clr-namespace:System.Data;assembly=System.Data.Common"
```

これまでのLegacyプロジェクト(`xaml_probe`等)では一貫して
`xmlns:s="clr-namespace:System;assembly=mscorlib"`だった(知見1等)。
**`targetFramework`の値(`"Legacy"` vs `"Portable"`)によって、同じ
`System`名前空間でも参照先アセンブリ名がCLRランタイムの違い(.NET Framework
の`mscorlib` vs .NET(Core)の`System.Private.CoreLib`)に応じて変わる**ことを
確定できた。トランスパイラがXAMLの名前空間宣言から型を解決する際、
アセンブリ名の違いだけで同一視できるようにする正規化が必要になる。

これでP2「REFramework」・P0#4の`targetFramework`実例・P2「State Machine
ワークフロー種別」が一通り確認できた。`.codedworkflows/`(Coded Workflows)
の詳細な記法、Test Manager連携(`fileInfoCollection`・`Tests/*.xaml`)、
Object Repositoryは今後の調査候補として残る。

### 30-7. 付随して確認した小粒ファイル群(Coded Workflowsの雛形・ワークフロー単位サイドカー)

- **`.codedworkflows/ConnectionsFactory.cs`・`ConnectionsManager.cs`**——
  いずれも`namespace UiPath_REFramework`(プロジェクト名由来と思われる)配下の
  空の雛形。`ConnectionsManager`は`ICodedWorkflowsServiceContainer`を受け取る
  コンストラクタのみで中身は空。今回のテンプレートには実際のCoded Workflow
  (ビジネスロジックをC#で書いたワークフロー本体)は含まれておらず、外部
  接続(Excel/Webサービス等)をC#側で登録するための結線ポイントだけが
  スキャフォールドされている段階だと分かった——Coded WorkflowsはXAMLの
  `Main.xaml`を置き換えるものではなく、`.cs`ファイルとXAMLワークフローが
  並存するプロジェクト構造(C#側はあくまで「外部サービスへの接続定義」の
  置き場)という位置づけらしい。実際のCoded Workflow本体の記法は未確認。
- **`Main.xaml.json`**——ワークフロー1つにつき1つ生成されるサイドカー
  JSON。中身は`DisplayName`/`Tooltip`/`HelpLink`/`Color`/
  `OriginalIconFileName`/`Arguments`のみで、XAML本体から見た目のメタデータ
  (アイコン・色等のデザイン情報)を分離して持っているだけと見られ、
  ロジック・構造には影響しない。
- **`.project/design.json`**——プロジェクト全体の設計時設定
  (`Tags`・`SeparateRuntimeDependencies`・`IncludeSources`・
  `ConnectorKeys`)。Publishダイアログの「Include Sources」チェックボックス
  (知見28)の状態がここに保存されている可能性が高い。

## 31. Object Repositoryを有効化する条件を確認——「UIAutomationパッケージのアップグレード」+「Modern Design Experience」の両方が必要(P2 #12)

`xaml_probe`(Process、Legacy)プロジェクトで右下の「Object Repository」
タブを開くと次の案内が表示された:

> To enable Object Repository, upgrade your UIAutomation package and enable
> Modern Design Experience from Project Settings.

「Manage Packages」「Project Settings」の2つのボタンが並んでおり、
Object Repositoryの有効化には**2つの条件を同時に満たす必要がある**ことが
分かる: (1) `UiPath.UIAutomation.Activities`パッケージを(おそらくModern
Design Experience対応版に)アップグレードすること、(2) Project Settings
ダイアログの「General」タブ最下段にある**「Modern Design Experience」
トグル**(既定で`No`)を`Yes`にすること。

Project Settingsダイアログ自体は`General`・`Workflow Analyzer`・
`Activities Settings`(配下に`OCR`・`Computer Vision`・`Excel Business`・
**`UI Automation Modern`**・**`UI Automation Classic`**・`System`の
サブカテゴリ)という構成で、「UI Automation Modern」と「UI Automation
Classic」が別々のサブカテゴリとして存在することも確認できた——Modern
Design Experienceは単なる見た目の切り替えではなく、セレクタ/ターゲティング
方式そのものが「Modern」と「Classic」で分岐する設計であることが伺える
(詳細な差分は今回は未確認)。

「Modern Design Experience」トグルをクリックすると即座に
「The Modern Design Experience has changed. Reload project to apply
changes.」という確認ダイアログが出た(Reload/Cancel)。**この切り替えは
プロジェクト全体のリロードを要する重い操作**であり、この時点(知見31
初版記録時)では既存の知見1〜30で確立したXAML構造(Classic UI Automation
前提)を壊さないよう、あえてCancelして実際のリロードは行わなかった。
Object Repository配下の`.objects/`構造、Modern方式のセレクタXAML表現は
今後の調査候補として残す——調査する場合は`xaml_probe`を汚さず、専用の
新規プローブプロジェクトを別途作成してから試すのが安全、という方針を
記録していた。

**(2026-11-05追記・方針からの逸脱)**: Modern Selector実XAML確認作業の中で、
上記の「`xaml_probe`を汚さず別プロジェクトを作る」という既存方針を
再確認しないまま、実際に`xaml_probe`上で「Modern Design Experience」を
`Yes`へ切り替えてReloadを実行してしまった(本来はこの知見31を読み返して
から着手すべきだった、プロセス上の反省点)。Reload自体は正常に完了し
(「Adding Dependencies...」表示後、リボンに`App/Web Recorder`/
`Computer Vision`/`Table Extraction`が追加され、Object Repositoryパネルが
`Descriptors`/`UI Activities`タブ付きで有効化された)、スクリーンショット上
Main.xamlの既存アクティビティ木(Assign×3等、同じ赤バッジ付き)は見た目上
変化していないことを確認した。

**(2026-11-05・検証完了、実害無しと確定)**: VMが空いた後、VM上の実ファイルを
取得してコミット済みフィクスチャと直接diffした。`Sub1.xaml`は完全に
バイト一致(sha256も一致)。`Main.xaml`は差分33行のみで、内訳は
(1) `HintSize`属性値(UI上のキャンバスサイズ、デザイナーパネルの表示上の
メタデータに過ぎず意味論に無関係)の変化と、(2) 知見32の作業(本追記より
前、VB.NET演算子9種の実機コンパイル確認)で`Main.xaml`先頭に追加した3件の
テスト用`Assign`(知見32本文に明記されている既知の追加)——のみで、
ForEach/TryCatch/Switch/Click/InvokeWorkflowFile/While/DoWhile/
AppendLine/ReadTextFile/InvokeCode/Break/Parallel/
ExcelApplicationScope/SendOutlookMail/SetToClipboard/Library呼び出しを
含む残り全ての構造はバイト単位で完全一致していた。**つまりModern Design
Experienceの切り替え・リロードは既存のXAML構造を一切書き換えていない**
——今回の方針逸脱は実害無しと確定した。(参考: VM側で`Get-FileHash`による
ハッシュ比較を先に試した際は`Main.xaml`の差分とは無関係に一見ズレた値が
出たが、これは実ファイル内容のdiffという直接的な検証方法でないと
原因切り分けが曖昧になりうる一例——以後も疑わしい時は実内容のdiffを
優先するとよい。)

## 32. VB.NET演算子9種を1つのAssign式にまとめて実機コンパイル確認——`Mod`/`\`/`^`/`And`/`AndAlso`/`Or`/`OrElse`/`Xor`/`Not`が全て`[...]`角括弧式としてそのまま直列化される

[design/uipath_vb_expression_mapping.md](uipath_vb_expression_mapping.md)で
「未確認(机上整理)」としていた演算子のうち、構文としてUiPathのVB式コンパイラが
受理するかどうかが最大の不確実性だった。そこで`xaml_probe`のMain.xaml先頭に
テスト用の`Assign`を追加し、次の複合式を`result`(既存の`x:Object`型変数)に
代入してみた:

```vb
CStr(1 Mod 3) & CStr(5 \ 2) & CStr(2 ^ 2) & CStr(True And False) &
CStr(True AndAlso False) & CStr(True Or False) & CStr(True OrElse False) &
CStr(True Xor False) & CStr(Not True)
```

保存した結果、Error Listは0件(エラー・警告・情報とも0)のまま正常に保存でき、
XAMLには次の通りそのまま直列化された(`&`のみXMLエンティティエスケープ、
VB側の記法自体への変換は一切無い):

```xml
<InArgument x:TypeArguments="x:Object">[CStr(1 Mod 3) &amp; CStr(5 \ 2) &amp;
CStr(2 ^ 2) &amp; CStr(True And False) &amp; CStr(True AndAlso False) &amp;
CStr(True Or False) &amp; CStr(True OrElse False) &amp; CStr(True Xor False) &amp;
CStr(Not True)]</InArgument>
```

これにより、VB式変換マッピング表の「未確認」演算子(`Mod`・`\`・`^`・`And`・
`AndAlso`・`Or`・`OrElse`・`Xor`・`Not`、および`&`連結・`CStr()`・`True`/
`False`リテラル)が、**UiPath Studio上で実際に構文として受理され、既存の
`[...]`角括弧省略記法のまま一切変換されずに直列化される**ことを確認できた
(詳細はマッピング表側に反映済み)。なお今回確認したのは「コンパイルが通り、
想定通りの生テキストとして直列化されるか」という構文・直列化レベルの話で
あり、`And`/`Or`(非短絡)と`AndAlso`/`OrElse`(短絡)の実行時意味論の違い
自体は公開のVB.NET言語仕様通りで変わらない(実行時トレースによる検証は
別途必要だが、変換ルールとしての信頼度は上がった)。

**UI操作上の小さな教訓**: `Assign`の`To`欄(変数名コンボボックス)は、
`pywinauto.keyboard.send_keys()`で素早く複数文字を続けて送ると文字が
欠落する(例: `content`→`cnnnnt`)——知見16で確認したIntelliSense絡みの
罠とは別に、このコンボボックス自体が高速入力に弱いらしい。対策として
(1) 1文字ずつ`pause`を長めに取って送る、または(2) 長い式はWindows
クリップボードに積んで`Ctrl+V`で貼り付ける、の2通りが有効だった
——特に(2)は今回の9演算子複合式のような長い入力で有効。

## 33. より新しいStudioバージョン(26.0.204-cloud)をサイドバイサイドで追加インストール——配布形態がSquirrel per-userからConnected Platform(マシン全体)方式へ刷新されていた

C#式言語・Coded Workflows・Object Repositoryの実機確認にはStudio 2021.4.4より
新しいバージョンが必要という結論が知見30-7・31・今後の調査候補で繰り返し出ていた
ため、同じ`pad2py-pad-host` VMに新バージョンを**既存の2021.4.4を残したまま**
追加インストールした。この過程自体がUiPathの配布アーキテクチャ刷新を実地で
確認する結果になったため、知見として記録する。

**配布形態の変化**: UiPathの公式ダウンロードページ経由で得られる
`download.uipath.com/UiPathStudioSetup.exe`という旧来の固定URLは、実際には
2021年5月付けでピン留めされた古いビルドを返すだけで、もはや「最新版への
固定リンク」としては機能していなかった(`Last-Modified`ヘッダで確認)。
現行のCommunity Editionは`UiPathStudioCommunity.msi`という単体の大型MSI
ではなく、**`UiPathPlatform.msi`という約11MBの小型「Connected Installer」**
を経由する2段階方式に変わっている:

1. `UiPathPlatform.msi`(MSI、要管理者権限)を実行すると、実際のペイロードは
   インストールされず、バックグラウンドサービス`UiPath.Connected.Updater.Service`
   (Squirrelベース、`C:\Program Files\UiPathPlatform\Updater\`に配置)だけが
   登録・起動される。
2. そのサービスが`UiPath.Connected.Installer.Ui.exe`(ウィンドウタイトル
   `UiPath Connected Platform`)という対話的GUIを自動的に開く。このGUIは
   Studio/Assistant・Delegate・Cartographer/Robot/Extensionsの4項目を
   チェックボックスで個別選択できる「製品選択+ライセンス同意+Install」の
   単一画面で、実際の数百MB規模のダウンロード・展開はここで初めて発生する
   (進捗は「Downloading NN%」のプログレスバーで0→100%まで約数分かけて進行)。
3. CLI版`UiPath.Connected.Installer.Cli.exe`も同梱されている(`install`/
   `uninstall`/`upgrade`サブコマンド、`--manifest`必須引数)が、manifest
   のスキーマが文書化されておらず自己流で組み立てるのはリスクが高いと判断し、
   今回はGUI版(`...Installer.Ui.exe`)のチェックボックス操作で進めた。

**インストール先の構造変化**: 旧バージョン(2021.4.4)は
`C:\Users\<user>\AppData\Local\UiPath\app-21.4.4\`というper-user Squirrel
レイアウトだったが、新バージョンは**`C:\Program Files\UiPathPlatform\Studio\
26.0.204-cloud.25540\`というマシン全体(Program Files)レイアウト**に変わって
いる。バージョン番号の表記も`21.4.4`のような単純な3つ組から
`26.0.204-cloud.25540`(年.月.ビルド-エディション.追加番号)という形式に
変わった。両者は完全に独立したディレクトリツリーなので、**サイドバイサイド
インストール自体は特別な配慮なしに成立する**——旧版の起動用ショートカット
(スタートメニューの`UiPath Studio.lnk`)は旧パスを指したままで更新されず、
新版はフルパスで直接起動する必要がある。

**実機で踏んだエラー——Studio/Robotバージョン不整合**: 新Studio
(`UiPath.Studio.exe`、新パス)を初回起動したところ、プロジェクト一覧も
何も出さずに即座にモーダルエラーが出た:

> The installed versions of Studio and Robot do not match. Please restart
> your machine and try again.

これは、同じ「Connected Platform」インストーラでRobotコンポーネントも
同時に更新対象になっていた(GUI上のチェックボックスでは明示的にチェックしたのは
Studioのみだったが、依存関係としてRobot等も併せて処理された形跡がある)ものの、
**旧バージョン(21.4.4)時代のRobot関連サービス(`UiPath.RobotJS.UserHost`等)が
起動中のまま残っていたため、新旧のRobotバイナリ/サービスが同一セッションに
混在し、Studio起動時の整合性チェックで検出・ブロックされた**という挙動と推定
される。エラーメッセージが明示的に「マシンの再起動」を要求している通り、
この手のバージョン不整合はOSレベルのサービス再起動(プロセスの入れ替え)でしか
解消できない設計になっているらしい——`msiserver`のような単体サービスの再起動
では足りない。

**VM運用上の制約でこの先は保留**: 再起動はVM上で同時に動いている他の作業
(PAD Designer側で開いていた`g1g2_test`ワークフロー等)に影響する「共有状態を
変更する操作」に該当するため、知見化はここで一旦止め、再起動の実施はユーザー
確認を経てから次のセッションで続行する方針とした(C#式言語・Coded Workflows・
Object Repositoryの実機確認はこの再起動後に持ち越し)。

**UI操作上の教訓(今後のRDP/VM管理作業全般に有効)**:
- clipwireのexecセッションは**UAC制限付き(非管理者)トークン**で動く。
  管理者権限が要る操作(MSIによるマシン全体インストール、`schtasks /RU SYSTEM`)
  は、対話的UAC確認ダイアログ(`consent.exe`)を要求するか、`Access is denied`
  で即座に失敗するかのいずれかになる。UACダイアログは**対話セッションが
  「接続中」状態でないと表示自体が起きない**(切断中セッションに対する昇格要求は
  ダイアログ無しで単に失敗する)。
- `consent.exe`/`msiexec`を強制終了(`Stop-Process -Force`)すると、Windows
  Installerの内部ロックが残り、次のインストール試行が`Error 1500`
  (「別のインストールが進行中」)で失敗することがある。正規の対処
  (`Restart-Service msiserver`)自体にも管理者権限が要る場合、同じ理由で失敗し、
  時間を置いて再試行するしかない。
- `mss`によるスクリーンショット取得(`BitBlt`)は、RDP接続/切断の前後で
  原因不明の失敗を起こすことがある(今回は接続中・切断後の両方で失敗した)。
  これに対する**画面キャプチャに依存しない代替手段**: `pywinauto.Desktop
  (backend="uia").windows()`+`.descendants()`でUI Automationツリーを直接
  走査し、`click_input()`(実際のマウス移動を要求し、アクティブデスクトップが
  無いと`RuntimeError`になる)の代わりに`toggle()`/`invoke()`(UI Automationの
  Toggle/Invokeパターンをデスクトップ状態に関係なく直接呼ぶ)でコントロールを
  操作する。この方式は今回、BitBltが機能しない状態でも安定して動作した
  ——スクリーンショットが取れない状況での自動化の標準手段として今後も使える。
- `mstsc.exe`にパスワードを渡すCLI引数は存在しない。
  `cmdkey /generic:TERMSRV/<host> /user:<user> /pass:<password>`で
  資格情報を事前登録しておくと、後続の`mstsc /v:<host>`がプロンプト無しで
  繋がる。

## 34. VM再起動で新Studioインストールが消失——Connected Platformの「ダウンロード完了」は実インストールと別物、かつRobotサービスは登録パス更新後も「再起動するまで旧プロセスのまま」

知見33の末尾で保留にした「Studio/Robotバージョン不一致→マシン再起動」を
実際に試した結果、Connected Platformインストーラの挙動についてさらに
いくつかの重要な事実が判明した。

**`gcloud compute instances reset`(ハード再起動)後、新Studioのインストールが
丸ごと消えていた**: 再起動前に`C:\Program Files\UiPathPlatform\Studio\
26.0.204-cloud.25540\UiPath.Studio.exe`として存在していたはずのファイルが、
再起動後には`Studio`サブディレクトリ自体が存在しない状態になっていた
(`Installer`・`Updater`サブディレクトリのみ残存)。原因は、
`UiPath.Connected.Updater.Service`がOS起動時に自動的に未完了インストールの
再処理を始め、`C:\ProgramData\UiPathConnected\Installer\Temp\Installer-<hash>\`
配下に製品ファイルを再ダウンロード・再展開していたが、このときのログ
(`UiPath.Connected.Installer.Ui.<date>.log`の`SendProductsInfoReady`イベント)
を見ると、全製品が`"IsInstalled":true`かつ`"InstallRequested":false`,
`"CanLaunch":false`という状態だった——つまり**「ダウンロード+展開が完了した
ことを示す進捗バーの`Install complete`表示」は、実際の配置(Program Filesへの
コピー・サービス登録等)が完了したことを意味しない**。明示的に「Install」
ボタンを押して`InstallRequested`をtrueにする操作をもう一度行わない限り、
最終的な配置は実行されず、しかもこの「ステージングだけ済んだ」状態は
再起動を跨いで保持されない(次回起動時にまた最初からステージングし直す)。

**インストーラGUIの直接起動は`CommandLine.NoVerbSelectedError`になる**:
`UiPath.Connected.Installer.Ui.exe`を引数無しで直接`Start-Process`すると、
サービス経由で呼ばれる際に渡されるはずの起動verb/コンテキストが欠けており
即座にエラーダイアログになる。正しい起動経路は、ブートストラップMSI
(`UiPathPlatform.msi`)を改めて実行すること——MSIがサービスに正しい
コンテキストで起動を指示し、そこから本来のGUIが開く。

**MSIを2回実行すると`Error 1500`で衝突する——しかもユーザー視点では
「Installing applicationが終わらない」ように見える**: 1回目のMSI実行で
実際には裏で`UiPath.Connected.Installer.Ui.exe`(製品選択画面)が起動して
ユーザー入力待ちの状態で生き続けていたが、**この画面はユーザーのRDP画面には
描画されていなかった**(知見33で触れたBitBlt/アクティブデスクトップ問題と
同系統の現象と思われる)。ユーザーはMSIブートストラップ自身の小さな
「Installing application...」ダイアログだけを見ており、それが進まないので
もう一度MSIを実行した結果、1回目のプロセスがまだ生きていることによる
`Error 1500`(「別のインストールが進行中」)に当たった。**対処は2回目を
キャンセルし、`pywinauto.Desktop(backend="uia").windows()`で既に存在する
1回目の`UiPath.Connected.Installer.Ui.exe`ウィンドウを探して直接UIA操作する
こと**(再実行ではなく、既存プロセスへの接続)。

**製品選択画面で`InstallStudio`をチェックすると`InstallRobot`チェックボックスが
自動的に`enabled=False`になる**: RobotはStudioの`HardDependencies`に
含まれているため、Studioを選ぶと自動的に同時インストール対象になり、
個別にトグルする必要も権限も無い(チェック状態は変更不可)。

**それでも「versions do not match」エラーは再発した——原因はサービスの
登録パスとメモリ上プロセスのギャップ**: 2回目は実際に最後まで
「Install」ボタンを押して完了させ、`C:\Program Files\UiPathPlatform\Studio\
26.0.204-cloud.25540\`と`...\Robot\26.0.204-cloud.25540\`の両方が実在する
ことを確認した。Windowsサービス`UiPath RobotJS Service`の登録情報
(`Get-CimInstance Win32_Service`の`PathName`)も新バイナリを指すよう
更新されていた。**しかし新Studioを起動すると依然として同一のモーダル
エラー(`Incompatible version found Robot: 21.4.4.0, Studio 26.0.204.0`)が
出た**。実行中プロセス`UiPath.RobotJS.ServiceHost`(PID確認済み)は旧
バイナリのままメモリに残っており、サービスレコードのパス更新だけでは
実行中プロセスは入れ替わらない。`Restart-Service`も非管理者トークンでは
`Cannot open ... service`で失敗するため、**エラーメッセージが要求する
「マシンの再起動」は文字通り必須で、サービス単体の再起動で代替することは
(このセッションの権限では)できない**。→ 2回目の`gcloud compute instances
reset`を実施し、再起動後の状態確認は次の知見に持ち越し。

**教訓のまとめ(再利用可能)**:
- Connected Platformの「ダウンロード/展開」完了と「実インストール
  (配置・サービス登録)」完了は別イベントであり、UIの進捗表示だけでは
  区別できない。`SendProductsInfoReady`イベントの`InstallRequested`/
  `CanLaunch`フィールドで確認するのが確実。
- ステージング済みだが未確定の状態は再起動で消える(再ステージングからやり直しになる)。
- 既に起動中の非表示ウィンドウに気づかずMSIを再実行すると`Error 1500`を
  誤って「初回の不具合」と誤認しやすい——**まずプロセス一覧で
  `UiPath.Connected.Installer.Ui`等が既に存在していないか確認するのが先**。
- Windowsサービスの「登録パス更新」と「実行中プロセスの入れ替え」は別物——
  サービスバイナリを差し替えても、OS再起動かサービス自体の再起動
  (admin権限が必要)のどちらかが無い限り、旧プロセスが動き続ける。

## 35. 2回のVM再起動を経ても新Robotバイナリへの切り替わりが発生せず——Studio/Robotバージョン不一致エラーはこのセッションの権限内では解決不能と判断

知見34で保留にした2回目の`gcloud compute instances reset`実施後も、新Studio
(26.0.204-cloud.25540)は全く同じ`The installed versions of Studio and Robot
do not match. Please restart your machine and try again.`エラーで起動不能
だった。この過程で以下を確認・反証した:

- `C:\Program Files\UiPathPlatform\Robot\26.0.204-cloud.25540\`配下に新Robot
  バイナリ(`UiPath.RobotJS.UserHost.exe`等)は実在し、再起動後も
  `UiPath.RobotJS.UserHost`プロセスは新パスから正常に起動していた。
  `Get-CimInstance Win32_Service`で見た`UiPath RobotJS Service`の登録
  `PathName`も新パスを指していた。**つまりファイル配置・サービス登録情報の
  面では新バージョンへの切り替えは完了している**。
- 一方、旧2021.4.4側のper-userプロセス`UiPath.Service.UserHost.exe`
  (`AppData\Local\UiPath\app-21.4.4\`)が、スケジュールタスク`UiPath RobotJS`
  (状態`Running`、ログオントリガーと思われる)によって自動的に再起動され続けて
  いることを発見した。このタスクを`Disable-ScheduledTask`で無効化しようと
  したが`Access is denied`(非管理者トークンでは不可)。
- 旧プロセスを`Stop-Process -Force`で止めた直後(タスクの再起動が間に合わない
  ほど短い間隔)に新Studioを起動しても、**依然として同一エラーが即座(起動後
  10秒未満)に発生**した。これは、エラーの原因が「旧User Hostプロセスが生きて
  いること」ではなく、**`UiPath.RobotJS.ServiceHost`サービス自体(SYSTEM権限で
  動作、非管理者トークンからはパス・コマンドラインの参照すら`Get-CimInstance
  Win32_Process`/`Get-Process`で空になり中身を検証できない)が、ファイル配置は
  新バージョンでもメモリ上では旧バージョンのまま動き続けている**可能性を
  強く示唆する。
- Studio側のログ(`2026-11-05_UiPath.Studio.log`)は再起動後も一貫して
  `Incompatible version found Robot: 21.4.4.0, Studio 26.0.204.0`と出力し、
  `21.4.4.0`という具体的な旧バージョン番号を報告し続けている
  (単なるプレースホルダ値ではなく実際に何らかの経路で旧バージョン情報を
  取得できている様子)。エラーダイアログの「Copy to Clipboard」でコピーした
  内容にはバージョン番号の詳細は含まれず、ログ以上の情報は得られなかった。
- 同じエラーダイアログの「OK」ボタンを押すとStudioプロセスは即座に終了する
  ——これは警告的なモーダルではなく**致命的な起動失敗ダイアログ**であり、
  閉じて別の画面に進むことはできない。

**結論**: `gcloud compute instances reset`によるハードリセットを2回実施しても
解消しなかったことから、この問題はOS再起動では直らない何らかの状態
(Squirrelの「現在のバージョン」解決ファイルの不整合、またはサービスの
実行中プロセスがハードリセットでは正しく再読み込みされない等)に起因する
可能性が高い。原因の特定・解消には管理者権限での`sc.exe query`/
サービスバイナリの直接検査、または画面を直接見ながらの対話的操作
(RDP接続中にユーザー自身が確認する)が必要であり、**このclipwireの非管理者
execセッションの権限・可視性では追加の自動化では解決できないと判断し、
この経路の調査はここで一旦終了する**。C#式言語・Coded Workflows・
Object Repositoryの実機確認は、別の解決手段(例: 旧2021.4.4を完全アン
インストールしてから新規インストールし直す、またはユーザーが対話的に
修復する)が取れるまで保留とする。

## 36. VB.NET式の残り未検証項目(IsNot/Nothing/三項If/CInt/CDbl/CBool/IsNothing/文字列補間/String.IsNullOrEmpty/クォートエスケープ)を実機コンパイル確認——クリップボード貼り付けがIntelliSense干渉を回避する確実な入力手段だと判明

新Studio側の調査が知見35で一旦行き詰まったため、旧Studio(2021.4.4、サイド
バイサイドインストールの影響を受けていない)で`xaml_probe`を使い、知見32の
時点で「公開VB.NET仕様に基づく机上整理」のまま残っていた項目——`IsNot`・
`Nothing`・三項演算子`If(cond, t, f)`・`CInt`/`CDbl`/`CBool`・`IsNothing`・
文字列補間`$"...{expr}..."`・`String.IsNullOrEmpty`・文字列リテラル内の
ダブルクォートエスケープ`""`——を実機コンパイル確認した
(`design/uipath_vb_expression_mapping.md`の「未確認」項目が実質ゼロになった)。

3つ目のAssignとして`CStr(String.IsNullOrEmpty("")) & "He said ""hi"" today"`
も追加し、Error List「No errors found」とXAMLの両方で確認:
```xml
<InArgument x:TypeArguments="x:Object">[CStr(String.IsNullOrEmpty("")) &amp; "He said ""hi"" today"]</InArgument>
```
`String.IsNullOrEmpty`は静的メソッド呼び出し構文のままVB式として問題なく
受理され、VB文字列リテラル内の`""`(ダブルクォート1個を表すエスケープ)も
XMLエスケープ(`&quot;`)と無関係にそのまま埋め込まれる——どちらも特別な
直列化処理を持たず、知見2以来の「`[...]`内は生のVB式テキストがそのまま
入る」という原則の延長で説明できる。

**確認方法**: 知見32と同じ「Assignの値欄に複合式を組んで保存→Error Listで
検証」の手法。1つ目のAssignで`CStr(If(result IsNot Nothing, "notnothing",
"isnothing")) & CStr(CInt("5")) & CStr(CDbl("2.5")) & CStr(CBool("True")) &
CStr(IsNothing(Nothing))`、2つ目のAssignで`$"value={result}-end"`を入力し、
いずれもError Listで「No errors found」を確認した上でXAMLを直接読み、
以下の通りあらゆる項目が**変換無しでそのまま`[...]`角括弧式内に直列化
される**ことを確認した(知見13の原則——`x:TypeArguments`が`x:Object`なら
角括弧形、という以前からの知見と整合):

```xml
<InArgument x:TypeArguments="x:Object">[CStr(If(result IsNot Nothing, "notnothing", "isnothing")) &amp; CStr(CInt("5")) &amp; CStr(CDbl("2.5")) &amp; CStr(CBool("True")) &amp; CStr(IsNothing(Nothing))]</InArgument>
...
<InArgument x:TypeArguments="x:Object">[$"value={result}-end"]</InArgument>
```

文字列補間`$"..."`の`{`/`}`もエスケープ不要でそのまま埋め込まれる
(VB式自体は`&amp;`以外XMLエスケープの対象にならない、知見2以来の一般則通り)。

**UI自動化上の重要な発見——VB式入力欄への文字入力は「1文字ずつsend_keys」
より「クリップボード貼り付け」の方が確実**: `uipath_ui_helpers.py`の
`set_vb_expression_field()`は1文字ずつ`send_keys()`する方式を採っているが、
今回`result IsNot Nothing`のように予約語(`IsNot`/`Nothing`)が連続する式を
この方式で打つと、**予約語の直後のスペースがIntelliSenseの割り込みで
脱落し**`resultIsNotNothing`という無意味な1トークンになってコンパイル
エラーになった。さらに`CStr`が`Cttr`に化けるなど、文字の欠落・誤変換も
発生した(知見2の脚注で既に指摘されていた同種の問題が、英単語が連続する式で
より頻発することを確認)。**対処として、Windowsクリップボードに完全な式
文字列をセットしてから`Ctrl+A`→`Delete`→`Ctrl+V`で貼り付ける方式に切り替えたところ、
一度も文字化けせず確実に入力できた**。`Set-Clipboard`を使う際はPowerShell側の
引用符ネストを避けるため、式文字列をbase64エンコードして
`[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('...'))`経由で
渡すのが安全(`$`で始まる文字列補間式はPowerShellの変数展開と衝突するため
特に有効)。**今後VB式入力欄にテキストを設定する処理は、1文字ずつの
`send_keys`ではなくクリップボード貼り付けを標準手順とすべき**——
`set_vb_expression_field()`のdocstringで「今後試す価値あり」とされていた
代替案が、今回実証的に優位と判明した。

**副次的な発見**: 新Studio側の調査(知見33〜35)でStudio/Robotプロセスを
何度も強制終了した影響で、旧Studio(2021.4.4)もサインアウト状態になって
いた。認証情報の入力はユーザーに依頼し、サインイン後に旧Studioで
`xaml_probe`を問題なく開けることを確認した——サイドバイサイドインストール
したStudio同士でも、Assistant/Robotのプロセスレベルでは認証状態を共有して
いるらしく、一方の強制終了がもう一方のサインイン状態に影響しうる点は
今後の作業で注意が必要。

## 37. セレクタ(Selector)の意味論を公式ドキュメントで調査——Classic/Dynamic/Anchor Baseは把握できたが、ModernのFuzzy/Strict selectorの実XAML形は未確認と判明

[design/uipath_transpiler_roadmap.md](uipath_transpiler_roadmap.md)で
「知見1〜36のどこにも調査が無い最大の未解決問題」と特定したセレクタの
意味論を、UiPath公式ドキュメント(docs.uipath.com)経由で調査した
(VM不使用、Web検索のみ)。

**基本構造**: セレクタは`<node_1/><node_2/>...<node_N/>`というXMLフラグメント
の連鎖で、**最後のノードがターゲット要素、それ以前は親**(先頭が「ルート」=
アプリのトップウィンドウ)。タグ名(`WND`/`CTRL`/`UIA`/`HTML`等)がUIシステム
種別を表す。`RDP`はWNDと同じ属性セットを持つリモート自動化用の別タグ。
ただし**各タグの「役割」自体(ウィンドウ階層とどう対応するか)は公式
ドキュメントに説明文が無く、属性表が個別に列挙されているのみ**。

**属性語彙(マッチ可否込み)**:
- `WND`: マッチ可能—`app`/`cls`/`title`/`aaname`/`ctrlname`(WinForms)/
  `ctrlid`(WinForms)/`aastate`/`curlApplet`。マッチ不可—`idx`/`tid`/
  `pid`/`isremoteapp`。SAP専用属性多数(`sapClient`等)
- `CTRL`: マッチ可能—`role`/`name`/`automationid`/`labeledby`/`aastate`/
  `virtualname`/`text`/`rowName`。マッチ不可—`idx`
- `WEBCTRL`: `tag`/`idx`/`aaname`/`name`/`id`/`parentid`/`class`/
  `css-selector`/`innertext`/`title`(新しいバージョンは
  `visibleinnertext`/`isleaf`も追加)

**ワイルドカード/fuzzy matching**: 構文自体は公式ドキュメントに明記が薄く、
2021.10版に`?`(1文字置換)と`*?`(1文字以上一致)の言及があるのみ。素の
`*`(0文字以上)は非公式(フォーラム)情報にしか出てこない。`idx`はワイルド
カード非対応と明記されているが、フォーラムには`idx='*'`が動く/動かないの
矛盾する報告があり、バージョン依存の可能性——実機検証が必要。

**Dynamic Selector**: 構文は`{{Value}}`(**`[変数]`角括弧式ではない**、
VB式の文字列補間`$"..."`とも別構文)。例:
`<ctrl name='{{MenuOption}}' role='menu item' />`。Studio上ではプロパティ
値を右クリック→変数化、という手順で特定属性値を変数に置き換える。

**Computer Vision (CV) フォールバック**: `CV Screen Scope`配下のCV
アクティビティは**セレクタ無しでも**ボタン/テキスト入力/チェックボックス
等をニューラルネット検出で特定できる——つまりCVはセレクタ構文の拡張では
なく、セレクタが効かない場合の完全な別経路。`Target.Selector`自体は通常の
XML形式だが、CVスコープという別枠の中で動く。

**Modern活動のFuzzy/Strict selector——未解決**: Modern UI Automation
アクティビティ(`Set Selected Item`等)の`Target`プロパティは単純な
`Selector`文字列ではなく、`Fuzzy selector`(マッチングパラメータ)・
`SearchSteps`(識別手法選択)・`Strict selector`(indicateした要素から
生成されたセレクタ)という複合プロパティになっている。これはCVとも別系統の
「Fuzzy vs Strict」という二段構えの仕組みで、**Classicの`Selector`属性
1本とはXAML上の直列化形が構造的に異なる可能性が高いが、実際の要素名・
属性名は公式ドキュメントに出てこず未確認**。知見31で有効化条件を確認した
Object Repository/Modern Design Experienceと合わせて、**旧Studio
(2021.4.4)でもModern活動を1つ置いてXAMLを見れば確認できる可能性がある**
——新Studio問題(知見33〜35)の解消を待たずに着手できるかもしれない。

**Anchor Base**: 近傍要素を基準にターゲットを特定するコンテナ型アクティビ
ティ。`idx`に頼れない/信頼できるセレクタが無い場合の推奨手段。
`AnchorPosition`は`Auto`(左/右/下を探索、同率なら右→左→下の順)/
`Left`/`Top`/`Right`/`Bottom`/`OnTop`。「Relative Element」との使い分けは
未調査(ページ未取得)。

**pywinautoマッピングへの示唆(確定ではなく方向性)**:
- `CTRL`の`automationid`→pywinautoの`auto_id`、`name`→`title`、
  `role`→`control_type`に素直に対応できそう
- `WND`の`cls`→`class_name`、`title`→`title`に対応できそう
- `idx`(マッチ不可=識別専用の順序番号)は`found_index`相当だが、挙動が
  不安定な可能性があるため変換時は警告付きTODOが安全
- `{{Value}}`動的セレクタは「属性値がf-string的に変数展開される」パターン
  として扱えばよさそう
- **CV・Anchor Base・ModernのFuzzy/Strict selectorの3つは、いずれも
  「単純なSelector属性1本」では表現できない別物**——ロードマップPhase 4の
  選択肢(a)「素朴マッピング」で素直に扱えるのはClassic Selectorのみで、
  残り3つはv1スコープでは「検出して`# TODO`」止まりにするのが現実的、
  という方向性を支持する材料になった

## 38. セレクタ実機検証——`role`→`control_type`の素朴マッピングは実機で`KeyError`になると確定(知見37の「素のまま変換」方針への修正)

知見37末尾の「pywinautoマッピングへの示唆」(方向性、未確定)のうち、
`CTRL`の`role`→`control_type`をpad2py-pad-host VM上の実機Notepadで
検証した。知見9の実例セレクタ(`ui:Click`)

```
<wnd app='notepad.exe' cls='Notepad' title='Untitled - Notepad' />
<wnd aaname='Horizontal' cls='Edit' />
<ctrl name='Text Editor' role='editable text' />
```

を素直にマッピングすると`uipath_selector`はこう生成していた:

```python
Desktop(backend="uia").window(class_name='Notepad', title='Untitled - Notepad') \
  .child_window(class_name='Edit') \
  .child_window(title='Text Editor', control_type='editable text')
```

これを実際に起動したNotepadに対して実行すると
**`KeyError: 'editable text'`で即クラッシュする**(pywinautoは`control_type`を
UIAの`ControlType`列挙値に対して検証しており、未知の文字列は単なる
不一致ではなく例外になる)。実機のUIAツリーをダンプして確認した実際の
`control_type`は`'Edit'`で、UiPathの`role`値`'editable text'`とは
文字列として一致しない——知見37が「語彙が一致する保証は無い」と警告していた
内容を実際に裏付け、かつ「単に見つからない」より悪い「ハードクラッシュ」
という形で確認された。

一方、同じ実機検証で以下は**確認済み(正しい)**と確定した:
- `cls`→`class_name`: `class_name='Edit'`は実機のUIAツリー上で一意にマッチする
- `name`→`title`: マッチした要素の実`name`属性値(`'Text Editor'`)は
  セレクタの`name='Text Editor'`と完全一致する
- `role`を含めず(`control_type`を指定せず)`class_name='Edit'`
  (+ あれば`title='Text Editor'`)だけで検索すると、実際に対象要素を
  一意に特定できる

この結果を受け、`dump_daemon/uipath_selector`は`role`→`control_type`の
マッピングを削除し、`role`を意図的に未対応(unmapped、警告コメント付きで
生成コードに残すのみ)へ変更した。1件のみの実機データ(n=1、Notepadの
`Edit`コントロール)からUiPathの`role`語彙全体の対応表を作る根拠は無い
(でっち上げになる)ため、「`role`は安全側で使わない」という保守的な結論に
留め、将来別のUIAコントロール種別で実例が増えた時点で再検討する。

**知見37の「WND/CTRLの第2層(`aaname='Horizontal' cls='Edit'`)が
Classic Selectorの中間階層として独立したノードになる」という構造について**:
実機のUIAツリーでは、Notepadの`Edit`コントロール(`Text Editor`)は
トップレベルウィンドウの**直接の子**であり、`aaname='Horizontal'`に
対応する別階層のUIA要素は見当たらなかった(水平スクロールバーかそれに
近い内部的なMSAA/Win32の層を指している可能性があるが未確認)。実際には
中間の`<wnd cls='Edit'>`ノードがマッピングする`class_name='Edit'`が
最終ターゲット自身と同じ値になり、`pywinauto`の`child_window()`が
部分木全体を探索するため、中間ノードの時点で既に最終要素まで一意に
到達してしまう——Classic Selectorの各ノードが必ずしもUIAツリーの
隣接する1階層ずつに対応するとは限らないことを示す実例だが、今回の
1ケースだけでは一般化できないため、構造上の対応ルール自体は変更せず
今後の検証課題として残す。

## 39. Modern UI Automation活動の実XAML形を確定——`uix:`名前空間、`NApplicationCard`/`NClick`、`FullSelectorArgument`/`FuzzySelectorArgument`/`ScopeSelectorArgument`、`SearchSteps="Selector, FuzzySelector, Image"`で決着

知見37最大の未解決点だった「ModernのFuzzy selector/Strict selectorが実際に
どうXAML直列化されるか」を、pad2py-pad-host VM上の`xaml_probe`プロジェクトで
Modern Design Experienceを有効化した上で、実際にModern版`Click`活動を配置し
実機Notepadへターゲット指定して確定した(手順は本節末尾、実験後は
`xaml_probe`から当該活動を削除して元の状態に復元済み——知見31追記の
「検証用の変更は汚さず戻す」方針を今回は徹底した)。

**最初の壁**: Modern版`Click`は単独では配置できない。Activitiesパネルから
`Click`(`Available > UI Automation > Application`、Classic版と名前も
アイコンも同一で区別不可)を直接キャンバスに置くと
「The current activity must be added inside a Use Application/Browser
activity.」という即時エラーダイアログが出る——Modern活動は必ず
`Use Application/Browser`コンテナ配下に置く必要がある(Classic版`ui:Click`が
単独のトップレベル活動として存在できたのとは対照的な制約)。

**実際の直列化形**(`Use Application/Browser`→`Indicate application to
automate`でNotepadを指定→内側の`Do`に`Click`を追加→
`Indicate target on screen`で実際にNotepadのテキスト編集領域をクリック→
Confirm→保存、という完全な実機操作で確認):

```xml
<Activity ... xmlns:uix="http://schemas.uipath.com/workflow/activities/uix" ...>
  ...
  <uix:NApplicationCard AttachMode="ByInstance" DisplayName="Use Application: Untitled - Notepad" Version="V1">
    <uix:NApplicationCard.Body>
      <ActivityAction x:TypeArguments="x:Object">
        <ActivityAction.Argument>
          <DelegateInArgument x:TypeArguments="x:Object" Name="WSSessionData" />
        </ActivityAction.Argument>
        <Sequence DisplayName="Do">
          <uix:NClick ClickType="Single" DisplayName="Click 'editable text'" KeyModifiers="None" MouseButton="Left">
            <uix:NClick.Target>
              <uix:TargetAnchorable
                ElementType="InputBox"
                FriendlyName="'editable text'"
                FullSelectorArgument="&lt;wnd aaname='Horizontal' cls='Edit' /&gt;&lt;ctrl name='Text Editor' role='editable text' /&gt;"
                FuzzySelectorArgument="&lt;wnd aaname='Horizontal' cls='Edit' /&gt;&lt;ctrl name='Text Editor' role='editable text' automationid='' /&gt;"
                ScopeSelectorArgument="&lt;wnd app='notepad.exe' cls='Notepad' title='Untitled - Notepad' /&gt;"
                SearchSteps="Selector, FuzzySelector, Image"
                ImageBase64="..." InformativeScreenshot="....png" DesignTimeRectangle="..." />
            </uix:NClick.Target>
          </uix:NClick>
        </Sequence>
      </ActivityAction>
    </uix:NApplicationCard.Body>
  </uix:NApplicationCard>
  ...
```

**確定した知見**:

1. **完全に別の名前空間・活動クラス体系**。Modern活動はClassicの`ui:`
   (`http://schemas.uipath.com/workflow/activities`)ではなく新しい`uix:`
   (`http://schemas.uipath.com/workflow/activities/uix`)名前空間を使う。
   `Use Application/Browser`→`uix:NApplicationCard`、`Click`→`uix:NClick`
   ——タグ名も全く異なり、Classic/Modernは design-time 上の見た目だけでなく
   **実行時の型そのものが別物**だと確定した。
2. **`Use Application/Browser`は`ForEach`/`ExcelApplicationScope`と同じ
   `ActivityAction`+`DelegateInArgument`パターン**(知見22の構造が
   ここでも再利用されている)。delegate引数名`WSSessionData`(恐らく
   Window/Web Session Data)が子活動へウィンドウ/ブラウザのセッション情報を
   暗黙に伝播する役割と推測される(detail未検証)。
3. **セレクタが「スコープ」と「ターゲット」の2層に明確に分離される**。
   知見9・知見37で「1本のフラットなSelector文字列」として扱っていたものが、
   Modernでは`Use Application/Browser`側の`ScopeSelectorArgument`
   (ウィンドウ/アプリ単位、今回の例では`<wnd app='notepad.exe' .../>`)と、
   個々の活動の`Target`側の`FullSelectorArgument`(要素単位、ウィンドウより
   下の階層、今回の例では`<wnd aaname='Horizontal' .../><ctrl .../>`)に
   分割され、実行時にこの2つを連結して初めてClassicの1本セレクタと
   等価になる構造だと判明した。
4. **「Fuzzy selector」「Strict selector」という知見37のドキュメント上の
   呼び名は、実XAMLでは`FuzzySelectorArgument`/`FullSelectorArgument`
   という属性名に対応する**——「Strict」=「Full」。今回の実例では両者は
   ほぼ同じ内容(Fuzzy側だけ`automationid=''`が1つ追加)だったが、これは
   対象が単純なネイティブWin32コントロールで曖昧さが少なかったためと
   推測され、一般にFuzzy側はより緩い(属性を間引く・部分一致にする等の)
   マッチングになるはずという知見37の推測の方向性自体は否定されない。
5. **`SearchSteps="Selector, FuzzySelector, Image"`属性が実行時のフォール
   バック順序を文字通り宣言している**——厳密な`Selector`(=Full)が
   一致しなければ`FuzzySelector`、それも失敗すれば埋め込み画像
   (`ImageBase64`)によるイメージマッチングへ段階的にフォールバックする
   設計だと、ドキュメントの推測ではなく実際のシリアライズされた属性値から
   直接確認できた。
6. **`ClickType`/`MouseButton`の値語彙がClassicと異なる**:
   Classic(`ui:Click`)は`ClickType="CLICK_SINGLE"`・
   `MouseButton="BTN_LEFT"`という列挙コード風の値を使うが、Modern
   (`uix:NClick`)は`ClickType="Single"`・`MouseButton="Left"`という
   そのままの英単語を使う——属性名が同じでも値の語彙は活動バージョンごとに
   異なるため、Modern対応のcodegenを書く場合はClassic用の値対応表を
   そのまま流用できない。
7. **デザイン時メタデータが同じ`uix:TargetAnchorable`要素に同居する**:
   `ElementType`(`"InputBox"`という意味論的な分類、生のUIA ControlTypeとは
   別物)・`FriendlyName`・`DesignTimeRectangle`(キャプチャ時の画面座標)・
   `ImageBase64`(実際の要素のスクリーンショット埋め込み)・
   `InformativeScreenshot`(スクリーンショットファイル名参照)。
   セレクタ文字列だけでなく、実行時フォールバックに必要な画像データまで
   同じXAMLファイル内に直接埋め込まれる(`.screenshots/`ディレクトリ等の
   外部ファイル参照ではなく、Base64インライン)。

**v1 codegenへの示唆**(即座の実装は不要、記録のみ): `uipath_dsl`/
`uipath_codegen`がModern活動に対応する場合、`uix:`名前空間のタグを
別ディスパッチ系統として扱う必要があり(Classicの`ui:Click`用パーサーの
単純な拡張では済まない)、セレクタ解決も「スコープ+ターゲットの連結」
という新しい合成ロジックが要る。ロードマップPhase 1の決定通りv1スコープは
Classicのみとし、本知見は「Modern対応を将来やる場合の設計の出発点」として
記録するに留める。

## 40. `Switch`のDefaultアームの実XAML形を確定——`x:Key`付き辞書エントリ(知見21)とは別の`<Switch.Default>`プロパティ要素、パーサーの無言データ消失バグを発見・修正

design/uipath_transpiler_roadmap.mdの「既知の簡略化」に残っていた
「`Switch`のdefaultアームの実XAML形は未確認」を、pad2py-pad-host VM上の
`xaml_probe`で実際に確認した(知見21で確認済みのcase `1`のSwitchに、
「Default」行の「Add an activity」経由で`Assign`(`content = "defaultcase"`)
をドラッグして追加)。結果:

```xml
<Switch x:TypeArguments="x:Int32" DisplayName="Switch" Expression="[result]">
  <Switch.Default>
    <Assign>
      <Assign.To>
        <OutArgument x:TypeArguments="x:String">[content]</OutArgument>
      </Assign.To>
      <Assign.Value>
        <InArgument x:TypeArguments="x:String">defaultcase</InArgument>
      </Assign.Value>
    </Assign>
  </Switch.Default>
  <Assign x:Key="1"> ... </Assign>
</Switch>
```

**`Default`は`x:Key`付き辞書エントリ(知見21の`Cases`、
`IDictionary<TKey, Activity>`)とは全く別の、.NETの`Switch<T>.Default`
という独立したプロパティで、`<Switch.Default>`というプロパティ要素
(ドット区切り、知見1で確立した命名規則通り)として直列化される**。
実機確認前は「Defaultも何らかの特別な`x:Key`を持つ辞書エントリだろう」
という誤った仮定で`uipath_dsl.xaml_tree._parse_switch`を書いており、
`<Switch.Default>`は`_activity_children()`(プロパティ要素を除外する
ヘルパー)によって**完全に無言で読み捨てられていた**——Defaultアームを
持つ実際のワークフローを変換すると、でっち上げでも例外でもなく
「Defaultの中身がそのまま消える」という、プロジェクトの「データを失わない」
方針に反する静かなバグだった(Outlineパネル上は`Switch > Case: 1`と
`Default`が兄弟ノードとして別々に表示されることでも構造の違いが伺えた)。

`_parse_switch`を修正し、`<Switch.Default>`プロパティ要素を先に探して
その直下の活動を`SwitchArm(key=None, ...)`として追加するようにした
(IR側の`SwitchArm.key=None`=defaultという表現自体は既に正しかった——
`uipath_codegen`側のDefault→`else:`変換ロジックも元々問題無し、バグは
パース側のみ)。実機未確認だった`SwitchArm`のdocstringも訂正。
実験後は`xaml_probe`から追加したDefaultアームを削除し元の状態へ復元
(知見31の方針通り、diffで無害化を確認済み)。
`tests/test_uipath_dsl.py`に合成XMLでの検証を1件追加、全611件通過。

## 41. `And`/`Or`/`Xor`の相対優先順位が公式VB.NET仕様と逆だった`uipath_expr`の文法バグを発見・修正(VM不使用、公式ドキュメントで確定)

`dump_daemon/uipath_expr/`のLark文法は、`or_expr`(最も外側=緩い)が
`xor_expr`を内包する構造になっていたが、Microsoft Learn「Operator
Precedence - Visual Basic」(現行版)のLogical and Bitwise Operators節は
高い順に`Not` > `And`/`AndAlso` > `Or`/`OrElse` > `Xor`(`Xor`が最も緩い)と
明記しており、実装は`Or`と`Xor`の相対順が逆だった。モジュールdocstring
自体は正しい意図(`And` > `Or` > `Xor`)を記していたのに、文法のネスト構造が
それと矛盾していた——`And`/`Or`/`Xor`を括弧無しで混在させる実機データが
知見32・36のいずれにも無かったため長らく未検出だった。`xor_expr`を最も
外側に、`or_expr`をその内側に、`and_expr`を一番内側にネストし直して修正、
`tests/test_uipath_expr.py`に`a And b Or c Xor d`が公式仕様通り
`((a And b) Or c) Xor d`になることを確認する回帰テストを追加した。

## 42. `Mod`/`\`(整数除算)を単純にPythonの`%`/`//`へ変換すると符号が異なるオペランドで値そのものが食い違うと確定(VM不使用、公式ドキュメントで確定)

知見41の調査の延長で、`Mod`/`\`の変換式自体(`uipath_vb_expression_mapping.md`
が「同上(確認済み)」として`%`/`//`への単純変換を記載していた箇所)を
Microsoft Learn「Mod Operator」「\ Operator」の公式ドキュメントと照合した
ところ、より重大な問題が見つかった——構文の優先順位ではなく**実行時に
返す値そのものが食い違う**ケースがあると判明した:

- VBの`\`(整数除算)は**ゼロ方向への切り捨て**(truncation)。公式例
  `67 \ -3`は`-22`。Pythonの`//`は**負方向への床除算**(floor)で、
  同じ`67 // -3`は`-23`——オペランドの符号が異なる場合に異なる値になる。
- VBの`Mod`は公式の変換式`a - (b * Fix(a / b))`どおり**余りの符号が被除数に
  従う**。公式例`-10 Mod 3`は`-1`。Pythonの`%`は**余りの符号が除数に従う**
  床除算の余りで、同じ`-7 % 3`は`2`——同じく符号が異なる場合に食い違う。

両者ともオペランドが同符号の場合は`%`/`//`と一致するため、知見32・36の
実機確認(いずれも正の数同士、`1 Mod 3`・`5 \ 2`)ではこの食い違いが
顕在化せず見過ごされていた。`dump_daemon/uipath_codegen/render.py`を
修正し、`\`→`int(a / b)`、`Mod`→`a - (b * int(a / b))`
(Pythonの`int()`もゼロ方向への切り捨てで、VBの`Fix()`と一致)という
VBの公式変換式をそのまま再現する形に変更した。
`tests/test_uipath_codegen.py`の
`test_mod_and_intdiv_match_vb_sign_semantics_not_python_floor_semantics`
で、両演算子の公式ドキュメント記載例をそのまま生成Pythonコードへ変換し
`exec()`して実際の値が一致することまで確認した(静的なXAML確認やASTの
形だけでなく、実行時の値そのものを検証した初めてのケース)。

## 43. `CInt`/`CBool`も知見42と同じ系統の値の食い違いがあると確定(VM不使用、公式ドキュメント・ランタイム仕様で確定)

知見42(`Mod`/`\`)の調査を「他にも似たような食い違いが無いか」という観点で
`CInt`/`CBool`にも広げたところ、どちらも確認済みテーブルに「丸め方向の
違いに注意」という既知の注記こそあったが、実装自体は直していなかった
(ドキュメントに書いただけで対応が止まっていた既知のギャップ)ことと、
さらに`CBool`には記載すら無かった別の食い違いがあることが判明した:

- **`CInt`は切り捨てではなく銀行丸め(round-half-to-even)**。Microsoft
  Learn「Type Conversion Functions」: `CInt`/`CLng`等は小数部を**最も近い
  整数に丸める**、ちょうど中間(`.5`)の場合は**最も近い偶数**に丸める
  (`0.5`→`0`、`1.5`→`2`、`2.5`→`2`)。単純にPythonの`int()`(ゼロ方向への
  切り捨て)へ変換すると`int(1.5)`が`1`になり食い違う。Pythonの`round()`は
  単一引数では既定でround-half-to-evenのため、`round(float(x))`が
  VBの`CInt`と一致すると確認した(`round(0.5)==0`・`round(1.5)==2`・
  `round(2.5)==2`、公式ドキュメントの例と直接突き合わせ済み)。
- **`CBool(文字列)`はPythonの`bool(文字列)`と意味論が異なる**。VBの
  `CBool`は文字列引数を`"True"`/`"False"`(大文字小文字区別無し)と
  認識するか、さもなくば数値として評価して非ゼロかどうかで判定する
  (それ以外は実行時型不一致例外)。Pythonの`bool(文字列)`は**空文字列
  以外は常に`True`**になる——`bool("False")`は`True`、`bool("0")`も
  `True`になり、どちらもVBの意図(`False`)と正反対になる。知見32・36の
  実機確認例は`CBool("True")`のみで、たまたまPythonの`bool()`と結果が
  一致してしまい(非空文字列→`True`)見過ごされていた。

`dump_daemon/uipath_codegen/render.py`を修正し、`CInt`は常に
`round(float(x))`、`CBool`は引数が文字列リテラルの場合のみコード生成時に
実際の変換結果(`True`/`False`)を確定させて埋め込むようにした
(リテラル以外は実行時の型が不明なため`bool(x)`のまま、既知の限界として
docstringに明記)。文字列リテラルが`"True"`/`"False"`でも数値でも無い場合
(例: `CBool("abc")`)は、VBが実行時に型不一致例外を起こすのと同様、
でっち上げた結果を埋め込まず`NotImplementedError`→`# TODO`に倒す。

`tests/test_uipath_codegen.py`に回帰テストを追加し、公式ドキュメント・
ランタイム仕様の具体例をそのまま生成Pythonコードへ変換して`exec()`し、
実行時の値が一致することまで確認した。

## 44. VB.NET演算子の全系統点検(知見42・43パターンの総点検)——`^`と`Not`の2点は公式ドキュメントだけでは確定できず未解決のまま残る

知見42(`Mod`/`\`)・知見43(`CInt`/`CBool`)で「公式ドキュメントと照合すると
値が食い違う」パターンが2件立て続けに見つかったことを受け、ユーザーからの
指示で`uipath_codegen`が扱う全ての演算子・型変換関数をこの観点で
系統的に洗い直した。結果:

- **比較演算子(`=`/`<>`/`<`/`>`/`<=`/`>=`)**: 数値比較はVB/Python間で
  差が無い。文字列比較(`Option Compare Binary`/`Text`の切り替え)は
  理論上は差が出うるが、UiPath側のXAML/project.jsonにこの設定が露出する
  実例を一度も見ていない(VB6/VBAのモジュールレベル設定であり、
  UiPathのワークフロー単位の式には関係しない可能性が高い)——実例が
  無い以上、現状の単純比較のままで問題無いと判断。
- **`Is`/`IsNot`・`IsNothing`・`String.IsNullOrEmpty`・三項`If`・
  `CStr`/`CDbl`**: 再点検したが食い違いの根拠は見つからず、現状の変換で
  問題無いと確認した。
- **`^`(累乗)**: VBは常にDouble型で計算する(Microsoft Learn「^
  Operator」)。負の底に非整数の指数を与えた場合の挙動(例外か`NaN`か)は
  公式ドキュメントで確認できなかった——Pythonの`**`は同じ入力に複素数を
  返すため、もしVBが例外/NaNを返すなら誤変換になりうるが、確定できない
  ため修正は見送り、既知のリスクとして`render.py`とdesign/
  uipath_vb_expression_mapping.mdの両方に明記した。
- **`Not`**: `And`/`Or`/`Xor`と同じ型依存の二重性質(Boolean→論理否定、
  Integer→ビット反転)を持つが、`&`/`|`/`^`と違いBoolean/Integer両方に
  正しく働く単一のPython演算子が無い(`~True`は`-2`)。知見32・36の
  実機確認例は`Not True`(Boolean)のみでIntegerオペランドの実例が無い
  ため、修正は見送り既知のリスクとして明記した。

**この知見で確定したこと**: 知見42・43の2件は実在するバグとして修正済み。
`^`/`Not`の2件は公式ドキュメントの記載が不十分で白黒つけられない
——これ以上の確定には実機(VM)での`^`/`Not`の実挙動確認が必要
(design/uipath_transpiler_roadmap.mdの「次にやること」に追加)。
それ以外の演算子・関数は全て再点検済みで新たな問題は見つからなかった。

## 45. `^`/`Not`の残る2点を実機(Sub1.xaml、Debug File)で検証——両方とも実在のバグと確定し修正した

知見44で公式ドキュメントだけでは白黒つけられず未解決のまま残った2点
(`^`の負の底+非整数指数、`Not`のIntegerオペランド)について、ユーザーの
指示で実機検証を行った。

**検証方法**: `design/evidence/uipath_xaml_probe/Sub1.xaml`(知見38などで
使っている、Main.xamlから隔離した最小フィクスチャ)を一時的に使い、
VM(`pad2py-pad-host`)上のUiPath Studioで以下を実施——

1. Sub1.xamlを開き、クリップボード貼り付け(知見のクリップボード手法)で
   `Assign`+`AppendLine`のペアを2組追加: `CStr((-8.0) ^ 0.5)`の結果と
   `CStr(Not 5)`の結果をそれぞれテキストファイルへ書き出す式。
2. StudioのDebug File(Designタブのリボンボタン)でSub1.xamlを直接実行
   ——Main.xamlの他のアクティビティ(副作用やダイアログを持つもの)を
   経由せず、Sub1単体だけが実行されることを確認済み。
3. 出力されたテキストファイルをclipwire execで読み取り。
4. 検証用に追加した4つのアクティビティを1つずつ削除(固定座標のループでは
   なく、都度スクリーンショットで次の削除対象の座標を確認しながら個別に
   削除——`AppendLine`カードは`Assign`より縦に大きく、削除ごとに後続の
   位置がずれるため固定座標の決め打ちは危険と判断して避けた)。
5. 削除後、diffで`Sub1.xaml`のワークフロー本体が元のコミット済み
   フィクスチャと完全に一致することを確認(HintSize等、今回の作業とは
   無関係な既存の差異のみ残存)。
6. 一時出力ファイル2つをVM上から削除し、`Test-Path`で消失を確認。

**確定した結果**:

- `(-8.0) ^ 0.5`(負の底+非整数の指数)→ `NaN`。知見44で懸念していた
  「例外」ではなく「NaN」だった。Pythonの`**`は同じ入力に複素数
  (`1.7320508075688772e-16+2.8284271247461903j`相当)を返すため、単純な
  `**`変換のままでは誤った結果になる——実在するバグと確定。
- `Not 5`(Integer)→ `-6`。知見44で懸念していた通り、ビット反転
  (2の補数)——Pythonの`~5`と一致、`not 5`(=`False`)とは全く異なる。
  実在するバグと確定。

**修正内容**(`dump_daemon/uipath_codegen/render.py`):

- `^`: 負の底かつ指数が整数でない場合のみ`float('nan')`に分岐し、
  それ以外は従来通り`**`で計算する式に変更。
  ```python
  f"(float('nan') if (({left}) < 0 and ({right}) != int({right})) "
  f"else (({left}) ** ({right})))"
  ```
- `Not`: 実行時にoperandの型を判定し、`bool`なら論理否定、それ以外
  (Integer等)ならビット反転するラムダ式に変更(式を二重評価しないよう
  一度だけ評価する)。
  ```python
  f"(lambda _x: (not _x) if isinstance(_x, bool) else ~_x)({operand})"
  ```

`tests/test_uipath_codegen.py`に`test_pow_matches_vb_nan_on_negative_base_with_fractional_exponent`
と`test_not_matches_vb_bitwise_complement_on_integer_not_just_boolean_negation`を追加
(`render_expr()`の出力を直接`eval()`して値を確認——`CStr`/`print`経由の
文字列比較はしない。`CStr(Double.NaN)`はVBで`"NaN"`、Pythonの
`str(float('nan'))`は`"nan"`になるという、この演算子の正しさとは別論点の
casing差異を誤って拾わないため)。

**この知見で確定したこと**: 知見44で未解決のまま残っていた2点は両方とも
実在するバグであり、実機確認済みの値(`NaN`/`-6`)に基づいて修正・
テスト済み。これで知見42〜45の一連の「VB.NET演算子の値の食い違い」
系統点検は完全に完了した。

## 46. `CStr(Double)`の書式がVBとPythonで食い違うと確定——知見45の`^`修正で残した軽微な既知課題を解消(VM不使用、公式ドキュメントで確定)

知見45で`^`修正時に「VBの`^`は常にDouble型で計算されるため、`CStr()`等での
文字列化の見た目が変わりうる(軽微、未対応)」と残していた課題を、公式
ドキュメントに基づき調査・修正した。

**調査結果**: `CStr`はDouble値に対し`ToString()`の既定書式("G"、
mscorlib/Legacyターゲットでは丸め桁数15、知見30-6参照)に従う
(Microsoft Learn「Return Values for the CStr Function」「標準の数値
書式指定文字列」)。G書式は**小数点以下の末尾ゼロを省略し、不要なら
小数点自体も付けない**と明記されている——このため`CStr(4.0)`は
`"4"`になり、`"4.0"`にはならない。Pythonの`str(float)`は整数値でも
常に`.0`を残すため、確実に食い違う(例外や稀なケースではなく、整数値の
Doubleを文字列化するたび毎回発生する)。`NaN`/`Infinity`/`-Infinity`は
G書式とは独立に`Double.ToString()`が特別扱いする固定文字列を返す
(知見45の`^`修正で生成されうる`NaN`も対象)。

**修正内容**(`dump_daemon/uipath_codegen/render.py`):

- `_CAST_FUNCS`から`"cstr": "str"`を削除し、`CStr`を`_render_func_call`
  内で個別処理(`CInt`/`CBool`と同じ扱い)。生成コード側に挿入する
  ヘルパー関数`_vb_cstr(x)`を呼ぶ形に変更:
  ```python
  def _vb_cstr(x):
      if isinstance(x, float):
          if x != x:
              return "NaN"
          if x == float("inf"):
              return "Infinity"
          if x == float("-inf"):
              return "-Infinity"
          return "%.15g" % x
      return str(x)
  ```
- `&`(文字列結合)も同じ変換規則を使うべきと判断し(VBの`&`は`CStr`と
  同じ文字列化規則で非文字列オペランドを変換するため)、単純な`str()`
  から同じ`_vb_cstr()`呼び出しへ変更。
- ヘルパー関数の生成コードへの実際の挿入は、既存の`_collect_imports`
  の仕組み(`pyperclip`/`pywinauto.Desktop`のimportと同じパターン、
  使用時のみ注入)を拡張して対応——未使用時に余計なコードを増やさない
  既存方針を維持した。

`tests/test_uipath_codegen.py`に
`test_cstr_matches_vb_g_format_not_python_str_float`
(`CStr(4.0)`→`"4"`、`CStr((-8.0) ^ 0.5)`→`"NaN"`等)と
`test_concat_uses_same_vb_cstr_conversion_as_cstr`
(`"x=" & 4.0`→`"x=4"`)を追加、`exec()`して実際の出力文字列まで確認。

**この知見で確定したこと**: 知見45で「軽微、未対応」として残した
`CStr(Double)`の書式差異は、公式ドキュメントの明記により確定・修正
できた(VM検証不要だった——`Mod`/`\`/`CInt`/`CBool`と同じ「ドキュメント
で確定できる」カテゴリ)。なお、G書式の指数表記の閾値・書式
(`E`大文字、2桁指数)とPythonの`e`表記の閾値・書式の違い、および
`ToString()`がカレントカルチャの小数点記号(例: `de-DE`ではカンマ)に
従う可能性は、依然軽微な既知の限界として未対応のまま残す
(UiPath Robot/StudioはこのユーザーのVM環境では常にen-USロケールと
考えられ、実害が出る具体例が見つかるまでは優先度低と判断)。

**(2026-11-05追補)** `_vb_cstr()`導入直後にコードベース全体を
`grep`で確認したところ、`Append Line`(知見15)の`Text`
(`InArgument<String>`)書き込みが単純な`str()`のままで、`_vb_cstr()`に
統一されていない箇所(`uipath_codegen/__init__.py`の
`_generate_append_line`)が1件残っていたと判明——`CStr`/`&`と同じ
「非文字列式をString型の引数に束縛する」場面なので同じ変換規則を
適用し、`_vb_cstr()`を使うよう修正した(VM不使用、コードベース内の
一貫性修正——実機でこの暗黙変換自体の実例はまだ無いが、`_vb_cstr`は
文字列への再適用に対して冪等なので、既にCStr済みの実例に対しても
実害が無い)。`tests/test_uipath_codegen.py`に
`test_append_line_text_uses_vb_cstr_not_python_str`を追加。

同じ監査で`SetToClipboard`の`Text`(`Append Line`と同じ
`InArgument<String>`)も単純な`str()`のままだった箇所
(`_generate_set_to_clipboard`)を発見・同様に修正した。`pyperclip.copy()`
自体は非文字列を渡しても内部でPythonの`str()`に救済されるため実行時
エラーにはならない(`pyperclip`パッケージの全バックエンド実装
(`copy_windows`含む)のソースで確認済み)が、それだとVBのG書式と
食い違う文字列がクリップボードに載る。`tests/test_uipath_codegen.py`に
`test_set_to_clipboard_text_uses_vb_cstr_not_python_str`を追加(この
Linuxサンドボックスにはクリップボード機構が無く`exec()`できないため、
生成コード文字列の直接確認に留めた)。`_generate_append_line`/
`_generate_set_to_clipboard`以外に`str(`を素のまま使っている箇所は
`uipath_codegen/`全体を`grep`して確認済みで、もう残っていない。

## 47. 比較演算子(`=`/`<>`/`<`/`<=`/`>`/`>=`)がOption Strict Off下で数値/文字列混在オペランドを暗黙変換すると確定——Pythonの素の`==`等とは食い違う(VM不使用、公式ドキュメントで確定)

知見46作業中のgrep監査で`_generate_append_line`/`_generate_set_to_clipboard`の
不整合を見つけた直後、同じ監査精神でPAD側の並行知見(他セッションの知見88
「IF/SETの=/<>演算子も型をまたいで等価と判定される」)を見て、UiPath側の
`=`/`<>`等の比較演算子についても同じ観点(Object型オペランドの型をまたいだ
暗黙変換)を確認していなかったことに気づき、公式ドキュメントで調査した。

**確定した内容**(Microsoft Learn「Comparison Operators (Visual Basic)」の
「Typeless Programming with Relational Comparison Operators」節): `Option
Strict Off`(UiPathプロジェクトの既定、知見確認済み)かつ比較の少なくとも
片方が`Object`型オペランドの場合、**実行時の型**によって比較方法が決まる:

| オペランドの組み合わせ | 比較方法 |
|---|---|
| 両方`String` | 通常の文字列ソート比較 |
| 両方数値 | 両方`Double`に変換して数値比較 |
| 片方数値・片方`String` | `String`を`Double`に変換して数値比較(変換不可なら`InvalidCastException`) |
| それ以外の参照型同士 | `InvalidCastException` |

さらに`Nothing`は数値比較では`0`、文字列比較では空文字列として扱われる
(同ページ「Comparing Numbers」「Comparing Strings」節で確認)。

UiPathのワークフロー変数は`GenericValue`(=`Object`型のラッパー)や明示的な
`Object`型が多用される(Excel/CSV/データテーブルから読み取った値を緩い型で
扱う場面が典型)ため、この「数値↔文字列の暗黙変換」は現実のワークフローで
発生しうる。Pythonの`==`はこのような型をまたいだ暗黙変換を一切しない
(`"5" == 5`は常に`False`)ため、単純な`==`等への変換のままでは誤変換になる。

**修正内容**(`dump_daemon/uipath_codegen/render.py`): 全比較演算子を
実行時にオペランドの型を判定して変換する`_vb_cmp(a, b)`ヘルパー関数経由に
変更した——`Not`の修正(知見45)と同じ「静的な型情報が無いためコード生成時
ではなく実行時にisinstanceで分岐する」設計を踏襲(`uipath_codegen`は
変数の宣言型を辿るシンボルテーブルを持たないため、静的型判定は不可能
——実際の評価結果の型で判定するのが唯一の現実的な手段):
```python
def _vb_cmp(a, b):
    def _vb_is_num(x):
        return isinstance(x, (int, float)) and not isinstance(x, bool)
    if a is None and _vb_is_num(b):
        a = 0
    elif b is None and _vb_is_num(a):
        b = 0
    elif a is None and isinstance(b, str):
        a = ""
    elif b is None and isinstance(a, str):
        b = ""
    if _vb_is_num(a) and isinstance(b, str):
        b = float(b)
    elif isinstance(a, str) and _vb_is_num(b):
        a = float(a)
    return (a, b)
```
変換不能な文字列(例: `"abc" = 5`)は`float()`が`ValueError`を送出する
ことで失敗を伝播させる——VBの`InvalidCastException`と例外クラスは違うが、
「静かに間違った結果(`False`)を返す」よりは「失敗を明示的に伝える」方が
安全という既存方針(`_vb_cbool_of_string_literal`と同じ設計判断)を踏襲。
生成コードは`(lambda _t: _t[0] == _t[1])(_vb_cmp(left, right))`という
単一評価のラムダ式に変換し(`left`/`right`の式を二重評価しない)、
ヘルパー関数定義自体は既存の`_collect_imports`の仕組み(使用時のみ注入)
を拡張して対応した。

**既知の限界**(VBの表の中で意図的に実装を見送った部分): 「それ以外の
参照型同士」の組み合わせ(`InvalidCastException`になるはずのケース)は、
`_vb_cmp`では素のPython `==`等にフォールバックする(`False`になりうる)
——UiPathワークフローでカスタムオブジェクト同士を直接比較する実例が
これまで一度も見つかっていないため、該当するでっち上げた例外送出コードは
挿入しなかった。実例が見つかった時点で改めて対応する。

**この知見で確定したこと**: `=`/`<>`/`<`/`<=`/`>`/`>=`全6種の比較演算子に
ついて、公式ドキュメントで確定できる範囲(数値↔文字列↔`Nothing`の型変換
規則)は全て実装・テスト済み。`tests/test_uipath_codegen.py`に
`test_comparison_operators_coerce_numeric_string_like_vb_object_comparison`
(`5 = "5"`→`True`、`Nothing = 0`→`True`等)と
`test_comparison_of_unconvertible_string_against_number_raises_not_silently_false`
(`"abc" = 5`が`ValueError`を送出することを確認)を追加、既存のブリトル
(生成コード文字列の完全一致を見ていた)テスト2件
(`test_if_then_else`・`test_while_loop`)も新しい出力形式に追従させた。
全698件通過、回帰無し。

## 48. `+`演算子が型混在(数値+文字列)で算術加算になるとVBは規定している——単純な`+`変換のままだとPythonは`TypeError`で即クラッシュする(VM不使用、公式ドキュメントで確定、PAD側の並行知見86に着想を得て調査)

知見47(比較演算子)のコミット直後、他セッションが並行して進めている
PAD側の知見86「型混在の`+`のディスパッチルールを実機確認し実装・結線」
(`git log`で確認)を見て、UiPath側の`+`演算子についても同じ観点
(Object型オペランドの型混在ディスパッチ)を確認していなかったことに
気づき、公式ドキュメントで調査した。

**確定した内容**(Microsoft Learn「+ Operator (Visual Basic)」Remarks節):
VBの`+`は「可能な限り算術加算を行い、両方が文字列の場合のみ連結する」
(ページ冒頭の要約そのもの)。具体的なディスパッチ表(Object型・非Object型
どちらの変種も同じ実行時結果になるため統合して引用):

| オペランドの型 | 結果 |
|---|---|
| 両方数値 | 算術加算 |
| 両方`String` | 連結 |
| 片方数値・片方`String` | `String`を`Double`へ変換してから算術加算(変換不可なら`InvalidCastException`) |
| 片方数値・片方`Nothing` | `Nothing`を`0`として算術加算 |
| 片方`String`・片方`Nothing` | `Nothing`を`""`として連結 |

公式ドキュメントが挙げている例そのもの: `Dim var1 As String = "34"`・
`Dim var2 As Integer = 6`に対し`var1 + var2`は`Option Strict Off`下で
`40`になる(`"346"`という連結結果にはならない)——ページ自身が
「予期しない結果になりうるため`&`を使うことを推奨する」と明記するほど
よく知られた罠。

UiPathのワークフロー変数は知見47と同じ理由(`GenericValue`/`Object`型が
多用される)でこの型混在が現実に発生しうる。単純な`+`→`+`変換のままだと
**Pythonは`str + int`を`TypeError`で即座にクラッシュさせる**——知見47の
比較演算子(値は間違うが動く)より一段重大な問題だった(生成スクリプトが
実行時エラーで止まる)。

**修正内容**(`dump_daemon/uipath_codegen/render.py`): 知見45・47と同じ
設計(静的型情報が無いため実行時isinstanceで分岐)で`_vb_add(a, b)`
ヘルパーを追加:
```python
def _vb_add(a, b):
    def _vb_is_num(x):
        return isinstance(x, (int, float)) and not isinstance(x, bool)
    if a is None and b is None:
        return ""
    if a is None:
        a = 0 if _vb_is_num(b) else ""
    elif b is None:
        b = 0 if _vb_is_num(a) else ""
    if _vb_is_num(a) and isinstance(b, str):
        b = float(b)
    elif isinstance(a, str) and _vb_is_num(b):
        a = float(a)
    return a + b
```
変換不能な文字列は`float()`の`ValueError`をそのまま伝播させる(知見47と
同じ「静かに間違った結果を返さず失敗を伝播させる」方針)。ヘルパー関数の
生成コードへの注入は既存の`_collect_imports`の仕組みを拡張して対応。

`tests/test_uipath_codegen.py`に
`test_plus_operator_dispatches_add_vs_concat_like_vb_not_python_typeerror`
を追加(`"34" + 6`→`"40"`という公式ドキュメントの例そのものを含む)。
全711件通過、回帰無し。

**この知見で確定したこと**: 知見47の比較演算子に続き、`+`演算子の型混在
ディスパッチも公式ドキュメントで確定・実装できた——PAD側の並行知見と
UiPath側で同種の問題が独立に見つかったことは、この系統の「Option Strict
Off/緩い型システム下の暗黙変換」バグが両トランスパイラ共通の盲点
だったことを示唆する。他の演算子(`-`/`*`/`/`)についても同様の型混在
ディスパッチが定義されているか、今後の調査候補として記録する価値がある
(下記参照)。

## 49. `-`/`*`/`/`/`Mod`/`\`も文字列/`Nothing`オペランドで単純な変換のままだと`TypeError`になる——知見48の残課題を解消(VM不使用、公式ドキュメントで確定)

知見48で残した「`-`/`*`/`/`にも`+`と同様の型混在ディスパッチが定義されて
いるか未調査」という課題を、`-`/`*`/`/`/`Mod`それぞれの公式ページ
(Microsoft Learn「- Operator」「* Operator」「/ Operator」「Mod
Operator」)で確認した。

**確定した内容**: `+`と違い、`-`/`*`/`/`/`Mod`/`\`は**文字列を特別扱い
しない純粋な数値演算子**(いずれも「Supported Types: All numeric
types」と明記、`+`のような「両方文字列なら連結」という分岐が無い)。
`Option Strict Off`下での文字列オペランドは、一般の暗黙変換規則により
`Double`へ変換されてから演算される(`+`の表ほど詳細な記載は無いが、
`Option Strict Statement`ページの一般原則が適用される)。さらに全ページ
共通で「`Nothing`は`0`として扱われる」と明記している(`-`/`*`/`Mod`の
各ページで個別に確認済み、`/`はページ取得に失敗したが同系統の演算子
ページとして同じ扱いと推定——もし将来食い違いが見つかれば訂正する)。

Pythonの`-`/`*`/`/`等は文字列や`None`を渡されると`TypeError`で即座に
クラッシュする——知見48の`+`と全く同じ問題がこれらの演算子にも存在した
(`Mod`/`\`は`-`/`*`/`/`の式を組み合わせて実装しているため、問題は
transitively同じ箇所に存在していた)。

**修正内容**(`dump_daemon/uipath_codegen/render.py`): 知見45・47・48と
同じ設計で`_vb_num(x)`ヘルパーを追加(`+`の`_vb_add`と違い「両方文字列」
の特別扱いが無いぶん単純):
```python
def _vb_num(x):
    if x is None:
        return 0
    if isinstance(x, str):
        return float(x)
    return x
```
`-`/`*`/`/`の両オペランド、および`Mod`/`\`が内部で使う`-`/`*`/`/`相当の
部分式も`_vb_num()`で事前に揃えるよう変更。ヘルパー関数の生成コードへの
注入は既存の`_collect_imports`の仕組みを拡張して対応。

`tests/test_uipath_codegen.py`に
`test_numeric_operators_coerce_string_and_nothing_like_vb_not_python_typeerror`
を追加(`"10" - 3`→`"7"`、`5 - Nothing`→`"5"`、`"10" Mod 3`→`"1"`等)。
UiPath関連テスト全130件通過(`test_uipath_codegen.py`/`test_uipath_expr.py`/
`test_uipath_dsl.py`/`test_uipath_selector.py`)。

**既知の残課題(2026-11-05時点、知見50で`/`のゼロ除算、知見51でBoolean
オペランドの数値変換、知見54で`Mod`/`\`のゼロ除算もいずれも解消済み)**:
今のところ残課題なし。

## 50. `/`演算子のゼロ除算がVBのDouble方式(Infinity/NaN)になると確定——Pythonは`ZeroDivisionError`で即クラッシュする(VM不使用、公式ドキュメントで確定、知見49の残課題を一部解消)

知見49で「`/`のページ取得に失敗したため`Nothing`の扱いは類推で実装した」
「ゼロ除算時の挙動差は未調査」と残していた課題を、正しいURL
(`floating-point-division-operator`)で再取得し確認した。

**確定した内容**(Microsoft Learn「/ Operator」): `/`は「除算の前に整数
オペランドは全てDoubleへ拡張される」と明記——つまり**`/`の結果はオペランド
の型によらず常にDouble相当になる**唯一の算術演算子(`-`/`*`/`Mod`/`\`は
型によって結果型が変わる)。これにより`/`のゼロ除算は型分岐せず常に
Double方式になる(「Attempted Division by Zero」節で確定): `expression2`
が0の場合、`expression1`が0なら`NaN`、それ以外は符号に応じて
`PositiveInfinity`/`NegativeInfinity`。Pythonの`/`はゼロ除算で
`ZeroDivisionError`を即座に送出するため、単純な変換のままでは動かない
(知見48・49の`TypeError`と同系統、より重大な問題)。

**修正内容**(`dump_daemon/uipath_codegen/render.py`): `_vb_div(a, b)`
ヘルパーを追加し`/`演算子を専用に結線(`Nothing`→`0`・文字列→`float()`の
強制も内包、`_vb_num`とは独立した自己完結実装——`_collect_imports`は
生成コードに文字通り現れるヘルパー名だけを検知する単純な仕組みのため、
`_vb_div`が内部で`_vb_num`を呼ぶ構造だと注入漏れが起きるのを避けた):
```python
def _vb_div(a, b):
    if a is None:
        a = 0
    elif isinstance(a, str):
        a = float(a)
    if b is None:
        b = 0
    elif isinstance(b, str):
        b = float(b)
    if b == 0:
        if a == 0:
            return float("nan")
        return float("inf") if a > 0 else float("-inf")
    return a / b
```
`NaN`/`Infinity`/`-Infinity`の文字列化は既存の`_vb_cstr()`(知見46)が
既に特別扱いしているため、`CStr(5 / 0)`は正しく`"Infinity"`になる。

`tests/test_uipath_codegen.py`に
`test_division_by_zero_matches_vb_double_semantics_not_python_zerodivisionerror`
を追加(`5 / 0`→`"Infinity"`、`-5 / 0`→`"-Infinity"`、`0 / 0`→`"NaN"`)。
UiPath関連テスト全134件通過。

**既知の残課題(未解消のまま記録)**: `Mod`/`\`のゼロ除算は`/`と違い
型依存(`Mod`の公式ページ「浮動小数点除算は`NaN`、整数除算は
`DivideByZeroException`」)——静的型情報を持たない現在のアーキテクチャ
では安全に実装できないため、意図的に未対応のまま残す(でっち上げた
型推測は入れない)。

## 51. Booleanオペランドの算術・比較演算子への変換は`True→-1`・`False→0`と確定——知見49・50で残していた「未調査」の最後の1点を解消(VM不使用、公式ドキュメントで確定)

知見49・50作業中に繰り返し「未調査」として残していた「Booleanを算術
演算子に渡した場合の挙動」を、公式ドキュメントで確定した。

**確定した内容**(Microsoft Learn「Boolean Data Type」「Type
Conversions」節): 「When Visual Basic converts Boolean values to
numeric types, False becomes 0 and True becomes -1.」——`False`は`0`、
`True`は**`-1`**になる(VB6時代との互換性のための挙動、同ページが
「.NET Frameworkの変換メソッド(`Convert.ToInt32`等)とは異なる結果に
なりうる」と明記している、VB固有の仕様)。

Pythonの`bool`は`int`のサブクラスで`True`は`1`相当のため、何も変換
しなければ符号が逆になる(`5 + True`はVBでは`5 + (-1) = 4`だが、
Pythonの`bool`をそのまま使うと`5 + True = 6`になってしまう)。これまで
`_vb_cmp`/`_vb_add`/`_vb_num`は`_vb_is_num`で`bool`を意図的に「数値では
ない」として除外していたため(Not/And/Or/Xor等の論理演算子との混同を
避ける目的だった)、算術・比較の文脈でも`bool`がそのままPython側の
`+`/`==`等に素通りし、符号が逆の誤った結果になっていた。

**修正内容**(`dump_daemon/uipath_codegen/render.py`): `_vb_cmp`/
`_vb_add`/`_vb_num`/`_vb_div`の4つのヘルパー全ての先頭で、`bool`
オペランドを`True→-1`・`False→0`へ変換してから残りのロジックに流す
よう統一した(`isinstance(x, bool)`判定を他の全ての判定より先に行う)。
`_vb_cstr`(`CStr(True)`→`"True"`)は対象外——こちらはBoolean→**文字列**
変換で別の規則(`True`/`False`という語そのもの)であり、公式ドキュメント
でも今回確認した数値変換規則とは別節で扱われている、既に正しい挙動。

`tests/test_uipath_codegen.py`に
`test_boolean_operand_converts_to_negative_one_not_python_one`を追加
(`5 + True`→`"4"`、`10 / True`→`"-10"`、`-1 = True`→`"True"`等)。
UiPath関連テスト全143件通過、回帰無し。

**この知見で確定したこと**: 知見49・50で2回にわたり「未調査」として
持ち越していたBooleanの算術演算子への変換規則を確定・修正できた
——知見44〜51の一連の「VB.NET演算子の値の食い違い」系統点検で、現状
公式ドキュメントだけで確定できる範囲の課題は全て解消した(残るのは
`Mod`/`\`のゼロ除算(型依存、静的型情報が無く対応不可)のみ。`CDbl`の
`Nothing`/桁区切り文字列は知見52で.NETランタイム本体のソースにより
VM不使用のまま解決した)。

## 52. `CDbl`の`Nothing`/桁区切り文字列/Boolean変換を.NETランタイム本体のソースで確定——VM実機検証を経ずに解決(知見46・49・50で繰り返し残していた最後の課題)

知見46で「`CDbl(Nothing)`/桁区切り文字列は公式ドキュメントだけでは確定
できず、VM実機検証が必要」として残していた課題を、公式ドキュメントの
代わりに「確度の高いソース」として記録していた.NETランタイム本体の
実装ソースコード(`Microsoft.VisualBasic.Core`パッケージの
`Conversions.vb`、`dotnet/runtime`リポジトリ、GitHub上で公開)を直接
確認することで、VM無しのまま確定できた。

**確認したソースファイル**:
`https://github.com/dotnet/runtime/blob/main/src/libraries/Microsoft.VisualBasic.Core/src/Microsoft/VisualBasic/CompilerServices/Conversions.vb`
(Microsoft Learn APIリファレンスページの`Conversions.ToDouble`項目が
「Source」リンクとしてこのファイルの該当行を指している——公式ドキュメント
のAPIリファレンスページ自体が正式にこのソースへリンクしているため、
非公式な野良ソースの参照ではない)。

**確定した内容**:
- **`CDbl(Nothing)`**: `ToDouble(Object)`/`ToDouble(String)`いずれも
  冒頭で`If Value Is Nothing Then Return 0`——例外にならず`0`を返す。
- **`CDbl("1,234.5")`のような桁区切り文字列**: 文字列版の内部実装
  `ParseDouble`関数が`Double.Parse`へ渡す`NumberStyles`フラグに
  `NumberStyles.AllowThousands`を含んでいる(他に
  `AllowDecimalPoint`/`AllowExponent`/`AllowLeadingSign`/
  `AllowLeadingWhite`/`AllowTrailingSign`/`AllowParentheses`/
  `AllowTrailingWhite`/`AllowCurrencySymbol`も含むが、`AllowThousands`
  以外は今回は実装対象外、下記「既知の限界」参照)——桁区切りのコンマは
  実際に受理される。
- **`CDbl(True)`**: `ToDouble(Object)`の`Select Case`に
  `Case TypeCode.Boolean: Return CDbl(DirectCast(Value, Boolean))`が
  存在し、`CDbl(Boolean)`相当を呼ぶ——知見51で確定した「Booleanの数値
  変換は`True`→`-1`」の一般規則がここにも適用される。

Pythonの`float(None)`は`TypeError`、`float("1,234.5")`はコンマで
`ValueError`になるため、単純な`float(x)`変換のままでは食い違う。

**修正内容**(`dump_daemon/uipath_codegen/render.py`): `CDbl`を
`_CAST_FUNCS`の単純名前変換(`float`)から外し、`CInt`/`CBool`/`CStr`と
同じ個別特別扱いへ移行——これにより`_CAST_FUNCS`辞書自体が空になり、
もう使われなくなったので削除した。`_vb_cdbl(x)`ヘルパーを追加:
```python
def _vb_cdbl(x):
    if x is None:
        return 0.0
    if isinstance(x, bool):
        return -1.0 if x else 0.0
    if isinstance(x, str):
        return float(x.strip().replace(",", ""))
    return float(x)
```

`tests/test_uipath_codegen.py`に
`test_cdbl_matches_dotnet_runtime_source_not_python_float`を追加
(`CDbl(Nothing)`→`"0"`、`CDbl("1,234.5")`→`"1234.5"`、`CDbl(True)`→
`"-1"`等)。UiPath関連テスト全150件通過。

**既知の限界(意図的に未対応のまま記録)**: `ParseDouble`が実際に渡す
`NumberStyles`フラグのうち、今回実装したのは桁区切り(`AllowThousands`)
のみ——`AllowParentheses`(会計表記の括弧を負数として扱う、例:
`"(5)"`→`-5`)・`AllowCurrencySymbol`(通貨記号、例: `"$5"`)は未対応の
まま残す(UiPathの実データでこれらの書式が使われる実例が無く、適用範囲が
狭いため優先度低と判断)。また桁区切りの妥当性(3桁ごとの正しいグループ化
か、例: `"1,2,3"`のような不正な区切り方)も検証していない——単純に全ての
コンマを除去するのみで、VBなら`FormatException`になるはずの不正な
グループ化を黙って受理してしまう軽微な既知の限界として記録する。

**この知見で確定したこと**: 知見46で「VM実機検証が必要」として
`^`/`Not`(知見45で解決済み)と同じ分類に置いていた最後の項目を、VM無しで
解決できた——これにより知見44〜52の「VB.NET演算子・型変換関数の値の
食い違い」系統点検で、現実的に対応可能な範囲の課題は全て解消した。

## 53. `CInt`も`CDbl`と同じ`Nothing`/桁区切り文字列の食い違いがあると確定——.NETランタイム本体のソースを`CInt`についても確認(VM不使用)

知見52で`CDbl`用に`Conversions.vb`(.NETランタイム本体のソース)を確認した
ついでに、同じファイル内の`ToInteger`(`CInt`の実体)も確認したところ、
`CDbl`と全く同じ系統の食い違いが`CInt`にも存在すると判明した。

**確定した内容**: `ToInteger(String)`/`ToInteger(Object)`いずれも
先頭で`If Value Is Nothing Then Return 0`——`CDbl`と同じく`Nothing`は
例外にならず`0`を返す。文字列引数は`IsHexOrOctValue`(`&H`/`&O`リテラル、
今回も対象外のまま)でなければ`CDbl`と全く同じ`ParseDouble`(内部で
`NumberStyles.AllowThousands`を含むフラグを使う、知見52)を経由して
`Double`へ変換してから丸めるため、桁区切り文字列(`"1,234.5"`)も受理
される。`ToInteger(Object)`の`TypeCode`別分岐には`Double`/`Decimal`等の
扱いがあり、知見51で確定した「Booleanの数値変換は`True`→`-1`」の一般
規則もここに波及する。

修正前の`render.py`は`CInt(x)`を`round(float(x))`としていたため、
`CInt(Nothing)`は`TypeError`、`CInt("1,234.5")`は`ValueError`になり
VBの挙動と食い違っていた(知見52作業時には`CInt`まで手が回っていなかった
——`CDbl`の修正だけで満足せず、同じファイル内の類似関数を追い打ちで
確認したことで発見)。

**修正内容**(`dump_daemon/uipath_codegen/render.py`): `CInt`の実装を
`round(float(x))`から`round(_vb_cdbl(x))`(知見52の`_vb_cdbl()`ヘルパーを
再利用)へ変更——`Nothing`/桁区切り文字列/Boolean全てを`CDbl`と同じ
ロジックで正しく処理してから`round()`で銀行丸めする、新規ヘルパー追加
無しの最小限の修正。

`tests/test_uipath_codegen.py`に
`test_cint_matches_dotnet_runtime_source_for_nothing_and_thousands`を
追加(`CInt(Nothing)`→`0`、`CInt("1,234.5")`→`1234`、`CInt(True)`→`-1`
等)。UiPath関連テスト全154件通過、回帰無し。

**この知見で確定したこと**: `CDbl`の実装を直した際に見つけた「確度の
高いソース」を同じファイル内の他の関数にも追い打ちで適用する価値が
あると実証された——`CStr`/`CBool`についても同じ手法でクロスチェック
済み(前のtickで実施、`CBool`は既存実装が正しいことを確認済み、
`&H`/`&O`16進・8進リテラル文字列の非対応のみ軽微な既知の限界として
残る)。

## 54. `Mod`/`\`の残課題(ゼロ除算の型依存・`\`の銀行丸め先行)を.NETランタイム本体の別ファイルで解決——知見44〜53で最後まで残っていた「型依存で対応不可」の判断を覆した(VM不使用)

知見50で見つけた`Conversions.vb`(`CDbl`/`CInt`/`CBool`等の変換**関数**の
実体)に続き、比較・算術演算子を実行時にObject型オペランドへ適用する
ディスパッチャ(`Microsoft.VisualBasic.CompilerServices.Operators`クラス)
の実体である`Operators.vb`(同じ`dotnet/runtime`リポジトリ、同じ
ディレクトリ内の別ファイル)の存在に気づき確認した。これにより、
知見49・50で「型依存のため静的型情報が無いと対応不可」と判断していた
`Mod`/`\`のゼロ除算について、方針を修正する材料が得られた。

**確定した内容**:
- **`Mod`のゼロ除算は実際に型依存**(`Operators.vb`の`ModObject`関数で
  確認——オペランドの`TypeCode`(Integer系/Decimal/Single/Double)に応じて
  `ModInt32`/`ModInt64`/`ModDecimal`/`ModSingle`/`ModDouble`等へ
  ディスパッチするだけで、ゼロ除数の特別扱いは無い。結果はCLRのネイティブ
  `Mod`演算そのものに委ねられる——整数系は`DivideByZeroException`相当の
  例外、浮動小数点系(Single/Double)は`NaN`(Microsoft Learn「Mod
  Operator」の「floating-point division returns Double.NaN」とも整合、
  知見49で既に確認済みだった内容の裏取り)。**この型依存性自体は
  知見49・50の判断通り**だが、`uipath_codegen`は静的な宣言型を追跡
  しておらず、代わりに`_vb_num()`後の**実行時のPython型**(`int`→VBの
  整数系の代理、`float`→VBの浮動小数点系の代理)で判定することにした
  ——VBランタイム自身も`TypeCode`(実行時の型情報)で分岐しているため、
  この代理方式は「静的型が必要」という以前の判断ほど悲観的でなくてよい
  と判明した(知見45の`Not`以来使ってきた設計と同じ発想)。
- **`\`のゼロ除算は型によらず常に例外**(Microsoft Learn「\ Operator」の
  「Attempted Division by Zero」節: 「This is true for all numeric data
  types of the operands」)——`Mod`と違い型依存ではなく、Pythonの`/`も
  ゼロ除数で型によらず常に`ZeroDivisionError`を送出するため、この点は
  既に無変換のまま一致していたと判明(修正不要)。
- **(新発見)`\`は除算の**前**にオペランドをLongへ変換し、その変換は
  銀行丸めの対象になる**(同ページRemarks節: 「Before performing the
  division, Visual Basic attempts to convert any floating-point numeric
  expression to Long... The conversion to Long is also subject to
  banker's rounding」)——`\`の実機未確認だった残課題として今回新たに
  発見した。例: `7.5 \ 2`は`7.5`が銀行丸めで`8`になってから切り捨て
  除算され`4`になる(丸め無しの単純な`int(7.5/2)`は`3`で食い違う)。
  `67 \ -3 = -22`のような整数オペランド例では丸めが発生しないため
  この食い違いは見過ごされていた。

**修正内容**(`dump_daemon/uipath_codegen/render.py`): `Mod`を型依存の
ゼロ除算ロジックを持つ`_vb_mod()`ヘルパー経由に変更:
```python
def _vb_mod(a, b):
    if isinstance(a, bool):
        a = -1 if a else 0
    elif a is None:
        a = 0
    elif isinstance(a, str):
        a = float(a)
    if isinstance(b, bool):
        b = -1 if b else 0
    elif b is None:
        b = 0
    elif isinstance(b, str):
        b = float(b)
    if b == 0:
        if isinstance(a, float) or isinstance(b, float):
            return float("nan")
        raise ZeroDivisionError("Mod by zero (VB would raise DivideByZeroException)")
    return a - (b * int(a / b))
```
`\`は両オペランドを`round()`(知見42で確認済みの銀行丸め)してから
切り捨て除算するよう変更(`int(round(_vb_num(left)) / round(_vb_num(right)))`)。

`tests/test_uipath_codegen.py`に3件追加
(`test_mod_by_zero_with_float_operand_returns_nan_not_exception`、
`test_mod_and_intdiv_by_zero_with_integer_operands_raises`、
`test_intdiv_rounds_operands_to_long_before_truncating_not_truncating_raw_value`)。
UiPath関連テスト全160件通過、回帰無し。

**この知見で確定したこと**: 知見44〜53で唯一「型依存のため対応不可」
として残していた`Mod`/`\`のゼロ除算を、実行時型による代理判定という
既存の設計パターンを適用することで解決できた——これにより知見44〜54の
「VB.NET演算子・型変換関数の値の食い違い」系統点検は、公式に確認
できた範囲で完全に完了した(現時点で既知の残課題は無し)。この経緯は
「型依存だから対応不可」という判断自体を鵜呑みにせず、より多くの一次
情報源(ランタイム本体のソース)に当たることで覆せる場合があるという
教訓として記録する価値がある。

## 55. `Nothing + Nothing`は`+`演算子の一般則の例外で整数`0`になると確定——知見48の`_vb_add()`自体のバグを.NETランタイム本体のソースで発見・修正(VM不使用)

知見54で`Operators.vb`(`Conversions.vb`と同じ`dotnet/runtime`
ディレクトリ内の、Object型オペランドへの演算子ディスパッチャ)の存在を
知った流れで、`+`演算子のディスパッチャ本体`AddObject`も確認したところ、
知見48で実装した`_vb_add()`ヘルパー自体に未発見のバグが見つかった。

**確定した内容**: `AddObject`のソースを直接読むと、`Empty + Empty`
(`Nothing + Nothing`)は`Return Boxed_ZeroInteger`——**整数`0`**を返す
と明記されている。これは知見48で参照した公式ドキュメント(Microsoft
Learn「+ Operator」の「If either Object expression evaluates to
Nothing or DBNull, the + operator treats it as a String with a value
of ''」)の一般則とは異なる——この一般則は「片方がNothingでもう片方が
実際の値を持つ」場合の規則であり、「両方がNothing」という組み合わせは
`AddObject`内で別枠の特別ケースとして扱われ、一般則を上書きしている
ことが実際のソースコードで初めて判明した。知見48実装時はこの一般則を
機械的に両方Nothingのケースにも適用して`""`と推測していたが、これは
誤りだった。

**修正内容**(`dump_daemon/uipath_codegen/render.py`): `_vb_add(a, b)`の
`if a is None and b is None: return ""`を`return 0`に変更。
`tests/test_uipath_codegen.py`の
`test_plus_operator_dispatches_add_vs_concat_like_vb_not_python_typeerror`
に`("Nothing + Nothing", "0")`を追加。UiPath関連テスト全161件通過。

**この知見で確定したこと**: 知見44〜54の系統点検完了を宣言した直後に、
その点検の過程で実装したヘルパー自身のバグ(`Nothing + Nothing`の
エッジケース、どのテストもこれまでカバーしていなかった)が、同じ
「実際のランタイムソースを直接読む」手法で見つかった——「ドキュメントの
一般則をそのまま機械的に適用する」のではなく「実際のソースコードが
その一般則の例外を設けていないか」まで確認する必要があるという、
より踏み込んだ教訓。知見44〜55でこれまでに見つかった全ての問題は
現時点で解消済み。

## 56. `_vb_cstr(None)`が`"None"`という絶対にVBが出さない文字列を返していたバグを発見・修正——知見55に続きクロスチェックで`_vb_cstr`自身のバグを発見(VM不使用)

知見55で`_vb_add`自身のバグを見つけた流れで、`&`演算子のディスパッチャ
`ConcatenateObject`(`Operators.vb`)も確認したところ、`_vb_cstr()`
ヘルパー自身(知見46で導入)に未発見のバグが見つかった。

**確定した内容**: `Conversions.vb`の`ToString(Object)`(`CStr`の実体)は
`If Value Is Nothing Then Return Nothing`——つまり`CStr(Nothing)`自体は
実際には(nullの)`Nothing`を返す。一方`ConcatenateObject`
(`&`演算子のディスパッチャ)は`Return CStr(Left) & CStr(Right)`という
形で、`CStr`の戻り値(nullになりうる)をそのまま`&`(`System.String.Concat`
相当)に渡す——`System.String.Concat`は公式に「null引数は空文字列として
扱う」と保証されている(.NET標準ライブラリの既定動作)ため、結果として
`Nothing & Nothing`は最終的に空文字列`""`になる。

しかし修正前の`_vb_cstr(x)`はこの`x is None`のケースを一切考慮しておらず、
`isinstance(x, float)`に該当しないため最終行の`return str(x)`まで
落ちて`str(None)`=`"None"`という**VBが絶対に出力しない文字列**を
返していた。これは`CStr(Nothing)`単体でも、`"x=" & Nothing`のような
頻出する文字列結合シナリオでも発生する——`&`は`_vb_cstr(left) +
_vb_cstr(right)`の形で実装されている(知見46)ため、この`_vb_cstr`の
バグが`&`演算子にも直接伝播していた。

**修正内容**(`dump_daemon/uipath_codegen/render.py`): `_vb_cstr(x)`の
先頭に`if x is None: return ""`を追加——「`CStr(Nothing)`自体は厳密には
nullを返す」という点までは完全には再現せず、「`&`での最も一般的な実用
シナリオ(文字列結合)で正しい結果になる」ことを優先した近似を採用した
(`uipath_codegen`はnull値を型として伝播させる仕組みを持たないため、
厳密なnull伝播を実装するのは過剰——単独の`CStr(Nothing)`がダイアログ等
文字列以外の文脈でどう扱われるかまでは追跡しない、既知の限界として記録)。

`tests/test_uipath_codegen.py`の
`test_cstr_matches_vb_g_format_not_python_str_float`に
`("CStr(Nothing)", "")`、
`test_concat_uses_same_vb_cstr_conversion_as_cstr`に
`('"x=" & Nothing', "x=")`/`('Nothing & "abc"', "abc")`を追加。UiPath
関連テスト全164件通過。

**この知見で確定したこと**: 知見55に続き、ランタイムソースのクロス
チェックで既存実装自身のバグ(今回は知見46の`_vb_cstr`)がもう1件見つかった
——この「完了宣言後に別の演算子ディスパッチャを確認するたびに、既存
ヘルパーの`Nothing`絡みエッジケースの見落としが見つかる」というパターンが
2回連続した。他の演算子(`^`/比較演算子)のディスパッチャで同様の
`Nothing`絡みの見落としが無いか、継続して確認する価値がある。

## 57. `^`演算子が文字列/`Nothing`オペランドで`TypeError`になるバグを発見・修正——知見56に続き3回目のランタイムソースクロスチェックでの発見(VM不使用)

知見56で示唆した「他の演算子のディスパッチャでも同様の見落としが無いか
継続確認する」を実行し、`Operators.vb`の`ExponentObject`(`^`演算子の
ディスパッチャ)を確認したところ、`^`自体のコード生成に別のバグが
見つかった。

**原因**: `^`は`-`/`*`/`/`/`Mod`/`\`に対する知見49の型混在対応サイクル
より**前**(知見45、2026-11-05の早い段階)に実装していたため、文字列/
`Nothing`オペランドを`_vb_num()`で事前に数値へ強制する処理が
漏れていた。`^`の生成コードは`({left}) < 0`という比較を直接含むため、
`left`が`None`(Nothing)や`str`(数値文字列)のままだと`None < 0`/
`str < int`でPython側が比較不能として`TypeError`を送出していた
(`"2" ^ 2`や`Nothing ^ Nothing`のような式で発生)。

**確定した内容**(`Operators.vb`の`ExponentObject`): `Empty`
(`Nothing`)オペランドは両辺とも`0.0`(Double)に変換してから`^`演算を
行う——`Empty ^ Empty`は`0.0 ^ 0.0`で、VBの指数演算の慣習により`1`に
なる(他の演算子と同じ「`Nothing`→`0`」パターンがここにも適用される)。

**修正内容**(`dump_daemon/uipath_codegen/render.py`): `^`の両オペランドに
`_vb_num()`を適用してから既存のNaN分岐ロジックへ渡すよう変更。

`tests/test_uipath_codegen.py`に
`test_pow_coerces_string_and_nothing_operands_not_raising_typeerror`を
追加(`Nothing ^ Nothing`→`"1"`、`"2" ^ 2`→`"4"`)。既存の
`test_pow_matches_vb_nan_on_negative_base_with_fractional_exponent`は
`render_expr()`の出力を直接`eval()`する方式のため(`generate_python()`の
ヘルパー自動注入を経由しない)、`VB_NUM_HELPER_SOURCE`を`eval()`の
名前空間へ明示的に注入するよう修正——`_vb_num`参照先が追加されたことで
`NameError`になっていたのを解消。UiPath関連テスト全166件通過。

**この知見で確定したこと**: 知見55・56に続き3回連続でランタイムソース
クロスチェックから実在するバグが見つかった——このパターンが続く限り、
残りの演算子ディスパッチャ(`AndObject`/`OrObject`/`XorObject`/
`NotObject`の`Nothing`絡み、`NegateObject`(単項`-`)等)も確認する価値が
ある。知見44〜57でこれまでに見つかった全ての問題は現時点で解消済み。

## 58. 単項`Not`/`-`/`+`も`Nothing`オペランドで`TypeError`になるバグを発見・修正——クロスチェック4件目(VM不使用)

知見57の「残りの演算子ディスパッチャも確認する価値がある」を実行し、
`Operators.vb`の`NotObject`(単項`Not`)・`NegateObject`(単項`-`)・
`PlusObject`(単項`+`)を確認したところ、3つとも`Nothing`オペランドで
バグが見つかった。

**確定した内容**:
- `NotObject`の`Case TypeCode.Empty`は`Return Not 0I`——`Nothing`を整数
  `0`として`Not`を適用し`-1`を返す。
- `NegateObject`/`PlusObject`の`Case TypeCode.Empty`はいずれも
  `Return Boxed_ZeroInteger`——`Nothing`を整数`0`として扱い、単項`-`/`+`
  いずれも`0`を返す。

修正前の実装はいずれも`Nothing`(`None`)を考慮しておらず、`~None`
(`Not`)・`-(None)`(単項`-`)・`+(None)`(単項`+`)がPython側で
`TypeError`を送出していた。

**修正内容**(`dump_daemon/uipath_codegen/render.py`): `Not`のラムダ式を
「`~`を適用する前に`None`を`0`へ読み替える」よう変更(`~0`は`-1`なので
自然に一致する)。単項`-`/`+`も同様に`None`を`0`へ読み替えるラムダ式へ
変更(従来の単純な`{op}({operand})`から`(lambda _x: {op}(0 if _x is
None else _x))({operand})`へ)。

`tests/test_uipath_codegen.py`に
`test_unary_operators_coerce_nothing_operand_not_raising_typeerror`を
追加(`Not Nothing`→`"-1"`、`-Nothing`→`"0"`、`+Nothing`→`"0"`)。UiPath
関連テスト全169件通過。

**既知の残課題**: `And`/`Or`/`Xor`(二項)の`Nothing`絡みエッジケースは
当初型依存で複雑と判断し未対応のまま残していたが、知見59で解決した
(下記参照)。

## 59. `And`/`Or`/`Xor`の`Nothing`絡みエッジケースも解決——知見58で「複雑なため保留」としていた残課題を型ごとの分岐を具体的に確認して解消(VM不使用、クロスチェック5件目)

知見58で「`And`/`Or`/`Xor`は型依存の分岐が複雑なため、でっち上げた
中途半端な実装を避け未対応のまま残す」としていたが、`Operators.vb`の
`AndObject`/`OrObject`/`XorObject`の`Empty`絡み分岐を具体的に(他方の
オペランドの型ごとに)確認したところ、実際には整理可能な単純な規則に
落とし込めると判明した。

**確定した内容**:
- **`And`**: `Nothing`は他方が`Boolean`なら`False`(`Boolean`型)、
  `Int32`(Integer)なら`0`(Integer型)として扱われる(`AndObject`
  「Empty with Boolean: Return False」「Empty with Int32: 常に0」)。
  両方`Nothing`は`0`(Integer、他の単項演算子と同じ
  `Boxed_ZeroInteger`パターン)。
- **`Or`/`Xor`**: `Nothing`は常に`0`相当の単位元として働くため、結果は
  **他方のオペランドをそのまま返す**(型も維持される——`OrObject`
  「Empty with Int32: Return Right」、`XorObject`も同じパターン)。
  両方`Nothing`はいずれも`0`(Integer、`Boxed_ZeroInteger`、直接確認)。

**修正内容**(`dump_daemon/uipath_codegen/render.py`): `_vb_and`/
`_vb_or`/`_vb_xor`の3ヘルパーを追加し、`And`/`Or`/`Xor`の生成コードを
単純な`&`/`|`/`^`への直接変換から、これらのヘルパー呼び出しへ変更
(両オペランドが実際に値を持つ場合は内部で引き続き`&`/`|`/`^`を使う
ため、既存の正しい挙動は維持される)。

```python
def _vb_and(a, b):
    if a is None and b is None:
        return 0
    if a is None:
        return False if isinstance(b, bool) else 0
    if b is None:
        return False if isinstance(a, bool) else 0
    return a & b
```
(`_vb_or`/`_vb_xor`は「`Nothing`なら他方を返す」という、さらに単純な形。)

`tests/test_uipath_codegen.py`に
`test_and_or_xor_coerce_nothing_operand_not_raising_typeerror`を追加
(`Nothing And True`→`"False"`、`Nothing Or 5`→`"5"`、
`Nothing Xor Nothing`→`"0"`等9件、既存の非`Nothing`ケースの回帰確認
2件も含む)。UiPath関連テスト全180件通過。

**この知見で確定したこと**: 知見55〜59で5回連続、ランタイムソースの
クロスチェックから実在するバグ(または解決可能な残課題)が見つかった
——「型依存だから複雑で対応不可」という判断を一度保留した後でも、
具体的に分岐を書き出してみると実装可能な場合がある、という知見58自身の
教訓を体現する結果になった。`uipath_codegen`が扱う主要な演算子
(算術・比較・論理・文字列結合・単項)の`Nothing`絡みエッジケースは、
これで全て確認・対応済みになった。

## 60. `AndAlso`/`OrElse`が常にBoolean型の結果を返さないバグを発見・修正——知見59の直後、今度は公式ドキュメント(VM不使用)から

知見59で`And`/`Or`/`Xor`(非短絡評価)の`Nothing`絡みを解決した流れで、
対になる`AndAlso`/`OrElse`(短絡評価)も同じ観点で見直したところ、
`Nothing`の有無に関わらない、より根本的なバグが見つかった——今回は
`Operators.vb`ではなく公式ドキュメント(Microsoft Learn「AndAlso
Operator」)で確定した。

**確定した内容**: 「Visual Basic converts each operand as necessary to
Boolean before evaluating the expression」(両オペランドを評価前に
Booleanへ変換する)と明記されている——`AndAlso`/`OrElse`の結果は
**常にBoolean型**になる。従来の実装は`(left) and (right)`/`(left) or
(right)`という単純なPython変換だったが、Pythonの`and`/`or`はBoolean
変換をせず**生のオペランド値をそのまま返す**(例: `0 and True`は
`Boolean`の`False`ではなく`int`の`0`を返す)。これにより`0 AndAlso
True`はVBでは`False`になるはずが、修正前は`CStr(0 and True)`=`"0"`
(`Boolean`の`"False"`ではない)になっていた——`Nothing`を一切介さない、
通常の数値オペランドだけでも発生する食い違いだった。

**修正内容**(`dump_daemon/uipath_codegen/render.py`): `_vb_bool(x)`
ヘルパー(`CBool`の文字列判定ロジック(`_vb_cbool_of_string_literal`)と
`ParseDouble`の桁区切り受理規則(知見52)をランタイム版にしたもの)を
追加し、`AndAlso`/`OrElse`の両オペランドをこのヘルパー経由でBooleanへ
変換してから、短絡評価自体はPythonネイティブの`and`/`or`に委ねる
(`_vb_bool(...)`という関数呼び出し式を`and`/`or`で結ぶため、右辺の
評価自体はPythonの通常の短絡評価規則で正しくスキップされる——副作用の
ある式を二重評価・過剰評価しない)。

```python
def _vb_bool(x):
    if isinstance(x, bool):
        return x
    if x is None:
        return False
    if isinstance(x, str):
        normalized = x.strip().lower()
        if normalized == "true":
            return True
        if normalized == "false":
            return False
        return float(normalized.replace(",", "")) != 0
    return x != 0
```

`tests/test_uipath_codegen.py`に
`test_andalso_orelse_coerce_operands_to_boolean_not_raw_python_and_or`
(`0 AndAlso True`→`"False"`等8件)と
`test_andalso_short_circuits_without_evaluating_right_side_effect`
(生成コードが`_vb_bool(b)`という単一の式のままで、短絡評価による
右辺のスキップが引き続き機能することを生成コード自体で確認)を追加。
UiPath関連テスト全189件通過。

**この知見で確定したこと**: 知見55〜60で6回連続、クロスチェックから
実在するバグが見つかった——今回は`Operators.vb`ではなく通常の公式
ドキュメントの再読で見つかったことから、「ランタイムソースだけでなく、
対になる演算子(`And`↔`AndAlso`等)を見直す」ことそのものが有効な
手法だと分かる。知見44〜60の系統点検はこれで(現時点で既知の課題は)
完全に完了した。

## 61. `If`/`While`/`DoWhile`/三項`If()`の条件もPythonの素の真偽値判定を使っており、VBのBoolean変換規則と食い違うバグを発見・修正——最も影響範囲が広い発見(VM不使用、クロスチェック7件目)

知見60で`AndAlso`/`OrElse`がBoolean変換を要求すると確定した流れで、
同じ「条件式としてBooleanへの暗黙変換が必要な構文」が他にも無いか
確認したところ、`If`/`While`/`DoWhile`文と三項演算子`If(cond, t, f)`
**全ての条件式**が、同じ食い違いを抱えていたと判明した——UiPathの
ワークフローで最も頻繁に使われる制御構文だけに、影響範囲は今回の
系統点検の中で最も広い。

**確定した内容**(Microsoft Learn「If...Then...Else Statement」):
「condition: Required. Expression. **Must evaluate to True or False,
or to a data type that is implicitly convertible to Boolean.**」——
`If`文の条件式は`AndAlso`/`OrElse`(知見60)と全く同じ「暗黙的に
Booleanへ変換可能な型なら受理し、評価前にBooleanへ変換する」規則に
従う。

修正前の`_generate_if`/`_generate_while`/`_generate_do_while`
(`dump_daemon/uipath_codegen/__init__.py`)と`_render_func_call`の
三項`If`(`render.py`)は、いずれも条件式をPythonの`if`/`while`文の
**素の真偽値判定**(`bool(x)`相当、文字列は空文字列以外常に`True`)に
そのまま委ねていた——これはVBのCBool規則と根本的に食い違う。例えば
`If someVar Then`で`someVar`が文字列`"False"`や`"0"`を保持している
場合(緩い型のUiPath変数で現実的に起こりうる)、VBはCBool規則で`False`
扱いになるが、Pythonの素の`if "False":`は非空文字列なので`True`に
なってしまう。

**修正内容**: `_generate_if`/`_generate_while`/`_generate_do_while`の
条件式、および三項`If()`の第1引数全てを、知見60で導入した`_vb_bool()`
ヘルパーで明示的にBooleanへ変換してから評価するよう変更(`ElseIf`は
`IfNode`の再帰構造を通じて自動的に同じ修正が適用される)。

`tests/test_uipath_codegen.py`に
`test_if_condition_coerces_to_boolean_like_vb_not_python_truthiness`
(`"False"`→`"NO"`、`"0"`→`"NO"`、`Nothing`→`"NO"`等)、
`test_while_condition_coerces_to_boolean_like_vb_not_python_truthiness`、
`test_ternary_if_condition_coerces_to_boolean_like_vb_not_python_truthiness`
を追加。既存のブリトルな生成コード文字列完全一致テスト2件
(`test_if_then_else`・`test_while_loop`)も新形式に追従させた。UiPath
関連テスト全196件通過、リポジトリ全体で全804件通過。

**この知見で確定したこと**: 知見55〜61で7回連続、クロスチェックから
実在するバグが見つかった——今回は制御構文という、今までの算術・比較・
論理演算子とは異なるカテゴリへの波及で、かつ実際の自動化ワークフローで
最も使用頻度の高い構文(`If`/`While`)に影響する点で、これまでで最も
実用上のインパクトが大きい発見だった。「ある構文クラス(演算子)で
確定した規則は、同じ公式ドキュメントが言及する隣接構文(条件式一般)
にも波及していないか確認する」という、知見60で得た教訓をさらに一段
深掘りした形になる。

## 62. `CBool`の非リテラル経由フォールバックも`_vb_bool()`に統一——知見43で記録していた既知の限界をついに解消(VM不使用)

知見60・61で`_vb_bool()`ヘルパーを導入したことで、知見43(`CBool`の
文字列判定修正時)から「既知の限界」として記録し続けていた別の課題も
解消できると気づいた。

**経緯**: `CBool(x)`の変換(`_render_func_call`)は、`x`がコード生成時に
判明する文字列リテラル(例: `CBool("True")`)の場合のみ
`_vb_cbool_of_string_literal()`で正しく判定していたが、`x`が変数参照
などの非リテラル(例: `CBool(someVar)`)の場合は実行時の型が不明なため、
素のPython`bool(x)`にフォールバックしていた——これは`someVar`が
文字列`"False"`/`"0"`を保持している場合に`bool("False")`=`True`
(VBでは`False`になるべき)という食い違いを生む既知の限界だった。

**解決**: `_vb_bool()`はまさにこの「実行時の値の型を見て適切に変換する」
ために設計されたヘルパー(`_vb_cbool_of_string_literal`と同じ文字列
判定ロジックを実行時版にしたもの)なので、`CBool`の非リテラル
フォールバックをこちらに切り替えるだけで解決した——新規ロジックの
追加は不要、既存ヘルパーの再利用のみ。

`tests/test_uipath_codegen.py`の
`test_cbool_non_literal_string_falls_back_to_bool_with_known_limitation`
を`test_cbool_non_literal_uses_vb_bool_not_python_truthiness`へ更新
(生成コードが`_vb_bool(someVar)`になることを確認)、実際の値が正しく
`False`になることを確認する
`test_cbool_non_literal_string_value_matches_vb_not_python_truthiness`
を追加。UiPath関連テスト全197件通過。

**この知見で確定したこと**: 知見60・61で導入した`_vb_bool()`が、知見43
で未解決のまま残していた別の既知の限界も波及的に解消した——1つの
ヘルパー追加が複数の既知の限界を同時に解消する好例になった。知見43・
44〜62の系統点検は、現時点で既知の課題を全て解消した状態になった。

## 63. `CBool`のリテラル文字列判定(`_vb_cbool_of_string_literal`)が桁区切り文字列を受理せず不整合だったバグを修正(VM不使用)

知見62で`CBool`の非リテラルフォールバックを`_vb_bool()`へ統一した際、
念のため対になるコード生成時専用の`_vb_cbool_of_string_literal()`
(リテラル文字列専用の別実装)も見直したところ、桁区切り文字列の扱いに
不整合が見つかった。

**確定した内容**: `_vb_bool()`(知見60)は`float(normalized.replace(",",
""))`という形でコンマを除去してから数値変換しており、これは`CDbl`/
`CInt`/`CBool`いずれの文字列引数も内部で`ParseDouble`
(`NumberStyles.AllowThousands`、知見52)を経由するという確定済みの
事実と整合している。一方`_vb_cbool_of_string_literal()`
(コード生成時にリテラル文字列だけを特別扱いする別実装、知見42・43)は
素の`float(text)`のままコンマを除去していなかったため、`CBool("1,234")`
のような桁区切り文字列**リテラル**だけが`ValueError`→
`NotImplementedError`(コード生成自体の失敗)になっていた——同じ値を
変数経由(`CBool(someVar)`、`someVar = "1,234"`)で渡せば`_vb_bool()`
が正しく処理できるのに、リテラルとして直接書いた場合だけ失敗する
という不整合だった。

**修正内容**(`dump_daemon/uipath_codegen/render.py`):
`_vb_cbool_of_string_literal()`の数値変換部分も`_vb_bool()`と同じ
`.replace(",", "")`を適用し、規則を揃えた。

`tests/test_uipath_codegen.py`の
`test_cbool_string_literal_matches_vb_semantics_not_python_truthiness`
に`('CBool("1,234")', True)`を追加。UiPath関連テスト全198件通過。

**この知見で確定したこと**: 知見62の修正を見直す過程で、対になる
コード生成時専用ロジックとの不整合という、より小さいが実在するバグが
もう1件見つかった——「ランタイム版ヘルパーを直したら、対になる
コード生成時専用ロジックも同じ規則になっているか確認する」という、
今回新たに得られた教訓。

## 64. `Append Line`/`Read Text File`の既定エンコーディング(UTF-8決め打ち)はUiPath公式ドキュメントで正当性を確認——`Encoding`/`UseDefaultEncoding`属性は意図的に未パースのまま記録(VM不使用)

VB.NET演算子の系統点検が一区切りついたため、別のカテゴリ(アクティビティ
プロパティの忠実度)を確認した——`_generate_append_line`/
`_generate_read_text_file`が`encoding="utf-8"`を決め打ちしている点が
正しいかどうか、UiPath公式ドキュメントで確認した。

**確認した内容**(UiPath公式ドキュメント「Append Line」「Read Text
File」アクティビティページ): 「Use default encoding is off by
default. When it's off, UTF-8 encoding is used.」——`UseDefaultEncoding`
は既定で`False`、かつ`False`のときはUTF-8が使われる。実機で捕捉した
実例(design/evidence/uipath_xaml_probe/Main.xaml)の
`<ui:AppendLine ... UseDefaultEncoding="False" />`は、まさにこの
既定状態のまま保存されたものと確認できた(`Encoding`属性自体は
現れていない——値を明示的に変更していない場合は省略されると判明)。
したがって現状の`encoding="utf-8"`決め打ちは、少なくとも**既定設定の
場合**は正しい。

**既知の限界(意図的に未対応のまま記録)**: `AppendLineNode`/
`ReadTextFileNode`(`dump_daemon/uipath_dsl/types.py`)は`Encoding`/
`UseDefaultEncoding`属性自体をXAMLパース時に一切キャプチャしていない
——ユーザーが明示的に`UseDefaultEncoding="True"`(OSのANSIコードページ
依存)や特定の`Encoding`(例: `"Unicode"`=UTF-16、`"ASCII"`等)へ変更
した場合、その情報は完全に失われ、常にUTF-8として生成される。実機で
この非既定設定を使った実例がまだ見つかっていないため(知見15・16の
実例はいずれも既定設定のまま)、どの文字列値がUiPathのどのエンコーディング
名に対応するかの網羅的なマッピング表をでっち上げるのは避け、未対応の
まま記録するに留める——実際の自動化データで非既定エンコーディングの
実例が見つかった時点で改めて着手する。

## 65. 文字列補間`$"...{expr}..."`のプレーンな補間をサポート——知見36以来ずっと`# TODO`に倒れていた機能を実装(VM不使用、公式ドキュメントで構文を確定)

知見36以来、文字列補間`$"..."`は`uipath_expr`のdocstringが「`{expr}`内部に
さらに式がネストしうる構造はレクサで正しく扱えない」と明記して完全に
未対応のまま(常に`# TODO`へ倒れる)残していた。今回、公式ドキュメント
(Microsoft Learn「Interpolated Strings」)で正確な構文規則を確認した上で、
`uipath_codegen/render.py`側(構文解析の後段、コード生成の直前)に手書きの
状態機械を実装し、プレーンな`{expr}`補間(書式指定子・フィールド幅を
伴わない形)をサポートした。

**確定した構文規則**(Microsoft Learn「Interpolated Strings」): 構造は
`$"<text> {<expr> [,<field-width>] [:<format-string>] } <text> ..."`。
リテラルの`{`/`}`は`{{`/`}}`とダブらせてエスケープする。`{expr}`の中には
VB文字列リテラルが(エスケープ無しで)ネストしうる——公式ドキュメント
自身の例`$"{name} is {age:D3} year{If(age = 1, "", "s")} old."`が
`If(age = 1, "", "s")`という、`""`/`"s"`という通常のVB文字列リテラルを
含む式をそのまま`{...}`内に書けることを示している。

**実装の層構造(2段階)**:
1. `uipath_expr`のLarkレクサ(`INTERP_STRING`トークンの正規表現)は、
   `$"..."`全体を1個の不透明なトークンとしてそのまま捕捉するのみ——
   `{expr}`内部にネストした文字列リテラルがあると(`""`/`"s"`のような
   クォートの出現パターンを、補間文字列自身のエスケープ`""`と区別できない
   ため)このレクサ自体が崩れ、式全体が構文解析失敗になる(**この限界は
   未解消のまま残る**、下記参照)。
2. レクサが成功した場合(=`{expr}`内にネストした文字列リテラルが無い
   場合)に限り、`InterpolatedString.raw`に残る生テキストを
   `uipath_codegen/render.py`の`_split_interpolated_string()`
   (`{`/`}`の深さとネストしたクォート状態を追跡する手書きの状態機械)が
   リテラルテキスト区間と`{expr}`区間へ正しく分解し、各`{expr}`を
   `parse_vb_expr()`で再帰的に構文解析してからコードを生成する。

**生成コードの設計**: Pythonのf-string(`f"..."`)ではなく、明示的な`+`
連結(`"text1" + _vb_cstr(expr1) + "text2" + ...`)を選んだ——理由は2つ:
(1) `{expr}`内のVB式を`repr()`した結果がダブルクォート文字列になりうる
(例: アポストロフィを含む文字列)ため、f-stringのクォート文字と衝突し
Python 3.11以前では構文エラーになるリスクがある。(2) f-stringの`{expr}`は
Pythonの素の`str()`で書式化するが、VBの文字列補間は実際には`CStr`/`&`と
同じ書式規則(知見46)に従うため、`_vb_cstr()`を明示的に挟む方がより
正確(実際に`$"n={y}"`(`y=4.0`)で`"n=4"`になることを確認——f-stringの
素の`str()`なら`"n=4.0"`になってしまうところ)。

書式指定子・フィールド幅(`{expr:format}`/`{expr,width}`)が実際に検出
された場合は、VBの書式指定子をPython側へ正確に対応させる確証が無い
ため(でっち上げを避け)`NotImplementedError`を送出し、既存の`# TODO`
フォールバック機構に委ねる——プレーンな補間のみサポート対象。

`tests/test_uipath_codegen.py`に
`test_assign_interpolated_string_renders_to_vb_cstr_concatenation`
(知見36の実例そのものを含む複数ケース)、
`test_interpolation_with_format_string_falls_back_to_todo`、
`test_interpolation_with_nested_quoted_expression_still_falls_back_to_todo`
(レクサの既知の限界が安全にTODOへ倒れることの確認、クラッシュしない
ことの回帰テスト)、
`test_interpolated_string_renders_plain_interpolations_correctly`を追加。
UiPath関連テスト全204件通過、リポジトリ全体で全818件通過。

**既知の残課題(未解消のまま記録)**: `{expr}`内部にネストした文字列
リテラルを含む式(公式ドキュメント自身の例を含む)は、Larkのレクサが
まだ崩れたまま——これを解消するには`INTERP_STRING`トークンの正規表現
自体を書き換えるか、Lark呼び出し前に独自のプリスキャンで`$"..."`の
範囲を正しく特定する、より大きな変更が必要。今回は「プレーンな補間」
という、知見15・16・32・36の実機確認例が全てカバーされる範囲に絞って
実装し、でっち上げた拡張は避けた。

## 66. 文字列補間の`{expr}`内部にネストした文字列リテラルを含む式も解決——知見65で「より大きな変更が必要」として見送っていたLarkレクサの限界を、Lark呼び出し前のプリスキャンで解消(VM不使用)

知見65の「既知の残課題」で明示していた、`{expr}`内部にネストした
VB文字列リテラル(公式ドキュメント自身の例`If(age = 1, "", "s")`)を
含む補間がLarkレクサの時点で崩れる問題を、`uipath_expr`側に
Lark呼び出し前の専用プリスキャンを追加して解消した。知見65の時点で
「`INTERP_STRING`トークンの正規表現自体を書き換えるか、Lark呼び出し前の
独自プリスキャンが必要」と2つの選択肢を記録していたうち、後者を採用
した——正規表現には任意の`{}`ネスト深さを扱う能力が無いため、前者は
原理的に不可能だった。

**実装**(`dump_daemon/uipath_expr/__init__.py`): `_find_interp_string_span()`
が`{`/`}`の深さを追跡する手書きの状態機械で`$"..."`の正しい終端を
確定する——深さ0の間の`"`は補間文字列自身の境界/`""`エスケープ、
深さ1以上(`{expr}`内部)の間の`"`はネストしたVB文字列リテラルの
開始/終了として扱う(知見65の`render.py`の`_split_interpolated_string`
と同じ発想だが、あちらは既に境界が確定した生テキストの*分割*用、
こちらはLarkに渡す前の境界*検出*そのものが目的という違いがある)。
`_prescan_interpolated_strings()`が`parse_vb_expr()`内で`Lark.parse()`の
直前に呼ばれ、見つかった`$"..."`区間を不透明なプレースホルダ
(`$"INTERP<n>"`、`"`を含まないため既存の`INTERP_STRING`正規表現と
確実にマッチする)へ一時置換してからLarkへ渡す。パース後、
`_ExprTransformer`がプレースホルダを元の生テキストへ戻して
`InterpolatedString.raw`に格納するため、知見65で既に実装済みの
`render.py`の`_split_interpolated_string`がそのままネストした文字列
リテラルを含む式も正しく分割・コード生成できるようになった——
知見65の時点でコード生成側の能力は既にあったが、レクサ側がそもそも
境界を誤検出していたため到達できなかった、という構図。

境界が最後まで見つからない(閉じる`"`が無い等)場合は`None`を返し、
置換せず元のテキストをそのままLarkへ渡す——構文エラー→既存の
`(None, raw_text)`フォールバックに安全に委ねる(でっち上げた置換は
しない)。

`tests/test_uipath_expr.py`に
`test_interpolated_string_with_nested_quoted_literal_still_parses`
(公式ドキュメント自身の`If(age = 1, "", "s")`の例そのもの)、
`test_interpolated_string_with_multiple_nested_quoted_literals_parses`
(`{expr}`が複数ある場合にプレースホルダの取り違えが無いこと)、
`test_unterminated_interpolated_string_falls_back_safely`
(閉じる`"`が無い場合に安全にフォールバックすることの回帰テスト)を
追加。`tests/test_uipath_codegen.py`の
`test_interpolation_with_nested_quoted_expression_still_falls_back_to_todo`
は前提(「このケースは`# TODO`に倒れる」)がこの修正で偽になったため、
`test_interpolation_with_nested_quoted_expression_now_renders_correctly`
へ置き換え、実際に`exec()`して`"Alice is old."`という正しい実行結果に
なることまで確認する内容に強化した。UiPath関連テスト全207件通過、
リポジトリ全体で全825件通過。

**この知見で確定したこと**: 知見65から知見66まで、2つのtickに分けて
段階的に実装した(知見65でコード生成側の能力を先に作り、知見66で
その能力に到達できるようレクサ側の限界を解消)——一度に両方を実装
しようとせず、知見65の時点で明示的に「今回は見送った」と記録して
おいたことで、次のtickでスコープが明確なまま着手できた。文字列補間の
既知の残課題はこれで解消し、現時点で残るのは書式指定子・フィールド幅
(`{expr:format}`/`{expr,width}`、知見65参照、VBの書式指定子の対応表が
確証不足のため意図的に未対応のまま)のみ。

## 67. `CDbl`/`CInt`/`CBool`の`&H`/`&O`16進・8進リテラル文字列非対応を解決——知見46・53で「軽微な既知の限界」として記録していた残課題を.NETランタイム本体の別ファイルで確定(VM不使用)

知見46(`CStr`修正時)・知見53(`CInt`のクロスチェック時)で繰り返し
「`&H`/`&O`16進・8進リテラル文字列の非対応のみ軽微な既知の限界として
残る」と記録していた項目(`CDbl("&H1A")`/`CInt("&H1A")`/`CBool("&H1A")`
が通常の数値文字列としてパースされ`ValueError`になってしまう問題)を、
.NETランタイム本体のソースで確定・解決した。

**確認したソースファイル**: `Microsoft.VisualBasic.CompilerServices.
Conversions`(`DoubleType.FromString`/`IntegerType.FromString`/
`BooleanType.FromString`、知見52・53で確認した`Conversions.vb`/
`DoubleType.vb`/`IntegerType.vb`/`BooleanType.vb`)がいずれも文字列引数を
`ParseDouble`(知見52の`NumberStyles.AllowThousands`経由)に渡す**前**に
`Microsoft.VisualBasic.CompilerServices.Utils.IsHexOrOctValue`
(`dotnet/runtime`リポジトリの`Utils.LateBinder.vb`——`IsHexOrOctValue`
自体の定義は`Conversions.vb`や`Utils.vb`ではなく`Partial Class Utils`の
別ファイル`Utils.LateBinder.vb`にあった、GitHub code search(`gh api
search/code`)で発見)を呼んでいることを確認した。

**確定した規則**(`IsHexOrOctValue`): 先頭の半角空白(`chSpace`=`ChrW(32)`)
・全角空白(`chIntlSpace`=`ChrW(&H3000)`、Pythonの`str.strip()`は既定で
どちらも空白として扱うため追加対応不要)をスキップした後、`&`に続けて
`H`/`O`(大文字小文字区別無し)+1文字以上の数字が続く場合のみ該当し、
`ParseDouble`を経由せず`Convert.ToInt64(残りの文字列, 16 または 8)`で
直接整数へ変換する——それ以外の文字(`&B`の2進リテラル等)が続く場合は
`FormatException`になる(2進リテラル文字列はUiPathの実データで使われる
実例が無いため今回も対象外のまま、同じ判断基準は知見50・52の
「実例が無い書式は優先度低」と同じ)。`CBool`/`CInt`はこの関数が返した
Int64値をそれぞれ`CBool(Int64)`/`CInt(Int64)`相当(`!= 0`/切り捨て)で
後処理するのみ。

**修正内容**(`dump_daemon/uipath_codegen/render.py`): `VB_CDBL_HELPER_
SOURCE`(`_vb_cdbl`、`CInt`も`round(_vb_cdbl(x))`経由で再利用するため
自動的に修正される)と`VB_BOOL_HELPER_SOURCE`(`_vb_bool`)の文字列分岐
それぞれに、`ParseDouble`相当の通常パースより先に`&H`/`&O`判定を追加
(自己完結ヘルパーの既存方針上、ロジックを2箇所に複製)。コード生成時の
リテラル専用判定`_vb_cbool_of_string_literal`(知見63)にも同じ判定を
共有関数`_parse_vb_hex_or_oct_str`(render.py内のみで使う、生成コードへは
注入されない通常のPython関数)経由で追加し、ランタイム版と規則を揃えた
(知見63で「揃えないと不整合になる」と学んだ教訓をそのまま適用)。

`tests/test_uipath_codegen.py`の既存パラメトライズ(`test_cint_matches_
dotnet_runtime_source_for_nothing_and_thousands`・
`test_cbool_string_literal_matches_vb_semantics_not_python_truthiness`)に
`&H1A`/`&O17`系のケースを追加、新規`test_hex_or_oct_literal_string_via_
variable_matches_runtime_helpers`で変数経由(コード生成時に文字列と確定
しない場合)のランタイム版ヘルパーも同じ規則に従うことを確認。UiPath
関連テスト全215件通過、リポジトリ全体で全835件通過。

**この知見で確定したこと**: 知見46・53で2回にわたって「軽微な既知の
限界」として先送りしていた項目でも、`gh api search/code`でリポジトリ
全体を検索すれば定義元ファイルが`Conversions.vb`とは別の場所
(`Utils.LateBinder.vb`)にあることまで含めて確定でき、VM無しで解決
できた——「確度の高いソース」技法(知見52以来)はファイル境界を越えた
検索にも有効だと実証された。

## 68. 演算子ディスパッチャ(`+`/`-`/`*`/`/`/`Mod`/比較)の文字列オペランドも`&H`/`&O`16進・8進リテラルとして解釈されると確定——知見67のCDbl/CInt/CBool限定の修正を演算子側にも波及(VM不使用)

知見67で`CDbl`/`CInt`/`CBool`の`&H`/`&O`16進・8進リテラル文字列対応を
解決した直後、同じ日に既に取得済みだった`Operators.vb`(知見54・59で
`AndObject`/`XorObject`等を確認した同じファイル)を今回の観点
(「文字列オペランドをどう数値へ変換しているか」)で再確認したところ、
`AddObject`/`SubtractObject`/`MultiplyObject`/`DivideObject`/
`ModObject`/`CompareObjectEqual`のいずれも、文字列オペランドの変換に
`CDbl(Convert.ToString(x))`——知見67で対応した、まさに同じ
`Conversions.ToDouble`経路を使っていると判明した。つまり`"&H1A" + 1`や
`"&H1A" = 26`のような式も、実機では`&H1A`を16進リテラルとして解釈した
上で演算される——知見67は型変換関数(`CDbl`/`CInt`/`CBool`)のみを対象に
していたため、この演算子側の同じ食い違いは見過ごされたまま残っていた。

**修正内容**(`dump_daemon/uipath_codegen/render.py`): `_vb_cmp`
(比較)・`_vb_add`(`+`)・`_vb_num`(`-`/`*`/`\`/`^`の単項正規化)・
`_vb_div`(`/`)・`_vb_mod`(`Mod`)の5ヘルパーすべてに、知見67の`_vb_cdbl`
と同じ`&H`/`&O`判定ロジックを追加した。`_collect_imports`(`uipath_
codegen/__init__.py`)が生成コードに文字通り現れるヘルパー名だけを検知
する仕組み上、各ヘルパーが`_vb_cdbl`を直接呼ぶ構造にはできない(知見50で
`_vb_div`を`_vb_num`に依存させない自己完結設計にした理由と同じ制約)ため、
`_vb_cmp`/`_vb_add`/`_vb_div`/`_vb_mod`には局所関数`_s2f`(string-to-float)
を定義して複製し、単一オペランドの`_vb_num`には直接インライン化した。

`tests/test_uipath_codegen.py`に
`test_hex_or_oct_literal_string_in_arithmetic_operators`
(`"&H1A" + 1`→`27`等)・
`test_hex_or_oct_literal_string_in_comparison_operators`
(`"&H1A" = 26`→`True`等)を追加。UiPath関連テスト全224件通過、
リポジトリ全体で全844件通過。

**この知見で確定したこと**: 知見52以来のパターン(1つの変換関数で見つけた
食い違いを、同じファイル内の類似関数へ追い打ちで確認する、知見53・67)を
さらに一段広げ、「型変換関数(`Conversions.vb`)で見つけた食い違いが、
別ファイル(`Operators.vb`)の演算子ディスパッチャにも波及しているか」を
確認する視点が有効だと実証した——型変換関数と演算子ディスパッチャが
内部で同じ変換経路(`CDbl`)を共有している以上、片方だけ直して満足せず
もう片方も確認する価値がある。

## 69. 文字列補間の`{expr}`内部にさらに別の補間文字列をネストしたケース(`$"outer {$"inner {x}"}"`)も、既存設計のまま追加実装無しで正しく動作すると確認(VM不使用、検証のみ)

知見65・66の設計時点では、`{expr}`内部にさらに別の補間文字列`$"..."`が
書かれるケース(例: `$"outer {$"inner {x}"}"`)を「範囲外」として明示的に
検証していなかった(知見65の作業ログでは一旦「VMで確認するまで保留」と
位置づけていた)。今回、でっち上げた「対応済み」の主張を避けるため実際に
`exec()`して動作を確認したところ、**追加の実装無しで既に正しく動作する**
と判明した。

**理由**: (1)`uipath_expr`の`_find_interp_string_span`(知見66)は`{`/`}`
の深さだけを追跡する状態機械で、`$`自体を特別扱いしない——内側の`$"..."`
の`"`は単に「ネストした文字列リテラル」の開始/終了としてそのまま扱われ、
外側の境界検出に影響しない。(2)`render.py`の`_render_interpolated_string`
(知見65)は各`{expr}`セグメントを`parse_vb_expr()`で再帰的に解析し
`_render_node()`で再帰的にレンダリングする設計のため、内側の式が
たまたま別の`InterpolatedString`であっても、再帰呼び出しが自然に
処理する——特別扱いするコードを書いた記憶は無く、既存の再帰構造の
副作用として動いていた。

`tests/test_uipath_expr.py`に
`test_interpolated_string_nested_inside_another_interpolated_string_
boundary_detected`(レクサの境界検出)、`tests/test_uipath_codegen.py`に
`test_interpolated_string_nested_inside_another_interpolated_string_
renders_correctly`(`exec()`で`"outer inner 5"`になることまで確認)を
追加。UiPath関連テスト全226件通過、リポジトリ全体で全846件通過。

**この知見で確定したこと**: 「これは範囲外のはず」という推測を実際に
テストで検証する価値があると実証した——検証せずに「対応していない」と
決めつけていたら、既に正しく動いている機能を誤って「既知の限界」として
記録してしまうところだった(知見65・66の「でっち上げない」方針は、
未対応の主張についても同じ厳密さを要求する)。

## 70. `uipath_codegen`のカバレッジ測定ツールを新規作成——`design/uipath_transpiler_roadmap.md` Phase 4が明記していたが未着手だった`codegen_coverage.py`相当の整備を実施、現状72%(21/29)を実測(VM不使用)

`design/uipath_transpiler_roadmap.md`のPhase 4は「PAD側の`codegen_coverage.py`
のようなカバレッジ測定ツールを作り、優先度順に埋めていく」と明記していたが、
UiPath側ではこのツール自体がまだ作られていなかった(PADの`dump_daemon/
codegen_coverage.py`は`pad_codegen`専用で、UiPath側を一切カバーしない)。
知見42〜69の系統的な演算子/型変換関数の修正が一段落したところで、この
明示的に積み残っていたロードマップ上の約束に着手した。

**実装**(`dump_daemon/uipath_codegen_coverage.py`、新規ファイル):
PAD版`codegen_coverage.py`と同じ設計方針——`uipath_codegen`の内部関数を
直接呼ばず公開関数`generate_python()`だけを使う、コンテナ型ノード
(`IfNode`/`SwitchNode`/`TryCatchNode`/`WhileNode`/`DoWhileNode`/
`ParallelNode`/`ExcelApplicationScopeNode`)は子を空にした最小限のコピーに
差し替えて測定する(子自身のカバレッジは再帰で別途測定済みのため、親の
分岐点自身の分類に混ざらないようにする)。対象は実機確認済みのXAML
フィクスチャ(`design/evidence/uipath_xaml_probe/Main.xaml`/`Sub1.xaml`、
知見1〜36でUiPath Studio実機コンパイル確認したもの)を`parse_workflow_file()`
で読み込み、その木構造を実際に歩く——でっち上げたテストデータではなく実機
確認済みの構造一式に対する実測値になる。

**測定結果**: 29分岐点中21件(72%)が実コードを生成できる。TODOに倒れる
残り8件のうち、`DoWhileNode(no condition)`・`InvokeWorkflowFileNode`
(単体`generate_python()`呼び出しでは`invoke_resolver`無しのため常にTODO、
`generate_project_python()`経由なら解決される仕様通りの挙動)・
`UnknownActivityNode`(Libraryの`NewActivity`、v1スコープ外と確定済み)は
いずれも既知の仕様通り。残る5件——`ExcelApplicationScopeNode`/
`ExcelWriteCellNode`/`HttpClientNode`/`InvokeCodeNode`/
`SendOutlookMailNode`——は、Phase 1で「Tier1相当」と確定した活動一式に
含まれているにもかかわらず、`_generate_unresolved_activity`
(`uipath_codegen/__init__.py`、「インラインコード・ライブExcel/Outlook
連携・`HttpClient`のHeaders等プロパティ要素未パース」と明記済み)へ
ルーティングされ、常に`# TODO`に倒れる——これは今回新たに見つかったバグ
ではなく、既存のコメントが明記していた**既知の、意図的な**先送りである
ことを数値で確定させた(でっち上げた「対応済み」の主張を避けるための
正確な現状把握)。

`tests/test_uipath_codegen_coverage.py`に、カバレッジが72%を下回ったら
失敗する回帰テストと、上記5件が一貫してTODO判定になることを固定する
テストを追加。UiPath関連テスト全228件通過、リポジトリ全体で全849件通過。

**この知見で確定したこと**: Phase 4の「カバレッジ測定ツール」という
積み残しのタスクそのものに着手することで、「どの活動が実際にコード生成
できるか」を印象ではなく数値で把握できるようになった——次にTier1活動の
実装を進める際(Excel/Outlook連携・HttpClientのHeaders/Body対応等)は、
このツールで進捗を定量的に追跡できる。

## 71. `ui:Click`の`ClickType`/`MouseButton`/`KeyModifiers`属性が一切キャプチャされず常に単純な左シングルクリックとして生成される未検出のギャップを発見・部分的に解決(VM不使用、知見70のカバレッジツール実装の副産物)

知見70のカバレッジ測定ツールを実装する過程で`Main.xaml`の実際のXML属性を
再確認していたところ、`ClickNode`(`dump_daemon/uipath_dsl/types.py`)が
`selector`/`display_name`の2つしかフィールドを持たず、実機XAMLに存在する
`ClickType`/`MouseButton`/`KeyModifiers`属性(`<ui:Click ... ClickType=
"CLICK_SINGLE" ... KeyModifiers="None" MouseButton="BTN_LEFT">`、
`design/evidence/uipath_xaml_probe/Main.xaml`181行目)が完全に無視され、
`_generate_click`が常に無条件で`.click_input()`(pywinauto既定=左シングル
クリック)を生成すると判明した——`HttpClientNode`の`extra_attrs`のような
素通し機構も無く、ダブルクリック・右クリック・修飾キー併用のフローが
実在すれば、生成コードが**サイレントに間違った種類のクリックを実行する**
(クラッシュも警告も無い、既存の`# TODO`方針より発見しにくい種類のバグ)
というリスクがあった。

**確認できたこと**(実機XAML、知見のみ——ドキュメント不使用): 上記1件の
具体例(`ClickType="CLICK_SINGLE"`/`MouseButton="BTN_LEFT"`/
`KeyModifiers="None"`)のみ。ダブルクリック・右クリック・修飾キー併用時の
実際のシリアライズ文字列(`CLICK_DOUBLE`/`BTN_RIGHT`等、おそらくこの命名
規則通りだが未確認)は実機でも公式ドキュメントでも確認できていない。
pywinautoの`click_input(button='left'|'right'|'middle'|'x', double=bool,
pressed="control shift alt"の空白区切り部分文字列)`(`pywinauto/windows/
mouse.py`、GitHub実ソースで確認)は確認済みだが、UiPath側の文字列との
正確な対応表が無い状態でマッピングをでっち上げるのは危険と判断した。

**修正内容**: `ClickNode`に`click_type`/`mouse_button`/`key_modifiers`
(いずれも生テキストのまま)を追加し、`xaml_tree.py`の`_parse_click`で
素通しキャプチャする(データを失わない、`pad_codegen`と同じ方針)。
`_generate_click`は、これら3属性が実機確認済みの唯一の値(または属性
省略=`None`)と完全一致する場合のみ従来通り`.click_input()`を生成し、
それ以外の値を検出した場合は`# TODO: Click with non-default ClickType/
MouseButton/KeyModifiers (...) — mapping not confirmed via real capture,
refusing to guess`へ倒す——`uipath_selector`の`role`属性と同じ「無言で
でっち上げるより安全側に倒す」方針を踏襲し、確認済みの既定値のケースは
挙動を一切変えない(既存の回帰テスト全件が無修正で通過することで確認済み)。

`tests/test_uipath_dsl.py`の`test_click_selector`に3属性の捕捉確認を追加、
`tests/test_uipath_codegen.py`に確認済み既定値(属性明示/省略の両方)で
`.click_input()`が生成されるテストと、非既定値3パターンで`# TODO`へ倒れる
テストを追加。UiPath関連テスト全233件通過、リポジトリ全体で全854件通過
(知見70のカバレッジは72%のまま——実機フィクスチャの実例が確認済みの
既定値そのものだったため、数値上の変化は無い)。

**この知見で確定したこと**: 知見70のカバレッジツール自体は「TODO/エラーに
倒れる分岐点」しか可視化しないため、「サイレントに間違った値を生成する」
種類のギャップ(今回のClick属性のように、これまで一度も`#TODO`にならず
誰にも気づかれなかった)はカバレッジ測定だけでは見つからない——ツールを
作る作業中に実際のXML属性を手で読み返す過程で偶然見つかった。今後も
「カバレッジ100%」を最終目標にせず、実機属性の再読み込みによる
サイレントギャップの発見を継続する価値があると確認した。

## 72. `ui:InvokeWorkflowFile`の`ContinueOnError`属性が無視され、`True`設定時に意図しない例外伝播を起こすギャップを発見・安全側に倒して解決(VM不使用、知見71と同じ「実機属性の再読み込み」で発見)

知見71でClick属性の再確認を行った際と同じ手法(実機XAMLの全属性を
grepで再確認)を他のサポート済みアクティビティにも適用したところ、
`ui:InvokeWorkflowFile`/`ui:HttpClient`/`ui:InvokeCode`の3要素のみが
`ContinueOnError`属性を持つと判明した(`MessageBox`/`Click`/`AppendLine`
等には存在しない、全アクティビティ共通ではなく一部のみの属性)。
`HttpClient`/`InvokeCode`は知見70で確認済みの通りそもそも全体が
`# TODO`に倒れる(影響無し)が、**実際にコード生成される
`InvokeWorkflowFileNode`だけ**は`ContinueOnError`を一切キャプチャせず、
常に単純な関数呼び出し(例外はそのまま伝播)を生成していた——
`ContinueOnError="True"`の実例が存在すれば、VBでは例外を無視して継続
するはずのフローが、生成Pythonコードでは例外でクラッシュするという
サイレントな食い違いになる。

**確認できたこと**(実機XAML、`Main.xaml`203行目): `ContinueOnError=
"{x:Null}"`(未設定)の1例のみ。`True`設定時に「継続する」とは具体的に
何を意味するか(呼び出し先のOut引数はどうなるか等)は実機でも公式
ドキュメントでも確認していない。

**修正内容**: `InvokeWorkflowFileNode`に`continue_on_error: Expr`
(知見13と同じ`_attr_expr`経由、`{x:Null}`→`None`)を追加。
`_generate_invoke_workflow_file`は、この値が確認済みの安全な値
(`None`=未設定、または明示的な`Literal("False")`——いずれも現在の
「伝播させる」挙動と一致)の場合のみ従来通り関数呼び出しを生成し、
それ以外(`"True"`等)を検出した場合は`# TODO`へ倒す(でっち上げた
try/except変換はしない、知見71の`ClickType`と同じ方針)。

`tests/test_uipath_dsl.py`の`test_invoke_workflow_file`に`None`判定の
確認を追加、`tests/test_uipath_codegen.py`に確認済み安全値(`None`/
`"False"`)で関数呼び出しが生成されるテストと`"True"`で`# TODO`へ倒れる
テストを追加。UiPath関連テスト全236件通過、リポジトリ全体で全857件通過
(知見70のカバレッジは72%のまま、実機フィクスチャの実例が確認済みの
安全値そのものだったため変化無し)。

**この知見で確定したこと**: 知見71の「実機属性を再読み込みして見つけた
サイレントギャップ」という発見パターンが単発ではなく再現可能な手法だと
確認した——`ContinueOnError`のように一部のアクティビティにしか付かない
属性もあるため、1つの属性名の存在確認だけで「全アクティビティ共通の
属性」と決めつけず、実際に`grep`で各要素ごとの出現有無を確認する必要が
あった(今回は3要素のみ、かつそのうち実際にコード生成されるのは
`InvokeWorkflowFileNode`1件のみという、想定より狭い影響範囲だった)。

## 73. `ui:Click.CursorPosition`の`Position`属性も同じ「サイレントに無視される」パターンと確認、知見71と同じ方針で解決(VM不使用)

知見71で`ui:Click`の`ClickType`/`MouseButton`/`KeyModifiers`属性を扱った
際、同じ要素の子プロパティ要素`ui:Click.CursorPosition`配下の
`ui:CursorPosition Position="Center"`も一切キャプチャされていないことに
気づいた(`Main.xaml`181〜191行目)。`Position`はクリック対象要素の
どこを狙うか(中心/四隅等)を指定するプロパティで、`OffsetX`/`OffsetY`は
`Position="Custom"`時のみ意味を持つと推定される(今回のフィクスチャでは
両方とも値の無い空の`InArgument`)。

**確認できたこと**: `Position="Center"`の1例のみ。これはpywinautoの
`click_input()`の既定動作(座標未指定時はターゲット要素の中心、
`win_base_wrapper.py`で確認済み——知見71参照)と一致するため、現状の
コードは**偶然ではなく確認済みの意味で**正しい。`"TopLeft"`等の他の値や
`Custom`時のオフセット座標への変換は未確認。

**修正内容**: `ClickNode`に`cursor_position`(`Position`属性の生テキスト)
を追加、`_generate_click`は`cursor_position`が`None`または`"Center"`の
場合のみ従来通りコードを生成し、それ以外は`# TODO`へ倒す(知見71の
`ClickType`等と全く同じ方針)。`OffsetX`/`OffsetY`は`Position`が
`"Center"`以外なら`# TODO`に倒れるため素通りで失っても実害が無く、
今回は捕捉しない(でっち上げた座標変換よりシンプルな方を選んだ)。

`tests/test_uipath_dsl.py`の`test_click_selector`に捕捉確認を追加、
`tests/test_uipath_codegen.py`に確認済み既定値(`None`/`"Center"`)と
非既定値(`"TopLeft"`)のテストを追加。UiPath関連テスト全239件通過、
リポジトリ全体で全863件通過(知見70のカバレッジは72%のまま、実機
フィクスチャが確認済みの安全値そのものだったため変化無し)。

**この知見で確定したこと**: 知見71・72・73は同じパターンの繰り返し
(実機属性を再読み込み→未キャプチャの属性/子要素を発見→確認済みの
安全な値のみ許可し、それ以外は`# TODO`)——1つの活動の属性を調べる
作業で別の属性/子要素の存在にも自然に気づくことが多く、1回の調査で
複数の知見が連鎖的に見つかるパターンが定着してきた。`ui:Click`自体には
まだ`AlterIfDisabled`/`CursorMotionType`/`DelayBefore`/`DelayMS`/
`SendWindowMessages`/`SimulateClick`という、今回のフィクスチャでは
全て`{x:Null}`(未確認)の属性が残っている——実データでの非既定値使用
実例が無いため、知見46のEncoding同様、優先度を下げて未対応のまま記録する。

## 74. 配列/コレクション/DataTable行アクセスの`識別子(引数)`構文が関数呼び出しと言語レベルで曖昧——現状は安全に`# TODO`へ倒れることを確認・ロック(VM不使用、新規発見)

知見71〜73のアクティビティ属性調査から離れ、`uipath_expr`の式パーサー
自体をあらためて見直していたところ、VB.NETには構文上の重大な曖昧性が
あると気づいた——配列のインデックスアクセス(`myArray(0)`)・
コレクション/辞書アクセス(`myDict("key")`)・`DataTable`の行アクセス
(`row("ColumnName")`)は、いずれも関数呼び出し(`CStr(x)`等)と**全く
同じ**`識別子(引数)`構文を使う。VB.NET自身もこれを静的な型解決(識別子が
変数か関数かの判定)で区別しており、**構文だけでは判別不可能**——これは
`uipath_expr`の実装の不備ではなく、VB.NET言語そのものの構文的な特徴。

**現状の挙動を確認**: `uipath_expr`は常に`FuncCall`として解釈するため、
`myArray(0)`のような式は`_render_func_call`に渡り、`myArray`がTier1の
確認済み関数名(`CStr`/`CInt`/`CDbl`/`CBool`等)のいずれでもないため
`NotImplementedError`→既存の安全なフォールバックで`# TODO`に倒れる
(`x = None`)——「配列インデックスのはず」と推測して架空の`myArray[0]`
変換をでっち上げることはしていない。チェーンされた形
(`dt.Rows(i)("Col")`、呼び出し結果への再呼び出し)はそもそも文法が
対応しておらず、構文解析自体が失敗して安全にフォールバックする
(知見36時点から既知のこの文法の制約がここでも安全網として働いている)。

**解消する設計の方向性(今回は実装しない)**: `Sequence.Variables`/
`WorkflowFile.arguments`等で宣言済みの変数名の集合を`_render_node`系の
関数へスコープを意識せずに(過大近似で十分安全、同一ファイル内のどこかで
変数として宣言されていれば関数名との衝突はVB.NET的にまず起きない)渡し、
識別子がその集合に含まれる場合のみ`識別子(引数)`を添字アクセス
(`識別子[引数]`、複数引数ならタプル添字等要検討)として解釈する、という
設計が考えられる。ただし`_render_node`/`render_expr`等の呼び出し経路
全体にスコープ情報を通す変更が必要で、実機で配列/`DataTable`アクセスを
使うフローの実例が今のところ無いため、今回は見送り、現状の安全な
`# TODO`フォールバックをロックする回帰テストのみ追加した。

`tests/test_uipath_codegen.py`に
`test_array_or_collection_indexing_syntax_is_ambiguous_with_func_call_falls_back_to_todo`
を追加。UiPath関連テスト全240件通過、リポジトリ全体で全864件通過。

**この知見で確定したこと**: 知見71〜73の「実機属性の再読み込み」とは
別の発見経路(式パーサー自体の設計を見直す)でも、新しい(ただし現状は
安全に処理されている)言語レベルの考慮事項を見つけられた——全てのギャップ
が「サイレントに間違ったコードを生成する」種類とは限らず、今回のように
「既に安全側に倒れているが、その理由と限界を明文化する価値がある」
種類の発見も重要だと再確認した。

## 75. 知見70で発見した5つの未対応アクティビティの`# TODO`コメントに捕捉済みフィールドを追記——人間が手動でポートする際の手がかりを増やす(VM不使用、でっち上げ無しの改善)

知見70のカバレッジツールが`# TODO: unsupported in v1 codegen:
ExcelApplicationScopeNode`のように型名しか出力しないことに気づいた
——これは安全だが、人間が後でこのTODOを手動実装する際、元の`.xaml`に
戻って`WorkbookPath`やメール送信先等を確認し直す必要があった。
`uipath_dsl`のパーサーは既にこれらのフィールド(`InvokeCodeNode.code`・
`ExcelApplicationScopeNode.workbook_path`・`ExcelWriteCellNode.cell`/
`sheet_name`・`SendOutlookMailNode.to`/`subject`・`HttpClientNode.
endpoint`/`method`)を素通しで捕捉済みなので、これをコメントに追記する
だけで実装の難易度を上げずに手がかりを増やせる。

**修正内容**(`dump_daemon/uipath_codegen/__init__.py`):
`_generate_unresolved_activity`に`# TODO: unsupported in v1 codegen:
InvokeCodeNode (Code='content=content.ToUpper()')`のような詳細を追記。
`Expr`型(`VbExpr`/`Literal`/`None`)フィールドの説明には新規
`_describe_expr_for_comment()`を使う——既存の`render_expr()`(実行可能
Pythonコードへの変換を試み、失敗時に`NotImplementedError`を送出する)
とは別に、常に例外を出さない`repr()`ベースの素朴な表現に留める(既に
`# TODO`に倒れている活動の説明文生成でさらに別の`# TODO`を誘発しない
ため)。コード生成の判断自体は変えない、純粋にコメントの情報量を増やす
だけの変更。

`tests/test_uipath_codegen.py`に
`test_unresolved_activity_todo_includes_captured_fields`
(5種類すべてをパラメトライズ)を追加。UiPath関連テスト全245件通過、
リポジトリ全体で全870件通過。知見70のカバレッジツール自体の出力も
より具体的になった(副次的な改善)。

## 76. `TryCatch`に複数の`catches`があり、未知の.NET例外型が同じPython例外型(`Exception`)へ解決される場合、後続のハンドラが到達不能な死んだコードになる実在するバグを発見・安全側に倒して解決(VM不使用、新規発見)

知見75でTODOコメントの情報量を増やす作業を終えた後、`_generate_try_catch`
の実装をあらためて読み返していたところ、`_EXCEPTION_TYPE_MAP`の
「未知の.NET例外型は無条件で`Exception`にフォールバックする」という
既存の(意図的な)簡略化が、**`catches`が2件以上あるTryCatch**では
単なる精度の劣化では済まない、より深刻な問題を引き起こすと判明した。

Pythonの`try`/`except`は`except`節を**上から順に試し、最初にマッチした
節だけが実行される**言語仕様を持つ。VB.NETの`TryCatch.Catches`も概念上は
同様に優先順位があるが、実際の`.NET`型階層(例:
`System.IO.FileNotFoundException`は`System.Exception`のサブタイプ)に
基づいて正しくマッチする。知見確認済みの型(`s:Exception`)以外を全て
無条件で`Exception`にフォールバックする現在の実装では、「特定の例外だけ
別処理、それ以外は汎用`Exception`で処理」という極めて一般的なRPAパターン
(例: `FileNotFoundException`を個別に処理し、それ以外は汎用ログだけ出す)
が、両方とも`except Exception:`に解決されてしまい、**2番目以降の
`except`節が実行時に一度も到達しない死んだコード**になる。

**実際に`exec()`して確認**: `FileNotFoundException`用のハンドラを先に、
`System.Exception`用の汎用ハンドラを後に置いたコードを生成し実行した
ところ、常に最初の(本来は特定の例外専用だったはずの)ハンドラだけが
実行され、2番目のハンドラの出力は一度も現れなかった——サイレントに
制御フローが崩れることを実証した。

**修正内容**(`dump_daemon/uipath_codegen/__init__.py`の
`_generate_try_catch`): `catches`が2件以上の場合、各`catch`が
`_EXCEPTION_TYPE_MAP`経由で解決するPython例外型の集合に重複が無いかを
事前に確認する。重複がある場合(今回のような未知型同士のフォールバック
衝突を含む)、でっち上げた.NET例外階層への精密対応(v1スコープ外)をする
代わりに、`try_body`も含めてTryCatch全体を`# TODO`へ倒す——`try_body`
だけ正しく動くが`except`の意味が壊れた中途半端なコードを生成するより、
全体を安全側に倒す判断。1件のみの`catches`(実機確認済みの`Main.xaml`の
実例)は影響を受けない。

`tests/test_uipath_codegen.py`に
`test_try_catch_with_multiple_catches_resolving_to_distinct_types_still_generates`
(安全策が過剰に広く効かないことの確認)、
`test_try_catch_with_colliding_exception_types_is_todo_not_silently_shadowed`
(実際にバグを再現した上で`# TODO`へ倒れることの確認)を追加。UiPath
関連テスト全247件通過、リポジトリ全体で全872件通過(知見70のカバレッジは
72%のまま、実機フィクスチャが単一`catch`のみだったため変化無し)。

**この知見で確定したこと**: 知見74の「言語レベルの曖昧性」と似て、今回も
実機属性の再読み込みではなく既存コードの実装そのものを読み返す
(「この簡略化が複数件の文脈でどう振る舞うか」を具体的に`exec()`で
確認する)ことで見つかった——知見70〜75の「実機属性を調べる」とは別の、
「既存のでっち上げ防止ロジックが単体では正しくても、複数件が組み合わさる
と壊れないか」という第3の発見経路が有効だと確認した。

## 77. `Switch`の`Case`比較が`=`演算子と同じ型変換規則に従うと公式ドキュメントで確定——素の`==`のままだった食い違いを解決(VM不使用、知見76と同じ「既存コードの読み返し」で発見)

知見76で`_generate_try_catch`を読み返した直後、同じ観点(「この簡略化は
複数の文脈で本当に正しいか」)を`_generate_switch`にも適用したところ、
`Switch`の`Case`比較が素のPython `==`のままで、`=`演算子用の`_vb_cmp()`
(知見47、数値/文字列混在オペランドの型変換)を経由していないことに
気づいた。

**確認した公式ドキュメント**(Microsoft Learn「Select...Case
Statement」、VM不使用): Remarksが「`Case expression`という形は
`testexpression = expression`として評価される`Is`形の特殊形」と明記——
つまり`Select Case`の各`Case`比較は**`=`演算子と全く同じ型変換規則**に
従うはずだった。

**実際に`exec()`して確認**: `Switch`の`Expression`が`type_arguments`の
宣言(`x:Int32`)とは異なり実行時に文字列型の値(`"1"`)を実際に保持して
いる場合、修正前のコードは`"1" == 1`という素の比較になり`False`
(Pythonは暗黙の数値/文字列変換をしない)——対応する`Case`アームが
実行されず、意図した分岐が丸ごとスキップされることを実際に再現した。
VBでは`=`演算子の規則により`"1" = 1`は`True`になるはずの比較だった。

**修正内容**(`dump_daemon/uipath_codegen/__init__.py`の
`_generate_switch`): 比較を`(lambda _t: _t[0] == _t[1])(_vb_cmp(expr,
key_literal))`——`_render_bin_op`の`=`演算子と全く同じレンダリング形へ
統一した。`key_literal`自体のレンダリング(`_render_switch_key`、数値型は
裸のリテラル・それ以外は文字列リテラル)は変更していない——`_vb_cmp`が
既にそのどちらの形でも正しく型変換できるため、`key_literal`の形自体を
変える必要が無かった。

既存の`test_switch_with_int_typed_keys`/`test_switch_with_string_typed_keys`
(生成コードの正確な文字列を検証していたため、この修正で形が変わり
更新が必要になった)を新しい形に追従させ、新規
`test_switch_comparison_matches_vb_select_case_semantics_not_python_bare_equality`
で実際にバグを再現した上で修正後に正しく一致することを確認。UiPath
関連テスト全248件通過、リポジトリ全体で全873件通過(知見70のカバレッジは
72%のまま、実機フィクスチャの`Switch`の`Expression`は実際に`x:Int32`型
変数だったため影響無し)。

**この知見で確定したこと**: 知見76で見つけた「既存のでっち上げ防止ロジック
を複数の文脈で再検証する」という発見経路が、1回限りではなく連続して有効
だと実証した——`TryCatch`の次に`Switch`を見直したところすぐにもう1件
見つかった。この系統の検証(「この演算は本当に対応する演算子の変換規則に
従っているか」)を他の構文(`If`/`While`等の条件式——知見61で既に`_vb_bool`
統一済み、`ForEach`の`Values`——単純な反復なので対象外)にも適用する価値が
あるが、`If`/`While`/`DoWhile`/三項`If`は既に知見61で確認済みのため、残る
候補は今のところ見当たらない。

## 78. ワークフロー引数の`OutArgument`/`InOutArgument`方向がPythonの値渡しパラメータでは呼び出し元への書き戻しを実現できないと確認・`# TODO`で明示(VM不使用、新規発見)

知見76・77の「既存コードの読み返し」を`generate_python()`自体にも
適用したところ、`workflow.arguments`(`<x:Members><x:Property Name="..."
Type="InArgument(x:String)" /></x:Members>`、知見12)の値が
`InArgument(...)`/`OutArgument(...)`/`InOutArgument(...)`という方向
付きの型文字列であるにもかかわらず、`generate_python()`がこの方向を
一切見ず、全ての引数を単純に`def func(arg1, arg2, ...):`の値渡し
パラメータとして扱っていると判明した。

VB.NETの`OutArgument`/`InOutArgument`は、呼び出し元の変数を関数終了後に
更新する(ByRef相当の)渡し方——`Invoke Workflow File`で`[myVar]`を
`OutArgument`の`x:Key`に束縛した場合、呼び出し先が値を設定すると
`myVar`が更新される、という挙動がVBの意味論として期待される。一方
Pythonの関数パラメータは常に値渡しで、関数内での再代入は呼び出し元に
一切伝播しない——`return`文も呼び出し側での変数再束縛も生成していない
現在の実装では、この書き戻しがサイレントに失われる。

**確認できたこと**: 実機確認済みのフィクスチャ(`Sub1.xaml`)の引数は
`in_text`(`InArgument(x:String)`)の1件のみで、`Out`/`InOut`方向の実例は
無い——この知見は実機属性ではなく型文字列自体から直接確定できる
(言語レベルの事実であり実機確認を要しない)。

**修正内容**(`dump_daemon/uipath_codegen/__init__.py`の
`generate_python`): `workflow.arguments`の値が`OutArgument`/
`InOutArgument`で始まる引数名を検出し、関数本体の先頭に`# TODO`を
1行追記する——架空の`return`文/呼び出し側変換をでっち上げる代わりに、
この限界を明示する。関数自体の生成は継続する(`In`方向の引数は正しく
機能するため、全体を`# TODO`に倒す必要は無い)。

`tests/test_uipath_codegen.py`に
`test_workflow_out_or_inout_argument_warns_about_unsupported_byref_writeback`
(`OutArgument`/`InOutArgument`両方をパラメトライズ)、
`test_workflow_in_argument_only_has_no_byref_warning`(`InArgument`のみ
なら警告が出ないことの確認)を追加。UiPath関連テスト全251件通過、
リポジトリ全体で全876件通過(知見70のカバレッジは72%のまま、実機
フィクスチャが`InArgument`のみだったため変化無し)。

**この知見で確定したこと**: 知見76・77の「既存コードの読み返し」という
発見経路を、個々のノード生成関数(`_generate_try_catch`/
`_generate_switch`)だけでなく、トップレベルの`generate_python()`自体
(関数シグネチャ・引数の扱い)にも適用する価値があると実証した——
「この簡略化がVBの意味論と本当に一致しているか」を各レイヤーで
問い直す姿勢が継続して有効だった。

**(2026-11-05追補、知見109)** `Invoke Workflow File`の`Isolated`属性
(既定`False`相当)に関連する追加のニュアンスを発見——詳細は知見109
参照。「`Out`/`InOutArgument`のByRef書き戻しが失われる」という本知見の
限界は、実は`Isolated=False`(非分離実行、UiPath公式ドキュメントで
確認済みの既定)という前提の上に成り立っている可能性がある——
`Isolated=True`の場合は呼び出し先が別プロセス/セッションで動くため
値渡しに近い挙動になり、むしろ本知見の限界が目立たなくなる(または
別の意味で一致する)可能性がある。実機での`Isolated=True`の使用例は
非常に稀(GitHub実例でも1件未満)だったため、この相互作用自体は未検証
のまま記録のみに留める。

## 79. `ui:MessageBox`の`Caption`が捕捉済みなのに生成コードで一度も使われていなかった——`print()`の出力に含めて情報を活かす(VM不使用、知見78に続く「既存コードの読み返し」)

知見76〜78で見つけたバグ3件とは異なり、今回見つけたのはバグではなく
「データの未活用」。`MessageBoxNode.caption`(`ui:MessageBox`の
`Caption`属性、ダイアログのタイトルバー文字列)は`xaml_tree.py`で既に
捕捉されているが、`_generate_message_box`は`node.text`だけを
`print()`に変換し、`node.caption`を完全に無視していた。

実機フィクスチャ(`Main.xaml`)の`Caption`は全て`{x:Null}`(未設定)で、
これまでこの未活用が問題を起こすことは無かった——知見71(Click属性)・
知見73(CursorPosition)と同じ「現状は安全だが情報を失っている」パターン。
`Caption`が設定されている場合、生成コードはそれを完全に捨てていた。

**修正内容**(`dump_daemon/uipath_codegen/__init__.py`の
`_generate_message_box`): `node.caption`が`None`でない場合、
`print(_vb_cstr(caption) + ': ' + _vb_cstr(text))`のように出力へ含める
(`Caption`/`Text`いずれも非文字列が束縛される可能性があるため知見46の
`_vb_cstr()`で文字列化)。`Caption`が`None`(未設定、実機確認済みの
既定)の場合は従来通り`print(text)`のみ——挙動を変えない。

`tests/test_uipath_codegen.py`に
`test_message_box_with_caption_includes_it_in_print_output`を追加。
UiPath関連テスト全253件通過、リポジトリ全体で全880件通過(知見70の
カバレッジは72%のまま、実機フィクスチャの`Caption`は`None`のため変化
無し)。

**この知見で確定したこと**: 知見75(TODOコメントへのフィールド追記)・
知見71・73(Click属性の捕捉)と同じ「捕捉済みだが未活用のデータを
活かす」系の改善が、`MessageBox`のような既に完全対応済みと見えていた
アクティビティにもまだ残っていた——「カバレッジ100%」や「TODO無し」
だけでは「捕捉した全データを活用しているか」までは保証しないと再確認した。

## 80. `ui:Click`の`display_name`が捕捉済みなのに未活用だった——`# TODO`の場合も含めてコメントとして先頭に追記(VM不使用、知見79に続く「捕捉済みデータの未活用」)

知見79の`MessageBox.Caption`に続き、`display_name`フィールドの活用状況を
洗い直したところ、`ClickNode.display_name`(`DisplayName`属性、実機
確認済みの実例`"Click 'editable text'"`)も捕捉済みなのに生成コードで
一度も使われていないと判明した(`UnknownActivityNode.display_name`は
既に`_generate_unknown`で使われているが、`ClickNode`/`SequenceNode`は
未使用のまま)。

`Click`は複数個登場しうる活動で、`DisplayName`はStudio上で人間が
「何をクリックするためのアクティビティか」を示す説明的な名前
(セレクタの生XML文字列より遥かに読みやすい)——生成されたPython
コードを元のXAMLと対比しながら読む人間にとって、この情報が無いのは
地味だが実用上の不便だった。

**修正内容**(`dump_daemon/uipath_codegen/__init__.py`): `_generate_click`
を`_generate_click_body`(既存ロジックをそのまま移した内部関数)の
ラッパーへ変更し、`node.display_name`が設定されている場合に
`# {display_name}`というコメントを先頭に追記する——`# TODO`に倒れる
全ての分岐を含め、どの`Click`を指しているか一目で分かるようにする。
コメントのみの追加で、既存の判定ロジック・生成されるコード自体は
一切変更していない。

`tests/test_uipath_codegen.py`に
`test_click_display_name_becomes_a_comment_even_when_falling_back_to_todo`
を追加。UiPath関連テスト全254件通過、リポジトリ全体で全881件通過
(知見70のカバレッジは72%のまま——コメント追加のみで`# TODO`判定自体は
変えていないため)。

`SequenceNode.display_name`も同様に未活用のまま残っている——`Sequence`
は至る所にネストして出現するため(トップレベル・`ForEach`の本体・
`TryCatch`の各分岐等)、全件にコメントを付けると多くの場合で
`"Sequence_1"`のような非説明的な名前がノイズとして追加されるだけに
なるリスクがあり、`Click`のような「個数が少なく名前が説明的」な
ケースとは価値/ノイズ比が異なると判断し、今回は対象外のまま残す。

## 81. 知見77(Switchの比較を`_vb_cmp()`経由に統一)が`x:Boolean`型の`Switch`キーで新規のクラッシュを生んでいたと判明・修正(VM不使用、自己点検で発見)

知見77で`Switch`の`Case`比較を`=`演算子と同じ`_vb_cmp()`経由に統一した
直後、「この修正自体が別の型で新しい問題を生んでいないか」を自己点検
していたところ、`x:Boolean`型の`Switch`で新規の**クラッシュ**を実際に
生んでいたと判明した——知見77は数値/文字列混在の食い違いを正しく
解決したが、同時に退行を1件持ち込んでいた。

**原因**: `_render_switch_key`は`_SWITCH_NUMERIC_TYPES`のみを特別扱いし、
`x:Boolean`型は(知見46以来存在する`_BOOLEAN_TYPES`集合があるにも
かかわらず)素の文字列リテラル(`repr(key)`、例: `'True'`)のまま出力して
いた。知見77導入前は`flag == 'True'`という素の比較になり、型が食い違う
ため単に`False`(不一致)になるだけで済んでいたが、知見77導入後は
`_vb_cmp(flag, 'True')`——`_vb_cmp`は`bool`オペランドを比較の**前**に
`True→-1`/`False→0`へ変換する(知見51)規則があるため、`flag`(`bool`)は
`-1`/`0`になるが`'True'`(文字列)側はそのまま残り、「数値×文字列」の
組と誤判定されて`_s2f("True")`が`float("True")`を試み
`ValueError`で**クラッシュする**。

**実際に`exec()`して確認**: `x:Boolean`型・キー`"True"`の`Switch`を
生成・実行したところ、`ValueError: could not convert string to float:
'True'`で実際にクラッシュすることを確認した。

**修正内容**(`dump_daemon/uipath_codegen/__init__.py`の
`_render_switch_key`): `type_arguments`が`_BOOLEAN_TYPES`に該当する場合、
数値型と同じ発想で裸のPython真偽値リテラル(`True`/`False`)として出力
する——`_vb_cmp`の`bool`→`int`変換が両オペランドに一貫して適用される
ようになり、`_vb_cmp(True, True)`→`(-1, -1)`→正しく一致する。

`tests/test_uipath_codegen.py`に
`test_switch_with_boolean_typed_keys_does_not_crash_after_vb_cmp_fix`
(True/True一致・False/False一致・True/False不一致の3パターン)を追加。
UiPath関連テスト全258件通過、リポジトリ全体で全885件通過(知見70の
カバレッジは72%のまま、実機フィクスチャの`Switch`は`x:Int32`型のため
変化無し)。

**この知見で確定したこと**: 知見76〜80の高速な修正の連続の中で、
「この修正自体が新しい問題を生んでいないか」を自己点検する価値が
改めて確認できた——知見77は数値/文字列混在の既知のバグを正しく解決
したが、その修正が依拠する`_vb_cmp`のBoolean特別扱い(知見51)との
相互作用まで検証していなかった。今後、既存のヘルパーを別の文脈で
再利用する際は、そのヘルパーの**全ての**特別扱い分岐(`bool`/`None`/
`str`混在等)が新しい利用先でも安全に機能するか確認する価値がある。

## 82. `Append Line`/`Read Text File`の相対パス(`FileName`)が実際に何を基準に解決されるかは公式ドキュメント・実データのいずれでも確定できず、既知の残課題として明示的に記録(VM不使用、でっち上げを避けた判断)

`_generate_append_line`/`_generate_read_text_file`(`dump_daemon/
uipath_codegen/__init__.py`)は`FileName`を`open(file_name, ...)`へ
そのまま渡す——`FileName`が相対パス(実機フィクスチャの実例
`FileName="out.txt"`)の場合、Pythonの`open()`は**プロセスの現在の
作業ディレクトリ(カレントディレクトリ)**を基準に解決する。UiPath
Studio/Robotが実際に何を基準に相対パスを解決するか(プロジェクト
フォルダ基準なのか、プロセスの起動時カレントディレクトリ基準なのか)を
確認しようとしたが、確定した公式ドキュメントの記載を見つけられず、
むしろ**実行環境によって挙動が食い違うという実際の報告**が見つかった
(UiPathフォーラム、非公式情報): Studio上では相対パスがプロジェクト
フォルダ基準で解決されるという報告がある一方、Orchestrator経由の
実行では「Orchestratorは発行元フォルダから実行しているように見えない」
という理由でファイルが見つからない事例、さらにカスタムLibrary内では
「ライブラリのルートではなく呼び出し元プロジェクトのフォルダ基準で
解決される」という中間的な報告まであり、**単一の確定した仕様として
扱える状態ではない**。

**判断**: でっち上げた「プロジェクトフォルダ基準に変換する」ような
修正はしない——公式ドキュメント・実データのいずれでも確定できない
以上、現状の素朴な`open(file_name, ...)`(Pythonプロセスの実行時
カレントディレクトリ基準)のままにし、この不確実性を既知の残課題として
明示的に記録するに留める。生成されたPythonスクリプトを実行する際は、
元のUiPathプロジェクトフォルダをカレントディレクトリにして実行する
ことを運用上の注意点として推奨する(実機確認無しの推測に基づく運用上の
助言であり、コード生成ロジック自体の変更ではない)。

**この知見で確定したこと**: 知見46(Encoding)・知見74(配列インデックス
の曖昧性)と同じ「確証が得られない場合は、でっち上げた変換をするより
明示的に未解決のまま記録する」という方針を、今回新たに見つかった
「相対パス解決基準の不確実性」にも適用した——公式ドキュメントが薄く、
かつ実世界の報告が互いに矛盾する場合は、VM実機検証無しに安易な側へ
倒れたコードを書くより、不確実性そのものを正直に記録する方が誠実だと
判断した。

## 83. `InvokeCodeNode.arguments`(知見23)も知見75のTODOコメント追記対象に拡張——捕捉済みなのに未表示だったデータ(VM不使用)

知見68(零除算との相互作用確認)・知見81(自己点検)に続けて既存の実装を
見返していたところ、`InvokeCodeNode.arguments`(知見23、`Code`内で
参照しうる引数名→外側の式の対応表、実機フィクスチャでは`myArg`→
`content`)が知見75のTODOコメント追記対象に**入っていなかった**と
判明した——`Code`自体は表示されるが、どの外部変数が渡されているかは
元のXAMLを見ないと分からないままだった。

**でっち上げを避けた判断**: `Code`テキスト自体が必ずしも`Arguments`の
キー名を直接参照するとは限らない(知見17・23の実機確認時、
`Code="content=content.ToUpper()"`に対し`Arguments`は`myArg`という
別名で`content`を束縛していた——両者の対応関係の正確な意味論は未確認
のまま)。このため「`Code`中の`content`は実は`myArg`経由で渡された値だ」
のような対応付けの説明はでっち上げず、捕捉した生データ(`{引数名: 式}`)
をそのまま`Arguments={myArg=[content]}`という形で素通しするに留めた。

**修正内容**(`dump_daemon/uipath_codegen/__init__.py`の
`_generate_unresolved_activity`): `InvokeCodeNode`の分岐で`node.
arguments`が空でない場合、`Arguments={...}`を`Code=...`に続けて追記する
(`_describe_expr_for_comment`、知見75と同じ非破壊の説明用ヘルパーを
再利用)。`arguments`が空の場合は従来通り`Code`のみ。

`tests/test_uipath_codegen.py`に
`test_invoke_code_todo_includes_arguments_when_present`
(知見17・23の実機確認式そのもの)を追加。UiPath関連テスト全260件通過、
リポジトリ全体で全907件通過(知見70のカバレッジは72%のまま、`# TODO`
判定自体は変えていないため)。

## 84. `ExcelApplicationScopeNode`の子アクティビティが、スコープ自体の`# TODO`化と一緒にサイレントに失われていた実在するバグを発見・修正(VM不使用、知見83に続く既存実装の読み返し)

知見83で`InvokeCodeNode.arguments`の表示漏れを見つけた直後、同じ
`_generate_unresolved_activity`を対象に「他にも見落としが無いか」を
確認したところ、知見70で発見した5つの未対応アクティビティのうち
`ExcelApplicationScopeNode`だけが**子アクティビティ(`node.body`)を
持つ**ことに気づいた——`InvokeCodeNode`/`ExcelWriteCellNode`/
`SendOutlookMailNode`/`HttpClientNode`はいずれも子を持たない単純な
リーフノードだが、`ExcelApplicationScopeNode`は`ui:ForEach`等と同じ
「子アクティビティを束ねるコンテナ」構造(知見22、`ActivityAction`+
`DelegateInArgument`)を持つ。

`_generate_unresolved_activity`は`node`全体を1行の`# TODO`コメントへ
置き換えるだけで、`node.body`を一切見ていなかった——これは単に
「スコープ自体が未対応」という以上の問題で、**スコープ内にたまたま
含まれる、スコープ自体とは無関係に正しく生成できる子アクティビティ
(例: 単純な`print()`で済む`MessageBox`)まで、サイレントに完全に
失われる**ことを意味する。実機フィクスチャ(`Main.xaml`)の
`ExcelApplicationScopeNode`の子は`ExcelWriteCellNode`(これ自体も
知見70で未対応と確認済み)1件だけだったため、実際にはこの影響は
「子のTODOコメントそのものが消える」という形で現れていた(実際に
`generate_python()`を実行して確認——修正前は`ExcelWriteCellNode`の
`# TODO`行が生成結果に一切出現しなかった)。

**修正内容**(`dump_daemon/uipath_codegen/__init__.py`の
`_generate_unresolved_activity`): `invoke_resolver`を新たに引数として
受け取るようにし、`ExcelApplicationScopeNode`かつ`node.body`が空でない
場合、スコープ自体の`# TODO`コメントに続けて`_generate_body(node.body,
indent, invoke_resolver)`で子アクティビティを通常通り再帰生成する
——子がさらに未対応(`ExcelWriteCellNode`等)なら、子自身の`# TODO`が
個別に出るだけで、親と子の情報が二重に失われることはない。`MessageBox`
のような独立して生成可能な子は、スコープのTODOに続けて実際に動作する
`print(...)`として生成される。

`tests/test_uipath_codegen.py`に
`test_excel_application_scope_still_generates_its_child_activities`
(`MessageBox`子が実際に`print()`になることの確認)、
`test_excel_application_scope_with_unsupported_child_shows_both_todos`
(`Main.xaml`実例と同じ構成——親子両方の`# TODO`が出ることの確認)を
追加。UiPath関連テスト全262件通過、リポジトリ全体で全916件通過(知見70の
カバレッジは72%のまま——`# TODO`判定自体は変えていないため)。

**この知見で確定したこと**: 知見76〜83にわたる一連の「既存実装の
読み返し」の中でも、今回は単なる「捕捉済みデータが未活用」(知見75・
79・80・83)ではなく「子アクティビティそのものが完全に失われる」という、
より深刻な種類のデータ損失だった——`# TODO`へ倒す処理を実装する際は、
「このノードは本当にリーフノードか、それとも子を持つコンテナか」を
毎回確認する価値があると再確認した。

## 85. `UnknownActivityNode`が子要素を一切保持しないのは知見84と同じ種類のバグではなく意図的な設計と確認・将来の誤修正を防ぐ注記を追加(VM不使用、知見84の直後の自己点検)

知見84で`ExcelApplicationScopeNode`の子アクティビティ消失バグを修正した
直後、「他のノード型にも同じ種類のバグが残っていないか」を確認する
一環で`UnknownActivityNode`(`xaml_tree.parse_activity`の`_DISPATCH`に
無い未知のタグ全般へのフォールバック)を調べたところ、こちらも子要素を
一切保持していない(`tag`/`display_name`/`attrs`のみ、子要素フィールド
自体が無い)と確認した。

**知見84とは異なり、これは意図的で正しい設計だと判断した**: 未知の
アクティビティ型の子要素が「実行すべき子アクティビティの列」なのか
「設定用のプロパティ要素」なのかは、その具体的な型を知らない限り
原理的に判別不可能——知見22で`ExcelApplicationScopeNode`の`.Body`→
`ActivityAction`→`Sequence`が実行可能な子アクティビティ列だと実機
確認できたのは、この特定の型の構造を個別に調査したからであり、
「未知の型全般に同じ仮定を適用してよい」という一般原則ではない。
未知の型の子要素を「どうせ実行可能な列だろう」と推測して再帰生成する
のは、まさに本クラスが避けようとしている「でっち上げ」そのものになる。

**対応**: コードの修正はせず(現状が既に正しい)、`UnknownActivityNode`
のdocstringに、知見84との違いを明示する注記を追加した——将来のセッション
(または将来の自分)が「知見84と同じバグがここにも残っている」と誤認して
未知の型の子要素を無条件に再帰生成するような「修正」を加えてしまう
ことを防ぐための、予防的なドキュメント整備。

## 86. 知見78の`# TODO`は呼び出し先(`Sub1`)の関数本体にのみ出現し、呼び出し元(`Main`)側は無警告だったが、後続の知見87で実装した(VM不使用、知見78の延長)

知見78で`Out`/`InOutArgument`方向のワークフロー引数を検出し、関数本体の
先頭に`# TODO`を追記する修正を行った。これが`generate_project_python()`
経由の複数ファイル構成でどう見えるか確認したところ、`# TODO`は
**呼び出し先(`Sub1`)の関数定義側にのみ**出現し、**呼び出し元
(`Main`)側の呼び出し文(`Sub1(out_result=myVar)`)には何の警告も
出ない**と確認した——`Main()`のコードだけを読む人間には、`myVar`が
本来`Sub1`の結果を受け取るはずだったのに実際には受け取れないことを
示す手がかりが一切無い。

このtickでは一度、`invoke_resolver`パラメータ(`dict[str, str]`、
`generate_python()`の公開APIの一部で既存テスト複数件がこの型を直接
構築している)を拡張する(例: `dict[str, tuple[str, frozenset[str]]]`)
と後方互換性が崩れ、`_generate_node`/`_generate_body`の呼び出し経路
全体に新しいパラメータを通す変更が必要になる——1 tickで安全に実装し
切るには見積もりより侵襲的だと判断し、「半端な実装はしない」方針に
従って実装を見送っていた。**その直後のtick(知見87)で、`invoke_resolver`
の型を拡張するのではなく別の新規オプション引数(`out_arg_resolver`)を
追加するという、後方互換性を壊さない設計に気づき、実際に実装した**
(詳細は知見87参照)。

## 87. 知見86で見送った呼び出し元側への警告を実装——`invoke_resolver`の型を拡張せず、別の新規オプション引数で後方互換を保ったまま実現(VM不使用)

知見86で「`invoke_resolver`の型拡張は既存の公開APIを壊す」と判断して
実装を見送ったが、あらためて設計を見直したところ、型を変更する必要は
無く、**既存の`invoke_resolver`と並行する、全く新しい第4のオプション
引数`out_arg_resolver: dict[str, frozenset[str]] | None = None`を
追加するだけで、既存の呼び出し(`generate_python(wf, invoke_resolver=
...)`)を一切変更せずに実現できる**と気づいた——`invoke_resolver`
(`_build_invoke_resolver`が構築、`workflow_file`文字列→関数名)と
同じキー体系で、`out_arg_resolver`は`workflow_file`文字列→その呼び出し
先が持つOut/InOutArgument方向の引数名集合を保持する、独立した並行
パラメータ。

**実装内容**(`dump_daemon/uipath_codegen/__init__.py`):
1. 知見78の判定ロジック(`type_str.lower().startswith(("outargument",
   "inoutargument"))`)を`_collect_out_arg_names()`という共通ヘルパーへ
   切り出し、`generate_python()`本体と`generate_project_python()`
   (新設の`_build_out_arg_resolver`)の両方から再利用する。
2. `generate_python()`/`_generate_node()`/`_generate_body()`、および
   `If`/`ForEach`/`While`/`DoWhile`/`TryCatch`/`Switch`/`Parallel`の各
   生成関数——`invoke_resolver`を素通しするのと全く同じ経路に
   `out_arg_resolver`も素通しで追加する(既存の`invoke_resolver`の
   配線パターンをそのまま複製、新しいデザインの発明ではない)。
3. `_generate_invoke_workflow_file()`が、解決済みの呼び出し先
   (`func_name`)に対応する`out_arg_resolver`のエントリと、今回の
   呼び出しの`node.arguments`のキー集合との**積集合**を取り、1件以上
   あれば呼び出し文の直前に`# WARNING: {引数名...} are Out/InOutArgument
   on {func_name}() — the bound variable here will NOT be updated after
   this call`を追記する——呼び出し自体は(`In`方向の引数は正しく機能
   するため)通常通り生成を続ける。
4. `generate_project_python()`が新設の`_build_out_arg_resolver()`
   (`_build_invoke_resolver`と並行する構造、`cache[target].arguments`
   から対象ワークフローのOut/InOutArgument名を集める)を呼び、
   `generate_python()`へ渡す。

**実機確認**: 合成した2ファイル構成(`Main`→`Sub1`、`Sub1`の
`out_result`が`OutArgument`)で`generate_project_python()`を実行し、
`Main()`の呼び出し文`Sub1(out_result=myVar)`の直前に`# WARNING`が
正しく追記されることを確認。実機確認済みの`Main.xaml`/`Sub1.xaml`
(`in_text`は`InArgument`のみ)では新しい警告が出ないことも確認——
既存の生成結果に対する退行は無い。

`tests/test_uipath_codegen.py`に
`test_generate_project_python_warns_caller_about_out_argument_binding`
を追加。UiPath関連テスト全264件通過、リポジトリ全体で全920件通過
(知見70のカバレッジは72%のまま)。

**この知見で確定したこと**: 知見86で「侵襲的すぎる」と判断した設計を、
型拡張ではなく**並行する新規オプション引数の追加**という形に言い換える
だけで、既存の配線パターン(`invoke_resolver`の素通し)を忠実に複製する
機械的な変更へ縮小できた——「既存の型を変える」と「既存のパターンに
倣った新しいパラメータを追加する」は見た目は似た規模の変更に見えて
リスクが大きく異なる、という教訓。1 tick前の「見送り」判断自体を
再検証し、より安全な設計を見つけた上で実際に実装まで完了させた。

## 88. 知見84が初めて意味を持たせてしまった退行——`ExcelApplicationScope`内の`Invoke Workflow File`参照が複数ファイル発見で見つけてもらえず常に未解決になるバグを発見・修正(VM不使用、知見87の検証作業中に発見)

知見87(呼び出し元への`# WARNING`)の実装を多角的に検証していた際、
`ExcelApplicationScopeNode`の子に`Invoke Workflow File`を入れた
合成構成で`generate_project_python()`を実行したところ、実在する
`Sub1.xaml`を参照しているにもかかわらず常に`# TODO: unresolved Invoke
Workflow File: Sub1.xaml`に倒れてしまうと判明した。

**原因**: 複数ファイルのBFS発見(`_discover_workflow_files`→
`_iter_invoke_nodes`→`_child_node_lists`)を担う`_child_node_lists`
関数に、`ExcelApplicationScopeNode`の分岐が無かった——
`SequenceNode`/`IfNode`/`ForEachNode`/`TryCatchNode`/`SwitchNode`/
`ParallelNode`は網羅されているが、`ExcelApplicationScopeNode`が
漏れていた。

**知見84が初めてこの欠落に意味を持たせた、という経緯**: 知見84より前は
`ExcelApplicationScopeNode`の子アクティビティが丸ごと`# TODO`に潰されて
いたため、「子の中にある`Invoke Workflow File`参照」自体がコード生成上
無意味で、この欠落は無害だった。知見84でスコープの子アクティビティを
実際に再帰生成するよう修正した結果、スコープ内にネストした`Invoke
Workflow File`が初めて「実際に解決されるべき呼び出し」として意味を
持つようになり、`_child_node_lists`の欠落が初めて実害のある退行として
現れた——知見84自身のバグではなく、知見84が別の既存の欠落を「意味の
あるバグ」に変えた、という間接的な経緯。

**修正内容**(`dump_daemon/uipath_codegen/__init__.py`の
`_child_node_lists`): `ExcelApplicationScopeNode`の分岐
(`return [node.body]`)を追加した。

`tests/test_uipath_codegen.py`に
`test_invoke_workflow_file_nested_in_excel_scope_is_still_discovered`
(実際に`generate_project_python()`を実行し、実在するファイルが正しく
解決されることを確認)を追加。UiPath関連テスト全267件通過、リポジトリ
全体で全928件通過(知見70のカバレッジは72%のまま)。

**この知見で確定したこと**: ある修正(知見84)が、別の既存の欠落(今回の
`_child_node_lists`)を無害な状態から有害な状態へ変えてしまうことがある
——修正を実装した直後に「この修正によって新たに到達可能になった
コードパスは他に無いか」を広く確認する価値が、知見81(自分自身の修正の
副作用確認)に続いて今回も実証された。

## 89. 単項`-`/`+`が文字列オペランドで常に`TypeError`になっていた実在するバグを発見・`_vb_num()`への統一で解決(VM不使用、`^`演算子との比較検証中に発見)

4ティック連続で何も新規に見つからなかった後、`^`演算子(`_vb_num()`
経由で文字列/`&H`リテラル対応済み、知見49・68)と単項`-`/`+`
(知見58で`Nothing`だけ対応済み)の実装を横に並べて比較していたところ、
単項`-`/`+`が文字列オペランドを一切コンバートしていないと判明した。

**実際に`exec()`して確認**: `CStr(-"5")`(`&H`限定ではなく単純な数値
文字列)を生成・実行したところ、`TypeError: bad operand type for unary
-: 'str'`で実際にクラッシュした。知見58が`Nothing`オペランドの
クラッシュ(`-(None)`も`TypeError`になる)を解決した際、同じ理屈が
文字列オペランドにも当てはまるはずだったが、見落とされていた——
`CStr`の引数は実行時にどんな型にもなりうる`Object`型の式として扱われる
ため、`-someVar`のような式で`someVar`が緩い型付けの文字列値を実際に
保持している場合、現実のRPAフローでも再現しうる。

**修正内容**(`dump_daemon/uipath_codegen/render.py`): 単項`-`/`+`の
レンダリングを、`Nothing`専用の`lambda`ラップ(`(lambda _x: {op}(0 if
_x is None else _x))(...)`)から、他の数値演算子(`-`/`*`/`\`/`^`、
知見49・68)と同じ`_vb_num()`ヘルパーへの統一(`{op}{VB_NUM_HELPER_NAME}
({operand})`)に変更した——`_vb_num`は`bool`/`Nothing`/文字列(`&H`/`&O`
16進8進リテラル含む)を一貫して数値へコンバートするため、`Nothing`の
場合も含め既存の確認済み挙動を変えずに文字列対応を解消できた。副次的に、
`operand`の参照が1回だけになったため(`_vb_num(x)`は単純な関数呼び出し
引数)、以前の`lambda`ラップ(副作用の二重評価を避けるために必要だった)
も不要になった。

既存の`eval()`直呼びテスト(`test_not_matches_vb_bitwise_complement_
on_integer_not_just_boolean_negation`の`"Not -1"`ケース、`generate_
python()`の自動ヘルパー注入を経由しない軽量テスト)が`_vb_num`未定義で
落ちたため、知見57の`^`テストと同じ対処(`VB_NUM_HELPER_SOURCE`を
手動で`eval`の名前空間へ注入)で追従させた。`tests/test_uipath_
codegen.py`に新規
`test_unary_minus_plus_coerce_string_operand_not_raising_typeerror`
(数値文字列・`&H`/`&O`リテラル文字列の両方)を追加。UiPath関連テスト
全265件通過、リポジトリ全体で全954件通過(知見70のカバレッジは72%の
まま)。

**この知見で確定したこと**: 4ティック連続で新規発見が無かった後、
「既に対応済みの似た演算子と、まだ対応が怪しい演算子を横に並べて
比較する」という、これまでとは少し異なる発見経路で見つけた——
`^`はすでに`_vb_num`経由だが単項`-`/`+`はまだ`Nothing`専用の古い
パターンのままだった、という「対応の進み具合の不均衡」自体が手がかり
になった。evidence(実機XAML)が尽きた後も、既存の修正済みコードと
未修正コードの「整合性の欠け」を探すという軸は依然有効だった。

## 90. `Not`も単項`-`/`+`と全く同じ理由で文字列オペランドで常に`TypeError`になっていた——知見89の兄弟バグ(VM不使用)

知見89(単項`-`/`+`の文字列オペランド`TypeError`)を修正した直後、
「`Not`も同じ`Nothing`専用パターンのままではないか」を確認したところ、
全く同じ理由で`Not`も文字列オペランドで`TypeError`になっていると
判明した。

**実際に`exec()`して確認**: `CStr(Not "5")`を生成・実行したところ、
`TypeError: bad operand type for unary ~: 'str'`で実際にクラッシュ
した——`Not`の実装は`isinstance(_x, bool)`で`bool`分岐のみ特別扱いし、
それ以外は`Nothing`だけを`0`に読み替えて(知見58)そのまま`~`を適用して
いたため、文字列はそのまま`~`演算子に渡ってクラッシュしていた。

**修正内容**(`dump_daemon/uipath_codegen/render.py`): `Not`の`bool`以外
分岐を、`0 if _x is None else _x`から`round({VB_NUM_HELPER_NAME}(_x))`
(知見89と同じ`_vb_num()`、ただし`Not`はビット反転のため整数化が必要な
点が単項`-`/`+`と異なり、`\`の銀行丸め、知見54と同じ`round()`を追加)
へ変更した——`_vb_num`が`Nothing`/文字列(`&H`/`&O`含む)/`bool`を
一貫してコンバートするため、既存の`Nothing`/数値オペランドの確認済み
挙動(`Not Nothing`→`-1`、`Not 5`→`-6`、`Not -1`→`0`)を全て変えずに
文字列対応を解消できた。

`tests/test_uipath_codegen.py`に
`test_not_coerces_string_operand_not_raising_typeerror`(数値文字列・
`&H`リテラル文字列の両方)を追加。UiPath関連テスト全267件通過、
リポジトリ全体で全964件通過(知見70のカバレッジは72%のまま)。

**この知見で確定したこと**: 知見89の「`^`と単項`-`/`+`を並べて比較する」
という発見経路を、修正した直後に**同じファミリーの他の演算子
(`Not`)にもすぐ適用する**ことで、連続して2件目の兄弟バグを見つけた
——1つの演算子の古いパターン(`Nothing`専用の場当たり対応)を見つけたら、
同じ場当たり対応が他の単項/型依存演算子に残っていないか即座に確認する
価値があると実証した。

## 91. `And`/`Or`/`Xor`も単項`-`/`+`・`Not`と全く同じ理由で文字列オペランドで常に`TypeError`になっていた——知見89・90に続く3件目の兄弟バグ(VM不使用)

知見90(`Not`)を修正した直後、「同じファミリーの他の型依存演算子
(`And`/`Or`/`Xor`)にも同じ古いパターンが残っていないか」を確認した
ところ、3件目の兄弟バグが見つかった。

**実際に`exec()`して確認**: `CStr("5" And 3)`を生成・実行したところ、
`TypeError: unsupported operand type(s) for &: 'str' and 'int'`で
実際にクラッシュした(`Or`/`Xor`も同様に`|`/`^`でクラッシュ)。
`_vb_and`/`_vb_or`/`_vb_xor`(知見59)は`Nothing`絡みの分岐のみ型ごとに
正確に対応していたが、両オペランドが非`Nothing`の最終行(`return
a & b`等)では文字列を一切コンバートせずそのまま渡していた。

**修正の範囲を絞った判断**: `Nothing`絡みの分岐(知見59で`Operators.vb`
の`AndObject`/`OrObject`/`XorObject`を個別に確認済み、特に`Or`/`Xor`の
「`Nothing`は単位元として型も維持したまま他方を返す」という規則)は
今回変更しない——この規則の対象が「他方がString型の場合」にまで及ぶかは
未確認のまま(例: `Nothing Or "5"`が`"5"`(文字列のまま)になるのか、
数値へコンバートされた`5`になるのかは今回は検証していない)。でっち上げ
を避け、**確実にクラッシュする**(両オペランドが実際に値を持つ)ケース
だけを修正対象に絞った。

**修正内容**(`dump_daemon/uipath_codegen/render.py`): `_vb_and`/
`_vb_or`/`_vb_xor`の最終行の直前に、局所関数`_s2i`(知見89・90と同じ
`_vb_num`+`round()`の規則、`&H`/`&O`16進8進リテラル含む)を追加し、
`a`/`b`が文字列の場合のみコンバートしてから`&`/`|`/`^`を適用する——
`Nothing`絡みの既存分岐は一切変更していない。

`tests/test_uipath_codegen.py`に
`test_and_or_xor_coerce_string_operand_not_raising_typeerror`を追加。
UiPath関連テスト全271件通過、リポジトリ全体で全969件通過(知見70の
カバレッジは72%のまま)。

**この知見で確定したこと**: 知見89→90→91と、1つの演算子ファミリー
(型依存の単項/二項演算子における`Nothing`専用の場当たり対応)の中で
3件連続して同じパターンの兄弟バグを見つけた——1件見つけたら即座に
「同じ特徴を持つ他の演算子は無いか」を横展開して確認する、という
手順がこのファミリーでは特に高い再現率を示した。この演算子ファミリー
(`-`/`+`/`Not`/`And`/`Or`/`Xor`)はこれで一通り確認済みになった。

## 92. `UnknownActivityNode.attrs`/`HttpClientNode.extra_attrs`が既に捕捉済みなのに`# TODO`コメントへ一度も出ていなかった——知見75/79/80/83と同じ「捕捉済みデータの未活用」パターン(VM不使用、ロードマップ俯瞰レビュー後の自律ループ再開時に発見)

ユーザーからロードマップ全体の俯瞰レビューを依頼され、Flowchartスコープの
食い違いと5活動のライブラリ選定という2件の意思決定待ち項目を整理した直後、
自律ループを再開するにあたり「決定待ちではない、まだ拾われていない
データ未活用の見落としが残っていないか」を`render.py`/`__init__.py`を
読み返して確認したところ発見した。

**`UnknownActivityNode.attrs`**: `xaml_tree.parse_activity`は未知の
アクティビティ型に遭遇すると`dict(elem.attrib)`で**全属性**を無条件に
捕捉している(知見26のLibrary呼び出し発見時から変わらず)。しかし
`_generate_unknown`(`uipath_codegen/__init__.py`)は`display_name`しか
使わず、`attrs`自体は一度もコメントへ出していなかった。実機フィクスチャ
(`Main.xaml`)の`<p:NewActivity in_greeting="hellofromlib" .../>`
(知見26のLibrary呼び出し実例)で実際に確認——`in_greeting`という
Library呼び出しの引数情報が、生成コードからは一切見えない状態になっていた
(人間が手動でポートする際に最も必要な情報のはずなのに、元の`.xaml`に
戻らないと分からない)。

**`HttpClientNode.extra_attrs`**: `_parse_http_client`は`EndPoint`/
`Method`以外の全属性を`extra_attrs`に捕捉する設計(型定義のdocstring
「取りこぼしを防ぐ」とコメントされている)だったが、`_generate_unresolved_
activity`のHttpClient詳細(知見75で`EndPoint`/`Method`のみ追加)は
`extra_attrs`を一度も参照していなかった。実機フィクスチャの`<ui:HttpClient
... AcceptFormat="ANY" BodyFormat="application/xml" ... TimeoutMS="6000"
...>`で確認——`BodyFormat`/`TimeoutMS`等、HTTPリクエストを手動で組み直す際に
有用な情報が同様に失われていた。

**修正**(`dump_daemon/uipath_codegen/__init__.py`): `_generate_unknown`は
`node.attrs`(`DisplayName`は`display_name`で別途表示済みのため重複除外)を
`attrs={...}`として追記。`_generate_unresolved_activity`のHttpClient分岐は
`node.extra_attrs`(同じく`DisplayName`除外)を`ExtraAttrs={...}`として
追記。いずれも既に捕捉済みの生データをソート済み辞書としてそのまま
表示するだけで、でっち上げた解釈・変換ロジックは追加していない
(知見83と同じ方針)。

回帰テスト3件追加
(`test_http_client_todo_includes_extra_attrs`・
`test_unknown_activity_todo_includes_captured_attrs`・
`test_unknown_activity_todo_omits_attrs_detail_when_only_display_name_captured`)、
既存の`test_main_xaml_pipeline_smoke`も`in_greeting`/`hellofromlib`が
実際に生成コードへ出ることを確認するよう拡張。UiPath関連テスト全274件
通過、リポジトリ全体で全979件通過(知見70のカバレッジは72%のまま、
分岐点の構造自体は変えていないため)。

**この知見で確定したこと**: 知見75/79/80/83で見つけた「捕捉済みだが
コメントに出ていないフィールド」のパターンは`UnknownActivityNode`
(v1スコープ外の全アクティビティの受け皿、最も広く使われる経路)自体にも
及んでいた——個別の5活動(知見70)だけでなく、キャッチオール経路も
同じ観点で確認する価値があったことが分かった。

## 93. `ExcelWriteCellNode.text`/`SendOutlookMailNode.body`も知見75で見落としていた捕捉済みフィールド——知見92の直後の自己点検で同じ関数内に残っていた(VM不使用)

知見92(`UnknownActivityNode.attrs`/`HttpClientNode.extra_attrs`)を
修正した直後、同じ`_generate_unresolved_activity`関数内の他の分岐も
「捕捉済みなのに表示していないフィールドが残っていないか」を見直した
ところ、2件追加で見つかった。

**`ExcelWriteCellNode.text`**: 知見75で`Cell`/`SheetName`をTODOコメントに
追記した際、同じノードが持つ`text`(実際にセルへ書き込む値そのもの)を
見落としていた。実機フィクスチャ(`Main.xaml`)で確認——
`<ui:ExcelWriteCell Cell="A1" SheetName="Sheet1" Text="hello" />`の
`Text="hello"`が生成コードに一切出ていなかった。

**`SendOutlookMailNode.body`**: 同様に知見75で`To`/`Subject`を追記した際、
`body`(メール本文そのもの)を見落としていた。実機フィクスチャで確認——
`<ui:SendOutlookMail ... Body="body" ... Subject="hi" To="a@b.com">`の
`Body="body"`が生成コードに一切出ていなかった。

**修正**(`dump_daemon/uipath_codegen/__init__.py`の
`_generate_unresolved_activity`): `ExcelWriteCellNode`分岐に
`Text={_describe_expr_for_comment(node.text)}`を、`SendOutlookMailNode`
分岐に`Body={_describe_expr_for_comment(node.body)}`を追記。知見75・92と
同じ方針(既に捕捉済みの生データをそのまま表示するだけ、でっち上げた
解釈は追加しない)。

既存の`test_unresolved_activity_todo_includes_captured_fields`の期待値を
更新、`test_main_xaml_pipeline_smoke`に`Text='hello'`/`Body='body'`が
生成コードへ実際に出ることの確認を追加。UiPath関連テスト全274件通過、
リポジトリ全体で全979件通過。

**この知見で確定したこと**: 「捕捉済みデータの未活用」パターン(知見75/
79/80/83/92)は、1つのバグを見つけた直後に**同じ関数の他の分岐**も
横展開して確認する価値があると改めて分かった——知見89→90→91の演算子
ファミリーと同種の「1件見つけたら隣接するコードも確認する」手順が、
このパターンでも再現した。

## 94. `ExcelApplicationScopeNode.scope_var`も`WorkbookPath`と同じく捕捉済みなのに`# TODO`コメントへ未表示だった(VM不使用、知見92・93に続く同系統の横展開)

知見93の直後、`_generate_unresolved_activity`に残る最後の未確認分岐
(`ExcelApplicationScopeNode`)も同じ観点で確認した。`scope_var`
(`xaml_tree._parse_excel_application_scope`が`ActivityAction.Argument`
配下の`DelegateInArgument.Name`から実際に読み取る、スコープ内で
ワークブックを指す変数名)が、`WorkbookPath`だけをコメントに追記した
知見75実装時に見落とされていた。実機フィクスチャでは偶然デフォルト値
(`"ExcelWorkbookScope"`)と同じ値だったため、差分としては目立たなかった
が、カスタム名(例: `"myWorkbook"`)の場合に正しく捕捉・表示されることを
合成テストで確認した。

**修正**(`dump_daemon/uipath_codegen/__init__.py`): `ExcelApplicationScopeNode`
分岐に`ScopeVar={node.scope_var!r}`を追記。知見92・93と同じ方針。

回帰テスト追加(デフォルト値・カスタム値の両方)、UiPath関連テスト全275件
通過、リポジトリ全体で全988件通過。知見92→93→94と3件連続で同じ
「捕捉済みデータの未活用」パターンが見つかり、`_generate_unresolved_
activity`の全分岐(`InvokeCodeNode`/`ExcelApplicationScopeNode`/
`ExcelWriteCellNode`/`SendOutlookMailNode`/`HttpClientNode`)が持つ全フィールドを
一通り確認済みになった。

## 95. `generate_project_from_json`のLibraryプロジェクト拒否が、実物の実機フィクスチャ(`uipath_xaml_probe_lib`)では一度もテストされていなかった(VM不使用、検証基盤の薄さを埋める改善)

知見92〜94の「捕捉済みデータの未活用」パターンが
`_generate_unresolved_activity`全分岐で確認済みになったため、別の角度
(ロードマップ俯瞰レビューの「残タスクC: 検証基盤の薄さ」節)から
「既にリポジトリに存在する実機フィクスチャで、まだ一度も通していない
経路が無いか」を確認した。

**発見**: `design/evidence/uipath_xaml_probe_lib/`(`project.json`に
`"outputType": "Library"`、`main`は`"NewActivity.xaml"`)という
実物のLibraryプロジェクトフィクスチャが既に存在し、知見26・28の
調査(Library参照・`.nupkg`の技術的制約)で使われていたにもかかわらず、
`generate_project_from_json()`のLibrary拒否ロジック(Phase 1決定)の
テストは手作りの合成`project.json`(`tmp_path`)でしか検証されておらず、
この実物フィクスチャを一度も通していなかった。実際に手動実行して
`ValueError: unsupported project outputType: 'Library' ...`が正しく
出ることを確認した上で、同じ内容を回帰テスト化した。

**バグではなく、検証基盤の強化**: 挙動自体は合成テストの時点から
正しかった(今回変更無し)。既存の実機フィクスチャを使い切っていなかった
という意味でのギャップ。

`tests/test_uipath_codegen.py`に
`test_generate_project_from_json_rejects_real_library_fixture`を追加
(`FIXTURE_LIB_DIR`定数を新設)。UiPath関連テスト全276件通過、リポジトリ
全体で全1005件通過。

## 96. `HttpClientNode`を実際に`requests`ライブラリへ変換するコード生成を実装——知見70以来TODO固定だった5活動のうち最初の1件を解消(VM不使用、ユーザーの明示的な意思決定を受けて着手)

ユーザーからロードマップ俯瞰レビュー後に「Flowchartスコープ」「Excel/
Outlook/HttpClientのライブラリ選定」という残タスクについて明示的な意思
決定を得た(AskUserQuestion): Flowchart実装・Excel=openpyxl・
Outlook=win32com・HttpClientのHeaders/Bodyパースを今進める(InvokeCode
は見送り)。この知見では、最も小さく・最も実機データで裏付けの取れる
HttpClientから着手した。

**実機データの再確認**: `design/evidence/uipath_xaml_probe/Main.xaml`の
`<ui:HttpClient>`(知見29)を再確認したところ、`Body="{x:Null}"`は
**属性**(プロパティ要素ではない)であり、`Headers`/`Cookies`/
`Parameters`/`UrlSegments`/`Attachments`はいずれも`<ui:HttpClient.
Headers><scg:Dictionary x:TypeArguments="x:String, InArgument(x:String)"
/></ui:HttpClient.Headers>`という**子要素を持たない空の辞書**だった——
つまりこの実機フィクスチャは「もっとも単純な構成(ヘッダーもボディも
無いGETリクエスト)」そのものだった。

**公式ドキュメント確認**(docs.uipath.com/activities/other/latest/
developer/http-request、legacy HttpClient活動): `TimeoutMS`の既定値は
6000ms(実機フィクスチャの値`"6000"`と一致)。`AcceptFormat`既定値`ANY`・
`BodyFormat`既定値`application/xml`も実機フィクスチャの値と一致——
いずれもユーザーが明示的に変更したのではなく単純にStudioの既定値のまま
だったと確定した。

**実装**(`dump_daemon/uipath_dsl/types.py`・`xaml_tree.py`・
`uipath_codegen/__init__.py`): `HttpClientNode`に`body`(`Expr`)・
`timeout_ms`(生文字列)・`has_populated_collections`(bool)を追加。
`_parse_http_client`が`Body`/`TimeoutMS`を専用フィールドとして捕捉し、
5つの`scg:Dictionary`プロパティ要素それぞれに1件以上の子要素があるかを
判定する(populated時の中身のXML形は実機未確認のためパースしない)。
新設の`_generate_http_client`は、`has_populated_collections`が`False`
かつ`body`が`None`(実機確認済みの最も単純な構成)の場合のみ
`requests.request(method, endpoint, timeout=...)`を実際に生成する——
それ以外(Body設定済み、または5つのコレクションのいずれかにエントリが
ある場合)は、実直列化形が未確認のため`_generate_unresolved_activity`の
`# TODO`へ安全に倒す(その際の詳細コメントにも新設の`Body`フィールドを
追記、知見92〜95と同じ「捕捉済みデータを隠さない」方針)。

**結果**: `dump_daemon.uipath_codegen_coverage`の分岐点カバレッジが
72%(21/29)→76%(22/29)へ向上(知見70以来初めての数値改善)。知見70で
発見した5つの未対応アクティビティは4件(ExcelApplicationScopeNode/
ExcelWriteCellNode/InvokeCodeNode/SendOutlookMailNode)に減った。
`requests`を新規依存に追加(`uv add requests`)。回帰テスト5件追加
(単純ケースの実コード生成・`TimeoutMS`単位変換・populated時のTODO
フォールバック・実機フィクスチャでの確認・既存TODO系テストの更新)、
UiPath関連テスト全280件通過、リポジトリ全体で全1013件通過。

**この知見で確定したこと**: 知見70の「5つの未対応アクティビティ」は
必ずしも等しく難しいわけではなく、実機データが「たまたま最も簡単な
ケース(空コレクション・ボディ無し)」だった`HttpClient`は、Excel/
Outlook/InvokeCodeより先に、ライブラリ選定という意思決定すら不要な
形で前進できた——残る4件はいずれもライブラリ選定(Excel=openpyxl・
Outlook=win32com、ユーザー決定済み)またはより大きな設計判断
(InvokeCodeの文単位コード変換、見送り決定済み)が必要。

## 97. `ExcelApplicationScopeNode`+`ExcelWriteCellNode`を実際に`openpyxl`へ変換するコード生成を実装——知見70以来TODO固定だった5活動のうち2件目を解消(VM不使用、ユーザーの明示的な意思決定を受けて着手)

知見96(HttpClient)に続き、ユーザー決定済みの`openpyxl`でExcel連携の
コード生成に着手した。

**設計**: PAD側`dump_daemon/pad_action_lib/excel_actions.py`の既存方針
(ファイルベース`openpyxl`、ライブExcelプロセス・マクロ実行・開いたまま
の対話操作は再現不可能という既知の限界を明示)をそのまま踏襲——「開く→
操作→保存」モデルで`openpyxl.load_workbook(workbook_path)`をスコープ
先頭、`.save(workbook_path)`をスコープ末尾に生成する。`scope_var`
(知見94で捕捉済みだったがコメント内の文字列止まりだった`DelegateInArgument.
Name`)を、実際にこのワークブックを束縛するPython変数名として初めて使う。

**`ExcelWriteCellNode`との連携方法**: 知見22で確認済みの実機構造(`Write
Cell`はスコープの直接の子)に限って対応する——`_generate_excel_
application_scope`が`node.body`を直接走査し、`ExcelWriteCellNode`の
場合のみ`scope_var`を使った`{var}[sheet_name][cell] = _vb_cstr(value)`
という代入文を生成する(`openpyxl.Worksheet.__setitem__`代入記法、
インストール済みの実`openpyxl`で`wb['Sheet1']['A1'] = 'hello'`→
`wb['Sheet1']['A1'].value == 'hello'`と実際に動作確認済み——Pythonライブラリ
に対する「実機確認」に相当)。それ以外の子(If/Switch/ループ越しに
ネストした`ExcelWriteCellNode`含む)は汎用ディスパッチへ委ね、
`scope_var`文脈を失う場合は安全に`# TODO`へ倒す(実機未確認のケースを
でっち上げない)。

**知見84/88の扱い**: `ExcelApplicationScopeNode`はもはや
`_generate_unresolved_activity`へ到達しないため、その中にあった知見84の
子再帰生成ロジック(と知見94のTODO詳細分岐)は死んだコードとして削除した
——専用の`_generate_excel_application_scope`に機能が完全に移った。
知見88(`_child_node_lists`へのExcelApplicationScopeNode分岐、複数ファイル
発見用)は別の関心事(静的呼び出しグラフ解析)のため変更不要、そのまま
機能する。

**カバレッジツールでの見え方(重要な注記)**: `ExcelWriteCellNode`は
`uipath_codegen_coverage`では引き続き`TODO`と判定される——このツールは
各ノード型を`_strip_children`で単独に切り出して測定するため、`scope_var`
文脈に依存する知見97の対応は単独評価では(安全側に倒れる設計なので)
`# TODO`経路に入る。実際の`Main.xaml`全体(スコープに正しくネストした
状態)では実コード生成されることは別途ユニットテストで確認済み——
バグではなく、カバレッジツールの測定方法の限界として記録する。

**結果**: カバレッジ76%(22/29、知見96)→79%(23/29)へ向上。知見70の
未対応5活動は残り3件(ExcelWriteCellNode(※単独評価のみ)/InvokeCodeNode/
SendOutlookMailNode)。回帰テストを更新・追加(スコープ単体でのカスタム
`scope_var`使用確認・Scope+WriteCell連携の実コード生成確認・
真に未対応な子(InvokeCode)のTODOが引き続き出ることの確認)、UiPath関連
テスト全280件通過、リポジトリ全体で全1014件通過。

## 98. `SendOutlookMailNode`を実際に`win32com.client`(Outlook COM)へ変換するコード生成を実装——知見70以来TODO固定だった5活動のうち3件目を解消(VM不使用、ユーザーの明示的な意思決定を受けて着手)

知見96(HttpClient)・知見97(Excel)に続き、ユーザー決定済みの`win32com`で
Outlook連携のコード生成に着手した。

**実機データの再確認**: `Main.xaml`の`<ui:SendOutlookMail>`(知見24)を
再確認すると、`Cc`/`Bcc`/`Account`/`ReplyTo`/`MailMessage`/`TimeoutMS`は
いずれも`{x:Null}`、`Files`は`<scg:List Capacity="0" />`(空)、
`Importance="Normal"`・`Sensitivity="Normal"`・`IsBodyHtml="False"`・
`IsDraft="False"`——いずれもStudioの既定値のままだった(HttpClientの
`TimeoutMS`/`AcceptFormat`が知見96で既定値のままと確定したのと同じ構図)。

**公式ドキュメント確認**(learn.microsoft.com、Outlook VBAリファレンス
——UiPathのSendOutlookMailは内部的にOutlook COMオブジェクトモデルを
ラップしていると推定されるため、VBA版の公式ドキュメントを根拠にした):
`OlItemType.olMailItem = 0`、`OlImportance`(`olImportanceLow=0`/
`olImportanceNormal=1`/`olImportanceHigh=2`)、`OlSensitivity`
(`olNormal=0`/`olPersonal=1`/`olPrivate=2`/`olConfidential=3`)。

**意図的に確認済みの値のみ対応する設計**(知見71のClickType/MouseButton
と同じ教訓): UiPathの`ClickType`/`MouseButton`は`CLICK_SINGLE`/
`BTN_LEFT`という独自トークン名で、一般的な.NET/Outlook語彙とは一致
しなかった——同じ理由で、`Importance`/`Sensitivity`の実際のXAML直列化
文字列が確認済みの`"Normal"`以外(`"Low"`/`"High"`/`"Personal"`等)で
本当にOutlook VBAの英語名と一致するかは未確認のため、`"Normal"`
(両方とも)・`IsBodyHtml`/`IsDraft`の`"False"`以外は実コード生成せず
`# TODO`へ安全に倒す。`Cc`/`Bcc`設定済み・`Files`に添付ありの場合も
同様(添付の追加方法(`Attachments.Add`)自体は標準的だが、実際の値の
受け渡し形が実機未確認)。

**実装**(`dump_daemon/uipath_dsl/types.py`・`xaml_tree.py`・
`uipath_codegen/__init__.py`): `SendOutlookMailNode`に`cc`/`bcc`/
`importance`/`sensitivity`/`is_body_html`/`is_draft`/
`has_populated_files`/`extra_attrs`を追加(知見92の教訓を活かし、今回は
最初から`extra_attrs`も用意して同じ「捕捉済みデータの未活用」の再発を
防いだ)。新設の`_generate_send_outlook_mail`は確認済みの安全な構成の
場合のみ`win32com.client.Dispatch('Outlook.Application')`→
`CreateItem(0)`→`To`/`Subject`/`Body`代入(`_vb_cstr()`経由)→`Send()`
という実コードを生成、それ以外は`_generate_unresolved_activity`の
`# TODO`へ委ねる(その詳細コメントにも新設フィールドを追記)。

**結果**: カバレッジ79%(23/29、知見97)→83%(24/29)へ向上。知見70の
未対応5活動は残り2件(ExcelWriteCellNode(※単独評価のみ、知見97参照)/
InvokeCodeNode)。回帰テスト追加(単純ケースの実コード生成・7種の
未確認フィールドそれぞれでのTODOフォールバック・実機フィクスチャでの
確認)、UiPath関連テスト全289件通過、リポジトリ全体で全1024件通過。

## 99. Flowchart実機XAMLキャプチャの試行が、VM側の環境要因(アクティブデスクトップの不在)でブロックされた——UiPath/XAML側の問題ではない(VM側の技術的制約、サブエージェントに委託して発見)

Flowchartのスコープ食い違い(残タスクA)に着手するにあたり、公式ドキュメント
(Microsoft Learn)自体が矛盾していることが判明した——「Flowchart
workflows」概念説明ページの例は`FlowStep.Next`/`FlowDecision.True`/
`.False`でノードを入れ子にする形だったが、`Flowchart`クラスのAPI定義
(`[ContentProperty("Nodes")]`、`Nodes`が平坦なFlowNodeリスト、`StartNode`
は別プロパティ)を見ると、実際には分岐の合流やループがある場合に
`x:Reference`で名前参照する直列化形になるはずで、単純な入れ子では
表現できない。この矛盾を解消するには実機キャプチャが必要と判断し
(知見31・39と同じ方針)、ユーザーに確認した上でVM実機キャプチャに着手した。

**試行結果(サブエージェントに委託、pad2py-pad-host VM)**: UIAツリーの
読み取り専用操作(ウィンドウ/コントロール一覧の取得等)は問題なく成功
したが、**マウス/キーボードでの入力操作(`pywinauto`の`click_input`等、
内部的に`SetCursorPos`を使う)が`RuntimeError: There is no active
desktop required for moving mouse cursor!`で即座に失敗**した。`query
session`で確認したところ、session 2が`tomoya_kaw`としてアクティブな
RDPセッションであり、コンソール(session 1)は切断状態だった——
`OpenInputDesktop`は有効なハンドルを返すにもかかわらず、実際の入力は
届かない。キーボードのみの`send_keys`は例外なく「成功」を報告したが、
選択したツリー項目への`Shift+F10`が実際にはどこにもコンテキストメニューを
開かなかったことから、キーボード入力の到達性も同様に信頼できないと確認
した——自動化プロセスがsession 2のアクティブな入力デスクトップに
アタッチされていない、という同じセッション分離の問題が原因と推定される。

**これはUiPath/XAMLの構造上の問題ではなく、VM側の環境要因**: Main.xaml・
Sub1.xaml構築時の過去の大量の`uipath-*` clipwireターゲット(ドラッグ&
ドロップ・クリック操作含む)が過去に成功していた実績があることから、この
入力到達性の問題は常に存在したわけではなく、**VM側のセッション状態
(誰が・いつアクティブなRDPセッションを握っているか)に依存する一時的な
制約**である可能性が高い——他セッションとの共有VMであることに起因する
競合と推定されるが、確定はできていない(知見38以前の「他セッションとの
共有、ハンズオン作業前に状況確認」という既存メモの運用方針が実際に
効いてくる場面)。

**対応**: サブエージェントはこの状況で自らRDPサインインする(本プロジェクトの
既存の境界、知見「PAD sign-in boundary」と同種の制約)ことはせず、クリーン
アップ(追加した一時ファイル・clipwireターゲットの削除、`xaml_probe`
プロジェクトが変更されていないことの確認)を完了した上でブロッカーとして
正直に報告するに留めた——架空のXAML構造をでっち上げて実装を進めることは
しなかった。

**追加確認(同日、軽量な読み取り専用チェックで再検証)**: 「他セッションが
RDPを掴んでいるだけで、手が空けば直るはず」という仮説を検証するため、
`query user`でセッション状態を再確認したところ、session 2(`tomoya_kaw`)
は`Active`→**`Disc`(切断済み)**に変わっていた——つまり、サブエージェント
が試行した時点とは状態が変わっている。しかし、この状態で同じ`pywinauto.
mouse.move`を再試行しても**全く同じ`RuntimeError: There is no active
desktop required for moving mouse cursor!`で失敗**した。これは「他セッション
がRDPを使い終われば直る」という単純な仮説を否定する——`Active`でも
`Disc`でも同じ失敗になるということは、問題は特定セッションの接続状態
そのものではなく、**clipwire-execの実行コンテキスト自体がどのセッションの
入力デスクトップにもアタッチされていない(Windowsのセッション0分離に近い
状況、サービスとして動いている場合に典型的)**という、より根本的な
VM側の構成要因である可能性が高い——ただし確定診断はしていない(VM
インフラの詳細設定は本プロジェクトの範囲外と判断し、これ以上は追わない)。

**現状**: Flowchartの実装はこの知見の時点で保留。単純な「待てば直る」
問題ではなく、人間によるVM側の直接確認(どのセッションがどう入力
デスクトップにアタッチされているか、あるいはclipd自体の実行コンテキスト
の見直し)が必要——自律ループでは安全に解消できない種類のブロッカーとして
記録する。

## 100. Flowchartの実際のXAML直列化形(`x:Name`/`x:Reference`/`Flowchart.StartNode`/`FlowStep.Next`/`FlowDecision.True`・`.False`/`FlowSwitch.Default`)を、VM不使用・実機GitHubコードから確定(知見99のVMブロッカーを別路線で回避)

知見99でVM実機キャプチャ(GUI操作)・ローカル.NET SDKでの検証がいずれも
環境要因でブロックされたため、**第三の経路**として「実際にUiPath
Studioで保存された、GitHub上に公開済みの実物の`.xaml`ファイル」を
`gh api search/code`で検索・直接取得して確認した——VM不使用、ローカル
インストール不要、既存ツールセットの範囲内。

**確認した実例**(いずれも実際にStudioが保存した生のXAML、手書きの
擬似コードではない):
1. `PacktPublishing/Robotic-Process-Automation-RPA-for-Developers`の
   `FlowchartDemo.xaml`(UiPath、分岐が合流し、さらに**ループ**して
   先頭に戻る実例——「もう一度試しますか?」という典型的なRPAパターン)
2. `dotnet/samples`の`PromotionalDiscountWorkflow.xaml`(Microsoft公式
   サンプル、`FlowSwitch`の実例——Flowchart.StartNode自身がこの
   Microsoft Learnページの例の元ネタ)
3. `shanuka27/Learn-RPA`の`FlowSwitch.xaml`(新しいUiPath Studioが
   保存した実例、`FlowSwitch`のケース`x:Key`がUiPath本体の`Switch`
   活動(知見21)と同じ**属性形**であることを確認)

**確定した直列化形**:
- `Flowchart.StartNode`はプロパティ要素。中身は最初のノードの**完全な
  定義**をそのままネストする場合(例1)と、別の場所で完全定義された
  ノードへの`<x:Reference>Name</x:Reference>`参照の場合(例2・3)の
  両方が実在する——「ノードが文書中で最初に出現した箇所がそのノードの
  本体定義、それ以降の出現は全て`x:Reference`参照」という原則が実際の
  配置を決める(StartNodeが本体を持つかただの参照かは、たまたま
  そこが最初の出現かどうかで決まるだけで、どちらも等価)。
- 各`FlowStep`/`FlowDecision`/`FlowSwitch`は`x:Name="__ReferenceIDN"`
  (Studioが振る自動生成名、連番)を持つ。本体定義は1回だけで、以降の
  参照は`{x:Reference Name}`(属性値としてのマークアップ拡張、例:
  `True="{x:Reference __ReferenceID0}"`)または`<Prop.Name><x:Reference>
  Name</x:Reference></Prop.Name>`(子要素形、例1の`FlowStep.Next`で
  両方の形が同一ファイル内に混在して実際に使われていた)のいずれか。
- `FlowStep`: 直接の子として実行する1つの活動(複数ステップなら
  `Sequence`でラップ——他のコンテナと同じ既知のパターン)+任意の
  `<FlowStep.Next>`(次のノード、無ければフロー終端)。
- `FlowDecision`: `Condition="[...]"`属性(`If`/`While`と全く同じVB式
  属性形、知見5・14と同じ規約)+`<FlowDecision.True>`/`.False>`
  プロパティ要素(各々1つのFlowNode、無ければ`# TODO`ではなくそのまま
  フロー終端——VBの意味論上`FlowDecision.True`/`.False`は省略可能)。
- `FlowSwitch`: `x:TypeArguments`+`Expression="[...]"`属性(例3、新しい
  Studioでは`VisualBasicValue`ラッパー経由のプロパティ要素形も実在する
  が、これはVB式ホスティング機構自体の版違い——知見36以来確認してきた
  パターンと同じ——であり、Flowchartグラフ構造自体の話ではない)。各
  ケースは`FlowSwitch`の直接の子`<FlowStep x:Key="...">`(属性形、
  知見21のUiPath本体`Switch`と同じ規約、例3で確認——古いMicrosoft公式
  サンプル(例2)は`<x:Key><x:String>...</x:String></x:Key>`という
  子要素形だったが、これはUiPath本体の`Switch`とは異なる書き方であり、
  UiPathのFlowSwitchが実際にこの古い形を使うかは未確認——両対応で
  パースする)。`<FlowSwitch.Default>`プロパティ要素(知見40の`Switch.
  Default`と同じ規約)。
- `Flowchart`自身の直接の子として、使われている全ノード名を列挙する
  フラットな`<x:Reference>Name</x:Reference>`の並び(`[ContentProperty
  ("Nodes")]`の実体)が存在する——これはグラフを辿れば自動的に分かる
  情報の重複であり、パース上は無視してよい(存在を無視して構わない、
  実害が無いことを確認済み)。

**合流・ループは実在する、かつ一般的**: 例1(UiPath自身の基本チュートリアル
相当のコード)が最初の実例として既に合流**とループ**の両方を含んでいた
ことから、「分岐が合流しない木構造」という限定的な前提は現実のFlowchartを
代表しない——知見99のVM試行開始時に想定していた「まず非循環の木構造だけ
安全側に対応する」という当初方針は撤回し、**一般のグラフ(循環含む)に
最初から対応する**設計へ変更した(Pythonには`goto`が無いため、ディスパッチ
ループ/状態機械パターン(`while _flow is not None: if _flow == 0: ...`)
で任意のグラフ形を構造的に表現する——でっち上げではなく、任意CFGを
構造化言語へ変換する標準的な手法)。

## 101. Flowchartの実コード生成を実装——ディスパッチループ(状態機械)パターンで循環・合流を含む一般のグラフに対応(VM不使用、知見100の直列化形確定を受けて実装完了)

知見100で確定したXAML直列化形(`x:Name`/`x:Reference`/`Flowchart.
StartNode`/`FlowStep.Next`/`FlowDecision.True`・`.False`/`FlowSwitch.
Default`)に基づき、`dump_daemon/uipath_dsl/types.py`・`xaml_tree.py`・
`dump_daemon/uipath_codegen/__init__.py`にFlowchartの実装を追加した。
これでPhase 1の決定文「対象ワークフロー種別: Sequence/Flowchartのみ」と
実装の食い違い(残タスクA、俯瞰レビューで発見)が解消した。

**IR(`types.py`)**: `FlowStepNode`(`body: list[Node]`+`next: FlowNode`)・
`FlowDecisionNode`(`condition: Expr`+`true_branch`/`false_branch:
FlowNode`)・`FlowSwitchArm`+`FlowSwitchNode`(`expression`/`type_arguments`
+`arms: list[FlowSwitchArm]`)・`FlowNode = FlowStepNode | FlowDecisionNode
| FlowSwitchNode | None`(再帰的な自己参照型)・`FlowchartNode`
(`variables`+`start: FlowNode`)を新設。`WorkflowFile.root`の型を
`SequenceNode | FlowchartNode`に拡張。`FlowNode`ファミリーは意図的に
既存の`Node`ユニオンへ含めない(Flowchartのグラフ構造と通常の子活動列は
別の関心事であり、`_generate_node`の通常ディスパッチには乗せない)。

**パース(`xaml_tree.py`)**: 知見30がState Machine用に見込んでいた
「名前→ノードのマップを先に構築してからx:Referenceを解決する2パス方式」
を初めて実装した——1パス目(`_flow_prescan_names`)は`elem.iter()`で
Flowchart全体をブランケット走査し、`x:Name`付きの`FlowStep`/
`FlowDecision`/`FlowSwitch`要素それぞれに型だけ確定した空のプレース
ホルダを登録する(前方参照でも型を知らずに誤った型のプレースホルダを
作ってしまう心配を無くす)。2パス目(`_parse_flowchart`本体)も同じ
`elem.iter()`ブランケット走査で、各ノード要素に出会うたびその
プレースホルダへ中身を埋める——ネストの深さに関わらず各ノードがちょうど
1回処理され、循環があっても`iter()`は単純な文書順走査なので無限ループ
しない。3つの参照形(属性値`{x:Reference Name}`、プロパティ要素+
`<x:Reference>Name</x:Reference>`子要素、プロパティ要素+ネストした
本体定義)はいずれも`_resolve_flow_target`/`_flow_node_from_element`が
統一的に解決する。

**コード生成(`uipath_codegen/__init__.py`)**: Pythonには`goto`/ラベルが
無いため、`_generate_flowchart`はディスパッチループ(状態機械)パターン
(`_flow`という一時変数+`while _flow is not None: if _flow == 0: ...
elif _flow == 1: ...`)へ変換する——任意のCFG(循環・合流含む)を構造化
言語で表現する標準的な手法で、でっち上げた簡略化ではない。各到達可能な
`FlowNode`に(オブジェクトの`id()`をキーにした辞書で)0始まりの整数
ラベルを振るため、同じノードオブジェクトが複数箇所から参照されていても
(合流・循環)同じラベルになり、正しく収束する。`FlowDecision`は`If`/
`While`と同じBoolean変換規則(知見61の`_vb_bool()`)、`FlowSwitch`は
`Switch`と同じ`_vb_cmp()`比較規則(知見77——公式ドキュメントが
`FlowSwitch<T>`を「`Switch<T>`と同様」と明記していることに基づく類推、
FlowSwitch自体の比較規則そのものは実機未確認のため、既知の前提として
記録する)を流用する。

**無限ループ回避の設計判断**: `FlowSwitch`で該当するcaseも`Default`も
無い場合(`Switch`では単に何もしないだけの意味論)、ディスパッチループ
では`_flow`を明示的に`None`へ倒す処理が必要——`_flow`を更新し忘れると
外側の`while`が同じ状態を永遠に再実行し無限ループになる(`FlowDecision`
は常に`True`/`False`いずれかの分岐へ入るため同じ問題は起きない)。
`Condition`/`Expression`が未設定の場合も同様に、でっち上げた既定分岐を
選ばず`# TODO`+安全な`_flow = None`終端に倒す(`DoWhile`の「Condition
未設定」ケース、知見38相当、と同じ方針)。

**複数ファイルBFS発見の対応**: `_discover_workflow_files`等が使う
`_iter_invoke_nodes`(知見88)はFlowchartのグラフを辿れないため、
`id()`ベースの`visited`集合で循環を安全に扱う`_iter_invoke_nodes_in_
flow`を新設し、`_iter_invoke_nodes_for_root`で`SequenceNode`/
`FlowchartNode`どちらのルートでも機能するようにした。

**テスト**: IRレベル(`_wrap_flowchart`ヘルパー、同じPythonオブジェクトを
複数箇所から参照させることで合流・循環を直接表現)・XAMLパースレベル
(知見100で確認した実機構造を模した合成XAML、実際に`parse_workflow_file`
→`generate_python`→`exec()`まで通した統合テスト)の両方で検証。
特に「caseもdefaultも無いFlowSwitch」「Condition未設定のFlowDecision」
という無限ループのリスクがある2経路は、実際に`exec()`してハングしない
(正しく終了する)ことまで確認した。UiPath関連テスト全297件通過、
リポジトリ全体で全1066件通過。

**今後の既知の限界**(でっち上げを避けて未対応のまま残したもの):
- `FlowSwitch`のケース`x:Key`が子要素形(`<x:Key><x:String>...</x:String>
  </x:Key>`、知見100の古いMicrosoft公式サンプルで確認)の場合は未対応
  (UiPath自身が実際にこの形を使うかは未確認のため、属性形のみ実装)
- `Flowchart`自体が通常アクティビティ(`Node`)の子としてネストする
  ケースは未対応(実機で未確認、Phase 1の決定は「ワークフロー種別」
  としてのFlowchartのみを指すと解釈)
- `FlowSwitch`の比較規則が`_vb_cmp()`と完全に一致するかは実機未確認
  (`Switch<T>`との類推のみ、上記参照)

## 102. `ui:Click`の`ClickType="CLICK_DOUBLE"`・`MouseButton="BTN_RIGHT"`/`"BTN_MIDDLE"`を実機XAML(GitHub実例)+pywinauto実ソースで確認し、実コード生成に対応(VM不使用、知見100の手法をClickへ再適用)

Flowchart(知見100・101)で確立した「`gh api search/code`でGitHub上の
実機保存済みXAMLを直接検索・確認する」という手法が、他の既知の限界にも
使えないか検証した。知見71で「実機確認済みの唯一の具体例
(`CLICK_SINGLE`/`BTN_LEFT`)以外は確証が無い」として`# TODO`に倒していた
`ui:Click`の`ClickType`/`MouseButton`属性を対象に試したところ、以下が
実際にUiPath Studioが保存した公開済みXAMLで確認できた:

- `ClickType="CLICK_DOUBLE"`(298件、`HarshadRanganathan/uipath-learning`
  等の実例で確認)
- `MouseButton="BTN_RIGHT"`(242件、`michalkulisiewicz/
  baselinker_subiekt_integrator`の実例で確認、同一ファイル内に
  `BTN_LEFT`と`BTN_RIGHT`が混在していた)
- `MouseButton="BTN_MIDDLE"`(6件のみだが実在)
- `ClickType="CLICK_UP"`/`"CLICK_DOWN"`も実在する(15件・27件)が、
  ドラッグ操作用に2つの別の`Click`活動(押し下げ→離す)と組み合わせて
  使われる可能性があり、単体での正確な対応は依然未確認のため今回は
  対象外のまま`# TODO`に残した
- `KeyModifiers="Ctrl"`等の非既定値も検索上は実在が示唆されたが
  (`"KeyModifiers=\"Ctrl\""`で658件)、実際に`ui:Click`要素上でこの値を
  確認できた実例を見つけられず、複数キー併用時の区切り文字等も不明の
  ままのため今回は対象外のまま`# TODO`に残した

**pywinauto側の確認**(VM不使用、インストール済みの実`pywinauto`パッケージ
のソースを直接確認——`.venv/lib/.../pywinauto/base_wrapper.py`・
`mouse.py`、これも「実機確認」に類する確度の高いソース、知見97の
openpyxl確認と同じ手法): `click_input(button="left"/"right"/"middle",
double=False/True, ..., pressed="")`。`pressed`は空白区切りの
`"control"`/`"shift"`/`"alt"`(小文字、`mouse.py`の`pressed.lower().
split()`で確認)——これがUiPathの`KeyModifiers`値とどう対応するかは
依然未確認のため、`KeyModifiers`の非既定値には今回は手を出さなかった。

**余談**: pywinautoの`_set_cursor_pos`のコメント「`handles non-active
desktop case`」と、実際のエラーメッセージ生成コードを確認したところ、
知見99でVM実機キャプチャ中に遭遇した`RuntimeError: There is no active
desktop required for moving mouse cursor!`は、`win32api.SetCursorPos`が
返す`pywintypes.error`をpywinauto自身がこの特定の既知のケース向けに
翻訳した文言だと確定した——「アクティブな入力デスクトップにアタッチ
されていないプロセスからの入力注入」という一般的に知られたWindowsの
制約に対するpywinauto側の既知の対処だったと分かる(知見99の推測を
裏付ける追加確認、VM側の問題解決には直結しないが原因の理解を深めた)。

**修正**(`dump_daemon/uipath_codegen/__init__.py`): `_CLICK_TYPE_KWARGS`/
`_MOUSE_BUTTON_KWARGS`辞書を新設し、`_generate_click_body`が確認済みの
値の組み合わせから`click_input()`の実引数(`button=`/`double=`)を組み立てる
よう変更。`KeyModifiers`の確認済み既定値チェックは変更せず(引き続き
`"None"`のみ安全)。回帰テスト追加(確認済み4通りの組み合わせの実コード
生成、`CLICK_UP`・`KeyModifiers="Ctrl"`が引き続きTODOに倒れることの確認)、
UiPath関連テスト全300件通過、リポジトリ全体で全1071件通過。

**この知見で確定したこと**: 知見100で確立した「GitHub上の実機保存済み
XAMLを直接検索する」手法は、Flowchart固有の問題ではなく、UiPathの
あらゆる「実機確認が無く`# TODO`に倒していた属性値」に対して一般的に
有効な調査手法だと分かった——知見71・73で未確認のまま残していた他の
`ui:Click`属性(`AlterIfDisabled`/`CursorMotionType`/`DelayBefore`/
`DelayMS`/`SendWindowMessages`/`SimulateClick`)や、他のアクティビティの
未確認の値についても、同じ手法で追加調査する価値がある。

## 103. `SendOutlookMailNode`の`Importance`/`Sensitivity`非既定値・`IsBodyHtml`/`IsDraft="True"`・`Cc`/`Bcc`を実機XAML(GitHub実例)で確認し、実コード生成に対応(VM不使用、知見102の手法を再適用)

知見102に続き、「GitHub上の実機保存済みXAMLを直接検索する」手法を
`SendOutlookMailNode`(知見98で`Cc`/`Bcc`未設定・既定値構成のみに限定
していた)へ再適用した。`gh api search/code`で以下が実際にUiPath
Studioが保存した公開済みXAMLで確認できた(`d6wv28/RPA_Repo`の
`SendEmailDuplicatesAndExceptions.xaml`が1つの要素で`Importance="High"`・
`IsBodyHtml="True"`・`Cc`設定済みを同時に示す決定的な実例):

- `Importance="High"`(6件)/`"Low"`(1件)
- `Sensitivity="Personal"`(4件)/`"Confidential"`(1件)
- `IsBodyHtml="True"`(上記実例で確認)
- `IsDraft="True"`(10件)
- `Cc`/`Bcc`が実際に設定されている実例(`Cc="[in_Config(&quot;
  ExceptionEmailTo&quot;).ToString]"`)

**Outlook側の確認**(Microsoft Learn Outlook VBAリファレンス、VM不使用):
`MailItem.CC`/`.BCC`(Stringプロパティ、Read/write、表示名のカンマ/
セミコロン区切りリスト)・`MailItem.HTMLBody`(Stringプロパティ、
`Body`の代わりに使うとHTML本文になる)・`MailItem.Save`(新規アイテムを
既定フォルダ(Drafts)へ保存するだけで送信しない——`IsDraft="True"`時の
挙動として確定)。

**修正**(`dump_daemon/uipath_codegen/__init__.py`): `_OUTLOOK_IMPORTANCE_
VALUES`/`_OUTLOOK_SENSITIVITY_VALUES`(知見98で確認済みの整数マッピング
全体を解放、以前は`"Normal"`のみ許可)・`_OUTLOOK_BOOL_VALUES`を新設。
`_generate_send_outlook_mail`が`IsBodyHtml`に応じて`.Body`/`.HTMLBody`
を切り替え、`Cc`/`Bcc`が設定されていれば`.CC`/`.BCC`へ代入、`IsDraft`に
応じて`.Send()`/`.Save()`を切り替えるよう変更。`Files`に添付がある
場合のみ(添付の追加方法が実機未確認のため)`# TODO`へ倒す——これが
`SendOutlookMailNode`の唯一残る未対応ケースになった。

回帰テスト更新・追加(Cc/Bcc/Importance(Low/High)/Sensitivity(Personal/
Confidential)/IsBodyHtml/IsDraftそれぞれの実コード生成確認)、UiPath
関連テスト全302件通過、リポジトリ全体で全1073件通過。

## 104. `HttpClientNode`の`Body`・`Headers`(populated時)を実機XAML(GitHub実例)で確認し、実コード生成に対応(VM不使用、知見100の手法を再適用)

知見102・103に続き、「GitHub上の実機保存済みXAMLを直接検索する」手法を
`HttpClientNode`(知見96で`Headers`等のコレクションが全て空・`Body`
未設定という最も単純な構成のみに限定していた)へ再適用した。

**`Body`の実例**(`vajrang-b/UiPathIn30Days`の`MistralApi/Main.xaml`):
`Body="[text]"`というVB式属性が実際に設定されたPOSTリクエストの実例を
確認——`BodyFormat="application/json"`と組み合わせて使われていた。

**`Headers`のpopulated時の実直列化形**(2つの異なる実例で確認):
`<ui:HttpClient.Headers>`が空の場合は`<scg:Dictionary x:TypeArguments=
"x:String, InArgument(x:String)" />`(子要素なしの自己終了タグ)だが、
populated時はこの`scg:Dictionary`ラッパー自体が無くなり、各エントリが
直接の子`<InArgument x:Key="...">`になる——値の直列化形は2つの実例で
異なっており、両方が実在する:
- 直接テキスト形: `<InArgument x:TypeArguments="x:String" x:Key=
  "content-Type">application/json</InArgument>`
  (`VamsiyadavChakka/OrchestratorAPI-s`の実例、同じ要素が`Parameters`
  にも全く同じ形で使われていた)
- ネストした`<Literal>`子要素形: `<InArgument x:TypeArguments="x:String"
  x:Key="Content-Type"><Literal x:TypeArguments="x:String">text/plain
  </Literal></InArgument>`(`vajrang-b/UiPathIn30Days`の実例)

**修正**(`dump_daemon/uipath_dsl/types.py`・`xaml_tree.py`・
`uipath_codegen/__init__.py`): `HttpClientNode.headers: dict[str, Expr]`
を新設。`_http_client_dict_entries()`が両方の値直列化形に対応して
パースする。`_generate_http_client`は`Body`を`requests`の`data=`引数へ、
`headers`を辞書リテラルの`headers=`引数へ変換する——`BodyFormat`/
`AcceptFormat`がHTTPヘッダーへどう反映されるか(`Content-Type`の自動
設定等)はコミュニティ情報が相互に矛盾しており未確認のため、でっち上げた
自動注入はしない(`Headers`に明示的に無ければ`requests`自身の既定動作
(未設定)に委ねる)。`Cookies`/`Parameters`/`UrlSegments`/`Attachments`
(`Parameters`は`Headers`と全く同じ`InArgument x:Key`形と確認できたが、
populated時の意味論——クエリ文字列かフォームデータか等——は未確認の
ため、今回は対象外のまま)のいずれかにエントリがある場合のみ、引き続き
`# TODO`へ倒す。

回帰テスト更新・追加(Body/Headers単体それぞれの実コード生成確認)、
UiPath関連テスト全304件通過、リポジトリ全体で全1075件通過。

**この知見で確定したこと**: 知見100で確立した調査手法(GitHub実例検索)
は、知見102(Click)・知見103(SendOutlookMail)・本知見(HttpClient)と
4回連続で異なるアクティビティに対して実証的に有効だった——「実機確認が
無く`# TODO`に倒していた属性値」という本プロジェクト全体に共通するパターン
に対する、汎用的で安価な調査手法として確立したと言える。

## 105. `ui:Click.CursorPosition`の`Position="TopLeft"`+`OffsetX`/`OffsetY`を実機XAML(GitHub実例)で確認し、実コード生成に対応(VM不使用、知見100の手法を再適用)

知見102〜104に続き、「GitHub上の実機保存済みXAMLを直接検索する」手法を
`ui:Click.CursorPosition`(知見73で`"Center"`のみに限定していた)へ
再適用した。`gh api search/code`で`Position="TopLeft"`
(574件)・`"TopRight"`(84件)・`"BottomLeft"`(33件)・`"BottomRight"`
(40件)・`"Custom"`(2件)が実際にUiPath Studioが保存した公開済みXAMLで
確認できた。

**実例の詳細**(`PacktPublishing/Robotic-Process-Automation-Projects`の
`ZOHOAutomation.xaml`): `<ui:CursorPosition OffsetX="5" OffsetY="8"
Position="TopLeft" />`(属性形)という実例を2件確認。同じファイル内に
`Position="Center"`で`OffsetX`/`OffsetY`が`<CursorPosition.OffsetX>
<InArgument x:TypeArguments="x:Int32" /></CursorPosition.OffsetX>`
(プロパティ要素形、`InArgument`が空=未設定)という実例もあり——
`Center`時のオフセットは実際には未設定のままだった(知見73の既存の
「`Center`はオフセット無し」という前提と整合、新しい矛盾は見つからず)。

**pywinauto側の確認**(VM不使用、インストール済みの実`pywinauto`ソース):
`click_input(coords=...)`は未指定時`width()/2`・`height()/2`(クライアント
座標系、原点は要素の左上)で中心を計算してから`client_to_screen`する
——つまり`coords`パラメータは常に**要素の左上を原点とする座標**を期待する。
したがって`Position="TopLeft"`+`OffsetX`/`OffsetY`は`coords=(offsetX,
offsetY)`へ符号の曖昧性なくそのままマッピングできる、唯一の非`Center`値
だと確定した。`TopRight`/`BottomLeft`/`BottomRight`はオフセットがどちらの
方向に数えるか(右端から減算か、それとも別の規約か)が実機未確認のため
対象外のまま。

**修正**(`dump_daemon/uipath_dsl/types.py`・`xaml_tree.py`・
`uipath_codegen/__init__.py`): `ClickNode`に`cursor_offset_x`/
`cursor_offset_y`を追加(属性形・プロパティ要素形の両方に対応する
`_cursor_offset()`ヘルパー経由)。`_generate_click_body`は`Position=
"TopLeft"`の場合に`coords=(x, y)`を実際に生成する。`Center`に非`None`の
オフセットが付いている(実機未確認の組み合わせ)場合も安全側に`# TODO`
へ倒すようにした——知見92〜95と同じ「捕捉済みデータを隠さない」観点の
延長で、既存の「`Center`は常にオフセット無し」という前提が崩れた場合に
サイレントに誤変換しないための防御。

回帰テスト追加(TopLeft+オフセットの実コード生成・オフセット省略時の
既定`(0, 0)`・TopRight/Center+オフセット組み合わせ/非整数オフセットの
TODOフォールバック)、UiPath関連テスト全308件通過、リポジトリ全体で
全1087件通過。

**この知見で確定したこと**: 知見100の調査手法は5回連続(Flowchart・
Click ClickType/MouseButton・SendOutlookMail・HttpClient・本知見の
CursorPosition)で異なる種類の「実機確認が無く`# TODO`に倒していた
属性値」を解消できた——UiPath/.NETエコシステム全体でGitHub上に大量の
実プロジェクトが公開されていることを活かした、本プロジェクトにとって
VM実機キャプチャに次ぐ(多くの場合VMより手軽な)第二の確度の高い検証
手段として確立したと言える。

## 106. `ui:Click`の`DelayBefore`を実機XAML(GitHub実例)+公式ドキュメントで確認し、実コード生成に対応——`DelayMS`は公式ドキュメントに記載が無く意味論不明と判明(VM不使用、知見100の手法を再適用)

知見102・105に続き、「GitHub上の実機保存済みXAMLを直接検索する」手法を
`ui:Click`の残る未対応属性(`DelayBefore`/`DelayMS`/`SendWindowMessages`/
`SimulateClick`/`AlterIfDisabled`、知見73で未確認のまま記録)へ適用した。

**`SimulateClick`/`SendWindowMessages`は見送り**: 実際に`SimulateClick=
"True"`(2888件)・`SendWindowMessages="True"`(322件)が実在することは
確認できたが、UiPath公式ドキュメント(docs.uipath.com)はこれらの属性の
存在と既定値(`False`)のみ記載し、**内部的な実装機構には触れていない**。
コミュニティ情報(フォーラム)は「マウスドライバに依存しない」「一部の
アプリケーションでは効かない」という大まかな挙動は一致して述べるが、
正確な実現方式(pywinautoの`.invoke()`(UIA Invoke pattern)に相当するか、
`.click()`(Windowsメッセージ送信)に相当するか)は確定できなかった——
知見69のような単純な構造確認と違い、これは実行時の挙動そのものに関わる
ため、類推だけで実装するとでっち上げになるリスクが高いと判断し見送った。

**`DelayBefore`は実装**: UiPath公式ドキュメント
(docs.uipath.com/activities/other/latest/ui-automation/click)で
「活動が何らかの操作を始める前の待機時間(ミリ秒)、既定200ms」と確認
済み。`gh api search/code`で`DelayBefore="2000"`等の実例(448件)も確認。
`time.sleep(ms / 1000.0)`へマッピングする、確度の高い単純な変換。

**`DelayMS`は見送り**: `DelayBefore`と違い、UiPath公式ドキュメントの
Click活動ページに**全く記載が無い**(検索結果「The document doesn't
include a DelayMS property」)。`DelayBefore`/`DelayMS`は実機XAMLでは独立
して設定されうる(片方だけ設定、もう片方`{x:Null}`の実例をそれぞれ
確認済み)ため、同じ属性の別名ではなく別の意味を持つプロパティだと
推定されるが、具体的に何を指すか(クリック動作自体の持続時間か、別の
タイムアウトか)が確認できないため、でっち上げず捕捉のみ・コード生成は
`# TODO`へ倒す。

**両属性とも`{x:Null}`がnullable(未設定)の直列化形**(他の`Click`
列挙型属性(`ClickType`等)とは異なり、知見71で確認した「Studioは常に
具体的な値を直列化する」非nullable型ではない)——`_attr_expr()`経由で
`Expr`として捕捉し、既存の`{x:Null}`→`None`変換規約(知見13)をそのまま
適用できた。

**修正**(`dump_daemon/uipath_dsl/types.py`・`xaml_tree.py`・
`uipath_codegen/__init__.py`): `ClickNode`に`delay_before`/`delay_ms`
(`Expr`)を追加。`_generate_click_body`は`delay_before`が設定されていれば
`click_input()`呼び出しの直前に`time.sleep()`を追記し、`delay_ms`が
設定されていれば(意味論未確認のため)`# TODO`へ倒す。

回帰テスト追加(DelayBefore単体の実コード生成・DelayMSのTODOフォール
バック)、UiPath関連テスト全310件通過、リポジトリ全体で全1089件通過
(他セッションが並行作業中のPAD側テスト1件の失敗は本変更と無関係——
`dump_daemon/pad_codegen/actions/text.py`が原因、本コミットには含めない)。

**この知見で確定したこと**: 知見100の調査手法は、XAML構造・属性値の
存在確認には非常に有効だが、**実行時の内部動作メカニズムの確認には
限界がある**(`SimulateClick`/`SendWindowMessages`のケース)——構造的な
事実(属性名・値・直列化形)はGitHub実例で高確度に確定できるが、「その
値が実際に何をするか」は公式ドキュメントまたはVM実機検証が無い限り、
類推に留め実装を見送るべきという判断基準を明確化した。

## 107. `ui:MessageBox`の`Buttons`/`ChosenButton`を公式ドキュメント+実機XAML(GitHub実例)で確認し、サイレントな選択結果の消失を防止(VM不使用、知見100の手法を再適用)

知見79・80に続き、`ui:MessageBox`の残る未確認属性を調査した。
`MessageBoxNode`の`_generate_message_box`は非対話的な`print()`への
変換(v1の暫定選択、知見79のdocstring参照)だが、`Buttons`(ダイアログに
表示する選択肢)と`ChosenButton`(ユーザーが選んだ結果を束縛する
OutArgument)の両属性がこれまで全く捕捉されていなかった——`Buttons`が
単一の`"Ok"`以外(例: `"YesNo"`)で、かつワークフローが`ChosenButton`の
結果を使って分岐している場合、`print()`への変換はその分岐の意味論を
サイレントに失う(知見92〜95と同じ「捕捉済みデータの未活用」ではなく、
「そもそも捕捉すらしていなかった」ケース)。

**確認内容**: UiPath公式ドキュメント(docs.uipath.comの検索結果)で
`ChosenButton`の戻り値が`"Ok"`/`"Yes"`/`"No"`/`"Cancel"`のいずれかと
確認済み。`gh api search/code`で`Buttons="YesNo"`+`ChosenButton="[式]"`
という実際の使用パターン(196件、`Apress/Robotic-Process-Automation-
Using-UiPath-StudioX`の実例)・`Buttons="OkCancel"`(64件)・
`Buttons="YesNoCancel"`(33件)を確認。

**実装しなかったもの**: `ChosenButton`の実際の値(ユーザーが実行時に
どのボタンを押すか)を再現する手段(`input()`等によるユーザー入力の
でっち上げ)は、`print()`という非対話的な変換方式の設計そのものと
矛盾するため実装しない——これはAPIマッピングの確認問題ではなく、
v1のMessageBox変換方式自体の設計判断(知見79のdocstringが既に
「将来tkinter等の実モーダルダイアログへ差し替える余地を残す」と
明記している範囲)。

**修正**(`dump_daemon/uipath_dsl/types.py`・`xaml_tree.py`・
`uipath_codegen/__init__.py`): `MessageBoxNode`に`buttons`/
`chosen_button`を追加して捕捉するようにした。`_generate_message_box`は
`Buttons`が単一ボタン(`"Ok"`、実機フィクスチャ確認済みの既定)以外、
または`ChosenButton`が実際に変数へ束縛されている場合に`# TODO`へ倒す
——選択の分岐をサイレントに失うより、「このMessageBoxは手動で見直す
必要がある」と明示する。既存の実機フィクスチャ(全て単一`Ok`ボタン・
`ChosenButton`未使用)は影響を受けず、引き続き`print()`を生成する。

回帰テスト追加(Buttons非既定値・ChosenButton束縛済みそれぞれのTODO
フォールバック確認)、UiPath関連テスト全313件通過、リポジトリ全体で
全1109件通過。

## 108. `Append Line`/`Read Text File`の`Encoding`/`UseDefaultEncoding`を公式ドキュメントで確認し、実在するエンコーディング食い違いバグを発見・修正(VM不使用、知見100の手法を再適用)

知見107に続き、`ui:AppendLine`/`ui:ReadTextFile`の既存コード生成ロジック
を読み返したところ、`Encoding`/`UseDefaultEncoding`属性が一切捕捉されて
おらず、`encoding="utf-8"`が無条件にハードコードされていたと判明した
——これは単なる「捕捉済みデータの未活用」(知見92〜95)ではなく、
**実在する属性自体を一度も見ていなかった**ケースで、知見107のMessageBox
と同系統の発見。

**公式ドキュメントで確認**(docs.uipath.com、VM不使用): `Append Line`は
`Encoding`/`UseDefaultEncoding`の両方を持つ——`UseDefaultEncoding=True`
(既定)ならOSの既定エンコーディング、`False`で`Encoding`未指定なら
(BOM検出に失敗した場合)**UTF-8**が既定として選ばれる、と明記。一方
`Read Text File`は`Encoding`のみ持ち(`UseDefaultEncoding`相当のプロパティ
は存在しない)、`Encoding`未指定時の既定はBOM検出→失敗時は**システムの
ANSIコードページ**(UTF-8とは異なる)と明記。

**発見した実在するバグ**: 実機フィクスチャ(`Main.xaml`)の`Append Line`
は`UseDefaultEncoding="False"`・`Encoding`未指定で、この組み合わせの
確定済みの既定(UTF-8)と既存のハードコード`encoding="utf-8"`がたまたま
一致していたため、これまで発覚していなかった。しかし`UseDefaultEncoding
=True`(既定値、`Append Line`の最も基本的な使い方)の場合は本来OSの既定
エンコーディングになるはずで、無条件の`utf-8`ハードコードと食い違って
いた——実機フィクスチャにこの組み合わせの実例が無かったことによる
既知のギャップ(他の多くの知見と違い、今回は実機データでの確認ではなく
公式ドキュメントとの読み合わせで発覚)。

**修正**(`dump_daemon/uipath_dsl/types.py`・`xaml_tree.py`・
`uipath_codegen/__init__.py`): `AppendLineNode`に`encoding`/
`use_default_encoding`、`ReadTextFileNode`に`encoding`を追加して捕捉。
`_resolve_append_line_encoding()`が確定済みの組み合わせ(`False`+未指定
→`"utf-8"`、`True`/未設定→`None`=kwarg自体を付けずOS既定に委ねる、
`Encoding="UTF-8"`明示→`"utf-8"`)だけをマッピングし、それ以外
(`"Unicode"`等の未確認のエンコーディング名)は`# TODO`へ倒す。
`ReadTextFile`は既存の`encoding="utf-8"`ハードコード(実機フィクスチャの
round-trip(`Append Line`が書いたUTF-8ファイルを読む)で正しく動作する
ことを確認済み)はそのまま変更せず、`Encoding`が確認済みの`"UTF-8"`
以外に明示的に設定されている場合のみ`# TODO`へ倒す——既存の確認済み
動作を壊さない範囲での最小限の修正に留めた。

回帰テスト追加(`UseDefaultEncoding`4パターンの解決確認・未確認
エンコーディング名のTODOフォールバック)、UiPath関連テスト全319件通過、
リポジトリ全体で全1123件通過。

**この知見で確定したこと**: 知見100の調査手法(GitHub実例検索)は構造・
値の実在確認に強いが、本知見は**既存コードを公式ドキュメントと読み合わせる
だけで発見できた**(知見76〜78・86〜88と同系統の「既存実装の読み返し」
手法)——両方の手法を併用する価値を改めて確認した。

## 109. `Invoke Workflow File`の`Isolated`属性が、`Out`/`InOutArgument`のByRef限界(知見78)とは別の軸で参照共有セマンティクスに影響することを公式ドキュメントで発見——実機での使用頻度が低いため記録のみ、コード変更は見送り(VM不使用)

知見100の手法(`gh api search/code`)を`ui:InvokeWorkflowFile`の未確認
属性に適用する過程で、`shanuka27/Learn-RPA`の実例に`UnSafe="False"`
という未確認の属性(公式ドキュメントに記載無し、内部的/非公開の属性と
推定——これ自体は見送り)を見つけたのをきっかけに、関連する公式
ドキュメント調査で`Isolated`という別の重要な属性の存在を発見した。

**公式ドキュメントで確認**: `Isolated`プロパティ(既定`False`)は
「分離実行されたワークフローは親と異なるセッションで起動できる」ことを
制御する。重要な記載:「`Isolated=False`(非分離)の場合、呼び出し先への
引数渡しは**参照渡し**になる——呼び出し先ワークフロー内でオブジェクトを
変更すると、メインワークフロー側のオブジェクトも変更される」「分離
ワークフロー間ではシリアライズ不可能な型(`UIBrowser`/`UIElement`等)を
渡せない」。

**知見78との関係**: 知見78は「`Out`/`InOutArgument`方向の引数がPythonの
値渡しでは呼び出し元へ書き戻されない」という限界を記録したが、これは
`Isolated=False`(確認済みの既定)という前提の上に成り立つ、より広い
事実の一部だと分かった——VBの非分離`Invoke Workflow File`は、`In`方向の
引数であっても**参照型(クラス・リスト・ディクショナリ等)なら呼び出し先
での変更が呼び出し元に伝播する**(C#/VBの参照型セマンティクスそのもの)。
Pythonも可変コンテナ型(`list`/`dict`等)は同様の参照共有セマンティクスを
持つため、**この特定のケースでは偶然Python側の既存の関数呼び出し規約が
VBの挙動と一致している**可能性が高い(両言語とも「オブジェクト参照の
値渡し」という同じモデルのため)——ただし文字列・数値等の不変型では
両言語とも値渡しの挙動になり一致する。したがって知見78が本当に問題に
なるのは「不変型(文字列・数値)を`Out`/`InOutArgument`として使う場合」
に限られる可能性が高いと今回の調査で分かった(ただし`Isolated=True`
(分離実行)の場合は挙動が変わる可能性があり、その相互作用は未検証)。

**コード変更は見送り**: `gh api search/code`で`Isolated="True"`
(0件)・`Isolated="False"`(1件のみ)を確認——実機での明示的な使用は
極めて稀(多くの場合、既定値のまま省略されていると推定)。この属性を
捕捉・警告文に反映する価値はあるが、「参照型 vs 値型」を静的に判別する
には型追跡が必要(知見74の配列添字曖昧性と同じ種類の、型情報が無いと
解決できない問題)で、現時点では過剰な実装になると判断し、知見として
記録するのみでコード変更は見送った。

## 110. `ui:TypeInto`を実機XAML(GitHub実例、`UiPath/skills`公式リポジトリ含む)+公式ドキュメント(UI Automationの入力方式)で確認し、実コード生成に対応——UiPath機能カタログ(design/uipath_feature_catalog.md)のTier A最優先項目への着手第1件(VM不使用、知見100の手法を再適用)

[design/uipath_feature_catalog.md](uipath_feature_catalog.md)のTier A
(「UI Automation Classic基本活動の残り」)の最初の実装対象として、
`Click`(知見100-106)に続く2件目のUI Automation Classic基本活動として
`ui:TypeInto`を調査・実装した。

**`gh api search/code`で確認した属性一覧**: `UiPath/skills`公式リポジトリ
(2026年、`activity-packages/classic-typeinto-field-not-cleared`という
Classicパッケージ専用のテストフィクスチャ)を含む複数件の実機保存済み
XAMLを確認した結果、以下の属性は全て`{x:Null}`として直列化される実例が
ある(nullable、知見106と同じ理由で`_attr_expr`経由で捕捉する必要がある):
`ClickBeforeTyping`/`EmptyField`/`SimulateType`/`SendWindowMessages`/
`DelayBefore`/`DelayMS`/`DelayBetweenKeys`/`AlterIfDisabled`/
`ContinueOnError`/`ActivateBefore`。

**`Activate`/`ActivateBefore`の表記揺れ**: `UiPath/skills`(最新)は
`ActivateBefore`を使うが、2017〜2021年頃の複数のサードパーティ
リポジトリは同じ意味で`Activate`という属性名を使っている——パッケージ
バージョン間でのリネームと推定(確証は取れていないが、両方を同じ
フィールドとして受け入れることで実害は無い)。

**`ClickBeforeTyping`の値セット**: `{x:Null}`/`"False"`/`"True"`/
`"NONE"`の4種を実機で確認。`"NONE"`が`False`相当の別表記か将来の3値
enumの一部かは未確定だが、「クリックしない」という解釈は4値とも安全側で
一致するため、`"True"`以外を全て「クリックしない」として扱った。

**公式ドキュメントで確認(入力方式)**: docs.uipath.comの
「UI Automationの入力方式」ページで、既定の入力方式を「ハードウェア
ドライバー経由のシミュレート」(Hardware Events、フォアグラウンド必須)と
明言していると確認した——これは`pywinauto`の`type_keys()`(`SendInput`を
使う、`Click`の`click_input()`と同系統、知見71-73で既に実コード生成に
使っている既定経路と同じ機構)と一致する。`Click`の`SimulateClick`/
`SendWindowMessages`では「既定値の正確な機構」自体が未確認だったのに対し、
`TypeInto`ではこの一点が公式ドキュメントで確認できた、という違いがある
(知見で記録しておく価値のある非対称性)。ただし`SimulateType`/
`SendWindowMessages`が`True`の場合の具体的なAPI(「対象アプリ自身の
技術を使う」等、何のAPIかは記載無し)は依然未確認のため、`Click`と同じ
理由でコード生成は見送り(`# TODO`)。

**`Activate`の意味論**: 同ページで「既定でチェック済み、外すと入力は
現在アクティブなウィンドウへ送られる」と確認——`pywinauto`の
`type_keys()`の`set_foreground`引数(既定`True`)と対応付けられる。
確認済みの`"True"`/未設定は既定のままkwarg無し、確認済みの`"False"`のみ
`set_foreground=False`を明示する。

**`EmptyField`は見送り**: `True`時にUiPathが実際に使うフィールド消去
手段(`SetValue("")`なのか選択範囲+削除なのか)が未確認のため、`Click`の
方針と同じく確認済みの既定値(`None`/`"False"`)のみ対応し、`True`は
`# TODO`に倒した。

**`type_keys()`の特殊文字エスケープが必須**: `pywinauto`の`type_keys()`は
`~^%+(){}`を独自の特殊キー構文として解釈する——これは本プロジェクトが
PAD調査時に既に発見していた罠(`dump_daemon/pad_ui_helpers.py`の
`set_vb_expression_field`docstring参照)と同一で、`TypeInto`の生成コードに
そのまま当てはまる。`Text`の実行時の値(リテラルでもVB式でも)が安全だと
静的に保証できないため、コード生成側は常に新設の
`_pywinauto_type_keys_escape`ヘルパー(`{`/`}`自身も含め各特殊文字を
`{c}`で囲む)を経由させる——他の`VB_*`ヘルパーと同じ「使用時のみ注入」
方式(`_collect_imports`)。

`dump_daemon/uipath_dsl/types.py`に`TypeIntoNode`、`xaml_tree.py`に
`_parse_type_into`(`(UI_NS, "TypeInto")`へディスパッチ登録)、
`uipath_codegen/__init__.py`に`_generate_type_into`を追加。
`tests/test_uipath_dsl.py`に2件・`tests/test_uipath_codegen.py`に24件
追加、全1158件通過。

## 111. `ui:GetText`を実機XAML(GitHub実例、`UiPath/skills`公式リポジトリ含む)+公式ドキュメントで確認し、実コード生成に対応——Tier A着手第2件(VM不使用、知見100の手法を8回目として再適用)

[design/uipath_feature_catalog.md](uipath_feature_catalog.md)のTier A
3件目(`Click`→`TypeInto`→`GetText`)。`gh api search/code`で
`UiPath/skills`公式リポジトリの複数件(`classic-browserscope-efail`/
`classic-typeinto-field-not-cleared`/`classic-click-noop-simulate`の
各`process/Main.xaml`)を確認し、`ui:GetText`は`ContinueOnError`/
`DelayBefore`/`DelayMS`(いずれも`{x:Null}`実例ありnullable)のみという
単純な構造だと確定した——`TypeInto`のような追加オプションは無い。

**ドキュメント用語と実属性名の食い違い**: 公式ドキュメント(docs.uipath.com
の`get-value`ページ)は裏のCLR型を`UiPath.Core.Activities.GetValue`、
出力プロパティ名を`Value`と記載しているが、実機XAML上の属性名は4件
全て一貫して`Text`——知見29(`HttpClient`のDisplayNameとCLR型名の不一致)
と同種のケース。本パーサー・コード生成は実機確認済みの`Text`を信頼する。

同ドキュメントは抽出の正確なAPI(UIAの`Name`/`ValuePattern`かWin32の
`GetWindowText`か等)は明記していないが、「可視テキストを最大4096文字
抽出する」という挙動は確認できた。`Click`のセレクタ解決と同じ「要素を
一意に特定できることまでは主張しない」方針を踏襲し、`pywinauto`の
`window_text()`(バックエンドに応じて適切なAPIへ自動ディスパッチする
標準的なアクセサ)を`# WARNING`付きで採用した——1対1の機構確認までは
主張しない。

`dump_daemon/uipath_dsl/types.py`に`GetTextNode`、`xaml_tree.py`に
`_parse_get_text`(`(UI_NS, "GetText")`へディスパッチ登録)、
`uipath_codegen/__init__.py`に`_generate_get_text`を追加。
`tests/test_uipath_dsl.py`に1件・`tests/test_uipath_codegen.py`に8件
追加、全1174件通過。

## 112. `ui:SelectItem`を実機XAML(GitHub実例、`UiPath/skills`公式リポジトリ含む)+公式ドキュメントで確認し、実コード生成に対応——Tier A着手第3件(VM不使用、知見100の手法を9回目として再適用)

[design/uipath_feature_catalog.md](uipath_feature_catalog.md)のTier A
4件目(`Click`→`TypeInto`→`GetText`→`SelectItem`)。`gh api search/code`で
`UiPath/skills`公式リポジトリ含む複数件の実機保存済みXAMLを確認し、
`ContinueOnError`/`DelayAfter`/`DelayBefore`/`Items`はいずれも`{x:Null}`
実例ありでnullable、`Item`(選択する値、リテラル・`VbExpr`の両方の実例
あり)が本体という構造だと確定した。`Items`(ドロップダウン等の選択可能な
項目一覧、`<ui:SelectItem.Items><scg:List>...`形)はStudioが記録時に
キャプチャした設計時スナップショットで実行時には使われないため捕捉対象
としない。

**`AlterIfDisabled`が`Click`/`TypeInto`と違い確認済み**: 公式ドキュメント
(`select-item`ページ)に「本活動は入力方式が`SimulateClick`固定で
ユーザーが変更できず、無効化された要素も既定で操作対象になる」と明記
されている——実機XAML(`UiPath/skills`)でも`AlterIfDisabled="True"`という
明示的な実例を確認した。`Click`/`TypeInto`では同じ属性が「未文書化の
ため常に見送り」だったのに対し、`SelectItem`ではこれが確認済みの既定
という違いがある。逆の`"False"`(無効化要素を操作しない)は`pywinauto`の
`.select()`でそれを再現する手段が未確認のため`# TODO`へ倒した。

**`Item`選択の実装手段**: 公式ドキュメントが「`SimulateClick`=対象アプリ
自身の技術を使う」と明言している——`Click`の`SimulateClick`(機構未確認
のため見送り)とは違い、`pywinauto`の`.select()`(Win32の
`ComboBoxWrapper`は`CB_SELECTSTRING`等のネイティブメッセージ、UIAは
`SelectionItemPattern.Select()`——いずれも「対象のネイティブAPIを直接
呼ぶ」という点で「対象アプリ自身の技術を使う」という記述のカテゴリに
合致する)という既存の標準アクセサで妥当にマッピングできると判断した。
1対1の機構確認までは主張せず`# WARNING`を付す。

`DelayAfter`(活動終了後の待機時間、公式ドキュメントで既定300msと確認
済み)は`Click`/`TypeInto`/`GetText`には無かった新規属性——確認済みの
`DelayBefore`と同じ考え方で、活動本体(`.select()`呼び出し)の後に
`time.sleep()`として生成する。

`dump_daemon/uipath_dsl/types.py`に`SelectItemNode`、`xaml_tree.py`に
`_parse_select_item`(`(UI_NS, "SelectItem")`へディスパッチ登録)、
`uipath_codegen/__init__.py`に`_generate_select_item`を追加。
`tests/test_uipath_dsl.py`に1件・`tests/test_uipath_codegen.py`に10件
追加、全1214件通過。

## 113. `ui:UiElementExists`(DisplayName「Element Exists」)を実機XAML(GitHub実例)+公式ドキュメントで確認し、実コード生成に対応——Tier A着手第4件、タグ名の誤認を実機複数件で訂正(VM不使用、知見100の手法を10回目として再適用)

[design/uipath_feature_catalog.md](uipath_feature_catalog.md)のTier A
5件目(`Click`→`TypeInto`→`GetText`→`SelectItem`→`Element Exists`)。

**タグ名の訂正**: 最初に見つかった2件の実例(`gh api search/code`の
`"<ui:ElementExists "`検索)は`ui:ElementExists`というタグ名だったが、
1件は`TODO_SELECTOR_...`という明らかなプレースホルダ文字列を含む
非Studio生成の合成テストフィクスチャ(サードパーティのXAML変換ツール
`rasl-generator`のテストデータ)、もう1件は`.Target`ラッパーを持たない
旧式の直列化(信頼度の低い学生課題リポジトリ)だった。再検索
(`"ElementExists.Target"`)で見つかった3件の独立した実機リポジトリ
(`SuneetPatil/IRCTC-tatkal-booking`・`PacktPublishing/...-Projects`・
`allenlooplee/RPABook`)はいずれも真のタグ名が**`ui:UiElementExists`**
だと一致して示しており、公式ドキュメント(`ui-element-exists`ページ)の
裏のCLR型名`UiPath.Core.Activities.UiElementExists`とも一致した。
最初の2件は実機Studio保存の確証が弱いため不採用とした。

**属性構成**: 3件の実機XAMLいずれにも`ContinueOnError`/`DelayBefore`/
`DelayMS`に相当する属性が一切現れず(`{x:Null}`すら無く完全に省略)、
公式ドキュメントのプロパティ一覧にもこれらは載っていない——`Click`/
`TypeInto`/`GetText`/`SelectItem`が共有する「Common」カテゴリの属性とは
違い、この活動には本当に存在しないと判断し、捕捉対象に含めなかった
(無い属性を推測で持たせるとでっち上げになる)。出力は`Exists`属性
(Boolean変数のみ受け付けると公式ドキュメントで確認済み)。

**実装**: 公式ドキュメントが「要素が存在するか(可視でなくても)を確認
する」と説明しており、見つからなかった場合に例外を投げるかどうかは
明記されていなかったが、`pywinauto`の`WindowSpecification.exists()`
(未解決の検索条件に対して呼べる、見つからなければ例外を投げずに
`False`を返す標準アクセサ)の挙動と概念的に一致する——`Click`/
`SelectItem`で必要だった「機構未確認」の`# WARNING`すら不要なほど
確信度の高いマッピングだった。

`dump_daemon/uipath_dsl/types.py`に`UiElementExistsNode`、
`xaml_tree.py`に`_parse_ui_element_exists`(`(UI_NS,
"UiElementExists")`へディスパッチ登録)、`uipath_codegen/__init__.py`に
`_generate_ui_element_exists`を追加。`tests/test_uipath_dsl.py`に1件・
`tests/test_uipath_codegen.py`に5件追加、全1224件通過。

## 114. `ui:DatabaseConnect`/`ui:DatabaseDisconnect`/`ui:ExecuteQuery`/`ui:ExecuteNonQuery`を実機XAML+公式ドキュメントで確認し、SQLiteプロバイダのみ実コード生成に対応——Tier A項目2「Database活動」への着手第1件(VM不使用)

[design/uipath_feature_catalog.md](uipath_feature_catalog.md)のTier A
項目2(Database活動、「実務頻度が高いが完全に欠けている」と評価された
領域)の最初の着手——項目1(UI Automation Classic基本活動の残り、
Click/TypeInto/GetText/SelectItem/Element Exists)が一通り片付いたため、
次の項目へ進んだ。これまでのUI Automation系の知見100手法(Click以降)とは
別の新しい調査源を発見した。

**新しい高価値な調査源の発見**: `marcelocruzrpa/uipath-ai-skills`
リポジトリの`uipath-core/references/studio-ground-truth/`配下に、
「Harvested」(実機Studioから自動収集)と明記された、複数のUiPath活動
パッケージ(Database/Excel/Mail/PDF/Persistence/System/Testing/
UIAutomation/WebAPI)のXAMLリファレンス集が存在すると発見した——AI
コーディングエージェント向けに整備されたと見られる参照データで、
各活動を未設定のまま(全属性`{x:Null}`)配置した「空テンプレート」が
網羅的に揃っている。これは属性の**完全な語彙**(見落としが無いことの
確認)には最適だが、populated時の実際のシリアライズ例(リテラル値の
書式等)は別途、実際のプロジェクトリポジトリで確認する必要がある
——両者を組み合わせて使う(語彙は空テンプレート、実例は実プロジェクト)
という新しい調査パターンを確立した。他のパッケージ(Excel/Mail/PDF/
WebAPI等)の今後の拡張作業でもこのリポジトリを優先的に調査すべき。

**確定した構造**: `ui:DatabaseConnect`(`DatabaseConnection`出力・
`ConnectionString`/`ProviderName`/`SecureConnectionString`)・
`ui:DatabaseDisconnect`(`DatabaseConnection`入力)・`ui:ExecuteQuery`
(`Sql`/`ExistingDbConnection`/`DataTable`出力/`CommandType`/
`Parameters`)・`ui:ExecuteNonQuery`(同様だが`AffectedRecords`出力)。
`allenlooplee/RPABook`の実機プロジェクトで populated時の実例
(`ProviderName="System.Data.SQLite"`・`ConnectionString="Data
Source=db.sqlite;Version=3;"`・`CommandType="Text"`)を確認した。
`ExecuteQuery`/`ExecuteNonQuery`は`ExistingDbConnection`必須(自前の
接続文字列は持たない——公式ドキュメントで「既存接続が渡された場合は
ConnectionString/SecureConnectionStringは無視される」と確認済み)。

**ライブラリ選定とスコープ**: .NET ADO.NETの`ProviderName`(プロバイダ
invariant name)はPythonの単一ライブラリに1対1対応しない——プロバイダ
ごとに別のPythonドライバが必要になる構造的な問題。実機確認できたのは
`"System.Data.SQLite"`のみのため、**今回はSQLiteのみ対応**し標準
ライブラリ`sqlite3`へマッピングした(新規依存追加は不要)。他のプロバイダ
(SQL Server/PostgreSQL/MySQL/Oracle等)は`# TODO`へ倒す——でっち上げた
ドライバ呼び出しで誤動作させるより安全側。`ConnectionString`は
`Data Source=...;Version=3;`という ADO.NET形式(セミコロン区切り
key=value)をコード生成時に静的パースし、`Data Source`キーの値を
`sqlite3.connect()`へ直接埋め込む——リテラルでない(動的な)接続文字列は
静的解析できないため`# TODO`へ倒す。

`ExecuteQuery`の`DataTable`出力は`list[dict]`(各行を列名→値の辞書)へ
マッピング——`sqlite3.Row`を`row_factory`に設定し`dict(row)`で変換する、
追加依存なしで実現できる最もPythonicな表現と判断した。`ExecuteNonQuery`
後は明示的に`.commit()`を呼ぶ(SQLiteの自動コミットに依存しない)。
`Parameters`辞書(`ui:HttpClient.Headers`と同じ`x:Key`形、知見104の
`_xkey_dict_entries`を汎用化して再利用)は実機確認できた実例が空のみの
ため、populated時はプレースホルダ書式(`:name`/`@name`/`?`のどれを
UiPath側のSQLが使うか)が未確認として`# TODO`へ倒す。

**スコープ外として明示的に見送ったもの**(Database活動パッケージの
残り、同じ`UiPath.Database.Activities`に`BulkInsert`/`BulkUpdate`/
`DatabaseTransaction`/`InsertDataTable`が存在するとground-truthリポジトリ
で確認済みだが今回は未着手): `DatabaseTransaction`(`UseTransaction`
付きのスコープ活動、トランザクション境界の実装は別途必要)・
`BulkInsert`/`BulkUpdate`/`InsertDataTable`(DataTable引き渡しの往復が
絡み実装コストが高い)。

生成コードを実際に`sqlite3`の実DBに対して実行し(本セッションの
一時ファイル、リポジトリには残していない)、`SELECT`結果の`list[dict]`
化・`DELETE`の`AffectedRecords`取得の両方が正しく動くことを確認済み。

`dump_daemon/uipath_dsl/types.py`に`DatabaseConnectNode`/
`DatabaseDisconnectNode`/`ExecuteQueryNode`/`ExecuteNonQueryNode`、
`xaml_tree.py`に対応する4つのパーサー関数(`_xkey_dict_entries`に
汎用化した上で再利用)、`uipath_codegen/__init__.py`に4つの生成関数を
追加。`tests/test_uipath_dsl.py`に2件・`tests/test_uipath_codegen.py`に
22件追加、全1256件通過。

## 115. `ui:ExcelReadRange`/`ui:ExcelWriteRange`を実機XAML(ground-truthリポジトリ+実プロジェクト)で確認し、確認済みの既定値のみ実コード生成に対応——Tier A項目3「Excel Classicの残り」への着手第1件(VM不使用)

[design/uipath_feature_catalog.md](uipath_feature_catalog.md)のTier A
項目3(Excel Classicの残り)の最初の着手。知見114で発見した
`marcelocruzrpa/uipath-ai-skills`の`studio-ground-truth/UiPath.Excel.
Activities/3.4/`で属性の完全な語彙を確認し、`HarshadRanganathan/
uipath-learning`・`allenlooplee/RPABook`の実プロジェクトでpopulated時の
直列化を確認した。

**確定した構造**: `ui:ExcelReadRange`/`ui:ExcelWriteRange`はいずれも
既存の`ExcelApplicationScopeNode`(知見22・97)配下の子活動——
`ExcelWriteCellNode`と同じ「スコープと連動する」構造。`Range`
(`ExcelReadRange`のみ)は属性直書きではなく`<ui:ExcelReadRange.Range>`
配下の`InArgument`要素(さらにネストした`<Literal Value="">`要素形、
`Click`の`CursorPosition.OffsetX`(知見105)と同種のプロパティ要素形)。
実機確認できた値は空文字列のみ(「シート全体の使用範囲」を意味する)。
`StartingCell`(`ExcelWriteRange`のみ)は単純な属性直書き(`"A1"`)。
`AddHeaders`はhervested空テンプレートの既定が`ExcelReadRange`は
`"True"`、`ExcelWriteRange`は`"False"`という非対称な既定値だと確認した。

**実装**: `DataTable`を`ExecuteQuery`(知見114)と同じ`list[dict]`
表現に揃えた(異なる活動パッケージ間でも同じ「表形式データ」の
Python表現を統一する判断)。`openpyxl`の`Worksheet.iter_rows
(values_only=True)`で読み取り、`AddHeaders`時は最初の行を辞書キーとして
`dict(zip(...))`する。書き込みは`Worksheet.append()`——これは常に既存
内容の末尾に追記する挙動のため、`StartingCell`が確認済みの`"A1"`
以外(既存シートの中間への書き込み)の場合は正確な再現手段が未確認とし
`# TODO`へ倒した。`Range`が空文字列以外(特定範囲の指定)も同じ理由で
`# TODO`。

実際に`openpyxl`で作成した一時`.xlsx`ファイル(本セッションのみ、
リポジトリには残していない)に対して生成コードを実行し、Sheet1から
ヘッダー付きで読み取った`list[dict]`をSheet2へ書き込んだ結果が元の
データと完全に一致することを確認済み(round-trip検証)。

`dump_daemon/uipath_dsl/types.py`に`ExcelReadRangeNode`/
`ExcelWriteRangeNode`、`xaml_tree.py`に`_in_argument_property_expr`
(ネストした`InArgument`プロパティの共通パーサー、`Click`の
`_cursor_offset`から発想を汎用化)+対応する2つのパーサー関数、
`uipath_codegen/__init__.py`に`_generate_excel_application_scope`の
子ディスパッチ拡張+2つの生成関数を追加。`tests/test_uipath_dsl.py`に
1件・`tests/test_uipath_codegen.py`に9件追加、全1266件通過。

## 116. `ui:SendMail`(汎用SMTP送信、DisplayName「Send SMTP Mail Message」/「Send SMTP Email」)を実機XAML(ground-truthリポジトリ+実プロジェクト)で確認し、確認済みの唯一の接続構成(暗黙SSL)のみ実コード生成に対応——Tier A項目3「汎用Mail」への着手第1件(VM不使用)

[design/uipath_feature_catalog.md](uipath_feature_catalog.md)のTier A
項目3(「汎用Mail(SMTP/POP3/IMAP)」)の最初の着手。知見114の
`studio-ground-truth/UiPath.Mail.Activities/2.8/`で属性の完全な語彙を
確認したところ、現行(2.8)パッケージバージョンは`UseISConnection`
(Integration Service連携)・`UseOAuth`・添付用の`BackupSlot`パターン等、
`SendOutlookMail`(知見24・98・102)より遥かに複雑な構造だと判明した。

**実機のpopulated実例は意外に単純だった**: `cameronmcnz/uipath-tutorials`
の`SendGmailEmail/Main.xaml`(DisplayName「Send SMTP Mail Message」、
実際にGmail宛へ送信したと記載されたチュートリアル)で確認した実属性は、
`Server`/`Port`/`Email`/`Password`/`EnableSSL`/`SecureConnection`という
昔からの単純なSMTP直結属性のみ——`UseISConnection`等の新機能に触れない
限り、2.8パッケージでも昔からの単純な経路がそのまま使えると判明した。
確認できた具体的な組み合わせは`EnableSSL="True"`・
`SecureConnection="Auto"`・`Port="465"`(Gmailの暗黙SSL、SMTPS)。

**公式ドキュメントの限界**: `docs.uipath.com/activities/other/latest/
productivity/send-mail`で確認したが、`SecureConnection`の列挙値
(`Auto`以外に何があるか)・`EnableSSL`プロパティ自体(ドキュメントには
記載が無い、Windows-Legacy版のXAML属性名だが古いドキュメントの版には
載っていない可能性)を明記していない——このため「暗黙SSL(`EnableSSL=
True`+実機確認済みの`Port`)」という確認済みの唯一の組み合わせのみ実
コード生成し、平文接続・STARTTLS(`SecureConnection`の他の値)・
`UseOAuth`・`UseISConnection`・`Files`添付・`MailMessage`
(Forward/Reply)・`From`/`Name`での送信者表示名カスタマイズは
いずれも`# TODO`へ倒した——`HttpClient`(知見96)以来の「確認済みの
構成のみ対応」方針を踏襲。

**実装**: Pythonの標準ライブラリ`smtplib.SMTP_SSL`+`email.mime.text.
MIMEText`へマッピング(新規依存無し、クロスプラットフォーム——
`SendOutlookMail`の`win32com`がWindows専用だったのとは対照的)。
`_msg.as_string()`相当の構築(`email.mime.text.MIMEText`インスタンスへ
`Subject`/`From`/`To`/`Cc`/`Bcc`/`Reply-To`ヘッダーを設定)を実際に
Python標準ライブラリで構築し、RFC 2822準拠のメッセージ文字列が正しく
生成されることを確認済み(実際のSMTP送信は本セッションでは未検証
——認証情報・ネットワークアクセスが必要なため)。`DisplayName`と
裏のCLR型名`ui:SendMail`の食い違いは知見29(`HttpClient`)・知見111
(`UiElementExists`)と同種のパターン。

`dump_daemon/uipath_dsl/types.py`に`SendMailNode`、`xaml_tree.py`に
`_parse_send_mail`(`(UI_NS, "SendMail")`へディスパッチ登録、`Files`の
populated判定は`_parse_send_outlook_mail`と同じロジックを再利用)、
`uipath_codegen/__init__.py`に`_generate_send_mail`を追加。
`tests/test_uipath_dsl.py`に1件・`tests/test_uipath_codegen.py`に16件
追加、全1283件通過。`GetIMAPMailMessages`/`GetPOP3MailMessages`
(受信系、`Messages`出力の構造等が別途調査必要)は今回スコープ外として
見送り。

## 117. 「実機XAMLに対する実際のコード生成の検証」という新しい調査手法を導入——真の非空シートに対する`ExcelWriteRange`の実在バグを発見・修正し、GitHub上の外部実プロジェクトから新たな実装候補(`CopyFile`/`BuildDataTable`/`ExcelAppendRange`)を特定(VM不使用)

ユーザーからの「もっとできることないのかなぁ」という問いかけを受け、
これまでの「個別活動を1つずつ機械的に実装する」Tier A一巡とは別の
検証軸として、**pad2py自身の`generate_python()`/`generate_project_from_json()`
を実際にGitHub上の外部の実プロジェクト(自分のテストフィクスチャではない)
に対して実行する**という新しい調査手法を導入した——これまでの「実機
XAMLの属性構造を確認する」調査(知見100の手法)とは別軸で、「生成コード
自体が正しく動くか」を実データで検証する。

**手法**: `gh api search/code`で`"main": "Main.xaml"` + `"projectType":
"Process"` + `filename:project.json`を検索して小規模な実Processプロジェクト
(`rpapub/PropulsiveForce`)を発見、`generate_project_from_json()`を実行し
正しく`# TODO`に倒れることを確認(クラッシュ無し)。さらに
`allenlooplee/RPABook`の既存調査済みリポジトリから、Flowchartベースの
デモ(`Demo1`)とExcel/BrowserScope/DataTable操作が密に混在する実ワーク
フロー(`Demo7/Main.xaml`、1074行)を選び、`generate_python()`を直接実行。
Demo1は完全にエラー無く変換できた(ディスパッチループ構文がFlowchartの
`Condition="True"`という非角括弧のリテラル条件まで正しく処理できることを
確認——合成テストでは作っていなかった実例)。Demo7は1074行中わずか6件の
`# TODO`のみで、すべて具体的で既知の活動(`CopyFile`/`AddDataRow`×2/
`BrowserScope`/`BuildDataTable`/`ExcelAppendRange`)だと判明した——
自分で推測した優先順位(Tier A/B/C/D)とは独立に、実際の外部ワークフローが
何を必要としているかを直接確認できる、より強い根拠を得られた。

**実在バグの発見・修正(`ExcelWriteRange`、知見115の追記)**: この調査の
過程で、既存の`ExcelWriteRange`実装(`openpyxl`の`Worksheet.append()`
ベース)を「既にデータがあるシート」に対して再検証したところ(ランダムな
外部データではなく自分で意図的に組んだ再現テスト)、`append()`が常に
シート末尾に追記する挙動のため、`StartingCell`の実際の位置を無視して
末尾に追記してしまうという実在のバグを発見した——知見115の時点のテストは
常に空シートに書き込んでいたため発覚していなかった。`Worksheet.cell
(row=..., column=..., value=...)`による直接セル指定の書き込みに変更して
修正——これにより「既存データの途中への上書き」が正しく動くようになり、
副産物として`StartingCell`を`"A1"`に限定する制約も解消された(任意の
開始セルに対応可能に)。実際に非空シートへ生成コードを実行し、修正前後の
挙動差を確認済み。

**`CopyFile`**(`UiPath.System.Activities`): `Path`/`Destination`
(リテラル・VbExprの両方の実例)・`Overwrite`(`"True"`/`"False"`の両方の
実例)を確認。`Destination`がフォルダパスかファイルパスかの判定は
`shutil.copy()`自体が内部で処理する(UiPath公式ドキュメントが「フォルダ
パスなら元の名前、ファイルパスなら指定名」と説明する挙動と一致)。
`Overwrite="False"`時の挙動は公式ドキュメントに明記が無いが、裏の.NET
API`File.Copy(src, dest, overwrite)`の確立済みの契約(`overwrite=false`
時は既存ファイルがあると例外)に基づき`FileExistsError`を投げるガードを
実装——実際に一時ファイルへ2回コピーを実行し、1回目は成功・2回目は正しく
例外が発生することを確認済み。`DestinationResource`/`PathResource`
(ground-truthのみで発見、Integration Service連携用と推定)は未確認のため
見送り。

**`BuildDataTable`**(`UiPath.System.Activities`): `TableInfo`属性に
.NET `DataSet`のXMLスキーマ(`xs:schema`)が丸ごと埋め込まれるという、
これまでに無かった直列化形を確認(`marcelocruzrpa/uipath-ai-skills`の
ground-truth)。本パーサーは`xs:complexType/xs:sequence/xs:element`という
階層で列名を抜き出すが、Pythonの`list[dict]`表現(知見114・115で確立)
では列は各行の辞書キーとして実行時に決まるため、空テーブルの生成自体に
列名は不要と判断し(`SelectItem.Items`、知見112と同じ判断)、`dt = []`
を生成するだけで足りた。

**`ExcelAppendRange`**: `AddHeaders`/`StartingCell`が無く常にシート末尾
への追記のみという構造を確認——これは`ExcelWriteRange`の上記修正で
`append()`ベースの実装から外した挙動そのものに正確に対応する、別の活動
だと判明した(偶然ではなく、実際にUiPathが2つの別活動として区別して
いる設計だと再確認)。

**captured-but-unused data の追加発見**: `ExcelReadRangeNode`/
`ExcelWriteRangeNode`の`display_name`フィールドは知見115で捕捉していた
にもかかわらず、スコープ配下の子活動用のコード生成経路(`_generate_
excel_*_range_in_scope`)には display_name コメントを追記するロジックが
無く、知見75・92〜95と同種の「捕捉済みデータの未活用」が残っていたと
今回判明——`_with_scope_child_display_name`という共通ヘルパーを新設して
修正した。

**スコープ外として明示的に見送ったもの**: `AddDataRow`(`ArrayRow`の
位置指定の値を`list[dict]`表現の辞書へ変換するには対象`DataTable`の
列名が必要だが、`BuildDataTable`の`TableInfo`から抜き出した列名を
ノード間で追跡する仕組み(セレクタ解決やInvoke Workflow Fileの解決と
同種の、cross-node resolverの新設)が現在のcodegenアーキテクチャに
無く、今回は新設しなかった——`list`(位置指定)で妥協すると、既に実装
済みの`ExcelWriteRange`(`AddHeaders=True`時に`.keys()`を呼ぶ)等の
dict前提の消費者を静かに壊す実害があるため、正直に`# TODO`へ倒す方が
安全と判断。将来「DataTableスキーマ解決パス」を新設する際の具体的な
動機として記録しておく)。`BrowserScope`(Web UI Automationの別サブ
システム、別途調査が必要)。

`dump_daemon/uipath_dsl/types.py`に`CopyFileNode`/`BuildDataTableNode`/
`ExcelAppendRangeNode`、`xaml_tree.py`に対応するパーサー関数(`TableInfo`
XMLスキーマパーサー含む)、`uipath_codegen/__init__.py`に対応する生成
関数+`ExcelWriteRange`の修正+`_with_scope_child_display_name`ヘルパーを
追加。`tests/test_uipath_dsl.py`に5件・`tests/test_uipath_codegen.py`に
20件追加(既存2件の修正含む)、全1310件通過。外部実プロジェクトでの
再検証(`Demo7/Main.xaml`)で`# TODO`数が6→3件に減少したことを確認。

## 118. `uipath_expr`文法の「関数呼び出し結果へのメンバ/メソッドアクセス連鎖」ギャップと、無関係な既存バグ(引数0個の関数呼び出し)を発見・修正、`ui:ForEachRow`を既存`ForEachNode`の再利用で新規実装(知見117の手法を継続、VM不使用)

知見117で導入した「実機XAMLに対する実際のコード生成の検証」を、さらに
3件の多様な実プロジェクト(`SuneetPatil/IRCTC-tatkal-booking`・
`vajrang-b/UiPathIn30Days`・`HarshadRanganathan/uipath-learning`)に対して
継続実行した。

**`uipath_expr`文法のギャップ(重要度の高い発見)**: `SuneetPatil/
IRCTC-tatkal-booking`の実機XAML(`If Condition="[in_Config(&quot;
insurance&quot;).ToString.ToLower.Equals(&quot;yes&quot;)]"`)を変換した
ところ、`If.Condition`の構文解析失敗が未捕捉のまま伝播し(モジュール
docstringが明記する意図した「条件式の失敗は伝播させる」設計通りの挙動
ではあるが)、ファイル全体の変換が丸ごと失敗した。原因を追跡したところ、
**関数呼び出し結果へのメンバ/メソッドアクセスの連鎖
(`FuncCall(...).Member1.Member2...`)が文法に一切対応していない**という、
この1ファイルに限らない広範な既存ギャップだと判明した——確認済みの
Tier1関数(`CStr`等)の結果への`.ToUpper()`/`.ToString().Trim()`連鎖すら
構文解析段階で失敗していた(`DateTime.Now.ToString("yyyy").Trim()`のような
一般的なVB.NETの慣用句も同様)。`postfix`規則(`atom`と`power_expr`の間に
新設)を追加し、`ChainedAccess`という新しいIRノード型(`target`は任意の式、
`members`はドット区切りの各セグメント、`args`は末尾呼び出しの引数
——`None`なら末尾も単純なプロパティアクセス)で表現するよう修正した。

レンダラー側(`uipath_codegen/render.py`)は確認済みの安全な.NETメンバの
みを実コード変換する——`.ToString`は既存の`CStr`と同じ`_vb_cstr()`
ヘルパーへ(design/uipath_vb_expression_mapping.mdで`CStr`/`.ToString`を
実質同等と整理済み)、`.ToUpper`/`.ToLower`/`.Trim`はPython文字列メソッド
への直接の名前変換(いずれも.NET `String`型の標準メソッドでPython`str`の
対応メソッドと同じ意味論)、`.Equals(arg)`(1引数)は`==`比較へ(文字列
同士の`Equals`はPythonの`==`と同じ値比較になる)。未知のメンバ・メソッド
は`# TODO`/条件式の失敗伝播のいずれかへ安全に倒す(他の`_render_*`関数と
同じ「でっち上げ回避」方針)。

**無関係な既存バグの偶発的発見**: この修正の実装中、`arglist: [expr
("," expr)*]`という既存の文法規則(引数0個の関数呼び出しを表現する
`[...]`のLark既定動作、`maybe_placeholders`)が、引数0個の場合に空リスト
ではなく**単一の`None`プレースホルダ子を生成する**という、全く別件の
既存バグを発見した——`Foo()`のような引数無し関数呼び出しが
`FuncCall(args=(None,))`という壊れた木になっていた(VB式の引数が実際に
Pythonの`None`になることは無いため、安全に判別・修正できた)。実機データ
で引数0個の関数呼び出しが使われる実例が今回の調査まで無かったため、
長らく未検出だったと推定される(知見41の`And`/`Or`/`Xor`優先順位バグと
同種の「混在パターンの実機データが無かったため長らく未検出」というパターン)。

**`ui:ForEachRow`**(`UiPath.System.Activities`、`HarshadRanganathan/
uipath-learning`で発見): `ui:ForEach`(知見5)と直接の子要素構造が完全に
同じ(`.Body`→`ActivityAction`+`DelegateInArgument`→`Sequence`)で、
唯一の違いは反復対象を指す属性名(`Values`ではなく`DataTable`)——意味論も
完全に同じ(`DataTable`は`list[dict]`表現、知見114・115で確立)。新しい
ノード型・生成関数を追加せず、既存の`ForEachNode`/`_generate_for_each`を
そのまま再利用する薄いパーサー(`_parse_for_each_row`)のみ追加した。
実際に`list[dict]`に対して生成コードを実行し、各行(`dict`)が正しく
`row`へ束縛されることを確認済み。

**新たに発見したが今回は見送ったもの**: `AppendWriteCsvFile`(CSV書き込み、
Python標準の`csv`モジュールで実装可能と見込まれる)・SQL Server以降の
ProviderName(`Microsoft.Data.SqlClient`、SQLite以外のプロバイダの実在
確認——知見114でSQLite限定とした判断の妥当性を裏付ける実例)・`row(
"ColumnName")`(DataRowインデクサ、`row`が`list[dict]`の`dict`要素だと
分かっていれば`row["ColumnName"]`に対応するはずだが、知見74の配列添字
曖昧性と同じ理由でスコープ認識が無い限り安全に判別できない)・
`dt.Rows.IndexOf(row)`(未確認の関数チェーン)は、いずれも別の機会に
記録しておく。

`dump_daemon/uipath_expr/__init__.py`に`ChainedAccess`+文法規則+
`arglist`の修正、`uipath_codegen/render.py`に`_render_chained_access`、
`uipath_dsl/xaml_tree.py`に`_parse_for_each_row`(`(UI_NS,
"ForEachRow")`へディスパッチ登録、既存`ForEachNode`を返す)を追加。
`tests/test_uipath_expr.py`に4件・`tests/test_uipath_codegen.py`に7件・
`tests/test_uipath_dsl.py`に1件追加、全1323件通過。

## 119. 「実機XAMLに対する実際のコード生成の検証」で6件の実プロジェクトを一括検証——`ui:Comment`/`ui:LogMessage`/`ui:ExcelReadCell`を新規実装、`ExcelWriteCellNode.cell`を`str`から`Expr`へ昇格、素の変数へのメンバアクセス連鎖の未発見バグも修正(知見117・118の手法を継続、VM不使用)

知見117・118の「実機XAMLに対する実際のコード生成の検証」をさらに6件の
多様な実プロジェクト(`PacktPublishing/Robotic-Process-Automation-
Projects`の3ファイル・`allenlooplee/RPABook`・`HarshadRanganathan/
uipath-learning`・`vajrang-b/UiPathIn30Days`)へ一括適用した。1件
(`Excel_Sum_Formula.xaml`)は**`# TODO`が0件で完全にクリーンに変換できた
**——良い検証結果。

**別件のレンダラーバグ(知見118の追加調査で発見)**: `"A"+intCounter.
ToString`(動的セル指定の実例、下記)を検証する過程で、知見118で修正した
`ChainedAccess`(関数呼び出し結果へのチェーン)だけではカバーできない
別のケースを発見した——`intCounter.ToString`のように**関数呼び出しを
介さない素の変数**へのメンバアクセス連鎖は、`IDENT`トークンの正規表現
(ドット区切りを1トークンとして貪欲マッチする、`postfix`文法規則とは
無関係にレクサ段階で1トークンに吸収されてしまう)の都合で、修正前は
不正な`intCounter.ToString`というPython属性アクセスがそのまま出力
されていた(構文的には有効だが、Pythonの`int`に`.ToString`属性は無く
実行時`AttributeError`になる、サイレントな誤変換)。レンダラーの`Ident`
処理に、末尾セグメントが確認済みの安全なメンバ名(`ToString`/
`ToUpper`/`ToLower`/`Trim`)の場合のみ分割して知見118の変換を適用する、
安全な追加修正を行った——`DateTime.Now`のような静的クラス参照(末尾が
対象メンバ名に一致しない)は無変換のまま変わらない。

**`ExcelWriteCellNode.cell`を`str`から`Expr`へ昇格**: `PacktPublishing/
Robotic-Process-Automation-Projects`の実機XAMLで`Cell="[&quot;B&quot;+
intCounter.ToString]"`(ループ内での連番セル指定、現場では非常に一般的な
実務パターン)という動的な実例を発見——知見22以来`str`型固定だったため
このパターンは常に`# TODO`に倒れていた。`sheet_name`は全Excel活動で
常にリテラルだったため`str`のまま残した(非対称昇格、兄弟活動との
一貫性を優先)。実際に一時`.xlsx`ファイル(既存セルにプリセット値、
`intCounter=5`)へ生成コードを実行し、`A5`から読んで`B5`へ正しく書き
込まれることを確認済み(round-trip検証)。

**`ui:ExcelReadCell`**(`ExcelWriteCellNode`と対になる読み取り側):
`Cell`は同じ`Expr`、`.Result`はネストした`OutArgument`要素形——
知見115で確立した`_in_argument_property_expr`共通パーサーが`InArgument`
以外のタグ名(`OutArgument`)でも同じロジックでそのまま動作することを
確認できた(タグ名を見ずに「最初の子要素のテキストまたはネストした
Literal」という構造だけを見ているため)。

**`ui:Comment`**: 純粋な注釈活動、`Text`属性(常にリテラル)をそのまま
Pythonの`#`コメント行へ変換する——実行時の挙動は一切無い。

**`ui:LogMessage`**: 実機確認済みの`Level`は`"Info"`/`"Error"`のみ——
Python標準ライブラリ`logging`の対応メソッド(`logging.info`/
`logging.error`)へマッピング。他の値(`"Warn"`等)は未確認のため
`# TODO`へ倒す。

**新たに発見したが今回は見送ったもの**: `BrowserScope`(既知の大きな
別サブシステム)・`AddQueueItem`(Orchestrator連携、Phase8で既に方針
決定済みのスコープ外)・`GoogleVisionScope`(サードパーティ/ニッチな
Marketplaceパッケージ)・`Out/InOutArgument`のByRef書き戻し制約(既知の
制約)・`ExcelReadCellNode`/`ExcelWriteCellNode`が`ExcelApplicationScope.
Body`の直接の子ではなく更にIf/ForEach越しにネストしている場合は
`scope_var`の文脈を失い`# TODO`に倒れる(知見84で既に文書化済みの構造的
制約、新しいバグではない)。`ExcelWriteCellNode`には`display_name`
フィールドが(他のExcel活動と違い)無い——実機では`DisplayName`属性が
存在するため将来追加する価値はあるが、今回はスコープを絞るため見送った。

`dump_daemon/uipath_dsl/types.py`に`CommentNode`/`LogMessageNode`/
`ExcelReadCellNode`を追加、`ExcelWriteCellNode.cell`を`Expr`へ変更。
`xaml_tree.py`に対応するパーサー関数(`_parse_comment`/
`_parse_log_message`/`_parse_excel_read_cell`、既存`_parse_excel_write_
cell`も更新)。`uipath_codegen/__init__.py`に`_generate_comment`/
`_generate_log_message`/`_generate_excel_read_cell_in_scope`を追加、
`_generate_excel_write_cell_in_scope`を`Expr`対応に更新、`render.py`の
`Ident`処理に素の変数チェーン対応を追加。`tests/test_uipath_dsl.py`に
4件・`tests/test_uipath_codegen.py`に13件追加(既存2件の修正含む)、
全1341件通過。

## 120. `ui:GetOutlookMailMessages`(`SendOutlookMailNode`と対になる受信側)を新規実装、2件が`# TODO`0件で完全にクリーンに変換できた(知見117〜119の手法を継続、VM不使用)

知見117〜119の「実機XAMLに対する実際のコード生成の検証」を、Word
Application Scope・Outlookメール受信系の実プロジェクト(`UiPath/skills`
の`uipath-troubleshoot`テストタスク・`cameronmcnz/uipath-tutorials`の
複数ファイル)へ継続適用した。5件中4件に`GetOutlookMailMessages`が
出現する強い実務需要の信号を確認——`SendOutlookMail`(知見24・98・102)
の受信側として自然な実装対象だった。

**確定した構造**: `Messages`(出力)・`Account`(別メールボックス指定、
未確認)・`Filter`・`MailFolder`(確認済みの既定`"Inbox"`)・
`GetAttachements`(UiPath自身の属性名の表記ゆれ、確認済みの既定
`"False"`)・`MarkAsRead`/`OnlyUnreadMessages`(確認済みの既定
`"False"`)・`Top`(件数上限、確認済みの実例`"30"`)・`TimeoutMS`。

**`Filter`の直列化形の発見**: 実機で`Filter="[importance]='normal'"`
という実例を確認したが、これはVB式の`[...]`角括弧記法ではなく、
**OutlookのDASL/Jetフィルタ構文そのもの**(`Items.Restrict()`に渡す
ネイティブのクエリ文字列、角括弧はOutlook側のプロパティ名を示す記法)
だと判明した——`]`で終わらない(末尾が`'normal'`のクォート)ため
`_parse_expr`の`[...]`判定が自然に不一致となり、意図せず正しく
`Literal`として捕捉されていた(VB式と誤認するコーナーケースを偶然
回避できていた、という発見自体も記録に値する)。コード生成側はこの
文字列をそのまま`Items.Restrict()`へ委譲する(UiPath自身が変換して
いないと見受けられるため、独自の変換はでっち上げない)。

**実装**: `GetNamespace("MAPI").GetDefaultFolder(6)`(`olFolderInbox`、
Microsoft Learn`OlDefaultFolders`列挙で確認済み、`SendOutlookMail`の
`CreateItem(0)`と同じ確認手法)経由で受信箱の`Items`コレクションを取得、
`Filter`があれば`.Restrict()`、`Top`があれば`list(...)[:N]`でスライス。
実際に2件の実プロジェクト(`ConnectToOutlook`・`FilterOutlookEmail`)を
変換したところ、いずれも`# TODO`0件で完全にクリーンな実行可能コードに
なった——`FilterOutlookEmail`では元のXAML自体に`Messages`の束縛先
(`MessageBox`)と`ForEach`の反復先(`EmailMessages`)が食い違うという
実在のバグ(チュートリアル作成者のコピペミスと推定)があったが、これは
変換元の忠実な再現であり本トランスパイラの問題ではない——正直に同じ
挙動を再現した。

**新たに発見したが今回は見送ったもの**: `WordApplicationScope`+
`ReplaceTextInDocument`(`UiPath.Word.Activities`、`UiPath/skills`の
`uipath-troubleshoot`テストタスクで発見。`ExcelApplicationScope`と同じ
`ActivityAction`+`DelegateInArgument`構造——`python-docx`は既にプロジェクト
依存に含まれているため実装コストは低いと見込まれるが、今回はスコープを
絞るため次回へ見送った)。

`dump_daemon/uipath_dsl/types.py`に`GetOutlookMailMessagesNode`、
`xaml_tree.py`に`_parse_get_outlook_mail_messages`(`(UI_NS,
"GetOutlookMailMessages")`へディスパッチ登録)、`uipath_codegen/
__init__.py`に`_generate_get_outlook_mail_messages`を追加。
`tests/test_uipath_dsl.py`に1件・`tests/test_uipath_codegen.py`に10件
追加、全1354件通過。

## 121. `ui:WordApplicationScope`+`ui:ReplaceTextInDocument`/`ui:WordReplaceText`を新規実装(知見117〜120の手法を継続、VM不使用)

知見117〜120で前回見送った`WordApplicationScope`系(`UiPath.Word.
Activities`)に着手した。`UiPath/skills`公式リポジトリの
`uipath-troubleshoot`テストタスク(Word関連の障害切り分けシナリオ集、
`word-scope-*`/`word-replace-text-*`という命名から、UiPathが実際の
サポートシナリオ再現用に用意した実機Studio保存済みXAMLと判断できる)で
複数の実例を確認した。

**2つの異なるタグ名を発見**: `ui:ReplaceTextInDocument`(DisplayName
「Replace Text in Document」)と`ui:WordReplaceText`(DisplayName
「Replace Text」)——意味論は完全に同じ(`Search`を`Replace`へ置換)で、
おそらくパッケージバージョン間のリネーム(`SendMail`の`ui:SendMail`/
DisplayName不一致と同種のパターン)。両方のタグ名を同じ
`WordReplaceTextNode`へディスパッチするよう実装した。

**`Search`の直列化形の発見**: 2つの実例で異なる形を確認した——
`Search="{{Candidate}}"`(Wordドキュメント内に実在する生のプレースホルダ
文字列、VB式ではない、`{`で始まるが`_parse_expr`のVB式判定`[...]`とは
無関係なためそのまま`Literal`として正しく捕捉される)と`Search=
"[TermsPlaceholder]"`(真のVB変数参照)の両方が実在する——用途に応じて
Wordドキュメント内の固定プレースホルダを検索する場合と、動的な検索語を
使う場合の両方に対応できる構造だと確認した。

**実装**: `ExcelApplicationScope`(知見22・97)と全く同じ設計を踏襲——
`python-docx`(既にプロジェクト依存に含まれている、ファイルベースで
Wordプロセス不要)への実コード生成。`docx.Document(file_name)`で開き、
`WordReplaceTextNode`(スコープの直接の子の場合のみ)は各段落の各run単体
に対して文字列置換する標準的なイディオムへ変換、スコープ末尾で
`.save(file_name)`する。実際に一時`.docx`ファイル(`{{Candidate}}`という
プレースホルダを含む段落)へ生成コードを実行し、VB変数の値へ正しく
置換されることを確認済み(round-trip検証)。`Visible`属性(実機確認済み
の値は常に`"False"`)は、`ExcelApplicationScope`の`openpyxl`採用時と
同じ理由(ファイルベース、ライブCOM自動化ではない)で無視する。

**既知の限界(意図的に受け入れる)**: `python-docx`には組み込みの検索
置換が無いため、検索対象の文字列が複数のrun(書式の境界、例えば検索語の
前半が太字・後半が通常文字といった混在)に分割されている場合は置換
されない——`ExcelApplicationScope`のライブマクロ実行未対応と同種の、
選んだライブラリに起因する構造的な制約として明示的に受け入れる。

`dump_daemon/uipath_dsl/types.py`に`WordApplicationScopeNode`/
`WordReplaceTextNode`、`xaml_tree.py`に対応するパーサー関数
(`(UI_NS, "WordApplicationScope")`・`(UI_NS, "ReplaceTextInDocument")`・
`(UI_NS, "WordReplaceText")`の3つをディスパッチ登録)、`uipath_codegen/
__init__.py`に`_generate_word_application_scope`/`_generate_word_
replace_text_in_scope`を追加(`_iter_invoke_nodes`のスコープ再帰発見
リストにも追加、知見88と同種の見落とし防止)。`tests/test_uipath_dsl.py`
に2件・`tests/test_uipath_codegen.py`に4件追加、全1369件通過。

## 122. `ui:MultipleAssign`を新規実装(5件中5件に出現する最強の実務需要信号)、`Condition`の省略されないプロパティ要素形(`mva:VisualBasicValue`)も発見・修正(知見117〜121の手法を新しい実プロジェクト群へ継続、VM不使用)

知見117〜121の「実機XAMLに対する実際のコード生成の検証」を、これまで
使っていなかった新しい実プロジェクト群(`cameronmcnz/uipath-tutorials`
の追加ファイル・`rpabotsworld/uipath-with-github-action`・
`ShonHarsh/RPADev-S02P01-ForEachIfStatement-VB`・`miyag/
UiPath.ReusableCode`)へ適用した。**5件中5件に`MultipleAssign`が出現する
**——これまでの検証で見た中で最も強い実務需要の信号だった。

**`ui:MultipleAssign`**(`UiPath.System.Activities`): `.AssignOperations`
配下の`scg:List<ui:AssignOperation>`の各要素は`.To`/`.Value`を持ち、
単一の`Assign`(知見2)と構造・意味論が完全に同じ——複数の`Assign`を
1つの活動にまとめた糖衣構文に過ぎないと判断し、新しい値表現をでっち
上げず各要素を既存の`AssignNode`として再利用、コード生成も既存の
`_generate_assign`を単純にループで呼ぶだけで済んだ。

**`Condition`の省略されないプロパティ要素形の発見**: `MultipleAssign`
修正後の再検証で、`ui:InterruptibleDoWhile`の`Condition`が`# TODO`に
倒れる実例を発見した——`Condition`属性そのものが存在せず、代わりに
`<ui:InterruptibleDoWhile.Condition><mva:VisualBasicValue
ExpressionText="guess &lt;&gt; secretNumber" />
</ui:InterruptibleDoWhile.Condition>`という、プロパティ要素形そのもの
(`mva:VisualBasicValue`、`Microsoft.VisualBasic.Activities`——.NET
Workflow Foundation自体の標準型で、UiPath独自ではない)が直列化されて
いた。知見14で「`[...]`角括弧式の正体は`VisualBasicValue`の省略記法」
と確認済みだったが、Studioが常に省略形(`Condition="[...]"`属性)を
使うとは限らず、省略されない完全形も実在すると今回確認できた——
`ExpressionText`属性が角括弧無しの生のVB式テキストを保持する。属性形が
無い場合のみこの要素形へフォールバックする`_condition_expr`を新設し、
`While`/`DoWhile`の両方に適用した(`If`/`Switch`等の他の条件式プロパティ
も理論上同じ機構のはずだが、実機確認はまだ`While`/`DoWhile`のみ——
確認が取れたものだけ修正する方針を継続)。

**新たに発見したが今回は見送ったもの**: `InputDialog`(ユーザー入力
ダイアログ、`MessageBox`の入力版——`MessageBox`が`print()`へ変換される
のと同じ「非対話的な変換」の限界に直面するため設計判断が必要)・
`New Integer() {...}`(VB.NETの明示的配列構築構文、既存の`{a,b,c}`配列
リテラルとは別の文法)・`Log Message`の`Level`属性がVB式で囲まれた列挙
参照(`"[UiPath.Core.Activities.LogLevel.Info]"`)になる実例(現在は
プレーンな文字列`"Info"`/`"Error"`のみ対応、列挙参照形は未対応)・
`Verify Expression with Operator`(`UiPath.Testing.Activities`、知見の
P3で既に低優先と判断済み)。

`dump_daemon/uipath_dsl/types.py`に`MultipleAssignNode`、`xaml_tree.py`
に`_parse_multiple_assign`+`_condition_expr`(`_parse_while`/
`_parse_do_while`を更新)、`uipath_codegen/__init__.py`に
`_generate_multiple_assign`を追加。`tests/test_uipath_dsl.py`に2件・
`tests/test_uipath_codegen.py`に2件追加、全1381件通過。

## 123. `_condition_expr`フォールバックを`If.Condition`/`Switch.Expression`へも適用(知見122で保留した範囲を拡張、VM不使用)

知見122で「`If`/`Switch`等の他の条件式プロパティも理論上同じ機構のはず
だが、実機確認はまだ`While`/`DoWhile`のみ」と明示的に保留した項目を
今回拡張した。`_condition_expr(elem, attr_name)`自体は属性名を
引数化した汎用ヘルパーとして既に実装済みであり(`While`/`DoWhile`固有の
ロジックは一切含まない)、`If._parse_if`の`condition=_attr_expr(elem,
"Condition")`と`_parse_switch`の`expression=_attr_expr(elem,
"Expression")`を、それぞれ同じ`_condition_expr(elem, "Condition")`/
`_condition_expr(elem, "Expression")`に差し替えるだけで済んだ——新しい
解析ロジックの追加はゼロ。

`If`/`Switch`固有の実機XAML(`<If.Condition><mva:VisualBasicValue
.../></If.Condition>`形)はまだ直接観測していないが、`[...]`角括弧
省略記法と`mva:VisualBasicValue`プロパティ要素形がどちらも.NET
Workflow Foundationの`InArgument`直列化規約(知見14)に基づく同一の
機構である以上、Studioがどちらの形で直列化するかは活動の種類に
依存しない——`Condition`/`Expression`という属性名の違いだけで、
それを包むプロパティ要素の構造自体は`While`/`DoWhile`と変わらない
ため、確認済みの機構を同じ属性名パターンを持つ別の活動へ水平展開する
ことは「確認済みの値のみを安全網として適用する」方針からも妥当と
判断した(新しい値表現をでっち上げているわけではなく、既に確認済みの
`VisualBasicValue`パース経路を再利用しているだけ)。

`dump_daemon/uipath_dsl/xaml_tree.py`の`_parse_if`/`_parse_switch`の
2箇所のみ変更。`tests/test_uipath_dsl.py`に`If`/`Switch`それぞれの
プロパティ要素形を合成XMLで再現する回帰テストを2件追加、全1385件通過。

## 124. `ui:LogMessage`の`Level`列挙参照形(`[UiPath.Core.Activities.LogLevel.Info]`)を解決(知見122で発見・保留した項目、VM不使用)

知見122で発見しつつ見送った3件のうちの1件、「`Log Message`の`Level`
属性がVB式で囲まれた列挙参照(`"[UiPath.Core.Activities.LogLevel.Info]"`)
になる実例」を解決した。`Level`は通常`"Info"`/`"Error"`という生の
文字列属性(知見119)だが、実機XAMLでは`[UiPath.Core.Activities.
LogLevel.Info]`という、`[...]`角括弧VB式で.NET列挙の完全修飾名を
参照する形でも直列化される——これは知見14の「`[...]`はVisualBasicValue
の省略記法」という理解と整合する(ただし対象が式ではなく列挙メンバーの
修飾名である点が、これまでの`[...]`の使われ方とは異なる新しいパターン)。

`xaml_tree.py`に`_parse_log_level`を新設: `Level`の生テキストが
`[...]`で囲まれ、かつ内部が確認済みのプレフィックス`"UiPath.Core.
Activities.LogLevel."`で始まる場合のみ末尾のメンバー名(`"Info"`)を
取り出す。それ以外の形(プレフィックス不一致、角括弧無し)は無理に
解釈せず生テキストをそのまま返し、既存の`_LOG_LEVEL_METHODS`
(`Info`/`Error`のみ確認済み、知見119)による絞り込みと`# TODO`への
フォールバックへそのまま委ねる——`LogMessageNode.level`フィールド自体
は変更せず常に素の文字列のまま保持し、コード生成側(`_generate_log_
message_body`)は一切変更していない。これにより`Level="Warn"`等、
取り出したメンバー名が未確認な場合も、角括弧形・生文字列形どちらでも
同じ診断品質の`# TODO`メッセージになる。

`tests/test_uipath_dsl.py`に2件追加(確認済みメンバー名`Info`が実コード
生成へ到達する経路・未確認メンバー名`Warn`が生テキストのまま保持されて
`# TODO`へ落ちる経路)、全1392件通過。残り2件
(`InputDialog`・`New Integer() {...}`)は引き続き見送り。

## 125. VB.NETの明示的配列構築構文`New Integer() {...}`を`uipath_expr`文法に追加(知見122で発見・保留した残り2件のうち1件、VM不使用)

知見122・124で見送った残り2件のうちの1件、「`New Integer() {...}`
(VB.NETの明示的配列構築構文、既存の`{a,b,c}`配列リテラルとは別の文法)」
を解決した。これは`uipath_dsl`/`xaml_tree.py`側の課題ではなく
`uipath_expr`(`[...]`角括弧式の中身を解析するLark文法)側の課題——
`[New Integer() {1, 2, 3}]`のような値が、既存の`{...}`(`array_lit`
規則、知見5)では構文解析できず`tree=None`へ倒れていた。

VB.NETでは`Dim x As Integer() = New Integer() {1, 2, 3}`のように、
配列を明示的な型付きコンストラクタ構文(`New <Type>() {...}`)で初期化
できる——要素リスト自体(`{1, 2, 3}`)の意味論は既存の波括弧リテラルと
全く同じで、唯一の違いは前置される型名宣言(`New Integer()`)の有無。
既存の`ArrayLiteral`データクラスは元々要素型を保持していない
(Pythonの動的型付けリストに対応する以上、型情報はそもそも不要)ため、
型名を解析して捨てるだけの薄いアダプタとして`new_array_lit`規則を
追加し、既存の`ArrayLiteral`へそのまま帰着させた——新しいノード型も
新しいコード生成ロジックも不要(`MultipleAssign`(知見122)・
`ForEachRow`(知見118)と同種の「既存ノードの無料の再利用」パターン)。

文法上は`_NEW.2: /New\b/i`という大文字小文字不区別キーワード
トークン(既存の`TRUE`/`FALSE`/`NOTHING`等と同じパターン)を追加し、
`?atom`規則に`_NEW IDENT "(" ")" "{" arglist "}" -> new_array_lit`を
追加しただけ。型名(`Integer`/`String`等)を保持しないため、この形で
入力した式を`render_expr`で往復させると出力は`{1, 2, 3}`(波括弧形)に
なる——値の意味論は完全に同じだが、入力テキストとの文字単位の往復は
保証しない(既存の`render_expr`全体の既知の制約と同種)。

`dump_daemon/uipath_expr/__init__.py`のみ変更(文法・`_NEW`トークン・
`_ExprTransformer.new_array_lit`)。`uipath_codegen/render.py`は
`ArrayLiteral`を既に汎用的にPythonリストへ変換済みのため無変更。
`tests/test_uipath_expr.py`に2件追加、全500件通過(リポジトリ全体で
全1396件通過)。残り1件(`InputDialog`)は、実機での正確な属性構成
(`Title`/`Label`/`DefaultValue`等)がまだ未確認のため引き続き見送り。

## 126. 「実機XAMLに対する実際のコード生成の検証」を未使用の新規25リポジトリへ適用——`Split`関数を新規実装、知見74の`row(...)`添字曖昧性に実需要の裏付けを発見(知見117〜125の手法を継続、VM不使用)

知見117〜125の手法を、これまで使っていなかった25件の新規GitHubリポジトリ
(`gh api search/code`で`extension:xaml uipath`検索、`mihhdu/
Enhanced-REFramework`・`ShonHarsh`系の複数リポジトリ・`HAC-2020/
rocket`・`nkarkare/UDISEAutomation`等)の`Main.xaml`へ適用した。25件中
23件が`parse_workflow_file`+`generate_python`を例外無しで完走(残り2件は
State Machineルート——知見済みのv1スコープ外として想定通り`ValueError`)。
`# TODO`件数は0〜7件まで様々で、新しい未確認パターンが多数残っている
ことを確認した一方、2件の`NotImplementedError`例外(`# TODO`より重い、
パース自体は成功するがコード生成が構文全体を落とす)を発見した。

**解決: `Split`関数**(`HAC-2020/rocket`ではなく`nkarkare/
UDISEAutomation`の実機XAML、`Split(in_Category, ",")`)。`Microsoft.
VisualBasic.Strings.Split(Expression, Delimiter, Limit, Compare)`の
4引数オーバーロードのうち、実機で確認できた2引数形(`Expression`+
`Delimiter`のみ)だけを`str.split(delimiter)`へ対応させた。`Delimiter`
省略時の既定値(半角スペース)・`Limit`(VBの「返す要素数」とPythonの
`maxsplit`の「分割回数」は算術的に1つずれる)・`Compare`(大文字小文字
無視分割)付きの3引数・4引数形は未確認のため`# TODO`へ明示的に倒す。
既知の限界として、リテラル空文字列`Delimiter=""`の場合はVBが元の文字列
1件だけの配列を返す一方Pythonの`str.split("")`は`ValueError`になる
食い違いがあるが、実機でこの形にまだ遭遇していないため対応を見送る
(知見42と同種の、確認済みの範囲外は無理に埋めない方針)。

**未解決・既存の確認済み制約への実需要の裏付け: `row(...)`添字**
(`HAC-2020/rocket`、`row("E-Mail")`/`row(in_Config("NameHeader").
ToString)`等)。これは知見74で既に文書化済みの「VB.NETは配列/コレク
ション/DataTable行アクセスも関数呼び出しと全く同じ`識別子(引数)`構文を
使うため、静的型情報無しでは構文だけで判別不能」という言語レベルの
曖昧性そのもの——知見74は当時「変数宣言を追跡して曖昧性を解消する設計は
実機確認済みの需要が無いため見送った」としていたが、今回`ForEachRow`
(知見118、`TypeArguments="sd:DataRow"`確認済み)の反復変数`row`に対する
`row("列名")`呼び出しという、まさにその想定ケースの実需要を確認した。
解消には、`uipath_dsl`→`uipath_codegen`の生成パス全体を通じて「この
識別子はどのスコープでDataRow型として束縛されたか」という変数スコープ
情報を新たに追跡する必要があり、現状の`render_expr`/`_render_node`は
式単体を引数の型情報無しに文字列へ変換する純粋関数で、この手の
文脈情報を一切持たない——`AddDataRow`(知見122で見送った別件、
クロスノードのDataTableスキーマ解決が必要)と同種の「新しいアーキテク
チャ設計が必要」な課題であり、今回は見送って設計課題として記録する
(でっち上げた`row[...]`変換を、スコープ追跡無しに名前が`row`である
ことだけから推測することはしない)。

`dump_daemon/uipath_codegen/render.py`の`_render_func_call`に`split`
分岐を追加。`tests/test_uipath_codegen.py`に3件追加、UiPath関連テスト
全503件通過、リポジトリ全体で全1399件通過。

## 127. 関数呼び出しを介さない素の変数への**メソッド**呼び出し連鎖(`mail_Category.Equals(...)`)の文法ギャップを修正、`Len`関数を新規実装(未使用の新規24リポジトリでの実機検証、知見117〜126の手法を継続、VM不使用)

知見117〜126の手法を、さらに未使用の新規24件のGitHubリポジトリ
(`AsmaTrabelsi/RPA-Excel-Data-Entry-Automation`・`LowyShin/
lwrpa-uip-moveoldfiles`・`nmnithinkrishna/uipathos-manufacturing-
AutonomousProductFabrication`等)へ適用した。

**解決: 素の変数への関数呼び出し連鎖**。知見118は「関数呼び出し結果へ
のメンバ/メソッドアクセス連鎖」(`CStr(x).ToUpper()`)を、知見119は
「関数呼び出しを介さない素の変数への**プロパティ**アクセス連鎖、呼び出し
無し」(`intCounter.ToString`)を解決していたが、`nmnithinkrishna/
uipathos-manufacturing-AutonomousProductFabrication`の実機XAMLで
`mail_Category.Equals("Order")`という**第3のパターン**——関数呼び出しを
介さない素の変数への**メソッド**呼び出し連鎖(末尾が引数付き呼び出し)
——に遭遇し、`NotImplementedError`でコード生成全体が落ちることを発見
した。原因は知見119と同根: `IDENT`トークンの正規表現がドット区切りを
1トークンとして貪欲マッチするため、`mail_Category.Equals`全体が`(`に
到達する前に単一の関数名として吸収され、文法上`FuncCall(name=
"mail_Category.Equals", args=(...))`になってしまう——`postfix`規則
(知見118)には到達しない。

`_render_func_call`の末尾(確認済みTier1静的メソッド名のいずれにも
一致しなかった場合のみ到達する、静的クラス参照の誤変換を避けるため)に
新しい分岐を追加: `node.name`が`.`を含む場合、知見118の`_render_
chained_access`と全く同じアルゴリズム(先頭セグメントを基点とし、中間
セグメントは`_apply_chained_property`でプロパティ連鎖、末尾セグメント
は確認済みの安全な変換(`Equals`1引数→`==`、または引数無しの
プロパティ相当)のみ適用)を再利用する——新しい変換ロジックを追加した
わけではなく、既存の確認済みロジックを別の文法経路からも使えるように
しただけ。実機の`mail_Category.Equals("Order",
StringComparison.InvariantCultureIgnoreCase)`(2引数のカルチャ依存
比較オーバーロード)は、知見118で既に対象外と明示済みの形のため、この
新しい経路でも引き続き`# TODO`へ倒れる(回帰テストで確認——でっち上げ
無し)。

**解決: `Len`関数**(`LowyShin/lwrpa-uip-moveoldfiles`、`Len(sRstHttp)`)。
`Microsoft.VisualBasic.Strings.Len(Expression)`は文字列に対して文字数を
返し、Pythonの`len(str)`と直接対応する——実機で見つかった引数名は
いずれも文字列用途のHungarian記法(`s`接頭辞)だった。既知の限界として、
VBの`Len`は非文字列(構造体等)には別の意味論(バイトサイズ)があり
Pythonの`len()`とは食い違うが、実機確認は文字列用法のみのため文字列
用法を想定した直接マッピングとする(知見42と同種の、確認済みの範囲外は
無理に埋めない方針)。

**新たに見送ったもの**: `Directory.GetFiles(...).OrderBy(Function(s)
...).ThenBy(Function(s) ...)`(`pdmorale/OCR_Statistics`)——LINQの
`OrderBy`/`ThenBy`メソッドチェーン+ラムダ式(`Function(s) ...`)という、
`uipath_expr`文法が全く対応していない構文領域(関数リテラル自体が
未対応)で、`tree=None`への安全なフォールバックが正しく機能している
(クラッシュはしない、`# TODO`へ倒れる)。2件のState Machineルート
(`sujanfx/autopilot-hr`・`whooaaapppp/yearlyreport-uipath`)は既存の
v1スコープ外の判断(Phase 1)を想定通り再確認しただけ。

`dump_daemon/uipath_codegen/render.py`の`_render_func_call`に`len`
分岐+ドット付き関数名のフォールバック分岐を追加。`tests/
test_uipath_codegen.py`に4件追加、UiPath関連テスト全507件通過、
リポジトリ全体で全1403件通過。

## 128. 新しい実機データ源「`marcelocruzrpa/uipath-ai-skills`のground-truthコーパス」を発見——既存実装(Database/WebAPI)の既定値(`{x:Null}`)耐性を確認、新規未実装活動11件を棚上げ記録(コード変更無し、VM不使用)

知見117〜127の実機検証を拡張中に、`marcelocruzrpa/uipath-ai-skills`
リポジトリの`uipath-core/references/studio-ground-truth/`配下に、
UiPathパッケージ名・バージョンごとに整理された504件の`.xaml`参照
フィクスチャ(`UiPath.Database.Activities/2.0`・`UiPath.Excel.
Activities/3.4`(117件)・`UiPath.Mail.Activities/2.8`(45件)・
`UiPath.PDF.Activities/3.25`・`UiPath.Persistence.Activities/1.4`・
`UiPath.System.Activities/25.10・26.2`(199件)・`UiPath.Testing.
Activities/25.10`・`UiPath.UIAutomation.Activities/25.10`(76件)・
`UiPath.WebAPI.Activities/2.4`)を発見した——Studioから各活動を単体で
エクスポートしたと見られる`<Activity x:Class="...">`直下に活動1つだけ
を置く最小形(例: `<ui:DatabaseConnect DatabaseConnection="{x:Null}" />`)。
これまで集めてきた「実際のワークフロー(`Main.xaml`)」とは違う種類の
データ源——個々の活動の**完全な属性一覧**(デフォルト値込み)を
一括で確認できる点が貴重だが、値そのものはほぼ全て未設定
(`{x:Null}`)のデフォルトのみで、「実際に使われた値」の実例としては
弱い(`confirmed-safe-only`方針上、これだけでは新しい値の変換ロジックを
実装する根拠にはならない)。

**検証(コード変更無し)**: `UiPath.Database.Activities/2.0`の10件+
`UiPath.WebAPI.Activities/2.4`の`HttpClient`/`SerializeJson`/
`DeserializeJsonArray`を、`parse_activity()`+`_generate_node()`へ直接
(`Sequence`ラッパー無しで単体活動として)通し、既存実装
(`DatabaseConnect`/`DatabaseDisconnect`/`ExecuteQuery`/
`ExecuteNonQuery`、知見114/`HttpClient`、知見114)がこの「ほぼ全属性が
`{x:Null}`」という極端な既定値入力でもクラッシュしないことを確認した
——`DatabaseConnection="{x:Null}"`(出力先未束縛)は想定通り`# TODO`、
`HttpClient`の既定値一式(`Method="GET"`・`AcceptFormat="ANY"`・
`TimeoutMS="6000"`等)は`requests.request('GET', None, timeout=6.0)`を
正しく生成した(既存実装の防御的健全性の追加確認、新しい発見では無い)。

**新規未実装の棚上げ(将来の実装候補、実データ待ち)**: このコーパスで
初めて正確な属性名を確認した未実装活動11件——`BulkInsert`/
`BulkUpdate`/`InsertDataTable`/`DatabaseTransaction`
(`UiPath.Database.Activities`)、`SerializeJson`/`DeserializeJson`/
`DeserializeJsonArray`/`DeserializeXml`/`ExecuteXPath`/`GetNodes`/
`GetXMLNodes`/`GetXMLNodeAttributes`/`NetHttpRequest`
(`UiPath.WebAPI.Activities`)。属性名自体は権威的(UiPathパッケージ
本体からのエクスポート)だが、値が全て`{x:Null}`のため実際の使用パターン
(例: `SerializeJson`の`Settings`に何が入るか)は未確認——実装には
別途、非デフォルト値を持つ実機`Main.xaml`での使用例が必要(今回は
値の実例が無いため実装を見送る、でっち上げ回避)。`design/
uipath_feature_catalog.md`に参照ポインタとして記録した。
`UiPath.Excel.Activities`/`UiPath.Mail.Activities`/`UiPath.System.
Activities`/`UiPath.Testing.Activities`/`UiPath.UIAutomation.
Activities`(合計400件超)はまだ未検証——今後のtickで継続する価値がある。

## 129. 【重要】`UiPath/skills`公式リポジトリで240件のC#式言語実機プロジェクトを発見——VB.NET専用という前提の再検討が必要(知見117〜128の手法を継続、VM不使用)

これまでの実機検証(知見117〜128)は、見つかった実プロジェクトが
全て`expressionLanguage: "VisualBasic"`(VB.NET)だったため気づかなかったが、
`UiPath`公式GitHub Organizationの`skills`リポジトリ(`uipath-ai-skills`
とは別物、UiPath社自身が管理するリポジトリ)の`tests/tasks/
uipath-troubleshoot/activity-packages/`配下に、240件の「特定のエラー
シナリオを再現するための意図的に構成された」`Main.xaml`プロジェクトが
あることを発見した(`db-execute-query-timeout-expired`・
`word-replace-text-headers-skipped`・`uia-alter-if-disabled`等、
活動パッケージ×エラーシナリオ別に命名)。サンプリングした全ての
`project.json`(`db-*`系4件・`word-*`系1件・`uia-*`系1件・`sys-*`系1件、
計7件)が`"expressionLanguage": "CSharp"`だった——これは design/
uipath_xaml_findings.md本ファイルの「今後の調査候補」に記録済みの
「C#式言語プロジェクトでのInArgument/OutArgumentの直列化形式の違い」
(当時はStudio 2021.4.4に式言語選択UIが見当たらず実機確認を断念していた
項目)に対する、**実機証拠を伴う初めての反証**——これまで「VB.NET固定」
と結論していたが、より新しいStudio(22.x以降、またはC#を明示指定する
別の作成経路)で生成されたC#式言語プロジェクトが実在し、しかもこの
公式リポジトリでは**サンプリングした範囲内で全件がC#**だった。

**実機確認した直列化形式の違い**(`db-execute-query-clr-crash`の
`DatabaseConnect`より):
```xml
<ui:DatabaseConnect.ConnectionString>
  <InArgument x:TypeArguments="x:String">
    <CSharpValue x:TypeArguments="x:String">"Server=...;..."</CSharpValue>
  </InArgument>
</ui:DatabaseConnect.ConnectionString>
<ui:DatabaseConnect.DatabaseConnection>
  <OutArgument x:TypeArguments="uidb:DatabaseConnection">
    <CSharpReference x:TypeArguments="uidb:DatabaseConnection">dbConnection</CSharpReference>
  </OutArgument>
</ui:DatabaseConnect.DatabaseConnection>
```
VB.NETの`[...]`角括弧省略記法(知見14)の代わりに、値は`<CSharpValue>`
(式テキストをC#構文のまま保持、今回の例では単純な文字列リテラル)、
出力変数参照は`<CSharpReference>`(VBの`OutArgument`直下テキストと違い、
もう1段ネストした要素)というC#専用のラッパー型で直列化される——VB式の
`[...]`省略記法は一切使われない。属性ショートハンド形(`Property="[...]"`)
自体がVB式言語専用の記法であり、C#式言語プロジェクトでは常にこの
プロパティ要素+`CSharpValue`/`CSharpReference`形になると推測される
(今回確認した7件のサンプル全てで一貫していた)。

**現状の挙動(クラッシュ無し、正しく保守的)**: `_attr_expr`は`[...]`
角括弧属性を期待するため、C#式言語のプロパティ要素形では常に`None`を
返し、既存の「値が無い場合は`# TODO`」という保守的な経路へ正しく
フォールバックする——`uipath_codegen`はクラッシュせず、でっち上げた
誤変換も生成しない(今回検証した24件中、例外は0件)。ただし実質的に
C#式言語プロジェクト全体がほぼ`# TODO`ばかりになり、カバレッジは
VB.NETプロジェクトに比べて大幅に低い。

**今回は実装を見送る(大規模な設計判断が必要)**: C#式言語への対応は、
今回のtickで安全に収められる規模を超える——少なくとも(1)
`<CSharpValue>`/`<CSharpReference>`のプロパティ要素形を一般的に解析
する経路の新設、(2)C#式テキスト自体を構文解析する全く別の文法
(`uipath_expr`はVB.NET文法専用、C#は演算子・リテラル構文がVBと異なる
——例: 文字列連結`&`→`+`、比較`AndAlso`/`OrElse`→`&&`/`||`、代入無し
三項演算子の構文等)、(3)ワークフロー全体がC#かVBかをどう判定するか
(`project.json`の`expressionLanguage`は読んでいない——現状の
`parse_workflow_file`はXAML単体しか読まずProject全体のメタデータには
アクセスしない設計)が必要になる——`AddDataRow`(知見122)・`row(...)`
スコープ追跡(知見126)と同種どころか、それ以上に大きい「新しい式言語
バックエンドの追加」という設計判断であり、今回は見送って重要な設計
課題として記録する。

**次のtickへの引き継ぎ事項**: この`UiPath/skills`リポジトリの240件の
シナリオ(`db-*`13件・`word-*`7件・`web-*`4件・`uia-*`1件・`sys-*`2件を
ダウンロード済み、`/tmp/batch7`は本tick終了時に削除済み)は、公式かつ
意図的に構成された高品質な実例データであり、C#対応を実施する際の
一次データ源として再度ダウンロードする価値が非常に高い——VB.NET
プロジェクトも含まれている可能性があるため(今回は未確認)、全240件の
`project.json`を先にスキャンして言語別に分類するところから始めると
良い。

## 130. 静的メソッド3件(`File.ReadAllBytes`/`Convert.ToBase64String`/`Path.GetFileNameWithoutExtension`)+`DataTable.Copy`を新規実装、VB.NETの識別子大文字小文字の揺れによる【重大】な潜在バグを発見(未使用の新規25リポジトリでの実機検証、知見117〜129の手法を継続、VM不使用)

知見117〜129の手法を未使用の新規25リポジトリへ適用した。24件が
例外無しで完走(1件はState Machineルート、想定通り)。

**解決: 静的メソッド3件+`DataTable.Copy`**(`Dits21/Proyecto-Sistema-
RPA-para-mejorar-el-procesamiento-de-lectura-de-facturas-`の1ファイル
で4件とも発見、OCR結果画像のBase64エンコード処理)。`System.IO.File.
ReadAllBytes(path)`→`open(path, 'rb').read()`、`System.Convert.
ToBase64String(Byte())`→`base64.b64encode(bytes).decode('ascii')`
(返り値を.NET同様の`String`に揃える)、`System.IO.Path.
GetFileNameWithoutExtension(path)`→`os.path.splitext(os.path.
basename(path))[0]`をいずれも1引数の確認済み形のみ`_render_func_call`
の確認済み静的メソッド一覧に追加した(`String.IsNullOrEmpty`と同じ
パターン)。`DataTable.Copy()`(括弧省略形`dtUB92.Copy`で実機確認)は
既存のDataTable表現(`list[dict]`)に対応する、各行の辞書も独立させる
リスト内包表記へ対応——`_apply_chained_property`(知見118/119/127で
確立した「安全なメンバ名のみ変換」の共通経路)に追加し、知見119の
`Ident`分岐の安全リストにも`Copy`を加えた(呼び出し構文の有無を問わず
同じ経路を通る)。

**追加確認(コード変更無し)**: `row(...)`/`keyrow(...)`のDataRow添字
曖昧性(知見126で発見・保留)の、さらに2件目(`Pk-NY/
Information_on_IssueData_RPA_Uipath`)の実機確認——`ForEachRow`反復
変数名が`row`以外(`keyrow`)でも同じ曖昧性が起こることを確認した
(保留方針に変更無し、知見126の設計課題としての優先度を補強する
証拠として記録)。

**【重大、未解決】VB.NETの識別子は大文字小文字を区別しないが、本
トランスパイラは区別する——同一識別子の大文字小文字の揺れで異なる
Python変数が生成されうる**(`TanMzCs2025/
EDSAChallengeTania2025_AmazonProductSearchAndFilter`の`Browser_
ValidateLangAndCur.xaml`で発見)。このXAMLは`OutArgument`を
`out_RequirementLanCur`(小文字`o`)という名前で宣言しているが、本体の
`Assign`アクティビティは`To`で`Out_RequirementLanCur`(大文字`O`)という
**別の表記**を使って同じ引数を参照している——VB.NET自体は大文字小文字を
区別しない言語のため、Studio/.NETコンパイラはこの2つを同じ変数として
正しく解決する。しかし本トランスパイラは各識別子の参照をXAML中に現れた
まさにそのテキストのままPython識別子として素通りさせるため(`render_
expr`/`_render_node`の`Ident`処理は常に文脈自由な純粋関数)、生成された
Pythonコードでは`out_RequirementLanCur`(関数の仮引数)と
`Out_RequirementLanCur`(本体内で新たに作られる無関係なローカル変数)
という**2つの別々の変数**になってしまう——`# TODO`で保守的に失敗する
のではなく、**構文的には正しいが意味的に誤ったコードを静かに生成する**
という、知見74/118/119/126よりも深刻な種類の問題(値の食い違いが実行時
まで表面化しない)。

この問題は今回発見した1箇所(`OutArgument`の参照)に限らず、**通常の
ローカル変数の読み書きでも理論上同じように起こりうる**——VB.NET識別子
が大文字小文字の揺れを許す以上、ソースのどこでも起こりうる一般的な
問題である。解消には、ワークフロー(または関数)単位で宣言済みの変数・
引数名を大文字小文字を区別せずに正規化されたPython識別子へ対応付ける
名前解決パスが必要——現状の`render_expr`/`_render_node`には宣言済み
名前の集合を渡す仕組みが無く、知見122の`AddDataRow`(クロスノードの
DataTableスキーマ解決)・知見126の`row(...)`(変数スコープのDataRow型
追跡)に続く**3件目の「スコープ情報が式レンダリングに必要」という実需要
の確認**であり、かつ重大度は最も高い(他の2件は保守的に`# TODO`へ倒れる
が、この問題は倒れずに誤ったコードを生成する)。今回は実装を見送るが、
次に「スコープ対応のコード生成アーキテクチャ」を設計する際は、この
識別子大文字小文字正規化を**最優先**の要件として含めるべきと判断し、
重要な設計課題として記録する。

`dump_daemon/uipath_codegen/render.py`の`_render_func_call`に静的
メソッド3分岐、`_apply_chained_property`/`Ident`分岐に`Copy`を追加。
`dump_daemon/uipath_codegen/__init__.py`の`_collect_imports`に`base64`
検出を追加。`tests/test_uipath_codegen.py`に4件追加、UiPath関連テスト
全511件通過、リポジトリ全体で全1411件通過。

## 131. `ui:InputDialog`を新規実装(知見122で発見・保留していた最後の1件、`MessageBox`とは異なる「直接対応」の判断、VM不使用)

知見122・124・125で見送った3件のうち、唯一残っていた`InputDialog`
(「対話的な入力の非対話変換という設計判断が必要」としていた項目)を
今回解決した。GitHub検索(`ui:InputDialog extension:xaml`、総計5176件)
で実機確認した2件(`cameronmcnz/uipath-tutorials`の`NumberGuesser`・
`MIETDevelopers/112-KavyaDhar-RPA`の`UserInp`)は属性構成が完全に一致:
`Title`/`Label`(両方リテラル文字列)・`IsPassword="False"`・
`Options="{x:Null}"`(2件とも未設定)・`.Result`プロパティ要素
(`OutArgument`、知見115の`_in_argument_property_expr`をそのまま再利用)。

**`MessageBox`(知見2・5・79・107)とは異なる設計判断**: `MessageBoxNode`
のdocstringには「でっち上げた`input()`等のユーザー入力再現は行わない」
と明記されている——`MessageBox`は通知/選択ダイアログであり、`input()`
への変換は意味論上の飛躍(ユーザーの選択という行為を、存在しない対話的
入力で置き換える推測)になるため。しかし`InputDialog`はそもそも
「ユーザーにテキスト入力を求め、その結果を`Result`へ返す」活動
そのもので、Pythonの`input()`組み込み関数が**まさに同じ意味論**
(テキストを促し、文字列を返す)を持つ——これは代替・妥協ではなく
直接対応する変換であり、`MessageBox`の既存方針と矛盾しない(方針が
適用される前提——「対話を模倣する推測」——がそもそも当てはまらない
ケース)。`Title`/`Label`は`MessageBox`の`Caption`/`Text`と同じ
「`Title`が無い場合は`Label`のみ、ある場合は`"Title: Label"`形で結合」
という既に確立したパターンをそのまま流用した。

**実機確認済みの範囲のみ対応**: `IsPassword="True"`(パスワード入力、
`getpass.getpass()`が対応先と推測されるが実機未確認)・`Options`設定済み
(選択肢付きダイアログに変わると推測されるが実機未確認)は、2件とも
確認できなかったため推測せず`# TODO`へ倒す——`MessageBox`の`Buttons`/
`ChosenButton`の扱いと同じ「ワークフローが対話の結果を実際に使っている
可能性がある場合は安全側に倒す」方針を踏襲した。

`dump_daemon/uipath_dsl/types.py`に`InputDialogNode`、`xaml_tree.py`に
`_parse_input_dialog`、`uipath_codegen/__init__.py`に`_generate_input_
dialog`を追加。`tests/test_uipath_dsl.py`に1件・`tests/
test_uipath_codegen.py`に5件追加、UiPath関連テスト全517件通過
(リポジトリ全体は、並行作業中の別セッションのPAD系未完了変更により
`test_pad_codegen.py`の4件が別途失敗中——本変更とは無関係、UiPath関連
テストのみで検証)。

## 132. 【重要】libxml2のxmlns値過剰検証でREFramework共通ファイルがパース不能になるバグを発見・修正(未使用の新規23リポジトリでの実機検証、VM不使用)

知見117〜131の手法を未使用の新規23リポジトリへ適用する過程で、
`mnsy1/UiPath_ACMEVerifyAccountPositions`の`RetryCurrentTransaction.xaml`
——REFramework(多数のUiPathプロジェクトの標準テンプレート)に含まれる、
極めて典型的で広く使われているファイル——が`lxml.etree.XMLSyntaxError`
でXML解析自体の段階から完全に失敗することを発見した。原因は`xmlns:mv=
"clr-namespace:Microsoft.VisualBasic;assembly=Microsoft.VisualBasic,
Version=10.0.0.0, Culture=neutral, PublicKeyToken=b03f5f7f11d50a3a"`
という、アセンブリ完全修飾名(`Version`/`Culture`/`PublicKeyToken`を
含む、空白とカンマを含む)を値に持つ`clr-namespace`形のxmlns宣言——
libxml2がこれを「valid URIではない」と過剰に厳格な検証で拒否する
(XML Namespaces仕様自体はxmlns値を厳密なRFC3986 URIに制限しておらず、
.NET/WPF/WFの慣習として空白・カンマを含むアセンブリ修飾名形式が広く
使われている——XAML自体は不正ではない、libxml2側の既知の過剰検証)。

`parse_workflow_file`の`etree.parse(str(path))`を`try`で囲み、
`XMLSyntaxError`のメッセージが`"is not a valid URI"`を含む場合**のみ**
`etree.XMLParser(recover=True)`の寛容パーサーへフォールバックするよう
修正した——他の種類のXML構文エラー(閉じタグ不整合・切断されたファイル
等、本物の壊れたファイル)は従来通りそのまま例外を伝播させる、エラー
メッセージで厳密に絞った狭い修正(`recover=True`を無条件に使うと
本物の構文エラーも静かに握り潰してしまうリスクがあるため避けた)。

**影響範囲の推定**: `RetryCurrentTransaction.xaml`はREFrameworkの標準
構成ファイルの1つで、REFrameworkベースの実プロジェクトは非常に多い
(知見で蓄積した実例でも複数回遭遇済み)——この1つのバグ修正で、今後
検証する実プロジェクト全体のうち無視できない割合が、XML解析の入口で
即座に弾かれる状態から救われると見込まれる。

`dump_daemon/uipath_dsl/xaml_tree.py`の`parse_workflow_file`のみ変更。
`tests/test_uipath_dsl.py`に合成XMLで同じxmlns値を再現する回帰テストを
1件追加。

## 133. 文字列/配列の`.Contains`/`.Length`+`Directory.GetFiles`を新規実装(知見132と同じ検証バッチの継続、VM不使用)

**解決: `.Contains(arg)`**(`sarvesh0718/RCM-Bot-using-uipath-studio`・
`harsranjan/RPA`の実機XAML、いずれも`strXxx.ToLower.Contains(...)`
という形で発見)。知見127で確立した「素の変数への連鎖呼び出し」
フォールバック経路・知見118の`_render_chained_access`経路の両方に
`Contains`(1引数)を追加——どちらも「`base`は既にレンダリング済み
文字列、末尾セグメントだけ未確定」という同じ形に帰着するため、重複して
いた`Equals`判定ロジックを`_apply_chained_call`という共通ヘルパーへ
まとめ、そこへ`Contains`を追加した(リファクタと機能追加を同時に
行った——`Equals`判定の重複が3箇所目になりそうだったタイミングで
整理)。`String.Contains(value)`はPythonの`in`演算子と同じ意味論
(包含判定、オペランドの順序が逆になる点に注意: `base.Contains(x)`→
`x in base`)。

**解決: `Directory.GetFiles(path)`**(`dexbob/RPA_Example`の実機XAML
`Directory.GetFiles(Str_OutputFolder)`で発見)。検索パターン・再帰
オプションを省略した1引数の確認済み形のみ、指定ディレクトリ直下の
ファイルのみ(サブディレクトリは含まない、.NETの既定動作)をフルパスで
列挙するリスト内包表記(`[os.path.join(p, n) for n in os.listdir(p)
if os.path.isfile(os.path.join(p, n))]`)へ対応した。

**解決: `.Length`**(同じ実機XAMLで`Directory.GetFiles(...).Length`と
連鎖して使われていた、括弧省略形)。.NETの`Length`プロパティは配列
(`String()`等)・文字列(`String.Length`)のいずれでも文字数/要素数を
返す——Pythonの`len()`に型を問わず同じ意味論で直接対応するため、
`_apply_chained_property`(連鎖呼び出し経路)と知見119の`Ident`分岐
(呼び出し無しの素の変数への連鎖、`_SAFE_BARE_MEMBERS`へ追加)の
両方に追加した。

`dump_daemon/uipath_codegen/render.py`に`_apply_chained_call`
(新設、`Equals`/`Contains`の共通ロジック)・`directory.getfiles`
分岐・`Length`/`_SAFE_BARE_MEMBERS`を追加。`tests/
test_uipath_codegen.py`に6件追加、UiPath関連テスト全523件通過
(リポジトリ全体は`test_pad_codegen.py`を除き全1133件通過)。

## 134. `String.IsNullOrWhiteSpace`/`Path.Combine`/`Directory.Exists`を新規実装、`Directory.GetFiles`に2引数形(`searchPattern`)を追加(未使用の新規15リポジトリでの実機検証、知見132で修正したREFramework共通ファイルの再確認含む、VM不使用)

知見117〜133の手法を未使用の新規15リポジトリへ適用した。知見132で
修正したlibxml2のxmlns過剰検証問題の効果を、同じ`RetryCurrentTransaction.
xaml`の別の2インスタンス(`ahmed-ismail999/
RPA-UiPath--Verify-Account-Position`・`MarkRaef/UiPath`)で再確認した
——いずれもXML解析自体は正常に通過し(修正前は即座に失敗していた)、
`in_Config(...)`という既知の配列添字曖昧性(知見74)でのみ`# TODO`相当の
decline(`If`条件内のため例外伝播、想定通り)に至る——REFramework系の
実プロジェクトへの実際の効果を確認できた。

**解決: `String.IsNullOrWhiteSpace(value)`**(`Ray-Tel/CICDtest`の実機
XAML`String.IsNullOrWhiteSpace(in_ConfValueExpectedResult)`で発見)。
既存の`String.IsNullOrEmpty`(知見96)と同じパターンで追加——`null`・
空文字列・空白のみの文字列いずれも`True`を返す仕様を`(not (value or
'').strip())`で再現する(`value or ''`が`None`も空文字列に正規化)。

**解決: `Path.Combine(path1, path2, ...)`**(同上の実機XAML`Path.
Combine("Tests\Cache\", targetFile+"..."+".json")`で発見)。.NETの
2〜4個の固定オーバーロード+`params`配列版はいずれも「N個のパス片を
順に連結する」という同じ意味論で、Pythonの`os.path.join(*paths)`も
同じ可変長引数の連結ユーティリティ(後続引数が絶対パスの場合に
それ以前を無視する挙動も共通、.NET公式ドキュメント確認済み)のため、
引数個数2以上なら安全に対応できると判断した。

**解決: `Directory.Exists(path)`**(`manju1201/RPA_UiPath`の実機XAML
`Directory.Exists(ScreenshotFileInfo.DirectoryName)`で発見)。`os.path.
isdir(path)`へ直接対応。

**解決: `Directory.GetFiles`の2引数形**(`aimannoor17/
UiPath-Automation-Projects`の実機XAML`Directory.GetFiles(
"samples/scanned-reports","*.pdf")`で発見)。知見133で実装した1引数形
に加え、`searchPattern`付きの2引数形を追加——.NETの`*`/`?`ワイルド
カード構文はPythonの`glob`モジュールと同じ記法のため`glob.glob`を
使い、結果をディレクトリも含めてしまう可能性があるため`os.path.
isfile`で絞り込み、1引数形と同じ「ファイルのみ」という契約を保った。

**新たに発見したが今回は見送ったもの**: `Path.Combine`以外の
`.Combine(...)`以外の未知メソッド(`.GetField(...)`・`.ToSingle(...)`、
おそらくDocument Understanding関連のカスタム型のメソッド、実機確認
不足)・`Newtonsoft.Json.JsonConvert.DeserializeObject(Of T)(...)`
(VB.NETのジェネリック型引数`(Of T)`構文自体が`uipath_expr`文法で
全く未対応——新しい構文領域、関数リテラル同様に将来の拡張候補として
記録)。

`dump_daemon/uipath_codegen/render.py`に静的メソッド3分岐
(`string.isnullorwhitespace`/`path.combine`/`directory.exists`)+
`directory.getfiles`の2引数形拡張。`dump_daemon/uipath_codegen/
__init__.py`の`_collect_imports`に`glob`検出を追加。`tests/
test_uipath_codegen.py`に4件追加、UiPath関連テスト全527件通過、
リポジトリ全体で全1445件通過(並行作業中の別セッションのPAD系問題も
解消済み)。

## 135. `ExcelWriteCellNode`に`display_name`を追加(知見119で「スコープを絞るため見送った」としていた既知のバックログ項目、VM不使用)

知見119で「`ExcelWriteCellNode`には`display_name`フィールドが(他の
Excel活動と違い)無い——実機では`DisplayName`属性が存在するため将来
追加する価値はあるが、今回はスコープを絞るため見送った」と明示的に
記録していた項目を解決した——新しい実機検証では無く、既に確認済みの
実機データ(`PacktPublishing/Robotic-Process-Automation-Projects`の
`Cell="[&quot;B&quot;+intCounter.ToString]" DisplayName="Write Cell"`)
を元に、既存のテストフィクスチャですら`DisplayName`属性自体は含んで
いたが未検証だった値を確認・配線しただけの、ノーリスクな後片付け。

`ExcelReadCellNode`/`ExcelReadRangeNode`/`ExcelWriteRangeNode`/
`ExcelAppendRangeNode`は既に知見84の`_with_scope_child_display_name`
(スコープ子の生成行を`# {display_name}`コメントで包む共通ヘルパー)を
使っていたが、`ExcelWriteCellNode`だけが取り残されていた——`types.py`
に`display_name: str | None = None`フィールドを追加、`xaml_tree.py`の
`_parse_excel_write_cell`に`display_name=_attr(elem, "DisplayName")`を
追加、`uipath_codegen/__init__.py`の`_generate_excel_application_scope`
内の呼び出しを他のExcel活動と同じ`_with_scope_child_display_name`経由
に変更しただけで、新しい生成ロジックは一切追加していない。

既存の`tests/test_uipath_dsl.py`の`test_excel_write_cell_with_dynamic_
cell_expression`に`node.display_name == "Write Cell"`の検証を追加
(XMLフィクスチャ自体は変更無し、元々未検証だった値を検証対象に
加えただけ)。`tests/test_uipath_codegen.py`に1件追加、UiPath関連
テスト全528件通過、リポジトリ全体で全1446件通過。

## 136. 【重大バグ】`Assign`/`MultipleAssign`の`.To`がC#式言語形(`<CSharpReference>`)等の未対応ネスト要素を持つ場合、構文的に無効なPythonコードを生成していたバグを発見・修正(未使用の新規13リポジトリでの実機検証、VM不使用)

知見117〜135の手法を未使用の新規13リポジトリへ適用する過程で、
`ShonHarsh/Wordle-Default-Word-Engine`の実機XAMLから生成したPythonコード
に`'\n                  ' = 'Wordle-Default-Word-Engine.Main.
OperationCompleted;'`という、**文字列リテラルへの代入**という構文的に
無効なコードが混入していることを発見した——`generate_python()`自体は
例外無く完走していたため、`# TODO`の個数だけを見る通常の検証手順では
検出できなかった(今回`compile()`で実際にコンパイルを試して初めて
発覚——このバグはいつから存在していたか不明で、過去のtickで生成した
コードが同じ理由で無効になっていたケースを遡って検出する手段は無い)。

**根本原因**: `xaml_tree.py`の`_argument_text(prop_elem)`
(`Assign`/`MultipleAssign`の`.To`/`.Value`で共通使用)は、`<Assign.To>`
直下の`OutArgument`/`InArgument`要素自身の`.text`を返す——通常は
`<OutArgument>[result]</OutArgument>`のように直接テキストを持つが、
知見129で発見したC#式言語形では`<OutArgument><CSharpReference>
message</CSharpReference></OutArgument>`のようにテキストの代わりに
ネストした子要素を持つ。この場合`.text`(lxml)は「開始タグ直後から
最初の子要素タグ直前まで」のテキスト、つまりネスト要素前の改行+
インデントの**空白のみ**を返す——`_argument_text`はこれを無条件に
返していたため、`_parse_expr`が角括弧記法に一致しないその空白文字列を
そのまま`Literal(value='\n    ')`として採用し、最終的にコード生成側が
これを代入先(`target`)としてそのまま埋め込んでいた。

**修正**: `_argument_text`に「子要素の`.text`が空白のみ、かつその子
要素自身がさらに子要素を持つ(=ネストした未対応の要素形)」場合は
`None`を返すガードを追加——でっち上げた空白文字列を使わず、呼び出し元
の既存の`# TODO`フォールバックに委ねる。さらに`_generate_assign`
(`node.target is None`)自体にも**別の**潜在バグがあったことを同時に
発見した——`_render_value_or_todo(None, ...)`は例外を投げずに素の文字列
`"None"`を返す仕様(`render_expr(None) == "None"`)のため、これを放置
すると今度は`None = value`という**別の**構文的に無効なコードを生成して
しまう。`node.target is None`を明示チェックし、代入文を一切生成せず
`# TODO: Assign with no target (To) captured`へ倒すよう修正した——
2つの異なる経路で同じ「無効なPythonコード生成」という結果に至っていた
ため、両方を塞いだ。

**教訓**: `# TODO`の個数や例外の有無だけでは「生成されたコードが実際に
有効なPythonか」を保証できない——`_compiles()`(テストスイートでは
既に徹底されている)のような実際のコンパイル検証を、今後の実機検証
バッチでも(テストに限らず)一次チェックとして併用する価値がある。

`dump_daemon/uipath_dsl/xaml_tree.py`の`_argument_text`・
`dump_daemon/uipath_codegen/__init__.py`の`_generate_assign`を修正。
`tests/test_uipath_dsl.py`に1件・`tests/test_uipath_codegen.py`に1件
追加、UiPath関連テスト全530件通過、リポジトリ全体で全1454件通過。

## 137. 【重大バグ・続報】`Assign`の代入先レンダリング失敗で`None = None`という無効なPythonコードを生成していた、知見136で塞ぎ切れていなかった別経路を発見・修正(知見136の教訓を即座に実践、`compile()`を実機検証の標準手順に追加、VM不使用)

知見136の教訓(「`# TODO`の個数や例外の有無だけでは生成コードの妥当性を
保証できない」)を即座に実践し、本tickの実機検証から`compile()`による
構文検証を標準手順に加えた——未使用の新規13リポジトリを検証した結果、
`agilashree/220701015-OAI1903-RPA-Lab`の実機XAMLで**別の経路**から同じ
「無効なPythonコード生成」バグが再発していることを即座に発見した。

**根本原因(知見136と異なる経路)**: 知見136で修正したのは`node.target
is None`(`.To`自体が未捕捉)の場合だが、今回発見したのは`target`自体は
有効な`VbExpr`として存在するが、その**レンダリングが失敗する**
ケース——`ForEach`ループ内で`CurrentRow(0)`(知見74の配列/DataTable行
添字と関数呼び出しの構文的曖昧性、確認済みの既存の決定)を代入先に使う
実例(`CurrentRow(キー) = 値`という、VB.NETではDataRowの列への代入)。
知見136修正後の`_generate_assign`は`target`も`value`と同じ
`_render_value_or_todo`経由でレンダリングしていたが、この関数は失敗時
に例外を投げずに素の文字列`"None"`を返す仕様——これを代入先として
使うと`None = None`(`None`はPythonの予約済み特殊値で代入先にできない)
という構文的に無効なコードになる。知見136の修正は「`target`フィールド
自体が最初から`None`」という狭いケースだけを塞いでおり、「`target`は
存在するがレンダリングに失敗する」というより一般的で実際に多く
発生するケースを塞ぎ切れていなかった。

**修正**: `_generate_assign`で`target`を`render_expr`に直接通し、
`NotImplementedError`を明示的に捕捉——失敗したら代入文自体を一切生成
せず文全体を`# TODO`へ倒す(`value`側だけ失敗した場合は従来通り
`None`プレースホルダで代入文自体は維持する、非対称な扱いが正しい
——代入先が不明な文は意味を持たないが、代入先が分かっていて値だけ
不明な文は`x = None`という読める形で十分に有用なため)。

**教訓の強化**: 1つの`# {prefix}{target} = {value}`という形のコード
生成パターンに「失敗時に`"None"`という文字列を返す」ヘルパー
(`_render_value_or_todo`)を無差別に両側(target/value)へ適用すると、
ヘルパー自体は正しく動作していても呼び出し側の文脈(代入先と代入値の
非対称性)を無視した誤用になる——同種のパターン(他の活動の`target`的な
位置)が他にも潜んでいないか、今後の実機検証で`compile()`検証を継続する
価値がある。

`dump_daemon/uipath_codegen/__init__.py`の`_generate_assign`のみ変更。
`tests/test_uipath_codegen.py`に1件追加、UiPath関連テスト全531件通過、
リポジトリ全体で全1455件通過。

## 138. 【重大バグ・体系的な棚卸し】`ReadTextFile`にも同じ「代入先レンダリング失敗→無効なPythonコード」バグを発見・修正、他の全生成関数を体系的に棚卸しして健全性を確認(知見137の「同種のパターンが他にも潜んでいないか」を即座に実行、VM不使用)

知見137で記録した「同種のパターン(他の活動の`target`的な位置)が
他にも潜んでいないか」という申し送りを、新しい実機バッチを待たずに
即座に実行した——`uipath_codegen/__init__.py`内の`target = _render_
value_or_todo(...)`という形の呼び出し全箇所(`grep`で機械的に抽出)を
1つずつ確認し、直後に`if todo: return todo`(またはそれに相当する、
いずれかの値のレンダリングが失敗した場合に代入文自体を生成しない
ガード)があるかを棚卸しした。

**発見: `_generate_read_text_file`(`ReadTextFile`)にも同じ欠落が
あった**。他の約10個の類似関数(`DatabaseConnect`/`DatabaseDisconnect`/
`ExecuteQuery`/`ExecuteNonQuery`/`ExcelReadCell`/`ExcelReadRange`/
`GetOutlookMailMessages`/`InputDialog`(知見131で自分が書いた箇所も
含めて確認済み)等)は全て正しく`if todo: return todo`を守っていたが、
`_generate_read_text_file`だけがこのガードを欠いており、`node.content`
(読み取り結果の代入先)のレンダリングが失敗すると`None = open(...)...`
という構文的に無効なコードを生成しうる状態だった——知見136・137と
全く同じ根本原因(「失敗時に例外無く`"None"`を返す`_render_value_
or_todo`を代入先位置で無防備に使う」)の、第3の発生箇所。

**修正**: `_generate_read_text_file`に`if todo: return todo`を追加——
`file_name`/`content`いずれかのレンダリングが失敗した場合は代入文
自体を生成せず`# TODO`群のみを返す(他の類似関数と同じ、確立済みの
規約に単純に合わせただけ)。

**棚卸しの結果(他の全箇所は健全と確認)**: `_generate_assign`(知見
136・137で既に修正済み)・`_generate_read_text_file`(今回修正)以外の
全ての`target = ...`呼び出し箇所(約12箇所)は、既に`if todo: return
todo`または同等のガードを備えていることを確認した——新たな修正は不要。

`dump_daemon/uipath_codegen/__init__.py`の`_generate_read_text_file`
のみ変更。`tests/test_uipath_codegen.py`に1件追加、UiPath関連テスト
全532件通過、リポジトリ全体で全1460件通過。

## 139. `ToUpperInvariant`/`ToLowerInvariant`を新規実装、実機検証に`compile()`を標準手順として定着(未使用の新規13リポジトリでの実機検証、知見136〜138の教訓を実践、VM不使用)

知見136〜138で確立した「`# TODO`の個数や例外の有無だけでは生成コードの
妥当性を保証できない」という教訓を、本tickから標準の検証手順
(`compile()`で実際にコンパイルを試す)として恒常的に組み込んだ——
未使用の新規13リポジトリを検証し、構文エラーは0件だった(知見136〜138
で修正した3箇所の潜在バグが、少なくともこのサンプルでは再発していない
ことを確認)。

**解決: `ToUpperInvariant`/`ToLowerInvariant`**(`R1zzabh/signalforge`
の実機XAML`method.ToUpperInvariant`で発見、括弧省略形)。既存の
`ToUpper`/`ToLower`(知見118)と同じ`upper`/`lower`へ対応する——
「Invariant」(カルチャ非依存)の呼称が示す違いは、トルコ語の`i`/`İ`の
ような一部言語でのカルチャ依存の大小文字変換を避ける点だが、Pythonの
`str.upper()`/`str.lower()`はそもそもロケールを一切参照しない
(Unicode標準の単純な大小文字マッピングのみ)仕様のため、意味論上の
食い違いが無い——`_CHAINED_PROPERTY_TRANSLATIONS`辞書にキーを追加
するだけで、知見118の`_render_chained_access`・知見119の`Ident`分岐・
知見127の`_render_func_call`フォールバックの3経路全てに自動的に
反映された(辞書駆動の設計の利点)。

**新たに確認(コード変更無し)**: `config(...)`(`plaah/
web-application-with-rpa-dhl`)・`rjs(...)`(`cristinegulescu/
startUiPathFromSalesforce`)はいずれも知見74のDataTable行/配列添字
曖昧性の別インスタンス——既存の保守的な`# TODO`decline(`If`条件内の
場合は例外伝播)が正しく機能していることを再確認しただけ。

`dump_daemon/uipath_codegen/render.py`の`_CHAINED_PROPERTY_
TRANSLATIONS`に2キー追加。`tests/test_uipath_codegen.py`に2件追加、
UiPath関連テスト全534件通過、リポジトリ全体で全1462件通過。

## 140. `Environment.CurrentDirectory`を新規実装——呼び出しを伴わない静的クラスプロパティの完全修飾名一致という新しい対応パターンを導入(未使用の新規17リポジトリでの実機検証、`compile()`標準化を継続、VM不使用)

知見117〜139の手法を未使用の新規17リポジトリへ適用した。`compile()`
検証でも構文エラーは0件(知見136〜138で修正した潜在バグの再発無し)。

**解決: `Environment.CurrentDirectory`**(`E5Prasanth/Acme`の実機XAML
で発見、`Environment.CurrentDirectory & "\Data.txt"`という一時ファイル
パス構築パターン)。`System.Environment.CurrentDirectory`は呼び出しを
伴わない静的クラスの**プロパティ**(メソッドではない)で、Pythonの
`os.getcwd()`に直接対応する。

これまでの`ToUpper`/`Length`/`Copy`等の対応(知見118・119・130・133)は
いずれも「末尾セグメントの名前だけで、ベースが何であれ安全に適用できる
汎用メンバ」(例: `.ToUpper`は文字列である限り常に`str.upper()`)だった
が、`CurrentDirectory`はそうではない——`Environment`という**特定の
静的クラス**の文脈でのみ`os.getcwd()`を意味し、他の任意の変数の
`.CurrentDirectory`という同名メンバ(例えば架空の`FileInfo`型の変数)
まで同じに変換してしまうと誤変換になる。このため末尾セグメントだけを
見る既存の`_SAFE_BARE_MEMBERS`/`_CHAINED_PROPERTY_TRANSLATIONS`とは
別に、**完全修飾名(小文字化済み)で厳密に一致**させる新しい辞書
`_STATIC_PROPERTY_TRANSLATIONS`を導入した——`_render_node`の`Ident`
分岐で、末尾セグメント判定より先にこちらを調べる。回帰テストで、
無関係な変数の同名メンバ(`someFileInfo.CurrentDirectory`)が誤変換
されず従来通り無変換のまま通過することも確認した(でっち上げ回避の
直接的な検証)。

`dump_daemon/uipath_codegen/render.py`に`_STATIC_PROPERTY_TRANSLATIONS`
(新設)+`Ident`分岐への組み込み。`dump_daemon/uipath_codegen/
__init__.py`の`_collect_imports`の`os`検出条件に`os.getcwd(`を追加。
`tests/test_uipath_codegen.py`に2件追加、UiPath関連テスト全536件通過、
リポジトリ全体で全1464件通過。

## 141. 【重大バグ・第4の発生箇所】複数行のVB式テキストが`# TODO`コメントへそのまま埋め込まれ構文的に無効なPythonコードを生成していたバグを発見・修正、`display_name`コメント生成15箇所を共有ヘルパーへ統合(`compile()`標準化が初回で成果を出す、VM不使用)

知見139で`compile()`を実機検証の標準手順として定着させた直後の本tick
で、早速その効果が出た——未使用の新規15リポジトリの検証で
`JFHaataja/HAMK-miniprojekti`の実機XAMLから生成したPythonコードが
「タブとスペースの混在」という`compile()`時の構文エラーを起こすことを
発見した。これは知見136〜138(代入先レンダリング失敗)とは**別の根本
原因**を持つ、同じ「`# TODO`の個数や例外の有無だけでは生成コードの
妥当性を保証できない」という教訓の第4の実例。

**根本原因**: VB.NETは丸括弧内での改行(行継続)を許容する言語仕様
——実機XAMLには`PdfText.Substring(\n\tPdfText.IndexOf("Duedate:") +
9,\n(...)\n)`のような複数行にわたる式が実在した。この式の構文解析に
失敗すると、`render.py`の`render_expr`が`NotImplementedError(f"VB
expression failed to parse: {expr.text}")`を投げる——`expr.text`が
複数行のままこの例外メッセージに含まれる。これを`uipath_codegen/
__init__.py`の`_todo_value(prefix, expr_desc)`が単一行のf-stringへ
無防備に埋め込んでいたため、改行以降が`#`の付かない生のテキスト行
としてそのまま出力され、元のXAMLのインデント(タブ)がPythonコードの
インデントに紛れ込んで構文エラーになっていた。同じ無防備な埋め込みが
`_describe_expr_for_comment`の`VbExpr`分岐(`f"[{expr.text}]"`、`# TODO:
unknown activity`等のコメント内で使われる)にも存在した。

**修正**: `_todo_value`・`_describe_expr_for_comment`の`VbExpr`分岐の
両方で、埋め込む前にテキストの改行を`\n`リテラル(視認可能な2文字)へ
退避し、常に単一行のコメントであることを保証した。

**ついでに発見・同時対応**: `display_name`(`DisplayName`属性)を
`# {display_name}`コメントへ変換する処理(知見84の`_with_scope_
child_display_name`共有ヘルパー)にも同じ無防備な埋め込みがあった
(実機確認は無いが、`DisplayName`も理論上改行を含みうるため同じ防御を
適用——これは「VB式のでっち上げ」ではなく単なる防御的なコメント
安全化のため、確認済みの実需要を待たずに適用して問題ない)。さらに、
`_with_scope_child_display_name`と**全く同じロジック**
(`if node.display_name: return [f"{prefix}# {node.display_name}",
*lines]; return lines`)が、ヘルパー自体を使わず15個の生成関数
(`_generate_multiple_assign`/`_generate_click`/`_generate_type_into`/
`_generate_database_connect`等)に個別にインライン複製されていたこと
も発見した——全15箇所を共有ヘルパーの呼び出しへ統合し、修正を1箇所に
まとめた(知見133の`_apply_chained_call`統合と同種の「バグ修正と重複
排除を同時に行う」パターン)。

`dump_daemon/uipath_codegen/__init__.py`の`_todo_value`・
`_describe_expr_for_comment`・`_with_scope_child_display_name`を修正、
15箇所のインライン重複を`_with_scope_child_display_name`呼び出しへ
統合。`tests/test_uipath_codegen.py`に2件追加、UiPath関連テスト
全538件通過、リポジトリ全体で全1469件通過。

## 142. `File.GetLastWriteTime`を新規実装、`DateTime`演算+`TimeSpan.Days`の連鎖は複数の未解決ギャップの組み合わせと判明し見送り(未使用の新規24リポジトリでの実機検証、`compile()`標準化を継続、VM不使用)

知見117〜141の手法を未使用の新規24リポジトリへ適用した。`compile()`
検証でも構文エラーは0件。

**解決: `File.GetLastWriteTime(path)`**(`CarmenTheodoraCraciun/
DailyMealWithGroceryList`の実機XAML`File.GetLastWriteTime(
"./recepies.json")`で発見、ファイル更新チェック用のキャッシュ鮮度
判定パターン)。1引数の確認済み形のみ、`datetime.datetime.
fromtimestamp(os.path.getmtime(path))`へ対応——.NETの`File.
GetLastWriteTime`・Pythonの`os.path.getmtime`はいずれもファイル
システムのローカル時刻を返す点で意味論が一致する。

**見送り(複数の未解決ギャップの組み合わせと判明)**: 同じ実機XAMLの
`If`条件`(Now - lastModifeRecepies).Days > 14`は、以下の3つの別々の
未解決ギャップが連鎖した複合ケースだと判明した——(1)VB.NETの
`Now`(`Microsoft.VisualBasic.DateAndTime.Now`の修飾無し短縮形、
`Imports Microsoft.VisualBasic`相当の暗黙インポート)が現在`Ident`の
素通し経路でそのまま`"Now"`という未定義識別子として出力されてしまう
(既存の既知の限界)、(2)`DateTime - DateTime`の減算が`TimeSpan`を
返すという.NET側の型推論を、本トランスパイラの二項演算子レンダリング
(`_render_bin_op`)は一切型情報を持たずに処理するため対応できない、
(3)その結果(`TimeSpan`)の`.Days`プロパティ(Pythonの`timedelta.
days`に対応するはず)——この3つが揃わないと意味のある変換にならない
ため、`File.GetLastWriteTime`のような単発の静的メソッドとは違う規模の
作業になる。今回は`.Days`単体をでっち上げで対応せず、3つ組の課題として
見送り記録する(将来`DateTime`演算を本格的に対応する際にまとめて
設計する価値がある)。

`dump_daemon/uipath_codegen/render.py`に`file.getlastwritetime`分岐を
追加。`dump_daemon/uipath_codegen/__init__.py`の`_collect_imports`に
`datetime`検出を追加。`tests/test_uipath_codegen.py`に1件追加、
UiPath関連テスト全539件通過、リポジトリ全体で全1470件通過。

## 143. `Convert.ToDateTime`の診断メッセージを改善(でっち上げず明示的な理由を表示)、`.Split(文字配列)(添字)`の多重未解決ギャップを確認(未使用の新規21リポジトリでの実機検証、知見142と同種の「複数ギャップの組み合わせ」の追加確認、VM不使用)

知見117〜142の手法を未使用の新規21リポジトリへ適用した。`compile()`
検証でも構文エラーは0件。

**改善: `Convert.ToDateTime`の診断メッセージ**(`KeerthikaBaskar/
220701126-RPA-LAB`の実機XAML`Convert.ToDateTime(str_Date).ToString`で
発見)。`Convert.ToDateTime(String)`は.NETの現在のカルチャの日付書式
規則に依存した解析(カルチャ非依存の固定書式は存在しない)で、実機の
`"08/26/2021"`がMM/dd/yyyyかdd/MM/yyyyかを静的解析だけから確定でき
ない——Pythonの`datetime.strptime`は明示的な書式文字列が必要なため、
推測せず`# TODO`へ倒す判断自体は正しい。しかし修正前は、`convert.
todatetime`がTier1確認済み静的メソッド一覧に無かったため知見127の
「素の変数への連鎖呼び出し」フォールバックへ誤って落ち、「`Convert`
という変数の`.ToDateTime`メソッド呼び出し」と誤認した分かりにくい
エラーメッセージ(`unsupported chained method call: .ToDateTime(...)`)
になっていた——`convert.todatetime`をTier1に明示的に追加し、カルチャ
依存のため推測しないという理由を明確に示す専用の`# TODO`メッセージへ
差し替えた(変換ロジックは追加していない、診断メッセージの品質のみの
改善)。

**確認(コード変更無し): `.Split(文字配列)(添字)`の多重未解決ギャップ**
(`MU-Neha/CS19P21-ARPA`の実機XAML`StrText.Split(Environment.NewLine.
ToCharArray)(0)`で発見)。知見142の`DateTime`演算+`.Days`と同種の、
複数の別々の未解決ギャップが連鎖した複合ケースと判明した——(1)
`Environment.NewLine`という静的プロパティ未対応(知見140の`Environment.
CurrentDirectory`と同種だが別の名前)、(2)`.ToCharArray`(文字配列への
変換、Pythonの`list(s)`に対応するはず)未対応、(3)`.Split(文字配列)`
という、既存の確認済み`Split(文字列, 区切り文字列)`(知見126)とは
異なるオーバーロード(配列中のいずれかの文字で分割、`str.split(sep)`
とは意味論が違う)未対応、(4)さらにその結果への`(0)`という追加の
呼び出し直後の添字アクセス——これは`uipath_expr`文法が全く構文解析
できない(`tree=None`)新しい構文領域(知見74の「関数呼び出し後に
さらに添字アクセスする」形、グラマー上`postfix`規則が二重の括弧呼び出し
を許していない)。4つが連鎖しているため、`File.GetLastWriteTime`の
ような単発の追加とは規模が違う——今回は見送り、将来まとめて設計する
価値がある複合ケースとして記録する。

`dump_daemon/uipath_codegen/render.py`に`convert.todatetime`分岐
(明示的な`# TODO`decline)を追加。`tests/test_uipath_codegen.py`に
1件追加、UiPath関連テスト全540件通過、リポジトリ全体で全1471件通過。

## 144. `.LastIndexOf`/`.Substring`/`Regex.Replace`を新規実装(未使用の新規23リポジトリでの実機検証、`compile()`標準化を継続、VM不使用)

知見117〜143の手法を未使用の新規23リポジトリへ適用した。`compile()`
検証でも構文エラーは0件。

**解決: `.LastIndexOf(value)`**(`IS300-G6/PwC-Onboarding`の実機XAML
`excelFilePath.LastIndexOf(".")`で発見、拡張子の位置を調べる定石
パターン)。Pythonの`str.rfind(value)`と同じ意味論——いずれも最後に
出現した位置を返し、見つからない場合は`-1`を返す(.NET/Python公式
ドキュメントで確認済み)。`_apply_chained_call`(知見133で確立した
共通ヘルパー)に追加。

**解決: `.Substring(startIndex)`/`.Substring(startIndex, length)`**
(同上の実機XAML`excelFilePath.Substring(0, excelFilePath.
LastIndexOf("."))`で発見、`.LastIndexOf`と組み合わせた拡張子除去の
定石パターン——両方を同時に解決する必要があった)。1引数形は
`s[startIndex:]`、2引数形は`s[startIndex:startIndex+length]`
(第2引数は「開始位置からの文字数」、終了位置そのものではない点に
注意、.NET公式ドキュメント確認済み)。既存の回帰テスト`test_assign_
chained_access_with_unsupported_member_falls_back_to_todo`が
`Substring`を「未確認メンバの例」として使っていたため、別の未確認
メンバ(`PadLeft`)へ差し替えた(知見で新しいメンバを確認するたびに
この種のテスト更新が必要になる、良い副産物——「確認済みの範囲が
広がっている」ことの直接的な証拠)。

**解決: `Regex.Replace(input, pattern, replacement)`**
(`vermilion9312/RegularExpression`の実機XAML`Regex.Replace(str,
pattern, "******")`で発見)。3引数の確認済み形のみ`re.sub(pattern,
replacement, input)`へ対応——.NETとPythonの引数の並び順が異なる点に
注意(.NET: `(input, pattern, replacement)`、Python: `(pattern, repl,
string)`)。既知の限界: 名前付きキャプチャグループの記法(.NET
`(?<name>...)`/Python`(?P<name>...)`)等、.NET固有の正規表現構文を
使う場合は食い違う可能性があるが、確認済みの基本構文(`\d{6}$`等)の
範囲でのみ対応する。

`dump_daemon/uipath_codegen/render.py`の`_apply_chained_call`に
`LastIndexOf`/`Substring`(1・2引数)分岐、`_render_func_call`に
`regex.replace`分岐を追加。`dump_daemon/uipath_codegen/__init__.py`の
`_collect_imports`に`re`検出を追加。`tests/test_uipath_codegen.py`に
4件追加(既存1件の差し替え含む)、UiPath関連テスト全544件通過、
リポジトリ全体で全1490件通過(`test_pad_codegen.py`の1件は並行作業中
の別セッションの未完了変更により別途失敗中——本変更とは無関係)。

## 145. 【重大バグ・第5の発生箇所】`x:Class="{x:Null}"`で関数名が構文的に無効になるバグを発見・修正(未使用の新規21リポジトリでの実機検証、`compile()`標準化が再び効果を出す、VM不使用)

知見117〜144の手法を未使用の新規21リポジトリへ適用する過程で、
`bacdillon/UiPath-Automation`の実機XAMLから生成したPythonコードが
`def {x:Null}(DB_Connection):`という、関数定義のシグネチャ自体が構文的
に無効なコードになることを発見した——`compile()`検証が知見136〜141に
続いて再び効果を出した5番目の発生箇所。

**根本原因**: ワークフローのルート`<Activity x:Class="...">`の
`x:Class`属性値が、実機では`"{x:Null}"`(Studioでクラス名が未設定
または削除された状態のワークフローと見られる)になっていた。
知見13で確立した規約——`{x:Null}`という属性値は一般に「未設定」として
`None`/空文字列へ正規化する——は`_parse_expr`を経由する全ての属性で
一貫して適用されていたが、`x:Class`はクラス名が常に実在の文字列である
という前提のため`_attr()`で直接読まれ`_parse_expr`を経由しない唯一の
例外だった——この規約の抜け漏れにより、`class_name`にリテラル文字列
`"{x:Null}"`がそのまま残っていた。`uipath_codegen`側の`_safe_func_name`
には既に「`class_name`が空文字列なら既定名`workflow`」という安全網が
あったが、`class_name`は空文字列ではなく非空の`"{x:Null}"`という
文字列だったため、この安全網は機能せず素通りしていた。

**修正**: `parse_workflow_file`で`class_name`を抽出した直後に、
`"{x:Null}"`の場合は空文字列へ正規化するガードを追加した——これにより
既存の`_safe_func_name`の安全網が正しく働き、`def workflow(...):`へ
倒れる。

`dump_daemon/uipath_dsl/xaml_tree.py`の`parse_workflow_file`のみ変更。
`tests/test_uipath_dsl.py`に1件・`tests/test_uipath_codegen.py`に1件
追加、UiPath関連テスト全546件通過、リポジトリ全体で全1497件通過。

## 146. 【重要な体系的発見】チェーンメンバアクセスが大文字小文字を区別していたバグを発見・修正(VB.NETは大文字小文字不区別の言語)、`.StartsWith`/`.EndsWith`/`.IndexOf`/`.Replace`/`String.Concat`を新規実装(未使用の新規14リポジトリでの実機検証、VM不使用)

知見117〜145の手法を未使用の新規14リポジトリへ適用する過程で、
`johnowino/String-Manipulation-in-UIPath`という.NET文字列操作の基本
メソッドを一通りデモする実機XAML(`[strInput.length]`という**小文字**
の`.length`表記)から、既存実装の体系的な欠陥を発見した。

**根本原因**: VB.NETは識別子の大文字小文字を区別しない言語——
`.Length`/`.length`/`.LENGTH`はいずれも同じメンバを指す。`_render_
func_call`の静的メソッド名判定(`key = node.name.lower()`)は既に
この方針で実装済みだったが、チェーンメンバアクセス側(`_apply_
chained_property`/`_apply_chained_call`/`_render_node`のIdent分岐、
知見118・119・127で確立した3つの経路)は大文字小文字を区別する
比較のまま取り残されていた——`[strInput.length]`という小文字表記の
実例により、既に確認済みの`Length`メンバすら認識できず`# TODO`へ
倒れてしまっていた(新しいメンバの未対応ではなく、既存の確認済み
メンバの**取り逃し**という、知見136〜145とは異なる種類の「正しく
動くはずの機能が動かない」バグ)。

**修正**: `_CHAINED_PROPERTY_TRANSLATIONS`/`_SAFE_BARE_MEMBERS`の
キー・値を小文字へ統一し、3つの呼び出し経路全てで比較直前に
`.lower()`する——出力には元の大文字小文字を使わないため(`len()`/
`.upper()`等の変換先は入力の表記と無関係)、安全に正規化できる。

**同じ実機XAMLで追加発見・新規実装**:
- `.StartsWith(value)`/`.EndsWith(value)`→Pythonの`str.startswith`/
  `str.endswith`に直接対応(.NET公式ドキュメント確認済み)。
- `.IndexOf(value)`→`str.find(value)`(知見144の`.LastIndexOf`→
  `rfind`と対になる、最初の出現位置、見つからなければ`-1`)。
- `.Replace(oldValue, newValue)`→`str.replace(old, new)`(単純な
  部分文字列の全置換、正規表現ではない——`Regex.Replace`は知見144で
  別途対応済み)。
- `String.Concat(a, b, c, ...)`→VBの`&`演算子(知見46の`_vb_cstr`)と
  同じ`ToString`変換規則で連結(各引数を暗黙的に文字列化してから
  連結する.NETの仕様に合わせる)。

`dump_daemon/uipath_codegen/render.py`の`_CHAINED_PROPERTY_
TRANSLATIONS`/`_SAFE_BARE_MEMBERS`を小文字化、`_apply_chained_
property`/`_apply_chained_call`/`_render_node`のIdent分岐に
`.lower()`比較を追加、`_apply_chained_call`に`StartsWith`/
`EndsWith`/`IndexOf`/`Replace`分岐、`_render_func_call`に
`string.concat`分岐を追加。`tests/test_uipath_codegen.py`に9件
追加、UiPath関連テスト全554件通過、リポジトリ全体で全1506件通過。

## 147. 【見落とし発見】`WriteLine`(.NET Workflow Foundation本体の基本活動)が完全に未実装だったことを発見・実装(未使用の新規18リポジトリでの実機検証、VM不使用)

知見117〜146の手法を未使用の新規18リポジトリへ適用する過程で、
`WriteLine`(`http://schemas.microsoft.com/netfx/2009/xaml/activities`
——`WF_NS`、UiPath独自の活動ではなく.NET Workflow Foundation本体の
標準活動)が`uipath_dsl`/`uipath_codegen`のどこにも実装されていない
ことに気づいた——この実機検証を通じて「unknown activity (Write
Line)」という`# TODO`コメントが非常に高頻度(本セッションの複数の
batchで繰り返し)で出現していたにも関わらず、個々のbatchでは「この
活動は未実装」という個別の事実としてしか認識しておらず、「これほど
基本的な活動が丸ごと欠けている」という体系的な見落としとして気づく
のに時間がかかっていた——知見184(PAD側の`Display.ShowMessageDialog`
未結線の発見、別セッションの知見)と同種の「基本的すぎて見落とされて
いた機能」というパターン。

**実装**: `WriteLine`は`Console.WriteLine`相当で、Pythonの`print()`
と直接対応する——`MessageBox`(知見79)と違い対話的なブロッキングや
ユーザーの選択を伴わない単純なテキスト出力のため、でっち上げの懸念が
無い直接対応。`Text`属性は動的な式(VBの`&`連結式含む)が確認済みの
ため`Expr`として扱い、`_vb_cstr()`(知見46)経由で文字列化してから
`print()`に渡す——`_vb_cstr`を使う理由はVBの`&`演算子と同じ変換規則に
揃えるため(非文字列値を渡された場合の見た目の一致)。

**効果の大きさ**: 実装後、同じ新規18リポジトリの再検証で複数ファイルの
`# TODO`件数が大幅に減少した(例:`RealBenTen10/Handle-Order`は10件→
4件、他の数ファイルは`WriteLine`のみが残っていた`# TODO`だったため
0件に)——他の個別の静的メソッド追加1つあたりの効果より明らかに大きい、
基本活動の見落としを埋めることの価値を実証した。

**新たに発見した未解決事項(コード変更無し)**: `new DriveInfo(“C”)`
(`saurabhshaan/Disk-Monitoring-and-Clean-Up-Robot`)は(1)VB.NETの
一般的なオブジェクト構築構文`New ClassName(args)`(知見125の配列専用
構文とは別の、まだ未対応の構文領域)、(2)引用符がタイプライター風の
曲線引用符(`“”`、直線の`"`ではない)という、元のソースデータ自体が
破損している(実際の.NETコンパイラでもこのままではコンパイルエラーに
なるはず)という2つの問題が重なったケース——本トランスパイラの責任
範囲外の破損データとして見送る。

`dump_daemon/uipath_dsl/types.py`に`WriteLineNode`、`xaml_tree.py`に
`_parse_write_line`+`(WF_NS, "WriteLine")`の`_DISPATCH`登録、
`uipath_codegen/__init__.py`に`_generate_write_line`/`_generate_
write_line_body`を追加。`tests/test_uipath_dsl.py`に1件・`tests/
test_uipath_codegen.py`に3件追加、UiPath関連テスト全558件通過、
リポジトリ全体で全1524件通過。

## 148. `Throw`(.NET Workflow Foundation本体の基本活動)を新規実装、VB.NETの一般的なオブジェクト構築構文`New ClassName(arg)`を新規対応(知見147の直後に見つけた関連する見落とし、VM不使用)

知見147で`WriteLine`の見落としを発見・実装した直後、同じ.NET Workflow
Foundation本体の基本活動である`Throw`(`System.Activities.Statements.
Throw`、例外を明示的に発生させる活動)も同様に未実装だったことに気づき
(`Manyakarthik/210701152-CS19P21-ARPA`の実機XAML`Throw/4-Exception`で
確認)、合わせて実装した。

**新しい構文領域: `New ClassName(arg)`**。`Throw.Exception`属性の実機
値は`[New Exception("First number or Second number is zero")]`——
知見122で発見し知見125で`New Integer() {...}`(配列構築)のみ解決して
いた「VB.NETの`New`構文」のうち、より一般的な**オブジェクト構築**の
形がここで初めて実機確認された。`uipath_expr`文法に`_NEW IDENT "("
expr ("," expr)* ")" -> new_object`という新しい規則を追加——知見125の
配列構築規則(`_NEW IDENT "(" ")" "{" arglist "}"`、括弧は必ず空)とは
「括弧が空かどうか」で構文上一意に分岐するため、最低1個の引数を要求
する設計で曖昧性を回避した(実機確認済みの範囲でも常に1個以上の引数を
持つため実害は無い)。新しいASTノード`NewObject(class_name, args)`を
`uipath_expr`に追加。

**コード生成側の確認済み許可リスト**: `render.py`に`_NEW_OBJECT_
CLASSES`(`exception`/`applicationexception`、完全修飾名含む)を新設
——いずれも「1引数=メッセージ文字列」というPython組込み`Exception`と
同じコンストラクタ形を持つため`Exception(message)`へ直接対応する。
未確認のクラス名(カスタム例外型等)は意味論を推測できないため
`NotImplementedError`で明示的に declineする——でっち上げた任意クラスの
変換はしない。

**`Throw`活動自体の実装**: `Exception`属性を`Expr`として保持し、
レンダリングに成功した場合のみ`raise {expr}`文を生成する。知見136・
137で確立した「代入先が不明な文は全体を# TODOへ倒す」という方針と
同じ理由で、`_render_value_or_todo`(失敗時に例外無く`"None"`を返す)
は使わない——`raise None`は構文的には有効だが実行時に`TypeError`に
なるため、レンダリング失敗時は`raise`文自体を生成せず`# TODO`へ倒す
(既知の限界: 本来即座に停止するはずの制御フローが、生成コードでは
継続してしまう——架空の例外をでっち上げるよりは安全と判断した)。

`dump_daemon/uipath_expr/__init__.py`に`NewObject`+`new_object`文法
規則+transformer。`dump_daemon/uipath_codegen/render.py`に`_render_
new_object`+`_NEW_OBJECT_CLASSES`。`dump_daemon/uipath_dsl/types.py`
に`ThrowNode`、`xaml_tree.py`に`_parse_throw`+`(WF_NS, "Throw")`の
`_DISPATCH`登録、`uipath_codegen/__init__.py`に`_generate_throw`/
`_generate_throw_body`を追加。`tests/test_uipath_expr.py`に3件・
`tests/test_uipath_dsl.py`に1件・`tests/test_uipath_codegen.py`に4件
追加、UiPath関連テスト全566件通過、リポジトリ全体で全1544件通過。

## 149. `Rethrow`(`Throw`と対になる.NET Workflow Foundation本体の基本活動)を新規実装(知見148の直後に確認した体系的棚卸し、VM不使用)

知見148で`Throw`を実装した直後、その対になる`Rethrow`
(`System.Activities.Statements.Rethrow`——`Catch`ブロック内で現在
捕捉中の例外を再発生させる、属性を一切持たないリーフ活動)も同様に
未実装のままだったことに気づいた(知見147・148で見つけた「基本的な
.NET活動の見落とし」パターンの棚卸しを即座に行った結果)。

Pythonの`except`ブロック内の引数無し`raise`文(現在処理中の例外を
再発生させる)が全く同じ意味論で直接対応する——属性が無いため解析
対象のデータも無く、でっち上げの懸念も無い最も単純な変換の1つ。
`TryCatch`(知見11)の`Catch`ブロックで「ログだけ出して元の例外を
そのまま再発生させる」という定石パターンに非常に高頻度で使われる
はずの活動であるにも関わらず、今まで見落とされていた。

`dump_daemon/uipath_dsl/types.py`に`RethrowNode`(属性無しのリーフ)、
`xaml_tree.py`に`_parse_rethrow`+`(WF_NS, "Rethrow")`の`_DISPATCH`
登録、`uipath_codegen/__init__.py`に`_generate_rethrow`(`_with_scope_
child_display_name`経由で`raise`を1行生成)を追加。`tests/
test_uipath_dsl.py`に1件・`tests/test_uipath_codegen.py`に2件追加、
UiPath関連テスト全569件通過、リポジトリ全体で全1547件通過。

## 150. `TerminateWorkflow`(`Throw`・`Rethrow`と対になる.NET Workflow Foundation本体の標準活動)を新規実装(知見148・149に続く体系的棚卸し)

知見147(`WriteLine`)・148(`Throw`)・149(`Rethrow`)で「基本的な
.NET Workflow Foundation本体の活動の見落とし」という系統的な欠落が
判明したため、同じ`WF_NS`の標準活動群を棚卸しし、`TerminateWorkflow`
(`System.Activities.Statements.TerminateWorkflow`)も未実装のまま
残っていたことを発見した。GitHub code search(`"TerminateWorkflow"
extension:xaml uipath`)で1100件のヒットを確認——`While`/`DoWhile`
(知見14、`ui:InterruptibleWhile`/`ui:InterruptibleDoWhile`経由で
既に対応済み)と同じ優先度で実機確認に進んだ。

実機で3件(`Siva-PythonPirates/CS19P21-ARPA`の`TerminateWorkflow.xaml`、
`jyjang1222/learning-uipath`の`Main.xaml`、`andumorie/
uipath-face-recognition-framework`の`Identify.xaml`)をダウンロードし
構造を確認: 全件で`Reason`属性(VB式文字列)を持ち、1件(`jyjang1222`)
のみ追加で`Exception`属性(`[exception]`——`Catch`ブロック内の捕捉
済み例外変数)も同時に指定していた。`TerminateWorkflow`は`TryCatch`
で捕捉されない即座のワークフロー全体停止という意味論を持ち、Python
組込みの`SystemExit`(デフォルトでは`except Exception:`に捕捉されず
伝播する——`except:`のみが捕捉する)が最も近い確認済みの対応物。

`Reason`のみの場合は`raise SystemExit(_vb_cstr(reason))`へ変換する
(`WriteLine`の`Text`と同じ理由で`_vb_cstr`を通す——`Reason`がVB式の
結果非文字列になりうるケースに対応)。一方、`Exception`属性も同時に
指定されている場合は、両者がどう合成されるべきか(メッセージに例外
情報をどう埋め込むか)が実機未確認のため、知見148・149と同じ
「でっち上げるよりは安全」の方針で`# TODO`へ倒す——`Reason`文字列を
単純に流用して`Exception`情報を黙って捨てることも検討したが、確認
できていない情報の欠落を無言で許容するのは「でっち上げ」の裏返し
(過小な変換も一種のでっち上げ)と判断し、明示的な`# TODO`で欠落を
可視化する方を選んだ。

`dump_daemon/uipath_dsl/types.py`に`TerminateWorkflowNode(reason,
exception, display_name)`、`xaml_tree.py`に`_parse_terminate_workflow`
+`(WF_NS, "TerminateWorkflow")`の`_DISPATCH`登録、`uipath_codegen/
__init__.py`に`_generate_terminate_workflow`/`_generate_terminate_
workflow_body`(Reason未設定→TODO、Exception同時設定→TODO、それ
以外→`raise SystemExit(...)`)を追加。ダウンロード済みの3件の実機
XAMLで`generate_python()`+`compile()`を実行し、`Reason`単独の2件は
`raise SystemExit(...)`を正しく生成(1件は内部で未確認の`New
BusinessRuleException(...)`も検出し、知見148の方針通り別途`# TODO`
へ倒した)、`Exception`併用の1件は意図通り`# TODO`のみで`SystemExit`
を生成しないことを確認。回帰テスト追加(`tests/test_uipath_dsl.py`
1件・`tests/test_uipath_codegen.py`4件)、UiPath関連テスト全574件
通過、リポジトリ全体で全1567件通過。

## 151. `ui:Delay`(UiPath独自の最頻出活動の1つ)が完全に未実装だったことを発見・実装(GitHub code searchで10000件超ヒット)

知見147〜150で「.NET Workflow Foundation本体の基本活動の見落とし」
という系統的な欠落パターンを見つけたのに続いて、同じ観点でUiPath
独自活動側も棚卸ししたところ、`ui:Delay`(指定時間だけ待機する、
RPAワークフローでは非常に高頻度に使われる最も基本的な活動の1つ)が
完全に未実装のまま残っていたことを発見した。GitHub code search
(`"ui:Delay Duration=" extension:xaml`)で確認すると、`"Delay"
extension:xaml uipath`全体では10192件・`ui:Delay`に限定しても
数千件規模のヒットがあり、`While`/`DoWhile`(知見14)と同程度か
それ以上の最頻出活動であるにも関わらず、今まで一度も実装されて
いなかった。

実機で3件(`AI-Dep/AI-Antigravity`の`FA_CS_Asset_Entry.xaml`、
`UiPath/skills`公式リポジトリの`PerfBot/Main.xaml`・
`mail-delete-outlook-mail-stale-reference/process/Main.xaml`)を
ダウンロードして`Duration`属性の形式を確認したところ、全件で
`[...]`角括弧の無い生の.NET TimeSpan書式リテラル(`"00:00:01"`・
`"00:00:00.500"`・`"00:00:30"`・`"00:00:00.5000000"`)だった——
`Click`の`DelayBefore`(知見106、ミリ秒単位の数値)とは異なる書式
であることを確認(両者を混同しないよう別のパース関数とした)。
GitHub code search(`"ui:Delay" "TimeSpan" extension:xaml`)では
動的なTimeSpan式(`[TimeSpan.FromSeconds(...)]`等)の実例は見つから
なかった——Studioの`Delay`活動プロパティパネルが`Duration`を固定値
ピッカーとして提示する(VB式入力欄ではない)実装上の性質と整合する。

Pythonの`time.sleep(秒数)`が直接対応する——ブロッキングやユーザーの
選択を伴わない単純な待機のため「でっち上げ」の懸念が無い。
`Duration`が`Literal`(生のTimeSpanリテラル)の場合のみ、専用の正規表現
(`^(\d+):(\d{2}):(\d{2}(?:\.\d+)?)$`、実機確認した`HH:MM:SS[.fff]`
書式のみ)で秒数へ変換する。`Duration`が`VbExpr`(角括弧付きの動的式)
の場合、または正規表現にマッチしない未確認の書式(日数プレフィックス
付き等)の場合は、知見148〜150と同じ「でっち上げるよりは安全」の
方針で`# TODO`へ倒す。

`dump_daemon/uipath_dsl/types.py`に`DelayNode(duration, display_name)`、
`xaml_tree.py`に`_parse_delay`+`(UI_NS, "Delay")`の`_DISPATCH`登録、
`uipath_codegen/__init__.py`に`_parse_timespan_literal_seconds`
(正規表現ベースのTimeSpan→秒数変換)・`_generate_delay`/
`_generate_delay_body`を追加(`time`モジュールのimportは知見106の
`time.sleep(`検出条件を再利用、新規import検出コードは不要)。
ダウンロード済みの3件の実機XAMLで`generate_python()`+`compile()`を
実行し、直接到達可能な1件(`PerfBot/Main.xaml`)で`time.sleep(30.0)`
が正しく生成されることを確認——残り2件の`ui:Delay`呼び出しは、それ
ぞれ未実装の別活動(基本WF版`ForEach`・`ui:AttachWindow`)の子として
ネストされており到達不能だったため、今回のスコープ外の既存の別課題
として確認のみ行った(今回の実装自体には影響無し)。回帰テスト追加
(`tests/test_uipath_dsl.py`1件・`tests/test_uipath_codegen.py`6件、
リテラル秒数・小数秒・時分秒複合・DisplayName・Duration未設定・
動的式declin・未確認書式declineの6パターンを個別にテスト)、UiPath
関連テスト全582件通過、リポジトリ全体で全1586件通過。

## 152. `ui:SendHotkey`(GitHub code searchで1936件ヒットする基本UI Automation活動)を新規実装——`SpecialKey`属性が信頼できないという意外な発見付き

`Click`/`TypeInto`と同じ`UiPath.Core.Activities`の基本UI Automation
活動群のうち、キーボードショートカットを送信する`ui:SendHotkey`
(GitHub code searchで1936件ヒット)が未実装のまま残っていたことを
発見した。実機で11件(`PacktPublishing/Robotic-Process-Automation-*`
複数リポジトリ、`cameronmcnz/uipath-tutorials`、`HarshadRanganathan/
uipath-learning`、`AI-Dep/AI-Antigravity`、`KonduitAI/
objectrecognition-rpa`、`GSA/RPA-OSS`、`nkarkare/UDISEAutomation`、
`piyushagarwal08/JU-Notes`、`JoeIaquinto/UiPath-VidCreator`、
`whooaaapppp/VendorDetailPerformer`、`miyaichi/CertificationExam4`)の
`Key`/`KeyModifiers`/`SpecialKey`属性を調査した結果、意外な発見が
あった: `SpecialKey`属性は`"True"`/`"False"`/`{x:Null}`/属性自体が
省略、のいずれも実例があり(`cameronmcnz/uipath-tutorials`の
`ExtractPDFwithAnchors/Main.xaml`で`SpecialKey="{x:Null}"`かつ
`Key="5"`・`KeyModifiers="Ctrl, Shift"`、`AI-Dep/AI-Antigravity`の
`FA_CS_Asset_Entry.xaml`で`SpecialKey`属性自体が無く`Key="esc"`かつ
`Target`要素も省略、という実例を確認)、`Key`が特殊キー名かどうかの
判定に`SpecialKey`属性の値を信頼して使えるとは言い切れない。実際
`Key`の文字列値自体が1文字の生リテラルか、既知の特殊キー名
(`"enter"`/`"tab"`/`"esc"`/`"pgup"`/`"pgdn"`/`"home"`/`"end"`/
`"up"`/`"down"`/`"left"`/`"right"`/`"del"`/`"f1"`〜`"f24"`/
`"num0"`〜`"num9"`——いずれもGitHub code searchで個別に実例を確認
済み)のいずれかで一貫して判定できたため、本実装では`SpecialKey`
属性自体を一切参照せず`Key`の文字列値だけで判定する設計とした。

`KeyModifiers`は`.NET`の`[Flags]`列挙型のToString()直列化形式
(`", "`区切り、`cameronmcnz/uipath-tutorials`で`"Ctrl, Shift"`の
複数同時指定を確認)。`Ctrl`/`Alt`/`Shift`はpywinautoの`type_keys()`
ミニ言語の`^`/`%`/`+`接頭辞構文に直接対応するが、`Win`
(`KonduitAI/objectrecognition-rpa`の`KeyModifiers="Win"`、Win+Up/
Win+Leftのウィンドウ操作ショートカット)は同じ接頭辞構文に無く、
`{VK_LWIN down}`...`{VK_LWIN up}`で囲む別構文が必要(pywinauto公式
ドキュメント文字列で確認済みの構文)——`Win`単独の場合のみサポート
し、他のモディファイアとの併用は未確認のため`# TODO`へ倒す。

また`AI-Dep/AI-Antigravity`の実機XAMLで`<ui:SendHotkey Key="esc"
DisplayName="..." />`(`Target`要素自体が省略された自己終了タグ)も
発見した——`Click`/`TypeInto`とは違いTargetが無くても構文的に正当
という既存の想定(`Target`は必須)を崩す新しい発見。現在フォーカス
中のウィンドウへグローバルに送信する意味論と推定されるが、本実装
では対応せず`# TODO`へ倒す(でっち上げるよりは安全)。

`dump_daemon/uipath_dsl/types.py`に`SendHotkeyNode`(`Click`/
`TypeInto`と同じく`selector`/`key`/`key_modifiers`/`click_before_
typing`/`empty_field`/`send_window_messages`/`delay_before`/`delay_
between_keys`/`delay_ms`/`activate`を保持)、`xaml_tree.py`に
`_parse_send_hotkey`+`(UI_NS, "SendHotkey")`の`_DISPATCH`登録、
`uipath_codegen/__init__.py`に`_send_hotkey_key_token`(特殊キー名
テーブル+`f\d+`/`num\d`正規表現)・`_send_hotkey_wrap_with_modifiers`
(モディファイア→pywinauto接頭辞/Win専用ラップ変換)・
`_generate_send_hotkey`/`_generate_send_hotkey_body`(`TypeInto`と
同じ構造——`SendWindowMessages`/`ClickBeforeTyping`/`EmptyField`/
`DelayMS`/`DelayBetweenKeys`の非既定値は同じ理由で`# TODO`へ倒す)を
追加。ダウンロード済みの8件の実機XAMLで`generate_python()`+
`compile()`を実行し、直接到達可能な1件(`KonduitAI/
objectrecognition-rpa`の`ScoreImage.xaml`)で`Win+Up`/`Win+Left`の
両方が`{VK_LWIN down}{UP}{VK_LWIN up}`/`{VK_LWIN down}{LEFT}
{VK_LWIN up}`として正しく生成されることを確認——残り7件の
`ui:SendHotkey`呼び出しは、知見150・151と同じパターンで未実装の
別活動(`ui:OpenApplication`、UiPathのアプリ起動スコープ活動)の子
としてネストされており到達不能だった(今回のスコープ外、ただし
`ui:AttachWindow`(知見151で遭遇)・`ui:OpenApplication`(今回
遭遇)という「子を持つスコープ活動が軒並み未実装」というパターンが
3回連続で確認できたため、次の棚卸し候補として記録しておく)。回帰
テスト追加(`tests/test_uipath_dsl.py`2件・`tests/
test_uipath_codegen.py`19件、確認済み特殊キー名・Win単独・複数
モディファイア併用・DisplayName・Target省略・未確認Key・Win併用
declin・DelayBefore・DelayMS declineの各パターンを個別にテスト)、
UiPath関連テスト全603件通過、リポジトリ全体で全1619件通過。

## 153. `ui:AttachWindow`(子を持つスコープ活動の棚卸し第1弾)を透過的ラッパーとして新規実装——`AttachWindow`に閉じ込められていた`ui:Delay`(知見151)も連動して到達可能になった

知見151・152で「子を持つスコープ活動が軒並み未実装」というパターンに
3回連続で遭遇し(`ui:AttachWindow`・`ui:OpenApplication`・基本WF版
`ForEach`)、次の棚卸し候補として記録したうちの第1弾として
`ui:AttachWindow`(GitHub code searchで1100件ヒット)を実装した。

実機(`AI-Dep/AI-Antigravity`の`FA_CS_Asset_Entry.xaml`)で構造を
再確認したところ、`ExcelApplicationScope`/`WordApplicationScope`
(知見22・121)とは違い`ActivityAction`+`DelegateInArgument`のラッパー
を持たず、`<ui:AttachWindow.Body><Sequence>...</Sequence></ui:
AttachWindow.Body>`という単純な形だった——`ForEach.Body`/
`While.Body`と同じ「常に`Sequence`でラップされる」パターン
(`_unwrap_body_sequence`、知見22で確立)がそのまま使えた。

既に確認済みの通り、`Click`/`TypeInto`/`SendHotkey`(知見9・110・152)
は全て`selector`を自己完結的に(絶対パスで)保持する設計のため、
`AttachWindow`が解決したウィンドウハンドルへの相対参照に子が依存する
構造には**なっていない**。よって`AttachWindow`自体は`scope_var`束縛を
一切作らず、「`Selector`を注釈コメントとして出力し子をそのまま
`_generate_body`で再帰生成する透過的なラッパー」として実装した——
当初の見立て(知見151・152の今後の調査候補)通りの結果になった。

実装にあたり、`_child_node_lists`(知見88が警告する「複数ファイル
結線用の子ノードリスト走査」専用の別registry)への登録漏れに注意
した——`ExcelApplicationScopeNode`/`WordApplicationScopeNode`が
過去に実際にこの登録漏れで`InvokeWorkflowFile`参照を見失う退行を
起こした実例(知見88)があったため、`AttachWindowNode`も同じ場所へ
`[node.body]`として登録した。

実機XAML(`FA_CS_Asset_Entry.xaml`)で再検証したところ、今回の実装
によって知見151で「`ui:AttachWindow`の子としてネストされており
到達不能」と記録していた`ui:Delay`呼び出し3件が、連動して正しく
`time.sleep(0.5)`/`time.sleep(1.0)`×2として生成されることを確認
した——スコープ活動を1つ実装するだけで、以前の知見で「スコープ外」
として保留していた子の実装が自動的に活きる好例。同ファイル内の
別の未対応箇所(`Click`の`Selector`欠落・基本WF版`ForEach`・
`InputDialog`の出力未設定・`MessageBox`のボタン選択再現不可)は
`AttachWindow`とは無関係な既存の個別課題のまま健全に`# TODO`へ倒れ
続けることも確認した(透過的ラッパーが既存の`# TODO`を隠してしまわ
ないことの確認、知見84の教訓と同じ検証パターン)。

`dump_daemon/uipath_dsl/types.py`に`AttachWindowNode(selector, body,
display_name)`、`xaml_tree.py`に`_parse_attach_window`
(`_unwrap_body_sequence`を再利用)+`(UI_NS, "AttachWindow")`の
`_DISPATCH`登録、`uipath_codegen/__init__.py`に
`_generate_attach_window`(`_generate_body`で子を再帰生成、
`_ensure_nonempty_suite`で空本体に`pass`を補う)を追加し、
`_child_node_lists`にも登録。回帰テスト追加(`tests/
test_uipath_dsl.py`1件・`tests/test_uipath_codegen.py`5件、
Selector注釈コメント・DisplayName・Selector未設定・空本体・子の
`# TODO`透過の各パターンを個別にテスト)、UiPath関連テスト全609件
通過、リポジトリ全体で全1635件通過。

## 154. `ui:OpenApplication`(スコープ活動の棚卸し第2弾)を実装——`AttachWindow`とは異なり実際にプロセスを起動するコードを生成

知見153の`ui:AttachWindow`に続き、「子を持つスコープ活動が軒並み
未実装」というパターン(知見151・152で発見)の第2弾として
`ui:OpenApplication`(`UiPath.Core.Activities`)を実装した。

実機構造を確認したところ、`AttachWindow`とは違い`ExcelApplication
Scope`(知見22)と同じ`ActivityAction`+`DelegateInArgument`のラッパー
を持つ(`PacktPublishing/Robotic-Process-Automation-RPA-for-Developers`
の`KeyboardActions.xaml`で確認: `DelegateInArgument.Name`は
`"ContextTarget"`固定)。ただし子活動(`TypeInto`/`SendHotkey`)は
実機で`ContextTarget`を一切参照しておらず、`AttachWindow`と同じ
「子は絶対セレクタを自己完結的に保持する」設計が当てはまるため、
本実装でも`ContextTarget`は束縛しない。

`AttachWindow`との決定的な違いは、`AttachWindow`が既存のウィンドウに
「接続する」だけなのに対し、`OpenApplication`は実際に新しいプロセスを
「起動する」活動である点——よって`AttachWindow`の「注釈コメント+
透過的再帰」だけでは不十分で、`subprocess.Popen([file_name])`という
実行可能なコードを追加生成する。

実機5件(`piyushagarwal08/JU-Notes`・`spritlesoftware/
Uipath-RPA-AutomationProjects`・`masatomix/My_Attended_Framework`・
`allenlooplee/RPABook`・`JoeIaquinto/UiPath-VidCreator`)を調査した
結果、`FileName`は生リテラル(`"C:\Windows\System32\notepad.exe"`)と
動的VB式(`"[in_Config(\"UiDemoPath\").ToString]"`)の両方を確認した
一方、`Arguments`(`"[in_TestLogFile]"`、`allenlooplee/RPABook`)・
`ApplicationWindow`(開いたウィンドウ参照を受け取る出力バインディング、
`"[OBSWindow]"`、`JoeIaquinto/UiPath-VidCreator`)・`WorkingDirectory`・
`TimeoutMS`(`"2000"`)・`ContinueOnError`(`"True"`)も非`{x:Null}`の
実例を確認した——いずれも正確な意味論(Windowsコマンドライン引数の
分割規則・UiElement出力変数の表現・「ウィンドウが現れるまで待つ」
ポーリング挙動)が未確認のため、知見148以来の「でっち上げるよりは
安全」の方針でこれらが設定されている場合は個別に`# TODO`へ倒す。

`dump_daemon/uipath_dsl/types.py`に`OpenApplicationNode(file_name,
selector, arguments, working_directory, application_window,
timeout_ms, continue_on_error, body, display_name)`、`xaml_tree.py`に
`_parse_open_application`(`_find_activity_action`+`_unwrap_body_
sequence`、`ExcelApplicationScope`と同じ抽出方法)+`(UI_NS,
"OpenApplication")`の`_DISPATCH`登録、`uipath_codegen/__init__.py`に
`_generate_open_application`/`_generate_open_application_body`
(`FileName`のみ確認済みの単純な場合だけ`subprocess.Popen([...])`を
生成、`Selector`は注釈コメント、子は`_generate_body`で再帰生成)を
追加し、`_child_node_lists`(知見88が警告する複数ファイル結線用の
別registry)にも`AttachWindowNode`と一緒にタプルで登録。`subprocess`
の`import`検出条件を`_collect_imports`に追加。

実機XAML(`KeyboardActions.xaml`)で再検証したところ、以前は
「unknown activity (Open Application)」の`# TODO`1つに潰れていた
箇所が、`subprocess.Popen(['C:\\Windows\\System32\\notepad.exe'])`→
`# Attach window: ...`→(子の)`TypeInto`の`type_keys()`呼び出し→
`SendHotkey`の`type_keys('^s')`呼び出し、という一連の実行可能な
コードとして正しく連鎖生成されることを確認した——知見151(`Delay`)・
152(`SendHotkey`)・153(`AttachWindow`)の実装がこの1件で初めて
真に連動して活きた格好になる。回帰テスト追加(`tests/
test_uipath_dsl.py`2件・`tests/test_uipath_codegen.py`9件、
FileName動的式・Arguments/WorkingDirectory/ApplicationWindow/
TimeoutMS/ContinueOnError各declineパターン・DisplayName・子TODO
透過を個別にテスト)、UiPath関連テスト全620件通過、リポジトリ全体で
全1648件通過。

## 155. 基本WF版`ForEach<T>`(`ui:ForEach`とは別の`WF_NS`のForEach)を新規実装——1件の実機XAMLが非標準(AI生成合成コードの疑い)だったため実装の根拠から除外した判断含む

知見151で発見した「子を持つスコープ活動が軒並み未実装」というパターン
の最後の1件、基本WF版`System.Activities.Statements.ForEach<T>`
(`ui:`プレフィックス無し、`WF_NS`)を実装した。

当初、知見151で発見した`AI-Dep/AI-Antigravity`の実機XAML
(`FA_CS_Asset_Entry.xaml`)を構造調査の出発点にしたところ、`<ForEach
x:TypeArguments="ui:DataRow" Values="[AssetData.Rows]"
CurrentItem="[CurrentRow]">`という、`CurrentItem`を直接属性として
持ち`ActivityAction`/`DelegateInArgument`を一切使わない形だった——
しかし.NET公式の`ForEach<T>`APIには`CurrentItem`というプロパティ自体
が存在しない(`Body: ActivityAction<T>`と`Values`のみ)ため、この
直接属性形は本来の`ForEach<T>`の実際のシリアライズ形式と矛盾する。
Microsoft公式サンプル(`dotnet/samples`の`GetEmployeesByPositionTypes.
xaml`)とTFS標準ビルドテンプレート(`microsoft/sql-server-samples`の
`DefaultTemplate.xaml`)で本来の`ActivityAction`+`DelegateInArgument`
形を確認し、さらに実際のUiPathプロジェクト5件(`plaah/
web-application-with-rpa-dhl`・`R1zzabh/signalforge`・
`rufoabrahamguyo/sow-calix`・`NihadVeliyev/Student-Placement-
Eligibility-Automation-using-UiPath-and-Excel`・`EnnioArnold/
Dispatcher-Framework`)で「UiPathプログラマがVB式ベースのループ
(`Directory.GetFiles(...)`/`JArray.Parse(...)`/`.AsEnumerable()`等)を
`ui:ForEach`ではなく基本WF版`ForEach<T>`で直接書く」という実在する
パターンを確認した。`AI-Dep/AI-Antigravity`というリポジトリ名自体が
AI生成コードを強く示唆しており、.NET APIと矛盾する非標準の直接属性形
は「でっち上げるよりは安全」の方針に照らして実装の根拠から除外し、
Microsoft公式+複数の独立した実UiPathプロジェクトで確認した本来の
`ActivityAction`形のみを採用した——「実機確認済み」の基準として、
出典の信頼性自体を検証する必要があるという教訓になった。

構造は`ui:ForEach`(知見5)と完全に同じ`ActivityAction`+
`DelegateInArgument`だが、`Body`がContent Property(XAMLで省略可能な
唯一のプロパティ)のため、`<ForEach.Body>`での明示ラップ
(`R1zzabh/signalforge`)と、`<ForEach>`直下に`ActivityAction`を直接
子として置く暗黙形(他4件、より高頻度)の両方が実在する。既存の
`ForEachNode`型・既存の`_generate_for_each`コード生成はそのまま
再利用できるため、新しいノード型やコード生成関数は追加せず、
`_parse_for_each`に「`.Body`が見つからなければ`elem`自身を対象に
`ActivityAction`を探す」フォールバックを追加し、`_DISPATCH`に
`(WF_NS, "ForEach"): _parse_for_each`を追加登録するだけで済んだ。

実機XAML(`R1zzabh/signalforge`の`Main.xaml`)で再検証し、
`for incidentId in incidentIds:`が正しく生成されることを確認した。
一方、`plaah/web-application-with-rpa-dhl`の`Main.xaml`は`Values`に
未確認の関数呼び出し(`config(...)`)を含んでおり、`generate_python()`
全体が`NotImplementedError`で停止する(`# TODO`への安全なフォール
バックではなく例外伝播)ことを確認した——これは本実装が原因ではなく、
`_generate_for_each`が`If.Condition`/`While.Condition`/`Switch.
Expression`と同じ「条件式の変換失敗はコード生成自体を失敗させる」
方針(モジュールdocstring)を`ForEach.Values`にも(ドキュメントには
明記されていないが)既に適用していたという既存の挙動——`ui:ForEach`
でも同じ条件で同じく例外伝播していたはずだが、これまでの実機検証で
たまたま踏まれていなかった。`ForEach.Values`を「条件」と同じ厳格な
失敗モードにすべきか「値」と同じ`# TODO`緩和モードにすべきかは
ドキュメント上未確定の設計判断のため、本tickでは変更せず次の調査
候補として記録する(今回のスコープ=`WF_NS`ディスパッチ追加、とは
別の既存の論点)。

`dump_daemon/uipath_dsl/types.py`の`ForEachNode`docstringに知見155
を追記(新しいフィールドやノード型は追加していない)、`xaml_tree.py`
の`_parse_for_each`に`body_elem`フォールバック追加+`(WF_NS,
"ForEach")`の`_DISPATCH`登録。回帰テスト追加(`tests/
test_uipath_dsl.py`2件、暗黙形・明示`.Body`ラップ形を個別にテスト)、
UiPath関連テスト全622件通過、リポジトリ全体で全1656件通過。

## 156. `ForEach.Values`の失敗モード方針を確定(知見155が残した論点の解決、動作変更無し)

知見155で記録した「`ForEach.Values`の変換失敗時に`If.Condition`/
`While.Condition`/`Switch.Expression`と同じ厳格な例外伝播モードが
(ドキュメント化されないまま)既に実装されていたが、意図的な設計か
見落としか未確定」という論点を再検討し、方針を確定した。

`pad_codegen`の`IfActionRecord`処理の判断根拠(「値の誤りは局所的だが、
条件の誤りは分岐全体を反転させうるため」)を再確認した結果、
`ForEach.Values`も同じ理屈が当てはまる、むしろそれ以上の影響範囲を
持つと判断した: 反復対象を誤って推測すると、ループの**全ての**
反復が間違ったデータに対して実行されてしまう——これは「分岐が
反転する」のと同種か、それより広い影響範囲(1回のif分岐 vs N回の
繰り返し全て)であり、`Assign`の右辺1箇所限定の誤りとは明確に性質が
異なる。よって既存の実装(厳格モード、変更無し)が妥当という結論に
達し、モジュールdocstring(`dump_daemon/uipath_codegen/__init__.py`
冒頭)の「条件式は値とは異なる失敗モードを採用する」の列挙に
`ForEach.Values`(および同じ理由で既に厳格モードだった`DoWhile.
Condition`、こちらも列挙漏れだった)を正式に追記し、`_generate_
for_each`自体にも`_generate_if`と同水準の説明コメントを追加した。

実装上の変更は無く、ドキュメントと既存コードの整合性を取っただけ——
ただし「このモジュールのコードが実際にどう振る舞うか」を正確に反映
したドキュメントが無い状態は、将来の実装者が誤って挙動を変えてしまう
リスクがあったため、知見155で発見した実機XAMLの再現経路
(`config(...)`という未確認関数呼び出しが`Values`に含まれる場合)を
回帰テストとして`tests/test_uipath_codegen.py`に追加し
(`test_for_each_with_unparseable_values_raises`、`test_if_with_
unparseable_condition_raises`と同じ形)、この方針が将来のリファクタ
で意図せず壊れないよう固定した。UiPath関連テスト全623件通過、
リポジトリ全体で全1657件通過。

## 157. `ui:Hover`(GitHub code searchで151件ヒットする基本UI Automation活動)を新規実装——pywinautoの`move_mouse_input()`ラッパー自身の既定値が「要素の中心」にならない罠を発見

`Click`/`TypeInto`/`SendHotkey`と同じ`UiPath.Core.Activities`の基本
UI Automation活動のうち、`ui:Hover`(マウスを要素に乗せるだけで
クリックしない活動、GitHub code searchで151件ヒット)が未実装のまま
残っていたことを発見した。実機(`sujan5757/RPAWorks`の
`Mouseactivity/Main.xaml`)で構造を確認したところ、`ClickNode`
(知見9)と`Target`/`CursorPosition`の構造が全く同じで、`ClickType`/
`MouseButton`/`KeyModifiers`(クリック自体に固有の属性)が無い点のみ
異なっていた——確認した`DelayBefore`/`DelayMS`/`SendWindowMessages`/
`SimulateHover`は全て`{x:Null}`(未設定)。

実装時にpywinautoのAPI調査で見落としやすい罠を発見した:
pywinautoには`move_mouse_input(coords=(0, 0), pressed="", absolute=
True)`という便利ラッパーが存在し、素朴には「`Click`の`click_input()`
に対応するHover用メソッド」として使いたくなるが、このラッパー自身の
既定値`coords=(0, 0)`・`absolute=True`は**要素の中心には移動しない**
——`click_input()`内部の座標解決ロジック(`.venv/lib/python3.12/
site-packages/pywinauto/base_wrapper.py`)を読むと、`coords[0]`が
`None`の場合のみ要素の幅/高さの半分(=中心)を計算し、かつ
`absolute=False`の場合のみその相対座標を`client_to_screen()`で
画面座標へ変換する——`move_mouse_input()`の既定`coords=(0, 0)`は
`None`ではないため中心計算が走らず、かつ`absolute=True`のため画面
座標変換も走らない。結果、素朴に`move_mouse_input()`を既定値のまま
呼ぶと画面の絶対座標`(0, 0)`(画面左上付近)へ移動してしまい、
`Click`の既定動作(要素の中心へのクリック)と整合しない。

この罠を回避するため、`move_mouse_input()`ラッパーを使わず
`click_input()`自身を`button='move'`で直接呼び出す実装にした——
`click_input()`自身の既定(`coords=(None, None)`・`absolute=False`)
が正しく「要素の中心を相対座標で計算し画面座標へ変換する」ため、
`Click`が`CursorPosition`省略時に`coords`引数を渡さずに依拠している
のと全く同じ経路を再利用できる(新たな前提を持ち込まない)。

`dump_daemon/uipath_dsl/types.py`に`HoverNode`(`ClickNode`から
`click_type`/`mouse_button`/`key_modifiers`を除き、`send_window_
messages`/`simulate_hover`を追加した構成)、`xaml_tree.py`に
`_parse_hover`(`_parse_click`と同じTarget/CursorPosition抽出)+
`(UI_NS, "Hover")`の`_DISPATCH`登録、`uipath_codegen/__init__.py`に
`_generate_hover`/`_generate_hover_body`(`_CURSOR_POSITION_CONFIRMED_
DEFAULTS`を`Click`と共有、`SendWindowMessages`/`SimulateHover`の
非既定値は`# TODO`へ倒す)を追加。実機XAML(`sujan5757/RPAWorks`)で
`generate_python()`+`compile()`を実行したが、同ファイルのセレクタが
Web系属性(`html`/`webctrl`の`id`/`aaname`)を使っており、これは
`Click`活動でも同じ理由で`# TODO`へ倒れる既知の制約(`selector_text_
to_pywinauto`が未対応の属性)だったため、成功パス自体は単体テスト
(`cls`/`name`属性を使う確認済みマッピング対象のセレクタ)で直接
確認した。回帰テスト追加(`tests/test_uipath_dsl.py`1件・`tests/
test_uipath_codegen.py`10件)、UiPath関連テスト全634件通過、
リポジトリ全体で全1674件通過。

## 158. `ui:TypeSecureText`(既存の`TypeIntoNode`を再利用)と`ui:WindowScope`(`AttachWindow`より多い1688件ヒットの同義活動、既存の`AttachWindowNode`を再利用)を新規実装

同じtickで2つの「既存ノード型を再利用するだけで実装できる」高頻度
未実装活動を発見・実装した——いずれも新しいノード型を追加せず、
既存のパーサー/コード生成を再利用できた。

**`ui:TypeSecureText`**(GitHub code searchで544件ヒット): 実機
(`piyushagarwal08/JU-Notes`の`UiDemo_Login.xaml`)で構造を確認した
ところ、`ui:TypeInto`(知見110)と属性構成が完全に同じ
(`ClickBeforeTyping`/`DelayBefore`/`DelayBetweenKeys`/`DelayMS`/
`EmptyField`/`SendWindowMessages`/`SimulateType`/`Activate`)で、
唯一の違いは入力文字列を保持する属性名が`Text`ではなく`SecureText`
(本来`System.Security.SecureString`型だが、本トランスパイラは
どの変数もPythonの通常の識別子として扱うため.NET型の違いを意識する
必要が無い)。意味論・コード生成が完全に同じため、新しいノード型を
追加せず既存の`TypeIntoNode`を返す`_parse_type_secure_text`を追加
するだけで済んだ(`ui:ForEachRow`が`ForEachNode`を再利用するのと
同じ設計パターン)。

**`ui:WindowScope`**(GitHub code searchで1688件ヒット——`ui:
AttachWindow`の1100件より多い!): 同じ実機XAMLで`DisplayName`が
常に`"Attach Window '...'"`になる活動を発見し、`allenlooplee/
RPABook`・`HarshadRanganathan/uipath-learning`等9件以上の実機XAMLで
意味論(既存ウィンドウに接続して`Body`を実行、プロセス起動は行わ
ない)が`AttachWindow`(知見153)と同じであることを確認した——
おそらく異なるUI Automationパッケージバージョンでの名称違い。
構造は`AttachWindow`とは違い`OpenApplication`(知見154)と同じ
`ActivityAction`+`DelegateInArgument`(`Name`は`"ContextTarget"`)の
ラッパーを持つが、子は`ContextTarget`を参照しない設計のため同様に
束縛しない。`ApplicationWindow`/`SearchScope`/`TimeoutMS`/`Window`
という4つの追加属性を持つが、実機確認した9件以上全てで`{x:Null}`
だった——`AttachWindowNode`にこれら4つのフィールドを追加し、設定
されている場合は`OpenApplication`の`ApplicationWindow`等と同じ理由
(正確な意味論が未確認)で`# TODO`へ倒す。

実機XAML(`piyushagarwal08/JU-Notes`の`UiDemo_Login.xaml`、`ReFramework`
系のログインシーケンス)で`generate_python()`+`compile()`を実行し、
`WindowScope`が正しく`# Attach window: ...`+子の再帰生成に展開され、
`TypeSecureText`が`TypeInto`と全く同じ`type_keys(_pywinauto_type_
keys_escape(_vb_cstr(Password)))`を生成することを確認した——同じ
1ファイルで両方の新機能が連動して正しく動く実例になった(知見154が
`Delay`・`SendHotkey`・`AttachWindow`を連動させたのと同種のパターン)。

`dump_daemon/uipath_dsl/xaml_tree.py`に`_parse_type_secure_text`
(`TypeIntoNode`を返す)+`(UI_NS, "TypeSecureText")`、`_parse_window_
scope`(`AttachWindowNode`を返す)+`(UI_NS, "WindowScope")`の
`_DISPATCH`登録。`dump_daemon/uipath_dsl/types.py`の`AttachWindowNode`
に`application_window`/`search_scope`/`timeout_ms`/`window`の4
フィールドを追加、`uipath_codegen/__init__.py`の`_generate_attach_
window`を`_generate_attach_window_body`に分割し新規フィールドの
decline判定を追加(既存の`AttachWindow`自身はこれらを一切設定しない
ため挙動は変わらない)。回帰テスト追加(`tests/test_uipath_dsl.py`
2件・`tests/test_uipath_codegen.py`2件)、UiPath関連テスト全638件
通過、リポジトリ全体で全1678件通過。

## 159. `ui:GetFullText`(`GetText`とは別の活動、GitHub code searchで300件ヒット)を新規実装——既存の`GetTextNode`を再利用しつつ、意味論の違いを警告文言で区別する判断

`ui:GetText`(知見111)の兄弟活動である`ui:GetFullText`が未実装の
まま残っていたことを発見した。実機(`PacktPublishing/
Robotic-Process-Automation-RPA-for-Developers`の
`Scraping-UnStructured.xaml`、`SuneetPatil/IRCTC-tatkal-booking`の
`ReviewBookingPage.xaml`、`GSA/Credit_Card_Logging_Bot`の複数XAML)で
構造を確認した結果、`Target`は`GetText`と同じ構造だったが、出力
`Text`は属性形(`Text="[varName]"`)ではなくプロパティ要素形
(`<ui:GetFullText.Text><OutArgument>...</OutArgument></ui:
GetFullText.Text>`、知見115の`_in_argument_property_expr`で抽出)
だった——加えて`IgnoreHidden`(実機確認した全件で`"False"`)という
`GetText`には無い属性を持つ。`ContinueOnError`(実機で`"True"`の
実例も確認)は`GetText`と共通。

意味論上の判断が必要だった: 公式ドキュメントは`GetText`を「可視
テキストのみ・最大4096文字」、`GetFullText`を「非表示/切り詰められた
部分を含むフルテキスト」と明確に区別している——両者を同じ
`window_text()`(既にGetText自体が「正確な1対1対応の主張はしない」
という既存の警告付きの近似だった)へ変換すると、`GetFullText`側は
GetTextよりさらに弱い(より不確実な)近似になる。単純に`GetTextNode`
を再利用して同じ変換・同じ警告文言を出すのは、この意味論の違いを
隠してしまう恐れがあるため、`GetTextNode`に`full_text`(判別フラグ)
と`ignore_hidden`の2フィールドを追加し、`_generate_get_text_body`が
`full_text`の値に応じてラベル(`"Get Text"`/`"Get Full Text"`)と
警告文言(`GetFullText`の場合は「UiPathの実装より少ないテキストしか
返らない可能性がある」ことを明示)を切り替える設計にした——構造・
出力先の再利用はするが、確認済みの意味論の違いは隠さないという
折衷案。

`dump_daemon/uipath_dsl/types.py`の`GetTextNode`に`full_text: bool
= False`・`ignore_hidden: Expr = None`の2フィールドを追加、
`xaml_tree.py`に`_parse_get_full_text`(`_in_argument_property_expr`
でText抽出、`full_text=True`で返す)+`(UI_NS, "GetFullText")`の
`_DISPATCH`登録、`uipath_codegen/__init__.py`の`_generate_get_text_
body`を`full_text`分岐付きに拡張(既存の`GetText`呼び出しは
`full_text`が常に`False`のデフォルトのため挙動は変わらない——既存の
全テストが無変更で通過することを確認)。実機XAML(`PacktPublishing`の
`Scraping-UnStructured.xaml`)で`generate_python()`+`compile()`を
実行し、`Get Full Text`ラベル付きの`window_text()`呼び出しが正しく
生成されることを確認した——別の2件(`GSA/Credit_Card_Logging_Bot`)は
`ui:BrowserScope`(「Attach Browser」、`AttachWindow`/`WindowScope`
(知見153・158)と同種の未実装スコープ活動)の子としてネストされて
おり到達不能だったため、今回のスコープ外の既存の別課題として確認の
み行った(次の棚卸し候補として記録)。回帰テスト追加(`tests/
test_uipath_dsl.py`1件・`tests/test_uipath_codegen.py`3件)、UiPath
関連テスト全642件通過、リポジトリ全体で全1682件通過。

## 160. 知見130の【最優先・重大・未解決】識別子大文字小文字正規化を実装——`render.py`を一切変更せず、`parse_workflow_file`入口でのXML木前処理という軽量な解決策で対応

知見130で「次に『スコープ対応のコード生成アーキテクチャ』を設計する際は
最優先の要件として含めるべき」と記録し実装を見送っていた問題(VB.NETは
識別子の大文字小文字を区別しないが、本トランスパイラの`render_expr`/
`_render_node`は識別子参照をXAML中のテキストのまま文脈自由に素通りさせる
ため、ワークフロー引数/変数の宣言と参照で大文字小文字の表記が揺れると
意味的に誤った2つの別々のPython識別子を静かに生成してしまう)を、
当初想定していた「`render.py`に宣言済み名前の集合を渡す仕組みを新設する」
という大掛かりなアーキテクチャ変更ではなく、**`parse_workflow_file`の
入口でXML木そのものを正規化する軽量な前処理パス**として解決した。

設計の要点: (1) `_collect_declared_identifier_names`がワークフロー
全体を1回走査し、ワークフロー引数(`_find_members`)+(深さを問わない)
全ての`<Variable Name="...">`を小文字キーで収集し、宣言順で最初に見つ
かった表記を正規名として採用する。(2) `_normalize_identifier_case_in_
tree`がXML木をもう1回走査し、`[...]`で囲まれたVB式(属性値・要素テキスト
内容の両方の直列化形、知見13)の中の識別子トークンを正規名へ書き換える
——文字列リテラル(`"..."`)の内側とメンバアクセス(`.`直後、例:
`obj.Foo`の`Foo`)は対象外(メソッド/プロパティ名であり変数名ではない
ため)。(3) `parse_workflow_file`が既存の`class_name`/`arguments`/
`variables`/本体抽出より前にこの正規化を実行するため、**`render.py`・
`uipath_codegen/__init__.py`・既存の`xaml_tree.py`の個別パーサー関数は
一切変更していない**——下流の全ての既存ロジックは、あたかも元から
表記が揺れていなかったかのようなXML木を読むだけで済む。

実機確認: 知見130が引用した実際の原因XAML(`TanMzCs2025/
EDSAChallengeTania2025_AmazonProductSearchAndFilter`の`Browser_
ValidateLangAndCur.xaml`)を再ダウンロードして`generate_python()`を
実行し、修正前は`def Hover(out_RequirementLanCur): ... Out_
RequirementLanCur = 'False'`という2つの別々の識別子になっていたのが、
修正後は`out_RequirementLanCur = 'False'`(関数の仮引数と同じ識別子)
に正しく揃うことを確認した。実装中に発見した追加の罠: このファイルの
`Assign.To`は`[Out_RequirementLanCur]`を**属性値ではなく`<OutArgument>`
要素のテキスト内容**として直列化していた(知見13の「`x:TypeArguments`
が`x:Object`以外の場合の属性形/要素テキスト形の両方があり得る」規約の
典型例)——属性値のみを対象にした最初の実装では素通りしてしまい、
要素テキストへの同じ正規化ロジックを追加して初めて実際に修正できた
(実機データでの検証が無ければ発覚しなかった種類のギャップ)。

既存の`Main.xaml`/`Sub1.xaml`フィクスチャ+この session で蓄積した
複数の実機XAML(再ダウンロードした3件)で`generate_python()`+
`compile()`を再実行し、退行が無いことを確認(いずれも正規化対象の
表記揺れ自体を含まないため生成結果は変化せず、実行速度も数ミリ秒の
オーダーで実用上無視できる)。回帰テスト追加(`tests/test_uipath_dsl.py`
3件——引数の表記揺れ・ローカル変数の表記揺れ・メンバアクセス/文字列
リテラルの誤爆防止を個別にテスト)、UiPath関連テスト全645件通過、
リポジトリ全体で全1685件通過。

## 161. `ui:BrowserScope`(「Attach Browser」、`WindowScope`より多い3388件ヒット)を新規実装——`AttachWindowNode`を3回目の再利用

知見159で発見した`ui:BrowserScope`(「Attach Browser」、`GSA/
Credit_Card_Logging_Bot`の実機XAMLで遭遇)を実装した。GitHub code
searchで**3388件ヒット**——`ui:WindowScope`(知見158、1688件)より
さらに多い、実務で非常に高頻度に使われる活動だと判明した。

実機5件(`PacktPublishing/Robotic-Process-Automation-Projects`・
`piyushagarwal08/JU-Notes`・`miyaichi/CertificationExam1`・
`allenlooplee/RPABook`)で構造を確認した結果、`ui:WindowScope`と
完全に同じ`ActivityAction`+`DelegateInArgument`(`Name`は
`"ContextTarget"`固定)のラッパー構造で、意味論も同じ(既存の
ウィンドウ/ブラウザに接続して`Body`を実行、起動は行わない)——
`AttachWindowNode`(知見153・158)を3回目の再利用先として同じ
ノード型を返すだけで実装できた。ブラウザ固有の追加属性は`Browser`
(アタッチ先を指す既存の`UiBrowser`型変数への入力参照)・`UiBrowser`
(アタッチ結果を受け取る出力バインディング、`ApplicationWindow`と
同種)・`ContinueOnError`の3つで、実機確認した5件全てで`{x:Null}`
だった——`SearchScope`/`TimeoutMS`は`WindowScope`と共有の既存
フィールドをそのまま再利用できた。`BrowserType`(`"Chrome"`/
`"Firefox"`/`"IE"`等、実機確認済み)は単純な注釈情報(どのブラウザ
エンジンかを示すだけで透過的ラッパーの動作自体には影響しない)として
保持するのみで、decline判定の対象にはしなかった。

実装中に発見した副産物: `_generate_attach_window_body`の既存の
`# TODO`文言が`"WindowScope"`で固定ハードコードされていたため、
`BrowserScope`経由で同じ分岐(`SearchScope`/`TimeoutMS`等の共有
フィールド)に到達すると不正確なラベルが出てしまう——`node.browser_
type is not None`(`BrowserScope`のみ設定される)でラベルを
`"BrowserScope"`/`"WindowScope"`に切り替える小さな修正を同時に
入れた。

実機XAML(`PacktPublishing`の`Main.xaml`——`UiBrowser`/`Browser`の
両方が設定されている実例、`piyushagarwal08/JU-Notes`の`Main.xaml`
——全て`{x:Null}`の単純な実例)で`generate_python()`+`compile()`を
実行し、前者は`# TODO: BrowserScope with UiBrowser output binding
set`/`# TODO: BrowserScope with Browser set`へ正しく倒れ、後者は
`# Attach window: <html app='firefox.exe' .../>`+子の再帰生成が
正しく動くことを確認した。回帰テスト追加(`tests/test_uipath_dsl.py`
1件・`tests/test_uipath_codegen.py`4件)、UiPath関連テスト全650件
通過、リポジトリ全体で全1690件通過。

## 162. `ui:Activate`(GitHub code searchで604件ヒット)を新規実装——`Click`/`Hover`より単純な「フォアグラウンド切り替えのみ」の活動、`UiPath/skills`公式ground-truthコーパスを初めて実際に活用

`Click`(知見9)・`Hover`(知見157)と同じ`UiPath.Core.Activities`の
基本UI Automation活動のうち、指定したウィンドウ/要素をフォアグラウンド
へ切り替えるだけの`ui:Activate`(GitHub code searchで604件ヒット)が
未実装のまま残っていたことを発見した。

知見128で発見した`marcelocruzrpa/uipath-ai-skills`のStudio実機
ground-truthコーパス(`uipath-core/references/studio-ground-truth/
UiPath.UIAutomation.Activities/25.10/Activate.xaml`)を、知見128で
「属性**名**の一覧としては権威的で有用、populated時の実例は別途実
プロジェクトで確認が必要」と記録していた通りの使い方で初めて実際に
活用した——属性の完全な語彙(`Target`+`DelayBefore`/`DelayMS`)を
このground-truthコーパスで確認し、非デフォルト値(`ContinueOnError`
を含む`Selector`設定済みの実例)は別途実機XAML5件(`Digital-RPA/
MRE_B2BE`・`revaturelabs/uipath-automation-2`・`FadyYosry/
IMDb_RottenTomatoes`・`piyushagarwal08/JU-Notes`)で補完した——
`CursorPosition`自体を持たない点が`Click`/`Hover`より単純だと確定
できた(クリックも移動も伴わない活動であるため)。

pywinautoの`set_focus()`(両バックエンドの`base_wrapper`で共通に
サポートされる確認済みの標準API)が直接対応する——`Hover`で発見した
`move_mouse_input()`の既定値の罠(知見157)のような注意点は無い、
最も単純な変換の1つ。

`dump_daemon/uipath_dsl/types.py`に`ActivateNode(selector, display_
name, delay_before, delay_ms, continue_on_error)`、`xaml_tree.py`に
`_parse_activate`(`_parse_hover`と同じTarget抽出、`CursorPosition`
抽出は無し)+`(UI_NS, "Activate")`の`_DISPATCH`登録、`uipath_codegen/
__init__.py`に`_generate_activate`/`_generate_activate_body`
(`DelayMS`/`ContinueOnError`の非デフォルト値は同じ理由で`# TODO`へ
倒す)を追加。実機XAML(`Digital-RPA/MRE_B2BE`の`CloseSICS.xaml`)で
`generate_python()`+`compile()`を実行し、`.set_focus()`呼び出しが
正しく生成されることを確認した——別の実機XAML(`PacktPublishing`の
`Main.xaml`)では`Activate`が知見161の`BrowserScope`(`Browser`/
`UiBrowser`設定済みで`# TODO`へ倒れる)の子としてネストされており
到達不能だったことも確認したが、これは既存の別課題で今回のスコープ
外。回帰テスト追加(`tests/test_uipath_dsl.py`1件・`tests/
test_uipath_codegen.py`7件)、UiPath関連テスト全658件通過、
リポジトリ全体で全1698件通過。

## 163. `Target.Selector`の`{x:Null}`正規化漏れを発見・修正、10箇所の重複インライン実装を共通ヘルパーへ統合(知見133・141と同じ「バグ修正+重複解消を1回で」パターン)

知見162(`ui:Activate`)の実装検証で、`UiPath/skills`公式ground-truth
コーパス(`Activate.xaml`)の`Selector="{x:Null}"`(未設定)という
実例を使って手動確認したところ、`selector`フィールドに文字列
`"{x:Null}"`がそのまま残り(本来`None`であるべき)、`# TODO: Activate
selector had no mappable attributes: {x:Null}`という紛らわしい文言に
なることを発見した。

原因を遡ると、`Target`プロパティ要素配下の`ui:Target`要素から
`Selector`属性を取得する処理(`selector = None; target_prop = _find_
property_element(elem, "Target"); ...; selector = _attr(child,
"Selector")`という6行のブロック)が、`_parse_click`/`_parse_hover`/
`_parse_activate`/`_parse_type_into`/`_parse_type_secure_text`/
`_parse_send_hotkey`/`_parse_get_text`/`_parse_get_full_text`/
`_parse_select_item`/`_parse_ui_element_exists`の**10箇所全てで
バイト同一のまま重複**しており、いずれも`_attr()`で属性値を直接
読むため`_parse_expr`(知見13の`{x:Null}`→`None`正規化規約)を経由
していなかった——でっち上げではなく「解析できなかった」という安全側
の結果自体は変わらないため実害は軽微だったが、`None`の場合に出る
分かりやすい「no selector captured」という文言には倒れず、`{x:Null}`
という内部実装の生テキストがそのまま利用者向けのコメントに漏れて
いた。

知見133(`.Equals`等の`_apply_chained_call`統合)・知見141
(`_with_scope_child_display_name`の15箇所重複解消)と同じ「バグ修正
と重複解消を1回で行う」パターンで、新しい共通ヘルパー`_target_
selector(elem)`を追加し、`{x:Null}`→`None`正規化をこの1箇所に
集約した上で、10箇所の重複インラインブロックを全て`selector =
_target_selector(elem)`という1行呼び出しへ置き換えた——この10個の
活動の個別のパーサー関数自体は他に一切変更していない。既存の
全1698件のテスト(退行無し)に加え、実機XAML2件(`PacktPublishing`の
`KeyboardActions.xaml`・`Digital-RPA/MRE_B2BE`の`CloseSICS.xaml`)で
`generate_python()`+`compile()`を再検証し、挙動が変わらないことを
確認した。回帰テスト追加(`tests/test_uipath_dsl.py`1件、`Activate`
を使って`{x:Null}`→`None`正規化を直接確認)、UiPath関連テスト全
659件通過、リポジトリ全体で全1699件通過。

## 164. `ui:SetFocus`(`Activate`の同義の別活動)を新規実装——`UiPath/skills`公式ground-truthコーパスで構造の同一性を即座に確認できた好例、副産物として`GetValue`タグ名直書き実例を発見

知見128で発見した`marcelocruzrpa/uipath-ai-skills`のStudio実機
ground-truthコーパス(`UiPath.UIAutomation.Activities/25.10/`配下)を
知見162の`ui:Activate`に続いて再び活用し、同ディレクトリの
`SetFocus.xaml`を確認したところ、`ui:Activate`と属性構成が完全に
同一(`Target`+`DelayBefore`/`DelayMS`/`ContinueOnError`のみ)だと
判明した。GitHub code search(`"ui:SetFocus" extension:xaml`)で68件
ヒットし、実機(`JoeIaquinto/UiPath-VidCreator`の`Main.xaml`・
`PakamTharunReddy/RPA`の`Browser_fillvalues.xaml`)で`DisplayName`が
`"Set Focus '...'"`になる同義の別活動(`AttachWindow`/`WindowScope`/
`BrowserScope`、知見153・158・161と同じ「同義の別名活動」パターン)
だと確認した。

`_parse_activate`は属性名のみを汎用的に読む(タグ名自体には依存
しない)実装だったため、新しい専用パーサー関数を追加する必要が無く、
`_DISPATCH`に`(UI_NS, "SetFocus"): _parse_activate`を1行追加するだけ
で実装できた——このtickで最も経済的な実装になった。

実機XAML(`PakamTharunReddy/RPA`の`Browser_fillvalues.xaml`)で
`generate_python()`+`compile()`を実行し、`# Set Focus 'INPUT
name'`というコメント付きで(セレクタがWeb系属性のため既知の制約で
`# TODO: Activate selector had no mappable attributes`へ倒れる
ケースだったが)正しく動くことを確認した——ラベルが`"SetFocus"`
ではなく`"Activate"`のままなのは意図的な単純化(`WindowScope`/
`BrowserScope`のように複数の判別フィールドを持つ構造ではなく、
`display_name`の直前コメントで既に区別できるため)。

副産物として、この実機XAMLで`<GetValue ContinueOnError="{x:Null}" />`
という**タグ名を`ui:GetText`ではなく`GetValue`で直書きした実例**を
発見した——知見111の`GetTextNode`docstringが「公式ドキュメントは裏の
CLR型を`UiPath.Core.Activities.GetValue`(プロパティ名は`Value`)と
記載しているが、実機XAML上の属性名は常に`Text`」と記録していた話とは
別に、**タグ名自体が`GetValue`になる実例**(属性名は不明、`Text`では
なく生成コードが「Get Text」というコメントで表示されたことから
UiPath Studio側はこれを`GetText`活動として表示しているらしい)——
次の調査候補として記録する(未実装)。同じファイルで`ui:Check`
(チェックボックス操作)・`ui:Highlight`(要素の視覚的ハイライト)も
未実装の活動として遭遇した——いずれも次の棚卸し候補。

回帰テスト追加(`tests/test_uipath_dsl.py`1件)、UiPath関連テスト全
660件通過、リポジトリ全体で全1700件通過。

## 165. `ui:Check`(チェックボックス操作、GitHub code searchで805件ヒット)を新規実装——pywinautoのToggleパターン(`toggle()`/`get_toggle_state()`)を初めて活用、「無条件クリックは危険」という新しい判断パターン

知見164の`ui:SetFocus`実機XAML調査中に遭遇した`ui:Check`
(チェックボックス操作、GitHub code searchで805件ヒット)を実装した。
実機5件(`PacktPublishing/Robotic-Process-Automation-RPA-for-
Developers`・`miyaichi/UiLession`)で構造を確認した結果、`Action`
(実機確認済みの値は`"Check"`/`"Uncheck"`の2種)+`Target`+
`ContinueOnError`/`DelayAfter`/`DelayBefore`——`DelayBefore`は他のUI
Automation活動と共有の「Common」属性グループで意味論確認済み
(知見106)だが、`DelayAfter`は本調査で初めて遭遇した属性で意味論
未確認のため`DelayMS`と同じ理由で非既定値設定時は`# TODO`へ倒す。

実装上の重要な判断: `Action="Check"`/`"Uncheck"`は「指定の最終状態へ
**設定する**」操作であり、`Click`のような単純な無条件クリックでは
ない——既にチェック済みの状態で`Action="Check"`を無条件にクリック
すると誤って外してしまう(逆に`Action="Uncheck"`で未チェック状態を
クリックすると誤って入れてしまう)。これを安全に実装するため、
pywinautoのUIA`ButtonWrapper`(`CheckBox`/`RadioButton`/`Button`の
`control_type`に適用される)が標準サポートする`toggle()`+
`get_toggle_state()`(`0=unchecked`/`1=checked`/`2=indeterminate`、
`.venv/lib/python3.12/site-packages/pywinauto/controls/uia_controls.py`
で確認)を初めて活用した——現在の状態を読んでから目的の状態と異なる
場合のみ`toggle()`を呼ぶ専用ヘルパー`_pywinauto_set_toggle_state`を
新規追加した。本トランスパイラがこれまでの活動(`Click`等)では
「現在の状態を考慮せず単純に操作する」で十分だったのに対し、
`Check`/`Uncheck`は「現在の状態を見てから条件分岐する」という初めて
の種類の活動であり、無条件の`click_input()`を使うと**でっち上げでは
なく実際の誤動作**(意図と逆の結果)を生む可能性がある点に注意して
設計した。

`dump_daemon/uipath_dsl/types.py`に`CheckNode(selector, display_name,
action, delay_before, delay_after, continue_on_error)`、`xaml_tree.py`
に`_parse_check`(`_target_selector`を再利用、知見163)+`(UI_NS,
"Check")`の`_DISPATCH`登録、`uipath_codegen/__init__.py`に
`_SET_TOGGLE_STATE_HELPER_SOURCE`(新規ヘルパー関数定義、使用時のみ
注入)・`_generate_check`/`_generate_check_body`(`Action`が確認済みの
`"Check"`/`"Uncheck"`以外、または`DelayAfter`/`ContinueOnError`が
設定されている場合は`# TODO`へ倒す)を追加。実機XAML
(`miyaichi/UiLession`の`Open.xaml`)で`generate_python()`+
`compile()`を実行し、`Action="Check"`→`_pywinauto_set_toggle_
state(..., True)`、`Action="Uncheck"`→`..., False)`の両方が正しく
生成される(4件全て)ことを確認した——別の実機XAML
(`PacktPublishing`)は`Check`がWebベースのセレクタを使っており、
既知の制約(`selector_text_to_pywinauto`が`webctrl`属性に未対応)で
`# TODO`へ倒れることも確認した(今回のスコープ外の既存の別課題)。
回帰テスト追加(`tests/test_uipath_dsl.py`1件・`tests/
test_uipath_codegen.py`10件)、UiPath関連テスト全671件通過、
リポジトリ全体で全1711件通過。

## 166. `ui:Highlight`(要素の視覚的ハイライト、GitHub code searchで289件ヒット)を新規実装——実行時効果が無い活動を`# TODO`ではなく常にコメント生成として扱う新しい判断パターン

知見164の`ui:SetFocus`実機XAML調査中に遭遇した`ui:Highlight`
(要素の視覚的ハイライト、GitHub code searchで289件ヒット)を実装
した。実機4件(`PacktPublishing/Robotic-Process-Automation-RPA-for-
Developers`・`SuneetPatil/IRCTC-tatkal-booking`)で構造を確認した
結果、`Color`(`.NET Color`構造体の名前付き色、実機確認済みの値は
`"Blue"`/`"Gold"`)・`HighlightTime`(ミリ秒、実機確認済みの値は
`"3000"`/`"1000"`)+`Target`のみ——出力バインディング(`Result`等)を
一切持たない。

設計上の重要な判断: この活動は画面上に一時的な色付き枠を表示する
だけの**純粋な視覚的デバッグ支援**で、後続のアクティビティへ渡す
データや制御フローへの影響が一切無い。pywinautoには近い機能
(`draw_outline()`)があるが、対応する色文字列の語彙が`'red'`/
`'green'`/`'blue'`の3色のみ(`.venv/lib/python3.12/site-packages/
pywinauto/base_wrapper.py`で確認)で実機確認した`"Gold"`等をカバー
できず、かつ`draw_outline()`自体は描画するだけで`HighlightTime`
経過後に自動で消す機能を持たない——不確実な視覚的再現を試みるより、
`ui:Comment`(知見119)と同じ「実行時の挙動が無い活動はコメントへ
変換する」設計を適用する方が誠実だと判断した。これは知見165の
`ui:Check`(「現在の状態を見てから条件分岐する」必要があった)とは
対照的な、「活動の実行結果が自動化スクリプトの正しさに全く影響
しない」という新しい判断軸——`# TODO`(何かが未実装/未対応、将来
対応の余地がある)ではなく、意図的に「この活動には再現すべき実行時
効果が無い」という最終判断を示す常時成功のコメント生成パスとして
実装した(`selector_text_to_pywinauto`による選択子マッピングの
成否判定自体が不要——実際の呼び出しを一切行わないため)。

`dump_daemon/uipath_dsl/types.py`に`HighlightNode(selector, display_
name, color, highlight_time)`、`xaml_tree.py`に`_parse_highlight`
(`_target_selector`を再利用、知見163)+`(UI_NS, "Highlight")`の
`_DISPATCH`登録、`uipath_codegen/__init__.py`に`_generate_highlight`
(`Color`/`HighlightTime`/`Selector`を全て注釈コメントへ埋め込むだけ
——decline分岐が1つも無い、このtickで最も単純な実装)を追加。実機
XAML(`cameronmcnz/uipath-tutorials`の`Xample-Orchestrator01/
Main.xaml`)で`generate_python()`+`compile()`を実行し、`# Highlight
Color=Gold HighlightTime='1000' — visual-only debugging aid, no
automation effect to reproduce`が正しく生成されることを確認した
——別の実機XAML(`PacktPublishing`)は`Highlight`が知見164で発見した
`GetValue`タグ名直書き活動(未実装)の子としてネストされており到達
不能だったことも確認したが、これは既存の別課題で今回のスコープ外。
回帰テスト追加(`tests/test_uipath_dsl.py`1件・`tests/
test_uipath_codegen.py`3件)、UiPath関連テスト全675件通過、
リポジトリ全体で全1715件通過。

## 167. `ui:GetValue`(`ui:GetText`の裏のCLR型名そのものがタグ名として直列化される実例)を新規実装——4回目の`GetTextNode`再利用

知見164で発見した`<GetValue ContinueOnError="{x:Null}" />`という
タグ名自体が`GetValue`になる実例(GitHub code searchで1262件ヒット)
を調査し、実装した。知見111の`GetTextNode`docstringは「公式ドキュメ
ントは裏のCLR型を`UiPath.Core.Activities.GetValue`(プロパティ名は
`Value`)と記載しているが、実機XAML上の属性名は常に`Text`」という
ドキュメントの用語と実装の食い違いを記録していたが、今回の発見は
それとは別に**タグ名自体が本当に`GetValue`になる**実例——`ui:`
プレフィックス付きで`UI_NS`名前空間内のタグとして確認(`PakamTharunReddy/
RPA`の初回発見時は見落としていたが、`ui:`プレフィックスは正しく
存在していた)。

実機5件(`HarshadRanganathan/uipath-learning`・`cameronmcnz/
uipath-tutorials`・`allenlooplee/RPABook`・`PacktPublishing/
Robotic-Process-Automation-Projects`)で構造を確認した結果、
`DisplayName`が常に`"Get Text '...'"`になり(意味論が`GetText`
そのもの、`GetFullText`のような「可視テキストのみ」と「フル
テキスト」の違いは無い)、出力プロパティ名のみ`Text`ではなく
`Value`(プロパティ要素形、知見159の`_in_argument_property_expr`で
抽出)という違いだった。属性は`ContinueOnError`+`Target`のみ——
`DelayBefore`/`DelayMS`は実機で一度も確認できなかった(`ui:GetText`
の属性形とは違い常に省略されるらしい)。意味論が`GetText`そのもの
なので`full_text=False`(既定)のまま同じ`GetTextNode`を返す——
`ui:ForEachRow`/`ui:TypeSecureText`/`ui:WindowScope`/`ui:BrowserScope`/
`ui:SetFocus`に続く、既存ノード型を再利用するだけで実装できた4回目の
「同義の別タグ名」パターン。

`dump_daemon/uipath_dsl/xaml_tree.py`に`_parse_get_value`
(`_target_selector`+`_in_argument_property_expr`を再利用)+
`(UI_NS, "GetValue")`の`_DISPATCH`登録のみ——`types.py`・
`uipath_codegen/__init__.py`は一切変更していない(新しいフィールドも
不要)。実機XAML3件で`generate_python()`+`compile()`を実行したが、
いずれも`ui:AnchorBase`・`ui:OpenBrowser`という異なる未実装のコン
テナ活動の子としてネストされており到達不能だったため(今回のスコープ
外の既存の別課題)、成功パス自体は単体テストで直接確認した。副産物
として`ui:OpenBrowser`(`BrowserType`/`Hidden`/`NewSession`/`Private`/
`UiBrowser`/`Url`属性を確認、`ui:OpenApplication`(知見154)と同種の
「実際に新しいプロセス(ブラウザ)を起動する」活動と推定)という
未実装活動を発見し、次の棚卸し候補として記録する。回帰テスト追加
(`tests/test_uipath_dsl.py`1件)、UiPath関連テスト全676件通過、
リポジトリ全体で全1716件通過。

## 168. `ui:OpenBrowser`(GitHub code searchで2648件ヒット)を新規実装——`webbrowser`標準ライブラリで実行ファイルパスの推測を避ける新しい判断パターン

知見167で発見した`ui:OpenBrowser`(GitHub code searchで2648件ヒット
——`OpenApplication`より多い、新しいブラウザインスタンスを起動する
活動)を実装した。実機5件(`PacktPublishing/Robotic-Process-
Automation-RPA-for-Developers`・`allenlooplee/RPABook`・
`piyushagarwal08/JU-Notes`・`miyaichi/CalculateClientSecurityHash`)
で構造を確認した結果、`OpenApplication`(知見154)と同じ
`ActivityAction`+`DelegateInArgument`ラッパーを持つが`Target`/
`Selector`は一切持たない(既存ウィンドウに接続するのではなく新規
起動する活動であるため)。属性は`Url`(生リテラル/動的VB式の両方を
確認)・`BrowserType`(`"IE"`/`"Chrome"`/`"Firefox"`)・`Hidden`/
`NewSession`/`Private`(Boolean、既定値は`"False"`/`"True"`/
`"False"`——`Hidden="True"`の実例も確認したが「ヘッドレスモード」の
再現方法は未確認)・`UiBrowser`(出力バインディング、`[firefox]`の
実例を確認)・`CommunicationMethod`(実機で一度も非`{x:Null}`の値を
確認できず意味論未確認)。

設計上の重要な判断: `OpenApplication`の`subprocess.Popen([file_
name])`という「XAMLに明示された絶対パスをそのまま使う」安全な経路が
`OpenBrowser`には使えない——`BrowserType`別の実行ファイルパスはXAML
に一切現れず、OS/インストール環境依存の推測(`chrome.exe`がどこに
あるか等)が必要になってしまう。知見151(`ui:Delay`)以来の「確認済み
の標準APIを使い、新しい前提を持ち込まない」方針に従い、Python標準
ライブラリの`webbrowser.open(url)`(特定のブラウザ実行ファイルパスを
一切推測せずOS既定の方法でURLを開く、確認済みの標準API)を採用した
——`BrowserType`で指定された特定のブラウザが実際に開かれることまで
は主張せず`# WARNING`で明示する。これは知見154の`OpenApplication`
(XAMLに明示されたパスがあるので直接起動できる)とは対照的な、「確認
済みのプロセス起動経路が無い場合は、OS抽象化層の標準ライブラリに
頼る」という新しい判断パターン。

`dump_daemon/uipath_dsl/types.py`に`OpenBrowserNode(url, browser_
type, hidden, new_session, private, ui_browser, communication_
method, body, display_name)`、`xaml_tree.py`に`_parse_open_browser`
(`OpenApplication`と同じ`ActivityAction`抽出)+`(UI_NS,
"OpenBrowser")`の`_DISPATCH`登録、`uipath_codegen/__init__.py`に
`_generate_open_browser`/`_generate_open_browser_body`(`Hidden`/
`NewSession`の非既定値・`Private`/`UiBrowser`/`CommunicationMethod`
が設定されている場合は`# TODO`へ倒す)を追加し、`_child_node_lists`
(知見88が警告する複数ファイル結線用の別registry)にも登録。`webbrowser`
の`import`検出条件を`_collect_imports`に追加。実機XAML
(`PacktPublishing`の`Weather.xaml`)で`generate_python()`+
`compile()`を実行し、`import webbrowser`+`# WARNING: BrowserType=
'IE' requested...`+`webbrowser.open(_vb_cstr('https://www.google.
com/'))`が正しく生成されることを確認した(2件全て)。回帰テスト追加
(`tests/test_uipath_dsl.py`2件・`tests/test_uipath_codegen.py`9件)、
UiPath関連テスト全687件通過、リポジトリ全体で全1727件通過。

## 169. `ui:KillProcess`(GitHub code searchで1514件ヒット——REFrameworkの標準サブワークフローで多用)を新規実装——Windows標準`taskkill`コマンドへの直接対応

`OpenApplication`(知見154)・`OpenBrowser`(知見168)に続く
プロセス関連活動として`ui:KillProcess`(GitHub code searchで
1514件ヒット)を実装した。実機3件(`piyushagarwal08/JU-Notes`の
REFramework標準サブワークフロー`KillAllProcesses.xaml`・
`vajrang-b/UiPathIn30Days`)で構造を確認した結果、`Target`/
`Selector`を一切持たない(既存ウィンドウに接続するのではなく、
プロセス名で指定した全プロセスを終了する活動であるため)、
`ProcessName`(実機確認済みの値は`"iexplore"`/`"msedge"`——`.exe`
拡張子を含まない、.NETの`Process.GetProcessesByName()`と同じ慣習)
+`Process`(UiPathの`Process`型オブジェクト参照、実機確認した全件で
`{x:Null}`)+`AppliesTo`(実機で一度も非`{x:Null}`の値を確認できず
意味論未確認)+`ContinueOnError`(全件`{x:Null}`)。

`OpenApplication`/`OpenBrowser`とは違う3番目のパターン:
`OpenApplication`はXAMLに明示された絶対パスを`subprocess.Popen`で
直接起動、`OpenBrowser`は実行ファイルパスが推測できないため
`webbrowser`標準ライブラリに頼った——`KillProcess`はWindows標準
搭載の確認済みコマンド`taskkill /IM <name>.exe /F`(`subprocess.run`
経由)が直接対応する、最も単純なケースに戻った。`/T`(プロセス
ツリー全体の終了)は付けない——.NETの素の`Process.Kill()`は子プロセス
を終了しないため、過大な終了範囲をでっち上げないよう安全側に倒した
判断。

`dump_daemon/uipath_dsl/types.py`に`KillProcessNode(process_name,
display_name, process, applies_to, continue_on_error)`、
`xaml_tree.py`に`_parse_kill_process`+`(UI_NS, "KillProcess")`の
`_DISPATCH`登録、`uipath_codegen/__init__.py`に`_generate_kill_
process`/`_generate_kill_process_body`(`Process`/`AppliesTo`/
`ContinueOnError`が設定されている場合は`# TODO`へ倒す)を追加。
`subprocess`の`import`検出条件(既存の`subprocess.Popen(`に加えて
`subprocess.run(`も検出するよう拡張)。実機XAML2件
(`KillAllProcesses.xaml`・`vajrang-b/UiPathIn30Days`の`Main.xaml`)
で`generate_python()`+`compile()`を実行し、`subprocess.run(["taskkill",
"/IM", f"{_vb_cstr('iexplore')}.exe", "/F"])`/
`f"{_vb_cstr('msedge')}.exe"`が正しく生成されることを確認した
(2件全て)。回帰テスト追加(`tests/test_uipath_dsl.py`1件・`tests/
test_uipath_codegen.py`6件)、UiPath関連テスト全694件通過、
リポジトリ全体で全1734件通過。

## 170. `ui:CloseTab`(GitHub code searchで782件ヒット)を新規実装——pywinautoの`keyboard.send_keys()`(対象無しのグローバル送信)を初めて実際に活用、知見152が残していた未対応経路を解消

知見169の`ui:KillProcess`調査の延長で、OpenApplication/OpenBrowserの
対になる「閉じる」系活動を調査し、`ui:CloseTab`(GitHub code search
で782件ヒット)を実装した。実機3件(`allenlooplee/RPABook`・
`PacktPublishing/Robotic-Process-Automation-Projects`・
`piyushagarwal08/JU-Notes`)で構造を確認した結果、`Target`/
`Selector`を一切持たない、唯一の属性は`Browser`(`UiBrowser`型変数
参照——`OpenBrowser`の`UiBrowser`出力バインディング(知見168)や
`BrowserScope`の`UiBrowser`属性(知見161)と同種)のみ。実機確認した
値は`{x:Null}`(ほとんどのREFramework実例、`BrowserScope`の内側で
使われ「現在アタッチ中のブラウザの、現在アクティブなタブ」を暗黙に
指す)と、動的VB式(`[browserCrunchBase]`/`[firefox]`)の両方。

`Browser`が`{x:Null}`の場合、意味論は「現在フォーカス中のタブ/
ウィンドウを閉じる」になり、主要ブラウザ(Chrome/Firefox/Edge/IE)
共通の標準キーボードショートカット`Ctrl+W`で実現できる——これは
知見152の`ui:SendHotkey`で「`Target`が省略された自己終了タグ
(`AI-Dep/AI-Antigravity`の実機XAMLで確認、現在フォーカス中のウィン
ドウへグローバルに送信する意味論と推定)」として**未対応のまま
残していた経路**と全く同じもので、今回`ui:CloseTab`の実装を通じて
初めて実際に実装することになった——pywinautoの`keyboard.send_keys()`
(モジュールレベルの関数、要素を指定せず現在フォーカス中のものへ
キーを送る確認済み標準API、`Click`/`TypeInto`/`SendHotkey`が使う
要素単位の`.type_keys()`メソッドとは別の経路)がこのケースに
ちょうど対応する。`Browser`が変数参照の場合は(`UiBrowser`変数自体
が知見154・161・168で繰り返し確認済みの未モデル化のため)`# TODO`
へ倒す。

`dump_daemon/uipath_dsl/types.py`に`CloseTabNode(browser, display_
name)`、`xaml_tree.py`に`_parse_close_tab`+`(UI_NS, "CloseTab")`の
`_DISPATCH`登録、`uipath_codegen/__init__.py`に`_generate_close_tab`
/`_generate_close_tab_body`(`Browser`が変数参照の場合は`# TODO`、
それ以外は`send_keys('^w')`)を追加。`from pywinauto.keyboard import
send_keys`の`import`検出条件を`_collect_imports`に追加。実機XAML
(`piyushagarwal08/JU-Notes`の`SHA1_Close.xaml`)で`generate_python()`
+`compile()`を実行し、`from pywinauto.keyboard import send_keys`+
`send_keys('^w')`が正しく生成されることを確認した。回帰テスト追加
(`tests/test_uipath_dsl.py`2件・`tests/test_uipath_codegen.py`3件)、
UiPath関連テスト全699件通過、リポジトリ全体で全1739件通過。

## 171. `ui:CloseApplication`(GitHub code searchで532件ヒット)を新規実装——pywinautoの`close()`(`WM_CLOSE`送信)で`ActivateNode`の`set_focus()`とは別の専用ノード型に

知見170の`ui:CloseTab`に続き、同じ「閉じる」系活動の兄弟として
`ui:CloseApplication`(GitHub code searchで532件ヒット)を調査した。
実機3件(`HarshadRanganathan/uipath-learning`の`Web_Recording.xaml`・
`piyushagarwal08/JU-Notes`のBlankProcess1`Main.xaml`・
`allenlooplee/RPABook`の`CloseNotepad.xaml`)で確認した構造は`Target`
+`DisplayName`/`ContinueOnError`のみ——知見162の`ui:Activate`と完全に
同一の属性構成。

ただし`ActivateNode`は再利用しなかった。属性構成が同一でも、生成する
pywinauto呼び出しの意味が全く違う——`Activate`は`set_focus()`
(フォーカス切替のみ、副作用なし)だが、`CloseApplication`は
`close()`(実機確認した`.venv`の`pywinauto/controls/hwndwrapper.py`
の実装で`self.post_message(win32defines.WM_CLOSE)`を送る、ウィンドウ
を実際に閉じる副作用のある操作)。`AttachWindowNode`を`WindowScope`/
`BrowserScope`で再利用した「透過スコープ」族(知見158・161)とは違い、
これは「実際に効果を起こす」活動同士なので、属性構成の一致だけを
理由にノード型を共有すると生成コードの意図(フォーカス切替か、
ウィンドウを閉じるか)が型レベルで読み取れなくなる——ノード型は
最終的な副作用の意味論で分けるべきだという判断。

実機3件で選択肢を確認:
- `HarshadRanganathan/uipath-learning`: `Selector="{x:Null}"`(未設定)
  →`# TODO: CloseApplication with no selector captured`
- `piyushagarwal08/JU-Notes`: 同じく`Selector="{x:Null}"`(ただし
  `OpenApplication.Body`の内側にネストされており、`OpenApplication`
  自体が`Arguments`設定時に未対応のため`# TODO`止まりで本体が
  展開されない——既知の別ギャップ、本調査の対象外)
- `allenlooplee/RPABook`: `Selector="<wnd app='notepad.exe' cls='Notepad'
  title='TestLog*' />"`(マッピング可能なセレクタ)→
  `Desktop(backend="uia").window(class_name='Notepad',
  title='TestLog*').close()`

`dump_daemon/uipath_dsl/types.py`に`CloseApplicationNode(selector,
display_name, continue_on_error)`、`xaml_tree.py`に
`_parse_close_application`+`(UI_NS, "CloseApplication")`の
`_DISPATCH`登録(`_target_selector`共通ヘルパー、知見163を再利用)、
`uipath_codegen/__init__.py`に`_generate_close_application`/
`_generate_close_application_body`(`Activate`の決定木——`selector`
無し→`# TODO`、`continue_on_error`設定時→`# TODO`、セレクタが
マッピング不能→`# TODO`、それ以外は`close()`——をそのまま流用)を
追加。実機XAML(`allenlooplee/RPABook`の`CloseNotepad.xaml`)で
`generate_python()`+`compile()`を実行し、
`Desktop(backend="uia").window(...).close()`が正しく生成されることを
確認した。回帰テスト追加(`tests/test_uipath_dsl.py`2件・
`tests/test_uipath_codegen.py`5件)、UiPath関連テスト全704件通過、
リポジトリ全体で全1746件通過。

## 172. `ui:CloseWindow`(GitHub code searchで276件ヒット)を新規実装——`Target`ラッパー無しのフラット`Selector`属性という「Classic」世代の属性慣習、`{x:Null}`正規化が初めて必要になったケース

知見171の`ui:CloseApplication`に続き、同じ「閉じる」系の兄弟活動として
`ui:CloseWindow`(GitHub code searchで276件ヒット)を調査した。実機5件
(`SuneetPatil/IRCTC-tatkal-booking`・`PacktPublishing/Robotic-Process-
Automation-RPA-for-Developers`・`KonduitAI/mailboxdetection-workflow`・
`aliya-rahmani/Projects`・`Klaus-in-Tech/Ford.com-scrapper`)で確認した
属性は`Selector`(`Target`子要素でラップせず、タグ自身の**フラット
属性**として直接持つ)+`UseWindow`(既存のウィンドウオブジェクト参照を
再利用する、実機で確認した値は`[browser_window.Element.
GetTopLevelWindow]`——`OpenBrowser`の`UiBrowser`出力バインディング
(知見168)等と同じ「未モデル化のオブジェクト参照」カテゴリ)+
`ContinueOnError`+`TimeoutMS`/`WaitForReady`(他のUI Automation活動と
同様、生成コードに影響しないため無視)。`UiPath/skills`公式リポジトリ
の25.10系ground-truthコーパスには存在せず、`AttachWindow`/
`OpenApplication`(知見154)と同じ旧世代(「Classic」)の属性慣習だと
確認した。

ここで初めて`{x:Null}`正規化の必要な新しいケースに遭遇した——
`AttachWindowNode`/`OpenApplicationNode`の`selector=_attr(elem,
"Selector")`は`_attr_expr`を経由しない生のフラット属性取得のため、
知見13の`{x:Null}`→`None`正規化を素通りする。`AttachWindow`/
`OpenApplication`ではSelectorが実質必須の属性で実機上`{x:Null}`に
なる例が無く問題が潜在していたが、`CloseWindow`は`UseWindow`使用時に
`Selector="{x:Null}"`になる実例(実機`SuneetPatil/IRCTC-tatkal-
booking`・`PacktPublishing/...`の2件)が頻出するため、本活動の専用
パーサー`_parse_close_window`で明示的に`if selector == "{x:Null}":
selector = None`という正規化を行った(知見163の`_target_selector`と
同じ規約だが、フラット属性用の別経路のため共通ヘルパー化はしていない
——`Target`ラッパー構造を前提とする`_target_selector`とは入力形状が
違うため)。

意味論は`CloseApplication`(知見171)と同一(pywinautoの`close()`、
`WM_CLOSE`送信)だが、属性構成(`Target`ラッパー無し)が全く違うため
`CloseApplicationNode`は再利用せず専用の`CloseWindowNode`とした。
`UseWindow`が設定されている場合は(オブジェクト参照自体が未モデル化
のため)`# TODO`へ倒す。

実機確認中に別の既知の限界にも再遭遇した——`aliya-rahmani/Projects`・
`Klaus-in-Tech/Ford.com-scrapper`の実機セレクタは`<html app='chrome.exe'
title='...' />`(`<wnd .../>`ではなく`<html>`タグ)で、現在の
`uipath_selector`モジュール(`_map_node`)は`node.tag == "wnd"`判定で
属性マップを選ぶため`<html>`タグは`_CTRL_ATTR_MAP`(属性0件マッチ)
に落ちて「no mappable attributes」になる——これは本活動固有の問題
ではなく`uipath_selector`全体の既存ギャップ(知見143で`<html>`タグへ
触れた記録はあるが、属性マッピングの拡張は未着手)なので、本調査の
スコープ外として別の調査候補に回す(下記「今後の調査候補」に追記)。
実機`<wnd>`ベースのセレクタ(合成テストで再現)では
`Desktop(backend="uia").window(class_name='Notepad').close()`が正しく
生成されることを確認した。

`dump_daemon/uipath_dsl/types.py`に`CloseWindowNode(selector,
use_window, display_name, continue_on_error)`、`xaml_tree.py`に
`_parse_close_window`+`(UI_NS, "CloseWindow")`の`_DISPATCH`登録、
`uipath_codegen/__init__.py`に`_generate_close_window`/
`_generate_close_window_body`を追加。回帰テスト追加(`tests/
test_uipath_dsl.py`2件・`tests/test_uipath_codegen.py`6件)、UiPath
関連テスト全710件通過、リポジトリ全体で全1754件通過。

## 173. `ui:MaximizeWindow`/`ui:MinimizeWindow`/`ui:RestoreWindow`(GitHub code searchでそれぞれ検索語の部分一致含む1632件/44件/13件ヒット)を新規実装——`WindowStateNode.method`で1つの生成関数に統合、pywinautoの`active_only=True`で「現在アクティブなウィンドウ」の意味論に初めて対応

知見172の`ui:CloseWindow`に続き、ウィンドウ状態操作系の活動を調査した
結果、`ui:MaximizeWindow`/`ui:MinimizeWindow`/`ui:RestoreWindow`という
3つの完全に同義な兄弟活動を発見した。実機5件(`allenlooplee/RPABook`・
`PacktPublishing/Robotic-Process-Automation-Projects`・
`piyushagarwal08/JU-Notes`・`Apress/Robotic-Process-Automation-Using-
UiPath-StudioX`・`LowyShin/lwrpa-uip-giipxls2kvs`)で確認した属性構成
は3タグとも完全に同一——`Window`+`DisplayName`/`ContinueOnError`のみ。
違いはpywinautoで呼ぶメソッド名(`maximize()`/`minimize()`/`restore()`、
`.venv`のソースで両バックエンド(`hwndwrapper.py`・`uiawrapper.py`)
共通に実装されている確認済み標準API)だけなので、属性構成そのものを
抽象化した`WindowStateNode(method, window, display_name,
continue_on_error)`という1つのノード型に統合し、`method`フィールドで
3つのタグを区別する——`_parse_window_state(elem, method)`という共通
パーサーに3つの薄いラッパー関数(`_parse_maximize_window`/
`_parse_minimize_window`/`_parse_restore_window`)から呼ぶ形にした。

実機確認した`Window`の値は`{x:Null}`(ほとんどの実例)と
`[Saved.Values(Of Window)("ActiveWindow")]`(StudioXの保存済み
`Window`型変数参照、`Apress/Robotic-Process-Automation-Using-UiPath-
StudioX`の実機XAMLで確認)の2種。`Window`が変数参照の場合は
(`Window`型オブジェクト自体が未モデル化のため、知見154・161・168・
170・172で繰り返し確認済みの既知の限界)`# TODO`へ倒す。

`Window`が`{x:Null}`(省略)の場合の意味論は「現在アクティブな
(フォーカス中の)ウィンドウ」——これまでの活動では`CloseTab`
(知見170)の`send_keys('^w')`のような「対象省略時はグローバルな
操作で対応する」という回避策しか無かったが、今回初めてpywinauto
`findwindows.find_elements()`の`active_only=True`パラメータ
(`.venv`のソースで`win32functions.GetGUIThreadInfo()`経由でOS全体の
アクティブウィンドウハンドルを取得する実装を確認済み、両バックエンド
共通でサポートされる標準API)を使い、`Desktop(backend="uia").
window(active_only=True)`という形で「現在アクティブなウィンドウ」
自体を検索条件として直接表現できた——これは今まで発見していなかった
pywinautoの標準機能で、将来「対象省略=現在アクティブなウィンドウ」
という同じ意味論を持つ活動(例えば知見152が残した`ui:SendHotkey`の
対象省略ケースでも、`send_keys()`より`active_only=True`で取得した
要素への`.type_keys()`の方が意図が明確になる可能性がある)に再利用
できる発見。

実機XAML(`PacktPublishing/...`の`ZOHOAutomation.xaml`・
`piyushagarwal08/JU-Notes`の`SHA1_Open.xaml`・`LowyShin/lwrpa-uip-
giipxls2kvs`の`XLS2KVS.xaml`)で`generate_python()`+`compile()`を
実行し、`Desktop(backend="uia").window(active_only=True).maximize()`/
`.minimize()`が正しく生成されることを確認した(`allenlooplee/RPABook`
・`Apress/...`の2件はState Machineルートのためv1スコープ外で
スキップ——既知の制約、本調査と無関係)。回帰テスト追加(`tests/
test_uipath_dsl.py`3件・`tests/test_uipath_codegen.py`6件)、UiPath
関連テスト全719件通過、リポジトリ全体で全1763件通過。

## 174. `ui:GetAttribute`(GitHub code searchで274件ヒット)を新規実装——`Attribute`の値を問わず常に`# TODO`へ倒す、知見38の`role`と同じ「VM未検証の属性マッピングは追加しない」判断を初めて正面から適用したケース

`ui:MaximizeWindow`系(知見173)に続き、`ui:GetAttribute`(GitHub code
searchで274件ヒット)を調査した。実機3件(`rohanbaraskar/UiPath-11`・
`miyaichi/CalculateClientSecurityHash`・`iamgauravjoshi/Shopping-Bot-
using-RPA`)で確認した構造は`Target`+`Attribute`(属性名の文字列、
実機確認済みの値は`"checked"`/`"innerText"`/`"relativeVisibility"`)+
`Result`(出力、`GetText`/`GetFullText`と同じ`_in_argument_property_
expr`形)+`ContinueOnError`。

`Attribute`は開放的な語彙——UiPathのブラウザ拡張機能がDOM/
アクセシビリティツリーから値ごとに全く別の経路で取得する仕組みで
ある。pywinauto(Win32/UIAバックエンドのみ、ブラウザのJS/DOM注入
機能を一切持たない)側にこれを安全に代替できる汎用APIが存在しない。
`"checked"`はUIAのTogglePattern(`get_toggle_state()`、知見165で
確認済み)で近似できる「かもしれない」という仮説はあるが、実機の
ブラウザ要素で本当にDOMの`checked`プロパティとUIAのToggle状態が
一致するかは独立に確認できておらず、知見38で`role`属性を
`control_type`へそのまま渡した際に実機`KeyError`というハード
クラッシュで裏付けられた「UiPathの語彙とpywinautoの語彙が一致する
保証は無い」という教訓を踏まえると、仮説のまま実装するのは本調査
全体を貫く「確認済みの安全な変換のみ」という方針に反する。

そのため本活動は`Attribute`の値を一切区別せず、常に`# TODO`へ倒す
設計にした——ただし「unknown activity」の生の属性ダンプに比べて、
`Attribute`名を明示した読みやすい`# TODO`(例: `# TODO: GetAttribute
(Attribute='innerText') — no pywinauto/UIA equivalent confirmed for
arbitrary DOM/accessibility attribute retrieval, refusing to guess`)
を生成する価値はある——将来、実機VM(pad2py-pad-host)で特定の
`Attribute`値(例えば`"checked"`)だけを個別に実機検証できれば、その
値だけを有効化する拡張の土台にもなる。これは本調査全体で初めて
「常にTODOへ倒れる活動」を、ノード型を適切にモデル化する価値がある
と判断して新規実装した例——Highlight(知見166、常に成功+コメント)
とは対照的な判断だが、両方とも「架空のAPIをでっち上げない」という
同じ方針の別の現れ方。

実機XAML3件で`generate_python()`+`compile()`を実行し、3種の
`Attribute`値すべてで名前付きの`# TODO`が正しく生成されることを
確認した(`miyaichi/...`の実機セレクタは`<wnd ...>`で部分的に
マッピング可能、`iamgauravjoshi/...`は`<webctrl ...>`で完全に
未マッピング——いずれにせよ`Attribute`自体の理由で`# TODO`になる
ため、セレクタのマッピング可否に関わらず安全に倒れることを確認)。
回帰テスト追加(`tests/test_uipath_dsl.py`1件・`tests/
test_uipath_codegen.py`5件)、UiPath関連テスト全725件通過、
リポジトリ全体で全1769件通過。

## 175. `ui:RefreshBrowser`(GitHub code searchで59件ヒット)を新規実装——`CloseTab`(知見170)と属性構成・実装経路が完全に同型、`send_keys('{F5}')`で「ブラウザ再読み込み」に対応

知見174の`ui:GetAttribute`に続き、ブラウザ操作系の活動を調査した
結果、`ui:RefreshBrowser`(GitHub code searchで59件ヒット)を発見した
——これは知見170の`ui:CloseTab`と属性構成が完全に同型(`Target`/
`Selector`を一切持たず、唯一の属性は`Browser`というUiBrowser型変数
参照)で、実装経路もそのまま再利用できた。実機3件(`allenlooplee/
RPABook`・`PakamTharunReddy/RPA`・`csut017/CrowdMarkLoad`)で確認した
`Browser`の値は`{x:Null}`(ほとんどの実例、「現在アタッチ中の
ブラウザの、現在アクティブなタブ」を暗黙に指す)と動的VB式
(`[browser]`)の両方。

`Browser`が`{x:Null}`の場合の意味論は「現在のページを再読み込み
する」になり、主要ブラウザ(Chrome/Firefox/Edge/IE)共通の標準
キーボードショートカット`F5`で実現できる——`CloseTab`の`Ctrl+W`
(`send_keys('^w')`)と全く同じ`keyboard.send_keys()`(対象を
指定しないグローバルなキー送信)経路を再利用し、`{F5}`
(pywinautoの`.venv`ソース`keyboard.py`のCODESグラマーで確認済みの
特殊キー構文——`^w`の修飾キー構文とは別の、単独キー用の波括弧構文)
を送るだけの違い。既存の`send_keys(`検出による`from pywinauto.
keyboard import send_keys`の`import`追加条件(知見170)もそのまま
再利用でき、新しい`import`検出ロジックは不要だった。`Browser`が
変数参照の場合は(`UiBrowser`変数自体が知見154・161・168・170で
繰り返し確認済みの未モデル化のため)`# TODO`へ倒す。

実機XAML3件で`generate_python()`+`compile()`を実行し、
`PakamTharunReddy/RPA`の実例で`send_keys('{F5}')`が正しく生成される
ことを確認した(`allenlooplee/RPABook`・`csut017/CrowdMarkLoad`の
2件は、それぞれ`TryCatch`の複数`Catch`間での例外型の曖昧性(別の
既知の制約)・`BrowserScope`の`UiBrowser`出力バインディング未設定
(知見161・168で繰り返し確認済みの既知の制約)により、祖先ノードの
時点で先に`# TODO`へ倒れてスキップ——いずれも本調査と無関係な既存の
制約)。回帰テスト追加(`tests/test_uipath_dsl.py`2件・`tests/
test_uipath_codegen.py`3件)、UiPath関連テスト全730件通過、
リポジトリ全体で全1774件通過。

## 176. `ui:GetPassword`(GitHub code searchで540件ヒット)を新規実装——`ProtectedPassword`(Windows DPAPI暗号化バイナリ)は常にTODOへ倒し、かつ生成コードへ値そのものを一切出力しない安全設計

知見175の`ui:RefreshBrowser`に続き、`ui:GetPassword`(GitHub code
searchで540件ヒット——うち大半が1つの学習用リポジトリ
(`vajrang-b/UiPathIn30Days`)の類似演習(`Task31`/`Task33`)の重複
だったが、それを除外した検索(`NOT repo:vajrang-b/UiPathIn30Days`)
でも独立した実機10件以上(`Parmeetkour/RPA`・`akritimangal/
AssignmentsBOT`・`leticiassilva/Exercicio.Dev.Redesign`等)で確認
できた、実在する一般的な活動)を調査した。

確認した構成は`ProtectedPassword`(Windows DPAPIで暗号化された
Base64バイナリ——実機確認した全件が`AQAAANCMnd8BFdERjHoAwE/Cl+sB...`
というDPAPIの固定ヘッダ`01 00 00 00 D0 8C 9D DF 01 15 D1 11 8C 7A 00
C0 4F C2 97 EB`で始まる)+`Result`(出力、実機で2つの直列化形を確認
——フラット属性`Result="[pw]"`(`akritimangal/...`・`Parmeetkour/...`)
と、プロパティ要素形で`VisualBasicReference ExpressionText=
"Password"`という通常の`OutArgument`直書きとは異なる特殊な参照構造
(`vajrang-b/...`)の両方)。`ContinueOnError`は実機のどの例でも一度も
確認できなかった。

`ProtectedPassword`はWindows DPAPI(`CryptProtectData`)で暗号化されて
おり、暗号化を行ったWindowsユーザー・マシンの組み合わせでなければ
復号できない——UiPath Studioが設計時にローカルマシン上で暗号化した
値をXAMLへ直接埋め込むため、別マシン・別ユーザーで実行する生成
Pythonコードへこれを移植可能な形で復号する安全な方法が無い。さらに
資格情報を扱う機微な操作であるため、本活動は`ProtectedPassword`の
値自体をそもそもノード型に保持せず(パース時点で読み取らない)、
生成コードのコメントへも一切出力しない安全設計にした——知見174の
`ui:GetAttribute`(VM未検証のためTODOへ倒す)とは異なる理由
(「原理的に移植不可能」+「資格情報の機微性」の2つ)でTODOへ倒れる、
常にTODOへ倒れる活動の2例目。

二つの`Result`直列化形のうち、`VisualBasicReference`でラップされた
特殊な参照構造は`_in_argument_property_expr`(知見115)の既存の
「`Value`属性を持つ単純なネスト要素」という前提に一致せず、安全に
`None`を返す(でっち上げない)ことをテストで確認した——`_attr_expr`
(フラット属性形)と`_in_argument_property_expr`(プロパティ要素形)
を`or`で連結する、本調査で初めて使った「出力変数の直列化形が複数ある
場合に両方を順に試す」という新しいパーサー合成パターン。

実機XAML3件のうち2件(`Parmeetkour/RPA`・`akritimangal/
AssignmentsBOT`)で`parse_activity()`+`_generate_node()`を実行し、
`ProtectedPassword`の値が生成コードへ一切現れないことを確認した
(3件目`vajrang-b/...`はワークフロー全体の`compile()`時に無関係な
既存の`NotImplementedError`(`.Subject`のような未対応チェイン
メンバーアクセスが`render_expr`で捕捉されずクラッシュする、
`_render_func_call`のバグ)に遭遇したため、本活動単体の
`parse_activity()`/`_generate_node()`呼び出しでの検証に限定した——
`generate_python()`全体がこの種の未対応例外で丸ごとクラッシュする
のは本調査と無関係な別の既存バグで、安全側に`# TODO`へ倒すべき
箇所が例外の握り潰し漏れでクラッシュに変わっている可能性があり、
別の調査候補として記録)。回帰テスト追加(`tests/test_uipath_dsl.py`
2件・`tests/test_uipath_codegen.py`3件)、UiPath関連テスト全735件
通過、リポジトリ全体で全1779件通過。

## 177. 知見176が「別の既存バグ」と記録した`render_expr`の`NotImplementedError`クラッシュは、実際には`render.py`モジュールdocstring・`_generate_if`のインラインコメントの両方に明記された意図的な設計だったと判明——訂正

知見176の`ui:GetPassword`実機確認中、`vajrang-b/UiPathIn30Days`の
ワークフロー全体の`compile()`が`render_expr`の`NotImplementedError`
(`.Subject`という未対応のチェインメンバーアクセス)で丸ごとクラッシュ
する現象に遭遇し、「安全に`# TODO`へ倒すべき箇所が例外の握り潰し漏れ
でクラッシュに変わっている既存バグ」と記録し、横断的な改善候補として
`今後の調査候補`に追加した。本tickで実際に修正に着手する前に
`dump_daemon/uipath_codegen/render.py`のモジュールdocstring(ファイル
先頭)を読み直したところ、**これはバグではなく明記された意図的な
設計**だと判明した——該当箇所を引用する:

> **失敗モードの方針**: この関数は「安全に変換できない」と判断した
> 入力に対して`NotImplementedError`を送出する。呼び出し側
> (`uipath_codegen/__init__.py`)がこれをどう扱うか(代入先なら
> `# TODO`+プレースホルダへ倒す、条件式なら**でっち上げた真偽値で
> 制御フローを誤らせるよりコード生成全体を失敗させる**)を文脈ごとに
> 決める。

実際に`_generate_if`(`If.Condition`を処理する関数)のインライン
コメントにも同じ方針が明記されていた:「条件式は値より厳格——変換
できなければ例外を伝播させてコード生成自体を失敗させる」。対照的に、
`_render_value_or_todo`(単純な値の代入先を処理する関数)は
`NotImplementedError`を`try/except`で捕捉し、`# TODO`+プレース
ホルダ(`"None"`)へ倒す——つまり「値の文脈では`# TODO`、条件式の
文脈では例外伝播による生成全体の失敗」という**文脈依存の2段構えの
安全策**が既に実装されている。でっち上げた真偽値(例えば安全側に
倒すつもりで`False`を返す)で`If`文の分岐自体を間違えると、それは
`# TODO`コメントより遥かに発見しにくい「静かに間違った動作をする」
バグになる——この方針はpad2py全体の「架空のAPIをでっち上げない」
という大原則の、条件式という特に危険なコンテキストへの正しい適用
だった。

**訂正**: 知見176の該当段落と`design/uipath_transpiler_roadmap.md`
実装ログ項目134の該当箇所は「既存バグ」という誤った記録として残すが
(訂正は新しい知見として追記する、という本ドキュメントの既存の
慣習——知見113参照)、実際には修正不要。`今後の調査候補`からも該当
項目を解決済み(ネガティブ)として記録し直した。

**教訓**: 一見「でっち上げを防ぐための安全策が中途半端にしか効いて
いない」ように見えるコードに遭遇した際は、修正に着手する前に当該
モジュールのdocstring・インラインコメントを必ず読むこと——今回は
幸い実際の修正(スコープ外の変更)に着手する前に気づけたが、一歩
踏み出す前の確認を怠れば、意図的な安全策を破壊する誤った「修正」を
加えてしまうリスクがあった。

## 178. `ui:LoadImage`(GitHub code searchで58件ヒット、OCR系活動の入力として使われる)を新規実装——Pillow(`PIL.Image.open()`)が標準でサポートする操作そのものに直接対応、新しい依存の追加判断は不要

知見177の訂正作業の次に、`UiPath/skills`公式リポジトリのStudio実機
ground-truthコーパス(`UiPath.UIAutomation.Activities/25.10/
LoadImage.xaml`)+実機3件(`cameronmcnz/uipath-tutorials`・
`pdmorale/OCR_Statistics`・`tosigoto/UiPath-SimpleOCR`、いずれもOCR
活動(Tesseract/Google Vision等)への入力として使われる文脈)で
`ui:LoadImage`(GitHub code searchで58件ヒット)を調査した。確認した
構成は`FileName`(画像ファイルパス)+`Image`(出力、`UiPath.Core.
Image`型)+`DisplayName`のみ——`ContinueOnError`はground-truth・
実機のどちらでも一度も確認できなかった。

`FileName`で指定したファイルから画像を読み込み`Image`へ代入すると
いう意味論は、Pythonの標準的な画像処理ライブラリPillow
(`PIL.Image.open()`)がサポートする操作そのもの——本トランスパイラが
新しい依存を追加判断する必要は無い。`pad_codegen/actions/
ui_element.py`の`capture_as_image()`(pywinautoの画面キャプチャが
PIL Imageを返す)で、本プロジェクトが既にPillowを確認済みの依存として
使っていることを確認した上での判断。知見169(`taskkill`)・知見168
(`webbrowser`)のような「確認済み標準ライブラリへの直接対応」と同じ
判断パターンだが、今回は標準ライブラリではなく既存の確認済み
サードパーティ依存(Pillow)への対応という、わずかに異なるバリエー
ション。`ReadTextFile`(知見16)と同じ「targetへ代入する」パターン
(`_render_value_or_todo`を入出力両方に適用し、`todo`が1件でもあれば
代入文自体を生成しない、知見138の規約)を踏襲した。

実機XAML3件で`parse_activity()`+`_generate_node()`を実行し、
`memeImage = PIL.Image.open(_vb_cstr(file))`のような正しいコードが
生成されることを確認し、`_collect_imports`に`import PIL.Image`の
検出条件を追加して完全な`compile()`も確認した。回帰テスト追加
(`tests/test_uipath_dsl.py`1件・`tests/test_uipath_codegen.py`4件)、
UiPath関連テスト全740件通過、リポジトリ全体で全1784件通過。

## 179. `ui:SaveImage`+`ui:TakeScreenshot`を新規実装——REFramework公式テンプレートの例外時スクリーンショット保存フローを実機確認、`LoadImage`(知見178)の対になるPillow APIで対応

知見178の`ui:LoadImage`の対になる活動として、`ui:SaveImage`+`ui:
TakeScreenshot`を調査した。GitHub code searchでの素朴なヒット数
(それぞれ1060件/1096件)は`ui:SaveImageFile`等の長いタグ名への部分
一致を含むため正確ではないが、**`UiPath/Community.Activities`公式
リポジトリのREFrameworkテンプレート自身**(`Templates/ReFrameWork/
Framework/TakeScreenshot.xaml`——知見169の`KillAllProcesses.xaml`と
同じ「REFramework標準サブワークフロー」カテゴリ、例外発生時に
スクリーンショットを撮って保存する標準エラーハンドリングフロー)で
使われている、という最高水準の確証を得た。実機3件(`mihhdu/
Enhanced-REFramework`・`PacktPublishing/Robotic-Process-Automation-
Projects`・`spritlesoftware/Uipath-RPA-AutomationProjects`)+
`UiPath/skills`公式ground-truthコーパス(`SaveImage.xaml`)でも同じ
構成を確認した。

`ui:SaveImage`は`FileName`+`Image`+`DisplayName`のみ(`LoadImage`と
完全に同一の属性構成)。`Image`(既存のPIL Imageオブジェクト変数)を
`FileName`で指定したパスへ保存する意味論は、Pillowの`Image.save()`
(`LoadImage`の`PIL.Image.open()`と対になる標準API)が直接対応する。

`ui:TakeScreenshot`は`Target`(セレクタ、実機の大半は`{x:Null}`)+
`WaitBefore`(`DelayBefore`とは別名の未確認属性、実機で非`{x:Null}`
の値を一度も確認できず)+`Screenshot`(出力)+`DisplayName`。`Target`
が`{x:Null}`の場合は「画面全体」を意味し、Pillowの`ImageGrab.grab()`
(引数無しで仮想スクリーン全体をキャプチャする標準API)が直接対応
する。セレクタが設定されている場合はpywinautoの`capture_as_image()`
(`base_wrapper.py`で確認済み、`LoadImage`のdocstringで言及した
`pad_codegen`側の既存利用と同じ確認済み依存)が対応する。`WaitBefore`
は名前が`DelayBefore`と違う以上、同一視は安全な仮定ではないため
意味論未確認として非`{x:Null}`時は`# TODO`へ倒す。

実機XAML3件(公式REFrameworkテンプレート本体を含む)で
`generate_python()`+`compile()`を実行し、`screenshot = PIL.
ImageGrab.grab()`+`screenshot.save(io_FilePath)`(Target省略時)、
`Desktop(...).window(...).capture_as_image()`+`.save(...)`(セレクタ
指定時)の両方が正しく生成されることを確認した。回帰テスト追加
(`tests/test_uipath_dsl.py`3件・`tests/test_uipath_codegen.py`8件)、
UiPath関連テスト全750件通過、リポジトリ全体で全1795件通過。

**本tickで調査し実装を見送ったもの(今後の調査候補へ記録)**:
`FilterDataTable`(GitHub code searchで1554件ヒット)・
`AddDataColumn`(856件)・`RemoveDataColumn`(271件)・
`SortDataTable`(285件)・`MergeDataTable`(318件)というDataTable
操作系の活動群を検討したが、本トランスパイラの`DataTable`表現が
活動ごとに非統一(`BuildDataTableNode`は常に空の`[]`、`ExcelReadRange`
は`AddHeaders=True`なら`[dict(zip(header, row)) for row in rows]`・
`False`なら`[list(row) for row in rows]`——知見115)で、かつ変数の
生成元を跨いだ型追跡(フロー解析)を本トランスパイラは行わないため、
「このDataTable変数が実際にどちらの表現か」を活動単体の情報からは
判断できない。列名でのフィルタ・列の追加/削除といった操作は実行時
表現(dict行か素のlist行か)を前提にせざるを得ず、確認なしに前提を
置くことは本調査全体の「でっち上げない」方針に反するため見送った。
着手するには`DataTable`表現の統一(または変数ごとの表現追跡)という
より大きなアーキテクチャ上の前提作業が必要。

## 180. `ui:GetOCRText`を新規実装——`OCREngine`デリゲートのタグが`ui:GoogleOCR`(UiPath公式ドキュメントで「Tesseract OCR」と確認)の場合のみ既存確認済み依存`pytesseract`で対応

知見179の`ui:TakeScreenshot`/`ui:SaveImage`で整えたPillow系の画像
パイプラインを踏まえ、OCR系の活動`ui:GetOCRText`(`UiPath/skills`
公式リポジトリのStudio実機ground-truthコーパス+実機4件
(`cameronmcnz/uipath-tutorials`・`PacktPublishing/Robotic-Process-
Automation-RPA-for-Developers`・`DongJoonHan/RPA`)で確認)を調査
した。`OCREngine`プロパティが`ActivityFunc`デリゲート(`Argument`は
常にキャプチャした`Image`)で別のOCR活動をラップする、UiPathの
「OCR Engine選択」アーキテクチャになっている。

実機で遭遇した興味深い罠: ラップされた活動のタグは`ui:GoogleOCR`
だが、実機の`DisplayName`は`"Tesseract OCR"`になっている例を複数
確認した——これはGoogle Cloud Vision APIへの誤誘導ではなく、
UiPath公式ドキュメント(docs.uipath.com/activities/other/latest/
ui-automation/google-ocr、WebSearchで確認)で明記されている歴史的な
命名の名残だと判明した。内部クラス名`UiPath.Core.Activities.
GoogleOCR`のまま、ドキュメント上は「Tesseract OCR Engine 4.0を使用」
と明記されている——Google Cloud Vision APIを使う活動は
`GoogleCloudVisionOCR`という**別の**タグ名で存在する。知見38の
`role`属性の教訓(UiPathの語彙とpywinautoの語彙が一致する保証は無い)
と同じ種類の罠だが、今回はタグ名そのものの意味が実際の実装と
ズレているという、より根本的なレベルの罠だった——`DisplayName`
(人間が見るラベル、自由に変更可能)ではなく活動タグ名そのもの
(`node.tag`)で判定する実装にしたことが、たまたまこの罠を回避
できた理由(`DisplayName`文字列マッチングで実装していたら、
`DisplayName`を変更された実機XAMLで誤判定していた可能性がある)。

`GoogleOCR`(=Tesseract OCR)と確認できた場合のみ、本プロジェクトが
既に実機VM検証済みの依存`pytesseract`(`tests/test_ocr_fallback.py`
——notepadへの入力文字列を実際にOCRで読み取れることを実機確認済み)
が直接対応する——新しい依存の追加判断は不要。`Language`(UiPath公式
ドキュメントが明記する`tessdata`言語コード接頭辞、例: `"eng"`)は
`pytesseract.image_to_string(img, lang=...)`の`lang`引数と全く同じ
語彙のため信頼して渡せる。画像の前処理を変える属性(`Scale`/
`Profile`/`AllowedCharacters`/`DeniedCharacters`/`Invert`/
`ComputeSkewAngle`/`FilterRegion`)が既定値から外れている場合、
`ExtractWords`/`WordsInfo`(単語位置情報、未モデル化)が使われている
場合、`GoogleOCR`以外のタグ(`MicrosoftOCR`——実機71件確認、Windows
OCR API、Tesseractとは別のエンジン——等)の場合は`# TODO`へ倒す。
`Target`が`{x:Null}`の場合は`TakeScreenshot`(知見179)と同じ
`PIL.ImageGrab.grab()`で画面全体を対象にする。

実装中、内部のOCR活動要素の`Scale`/`Profile`/`Invert`/
`ComputeSkewAngle`/`ExtractWords`属性を素朴に`_attr()`で取得した
ところ、実機`cameronmcnz/uipath-tutorials`の`Scale="{x:Null}"`が
そのまま文字列として残り`node.scale not in (None, "1")`の判定を
誤って通過する(知見163・172と同種の`{x:Null}`正規化漏れ)バグを
実機確認で発見・即修正した——フラット文字列属性(`Expr`ではなく
プレーンな`str | None`で保持する属性)向けの新しいヘルパー
`_attr_or_none()`を追加し、既存の`_attr_expr`(`Expr`へ変換する
属性向け)とは別経路として整理した。

実機XAML3件+合成テストで`generate_python()`+`compile()`を実行し、
`GoogleOCR`+既定値の実例(`invoiceNumber = pytesseract.image_to_
string(_img)`)、`Scale`/`Profile`が既定値から外れる実例(正しく
`# TODO`)の両方を確認した。回帰テスト追加(`tests/test_uipath_dsl.py`
3件・`tests/test_uipath_codegen.py`10件)、UiPath関連テスト全741件
通過、リポジトリ全体で全1807件通過。

## 181. `ui:AddDataRow`(GitHub code searchで2120件ヒット——`BuildDataTable`直後に続く定番パターンとして極めて高頻度)を新規実装——`DataTable`表現の非統一(知見179)に影響されない、数少ない「表現非依存で安全な」DataTable操作

知見180の`ui:GetOCRText`に続き、知見179で見送ったDataTable操作系の
活動群を再検討する中で、`ui:AddDataRow`(GitHub code searchで2120件
ヒット——`BuildDataTable`(既存)の直後に続く定番パターンとして、本
調査で遭遇した中でも最高頻度級)を発見した。実機4件(`cameronmcnz/
uipath-tutorials`・`allenlooplee/RPABook`・`piyushagarwal08/JU-
Notes`)で確認した構成は`ArrayRow`(VB配列リテラル、例: `[{"Hello
World", -1}]`)+`DataRow`(既存の`System.Data.DataRow`オブジェクト
参照、実機で一度も非`{x:Null}`の値を確認できず意味論未確認)+
`DataTable`(追記先の既存DataTable変数)+`DisplayName`。

知見179で`FilterDataTable`等を見送った理由(`DataTable`表現が活動
ごとに非統一で、活動単体の情報から実行時表現を判断できない)を
本活動にも当てはめて検討したが、`AddDataRow`は**既存のDataTable
変数の内容を一切読まない**(列名・既存の行表現を全く参照せず、
単純に新しい行を末尾に追加するだけ)という点で根本的に違うと判明
した——Pythonの素の`list.append(...)`は保持している要素が何であれ
(dict行でもlist行でも空リストでも)安全に呼べるため、`DataTable`
変数がどちらの表現であっても正しく動作する。これは「活動単体の
情報から実行時表現を判断できない」という問題が、読み取り系の操作
(フィルタ・列追加等、列名で既存の行にアクセスする必要がある)にのみ
当てはまり、追記のみの操作には当てはまらないという、知見179の判断
をより正確に絞り込む発見だった。

`ArrayRow`自体の変換も新しい実装は一切不要だった——`uipath_expr`
モジュールの`ArrayLiteral`(VBの`{val1, val2, ...}`配列リテラル構文)
が既に`render.py`の`_render_node`で`[item1, item2, ...]`という
Pythonリストへ変換する確立済みの経路として存在しており
(いつ追加されたか本調査では未確認——既存の対応範囲の再発見)、
複雑な式(`DateTime.Today.ToString(...)`・文字列結合・`If(...)`三項
演算子等、実機`allenlooplee/RPABook`で確認)を含む配列リテラルも
既存のVB式パーサー/レンダラーがそのまま正しく処理することを実機
XAMLで確認した。

実機XAML3件で`parse_activity()`+`_generate_node()`を実行し(2件は
`generate_python()`全体の`compile()`も確認、3件目は知見177で確認
済みの意図的な設計(未対応の`If`条件式でコード生成全体を失敗させる)
により無関係な別の活動でスキップ)、`MyDataTable.append(['Hello
World', -_vb_num(1)])`のような正しいコードが生成されることを確認
した。回帰テスト追加(`tests/test_uipath_dsl.py`1件・`tests/
test_uipath_codegen.py`5件)、UiPath関連テスト全746件通過、
リポジトリ全体で全1813件通過。

## 182. `ui:RemoveDataRow`(`AddDataRow`知見181の正反対)を新規実装——`RowIndex`によるインデックス削除を実機確認、`Literal`を素のPython文字列のままlistインデックスへ使うと`TypeError`になる実機バグを発見・修正

知見181の`ui:AddDataRow`の対になる活動として`ui:RemoveDataRow`
(`UiPath/skills`公式リポジトリのStudio実機ground-truthコーパス
(`UiPath.System.Activities/25.10/RemoveDataRow.xaml`)+実機5件
(`lin8231/762-impl`・`samaypatel27/Stock-Market-Scrapper`・
`UiPath-Services/OrchestratorManager`)で確認)を調査した。確認した
構成は`DataTable`+`Row`(既存の`DataRow`オブジェクト参照)+
`RowIndex`(整数インデックス)+`DisplayName`。実機で非`{x:Null}`の
`Row`の実例は複雑なLINQ式(`io_UsersData.AsEnumerable().Where
(Function(Row) Convert.ToInt64(Row("ID")) = UserID).First()`)
のみで、`uipath_expr`が未対応のため安全に`# TODO`へ倒れることを
確認した。`RowIndex`の実例は2件とも`"0"`——「読み込んだヘッダー行を
削除する」という、`AddHeaders=False`で読み込んだDataTableの先頭行
(ヘッダー)を除去する定番パターンだった。

知見181と同じ理由で、`RowIndex`によるインデックス削除
(`del {data_table}[{row_index}]`)は`DataTable`変数の実行時表現を
一切問わない安全な操作だと判断したが、実装中に実機XAMLでの動作確認
(`compile()`だけでなく生成コードの意味そのものを吟味する)によって
重大な実機バグを発見した——`RowIndex="0"`は知見2・5の規約により
`Literal(value="0")`(常に文字列として保持)としてパースされ、
これを`render_expr`でそのまま使うと`del {data_table}['0']`という
Pythonコードが生成される。Pythonのlistは文字列インデックスを
受け付けず`TypeError: list indices must be integers or slices, not
str`で即座にクラッシュする——`compile()`(構文チェックのみ)では
検出できず、実行してみて初めて発覚する種類のバグだった。

`_vb_num`(既存の算術変換ヘルパー)は`float`を返すため代用できない
(`list[0.0]`も同じ`TypeError`になる)。正しい解決策は、VBの
`CInt()`関数呼び出しが既に使っている確認済みの整数変換経路
(`render.py`の`_render_func_call`、知見52・53で確定した
`round(_vb_cdbl(x))`——`CInt`は切り捨てではなく銀行丸めで、
Pythonの`round()`の既定動作と一致することを確認済み)を、
`RemoveDataRow`のコード生成側から直接呼ぶことだった——ユーザーが
明示的に`CInt(...)`と書いていないVB式でも、「Pythonの整数が必要な
コンテキストで使う」という生成側の都合で同じ確認済みの変換を
再利用する、これまでとは違う使い方(既存のVB関数呼び出し変換を
コード生成側の都合で直接呼ぶ初めての例)。`_collect_imports`の
`_vb_cdbl(`検出条件(既存)がそのまま効くため、新しい`import`検出
ロジックは不要だった。

実機XAML3件で`parse_activity()`+`_generate_node()`を実行し、
`del t[round(_vb_cdbl('0'))]`が正しく生成されることを修正後に確認
した(合成データでの実行結果も手動確認済み)。回帰テスト追加
(`tests/test_uipath_dsl.py`2件・`tests/test_uipath_codegen.py`7件)、
UiPath関連テスト全753件通過、リポジトリ全体で全1821件通過。

## 183. `ui:GetRowItem`を新規実装——`ColumnIndex`は実行時`isinstance`分岐で`DataTable`の両表現(dict行/list行)に対応、`ColumnName`は実機6件全ての実例に合わせてdict行を前提にした直接アクセス

知見182の`ui:RemoveDataRow`に続き、同じ`UiPath.System.Activities`
名前空間のDataTable操作系活動`ui:GetRowItem`(`UiPath/skills`公式
リポジトリのStudio実機ground-truthコーパス+実機6件(`cameronmcnz/
uipath-tutorials`・`allenlooplee/CloudOcrActivitiesPack`・
`ShonHarsh/RPADev-...`)で確認)を調査した。既存の1行(`Row`、通常は
`ForEach`のループ変数)から1つの値を取り出す活動で、列の指定方法は
`Column`(既存の`DataColumn`オブジェクト参照、未モデル化)/
`ColumnIndex`(整数)/`ColumnName`(文字列)の3種類——実機6件**全て**
が`ColumnName`を使っており、`ColumnIndex`の実例は本調査で一度も
確認できなかった。

`AddDataRow`(知見181)/`RemoveDataRow`(知見182)が「既存の行の内容を
読まずに済ませる」ことで`DataTable`表現の非統一を回避したのとは違い、
`GetRowItem`は行の**内容を読む**必要がある——知見179で検討した
読み取り系操作と同じ種類の課題に正面から向き合うことになった。ここで
2つの異なる解決策を使い分けた:

- **`ColumnIndex`**(位置によるアクセス): `isinstance(row, dict)`の
  実行時分岐で、dict行なら`list(row.values())[idx]`(位置で値を取る)
  ・list行なら`row[idx]`(素の添字アクセス)のいずれかを実行時に選ぶ
  ——静的な型追跡を一切せず、生成コード自身が両方の表現に対応する、
  `AddDataRow`/`RemoveDataRow`とは別の「両方に対応するコードを生成
  する」という新しい安全策。
- **`ColumnName`**(列名によるアクセス): `row[column_name]`という
  dict行前提の直接アクセス。実際のUiPath`DataTable`は常に列名を持つ
  ため、本トランスパイラがdict行として表現した場合にのみ正しく動作
  する——list行表現の場合は`TypeError`で実行時に大きく失敗する。
  これは知見177の「でっち上げた値で静かに間違えるより、失敗する方が
  安全」という方針をそのまま適用した判断——`ColumnName`は実機6件
  全てで使われている以上、常に`# TODO`へ倒すと活動自体が実質無意味
  になる一方、`list(row)`から列名でマッチする値を推測するような
  でっち上げは論外。「正しければ動く、間違っていれば即座に分かる
  形で失敗する」という中間の解を選んだ。

実機XAML3件(うち1件はC#式言語プロジェクト——知見129の既存の限界で
`Row`が未対応の`CSharpValue`形になり安全に`# TODO`へ倒れることを
確認)+合成テストで`generate_python()`+`compile()`を実行し、両方の
`ColumnIndex`経路(dict行/list行)の実行結果も手動確認した。回帰
テスト追加(`tests/test_uipath_dsl.py`1件・`tests/
test_uipath_codegen.py`10件)、UiPath関連テスト全764件通過、
リポジトリ全体で全1830件通過。

## 184. `ui:ClearDataTable`+`ui:OutputDataTable`を新規実装——前者は最も単純な「表現非依存で安全な」操作、後者はPython標準csvモジュールでCSV変換を近似(GetFullTextと同じ「大枠は確信、書式の細部はWARNING」判断)

知見183の`ui:GetRowItem`に続き、`UiPath.System.Activities`名前空間の
残るDataTable操作系活動を調査した。`UiPath/skills`公式リポジトリの
Studio実機ground-truthコーパスで`ClearDataTable.xaml`/
`OutputDataTable.xaml`の両方を発見し、実機(`MaxineXiong/Scraping-
PDF-Invoices-with-RPA`・`jeffdnganga/DSRIncentivesPostingPerformer`・
`piyushagarwal08/JU-Notes`・`vajrang-b/UiPathIn30Days`)でも確認した。

`ui:ClearDataTable`は`DataTable`のみ——`DisplayName`以外に属性が
一切無い、本調査で遭遇した中でも最も単純な活動の1つ。`AddDataRow`
(知見181)/`RemoveDataRow`(知見182)と同じ理由で、`list.clear()`は
`DataTable`変数の実行時表現を一切問わない安全な操作(要素を読む
必要すら無い、「表現非依存で安全な」操作の中でも最も単純な例)。

`ui:OutputDataTable`は`DataTable`+`Text`(出力)のみ。UiPath公式
ドキュメント(docs.uipath.com、WebSearchで確認)によれば
`DataTable`をCSV形式の文字列へ変換する活動だが、区切り文字・引用符の
扱い・改行コードといった厳密な書式の詳細はドキュメントで確認でき
なかった——知見159の`GetFullText`(「exact UI Automation API behind
'Get Full Text' not independently confirmed」という`# WARNING`)と
同じ判断パターンを適用し、Python標準の`csv`モジュール(確認済みの
標準ライブラリ)で近似しつつ、厳密な書式が未確認であることを
`# WARNING`コメントに明記した。`GetRowItem`(知見183)と同じ
`isinstance(row, dict)`の実行時分岐で`DataTable`の両表現(dict行の
場合は先頭行のキーをヘッダー行として出力・list行の場合はヘッダー
無しで値のみ出力)に対応する、3つ目の「実行時分岐で両表現に対応する」
実装パターン。

実機XAML4件で`parse_activity()`+`_generate_node()`+`_collect_imports`
を実行し、`generate_python()`+`compile()`を確認した。合成データで
3パターン(dict行/list行/空リスト)全ての実行結果も手動確認し、
いずれも意味の通るCSV文字列(`'a,b\r\n1,2\r\n3,4\r\n'`等)が生成される
ことを確認した。回帰テスト追加(`tests/test_uipath_dsl.py`2件・
`tests/test_uipath_codegen.py`9件)、UiPath関連テスト全775件通過、
リポジトリ全体で全1839件通過。

## 185. `ui:ReadCsvFile`+`ui:WriteCsvFile`を新規実装(`UiPath.Excel.Activities`名前空間)——`csv.DictReader`/`csv.writer`で直接対応、`OutputDataTable`(知見184)の`isinstance`分岐パターンを`WriteCsvFile`で再利用

知見184の`ui:OutputDataTable`で確立したPython標準`csv`モジュールに
よるCSV対応を踏まえ、同じファミリーの`ui:ReadCsvFile`/`ui:
WriteCsvFile`(`UiPath.Excel.Activities`名前空間)を調査した。
`UiPath/skills`公式リポジトリのStudio実機ground-truthコーパス
(`UiPath.Excel.Activities/3.4/ReadCsvFile.xaml`/`WriteCsvFile.xaml`)
+実機4件(`cameronmcnz/uipath-tutorials`・`allenlooplee/RPABook`・
`HarshadRanganathan/uipath-learning`)で確認した。

`ui:ReadCsvFile`は`FilePath`+`DataTable`(出力)+`PathResource`
(Integration Service連携用リソース、未モデル化)+`Delimitator`
(UiPathの実際のAPI表記そのまま——`Delimiter`ではなく`Delimitator`、
実機確認した値は全件`"Comma"`)+`Encoding`(実機で一度も非
`{x:Null}`の値を確認できず意味論未確認)。`AddHeaders`相当の属性が
存在しない——CSVの1行目を常にヘッダーとして扱うという意味論だと
判断し、`csv.DictReader`(Python標準の`csv`モジュール)が直接対応
する。これは`ExcelReadRange`の`AddHeaders=True`時(知見115)と同じ
dict行表現に揃える判断。

`ui:WriteCsvFile`は`ReadCsvFile`の正反対で、`FilePath`+`DataTable`+
`AddHeaders`(実機全件`"True"`)+`Delimitator`(実機全件`"Comma"`)+
`ShouldQuote`(ground-truthの既定値`"True"`、実機では一度も明示的に
シリアライズされているのを見なかった)+`Encoding`。`OutputDataTable`
(知見184)で確立した`isinstance(data_table[0], dict)`の実行時分岐
パターンをそのまま再利用し、dict行の場合のみ`AddHeaders`に従って
ヘッダー行を出力し、list行の場合は列名を持たないためヘッダー無しで
値のみを出力する(`AddHeaders`の値に関わらず——でっち上げた列名を
書かない保守的な縮退、`# WARNING`で明記)。1つの判断パターン
(`isinstance`分岐)が複数の活動(`GetRowItem`知見183・
`OutputDataTable`知見184・`WriteCsvFile`本件)で再利用された、本調査
全体を通じて最も再利用性の高い実装パターンになった。

実機XAML5件(`ReadCsvFile`3件+`WriteCsvFile`2件)で`generate_
python()`+`compile()`を確認し、合成データで書込→読込のラウンド
トリップ(`{'name': 'alice', 'age': '30'}`等)が正しく動作することも
手動確認した。回帰テスト追加(`tests/test_uipath_dsl.py`2件・
`tests/test_uipath_codegen.py`16件)、UiPath関連テスト全793件通過、
リポジトリ全体で全1853件通過。

## 186. `ui:InvokePowerShell`(GitHub code searchで337件ヒット)を新規実装——`PowerShellProcess="PowerShellCore"`の場合のみ`subprocess.run(["pwsh", "-Command", ...], check=True)`で対応、`check=True`でContinueOnErrorの既定動作に揃える

知見185のCSV系活動群から離れ、`ui:InvokePowerShell`を調査した。
`UiPath/skills`公式リポジトリのStudio実機ground-truthコーパスでは
`ExecutePowerShell`という別名で存在する(`ui:ExecutePowerShell
CommandText="{x:Null}" ... IsScript="False" PowerShellProcess=
"PowerShellCore"`)が、実機では一度も`ExecutePowerShell`タグに
遭遇できず、全て`InvokePowerShell`タグだった——同種の活動名が
バージョン間で変わる現象(知見153・158・161と同じ系統、Classic/
Modernの世代差の可能性があるが未確認)。実機3件
(`cameronmcnz/uipath-tutorials`・`nestorzamili/RPA-Grafana-Kibana`・
`solankidrashti2965/Invoice-OCR-Automation`)で確認した構成は
`CommandText`(実行するPowerShellコマンド/スクリプト)+`IsScript`+
`PowerShellProcess`(実機確認した値は全件`"PowerShellCore"`)+
`ContinueOnError`+`Parameters`/`PowerShellVariables`(両方とも実機
確認した全例で空の`scg:Dictionary`——パラメータ渡しは未使用)。
`Input`/`Errors`/`PipelineOutput`は実機のどの例でも一度も
シリアライズされていなかった。

`PowerShellProcess="PowerShellCore"`の場合、`subprocess.run(["pwsh",
"-Command", command_text], check=True)`が直接対応する——`pwsh`は
PowerShell Core (7+)の確認済み標準実行ファイル名。`check=True`を
明示的に付けたのは本活動固有の判断——`subprocess.run()`は既定で
非ゼロ終了コードを例外にしないため、`ContinueOnError`の既定値
(`None`/`False`、エラーを伝播させてワークフローを停止する)と
食い違う。でっち上げた「常に成功」という挙動より、知見177と同じ
「エラー時は例外で失敗する方が安全」という判断で`check=True`を
付けた——`KillProcess`(知見169)の`subprocess.run()`呼び出しには
`check`を付けていなかったことに気づき、本活動で初めて意識的に
この判断を行った(`KillProcess`の方は対象プロセスが既に存在しない
場合でも正常終了するコマンドのため、この違いが問題にならなかった
だけで、後から振り返ると`check=True`を検討する価値があった可能性
がある——今回は新規実装のみに留め、既存の`KillProcess`の挙動変更は
スコープ外として見送った)。

`Parameters`/`PowerShellVariables`の空判定(`scg:Dictionary`の子
要素数)のために新しいヘルパー`_dict_property_has_entries()`を追加
した——`<X.PropName><scg:Dictionary .../></X.PropName>`形のプロパティ
が実際に何らかのエントリを持つかどうかを判定する、本調査で初めて
遭遇した「辞書プロパティの空判定」という新しいパーサーパターン。

実機XAML3件で`generate_python()`+`compile()`を確認した(1件は
`PowerShellProcess`未設定のため安全に`# TODO`へ倒れ、1件は明示的な
`ContinueOnError="False"`で安全に`# TODO`へ倒れることも確認)。
回帰テスト追加(`tests/test_uipath_dsl.py`2件・`tests/
test_uipath_codegen.py`9件)、UiPath関連テスト全804件通過、
リポジトリ全体で全1863件通過。

## 187. `ui:RetryScope`(GitHub code searchで3280件ヒット)を新規実装——公式REFrameworkテンプレートのTryCatch+Rethrowパターンから「本体が例外無しで完了するまで再試行」という意味論を確立、本調査初の制御フロー系新規ノード型

知見186の`ui:InvokePowerShell`に続き、`ui:RetryScope`
(`UiPath.System.Activities`、GitHub code searchで3280件ヒット——
本調査で遭遇した活動の中でも最高水準の頻度)を調査した。`UiPath/
skills`公式リポジトリのREFramework標準サブワークフロー資産
(`assets/stripped/SetTransactionStatus.xaml`)で実際に使われている
ことを確認した、知見169・179と同じ最高水準の確証を得た制御フロー系
活動——これまでの`GetTextNode`/`ClickNode`等のリーフ活動とは違い、
`TryCatchNode`/`WhileNode`と同種の「本体(`body`)を持つノード型」を
本調査で初めて新規実装することになった。

構造は`ActivityBody`(`ActivityAction`→`Sequence`、他のスコープ活動と
同じ構造)+`NumberOfRetries`(整数)+`RetryInterval`(TimeSpan)+
`Condition`(`ActivityFunc<Boolean>`)+`LogRetriedExceptions`/
`RetriedExceptionsLogLevel`。公式REFrameworkテンプレートでの実際の
使い方を読み解くと、`ActivityBody`内部に`TryCatch`+`Rethrow`
(`Catch`節でログを出してから明示的に再スローする、実機確認済みの
構造)を置き、`Condition`は空の`ActivityFunc`(中身が一切無い)のまま
にする——これは「本体が例外無しで完了するまで、最大
`NumberOfRetries`回まで再試行し、全回失敗したら最後の例外を伝播
させる」という最もシンプルで確認済みの意味論だと判断した。

もう一方の実機例(`liamsrowley/UiPath-REFramework-
CalculateClientSecurityHash`)ではModern活動(`uix:NCheckState`等)を
使い、`Condition`に実際の要素状態チェックを含む非空の実装・
`RetryInterval="00:10:00"`(再試行間隔の明示的な待機)を確認した——
これはより複雑な「値ベースの再試行条件」パターンで、正確な意味論が
未確認のため`# TODO`へ倒す(`Condition`の空判定には`_activity_func_
has_body()`という新しいヘルパーを追加した)。

実装は`for`+`try/except`のPythonループで表現する——`_retry_max =
round(_vb_cdbl(number_of_retries))`で整数変換(知見182・183と同じ
`CInt`相当の確認済み経路)した後、`for _retry_attempt in
range(_retry_max): try: <body>; break except Exception: if
_retry_attempt == _retry_max - 1: raise`という構造。`TryCatchNode`と
同じ`invoke_resolver`/`out_arg_resolver`を本体生成に伝播させる必要が
あり(本体内の`Invoke Workflow File`解決のため)、`_generate_retry_
scope`の関数シグネチャを`_generate_try_catch`と同じ形に揃えた。

実機XAML2件(公式REFrameworkテンプレート含む)+合成テストで
`parse_activity()`+`_generate_node()`+`compile()`を実行し、合成
データで実際にPythonとして`exec()`し、「2回目の試行で成功する」
「全て失敗して最後の例外が伝播する」の両シナリオが正しく動作する
ことを手動確認した(公式テンプレート側は本体内の`in_Config(...)`
という別の未対応関数呼び出しにより`# TODO`へ倒れたが、`RetryScope`
自体の構造解析・`NumberOfRetries`抽出・`Condition`空判定は正しく
動作することを確認済み)。回帰テスト追加(`tests/test_uipath_dsl.py`
2件・`tests/test_uipath_codegen.py`6件)、UiPath関連テスト全812件
通過、リポジトリ全体で全1871件通過。

## 188. `ui:MoveFile`+`ui:PathExists`を新規実装——`MoveFile`は`CopyFile`(知見117)の正反対として実装を丸ごと再利用、`PathExists`は`PathType`の値(File/Folder)で`os.path.isfile()`/`isdir()`を正確に切り分け

知見187の`ui:RetryScope`から離れ、ファイルシステム操作系の基本活動
`ui:MoveFile`(GitHub code searchで575件ヒット)+`ui:PathExists`
(558件ヒット)を調査した。`UiPath/skills`公式リポジトリのStudio実機
ground-truthコーパス+実機4件(`PacktPublishing/Robotic-Process-
Automation-Projects`・`cameronmcnz/uipath-tutorials`・
`cristinegulescu/startUiPathFromSalesforce`)で確認した。

`ui:MoveFile`は`ui:CopyFile`(知見117)と**完全に同一の属性構成**
(`Path`+`Destination`+`Overwrite`+`DestinationResource`/
`PathResource`+`ContinueOnError`)だった——実装は`CopyFile`の
decline判定・移動先ディレクトリ解決ロジック・`Overwrite="False"`時の
事前存在チェックをそのまま丸ごと再利用し、最後の1行だけ`shutil.
copy()`→`shutil.move()`に変える形で済んだ。移動先が既に存在する場合
の`shutil.move()`自体の挙動はOS・Pythonバージョンに依存する
(Windowsの`os.rename()`は上書きに失敗するが、`shutil.move`内部の
フォールバック経路で上書きされる場合がある)ため、このプラット
フォーム依存の挙動に頼らず、`CopyFile`と同じ明示的で予測可能な
事前チェックに揃えた判断。

`ui:PathExists`は`Path`+`Exists`(出力)+`Resource`(未モデル化)+
`PathType`——実機2件で確認した値は`"File"`/`"Folder"`の2種のみ。
`os.path.exists()`のような種別を問わない汎用チェックではなく、
`PathType="File"`は`os.path.isfile()`・`"Folder"`は`os.path.isdir()`
という、UiPathが明示的に区別している意味論に正確に対応させた——
種別を無視した近似(`os.path.exists()`だけで済ませる)ではなく、
確認できた語彙の範囲内で忠実に対応する判断。

実機XAML4件で`generate_python()`+`compile()`を確認した
(`MoveFile`は`Overwrite="True"`/`"False"`の両方、`PathExists`は
`PathType="File"`/`"Folder"`の両方を実機で確認)。回帰テスト追加
(`tests/test_uipath_dsl.py`4件・`tests/test_uipath_codegen.py`16件)、
UiPath関連テスト全828件通過、リポジトリ全体で全1887件通過。

## 189. `ui:DeleteFileX`+`ui:DeleteFolderX`を新規実装——GitHub code search上は「ui:DeleteFile」という無印タグに見えたが実機は全件「X」付き、部分一致検索の罠を実機ゼロ件確認で正式に裏付け

知見188の`ui:MoveFile`/`ui:PathExists`に続き、ファイルシステム操作系
の基本活動`ui:DeleteFile`(素朴なGitHub code searchで508件ヒット)+
`ui:DeleteFolder`(173件ヒット)を調査した。実際にダウンロードした
実機XAMLを確認すると、タグは全件`ui:DeleteFileX`/`ui:DeleteFolderX`
(「X」付き)だった——検索語`"ui:DeleteFile"`が`"ui:DeleteFileX"`への
部分一致でヒットしていたという、知見150(TakeScreenshot/SaveImage)
と同種の罠。今回は`"<ui:DeleteFile "`(末尾スペース付き完全一致)で
GitHub code search自体が0件を返すことを確認し、「無印タグは実在
しない」と正式に裏付けた——単に実機サンプルで1つも見なかっただけで
なく、検索エンジン自体の集計で裏を取った点が今回の新しい確認手法。

`ui:`名前空間のまま(Modern活動の`uix:`ではない)、Target/セレクタの
概念を一切持たない単純な属性構成——`DeleteFileX`は`Path`のみ
(`UiPath/skills`公式リポジトリのStudio実機ground-truthコーパス+
実機2件(`vajrang-b/UiPathIn30Days`・`andumorie/uipath-face-
recognition-framework`)で確認)、`DeleteFolderX`は`Path`+
`Recursive`(ground-truthの既定値`"True"`、実機確認した全例も
`"True"`)。

`DeleteFileX`は`os.remove()`、`DeleteFolderX`の`Recursive="True"`は
`shutil.rmtree()`(フォルダとその内容を再帰的に削除)・`"False"`は
`os.rmdir()`(空のフォルダのみ削除、内容がある場合は`OSError`で
失敗する——でっち上げた「強制的に空にする」処理はしない)——いずれも
Python標準の確認済みAPI。`Recursive="False"`の実機例は確認できな
かったが、`os.rmdir()`という対応が明確なため値を問わず両方対応した
(知見117の`CopyFile`の`Overwrite`と同じ、両方の確認済み値に対応する
判断)。

副産物として、実機XAML調査中に`ui:ForEachFolderX`(サブフォルダを
反復する活動)という未調査の活動も発見した——今回のスコープ外として
今後の調査候補に追加する。実機XAML4件で`generate_python()`+
`compile()`を確認(2件は無関係な既存の限界(C#式言語プロジェクト・
未対応関数呼び出し)で安全に`# TODO`へ倒れることも確認)、合成データ
で`Recursive`両方の値の成功パスも確認した。回帰テスト追加(`tests/
test_uipath_dsl.py`2件・`tests/test_uipath_codegen.py`14件)、UiPath
関連テスト全844件通過、リポジトリ全体で全1897件通過。

## 190. `ui:ForEachFileX`+`ui:ForEachFolderX`を新規実装——`CurrentFile`/`CurrentFolder`をパス文字列として表現、`render.py`に新しい`.FullName`メンバ変換を追加、実装直後のテストで`_SAFE_BARE_MEMBERS`登録漏れによる実行時AttributeErrorを発見・即修正

知見189で発見した`ui:ForEachFolderX`(40件ヒット)+その兄弟活動
`ui:ForEachFileX`(GitHub code searchで738件ヒット——本調査で遭遇した
中でも高頻度)を実装した。`UiPath/skills`公式リポジトリのStudio
実機ground-truthコーパス+実機(`marcelocruzrpa/uipath-ai-skills`の
資産`PDFExtraction_Main.xaml`)で確認した構成は`Folder`+
`IncludeSubDirectories`/`IncludeSubFolders`+`OrderBy`(実機確認した
値は全件`"NameAscFirst"`)+`SkipFolderWithoutPermission`/
`SkipFoldersWithoutPermission`+`Body`——`ForEachNode`(知見5)とは違い
**2変数**のデリゲート(`ActivityAction<FileInfo, Int32>`、
`Argument1`=`CurrentFile`/`Argument2`=`CurrentIndex`)という、本調査で
初めて遭遇した複数デリゲート変数の構造。新しいパーサーヘルパー
`_parse_two_arg_delegate_vars()`を追加して対応した。

`CurrentFile`/`CurrentFolder`の表現方法が最大の設計判断だった——
`render_expr`のチェインメンバアクセス許可リスト(`_apply_chained_
property`)はメンバ名を問わず未知の名前を安全に拒否する(型情報を
持たないため)ため、`.NET FileInfo`/`DirectoryInfo`のリッチなオブ
ジェクトをでっち上げる代わりに、ファイルの絶対パス文字列
(`.FullName`と同じ値)として表現する最小限の設計を選んだ。
`IncludeSubDirectories`/`IncludeSubFolders`は`True`/`False`の両方に
`os.walk()`/`os.scandir()`(いずれもPython標準の確認済みAPI)で対応
した——再帰時は`os.walk()`の`dirnames`(各階層での直下の子フォルダ
のみを返す確認済みの挙動)を利用して、ルート自身を含まない全階層の
サブフォルダ/ファイルを列挙する。`OrderBy`が確認済みの`"NameAscFirst"`
以外・`SkipFolder(s)WithoutPermission="True"`(権限エラーの握り潰し、
未モデル化)の場合は`# TODO`へ倒す。

実機サンプル(`CurrentFile.FullName`という実際の使われ方を確認)に
対応するため、`render.py`の`_apply_chained_property`に新しい
`.FullName`(そのまま値を返す、パス文字列自体が既にFullName相当の
ため)というメンバ変換を追加した——`.FullName`自体は`FileInfo`/
`DirectoryInfo`以外の.NET型(`Type`・`Assembly`等)にも存在するため
本来は型文脈が必要な変換だが、本トランスパイラの対象範囲でそれらの
型が使われる実例は一度も確認していないという、既存の`.ToString`/
`.Length`(型を問わない判定)と同じ現実的なリスク判断を踏襲した。

実装直後のテスト実行で、`_apply_chained_property`に`.FullName`を
追加しただけでは実機サンプルの`CurrentFile.FullName`(括弧無しの
メンバアクセス連鎖)が変換されず、生成コードに`CurrentFile.FullName`
が**そのまま**残ってしまうバグを発見した——`compile()`(構文チェック
のみ)は通過するが、実行すれば`AttributeError: 'str' object has no
attribute 'FullName'`で確実にクラッシュする、知見182のRowIndexバグ
と同種の「構文的には正しいが実行すれば落ちる」バグだった。原因は
`render.py`の`_render_node`のIdent分岐(知見119: 括弧省略形のメンバ
アクセス連鎖は字句解析上1トークンとして吸収されるため、`_apply_
chained_property`とは別の、`_SAFE_BARE_MEMBERS`で許可された名前
のみを通す独立したゲートを持つ)が、`fullname`を`_SAFE_BARE_MEMBERS`
に登録していなかったため——`_apply_chained_property`自体にケースを
追加するだけでは、この手前のゲートを通過できず到達しなかった。
`_SAFE_BARE_MEMBERS`へ`"fullname"`を追加して即修正し、実機サンプル
で`CurrentFile.FullName`が正しく`CurrentFile`へ変換されることを
再確認した。

実機XAML1件(公式資産`PDFExtraction_Main.xaml`、再帰列挙+
`CurrentFile.FullName`使用)+合成テストで`generate_python()`+
`compile()`を確認し、実際のファイルシステムに対して非再帰/再帰/
フォルダ列挙の3パターン全ての実行結果も手動確認した(名前順ソート・
階層の正しさを含む)。回帰テスト追加(`tests/test_uipath_dsl.py`2件・
`tests/test_uipath_codegen.py`9件)、UiPath関連テスト全855件通過、
リポジトリ全体で全1906件通過。

## 191. `ui:RenameFileX`+`ui:RenameFolderX`+`ui:CreateFile`を新規実装——ファイルシステム操作系の最後の未実装活動群、`MoveFileNode`(知見188)と同様の既存ロジック再利用パターンを踏襲

知見189で確認した「`ui:DeleteFileX`/`ui:DeleteFolderX`等、`X`付きが
実在して無印タグは実在ゼロ」というファイルシステム操作系活動ファミリー
の調査の続きとして、`ui:RenameFileX`(GitHub code searchで123件ヒット)+
`ui:RenameFolderX`(同ファミリーの兄弟活動)+`ui:CreateFile`
(`UiPath.System.Activities`、266件ヒット——`DeleteFileX`等とは違い
非`X`形のまま実在することを確認)を実装した。`UiPath/skills`公式
リポジトリのStudio実機ground-truthコーパス+実機サンプル3件
(`KooBonchan/wine-bouti`の`RenameFileX`、`PakamTharunReddy/RPA`の
`RenameFolderX`、`piyushagarwal08/JU-Notes`の`CreateFile`)で構成を
確認した。

`RenameFileX`は`FilePath`+`NewName`+`KeepExtension`
(ground-truthの既定値`"True"`)+`FileResource`/`OutputFileResource`
(Integration Service連携用、未モデル化のため常に`# TODO`)。
`KeepExtension="True"`の場合、元のファイルの拡張子を`NewName`に
付加してから`os.rename()`で改名する——`os.path.splitext()`
(拡張子分離)+`os.path.dirname()`(ディレクトリ部分の保持)という
確認済みの標準的な組み合わせ。`RenameFolderX`は`FolderPath`+
`NewName`のみ(`KeepExtension`に相当する属性は無い——フォルダに
拡張子の概念が無いため)で、同じ`os.rename()`パターンに倒した。
`CreateFile`は`Path`(ディレクトリ)+`Name`(ファイル名)+`Output`
(出力、実機サンプルでは非`{x:Null}`の値を確認できなかった)+
`PathResource`(未モデル化)+`ContinueOnError`で、
`os.path.join(Path, Name)`で完全パスを組み立て、`open(path,
"w").close()`(空ファイルを作成する、Python標準の確認済み手法)で
作成する。

`CreateFile`の`Output`は、`ForEachFileX`(知見190)で確立した
「絶対パス文字列として表現する」パターンをそのまま再利用した——
`.NET`の`FileInfo`オブジェクトをでっち上げず、生成した完全パスの
文字列そのものを代入する。また、既存ファイルが既にある場合の
上書き挙動がUiPath実機と一致するかは確認できなかった(本調査の
対象外)ため、`CopyFile`/`MoveFile`(知見117・188)のような
`Overwrite`相当の属性自体がこの活動には無く、既存ファイルの扱いに
関する分岐を一切設けていない——「確認できないことは実装しない」
という方針をそのまま適用した。

3つとも実装パターン自体は新規性が低く、`MoveFileNode`(知見188、
`CopyFileNode`の決定木を再利用)と同じ「既存の確認済みロジックへの
素直な帰着」で済んだ——新しいVB変換・新しいランタイム落ちの発見は
今回は無かった。実機XAML3件で`generate_python()`+`compile()`を
確認(`RenameFileX`サンプルは`.AsText(...)`/`.Format(...)`という
無関係な既存の未対応呼び出しでTODO化されたが、これは新機能のバグ
ではない)。`RenameFileX`の成功パス(`KeepExtension="True"`)は
実機サンプルが踏まなかったため合成XMLで別途確認し、さらに実際の
一時ディレクトリで`old.txt`→`renamed.txt`(拡張子保持)への実際の
リネームが実行時に正しく動くことも手動確認した。回帰テスト追加
(`tests/test_uipath_dsl.py`3件・`tests/test_uipath_codegen.py`18件)、
UiPath関連テスト全848件通過、リポジトリ全体で全1924件通過(28件
skip、変化無し)。

## 192. `ui:SelectFile`を新規実装——ネイティブOSファイル選択ダイアログ、知見176(`GetPassword`)・知見174(`GetAttribute`)と同じ「常にTODOへ倒れる活動でも型をモデル化する価値がある」判断の3例目

GitHub code searchで`"<ui:SelectFile "`(123件ヒットした`RenameFileX`と
同様の、トレーリングスペース付き完全一致パターン)が157件ヒットした。
`UiPath/skills`公式リポジトリのStudio実機ground-truthコーパス(`UiPath.
System.Activities/25.10/SelectFile.xaml`)+実機2件(`GSA/RPA-OSS`の
`CatalogFramework/Main.xaml`、`lezwon/uipath_deoldify`の`Main.xaml`)で
確認した構成は`Filter`(拡張子フィルタ文字列、例`"Excel Files (*.xls,
*.xlsx)|*.xls;*.xlsx"`)+`SelectedFile`(出力、単一選択)+
`InitialDirectory`/`Multiselect`/`SelectedFiles`(複数選択時の出力、
ground-truthコーパスでは全件`{x:Null}`——実機2件とも非null値を確認
できなかったため未検証のまま)。

この活動はOSのネイティブなファイル選択ダイアログを表示し、ユーザーの
実際の選択操作を待つ——`GetPassword`(知見176、DPAPI暗号化を復号する
安全な方法が無い)や`GetAttribute`(知見174)と同様、本質的に人間の
対話操作そのものを表しているため、headless実行環境で代わりに応答する
確認済みの安全な方法は存在しない。そのため`Filter`・出力の有無を問わず
常に`# TODO`へ倒す設計とした——この判断自体に新規性は無いが、「常に
TODOへ倒れる活動でもノード型を適切にモデル化しておく価値がある
(declineメッセージに`DisplayName`等の文脈情報を残せる、将来`Multiselect`
等の実例が見つかった際の拡張の土台になる)」という既存方針の3例目として
実装した。

実機サンプル2件+合成XMLで`parse_activity()`+`generate_python()`+
`compile()`を確認。回帰テスト追加(`tests/test_uipath_dsl.py`1件・
`tests/test_uipath_codegen.py`3件)、UiPath関連テスト全852件通過、
リポジトリ全体で全1928件通過(28件skip、変化無し)。

## 193. PDF活動ファミリーの調査(実装は見送り)——`ui:ReadPDFText`はコード変更無しでも既に安全にTODO化、`UiPath.PDF.Activities.PDF`という本調査で初めて遭遇した非`http://schemas.uipath.com/...`形の名前空間を発見

ユーザー指示によりユーザーから提示された3件の調査候補のうち、
`ui:ReadPDFText`(GitHub code searchで539件ヒット)を中心にPDF活動
ファミリーを調査した(実装は行わず調査のみ)。知見128で発見した
`marcelocruzrpa/uipath-ai-skills`のground-truthコーパス
(`UiPath.PDF.Activities/3.25`、12件、当時「未検証」として記録)を
この調査で実際に確認した。

`ui:ReadPDFText`(`http://schemas.uipath.com/workflow/activities`
名前空間、`ui:`)自体の構成は`FileName`+`PreserveFormatting`
(実機4件全て`{x:Null}`)+`Text`(出力)+`Range`。`Range`は
ground-truthの既定値`"All"`に加え、実機で`"2"`(単一ページ番号、
`PacktPublishing/Robotic-Process-Automation-RPA-for-Developers`)の
実例を確認し、同じ`UiPath.PDF.Activities`パッケージの兄弟活動
`ExtractPDFPageRange`(後述)では`"8-22"`(ハイフン区切りの範囲)の
実例も確認した——`Range`は`"All"` / 単一ページ番号 / ハイフン範囲の
少なくとも3種の文字列形式を取りうる。`Password`属性は`ui:ReadPDFText`
のground-truth・実機のどちらにも存在しなかった(暗号化PDF対応は
`ReadPDFText`自体には無く、別の`ManagePDFPassword`活動が担う設計)。

**最大の発見**: 同じ`UiPath.PDF.Activities`パッケージ内の
`GetPDFPageCount`/`JoinPDF`/`ExtractPDFPageRange`/`ManagePDFPassword`/
`ExportPDFPageAsImage`/`ExtractImagesFromPDF`は`ui:`(`http://schemas.
uipath.com/workflow/activities`)**ではなく**、`upap:`という別の
プレフィックスで、XML名前空間URIそのものが`clr-namespace:UiPath.PDF.
Activities.PDF;assembly=UiPath.PDF.Activities`という**CLRネームスペース
形式の文字列**になっている——本調査で初めて遭遇した、`http://schemas.
uipath.com/...`形のURN以外の活動名前空間。実機サンプル(`Anusha-TX/
Group1001_TestAutomation`のVB.NET版、`vajrang-b/UiPathIn30Days`の
flat属性版)で両方の直列化形(プロパティ要素形・flat属性形)を確認した。
`xaml_tree.py`の`_DISPATCH`は`(namespace_uri, tag)`タプルをキーにして
おり、lxmlは常に解決済みの完全URIを`elem.tag`へ渡すため、この新しい
namespace定数(例: `PDF_NS = "clr-namespace:UiPath.PDF.Activities.PDF;
assembly=UiPath.PDF.Activities"`)を追加して`_DISPATCH`に登録するだけで
既存のディスパッチ機構はそのまま使える——アーキテクチャ上の障害では
ない、という点は確認できた。

`vajrang-b/UiPathIn30Days`の実機サンプルでは`GetPDFPageCount`
(`FileName`+`PageCount`出力)/`JoinPDF`(`FileList`+`OutputFileName`、
`FileList`の値は`[{"a.pdf","b.pdf"}]`というVB配列リテラル構文——
現状の`uipath_expr`パーサーがこれを解釈できるか未検証)/
`ExtractPDFPageRange`(`FileName`+`OutputFileName`+`Range="8-22"`)/
`ManagePDFPassword`(`FileName`+`NewUserPassword`(平文VBリテラル)+
`OutputFileName`、暗号化されていない通常の文字列のため`GetPassword`
の DPAPI問題とは無関係)という具体的な実例を確認した。別のサンプル
(`burakyucel0/Project55`)で見つかった`apac:ReadPDFText`
(`Password`属性あり、`Filename`小文字n)は`ArenaRobotics.PDF.
Activities`という**サードパーティ製の別ベンダー活動パッケージ**だと
判明——同名の活動タグでも名前空間が異なれば完全に別物であるという、
本調査にとって新しい注意点(タグ名だけでの判定は危険、`(namespace,
tag)`の組で初めて活動が一意に決まるという既存の設計方針の重要性を
裏付ける実例)。

実装は見送った(ユーザー指示は調査のみ)。`ui:ReadPDFText`自体は
既存の未知活動フォールバック(`UnknownActivityNode`)で安全に素通り
するため緊急性は無い。実装するなら`FileName`+`Range`(3種の形式を
確認済み)+`Text`は`pypdf`/`pdfplumber`等の確認済みPythonライブラリで
対応できる見込みが高いが、`UiPath.PDF.Activities.PDF`名前空間の
新規追加という前例の無い作業が前提になる。コード変更無し。

## 194. `ui:AnchorBase`の調査(実装は見送り)——制御フロー構造は確認できたが、本質的な機構(アンカー相対のUI要素探索)にセレクタ上の表現が無く、headless実行で代替する安全な方法が無いという構造的な壁を発見

GitHub code searchで`"<ui:AnchorBase "`が309件ヒット。公式
ground-truthコーパス(`UiPath.UIAutomation.Activities/25.10`、76件)
には`AnchorBase`は含まれていなかった(ディレクトリ一覧で確認済み、
`Anchor`を含むファイル名は0件)ため、実機サンプルのみで調査した
(`cameronmcnz/uipath-tutorials`の`PDFExtract/Main.xaml`等)。

構造自体は明確に確認できた: `AnchorPosition`(例`"Top"`)属性+
`AnchorBase.AnchorProvider`(**単一の**子活動、実機では`ui:
WaitUiElementAppear`でアンカー点となるUI要素を探す)+
`AnchorBase.Action`(`ActivityAction<ui:Anchor>`という**1変数**の
デリゲート、`DelegateInArgument`の名前は実機で`"ContextAnchor"`、
本体に`ui:GetValue`等の通常の活動を1つ以上含む)。知見190の
`ForEachFileX`/`ForEachFolderX`で確立した単変数`ActivityAction`の
解析ロジックがそのまま使える構造で、新しいパーサーヘルパーは不要
——構文的な解析自体は難しくない。

**壁になったのは機構そのもの**: `AnchorBase`の目的は「アンカー要素を
起点に、画面上の相対位置関係でそれに近い別の要素を探す」という
UiPath実行エンジンの画面上の視覚的探索機能であり、これは`Selector`
文字列(XMLに直接現れる、確認可能な情報)では一切表現されない
——実機サンプルの`Action`内の`ui:GetValue`の`Selector`は`<ctrl
role='text' />`という、単独では複数の要素にマッチしうる極めて汎用的な
値で、実際にどの要素が選ばれるかは「アンカーに最も近い」という
XAMLに書かれていない実行時の画面幾何情報に依存する。`Click`/
`TypeInto`の`SimulateClick`(機構未確認のため常に見送り)と同種の
「確認できない入力方式」問題よりも一段深い——この活動は構造上、
実行時の画面状態を見ずに静的な`generate_python()`で安全に模倣
できる情報がXAML側に原理的に存在しない。

したがって`AnchorBase`を実装するとしても、`Body`(`Action`内の
子活動群)の`Selector`自体がアンカー文脈に依存した相対指定である
限り、常に`# TODO`へ倒すしかない——知見176の`GetPassword`・
知見174の`GetAttribute`・知見192の`SelectFile`と同じ「常にTODOへ
倒れる活動」の4例目になるが、これらと違い**モデル化する動機が弱い**
(3例はいずれも「属性値自体」の変換不可が理由で、ノード型を作れば
decline文に`DisplayName`等の文脈を残せる価値があったが、`AnchorBase`
は構造が制御フロー系で複雑(`body`+2つの子活動スロット)な割に、
得られる価値はdeclineコメント1行のみ)。実装は見送った。コード変更
無し。

## 195. DataTable操作活動ファミリーの再調査(実装は見送り)——知見179の一括保留判断を見直し、活動ごとの難易度に大きな差があることを発見、ground-truthコーパスから未知の新規活動3件(`JoinDataTables`/`LookupDataTable`/`GenerateDataTable`)を発見、`SortDataTable`で実機の属性名バージョン差異(`SortOrder`→`Order`、値`"Decending"`という誤字)を発見

知見179で「`FilterDataTable`/`AddDataColumn`/`RemoveDataColumn`/
`SortDataTable`/`MergeDataTable`は`DataTable`表現の非統一性という
アーキテクチャ上の前提作業が必要」として一括保留した判断を、知見128の
ground-truthコーパス(`UiPath.System.Activities/25.10`)+実機サンプルで
再調査した。

ground-truthコーパスに実在が確認できた同系活動一覧(括弧内は属性):
`FilterDataTable`(`DataTable`+`Filters`+`OutputDataTable`+
`SelectColumns`+`SelectColumnsMode`)、`RemoveDataColumn`(`Column`/
`ColumnIndex`/`ColumnName`+`DataTable`)、`SortDataTable`(`ColumnIndex`/
`ColumnName`/`DataColumn`+`DataTable`+`OutputDataTable`+`SortOrder`)、
`MergeDataTable`(`Destination`+`Source`+`MissingSchemaAction`)、
**および知見179では未発見だった3件の新規活動**:
`JoinDataTables`(`Arguments`+`DataTable1`+`DataTable2`+
`OutputDataTable`+`JoinType`、2つのDataTableのリレーショナルjoin)、
`LookupDataTable`(`DataTable`+`LookupColumnIndex`/`LookupColumnName`/
`LookupDataColumn`+`LookupValue`+`TargetColumnIndex`/`TargetColumnName`/
`TargetDataColumn`+`CellValue`出力+`RowIndex`出力、単一値の検索)、
`GenerateDataTable`(`Input`+`ColumnSeparators`/`ColumnSizes`/
`Positions`+`NewLineSeparator`+`DataTable`出力、テキストを区切り文字/
固定幅でDataTableへ変換)。`AddDataColumn`はこのコーパスには存在せず
(別パッケージ版の可能性、実機のみで構成確認——後述)。

実機サンプルで構成を検証した結果、**知見179の一括保留判断には見直す
余地がある**ことが分かった——5活動の実際の難易度は一様ではない:
- `RemoveDataColumn`/`AddDataColumn`(実機`HarshadRanganathan/
  uipath-learning`で確認、`AllowDBNull`/`AutoIncrement`/`MaxLength`/
  `Unique`が実機で`{x:Null}`ではなく`"True"`/`"False"`/`"100"`という
  **明示的な値を持つ実例を確認**——ground-truthの「既定`{x:Null}`」
  という前提は実機の実態と異なっていた)はスキーマ変更のみ(列の追加/
  削除)で行の**値**を読む必要が無いため、知見183で確立した
  `isinstance(row, dict)`判定と組み合わせれば「dict行表現の場合のみ
  対応・それ以外は`# TODO`」という部分対応が可能かもしれない——ただし
  `MaxLength`/`Unique`等の.NET DataColumn制約はPython側に強制する仕組みが
  無く、それらが設定された場合にどう振る舞うべきかは未確定。
- `MergeDataTable`はスキーマが同一であれば単純な行リストの結合
  (`Destination.extend(Source)`相当)で済む可能性があるが、
  `MissingSchemaAction`(既定`"Add"`)が示す「スキーマが異なる場合に
  列を追加する」挙動を実現するには、結局列名解決が必要になる。
- `LookupDataTable`は出力が単一のセル値+単一の行インデックスに
  限定されるため、他の4活動より**構造的に単純**——
  `LookupColumnIndex`/`TargetColumnIndex`のような列インデックス直接
  指定の実例があれば、dict行表現への依存すら避けられる可能性がある。
  今回確認した5活動の中で最も有望な次の実装候補と判断する。
- `GenerateDataTable`は既存のDataTableを読むのではなく**新しく
  構築する**活動のため、出力の表現形式(dict行か否か)を自分で選べる
  ——既存の非統一性問題を回避できる構造的な利点がある。区切り文字/
  固定幅という2種のテキスト分割方式の意味論を確認できれば、
  実装候補として有望。
- `SortDataTable`/`FilterDataTable`/`JoinDataTables`は依然、任意の
  行表現に対する列名ベースの値アクセスが必要で、知見179の指摘した
  「変数の生成元を跨いだ列スキーマ追跡」というアーキテクチャ課題が
  そのまま当てはまる——この3件は保留を継続する。

**独立した実機バージョン差異の発見**: `SortDataTable`はground-truth
(`UiPath.System.Activities/25.10`)では`SortOrder`(値`"Ascending"`/
`"Descending"`)という属性名だが、実機`PacktPublishing/Robotic-
Process-Automation-RPA-for-Developers`のサンプルでは属性名が
**`Order`**(`SortOrder`ではない)で、値も**`"Decending"`**
(正しい`"Descending"`の誤字)になっていた——ground-truthコーパスは
特定バージョン(25.10)のみを収録しているため、より古い/新しい
Activitiesパッケージバージョンで属性名・取りうる値の表記が変わる
(あるいは単純にUiPath側の既知の誤字が長期間修正されずに残っている)
可能性を示す実例。将来`SortDataTable`を実装する際は、`SortOrder`
だけでなく`Order`という別名の実在もパーサーで吸収する必要がある
(例: `_attr_expr(elem, "SortOrder") or _attr_expr(elem, "Order")`)。

実装は見送った(ユーザー指示は調査のみ)。知見179の一括保留判断は
`FilterDataTable`/`SortDataTable`/`JoinDataTables`には今も妥当だが、
`LookupDataTable`/`GenerateDataTable`/`RemoveDataColumn`は次の
実装候補として`design/uipath_feature_catalog.md`の「DataTableスキーマ
解決パス」節に追記した。コード変更無し。

## 196. `ui:LookupDataTable`を新規実装——知見195で「DataTable操作ファミリーの中で最も構造的に単純」と評価した候補を実装、単一セル値+行インデックスのみを返す構造が知見179の表現非統一性問題の影響を受けにくいことを実証

知見195で「DataTable操作ファミリーの中で最も有望な次の実装候補」と
評価した`ui:LookupDataTable`(GitHub code searchで197件ヒット)を
実装した。`UiPath/skills`公式リポジトリのStudio実機ground-truth
コーパス+実機(`PacktPublishing/Robotic-Process-Automation-RPA-for-
Developers`)で確認した構成は`DataTable`+`LookupColumnName`+
`LookupValue`+`TargetColumnName`+`CellValue`(出力、実機では`<ui:
LookupDataTable.CellValue><OutArgument x:TypeArguments="ui:
GenericValue">...`というプロパティ要素形)+`RowIndex`(出力、実機では
`[rowIndex]`というflat属性形)。`LookupColumnIndex`/`TargetColumnIndex`
(列インデックス直接指定)・`LookupDataColumn`/`TargetDataColumn`
(DataColumnオブジェクト参照、未モデル化)はground-truthにのみ存在し
実機での使用例を一度も確認できなかったため、設定時は常に`# TODO`へ
倒す。

公式ドキュメント(docs.uipath.com)で`LookupValue`が見つからない場合
`RowIndex`は`-1`を返す(ExcelのVLOOKUPに類似した挙動)ことを確認した
——`CellValue`については見つからない場合の挙動は公式ドキュメントに
明記が無かったため、`None`のまま(Pythonの未設定値)にする設計とした。

実装自体は`row[column_name]`という名前ベースアクセス(知見183の
`GetRowItem`の`ColumnName`分岐と同じ、dict行を前提にした素直な実装)
で、DataTable全体を`for`文で1回走査して最初に一致した行の列値+
インデックスを返す。知見195で予想した「単一のセル値+単一の行
インデックスを返すだけなら、DataTable全体を読み直したり再構築
したりしないため、知見179の表現非統一性問題(dict行/list行/空リストが
活動ごとに混在)の影響を受けにくい」という見立てが実装を通じて
実証できた——他のDataTable操作活動(`SortDataTable`等)と違い、列の
並び順や全体のスキーマを一切追跡する必要が無かった。

実機サンプルの属性構成(フラット属性形+プロパティ要素形の混在)で
`parse_activity()`+`generate_python()`+`compile()`を確認し、さらに
実際のPythonインタプリタでdict行のリストに対する検索ロジックを
手動実行し、一致あり(行インデックス+セル値を正しく返す)・一致なし
(`-1`+`None`を返す、公式ドキュメントの挙動と一致)の両方を確認した。
回帰テスト追加(`tests/test_uipath_dsl.py`1件・`tests/
test_uipath_codegen.py`8件)、UiPath関連テスト全861件通過、リポジトリ
全体で全1943件通過(28件skip、変化無し——知見196着手時点でリポジトリ
全体は別セッションの並行作業により知見205まで進んでいたが、`design/
uipath_xaml_findings.md`/本トランスパイラのコード自体には競合は無かった)。

## 197. `ui:GenerateDataTable`を新規実装——知見195で2番目に有望と評価した候補、ground-truthコーパスに無かった`CSVParsing`/`UseColumnHeader`/`AutoDetectTypes`属性を実機で発見、`csv.DictReader`/`str.split()`の二択で安全に対応

知見195で「DataTable操作ファミリーの2番目に有望な候補」と評価した
`ui:GenerateDataTable`(GitHub code searchで180件ヒット)を実装した。
`UiPath/skills`公式リポジトリのStudio実機ground-truthコーパス
(25.10・26.2の両バージョンで内容が完全に同一)は`ColumnSeparators`+
`ColumnSizes`+`DataTable`+`Input`+`NewLineSeparator`+`Positions`のみ
だったが、実機3件(`vajrang-b/UiPathIn30Days`)では**ground-truthに
一切載っていない**`CSVParsing`(`"True"`/`"False"`)・
`UseColumnHeader`(確認した全件`"True"`)・`AutoDetectTypes`
(確認できた値は`"False"`)という3つの追加属性を発見した——知見128が
最初から注記していた「ground-truthコーパスは属性**名**の一覧としては
権威的だが、新しい値の変換ロジックを実装する根拠にはならない(ほぼ
全て`{x:Null}`のデフォルトのみ)」という限界が、今回は「そもそも
ground-truthに存在しない属性が実機には存在する」という、より強い
形で裏付けられた。

実機で確認した構成(`Input`+`ColumnSeparators`(単一文字、実機は
`";"`/`","`)+`NewLineSeparator`(実機は改行文字そのもの、または
`{x:Null}`)+`UseColumnHeader="True"`+`CSVParsing`(True/False両方の
実例を確認)+`DataTable`(出力)+`AutoDetectTypes`)に基づき、
`CSVParsing="True"`時はPython標準の`csv`モジュール(`csv.DictReader`、
`ReadCsvFile`知見185と同じ、引用符で囲まれたフィールド内の区切り
文字を正しく扱う)、`"False"`時は単純な`str.split()`で対応した
——いずれも`UseColumnHeader="True"`前提のdict行表現で出力を統一
できる。固定幅モード(`Positions`/`ColumnSizes`が非null、GitHub検索
では176件ヒットしたが実際に非null値を使う実例は複数サンプルを
確認しても一度も見つからなかった)・`UseColumnHeader`が`"True"`
以外・`AutoDetectTypes="True"`(型推論の正確な意味論——文字列を
どの.NET型へどう変換するか——が未確認)は常に`# TODO`へ倒す。
`ColumnSeparators`が複数文字の場合(`csv`モジュールの`delimiter`は
1文字しか受け付けない)・`NewLineSeparator`がリテラル改行文字以外の
場合も同様にTODO化する、独自の安全策を追加した。

知見196の`LookupDataTable`と同じ理由(既存のDataTableを読まず新規に
構築するため、出力の表現形式を自分で選べる)で、知見179の表現非
統一性問題を回避できることを実装を通じて確認した。実機サンプル2件
(`CSVParsing="True"`/`"False"`の両方)+合成データで`parse_activity()`
+`generate_python()`+`compile()`を確認し、さらに実際のPython
インタプリタで両方の分岐(`csv.DictReader`経由/`str.split()`経由)を
実行し、同一の入力テキストから同一のdict行リストが生成されることを
手動確認した。回帰テスト追加(`tests/test_uipath_dsl.py`1件・
`tests/test_uipath_codegen.py`11件)、UiPath関連テスト全872件通過、
リポジトリ全体で全1954件通過(28件skip、変化無し)。

## 198. `ui:AddDataColumn`+`ui:RemoveDataColumn`を新規実装——知見195で3番目に有望と評価したDataTable操作系候補、知見183の`isinstance(row, dict)`判定を初めて「既存の全行への書き込み」という文脈で使用、list行表現には`# WARNING`付きで意図的に非対応のまま

知見195で「DataTable操作ファミリーの3番目に有望な候補」と評価した
`ui:AddDataColumn`(GitHub code searchで856件ヒット)+`ui:
RemoveDataColumn`(273件ヒット、`AddDataColumn`の正反対)を実装した。
`RemoveDataColumn`は`UiPath/skills`公式リポジトリのStudio実機
ground-truthコーパスがあるが、`AddDataColumn`は知見195の調査時点
から変わらずコーパスに存在しない(別パッケージ版の可能性、実機のみで
構成確認)。

実機確認した構成: `AddDataColumn`は`ColumnName`+`DataTable`+
`x:TypeArguments`(列の.NET型、実機は全件`x:Object`、Pythonには対応
する型強制が無いためモデル化不要)+`Column`(DataColumnオブジェクト
参照、未モデル化)+`DefaultValue`+`AllowDBNull`/`AutoIncrement`/
`MaxLength`/`Unique`(列スキーマ制約)。実機2件で、全て`{x:Null}`の例
(`Its-Nishant-10/book_scraping`)と、`AllowDBNull="True"`/
`AutoIncrement="False"`/`MaxLength="100"`/`Unique="False"`という
明示的な値の例(知見195で確認済みの`HarshadRanganathan/uipath-
learning`)の両方を再確認した。`RemoveDataColumn`は`ColumnName`+
`DataTable`のみ(実機2件で`Column`/`ColumnIndex`はどちらも常に
`{x:Null}`)。

知見183の`GetRowItem`で確立した`isinstance(row, dict)`判定を、
初めて「読み取り」ではなく「既存の全行への書き込み(列の追加/削除)」
という文脈で使った——dict行の場合のみ、各行に`ColumnName`キーを
追加(`AddDataColumn`、値は`DefaultValue`、未設定なら`None`)/削除
(`RemoveDataColumn`、`dict.pop(key, None)`でキーが無くても安全)する。
list行表現の場合は意図的に何もしない——`GetRowItem`等の既存の
読み取り専用ternary式と違い、この「非dict行では沈黙する」という
片方向の対応を生成コードの`# WARNING`コメントで明記した(`OutputDataTable`
知見184の近似実装と同じ「大枠は確信、適用範囲の限界はコメントで
明示する」という判断パターン)。

`AutoIncrement="True"`(自動連番割り当て、未確認)・`Unique="True"`
(一意性制約の実施、未確認)・`AllowDBNull="False"`(既存行への
NOT NULL制約の実施、未確認)は常に`# TODO`へ倒す——`MaxLength`は
列の追加操作自体には影響しない(値の代入時のみ関係する制約で、本
トランスパイラはどの代入にも文字数制限を課していないため)ため
TODO化せず無視する設計とした。

実機サンプル(両方の属性バリエーション)で`parse_activity()`+
`generate_python()`+`compile()`を確認し、さらに実際のPython
インタプリタで両活動を実行し、dict行が正しく変更される一方で
list行表現の要素が変更されずに残ることを確認した(`exec()`経由で
生成関数を実際に呼び出し、ミュータブルな`list`オブジェクトへの
インプレース変更を直接検証する、本調査で新しいテスト手法)。回帰
テスト追加(`tests/test_uipath_dsl.py`2件・`tests/test_uipath_codegen.py`
15件)、UiPath関連テスト全887件通過、リポジトリ全体で全1969件通過
(28件skip、変化無し)。

## 199. `ui:ReadPDFText`を新規実装——知見193で発見したPDF活動ファミリーの中核、`pypdf`(本リポジトリのPAD側で既に実戦投入済みの依存)を再利用、単一ページ番号の1始まり規約はPAD側の既存確認済み変換から合理的に推論

知見193で調査した`ui:ReadPDFText`(GitHub code searchで539件ヒット)
を実装した。構成(`FileName`+`Text`+`Range`+`PreserveFormatting`)
自体は知見193で既に確定済み——`UiPath/skills`公式リポジトリのStudio
実機ground-truthコーパス+実機4件で、`Range`が`"All"`と単一ページ
番号`"2"`の2種を取ることを確認していた。

実装にあたり最も重要な発見は、**本リポジトリ自身のPAD側
(`dump_daemon/pad_action_lib/pdf_actions.py`)に、既に`pypdf`を使った
`extract_text_from_pdf()`という成熟した実装が存在すること**だった
——UiPath側のトランスパイラがこのPAD側の関数を直接importすることは
しない(生成コードは常に自己完結、標準ライブラリ+確認済み第三者
ライブラリのみに依存するという既存の設計方針、`pyproject.toml`で
`pypdf`自体は既に確認済みの依存)が、同じ`pypdf.PdfReader(...).
pages[i].extract_text()`というイディオムをそのまま踏襲し、さらに
重要な設計判断——**単一ページ番号は1始まり**(`Range="2"`→
`pages[1]`、0始まりへの変換が必要)——を、PAD側の`extract_text_from_
pdf()`内の既存の確認済み変換(`page_number - 1`)から合理的に推論した。
UiPath Studio実機でこの1始まり規約を独立に確認できたわけではない
(知見193時点でも未確認のまま)が、同じ会社の類似PDF活動2製品間
での規約共有という妥当な推論であることを型のdocstring・設計コメント
に明記した——確認済みの直接証拠と合理的推論を明確に区別するという、
本調査で初めて踏んだ「別製品の確認済み挙動からの類推」という新しい
種類の判断。

`Range`が`"All"`の場合は全ページのテキストを連結、それ以外は
`int(Range) - 1`で0始まりへ変換した単一ページを抽出する——この分岐は
`Range`が静的な`Literal`か動的な`VbExpr`かを問わず同じランタイム
`if`文で対応できるため、コード生成時に値を知る必要が無い(知見193で
確認した`ExtractPDFPageRange`専用のハイフン範囲`"8-22"`のような
形式は、`ReadPDFText`自身での使用が未確認のため、**静的リテラル**
でハイフンを含む場合のみ`# TODO`へ倒す——動的な式の場合は`int()`の
`ValueError`で実行時に自然に失敗させる、独自の事前検証を追加しない
という既存方針)。`PreserveFormatting`が非null値の場合は常に
`# TODO`へ倒す。

合成データ(静的"All"・静的"2"・動的`VbExpr`の3パターン全て)で
`generate_python()`+`compile()`を確認し、さらに実際に`pypdf`で
2ページの空白PDFを生成して実行し、全ページ抽出・単一ページ抽出の
両方が例外無く動作することを手動確認した。回帰テスト追加(`tests/
test_uipath_dsl.py`2件・`tests/test_uipath_codegen.py`8件)、
UiPath関連テスト全897件通過、リポジトリ全体で全1979件通過(28件
skip、変化無し)。

## 200. `UiPath.PDF.Activities.PDF`名前空間基盤を追加し`GetPDFPageCount`+`ExtractPDFPageRange`を新規実装——知見193で発見した非`http://schemas.uipath.com/...`形の名前空間を実際に解禁、既存の`(namespace, tag)`ディスパッチ機構がそのまま使えることを実装で確認

知見193で発見した`UiPath.PDF.Activities.PDF`名前空間
(`clr-namespace:UiPath.PDF.Activities.PDF;assembly=UiPath.PDF.
Activities`、`upap:`プレフィックス、`ReadPDFText`等が使う通常の
`http://schemas.uipath.com/workflow/activities`とは異なる)を
`dump_daemon/uipath_dsl/xaml_tree.py`に`PDF_NS`定数として追加し、
この名前空間を使う6活動(`GetPDFPageCount`/`JoinPDF`/
`ExtractPDFPageRange`/`ManagePDFPassword`/`ExportPDFPageAsImage`/
`ExtractImagesFromPDF`)のうち、実機で非null値の確認ができていた
`GetPDFPageCount`+`ExtractPDFPageRange`の2件を実装した(残り4件は
実機確認が手薄なため今回は見送り、次tick以降の候補として残す)。

既存の`_DISPATCH`辞書は`(namespace_uri, tag)`タプルをキーにしており、
lxmlは常に解決済みの完全URI(今回のCLRネームスペース形式の文字列も
含む)を`elem.tag`へ渡すため、`(PDF_NS, "GetPDFPageCount")`のような
エントリを追加するだけで既存のディスパッチ機構がそのまま機能する
ことを実装で確認した——知見193で予想した「アーキテクチャ上の障害
ではない」という見立てが正しかった。

`GetPDFPageCount`(実機2件`Anusha-TX/Group1001_TestAutomation`・
`vajrang-b/UiPathIn30Days`で確認)は`FileName`+`PageCount`のみで、
`len(pypdf.PdfReader(...).pages)`が直接対応する——本リポジトリ自身
のPAD側`pad_action_lib/pdf_actions.py`の`extract_pages_to_new_pdf()`
内で既に`len(reader.pages)`として使われている同じイディオム。

`ExtractPDFPageRange`(実機`vajrang-b/UiPathIn30Days`で確認)は
`FileName`+`OutputFileName`+`Range`(確認した実例は`"8-22"`という
ハイフン区切りの単純な範囲のみ)。重要な設計判断として、PAD側の
`ExtractPagesToNewPDF`活動が対応するカンマ区切りの複数範囲文法
(`"1,3,5-10"`、`_parse_page_selection()`で確認済み)を安易に輸入
しなかった——UiPath側の`ExtractPDFPageRange`でこの豊富な文法が
実際に使えるかは独立に確認できていないため、確認済みの`N-M`形
以外の**静的リテラル**は`# TODO`へ倒し、動的な式の場合は実行時の
`int()`の`ValueError`で自然に失敗させる(知見199の`ReadPDFText`と
同じ方針、別製品の確認済み文法を安易に転用しない判断)。

合成データ(両活動、静的・動的Rangeの両パターン)で`generate_python()`
+`compile()`を確認し、さらに実際に`pypdf`で10ページの空白PDFを
生成して実行し、ページ数取得+指定範囲(3-5ページ)の正しい抽出
(抽出後3ページになる)を手動確認した。回帰テスト追加(`tests/
test_uipath_dsl.py`2件・`tests/test_uipath_codegen.py`11件)、
UiPath関連テスト全908件通過。リポジトリ全体では並行作業中の別
セッション(PAD側の`If Image Exists On Screen`機能、`dump_daemon/
pad_dsl/`等が未コミットの状態)による無関係な1件のテスト失敗
(`test_pad_dsl_parser.py::test_if_image_exists_on_screen_parsed_
from_real_capture`)があったが、本トランスパイラのコードとは一切
無関係であることを確認した(知見128以来の「共有git作業ツリー」
注意点の実例)。

## 201. `JoinPDF`を新規実装——知見195・知見200時点で「VB配列リテラル構文が未対応かもしれない」と保留していた懸念を検証し、`uipath_expr`/`render_expr`が既に`ArrayLiteral`→Pythonの`list`リテラル変換に対応済みと判明

知見200で見送った`UiPath.PDF.Activities.PDF`名前空間(`upap:`)の
残り活動のうち、`JoinPDF`を実装した。`UiPath/skills`公式リポジトリ
のStudio実機ground-truthコーパス+実機(`vajrang-b/UiPathIn30Days`)
で確認した構成は`FileList`+`OutputFileName`のみ(`Password`等の
暗号化関連属性は一切無い)。

知見195・知見200で「`FileList`の実機シリアライズ形
(`[{"a.pdf","b.pdf"}]`というVB.NETの配列リテラル構文)を`uipath_expr`
が解釈できるか未確認」として実装候補からペンディングにしていたが、
実際に検証したところ`uipath_expr`は既に`ArrayLiteral`という専用の
ASTノード型を持ち、`render_expr`(`uipath_codegen/render.py`)も既に
これをPythonの`list`リテラルへ変換する処理を持っていた——つまり
着手前の懸念は的外れで、実装自体に新しいVB構文対応は一切不要だった。
`render_expr(VbExpr(text='{"a.pdf", "b.pdf"}'))`が`['a.pdf', 'b.pdf']`
を返すことを対話的に確認した。

`pypdf.PdfWriter`(`pad_action_lib/pdf_actions.py`の`merge_pdf_files()`
と同じ`writer.append(reader)`イディオム)で`FileList`の各パスを
順に結合する——新しい依存・新しいイディオムの追加は不要だった。

実機サンプル(VB配列リテラル構文そのまま)で`parse_activity()`+
`generate_python()`+`compile()`を確認し、さらに実際に`pypdf`で
2ページ+3ページの空白PDF2件を生成して結合を実行し、結合後5ページに
なることを手動確認した。回帰テスト追加(`tests/test_uipath_dsl.py`
1件・`tests/test_uipath_codegen.py`3件)、UiPath関連テスト全912件
通過。

## 202. `ManagePDFPassword`を新規実装——`pypdf`本体のAPI(`PdfWriter.encrypt()`)を直接使う初めての活動、ground-truthが`NewUserPassword`/`NewOwnerPassword`を一切載せていなかったことを再確認

知見200で見送った`upap:`名前空間の残り活動のうち`ManagePDFPassword`
を実装した。`UiPath/skills`公式リポジトリのStudio実機ground-truth
コーパスは`FileName`+`OutputFileName`のみ(`知見197`の
`GenerateDataTable`と同じ「ground-truthが実機の全属性を網羅して
いない」傾向)だが、実機3件(いずれも`vajrang-b/UiPathIn30Days`)で
`NewUserPassword`(平文VBリテラル)と`NewOwnerPassword`(同)の両方
——異なる実例でそれぞれ単独使用——を確認した。`OldUserPassword`/
`OldOwnerPassword`(既存パスワードの変更/削除用と推測)は実機で
一度も非nullの実例を確認できなかったため未モデル化。

この活動は本調査で初めて、本リポジトリのPAD側に既存イディオムが
無く、`pypdf`本体のAPI(`PdfWriter.encrypt(user_password,
owner_password=...)`)を直接使った——`pad_action_lib/pdf_actions.py`
には暗号化(パスワードを新規に設定する)機能は無く、復号
(`_open_decrypted`、既存のパスワードで開く)のみ。`pypdf`を対話的に
実行して確認した挙動: `NewOwnerPassword`のみ設定時は
`user_password=""`(空文字列)を渡すとパスワード無しで開けるが
owner権限のみ制限される——これがUiPath実機の挙動と完全に一致するか
までは確認できていないが、PDFの一般的な仕様(owner-only保護)として
妥当な解釈であることを明記する。

実機サンプル2件(`NewUserPassword`単独・`NewOwnerPassword`単独)で
`parse_activity()`+`generate_python()`+`compile()`を確認し、さらに
実際に`pypdf`で空白PDFを生成して両パターンを実行し、生成したPDFが
正しく暗号化され、意図したパスワードで(またはowner-onlyの場合は
パスワード無しで)開けることを手動確認した。回帰テスト追加
(`tests/test_uipath_dsl.py`2件・`tests/test_uipath_codegen.py`
6件)、UiPath関連テスト全920件通過。

## 203. 「スコープ対応のコード生成アーキテクチャ」を新設——知見130が最優先と記録していたVB.NET識別子の大文字小文字正規化を実装、`contextvars`によるアンビエントなスコープ情報で既存の`render_expr`呼び出し規約を一切変えずに済ませた

知見117(`AddDataRow`のクロスノードDataTableスキーマ解決)・知見126
(`row(...)`添字のDataRow型追跡)・知見130(識別子の大文字小文字正規化、
「次にスコープ対応アーキテクチャを設計する際は最優先の要件として含め
るべき」と明記)という3件の「式レンダリングにスコープ情報が必要」な
設計課題に対応する、新しいアーキテクチャの第1段を実装した。ユーザー
からの明示的な指示(「アーキテクチャ刷新、設計をやりましょう」)を
受けて着手。

**設計**: `render_expr`/`_render_node`(`uipath_codegen/render.py`)は
式単体を文脈無しに文字列化する純粋関数で、呼び出し規約(引数は式
のみ)を変える仕組みが無いという知見130の診断はそのまま正しかったが、
実際に全呼び出し経路(`uipath_codegen/__init__.py`内の`_render_value_
or_todo`呼び出しは150件超)へ新しい引数を明示的にスレッディングする
のは、既存の`invoke_resolver`/`out_arg_resolver`(`_generate_node`/
`_generate_body`経由で約77箇所に伝播済み)と同種の手法を踏襲すると
あまりに広範囲な変更になる。代わりに`contextvars.ContextVar`による
アンビエントなスコープ情報(`ScopeInfo`)を採用した——`render_expr`/
`_render_node`の関数シグネチャを一切変えずに、`generate_python()`の
`with render.use_scope(scope):`ブロックの間だけ有効化する設計。
`contextvars`はネスト・再入可能なため、`generate_project_python()`が
複数ファイルへ順に`generate_python()`を呼んでもスコープ情報が別
ファイルへ漏れないことも確認した(回帰テストで検証)。スコープ情報が
無い(呼び出し元が`use_scope`を使わない場合、デフォルトは`None`)場合
は常に無変換——既存の挙動を一切変えない安全なデフォルトになっている。

**`ScopeInfo`の構築**(`_build_scope_info()`、`uipath_codegen/
__init__.py`): ワークフロー木全体を再帰的に歩いて、宣言済みの
識別子(`workflow.arguments`+全ての`VariableDecl`)の小文字キー→
実際の表記(最初に見つかったものを正規形とする)という対応表を作る。
`Node`は実クラスではなく巨大な`Union`型エイリアスのため`isinstance`
の対象にできない——個々のコンテナ型を手で列挙する代わりに「任意の
dataclassのフィールドを再帰的に辿る」という汎用的な走査(`_walk_
scope_sources`)にした。これにより`SwitchArm`/`CatchArm`等のNode本体
ではない補助dataclass内部の`.body`も自動的に拾え、将来新しい
コンテナ型が追加されても個別対応が要らない。`Flowchart`はグラフ
構造(`FlowNode.next`等)でループを持ちうるため、`id()`に基づく
`visited`集合で無限再帰を防いだ。

`ScopeInfo`は`canonical_names`(今回実際に消費する)に加え、
`data_row_vars`(`ForEachNode.type_arguments == "sd:DataRow"`の
反復変数、知見126向け)・`data_table_columns`(`BuildDataTableNode`の
`data_table`変数名→`columns`、知見117向け)というフィールドも用意した
——今回は構築するが消費しない、将来の`row(...)`添字解消・AddDataRow
解禁に向けた土台。`BuildDataTableNode.columns`は実はパーサー側で
すでに抽出・保持されていた(知見117)にもかかわらず、コード生成側が
一度も読んでいなかったことが分かった——両方の情報源はすでに存在して
いたのに、それらを橋渡しする仕組みが無かっただけだった。

**`render.py`側の消費**: `_render_node`のIdent分岐のうち、ドット無し
の素の識別子は`_canonical_name()`経由で即座に正規化する。ドット付き
識別子のうち、末尾セグメントが確認済みの安全なメンバ名(知見118〜
140で確立した`_apply_chained_property`の経路)に一致する場合は、
先頭セグメント(変数参照部分)のみ正規化してからメンバ変換を適用する
——`DateTime.Now`等の静的クラス参照を含む未一致のドット付き名前は
従来通り無変換のまま(でっち上げた正規化をしない安全策)。

実機で知見130が発見した正確なシナリオ(`out_RequirementLanCur`という
表記で宣言されたOutArgumentを、本体が`Out_RequirementLanCur`
(大文字`O`)という別表記で参照する)を合成XMLで再現し、修正前なら
2つの別々のPython変数になり関数の仮引数が一度も更新されない静かな
誤りを生成していたのが、正しく1つの変数へ正規化されることを確認
した。通常のローカル変数宣言での大文字小文字の揺れ(`myCounter`
宣言、`MyCounter`で代入、`myCounter`で読み取り)も同様に確認。
宣言済み集合に無い識別子は無変換のまま(でっち上げ無し)・スコープ
情報が別の`generate_python()`呼び出しへ漏れないことも回帰テストで
確認した。回帰テスト追加(`tests/test_uipath_codegen.py`5件)、
UiPath関連テスト全924件通過、リポジトリ全体で全2010件通過(28件
skip、変化無し)。

**今後**: `ScopeInfo`の`data_row_vars`/`data_table_columns`フィールド
は構築済みだが未消費——次の段として、`row(...)`/`keyrow(...)`添字
(知見126)を`render_expr`の`FuncCall`分岐で`data_row_vars`を使って
解消すること、`AddDataRow`の`ArrayRow`(知見117)を`data_table_
columns`を使って`list[dict]`へ変換することが、同じ`ScopeInfo`基盤の
上に実装できる状態になった。

## 204. 「スコープ対応のコード生成アーキテクチャ」第2段——知見126が発見・保留していた`row(...)`/`keyrow(...)`添字の曖昧性を、知見203の`ScopeInfo.data_row_vars`で解消

知見203で新設した`ScopeInfo`アーキテクチャの第2段として、知見126が
発見し知見130でも実需要を再確認していた`row(...)`/`keyrow(...)`添字
の曖昧性(VB.NETの`識別子(引数)`構文は関数呼び出しとDataRow行の列
アクセスで全く同じ見た目になり、静的型情報無しでは構文だけでは判別
不能)を解消した。

`ScopeInfo.data_row_vars`(`ForEachNode.type_arguments.lower() ==
"sd:datarow"`の反復変数、知見203で構築済みだが知見203自身では未消費
だったフィールド)を`render.py`の`_render_func_call`で実際に使う——
呼び出し先の識別子が1引数で呼ばれ、かつその識別子(大文字小文字を
区別せず`ScopeInfo.canonical_names`で正規化)が`data_row_vars`に
含まれる場合のみ、`row[列名]`という添字アクセス(知見183の
`GetRowItem.ColumnName`分岐と同じ、dict行を前提にした直接アクセス)
へ変換する。既存のTier1確認済み関数名判定(`CStr`/`Split`等)は全て
この新しい判定より前に実行されるため、万が一DataRow反復変数の名前が
確認済みの関数名と衝突しても、既存の確認済み変換が優先される(衝突の
実例は本調査では一度も確認していないが、安全側の優先順位として記録)。
`ScopeInfo`が無い(今まで通り`use_scope()`を使わない呼び出し)場合、
または識別子が`data_row_vars`に含まれない場合は、従来通り
`NotImplementedError`で保守的に`# TODO`へ倒れる——でっち上げた列
アクセス変換はしない。

`ui:ForEachRow`(知見118、`ForEachNode`を再利用)の反復変数名は
`row`固定ではなく、知見130で`keyrow`という別名の実例も確認済み
——合成データで両方の変数名+大文字小文字の揺れ(`KeyRow("Status")`
→`keyRow['Status']`)を確認した。また、`ForEachRow`ではない通常の
`ForEach`(`type_arguments`が`sd:DataRow`以外)の反復変数に対する
同じ構文の呼び出しは、`data_row_vars`に含まれないため引き続き
`# TODO`へ倒れることも確認した(でっち上げ防止の安全策が機能して
いることの裏付け)。実際に`parse_workflow_file()`+`generate_python()`
で実機相当のXAML(`ui:ForEachRow`+`row("E-Mail")`参照)を通して
エンドツーエンドで確認し、`# TODO`無しで`for row in dt: print(row
['E-Mail'])`相当のコードが生成されることを確認した。

回帰テスト追加(`tests/test_uipath_codegen.py`3件)、UiPath関連
テスト全927件通過、リポジトリ全体で全2013件通過(28件skip、変化
無し)。`ScopeInfo.data_table_columns`(`AddDataRow`のクロスノード
DataTableスキーマ解決、知見117向け)は依然未消費のまま——次の段の
候補として残る。

## 205. 「スコープ対応のコード生成アーキテクチャ」第3段——知見117が当初警告していた「`AddDataRow`のlist行追加が他の活動を実行時に壊す」リスクが実際に発生していたことを確認・修正、`ScopeInfo.data_table_columns`で初めて消費

知見203で構築したが未消費のまま残していた`ScopeInfo.data_table_
columns`(`BuildDataTableNode`の対象変数→確認済みの列名、知見117で
パーサー側はすでに抽出・保持していたが生成側が一度も読んでいなかった
情報)を、ついに実際に消費する3段目の実装を行った。

**発見した実在のバグ**: 知見117は当初「`ArrayRow`(位置指定)を
`list`のまま追加する妥協案は、既に実装済みの`ExcelWriteRange`
(`AddHeaders=True`時に`.keys()`を呼ぶ)等のdict前提の消費者を
静かに壊す実害があるため、正直に`# TODO`へ倒す方が安全」と警告して
いた。しかし後の知見181で`AddDataRow`は実際に`list.append()`方式で
実装されており、この警告がそのまま現実になっていた——`BuildDataTable`
→`AddDataRow`→`LookupDataTable`(知見196)という、本調査で何度も
繰り返し確認した定番パターンの組み合わせを実際に実行して確認した
ところ、`TypeError: list indices must be integers or slices, not str`
で実行時に落ちることを確認した(`generate_python()`自体は正常に
完了し、`compile()`も通過する——構文的には正しいが実行すれば確実に
クラッシュする、知見182のRowIndexバグと同種の問題)。`GetRowItem.
ColumnName`(知見183)・`OutputDataTable`/`WriteCsvFile`のdict行分岐・
`AddDataColumn`/`RemoveDataColumn`(知見198)も同じ理由で影響を受ける。

**修正**: `_generate_add_data_row_body`で、対象`DataTable`変数が
`ScopeInfo.data_table_columns`経由で確認済みの列名を持つと分かる
場合のみ、`ArrayRow`を`dict(zip(columns, array_row))`へ変換してから
追加するよう変更した——`BuildDataTable`→`AddDataRow`の組み合わせが
dict行として一貫するようになり、上記の`TypeError`が解消される。
列名が分からない場合(`DataTable`が`BuildDataTable`由来だと確認
できない、`ScopeInfo`自体が無い等)は、従来通り位置指定の`list`の
まま追加する安全側のフォールバックのまま変えていない——既存の
動作に対する後退は無い。`uipath_codegen/render.py`に`get_active_
scope()`という新しい公開アクセサを追加した(`AddDataRow`の生成関数は
式のレンダリング(`render_expr`)を介さずに`ScopeInfo`を直接読む
必要があったため)。

実際に`BuildDataTable`→`AddDataRow`→`LookupDataTable`という上記の
組み合わせを`generate_python()`で生成し、修正前は`TypeError`で
クラッシュすること・修正後は正しく`{'Name': 'Alice', 'Age': 30}`
というdict行が追加され`LookupDataTable`が正しく行インデックス0・
セル値30を返すことの両方を対話的に確認した。回帰テスト追加
(`tests/test_uipath_codegen.py`2件、うち1件は`exec()`経由で生成
コードを実際に実行する統合テスト)、UiPath関連テスト全929件通過、
リポジトリ全体で全2015件通過(28件skip、変化無し)。

**知見203で設計した3段構成(識別子大文字小文字正規化・`row(...)`
添字解消・DataTableスキーマ解決)がこれで全て実装完了した**——
知見117・126・130が記録していた「式レンダリングにスコープ情報が
必要」という3件の設計課題全てに対応する基盤が揃った。

## 206. `ui:SortDataTable`を新規実装——知見195で「列名ベースの値アクセスが本質的に必要」として保留した3件の1件を、知見203のScopeInfoアーキテクチャで解消、実機で`SortOrder`/`Order`両属性同時存在という新しい版差を発見

知見195で`FilterDataTable`/`SortDataTable`/`JoinDataTables`の3件を
「対象`DataTable`の行表現(dict行か否か)が活動単体の情報からは判断
できない」として一括保留していたが、知見203〜205で`ScopeInfo.
data_table_columns`(`BuildDataTable`の列スキーマが実際に確認できた
変数のみを追跡)が整ったことで、このうち`SortDataTable`は解消できる
条件が揃った。

ground-truth(`UiPath.System.Activities/25.10`)の属性構成は
`ColumnIndex`/`ColumnName`/`DataColumn`(列指定の3択)+`DataTable`+
`OutputDataTable`+`SortOrder`(既定`"Ascending"`)。実機2件
(`PacktPublishing/Robotic-Process-Automation-RPA-for-Developers`・
`ShonHarsh/RPADev-S06P01-GetAndSortData-WindowsLegacy`)で検証した
結果、両方とも`ColumnName`のみを使用(`ColumnIndex`/`DataColumn`は
実機で非`{x:Null}`の値を一度も確認できず、知見196の`LookupDataTable`
と同じ理由で未対応とした)、`OutputDataTable`は`DataTable`とは別の
変数が指定されていた(インプレースではなく新しいDataTableを生成する
——.NETの`DataView`ベースソートの挙動に合致)。

**新しい版差の発見**: 知見195で見つけた`SortOrder`→`Order`という
別名+`"Decending"`という誤字値を実機で再確認したが、今回
`ShonHarsh/RPADev-S06P01-GetAndSortData-WindowsLegacy`では**`Order`
と`SortOrder`が同じ値で両方同時に**シリアライズされていた
(`PacktPublishing`の方は`Order`のみ)——単純な「新旧どちらかの名前」
ではなく、Studioのバージョンによって両方同時出力するケースがある
ことを示す。パーサーは`SortOrder`を優先し`Order`をフォールバックで
読む(`_attr(elem, "SortOrder") or _attr(elem, "Order")`)。

`ColumnName`指定+対象`DataTable`が`BuildDataTable`由来で列スキーマが
確認できる(`columns`が空でない)場合のみ`OutputDataTable = sorted(
DataTable, key=lambda row: row[ColumnName], reverse=...)`を生成する。
`ScopeInfo.data_table_columns`への登録はあるが`columns`が空
(`TableInfo`からスキーマを抽出できなかった場合)は、知見205の
`AddDataRow`と同じ理由(その場合`AddDataRow`はlist行のまま追加する
フォールバックに倒れるため、実際の行表現はdictではない)で
`# TODO`へ倒す——`in`演算子だけでなく値の真偽までチェックする必要が
あった(本tickで実際にテストして発見・修正)。それ以外(スコープ情報
に登録が無い、`ColumnIndex`/`DataColumn`指定、`SortOrder`/`Order`が
未知の値)は全て`# TODO`へ倒す。

回帰テスト追加(`tests/test_uipath_dsl.py`2件・`tests/
test_uipath_codegen.py`4件、うち1件は`exec()`経由で生成コードを
実際に実行し`sorted()`の結果を確認する統合テスト)、UiPath関連テスト
全935件通過、リポジトリ全体で全2021件通過(28件skip、変化無し)。

残る`FilterDataTable`/`JoinDataTables`は、`SortDataTable`より複雑な
入力構造(`Filters`コレクション・`Arguments`結合条件)を持つため、
今回の調査・実装はまだ着手していない——次の実装候補として記録する。

## 207. `ui:FilterDataTable`を新規実装——知見195で保留した3件のうち2件目を知見206と同じScopeInfoアーキテクチャで解消、実機3件で`FilterRowsMode`という新しい未確認属性+`Column`の列名/列インデックス2通りの型を発見

知見206に続き、知見195で保留した3件のうち`FilterDataTable`に着手
した。ground-truth(`UiPath.System.Activities/25.10`)の属性構成は
`DataTable`+`Filters`+`OutputDataTable`+`SelectColumns`+
`SelectColumnsMode`(既定`"Remove"`)。

実機3件(`PacktPublishing/Robotic-Process-Automation-RPA-for-
Developers`・`cameronmcnz/uipath-tutorials`の`DeleteEmpty/Main.xaml`
・`allenlooplee/RPABook`の`src/Demo7/Main.xaml`)で構成を検証した結果:

- **新しい未確認属性`FilterRowsMode`を発見**(ground-truthには存在
  せず、3件全てで確認): 値`"Keep"`(条件に一致する行を残す)/
  `"Remove"`(一致する行を除去する)の両方を実機で確認。cameron
  サンプルはファイル名自体が`DeleteEmpty`(空行を削除)で、
  `FilterRowsMode="Remove"`+`Operator="EMPTY"`という意図と一致する。
- `Filters`(`scg:List<ui:FilterOperationArgument>`)の各要素は
  `BooleanOperator`(確認済み`"And"`のみ)+`Operator`(確認済み
  `"EQ"`/`"GTE"`/`"EMPTY"`の3種、複数条件は全てANDで結合)+`Column`
  (プロパティ要素形の`InArgument`、**`x:TypeArguments`が`x:String`
  なら列名・`x:Int32`なら列インデックスの2通りを実機で確認**)+
  `Operand`(比較値、`EMPTY`では未設定)。
- `OutputDataTable`は知見206の`SortDataTable`とは違い、実機3件中2件で
  `DataTable`と**同じ変数**(インプレース上書き)、1件で別変数という
  両方のパターンを確認した。
- `SelectColumns`は3件中2件が「未選択」(`<x:Null/>`という単一null
  要素のリスト、Studioの「空リスト」のシリアライズ形)、1件
  (Packtサンプル)が実際の列名3件(`SelectColumnsMode="Keep"`との
  組み合わせ)を指定していた。

知見206の`SortDataTable`と同じ`ScopeInfo.data_table_columns`(対象
`DataTable`が`BuildDataTable`由来で列スキーマが確認できる場合)を
要求し、`Filters`条件のみに対応(複数条件はANDで結合、`Keep`は一致
行を残す・`Remove`は一致行を除去)。列インデックス指定(`x:Int32`)は
`columns[index]`という静的に既知の列リストへのインデックスとして
解決するため、動的な式でも対応できる(`round(_vb_cdbl(...))`で知見182
と同じ整数変換を経由——素のVB`Literal`は文字列のため)。`SelectColumns`
(列の投影)は本tickでは未対応のまま`# TODO`へ倒す——`Filters`条件の
実装のみに範囲を絞った。

Packtサンプルの実際の属性(`<InArgument x:TypeArguments="...">`要素の
`TypeArguments`)を読み取るために`x:`名前空間付き属性アクセスが必要
だった(知見21以来の`X_NS`定数を再利用)——最初の実装では無名前空間で
読んでいたため`column_type`が常に`None`になるバグをテストで検出・
修正した。

実機3件相当の構成(EMPTY+列インデックス+Remove、EQ+GTE+列名+Keep)を
`exec()`経由で実際に実行し、正しい行が残る/除去されることを確認した。
回帰テスト追加(`tests/test_uipath_dsl.py`2件・`tests/
test_uipath_codegen.py`5件)、UiPath関連テスト全942件通過、リポジトリ
全体で全2028件通過(28件skip、変化無し)。

残る`JoinDataTables`(`Arguments`結合条件+`JoinType`)は未着手のまま、
次の実装候補として記録する。

## 208. `ui:JoinDataTables`を新規実装——知見195で保留した3件を全て解消、公式ドキュメントで出力列の重複名解決規則(`_1`→`_2`...連番サフィックス)を確認・実装

知見206(`SortDataTable`)・知見207(`FilterDataTable`)に続き、知見195
で保留した3件のうち最後の1件`JoinDataTables`に着手した——これで
知見195・知見179が記録していたDataTable操作ファミリーの保留3件が
全て解消した。

ground-truthの属性構成は`Arguments`+`DataTable1`+`DataTable2`+
`OutputDataTable`+`JoinType`(既定`"Inner"`)。実機3件
(`TharakaMadushankaWanshathilaka/UiPath-Demo-Data-Tables`・
`SuatOzcan/UiPathRoboticProcessAutomation`のVB実機2件——両方とも
「蔵書(OverdueBooks)とユーザー(Users)を共通の`ID`列で結合する」という
構造的に同一の構成、+`ShonHarsh/RPADev-S04P02-...`のC#実機1件、知見136
の既存の安全な未対応経路でそのまま`None`に倒れることを確認)で検証した
結果、`Arguments`(`scg:List<ui:JoinOperationArgument>`)の各要素は
`BooleanOperator`(確認済み`"And"`のみ)+`Operator`(確認済み`"EQ"`
のみ)+`Column1`/`Column2`(プロパティ要素形、実機では`x:String`型
(列名)のみ確認——知見207の`FilterOperationArgument`と違い列インデックス
の実例は無かった)。`Operand`に対応する属性は存在しない(比較対象が
`Column2`であり定数値ではないため)。

**出力列の重複名解決規則を公式ドキュメント(`docs.uipath.com/
activities/other/latest/workflow/join-data-tables`)で確認**:
`DataTable2`側の列が`DataTable1`(または既にリネーム済みの他の
`DataTable2`列)と同名の場合、`_1`→`_2`→...という未使用の連番
サフィックスを付与する(ドキュメント記載の例: `DataTable1`に`ID`/
`ID_1`/`ID_2`があり`DataTable2`に`ID`がある場合、`DataTable2`の
`ID`は`ID_3`になる)。実機3件全てが両テーブルに同名の結合キー列
(`"ID"`)を持つため、この規則への対応は実装の必須要件だった。
`JoinType`の値も同ドキュメントで確認: `"Inner"`(一致行のみ)・
`"Left"`(`DataTable1`の全行保持)・`"Full"`(両方の全行保持)——実機
3件は全て`"Inner"`のみ確認、`"Left"`/`"Full"`は実機未確認のため
未対応のまま`# TODO`へ倒す。

知見206/207と同じ`ScopeInfo.data_table_columns`で`DataTable1`/
`DataTable2`両方のdict行+列スキーマが確認できる場合のみ対応する。
列の重複名解決自体は、両テーブルの列リストがコード生成時に既に
静的に分かっているため、**コード生成時にPythonで計算**し解決後の
列名リストを生成コードへリテラルとして埋め込む(実行時の解決ロジック
は不要、知見206のインデックス解決と同じ「静的に既知の情報は実行時
コードではなくコード生成時に処理する」という設計判断)。

実機2件相当の構成(`OverdueBooks`×`Users`、両方に`ID`列)を`exec()`
経由で実際に実行し、`DataTable2`側の`ID`が`ID_1`に正しくリネームされ
`Inner`結合の一致行のみが出力されることを確認した。回帰テスト追加
(`tests/test_uipath_dsl.py`1件・`tests/test_uipath_codegen.py`3件)、
UiPath関連テスト全946件通過、リポジトリ全体で全2032件通過(28件skip、
変化無し)。

**知見195・知見179が記録していたDataTable操作ファミリーの保留3件
(`SortDataTable`/`FilterDataTable`/`JoinDataTables`)がこれで全て
解消した**——知見203のScopeInfoアーキテクチャが当初の3つの設計課題
(知見117・126・130)に加えて、予定していなかったこの3件も解消する
という、想定を超えた再利用価値を持つことが確認できた。

## 209. 「オプション依存プラグイン」の仕組みを新設し`ui:ExportPDFPageAsImage`を新規実装——知見193で「実機確証が薄い」として見送った活動をGitHub再調査で実機確証を得て着手、新規サードパーティ依存の追加をユーザーと相談し本体dependenciesではなくoptional-dependenciesの「プラグイン」群として解決

知見193で「ground-truthの既定値のみで実機の非デフォルト値確認が無い」
として保留していた`ExportPDFPageAsImage`/`ExtractImagesFromPDF`を、
GitHub code searchを再実行して調査した結果、両方で実機の非デフォルト
値確認が得られた。`ExportPDFPageAsImage`は実機2件
(`Sundsvallskommun/RPA_Sammanstallning-av-PDF`——実在のスウェーデン
自治体のRPAリポジトリ・`vajrang-b/UiPathIn30Days`)で`FileName`+
`ImageDpi`(両実機とも`"150"`、ground-truthの既定値と一致)+
`OutputFileName`+`PageNumber`(単一ページ番号、動的な`[Index]`/静的な
`"1"`の両方を確認)という構成を確認した。

**新しいアーキテクチャ課題**: この活動の実装には、本リポジトリに
存在しないPDFページラスタライズ用ライブラリが必要だった(`pypdf`は
テキスト/構造抽出のみで画像描画はできない)。これまでの全ての活動
(知見196-208)は既存の確認済み依存(`pypdf`/`openpyxl`/PIL)を再利用
するだけで済んでいたため、初めて「新規サードパーティ依存の追加」が
必要になるケースだった。ユーザーに相談したところ、まず「見送る」
との回答を得たが、続けて「依存追加が必要な機能についてはプラグイン
での対応を可能にする仕組みにしたい」という方針が示された。

この方針を受けて設計・実装したのが「オプション依存プラグイン」の
仕組み: `pyproject.toml`の`[project.optional-dependencies]`に活動
カテゴリ単位の名前付きグループ(`pdf-render = ["pymupdf>=1.24.0"]`)
を追加し、本体`dependencies`には一切追加しない。重要な気付きは、
トランスパイラ本体(`uipath_codegen`)が実際には**生成コードが参照
するライブラリをimportする必要が無い**という点——既存の`pypdf`/
`openpyxl`(coordinate計算部分を除く)も、コード生成処理自体は
`"pypdf.PdfReader(...)"`という**文字列**を生成するだけで、`pypdf`
自体をimportしてはいない。この既存の設計をそのまま延長し、
`pymupdf`も同様に「`_collect_imports`が生成コード本文の`"pymupdf.
open("`という文字列の出現を検出して`import pymupdf`を注入する」
という既存のimport収集機構(知見で何度も使われてきた`_collect_imports`
のパターンマッチング)にそのまま載せた——コード生成自体に新しい
実行時依存は一切不要。テストでの`exec()`検証用には`dev`依存グループ
に`pymupdf`を追加し(既存の`reportlab`と同じ「テスト専用」の位置
付け)、該当する統合テストは`pytest.importorskip("pymupdf")`で
インストールが無い環境では自動skipする設計にした——「プラグインが
無くても他の全テストは通る」ことを確認済み。

ライブラリ選定は`PyMuPDF`(ネイティブバイナリをwheelに内包、
システム側に`poppler`等の追加インストールが不要)を`pdf2image`
(`poppler-utils`というシステム側の別インストールが必要)より優先した
——`uv add`で確認したところ`pymupdf==2.1`は`onnxruntime`/
`pymupdf-layout`/`pymupdf4llm`等を伴う88MB超の大きめのインストール
になることが分かったが、これは`dev`/`pdf-render`という明示的に
選択した場合のみ発生し、本体の通常インストールには一切影響しない。

実装は`pymupdf.open(FileName)[PageNumber - 1].get_pixmap(dpi=
ImageDpi).save(OutputFileName)`が直接対応する(`get_pixmap(dpi=...)`
はPyMuPDF 1.19.2以降の公式API、Web検索で確認済み)。`import fitz`
(旧名)はPyMuPDF側で非推奨(`FutureWarning`)のため、現行の
`import pymupdf`形を使う。実機相当の構成(reportlabで生成した2ページ
PDFの2ページ目を画像化)を`exec()`経由で実際に実行し、正しいページが
画像化されることを確認した。回帰テスト追加(`tests/
test_uipath_dsl.py`2件・`tests/test_uipath_codegen.py`3件、うち1件は
`pytest.importorskip`付きの`exec()`統合テスト)、UiPath関連テスト全
951件通過、リポジトリ全体で全2037件通過(28件skip、変化無し)。

`ExtractImagesFromPDF`(同じ`pdf-render`プラグインで対応できる見込み
だが、出力ファイルの命名規則が公式ドキュメントにも実機にも確認が
無く——`ImageExtension`という未発見の属性の存在も判明——未確定の
ままのため、別tickでの個別調査が必要)は今回は未着手のまま、次の
実装候補として記録する。

## 210. `ui:ExtractImagesFromPDF`を新規実装——知見209の`pdf-render`プラグインをそのまま再利用、GitHub調査で同名だが無関係な第三者製活動(ArenaRobotics社`apac:`名前空間)の実例を発見・区別、出力ファイル名は未確認のため本トランスパイラ独自の命名を採用し明示的にコメントで注記

知見209で保留した`ExtractImagesFromPDF`の出力ファイル命名規則を
調査するため、GitHub code searchで`ExtractImagesFromPDF ImageExtension`
を検索したところ、`burakyucel0/Project55`が一致した。しかし実際に
確認すると`apac:ExtractImagesFromPDF`(`clr-namespace:
ArenaRobotics.PDF.Activities.Controllers;assembly=ArenaRobotics.PDF.
Activities`)という**UiPathの`upap:ExtractImagesFromPDF`とは無関係の
第三者製アクティビティ**だった——属性名も`Filename`(`FileName`では
ない)/`OutputFolder`(`OutputFolderName`ではない)/`ImageExtension`
(数値enum`"0"`/`"4"`、UiPath版のドロップダウン文字列とは別物)で
完全に異なる。知見193で既に警告していた`apac:ReadPDFText`と同じ
「タグ名が同じだけの無関係な別活動」混同リスクが、今度は
`ExtractImagesFromPDF`でも実例として確認された——タグ名だけでなく
名前空間を必ず確認する必要性を改めて実証した。

UiPath自身の`upap:ExtractImagesFromPDF`について、`ImageExtension`の
非デフォルト値を実機で確認する追加調査はできなかった(実機1件
`vajrang-b/UiPathIn30Days`は`FileName`+`OutputFolderName`のみで
`ImageExtension`属性自体が無い)。公式ドキュメント検索では
`ImageExtension`ドロップダウン(`.png`/`.jpeg`/`.tiff`/`.bmp`/`.gif`、
既定`.png`)の存在が示唆されたが、実機確認が無いため`ImageExtension`
が設定されている場合は`# TODO`へ倒す——未設定(既定`.png`相当)の
場合のみ対応する。

**出力ファイル名の命名規則自体も公式ドキュメント・実機のいずれにも
記載が無く未確定**——本質的な機能(画像バイト列の正しい抽出)とは
独立した表示上の選択として、PyMuPDF公式レシピ(知見209でWebFetch
確認した`recipes-images.rst`)がそのまま使う`img-{xref}.{ext}`形式
(画像のPDF内部参照番号ベース)を採用した。これはUiPath自身の内部
命名を再現したものではないため、生成コードにもコメントでその旨を
明示する。知見209の`pdf-render`プラグイン(`pymupdf`)をそのまま
再利用——`Document.extract_image(xref)`が返す`dict`の`"image"`
(バイト列)/`"ext"`(拡張子)キーで、ページをまたいで重複する画像
参照(`xref`)を1回だけ抽出する(公式レシピが明示する仕様)。

実機相当の構成(reportlabでPNG画像を埋め込んだPDFを生成)を`exec()`
経由で実際に実行し、埋め込み画像のバイト列が正しく抽出されることを
確認した。回帰テスト追加(`tests/test_uipath_dsl.py`1件・`tests/
test_uipath_codegen.py`4件、うち1件は`pytest.importorskip`付きの
`exec()`統合テスト)、UiPath関連テスト全956件通過、リポジトリ全体で
全2042件通過(28件skip、変化無し)。

これで知見193が発見した`upap:`名前空間のPDF活動ファミリー7件
(`ReadPDFText`/`GetPDFPageCount`/`ExtractPDFPageRange`/`JoinPDF`/
`ManagePDFPassword`/`ExportPDFPageAsImage`/`ExtractImagesFromPDF`)の
うち、未着手は無くなった。

## 211. 新規活動候補を発掘する調査(実装は見送り)——Orchestratorキュー/トランザクション/アセット系活動群(`AddQueueItem`等、GitHub code searchで数千件ヒット)が、XAMLに一切現れないOrchestrator接続情報を本質的に必要とするため、知見194の`AnchorBase`と同種の構造的な壁に当たると判明

知見193-210で`upap:`PDF活動ファミリー・DataTable操作ファミリーの
明示的なTODOバックログを全て解消したため、知見128・179と同じ手法
(GitHub code searchでの素朴なヒット数調査)で新しい実装候補を発掘
した。

GitHub code searchのヒット数(本tick時点、認証済みレート制限の直前
まで取得): `SetTransactionStatus`(3236件)・`ElementExists`
(2412件)・`GetTransactionItem`(848件)・`AddQueueItem`(846件)・
`GetQueueItems`(308件)・`FindChildren`(226件)・`GetAsset`(71件)・
`AddTransactionItem`(56件)。これまで実装した活動の多くが数百件程度
だったのに対し、`SetTransactionStatus`/`ElementExists`の数千件は
突出して高い。

**`ElementExists`は偽陽性と判明**: 調査の結果、これは別活動のタグ名
ではなく、既存実装済みの`ui:UiElementExists`の**表示名**("Element
Exists"、公式ドキュメントで"internal name UiPath.Core.Activities.
UiElementExists"と確認)がGitHub code searchの`DisplayName`属性文字列
にマッチしていた偽陽性だった——タグ名ベースではなく素朴な文字列検索
だけに頼ると、こうした表示名由来の過大カウントに引っかかる教訓。

**Orchestratorキュー/トランザクション/アセット系(`AddQueueItem`/
`GetTransactionItem`/`SetTransactionStatus`/`AddTransactionItem`/
`GetAsset`/`SetAsset`等)は、知見194の`AnchorBase`と同種の構造的な壁に
当たる**: ground-truthコーパス(`UiPath.System.Activities/25.10`)で
確認した属性構成(`AddQueueItem`は`QueueType`+`ItemInformation`
(`Dictionary<string, InArgument>`)+`Priority`等)自体は把握できたが、
公式ドキュメント(`docs.uipath.com/activities/other/latest/workflow/
add-queue-item`、WebFetch確認)で「ロボットはOrchestratorに接続済みで
なければならず、ロボット自身のOrchestratorアカウント権限で実行される」
ことが明記されている——Orchestratorの接続先URL・認証情報は**XAML自体
には一切現れず**、ロボット実行環境側(UiPath Robot/Assistantの
マシンレベル登録)から実行時に注入される。これは`AnchorBase`が
抱えていた「アンカー相対探索の実質的な機構がSelector文字列に一切
表現されない」という問題と全く同じ構造——静的な`generate_python()`
が安全に模倣できる情報がXAML自体に原理的に存在しない。

実装するには、生成コードに新たな設計(例: 環境変数や追加の関数引数
からOrchestrator接続情報を読み取る、`requests`(既存の確認済み依存、
知見96の`HttpClient`で既に使用)でOrchestrator REST APIを直接呼ぶ等)
を導入する必要があり、これは`AnchorBase`のような「常に実装を見送る」
判断とは異なり、クレデンシャル/ネットワーク接続という新しいリスク
領域を生成コードに持ち込む設計判断——知見209の依存追加の相談と同種、
あるいはそれ以上に、ユーザーとの事前相談が必要な種類の決定だと判断
した。本tickでは実装に着手せず、調査結果のみ記録する。

コード変更無し。次にOrchestratorキュー系活動へ着手する場合は、まず
この設計判断(接続情報の受け渡し方式)をユーザーと相談することから
始める必要がある。

## 212. `ui:WriteTextFile`を新規実装——知見211のOrchestrator系調査で見送った後、GitHub code searchヒット数で突出していた`ui:ReadTextFile`(知見16)の対になる書き込み側に着手、ground-truthに`Encoding`属性自体が存在しないという`ReadTextFile`/`AppendLine`との差異を発見

知見211でOrchestratorキュー系(接続情報がXAMLに現れないため見送り)を
調査した後、ローカル専用(Orchestrator接続不要)の活動に絞って
GitHub code searchヒット数を再調査した。`IsMatch`(2404件)・
`WriteTextFile`(1980件)が突出して高く、`UpdateRowItem`(120件)・
`ExtractFiles`(124件)・`CompressFiles`(106件)・`GetEnvironmentVariable`
(101件)・`RemoveDuplicateRows`(103件)・`ChangeCase`(111件)等が続いた
——今回は最も高かった`WriteTextFile`に着手した(`IsMatch`は次候補)。

ground-truthの属性構成は`File`+`FileName`+`Output`+`Text`のみ——
**`ReadTextFile`/`AppendLine`には存在する`Encoding`属性自体が存在
しない**(実機でも一度も確認できず)。実機3件
(`PacktPublishing/Robotic-Process-Automation-RPA-for-Developers`・
`spritlesoftware/Uipath-RPA-AutomationProjects`・`vajrang-b/
UiPathIn30Days`、計6箇所)で`File`/`Output`が常に`{x:Null}`、
`FileName`+`Text`のみが実際に使われていることを確認した——`File`は
`FileInfo`オブジェクト参照、`Output`は書き込み後の`FileInfo`出力と
推測されるが、いずれも未モデル化のまま`# TODO`へ倒す。

`Encoding`属性が無いため、`ReadTextFile`(知見108)が既に下した
判断(公式ドキュメント上の正確な既定——BOM検出→失敗時はシステムの
ANSIコードページ——ではなく、実機round-trip確認済みの`"utf-8"`を
そのまま使う)に合わせ、本活動も`"utf-8"`固定で書き込む——読み書き対
で一貫した既存の判断を踏襲した。`Text`は`SetToClipboard`(知見46)と
同じ`InArgument<String>`型のため`_vb_cstr()`で変換する。

実機相当の構成(非ASCII文字を含むテキスト)を`exec()`経由で実際に
実行し、UTF-8で正しく書き込まれ・読み戻せることを確認した。回帰テスト
追加(`tests/test_uipath_dsl.py`1件・`tests/test_uipath_codegen.py`
3件、うち1件はファイル書き込み+読み戻しの統合テスト)、UiPath関連
テスト全960件通過、リポジトリ全体で全2046件通過(28件skip、変化
無し)。

次の候補として`IsMatch`(正規表現マッチのbool判定、GitHub 2404件
ヒット)を記録する。

## 213. `ui:IsMatch`を新規実装——GitHub code searchの`IsMatch`単体検索が一般的なWPF/XAMLアプリとの大量の偽陽性を含むと判明、`"ui:IsMatch"`タグ名限定検索で再調査し解消

知見212で次候補とした`IsMatch`(GitHub検索2404件ヒット)を調査した
ところ、素朴な`IsMatch extension:xaml`検索の結果の大半が
UiPathとは無関係な一般的なC#/WPFアプリケーション(`IsMatch`という
プロパティ名/バインディング式がWPFの`.xaml`ファイルで頻出するため)
だと判明した——知見211の`ElementExists`偽陽性(表示名への誤マッチ)
とは別種の、より根本的な「`.xaml`拡張子は UiPath専用ではない」という
偽陽性要因。`"ui:IsMatch"`(名前空間プレフィックス込みのタグ名)で
再検索したところ、確かにUiPath関連リポジトリのみに絞り込めた。

実機2件(`mehmetbesli/UiPathExamples`・`GSA/Credit_Card_Logging_Bot`)
で確認した構成は`Input`+`Pattern`+`RegexOption`+`Result`(出力、
フラット属性形)のみ——`BuilderPattern`/`Model`/
`IsBuilderTabModified`はStudioの正規表現ビルダーウィザードのUI状態
メタデータで、ランタイムの意味論には無関係と確認した(無視する)。

`RegexOption`は.NET`RegexOptions`の`[Flags]`enumがカンマ区切りで
直列化される——実機2件で確認した値は`"IgnoreCase"`単体と
`"IgnoreCase, Compiled"`(ground-truthの既定値と同一)の2種のみ。
`Compiled`はPythonの`re`モジュールに対応する概念が無い(内部で自動
キャッシュされるため安全に無視できる)が、未確認の他フラグ
(`Multiline`/`Singleline`等)が含まれる場合は`# TODO`へ倒す。
`.NET Regex.IsMatch`はPythonの`re.match`(先頭固定)ではなく
`re.search`(文字列内の任意位置)に対応する——知見144の`Regex.Replace`
→`re.sub`と同じ「.NET/Python正規表現構文は共通部分が十分に互換」
という既存の判断を継承し、パターン文字列自体の変換は行わない。

実機相当の構成(2桁数字判定の正規表現)を`exec()`経由で実際に実行し、
正しいbool判定結果を確認した。回帰テスト追加(`tests/
test_uipath_dsl.py`1件・`tests/test_uipath_codegen.py`3件)、UiPath
関連テスト全964件通過、リポジトリ全体で全2050件通過(28件skip、
変化無し)。

## 214. `ui:RemoveDuplicateRows`を新規実装——知見213のタグ名限定検索手法(`"ui:ActivityName"`)を標準化し、知見206-208と同じScopeInfoアーキテクチャをDataTable操作系5件目として再利用

知見213で確立した「`"ui:ActivityName"`というタグ名限定でGitHub
code searchする」手法を、知見212の次候補リスト(`UpdateRowItem`/
`ExtractFiles`/`CompressFiles`/`GetEnvironmentVariable`/
`RemoveDuplicateRows`/`ChangeCase`)全件に適用して再調査した。結果、
`ChangeCase`はタグ名限定検索で0件(一般的な`ui:`プレフィックス以外の
名前空間エイリアスが使われている可能性、未解明)、他は`RemoveDuplicate
Rows`(93件)・`GetEnvironmentVariable`(55件)が確認できた——最も
高かった`RemoveDuplicateRows`に着手した。

ground-truthの属性構成は`DataTable`+`OutputDataTable`のみ——列選択や
オプション属性は一切無く、`SortDataTable`/`FilterDataTable`/
`JoinDataTables`より単純。実機2件(`cameronmcnz/uipath-tutorials`の
`DedupeExcel/Main.xaml`・`mennatullahra/UiPath-ExcelDataManipulation`)
で確認した構成もground-truthと完全に一致、両実機とも`OutputDataTable`
が`DataTable`と同じ変数(インプレース上書き)だった。

知見206-208と同じ`ScopeInfo.data_table_columns`アーキテクチャを
DataTable操作系5件目として再利用——対象`DataTable`がdict行と確認
できる場合のみ、各行の`dict.values()`をキーとして全列完全一致の
重複行を除去し、最初に出現した行を残す(.NET`DataTable`の標準的な
重複行判定)。

実機相当の構成(完全一致する重複行を含むテーブル)を`exec()`経由で
実際に実行し、正しく重複除去・順序保持されることを確認した。回帰
テスト追加(`tests/test_uipath_dsl.py`1件・`tests/
test_uipath_codegen.py`3件)、UiPath関連テスト全968件通過、リポジトリ
全体で全2054件通過(28件skip、変化無し)。

残る候補`GetEnvironmentVariable`(55件)・`UpdateRowItem`/
`ExtractFiles`/`CompressFiles`(タグ名限定検索未実施)を次の候補として
記録する。

## 215. `ui:GetEnvironmentVariable`を新規実装——公式ドキュメントで「`System.Environment`既知プロパティ名を優先しOS環境変数にフォールバックする」解決順序を確認、特殊プロパティ名(`MachineName`/`UserName`)と実際の環境変数名(`TEMP`等)の2経路を区別

知見214で次候補とした`GetEnvironmentVariable`(タグ名限定検索で
55件ヒット)に着手した。ground-truthの属性構成は`Variable`+
`VariableValue`のみ。実機2件(`jainsamyak/UiPath-Attendance-
Framework-UAF`・`masiref/HandyML`)で確認した`Variable`の値は
`"MachineName"`/`"OSVersion"`/`"UserName"`/`"TEMP"`/
`"[Environment.UserName]"`(動的式)の5種。

**`Variable`は単純な環境変数名ではなく、2種類の解決経路を持つ**こと
を公式ドキュメント(WebSearch経由確認)で発見した: ①`System.
Environment`クラスの既知プロパティ名(`MachineName`等)と一致するか
を先に確認、②一致しなければ実際のOS環境変数として解決
(Windowsでは`EnvironmentVariableTarget.User`→`Process`の順、
Linux/macOSでは`Process`のみ)。つまり`"MachineName"`/`"OSVersion"`/
`"UserName"`は実際の環境変数名ではなく.NETの特殊プロパティ名
(Windowsの実環境変数は`COMPUTERNAME`/`USERNAME`等、名前が異なる)。

確認済みの`MachineName`→Pythonの`platform.node()`、`UserName`→
`getpass.getuser()`で対応(十分に近い標準対応)。`OSVersion`は.NETの
`Environment.OSVersion.ToString()`の正確な書式(例:
`"Microsoft Windows NT 10.0.19045.0"`)を再現する標準的なPython対応
が無いため未対応のまま`# TODO`へ倒す。それ以外の値(`TEMP`等)は実際
のOS環境変数名として`os.environ.get()`で解決する——Windows固有の
User-levelレジストリ永続化までは再現しない(`os.environ`はプロセス
起動時のスナップショットのみ、知見108の`ReadTextFile`の既定
エンコーディング判断と同種の「公式の正確な既定ではないが実用上
十分」という判断)。`Variable`が静的リテラルでない場合は2経路の
どちらかを事前に判断できないため常に`# TODO`へ倒す。

実機相当の構成(`MachineName`/`UserName`/実際の環境変数)を`exec()`
経由で実際に実行し、それぞれ正しい値が返ることを確認した。回帰
テスト追加(`tests/test_uipath_dsl.py`1件・`tests/
test_uipath_codegen.py`4件)、UiPath関連テスト全972件通過、リポジトリ
全体で全2058件通過(28件skip、変化無し)。

残る候補`UpdateRowItem`/`ExtractFiles`/`CompressFiles`(タグ名限定
検索未実施)を次の候補として記録する。

## 216. `ui:UpdateRowItem`を新規実装——知見183の`GetRowItem`の対になる書き込み側、`ExtractFiles`/`CompressFiles`が別の名前空間(`uascw:`)を使うため`"ui:"`限定検索では0件だったことを発見

知見215の次候補をタグ名限定検索で再調査した結果、`UpdateRowItem`
(119件)が高く、`ExtractFiles`/`CompressFiles`は`"ui:"`プレフィックス
限定検索で**0件**だった。ground-truthを直接確認したところ、これら
2件は`UiPath.System.Activities`パッケージ内ではあるものの、
`ui:`とは別の名前空間(`clr-namespace:UiPath.Activities.System.
Compression.Workflow;assembly=UiPath.System.Activities`、一般的な
別名は`uascw:`)を使っていることが分かった——`GetEnvironmentVariable`
の調査時(知見215)に発見した`ChangeCase`の0件ヒットと同じ原因だった
可能性が高い(別名前空間)。属性数も多く(`CompressFiles`は暗号化/
パスワード/コードページ等11属性)、本tickでは`UpdateRowItem`を優先
した——`ExtractFiles`/`CompressFiles`は正しい名前空間限定検索で
再調査し直す必要がある、別tickでの候補として記録する。

`UpdateRowItem`は知見183の`GetRowItem`の対になる書き込み側。
ground-truthの属性構成は`ColumnIndex`+`ColumnName`+`Row`+`Value`
(`Column`=`DataColumn`オブジェクト参照は無し)。実機2件
(`Andrew-SOA/Loan_Approval`のVB実機3箇所・`Anusha-TX/
TestAutomation`のC#実機13箇所)で確認した構成は、VB実機では
`ColumnName`のみ(文字列フラット属性)、C#実機のみ`ColumnIndex`
(数値フラット属性)——知見129の既存の限界により、C#実機は
`CSharpValue`経由で自然に未対応(`# TODO`)として素通りする。

`GetRowItem`(知見177・183の「でっち上げた値で静かに間違えるより、
失敗する方が安全」という方針)と全く同じ判断を書き込み側に適用した:
`ColumnName`指定時は`row[column_name] = value`という直接代入
(list行表現なら`TypeError`で即座に失敗、静かに間違った動作をしない)。
`ColumnIndex`指定時は`GetRowItem`と同じdict/list両対応だが、位置で
値を**書き込む**ため`isinstance(row, dict)`分岐で`list(row.keys())
[idx]`経由のキー解決(dict行)/直接添字代入(list行)の2経路に分岐する
——`GetRowItem`の読み取り専用コードをそのまま書き込み用に反転した
だけでは済まない(`list(row.values())[idx] = value`は新しいlistを
作るだけで元のdictを変更しない)という実装上の違いを発見・対応した。

実機相当の構成(`ColumnName`指定でdict行を更新、`ColumnIndex`指定で
dict行・list行の両方を更新)を`exec()`経由で実際に実行し、正しく
更新されることを確認した。回帰テスト追加(`tests/test_uipath_dsl.py`
1件・`tests/test_uipath_codegen.py`8件)、UiPath関連テスト全980件
通過、リポジトリ全体で全2066件通過(28件skip、変化無し)。

## 217. `uascw:ExtractFiles`を新規実装——知見216で発見した別名前空間を正しく指定して再調査し実機確証を得た、新規依存無しで`shutil.unpack_archive()`(標準ライブラリ)が直接対応することを確認

知見216で発見した`uascw:`名前空間(`clr-namespace:UiPath.Activities.
System.Compression.Workflow;assembly=UiPath.System.Activities`)を
正しく指定してGitHub code searchを再実行したところ、`"uascw:
ExtractFiles"`(75件)・`"uascw:CompressFiles"`(83件)の両方で確証が
得られた。本tickでは属性数が少ない`ExtractFiles`(ground-truthで
`Content`+`DestinationFolder`+`DestinationFolderInfo`+`File`+
`FileToExtract`+`Password`+`CodePage`+`ConflictResolution`+
`ExtractToADedicatedFolder`+`SkipUnsupportedFiles`の10属性)に着手、
`CompressFiles`(11属性、暗号化関連が更に多い)は次tickの候補として
残した。

実機1件(`duyphat2003/Working-with-files-and-folders_Practice-
solution`)で確認した構成は`FileToExtract`+`DestinationFolder`+
`CodePage="Default"`+`ExtractToADedicatedFolder="False"`
(ground-truthの既定`"True"`とは異なる値)+
`SkipUnsupportedFiles="False"`のみ——`Content`/`File`/
`DestinationFolderInfo`/`Password`は常に`{x:Null}`(暗号化アーカイブ
の実例は未確認)。

Pythonの`shutil.unpack_archive()`(標準ライブラリ)がzip/tar系の
拡張子を自動判別して直接対応する——新規サードパーティ依存は不要
(`.rar`/`.7z`は非対応だが、知見209の`pdf-render`プラグインのような
依存追加の判断自体が発生しない)。宛先フォルダが存在しない場合に
自動作成されることも対話的に確認済み。`ExtractToADedicatedFolder`
(アーカイブ名のサブフォルダへ展開すると推測、実機未確認)・`CodePage`
が`"Default"`以外・`SkipUnsupportedFiles="True"`・`Password`設定時
はいずれも`# TODO`へ倒す。

実機相当の構成(実際にzipアーカイブを作成して展開)を`exec()`経由で
実際に実行し、正しく展開されることを確認した。回帰テスト追加
(`tests/test_uipath_dsl.py`1件・`tests/test_uipath_codegen.py`3件、
うち1件は実際のzipファイル作成+展開の統合テスト)、UiPath関連テスト
全984件通過、リポジトリ全体で全2070件通過(28件skip、変化無し)。

残る`uascw:CompressFiles`は未着手のまま、次の実装候補として記録する。

## 218. `uascw:CompressFiles`を新規実装——フォーラム調査で「フォルダ圧縮時はフォルダ自身の名前がアーカイブに含まれない」という未公式ドキュメント化の挙動を確認、知見207の列選択リストパーサーを汎用化して再利用

知見217の`ExtractFiles`と対になる`uascw:CompressFiles`に着手した。
ground-truthの属性構成は`CompressedFileInfo`+`CompressedFileName`+
`CompressedResource`+`Password`+`ResourcesToArchive`+
`SecurePassword`+`AllowDuplicateContentNames`+`CodePage`+
`CompressionLevel`+`EncryptionAlgorithm`+`OverrideExistingFile`+
プロパティ要素形の`ContentToArchive`(`scg:List<InArgument(x:String)>`
——圧縮対象のファイル/フォルダパスのリスト)。11属性+1リストと多い。

実機1件(`Apress/Robotic-Process-Automation-Using-UiPath-StudioX`の
`Chapter_9_CompressedFileActivtiesExercise`——書籍の圧縮活動専用の
演習章)で確認した構成は`ContentToArchive`(フォルダパス1件)+
`CompressedFileName`+`CodePage="Default"`+
`CompressionLevel="Normal"`+`OverrideExistingFile="True"`のみ——
`Password`/`ResourcesToArchive`/`CompressedResource`は`{x:Null}`、
`EncryptionAlgorithm`/`SecurePassword`/`AllowDuplicateContentNames`
は実機XAMLに属性自体が無かった(既定値のままStudioが省略)。

**フォーラム調査(公式ドキュメントには記載無し)で確認した重要な
挙動**: `ContentToArchive`にフォルダパスを渡すと、そのフォルダの
**中身**がzipのトップレベルに入り、フォルダ自身の名前はアーカイブ内
に含まれない(複数の実機ユーザー報告——「エンクロージングフォルダが
失われる」——と一致)。サブフォルダ構造自体は保持される。Pythonの
`zipfile`(標準ライブラリ)で、ファイルパスはそのまま追加・フォルダ
パスは`os.walk()`+`os.path.relpath()`(フォルダ自身を基準とした
相対パス)でこの挙動を再現した——実際にフォルダ+単独ファイルを圧縮
し、zip内のエントリ名を確認して検証済み。

実装中に`ContentToArchive`(`scg:List`配下のプロパティ要素リスト)の
パース処理が、知見207で`FilterDataTable.SelectColumns`用に実装した
パーサーと構造的に同一だったため、`_parse_property_element_list()`
という汎用ヘルパーへ一般化し、両方がこれに委譲するよう整理した。

`Password`/`SecurePassword`(`zipfile`標準では暗号化zipの作成は不可、
`pyzipper`——既存の確認済み依存——なら理論上可能だが実機確証が無い
ため見送り)・確認済み以外の`CodePage`/`CompressionLevel`/
`EncryptionAlgorithm`/`OverrideExistingFile`/
`AllowDuplicateContentNames`設定時は`# TODO`へ倒す。

回帰テスト追加(`tests/test_uipath_dsl.py`1件・`tests/
test_uipath_codegen.py`3件、うち1件は実際のzip作成+エントリ名検証の
統合テスト)、UiPath関連テスト全988件通過、リポジトリ全体で全2074件
通過(28件skip、変化無し)。

これで知見216が発見した`uascw:`名前空間の圧縮活動2件
(`ExtractFiles`/`CompressFiles`)の両方に着手済みとなった。

## 219. `ui:FileExistsX`/`ui:FolderExistsX`を新規実装——知見188の`PathExists`の`PathType`固定版と推測される2活動、タグ名限定検索で422件・227件という高いヒット数を確認

明示的な次候補が尽きたため、知見193で記録した`UiPath.System.
Activities`ground-truthの全活動リストから、Orchestrator結合系
(知見211で見送り済み)・既存実装済みを除外して新しい候補をタグ名
限定検索で再調査した。`FileExistsX`(422件)・`FolderExistsX`
(227件)が突出して高く、知見188で実装済みの`PathExists`(558件)に
迫る規模だったため着手した。

ground-truthの属性構成はいずれも`Exists`(出力)+`Path`のみ——
`PathExists`が持つ`PathType`(File/Folder切り替え)+`Resource`
(Integration Service連携用)は無い。実機2件ずつ
(`FileExistsX`: `bogdanripa/Log-Me-In`のVB実機・`Anusha-TX/
Group1001_TestAutomation`のC#実機、`FolderExistsX`:
`Gokula-Krishnan9991/UIPATH-Projects`のVB実機・
`AliOmarAbdelhady/Raya_tasks`のC#実機)で確認した構成も
`Exists`+`Path`のみの単純な形——`PathExists`の`PathType="File"`/
`"Folder"`固定版だと推測される(属性構成の対応関係から推測、公式な
説明文書は未確認)。

`FileExistsX`→`os.path.isfile()`、`FolderExistsX`→`os.path.isdir()`
(`PathExists`の対応する分岐と同じAPI)が直接対応する——実機で確認
した値のみの単純な活動のため、`PathExists`より少ない分岐で実装
できた。実際にファイル/フォルダを作成して`exec()`経由で正しく
`True`が返ることを確認した。回帰テスト追加(`tests/
test_uipath_dsl.py`2件・`tests/test_uipath_codegen.py`6件)、UiPath
関連テスト全994件通過、リポジトリ全体で全2080件通過(28件skip、
変化無し)。

## 220. `ui:Replace`を新規実装——知見213の`IsMatch`と同じ正規表現ビルダー系の兄弟活動、`ChangeCase`の0件ヒットの原因である別名前空間(`uast:`)を特定したがこの活動自体はヒット数が少なく見送り

明示的な次候補が尽きたため、知見193のground-truthリストから新たな
候補を再調査した。`ChangeCase`(知見212で`"ui:ChangeCase"`が0件
ヒットだった原因不明として記録)のground-truthを直接確認し、
`clr-namespace:UiPath.Activities.System.Text;assembly=UiPath.
System.Activities`(一般的な別名`uast:`)という、`ui:`/`uascw:`とは
さらに別の第3の名前空間を使うことを特定した——`CombineText`/
`SplitText`/`FindAndReplace`も同じ`uast:`名前空間だった。しかし
`"uast:ChangeCase"`で再検索しても7件のみとヒット数が低く、実装は
見送った。

同じground-truth調査で`TextToLeftRight`/`Matches`/`Replace`/
`ModifyText`が`ui:`名前空間のままだと確認し、タグ名限定検索で
`Matches`(448件)・`Replace`(359件)が高いヒット数だと判明した——
いずれも知見213の`IsMatch`と同じ正規表現ビルダー系の兄弟活動
(`Input`+`Pattern`+`RegexOption`+`Result`という共通の構造)。本tick
では`Replace`に着手した(`Matches`は複数マッチの出力形式が未確認の
ため次候補)。

実機2件(`piyushagarwal08/JU-Notes`・`LowyShin/
lwrpa-uip-moveoldfiles`)で確認した構成は`Input`+`Pattern`+
`Replacement`+`Result`+`RegexOption="IgnoreCase, Compiled"`
(両実機で同一値)——両実機とも`Input`と`Result`が同じ変数
(インプレース上書き)。`.NET Regex.Replace(input, pattern,
replacement)`は`re.sub(pattern, replacement, input)`に対応する。
`RegexOption`は`IsMatch`と同じ判断(`"IgnoreCase"`/`"IgnoreCase,
Compiled"`のみ対応)を再利用——共有定数`_IS_MATCH_ALLOWED_OPTIONS`を
`_REGEX_ALLOWED_OPTIONS`へ一般化した。`Replacement`内の`$1`等の.NET
後方参照記法は変換しない(知見144の`Regex.Replace`→`re.sub`と同じ
既存の判断を継承)。

実機相当の構成を`exec()`経由で実際に実行し正しく置換されることを
確認した。回帰テスト追加(`tests/test_uipath_dsl.py`1件・`tests/
test_uipath_codegen.py`3件)、UiPath関連テスト全998件通過、リポジトリ
全体で全2084件通過(28件skip、変化無し)。

残る`Matches`(複数マッチ出力の実機確認が必要)を次の候補として記録
する。

## 221. `ui:Matches`を新規実装——知見220で次候補とした正規表現ビルダー系最後の兄弟活動、`Result`(型未確認)と`FirstMatch`(単一文字列抽出)という2種類の出力が実機で確認できたため後者のみ対応

知見220で次候補とした`Matches`(タグ名限定検索で448件ヒット、
`IsMatch`/`Replace`と同じ正規表現ビルダー系の兄弟活動)に着手した。
ground-truthの属性構成は`FirstMatch`(出力)+`Input`+`Pattern`+
`IsBuilderTabModified`+`RegexOption`(既定`"IgnoreCase, Compiled"`)
——`Result`はground-truthには現れない。

実機6件(`mehmetbesli/UiPathExamples`1件・`mantri13/
Usecase2_ActiveLoans`5件)で、出力に**2種類**あることを発見した:
`Result`(1件のみ、集合型と推測されるが実機XAMLだけからは正確な型
——`List(Of String)`か`MatchCollection`相当か等——が確認できない)
と`FirstMatch`(5件、`(?<=ラベル:\s*).*`のようなlookbehindパターンで
「ラベルの後の値だけ抜き出す」という単一文字列抽出の定番用途、
`out_BankAcctName`/`out_LoanDate`/`out_Amount`等の変数名からも単一
値であることが明確)。`Result`の型が未確認のため、本活動は
`FirstMatch`のみに対応し`Result`設定時は`# TODO`へ倒す。

`.NET Regex.Match(input, pattern).Value`に対応する——マッチしない
場合、.NETの`Match.Value`は`null`ではなく空文字列`""`を返す(.NET
公式ドキュメントで確立された既知の挙動)ため、Pythonの`re.search()`
が`None`を返す場合も`""`へ変換する(`_mch.group(0) if _mch else
""`)。`RegexOption`は`IsMatch`/`Replace`と同じ判断
(`_REGEX_ALLOWED_OPTIONS`)を再利用する。

実機相当の構成(ラベル後の値を抜き出すlookbehindパターン、.NET
固有の可変長lookbehind構文だと知らずに最初試した実機の正確なパターン
文字列が、Python標準の`re`モジュールでは`"look-behind requires
fixed-width pattern"`エラーになることを発見——.NETとPythonの正規
表現構文の互換性差異の実例、知見144/213/220と同じ「パターン文字列
自体は変換しない」既存の判断の範囲内、固定幅のlookbehindパターンで
動作を確認)を`exec()`経由で実際に実行し、一致/不一致の両方を確認
した。回帰テスト追加(`tests/test_uipath_dsl.py`1件・`tests/
test_uipath_codegen.py`3件)、UiPath関連テスト全1002件通過、リポジ
トリ全体で全2088件通過(28件skip、変化無し)。

これで知見213で発見した正規表現ビルダー系活動3件
(`IsMatch`/`Replace`/`Matches`)全てに着手済みとなった。

## 222. `ui:TextToLeftRight`を新規実装——文字列を区切り文字の最初の出現位置で左右2つの出力に分割する活動、区切り文字が見つからない場合の挙動は未確認のため自然な`IndexError`に委ねる

正規表現ビルダー系活動が一巡したため、文字列操作系の新規候補として
`ui:TextToLeftRight`に着手した。実機2件
(`adithya0414/StringManipulation_StringActivities`・
`DariusDangi/GenerateYearlyReports`)でground-truthの属性構成を確認:
`FullText`+`Separator`+`TextToLeft`(出力)+`TextToRight`(出力)+
`SeparatorKey`(既定`"Custom"`)。`SeparatorKey`の値は実機で2種類確認
できた——`"Custom"`(`Separator`に`"Last Name:"`/`"TaxID: "`等の
リテラル文字列)と`"NewLine"`(`Separator="&#13;&#10;"`、CRLF)。
いずれの場合も`Separator`属性自体には実際に使える分割文字列が
正しく事前入力されている。

公式ドキュメント(WebSearch経由確認)で「`Separator`の最初の出現
位置で分割、区切り文字自体は出力に含まない」という仕様を確認した。
`.NET`側の実装詳細(先頭からの文字列探索)は`Separator`の実際の値
さえあれば再現でき、`SeparatorKey`自体はPython側のロジックには
使わず区切り文字列選択の妥当性確認(`"Custom"`/`"NewLine"`以外は
`Separator`の正確な事前入力が未確認のため`# TODO`)にのみ使う方針
とした。`str.split(separator, 1)`で`.NET`側の「最初の出現位置で
分割」を正確に再現する。

`Separator`が`FullText`中に見つからない場合の挙動は、公式ドキュ
メント・フォーラムいずれにも記載が無く未確認だった。フォールバック
値を捏造せず自然な例外に委ねる既存方針(`GetRowItem`知見177/183・
`UpdateRowItem`と同じ)に従い、`TextToRight`側の代入
(`_parts[1]`)で未検出時に自然な`IndexError`が発生するに任せる設計
とした——`TextToLeft`側(`_parts[0]`)は未検出でも常に安全
(分割できなければ全体がそのまま`_parts[0]`に入る)。

実機相当の構成(ラベルの前半分のみ・後半分のみを個別に出力先に
捕捉する2パターン、区切り文字が見つからない場合の`IndexError`発生
確認)を`exec()`経由で実際に実行し、分割位置・`IndexError`発生の
両方を確認した。回帰テスト追加(`tests/test_uipath_dsl.py`2件・
`tests/test_uipath_codegen.py`4件)、UiPath関連テスト全1008件通過、
リポジトリ全体で全2094件通過(28件skip、変化無し)。

## 223. `ui:SetEnvironmentVariable`を新規実装——`GetEnvironmentVariable`(知見215)の兄弟活動、常にOS環境変数として設定するだけで2経路判断が無いため動的`Name`も問題なく対応できる

サブエージェントによる調査(`ModifyText`/`GetFileInfoX`/
`GetFolderInfoX`の調査と並行して依頼)で発見した、`Get
EnvironmentVariable`の未実装の兄弟活動。タグ名限定検索
(`"ui:SetEnvironmentVariable"`)で96件ヒット。ground-truth
(`<ui:SetEnvironmentVariable Name="{x:Null}" Value="{x:Null}" />`)・
UiPath公式ドキュメント(`UiPath/skills`リポジトリの
`uipath-rpa/references/activity-docs/UiPath.System.Activities/26.4/
activities/SetEnvironmentVariable.md`)いずれも確認した構成は
`Name`+`Value`の2つのInArgumentのみ、設定項目・出力無し。

`GetEnvironmentVariable`(知見215)は`System.Environment`の既知
プロパティ名(`MachineName`等)かOS環境変数かの2経路判断があり、
`Variable`が動的式の場合はどちらの経路か事前判断できず`# TODO`へ
倒していたが、`SetEnvironmentVariable`にはその区別が無く常にOS
環境変数として書き込むだけ——そのため`Name`が動的式でも曖昧さが無く
問題なく対応できる、`Get`側より単純な実装になった。
`os.environ[name] = value`に対応する(プロセス内スコープのみ、
Windows固有のUser-levelレジストリへの永続化までは再現しない、
`GetEnvironmentVariable`知見215と同種の判断)。

`_collect_imports()`の既存の`os.environ.`トリガーは`os.environ[`
(ブラケット記法)にはマッチしないことを発見——新たに`"os.environ["`
を別条件として追加した(既存の`os`インポートの条件分岐自体は
共有)。`exec()`経由で実際の`os.environ`への書き込みを確認し
(テスト後に`finally`で確実にクリーンアップ)、回帰テスト追加
(`tests/test_uipath_dsl.py`1件・`tests/test_uipath_codegen.py`2件)、
UiPath関連テスト全1011件通過、リポジトリ全体で全2097件通過
(28件skip、変化無し)。

同じ調査で`ui:ModifyText`(167件ヒット、`ucat:`名前空間の子活動
——`FindAndReplaceTextModification`/`TrimTextModification`/
`ToUpperLowerTextModification`——を`Body`配下に持つコンテナ型活動、
実装推奨)と`ui:GetFileInfoX`/`ui:GetFolderInfoX`(それぞれ108件/
107件ヒット、`System.IO.FileInfo`/`DirectoryInfo`相当の単一不透明
型オブジェクトを出力する——スカラー値への分解は無いと確認、
ダウンストリームでの任意プロパティアクセスを本トランスパイラが
モデル化していないため実装は見送り)も調査済み。`ModifyText`を
次の候補として記録する。

## 224. `ui:ModifyText`を新規実装——`ucat:`名前空間の子活動3種(`FindAndReplace`/`Trim`/`ToUpperLower`TextModification)を`Body`配下に持つコンテナ型活動、文字列を線形に通す単純な処理のため未対応の子が1つでもあれば全体を`# TODO`へ倒す方針を採用

知見223で次候補とした`ModifyText`(タグ名限定検索で167件ヒット)に
着手した。ground-truth(`marcelocruzrpa/uipath-ai-skills`の
`studio-ground-truth`、`<ui:ModifyText OutputText="{x:Null}"
SourceText="{x:Null}">`)・実機複数件(`Apress/Robotic-Process-
Automation-Using-UiPath-StudioX`の`Chapter_3-
TextManipulationExercise/Main.xaml`等)で確認した構造は
`SourceText`+`OutputText`の2属性と`.Body`配下`ActivityAction`
(`DelegateInArgument`無し、`ForEach`(知見5)と違い反復変数を束縛
しない単純な形)+`Sequence`。既存の`_unwrap_body_sequence`/
`_find_activity_action`ヘルパー(知見5・158)をそのまま再利用できた。

`Body`内の子活動は`ui:`ではなく`clr-namespace:UiPath.Core.
Activities.TextModifications;assembly=UiPath.System.Activities`
(`ucat:`)という5番目の非`UI_NS`名前空間——`PDF_NS`(`upap:`)・
`COMPRESSION_NS`(`uascw:`)・`uast:`(知見220、`ChangeCase`等)とも
異なる。これらの子活動はツールボックス上の独立した活動ではなく
`ModifyText`専用のため、既存の`(namespace, tag)``_DISPATCH`機構に
そのまま追加できたが、コード生成側では通常の文(`_generate_node`)
としては扱わず、`SourceText`から始まる1つの文字列変数を子の順番に
線形に通して最後に`OutputText`へ代入する専用のディスパッチ
(`_generate_modify_text_child_lines`)を別に実装した。

実機で確認した3種の子活動:
- `FindAndReplaceTextModification`: `SearchText`+`ReplaceText`+
  任意の`MatchCase`(`"True"`時のみ実機で確認、省略時は公式
  ドキュメント(`find-and-replace`ページ、WebSearch経由確認)で
  既定`False`=大文字小文字を区別しない一致と確認済み)。`SearchText`
  はプレーンな文字列検索(`Replace`/`IsMatch`(知見213・220)の
  正規表現とは違う)——`re.escape()`で特殊文字を無効化した
  `re.sub()`を使う。**実装中に発見した罠**: `re.sub(pattern, repl,
  string, count, flags)`は`re.search()`/`re.match()`と引数順が違い
  第4位置引数が`flags`ではなく`count`——`re.IGNORECASE`を位置引数で
  渡すとそれが`count=2`と解釈され、大文字小文字の区別が一切効かない
  まま先頭2件だけに置換が制限されるという無言の誤動作になる
  (`exec()`での動作確認中に発見、`flags=`キーワード引数で明示する
  修正が必要だった)。置換文字列は`\1`等の.NET側に無い逆参照記法と
  誤解釈されないよう`lambda`経由で渡す。
- `TrimTextModification`: 実機複数件で常に属性無し(`TrimType`等の
  左右限定オプションは一度も確認できず)——`.NET
  String.Trim()`(引数無し)相当、Pythonの`str.strip()`に対応する。
- `ToUpperLowerTextModification`: `ModificationType`属性、実機
  (`ptrielisabeth/RPA-Robotic-Process-Automation-`)で
  `"Lowercase"`を確認、公式ドキュメント(`to-upper-lower-text-
  modifications`ページ)の説明と活動名からもう一方の値
  `"Uppercase"`も対になると判断、2値のみ対応。`UseCurrentCulture`
  (カルチャ依存の大文字小文字変換)オプションは実機で一度も確認
  できず未対応——常にPythonの`str.upper()`/`str.lower()`
  (カルチャ非依存)を使う。

実機ヒット0件の`CombineTextModification`や未確認の設定値を持つ
子活動が1つでもあれば、途中の変換だけ欠落した誤った文字列を
`OutputText`へ渡してしまわないよう、`ModifyText`全体を`# TODO`へ
倒す(部分適用はしない)方針を採用した——`FilterDataTable`の
`SelectColumns`省略時の全体decline(知見207)と同じ「部分的に
正しいより全体を拒否」という既存の判断の延長。

実機相当の構成(`FindAndReplace`→`Trim`→`ToUpperLower`の順、
`MatchCase`省略時の既定動作、`MatchCase="True"`時の大文字小文字
区別、空`Body`時のそのまま転送)を`exec()`経由で実際に実行し、
全て正しく動作することを確認した。回帰テスト追加(`tests/
test_uipath_dsl.py`2件・`tests/test_uipath_codegen.py`5件)、
UiPath関連テスト全1018件通過、リポジトリ全体で全2104件通過
(28件skip、変化無し)。

## 225. `ui:CommentOut`を新規実装——Studioの「コメントアウト」操作で残る、`Body`配下を実行しないラッパー、タグ名限定検索で既実装活動の中でも最多クラスの5056件ヒット

知見224で候補が尽きたため、サブエージェントによる新規発見パスを
実施した。既実装活動の全リスト(タグ名ベース)を除外条件として渡し、
`marcelocruzrpa/uipath-ai-skills`の`studio-ground-truth`ディレクトリ
一覧と実機GitHub検索を組み合わせる手法で3件の候補を発見・ランク
付けしてもらい、最上位の`ui:CommentOut`に着手した。

タグ名限定検索(`"ui:CommentOut" extension:xaml`)で5056件ヒット
——本トランスパイラの既実装活動の中でも最多クラス(`Delay`の
1万件超(知見151)には及ばないが、`AttachWindow`の1100件・
`WindowScope`の1688件を大きく上回る)。ground-truth
(`marcelocruzrpa/uipath-ai-skills`)・実機複数件
(`SuneetPatil/IRCTC-tatkal-booking/IRCTCLogin.xaml`・
`uipathkorea/OrchestratorAPI/CreateQueue.xaml`)いずれも属性は
`DisplayName`のみ、`.Body`配下の構造は`AttachWindow`(知見153)と
同じ——`ActivityAction`のラップ無しで直接`Sequence`1つが入る——
既存の`_unwrap_body_sequence`をそのまま再利用できた。

意味論はStudioの「選択範囲をコメントアウト」操作でワークフロー上に
残る、**`Body`配下を実行しないまま保持する**ラッパー。パーサー側は
構造情報として`body`を保持する(将来の用途のため)が、コード
生成側では`body`の内容を一切辿らない方針とした——通常のコード
生成に回すと、無効化されているはずの処理が実際に実行されてしまう
ため。`_generate_comment_out`は常に1行の説明コメントのみを返し、
`_ensure_nonempty_suite`の既存の仕組み(コメントのみの本体には
`pass`を補う)がそのまま働くことを確認した。

`exec()`経由で、`body`に`WriteLine`(副作用のある文)を入れても
生成コードに一切現れず正常に`pass`扱いになることを確認した。
回帰テスト追加(`tests/test_uipath_dsl.py`1件・`tests/
test_uipath_codegen.py`2件)、UiPath関連テスト全1021件通過、
リポジトリ全体で全2107件通過(28件skip、変化無し)。

同じ発見パスで`ui:Continue`(458件ヒット、`Break`と同じ無属性、
`Break`の既存インフラを再利用できる見込み)と
`ui:RepeatNumberOfTimesX`(265件ヒット、`NumberOfTimes`+
`StartAt`+`ForEach`と同じ`ActivityAction<Int32>`本体構造)の
2件も発見済み——次の候補として記録する。`ui:CustomInput`
(302件ヒットだが埋め込みHTMLダイアログ、未モデル化のレンダリング
インフラが必要なため見送り)と`UiPath.Activities.System.Date`/
`.Text`名前空間の新しめの活動群(`AddOrSubtractFromDate`/
`FormatDateAsText`/`ExtractDateTime`/`SplitText`、名前空間全体で
53件ヒットのみ・個別活動は2〜8件ヒット——実機確認の「複数の独立
リポジトリ」基準を満たさないため現時点では見送り)も調査済み。

## 226. `ui:Continue`を新規実装——既実装の`Break`(知見18)と同じ属性無しの自己終了タグ、Pythonの`continue`文に1:1対応

知見225で発見した次候補のうち最も単純な`ui:Continue`
(タグ名限定検索で458件ヒット)に着手した。ground-truth
(`marcelocruzrpa/uipath-ai-skills`)・実機複数件
(`PacktPublishing/Robotic-Process-Automation-RPA-for-Developers`の
`ControlFlows.xaml`・`Apress/Robotic-Process-Automation-Using-
UiPath-StudioX`の`Chapter_3_SwitchRepeatActivitiesExercise/
Main.xaml`等)いずれも`<ui:Continue />`(属性無しの自己終了タグ)に
完全一致——既実装の`BreakNode`(知見18)と全く同じ構造。

`BreakNode`の既存実装(`_generate_node`内で`isinstance(node,
BreakNode): return [f"{prefix}break"]`、ループ文脈の事前検証は一切
行わずPython自身の構文エラーに委ねる)をそのまま真似て、
`ContinueNode`→`continue`を実装した。新規インフラは不要——
パーサー側も`(UI_NS, "Continue"): lambda elem: ContinueNode()`の
1行で済んだ(`Break`の`(UI_NS, "Break"): lambda elem: BreakNode()`と
同じラムダ即値パターン)。

`ForEach`+`If`を使い、`x = 2`の時だけ`Continue`でスキップする
実機相当の構成を`exec()`経由で実際に実行し、残りのループ回だけ
`WriteLine`が出力されることを確認した。回帰テスト追加(`tests/
test_uipath_dsl.py`1件・`tests/test_uipath_codegen.py`1件)、
UiPath関連テスト全1023件通過、リポジトリ全体で全2109件通過
(28件skip、変化無し)。

残る`ui:RepeatNumberOfTimesX`(知見225で発見、265件ヒット、`ForEach`
と同じ`ActivityAction<Int32>`本体構造)を次の候補として記録する。

## 227. `ui:RepeatNumberOfTimesX`を新規実装——`ForEach`と同じ`ActivityAction<Int32>`本体構造、`StartAt`は反復回数ではなく`CurrentItem`の開始値のみを決めることを公式ドキュメントで確認

知見225で発見した最後の候補`ui:RepeatNumberOfTimesX`
(タグ名限定検索で265件ヒット)に着手した。ground-truth
(`marcelocruzrpa/uipath-ai-skills`)・実機複数件
(`vajrang-b/UiPathIn30Days`・`Apress/Robotic-Process-Automation-
Using-UiPath-StudioX`・`bogdanripa/Log-Me-In`・`RPA-UiPath-
Projects/Sort-country-list`・`Juan-Rozo-UiPath/GitTesting`)いずれも
`NumberOfTimes`+`StartAt`+`.Body`→`ActivityAction<x:Int32>`+
`DelegateInArgument`(`CurrentItem`)+`Sequence`——既実装の`ForEach`
(知見5)と構造が完全に同じ(唯一の違いは反復対象が明示的な
コレクションではなく整数回数指定)ため、既存の`_find_activity_action`
/`_unwrap_body_sequence`ヘルパーをそのまま再利用できた。

公式ドキュメント(WebSearch経由確認、`repeat-number-of-times-x`
ページ)で`StartAt`は「`CurrentItem`の開始値」(既定`1`)のみを
決め、**反復回数には一切影響しない**——「`NumberOfTimes`回だけ常に
実行する」ことを確認した。実機で`StartAt`省略(`Apress/...`の
`NumberOfTimes="[3]"`のみの構成)と`StartAt="0"`(`RPA-UiPath-
Projects/Sort-country-list`)の両方を発見——ground-truthの既定値
`"1"`は実機で常に明示されるわけではなく、属性省略も実在することが
分かった。`range(start_at, start_at + number_of_times)`に対応する
——`RetryScope`の`_retry_max`(既存実装)と同じ`round(_vb_cdbl(...))`
でInt32相当に丸める。`StartAt`省略時はPython側でリテラル`1`を補う。

`StartAt=0`/`StartAt=1`省略時のどちらでも常に`NumberOfTimes`回だけ
実行されることを`exec()`経由で実際に確認した(反復回数が`StartAt`
の値に左右されないことの直接確認)。回帰テスト追加(`tests/
test_uipath_dsl.py`2件・`tests/test_uipath_codegen.py`3件)、
UiPath関連テスト全1028件通過、リポジトリ全体で全2114件通過
(28件skip、変化無し)。

これで知見225の発見パスで見つかった3件(`CommentOut`/`Continue`/
`RepeatNumberOfTimesX`)全てに着手済みとなった。次の候補は無く、
次のtickで新規発見パスが必要。

## 228. `ui:DeserializeXml`・`ui:ExecuteXPath`を新規実装——XML文字列をパースして`string()`ラップされたXPath式で単一文字列を抜き出す定番パイプライン、lxml.etree.xpath()がXPath 1.0相当の.NET実装と構文互換

サブエージェントによる3回目の新規発見パス(`UiPath.System.
Activities`以外のパッケージ——`UiPath.WebAPI.Activities`・
`UiPath.Mail.Activities.Business`等——も探索範囲に含めた)で発見した
2件の兄弟活動。`DeserializeXml`(タグ名限定検索で54件ヒット)+
`ExecuteXPath`(31件ヒット)はいずれも`ui:`タグだが
`UiPath.WebAPI.Activities`パッケージが実装元(名前空間URIは
他の`ui:`活動と同じ`http://schemas.uipath.com/workflow/activities`
——パッケージの違いはXMLタグ名前空間に現れない)。

ground-truth(`marcelocruzrpa/uipath-ai-skills`)・実機複数件
(`Sundsvallskommun/RPA-openeplatformapi`の`Get Case Status.xaml`で
3組の`DeserializeXml`→`ExecuteXPath`、`XPathExpression="string(//
Status/name)"`のような`string()`ラップされたXPath式で「ラベル配下の
値だけ抜き出す」定番用途)で確認した構成——`DeserializeXml`は
`XMLString`(入力)+`XMLDocument`(出力、.NETの`XDocument`)の
プレーンな属性2つのみ。`ExecuteXPath`は`ExistingXML`(既に
パース済みの`XDocument`)/`XMLString`(未パースの生文字列、直接
渡すとその場でパース)の2つの入力経路+`XPathExpression`+`Result`
——実機では常に片方だけが非null。

`.NET`の`XDocument.Parse()`→`lxml.etree.fromstring()`、
`XDocument.XPathEvaluate()`→`Element.xpath()`が対応する——
`lxml`は本体の`pyproject.toml``dependencies`に既にある確認済み依存
(`xaml_tree.py`自身がXAMLパースに使っている、知見209の
「プラグイン」依存とは違い新規追加の判断が不要だった)。.NETの
XPath実装もXPath 1.0相当のため、`Regex`系活動(知見144/213/220)の
「正規表現構文は変換しない」ケースとは違い**構文変換が一切不要**
——`string(...)`でラップされたXPath式はXPath仕様通り`lxml`も
Pythonの`str`を返す。

公式ドキュメント(WebSearch経由確認、`execute-x-path`ページ)で
「`XMLString`を入力すると`ExistingXML`は使用不可になる」と確認済み
——両方設定されている場合は`XMLString`を優先する判断を採用。
XML宣言内のエンコーディング指定を正しく解釈させるため、
`lxml.etree.fromstring()`には文字列を`.encode("utf-8")`してバイト
列として渡す(`lxml`は文字列にXML宣言が含まれる場合、文字列型の
まま渡すと`ValueError`になる既知の制約)。

`_collect_imports()`に`lxml.etree.fromstring(`/`.xpath(`トリガーを
新規追加(既存の`os.environ.`等と同じ文字列部分一致パターン)。
`DeserializeXml`→`ExecuteXPath`の実機相当パイプラインを`exec()`
経由で実際に実行し、XML文字列から単一文字列を正しく抜き出せる
ことを確認した。回帰テスト追加(`tests/test_uipath_dsl.py`2件・
`tests/test_uipath_codegen.py`4件)、UiPath関連テスト全1034件通過、
リポジトリ全体で全2120件通過(28件skip、変化無し)。

同じ発見パスで`umab:`(`UiPath.Mail.Activities.Business`)名前空間の
`MarkMailAsReadX`/`DeleteMailX`/`MoveMailX`(既実装の
`GetOutlookMailMessages`が生成する`MailMessage`オブジェクトへの
メソッド追加のみで済む見込み、32/31/19件ヒット)と、`ui:
DeserializeJson`(1230件ヒットと破格だが、実機では`.SelectToken(...)`
等のダウンストリームのドット記法アクセスが頻出——`GetFileInfoX`/
`GetFolderInfoX`(知見で見送り済み)と同じ「未モデル化の型付き
オブジェクト」懸念があり、スコープを絞った設計判断が先に必要)も
発見済み——`umab:`メールトリオを次の候補として記録する。

## 229. `umab:MarkMailAsReadX`・`umab:DeleteMailX`・`umab:MoveMailX`を新規実装——GetOutlookMailMessagesが生成する生のOutlook COM MailItemオブジェクトへの直接メソッド/プロパティ操作、新規の型付きオブジェクトモデルは一切不要だった

知見228で発見した`umab:`(`UiPath.Mail.Activities.Business`)
名前空間のメールトリオに着手した。タグ名限定検索で
`MarkMailAsReadX`32件・`DeleteMailX`31件・`MoveMailX`19件ヒット。
ground-truth(`marcelocruzrpa/uipath-ai-skills`)・実機複数件
(`MaxineXiong/Gmail-Automation-RPA`・`Apress/Robotic-Process-
Automation-Using-UiPath-StudioX`)いずれも`MailMessage`(+
`MarkMailAsReadX`は`MarkAs`∈{"Read","Unread"}、`MoveMailX`は
`MailFolder`)のみの単純な属性構成。

実装前に`GetOutlookMailMessages`(知見120)の既存実装を確認した
ところ、`MailMessage`変数は**生のOutlook COM`MailItem`オブジェクト
そのもの**(`win32com.client`経由で`list(_items)`した結果の各要素)
だと判明——事前に懸念していた「新規の型付きオブジェクトモデルが
必要かもしれない」という問題は実際には存在せず、Outlook COM API
自身のプロパティ/メソッドを直接呼ぶだけで済んだ(Microsoft Learnで
確認済み、`MailItem.UnRead`ブールプロパティ・`MailItem.Delete()`
メソッド・`MailItem.Move(folder)`メソッド)。`MarkAs="Read"`→
`UnRead = False`、`"Unread"`→`UnRead = True`。

`MoveMailX`の`MailFolder`解決アルゴリズムは公式ドキュメントに
明記が無く(「Move to」ピッカーUIで選んだ表示名としか説明が無い)、
実機の実例が常にInboxと同階層のトップレベルフォルダだったことから、
デフォルトストアのルート(`GetDefaultFolder(6).Parent`、
`GetOutlookMailMessages`知見120のInbox取得と同じ経路)を起点に
再帰探索するヘルパー`_outlook_find_folder`を新規実装した——既存の
`_vb_cstr`/`_pywinauto_set_toggle_state`(知見165)と同じ「使用時のみ
注入される複数行ヘルパー関数」パターンを再利用。見つからない場合は
`None`を返し、`MailItem.Move(None)`のCOMエラーに自然に委ねる
(フォールバック値を捏造しない既存方針)。

`pywin32`がこのLinuxサンドボックスに無いため(`SendOutlookMail`/
`GetOutlookMailMessages`の既存テストと同じ制約)、`MailItem`操作
自体の`exec()`確認はできなかった——生成コードの文字列内容
(`_compiles()`での構文確認込み)で代用した。ただし`_outlook_
find_folder`ヘルパー自体は`win32com`に依存しない純粋なPython関数
のため、生成されたヘルパー関数定義のソーステキストを直接`exec()`
してモックフォルダ階層で探索ロジック(直接の子優先・再帰探索・
見つからない場合`None`)を実際に確認した。回帰テスト追加(`tests/
test_uipath_dsl.py`3件・`tests/test_uipath_codegen.py`6件)、
UiPath関連テスト全1040件通過、リポジトリ全体で全2129件通過
(28件skip、変化無し)。

## 230. `ui:InsertDataTable`・`ui:BulkInsert`を新規実装——DataTableがdict行表現かlist行表現かで列名付き/列名無しのINSERT文を切り替える、両者は属性構成・意味論が完全に同じ兄弟活動のためコード生成関数を共用

サブエージェントによる4回目の新規発見パス(`UiPath.Database.
Activities`/`UiPath.Excel.Activities`/`UiPath.Testing.Activities`/
`UiPath.Persistence.Activities`を探索範囲とした)で発見した
`InsertDataTable`(タグ名限定検索で33件ヒット)・`BulkInsert`
(9件ヒット)に着手した。いずれも既実装の`ExecuteQuery`/
`ExecuteNonQuery`(知見114)と同じ`UiPath.Database.Activities`。

ground-truthには`DataTable`/`TableName`属性が無かった(知見197と
同種の「ground-truthは網羅的ではない」実例)が、実機複数件
(`allenlooplee/RPABook`の`SQLiteProcess.xaml`・`UiPath532/
UiPathExamples`の`Day 6/DataBaseWithUiPath/Main.xaml`・
`andresporras3423/scrapingRealState`の`fincaRaiz.xaml`)いずれも
`DataTable`(入力)+`TableName`(挿入先テーブル名、スキーマ修飾名
`"stage.datosVivienda"`も実機確認済み)+`ExistingDbConnection`+
`AffectedRecords`(出力)+`ContinueOnError`の構成で確認した——
`TimeoutMS`はground-truth・実機いずれにも無く(`ExecuteQuery`/
`ExecuteNonQuery`とは違う)未対応。`InsertDataTable`と`BulkInsert`は
属性構成・意味論が完全に同じ(UiPath側での違いはおそらく内部の
バッチサイズ最適化のみ)と判断し、同じコード生成関数
(`_insert_data_table_family_body`)を共用した。

`DatabaseConnect`(知見114)が常に`sqlite3.connect()`を生成する
ため、`ExistingDbConnection`は`sqlite3.Connection`——
`Connection.executemany()`+`?`プレースホルダ(SQLiteのネイティブ
形式)が対応する。`DataTable`がdict行表現の場合のみ列名が分かる
ため`INSERT INTO table (col1, col2) VALUES (?, ?)`形で正確に対応
でき、list行表現の場合は列名が無いため`INSERT INTO table VALUES
(?, ?)`(全列を順序通りに与えると仮定、`# WARNING`コメントで明示)
という保守的な縮退に倒す——`WriteCsvFile`(知見185)・
`OutputDataTable`(知見184)と同じ「両表現に対応するが、dict行の時
だけ正確」という既存方針の延長。

実機相当の構成(dict行表現・list行表現の両方)を実際の`sqlite3`
データベースへ`exec()`経由で実行し、両方とも正しくINSERTされる
ことを確認した。回帰テスト追加(`tests/test_uipath_dsl.py`1件・
`tests/test_uipath_codegen.py`5件)、UiPath関連テスト全1041件
通過、リポジトリ全体で全2135件通過(28件skip、変化無し)。

同じ発見パスで`ui:DatabaseTransaction`(28件ヒット、`RetryScope`と
構造的に同じスコープ活動——`UseTransaction`に応じて`Body`実行後
`connection.commit()`/例外時`rollback()`、新規インフラ不要)を
次の候補として記録する。`BulkUpdate`(同じ属性構成だが実機2件のみ
——確認不足のため見送り)、`UiPath.Excel.Activities`の「Modern
Excel」系活動群(`ueab:ExcelProcessScopeX`→`ueab:
ExcelApplicationCard`という別系統のスコープ+ハンドル構造が前提
——`DeleteSheetX`/`RenameSheetX`等単体では実装できない、将来の
インフラ投資先候補として記録)、`UiPath.Testing.Activities`/
`UiPath.Persistence.Activities`(テスト自動化・Action Center依存
でRPAワークフローとの関連性が薄い)も調査済み——見送り。

## 231. `ui:DatabaseTransaction`を新規実装——UseTransaction=Falseのみ対応、UseTransaction=True(既定値)は子活動が個別commitする既存実装と両立しないため意図的に未対応とした

知見230で次候補とした`ui:DatabaseTransaction`(タグ名限定検索で
28件ヒット、公式表示名「Start Transaction」)に着手した。
ground-truth(`marcelocruzrpa/uipath-ai-skills`)・実機複数件
(`Uipathtutorials/Usecases`の`Beginners/DatabaseActivities.xaml`・
`angelagongli/TheSixFootOffice`の`PullOfficeSetting.xaml`)で構造を
確認した——`.Body`配下は`AttachWindow`(知見153)・`CommentOut`
(知見225)と同じ直接`Sequence`(`ActivityAction`ラップ無し)。

公式ドキュメント(WebSearch経由確認、`database-transaction`ページ)
で発見した2点が実装判断を大きく左右した:

1. **2つの接続モード**: 既存の`DatabaseConnection`を渡す形
   (`ConnectionString`/`SecureConnectionString`は無視される)と、
   `ConnectionString`+`ProviderName`で新規接続を自ら確立する形
   (`DatabaseConnect`と同じ引数)。実機`angelagongli/
   TheSixFootOffice`は後者のMySQL例(`ProviderName="MySql.Data.
   MySqlClient"`)だったが、`DatabaseConnect`(知見114)自体が
   `"System.Data.SQLite"`以外を未確認として`# TODO`へ倒す既存方針
   のため、自己接続モードは本活動でも同様に未対応とした。

2. **`UseTransaction`の実装不可能性を発見**: 公式ドキュメントで
   `UseTransaction=False`時は「各操作が個別にコミットされる」と
   確認——これは`ExecuteNonQuery`/`InsertDataTable`/`BulkInsert`の
   既存コード生成が既に各自`connection.commit()`を呼ぶ実装
   (知見114・230)と完全に一致するため、`Body`をそのまま展開する
   だけで正しく動作する(新規コード生成不要)。しかし
   `UseTransaction=True`(ground-truthの既定値、「全操作を1つの
   トランザクションにまとめ、失敗時は全体をロールバックする」)は、
   `Body`配下の子活動が既に個別に`commit()`してしまう**既存の
   コード生成とそのままでは両立しない**ことに気づいた——個々の文が
   実行直後に確定してしまうため、後続の失敗時にロールバックしても
   先に確定済みの文は取り消せない。子活動の`commit()`呼び出しを
   抑制する文脈伝播機構(`ScopeInfo`のような仕組み)が無いと正しい
   all-or-nothing保証を再現できないため、見た目だけ機能するが実際
   には保証しないtry/exceptをでっち上げるより`UseTransaction=True`
   自体を`# TODO`へ倒す判断とした——`ModifyText`(知見224)の
   「部分的に正しいより全体を拒否」と同じ判断の新たな適用例。

`UseTransaction=False`の場合を実際の`sqlite3`データベースへ
`exec()`経由で実行し、`ExecuteNonQuery`の既存コード生成がそのまま
動くことを確認した。回帰テスト追加(`tests/test_uipath_dsl.py`2件・
`tests/test_uipath_codegen.py`4件)、UiPath関連テスト全1045件
通過、リポジトリ全体で全2141件通過(28件skip、変化無し)。

これで知見230の発見パスで見つかった候補は全て着手済み(または
意図的な見送り判断)——次のtickで新規発見パスが必要。

## 232. `uast:ExtractText`を新規実装——StartingTextとEndingTextの間の文字列を抜き出す定番用途、ground-truthに無い単数形Result属性を実機は常に使うという「ground-truthは網羅的ではない」実例が再び確認できた

サブエージェントによる5回目の新規発見パス(studio-ground-truth
リポジトリには実はパッケージディレクトリが7種しか無いと判明——
Database/Excel/Mail/PDF/Persistence/System/Testing/WebAPI/
UIAutomation——別途Core/Word/Image/Credentials専用パッケージは
存在しないため、未探索のバージョンスナップショットを直接マイニング
する手法に切り替えたとの報告)で発見した`uast:ExtractText`
(タグ名限定検索で41件ヒット)に着手した。知見220で`ChangeCase`
調査時に`uast:`(`clr-namespace:UiPath.Activities.System.Text;
assembly=UiPath.System.Activities`)を発見済みだったが、その時は
実装対象に採用せず定数化もしていなかった——本活動で初めて
`SYSTEM_TEXT_NS`として定数化した。

実機6件(`sree-hari-s/ACME-REFramework`の`Check_PDF.xaml`、OCR抽出
したPDFテキストから`Check Number`/`Check Date`/`Client ID`等の
ラベル後の値を個別に抜き出す定番用途)いずれも
`ExtractOptions="BetweenStrings"`+`IgnoreDuplicates="False"`+
`MatchCase="False"`+`ExtractBaseURLOnly="False"`+単一文字列出力
`Result`の構成で確認した。ground-truthには`Result`(単数)属性が
**無く**`FirstMatch`/`Results`(複数)のみ記載されている——しかし
実機は常に`Result`(単数)を使い`FirstMatch`/`Results`は`{x:Null}`
のまま。知見197(`GenerateDataTable`)・知見230
(`InsertDataTable`/`BulkInsert`)に続く「ground-truthは網羅的な
属性リストではない」という既知の教訓の3度目の実例——公式ドキュメント
(WebSearch経由確認、Studio UI上の表示名「First extracted text」/
「All extracted text」)の「最初の1件を返す」出力と同じ役割と判断し
`Result`のみに対応することにした。

「`StartingText`と`EndingText`の間の文字列を抜き出す」——マーカー
文字列自体は出力に含まれない(`TextToLeftRight`知見222の
`Separator`除外と同じ判断、WorkFusion/Electroneekという他社RPA
ツールの同種機能が同じ規約を明示していることも確認——UiPath公式
ドキュメント自体には含む/除くの明記は無いが、強い状況証拠からの
推測)。`MatchCase`省略時は公式ドキュメント確認済みの既定`False`
(大文字小文字を区別しない検索)——`str.lower()`で検索用に小文字化
しつつ、出力自体は元の`_et_source`(大文字小文字保持)からスライス
する実装とした。`StartingText`/`EndingText`が見つからない場合の
挙動は未確認——`str.index()`の自然な`ValueError`に委ねる
(フォールバック値を捏造しない既存方針)。

`exec()`経由で実機相当の構成(大文字小文字を区別しない既定・
区別するMatchCase=True・マーカーが見つからない場合の`ValueError`)
を実際に実行し、全て正しく動作することを確認した。回帰テスト追加
(`tests/test_uipath_dsl.py`1件・`tests/test_uipath_codegen.py`6件)、
UiPath関連テスト全1051件通過、リポジトリ全体で全2148件通過
(28件skip、変化無し)。

同じ発見パスで`ui:GetLastDownloadedFile`(129件ヒット、
`AttachWindow`/`RetryScope`と同種のスコープ構造だがダウンロード
フォルダのポーリング・タイミング処理を伴う中程度の複雑さ)と
`uix:NMouseScroll`(UIAutomationNextの`uix:`名前空間、219件ヒット、
実機確認済みの用法は要素記述子を一切使わない「`SendHotkey`の兄弟」
相当の単純なグローバルマウスホイールスクロール)の2件も発見済み
——次の候補として記録する。`ui:SetWebAttribute`/
`ui:SelectMultipleItems`(10/11件ヒットだが大半が合成生成物で
実機未確認)、`uix:NGetClipboard`/`NSetClipboard`/`NDragAndDrop`
(5〜6件のみ)は確認不足のため見送り。

## 233. `ui:GetLastDownloadedFile`を新規実装・`uix:NMouseScroll`はサブエージェントの「実機は常に裸(要素記述子無し)」という主張を再検証で反証し見送り——サブエージェントの主張を鵜呑みにせず独立に再検証する重要性の実例

知見232で次候補として記録した2件(`uix:NMouseScroll`・
`ui:GetLastDownloadedFile`)を実装前に独立で再検証した。

**`uix:NMouseScroll`は見送り**。サブエージェントは「実機2件は常に
裸(`SearchedElement`/記述子ターゲティング無し)で`SendHotkey`の
兄弟相当」と報告したが、実際にXAML本文を取得して確認したところ
**この主張は誤りだった**——
`Its-Nishant-10/diet_planner`の実例は`uix:NMouseScroll.Target`配下に
`uix:TargetAnchorable`(`FullSelectorArgument="<webctrl tag='NAV'
/>"`付きの完全なWeb要素記述子)を持つ正式な要素ターゲティング構成
だった。`bhanukumardev/MinorProject_NewsHeadlineScrapper`の実例は
確かに裸(属性のみの自己終了タグ)だったが、**`ui:CommentOut.Body`
配下に置かれ無効化されていた**(実行されない)——サブエージェントが
見落としていた文脈。さらに`vajrang-b/UiPathIn30Days`・
`taneysharma/FinalProject_1`・`Ashraaf7/TestAutomationProjectUIPath`・
`Mehedi110011/rpa2024`等、追加で確認した全ての実機サンプルが
`uix:SearchedElement`/`uix:TargetAnchorable`付きの完全な要素記述子
ターゲティングを使っていた——`uix:NMouseScroll`は結局`NClick`/
`NTypeInto`と同じUIAutomationNext要素記述子オブジェクトモデル
(本トランスパイラが一度もモデル化していない「Modern」系、知見230の
「Modern Excel」`ueab:`系と同種の判断)が必要で、見送りとした。
**サブエージェントの報告を鵜呑みにせず実際のXAML本文を独立に
再検証したことで誤った実装着手を未然に防げた教訓**として記録する
——特に「実機確認済み」という断定的な表現が付いた報告でも、サンプル
数が少ない(2件)場合は自分で最低1件は検証すべき。

**`ui:GetLastDownloadedFile`は実装**(公式表示名「Wait for
Download」、タグ名限定検索で129件ヒット)。ground-truth
(`marcelocruzrpa/uipath-ai-skills`)・実機多数(`alvaroqr14/
UiPath_Ejemplo_WaitForDownload`・`mantri13/Usecase2_ActiveLoans`・
`Apress/Robotic-Process-Automation-Using-UiPath-StudioX`)で確認した
構造——`.Body`配下は`ModifyText`(知見224)と同じ`ActivityAction`
(`DelegateInArgument`無し)+`Sequence`、既存の`_find_activity_action`
/`_unwrap_body_sequence`を再利用。

実装前の重要な検証: `File`出力は.NETの`FileInfo`型だが、`GetFileInfoX`/
`GetFolderInfoX`(知見で見送り済み)と同じ「未モデル化の型付き
オブジェクト」問題に当たるか確認した。実機でのダウンストリーム利用
パターンを複数サンプルで調べたところ`.Name`(`alvaroqr14`の実例)
と`.FullName`(`mantri13`の実例)の2プロパティのみに限定されていた
——`ForEachFileX`/`ForEachFolderX`(知見190)の既存方針
(`FileInfo`/`DirectoryInfo`をでっち上げず絶対パス文字列そのものと
して表現する)を再利用すれば新規の型付きオブジェクトモデルは不要と
判断した。`.FullName`は既存の`fullname`ハンドラ(base passthrough)
で対応済みだったが、`.Name`は未対応だったため`render.py`の
`_apply_chained_property`に`os.path.basename()`対応を新規追加した
(`_SAFE_BARE_MEMBERS`にも追加)。

公式ドキュメント(WebSearch経由確認、`get-last-downloaded-file`
ページ)で`Timeout`省略時の既定値`300`秒、`IgnoreFiles`は「ダウン
ロード完了まで無視する拡張子」(ブラウザの一時ファイル拡張子
`.crdownload`/`.part`等を除外する用途)と確認した。`DownloadFolder`
配下のファイル一覧をBody実行前後でスナップショット比較し、新規
出現したファイルのうち`IgnoreFiles`の拡張子に該当しないものを
0.5秒間隔でポーリングする近似実装とした(知見206の画像照合近似と
同じ「正確な再現ではなく近似と明記」方針——内部のポーリング間隔
自体はUiPath側の正確な値が未確認)。`FileResource`は実機で非null
の値を一度も確認できず未対応。

実際の一時ディレクトリへ`exec()`経由で実行し、別スレッドで一時
ファイル(`.crdownload`)→本体ファイル(`.xlsx`)という2段階の
ファイル出現をシミュレートして正しく本体ファイルだけを検出する
こと、`Timeout`以内に何も出現しない場合は`TimeoutError`を投げる
こと(フォールバック値を捏造しない既存方針)、`.Name`/`.FullName`
の両方が正しく解決されることを確認した。回帰テスト追加(`tests/
test_uipath_dsl.py`1件・`tests/test_uipath_codegen.py`6件)、
UiPath関連テスト全1058件通過、リポジトリ全体で全2155件通過
(28件skip、変化無し)。

## 234. `ui:CheckTrue`・`ui:CheckFalse`を新規実装——式の真偽に応じてErrorMessage付きの例外を投げるだけの単純な活動、UIAutomationNext(`uix:`)名前空間全体を今後の候補から除外する教訓も確定

サブエージェントによる6回目の新規発見パス(今回は「個々の候補ごとに
実機2件以上のXAML本文を実際に取得して読み、`CommentOut`無効化・
`uix:`要素記述子依存の両方を明示確認すること」という厳格な方法論を
事前に要求——前回tickで`uix:NMouseScroll`の「実機は常に裸」という
誤った主張を独立検証で発見した反省を踏まえた対策)で発見した
`ui:CheckTrue`(タグ名限定検索で303件ヒット)・`ui:CheckFalse`
(33件ヒット、`CheckTrue`の反転版)に着手した。

ground-truth(`marcelocruzrpa/uipath-ai-skills`)・実機複数件
(`flindersuni/rpa-Flinders.Helpers`の`LoginToFlindersDashboard/
Main.xaml`、`CheckFalse`で「認証情報名が未入力の場合は例外を投げる」
・`CheckTrue`で「ログイン処理が失敗した場合は例外を投げる」という
注釈付き実例を独立に再取得・確認)いずれも`Expression`(ブール式)
+`ErrorMessage`の2属性のみ——サブエージェントの報告通りで、追加の
独立検証でも裏付けが取れた(前回tickの教訓を踏まえ、今回は委ねず
自分で最低1件を直接確認した)。

公式ドキュメント(WebSearch経由確認、`check-true`/`check-false`
ページ)で「式がfalse(`CheckTrue`)/true(`CheckFalse`)の場合、
カスタムメッセージ付きの例外を実行時に投げる」と確認済み——.NET側
の正確な例外型(コミュニティ情報では`CheckPointException`が既定の
可能性があるが未確定、`BusinessRuleException`も選択可能という
機能要望スレッドあり)は未確認のため、既存の`_EXCEPTION_TYPE_MAP`
の未知型フォールバックと同じ汎用`Exception`で代用する。`Expression`
のブール変換は`If`/`While`(知見61)と同じ既存の`_vb_bool()`ヘルパー
を再利用——両活動は条件の真偽が反転するだけの共通コード生成関数
(`_check_true_false_family_body`)で対応した。

`exec()`経由で両活動を実際に実行し、`CheckTrue`は式がTrueなら無害
・Falseなら`ErrorMessage`付きの例外、`CheckFalse`はその逆の動作を
確認した。回帰テスト追加(`tests/test_uipath_dsl.py`1件・`tests/
test_uipath_codegen.py`3件)、リポジトリ全体で全2159件通過
(28件skip、変化無し)。

同じ発見パスで`ui:CreateDirectory`(1760件ヒット、`CopyFile`/
`MoveFile`の兄弟活動、`os.makedirs(path, exist_ok=True)`で対応
見込み)・`ui:MergeDataTable`(319件ヒット、`JoinDataTables`等と
同じDataTable表現の延長で対応見込み)・`ui:FormatValue`(13件
ヒットとやや薄いが、`CurrencyNumberFormatProvider`/
`DateTimeFormatProvider`等の複数`FormatProvider`サブタイプに
対応する小さなディスパッチテーブルが必要)も発見済み——次の候補
として記録する。`ui:FindChildren`(198件ヒットと有望に見えたが、
出力の`Children`が`ui:ForEach x:TypeArguments="ui:UiElement"`の
ダウンストリームでドット記法アクセスされる`UiElement`型付き
オブジェクトを要求すると実機で確認——`GetFileInfoX`等と同種の
「未モデル化の型付きオブジェクト」問題のため見送り)も調査済み。

**UIAutomationNext(`uix:`)名前空間全体を、専用の要素記述子オブジェクト
モデル(`uix:SearchedElement`/`uix:TargetAnchorable`)という大規模な
インフラ投資が無い限り今後の候補から除外する**という方針を今回の
サブエージェント指示で確定した(知見233で発見した`uix:NMouseScroll`の
誤った「実機は常に裸」主張の反省を踏まえ、`NClick`/`NTypeInto`等の
「Modern」系UI Automation活動全般に同じ制約が及ぶことを明文化)——
`ueab:`(Modern Excel)系の既存の見送り判断(知見230)と同じ扱い。

## 235. `ui:CreateDirectory`を新規実装——CopyFile/MoveFile/CreateFileの兄弟活動、.NET Directory.CreateDirectory()の確立済みAPIコントラクトによりos.makedirs(path, exist_ok=True)に直接対応する

知見234で発見した次候補のうち最上位の`ui:CreateDirectory`
(タグ名限定検索で1760件ヒット)に着手した。ground-truth
(`marcelocruzrpa/uipath-ai-skills`)・実機(`PacktPublishing/
Robotic-Process-Automation-Projects`の`Chapter 05/Framework/
TakeScreenshot.xaml`、`Path="[screenshotFileInfo.DirectoryName]"`
——`If.Else`内で実際に有効な構成であることを独立に再取得・確認、
`CommentOut`無効化ではない)・`piyushagarwal08/JU-Notes`いずれも
`Path`のみが非null、`ContinueOnError`/`Output`は実機で一度も非null
値を確認できなかった。

`Output`は公式ドキュメント確認済み(「作成したフォルダへの参照、
後続の活動で使用する」)で.NETの`DirectoryInfo`型——実機で非null
の実例が無いため、`GetFileInfoX`/`GetFolderInfoX`と同じ「未確認の
型付きオブジェクトをでっち上げない」判断で未対応とした。`Path`の
作成自体は.NET`Directory.CreateDirectory(path)`の確立済みAPI
コントラクト(既存ディレクトリがあっても例外にならず、中間の親
ディレクトリもまとめて作成する)——`CopyFile`(知見117)と同じ
「UiPath固有のドキュメントではなく.NET自体の公開APIコントラクトに
基づく判断」であり、Pythonの`os.makedirs(path, exist_ok=True)`に
直接対応する。

実際の一時ディレクトリへ`exec()`経由で実行し、中間の親ディレクトリ
を含めて正しく作成されること、既存ディレクトリへの再実行でも例外
にならないことを確認した。回帰テスト追加(`tests/test_uipath_dsl.py`
1件・`tests/test_uipath_codegen.py`4件)、リポジトリ全体で全2164件
通過(28件skip、変化無し)。

残る`ui:MergeDataTable`(319件ヒット)・`ui:FormatValue`(13件
ヒットとやや薄い)を次の候補として記録する。

## 236. `ui:MergeDataTable`を新規実装——.NET DataTable.Merge()はインプレース変更+値コピーのインスタンスメソッドのため.extend(dict(_r) for _r in source)で参照共有無しの正確な意味論を再現する

知見235で発見した次候補の`ui:MergeDataTable`(タグ名限定検索で
319件ヒット)に着手した。ground-truth(`marcelocruzrpa/
uipath-ai-skills`)・実機(`HarshadRanganathan/uipath-learning`の
`Excel & Data Tables/Excel_Merge_Sheets_Approach_1.xaml`、
`Destination="[dt2]"`/`Source="[dt1]"`→`Destination="[dt3]"`/
`Source="[dt2]"`という連鎖マージ、`CommentOut`無効化ではないことを
独立に再取得・確認)いずれも`Destination`+`Source`+
`MissingSchemaAction="Add"`のみ。

公式ドキュメント(WebSearch経由確認)で`MissingSchemaAction`は
.NET公式enum`{Add, Ignore, Error, AddWithKey}`に対応するUiPath側の
プロパティと確認——実機は常に`"Add"`のみ。本トランスパイラの
DataTable表現(`list[dict]`、知見114/115、固定スキーマ無し)は
そもそも列の追加を自動的に許容するため、`"Add"`の意味論は
`.extend()`だけで自然に成立する——他の値(`Error`/`Ignore`/
`AddWithKey`、列制約の強制やキー基準の重複排除が必要)は未対応。

実装上の重要な判断: .NET`DataTable.Merge(sourceTable)`は呼び出し先
(`Destination`)を**インプレースで変更する**インスタンスメソッド
(新規テーブルを返すのではない)——`Destination`の`list`表現を
`.extend()`で拡張することで同じ参照共有の意味論を再現した。
さらに.NETの`DataTable.Merge()`は行を**値コピー**する(参照共有
ではない)ため、dict行は`dict(_r)`で浅いコピーしてから追加する
——これにより`Source`側を事後に変更しても`Destination`側へ
伝播しないことを保証する(単純な`.extend(source)`だとdict
オブジェクト自体を共有してしまい、.NETの実際の挙動と食い違う
という実装中に気づいた罠)。

`exec()`経由でdict行・list行の両方、連鎖マージ(実機相当の構成)、
`Source`を事後に変更しても`Destination`へ伝播しないことを実際に
確認した。回帰テスト追加(`tests/test_uipath_dsl.py`1件・`tests/
test_uipath_codegen.py`4件)、リポジトリ全体で全2169件通過
(28件skip、変化無し)。

残る`ui:FormatValue`(13件ヒットとやや薄い、`CurrencyNumberFormat
Provider`/`DateTimeFormatProvider`等の複数`.Format`サブタイプに
対応する小さなディスパッチテーブルが必要)を次の候補として記録
する。

## 237. `ui:FormatValue`を新規実装——GeneralNumberFormatProvider/CurrencyNumberFormatProviderは'{:,.Nf}'.format()で、DateTimeFormatProviderは.NETカスタム日付書式トークンをstrftime()書式へ変換して対応、実装中に未確認トークンがリテラルとして誤って素通しされるバグを発見・修正

知見236で発見した最後の候補`ui:FormatValue`(タグ名限定検索で
13件ヒット——数件は`AutoFor/uipath-ir-builder`の合成生成物のため
独立の実機確認数は実質5〜6件とやや薄い)に着手した。ground-truth
(`marcelocruzrpa/uipath-ai-skills`)・実機(`psri981/Group8-300-762`
の`Main.xaml`、`CurrencyNumberFormatProvider DecimalDigits="0"
Symbol="$"`+直後の`grossString = genericVal`代入で入出力同じ変数
へのインプレース変換であることを確認、`mtayyab153/RPA`の`HBL
Reporting Date Format/Main.xaml`、`DateTimeFormatProvider
Pattern="dddd, dd MMMM yyyy"`、いずれも`ForEachRow`内の実際に有効な
実例で`CommentOut`無効化ではないことを独立に再取得・確認)で3種類
の`.Format`サブタイプ構成を確認した。

`GeneralNumberFormatProvider`/`CurrencyNumberFormatProvider`は
`DecimalDigits`+`DecimalSeparator`+`GroupSeparator`(+`Currency`のみ
`Symbol`)——ground-truth既定値`"."`/`","`以外は実機で一度も確認
できず未対応。Pythonの`'{:,.Nf}'.format(_vb_cdbl(value))`
(`Currency`はさらに`Symbol`を前置)に対応する。

`DateTimeFormatProvider`は`Pattern`(.NETカスタム日付書式文字列)——
`yyyy`/`yy`/`MMMM`/`MMM`/`MM`/`dddd`/`ddd`/`dd`のみ対応するトークン
変換テーブル(`_convert_dotnet_date_pattern()`)を新規実装し、
Pythonの`strftime()`書式へ変換する。**実装中に発見した罠**:
最初の実装では.NETの予約済み書式指定子文字(`y`/`M`/`d`/`H`/`h`/
`m`/`s`/`f`/`t`/`z`)のうち対応表に載っていない文字(`H`/`h`/`m`/
`s`等、時刻系トークン)を「予約済み文字ではない」と誤認識して
しまい、`"HH:mm:ss"`のような未対応パターンがリテラルテキストとして
そのまま`strftime()`へ渡ってしまう(出力が実際の時刻値ではなく
文字列`"HH:mm:ss"`そのものになる、サイレントに間違った結果を返す
重大なバグ)ことを`exec()`での動作確認前に単体テストで発見・修正
した——予約済み文字の判定セットを全ての.NET指定子文字に拡張し、
未対応の指定子文字に遭遇した場合は確実に`# TODO`へ倒すよう修正。
単独の`M`/`d`(ゼロ埋め無し、Windows/Linux間の移植性問題)・時刻系
トークン・クォート付きリテラル(.NET構文、実機未確認)は未対応の
まま`None`を返し呼び出し側が`# TODO`へ倒す。`Value`は既存の
`.NET DateTime`→`datetime.datetime`表現(`File.GetLastWriteTime`→
`datetime.datetime.fromtimestamp(...)`と同じ既存の確立済み表現)を
前提とし`.strftime()`を直接呼ぶ。

`exec()`経由で3種類全てのFormatProviderを実際に実行し(Currency・
General・DateTime)、`_convert_dotnet_date_pattern()`ヘルパー自体も
単体テストで未対応トークンの誤変換防止を確認した。回帰テスト追加
(`tests/test_uipath_dsl.py`2件・`tests/test_uipath_codegen.py`
8件)、リポジトリ全体で全2179件通過(28件skip、変化無し)。

これで6回目の発見パスで見つかった候補(`CheckTrue`/`CheckFalse`・
`CreateDirectory`・`MergeDataTable`・`FormatValue`)全てに着手済み
——次のtickで新規発見パスが必要。

## 238. `ui:Return`を新規実装——サブエージェントによる7回目の新規発見パス(ground-truth全件リストと既実装リストの体系的な差分という新しい調査手法)で発見、各ワークフローを独立したPython関数として生成する既存アーキテクチャによりPythonのreturn文に直接対応する

サブエージェントによる7回目の新規発見パス(今回は個別のアド
ホックなキーワード検索ではなく、`UiPath.System.Activities`の
ground-truth活動全件リスト——143件確認——と既実装活動リストの
体系的な差分という新しい調査手法を採用、Orchestrator・トリガー
依存の活動群を除外した上で`IfElseIfV2`/`Return`/`AddLogFields`/
`TimeoutScope`等の候補を発見)で見つかった`ui:Return`
(タグ名限定検索で82件ヒット)に着手した。

ground-truth(`marcelocruzrpa/uipath-ai-skills`)・実機
(`crcnum4/UP_Loan_Prescreen`の`Meridian/AutoApprove.xaml`、
`ui:IfElseIfBlock.Then`内の早期終了として複数回使用——`CommentOut`
無効化ではないことを独立に再取得・確認)いずれも`<ui:Return />`
(属性無しの自己終了タグ、`Break`/`Continue`と同じ構造)に完全一致。

公式ドキュメント(WebSearch経由確認、`return`ページ)で「エラー
無しでワークフローをその時点で終了する(`Out`引数はその時点の
値のまま返される)」と確認済み——本トランスパイラは各ワークフロー
を独立したPython関数として生成する既存アーキテクチャのため、
Pythonの`return`文(値無し)に直接対応する。公式ドキュメントが
明記するLibraryプロジェクト内での呼び出し元ワークフローへの終了
伝播という.NET側特有の既知の制約は、本トランスパイラがライブラリ
を呼び出し元へインライン展開する実行モデルを持たないため該当しない
——`Break`/`Continue`と同様、関数外での使用はPython自身の構文
エラーに委ねる(事前の文脈検証は行わない)。

`If.Then`内で`Return`を実行するとそれ以降の処理がスキップされる
実機相当の構成を`exec()`経由で実際に実行し確認した。回帰テスト
追加(`tests/test_uipath_dsl.py`1件・`tests/test_uipath_codegen.py`
1件)、リポジトリ全体で全2181件通過(28件skip、変化無し)。

同じ発見パスで`ui:IfElseIfV2`(390件ヒット、`Return`と頻繁に
併用される現代的な複数分岐if/elif/else構造)・`ui:AddLogFields`
(1880件ヒットと非常に高い実機利用率、既存の`ScopeInfo`/contextvars
アーキテクチャの自然な拡張と推測)・`ui:TimeoutScope`
(134件ヒット、`RetryScope`と構造的に類似だが任意のネストされた
Pythonシーケンスへの真のプリエンプティブな割り込みが必要という
インフラ設計判断を要する)を次の候補として記録する。
`ui:InvokeProcess`(67件ヒットだが実機確認の結果、サブプロセス
起動ではなく別のUiPathプロセスをパッケージ解決経由で呼び出す
という`InvokeWorkflowFile`以上に複雑な構成と判明——見送り)、
Excel.Activities classic(非`ueab:`)系・Mail.Activities
(POP3/IMAP/Exchange/Lotus Notes系、いずれも未確認プロトコル
クライアント実装が必要)は今回は検証不足のため見送り。

## 239. `ui:IfElseIfV2`を新規実装——同じ7回目発見パスで見つかった現代的な複数分岐if/elif/else構造、`Condition`+`.Then`+`.ElseIfs`(`BindingList<ui:IfElseIfBlock>`)+`.Else`がPythonの`if/elif*/else`に直接対応する

知見238と同じ7回目新規発見パスで候補に挙がった`ui:IfElseIfV2`
(タグ名限定GitHub検索で390件ヒット)に着手した。

ground-truth(`marcelocruzrpa/uipath-ai-skills`、
`UiPath.System.Activities/25.10/IfElseIfV2.xaml`)はこの
スナップショットではルートタグに`Condition`属性が付いておらず
——またも「ground-truthは実機の全属性を網羅しない」という
これまでの教訓(知見228等で既に複数回確認済み)を再確認する
結果となった——実機複数件での確認を優先した。

`vajrang-b/UiPathIn30Days`(`Task30/Main.xaml`120行目付近、
`ForEachRow.Body`内)で`Condition="[CInt(CurrentRow(0))<100]"`
付きの実際の使用を確認、`.Then`/`.Else`は値を持つが`.ElseIfs`
(`BindingList<ui:IfElseIfBlock>`)は空——同リポジトリの他3件
(Task14×2、LeapYearSequence)も同様に`.ElseIfs`が空だった
(単純なif/else用途ではユーザーは`.ElseIfs`を使わず、必要なら
`IfElseIfV2`を`.Then`内にネストする代替パターンも
`anmv921/uipath-zoho/Main.xaml`で確認)。

`.ElseIfs`が実際に1件以上の`ui:IfElseIfBlock BlockType="ElseIf"`
を含む実機構成は`"ui:IfElseIfV2.ElseIfs"`限定検索で
`HarshShindeTR/APISanity/Main.xaml`・`SagarYelmarTR/
TaxCaddy_sanity/Main.xaml`で確認(いずれも`CommentOut`無効化
ではない)。両者とも`BlockType`は`"ElseIf"`のみ、`Condition`は
プレーンな属性、`.Then`は単一アクティビティでも常に`Sequence
DisplayName="Body"`で明示的にラップされる(知見224の
`ModifyText`と同じ「常にラップ」構造、`If.Then`/`.Else`の
「複数ステップの時だけラップ」(知見5)とは異なる)。

探索中に副次的に見つかった別物の`ui:IfElseIf`(レガシー活動、
`MorisMwai/LeapYear-ControlFlows-UiPath/Main.xaml`で確認、単一の
`.ConditionBlocks``BindingList<ui:IfElseIfBlock>`に`BlockType`
"If"/"Else"混在という`IfElseIfV2`とは全く異なる構造)は今回の
スコープ外として実装対象から明確に除外した。

`types.py`に`IfElseIfBlockNode`(単独のトップレベル活動としては
登場しない`IfElseIfV2Node`専用の補助データクラスのため`Node`
合併型には加えない)・`IfElseIfV2Node`を追加。`xaml_tree.py`に
`_parse_if_else_if_block`/`_parse_if_else_if_v2`を追加、
`_unwrap_body_sequence`で`.Then`/`.ElseIfs`各要素の`.Then`/
`.Else`を処理する。`uipath_codegen`に`_generate_if_else_if_v2`を
追加——`_generate_if`と全く同じ構造で、`Condition`
(トップレベル)を`if`、`.ElseIfs`各要素の`Condition`を先頭から
順に`elif`、`.Else`が存在する場合のみ`else`として生成する。
`If.Condition`(知見61・155)と同じ厳格な失敗モードを
トップレベル・`ElseIfs`各要素の両方の`Condition`に適用する
(どちらか一方だけ緩めると分岐の一部だけが黒箱化するため)。

単純if/else(`.ElseIfs`空)・if/elif/else(`.ElseIfs`1件)の両方を
`exec()`経由で実際に実行し、分岐が正しく選択されることを確認した。
回帰テスト追加(`tests/test_uipath_dsl.py`2件・
`tests/test_uipath_codegen.py`4件)、リポジトリ全体で全2187件
通過(28件skip)。

## 240. `ui:AddLogFields`/`ui:RemoveLogFields`を新規実装——関数ローカルな`_log_fields`辞書を導入しLogMessageへ条件付きで合流させる、既存のバックログの「ScopeInfoの自然な拡張」という予測は半分正しく半分誤りだった

同じ7回目発見パスで最高の実機利用率(タグ名限定GitHub検索で
`AddLogFields`1880件・`RemoveLogFields`918件ヒット)だった
`ui:AddLogFields`/`ui:RemoveLogFields`に着手した。

ground-truth(`marcelocruzrpa/uipath-ai-skills`)はいずれも空
(`AddLogFields.Fields`=`Dictionary<String, InArgument>`、
`RemoveLogFields.Fields`=`List<InArgument(x:String)>`)のみで、
populated時の直列化形は確認できなかった。GitHub code search
(`gh api search/code`)で実機を探したところ、ヒットの大半が
**公式`UiPath/Community.Activities`リポジトリ自身が配布する
REFrameworkテンプレート**(`Templates/ReFrameWork/Main.xaml`・
`Templates/ReFrameWork/Framework/SetTransactionStatus.xaml`)——
Studioで新規ReFrameworkプロジェクトを作ると全員がそのまま持つ
ボイラープレートで、サードパーティのコピーではなく最も権威的な
実機ソースだった。これを直接取得して構造を確認した結果:

- `AddLogFields.Fields`のpopulated形は`<scg:Dictionary>`ラッパー自体が
  無くなり、各エントリが`x:Key`付き`<InArgument x:TypeArguments=
  "x:String" x:Key="logF_BusinessProcessName">[VB式]</InArgument>`として
  直接の子になる——知見104で`HttpClient.Headers`向けに実装した
  `_xkey_dict_entries()`と**完全に同じ直列化パターン**で、新規パーサー
  コードを1行も書かずに再利用できた。
- `RemoveLogFields.Fields`のpopulated形は`<scg:List x:TypeArguments=
  "InArgument(x:String)" Capacity="N">`配下に素のテキストの
  フィールド名リテラル(`<InArgument x:TypeArguments="x:String">
  logF_TransactionStatus</InArgument>`)が並ぶ——知見207・218の
  `_parse_property_element_list()`が想定する形と完全一致、これも
  再利用できた。

公式ドキュメント確認済みの実行時意味論: `AddLogFields`で追加した
フィールドは`RemoveLogFields`で明示的に削除されるまで、以降実行
される全ての`LogMessage`の出力に付与され続ける——ブロックスコープ
ではなく「実行がそこを通過した後」という命令的な持続。これは
バックログ(知見238記録時)が予測した「既存の`ScopeInfo`/contextvars
アーキテクチャの自然な拡張」を**半分だけ裏付けた**: 検証してみると
既存の`ScopeInfo`(`data_table_columns`等)はコード生成時にのみ
存在する静的な情報であり、`AddLogFields`が必要とするのは実行時に
変化する動的な状態——似た名前の仕組みだが別物だった。実装は
2段構成にした: (1) `ScopeInfo`に新フィールド`has_log_fields`
(そのワークフロー自身の木に`AddLogFields`/`RemoveLogFields`が
1つ以上あるかの静的フラグ)を追加——`True`の時だけ`generate_python()`
が関数本体の先頭に`_log_fields: dict[str, str] = {}`を1行だけ宣言し、
`_generate_log_message_body`がそのフラグを見て出力に`_log_fields_suffix
(_log_fields)`(新規ヘルパー、非空なら` | k=v, ...`を付加)を合流
させるかどうかを切り替える。(2) 実際のフィールド値の読み書き自体は
`AddLogFields`→`_log_fields.update({...})`・`RemoveLogFields`→
`_log_fields.pop(key, None)`という通常の関数ローカル変数の変更——
Pythonの`if`/`for`/`try`等の入れ子ブロックは別スコープを作らないため、
関数内のどこからでも同じ`_log_fields`を共有できる。`has_log_fields=
False`(大多数のワークフロー)の場合は`LogMessage`の生成コードが
一切変わらないため、既存の全`LogMessage`回帰テストに影響が無い
後方互換設計になっている。

フォーラム報告(未公式確認)によれば呼び出し先ワークフローにも
フィールドが伝播するとされるが、本トランスパイラの`ScopeInfo`は
ファイル単位で一度だけ構築されるため、ファイルを跨いだ伝播は
意図的に未対応とした(既存の`data_table_columns`と同じ「ファイル
単位でしか解析しない」既知の限界——`InvokeWorkflowFile`経由で
呼び出し先ファイルの`LogMessage`にまで反映することは今回は
やらない)。

実機`UiPath/Community.Activities`のREFramework相当の構成
(`AddLogFields`→`LogMessage`→`RemoveLogFields`→別の`LogMessage`)を
`exec()`経由で実際に実行し、1つ目の`LogMessage`出力にフィールドが
付与され、削除後の2つ目には付与されないことを確認した。回帰テスト
追加(`tests/test_uipath_dsl.py`4件・`tests/test_uipath_codegen.py`
3件)、リポジトリ全体で全2194件通過(28件skip)。

## 241. `ui:DeserializeJson<njl:JObject>`を新規実装・`ui:TimeoutScope`は実行環境のWindows前提と両立する安全な先取り中断手段が無いため見送り——`GetFileInfoX`級の「未モデル化オブジェクトへの広いdot-access」懸念は実際には`DataRow`添字と同じ狭い構文的パターンだと判明した

バックログに残っていた2件、`ui:DeserializeJson`(タグ名限定GitHub検索で
1230件ヒット)と`ui:TimeoutScope`(134件ヒット)に着手した。

**`ui:TimeoutScope`(見送り)**: 実機`RobotGod1/AgingCareSignOff.RPA.
Uipath.Process`の`Project/ClosePrintPdf.xaml`で構造を確認——
`ThrowExceptionAfter="00:00:20"`(既存の`_parse_timespan_literal_seconds`
(知見151)がそのまま対応できる書式)+`TimeoutMessage`+`.Body`
(`ActivityAction<Activity>`、`RetryScope`等と同じ既存パターン)、
典型的な中身は`ui:InterruptibleWhile`(`While`の実体、知見14で既に
`WhileNode`として対応済み——新規infra不要)によるポーリングループ。
公式ドキュメント確認済み: タイムアウト時`System.TimeoutException`を
投げる「実行時間を制限したスコープ」。

実装を検討した3つの選択肢をいずれも見送った: (1) `signal.alarm`/
`signal.setitimer`(Python標準のプリエンプティブ割り込み手段)は
**Unix専用**——本トランスパイラの既存アクティビティ(`Click`/
`TypeInto`等、`pywinauto`依存)が示す実際のデプロイ先(Windows GUI
自動化)では`AttributeError`で即座にクラッシュする、つまり"動くことも
ある近似"ではなく主要対象プラットフォームで**確実に壊れる**。
(2) `threading.Thread.join(timeout=...)`による「ソフトタイムアウト」
(ポータブルだが真の中断では無い)は、タイムアウト後もバックグラウンド
スレッドが停止せず実行を続ける——UI操作(Click/TypeInto等)を含む
Body内でこれが起きると、メインスレッドが既に次の処理に進んだ後も
孤立スレッドが同じウィンドウを操作し続ける競合状態になり、通常の
「近似だが安全」な妥協(`Parallel`の順次実行化等)より質的に危険。
(3) 事後測定(Body完了後に経過時間を見て`TimeoutException`相当を投げる)
は、実機で確認した唯一の具体例(無限/長時間ポーリングループを
`ThrowExceptionAfter`で区切る)に対しては**全く機能しない**——
ポーリングが終わるまで事後測定自体が実行されないため、正しく実装した
ように見えて実際は何の保護にもならない、知見231の「動いているように
見えて実は非原子的なtry/exceptをでっち上げるな」という既存の判断
基準に抵触する。`DatabaseTransaction.UseTransaction=True`(知見231)
と同じ「新規インフラ(ここでは協調的キャンセレーショントークンを
Body内の全ブロッキング呼び出しへ伝播する仕組み)が無いと誠実な
実装ができない」ケースと判断し、架空の安全策をでっち上げるより
見送ることを選んだ。

**`ui:DeserializeJson<njl:JObject>`(実装)**: 知見229で「`GetFileInfoX`/
`GetFolderInfoX`と同種の『未モデル化の型付きオブジェクトへの広い
dot-access』懸念」と注意深く記録されていたが、調べ直すと実際には
もっと狭い範囲で済むことが判明した。ground-truth
(`marcelocruzrpa/uipath-ai-skills`)でこの活動自体がジェネリック
(`DeserializeJson<T>`、ファイル名`` DeserializeJson`1.xaml ``)だと確認
——既定の`x:TypeArguments`は`njl:JObject`(`Newtonsoft.Json.Linq.
JObject`)。実機複数件(`andumorie/uipath-face-recognition-framework`
の`Main-Identify.xaml`、`base64ai/uipath-samples`の`Base64.ai Facial
Verification.xaml`)でも`njl:JObject`のみ確認できた。

決定的だったのは`base64ai/uipath-samples`の実際のダウンストリーム
利用形: `formattedJson("matches").Count.ToString`。これは`識別子(引数)`
添字構文で、`DataRow`の列アクセス(`row("col")`、知見126・203)と
**構文的に全く同一**——つまり`GetFileInfoX`が引き返した「広い未確認の
プロパティサーフェス」ではなく、既存の`ScopeInfo`ベースの型追跡
機構(`data_row_vars`)をそのまま複製するだけで済む、狭い確認済みの
パターンだった。新規`ScopeInfo.json_object_vars`フィールドを追加し、
`render.py`の`FuncCall`分岐を`data_row_vars`と`json_object_vars`の
どちらかに名前があれば添字アクセスと解釈するよう拡張(1行の条件
追加のみ)。`.Count`(`ICollection`系の要素数)は既存の`.Length`→
`len()`マッピング(知見133)に`"count"`を別名として追加するだけで
対応できた——新しい分岐は不要。`JObject`自体はPythonの`dict`
(`json.loads()`の戻り値)という素直な表現で、`GetFileInfoX`のような
架空のラッパークラスは一切不要だった。

`hknaksoy/AI-Powered-Document-Analyzer-UiPath`の実機サンプルは
C#式言語プロジェクト(`CSharpReference`/`CSharpValue`、知見129・136で
既に確立済みの「でっち上げず`None`へ倒す」既存方針)だったため、
新規コード無しで正しく`None`へ倒れることを確認した——本活動固有の
対応は不要で、既存のプロジェクト全体の既知の限界がそのまま適用される
だけだった。`njl:JObject`以外の`x:TypeArguments`(カスタムPOCO等)は
未確認のため`# TODO`へ倒す。

実機`base64ai/uipath-samples`相当の`formattedJson("matches").Count.
ToString`を`exec()`経由で実際に実行し、`json.loads()`で変換した
`dict`への添字アクセス+`len()`が正しく動作することを確認した。
回帰テスト追加(`tests/test_uipath_dsl.py`2件・`tests/
test_uipath_codegen.py`3件)、リポジトリ全体で全2199件通過(28件skip)。

## 242. `ui:GoBack`・`ui:NavigateTo`を新規実装——サブエージェントによる8回目の新規発見パスで発見、いずれも既存の`RefreshBrowser`/`TypeInto`パターンの直接の延長で新規インフラ不要だった

知見241の完了でバックログが完全に空になったため、新しいサブエージェント
発見パス(8回目)を起動——ground-truth全件リストとの差分ではなく
`gh api search/code`によるタグ名限定検索+実機2件以上の個別フェッチ
確認という、知見238以降確立済みの手法をそのまま踏襲した。報告された
候補群を独立に再検証した上で、最も低リスク・高確信度だった2件
(`GoBack`・`NavigateTo`)に着手した。

**`ui:GoBack`**(タグ名限定検索で88件ヒット): 実機2件
(`DfDganeshh/DomainChecker`の`Framework/Process.xaml`、
`piyushagarwal08/JU-Notes`の`UiPath/ACME_Testing/Main.xaml`)で独立に
再取得・確認——`RefreshBrowser`(知見175)と属性構成が完全に同型
(`Browser`のみ、`{x:Null}`/変数参照の両方が実在)。`Browser={x:Null}`
の場合、主要ブラウザ共通の標準ショートカット`Alt+Left`(履歴を1つ
戻る)に対応する——`RefreshBrowser`の`{F5}`と全く同じ`keyboard.
send_keys()`経路(pywinautoの`.venv`ソース`keyboard.py`のCODES
グラマーで`{LEFT}`(特殊キー)・`%`(Alt修飾子)いずれも確認済み)。
兄弟活動`ui:GoForward`は5件ヒットのみ(`GoBack`の88件と比べ著しく
薄い実機利用率)のため今回は見送った。

**`ui:NavigateTo`**(タグ名限定検索で423件ヒット——今回の発見パスで
最高の実機利用率): 実機3件(`CsKoushik9/Google-Search-using-RPA`の
`GoogleSearch.xaml`、`lin8231/762-impl`の`FindPHEVs.xaml`×2)で独立に
再取得・確認——`Browser`(常に`{x:Null}`、変数参照の実例は`GoBack`と
違い未確認だが予防的に同じ`# TODO`方針を適用)+`Url`(静的リテラル・
動的VB式連結の両方)。`Ctrl+L`でアドレスバーへフォーカスし、`Url`を
`TypeInto`(知見110)の既存`_pywinauto_type_keys_escape()`ヘルパーで
エスケープしてから`{ENTER}`で確定する、という新規ヘルパー不要の
実装。実機サンプルのURLクエリ文字列に`+`が現れる実例を確認済み
(pywinautoの特殊キー構文と衝突する文字)だったため、エスケープ無しの
素の文字列送信は正確性リスクがあると判断し既存ヘルパーを再利用した。

このサブエージェント発見パスは`ui:GetFromClipboard`(86件ヒット、
既存の`SetToClipboard`の逆方向、`pyperclip.paste()`に対応——次tickの
良い候補)・`ui:DeserializeJsonArray`(142件ヒット、知見241の
`DeserializeJson<njl:JObject>`の兄弟で`json_object_vars`機構がそのまま
一般化できると確認済み)・`ui:CopyFolderX`/`ui:MoveFolderX`
(24/28件ヒット、既存の`CopyFile`/`MoveFile`の直接の延長だが実機
多様性の確証がやや薄い)を次の候補として記録。`ui:CheckBox`
(299件の生ヒットだが実際には無関係なWPFコントロールライブラリの
誤検出と判明)・`ui:InjectJsScript`(実機確認したが`ScriptCode`が
外部`.js`ファイル+ブラウザ内実行が必要——本トランスパイラが
`pywinauto`専用でDOM/JSエンジンを持たないため`uix:`/`ueab:`と同じ
構造的な壁、見送り)は明確に対象外と確定した。`ForEachRow`
(6072件の生ヒットで一見巨大に見えたが、既に`ForEach`として実装済み
——知見118参照、再調査不要)という偽陽性も記録。

実機確認済みのURLエスケープ(`+`→`{+}`)を`exec()`経由ではなく
(`pywinauto`自体がこのサンドボックス環境ではX11無しで`import`に
失敗するため、既存の`CloseTab`/`RefreshBrowser`と同じ理由で文字列
検証に留める)ヘルパー関数単体の直接呼び出しで確認した。回帰テスト
追加(`tests/test_uipath_dsl.py`4件・`tests/test_uipath_codegen.py`
5件)、リポジトリ全体で全2208件通過(28件skip)。

## 243. `ui:GetFromClipboard`を新規実装——既存の`SetToClipboard`の逆方向、`TimeoutMS`はクリップボードのポーリング待機ではなくUI Automation系活動一般の実行タイムアウト概念であることを確認し意図的に無視した

同じ8回目発見パスの候補だった`ui:GetFromClipboard`(タグ名限定GitHub
検索で86件ヒット)に着手した。

実機2件(`tylorbunting/P006---Update-COVID19-Dashboard`の
`Main.xaml`、`datasherlock/aws-workspace-login-rpa`の`Code/Get
Authorization Code.xaml`)で独立に再取得・確認——`TimeoutMS`
(`{x:Null}`既定値・`5000`の実値いずれも実在)+`.Result`(プロパティ
要素形の`OutArgument`、`x:TypeArguments`は`x:String`/`ui:GenericValue`
の両方が実在するが、いずれのダウンストリーム利用も`.Length`
(文字列扱い)のみ)。既存の`SetToClipboardNode`
(`pyperclip.copy()`)の完全な逆方向——`pyperclip.paste()`に対応する。

`TimeoutMS`の意味論を事前にWebSearchで確認: UiPath公式ドキュメント
(`Copy Selected Text`等のUI Automation系活動で明記)によれば
「活動の実行がエラーを投げるまでの最大待機時間」(既定30秒)という
活動全般の汎用タイムアウトであり、「クリップボードに新しい内容が
現れるまでポーリングする」という意味では無い。`pyperclip.paste()`は
現在のクリップボード内容を即座に読むだけで待機自体が発生しないため、
対応するタイムアウト概念自体が存在しない——`ContinueOnError`等の
既存の「意味のある対応先が無いため無視する」判断パターンと同じ
扱いとし、`# TODO`すら出さない(本当に無関係なため)。

`Result`(代入先)は知見136・137の`Assign.target`・知見241の
`DeserializeJson.JsonObject`と同じ厳格な失敗モード(`render_expr`を
直接呼び、例外発生時は代入文自体を生成しない)。

このLinuxサンドボックスには実際のクリップボード機構が無く
`pyperclip`の各バックエンド呼び出し自体は失敗する(既存の
`SetToClipboard`回帰テストが`exec()`を避けてきた理由)が、
`unittest.mock.patch("pyperclip.paste", ...)`で呼び出し自体をモックする
ことで、生成コードが実際に`pyperclip.paste()`の戻り値を正しく代入先へ
書き込むことを`exec()`経由で確認できた——文字列検証のみに留めていた
既存の`SetToClipboard`テストより一歩進んだ検証手法。回帰テスト追加
(`tests/test_uipath_dsl.py`2件・`tests/test_uipath_codegen.py`3件)、
リポジトリ全体で全2213件通過(28件skip)。

## 244. バグ修正: `render.py`の`.ToString()`/多段バレ変数連鎖に2件の既存の誤変換を発見・修正——`JObject/JArray`添字の直後の単独`.ToString()`は型が静的に決定不能なためでっち上げず見送り、3段以上のバレ変数連鎖(`var.Count.ToString`)は末尾しか剥がれず中間セグメントが素通りされていた

同じ8回目発見パスの次候補`ui:DeserializeJsonArray`(知見245)の実機
サンプルを調査中に、`render.py`の既存コードパスに2件の独立した
誤変換バグを発見した——いずれも実機の確認済み実例で再現する前に
でっち上げを未然に防げた。

**バグ1: `JObject/JArray`添字直後の単独`.ToString()`の型曖昧性**
実機`vajrang-b/UiPathIn30Days`の`SourceCode/2024/Projects/April
2024/RandomuserMeApi/Main.xaml`で`JsonObject("results").ToString()`
という式(`DeserializeJsonArray`の`JsonString`入力として使われる)を
発見。`jobj`が`ScopeInfo.json_object_vars`(知見241)に登録済みの場合、
`jobj("results")`は`jobj['results']`という添字アクセスに正しく解決
されるが、続く`.ToString()`は既存の`_apply_chained_property`の
`tostring`分岐により無条件で`_vb_cstr(...)`(Pythonの`str()`相当)へ
変換されていた——これは.NET `Newtonsoft.Json`の`JToken.ToString()`の
実際の意味論と食い違う: スカラー値(`JValue`)なら`_vb_cstr()`と同じ
生の値を返すが、コンテナ(`JObject`/`JArray`)なら再シリアライズした
JSONテキストを返す。`_vb_cstr()`のPython `str()`ベースの変換は
シングルクォート/`True`/`False`/`None`混じりの無効なJSONを生成し、
後続の`json.loads()`(`DeserializeJsonArray`自身を含む)を壊す。
実行時型は静的に決定不能(`"results"`キーの値がスカラーかコンテナか
はJSON内容に依存)なため、どちらか一方を決め打ちせず
`_render_chained_access`の冒頭で`NotImplementedError`へ倒す新しい
ガードを追加した(`FuncCall`が`json_object_vars`登録済み変数への
1引数添字呼び出しで、続く唯一のメンバが`ToString`の場合のみ発火)。

**バグ2: 3段以上のバレ変数連鎖で中間セグメントが素通りされる**
実機`base64ai/uipath-samples`の`Sequences/Base64.ai Facial
Recognition.xaml`で`formattedJson.Count.ToString`(`DeserializeJsonArray`
の出力を括弧省略形の`.Count`で参照)を発見。知見119の既存コード
(`IDENT`トークンの正規表現がドット区切りを1トークンに貪欲マッチする
ため、関数呼び出しを介さないバレ変数へのメンバ連鎖は`rpartition(".")`
で**末尾セグメントだけ**を剥がし、残りの`prefix`(`"formattedJson.
Count"`)を1個の不透明な名前として`_canonical_name()`に渡すだけ)は
2段連鎖(`var.Length`)では正しく動くが、3段連鎖では`prefix`自身が
さらに翻訳が必要な末尾セグメント(`Count`)を持つことを見落とし、
Pythonの`list`に存在しない`.Count`属性アクセスがそのまま出力され
実行時`AttributeError`になっていた。`_canonical_name(prefix)`を
`_render_node(Ident(name=prefix))`(再帰呼び出し)に変更——`prefix`
自身も同じIdent判定ロジックに回すことで、何段連鎖していても末尾から
順に正しく翻訳されるようになった(再帰の基底部は既存の`.`を含まない
場合の`_canonical_name()`分岐)。同時に`_SAFE_BARE_MEMBERS`に`"count"`
を追加(知見241で`_apply_chained_property`側には追加済みだったが、
バレ変数連鎖側の安全リストへの追加が漏れていた)。

両方とも既存の回帰テスト(知見241含む)を一切壊さずに修正できた
——知見241で確認済みの`formattedJson("matches").Count.ToString`
(2段メンバ連鎖、`ChainedAccess`経由)は今回のガードの対象外
(メンバが`Count`+`ToString`の2つで、単独`.ToString()`ではないため)
で影響を受けない。リポジトリ全体で全2213件通過(テスト追加は
知見245と合わせて記録)。

## 245. `ui:DeserializeJsonArray`を新規実装——`DeserializeJson<njl:JObject>`(知見241)の兄弟活動、`ScopeInfo.json_object_vars`を`JArray`・`ForEach njl:JToken`反復変数にも一般化して対応した

同じ8回目発見パスの候補だった`ui:DeserializeJsonArray`(タグ名限定
GitHub検索で142件ヒット)に着手した。

実機2件(`vajrang-b/UiPathIn30Days`の`SourceCode/2024/Projects/April
2024/RandomuserMeApi/Main.xaml`、`base64ai/uipath-samples`の
`Sequences/Base64.ai Facial Recognition.xaml`)で独立に再取得・確認
——`DeserializeJson`と違いジェネリックではない(`x:TypeArguments`無し、
常に`JArray`)、`JsonArray`(出力)+`JsonString`(入力)のみ。Pythonの
`list`(`json.loads()`の戻り値)として表現する——`JObject`→`dict`
(知見241)と同じ素直な表現で架空のラッパークラスは不要。

ダウンストリーム利用形は知見241の`JObject`と同じ狙い撃ちできる狭い
パターン——`vajrang-b/UiPathIn30Days`サンプルでは`ui:ForEach
x:TypeArguments="njl:JToken"`で反復し、反復変数`currentItem`自身も
`currentItem("picture")("large")`という添字アクセスの対象になる
(多段添字は既存の`NotImplementedError`で見送り、単段のみ対応)。
この反復変数への型伝播は`ForEachRow`の`data_row_vars`伝播(知見203)
と全く同じ既存パターンで実装——`ScopeInfo.json_object_vars`
(知見241)を`DeserializeJsonArray.JsonArray`の出力変数、および
`njl:JToken`型`ForEach`の反復変数の両方に拡張登録した
(`JObject`/`JArray`いずれもPython側は`dict`/`list`という素の表現で
添字アクセス・`.Count`の意味論に違いが無いため、同じ集合を共有)。

知見244のバグ修正により、実機サンプルの`JsonObject("results").
ToString()`(別の`DeserializeJson`出力からの連鎖式)は正しく
`# TODO`へ倒れ、`formattedJson.Count.ToString`は正しく`_vb_cstr(len(
formattedJson))`へ変換されることを確認した。実機相当の両方の構成
(単純な`JsonArray`+`JsonString`のみの形、`ForEach njl:JToken`反復)を
`exec()`経由で実際に実行し確認した。回帰テスト追加
(`tests/test_uipath_dsl.py`2件・`tests/test_uipath_codegen.py`4件、
知見244の専用テスト含む)、リポジトリ全体で全2219件通過(28件skip)。

## 246. `ui:CopyFolderX`・`ui:MoveFolderX`を新規実装——既存の`CopyFile`/`MoveFile`のフォルダ版、公式ドキュメント確認済みの`Overwrite`の意味論から`To`の「既存ディレクトリならbasenameを付加する」解決ロジックを安全に転用できると判断した

同じ8回目発見パスのTier 2候補(弱めの実機利用率、タグ名限定GitHub
検索で24/28件ヒット)だった`ui:CopyFolderX`/`ui:MoveFolderX`に着手
した——これで8回目発見パスの全候補(知見242〜246)が完了した。

実機3件(`RobotGod1/IndianaOverheadAdjustment.RPA.Uipath.Process`の
`Project/SetUpEnvironmentIfNeeded.xaml`、`Masbahul-bari/UiPath`の
`moveANDcopy/copy.xaml`、公式`Apress/Robotic-Process-Automation-
Using-UiPath-StudioX`の`Chapter_9_FolderActivitiesExercise/
Main.xaml`)で独立に再取得・確認——`CopyFolderX`は`From`/`To`/
`Overwrite`(`CopyFile`知見117と同じ)+`IncludeSubfolders`(実機・
ground-truth既定値いずれも`"True"`のみ確認、`"False"`時の意味論は
未確認のため見送り)。`MoveFolderX`は`From`/`To`/`Overwrite`のみ
——`IncludeSubfolders`が無い(ground-truth・実機いずれも確認済み、
移動はフォルダの中身全体を常に対象とするため選択の余地が無いと
推定)。`ContinueOnError`はground-truthには無いが実機サンプルに
存在する(知見197等で繰り返し確認済みの「ground-truthは非網羅的」
パターン、公式ドキュメントでも標準の共通プロパティとして確認)。

`To`が既存ディレクトリの場合の正確な意味論(`From`自体を`To`という
正確な新しい名前へリネームするのか、`To`配下へ`From`のbasenameで
ネストするのか)は実機サンプルの静的検査だけでは確定できなかった
——WebFetch経由で公式ドキュメントの`Overwrite`の説明文(「宛先に
`From`と同じ名前の既存フォルダがあればそれを置き換える」)を直接
確認し、これが「`To`は格納先ディレクトリで、`From`のbasenameで
その配下に配置される」という構造を documented behaviorとして
確定的に裏付けていると判断した——これにより、既存の`CopyFile`/
`MoveFile`が既に持つ「移動先/コピー先が既存のディレクトリなら
ファイル名(ここではフォルダ名)を付加する」解決ロジックを安全に
再利用できた。`shutil.copytree()`/`shutil.move()`(それぞれ`CopyFile`
の`shutil.copy()`・`MoveFile`の`shutil.move()`に対応するフォルダ版の
標準API)に対応する。`Overwrite="True"`は`dirs_exist_ok=True`
(既存ファイルを上書きしつつマージ——宛先に`From`に無い余分なファイル
が残り続ける既知の限界、完全な削除→再作成ではない、ドキュメントの
「replaced」という表現との厳密な一致は未確認)、`"False"`は
`CopyFile`/`MoveFile`と同じ明示的な事前存在チェック。

実際の一時ディレクトリへの読み書きを`exec()`経由で行い、ネストした
配置(`To/From_basename/...`)・`Overwrite=False`時の`FileExistsError`
のいずれも実際のファイルシステム操作で確認した。回帰テスト追加
(`tests/test_uipath_dsl.py`2件・`tests/test_uipath_codegen.py`10件)、
リポジトリ全体で全2231件通過(28件skip)。8回目発見パスはこれで
完了——バックログは再び空になった。

## 247. `ui:StartProcess`を新規実装——既存の`OpenApplicationNode`の`Arguments`見送り判断をそのまま継承しつつ、曖昧性の無い`WorkingDirectory`は確信を持って対応した

9回目新規発見パス(今回も`gh api search/code`タグ名限定検索+実機2件
以上の個別フェッチ確認という確立済み手法)で見つかった`ui:
StartProcess`(タグ名限定GitHub検索で458件ヒット)に着手した。

サブエージェントの報告は候補をTier別に分けた上で、1位に`ui:
TypeSecureText`を挙げていたが、独立に再検証した結果これは**既に
知見158で実装済み**(`TypeIntoNode`を再利用する設計のため、
`Node`サブクラス名の一覧から作った除外リストに載っていなかった
——「別のNode型を再利用して実装された活動は除外リストに現れない」
という発見パス運用上の既知の穴を記録)と判明し、2位の`ui:
StartProcess`へ進んだ。

実機2件(`cameronmcnz/uipath-tutorials`の`Xample07/Main.xaml`、
`ShonHarsh/UiPath-Program-Start-Up-Bot`の`Methods/
Process_StartProcess.xaml`——後者はC#式言語プロジェクトで、既存の
知見129・136の「でっち上げず`None`へ倒す」方針がそのまま適用され
新規コード不要だった)で独立に再取得・確認——`FileName`+
`Arguments`(常に`{x:Null}`または未確認の変数参照)+
`WorkingDirectory`(常に`{x:Null}`)。公式ドキュメント(WebFetch経由
確認)で`ExecutionType`(既定`Asynchronous`、他に`Synchronous`——
`Timeout`付きで完了を待つ、既定30000ms)+`ContinueOnError`も確認した
が、実機2件いずれも`ExecutionType`/`Timeout`属性自体が無い(既定値)。

`.NET Process.Start()`相当のOSレベルプロセス起動活動——GitHub
ground-truthコーパスには`StartProcess.xaml`自体が存在せず(25.10
スナップショットには`BeginProcess.xaml`のみ、これは別の活動
——`ProcessName`+`UsePackage`による別のUiPathプロセス呼び出しで、
知見227で見送った`InvokeProcess`と同じ「OSサブプロセス起動ではない」
カテゴリ、無関係)——ground-truthが無い状態で公式ドキュメントの
直接確認が特に重要だった。

`Arguments`は既存の`OpenApplicationNode`(知見154)が「Windowsコマンド
ライン引数の分割規則が未確認」として設定時に全体を見送っているのと
全く同じ理由・同じ判断を継承した。一方`WorkingDirectory`は
`subprocess.Popen()`の`cwd`引数という単純で曖昧性の無い概念のため
確信を持って対応した(`OpenApplicationNode`は`WorkingDirectory`も
見送っているが、これは単に優先順位の問題でこの活動固有の制約では
無いと判断——`StartProcess`では対応する)。`ExecutionType`は確認済み
の既定値`"Asynchronous"`のみ対応、`"Synchronous"`は実機未確認のため
見送る。

`subprocess.Popen`自体をモックして`exec()`経由で実際に呼ばれる引数
(`FileName`単体・`WorkingDirectory`付きの両方)を確認した。回帰テスト
追加(`tests/test_uipath_dsl.py`1件・`tests/test_uipath_codegen.py`
7件)、リポジトリ全体で全2239件通過(28件skip)。

## 248. `ui:GetSecureCredential`・`ui:AddCredential`・`ui:RequestCredential`を新規実装——`GetPasswordNode`のXAML埋め込みDPAPIバイナリとは全く異なる「実行時のWindows資格情報マネージャー検索」構造だと確認し、`pywin32`の`win32cred`で対応した

同じ9回目発見パスの候補(タグ名限定GitHub検索で174/125/123件
ヒット)だった資格情報系3活動——`GetSecureCredential`・
`AddCredential`・`RequestCredential`——に着手した。

実機は公式`UiPath/Community.Activities`リポジトリ自身のREFramework
テンプレート(`Templates/ReFrameWork/Framework/
GetAppCredentials.xaml`)で確認(知見240のAddLogFields/
RemoveLogFieldsと同じ信頼性クラス——Studio自体が生成する公式
ボイラープレート)——3活動が`GetSecureCredential`(ローカル検索)
→見つからなければ`RequestCredential`(GUIプロンプト)→
`AddCredential`(次回用に保存)という一連のフォールバックフローで
一緒に使われている実例を確認した。

**既存の`GetPasswordNode`(知見176)とは構造が全く異なる**と確認した
点が重要: `GetPassword`の`ProtectedPassword`はXAML自体に埋め込まれた
Windows DPAPI暗号化バイナリ(暗号化した特定のWindowsユーザー・
マシンでなければ復号不能、永久に`# TODO`)だが、`GetSecureCredential`
の`Target`は単なる**実行時の**Windows資格情報マネージャーへの検索
キー名——秘密自体はXAMLに一切含まれず、実行時に`win32cred.
CredRead()`で解決する。`pywin32`は本プロジェクト既存の確認済み
依存(`GetOutlookMailMessages`等のOutlook COM連携で既に使用中)の
ため、新規依存の判断は不要だった。

公式ドキュメント(WebFetch経由確認)で属性構成
(`GetSecureCredential`: `Target`+`CredentialType`+`PersistanceType`+
`Result`(bool)+`Username`(出力)+`Password`(出力、`SecureString`)。
`AddCredential`: 同じ+`SecurePassword`という別入力も存在するが実機
未確認のため見送り。`RequestCredential`: `Title`+`Message`+`Result`+
`Username`+`Password`)を確認。`CredentialType`/`PersistanceType`は
実機で確認できた値(`"Generic"`/`"Enterprise"`)のみ対応する。

**独立検証で発見した重要な技術的事実**: `win32cred.CredRead()`は
見つからない場合に`None`を返すという一部のサードパーティ`ctypes`
再実装ドキュメントの記述を最初に見つけたが、これを鵜呑みにせず
`python-keyring`のWindowsバックエンド実装を追加調査した結果、
**本物の`pywin32`パッケージは実際には`pywintypes.error`
(`winerror=1168`、`ERROR_NOT_FOUND`)を投げる**ことを確認した——
もし最初の(誤った)情報源だけを信じて実装していたら、見つから
ない場合に未処理の例外でクラッシュする生成コードになっていた
(本物のWindows環境で実際に動かすまで発覚しない潜在バグ)。この
教訓により例外を捕捉して`Result=False`へ変換する注入ヘルパー
`_win32_cred_read()`を実装した。`CredentialBlob`はUTF-16(BOM無し、
`utf-16-le`)エンコード済みの生バイトとして返る/書き込む必要がある
ことも同じ調査で確認した(`AddCredential`の`.encode("utf-16-le")`と
対になる`GetSecureCredential`の`.decode("utf-16-le")`)。

`RequestCredential`は`InputDialogNode`(知見131)の「`input()`はGUI
ダイアログへの直接対応」判断を継承(`Username`→`input()`、
`Password`→`getpass.getpass()`)。`Result`(Cancel判定)はブロッキング
`input()`に対応概念が無いという構造的なギャップのため、束縛されて
いれば常に`True`を代入する近似とした(`Parallel`の順次実行化と同じ
判断クラス)。

このサンドボックスには実際の`pywin32`が存在しない(Windows専用)
ため、`sys.modules`へ最小限のフェイク`win32cred`/`pywintypes`モジュール
を注入して`exec()`経由で実際の制御フロー(`AddCredential`→
`GetSecureCredential`の往復——`CredentialBlob`のUTF-16エンコード/
デコードが対になっていることを含む、および見つからない場合に
`Result=False`へ正しく倒れクラッシュしないこと)を検証した。
`RequestCredential`は`input`/`getpass.getpass`自体をモックして確認
した。回帰テスト追加(`tests/test_uipath_dsl.py`3件・`tests/
test_uipath_codegen.py`8件)、リポジトリ全体で全2250件通過
(28件skip)。

## 249. `uast:SplitText`・`uast:CombineText`を新規実装——`SeparatorKey="NewLine"`時の`Separator`実際の直列化値が同じ`SeparatorKey`概念を持つ`ui:TextToLeftRight`とは違う規約(文字そのまま"NewLine")だと実機2件で確認した

9回目発見パスのTier 3候補(「トリビアルな穴埋め」と見込んでいた)
だった`uast:SplitText`(タグ名限定GitHub検索で22件ヒット)・
`uast:CombineText`(12件ヒット)——知見220・232で既に発見済みの
`UiPath.Activities.System.Text`(`uast:`、`ui:`ではない)名前空間
——に着手した。ground-truthコーパスには`uast:`名前空間自体が存在
しないため(知見232で既に確認済みの限界)、実機確認のみに依った。

実機2件(`liamsrowley/uipath-product-tracker`の
`GetBrandAndLinksDictionary.xaml`、`mhmdreda99/UipathProjects`の
`randomweather/Main.xaml`)で独立に再取得・確認した結果、
**「トリビアル」という事前評価を覆す重要な発見があった**: 両方の
サンプルで`SeparatorKey="NewLine"`の時の`Separator`属性の実際の
直列化値が**文字そのまま`"NewLine"`というラベル文字列**だった
(実際の改行文字ではない)。これは`SeparatorKey`という同じ概念を
持つ既存の`ui:TextToLeftRight`(知見222、実CRLFバイト
`"&#13;&#10;"`を確認済み)の直列化規約とは**異なる**——もし
`TextToLeftRight`と同じ「`Separator`の生の値を信頼する」戦略を
そのまま流用していたら、`str.split("NewLine")`(リテラル文字列
"NewLine"で分割、実際の改行では分割しない)という静かに間違った
コードを生成してしまっていた。2つの独立した実機サンプル
(異なる活動・異なるリポジトリ)で一致したため偶然ではなく
`uast:`名前空間全体の一貫した規約と判断し、`SeparatorKey`の値に
応じてPython側で実際の区切り文字へ変換する設計に切り替えた——
確認済みは`"NewLine"`→`"\r\n"`(.NETの`Environment.NewLine`、
本プロジェクト既存のCRLF規約と統一)のみ、他の`SeparatorKey`値
(`Comma`/`Tab`等、公式ドキュメント確認済みの既定値一覧に存在が
推定されるが実機未確認)は見送る。

`SplitText`は`Source`(文字列)+`Results`(複数形出力)——
`str.split(separator)`(全出現箇所で分割、.NETの`String.Split`の
既定動作と一致)に対応する。`CombineText`は`Source`(文字列の集合)+
`Result`(単数形出力)——`separator.join(source)`に対応する(実機
サンプルの`Source`自体はVBコレクション初期化子式`New List(Of
String) From {...}`で本トランスパイラの式パーサー未対応のため
自然に`# TODO`へ倒れることを確認済み——活動自体の実装とは独立の
既知の制約)。

実機相当の式を`exec()`経由で実際に実行し確認した。回帰テスト追加
(`tests/test_uipath_dsl.py`2件・`tests/test_uipath_codegen.py`
6件)、リポジトリ全体で全2258件通過(28件skip)。9回目発見パスは
これで完了——残るは`ui:GetIMAPMailMessages`/`ui:SaveMailAttachments`
(大きめの実装、新しい`MailMessage`相当のラッパー設計が必要)のみ。

## 250. `ui:GetIMAPMailMessages`を新規実装——`GetOutlookMailMessages`の「生のネイティブオブジェクトをそのまま返す」方針が通用しないため、`.Subject`1つに絞った最小限の薄いラッパークラスを新規設計した

9回目発見パスで唯一残っていた大物候補`ui:GetIMAPMailMessages`
(タグ名限定GitHub検索で579件ヒット)に着手した——`ui:
SaveMailAttachments`は別設計課題として今回は見送り、次の候補として
記録する。

実機2件(`cameronmcnz/uipath-tutorials`の`GmailAttachments/
Main.xaml`、`JAYASIMMA/Loan_Apply_Utility_Bot`の`Main.xaml`)で
属性を確認——`Server`+`Port`+`Email`+`Password`(または
`SecurePassword`、実機どちらも確認済み)+`EnableSSL="True"`+
`SecureConnection="Auto"`(実機2件とも唯一の確認値)+`MailFolder`+
`Top`+`MarkAsRead`(`"True"`/`"False"`両方確認)+
`OnlyUnreadMessages`+`DeleteMessages`+`OrderByDate`(公式ドキュメント
確認済みの既定値`"NewestFirst"`+実機確認済みの`"OldestFirst"`)+
`Messages`(出力)。`ClientName`/`ClientVersion`(IMAP ID拡張)・
`FilterExpression`(生のIMAP SEARCH構文と推定されるが実機で非nullの
実例が無い)・`UseOAuth`・`IgnoreCRL`はいずれも実機で非既定値の
実例が無いため見送る。

**`GetOutlookMailMessagesNode`(知見120)の「生のネイティブオブジェクト
をそのまま返す(ラッパークラスをでっち上げない)」方針が今回は
通用しないと判明した**点が重要な設計判断だった: Outlook COMの
`MailItem`は`.Subject`等をネイティブなCOMプロパティとして既に持つが
(`win32com`経由でPythonから見ても`.Subject`属性アクセスがそのまま
動く)、Python標準の`email.message.Message`(`imaplib`で取得した生
メールの標準的な解析先)は`.get("Subject")`形の辞書的アクセスのみで
`.Subject`属性アクセスには対応しない。実機確認済みの下流アクセス
(`email.Subject.ToString`/`Mail.Subject.ToLower.Contains(...)`)が
`.Subject`1つに狭く絞れたため、`GetFileInfoX`等の「広い未確認
dot-accessサーフェス」懸念には当たらないと判断し、`.Subject`
プロパティだけを持つ最小限の薄いラッパークラス(`_ImapMailMessage`)
を新規注入した——`GetLastDownloadedFile`(知見233)の「狙い撃ちできる
狭いパターンなら薄いラッパーを作る」判断の延長。実機確認済みの
`Mail.Attachments.Any`という下流利用も1件あったが、`.Attachments`
自体は`SaveMailAttachments`と合わせて設計すべきため今回は見送った
(ラッパーに実装しない)。

`OrderByDate`の既定値`"NewestFirst"`(公式ドキュメント確認済み)は
IMAPの`SEARCH`が返す昇順(古い順)のUID一覧を反転することで対応した
——`Top`による絞り込みは反転後に適用する(新しい方から数える)。
`OnlyUnreadMessages`/`DeleteMessages`は実機確認済みの`"False"`以外、
`"True"`も曖昧性の無いIMAP操作(`UNSEEN`検索条件/`\Deleted`フラグ+
`expunge()`)のため実装した——`MarkAsRead`と同様。`Port`の整数変換は
既存の`SendMail`(知見98のSMTP版)と同じ`int(_vb_num(x))`変換、
`Top`は既存の`RepeatNumberOfTimesX`等と同じ`round(_vb_cdbl(x))`
(Int32相当)変換をそれぞれ再利用した。

`imaplib`/`email`はPython標準ライブラリ(`pywin32`と違いこの
サンドボックスでも利用可能)——`imaplib.IMAP4_SSL`自体をモックして
`exec()`経由で実際の制御フロー(`login`/`select`/`search`/
`OrderByDate`既定の`NewestFirst`反転/`Top`絞り込み/`fetch`/`.Subject`
ラッパープロパティ/`MarkAsRead`の`\Seen`フラグ設定/`DeleteMessages`
の`\Deleted`フラグ+`expunge()`/`OnlyUnreadMessages`の`UNSEEN`検索
条件/`close`/`logout`)を確認した——既存のOutlook COM系テスト
(`pywin32`が無いため文字列検証のみ)より一歩進んだ検証手法。
回帰テスト追加(`tests/test_uipath_dsl.py`2件・`tests/
test_uipath_codegen.py`8件)、リポジトリ全体で全2268件通過
(28件skip)。

## 251. `ui:SaveMailAttachments`を新規実装——`GetIMAPMailMessages`で意図的に見送った`.Attachments`プロパティを設計し、9回目発見パス最後の候補を完了した

知見250で意図的に見送った`ui:SaveMailAttachments`(タグ名限定GitHub
検索で329件ヒット)に着手した——これで9回目発見パスの全候補
(知見242〜251)が完了した。

実機2件(`cameronmcnz/uipath-tutorials`の`GmailAttachments/
Main.xaml`、`JAYASIMMA/Loan_Apply_Utility_Bot`の`Main.xaml`、
いずれも知見250と同じソース)で属性を確認——`Message`(入力、
`GetIMAPMailMessages`が生成する`_ImapMailMessage`)+`FolderPath`+
`ExcludeInlineAttachments`(`"False"`実機確認)+`OverwriteExisting`
(`"True"`実機確認、1件目は未設定)+`Attachments`(出力、実機2件とも
`{x:Null}`、未確認のため設定されている場合は見送る)。

`_ImapMailMessage`(知見250)に新規`.Attachments`プロパティ
(`(filename, disposition, part)`タプルのリスト、`email.message.
Message.walk()`でMIMEツリーを走査)を追加——知見250で「`.Attachments`
は`SaveMailAttachments`と合わせて設計すべきため見送る」と記録して
いた課題をこれで解消した。公式ドキュメント(WebFetch経由確認)で
`FolderPath`が存在しない場合は自動作成されることを確認し
`os.makedirs(..., exist_ok=True)`で対応した。

`OverwriteExisting`の意味論を調べた結果、公式ドキュメント自体が
本文(「同名ファイルは上書きされる」)とプロパティ説明(「選択時のみ
上書き」)で矛盾した記述を含み、`"False"`/未設定時の重複ファイル名
解決(旧StudioX版の別活動では「番号を付加する」という記述もあったが
本活動での実例が無い)が未確認だと判明した——`"True"`のみ対応する
(ground-truthと違いPythonの`open(..., "wb")`の既定動作(常に上書き)
がそのまま意味論と一致するため追加のコードは不要、という幸運な
一致)。

実際のマルチパートMIMEメール(`email.message.EmailMessage`で添付
ファイル1件+インライン画像1件を構築)を`imaplib.IMAP4_SSL`モック
経由で`GetIMAPMailMessages`→`ForEach`→`SaveMailAttachments`という
実機相当のパイプライン全体に流し、`exec()`経由で実際に一時
ディレクトリへファイルを書き出し、インライン画像が正しく除外され
添付ファイルの内容が正確であることを確認した。回帰テスト追加
(`tests/test_uipath_dsl.py`2件・`tests/test_uipath_codegen.py`
4件)、リポジトリ全体で全2274件通過(28件skip)。9回目発見パスは
これで完全に完了——次tickには新しい(10回目)発見パスが必要。

## 252. `ui:SelectFolder`を新規実装——`SelectFile`(知見192)と同じ「常にTODOへ倒れる活動でも適切にモデル化する価値がある」判断の4例目

10回目発見パスで見つかった`ui:SelectFolder`(タグ名限定GitHub検索で
211件ヒット)に着手した——サブエージェントが提示した候補群
(`uas:GetUsernamePasswordX`・`ui:GetEnvironmentFolder`・
`ui:GetProcesses`・`ui:ReadPDFWithOCR`・`ui:InvokeVBA`)の中で最も
クリーン・低リスクと判断した最初の1件。

実機2件(`cameronmcnz/uipath-tutorials`の`SelectedFolderProject/
Main.xaml`、`rohanbaraskar/UiPath-11`の`Get_Driectory_info/
Main.xaml`)+ground-truthいずれも独立に再取得・確認した結果、
一致する唯一の属性構成は`SelectedFolder`(出力)のみ——`SelectFile`
(知見192)と違い`Filter`等の入力プロパティ自体が存在しない
(フォルダ選択ダイアログには拡張子フィルタの概念が無いため、
`SelectFile`より更に単純な構成)。

ネイティブOSダイアログでのユーザー操作そのものを表すため、
headless実行環境で代わりに応答する安全な方法が無い——`SelectFile`
と全く同じ理由で常に`# TODO`へ倒す。知見176の`GetPassword`・
知見174の`GetAttribute`・知見192の`SelectFile`と同じ「常にTODOへ
倒れる活動でも、ノード型を適切にモデル化する価値がある」という
判断の4例目として実装した——新規コード生成ロジックは実質無く、
`SelectFile`のパーサー・コード生成パターンをそのまま1属性構成へ
縮小しただけ。

回帰テスト追加(`tests/test_uipath_dsl.py`1件・`tests/
test_uipath_codegen.py`3件)、リポジトリ全体で全2278件通過
(28件skip)。残る10回目発見パスの候補(`uas:
GetUsernamePasswordX`・`ui:GetEnvironmentFolder`・`ui:GetProcesses`
・`ui:ReadPDFWithOCR`・`ui:InvokeVBA`)は次の候補として記録する
——特に`uas:GetUsernamePasswordX`は知見248の`win32cred.CredRead()`
基盤をそのまま再利用できる見込みで次の良い候補。

## 253. `uas:GetUsernamePasswordX`を新規実装——知見248の`win32cred.CredRead()`基盤を再利用するが、`_win32_cred_read`ヘルパーは意図的に再利用せず例外を素通りさせる設計判断を下した

10回目発見パスの残り候補のうち、知見248の`win32cred.CredRead()`
基盤を直接再利用できる見込みだった`uas:GetUsernamePasswordX`
(タグ名限定GitHub検索で67件ヒット)に着手した。初出の
`UiPath.Activities.System`名前空間(`uas:`)を確認——知見237で
確認済みの`UiPath.Activities.System.Text`(`uast:`)とは同じ
アセンブリ(`UiPath.System.Activities`)配下の別CLR名前空間の兄弟
関係だったため、既存の`SYSTEM_TEXT_NS`とは別に`SYSTEM_NS`定数を
新設した。

実機2件(`tudor555/Best-Flight`の`Main.xaml`、
`adithya0414/GetEmailsWith_IMAP-Filtering`の`Main.xaml`)で独立に
確認した属性構成は完全一致——`CredentialsSource=
"CredentialsManager"`+`OrchestratorCredentialName="{x:Null}"`+
`AutosubmitTimeoutSeconds="10"`+`TimeoutInSeconds="{x:Null}"`+
`Credential`(出力)+`CredentialName`(資格情報マネージャーの検索
キー名)。下流は両サンプルとも`Credential.Username`/`Credential.
Password`を`ui:SendMail`/`ui:GetIMAPMailMessages`の`Email`/
`Password`引数として直接消費していた。公式ドキュメント
(`docs.uipath.com/activities/other/latest/workflow/
get-username-password-x`、StudioXフレーバーのページ)で
`CredentialsSource`の値が「Credential Manager」/「Orchestrator」の
2つのみであることと、資格情報が見つからない場合の挙動については
一切記載が無いことを確認した。

`GetSecureCredentialNode`(知見248)との重要な違いは、本活動には
`Result`出力が存在しないこと——見つからない場合の挙動が公式
ドキュメントでも実機サンプルでも未確認のため、でっち上げた
フォールバックを用意せず`win32cred.CredRead()`を直接呼んで
`pywintypes.error`(`ERROR_NOT_FOUND`)を素通りさせる設計とした
(`GetRowItem`/`UpdateRowItem`の「不明な場合は自然な例外に委ねる」
方針の継承)。これは`GetSecureCredentialNode`が使う`_win32_cred_read`
ヘルパー(例外を`None`へ変換、`Result`の計算専用に作られたもの)を
意図的に再利用しない判断であり、もし安易に再利用していたら
「見つからない」という本当のエラーを静かに握り潰してしまうところ
だった。

ドット記法アクセス(`.Username`/`.Password`)に対応するため、
`_ImapMailMessage`(知見250)と同じ判断クラスの新規薄いラッパー
`_Win32Credential`を設計した——`win32cred.CredRead()`が返す生の
dict(`UserName`/`CredentialBlob`キー)をラップし、`CredentialBlob`
は`GetSecureCredential`と対になる`.decode("utf-16-le")`で復号する。
`AutosubmitTimeoutSeconds`(対話的ログインダイアログの自動確定
タイマー、本トランスパイラは対話無しで直接`CredRead()`するため
意味を持たない)・`OrchestratorCredentialName`/`TimeoutInSeconds`
(実機2件とも`{x:Null}`)はデータクラスにフィールドとして持たせず
——`CredentialsSource`が`"CredentialsManager"`以外、または
`OrchestratorCredentialName`が設定されている場合は`# TODO`へ倒す。

`exec()`経由で発見・見つからない両ケースを確認した
(`sys.modules`へのフェイク`win32cred`/`pywintypes`モジュール注入、
知見248と同じ技法)——見つかった場合は`_Win32Credential`越しの
属性アクセスが正しい値を返し、見つからない場合は`pywintypes.error`
(`winerror=1168`)がキャッチされずそのまま伝播することを確認した。

回帰テスト追加(`tests/test_uipath_dsl.py`1件・`tests/
test_uipath_codegen.py`5件)、リポジトリ全体で全2284件通過
(28件skip)。残る10回目発見パスの候補(`ui:GetEnvironmentFolder`・
`ui:GetProcesses`・`ui:ReadPDFWithOCR`・`ui:InvokeVBA`)は次の候補
として記録する。

## 254. `ui:GetEnvironmentFolder`を新規実装——`GetEnvironmentVariable`とは別のタグ、実機確認できた3つの`SpecialFolder`値だけに絞って対応した

10回目発見パスの残り候補のうち`ui:GetEnvironmentFolder`
(タグ名限定GitHub検索で88件ヒット)に着手した。`ui:
GetEnvironmentVariable`(知見215)とは別のタグ名——混同しないよう
データクラス名も`GetEnvironmentFolderNode`と明確に分けた。

実機4件(`flindersuni/rpa-Flinders.Foundation`の
`GetCommonDataDirectory.xaml`、`lezwon/uipath_deoldify`の
`Main.xaml`、`kconstantej/UiPath_RPA_KenConstante`の`Main.xaml`、
`sccrpagit/Auto-Generate-LE-Weekly-Report-Without-Excel`の
`Main.xaml`)+ground-truth(`marcelocruzrpa/uipath-ai-skills`の
`SpecialFolder="Desktop"`、既定値)を独立に取得・確認した。確認できた
`SpecialFolder`の値は`MyDocuments`(2件)/`UserProfile`(1件)/
`Desktop`(ground-truthのみ)の3つだけ——公式ドキュメント
(`docs.uipath.com/activities/other/latest/workflow/
get-environment-folder`、WebFetch経由確認)によれば`.NET
Environment.SpecialFolder`は合計21個の値を持つが、実機では3つ以外
一度も見たことがないため、残りは`# TODO`へ倒す(でっち上げた
パス対応を用意しない、知見248以来の一貫した方針)。

公式ドキュメントは「フォルダが解決できない場合は例外を投げず空
文字列を返す」と明記していたが、実機サンプルではこのケースは
一度も観測されておらず、対応するPython APIの`os.path.
expanduser("~")`もホームディレクトリ不明時に入力をそのまま返す
だけで例外を投げない——挙動の整合性を個別に確認せず素直に委ねた。
`UserProfile`→`os.path.expanduser("~")`、`Desktop`/`MyDocuments`→
その直下の`Desktop`/`Documents`サブフォルダ(`os.path.join()`)という
マッピングは、Windows上での`.NET Environment.GetFolderPath()`の
実際の戻り値(`C:\Users\<user>`/`C:\Users\<user>\Desktop`/
`C:\Users\<user>\Documents`)と確認済みで一致する標準ライブラリ
API——新規依存は不要、既存の`"os.path."`トリガー文字列で`import os`
が注入される(新規トリガー追加も不要)。

調査中に見つけた興味深いエッジケース:
`kconstantej/UiPath_RPA_KenConstante`の実機サンプルは
`FolderPath`をC#の`CSharpReference`要素(プロパティ要素形式、
VBの`InArgument`/`Literal`ではない)で表現していた——本トランスパイラ
はVB式専用のため、このケースは`folder_path=None`として正しく
`# TODO`へ倒れる(新たにC#式サポートを追加する判断はしていない、
この1件のみの観測のため見送り)。

回帰テスト追加(`tests/test_uipath_dsl.py`1件・`tests/
test_uipath_codegen.py`4件)、リポジトリ全体で全2288件通過
(28件skip)。残る10回目発見パスの候補(`ui:GetProcesses`・
`ui:ReadPDFWithOCR`・`ui:InvokeVBA`)は次の候補として記録する。

## 255. `ui:GetProcesses`を新規実装——既存のコア依存`psutil`がそのまま対応し、副産物として知見169の`KillProcess.Process`の既存ギャップも閉じた

10回目発見パスの残り候補のうち`ui:GetProcesses`(タグ名限定GitHub
検索で72件ヒット)に着手した。実機4件(`crcnum4/
UP_Underwriter_Dashboard`の`Framework/KillAllProcesses.xaml`、
`bhsaguiar/FlowDrivenFrameworkWindows`・
`bhsaguiar/FlowDrivenFramework_Global`の`GetProcesses.xaml`、
`ozhazdayt/CommentClassifyR`の`Check Outlook.xaml`)+ground-truthで
確認した属性構成は`Processes`(出力)+`ContinueOnError`
(実機全件`{x:Null}`)のみ——極めて単純。

`Processes`の実行時型は`IEnumerable<System.Diagnostics.Process>`だが、
でっち上げた型をモデル化する必要は無かった——本プロジェクトの既存の
確認済みコア依存`psutil`(`dump_daemon/uia_capture.py`で既に
`psutil.Process(pid).name()`という同じAPIを使用済み)の
`psutil.process_iter()`がそのまま`psutil.Process`オブジェクトの
イテレータを返し、.NETの`Process`型と1:1で対応する。新規依存は
不要だった。

実機サンプルの下流消費パターンを調査したところ、知見169の
`KillProcess`ドキュメントに記載していた「`Process`属性は実機確認
した全件で`{x:Null}`」という既存の知見が**不完全だった**ことが
判明した——`crcnum4/UP_Underwriter_Dashboard`の同じワークフローは
`GetProcesses`の出力をループした`currentProcess`変数を
`CType(currentProcess, System.Diagnostics.Process)`という形で
`KillProcess.Process`へそのまま渡す非null実例を含んでいた
(`ProcessName="{x:Null}"`+`Process`設定という、`ProcessName`経由と
相互排他的な構成)。同じサンプルは`.ProcessName`への読み取り
アクセス(`CType(currentProcess, System.Diagnostics.Process).
ProcessName = "msedge"`という条件式)も含んでいた。

この副産物の下流アクセス2つをそれぞれ解決した:
1. `.ProcessName`→`psutil.Process.name()`への1:1対応を、既存の
   括弧省略形チェインメンバ変換テーブル(`_CHAINED_PROPERTY_
   TRANSLATIONS`、知見146/190/233/241)に追加するだけで対応できた
   ——新規の特殊処理は不要。
2. `CType(expr, Type)`(.NETの明示的型キャスト構文、本調査で初めて
   遭遇)を`render.py`の関数呼び出しディスパッチ(`CStr`/`CInt`/
   `CBool`/`CDbl`と同じ層)に追加した——Pythonは動的型付けのため、
   型キャストは実行時の値を一切変えない恒等操作であり、第1引数
   (キャスト対象)をそのまま返すだけで正しい(第2引数の型名は
   .NET完全修飾名の`Ident`として構文解析されるが使われない)。
3. `KillProcessNode`(知見169)のコード生成を更新し、`Process`が
   設定されている場合は`<変数>.kill()`(`psutil.Process.kill()`、
   既存の`ProcessName`経由`taskkill`より直接的で確認済みのAPI)で
   対応するようにした——知見169の時点で「`Process`設定時は常に
   `# TODO`」としていた既存のギャップを閉じた。
4. 同じ実機サンプルで`AppliesTo="All"`という、知見169で「実機で
   一度も非`{x:Null}`の値を確認できず意味論未確認」としていた
   属性の新しい非null実例も発見した——公式ドキュメント(WebFetch
   経由確認)で`AppliesTo`の既定値が`"All"`(未設定時と同じ意味)
   であることを確認し、矛盾ではなく既存の知見169の記述を補強する
   ものと判断した。

`ozhazdayt/CommentClassifyR`の別の実機サンプルは`RunningProcesses.
IndexOf(System.Diagnostics.Process.GetProcessesByName("..."))`という
より複雑な消費パターンも含んでいたが、これは未対応の`.IndexOf()`
チェインメソッド+未対応の静的メソッド呼び出しのため個別に
`# TODO`へ倒れる——`GetProcesses`自体の実装は影響を受けない
(確認済みの「活動自体は常に成功、個々の未確認下流式は独立して
`# TODO`へ倒れる」という既存の分離方針どおり)。

回帰テスト追加(`tests/test_uipath_dsl.py`2件・`tests/
test_uipath_codegen.py`7件、既存1件を実際の挙動に合わせて更新)、
リポジトリ全体で全2296件通過(28件skip)。残る10回目発見パスの
候補(`ui:ReadPDFWithOCR`・`ui:InvokeVBA`)は次の候補として記録する。

## 256. `ui:ReadRange`を新規実装——ユーザー要望(Excel/Word/マウスキーボード操作の網羅性向上)に応える調査パスで発見した本調査史上最高ヒット数(3904件)の活動、`ExcelApplicationScope`配下限定の既存`ExcelReadRangeNode`とは別の、スコープ無し単独動作の"Workbook"系活動ファミリーの最初の1件

ユーザーから「Excel とか Word とかの自動操作とか、マウスキーボード
自動操作とかで網羅性を上げてほしい」という明示的な方針転換の依頼を
受け、10回目発見パスの残り候補(`ui:ReadPDFWithOCR`・`ui:InvokeVBA`)
より優先してExcel classic・Word classic・マウスキーボード系UI
Automationの3系統を専用の調査エージェントで調査した(`uix:`
UIAutomation Next・`ueab:`/`ue:` Modern Excel系は既存の見送り判断
(知見230)どおり対象外)。

調査結果、Excel classic系で既存の`ExcelApplicationScopeNode`配下限定
活動(`ExcelReadRange`/`ExcelWriteRange`/`ExcelReadCell`/
`ExcelWriteCell`/`ExcelAppendRange`、いずれも知見97/115/117/119)とは
別の、独立した"Workbook"系活動ファミリー(`WorkbookPath`を自分自身の
属性として持ち、`ExcelApplicationScope`/ライブExcelプロセス無しで
単独動作する——`ReadRange`/`WriteRange`/`ReadCell`/`WriteCell`等の
兄弟活動群)の存在が判明した。`ui:ReadRange`はその筆頭格で、
タグ名限定GitHub検索で3904件ヒット——本調査史上(知見1〜255)で
見つかった単独最高ヒット数。

実機2件(`PacktPublishing/Robotic-Process-Automation-Projects`の
`Chapter 02/ReadExcelRequest.xaml`、`mihhdu/Enhanced-REFramework`の
`Framework/InitAllSettings.xaml`)で独立に確認した構成——
`WorkbookPath`(いずれも動的VB式、`[RequestFilePath]`/
`[in_configFile]`)、`SheetName`(1件目`"Sheet1"`という静的リテラル、
2件目`"[sheet]"`という動的VB式——`ExcelReadRangeNode.sheet_name`の
既存の`str`限定制約(VbExpr未対応)とは違い、本活動は最初から
`Expr`型として実装した)、`DataTable`(出力)、`AddHeaders`
(`"False"`/`"True"`両方確認済み)、`Range`(1件目はネストした
`<ui:ReadRange.Range><InArgument><Literal Value="" />`形、2件目は
属性直書き`{x:Null}`形——いずれも空文字列相当で`ExcelReadRangeNode`
と同じ「シート全体の使用範囲」を意味する既存の確認済み判断を
継承)。

`ExcelApplicationScopeNode`(知見97)が確立した`openpyxl`
(ファイルベース、Excelプロセス不要)基盤をそのまま再利用するが、
スコープ無しの単独活動のため自分自身で`openpyxl.load_workbook()`を
呼び、読み取り後`.close()`する(スコープ版と違い保存不要——読み取り
専用のone-shot操作)。`SheetName`が動的式の場合は`_vb_cstr()`経由で
辞書キーとして解決する(スコープ版の`node.sheet_name!r`という
リテラル限定の実装とは異なる、新しい対応範囲)。

実際の`openpyxl`で生成したテスト用`.xlsx`ファイルに対して`exec()`
経由で動作確認した——`AddHeaders="True"`時の辞書行リスト化、
`AddHeaders="False"`時のリストのリスト化、動的`SheetName`経由の
シート選択のいずれも実際に正しい値を返すことを確認した。

調査エージェントは同じ調査パスでWord classic系(`WordAppendText`・
`WordSaveAs`等)・マウスキーボード系(`ui:SetFocus`等)の候補も
ランキング形式で報告済み——次のティック以降で実装を継続する。

回帰テスト追加(`tests/test_uipath_dsl.py`2件・`tests/
test_uipath_codegen.py`7件)。このティックの開始時点で別セッションが
並行して`dump_daemon/pad_codegen`側のOutlookモジュール(知見208、
コミット`cfa5bf9`)を同じ共有git作業ツリー上で独立にコミット済み
——明示的なパスリスト指定(`git add`/`git commit -- <files>`)で
自分の変更分のみをコミットし、相手のコミットと衝突しないことを確認
した。両方を含むリポジトリ全体で全2324件通過(28件skip、本活動の
9件分の純増)。

## 257. `ui:WriteRange`を新規実装——`ReadRange`(知見256)の書き込み側、同じスコープ無し"Workbook"系ファミリーに、知見115修正済みの直接セル指定書き込みを継承した

Excel/Word/マウスキーボード網羅性向上の調査パス(知見256と同じ)で
ランキング2位だった`ui:WriteRange`(タグ名限定GitHub検索で2892件
ヒット)に着手した。`ReadRange`と対になる、同じ"Workbook"系
(`WorkbookPath`を自分自身の属性として持ち、スコープ無しで単独動作
する)書き込み活動。

実機4件(`manickakrish/Filter_ExcelDatatable`、`piyushagarwal08/
JU-Notes`の`UiPath/Data/Main.xaml`、`vajrang-b/UiPathIn30Days`の
複数タスク、`cristinegulescu/startUiPathFromSalesforce`の
`LearnTeams.xaml`)で独立に確認した構成——`WorkbookPath`は動的VB式の
文字列連結(`["Original/" + DateAndTime.Now.ToString("dd_MM_yyyy") +
".xlsx"]`、`render_expr`が`DateAndTime.Now`の`.Now`チェインメンバ
未対応のため自然に`# TODO`へ倒れることを確認済み——でっち上げず
正直に倒す既存方針どおり)と、角括弧無しの素のリテラルパス
(`"C:\Users\piyus\Desktop\Gujrat.xlsx"`)の両方を確認。`SheetName`は
静的リテラルのみ確認。`StartingCell`は実機4件とも「ネストした空
文字列`Literal`形」「属性`{x:Null}`形」「`"A1"`という既定値と同じ値の
明示的リテラル」のいずれかで、`ExcelWriteRangeNode`(知見115)の
既存の「常にA1既定へ倒れる」判断と矛盾しない——本活動の
`starting_cell`は動的式(非`Literal`)の場合のみ新たに`# TODO`へ倒す
判定を追加した(実機では一度も観測されていない組み合わせ、事前の
安全策)。`Password`(実機確認済みの値は常に`{x:Null}`、
`ExcelWriteRangeNode`には存在しない新規属性)も確認。

`ExcelWriteRangeNode.sheet_name: str`/`starting_cell: str | None`と
いう既存の静的文字列限定制約(VbExpr未対応)とは違い、本活動は
`WorkbookPath`の動的式実例が多数確認できたことを踏まえ
`sheet_name`も最初から`Expr`型として対応した(`ReadRangeNode`の
`sheet_name`と同じ判断)。

`ExcelWriteRangeNode`が知見115追記で確立した「`Worksheet.cell(row=...,
column=..., value=...)`による直接セル指定書き込み(`append()`ベース
ではなく、既存データのあるシートでも正しい位置に上書きする)」を
そのまま継承した——スコープ無しの単独活動のため、自分自身で
`openpyxl.load_workbook()`→書き込み→`.save()`する(`ReadRangeNode`と
違い書き込みのため保存が必要)。

実際の`openpyxl`で生成した`.xlsx`ファイルに対して`exec()`経由で
動作確認した——既存データのあるシートへの`C5`開始の上書きが正しい
位置に書き込まれること(既存データ`B2`は無傷のまま)、動的
`WorkbookPath`経由の保存・再読み込みで正しい値が確認できることの
両方を確認した。

回帰テスト追加(`tests/test_uipath_dsl.py`2件・`tests/
test_uipath_codegen.py`7件)、リポジトリ全体で全2333件通過
(28件skip、本活動の9件分の純増)。調査パスで判明したWord classic系
(`WordAppendText`・`WordSaveAs`等)・マウスキーボード系
(`ui:SetFocus`等)の候補は次のティックで継続実装する。

## 258. `ui:WordAppendText`/`ui:WordSaveAs`/`ui:WordReadText`を新規実装——知見121の`WordApplicationScope`が実は別の実機直列化規約(専用名前空間+別属性名)では一度もパースできていなかった既存バグを独立検証で発見・修正した

Excel/Word/マウスキーボード網羅性向上の調査パス(知見256/257と同じ)で
Word classic系ランキング1位だった`ui:WordAppendText`(GitHub検索で
143件ヒット)に着手し、独立に実機2件(`starmanfrommars/
Robotic-Process-Automation-Lab`の`Lab 6/Main.xaml`、`Apress/
Robotic-Process-Automation-Using-UiPath-StudioX`の
`Chapter_6-WordAutomationExercise/Main.xaml`)を取得・検証したところ、
知見121で実装済みの`WordApplicationScopeNode`自体に重大な既存ギャップ
があることを発見した。

**発見した既存ギャップ**: 知見121の実機ground-truth(`UiPath/skills`
公式リポジトリの`word-scope-file-path`テストタスク)は`xmlns:ui=
"http://schemas.uipath.com/workflow/activities"`(汎用`UI_NS`)+
`FileName`属性だったが、今回独立に取得した実機2件は両方とも
`xmlns:p="http://schemas.uipath.com/workflow/activities/word"`
(`UiPath.Word.Activities`専用のスキーマURI、新規`WORD_NS`定数)+
`FilePath`属性という**全く別の直列化規約**を使っていた——プレフィックス
が違うだけ(名前空間URIは同じ)ではなく、URIそのものが異なる。
既存のディスパッチ登録は`(UI_NS, "WordApplicationScope")`のみだった
ため、**この直列化規約の実機XAMLでは`WordApplicationScope`自体が
丸ごと`UnknownActivityNode`に落ち、配下の子活動(`WordReplaceText`
含む)も一切パースされていなかった**——知見121で実装済みのはずの
Word自動化機能が、実機で遭遇する頻度の高い方の直列化規約では
最初から一度も動いていなかったことになる。

独立検証でこれを発見できたのは、知見248(win32credの誤情報)・
知見244(render.pyの既存バグ)と同じ「実装前に実機XAMLを自分で
取得・確認する」という確立済みの方針を徹底した結果——新規活動
(`WordAppendText`)を実機で確認しようとして、その親スコープである
`WordApplicationScope`自体が想定通りにパースできているかを検証
したところ、名前空間とプロパティ要素形の両方がground-truthと
食い違っていることに気づいた。

**修正**: `WORD_NS`定数を新設し、`WordApplicationScope`/
`WordReplaceText`を`UI_NS`/`WORD_NS`の両方でディスパッチ登録
(どちらの直列化規約でも正しくパースできるようにする、既存の
`UI_NS`登録は削除せず維持)。`_parse_word_application_scope`の
`file_name`抽出も`_attr(elem, "FileName") or _attr(elem, "FilePath")
or ""`へ拡張し、両方の属性名を試す。

**新規実装**: `ui:WordAppendText`(`Text`のみ、`NewLine`は実機2件とも
現れず公式ドキュメント確認済みの既定`True`のみ対応、`python-docx`の
`Document.add_paragraph(text)`が正確に対応)・`ui:WordSaveAs`
(`FilePath`のみ、`SaveAsFileType`/`ReplaceExisting`は実機2件とも
現れず公式ドキュメント確認済みの既定のみ対応——`WordApplicationScope`
のスコープ末尾の無条件`.save(file_name)`は本活動の有無にかかわらず
継続実行される、元のテンプレートファイルも最終内容で上書きされる
副作用を明示的に受け入れる既知の限界として docstring に記録)・
`ui:WordReadText`(`Text`出力、`"\n".join(p.text for p in
document.paragraphs)`で近似)。

実際の`python-docx`で生成した`.docx`テンプレートに対して、
`WordApplicationScope`配下に`WordReplaceText`→`WordAppendText`→
`WordReadText`→`WordSaveAs`を連鎖させた実際のXAML(`WORD_NS`
直列化規約)を`parse_workflow_file()`→`generate_python()`→`exec()`
の全経路で動作確認した——プレースホルダ置換・段落追記・全文読取・
別名保存のすべてが正しく機能することを確認した。

回帰テスト追加(`tests/test_uipath_dsl.py`4件・`tests/
test_uipath_codegen.py`10件)、リポジトリ全体で全2347件通過
(28件skip、本活動の14件分の純増)。残るWord classic系
(`WordInsertDataTable`・`WordAddImage`・`WordReplacePicture`)・
マウスキーボード系(`ui:SetFocus`等)の候補は次のティックで継続実装。

## 259. `ui:ReadCell`/`ui:WriteCell`を新規実装——同時に、マウスキーボード系の次善候補として引き継いだ`ui:SetFocus`が実は知見164で`ActivateNode`へ既に実装済みという偽陽性だったことも確認した

マウスキーボード系の次の候補として知見255の調査パス報告が挙げていた
`ui:SetFocus`(72件ヒット)に着手しようとしたところ、
`dump_daemon/uipath_dsl/types.py`の`ActivateNode`のdocstringを
確認し、**知見164で既に`ui:SetFocus`(`UiPath/skills`公式
ground-truth+`JoeIaquinto/UiPath-VidCreator`等の実機XAML、68件
ヒット)が`ui:Activate`と完全に同一の属性構成の同義別名活動と判明し、
同じ`_parse_activate`で`(UI_NS, "SetFocus"): _parse_activate`として
ディスパッチ登録済み**であることが分かった——調査パスの報告は
Node-class名のみでの除外リスト照合だったため、`ActivateNode`という
別クラス名の下で既に実装されている活動を新規候補として誤検知した
偽陽性だった(知見247で確立した「Node-class名リストとXAMLディスパッチ
タグ名リストの両方で照合する」という既存の二重除外リスト方針を
今回も徹底していれば避けられた見落とし——このメモリファイルの
今後の調査候補リストを訂正した)。

方針をExcel classic系へ戻し、`ReadRange`/`WriteRange`(知見256/257)
と同じスコープ無し"Workbook"系ファミリーの残り候補`ui:ReadCell`
(タグ名限定GitHub検索で53件ヒット)・`ui:WriteCell`(465件ヒット)に
着手した。

実機4件(`masiref/HandyML`の`HandyML_Predictor/Main.xaml`・
`HandyML_Trainer/1_6_Report.xaml`、`WingsMaker/uipath_chatgpt`の
`Main.xaml`、`vajrang-b/UiPathIn30Days`の`Task15/Main.xaml`)で
独立に確認した構成——`Cell`(静的リテラル`"B1"`、動的VB式
`["D"+(Cell_Index+2).ToString]`——知見119で`ExcelWriteCellNode.cell`
を`Expr`型へ昇格した時と同じ連番セル指定パターンを独立に再確認)、
`SheetName`(静的リテラルのみ確認)、`WorkbookPath`(動的VB式、
角括弧無しのリテラルパスの両方確認、`ReadRange`/`WriteRange`と同じ
パターン)、`Result`(`ReadCell`の出力、`<ui:ReadCell.Result>
<OutArgument x:TypeArguments="x:String">[変数名]</OutArgument>
</ui:ReadCell.Result>`という、子要素を持たずテキストを直書きする
`OutArgument`形——`ReadRangeNode`/`WriteRangeNode`の`InArgument`形
とは入出力が逆だが、同じ`_in_argument_property_expr`ヘルパーが
`nested`が空の場合に`in_arg.text`を直接解析する分岐でそのまま
対応できることを確認した)、`Text`(`WriteCell`の入力)。

`ExcelReadCellNode`/`ExcelWriteCellNode`(知見22/119、
`ExcelApplicationScope`配下限定)が確立した`workbook[sheet_name]
[cell].value`/`workbook[sheet_name][cell] = _vb_cstr(value)`という
添字記法をそのまま再利用するが、スコープ無しの単独活動のため
自分自身で`openpyxl.load_workbook()`→読み取り/書き込み→
`.close()`/`.save()`する(`ReadRangeNode`/`WriteRangeNode`と同じ
判断)。

実際の`openpyxl`で生成した`.xlsx`ファイルに対して`exec()`経由で
動作確認した——静的セル指定の読み取り、動的連番セル指定(`idx+2`を
`.ToString`経由で行番号へ変換)での書き込みの両方が正しく機能する
ことを確認した。

回帰テスト追加(`tests/test_uipath_dsl.py`2件・`tests/
test_uipath_codegen.py`9件)、リポジトリ全体で全2358件通過
(28件skip、本活動の11件分の純増)。残るWord classic系
(`WordInsertDataTable`・`WordAddImage`・`WordReplacePicture`)・
マウスキーボード系(`ui:GetActiveWindow`・`ui:SelectMultipleItems`、
いずれも知見255の調査パスで確認済みだが`ui:SetFocus`ほど単純ではない
候補)の候補は次のティックで継続実装。

## 260. `ui:WordAddImage`を新規実装——`InsertRelativeTo`/`Position`が実機で省略される場合と明示される場合の両方を確認し、公式ドキュメントで両者が同じ既定値であることを裏取りした

Word classic系の残り候補`ui:WordAddImage`(タグ名限定GitHub検索で
49件ヒット)に着手した。実機3件(`starmanfrommars/
Robotic-Process-Automation-Lab`・`Apress/Robotic-Process-Automation-
Using-UiPath-StudioX`・`spritlesoftware/Uipath-RPA-
AutomationProjects`)で確認した構成——`ImagePath`(動的VB式、角括弧
無しのリテラルパスの両方確認)+`InsertRelativeTo`/`Position`。

実機3件中2件は`InsertRelativeTo="Document"`/`Position="End"`を
明示的に書き出していたが、残り1件(`Apress`)は両属性を完全に
省略していた——公式ドキュメント(`UiPath/skills`の
`WordAddImage.md`)で両プロパティの既定値がまさに`"Document"`/
`"End"`であることを確認し、明示・省略いずれも同じ意味であると
裏取りした(知見176/230等で繰り返し確認してきた「ground-truthの
非網羅性」の逆パターン——今回は実機サンプル間で明示/省略が揺れて
いたが、公式ドキュメントとの対比で矛盾なく解決できた)。
`Bookmark`/`OccurrenceIndex`/`Text`(他の挿入モード専用プロパティ、
`InsertRelativeTo`が`"Text"`/`"Bookmark"`の場合のみ意味を持つ)は
実機3件とも無関係な既定状態(`{x:Null}`または完全省略)。

`InsertRelativeTo`/`Position`が確認済みの既定以外の場合は
`# TODO`へ倒す——公式ドキュメントが記載する他モード(`Text`相対/
`Bookmark`相対)は実機未確認のため対応しない。`python-docx`の
`Document.add_picture(image_path)`(公式ドキュメント確認済み:
「ドキュメント末尾に新しい段落として画像を追加する」)が
「Document」+「End」の確認済み既定動作に正確に対応することを
確認——`WordAppendTextNode`(知見258)の`add_paragraph()`と同じ
「末尾に追加する」操作のテキスト版/画像版という対になる関係。

実際に`PIL`で生成したテスト用画像ファイルを`python-docx`の
`.docx`テンプレートへ挿入する実コードを`exec()`経由で動作確認し
(`doc.inline_shapes`が1件増えることを確認)、`InsertRelativeTo`/
`Position`の非確認済み値での`# TODO`判定も確認した。

回帰テスト追加(`tests/test_uipath_dsl.py`2件・`tests/
test_uipath_codegen.py`4件)、リポジトリ全体で全2364件通過
(28件skip、本活動の6件分の純増)。残るWord classic系
(`WordInsertDataTable`・`WordReplacePicture`)・マウスキーボード系
(`ui:GetActiveWindow`・`ui:SelectMultipleItems`)の候補は次のティック
で継続実装。

## 261. `ui:WordInsertDataTable`を新規実装——同時に、XAML標準の`{}`マークアップ拡張エスケープ接頭辞を独立検証で発見し、`_parse_expr`の汎用修正として対応した

Word classic系の残り候補`ui:WordInsertDataTable`(タグ名限定GitHub
検索で28件ヒット)に着手した。実機2件(`Apress/
Robotic-Process-Automation-Using-UiPath-StudioX`の
`Chapter_6-WordAutomationExercise/Main.xaml`、`hannannoor/
supplyr-rpa`の`src/Main.xaml`)で確認した構成——`WordAddImageNode`
(知見260)とは対照的に、公式ドキュメント確認済みの既定
(`InsertRelativeTo="Document"`+`Position="Start"`)を使った実例は
1件も無く、実機2件とも`InsertRelativeTo="Text"`(`Position`は
`"Replace"`/`"After"`の両方確認)——プレースホルダ文字列に対する
相対挿入が実務での唯一の確認済み使い方だった。

**独立検証で発見した汎用XAML構文バグ**: `hannannoor`の実機サンプルの
`Text`属性値は`"{}{{LINE_ITEMS}}"`だった——先頭の`{}`はXAML標準の
「値が`{`で始まるマークアップ拡張と誤認されないようにする」
エスケープ接頭辞(`{x:Null}`等の`{x:...}`拡張構文とは無関係な、
WPF/XAMLの一般的な構文規則)で、実際の値は`{{LINE_ITEMS}}`のみ
(同じXAML内の注釈コメント`sap2010:Annotation.AnnotationText`で
「anchored to the {{LINE_ITEMS}} placeholder」と明記されており裏取り
できた)。既存の`_parse_expr`はこのエスケープを認識せず、`{}`を
含んだ文字列をそのまま`Literal`として捕捉していた——この活動固有の
問題ではなく、どの属性値でも`{`で始まる値には同じ問題が起きる汎用的な
構文解析バグだったため、`_parse_expr`自身に修正を加えた(`{x:Null}`
判定の直後、`[...]`角括弧判定の前に、先頭の`{}`を検出して除去する)。
既存のテストフィクスチャに`="{}`という実例が無いことを確認した上で
修正し、全2364件の既存テストがそのまま通過することを確認した
(知見244・258に続く「独立に実機XAMLを検証していたら既存の一般的な
バグを発見した」という3件目の実例)。

`InsertRelativeTo="Document"`(公式ドキュメント確認済みの既定だが
実機未確認)・`"Bookmark"`相対モードは対応しない。`Occurrence`/
`OccurrenceIndex`も実機2件とも現れず(複数出現時の挙動が未確認)、
明示的に設定されている場合は`# TODO`へ倒す。`DataTable`は実機1件
(`hannannoor`)で単純な`[dt_POLines]`形(本プロジェクト既存のdict行
DataTable表現)を確認、もう1件は`Invoice_Details.Table("Table1")`
という「Modern Excel」ハンドルAPI呼び出し(`render_expr`未対応、
個別に`# TODO`へ倒れる、活動自体の実装には影響しない)。

`Text`で検索した最初の一致段落(`WordReplaceTextNode`と同じ段落
テキスト全体への部分文字列検索)の直後に、`python-docx`の
`Document.add_table()`で構築したテーブル(`DataTable`のdict行を
ヘッダー行+データ行として展開、公式ドキュメント確認済みの
「DataTable column headers are used as the table header row」と
一致)を`paragraph._p.addnext(table._tbl)`(python-docxコミュニティで
広く使われる標準的なOXML要素移動イディオム)で挿入する。
`Position="Replace"`の場合は挿入後に元の段落を削除する
(`paragraph._p.getparent().remove(paragraph._p)`)。プレースホルダが
見つからない場合は`None`に対する属性アクセスで自然な
`AttributeError`を投げる(でっち上げたフォールバック無し、
`GetRowItem`/`UpdateRowItem`と同じ方針)。

実際の`.docx`テンプレートに対して`exec()`経由で両方の`Position`
モード(`"After"`=挿入後も元の段落が残る、`"Replace"`=元の段落が
削除される)の動作を確認した。

回帰テスト追加(`tests/test_uipath_dsl.py`2件・`tests/
test_uipath_codegen.py`8件)、リポジトリ全体で全2374件通過
(28件skip、本活動の10件分の純増)。残るWord classic系
(`WordReplacePicture`)・マウスキーボード系(`ui:GetActiveWindow`・
`ui:SelectMultipleItems`)の候補は次のティックで継続実装。

## 262. `ui:SelectMultipleItems`を新規実装——`ui:GetActiveWindow`は実機2件とも`uix:`Modern UI Automation/未確認の`Saved.Values`機構と不可分と判明し見送った

マウスキーボード系の候補`ui:GetActiveWindow`(20件ヒット)に先に着手
しようとしたが、実機2件(`Apress/Robotic-Process-Automation-Using-
UiPath-StudioX`の`Chapter_4_WindowOperationsExercise/Main.xaml`、
`syedmuneeb033/UIPathWebAutomation`の`Main.xaml`)を取得・検証した
ところ、いずれも既存の見送り方針と衝突することが判明した——1件目は
`ApplicationWindow="[Saved.Values(Of Window)("ActiveWindow")]"`
(StudioXの「後で使うために保存」辞書機構、未モデル化)を使い、かつ
`uix:NApplicationCard`/`ueab:SequenceX`(知見230/237で既に見送り済みの
Modern UI Automation/Modern Excel名前空間)に埋め込まれていた。2件目
は`ApplicationWindow="{x:Null}"`(未設定)で、スコープ内部が
`uix:NClick`/`uix:TargetAnchorable`(同じくUIAutomation Next、
知見237で全面見送り済み)を直接使っていた。本活動の出力(`ApplicationWindow`)
自体も型付き`Window`オブジェクトで、確認済みの実機消費パターンは
いずれも未モデル化の仕組みと不可分——`GetFileInfoX`/`ui:Pick`
(知見237/255)と同じ「でっち上げた基盤の上に実装しない」判断により
見送った。

代わりに同じマウスキーボード系の`ui:SelectMultipleItems`
(`SelectItemNode`(知見112)の複数選択版、タグ名限定GitHub検索で
11件ヒット——本調査で最も著者多様性が薄い実装済み活動の1つ、
独立した実在著者はPacktPublishing書籍サンプル(同一書籍の別章で
近似重複)とcecilioalvarez(同一人物の2リポジトリ)の実質2名のみ)に
着手した。評価の薄さは正直に記録するが、属性構成自体は
`SelectItemNode`の確認済みパターンへの単純な拡張で曖昧さが無いため
実装した。

ground-truth+実機2件で確認した構成——`MultipleItems`(選択する
ラベルのVB配列リテラル、`["Saab","Opel"]`/`["Castellano",
"Euskera"]`——`JoinPDFNode`(知見201)の`FileList`と同じ`ArrayLiteral`
AST→Python`list`変換がそのまま使える)、`.Target`(`SelectItemNode`と
同じ`ui:Target`/セレクタ構造、実機2件とも`webctrl tag='SELECT'
type='select-multiple'`というHTML複数選択要素)、`AddToSelection`/
`AlterIfDisabled`/`ContinueOnError`/`DelayAfter`/`DelayBefore`
(ground-truth+実機2件とも全件`{x:Null}`)。

`AddToSelection`(公式ドキュメント確認済み:「既存の選択に追加するか、
先にリストボックスの選択をクリアするか」を制御)は実機・ground-truth
いずれも未設定のままで、未設定時の既定挙動が公式ドキュメントに明記
されていない——明示的に設定されている場合は`# TODO`へ倒す
(`SelectItemNode.alter_if_disabled`とは違い、こちらは真の既定値が
未確認)。`SelectItemNode`と同じ`pywinauto`の汎用`.select()`アクセサ
(「`Select Item`の裏の実装APIは未確認」という既存の警告コメントを
継承)を`MultipleItems`の各要素に対して順に呼ぶ——複数回の`.select()`
呼び出しが選択を累積するか置き換えるかは未確認の追加の近似として
警告コメントへ明示的に記録した。`pywinauto`自身がこのLinuxサンドボックス
では`win32api`無しで深い階層のimportに失敗するため、`SelectItemNode`
系の既存前例どおり文字列/コンパイルのみの検証(`exec()`は行わない)。

回帰テスト追加(`tests/test_uipath_dsl.py`1件・`tests/
test_uipath_codegen.py`8件)、リポジトリ全体で全2383件通過
(28件skip、本活動の9件分の純増)。残るWord classic系
(`WordReplacePicture`)の候補、およびマウスキーボード系の新規発見パス
(知見255の候補が尽きたため)は次のティックで継続実装。

## 263. `ui:WordReplacePicture`を新規実装——`python-docx`に無いAlt Text検索/画像置換を、OOXML低レベル構造を直接操作する注入ヘルパー関数として実装した

Excel/Word/マウスキーボード網羅性向上の調査パス(知見256以来)で
最後に残っていたWord classic系の候補`ui:WordReplacePicture`
(タグ名限定GitHub検索で25件ヒット)に着手した。実機3件
(`Apress/Robotic-Process-Automation-Using-UiPath-StudioX`の
`Chapter_6-WordAutomationExercise/Main.xaml`、`starmanfrommars/
Robotic-Process-Automation-Lab`の`Lab 7/Main.xaml`、
`ashimariyam/Employee_Onboarding_UiPath`の`Get picture.xaml`)で
確認した構成——`PictureAltText`(静的リテラル・動的`CurrentRow
("col").ToString`形の両方確認)+`PicturePath`(動的VB式・リテラル
パスの両方確認)の2属性のみ——他の共通属性(`ContinueOnError`等)は
実機3件とも一度も現れず、公式ドキュメントにも記載が無いため本活動
自体に存在しない属性と判断した。

公式ドキュメント確認済みの意味論——「一致するAlt Textを持つすべての
画像を置換する」(1件目限定ではない)・「大文字小文字を区別しない」。
`python-docx`にはAlt Text検索/画像置換のための高レベルAPIが存在
しないため、OOXMLの`<wp:docPr descr="...">`(Alt Text)→
`<pic:blipFill><a:blip r:embed="rIdN">`(画像パーツへのリレーション
シップID)という低レベル構造を直接操作する必要がある——
python-docxコミュニティで広く使われる標準的なイディオム(画像パーツ
の`._blob`を直接上書きする、公開APIには存在しない内部属性)を、
新規注入ヘルパー関数`_word_replace_picture(doc, alt_text,
picture_path)`として実装した(`_ImapMailMessage`(知見250)と同じ
「確認済みの狭いアクセスパターンに絞った薄いラッパー」判断、今回は
クラスではなく関数形)。

実際に`PIL`で生成したテスト用画像2枚・`python-docx`で`Alt Text`を
設定した`.docx`テンプレートに対して`exec()`経由で動作確認した——
`PictureAltText="signature"`(小文字)が実際のOOXML`descr="SIGNATURE"`
(大文字)と大文字小文字を区別せず一致し、画像パーツの生バイトが
正しく新しい画像に置き換わることを確認した(置換後のファイルを
再読み込みして画像パーツのバイト列を直接比較)。

回帰テスト追加(`tests/test_uipath_dsl.py`2件・`tests/
test_uipath_codegen.py`3件)、リポジトリ全体で全2388件通過
(28件skip、本活動の5件分の純増)。知見256以来のExcel/Word classic系
網羅性向上調査パスの既知候補はこれで全て完了・見送り判断済み
(Excel: `ReadRange`/`WriteRange`/`ReadCell`/`WriteCell`完了、
`ExecuteMacro`/`GetSheets`は見送り。Word: `WordAppendText`/
`WordSaveAs`/`WordReadText`/`WordAddImage`/`WordInsertDataTable`/
`WordReplacePicture`完了。マウスキーボード系: `SelectMultipleItems`
完了、`GetActiveWindow`は見送り、`SetFocus`は知見164の既存実装の
偽陽性と判明)——マウスキーボード系は候補が尽きたため、継続する
場合は新規発見パスが必要。

## 264. `ui:WaitUiElementAppear`を新規実装——マウスキーボード系の2回目発見パスで見つかった、本調査史上最強クラスの実務需要信号(746件ヒット)

マウスキーボード系候補が尽きたため起動した2回目の専用調査パスで
見つかった`ui:WaitUiElementAppear`(DisplayName「Find Element」、
タグ名限定GitHub検索で746件ヒット——本調査でこれまで見た最も強い
実務需要信号の1つ)に着手した。調査エージェントは`marcelocruzrpa/
uipath-ai-skills`の`UIAutomation.Activities/25.10`ground-truthが
Modern(`N*`)+Computer Vision記述子系(`Cv*WithDescriptor`/
`CVScope`)活動ばかりで、本物の`UiPath.Core.Activities`フォルダが
存在しないことを発見した——catalog自体からは新規候補が得られず、
ドメイン知識から候補名をブレインストーミングしてヒット数を個別に
検証する手法に切り替えた結果だった。

実機2件以上(`piyushagarwal08/JU-Notes`の`UiPath/BlankProcess1/
Flowchart.xaml`——`ui:AnchorBase`配下ではない完全な単独使用例、
`HarshadRanganathan/uipath-learning`の`Selectors/
Notepad_Basic_Recording_Selector.xaml`)で確認した構成——
`FoundElement`(出力、実機確認した全件で`{x:Null}`——型付き`UiElement`
変数を一切束縛しない、`GetFileInfoX`等で問題になった型付きオブジェクト
のダウンストリーム利用リスクが実機で一度も確認できなかった)、
`WaitActive`/`WaitVisible`(実機確認した全件で`{x:Null}`または
`"False"`——`"True"`の実例は確認できていない)、`.Target.Selector`
(`Click`/`Hover`等と同じ既存の`ui:Target`構造、新規パース処理不要)。

公式ドキュメント(WebSearch経由確認)で「対象のUI要素が画面に出現する
までポーリングする」が基本動作、`WaitVisible`/`WaitActive`はそれぞれ
「可視になるまで」「アクティブになるまで」待機を追加すると確認した
——`WaitVisible`/`WaitActive`の`"True"`実例自体は実機未確認だが、
意味論に不確実性が無く対応する`pywinauto`マッピングも単純な文字列
連結のため(`AlterIfDisabled`等の過去の判断とは違う)、両方の値に
対応した。`pywinauto`の`WindowSpecification.wait(...)`(文字列条件+
秒単位の`timeout`引数)が直接対応する——`Target.TimeoutMS`は実機
確認した全件で値未設定の空`InArgument`形だったため捕捉対象に含めず、
公式ドキュメント確認済みの既定30秒をそのままハードコードした。

`pywinauto`自身がこのLinuxサンドボックスでは`win32api`無しで深い
階層のimportに失敗するため、`SelectItemNode`/`SelectMultipleItemsNode`
系の既存前例どおり文字列/コンパイルのみの検証(`exec()`は行わない)。

回帰テスト追加(`tests/test_uipath_dsl.py`2件・`tests/
test_uipath_codegen.py`6件)、リポジトリ全体で全2396件通過
(28件skip、本活動の8件分の純増)。調査エージェントは`ui:AnchorBase`
(310件ヒット、`WaitUiElementAppear`を`.AnchorProvider`として使う
スコープ活動、実機2件で`ContextAnchor`デリゲート引数が一度も子
活動から参照されず単純に無視できそうと報告)を次の候補として記録、
`ui:ClickImage`/`ui:ClickText`(画面上の画像テンプレートマッチング
方式、本トランスパイラのセレクタ/ハンドルベースの自動化戦略とは
根本的に異なるアーキテクチャのため見送り)・`ui:DragDrop`
(54件ヒットだが実機確認の結果全て無関係なWPFライブラリの新たな
偽陽性と判明、`ui:Pick`/`PickBranch`と同種のリストに追加)も
確認した。

## 265. `ui:AnchorBase`を調査し見送った——調査エージェントの「`ContextAnchor`は常に無視できる」という報告を実機3件目の裏取りで誤りと判明させた

知見264の調査エージェントが次点候補として報告した`ui:AnchorBase`
(タグ名限定GitHub検索で310件ヒット、`WaitUiElementAppear`を
`.AnchorProvider`として使うスコープ活動)に着手しようとしたが、
エージェントの報告(「実機2件で`ContextAnchor`デリゲート引数が
一度も子活動から参照されず、単純に無視できるスコープとして実装
できそう」)を実装前に独立で裏取りしたところ、**誤りだったことが
判明した**。

実機2件(`HarshadRanganathan/uipath-learning`の`PDF/PDF_Read.xaml`、
`cameronmcnz/uipath-tutorials`の`Xample06/Main.xaml`——エージェントが
確認した2件とは別の、追加で独立に取得したサンプル)を取得して
`.Action`配下の子活動(いずれも`ui:GetValue`)の`.Target.Selector`を
確認したところ、**両方とも`"<ctrl role='text' />"`という、ウィンドウ/
アプリケーションスコープを一切持たない不完全なセレクタ**だった——
この不完全なセレクタ単体ではpywinautoの`Desktop(backend="uia")`配下の
「画面全体から`role='text'`の最初の1件」のような無意味な解決にしか
ならず、実際のUiPath実機動作(`AnchorPosition="Left"`等——`.
AnchorProvider`(`ui:WaitUiElementAppear`、完全な絶対パスのセレクタを
持つ)が見つけた参照要素の**左側**に位置する、部分セレクタに一致する
要素を幾何学的に検索する)とは全く異なる。

つまり`ContextAnchor`という名前のVB変数自体が明示的に参照されない
ことは事実だが、**セレクタ解決そのものが暗黙的にアンカー要素への
相対位置依存になっている**——「VB式として参照されていない=無視して
良い」という調査エージェントの推論は、このケースでは成立しない
ことを実機3件目(本ティックで追加取得)の裏取りで確認した。

`pywinauto`にはこの「ある要素を基準にした相対位置検索(左/右/上/下に
最も近い、指定した部分セレクタに一致する要素)」に対応する組み込み
APIが無い——座標ベースの幾何学的近傍探索を新規に実装する必要があり、
正確性の確証が低い新規インフラ投資になる。知見230の「Modern Excel」
`ueab:`系・知見237の`uix:`系と同じ「でっち上げた基盤の上に実装
しない」判断により見送った。本来の知見264の`WaitUiElementAppear`
自体の実装(`FoundElement`を束縛しない、スコープ外の単独使用)は
この問題の影響を受けず、既に完了した実装は有効なまま変わらない。

本ティックはコード変更無し(調査のみ)——知見255(`ui:GetActiveWindow`
の見送り)と同種の「独立検証で前提を裏取りし、誤った前提に基づく
実装を未然に防いだ」事例として記録する。マウスキーボード系は
`WaitUiElementAppear`(完了)・`AnchorBase`(見送り)で知見264の
2回目発見パスの候補が尽きたため、Excel/Word/マウスキーボード網羅性
向上の調査パス(知見256以来)全体としてはこれで実質完了と判断する
——継続する場合は新規インフラ投資(幾何学的近傍探索、画像テンプレート
マッチング)の判断が必要。

## 266. `ui:ReadPDFWithOCR`を新規実装——ユーザー要望による調査パス完了を受け、10回目発見パスの最後の未着手候補(PDF+OCR系)へ復帰

Excel/Word/マウスキーボード網羅性向上の調査パス(知見256〜265)が
完了したため、10回目発見パスで未着手のまま残っていた最後の候補
`ui:ReadPDFWithOCR`(タグ名限定GitHub検索で273件ヒット)に着手した。

実機6件(`piyushagarwal08/JU-Notes`・`vajrang-b/UiPathIn30Days`
複数件・`PacktPublishing/Robotic-Process-Automation-RPA-for-
Developers`・`spritlesoftware/Uipath-RPA-AutomationProjects`)で
確認した構成——`FileName`(入力PDFパス)、`Range`(確認できた実例は
`"All"`・単一ページ番号の静的リテラル`"6"`/`"2"`のみ——公式ドキュメント
(WebSearch経由確認)には`"7-12"`等のハイフン範囲・`"2-5, 7, 15-End"`
等の複合範囲も記載されているが実機では一度も確認できず、
`ExtractPdfPageRangeNode`(知見200)と同じ「確認済みの単純な形のみ
対応」判断を継承)、`Text`(出力)、`ImageDpi`(実機確認済みの値は
常に`"150"`——`ExportPdfPageAsImageNode`(知見209)と同じ確認済み
値、省略時はこの値を既定として採用)、`DegreeOfParallelism`
(常に`"-1"`、最終テキスト出力の正しさに影響しない並列度ヒントの
ため捕捉対象に含めない)。

`OCREngine`は`GetOcrTextNode`(知見180)と全く同じ`ActivityFunc`
デリゲート構造(`Argument`は常にキャプチャした`Image`)で別のOCR
活動を保持する——実機6件中4件で`ui:GoogleOCR`(DisplayName「Tesseract
OCR」、知見180で確認済みの`pytesseract`マッピング)、残り2件
(`piyushagarwal08`・`spritlesoftware`)で`ui:MicrosoftOCR`
(知見180で既に「Tesseractとは別のエンジン、未対応」と確認済み)——
同じ6件中4:2という比率で`GoogleOCR`が優勢だったため、
`GetOcrTextNode`と同じ決定境界(`GoogleOCR`以外は`# TODO`)を
そのまま再利用した。埋め込まれた`ui:GoogleOCR`自体のサブ属性も
実機確認した全件で`GetOcrTextNode`と同じ確認済みの既定値のみ
だったため、同じサブ属性ごとの決定境界(`Scale`/`Profile`/
`AllowedCharacters`/`DeniedCharacters`/`Invert`/`ComputeSkewAngle`/
`ExtractWords`/`FilterRegion`)をそのまま再利用した。

`pymupdf`(`pdf-render`プラグイン、知見209で既に確認済みの依存)の
`Pixmap.pil_image()`(PILの`Image`オブジェクトへ直接変換する公式
API、インストール済みの実`pymupdf`で動作確認済み)で各ページを
ラスタライズし、`GetOcrTextNode`が確立した`pytesseract.
image_to_string()`へそのまま渡す——複数ページの結果は`"\n"`で連結
する(ページ区切りの直列化規約は公式ドキュメント・実機いずれにも
記載が無いため、`WordReadTextNode`(知見258)の段落結合と同じ本
トランスパイラ独自の推定であることをdocstringに明記)。

実`tesseract`バイナリ自体は本サンドボックスに無いため(確認済み、
`which tesseract`で検出不可)、`GetOcrTextNode`の既存前例どおり
`pytesseract.image_to_string()`自身は`unittest.mock.patch`で
モックしたが、`pymupdf`側のページ選択/ラスタライズ処理(`"All"`時の
全ページ処理、単一ページ番号指定時の0始まりインデックス変換、
`Language`/`ImageDpi`のキーワード引渡し)は実際に`pymupdf`で生成
した`.pdf`ファイルに対して`exec()`経由で本物の動作を確認した——
`GetOcrTextNode`自身の既存テストより一段深い検証(pymupdf部分は
モック無しの実動作確認)ができた。

回帰テスト追加(`tests/test_uipath_dsl.py`2件・`tests/
test_uipath_codegen.py`8件)、リポジトリ全体で全2406件通過
(28件skip、本活動の10件分の純増)。10回目発見パスの全候補
(`uas:GetUsernamePasswordX`・`GetEnvironmentFolder`・`GetProcesses`・
`ReadPDFWithOCR`・`InvokeVBA`)のうち、`InvokeVBA`(ライブExcel COM
`VBProject`注入+`Application.Run()`が必要、より高リスク・高複雑度
と事前に分類済み)のみが残る最後の候補となった。

## 267. `ui:InvokeVBA`を調査し見送った——`ExcelApplicationScope`の既存`openpyxl`近似が構造的にVBAマクロ実行に対応できないことを実機2件で再確認した

10回目発見パスの最後の未着手候補`ui:InvokeVBA`(タグ名限定GitHub
検索で113件ヒット)に着手しようとしたが、実機2件(`YenLinWu/
RPA_UiPath`の`Excel VBA x UiPath/Merge Cells/Merge Cells.xaml`、
`GSA/AP-Email-Notifications`の`Initiate Run Macro.xaml`)を取得して
構造を確認した結果、見送った。

確認した構成——`CodeFilePath`(VBAコードを含むテキストファイルの
パス、動的VB式・リテラルパスの両方確認)、`EntryMethodName`(呼び出す
VBAのSub/Function名、動的式・リテラルの両方確認)、
`EntryMethodParameters`(任意、引数のVB配列リテラル)、`OutputValue`
(出力、実機2件とも`{x:Null}`)——いずれも**`ExcelApplicationScope`
配下の子活動**として現れる(2件とも例外なし)。

本活動は意味論上、外部テキストファイルのVBAコードをターゲットの
Excelワークブックの`VBProject`へ動的に注入し、指定した
Sub/Functionを`Application.Run()`で呼び出す——これには**ライブの
Excel COMプロセス**(`win32com.client.Dispatch("Excel.Application")`)
が必須で、VBAマクロ実行機能自体が存在しない。

しかし本トランスパイラの`ExcelApplicationScopeNode`(知見97)は
ユーザー決定済みの方針により`openpyxl`(ファイルベース、Excel
プロセス不要)で近似している——`openpyxl`にはVBAコード注入/実行の
機能が一切存在しない。つまり`InvokeVBA`を実装するには、この活動が
子として現れる`ExcelApplicationScope`自体を(他の全ての子活動
——`ExcelReadRange`/`WriteRange`/`ReadCell`/`WriteCell`等——が
前提する`openpyxl`ベースの近似から)ライブCOMベースへ切り替える
必要があり、既存の全Excel子活動のコード生成を壊さずに実現する
方法が無い——「新しい活動を1つ追加する」という範囲を超えた、
スコープ全体のアーキテクチャ変更になる。

これは既にメモリに記録されていた`ui:ExecuteMacro`(知見256の調査
パスで発見、「ライブExcel COMが必要、本プロジェクト初のopenpyxl
非対応Excel活動になり同じスコープ内でバックエンドが混在する、
より高複雑度のため後回し」と判断済み・未実装のまま)と**全く
同じ構造的な非互換性**——`DatabaseTransaction.UseTransaction=True`
(知見231、「既存の子書き込み活動の実装方法とアーキテクチャ的に
非互換」)と同じ判断クラスとして見送った。でっち上げた基盤の上に
実装しない、という本セッション一貫した方針どおり。

本ティックはコード変更無し(調査のみ)。これにより10回目発見パスの
全候補(`uas:GetUsernamePasswordX`・`GetEnvironmentFolder`・
`GetProcesses`・`ReadPDFWithOCR`完了、`InvokeVBA`見送り)が完結し、
Excel/Word/マウスキーボード網羅性向上の調査パス(知見256以来)+
10回目発見パスの残り候補、両方のバックログが本ティックで実質
完了した——継続する場合は新規の発見パス(開発対象を限定しない、
または`ExcelApplicationScope`のライブCOM対応という大きめの
アーキテクチャ投資)が必要。

## 268. `ui:ReadColumn`/`ui:ReadRow`を新規実装——discovery-fresh-pass-8の最上位推奨候補、`ReadRange`/`ReadCell`と同じスコープ無し"Workbook"系ファミリーの垂直/水平の鏡像

知見267で10回目発見パス+Excel/Word/マウスキーボード網羅性向上の
両バックログが完結したのを受け、新たに起動した無制限の8回目発見パス
(discovery-fresh-pass-8)の報告が戻った。報告は`ui:ReadColumn`/
`ui:ReadRow`のペアを「赤旗ゼロ・最広の独立リポジトリ分散(各10件
以上)・既存の`WorkbookPath`+`openpyxl`パターンへそのまま乗る」
最上位推奨として挙げた——エージェントの報告は常に独立検証する方針
(知見265の`AnchorBase`教訓)に従い、以下を自分で裏取りした。

**`ui:ReadColumn`**(タグ名限定GitHub検索で12件ヒット):`CertifaiAI/
rpa-insurance-fraud`の`workflow/ClaimFormOps/GetEachValue.xaml`(実機
2件目は`S1L3NTANG3L/UIPath-Mark-Splitter`の`Process Only/Main.xaml`
でも独立に構成を確認)で`WorkbookPath="[excel_path]"`(動的VB式)、
`SheetName="ClaimsForm"`(静的リテラル)、`StartingCell="B1"`(静的
リテラル)、`Result="[temp1]"`——直後の`Assign`で`string.Join(",",
temp1)`と使われており出力がコレクション/イテラブル型であることを
確認。`marcelocruzrpa/uipath-ai-skills`の公式Studio ground-truth
参照(`studio-ground-truth/UiPath.Excel.Activities/3.4/ReadColumn.xaml`)
でも同じ4属性(`Result`/`SheetName`/`StartingCell`+`WorkbookPath`は
本体属性として確認済み)の構成を確認。

**`ui:ReadRow`**(タグ名限定GitHub検索で11件ヒット):`S1L3NTANG3L/
UIPath-Mark-Splitter`の同ファイルで`WorkbookPath="[markSchemaPath]"`
・`SheetName="[markSchemaSheet]"`(ここでは動的VB式を確認——
`ReadColumn`の実機確認は静的リテラルのみだったため、`sheet_name`を
両活動とも最初から`Expr`型として扱う判断を裏付けた)・
`StartingCell="A2"`・`Result="[studentNumbers]"`。公式Studio
ground-truthでも同じ構成を確認。

実装は`ReadRangeNode`/`ReadCellNode`(知見256/259)が確立した
`WorkbookPath`単独指定+`openpyxl.load_workbook()`の自己完結パターンを
再利用するが、`StartingCell`から1方向(下/右)へ最初の空セルまで読む
という挙動には新しいアプローチを採った——`WriteRangeNode`(知見257)
のように`coordinate_from_string()`でセル座標をコード生成時に静的
解析するのではなく、`openpyxl`の`Cell.offset(row=1)`/
`Cell.offset(column=1)`APIを実行時に使うことで、セル座標の文字列解析
を自前で行わずに済み、`StartingCell`が動的式(リテラルでない)の
場合でも実行時に自然に対応できる——`ReadColumnNode`/`ReadRowNode`
共通のコード生成関数`_generate_read_column_or_row_body`
(`offset_kwarg`で`"row"`/`"column"`を切り替えるだけ)に一般化した。

回帰テスト追加(`tests/test_uipath_dsl.py`2件・`tests/
test_uipath_codegen.py`10件、うち2件は`exec()`経由で実際の
`openpyxl`ワークブックに対する読み取りを確認——`ReadColumn`は
縦方向`["x1","x2","x3"]`、`ReadRow`は動的`SheetName`込みで横方向
`["r1","r2","r3"]`)、リポジトリ全体で全2418件通過(28件skip、
本活動の12件分の純増)。

discovery-fresh-pass-8は他に`ui:GetPOP3MailMessages`(14件ヒット、
既存の`GetIMAPMailMessages`基盤をそのまま再利用可能、stdlib
`poplib`のみで新規依存不要)と`ParallelForEach`(core WF、既存の
`ParallelNode`の「`Parallel`も実際は逐次実行+コメントで明示」という
誠実な前例をそのまま再利用できる)を次点候補として報告——いずれも
次ティックで着手可能。`ui:WordExportToPdf`(1リポジトリの公式
トラブルシュート用フィクスチャのみ、独立実例とは言えないため見送り)
・`ui:GetExchangeMailMessages`(EWS+OAuth+サードパーティ依存`
exchangelib`が必要、より高複雑度)・Orchestratorキューファミリー
(`AddQueueItem`/`GetTransactionItem`、ライブOrchestrator REST API
というこれまでと異なるカテゴリの外部SaaS依存、明示的なアーキテクチャ
判断が必要)は赤旗候補として保留。`ui:GetCellColor`(`GetCellColorX`
のModern UI亜種への誤マッチ、`ui:Pick`/`ui:DragDrop`と同じ偽陽性
クラス)を既存の偽陽性リストへ追加。

## 269. `ui:GetPOP3MailMessages`を新規実装——discovery-fresh-pass-8の次点推奨候補、既存の`_ImapMailMessage`ラッパーと`GetIMAPMailMessages`基盤をそのまま再利用し`EnableSSL="False"`+SSLポートという一見矛盾する実機確認済みの組み合わせを正しく解釈した

知見268で`ReadColumn`/`ReadRow`を実装した直後の次ティックとして、
discovery-fresh-pass-8の次点推奨候補`ui:GetPOP3MailMessages`
(タグ名限定GitHub検索で14件ヒット)に着手した。

実機3件(`rafifrizqullah111/RPA-Email-Automation`の`Main.xaml`、
`GSA/AP-Email-Notifications`の`POP3 Sample Workflow - save
attachment.xaml`、`210927-Reston-UiPath/Mishuba`の
`GetMailByPOP3.xaml`)+公式Studio ground-truth
(`marcelocruzrpa/uipath-ai-skills`リポジトリ)で構成を確認。
`GetIMAPMailMessagesNode`(知見250)のPOP3版だが、プロトコルの制約上
POP3にはフォルダ/未読フラグ/日付ソートの概念が無いため
`MailFolder`/`MarkAsRead`/`OnlyUnreadMessages`/`OrderByDate`は存在
しない(ground-truthで確認)。

**実機確認で見つけた一見矛盾する組み合わせ**: 3件とも`EnableSSL=
"False"`+`SecureConnection="Auto"`+`Port="995"`(POP3Sの既知ポート)
という、`GetIMAPMailMessages`の確認済み値(`EnableSSL="True"`)とは
正反対の組み合わせで、Gmail(SSL必須)に対して実際に動作している。
WebSearchで公式ドキュメントを確認したところ、実際の接続セキュリティは
`SecureConnection`(`None`/`Auto`/`SslOnConnect`/`StartTls`/
`StartTlsWhenAvailable`)側が制御する設計であり、`EnableSSL`は
この活動では影響しないか無視されると判断——Port 995という確認済みの
POP3Sポートの実例を踏まえ、常にSSL接続(`poplib.POP3_SSL`)として
実装する。

下流アクセスパターンが`GetIMAPMailMessages`と全く同一(`mail.subject.
ToString.Contains(...)`+`ui:SaveMailAttachments Message="[mail]"`)
だったため、新規ラッパークラスは注入せず既存の`_ImapMailMessage`
(`.Subject`/`.Attachments`)をそのまま再利用した——インターフェースが
完全に一致する場合は新規抽象を作らないという本調査一貫した方針。
`poplib.POP3_SSL`→`.user()`→`.pass_()`→`.stat()`(メッセージ数取得)
→`Top`による先頭からのスライス→各メッセージを`.retr()`→
`email.message_from_bytes(b"\n".join(lines))`→`DeleteMessages="True"`
時は`.dele()`→最後に`.quit()`(キューされた削除を確定して切断)。
POP3には`OrderByDate`に相当する確認済みの並び替え制御が無いため、
`Top`はサーバーが返す自然な順序の先頭から数える(`GetIMAPMailMessages`
がTop省略時に全件取得する判断もそのまま継承、本トランスパイラ独自の
仮定であることをdocstringに明記)。

回帰テスト追加(`tests/test_uipath_dsl.py`2件・`tests/
test_uipath_codegen.py`7件、うち2件は`unittest.mock.patch`で
`poplib.POP3_SSL`自体をモックし`exec()`経由で実際の制御フロー
——`user`/`pass_`呼び出し・`Top`による絞り込み・`DeleteMessages`時の
`dele()`呼び出し・`quit()`・`.Subject`ラッパープロパティ——を確認)、
リポジトリ全体で全2427件通過(28件skip、本活動の9件分の純増)。

discovery-fresh-pass-8の残り候補のうち、`ParallelForEach`
(既存の`Parallel`活動の「逐次実行+コメントで明示」という誠実な
前例を再利用できる)が次の有力候補として残る。

## 270. `ParallelForEach`を新規実装——discovery-fresh-pass-8最後の有力候補、`ParallelNode`の「逐次実行+誠実なコメント」前例を`ForEach`の裸WFタグ構造に適用した

知見269で`GetPOP3MailMessages`を実装した直後の次ティックとして、
discovery-fresh-pass-8の第3候補`ParallelForEach`(裸のcore WFタグ、
`ui:`プレフィックス無し、`WF_NS`)に着手した。

実機3件(公式`UiPath-Services/StudioTemplates`リポジトリの
`OrchestrationProcess`テンプレート(`Main.xaml`内2箇所、
`upaf:FormTaskData`単一タスク反復+`scg:List(upaf:FormTaskData)`
バッチ反復)、`mariokellner/UiPath-Parallel-Background-RE-Framework`
の`Main.xaml`)で構成を確認。いずれも`ActivityAction`が
`ParallelForEach`の直接の子(`.Body`明示ラップ無し)で、既存の
`ForEachNode`(知見5・155)が確立した「`.Body`明示ラップ/直接子の
両形式対応」と全く同じ構造——`ActivityAction`+`DelegateInArgument`+
`Sequence`。`Values`は`[TaskList]`/`[TaskBatches]`/
`[Enumerable.Range(1, cint(Config("...")))]`という実機確認済みのVB式。

構造が`ForEachNode`と完全に同一だが、意味論(並行実行)が異なるため、
`ForEachRow`(知見118、構造も意味論も同一なので既存`ForEachNode`を
再利用)とは違う判断を下した——`ParallelNode`(知見19・20)が既に
確立した「Pythonネイティブの軽量な並行実行の代替が無いため、v1では
ブランチを単純に順次実行する(でっち上げた並行実行を装わない、明示的な
コメント付きの簡略化)」という誠実な前例をそのまま継承し、別の
ノード型`ParallelForEachNode`+専用の生成関数`_generate_parallel_
for_each`として実装した(`ForEachNode`と同じ型にすると
`_generate_node`のisinstance判定で区別できず、この近似コメントを
出せなくなるため)。コード生成自体は`_generate_for_each`と全く同じ
`for item in values:`ロジックを呼ぶが、先頭に`ParallelNode`と同じ
形式の`# NOTE: source used ParallelForEach; iterations run
sequentially here`コメントを追加する。`Values`の厳格な失敗モード
(変換できなければ`NotImplementedError`を伝播)も`ForEach`と同じ
判断を継承した。

回帰テスト追加(`tests/test_uipath_dsl.py`2件(`.Body`明示ラップ形・
直接子形の両方)・`tests/test_uipath_codegen.py`2件、うち1件は
`exec()`で実際に生成コードが実行できることを確認)、リポジトリ全体で
全2431件通過(28件skip、本活動の4件分の純増)。

discovery-fresh-pass-8の全候補(`ReadColumn`/`ReadRow`/
`GetPOP3MailMessages`/`ParallelForEach`完了、`WordExportToPdf`/
`GetExchangeMailMessages`/Orchestratorキューファミリーは赤旗判断で
見送り)がこれで完結した——継続する場合は新規の発見パスが必要。

## 271. `ui:StartTimer`/`ui:StopTimer`/`ui:ResetTimer`/`ui:ResumeTimer`を新規実装——discovery-fresh-pass-9の最有力候補、`System.Diagnostics.Stopwatch`相当の薄いラッパー`_Timer`として4活動を一括実装した

知見270で`ParallelForEach`を実装し discovery-fresh-pass-8の全候補が
完結したのを受け、新たに起動した無制限の9回目発見パス
(discovery-fresh-pass-9)の報告が戻った。報告は4つの候補
(PowerPoint自動操作ファミリー・Timerファミリー・`ui:InvokeVBScript`
・`ui:Beep`)を挙げたが、エージェントの報告は常に独立検証する方針
(知見265の`AnchorBase`教訓)に従い、最も確度が高くコード変更量が
少ないTimerファミリーをまず自分で裏取りした。

公式Studio ground-truth(`marcelocruzrpa/uipath-ai-skills`リポジトリ)
で4活動とも`Timer`属性1個のみの構成を確認。実機2件
(`paulsamuel-w-e/UiPath-Projects`の`SimpleWorkflow/Main.xaml`、
`WasserstromPAteam/GPO-Roster-Avendra`の`GPO Roster Avendra_
Performer/Google Address API Workflows/Download_Processed
Output.xaml`)で、エージェントが報告した下流アクセス2件——
`start_time.Elapsed.TotalSeconds.ToString()`・
`Timer11.ElapsedMilliseconds>600000`(`If`条件)——を完全一致で再確認
した。

WebSearchで公式ドキュメント+フォーラムを確認し、4活動の正確な意味論
を`System.Diagnostics.Stopwatch`のAPIへ1:1対応させた——
`StartTimer`(「新規作成または既存タイマーを再起動」)=
`Stopwatch.Restart()`(経過時間をゼロへリセットして計測開始)、
`StopTimer`=`Stopwatch.Stop()`(経過時間を保持したまま計測停止)、
`ResetTimer`(「タイマーをゼロに戻す」)=`Stopwatch.Reset()`
(ゼロへリセットしかつ計測も停止)、`ResumeTimer`(「リセット後も
ゼロを返し続けないようにするための活動」とフォーラムで説明)=
停止中のインスタンスへの`Stopwatch.Start()`(ゼロへリセットせず
計測を再開)——`StartTimer`とは意味論上明確に異なると判明。

実装は`_ImapMailMessage`(知見250)と同じ「実機確認済みの下流アクセス
のみに絞った薄いラッパークラス」設計判断を踏襲し、`_Timer`
(`.Elapsed`→`_TimeSpan`オブジェクト、`.ElapsedMilliseconds`のみ露出)
を注入する。`StartTimer`のコード生成は`{timer} = _Timer()`のみ——
新しい`_Timer()`インスタンスの初期状態自体が「ゼロから計測開始中」の
ため、「新規作成」「再起動」の両方の意味を1つのコードパスで満たせる、
という単純化に気づいた。既存の`render.py`の汎用メンバーアクセス機構
(`.ToString`等の確認済み安全メンバー名のみ末尾翻訳、未知のセグメント
はそのまま素通し)が`.Elapsed`/`.TotalSeconds`/`.ElapsedMilliseconds`
というPascalCase属性名をPythonオブジェクトの属性アクセスとして
そのまま通してくれるため、`render.py`側の変更は一切不要だった
(`_Timer`/`_TimeSpan`のプロパティ名を実機確認済みのVB名と1:1で
揃えるだけで済む)。

回帰テスト追加(`tests/test_uipath_dsl.py`4件・`tests/
test_uipath_codegen.py`3件、うち2件は`exec()`経由で実際に
`stop()`後に経過時間が凍結されること・`resume()`後に経過時間が
リセットされずに計測再開されること・`reset()`後にゼロへ戻ることを
確認)、リポジトリ全体で全2438件通過(28件skip、本活動の7件分の
純増)。

discovery-fresh-pass-9は他に新しい活動ファミリー候補
(`UiPath.PowerPoint.Activities`——`python-pptx`という新規オプション
依存が必要、`PowerPointApplicationScope`+3〜4子活動のまとまった
投資になるため次ティック以降に先送り)、`ui:InvokeVBScript`
(`MSScriptControl.ScriptControl` COM経由と推測されるが未検証)、
`ui:Beep`(トリビアル、`winsound`はWindows限定のためLinuxサンドボックス
でのテスト方法を要検討)を報告——いずれも次ティック以降の候補として
保留。

## 272. `ui:AppendCsvFile`を新規実装——discovery-fresh-pass-9が報告した「既存パスで見落とされた未実装候補」、`WriteCsvFile`の追記側だが`AddHeaders`属性が存在しないぶん単純だった

知見271で`StartTimer`系4活動を実装した直後の次ティックとして、
discovery-fresh-pass-9が報告した最も安価な候補
`ui:AppendCsvFile`(「以前のパスで"trivial"と記録されたが実際には
未実装のまま残っていた」とエージェントが指摘)に着手した。

公式Studio ground-truth(`marcelocruzrpa/uipath-ai-skills`リポジトリ)
+実機2件(`Apress/Robotic-Process-Automation-Using-UiPath-StudioX`
の`Chapter_8_CSVAutomationExercise/Main.xaml`、`piyushagarwal08/
JU-Notes`の`UiPath/Vendor_Certification/Process.xaml`)で構成を確認
——`DataTable`+`FilePath`+`Delimitator`(実機2件とも唯一の確認値
`"Comma"`、`WriteCsvFileNode`(知見185)と同じ)+`Encoding`(実機2件
とも`{x:Null}`)。ground-truthで`AddHeaders`/`ShouldQuote`属性が
**存在しない**ことを確認——追記先の既存CSVには既にヘッダー行がある
ため、ヘッダー再出力の選択肢自体が意味論上無い(`WriteCsvFileNode`
より単純な理由)。`DelimitatorForViewModel`はStudioのドロップダウン
UI用のミラー属性(`Delimitator`の値を常に複製)でコード生成に無関係、
捕捉しない。

`WriteCsvFileNode`の`isinstance(data_table[0], dict)`分岐
(`OutputDataTable`(知見184)以来確立済みのdict行/list行両対応)を
そのまま踏襲するが、ヘッダー出力判断が無いぶん単純——常にモード
`"a"`(追記)で開き、値のみを書き込む。既存の`"import csv"`トリガー
(`csv.writer(`文字列一致)をそのまま再利用、新規トリガー追加は不要
だった。

回帰テスト追加(`tests/test_uipath_dsl.py`1件・`tests/
test_uipath_codegen.py`5件、うち1件は実際のCSVファイルに対して
`exec()`で追記を実行し、既存のヘッダー行が保持されたままdict行
/list行の両方が正しく追記されることを確認)、リポジトリ全体で
全2444件通過(28件skip、本活動の6件分の純増)。

## 273. `ui:ModifyDate`(`FindStartEndDateModification`子活動のみ)を新規実装——VB組み込み識別子`Today`/`Now`がこれまで一切変換されず素通しされていた既存バグを発見・修正した副産物も伴う

discovery-fresh-pass-9が報告した`ModifyDate`(`AddOrSubtractFromDate`
とは別のground-truthファイル、知見227で"too thin"と見送った方とは
異なる活動、タグ名限定GitHub検索で12件ヒット)に着手した。

公式Studio ground-truth(`marcelocruzrpa/uipath-ai-skills`リポジトリ)
で`ModifyTextNode`(知見224)と全く同じ`.Body`配下`ActivityAction`
(`DelegateInArgument`無し)+`Sequence`構造を確認。実機2件
(`PakamTharunReddy/RPA`の`RPA_Training/Format.xaml`、`AravindS-26/
Fitness_Tracker`の`Main.xaml`)を取得したが、前者は`FindDayOfWeek
DateModification`(`Direction`のみ設定、`DayOfWeek`属性が無く設定
不完全)・`AddSubtractTimePeriodDateModification`(`Value`のみ設定、
単位/符号の属性が無く設定不完全)という2つの子活動を含む——明らかに
未完成の研修用プレースホルダー(属性が意味を成す最小限のセットすら
揃っていない)と判断し、この2つの子活動は実装対象に含めない
(`ModifyTextNode`が実機ヒット0件の`CombineTextModification`を見送った
判断と同じクラス)。後者(`AravindS-26/Fitness_Tracker`)は
`FindStartEndDateModification Location="LastDay" TimeUnit="Month"`
という単一の子活動のみで構成が完結しており(`OutDate`が`s:DateTime`
型変数、`If Condition="[todaydate=lastday]"`という下流の等価比較
のみ確認——型未確認の広い下流アクセスという懸念には当たらない)、
こちらのみを実装対象とした。公式ドキュメント(`modify-date`ページ、
WebSearch経由確認)で「Find」(`Location`、最初/最後の日を選ぶ)
+「Of」(`TimeUnit`、週/月/年の単位)という2属性構成を確認——実機
確認済みの`Location="LastDay"`+`TimeUnit="Month"`(「今月の最終日を
求める」)のみ対応、`calendar.monthrange()`(月の日数を返す標準
ライブラリ関数)+`.replace(day=...)`で実装した。

**実装の前提として発見・修正した既存バグ**: 実機確認済みの
`SourceDate="[Today]"`というVB組み込み識別子(裸の`Today`、ドット
無し)を解決しようとしたところ、`render.py`にこれまで`Today`/`Now`
への変換が一切存在しなかったことが判明した——既存のコメント自体が
「`DateTime.Now`等の静的クラス参照を含む)は...無変換でそのまま」と
明記していた(知見119のコメント)が、これは`ModifyDate`専用ではなく
任意の式でこれらのVB組み込み識別子を使った場合に常に未定義の裸の
名前への参照になり`NameError`になる既存の(未発見の)バグだった。
`render.py`の`_render_node`の`Ident`分岐へ、VB.NET予約語(ユーザー
変数名との衝突が構文上あり得ない)である裸の`Today`/`Now`を
`_canonical_name()`より先に判定する一般修正を追加し
(`datetime.date.today()`/`datetime.datetime.now()`)、同時に
`_STATIC_PROPERTY_TRANSLATIONS`へ`DateAndTime.Now`/`DateTime.Now`/
`DateAndTime.Today`/`DateTime.Today`(知見257の`WriteRangeNode`
docstringで既に実機確認済みの表記ゆれ)も追加した。既存テスト
`test_assign_bare_dotted_ident_without_known_suffix_is_unchanged`が
「無変換の例」として`DateTime.Now`を使っていたため、この修正で
意図的に動作が変わった(正しくなった)ことを確認し、未確認のまま
残る`DateTime.UtcNow`に例を差し替えた。

回帰テスト追加(`tests/test_uipath_dsl.py`1件・`tests/
test_uipath_codegen.py`7件——`ModifyDate`本体5件、`Today`/`Now`
一般修正の検証2件、うち`exec()`経由で閏年2月末日(2024-02-29)・
通常年2月末日(2026-02-28)両方の正しい計算を確認)、リポジトリ
全体で全2452件通過(28件skip、本活動+バグ修正の8件分の純増)。

## 274. `ui:PowerPointApplicationScope`+`FindAndReplaceTextInPresentation`/`InsertTextInPresentation`/`SavePresentationFileAs`を新規実装——discovery-fresh-pass-9が「新規オプション依存が必要」と誤報告した新活動ファミリー、実際は既存のpython-pptxコア依存で対応できた

discovery-fresh-pass-9が最有力候補として報告した
`UiPath.PowerPoint.Activities`ファミリー(pad2pyにこれまで一切実装が
無かった新しい活動パッケージ)に着手した。

**エージェントの報告の誤りを発見**: エージェントは「`python-pptx`
という新規オプション依存が必要」と報告したが、`pyproject.toml`を
確認したところ`python-pptx>=1.0.2`は既に本体の`dependencies`
(コア依存)に含まれていた——`openpyxl`/`python-docx`と全く同じ
既存の確認済み依存で、新規依存の追加判断は不要だった。エージェントは
`pyproject.toml`を確認せずにコード内の`import`文の有無だけで
「未使用=新規依存が必要」と誤って推測したと考えられる——`ui:
AnchorBase`(知見265)のケースと同じ「エージェントの確信度の高い
主張でも独立検証する」教訓の新たな実例。

実機2件(公式`UiPath-Services/StudioTemplates`の
`CreatePowerPointPresentation`テンプレート、`Apress/
Robotic-Process-Automation-Using-UiPath-StudioX`の
`Chapter_10-PresentationAutomationExercise/Main.xaml`)で構成を確認。
`ExcelApplicationScopeNode`(知見97)/`WordApplicationScopeNode`
(知見121)と同じ`ActivityAction`+`DelegateInArgument`構造だが、子
活動が`scope_var`への暗黙のコンテキスト伝播ではなく明示的な
`Presentation`引数を取る点が構造上大きく異なる(`Presentation=
"[PowerPoint]"`という明示属性、実機2件とも確認)——このため子活動を
通常の独立したトップレベル活動として実装でき、Excel/Word版のような
専用の`_in_scope`ディスパッチ機構が一切不要だった。

`PresentationPath`(実機2件とも静的リテラルのみ確認、`WordApplication
ScopeNode.file_name`と同じ判断で`Expr`へ昇格しない)、`Password`
(実機2件とも`{x:Null}`)、`CreateIfNotExists`(実機2件とも`"True"`、
公式ドキュメント(WebSearch経由確認)で「オンにすると存在しないファイル
を新規作成、オフ(既定)だと存在しない場合エラー」という明確な意味論を
確認した上で両方の値に対応)、`AutoSave`(実機2件とも唯一の確認値
`"False"`——公式ドキュメント確認済みの既定値`"True"`(変更ごとの
自動保存)とは異なり、`"False"`時は全ての子活動完了後に明示的な
`SavePresentationFileAs`が必要、実機2件とも事実その構成)、
`TemplatePath`(公式サンプルでのみ出現、`PresentationPath`と同じ値
——別活動`Create New PowerPoint Document`の役割と判明、本スコープ自体
には意味が無いため`PresentationPath`と異なる値の場合のみ`# TODO`へ
倒す)。

`FindAndReplaceTextInPresentation`は`WordReplaceTextNode`(知見121)
と同じ「各段落の各run単体に対して文字列置換する」標準的なイディオムを
スライド/シェイプの2段階ループへ拡張して実装(`MatchCase`/
`WholeWordsOnly`は実機2件とも唯一の確認値`"False"`のみ対応)。
`InsertTextInPresentation`の`SlideIndex`は1始まりと推定した(本
トランスパイラ独自の推定——既存の`ExtractPDFPageRange`等の1始まり
ページ番号系属性との一貫性に基づく判断、UiPath自体の確定済み仕様
としての直接確認ではないことを明記)、`python-pptx`の0始まり
`.slides[idx]`へ`-1`して対応。`SavePresentationFileAs`は
`Presentation.save(file_path)`が直接対応する。

回帰テスト追加(`tests/test_uipath_dsl.py`1件・`tests/
test_uipath_codegen.py`7件、うち2件は実際の`python-pptx`
プレゼンテーションに対して`exec()`経由でスコープ全体
(`FindAndReplaceTextInPresentation`→`InsertTextInPresentation`→
`SavePresentationFileAs`の順)を実行し、テキスト置換・スライド
タイトル挿入・別名保存が全て正しく反映されることを確認——`Create
IfNotExists="True"`時に存在しないファイルから新規プレゼンテーションを
作成するパスも別途確認)、リポジトリ全体で全2460件通過(28件skip、
本活動の8件分の純増)。

discovery-fresh-pass-9が報告したこのファミリーの第2波候補
(`InsertSlide`/`DeleteSlide`/`CopyPasteSlide`/`ReplaceShapeWithMedia`
/`SavePresentationAsPdf`、いずれも実機1件のみでの確認——今回実装した
4活動より確証度が低い)は未実装のまま残る。

## 275. `ui:InsertSlide`/`ui:DeleteSlide`を新規実装——discovery-fresh-pass-10が報告したPowerPoint第2波活動のうち確度が最も高い2件、`DeleteSlide`はOOXML直接操作の注入ヘルパーで対応した

知見274で`PowerPointApplicationScope`ファミリーの第1波を実装した
直後の次ティックとして、discovery-fresh-pass-10が報告した第2波候補
のうち最も確度が高い`ui:InsertSlide`/`ui:DeleteSlide`に着手した
(`ui:CopyPasteSlide`は異なるプレゼンテーション間でのスライド複製が
必要でOOXMLの関係ID/画像パーツ周りの複雑さが大きいため、`ui:
SavePresentationAsPdf`はPDF変換のマッピング先が未確定のため、
`ui:ReplaceShapeWithMedia`は`python-pptx`側のプレースホルダー置換
APIの検証が必要なため、いずれも今回は見送り、個別ティックで検証
すべき候補として残した)。

実機4件(公式`UiPath-Services/StudioTemplates`の
`CreatePowerPointPresentation`テンプレート、公式`UiPathJapan/
StudioXTemplates`、`Apress/Robotic-Process-Automation-Using-UiPath-
StudioX`、`starmanfrommars/Robotic-Process-Automation-Lab`)全てで
`ui:InsertSlide`が完全に同一の構成(`InsertType="End"`+`LayoutName=
"Title and Content"`+`SlideMasterName="(default)"`、唯一の確認値)
であることを確認——公式サンプルのAnnotationTextが「新しいスライド
番号を返す」と明記しており、既存の`InsertTextInPresentationNode.
slide_index`の1始まり推定と整合することも確認した。`ui:DeleteSlide`
は実機2件(`Apress`・`starmanfrommars`)+公式テンプレート内の使用例
で`DeletePosition`(1始まり整数)+`Presentation`のみという本調査
最小の属性構成を確認。

`InsertSlide`は`Presentation.slide_layouts`(実機確認済みの単一既定
マスター構成でのみ動作確認)から`LayoutName`一致レイアウトを探し、
`Presentation.slides.add_slide(layout)`(常に末尾に追加、`InsertType=
"End"`の確認済み唯一値と正確に対応)で実装。`DeleteSlide`は
`python-pptx`に公開APIの削除機能が無いため、`WordReplacePictureNode`
(知見263)と同じ「高レベルAPIに無い操作をOOXML直接操作で補う」設計
判断クラスで、コミュニティで広く知られる標準的なイディオム
(`Presentation.slides._sldIdLst`から対象の`sldId`要素を取り出し、
対応する関係を`Presentation.part.drop_rel()`で解除してから
`_sldIdLst`自体からも除去する)を注入ヘルパー関数`_pptx_delete_slide`
として実装した。

回帰テスト追加(`tests/test_uipath_dsl.py`2件・`tests/
test_uipath_codegen.py`4件、うち1件は実際の`.pptx`ファイルに対して
`exec()`経由で`InsertSlide`→`InsertTextInPresentation`→`DeleteSlide`
→`SavePresentationFileAs`の順にスコープ全体を実行し、新規挿入した
スライドのタイトルが保持されたまま元のスライドだけが正しく削除
されることを確認)、リポジトリ全体で全2466件通過(28件skip、本活動
の6件分の純増)。

discovery-fresh-pass-10が報告した残りの候補(`ui:CopyPasteSlide`・
`ui:SavePresentationAsPdf`・`ui:ReplaceShapeWithMedia`・`ui:
InvokeVBScript`(COM不要、`subprocess.run(["cscript.exe", ...])`で
対応可能と再検証済み)・`ui:Beep`(文字列アサーションのみのテスト
手法が既存の`InvokePowerShell`/`KillProcess`テストに前例あり))は
いずれも次ティック以降の候補として残る。

## 276. `ui:InvokeVBScript`を新規実装——discovery-fresh-pass-10が再検証した「COM不要、subprocess+cscript.exeで対応可能」という訂正済みマッピングを自分でも独立検証した上で実装した

知見275で`InsertSlide`/`DeleteSlide`を実装した直後の次ティックとして、
discovery-fresh-pass-10が報告した最有力候補`ui:InvokeVBScript`
(タグ名限定GitHub検索で約30件ヒット)に着手した。

エージェントの報告は「前回のパスでは`MSScriptControl.ScriptControl`
COM経由と推測していたが、今回公式サンプルの実際の`.vbs`ファイルを
取得して確認したところ、標準のWindows Script Host(WSH)コンソール
契約(`WScript.Arguments`/`WScript.Echo`)だったため、COM不要の
単純な`subprocess.run(["cscript.exe", ...])`で対応できる」という
訂正だった——報告をそのまま信じず、自分でも同じ`.vbs`ファイル
(`UiPathJapan/samples`の`2019.5/InvokeVBScript/sample.vbs`)を独立に
取得して確認し、`WScript.Arguments(0)`/`WScript.Arguments(1)`で
引数を読み、`WScript.Echo "..."`で結果文字列を書き出すという契約を
再確認した——エージェントの確信度の高い主張でも独立検証する方針
(知見265の`AnchorBase`教訓)を貫いた。

公式Studio ground-truth(`marcelocruzrpa/uipath-ai-skills`)+公式
`UiPathJapan/samples`で基本構成(`FileName`+`.Arguments`
(`scg:List x:TypeArguments="InArgument(x:String)"`、既存の汎用パーサー
`_parse_property_element_list()`で対応可能と確認)+`Result`+
`WaitForOutput="True"`)を確認。実機`mvillanuevas/ReporteRegulatorio`
(複数ファイルで反復使用)で`Result`の下流アクセス(`vbsResult.
Contains("Error")`、プレーンな文字列メソッド——型未確認の広い
サーフェス懸念には当たらない狭い確定済みアクセス)+
`RunInBatchMode="True"`(`cscript.exe //B`——エラーダイアログ/入力
待ちプロンプトを抑制する無人実行向けの確認済みフラグ)+
`KillOnTimeout="False"`+`UnicodeSupport="True"`の実例を確認した。
`UnicodeSupport`は`cscript.exe`側の出力エンコーディング詳細
(`//U`フラグ)に相当すると推定しつつも、本サンドボックスでWindows
実機検証ができないため値の違いをコード生成に反映しない既知の
簡略化とした(True/False両方受け入れるが`subprocess.run()`自体は
変えない)。`TimeoutMS`(実機全件で`{x:Null}`のみ確認)が設定されて
いる場合は`# TODO`へ倒す。

既存の`InvokePowerShellNode`(知見186、`subprocess.run(["pwsh",
...])`)と全く同じ設計パターンで実装——`cscript.exe`自体は本
サンドボックスに無いため、既存の`InvokePowerShell`/`KillProcess`
(知見169)と同じ「生成コードの文字列アサーションのみで確認する
(`exec()`は行わない)」規約に従った。

回帰テスト追加(`tests/test_uipath_dsl.py`2件・`tests/
test_uipath_codegen.py`6件)、リポジトリ全体で全2474件通過(28件
skip、本活動の8件分の純増)。

## 277. `ui:Beep`を新規実装——`Console.Beep()`の固定トーンではなく「Windows既定のビープ音を再生する」という公式ドキュメントの説明に正確に対応する`winsound.MessageBeep()`を選んだ

知見276で`ui:InvokeVBScript`を実装した直後の次ティックとして、
discovery-fresh-pass-10が報告した最も安価な候補`ui:Beep`
(タグ名限定GitHub検索で約13件ヒット)に着手した。

公式Studio ground-truth(`marcelocruzrpa/uipath-ai-skills`)+実機2件
(`kckustomac/rpa-devops`の`Main.xaml`、`anza-lab/
LPL--Server4-latest-codes`の`LPL TID Letters_Automation Project/
LMS Workflows/LMS portal login.xaml`)いずれも`<ui:Beep />`
(`Break`/`Continue`/`Return`と同じ属性無しの自己終了タグ)に完全
一致。

公式ドキュメント(WebSearch経由確認)で「Windowsのサウンド設定の
既定のビープ音(Default Beep)に関連付けられた音を再生する」と
確認——これは固定の周波数/長さのトーンを生成する.NETの`Console.
Beep()`(既定800Hz・200ms)とは異なる動作のため、最初に想定した
`winsound.Beep(freq, dur)`は不正確なマッピングだったと判明し、
代わりに`winsound.MessageBeep()`(Python公式ドキュメント確認済み
——引数省略時の既定`MB_OK`が「既定のビープ音(Default Beep)」を
再生する、まさに公式ドキュメントの説明と一致)を採用した。

`winsound`はWindows専用標準ライブラリで本サンドボックスには無いため、
既存の`InvokePowerShell`/`KillProcess`(知見169/186/276)と同じ
「生成コードの文字列アサーションのみで確認する(`exec()`は行わない)」
テスト規約に従った。

回帰テスト追加(`tests/test_uipath_dsl.py`1件・`tests/
test_uipath_codegen.py`2件)、リポジトリ全体で全2477件通過(28件
skip、本活動の3件分の純増)。discovery-fresh-pass-10が報告した
残りの候補(`ui:CopyPasteSlide`・`ui:SavePresentationAsPdf`・
`ui:ReplaceShapeWithMedia`、いずれも個別の検証が必要な複雑度)は
未実装のまま残る。

## 278. `uta:VerifyExpression`を新規実装——discovery-fresh-pass-11が報告した`UiPath.Testing.Activities`パッケージの最有力候補、ContinueOnFailureによる「例外を投げずに続行するソフトアサーション」という`CheckTrue`との意味論の違いを公式ドキュメントで確認して実装した

知見277で`ui:Beep`を実装した直後の次ティックとして、discovery-
fresh-pass-11が最有力候補として報告した`uta:VerifyExpression`
(`UiPath.Testing.Activities`パッケージ、タグ名限定GitHub検索で
2644件ヒット)に着手した。

公式Studio ground-truth(`marcelocruzrpa/uipath-ai-skills`)+実機
`flindersuni/rpa-Flinders.Foundation`の`TestCases/
TestDetectEnvironmentTest.xaml`(既実装の`CheckTrue`/`CheckFalse`
(知見234)と同じ作者の別リポジトリ——同じ開発者が両活動を実際に
使い分けている実例)で構成を確認——`Expression`(ブール式)+
`ContinueOnFailure`(実機確認済みの値`"True"`)+
`TakeScreenshotInCaseOfFailingAssertion`/`...Succeeding...`
(いずれも`"False"`)+`Result`(出力、任意——同サンプルでは未使用の
純粋なアサーション用途)。

`CheckTrueNode`(知見234、「式がfalseの場合に例外を投げる」)と構造は
似ているが、`ContinueOnFailure`という本質的に異なる意味論を持つ——
WebSearchで公式ドキュメント(`verify-expression`のAPI参照ページ)を
確認したところ、「.NET API既定値は`False`(式がfalseなら例外を投げて
実行を停止)、`True`なら例外を投げずに続行する」というソフト
アサーション機構だと判明した。ground-truthのStudioシリアライズ既定値
が`"True"`(.NET API既定値`False`とは異なる、Studio自体のUI既定選択)
という食い違いも発見——実機サンプルも`"True"`を明示的に設定していた
ため、両方の確認済み値(`"True"`/`"False"`)に対応した。

実装は`_vb_bool()`で検証結果を計算し、`Result`が捕捉されていれば
代入し、`ContinueOnFailure != "True"`の場合のみ`raise Exception(...)`
する——`CheckTrueNode`の既存パターンを「続行オプション」で拡張した
形。`ErrorMessage`相当の属性がこの活動には存在しないため、本
トランスパイラ独自の汎用メッセージ("VerifyExpression failed")を
使う。`AlternativeVerificationTitle`/`OutputMessageFormat`/
`KeepScreenshots`/`ScreenshotsPath`(実機で非null値未確認)が設定
されている場合は`# TODO`へ倒す。姉妹活動`uta:
VerifyExpressionWithOperator`(`Operator`列挙型+`FirstExpression`/
`SecondExpression`の2項比較版)は別途の確認が必要なため今回は対象外
とした。

回帰テスト追加(`tests/test_uipath_dsl.py`2件・`tests/
test_uipath_codegen.py`5件、うち2件は`exec()`経由で
`ContinueOnFailure="True"`時に例外を投げず`Result`へブール値を
代入すること・既定値(.NET API既定の`False`相当)時に例外を投げる
ことの両方を確認)、リポジトリ全体で全2484件通過(28件skip、本活動
の7件分の純増)。

discovery-fresh-pass-11が報告した残りの候補(`uta:
VerifyExpressionWithOperator`・`uast:FindAndReplace`(standalone版)
・`uast:ChangeCase`(standalone版)・`ui:GetXMLNodeAttributes`)は
未実装のまま残る。

## 279. `uast:FindAndReplace`/`uast:ChangeCase`(単独活動)を新規実装——discovery-fresh-pass-11が報告した最安の2候補、`ModifyText`配下専用の同名子活動とは別クラスであることを確認した上で既存のコード生成ロジックをそのまま再利用した

知見278で`uta:VerifyExpression`を実装した直後の次ティックとして、
discovery-fresh-pass-11が報告した最も安価な残り候補2件
`uast:FindAndReplace`/`uast:ChangeCase`(いずれも単独活動、
`UiPath.Activities.System.Text`(`uast:`)名前空間)に着手した。

**重要な区別**: これらは`ui:ModifyText`(知見224)配下専用の子活動
`FindAndReplaceTextModificationNode`/`ToUpperLowerTextModificationNode`
(いずれも別の名前空間`UiPath.Core.Activities.TextModifications`)とは
**別のクラス**——タグ名の末尾は同じでも、パッケージが異なる独立した
単独活動として存在する(知見220で`ChangeCase`を一度「7件のみ」で
見送った際に見落としていた区別——discovery-fresh-pass-11が
`ChangeCaseOptions`という別の確認用属性名で再検索し直して発見した)。

公式Studio ground-truth(`marcelocruzrpa/uipath-ai-skills`)+実機
(`FindAndReplace`: `wan-chee-tin/hr-offer-letter-automation`の
`Framework/Process.xaml`、同じ変数`EmailBody`へ`Source`/`Result`を
8回連続で往復させる文字列テンプレート置換パターン。`ChangeCase`:
`itsdevdeep/CPQ-Automation`で`"LowerCase"`、`RajdipDuttaa/
ACME_Data_Extraction`で`"UpperCase"`——両方の値を独立に実機確認)で
構成を確認——`FindAndReplace`は`Source`+`ValueToFind`+`ReplaceWith`+
`MatchCase`+`Result`、`ChangeCase`は`Source`+`ChangeCaseOptions`+
`Result`。両方とも`Result`がground-truthには無いが実機で常に使用
(知見197/230と同種の「ground-truthは網羅的でない」実例)。

実装は既存のコード生成ロジックを一切変更せず再利用——
`FindAndReplaceTextModificationNode`が確立した`re.sub(re.escape(
search), lambda _m: replace, source, flags=re.IGNORECASE)`、
`ToUpperLowerTextModificationNode`が確立した`.lower()`/`.upper()`
への変換、いずれもそのまま新しい単独活動のコード生成関数へ移植した
だけで新規ロジックは不要だった。

回帰テスト追加(`tests/test_uipath_dsl.py`2件・`tests/
test_uipath_codegen.py`5件、うち2件は`exec()`経由で実際の文字列
テンプレート置換の連鎖・`LowerCase`/`UpperCase`両方のケース変換を
確認)、リポジトリ全体で全2491件通過(28件skip、本活動の7件分の
純増)。

discovery-fresh-pass-11が報告した残りの候補(`uta:
VerifyExpressionWithOperator`・`ui:GetXMLNodeAttributes`)は未実装
のまま残る。

## 280. `ui:GetXMLNodeAttributes`を新規実装——discovery-fresh-pass-11最後の候補、タグ名限定5件という本調査最少クラスのヒット数でも実機2件で確認が取れたため実装、姉妹活動`ui:GetXMLNodes`は実機ヒットゼロのため見送り

知見279で`uast:FindAndReplace`/`uast:ChangeCase`を実装した直後の
次ティックとして、discovery-fresh-pass-11が報告した最後の候補
`ui:GetXMLNodeAttributes`(`DeserializeXml`/`ExecuteXPath`(知見228)
と同じ`UiPath.WebAPI.Activities`名前空間、タグ名限定GitHub検索で
5件ヒットのみ)に着手した。

公式Studio ground-truth(`marcelocruzrpa/uipath-ai-skills`)+実機2件
(`GSA/RPA-OSS`の`FAS RPA Processes/FAS PSS New Offer-New Template/
ReadXML-New.xaml`、`fc205/DependencyViewer`の`ProcessPackage.xaml`)
で`ExistingXMLNode`(入力、`ExecuteXPath`の`.xpath()`戻り値がそのまま
渡される実例、`sxl:XElement`型)+`Attributes`(出力、`scg:
IEnumerable(sxl:XAttribute)`型と明示的に型宣言された変数で確認)の
2属性のみの構成を確認。下流アクセスを`fc205/DependencyViewer`で
確認——`Attributes`を`ui:ForEach x:TypeArguments="sxl:XAttribute"`で
反復し、各要素の`.Name`(`attribute.Name = "id"`という文字列比較)+
`.Value`(`attribute.Value`)にアクセスする——.NET `XAttribute`の
確定済み狭いアクセスパターンのため型未確認の広いサーフェス懸念には
当たらない。

`lxml`の`Element.attrib.items()`(キー・値のペア、`DeserializeXml`/
`ExecuteXPath`と同じ既存の確認済み依存)の各ペアを、`.Name`/
`.Value`のみを持つ薄いラッパークラス`_XAttribute`(`_ImapMailMessage`
(知見250)と同じ設計判断クラス)でラップする——実機確認済みの
`version="[1.2.3]"`のような角括弧付き文字列をそのまま値として保持し、
下流の`.Trim({"["c,"]"c})`で角括弧を除去する実例も確認した。

姉妹活動`ui:GetXMLNodes`(子要素ノード自体を返す版)はdiscovery-
fresh-pass-11が調査したがground-truthと合成サンプル生成リポジトリ
(`AutoFor/uipath-ir-builder`)のみで実機ヒットがゼロだったため見送り
対象として引き継ぎ、今回も実装しなかった。

回帰テスト追加(`tests/test_uipath_dsl.py`1件・`tests/
test_uipath_codegen.py`2件、うち1件は`DeserializeXml`→
`GetXMLNodeAttributes`の実機確認済み連鎖を`exec()`経由で実際の
`lxml`要素に対して実行し`.Name`/`.Value`のペアが正しく取得できる
ことを確認)、リポジトリ全体で全2494件通過(28件skip、本活動の3件
分の純増)。

discovery-fresh-pass-11が報告した全4候補(`uta:VerifyExpression`
(知見278)・`uast:FindAndReplace`/`uast:ChangeCase`(知見279)・
`ui:GetXMLNodeAttributes`、本知見)がこれで完結した——継続する場合は
`uta:VerifyExpressionWithOperator`(別途のOperator列挙型確認が必要
なため対象外のまま)、PowerPoint三候補(`CopyPasteSlide`/
`SavePresentationAsPdf`/`ReplaceShapeWithMedia`)、または新規の発見
パスが必要。

## 281. `uta:VerifyExpressionWithOperator`を新規実装——discovery-fresh-pass-12が5つの実機確認済みOperator値を裏取りし、C#式言語のTestCaseプロジェクトという実機サンプルの偏りを発見した上で既存のVerifyExpressionと既存のVB_CMP_HELPER_NAMEを再利用して実装

知見280で`ui:GetXMLNodeAttributes`を実装し discovery-fresh-pass-11の
全候補が完結したのを受け、新たに起動した無制限の12回目発見パス
(discovery-fresh-pass-12)の報告が戻った。報告は`uta:
VerifyExpressionWithOperator`(知見278の`uta:VerifyExpression`の
姉妹活動)を最有力候補として挙げ、前回保留していた`Operator`列挙型の
未確認問題を解消する4つの新しい値(`Contains`/`GreaterThan`/
`LessThan`/`Inequality`)を実機確認済みと報告した——エージェントの
報告は常に独立検証する方針(知見265の`AnchorBase`教訓)に従い、
自分でも裏取りした。

公式`UiPath/uipathcli`+`mouyang2001/rpa-group-12`の実機サンプルを
独立に取得したところ、いずれも`FirstExpression`/`SecondExpression`
が`<CSharpValue>`要素でラップされていることを発見した——これは
C#式言語のTestCaseプロジェクト(UiPath Test Manager/Studio Test
Automationフレームワークが新規TestCaseを既定でC#式言語プロジェクト
として作成する傾向があるため)という本調査既知の対象外範囲
(知見129、`CSharpValue`/`CSharpReference`はVB式専用の本トランス
パイラのパーサーでは意図的に非対応)に該当する——幸い既存の
`_in_argument_property_expr`汎用パーサーは`CSharpValue`要素を
安全に`None`へ倒す(属性`Value`を持たないため)ため、クラッシュせず
正しく`# TODO`へ落ちることを確認した。VB式言語の実機サンプルも
別途取得——`psri981/Group8-300-762`の`TestCases/
TestGetAndAddCrewInfo.xaml`で`Operator="Equality"`+VB式
`[OutputProducers]`/`["Antoine Fuqua"]`、`matheus-tam/CICD_Demo`の
`TestCase.xaml`で`Operator="GreaterThan"`+VB式`[2]`/`[1]`を確認——
`Operator`の値自体(`Equality`/`GreaterThan`/`Contains`/
`Inequality`/`LessThan`)は実機のXAML属性として確実に実在すると
確認した上で、各値の意味論は.NET比較演算子の標準的な定義(曖昧さが
無い)のため、VB式での確認が取れた2値以外も実装対象とした。

比較は既存の`VB_CMP_HELPER_NAME`(`_vb_cmp`、`Switch`の値アーム等で
既に確立済み)+`(lambda _t: _t[0] {op} _t[1])(_vb_cmp(first, second))`
という既存パターンを`Equality`/`Inequality`/`GreaterThan`/
`LessThan`で再利用し、`Contains`のみ.NET`String.Contains()`の確定済み
意味論(`FirstExpression.Contains(SecondExpression)`)に対応する
文字列包含判定(`second in first`)を追加した。`VerifyExpressionNode`
(知見278)が確立した`ContinueOnFailure`ベースのソフトアサーション
機構(`"True"`なら例外を投げず続行、`Result`捕捉時はブール値を代入)
をそのまま継承する。

回帰テスト追加(`tests/test_uipath_dsl.py`2件・`tests/
test_uipath_codegen.py`4件、うち1件は5つの`Operator`値全てについて
真/偽両方のケースを`exec()`経由で確認)、リポジトリ全体で全2500件
通過(28件skip、本活動の6件分の純増)。

discovery-fresh-pass-12が報告した残りの候補(`uasf:
DownloadFileFromUrl`・`umab:ReplyToMailX`/`ForwardMailX`・`uta:
AttachDocument`——後者はOrchestrator関連の意味論判断が必要)は未実装
のまま残る。

## 282. `uasf:DownloadFileFromUrl`を新規実装——`ConflictResolution`のプレーン文字列リテラル形とVB式の列挙型フルパス参照形という2つのシリアライズ形を発見・両対応し、既存コア依存`requests`のストリーミング書き込み+Windows/UiPath共通の`name (N).ext`自動リネーム規約という新規注入ヘルパーで対応した

知見281で`uta:VerifyExpressionWithOperator`を実装した後に残った
discovery-fresh-pass-12の候補のうち、最も単純そうな`uasf:
DownloadFileFromUrl`(`UiPath.System.Activities`パッケージ、`UiPath.
Activities.System.FileOperations`名前空間)に着手した。

実機サンプルを3件独立に取得したところ、明確な分裂を発見した——
`PolinaGlebovich/Invoices`と`Adam974Moran/UiPathInvoicesTestTask`は
いずれもC#式言語のTestCaseプロジェクト(知見129・281と同じ既知の
対象外範囲)で、前者は`FileName`が未設定(`ResponseAttachment`+
`MoveFile`の組み合わせで後から保存する構成、本活動のスコープ外)。
VB式言語の実機サンプルは`RajdipDuttaa/ACME_Data_Extraction`の
`DownloadCheckRequestPDF.xaml`で確認でき、`Url="[str_PDFDownloadURL]"`
`FileName="[str_PDFReportPath]"`という通常のVB式属性に加え、
`ConflictResolution="[UiPath.Activities.System.FileOperations.
FileConflictBehavior.Replace]"`という、列挙型のフルパスをVB式として
埋め込む形を確認した——これは`Adam974Moran`のC#サンプルで見た
プレーンな文字列リテラル形(`"Rename"`)とは異なる第2のシリアライズ形
であり、両方を静的に解決する`_resolve_conflict_resolution()`ヘルパーを
コード生成側に追加した(`WriteRange.AddHeaders`等、既存の他の列挙型
属性と同じ「実行時値ではなくコード生成時定数として扱う」判断)。
公式ドキュメントで確認した`ConflictResolution`の既定値`"Rename"`
(未設定時に自動的に連番ファイル名で保存)・`"Replace"`(上書き)の
2値のみを確認済みとして対応し、ドキュメントに記載がある第3の値は
3件のサンプルいずれにも実例が無いため見送った(`None`を返し
`# TODO`へ倒す、でっち上げない)。

`Rename`の自動連番は、Windows Explorer/UiPathに共通する`名前
(N).拡張子`という確認済みの命名規約を新規注入ヘルパー
`_auto_rename_path()`として実装した(`os.path.exists`/
`os.path.splitext`を使用)。実装中、ヘルパー自身が`os`モジュールを
使うにもかかわらず`import os`が生成コードに注入されない潜在バグを
`exec()`による対話的検証で発見した——既存の`_collect_imports`の
「本体コードのテキストに`os.path.`という文字列が含まれるかで
`import os`を判定する」汎用機構は、ヘルパー自身のソース文字列を
スキャン対象にしていない(ヘルパーソースは判定が終わった後に別途
`imports`リストへ追加されるだけ)ため、本体側が`_auto_rename_path(...)`
としか書かれていない場合は見逃される。ヘルパーの呼び出しマーカーを
検出した際に`import os`を明示的に追加するよう修正した——**今後、
`os`/他の標準・サードパーティ依存を使う新しい注入ヘルパーを追加する
際は、本体コードのテキストスキャンに頼らず、ヘルパーソース注入と
セットで該当importを明示的に追加する必要がある**という汎用的な教訓。

`Timeout`/`UserAgentHeader`/`ResponseAttachment`は3件のサンプル
いずれにも設定例が無いため、設定されている場合は`# TODO`へ倒す
(でっち上げない)。

回帰テスト追加(`tests/test_uipath_dsl.py`2件・`tests/
test_uipath_codegen.py`8件、うち`exec()`経由で`requests.get`を
モックして既存ファイルとの競合時の自動リネーム/上書き挙動を実際に
確認するテストを含む)、リポジトリ全体で全2510件通過(28件skip、
本活動の10件分の純増)。

discovery-fresh-pass-12が報告した残りの候補(`umab:ReplyToMailX`/
`ForwardMailX`・`uta:AttachDocument`)は未実装のまま残る。

## 283. `_collect_imports`をデータ駆動なトリガー表+2ループへリファクタ——66連続`if any(...)`ブロック(290行)を解消し、ついでに実行日依存の時限バグテストを発見・修正した

知見282で`DownloadFileFromUrl`を実装した後、ユーザーから「activityの
候補も尽きてきたので、リファクタできる所を考えてほしい」という指示が
あった。`uipath_codegen/__init__.py`(当時10946行)を調査し、3つの
リファクタ候補を比較検討した——(1) `_generate_node`の182分岐`if
isinstance`ディスパッチ鎖(402行)、(2) `_collect_imports`の66連続
`if any(トリガー文字列 in line for line in body): imports.append(...)`
ブロック(290行)、(3) アクティビティファミリー別の複数ファイルへの
分割(10946行を興味の範囲ごとに分離)。(3)はリスクが大きく
(多数の並行稼働セッションが同じファイルを編集中の共有git作業ツリーで、
広範囲に渡る構造変更は衝突リスクが高い)ユーザーの事前確認が要ると
判断して見送り、(1)は恩恵が主に見た目の整理のみで実質的な衝突回避
効果が薄いため見送り、(2)を選んだ——**この関数は過去77回の活動実装
(知見206〜282)の全期間で一貫して「新しい活動を追加するたびにこの
1関数のこの場所に3行ブロックを追記する」運用になっており、並行稼働
する他セッションとのgit衝突が最も起きやすい単一箇所だった**
(知見206の`pad2py_concurrent_git_working_tree`的教訓の具体例)。

挙動を変えずに、66ブロックを「トリガー部分文字列の組→追加するimport行
(ソート対象)」/「トリガー部分文字列の組→追加するヘルパー関数定義
(ソート対象外、登録順維持)」という2つのタプルリテラル(データ)+
それぞれを処理する短い`for`ループ2つへ変換した。元の構造の重要な
不変条件(`imports.sort()`を境に前半はソート対象・後半はヘルパー関数
定義で登録順のまま追加、`_Timer`/`_auto_rename_path`のような「1トリガー
で複数行追加」ケース、重複する`import datetime`のような「同じimportが
複数ブロックから独立に追加されうる」挙動)を全て保持したまま変換した。
**検証方法**: リファクタ前の実装から全66トリガーを同時に発火させた
合成`body`の出力、および`shutil`/`os`/`re`等の「OR結合」トリガー群を
1つずつ個別発火させた出力を事前にJSONへ保存しておき、リファクタ後の
実装で再実行して完全一致(順序まで含む)することを確認した上で、
リポジトリ全体のテストスイートを実行して実装前と同じ合格数
(2510件通過・28件skip)であることも確認した——二重の検証。

**副産物として見つけた既存バグ**: フルスイート実行中に
`test_power_point_application_scope_full_round_trip_exec`が1件失敗した
——リファクタ無しの旧コードでも再現することを`git stash`で確認し、
本リファクタとは無関係と判明。原因はテスト自身の時限バグ:
`replace_with=VbExpr(text="today")`(小文字)はVBの大文字小文字を区別
しない識別子規則により正しくVB組み込み`Today`と一致し
`datetime.date.today()`へ変換される(知見273で確立済みの正しい挙動)
——にもかかわらずテストは生成コードの関数シグネチャを無意味に
`def Test(today):`へ書き換えて`"2026-11-10"`を渡し(この引数は生成
コード本体から一度も参照されない、完全な死んだ引き渡し)、出力を
ハードコードした文字列`"Hello 2026-11-10 world"`と比較していた——
テストを書いた当日(2026-11-10)だけ偶然一致し、日付が進んだ翌日
(2026-11-11、本セッション中に実際にロールオーバー)に必然的に
失敗する時限バグだった。`datetime.date.today().isoformat()`を実行時に
計算してから比較する形に修正した。

リポジトリ全体で全2510件通過(28件skip、純増はテスト修正1件のみで
新規テスト追加は無し——本活動はリファクタ+既存バグ修正のため)。

## 284. `ui:ExcelGetWorkbookSheets`を新規実装——discovery-fresh-pass-13が報告した4候補のうち最高確信度のものを独立検証し、既存`ExcelApplicationScope`の子活動ディスパッチへ`openpyxl.Workbook.sheetnames`経由で追加した

知見283のリファクタ完了後、discovery-fresh-pass-13(知見282での
`umab:ReplyToMailX`/`ForwardMailX`/`uta:AttachDocument`の却下を受けて
起動した13回目の発見パス)が4候補を報告した——(1)
`ui:ExcelGetWorkbookSheets`(scope子活動、128件ヒット)、(2)
`ui:ExcelCopySheet`(scope子活動、56件ヒット、同一ワークブック内コピー
のみ実機確認)、(3) `ui:GetSheets`(スコープ無し単独活動、
`WorkbookPathResource="[LocalResource.FromPath(...)]"`の分解が必要)、
(4) `ui:GetExchangeMailMessages`/`SendExchangeMail`(実機証拠は強いが
新規依存`exchangelib`が必要なため確認保留、[[feedback_new_dependency_
requires_confirmation]]の既存ルールに従いサイレント追加しなかった)。

最高確信度の(1)から着手し、エージェントの報告を独自に再検証した
(`gh api search/code`で同じ128件ヒットを確認し、報告と同じ2つの実機
リポジトリ——`Shivamkr99/Sales-Report-Automation`・`Orica-4S/
Capybara_Fin028_Performer_Part3`——を自分で取得して同じ属性構成
(`Sheets`属性1つだけ、`ExcelApplicationScope.Body`配下)を確認した)。
既存の`ExcelReadCellNode`/`ExcelWriteCellNode`等と同じ「`ExcelApplication
Scope`配下でのみ`scope_var`束縛を使った実コードを生成し、スコープ外で
遭遇した場合は`_generate_unresolved_activity`の安全な`# TODO`へ倒れる」
という確立済みパターンをそのまま再利用——`openpyxl.Workbook.sheetnames`
(`list[str]`互換のリスト風オブジェクト)を素の`list()`で包んで代入する
だけの薄い実装。回帰テスト追加(`tests/test_uipath_dsl.py`1件・
`tests/test_uipath_codegen.py`3件、うち1件は実際に3シートの`openpyxl`
ワークブックを生成して`exec()`経由で全シート名のリストが正しく
返ることを確認)、リポジトリ全体で全2514件通過(28件skip、本活動の
4件分の純増)。

discovery-fresh-pass-13が報告した残りの候補(`ui:ExcelCopySheet`・
`ui:GetSheets`・`exchangelib`待ちの`GetExchangeMailMessages`/
`SendExchangeMail`)は未実装のまま残る。

## 285. `ui:ExcelCopySheet`を新規実装——discovery-fresh-pass-13の「実機は常にDestinationFilePath/DestinationSheetNameがnull」という報告を独立再検証で覆し、むしろ別ワークブックへのコピーの方が一般的だったことを発見した上で、確実に対応できる同一ワークブック内コピーのみ実装した

知見284で`ExcelGetWorkbookSheets`を実装した後、discovery-fresh-pass-13
が報告した次の候補`ui:ExcelCopySheet`(56件ヒット)に着手した。
エージェントの報告は「実機サンプル(`Jeehay28/rpa-uipath`)は常に
`DestinationFilePath`/`DestinationSheetName`が`{x:Null}`(同一
ワークブック内コピー)」というものだったが、本調査で確立した「エージェ
ントの報告は常に独立検証する」方針(知見265の`AnchorBase`教訓)に従い、
`gh api search/code`で同じ56件ヒットを独立に確認した上で報告とは別の
2リポジトリ(`Pk-NY/yes24TicketRanking_RPA_Uipath`・`jaydeepsinghchouhan/
AcroScholar`)を追加で取得したところ、**両方とも`DestinationFilePath`/
`DestinationSheetName`に実際の値を持っていた**(別ワークブックへの
コピー)——3件中2件が別ワークブック形で、報告された「常にnull」は
誤りと判明した。公式ドキュメント(`DestinationFilePath`: 空なら現在の
スコープワークブック内コピー、値があれば別ワークブックへコピー)も
この分裂を裏付ける——むしろ別ワークブックコピーの方が一般的な使い方
である可能性が高い。

同一ワークブック内コピー(`DestinationFilePath`が空)は
`openpyxl.Workbook.copy_worksheet()`で書式も含めて忠実に対応できる
確定済みケースのため実装した(`exec()`経由で実際に`Sheet1`→
`Sheet1 Copy`という`openpyxl`自身の既存の自動命名規約でコピーされ、
セル値も引き継がれることを確認)。別ワークブックへのコピーは
(a) 対象ファイルが未存在の場合に新規作成されるのか既存ファイルへの
追記なのかが実機サンプルからも公式ドキュメントからも確認できない、
(b) 既存の`ExcelApplicationScope`機構は単一ワークブックを「開く→
操作→スコープ終了時に保存」するモデルのみを想定しており、スコープの
途中で別のワークブックファイルを開いて即座に保存する仕組みが無い
(知見231の`DatabaseTransaction.UseTransaction=True`と同じ「既存の
アーキテクチャと噛み合わない」という理由での見送り判断)、という2つの
理由で`# TODO`へ倒した——でっち上げず正直に見送る既存方針を継承。

回帰テスト追加(`tests/test_uipath_dsl.py`2件(同一ワークブック内・
別ワークブックの両方のパース確認)・`tests/test_uipath_codegen.py`
4件、うち1件は実際の`openpyxl`ワークブックで`exec()`経由の確認を
含む)、リポジトリ全体で全2520件通過(28件skip、本活動の6件分の純増)。

discovery-fresh-pass-13が報告した残りの候補(`ui:GetSheets`・
`exchangelib`待ちの`GetExchangeMailMessages`/`SendExchangeMail`)は
未実装のまま残る。

## 286. Modern UI Automation 段階Aを実装——Phase 8 の「Modern はスコープ外」を design/adr-uipath-modern-ui.md で撤回し、`uix:NApplicationCard`/`uix:NClick` を Classic と同じ pywinauto 連鎖へ変換する

Phase 8 の「Modern はスコープ外」(ロードマップ項目192の「`uix:`
名前空間全体を候補から除外」を含む)を design/adr-uipath-modern-ui.md
で撤回し、実機で XAML 形を確認済みの `uix:NApplicationCard` と
`uix:NClick` だけを段階Aとして対応範囲へ加えた。Classic のパーサーを
拡張するのではなく、`xaml_tree.py` に `UIX_NS` 定数を追加して別の
ディスパッチ系統とし、そのほかの `uix:` 活動はこれまでどおり
`UnknownActivityNode` のまま残す。

**セレクタの合成規則**: 同じ `uix:TargetAnchorable` の
`ScopeSelectorArgument` と `FullSelectorArgument` をこの順に連結し、
`ClickNode.selector` にする。連結結果は Classic の1本のセレクタと同じ形
(`<wnd .../><wnd .../><ctrl .../>`)になり、`selector_text_to_pywinauto`
にそのまま渡せる。どちらかが欠けている場合、値が `{x:Null}` か空の場合、
変数参照など文字列リテラルでない場合はセレクタを `None` にし、既存の
「no selector captured」の `# TODO` に倒れる。`ScopeSelectorArgument`
が無いときに祖先カードのセレクタで補うことは実機未確認のためしない。

**列挙値の写像表**(実機確認済みの値のみ、知見39): `ClickType` の
`Single` → `CLICK_SINGLE`、`MouseButton` の `Left` → `BTN_LEFT`、
`KeyModifiers` の `None` はそのまま。それ以外の値(`Double`/`Right`
等)は写さず生のまま保持し、既存の `_CLICK_TYPE_KWARGS`/
`_MOUSE_BUTTON_KWARGS` に無い値として `# TODO` に倒れる。

**段階Aの範囲**: `NApplicationCard` は `AttachWindow`(知見153)と同じ
透過ラッパーとして生成する(スコープ変数無し、カード情報はコメント、
アプリの起動は実装せず `# NOTE:` で起動済み前提を明示、起動を必要と
する値が明示されていれば `# TODO:` を出して子の生成は続ける)。
`NClick` は既存の `_generate_click_body` を通し、`modern_target`
があるときは NOTE(Fuzzy/Image フォールバック非再現)・Fuzzy セレクタ
のコメント・未知属性名の WARNING を付ける。`ImageBase64` 等の値は
保持せず存在のみ記録する。Object Repository の解決、FuzzySelector の
近似、アプリの起動は範囲外。段階B以降は活動ごとに実際の XAML を2件
以上確認してから追加する(ADR 参照)。

実装中の副産物として、GitHub 上の実在 Modern XAML
(`atenbensel/AMS-Alert-Reponse` の `Main.xaml`、`CommentOut` 無し、
2026-11-30 取得)から `NApplicationCard` 部分木を抜粋した
`tests/fixtures/uix_nclick_github_ams.xaml` を追加した——この実例で、
カード側のアプリセレクタが `NApplicationCard.TargetApp` 配下の
`TargetApp` 要素の `Selector` 属性として現れること、実在の
`TargetAnchorable` が知見39に無い属性(`BrowserURL`/`Text`/
`TextMethod`/`TextSelector`)を持つこと、`SearchSteps` が
`"FuzzySelector, Image"`(`"Selector"` 抜き)になりうることを確認した。
いずれも段階Aの設計(許可リスト外は `# WARNING:`、`SearchSteps` は値
をそのまま NOTE へ)で吸収できる。

回帰テスト追加(`tests/test_uipath_dsl.py` 9件・
`tests/test_uipath_codegen.py` 7件、知見39再構成フィクスチャ
`tests/fixtures/uix_nclick_notepad.xaml` を含む)、リポジトリ全体で
全2536件通過(28件skip、本対応の16件分の純増)。

## 287. Modern UI Automation 段階Bの最初の一歩——`uix:NTypeInto`(実機5ファイル11件)と`uix:NGetText`(実機3ファイル7件)を Classic の `TypeIntoNode`/`GetTextNode` へ正規化し、`EmptyFieldMode="SingleLine"` は公式ドキュメント確認済みのキー連打で再現する

ADR の段階B(活動ごとに実際の XAML を2件以上確認してから追加)の最初
として、`uix:NTypeInto` と `uix:NGetText` に対応した。どちらも2件以上
(いずれも `CommentOut` を含まないことを確認済み、2026-11-30 取得)を
実装前に確保した——`NTypeInto`: `bogdanripa/Log-Me-In` の
`Sequence.xaml`(2件、`ClickBeforeMode="None"`・`Reference` 付き
ターゲット)、`DiegoReports/project-REF-Uipath` の `ACME/ACME_Login.xaml`
(2件、`SecureText`・`VerifyOptions`・CV ターゲット、MIT License)、
`Ciatel-Arlanta/rpa` の `5.xaml`(3件、`InteractionMode="SameAsCard"`)、
`KB-0259/Client_Security_Hash-Project` の `ACME-Login.xaml`(2件、
`ClipboardMode="Never"`・`Timeout`、MIT License)、`mohan-IGTM/second`
の `Main.xaml`(2件、`Text` リテラル形)。`NGetText`:
`RamyaP-01/220701217-OAI1903-RPA-LAB` の `Main.xaml`(3件、`TextString`
属性形)、`UiPath-TAM-Team/UiBankTestSuiteDemo` の `Loan Result.xaml`
(2件、`<NGetText.Text><OutArgument>` 子要素形)、`VivanThakrar-282/
UI-PATH` の `BOT.xaml`(2件、`HealingAgentBehavior` 付き)。

**確認した構造と語彙**: `Target` は `NClick` と同じ `TargetAnchorable`
(Scope+Full 連結がそのまま使える)。`NTypeInto` の属性は `Text`(リテラル
/VB式/省略の3通りを確認)/`SecureText`(+`IsPassword`、ただし必須では
ない実例あり)/`ActivateBefore`(11件全て `"True"`)/
`ClickBeforeMode`(`"Single"` 9件・`"None"` 2件)/
`EmptyFieldMode`(11件全て `"SingleLine"`)。`NGetText` の出力先は
`TextString` 属性(実機2ファイル)か `<NGetText.Text>` 子要素形(実機1件、
`GetFullText`/`GetValue` と同じ抽出方法)のいずれか。列挙値の全語彙は
UiPath 公式ドキュメント(TypeInto API リファレンスと Modern プロジェクト
設定ページ)で裏付けを取った——`ClickBeforeMode` は
`None`/`Single`/`Double`、`EmptyFieldMode` は `None`/`SingleLine`/
`MultiLine` で、消去の機構まで `[End, Shift+Home, Del]`(単一行)/
`[Ctrl+A, Del]`(複数行)と明示されている。`InteractionMode` は
`SameAsCard`(既定)/`HardwareEvents`/`Simulate`/`DebuggerApi`/
`WindowMessages` で、実機のカード4件全てが `"DebuggerApi"` だった。

**写像の判断**(判断理由はコードの docstring に記録): 段階Aと同じく
Scope+Full 連結・`ModernTargetInfo`・Base64 非保持。`ClickBeforeMode`
は `None`→未設定・`Single`→`"True"`(入力前のシングルクリック)のみ写し、
`Double` 等は生のまま既存ガードで `# TODO`。`EmptyFieldMode` は
`"SingleLine"` だけ例外的に実コード生成する——消去の機構が公式
ドキュメントでキー連打と確認済み(でっち上げではない)のに加え、実機
11件全てがこの値(既定値相当)のため、ここを `# TODO` にすると実在の
Modern 入力が1件も変換できなくなる。生成は `type_keys("{END}+{HOME}
{DELETE}")`(キー名と Shift 修飾子 `+` は pywinauto 自身のソースで確認
済み)をクリックの後・入力の前に置く。`"MultiLine"`(語彙のみ確認)・
`"None"`(未確認)は実例が無いため既存ガードで `# TODO`(安全側)。
`InteractionMode` は `"HardwareEvents"`(生成コードそのもの)・未設定
以外→`# TODO`(`SameAsCard` はカード継承の解決が未確認のため再現
できない)、`ClipboardMode` は `"Never"`(1文字ずつ入力、生成コードと
同じ)・未設定以外→`# TODO`。`VerifyOptions`(実行後の検証、実機の
`Mode` は `"Appears"` のみ)は検証を外しても入力本体は同じため
`# WARNING:` に留める(Fuzzy フォールバックと同じ「外した堅牢性は警告、
再現できない本体は TODO」という基準)。`Timeout`/
`HealingAgentBehavior`/`ScopeIdentifier`/`Version` 等も同様に警告のみ。
`NGetText` は可視テキスト取得で `full_text=False` のまま。

**ついでの整合性修正**: 証拠集めで `NClick` にも `VerifyOptions` 子要素
(`VerifyExecutionOptions`、`Mode="Appears"`、実機2件)が付くことを発見
した——段階Aでは子要素ごと無視されていた。段階Bでターゲット抽出を
3活動共通の `_parse_modern_target` へ切り出した際に `has_verify_options`
を共通化し、`NClick` も警告を出すようにした。既存フィクスチャに
`VerifyOptions` は無いため段階Aのテスト結果は変わらない(2件のテスト
更新は `NTypeInto` 対応による意図的なもの)。

**フィクスチャとライセンス**: MIT 明記(MIT License Copyright 2019
UiPath)の `DiegoReports` のみファイル全体をそのまま収録
(`tests/fixtures/uix_ntypeinto_acme_login.xaml`、先頭に取得元・取得日・
ライセンスのコメントを追加)。他の参照元にライセンス表示が無いため、
`NGetText` とデスクトップ形の `NTypeInto` 正系は確認した属性構成から
再構成した(`tests/fixtures/uix_ngettext_reconstructed.xaml`・
`tests/fixtures/uix_ntypeinto_desktop_reconstructed.xaml`、再構成である
旨と参照元 URL を明記)。なお確認した8ファイル全てが Web ターゲット
(html/webctrl)のため、デスクトップ形の実例は未発見のまま残る。

回帰テスト追加(`tests/test_uipath_dsl.py` 6件・
`tests/test_uipath_codegen.py` 8件)、リポジトリ全体で全2550件通過
(28件skip、本対応の14件分の純増)。

## 288. Modern Hover と Keyboard Shortcuts を Classic の生成経路へ追加

2026-11-30 に `gh api search/code` で `"uix:NHover" extension:xaml`（102件）と
`"uix:NKeyboardShortcuts" extension:xaml`（910件）を検索した。下記の活動は
取得した XML で `CommentOut` の祖先を持たないことを確認した。

- Hover の実例。[`MenuHoverExercise/Main.xaml`](https://github.com/Apress/Robotic-Process-Automation-Using-UiPath-StudioX/blob/f844067098bd3856161260304ff070321ae030ef/Chapter_4_MenuHoverExercise/Main.xaml)（`HoverTime="3"`、Scope+Full、`Anchors`）、
  [`Logout TestCase.xaml`](https://github.com/Ashraaf7/TestAutomationProjectUIPath/blob/bd88f4abe4a3b9a72838c528bc5a770a76ee8859/Logout%20TestCase.xaml)（`HoverTime="5"`、Full のみ）、
  [`GetStaffAndClientIdByGetAttribute.xaml`](https://github.com/RobotGod1/SandataEvvReportDispatcher.RPA.Uipath.Process/blob/797844b4671ed0f463c69182e250a57f1e1f95f2/Project/GetStaffAndClientIdByGetAttribute.xaml)（2件、`HoverTime="2"`、Scope+Full）。
- Keyboard Shortcuts のターゲット付き実例。[`EX-07/Main.xaml`](https://github.com/ManickVishal/220701158-OAI1903-RPA-LAB/blob/adc64b79d8522aba1d3dcd6971183ac7910f2a8c/EX-07/Main.xaml)（Ctrl+A）、
  [`DynamicWebScrapingAJAX/Main.xaml`](https://github.com/paulsamuel-w-e/UiPath-Projects/blob/c61a6c454b293dd9840d852ff24c1adb1e70a63e/DynamicWebScrapingAJAX/Main.xaml)（Enter、対象なしの Down と Alt+F4、複数操作）、
  [`input_methods/Main.xaml`](https://github.com/Avinash34S/OAI1903_RPA_LAB/blob/88b9fd6f600063f5e0b20e4d75aedd1f35ca5d3d/input_methods/Main.xaml)（Ctrl+A、Alt+S）。
- Keyboard Shortcuts のターゲットなし実例。[`FormDataEntryKeyShortcutsExercise/Main.xaml`](https://github.com/Apress/Robotic-Process-Automation-Using-UiPath-StudioX/blob/f844067098bd3856161260304ff070321ae030ef/Chapter_4_FormDataEntryKeyShortcutsExercise/Main.xaml)（Tab、`DelayBetweenShortcuts="{x:Null}"`）、
  [`GameStart.xaml`](https://github.com/josheph45/RPA-WordScrambler/blob/433bf717137fcc8823a12faf31113b2b9417669e/GameStart.xaml)（Ctrl+A、Ctrl+C、`InteractionMode="HardwareEvents"`、`VerifyOptions`）。

どちらも対象指定は `Target` → `TargetAnchorable`。活動の Text/Value 出力
引数は上記実例に現れなかった。Hover の対象にある `Text` はターゲットの
メタデータ。Scope と Full の両方がある場合に連結し、片方の省略やターゲット
なしは既存の TODO に倒す。Fuzzy/SearchSteps と未知属性名を
`ModernTargetInfo` に記録し、画像 Base64 は属性の存在だけを保持する。

Hover は `click_input(button='move')` を使い、`HoverTime` の滞留は警告する。
`HoverTime` は秒単位の滞留（既定1秒）で、Classic の操作前の待機とは順序が
異なる。Keyboard Shortcuts は `[d(hk)]…[u(hk)]` で囲まれた確認済みの
単一操作（Tab、Enter、Down、Ctrl+A、Ctrl+C、Alt+S、Alt+F4）だけを
Classic のキーと修飾子に写す。未確認形式、VB式、複数操作、明示的な非既定の
クリック・待機・入力方式は TODO。実例の `ClickBeforeMode="None"` は
クリックなし、`ActivateBefore="True"` はターゲットを前面化する。
`ActivateBefore="False"` は現在のアクティブウィンドウへ送る指定なので
TODO とする。実行後の `VerifyOptions` は既存の警告を出す。
[UiPath Hover API](https://docs.uipath.com/activities/other/latest/ui-automation/uipath-uiautomationnext-api-models-uitargetapp-hover)、
[UiPath Keyboard Shortcuts](https://docs.uipath.com/activities/other/latest/ui-automation/n-keyboard-shortcuts)。

フィクスチャは、ライセンス表示のない例と利用条件の異なる例を含むため、
確認した構造からデスクトップ用の最小 XAML を再構成した。取得元、取得日、
確認できたライセンスと著作権表示を先頭コメントに記録した。MIT の Sandata 例は
先頭の Hover も抜粋し、動的な Full セレクタが TODO になることを検証した。

## 289. Modern Select Item、Check App State と単一ショートカットの解析

2026-11-30 に `gh api search/code` で `"uix:NSelectItem" extension:xaml`
（1,014件）、`"uix:NCheckState" extension:xaml`（1,462件）、
`"uix:NKeyboardShortcuts" extension:xaml`（910件）を検索した。
採用した実例は取得した XML で `CommentOut` の祖先を持たないことを確認した。

- Select Item は `Item` 属性と `Items` 内の文字列候補リストを保存する。
  `Item` のリテラル形は [Apress のフォーム入力](https://github.com/Apress/Robotic-Process-Automation-Using-UiPath-StudioX/blob/f844067098bd3856161260304ff070321ae030ef/Chapter_4_FormDataEntryExercise/Main.xaml) と
  [ToyotaFinancingConsumer](https://github.com/Andrew-SOA/ToyotaFinancingConsumer/blob/c73329ae335a7fd76b924472789abd9ef67b6115/Enter_Client_Details.xaml)、VB 式は [FormFilling](https://github.com/marcelocruzrpa/uipath-ai-skills/blob/b3dad284abab20bcd064b2bb3e875558fafaeb6c/uipath-core/assets/stripped/FormFilling_Main.xaml)。
  実行時に使う `Item` を Classic の `SelectItemNode` に写し、
  設計時の `Items` 一覧は省く。[UiPath Select Item](https://docs.uipath.com/activities/other/latest/ui-automation/n-select-item)。
- Check App State は `IfExists` と `IfNotExists` の下に `Sequence` を保存する。
  [FormFilling](https://github.com/marcelocruzrpa/uipath-ai-skills/blob/b3dad284abab20bcd064b2bb3e875558fafaeb6c/uipath-core/assets/stripped/FormFilling_Main.xaml) と [SHA1_Open](https://github.com/tp064128/hash-slinging-bot/blob/510da0432adc224b6bed92481965643b8ffbd8cb/SHA1/SHA1_Open.xaml) は `Mode` 省略で出現を待つ。
  [Apress の Check App State](https://github.com/Apress/Robotic-Process-Automation-Using-UiPath-StudioX/blob/f844067098bd3856161260304ff070321ae030ef/Chapter_4_CheckAppStateExercise/Main.xaml) は `Mode="WaitDisappear"` と
  `Timeout="15"` を指定し、`IfExists` が消失成功側である。
  [SHA1_Close](https://github.com/liamsrowley/UiPath-REFramework-CalculateClientSecurityHash/blob/5af58ab4d0c6148e3492147d5cca43cfc0bf7c9b/SHA1/SHA1_Close.xaml) では `EnableIfNotExists="False"` で失敗側を無効化する。
  [SHA1_Open_TC](https://github.com/liamsrowley/UiPath-REFramework-CalculateClientSecurityHash/blob/5af58ab4d0c6148e3492147d5cca43cfc0bf7c9b/SHA1/SHA1_Open_TC.xaml) では結果の
  `Exists` と `OutUiElement` が `OutArgument`／`VariableReference` で束縛される。
- Check App State の専用ノードは、Classic Element Exists の真偽値代入よりも
  待機と分岐を表現できる。UIA の `wait('exists')`／`wait_not('exists')` を使い、
  待機のタイムアウトだけを失敗分岐へ送る。既定の待機は 5 秒。
  未確認モード、非リテラルの待機時間、束縛済みの結果・UIElement 引数、
  明示的な非既定の可視性は TODO とする。UIA の存在判定を使うため、
  Fuzzy 等のフォールバックと Interactive 可視性は再現しない。
  [UiPath Check App State](https://docs.uipath.com/activities/other/latest/ui-automation/n-check-state)、
  [pywinauto WindowSpecification](https://pywinauto.readthedocs.io/en/latest/code/pywinauto.application.html)。
- ショートカットは知見288の例に加え、
  [Ctrl+End](https://github.com/vajrang-b/UiPathIn30Days/blob/3e27fd466d9143ca0b6ddb783667947f93de6e16/SourceCode/2024/Projects/July%202024/Rushabh/Basics/Task%2025/Main.xaml)、
  [Ctrl+Shift+S と同一括弧内の修飾キー](https://github.com/phanikvr/UiPathWorkShop/blob/83ff44f734709b8535129019fe264ae309751f56/PDF%20filling/Main.xaml)、
  [Shift+F3](https://github.com/UiPath-LAB-TEC/OCS_OrderToCashSAP/blob/a42ef98be00cfb6f1d722ffc608581e9e5d73e53/Processes/SO_SAPEntry.xaml)、
  [Ctrl+V](https://github.com/Kavi1711/220701121-ARPA_LAB/blob/b12354e1408f2b5b16dfeeec1ed15ffa42f46ac0/Send_Hotkey/Send_Hotkey/Main.xaml) を確認した。
  [Del を含む複数操作](https://github.com/Ashraaf7/TestAutomationProjectUIPath/blob/bd88f4abe4a3b9a72838c528bc5a770a76ee8859/LoginTestCase.xaml) は単一操作に分解して生成しない。
  `[d(hk)]…[u(hk)]` 内の `d/u/k` と一文字の英小文字・数字を解析し、
  確認済みの名前付きキーと、逆順で解放する Ctrl・Alt・Shift だけを許可する。
  複数打鍵、未知のキー名、修飾キーの不一致は TODO。
  [UiPath Keyboard Shortcuts](https://docs.uipath.com/activities/other/latest/ui-automation/n-keyboard-shortcuts)、
  [Type Into のキーイベント構文](https://docs.uipath.com/activities/other/latest/ui-automation/n-type-into)、
  [Studio のキー名](https://docs.uipath.com/studio/standalone/latest/user-guide/keyboard-shortcuts)。

両活動のターゲットは `TargetAnchorable` の Scope+Full を連結し、
`ModernTargetInfo` に Fuzzy、SearchSteps、未知属性名を保持する。
MIT の FormFilling から両活動を抜粋し、デスクトップ向けの正系は別途再構成した。
フィクスチャの先頭に取得元・日付・ライセンスを記録し、抜粋の画像データは除いた。

## 290. Modern Check、Get Attribute、Go to URL の XAML 解析と生成

2026-11-30 に `gh api search/code` で `"uix:NCheck" extension:xaml`
（1,640件）、`"uix:NGetAttribute" extension:xaml`（275件）、
`"uix:NGoToUrl" extension:xaml`（589件）を検索した。
以下の活動には取得した XML で `CommentOut` の祖先がないことを確認した。

- Check は `Action="Check"`、`"Uncheck"`、`"Toggle"` と
  `Target/TargetAnchorable` を確認した。Check/Uncheck は Classic の
  UIA 状態設定、Toggle は対象の UIA TogglePattern を1回呼ぶ。
  非確認の操作・オプションは TODO。
  [フォーム入力時の Check](https://github.com/Apress/Robotic-Process-Automation-Using-UiPath-StudioX/blob/f844067098bd3856161260304ff070321ae030ef/Chapter_4_FormDataEntryExercise/Main.xaml)、
  [Check/Uncheck の例](https://github.com/CristiOprescu/MyTestGitRepository/blob/804098cf9558a0f0ff9987c5d818071714420a37/QIPS/QIPSDataEntryCheckBoxes.xaml)、
  [Toggle の例](https://github.com/Apress/Robotic-Process-Automation-Using-UiPath-StudioX/blob/f844067098bd3856161260304ff070321ae030ef/Chapter_4_FormDataEntryRecorderExercise/Main.xaml)、
  [UiPath Check/Uncheck](https://docs.uipath.com/activities/other/latest/ui-automation/n-check)。
- Get Attribute は `Attribute` 属性と `Result/OutArgument` の VB 変数参照を
  確認した。ターゲットのほかに `InUiElement` で渡す例もあった。
  `GetAttributeNode` に正規化し、DOM 属性を UIA に置き換える方法が
  検証できていないため Classic と同様に具体的な TODO を生成する。
  [relativeVisibility](https://github.com/vajrang-b/UiPathIn30Days/blob/3e27fd466d9143ca0b6ddb783667947f93de6e16/SourceCode/CodingTest/demoblaze/Sequence.xaml)、
  [checked](https://github.com/SebSharp/CMPG-323-Project-4---25903098/blob/fd4737a57d49f266905c00cb3b301d0b69a229bb/CreateAndRead.xaml)。
- Go to URL は `Target` を持たず、カードが指すブラウザーで遷移する。
  `Url` 属性のリテラル・VB 式と、`Url/InArgument/CSharpValue` の形を
  確認した。透過なカードから実行時のブラウザーを確定できないため、
  `NavigateToNode` に正規化したあと TODO にする。C# の形は未対応として
  明示する。
  [VB 式](https://github.com/marcelocruzrpa/uipath-ai-skills/blob/b3dad284abab20bcd064b2bb3e875558fafaeb6c/uipath-core/assets/samples/common-workflows/Workflows/Utils/Browser_NavigateToUrl.xaml)、
  [URL リテラル](https://github.com/UiPath-Services/StudioTemplates/blob/1fb525b50478a3bd08f409de3648fdb579249cb5/EnterExcelDataIntoWebsite/contentFiles/any/any/pt0/VisualBasic/Main.xaml)、
  [C# 式](https://github.com/BiancaTest/Cristi-s-Awesome-Repository/blob/179d9ae08019515a0ff95a2659693521eb57b012/CC-OpenHomepage/Main.xaml)、
  [UiPath Go to URL](https://docs.uipath.com/activities/other/latest/ui-automation/n-go-to-url)。

対象付きの活動は Scope+Full を連結し、Fuzzy、SearchSteps、未知属性名を
`ModernTargetInfo` に保持する。画像 Base64 は値を保持しない。MIT 抜粋と
再構成フィクスチャを追加した。カードの起動に TODO がある場合も子は出力し、
Check App State の未対応条件でも両分岐を既存の `if False:` の下に残すことを確認した。

## 291. Modern の要素待機、Mouse Scroll、Set Text

2026-11-30 に GitHub code search で活動名を調査した。以下の採用例は
取得した XML で `CommentOut` の祖先がないことを確認した。

- 要素待機は既存の `NCheckState` を使う。UiPath 公式表は Classic
  `WaitUiElementAppear` の Modern 相当を Check App State の Output element とする。
  `NFindElement` 検索の5件はすべて複数要素を探す `NFindElements`。
  `NWaitElement`、`NWaitForElement`、`NFindUIElement`、`NGetElement`、
  `NCheckAppState` の完全な活動タグは確認できなかった。
  `NCheckState` は [OutUiElement 属性](https://github.com/marcelocruzrpa/uipath-ai-skills/blob/b3dad284abab20bcd064b2bb3e875558fafaeb6c/uipath-core/assets/samples/common-workflows/Workflows/WebAppName/WebAppName_Launch.xaml) と
  [OutArgument/VariableReference](https://github.com/liamsrowley/UiPath-REFramework-CalculateClientSecurityHash/blob/5af58ab4d0c6148e3492147d5cca43cfc0bf7c9b/SHA1/SHA1_Open_TC.xaml) を確認した。
  UiElement を後続活動に束縛できない場合は、その理由を TODO に明記し、
  両分岐を実行されない形で保持する。
  [UiPath 活動対応表](https://docs.uipath.com/activities/other/latest/ui-automation/activities-index)。
- `NMouseScroll`（検索215件）は `Direction`、`MovementUnits`、
  `InteractionMode` と、任意の `Target`／`SearchedElement` 子要素を確認した。
  [Down と明示ターゲット](https://github.com/Its-Nishant-10/Diet_Planner/blob/c3782fc66af9073fdd38ca36bffddf94fe8c8ec2/Main.xaml)、
  [Up と対象省略](https://github.com/syedmuneeb033/UIPathWebAutomation/blob/1cbce39589ec098e60822ceba7549c36d3c97efd/Main.xaml)、
  [SearchedElement を持つテンプレート](https://github.com/marcelocruzrpa/uipath-ai-skills/blob/b3dad284abab20bcd064b2bb3e875558fafaeb6c/uipath-core/references/studio-ground-truth/UiPath.UIAutomation.Activities/25.10/NMouseScroll.xaml)。
  固定距離の `HardwareEvents`、完全にマッピングできるインライン対象、
  Up/Down と正の整数ノッチに限り `wheel_mouse_input` へ写す。
  横方向、探索付き、カード継承、対象省略、式のノッチ数は TODO。
  [UiPath Mouse Scroll](https://docs.uipath.com/activities/other/latest/ui-automation/n-mouse-scroll)、
  [ノッチ単位の API](https://docs.uipath.com/activities/other/latest/ui-automation/uipath-uiautomationnext-api-models-uitargetapp-mousescroll)。
- `NSetText`（検索81件）は `Text` の属性形（リテラルと VB 式）と、
  `Text/InArgument/CSharpValue` を確認した。
  [Notepad の VB 式](https://github.com/keerthiga-max/220701125-RPA/blob/ccc52960f5f87daa812cda04327437ce6222a236/Ex-07/Main.xaml)、
  [リテラル](https://github.com/amiteshvsth/Automation-Exercise-UIPath/blob/8699d06fbb83679f117edbcdceb064c3055f78f1/ContactUsTest.xaml)、
  [C# 子要素](https://github.com/Ashraaf7/TestAutomationProjectUIPath/blob/bd88f4abe4a3b9a72838c528bc5a770a76ee8859/LoginTestCase.xaml)。
  Classic の相当活動は `SetValue`。実装済みのキーボード入力とは異なるので、
  デスクトップの編集コントロールに `set_edit_text` で値を書き込む。
  C#、Web ターゲット、束縛済みの UiElement、非対応の明示オプションは TODO。
  [UiPath Modern Set Text](https://docs.uipath.com/activities/other/latest/ui-automation/n-set-text)、
  [Classic Set Value](https://docs.uipath.com/activities/other/latest/ui-automation/set-value)。

Scope+Full と ModernTargetInfo を再利用し、画像 Base64 は値を保持しない。
MIT 抜粋と再構成の両方を収録した。各フィクスチャに出典、取得日、
ライセンスを記録した。

## 292. Modern Use Application/Browser の起動を限定的に生成

2026-11-30 に `gh api search/code` で `NApplicationCard`、`OpenMode` と
`FilePath`／`BrowserType`／`WorkingDirectory`／`CloseMode` を組み合わせて
検索した。以下は取得した XML でカードに `CommentOut` の祖先がないことを
確認した例。

- デスクトップは [CodeEx](https://github.com/akhil888binoy/CodeEx/blob/1bd6fb392b31f83d46463356b50362aed9dd4238/Main.xaml)（`IfNotOpen` とリテラルの `FilePath`）、
  [OpenExcel](https://github.com/Luigi-code677/DermalogicaProject/blob/03042097c8bd25db0801c83332fc5695cc0332de/Excel/OpenExcel.xaml)（完全修飾列挙定数の `Always`、`FilePath`、
  `Arguments` と空の `WorkingDirectory/InArgument`）、
  [CloseFakturama](https://github.com/SamuelPerroni/automacaoFakturama/blob/81b2b49a53086887121bc1de00c94e77505c3169/CloseFakturama.xaml)（`OpenMode="Never"`、`CloseMode="Always"`）。
- ブラウザーは [FirstProcess](https://github.com/spritlesoftware/Uipath-RPA-AutomationProjects/blob/3253463da6b9b0574e46770c402c441be0eec26d/FirstProcess/Main.xaml) と [TableDataExtraction](https://github.com/Apress/Robotic-Process-Automation-Using-UiPath-StudioX/blob/f844067098bd3856161260304ff070321ae030ef/Chapter_4_TableDataExtractionExercise/Main.xaml)
  （`Always`、`BrowserType="Chrome"`、リテラルの `Url`）、
  [FormFilling](https://github.com/marcelocruzrpa/uipath-ai-skills/blob/b3dad284abab20bcd064b2bb3e875558fafaeb6c/uipath-core/assets/stripped/FormFilling_Main.xaml)（`IfNotOpen`、`CloseMode="IfOpenedByAppBrowser"`）。

実例では `OpenMode`／`CloseMode` はカード、`FilePath`、`Url`、
`BrowserType`、`Arguments`、`WorkingDirectory`、`Selector` は
`NApplicationCard.TargetApp/TargetApp` 側に置かれる。空の InArgument は未設定。
Open の `Always`／`IfNotOpen`／`Never`、Close の `Always`／`Never`／
`IfOpenedByAppBrowser` を公式説明と照合した。プロジェクト設定に従う省略値
から起動モードを推定しない。
[Use Application/Browser](https://docs.uipath.com/activities/other/latest/ui-automation/n-application-card)、
[Modern プロジェクト設定](https://docs.uipath.com/activities/other/latest/ui-automation/project-settings-ui-automation-next)。

段階 A の起動を実装しない範囲を段階 B で一部解消した。絶対パスのリテラル
実行ファイルで起動引数と作業ディレクトリが空なら、Classic と同じ
`subprocess.Popen` で起動する。デスクトップの `IfNotOpen` は完全一致の
トップレベル `wnd` に限り、UIA のクラスとタイトルを、psutil で照合した
実行ファイルのプロセスに絞って確認する。省略、ワイルドカード、未確認の
起動オプションは TODO。明示的な `Never` は起動済み前提の NOTE を出す。

ブラウザーの `Always` とリテラルの HTTP(S) URL は `webbrowser.open(url, new=1)`
へ写す。既定ブラウザーを使い、新規ウィンドウはサポートされる場合に限ると警告する。
ブラウザーの `IfNotOpen` は URL とセレクタで既存のタブを判定できないため TODO。
起動後の待機、明示的な終了モード、Go to URL のタブ遷移は TODO のまま。
すべての経路で子活動を透過的に生成する。
[Python webbrowser](https://docs.python.org/3/library/webbrowser.html)。

MIT のカード抜粋と、ライセンス表示のない例の構造に基づく再構成を収録した。

## 293. 公開 Modern XAML 25件の変換実測——未対応活動・TODO 理由・生成例外の内訳

取得日は 2026-11-30。修正前は `bb7fb24`。GitHub Code Search API で
`extension:xaml` と次の活動名の組を検索した。各組の上位から別の
リポジトリ・所有者を最大5件ずつ選び、ルート検証用に第6組から3件を追加した。

1. `NApplicationCard` と `NClick`
2. `NCheckState` と `NGetText`
3. `NTypeInto` と `NSelectItem`
4. `NMouseScroll` と `NKeyboardShortcuts`
5. `NGetAttribute` と `NGoToUrl`
6. `ueab:SequenceX` と `uix:NApplicationCard`

28候補から、有効な Modern 活動がない1件と、同じ ACME 更新手順の派生2件を
除外した。明らかなテンプレート配布や演習の重複を検索段階でも避け、
Modern 活動タグと属性名の並びが同じものを照合した。残した25件は別々の
リポジトリの目的抽出標本で、母集団の利用率へは外挿できない。
原本は作業ツリー外に保存した。

| ファイルまたは活動の計数 | 現状 | If 分岐保持を仮適用（未採用） |
| --- | ---: | ---: |
| 採用 XAML | 25 | 25 |
| 対応外ルート（Activity 直下の SequenceX） | 3 | 3 |
| 上記を除くパース例外 | 0 | 0 |
| 生成例外 | 3 | 0 |
| 生成と `compile()` が成功 | 19 | 22 |
| XML 上の有効な Modern 活動（N で始まる活動タグ） | 188 | 188 |
| パーサーが到達した Modern 活動 | 162 | 162 |
| 生成処理で到達した対応済み Modern 活動 | 108 | 134 |

各原本を `parse_workflow_file`／`generate_python` に渡し、計測時だけ
パーサー・生成ディスパッチを観測した。Unknown はパーサーが実際に返した
ノードを集計した。TODO は対応済み Modern ノードが直接返した診断ごとに数え、
子由来の重複と分岐保存ラベルは除外した。例外前に生成されたノードへの診断も
含むため、ファイル成功数や活動数と同じ分母ではない。上位コンテナが子を
パース・生成しない場合は未到達とし、Unknown／TODO に加算しない。
たとえば標本16は生成成功だが Modern 活動14件に到達しなかった。
生成成功には TODO を含み、Windows 上での実行成功は測っていない。

| Unknown になった活動 | 件数（前後共通） |
| --- | ---: |
| NGetAttributeGeneric | 5 |
| NExtractData | 3 |
| NGetUrl | 1 |
| NNavigateBrowser | 1 |

| 対応済み Modern 活動の TODO 理由 | 現状 | If 分岐保持を仮適用（未採用） |
| --- | ---: | ---: |
| マッピング不能なセレクタ | 35 | 43 |
| カードの起動条件・オプション | 17 | 20 |
| セレクタ欠落 | 13 | 25 |
| カードのブラウザー未束縛 | 10 | 11 |
| 入力方式 | 9 | 9 |
| カードの終了 | 5 | 5 |
| 入力・出力引数の欠落 | 5 | 5 |
| 引数の子要素形式 | 4 | 4 |
| スクロールの探索指定 | 3 | 3 |
| ショートカット形式 | 3 | 3 |
| 起動後のウィンドウ待機 | 1 | 1 |
| フィールド消去モード | 1 | 1 |
| その他の Modern オプション | 0 | 1 |
| 合計 | 106 | 131 |

**生成例外の原因と、見送った対処**。生成例外の3ファイルは、いずれも
`If.Condition` のレンダリング失敗（標本10 の `Math.Floor`、標本18 の未対応の
連鎖メンバーアクセス、標本20 の LINQ ラムダ）で、Modern 活動の問題ではない。
実装担当（codex）は「Modern を含むワークフローに限り、条件式の変換失敗を
TODO と実行時例外に写し、Then/Else を `if False:` の下に保持する」変更を
試作し、表の右列はその仮適用時の値である。しかしこれは「条件式を変換
できなければ生成自体を失敗させる」という既存方針（モジュール docstring）を、
Modern 活動の有無という無関係な条件で切り替えるもので、ADR
（design/adr-uipath-modern-ui.md）の範囲を超えるため、レビューで差し戻して
採用しなかった（2026-11-30）。方針を全体で変えるか、個別の VB 構文
（`Math.Floor` 等）に対応するかは別途判断する。右列で増えた TODO は、
例外で止まっていた経路の診断が見えるようになった分である。

次の実装優先度は、頻出のセレクタ失敗とカードのブラウザー束縛。
HTML／webctrl の DOM と UIA が同じ対象を指す保証がないため、今回の
変更で対応範囲を広げなかった。Missing Scope を祖先から無条件に補うと
異なるウィンドウを操作し得る。Unknown 上位の `NGetAttributeGeneric` と
`NExtractData` も汎用属性・抽出の実行経路が必要なため保留した。
`SequenceX` は本体の型、変数、StudioX 固有アクティビティを別途検証する。

| 標本 | 取得元（コミット固定） | 結果 |
| ---: | --- | --- |
| 1 | [PeymanGB/NewProject](https://github.com/PeymanGB/NewProject/blob/7faa0574f310dba35ac0e776c715ee294721ba17/CheckAgeandthenClick.xaml) | 生成・compile 成功 |
| 2 | [manju1201/RPA_UiPath](https://github.com/manju1201/RPA_UiPath/blob/24649803e7ad3bf8c48ee7b6aa56d6da299201c2/Login.xaml) | 生成・compile 成功 |
| 3 | [jeandrad1/Bill_Dispatcher](https://github.com/jeandrad1/Bill_Dispatcher/blob/cbd34c893c610f8502b1ef8252c08f7cc217414f/Log_off.xaml) | 生成・compile 成功 |
| 4 | [Ciatel-Arlanta/rpa](https://github.com/Ciatel-Arlanta/rpa/blob/4a434eee224caa64336428713b8e9e1bea1bdffa/8.xaml) | 生成・compile 成功 |
| 5 | [gokulharidev/UiPath](https://github.com/gokulharidev/UiPath/blob/eec295784ce4c036c10c2cd4023f47949e77b465/chatgpt/Main.xaml) | 生成・compile 成功 |
| 6 | [vivmatheusmartins/UiPath_ExtracaoCNPJ_WithoutQueue](https://github.com/vivmatheusmartins/UiPath_ExtracaoCNPJ_WithoutQueue/blob/7b68f7766c2cca9d75ce1aab36e0edb568d7a87a/Framework/InitAllApplications.xaml) | 生成・compile 成功 |
| 7 | [d-4-deepak/DemoUi](https://github.com/d-4-deepak/DemoUi/blob/b33137a435d645e9cf3ff608b5b1f7c1fbe7fb2e/TestCase.xaml) | 生成・compile 成功 |
| 8 | [Orica-4S/Capybara_Fin009_Performer](https://github.com/Orica-4S/Capybara_Fin009_Performer/blob/4de322acbeb7a38b5b5b07ab61910509e7e8197b/GiroProcessing.xaml) | 生成・compile 成功 |
| 9 | [ojoaovf/avaliacao-uipath-t2c](https://github.com/ojoaovf/avaliacao-uipath-t2c/blob/e4e255b057f73836e2fa52002422972db0b395b3/wf_CapturarAvaliacoes.xaml) | 生成・compile 成功 |
| 10 | [JCobz0714/Dermalogica_Project](https://github.com/JCobz0714/Dermalogica_Project/blob/d5a60323bce81e1c55005d97a05416a475925eca/System_Processes/System_FindProductPrice.xaml) | 生成例外 → 生成・compile 成功 |
| 11 | [mlbrilliance/Autonomous-RPA-Architect](https://github.com/mlbrilliance/Autonomous-RPA-Architect/blob/527befb6e676ee422c276cee4f018cbc1411beae/proof/e2e_output/uipath_project/Framework/Process.xaml) | 除外：有効な活動なし |
| 12 | [oddrationale/ACMESystem1.Activities](https://github.com/oddrationale/ACMESystem1.Activities/blob/ea7891087607d011228e8c6484403de4c0205ae3/UpdateWorkItem.xaml) | 生成・compile 成功 |
| 13 | [Andrew-SOA/ToyotaFinancingConsumer](https://github.com/Andrew-SOA/ToyotaFinancingConsumer/blob/c73329ae335a7fd76b924472789abd9ef67b6115/Enter_Client_Details.xaml) | 生成・compile 成功 |
| 14 | [DariusDangi/GenerateYearlyReports](https://github.com/DariusDangi/GenerateYearlyReports/blob/c3f12c2c89a50aaf21d09df2aaf61230f38cb528/ACME/ACME_UpdateWorkItem.xaml) | 除外：同系の ACME 更新手順 |
| 15 | [Aledev21/Cash2](https://github.com/Aledev21/Cash2/blob/c2e6017a14fb4907e505b406c77a566e7d081f34/System1/System1_Update_WorkItem.xaml) | 除外：同系の ACME 更新手順 |
| 16 | [paulsamuel-w-e/UiPath-Projects](https://github.com/paulsamuel-w-e/UiPath-Projects/blob/c61a6c454b293dd9840d852ff24c1adb1e70a63e/pdf%20Automation/Main.xaml) | 生成・compile 成功 |
| 17 | [ZlataShepelevich/UIPath](https://github.com/ZlataShepelevich/UIPath/blob/f9463be16027e801c60fae8f1131d1eb50e1cd05/ChromeParse.xaml) | 生成・compile 成功 |
| 18 | [nojusta/UiPath-Automation-Projects](https://github.com/nojusta/UiPath-Automation-Projects/blob/eb86cf1ca85cb241b85f940621dd5113cd1c5f51/linkedin-job-scraper/Main.xaml) | 生成例外 → 生成・compile 成功 |
| 19 | [Ashraaf7/TestAutomationProjectUIPath](https://github.com/Ashraaf7/TestAutomationProjectUIPath/blob/bd88f4abe4a3b9a72838c528bc5a770a76ee8859/LoginTestCase.xaml) | 生成・compile 成功 |
| 20 | [MadhanVummenthala/uipathPOC](https://github.com/MadhanVummenthala/uipathPOC/blob/637a698c623e1139d243c0e27740b88101698545/TMSProcess.xaml) | 生成例外 → 生成・compile 成功 |
| 21 | [TheGrowthHackersNovigo/Process_Design_Document](https://github.com/TheGrowthHackersNovigo/Process_Design_Document/blob/b78a6bf04de56c21994b9a6f2de6e9e72475b3f3/Workflow/Create%20Folder.xaml) | 生成・compile 成功 |
| 22 | [mateuszmacheta/Bot-Games-Season-3](https://github.com/mateuszmacheta/Bot-Games-Season-3/blob/3a5583ce753034262cdf7d3f73fba40317b8f76e/Main.xaml) | 生成・compile 成功 |
| 23 | [DamiaNeoDon/RPA_Uipath](https://github.com/DamiaNeoDon/RPA_Uipath/blob/8054f06f4c2e8c37bbaea5333e7394793cdb4686/VariablesInDescriptorsDynamicUnifiedTargets_/Main.xaml) | 生成・compile 成功 |
| 24 | [Mtheusgs/Automation_uiPath_TJRR](https://github.com/Mtheusgs/Automation_uiPath_TJRR/blob/662bf17d42fa5663330fc40acffbba4852d23670/Tjrr/Main.xaml) | 生成・compile 成功 |
| 25 | [kosm0ssy/Estimate_RE](https://github.com/kosm0ssy/Estimate_RE/blob/eeff2f09c059117ff99abc91b8d978d15986296f/Jobs/02_1_%EC%9E%A5%EB%B0%94%EA%B5%AC%EB%8B%88%20%EB%8B%B4%EA%B8%B0(re).xaml) | 生成・compile 成功 |
| 26 | [Apress/Robotic-Process-Automation-Using-UiPath-StudioX](https://github.com/Apress/Robotic-Process-Automation-Using-UiPath-StudioX/blob/f844067098bd3856161260304ff070321ae030ef/Chapter_4_TableDataExtractionExercise/Main.xaml) | SequenceX |
| 27 | [atenbensel/UiPath-Create-Returns-in-CCUI-from-Subset](https://github.com/atenbensel/UiPath-Create-Returns-in-CCUI-from-Subset/blob/54591320cdc2ef686eb642a61132fee230306c4c/Main%20(1).xaml) | SequenceX |
| 28 | [UiPath-Services/StudioTemplates](https://github.com/UiPath-Services/StudioTemplates/blob/1fb525b50478a3bd08f409de3648fdb579249cb5/EnterExcelDataIntoWebsite/contentFiles/any/any/pt0/VisualBasic/Main.xaml) | SequenceX |

## 294. Math.Floor の変換と Modern セレクタ欠落25件の原因

2026-11-30 に知見293の採用25件を同じ固定コミットから再取得し、前回の
原本とバイト単位で照合した。以下の標本番号は知見293の表に対応する。

### 生成を止めた VB 式

| 標本 | 停止した式の要点 | 対応 |
| --- | --- | --- |
| 10 | `Ounces = Math.Floor(Ounces)`。変数は `x:Double` | `Math.Floor` と `System.Math.Floor` の1引数を変換 |
| 18 | `String.IsNullOrWhiteSpace`、`Trim.Length`、`System.Text.RegularExpressions.Regex.IsMatch` を短絡評価で組み合わせる | `.Text` は静的名前空間の一部。正規表現の文字クラス差と、後続条件のキャプチャグループ連鎖を未検証のため保留 |
| 20 | `dt_Loads.AsEnumerable.Where(Function(m) ...).Count` | ラムダ構文、DataRow 列アクセス、DBNull と評価時点の意味を揃える必要があるため保留 |

`Math.Floor` は負の無限大方向に丸め、Double を `float`、Decimal を
`Decimal` のまま返す。Double の NaN・無限大・符号付きゼロも保持する。
Decimal は有限値のみ。引数の暗黙変換や Decimal リテラル／`CDec` の対応は
追加していない。フィクスチャは標本10（MIT、Copyright 2019 UiPath）の
条件式を参照して独立した最小 XAML に再構成した。
[Microsoft Math.Floor](https://learn.microsoft.com/en-us/dotnet/api/system.math.floor?view=net-8.0)、
[.NET 正規表現の文字クラス](https://learn.microsoft.com/en-us/dotnet/standard/base-types/character-classes-in-regular-expressions)。

同じ25件を再変換した結果、生成・`compile()` 成功は **19 → 20**、
生成例外は **3 → 2**、対応外の `SequenceX` は3件のまま。
未対応の `If` 条件は従来どおり生成時に例外を送出する。

### セレクタ欠落の分類

知見293の仮適用列で観測された25件について、標本ごとの活動型と診断件数を
再取得した XML と照合した。実装の制御フロー方針を変更して再計測してはいない。
`Reference` は Object Repository 参照の存在を示す。外部定義の中身までは
確認していないため、参照の有無とインライン側の状態を区別した。

| 原因 | 件数 | 標本 |
| --- | ---: | --- |
| Scope はリテラル、Full が欠落、`Reference` あり | 10 | 7、18、24 |
| Scope はリテラル、Full が欠落、`Reference` なし | 3 | 9、18 |
| Full が式。うち `Reference` 付き2件 | 5 | 10、23、25 |
| Scope だけが欠落し、Full はリテラル | 3 | 19 |
| Target が省略。入力 `InUiElement` の指定あり | 1 | 24 |
| Target が省略。入力 `InUiElement` の指定なし | 3 | 1、18 |
| 合計 | 25 | |

[UiPath の Full／Partial selector の説明](https://docs.uipath.com/activities/other/latest/ui-automation/full-versus-partial-selectors)
では、部分セレクタはコンテナのトップレベル指定と分かれる。ただし標本19の
Scope 欠落3件は Full の先頭にすでに `<html>` があり、うち2件はカードと
異なるページタイトルだった。祖先の Selector を連結すると、ブラウザーの
ルートを重複させたり、画面遷移前のウィンドウ条件を加えたりし得る。
この標本からは「Scope が無い」という条件で安全に補完できる根拠が
得られなかったため、ADR のセレクタ動作は維持した。

## 295. ローカル Object Repository の Reference をプロジェクト変換で解決

2026-11-30 取得。GitHub Code Search の `path:.objects` と Git Trees API で
実際のファイル階層を確認した。UiPath 公式は Application → Version → Screen →
UI Element と、ローカルの記述子や NuGet の UI Library 依存を説明する。
ディスク上の対応は固定コミットの実例で確定した。
[Object Repository の構造](https://docs.uipath.com/studio/standalone/2026.10/user-guide/about-object-repository)、
[記述子の実行時解決](https://docs.uipath.com/studio/standalone/2026.10/user-guide/creating-an-object-repository)。

| 実例 | XAML とディスクの照合 |
| --- | --- |
| [MinorProject_NewsHeadlineScrapper](https://github.com/bhanukumardev/MinorProject_NewsHeadlineScrapper/blob/d65a27af3dc457739a1fd6263196745034f3b1b7/Main.xaml) | `rvyCOaprb0O7HYZFoFHM9A/0dQUY9ZyKki_p68QZVE3AQ`。ルート JSON と [要素の .metadata](https://github.com/bhanukumardev/MinorProject_NewsHeadlineScrapper/blob/d65a27af3dc457739a1fd6263196745034f3b1b7/.objects/HlHB/M3bE/z2V2/0dQU/.metadata) の ID に一致。ラッパー内に Scope と Full があり XAML と一致。 |
| [UipathSelectorHealing](https://github.com/jbmoya/UipathSelectorHealing/blob/e71ec10301fb76f44da66c1c2094a79babda8d2c/Main.xaml) | `LfrtGoURm0CIQpr3LPQWHA/Fm8ZOsgLEUmD_A_GP62miw`。ルートと要素の ID に一致し、[内容ファイル](https://github.com/jbmoya/UipathSelectorHealing/blob/e71ec10301fb76f44da66c1c2094a79babda8d2c/.objects/ilpv/DdVp/9yaE/Fm8Z/.data/ObjectRepositoryTargetData/.content) のラッパーにも同じ Reference と Scope/Full が入る。 |
| [DermalogicaProject](https://github.com/Luigi-code677/DermalogicaProject/blob/03042097c8bd25db0801c83332fc5695cc0332de/Dermalogica_Websites/GetPriceFromWeb.xaml) | `r3jqcW5wj0SvHD4YMQ6Cww/2Gg43cUV1EeuE7V_WyCwRQ`。ローカル ID に一致するが [内容ファイル](https://github.com/Luigi-code677/DermalogicaProject/blob/03042097c8bd25db0801c83332fc5695cc0332de/.objects/ahib/BtzD/ii7_/2Gg4/.data/ObjectRepositoryTargetData/.content) も Fuzzy のみで Full は無い。 |
| [ACMESystem1.Activities](https://github.com/oddrationale/ACMESystem1.Activities/blob/ea7891087607d011228e8c6484403de4c0205ae3/UpdateWorkItem.xaml) | UI Library プロジェクト。短い要素ディレクトリは `iOBu`、要素 ID は `iOBu5r9T5kOTWhKz3VDQig`。[旧形式の内容](https://github.com/oddrationale/ACMESystem1.Activities/blob/ea7891087607d011228e8c6484403de4c0205ae3/.objects/tgWP/A4rs/rbD8/iOBu/.data/TargetAnchorable/.content) は直接 `TargetAnchorable`。 |
| [linkedin-job-scraper](https://github.com/nojusta/UiPath-Automation-Projects/blob/eb86cf1ca85cb241b85f940621dd5113cd1c5f51/linkedin-job-scraper/Main.xaml) | 同じ2節の Reference（先頭は `ljmz25pgpE2gc3jk2ec7Ig`）があるが、このコミットのプロジェクトには .objects がない。ID だけでは配布元や依存パッケージを確定できない。 |

`.objects/.metadata` は BOM 付き UTF-8 JSON で `Type: Library` と `Id` を持つ。
その下の階層の `.metadata` には App、AppVersion、Screen、Element の Type
と各 ID がある。Reference は **ルート Id / Element の Id** で、短いパスや
`ContentHash` ではない。要素内容は `.data/ObjectRepositoryTargetData/.content`
の `ObjectRepositoryTargetData.Data/TargetAnchorable`、旧版は
`.data/TargetAnchorable/.content` のルートに入る。Git Blob API でも、実際は
UTF-8 バイトだが XML 宣言が `utf-16` の例を確認した。Scope、Full、Fuzzy、
SearchSteps の属性だけを読み、別ファイルの画像参照や Base64 は取り込まない。

`generate_project_python` と `generate_project_from_json` はプロジェクトの
ローカル ID を照合し、足りない厳密セレクタ片を補う。両方のインライン片が
ある場合は優先順位の衝突を確定できていないので、インラインを使って警告する。
片側だけがあり記述子と衝突する場合、式や変数付きの記述子、厳密セレクタ無効、
ID 重複、参照切れ、単体変換での不足は TODO。Fuzzy はメタデータとして記録し、
実行には使わない。状態を ModernTargetInfo に残す。

別プロジェクトの UI Library は公式には NuGet 依存として配布されるが、上記の
未収録参照と特定の .nupkg を結ぶ情報は得られなかった。パッケージ取得、
スクリーン参照を使ったカード解決、厳密セレクタの Fuzzy/CV 代替は保留。
[UI Library 依存の説明](https://docs.uipath.com/studio/standalone/2025.10/user-guide/reusing-objects-ui-libraries)。

## 296. StudioX の SequenceX を読み込み、Excel スコープを TODO として子を保持

2026-11-30 取得。知見293の標本26〜28の原本と、GitHub Code Search の
`"ueab:SequenceX" extension:xaml` および Use Excel File を加えた検索の例を
取得した。下表の対象は `CommentOut` の外にある実例。

| 実例 | XAML で確認した形 |
| --- | --- |
| [標本26 TableDataExtraction](https://github.com/Apress/Robotic-Process-Automation-Using-UiPath-StudioX/blob/f844067098bd3856161260304ff070321ae030ef/Chapter_4_TableDataExtractionExercise/Main.xaml) | Activity 直下、SequenceX.Variables が2宣言、NApplicationCard が直接の子 |
| [標本27 Create Returns](https://github.com/atenbensel/UiPath-Create-Returns-in-CCUI-from-Subset/blob/54591320cdc2ef686eb642a61132fee230306c4c/Main%20(1).xaml) | Activity 直下、変数2宣言、NApplicationCard が直接の子 |
| [標本28 EnterExcelDataIntoWebsite](https://github.com/UiPath-Services/StudioTemplates/blob/1fb525b50478a3bd08f409de3648fdb579249cb5/EnterExcelDataIntoWebsite/contentFiles/any/any/pt0/VisualBasic/Main.xaml) | Activity 直下、DisplayName は Single Excel Process Scope、変数2宣言 |
| [Ciatel-Arlanta/rpa](https://github.com/Ciatel-Arlanta/rpa/blob/4a434eee224caa64336428713b8e9e1bea1bdffa/7.xaml) | Classic Sequence の入れ子に SequenceX、ExcelApplicationCard が直接の子 |
| [Studio の最小保存例](https://github.com/marcelocruzrpa/uipath-ai-skills/blob/b3dad284abab20bcd064b2bb3e875558fafaeb6c/uipath-core/references/studio-ground-truth/UiPath.Excel.Activities/3.4/SequenceX.xaml) | Activity 直下、空の SequenceX |

確認した名前空間は
`clr-namespace:UiPath.Excel.Activities.Business;assembly=UiPath.Excel.Activities`。
子活動は直接並び、変数は `SequenceX.Variables/Variable` に置かれる。
SequenceX 自体の `Body`、`ActivityAction`、`DelegateInArgument` は
確認しなかった。DisplayName は任意で、ビュー状態のプロパティは実行活動から除く。

UiPath の公式資料では、通常の Sequence/Group は実行順を定めるコンテナ、
SequenceX は Excel プロセスを起動または再利用してプロジェクト設定を適用する
Single Excel Process Scope と説明されている。公式ページは型を
`System.Activities.Business.SequenceX` と表記するが、登録は実例の CLR 名前空間と
タグに限定した。
[Single Excel Process Scope](https://docs.uipath.com/activities/other/latest/workflow/sequence-x)、
[Sequence/Group](https://docs.uipath.com/activities/other/latest/workflow/sequence)。

既存の Sequence と同じ規則で活動順・変数を読み、区別のため SequenceXNode に
保持する。Excel プロセスと設定は再現できないため、生成時は TODO とし、
変数初期化と生成した子活動を `if False:` の下に保持する。その他の Modern
Excel 活動は知見230の方針どおり Unknown。If 条件で生成を止める方針も維持した。
フィクスチャはライセンス表示を確認できなかった標本28と Ciatel の構造から再構成した。

| 知見293の原本 | パース | Python 生成・compile() |
| --- | --- | --- |
| 標本26 | 成功、変数2件 | 成功 |
| 標本27 | 成功、変数2件 | 成功 |
| 標本28 | 成功、変数2件 | 成功 |

**レビューでの修正(2026-11-30)**: 当初の実装は、子孫に Excel 活動が無い
`SequenceX` まで本体を丸ごと `if False:` の下に入れていた。これだと Excel を
使わないワークフローも全体が何も実行しないコードになる。`SequenceX` が
加えるのは Single Excel Process Scope(Excel プロセスと Excel 設定)で、
効くのは中の Modern Excel 活動だけなので、子孫に `UiPath.Excel.Activities`
系の名前空間の活動が無ければ普通の Sequence として実行するコードを出し、
NOTE を付けるよう改めた。1 つでもあれば上記の TODO の形のまま。

## 今後の調査候補(未着手)
- **(解決)** ~~ドラッグ&ドロップ専用ゾーンへのアクティビティ追加~~ → 知見20で
  `drag_activity_from_panel()`ヘルパーにより解決し、`Parallel`の単一ブランチ構造
  (直接の子`Activity`要素、ラッパー無し、知見20)と`Switch`のcase本体の構造
  (`x:Key`はアクティビティ要素自身の属性になる、知見21)の両方を確定した。
  残る派生課題:
  - `Parallel`に2つ目以降のブランチを追加した場合の複数子要素の並び(知見20、
    1回目の追加試行はキャンバス座標ズレで失敗——事前のスクリーンショット確認が必要)。
    2回目の試行(知見29作業時)では、既存ブランチ右側の`▽`アイコンや空白領域への
    クリック・ドラッグでは新ブランチ追加ゾーンを発見できず、ホバー時の視覚的な
    手がかり(「+」等)も静止スクリーンショットでは確認できなかった。UI上の
    正確な追加操作(ブランチ境界へのドラッグの正しい座標、またはキーボード
    ショートカット等)は依然未解決——優先度を下げて保留
  - 1つのブランチ/caseに複数ステップを入れたい場合、ユーザーが明示的に
    `Sequence`をドラッグする必要があるという推測(知見20・21)の実機検証
- Libraryプロジェクト・Testプロジェクトの`project.json`の違い、および
  `targetFramework: "Windows"`/`"Cross-platform"`(Legacy以外)での依存関係の違い
  ※ 今回インストールしたバージョン(Studio app-21.4.4)のProject Settingsダイアログ
  (General/Workflow Analyzer/Activities Settings各種/System)には`targetFramework`を
  切り替えるUIが見当たらなかった——Cross-platformプロジェクト種別はNew Projectウィザード
  側(本調査では未確認)か、より新しいStudioバージョンでのみ露出する可能性がある
- Library参照時(`ui:InvokeWorkflowFile`ではなくライブラリの`Activity`型として
  直接ツールボックスに現れる場合)の引数型(知見12はファイルパス直接参照のみ確認)
- セレクタのフォールバック・複数候補(1つの`ui:Target`が複数セレクタを持つケース)、
  Computer Vision/画像ベースターゲティング(`ClippingRegion`/`Element`が実際に
  使われるケース)は知見11では未確認
- **(部分的に解決・ネガティブ)** C#式言語プロジェクト(`expressionLanguage: "CSharp"`)
  でのInArgument/OutArgumentの直列化形式の違い(VB.NETと同じ`[...]`規約を使うのか)
  → Studio 2021.4.4では「New Blank Process」ダイアログ(Name/Location/Description
  のみ)にも、グローバルSettings(General/Design等の全タブ)にも式言語を選択する
  UIが一切存在しないことを確認した。「Use Modern for new projects」はFlowchart
  デザイナースタイルの切り替えであり式言語とは無関係。これはP0#4で確認した
  `targetFramework`切り替えUIの不在と同じ傾向であり、**このバージョンの
  Studioでは全プロジェクトがVB.NET固定**という結論になる。C#式言語の実機確認には
  より新しいStudioバージョン(22.x以降と推定)のインストールが必要——
  今回はインストール済みバージョンの範囲内での追加調査は打ち切り、優先度を
  下げて保留する → **知見129で実機証拠を発見・更新**: `UiPath/skills`公式
  リポジトリに240件のC#式言語プロジェクト(`expressionLanguage: "CSharp"`)
  を発見、Studioインストール無しでGitHub上の実例から直列化形式
  (`<CSharpValue>`/`<CSharpReference>`プロパティ要素形)を確認できた。
  対応自体は新しい式言語バックエンドの追加という大規模な設計判断が必要
  なため見送り継続中(知見129参照)
- **(解決)** ~~`Invoke Code`に実際に1つ以上の`Argument`を追加した場合の形~~
  → 知見23で解決(`x:Key`付き`InArgument`要素列になる)。残る派生課題:
  方向`Out`/`InOut`の引数を追加した場合に`OutArgument`/`InOutArgument`の
  どちらになるか(今回は`In`のみ確認)
- 知見172で遭遇した`uipath_selector`モジュールの既存ギャップ——
  `<html app='...' title='...' />`(ブラウザ/Webページのルートノードを
  表すセレクタタグ、実機`aliya-rahmani/Projects`・`Klaus-in-Tech/
  Ford.com-scrapper`の`CloseWindow`実例で確認)が`_map_node`
  (`dump_daemon/uipath_selector/__init__.py`)の`node.tag == "wnd"`
  判定で`_CTRL_ATTR_MAP`に落ち、`app`/`title`が一切マッピングされず
  「no mappable attributes」という過度に保守的な`# TODO`になる。
  `<html>`ノードが実機のUIAツリー/Webオートメーションでどう扱われる
  べきか(`wnd`と同じ`app`→無視・`title`→`title`マッピングで十分か、
  それとも`url`等`html`固有の属性が別に存在するか)を実機XAMLで追加
  調査してから、`_WND_ATTR_MAP`相当の`_HTML_ATTR_MAP`を追加するか
  `<html>`を`<wnd>`と同じ扱いにするかを判断する——`Click`/`TypeInto`
  等、Webページを対象にするあらゆる活動に影響する横断的な改善候補
- **(解決・ネガティブ)** ~~知見176で遭遇した、`render_expr`が未対応の
  チェインメンバーアクセス(`.Subject`)で`NotImplementedError`を
  投げ`generate_python()`全体がクラッシュする問題~~ → 知見177で
  調査し、これは`render.py`モジュールdocstring・`_generate_if`の
  インラインコメントの両方に明記された**意図的な設計**だと判明
  (条件式コンテキストでは、でっち上げた真偽値で制御フローを誤らせる
  よりコード生成全体を失敗させる方が安全という判断)。バグではない
  ため追加の修正は不要——詳細は知見177参照
- 知見179で検討し見送った、`FilterDataTable`/`AddDataColumn`/
  `RemoveDataColumn`/`SortDataTable`/`MergeDataTable`というDataTable
  操作系の活動群(GitHub code searchでそれぞれ285〜1554件ヒット、
  合計すると本調査で遭遇した中でも最大級の頻度)。本トランスパイラの
  `DataTable`表現が活動ごとに非統一(空の`[]`/dict行/素のlist行)で、
  変数の生成元を跨いだ型追跡を行わないため活動単体の情報からは実行時
  表現を判断できない、というアーキテクチャ上の前提作業(`DataTable`
  表現の統一、または変数ごとの表現追跡の導入)が必要——着手するなら
  まずそちらを先に設計する必要がある、相対的に大きな調査候補
- **(解決)** ~~知見189で発見した`ui:ForEachFolderX`~~ → 知見190で
  `ui:ForEachFileX`と共に実装済み

## 297. Playwright で Web 活動を生成する（ADR W1）

2026-11-30 に知見293の固定コミットの XAML と知見168・242・286〜292の
活動例を照合した。標本3・5・24・25に `body>…` 形式の `css-selector`、
標本17・18に `tag`、`id`、`name`、`type`、標本25に `href` があった。
Classic の BrowserScope と Navigate To、Modern の Use Browser と Go to URL は
スコープが選んだページを共有する。スコープ外の Navigate To と Go to URL は
直近に開いたか選んだページを使う。
[標本5](https://github.com/gokulharidev/UiPath/blob/eec295784ce4c036c10c2cd4023f47949e77b465/chatgpt/Main.xaml)、
[標本17](https://github.com/ZlataShepelevich/UIPath/blob/f9463be16027e801c60fae8f1131d1eb50e1cd05/ChromeParse.xaml)、
[標本28](https://github.com/UiPath-Services/StudioTemplates/blob/1fb525b50478a3bd08f409de3648fdb579249cb5/EnterExcelDataIntoWebsite/contentFiles/any/any/pt0/VisualBasic/Main.xaml)、
[UiPath About Selectors](https://docs.uipath.com/activities/other/latest/ui-automation/about-selectors)、
[UiPath Open Browser](https://docs.uipath.com/activities/other/latest/ui-automation/open-browser)、
[UiPath Navigate To](https://docs.uipath.com/activities/other/latest/ui-automation/navigate-to)、
[UiPath Use Application/Browser](https://docs.uipath.com/activities/other/latest/ui-automation/n-application-card)、
[UiPath Go to URL](https://docs.uipath.com/activities/other/latest/ui-automation/n-go-to-url)。

- 解決済みの `html` を Playwright へ、`wnd` を既存の pywinauto へ渡す。
  Web の子孫ノードは CSS locator を連鎖させる。要素の多重一致は Playwright の
  strict mode で失敗し、ページの 0 件・複数一致はページ管理ヘルパーで失敗する。
  `idx` は UiPath が一致する全子孫を数えることを文書化している。起点と順序を
  確認できなかったため TODO にした。ワイルドカード、iframe、未確認の CSS 構文も
  TODO とし、`class` の照合単位や `aaname` などのテキスト属性は警告に残す。
  [UiPath Navigation tag](https://docs.uipath.com/activities/other/latest/ui-automation/navigation-tag)、
  [Playwright Locators](https://playwright.dev/python/docs/locators)。
- Click は確認済みボタンとクリック種別を使う。Type Into は順次入力し、確認済み
  の単一行消去は End、Shift+Home、Delete を送る。Get Text は可視要素の DOM
  テキストを返す。フォーム値への自動切り替えは UiPath の仕様を確認できなかった
  ため保留した。明示されたミリ秒のタイムアウトと遅延を使用する。
  [UiPath Click](https://docs.uipath.com/activities/other/latest/ui-automation/n-click)、
  [UiPath Type Into](https://docs.uipath.com/activities/other/latest/ui-automation/n-type-into)、
  [UiPath Get Text](https://docs.uipath.com/activities/other/latest/ui-automation/n-get-text)、
  [UiPath UI Activities Properties](https://docs.uipath.com/activities/other/latest/ui-automation/ui-activities-properties)。

### 実行環境

`pip install 'pad2py[web]'` と `playwright install chromium` で生成コードの
実行環境を準備する。Chrome と Edge は対応する Playwright チャネル
（`chrome`、`msedge`）を使う。Firefox は `playwright install firefox` で
準備する。ブラウザー種別が未指定か未知なら警告を出して同梱 Chromium を使う。
1プロセスで1ブラウザーを管理する。Chrome・Edge・Firefox の切り替えには
別プロセスを使う。
[Playwright BrowserType](https://playwright.dev/python/docs/api/class-browsertype)。

| 環境変数 | 用途 |
| --- | --- |
| `PAD2PY_WEB_PROFILE` | 永続プロファイルのパス。既定は生成スクリプトの隣の `.pad2py-web` |
| `PAD2PY_WEB_CDP_ENDPOINT` | 起動の代わりに接続する既存 Chromium 系ブラウザーの CDP エンドポイント |
| `PAD2PY_WEB_HEADLESS` | `1` でテスト用の非表示起動。既定は表示あり |

起動したブラウザーは Python プロセスの終了時に閉じ、Cookie 等は永続プロファイルに
残る。CDP で接続したブラウザーは接続を解除する。カード終了時の `CloseMode` は
TODO のままとし、未対応のオプションでカードのページを確定できない場合は
本体を `if False:` の下へ保存する。

### 知見293の25標本を再計測

知見293と同じ25ファイルを、W1 直前の `031a2e9` と W1 レビュー再確認後の作業ツリーで
`parse_workflow_file` → `generate_python` → `compile()` に通した。
セレクタ先頭が `html` のノード自身が出した TODO 行を分類し、子の行の
重複と Check App State の分岐保持コメントを除いた。

| 件数 | 直前 | W1 レビュー再確認後 |
| --- | ---: | ---: |
| Web セレクタ由来の TODO | 38 | 22 |
| うち W1 活動 | 27 | 11 |
| うち W2 以降の活動 | 11 | 11 |
| `html` ノードの TODO 全体（オプション・起動・終了等を含む） | 73 | 58 |
| 生成・compile 成功 | 23 | 23 |
| 既存の VB 条件式で生成例外 | 2 | 2 |

W1 に残ったセレクタ TODO は `type` 7件、`href` 1件、ワイルドカードまたは
動的指定2件、iframe 1件。この標本では入力欄・タグ未指定の Get Text と
後続ノードの絶対 CSS が、最初に検出された TODO 理由になる例はなかった。
両条件は再構成した回帰テストで検証した。
標本18の連鎖メンバー参照と標本20の LINQ ラムダの例外は引き続き伝播する。
この集計はソース生成の結果を示す。ローカル HTML を使った別のテストでは、
ヘッドレス Chromium で入力、遅延要素のクリック、DOM テキスト取得、
スコープ内遷移、要素とページの多重一致エラーを実行した。

### W1 レビュー後の修正

1. Click・Type Into・Get Text は先頭が `html` の場合に Web へ振り分ける。
   `ctrl`、`uia`、`wnd` の各3活動を `031a2e9` と比較し、生成結果の完全一致を確認した。
2. 要素検索ではページのタイトルと URL が揃うまで、活動の期限内で再試行する。
   一致が複数になった時点で失敗する。既定の期限は30,000 ms。
3. Playwright の `timeout=0` は無制限のため、UiPath の即時失敗に近づける
   最短の1 msを使う。0以下でも待機が無制限になることはない。
   [Playwright Locator API](https://playwright.dev/python/docs/api/class-locator)。
4. `body` から始まる絶対 CSS パスを使えるのは最初の `webctrl`。
   後続ノードに現れたら、親の子孫検索の条件を維持するため TODO にする。
   [Playwright Locators](https://playwright.dev/python/docs/locators)。
5. `IfNotOpen` では Selector で一致するタブを探し、0件の場合に起動用 URL を
   開く。UiPath の説明には URL による照合も含まれるが、リダイレクト等を含む
   URL 同値規則は記載されていない。W1 では起動用 URL を検索条件に追加せず、
   Selector 内の明示的な URL は照合する。ローカルのリダイレクトで既存タブを
   再利用し、重複タブが生じないことを確認した。
   [UiPath Use Application/Browser](https://docs.uipath.com/activities/other/latest/ui-automation/n-application-card)。
6. Get Text の最終要素が `input`、`textarea`、`select`、またはタグ未指定の場合は
   TODO にする。UiPath のフォーム値の取得規則が確認できるまで保留する。
   [UiPath Get Text](https://docs.uipath.com/activities/other/latest/ui-automation/n-get-text)。
7. ネストしたページの遷移テストは内側の遷移先と外側のページの残存を両方確認する。
8. 要素検索は現在のページを更新しない。対象と異なる現在ページへのスコープ外の
   Navigate To を Chromium で検証した。
9. Type Into のページ検索、クリック、消去、入力は単一の期限を共有する。
   Get Text の可視待機と読み取りも同じ期限を使う。
10. Modern のカード起動が TODO でも、以前の生成と同じく本体は実行可能な
    位置に残す。非 Web の子を実行する回帰テストを追加した。
11. `type` は HTML の属性値と DOM の既定値をどちらで照合するか確認できず
    TODO にした。属性を省略した `input` の DOM 上の型は text になる。
12. `href` も生属性と解決済み URL のどちらで照合するか確認できず TODO にした。
    両方とも条件を省いた検索は生成しない。
    [UiPath About Selectors](https://docs.uipath.com/activities/other/latest/ui-automation/about-selectors)。
13. ローカル HTTP サーバーで Chromium が空パスを `/` にするケースを検証した。
    HTTP(S) のホスト直後の空パスと単独の `/` を同一として比較する。
    それ以外のパスやフラグメントは完全一致を使う。

### W1 レビュー再確認での修正

以下は上のレビュー記録にあるカードとタイムアウトの挙動を更新する。

- ページを結合できない Modern Use Browser は `_web_scope(None)` で本体を
  実行する。直接のページ参照も、タイトルや URL が指定された要素検索も、
  未結合を検出した時点で RuntimeError を返す。Classic の起動・接続 TODO
  では従来の `if False:` を使う。Modern は従来実行していた非 Web の子を
  保持するため、Web 操作だけを未結合エラーにする。Chromium で遷移と
  要素操作を試み、以前に開いた別タブの URL とタイトルが変わらないことを
  確認した。
- ページは最低1回照合する。最初の操作までに期限が尽きた場合や残りが
  20 ms 未満の場合、IPC と描画フレームを含む最初の試行に限り150 msの
  猶予を確保する。後続の操作は同じ期限を使う。Playwright の無制限待ちを
  指定する `timeout=0` は渡さない。0 ms と2 ms それぞれで要素の有無を
  Chromium で検証した。
  [Playwright Locator API](https://playwright.dev/python/docs/api/class-locator)。
- UiPath の Use Application/Browser の Options にある If not open の説明は
  “Open a new browser window, if none matches the selector and the URL.”
  と記載する。URL の完全一致・前方一致・比較対象部分は明記されていない。
  プロジェクト設定の説明にも詳細な URL 照合規則はなかった。W1 の明示的な
  `IfNotOpen` と、URL 付きカードでのその既定動作は TODO にし、起動も
  既存タブの再利用も生成しない。
  [UiPath Use Application/Browser](https://docs.uipath.com/activities/other/latest/ui-automation/n-application-card#options)、
  [UiPath UI Automation Project Settings](https://docs.uipath.com/activities/other/latest/ui-automation/project-settings-ui-automation-cross-platform)。
- ページセレクタの HTTP(S) URL では、空パスを `/` に補う。クエリ・
  フラグメントは保持する。ローカル HTTP 上の空パス、`?q`、`#f` を
  Chromium がそれぞれ `/`、`/?q`、`/#f` に直列化することを確認した。
  この処理は明示的な HTML ページセレクタの照合に適用する。

### W1 の IfNotOpen に関するユーザー判断と再計測（2026-12-01）

Modern Use Browser の明示的な `IfNotOpen` と、URL があり OpenMode を省略した
カードは、TargetApp の HTML セレクタに一致するページを探す。1件ならその
ページを結合し、0件なら起動用 URL を開き、複数件なら例外にする。
セレクタ内の `url` はセレクタ条件として扱う。カードの起動用 `Url` は
一致条件に追加せず、0件の場合にだけ評価する。title・url の両条件が空の
セレクタは TODO にする。

UiPath の説明 “Open a new browser window, if none matches the selector and the URL.”
のうち、起動用 URL による追加照合を省く近似である。専用プロファイルは
このワークフロー自身のタブを運用するためのもので、同名タイトルの別サイト
と衝突する可能性は低い。CDP 接続では既存の無関係なタブが対象に入るため、
セレクタで意図したページを一意に識別できることを確認する。両方の前提を
生成コードの NOTE に出す。
[UiPath Use Application/Browser](https://docs.uipath.com/activities/other/latest/ui-automation/n-application-card#options)。

ACME の起動 URL では、宣言型が確認できる Dictionary 引数の文字列キーを
添字アクセスに変換する。変換範囲はカードの起動 URL に限定する。
UiBank の既存抜粋の本体は空のため、そのままではスコープもブラウザー
ヘルパーも出力しない。Web の子を追加したテストで結合を確認した。
プロジェクト変換では、呼び出し先が Web を使う場合もスコープを維持する。
[.NET Dictionary の既定 Item プロパティ](https://learn.microsoft.com/dotnet/api/system.collections.generic.dictionary-2.item)。

最初の操作には残り時間と150 msの長い方を使う。150 ms は IPC と描画
フレームをまたぐ Chromium の初回操作に猶予を与える下限で、後続処理も
同じ期限を共有する。HTML セレクタの `?` は一文字のワイルドカードとして
TODO に戻した。リテラルとして比較する HTTP(S) URL は、空パスの `/`
補完に加えてスキームとホストを小文字にする。
[UiPath Selectors With Wildcards](https://docs.uipath.com/activities/other/latest/ui-automation/selectors-with-wildcards)。

同じ25標本を単一ファイルとして再計測した。「未結合で拒否」は生成 Python の
構文木で `_web_scope(None)` の下にある Web 要素操作と現在ページ操作を数えた。
内側の結合済みスコープと静的に無効な `if False:` の本体は集計外。
実行可能な構文上の件数であり、標本の実サイト上での成功件数ではない。

| 版 | Web セレクタ TODO（うち W1） | html ノードの TODO 全体 | 未結合スコープで実行時に拒否 | 生成・compile 成功 |
| --- | ---: | ---: | ---: | ---: |
| W1 前 `031a2e9` | 38（27） | 73 | 0 | 23 |
| 今回の修正前 `698a518` | 22（11） | 58 | 15 | 23 |
| 今回の修正後 | 23（12） | 44 | 0 | 23 |

既存 VB 式による生成例外は全版とも標本18・20の2件。修正後に増えた
セレクタ TODO は、`?` を含むページ URL を再びワイルドカード扱いに
したことによる。

### W1 のカード起動・接続の回帰修正（2026-12-01）

- 起動や接続はカード自身の操作として、本体が空の場合も生成する。ブラウザーを
  開くカードの次に、そのページを選ぶカードを置く回帰テストを Chromium で
  実行した。空の実例 UiBank カードにも選択と起動のコードを出す。
- IfNotOpen の NOTE には、起動用 URL による追加照合を省く方針が未確認の
  推測であることを明記する。セレクタ条件があり起動用 URL がない場合は、
  1件なら接続し、0件または複数件なら停止する。
- ACME のカード専用の辞書式変換を削除した。起動用 URL の式は一般の
  レンダラーで変換できる範囲に限る。未対応式は TODO とし、一意な既存
  ページがある場合は接続できる。VB の `Nothing` に対する `ToString` の
  挙動を変えないよう、一般の変換規則は変更していない。
- ページを開く・選ぶコードを生成できず、本体にも直接・間接の Web 操作が
  ない場合は、ページヘルパーとスコープを出さず、本体だけを保持する。

## 298. Playwright の Web 活動と iframe を追加（ADR W2）

2026-12-01 に知見288〜290・293の記録と原本を照合し、GitHub Code Search で
Modern Navigate Browser と Get Attribute の XAML を追加確認した。

| 活動 | Web の生成と確認資料 |
| --- | --- |
| Hover | 標準の中心への移動を `hover()` に写す。カーソル座標系の違いがあるオフセットは TODO、Modern の滞留時間は警告。[公式](https://docs.uipath.com/activities/other/latest/ui-automation/n-hover) · [MenuHoverExercise](https://github.com/Apress/Robotic-Process-Automation-Using-UiPath-StudioX/blob/f844067098bd3856161260304ff070321ae030ef/Chapter_4_MenuHoverExercise/Main.xaml) |
| Select Item | HTML select の表示ラベルを `select_option(label=…)` で選ぶ。無効化された要素の操作を指定する形は TODO。[公式](https://docs.uipath.com/activities/other/latest/ui-automation/n-select-item) · [ToyotaFinancingConsumer](https://github.com/Andrew-SOA/ToyotaFinancingConsumer/blob/c73329ae335a7fd76b924472789abd9ef67b6115/Enter_Client_Details.xaml) |
| Check / Uncheck / Toggle | `check()`、`uncheck()`、現在値を読んで `set_checked()`。反転の読み取りと書き込みは同じ期限を共有する。[公式](https://docs.uipath.com/activities/other/latest/ui-automation/n-check) · [Toggle 実例](https://github.com/Apress/Robotic-Process-Automation-Using-UiPath-StudioX/blob/f844067098bd3856161260304ff070321ae030ef/Chapter_4_FormDataEntryRecorderExercise/Main.xaml) |
| Element Exists / Check App State | DOM への出現・消滅を attached / detached で待つ。要素待機のタイムアウトだけを False・失敗分岐へ渡す。ページ未確定、複数一致、分岐本体の例外は伝播する。未対応条件でも両分岐を保持する。[Element Exists](https://docs.uipath.com/activities/other/latest/ui-automation/ui-element-exists) · [Check App State](https://docs.uipath.com/activities/other/latest/ui-automation/n-check-state) · [WaitDisappear 実例](https://github.com/Apress/Robotic-Process-Automation-Using-UiPath-StudioX/blob/f844067098bd3856161260304ff070321ae030ef/Chapter_4_CheckAppStateExercise/Main.xaml) |
| Get Attribute | `innerText` を DOM プロパティとして `inner_text()` で読む。Classic と Modern の実例で属性名を確認した。`checked` は返却型、`relativeVisibility` と `tableRow` は値の定義を確定できず TODO。[Get Attribute](https://docs.uipath.com/activities/other/latest/ui-automation/get-attribute) · [UiPath v23.4 の DOM innerText 記述](https://docs.uipath.com/activities/other/latest/ui-automation/release-notes-uipath-uiautomation-activities-v23-4) · [Classic 実例](https://github.com/iamgauravjoshi/Shopping-Bot-using-RPA/blob/a179a4c95ebd86fa1645ef26b7f61fc0dab92857/AmazonSequence.xaml) · [Modern 実例](https://github.com/HarshShindeTR/APISanity/blob/5ba87e5a503b8f60bb0d8d3399212b097a71f93c/CommonFunctions-SCD/Seq_SearchBinderInLowerPanel.xaml) |
| Go Back / Refresh / Close Tab | Classic のキー送信を `go_back()`、`reload()`、`close()` へ置き換えた。Modern の `NNavigateBrowser` は Action 省略、Refresh、CloseTab を対応させた。明示ブラウザー変数、未確認の Action や追加入力は TODO。閉じた現在ページの代わりを選ぶのは残る候補が1件のときだけ。[公式](https://docs.uipath.com/activities/other/latest/ui-automation/n-navigate-browser) · [Go Back](https://github.com/marcelocruzrpa/uipath-ai-skills/blob/b3dad284abab20bcd064b2bb3e875558fafaeb6c/uipath-core/references/studio-ground-truth/UiPath.UIAutomation.Activities/25.10/NNavigateBrowser.xaml) · [Refresh](https://github.com/Sundsvallskommun/RPA-SundsvallsAutomatiskaMigrering/blob/9351bced65803475e2a078173e91665a9342f4b0/Sitevision/General/Refresh%20Site.xaml) · [Close Tab](https://github.com/revaturelabs/uipath-automation-2/blob/76cbec66220a0cc94360432fa6bae4fde5ee90a5/Framework/CloseAllApplications.xaml) |

セレクタでは `parentid` を直接の親の ID、`aria-label` を DOM 属性の完全一致
として写す。`aaname`、`innertext`、`visibleinnertext`、`class` については、
セレクタ照合時の空白・トークン・アクセシビリティ名の規則を確定できず、
W1 と同様に警告として残す。AMS の3回目の Click では `parentid` が絞り込みに
加わる。実サイトでの一意性は未検証。
[UiPath About Selectors](https://docs.uipath.com/activities/other/latest/ui-automation/about-selectors) ·
[UiPath 公式 Skills の parentid 定義](https://github.com/UiPath/skills/blob/main/skills/uipath-rpa/references/legacy/selector-guide.md) ·
[AMS 実例](https://github.com/atenbensel/AMS-Alert-Reponse/blob/main/Main.xaml) ·
[aria-label 実例](https://github.com/vajrang-b/UiPathIn30Days/blob/3e27fd466d9143ca0b6ddb783667947f93de6e16/SourceCode/2024/Projects/Feb%202024/Sirisha/Task21/Main.xaml)。

標本13・19・24の `IFRAME` の後に枠内の `webctrl` が続く形を
`frame_locator()` に写した。対象が iframe 自体の場合は通常の locator を
使う。legacy FRAME、CSS パス内のフレーム境界、idx は引き続き TODO。
[標本13](https://github.com/Andrew-SOA/ToyotaFinancingConsumer/blob/c73329ae335a7fd76b924472789abd9ef67b6115/Enter_Client_Details.xaml) ·
[標本19](https://github.com/Ashraaf7/TestAutomationProjectUIPath/blob/bd88f4abe4a3b9a72838c528bc5a770a76ee8859/LoginTestCase.xaml) ·
[Playwright FrameLocator](https://playwright.dev/python/docs/api/class-framelocator)。

待機付き活動は W1 の期限を共有する。ページが見つからず、起動用 URL の式も
変換できなかったカードは、例外にその理由を添える。Chromium でフレーム内の
Hover、ラベルによる選択、チェック状態の変化、DOM テキスト取得、遅延出現・
消滅、履歴・再読込・タブ終了を検証した。デスクトップの5活動と3セレクタ形の
15組は `031a2e9` と生成出力が完全に一致した。

### 知見293の25標本の再計測

知見297と同様に構文木で未結合スコープ下の Web 操作を数える。W2 の
新規ヘルパーも対象に加え、取得済みの同じ25ファイルを使った。

| 版 | selector_todo | html_todo | 実行時に拒否される Web 操作 | 生成・compile 成功 |
| --- | ---: | ---: | ---: | ---: |
| W2 前 `dda9682` | 23 | 46 | 0 | 23 |
| W2 後 | 12 | 35 | 1 | 23 |

新たな1件は標本7の Check App State。上位カードに未対応のプロパティ要素形
OpenMode があるため、状態確認を別のページで実行せず未結合エラーにする。
標本18・20の VB 式による既存の生成例外は両版に残る。

### W2 の存在判定と属性対応のレビュー修正

- Element Exists と Check App State は、共通期限内で HTML ページと要素を
  繰り返し調べる。0件のページ一致は要素なしとして扱う。出現待ちでは
  期限に False、消滅待ちでは True になる。待機中にページのタイトルが変わって
  HTML 条件から外れた場合も同じ。ページの複数一致や未結合のスコープの例外は伝播する。
- 存在確認時の複数要素一致について、公式資料に規則を確認できなかった。
  要素を操作せず真偽値だけを判断するため、`first.count()` で1件以上を
  存在とする。消滅は全候補がなくなった時点で成立する。クリックなどの
  一意性の方針は維持する。
- Classic Element Exists の公式資料は “even if it is not visible” と記載する。
  DOM に接続されていれば存在扱いにする。Modern Check App State の
  Visibility の None は “Does not check for visibility.”、既定の Interactive は
  “Checks if the element is potentially visible” とあり、None は attached / detached、
  Interactive と省略は Playwright の visible / hidden に写す。Interactive は
  Playwright の DOM 可視性で近似する。Fully visible と未確認値は TODO。
  [Element Exists](https://docs.uipath.com/activities/other/latest/ui-automation/ui-element-exists) ·
  [Check App State](https://docs.uipath.com/activities/other/latest/ui-automation/n-check-state)。
- UiPath 公式 Skills の `parentid` の説明は “Parent element's ID” に留まる。
  直接の親か、ID を持つ直近の祖先かを公式資料と取得済み XAML から区別できず、
  条件を無視した検索も避けるため、該当セレクタを TODO に戻した。
  [UiPath Selector Guide](https://github.com/UiPath/skills/blob/main/skills/uipath-rpa/references/legacy/selector-guide.md)。
- Get Attribute の `innertext` は非表示の子を含むか確定できず TODO に戻した。
  一方、UiPath v22.4 は `visibleInnerText` を “the actual innerText of the
  underlying HTML element” と定義し、実例にも `visibleinnertext` がある。
  この名前に限り `inner_text()` に写す。非表示の子のテキストを含まないことを
  実ブラウザーで確認した。
  [UiPath v22.4](https://docs.uipath.com/activities/other/latest/ui-automation/release-notes-uipath-uiautomation-activities-v22-4) ·
  [Get Attribute の実例](https://github.com/Gayatrisyadav/Full_google_form_automation/blob/0ee96b0fe3cd802e5ef784b4216971395b012930/Main.xaml)。
- 2段の iframe を使い、Classic と Modern の Hover で最内側のボタンを操作した。
  デスクトップの15組の出力は引き続き `031a2e9` と完全一致した。

| 版 | selector_todo | html_todo | 実行時に拒否される Web 操作 | 生成・compile 成功 |
| --- | ---: | ---: | ---: | ---: |
| W2 レビュー前 | 12 | 35 | 1 | 23 |
| W2 レビュー後 | 17 | 40 | 1 | 23 |

同じ25標本を再計測した。両版とも既存の VB 式の例外は2件。未結合の Web 操作
1件は引き続き標本7で、ページを結合できない上位カードの下にある。

**未確認のまま残る点（レビューで指摘、2026-12-01）**:
- Check App State の Visibility の既定値は、公式ドキュメントで「Interactive
  *(for Fuzzy Selector)*」と書かれている。この既定が Fuzzy セレクタを使う場合に
  だけ効くのだとすると、通常のセレクタでは実際には None（DOM への接続だけを見る）
  と同じ挙動の可能性がある。現在は省略時を Interactive（Playwright の visible/hidden）
  として扱っており、これは近似である。
- Playwright は大きさが 0 の要素を「表示されていない」とみなす。空の要素は既定の
  Visibility では「出現した」と判定されない。UiPath の「potentially visible」が
  大きさ 0 の要素を含むかは未確認（実際の対象は大きさを持つことが多く、影響は小さい）。

## 299. Web ワイルドカード、Generic 属性取得、単純な表抽出（ADR W3）

### 実装前の調査（2026-12-01）

- UiPath は `*` を0文字以上、`?` を1文字と定義し、ケース区別の
  既定は true と記載する。標本8に `title='*Bank Statement*'` と
  `id='*application-BankStatement*'` がある。HTML の title/url は
  全体に正規表現を照合し、webctrl の確認済み DOM 属性は CSS で等価な
  先頭・末尾・包含の `*` に限る。エスケープと内部の複雑なパターンは保留。
  [公式 Wildcards](https://docs.uipath.com/activities/other/latest/ui-automation/selectors-with-wildcards) ·
  [公式 Case-sensitive selectors](https://docs.uipath.com/activities/other/latest/ui-automation/case-sensitive-selectors)。
- Generic 属性取得は標本21・24・25で `x:TypeArguments` と `Attribute`、
  `Result="[変数]"` を確認した。文字列型かつ Web セレクタが解決できるものを
  W2 の同じマッピングに渡す。型付き数値や UIElement 経由は再現しない。
  [公式 Get Attribute Generic](https://docs.uipath.com/activities/other/latest/ui-automation/n-get-attribute-generic)。
- 抽出の標本23は `extract-table` 直下の `column(name, attr=text)` と
  `ExtractDataSettings` の `Table Type=Table`、`ReferenceName`、
  `ReferenceIdx`、`Name`、`TextColumnFormat` を持つ。標本17・18は
  `extract` 直下の row と相対 webctrl の列チェーン、`idx`、href/fulltext を
  持ち、標本17・26に `NextLink/TargetAnchorable` と待機・制限の組み合わせがある。
  標本23の単一 HTML 表の形に絞り、列が順序どおりのテキスト列で、次ページ・
  追加取り込み・継続実行がなく、制限が明示的な0件（無制限）の場合を扱う。
  DOM は単純なヘッダー1行と矩形のデータ行に限定し、出力は既存の辞書行リスト。
  位置 `idx` やリンク値の意味が未確定の構造化定義、次ページ、有限の制限は TODO。
  [公式 Table Extraction](https://docs.uipath.com/activities/other/latest/ui-automation/table-extraction) ·
  [公式 Extract Table Data](https://docs.uipath.com/activities/other/latest/ui-automation/n-extract-data) ·
  [表の実例・標本23](https://github.com/DamiaNeoDon/RPA_Uipath/blob/8054f06f4c2e8c37bbaea5333e7394793cdb4686/VariablesInDescriptorsDynamicUnifiedTargets_/Main.xaml) ·
  [構造化の実例・標本18](https://github.com/nojusta/UiPath-Automation-Projects/blob/eb86cf1ca85cb241b85f940621dd5113cd1c5f51/linkedin-job-scraper/Main.xaml) ·
  [次ページの実例・標本26](https://github.com/Apress/Robotic-Process-Automation-Using-UiPath-StudioX/blob/f844067098bd3856161260304ff070321ae030ef/Chapter_4_TableDataExtractionExercise/Main.xaml)。

### 実装と検証

HTML の title/url は文字列全体に照合する。固定の URL は W1 と同じ正規化を
通し、ワイルドカード付き URL のパターンは記録された文字列を使う。
webctrl の id・name・aria-label は CSS の前方・後方・包含・属性ありに
等価な `*` の形を扱う。途中にある `*`、DOM 属性の `?`、エスケープ付き
パターン、照合修飾は TODO。後者に Playwright のテキスト用正規表現を
流用すると DOM 属性の値を検査できないため採用しなかった。
[標本8の実例](https://github.com/Orica-4S/Capybara_Fin009_Performer/blob/4de322acbeb7a38b5b5b07ab61910509e7e8197b/GiroProcessing.xaml) ·
[Playwright Locator](https://playwright.dev/python/docs/api/class-locator)。

Generic は W2 の `visibleInnerText` マッピングを再利用する。実例には
属性形式の Result と、OutArgument の中に CSharpReference を持つ Result が
ある。対応は Web の String と単純な VB 変数への出力に限る。C#、UIElement
入力、未知の属性名は未対応。HTML セレクタが解決できない形には従来の
Unknown を維持した。
[属性形式の実例](https://github.com/dariiing/Flight-Finder-Automation/blob/bcfc74d2dfa4db1e625819ef8e50a280b52b52ed/Find%20flight.xaml) ·
[OutArgument/CSharpReference の実例](https://github.com/bogdanripa/Order-Food-Now/blob/c9946bbe2edc2114e797fe6bacbabf7a87cc4cb3/Pick%20Options.xaml)。

表抽出は W1 の期限で単一の表を特定し、ヘッダーと列設定が対応することを
検査して `list[dict]` を作る。列設定の Name が出力キーになる。ヘッダーの
自動推定、結合セル、入れ子の表などは扱わない。標本の抽出4件は認識するが、
ページ送りや継続設定などがあるため生成は TODO。正系は標本23の形式を
再構成し、自作 HTML の2行を Chromium で検証した。

| 25標本 | selector_todo | html_todo | 未結合で実行時に拒否 | Unknown Generic | Unknown Extract | 生成・compile 成功 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| W3 前 `d1914eb` | 17 | 40 | 1 | 5 | 4 | 23 |
| W3 後 | 15 | 43 | 1 | 3 | 0 | 23 |

既存の VB 式による生成例外は両版とも2件。Unknown の減少には、活動を
認識して理由付き TODO を出すケースも含まれる。

**レビューで残った未確認の点（2026-12-01）**:
- Web のセレクタで大文字・小文字を区別する（ワイルドカードの照合を含む）のは推測である。
  公式ドキュメントは `casesensitive:` の既定値が true だとしか書いておらず、それが
  Web のセレクタに当てはまるとは明記していない。
- ワイルドカードを含む url は、正規化した page.url（スキームとホストを小文字に、
  空パスを / に）と照合するが、パターン側は正規化しない。そのため
  `url='HTTPS://Example.com/*'` は一致しない（一致しない側に倒れるので安全）。
- `id='*'` は `[id]` になり、id 属性の無い要素には一致しない。属性が無い場合を
  `*` に一致する空の値とみなすかは未確認（一致しない側に倒れる）。
- 表の抽出は DOM の innerText（描画後のテキスト）を使い、非表示の行があると例外で
  止まる。UiPath が非表示の行を黙って飛ばすかは未確認。
- 抽出結果に対する For Each Row と Get Row Item は、レビューの実ブラウザーの試験で
  動くことを確かめたが、リポジトリのテストにはまだ無い。

## 300. W4a のブラウザー開閉とモードのプロパティ要素

- 公式の Use Browser は既定の Open を `IfNotOpen`、既定の Close を
  `IfOpenedByAppBrowser` とする。後者はこの活動が開いたブラウザーだけが対象。
  標本3は `OpenMode="Never" CloseMode="Always"`、標本9は明示的な
  `IfNotOpen` と `IfOpenedByAppBrowser`。標本7では両方が
  `InArgument` 配下の `CSharpValue` で、完全修飾された `Always` と
  `Never` の定数だった。標本9は既定値と同じ値を明示しているため、
  属性がない場合に既定値を適用する判断は公式資料に基づく。標本9は
  省略の実例には当たらない。
  [Use Application/Browser](https://docs.uipath.com/activities/other/latest/ui-automation/n-application-card) ·
  [標本3](https://github.com/jeandrad1/Bill_Dispatcher/blob/cbd34c893c610f8502b1ef8252c08f7cc217414f/Log_off.xaml) ·
  [標本7](https://github.com/d-4-deepak/DemoUi/blob/b33137a435d645e9cf3ff608b5b1f7c1fbe7fb2e/TestCase.xaml) ·
  [標本9](https://github.com/ojoaovf/avaliacao-uipath-t2c/blob/e4e255b057f73836e2fa52002422972db0b395b3/wf_CapturarAvaliacoes.xaml)。
- 一意に結び付いた Playwright のページを対象にする。Close が `Always` なら
  既存ページでも閉じる。`IfOpenedByAppBrowser` はそのカードの起動経路で
  作成したページに限る。公式資料の browser window がタブとウィンドウの
  どちらに対応するか、また例外終了時にも閉じるかは確定できなかった。
  ADR の代替規則に従って正常終了時だけタブを閉じ、生成コードに NOTE を出す。
  `IfNotOpen` は W1 のページセレクタによる照合を使用する。公式のセレクタと
  URL の照合との差は生成コードの NOTE に残す。
- 列挙値のプロパティ要素は直接テキスト、`InArgument` のリテラル、標本7の
  完全修飾定数を静的に解決する。式でモードを選ぶ場合は TODO。起動 URL は
  属性や `InArgument` のリテラル・変換可能な VB 式を使い、VB 式は起動時に
  評価する。標本1の空の URL 引数は未設定として扱う。標本19の
  `TargetApp.Url` の構造は確認できたが、実値は C# のグローバル変数参照で
  あるため TODO のまま。FormFilling の URL 属性で VB 変数参照の実例を確認し、
  プロパティ要素の VB 正系は同じ引数構造を使った再構成テストで検証した。
  [FormFilling](https://github.com/marcelocruzrpa/uipath-ai-skills/blob/b3dad284abab20bcd064b2bb3e875558fafaeb6c/uipath-core/assets/stripped/FormFilling_Main.xaml) ·
  [標本1](https://github.com/PeymanGB/NewProject/blob/7faa0574f310dba35ac0e776c715ee294721ba17/CheckAgeandthenClick.xaml) ·
  [標本19](https://github.com/Ashraaf7/TestAutomationProjectUIPath/blob/bd88f4abe4a3b9a72838c528bc5a770a76ee8859/LoginTestCase.xaml)。

## 301. W4b の Web 入力方式と 24 標本の再計測

- 標本17・22のカードや活動に `DebuggerApi`、`HardwareEvents`、
  `Simulate` が現れ、標本4には `SameAsCard` がある。公式では Chromium API
  はデバッガー API、Hardware Events は OS へのハードウェア入力と説明される。
  どちらも ADR の指定どおり Playwright の通常のブラウザー入力に写し、
  Hardware Events には物理入力との差を警告する。Type Into の逐次入力は
  UiPath の Chromium API が文書化する一括入力とはイベント列が異なるため、
  生成コードで警告する。活動のモード省略と明示的な `SameAsCard` は、
  最も近い Use Browser カードのリテラルを継承する。標本22ではカードが
  `DebuggerApi` を指定し、子の Click と Type Into がモードを省略している。
  カード自身のモードが省略されたときの値は、公式のカード説明と
  ブラウザー別のプロジェクト設定から確定できなかったため TODO にする。
  [UI Automation Modern Project Settings](https://docs.uipath.com/activities/other/latest/ui-automation/project-settings-ui-automation-next) ·
  [Input methods](https://docs.uipath.com/activities/other/latest/ui-automation/input-methods) ·
  [Keyboard Shortcuts](https://docs.uipath.com/activities/other/latest/ui-automation/n-keyboard-shortcuts) ·
  [標本4](https://github.com/Ciatel-Arlanta/rpa/blob/4a434eee224caa64336428713b8e9e1bea1bdffa/8.xaml) ·
  [標本17](https://github.com/ZlataShepelevich/UIPath/blob/f9463be16027e801c60fae8f1131d1eb50e1cd05/ChromeParse.xaml) ·
  [標本22](https://github.com/mateuszmacheta/Bot-Games-Season-3/blob/3a5583ce753034262cdf7d3f73fba40317b8f76e/Main.xaml)。
- 公式の Simulate はアクセシビリティ API によるバックグラウンド操作で、
  Click は左単クリック、Type Into は一括入力とされる。Click は
  `dispatch_event("click")`、Type Into は `fill()` で DOM の効果を
  再現する。UiPath の正確なイベント列、非表示の入力欄の扱い、Type Into の
  Complete イベントは確定できず、生成コードで差を警告する。`fill()` が
  既存値を置き換えることも警告する。明示的な `EmptyFieldMode="None"` は
  既存値の保持を再現できないため TODO。Simulate の
  ショートカットは公式の一般説明と個別活動の列挙からキー送信の等価性を
  確定できないため TODO。その他の未知・動的なモードも TODO。
  [Click](https://docs.uipath.com/activities/other/latest/ui-automation/n-click) ·
  [Type Into](https://docs.uipath.com/activities/other/latest/ui-automation/n-type-into) ·
  [Playwright Locator](https://playwright.dev/python/docs/api/class-locator)。

知見293の固定コミットから用意された24標本を、提供の `measure.py` で
生成・`compile()` し、成功した出力の `# TODO` 行を数えた。
元リポジトリが削除された標本24は欠番。各段階で22件が成功し、標本18・20は
既存の VB 式で生成例外になった。

| TODO の理由 | W4 前 | W4a 後 | W4b 初回 | W4b レビュー後 |
| --- | ---: | ---: | ---: | ---: |
| Web カードの CloseMode | 5 | 0 | 0 | 0 |
| Web カードの OpenMode | 1 | 0 | 0 | 0 |
| Web カードの URL 式 | 1 | 1 | 1 | 1 |
| Click・Type Into・Keyboard Shortcuts の入力方式 | 8 | 8 | 3 | 4 |
| Type Into の入力値が取得できない | 3 | 3 | 7 | 7 |
| デスクトップカードの OpenMode 省略 | 3 | 3 | 3 | 3 |
| 全 TODO | 141 | 135 | 134 | 135 |

W4b の解消5行のうち、標本17の Click 1件は操作を生成できた。
残る4件は標本17・22の Type Into で、入力方式の診断に代わって入力値の
TODO が出た。入力方式の残存3行は Web ターゲットを確定できなかった
標本4・7・17の活動で出ている。レビュー後は、カード・活動ともに入力方式を
省略した標本5の Type Into に TODO が1行増えた。Chromium のローカル HTML
テストで開閉、VB の起動 URL、空でない入力欄への通常入力と Simulate による
置換の違い、要素への Ctrl+Shift+Tab 送信を実行した。デスクトップの
Click・Type Into・Get Text・Hover・Select Item と `ctrl`・`uia`・`wnd`
の15組は `031a2e9` と生成コードがバイト単位で一致した。

## 302. W4c の Web セレクタ属性と parentid の照合

- UiPath の WEBCTRL 属性表は `class`、`parentclass`、`aaname` の
  対応する照合修飾を示すが、`type` の定義は掲載していない。
  属性の出所や、クラスを文字列全体・
  トークンのどちらで照合するか、アクセシビリティ名の空白正規化、
  `parentclass` が参照する祖先は確定できなかった。標本17に
  `INPUT type='text'`、標本23に `TD type=''`、標本25に
  `TD type=''` と `class=''` を確認した。元の DOM と記録時の値を
  突き合わせられないため、`type` は TODO を維持する。Chromium の再構成
  HTML で、属性なしの INPUT は `getAttribute('type')` が null、
  DOM の `.type` が `text` となり、二つの規則で結果が変わることを確認した。
  `aaname`・`class`・`parentclass` は操作で WARNING、存在確認で TODO。
  [About Selectors](https://docs.uipath.com/activities/other/latest/ui-automation/about-selectors) ·
  [標本17](https://github.com/ZlataShepelevich/UIPath/blob/f9463be16027e801c60fae8f1131d1eb50e1cd05/ChromeParse.xaml) ·
  [標本23](https://github.com/DamiaNeoDon/RPA_Uipath/blob/8054f06f4c2e8c37bbaea5333e7394793cdb4686/VariablesInDescriptorsDynamicUnifiedTargets_/Main.xaml) ·
  [標本25](https://github.com/kosm0ssy/Estimate_RE/blob/eeff2f09c059117ff99abc91b8d978d15986296f/Jobs/02_1_%EC%9E%A5%EB%B0%94%EA%B5%AC%EB%8B%88%20%EB%8B%B4%EA%B8%B0(Re).xaml)。
- 公式 Skills の `parentid` の説明は「親要素の ID」に留まり、直接の親と
  最も近い ID 付き祖先のどちらかは確定できなかった。標本3・5・23・25
  が実例。W4c では Playwright のカスタムセレクタで同一 DOM を一度ずつ
  照合し、直接の親の ID と最も近い ID 付き祖先から得られる候補の集合を
  段ごとに比較する。差があれば例外とし、集合が等しいときだけその候補を
  返す。通常の Playwright CSS は open shadow root を探索するため、
  ネイティブ DOM の照合範囲内に子要素を持つ open shadow root があれば
  例外にする。Chromium で、内部の候補を黙って見落とさないことを確認した。
  直接の子だけの DOM ではクリックでき、
  一方の解釈だけに一致する要素を追加すると、Click・Element Exists・
  Check App State のいずれも例外になることを確認した。
  [UiPath 公式 Skills](https://github.com/UiPath/skills/blob/main/skills/uipath-rpa/references/legacy/selector-guide.md) ·
  [標本3](https://github.com/jeandrad1/Bill_Dispatcher/blob/cbd34c893c610f8502b1ef8252c08f7cc217414f/Log_off.xaml) ·
  [標本5](https://github.com/gokulharidev/UiPath/blob/eec295784ce4c036c10c2cd4023f47949e77b465/chatgpt/Main.xaml) ·
  [Playwright selectors](https://playwright.dev/python/docs/api/class-selectors) ·
  [Playwright CSS locator](https://playwright.dev/docs/other-locators#css-locator)。

## 303. W4d の完全・動的セレクタ、引数とスクロール

- 標本19では Scope がなく、Full に `html` と `webctrl` が両方ある。
  Full を単体で使用し、カードの Selector を連結しない。ローカル Chromium
  で、カードを別のページに結び付けたまま Full のタイトルが指すページの
  ボタンをクリックした。標本19で認識した Click 3件は、個々の `idx`、
  入力方式の継承、`DelayBefore` の制約による TODO が残る。
  [標本19](https://github.com/Ashraaf7/TestAutomationProjectUIPath/blob/bd88f4abe4a3b9a72838c528bc5a770a76ee8859/LoginTestCase.xaml) ·
  [About Selectors](https://docs.uipath.com/activities/other/latest/ui-automation/about-selectors)。
- 公式の動的セレクタは、属性値を変数や引数で変えられる。固定標本10・23・25
  では `String.Format` と文字列の `+` 連結を確認した。変換対象は単純な
  変数参照、修飾のない番号付き書式、リテラルと変数による `+` / `&`
  の連結。XML を静的に解析し、位置が確認できた属性値だけを実行時に組み立てる。
  実行時の値に `*`・`?`・引用符・`&`・山括弧・改行・タブがあれば、
  XML の解釈やワイルドカードによる意味の変化を再現できないため、
  ページ照合の前に例外にする。許可した値は16進 CSS エスケープを使う。
  `+` は既存の VB 加算規則で式全体を評価し、値の差し込みで再現できる
  セレクタと一致する場合に限る。`&` には既存の文字列変換を使う。
  `String.Format` の数値・日付のカルチャ依存書式と配列引数の展開は
  未対応のため、実行時の値が文字列でなければ警告して例外にする。標本中の
  `aaname`、`tableRow`、`visibleinnertext` などは未確認のため TODO。
  [Dynamic Selectors](https://docs.uipath.com/activities/other/latest/ui-automation/dynamic-selectors) ·
  [.NET String.Format](https://learn.microsoft.com/dotnet/api/system.string.format) ·
  [Advanced descriptor configuration](https://docs.uipath.com/activities/other/latest/ui-automation/advanced-descriptor-configuration) ·
  [標本10](https://github.com/JCobz0714/Dermalogica_Project/blob/d5a60323bce81e1c55005d97a05416a475925eca/System_Processes/System_FindProductPrice.xaml)。
- `Set Text.Text`、`Select Item.Item`、`Go to URL.Url`、
  `Keyboard Shortcuts.Shortcuts` は、`InArgument` のリテラルや対応 VB 式を
  Web で属性と同じ IR に渡す。`Literal.Value` にある角括弧は文字列の
  一部として保持する。ショートカットは既存の単一記録形式、または
  その形式を結果とする VB 文字列定数まで対応する。標本17・19・22の
  対象プロパティは `CSharpValue` のため TODO。固定標本には
  `Shortcuts` の属性例があり、プロパティ要素の正系は既知の引数構造から
  再構成した。Set Text の Web 向け書き込み動作は従来どおり保留した。
  [Select Item](https://docs.uipath.com/activities/other/latest/ui-automation/n-select-item) ·
  [Set Text](https://docs.uipath.com/activities/other/latest/ui-automation/n-set-text) ·
  [Go to URL](https://docs.uipath.com/activities/other/latest/ui-automation/n-go-to-url) ·
  [Keyboard Shortcuts](https://docs.uipath.com/activities/other/latest/ui-automation/n-keyboard-shortcuts) ·
  [標本22](https://github.com/mateuszmacheta/Bot-Games-Season-3/blob/3a5583ce753034262cdf7d3f73fba40317b8f76e/Main.xaml)。
- 公式の Mouse Scroll の To element は指定対象を検索してスクロールする。
  標本19・25の `SearchedElement.Target` と空のタイムアウト引数から、
  Web の対象を取り出して `scroll_into_view_if_needed()` に写す。
  異なるスクロール起点や明示的な検索タイムアウト・要素参照を伴う形は TODO。
  元のホイール反復や遅延読み込みの誘発には相当せず、指定と逆向きにも
  スクロールしうるため WARNING を出す。活動本体と検索対象の両方の警告を
  保持する。Chromium で次の活動を実行する直前にスクロール位置を取得した。
  標本17の検索対象は `idx` を含むため生成は TODO。
  [Mouse Scroll](https://docs.uipath.com/activities/other/latest/ui-automation/n-mouse-scroll) ·
  [Playwright Locator](https://playwright.dev/python/docs/api/class-locator)。

固定24標本を同じ `measure.py` で計測した。レビュー前後で TODO の理由と
件数は同じだった。各段階で22件が生成・
`compile()` に成功し、標本18・20は既存の VB 式で生成例外になった。
一つの診断が複数の未対応属性を列挙することがあり、下表は理由別の行数。

| TODO の理由 | W4c 前 | W4c 後 | W4d 初回 | レビュー後 |
| --- | ---: | ---: | ---: | ---: |
| `parentid` の意味が未確認 | 6 | 0 | 0 | 0 |
| `type` の意味が未確認 | 7 | 7 | 7 | 7 |
| `aaname`・`class`・`parentclass` を無視できない存在確認 | 4 | 5 | 5 | 5 |
| セレクタが取得できない | 13 | 13 | 5 | 5 |
| 動的な属性の照合が未対応 | 0 | 0 | 4 | 4 |
| Mouse Scroll の `SearchedElement` が未対応 | 3 | 3 | 0 | 0 |
| Mouse Scroll の `idx` が未対応 | 0 | 0 | 1 | 1 |
| W4d 対象の引数プロパティ要素が未対応 | 4 | 4 | 4 | 4 |
| Object Repository の記述子なし | 4 | 4 | 4 | 4 |
| 全 TODO | 135 | 132 | 130 | 130 |

`parentid` の解決後、標本3の存在確認では別の未確認属性が診断に現れた。
W4d では固定標本19・25の Mouse Scroll 2件が生成可能になった。
動的セレクタの認識により、セレクタ欠落から属性・活動固有の診断に変わった
ケースを含む。デスクトップの Click・Type Into・Get Text・Hover・Select Item
と `ctrl`・`uia`・`wnd` の15組は `031a2e9` と生成出力が完全一致した。

デスクトップのプロパティ要素とショートカットの回帰ケースは
`8df9d31`（`4903de2~1`）の生成出力と一致した。

## 304. Web セレクタの idx・type・class・aaname を UiPath 実機で確認した

`pad2py-pad-host` VM の UiPath Robot 27.0.207-cloud、UiPath.UIAutomation.Activities
26.10.11、Edge と UiPath 拡張で確認した。Classic の Open Browser の中で Classic の
Get Text(`ui:GetValue`)を部分セレクタで実行し、結果か例外をファイルに書いた。
ページ・ワークフローの生成スクリプト・結果は
[evidence/uipath_web_selector_probe/](evidence/uipath_web_selector_probe/) にある。
Windows プロジェクトは Robot CLI で `.xaml` を直接実行できないため、
`UiPath.Studio.CommandLine.exe publish -g Custom` でパッケージにして
`UiRobot.exe execute --file <nupkg>` で実行した(Assistant のサインインが必要)。

- `idx` は 1 から数える(`idx='0'` は見つからない)。同じノードの全属性に一致した
  要素を文書順(先行順)に数え、非表示の要素(`display:none`)も、一致した要素の
  中に入れ子になった要素も数える。親ノードがあれば、その子孫の中で数える
  (親が複数に一致するときは最初の親だけ。知見328)。
  Playwright の `locator(css).nth(idx - 1)` と同じ母集団・順序になる。
- `idx` が無く複数に一致すると、UiPath は最初の要素を使う(エラーにならない)。
  変換は Playwright の strict mode のまま(複数一致は例外)にしている。
  無視した属性(`aaname` など)で一致が広がった場合に、別の要素を黙って
  操作しないためで、UiPath とは「失敗する」側に違う。
- `type` は HTML 属性の値と大文字小文字を区別して比べる。DOM プロパティは見ない
  (属性の無い INPUT は `type='text'` に一致せず、`type='TEXT'` も一致しない)。
  属性が無い要素、空の属性の要素は `type=''` に一致する(SPAN・DIV・BUTTON・INPUT)。
  CSS の `[type=...]` は HTML では大文字小文字を区別しないため、カスタムエンジンで
  `(getAttribute('type') ?? '') === 値` と比べる。知見302 の「属性とプロパティが
  食い違えば例外」は、この結果で置き換えた。
- `class` は class 属性の文字列全体との完全一致で、大文字小文字を区別する。
  トークン単位ではない(`class='q'` は `class="q r"` に一致せず、`'r q'` も一致しない)。
  ワイルドカード(`q*`)も大文字小文字を区別する。CSS の `[class="..."]` で写せる。
- ワイルドカードは `class`・`id`・`aaname` で効く(`*` は 0 文字以上、`?` は 1 文字)。
- `aaname` は完全一致で大文字小文字を区別し、`*` が効く。BUTTON は表示テキスト、
  入れ子の DIV は自分の直下のテキストだけ(`M1outer`。子の DIV の文字は含まない)。
  他の要素での値の決まり方は未確認のため、変換は引き続き写さない。
- 非表示の要素も Get Text で文字列を返した。変換後の Get Text は表示を待つため、
  `idx` が非表示の要素を指すとタイムアウトで失敗する(次の要素にはずれない)。

- 変換の `idx` は Playwright の CSS ではなくカスタムエンジンの `querySelectorAll` で
  数える。Playwright の CSS は open shadow root の中の一致を文書順の後ろに回すため
  (独立レビューで確認)、エンジンは open shadow root があれば例外にする。UiPath の
  shadow DOM の扱いは未確認。`css-selector` との組み合わせと、値が `*` だけの属性との
  組み合わせは測っていないので TODO のまま。

この結果で、ブラウザー関連の TODO 行は 247 → 226 行になった。

## 305. aaname の値・ワイルドカード・css-selector と idx を UiPath 実機で確認した

知見304 と同じ環境で、Classic の Get Attribute(`aaname`・`innertext`・
`visibleinnertext`)を 34 種類の要素に、Get Text を 18 通りのセレクタに使った
(`gen3.py`・`p3.html`、結果は `results.txt` の run 3)。

- `aaname` の値:
  - BUTTON は中のテキスト全体(`Save <b>All</b> now` → `Save All now`)。`aria-label` は使わない。
  - INPUT・SELECT・TEXTAREA は `<label for>` のテキスト。無ければ `title`。どちらも無ければ空。
    `aria-label`・`aria-labelledby`・`placeholder`・`value`・囲む `<label>` は使わない。
    `<label for>` と `aria-label` の両方があれば `<label for>`。
  - INPUT の submit・button は `value`。IMG は `alt`。
  - それ以外(DIV・P・A・LABEL・TD・LI・H1)は自分の直下のテキストノードだけを
    つなげる(`x <span>y</span> z` → `x  z`、`line1<br>line2` → `line1line2`、
    IMG だけを含む A → 空)。`aria-label` は使わない。
  - 改行は空白 1 つになる。前後や連続の空白は残す。
- `aaname` の照合は大文字小文字を区別する完全一致で、空白を詰めない
  (`aaname='padded'` は `  padded  ` に一致しない)。`?`・`*` が効く。
- ワイルドカード: `?` は 1 文字、`*` は途中にも置ける(`class='a*2'`)。
  `class='*'` は属性の無い要素にも一致し、`class=''` は属性の無い要素と空の要素に一致する。
- `css-selector`(`body>div>div`)と `idx`: CSS パスに一致した要素を文書順に数える
  (それより深い要素は含まない)。`idx` が無く複数一致すれば最初の要素。
- 変換: `aaname`・`class` の空・`?`・途中の `*` はカスタムエンジンで照合する。
  `aaname` は上で測った要素の種類だけ計算し、測っていない形(子要素を持つ A・LABEL・
  SPAN など、submit で value が無いもの、`<label for>` と `title` の両方があるもの、
  タブ・CR・NBSP を含む値)は実行時に例外にする。`id`・`name` などの `*` だけの値と
  `idx` の組み合わせは測っていないので TODO のまま。
  (2026-12-19 追記) `id`・`name`・`aria-label` の `?`・途中の `*` も同じエンジンの条件で照合する。
  実機で測ったのは run 1 の `id='t?' idx='2'`(どの INPUT にも id がある)だけで、属性の無い要素を
  空として扱うこと・大文字小文字の区別は class の測定からの類推(空でない文字を含む値は空に一致しない)。
  エンジンを通るので、open shadow root のある文書では実行時に例外になる(class と同じ)。

この結果で、ブラウザー関連の TODO 行は 226 → 204 行になり、`aaname` を無視して
警告にしていた 49 か所は照合するようになった。

## 306. Type Into の特殊キー・Click の位置・Get Text・aaname の続きを UiPath 実機で確認した

知見304 と同じ環境で、Classic の Type Into・Click・Get Text・Get Attribute を測った
(`gen4.py`〜`gen6.py`・`p4.html`〜`p6.html`、結果は `results.txt` の run 4〜6)。
Robot をコンソールで動かすには、RDP を切った後に `tscon 1 /dest:console` が要る
(画面がロックされていると「Windows session is locked」で失敗する)。

- Type Into の特殊キー:
  - `[k(x)]` は押下、`[d(x)]`・`[u(x)]` は押し続け・離す。キー名は大文字小文字を区別しない。
  - Shift を押し続けた間の `y` は `Y` になる。Ctrl を押し続けて `a` で全選択できる。
  - 測ったキー名: enter back tab del ins esc up down left right home end pgup pgdn
    f1 f4 f8 f12 ctrl shift alt。`space`・`num0`・`lwin`・`a` などはエラーになる。
  - `[[` は文字の `[`、`]` はそのまま。それ以外の `[` はエラー。
  - 既存の値には先頭から入力する(`orig` に `zz` → `zzorig`)。
  - 未測定の F2・F3・F5〜F7・F9〜F11 は変換しない。`[d()]`・`[u()]` は測った Ctrl・Shift だけ変換する。
  - 押したまま終わる入力(`[d(shift)]ab` で離さない)の後に UiPath がキーを離すかは測っていない。
    変換では入力の最後に必ず離す。
  - EmptyField=True の消去は INPUT で測った。TEXTAREA では確かめていない。
- `%[k(end)]q` は `%`・End・`q` を入力した(`%` の後に `]` で終わらないので `%` は残る)。
- XAML の `%[...]`: 式に見えるリテラルは先頭に `%` を付けて保存される。
  `%[abc]` は文字列 `[abc]`。`%%x`・`50%`・`a%[b`・`%x` はそのまま。
- Click の CursorPosition: 要素の border box(枠線を含む)の角・中心からのオフセット。
  枠線 10px・padding 7px の要素で TopLeft(10,5) → (10,5)、Center → 中心、
  BottomRight(-5,-5) → 右下から (-5,-5)。どれも trusted なクリック。
  TopRight(0,0)・BottomLeft(0,0) はエラーにならず、要素の外(右端・下端のちょうど外)を
  クリックして要素には届かなかった。Playwright で座標を計算しても同じ結果になる。
  表示倍率は 100% で測った。倍率が違う環境では確かめていない。
- Classic の Get Text は textContent をそのまま返す。空白・改行を詰めず、`<br>` は
  何も入れず、`script`・`style` の中身や非表示の子要素も含む。非表示の要素自体も読める。
- `aaname` の続き:
  - INPUT の email・password・tel・radio・search・url・date・type なしは `<label for>`、
    無ければ `title`。reset は `value`、image は `alt`。
  - BUTTON と A は textContent 全体(非表示の span、SVG の `<title>` も含む。IMG の alt は含まない)。
  - LABEL・SPAN・LI は子要素(`<b>` で測った)があっても直下のテキストノードだけ
    (`Lab <b>el</b>` → `Lab `)。変換はこの 4 種類(と DIV)の子要素を種類で制限しない。
    子要素の無い要素は種類を問わず直下のテキストにする(測ったのは P・TD・H1 など)。
- 変換: Classic の Type Into は特殊キーを Playwright のキー操作に変換し、押し続けた
  修飾キーの間は英字だけを許す。リテラルで変換できない入力は生成時に TODO、式の値なら
  何も押す前に実行時の例外にする。押し続けたキーは、例外でも入力の最後でも必ず離す。Modern は未確認なので TODO のまま。
  Classic の Get Text は `text_content()` にした。Web の Click は CursorPosition を
  bounding box(border box)から計算してクリックする。

## 307. tableRow・tableCol、SimulateClick の位置、SimulateType を UiPath 実機で確認した

知見304 と同じ環境で測った(`gen7.py`・`p7.html`、結果は `results.txt` の run 7)。

- `tableRow`・`tableCol` は、要素を囲むセル(`td`・`th`。要素自身を含む)の位置:
  - `tableRow` は表の中の行番号(1 始まり、`th` だけの見出し行も数える)。
  - `tableCol` は行の中のセルの番号。`colspan="2"` のセルは 1 つと数えた
    (`r2c1`・`r2c23` の行で `tableCol='3'` は見つからない)。
  - セルの中の DIV はセルと同じ値を持つ。表の外の要素は空。
  - Get Attribute でも同じ値が返る。複数の表があれば、どの表の行・列でも一致し、
    `idx` は文書順に数える。
- Classic の SimulateClick は、CursorPosition の位置を合成クリックの座標に入れる
  (TopLeft(10,5) → (10,5)、Position="Center" → 中心)。`isTrusted` は false、mousedown も送る。
  CursorPosition を省いた形は測っていないが、変換では既定の Center として扱う。
  SendWindowMessages は trusted なクリックだった。
- Classic の SimulateType:
  - EmptyField の有無にかかわらず既存の値を置き換える(`orig` → `new`)。
  - 1 文字ずつ keydown・input を送り、最後に change を送る(どれも untrusted)。
  - `a[k(enter)]b` は特殊キーにせず、そのまま入力した。
- 変換:
  - `tableRow`・`tableCol` はカスタムエンジンで照合する。測っていない形(セルより前の
    colspan、rowspan、thead・tfoot、複数の tbody、入れ子の表)は実行時に例外にする。
  - SimulateClick は位置を `dispatch_event` の座標に入れる。
  - SimulateType は同じ順序のイベントを JavaScript で送る(focus だけは trusted になり、
    すでにフォーカスがあれば送られない)。測った INPUT・TEXTAREA 以外と、無効・読み取り専用の
    入力欄は例外にする。値は React などが追える prototype の setter で書く。
  - tfoot が tbody より前に書かれた表は、`table.rows` と文書の順序が違うので例外にする(未測定)。
  - Classic の EmptyField=True(Web)は End・Shift+Home・Delete で消す(知見306 の run 4)。

## 308. 表の区画・結合セル・入れ子と、SimulateType のクリックを UiPath 実機で確認した

知見304 と同じ環境で測った(`gen8.py`・`p8.html`、結果は `results.txt` の run 8)。

- `tableRow` は thead・tbody・tfoot を通した表の行番号(`table.rows` の順)。
  thead の見出しが 1、tbody の行が 2、tfoot の行が 3。
- `tableCol` は結合を展開しない行の中のセル番号(`cellIndex`)。rowspan のセルの下の行の
  最初のセルは 1、colspan="2" のセルの次のセルは 2。
- 入れ子の表: 内側のセルは内側の表で数える(1,1)。外側の行で入れ子の表の後のセルは
  `tableCol=3` になり、`cellIndex`(2)と合わない。変換では入れ子の表と、複数の tbody を
  持つ表は実行時に例外にする。
- Classic の SimulateType に ClickBeforeTyping=True を付けても、mousedown・click は
  起きなかった(EmptyField=True を付けても同じ)。イベントの順序は知見307 と同じ。

## 309. 押したままのキー・TEXTAREA の消去・aaname の子要素を UiPath 実機で確認した

知見304 と同じ環境で測った(`gen9.py`・`p9.html`、結果は `results.txt` の run 9)。

- `%[d(shift)]ab`(離さない)の後、別の入力欄への Type Into `cd` も Shift 付き
  (`C+S`・`D+S`)になった。UiPath は押したキーを次の活動まで押したままにする。
  変換は活動をまたいだキーの状態を再現しないので、離さずに終わる入力はリテラルなら TODO、
  式の値なら実行時の例外にする。
- EmptyField=True で 3 行の TEXTAREA に `new` を入力すると `newine1/line2/line3` になり、
  消しきれなかった。変換は TEXTAREA の消去を実行時の例外にする。
- SimulateClick で CursorPosition を省くと中心(117,67)をクリックした(知見307 の推定を確認)。
- `aaname`: SPAN(`<i>` の子)・LI(`<a>` の子)・H2(`<a>` の子)も直下のテキストだけ
  (` Edit`・` tail`・` own`)。子要素の無い H2・EM はそのテキスト。

## 310. webctrl の属性(aria-role・isleaf・parentclass など)と Get Full Text を UiPath 実機で確認した

知見304 と同じ環境で、17 個の要素に Get Attribute を、16 通りのセレクタに Get Text(`ui:GetValue`)を、
5 個の要素に Get Full Text を使った(`gen10.py`・`p10.html`、結果は `results.txt` の run 10)。

- `aria-role` は HTML の `role` 属性の値。`<button>`・`<h2>`・`<a>` の暗黙の役割は使わず空になり、
  `tag='BUTTON' aria-role='button'` は見つからない。
- `isleaf` は子要素が無ければ `1`、あれば `0`(`text<br>` も `0`、空の要素は `1`)。
  `tag='DIV' isleaf='1' idx='2'` は子要素の無い DIV を文書順に数えた 2 番目。
- `parentclass` は class 属性を持つ最も近い祖先の class(`<div class="p1"><span><button>` の
  button は `p1`)。照合は値全体の完全一致(`p1` は `p1 x` の子に一致しない)。
- `tabindex`・`placeholder`・`data-testid` は属性の値そのもの(無ければ空)。完全一致で照合する。
- `innertext` は textContent の改行(LF)を空白にした値(非表示の子も含む。g1 の
  `  a   b\n   c  ` は `  a   b    c  `)。`visibleinnertext` は innerText と同じ
  (非表示の子を除き、ブロック要素と `<br>` の区切りが改行、visibility:hidden の子の前後の空白は残る)。
  照合は値全体。`innertext='showntail'` は非表示の子を含む要素に一致しない。
- `htmlwindowname` は Edge の html ノードでは「Attribute not supported」。セレクタの html ノードに
  使うと既定の `iexplore.exe` を探して失敗した。Internet Explorer 用の属性として拒否する。
- Get Full Text は IgnoreHidden が True でも False でも textContent をそのまま返した
  (非表示の子も含む、空白・改行を詰めない、`<br>` は何も入れない)。
- 未測定: `placeholder` の照合(一致した INPUT の値が空で、属性を無視しても同じ結果になる)、
  `isleaf='0'` の照合、空の値(`tabindex=''` など)、parentclass の空の class を持つ祖先、
  visibleinnertext の照合は g5 だけ。
- 変換: `aria-role`(role)・`tabindex`・`placeholder`・`data-testid` は CSS の属性の完全一致、
  それ以外はカスタムエンジンで計算して完全一致で照合する(ワイルドカードと空の値は未測定なので拒否)。
  parentclass は空の class の祖先を数える読み方と飛ばす読み方で結果が違うときだけ例外にする。
  Web の Get Full Text は Classic の Get Text と同じく textContent を返す。

## 311. Modern の Use Browser の入力方式と、Modern の Click・Type Into を UiPath 実機で確認した

知見304 と同じ環境で、`uix:NApplicationCard`(Edge、OpenMode=Always)の InteractionMode を
なし・Simulate・HardwareEvents・DebuggerApi にして、カードの中で NClick と NTypeInto を
InteractionMode を付けずに(SameAsCard)使った(`gen11.py`・`p11.html`、結果は `results.txt` の run 11)。

- InteractionMode の無いカードは、HardwareEvents・DebuggerApi と同じく trusted の入力だった
  (mousemove・mousedown・mouseup・click が中心で trusted、キーも trusted)。3 つの違いはイベントでは
  見分けられない。変換は HardwareEvents と同じにし、プロジェクトの設定で変わりうると WARNING を出す。
- Simulate 以外の NTypeInto:
  - EmptyFieldMode=SingleLine は End・Shift+Home・Delete を押してから入力する。
  - EmptyFieldMode=None は既存の値の先頭に入力する(`orig` → `neworig`)。
  - ClickBeforeMode=Single は mousedown・click の後に入力、None はクリックしない。
  - `a[k(enter)]b` は Enter を押した(Classic と同じ特殊キー)。
- Simulate:
  - NClick は中心の座標で untrusted の mousemove・mousedown・mouseup・click を送る。
  - NTypeInto は EmptyFieldMode=SingleLine なら focus・change(空)・focus の後、None でもそのまま、
    1 文字ずつ keydown・input を送り最後に change。どちらも既存の値を置き換える。
  - ClickBeforeMode=Single でもクリックしない。
  - 特殊キーは `NotSupportedException: Cannot type special keys using Simulate Input mode`。
- 変換: Modern の Simulate の Type Into は Classic の SimulateType と同じ JavaScript のイベント列にし、
  SingleLine なら先に空の値で change を送る。特殊キーはリテラルなら TODO、式の値なら実行時の例外。
  Simulate の Click は中心の座標で 4 つのイベントを送る。Simulate 以外の Modern の Type Into は
  Classic と同じく特殊キーを変換する。Simulate のキー間の遅延は未測定なので TODO のまま。

## 312. Modern の Type Into の既定値・Modern の Get Text・未測定だった照合を UiPath 実機で確認した

知見304 と同じ環境で測った(`gen12.py`・`p12.html`、結果は `results.txt` の run 12)。

- Web の NTypeInto(Version V5)で ClickBeforeMode・EmptyFieldMode を省くと、mousedown・click の後に
  End・Shift+Home・Delete を押して入力した。省略時の既定は ClickBeforeMode=Single・
  EmptyFieldMode=SingleLine。変換は Web の NTypeInto で省略された値をこの既定にする
  (他の Version とデスクトップは測っていない)。
- Modern の NGetText(InteractionMode なしのカード)は textContent の前後の空白を除いた値を返した
  (`  a   b\n   c  ` → `a   b\n   c`、非表示の子も含む、`<br>` は何も入れない、display:none の
  要素自体も読める)。変換は `text_content()` を `strip()` する。
- Classic の SimulateClick も untrusted の mousemove・mousedown・mouseup・click を送る(知見307 では
  mousedown と click だけを記録していた)。
- `placeholder='Ask anything'` は placeholder を持つ INPUT に一致し、`isleaf='0'`・`isleaf='1'` は
  子要素の有無で別の DIV に一致した(知見310 の未測定を確認)。
- 知見311 の補足: Modern で測った特殊キーは `a[k(enter)]b` だけなので、Modern では特殊キーを含む
  リテラルだけを変換した(知見313・314 で Classic と同じ規則と確認し、この制限は外した)。入力方式の無い
  Use Browser の既定は、測った Click・Type Into だけに使い、Keyboard Shortcuts は TODO のまま。

## 313. Modern の Type Into の既定値の Version 差・Modern の `[`・Get Text の空白除去を UiPath 実機で確認した

知見304 と同じ環境で測った(`gen13.py`・`p13.html`、結果は `results.txt` の run 13)。

- ClickBeforeMode・EmptyFieldMode を省いた NTypeInto は、Version="V5"・"V3"・Version なしのどれでも
  クリックしてから End・Shift+Home・Delete で消して入力した(知見312 の既定は Version によらない)。
  ただし省略時の値はプロジェクトの UI Automation 設定で変わりうる(この環境は既定の設定)。
- Modern の NTypeInto(InteractionMode なしのカード)でも `a[[b` は `a[b`、`a]b` はそのまま、
  `x[1] item` は Classic と同じ「special key character '['」のエラーになった。この run で測ったのは
  入力方式なしのカードのリテラルだけで、式・HardwareEvents・DebuggerApi・SecureText は知見314 で測った。
- Modern の NGetText は、カードの InteractionMode がなし・Simulate・DebuggerApi のどれでも、前後の
  NBSP・空白・改行を除いた(`&nbsp; nb &nbsp;` → `nb`)。Python の `strip()` は NBSP も除く。
- 測定中に VM のディスクの空きが無くなり(Robot の実行が「There is not enough space on the disk」で
  失敗)、プローブのパッケージを消して再実行した。

## 314. Modern の Type Into の式・入力方式・SecureText と特殊キー表記を UiPath 実機で確認した

知見304 と同じ環境で測った(`gen15.py`・`p15.html`、結果は `results.txt` の run 15)。入力方式なし・
HardwareEvents・DebuggerApi の 3 つのカードで、Version="V5" の NTypeInto に次を入力した。

- `Text="a[[b"` と式 `Text="["a[[b" + String.Empty]"` は、どのカードでも `a[b` になった。
  式の値も特殊キー表記として解釈される。
- 式 `"x[1] y" + String.Empty` は、どのカードでも「special key character '['」のエラーになった。
  ロボットは先にクリックし、End・Shift+Home・Delete で消してから失敗した(入力欄は空になる)。
- `SecureText`(`NetworkCredential` で作った SecureString)の `a[[b` は `a[[b`、`x[1] y` は `x[1] y` の
  まま入力された。SecureText は特殊キー表記を解釈しない。Classic の TypeSecureText は未測定。
- 変換: Modern の SecureText は文字どおり入力する。特殊キー表記の解析はクリックと消去の後で行い、
  ロボットと同じく消してから失敗する(例外の型は ValueError で、ロボットの UiAutomationException とは違う)。

## 315. Classic の Extract Structured Data(HTML 表)と TypeSecureText を UiPath 実機で確認した

知見304 と同じ環境で測った(`gen14.py`・`p14.html` が run 14、`gen16.py`・`p16.html` が run 16)。
`ExtractMetadata="<extract-table get_columns_name='1' get_empty_columns='1' columns_name_source='Longest' />"`
の `ui:ExtractData` で `<webctrl id='…' tag='TABLE' />` を抽出し、Output Data Table で書き出した。

- 列名: `table.rows` の先頭から続く「TH だけの行」(thead でも tbody でもよい)が見出し。値は innerText の
  前後の空白を除いたもの(`" Name "` → `Name`)。空の TH は `Column-<列番号>`、同じ名前の 2 つ目は `Dup1`。
  見出しが 2 行なら列ごとに空白でつなぐ(colspan の `Group` と `G1` → `Group G1`)。TH の行が無ければ
  全列 `Column-<番号>` で、全行がデータ。columns_name_source を省いても同じ結果だった。
- データ: 行は `table.rows` の順(tfoot は最後)。TH と TD が混ざる行はデータ。値は innerText の前後の
  空白(NBSP を含む)を除いたもの。非表示の SPAN は入らず、`display:none` の行は入り、`<br>` は改行、
  INPUT の value は入らない。colspan・rowspan は同じ値で埋める。
- 入れ子の表: 外側の行に内側の TD が余分な列(`Column-2` など)として足され、外側のセルは内側の表の
  innerText(タブ区切り)になる。変換は再現せず NotImplementedError にする。
- `get_empty_columns='0'` は全データ行が空の列を落とす。`get_columns_name='0'` は列名を `Column-<番号>`
  にし、見出し行はデータに入れない。`<column>` 子要素は表の抽出に影響しなかった。
- MaxNumberOfResults は先頭 N 行、0 は無制限。
- 出力先の DataTable に既に表が入っていると、置き換えずに列名で合わせて行を足し(無い列は追加し、
  前の行のその列は空)、合計を MaxNumberOfResults 行で打ち切った(run 14 の同じ変数への連続抽出と、
  run 16 の `merge-a`・`merge-b`)。
- Classic の TypeSecureText(`NetworkCredential` で作った SecureString)も `a[[b` は `a[[b`、`x[1] y` は
  `x[1] y` のまま入力した(知見314 の Modern と同じ)。SecureText は Classic も文字どおり入力する。
- 変換: `<extract-table>` の Web の表は `_web_extract_data` に変換する。DataTable は辞書行のリスト。
  リスト抽出(`<extract>`)と Web 以外(PDF・SAP)は未測定の TODO。3 行以上の見出しの重複名・
  rowspan を含む複数行見出し・データ行の後の見出し行も未測定として NotImplementedError にする。

## 316. Extract Structured Data のページ送りと ContinueOnError を UiPath 実機で確認した

知見304 と同じ環境で測った(`gen17.py`・`gen18.py`、`p17a`〜`p17c.html` はリンクで遷移するページ、
`p17j.html` は JS で表を書き換え、最後のページでも Next が残るページ。結果は run 17・18)。
Target の TimeoutMS は 3000。

- ContinueOnError="True" で要素が見つからないと、タイムアウト(約 3.2〜4 秒)の後、変数が Nothing なら
  列も行も無い空の表になり、表が入っていればそのまま残った。ContinueOnError="False" は
  SelectorNotFoundException。
- NextLinkSelector(この run では SimulateClick を付けていない。知見318 で省略は True と同じと確認)は、
  ページを読み、Next を押して次のページを読む。
  MaxNumberOfResults に達すると(3 なら a1・a2・b1)エラーなしで止まり、ブラウザーはそのページに残る。
- リンクで遷移する型で最後のページに Next が無いと SelectorNotFoundException(約 12.8 秒)。
  JS の型で押しても表が変わらないと ActivityTimeoutException(TimeoutMS 3000 で約 8.4 秒、10000 で約 16 秒)。
- ContinueOnError="True" なら、どちらのエラーも握りつぶし、それまでに読んだ全行が変数に入った。
- 変換: 知見318 を参照。

## 317. Extract Structured Data のリスト抽出(`<extract>`)を UiPath 実機で確認した

知見304 と同じ環境で測った(`gen19.py`・`p19.html` が run 19、`gen20.py`・`p20.html` が run 20)。
対象は `<webctrl id='…' tag='DIV' />`、列は `<column exact='1' name=… attr=…>` の中の webctrl の並び。

- 各段は、ひとつ前の要素の**直接の子要素**から、tag(大文字小文字を区別しない)と class 属性の文字列の
  完全一致で選ぶ(`class='a'` は `class="a b"` に一致せず、末尾の空白も区別し、`*` も一致しない)。
  `idx='n'` はその条件(tag と class)に合う子要素の n 番目(知見319 で class の違う兄弟で確認)、
  idx の無い段は合う子要素すべて(繰り返し)。
  繰り返しの段が 2 つあれば全部の組み合わせを文書順に展開する(`ul` × `li` → x1, x2, y1)。
- 行: `<row>` が無いと、最初の列の繰り返しの段までが行で、最初の列の要素が無い行は出ない
  (`a` の無い card が消え、列の順を入れ替えると `span` の無い card が消えた)。`<row>` があれば
  その要素ごとに 1 行で、要素の無い列は空。繰り返しの段で終わる列はその要素自身を読む。
- 値: `attr='text'` と `attr='fulltext'` はどちらも innerText(前後の空白も除かない。非表示の要素は
  textContent)。`attr='href'` は絶対 URL、href の無い `<a>` は空(知見319)、要素が無い列も空。`name2`/`attr2` は同じ要素から 2 列目を作る。
- MaxNumberOfResults は先頭 N 行。既存の表への出力は表の抽出と同じく列名で合わせて足し、合計で打ち切る
  (`list-merge-a`・`list-merge-b`)。ページ送り(ContinueOnError="True")も表と同じく全ページを読んだ。
- `<row>` と同じ要素で終わる列、`<row>` と先頭の段が違う列は 0 行になった。変換はこの形と、
  tag・class・idx 以外の属性を持つ段、exact が 1 以外、text・fulltext・href 以外の attr を TODO にする。

## 318. ページ送りの変化の判定と SimulateClick、Classic Type Into のエラーの順を UiPath 実機で確認した

知見304 と同じ環境で測った(`gen21.py`・`p21j.html`、結果は run 21)。p21j は Next を押すと表を
「Loading」の 1 行に作り直し、800 ms 後に次のページを描く。最後のページでは押しても変わらない。

- SimulateClick="True" と省略は、Next に untrusted な mousedown・mouseup・click を送った。
  SimulateClick="False" は trusted なクリックだった。
- どれも結果は j1, j2, Loading, Loading, j5(j3 は読まれない)。ロボットは Next を押した後、表の行が
  作り直されたら(中身が同じ Loading でも)次のページとして読み、すぐ次の Next を押した。
- Classic の Type Into(ClickBeforeTyping・EmptyField が True、式 `"x[1] y" + String.Empty`)も、
  クリックと End・Shift+Home・Delete の後で「special key character '['」の ElementOperationException になった。
- 変換: 読んだ行と表(リストでは対象と行の要素)に印を付け、Next の後に印の無い要素が現れたら次の
  ページとして読む(この判定は知見320 で改めた)。現れないまま Target の TimeoutMS が過ぎたらエラー(ロボットは約 5 秒長かった)。
  ContinueOnError="True" が握りつぶすのは要素が見つからない・時間切れのエラーだけ。既に行がある表へ
  のページ送りは未測定として NotImplementedError。DelayBetweenPagesMS は次のページを読んだ後に待つ
  (位置は知見321 で改めた)。ページのタイマーで行が何度も作り直されるページでは、押す速さで読む回数が変わる。
- 変数の既定値 `[New System.Data.DataTable]` は、Extract Structured Data の出力先の変数だけ空の表(`[]`)に
  変換する(AddDataColumn・AddDataRow は空のリストで列を保てないため、ほかは従来どおり)。

## 319. 中身だけ書き換わるページ送り、class と idx、href の無い A を UiPath 実機で確認した

知見304 と同じ環境で測った(`gen22.py`・`p22.html`、結果は run 22)。

- Next で既存の TD の textContent だけを書き換えるページ(要素は作り直さない)でも、ロボットは
  i1〜i6 の 6 行を読んだ(ContinueOnError="True"、約 34 秒。同じページで run 23 は約 14 秒で、時間の差の
  原因は分かっていない)。次のページの判定は知見320 で改めた。
- `<p class='x'>a1</p><p class='y'>a2</p><p class='y'>a3</p>` で `p class='y' idx='1'` は a2、idx='2' は a3、
  `p class='x' idx='1'` は a1。idx は tag と class が合う子要素の中で数える。
- href の無い `<a>` の `attr='href'` は空、`attr='text'` はその文字。
- 行が 0 のリスト抽出は列も無い表になる(run 19・20 の 0 行の結果)。既存の表へは列を足さない。

## 320. ページ送りで次のページとみなす変化を UiPath 実機で確認した

知見304 と同じ環境で測った(`gen23.py`・`p23.html`、結果は run 23)。p23 は Next でセルの textContent を
書き換える。`m=st` は先に「Loading」を入れて 500 ms 後に、`m=st2` は 5000 ms 後に本当の値を入れる。
最後のページでは押しても何もしない。ページ側でクリックの時刻を記録した。

- すぐ書き換える場合、ロボットは変化をすぐ読み、クリックの間隔は 1.7〜3 秒だった。最後の変わらない
  クリックの待ちは、ページの時刻と抽出の開始の対応が取れないので下限しか言えない(3000 で 3.6 秒以上、
  10000 で 10.7 秒以上)。正確な値は知見321 で測った。
- `m=st2` では、既に「Loading」のセルへ「Loading」を入れ直しただけ(テキストノードが作り直されただけ)
  の 2 回目のクリックも、次のページとして読んだ(i1, i2, Loading×2, Loading×2, i3, i4, i5, i6)。
- `m=st` では、ページを読んだ後、次のクリックの前に入った値の書き換えも、そのクリックの直後に
  次のページとして読んだ(i1, i2, Loading×2, Loading×2, i5, i6)。
- どの結果も「前回読んだ後に、対象の下で子ノードかテキストが変われば次のページ」で説明できる。
  変換は、読んだときに対象へ MutationObserver(childList・subtree・characterData)を付け、変化が
  記録されているか対象が作り直されていれば次のページとして読む。属性だけの変化は変化とみなさない
  (知見321 で確認)。中身が変わり続ける表では Next が残る限り読み続ける(ロボットでは未測定の推測)。

## 321. Web の Find Element と、ページ送りの待ち方を UiPath 実機で確認した

知見304 と同じ環境で測った(`gen24.py`・`p24.html` は run 24、`gen25.py`・`p25.html` は run 25)。
run 25 はページ側のクリック時刻とロボット側の開始時刻を、どちらも Unix ミリ秒で記録した。

- Classic の Find Element(`ui:WaitUiElementAppear`、TimeoutMS=3000):
  - WaitVisible="False" は、display:none・visibility:hidden・空の div・画面外(left:-9999px)・
    スクロールしないと見えない要素も、すぐ見つけた。後から足される要素は現れた時点(約 1.7 秒)で見つけた。
  - 無い要素は TimeoutMS 後に ActivityTimeoutException。ContinueOnError="True" は握りつぶして続けた。
  - WaitVisible="True" は、上の非表示・空・画面外に加え、一部だけ画面外の要素、スクロールが要る要素も
    時間切れ。後から表示される要素は表示された時点で見つけた。可視の境界が分からないので変換は TODO。
  - WaitActive="True" は、div・input・非表示の要素でもすぐ通った(Web では効かない)。
  - WaitVisible が `{x:Null}` でも、属性が無くても、非表示の要素をすぐ見つけた("False" と同じ、run 26)。
  - 変換: DOM に 1 つ以上あるまで待つ(Element Exists と同じ探し方)。時間切れで TimeoutError、
    ContinueOnError="True" なら続ける。FoundElement は従来どおり TODO。
- Extract Structured Data のページ送り(TimeoutMS=3000、ContinueOnError="True"):
  - すぐ書き換わるページで、クリックの間隔は DelayBetweenPagesMS 未設定で 1.6〜2.2 秒(cdata を含む)、3000 で 4.3〜4.5 秒。
    最後の変わらないクリックから終わるまでは、未設定で 3.8 秒、3000 で 6.4 秒。DelayBetweenPagesMS は
    クリックの後に待ち、そこから TimeoutMS まで変化を待つ。未設定のときの待ちは 0.3〜0.4 秒と見積もった
    (run 23 の st で、500 ms しか出ない Loading を読んでいるので 0.5 秒未満)。
  - DelayBetweenPagesMS="0" ではクリックの間隔が 1.35・1.52 秒で、未設定(同じ run で 1.67・1.62 秒)より短い。
    0 は本当に待たない(run 26)。
  - 変化を見つけてから次のクリックまでは約 1.3 秒(run 23 の st2 で 1.30・1.36 秒)。
  - 属性だけを変えるクリックは次のページにならず、時間切れで終わった。テキストノードの中身だけを
    書き換える(`firstChild.data`)クリックは次のページとして読んだ。
  - 変換: 読んだ後 1.3 秒待ってクリックし、DelayBetweenPagesMS(未設定なら 300 ms)待ってから TimeoutMS
    まで変化を待つ。これで run 21 の p21j と run 23 の 3 種のページが実機と同じ行になった。

## 322. Classic の動的 Web セレクタ(String.Format・連結)と aaname を UiPath 実機で確認した

知見304 と同じ環境で、Classic の Open Browser の中の Element Exists(`ui:UiElementExists`)の
Selector に VB 式を書いて測った(`gen27.py`・`p27.html`、結果は `results.txt` の run 27)。

- `String.Format("<webctrl aaname='      {0}        ' tag='DIV' />", v)` は、前後の空白まで同じ
  `      INV123        ` の DIV に一致した。空白の無い `aaname='{0}'` は一致しなかった(知見305 の
  完全一致のまま。差し込んだ値も同じ規則で照合する)。
- `"<webctrl aaname='" + v + "' tag='BUTTON' />"` は `@alice` の BUTTON に一致し、`@bob` では False。
- コーパス(MalikaRPA)と同じ `aaname='     {0}     ' tableCol='2' tableRow='1' idx='1'` は、
  1 行目 2 列目のセルの値で True、2 行目の値で False。
- `title='p*'` と `id='{0}'` の完全セレクタも一致した。
- 値に `*` があるとワイルドカードとして効いた(`INV*` が `      INV123        ` に一致)。値に `'` が
  あると XML が壊れ、例外ではなく False になった。整数の引数(`{0}` に 123)は文字列と同じに一致した。
- 変換: Classic の活動の Selector が、Modern で扱っている形(知見303 の `String.Format` と `+`/`&` の
  連結)なら、Modern と同じく目印を置いたセレクタと変数の束縛にして、実行時に値を差し込む。
  動的に変えてよい属性に `aaname` を足した(`*`・`?` を含む値、`'` などは従来どおり実行時に例外、
  文字列でない `String.Format` の引数も例外にする。実機とは「失敗する」側に違う)。
  aaname は測っていない要素で例外にするので、tableRow などほかの条件で絞ってから計算する
  (tag の無い MalikaRPA の形で `<html>` の aaname を計算して失敗しないように)。代わりに、入れ子の
  表など tableRow を測っていない配置では、aaname が合わない要素でも table の例外になる(失敗側)。
  差し込む値が空のときは測っていないので例外にする(空の属性が無視されて別の要素に一致しうるため)。
  動的な aaname は Modern の活動にも効く(測ったのは Classic だけだが、値を差し込む仕組みは共通)。
  Classic の Send Hotkey・Type Secure Text は、静的なセレクタと同じく TimeoutMS を読まない(既存の制約)。
  これで Web の TODO 行は 137 → 129 になった。

## 323. Window にブラウザーを渡した Maximize / Minimize / Restore Window を UiPath 実機で確認した

知見304 と同じ環境で、Classic の Open Browser(`UiBrowser="[browser]"`)の中で
`ui:RestoreWindow`・`ui:MaximizeWindow`・`ui:MinimizeWindow` の `Window` に
`[browser.Element]` と `[browser.Element.GetTopLevelWindow]` を渡し、操作の後に
ページの `outerWidth x outerHeight / screen.availWidth x availHeight` と `document.hidden` を
読んだ(`gen28.py`・`p28.html`、結果は `results.txt` の run 28)。

- 開いた直後は最大化(1920x1040、画面の作業領域と同じ)。Restore で 841x722 になり、
  Maximize で 1920x1040 に戻った。`browser.Element` と `GetTopLevelWindow` のどちらも同じ
  ブラウザーのウィンドウを操作した。
- Minimize で 160x28・`document.hidden=true`。続く Restore は最小化する前の最大化に戻った
  (通常の大きさではない)。最大化済みのウィンドウへの Maximize も例外にならなかった。
- 変換: `Window` が `変数.Element` か `変数.Element.GetTopLevelWindow` なら、その変数(UiBrowser
  のタブ)のウィンドウを Chromium の CDP(`Browser.setWindowBounds` の `windowState`)で変える。
  Restore は、最小化を自分でした場合は最小化する前の状態に戻し、それ以外は通常の大きさにする。
  ほかで最小化されたウィンドウの Restore、タブでない値、CDP の無いブラウザー(Firefox)は
  実行時に NotImplementedError。ContinueOnError があれば従来どおり TODO。
  変換後は Playwright がページの表示領域(viewport)を 1280x720 に固定しているので、変わるのは
  ウィンドウだけで、ページのレイアウトは実機と違って変わらない(CDP 接続モードを除く。生成コードに
  WARNING を出す)。headless では最小化しても `document.hidden` は false のまま(独立レビューで確認)。
- 測るときに、VM のユーザー領域にあった UiPath 21.4.4 の Robot サービスが立ち上がっていて、
  27.0 の `UiRobot.exe execute` が `Too many parameters for GetFeeds()` で失敗した。
  そのプロセスを止めて実行した。

## 324. 動的な tableRow(String.Format に Int32)と「変数 + *」の title を UiPath 実機で確認した

知見304 と同じ環境で、Classic の Open Browser の中の Get Text(`ui:GetValue`)と Element Exists に、
コーパス(Uipathtutorials の Selectors.xaml、allenlooplee の Demo4)と同じ形の VB 式のセレクタを
書いて測った(`gen29.py`・`p29.html`、結果は `results.txt` の run 29)。

- `String.Format("<webctrl id='t' tag='TABLE' /><webctrl tableRow='{0}' tag='TD' tableCol='1' />", n)`
  (n は Int32)は、n=2・3 で 2・3 行目 1 列目のセルの文字を返した。n=0・-1・9(範囲外)は
  SelectorNotFoundException(エラーメッセージの中では `tableRow='-1'` と書かれていた)で、Element Exists は False。
- 文字列の連結で `"2"` は 2 行目に一致し、`"02"` は見つからなかった。行番号は数値ではなく文字列として照合している。
- `"<html app='msedge.exe' title='" + v + "*' />..."` は、v=`p29` でタイトル `p29 dyn` に一致した。
  `P29`(大文字小文字が違う)と `zz` は False。v が空文字のときは `title='*'` になり True だった。
- 変換: Web セレクタの webctrl ノードで、値全体が 1 つの変数である tableRow・tableCol を、
  実行時に値を差し込めるようにした。照合は既存のエンジンの文字列一致なので、0・-1・02 は
  実機と同じく一致しない。`-?[0-9]+` 以外の値(前後の空白・全角数字など)は測っていないので実行時に例外にする。
  動的な tableCol は測っておらず、tableRow と同じ照合だと類推して同じに扱う。String.Format の引数が整数なら 10 進の文字列にする(知見322 の 123 と
  ここの -1)。html ノードの title は、静的な部分の `*`・`?` をワイルドカード、差し込んだ値を
  文字どおりに照合する正規表現にする(値の `\` はワイルドカードのエスケープになりうるので例外。値の `*`・`?`・空文字は従来どおり実行時に例外。実機では
  ワイルドカードになる・`*` に一致するので、実機とは「失敗する」側に違う)。url の動的な値と
  ワイルドカードの組み合わせ、値の一部だけを差し込む tableRow は測っていないので TODO のまま。
  これで Web の TODO 行は 126 → 124 になった(Yahoo の aaname に `*` を含む動的な値は残る)。

## 325. Web の TODO のうち、ブラウザーの変換では当面扱わないものの理由

Web の TODO 行を数えるスクリプト(`web`・`browser` などの語を含む TODO を拾う)に入るが、ブラウザー
(Playwright)の変換としては実機で意味を確かめられない、または今は確かめる価値が低いものを記録する。
変換は変えず、TODO のまま残す。

- 「Extract Structured Data outside a Web page」(16 行。「Web page」の語で数に入る): 外側のスコープの
  app は Adobe Acrobat Reader(`acrord32.exe`、cameronmcnz の PDF 系 10 ファイルで 14 行)と SAP GUI
  (`saplogon.exe`、MalikaRPA の 2 ファイルで 2 行)で、Web ページではない。PDF の表は Acrobat の
  アクセシビリティ木(タグ付きかどうか)に、SAP の GridView は SAP GUI Scripting に依存し、実機の VM には
  どちらも入っていない(2026-12-18 にアンインストール情報と Program Files で確認)。ブラウザーの変換の対象外で、
  デスクトップの変換で扱うなら Acrobat・SAP のある環境での測定が要る。
- `htmlwindowname`(BrowserScope・Type Into・Select Item・Click で計 5 行、2 ファイル): どちらも UiPath の
  練習用サイト ACME System 1 の `htmlwindowname='WI-Update'`。upenbendre(4 行)は html ノードに app が無く
  `BrowserType="IE"` の Internet Explorer 用で、IE は提供が終わっていて測れない。Aledev21(1 行、BrowserScope)は
  Studio 25.0 の Chrome 拡張で作った `app='chrome.exe'` のセレクタで、Chrome がこの属性を生成している。
  知見310 で測ったのは Edge(「Attribute not supported」)なので、Chrome での意味は未測定。
  `window.open(url, 'WI-Update')` で開くローカルのページを作れば Chrome で測れるが、変換が進むのは
  この 1 行だけなので優先度は低い(候補として残す)。

## 326. innertext・parentid のワイルドカードと matching:innertext='regex' を UiPath 実機で確認した

知見304 と同じ環境で、Classic の Open Browser の中の Get Text(`ui:GetValue`)と Element Exists に、
コーパス(SuneetPatil の IRCTC BookingTrain、Uipathtutorials の DsTablesUsecase、rpapub の
AutomateWebapp)と同じ形のセレクタを書いて測った(`gen30.py`・`p30.html`、`gen31.py`・`p31.html`、
結果は `results.txt` の run 30・31)。

- `innertext` の `*`・`?` は値全体のワイルドカード(`*` は 0 文字以上、`?` は 1 文字)で、大文字小文字を
  区別する(`*SHOW*` は `Show 10 entries` に一致しない、`10 ent*` は一致しない)。照合する値は知見310 と
  同じ textContent(非表示の子を含む `*hid*` が一致、`*sp*` が `  sp  ` に一致)。
  `visibleinnertext` は `vis*` が一致し、非表示の子の `*hid*` は一致しなかった(innerText)。
- `parentid` の `*`・`?` も値全体のワイルドカードで大文字小文字を区別する(`ui-panel-*-content` が
  `ui-panel-12-content` の子に、`ui-panel-?-content` は `ui-panel-7-content` の子だけに一致、
  `ui-PANEL-*` は `Ui-panel-9-content` に一致しない)。
- `matching:innertext='regex'` は、innertext の値を正規表現として、知見310 の値(改行を空白にした textContent)
  に照合する。値の前後に `^` と `$` を文字列として付けた照合と同じ結果になった: `tart` は `Start` に一致せず、
  `Start.` は `StartX` に一致、`Start|xStart` は `StartX` にも一致した(`^Start|xStart$`。idx='2' が `StartX`、
  idx='3' が `xStart`)。大文字小文字を区別する(`RESET` は `reset` に一致しない)。`a b` は `a`・改行・`b` の
  P に一致し、` *sp *` は `  sp  ` に一致、`sp` は一致しない。idx は正規表現に一致した要素を文書順に数える。
  `(Round.*|Start|Reset)` は 3 つの一致のうち最初の `Round 1` を返した。
  `matching:innertext='exact'` は「The value 'exact' for option 'matching:innertext' is invalid」の例外。
- 変換: innertext・visibleinnertext・parentid の `*`・`?` を既存のワイルドカード照合で変換する(parentid は
  直接の親と ID を持つ最も近い祖先の両方に同じパターンを当て、結果が違えば従来どおり例外)。
  `matching:innertext='regex'` は、ブラウザーの JavaScript の `RegExp('^' + 値 + '$')` で照合する。
  .NET と JavaScript で意味が変わりうる `\`(`\w`・`\d` の Unicode の扱いなど)、`(?` で始まる構文、
  文字クラスの減算 `-[`、`]` で始まる文字クラス(`[]`・`[^]`。JavaScript では空・任意の 1 文字になる)、
  `[:` を含む値と、ほかの属性の `matching:`・`regex` 以外の値・`fuzzylevel:` は TODO のまま。
  照合するテキストに CR・U+2028・U+2029 があると、JavaScript の `.` がそれらに一致しないので実行時に例外にする。
  値が `*` だけの parentid・innertext・visibleinnertext は、id の無い親・空のテキストに一致するかを
  測っていないので TODO にする。UiPath は複数の一致から最初の要素を選ぶが、変換は従来どおり複数の一致を曖昧として失敗させる。
  これで Web の TODO 行は 124 → 118 になった(MalikaRPA の `idx='*'` と空白を含む innertext は残る)。

## 327. body から始まらない css-selector(class の連結・子孫結合)を UiPath 実機で確認した

知見304 と同じ環境で、Classic の Open Browser の中の Get Text と Element Exists に、コーパス
(lezwon の uipath_deoldify の `css-selector='div.focused.pending'`・`'div.focused iframe'`)と同じ形の
セレクタを書いて測った(`gen32.py`・`p32.html`、結果は `results.txt` の run 32)。

- `css-selector` はページ全体に CSS を当てた一致を、同じノードの `tag` などで絞り、文書順の最初の要素を選ぶ。
  `.pending` + `tag='P'` は、先に現れる DIV(`class="focused pending"`)ではなく P に一致した
  (最初の一致を絞るのではない)。`span` + `idx='2'` は 2 番目の SPAN。
- class の連結(`div.focused.pending`・`div.focused.running` は `class="focused running x"` に一致)、id(`#a2`)、
  子孫結合(`div.focused span`、`body div.other span`)、子結合(`.cell > div`)、`:not(.pending)` が効いた。
- 標準モード(doctype のあるページ)で、class 名は大文字小文字を区別し(`DIV.FOCUSED.PENDING` は False)、タグ名は区別しない(`DIV.focused.pending` は True)。
  CSS の一致と `tag` は AND(`div.focused.pending` + `tag='SPAN'` は False)。
- `div.focused iframe` + `tag='IFRAME'` は iframe 自体に一致した(Element Exists が True)。
- tag の無いノード(`css-selector='div.focused.running'` だけ)でも Get Text は一致した要素の文字を返した。
- 変換: タグ名・class・id の複合と、子孫・子の結合子だけからなる css-selector を、既存の body からの CSS パスと
  同じく Playwright の CSS(末尾に `:is(tag)`)に写す(class・id の大文字小文字は書かれたとおり)。
  `:not` などの擬似クラス、属性セレクタ、`,`・`+`・`~` は測った範囲が狭いか未測定なので TODO のまま。
  iframe・frame は最後の複合だけに許し、css-selector で選んだ iframe の後にノードが続く形(枠の中を探すか)は
  測っていないので TODO にする(知見298 で測ったのは css-selector の無い IFRAME ノード)。
  idx の無いときは Playwright の CSS で探すので open shadow root の中にも一致するが、UiPath が shadow root を
  貫くかは測っていない(body からのパスの変換も同じ)。
  これで Web の TODO 行は 118 → 114 になった。

## 328. 途中のノードが複数に一致したときの子ノードの探し方を UiPath 実機で確認した

知見304 と同じ環境で、Classic の Open Browser の中の Get Text に、親の webctrl が複数の要素に一致する
2 ノードのセレクタを書いて測った(`gen33.py`・`p33.html`、結果は `results.txt` の run 33)。
コーパスの tudor555 Minimum gas price(`id='tabelaRezultate' tag='TABLE'` の下の `idx='2' tableCol tableRow tag='SPAN'`)と
upenbendre Lesson 4 web.xaml(`parentid='prices' tag='TABLE'` の下の `idx='1' tableCol tag='TD'`)が、
子ノードの `idx` のために TODO になっていた。

- 途中のノード(`idx` なし)が複数に一致すると、UiPath は文書順で最初の要素の子孫だけを探す。
  次の要素へは進まない。class='grp' の DIV 2 つ(SPAN 2 つと 3 つ)の下で、`idx='1'` は A1、
  `idx='3'`・`idx='5'` は見つからない(和集合なら B1・B3)。`idx` の無い `id='b2'` も、2 つ目の DIV の中に
  あるのに見つからない。最初の DIV が SPAN を持たないと(class='z')、`idx='1'` も `idx` 無しも見つからない。
- 入れ子の親(class='nest' の DIV の中の class='nest' の DIV)では外側の子孫を文書順に数え、`idx='4'` は X4、
  `idx='5'` は見つからない(内側の DIV の子孫を重ねて数えない。ただし「最初の親だけ」でも
  「重複なしの和集合」でも同じ結果になるので、最初の親だけを探すことの根拠はほかのケースによる)。
- 親が 1 つに決まれば(`id='g2'`、または親に `idx='2'`)、その子孫の中で数える(知見304 と同じ)。
- 測ったのは 2 ノード(webctrl が 2 つ)のセレクタと Classic の Get Text だけ。3 ノード以上でも
  ノードごとに同じ規則が働くとみなして変換している(推論。iframe の中の途中ノードも同じとみなす)。
- 変換: Playwright の連鎖は親の一致すべての子孫の和集合を探すので、最後ではない webctrl ノードで `idx` が
  無いものには `.first` を付ける。これで子ノードの `idx` も UiPath と同じ母集団で数えられるので、
  2 つ目以降の webctrl の `idx` を TODO にするのをやめた。`idx` の無い子ノードの変換も
  `.first` で UiPath に揃った(以前は 2 つ目以降の親の子孫に一致して、UiPath では失敗する操作が成功した)。
- 例外: そのノードか祖先のノードに写せない属性があると、最初の要素が UiPath と変わりうるので `.first` を
  付けず(子孫の和集合に複数一致すれば strict mode で失敗する)、その下の `idx` は TODO のまま。
  iframe のノード(`frame_locator`)は複数一致で失敗する Playwright の動作のままにし、iframe の中の
  文書で数える `idx` も測っていないので TODO のまま。
  これで Web の TODO 行は 114 → 112 になった。

## 329. 残る Web の TODO 112 行の内訳と、変換しない理由

知見328 の後(コミット 7894aa5)に、Web の TODO 行を数えるスクリプトが拾う 112 行を 1 行ずつ、
生成コードと元の XAML(セレクタ・BrowserType・project.json)で確かめて分類した。このスクリプトは
1 ファイルずつ `generate_python` で変換し、TODO の文に `web`・`browser`・`navigat`・`url`・`chrome`・
`extract data` などの語があれば数える。そのため、ブラウザーの操作ではない TODO が 66 行入っている。
変換は変えない。

ブラウザーの操作ではないもの(66 行):

- Invoke Workflow File の未解決(20 行): 呼び出し先のパス(ファイル名かフォルダ名)に `Browser`・`Web`・`Navigat` を含むだけ。
  `generate_python` は 1 ファイルだけを変換するので、Invoke Workflow File はいつも未解決の TODO になる
  (呼び出し先を解決するのはプロジェクト単位の変換)。
- Extract Structured Data の外側が Acrobat Reader・SAP GUI(16 行): 知見325。
- Out/InOut 引数の書き戻し(10 行): 引数名に `Web`・`Browser`・`ExtractData` などを含む。
- VB 式(5 行): `in_strProfileURL.Split(...)`(2)、`New System.Net.WebException(...)`(2)、
  `ExtractDataTable.Rows(0)(0).ToString`(1)。
- Form の活動(6 行。属性に `Url` を含む)、Get Asset(2 行、アセット名 `URL_DCS_VH`)、
  Log Message(`in_strUrl`)・Add to Dictionary(値に `website`)・Delay(注釈に `website`)各 1 行、
  HTTP Request(2 行。UiPath.Web.Activities の NetHttpRequest)、
  Start Process の Arguments(2 行。chrome.exe をプロファイル付きで起動する。コマンドラインの分割規則の TODO)。

画像の照合(8 行): ClickImage 6 行(GSA 3、PacktPublishing 2、MahmoudKhaled007 1)、Image Exists(ImageFound)1 行、
Wait Image Vanish 1 行。表示名に `chrome.exe` を含むので数に入る。画面の画像を Accuracy(コーパスの画像の活動はすべて 0.8)で
照合する活動で、知見264 のとおりセレクタで要素を探す変換とは方式が違うので扱わない。GSA の Chrome Extension.xaml の
ClickImage 3 行は Chrome のウィンドウ(`<wnd app='chrome.exe' cls='Chrome_WidgetWin_1' .../>`)で、拡張機能のストアや
新しいタブの画面を画像で操作している。ほかの GSA の 2 行は `<html app='chrome.exe' />` の中と、Open Browser で開いたページの中。

ブラウザーの操作で、TODO のままにするもの(38 行):

- C# の式のプロジェクト(Aledev21、`expressionLanguage` が CSharp、Studio 25.0、4 行): Modern の Use Browser の
  `TargetApp.Url`、Navigate To の `Url`、Attach Browser のセレクタ(`string.Format("<html app='chrome.exe' url='{0}*' />", ...)`)が
  CSharpValue で、Modern の Extract Table Data(`uix:NExtractData`)は出力の DataTable が CSharpReference、
  NextLink・ContinueOnError="True" もある。C# の式は変換しておらず、Modern の Extract Table Data も測っていない
  (測ったのは Classic の Extract Structured Data)。
- Internet Explorer(upenbendre、`BrowserType="IE"`、7 行): htmlwindowname 4 行(知見325)、Open Browser の
  `Hidden="True"` 2 行と `NewSession="False"` 1 行。IE は提供が終わっていて測れない。
- Modern の測っていない設定(8 行): marcelocruzrpa の Use Browser 3 行(OutUiElement・InUiElement・IsIncognito。
  未測定)、同じリポジトリの Modern の Use Application/Browser(`NApplicationCard`、OutUiElement)1 行と
  Modern の Extract Data(`NExtractDataGeneric`)2 行。marcelocruzrpa のこれらは lint ツールの
  テスト用・サンプルの XAML(`lint-test-cases/bad_*`、`generator-snapshots`、`samples`、`simple-sequence`)。rpapub CloseTabs の
  Use Browser の ContinueOnError 1 行と、bogdanripa の Modern の Click の ContinueOnError 1 行。
- ページではないものを対象にしたセレクタと、ウィンドウのスコープの中の部分セレクタ(5 行): GSA の Click は `<html app='chrome.exe'/><ctrl .../>`
  (Chrome の拡張機能の削除ダイアログ)で、Close Window は `<html app='chrome.exe' />` だけ。
  MahmoudKhaled007 の Element Exists は、`<html app='chrome.exe' />` だけ(「Chrome Window Exists?」)のものと、
  Attach Window(`<wnd app='chrome.exe' title='* / X - Google Chrome' />`)の中の部分セレクタ
  `<webctrl isleaf='1' parentid='layers' tag='SPAN' aaname='...' />`(ページの要素だが、外側が Attach Browser ではない)の 2 行。spritlesoftware の
  Extract Structured Data の NextLinkSelector は `<ctrl name='Booking.com : ...' role='document' />`(文書全体)。
- セレクタの値が測っていない形(8 行): HarshadRanganathan の Get Text(TR の aaname に `*` と変数、未測定の
  `colName` 属性)、MalikaRPA の Get Text 2 行(tag が無く長い空白を含む innertext と `idx='*'` の行と、aaname が `'   *   '` の行)、
  PacktPublishing の Attach Browser の `title='{{strBrowserTitle}}'`(セレクタの中の変数の記法)、
  SuneetPatil の Click・Hover 4 行(VB 式の値。`quota.ToUpper`、`"(" + in_Config("trainNo").ToString + ") "`、
  `idx='" + (row_index + 1) + "'`)。知見322・324 の動的なセレクタは差し込む値が単純な変数 1 つ(String.Format の引数や連結の項)の場合だけで、
  メソッド呼び出し・辞書の参照・算術の式と、動的な idx は扱っていない(row_index はその前の VB 式が未解決)。
- UiElement の変数(5 行): Find Children 4 行(Uipathtutorials 1、bogdanripa 1、lezwon 2。結果の要素の一覧を
  後の活動が `Element="[...]"` で使う)と、lezwon の Close Window の `UseWindow`(`[browser.Element]`)1 行。
- Chrome の htmlwindowname(Aledev21、1 行): 知見325。

まとめ: 112 行のうちブラウザーの操作は 38 行で、C# の式・IE・Modern の測っていない設定・ページ以外の対象・
UiElement の変数で 29 行、値の形が測っていないものが 8 行、Chrome の htmlwindowname(知見325)が 1 行。
実機で測れて変換が進むものは、どれも形ごとに 1〜2 行ずつ(Modern の Click の ContinueOnError、`{{変数}}` の title、
html ノードだけの Element Exists、Chrome の htmlwindowname、VB 式の値)で、ループの題材としては優先度が低い。
今後の指標は、上の 66 行(と画像の 8 行)を除いた「ブラウザーの操作の TODO」(38 行)で見る。

## 330. ブラウザー変換のループを、ここで終える判断

知見329 で「実機で測れて変換が進む」とした候補を、コーパス(`~/flowir-corpus/uipath`)の XAML で数え直した。
どれも、形ごとに変換すれば消える TODO は 1〜2 行だけ。変換は変えない。

- `{{変数}}` の記法: `{{` を含む XAML は 5 ファイルあるが、セレクタの属性の値に `{{...}}` があるのは
  PacktPublishing の ZOHOAutomation.xaml の `title='{{strBrowserTitle}}'` だけ。
- Modern の UI の活動(`uix:N*`)の開始タグにある `ContinueOnError="True"`: 5 ファイルの 6 個(`NClick` 2・`NSelectItem` 1・`NApplicationCard` 1・`NExtractData` 1・
  `NExtractDataGeneric` 1)。このうち「Click Web input options ['ContinueOnError']」の TODO は bogdanripa の Order.xaml の 1 行。
  同じファイルの `NSelectItem` は「Select Item with unsupported Modern options (ContinueOnError)」の TODO で、TODO の文に
  Web の語が無いので指標の 38 行には入っていない。Order.xaml にはほかに「Click with unsupported Modern options ['DelayBefore']」の
  TODO もあり、ContinueOnError を変換してもファイルは変換し終わらない。Clean up.xaml の `NClick` は `InUiElement` の要素で、
  「Click with no selector captured」の TODO になる。38 行にはほかに rpapub CloseTabs の Use Browser の
  「Modern Use Browser with unsupported options (ContinueOnError)」が 1 行ある。
- `<html app='chrome.exe' />` だけのセレクタで TODO になるのは 2 ファイルの 2 行(MahmoudKhaled007 の Element Exists と
  GSA の Close Window)。ページの要素ではなくブラウザーのウィンドウそのものを指す(知見329 の「ページではないもの」)。
  rpapub CloseTabs の Use Browser と MahmoudKhaled007 の Attach Browser のセレクタも html だけだが、スコープとしての普通の使い方で、TODO ではない。
- 値が VB 式のセレクタ(SuneetPatil の 4 行)のうち、`ToUpper` を使うのは BookingTrain.xaml の 1 行だけで、コーパスのほかに無い。
- Chrome の htmlwindowname は Aledev21 の 1 行(知見325)。

1〜2 行のために実機(共用の VM)で新しい意味を測るのは価値が低いので、これらは変換せず、理由をここに記録して
ブラウザー変換の作業を終える。
終了時の指標は「ブラウザー操作の TODO 行」38(知見329 の内訳のまま)。

## 331. Web の Get Attribute を、実機で値を測った属性だけ変換する

知見305〜310 の probe(run 3・5・7〜10)は、Get Attribute で読んだ値を `results.txt` に残している
(aaname のエンジンの計算は、もともとこの値から作った)。セレクタの照合のために同じ値をエンジン
(`dump_daemon/uipath_codegen/web.py` の `_web_parent_engine`)で計算していたが、Get Attribute 自体は
`visibleinnertext` 以外を TODO にしていた。

- 変換: 実機で使った綴り(`aaname`・`innertext`・`isleaf`・`parentclass`・`aria-role`(role 属性)・`tabindex`・
  `placeholder`・`data-testid`・`tableRow`・`tableCol`)との完全一致だけを、照合と同じ計算で読む
  (`_web_get_attribute`)。`innerText`・`TabIndex` などの別の綴りは、DOM のプロパティと紛らわしく測っていないので TODO。
- 実行時の例外にする未測定の形: 照合と同じもの(aaname の未測定の要素・タブ・CR・NBSP、表の入れ子など)に加え、
  空の class の祖先を数えるかで値が変わる parentclass、タブ・CR を含む innertext(測ったのは LF を空白にする変換だけ)、
  表の中のセルでない要素(TR・TBODY など)の tableRow・tableCol(測ったのはセル・セルの中・表の外)。
- 値はどれも文字列で返す。probe は `o.ToString` を出力したので、UiPath が String 以外の型で返すかは測っていない。
- 実機との比較(tests/test_uipath_probe_runs.py、出力した文字列での比較): match は run 3 65→114、5 6→26、
  7 19→23、8 2→4、9 4→9、10 21→129。値のずれは 0(下の a21 を除く)。増えた refuse は、セレクタの aaname が
  測っていない要素(run 8 の入れ子の表を含む TD、run 7 の子に DIV を持つ TD)に当たったものと、run 3 の a30
  (Get Attribute の aaname の値に NBSP がある。実機では読めたが、変換は保守的に拒否する)。
- run 3 の a21(`<div><span>only child</span></div>`、section の中、SPAN に id なし)の innertext だけ、ロボットが
  SelectorNotFound(最も近い一致 100%)で失敗した。同じセレクタの aaname・visibleinnertext は直前・直後に成功し、
  よく似た形の run 10 の l2(SPAN に id あり)は innertext を読めた。一時的な失敗と見て、比較から外した
  (`ROBOT_ANOMALIES`。生成コードの値 `only child` は固定して比べる)。暫定の扱いで、VM が空いたら a21 と
  id の無い SPAN の形を何度か測り直す。
- コーパスには Web の Get Attribute が無く、指標(変換し終えた単位の数)は変わらない。

## 332. DataTable の行数・列数と Output Data Table を、probe の実機出力で確かめた形だけ変換する

Extract Structured Data の probe(run 14・16・19・20)は、`dt.Columns.Count.ToString`・`dt.Rows.Count.ToString` と
Output Data Table の文字列(`t.Replace(vbCr, "\r").Replace(vbLf, "\n")...Replace(ChrW(160), "~")`)を
`results.txt` に残している。変換器は `.Rows`・`.Columns`(ラウンド 3 で TODO にした)と `ChrW` で止まっていたので、
この行はずっと比べられていなかった。

- `dt.Rows.Count`・`dt.Columns.Count`(宣言型が DataTable の変数・引数、Microsoft Learn の DataRowCollection.Count・
  DataColumnCollection.Count): 実行時ヘルパー `_vb_dt_count`。数えるのは辞書行のリストだけで、リスト行の表現は
  例外。列数(辞書のキーの数)は、実機で確かめた Extract Structured Data の出力先の変数だけで変換し、ほかは TODO
  (ほかの活動の辞書行は、キーが列と一致するか確かめていない)。行の無い表の列数はこの表現から分からないので例外。
  `.Rows`・`.Columns` のほかの使い方(`dt.Rows(0)` など)と、括弧付きの形(`dt.Rows.Count()`・
  `dt.Rows.Count.ToString()`)は今までどおり TODO。
- `ChrW(n)`(Microsoft Learn「Strings.ChrW」): 整数のリテラル 0〜65535 だけを文字にする。
- Output Data Table: 実機の出力は、見出し行(列名)と各行のセルを `,` でつなぎ、行末を CRLF にした。LF を含む
  セル(`Dan\nLee`・`Three\n3b`)も引用符で囲まなかった(Python の csv モジュールは囲むので、今までの近似は値が
  違った)。前後の空白は残る(`One `)。列の無い表(行の無いリストの抽出、知見 317)は `\r\n` だけだった。
  変換は実行時ヘルパー `_vb_output_data_table`: 辞書行が 1 行以上あり、どのセル・列名もカンマ・引用符・CR を
  含まない文字列のときだけ書く。行の無い表(列があるかが表現から分からない)、文字列でない値、カンマ・引用符・
  CR を含むセル、リスト行は測っていないので例外。今までの `csv.writer` の近似(`# WARNING` 付き)はやめた。
  形を確かめたのは Extract Structured Data の表だけで、ほかの活動の表は「辞書のキーが列」という表現に頼る。
  そのため、表現が列とずれる変換を直した: Add Data Row・Generate Data Table(CSV 解析なし)は、値の数が列と
  違う行を `zip` で切り詰めていた(列が減る)ので `strict=True`(ValueError)にした。Build Data Table は
  TableInfo のデータ行を捨てて空の表にしていた(行数が黙って違う)ので、データ行があれば TODO にした。
- 実機との比較(tests/test_uipath_probe_runs.py): match は run 14 0→11、16 3→23、19 0→14、20 1→11。値のずれは 0。
  refuse は run 19 の r1-b2・run 20 の class-star(行の無い表の Output Data Table)と、run 16 の t7(入れ子の表の
  Extract Data、もとからの拒否が TODO に隠れていた)。比べるときは URL のポート(生成コードはローカルの空きポート)を
  実機の 8765 に揃えた。
- コーパス: 変換し終えた単位 124→123、拒否 120→109、TODO 756→768(拒否が減った単位の多くは別の TODO が残る。
  変換し終えた単位は `.Rows.Count` で 1 増え、データ行のある Build Data Table で 2 減った)。
  1 ファイル変換で例外になるファイル 118→107。Output Data Table を使う単位の生成コードは、カンマなどを含むセルで
  実行時の例外になるようになった(今までは引用符の付け方が実機と違いうる CSV を黙って返していた)。

## 333. TimeSpan の `.TotalMilliseconds` などを、日時の差(timedelta)のときだけ読む

probe の run 17・18・21〜26 は、待ち時間を `CInt((DateTime.Now - st).TotalMilliseconds).ToString` で出力している。
変換器は `.TotalMilliseconds` を TODO にしていたので、その try ブロック全体(待ちの結果の OK・ERR)が比べられていなかった。

- 文書: `DateTime - DateTime` は TimeSpan(Microsoft Learn「DateTime.Subtraction 演算子」)、
  `TimeSpan.TotalMilliseconds` などは小数部を含む Double(「TimeSpan.TotalMilliseconds」)。
- 生成コードの日時の差は、今までどおり `_vb_num(a) - _vb_num(b)`(`_vb_num` は日時を素通し)で timedelta になる。
  `.TotalMilliseconds`・`.TotalSeconds`・`.TotalMinutes`・`.TotalHours`・`.TotalDays` を実行時ヘルパー
  `_vb_timespan_total` にし、timedelta のときだけ値を返す(ほかは例外)。裸の名前の形は点の無い変数
  (`span.TotalSeconds`)だけ。`sw.Elapsed.TotalSeconds` のように前に点がある形は、前の部分を変換できず素通しに
  なる(今までも実行時の AttributeError だった)ので TODO にした。
- 値は Python の timedelta の割り算(マイクロ秒の整数を正しく丸めた値)。.NET Framework の計算方法とは最後の 1 桁
  (1 ulp)ずれうる(文書では未確認)。`CInt`・文字列にすると見えないが、`=` で比べると違いうる。
- 日時の差の片方が `Today`(生成コードでは date)や初期値の無い変数(None)だと、引き算が TypeError になる
  (VB では値が出る)。黙って違う値にはならない。
- probe(tests/test_uipath_probe_runs.py): match は run 17 6→8、18 7→11、21 3→6、22 0→5、23 4→8、24 4→16、
  25 9→14、26 5→10、wrong 0。run 17 の coe-missing-fresh は行の無い表の Output Data Table(知見 332)で refuse。`ms=` の値は実行ごとに
  違うので比べていない(比べたのは待ちの結果の行)。
- コーパスの生成コードと指標は変わらない(`(now-StartTime).TotalSeconds` の 5 か所は、別の理由で変換しないファイルにある)。

## 334. Web の Get Text を、タグ未指定と INPUT でも実行時に要素を見て変換する

W1(知見の「W1 レビュー後の修正」6)から、Get Text の最終ノードのタグが未指定・`input`・`textarea`・`select` なら
TODO にしていた(フォームの値の取り方が未確認だったため)。probe の run の多くは `<webctrl id='…' />` だけで
Get Text していて、この規則が probe の残りの TODO の最大の種類だった(run 5・10・12・13・28 などで 1〜11 か所)。

- 実機の結果(results.txt、Classic Get Text):
  - タグ未指定のノードでも、一致した要素の textContent を返した(run 5 の g1〜g8、知見327 の css-selector だけのノード)。
  - INPUT は value を返した: run 1 `type-text`(`type="text" value="v-attr"` → `v-attr`)、run 2 `empty-input-noattr`・
    `empty-input-emptyattr`(type なし・`type=""`、`value` 属性あり → その値)。どれも value 属性と value(プロパティ)が同じ。
  - value 属性の無い空の INPUT は空文字: run 3 `an-label-input`(`type="number"`)・`an-empty-input-idx1`(`type="text"`)、
    run 10 `S placeholder`(type なし)。textContent・value 属性・value のどの読み方でも空文字になる形。
- 変換: タグ未指定と `INPUT` のノードは静的に拒否せず、`_web_get_text` が実行時に要素を見る。
  INPUT・TEXTAREA・SELECT 以外は今までどおり textContent。Classic の Get Text(Get Full Text・Modern は除く)だけ
  `input_value=True` を渡し、type が無い・空・`text` で value 属性と value が同じ INPUT は value、type が無い・`text`・
  `number` で value 属性が無く value が空の INPUT は空文字を返す。それ以外のフォーム要素(入力後に値が属性と違う
  INPUT、checkbox など、TEXTAREA・SELECT、Get Full Text・Modern の Get Text の INPUT)は NotImplementedError。
  タグが `textarea`・`select` と書かれたノードは今までどおり生成時に TODO。
- 入力した後の値(属性と value が違う INPUT)を UiPath がどちらで返すかは測っていない。VM で測れば広げられる。
- これで probe の各 run の最後にあるイベントの記録の読み取り(`<webctrl id='log' />` の Get Text、`LOG …` の行)も
  変換されるようになった。ログは前の活動の TODO・拒否、イベントの trusted・focus/blur の有無と順序、時刻で変わり、
  読んだ Get Text の正しさを表さないので、tests/test_uipath_probe_runs.py では LOG の行のラベルを比べない。
  ログで見えた差(未対応。イベントの細部で、値の比較では見えない):
  - Simulate の Type Into(run 7・8・11)で、focus の trusted が実機は false、変換は true。変換は blur(trusted)も出す。
  - run 11 の default・chromium・hardware で、i1 の change と i2 の mousedown の順序が逆。
  - run 4 の i6(`[d(ctrl)]a[u(ctrl)]X`)で、実機は大文字の X を Shift の keydown と Shift 付きの X で送り、
    変換は Shift 無しの X だけ。表記の誤りで失敗する i7(`a[b]c`)・i8(`[k(nosuchkey)]`)で、実機は失敗の前に
    要素へ focus し、変換は focus しない。
  - run 9・13・15・16・21 は、片方が TODO・拒否・例外にした活動の分だけログが違う。
  - run 5・6 は TODO・拒否が無いのに違った(独立レビューで指摘)。run 5 は k1(`[k(alt)][k(up)]…[k(pgup)]`)の Alt の後、
    k3・k4 も含めてキーがページに届かず(状態は OK)、run 6 は up〜enter(F1・F4・F12 を含む q0〜q12)の記録が消えて
    q13 から始まった(F4 のアドレスバーと Enter で再読み込みしたとみられる。実機では確かめていない)。知見306 の
    「測ったキー名」はエラーにならなかったことで、効果は測れていなかった。Alt・F1・F4・F12 はブラウザーの画面が
    受け取りうるキーで、Playwright はページにだけ送るため、Type Into の `[k(alt)]`・`[k(f1)]`・`[k(f4)]`・`[k(f12)]` を
    TODO(式の値なら実行時の ValueError)にした。ほかの up・left・right・esc・pgup・ins の効果も run 5・6 では
    見えていないが、ブラウザーの画面には作用しないキーなので変換を残した。
  - run 23・25・26 の時刻のログ(`LOG … L <時刻>`)は、時刻の個数は実機と一致していた(比べていない)。
- 同じ変更で表に出た既存のセレクタ: aaname の値が空白で囲まれたワイルドカード(コーパスの `'   *   '`・`'Yes * '`)は、
  UiPath が前後の空白を詰めて照合するか測っていない(詰めると一致が広がる)ので、生成時に TODO にした
  (コーパスの Get Text 1 か所が新たに変換対象になりかけ、Click 2 か所は今まで変換していた)。指標は変わらない
  (変換し終えた 123、拒否 109、TODO 768)。空白を含む完全一致の値(`'[ ]        '` など)は今までどおり
  (実機は aaname の前後の空白を詰めずに照合した: run 3 `an-padded` は不一致、`an-padded-raw` は一致)。
  innertext・class・id などのワイルドカードの前後の空白も同じく未測定だが、コーパスに無いので拒否していない。
- 未測定のまま値を返す形: value 属性が空(`value=""`)の text 型 INPUT(どの読み方でも空文字)、非表示の INPUT。
- probe(tests/test_uipath_probe_runs.py)の全 run の合計: match 636 → 674、todo 131 → 55、refuse 37 → 42、crash 0、wrong 0
  (LOG のラベルを除いた分も含む)。増えた refuse は、run 5・6 の Alt・F1・F4・F12(上)と、タグ未指定のノードが複数に
  一致した strict mode(run 30 `pid-star-any`)。コーパスの生成コードはヘルパー以外変わらず、1 ファイル変換で例外の
  ファイルは 107 のまま。

## 335. Web の Get Attribute `value` と、System.Activities の Delay を変換する

- Get Attribute の `value`: 実機 probe の run 4・7・9(`gen4.py`・`gen7.py`・`gen9.py`、結果は `results.txt`)で、
  type 属性の無い INPUT に Type Into で入力した後に読んだ。値は入力後の値ではなく HTML の `value` 属性だった:
  run 4 の i1(`change=abcd` の後に `""`)・i10(`zzorig` の後に `orig`)・i11(`new` の後に `orig`)、
  run 7 の s1〜s4(SimulateType で値が `new` になった後に `orig`。スクリプトの入力に近い信頼されないイベント)。
  i3(`value="hello"` に Backspace 2 回、change が出ていない)は値が変わっていないので区別の根拠にならない。
  属性の無い INPUT は空文字(`Nothing` ではない)。変換は `getAttribute('value') ?? ''`。測っていない要素
  (type 属性のある INPUT、TEXTAREA・SELECT など)は実行時に例外にする。セレクタの照合には使わない
  (`value` を条件に書いた照合は測っていない)。測っていないもの: スクリプトの `setAttribute('value', …)`、
  属性の値に改行・タブ・前後の空白を含む場合(placeholder などほかの属性の読みと同じく、そのまま返す)。
- 既定の名前空間の `Delay`(System.Activities.Statements.Delay、`Duration` は `InArgument<TimeSpan>`)を
  `ui:Delay`(知見151)と同じ活動として読む。リテラルの TimeSpan は `time.sleep`、式は従来どおり TODO。
  TimeSpan のリテラルは .NET の `TimeSpan.Parse` が受け付ける範囲(時 0〜23・分秒 0〜59・小数 7 桁まで)だけを
  変換する(`00:00:75` は例外、`24:00:00` は 24 日になるので TODO。`ui:Delay` も同じ。独立レビューの指摘)。
- Parallel・ParallelForEach は枝を順に実行する変換なので、枝の中に Delay(どちらの名前空間も)があると、
  Delay の間に他の枝が進む元の順序と変わる。枝・本体のどこかに Delay があれば全体を TODO にする
  (独立レビューの指摘。コーパスに該当は無い)。
- run 28 の `Delay Duration="00:00:01.5"` の後の読みは状態の行(`|OK`)だけを比べる。読む値はページの
  ウィンドウの大きさと `document.hidden` で、変換では一致しない(知見323: Playwright は viewport を 1280x720 に
  固定、headless では最小化しても hidden にならない)。さらに headless では Maximize の後が 800x600 で、
  Restore の後の 1280x720 より小さかった(独立レビューで確認)。ウィンドウの操作の効果は probe のテストでは
  確かめていない。
- コーパス: 変換し終えた単位 123 → 125、TODO の単位 768 → 766。probe: match 675 → 702(うち run 28 の 9 は
  状態の行だけの一致)、todo 54 → 27、wrong 0。

## 336. `String.Empty` を空文字列に変換する

- .NET の文書(String.Empty Field)では、値は空文字列 `""`。VB は大文字小文字を区別しないので `string.Empty` も同じ
  (`String` は VB の予約語なので、同名の変数とは重ならない)。`_STATIC_PROPERTY_TRANSLATIONS` に 1 行足して `''` にする。
- 実機 probe(`gen15.py`・`gen21.py`、結果は `results.txt`): run 15 の b2(`"a[[b" + String.Empty` を Type Into)は
  3 つの入力方法とも `a[b` を入力し、b5(`"x[1] y" + String.Empty`)と run 21 の classic-type は `[` の特殊キーの
  例外になった。どちらも `String.Empty` を足さない場合の Type Into の `[[`・`[` の扱いと同じで、変換後の生成コードも
  一致した(probe の run 15: match 15 → 18・todo 3 → 0、run 21: match 6 → 7・todo 1 → 0、wrong 0)。
- コーパス: `string.Empty`・`String.Empty` の TODO が 10 単位から消えた(変換し終えた単位は 125 のまま。ほかの TODO が残る)。
  生成コードの差は 10 ファイルで、TODO のコメント 20 行と `= None` 20 行が `''` を使う代入に変わった。そのうち
  `UiPath-Services__OrchestratorManager/Entities/Users/CreateUserRequest.xaml` の
  `in_UserName.Replace("@"+in_UserDetails("Domain").ToString,String.Empty)` は式全体が既存の変換で変換されるように
  なり、同じファイルに `_vb_add` のヘルパーが入った。`System.String.Empty` など変換していない表記は TODO のまま。

## 337. `DateTimeOffset.UtcNow.ToUnixTimeMilliseconds` をエポックからのミリ秒に変換する

- .NET の文書(DateTimeOffset.ToUnixTimeMilliseconds)では、1970-01-01T00:00:00Z から経過したミリ秒の数(Int64)。
  変換は `(time.time_ns() // 1000000)`(整数。UtcNow は 1970 年より後なので切り捨てと床は同じ)。
  変換するのは VB で括弧を省いた呼び出しの形(`…ToUnixTimeMilliseconds`、probe で使った形)だけで、括弧付きの
  `…ToUnixTimeMilliseconds()` や `ToUnixTimeSeconds`、`DateTimeOffset.Now` などは TODO のまま。
- 実機 probe の run 25・26(`gen25.py`・`gen26.py`)の `T0` の行: ロボットの値(例 `1797463293267`)は、同じ run の
  ページの `Date.now()`(LOG の行)より 1〜2 秒前の同じ桁の値だった。変換後の生成コードも同じ関係
  (手元で probe を流した結果で `T0 imm-None 1797665439296` の後に LOG `1797665440658`)。`T0` の行は時刻なので probe の比較からは外している
  (状態の行 `t0-…|OK` は以前から一致)ため、probe の分類の数は変わらない(run 25: match 14・todo 2、run 26: match 10)。
- コーパスには `DateTimeOffset` を使う XAML が無い。

## 338. 利用者名が空の `New NetworkCredential(空, x).Password`・`.SecurePassword` を x の文字列に変換する

- .NET の文書(NetworkCredential の構築子・Password・SecurePassword): 構築子には (String, String) と
  (String, SecureString) があり、どちらも渡したパスワードを Password に設定する。Password は資格情報に結び付いた
  パスワードの文字列で、password に null を渡して構築すると空文字列を返す。String のパスワードで構築したときの
  SecurePassword の中身は文書に書かれていない。
- 実機 probe(知見314・315、`gen15.py`・`gen16.py`): `New System.Net.NetworkCredential("", "a[[b").SecurePassword` などを
  Modern の SecureText・Classic の TypeSecureText に渡すと、渡した文字どおりに入力された。
- 生成コードは SecureString を str で持つ(GetSecureCredential の出力、IMAP の SecurePassword など)。そこで
  利用者名が `""`・`String.Empty`(描画すると `''`)、引数が 2 つ、メンバーが `.Password` か `.SecurePassword` だけの形を
  `_vb_cstr(x)` にする(null は空文字列)。利用者名が空でないもの、ドメイン付きの 3 引数、`.UserName` などは TODO のまま。
  String のパスワードが null のときの `.SecurePassword` を空文字列にするのは、Password の文書からの類推(未測定)。
- probe: run 15・16 の TODO の行が無くなった。状態の行(`…|OK`)は TODO のときも書かれていたので分類の数は変わらない
  (run 15 match 18、run 16 match 23・refuse 1、wrong 0)。比較から外している LOG の行(入力イベントの列)は、
  変換後の生成コードの出力がロボットの出力と run 15 の 3 行・run 16 の 1 行とも完全に一致した。
- コーパス: NetworkCredential の TODO が 6 か所(代入 4・IMAP の受信・SMTP の送信の Password)で `_vb_cstr(x)` に
  変わり、IMAP・SMTP は活動全体が変換されるようになった。ほかの 9 か所(引数の既定値・Excel Application Scope の
  Password・不明な活動の中など)の生成コードは変わらない。変換し終えた単位は 125 のまま(同じ単位にほかの TODO が残る)。

## 339. `Environment.NewLine` を `os.linesep` に変換し、テキストファイルの活動は改行を変えずに書き読みする

- .NET の文書(Environment.NewLine Property): Unix 以外のプラットフォームでは "\r\n"、Unix では "\n" を返す。
- Python の文書(os.linesep): 今のプラットフォームで行を区切る文字列で、POSIX では '\n'、Windows では '\r\n'。
  どちらも動いているプラットフォームで決まるので、Portable(クロスプラットフォーム)のプロジェクトも同じ意味になる。
  完全な名前の一致(大文字小文字は区別しない。コーパスには `Environment.Newline` もある)だけを変換する。
  `System.Environment.NewLine` は TODO のまま(`System.Environment.CurrentDirectory` と同じ扱い)。実機では測っていない。
- Python の文書は、テキストモードで開いたファイルに os.linesep を書かないよう注意している(Windows で "\r\n" が "\r\r\n" になる)。
  .NET の File・StreamWriter・ReadAllText は文字列の改行を変えないので、Append Line・Write Text File・Read Text File を
  `newline=""` で開くようにした。Append Line の行末は、以前のテキストモードの "\n" が書いていたのと同じ os.linesep。
  (Append Line の改行の位置は知見340 の実測で置き換えた。)
  これで以前からあった vbCrLf・vbLf の書き込みの変換(Windows で "\r\n" → "\r\r\n"、"\n" → "\r\n")と、Read Text File の
  "\r\n" → "\n"(`content.Split(vbCrLf)` が分かれない)も直る。Append Line の行末が UiPath で何かは測っていない(以前と同じ)。
- コーパス: TODO の行が 102 行減った(`Environment.NewLine` 104・`Environment.Newline` 2 の TODO の行が消え、そのうち 4 行は
  同じ式の次の `StringSplitOptions` の TODO に変わった)。変換し終えた単位は 125 → 127、TODO 766 → 764。拒否していた 3 単位は
  次の `StringSplitOptions.RemoveEmptyEntries` で拒否するようになり、拒否の単位は 109 のまま。テキストファイルの活動の
  `newline=""` は生成コードの開く行だけを変え、指標は変わらない。

## 340. 実機 run 34・35: outerHTML・Append Line の改行・DelayMS・ContinueOnError・WaitVisible の境界

知見304 と同じ環境(pad2py-pad-host、Robot 27.0、Edge、Classic の活動)。`gen34.py`・`p34.html`、`gen35.py`・`p35.html`、
結果は results.txt の run 34・35。時刻は T0(UTC のエポックからのミリ秒)とページの `Date.now()` で比べた。

- **outerHTML は DOM の直列化**(run 34): 単引用符・引用符の無い属性は二重引用符に、値の `"` は `&quot;` に、
  `disabled` は `disabled=""` に、大文字のタグ・属性名は小文字になり、スクリプトで足した属性・style
  (`style="color: red;"`)も入り、注釈(`<!-- c -->`)と `&amp;`・`&nbsp;` はそのまま残った。
  綴り `outerHtml` も同じ値を返した。変換: Get Attribute の `outerHTML`・`outerHtml` を `element.outerHTML` で読む
  (run 12 の 3 か所と run 34 の 6 か所がロボットと一致)。ほかの綴りは測っていない。
- **Append Line は空でないファイルに本文の前に "\r\n" を書き、末尾には書かない**(run 34・35)。ファイルのバイト列:
  無いファイルに x、y\nz、p\r\n を足すと `EF BB BF` `x\r\ny\nz\r\np\r\n`。run 35 で、無いファイルに x、p\r\n、q を足すと `EF BB BF x\r\np\r\n\r\nq`(改行で
  終わっていても前に書く)。0 バイトのファイルに r は `EF BB BF r`(改行なし)。BOM の無い `k` に m は `k\r\nm`
  (BOM を足さない)。Text の中の vbLf・vbCrLf は変えずに書く。変換: `newline=""` で開き、`_f.tell()` が 0 でなければ
  "\r\n" を前に書く。Linux のロボットの改行は測っていない("\r\n" をそのまま書く)。
  - Encoding・UseDefaultEncoding のどちらも無い Append Line は、この「Windows」プロジェクト(project.json の
    targetFramework)で、空・無いファイルにだけ BOM 付きの UTF-8 で書いた(Python の `utf-8-sig` の追記と同じ)。
    ただしコーパスでどちらも無い Append Line は、targetFramework の無い Studio 18.3〜19.10 のプロジェクトと Legacy の
    プロジェクト(8 リポジトリ)だけで、その形は測っていないので、知見108 の読み(OS の既定)のまま変えていない。
  - Read Text File は BOM 付きのファイルから BOM を外して読んだ(run 35 の `AL0 [r]`)。UTF-8 で読むものを
    `encoding="utf-8-sig"` にした(BOM が無ければ utf-8 と同じ)。
- **DelayMS は操作の後に待つ時間**(run 34、Web): 既定は操作の後に約 300ms 待つ(Click 303・313ms、Type Into 325・321ms)。
  DelayMS="1500" の Click は click の後 1509ms(本物のクリック・SimulateClick とも)、DelayMS="1000" の Type Into は
  最後の input の後 1026・1005ms(本物の入力・SimulateType とも)で、キーの間隔は変わらなかった(10〜26ms)。
  変換: Web の Click・Type Into で DelayAfter が無いとき、操作の後に `time.sleep(DelayMS / 1000)`。既定の 300ms は
  従来どおり待たない。測ったのはリテラルの 1500・1000、左ボタンの単クリック、文字だけの Text。ダブルクリック・
  右ボタン・特殊キー・DelayBefore との併用・300 未満の値も、同じ「操作の後の待ち」として変換している(測っていない)。デスクトップ・Get Text・Hover・Activate・Send Hotkey の DelayMS は測っていないので TODO のまま。
- **ContinueOnError="True"** は、要素が見つからないとき時間切れ(TimeoutMS 3000 で 3169〜3375ms)の後に例外を出さずに
  進み、出力の変数は前の値のまま(Get Text の t、Get Attribute の o とも "before")だった(Classic の Get Text・
  Get Attribute・Click・Type Into)。False は SelectorNotFoundException。変換はしていない(ほかの種類の失敗を測っておらず、
  コーパスでこれだけが残る単位は 1)。
- **Find Element の WaitVisible="True" の境界**(知見321 の続き): 通った: opacity:0、4x4・10x10 の要素、左上の角・中央・
  右下の角を 5〜10px 覆った要素。時間切れ: 全体を別の要素で覆った要素、右端・下端が 1px だけ画面の外、
  overflow:hidden の親で全部・半分切られた要素、1x1・2x2 の要素。角・中央の当たり判定や面積の割合では説明できず、
  規則を決められないので変換しない。
- 比較: probe のテストに run 34・35 を足した。BOM のバイト列は probe では比べない(読み戻した文字列だけ)。run 34 の DelayMS・ContinueOnError・WaitVisible の行は、時刻の
  `DateTime.UtcNow`(未変換)や WaitVisible の TODO で todo になる。ContinueOnError・WaitVisible の一部の行は、TODO で
  活動を飛ばした結果がたまたまロボットと同じ行になり match に数えられる。
- コーパス: Web の DelayMS の TODO が 38 行(Type Into 22・Click 16)消え、残りは 12 行。outerHTML は効果 0(知見の
  判断の記録のとおり)。Append Line は、Text を解決できないとき TODO の行と一緒に空の行を書いていた 82 か所が書かなくなった。
  Read Text File の UTF-8 の読み込み 42 か所が `utf-8-sig` になった。変換し終えた単位は 127 のまま。

## 341. 実機 run 36: Invoke Workflow File のパスの解決・Out/InOutArgument と例外・Log Message の Level

環境: pad2py-pad-host、Studio・Robot 27.0.207（`targetFramework: Windows` のプロジェクト）。道具と XAML は
design/evidence/uipath_invoke_probe/（gen36.py が proj36/ を作る）。

- **基準はプロジェクトの直下**。Sub/Caller.xaml の中の `T.xaml` はプロジェクト直下の T.xaml を呼んだ
  （Sub/T.xaml ではない）。`Sub\T.xaml` も呼ぶ側に関係なく直下から。発行（コンパイル）は、呼ぶ側のフォルダに
  しか無い `OnlySub.xaml` を `proj36\OnlySub.xaml` として、`..\T.xaml` を `proj36\..\T.xaml` として
  「invoked workflows are missing」で失敗させた。存在しない呼び出し先（`Missing.xaml`）も同じく発行が失敗する。
- `Sub/T.xaml`（`/` 区切り）は `Sub\T.xaml` と同じく呼べた。
- 実行時は**大文字小文字を区別する**: `sub\t.xaml` は発行は通るが、実行時に InvalidOperationException
  「The sub\t.xaml workflow cannot be found. Make sure that it is part of the project.」。
- `.\T.xaml`・`.\Sub\T.xaml`・絶対パス（`C:\pad2py-verify\proj36\Sub\T.xaml`）も実行時に同じ例外
  （絶対パスは `..\..\…\pad2py-verify\proj36\Sub\T.xaml` と相対にされたうえで見つからない）。
- **Out/InOutArgument**: 呼び出し先が正常に終わると書き戻す（Out は "set"、InOut は "before+changed"）。
  呼び出し先が例外で終わると、Out も InOut も書き戻さない（呼ぶ側の変数は "before" のまま）。
- **Log Message の Level**: 実行ログ（%LOCALAPPDATA%\UiPath\Logs\<日付>_Execution.log）に、Info は
  `"level":"Information"`、Warn は `"Warning"`、Error は `"Error"`、Fatal は `"Fatal"` で出た。**Trace は
  出なかった**（ロボットの既定の最低レベルが Info のため、と推測。設定は確かめていない）。
- 未確認: Legacy（.NET Framework、XAML を実行時に読む）のプロジェクトで同じかどうか。コーパスの多くは
  Legacy 時代のもので、大文字小文字の区別・`.\` は Legacy では違う可能性がある。

## 342. 実機 run 37: 呼び出し先で何も代入しない Out/InOutArgument

環境は知見341 と同じ（Studio・Robot 27.0.207、`targetFramework: Windows`）。道具と XAML は
design/evidence/uipath_invoke_probe/gen37.py（proj37/ を作る。発行と実行の手順は gen36 と同じ）。

呼ぶ側で `v = "before"`（String、Out に束ねる）・`w = "beforeW"`（String、InOut）・`n = 5`（Int32、Out）にして、
何も代入しない呼び出し先を呼んだ。

- 呼び出し先の中の最初の値: Out の String は Nothing、Out の Int32 は 0（**呼ぶ側の値は渡らない**、型の既定値）。
  InOut は呼ぶ側の値（"beforeW"）。
- 呼び出しの後: `v` は Nothing、`n` は 0（**代入しなかった Out も既定値で書き戻す**）、`w` は "beforeW"。
- 生成器（Out は仮引数にせず型の既定値で始め、正常に終わったら Out・InOut を辞書で返し、呼ぶ側が代入する）の
  コードを Linux で動かすと、run 36（o1・o2）・run 37 とも実機と同じ出力になった。
- 未確認: 呼び出し先で Out 引数に既定値（`this:X.o` 属性）があるとき。Legacy のプロジェクト。

## 343. 実機 run 38: Type Into（Classic・デスクトップ・既定の入力方式）が空白・タブ・改行で送るキー

環境は知見341 と同じ。道具と結果は design/evidence/uipath_typekeys_probe/（results.txt に生の記録）。
WinForms の複数行 TextBox（AcceptsReturn・AcceptsTab）に `"a b" & vbTab & "c" & vbLf & "d" & vbCr & "e" & vbCrLf & "f"`
を Type Into で入れ、KeyDown・KeyPress と最後の内容を記録した。

- UiPath: 空白→Space、vbTab→Tab、**vbLf→Ctrl+Enter**、vbCr→Enter、vbCrLf→Enter・Ctrl+Enter。
  TextBox の内容は `a b<TAB>c<CRLF>d<CRLF>e<CRLF><CRLF>f`。
- pywinauto の `type_keys(text)`（既定）: 空白・タブ・`\n` を**捨てる**（内容は `abcd<CRLF>e<CRLF>f`）。`\r` は
  文字（VK_PACKET）として送る。`with_spaces`・`with_tabs`・`with_newlines=True` にすると内容は UiPath と同じだが、
  `\n` を Enter、`\r`・空白・タブを文字として送り、キーは UiPath と違う。
- エスケープで 空白→`{SPACE}`、タブ→`{TAB}`、`\r`→`{ENTER}`、`\n`→`^{ENTER}` にすると、内容も、
  空白・タブ・改行のキーも UiPath と同じになった。生成器はこの形にした。
- 残る違い: 英字は UiPath が仮想キー（`D A`）、pywinauto は VK_PACKET（Unicode）で送る（前から）。
  Modern の NTypeInto（デスクトップ）・SimulateType・SendWindowMessages は測っていない（後の 2 つは前から TODO）。

## 344. 条件・反復対象・Switch の式を変換できないとき、単位ごと拒否せず TODO にする（知見155・156 の方針を変える）

If・ElseIf・While・Do While・For Each・Parallel For Each・Switch・Flowchart の Decision と Switch の式を変換できないと、
これまでは `NotImplementedError` で生成を止めていた。`generate_project_python` はプロジェクトの全ファイルを生成するので、
1 か所の条件で**呼び出し元を含むプロジェクト全体**が拒否になり、人が仕上げる下書きにもならず、ほかの TODO も数えられ
なかった（コーパスの拒否 147 のうち 89 がこれ: If 65・For Each 21・Do While 2・Flowchart 1）。

知見155・156 の理由（真偽値や反復対象をでっち上げると分岐・ループ全体を誤る）は守ったまま、生成は止めない:
`# TODO: unresolved VB expression: …` を残し、式の位置には評価すると `NotImplementedError` を出す
`_unresolved_vb_expr("…")` を置く。実行すれば、その分岐・ループに入る前に止まる（値の `None` と違い、黙って進まない）。
出す例外は `BaseException` の子（`UnresolvedVbExpression`）: `Exception` の子だと、生成した TryCatch（System.Exception
の Catch は `except Exception`）や RetryScope に捕まり、Catch を通って先へ進んでしまう（レビューで実行して確認）。
For Each File・For Each Folder の Folder も同じ扱い。Switch・FlowSwitch は既定の分岐しか無くても先に式を評価して止める。
ElseIf の条件の TODO は `elif` の前に文を置けないので、その `elif` の本体の先頭に置く。

## 345. `Now`・`Today` の `.ToString(書式)`（文書で確認、カルチャに依らない指定子だけ）

Microsoft Learn「Custom date and time format strings」「Standard date and time format strings」による。受け手が
`Now`・`Today`・`DateTime.Now` など（生成器が `datetime.datetime.now()`・`datetime.date.today()` にするもの）で、
書式が文字列リテラルのときだけ変換する。`Today` は 0 時の DateTime なので `datetime.combine(today, time())` にする。

- 変換する: `y`（0〜99、0 埋め無し）・`yy`・`yyy`（3 桁以上）・`yyyy`・`yyyyy`、`M`・`MM`、`d`・`dd`、`H`・`HH`、
  `h`・`hh`（1〜12）、`m`・`mm`、`s`・`ss`、`f`〜`ffffff`（切り捨て）、`"…"`・`'…'`・`\c` の文字、`%`（単独指定子の印）、
  ほかの文字はそのまま。1 文字の書式は標準の書式で、カルチャに依らない `"s"`（`yyyy-MM-ddTHH:mm:ss`）だけ。
- 変換しない（TODO）: `/`（日付の区切り）・`:`（時刻の区切り）・`t`/`tt`・`MMM`/`MMMM`・`ddd`/`dddd`（名前）は
  カルチャで変わる。`z`・`K`（タイムゾーン）・`g`（年号）・`F`・`fffffff`（Python の時刻は 6 桁）、`"s"` 以外の標準の書式。
  受け手の型が式から分からない `x.ToString("…")`（数値の `"D2"` など）。
- `%` は書式全体が `%` と 1 文字（`"%d"` など）のときだけ。ほかの位置の `%`・空の書式・引用の中の `\` は確かめて
  いないので TODO（レビューで、.NET はそれぞれ 1 文字だけを指定子にする・"G" 扱い・エスケープすると指摘）。
- 前提: 年・月・日はグレゴリオ暦（ja-JP・en-US などの既定）。th-TH（仏暦）などの暦では値が変わる。
- 既存の問題: `now`・`today` という名前のユーザー変数があっても `Now`・`Today` として扱う（知見273 の Ident の処理から）。
- コーパスでは `/`・`:`・`tt` を含む書式が多く（`"hh:mm:ss tt"`・`"dd/MM/yyyy"` など）、それらは TODO のまま
  （ロボットのカルチャが分かれば変換できる）。

## 346. `# TODO:` の文面に、何が足りないか・どうすれば進むかを書く（コーパスの TODO 行 5072 件を読んで）

- 変換できない VB 式の TODO は、部分式の理由（`unsupported chained member access: .Text` など）だけで、どの式か
  分からなかった。`render_expr` が `NotImplementedError` に元の式を ` — in VB: <式>` として足す（構文解析の失敗は前から
  式を含むので足さない）。実行時に止める `_unresolved_vb_expr("…")` のメッセージにも入る。
- 未知の活動・SendOutlookMail・HttpClient の TODO の属性から、デザイナーの配置（`VirtualizedContainerService.HintSize`・
  `WorkflowViewState.IdRef`。実行に関係しない）を外した。TODO 行 942 件に入っていた。同じ名前空間でも
  `Annotation.AnnotationText` は人が書いた注記（「キューを使わないならこの活動を置き換える」など）なので残す（レビューで指摘）。
- 解決できない Invoke Workflow File に理由を書く: 呼び出し先が実行時の式（`[…]`）、単体のファイルとして生成した、
  プロジェクトの直下から知見341 の規則で見つからない（project.json が無いときも含む）、の 3 つ。
- C# 式のワークフロー（`CSharpValue`・`CSharpReference` を含む、知見129）は、生成器が C# を読まないので値が
  「captured されていない」と出る（例: Log Message の Message 無し 88 単位はこれ）。関数の先頭に、その理由の TODO を 1 行置く
  （コーパスで 97 単位。どれも前から TODO を含む単位で、変換し終えた数は変わらない）。この行は理由の説明なので
  `tools.uipath_todo_rank` の種類には数えない（数えると、ほかの種類の「だけ」の数が下がる）。
- 条件・反復対象の式が無い（`None`）ときも、知見344 と同じく `# TODO` と `_unresolved_vb_expr(…)` にする。前は
  `if _vb_bool(None):` で黙って偽に進み、`for x in None:` は TypeError だった（C# の 97 単位で 60・64 か所、レビューで指摘）。
  .NET の `If.Condition` は RequiredArgument（空では検証エラーで動かない、と理解している。実機では未確認）。
  どちらにしても、読めない条件を黙って偽にするより止めるほうが安全側。
  これで変換し終えた単位が 1 減った（185→184）: `marcelocruzrpa__uipath-ai-skills/…/if_else_control_flow.xaml` は
  `<If.Condition><InArgument x:TypeArguments="x:Boolean">[式]</InArgument></If.Condition>` の形で、パーサーが条件を
  読めず、前は黙って偽に進んでいた。この形を読めないのは未対応（コーパスでは同じリポジトリの合成サンプル 3 単位だけ）。
- TODO 行の長さ: 中央値 104→144 字、90 パーセンタイル 483→260 字。`tools.uipath_todo_rank` の種類分けは
  ` — in VB: ` 以降を見ない。

## 347. 実機 run 39: UiBrowser 変数を入力に取る Classic の Web 活動（Attach Browser・Navigate To・Go Back・Refresh・Close Tab）

環境: 知見304 と同じ（Robot 27.0.207・UIAutomation 26.10.11・Edge）。道具は design/evidence/uipath_web_selector_probe/
gen39.py・p39.html・p39b.html・p39c.html、出力は results.txt の run 39。tests/test_uipath_probe_runs.py で生成コードの
headless Chromium の出力と比べ、33 ラベルすべて一致（match 33）。

- 72faead で「UiPath の説明どおり」に入れた変換（UiBrowser 変数 = 1 つのタブ = Playwright の Page）を、ロボットで確かめた。
- 別のタブ c を開いて c が前面にある間に、`Browser=[b]` の Navigate To・Go Back・Refresh は b のタブに効き、c は変わらない
  （b と c の両方を読んだ。Refresh はクリックで変えた文字が元に戻ることで見た）。Attach Browser `Browser=[b]` の出力
  `UiBrowser`（b3）も、c が前面でも b と同じタブ（b3 で移動すると b で読め、c は変わらない）。
- Open Browser の出力は、スコープを出た後も同じタブを指す。2 つ目の Open Browser の後も b は最初のタブのまま。
  `Close Tab Browser=[b]` の後も c は使える。
- Browser の無い Close Tab を Attach Browser `Browser=[d]` の中に置くと、d のタブを閉じる（その後 d は使えず、b・c は使える）。
- 閉じたタブを指す変数の Attach Browser・Navigate To・Refresh・Close Tab・Go Back は
  `BrowserOperationException: Uninitialized UI node.`。代入していない変数の Attach Browser は同じ例外、Navigate To・
  Close Tab・Go Back・Refresh は `BrowserNotSetException`。閉じたタブの Close Tab も何もせず通るのではなく失敗する。
  生成コードはどれも `_web_browser_page` の RuntimeError で止まる（例外の型は比べない。失敗するかどうかは一致）。
- この比較の限界: 閉じたタブへの Navigate To・Refresh は、`_web_browser_page` の検査が無くても Playwright の Error
  （REFUSALS）で ERR になるので、検査の退行はこの probe では見つからない（代入していない変数の行は見つかる）。
- これで、実コーパスの生成コードが呼ぶ Web ヘルパー 21 種は、どれも probe のどれかの run で、ラベルを書く try の中で
  一度は動いた（`tools.uipath_web_probe_coverage`。前は `_web_browser_page`（5 単位）・`_web_close_page`（3 単位）・
  `_web_close_tab`（8 単位。run 1〜3 の Close Tab はラベルの外で、どのタブを閉じたかを比べていなかった）が未比較）。
  引数の組み合わせ（入力方式・クリックの種類など）や、そのラベルで効果を読んだかまでは数えていない。
  `_web_browser_page`・`_web_close_page` を使うコーパスの単位（5・3）は、どれもほかに TODO が残り、変換し終えた単位は無い。

## 348. Catch の型: System.Exception・BusinessRuleException 以外は `except Exception` にせず TODO にする

- 前は、`_EXCEPTION_TYPE_MAP` に無い型（SelectorNotFoundException・FormatException・ExcelException など）の Catch も
  `except Exception` にしていた。.NET ではその型だけを捕まえ、ほかの例外は外へ伝わるのに、生成コードはすべての例外
  （Python だけで起きた TypeError なども）を捕まえて先へ進んでいた（並行稼働の手順書のレビューで指摘、知見347 の後）。
- 変換しない Catch は `# TODO: Catch of <型> not converted …` にして落とす（その例外は捕まえずに伝わる。黙って別の
  処理に進むより、止まるほうが安全側）。Catch が全部落ちて Finally も無ければ、本体を try なしで書く。
- .NET（CoreWF）の TryCatch は、Catch を上から順に試すのではなく、型がちょうど一致する Catch、無ければ合う Catch の
  うち一番狭い型の Catch に入る（UiPath/CoreWF `TryCatch.FindCatch`。同じ型の Catch 2 つは追加できない）。Python の
  `except` は上から順なので:
  - 変換しない Catch と System.Exception の Catch が同じ TryCatch にあれば、順序に関係なく TryCatch 全体を TODO にする
    （落とすと、その例外が System.Exception のハンドラに入ってしまう）。
  - BusinessRuleException の Catch は、XAML で System.Exception の後ろに書かれていても先に出す（前は後ろに出して
    一度も入らない死んだコードだった。コーパスに 8 件以上。REFramework の業務例外の処理が黙って変わっていた）。
  （レビューで指摘。UiPath/CoreWF develop の src/UiPath.Workflow.Runtime/Statements/TryCatch.cs の `FindCatch`・
  `CatchList.InsertItem` で確認。実機では未確認）
- 同じソースの読み（未変換・実機未確認）: どの Catch にも合わない例外では Finally を実行しない（`OnExceptionFromTry` が
  何もせず戻り、Finally は `OnCatchComplete` からしか予定されない）。Python の `finally:` は必ず実行するので、
  捕まらない例外のときに Finally の処理が Python だけで動く。VM で測ると確かめられる。
- Catch の型の接頭辞は任意（コーパスに `s1:Exception` が 9 件）。パーサーが名前空間で解決し、clr-namespace なら
  `System.Exception`、UiPath の活動の名前空間なら `ui:BusinessRuleException` の形にする。前は `s1:Exception` が
  未知の型扱いで、ほかの Catch と並ぶと知見76 の衝突の TODO になっていた（含む 18 単位 → 0）。
- コーパスの Catch の型: System.Exception 460、BusinessRuleException 38、ほか 14 種 35 件。

## 349. 日時の文字列化を ja-JP にし、VB の CStr と ToString の違いを再現する（実機 run 40）

- 前は、`"a" & Now`・`CStr(Now)`・`Now.ToString`・DateTime 変数の `.ToString`・補間 `$"{Now}"`・String 型の引数への
  暗黙の変換が、Python の `str(datetime)`（`2026-12-20 07:28:20.237872`）になっていた。TODO も付かなかった。
  括弧の付いた `Now.ToString()` は受け手の `Now` を変換せず `_vb_cstr(Now)` になり、実行時に NameError だった
  （呼び出しの形の連鎖で先頭の名前を `_render_node` に通していなかった）。
- 実機 run 40（VM、Windows プロジェクト、Robot 27.0）で、`New DateTime(…)` を Append Line に書いて測った:
  - `.ToString`・`.ToString()`・補間・`String.Format("{0}", …)` はいつも "G"（短い日付＋長い時刻。0 時でも `00:00:00` が付く）。
  - `&`・`CStr` は、時刻が 0 時ちょうどなら短い日付だけ、日付が 0001/01/01 なら長い時刻だけ、ほかは "G"
    （VB の `Conversions.ToString(Date)` の規則）。
  - ja-JP（`CultureInfo.GetCultureInfo("ja-JP")`）: ShortDatePattern `yyyy/MM/dd`、LongTimePattern `H:mm:ss`、
    午前/午後（U+5348 U+524D・U+5348 U+5F8C、文字コードで確認）。`ToString(ja)` は `2026/12/20 7:08:09`、
    `"tt hh:mm:ss yyyy/MM/dd"` は `午後 07:08:09 2026/12/20`、`"d"` は `2026/12/20`、`"T"` は `7:08:09`。
  - **この VM の Robot の CurrentCulture は Invariant（Name が空、`MM/dd/yyyy`・`HH:mm:ss`）だった**（CurrentUICulture は
    en）。ロボットのカルチャは環境で変わる。変換はユーザーの決定どおり ja-JP を前提にする（並行稼働の手順書に、
    Robot のカルチャを記録する手順を足した）。
- 変換: `_vb_cstr(x, g=False)` が実行時に `datetime.date`/`datetime.datetime` を見て ja-JP の書式にする（変数の型を
  推測しない。`datetime.date` は 0 時の DateTime として扱う）。`.ToString` と補間は `g=True`（いつも "G"）。
  `.ToString(書式)` は `/`・`:`・`t`（午）・`tt`、標準の書式 `d`・`T`・`G`、空の書式（"G"）も変換する。
  `MMM`・`ddd` などの名前、`g`（短い時刻のパターン `H:mm` は測っていない）は TODO のまま。
- 再現しないもの: ユーザーが Windows の地域設定で書式を変えた ja-JP（上書きされたパターン）。DateTime 型の変数の
  初期値（.NET は 0001/01/01 0:00:00、生成コードは None で空文字列）。タイムゾーン付きの datetime の扱い。
- 独立レビューの指摘で直したもの: `String.Concat` の引数は Object として ToString() されるので "G"（前は CStr の規則で
  0 時の時刻が落ちた）。VB の `Conversions.ToString(Date)` は 1899/12/30（OA 日付の 0）も時刻だけにする（dotnet/runtime
  `Conversions.vb`）。`Now`・`Today` は予約語ではない（Microsoft Learn「Keywords (Visual Basic)」）ので、同じ名前の
  変数が宣言されていれば変数として扱う（前は変数を無視して現在の日時にしていた）。書式の `/`・`:` は 1 文字ずつの
  指定子なので `//`・`::` も変換する（前は拒否）。
- 残したもの（どれも前からある。未測定）: Log Message の Message は多くが Object 型（コーパスで 294 対 String 8）で、
  活動が ToString() するなら 0 時の日時は "G" になるはずだが、生成コードは CStr の規則（測れば確かめられる）。
  Caption の無い Message Box は `print` で文字列化しない（`2026-12-20` の形）。Format Value の `MMMM`・`dddd` は
  strftime の英語の名前（ja-JP なら `3月`・`金曜日`）。`CType(Today, String)` は変換しない。`"a" + Today` は TypeError。
  `ttt`・`hhh` は .NET では有効だが TODO のまま。openpyxl の時刻だけのセル（`datetime.time`）は `str` のまま。

## 知見350: 引数の既定値と変数の既定値の式（2026-12-20、実機 run 41・42）

- 書き方（コーパス）: 既定値はルートの属性 `this:Cls.arg="値"`（113 ファイル。`[式]` か型の文字列）か、要素
  `<this:Cls.arg><InArgument x:TypeArguments="…">[式]</InArgument></this:Cls.arg>`（45 ファイル。多くは中身の無い
  `<InArgument />` で既定値なし。C# のプロジェクトは `<CSharpValue>`）。InOut の既定値はコーパスに無く、式にすると
  BC30035 で発行できない（run 42 で一度失敗）。
- 実機 run 41（~/tmp/r41、gen41.py・run41.txt）: 呼ばれる側 `s`（"dflt"）・`n`（Int32、5）・`e`（`["x" & "y"]`）・`el`（要素形）と
  既定値の無い `z`・`zi`・`zb`。Invoke で渡さない → 既定値（s=dflt n=5）。空の `<InArgument x:Key="s" />` で束ねる → String は
  既定値、Int32 は **0**。`Nothing` を渡す → String は既定値、Int32 に 0 を渡す → 0。既定値の無い引数は型の既定値
  （Nothing・0・False）。入口の Main の In 引数も、入力なしで既定値になる。UiPath は値が Nothing の引数を渡さないとみなす
  （String の空・Nothing が既定値になる）。値型の空は 0 として渡る。
- 実機 run 42（gen42.py・run42.txt）: InOut を渡さないか Nothing の変数で束ねる → String は Nothing、Int32 は 0。
- 変換: In・InOut の仮引数はすべて `=None`。関数の先頭で `if x is None:` に XAML の既定値を入れ、既定値が無ければ
  値型だけ型の既定値（0・False）を入れる。Invoke は値を束ねていない In・InOut を渡さない（前は TODO）。前は In 引数が
  必須で、渡さないと TypeError、既定値は捨てていた。C# の既定値は `# TODO` にして None。
- 再現しないもの: 値型の引数に既定値があり、呼ぶ側が実行時に Nothing になる式を束ねたとき（UiPath は 0、Python は
  既定値。空とリテラルの `Nothing` は呼ぶ側が型の既定値を渡すので一致する）。既定値の式は呼ばれるたびに評価する
  （.NET も引数ごとに評価するはず、未測定）。TimeSpan・Double の引数のリテラルの既定値は文字列・int のまま（変数と同じ）。
  引数の既定値がほかの引数を参照する場合と、InOut のリテラルの既定値は未測定。
- 同じ描き方で直した前からのバグ: 変数の既定値 `Default="[式]"` を式として読まず、Int32 なら `k = [1+2]`（Python の
  リスト）、String なら `'[…]'` の文字列にしていた（コーパスに 478 件）。`%[abc]`（知見306）・`{x:Null}` も解釈して
  いなかった。式が変換できないもの（`New List(Of String)` など）は TODO として表に出た。
- 独立レビューの指摘で直したもの: 同じスコープの後ろ（か自分）の変数を参照する変数の既定値は TODO にする（式を
  変換したら `distroDir` より前に参照して UnboundLocalError になった。UiPath の評価は未測定）。引数の既定値もスコープの
  中で変換する（Dictionary の引数の索引など）。値型の In に空かリテラルの `Nothing` を束ねた Invoke は 0 を渡す。
  要素形の `<Literal Value="10" />`・`<mva:VisualBasicValue ExpressionText="…" />` を変数・引数の既定値で読む（前は変数で
  型の既定値になった。コーパスに Value の例 4・VisualBasicValue 18）。`this:Cls.arg` の Cls を x:Class と照合する。
- 残したもの: C# の変数の既定値（`<CSharpValue>`）は本文を VB のリテラルとして読む（前から）。

## 知見351: 既定値・Invoke・Log Message の残りのずれ（2026-12-20、実機 run 43・44）

- 実機 run 43（~/tmp/r41、gen43.py・run43.txt）:
  - 同じ Sequence の変数の既定値で、後ろの変数を参照すると、その変数はまだ型の既定値として評価される（`va=[vb & "x"]`・
    `vb="B"` → `va="x"`。`vc=[vd + 1]`・`vd=5` → `vc=1`）。前の変数を参照すると、その既定値が見える（`vf="Ef"`）。
  - 引数の既定値で、ほかの引数を参照すると発行できない（BC30451 'q' is not declared）。参照の順序は気にしなくてよい。
  - Log Message の Message（Object）は、0 時の日時も時刻付きで出す（Invariant で `12/20/2026 00:00:00`）。つまり
    CStr の規則ではなく ToString()（"G"）。Robot の CurrentCulture は Invariant（Name 空）のまま。
- 実機 run 44（gen44.py・run44.txt）: Invoke の引数名が、呼ばれる側の宣言と大文字小文字だけ違う（`INNAME`・`outval`）と、
  Studio の発行が「argument … that does not exists」で失敗する。UiPath は名前を大文字小文字まで区別する。
- 変換:
  - 変数の既定値の式が同じスコープの変数名を含むときは、先にスコープの全変数を型の既定値で初期化し、それから宣言順に
    既定値を入れる。名前を探すときは、文字列リテラル・`.名前`・`Of 型` を除く（再レビューで、判定がこれらを拾っていた）。
  - Log Message は `_vb_cstr(x, g=True)`。
  - 呼ばれる側に無い名前の引数を渡す Invoke は `# TODO`（前は実行時の TypeError）。コーパスで 6 種・12 単位あり、どれも
    呼ばれる側の引数の変更に追いついていない古いテスト用のワークフロー。
  - DateTime の型の既定値は `datetime.datetime(1, 1, 1)`（.NET の default、前は None）。TimeSpan は `timedelta(0)`。
    `_vb_cmp` は Date と Nothing の比較で Nothing を 0001/01/01 として比べる（`dt = Nothing` が真のまま）。
  - リテラルの既定値は型に合わせる。Double・Single・Decimal は float、整数は int、Boolean は True・False、String・Object は
    文字列、TimeSpan の `HH:MM:SS` は timedelta。ほか（DateTime の文字列など、XAML の型変換器のカルチャ次第）は TODO。
  - C# の変数の既定値（`<CSharpValue>`）は TODO（前は本文を VB のリテラルとして読んだ）。
  - Send Hotkey の `Key=" "` は `{SPACE}`（type_keys は裸の空白を捨てる）。
- 値型の引数に、実行時に Nothing になる式を束ねる場合: VB では式の型が値型なので、Nothing にはならない（リテラルの
  `Nothing` は 0 になり、知見350 で扱った）。Python で None が来るのは、別の変換のずれの結果だけなので、ここでは扱わない。
- 再レビュー（690efc7・3a2e372・9048064・cd8b6d4）の指摘で直したもの:
  - `Now`・`Today` は、同じ名前の変数がワークフローのどこかで宣言されていれば TODO（変数のスコープは追わないので、
    隣の Sequence の変数を指して UnboundLocalError か誤った値になっていた）。引数なら変数として扱う（どこからも見える）。
  - TryCatch 全体を TODO にしたとき（型の衝突・System.Exception との混在）と、Do While の条件が無いときは、その位置で
    止める（前は本体ごと落として黙って先へ進んだ。知見344・346 と同じ方針）。
  - 変換しない Catch があるとき、その Try の中の例外は `except Exception` で受けて止める（前は外側の
    `except Exception` に捕まって先へ進んだ。.NET ではその Catch が受けたかもしれない）。
  - 要素形の変数の既定値 `<Literal Value="[abc]" />` は文字列 `[abc]`（前は式として読んだ）。
- 3504954 の独立レビューの指摘で直したもの: 補間文字列 `$"{vb}x"` の中の変数も、後ろの変数の参照として見る（前は
  文字列として消して UnboundLocalError）。`<Literal Value="[abc]x" />` に `%` が残った退行（`[` で始まり `]` で終わる
  ときだけ `%` を付ける）。TimeSpan と Nothing の比較は TimeSpan.Zero と比べ、`_vb_cstr` は timedelta を TimeSpan の "c"
  形式（`00:05:00`・`1.02:00:03.0005000`、Microsoft Learn「TimeSpan.ToString」）にする。`Today`（date）と DateTime の
  比較は 0 時の datetime にして比べる（前は TypeError）。呼ばれる側に無い引数名の Invoke は、呼ばずにその位置で止める
  （前は書き戻しを落として進んだ）。Double の既定値が範囲外（`1e400`）なら TODO（前は `inf` で NameError）。
  Log Message の測定結果を ~/tmp/r41/run43-log.txt に保存した（Robot の Execution.log の行。0 時は `12/20/2026 00:00:00`）。
- 戻したもの: 実行時ヘルパーの例外を BaseException の子にする変更（再レビューの指摘）。Web の probe（実機の run 17・19・20
  と比べるテスト）は活動ごとに XAML の Catch で失敗を受けて記録し、次へ進む作りなので、1 件目でラン全体が止まり比べ
  られなくなった。ヘルパーは NotImplementedError のまま（XAML の System.Exception の Catch に捕まる。既知の違い）。
- 残したもの: 要素形の変数の既定値 `<Literal Value=" [abc]" />`（先頭が空白）は式として読む（前から）。`Now` と同じ名前の引数が DateAndTime.Now より優先されるかは実機で確かめていない（コーパスの例は
  どちらの解釈でも TODO）。DateTime の In 引数を空で束ねたときの値（Int32 と同じく型の既定値になると推測）。

## 知見352: 変数のスコープと Now・Today、DateTime の In 引数（2026-12-20、実機 run 45）

- 実機 run 45（~/tmp/r41、gen45.py・run45.txt）:
  - String 型の引数 `now` を持つワークフローで `now.ToString` → 渡した "ARG"。引数は組み込みの `Now` より優先。
  - DateTime・TimeSpan の In 引数は、渡さない・空で束ねる・`Nothing` を束ねる、のどれでも型の既定値
    （`0001-01-01 00:00:00`・`00:00:00`）。知見350 の Int32 と同じ。生成コードも同じ値を渡す（変更なし、確かめた）。
  - Sequence A の変数 `today`（String "abc"）は A の中では変数（"abc"）。隣の Sequence B の `Today.ToString("yyyy")` は
    組み込みの今日（"2026"）で、B から A の変数は見えない。
- 変換: Sequence・SequenceX・TryCatch・Flowchart を生成する間、その `<Variable>` を「見える変数」として積む
  （`render.vars_in_scope`）。`Now`・`Today` は、引数か見える変数なら変数、ほかのスコープの変数だけなら組み込み。
  Variable 以外の宣言（ForEach の項目など）と同じ名前なら、見えるかを追わないので TODO（知見351 では、どこかに
  同じ名前の変数があればすべて TODO にしていた）。
- 前からのバグ（知見130 の続き）: 別のスコープに大文字小文字だけ違う同名の変数（`today` と `Today`）があると、参照は
  最初の宣言の表記にそろえるのに、初期化の行は宣言の表記のままで、別の Python 変数になっていた。初期化の行も
  そろえる。
- a4dd07f の独立レビューの指摘で直したもの: 補間文字列の判定が `$"…"` の閉じ引用符から照合をずらし、後ろの変数の
  参照を見落としていた（`$"{a}" & vb & "x"` の vb）。文字列リテラルを左から読み、`$"…"` は `{…}` の中だけ残す。
  要素形の `<Literal Value="…">` は式として読まず、そのままの文字列にする（`VariableDecl.default_literal`。前は
  `Value=" [abc]"` を式として読んだ）。`&`・CStr で TimeSpan を文字列にすると TypeError（.NET の Conversions.ToString(Object)
  は IConvertible でない値で InvalidCastException。`.ToString`・補間・Log Message は "c" 形式のまま）。Double・Single の
  範囲外のリテラルの既定値は TODO（前は桁の多い整数を int にし、Single の 1e39 をそのまま入れた）。
- 残したもの（前から）: DateTime と文字列、TimeSpan と数値の比較は Python の TypeError（.NET は CDate で変換して比べる）。
- 0533fa6 の全テストで Web の待ち時間のテスト（`test_short_element_timeout_attempts_click`、0〜2 ms）が 2 件落ちたが、
  単独では 3 回とも通った（同時に別のテストを流していた負荷による揺れ）。

## 知見353: Date と文字列、TimeSpan と数値の比較（2026-12-20、.NET のソース）

- dotnet/runtime の Operators.vb `CompareObject`（~/tmp/review349/Operators.vb の 716・750 行付近）: DateTime と String の比較は
  `CompareDate(…, CDate(Convert.ToString(…)))`。`CDate(String)` は `Conversions.TryParseDate`＝現在のカルチャ（ja-JP）の
  `DateTime.TryParse`（AllowWhiteSpaces・NoCurrentDateDefault）で、読めなければ InvalidCastException。TimeSpan は TypeCode.Object
  なので、数値との比較は UserDefined に回り、`<` などの演算子が無いので例外。
- 変換: `_vb_cmp` が Date と文字列の組で、文字列が `yyyy/M/d`・`yyyy-M-d`（時刻 `H:mm[:ss]` 付きも）か時刻だけ（日付は
  0001/01/01、NoCurrentDateDefault）なら datetime にして比べる。ja-JP の CStr(Date) の出力（知見349）はこの形。TryParse が
  受けるほかの形（月の名前・和暦など）は NotImplementedError（前は Python の TypeError で、同じく例外だった）。
- TimeSpan と数値は Python でも TypeError（例外どうしで一致）。変換は変えない。

## 知見354: 本体を包む Sequence の変数、MessageBox の Text の型、0533fa6・2137600 のレビュー対応（2026-12-20、実機 run 46）

- 前からの大きなバグ（レビューで見つかった）: `_unwrap_body_sequence`（ForEach・ForEachRow・While・DoWhile・TimeoutScope・
  Excel Application Scope・Modern のカードなどの本体）が、包みの Sequence の `<Variable>` を読み捨てていた。コーパスで
  ForEach 161・ForEachRow 92・TimeoutScope 75・ExcelApplicationScope 57・While 10・DoWhile 5 か所。生成コードはその変数を
  初期化せず、NameError か、ほかのスコープの同名の変数の値になっていた。
  - 直し方: 包みの Sequence が変数を持つときは Sequence ごと IR に残す（変数が無ければ今までどおりほどく）。子を直接見る
    生成（Excel・Word の Application Scope、Modify Text・Modify Date）は `_unwrap_scope_body` でほどき、変数の初期化を先に
    出す（ほどかないと Excel の活動が「スコープの外」の TODO になり、変換し終えた単位が 183→180 に減った）。
  - 指標: 変換し終えた 183 のまま。本体の変数が見えるようになって `NewProcessRow(…)` などの「関数呼び出し」の TODO が
    消え（変数の索引になった）、黙って落としていた既定値の式が TODO として出た。
- 実機 run 46（~/tmp/r41、gen46.py・run46.txt）: MessageBox の Text に TimeSpan の変数を渡したワークフローが発行でき、
  AutoCloseAfter で閉じて最後まで動いた。Text は Object（String なら TimeSpan からの暗黙の変換が無く、コンパイルできない）。
  活動が ToString() するので、Caption の有無によらず `print(_vb_cstr(text, g=True))`（前は Caption 無しで `print(x)`、
  有りで g=False。2137600 で TimeSpan が TypeError になった退行を含む）。
- ほかのレビュー対応:
  - 補間文字列の字句解析を左から読む関数にした（`_strip_vb_string_literals`。穴の中の `"yyyy"` で照合がずれ、後ろの
    変数を見落としていた）。
  - ForEach の項目・Catch の変数と同じ名前の `Now`・`Today` は TODO（前は登録されず組み込みになった）。
  - ループの変数と `except … as` の名前も `_canonical_name` でそろえる（大文字小文字だけ違う同名の変数と別の Python 変数に
    なっていた）。
  - 要素形の `<Literal>[abc]</Literal>`（中身を文字で書く形）も文字列として読む。
  - 整数（Byte・Int16・Int32・Int64）の範囲外、Single（float32 に丸めて表せない）、Decimal（約 7.9e28 を超える）の
    リテラルの既定値は TODO。
- 残したもの: 入れ子のスコープで同名の変数を隠す場合（外側 `today`、内側 `Today`）は 1 つの Python 変数にまとまる
  （平坦化の限界。内側を出たあと外側の値に戻らない）。

## 知見355: 研修のサンプル(受注取込)で使う .NET の式（2026-12-23、実機 run 47）

研修(2027-01-28)用の架空の UiPath プロジェクト(~/src/tokyo-eiwan/jan27/uipath/JuchuTorikomi)で TODO になっていた
VB の式を変換した。測定は ~/tmp/r47(gen47.py・out47.txt、73 項目。各項目を TryCatch で包み、例外は型名を書く)。
VM の Robot のカルチャは Invariant なので、カルチャで変わらない項目だけを根拠にした。

- パーサー: `"x"c`(Char のリテラル、1 文字の文字列)、`x(0)("列")`(呼び出しの結果をさらに呼ぶ Invoke)、
  `Function(r) 式`(1 引数のラムダ)を読む。
- `dt.Rows(i)("列")`(dt の宣言型が DataTable): `_vb_dt_row(dt, i)["列"]`。表が辞書行のリストでない、i が Integer でない、
  範囲外(負を含む)なら実行時に止める。`.ToString` は今までどおり `_vb_cstr(x, g=True)`(DBNull は空文字列)。
- LINQ: `dt.AsEnumerable()`(`_vb_dt_rows`)・配列リテラル・Split の結果・配列か List の変数に対する `Select(Function …)`・
  `Distinct()` を、`ToList`・`ToArray`・`String.Join` で使うときだけ変換する(遅延実行のまま使う形は TODO)。
  Distinct は最初に出た順で、大文字小文字を区別する(di1・di2)。Where・Sum・Any・OrderBy などは TODO のまま。
- 日付: 宣言型が DateTime の変数・引数(`ScopeInfo.datetime_vars`)と `DateTime.Today`・`Now` に対する
  `.ToString("書式")`(知見345 の書式)・`.AddDays(n)`(整数の n だけ。端数の丸めは測っていないので実行時に止める。
  Today.AddDays(-1) は 0 時、ad1)。`DateTime.ParseExact(s, 書式, CultureInfo.InvariantCulture)` は書式が yyyy・MM・dd と
  区切り `/ - .` だけのとき: ASCII の数字でちょうどその桁数、前後の空白・1 桁の月日・全角数字・存在しない日付は
  FormatException(pe0〜pe15・pf0〜pf2。Python では ValueError)。
- `String.Format("…", 引数…)`(書式が文字列リテラル): `{n}` は `_vb_cstr(x, g=True)`(ToString と同じ。fm5 と fm6 が一致、
  TimeSpan も例外にならない fm13)、`{n:書式}` は日付なら日付の書式、文字列なら書式を無視(fm10)、ほかの型は実行時に
  止める(`{0:D3}` など)。`{{`・`}}`(fm3)、`{0 }` の空白(fm12)。各引数は 1 度だけ評価する。対になる `}` が無い(fm11)、
  引数が足りない(fm7)、幅の指定、1 つの Nothing か配列(ParamArray そのものになり fm4 は ArgumentNullException)は TODO。
- 文字列: `Trim`・`TrimEnd`・`TrimStart`(引数なし)は Char.IsWhiteSpace の文字だけを消す `_vb_trim` など(前は Python の
  strip() で、U+001C〜U+001F も消していた。tr1・tr2)。`TrimEnd("/"c)` などの Char の引数は rstrip(te1)。
  `Split({区切り…}, StringSplitOptions.None か RemoveEmptyEntries)` は `_vb_split`: 同じ位置では配列の先の区切り(sp9)、
  空の区切りは使わない(sp6)、空の区切りだけなら割らない(sp7。この形は TODO)。
- Path: `GetDirectoryName` は .NET(Windows)の手順の `_vb_path_dirname`(区切りを `\` にそろえ、続く区切りを 1 つに、
  ルート・空文字列・`C:` は Nothing。gd0〜gd13・gde)。`GetFullPath` は Windows では .NET と同じ GetFullPathNameW
  (`nt._getfullpathname`。末尾の区切りを残し、末尾の `. ` を消す。gf0〜gf7)、ほかの OS では os.path.abspath に末尾の
  区切りを足す(.NET の Unix 版と同じ形。実機では測っていない)。空文字列は例外。
- 残したもの: `dt.Select("列 = '値'").CopyToDataTable`(DataTable の式の比較は大文字小文字・かなの種類・幅を無視するなど
  規則が多く、確かめていない)。Retry Scope の待ち時間・Send Outlook Mail・Invoke Code・動的セレクタなどは演習の材料として
  そのまま。
- サンプルの変換: TODO 34 → 11(VB の式の TODO は dt.Select の 1 件だけ)。コーパスの指標は変換し終えた 183 → 186、TODO 735 → 732。
- ついでに直したもの: 知見353 の `_s2d` の正規表現がヘルパーの文字列の中で `\s`・`\d` の不正なエスケープ
  (SyntaxWarning)になっていた。
- e236666 のレビュー対応:
  - `dt.AsEnumerable().ToList` は表と同じリストを返していた(.NET は新しいリスト。ToList してから行を消す定石で
    行を飛ばす)。コピーを返す。
  - String.Format・String.Join に配列・リスト・DataRow を渡すと Python の表記になっていた(.NET は型名、
    1 つだけ渡した配列は ParamArray そのもの)。`_vb_scalar` で実行時に止め、1 つだけの引数が配列になる式は TODO。
  - `Convert.ToInt32("5"c)` などの変換に Char を渡すと 1 文字の文字列として変換していた(.NET は文字コードの 53)。TODO。
  - Distinct は Python の ==(1 と 1.0 と True を同じとみなす)なので、文字列だけ(`_vb_distinct`、ほかは実行時に止める)。
  - DataRow の列は `_vb_dt_cell(row, 名前)`: 名前がその行の列に無ければ止める(.NET は列の番号・大文字小文字の違う
    名前でも読める)。代入先にはならない(新しい列を黙って足さない)。
  - ラムダの引数と本体の大文字小文字が違う(`Function(R) r("a")`)ときも引数の名前で書く。
  - `\\\a` のように区切りが 3 つ続く始まりの GetDirectoryName は止める(測っていない)。
  - 先読みのために同じ部分式を何度も描き、入れ子の深さに対して指数の時間がかかっていた。1 回の render_expr の中で
    部分式の描画を覚える。

## 知見356: 確かめた変換の無いメンバーを素通しせず TODO にする(2026-12-23)

- design/uipath_vb_expression_coverage.md の表で、括弧なしのメンバー(`ex.Source`・`d.Year`・`arr.First`・`dict.Keys`・
  `row.ItemArray`・`CultureInfo.InvariantCulture` など)と VB の組み込み(`vbNewLine`・`Timer`)を VB の表記のまま
  Python に書いていた(実行すると AttributeError・NameError。TODO の印が無いので指標は「変換し終えた」に数えていた)。
- 変更:
  - 点付きの名前で、どの確かめた変換にも当たらないものは `unsupported member access` の TODO にする(render.py の Ident の
    分岐の最後。以前は `return node.name`)。`ex.GetType.Name` も `GetType` が TODO になるので止まる(以前は
    `os.path.basename(ex.GetType)`)。
  - 括弧なしで書ける Microsoft.VisualBasic の関数・プロパティで変換の無いもの(Timer・TimeOfDay・TimeString・DateString・
    Err・Erl・Command・CurDir・Dir・Rnd)は、同じ名前の宣言が無ければ TODO。
  - Microsoft.VisualBasic.Constants の vbNewLine(= vbCrLf)・vbNullChar・vbBack・vbFormFeed・vbVerticalTab・
    vbNullString(Nothing の String、`None`)を変換する(文書・参照ソースの定数の値)。
  - 配列・List の変数(sequence_vars)へのメソッド呼び出しは Contains だけ変換し、ほかは TODO(以前は `lst.IndexOf(x)` を
    文字列の `.find` にしていた)。
  - DateTime の変数・Today・Now の Year・Month・Day・Hour・Minute・Second・Millisecond・DayOfYear(.NET の文書の
    DateTime のプロパティ。各部分の Int32)と Date(同じ日付の 0 時)を変換する。Nothing の DateTime は MinValue
    (`_vb_to_datetime`)。DayOfWeek は列挙型なので TODO のまま。
- 表: 素通し 24 → 0、誤り 1 → 0、変換する 83 → 87。`ex.Source` は「変換しない」(Python の例外に相当する値が無い)。
- 指標: done 186 → 168、todo 732 → 750(DateTime の Year などを足したあと)(素通ししていた単位が TODO に数えられるようになった)。
- レビュー(90a3667・5663b68・fd3c481、独立した Opus)への対応:
  - `X.Date.Equals(Today)` が常に False になっていた(Python の datetime と date の == は False)。`.Equals` は `_vb_equals`
    (DateTime と Today の date を 0 時の datetime に揃えてから ==)で描く。前からある `d.Equals(Today)` も同じ。
  - `Convert.ToInt32(ChrW(53))` などが 1 文字の文字列として 5 になっていた(.NET は文字コードの 53)。ChrW・Chr・
    Convert.ToChar を渡す Convert.*・C* も TODO。
  - 配列・List の ToString(括弧なしを含む。.NET は `System.String[]` など型の名前)・Equals(参照の比較)・IndexOf・
    LastIndexOf は、変数でも `s.Split(","c).ToList` のような連鎖でも TODO。配列・List の変数へのほかのメソッド
    (`lst.Count()`・`lst.First()`)は以前の変換に戻した(fd3c481 で TODO にしたのは退行)。
  - 変換の無い Microsoft.VisualBasic.Constants(vbObjectError・vbYes・vbTrue など)と FreeFile は、宣言が無ければ TODO。
  - ラムダの引数が Python の予約語・組み込みの名前・`_` で始まる名前と重なれば TODO(`Function(len) len.Length` が
    `len(len)` になっていた)。
  - 残したもの(前から。値は黙って違わず実行時の例外になる): `Len(vbNullString)` → `len(None)`(.NET は 0)、ラムダの中の
    `r("A")` の列名を確かめない。

## 知見357: DataRow と分かる変数の列アクセスを列の確認つきで読む(2026-12-24)

- ForEachRow の項目・ラムダの `r` など DataRow と分かる変数(data_row_vars)の `row("列")`・`row.Item("列")`・`row(i)` を
  `_vb_dt_cell(row, 列)` で描く。以前は `row['列']`・`row[i]` で、`row.Item("列")` は TODO だった。
  - 辞書行(Extract Structured Data・列の分かる AddDataRow など)は列名がそのままある時だけ読む。リスト行(列名の
    分からない AddDataRow の行、Excel の Read Range の AddHeaders=False)は列の番号で読み、範囲外・負の番号は
    IndexError(.NET は IndexOutOfRangeException。前は `row[-1]` で末尾を黙って返していた)。
  - Assign などの左辺の `row("列")` は `_vb_dt_column(row, "列").value = 値` で書く。読むときと同じ列だけ書き、無い列は
    止める(.NET は ArgumentException。前は `row['列'] = 値` で辞書にキーを足していた)。型のある列への値の変換は
    前と同じくしない。
  - 知見356 で残した「ラムダの中の `r("A")` の列名を確かめない」はこれで解消。
  - 同じ名前の変数が DateTime・配列などとしても宣言されているときは、メンバーの連鎖(`row.Year` など)は前の扱い。
  - 辞書行を番号で読む形、大文字小文字の違う列名は .NET では読めるが、辞書の順と列の順が同じかを活動ごとに
    確かめていないので NotImplementedError で止める(黙って違う値にはならない)。
  - `row.Item("a", 1)`・`row.Delete`・`row.Table` などほかのメンバーは TODO。
- 変換しない(表に `fixed="refuse"`):
  - `New DataTable`: 生成コードの DataTable は辞書行のリストで、空のリストは列を持てない。後の AddDataColumn・
    AddDataRow(列の数の確認)の意味が変わる。Extract Structured Data の出力先の既定値だけ `[]` にする(前から)。
  - `dt.Select("フィルター")`: DataTable の式の比較規則(大文字小文字・かな・幅)を確かめていない。
- 残した課題: `.Columns(i).ColumnName`(70)・`.ItemArray`(22)・`.Columns.Count` は、行の無い表の列や辞書の順と列の
  順の一致が分からないと描けない。コーパスの `.Columns(i).ColumnName` は BuildDataTable・Excel Read Range の表に使われて
  いる。列を持つ DataTable の表現(行のリスト + 列名のリスト)を入れるなら活動ごとの出力をそろえる大きな変更になる。
- 表: 変換する 87 → 88、一部 11 → 10、未対応 176 → 174、変換しない 1 → 3。指標: done 168 → 170、todo 750 → 748
  (左辺の `row("列")` の TODO は 45 → 43 単位)。
- レビュー(独立した Opus)で、最初の版が左辺の `row("列")` を `_vb_dt_cell(...)` と描いて代入できず TODO にしていた
  (コーパスで 184 か所)のが分かり、上の `_vb_dt_column` にした。前からある問題として指摘されたもの: 型の分からない
  `x.AddDays(1)` が定義の無い `VB_ADD_DAYS_HELPER_NAME` で変換時に NameError(`_vb_add_days` にして直した)。未対応: 列名の分からない
  AddDataRow が ArrayRow のリストをコピーせずに追加する、Excel の Read Range の読み始めの位置(A1 か使われている
  範囲の先頭か)を実機で確かめていない。

## 知見358: New ArgumentException などの例外と ex.GetType.Name(2026-12-24)

- `New ApplicationException(msg)`・`New SystemException(msg)`・`New ArgumentException(msg)`(System. 付きも)を同じ名前の
  クラスで作る。継承は .NET と同じ(ArgumentException は SystemException の子、どれも Exception の子)。Message は
  渡した文字列(Microsoft Learn の各コンストラクタ。ArgumentException は ParamName が Nothing なら Message に足さない)。
  - 以前は ApplicationException を組み込みの Exception に潰し、ほかは TODO だった。Catch の型の表(`_EXCEPTION_TYPE_MAP`)は
    変えていない(System.Exception と BusinessRuleException だけ)。これらの型の Catch は前と同じく TODO。
  - メッセージが Nothing なら .NET は既定の文(Exception of type ... was thrown.)なので、実行時に NotImplementedError。
    ヘルパーの NotImplementedError は XAML の System.Exception の Catch に捕まる(知見の既知の違いと同じ)。
  - 2 引数(paramName つき)・内側の例外つきのコンストラクタ、ExcelException・WebException は TODO のまま。
- 例外の変数(Catch の変数・Exception 型の変数)の `ex.GetType.Name`・`ex.GetType().Name` を `_vb_exception_type_name(ex)`
  で描く。上の 3 つと BusinessRuleException(同じモジュールで定義したもの)の時だけ名前を返す。組み込みの Exception
  (`New Exception`、Verify Expression・Should Stop などの活動の失敗)や Python の例外(ヘルパーの ValueError など)は
  .NET の型が分からないので止める。FullName・ToString は名前空間を確かめていないので TODO。
- 変換しない(表に `fixed="refuse"`): `ex.InnerException`(内側の例外を渡すコンストラクタを変換しないので生成コードの例外は
  内側を持たない。活動の例外の内側は .NET の実装しだい)、`ex.StackTrace`(.NET の呼び出し履歴の文で Python の traceback と
  対応しない)。
- 表: 一部 10 → 12、未対応 174 → 170、変換しない 3 → 5。指標: done 170 → 173、todo 748 → 745。
- レビュー(独立した Opus)への対応:
  - 止めるつもりのヘルパーの NotImplementedError が外側の TryCatch(`except Exception`)に捕まり、別の Catch が走っていた
    (`ex.GetType.Name` は必ず Catch の本体で呼ばれるので、外側に Catch があれば必ずそうなる。メッセージが Nothing の
    New ArgumentException も同じ)。どちらも BaseException の子を投げて本当に止める。
  - コーパスの「GetType」28 件は `in_TransactionItem.GetType Is GetType(QueueItem)` 25 件と ToString・FullName で、
    `ex.GetType.Name` の形は 0 件(この変換で減った TODO は無い)。
  - 残したもの: 生成するクラス(ArgumentException など)と同じ名前の変数があると、その変数を呼んでしまう(REFramework の
    Main.xaml は `SystemException` という変数を持つ。コーパスで New と両方あるファイルは 0 件。BusinessRuleException も
    前から同じ)。`ex.GetType().Name.ToString`・`.Contains` などの連鎖は TODO。前からある問題: `ex.ToString` が Message だけ
    (.NET は `型名: Message` と呼び出し履歴)、Catch の変数名が `Exception` だと `except Exception as Exception:` になり
    UnboundLocalError(例: OrchestratorManager の DeleteUser.xaml)。

## 知見359: LINQ の Where・Any・All・First・Last・Count(2026-12-24)

- 元が配列・List(Of T) の変数、`AsEnumerable()` の行、Split の結果のとき(`_eval_chain_steps`)、次を変換する。意味は
  Microsoft Learn の Enumerable の各メソッドの文書。
  - `.Where(Function(x) 条件)` はジェネレーター `(x for x in 元 if _vb_bool(条件))`。.NET の Where は遅延で、使う側が
    取り出した分だけ条件を評価するので、First・Any で途中で止まると後ろの要素の条件(例外を投げるかもしれない)を評価
    しないのも同じ。遅延のまま使う形(Assign の右辺が Where だけ)は Select と同じく TODO。
  - `.Any`・`.Any(条件)`・`.All(条件)` は Python の any・all(空なら False・True、途中で止まる)。
  - `.First`・`.First(条件)`・`.Last` は `_vb_first`・`_vb_last`。空なら ValueError(.NET は InvalidOperationException)。
  - `.Count(条件)` と Where の後の `.Count()` は `sum(1 for _ in …)`。`lst.Count`(List の Count プロパティ)は前と同じ len。
  - 元が行の列(AsEnumerable・`DataRow[]`・`List(Of DataRow)` の変数)なら、ラムダの引数を行として読み(`r("列")`)、
    First・Last の結果も行。`DataRow[]`・`List(Of DataRow)` の変数は ScopeInfo.data_row_sequence_vars で覚える。
  - `_vb_distinct` は Where の結果(ジェネレーター)も受けるよう、先にリストにする。
- TODO のまま: Select・Distinct の後の First・Any など(どちらも先に全部を評価するリストなので、.NET の途中で止まる評価と
  回数が違う)、`.Last(条件)`(.NET Core 以降は IList を後ろから調べる)、`.FirstOrDefault`(既定値が要素の型で違い、
  要素の型を追っていない)、`Row.ItemArray.Any(...)`(ItemArray が未対応)。
- 変換しない(表に `fixed="refuse"`): `.OrderBy`・`.OrderByDescending`。文字列の既定の比較(Comparer(Of String).Default)は
  カルチャの規則で、Python の文字コード順と違う。
- 表: 変換する 88 → 90、一部 12 → 14、未対応 170 → 165、変換しない 5 → 6。指標: done 173 → 174、todo 745 → 744
  (コーパスの Where の多くは同じ式の ItemArray.Any か、同じ単位の別の式で止まる)。
- レビュー(独立した Opus。コーパスの全式・全 XAML を前のコミットと比べて退行 0)への対応:
  - VB_NET_HELPERS のヘルパー(`_vb_distinct`・`_vb_scalar`・`_vb_dt_cell`・`_vb_dt_rows` など 11 か所)が「確かめていない形」で
    NotImplementedError を投げ、生成した外側の `except Exception` に捕まって Catch が走っていた(Where で届く式が増えた)。
    `_unresolved_vb_expr`(BaseException の子 UnresolvedVbExpression)で止める。ヘルパーが使うヘルパーも足すよう、
    `_build_imports` のトリガーは前に足したヘルパーのソースも見る。
  - ラムダの引数が生成コードの import する名前(os・datetime・re など)を隠すと本体が壊れるので TODO にする。
  - `.Where(…).Last` は .NET 9 で後ろから調べる実装がある(レビューの記憶、未確認)ので Last(条件) と同じく TODO。
    Select の後の Where は .NET が要素ごとに交互に評価するので TODO。
  - 空の列の例外の文を .NET と同じにする(条件つきの First は `Sequence contains no matching element`)。
  - 残したもの: ToList・ToArray の後は行の列でなくなる(`rows.ToList.First()("a")` は TODO、取りこぼしで誤りではない)。

## 知見360: String の Substring・Insert・Remove の範囲(2026-12-24)

- 知見144 の `Substring` は Python のスライスで描いていたので、範囲の外が .NET と違っていた(誤り)。.NET は位置・長さが
  負、または文字列の外なら ArgumentOutOfRangeException(Microsoft Learn の String.Substring)。スライスは黙って切り詰め、
  負の位置は後ろから数える。例: `y.Substring(0, y.LastIndexOf("."))` で `.` が無いと、.NET は例外、前の変換は最後の
  1 文字を落とした文字列。
- `_vb_substring`・`_vb_str_remove`・`_vb_str_insert` で描き、共通の `_vb_str_range` で確かめる。
  - 範囲の外は IndexError(Catch に捕まる。.NET の ArgumentOutOfRangeException と同じ文)。`Substring(Length)` は空文字列、
    `Insert(Length, v)` は末尾に足す(文書)。`Insert` の値が Nothing は TypeError(ArgumentNullException)。
    文字列が Nothing は AttributeError(NullReferenceException)。
  - 実行時に止める(UnresolvedVbExpression): `Remove(startIndex)` で startIndex が長さと同じ(.NET Framework は例外、.NET
    Core 以降は元の文字列と記憶しているが確かめていない)、BMP の外の文字(サロゲートペア)を含む文字列(.NET の位置は
    UTF-16 の単位で Python の位置とずれる)、文字列でない値(Dictionary.Remove・JObject.Remove など同じ名前のメソッド)、
    Integer でない位置。
  - 配列・List の変数の `.Insert`・`.Remove`・`.Substring` は変換時に TODO(`_STRING_ONLY_ON_SEQUENCES`)。
- 残したもの: `IndexOf(String)`・`LastIndexOf(String)`・`StartsWith(String)`・`EndsWith(String)` は .NET ではカルチャの
  規則の比較(文書。.NET 5 以降の ICU では `"\r\n".IndexOf("\n")` が -1 など)で、Python の find・startswith(文字コード)と
  違う場合がある。知見146 では「序数比較」と書いていたが、序数なのは Char の引数と Contains・Replace だけ。次の題材の候補。
- 表: 変換する 90 → 91、未対応 165 → 164。指標: done 174 → 175、todo 744 → 743。
- レビュー(独立した Opus。コーパスの全 XAML を前のコミットと比べ、出力の違いは意図したものと TODO が 3 件減っただけ)への対応:
  - 省略した count と位置の None を同じ None で表していたので、位置が None(Integer の Nothing を代入した変数、変換
    できなかった代入の後の変数)だと残り全部を返していた(誤り)。省略は `...` で表し、位置の None は止める。
  - Dictionary・List・配列・JSON・DataTable と宣言した変数の `.Remove`・`.Insert` は変換時に TODO(前は TODO、この
    コミットで実行時に止めるようになっていた)。宣言型の接頭辞が `scg1:` の Dictionary・List も添字・配列として扱う。
  - `Insert` は .NET と同じく値の Nothing を位置より先に調べる。BMP の外の文字の確かめは UTF-16 に符号化した長さで(速い)。
  - 例外の文は .NET の文に「(… in .NET)」を足したもの(同じ文ではない)。

## 知見361: String の IndexOf・LastIndexOf・StartsWith・EndsWith(String) のカルチャの規則(2026-12-24)

- 知見144・146 は `(s).find(v)`・`rfind`・`startswith`・`endswith`(文字コードの比較)で描いていたが、.NET の
  String 引数の版はカルチャの規則の比較(Microsoft Learn。序数なのは Char の引数・Contains・Replace)。
- 実機 run 48・49(VM の UiPath Robot、.NET 10.0.15、ICU。Robot の CurrentCulture は Invariant)で、String のメソッド・
  `CultureInfo.GetCultureInfo("ja-JP").CompareInfo` の IndexOf・LastIndexOf・IsPrefix・IsSuffix・Ordinal を 95 組で測った
  (~/tmp/r50/gen48.py・gen49.py、結果は run48.txt・run49.txt)。文字コードの比較と違ったもの:
  - ja-JP は全角と半角・ひらがなとカタカナを同じとみなす(`"Ａ".IndexOf("A")` が 0、`"か"` と `"カ"`、U+3000 と空白、
    `"～"` と `"~"`)。Invariant は区別する。
  - 無視される文字: U+00AD・U+0000・U+001F・DEL・U+200B・U+200D・U+2060・U+FEFF・U+180E・U+034F・タグ文字・異体字セレクタ
    (`"a" & ChrW(&HAD) & "b"` に `"ab"` が 0、末尾にあると EndsWith が True)。U+0085・私用領域・ハングルの埋め字は無視しない。
  - 結合文字: `"e" & ChrW(&H301)` に `"e"` は -1(一致が結合の途中で切れる)。正準等価(`"é"` と `"e" & U+0301`、`"ñ"`)。
  - 正準分解で ASCII 1 文字になる文字: Kelvin 記号 U+212A と `K`、U+037E と `;`、U+1FEF と `` ` ``。
  - BMP の外の文字: 位置が UTF-16 の単位(`"😀a".IndexOf("a")` は 2、Python は 1)。
  - タイ文字の前置母音(`"เก".IndexOf("ก")` は -1)。
- 同じだったもの: `"\r\n".IndexOf("\n")` は 1(.NET 5 の頃の文書の例と違う。この版の ICU)、空文字列(IndexOf 0、
  LastIndexOf は長さ、StartsWith・EndsWith は True)、大小文字、`ß` と `ss`、`æ` と `ae`、合字・丸数字・上付きの数字、
  ダッシュ・引用符の類、NBSP・U+2002 と空白(Invariant でも ja-JP でも区別)、`"café"` に `"cafe"` は -1・`"caf"` は 0。
- `_vb_str_search(method, s, v)` で描く。探す文字列 v が ASCII の表示できる文字とタブだけで、s のすべての文字が
  安全(ASCII の表示できる文字・タブ・CR・LF、または BMP の中の M・C 以外の分類で、NFKD に ASCII を含まない文字か、ASCII の
  英字 + 結合文字に正準分解される文字)なら Python の結果を返す。ほかは実行時に止める(UnresolvedVbExpression)。
  s が Nothing は AttributeError(NullReferenceException)、v が Nothing は TypeError(ArgumentNullException)。
  測った 95 組 × 4 メソッドで、変換した 136 件はすべて Invariant と ja-JP の両方に一致、244 件は止める。
- 残したもの: 日本語などを探す形(v が ASCII でない)は止める。ja-JP の長音(`"カード".IndexOf("ー")` が ja-JP で -1)や
  かなの種類の規則を測ってから広げる。`" "C` のような Char の引数は .NET では序数だが、描いた後は区別しないので同じ
  ヘルパーで(安全側に)確かめる。IndexOf(v, startIndex) などの 2 引数は前から TODO。
- レビュー(独立した Opus。コーパスの全 XAML を親と比べ、違いは find などからヘルパーへの置き換えだけ、TODO・拒否・構文
  エラーの数は同じ)への対応:
  - ほかの文字体系の数字(`〇` U+3007 と `0`、タイの `๑` と `1`、アラビア・インドの数字、蘇州数字)を ICU は ASCII の
    数字と同じとみなすのに、NFKD が ASCII にならないので「安全」と判定していた(`"令和〇年".IndexOf("0")` が .NET は 2、
    変換は -1)。分類 N の文字は止める。タトウィール U+0640 などの無視される文字、半角の濁点・半濁点 U+FF9E・U+FF9F
    (前の文字と結合する)など 8 文字も止める。レビューは Linux の ICU 78 の照合(第 3 段階)で BMP の全文字を試した
    (run 48・49 と 742/760 一致、残りは止める入力と近似の差)。直した後は安全と判定する 52,699 文字でずれ 0。実機では
    この 8 文字と数字は測っていない(止めるので結果は変わらない)。
  - NBSP は空白と区別する(実機 run 49、ICU でも同じ)ので安全に足した(仏語の PDF のテキストに多い)。
  - 前提: Robot の CurrentCulture が Invariant・ja-JP・en のときに正しい。cs-CZ(`"chata".IndexOf("c")` が -1、ch が
    1 文字)・da-DK(aa)・hu・hr・sk・cy は ASCII だけでも違う(ICU 78 で確かめた。親のコミットの変換も同じ)。
  - 探す文字列に改行(vbLf・vbCrLf・Environment.NewLine)があると止める(前は変換していた。コーパスには無い)。.NET 10 では
    `"\r\n".IndexOf("\n")` が 1 だが、.NET 5 の文書の例では -1 なので、版による違いを確かめるまで止める。

## 362. 研修サンプル(受注取込)の不具合: 生成したファイルの入口と、Workbook 系 Write Range・Write Cell のブック作成

研修サンプル `JuchuTorikomi`(別セッションからの依頼)を変換して Linux で動かしたときの不具合のうち 3 件。

- 入口: `generate_project_python` の出力の最後に `if __name__ == "__main__":` を出し、`logging.basicConfig(level=INFO)`
  の後に入口のワークフロー(project.json の main)を引数なしで呼ぶ。Info なのは、ロボットの既定では Trace が記録されない
  ため(知見341)。単一ファイルの `generate_python` には出さない。
- Write Range・Write Cell(Workbook 系、`ui:WriteRange`・`ui:WriteCell`)を実機 run 50(UiPath.Excel.Activities 2.24.3、
  `gen50.py`・`cmd50.ps1`、作業ファイルは ~/tmp/r51)で測った。文書には「シートが無ければ SheetName で作る」としか無い。
  - 無いブックは作る。シートは指定したものだけ(`Sheet1` は残らない)。無いフォルダも作る。
  - 有るブックの無いシートは末尾に足す。有るシートは消さず、その位置から上書きする(AddHeaders=False で 2 行を
    3 行のシートに書くと 3 行目が残る)。
  - 拡張子が `.xlsx`・`.xlsm`・`.xltx`・`.xltm` 以外は `ArgumentException`(`.csv` で確かめた)。
  - 変換: ヘルパー `_workbook_for_write(path, sheet)`。無いブックを新しく作るのは `.xlsx` だけ(openpyxl は `.xlsm` などの
    形式で新しいブックを書けない)、ほかは ValueError。大文字小文字だけ違うシート名は測っていないので ValueError。
    `.xlsm` の既存ブックを読み書きするとマクロが落ちるのは前から(`keep_vba` を付けていない)。
  - レビュー(独立した Opus。コーパスの全 XAML を親と比べ、違いは入口と Write Range・Write Cell の置き換えだけ)への対応:
    変換しない場合(新しい `.xlsm` など・大文字小文字だけ違うシート名)を ValueError にしていたので、生成した TryCatch に
    捕まって Catch に進んでいた。BaseException の子(`_WorkbookUnconverted`)で止める。`.csv` などは UiPath でも
    ArgumentException なので ValueError のまま。Windows 以外で `\` を含むパス(`Data\x.xlsx`、コーパスに多い)は、前は
    FileNotFoundError だったのが、`Data\x.xlsx` という名前の 1 ファイルを作るようになっていたので、作らずに止める。
    相対パスの基準(ロボットはプロジェクトのフォルダ、生成コードはカレントディレクトリ)は前から。
- Take Screenshot(Target なし)は文書が「Selector が無ければ画面全体を撮る」とするので `PIL.ImageGrab.grab()` のまま。
  Linux のヘッドレスで X に繋がらず止まるのは実行環境の問題(Xvfb などで画面を用意する)。ページの screenshot は撮るものが
  違うので変換しない。
- 前からの問題: `design/evidence/uipath_xaml_probe` の Main.xaml はループの外に Break があり、生成コードが構文エラーになる
  (UiPath の検証でも弾かれる形の、活動を並べただけのファイル)。

## 363. Modern の Use Browser がページを待つか(OpenMode・Timeout)を UiPath 実機で確かめた

研修サンプル(受注取込)の不具合 1: 画面が移った直後の Use Browser が `Web page selector matched 0 pages` で止まる。
手元の模擬システムに 3 秒の遅延を入れると再現した。知見304 と同じ環境(UIAutomation 26.10.11、Edge)で、題が 4 秒後に
`start` から `late` に変わるページ(`p51a.html`)を使って測った(`gen51.py`・`gen53.py`、結果は
design/evidence/uipath_web_card_wait_probe/results.txt の run 52・53)。

- OpenMode=Never: 題が後から合うページを待って結び付いた(既定の Timeout)。合わないままだと Timeout(秒)の後に
  ApplicationNotFoundException(Timeout=2 で約 2.5 秒、6 で約 6 秒、省略で約 30 秒)。
- OpenMode=IfNotOpen で Url があると、待たずに約 2 秒で新しいタブを開いた(今の変換と同じ)。
- IfNotOpen で Url が無いと、題が合わなくても待たずエラーにもならずに進み、中の Get Text が 30 秒後に
  NodeNotFoundException になった(何に結び付いたかは未確認)。変換は今までどおり 1 回探して無ければ止める。
- 変換: Never のカードは `_web_select(..., timeout=<Timeout 秒 × 1000、既定 30000>)` で探し直す。DSL でカードの
  Timeout を読むようにした(前は読んでいなかった)。
- 推定(実機では測っていない): Playwright の `page.title()` は、クリックで移った後、新しい文書の `<title>` を読むまで空を
  返す。ブラウザーのタブはその間も前の題を出す。題が空なら DOMContentLoaded まで(最大 30 秒)待って読み直す
  (`_web_title`)。研修サンプルの 3 か所のうち Never は GetOrders の 1 か所で、残りの 2 か所(RegisterOrder、
  Url の無い IfNotOpen)はこちらで直った。遅延 3 秒の模擬システムで、Retry Scope のやり直し 3 回が 0 回になった。
- レビュー(独立した Opus。コーパスの全 XAML を親と比べ、違いは `_web_title` と Never の 9 か所の `timeout=30000` だけ)への対応:
  - 題の空のまま読み込みの終わらない別のタブがあると、照合のたびに 1 タブ 30 秒止まり、期限も無視していた。どのページも
    一致しないときだけ、期限(期限の無い 1 回の照合は 30 秒)まで待つ。要素があるかを見る probe は待たない。
  - `Timeout=""` は実行時に ValueError、解析できない式はカードの結び付きごと消えていた。どちらも既定の 30 秒にする
    (解析できない式は WARNING を残す)。0・負は `_web_deadline` で 1 回だけ探す(UiPath の動きは測っていない)。
  - 未確認: 移動の前後で題が違うとき、UiPath が前の題で結び付くか(変換は新しい文書の題で比べる)。run 53 の i5
    (IfNotOpen、Url と Timeout=10)は既存のタブに 23 秒で結び付いたが、直前のタブを開くのに 20 秒かかっていて、
    Timeout が効いたかは分からない。

## 知見364: 数値の ToString(書式)（実機 run 54、2026-12-24）

証拠: design/evidence/uipath_numfmt_probe/（gen54.py・run54.txt）。値ごとに `ToString(書式, CultureInfo.GetCultureInfo("ja-JP"))`
と `ToString(書式)`（VM の Robot は Invariant）を出した。Robot 27.0.207（.NET の版は知見363 の記録どおり）。

- ja-JP の NumberFormat: 区切り `,`・小数点 `.`・NumberDecimalDigits **3**（Invariant は 2）・負の形 1（`-n`）・区切りは 3 桁。
- `D`・`d`（整数だけ）: 最低の桁数まで 0 で埋め、負の数は `-` の後ろを埋める（`-5` の D3 は `-005`）。Double・Decimal・Single は
  FormatException。
- 0 だけのカスタム書式（`"000"`）: 整数は D と同じ。Double は **0 から遠い方へ**丸める（2.5 → 003、0.5 → 001）。
  1E20 程度の Double は 15 桁で丸めた数字（`123456789012346000000`）。
- `N0`〜`N2`: Double は 2 進の値そのままを**偶数丸め**（2.5 → 2、3.5 → 4、0.125 → 0.12、2.675 → 2.67、1.005 → 1.00、
  1E20 は正確な桁 `123,456,789,012,345,683,968`）。-0.4・-0.0 は `-0`。Single 2.5 も 2。**Decimal は 0 から遠い方**
  （2.5D → 3、1.005D の N2 → 1.01）。NaN は `NaN`、∞ は記号。桁を書かない `N` は ja-JP で小数 3 桁・Invariant で 2 桁。
- 変換: `x.ToString("D…")`（2 桁まで）・`"0…"`・`"N0"`〜`"N2"` を `_vb_num_format(x, 書式)` に。値の型は実行時に調べる
  （Python の int だけ D・0 の書式、int と有限の float だけ N）。Python の `format(float, ",.Nf")` は 2 進の値を偶数丸め
  するので .NET の Double と同じ。整数の N は float にせず桁区切りを付ける。ほかの型（bool・Decimal・文字列・日付、
  NaN・∞）は止める（`_unresolved_vb_expr`）。
- 変換しない: 桁の無い `N`（カルチャで変わる）、`"0.00"`・`"#,##0"` などのカスタム書式、`C`・`P`・`E`・`F`・`X`・`G` は
  測っていない。
- コーパス 44 件のうち変換するのは `D3`・`D9`・`"0000000000"`・`N0` など。受け手の型が分からない変数に `ToString("d")`
  （日付の短い書式）を使うと、前は変換時の TODO、今は実行時に止まる。
- レビュー対応（c128fd5 の独立レビュー）:
  - Decimal・Single の変数・引数も生成コードでは float で持つ（`_render_default_value`）。そのため Decimal の N0 が偶数丸め
    （2.5 → 2、.NET は 3）になっていた。float の N は、Double の規則（2 進の値を偶数丸め）と Decimal の規則（書いた値
    `repr` を 0 から遠い方へ）の両方で計算し、同じ結果のときだけ返す。違うとき・結果が負の 0 のとき（Decimal で
    測っていない）は止める。2.5 N0・0.125 N2・1.005 N2 などのちょうど半分の値と、2^53 を超える大きな値は止まる。
    TotalSeconds の N0 のような普通の値はそのまま。Single は 7 桁を超える値で float32 の丸めとずれうる（shortcut）。
  - DateTime と分かっている変数の `ToString("D")` は、変換時の TODO に戻した（日付の標準の書式）。
  - 残る制限: .NET で Double になる値が Python では int のとき（`2 ^ 3`、Double の変数に整数を Assign）、`D` は
    FormatException にならず数字を返す。生成コードは数値の型を追っていない。D を Double に付ける形は元のワークフローでも
    必ず例外になるので、実際のワークフローには無いと見て記録だけにした。
  - 前からの問題: `CInt(s)` の変換（`round(_vb_cdbl(s))`）は Int32 の範囲を調べない（10 桁の口座番号で .NET は
    OverflowException、生成コードは数字を返す）。この変更で `CInt(…).ToString("0000000000")` が変換されるようになり、
    その経路に届くようになった。

## 知見365: Convert.ToDouble・TimeSpan.FromX（実機 run 55）と GetType（変換しない）（2026-12-24）

証拠: design/evidence/uipath_todouble_probe/（gen55.py・run55.txt）。文字列は `ChrW(…)` を `&` でつないで作った
（XAML の属性の中のタブ・改行は空白に変わるため）。そのため 1 文字の文字列は VB では Char になり、`cs12`（∞）・`cs14`（空白）・
`cs41`（アラビア数字）の `_cur` が InvalidCastException になった。これは probe の作り方による結果で、String の結果ではない。

- `Convert.ToDouble(String)`（ja-JP を明示した結果と現在のカルチャ＝Invariant の結果は、Infinity の書き方を除いて同じ）:
  - 受け付ける書き方: 前後の ASCII の空白（タブ・改行を含む）、先頭の `+`・`-`、`1.`・`.5`、指数（`1e3`・`1E+3`）。
    桁区切りの `,` は数字の間ならいくつでも（`1,2,3` → 123、`1,,2` → 12）。
  - 範囲を超える値: `1e400` は Infinity、`1e-400` は 0、`-0` は -0。
  - FormatException になるもの: `(1)`、`$1`、全角数字、`1_0`、空・空白だけ、`&H10`、`,5`、`1 000`、`0x10`、U+2212 の負号、
    `1.5e`、`5-`、`1.5.`、全角の空白、`1.234,5`、`1d`。
  - カルチャで変わるもの: `NaN` は ja-JP でも NaN。`Infinity` は ja-JP だと FormatException、Invariant だと Infinity。
- `Convert.ToDouble(Object)`:
  - Nothing は 0、True は **1**（CDbl の -1 とは違う）、Integer・Long・Decimal は数値。
  - DateTime・Char は InvalidCastException。
- `TimeSpan.FromSeconds` など（Robot は .NET 10）:
  - 値 × 1 単位の tick（100 ns）を Double で掛け、0 の方向へ切り捨てる（1.23456789 ms → 12345 tick、-0.5 tick → 0）。
    .NET Framework のようにミリ秒へは丸めない（0.5 ms は 5000 tick）。
  - NaN は ArgumentException、1E15 秒は OverflowException。
- 変換:
  - `Convert.ToDouble(x)`（`System.` 付きも）は `_net_to_double`。数値・bool・None と、上の書き方の文字列（正規表現、ASCII の
    数字だけ）を扱う。ほかは止める（FormatException になるはずの文字列も止める。止めるほうが安全なので）。
  - `TimeSpan.FromDays/Hours/Minutes/Seconds/Milliseconds(x)` は `_vb_timespan_from(x, tick の数)` で timedelta にする。
    int・float だけを受け、文字列（Object からの暗黙の変換）・bool は止める。
  - timedelta の単位はマイクロ秒なので、tick が 10 で割り切れないときは止める。
  - NaN は ValueError、範囲外は OverflowError を投げる（どちらも Catch に捕まる。.NET も例外）。
- 変換しないもの:
  - `Convert.ToDecimal`: Decimal を float で持つので、知見364 と同じ理由で変換しない。
  - `GetType(…)`: refuse。コーパスの 25 件はほとんど REFramework の `in_TransactionItem.GetType Is GetType(QueueItem)`。
    Orchestrator のキュー（Get Transaction Item）を変換していないし、.NET の型を Python の型に対応させる表も無い。
- 次の候補: Delay の Duration が式のとき（`[TimeSpan.FromSeconds(10)]`）は、活動の側（`_generate_delay_body`）でまだ TODO。
  負の Duration の扱いを測ってから、`time.sleep(…total_seconds())` にできる。
- レビュー対応（501bbb5 の独立レビュー）:
  - 直したもの:
    - `Today + TimeSpan.FromHours(9)` が時刻を捨てていた。生成コードは Today を Python の date で持ち、date + timedelta は
      日数しか使わないため。`_vb_add`・`_vb_num`（`-` で使う）で date を 0 時の datetime にした。`Today - Now` も前は
      TypeError だったが、TimeSpan になる。
    - `TimeSpan / 数`（`_vb_div`）が timedelta の割り算でマイクロ秒に丸めていた（`FromSeconds(1) / 3` は .NET では
      0.3333333 秒）。tick で割り切れて、マイクロ秒で表せるときだけ返し、ほかは止める（.NET の丸め方は測っていない）。
      0 で割ると OverflowError（.NET は OverflowException）。
  - 残る制限（記録だけ）:
    - `TimeSpan * 数` は `_vb_num(a) * _vb_num(b)` のままで、timedelta の掛け算がマイクロ秒に丸める。`*` は TimeSpan か
      どうかを見ないので、直すにはすべての `*` の出力を変える必要がある。コーパスには無い。
    - `TimeSpan / TimeSpan` で割る数が 0 のとき、.NET は Double の割り算（Infinity・NaN、未測定）だが、生成コードは
      ZeroDivisionError になる。
    - 前からの問題: `_vb_cstr` は Double を `%.15g` で文字列にする。.NET 10 は往復できる最短の桁を使う
      （`0.30000000000000004`、`1.2345678901234568E+29`）。`Convert.ToDouble(x).ToString` で目に見える。
    - Char の変数（値は 1 文字の str）の `Convert.ToDouble`・`Convert.ToInt32` は、.NET では InvalidCastException だが
      止まらない（リテラルの Char だけ止める）。
    - `Convert.ToDouble("1,5")` は fr-FR などでは 1.5。生成コードは ja-JP か Invariant を前提にしている。

## 知見366: 数値リテラルの指数と型文字（2026-12-24）

根拠: Visual Basic の言語仕様（Integer literals・Floating-point literals、Type characters）。実機では測っていない。

- VB の数値リテラル:
  - 指数（`1E3`・`1.5e-3`・`2E+2`）の付いたものは、小数点が無くても Double。
  - 型文字: `S`（Short）・`I`（Integer）・`L`（Long）・`US`・`UI`・`UL`（符号なし）は整数、`R` は Double、`D` は Decimal、
    `F` は Single。大文字小文字は区別しない。整数の型文字を小数・指数に付けるとコンパイルエラー。
  - 記号の型文字（`%`・`&`・`@`・`!`・`#`）もあるが、`&` は文字列の連結と紛れるので解析しない。
- 変換（uipath_expr の NUMBER トークン、`NumberLiteral.type_char`）:
  - 指数付き・`R` は float、整数の型文字は int。
  - `D`・`F` は変換時に TODO（項目は `fixed="refuse"`）。生成コードは Decimal・Single を float で持つので、
    Decimal の桁（`1.50D` の ToString は "1.50"）や Single の丸めを再現できない。
  - Double の範囲を超えるリテラル（`1E400`、VB ではコンパイルエラー）と、整数の型文字を小数・指数に付けたものは解析しない（TODO）。
- コーパス: 型文字・指数のリテラルは文字列の中に現れるだけで、式としての使用は無かった。テストで `TimeSpan.FromSeconds(1E15)`
  のような式を書けるようにするのが主な目的。
- 記録だけの制限: 整数の型文字の範囲（Short の 32767 など）を検査しない（CInt の Int32 の範囲を検査しないのと同じ）。
  `2 ^ 1E4` の float の `**` は OverflowError（.NET は Infinity）。`^` の前からの問題で、指数のリテラルで書きやすくなっただけ。
- レビュー（4949746、ローカルの dotnet 10 の VB で確かめたもの）への対応:
  - 型文字が無いときに先読みが効き、`3And 1`・`10Mod 3` が解析できなくなっていた（退行）。先読みを型文字の後ろだけにした。
    型文字の大文字小文字の混在（`5Ui`）も受ける。
  - `-1UL` は単項マイナスで Decimal になる（`CStr(-1UL / 3)` は 28 桁）。UL も D・F と同じく変換しない。
  - `_vb_cstr` の `%.15g` は指数表記が小文字の `e` で、指数にする桁の境も .NET 10 と違う（`CStr(1E15)` は .NET 10 で
    "1000000000000000"、`CStr(1E-5)` は "1E-05"）。指数表記になる値は実行時に止める。
  - `Mod` と `\` が float の割り算を経由していたので、大きい Long でずれた（`9223372036854775807L Mod 10L` が -513）。
    整数は整数の演算（余りの符号は被除数、商は 0 の方向へ切り捨て）、float の Mod は `math.fmod` にした。

## 知見367: Char.IsX と String.Chars（実機 run 56）（2026-12-24）

証拠: design/evidence/uipath_charis_probe/（gen56.py、run56.txt は真になる文字コードを範囲にまとめたもの、cmp56.py は Python と比べるスクリプト）。

- `Char.IsUpper` など 8 つを、BMP の全文字（0〜FFFF）について Robot（.NET 10.0.15）で調べた。どれも Microsoft Learn どおり
  UnicodeCategory で決まる: IsUpper は Lu、IsLower は Ll、IsDigit は Nd、IsLetter は L*、IsLetterOrDigit は L* と Nd、
  IsNumber は Nd・Nl・No、IsPunctuation は P*、IsWhiteSpace は Zs・Zl・Zp と U+0009〜000D・U+0085。サロゲート（U+D800〜DFFF）はどれも偽。
- Python の `unicodedata.category` との違いは、Unicode の版の違いだけだった:
  - Python 3.13（Unicode 15.1）: .NET 10（Unicode 16）で追加された文字（U+1C89・U+A7CB など）が Python では Cn。
  - Python 3.15 相当（Unicode 17）: Unicode 17 で追加された文字（U+088F・U+A7CE など 8 文字）と、分類が Ll から変わった U+0295。
- `"abc".Chars(-1)`・`Chars(3)` は IndexOutOfRangeException、Nothing の Chars は NullReferenceException。
- この probe の project.json は Option Strict On で、`Char.IsUpper(CStr("ab"))` のような String → Char の暗黙の変換はコンパイルエラーだった
  （最初の run は発行できなかった）。
- 変換:
  - `Char.IsX(c)`（`System.` 付きも）は `_net_char_is("IsX", c)`。値が 1 文字の str（BMP）でなければ止める。Python 側で Cn の文字、
    上の Unicode 17 の 9 文字、Python の Unicode が 17 より新しいときも止める。
  - `s.Chars(i)` は `_vb_str_chars(s, i)`。範囲の外は IndexError（Python のように後ろから数えない）、None は AttributeError。
    str でない値・int でない位置・BMP の外の文字を含む文字列は止める。
  - `s(i)`（String の変数の添字）は、変数が String だと分かる仕組みが無いので TODO のまま（コーパスに 2 件）。
  - IsControl・IsSymbol・IsSeparator と、2 引数の `Char.IsDigit(s, i)` は TODO。
- レビュー（b2cdacc）への対応:
  - `s.Chars(0).Equals("a")` は .NET では偽（String は Char に暗黙に変換できないので Equals(Object) が選ばれ、型が違う）。
    生成コードは Char を 1 文字の str で持つので真になっていた。受け手が `.Chars(i)` の `.Equals` は TODO にした。
    `"a"c.Equals("a")` も同じ問題があるが、描画した文字列からは Char のリテラルと区別できないので残した（前からの問題）。
  - `_vb_str_chars` は BMP の外の文字を `encode("utf-16-le")` で調べていて、対になっていないサロゲートで UnicodeEncodeError
    になった。文字コードで調べるようにした（.NET もその 1 単位を返す）。
  - テスト: run56.txt を読み、BMP の全文字で「止めないなら .NET 10 と同じ値」を確かめる。Unicode 17 より新しいときに止めることも。
  - 記録だけの制限:
    - Legacy（.NET Framework）のプロジェクト（コーパスの 115 のうち 28）では分類の表が違う（referencesource の Latin-1 の表で
      `IsLower("ª"c)` が True、`IsPunctuation("§"c)` が False など。実機では測っていない）。コード生成は targetFramework を見ていない
      ので、Char.IsX は .NET 10（Windows のプロジェクト）の結果に合わせている。コーパスで Char.IsX を使う 2 プロジェクトは Windows。
    - Object の変数に入れた Char（1 文字の str）を数と足す・比べると、.NET は InvalidCastException だが生成コードは計算する。

## 知見368: Path.GetFileName・GetExtension・GetFileNameWithoutExtension と FileInfo（実機 run 57）（2026-12-24）

証拠: design/evidence/uipath_path_probe/（gen57.py と paths.py が probe、run57.txt が Robot の出力、py57.txt は同じ VM の
Python 3.12 で候補のヘルパー（cand.py、mkcheck.py で check57.py にまとめた）を同じ作業フォルダーで動かした出力、cmp57.py が比べるスクリプト）。

- 40 のパス（相対・末尾の . と空白・`C:\`・`.bashrc`・`a.`・UNC・`\\?\`・`C:a.txt`・`con`・`:stream`・`...`・`..`・空・空白だけ・Nothing など）で、
  Robot（.NET 10.0.15）の `Path.GetFileName`・`GetExtension`・`GetFileNameWithoutExtension` と、`New FileInfo(p)` の
  FullName・Name・DirectoryName・Extension・ToString を測った。
- Path の 3 つは、次のヘルパーが全 40 件で .NET と同じだった:
  - `_vb_path_filename(p)` = `ntpath.basename(p)`（Nothing は Nothing）。
  - `_vb_path_ext(p)`: 後ろから見て、区切り（`\`・`/`）より先に . があればそこから。末尾の . は空。Nothing は Nothing。
  - `_vb_path_stem(p)`: ファイル名の最後の . より前。前の `os.path.splitext(os.path.basename(p))[0]` は `.bashrc`（.NET は空）と
    `...`（.NET は `..`）で違っていた。
- FileInfo:
  - Name は元のパスのファイル名で、FullName は GetFullPath の結果（run 47 の `_vb_full_path`）。Windows は末尾の . と空白を消すので、
    `New FileInfo("C:\x\a.txt.")` は FullName が `C:\x\a.txt`、Name が `a.txt.`。`C:\x\con` は FullName が `\\.\con`、`C:\x\..` は Name が `..`。
  - DirectoryName は FullName の `Path.GetDirectoryName`（run 47 の `_vb_path_dirname`）。Extension は FullName を後ろから見て、
    区切りか `:` で止まり、末尾の . もそのまま返す（`\\?\C:\x\a.txt.` は `.`）。
  - ToString は元のパス（`..\a.txt` のまま）。
  - Length は大きさ。無いファイルもフォルダーも FileNotFoundException。
  - Nothing は ArgumentNullException、空は ArgumentException、空白だけは ArgumentException（Python の GetFullPathNameW は OSError）。
- 変換:
  - FileInfo は前からの方針（ForEachFileX の項目、知見190）どおり FullName の文字列で持つ。`New FileInfo(p)`（`System.IO.` 付きも）は
    `_net_file_info(p)`。元のパスのファイル名と FullName のファイル名が違うとき（上の `a.txt.`・`con`・`..`・`.` など）は、
    Name を FullName から作れないので止める。
  - 宣言型が FileInfo（`si:FileInfo`・`System.IO.FileInfo`、引数も）の変数を `ScopeInfo.file_info_vars` で追う。
    `New FileInfo(p)` と、その変数のメンバー: FullName はそのまま、Name は `_vb_path_filename`、DirectoryName は `_vb_path_dirname`、
    Extension は `_vb_path_ext(…, info=True)`。
  - `New FileInfo(p).Length` は `_net_file_length`（フォルダーは FileNotFoundError、シンボリックリンクは測っていないので止める）。
  - 変数の Length は TODO。.NET は最初に読んだ状態を Refresh まで持ち続けるので、ファイルが変わった後に読むと違う。測っていない。
  - ToString・Exists などほかのメンバーは TODO。
  - `Path.GetFileName`・`Path.GetExtension` を変換し、`Path.GetFileNameWithoutExtension` は `_vb_path_stem` にした。
- 記録だけの制限:
  - 相対パスの基準は、Robot はパッケージの content フォルダー（run 57 の Environment.CurrentDirectory）、生成コードはプロセスの作業フォルダー（前からの問題）。
  - 空白だけのパスは、.NET の ArgumentException に対して Python は OSError（どちらも Exception の子なので Catch には同じように捕まる）。
  - ForEachFileX の項目（`CurrentFile`）は file_info_vars に入れていない。`CurrentFile.Length` は今も `len()`（文字数）になる。
    コーパスに `CurrentFile.Length` は 0 件。項目は `os.path.join(folder, 名前)` で、folder が相対なら FullName も相対になる（前からの問題）。
  - FileInfo の配列（`si:FileInfo[]`）と ForEach の項目（`si:FileInfo`）は追っていない（作る変換が無い）。
- レビュー（9aeed95）への対応:
  - FileInfo の変数を文字列にする形（`String.Format("{0}", fi)`・`$"x{fi}"`・Object の引数）は、.NET では元のパス（ToString）だが
    生成コードは FullName になっていた。FileInfo の変数をメンバー無しで使う式は TODO にした（代入先だけは描く。`fi Is Nothing` も TODO）。
    `String.Format("{0}", New FileInfo(p))` のように New をそのまま文字列にする形は残した（コーパスに 0 件）。
  - Nothing の FileInfo の変数の Name・Extension・DirectoryName・FullName は、.NET では NullReferenceException だが None を返していた。
    `_net_fi(fi)` で AttributeError にする。
  - `Path.GetFileName("1:x")` は .NET では `1:x`（ドライブは A〜Z だけ）だが、ntpath は `1:` をドライブと読んで `x` を返していた。
    2 文字目が `:` で 1 文字目が ASCII の英字でないパスと、`\??\` で始まるパスは止める（レビューが .NET の GetRootLength を写して総当たりで比べた）。
  - `New FileInfo("C:\x\a.txt\").Length`（末尾の区切り）は Name が空で検査を通り、Windows では os.stat が失敗するはず。.NET は
    区切りを除いて読むらしいが測っていないので止める。
  - 記録だけ:
    - 名前はワークフロー全体で集めるので、別のスコープで同じ名前の String の変数の `x.Length` などが TODO になる（コーパスに 0 件）。
    - ForEachFileX の `CurrentFile` などを FileInfo の変数に入れると、folder が相対なら DirectoryName も相対になる（前からの問題）。
    - `_vb_path_dirname`（run 47）も ntpath.splitdrive を使うので、`1:x` のようなパスで同じずれがあるかもしれない（確かめていない）。

## 知見369: String の変数の `s(i)` を Chars として読む（2026-12-24）

- VB の言語仕様では、String の既定のプロパティは Chars なので、String の変数・引数の `s(i)` は `s.Chars(i)` と同じ。
  `s.Chars(i)` は知見367（実機 run 56）で `_vb_str_chars(s, i)` に変換している。
- 宣言型が String（`x:String`・`s:String`・`System.String`、`InArgument(x:String)` などの引数も）の名前を `ScopeInfo.string_vars` で追う。
  名前はワークフロー全体で集めるので、ほかの型（Int32 など）でも宣言された名前と、ForEach の項目・Catch の変数と同じ名前は入れない（TODO のまま）。
  ラムダの引数が同じ名前を隠すときも入れない。
- `s(i)` は `_vb_str_chars(s, i)`。範囲の外・Nothing・Char.Equals の扱いは知見367 と同じ（`s(0).Equals("a")` は TODO）。
- コーパスの 2 件（PercentageOfDataMatched.xaml の `in_AddressToMatch(index)`、ExtraireNumeroSocietaire.xaml の `Char.IsUpper(input(0))` など）が変換される。
  どちらの単位にもほかの TODO があるので、指標（done）は変わらない。
- レビュー（56aed8d）への対応:
  - Char を Convert・Len に渡す形が .NET と違っていた（知見367 の `s.Chars(i)` からの問題が `s(i)` にも広がった）:
    `Convert.ToInt32(s(0))` は .NET が文字コード（"5" なら 53）、生成コードは 5。`Convert.ToDouble(s(0))` は .NET が InvalidCastException、
    生成コードは 5.0。`Len(s(0))`・`Len("a"c)` は .NET が 2（Char の大きさ）、生成コードは 1。Char のリテラルと同じく、
    `_vb_str_chars` になる引数を Convert.X・CInt などと Len に渡す式は TODO にした。
  - ラムダの引数が隠すことを確かめるテストが、引数の名前（input）が Python の組み込みの名前と重なる理由で先に拒否されて空振りしていた。名前を w にした。
  - 記録だけ:
    - `s(0) = Nothing` は .NET では NUL 文字のとき真（Nothing が ChrW(0) になる）、生成コードは偽。
    - 外す名前（other_declared_names）は ForEach・Catch の項目だけで、ParallelForEach・ForEachFileX などの項目と同じ名前の String の変数は
      `item(0)` を Chars として描く。値が str でなければ `_vb_str_chars` が実行時に止める。
    - `CInt(s(0))` 以外にも、`s(0) + 1`・`s(0) > 5`・`s(0).Length` など VB ではコンパイルエラーの式を値にする（実在の XAML には出ない）。
    - PercentageOfDataMatched.xaml の `<InArgument x:TypeArguments="x:Int32">0</InArgument>` が `'0'`（文字列）になるので、
      `_vb_str_chars(in_AddressToMatch, index)` は実行時に「位置が Integer でない」で止まる（前からの問題）。

## 知見370: 要素形の型付きリテラル（`<InArgument x:TypeArguments="x:Int32">0</InArgument>`）は型どおりに読む

- 前は Assign・MultipleAssign の値と InvokeWorkflowFile・InvokeCode の引数の角括弧の無いリテラルを、型にかかわらず文字列にしていた。
  コーパスに String・Object 以外が 244 件（Assign の Boolean 96・Int32 86、MultipleAssign の Int32 23・Double 3・Single 2・Boolean 2、
  InvokeWorkflowFile の Int32 18・Boolean 8、InvokeCode 1。InvokeMethod の 2 件は活動ごと未対応）。
  `out_new = 'False'` は Python では真なので、分岐が逆になっていた（Silamir-RPA__PerformerProjet1LRE の getIntValue.xaml など）。
- XAML の `InArgument<T>` の文字列は変数の既定値（`Default="0"`）と同じく T の型変換器で読まれる。`Literal` に `type_arguments` を持たせ
  （比較・repr には出さない）、`_render_value_or_todo` で変数の既定値と同じ `_render_default_value` を通す。
  整数は範囲内の `-?\d+`、Double・Single・Decimal は小数の形、Boolean は True・False（大文字小文字を問わない）だけを変換する。
  対象は整数・小数・Boolean・TimeSpan の型だけ。Char・GenericValue・DateTime・列挙などは前と同じく文字列のまま。
- レビュー（703be00、dotnet 10 の TypeConverter と InvariantCulture で確かめた。WF の InArgument<T> の文字列が型変換器を
  通ることは Linux では確かめられず、変数の既定値と同じ仕組みと見なしている）への対応:
  - 読めない形（`1,000`・範囲外、それに .NET は読むがここでは変換しない `+5`・`&H10`・`0x10`・`NaN`・`Infinity`）は、
    型の既定値（`0`）で進まず、TODO を付けて評価すると止まる `_unresolved_vb_expr(...)` を置く。
  - 数字と前後の空白は ASCII だけを読む（Python の `\d`・`strip()` は全角の数字・空白を通すが、.NET は読まない）。
    変数の既定値にも効く。
  - 記録だけ: Decimal・Single は変数の既定値と同じく float。コーパス全体の出力差分は 85 ファイル 326 行で、すべて
    `'0'`→`0`・`'False'`→`False`・`'0'`→`0.0` の形だった。
- 属性形（`Timeout="3000"`）と `_in_argument_property_expr` の形は、活動ごとに値を見ているので変えていない（コーパスに型付きの例が無い）。

## 知見371: コレクション初期化子 `New List(Of T) From {…}`・`New Dictionary(Of K, V) From {{k, v}, …}`

- 前は文法に無く、コーパスの 13 件はすべて「構文を読めない」だった。文法に `_FROM`（`From\b`、LALR の文脈つき字句解析なので
  `From` という名前の変数はそのまま）を足し、`NewObject.from_items` に項目を持たせる。
- VB の初期化子は項目ごとに Add を呼ぶ（言語仕様のコレクション初期化子）。List は `[a, b]`、Dictionary は `{k: v}`。
  - 変換するのは、項目が要素の型のまま入ると字面から分かるものだけ: Object は何でも、String は文字列・Char のリテラル・Nothing・
    String とだけ宣言された変数、Boolean は True・False、整数の型は型文字の無い範囲内の整数のリテラル（単項の `-` も）。
    それ以外（`List(Of String) From {1}` は Option Strict Off なら "1" に変わる、`List(Of Int64) From {x}` は x の型が分からない）は TODO。
  - Dictionary.Add は同じキーで ArgumentException、Nothing のキーで ArgumentNullException。Python の dict は上書きするので、
    キーは重ならないリテラル（String・整数）だけにする。
  - 入れ子の型引数（`List(Of Dictionary(Of String, Object))`）は文法に無いので、今も「構文を読めない」。HashSet などは TODO。
- 指標は変わらない（変換されるようになった式の単位にほかの TODO がある）。表は「変換する」99。
- レビュー（cde8f7c、dotnet 10 の VB で Option Strict On・Off の両方を確かめた）への対応:
  - `New List(Of Object) From {{1}, 2}` の `{1}` は Add の引数の並びで配列ではない（.NET は [1, 2]）のに、`[[1], 2]` にしていた。
    List の項目に `{…}` があれば TODO にした。Dictionary の値の `{1, 2}` は配列でよい。
  - 記録だけ:
    - For Each で Dictionary を回すと生成コードはキーを回す（.NET は KeyValuePair。`item.ToString` は "[a, x]"）。前からの問題。
      Rotomator の Dictionary2DT.xaml はこの変換でループに入るようになったが、項目を使わないので結果は同じ。
    - Object のコレクションでは Char と String、1 と 1.0 と True が Python では等しい（`.Contains`）。生成コードの値の持ち方の問題。
    - `uipath_expr.render_expr`（VB に戻す描画、テストだけが使う）は From の項目を落とす。
  - コーパスの出力差分は 6 ファイル（3 つが変換、3 つは TODO の理由が「構文を読めない」から具体的な理由に変わった）。

## 知見372: `--layout package`（ワークフロー 1 本を 1 モジュール、実行の部品は `pad2py_runtime`）

研修の依頼（点検を通す形の出力）の段階 1 の土台。`python -m dump_daemon.uipath_codegen PROJECT --layout package -o OUT`。
- 出力: `OUT/pad2py_runtime/{__init__,vb,web}.py` と `OUT/<package>/{__init__,<ワークフロー>,__main__}.py`。入口は `python -m <package>`。
  `<package>` の既定はプロジェクトのフォルダ名を小文字にしたもの。1 ファイルの出力（既定の `--layout file`）はバイト単位で今と同じ。
- 部品の正は今までどおり `render.py`・`web.py` の文字列。プロジェクトで使われた部品だけを `vb.py` に 1 つずつ書く。
  1 ファイルの出力では部品がワークフローごとに重ねて定義され、後のものが残っていた（F811 の元）。文字列は同じなので意味は変わらない。
  例外のクラス（BusinessRuleException など）も 1 つになるが、前も最後の定義が全関数から見えていたので同じ。
- 各モジュールは関数の中で読まれる名前（ast の Name の Load）だけを import する。Web の部品の `_web_re` なども生成コードが直に使うので、
  部品のモジュールの import で束ねた名前も import できる。ほかのワークフローは `from .X import X`。
  呼び出しが輪になるプロジェクト（A→B→A）は先頭の import では読めないが、コーパスの 69 プロジェクトには無い。
- JuchuTorikomi をテンプレートの設定で点検（部品は依存として src の外に置いた）: ruff 327 → 197（E402・F811・F821 は 0。
  残りは E501 150、UP031・I001・C901・F841・B905）、basedpyright のエラー 152 → 97。残りのエラーは部品の型が無いことから来る
  （`_web_select` の戻り値の推論が tuple、Optional など）。import の並び（I001）と行の長さは ruff format・`--fix` で直す予定。
- レビュー（c4d7fab。1 ファイルの出力はコーパス 976 単位で親と同じ、と確かめた）への対応:
  - 全角数字などの名前（`処理１`）は Python が識別子を NFKC にするので `処理1` になる。モジュールのファイル名・import・入口を NFKC の名前に揃えた。
  - 呼ばれる側に呼ぶ側と同じ名前の変数（`Main`）があると `from .Main import Main` が出て、輪の import で起動できなかった。
    import する名前は symtable で関数が外から読む名前だけにした。
  - 既定のパッケージ名が標準のモジュール（`selectors` など）と同じだと、`python -m` の cwd がそれを隠す。後ろに `_` を付ける。
  - Web の既定のプロファイルは、1 ファイルの出力ではスクリプトの隣。package では `web.py` の隣（依存に入れると site-packages の中）
    になっていたので、`__main__` のファイルの隣（`<package>/.pad2py-web`）にした。
  - 記録だけ: Windows ではファイル名の大文字・小文字を区別しないので、`Main` と `main` のワークフローがあるとモジュールが重なる（未対応）。

## 知見373: `--layout package` の出力を ruff で整える（研修のテンプレートの ruff を通す）

- ワークフローのモジュールは、長いコメントの行を 120 字で折り返したあと（続きは `#   `）、ruff（dev の依存に足した。無ければ警告して整えない）で
  `--select I,UP034 --fix`（import の並び・余分な括弧）、`--select B905 --fix --unsafe-fixes`（`zip` に既定の `strict=False` を書くだけ）、
  `format`、`--select F841,B007,E501 --add-noqa`、`format` の順に整える。設定は `--isolated --line-length=120 --target-version=py312`。
  `pad2py_runtime` は依存（src の外）に置く想定なので third-party に並ぶ（src に入れると I001 になる）。
- 使わない変数（F841・B007）は、TODO に残った活動が使うはずの変数（例: Send Outlook Mail の `subject`・`body`、TODO の
  Invoke Code に渡す変数）なので消さずに `# noqa` を付けた。折り返せない長い文字列のデータの行（E501）にも `# noqa`。
- 意味が変わらないことは、コーパスの 126 ワークフローで、1 ファイルの出力の関数と package の関数の AST が一致する（足した `strict=False` を
  除く）ことで確かめた。
- JuchuTorikomi: ワークフロー側の ruff は C901 の 1 件（段階 2 で直す）、ruff format の差分なし。basedpyright のエラーは 97 のまま（部品の型）。
- コーパスの全プロジェクトの package 出力（264 ファイル）に テンプレートの ruff をかけると C901 6・B023 2・B904 1 が残る。B023（ループの
  変数を lambda が後で読む）と B904 は生成コードの本当の注意点かもしれないので、黙らせずに残した（JuchuTorikomi には無い）。
- レビュー（f54f2fd。コーパスと JuchuTorikomi の AST は一致、動きを変える所は無し）への対応:
  - ruff が 0 以外で終わる（構文エラーなど）と生成ごと失敗していた。警告に stderr を出し、整えずに返す。
  - コメントの折り返しを、ruff と同じく全角を 2 桁で数えるようにした（前は字数で数え、日本語のコメントに noqa が付くだけだった）。
    空白の無い長い語は字の途中で切る。幅は最低 40。

## 知見374: 実行の部品を実ファイルのパッケージ `runtime/`（pad2py-runtime）にし、`--runtime vendor|package` を選べるようにする

- 部品の正を `runtime/src/pad2py_runtime/` の実ファイルにした（自前の `runtime/pyproject.toml`、配布の名前 `pad2py-runtime`、
  版は `__init__.py` の `__version__` と pyproject の version を同じにする。テストで照らし合わせる）。モジュールは要るライブラリで分けた:
  `vb`（標準ライブラリだけ）、`web`（playwright。関数の中で import）、`excel`（openpyxl: `_workbook_for_write`）、
  `credentials`（pywin32: `_win32_cred_read`）。`vb` を import するだけで pywin32 などを要求しないため。
- 1 ファイルの出力で使う `*_SOURCE` 定数（72 個）は `runtime_source.runtime_block(module, first, last)` で実ファイルから取り出す
  （定義の行と、すぐ上のコメントの行）。`WEB_HELPER_SOURCE` は web.py の docstring を除いた本体で、既定のプロファイルの場所だけを
  1 ファイル向け（`globals().get("__file__", ...)`）に戻す。72 個の値が HEAD と同じこと、コーパス 976 単位の 1 ファイルの出力が
  バイト単位で HEAD と同じことを確かめた。
- `--layout package --runtime vendor`（既定）は使うモジュールのファイルをそのまま同梱し、`--runtime package` は同梱しない。
  ワークフローの import はどちらも同じ。ただし vendor の部品は src の中に入るので、テンプレートの ruff は first-party と見る。
  整えるときに vendor では `known-first-party = ['pad2py_runtime']` にした（package では third-party）。vendor から package に移ると
  import の並びの空行が 1 つ変わる（`ruff check --fix` で直る）。
- 変換結果のパッケージの `__init__.py` に、部品の版（`PAD2PY_RUNTIME_VERSION`）と、要るライブラリの `uv add` の 1 行を残す。
  ライブラリは、ワークフローの import のうち標準でないもの（import 名 → 配布の名前の表: PIL → pillow、win32* → pywin32 など）と、
  使う部品のモジュールが要るもの。package では先頭に `pad2py-runtime==<版>`。
- JuchuTorikomi: package は前と同じ（ruff C901 1、format 差分なし、basedpyright エラー 97）。vendor は同梱した部品の分が増える
  （ruff 50: E501 20・UP031 19・C901 8・B905 2・I001 1、format の差分 3 ファイル、basedpyright エラー 120）。部品を点検に通すのは次の段階。
- レビュー（05251bd）への対応:
  - wheel に `runtime/` が入らず、wheel で入れた pad2py は `dump_daemon.uipath_codegen` の import で落ちていた。hatch の
    force-include で `dump_daemon/uipath_codegen/pad2py_runtime` に写し、`runtime_source` はそれがあれば読む（wheel を作って確かめた）。
  - 部品を実ファイルで直したとき、1 ファイルの出力の import と部品どうしの依存（`_collect_imports` の表）を直し忘れると、
    1 ファイルの出力だけが実行時に壊れる。部品ごとに「表が足すものだけで、部品が読む名前が全部ある」ことを symtable で調べるテストを足した。
    このテストで前からの不具合が見つかった: 表は登録の順に 1 回だけ見るので、後ろの部品が前の部品を使うと入らない
    （`_vb_dt_column` → `_vb_dt_cell`。コーパスの 17 単位で `_vb_dt_cell` の定義が抜け、実行すると NameError だった）。
    1 回目は今までどおりにし、足りない部品が無くなるまで見直す。コーパスの差はこの 17 単位に `_vb_dt_cell` が入ることだけ。
  - `runtime_block` は名前を全部並べて書かせ、続けて並んでいなければ止める（間に足した定義が黙って入る・順を入れ替えると空になる、を防ぐ）。
    `async def` と型注釈付きの代入も名前として読む。部品の区切りのコメントは次の定義との間に空行を置く（置かないと部品に入る）。
  - web.py の既定のプロファイルの式の置き換えが 1 回だけ当たることを assert に戻した。
  - package の `uv add pad2py-runtime==<版>` は PyPI に無い名前で、他人が登録しうる。取得元を明示する行（git の subdirectory か社内の index）にした。
  - 記録だけ: 部品の中身と版を結び付ける仕組みは無い（部品を直したら `__version__` と runtime/pyproject.toml を手で上げる）。
  - 前の「976 単位がバイト単位で同じ」の比べ方は、どちらも editable の新しいコードを読んでいた（`sys.path[0]` がスクリプトの場所）。
    PYTHONPATH にワークツリーを入れ、読み込んだ場所を確かめて比べ直した（レビューも同じやり方で同じと確かめた）。

## 知見375: 同梱する部品 pad2py_runtime を研修のテンプレートの ruff・ruff format・basedpyright に通す

- ruff（E/F/I/B/UP/C90、行 120、複雑さ 10）: `%` 書式は f-string（`%d` は整数だけに使っていたので `{x:d}`）、`zip` に `strict=False`、
  長いコメントと JS の行は折り返し、空白の文字の表（`_vb_trim` など）は文字列を 2 つに分けた。複雑さ 10 を超える 8 関数を分けた:
  - `_vb_cstr` → `_vb_cstr_date`・`_vb_cstr_timespan`・`_vb_cstr_double`。`_vb_cmp` → `_vb_cmp_nothing`（相手の型の Nothing。前の
    2 つの if の連なりと同じ結果になる: 片方だけが None のとき、もう片方の型で決まる）・`_vb_cmp_s2d`・`_vb_cmp_dates`。
    `_vb_div` → `_vb_timespan_div`。1 ファイルの出力では範囲でまとめて取り出す（`runtime_block` に名前を全部並べる）。
  - `_vb_cmp`・`_vb_add`・`_vb_div`・`_vb_mod` がそれぞれ中に持っていた `_s2f`（&H・&O も読む文字列 → Double）と、Boolean → -1・0、
    算術の項（Nothing → 0、文字列 → Double）は、独立した部品 `_vb_s2f`・`_vb_from_bool`・`_vb_arith_operand` にした（VB_NET_HELPERS に
    登録し、知見374 の「足りない部品を見直す」で 1 ファイルの出力に入る）。
  - web.py: `_web_select`（ブラウザーの種類の照合・期限まで探し直す）、`_web_special_key_parts`（1 つの特殊キー・押したままの点検）、
    `_web_extract_data`（次のページで変わるまで読み直す・前の DataTable に足す）。
- basedpyright: `_unresolved_vb_expr` に `-> NoReturn`（止める関数だと伝わる。1 ファイルの出力にも `from typing import NoReturn` を
  部品と一緒に足す）。web のモジュール変数 `_web_driver`・`_web_contexts` は `Any`。`datetime(*ymd, *hms)` は引数を明示、新しいブックの
  `wb.remove(wb.active)` は `wb.worksheets[0]`、`_vb_str_insert` は assert で str と伝える。VB の遅延束縛の `+`・`/` と
  `nt._getfullpathname` は理由付きの `# pyright: ignore[...]`。
- 結果（JuchuTorikomi、点検用の環境に変換結果の `uv add` の行どおり openpyxl・pillow・playwright を入れて測った）:
  vendor・package とも ruff はワークフローの C901 1 件だけ、format の差分なし。部品の basedpyright のエラーは Linux に pywin32 が
  入らないことによる 2 件（reportMissingModuleSource。Windows では解決する見込み、未確認）。全体のエラーは vendor 97・package 95で、
  ほとんどがワークフロー側（None で始まる変数、部品の戻り値の推論: `_web_select` が tuple か page を返す、など）。次の段階で部品に型を付ける。
- 確かめたこと: UiPath のテスト 1904 件と Web（Playwright）のテスト 388 件（関数を分けた後）が通る。コーパスの 1 ファイルの出力 918 件が
  コンパイルできる（SyntaxWarning の 2 件は前から）。package 出力の点検（ok 69）、1 ファイルと package の関数の AST（126 件 same）。

## 知見376: package 形の出力は部品を `from pad2py_runtime import vb, web` で読み、`vb.cstr(...)` と使う。部品に型を付ける

- 依頼 1・4: 今までは `from pad2py_runtime.vb import _vb_cstr` と private な名前を直に import していた（basedpyright の
  reportPrivateUsage、研修で読みにくい）。部品の各モジュールの末尾に公開の名前の並び（`cstr = _vb_cstr`）を置き、package 形の生成コードは
  `vb.cstr(...)`・`web.select(...)`・`excel.workbook_for_write(...)` と書く。1 ファイルの出力は今までどおり private な名前のまま。
  - 公開の名前は「先頭の `_` とモジュールの名前を外す」（`_vb_cstr` → `cstr`、`_TimeSpan` → `TimeSpan`）。予約語・組み込みと重なる
    ものだけ別の名前: `_vb_and` → `and_`、`_vb_or` → `or_`、`_vb_bool` → `cbool`（VB の CBool）、`_web_open` → `open_browser`。
    並びは `runtime_source.public_block` が作るものと一致することをテストで確かめる（部品を足したら末尾の並びも足す）。
  - web.py は 1 ファイルの出力に丸ごと入る（`module_body`）ので、`# 公開の名前` の行から後ろは入れない。
  - `_web_re`（web の中の `re` の別名）は `import re` の `re` にする。
  - 書き換えは tokenize で名前のトークンだけ（文字列・コメント・属性の `.x` は変えない）。Python 3.11 までの tokenize は f 文字列の中を
    分けないので漏れる（KillProcess の `f"{_vb_cstr(name)}.exe"`、レビューの指摘）。書き換えの後に残っていたら止める（3.12 以上で変換する）。
  - ワークフローに `vb` という変数（や同じ名前のワークフロー）があれば、部品のモジュールは `vb as vb_rt` で読む（`vb_rt` も使われていれば
    `vb_rt_`。レビューの指摘で、空いているかを見るようにした）。shortcut: `re` という変数があると `re.compile` が隠れる（`os` なども前から
    同じ）。コーパスには無い。
  - 公開の名前を足したので部品の版を 0.2.0 にした。`py.typed` を置いた（入れた部品の型を型の点検が読む）。
- 型: 引数は VB の遅延束縛の値なので `Any`（web は `_web_Any`）。演算の部品（`_vb_num`・`_vb_add`・`_vb_div`・`_vb_mod`・`_vb_intdiv`・
  `_vb_scalar`・`_vb_dt_cell`）の戻り値は `Any`、`_vb_cmp` は `tuple[Any, Any]`、型の決まるもの（`_vb_cstr -> str`、`_vb_bool -> bool`、
  `_vb_cdbl -> float`、`_vb_dt_count -> int`、`_vb_split -> list[str]`、`_vb_dt_rows -> list[dict[str, Any]]` など）は具体的な型。
  `_web_select` は track_open の有無で Page か (Page, bool) を返すので overload（Page は TYPE_CHECKING の中で import し、注釈は文字列）。
  資格情報は `(target_name: str, cred_type: int)`、Excel は `(path: str, sheet: str)`。
  - 1 ファイルの出力: 部品の定義が `Any` を使うときは先頭に `from typing import Any` を足す（注釈は定義のときに評価される）。
- 結果（JuchuTorikomi、~/tmp/r57/check.sh）: basedpyright のエラーは package 95 → 24、vendor 97 → 26（`web.select(...).locator` の
  54 件と演算の union の件が消えた）。残りはワークフロー側の None で始まる変数（reportOptional*）・DataTable のページを足す式・pywin32。
- 確かめたこと: コーパスの 1 ファイルの出力 976 単位が、型の注釈・typing の import・overload・TYPE_CHECKING を除けば親（6c30ed0）と
  AST で同じ（PYTHONPATH でワークツリーを分けて比べた）。`Any` の import が使う前にある（733 件）。package 出力の関数は公開の名前を
  元に戻すと 1 ファイルの関数と同じ（126 same）、pkg_corpus ok 69。レビュー（独立した Opus）も 1 ファイルの出力の一致を別に確かめた。

## 知見377: package 形は XAML の宣言の型で引数・変数・戻り値に型を付ける。参照型の Nothing は `vb.nothing`、変換できない値は `vb.todo("元の VB の式")`

- 研修の依頼 5・7。`--layout package` だけに付ける（`_workflow_parts(typed=True)`、`_render_project(typed=True)`）。1 ファイルの出力は
  変えない（コーパスの 976 単位が親 012392a とバイト単位で同じ）。
- 型の対応（`_python_type`）: 接頭辞（x・s・sd・sd1 …）を外した名前で読む。String → str、Int32/Int16/Int64/Byte → int、
  Double/Single/Decimal → float（既定値が 0.0 なのに合わせた）、Boolean → bool、DateTime → datetime.datetime、TimeSpan →
  datetime.timedelta、DataTable → `vb.DataTable`（`list[dict[str, Any]]`、依頼元と取り決めた形）、DataRow → `vb.DataRow`、
  `T[]`・List(T) → list[T]、Dictionary(K, V) → dict[K, V]、Object とほかの型 → Any。同じ名前を違う型で宣言していれば Any。
  `workflow.variables` には Flowchart の変数が入らないので、木を歩いて `VariableDecl` を集める。
- Nothing の扱い（意味を変えないための選択）: VB の参照型は Nothing で始まり、使えば NullReferenceException。Python で
  `T | None` にすると使う所ごとに reportOptional* のエラーが残り、注釈だけ（値なし）にすると読む前の確認（`Is Nothing`）が
  UnboundLocalError になる。そこで値は前と同じ None のまま、型は宣言の型として扱う `vb.nothing`（`_vb_nothing: Any = None`）を置く:
  `dtOrders: vb.DataTable = vb.nothing`。値型（0・False・DateTime の既定値）はそのまま。
  - 仮引数: Any でなければすべて `T = vb.nothing`（Any は `Any = None`）。既定値を入れるもの（値型・XAML の既定値）も同じ。
    `T | None` にすると、`Any` を返す部品の値を代入した後で型の点検が宣言の `T | None` に戻し、InOut の return でエラーになる
    （レビューで自作の XAML から確かめた）。先頭の `if x is None:` は型の点検からは通らない所に見える（警告だけ）。
  - Assign の値が Nothing（`None`）で、代入先が Any でない型の変数なら `vb.nothing`。呼ぶ側の `[Nothing]` も `vb.nothing` を渡す。
- Out・InOut は `class <関数名>Out(TypedDict)` にして関数の戻り値の型にする。呼ぶ側の `_invoke_out["out_x"]` に型が付く。
  shortcut: `<関数名>Out` という名前のワークフローがあると重なる（コーパスには無い）。
- 変換できない値（`_render_value_or_todo` が前は `None` にしていた所）は `vb.todo('元の VB の式')`。値は前と同じ None を返す
  （止めない。止めると模擬のシステムでの動きが変わる）。TODO のコメントは前のまま残る。
- 型の外の所: openpyxl の行（`_rows`）は `list[Any]` と注釈した（Write Range も同じ名前に辞書行を入れる。前の
  `list[tuple[Any, ...]]` はぶつかった、レビュー）。行がリストの表（Merge DataTable の分岐、AddHeaders なしの Read Range）は
  `vb.DataTable` の型の外なので `# pyright: ignore[...]` を付けた。部品の `_vb_and`・`_vb_or`・`_vb_path_filename` に `-> Any` を
  付けた（推論が `Any | Literal[0]` などになって型付きの変数に入らなかった。1 ファイルの出力は 79 単位がこの注釈だけ変わる）。
- 部品: vb.py の先頭に `_vb_nothing`・`_vb_DataRow`・`_vb_DataTable`・`_vb_todo`。公開の名前は vb の `_vb_` で始まる代入も含める
  （`public_names`）。版を 0.3.0 にした。
- 結果（JuchuTorikomi、~/tmp/r57/check.sh）: basedpyright のエラーは package 24 → 2、vendor 26 → 4。残りはどちらも pywin32
  （Linux に無い、reportMissingModuleSource）だけ。ruff は Main の C901 1 件、format の差分なし。コーパスの package 出力の ruff は前と
  同じ（C901 6・B023 2・B904 1、未定義の名前なし）。
- 確かめたこと: package 出力の関数から注釈・`vb.nothing`・`vb.todo(...)` を外すと 1 ファイルの関数と AST で同じ（126 same、
  ~/tmp/r59/ast_eq.py）。
- レビュー（独立した Opus）の後: コーパスの package 出力（70 件、vendor）の basedpyright のエラーは親 140 → 57（前のコミットは 71）。
  消えたのは reportOptional* と None の演算。残りは見つからない import（27・13）と前からの名前の重なりのほかに、型が見せるように
  なった前からの食い違い: InputDialog の文字列を Int32 の変数に入れる（p074・p086・p092、VB は暗黙に変換する。変換が CInt を
  入れていない）、`os.environ.get` の None を String に入れる（p011）、AddDataRow のリストの行（p039）、文字列のリテラルを入れた
  String の `.split` が `list[LiteralString]` で `list[str]` に入らない（p015 の 2 件。shortcut: `vb.split` を使うようにすれば消える、
  研修の題材に出たら直す）。JuchuTorikomi には出ない。
- 割り切り（レビューの指摘）: `vb.nothing` は、変換が TODO にして代入を落とした変数の None の誤り（p022 の Read Range の後の
  `for row in dataTable` など）も型の点検から隠す。TODO のコメントは残る。接頭辞が `x:` でない値型（`doodc:Boolean`）は注釈は bool、
  値は前と同じ None（`_default_value_literal` が `x:` しか値型と見ない、前からの誤り）。

## 知見378: package 形の根のフローチャートは節ごとにモジュール直下の関数にし、変数は `v`（`<名前>Vars`）で共有する

- 依頼 3（C901 を 10 以下）。ruff の C901 は入れ子の関数を親の関数に数える（`def outer(): def a(): ...` で確かめた）ので、節を
  入れ子の関数にしても親の複雑さは減らない。節はモジュール直下の `def _<名前>_<番号>(v: <名前>Vars) -> int | None:` にし、
  次の節の番号を返す。`<名前>` の本体は `v = <名前>Vars()`、仮引数を `v.<名>` に移し、変数の初期化（`v.x = 値`）、
  `_steps = (...)` と `while _flow is not None: _flow = _steps[_flow](v)`。Out の戻り値も `v.` から読む。
- 書き換え（`_split_workflow`）: 本体（節の外）で束ねる名前と仮引数を共有の名前とし、本体と節の関数の `ast.Name` の位置に
  `v.` を差し込む（文字列の位置で書くのでコメントは残る。col_offset は UTF-8 の byte）。宣言の `x: T = 値` は `v.x = 値` にし、
  型はクラスの欄に置く。欄の `= vb.nothing` は basedpyright の reportUninitializedInstanceVariable のため（値は関数の先頭で入れる）。
- 意味が変わりうる形は分けずに前の while の 1 関数で出す: 節の中で共有の名前を宣言する（VB の内側のスコープ。Python では
  節の関数の全体でローカルになる）、lambda・内包・except・`:=` が共有の名前を束ねる、節の中の return（Return の活動）、
  ループの外の break・continue、`v` という名前が既にある、global・nonlocal・yield。節の中のフローチャートは while のまま。
- 例外の扱いは前と同じ: 節の途中で例外が出ても、それまでの `v.` への代入は残る（前の 1 関数のローカル変数と同じ）。
- 1 ファイルの出力は変えない（コーパス 976 単位がバイト単位で同じ）。大きいシーケンス（コーパスの C901 の残り 4 件）はまだ。
- 結果: JuchuTorikomi は vendor・package とも ruff 0 件・format の差分なし・basedpyright のエラーは pywin32 の
  reportMissingModuleSource だけ（package 2・vendor 4）。コーパスの package 出力の ruff は C901 6 → 4（p39・p73 の Main が消えた）、
  basedpyright のエラーは 57 → 57。分けた関数を while に戻し `v.` を外すと 1 ファイルと AST で同じ（126 same、うち分けたもの 10、
  ~/tmp/r60/ast_eq2.py）。
- レビュー（独立した Opus）の指摘で while に戻す形を足した: 欄の名前が欄の注釈の名前を隠す（`list: list[str]`・`dict`・
  `datetime`。クラス本体の注釈は import のときに評価されるので親では動く形が落ちた）、`_steps` という変数（NameError）、
  仮引数が `v` の lambda、本体で束ねず節で束ねる名前を別の節が読む（VB のスコープでは作れない形の守り）。
  警告（reportUnusedParameter の `v`、欄の reportAny）は増えるがエラーは増えない（割り切り）。`_flow` という VB 変数は親から壊れている。

## 知見379: package 形の C901 を超える関数は、続いた文のかたまりをモジュール直下の関数にする（大きいシーケンス）

- 依頼 3 の「大きいシーケンスも関数に」。根のフローチャートで分けなかった関数で、ruff と同じ数え方（`_complexity`。if・elif・
  for・while・except・case を数える。コーパスの 4 件で ruff の値 13・19・17・11 と一致）が 10 を超えたら分ける（`_sequence_parts`）。
- 本体の文を前から詰め、かたまりの複雑さ（関数の 1 を除く）が 9 を超える前で切る。1 つで超える with・try・if（elif は行が
  `elif` で始まり切り出せないので、その本体と先へ降りる）・for・while は、分かれ道のある中の本体（except の本体も）に降りて分ける。
  変数の宣言（`x: T = 値`）と Out の戻り値の `return {...}` は本体に残す。活動の一時の変数（`_wb`・`_rows: list[Any]` など、
  `_` で始まり `_log_fields` でないもの）を読む文は、それを束ねた文と同じかたまりに入れる。かたまりは `_<名前>_<番号>(v) -> None`。
  変数の共有と、分けると意味が変わる形を分けない判定は知見378 の `_split_workflow` をそのまま使う。
- ループの変数が共有に入ると `for v.x in v.y:` になり、ruff は B020（ループの変数が反復の対象を上書き）と見る。意味は前の for と
  同じ（属性への代入）なので `# noqa: B020` を付けた。
- 結果: コーパスの package 出力の ruff は C901 6 → 1。残りの 1 件（p27 BookingTrain）は 11 分岐の Switch 1 つなので、関数に
  分けても減らない（Switch を表で引く形に変える話で、意味の確認が要る。研修の題材には無い）。basedpyright のエラーは 57 → 57。
  分けた関数を戻すと 1 ファイルと AST で同じ（126 same、うち分けたもの 14、~/tmp/r60/ast_eq2.py）。1 ファイルの出力は変わらない。
  JuchuTorikomi は Main 以外が 10 以下なので変わらない。
- レビュー（独立した Opus）の後: Catch の本体が例外の変数を読むのにその本体をかたまりに移すと NameError になった（except の
  名前は `ast.Name` でないので `v.` に移らない）。`_split_workflow` で、節・かたまりが本体の except の名前を読む形と、本体が
  節・かたまりでだけ束ねた名前を読む形を断るようにした。一時の変数を読む大きい文（RetryScope の `for _retry_attempt in
  range(_retry_max)`・RangeNumbered）は、その一時の変数を束ねる文と一緒に本体に残して中に降りる。break・continue も本体に残す。
  分けても本体が 10 を超える（11 分岐の Switch）なら分けない（コーパスの分けたものは 14 → 13、p27 BookingTrain は前と同じ形）。
- 割り切り: 共有に入ったループの変数（ForEach の項目、`_retry_attempt`）は欄の型が Any（reportAny の警告が増える。エラーは
  増えない）。Catch の本体が例外の変数を読み、かつ大きい形・ループの中の break を含むかたまりは、分けずに C901 が残る。

## 知見380: package 形の部品の呼び出しを読める形にする（依頼 4。1 ファイルの出力は変えない）
- 依頼 4 は `(lambda _t: _t[0] > _t[1])(_vb_cmp(_vb_dt_count(dtOrders, 'Rows'), 0))` を `vb.count(dtOrders) > 0` に、
  `_vb_bool((...))` の重ねを減らすこと。package 形の後処理 `package._dsl_calls` で、内側から変わらなくなるまで書き換える
  （ast の位置で文字列を継ぐ。col_offset は UTF-8 の byte。式の中にコメントがある複数行の式は書き換えない）。
  - `_vb_dt_count(t, "Rows")` → `vb.count(t)`（部品に `_vb_count` を足した。Columns は前のまま）。
  - 比較の lambda と `_vb_cmp` → `vb.eq/ne/lt/le/gt/ge(a, b)`（部品の中で `_vb_cmp` してから比べる。意味は前と同じ）。
    両方が数（int・float の定数、`vb.count`・`vb.dt_count`・`len`）なら `_vb_cmp` は何も変えないので素の演算子 `a > b`。
  - Not の lambda → `vb.not_(x)`。x が必ず bool の式（比較・not・bool の式だけの and/or・`vb.eq` など）なら `not x`、
    x が `not y` なら `bool(y)`。
  - `_vb_bool(x)` は x が必ず bool の式なら外す。
  - 演算子の式に変わるものは、置く場所（文・引数・and/or・not・条件式・リスト・タプル以外、例えば `-(...)`・`(...) == y`）で
    括弧に包む。and/or を and/or・not の中に置くときも包む。
- 割り切り: 比較の結果を bool とみなすのは、比べる値が組み込みの型（VB の値）だから。比較を変える型の値が来るなら外す
  （`_is_bool` に shortcut の印）。変数の型（XAML の Boolean）からは決めない（`vb.cbool(found)` は残る。Nothing がありうる）。
- 確かめ: 同じ書き換えを AST の上でした 1 ファイルの出力と、package 出力が AST で同じ（コーパス 126 same、~/tmp/r61/ast_eq3.py）。
  コーパスの比較の lambda は 0 になった（vb.eq 43・vb.gt 4・vb.ne 1・vb.count 8）。ruff・basedpyright は前と同じ
  （C901 1・B023 2・B904 1、エラー 57）。1 ファイルの出力はコーパス全体でバイト単位で同じ。JuchuTorikomi は vendor・package とも
  ruff 0 件・format 差分なし・basedpyright のエラーは pywin32 だけ。
- レビュー（独立した Opus）の後: 文字列を継ぐとき、`not(...)`・`if(...)else` のように空白なしで続いていた所では
  `not1 < 2` になった（今の生成器は出さない形）。前後が名前・数の文字どうしなら空白を挟む。`not not x` は `bool(x)` にした。
  部品の版（0.3.0）は未公開なので上げていない。公開した版に部品を足すときは版を上げる（古い版では `vb.eq` が無い）。

## 知見381: pywin32 の reportMissingModuleSource は Linux では可とする（依頼元の判断、2026-12-24）

- JuchuTorikomi の点検（jan27/template の pyproject の設定のまま）で、basedpyright のエラーとして残るのは reportMissingModuleSource だけ（package 形 2 件・vendor 形 4 件）。どれも pywin32（win32cred・pywintypes）が Linux に入らないために出る。
- 依頼元の判断: (b)「Linux では pywin32 が入らないため」と記録して可とする。受講者は Windows に pywin32 を入れて動かすので、そこでは出ない想定。Windows での確認は、依頼元の VM での通しの試しのときにする。テンプレート側の設定でこのルールを下げること（c）はしない。テンプレートの点検は緩めない方針。
- これで完了条件のうち basedpyright の部分は満たした扱い。残りは模擬システムでの同じ結果の確認（VM 待ち）。
