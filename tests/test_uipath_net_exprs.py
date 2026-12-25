"""知見355: 研修のサンプル(受注取込)で使う .NET の式。期待値は実機 run 47(~/tmp/r47/out47.txt、VM の UiPath Robot)の値。"""
from __future__ import annotations

import datetime
import os

import pytest

from dump_daemon.uipath_codegen import _UNRESOLVED_EXPR_HELPER_SOURCE, render
from dump_daemon.uipath_codegen.render import ScopeInfo, render_expr, use_scope
from dump_daemon.uipath_dsl.types import VbExpr

_STOP_NS: dict[str, object] = {}
exec(_UNRESOLVED_EXPR_HELPER_SOURCE, _STOP_NS)  # noqa: S102
# 変換時の TODO(NotImplementedError)か、実行時に止める(外側の Catch に捕まらない BaseException の子、知見359)
_STOPS = (NotImplementedError, _STOP_NS["UnresolvedVbExpression"])


def _render(text: str, scope: ScopeInfo | None = None) -> str:
    with use_scope(scope or ScopeInfo()):
        return render_expr(VbExpr(text))


def _ev(text: str, scope: ScopeInfo | None = None, **variables):
    code = _render(text, scope)
    ns: dict[str, object] = {"datetime": datetime, "os": os}
    for source in (render.VB_CSTR_HELPER_SOURCE, render.VB_ADD_HELPER_SOURCE, render.VB_NUM_HELPER_SOURCE,
                   render.VB_CDBL_HELPER_SOURCE, render.VB_BOOL_HELPER_SOURCE, render.VB_CMP_HELPER_SOURCE, render.VB_DIV_HELPER_SOURCE, render.NET_TO_INT32_HELPER_SOURCE,
                   render.VB_MOD_HELPER_SOURCE, render.VB_AND_HELPER_SOURCE, render.VB_OR_HELPER_SOURCE, *render.VB_NET_HELPERS.values()):
        exec(source, ns)  # noqa: S102 - テスト対象は自作のコード
    ns["_unresolved_vb_expr"] = _STOP_NS["_unresolved_vb_expr"]  # _STOPS と同じクラスを投げる
    ns.update(variables)
    return eval(code, ns)  # noqa: S307


@pytest.mark.parametrize(("text", "expected"), [
    ("2026/01/05", datetime.datetime(2026, 1, 5)), ("0026/01/05", datetime.datetime(26, 1, 5)),
    ("0001/01/01", datetime.datetime(1, 1, 1)), ("9999/12/31", datetime.datetime(9999, 12, 31)),
    *[(x, None) for x in ["2026/1/5", "2026/01/5", "2026/1/05", " 2026/01/05", "2026/01/05 ", "26/01/05",
                          "02026/01/05", "2026/02/30", "2026-01-05", "2026/13/01", "2026/01/05 10:00",
                          "２０２６/01/05"]],
])
def test_parse_exact_like_run47(text, expected):
    expr = 'DateTime.ParseExact(s, "yyyy/MM/dd", CultureInfo.InvariantCulture)'
    if expected is None:
        with pytest.raises(ValueError):
            _ev(expr, s=text)
    else:
        assert _ev(expr, s=text) == expected
    assert _ev('DateTime.ParseExact(s, "yyyyMMdd", System.Globalization.CultureInfo.InvariantCulture)',
               s="20260105") == datetime.datetime(2026, 1, 5)
    for bad in ("2026015", "202601050"):
        with pytest.raises(ValueError):
            _ev('DateTime.ParseExact(s, "yyyyMMdd", CultureInfo.InvariantCulture)', s=bad)


def test_parse_exact_other_forms_stay_todo():
    for expr in ('DateTime.ParseExact(s, "yyyy/MM/dd HH:mm", CultureInfo.InvariantCulture)',
                 'DateTime.ParseExact(s, "yyyy/M/d", CultureInfo.InvariantCulture)',
                 'DateTime.ParseExact(s, "yyyy/MM/dd", CultureInfo.CurrentCulture)',
                 'DateTime.ParseExact(s, fmt, CultureInfo.InvariantCulture)'):
        with pytest.raises(_STOPS):
            _render(expr)


def test_trim_and_trim_end_like_run47():
    s = "\x1c\u3000\t a\x85\xa0\u200b\ufeff\u180e"
    assert _ev("s.Trim", s=s) == s  # 先頭の U+001C・末尾の U+180E は空白ではない(tr1)
    assert _ev("s.Trim", s="\x1f\u2028\u2029\u205f\x0ca\x0b\r\n\u2008") == "\x1f\u2028\u2029\u205f\x0ca"  # tr2
    assert _ev("s.ToString.Trim()", s="\u3000 a \u3000") == "a"
    assert _ev('"a//".TrimEnd("/"c) & "|" & "//".TrimEnd("/"c) & "|" & " a/ ".TrimEnd("/"c) & "|"') == "a|| a/ |"
    assert _ev('in_Config("PortalUrl").ToString.TrimEnd("/"c) + "/orders"',
               ScopeInfo(indexable_vars=frozenset({"in_config"})), in_Config={"PortalUrl": "http://x//"}) \
        == "http://x/orders"


@pytest.mark.parametrize(("expr", "expected"), [
    ('String.Join("|", "a,,b,".Split(","c))', "a||b|"),
    ('String.Join("|", ("a" & vbCrLf & vbCrLf & "b" & vbLf & "c" & vbCr & "d").Split({vbCrLf, vbLf}, '
     'StringSplitOptions.RemoveEmptyEntries))', "a|b|c\rd"),
    ('String.Join("|", ("a" & vbCrLf & "b").Split({vbLf, vbCrLf}, StringSplitOptions.None))', "a|b"),
    ('String.Join("|", ("a" & vbCrLf & "b" & vbCrLf).Split({vbCrLf, vbLf}, StringSplitOptions.None))', "a|b|"),
    ('String.Join("|", " a , b ,, ".Split(","c).Select(Function(s) s.Trim).ToList)', "a|b||"),
    ('String.Join("|", "x".Split({"", "x"}, StringSplitOptions.None))', "|"),
    ('String.Join("|", "aXbxc".Split({"x"}, StringSplitOptions.None))', "aXb|c"),
    ('String.Join("|", "abcab".Split({"ab", "abc"}, StringSplitOptions.None))', "|c|"),
    ('String.Join("|", {"b","a","b","c","a"}.Distinct().ToList)', "b|a|c"),
    ('String.Join("|", {"B","b","a","A"}.Distinct.ToList)', "B|b|a|A"),
])
def test_split_select_distinct_join_like_run47(expr, expected):
    assert _ev(expr) == expected


def test_linq_needs_a_materializing_call_and_confirmed_sources():
    with pytest.raises(_STOPS, match="deferred"):
        _render('"a,b".Split(","c).Select(Function(s) s.Trim)')
    for expr in ('xs.Select(Function(s) s.Trim).ToList',  # 型の分からない変数
                 '"a b".Split({"", Nothing}, StringSplitOptions.None)',  # 区切りが空だけ(実機 run 47 の sp7 は割らない)
                 '"a".Split({sep}, StringSplitOptions.None)',
                 'xs.Where(Function(s) s <> "").ToList'):  # 型の分からない変数
        with pytest.raises(_STOPS):
            _render(expr)
    scope = ScopeInfo(sequence_vars=frozenset({"xs"}))
    assert _ev("xs.Select(Function(s) s.Trim).ToList", scope, xs=[" a ", "b "]) == ["a", "b"]
    assert _ev("xs.ToList", scope, xs=["a"]) == ["a"]


def test_datarow_cells_and_as_enumerable():
    scope = ScopeInfo(data_table_vars=frozenset({"dt", "dtorders"}))
    dt = [{"取引先": "T001", "入数": 12.0, "発注番号": "A"}, {"取引先": "T002", "入数": "6", "発注番号": "A"},
          {"取引先": None, "入数": 1, "発注番号": "B"}]
    assert _ev('dt.Rows(0)("取引先").ToString', scope, dt=dt) == "T001"
    assert _ev('dt.Rows(2)("取引先").ToString', scope, dt=dt) == ""  # DBNull.ToString は空文字列
    assert _ev('CInt(dt.Rows(i)("入数"))', scope, dt=dt, i=1) == 6
    assert _ev('{x, dt.Rows(0)("取引先").ToString, ""}', scope, dt=dt, x="o") == ["o", "T001", ""]
    assert _ev('dtOrders.AsEnumerable().Select(Function(r) r("発注番号").ToString).Distinct().ToList', scope,
               dtOrders=dt) == ["A", "B"]
    assert _ev('String.Join(",", dtOrders.AsEnumerable.Select(Function(r) r("発注番号").ToString + "-" + '
               'r("取引先").ToString))', scope, dtOrders=dt) == "A-T001,A-T002,B-"
    with pytest.raises(IndexError):
        _ev('dt.Rows(3)("取引先")', scope, dt=dt)
    with pytest.raises(IndexError):
        _ev('dt.Rows(-1)("取引先")', scope, dt=dt)
    with pytest.raises(_STOPS):
        _ev('dt.Rows(0)("取引先")', scope, dt=[["T001"]])  # 辞書の行でない表
    for expr in ('other.Rows(0)("x")', 'dt.Select("a = 1").CopyToDataTable', 'f(1)(2)'):
        with pytest.raises(_STOPS):
            _render(expr, scope)


def test_datarow_variable_cells_go_through_the_column_check():
    """ForEachRow の項目など DataRow と分かる変数の row("列")・row.Item("列")・row(i)。辞書行は列名、
    列名の分からない AddDataRow のリスト行は列の番号で読み、ほかは止める。"""
    scope = ScopeInfo(data_row_vars=frozenset({"row"}), canonical_names={"row": "row"})
    row = {"取引先": "T001", "入数": 12}
    assert _ev('row("取引先")', scope, row=row) == "T001"
    assert _ev('Row.Item("入数").ToString', scope, row=row) == "12"
    assert _ev('row(1)', scope, row=["a", "b"]) == "b"
    assert _ev('row.Item(0).ToString.Trim', scope, row=[" a "]) == "a"
    for index in (2, -1):
        with pytest.raises(IndexError):
            _ev(f'row({index})', scope, row=["a", "b"])
    rows = ScopeInfo(data_table_vars=frozenset({"dt"}))
    assert _ev('String.Join(",", dt.AsEnumerable.Select(Function(r) r.Item("a")))', rows, dt=[{"a": "x"}]) == "x"
    # ほかの種類の変数と重なる名前は前の扱い(DateTime の Year など)
    both = ScopeInfo(data_row_vars=frozenset({"row"}), datetime_vars=frozenset({"row"}), canonical_names={"row": "row"})
    assert _ev('row.Year', both, row=datetime.datetime(2026, 1, 5)) == 2026
    # 型の分からない受け手の AddDays(前は定義の無い名前で NameError になっていた)
    assert _ev('obj.AddDays(1)', obj=datetime.datetime(2026, 1, 5)) == datetime.datetime(2026, 1, 6)
    for value, expr in ((row, 'row(0)'), (row, 'row("取引")'), (["a"], 'row("a")'), (row, 'row(True)')):
        with pytest.raises(_STOPS):
            _ev(expr, scope, row=value)
    for expr in ('row.Item("a", 1)', 'row.Delete', 'row.Table'):
        with pytest.raises(_STOPS):
            _render(expr, scope)


def test_datetime_today_add_days_and_to_string():
    scope = ScopeInfo(datetime_vars=frozenset({"d"}))
    today = datetime.date.today()
    assert _ev("DateTime.Today.AddDays(-1)") == datetime.datetime.combine(today, datetime.time()) \
        - datetime.timedelta(days=1)  # ad1: 0 時
    assert _ev('d.AddDays(-1).ToString("yyyy-MM-dd")', scope, d=datetime.datetime(2026, 3, 1)) == "2026-02-28"
    assert _ev('d.ToString("yyyy/MM/dd")', scope, d=datetime.datetime(2026, 1, 5, 13, 4, 5)) == "2026/01/05"
    assert _ev('d.ToString("yyyyMMdd")', scope, d=datetime.date(2026, 1, 5)) == "20260105"
    assert _ev('"x: " + d.ToString("yyyy/MM/dd")', scope, d=datetime.datetime(2026, 1, 5)) == "x: 2026/01/05"
    with pytest.raises(_STOPS):
        _ev("d.AddDays(1/3)", scope, d=datetime.datetime(2026, 1, 1))  # 端数の丸めは測っていない
    with pytest.raises(_STOPS):
        _render('d.ToString("MMM")', scope)


@pytest.mark.parametrize(("expr", "expected"), [
    ('String.Format("{0}-{1}-{0}", "x", 5)', "x-5-x"),
    ('String.Format("{0:yyyy/MM/dd}", New DateTime(2026,1,5,13,4,5))', None),  # New DateTime は未対応
    ('String.Format("{{{0}}}", "a")', "{a}"),
    ('String.Format("a{0}b{1}", True, CType(Nothing, String))', "aTrueb"),
    ('String.Format("{0:yyyy/MM/dd}", "text")', "text"),
    ('String.Format(" {0 } ", 1)', " 1 "),
    ('String.Format("{0}", s)', "01:02:03"),
])
def test_string_format_like_run47(expr, expected):
    if expected is None:
        with pytest.raises(_STOPS):
            _render(expr)
        return
    assert _ev(expr, s=datetime.timedelta(hours=1, minutes=2, seconds=3)) == expected


def test_string_format_dates_and_refusals():
    scope = ScopeInfo(datetime_vars=frozenset({"d"}))
    assert _ev('String.Format("{0:yyyy/MM/dd} 分{1}{2}", d, Environment.NewLine, 3)', scope,
               d=datetime.datetime(2026, 1, 5, 13, 4, 5)) == "2026/01/05 分" + os.linesep + "3"
    assert _ev('String.Format("{0:yyyy/MM/dd}", d)', d=datetime.date(2026, 1, 5)) == "2026/01/05"
    with pytest.raises(_STOPS):
        _ev('String.Format("{0:D3}", 5)')  # 数値の書式は変換しない(実行時に止める)
    for expr in ('String.Format("{0} {1}", "only")', 'String.Format("a}b", 1)', 'String.Format("[{0}]", Nothing)',
                 'String.Format("{0,5}", 1)', 'String.Format(fmt, 1)', 'String.Format("{ 0}", 1)'):
        with pytest.raises(_STOPS):
            _render(expr)


def test_string_format_evaluates_each_argument_once():
    code = _render('String.Format("{0}{0}", Now)')
    assert code.count("datetime.datetime.now()") == 1


@pytest.mark.parametrize(("path", "expected"), [
    ("C:\\a\\b.txt", "C:\\a"), ("C:\\a\\", "C:\\a"), ("C:\\", None), ("b.txt", ""), ("C:/a/b.txt", "C:\\a"),
    ("C:\\a\\\\b.txt", "C:\\a"), ("\\\\srv\\share\\a.txt", "\\\\srv\\share"), ("\\\\srv\\share", None),
    ("a\\b", "a"), ("C:", None), ("C:a.txt", "C:"), ("/a/b", "\\a"), ("a/", "a"), ("\\a", "\\"), ("", None),
])
def test_path_get_directory_name_like_run47(path, expected):
    assert _ev("Path.GetDirectoryName(p)", p=path) == expected
    assert _ev("System.IO.Path.GetDirectoryName(p)", p=path) == expected


def test_path_get_full_path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert _ev('Path.GetFullPath("Logs")') == os.path.join(str(tmp_path), "Logs")
    if os.name != "nt":
        assert _ev('Path.GetFullPath("Logs/")') == os.path.join(str(tmp_path), "Logs") + "/"
    with pytest.raises(ValueError):
        _ev('Path.GetFullPath("")')


def test_is_null_or_empty_and_business_rule_exception_argument():
    assert _ev('String.IsNullOrEmpty(" ").ToString & String.IsNullOrEmpty("").ToString') == "FalseTrue"
    scope = ScopeInfo(datetime_vars=frozenset({"d"}))
    code = _render('New BusinessRuleException("過去の日付です: " + d.ToString("yyyy/MM/dd"))', scope)
    assert code.startswith("BusinessRuleException(")


def test_review_e236666_followups():
    """レビュー: AsEnumerable().ToList は表のコピー、配列を String.Format・Join に渡さない、Char の変換、
    Distinct は文字列だけ、列は名前で読む、ラムダの引数の大文字小文字、3 つの \\ の始まり、入れ子の描画の時間。"""
    import time
    scope = ScopeInfo(data_table_vars=frozenset({"dt"}))
    dt = [{"k": "x"}, {"k": "x"}, {"k": "y"}]
    rows = _ev("dt.AsEnumerable().ToList", scope, dt=dt)
    assert rows == dt and rows is not dt
    with pytest.raises(_STOPS):
        _ev('String.Format("{0}", x.Split(","c))', x="a,b")
    with pytest.raises(_STOPS):
        _ev('String.Format("{0}{1}", xs, 1)', xs=["a"])
    with pytest.raises(_STOPS):
        _ev('String.Join(",", dt.AsEnumerable())', scope, dt=dt)
    for expr in ('Convert.ToInt32("5"c)', 'CInt("5"c)'):
        with pytest.raises(_STOPS):
            _render(expr)
    with pytest.raises(_STOPS):
        _ev("String.Join(\",\", xs.Distinct.ToList)", ScopeInfo(sequence_vars=frozenset({"xs"})), xs=[1, 1.0, True])
    with pytest.raises(_STOPS):
        _ev('dt.Rows(0)(0)', scope, dt=dt)
    with pytest.raises(_STOPS):
        _ev('dt.Rows(0)("K")', scope, dt=dt)
    assert _ev('String.Join(",", dt.AsEnumerable.Select(Function(R) r("k").ToString))', scope, dt=dt) == "x,x,y"
    with pytest.raises(_STOPS):
        _ev("Path.GetDirectoryName(p)", p="\\\\\\a\\b")
    expr = "a"
    for _ in range(16):
        expr = f"{expr}.Substring(0, x.Length)"
    start = time.monotonic()
    _render(expr)
    assert time.monotonic() - start < 2


def test_finding356_no_passthrough_of_unconfirmed_members():
    """知見356: 確かめた変換の無いメンバー・VB の組み込みは素通しせず TODO にする。"""
    scope = ScopeInfo(canonical_names={n: n for n in ("ex", "d", "lst", "arr", "dict", "row")},
                      variable_names=frozenset({"ex", "d", "lst", "arr", "dict", "row"}),
                      exception_vars=frozenset({"ex"}), datetime_vars=frozenset({"d"}),
                      sequence_vars=frozenset({"lst", "arr"}))
    for expr in ("ex.Source", "ex.StackTrace", "ex.InnerException", "ex.GetType.FullName", "arr.FirstOrDefault", "dict.Keys",
                 "lst.Max", "row.ItemArray", "d.DayOfWeek", "Timer", 'lst.IndexOf("a")', "CultureInfo.InvariantCulture",
                 "DBNull.Value", "x.Foo.Bar"):
        with pytest.raises(_STOPS):
            _render(expr, scope)
    assert _render('arr.Contains("a")', scope) == "('a') in (arr)"
    assert _ev("vbNewLine & vbNullString & vbNullChar") == "\r\n\0"
    d = datetime.datetime(2026, 3, 4, 5, 6, 7, 891234)
    assert [_ev(f"d.{m}", scope, d=d) for m in ("Year", "Month", "Day", "Hour", "Minute", "Second", "Millisecond",
                                               "DayOfYear")] == [2026, 3, 4, 5, 6, 7, 891, 63]
    assert _ev("d.Date", scope, d=d) == datetime.datetime(2026, 3, 4)
    assert _ev("d.Date", scope, d=datetime.date(2026, 3, 4)) == datetime.datetime(2026, 3, 4)
    assert _ev("d.Year", scope, d=None) == 1  # Nothing の DateTime は MinValue
    assert _ev("d.Millisecond.ToString", scope, d=d) == "891"


def test_review_fd3c481_followups():
    scope = ScopeInfo(canonical_names={n: n for n in ("d", "lst", "arr", "s")},
                      variable_names=frozenset({"d", "lst", "arr", "s"}), datetime_vars=frozenset({"d"}),
                      sequence_vars=frozenset({"lst", "arr"}))
    today = datetime.date.today()
    assert _ev("Now.Date.Equals(Today)") is True
    assert _ev("d.Equals(Today)", scope, d=datetime.datetime.combine(today, datetime.time())) is True
    assert _ev("Today.Equals(d.Date)", scope, d=datetime.datetime.combine(today, datetime.time(9))) is True
    for expr in ("Convert.ToInt32(ChrW(53))", "lst.ToString", "arr.ToString()", 's.Split(","c).ToString',
                 's.Split(","c).ToList.IndexOf("a")', 's.Split(","c).ToList.LastIndexOf("a")', "lst.Equals(arr)",
                 "vbObjectError", "FreeFile", "arr.Select(Function(len) len.Length).ToList"):
        with pytest.raises(_STOPS):
            _render(expr, scope)
    assert _ev("lst.Count()", scope, lst=["a", "b"]) == 2
    assert _ev("lst.Count().ToString", scope, lst=["a", "b"]) == "2"
    assert _ev("lst.First()", scope, lst=["a", "b"]) == "a"
    assert _ev('String.Join(",", lst)', scope, lst=["a", None, "c"]) == "a,,c"
    assert _ev('String.Join("-", arr)', scope, arr=[1, True, 2.5]) == "1-True-2.5"


def test_linq_where_any_all_first_last_count():
    """知見359: ラムダ付きの Where・Any・All・First・Last・Count(文書の Enumerable の意味)。"""
    scope = ScopeInfo(sequence_vars=frozenset({"arr", "rows"}), data_row_sequence_vars=frozenset({"rows"}),
                      data_table_vars=frozenset({"dt"}))
    arr = ["a", "", "b", "bc"]
    assert _ev('arr.Where(Function(a) a <> "").ToList', scope, arr=arr) == ["a", "b", "bc"]
    assert _ev('arr.Where(Function(a) a <> "").ToArray()', scope, arr=arr) == ["a", "b", "bc"]
    assert _ev('arr.Where(Function(a) a <> "").Select(Function(a) a & "!").Distinct().ToArray', scope,
               arr=arr + ["a"]) == ["a!", "b!", "bc!", ]
    assert _ev('String.Join(",", arr.Where(Function(a) a <> ""))', scope, arr=arr) == "a,b,bc"
    assert _ev('"a,,b".Split(","c).Where(Function(s) s <> "").ToList', scope) == ["a", "b"]
    assert _ev('arr.Any(Function(a) a = "b")', scope, arr=arr) is True
    assert _ev("arr.Any", scope, arr=[]) is False and _ev("arr.Any()", scope, arr=[""]) is True
    assert _ev('arr.All(Function(a) a <> "")', scope, arr=arr) is False
    assert _ev('arr.All(Function(a) a <> "")', scope, arr=[]) is True
    assert _ev("arr.First", scope, arr=arr) == "a" and _ev("arr.Last()", scope, arr=arr) == "bc"
    assert _ev('arr.First(Function(a) a.Length = 2)', scope, arr=arr) == "bc"
    assert _ev('arr.Count(Function(a) a = "")', scope, arr=arr) == 1
    assert _ev('arr.Where(Function(a) a = "z").Count() = 0', scope, arr=arr) is True
    for expr, message in (('arr.First', "no elements"), ('arr.Last', "no elements"),
                          ('arr.First(Function(a) a = "z")', "no matching element"),
                          ('arr.Where(Function(a) a = "z").First()', "no elements")):
        with pytest.raises(ValueError, match=message):  # 空の列の First・Last(.NET は InvalidOperationException)
            _ev(expr, scope, arr=arr if "z" in expr else [])
    # Where は遅延: First は見つかったところで止まり、後ろの要素の条件を評価しない
    assert _ev('arr.Where(Function(a) 1 \\ a.Length = 1).First', scope, arr=["a", ""]) == "a"
    assert _ev('arr.Any(Function(a) 1 \\ a.Length = 1)', scope, arr=["a", ""]) is True
    # DataTable の行・DataRow[] の変数の要素は行として読む
    dt = [{"ID": "1", "名": "x"}, {"ID": "2", "名": "y"}]
    assert _ev('dt.AsEnumerable().Where(Function(r) r("ID").ToString = "2").First()("名").ToString', scope, dt=dt) == "y"
    assert _ev('dt.AsEnumerable().Where(Function(Row) Row("ID").ToString = "3").Count() = 0', scope, dt=dt) is True
    assert _ev('rows.Where(Function(Row) Row("名").ToString <> "x").Select(Function(Row) Row("ID").ToString)'
               '.Distinct().ToArray()', scope, rows=dt) == ["2"]


def test_linq_forms_left_as_todo():
    scope = ScopeInfo(sequence_vars=frozenset({"arr"}))
    for expr in ('arr.Select(Function(a) a.Trim).First',  # Select を全部先に評価するので途中で止まらない
                 'arr.Select(Function(a) a.Trim).Any(Function(a) a = "")',
                 'arr.Last(Function(a) a = "")', 'arr.Where(Function(a) a = "").Last',  # .NET の版で後ろから調べる
                 'arr.Select(Function(a) a.Trim).Where(Function(a) a = "").ToList',  # .NET は要素ごとに交互に評価する
                 'arr.Any(Function(os) os = "")',  # 生成コードのモジュール名を隠す
                 'arr.Where(Function(a) a <> "")',  # 遅延のまま
                 'arr.FirstOrDefault', 'arr.OrderBy(Function(a) a).ToList'):
        with pytest.raises(_STOPS):
            _render(expr, scope)


def test_string_position_methods_check_the_range():
    """知見360: Substring・Remove・Insert は範囲の外で ArgumentOutOfRangeException(Python のスライスは黙る)。"""
    assert _ev("s.Substring(1)", s="abc") == "bc" and _ev("s.Substring(3)", s="abc") == ""
    assert _ev("s.Substring(1, 2)", s="abcd") == "bc" and _ev("s.Substring(4, 0)", s="abcd") == ""
    assert _ev("s.Remove(1)", s="abc") == "a" and _ev("s.Remove(s.Length - 1)", s="abc") == "ab"
    assert _ev("s.Remove(0, 1)", s="abc") == "bc" and _ev("s.Remove(3, 0)", s="abc") == "abc"
    assert _ev('s.Insert(0, "x")', s="abc") == "xabc" and _ev('s.Insert(3, "x")', s="abc") == "abcx"
    assert _ev('s.Remove(i, 1).Insert(i, "|")', s="a,b", i=1) == "a|b"
    for expr in ("s.Substring(-1)", "s.Substring(4)", "s.Substring(1, 3)", "s.Substring(0, -1)", "s.Remove(-1)",
                 "s.Remove(4)", "s.Remove(2, 2)", 's.Insert(4, "x")', 's.Insert(-1, "x")'):
        with pytest.raises(IndexError, match="ArgumentOutOfRangeException"):
            _ev(expr, s="abc")
    with pytest.raises(AttributeError, match="NullReferenceException"):
        _ev("s.Substring(0)", s=None)
    for expr in ('s.Insert(0, t)', 's.Insert(4, t)'):  # 値の Nothing は位置より先に調べる
        with pytest.raises(TypeError, match="ArgumentNullException"):
            _ev(expr, s="abc", t=None)
    # 止める: Remove(Length) は .NET の版で違う、BMP の外の文字は UTF-16 の位置とずれる、文字列でない(Dictionary.Remove など)
    for expr, kw in (("s.Remove(3)", {"s": "abc"}), ("s.Substring(1)", {"s": "a\U0001F600b"}),
                     ('s.Remove("k")', {"s": {"k": 1}}), ("s.Substring(t)", {"s": "abc", "t": 1.0}),
                     ("s.Substring(0, t)", {"s": "abc", "t": None}), ("s.Substring(t)", {"s": "abc", "t": None}),
                     ("s.Remove(1, t)", {"s": "abc", "t": None})):  # 位置の None は省略と違う(レビュー)
        with pytest.raises(_STOPS):
            _ev(expr, **kw)
    with pytest.raises(NotImplementedError):  # 配列・List の Insert・Remove は List のメソッド
        _render('lst.Insert(0, "a")', ScopeInfo(sequence_vars=frozenset({"lst"})))


# 知見361: 実機 run 48・49(.NET 10、Invariant と ja-JP の CompareInfo)で測った値。カルチャの規則と文字コードの比較が
# 同じになる文字だけ変換し、違いの出る文字は止める
@pytest.mark.parametrize(("s", "v", "expected"), [
    ('[abc]', '[', (0, 0, True, False)),
    ('abcabc', 'bc', (1, 4, False, True)),
    ('abc', '', (0, 3, True, True)),
    ('\r\n', '\t', (-1, -1, False, False)),
    ('A:b', 'a:', (-1, -1, False, False)),
    ('caf\xe9', 'cafe', (-1, -1, False, False)),
    ('caf\xe9', 'caf', (0, 0, True, False)),
    ('\xe9a', 'a', (1, 1, False, True)),
    ('\u682a\u5f0f\u4f1a\u793eABC', 'ABC', (4, 4, False, True)),
    ('Stra\xdfe', 'ss', (-1, -1, False, False)),
    ('a\u3164b', 'ab', (-1, -1, False, False)),
    ('\xa0', ' ', (-1, -1, False, False)),
    ('a\xa0b', 'a b', (-1, -1, False, False)),
    ('a\xa0b', 'b', (2, 2, False, True)),
    ('\uff21', 'A', None),
    ('a\u3000b', 'a b', None),
    ('e\u0301', 'e', None),
    ('a\xadb', 'ab', None),
    ('a\x00b', 'ab', None),
    ('a\x7fb', 'ab', None),
    ('\u212a', 'K', None),
    ('\U0001f600a', 'a', None),
    ('\u30ab', '\u30ab', None),
    ('x', 1, None),
    ('\u4ee4\u548c\u3007\u5e74', '0', None),
    ('No.\u0e51', '1', None),
    ('x\u0640y', 'xy', None),
    ('A\uff9e', 'A', None),
])
def test_string_search_like_run48(s, v, expected):
    exprs = ["s.IndexOf(v)", "s.LastIndexOf(v)", "s.StartsWith(v)", "s.EndsWith(v)"]
    if expected is None:
        for e in exprs:
            with pytest.raises(_STOPS):
                _ev(e, s=s, v=v)
    else:
        assert tuple(_ev(e, s=s, v=v) for e in exprs) == expected


def test_string_search_nothing():
    with pytest.raises(AttributeError):
        _ev('s.IndexOf("a")', s=None)
    with pytest.raises(TypeError):
        _ev("s.StartsWith(v)", s="a", v=None)


# 知見364: 数値の ToString(書式)。期待値は実機 run 54(design/evidence/uipath_numfmt_probe/run54.txt、ja-JP を明示した結果と Invariant の結果が同じ)
@pytest.mark.parametrize(("x", "fmt", "expected"), [
    (5, "D3", "005"), (-5, "D3", "-005"), (0, "D3", "000"), (1234567, "D3", "1234567"), (5, "D", "5"),
    (5, "d3", "005"), (5, "D0", "5"), (-5, "D9", "-000000005"), (-2147483648, "D9", "-2147483648"),
    (5, "000", "005"), (-5, "0000000000", "-0000000005"), (1234567, "000", "1234567"), (0, "0000000000", "0000000000"),
    (1234567, "N0", "1,234,567"), (-5, "N2", "-5.00"), (123456789012, "N1", "123,456,789,012.0"), (5, "n0", "5"),
    (3.5, "N0", "4"), (1234567.5, "N0", "1,234,568"), (2.675, "N1", "2.7"), (5.0, "N2", "5.00"), (12.3456, "N0", "12"), (-1234.5678, "N2", "-1,234.57"), (0.0, "N1", "0.0"),
])
def test_number_to_string_format_like_run54(x, fmt, expected):
    assert _ev(f'x.ToString("{fmt}")', x=x) == expected


def test_number_to_string_format_stops_where_unmeasured():
    # D の Double は FormatException、0 のカスタム書式の Double は 0 から遠い方へ丸める、NaN・∞、Decimal(2.5D の N0 は 3)
    for x, fmt in [(2.0, "D3"), (2.5, "000"), (float("nan"), "N0"), (float("inf"), "N2"), (True, "D3"), ("5", "D3"),
                   (__import__("decimal").Decimal("2.5"), "N0"), (datetime.datetime(2026, 1, 5), "D3"),
                   # Double の偶数丸め(run 54: 2.5→2、0.125→0.12、1.005→1.00、-0.4→-0)と Decimal(2.5D→3、1.005D→1.01)が
                   # 違う値・負の 0。Decimal の変数も生成コードでは float なので止める
                   (2.5, "N0"), (-2.5, "N0"), (0.5, "N0"), (1.005, "N2"), (0.125, "N2"),
                   (2.675, "N2"), (-0.4, "N0"), (-0.0, "N2"), (123456789012345678901.0, "N0")]:
        with pytest.raises(_STOPS):
            _ev(f'x.ToString("{fmt}")', x=x)
    for fmt in ("N", "N3", "0.00", "#,##0", "D100", "C0", "P1", "E2", "F2", "X4"):  # 桁の無い N は ja-JP が 3 桁
        with pytest.raises(_STOPS):
            _render(f'x.ToString("{fmt}")')
    with pytest.raises(_STOPS):  # 日付と分かっている変数の "D" は日付の標準の書式
        _render('d.ToString("D")', ScopeInfo(datetime_vars=frozenset({"d"})))


# 知見365: Convert.ToDouble と TimeSpan.FromX。期待値は実機 run 55(design/evidence/uipath_todouble_probe/run55.txt)
@pytest.mark.parametrize(("x", "expected"), [
    ("1,234.5", 1234.5), (" 12 ", 12.0), ("1e3", 1000.0), ("1E+3", 1000.0), ("-1.5", -1.5), ("1.", 1.0), (".5", 0.5),
    ("1,2,3", 123.0), ("+5", 5.0), ("1e400", float("inf")), ("1e-400", 0.0), ("0.1", 0.1), ("\t3\n", 3.0),
    ("1,,2", 12.0), ("123456789012345678901234567890", 1.2345678901234568e29),
    (None, 0.0), (True, 1.0), (False, 0.0), (3, 3.0), (123456789012345678, 1.2345678901234568e17), (2.5, 2.5),
])
def test_convert_to_double_like_run55(x, expected):
    result = _ev("Convert.ToDouble(x)", x=x)
    assert type(result) is float and result == expected
    assert str(_ev("Convert.ToDouble(x)", x="-0")) == "-0.0"


def test_convert_to_double_stops_where_unmeasured():
    # run 55 で FormatException のもの・カルチャで変わる Infinity・NaN・型の違うもの
    for x in ["(1)", "$1", "１２", "1_0", "", " ", "&H10", ",5", "1 000", "0x10", "−5", "1.5e", "5-", "1.5.",
              "　3　", "1.234,5", "1d", "Infinity", "NaN", "∞", __import__("decimal").Decimal("2.5"),
              datetime.datetime(2026, 1, 5), ["1"]]:
        with pytest.raises(_STOPS):
            _ev("Convert.ToDouble(x)", x=x)


@pytest.mark.parametrize(("expr", "ticks"), [
    ("TimeSpan.FromSeconds(1.5)", 15000000), ("TimeSpan.FromSeconds(10)", 100000000),
    ("TimeSpan.FromMilliseconds(-1.5)", -15000), ("TimeSpan.FromMinutes(0.1)", 60000000), ("TimeSpan.FromDays(1)", 864000000000),
    ("TimeSpan.FromMilliseconds(1500)", 15000000), ("System.TimeSpan.FromSeconds(0.1 + 0.2)", 3000000),
    ("TimeSpan.FromSeconds(-0.00000005)", 0), ("TimeSpan.FromMilliseconds(0.00001)", 0), ("TimeSpan.FromHours(1)", 36000000000),
])
def test_timespan_from_like_run55(expr, ticks):
    assert _ev(expr) == datetime.timedelta(microseconds=ticks // 10)


def test_timespan_from_stops_or_raises():
    # 1 マイクロ秒より細かい値(0.5 ms は 5000 tick で表せるが 1.23456789 ms は 12345 tick)
    for expr, x in (("TimeSpan.FromMilliseconds(1.23456789)", 0), ("TimeSpan.FromSeconds(x)", 1e-7),
                    ("TimeSpan.FromHours(1.000000001)", 0), ("TimeSpan.FromSeconds(x)", "2"), ("TimeSpan.FromSeconds(x)", True)):
        with pytest.raises(_STOP_NS["UnresolvedVbExpression"]):
            _ev(expr, x=x)
    assert _ev("TimeSpan.FromMilliseconds(0.5)") == datetime.timedelta(microseconds=500)
    with pytest.raises(OverflowError):  # .NET は OverflowException
        _ev("TimeSpan.FromSeconds(x)", x=1e15)
    with pytest.raises(ValueError):  # .NET は ArgumentException
        _ev("TimeSpan.FromSeconds(x)", x=float("nan"))


def test_timespan_with_today_and_division():
    # レビュー 501bbb5: Today は 0 時の DateTime。date + timedelta のように時刻を捨てない
    today = datetime.date.today()
    midnight = datetime.datetime(today.year, today.month, today.day)
    assert _ev("Today + TimeSpan.FromHours(9)") == midnight + datetime.timedelta(hours=9)
    assert _ev("Today - TimeSpan.FromHours(1)") == midnight - datetime.timedelta(hours=1)
    assert _ev("d + TimeSpan.FromMinutes(30)", d=today) == midnight + datetime.timedelta(minutes=30)
    assert _ev("Today - Today") == datetime.timedelta(0)
    # TimeSpan / 数: 割り切れてマイクロ秒で表せるときだけ(丸め方は測っていない)
    assert _ev("TimeSpan.FromSeconds(3) / 2") == datetime.timedelta(seconds=1.5)
    assert _ev("TimeSpan.FromSeconds(1) / 0.5") == datetime.timedelta(seconds=2)
    for x in (3, float("nan"), "2", None, True):
        with pytest.raises(_STOP_NS["UnresolvedVbExpression"]):
            _ev("TimeSpan.FromSeconds(1) / x", x=x)
    with pytest.raises(OverflowError):  # .NET は OverflowException
        _ev("TimeSpan.FromSeconds(1) / x", x=0)
    assert _ev("TimeSpan.FromSeconds(3) / TimeSpan.FromSeconds(2)") == 1.5


@pytest.mark.parametrize(("text", "expected"), [
    # 知見366: 指数の付いたリテラルは Double、整数の型文字は整数、R は Double(VB の言語仕様)
    ("1E3", 1000.0), ("1.5e-3", 0.0015), ("2E+2", 200.0), ("10L", 10), ("5UI", 5), ("7s", 7), ("3R", 3.0),
    ("CStr(1E3)", "1000"), ("CStr(3R)", "3"), ("10L \\ 3", 3), ("TimeSpan.FromSeconds(1E3)", datetime.timedelta(seconds=1000)),
    ("5Ui", 5), ("1E-400", 0.0), ("ChrW(65L)", "A"),
    # レビュー 4949746: 数字の直後の演算子は分ける。大きい Long の Mod・\ は float の割り算を経由しない
    ("3And 1", 1), ("10Mod 3", 1), ("1Or 2", 3), ("9223372036854775807L Mod 10L", 7), ("-7 Mod 3", -1), ("7 Mod -3", 1),
    ("9223372036854775807L \\ 10L", 922337203685477580), ("67 \\ -3", -22), ("-7.5 \\ 2", -4), ("7.5 \\ 2", 4),
    ("1E20 Mod 3", 1.0), ("-5.5 Mod 2", -1.5),
])
def test_number_literal_exponent_and_type_char(text, expected):
    value = _ev(text)
    assert value == expected and type(value) is type(expected)


def test_number_literal_decimal_single_and_invalid():
    # Decimal・Single は float で持つので変換しない。ULong は単項マイナスで Decimal になる(レビュー 4949746)
    for text in ("1.5D", "10d", "2.5F", "1E3D", "-1UL / 3", "5uL"):
        with pytest.raises(NotImplementedError, match="Decimal/Single/ULong"):
            _render(text)
    for text in ("CStr(1E15)", "CStr(1E-5)", '"a" & 1E21'):  # %g の指数表記は .NET と違う
        with pytest.raises(_STOP_NS["UnresolvedVbExpression"]):
            _ev(text)
    for text in ("1.5L", "1E3I", "1E400", "10Lx"):  # VB でもコンパイルエラー → 解析しない
        with pytest.raises(NotImplementedError, match="failed to parse"):
            _render(text)


@pytest.mark.parametrize(("c", "flags"), [
    # 知見367(実機 run 56): IsUpper, IsLower, IsDigit, IsLetter, IsLetterOrDigit, IsNumber, IsPunctuation, IsWhiteSpace
    ("A", (1, 0, 0, 1, 1, 0, 0, 0)), ("a", (0, 1, 0, 1, 1, 0, 0, 0)), ("5", (0, 0, 1, 0, 1, 1, 0, 0)),
    ("ǅ", (0, 0, 0, 1, 1, 0, 0, 0)), ("٣", (0, 0, 1, 0, 1, 1, 0, 0)), ("²", (0, 0, 0, 0, 0, 1, 0, 0)),
    ("Ⅻ", (0, 0, 0, 0, 0, 1, 0, 0)), ("　", (0, 0, 0, 0, 0, 0, 0, 1)), ("\x85", (0, 0, 0, 0, 0, 0, 0, 1)),
    ("\t", (0, 0, 0, 0, 0, 0, 0, 1)), ("、", (0, 0, 0, 0, 0, 0, 1, 0)), ("ª", (0, 0, 0, 1, 1, 0, 0, 0)),
    ("ｱ", (0, 0, 0, 1, 1, 0, 0, 0)), ("Ａ", (1, 0, 0, 1, 1, 0, 0, 0)), ("５", (0, 0, 1, 0, 1, 1, 0, 0)),
    ("$", (0, 0, 0, 0, 0, 0, 0, 0)), ("\ud800", (0, 0, 0, 0, 0, 0, 0, 0)),
])
def test_char_is_like_run56(c, flags):
    names = ("IsUpper", "IsLower", "IsDigit", "IsLetter", "IsLetterOrDigit", "IsNumber", "IsPunctuation", "IsWhiteSpace")
    assert tuple(int(_ev(f"Char.{n}(c)", c=c)) for n in names) == flags
    assert _ev("System.Char.IsUpper(s.Chars(1))", s="aB") is True


def test_char_is_and_chars_stop_or_raise():
    # 片方で未割り当て・Unicode 17 で分類が変わった文字、1 文字でない値、BMP の外の文字は止める
    for c in ("͸", "꟎", "ʕ", "ab", "", "\U0001d400", None, 5):
        with pytest.raises(_STOP_NS["UnresolvedVbExpression"]):
            _ev("Char.IsLetter(c)", c=c)
    assert _ev('"abc".Chars(0)') == "a" and _ev("s.Chars(2)", s="abc") == "c"
    for i in (-1, 3):  # .NET は IndexOutOfRangeException(Python のように後ろから数えない)
        with pytest.raises(IndexError):
            _ev("s.Chars(i)", s="abc", i=i)
    with pytest.raises(AttributeError):  # NullReferenceException
        _ev("s.Chars(0)", s=None)
    for s, i in (("abc", 1.0), ("abc", True), ("\U0001d400a", 1), (["a"], 0)):
        with pytest.raises(_STOP_NS["UnresolvedVbExpression"]):
            _ev("s.Chars(i)", s=s, i=i)


def test_char_is_whole_bmp_like_run56(monkeypatch):
    # 知見367: 止めない文字は、run 56(.NET 10)の結果とすべて同じ
    import pathlib
    import re
    import unicodedata
    text = (pathlib.Path(__file__).parent.parent / "design/evidence/uipath_charis_probe/run56.txt").read_text(encoding="utf-8")
    ns = {"_unresolved_vb_expr": _STOP_NS["_unresolved_vb_expr"]}
    exec(render.VB_NET_HELPERS["_net_char_is"], ns)  # noqa: S102
    char_is = ns["_net_char_is"]
    for name, ranges in re.findall(r"ci_(\w+)=([0-9A-F,-]*)", text):
        expected = {i for r in ranges.split(",") if r for a, _, b in [r.partition("-")]
                    for i in range(int(a, 16), int(b or a, 16) + 1)}
        for i in range(0x10000):
            try:
                assert char_is(name, chr(i)) == (i in expected), (name, hex(i))
            except _STOP_NS["UnresolvedVbExpression"]:
                pass
    monkeypatch.setattr(unicodedata, "unidata_version", "18.0.0")  # 測っていない新しい Unicode では止める
    with pytest.raises(_STOP_NS["UnresolvedVbExpression"]):
        char_is("IsUpper", "A")


def test_chars_equals_and_unpaired_surrogate():
    # レビュー b2cdacc: Char.Equals(String) は .NET では偽(Equals(Object))。対になっていないサロゲートで例外にしない
    with pytest.raises(NotImplementedError, match="Char.Equals"):
        _render('s.Chars(0).Equals("a")')
    assert _ev("s.Chars(0)", s="\ud800b") == "\ud800"  # .NET も UTF-16 の 1 単位をそのまま返す
    for text in ("Char.ToUpper(c)", "System.Char.IsControl(c)", "s.Chars()", "s.Chars(1, 2)"):
        with pytest.raises(NotImplementedError):
            _render(text)


# 知見368: 実機 run 57(.NET 10.0.15、Windows)の Path.GetFileName・GetExtension・GetFileNameWithoutExtension
_RUN57_PATHS = [
    ('a.txt', 'a.txt', '.txt', 'a'),
    ('sub\\a.txt', 'a.txt', '.txt', 'a'),
    ('..\\a.txt', 'a.txt', '.txt', 'a'),
    ('C:\\x\\a.txt.', 'a.txt.', '', 'a.txt'),
    ('C:\\x\\a.txt  ', 'a.txt  ', '.txt  ', 'a'),
    ('C:\\x\\a.txt. .', 'a.txt. .', '', 'a.txt. '),
    ('C:\\', '', '', ''),
    ('C:\\x\\.bashrc', '.bashrc', '.bashrc', ''),
    ('C:\\x\\a.', 'a.', '', 'a'),
    ('C:\\x\\a.b.c', 'a.b.c', '.c', 'a.b'),
    ('C:\\x\\dir\\', '', '', ''),
    ('C:/x/y.txt', 'y.txt', '.txt', 'y'),
    ('C:\\x\\a\\..\\b.txt', 'b.txt', '.txt', 'b'),
    ('C:\\x\\.\\b.txt', 'b.txt', '.txt', 'b'),
    ('\\\\server\\share\\f.txt', 'f.txt', '.txt', 'f'),
    ('\\\\server\\share\\', '', '', ''),
    ('\\\\server\\share', '', '', ''),
    ('C:a.txt', 'a.txt', '.txt', 'a'),
    ('\\a.txt', 'a.txt', '.txt', 'a'),
    ('  ', '  ', '', '  '),
    ('', '', '', ''),
    (' a.txt', ' a.txt', '.txt', ' a'),
    ('C:\\x\\a .txt', 'a .txt', '.txt', 'a '),
    ('C:\\x\\dir.d\\file', 'file', '', 'file'),
    ('\\\\?\\C:\\x\\a.txt.', 'a.txt.', '', 'a.txt'),
    ('C:\\x\\con', 'con', '', 'con'),
    ('C:\\x\\a.txt:stream', 'a.txt:stream', '.txt:stream', 'a'),
    ('C:\\x\\a.b:s', 'a.b:s', '.b:s', 'a'),
    ('C:\\x\\a*b.txt', 'a*b.txt', '.txt', 'a*b'),
    ('...', '...', '', '..'),
    ('C:\\x\\..', '..', '', '.'),
    ('C:\\x\\...', '...', '', '..'),
    ('.', '.', '', ''),
    ('a..', 'a..', '', 'a.'),
    ('C:.txt', '.txt', '.txt', ''),
    ('C:\\x\\a.txt\\\\', '', '', ''),
    ('x/y.z/w', 'w', '', 'w'),
    ('C:\\x\\\\\\a.txt', 'a.txt', '.txt', 'a'),
    ('a.TXT', 'a.TXT', '.TXT', 'a'),
    (None, None, None, None),
]


@pytest.mark.parametrize(("path", "name", "ext", "stem"), _RUN57_PATHS)
def test_path_parts_like_run57(path, name, ext, stem):
    assert _ev("Path.GetFileName(p)", p=path) == name
    assert _ev("System.IO.Path.GetExtension(p)", p=path) == ext
    assert _ev("Path.GetFileNameWithoutExtension(p)", p=path) == stem


def test_file_info_members(tmp_path):
    f = tmp_path / "a.b.txt"
    f.write_text("12345", encoding="utf-8")
    p = str(f)
    assert _ev("New FileInfo(p).FullName", p=p) == p
    assert _ev("New FileInfo(p).Name", p=p) == "a.b.txt"
    assert _ev("New FileInfo(p).DirectoryName", p=p) == str(tmp_path).replace("/", "\\")  # .NET(Windows)の区切り
    assert _ev("New System.IO.FileInfo(p).Extension", p=p) == ".txt"
    assert _ev("New FileInfo(p).Length", p=p) == 5
    for missing in (str(tmp_path / "nope.txt"), str(tmp_path)):  # 無いファイルもフォルダーも FileNotFoundException(run 57)
        with pytest.raises(FileNotFoundError):
            _ev("New FileInfo(p).Length", p=missing)
    with pytest.raises(TypeError):
        _ev("New FileInfo(p).Name", p=None)
    with pytest.raises(ValueError):
        _ev("New FileInfo(p).Name", p="")
    scope = ScopeInfo(file_info_vars=frozenset({"fi"}), canonical_names={"fi": "fi"})
    full = _ev("New FileInfo(p)", p=p)
    assert _ev("fi.DirectoryName", scope, fi=full).replace("\\", "/") == str(tmp_path)
    assert _ev('fi.Extension = ".txt" Or fi.Extension = ".png"', scope, fi=full) is True
    assert _ev("fi.Name.ToUpper", scope, fi=full) == "A.B.TXT"
    assert _render("Directory.Exists(fi.DirectoryName)", scope) == "os.path.isdir(_vb_path_dirname(_net_fi(fi)))"  # 区切りは \\ なので Windows で
    # 変数の Length は .NET が最初の値を持ち続ける。ToString は元のパス(run 57)で FullName からは戻せない
    for text in ("fi.Length", "fi.ToString", "fi.Exists", "New FileInfo(p).ToString", "fi.Length.ToString"):
        with pytest.raises(NotImplementedError):
            _render(text, scope)


def test_file_info_name_that_differs_from_full_path_stops():
    """Windows では a.txt. の FullName は a.txt(末尾の . を消す)だが Name は a.txt.(run 57)。違えば止める。"""
    ns: dict[str, object] = {}
    exec(render.VB_NET_HELPERS["_net_file_info"] + render.VB_NET_HELPERS["_vb_path_filename"], ns)  # noqa: S102
    ns["_unresolved_vb_expr"] = _STOP_NS["_unresolved_vb_expr"]
    ns["_vb_full_path"] = lambda p: "C:\\x\\" + p.rstrip(". ")
    with pytest.raises(_STOP_NS["UnresolvedVbExpression"]):
        ns["_net_file_info"]("a.txt.")
    assert ns["_net_file_info"]("a.txt") == "C:\\x\\a.txt"


def test_file_info_review_followups(tmp_path):
    """知見368 のレビュー: Nothing の変数のメンバーは .NET では NullReferenceException。暗黙の文字列化(元のパス)は TODO。"""
    scope = ScopeInfo(file_info_vars=frozenset({"fi"}), canonical_names={"fi": "fi"})
    for member in ("Name", "Extension", "DirectoryName", "FullName"):
        with pytest.raises(AttributeError):
            _ev(f"fi.{member}", scope, fi=None)
    for text in ("fi", 'String.Format("{0}", fi)', '$"x{fi}"', "fi Is Nothing"):
        with pytest.raises(NotImplementedError):
            _render(text, scope)
    # ラムダの引数が同じ名前を隠すときは、その引数(String)
    assert _ev('String.Join(",", {"a", "b"}.Select(Function(fi) fi.ToUpper))', scope) == "A,B"
    # .NET のドライブは A〜Z だけ。ntpath は 1: もドライブと読むので止める(\??\ も)
    for path in ("1:x", "\\??\\a"):
        with pytest.raises(_STOP_NS["UnresolvedVbExpression"]):
            _ev("Path.GetFileName(p)", p=path)
    f = tmp_path / "a.txt"
    f.write_text("x", encoding="utf-8")
    with pytest.raises(_STOP_NS["UnresolvedVbExpression"]):  # 末尾の区切りの Length は測っていない
        _ev("New FileInfo(p).Length", p=str(f) + "/")


def test_string_variable_index_is_chars():
    """String の変数の `s(i)` は既定のプロパティ Chars(VB の言語仕様)。値は実機 run 56 の Chars と同じ。"""
    scope = ScopeInfo(string_vars=frozenset({"input"}), canonical_names={"input": "input"})
    assert _render("input(0)", scope) == "_vb_str_chars(input, 0)"
    assert _ev("Char.IsUpper(input(0)) OrElse Char.IsDigit(input(1))", scope, input="aB") is False
    assert _ev("input(2).ToString", scope, input="abc") == "c"
    with pytest.raises(IndexError):
        _ev("input(3)", scope, input="abc")
    with pytest.raises(NotImplementedError):  # Char.Equals(String) は .NET では偽(知見367)
        _render('input(0).Equals("a")', scope)
    # Char は Convert・Len で文字コード・大きさとして扱われる(.NET: Convert.ToInt32 は 53、Len は 2)。描かない
    for text in ("Convert.ToInt32(input(0))", "Convert.ToDouble(input(0))", "Len(input(0))", 'Len("a"c)',
                 "Convert.ToInt32(input.Chars(0))", "CInt(input(0))"):
        with pytest.raises(NotImplementedError):
            _render(text, scope)
    # ラムダの引数が隠すときは String の変数ではない(input は Python の組み込みの名前と重なるので w で)
    w_scope = ScopeInfo(string_vars=frozenset({"w"}), canonical_names={"w": "w"})
    with pytest.raises(NotImplementedError):
        _render('{"ab"}.Select(Function(w) w(0)).ToList', w_scope)


def test_collection_initializer_from():
    """知見371: `New List(Of T) From {…}`・`New Dictionary(Of K, V) From {{k, v}}`。項目の型が字面で分かるものだけ。"""
    assert _ev('New List(Of String) From {"a", "b"c, Nothing}') == ["a", "b", None]
    assert _ev("New List(Of Integer) From {1, -2}") == [1, -2]
    assert _ev('New Dictionary(Of String, Object) From {{"a", 1}, {"b", x}}', x=[3]) == {"a": 1, "b": [3]}
    assert _ev("New Dictionary(Of String, String) From {  }") == {}
    assert _ev('New Dictionary(Of String, Boolean) From {{"k", True}}') == {"k": True}
    s_scope = ScopeInfo(string_vars=frozenset({"s"}), canonical_names={"s": "s"})
    assert _ev('New Dictionary(Of String, String) From {{"k", s}}', s_scope, s="v") == {"k": "v"}
    assert _ev("From + 1", From=1) == 2  # 変数名の From はそのまま
    assert _ev('New Dictionary(Of String, Integer) From {{"a", 1}, {"A", 2}}') == {"a": 1, "A": 2}  # キーは大文字小文字を区別
    assert _ev("New List(Of Integer) From {-2147483648}") == [-2147483648]
    assert _ev("TimeSpan.FromSeconds(5)") == datetime.timedelta(seconds=5)
    for text in ['New List(Of String) From {1}',  # Option Strict Off なら "1" に変わる
                 "New List(Of Int64) From {x}",  # x の型が分からない
                 "New List(Of Byte) From {1, 300}",
                 "New List(Of Integer) From {1L}",
                 'New Dictionary(Of String, Object) From {{"a", 1}, {"a", 2}}',  # .NET は ArgumentException
                 "New Dictionary(Of String, Object) From {{k, 1}}",
                 'New Dictionary(Of String, Object) From {{Nothing, 1}}',
                 'New Dictionary(Of String, Object) From {"a"}',
                 'New HashSet(Of String) From {"a"}',
                 "New List(Of Object) From {{1}, 2}",  # .NET は [1, 2](各 {…} は Add の引数)
                 "New List(Of String) From {x}",
                 "New List(Of Byte) From {-1}",
                 "New List(Of Integer) From {-2147483649}",
                 'New Dictionary(Of String, Object) From {{"a"c, 1}, {"a", 2}}',  # Char と String の "a" は同じキー
                 'New Dictionary(Of String, Object) From {{1, 2}}']:
        with pytest.raises(NotImplementedError):
            render_expr(VbExpr(text))
