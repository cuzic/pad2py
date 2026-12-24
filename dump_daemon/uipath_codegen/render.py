"""`uipath_dsl.types.Expr`(`VbExpr`/`Literal`/`None`)をPython式のソース文字列へ
変換する。`pad_codegen.render`と同じ関心事の切り出し(値・条件式の文字列化、
副作用無し)。

**失敗モードの方針**(`pad_codegen`の`SetVariableRecord`/`IfActionRecord`
処理と同じ): この関数は「安全に変換できない」と判断した入力に対して
`NotImplementedError`を送出する。呼び出し側(`uipath_codegen/__init__.py`)が
これをどう扱うか(代入先なら`# TODO`+プレースホルダへ倒す、条件式なら
でっち上げた真偽値で制御フローを誤らせるよりコード生成全体を失敗させる)を
文脈ごとに決める。
"""
from __future__ import annotations

import ast
import builtins
import contextlib
import dataclasses
import keyword
import re
from contextvars import ContextVar
from dataclasses import dataclass, field

from dump_daemon.uipath_expr import (
    ArrayLiteral,
    BinOp,
    BoolLiteral,
    ChainedAccess,
    ExprNode,
    FuncCall,
    Ident,
    InterpolatedString,
    Invoke,
    Lambda,
    NewObject,
    NothingLiteral,
    NumberLiteral,
    Paren,
    StringLiteral,
    UnaryOp,
    parse_vb_expr,
)

from ..uipath_dsl.types import Expr, Literal, VbExpr

# 知見130: VB.NETの識別子は大文字小文字を区別しないが、`render_expr`/
# `_render_node`は式単体を文脈無しに文字列化する純粋関数のため、同じ変数が
# 異なる大文字小文字表記で参照されると2つの別々のPython変数になってしまう
# (構文的には正しいが意味的に誤ったコードを静かに生成する、最も重大な
# 種類のバグ)。この問題を解消するため、`ScopeInfo`(ワークフロー単位で
# 一度だけ構築する、宣言済み識別子の正規化情報)を`contextvars.ContextVar`
# 経由でアンビエントに渡す——`render_expr`/`_render_node`の既存の呼び出し
# 規約(引数は式のみ、スコープ情報を渡す仕組みが無い)を変えずに済む設計。
# `uipath_codegen/__init__.py`の`generate_python()`が`use_scope()`で
# 1回のコード生成呼び出しの間だけ有効化する(`contextvars`はネスト・再入
# 可能なため`generate_project_python()`が複数ファイルへ順に呼んでも
# 安全)。スコープ情報が無い(`None`)場合は常に無変換——既存の挙動を一切
# 変えない安全なデフォルト。
@dataclass(frozen=True)
class ScopeInfo:
    """`_build_scope_info()`(`uipath_codegen/__init__.py`)が1ワークフロー
    につき1回構築する。`canonical_names`は小文字キー→実際に宣言された
    (最初に見つかった)表記への対応表——`Ident`レンダリング時にこの表記へ
    正規化する。`data_row_vars`/`data_table_columns`はまだ生成に使われて
    いない(今後の`row(...)`添字解消・DataTableスキーマ解決向けに用意した
    フィールドで、知見126・117の設計課題に対応する将来の拡張用)。
    `has_log_fields`(知見240)はこのワークフロー自身の木に`AddLogFields`/
    `RemoveLogFields`が1つ以上あるかどうかの単純なフラグ——`True`の時だけ
    `_generate_log_message_body`が関数ローカル`_log_fields`辞書参照コード
    を追加する(既存の大多数のワークフローの`LogMessage`出力を一切変えない
    ための後方互換ガード)。`data_table_columns`と同じ「ファイル単位でしか
    解析しない」既知の限界を持つ——呼び出し元ワークフローの`AddLogFields`
    は呼び出し先ファイルの`has_log_fields`には伝播しない。
    `json_object_vars`(知見241、知見245で`JArray`/`ForEach njl:JToken`
    反復変数にも拡張)は`DeserializeJson.JsonObject`・
    `DeserializeJsonArray.JsonArray`・その`njl:JToken`反復変数で宣言
    された変数名の集合——`data_row_vars`と全く同じ理由(VB.NETの
    `識別子(引数)`添字構文が`DataRow`の列アクセスと`JObject`/`JArray`
    の添字アクセスで構文上区別不能、知見126・203)で、`FuncCall`
    レンダリング時にこの集合に名前があれば`base[key]`形の添字アクセス
    として解釈する。`JObject`(dict)・`JArray`(list)いずれもPython側は
    `json.loads()`の戻り値という素の表現で、添字アクセス・`.Count`の
    意味論に違いが無いため同じ集合を共有してよい。"""

    canonical_names: dict[str, str] = field(default_factory=dict)
    argument_names: frozenset[str] = frozenset()  # ワークフロー引数の小文字名(どのスコープからも見える)
    variable_names: frozenset[str] = frozenset()  # ワークフローのどこかの `<Variable>` の小文字名
    other_declared_names: frozenset[str] = frozenset()  # ForEach の項目・Catch の変数など(見えるかを追わない)
    data_row_vars: frozenset[str] = frozenset()
    data_table_columns: dict[str, list[str] | None] = field(default_factory=dict)
    has_log_fields: bool = False
    json_object_vars: frozenset[str] = frozenset()
    # 宣言型が Dictionary / List / 配列の変数・引数(小文字)。`name(key)` を添字として読む。
    indexable_vars: frozenset[str] = frozenset()
    # 例外型と分かっている変数(Catch の例外変数・Exception 型の引数/変数、小文字)。
    exception_vars: frozenset[str] = frozenset()
    # Extract Structured Data の出力先(既定値 New DataTable を空の辞書行リストにしてよい変数)。
    extract_data_tables: frozenset[str] = frozenset()
    # 宣言型が DataTable の変数・引数(小文字)。確かめた変換の無いメンバーを TODO にする。
    data_table_vars: frozenset[str] = frozenset()
    # 宣言型が DateTime の変数・引数(小文字)。`x.ToString("yyyy/MM/dd")` などを日付の書式として描く(知見355)。
    datetime_vars: frozenset[str] = frozenset()
    # 宣言型が配列・List(Of T) の変数・引数(小文字)。LINQ の Select などの元にしてよい(Dictionary は除く)。
    sequence_vars: frozenset[str] = frozenset()
    # sequence_vars のうち要素が DataRow のもの(DataRow[]・List(Of DataRow))。LINQ のラムダの引数を行として読む。
    data_row_sequence_vars: frozenset[str] = frozenset()
    # 宣言型が FileInfo の変数・引数(小文字)。FileInfo は FullName の文字列で持つ(知見368)。
    file_info_vars: frozenset[str] = frozenset()
    # 宣言型が String だけの変数・引数(小文字。ほかの型でも宣言された名前は除く)。`s(i)` を Chars として読む。
    string_vars: frozenset[str] = frozenset()
    web_workflow_functions: frozenset[str] | None = None


_ACTIVE_SCOPE: ContextVar[ScopeInfo | None] = ContextVar("uipath_codegen_scope", default=None)


@contextlib.contextmanager
def use_scope(scope: ScopeInfo | None):
    """このブロックの間だけ`scope`をアンビエントに有効化する。"""
    token = _ACTIVE_SCOPE.set(scope)
    try:
        yield
    finally:
        _ACTIVE_SCOPE.reset(token)


# 生成中の位置から見える `<Variable>` の小文字名(Sequence・TryCatch・Flowchart が積む)。
_VARS_IN_SCOPE: ContextVar[frozenset[str]] = ContextVar("uipath_codegen_vars_in_scope", default=frozenset())
# 代入先を描いている間だけ真。FileInfo の変数をそのまま(メンバー無しで)描いてよいのはここだけ(知見368 のレビュー)
FILE_INFO_TARGET: ContextVar[bool] = ContextVar("uipath_codegen_file_info_target", default=False)


@contextlib.contextmanager
def vars_in_scope(variables):
    token = _VARS_IN_SCOPE.set(_VARS_IN_SCOPE.get() | {v.name.lower() for v in variables})
    try:
        yield
    finally:
        _VARS_IN_SCOPE.reset(token)


def get_active_scope() -> ScopeInfo | None:
    """`uipath_codegen/__init__.py`側のノード別生成関数が、式単体の
    変換(`render_expr`)を介さずに直接`ScopeInfo`を読みたい場合
    (`AddDataRow`の`data_table_columns`参照、知見205)向けの公開
    アクセサ。"""
    return _ACTIVE_SCOPE.get()


# Microsoft.VisualBasic.Constants の文書の値(vbCr = Chr(13)、vbLf = Chr(10)、vbCrLf = Chr(13) & Chr(10)、vbTab = Chr(9))。
# Microsoft.VisualBasic.Constants の文書の値(vbNewLine は vbCrLf と同じ、vbNullString は Nothing の String)。
_VB_CHAR_CONSTANTS = {"vbcr": repr("\r"), "vblf": repr("\n"), "vbcrlf": repr("\r\n"), "vbtab": repr("\t"),
                      "vbnewline": repr("\r\n"), "vbnullchar": repr("\0"), "vbback": repr("\b"),
                      "vbformfeed": repr("\f"), "vbverticaltab": repr("\v"), "vbnullstring": "None"}
# 括弧なしで書ける Microsoft.VisualBasic の関数・プロパティで、変換の無いもの(素通しすると NameError)。
# 配列・List にもあるが、文字列の変換(`.find`・文字列化・==)では意味が違うメソッド(知見356 のレビュー)。
_STRING_ONLY_ON_SEQUENCES = frozenset({"indexof", "lastindexof", "tostring", "equals", "substring", "insert", "remove"})
_DATETIME_PARTS = {"year": "year", "month": "month", "day": "day", "hour": "hour", "minute": "minute",
                   "second": "second", "millisecond": "microsecond // 1000", "dayofyear": "timetuple().tm_yday"}
_VB_UNTRANSLATED_BUILTINS = frozenset({"timer", "timeofday", "timestring", "datestring", "err", "erl", "command",
                                       "curdir", "dir", "rnd", "freefile"}) | frozenset(
    # Microsoft.VisualBasic.Constants のうち変換の無いもの(列挙の値。素通しすると NameError、レビュー fd3c481)
    "vb" + n for n in (
        "objecterror true false usedefault binarycompare textcompare generaldate longdate shortdate longtime "
        "shorttime sunday monday tuesday wednesday thursday friday saturday usesystem usesystemdayofweek "
        "firstjan1 firstfourdays firstfullweek upppercase uppercase lowercase propercase wide narrow katakana "
        "hiragana simplifiedchinese traditionalchinese linguisticcasing ok cancel abort retry ignore yes no "
        "okonly okcancel abortretryignore yesnocancel yesno retrycancel critical question exclamation "
        "information defaultbutton1 defaultbutton2 defaultbutton3 applicationmodal systemmodal msgboxhelp "
        "msgboxright msgboxrtlreading msgboxsetforeground empty null integer long single double currency date "
        "string object error boolean variant dataobject decimal byte char userdefinedtype array normal readonly "
        "hidden system volume directory archive normalfocus hide minimizedfocus maximizedfocus normalnofocus "
        "minimizednofocus method get let set").split())
# 先頭がこれで、同名の変数・引数が無い点付きの名前は .NET の型の静的メンバー。
# now・today・date・integer・string は VB の予約語なので変数名と重ならない。
_DOTNET_STATIC_TYPES = frozenset({
    "string", "environment", "datetime", "datetimeoffset", "dateandtime", "timespan", "path", "file",
    "directory", "math", "convert", "int32", "int64", "double", "decimal", "char", "guid", "system",
    "now", "today", "date", "integer", "microsoft", "controlchars", "constants", "encoding",
    "stringcomparison", "stringsplitoptions", "erroraction",
})


def _is_declared(name: str) -> bool:
    scope = _ACTIVE_SCOPE.get()
    return scope is not None and name.lower() in scope.canonical_names


def _is_argument(name: str) -> bool:
    scope = _ACTIVE_SCOPE.get()
    return scope is not None and name.lower() in scope.argument_names


def _canonical_name(name: str) -> str:
    scope = _ACTIVE_SCOPE.get()
    if scope is None:
        return name
    canonical = scope.canonical_names.get(name.lower())
    return canonical if canonical is not None else name


# design/uipath_vb_expression_mapping.md で実機確認済み(知見32・36)の
# 型変換関数は全て、値そのものがVBとPythonで食い違いうる(知見42・45・52と
# 同じ種類の問題)ため、個別に`_render_func_call`内で処理する(下記参照)。
# 単純な名前変換だけで安全な型変換関数は無くなった(`CDbl`も知見52で
# `Nothing`/桁区切り文字列の食い違いが見つかり特別扱いに移行した)。

# `CDbl(x)`は.NETランタイム本体のソース(`Microsoft.VisualBasic.Core`の
# `Conversions.vb`、`dotnet/runtime`リポジトリ、VM不使用——公式ドキュメント
# だけでは確定できなかった知見46の残課題を、実際のランタイム実装
# ソースコードという「確度の高いソース」で確定、知見52参照)で以下を
# 確定した:
# - `CDbl(Nothing)`: `ToDouble(Object)`/`ToDouble(String)`いずれも
#   `If Value Is Nothing Then Return 0`——`0`を返す(例外にならない)。
# - `CDbl("1,234.5")`のような桁区切り文字列: 内部の`ParseDouble`が
#   `Double.Parse`に`NumberStyles.AllowThousands`を含むフラグを渡して
#   いるため、桁区切りのコンマは実際に受理される。
# - `CDbl(True)`: `ToDouble(Object)`の`Case TypeCode.Boolean`は
#   `Return CDbl(DirectCast(Value, Boolean))`——知見51で確定した
#   「Booleanの数値変換はTrue→-1」の一般規則がここにも適用される。
# Pythonの`float(None)`は`TypeError`、`float("1,234.5")`は桁区切りの
# コンマで`ValueError`になるため、単純な`float(x)`への変換のままでは
# 食い違う。桁区切りの妥当性(3桁ごとの正しいグループ化か)までは検証
# せず単純に除去する軽微な簡略化を許容する(でっち上げた検証ロジックより
# 単純な方を選んだ、既知の限界として下記に記録)。
# `CDbl("&H1A")`/`CInt("&H1A")`のような`&H`/`&O`16進・8進リテラル文字列
# (知見46・53で「軽微な既知の限界」として未対応のまま残していたもの)は、
# .NETランタイム本体のソース(`Microsoft.VisualBasic.CompilerServices.
# Utils.IsHexOrOctValue`、`dotnet/runtime`リポジトリの
# `Utils.LateBinder.vb`、`DoubleType.FromString`/`IntegerType.FromString`
# 両方がこの判定を`ParseDouble`より先に試す——VM不使用、知見67で解消)で
# 以下を確定した: 先頭の半角/全角空白(`chSpace`/`chIntlSpace`、Pythonの
# `str.strip()`は既定でどちらも空白として扱う)をスキップした後、`&`に
# 続けて`H`/`O`(大文字小文字区別無し)+1文字以上の数字が続く場合のみ、
# 通常の`ParseDouble`経由ではなく16進/8進として直接整数へ変換する——
# それ以外の文字(`&B`の2進等)が続く場合は`FormatException`になる(2進
# リテラル文字列は今回も対象外のまま、実例が無いため)。
VB_CDBL_HELPER_NAME = "_vb_cdbl"
VB_CDBL_HELPER_SOURCE = """\
def _vb_cdbl(x):
    if x is None:
        return 0.0
    if isinstance(x, bool):
        return -1.0 if x else 0.0
    if isinstance(x, str):
        s = x.strip()
        if len(s) >= 3 and s[0] == "&" and s[1].lower() in "ho":
            return float(int(s[2:], 16 if s[1].lower() == "h" else 8))
        return float(x.strip().replace(",", ""))
    return float(x)
"""

# `Convert.ToInt32` / `Convert.ToBoolean`。CInt / CBool とは規則が違う
# (文字列は Int32.Parse / Boolean.Parse で、小数文字列や "1" は例外。True は 1)。
NET_TO_INT32_HELPER_NAME = "_net_to_int32"
NET_TO_INT32_HELPER_SOURCE = """\
def _net_to_int32(x):
    if x is None:
        return 0
    if isinstance(x, bool):
        return int(x)
    if isinstance(x, float):
        x = round(x)
    elif isinstance(x, str):
        # Int32.Parse は ASCII 数字だけ(全角数字・`_` は FormatException)。
        if not re.fullmatch(r"\\s*[+-]?[0-9]+\\s*", x):
            raise ValueError(f"Input string was not in a correct format: {x!r}")
        x = int(x)
    else:
        x = int(x)
    if not -2**31 <= x < 2**31:
        raise OverflowError("Value was either too large or too small for an Int32.")
    return x
"""
NET_TO_BOOLEAN_HELPER_NAME = "_net_to_boolean"
NET_TO_BOOLEAN_HELPER_SOURCE = """\
def _net_to_boolean(x):
    if x is None:
        return False
    if isinstance(x, str):
        s = x.strip().lower()
        if s in ("true", "false"):
            return s == "true"
        raise ValueError(f"String was not recognized as a valid Boolean: {x!r}")
    return bool(x)
"""

# `CStr(Double)`はVBの既定フォーマット("G"、丸め桁数15——mscorlib/Legacy
# ターゲット、知見30-6参照)に従い、整数値になる場合は小数点を省略する
# (`CStr(4.0)`は`"4.0"`ではなく`"4"`)。Microsoft Learn「CStr関数の戻り値」
# および「標準の数値書式指定文字列」(G書式)で確定済み(2026-11-05、
# VM不使用、公式ドキュメントで確定——知見46参照)。Pythonの`str(float)`は
# 整数値でも常に`.0`を残すため食い違う。`NaN`/`Infinity`/`-Infinity`は
# G書式とは独立に`Double.ToString()`が特別扱いする文字列
# ("NaN"/"Infinity"/"-Infinity")を返すため、`%g`書式より先に判定する。
# 生成コードはこのヘルパー関数を直接呼び出す形にする(`_render_func_call`の
# `cstr`、`_render_bin_op`の`&`の両方で使う——`&`もVBの文字列結合時に同じ
# 変換規則を使うため)。生成スクリプトへの実際の挿入は
# `uipath_codegen/__init__.py`の`_collect_imports`が使用時のみ行う
# (未使用時に余計なコードを増やさない既存方針、`pyperclip`/`Desktop`の
# import挿入と同じ仕組み)。
# `x is None`(`Nothing`)の場合は空文字列を返す(2026-11-05追補、知見56
# 参照)——.NETランタイム本体のソース(`Conversions.vb`の
# `ToString(Object)`)を確認すると`CStr(Nothing)`自体は実際には`Nothing`
# (nullのString参照)を返すが、これをそのままPythonの`str(x)`に通すと
# `"None"`という絶対にVBが出力しない文字列になってしまう(VBの文字列
# 結合`&`は`System.String.Concat`経由でnull文字列を自動的に空文字列へ
# 読み替えるため、`&`の文脈では最終的に空文字列と等価になる——
# `Operators.vb`の`ConcatenateObject`で確認)。「nullを厳密に伝播させる」
# より「`&`での最も一般的な実用シナリオで正しい結果になる」ことを優先し、
# 空文字列へ丸める近似を採用した(単独の`CStr(Nothing)`がダイアログ等
# 文字列以外の文脈でどう扱われるかまでは追跡しない、既知の限界)。
VB_CSTR_HELPER_NAME = "_vb_cstr"
VB_CSTR_HELPER_SOURCE = """\
def _vb_cstr(x, g=False):
    if x is None:
        return ""
    import datetime as _dt
    if isinstance(x, _dt.date):  # ja-JP の短い日付 yyyy/MM/dd・長い時刻 H:mm:ss(知見349)
        t = x.time() if isinstance(x, _dt.datetime) else _dt.time()
        date = "%04d/%02d/%02d" % (x.year, x.month, x.day)
        time = "%d:%02d:%02d" % (t.hour, t.minute, t.second)
        if not g and (x.year, x.month, x.day) in ((1, 1, 1), (1899, 12, 30)):  # VB の Conversions.ToString(Date)
            return time
        if not g and t == _dt.time():
            return date
        return date + " " + time
    if isinstance(x, _dt.timedelta):  # TimeSpan.ToString() の "c" 形式 [-][d.]hh:mm:ss[.fffffff]
        if not g:  # & と CStr(Conversions.ToString)は IConvertible でない TimeSpan で InvalidCastException
            raise TypeError("CStr/& of a TimeSpan (InvalidCastException in VB)")
        ticks = (x.days * 86400 + x.seconds) * 10**7 + x.microseconds * 10
        sign, ticks = ("-", -ticks) if ticks < 0 else ("", ticks)
        secs, frac = divmod(ticks, 10**7)
        days, secs = divmod(secs, 86400)
        s = "%s%s%02d:%02d:%02d" % (sign, "%d." % days if days else "", secs // 3600, secs // 60 % 60, secs % 60)
        return s + (".%07d" % frac if frac else "")
    if isinstance(x, float):
        if x != x:
            return "NaN"
        if x == float("inf"):
            return "Infinity"
        if x == float("-inf"):
            return "-Infinity"
        s = "%.15g" % x
        if "e" in s:  # .NET は大文字の E で、指数にする桁の境も %g と違う(レビュー 4949746)
            _unresolved_vb_expr("String of a Double in exponent notation")
        return s
    return str(x)
"""

# DataTable の `.Rows.Count`・`.Columns.Count`(.NET の DataTable の行数・列数、Microsoft Learn の
# DataRowCollection.Count・DataColumnCollection.Count)。数え方が分かるのは辞書行のリスト(Extract
# Structured Data などの表現)だけ。行の無い表の列数はこの表現から分からない(実機でも未測定)ので例外。
VB_DT_COUNT_HELPER_NAME = "_vb_dt_count"
VB_DT_COUNT_HELPER_SOURCE = """\
def _vb_dt_count(table, member):
    if not (isinstance(table, list) and all(isinstance(row, dict) for row in table)):
        raise NotImplementedError("DataTable." + member + ".Count of a DataTable that is not a list of dict rows")
    if member == "Rows":
        return len(table)
    if not table:
        raise NotImplementedError("DataTable.Columns.Count of a DataTable without rows is unmeasured")
    return len(table[0])
"""

# TimeSpan の `.TotalMilliseconds` など(Microsoft Learn「TimeSpan.TotalMilliseconds」: 小数部を含む Double)。
# `DateTime - DateTime` は TimeSpan(DateTime.Subtraction 演算子)で、生成コードでは timedelta になる。
VB_TIMESPAN_TOTAL_HELPER_NAME = "_vb_timespan_total"
VB_TIMESPAN_TOTAL_HELPER_SOURCE = """\
def _vb_timespan_total(span, unit):
    import datetime
    if not isinstance(span, datetime.timedelta):
        raise NotImplementedError("Total" + unit + " of a value that is not a TimeSpan")
    return span / datetime.timedelta(**{unit.lower(): 1})
"""

# Output Data Table(知見 332): 実機は見出し行と各行を `,` でつなぎ、行末を CRLF にした。LF を含むセルも
# 引用符で囲まなかった。カンマ・引用符・CR を含むセル、文字列でない値、行の無い表(列が分からない)は測って
# いないので例外。
VB_OUTPUT_DATA_TABLE_HELPER_NAME = "_vb_output_data_table"
VB_OUTPUT_DATA_TABLE_HELPER_SOURCE = """\
def _vb_output_data_table(table):
    if not (isinstance(table, list) and table and all(isinstance(row, dict) for row in table)):
        raise NotImplementedError("Output Data Table of a DataTable that is not a non-empty list of dict rows")
    lines = [list(table[0])]
    for row in table:
        if list(row) != lines[0]:
            raise NotImplementedError("Output Data Table of rows with different columns")
        lines.append(list(row.values()))
    for line in lines:
        for field in line:
            if not isinstance(field, str) or any(c in field for c in ',"\\r'):
                raise NotImplementedError("Output Data Table of a cell that is not a string without , \\" or CR")
    return "".join(",".join(line) + "\\r\\n" for line in lines)
"""

# `=`/`<>`/`</`<=`/`>`/`>=`(比較演算子)がOption Strict Off下でObject型
# オペランドに適用する型変換規則(Microsoft Learn「Comparison Operators」
# の「Typeless Programming with Relational Comparison Operators」節、
# VM不使用・公式ドキュメントで確定、知見47参照)。片方が数値・片方が文字列
# なら文字列をDoubleへ変換してから数値比較し(変換不可ならVBは
# `InvalidCastException`——Pythonの`float()`も`ValueError`を送出するため
# 「静かに間違った結果を返さず失敗を伝播させる」方向で挙動が一致する)、
# `Nothing`は数値比較では`0`・文字列比較では空文字列として扱う。
# Pythonの`==`等は型をまたいだ暗黙の数値変換をしない(`"5" == 5`は
# 常に`False`)ため、単純な`==`/`<`等への変換のままでは、UiPathで多用される
# 緩い型(`GenericValue`/`Object`型変数)同士の比較が食い違いうる。
# `Boolean`→数値の変換も真っ先に行う(Microsoft Learn「Boolean Data
# Type」「When Visual Basic converts Boolean values to numeric types,
# False becomes 0 and True becomes -1」と明記——VM不使用・公式ドキュメント
# で確定、知見51参照。Pythonの`bool`は`int`のサブクラスで`True`は`1`
# 相当のため、変換無しでは符号が逆になる)。
# 知見68: `_vb_cmp`/`_vb_add`/`_vb_num`/`_vb_div`/`_vb_mod`はいずれも
# 文字列オペランドを`float(x)`で素朴にDoubleへ変換していたが、.NET
# ランタイム本体のソース(`Operators.vb`の`AddObject`/`SubtractObject`/
# `MultiplyObject`/`DivideObject`/`ModObject`/`CompareObjectEqual`等、
# 知見54・59と同じファイル)を確認したところ、文字列オペランドの変換は
# いずれも`CDbl(Convert.ToString(x))`——知見67で`&H`/`&O`16進・8進
# リテラル文字列対応を追加した、まさに同じ`Conversions.ToDouble`経路
# だった。つまり`"&H1A" + 1`/`"&H1A" = 26`のような式も実機では16進
# リテラルとして解釈される——知見67はCDbl/CInt/CBool(型変換関数)のみを
# 対象にしていたが、演算子ディスパッチャ側にも同じ変換経路が使われている
# ため同じ修正が必要だった(VM不使用、`gh api`で取得済みの`Operators.vb`
# を再確認して発見)。各ヘルパーに局所関数`_s2f`(string-to-float、
# `_vb_cdbl`/知見67と同じ判定ロジック)を追加——`_collect_imports`が
# 生成コードに文字通り現れるヘルパー名だけを検知する仕組み上、
# `_vb_cdbl`を直接呼ぶ構造には出来ない(知見50の`_vb_div`が`_vb_num`に
# 依存しない自己完結設計を選んだ理由と同じ)ため、各ヘルパー内に同じ
# ロジックを複製する。
VB_CMP_HELPER_NAME = "_vb_cmp"
VB_CMP_HELPER_SOURCE = """\
def _vb_cmp(a, b):
    def _vb_is_num(x):
        return isinstance(x, (int, float)) and not isinstance(x, bool)
    def _s2f(s):
        if len(s) >= 3 and s[0] == "&" and s[1].lower() in "ho":
            return float(int(s[2:], 16 if s[1].lower() == "h" else 8))
        return float(s)
    if isinstance(a, bool):
        a = -1 if a else 0
    if isinstance(b, bool):
        b = -1 if b else 0
    if a is None and _vb_is_num(b):
        a = 0
    elif b is None and _vb_is_num(a):
        b = 0
    elif a is None and isinstance(b, str):
        a = ""
    elif b is None and isinstance(a, str):
        b = ""
    import datetime as _dt
    if a is None and isinstance(b, _dt.date):  # Date と Nothing の比較は 0001/01/01 と比べる
        a = _dt.datetime(1, 1, 1)
    elif b is None and isinstance(a, _dt.date):
        b = _dt.datetime(1, 1, 1)
    elif a is None and isinstance(b, _dt.timedelta):  # TimeSpan と Nothing は TimeSpan.Zero と比べる
        a = _dt.timedelta(0)
    elif b is None and isinstance(a, _dt.timedelta):
        b = _dt.timedelta(0)
    # Date と文字列は文字列を CDate(ja-JP の DateTime.TryParse、NoCurrentDateDefault)で日時にして比べる(Operators.vb の
    # CompareObject)。TryParse の受ける形は多いので、yyyy/M/d・yyyy-M-d と時刻 H:mm[:ss] だけ読み、ほかは止める。
    def _s2d(s):
        import re
        m = re.fullmatch(r"\\s*(?:(\\d{4})[/-](\\d{1,2})[/-](\\d{1,2}))?\\s*(?:(\\d{1,2}):(\\d{2})(?::(\\d{2}))?)?\\s*", s)
        if m is None or not (m.group(1) or m.group(4)):
            raise NotImplementedError("CDate(%r) under ja-JP is not reproduced for this form" % s)
        ymd = [int(m.group(i)) for i in (1, 2, 3)] if m.group(1) else [1, 1, 1]
        hms = [int(m.group(4)), int(m.group(5)), int(m.group(6) or 0)] if m.group(4) else [0, 0, 0]
        return _dt.datetime(*ymd, *hms)
    if isinstance(a, _dt.date) and isinstance(b, str):
        b = _s2d(b)
    elif isinstance(b, _dt.date) and isinstance(a, str):
        a = _s2d(a)
    # Today は date(.NET では 0 時の DateTime)。DateTime と比べるときは 0 時の datetime にする
    if isinstance(a, _dt.datetime) and type(b) is _dt.date:
        b = _dt.datetime(b.year, b.month, b.day)
    elif isinstance(b, _dt.datetime) and type(a) is _dt.date:
        a = _dt.datetime(a.year, a.month, a.day)
    if _vb_is_num(a) and isinstance(b, str):
        b = _s2f(b)
    elif isinstance(a, str) and _vb_is_num(b):
        a = _s2f(a)
    return (a, b)
"""

# `+`演算子の型混在ディスパッチ規則(Microsoft Learn「+ Operator」の
# Remarks節、VM不使用・公式ドキュメントで確定、知見48参照)。VBの`+`は
# 両方数値なら算術加算、両方文字列なら連結、**片方が数値・片方が文字列
# なら文字列をDoubleへ変換してから算術加算する**(`"34" + 6`は`40`——
# 連結ではなく加算になる、Microsoft公式の例そのもの)。`Nothing`は数値側
# との組では`0`、文字列側との組では`""`として扱われる。Pythonの`+`は
# str+intを`TypeError`で即座にクラッシュさせる(`_vb_cmp`/`_vb_cstr`の
# ケースのような「値は間違っているが動く」ではなく、単純な`+`変換の
# ままでは動かすら出来ない、より重大な問題)。
# `Nothing + Nothing`のみ特別——.NETランタイム本体のソース
# (`Operators.vb`の`AddObject`、知見54で発見した知見52と同じファイル群、
# 知見55参照)で`Empty + Empty`は`Boxed_ZeroInteger`(整数`0`)を返すと
# 確定した。知見48作成時は公式ドキュメントの「どちらかがNothingなら
# 空文字列として扱う」という一般則だけを根拠に`Nothing + Nothing`も`""`
# と推測していたが、実際には「両方Nothing」というこの1組だけ特別に
# 整数`0`になる例外ケースだった(でっち上げではなく実機のランタイム
# ソースで確定済み)。
VB_ADD_HELPER_NAME = "_vb_add"
VB_ADD_HELPER_SOURCE = """\
def _vb_add(a, b):
    def _vb_is_num(x):
        return isinstance(x, (int, float)) and not isinstance(x, bool)
    def _s2f(s):
        if len(s) >= 3 and s[0] == "&" and s[1].lower() in "ho":
            return float(int(s[2:], 16 if s[1].lower() == "h" else 8))
        return float(s)
    if isinstance(a, bool):
        a = -1 if a else 0
    if isinstance(b, bool):
        b = -1 if b else 0
    import datetime as _dt
    if type(a) is _dt.date:  # Today(date)は 0 時の DateTime。date + timedelta は時刻を捨てる(レビュー 501bbb5)
        a = _dt.datetime(a.year, a.month, a.day)
    if type(b) is _dt.date:
        b = _dt.datetime(b.year, b.month, b.day)
    if a is None and b is None:
        return 0
    if a is None:
        a = 0 if _vb_is_num(b) else ""
    elif b is None:
        b = 0 if _vb_is_num(a) else ""
    if _vb_is_num(a) and isinstance(b, str):
        b = _s2f(b)
    elif isinstance(a, str) and _vb_is_num(b):
        a = _s2f(a)
    return a + b
"""

# `-`/`*`/`/`は`+`と違って文字列同士の特別な意味(連結)を持たない
# 純粋な数値演算子(Microsoft Learn「- Operator」「* Operator」「/
# Operator」、いずれも「Supported Types: All numeric types」と明記し、
# 文字列を直接扱う記載は無い——VM不使用・公式ドキュメントで確定、知見49
# 参照)。`Option Strict Off`下では一般の暗黙変換規則により文字列が
# Doubleへ変換されてから演算される(変換不可なら実行時エラー)。
# `Nothing`は常に`0`として扱われる(3ページとも共通して明記)。Pythonの
# `-`/`*`/`/`は文字列や`None`を渡すと`TypeError`で即座にクラッシュする
# (知見48の`+`と同じ問題がこちらにも存在した)。
VB_NUM_HELPER_NAME = "_vb_num"
VB_NUM_HELPER_SOURCE = """\
def _vb_num(x):
    import datetime as _dt
    if type(x) is _dt.date:  # Today(date)は 0 時の DateTime(Today - TimeSpan が時刻を捨てないように)
        return _dt.datetime(x.year, x.month, x.day)
    if isinstance(x, bool):
        return -1 if x else 0
    if x is None:
        return 0
    if isinstance(x, str):
        if len(x) >= 3 and x[0] == "&" and x[1].lower() in "ho":
            return float(int(x[2:], 16 if x[1].lower() == "h" else 8))
        return float(x)
    return x
"""

# `/`(浮動小数点除算)はMicrosoft Learn「/ Operator」自身が「除算の前に
# 整数オペランドは全てDoubleへ拡張される」と明記しており、`/`の結果は
# オペランドの型によらず常にDouble相当になる(VM不使用、公式ドキュメントで
# 確定、知見50参照)。そのため`/`のゼロ除算は常にDouble方式(`expression2`
# が0なら`expression1`の符号に応じて`PositiveInfinity`/
# `NegativeInfinity`、両方0なら`NaN`——同ページ「Attempted Division by
# Zero」節で確定)になる、型に依存しない唯一の算術演算子。Pythonの`/`は
# ゼロ除算で`ZeroDivisionError`を送出して即座にクラッシュするため、単純な
# `/`変換のままでは動かない(`_vb_num`を経由しても解決しない、`/`固有の
# 問題)。`Mod`/`\`(`\`は整数除算、ゼロ除算は型依存で`DivideByZeroException`
# になりうる、知見49の残課題)は対象外——`_vb_num`に依存せず自己完結させる
# (`_collect_imports`は生成コードに文字通り現れるヘルパー名だけを検知する
# 単純な仕組みのため、`_vb_div`が内部で`_vb_num`を呼ぶ構造だと`_vb_num`の
# 注入漏れが起きる)。
VB_DIV_HELPER_NAME = "_vb_div"
VB_DIV_HELPER_SOURCE = """\
def _vb_div(a, b):
    def _s2f(s):
        if len(s) >= 3 and s[0] == "&" and s[1].lower() in "ho":
            return float(int(s[2:], 16 if s[1].lower() == "h" else 8))
        return float(s)
    import datetime as _dt
    if isinstance(a, _dt.timedelta) and not isinstance(b, _dt.timedelta):
        # TimeSpan / Double は tick(100 ns)に丸める(丸め方は測っていない)。割り切れてマイクロ秒で表せるときだけ
        from fractions import Fraction
        if type(b) not in (int, float) or b != b:
            _unresolved_vb_expr("TimeSpan divided by a value that is not a number")
        if b == 0:
            raise OverflowError("TimeSpan overflowed because the duration is too long.")
        if b in (float("inf"), float("-inf")):
            _unresolved_vb_expr("TimeSpan divided by infinity")
        ticks = Fraction(a // _dt.timedelta(microseconds=1) * 10) / Fraction(b)
        if ticks.denominator != 1 or ticks.numerator % 10:
            _unresolved_vb_expr("TimeSpan division whose result is not a whole number of microseconds")
        return _dt.timedelta(microseconds=ticks.numerator // 10)
    if isinstance(a, bool):
        a = -1 if a else 0
    elif a is None:
        a = 0
    elif isinstance(a, str):
        a = _s2f(a)
    if isinstance(b, bool):
        b = -1 if b else 0
    elif b is None:
        b = 0
    elif isinstance(b, str):
        b = _s2f(b)
    if b == 0:
        if a == 0:
            return float("nan")
        return float("inf") if a > 0 else float("-inf")
    return a / b
"""

# `Mod`のゼロ除算は.NETランタイム本体のソース(`Operators.vb`の
# `ModObject`、知見52・53と同じ探索手法、知見54参照)で型依存と確定した。
# `ModObject`はオペランドの`TypeCode`(Integer系/Decimal/Single/Double)で
# 実際の`Mod`演算をディスパッチするだけで、ゼロ除数の特別扱いは無い
# ——結果としてCLRのネイティブ`Mod`演算そのものの挙動がそのまま出る:
# 整数系なら`DivideByZeroException`相当の例外、浮動小数点系
# (Single/Double)なら`NaN`(CLRの浮動小数点`Mod`命令の標準挙動、
# Microsoft Learn「Mod Operator」の「floating-point division returns
# Double.NaN」とも整合)。静的型情報を持たないため、`_vb_num()`後の
# Python実行時型(`int`→整数系の代理、`float`→浮動小数点系の代理)で
# 判定する——この代理方式自体、VBランタイムの`TypeCode`分岐と同じ発想
# (型で挙動を変える)であり、知見45の`Not`以来一貫して使ってきた設計。
VB_MOD_HELPER_NAME = "_vb_mod"
VB_MOD_HELPER_SOURCE = """\
def _vb_mod(a, b):
    def _s2f(s):
        if len(s) >= 3 and s[0] == "&" and s[1].lower() in "ho":
            return float(int(s[2:], 16 if s[1].lower() == "h" else 8))
        return float(s)
    if isinstance(a, bool):
        a = -1 if a else 0
    elif a is None:
        a = 0
    elif isinstance(a, str):
        a = _s2f(a)
    if isinstance(b, bool):
        b = -1 if b else 0
    elif b is None:
        b = 0
    elif isinstance(b, str):
        b = _s2f(b)
    if b == 0:
        if isinstance(a, float) or isinstance(b, float):
            return float("nan")
        raise ZeroDivisionError("Mod by zero (VB would raise DivideByZeroException)")
    # 余りの符号は被除数。float の割り算を経由すると大きい Long でずれる(レビュー 4949746)
    if isinstance(a, float) or isinstance(b, float):
        import math
        return math.fmod(a, b)
    r = abs(a) % abs(b)
    return -r if a < 0 else r
"""

# `And`/`Or`/`Xor`の`Nothing`オペランド処理(知見58の「でっち上げず
# 未対応のまま残す」としていた残課題を、`Operators.vb`の`AndObject`/
# `OrObject`/`XorObject`で型ごとの分岐を具体的に確認した上で解決、知見59
# 参照、VM不使用)。既存の`&`/`|`/`^`への単純な1対1変換(Pythonの`bool`が
# `int`のサブクラスであることを利用)は、両オペランドが実際に値を持つ
# 場合は引き続き正しい——問題は片方(または両方)が`Nothing`の場合のみ:
# - `And`: `Nothing`は他方がBooleanなら`False`(Boolean)、Integerなら
#   `0`(Integer)として扱われる(`AndObject`「Empty with Boolean:
#   Return False」「Empty with Int32: 常に0」で確認)。両方`Nothing`は
#   `0`(Integer、他の単項演算子と同じ`Boxed_ZeroInteger`パターン)。
# - `Or`/`Xor`: `Nothing`は常に`0`相当の単位元として働くため、結果は
#   **他方のオペランドをそのまま返す**(型も維持される——`OrObject`
#   「Empty with Int32: Return Right」、`XorObject`も同じパターン)。
#   両方`Nothing`は`0`(Integer)。
# 知見91: 知見89・90(単項`-`/`+`・`Not`)と全く同じ理由で、`And`/`Or`/
# `Xor`も両オペランドが非`Nothing`の場合に文字列を一切コンバートせず
# `a & b`等へそのまま渡していたため、`"5" And 3`のような式が
# `TypeError: unsupported operand type(s) for &: 'str' and 'int'`で
# クラッシュすると`exec()`で確認した。`Nothing`絡みの分岐(知見59、
# 上記コメント参照)は実機のランタイムソースで個別に確定済みのロジック
# のため変更せず、両オペランドが非`Nothing`の最終行(`a & b`等)にのみ
# 文字列コンバート(`_vb_num`+`round()`と同じ規則、`&H`/`&O`含む)を
# 局所関数`_s2i`として追加する——`_collect_imports`が生成コードに
# 文字通り現れるヘルパー名だけを検知する仕組み上、他のヘルパーを直接
# 呼ぶ構造にはできないため(知見50の`_vb_div`と同じ制約)。
VB_AND_HELPER_NAME = "_vb_and"
VB_AND_HELPER_SOURCE = """\
def _vb_and(a, b):
    def _s2i(s):
        if len(s) >= 3 and s[0] == "&" and s[1].lower() in "ho":
            return int(s[2:], 16 if s[1].lower() == "h" else 8)
        return round(float(s))
    if a is None and b is None:
        return 0
    if a is None:
        return False if isinstance(b, bool) else 0
    if b is None:
        return False if isinstance(a, bool) else 0
    if isinstance(a, str):
        a = _s2i(a)
    if isinstance(b, str):
        b = _s2i(b)
    return a & b
"""
VB_OR_HELPER_NAME = "_vb_or"
VB_OR_HELPER_SOURCE = """\
def _vb_or(a, b):
    def _s2i(s):
        if len(s) >= 3 and s[0] == "&" and s[1].lower() in "ho":
            return int(s[2:], 16 if s[1].lower() == "h" else 8)
        return round(float(s))
    if a is None and b is None:
        return 0
    if a is None:
        return b
    if b is None:
        return a
    if isinstance(a, str):
        a = _s2i(a)
    if isinstance(b, str):
        b = _s2i(b)
    return a | b
"""
VB_XOR_HELPER_NAME = "_vb_xor"
VB_XOR_HELPER_SOURCE = """\
def _vb_xor(a, b):
    def _s2i(s):
        if len(s) >= 3 and s[0] == "&" and s[1].lower() in "ho":
            return int(s[2:], 16 if s[1].lower() == "h" else 8)
        return round(float(s))
    if a is None and b is None:
        return 0
    if a is None:
        return b
    if b is None:
        return a
    if isinstance(a, str):
        a = _s2i(a)
    if isinstance(b, str):
        b = _s2i(b)
    return a ^ b
"""

# `AndAlso`/`OrElse`はVBの公式ドキュメント(Microsoft Learn「AndAlso
# Operator」)が「Visual Basic converts each operand as necessary to
# Boolean before evaluating the expression」と明記している通り、**両
# オペランドを評価前にBooleanへ変換し、結果も常にBoolean**になる
# (VM不使用、公式ドキュメントで確定、知見60参照)。単純な`(left) and
# (right)`/`(left) or (right)`への変換は、Pythonの`and`/`or`がBoolean
# 変換をせず**生のオペランド値をそのまま返す**ため食い違う(例:
# `0 AndAlso True`はVBでは`False`(Boolean)になるが、Pythonの
# `0 and True`は`0`(int)を返す——`CStr`で文字列化すると`"False"`対
# `"0"`という明確な違いになる)。`_vb_bool(x)`(`CBool`の文字列判定
# (`_vb_cbool_of_string_literal`)/`ParseDouble`の`NumberStyles.
# AllowThousands`(知見52)と同じ規則をランタイム版にしたもの)で各
# オペランドを明示的にBooleanへ変換してから、短絡評価自体はPython
# ネイティブの`and`/`or`に委ねる(`_vb_bool(...)`という関数呼び出し式を
# `and`/`or`で結ぶため、右辺の評価自体はPythonの通常の短絡評価規則で
# 正しくスキップされる——副作用のある式の二重評価/過剰評価は発生しない)。
VB_BOOL_HELPER_NAME = "_vb_bool"
VB_BOOL_HELPER_SOURCE = """\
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
        s = x.strip()
        if len(s) >= 3 and s[0] == "&" and s[1].lower() in "ho":
            return int(s[2:], 16 if s[1].lower() == "h" else 8) != 0
        return float(normalized.replace(",", "")) != 0
    return x != 0
"""

# design/uipath_vb_expression_mapping.md「確認済み演算子の変換上の注意点」
# (2026-11-05確定分): And/Or/Xorは両オペランドが実際に値を持つ場合は
# Pythonのビット演算子(&/|/^)への1対1変換で正しい(Pythonのboolがintの
# サブクラスであるため)——`Nothing`オペランドの処理は上記`_vb_and`/
# `_vb_or`/`_vb_xor`ヘルパー(知見59)に委ねる。
_BITWISE_OPS = {"and": VB_AND_HELPER_NAME, "or": VB_OR_HELPER_NAME, "xor": VB_XOR_HELPER_NAME}
_SHORT_CIRCUIT_OPS = {"andalso": "and", "orelse": "or"}
_COMPARISON_OPS = {
    "=": "==",
    "<>": "!=",
    "<": "<",
    ">": ">",
    "<=": "<=",
    ">=": ">=",
}


_RENDER_CACHE: ContextVar[dict | None] = ContextVar("uipath_render_cache", default=None)


def _render_node(node: ExprNode) -> str:
    """部分式の描画を 1 回の render_expr の中で覚える(知見355 の先読みで同じ部分式を何度も描くため。レビュー)。"""
    cache = _RENDER_CACHE.get()
    if cache is None:
        return _render_node_uncached(node)
    scope, visible = _ACTIVE_SCOPE.get(), _VARS_IN_SCOPE.get()
    key = (id(node), id(scope), id(visible))
    if key not in cache:
        try:
            result = (True, _render_node_uncached(node))
        except NotImplementedError as error:
            result = (False, error)
        cache[key] = (*result, node, scope, visible)  # 持っておき、同じ id が別の物に使われないように
    ok, value = cache[key][:2]
    if not ok:
        raise value
    return value


def _render_node_uncached(node: ExprNode) -> str:
    if isinstance(node, (FuncCall, ChainedAccess, Invoke, Ident)):
        special = _render_net_special(node)
        if special is not None:
            return special
    if isinstance(node, Invoke):
        raise NotImplementedError("unsupported call of a call result: (...)(...)")
    if isinstance(node, Lambda):
        raise NotImplementedError("lambda (Function ...) outside a confirmed LINQ call")
    if isinstance(node, Ident):
        # 知見119: `IDENT`トークンの正規表現(ドット区切りを1トークンとして
        # 貪欲マッチ)の都合上、関数呼び出しを介さない素の変数へのメンバ
        # アクセス連鎖(`intCounter.ToString`等、`PacktPublishing/
        # Robotic-Process-Automation-Projects`の実機XAMLで発見)は文法上
        # `postfix`規則に到達せず常に`Ident`としてレクサに1トークンで
        # 吸収されてしまう——知見118の`ChainedAccess`修正だけでは
        # カバーできない別のケース。末尾セグメントが確認済みの安全な
        # メンバ名(`_CHAINED_PROPERTY_TRANSLATIONS`+`ToString`)の場合
        # のみ、ドットで分割して同じ変換を適用する——それ以外(`DateTime.
        # Now`等の静的クラス参照を含む)は末尾が対象メンバ名に一致しない
        # ため従来通り(無変換でそのまま)の挙動を変えない、安全な追加
        # (ただし先頭が .NET の型名の静的メンバーは、下の _DOTNET_STATIC_TYPES で TODO にする)。
        if "." in node.name:
            exc_type = _render_exception_type_name(node.name)
            if exc_type is not None:
                return exc_type
            # 知見140: `Environment.CurrentDirectory`(`E5Prasanth/Acme`
            # の実機XAMLで発見)のような、呼び出しを伴わない**静的クラス
            # プロパティ**の全体一致は、末尾セグメントだけを見る下記の
            # 「安全なメンバ名」判定では扱えない(`CurrentDirectory`
            # という名前自体は汎用的な安全リストに含めるべきではない
            # ——他の任意の変数の`.CurrentDirectory`メンバだと誤認しうる
            # ため)。確認済みの完全修飾名のみを個別に対応する
            # `_STATIC_PROPERTY_TRANSLATIONS`を先に調べる。
            static_prop = _STATIC_PROPERTY_TRANSLATIONS.get(node.name.lower())
            if static_prop is not None:
                return static_prop
            parts = node.name.split(".")
            scope = _ACTIVE_SCOPE.get()
            # 列数を確かめたのは Extract Structured Data の出力(辞書のキーが列)だけ(知見 332)。
            if (
                scope is not None
                and parts[0].lower() in scope.data_table_vars
                and len(parts) == 3
                and parts[2].lower() == "count"
                and (parts[1].lower() == "rows"
                     or (parts[1].lower() == "columns" and parts[0].lower() in scope.extract_data_tables))
            ):
                return f"{VB_DT_COUNT_HELPER_NAME}({_canonical_name(parts[0])}, {parts[1].capitalize()!r})"
            prefix, _, last = node.name.rpartition(".")
            # 知見130: `Copy`(`DataTable.Copy`、括弧省略形)、知見133:
            # `Length`(配列/文字列、括弧省略形)も同じ安全なメンバ名の
            # 一覧に加える(`_SAFE_BARE_MEMBERS`、本モジュール後方で定義)。
            # 知見146: VB.NETの大文字小文字不区別のため比較前に`.lower()`。
            last_lower = last.lower()
            scope = _ACTIVE_SCOPE.get()
            is_exception_message = (
                last_lower == "message" and scope is not None and prefix.lower() in scope.exception_vars
            )
            if scope is not None and prefix.lower() in scope.sequence_vars and last_lower in _STRING_ONLY_ON_SEQUENCES:
                # 配列・List の ToString は型の名前(`System.String[]`)で、Python の文字列化とは違う(レビュー fd3c481)
                raise NotImplementedError(f"unsupported member of an array or List: .{last}")
            if last_lower in _TIMESPAN_TOTALS and "." in prefix:
                # `sw.Elapsed.TotalSeconds` の `sw.Elapsed` は変換できず、素通しすると実行時の AttributeError になる。
                raise NotImplementedError(f"unsupported chained member access: .{last}")
            if (
                last_lower in _SAFE_BARE_MEMBERS
                or last_lower in _CHAINED_PROPERTY_TRANSLATIONS
                or last_lower in ("trim", "trimend", "trimstart")
                or is_exception_message
                or last_lower in _TIMESPAN_TOTALS
            ):
                # 知見244: `prefix`を`_canonical_name()`(大文字小文字正規化
                # のみ)でそのまま使うと、`prefix`自身がさらに翻訳が必要な
                # 末尾セグメントを持つ3段以上の連鎖(`formattedJson.Count.
                # ToString`——`DeserializeJsonArray`(知見245)の実機
                # `base64ai/uipath-samples`出力で発見、`prefix=
                # "formattedJson.Count"`が1個の不透明な名前として扱われ
                # Pythonの`list`に存在しない`.Count`属性アクセスへそのまま
                # 素通しされ実行時`AttributeError`になる)を正しく処理
                # できない。`_render_node(Ident(name=prefix))`で再帰的に
                # 同じ判定を適用し、`prefix`自身の末尾セグメントも
                # 必要なら翻訳する(再帰の基底部は`prefix`にこれ以上`.`が
                # 無くなった時点の既存の`_canonical_name()`分岐)。
                return _apply_chained_property(_render_node(Ident(name=prefix)), last)
        else:
            # 知見273: VB組み込みの裸の識別子`Today`/`Now`(予約語ではないので、
            # 宣言された変数を先に見る)。`ui:ModifyDate`
            # の実機確認済み`SourceDate="[Today]"`を正しく解決するために
            # 追加した一般修正——`ModifyDate`専用ではなく、他の任意の式で
            # これらを使っていた既存の(未発見の)バグも同時に解消する
            # (これまでは無変換のまま素通しされ、生成コード側で未定義の
            # `Today`/`Now`という裸の名前への参照になり`NameError`に
            # なっていた)。
            name_lower = node.name.lower()
            # `Now`・`Today` は予約語ではないので、同じ名前の変数が宣言されていれば変数(知見349 のレビュー)。
            # 実機 run 45: 引数と見える変数は `Now`・`Today` より優先、ほかのスコープの変数は見えない(組み込み)。
            # ForEach の項目・Catch の変数など Variable 以外の宣言は、見えるかを追わないので TODO。
            scope_info = _ACTIVE_SCOPE.get()
            other = scope_info is not None and name_lower in scope_info.other_declared_names
            variable = _is_argument(node.name) or name_lower in _VARS_IN_SCOPE.get()
            if name_lower in ("now", "today") and not variable and (
                    other or (_is_declared(node.name) and name_lower not in scope_info.variable_names)):
                raise NotImplementedError(f"{node.name} is also declared in this workflow (not as a variable or "
                                          "argument); whether it is in scope is not tracked")
            builtin = not variable and (not _is_declared(node.name) or name_lower in scope_info.variable_names)
            if name_lower == "today" and builtin:
                return "datetime.date.today()"
            if name_lower == "now" and builtin:
                return "datetime.datetime.now()"
            vb_constant = _VB_CHAR_CONSTANTS.get(name_lower)
            if vb_constant is not None and not _is_declared(node.name):
                return vb_constant
            if name_lower in _VB_UNTRANSLATED_BUILTINS and not _is_declared(node.name) and not _is_argument(node.name):
                raise NotImplementedError(f"unsupported Visual Basic built-in: {node.name}")
            if scope_info is not None and name_lower in scope_info.file_info_vars and not FILE_INFO_TARGET.get():
                # 文字列にすると .NET は元のパス(ToString、run 57)だが、生成コードは FullName を持つ
                raise NotImplementedError(f"FileInfo {node.name} used as a value (only its members are converted)")
            return _canonical_name(node.name)
        head = node.name.partition(".")[0]
        if head.lower() in _DOTNET_STATIC_TYPES and not _is_declared(head):
            # 変換の無い .NET の型の静的メンバー(`DateTime.UtcNow`・`System.String.Empty` など)は、
            # 素通しすると NameError になる(実機 probe の run 25・26)。
            raise NotImplementedError(f"unsupported static member: {node.name}")
        scope = _ACTIVE_SCOPE.get()
        if scope is not None and head.lower() in scope.data_table_vars:
            # DataTable の表現は活動ごとに揃っていない(辞書行のリストなど)ので、`.Rows`・`.Columns` などを
            # 素通しすると実行時に AttributeError になる(実機 probe の run 19)。
            # 呼び出しを伴う `dt.Rows(0)` などと同じ TODO の種類にまとめる(D の道具で数えるため)。
            raise NotImplementedError(f"unsupported chained member access: .{node.name.split('.')[1]}")
        # 確かめた変換の無いメンバー(`ex.Source`・`d.Year` など)は、素通しすると実行時に AttributeError になり、
        # TODO の印も付かない(知見356)。
        raise NotImplementedError(f"unsupported member access: .{node.name.rpartition('.')[2]}")
    if isinstance(node, StringLiteral):
        return repr(node.value)
    if isinstance(node, NumberLiteral):
        if node.type_char in ("D", "F", "UL"):  # UL: 単項マイナスで Decimal になる(レビュー 4949746)
            # 生成コードは Decimal・Single を float で持つので、桁(1.50D の "1.50")や Single の丸めを再現できない(知見366)。
            raise NotImplementedError(f"Decimal/Single/ULong literal: {node.value}{node.type_char}")
        return repr(node.value)
    if isinstance(node, BoolLiteral):
        return "True" if node.value else "False"
    if isinstance(node, NothingLiteral):
        return "None"
    if isinstance(node, ArrayLiteral):
        items = ", ".join(_render_node(i) for i in node.items)
        return f"[{items}]"
    if isinstance(node, NewObject):
        return _render_new_object(node)
    if isinstance(node, InterpolatedString):
        return _render_interpolated_string(node.raw)
    if isinstance(node, Paren):
        return f"({_render_node(node.inner)})"
    if isinstance(node, UnaryOp):
        op = node.op.lower()
        if op == "not":
            # VBの`Not`はAnd/Or/Xorと同じ型依存の二重性質を持ち、Boolean
            # オペランドには論理否定、Integerオペランドにはビット反転
            # (2の補数)として働く(Microsoft Learn「Operator Precedence」
            # Logical and Bitwise Operators節)。実機(UiPath Studio Debug
            # File、Sub1.xaml、2026-11-05)で`Not 5`(Integer)を実行して
            # `-6`を確認——Pythonの`~5`と一致、`not 5`(=`False`)とは違う
            # (design/uipath_xaml_findings.md 知見45参照)。Pythonには
            # BooleanにもIntegerにも正しく働く単一演算子が無い(`~True`は
            # `-2`で論理否定と一致しない)ため、実行時にisinstanceで型を
            # 分岐するラムダを生成する。式は一度だけ評価する(副作用の
            # ある呼び出しが二重評価されないように)。
            #
            # 知見90: `Nothing`オペランドだけを`0`へ読み替えていたが
            # (知見58)、知見89(単項`-`/`+`)と全く同じ理由で文字列
            # オペランド(`CStr(Not "5")`等)は未対応のままで`~"5"`が
            # `TypeError: bad operand type for unary ~: 'str'`になる
            # ——実際に`exec()`して再現した。他の数値演算子と同じ
            # `_vb_num()`で文字列(`&H`/`&O`含む)/`Nothing`/`bool`を
            # 一貫してコンバートしてから`round()`で整数化する(`\`の
            # オペランド変換、知見54と同じ銀行丸め——Integerビット反転は
            # 整数値に対してのみ意味を持つため)。
            operand = _render_node(node.operand)
            return (
                "(lambda _x: (not _x) if isinstance(_x, bool) "
                f"else ~round({VB_NUM_HELPER_NAME}(_x)))({operand})"
            )
        if op in ("-", "+"):
            # 知見89: 単項`-`/`+`は`Nothing`オペランドだけを特別扱いして
            # いたが(知見58、`Operators.vb`の`NegateObject`/
            # `PlusObject`で`Case TypeCode.Empty: Return
            # Boxed_ZeroInteger`を確認)、文字列オペランド(数値文字列・
            # `&H`/`&O`16進8進リテラル文字列いずれも、知見49・68)は
            # 一切コンバートせず素の`-`/`+`を適用していたため
            # `TypeError: bad operand type for unary -: 'str'`で
            # クラッシュする——`CStr(-"5")`のような式で実際に再現した
            # (`"&H5"`のような16進リテラル文字列限定の問題ではなく、
            # 単純な数値文字列でも同じクラッシュを再現)。他の全ての
            # 数値演算子(`-`/`*`/`\`/`^`、知見49・68)と同じ`_vb_num()`
            # ヘルパーに統一して解消する——`_vb_num`は`bool`/`Nothing`/
            # 文字列(`&H`/`&O`含む)を一貫して数値へコンバートするため、
            # `operand`の参照が1回だけなので(以前の`Nothing`専用分岐が
            # 必要としていた、副作用の二重評価を避けるための`lambda`
            # ラップも不要になった)。
            operand = _render_node(node.operand)
            return f"{node.op}{VB_NUM_HELPER_NAME}({operand})"
        raise NotImplementedError(f"unsupported unary operator: {node.op!r}")
    if isinstance(node, FuncCall):
        return _render_func_call(node)
    if isinstance(node, ChainedAccess):
        return _render_chained_access(node)
    if isinstance(node, BinOp):
        return _render_bin_op(node)
    raise NotImplementedError(f"unsupported expression node: {node!r}")


def _render_network_credential_password(node: ChainedAccess) -> str | None:
    """知見338: 利用者名が空の `New NetworkCredential(空, x).Password`・`.SecurePassword` は x の文字列。
    生成コードは SecureString を str で持つので、どちらも `_vb_cstr(x)`(null は空文字列)。"""
    target = node.target
    if not (
        isinstance(target, NewObject)
        and target.class_name.lower() in ("networkcredential", "system.net.networkcredential")
        and not target.type_args
        and len(target.args) == 2
        and node.args is None
        and len(node.members) == 1
        and node.members[0].lower() in ("password", "securepassword")
    ):
        return None
    if _render_node(target.args[0]) != "''":
        return None
    return f"{VB_CSTR_HELPER_NAME}({_render_node(target.args[1])})"


# 知見118: `ChainedAccess`(関数呼び出し結果へのメンバ/メソッドアクセスの
# 連鎖、例: `in_Config("x").ToString.ToLower.Equals("yes")`)。確認済みの
# 安全な.NETメンバのみ対応し、未知のメンバは`# TODO`(呼び出し側の
# `_render_value_or_todo`/条件式の失敗伝播のいずれか)へ倒す——他の
# `_render_*`関数と同じ「でっち上げ回避」方針。`ToString`は`CStr`と同じ
# `VB_CSTR_HELPER_NAME`ヘルパーへ(design/uipath_vb_expression_mapping.md
# で`CStr`/`.ToString`を実質同等と整理済み)、`ToUpper`/`ToLower`/`Trim`は
# Python文字列メソッドへの直接の名前変換(いずれも.NET `String`型の
# 標準メソッドでPython `str`の対応メソッドと同じ意味論、Microsoft Learn/
# Python公式ドキュメントで確認済み)。`Equals(arg)`(1引数)は`==`比較へ
# (文字列同士の`Equals`はPythonの`==`と同じ値比較になる、.NET `String.
# Equals`の既定の序数比較とPythonの文字列`==`はいずれも単純な文字列値比較
# で一致——カルチャ依存の比較オーバーロードは未確認のため対象外)。
# 知見139: `ToUpperInvariant`/`ToLowerInvariant`(`R1zzabh/signalforge`
# の実機XAML`method.ToUpperInvariant`で発見)も同じ`upper`/`lower`へ
# 対応する——「Invariant」(カルチャ非依存)の呼称が示す違いは、トルコ語の
# `i`/`İ`のような一部言語でのカルチャ依存の大小文字変換を避ける点だが、
# Pythonの`str.upper()`/`str.lower()`はそもそもロケールを一切参照しない
# (Unicode標準の単純な大小文字マッピングのみ)仕様のため、`ToUpper`/
# `ToLower`と全く同じ変換先で意味論上の食い違いが無い。
#
# 知見146: VB.NETは識別子の大文字小文字を区別しない言語——`.Length`/
# `.length`/`.LENGTH`はいずれも同じメンバを指す(`johnowino/
# String-Manipulation-in-UIPath`の実機XAML`[strInput.length]`で発見、
# `.length`という小文字表記が実在した)。本辞書のキー・`_SAFE_BARE_
# MEMBERS`はいずれも小文字で統一し、呼び出し側(`_apply_chained_
# property`/`_apply_chained_call`/`_render_node`のIdent分岐)で比較
# 直前に`.lower()`してから調べる——`_render_func_call`の静的メソッド
# 名(`key = node.name.lower()`)は既にこの方針で実装済みだったが、
# チェーンメンバアクセス側だけ大文字小文字を区別する比較のまま取り
# 残されていた、一貫性の欠落だった。
_CHAINED_PROPERTY_TRANSLATIONS = {
    "toupper": "upper",
    "toupperinvariant": "upper",
    "tolower": "lower",
    "tolowerinvariant": "lower",
    # 知見255: `System.Diagnostics.Process.ProcessName`(`GetProcesses`の
    # `psutil.Process`出力への実機確認済みドット記法アクセス)→
    # `psutil.Process.name()`(`dump_daemon/uia_capture.py`で既に同じ
    # APIを使用済み、1:1対応)。
    "processname": "name",
}

# TimeSpan の Total*(知見 333)。小文字 → `_vb_timespan_total` の単位。
_TIMESPAN_TOTALS = {"totalmilliseconds": "Milliseconds", "totalseconds": "Seconds", "totalminutes": "Minutes",
                    "totalhours": "Hours", "totaldays": "Days"}

# 知見119/130/133/146/190: 括弧省略形の素の変数へのメンバアクセス連鎖
# (`_render_node`のIdent分岐)で、`_apply_chained_property`へそのまま
# 委ねて良いと確認済みのメンバ名(`_CHAINED_PROPERTY_TRANSLATIONS`の
# キー群とは別の、1:1の名前変換では済まない特別処理を持つもの)。
# 小文字で統一(知見146)。`fullname`(知見190、`ForEachFileX`/
# `ForEachFolderX`の`CurrentFile.FullName`——括弧無しの呼び出しのため
# このIdent分岐を通る)もここに追加しないと`_apply_chained_property`
# 側の対応が素通りされ、`CurrentFile.FullName`がそのまま出力されて
# 実行時`AttributeError`になる(実装直後にテストで発見・即修正)。
_SAFE_BARE_MEMBERS = ("tostring", "copy", "length", "fullname", "name", "count")

# 知見140: 呼び出しを伴わない静的クラスプロパティの完全修飾名(小文字化
# 済み)→Python式。`_SAFE_BARE_MEMBERS`/`_CHAINED_PROPERTY_TRANSLATIONS`
# と違い末尾セグメントだけでなく完全な名前で一致させる——`CurrentDirectory`
# のような名前は特定の静的クラス(`Environment`)の文脈でのみ安全な意味を
# 持ち、任意の変数の同名メンバだと誤認するリスクがあるため。
_STATIC_PROPERTY_TRANSLATIONS = {
    "environment.currentdirectory": "os.getcwd()",
    # 知見339: .NET の文書で Unix 以外は "\r\n"・Unix は "\n"。Python の os.linesep も文書で同じ定義。
    "environment.newline": "os.linesep",
    # 知見273: `DateAndTime.Now`/`DateTime.Now`(同じ.NET挙動を指す
    # 2つの修飾名——`Microsoft.VisualBasic.DateAndTime`モジュールと
    # `System.DateTime`構造体の静的プロパティ、両方実機で確認済みの
    # 表記ゆれ、知見257の`WriteRangeNode`docstring参照)も裸の
    # `Today`/`Now`(上記`_render_node`の`Ident`分岐)と同じ変換。
    "dateandtime.now": "datetime.datetime.now()",
    "dateandtime.today": "datetime.date.today()",
    "datetime.now": "datetime.datetime.now()",
    "datetime.today": "datetime.date.today()",
    # .NET の文書(String.Empty Field)で値は空文字列 ""。probe の run 15 の b2・b5、run 21 の classic-type で確認(知見 336)。
    "string.empty": "''",
    # .NET の文書(DateTimeOffset.ToUnixTimeMilliseconds)で 1970-01-01T00:00:00Z からのミリ秒の Int64。
    # 括弧を省いた呼び出しの形だけ。probe の run 25・26 の T0 の行と同じ桁の値(知見 337)。
    "datetimeoffset.utcnow.tounixtimemilliseconds": "(time.time_ns() // 1000000)",
}


def _render_chained_access(node: ChainedAccess) -> str:
    # 知見244: `jobj("key").ToString()`(`jobj`が`ScopeInfo.
    # json_object_vars`に登録済みのJObject/JArray添字変数、知見241)の
    # ようにインデクサ呼び出し直後に単独で`.ToString()`が続く場合、
    # 戻り値の実行時型(スカラーかコンテナか)が静的に決定不能——
    # Newtonsoft.Jsonの`JToken.ToString()`はスカラー(`JValue`)なら生の
    # 値(VBの`.ToString()`と同じ、既存の`_vb_cstr()`が正しい)だが、
    # コンテナ(`JObject`/`JArray`)なら再シリアライズしたJSONテキストを
    # 返す(`_vb_cstr()`のPython `str()`ベースの変換ではシングルクォート
    # /`True`/`False`/`None`混じりの無効なJSONになり、`DeserializeJsonArray`
    # (知見245)のような後続の`json.loads()`を壊す)——実機
    # `vajrang-b/UiPathIn30Days`の`SourceCode/2024/Projects/April
    # 2024/RandomuserMeApi/Main.xaml`で実際に
    # `JsonObject("results").ToString()`という形(`"results"`はJSON配列
    # を指す)を発見し、この食い違いに気付いた。どちらか一方を決め打ち
    # すると反対の型の場合に静かに間違ったコードを生成してしまうため、
    # でっち上げず`NotImplementedError`へ倒す(他の`_render_*`と同じ
    # 「型が静的に確定できない場合は見送る」方針)。
    scope = _ACTIVE_SCOPE.get()
    if (
        scope is not None
        and isinstance(node.target, FuncCall)
        and len(node.target.args) == 1
        and node.target.name.lower() in scope.json_object_vars
        and len(node.members) == 1
        and node.members[0].lower() == "tostring"
        and node.args in (None, ())
    ):
        raise NotImplementedError(
            f"{node.target.name}(...).ToString() on a JObject/JArray indexer "
            "result has a statically-unknown runtime type (JSON container "
            "vs. scalar) — refusing to guess between json.dumps() and str()"
        )
    if isinstance(node.target, FuncCall) and not node.target.args and node.args is None and len(node.members) == 1:
        exc_type = _render_exception_type_name(f"{node.target.name}().{node.members[0]}")
        if exc_type is not None:
            return exc_type
    credential = _render_network_credential_password(node)
    if credential is not None:
        return credential
    base = _render_node(node.target)
    members = list(node.members)
    if node.args is None:
        for member in members:
            base = _apply_chained_property(base, member)
        return base
    for member in members[:-1]:
        base = _apply_chained_property(base, member)
    last = members[-1]
    args = [_render_node(a) for a in node.args]
    if not args:
        # `.ToUpper()`等、空括弧付きの呼び出しは角括弧無しのプロパティ
        # アクセスと同じ意味論(.NETの慣習——引数無しメソッドは括弧の
        # 有無を問わず同じ)。
        return _apply_chained_property(base, last)
    return _apply_chained_call(base, last, args)


# D・d(+2 桁まで)、0 だけのカスタム書式、桁を書いた N0〜N2。桁の無い N は ja-JP が 3 桁・Invariant が 2 桁(run 54)
_NUM_FORMAT = re.compile(r"[Dd]\d{0,2}|0+|[Nn][0-2]")


def _str_literal_value(rendered: str) -> str | None:
    try:
        value = ast.literal_eval(rendered)
    except (ValueError, SyntaxError):
        return None
    return value if isinstance(value, str) else None


_STR_SEARCH_METHODS = {"indexof": "IndexOf", "lastindexof": "LastIndexOf", "startswith": "StartsWith", "endswith": "EndsWith"}


def _apply_chained_call(base: str, last: str, args: list[str]) -> str:
    """`.{last}({args})`形の、引数付き確認済みメンバメソッド呼び出し。
    `_render_chained_access`(関数呼び出し結果への連鎖、知見118)と
    `_render_func_call`の末尾フォールバック(素の変数への連鎖、知見127)
    の両方から共通で呼ばれる——どちらも「`base`は既に文字列として
    レンダリング済み、末尾セグメントだけが未確定」という同じ形に帰着
    するため。知見146: VB.NETは大文字小文字を区別しないため、比較前に
    `.lower()`する(`last`自体は元のまま——出力には使わないため無関係)。
    """
    last_lower = last.lower()
    if last_lower == "equals" and len(args) == 1:
        if base.startswith("_vb_str_chars("):
            # Char.Equals(String) は Equals(Object) が選ばれて常に偽。生成コードは Char を 1 文字の str で持つので区別できない(レビュー b2cdacc)
            raise NotImplementedError("Char.Equals")
        # Today は date(.NET では 0 時の DateTime)。datetime と date の == は常に False なので揃える(レビュー fd3c481)
        return f"_vb_equals({base}, {args[0]})"
    if last_lower == "contains" and len(args) == 1:
        # 知見133: `String.Contains(value)`(`sarvesh0718/
        # RCM-Bot-using-uipath-studio`・`harsranjan/RPA`の実機XAMLで発見、
        # いずれも`strXxx.ToLower.Contains(...)`のように`.ToLower`との
        # 連鎖で使われていた)はPythonの`in`演算子と同じ意味論
        # (部分文字列の包含判定、順序が逆になる点に注意)。
        return f"({args[0]}) in ({base})"
    if last_lower == "chars" and len(args) == 1:
        # String.Chars(i)(実機 run 56: 範囲の外は IndexOutOfRangeException、Nothing は NullReferenceException)
        return f"_vb_str_chars({base}, {args[0]})"
    if last_lower == "substring" and len(args) in (1, 2):
        # 知見144・359: String.Substring(startIndex[, length])。範囲の外は .NET が ArgumentOutOfRangeException
        # (Python のスライスは黙って切り詰め、負の位置は後ろから数えるので使わない)
        return f"_vb_substring({base}, {', '.join(args)})"
    if last_lower in ("remove", "insert"):
        scope = _ACTIVE_SCOPE.get() or ScopeInfo()
        if base.lower() in scope.indexable_vars | scope.json_object_vars | scope.data_table_vars:
            raise NotImplementedError(f"unsupported method of a Dictionary, List, array, JSON or DataTable: .{last}")
    if last_lower == "remove" and len(args) in (1, 2):
        return f"_vb_str_remove({base}, {', '.join(args)})"
    if last_lower == "insert" and len(args) == 2:
        return f"_vb_str_insert({base}, {args[0]}, {args[1]})"
    if last_lower in _STR_SEARCH_METHODS and len(args) == 1:
        # 知見144・146・361: String の IndexOf・LastIndexOf・StartsWith・EndsWith(String) はカルチャの規則の比較
        # (Python の find などは文字コードの比較)。違いが出ないと実機で確かめた文字の場合だけ、ヘルパーが Python の結果を返す
        return f"_vb_str_search({_STR_SEARCH_METHODS[last_lower]!r}, {base}, {args[0]})"
    if last_lower == "replace" and len(args) == 2:
        # 知見146: `String.Replace(oldValue, newValue)`(同上の実機XAML
        # `StrInput4.Replace("BluePrism","UIPath")`で発見)はPythonの
        # `str.replace(old, new)`と直接対応する(いずれも単純な部分文字列
        # の全置換、正規表現ではない——`Regex.Replace`は知見144で別途
        # 対応済み)。
        return f"({base}).replace({args[0]}, {args[1]})"
    if last_lower == "containskey" and len(args) == 1:
        # `Dictionary.ContainsKey(key)` はキーの有無だけを返す。Python の `in` と同じ。
        return f"({args[0]}) in ({base})"
    if last_lower in ("trimend", "trimstart", "trim") and args and all(map(_is_single_char_literal, args)):
        # TrimEnd("/"c) は末尾のその文字をすべて消す(実機 run 47 の te1)。
        chars = "".join(ast.literal_eval(a) for a in args)
        method = {"trim": "strip", "trimend": "rstrip", "trimstart": "lstrip"}[last_lower]
        return f"({base}).{method}({chars!r})"
    if last_lower == "adddays" and len(args) == 1:
        return f"_vb_add_days({base}, {args[0]})"
    if last_lower == "tostring" and len(args) == 1 and _NUM_FORMAT.fullmatch(_str_literal_value(args[0]) or ""):
        if base.lower() in (_ACTIVE_SCOPE.get() or ScopeInfo()).datetime_vars:  # "D"・"d" は日付の標準の書式
            raise NotImplementedError("DateTime.ToString with a standard date format")
        # 数値の ToString(書式)(実機 run 54、ja-JP と Invariant で同じ書式だけ)。値の型はヘルパーが実行時に調べる
        return f"_vb_num_format({base}, {args[0]})"
    if last_lower == "split" and len(args) == 1 and _is_single_char_literal(args[0]):
        # `String.Split(c)` は空要素も残す。`str.split(c)` と同じ。複数文字の文字列を
        # 渡すと VB は先頭1文字に暗黙変換するなど意味が変わるため、1文字リテラルだけ対応する。
        return f"({base}).split({args[0]})"
    raise NotImplementedError(f"unsupported chained method call: .{last}(...)")


# Char.IsWhiteSpace(Microsoft Learn): SpaceSeparator・LineSeparator・ParagraphSeparator と U+0009〜U+000D・U+0085。
# 実機 run 47: U+001C・U+001F・U+180E は消えず、U+000B〜U+000D・U+2008 は消える。
_NET_WHITESPACE = ("\t\n\x0b\x0c\r \x85\xa0\u1680" + "".join(chr(c) for c in range(0x2000, 0x200B))
                   + "\u2028\u2029\u202f\u205f\u3000")


def _is_single_char_literal(rendered: str) -> bool:
    try:
        value = ast.literal_eval(rendered)
    except (ValueError, SyntaxError):
        return False
    return isinstance(value, str) and len(value) == 1


def _apply_chained_property(base: str, member: str) -> str:
    """知見146: VB.NETは大文字小文字を区別しないため、比較前に
    `.lower()`する(`member`自体は元のまま——出力には使わないため無関係、
    `johnowino/String-Manipulation-in-UIPath`の実機XAML`[strInput.
    length]`という小文字表記で発見)。"""
    member_lower = member.lower()
    if member_lower == "tostring":
        return f"{VB_CSTR_HELPER_NAME}({base}, g=True)"  # DateTime.ToString() は 0 時でも時刻を付ける("G")
    if member_lower == "fullname":
        # 知見190: `ForEachFileX`/`ForEachFolderX`の`CurrentFile`/
        # `CurrentFolder`(実機`marcelocruzrpa/uipath-ai-skills`の
        # `PDFExtraction_Main.xaml`で`CurrentFile.FullName`という
        # 使い方を確認)は、`.NET FileInfo`/`DirectoryInfo`のリッチな
        # オブジェクトをでっち上げる代わりに絶対パス文字列そのもの
        # (`.FullName`と同じ値)として表現する——この表現なら
        # `.FullName`はそのまま`base`を返すだけで正しい。`.FullName`
        # という名前自体は`FileInfo`/`DirectoryInfo`以外の.NET型
        # (`Type`・`Assembly`等)にも存在するため、本来は型文脈が
        # 必要な変換だが、本トランスパイラの対象範囲(UI Automation/
        # ファイルシステム操作)でそれらの型が使われる実例は本調査で
        # 一度も確認していない——`.ToString`/`.Length`等の既存の
        # メンバ名限定(型を問わない)判定と同じ、確認済みの範囲での
        # 現実的なリスク判断。
        return base
    if member_lower == "copy":
        # 知見130: `DataTable.Copy()`(`Dits21/Proyecto-Sistema-RPA-...`
        # の実機XAML`dtUB92.Copy`で発見、括弧無しの呼び出し——VB.NETの
        # 引数無しメソッドは括弧省略可能という既存の慣習、知見118参照)。
        # 既存のDataTable表現(`list[dict]`、知見114/115)に対応する
        # コピーは、各行の辞書も独立させる浅いコピーのリスト内包表記
        # ——`.Copy()`を複数回呼んだ結果が元のDataTableと行データを
        # 共有しないことを保証する。
        return f"[dict(_r) for _r in {base}]"
    if member_lower == "name":
        # 知見233: `GetLastDownloadedFile`(知見233)の`File`出力——
        # `ForEachFileX`/`ForEachFolderX`(知見190)と同じ「`FileInfo`/
        # `DirectoryInfo`をでっち上げず絶対パス文字列そのものとして
        # 表現する」既存方針の延長で、`.Name`(ファイル名のみ、
        # ディレクトリ部分を除く)は`os.path.basename()`に対応する。
        return f"os.path.basename({base})"
    if member_lower in ("length", "count"):
        # 知見133: `Directory.GetFiles(path).Length`(`dexbob/RPA_Example`
        # の実機XAML、`.Length`は括弧省略形)。配列(`String()`等)・文字列
        # (`String.Length`)いずれも.NETでは文字数/要素数を返す`Length`
        # プロパティで、Pythonの`len()`に同じ意味論で直接対応する
        # ——型による分岐は不要。
        # 知見241: `.Count`(`ICollection`系——`JArray`/`List<T>`/
        # `Dictionary<K,V>`等——の要素数、`base64ai/uipath-samples`の
        # 実機XAML`formattedJson("matches").Count`で発見)も`.Length`と
        # 同じ`len()`に対応する——`Length`は配列、`Count`はジェネリック
        # コレクションという.NET側の呼び分けの違いはあるが、いずれも
        # Pythonの`len()`が持つ単一の「要素数」概念に集約される。
        return f"len({base})"
    if member_lower == "message":
        # `.Message` は例外型と分かっている変数だけ。Python の例外は `str(e)` がメッセージ。
        scope = _ACTIVE_SCOPE.get()
        if scope is not None and base.lower() in scope.exception_vars:
            return f"str({base})"
    if member_lower in ("first", "last"):
        # LINQ `.First` / `.Last`(引数無し)。空なら .NET も Python も例外になる。
        # shortcut: 呼び出し結果への連鎖(`x.Split(...).Last`)だけで使う。Dictionary へ
        # 適用すると KeyValuePair でなく KeyError になるため、裸の変数には広げない。
        return f"({base})[{0 if member_lower == 'first' else -1}]"
    if member_lower in ("trim", "trimend", "trimstart"):
        # String.Trim() は Char.IsWhiteSpace の文字を消す(Python の strip() は \x1c〜\x1f も消す。実機 run 47)。
        return f"_vb_{member_lower[:4]}{'_' + member_lower[4:] if member_lower[4:] else ''}({base})"
    if member_lower in _TIMESPAN_TOTALS:
        return f"{VB_TIMESPAN_TOTAL_HELPER_NAME}({base}, {_TIMESPAN_TOTALS[member_lower]!r})"
    if member_lower in _CHAINED_PROPERTY_TRANSLATIONS:
        return f"{base}.{_CHAINED_PROPERTY_TRANSLATIONS[member_lower]}()"
    raise NotImplementedError(f"unsupported chained member access: .{member}")


def _split_interpolated_string(raw: str) -> list[tuple[str, str]]:
    """文字列補間`$"...{expr}..."`(`raw`は`$"`〜閉じ`"`まで全体)を、
    リテラルテキスト区間と`{expr}`区間の列へ分解する(知見65、公式
    ドキュメント「Interpolated Strings」で確定)。

    VBの文字列補間の構文は`{{`/`}}`がリテラルの`{`/`}`(ダブらせて
    エスケープ)、`{expr[,field-width][:format-string]}`が補間式——公式の
    例`$"{name} is {age:D3} year{If(age = 1, "", "s")} old."`が示す通り、
    `{expr}`の中には**エスケープ無しの通常のVB文字列リテラル**(`""`/
    `"s"`)がネストしうる。`{`の後、ネストした文字列リテラルの外側
    (トップレベル)で最初に現れる`,`/`:`/`}`を区切りとして扱うことで、
    単純な正規表現やLarkのレクサでは崩れるこのネスト構造を手書きの
    状態機械で正しく分解する。`,field-width`/`:format-string`が実際に
    見つかった場合は、VBの書式指定子をPython側へ正確に対応させる
    確証が無いため(でっち上げを避け)サポート対象外として
    `NotImplementedError`を送出する——プレーンな`{expr}`補間のみ対応する。
    """
    assert raw.startswith('$"') and raw.endswith('"')
    body = raw[2:-1]
    segments: list[tuple[str, str]] = []
    buf: list[str] = []
    i = 0
    n = len(body)
    while i < n:
        c = body[i]
        if c == "{" and i + 1 < n and body[i + 1] == "{":
            buf.append("{")
            i += 2
            continue
        if c == "}" and i + 1 < n and body[i + 1] == "}":
            buf.append("}")
            i += 2
            continue
        if c == "{":
            if buf:
                segments.append(("text", "".join(buf)))
                buf = []
            depth_paren = 0
            in_quote = False
            j = i + 1
            start = j
            format_colon_idx: int | None = None
            comma_idx: int | None = None
            while j < n:
                cj = body[j]
                if in_quote:
                    if cj == '"':
                        if j + 1 < n and body[j + 1] == '"':
                            j += 2
                            continue
                        in_quote = False
                    j += 1
                    continue
                if cj == '"':
                    in_quote = True
                elif cj == "(":
                    depth_paren += 1
                elif cj == ")":
                    depth_paren -= 1
                elif cj == "}" and depth_paren == 0:
                    break
                elif cj == ":" and depth_paren == 0 and format_colon_idx is None:
                    format_colon_idx = j
                elif (
                    cj == ","
                    and depth_paren == 0
                    and comma_idx is None
                    and format_colon_idx is None
                ):
                    comma_idx = j
                j += 1
            if j >= n:
                raise NotImplementedError(
                    f"unterminated interpolated expression in: {raw!r}"
                )
            if format_colon_idx is not None or comma_idx is not None:
                raise NotImplementedError(
                    "interpolated string field-width/format-string "
                    f"(e.g. {{expr:format}}) is not yet supported: {raw!r}"
                )
            expr_text = body[start:j]
            segments.append(("expr", expr_text))
            i = j + 1
            continue
        buf.append(c)
        i += 1
    if buf:
        segments.append(("text", "".join(buf)))
    return segments


def _render_interpolated_string(raw: str) -> str:
    """`_split_interpolated_string()`で分解した各区間を、Pythonの`+`
    連結式へレンダリングする(知見65)。f-string(`f"..."`)ではなく明示的な
    `+`連結を選んだ理由は2つ: (1) `{expr}`内のVB式を`repr()`した結果が
    ダブルクォート文字列になりうる(例: アポストロフィを含む文字列)ため、
    f-stringのクォート文字と衝突しPython 3.11以前では構文エラーになる
    リスクがある。(2) f-stringの`{expr}`はPythonの素の`str()`で書式化する
    が、VBの文字列補間は実際には`CStr`/`&`と同じ書式規則(知見46)に
    従うため、`_vb_cstr()`を明示的に挟む方がより正確。各`{expr}`は
    `parse_vb_expr()`で構文木へ変換してから`_render_node()`で再帰的に
    レンダリングする(ネストした補間式自体は想定していない——VBの公式
    構文上も`{expr}`の中にさらに`$"..."`を書く例は見当たらない)。
    """
    segments = _split_interpolated_string(raw)
    parts: list[str] = []
    for kind, value in segments:
        if kind == "text":
            if value:
                parts.append(repr(value))
            continue
        inner_node, _consumed = parse_vb_expr(value)
        if inner_node is None:
            raise NotImplementedError(
                f"could not parse interpolated expression {value!r} in: {raw!r}"
            )
        rendered = _render_node(inner_node)
        parts.append(f"{VB_CSTR_HELPER_NAME}({rendered}, g=True)")  # 補間は ToString と同じ("G")
    if not parts:
        return repr("")
    return " + ".join(parts)


def _parse_vb_hex_or_oct_str(text: str) -> int | None:
    """文字列が`&H`/`&O`16進・8進リテラル形式(`Microsoft.VisualBasic.
    CompilerServices.Utils.IsHexOrOctValue`、知見67)に該当するかを判定し、
    該当する場合はその整数値を返す(該当しなければ`None`)。先頭の半角/
    全角空白をスキップした後、`&`+`H`/`O`(大文字小文字区別無し)+1文字
    以上の数字が続く場合のみ該当する——`VB_CDBL_HELPER_SOURCE`/
    `VB_BOOL_HELPER_SOURCE`(ランタイム生成コード側、自己完結の都合で
    同じロジックを埋め込んでいる)と同じ規則。"""
    stripped = text.strip()
    if len(stripped) < 3 or stripped[0] != "&" or stripped[1].lower() not in "ho":
        return None
    base = 16 if stripped[1].lower() == "h" else 8
    return int(stripped[2:], base)


def _vb_cbool_of_string_literal(text: str) -> bool:
    """VBの`CBool`は文字列引数を`"True"`/`"False"`(大文字小文字区別無し)と
    認識するか、さもなくば数値として評価して非ゼロかどうかで判定する——
    それ以外の文字列は実行時に型不一致例外になる(参考: O'Reilly VB.NET
    言語リファレンス、.NET公式ランタイムソース`BooleanType.FromString`)。
    Pythonの`bool(文字列)`は空文字列以外は常に`True`になり挙動が違う
    (例: `bool("False")`は`True`、知見42と同じ種類の食い違い)ため、
    リテラル文字列の場合はコード生成時に実際の変換結果を確定させて
    そのまま埋め込む(`_render_func_call`参照)。"""
    normalized = text.strip().lower()
    if normalized == "true":
        return True
    if normalized == "false":
        return False
    hex_or_oct = _parse_vb_hex_or_oct_str(text)
    if hex_or_oct is not None:
        # `&H`/`&O`リテラル文字列(知見67)は`ParseDouble`を経由せず直接
        # 整数として判定される——`_vb_bool`(知見60)のランタイム版と
        # 同じ規則にコード生成時のこちらも揃える。
        return hex_or_oct != 0
    try:
        # 桁区切りのコンマは実際に受理される(`ParseDouble`の
        # `NumberStyles.AllowThousands`、知見52で確定)——`_vb_bool`
        # (知見60)側のランタイム版は既にコンマを除去しているため、
        # コード生成時のこちらのリテラル専用判定でも同じ規則に揃える
        # (知見63、揃えないと`CBool("1,234")`のようなリテラルだけが
        # 不要に`NotImplementedError`になってしまう不整合だった)。
        return float(normalized.replace(",", "")) != 0
    except ValueError:
        raise NotImplementedError(
            f"CBool({text!r}): not 'True'/'False' or numeric — VB would raise "
            "a type-mismatch exception at runtime, refusing to guess the result"
        ) from None


# 知見148: `New ClassName(arg)`(`Throw.Exception`属性で発見、
# `Manyakarthik/210701152-CS19P21-ARPA`)で確認済みの、安全にPython組込み
# 例外へ対応できるクラス名(完全修飾名・短縮形いずれも小文字化して比較)。
# いずれも`Exception(message)`と同じ1引数コンストラクタ形のみ実機確認済み
# ——他のクラス名(カスタム例外型等)は意味論を推測できないため対象外。
_NEW_OBJECT_CLASSES = {
    "exception",
    "system.exception",
}

# 知見358: 1 引数(メッセージ)のコンストラクタで作る .NET の例外。Message はその文字列(Microsoft Learn の各クラスの
# コンストラクタ。ArgumentException は ParamName が Nothing なら Message に足さない)。型の名前(GetType.Name)を
# 保つため Exception に潰さず同じ名前のクラスにする。継承は .NET と同じ。
_NET_EXCEPTION_CLASSES = {
    "applicationexception": "ApplicationException",
    "systemexception": "SystemException",
    "argumentexception": "ArgumentException",
}
NET_EXCEPTION_CLASSES_SOURCE = """\
class _VbUnconverted(BaseException):  # 生成した TryCatch(except Exception)に捕まらずに止める(知見358 のレビュー)
    pass


class _VbException(Exception):
    def __init__(self, message):
        if not isinstance(message, str):  # Nothing なら .NET は既定の文(Exception of type ... was thrown.)。測っていない
            raise _VbUnconverted("New " + type(self).__name__ + " with a message that is not a String")
        super().__init__(message)


class ApplicationException(_VbException):
    pass


class SystemException(_VbException):
    pass


class ArgumentException(SystemException):
    pass
"""

# 型の名前を返してよい例外: 上のクラスと BusinessRuleException。Python の組み込みの例外は、生成コードの活動
# (Verify Expression など)や変換したヘルパーが投げたもので、.NET の型と対応しない。
VB_EXCEPTION_TYPE_NAME_HELPER_SOURCE = """\
def _vb_exception_type_name(ex):
    class _VbUnconvertedTypeName(BaseException):  # Catch の中で呼ぶので、外側の TryCatch に捕まらずに止める
        pass
    name = type(ex).__name__
    if name not in ("ApplicationException", "SystemException", "ArgumentException", "BusinessRuleException") \\
            or type(ex).__module__ != __name__:
        raise _VbUnconvertedTypeName("GetType.Name of a " + name + " (no matching .NET exception type)")
    return name
"""


def _render_exception_type_name(name: str) -> str | None:
    """例外の変数の `ex.GetType.Name`・`ex.GetType().Name`(知見358)。"""
    head, _, rest = name.partition(".")
    scope = _ACTIVE_SCOPE.get()
    if scope is None or head.lower() not in scope.exception_vars or rest.lower() not in ("gettype.name", "gettype().name"):
        return None
    return f"_vb_exception_type_name({_canonical_name(head)})"


# 引数無しの総称コレクション構築。空の dict / list と同じ意味。
_NEW_EMPTY_COLLECTIONS = {
    "dictionary": "{}",
    "system.collections.generic.dictionary": "{}",
    "list": "[]",
    "system.collections.generic.list": "[]",
}


# UiPath の BusinessRuleException(業務例外)。REFramework は Catch でこれと
# System.Exception を分けて扱うため、Exception に潰さず専用クラスとして生成する。
BUSINESS_RULE_EXCEPTION_NAME = "BusinessRuleException"
BUSINESS_RULE_EXCEPTION_SOURCE = """\
class BusinessRuleException(Exception):
    pass
"""


_INT_RANGES = {"byte": (0, 255), "short": (-2**15, 2**15 - 1), "int16": (-2**15, 2**15 - 1),
               "integer": (-2**31, 2**31 - 1), "int32": (-2**31, 2**31 - 1),
               "long": (-2**63, 2**63 - 1), "int64": (-2**63, 2**63 - 1)}


def _initializer_item_fits(item: ExprNode, type_name: str) -> bool:
    """項目が要素の型のまま入る(変換が要らない)と字面から分かるか(知見371)。分からない項目は変換しない。"""
    t = type_name.lower().removeprefix("system.")
    if t == "object":
        return True
    if t == "string":
        scope = get_active_scope()
        return isinstance(item, (StringLiteral, NothingLiteral)) or (
            isinstance(item, Ident) and scope is not None and item.name.lower() in scope.string_vars)
    if t == "boolean":
        return isinstance(item, BoolLiteral)
    if t in _INT_RANGES:
        lo, hi = _INT_RANGES[t]
        if isinstance(item, UnaryOp) and item.op == "-" and isinstance(item.operand, NumberLiteral):
            item = NumberLiteral(-item.operand.value, item.operand.type_char)
        return (isinstance(item, NumberLiteral) and not item.type_char and isinstance(item.value, int)
                and lo <= item.value <= hi)
    return False


def _render_collection_initializer(node: NewObject, key: str) -> str:
    """`New List(Of T) From {a, b}` → `[a, b]`、`New Dictionary(Of K, V) From {{k, v}}` → `{k: v}`(知見371)。
    初期化子は項目ごとに Add を呼ぶ。Dictionary.Add は同じキーで例外なので、キーは重ならないリテラルだけにする。"""
    items = node.from_items
    if key in ("list", "system.collections.generic.list") and len(node.type_args) == 1:
        # `{x}` の項目は Add の引数の並び(配列ではない。レビュー: List(Of Object) From {{1}} は [1])
        if any(isinstance(i, ArrayLiteral) for i in items) or not all(_initializer_item_fits(i, node.type_args[0]) for i in items):
            raise NotImplementedError(f"New List(Of {node.type_args[0]}) From {{...}} with an item whose type is not known")
        return "[" + ", ".join(_render_node(i) for i in items) + "]"
    if key in ("dictionary", "system.collections.generic.dictionary") and len(node.type_args) == 2:
        k_type, v_type = node.type_args
        pairs, seen = [], set()
        for i in items:
            if not (isinstance(i, ArrayLiteral) and len(i.items) == 2):
                raise NotImplementedError("New Dictionary(...) From {...} with an item that is not {key, value}")
            k, v = i.items
            if isinstance(k, NothingLiteral) or not isinstance(k, (StringLiteral, NumberLiteral)) or k.value in seen \
                    or not _initializer_item_fits(k, k_type) or not _initializer_item_fits(v, v_type):
                raise NotImplementedError("New Dictionary(...) From {...} with a key that is not a distinct literal, "
                                          "or a value whose type is not known")
            seen.add(k.value)
            pairs.append(f"{_render_node(k)}: {_render_node(v)}")
        return "{" + ", ".join(pairs) + "}"
    raise NotImplementedError(f"New {node.class_name}(Of ...) From {{...}} is not a confirmed collection type")


def _render_new_object(node: NewObject) -> str:
    key = node.class_name.lower()
    if key in ("businessruleexception", "uipath.core.activities.businessruleexception") and len(node.args) == 1:
        return f"{BUSINESS_RULE_EXCEPTION_NAME}({_render_node(node.args[0])})"
    if node.from_items is not None:
        return _render_collection_initializer(node, key)
    if node.type_args:
        if key in _NEW_EMPTY_COLLECTIONS:
            return _NEW_EMPTY_COLLECTIONS[key]
        raise NotImplementedError(f"New {node.class_name}(Of ...) is not a confirmed collection type")
    if key.removeprefix("system.") in _NET_EXCEPTION_CLASSES and len(node.args) == 1:
        return f"{_NET_EXCEPTION_CLASSES[key.removeprefix('system.')]}({_render_node(node.args[0])})"
    if key in ("fileinfo", "system.io.fileinfo") and len(node.args) == 1:
        return f"_net_file_info({_render_node(node.args[0])})"  # FullName の文字列(知見368)
    if key in _NEW_OBJECT_CLASSES and len(node.args) == 1:
        # Pythonの組込み`Exception`も.NETの`Exception`
        # と同じ「1引数=メッセージ文字列」のコンストラクタ形を持つため、
        # 直接対応する。
        return f"Exception({_render_node(node.args[0])})"
    raise NotImplementedError(
        f"New {node.class_name}(...) is not a confirmed-safe exception "
        "constructor — refusing to guess the semantics of an unconfirmed class"
    )


VB_FLOOR_HELPER_NAME = "_vb_math_floor"
VB_FLOOR_HELPER_SOURCE = """\
def _vb_math_floor(value):
    from decimal import Decimal, ROUND_FLOOR
    import math

    if isinstance(value, Decimal) and value.is_finite():
        return value.to_integral_value(rounding=ROUND_FLOOR)
    if isinstance(value, float):
        if value == 0.0 or not math.isfinite(value):
            return value
        return float(math.floor(value))
    # VB は Integer/Long を Decimal と Double のどちらにも暗黙に広げられ、
    # Decimal は Double へ広げられるのでより限定的な Decimal の版が選ばれる
    # (コードレビューの指摘、2026-12-01)。bool は VB の Boolean で、
    # 数値として扱わない。
    if isinstance(value, int) and not isinstance(value, bool):
        return Decimal(value)
    raise TypeError("Math.Floor requires a Double, Decimal or integer")
"""


# Char.IsX(c) の Unicode の分類(Microsoft Learn、実機 run 56 で BMP の全文字を .NET 10 と比べた)。IsWhiteSpace は下の制御文字も
_CHAR_IS = frozenset({"char.isupper", "char.islower", "char.isdigit", "char.isletter", "char.isletterordigit", "char.isnumber",
                      "char.ispunctuation", "char.iswhitespace"})


# TimeSpan.FromX(Double) の 1 単位の tick(100 ns)の数(実機 run 55)
_TIMESPAN_TICKS = {"timespan.fromdays": 864_000_000_000, "timespan.fromhours": 36_000_000_000,
                   "timespan.fromminutes": 600_000_000, "timespan.fromseconds": 10_000_000, "timespan.frommilliseconds": 10_000}


def _renders_as_chars(node: ExprNode) -> bool:
    """String.Chars(`s.Chars(i)`・String の変数の `s(i)`)の Char か。"""
    if not isinstance(node, (FuncCall, ChainedAccess)):
        return False
    try:
        return _render_node(node).startswith("_vb_str_chars(")
    except NotImplementedError:
        return False


def _render_func_call(node: FuncCall) -> str:
    key = node.name.lower()
    # `System.IO.File.Exists` / `System.Convert.ToInt32` を短縮形と同じ表で引く。
    for qualifier in ("system.io.", "system."):
        if key.startswith(qualifier) and key[len(qualifier):].split(".")[0] in (
            "file", "directory", "path", "convert", "timespan", "char"
        ):
            key = key[len(qualifier):]
            break
    if (key.startswith("convert.") or key in ("cint", "clng", "cshort", "cbyte", "cdbl", "csng", "cdec", "cbool", "cdate", "len")) \
            and any((isinstance(a, StringLiteral) and a.char)
                    or (isinstance(a, FuncCall) and a.name.lower() in ("chrw", "chr", "convert.tochar"))
                    or _renders_as_chars(a)
                    for a in node.args):
        # Char は文字コードとして変わる(Convert.ToInt32("5"c) は 53)。1 文字の文字列としては描かない(レビュー)
        # Len(Char) は 2(Char の大きさ)。s(i)・s.Chars(i) の Char も同じ(知見369 のレビュー)
        raise NotImplementedError(f"{node.name} of a Char")
    # CType の第 2 引数は型名で、値としては描かない(知見255、下の ctype の分岐で捨てる)。
    args = ["" if key == "ctype" and index == 1 else _render_node(a) for index, a in enumerate(node.args)]
    if key == "chrw" and len(node.args) == 1 and isinstance(node.args[0], NumberLiteral):
        # Microsoft Learn「Strings.ChrW」: 文字コード(0〜65535)の文字。負の値・式の引数は変換しない。
        code = node.args[0].value
        if isinstance(code, int) and 0 <= code <= 0xFFFF:
            return repr(chr(code))
    if key == "convert.toint32" and len(args) == 1:
        return f"{NET_TO_INT32_HELPER_NAME}({args[0]})"
    if key == "convert.toboolean" and len(args) == 1:
        return f"{NET_TO_BOOLEAN_HELPER_NAME}({args[0]})"
    if key == "convert.todouble" and len(args) == 1:
        return f"_net_to_double({args[0]})"
    if key in _CHAR_IS and len(args) == 1:
        return f"_net_char_is({node.name.rpartition('.')[2]!r}, {args[0]})"
    if key in _TIMESPAN_TICKS and len(args) == 1:
        return f"_vb_timespan_from({args[0]}, {_TIMESPAN_TICKS[key]})"
    if key == "file.exists" and len(args) == 1:
        # .NET は null / 空文字 / ディレクトリで False。`or ""` で None を TypeError にしない。
        return f'os.path.isfile({args[0]} or "")'
    if key in ("math.floor", "system.math.floor"):
        if len(args) != 1:
            raise NotImplementedError("Math.Floor expects exactly 1 argument")
        return f"{VB_FLOOR_HELPER_NAME}({args[0]})"
    if key == "cstr":
        if len(args) != 1:
            raise NotImplementedError("CStr expects exactly 1 argument")
        return f"{VB_CSTR_HELPER_NAME}({args[0]})"
    if key == "cint":
        # VBの`CInt`は切り捨てではなく四捨五入(銀行丸め/round-half-to-even、
        # 知見42の`Mod`/`\`と同じ系統の「公式ドキュメントで確定した値の
        # 食い違い」)——Pythonの`round()`も単一引数ではデフォルトで
        # round-half-to-evenなので、公式ドキュメント記載例(0.5→0、1.5→2、
        # 2.5→2)とPythonの`round()`の挙動が一致することを確認済み
        # (単純な`int()`は切り捨てで食い違う、例: `int(1.5)`は`1`)。
        # `.NETランタイム本体のソース(`Conversions.vb`のToInteger、知見52の
        # CDbl確認時に同じファイルで発見、知見53参照)によれば`CInt`の
        # 文字列/オブジェクト両オーバーロードも先頭で`Nothing`→`0`を処理し、
        # 文字列引数は`CDbl`と全く同じ`ParseDouble`(桁区切り受理)経由で
        # Doubleへ変換してから丸める——単純な`float(x)`では`Nothing`で
        # `TypeError`、桁区切り文字列で`ValueError`になり食い違うため、
        # 既に`Nothing`/桁区切り/Boolean(`True→-1`)を正しく扱う`_vb_cdbl()`
        # (知見52)を経由させる。
        if len(args) != 1:
            raise NotImplementedError("CInt expects exactly 1 argument")
        return f"round({VB_CDBL_HELPER_NAME}({args[0]}))"
    if key == "cbool":
        if len(args) != 1:
            raise NotImplementedError("CBool expects exactly 1 argument")
        arg_node = node.args[0]
        if isinstance(arg_node, StringLiteral):
            return repr(_vb_cbool_of_string_literal(arg_node.value))
        # リテラル文字列以外(変数参照・関数呼び出し等)は実行時の型が
        # コード生成時には分からない——以前は`bool(x)`(Python素の真偽値
        # 判定)を使っており、文字列型なら`_vb_cbool_of_string_literal`と
        # 同じ理由で誤りうる既知の限界として記録していた(例:
        # `CBool(someVar)`で`someVar`が`"False"`/`"0"`を保持する場合、
        # `bool("False")`は`True`になり食い違う)。知見60・61で導入した
        # `_vb_bool()`(`_vb_cbool_of_string_literal`と同じ文字列判定
        # ロジックをランタイム版にしたもの、`Nothing`/桁区切りも対応)
        # がこの限界を解消するため、知見62でこちらに切り替えた。
        return f"{VB_BOOL_HELPER_NAME}({args[0]})"
    if key == "cdbl":
        if len(args) != 1:
            raise NotImplementedError("CDbl expects exactly 1 argument")
        return f"{VB_CDBL_HELPER_NAME}({args[0]})"
    if key == "ctype":
        # 知見255: `CType(expr, Type)`(`ozhazdayt/CommentClassifyR`等の
        # 実機XAML`CType(currentProcess, System.Diagnostics.Process)`で
        # 発見、`GetProcesses`→`KillProcess.Process`間のループ変数の
        # 明示的型キャスト)。Pythonは動的型付けのため、型キャスト自体は
        # 実行時の値を一切変えない恒等操作——第2引数(型名、`Ident`として
        # 構文解析される完全修飾名、例`System.Diagnostics.Process`)は
        # 無視し、第1引数(キャスト対象の値)をそのまま返す。
        if len(args) != 2:
            raise NotImplementedError("CType expects exactly 2 arguments")
        return args[0]
    if key == "isnothing":
        if len(args) != 1:
            raise NotImplementedError("IsNothing expects exactly 1 argument")
        return f"({args[0]} is None)"
    if key == "string.isnullorempty":
        if len(args) != 1:
            raise NotImplementedError("String.IsNullOrEmpty expects exactly 1 argument")
        return f"(not ({args[0]}))"
    if key == "string.concat":
        # 知見146: `String.Concat(a, b, c, ...)`(`johnowino/
        # String-Manipulation-in-UIPath`の実機XAML`String.Concat("1",
        # "B","3","A")`で発見)は各引数を暗黙的に`ToString`してから連結
        # する——VBの`&`演算子(知見46の`_vb_cstr`)と全く同じ変換規則の
        # ため、同じヘルパーで各引数を文字列化してから`+`で連結する。
        if len(args) < 1:
            raise NotImplementedError("String.Concat expects at least 1 argument")
        # 引数は Object として渡り ToString() されるので、日時は 0 時でも "G"(知見349 のレビュー)。
        joined = " + ".join(f"{VB_CSTR_HELPER_NAME}({a}, g=True)" for a in args)
        return joined
    if key == "string.isnullorwhitespace":
        # 知見134: `String.IsNullOrWhiteSpace(value)`(`Ray-Tel/CICDtest`
        # の実機XAML`String.IsNullOrWhiteSpace(in_ConfValueExpectedResult)`
        # で発見)。`null`・空文字列・空白のみの文字列いずれも`True`を
        # 返す——`(arg or '').strip()`が`None`も空文字列に正規化した上で
        # 前後の空白を取り除くため、結果が空になるかどうかで同じ判定が
        # 再現できる。
        if len(args) != 1:
            raise NotImplementedError("String.IsNullOrWhiteSpace expects exactly 1 argument")
        return f"(not ({args[0]} or '').strip())"
    if key == "file.readallbytes":
        # 知見130: `System.IO.File.ReadAllBytes(path)`(`Dits21/
        # Proyecto-Sistema-RPA-...`の実機XAML`file.ReadAllBytes(...)`で
        # 発見)。1引数の確認済み形のみ`open(path, 'rb').read()`へ対応
        # (返り値はPythonの`bytes`、.NETの`Byte()`に対応する)。
        if len(args) != 1:
            raise NotImplementedError("File.ReadAllBytes expects exactly 1 argument")
        return f"open({args[0]}, 'rb').read()"
    if key == "regex.replace":
        # 知見144: `System.Text.RegularExpressions.Regex.Replace(input,
        # pattern, replacement)`(`vermilion9312/RegularExpression`の
        # 実機XAML`Regex.Replace(str, pattern, "******")`で発見)。3引数
        # の確認済み形のみ対応——.NETとPythonの正規表現記法(`\d`等の
        # 基本的な文字クラス・量指定子・アンカー)は共通部分が広く、
        # 確認済みの実例(`\d{6}$`)はそのままPythonの`re`モジュールでも
        # 同じ意味を持つ。引数の並び順が異なる点に注意——.NETは
        # `(input, pattern, replacement)`、Pythonの`re.sub`は`(pattern,
        # repl, string)`。既知の限界: 名前付きキャプチャグループの記法
        # (.NET`(?<name>...)`/Python`(?P<name>...)`)等、.NET固有の正規
        # 表現構文を使う場合は食い違う可能性があるが、未確認のため
        # 対応は見送る(確認済みの基本構文のみを想定)。
        if len(args) != 3:
            raise NotImplementedError("Regex.Replace expects exactly 3 arguments")
        return f"re.sub({args[1]}, {args[2]}, {args[0]})"
    if key == "convert.todatetime":
        # 知見143: `Convert.ToDateTime(value)`(`KeerthikaBaskar/
        # 220701126-RPA-LAB`の実機XAML`Convert.ToDateTime(str_Date).
        # ToString`で発見)。`Convert.ToDateTime(String)`は.NETの
        # 現在のカルチャの日付書式規則に依存した解析(カルチャ非依存の
        # 固定書式は無い)で、実行環境のロケール次第で解釈が変わりうる
        # ——Pythonの`datetime.strptime`は明示的な書式文字列が必要で、
        # 元の文字列がどの書式か(`"08/26/2021"`はMM/dd/yyyyかdd/MM/yyyy
        # か)を実機データだけから確定できないため、推測せず明示的に
        # `# TODO`へ倒す(このTier1分岐を設けた理由は、`_render_func_call`
        # 末尾の素の変数連鎖フォールバックへ誤って落ちると`.ToDateTime`
        # を`Convert`という変数へのメソッド呼び出しと誤認した分かりにく
        # いエラーメッセージになってしまうため——診断メッセージの品質
        # のみを改善する変更で、変換ロジックは追加しない)。
        raise NotImplementedError(
            "Convert.ToDateTime(value) depends on the current culture's date "
            "format, which cannot be determined from static analysis — "
            "refusing to guess the format string"
        )
    if key == "file.getlastwritetime":
        # 知見142: `System.IO.File.GetLastWriteTime(path)`
        # (`CarmenTheodoraCraciun/DailyMealWithGroceryList`の実機XAML
        # `File.GetLastWriteTime("./recepies.json")`で発見)。1引数の
        # 確認済み形のみ、ファイルの最終更新時刻(ローカル時刻、.NETの
        # 既定動作)を`datetime.datetime`として返す`datetime.
        # fromtimestamp(os.path.getmtime(path))`へ対応する——
        # `os.path.getmtime`もローカルのタイムゾーンでの秒数を返すため
        # 変換先の意味論が一致する。
        if len(args) != 1:
            raise NotImplementedError("File.GetLastWriteTime expects exactly 1 argument")
        return f"datetime.datetime.fromtimestamp(os.path.getmtime({args[0]}))"
    if key == "convert.tobase64string":
        # 知見130: `System.Convert.ToBase64String(Byte())`(同上の実機
        # XAML`convert.ToBase64String(...)`で発見)。1引数の確認済み形の
        # みPythonの`base64.b64encode(bytes).decode('ascii')`へ対応——
        # .NETは`String`を返すため`.decode('ascii')`で文字列化まで揃える
        # (Base64はASCII文字集合のみを使うため安全)。
        if len(args) != 1:
            raise NotImplementedError("Convert.ToBase64String expects exactly 1 argument")
        return f"base64.b64encode({args[0]}).decode('ascii')"
    if key == "path.getfilenamewithoutextension":
        # 知見130: `System.IO.Path.GetFileNameWithoutExtension(path)`
        # (同上の実機XAML`path.GetFileNameWithoutExtension(...)`で発見)。
        # 1引数の確認済み形のみ`os.path.splitext(os.path.basename(path))[0]`
        # へ対応する。
        if len(args) != 1:
            raise NotImplementedError(
                "Path.GetFileNameWithoutExtension expects exactly 1 argument"
            )
        return f"_vb_path_stem({args[0]})"  # 実機 run 57 で .NET と同じ(知見368)。splitext は .bashrc・... で違う
    if key == "path.combine":
        # 知見134: `System.IO.Path.Combine(path1, path2, ...)`
        # (`Ray-Tel/CICDtest`の実機XAML`Path.Combine("Tests\Cache\",
        # targetFile+"_2-2_Extraction"+".json")`で発見)。.NET版は2〜4
        # 個の固定オーバーロード+`params`配列版を持つが、いずれも
        # 「N個のパス片を順に連結する」という同じ意味論——Pythonの
        # `os.path.join(*paths)`も同じ可変長引数の連結ユーティリティで、
        # 後続の引数が絶対パスの場合にそれ以前を無視する挙動も共通して
        # いる(.NET公式ドキュメント確認済み)ため、引数個数による
        # 意味論の違いが無く2個以上なら安全に対応できる。
        if len(args) < 2:
            raise NotImplementedError("Path.Combine expects at least 2 arguments")
        joined = ", ".join(args)
        return f"os.path.join({joined})"
    if key == "directory.exists":
        # 知見134: `System.IO.Directory.Exists(path)`(`manju1201/
        # RPA_UiPath`の実機XAML`Directory.Exists(ScreenshotFileInfo.
        # DirectoryName)`で発見)。1引数の確認済み形のみ`os.path.isdir
        # (path)`へ対応する。
        if len(args) != 1:
            raise NotImplementedError("Directory.Exists expects exactly 1 argument")
        return f"os.path.isdir({args[0]})"
    if key == "directory.getfiles":
        # 知見133: `System.IO.Directory.GetFiles(path)`(`dexbob/
        # RPA_Example`の実機XAML`Directory.GetFiles(Str_OutputFolder)`で
        # 発見)。1引数(検索パターン・再帰オプション省略)の確認済み形は
        # 指定ディレクトリ直下のファイルのみ(サブディレクトリは含まない、
        # .NETの既定動作)をフルパスで列挙するリスト内包表記へ対応する。
        #
        # 知見134: 2引数形(`searchPattern`付き、`aimannoor17/
        # UiPath-Automation-Projects`の実機XAML`Directory.GetFiles(
        # "samples/scanned-reports","*.pdf")`で発見)も対応——.NETの
        # `*`/`?`ワイルドカード構文はPythonの`glob`モジュールと同じ記法
        # のため`glob.glob`を使い、結果をディレクトリも含めてしまう
        # 可能性があるため`os.path.isfile`で絞り込む(1引数形と同じ
        # 「ファイルのみ」という契約を保つ)。再帰オプション(第3引数)は
        # 未確認のため対象外。
        if len(args) == 1:
            return (
                f"[os.path.join({args[0]}, _n) for _n in os.listdir({args[0]}) "
                f"if os.path.isfile(os.path.join({args[0]}, _n))]"
            )
        if len(args) == 2:
            return (
                f"[_p for _p in glob.glob(os.path.join({args[0]}, {args[1]})) "
                "if os.path.isfile(_p)]"
            )
        raise NotImplementedError("Directory.GetFiles expects 1 or 2 arguments")
    if key == "len":
        # 知見127: `Microsoft.VisualBasic.Strings.Len(Expression)`
        # (`LowyShin/lwrpa-uip-moveoldfiles`の実機XAML`Len(sRstHttp)`で
        # 発見)。文字列に対しては文字数を返し、Python`len(str)`と直接
        # 対応する——実機で見つかった引数名(`sRstHttp`等、文字列を示す
        # Hungarian記法)はいずれも文字列用途だった。既知の限界: VBの
        # `Len`は非文字列(構造体等)には「バイトサイズ」を返す別の意味論
        # があり、Pythonの`len()`は文字列・リスト・辞書等のコレクションの
        # 要素数を返す——文字列以外の型に対する実機確認はまだ無いため、
        # 文字列用法のみを想定した直接マッピングとする。
        if len(args) != 1:
            raise NotImplementedError("Len expects exactly 1 argument")
        return f"len({args[0]})"
    if key == "split":
        # 知見126: `Microsoft.VisualBasic.Strings.Split(Expression,
        # Delimiter, Limit, Compare)`の実機確認済みの形は`nkarkare/
        # UDISEAutomation`の実機XAMLで見つかった2引数形
        # (`Split(in_Category, ",")`)のみ——`Delimiter`省略時の既定値
        # (半角スペース)・`Limit`(Pythonの`str.split(sep, maxsplit)`は
        # 「分割回数」、VBの`Limit`は「返す要素数」で算術的に1つずれる)・
        # `Compare`(大文字小文字無視分割)付きの3引数・4引数形は未確認
        # のため見送る。2引数形は`str.split(delimiter)`に素直に対応する
        # (既知の限界: `Delimiter`が空文字列`""`の場合、VBは元の文字列
        # 1件だけの配列を返すが、Pythonの`str.split("")`は`ValueError`
        # になる——リテラル空文字列の実機データにまだ遭遇していないため
        # 対応は見送る、知見42と同種の食い違い)。
        if len(args) != 2:
            raise NotImplementedError(
                "Split with argument count != 2 (bare single-arg default "
                "delimiter, or Limit/Compare overloads) is not confirmed — "
                "refusing to guess"
            )
        return f"{args[0]}.split({args[1]})"
    if key == "if" and len(args) == 3:
        # 三項演算子`If(cond, whenTrue, whenFalse)`(知見36)。`cond`は
        # `If...Then`文と同じく「True/Falseに評価できるか、暗黙的に
        # Booleanへ変換可能な型」が要求される(知見61、`If...Then...Else
        # Statement`ページの`condition`定義で確定)——`_vb_bool()`
        # (知見60の`AndAlso`/`OrElse`と同じヘルパー)で変換する。
        return f"({args[1]} if {VB_BOOL_HELPER_NAME}({args[0]}) else {args[2]})"
    # 知見126・知見203: VB.NETの`識別子(引数)`構文はDataRow行の列アクセス
    # (`row("E-Mail")`)と関数呼び出しで全く同じ見た目になり、静的型情報
    # 無しでは構文だけでは判別不能——`ScopeInfo.data_row_vars`
    # (`ForEachRow`のDataRow型反復変数、知見203の`ScopeInfo`基盤)で
    # この識別子が実際にDataRow型だと分かった場合のみ、列アクセスとして
    # 解釈する(知見183の`GetRowItem.ColumnName`分岐と同じ、dict行を
    # 前提にした直接アクセス)。引数が1個以外の場合はDataRowインデクサの
    # 実際の形と一致しないため対象外とし、下記の従来の判定へ委ねる。
    scope = _ACTIVE_SCOPE.get()
    if (
        scope is not None
        and len(args) == 1
        and (
            node.name.lower() in scope.data_row_vars
            or node.name.lower() in scope.json_object_vars
            or node.name.lower() in scope.indexable_vars
        )
    ):
        if node.name.lower() in scope.data_row_vars:
            return f"_vb_dt_cell({_canonical_name(node.name)}, {args[0]})"
        return f"{_canonical_name(node.name)}[{args[0]}]"
    if scope is not None and len(args) == 1 and node.name.lower() in scope.string_vars:
        # String の既定のプロパティ Chars(VB の言語仕様)。実機 run 56 の Chars と同じ
        return f"_vb_str_chars({_canonical_name(node.name)}, {args[0]})"
    if (
        "." in node.name
        and node.name.rsplit(".", 1)[1].lower() == "tostring"
        and len(node.args) == 1
        and isinstance(node.args[0], StringLiteral)
    ):
        # 知見345: `Now.ToString("yyyyMMdd")` など、受け手が現在の日時と式から分かるときだけ。
        base = _render_node(Ident(name=node.name.rsplit(".", 1)[0]))
        if base in ("datetime.datetime.now()", "datetime.date.today()"):
            return _render_datetime_format(base, node.args[0].value)
    if "." in node.name:
        # 知見127: `mail_Category.Equals("x")`のような、関数呼び出しを
        # 介さない素の変数へのメンバ**メソッド**呼び出し連鎖
        # (`nmnithinkrishna/uipathos-manufacturing-
        # AutonomousProductFabrication`の実機XAMLで発見)。`IDENT`トークン
        # の正規表現がドット区切りを1トークンとして貪欲マッチするため、
        # `mail_Category.Equals`全体が単一の関数名として`FuncCall`に
        # なってしまう——知見119(素の変数への**プロパティ**アクセス連鎖、
        # 呼び出し無し)と同種だが、末尾が呼び出しを伴う点が異なる新しい
        # ケース。この時点で`key`が上のTier1確認済み静的メソッド名
        # (`string.isnullorempty`等)のいずれにも一致しなかった場合のみ
        # ここへフォールバックする——静的クラス参照を誤って変数チェーンと
        # 解釈するリスクを避けるため、Tier1判定を必ず先に終えてから試す。
        # 末尾セグメントが確認済みの安全なメンバ(`_apply_chained_property`
        # /`Equals`)に一致する場合のみ`_render_chained_access`と同じ
        # ロジックを適用し、それ以外は従来通り`# TODO`へ倒す。
        segments = node.name.split(".")
        scope = _ACTIVE_SCOPE.get()
        if (scope is not None and len(segments) == 2 and segments[0].lower() in scope.sequence_vars
                and segments[1].lower() in _STRING_ONLY_ON_SEQUENCES):
            # 配列・List の IndexOf などを文字列の変換(`.find`)にしない(知見356)。
            raise NotImplementedError(f"unsupported method of an array or List: .{segments[1]}(...)")
        base = _render_node(Ident(name=segments[0]))  # `Now.ToString()` の `Now` なども変換する
        for member in segments[1:-1]:
            base = _apply_chained_property(base, member)
        last = segments[-1]
        if not args:
            return _apply_chained_property(base, last)
        return _apply_chained_call(base, last, args)
    raise NotImplementedError(
        f"unsupported function call (not in the confirmed Tier1 set): {node.name}(...)"
    )


# 知見345: .NET の日付と時刻の書式(Microsoft Learn「Custom date and time format strings」・「Standard date and
# time format strings」)のうち、カルチャで変わらない指定子と、ja-JP で測った `/`・`:`・`t`・`tt`(知見349)。
# `MMM`・`ddd` などの名前・`z`/`K`・`g`・`F` は測っていない、またはタイムゾーンで変わるので変換しない。
# ja-JP の区切り記号 `/`・`:` はその文字なので、下の literal() で 1 文字ずつ書く。
_DATETIME_FIELDS: dict[str, dict[int, str]] = {
    "y": {1: "{_d.year % 100}", 2: "{_d.year % 100:02d}", 3: "{_d.year:03d}", 4: "{_d.year:04d}", 5: "{_d.year:05d}"},
    "M": {1: "{_d.month}", 2: "{_d.month:02d}"},
    "d": {1: "{_d.day}", 2: "{_d.day:02d}"},
    "H": {1: "{_d.hour}", 2: "{_d.hour:02d}"},
    "h": {1: "{(_d.hour % 12 or 12)}", 2: "{(_d.hour % 12 or 12):02d}"},
    "m": {1: "{_d.minute}", 2: "{_d.minute:02d}"},
    "s": {1: "{_d.second}", 2: "{_d.second:02d}"},
    **{"f": {n: f"{{_d.microsecond // {10 ** (6 - n)}:0{n}d}}" for n in range(1, 7)}},
    # 知見349: ロボットのカルチャは ja-JP(ユーザーの決定)。午前/午後・区切り記号は VM の .NET で測った値。
    "t": {1: "午", 2: "{'午前' if _d.hour < 12 else '午後'}"},
}
_DATETIME_CULTURE_SPECIFIERS = set("zKgF")
# 標準の書式のうち、カルチャに依らないと文書にあるもの("s": 並べ替え可能な日時)と、ja-JP で測ったもの(知見349)。
_DATETIME_STANDARD_FORMATS = {
    "s": "yyyy'-'MM'-'dd'T'HH':'mm':'ss",
    "d": "yyyy/MM/dd",
    "T": "H:mm:ss",
    "G": "yyyy/MM/dd H:mm:ss",
}


def _render_datetime_format(base: str, fmt: str) -> str:
    """`DateTime.ToString(fmt)` を f-string にする。確かめていない指定子は NotImplementedError。"""
    if base == "datetime.date.today()":  # VB の Today は 0 時の DateTime
        base = "datetime.datetime.combine(datetime.date.today(), datetime.time())"
    return f"({_datetime_format_lambda(fmt)})({base})"


def _datetime_format_lambda(fmt: str) -> str:
    """`lambda _d: f"..."`(_d は datetime.datetime)。"""
    if fmt.startswith("%") and len(fmt) == 2:
        fmt = fmt[1]  # `%d` は `d` を(標準の書式ではなく)1 文字の指定子として読む印
    elif not fmt:  # 空の書式は "G"
        fmt = _DATETIME_STANDARD_FORMATS["G"]
    elif "%" in fmt:  # ほかの位置の `%` は確かめていない
        raise NotImplementedError(f"DateTime.ToString format {fmt!r} is unconfirmed")
    elif len(fmt) == 1:
        if fmt not in _DATETIME_STANDARD_FORMATS:
            raise NotImplementedError(f"DateTime.ToString standard format {fmt!r} depends on the culture or is unconfirmed")
        fmt = _DATETIME_STANDARD_FORMATS[fmt]
    parts: list[str] = []

    def literal(c: str) -> None:
        parts.append({"{": "{{", "}": "}}", '"': '\\"'}.get(c, repr(c)[1:-1] if c != "'" else c))

    i = 0
    while i < len(fmt):
        c = fmt[i]
        if c in "\"'":
            end = fmt.find(c, i + 1)
            if end < 0 or "\\" in fmt[i + 1:end]:  # 引用の中の `\` の扱いは確かめていない
                raise NotImplementedError(f"DateTime.ToString format {fmt!r} has an unconfirmed quoted literal")
            for q in fmt[i + 1:end]:
                literal(q)
            i = end + 1
        elif c == "\\":
            if i + 1 >= len(fmt):
                raise NotImplementedError(f"DateTime.ToString format {fmt!r} ends with an escape")
            literal(fmt[i + 1])
            i += 2
        elif c in _DATETIME_FIELDS:
            n = len(fmt[i:]) - len(fmt[i:].lstrip(c))
            field = _DATETIME_FIELDS[c].get(n)
            if field is None:
                raise NotImplementedError(f"DateTime.ToString specifier {c * n!r} depends on the culture or is unconfirmed")
            parts.append(field)
            i += n
        elif c in _DATETIME_CULTURE_SPECIFIERS:
            raise NotImplementedError(f"DateTime.ToString specifier {c!r} depends on the culture or is unconfirmed")
        else:
            literal(c)
            i += 1
    return f'lambda _d: f"{"".join(parts)}"'


def _render_bin_op(node: BinOp) -> str:
    op = node.op.lower()
    left = _render_node(node.left)
    right = _render_node(node.right)
    if op in _COMPARISON_OPS:
        python_op = _COMPARISON_OPS[op]
        return (
            f"(lambda _t: _t[0] {python_op} _t[1])"
            f"({VB_CMP_HELPER_NAME}({left}, {right}))"
        )
    if op == "is":
        return f"({left}) is ({right})"
    if op == "isnot":
        return f"({left}) is not ({right})"
    if op == "&":
        # VBの`&`は非文字列オペランドを自動的に文字列化するが、Pythonの`+`は
        # しない——明示的に文字列化を挟む(design/uipath_vb_expression_mapping.md
        # 「確認済み演算子の変換上の注意点」)。`CStr`と同じ変換規則
        # (`VB_CSTR_HELPER_SOURCE`参照、知見46)——単純な`str()`では
        # Double値の見た目が食い違う(`str(4.0)`は`"4.0"`、VBは`"4"`)。
        return f"{VB_CSTR_HELPER_NAME}({left}) + {VB_CSTR_HELPER_NAME}({right})"
    if op == "+":
        # 知見48参照: 単純な`+`では型混在(数値+文字列、Nothing絡み)で
        # `TypeError`になるか、VBの実際の算術加算結果と食い違う。
        return f"{VB_ADD_HELPER_NAME}({left}, {right})"
    if op == "-":
        # 知見49参照: `-`は文字列を扱わない純粋な数値演算子——単純な`-`
        # 変換のままだと文字列/`Nothing`オペランドで`TypeError`になる。
        return f"{VB_NUM_HELPER_NAME}({left}) - {VB_NUM_HELPER_NAME}({right})"
    if op == "mod":
        # VBの`Mod`は余りの符号が**被除数**の符号に従う(Microsoft Learn「Mod
        # Operator」、公式の変換式`a - (b * Fix(a / b))`どおり——例:
        # `-7 Mod 3`は`-1`)。Pythonの`%`は符号が**除数**に従う床除算の余り
        # (`-7 % 3`は`2`)で、両オペランドの符号が異なる場合に値が食い違う
        # ため単純な`%`への変換は不可——VBの公式変換式をそのまま再現する
        # (`int()`はPythonのtruncate-toward-zeroで、VBの`Fix()`と一致)。
        # ゼロ除算は型依存(知見54、`_vb_mod()`参照)なので専用ヘルパーに
        # 一本化した(`Nothing`→`0`の処理も内包、知見49)。
        return f"{VB_MOD_HELPER_NAME}({left}, {right})"
    if op == "\\":
        # VBの`\`(整数除算)はゼロ方向への切り捨て(truncation、Microsoft
        # Learn「\ Operator」——例: `67 \ -3`は`-22`)。Pythonの`//`は
        # 負方向への床除算(floor、`67 // -3`は`-23`)で、両オペランドの
        # 符号が異なる場合に値が食い違うため単純な`//`への変換は不可。
        # `int()`はtruncate-toward-zeroなので`int(a / b)`で正しく再現できる。
        # `\`も`Nothing`を`0`として扱う数値演算子(知見49)。
        # さらに同ページRemarksが「除算の前に浮動小数点オペランドをLongへ
        # 変換しようとする、この変換は銀行丸めの対象」と明記(知見54で
        # 発見、実機未確認だった残課題)——`round()`で両オペランドを先に
        # Longへ丸めてから切り捨て除算する(例: `7.5 \ 2`はVBで`4`
        # (7.5→銀行丸めで8、8\2=4)になり、丸め無しの単純な
        # `int(7.5/2)=3`とは食い違う)。ゼロ除算は型に依存せず常に例外
        # (同ページ「This is true for all numeric data types」)——
        # Pythonの`/`もゼロ除数で型によらず常に`ZeroDivisionError`を
        # 送出するため、この点は無変換のままで既に一致している。
        a = f"round({VB_NUM_HELPER_NAME}({left}))"
        b = f"round({VB_NUM_HELPER_NAME}({right}))"
        return f"_vb_intdiv({a}, {b})"
    if op == "*":
        return f"{VB_NUM_HELPER_NAME}({left}) * {VB_NUM_HELPER_NAME}({right})"
    if op == "/":
        # 知見50参照: `/`は常にDouble扱いになるためゼロ除算もDouble方式
        # (`Infinity`/`NaN`)——単純な`_vb_num(a)/_vb_num(b)`のままだと
        # Pythonの`ZeroDivisionError`で即座にクラッシュする。
        return f"{VB_DIV_HELPER_NAME}({left}, {right})"
    if op == "^":
        # VBの`^`は常にDouble型で計算される(Microsoft Learn「^ Operator」)
        # ため`2^2`はVBでは`4.0`相当になるが、Pythonの`2 ** 2`は整数`4`の
        # まま——通常は数値として等価だが文字列化の見た目が変わりうる。
        # さらに負の底に非整数の指数を与えた場合、実機(UiPath Studio
        # Debug File、Sub1.xaml、2026-11-05)で`(-8.0) ^ 0.5`を実行して
        # `NaN`を確認——Pythonの`**`はこの場合複素数を返すため単純な`**`
        # 変換は不可(design/uipath_xaml_findings.md 知見45参照)。負の底
        # かつ指数が非整数の場合のみNaNに分岐する。
        # `^`は知見49(`-`/`*`/`/`/`Mod`/`\`)の型混在対応サイクルより前
        # (知見45)に実装したため、文字列/`Nothing`オペランドの強制が
        # 漏れていた——`Nothing`/文字列を渡すと`None < 0`/`str < int`で
        # `TypeError`になっていた(知見57、`Operators.vb`の
        # `ExponentObject`で`Empty`→`0.0`への変換を確認して発見)。
        # `_vb_num()`で両オペランドを事前に揃える。
        a = f"{VB_NUM_HELPER_NAME}({left})"
        b = f"{VB_NUM_HELPER_NAME}({right})"
        return f"(float('nan') if (({a}) < 0 and ({b}) != int({b})) else (({a}) ** ({b})))"
    if op in _BITWISE_OPS:
        return f"{_BITWISE_OPS[op]}({left}, {right})"
    if op in _SHORT_CIRCUIT_OPS:
        a = f"{VB_BOOL_HELPER_NAME}({left})"
        b = f"{VB_BOOL_HELPER_NAME}({right})"
        return f"({a}) {_SHORT_CIRCUIT_OPS[op]} ({b})"
    raise NotImplementedError(f"unsupported binary operator: {node.op!r}")


# ---- 知見355: 研修のサンプル(受注取込)で使う .NET の式。実機 run 47(~/tmp/r47/out47.txt)と文書で確かめた形だけ ----

VB_NET_HELPERS: dict[str, str] = {
    "_vb_equals": '''\
def _vb_equals(a, b):
    import datetime as _dt
    if isinstance(a, _dt.datetime) and type(b) is _dt.date:
        b = _dt.datetime(b.year, b.month, b.day)
    elif isinstance(b, _dt.datetime) and type(a) is _dt.date:
        a = _dt.datetime(a.year, a.month, a.day)
    return a == b
''',
    **{name: f"""\
def {name}(s):
    # String.{method}() は Char.IsWhiteSpace の文字を消す(Python の strip() は \\x1c〜\\x1f も消す。実機 run 47)
    return s.{py}({_NET_WHITESPACE!r})
""" for name, method, py in (("_vb_trim", "Trim", "strip"), ("_vb_trim_end", "TrimEnd", "rstrip"),
                             ("_vb_trim_start", "TrimStart", "lstrip"))},
    "_vb_to_datetime": '''\
def _vb_to_datetime(x):
    import datetime as _dt
    if x is None:  # Nothing の DateTime は MinValue
        return _dt.datetime(1, 1, 1)
    if isinstance(x, _dt.datetime):
        return x
    if isinstance(x, _dt.date):  # Today は 0 時の DateTime
        return _dt.datetime.combine(x, _dt.time())
    raise TypeError("not a DateTime: " + type(x).__name__)
''',
    "_vb_add_days": '''\
def _vb_add_days(d, n):
    import datetime as _dt
    if d is None:
        d = _dt.datetime(1, 1, 1)
    elif not isinstance(d, _dt.datetime):
        if not isinstance(d, _dt.date):
            raise TypeError("AddDays of a value that is not a DateTime: " + type(d).__name__)
        d = _dt.datetime.combine(d, _dt.time())
    if isinstance(n, bool) or not isinstance(n, (int, float)) or n != int(n):
        _unresolved_vb_expr("DateTime.AddDays with a value that is not a whole number (rounding is unmeasured)")
    return d + _dt.timedelta(days=int(n))
''',
    "_vb_dt_row": '''\
def _vb_dt_row(table, index):
    if not (isinstance(table, list) and all(isinstance(row, dict) for row in table)):
        _unresolved_vb_expr("DataTable.Rows(i) of a DataTable that is not a list of dict rows")
    if isinstance(index, bool) or not isinstance(index, int):
        _unresolved_vb_expr("DataTable.Rows(i) with an index that is not an Integer")
    if not 0 <= index < len(table):
        raise IndexError("There is no row at position %d." % index)
    return table[index]
''',
    "_vb_dt_rows": '''\
def _vb_dt_rows(table):
    if not (isinstance(table, list) and all(isinstance(row, dict) for row in table)):
        _unresolved_vb_expr("DataTable.AsEnumerable() of a DataTable that is not a list of dict rows")
    return table
''',
    "_vb_split": '''\
def _vb_split(s, separators, remove_empty):
    import re
    separators = [x for x in separators if x]  # 空の区切りは使われない(実機 run 47 の sp6)
    if not separators:
        _unresolved_vb_expr("String.Split with no non-empty separator")
    # 同じ位置では配列の先の区切りが使われる(実機 run 47 の sp9)。正規表現の選択も左から試す
    parts = re.split("|".join(re.escape(x) for x in separators), s)
    return [x for x in parts if x] if remove_empty else parts
''',
    "_vb_scalar": '''\
def _vb_scalar(x):
    if isinstance(x, (list, tuple, dict)):  # 配列・DataRow の ToString は型名(System.String[] など)。再現しない
        _unresolved_vb_expr("String.Format/String.Join of an array, list or DataRow")
    return x
''',
    "_vb_distinct": '''\
def _vb_distinct(xs):
    xs = list(xs)  # Where の結果(ジェネレーター)も受ける
    if not all(isinstance(x, str) for x in xs):  # Python の == は 1 と 1.0 と True を同じとみなす(.NET は別)
        _unresolved_vb_expr("Distinct of values that are not all strings")
    return list(dict.fromkeys(xs))
''',
    "_vb_first": '''\
def _vb_first(xs, message="Sequence contains no elements"):
    for x in xs:
        return x
    raise ValueError(message)  # .NET は InvalidOperationException
''',
    "_vb_last": '''\
def _vb_last(xs):
    xs = list(xs)
    if not xs:
        raise ValueError("Sequence contains no elements")  # .NET は InvalidOperationException
    return xs[-1]
''',
    # 知見360: String の位置を使うメソッド(Microsoft Learn の String.Substring・Remove・Insert)。
    "_vb_substring": '''\
def _vb_substring(s, start, length=...):
    start, length = _vb_str_range("Substring", s, start, length)
    return s[start:start + length]
''',
    "_vb_str_remove": '''\
def _vb_str_remove(s, start, count=...):
    if count is ... and isinstance(s, str) and start == len(s):  # 末尾の位置は .NET Framework は例外、.NET は元の文字列
        _unresolved_vb_expr("String.Remove(startIndex) at the end of the string (differs between .NET versions)")
    start, count = _vb_str_range("Remove", s, start, count)
    return s[:start] + s[start + count:]
''',
    "_vb_str_insert": '''\
def _vb_str_insert(s, start, value):
    if s is not None and value is None:  # .NET は値の Nothing を位置より先に調べる
        raise TypeError("Value cannot be null. (ArgumentNullException in .NET)")
    start, _ = _vb_str_range("Insert", s, start, 0)
    if not isinstance(value, str):
        _unresolved_vb_expr("String.Insert of a value that is not a String")
    return s[:start] + value + s[start:]
''',
    "_vb_str_range": '''\
def _vb_str_range(method, s, start, count):
    # count の ... は「省略」。位置の None(Integer の Nothing は 0 だが、生成コードでは変換できなかった値のことがある)は止める
    if s is None:  # Nothing のメンバーは NullReferenceException(Catch に捕まる)
        raise AttributeError("Object reference not set to an instance of an object. (NullReferenceException in .NET)")
    # .NET の位置は UTF-16 の単位なので、BMP の外の文字(サロゲートペア)があると Python の位置とずれる
    if not isinstance(s, str) or any(type(x) is not int for x in (start, count) if x is not ...) \\
            or len(s.encode("utf-16-le")) != 2 * len(s):
        _unresolved_vb_expr("String." + method + " of a value that is not a String, with a position that is not an "
                            "Integer, or of a string with characters outside the BMP")
    if count is ...:
        count = len(s) - start
    if start < 0 or count < 0 or start + count > len(s):
        raise IndexError("Index and length must refer to a location within the string. "
                         "(ArgumentOutOfRangeException in .NET)")
    return start, count
''',
    # 知見361: カルチャの規則の比較(.NET 10・ICU、Invariant と ja-JP を実機で測った)が文字コードの比較と同じになる場合だけ変換する。
    # 違いが出たのは: ja-JP の全角と半角(Ａ と A)、無視される文字(U+00AD・制御文字・U+200B など)、結合文字、
    # Kelvin 記号(U+212A)のように正準分解で ASCII になる文字。BMP の外の文字は .NET の位置(UTF-16)がずれる
    # 実機 run 55(Convert.ToDouble(String) は NumberStyles.Float と桁区切り。ja-JP と Invariant で同じ書き方だけ)
    "_vb_str_chars": '''\
def _vb_str_chars(s, i):
    if s is None:
        raise AttributeError("Object reference not set to an instance of an object. (NullReferenceException in .NET)")
    # .NET の位置は UTF-16 の単位なので、BMP の外の文字があると Python の位置とずれる
    # encode は対になっていないサロゲートで UnicodeEncodeError になるので、文字コードで調べる(レビュー b2cdacc)
    if not isinstance(s, str) or type(i) is not int or any(ord(ch) > 0xFFFF for ch in s):
        _unresolved_vb_expr("String.Chars of a value that is not a String, with a position that is not an Integer, "
                            "or of a string with characters outside the BMP")
    if not 0 <= i < len(s):
        raise IndexError("Index was outside the bounds of the array. (IndexOutOfRangeException in .NET)")
    return s[i]
''',
    # 実機 run 56: .NET 10(Unicode 16)の Char.IsX は UnicodeCategory どおり。Python の unicodedata と違うのは、片方で
    # 未割り当ての文字(Python 3.13 は Unicode 15.1)と Unicode 17 で変わった文字(下の集合)だけだった
    "_net_char_is": '''\
def _net_char_is(kind, c):
    import unicodedata
    if not isinstance(c, str) or len(c) != 1 or ord(c) > 0xFFFF:  # Char は UTF-16 の 1 単位
        _unresolved_vb_expr("Char." + kind + " of a value that is not a single BMP character")
    cat = unicodedata.category(c)
    if cat == "Cn" or c in "\\u0295\\u088f\\u0c5c\\u0cdc\\ua7ce\\ua7cf\\ua7d2\\ua7d4\\ua7f1" \\
            or tuple(map(int, unicodedata.unidata_version.split("."))) > (17, 0, 0):
        _unresolved_vb_expr("Char." + kind + " of a character whose Unicode category may differ from .NET 10")
    letter = cat in ("Lu", "Ll", "Lt", "Lm", "Lo")
    return {"isupper": cat == "Lu", "islower": cat == "Ll", "isdigit": cat == "Nd", "isletter": letter,
            "isletterordigit": letter or cat == "Nd", "isnumber": cat in ("Nd", "Nl", "No"),
            "ispunctuation": cat[0] == "P",
            "iswhitespace": cat in ("Zs", "Zl", "Zp") or c in "\\t\\n\\v\\f\\r\\x85"}[kind.lower()]
''',
    # `\` の 0 の方向への切り捨てを整数で(float の割り算は大きい Long でずれる、レビュー 4949746)
    "_vb_intdiv": '''\
def _vb_intdiv(a, b):
    q = abs(a) // abs(b)
    return q if (a < 0) == (b < 0) else -q
''',
    "_net_to_double": '''\
def _net_to_double(x):
    import re
    if x is None:
        return 0.0
    if type(x) in (bool, int, float):  # True は 1(CDbl の -1 とは違う)
        return float(x)
    # 前後の空白は ASCII の空白だけ。桁区切りは数字の間ならいくつでも("1,,2" は 12)。全角数字・NaN・Infinity は扱わない
    m = isinstance(x, str) and re.fullmatch(
        r"[\\t\\n\\v\\f\\r ]*([+-]?(?:[0-9]+(?:,+[0-9]+)*(?:\\.[0-9]*)?|\\.[0-9]+)(?:[eE][+-]?[0-9]+)?)[\\t\\n\\v\\f\\r ]*", x)
    if not m:
        _unresolved_vb_expr("Convert.ToDouble of a value that is not a plain number string, number, Boolean or Nothing")
    return float(m.group(1).replace(",", ""))  # 1e400 は inf(.NET も Infinity)
''',
    "_vb_timespan_from": '''\
def _vb_timespan_from(value, ticks_per_unit):
    import datetime as _dt
    if type(value) not in (int, float):  # Object(文字列など)からの暗黙の変換は測っていない
        _unresolved_vb_expr("TimeSpan.FromX of a value that is not an Integer or Double")
    if value != value:
        raise ValueError("TimeSpan does not accept floating point Not-a-Number values.")  # .NET は ArgumentException
    ticks = value * ticks_per_unit  # .NET も Double の掛け算
    if not -2.0 ** 63 <= ticks <= 2.0 ** 63:
        raise OverflowError("TimeSpan overflowed because the duration is too long.")
    ticks = int(ticks)  # 0 の方向へ切り捨て(-0.5 tick は 0)
    if ticks % 10:  # timedelta はマイクロ秒(10 tick)まで
        _unresolved_vb_expr("TimeSpan finer than a microsecond")
    return _dt.timedelta(microseconds=ticks // 10)
''',
    # 実機 run 54(ToString(書式) と ToString(書式, ja-JP) が同じ結果の書式だけ。tests の test_vb_num_format に結果を写した)
    "_vb_num_format": '''\
def _vb_num_format(x, fmt):
    import math
    integral = type(x) is int  # bool・Decimal・文字列・日付は対象外
    if fmt[0] in "Nn" and (integral or type(x) is float and math.isfinite(x)):
        digits = int(fmt[1:])
        if integral:  # 大きな整数を float にしない
            return format(x, ",") + ("." + "0" * digits if digits else "")
        text = format(x, ",.%df" % digits)  # Double は 2 進の値そのままを偶数丸め(2.5 は 2、0.125 は 0.12)
        # Decimal・Single の変数も float で持つ。Decimal は書いた値を 0 から遠い方へ丸める(2.5D は 3)。
        # どちらの規則でも同じ結果のときだけ返す。負の 0 は Decimal で測っていない
        # shortcut: Single は 7 桁を超える値で float32 の丸めがずれうる。型を追うようになったら Single は止める
        import decimal
        with decimal.localcontext(prec=100):
            away = decimal.Decimal(repr(x)).quantize(decimal.Decimal(1).scaleb(-digits), decimal.ROUND_HALF_UP)
        if format(away, ",f") != text or text.startswith("-") and not away:
            _unresolved_vb_expr("ToString(N) of a value whose rounding differs between Double and Decimal")
        return text
    if not integral:  # D は整数だけ(Double は FormatException)。0 のカスタム書式は Double を 0 から遠い方へ丸める(未対応)
        _unresolved_vb_expr("ToString(format) of a value that is not an Integer/Long (or a finite Double for N)")
    width = len(fmt) if fmt[0] == "0" else int(fmt[1:] or 0)
    return ("-" if x < 0 else "") + str(abs(x)).zfill(width)
''',
    "_vb_str_search": '''\
def _vb_str_search(method, s, value):
    if s is None:  # Nothing のメンバーは NullReferenceException(Catch に捕まる)
        raise AttributeError("Object reference not set to an instance of an object. (NullReferenceException in .NET)")
    if value is None:
        raise TypeError("Value cannot be null. (ArgumentNullException in .NET)")
    # shortcut: 探す文字列は ASCII の表示できる文字とタブだけ。日本語などを探す形は ja-JP の規則(長音・かなの種類)を測ってから広げる
    if not (isinstance(s, str) and isinstance(value, str)) or not all(" " <= c <= "~" or c == "\\t" for c in value) \\
            or not all(_vb_str_search_char_safe(c) for c in s):
        _unresolved_vb_expr("String." + method + " whose culture-sensitive comparison may differ from an ordinal one")
    return {"IndexOf": s.find, "LastIndexOf": s.rfind, "StartsWith": s.startswith, "EndsWith": s.endswith}[method](value)
''',
    "_vb_str_search_char_safe": '''\
def _vb_str_search_char_safe(c):
    import unicodedata
    if " " <= c <= "~" or c in "\\t\\n\\r":
        return True
    if c == "\\xa0":  # NBSP は空白と区別する(実機 run 49)
        return True
    # 数字(N)は ICU がほかの文字体系の数字を ASCII の数字と同じとみなす(〇 と 0、๑ と 1)。タトウィールなどは無視され、
    # 半角の濁点などは前の文字と結合する(レビューで ICU 78 を全文字で試して見つけた)
    if c < "\\x80" or c > "\\uffff" or unicodedata.category(c)[0] in "MCN" \\
            or c in "\\u0640\\u07fa\\u0d4e\\u180a\\u1cd3\\ufe73\\uff9e\\uff9f":
        return False
    d = unicodedata.normalize("NFKD", c)
    if all(x >= "\\x80" for x in d):
        return True
    # é などの ASCII の文字 + 結合文字に正準分解される文字は、ASCII の文字を途中で切って一致させない(.NET も同じ)
    return len(d) > 1 and d == unicodedata.normalize("NFD", c) and d[0].isascii() and d[0].isalpha() \\
        and all(unicodedata.combining(x) for x in d[1:])
''',
    "_vb_dt_cell": '''\
def _vb_dt_cell(row, column):
    # 辞書行は列名、リスト行(列名の分からない AddDataRow の行)は列の番号で読む。辞書行の番号・
    # 大文字小文字の違う列名は .NET では読めるが、辞書の順と列の順が同じかを確かめていない
    if isinstance(row, list) and isinstance(column, int) and not isinstance(column, bool):
        if not 0 <= column < len(row):
            raise IndexError("Cannot find column %d." % column)
        return row[column]
    if not (isinstance(row, dict) and isinstance(column, str) and column in row):
        _unresolved_vb_expr("DataRow column %r is not a column name of this row" % (column,))
    return row[column]
''',
    "_vb_dt_column": '''\
class _vb_dt_column:
    # 代入先の DataRow の列。読むときと同じ列だけ書く(無い列は .NET では ArgumentException)
    def __init__(self, row, column):
        _vb_dt_cell(row, column)
        self.row, self.column = row, column

    @property
    def value(self):
        return _vb_dt_cell(self.row, self.column)

    @value.setter
    def value(self, x):
        self.row[self.column] = x
''',
    "_vb_fmt_item": '''\
def _vb_fmt_item(x, format_date):
    import datetime as _dt
    if isinstance(x, (list, tuple, dict)):
        _unresolved_vb_expr("String.Format item of an array, list or DataRow")
    if x is None:
        return ""
    if isinstance(x, str):  # String は書式を無視する(実機 run 47 の fm10)
        return x
    if isinstance(x, _dt.datetime):
        return format_date(x)
    if isinstance(x, _dt.date):
        return format_date(_dt.datetime.combine(x, _dt.time()))
    _unresolved_vb_expr("String.Format item with a format string for a " + type(x).__name__)
''',
    "_vb_parse_exact": '''\
def _vb_parse_exact(s, pattern):
    import datetime as _dt
    import re
    if s is None:
        raise TypeError("DateTime.ParseExact of Nothing (ArgumentNullException in .NET)")
    m = re.fullmatch(pattern, s)
    if m is None:
        raise ValueError("String was not recognized as a valid DateTime (FormatException in .NET): " + repr(s))
    return _dt.datetime(int(m["y"]), int(m["M"]), int(m["d"]))
''',
    # 実機 run 57(知見368)で .NET 10 の Path.GetFileName などと 40 のパスを比べて同じだったもの。
    # 依存するヘルパー(_vb_full_path など)は後ろに置く(後ろのものだけ足される)。
    "_net_fi": """\
def _net_fi(value):
    if value is None:
        raise AttributeError("FileInfo is Nothing (NullReferenceException in .NET)")
    return value
""",
    "_net_file_length": """\
def _net_file_length(full):
    # New FileInfo(p).Length。無いファイル・フォルダーは FileNotFoundException(実機 run 57)
    import os
    import stat
    if os.path.islink(full) or full.endswith(("\\\\", "/")):  # 末尾の区切りは測っていない
        _unresolved_vb_expr("FileInfo.Length of a symbolic link or a path ending with a separator")
    st = os.stat(full)
    if stat.S_ISDIR(st.st_mode):
        raise FileNotFoundError(f"Could not find file '{full}'")
    return st.st_size
""",
    "_net_file_info": """\
def _net_file_info(path):
    # New FileInfo(p) を FullName の文字列で持つ。Name は元のパスから取るので、違うものは止める(a.txt. など)
    full = _vb_full_path(path)
    if _vb_path_filename(full) != _vb_path_filename(path):
        _unresolved_vb_expr("FileInfo whose Name differs from the file name of its full path")
    return full
""",
    "_vb_path_stem": """\
def _vb_path_stem(path):
    # Path.GetFileNameWithoutExtension: ファイル名の最後の . より前
    name = _vb_path_filename(path)
    if name is None:
        return None
    i = name.rfind(".")
    return name if i < 0 else name[:i]
""",
    "_vb_path_filename": """\
def _vb_path_filename(path):
    import ntpath
    if path is None:
        return None
    if path.startswith("\\\\??\\\\") or (path[1:2] == ":" and not (path[:1].isascii() and path[:1].isalpha())):
        _unresolved_vb_expr("Path.GetFileName of a path whose root ntpath reads differently")  # .NET のドライブは A〜Z だけ
    return ntpath.basename(path)
""",
    "_vb_path_ext": """\
def _vb_path_ext(path, info=False):
    # Path.GetExtension(末尾の . は空)。info は FileInfo.Extension(: でも止まり、末尾の . もそのまま)
    if path is None:
        return None
    for i in range(len(path) - 1, -1, -1):
        ch = path[i]
        if ch == ".":
            return path[i:] if info or i != len(path) - 1 else ""
        if ch in "\\\\/" or (info and ch == ":"):
            break
    return ""
""",
    "_vb_path_dirname": '''\
def _vb_path_dirname(path):
    # .NET(Windows)の Path.GetDirectoryName。区切りを \\\\ にそろえ、続く区切りを 1 つにし、ルートなら Nothing(実機 run 47)
    import ntpath
    import re
    if path is None or path == "":
        return None
    if path.startswith(("\\\\\\\\?\\\\", "\\\\\\\\.\\\\", "//?/", "//./")) or re.match(r"[\\\\/]{3}", path):
        _unresolved_vb_expr("Path.GetDirectoryName of a device path")
    p = path.replace("/", "\\\\")
    head = "\\\\\\\\" if p.startswith("\\\\\\\\") else ""
    p = head + re.sub(r"\\\\{2,}", r"\\\\", p[len(head):])
    root = len(ntpath.splitdrive(p)[0])
    if not head and p[root:root + 1] == "\\\\":
        root += 1
    end = len(p)
    if end <= root:
        return None
    end -= 1
    while end > root and p[end] != "\\\\":
        end -= 1
    return p[:end]
''',
    "_vb_full_path": '''\
def _vb_full_path(path):
    import os
    if path is None:
        raise TypeError("Path.GetFullPath of Nothing (ArgumentNullException in .NET)")
    if path == "":
        raise ValueError("The path is empty (ArgumentException in .NET)")
    if os.name == "nt":  # .NET と同じ GetFullPathNameW(末尾の区切りを残し、末尾の . と空白を消す。実機 run 47)
        import nt
        return nt._getfullpathname(path)
    full = os.path.abspath(path)  # .NET の Unix 版と同じく、末尾の区切りは残す
    return full + os.sep if path.endswith("/") and not full.endswith(os.sep) else full
''',
}

_SPLIT_OPTIONS = {"stringsplitoptions.none": False, "stringsplitoptions.removeemptyentries": True,
                  "system.stringsplitoptions.none": False, "system.stringsplitoptions.removeemptyentries": True}
# 空でない区切りと分かっている定数(Microsoft.VisualBasic.Constants)。Environment.NewLine は os.linesep。
_NONEMPTY_STRING_CONSTANTS = {"vbcrlf": "'\\r\\n'", "vblf": "'\\n'", "vbcr": "'\\r'", "vbtab": "'\\t'",
                              "vbnewline": "'\\r\\n'", "environment.newline": "os.linesep"}
_DATETIME_STATICS = {"datetime.today", "datetime.now", "dateandtime.today", "dateandtime.now", "today", "now"}
_INVARIANT_CULTURE = {"cultureinfo.invariantculture", "system.globalization.cultureinfo.invariantculture"}


def _chain_of(node: ExprNode) -> tuple[ExprNode, list[tuple[str, tuple[ExprNode, ...] | None]]]:
    """`a.b(x).c` を (先頭, [(メンバー, 引数), ...]) に分ける。`()` の呼び出し(Invoke)はメンバー名 ""。"""
    if isinstance(node, ChainedAccess):
        head, steps = _chain_of(node.target)
        steps += [(m, None) for m in node.members[:-1]] + [(node.members[-1], node.args)]
        return head, steps
    if isinstance(node, Invoke):
        head, steps = _chain_of(node.target)
        return head, steps + [("", node.args)]
    if isinstance(node, FuncCall) and "." in node.name:
        first, *rest = node.name.split(".")
        return Ident(name=first), [(m, None) for m in rest[:-1]] + [(rest[-1], node.args)]
    if isinstance(node, Ident) and "." in node.name:
        first, *rest = node.name.split(".")
        return Ident(name=first), [(m, None) for m in rest]
    return node, []


def _render_net_special(node: ExprNode) -> str | None:
    """知見355 の形なら Python の式、そうでなければ None(今までの描き方に任せる)。"""
    if isinstance(node, FuncCall):
        static = _render_net_static_call(node)
        if static is not None:
            return static
    if not isinstance(node, (FuncCall, ChainedAccess, Invoke, Ident)):
        return None
    result = _eval_chain(node)
    if result is None:
        return None
    kind, code, lazy = result
    if lazy:
        raise NotImplementedError("LINQ result used without ToList/ToArray/String.Join (deferred execution)")
    return code


def _eval_chain(node: ExprNode) -> tuple[str, str, bool] | None:
    """(種類, コード, 遅延か)。種類は table・row・seq・rowseq・datetime・other。特別な形が無ければ None。"""
    head, steps = _chain_of(node)
    if not steps:
        return None
    try:
        return _eval_chain_steps(head, steps)
    except NotImplementedError as error:
        if getattr(error, "net_special", False):
            raise
        return None


class _SpecialFormError(NotImplementedError):
    net_special = True


def _eval_chain_steps(head: ExprNode, steps: list) -> tuple[str, str, bool] | None:
    scope = _ACTIVE_SCOPE.get()
    names = [head.name] + [m for m, _ in steps] if isinstance(head, Ident) else []
    special = False
    kind, code, lazy = "other", None, False
    # fresh: code が新しいリスト(Select・Distinct の結果)。eager: 遅延でなく先に全部を評価した
    # (Select・Distinct)ので、途中で止まる First・Any などを .NET と同じ回数の評価にできない
    fresh = eager = filtered = False
    i = 0
    if isinstance(head, Ident):
        lower = head.name.lower()
        # 先頭が静的なプロパティ(DateTime.Today など)
        for k in range(len(steps), 0, -1):
            if any(a is not None for _, a in steps[:k - 1]) or (steps[k - 1][1] is not None):
                continue
            dotted = ".".join(names[:k + 1]).lower()
            if dotted in _STATIC_PROPERTY_TRANSLATIONS:
                code = _STATIC_PROPERTY_TRANSLATIONS[dotted]
                kind = "datetime" if dotted in _DATETIME_STATICS else "other"
                i = k
                break
        if code is None:
            if lower in ("today", "now") and _render_node(head) in ("datetime.date.today()", "datetime.datetime.now()"):
                kind = "datetime"
            elif scope is not None and lower in scope.data_table_vars:
                kind = "table"
            elif scope is not None and lower in scope.datetime_vars:
                kind = "datetime"
            elif scope is not None and lower in scope.sequence_vars:
                kind = "rowseq" if lower in scope.data_row_sequence_vars else "seq"
            elif scope is not None and lower in scope.data_row_vars:  # ほかの種類と重なる名前は前の扱い(レビュー)
                kind = "row"
            elif scope is not None and lower in scope.file_info_vars:
                kind = "fileinfo"
            code = f"_net_fi({_canonical_name(head.name)})" if kind == "fileinfo" else _render_node(head)
    elif isinstance(head, FuncCall) and head.name.lower() in ("datetime.parseexact", "system.datetime.parseexact"):
        code = _render_node(head)
        kind = "datetime"
    elif isinstance(head, NewObject) and head.class_name.lower() in ("fileinfo", "system.io.fileinfo"):
        code = _render_node(head)
        kind = "fileinfo_new"
    else:
        code = _render_node(head)
        if isinstance(head, ArrayLiteral):
            kind = "seq"
    try:
        for member, args in steps[i:]:
            m = member.lower()
            if kind in ("fileinfo", "fileinfo_new"):
                code, kind, special = _file_info_member(code, member, args, kind == "fileinfo_new"), "other", True
            elif kind == "table" and m == "rows" and args is not None and len(args) == 1:
                kind, code, special = "row", f"_vb_dt_row({code}, {_render_node(args[0])})", True
            elif kind == "table" and m == "asenumerable" and not args:
                kind, code, lazy, special = "rowseq", f"_vb_dt_rows({code})", True, True
            elif kind == "row" and m in ("", "item") and args is not None and len(args) == 1:
                kind, code, special = "other", f"_vb_dt_cell({code}, {_render_node(args[0])})", True
            elif kind in ("seq", "rowseq") and m == "select" and args is not None and len(args) == 1 \
                    and isinstance(args[0], Lambda):
                param = args[0].param
                body = _render_lambda_body(args[0], row=kind == "rowseq")
                kind, code, lazy, special = "seq", f"[{body} for {param} in {code}]", True, True
                fresh = eager = True
            elif kind in ("seq", "rowseq") and m == "distinct" and not args:
                # Enumerable.Distinct は最初に出た順(実機 run 47 の di1・di2、大文字小文字は区別する)
                code, lazy, special = f"_vb_distinct({code})", True, True
                fresh, eager = kind == "seq", True
            elif kind in ("seq", "rowseq") and m == "where" and args is not None and len(args) == 1 \
                    and isinstance(args[0], Lambda) and not eager:  # Select の後は .NET が要素ごとに交互に評価する
                # Enumerable.Where は遅延で、使う側が取り出した要素の分だけ条件を評価する(ジェネレーター)
                param = args[0].param
                body = _render_lambda_body(args[0], row=kind == "rowseq")
                code = f"({param} for {param} in {code} if {VB_BOOL_HELPER_NAME}({body}))"
                lazy, special, fresh, filtered = True, True, False, True
            elif kind in ("seq", "rowseq") and m in _LINQ_CONSUMERS and not eager and (m != "count" or lazy or args) \
                    and not (m == "last" and filtered) \
                    and (not args or (len(args) == 1 and isinstance(args[0], Lambda) and m != "last")):
                if args:
                    param = args[0].param
                    body = _render_lambda_body(args[0], row=kind == "rowseq")
                    items = f"({VB_BOOL_HELPER_NAME}({body}) for {param} in {code})" if m in ("any", "all") \
                        else f"({param} for {param} in {code} if {VB_BOOL_HELPER_NAME}({body}))"
                else:
                    items = "(True for _ in " + code + ")" if m == "any" else code
                code = _LINQ_CONSUMERS[m].format(items)
                if m == "first" and args:
                    code = code[:-1] + f", {_LINQ_NO_MATCH})"
                kind = "row" if kind == "rowseq" and m in ("first", "last") else "other"
                lazy, special = False, True
            elif kind in ("seq", "rowseq") and m in ("tolist", "toarray") and not args:
                code = code if fresh else f"list({code})"  # AsEnumerable().ToList は新しいリスト
                kind, lazy, special, fresh, eager = "seq", False, True, False, False
            elif kind == "datetime" and m == "tostring" and args is not None and len(args) == 1 \
                    and isinstance(args[0], StringLiteral) and not args[0].char:
                fmt_base = code if code in ("datetime.date.today()", "datetime.datetime.now()") \
                    else f"_vb_to_datetime({code})"
                kind, code, special = "other", _render_datetime_format(fmt_base, args[0].value), True
            elif kind == "datetime" and not args and m in _DATETIME_PARTS:
                # DateTime の Year などは文書(DateTime Struct のプロパティ)で日付・時刻の各部分の Int32(知見356)。
                kind, code, special = "other", f"(_vb_to_datetime({code}).{_DATETIME_PARTS[m]})", True
            elif kind == "datetime" and not args and m == "date":
                # DateTime.Date は同じ日付の 0 時(文書)。
                code, special = f"_vb_to_datetime({code}).replace(hour=0, minute=0, second=0, microsecond=0)", True
            elif m == "adddays" and args is not None and len(args) == 1 and kind in ("datetime", "other"):
                special = special or kind == "datetime"
                kind, code = "datetime", f"_vb_add_days({code}, {_render_node(args[0])})"
            elif m == "split" and args is not None and len(args) == 2 and kind == "other":
                options = args[1].name.lower() if isinstance(args[1], Ident) else None
                seps = _split_separators(args[0])
                if options not in _SPLIT_OPTIONS or seps is None:
                    raise NotImplementedError("String.Split with these separators or options is unconfirmed")
                kind, code, special = "seq", f"_vb_split({code}, {seps}, {_SPLIT_OPTIONS[options]})", True
            elif m == "split" and args is not None and len(args) == 1 and kind == "other" \
                    and isinstance(args[0], StringLiteral) and args[0].char:
                kind, code, special = "seq", f"({code}).split({args[0].value!r})", True
            elif kind == "seq" and m in _STRING_ONLY_ON_SEQUENCES:
                raise NotImplementedError(f"unsupported method of an array or List: .{member}")
            elif kind in ("other", "datetime", "seq") and not lazy and m:
                if args is not None and any(isinstance(a, Lambda) for a in args):
                    raise NotImplementedError(f"unsupported LINQ call: .{member}(Function ...)")
                rendered = None if args is None else [_render_node(a) for a in args]
                code = _apply_chained_property(code, member) if not rendered else \
                    _apply_chained_call(code, member, rendered)
                kind = "other"
            else:
                raise NotImplementedError(f"unsupported member .{member or '(...)'} here")
    except NotImplementedError as error:
        if special and not isinstance(error, _SpecialFormError):
            raise _SpecialFormError(str(error)) from error
        raise
    return (kind, code, lazy) if special else None


def _file_info_member(code: str, member: str, args, new: bool) -> str:
    """FileInfo(FullName の文字列)のメンバー。実機 run 57 で .NET 10 と同じと確かめたものだけ(知見368)。"""
    m = member.lower()
    if args:
        raise _SpecialFormError(f"unsupported method of FileInfo: .{member}(...)")
    if m == "fullname":
        return code
    if m == "name":
        return f"_vb_path_filename({code})"
    if m == "directoryname":
        return f"_vb_path_dirname({code})"
    if m == "extension":
        return f"_vb_path_ext({code}, info=True)"
    if m == "length" and new:
        return f"_net_file_length({code})"
    if m == "length":
        # .NET は最初に読んだときの大きさを Refresh まで持ち続ける。変数を何度も読む形は測っていない
        raise _SpecialFormError("FileInfo.Length of a variable (.NET caches it from the first access)")
    # ToString は元のパス(run 57)で、FullName の文字列からは戻せない
    raise _SpecialFormError(f"unsupported member of FileInfo: .{member}")


# 遅延の列を使い切る(または最初の要素で止める)LINQ。First・Last は空なら InvalidOperationException(文書)。
# Last(条件)・Where(…).Last は .NET の版によって IList を後ろから調べる(条件の評価の順が違う)ので変換しない。
_LINQ_CONSUMERS = {"any": "any({})", "all": "all({})", "count": "sum(1 for _ in {})",
                   "first": "_vb_first({})", "last": "_vb_last({})"}
_LINQ_NO_MATCH = "'Sequence contains no matching element'"  # 条件つきの First が見つけられないときの .NET の文


def _split_separators(node: ExprNode) -> str | None:
    """`{vbCrLf, vbLf}`・`{","c, ";"c}` の区切りを Python のリストに。空でないと分かるものだけ。"""
    if not isinstance(node, ArrayLiteral) or not node.items:
        return None
    items = []
    for item in node.items:
        if isinstance(item, StringLiteral):
            items.append(repr(item.value))
        elif isinstance(item, Ident) and item.name.lower() in _NONEMPTY_STRING_CONSTANTS:
            items.append(_NONEMPTY_STRING_CONSTANTS[item.name.lower()])
        else:
            return None
    if all(item in ("''", '""') for item in items):  # 空の区切りだけのときは割らない(実機 run 47 の sp7)。測った形でない
        return None
    return "[" + ", ".join(items) + "]"


# 生成コードが import して使う名前。ラムダの引数がこれらを隠すと本体の os.path などが壊れる(知見359 のレビュー)
_GENERATED_MODULE_NAMES = frozenset("""
    base64 calendar csv datetime decimal docx email getpass glob imaplib io json logging math nt ntpath openpyxl os platform poplib pptx psutil pymupdf pypdf pyperclip pytesseract pywinauto pywintypes re requests shutil smtplib sqlite3 subprocess time win32cred winsound zipfile
""".split())


def _render_lambda_body(lam: Lambda, row: bool) -> str:
    if keyword.iskeyword(lam.param) or lam.param in dir(builtins) or lam.param.startswith("_") \
            or lam.param in _GENERATED_MODULE_NAMES:
        raise NotImplementedError(f"lambda parameter {lam.param} clashes with a Python name")
    scope = _ACTIVE_SCOPE.get() or ScopeInfo()
    lower = lam.param.lower()
    inner = dataclasses.replace(
        scope,
        data_row_vars=scope.data_row_vars | {lower} if row else scope.data_row_vars - {lower},
        datetime_vars=scope.datetime_vars - {lower}, data_table_vars=scope.data_table_vars - {lower},
        sequence_vars=scope.sequence_vars - {lower}, indexable_vars=scope.indexable_vars - {lower},
        file_info_vars=scope.file_info_vars - {lower}, string_vars=scope.string_vars - {lower},
        canonical_names={**scope.canonical_names, lower: lam.param},  # 本体の r も R も引数の名前で書く
    )
    with use_scope(inner):
        return _render_node(lam.body)


def _render_net_static_call(node: FuncCall) -> str | None:
    key = node.name.lower()
    for qualifier in ("system.io.", "system.globalization.", "system."):
        if key.startswith(qualifier):
            key = key[len(qualifier):]
            break
    args = node.args
    if key == "string.format" and args and isinstance(args[0], StringLiteral) and not args[0].char:
        return _render_string_format(args[0].value, args[1:])
    if key == "string.join" and len(args) == 2:
        scope = _ACTIVE_SCOPE.get() or ScopeInfo()
        if isinstance(args[1], ArrayLiteral) or (isinstance(args[1], Ident) and args[1].name.lower() in scope.sequence_vars):
            seq = ("seq", _render_node(args[1]), False)  # 配列・List(Of T) の変数(レビュー: 前は TODO)
        else:
            seq = _eval_chain(args[1])
        if seq is None or seq[0] not in ("seq", "rowseq"):
            return None
        return (f"(lambda _s, _xs: ('' if _s is None else _s).join({VB_CSTR_HELPER_NAME}(_vb_scalar(_x), g=True) "
                "for _x in _xs))"
                f"({_render_node(args[0])}, {seq[1]})")
    if key == "datetime.parseexact" and len(args) == 3 and isinstance(args[1], StringLiteral) \
            and isinstance(args[2], Ident) and args[2].name.lower() in _INVARIANT_CULTURE:
        return f"_vb_parse_exact({_render_node(args[0])}, {_parse_exact_pattern(args[1].value)!r})"
    if key == "path.getfilename" and len(args) == 1:
        return f"_vb_path_filename({_render_node(args[0])})"
    if key == "path.getextension" and len(args) == 1:
        return f"_vb_path_ext({_render_node(args[0])})"
    if key == "path.getdirectoryname" and len(args) == 1:
        return f"_vb_path_dirname({_render_node(args[0])})"
    if key == "path.getfullpath" and len(args) == 1:
        return f"_vb_full_path({_render_node(args[0])})"
    return None


def _parse_exact_pattern(fmt: str) -> str:
    """ParseExact の書式(InvariantCulture)を正規表現に。実機 run 47 で確かめた yyyy・MM・dd(ASCII の数字で
    ちょうどその桁数、前後の空白は不可)と区切り / - . だけ。"""
    out, seen, i = [], set(), 0
    while i < len(fmt):
        token = next((t for t in ("yyyy", "MM", "dd") if fmt.startswith(t, i)), None)
        if token is not None:
            if token[0] in seen or fmt[i + len(token):i + len(token) + 1] == token[0]:
                raise NotImplementedError(f"DateTime.ParseExact format {fmt!r} is unconfirmed")
            seen.add(token[0])
            out.append(f"(?P<{token[0] if token[0] != 'y' else 'y'}>[0-9]{{{len(token)}}})")
            i += len(token)
        elif fmt[i] in "/-.":
            out.append(re.escape(fmt[i]))
            i += 1
        else:
            raise NotImplementedError(f"DateTime.ParseExact format {fmt!r} is unconfirmed")
    if seen != {"y", "M", "d"}:
        raise NotImplementedError(f"DateTime.ParseExact format {fmt!r} is unconfirmed")
    return "".join(out)


def _render_string_format(fmt: str, args: tuple[ExprNode, ...]) -> str:
    """String.Format の書式を読み、各項目を ToString する(実機 run 47 の fm1〜fm13)。"""
    if not args:
        raise NotImplementedError("String.Format without arguments")
    single_seq = len(args) == 1 and isinstance(args[0], (FuncCall, ChainedAccess, Invoke, Ident)) and (
        (_eval_chain(args[0]) or ("other",))[0] in ("seq", "rowseq"))
    if single_seq or len(args) == 1 and (isinstance(args[0], (NothingLiteral, ArrayLiteral)) or (
            isinstance(args[0], Ident) and (_ACTIVE_SCOPE.get() or ScopeInfo()).sequence_vars & {args[0].name.lower()})):
        # 1 つの Nothing・配列は ParamArray そのものとして渡る(実機 run 47 の fm4 は ArgumentNullException)
        raise NotImplementedError("String.Format with a single Nothing or array argument")
    parts: list[str] = []
    literal: list[str] = []
    i = 0
    while i < len(fmt):
        c = fmt[i]
        if c in "{}" and fmt[i + 1:i + 2] == c:
            literal.append(c)
            i += 2
            continue
        if c == "}":
            raise NotImplementedError(f"String.Format {fmt!r} has a lone '}}' (FormatException in .NET)")
        if c != "{":
            literal.append(c)
            i += 1
            continue
        end = fmt.find("}", i)
        m = re.fullmatch(r"([0-9]+) *(?::([^{}]*))?", fmt[i + 1:end]) if end > 0 else None
        if m is None or int(m.group(1)) >= len(args):
            raise NotImplementedError(f"String.Format item in {fmt!r} is unconfirmed")
        if literal:
            parts.append(repr("".join(literal)))
            literal = []
        arg = f"_a{int(m.group(1))}"
        if m.group(2) is None:
            parts.append(f"{VB_CSTR_HELPER_NAME}(_vb_scalar({arg}), g=True)")
        else:
            parts.append(f"_vb_fmt_item({arg}, {_datetime_format_lambda(m.group(2))})")
        i = end + 1
    if literal:
        parts.append(repr("".join(literal)))
    params = ", ".join(f"_a{n}" for n in range(len(args)))
    body = " + ".join(parts) or "''"
    return f"(lambda {params}: {body})({', '.join(_render_node(a) for a in args)})"


VB_SOURCE_MARK = "— in VB: "


def render_expr(expr: Expr) -> str:
    """`Expr`(`VbExpr`/`Literal`/`None`)をPython式のソース文字列に変換する。

    `VbExpr`は`uipath_expr.parse_vb_expr()`でその場で構文解析する
    (`uipath_dsl`とは意図的に疎結合——design/uipath_transpiler_roadmap.md
    Phase 3の「次にやること」参照)。構文解析自体が失敗した場合、または
    構文解析には成功したがこの関数がまだ対応していない構文(文字列補間の
    中身・未対応の関数呼び出し等)だった場合は、いずれも`NotImplementedError`
    を送出する——架空のPython式をでっち上げて返すことは無い。

    `Literal`は実機データ上すべて文字列値だった(知見2・5等)ため、v1では
    無条件に文字列リテラルとして扱う——Int32/Boolean等の非文字列`Literal`は
    実例が無く未対応(既知の簡略化)。
    """
    if expr is None:
        return "None"
    if isinstance(expr, Literal):
        return repr(expr.value)
    if isinstance(expr, VbExpr):
        tree, _ = parse_vb_expr(expr.text)
        if tree is None:
            raise NotImplementedError(f"VB expression failed to parse: {expr.text}")
        token = _RENDER_CACHE.set({})
        try:
            return _render_node(tree)
        except NotImplementedError as e:  # 部分式だけの理由では、どの式か人に分からない
            raise NotImplementedError(f"{e} {VB_SOURCE_MARK}{expr.text}") from None
        finally:
            _RENDER_CACHE.reset(token)
    raise TypeError(f"Unsupported Expr type: {type(expr)!r}")
