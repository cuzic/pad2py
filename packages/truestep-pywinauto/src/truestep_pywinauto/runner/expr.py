"""Expression evaluator (spec/expressions.md), a subset of v0.

Implemented: literals ($int, $number, $base64), var, list, record, arithmetic with the
decimal model and checked Int64, comparison and logic, text functions on UTF-16 code units
(case tables from spec/data), text/toString (no format)/parseInt/parseDecimal/toInt, math.*,
list.*, record.*, bytes.*, pad.add, pad.eq.

Not implemented (limitations; `supported_ops` tells a loader which ops exist): datetime
literals and date.*, parseDateTime, custom toString formats, tables, secrets, resources.
Such a node is rejected at load time and raises InternalError if it is reached anyway.
"""
from __future__ import annotations

import base64
import binascii
import pathlib
import re
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_EVEN, ROUND_HALF_UP, ROUND_DOWN, Decimal, localcontext

from .errors import FlowError

INT_MIN, INT_MAX = -(2 ** 63), 2 ** 63 - 1
_DEC_LIMIT = 2 ** 96


def _err(code, msg=""):
    return FlowError(code, msg)


# ---------------------------------------------------------------- value helpers

def is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def is_num(v):
    return is_int(v) or isinstance(v, Decimal)


def _tname(v):
    return "null" if v is None else type(v).__name__


def _chk(v):
    if v is None:
        raise _err("NullValue")
    return v


def _int_range(i):
    if not INT_MIN <= i <= INT_MAX:
        raise _err("Overflow")
    return i


def fit_decimal(r):
    """The decimal model: largest scale 28..0 whose rounded coefficient fits 96 bits (ties to even)."""
    with localcontext() as c:
        c.prec = 400
        for e in range(28, -1, -1):
            q = r.scaleb(e).to_integral_value(rounding=ROUND_HALF_EVEN)
            if abs(q) < _DEC_LIMIT:
                return q.scaleb(-e)
    raise _err("Overflow")


def _canon(v):
    """Canonical string of an int/decimal: plain digits, no exponent, no trailing zeros."""
    if is_int(v):
        return str(v)
    s = format(v, "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def lit(v):
    """Decode a tagged literal; plain JSON values are themselves."""
    if isinstance(v, dict):
        if set(v) == {"$ui"}:            # a UI reference stays a reference; only a `selector` adapter entry resolves it
            return v
        if "$int" in v:
            i = int(v["$int"])
            return i if INT_MIN <= i <= INT_MAX else Decimal(i)
        if "$number" in v:
            return Decimal(v["$number"])
        if "$base64" in v:
            return base64.b64decode(v["$base64"])
        raise _err("InternalError", f"literal not implemented: {sorted(v)}")
    return v


# ---------------------------------------------------------------- UTF-16 text

def _u16(s):
    return s.encode("utf-16-le", "surrogatepass")


def _from16(b):
    return b.decode("utf-16-le", "surrogatepass")


def _u16len(s):
    return len(_u16(s)) // 2


def _load_table(name):
    p = pathlib.Path(__file__).resolve().parents[5] / "flow" / "spec" / "data" / name
    t = {}
    for line in p.read_text(encoding="utf-8").splitlines():
        if line:
            a, b = line.split(">")
            t[int(a, 16)] = int(b, 16)
    return t


_CASE = {}


def _case(kind, s):
    if kind not in _CASE:
        _CASE[kind] = _load_table(f"unicode-15.1.0-case-{kind}.txt")
    t = _CASE[kind]
    units = [t.get(u, u) for u in (int.from_bytes(_u16(s)[i:i + 2], "little") for i in range(0, len(s.encode("utf-16-le", "surrogatepass")), 2))]
    return _from16(b"".join(u.to_bytes(2, "little") for u in units))


_WS = set(range(9, 14)) | {0x20, 0x85, 0xA0, 0x1680, 0x2028, 0x2029, 0x202F, 0x205F, 0x3000} | set(range(0x2000, 0x200B))


def _trim(s):
    i, j = 0, len(s)
    while i < j and ord(s[i]) in _WS:
        i += 1
    while j > i and ord(s[j - 1]) in _WS:
        j -= 1
    return s[i:j]


def _str(v):
    if v is None:
        raise _err("NullValue")
    if not isinstance(v, str):
        raise _err("TypeMismatch", f"expected string, got {_tname(v)}")
    return v


def _intarg(v):
    _chk(v)
    if not is_int(v):
        raise _err("TypeMismatch", f"expected int, got {_tname(v)}")
    return v


# ---------------------------------------------------------------- numbers

def _number(v):
    _chk(v)
    if not is_num(v):
        raise _err("TypeMismatch", f"expected number, got {_tname(v)}")
    return v


def _arith(op, a, b):
    a, b = _number(a), _number(b)
    if is_int(a) and is_int(b):
        r = {"add": a + b, "sub": a - b, "mul": a * b}[op]
        return _int_range(r)
    da, db = Decimal(a), Decimal(b)
    with localcontext() as c:
        c.prec = 400
        r = {"add": da + db, "sub": da - db, "mul": da * db}[op]
    return fit_decimal(r)


def _div(a, b):
    a, b = Decimal(_number(a)), Decimal(_number(b))
    if b == 0:
        raise _err("DivideByZero")
    with localcontext() as c:
        c.prec = 200
        r = a / b
    return fit_decimal(r)


def _idiv(a, b):
    a, b = _number(a), _number(b)
    if not (is_int(a) and is_int(b)):
        raise _err("TypeMismatch", "idiv takes ints")
    if b == 0:
        raise _err("DivideByZero")
    q = abs(a) // abs(b)
    q = q if (a < 0) == (b < 0) else -q
    return _int_range(q)


def _mod(a, b):
    a, b = _number(a), _number(b)
    if b == 0:
        raise _err("DivideByZero")
    if is_int(a) and is_int(b):
        if a == INT_MIN and b == -1:
            raise _err("Overflow")
        r = abs(a) % abs(b)
        return -r if a < 0 else r
    with localcontext() as c:
        c.prec = 400
        r = Decimal(a) % Decimal(b)         # Decimal % takes the sign of the dividend, exact
    return fit_decimal(r)


def _neg(a):
    a = _number(a)
    return _int_range(-a) if is_int(a) else -a


def _eq(a, b):
    for x in (a, b):
        if isinstance(x, (list, dict)):
            raise _err("TypeMismatch", "eq of list/record")
    if a is None or b is None:
        return a is None and b is None
    if is_num(a) and is_num(b):
        return Decimal(a) == Decimal(b)
    if type(a) is not type(b):
        return False
    return a == b


def _cmp(op, a, b):
    for x in (a, b):
        if x is None:
            raise _err("NullValue")
    if is_num(a) and is_num(b):
        x, y = Decimal(a), Decimal(b)
    elif isinstance(a, str) and isinstance(b, str):
        x, y = _u16(a), _u16(b)              # code unit order (little endian bytes compare wrongly): use units
        x = [int.from_bytes(x[i:i + 2], "little") for i in range(0, len(x), 2)]
        y = [int.from_bytes(y[i:i + 2], "little") for i in range(0, len(y), 2)]
    else:
        raise _err("TypeMismatch", f"{op} of {_tname(a)} and {_tname(b)}")
    return {"lt": x < y, "le": x <= y, "gt": x > y, "ge": x >= y}[op]


# ---------------------------------------------------------------- conversions

_PARSE_DEC = re.compile(r"^[+-]?(?:[0-9]+(?:,[0-9]+)*(?:\.[0-9]*)?|\.[0-9]+)$")


def _text(v, nested=False):
    if v is None:
        return "null" if nested else ""
    if isinstance(v, bool):
        return "True" if v else "False"
    if isinstance(v, str):
        return '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"' if nested else v
    if is_num(v):
        return _canon(v)
    if isinstance(v, bytes):
        s = base64.b64encode(v).decode("ascii")
        return f'"{s}"' if nested else s
    if isinstance(v, list):
        return "[" + ", ".join(_text(i, True) for i in v) + "]"
    if isinstance(v, dict):
        keys = sorted(v, key=lambda k: [int.from_bytes(_u16(k)[i:i + 2], "little") for i in range(0, len(_u16(k)), 2)])
        return "{" + ", ".join('"%s": %s' % (k, _text(v[k], True)) for k in keys) + "}"
    raise _err("TypeMismatch", f"text of {_tname(v)}")


def _to_string(v, fmt=None, culture=None):
    if v is None:
        raise _err("NullValue")
    if fmt is not None:
        raise _err("InternalError", "toString with a format is not implemented in this runner")
    if isinstance(v, bool):
        return "True" if v else "False"
    if is_num(v):
        return _canon(v)
    raise _err("TypeMismatch", f"toString of {_tname(v)}")


def _parse_int(s):
    s = _str(s)
    if not re.fullmatch(r"[+-]?[0-9]+", s, re.ASCII):
        raise _err("FormatError", s)
    return _int_range(int(s))


def _parse_decimal(s):
    s = _str(s)
    if not _PARSE_DEC.fullmatch(s):
        raise _err("FormatError", s)
    return fit_decimal(Decimal(s.replace(",", "")))


def _to_int(v):
    v = _number(v)
    if is_int(v):
        return v
    if v != v.to_integral_value():
        raise _err("InvalidArgument", "fraction")
    return _int_range(int(v))


def _round(v, digits=0, mode="ToEven"):
    v = Decimal(_number(v))
    digits = _intarg(digits)
    if not 0 <= digits <= 28:
        raise _err("InvalidArgument", "digits")
    if mode not in ("ToEven", "AwayFromZero"):
        raise _err("InvalidArgument", "mode")
    with localcontext() as c:
        c.prec = 400
        return v.quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_EVEN if mode == "ToEven" else ROUND_HALF_UP)


def _mathfn(rounding):
    def f(v):
        v = Decimal(_number(v))
        with localcontext() as c:
            c.prec = 400
            return v.to_integral_value(rounding=rounding)
    return f


def _abs(v):
    v = _number(v)
    return _int_range(abs(v)) if is_int(v) else abs(v)


def _minmax(pick):
    def f(a, b):
        a, b = _number(a), _number(b)
        r = pick(a, b, key=Decimal)
        return r if (is_int(a) and is_int(b)) else Decimal(r)
    return f


# ---------------------------------------------------------------- text ops

def _substring(s, start, length):
    s = _str(s)
    start, length = _intarg(start), _intarg(length)
    n = _u16len(s)
    if start < 0 or length < 0 or start + length > n:
        raise _err("IndexOutOfRange")
    return _from16(_u16(s)[2 * start:2 * (start + length)])


def _index_of(s, needle):
    s, needle = _str(s), _str(needle)
    i = s.find(needle)
    if i < 0:
        return -1
    return _u16len(s[:i])


def _replace(s, old, new):
    s, old, new = _str(s), _str(old), _str(new)
    if old == "":
        raise _err("InvalidArgument", "empty old")
    return s.replace(old, new)


def _split(s, sep):
    s, sep = _str(s), _str(sep)
    return [s] if sep == "" else s.split(sep)


def _join(sep, items):
    sep = _str(sep)
    if not isinstance(_chk(items), list):
        raise _err("TypeMismatch")
    out = []
    for i in items:
        if i is None:
            raise _err("NullValue")
        out.append(_str(i))
    return sep.join(out)


def _concat(*xs):
    for x in xs:
        if x is not None and not isinstance(x, str):
            raise _err("TypeMismatch", "concat of non-string")
    return "".join(x or "" for x in xs)


# ---------------------------------------------------------------- lists, records

def _list(v):
    if not isinstance(_chk(v), list):
        raise _err("TypeMismatch", f"expected list, got {_tname(v)}")
    return v


def _record(v):
    if not isinstance(_chk(v), dict):
        raise _err("TypeMismatch", f"expected record, got {_tname(v)}")
    return v


def _idx(i, n, upper_inclusive=False):
    i = _intarg(i)
    if not (0 <= i < n + (1 if upper_inclusive else 0)):
        raise _err("IndexOutOfRange")
    return i


def _list_filter(lst, cmp, value):
    lst = _list(lst)
    if cmp not in ("eq", "ne", "lt", "le", "gt", "ge"):
        raise _err("InvalidArgument", "cmp")
    return [x for x in lst if OPS[cmp](x, value)]


def _record_get(r, k):
    r = _record(r)
    if k not in r:
        raise _err("KeyNotFound", str(k))
    return r[k]


def _from_b64(s):
    s = _str(s)
    if not re.fullmatch(r"([A-Za-z0-9+/]{4})*([A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?", s):
        raise _err("FormatError")
    try:
        return base64.b64decode(s, validate=True)
    except binascii.Error:
        raise _err("FormatError")


# ---------------------------------------------------------------- PAD source-compatible

_PAD_NUM = re.compile(r"^\s*[+-]?([\d,]+\.?\d*|\.\d+)\s*$")


def _pad_num(v):
    if isinstance(v, bool):
        return None
    if is_num(v):
        return Decimal(v)
    if isinstance(v, str) and _PAD_NUM.match(v):
        try:
            return Decimal(v.replace(",", "").strip())
        except Exception:
            return None
    return None


def _pad_text(v):
    return _text(v)


def _pad_add(a, b):
    x, y = _pad_num(a), _pad_num(b)
    if x is not None and y is not None:
        r = x + y
        return int(r) if r == r.to_integral_value() and abs(r) <= INT_MAX else r
    return _pad_text(a) + _pad_text(b)


def _pad_eq(a, b):
    x, y = _pad_num(a), _pad_num(b)
    if x is not None and y is not None:
        return x == y
    return a == b


OPS = {
    "add": lambda a, b: _arith("add", a, b), "sub": lambda a, b: _arith("sub", a, b),
    "mul": lambda a, b: _arith("mul", a, b), "div": _div, "idiv": _idiv, "mod": _mod, "neg": _neg,
    "eq": _eq, "ne": lambda a, b: not _eq(a, b),
    "lt": lambda a, b: _cmp("lt", a, b), "le": lambda a, b: _cmp("le", a, b),
    "gt": lambda a, b: _cmp("gt", a, b), "ge": lambda a, b: _cmp("ge", a, b),
    "xor": lambda a, b: _bool(a) != _bool(b), "not": lambda a: not _bool(a),
    "isNull": lambda a: a is None, "coalesce": lambda a, b: b if a is None else a,
    "concat": _concat, "text.length": lambda s: _u16len(_str(s)), "text.substring": _substring,
    "text.indexOf": _index_of,
    "text.contains": lambda s, n: _str(n) in _str(s), "text.startsWith": lambda s, n: _str(s).startswith(_str(n)),
    "text.endsWith": lambda s, n: _str(s).endswith(_str(n)), "text.replace": _replace,
    "text.trim": lambda s: _trim(_str(s)), "text.upper": lambda s: _case("upper", _str(s)),
    "text.lower": lambda s: _case("lower", _str(s)), "text.split": _split, "text.join": _join,
    "text": _text, "toString": _to_string, "parseInt": _parse_int, "parseDecimal": _parse_decimal, "toInt": _to_int,
    "math.round": _round, "math.truncate": _mathfn(ROUND_DOWN), "math.floor": _mathfn(ROUND_FLOOR),
    "math.ceiling": _mathfn(ROUND_CEILING), "math.abs": _abs, "math.min": _minmax(min), "math.max": _minmax(max),
    "list.count": lambda l: len(_list(l)), "list.item": lambda l, i: _list(l)[_idx(i, len(l))],
    "list.append": lambda l, x: _list(l) + [x],
    "list.insert": lambda l, i, x: (lambda n: _list(l)[:n] + [x] + l[n:])(_idx(i, len(_list(l)), True)),
    "list.remove": lambda l, i: (lambda n: _list(l)[:n] + l[n + 1:])(_idx(i, len(_list(l)))),
    "list.contains": lambda l, x: any(_eq(y, x) for y in _list(l)), "list.filter": _list_filter,
    "record.get": _record_get, "record.has": lambda r, k: k in _record(r),
    "record.with": lambda r, k, v: {**_record(r), k: v},
    "bytes.toBase64": lambda b: base64.b64encode(b).decode("ascii"), "bytes.fromBase64": _from_b64,
    "pad.add": _pad_add, "pad.eq": _pad_eq,
}
LAZY = {"and", "or", "cond"}


def _bool(v):
    if v is None:
        raise _err("NullValue")
    if not isinstance(v, bool):
        raise _err("TypeMismatch", f"expected bool, got {_tname(v)}")
    return v


def supported_ops():
    return set(OPS) | LAZY


def ev(e, env):
    """Evaluate expression `e`; `env` maps variable names to values."""
    if isinstance(e, dict):
        if "var" in e:
            if e["var"] not in env:
                raise _err("KeyNotFound", f"variable {e['var']}")
            return env[e["var"]]
        if "op" in e:
            op, a = e["op"], e.get("args", [])
            if op == "and":
                return _bool(ev(a[0], env)) and _bool(ev(a[1], env))
            if op == "or":
                return _bool(ev(a[0], env)) or _bool(ev(a[1], env))
            if op == "cond":
                return ev(a[1], env) if _bool(ev(a[0], env)) else ev(a[2], env)
            if op not in OPS:
                raise _err("InternalError", f"operator {op} is not implemented in this runner")
            try:
                return OPS[op](*[ev(i, env) for i in a])
            except TypeError as ex:      # arity of a malformed node
                raise _err("InvalidArgument", f"{op}: {ex}")
        if "list" in e:
            return [ev(i, env) for i in e["list"]]
        if "record" in e:
            return {k: ev(v, env) for k, v in e["record"].items()}
        return lit(e)
    return e


def used_vars(e):
    if isinstance(e, dict):
        if "var" in e:
            return {e["var"]}
        out = set()
        for x in (e.get("args") or []) + (e.get("list") or []) + list((e.get("record") or {}).values()):
            out |= used_vars(x)
        return out
    return set()


def used_ops(e):
    if isinstance(e, dict):
        out = {e["op"]} if "op" in e else set()
        for x in (e.get("args") or []) + (e.get("list") or []) + list((e.get("record") or {}).values()):
            out |= used_ops(x)
        for k in e:
            if k.startswith("$") and k not in ("$int", "$number", "$base64", "$ui"):
                out.add(k)
        return out
    return set()
