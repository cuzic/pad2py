import logging

from pad2py_runtime import vb


class MainVars:
    """Main の変数(節の関数が共有する。値は Main の先頭で入れる)。"""

    n: int = vb.nothing


def Main():
    v = MainVars()
    v.n = 0
    if vb.cbool((lambda _t: _t[0] == _t[1])(vb.cmp(v.n, 1))):
        logging.info(vb.cstr("one", g=True))
    else:
        _Main_0(v)
        _Main_1(v)
    _Main_2(v)


def _Main_0(v: MainVars) -> None:
    if vb.cbool((lambda _t: _t[0] < _t[1])(vb.cmp(v.n, 100))):
        v.n = vb.add(v.n, 1)
    if vb.cbool((lambda _t: _t[0] < _t[1])(vb.cmp(v.n, 100))):
        v.n = vb.add(v.n, 1)
    if vb.cbool((lambda _t: _t[0] < _t[1])(vb.cmp(v.n, 100))):
        v.n = vb.add(v.n, 1)
    if vb.cbool((lambda _t: _t[0] < _t[1])(vb.cmp(v.n, 100))):
        v.n = vb.add(v.n, 1)
    if vb.cbool((lambda _t: _t[0] < _t[1])(vb.cmp(v.n, 100))):
        v.n = vb.add(v.n, 1)
    if vb.cbool((lambda _t: _t[0] < _t[1])(vb.cmp(v.n, 100))):
        v.n = vb.add(v.n, 1)
    if vb.cbool((lambda _t: _t[0] < _t[1])(vb.cmp(v.n, 100))):
        v.n = vb.add(v.n, 1)
    if vb.cbool((lambda _t: _t[0] < _t[1])(vb.cmp(v.n, 100))):
        v.n = vb.add(v.n, 1)
    if vb.cbool((lambda _t: _t[0] < _t[1])(vb.cmp(v.n, 100))):
        v.n = vb.add(v.n, 1)


def _Main_1(v: MainVars) -> None:
    if vb.cbool((lambda _t: _t[0] < _t[1])(vb.cmp(v.n, 100))):
        v.n = vb.add(v.n, 1)
    if vb.cbool((lambda _t: _t[0] < _t[1])(vb.cmp(v.n, 100))):
        v.n = vb.add(v.n, 1)
    if vb.cbool((lambda _t: _t[0] < _t[1])(vb.cmp(v.n, 100))):
        v.n = vb.add(v.n, 1)


def _Main_2(v: MainVars) -> None:
    logging.info(vb.cstr(vb.cstr("n=") + vb.cstr(vb.cstr(v.n, g=True)), g=True))
