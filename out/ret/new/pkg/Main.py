import logging

from pad2py_runtime import vb


def Main():
    n: int = 0
    if vb.cbool((lambda _t: _t[0] < _t[1])(vb.cmp(n, 100))):
        n = vb.add(n, 1)
    if vb.cbool((lambda _t: _t[0] < _t[1])(vb.cmp(n, 100))):
        n = vb.add(n, 1)
    if vb.cbool((lambda _t: _t[0] < _t[1])(vb.cmp(n, 100))):
        n = vb.add(n, 1)
    if vb.cbool((lambda _t: _t[0] < _t[1])(vb.cmp(n, 100))):
        n = vb.add(n, 1)
    if vb.cbool((lambda _t: _t[0] < _t[1])(vb.cmp(n, 100))):
        n = vb.add(n, 1)
    if vb.cbool((lambda _t: _t[0] < _t[1])(vb.cmp(n, 100))):
        n = vb.add(n, 1)
    if vb.cbool((lambda _t: _t[0] == _t[1])(vb.cmp(n, 6))):
        return
    if vb.cbool((lambda _t: _t[0] < _t[1])(vb.cmp(n, 100))):
        n = vb.add(n, 1)
    if vb.cbool((lambda _t: _t[0] < _t[1])(vb.cmp(n, 100))):
        n = vb.add(n, 1)
    if vb.cbool((lambda _t: _t[0] < _t[1])(vb.cmp(n, 100))):
        n = vb.add(n, 1)
    if vb.cbool((lambda _t: _t[0] < _t[1])(vb.cmp(n, 100))):
        n = vb.add(n, 1)
    if vb.cbool((lambda _t: _t[0] < _t[1])(vb.cmp(n, 100))):
        n = vb.add(n, 1)
    if vb.cbool((lambda _t: _t[0] < _t[1])(vb.cmp(n, 100))):
        n = vb.add(n, 1)
    logging.info(vb.cstr(vb.cstr("after n=") + vb.cstr(vb.cstr(n, g=True)), g=True))
