"""tools/uipath_vb_coverage.py が試す項目。forms は代表の式(下の VARIABLES の変数を使う)、pattern はコーパスで数える
正規表現(大文字小文字を区別しない)。fixed: "out"(UiPath の式では書けない・式でない)、"refuse"(意味を確かめられないので
意図して変換しない)。"""
from __future__ import annotations

import re
from dataclasses import dataclass

# 試すときの変数と宣言型の種類
VARIABLES = {
    "s": "string", "s2": "string", "n": "int", "i": "int", "x": "double", "b": "bool", "obj": "object",
    "d": "datetime", "d2": "datetime", "ts": "timespan", "dt": "table", "dt2": "table", "row": "row",
    "dict": "dict", "lst": "list", "arr": "array", "ex": "exception", "jobj": "json",
}


@dataclass(frozen=True)
class Item:
    section: str
    name: str
    forms: tuple[str, ...]
    pattern: str = ""
    fixed: str | None = None
    note: str = ""


ITEMS: list[Item] = []


def add(section: str, name: str, *args: str, pattern: str = "", fixed: str | None = None, note: str = "",
        forms: tuple[str, ...] = ()) -> None:
    ITEMS.append(Item(section, name, tuple(args) + tuple(forms), pattern, fixed, note))


def method(section: str, name: str, *forms: str, note: str = "", fixed: str | None = None) -> None:
    """`.Name(` か `.Name` で数える。"""
    members = [m.group(1) for part in name.split("・") if (m := re.match(r"\.?(\w+)", part.split(" ")[0]))]
    add(section, name, *forms, pattern=rf"\.({'|'.join(members)})\b", note=note, fixed=fixed)


def func(section: str, name: str, *forms: str, note: str = "", fixed: str | None = None) -> None:
    """`Name(` で数える(前が `.` でない)。"""
    names = [re.escape(m.group(0)) for part in name.split("・") if (m := re.match(r"[\w.]+", part))]
    add(section, name, *forms, pattern=rf"(?<![.\w])({'|'.join(names)})\s*\(", note=note, fixed=fixed)


# ---- 1. リテラル ----
S = "1. リテラル"
add(S, "文字列", '"abc"', pattern=r'"')
add(S, '文字列の "" ', '"a""b"', pattern=r'""[^"]')
add(S, "Char の \"x\"c", '"a"c', pattern=r'"[^"]"c\b')
add(S, "整数", "123", pattern=r"(?<![\w.])\d+(?![\w.])")
add(S, "小数・指数", "1.5", "1E3", pattern=r"\d\.\d|\dE[+-]?\d")
add(S, "型文字の付いた数値(L・S・I・R・UI など)", "10L", "5UI", "3R", pattern=r"\b\d+(\.\d+)?([eE][+-]?\d+)?(L|S|I|R|UI|US)\b")
add(S, "型文字 D・F・UL(Decimal・Single・ULong)の数値", "1.5D", "2.5F", "-1UL", pattern=r"\b\d+(\.\d+)?([eE][+-]?\d+)?(D\b|F\b|UL\b|@|!)", fixed="refuse",
    note="生成コードは Decimal・Single を float で持つので、Decimal の桁(1.50D は \"1.50\")や Single の丸めを再現できない。ULong は単項マイナスで Decimal になる(知見366)。記号の型文字(% & @ ! #)は解析しない")
add(S, "16 進・8 進・2 進(&H・&O・&B)", "&HFF", "&O17", pattern=r"&[HOB][0-9A-F]")
add(S, "日付のリテラル #…#", "#2026-01-05#", pattern=r"#\d")
add(S, "True・False", "True", "False", pattern=r"\b(True|False)\b")
add(S, "Nothing", "Nothing", pattern=r"\bNothing\b")
add(S, "配列リテラル {a, b}", '{"a", "b"}', pattern=r"^\{|[(,]\s*\{")
add(S, "New T() {…}", 'New String() {"a", "b"}', pattern=r"New \w+\(\)\s*\{")
add(S, "文字列補間 $\"…{x}…\"", '$"n={n}"', '$"d={d:yyyy}"', pattern=r'\$"')

# ---- 2. 演算子 ----
S = "2. 演算子"
add(S, "+(数値の加算・文字列の連結)", "n + 1", 's + "a"', pattern=r"\+")
add(S, "& (連結)", 's & n', pattern=r"&(?![HOB][0-9A-F])")
add(S, "- * /", "n - 1", "x * 2", "x / 3", pattern=r"[*/]|\s-\s")
add(S, "\\ (整数除算)", "n \\ 2", pattern=r"\\")
add(S, "Mod", "n Mod 2", pattern=r"\bMod\b")
add(S, "^ (累乗)", "x ^ 2", pattern=r"\^")
add(S, "単項 - +", "-n", pattern=r"[(=,]\s*-\w")
add(S, "比較 = <> < > <= >=", "n = 1", "s <> \"a\"", "n < 2", "n >= 2", pattern=r"[<>=]")
add(S, "Is・IsNot", "obj Is Nothing", "obj IsNot Nothing", pattern=r"\bIs(Not)?\b")
add(S, "Like", 's Like "a*"', pattern=r"\bLike\b")
add(S, "TypeOf … Is", "TypeOf obj Is String", pattern=r"\bTypeOf\b")
add(S, "Not", "Not b", pattern=r"\bNot\b")
add(S, "And・Or・Xor", "b And True", "b Or False", "b Xor True", pattern=r"\b(And|Or|Xor)\b")
add(S, "AndAlso・OrElse", "b AndAlso n > 0", "b OrElse n > 0", pattern=r"\b(AndAlso|OrElse)\b")
add(S, "<< >> (シフト)", "n << 1", pattern=r"<<|>>")
add(S, "If(条件, a, b)", 'If(b, "y", "n")', pattern=r"(?<![.\w])If\s*\(")
add(S, "If(a, b)(Nothing なら b)", 'If(s, "default")', pattern=r"(?<![.\w])If\s*\([^,()]+,[^,()]+\)")
add(S, "?. (null 条件)", "s?.Length", pattern=r"\?\.")
add(S, "?() (null 条件の添字)", "arr?(0)", pattern=r"\?\(")
add(S, "TypeOf … IsNot", "TypeOf obj IsNot String", pattern=r"\bTypeOf\b.*\bIsNot\b")
add(S, "タプル (a, b)", '(1, "a")', pattern="")
add(S, "AddressOf・Await", "", pattern=r"\b(AddressOf|Await)\b", fixed="out", note="式ツリーにできない(CoreWF は式を Expression(Of Func) にする)")
add(S, "! (辞書の既定のプロパティ)", "dict!key", pattern=r"\w!\w")

# ---- 3. 型の変換 ----
S = "3. 型の変換"
for name, form in [("CStr", "CStr(n)"), ("CInt", 'CInt("5")'), ("CDbl", 'CDbl("1.5")'), ("CBool", 'CBool("True")'),
                   ("CLng", "CLng(x)"), ("CDec", "CDec(x)"), ("CDate", 'CDate("2026/01/05")'), ("CSng", "CSng(x)"),
                   ("CShort", "CShort(n)"), ("CByte", "CByte(n)"), ("CChar", 'CChar("a")'), ("CObj", "CObj(n)"),
                   ("CUInt", "CUInt(n)"), ("CULng", "CULng(n)"), ("CUShort", "CUShort(n)"), ("CSByte", "CSByte(n)"),
                   ("CType", "CType(obj, String)"), ("DirectCast", "DirectCast(obj, String)"),
                   ("TryCast", "TryCast(obj, String)")]:
    func(S, name, form)
func(S, "GetType", "GetType(String)", fixed="refuse",
     note="コーパスの 25 件のほとんどは REFramework の `in_TransactionItem.GetType Is GetType(QueueItem)`。"
          "生成コードには Orchestrator のキュー(QueueItem)を表すものが無く(Get Transaction Item を変換しない)、"
          ".NET の型を Python の型に対応させる表も無いので変換しない(知見365)")
func(S, "NameOf", "NameOf(s)")

# ---- 4. オブジェクトの生成 ----
S = "4. New(オブジェクトの生成)"
add(S, "New Exception(…)", 'New Exception("x")', pattern=r"New (System\.)?Exception\b")
add(S, "New BusinessRuleException(…)", 'New BusinessRuleException("x")', pattern=r"New (UiPath\.Core\.Activities\.)?BusinessRuleException")
add(S, "New ApplicationException・ArgumentException など", 'New ArgumentException("x")', 'New SystemException("x")',
    'New WebException("x")', pattern=r"New (System\.)?(?!Exception\b|BusinessRuleException\b)\w*Exception\b",
    note="メッセージ 1 つの ApplicationException・SystemException・ArgumentException だけ(知見358)。コーパスでほかは"
         " ExcelException・WebException の数件")
add(S, "New List(Of T)", "New List(Of String)", pattern=r"New (System\.Collections\.Generic\.)?List\(Of")
add(S, "New Dictionary(Of K, V)", "New Dictionary(Of String, Object)", pattern=r"New (System\.Collections\.Generic\.)?Dictionary\(Of")
add(S, "New DataTable", "New DataTable", pattern=r"New (System\.Data\.)?DataTable", fixed="refuse",
    note="生成コードの DataTable は辞書行のリストで、空のリストは列を持てない(後の AddDataColumn・AddDataRow の"
         "意味が変わる)。Extract Structured Data の出力先の既定値だけ [] にする(知見357)")
add(S, "New DateTime(…)", "New DateTime(2026, 1, 5)", pattern=r"New (System\.)?DateTime\(")
add(S, "New TimeSpan(…)", "New TimeSpan(0, 0, 5)", pattern=r"New (System\.)?TimeSpan\(")
add(S, "New String(c, n)", 'New String("-"c, 3)', pattern=r"New String\(")
add(S, "New Random", "New Random().Next(1, 10)", pattern=r"New Random")
add(S, "コレクション初期化子 From {…}", 'New List(Of String) From {"a"}', pattern=r"\bFrom\s*\{",
    note="知見371: List・Dictionary だけ。項目が要素の型のまま入ると字面で分かるもの(Object、String のリテラル・変数、"
         "Boolean・整数のリテラル)と、重ならないリテラルのキーだけ")
add(S, "オブジェクト初期化子 With {…}・匿名型", "New With {.A = 1}", pattern=r"\bWith\s*\{")
add(S, "New SecureString・NetworkCredential", 'New System.Net.NetworkCredential("", s).Password', pattern=r"New (System\.Net\.)?NetworkCredential")

# ---- 5. ラムダ・LINQ ----
S = "5. ラムダ・LINQ"
add(S, "Function(x) 式(Select の引数)", 'arr.Select(Function(a) a.Trim).ToList', pattern=r"\bFunction\s*\(")
add(S, "Sub(x) ラムダ・複数行のラムダ", "", pattern=r"\bSub\s*\(", fixed="out",
    note="式の中の Sub ラムダは値を返さず、UiPath の式では使い道がない(Invoke Code で書く)")
add(S, "クエリ式 From … In … Where … Select", "From a In arr Where a <> \"\" Select a", pattern=r"\bFrom\s+\w+\s+In\b")
method(S, ".AsEnumerable", "dt.AsEnumerable().Select(Function(r) r(\"a\").ToString).ToList")
add(S, ".Select(LINQ)", pattern=r"\.Select\s*\(\s*Function", forms=('arr.Select(Function(a) a.Trim).ToArray', 'arr.Select(Function(a) a.Trim)',
       ), note="ToList・ToArray・String.Join で使うときだけ(遅延のまま使う形は TODO)")
method(S, ".Where", 'arr.Where(Function(a) a <> "").ToList', 'arr.Where(Function(a) a <> "")',
       note="ToList・ToArray・String.Join・First・Any・Count などで使い切るときだけ(遅延のまま使う形は TODO、知見359)")
method(S, ".Distinct", "arr.Distinct().ToList")
method(S, ".ToList・.ToArray", "lst.ToList", "arr.ToArray")
method(S, ".First・.Last", 'arr.First', 's.Split(","c).Last', 'arr.First(Function(a) a = "x")',
       'arr.Last(Function(a) a = "x")', 'arr.Select(Function(a) a.Trim).First',
       note="Last(条件) は .NET の版で後ろから調べ、Select・Distinct の後は先に全部を評価するので TODO(知見359)")
method(S, ".FirstOrDefault", "arr.FirstOrDefault")
method(S, ".Any", "arr.Any", 'arr.Any(Function(a) a = "x")', 'row.ItemArray.Any(Function(a) a Is Nothing)',
       note="配列・List・AsEnumerable の行が元のときだけ(ItemArray は未対応、知見359)")
method(S, ".All", 'arr.All(Function(a) a <> "")')
add(S, ".Count(条件)", 'arr.Count(Function(a) a = "x")', pattern=r"\.Count\s*\(\s*Function")
method(S, ".Sum・.Max・.Min・.Average", 'dt.AsEnumerable().Sum(Function(r) CDbl(r("a")))', "lst.Max")
method(S, ".OrderBy・.OrderByDescending", "arr.OrderBy(Function(a) a).ToList", fixed="refuse",
       note="文字列の既定の比較(Comparer(Of String).Default)はカルチャの規則で、Python の文字コード順と違う(知見359)")
method(S, ".GroupBy", 'dt.AsEnumerable().GroupBy(Function(r) r("a").ToString).ToList')
method(S, ".Skip・.Take", "arr.Skip(1).ToList", "arr.Take(2).ToList")
method(S, ".Concat・.Union・.Except・.Intersect", "arr.Concat(arr).ToList")
method(S, ".Contains(配列・List)", 'arr.Contains("a")', 'lst.Contains("a")')
method(S, ".Cast(Of T)・.OfType(Of T)", "arr.Cast(Of String).ToList")
method(S, ".Aggregate", 'arr.Aggregate(Function(a, c) a & c)')
method(S, ".Reverse", "arr.Reverse.ToList")
func(S, "Enumerable.Range", "Enumerable.Range(1, 3).ToList")

# ---- 6. Microsoft.VisualBasic の関数 ----
S = "6. Microsoft.VisualBasic の関数"
for name, form in [("Len", "Len(s)"), ("Left", "Left(s, 2)"), ("Right", "Right(s, 2)"), ("Mid", "Mid(s, 2, 3)"),
                   ("InStr", 'InStr(s, "a")'), ("InStrRev", 'InStrRev(s, "a")'), ("Replace", 'Replace(s, "a", "b")'),
                   ("Split", 'Split(s, ",")'), ("Join", 'Join(arr, ",")'), ("Trim", "Trim(s)"), ("LTrim", "LTrim(s)"),
                   ("RTrim", "RTrim(s)"), ("UCase", "UCase(s)"), ("LCase", "LCase(s)"), ("StrComp", 'StrComp(s, "a")'),
                   ("StrReverse", "StrReverse(s)"), ("Space", "Space(3)"), ("Format", 'Format(x, "0.00")'),
                   ("FormatNumber", "FormatNumber(x, 2)"), ("FormatDateTime", "FormatDateTime(d)"),
                   ("Asc", 'Asc("a")'), ("AscW", 'AscW("a")'), ("Chr", "Chr(65)"), ("ChrW", "ChrW(65)"),
                   ("Val", 'Val("12a")'), ("Str", "Str(n)"), ("Hex", "Hex(n)"), ("Fix", "Fix(x)"), ("Int", "Int(x)"),
                   ("IsNumeric", "IsNumeric(s)"), ("IsDate", "IsDate(s)"), ("IsNothing", "IsNothing(obj)"),
                   ("IsDBNull", 'IsDBNull(row("a"))'), ("IsArray", "IsArray(obj)"), ("TypeName", "TypeName(obj)"),
                   ("UBound", "UBound(arr)"), ("LBound", "LBound(arr)"), ("IIf", 'IIf(b, "y", "n")'),
                   ("Choose", 'Choose(n, "a", "b")'), ("Environ", 'Environ("TEMP")'),
                   ("DateAdd", "DateAdd(DateInterval.Day, 1, d)"), ("DateDiff", "DateDiff(DateInterval.Day, d, d2)"),
                   ("DatePart", "DatePart(DateInterval.Month, d)"), ("DateSerial", "DateSerial(2026, 1, 5)"),
                   ("DateValue", 'DateValue("2026/01/05")'), ("Year・Month・Day", "Year(d)"),
                   ("Hour・Minute・Second", "Hour(d)"), ("Weekday", "Weekday(d)"), ("WeekdayName", "WeekdayName(1)"),
                   ("MonthName", "MonthName(1)")]:
    func(S, name, form) if "・" not in name else add(S, name, form, pattern=r"(?<![.\w])(Year|Month|Day|Hour|Minute|Second)\s*\(")
for name, form in [("TimeSerial", "TimeSerial(1, 2, 3)"), ("TimeValue", 'TimeValue("10:00")'), ("StrConv", "StrConv(s, VbStrConv.Wide)"),
                   ("StrDup", 'StrDup(3, "a")'), ("Filter", 'Filter(arr, "a")'), ("GetChar", "GetChar(s, 1)"),
                   ("Oct", "Oct(n)"), ("FormatCurrency", "FormatCurrency(x)"), ("FormatPercent", "FormatPercent(x)"),
                   ("Switch", 'Switch(b, "a", True, "b")'), ("VarType", "VarType(obj)")]:
    func(S, name, form)
add(S, "DateString・TimeString・TimeOfDay", "TimeOfDay", pattern=r"(?<![.\w])(DateString|TimeString|TimeOfDay)\b")
for name in ("MsgBox", "InputBox", "Shell", "CreateObject", "CallByName", "AppActivate", "Beep"):
    func(S, name, fixed="out", note="画面・外部への副作用のある関数。式の値として使う前提の変換表の対象外(活動で書く)")
add(S, "Now・Today", "Now", "Today", pattern=r"(?<![.\w])(Now|Today)\b(?!\s*\()")
add(S, "Timer", "Timer", pattern=r"(?<![.\w])Timer\b")
add(S, "vbCrLf・vbLf・vbCr・vbTab・vbNewLine", "vbCrLf", "vbNewLine", pattern=r"\bvb(CrLf|Lf|Cr|Tab|NewLine)\b")
add(S, "vbNullString・vbBack など", "vbNullString", pattern=r"\bvb(NullString|Back|NullChar|FormFeed|VerticalTab)\b")
add(S, "ControlChars.CrLf など", "ControlChars.CrLf", pattern=r"ControlChars\.")

# ---- 7. String ----
S = "7. String"
method(S, ".ToString", "n.ToString", "obj.ToString()")
method(S, ".ToUpper・.ToLower", "s.ToUpper", "s.ToLower()")
method(S, ".Trim", "s.Trim", "s.Trim()")
method(S, ".TrimStart・.TrimEnd", 's.TrimEnd("/"c)', "s.TrimStart")
method(S, ".Substring", "s.Substring(1)", "s.Substring(1, 2)",
       note="範囲の外は ArgumentOutOfRangeException。BMP の外の文字を含む文字列は実行時に止める(知見359)")
method(S, ".Contains(文字列)", 's.Contains("a")')
method(S, ".StartsWith・.EndsWith", 's.StartsWith("a")', 's.EndsWith("a")', note="カルチャの規則の比較。ja-JP の全角と半角・無視される文字・結合文字などで文字コードの比較と違うので、探す文字列が ASCII で、違いの出ない文字だけの文字列のときに変換し、ほかは実行時に止める(知見361)")
method(S, ".IndexOf・.LastIndexOf", 's.IndexOf("a")', 's.LastIndexOf("a")', note="カルチャの規則の比較。ja-JP の全角と半角・無視される文字・結合文字などで文字コードの比較と違うので、探す文字列が ASCII で、違いの出ない文字だけの文字列のときに変換し、ほかは実行時に止める(知見361)")
method(S, ".IndexOfAny", 's.IndexOfAny({"a"c, "b"c})')
method(S, ".Replace", 's.Replace("a", "b")')
method(S, ".Split", 's.Split(","c)', 's.Split({vbCrLf}, StringSplitOptions.RemoveEmptyEntries)', 's.Split(",")',
       's.Split(","c)(0)', note="1 引数の文字列(\",\")は先頭の 1 文字になるので確かめていない")
method(S, ".PadLeft・.PadRight", 's.PadLeft(5, "0"c)', "s.PadRight(5)")
method(S, ".Insert・.Remove", 's.Insert(1, "a")', "s.Remove(1)", "s.Remove(1, 2)",
       note="範囲の外は ArgumentOutOfRangeException。Remove(Length) は .NET の版で違うので実行時に止める(知見359)")
method(S, ".Length", "s.Length")
method(S, ".Chars・s(i)", "s.Chars(0)", "s(0)",
       note="s.Chars(i) は変換する(実機 run 56)。s(i) は String とだけ宣言された変数・引数なら変換する(知見369)。この表の例はスコープが無いので TODO")
method(S, ".Equals", 's.Equals("a")')
method(S, ".CompareTo", 's.CompareTo("a")')
method(S, ".ToCharArray", "s.ToCharArray")
method(S, ".Normalize", "s.Normalize")
func(S, "String.IsNullOrEmpty", "String.IsNullOrEmpty(s)")
func(S, "String.IsNullOrWhiteSpace", "String.IsNullOrWhiteSpace(s)")
func(S, "String.Join", 'String.Join(",", arr)', 'String.Join(",", lst)')
func(S, "String.Format", 'String.Format("{0}-{1}", s, n)', 'String.Format("{0:yyyy/MM/dd}", d)',
     'String.Format("{0:N0}", n)', note="数値の書式({0:N0}・{0:D3})は実行時に止める")
func(S, "String.Concat", 'String.Concat(s, "a")')
func(S, "String.Compare・String.Equals", 'String.Compare(s, "a", True)')
add(S, "String.Empty", "String.Empty", pattern=r"String\.Empty")

# ---- 8. 数値・Math・Convert ----
S = "8. 数値・Math・Convert"
func(S, "Integer.Parse・Int32.Parse", "Integer.Parse(s)", "Int32.Parse(s)")
func(S, "Double.Parse・Decimal.Parse", "Double.Parse(s)")
func(S, "Integer.TryParse など", "Integer.TryParse(s, n)")
add(S, "数値の ToString(書式)", 'n.ToString("D3")', 'x.ToString("N2")', 'n.ToString("000")', 'x.ToString("N")',
    'x.ToString("0.00")', pattern=r"ToString\(\"[NDFCP0#]",
    note="D(整数)・0 だけの書式(整数)・桁を書いた N0〜N2(整数・Double)だけ(実機 run 54、知見364)。桁の無い N は ja-JP が"
         " 3 桁で Invariant が 2 桁、0 の書式の Double・Decimal の N は 0 から遠い方へ丸めるので変換しない")
func(S, "Math.Round", "Math.Round(x)", "Math.Round(x, 2)")
func(S, "Math.Floor・Math.Ceiling", "Math.Floor(x)", "Math.Ceiling(x)")
func(S, "Math.Abs・Math.Max・Math.Min", "Math.Abs(x)", "Math.Max(n, i)")
func(S, "Math.Pow・Math.Sqrt", "Math.Pow(x, 2)")
func(S, "Convert.ToInt32", "Convert.ToInt32(s)")
func(S, "Convert.ToDouble・ToDecimal", "Convert.ToDouble(s)", "Convert.ToDecimal(s)",
     note="ToDouble は数値・Boolean・Nothing と、ASCII の数字・桁区切り・指数の文字列だけ(実機 run 55、知見365)。"
          "ToDecimal は生成コードが Decimal を float で持つので変換しない")
func(S, "Convert.ToString", "Convert.ToString(n)")
func(S, "Convert.ToBoolean", "Convert.ToBoolean(s)")
func(S, "Convert.ToDateTime", "Convert.ToDateTime(s)")
add(S, "Integer.MaxValue など", "Integer.MaxValue", pattern=r"\.(MaxValue|MinValue)\b")

# ---- 9. DateTime・TimeSpan ----
S = "9. DateTime・TimeSpan"
add(S, "DateTime.Now・DateTime.Today", "DateTime.Now", "DateTime.Today", pattern=r"DateTime\.(Now|Today)\b")
add(S, "DateTime.UtcNow", "DateTime.UtcNow", pattern=r"\.UtcNow\b")
add(S, ".ToString(日付の書式)", pattern=r'\.ToString\(\s*"[^"]*[yMdHhmst]', forms=('d.ToString("yyyy/MM/dd")', 'Now.ToString("yyyyMMdd_HHmmss")', 'd.ToString("MMM")',
       ), note="名前の月・曜日(MMM・ddd)とタイムゾーンはカルチャで変わるので変換しない")
method(S, ".AddDays", "d.AddDays(-1)", "Today.AddDays(1)", note="整数の日数だけ(端数は実行時に止める)")
method(S, ".AddMonths・.AddYears", "d.AddMonths(1)", "d.AddYears(1)")
method(S, ".AddHours・.AddMinutes・.AddSeconds", "d.AddHours(1)", "d.AddSeconds(1)")
method(S, ".Year・.Month・.Day・.Hour・.Minute・.Second・.Millisecond・.DayOfYear", "d.Year", "d.Month", "Now.Hour",
       "d.DayOfYear")
method(S, ".DayOfWeek", "d.DayOfWeek")
method(S, ".Date", "d.Date")
func(S, "DateTime.Parse", "DateTime.Parse(s)")
func(S, "DateTime.ParseExact", 'DateTime.ParseExact(s, "yyyy/MM/dd", CultureInfo.InvariantCulture)',
     'DateTime.ParseExact(s, "yyyy/MM/dd HH:mm", CultureInfo.InvariantCulture)',
     note="書式は yyyy・MM・dd と区切り / - . だけ(実機 run 47)")
func(S, "DateTime.TryParse・TryParseExact", "DateTime.TryParse(s, d)")
func(S, "DateTime.DaysInMonth", "DateTime.DaysInMonth(2026, 2)")
method(S, ".Subtract・日付の差 d - d2", "d.Subtract(d2)", "d - d2")
method(S, ".ToShortDateString など", "d.ToShortDateString")
add(S, "TimeSpan.FromSeconds など", "TimeSpan.FromSeconds(5)", "TimeSpan.FromMinutes(1)", pattern=r"TimeSpan\.From",
    note="Integer・Double の値だけ。1 マイクロ秒より細かい値は実行時に止める(実機 run 55、知見365)。"
         "Delay の Duration が式のときは活動の側で TODO のまま")
method(S, ".TotalSeconds など", "ts.TotalSeconds", "ts.TotalMinutes")
method(S, ".Seconds・.Minutes など(TimeSpan の部分)", "ts.Seconds")

# ---- 10. DataTable・DataRow ----
S = "10. DataTable・DataRow"
add(S, "dt.Rows.Count", "dt.Rows.Count", pattern=r"\.Rows\.Count")
add(S, "dt.Columns.Count", "dt.Columns.Count", pattern=r"\.Columns\.Count",
    note="Extract Structured Data の出力だけ(ほかは列の表し方が確かめられない)")
add(S, "dt.Rows(i)(\"列\")", 'dt.Rows(0)("a")', 'dt.Rows(i)("a").ToString', pattern=r"\.Rows\(\w+\)\(")
add(S, "dt.Rows(i).Item(\"列\")", 'dt.Rows(0).Item("a")', pattern=r"\.Rows\(\w+\)\.Item\(")
add(S, "row(\"列\")・row.Item(\"列\")", 'row("a")', 'row.Item("a")', pattern=r"\b\w*row\w*\(\"", note="ForEachRow の項目など、DataRow と分かる変数。辞書行の列名・リスト行の番号だけ読む(知見357)")
add(S, "row(0)(列の番号)", "row(0)", pattern=r"\b\w*row\w*\(\d+\)")
method(S, ".Field(Of T)", 'row.Field(Of String)("a")')
method(S, ".ItemArray", "row.ItemArray")
add(S, ".Select(フィルターの式)", 'dt.Select("a = \'x\'")', pattern=r'\.Select\s*\(\s*"', fixed="refuse", note="DataTable の式の比較規則(大文字小文字・かな・幅)を確かめていない(知見357)")
method(S, ".CopyToDataTable", 'dt.AsEnumerable().Where(Function(r) r("a").ToString = "x").CopyToDataTable')
method(S, ".Copy・.Clone", "dt.Copy", "dt.Clone")
method(S, ".DefaultView.ToTable", "dt.DefaultView.ToTable(True)")
method(S, ".Columns(i).ColumnName", "dt.Columns(0).ColumnName")
method(S, ".NewRow", "dt.NewRow")
add(S, "DBNull.Value", "DBNull.Value", pattern=r"DBNull\.Value")

# ---- 11. Dictionary・List・配列 ----
S = "11. Dictionary・List・配列"
add(S, "dict(\"キー\")・lst(i)・arr(i)", 'dict("k")', "lst(0)", "arr(0)", pattern=r"(?i)\bconfig\(",
    note="コーパスの数は Config(\"…\") だけ(ほかの変数は型が分からない)")
method(S, ".ContainsKey", 'dict.ContainsKey("k")')
method(S, ".Keys・.Values", "dict.Keys", "dict.Values")
method(S, ".Count", "dict.Count", "lst.Count")
method(S, ".TryGetValue", 'dict.TryGetValue("k", obj)')
method(S, ".Length(配列)", "arr.Length")
func(S, "Array.IndexOf", 'Array.IndexOf(arr, "a")')
add(S, ".IndexOf(List)", 'lst.IndexOf("a")',
       note="以前は文字列の .find に変換していた(知見356 で TODO に)")

# ---- 12. パス・ファイル・環境 ----
S = "12. パス・ファイル・環境"
func(S, "Path.Combine", 'Path.Combine(s, "a.txt")')
func(S, "Path.GetFileName", "Path.GetFileName(s)")
func(S, "Path.GetFileNameWithoutExtension", "Path.GetFileNameWithoutExtension(s)")
func(S, "Path.GetExtension", "Path.GetExtension(s)")
func(S, "Path.GetDirectoryName", "Path.GetDirectoryName(s)")
func(S, "Path.GetFullPath", "Path.GetFullPath(s)")
func(S, "Path.GetTempPath", "Path.GetTempPath()")
func(S, "File.Exists", "File.Exists(s)")
func(S, "Directory.Exists", "Directory.Exists(s)")
func(S, "Directory.GetFiles", "Directory.GetFiles(s)", 'Directory.GetFiles(s, "*.xlsx")')
func(S, "Directory.GetDirectories", "Directory.GetDirectories(s)")
func(S, "File.ReadAllText", "File.ReadAllText(s)")
func(S, "File.GetLastWriteTime", "File.GetLastWriteTime(s)")
add(S, "New FileInfo(…).Length など", "New FileInfo(s).Length", pattern=r"New (System\.IO\.)?FileInfo")
add(S, "Environment.CurrentDirectory", "Environment.CurrentDirectory", pattern=r"Environment\.CurrentDirectory")
add(S, "Environment.NewLine", "Environment.NewLine", pattern=r"Environment\.NewLine")
add(S, "Environment.UserName・MachineName", "Environment.UserName", "Environment.MachineName",
    pattern=r"Environment\.(UserName|MachineName)")
func(S, "Environment.GetFolderPath", "Environment.GetFolderPath(Environment.SpecialFolder.Desktop)")
func(S, "Environment.GetEnvironmentVariable", 'Environment.GetEnvironmentVariable("TEMP")')

# ---- 13. 正規表現 ----
S = "13. 正規表現(System.Text.RegularExpressions)"
func(S, "Regex.IsMatch", 'Regex.IsMatch(s, "^\\d+$")')
func(S, "Regex.Match(…).Value", 'Regex.Match(s, "\\d+").Value')
func(S, "Regex.Matches", 'Regex.Matches(s, "\\d+")')
func(S, "Regex.Replace", 'Regex.Replace(s, "\\s+", " ")')
func(S, "Regex.Split", 'Regex.Split(s, ",")')

# ---- 14. 例外 ----
S = "14. 例外"
method(S, ".Message", "ex.Message")
method(S, ".Source", "ex.Source", fixed="refuse",
       note="例外を投げたアプリ・アセンブリの名前(.NET の文書)。Python の例外に相当する値が無い")
add(S, "ex.GetType.Name など", "ex.GetType.Name", "ex.GetType().Name", "ex.GetType.FullName", pattern=r"\.GetType\b",
    note="例外の変数の Name だけ。New ArgumentException などで作った例外と BusinessRuleException の時に名前を返し、"
         "Python の例外(活動・ヘルパーが投げたもの)は実行時に止める(知見358)")
method(S, ".InnerException", "ex.InnerException", fixed="refuse",
       note="内側の例外を渡すコンストラクタを変換しないので、生成コードの例外は内側の例外を持たない。"
            "活動の例外の内側は .NET の実装しだいで分からない(知見358)")
method(S, ".StackTrace", "ex.StackTrace", fixed="refuse",
       note=".NET の呼び出し履歴の文(at 名前空間.型.メソッド ...)で、Python の traceback と対応しない(知見358)")

# ---- 15. JSON・その他の .NET ----
S = "15. JSON・その他の .NET"
add(S, "JObject の添字 jobj(\"k\")", 'jobj("k").ToString', pattern=r"JObject|JToken")
func(S, "JsonConvert.SerializeObject", "JsonConvert.SerializeObject(obj)")
add(S, "CultureInfo", "CultureInfo.InvariantCulture", 'New CultureInfo("ja-JP")', pattern=r"CultureInfo")
add(S, "Guid.NewGuid", "Guid.NewGuid.ToString", pattern=r"Guid\.NewGuid")
add(S, "Char.IsDigit など", "Char.IsDigit(s.Chars(0))", "Char.IsUpper(c)", "Char.IsWhiteSpace(c)", pattern=r"Char\.Is",
    note="IsUpper・IsLower・IsDigit・IsLetter・IsLetterOrDigit・IsNumber・IsPunctuation・IsWhiteSpace は Unicode の分類(実機 run 56、"
         "知見367)。IsControl・IsSymbol・IsSeparator・2 引数の形は TODO")
add(S, "Encoding.UTF8 など", "Encoding.UTF8.GetBytes(s)", pattern=r"Encoding\.")
add(S, "Process.GetProcessesByName など", 'Process.GetProcessesByName("excel")', pattern=r"Process\.Get")
add(S, "XML リテラル・軸のプロパティ", "", pattern=r"<\w+>.*</\w+>", fixed="out",
    note="UiPath の XAML の属性の中では使わない(式に < > をそのまま書けない)")
