import json
import pathlib
from decimal import Decimal

import pytest

from truestep_pywinauto.runner import expr
from truestep_pywinauto.runner.errors import FlowError

VECTORS = json.loads((pathlib.Path(__file__).resolve().parents[1] / "conformance/expr-net/vectors.json").read_text())["vectors"]


def _runnable(v):
    ops = expr.used_ops(v["expr"])
    if ops - expr.supported_ops() or v.get("culture"):
        return False
    return not any(isinstance(n, dict) and n.get("op") == "toString" and len(n.get("args", [])) > 1 for n in _nodes(v["expr"]))


def _nodes(e):
    if isinstance(e, dict):
        yield e
        for x in (e.get("args") or []) + (e.get("list") or []) + list((e.get("record") or {}).values()):
            yield from _nodes(x)


RUN = [v for v in VECTORS if _runnable(v)]


def test_most_vectors_are_covered():
    assert len(RUN) >= 150


@pytest.mark.parametrize("v", RUN, ids=[v["id"] for v in RUN])
def test_net_vectors(v):
    exp = v["expect"]
    if "error" in exp:
        with pytest.raises(FlowError) as ei:
            expr.ev(v["expr"], {})
        assert ei.value.code == exp["error"]["code"]
        return
    got = expr.ev(v["expr"], {})
    want = expr.lit(exp["result"])
    if expr.is_num(got) and expr.is_num(want):
        assert Decimal(got) == Decimal(want)
    else:
        assert got == want and type(got) is type(want)


def test_unsupported_operator_is_reported_not_guessed():
    assert "date.make" in expr.used_ops({"op": "date.make", "args": []}) - expr.supported_ops()
    with pytest.raises(FlowError) as ei:
        expr.ev({"op": "date.make", "args": []}, {})
    assert ei.value.code == "InternalError"


def test_variables_and_short_circuit():
    assert expr.ev({"op": "and", "args": [False, {"var": "undefined"}]}, {}) is False
    with pytest.raises(FlowError) as ei:
        expr.ev({"var": "nope"}, {})
    assert ei.value.code == "KeyNotFound"
    assert expr.ev({"op": "cond", "args": [True, "a", {"var": "undefined"}]}, {}) == "a"


def test_pad_add_and_eq():
    add = lambda a, b: expr.ev({"op": "pad.add", "args": [a, b]}, {})
    assert add(1, "2") == 3 and add("a", "b") == "ab" and add(1, "1e2") == "11e2" and add(1, "1,000") == 1001
    assert expr.ev({"op": "pad.eq", "args": ["1", {"$int": "1"}]}, {}) is True
    assert expr.ev({"op": "pad.eq", "args": ["Apple", "apple"]}, {}) is False
