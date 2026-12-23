# UiPath の VB の式: 書ける式の一覧と変換器の対応状況

2026-12-23 時点(feat/uipath-codegen-systemic、90a3667 の次)。UiPath の VB の式として書けるもの(VB.NET の言語仕様、
Microsoft.VisualBasic の関数、UiPath で既定で使える .NET の型)を項目に分け、変換器が変換するかを分類した。

- 項目ごとの表: [uipath_vb_expression_coverage_table.md](uipath_vb_expression_coverage_table.md)(約 290 項目。
  `tools/uipath_vb_coverage.py` が生成する)。
- 仕様の調査の元(出典の URL つき): ~/tmp/r47/vb_spec_research.md。
- 以前の変換表 [uipath_vb_expression_mapping.md](uipath_vb_expression_mapping.md) は個別の変換規則の説明として残す。
  状態はこの文書の表を正とする。

## 1. UiPath の VB の式の仕様(調べた結果)

出典の印: [D] 文書、[S] UiPath の公開コード(CoreWF)、[F] フォーラム、[I] 推測。

- 式は活動のプロパティごとに **1 つの式**(文は書けない)。XAML では `[...]` か `VisualBasicValue` の
  `ExpressionText`。`=` は常に比較。[D] docs.uipath.com「Designing automations」、Microsoft Learn「WF expressions」
- 実行環境: Windows のプロジェクトは .NET 6/8(Studio の版による)、Windows - Legacy は .NET Framework 4.6.1。[D]
- **コンパイラーの設定(Windows のプロジェクト)**: Option Strict On・Option Infer On・Option Explicit On・
  Option Compare Binary(文字列の比較は大文字小文字を区別する序数の比較)・整数の桁あふれは例外・言語の版は最新。
  [S] UiPath/CoreWF の VBCompilerHelper.cs・VisualBasicScriptCompiler.vb
  - したがって正しい式では、狭める型の変換に `CStr`・`CInt`・`.ToString` が明示されている。Object に対する遅延バインディング
    (メンバーの呼び出し)は書けない。変換器の `_vb_add`・`_vb_cmp` などは Option Strict Off の規則も扱う(上位の集合)。
  - 整数の桁あふれは .NET では例外、Python では起きない(変換器は再現していない)。
- 式は `Expression(Of Func(Of …))`(式ツリー)にコンパイルされる。[S] CoreWF の TextExpressionCompiler.cs
  - 1 行の `Function(x) 式` は使える。[F] 複数行のラムダ・`Sub` ラムダ・`Await`・`AddressOf` は式ツリーにできないので
    使えない。[I]
- Windows のプロジェクトは型の決まらない配列リテラル(`{}`、変数を混ぜた `{1, x}`)を受け付けない(ST-PMG-002)。[D]
- Legacy(.NET Framework のコンパイラー)では VB14 以降の構文(`$"…"`・`NameOf`・`?.`・`&B`・桁区切りの `_`・タプル)は
  使えないはず。[I]
- 既定の名前空間: 文書に一覧は無い。Studio が書いた XAML の例では System・System.Collections(.Generic)・System.Data・
  System.Diagnostics・System.Drawing・System.IO・System.Linq・System.Net.Mail・System.Xml(.Linq)・Microsoft.VisualBasic・
  UiPath.Core(.Activities) など。System.Text.RegularExpressions・System.Globalization は既定で入らない(完全な名前で書くか
  Imports に足す)。[I] `Len`・`vbCrLf` を修飾なしで書けるのは Microsoft.VisualBasic が入っているから。
- カルチャ: UiPath の文書に無い。.NET の既定は OS のユーザーのロケール。[D] フォーラムの答えは割れている。[F]
  このプロジェクトでは ja-JP とする(知見349、ユーザーの決定)。検証用の VM の Robot は Invariant。
- 言語仕様の範囲(Microsoft Learn): 演算子(算術・連結・比較・Like・Is/IsNot・TypeOf・論理・シフト)、優先順位、
  リテラル(型文字・&H/&O/&B・日付 #…#・Char "x"c)、If(c,a,b)・If(a,b)、型の変換関数 16 個と CType・DirectCast・TryCast、
  GetType・NameOf、New とオブジェクト初期化子・コレクション初期化子・匿名型、ラムダ、LINQ のクエリ式(From・Where・Select・
  Distinct・Order By・Join・Group By・Group Join・Aggregate・Let・Skip・Take・Skip While・Take While)、文字列補間、
  XML リテラルと軸のプロパティ、`?.`・`?()`、`!`(既定のプロパティの辞書の参照)。
- Microsoft.VisualBasic: Strings(Len・Left・Mid・InStr・Replace・Split・Format など 31)、Conversion(Fix・Int・Val・Str・
  Hex・Oct)、DateAndTime(DateAdd・DateDiff・DatePart・DateSerial・Year など 22)、Information(IsNumeric・IsDate・
  IsDBNull・TypeName・UBound など)、Interaction(IIf・Choose・Switch・Environ など)、Constants(vbCrLf など)、ControlChars。

## 2. 分類のしかた

表の状態は `tools/uipath_vb_coverage.py` が機械的に決める: 項目ごとの例の式を変換器(`render_expr`、変数の型を
宣言した状態)にかけ、

| 状態 | 意味 |
|---|---|
| 変換する | 例の式がすべて Python の式になる(意味は .NET と一致すると文書か実機で確かめたもの) |
| 一部 | 例の式の一部だけ変換する(書式・引数の形などで分かれる。表のメモに条件) |
| 素通し | **変換せず VB のメンバー・名前をそのまま Python に書いている**(実行すると AttributeError・NameError) |
| 誤り | 変換するが .NET と違う(表に理由) |
| 未対応 | TODO になる(生成コードはその位置で止まる) |
| 対象外 | UiPath の式では書けない・使い道がない(式ツリーにできない、画面への副作用のある関数など) |

コーパスの列は、実コーパス(~/flowir-corpus/uipath、VB のプロジェクトの式 15,852 個)でその項目に当たる式の数
(正規表現で数えた目安。メンバー名だけで数える項目は、ほかの型の同じ名前も含む)。

## 3. 集計

| 区分 | 変換する | 一部 | 素通し | 誤り | 未対応 | 対象外 |
|---|---:|---:|---:|---:|---:|---:|
| 1. リテラル | 8 | 2 | 0 | 0 | 3 | 0 |
| 2. 演算子 | 13 | 0 | 0 | 0 | 9 | 1 |
| 3. 型の変換 | 5 | 0 | 0 | 0 | 16 | 0 |
| 4. New(オブジェクトの生成) | 5 | 0 | 0 | 0 | 8 | 0 |
| 5. ラムダ・LINQ | 5 | 1 | 5 | 0 | 11 | 1 |
| 6. Microsoft.VisualBasic の関数 | 5 | 0 | 4 | 0 | 58 | 7 |
| 7. String | 17 | 1 | 2 | 0 | 6 | 0 |
| 8. 数値・Math・Convert | 2 | 1 | 0 | 0 | 11 | 0 |
| 9. DateTime・TimeSpan | 3 | 3 | 5 | 0 | 7 | 0 |
| 10. DataTable・DataRow | 4 | 2 | 2 | 0 | 7 | 0 |
| 11. Dictionary・List・配列 | 4 | 0 | 1 | 1 | 2 | 0 |
| 12. パス・ファイル・環境 | 10 | 0 | 0 | 0 | 9 | 0 |
| 13. 正規表現 | 1 | 0 | 0 | 0 | 4 | 0 |
| 14. 例外 | 1 | 0 | 4 | 0 | 0 | 0 |
| 15. JSON・その他の .NET | 0 | 0 | 1 | 0 | 6 | 1 |
| 合計(285) | 83 | 10 | 24 | 1 | 157 | 10 |

## 4. 分かった問題: 素通し(24 項目)と誤り(1 項目)

`x.Member`(括弧なし)の形で、確かめた変換の無いメンバーを、変換器が VB の表記のまま Python に書いていた
(`ex.Source`・`ex.StackTrace`・`ex.InnerException`・`d.Year`・`d.Date`・`d.DayOfWeek`・`ts.Seconds`・`arr.First`・
`arr.Any`・`lst.Max`・`dict.Keys`・`row.ItemArray`・`s.ToCharArray`・`DBNull.Value`・`CultureInfo.InvariantCulture`・
`vbNewLine`・`vbNullString`・`Timer` など)。`ex.GetType.Name` は `os.path.basename(ex.GetType)` になる。
生成コードは実行するとその位置で AttributeError・NameError になる(黙って違う値にはならない)が、TODO の印が付かないので、
**TODO の指標(uipath_todo_rank)はこれらを含む単位も「変換し終えた」に数えている**。`ex.Source`(コーパスで約 170 の式、
REFramework の定型)が最も多い。

誤り: `lst.IndexOf("a")`(List(Of T) の IndexOf)を文字列の `.find` に変換する(実行すると AttributeError)。

直し方(未着手): 裸の変数へのメンバーの連鎖で、確かめていないメンバーは TODO にする(`_render_node` の Ident の分岐の
「無変換でそのまま」をやめる)。指標の「変換し終えた」は減る見込み。

## 5. コーパスで多い未対応・一部・素通し(上位 30)

| 項目 | 状態 | コーパス | 区分 |
|---|---|---:|---|
| row("列")・row.Item("列") | 一部(row.Item が未対応) | 512 | DataTable・DataRow |
| .Source | 素通し | 170 | 例外 |
| .ToString(日付の書式) | 一部(MMM・ddd などは変換しない) | 151 | DateTime |
| New ApplicationException・ArgumentException など | 未対応 | 118 | New |
| .Columns(i).ColumnName | 未対応 | 70 | DataTable |
| .Where | 未対応 | 67 | LINQ |
| .Split | 一部(Split の結果の添字) | 58 | String |
| .Select(LINQ) | 一部(遅延のまま使う形) | 47 | LINQ |
| 数値の ToString(書式) | 未対応 | 44 | 数値 |
| vbNewLine など | 素通し | 39 | VB の関数 |
| New DataTable | 未対応 | 38 | New |
| ex.GetType.Name など | 素通し | 28 | 例外 |
| .Any | 素通し | 27 | LINQ |
| GetType | 未対応 | 25 | 型の変換 |
| .Insert・.Remove | 未対応 | 25 | String |
| .First・.Last | 素通し | 24 | LINQ |
| .ItemArray | 素通し | 22 | DataTable |
| .Date | 素通し | 18 | DateTime |
| .Select(フィルターの式) | 未対応 | 18 | DataTable |
| 小数・指数(1E3) | 一部 | 17 | リテラル |
| New FileInfo(…).Length など | 未対応 | 16 | ファイル |
| JObject の添字 | 未対応 | 15 | JSON |
| Convert.ToDouble・ToDecimal | 未対応 | 15 | 数値 |
| .CopyToDataTable | 未対応 | 15 | DataTable |
| コレクション初期化子 From {…} | 未対応 | 14 | New |
| Like | 未対応 | 14 | 演算子 |
| New String(c, n) | 未対応 | 13 | New |
| .Keys・.Values | 素通し | 11 | Dictionary |
| TimeSpan.FromSeconds など | 未対応 | 11 | TimeSpan |
| Char.IsDigit など | 未対応 | 9 | その他 |

Microsoft.VisualBasic の関数(Left・Mid・InStr・DateDiff など 58 項目)はほとんど未対応だが、コーパスではどれも
数個以下(VB6 風の関数より .NET のメソッドが使われている)。

## 6. 作り直し方

```bash
cd ~/pad2py-web-integrated
uv run python -W ignore -m tools.uipath_vb_coverage ~/flowir-corpus/uipath > design/uipath_vb_expression_coverage_table.md
```

項目を足すときは `tools/uipath_vb_coverage_items.py` に例の式とコーパスで数える正規表現を書く。状態は手で書かない
(変換器を直せば表が変わる)。UiPath で書けない・意図して変換しないものだけ `fixed` で決める。

限界: 例の式は項目ごとに 1〜4 個なので、「変換する」は「その形が変換できる」の意味で、引数の形や型が違えば TODO に
なりうる。.NET との意味の一致は変換器の各規則(知見)で確かめている。素通しの判定は「生成コードに大文字で始まる
メンバーか、宣言の無い名前が残る」で行うので、小文字の名前への誤った変換(`lst.IndexOf` の `.find`)は見つからない。
