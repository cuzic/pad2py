import json
import pathlib

import pytest

from truestep_pywinauto.runner import adapters
from truestep_pywinauto.runner.errors import FlowError

HERE = pathlib.Path(__file__).resolve().parent
ADAPTERS = {a["capability"]: a for a in json.loads((HERE / "fixtures/runner/pad-fs.adapters.json").read_text())["adapters"]}
VECTORS = json.loads((HERE / "golden/runner/adapter-vectors.json").read_text())["vectors"]


@pytest.mark.parametrize("v", VECTORS, ids=[v["id"] for v in VECTORS])
def test_golden_vector(v):
    ad = ADAPTERS[v["adapter"]]
    if v["kind"] == "plan":
        if "error" in v:
            with pytest.raises(FlowError) as ei:
                adapters.plan(ad, v["source"])
            assert ei.value.code == v["error"] and ei.value.timing == "BeforeEffect"
        else:
            calls, fanned = adapters.plan(ad, v["source"])
            assert calls == v["calls"] and fanned == v["fanned"]
    elif v["kind"] == "result":
        assert adapters.map_result(ad, v["toolResults"], v["fanned"]) == v["expect"]
    else:
        assert list(adapters.map_error(ad, v["toolCode"], v["timing"])) == v["expect"]


def test_fixture_adapters_are_well_formed():
    for ad in ADAPTERS.values():
        assert adapters.shape_problems(ad) == [], ad["capability"]


def test_map_null_target_omits_the_argument():
    ad = {"capability": "c", "tool": "t", "args": {"mode": {"from": "M", "map": [["a", None], ["b", "B"]]}}}
    assert adapters.plan(ad, {"M": "a"}) == ([{}], False)
    assert adapters.plan(ad, {"M": "b"}) == ([{"mode": "B"}], False)


def test_aslist_expr_const_and_ifabsent():
    ad = {"capability": "c", "tool": "t", "args": {
        "sources": {"from": "S", "asList": True}, "k": {"const": 3},
        "flag": {"expr": {"op": "coalesce", "args": [{"var": "F"}, True]}}}}
    assert adapters.plan(ad, {"S": "x"}) == ([{"sources": ["x"], "k": 3, "flag": True}], False)
    calls, _ = adapters.plan(ad, {"S": "x", "F": False})
    assert calls == [{"sources": ["x"], "k": 3, "flag": False}]
    calls, _ = adapters.plan(ad, {"S": ["x", "y"], "F": None})
    assert calls[0]["sources"] == ["x", "y"] and calls[0]["flag"] is True
    with pytest.raises(FlowError) as ei:
        adapters.plan(ad, {"S": None})
    assert ei.value.code == "AdapterUnmapped"


def test_failing_expr_is_unmapped():
    ad = {"capability": "c", "tool": "t", "args": {"x": {"expr": {"op": "idiv", "args": [{"$int": "1"}, {"var": "Z"}]}}}}
    with pytest.raises(FlowError) as ei:
        adapters.plan(ad, {"Z": 0})
    assert ei.value.code == "AdapterUnmapped"


def test_shape_problems_catch_coverage_mistakes():
    bad = {"capability": "c", "tool": "t", "args": {"a": {"from": "X", "const": 1}, "callId": {"const": "x"}},
           "ignore": {"X": {"always": True}}, "fanOut": "Nope"}
    ps = " ".join(adapters.shape_problems(bad))
    assert "exactly one" in ps and "callId" in ps and "both read and ignored" in ps and "fanOut" in ps
