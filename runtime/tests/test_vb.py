"""vb の部品が VB.NET(Option Strict Off)と同じ値を返すこと。

生成コードを通した試験は pad2py の tests/test_uipath_*.py にある。
"""

import pytest

from pad2py_runtime import vb


def test_cstr_follows_vb():
    assert vb.cstr(True) == "True"
    assert vb.cstr(None) == ""  # Nothing は空の文字列
    assert vb.cstr(1.5) == "1.5"
    assert vb.cstr(3, g=True) == "3"


def test_add_follows_vb_plus():
    assert vb.add("1", 2) == 3  # 文字列と数の + は Double の足し算
    assert vb.add("a", "b") == "ab"
    assert vb.add(None, "x") == "x"
    assert vb.add(True, 1) == 0  # True は -1


def test_cbool_follows_vb():
    assert vb.cbool("True") is True
    assert vb.cbool(None) is False
    assert vb.cbool("0") is False
    assert vb.cbool(2) is True


def test_comparisons_convert_like_vb():
    assert vb.eq(None, "") and vb.eq(None, 0)  # Nothing は相手の型の既定値
    assert vb.lt("10", 9) is False  # 文字列と数は数で比べる
    assert vb.eq("1", 1.0)
    assert vb.gt(True, -2)  # True は -1
    assert vb.ne("a", "b") and vb.le(1, 1) and vb.ge(2, 1)


def test_not_is_logical_for_boolean_and_bitwise_for_numbers():
    assert vb.not_(True) is False
    assert vb.not_(5) == -6
    assert vb.not_("2") == -3


def test_data_table_helpers():
    table = [{"a": 1, "b": "x"}, {"a": 2, "b": "y"}]
    assert vb.count(table) == 2
    assert vb.dt_count(table, "Columns") == 2
    assert vb.dt_cell(table[0], "b") == "x"
    assert vb.dt_row(table, 1) == {"a": 2, "b": "y"}
    assert vb.dt_rows(table) == table
    with pytest.raises(NotImplementedError):
        vb.count([1])  # 辞書の行のリストでないものは数えない


def test_string_and_number_helpers():
    assert vb.trim("  a  ") == "a"
    assert vb.num("3") == 3.0
    assert vb.cdbl("1,234.5") == 1234.5
    assert vb.mod(7, 3) == 1
    assert vb.split("a,,b", [","], True) == ["a", "b"]  # StringSplitOptions.RemoveEmptyEntries
    assert vb.distinct(["a", "a", "b"]) == ["a", "b"]


def test_todo_and_nothing_are_none():
    assert vb.todo("Foo(x)") is None
    assert vb.nothing(str) is None and vb.not_passed is None and vb.todo("Foo(x)", int) is None
    assert vb.is_nothing(None) and not vb.is_nothing("")
