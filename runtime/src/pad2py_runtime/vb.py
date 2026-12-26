"""VB.NET・.NET の規則で動く部品(標準ライブラリだけを使う)。"""

import datetime as _vb_datetime
import os
import re
import time
from collections.abc import Callable
from typing import Any, NoReturn, TypeVar, cast, overload

_T = TypeVar("_T")


# VB の参照型の既定値 Nothing。値は None で、型の点検では引数の型(`x: str = vb.nothing(str)`)として扱う
def _vb_nothing(type_: type[_T]) -> _T:
    del type_  # 型の点検のためだけに受け取る
    return cast(_T, None)


# `x Is Nothing`(`--layout package`。型の注釈は Nothing を含まないので `x is None` と書くと型の点検が常に偽と読む)
def _vb_is_nothing(x: object) -> bool:
    return x is None


# 渡されなかった引数の既定値(`def f(x: str = vb.not_passed)`)。値は None で、型の点検では引数の型として扱う
_vb_not_passed: NoReturn = cast(NoReturn, None)

# DataTable の 1 行(列の名前 → 値)
_vb_DataRow = dict[str, Any]

# DataTable(行のリスト)
_vb_DataTable = list[dict[str, Any]]


# 変換できなかった値の印(人が直す所)。引数は元の VB の式。値は Nothing(None)で、型の点検では何の型としても通る
@overload
def _vb_todo(vb_source: str) -> Any: ...
@overload
def _vb_todo(vb_source: str, type_: type[_T]) -> _T: ...
def _vb_todo(vb_source: str, type_: Any = None) -> Any:
    del vb_source, type_  # 印として残すだけ(型は代入先の型の点検のため)
    return None


def _vb_cdbl(x: Any) -> float:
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


def _net_to_int32(x: Any):
    if x is None:
        return 0
    if isinstance(x, bool):
        return int(x)
    if isinstance(x, float):
        x = round(x)
    elif isinstance(x, str):
        # Int32.Parse は ASCII 数字だけ(全角数字・`_` は FormatException)。
        if not re.fullmatch(r"\s*[+-]?[0-9]+\s*", x):
            raise ValueError(f"Input string was not in a correct format: {x!r}")
        x = int(x)
    else:
        x = int(x)
    if not -(2**31) <= x < 2**31:
        raise OverflowError("Value was either too large or too small for an Int32.")
    return x


def _net_to_boolean(x: Any):
    if x is None:
        return False
    if isinstance(x, str):
        s = x.strip().lower()
        if s in ("true", "false"):
            return s == "true"
        raise ValueError(f"String was not recognized as a valid Boolean: {x!r}")
    return bool(x)


def _vb_cstr_date(x: Any, g: Any):
    import datetime as _dt

    t = x.time() if isinstance(x, _dt.datetime) else _dt.time()
    date = f"{x.year:04d}/{x.month:02d}/{x.day:02d}"
    time = f"{t.hour:d}:{t.minute:02d}:{t.second:02d}"
    if not g and (x.year, x.month, x.day) in ((1, 1, 1), (1899, 12, 30)):  # VB の Conversions.ToString(Date)
        return time
    if not g and t == _dt.time():
        return date
    return date + " " + time


def _vb_cstr_timespan(x: Any):
    ticks = (x.days * 86400 + x.seconds) * 10**7 + x.microseconds * 10
    sign, ticks = ("-", -ticks) if ticks < 0 else ("", ticks)
    secs, frac = divmod(ticks, 10**7)
    days, secs = divmod(secs, 86400)
    day_part = f"{days:d}." if days else ""
    s = f"{sign}{day_part}{secs // 3600:02d}:{secs // 60 % 60:02d}:{secs % 60:02d}"
    return s + (f".{frac:07d}" if frac else "")


def _vb_cstr_double(x: Any):
    if x != x:
        return "NaN"
    if x == float("inf"):
        return "Infinity"
    if x == float("-inf"):
        return "-Infinity"
    s = f"{x:.15g}"
    if "e" in s:  # .NET は大文字の E で、指数にする桁の境も %g と違う(レビュー 4949746)
        _unresolved_vb_expr("String of a Double in exponent notation")
    return s


def _vb_cstr(x: Any, g: Any = False) -> str:
    if x is None:
        return ""
    import datetime as _dt

    if isinstance(x, _dt.date):  # ja-JP の短い日付 yyyy/MM/dd・長い時刻 H:mm:ss(知見349)
        return _vb_cstr_date(x, g)
    if isinstance(x, _dt.timedelta):  # TimeSpan.ToString() の "c" 形式 [-][d.]hh:mm:ss[.fffffff]
        if not g:  # & と CStr(Conversions.ToString)は IConvertible でない TimeSpan で InvalidCastException
            raise TypeError("CStr/& of a TimeSpan (InvalidCastException in VB)")
        return _vb_cstr_timespan(x)
    if isinstance(x, float):
        return _vb_cstr_double(x)
    return str(x)


def _vb_dt_count(table: Any, member: Any) -> int:
    if not (isinstance(table, list) and all(isinstance(row, dict) for row in table)):
        raise NotImplementedError("DataTable." + member + ".Count of a DataTable that is not a list of dict rows")
    if member == "Rows":
        return len(table)
    if not table:
        raise NotImplementedError("DataTable.Columns.Count of a DataTable without rows is unmeasured")
    return len(table[0])


def _vb_timespan_total(span: Any, unit: Any):
    import datetime

    if not isinstance(span, datetime.timedelta):
        raise NotImplementedError("Total" + unit + " of a value that is not a TimeSpan")
    return span / datetime.timedelta(**{unit.lower(): 1})


def _vb_output_data_table(table: Any):
    if not (isinstance(table, list) and table and all(isinstance(row, dict) for row in table)):
        raise NotImplementedError("Output Data Table of a DataTable that is not a non-empty list of dict rows")
    lines = [list(table[0])]
    for row in table:
        if list(row) != lines[0]:
            raise NotImplementedError("Output Data Table of rows with different columns")
        lines.append(list(row.values()))
    for line in lines:
        for field in line:
            if not isinstance(field, str) or any(c in field for c in ',"\r'):
                raise NotImplementedError('Output Data Table of a cell that is not a string without , " or CR')
    return "".join(",".join(line) + "\r\n" for line in lines)


def _vb_s2f(s: Any):
    # 文字列を Double にする(&H・&O の 16 進・8 進も読む)
    if len(s) >= 3 and s[0] == "&" and s[1].lower() in "ho":
        return float(int(s[2:], 16 if s[1].lower() == "h" else 8))
    return float(s)


def _vb_from_bool(x: Any):
    # VB の True は数として -1
    return (-1 if x else 0) if isinstance(x, bool) else x


def _vb_arith_operand(x: Any):
    # 算術の演算子(/・Mod)の項: Boolean は -1・0、Nothing は 0、文字列は Double
    if isinstance(x, bool):
        return -1 if x else 0
    if x is None:
        return 0
    if isinstance(x, str):
        return _vb_s2f(x)
    return x


def _vb_cmp_nothing(other: Any):
    # 比べる相手の型の Nothing: 数は 0、文字列は ""、Date は 0001/01/01、TimeSpan は TimeSpan.Zero
    import datetime as _dt

    if isinstance(other, (int, float)) and not isinstance(other, bool):
        return 0
    if isinstance(other, str):
        return ""
    if isinstance(other, _dt.date):
        return _dt.datetime(1, 1, 1)
    if isinstance(other, _dt.timedelta):
        return _dt.timedelta(0)
    return None


# Date と文字列は文字列を CDate(ja-JP の DateTime.TryParse、NoCurrentDateDefault)で日時にして比べる(Operators.vb の
# CompareObject)。TryParse の受ける形は多いので、yyyy/M/d・yyyy-M-d と時刻 H:mm[:ss] だけ読み、ほかは止める。
def _vb_cmp_s2d(s: Any):
    import datetime as _dt
    import re

    m = re.fullmatch(r"\s*(?:(\d{4})[/-](\d{1,2})[/-](\d{1,2}))?\s*(?:(\d{1,2}):(\d{2})(?::(\d{2}))?)?\s*", s)
    if m is None or not (m.group(1) or m.group(4)):
        raise NotImplementedError(f"CDate({s!r}) under ja-JP is not reproduced for this form")
    ymd = [int(m.group(i)) for i in (1, 2, 3)] if m.group(1) else [1, 1, 1]
    hms = [int(m.group(4)), int(m.group(5)), int(m.group(6) or 0)] if m.group(4) else [0, 0, 0]
    return _dt.datetime(ymd[0], ymd[1], ymd[2], hms[0], hms[1], hms[2])


def _vb_cmp_dates(a: Any, b: Any):
    import datetime as _dt

    if isinstance(a, _dt.date) and isinstance(b, str):
        b = _vb_cmp_s2d(b)
    elif isinstance(b, _dt.date) and isinstance(a, str):
        a = _vb_cmp_s2d(a)
    # Today は date(.NET では 0 時の DateTime)。DateTime と比べるときは 0 時の datetime にする
    if isinstance(a, _dt.datetime) and type(b) is _dt.date:
        b = _dt.datetime(b.year, b.month, b.day)
    elif isinstance(b, _dt.datetime) and type(a) is _dt.date:
        a = _dt.datetime(a.year, a.month, a.day)
    return a, b


def _vb_cmp(a: Any, b: Any) -> tuple[Any, Any]:
    a, b = _vb_from_bool(a), _vb_from_bool(b)
    if a is None:
        a = _vb_cmp_nothing(b)
    elif b is None:
        b = _vb_cmp_nothing(a)
    a, b = _vb_cmp_dates(a, b)
    if isinstance(a, (int, float)) and isinstance(b, str):
        b = _vb_s2f(b)
    elif isinstance(a, str) and isinstance(b, (int, float)):
        a = _vb_s2f(a)
    return (a, b)


@overload
def _vb_add(a: str, b: str) -> str: ...
@overload
def _vb_add(a: int, b: int) -> int: ...
@overload
def _vb_add(a: float, b: float) -> float: ...
@overload
def _vb_add(a: _vb_datetime.datetime, b: _vb_datetime.timedelta) -> _vb_datetime.datetime: ...
@overload
def _vb_add(a: Any, b: Any) -> Any: ...
def _vb_add(a: Any, b: Any) -> Any:
    a, b = _vb_from_bool(a), _vb_from_bool(b)
    import datetime as _dt

    if type(a) is _dt.date:  # Today(date)は 0 時の DateTime。date + timedelta は時刻を捨てる(レビュー 501bbb5)
        a = _dt.datetime(a.year, a.month, a.day)
    if type(b) is _dt.date:
        b = _dt.datetime(b.year, b.month, b.day)
    if a is None and b is None:
        return 0
    if a is None:
        a = 0 if isinstance(b, (int, float)) else ""
    elif b is None:
        b = 0 if isinstance(a, (int, float)) else ""
    if isinstance(a, (int, float)) and isinstance(b, str):
        b = _vb_s2f(b)
    elif isinstance(a, str) and isinstance(b, (int, float)):
        a = _vb_s2f(a)
    return a + b  # pyright: ignore[reportOperatorIssue]  # VB の遅延束縛の +(型は実行時に決まる)


@overload
def _vb_num(x: int | None) -> int: ...
@overload
def _vb_num(x: float | str) -> float: ...
@overload
def _vb_num(x: Any) -> Any: ...
def _vb_num(x: Any) -> Any:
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


def _vb_timespan_div(a: Any, b: Any):
    # TimeSpan / Double は tick(100 ns)に丸める(丸め方は測っていない)。割り切れてマイクロ秒で表せるときだけ
    import datetime as _dt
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


def _vb_div(a: Any, b: Any) -> Any:
    import datetime as _dt

    if isinstance(a, _dt.timedelta) and not isinstance(b, _dt.timedelta):
        return _vb_timespan_div(a, b)
    a, b = _vb_arith_operand(a), _vb_arith_operand(b)
    if b == 0:
        if a == 0:
            return float("nan")
        return float("inf") if a > 0 else float("-inf")  # pyright: ignore[reportOperatorIssue]
    return a / b  # pyright: ignore[reportOperatorIssue]  # VB の遅延束縛の /(型は実行時に決まる)


def _vb_mod(a: Any, b: Any) -> Any:
    a, b = _vb_arith_operand(a), _vb_arith_operand(b)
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


def _vb_and(a: Any, b: Any) -> Any:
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


def _vb_or(a: Any, b: Any) -> Any:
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


def _vb_xor(a: Any, b: Any):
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


def _vb_bool(x: Any) -> bool:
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


class _VbUnconverted(BaseException):  # 生成した TryCatch(except Exception)に捕まらずに止める(知見358 のレビュー)
    pass


class _VbException(Exception):
    def __init__(self, message: Any):
        if not isinstance(
            message, str
        ):  # Nothing なら .NET は既定の文(Exception of type ... was thrown.)。測っていない
            raise _VbUnconverted("New " + type(self).__name__ + " with a message that is not a String")
        super().__init__(message)


class ApplicationException(_VbException):
    pass


class SystemException(_VbException):
    pass


class ArgumentException(SystemException):
    pass


def _vb_exception_type_name(ex: Any):
    class _VbUnconvertedTypeName(BaseException):  # Catch の中で呼ぶので、外側の TryCatch に捕まらずに止める
        pass

    name = type(ex).__name__
    if (
        name not in ("ApplicationException", "SystemException", "ArgumentException", "BusinessRuleException")
        or type(ex).__module__ != __name__
    ):
        raise _VbUnconvertedTypeName("GetType.Name of a " + name + " (no matching .NET exception type)")
    return name


class BusinessRuleException(Exception):
    pass


def _vb_math_floor(value: Any):
    import math
    from decimal import ROUND_FLOOR, Decimal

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


class UnresolvedVbExpression(BaseException):
    pass


def _unresolved_vb_expr(message: str) -> NoReturn:
    raise UnresolvedVbExpression("unresolved VB expression: " + message)


def _pywinauto_set_toggle_state(elem: Any, checked: Any):
    if (elem.get_toggle_state() == 1) != checked:
        elem.toggle()


class _Win32Credential:
    def __init__(self, cred: Any):
        self.Username = cred["UserName"]
        self.Password = cred["CredentialBlob"].decode("utf-16-le")


class _XAttribute:
    def __init__(self, name: Any, value: Any):
        self.Name = name
        self.Value = value


def _pywinauto_type_keys_escape(s: Any):
    out = []
    for ch in s:
        if ch in "~^%+(){}":
            out.append("{" + ch + "}")
        else:
            out.append({" ": "{SPACE}", "\t": "{TAB}", "\r": "{ENTER}", "\n": "^{ENTER}"}.get(ch, ch))
    return "".join(out)


def _pptx_delete_slide(prs: Any, index: Any):
    ns_r = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    xml_slides = prs.slides._sldIdLst
    slides = list(xml_slides)
    rid = slides[index].get(f"{{{ns_r}}}id")
    prs.part.drop_rel(rid)
    xml_slides.remove(slides[index])


def _word_replace_picture(doc: Any, alt_text: Any, picture_path: Any):
    ns_wp = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
    ns_a = "http://schemas.openxmlformats.org/drawingml/2006/main"
    ns_pic = "http://schemas.openxmlformats.org/drawingml/2006/picture"
    ns_r = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    with open(picture_path, "rb") as f:
        new_blob = f.read()
    for shape in doc.inline_shapes:
        docPr = shape._inline.find(f"{{{ns_wp}}}docPr")
        if (docPr.get("descr") or "").lower() != alt_text.lower():
            continue
        blip = (
            shape._inline.find(f"{{{ns_a}}}graphic")
            .find(f"{{{ns_a}}}graphicData")
            .find(f"{{{ns_pic}}}pic")
            .find(f"{{{ns_pic}}}blipFill")
            .find(f"{{{ns_a}}}blip")
        )
        rid = blip.get(f"{{{ns_r}}}embed")
        doc.part.rels[rid].target_part._blob = new_blob


def _log_fields_suffix(fields: Any):
    if not fields:
        return ""
    return " | " + ", ".join(f"{k}={v}" for k, v in fields.items())


class _TimeSpan:
    def __init__(self, seconds: Any):
        self._seconds = seconds

    @property
    def TotalSeconds(self):
        return self._seconds


class _Timer:
    def __init__(self):
        self._elapsed = 0.0
        self._start = time.monotonic()

    def stop(self):
        if self._start is not None:
            self._elapsed += time.monotonic() - self._start
            self._start = None

    def reset(self):
        self._elapsed = 0.0
        self._start = None

    def resume(self):
        if self._start is None:
            self._start = time.monotonic()

    def _current_seconds(self):
        if self._start is not None:
            return self._elapsed + (time.monotonic() - self._start)
        return self._elapsed

    @property
    def Elapsed(self):
        return _TimeSpan(self._current_seconds())

    @property
    def ElapsedMilliseconds(self):
        return self._current_seconds() * 1000.0


class _ImapMailMessage:
    def __init__(self, msg: Any):
        self._msg = msg

    @property
    def Subject(self):
        return self._msg.get("Subject", "")

    @property
    def Attachments(self):
        result = []
        for part in self._msg.walk():
            disposition = part.get_content_disposition()
            if disposition not in ("attachment", "inline"):
                continue
            filename = part.get_filename()
            if not filename:
                continue
            result.append((filename, disposition, part))
        return result


def _outlook_find_folder(root: Any, name: Any):
    for f in root.Folders:
        if f.Name == name:
            return f
    for f in root.Folders:
        found = _outlook_find_folder(f, name)
        if found is not None:
            return found
    return None


def _auto_rename_path(path: Any):
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    n = 1
    while True:
        candidate = f"{base} ({n}){ext}"
        if not os.path.exists(candidate):
            return candidate
        n += 1


def _vb_equals(a: Any, b: Any):
    import datetime as _dt

    if isinstance(a, _dt.datetime) and type(b) is _dt.date:
        b = _dt.datetime(b.year, b.month, b.day)
    elif isinstance(b, _dt.datetime) and type(a) is _dt.date:
        a = _dt.datetime(a.year, a.month, a.day)
    return a == b


def _vb_trim(s: Any) -> str:
    # String.Trim() は Char.IsWhiteSpace の文字を消す(Python の strip() は \x1c〜\x1f も消す。実機 run 47)
    return s.strip(
        "\t\n\x0b\x0c\r \x85\xa0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008"
        "\u2009\u200a\u2028\u2029\u202f\u205f\u3000"
    )


def _vb_trim_end(s: Any):
    # String.TrimEnd() は Char.IsWhiteSpace の文字を消す(Python の strip() は \x1c〜\x1f も消す。実機 run 47)
    return s.rstrip(
        "\t\n\x0b\x0c\r \x85\xa0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008"
        "\u2009\u200a\u2028\u2029\u202f\u205f\u3000"
    )


def _vb_trim_start(s: Any):
    # String.TrimStart() は Char.IsWhiteSpace の文字を消す(Python の strip() は \x1c〜\x1f も消す。実機 run 47)
    return s.lstrip(
        "\t\n\x0b\x0c\r \x85\xa0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008"
        "\u2009\u200a\u2028\u2029\u202f\u205f\u3000"
    )


def _vb_to_datetime(x: Any):
    import datetime as _dt

    if x is None:  # Nothing の DateTime は MinValue
        return _dt.datetime(1, 1, 1)
    if isinstance(x, _dt.datetime):
        return x
    if isinstance(x, _dt.date):  # Today は 0 時の DateTime
        return _dt.datetime.combine(x, _dt.time())
    raise TypeError("not a DateTime: " + type(x).__name__)


def _vb_add_days(d: Any, n: Any):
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


def _vb_dt_row(table: Any, index: Any) -> dict[str, Any]:
    if not (isinstance(table, list) and all(isinstance(row, dict) for row in table)):
        _unresolved_vb_expr("DataTable.Rows(i) of a DataTable that is not a list of dict rows")
    if isinstance(index, bool) or not isinstance(index, int):
        _unresolved_vb_expr("DataTable.Rows(i) with an index that is not an Integer")
    if not 0 <= index < len(table):
        raise IndexError(f"There is no row at position {index:d}.")
    return table[index]


def _vb_dt_rows(table: Any) -> list[dict[str, Any]]:
    if not (isinstance(table, list) and all(isinstance(row, dict) for row in table)):
        _unresolved_vb_expr("DataTable.AsEnumerable() of a DataTable that is not a list of dict rows")
    return table


def _vb_split(s: Any, separators: Any, remove_empty: Any) -> list[str]:
    import re

    separators = [x for x in separators if x]  # 空の区切りは使われない(実機 run 47 の sp6)
    if not separators:
        _unresolved_vb_expr("String.Split with no non-empty separator")
    # 同じ位置では配列の先の区切りが使われる(実機 run 47 の sp9)。正規表現の選択も左から試す
    parts = re.split("|".join(re.escape(x) for x in separators), s)
    return [x for x in parts if x] if remove_empty else parts


def _vb_scalar(x: "_T") -> "_T":
    if isinstance(x, (list, tuple, dict)):  # 配列・DataRow の ToString は型名(System.String[] など)。再現しない
        _unresolved_vb_expr("String.Format/String.Join of an array, list or DataRow")
    return x


def _vb_distinct(xs: Any) -> list[Any]:
    xs = list(xs)  # Where の結果(ジェネレーター)も受ける
    if not all(isinstance(x, str) for x in xs):  # Python の == は 1 と 1.0 と True を同じとみなす(.NET は別)
        _unresolved_vb_expr("Distinct of values that are not all strings")
    return list(dict.fromkeys(xs))


def _vb_first(xs: Any, message: Any = "Sequence contains no elements"):
    for x in xs:
        return x
    raise ValueError(message)  # .NET は InvalidOperationException


def _vb_last(xs: Any):
    xs = list(xs)
    if not xs:
        raise ValueError("Sequence contains no elements")  # .NET は InvalidOperationException
    return xs[-1]


def _vb_substring(s: Any, start: Any, length: Any = ...):
    start, length = _vb_str_range("Substring", s, start, length)
    return s[start : start + length]


def _vb_str_remove(s: Any, start: Any, count: Any = ...):
    if count is ... and isinstance(s, str) and start == len(s):  # 末尾の位置は .NET Framework は例外、.NET は元の文字列
        _unresolved_vb_expr("String.Remove(startIndex) at the end of the string (differs between .NET versions)")
    start, count = _vb_str_range("Remove", s, start, count)
    return s[:start] + s[start + count :]


def _vb_str_insert(s: Any, start: Any, value: Any):
    if s is not None and value is None:  # .NET は値の Nothing を位置より先に調べる
        raise TypeError("Value cannot be null. (ArgumentNullException in .NET)")
    start, _ = _vb_str_range("Insert", s, start, 0)
    assert isinstance(s, str)  # _vb_str_range が確かめた(型の検査に伝える)
    if not isinstance(value, str):
        _unresolved_vb_expr("String.Insert of a value that is not a String")
    return s[:start] + value + s[start:]


def _vb_str_range(method: Any, s: Any, start: Any, count: Any):
    # count の ... は「省略」。位置の None(Integer の Nothing は 0 だが、
    # 生成コードでは変換できなかった値のことがある)は止める
    if s is None:  # Nothing のメンバーは NullReferenceException(Catch に捕まる)
        raise AttributeError("Object reference not set to an instance of an object. (NullReferenceException in .NET)")
    # .NET の位置は UTF-16 の単位なので、BMP の外の文字(サロゲートペア)があると Python の位置とずれる
    if (
        not isinstance(s, str)
        or any(type(x) is not int for x in (start, count) if x is not ...)
        or len(s.encode("utf-16-le")) != 2 * len(s)
    ):
        _unresolved_vb_expr(
            "String." + method + " of a value that is not a String, with a position that is not an "
            "Integer, or of a string with characters outside the BMP"
        )
    if count is ...:
        count = len(s) - start
    if start < 0 or count < 0 or start + count > len(s):
        raise IndexError(
            "Index and length must refer to a location within the string. (ArgumentOutOfRangeException in .NET)"
        )
    return start, count


def _vb_str_chars(s: Any, i: Any):
    if s is None:
        raise AttributeError("Object reference not set to an instance of an object. (NullReferenceException in .NET)")
    # .NET の位置は UTF-16 の単位なので、BMP の外の文字があると Python の位置とずれる
    # encode は対になっていないサロゲートで UnicodeEncodeError になるので、文字コードで調べる(レビュー b2cdacc)
    if not isinstance(s, str) or type(i) is not int or any(ord(ch) > 0xFFFF for ch in s):
        _unresolved_vb_expr(
            "String.Chars of a value that is not a String, with a position that is not an Integer, "
            "or of a string with characters outside the BMP"
        )
    if not 0 <= i < len(s):
        raise IndexError("Index was outside the bounds of the array. (IndexOutOfRangeException in .NET)")
    return s[i]


def _net_char_is(kind: Any, c: Any):
    import unicodedata

    if not isinstance(c, str) or len(c) != 1 or ord(c) > 0xFFFF:  # Char は UTF-16 の 1 単位
        _unresolved_vb_expr("Char." + kind + " of a value that is not a single BMP character")
    cat = unicodedata.category(c)
    if (
        cat == "Cn"
        or c in "\u0295\u088f\u0c5c\u0cdc\ua7ce\ua7cf\ua7d2\ua7d4\ua7f1"
        or tuple(map(int, unicodedata.unidata_version.split("."))) > (17, 0, 0)
    ):
        _unresolved_vb_expr("Char." + kind + " of a character whose Unicode category may differ from .NET 10")
    letter = cat in ("Lu", "Ll", "Lt", "Lm", "Lo")
    return {
        "isupper": cat == "Lu",
        "islower": cat == "Ll",
        "isdigit": cat == "Nd",
        "isletter": letter,
        "isletterordigit": letter or cat == "Nd",
        "isnumber": cat in ("Nd", "Nl", "No"),
        "ispunctuation": cat[0] == "P",
        "iswhitespace": cat in ("Zs", "Zl", "Zp") or c in "\t\n\v\f\r\x85",
    }[kind.lower()]


def _vb_intdiv(a: Any, b: Any) -> Any:
    q = abs(a) // abs(b)
    return q if (a < 0) == (b < 0) else -q


def _net_to_double(x: Any):
    import re

    if x is None:
        return 0.0
    if type(x) in (bool, int, float):  # True は 1(CDbl の -1 とは違う)
        return float(x)
    # 前後の空白は ASCII の空白だけ。桁区切りは数字の間ならいくつでも("1,,2" は 12)。全角数字・NaN・Infinity は扱わない
    m = isinstance(x, str) and re.fullmatch(
        r"[\t\n\v\f\r ]*([+-]?(?:[0-9]+(?:,+[0-9]+)*(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?)[\t\n\v\f\r ]*", x
    )
    if not m:
        _unresolved_vb_expr("Convert.ToDouble of a value that is not a plain number string, number, Boolean or Nothing")
    return float(m.group(1).replace(",", ""))  # 1e400 は inf(.NET も Infinity)


def _vb_timespan_from(value: Any, ticks_per_unit: Any):
    import datetime as _dt

    if type(value) not in (int, float):  # Object(文字列など)からの暗黙の変換は測っていない
        _unresolved_vb_expr("TimeSpan.FromX of a value that is not an Integer or Double")
    if value != value:
        raise ValueError("TimeSpan does not accept floating point Not-a-Number values.")  # .NET は ArgumentException
    ticks = value * ticks_per_unit  # .NET も Double の掛け算
    if not -(2.0**63) <= ticks <= 2.0**63:
        raise OverflowError("TimeSpan overflowed because the duration is too long.")
    ticks = int(ticks)  # 0 の方向へ切り捨て(-0.5 tick は 0)
    if ticks % 10:  # timedelta はマイクロ秒(10 tick)まで
        _unresolved_vb_expr("TimeSpan finer than a microsecond")
    return _dt.timedelta(microseconds=ticks // 10)


def _vb_num_format(x: Any, fmt: Any):
    import math

    integral = type(x) is int  # bool・Decimal・文字列・日付は対象外
    if fmt[0] in "Nn" and (integral or type(x) is float and math.isfinite(x)):
        digits = int(fmt[1:])
        if integral:  # 大きな整数を float にしない
            return format(x, ",") + ("." + "0" * digits if digits else "")
        text = format(x, f",.{digits:d}f")  # Double は 2 進の値そのままを偶数丸め(2.5 は 2、0.125 は 0.12)
        # Decimal・Single の変数も float で持つ。Decimal は書いた値を 0 から遠い方へ丸める(2.5D は 3)。
        # どちらの規則でも同じ結果のときだけ返す。負の 0 は Decimal で測っていない
        # shortcut: Single は 7 桁を超える値で float32 の丸めがずれうる。型を追うようになったら Single は止める
        import decimal

        with decimal.localcontext(prec=100):
            away = decimal.Decimal(repr(x)).quantize(decimal.Decimal(1).scaleb(-digits), decimal.ROUND_HALF_UP)
        if format(away, ",f") != text or text.startswith("-") and not away:
            _unresolved_vb_expr("ToString(N) of a value whose rounding differs between Double and Decimal")
        return text
    if (
        not integral
    ):  # D は整数だけ(Double は FormatException)。0 のカスタム書式は Double を 0 から遠い方へ丸める(未対応)
        _unresolved_vb_expr("ToString(format) of a value that is not an Integer/Long (or a finite Double for N)")
    width = len(fmt) if fmt[0] == "0" else int(fmt[1:] or 0)
    return ("-" if x < 0 else "") + str(abs(x)).zfill(width)


def _vb_str_search(method: Any, s: Any, value: Any):
    if s is None:  # Nothing のメンバーは NullReferenceException(Catch に捕まる)
        raise AttributeError("Object reference not set to an instance of an object. (NullReferenceException in .NET)")
    if value is None:
        raise TypeError("Value cannot be null. (ArgumentNullException in .NET)")
    # shortcut: 探す文字列は ASCII の表示できる文字とタブだけ。
    # 日本語などを探す形は ja-JP の規則(長音・かなの種類)を測ってから広げる
    if (
        not (isinstance(s, str) and isinstance(value, str))
        or not all(" " <= c <= "~" or c == "\t" for c in value)
        or not all(_vb_str_search_char_safe(c) for c in s)
    ):
        _unresolved_vb_expr("String." + method + " whose culture-sensitive comparison may differ from an ordinal one")
    return {"IndexOf": s.find, "LastIndexOf": s.rfind, "StartsWith": s.startswith, "EndsWith": s.endswith}[method](
        value
    )


def _vb_str_search_char_safe(c: Any):
    import unicodedata

    if " " <= c <= "~" or c in "\t\n\r":
        return True
    if c == "\xa0":  # NBSP は空白と区別する(実機 run 49)
        return True
    # 数字(N)は ICU がほかの文字体系の数字を ASCII の数字と同じとみなす(〇 と 0、๑ と 1)。タトウィールなどは無視され、
    # 半角の濁点などは前の文字と結合する(レビューで ICU 78 を全文字で試して見つけた)
    if (
        c < "\x80"
        or c > "\uffff"
        or unicodedata.category(c)[0] in "MCN"
        or c in "\u0640\u07fa\u0d4e\u180a\u1cd3\ufe73\uff9e\uff9f"
    ):
        return False
    d = unicodedata.normalize("NFKD", c)
    if all(x >= "\x80" for x in d):
        return True
    # é などの ASCII の文字 + 結合文字に正準分解される文字は、ASCII の文字を途中で切って一致させない(.NET も同じ)
    return (
        len(d) > 1
        and d == unicodedata.normalize("NFD", c)
        and d[0].isascii()
        and d[0].isalpha()
        and all(unicodedata.combining(x) for x in d[1:])
    )


def _vb_dt_cell(row: Any, column: Any) -> Any:
    # 辞書行は列名、リスト行(列名の分からない AddDataRow の行)は列の番号で読む。辞書行の番号・
    # 大文字小文字の違う列名は .NET では読めるが、辞書の順と列の順が同じかを確かめていない
    if isinstance(row, list) and isinstance(column, int) and not isinstance(column, bool):
        if not 0 <= column < len(row):
            raise IndexError(f"Cannot find column {column:d}.")
        return row[column]
    if not (isinstance(row, dict) and isinstance(column, str) and column in row):
        _unresolved_vb_expr(f"DataRow column {column!r} is not a column name of this row")
    return row[column]


class _vb_dt_column:
    # 代入先の DataRow の列。読むときと同じ列だけ書く(無い列は .NET では ArgumentException)
    def __init__(self, row: Any, column: Any):
        _vb_dt_cell(row, column)
        self.row, self.column = row, column

    @property
    def value(self):
        return _vb_dt_cell(self.row, self.column)

    @value.setter
    def value(self, x: Any):
        self.row[self.column] = x


def _vb_fmt_item(x: Any, format_date: "Callable[[_vb_datetime.datetime], str]") -> str:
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


def _vb_parse_exact(s: Any, pattern: Any):
    import datetime as _dt
    import re

    if s is None:
        raise TypeError("DateTime.ParseExact of Nothing (ArgumentNullException in .NET)")
    m = re.fullmatch(pattern, s)
    if m is None:
        raise ValueError("String was not recognized as a valid DateTime (FormatException in .NET): " + repr(s))
    return _dt.datetime(int(m["y"]), int(m["M"]), int(m["d"]))


def _net_fi(value: Any):
    if value is None:
        raise AttributeError("FileInfo is Nothing (NullReferenceException in .NET)")
    return value


def _net_file_length(full: Any):
    # New FileInfo(p).Length。無いファイル・フォルダーは FileNotFoundException(実機 run 57)
    import os
    import stat

    if os.path.islink(full) or full.endswith(("\\", "/")):  # 末尾の区切りは測っていない
        _unresolved_vb_expr("FileInfo.Length of a symbolic link or a path ending with a separator")
    st = os.stat(full)
    if stat.S_ISDIR(st.st_mode):
        raise FileNotFoundError(f"Could not find file '{full}'")
    return st.st_size


def _net_file_info(path: Any):
    # New FileInfo(p) を FullName の文字列で持つ。Name は元のパスから取るので、違うものは止める(a.txt. など)
    full = _vb_full_path(path)
    if _vb_path_filename(full) != _vb_path_filename(path):
        _unresolved_vb_expr("FileInfo whose Name differs from the file name of its full path")
    return full


def _vb_path_stem(path: Any):
    # Path.GetFileNameWithoutExtension: ファイル名の最後の . より前
    name = _vb_path_filename(path)
    if name is None:
        return None
    i = name.rfind(".")
    return name if i < 0 else name[:i]


def _vb_path_filename(path: Any) -> Any:
    import ntpath

    if path is None:
        return None
    if path.startswith("\\??\\") or (path[1:2] == ":" and not (path[:1].isascii() and path[:1].isalpha())):
        _unresolved_vb_expr(
            "Path.GetFileName of a path whose root ntpath reads differently"
        )  # .NET のドライブは A〜Z だけ
    return ntpath.basename(path)


def _vb_path_ext(path: Any, info: Any = False):
    # Path.GetExtension(末尾の . は空)。info は FileInfo.Extension(: でも止まり、末尾の . もそのまま)
    if path is None:
        return None
    for i in range(len(path) - 1, -1, -1):
        ch = path[i]
        if ch == ".":
            return path[i:] if info or i != len(path) - 1 else ""
        if ch in "\\/" or (info and ch == ":"):
            break
    return ""


def _vb_path_dirname(path: Any):
    # .NET(Windows)の Path.GetDirectoryName。区切りを \\ にそろえ、続く区切りを 1 つにし、
    # ルートなら Nothing(実機 run 47)
    import ntpath
    import re

    if path is None or path == "":
        return None
    if path.startswith(("\\\\?\\", "\\\\.\\", "//?/", "//./")) or re.match(r"[\\/]{3}", path):
        _unresolved_vb_expr("Path.GetDirectoryName of a device path")
    p = path.replace("/", "\\")
    head = "\\\\" if p.startswith("\\\\") else ""
    p = head + re.sub(r"\\{2,}", r"\\", p[len(head) :])
    root = len(ntpath.splitdrive(p)[0])
    if not head and p[root : root + 1] == "\\":
        root += 1
    end = len(p)
    if end <= root:
        return None
    end -= 1
    while end > root and p[end] != "\\":
        end -= 1
    return p[:end]


def _vb_full_path(path: Any) -> str:
    import os

    if path is None:
        raise TypeError("Path.GetFullPath of Nothing (ArgumentNullException in .NET)")
    if path == "":
        raise ValueError("The path is empty (ArgumentException in .NET)")
    if os.name == "nt":  # .NET と同じ GetFullPathNameW(末尾の区切りを残し、末尾の . と空白を消す。実機 run 47)
        import nt

        return nt._getfullpathname(path)  # pyright: ignore[reportAttributeAccessIssue]  # 型の定義に無い
    full = os.path.abspath(path)  # .NET の Unix 版と同じく、末尾の区切りは残す
    return full + os.sep if path.endswith("/") and not full.endswith(os.sep) else full


# 以下は `--layout package` の生成コードを読みやすくする呼び出し(1 ファイルの出力は使わない)
def _vb_dt_from_rows(rows: Any) -> "list[dict[str, Any]]":
    """Read Range(AddHeaders): シートの行(openpyxl の値のタプル)の 1 行目を列の名前にした辞書行。"""
    rows = list(rows)
    return [dict(zip(rows[0], r, strict=False)) for r in rows[1:]] if rows else []


def _vb_dt_merge(destination: Any, source: Any) -> None:
    """知見236: DataTable.Merge。行は値のコピー(辞書行は浅いコピー、リストの行はリストのコピー)。"""
    if source and isinstance(source[0], dict):
        destination.extend(dict(r) for r in source)
    else:
        destination.extend(list(r) for r in source)


# DataTable の行の数(`dt.Rows.Count`)
def _vb_count(table: Any) -> int:
    return _vb_dt_count(table, "Rows")


# VB の比較の演算子 =・<>・<・<=・>・>=(`_vb_cmp` で型を揃えてから比べる)
def _vb_eq(a: Any, b: Any) -> bool:
    a, b = _vb_cmp(a, b)
    return a == b


def _vb_ne(a: Any, b: Any) -> bool:
    a, b = _vb_cmp(a, b)
    return a != b


def _vb_lt(a: Any, b: Any) -> bool:
    a, b = _vb_cmp(a, b)
    return a < b


def _vb_le(a: Any, b: Any) -> bool:
    a, b = _vb_cmp(a, b)
    return a <= b


def _vb_gt(a: Any, b: Any) -> bool:
    a, b = _vb_cmp(a, b)
    return a > b


def _vb_ge(a: Any, b: Any) -> bool:
    a, b = _vb_cmp(a, b)
    return a >= b


# VB の Not(Boolean は論理の否定、数は整数のビット反転)
def _vb_not(x: Any) -> Any:
    return (not x) if isinstance(x, bool) else ~round(_vb_num(x))


# 公開の名前(生成コードは `from pad2py_runtime import vb` で `vb.<名前>` と使う)
nothing = _vb_nothing
is_nothing = _vb_is_nothing
not_passed = _vb_not_passed
DataRow = _vb_DataRow
DataTable = _vb_DataTable
todo = _vb_todo
cdbl = _vb_cdbl
net_to_int32 = _net_to_int32
net_to_boolean = _net_to_boolean
cstr_date = _vb_cstr_date
cstr_timespan = _vb_cstr_timespan
cstr_double = _vb_cstr_double
cstr = _vb_cstr
dt_count = _vb_dt_count
timespan_total = _vb_timespan_total
output_data_table = _vb_output_data_table
s2f = _vb_s2f
from_bool = _vb_from_bool
arith_operand = _vb_arith_operand
cmp_nothing = _vb_cmp_nothing
cmp_s2d = _vb_cmp_s2d
cmp_dates = _vb_cmp_dates
cmp = _vb_cmp
add = _vb_add
num = _vb_num
timespan_div = _vb_timespan_div
div = _vb_div
mod = _vb_mod
and_ = _vb_and
or_ = _vb_or
xor = _vb_xor
cbool = _vb_bool
VbUnconverted = _VbUnconverted
VbException = _VbException
exception_type_name = _vb_exception_type_name
math_floor = _vb_math_floor
unresolved_vb_expr = _unresolved_vb_expr
pywinauto_set_toggle_state = _pywinauto_set_toggle_state
Win32Credential = _Win32Credential
XAttribute = _XAttribute
pywinauto_type_keys_escape = _pywinauto_type_keys_escape
pptx_delete_slide = _pptx_delete_slide
word_replace_picture = _word_replace_picture
log_fields_suffix = _log_fields_suffix
TimeSpan = _TimeSpan
Timer = _Timer
ImapMailMessage = _ImapMailMessage
outlook_find_folder = _outlook_find_folder
auto_rename_path = _auto_rename_path
equals = _vb_equals
trim = _vb_trim
trim_end = _vb_trim_end
trim_start = _vb_trim_start
to_datetime = _vb_to_datetime
add_days = _vb_add_days
dt_row = _vb_dt_row
dt_rows = _vb_dt_rows
split = _vb_split
scalar = _vb_scalar
distinct = _vb_distinct
first = _vb_first
last = _vb_last
substring = _vb_substring
str_remove = _vb_str_remove
str_insert = _vb_str_insert
str_range = _vb_str_range
str_chars = _vb_str_chars
net_char_is = _net_char_is
intdiv = _vb_intdiv
net_to_double = _net_to_double
timespan_from = _vb_timespan_from
num_format = _vb_num_format
str_search = _vb_str_search
str_search_char_safe = _vb_str_search_char_safe
dt_cell = _vb_dt_cell
dt_column = _vb_dt_column
fmt_item = _vb_fmt_item
parse_exact = _vb_parse_exact
net_fi = _net_fi
net_file_length = _net_file_length
net_file_info = _net_file_info
path_stem = _vb_path_stem
path_filename = _vb_path_filename
path_ext = _vb_path_ext
path_dirname = _vb_path_dirname
full_path = _vb_full_path
dt_from_rows = _vb_dt_from_rows
dt_merge = _vb_dt_merge
count = _vb_count
eq = _vb_eq
ne = _vb_ne
lt = _vb_lt
le = _vb_le
gt = _vb_gt
ge = _vb_ge
not_ = _vb_not
