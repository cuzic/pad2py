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
| 未対応 | **変換せず VB のメンバー・名前をそのまま Python に書いている**(実行すると AttributeError・NameError) |
| 誤り | 変換するが .NET と違う(表に理由) |
| 未対応 | TODO になる(生成コードはその位置で止まる) |
| 対象外 | UiPath の式では書けない・使い道がない(式ツリーにできない、画面への副作用のある関数など) |

コーパスの列は、実コーパス(~/flowir-corpus/uipath、VB のプロジェクトの式 15,852 個)でその項目に当たる式の数
(正規表現で数えた目安。メンバー名だけで数える項目は、ほかの型の同じ名前も含む)。

## 3. 集計

知見359(LINQ の Where・Any・All・First・Last・Count)のあと。

| 区分 | 変換する | 一部 | 未対応 | 対象外 | 変換しない |
|---|---:|---:|---:|---:|---:|
| 1. リテラル | 8 | 2 | 3 | 0 | 0 |
| 2. 演算子 | 13 | 0 | 9 | 1 | 0 |
| 3. 型の変換 | 5 | 0 | 16 | 0 | 0 |
| 4. New(オブジェクトの生成) | 5 | 1 | 6 | 0 | 1 |
| 5. ラムダ・LINQ | 7 | 4 | 10 | 1 | 1 |
| 6. Microsoft.VisualBasic の関数 | 7 | 0 | 60 | 7 | 0 |
| 7. String | 17 | 1 | 8 | 0 | 0 |
| 8. 数値・Math・Convert | 2 | 1 | 11 | 0 | 0 |
| 9. DateTime・TimeSpan | 5 | 3 | 10 | 0 | 0 |
| 10. DataTable・DataRow | 5 | 1 | 8 | 0 | 1 |
| 11. Dictionary・List・配列 | 4 | 0 | 4 | 0 | 0 |
| 12. パス・ファイル・環境 | 10 | 0 | 9 | 0 | 0 |
| 13. 正規表現 | 1 | 0 | 4 | 0 | 0 |
| 14. 例外 | 1 | 1 | 0 | 0 | 3 |
| 15. JSON・その他の .NET | 0 | 0 | 7 | 1 | 0 |
| 合計(285) | 90 | 14 | 165 | 10 | 6 |

素通し・誤りは 0(知見356 の前は素通し 24・誤り 1)。

## 4. 素通しと誤り(知見356 で解消)

知見356 の前は、`x.Member`(括弧なし)の形で確かめた変換の無いメンバーを VB の表記のまま Python に書いていた
(`ex.Source`・`d.Year`・`arr.First`・`dict.Keys`・`row.ItemArray`・`vbNewLine`・`Timer` など 24 項目。実行すると
AttributeError・NameError。TODO の印が無いので指標は「変換し終えた」に数えていた)。また `lst.IndexOf("a")` を文字列の
`.find` にしていた。いまはどれも TODO か変換(vbNewLine・DateTime の Year など)になる。指標は done 186 → 168。

## 5. コーパスで多い未対応・一部(上位。知見359 までに変換したもの・変換しないと決めたものを除いた)

| 項目 | 状態 | コーパス | 区分 |
|---|---|---:|---|
| .ToString(日付の書式) | 一部(MMM・ddd などは変換しない) | 151 | DateTime |
| .Columns(i).ColumnName | 未対応(列を持つ DataTable の表現が要る、知見357) | 70 | DataTable |
| .Where | 一部(遅延のまま使う形。DataRow[] の Where(…).Select(…).Distinct().ToArray は変換する。AsEnumerable().Where の多くは中の ItemArray.Any で止まる) | 67 | LINQ |
| .Split | 一部(Split の結果の添字) | 58 | String |
| .Select(LINQ) | 一部(遅延のまま使う形) | 47 | LINQ |
| 数値の ToString(書式) | 未対応 | 44 | 数値 |
| ex.GetType.Name など | 一部(Name だけ変換。コーパスは GetType Is・ToString・FullName で、変換した形は 0 件) | 28 | 例外 |
| .Any | 一部(20 件は Row.ItemArray.Any で ItemArray が先) | 27 | LINQ |
| GetType | 未対応 | 25 | 型の変換 |
| .Insert・.Remove | 未対応 | 25 | String |
| .First・.Last | 一部(Last(条件)・Select の後) | 24 | LINQ |
| .ItemArray | 未対応 | 22 | DataTable |
| 小数・指数(1E3) | 一部 | 17 | リテラル |
| New FileInfo(…).Length など | 未対応 | 16 | ファイル |
| JObject の添字 | 未対応 | 15 | JSON |
| Convert.ToDouble・ToDecimal | 未対応 | 15 | 数値 |
| .CopyToDataTable | 未対応 | 15 | DataTable |
| コレクション初期化子 From {…} | 未対応 | 14 | New |
| Like | 未対応 | 14 | 演算子 |
| New String(c, n) | 未対応 | 13 | New |
| .Keys・.Values | 未対応 | 11 | Dictionary |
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
