<!-- 生成: tools/uipath_vb_coverage.py。コーパスの VB の式 15852 個 -->
項目の数: 変換する 95、一部 16、未対応 157、対象外 10、変換しない 8

### 1. リテラル

| 項目 | 例 | 状態 | コーパス | 変換の結果・理由 |
|---|---|---|---:|---|
| 文字列 | `"abc"` | 変換する | 5137 | `"abc"` → `'abc'` |
| 文字列の ""  | `"a""b"` | 変換する | 71 | `"a""b"` → `'a"b'` |
| Char の "x"c | `"a"c` | 変換する | 21 | `"a"c` → `'a'` |
| 整数 | `123` | 変換する | 1334 | `123` → `123` |
| 小数・指数 | `1.5` | 変換する | 17 | `1.5` → `1.5`<br>`1E3` → `1000.0` |
| 型文字の付いた数値(L・S・I・R・UI など) | `10L` | 変換する | 3 | `10L` → `10`<br>`5UI` → `5`<br>`3R` → `3.0` |
| 型文字 D・F・UL(Decimal・Single・ULong)の数値 | `1.5D` | 変換しない | 1 | `1.5D` → TODO: Decimal/Single/ULong literal: 1.5D<br>`2.5F` → TODO: Decimal/Single/ULong literal: 2.5F<br>`-1UL` → TODO: Decimal/Single/ULong literal: 1UL<br>生成コードは Decimal・Single を float で持つので、Decimal の桁(1.50D は "1.50")や Single の丸めを再現できない。ULong は単項マイナスで Decimal になる(知見366)。記号の型文字(% & @ ! #)は解析しない |
| 16 進・8 進・2 進(&H・&O・&B) | `&HFF` | 未対応 | 0 | `&HFF` → TODO: VB expression failed to parse: &HFF<br>`&O17` → TODO: VB expression failed to parse: &O17 |
| 日付のリテラル #…# | `#2026-01-05#` | 未対応 | 5 | `#2026-01-05#` → TODO: VB expression failed to parse: #2026-01-05# |
| True・False | `True` | 変換する | 132 | `True` → `True`<br>`False` → `False` |
| Nothing | `Nothing` | 変換する | 466 | `Nothing` → `None` |
| 配列リテラル {a, b} | `{"a", "b"}` | 変換する | 586 | `{"a", "b"}` → `['a', 'b']` |
| New T() {…} | `New String() {"a", "b"}` | 変換する | 17 | `New String() {"a", "b"}` → `['a', 'b']` |
| 文字列補間 $"…{x}…" | `$"n={n}"` | 一部 | 8 | `$"n={n}"` → `'n=' + _vb_cstr(n, g=True)`<br>`$"d={d:yyyy}"` → TODO: interpolated string field-width/format-string (e.g. {expr:format}) is not yet supported... |

### 2. 演算子

| 項目 | 例 | 状態 | コーパス | 変換の結果・理由 |
|---|---|---|---:|---|
| +(数値の加算・文字列の連結) | `n + 1` | 変換する | 1780 | `n + 1` → `_vb_add(n, 1)`<br>`s + "a"` → `_vb_add(s, 'a')` |
| & (連結) | `s & n` | 変換する | 60 | `s & n` → `_vb_cstr(s) + _vb_cstr(n)` |
| - * / | `n - 1` | 変換する | 429 | `n - 1` → `_vb_num(n) - _vb_num(1)`<br>`x * 2` → `_vb_num(x) * _vb_num(2)`<br>`x / 3` → `_vb_div(x, 3)` |
| \ (整数除算) | `n \ 2` | 変換する | 342 | `n \ 2` → `_vb_intdiv(round(_vb_num(n)), round(_vb_num(2)))` |
| Mod | `n Mod 2` | 変換する | 13 | `n Mod 2` → `_vb_mod(n, 2)` |
| ^ (累乗) | `x ^ 2` | 変換する | 10 | `x ^ 2` → `(float('nan') if ((_vb_num(x)) < 0 and (_vb_num(2)) != int(_vb_num(2))) else ((_vb_num(...` |
| 単項 - + | `-n` | 変換する | 6 | `-n` → `-_vb_num(n)` |
| 比較 = <> < > <= >= | `n = 1` | 変換する | 773 | `n = 1` → `(lambda _t: _t[0] == _t[1])(_vb_cmp(n, 1))`<br>`s <> "a"` → `(lambda _t: _t[0] != _t[1])(_vb_cmp(s, 'a'))`<br>`n < 2` → `(lambda _t: _t[0] < _t[1])(_vb_cmp(n, 2))`<br>`n >= 2` → `(lambda _t: _t[0] >= _t[1])(_vb_cmp(n, 2))` |
| Is・IsNot | `obj Is Nothing` | 変換する | 519 | `obj Is Nothing` → `(obj) is (None)`<br>`obj IsNot Nothing` → `(obj) is not (None)` |
| Like | `s Like "a*"` | 未対応 | 14 | `s Like "a*"` → TODO: VB expression failed to parse: s Like "a*" |
| TypeOf … Is | `TypeOf obj Is String` | 未対応 | 4 | `TypeOf obj Is String` → TODO: VB expression failed to parse: TypeOf obj Is String |
| Not | `Not b` | 変換する | 352 | `Not b` → `(lambda _x: (not _x) if isinstance(_x, bool) else ~round(_vb_num(_x)))(b)` |
| And・Or・Xor | `b And True` | 変換する | 298 | `b And True` → `_vb_and(b, True)`<br>`b Or False` → `_vb_or(b, False)`<br>`b Xor True` → `_vb_xor(b, True)` |
| AndAlso・OrElse | `b AndAlso n > 0` | 変換する | 113 | `b AndAlso n > 0` → `(_vb_bool(b)) and (_vb_bool((lambda _t: _t[0] > _t[1])(_vb_cmp(n, 0))))`<br>`b OrElse n > 0` → `(_vb_bool(b)) or (_vb_bool((lambda _t: _t[0] > _t[1])(_vb_cmp(n, 0))))` |
| << >> (シフト) | `n << 1` | 未対応 | 1 | `n << 1` → TODO: VB expression failed to parse: n << 1 |
| If(条件, a, b) | `If(b, "y", "n")` | 変換する | 32 | `If(b, "y", "n")` → `('y' if _vb_bool(b) else 'n')` |
| If(a, b)(Nothing なら b) | `If(s, "default")` | 未対応 | 0 | `If(s, "default")` → TODO: unsupported function call (not in the confirmed Tier1 set): If(...) |
| ?. (null 条件) | `s?.Length` | 未対応 | 0 | `s?.Length` → TODO: VB expression failed to parse: s?.Length |
| ?() (null 条件の添字) | `arr?(0)` | 未対応 | 3 | `arr?(0)` → TODO: VB expression failed to parse: arr?(0) |
| TypeOf … IsNot | `TypeOf obj IsNot String` | 未対応 | 2 | `TypeOf obj IsNot String` → TODO: VB expression failed to parse: TypeOf obj IsNot String |
| タプル (a, b) | `(1, "a")` | 未対応 |  | `(1, "a")` → TODO: VB expression failed to parse: (1, "a") |
| AddressOf・Await | `` | 対象外 | 0 | 式ツリーにできない(CoreWF は式を Expression(Of Func) にする) |
| ! (辞書の既定のプロパティ) | `dict!key` | 未対応 | 0 | `dict!key` → TODO: VB expression failed to parse: dict!key |

### 3. 型の変換

| 項目 | 例 | 状態 | コーパス | 変換の結果・理由 |
|---|---|---|---:|---|
| CStr | `CStr(n)` | 変換する | 46 | `CStr(n)` → `_vb_cstr(n)` |
| CInt | `CInt("5")` | 変換する | 92 | `CInt("5")` → `round(_vb_cdbl('5'))` |
| CDbl | `CDbl("1.5")` | 変換する | 6 | `CDbl("1.5")` → `_vb_cdbl('1.5')` |
| CBool | `CBool("True")` | 変換する | 12 | `CBool("True")` → `True` |
| CLng | `CLng(x)` | 未対応 | 0 | `CLng(x)` → TODO: unsupported function call (not in the confirmed Tier1 set): CLng(...) |
| CDec | `CDec(x)` | 未対応 | 1 | `CDec(x)` → TODO: unsupported function call (not in the confirmed Tier1 set): CDec(...) |
| CDate | `CDate("2026/01/05")` | 未対応 | 1 | `CDate("2026/01/05")` → TODO: unsupported function call (not in the confirmed Tier1 set): CDate(...) |
| CSng | `CSng(x)` | 未対応 | 0 | `CSng(x)` → TODO: unsupported function call (not in the confirmed Tier1 set): CSng(...) |
| CShort | `CShort(n)` | 未対応 | 0 | `CShort(n)` → TODO: unsupported function call (not in the confirmed Tier1 set): CShort(...) |
| CByte | `CByte(n)` | 未対応 | 0 | `CByte(n)` → TODO: unsupported function call (not in the confirmed Tier1 set): CByte(...) |
| CChar | `CChar("a")` | 未対応 | 0 | `CChar("a")` → TODO: unsupported function call (not in the confirmed Tier1 set): CChar(...) |
| CObj | `CObj(n)` | 未対応 | 0 | `CObj(n)` → TODO: unsupported function call (not in the confirmed Tier1 set): CObj(...) |
| CUInt | `CUInt(n)` | 未対応 | 0 | `CUInt(n)` → TODO: unsupported function call (not in the confirmed Tier1 set): CUInt(...) |
| CULng | `CULng(n)` | 未対応 | 0 | `CULng(n)` → TODO: unsupported function call (not in the confirmed Tier1 set): CULng(...) |
| CUShort | `CUShort(n)` | 未対応 | 0 | `CUShort(n)` → TODO: unsupported function call (not in the confirmed Tier1 set): CUShort(...) |
| CSByte | `CSByte(n)` | 未対応 | 0 | `CSByte(n)` → TODO: unsupported function call (not in the confirmed Tier1 set): CSByte(...) |
| CType | `CType(obj, String)` | 変換する | 21 | `CType(obj, String)` → `obj` |
| DirectCast | `DirectCast(obj, String)` | 未対応 | 1 | `DirectCast(obj, String)` → TODO: unsupported function call (not in the confirmed Tier1 set): DirectCast(...) |
| TryCast | `TryCast(obj, String)` | 未対応 | 2 | `TryCast(obj, String)` → TODO: unsupported function call (not in the confirmed Tier1 set): TryCast(...) |
| GetType | `GetType(String)` | 変換しない | 25 | `GetType(String)` → TODO: unsupported function call (not in the confirmed Tier1 set): GetType(...)<br>コーパスの 25 件のほとんどは REFramework の `in_TransactionItem.GetType Is GetType(QueueItem)`。生成コードには Orchestrator のキュー(QueueItem)を表すものが無く(Get Transaction Item を変換しない)、.NET の型を Python の型に対応させる表も無いので変換しない(知見365) |
| NameOf | `NameOf(s)` | 未対応 | 0 | `NameOf(s)` → TODO: unsupported function call (not in the confirmed Tier1 set): NameOf(...) |

### 4. New(オブジェクトの生成)

| 項目 | 例 | 状態 | コーパス | 変換の結果・理由 |
|---|---|---|---:|---|
| New Exception(…) | `New Exception("x")` | 変換する | 72 | `New Exception("x")` → `Exception('x')` |
| New BusinessRuleException(…) | `New BusinessRuleException("x")` | 変換する | 91 | `New BusinessRuleException("x")` → `BusinessRuleException('x')` |
| New ApplicationException・ArgumentException など | `New ArgumentException("x")` | 一部 | 118 | `New ArgumentException("x")` → `ArgumentException('x')`<br>`New SystemException("x")` → `SystemException('x')`<br>`New WebException("x")` → TODO: New WebException(...) is not a confirmed-safe exception constructor — refusing to guess...<br>メッセージ 1 つの ApplicationException・SystemException・ArgumentException だけ(知見358)。コーパスでほかは ExcelException・WebException の数件 |
| New List(Of T) | `New List(Of String)` | 変換する | 329 | `New List(Of String)` → `[]` |
| New Dictionary(Of K, V) | `New Dictionary(Of String, Object)` | 変換する | 56 | `New Dictionary(Of String, Object)` → `{}` |
| New DataTable | `New DataTable` | 変換しない | 38 | `New DataTable` → TODO: VB expression failed to parse: New DataTable<br>生成コードの DataTable は辞書行のリストで、空のリストは列を持てない(後の AddDataColumn・AddDataRow の意味が変わる)。Extract Structured Data の出力先の既定値だけ [] にする(知見357) |
| New DateTime(…) | `New DateTime(2026, 1, 5)` | 未対応 | 0 | `New DateTime(2026, 1, 5)` → TODO: New DateTime(...) is not a confirmed-safe exception constructor — refusing to guess the... |
| New TimeSpan(…) | `New TimeSpan(0, 0, 5)` | 未対応 | 0 | `New TimeSpan(0, 0, 5)` → TODO: New TimeSpan(...) is not a confirmed-safe exception constructor — refusing to guess the... |
| New String(c, n) | `New String("-"c, 3)` | 未対応 | 13 | `New String("-"c, 3)` → TODO: New String(...) is not a confirmed-safe exception constructor — refusing to guess the s... |
| New Random | `New Random().Next(1, 10)` | 未対応 | 8 | `New Random().Next(1, 10)` → TODO: VB expression failed to parse: New Random().Next(1, 10) |
| コレクション初期化子 From {…} | `New List(Of String) From {"a"}` | 未対応 | 14 | `New List(Of String) From {"a"}` → TODO: VB expression failed to parse: New List(Of String) From {"a"} |
| オブジェクト初期化子 With {…}・匿名型 | `New With {.A = 1}` | 未対応 | 6 | `New With {.A = 1}` → TODO: VB expression failed to parse: New With {.A = 1} |
| New SecureString・NetworkCredential | `New System.Net.NetworkCredential("", s).Password` | 変換する | 15 | `New System.Net.NetworkCredential("", s).Password` → `_vb_cstr(s)` |

### 5. ラムダ・LINQ

| 項目 | 例 | 状態 | コーパス | 変換の結果・理由 |
|---|---|---|---:|---|
| Function(x) 式(Select の引数) | `arr.Select(Function(a) a.Trim).ToList` | 変換する | 96 | `arr.Select(Function(a) a.Trim).ToList` → `[_vb_trim(a) for a in arr]` |
| Sub(x) ラムダ・複数行のラムダ | `` | 対象外 | 0 | 式の中の Sub ラムダは値を返さず、UiPath の式では使い道がない(Invoke Code で書く) |
| クエリ式 From … In … Where … Select | `From a In arr Where a <> "" Select a` | 未対応 | 6 | `From a In arr Where a <> "" Select a` → TODO: VB expression failed to parse: From a In arr Where a <> "" Select a |
| .AsEnumerable | `dt.AsEnumerable().Select(Function(r) r("a").ToString).ToList` | 変換する | 32 | `dt.AsEnumerable().Select(Function(r) r("a").ToString).ToList` → `[_vb_cstr(_vb_dt_cell(r, 'a'), g=True) for r in _vb_dt_rows(dt)]` |
| .Select(LINQ) | `arr.Select(Function(a) a.Trim).ToArray` | 一部 | 47 | `arr.Select(Function(a) a.Trim).ToArray` → `[_vb_trim(a) for a in arr]`<br>`arr.Select(Function(a) a.Trim)` → TODO: LINQ result used without ToList/ToArray/String.Join (deferred execution)<br>ToList・ToArray・String.Join で使うときだけ(遅延のまま使う形は TODO) |
| .Where | `arr.Where(Function(a) a <> "").ToList` | 一部 | 67 | `arr.Where(Function(a) a <> "").ToList` → `list((a for a in arr if _vb_bool((lambda _t: _t[0] != _t[1])(_vb_cmp(a, '')))))`<br>`arr.Where(Function(a) a <> "")` → TODO: LINQ result used without ToList/ToArray/String.Join (deferred execution)<br>ToList・ToArray・String.Join・First・Any・Count などで使い切るときだけ(遅延のまま使う形は TODO、知見359) |
| .Distinct | `arr.Distinct().ToList` | 変換する | 35 | `arr.Distinct().ToList` → `_vb_distinct(arr)` |
| .ToList・.ToArray | `lst.ToList` | 変換する | 108 | `lst.ToList` → `list(lst)`<br>`arr.ToArray` → `list(arr)` |
| .First・.Last | `arr.First` | 一部 | 24 | `arr.First` → `_vb_first(arr)`<br>`s.Split(","c).Last` → `_vb_last((s).split(','))`<br>`arr.First(Function(a) a = "x")` → `_vb_first((a for a in arr if _vb_bool((lambda _t: _t[0] == _t[1])(_vb_cmp(a, 'x')))), '...`<br>`arr.Last(Function(a) a = "x")` → TODO: lambda (Function ...) outside a confirmed LINQ call<br>`arr.Select(Function(a) a.Trim).First` → TODO: unsupported member .First here<br>Last(条件) は .NET の版で後ろから調べ、Select・Distinct の後は先に全部を評価するので TODO(知見359) |
| .FirstOrDefault | `arr.FirstOrDefault` | 未対応 | 2 | `arr.FirstOrDefault` → TODO: unsupported member access: .FirstOrDefault |
| .Any | `arr.Any` | 一部 | 27 | `arr.Any` → `any((True for _ in arr))`<br>`arr.Any(Function(a) a = "x")` → `any((_vb_bool((lambda _t: _t[0] == _t[1])(_vb_cmp(a, 'x'))) for a in arr))`<br>`row.ItemArray.Any(Function(a) a Is Nothing)` → TODO: lambda (Function ...) outside a confirmed LINQ call<br>配列・List・AsEnumerable の行が元のときだけ(ItemArray は未対応、知見359) |
| .All | `arr.All(Function(a) a <> "")` | 変換する | 5 | `arr.All(Function(a) a <> "")` → `all((_vb_bool((lambda _t: _t[0] != _t[1])(_vb_cmp(a, ''))) for a in arr))` |
| .Count(条件) | `arr.Count(Function(a) a = "x")` | 変換する | 0 | `arr.Count(Function(a) a = "x")` → `sum(1 for _ in (a for a in arr if _vb_bool((lambda _t: _t[0] == _t[1])(_vb_cmp(a, 'x')))))` |
| .Sum・.Max・.Min・.Average | `dt.AsEnumerable().Sum(Function(r) CDbl(r("a")))` | 未対応 | 8 | `dt.AsEnumerable().Sum(Function(r) CDbl(r("a")))` → TODO: unsupported member .Sum here<br>`lst.Max` → TODO: unsupported member access: .Max |
| .OrderBy・.OrderByDescending | `arr.OrderBy(Function(a) a).ToList` | 変換しない | 5 | `arr.OrderBy(Function(a) a).ToList` → TODO: lambda (Function ...) outside a confirmed LINQ call<br>文字列の既定の比較(Comparer(Of String).Default)はカルチャの規則で、Python の文字コード順と違う(知見359) |
| .GroupBy | `dt.AsEnumerable().GroupBy(Function(r) r("a").ToString).ToList` | 未対応 | 0 | `dt.AsEnumerable().GroupBy(Function(r) r("a").ToString).ToList` → TODO: unsupported member .GroupBy here |
| .Skip・.Take | `arr.Skip(1).ToList` | 未対応 | 3 | `arr.Skip(1).ToList` → TODO: unsupported chained method call: .Skip(...)<br>`arr.Take(2).ToList` → TODO: unsupported chained method call: .Take(...) |
| .Concat・.Union・.Except・.Intersect | `arr.Concat(arr).ToList` | 未対応 | 2 | `arr.Concat(arr).ToList` → TODO: unsupported chained method call: .Concat(...) |
| .Contains(配列・List) | `arr.Contains("a")` | 変換する | 76 | `arr.Contains("a")` → `('a') in (arr)`<br>`lst.Contains("a")` → `('a') in (lst)` |
| .Cast(Of T)・.OfType(Of T) | `arr.Cast(Of String).ToList` | 未対応 | 3 | `arr.Cast(Of String).ToList` → TODO: VB expression failed to parse: arr.Cast(Of String).ToList |
| .Aggregate | `arr.Aggregate(Function(a, c) a & c)` | 未対応 | 0 | `arr.Aggregate(Function(a, c) a & c)` → TODO: VB expression failed to parse: arr.Aggregate(Function(a, c) a & c) |
| .Reverse | `arr.Reverse.ToList` | 未対応 | 0 | `arr.Reverse.ToList` → TODO: unsupported member access: .ToList |
| Enumerable.Range | `Enumerable.Range(1, 3).ToList` | 未対応 | 0 | `Enumerable.Range(1, 3).ToList` → TODO: unsupported chained method call: .Range(...) |

### 6. Microsoft.VisualBasic の関数

| 項目 | 例 | 状態 | コーパス | 変換の結果・理由 |
|---|---|---|---:|---|
| Len | `Len(s)` | 変換する | 0 | `Len(s)` → `len(s)` |
| Left | `Left(s, 2)` | 未対応 | 0 | `Left(s, 2)` → TODO: unsupported function call (not in the confirmed Tier1 set): Left(...) |
| Right | `Right(s, 2)` | 未対応 | 0 | `Right(s, 2)` → TODO: unsupported function call (not in the confirmed Tier1 set): Right(...) |
| Mid | `Mid(s, 2, 3)` | 未対応 | 0 | `Mid(s, 2, 3)` → TODO: unsupported function call (not in the confirmed Tier1 set): Mid(...) |
| InStr | `InStr(s, "a")` | 未対応 | 0 | `InStr(s, "a")` → TODO: unsupported function call (not in the confirmed Tier1 set): InStr(...) |
| InStrRev | `InStrRev(s, "a")` | 未対応 | 0 | `InStrRev(s, "a")` → TODO: unsupported function call (not in the confirmed Tier1 set): InStrRev(...) |
| Replace | `Replace(s, "a", "b")` | 未対応 | 0 | `Replace(s, "a", "b")` → TODO: unsupported function call (not in the confirmed Tier1 set): Replace(...) |
| Split | `Split(s, ",")` | 変換する | 16 | `Split(s, ",")` → `s.split(',')` |
| Join | `Join(arr, ",")` | 未対応 | 0 | `Join(arr, ",")` → TODO: unsupported function call (not in the confirmed Tier1 set): Join(...) |
| Trim | `Trim(s)` | 未対応 | 0 | `Trim(s)` → TODO: unsupported function call (not in the confirmed Tier1 set): Trim(...) |
| LTrim | `LTrim(s)` | 未対応 | 1 | `LTrim(s)` → TODO: unsupported function call (not in the confirmed Tier1 set): LTrim(...) |
| RTrim | `RTrim(s)` | 未対応 | 0 | `RTrim(s)` → TODO: unsupported function call (not in the confirmed Tier1 set): RTrim(...) |
| UCase | `UCase(s)` | 未対応 | 0 | `UCase(s)` → TODO: unsupported function call (not in the confirmed Tier1 set): UCase(...) |
| LCase | `LCase(s)` | 未対応 | 0 | `LCase(s)` → TODO: unsupported function call (not in the confirmed Tier1 set): LCase(...) |
| StrComp | `StrComp(s, "a")` | 未対応 | 0 | `StrComp(s, "a")` → TODO: unsupported function call (not in the confirmed Tier1 set): StrComp(...) |
| StrReverse | `StrReverse(s)` | 未対応 | 0 | `StrReverse(s)` → TODO: unsupported function call (not in the confirmed Tier1 set): StrReverse(...) |
| Space | `Space(3)` | 未対応 | 0 | `Space(3)` → TODO: unsupported function call (not in the confirmed Tier1 set): Space(...) |
| Format | `Format(x, "0.00")` | 未対応 | 0 | `Format(x, "0.00")` → TODO: unsupported function call (not in the confirmed Tier1 set): Format(...) |
| FormatNumber | `FormatNumber(x, 2)` | 未対応 | 0 | `FormatNumber(x, 2)` → TODO: unsupported function call (not in the confirmed Tier1 set): FormatNumber(...) |
| FormatDateTime | `FormatDateTime(d)` | 未対応 | 0 | `FormatDateTime(d)` → TODO: unsupported function call (not in the confirmed Tier1 set): FormatDateTime(...) |
| Asc | `Asc("a")` | 未対応 | 0 | `Asc("a")` → TODO: unsupported function call (not in the confirmed Tier1 set): Asc(...) |
| AscW | `AscW("a")` | 未対応 | 0 | `AscW("a")` → TODO: unsupported function call (not in the confirmed Tier1 set): AscW(...) |
| Chr | `Chr(65)` | 未対応 | 1 | `Chr(65)` → TODO: unsupported function call (not in the confirmed Tier1 set): Chr(...) |
| ChrW | `ChrW(65)` | 変換する | 0 | `ChrW(65)` → `'A'` |
| Val | `Val("12a")` | 未対応 | 0 | `Val("12a")` → TODO: unsupported function call (not in the confirmed Tier1 set): Val(...) |
| Str | `Str(n)` | 未対応 | 0 | `Str(n)` → TODO: unsupported function call (not in the confirmed Tier1 set): Str(...) |
| Hex | `Hex(n)` | 未対応 | 0 | `Hex(n)` → TODO: unsupported function call (not in the confirmed Tier1 set): Hex(...) |
| Fix | `Fix(x)` | 未対応 | 0 | `Fix(x)` → TODO: unsupported function call (not in the confirmed Tier1 set): Fix(...) |
| Int | `Int(x)` | 未対応 | 0 | `Int(x)` → TODO: unsupported function call (not in the confirmed Tier1 set): Int(...) |
| IsNumeric | `IsNumeric(s)` | 未対応 | 0 | `IsNumeric(s)` → TODO: unsupported function call (not in the confirmed Tier1 set): IsNumeric(...) |
| IsDate | `IsDate(s)` | 未対応 | 0 | `IsDate(s)` → TODO: unsupported function call (not in the confirmed Tier1 set): IsDate(...) |
| IsNothing | `IsNothing(obj)` | 変換する | 16 | `IsNothing(obj)` → `(obj is None)` |
| IsDBNull | `IsDBNull(row("a"))` | 未対応 | 0 | `IsDBNull(row("a"))` → TODO: unsupported function call (not in the confirmed Tier1 set): IsDBNull(...) |
| IsArray | `IsArray(obj)` | 未対応 | 0 | `IsArray(obj)` → TODO: unsupported function call (not in the confirmed Tier1 set): IsArray(...) |
| TypeName | `TypeName(obj)` | 未対応 | 0 | `TypeName(obj)` → TODO: unsupported function call (not in the confirmed Tier1 set): TypeName(...) |
| UBound | `UBound(arr)` | 未対応 | 0 | `UBound(arr)` → TODO: unsupported function call (not in the confirmed Tier1 set): UBound(...) |
| LBound | `LBound(arr)` | 未対応 | 0 | `LBound(arr)` → TODO: unsupported function call (not in the confirmed Tier1 set): LBound(...) |
| IIf | `IIf(b, "y", "n")` | 未対応 | 0 | `IIf(b, "y", "n")` → TODO: unsupported function call (not in the confirmed Tier1 set): IIf(...) |
| Choose | `Choose(n, "a", "b")` | 未対応 | 0 | `Choose(n, "a", "b")` → TODO: unsupported function call (not in the confirmed Tier1 set): Choose(...) |
| Environ | `Environ("TEMP")` | 未対応 | 0 | `Environ("TEMP")` → TODO: unsupported function call (not in the confirmed Tier1 set): Environ(...) |
| DateAdd | `DateAdd(DateInterval.Day, 1, d)` | 未対応 | 0 | `DateAdd(DateInterval.Day, 1, d)` → TODO: unsupported member access: .Day |
| DateDiff | `DateDiff(DateInterval.Day, d, d2)` | 未対応 | 0 | `DateDiff(DateInterval.Day, d, d2)` → TODO: unsupported member access: .Day |
| DatePart | `DatePart(DateInterval.Month, d)` | 未対応 | 0 | `DatePart(DateInterval.Month, d)` → TODO: unsupported member access: .Month |
| DateSerial | `DateSerial(2026, 1, 5)` | 未対応 | 0 | `DateSerial(2026, 1, 5)` → TODO: unsupported function call (not in the confirmed Tier1 set): DateSerial(...) |
| DateValue | `DateValue("2026/01/05")` | 未対応 | 0 | `DateValue("2026/01/05")` → TODO: unsupported function call (not in the confirmed Tier1 set): DateValue(...) |
| Year・Month・Day | `Year(d)` | 未対応 | 0 | `Year(d)` → TODO: unsupported function call (not in the confirmed Tier1 set): Year(...) |
| Hour・Minute・Second | `Hour(d)` | 未対応 | 0 | `Hour(d)` → TODO: unsupported function call (not in the confirmed Tier1 set): Hour(...) |
| Weekday | `Weekday(d)` | 未対応 | 0 | `Weekday(d)` → TODO: unsupported function call (not in the confirmed Tier1 set): Weekday(...) |
| WeekdayName | `WeekdayName(1)` | 未対応 | 0 | `WeekdayName(1)` → TODO: unsupported function call (not in the confirmed Tier1 set): WeekdayName(...) |
| MonthName | `MonthName(1)` | 未対応 | 0 | `MonthName(1)` → TODO: unsupported function call (not in the confirmed Tier1 set): MonthName(...) |
| TimeSerial | `TimeSerial(1, 2, 3)` | 未対応 | 0 | `TimeSerial(1, 2, 3)` → TODO: unsupported function call (not in the confirmed Tier1 set): TimeSerial(...) |
| TimeValue | `TimeValue("10:00")` | 未対応 | 0 | `TimeValue("10:00")` → TODO: unsupported function call (not in the confirmed Tier1 set): TimeValue(...) |
| StrConv | `StrConv(s, VbStrConv.Wide)` | 未対応 | 0 | `StrConv(s, VbStrConv.Wide)` → TODO: unsupported member access: .Wide |
| StrDup | `StrDup(3, "a")` | 未対応 | 0 | `StrDup(3, "a")` → TODO: unsupported function call (not in the confirmed Tier1 set): StrDup(...) |
| Filter | `Filter(arr, "a")` | 未対応 | 0 | `Filter(arr, "a")` → TODO: unsupported function call (not in the confirmed Tier1 set): Filter(...) |
| GetChar | `GetChar(s, 1)` | 未対応 | 0 | `GetChar(s, 1)` → TODO: unsupported function call (not in the confirmed Tier1 set): GetChar(...) |
| Oct | `Oct(n)` | 未対応 | 0 | `Oct(n)` → TODO: unsupported function call (not in the confirmed Tier1 set): Oct(...) |
| FormatCurrency | `FormatCurrency(x)` | 未対応 | 0 | `FormatCurrency(x)` → TODO: unsupported function call (not in the confirmed Tier1 set): FormatCurrency(...) |
| FormatPercent | `FormatPercent(x)` | 未対応 | 0 | `FormatPercent(x)` → TODO: unsupported function call (not in the confirmed Tier1 set): FormatPercent(...) |
| Switch | `Switch(b, "a", True, "b")` | 未対応 | 0 | `Switch(b, "a", True, "b")` → TODO: unsupported function call (not in the confirmed Tier1 set): Switch(...) |
| VarType | `VarType(obj)` | 未対応 | 0 | `VarType(obj)` → TODO: unsupported function call (not in the confirmed Tier1 set): VarType(...) |
| DateString・TimeString・TimeOfDay | `TimeOfDay` | 未対応 | 0 | `TimeOfDay` → TODO: unsupported Visual Basic built-in: TimeOfDay |
| MsgBox | `` | 対象外 | 0 | 画面・外部への副作用のある関数。式の値として使う前提の変換表の対象外(活動で書く) |
| InputBox | `` | 対象外 | 7 | 画面・外部への副作用のある関数。式の値として使う前提の変換表の対象外(活動で書く) |
| Shell | `` | 対象外 | 0 | 画面・外部への副作用のある関数。式の値として使う前提の変換表の対象外(活動で書く) |
| CreateObject | `` | 対象外 | 0 | 画面・外部への副作用のある関数。式の値として使う前提の変換表の対象外(活動で書く) |
| CallByName | `` | 対象外 | 0 | 画面・外部への副作用のある関数。式の値として使う前提の変換表の対象外(活動で書く) |
| AppActivate | `` | 対象外 | 0 | 画面・外部への副作用のある関数。式の値として使う前提の変換表の対象外(活動で書く) |
| Beep | `` | 対象外 | 0 | 画面・外部への副作用のある関数。式の値として使う前提の変換表の対象外(活動で書く) |
| Now・Today | `Now` | 変換する | 292 | `Now` → `datetime.datetime.now()`<br>`Today` → `datetime.date.today()` |
| Timer | `Timer` | 未対応 | 0 | `Timer` → TODO: unsupported Visual Basic built-in: Timer |
| vbCrLf・vbLf・vbCr・vbTab・vbNewLine | `vbCrLf` | 変換する | 39 | `vbCrLf` → `'\r\n'`<br>`vbNewLine` → `'\r\n'` |
| vbNullString・vbBack など | `vbNullString` | 変換する | 0 | `vbNullString` → `None` |
| ControlChars.CrLf など | `ControlChars.CrLf` | 未対応 | 0 | `ControlChars.CrLf` → TODO: unsupported static member: ControlChars.CrLf |

### 7. String

| 項目 | 例 | 状態 | コーパス | 変換の結果・理由 |
|---|---|---|---:|---|
| .ToString | `n.ToString` | 変換する | 2188 | `n.ToString` → `_vb_cstr(n, g=True)`<br>`obj.ToString()` → `_vb_cstr(obj, g=True)` |
| .ToUpper・.ToLower | `s.ToUpper` | 変換する | 75 | `s.ToUpper` → `s.upper()`<br>`s.ToLower()` → `s.lower()` |
| .Trim | `s.Trim` | 変換する | 142 | `s.Trim` → `_vb_trim(s)`<br>`s.Trim()` → `_vb_trim(s)` |
| .TrimStart・.TrimEnd | `s.TrimEnd("/"c)` | 変換する | 2 | `s.TrimEnd("/"c)` → `(s).rstrip('/')`<br>`s.TrimStart` → `_vb_trim_start(s)` |
| .Substring | `s.Substring(1)` | 変換する | 76 | `s.Substring(1)` → `_vb_substring(s, 1)`<br>`s.Substring(1, 2)` → `_vb_substring(s, 1, 2)`<br>範囲の外は ArgumentOutOfRangeException。BMP の外の文字を含む文字列は実行時に止める(知見359) |
| .Contains(文字列) | `s.Contains("a")` | 変換する | 75 | `s.Contains("a")` → `('a') in (s)` |
| .StartsWith・.EndsWith | `s.StartsWith("a")` | 変換する | 14 | `s.StartsWith("a")` → `_vb_str_search('StartsWith', s, 'a')`<br>`s.EndsWith("a")` → `_vb_str_search('EndsWith', s, 'a')`<br>カルチャの規則の比較。ja-JP の全角と半角・無視される文字・結合文字などで文字コードの比較と違うので、探す文字列が ASCII で、違いの出ない文字だけの文字列のときに変換し、ほかは実行時に止める(知見361) |
| .IndexOf・.LastIndexOf | `s.IndexOf("a")` | 変換する | 88 | `s.IndexOf("a")` → `_vb_str_search('IndexOf', s, 'a')`<br>`s.LastIndexOf("a")` → `_vb_str_search('LastIndexOf', s, 'a')`<br>カルチャの規則の比較。ja-JP の全角と半角・無視される文字・結合文字などで文字コードの比較と違うので、探す文字列が ASCII で、違いの出ない文字だけの文字列のときに変換し、ほかは実行時に止める(知見361) |
| .IndexOfAny | `s.IndexOfAny({"a"c, "b"c})` | 未対応 | 1 | `s.IndexOfAny({"a"c, "b"c})` → TODO: unsupported chained method call: .IndexOfAny(...) |
| .Replace | `s.Replace("a", "b")` | 変換する | 65 | `s.Replace("a", "b")` → `(s).replace('a', 'b')` |
| .Split | `s.Split(","c)` | 一部 | 58 | `s.Split(","c)` → `(s).split(',')`<br>`s.Split({vbCrLf}, StringSplitOptions.RemoveEmptyEntries)` → `_vb_split(s, ['\r\n'], True)`<br>`s.Split(",")` → `(s).split(',')`<br>`s.Split(","c)(0)` → TODO: unsupported member .(...) here<br>1 引数の文字列(",")は先頭の 1 文字になるので確かめていない |
| .PadLeft・.PadRight | `s.PadLeft(5, "0"c)` | 未対応 | 2 | `s.PadLeft(5, "0"c)` → TODO: unsupported chained method call: .PadLeft(...)<br>`s.PadRight(5)` → TODO: unsupported chained method call: .PadRight(...) |
| .Insert・.Remove | `s.Insert(1, "a")` | 変換する | 25 | `s.Insert(1, "a")` → `_vb_str_insert(s, 1, 'a')`<br>`s.Remove(1)` → `_vb_str_remove(s, 1)`<br>`s.Remove(1, 2)` → `_vb_str_remove(s, 1, 2)`<br>範囲の外は ArgumentOutOfRangeException。Remove(Length) は .NET の版で違うので実行時に止める(知見359) |
| .Length | `s.Length` | 変換する | 41 | `s.Length` → `len(s)` |
| .Chars・s(i) | `s.Chars(0)` | 一部 | 6 | `s.Chars(0)` → `_vb_str_chars(s, 0)`<br>`s(0)` → TODO: unsupported function call (not in the confirmed Tier1 set): s(...)<br>s.Chars(i) は変換する(実機 run 56)。s(i) は String の変数の型を追っていないので TODO(知見367) |
| .Equals | `s.Equals("a")` | 変換する | 67 | `s.Equals("a")` → `_vb_equals(s, 'a')` |
| .CompareTo | `s.CompareTo("a")` | 未対応 | 0 | `s.CompareTo("a")` → TODO: unsupported chained method call: .CompareTo(...) |
| .ToCharArray | `s.ToCharArray` | 未対応 | 8 | `s.ToCharArray` → TODO: unsupported member access: .ToCharArray |
| .Normalize | `s.Normalize` | 未対応 | 0 | `s.Normalize` → TODO: unsupported member access: .Normalize |
| String.IsNullOrEmpty | `String.IsNullOrEmpty(s)` | 変換する | 111 | `String.IsNullOrEmpty(s)` → `(not (s))` |
| String.IsNullOrWhiteSpace | `String.IsNullOrWhiteSpace(s)` | 変換する | 143 | `String.IsNullOrWhiteSpace(s)` → `(not (s or '').strip())` |
| String.Join | `String.Join(",", arr)` | 変換する | 30 | `String.Join(",", arr)` → `(lambda _s, _xs: ('' if _s is None else _s).join(_vb_cstr(_vb_scalar(_x), g=True) for _...`<br>`String.Join(",", lst)` → `(lambda _s, _xs: ('' if _s is None else _s).join(_vb_cstr(_vb_scalar(_x), g=True) for _...` |
| String.Format | `String.Format("{0}-{1}", s, n)` | 変換する | 105 | `String.Format("{0}-{1}", s, n)` → `(lambda _a0, _a1: _vb_cstr(_vb_scalar(_a0), g=True) + '-' + _vb_cstr(_vb_scalar(_a1), g...`<br>`String.Format("{0:yyyy/MM/dd}", d)` → `(lambda _a0: _vb_fmt_item(_a0, lambda _d: f"{_d.year:04d}/{_d.month:02d}/{_d.day:02d}")...`<br>`String.Format("{0:N0}", n)` → `(lambda _a0: _vb_fmt_item(_a0, lambda _d: f"N0"))(n)`<br>数値の書式({0:N0}・{0:D3})は実行時に止める |
| String.Concat | `String.Concat(s, "a")` | 変換する | 0 | `String.Concat(s, "a")` → `_vb_cstr(s, g=True) + _vb_cstr('a', g=True)` |
| String.Compare・String.Equals | `String.Compare(s, "a", True)` | 未対応 | 0 | `String.Compare(s, "a", True)` → TODO: unsupported chained method call: .Compare(...) |
| String.Empty | `String.Empty` | 変換する | 44 | `String.Empty` → `''` |

### 8. 数値・Math・Convert

| 項目 | 例 | 状態 | コーパス | 変換の結果・理由 |
|---|---|---|---:|---|
| Integer.Parse・Int32.Parse | `Integer.Parse(s)` | 未対応 | 3 | `Integer.Parse(s)` → TODO: unsupported chained method call: .Parse(...)<br>`Int32.Parse(s)` → TODO: unsupported chained method call: .Parse(...) |
| Double.Parse・Decimal.Parse | `Double.Parse(s)` | 未対応 | 1 | `Double.Parse(s)` → TODO: unsupported chained method call: .Parse(...) |
| Integer.TryParse など | `Integer.TryParse(s, n)` | 未対応 | 2 | `Integer.TryParse(s, n)` → TODO: unsupported chained method call: .TryParse(...) |
| 数値の ToString(書式) | `n.ToString("D3")` | 一部 | 44 | `n.ToString("D3")` → `_vb_num_format(n, 'D3')`<br>`x.ToString("N2")` → `_vb_num_format(x, 'N2')`<br>`n.ToString("000")` → `_vb_num_format(n, '000')`<br>`x.ToString("N")` → TODO: unsupported chained method call: .ToString(...)<br>`x.ToString("0.00")` → TODO: unsupported chained method call: .ToString(...)<br>D(整数)・0 だけの書式(整数)・桁を書いた N0〜N2(整数・Double)だけ(実機 run 54、知見364)。桁の無い N は ja-JP が 3 桁で Invariant が 2 桁、0 の書式の Double・Decimal の N は 0 から遠い方へ丸めるので変換しない |
| Math.Round | `Math.Round(x)` | 未対応 | 2 | `Math.Round(x)` → TODO: unsupported chained method call: .Round(...)<br>`Math.Round(x, 2)` → TODO: unsupported chained method call: .Round(...) |
| Math.Floor・Math.Ceiling | `Math.Floor(x)` | 一部 | 1 | `Math.Floor(x)` → `_vb_math_floor(x)`<br>`Math.Ceiling(x)` → TODO: unsupported chained method call: .Ceiling(...) |
| Math.Abs・Math.Max・Math.Min | `Math.Abs(x)` | 未対応 | 5 | `Math.Abs(x)` → TODO: unsupported chained method call: .Abs(...)<br>`Math.Max(n, i)` → TODO: unsupported chained method call: .Max(...) |
| Math.Pow・Math.Sqrt | `Math.Pow(x, 2)` | 未対応 | 0 | `Math.Pow(x, 2)` → TODO: unsupported chained method call: .Pow(...) |
| Convert.ToInt32 | `Convert.ToInt32(s)` | 変換する | 18 | `Convert.ToInt32(s)` → `_net_to_int32(s)` |
| Convert.ToDouble・ToDecimal | `Convert.ToDouble(s)` | 一部 | 15 | `Convert.ToDouble(s)` → `_net_to_double(s)`<br>`Convert.ToDecimal(s)` → TODO: unsupported chained method call: .ToDecimal(...)<br>ToDouble は数値・Boolean・Nothing と、ASCII の数字・桁区切り・指数の文字列だけ(実機 run 55、知見365)。ToDecimal は生成コードが Decimal を float で持つので変換しない |
| Convert.ToString | `Convert.ToString(n)` | 未対応 | 7 | `Convert.ToString(n)` → TODO: unsupported chained method call: .ToString(...) |
| Convert.ToBoolean | `Convert.ToBoolean(s)` | 変換する | 30 | `Convert.ToBoolean(s)` → `_net_to_boolean(s)` |
| Convert.ToDateTime | `Convert.ToDateTime(s)` | 未対応 | 1 | `Convert.ToDateTime(s)` → TODO: Convert.ToDateTime(value) depends on the current culture's date format, which cannot be... |
| Integer.MaxValue など | `Integer.MaxValue` | 未対応 | 0 | `Integer.MaxValue` → TODO: unsupported static member: Integer.MaxValue |

### 9. DateTime・TimeSpan

| 項目 | 例 | 状態 | コーパス | 変換の結果・理由 |
|---|---|---|---:|---|
| DateTime.Now・DateTime.Today | `DateTime.Now` | 変換する | 27 | `DateTime.Now` → `datetime.datetime.now()`<br>`DateTime.Today` → `datetime.date.today()` |
| DateTime.UtcNow | `DateTime.UtcNow` | 未対応 | 0 | `DateTime.UtcNow` → TODO: unsupported static member: DateTime.UtcNow |
| .ToString(日付の書式) | `d.ToString("yyyy/MM/dd")` | 一部 | 151 | `d.ToString("yyyy/MM/dd")` → `(lambda _d: f"{_d.year:04d}/{_d.month:02d}/{_d.day:02d}")(_vb_to_datetime(d))`<br>`Now.ToString("yyyyMMdd_HHmmss")` → `(lambda _d: f"{_d.year:04d}{_d.month:02d}{_d.day:02d}_{_d.hour:02d}{_d.minute:02d}{_d.s...`<br>`d.ToString("MMM")` → TODO: unsupported chained method call: .ToString(...)<br>名前の月・曜日(MMM・ddd)とタイムゾーンはカルチャで変わるので変換しない |
| .AddDays | `d.AddDays(-1)` | 変換する | 3 | `d.AddDays(-1)` → `_vb_add_days(d, -_vb_num(1))`<br>`Today.AddDays(1)` → `_vb_add_days(datetime.date.today(), 1)`<br>整数の日数だけ(端数は実行時に止める) |
| .AddMonths・.AddYears | `d.AddMonths(1)` | 未対応 | 0 | `d.AddMonths(1)` → TODO: unsupported chained method call: .AddMonths(...)<br>`d.AddYears(1)` → TODO: unsupported chained method call: .AddYears(...) |
| .AddHours・.AddMinutes・.AddSeconds | `d.AddHours(1)` | 未対応 | 0 | `d.AddHours(1)` → TODO: unsupported chained method call: .AddHours(...)<br>`d.AddSeconds(1)` → TODO: unsupported chained method call: .AddSeconds(...) |
| .Year・.Month・.Day・.Hour・.Minute・.Second・.Millisecond・.DayOfYear | `d.Year` | 変換する | 7 | `d.Year` → `(_vb_to_datetime(d).year)`<br>`d.Month` → `(_vb_to_datetime(d).month)`<br>`Now.Hour` → `(_vb_to_datetime(datetime.datetime.now()).hour)`<br>`d.DayOfYear` → `(_vb_to_datetime(d).timetuple().tm_yday)` |
| .DayOfWeek | `d.DayOfWeek` | 未対応 | 0 | `d.DayOfWeek` → TODO: unsupported member access: .DayOfWeek |
| .Date | `d.Date` | 変換する | 18 | `d.Date` → `_vb_to_datetime(d).replace(hour=0, minute=0, second=0, microsecond=0)` |
| DateTime.Parse | `DateTime.Parse(s)` | 未対応 | 5 | `DateTime.Parse(s)` → TODO: unsupported chained method call: .Parse(...) |
| DateTime.ParseExact | `DateTime.ParseExact(s, "yyyy/MM/dd", CultureInfo.InvariantCulture)` | 一部 | 0 | `DateTime.ParseExact(s, "yyyy/MM/dd", CultureInfo.InvariantCulture)` → `_vb_parse_exact(s, '(?P<y>[0-9]{4})/(?P<M>[0-9]{2})/(?P<d>[0-9]{2})')`<br>`DateTime.ParseExact(s, "yyyy/MM/dd HH:mm", CultureInfo.InvariantCulture)` → TODO: DateTime.ParseExact format 'yyyy/MM/dd HH:mm' is unconfirmed<br>書式は yyyy・MM・dd と区切り / - . だけ(実機 run 47) |
| DateTime.TryParse・TryParseExact | `DateTime.TryParse(s, d)` | 未対応 | 2 | `DateTime.TryParse(s, d)` → TODO: unsupported chained method call: .TryParse(...) |
| DateTime.DaysInMonth | `DateTime.DaysInMonth(2026, 2)` | 未対応 | 0 | `DateTime.DaysInMonth(2026, 2)` → TODO: unsupported chained method call: .DaysInMonth(...) |
| .Subtract・日付の差 d - d2 | `d.Subtract(d2)` | 一部 | 0 | `d.Subtract(d2)` → TODO: unsupported chained method call: .Subtract(...)<br>`d - d2` → `_vb_num(d) - _vb_num(d2)` |
| .ToShortDateString など | `d.ToShortDateString` | 未対応 | 0 | `d.ToShortDateString` → TODO: unsupported member access: .ToShortDateString |
| TimeSpan.FromSeconds など | `TimeSpan.FromSeconds(5)` | 変換する | 11 | `TimeSpan.FromSeconds(5)` → `_vb_timespan_from(5, 10000000)`<br>`TimeSpan.FromMinutes(1)` → `_vb_timespan_from(1, 600000000)`<br>Integer・Double の値だけ。1 マイクロ秒より細かい値は実行時に止める(実機 run 55、知見365)。Delay の Duration が式のときは活動の側で TODO のまま |
| .TotalSeconds など | `ts.TotalSeconds` | 変換する | 10 | `ts.TotalSeconds` → `_vb_timespan_total(ts, 'Seconds')`<br>`ts.TotalMinutes` → `_vb_timespan_total(ts, 'Minutes')` |
| .Seconds・.Minutes など(TimeSpan の部分) | `ts.Seconds` | 未対応 | 3 | `ts.Seconds` → TODO: unsupported member access: .Seconds |

### 10. DataTable・DataRow

| 項目 | 例 | 状態 | コーパス | 変換の結果・理由 |
|---|---|---|---:|---|
| dt.Rows.Count | `dt.Rows.Count` | 変換する | 85 | `dt.Rows.Count` → `_vb_dt_count(dt, 'Rows')` |
| dt.Columns.Count | `dt.Columns.Count` | 未対応 | 0 | `dt.Columns.Count` → TODO: unsupported chained member access: .Columns<br>Extract Structured Data の出力だけ(ほかは列の表し方が確かめられない) |
| dt.Rows(i)("列") | `dt.Rows(0)("a")` | 変換する | 35 | `dt.Rows(0)("a")` → `_vb_dt_cell(_vb_dt_row(dt, 0), 'a')`<br>`dt.Rows(i)("a").ToString` → `_vb_cstr(_vb_dt_cell(_vb_dt_row(dt, i), 'a'), g=True)` |
| dt.Rows(i).Item("列") | `dt.Rows(0).Item("a")` | 変換する | 14 | `dt.Rows(0).Item("a")` → `_vb_dt_cell(_vb_dt_row(dt, 0), 'a')` |
| row("列")・row.Item("列") | `row("a")` | 変換する | 512 | `row("a")` → `_vb_dt_cell(row, 'a')`<br>`row.Item("a")` → `_vb_dt_cell(row, 'a')`<br>ForEachRow の項目など、DataRow と分かる変数。辞書行の列名・リスト行の番号だけ読む(知見357) |
| row(0)(列の番号) | `row(0)` | 変換する | 107 | `row(0)` → `_vb_dt_cell(row, 0)` |
| .Field(Of T) | `row.Field(Of String)("a")` | 未対応 | 2 | `row.Field(Of String)("a")` → TODO: VB expression failed to parse: row.Field(Of String)("a") |
| .ItemArray | `row.ItemArray` | 未対応 | 22 | `row.ItemArray` → TODO: unsupported member access: .ItemArray |
| .Select(フィルターの式) | `dt.Select("a = 'x'")` | 変換しない | 18 | `dt.Select("a = 'x'")` → TODO: unsupported chained method call: .Select(...)<br>DataTable の式の比較規則(大文字小文字・かな・幅)を確かめていない(知見357) |
| .CopyToDataTable | `dt.AsEnumerable().Where(Function(r) r("a").ToString = "x").CopyToDataTable` | 未対応 | 15 | `dt.AsEnumerable().Where(Function(r) r("a").ToString = "x").CopyToDataTable` → TODO: unsupported member .CopyToDataTable here |
| .Copy・.Clone | `dt.Copy` | 一部 | 4 | `dt.Copy` → `[dict(_r) for _r in dt]`<br>`dt.Clone` → TODO: unsupported chained member access: .Clone |
| .DefaultView.ToTable | `dt.DefaultView.ToTable(True)` | 未対応 | 0 | `dt.DefaultView.ToTable(True)` → TODO: unsupported chained member access: .DefaultView |
| .Columns(i).ColumnName | `dt.Columns(0).ColumnName` | 未対応 | 70 | `dt.Columns(0).ColumnName` → TODO: unsupported chained method call: .Columns(...) |
| .NewRow | `dt.NewRow` | 未対応 | 8 | `dt.NewRow` → TODO: unsupported chained member access: .NewRow |
| DBNull.Value | `DBNull.Value` | 未対応 | 0 | `DBNull.Value` → TODO: unsupported member access: .Value |

### 11. Dictionary・List・配列

| 項目 | 例 | 状態 | コーパス | 変換の結果・理由 |
|---|---|---|---:|---|
| dict("キー")・lst(i)・arr(i) | `dict("k")` | 変換する | 151 | `dict("k")` → `dict['k']`<br>`lst(0)` → `lst[0]`<br>`arr(0)` → `arr[0]`<br>コーパスの数は Config("…") だけ(ほかの変数は型が分からない) |
| .ContainsKey | `dict.ContainsKey("k")` | 変換する | 17 | `dict.ContainsKey("k")` → `('k') in (dict)` |
| .Keys・.Values | `dict.Keys` | 未対応 | 11 | `dict.Keys` → TODO: unsupported member access: .Keys<br>`dict.Values` → TODO: unsupported member access: .Values |
| .Count | `dict.Count` | 変換する | 189 | `dict.Count` → `len(dict)`<br>`lst.Count` → `len(lst)` |
| .TryGetValue | `dict.TryGetValue("k", obj)` | 未対応 | 0 | `dict.TryGetValue("k", obj)` → TODO: unsupported chained method call: .TryGetValue(...) |
| .Length(配列) | `arr.Length` | 変換する | 41 | `arr.Length` → `len(arr)` |
| Array.IndexOf | `Array.IndexOf(arr, "a")` | 未対応 | 0 | `Array.IndexOf(arr, "a")` → TODO: unsupported chained method call: .IndexOf(...) |
| .IndexOf(List) | `lst.IndexOf("a")` | 未対応 |  | `lst.IndexOf("a")` → TODO: unsupported method of an array or List: .IndexOf(...)<br>以前は文字列の .find に変換していた(知見356 で TODO に) |

### 12. パス・ファイル・環境

| 項目 | 例 | 状態 | コーパス | 変換の結果・理由 |
|---|---|---|---:|---|
| Path.Combine | `Path.Combine(s, "a.txt")` | 変換する | 18 | `Path.Combine(s, "a.txt")` → `os.path.join(s, 'a.txt')` |
| Path.GetFileName | `Path.GetFileName(s)` | 未対応 | 5 | `Path.GetFileName(s)` → TODO: unsupported chained method call: .GetFileName(...) |
| Path.GetFileNameWithoutExtension | `Path.GetFileNameWithoutExtension(s)` | 変換する | 3 | `Path.GetFileNameWithoutExtension(s)` → `os.path.splitext(os.path.basename(s))[0]` |
| Path.GetExtension | `Path.GetExtension(s)` | 未対応 | 0 | `Path.GetExtension(s)` → TODO: unsupported chained method call: .GetExtension(...) |
| Path.GetDirectoryName | `Path.GetDirectoryName(s)` | 変換する | 1 | `Path.GetDirectoryName(s)` → `_vb_path_dirname(s)` |
| Path.GetFullPath | `Path.GetFullPath(s)` | 変換する | 4 | `Path.GetFullPath(s)` → `_vb_full_path(s)` |
| Path.GetTempPath | `Path.GetTempPath()` | 未対応 | 0 | `Path.GetTempPath()` → TODO: unsupported chained member access: .GetTempPath |
| File.Exists | `File.Exists(s)` | 変換する | 8 | `File.Exists(s)` → `os.path.isfile(s or "")` |
| Directory.Exists | `Directory.Exists(s)` | 変換する | 15 | `Directory.Exists(s)` → `os.path.isdir(s)` |
| Directory.GetFiles | `Directory.GetFiles(s)` | 変換する | 36 | `Directory.GetFiles(s)` → `[os.path.join(s, _n) for _n in os.listdir(s) if os.path.isfile(os.path.join(s, _n))]`<br>`Directory.GetFiles(s, "*.xlsx")` → `[_p for _p in glob.glob(os.path.join(s, '*.xlsx')) if os.path.isfile(_p)]` |
| Directory.GetDirectories | `Directory.GetDirectories(s)` | 未対応 | 1 | `Directory.GetDirectories(s)` → TODO: unsupported chained method call: .GetDirectories(...) |
| File.ReadAllText | `File.ReadAllText(s)` | 未対応 | 0 | `File.ReadAllText(s)` → TODO: unsupported chained method call: .ReadAllText(...) |
| File.GetLastWriteTime | `File.GetLastWriteTime(s)` | 変換する | 0 | `File.GetLastWriteTime(s)` → `datetime.datetime.fromtimestamp(os.path.getmtime(s))` |
| New FileInfo(…).Length など | `New FileInfo(s).Length` | 未対応 | 16 | `New FileInfo(s).Length` → TODO: New FileInfo(...) is not a confirmed-safe exception constructor — refusing to guess the... |
| Environment.CurrentDirectory | `Environment.CurrentDirectory` | 変換する | 138 | `Environment.CurrentDirectory` → `os.getcwd()` |
| Environment.NewLine | `Environment.NewLine` | 変換する | 79 | `Environment.NewLine` → `os.linesep` |
| Environment.UserName・MachineName | `Environment.UserName` | 未対応 | 7 | `Environment.UserName` → TODO: unsupported static member: Environment.UserName<br>`Environment.MachineName` → TODO: unsupported static member: Environment.MachineName |
| Environment.GetFolderPath | `Environment.GetFolderPath(Environment.SpecialFolder.Desktop)` | 未対応 | 6 | `Environment.GetFolderPath(Environment.SpecialFolder.Desktop)` → TODO: unsupported static member: Environment.SpecialFolder.Desktop |
| Environment.GetEnvironmentVariable | `Environment.GetEnvironmentVariable("TEMP")` | 未対応 | 0 | `Environment.GetEnvironmentVariable("TEMP")` → TODO: unsupported chained method call: .GetEnvironmentVariable(...) |

### 13. 正規表現(System.Text.RegularExpressions)

| 項目 | 例 | 状態 | コーパス | 変換の結果・理由 |
|---|---|---|---:|---|
| Regex.IsMatch | `Regex.IsMatch(s, "^\d+$")` | 未対応 | 0 | `Regex.IsMatch(s, "^\d+$")` → TODO: unsupported chained method call: .IsMatch(...) |
| Regex.Match(…).Value | `Regex.Match(s, "\d+").Value` | 未対応 | 5 | `Regex.Match(s, "\d+").Value` → TODO: unsupported chained method call: .Match(...) |
| Regex.Matches | `Regex.Matches(s, "\d+")` | 未対応 | 0 | `Regex.Matches(s, "\d+")` → TODO: unsupported chained method call: .Matches(...) |
| Regex.Replace | `Regex.Replace(s, "\s+", " ")` | 変換する | 0 | `Regex.Replace(s, "\s+", " ")` → `re.sub('\\s+', ' ', s)` |
| Regex.Split | `Regex.Split(s, ",")` | 未対応 | 0 | `Regex.Split(s, ",")` → TODO: unsupported chained method call: .Split(...) |

### 14. 例外

| 項目 | 例 | 状態 | コーパス | 変換の結果・理由 |
|---|---|---|---:|---|
| .Message | `ex.Message` | 変換する | 431 | `ex.Message` → `str(ex)` |
| .Source | `ex.Source` | 変換しない | 170 | `ex.Source` → TODO: unsupported member access: .Source<br>例外を投げたアプリ・アセンブリの名前(.NET の文書)。Python の例外に相当する値が無い |
| ex.GetType.Name など | `ex.GetType.Name` | 一部 | 28 | `ex.GetType.Name` → `_vb_exception_type_name(ex)`<br>`ex.GetType().Name` → `_vb_exception_type_name(ex)`<br>`ex.GetType.FullName` → TODO: unsupported member access: .GetType<br>例外の変数の Name だけ。New ArgumentException などで作った例外と BusinessRuleException の時に名前を返し、Python の例外(活動・ヘルパーが投げたもの)は実行時に止める(知見358) |
| .InnerException | `ex.InnerException` | 変換しない | 0 | `ex.InnerException` → TODO: unsupported member access: .InnerException<br>内側の例外を渡すコンストラクタを変換しないので、生成コードの例外は内側の例外を持たない。活動の例外の内側は .NET の実装しだいで分からない(知見358) |
| .StackTrace | `ex.StackTrace` | 変換しない | 1 | `ex.StackTrace` → TODO: unsupported member access: .StackTrace<br>.NET の呼び出し履歴の文(at 名前空間.型.メソッド ...)で、Python の traceback と対応しない(知見358) |

### 15. JSON・その他の .NET

| 項目 | 例 | 状態 | コーパス | 変換の結果・理由 |
|---|---|---|---:|---|
| JObject の添字 jobj("k") | `jobj("k").ToString` | 未対応 | 15 | `jobj("k").ToString` → TODO: jobj(...).ToString() on a JObject/JArray indexer result has a statically-unknown runtim... |
| JsonConvert.SerializeObject | `JsonConvert.SerializeObject(obj)` | 未対応 | 0 | `JsonConvert.SerializeObject(obj)` → TODO: unsupported chained method call: .SerializeObject(...) |
| CultureInfo | `CultureInfo.InvariantCulture` | 未対応 | 3 | `CultureInfo.InvariantCulture` → TODO: unsupported member access: .InvariantCulture<br>`New CultureInfo("ja-JP")` → TODO: New CultureInfo(...) is not a confirmed-safe exception constructor — refusing to guess ... |
| Guid.NewGuid | `Guid.NewGuid.ToString` | 未対応 | 2 | `Guid.NewGuid.ToString` → TODO: unsupported static member: Guid.NewGuid |
| Char.IsDigit など | `Char.IsDigit(s.Chars(0))` | 変換する | 9 | `Char.IsDigit(s.Chars(0))` → `_net_char_is('IsDigit', _vb_str_chars(s, 0))`<br>`Char.IsUpper(c)` → `_net_char_is('IsUpper', c)`<br>`Char.IsWhiteSpace(c)` → `_net_char_is('IsWhiteSpace', c)`<br>IsUpper・IsLower・IsDigit・IsLetter・IsLetterOrDigit・IsNumber・IsPunctuation・IsWhiteSpace は Unicode の分類(実機 run 56、知見367)。IsControl・IsSymbol・IsSeparator・2 引数の形は TODO |
| Encoding.UTF8 など | `Encoding.UTF8.GetBytes(s)` | 未対応 | 0 | `Encoding.UTF8.GetBytes(s)` → TODO: unsupported chained member access: .UTF8 |
| Process.GetProcessesByName など | `Process.GetProcessesByName("excel")` | 未対応 | 0 | `Process.GetProcessesByName("excel")` → TODO: unsupported chained method call: .GetProcessesByName(...) |
| XML リテラル・軸のプロパティ | `` | 対象外 | 2 | UiPath の XAML の属性の中では使わない(式に < > をそのまま書けない) |
