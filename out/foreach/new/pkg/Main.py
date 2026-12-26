import logging
from typing import Any

from pad2py_runtime import vb


class MainVars:
    """Main の変数(節の関数が共有する。値は Main の先頭で入れる)。"""

    n: int = vb.nothing
    item: Any = vb.nothing
    k: int = vb.nothing


def Main():
    v = MainVars()
    v.n = 0
    for v.item in [1, 2, 3]:  # noqa: B020
        v.k = 0
        _Main_0(v)
        _Main_1(v)
    _Main_2(v)


def _Main_0(v: MainVars) -> None:
    if vb.cbool((lambda _t: _t[0] == _t[1])(vb.cmp(v.k, 0))):
        v.k = vb.add(v.k, v.item)
    if vb.cbool((lambda _t: _t[0] == _t[1])(vb.cmp(v.k, 0))):
        v.k = vb.add(v.k, v.item)
    if vb.cbool((lambda _t: _t[0] == _t[1])(vb.cmp(v.k, 0))):
        v.k = vb.add(v.k, v.item)
    if vb.cbool((lambda _t: _t[0] == _t[1])(vb.cmp(v.k, 0))):
        v.k = vb.add(v.k, v.item)
    if vb.cbool((lambda _t: _t[0] == _t[1])(vb.cmp(v.k, 0))):
        v.k = vb.add(v.k, v.item)
    if vb.cbool((lambda _t: _t[0] == _t[1])(vb.cmp(v.k, 0))):
        v.k = vb.add(v.k, v.item)
    if vb.cbool((lambda _t: _t[0] == _t[1])(vb.cmp(v.k, 0))):
        v.k = vb.add(v.k, v.item)
    if vb.cbool((lambda _t: _t[0] == _t[1])(vb.cmp(v.k, 0))):
        v.k = vb.add(v.k, v.item)
    if vb.cbool((lambda _t: _t[0] == _t[1])(vb.cmp(v.k, 0))):
        v.k = vb.add(v.k, v.item)


def _Main_1(v: MainVars) -> None:
    if vb.cbool((lambda _t: _t[0] == _t[1])(vb.cmp(v.k, 0))):
        v.k = vb.add(v.k, v.item)
    if vb.cbool((lambda _t: _t[0] == _t[1])(vb.cmp(v.k, 0))):
        v.k = vb.add(v.k, v.item)
    if vb.cbool((lambda _t: _t[0] == _t[1])(vb.cmp(v.k, 0))):
        v.k = vb.add(v.k, v.item)
    v.n = vb.add(v.n, v.k)


def _Main_2(v: MainVars) -> None:
    logging.info(vb.cstr(vb.cstr("n=") + vb.cstr(vb.cstr(v.n, g=True)), g=True))
