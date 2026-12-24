import logging

from pad2py_runtime import vb


def Main():
    n: int = 0
    try:
        n = vb.intdiv(round(vb.num(1)), round(vb.num(0)))
    except Exception as exception:
        logging.info(vb.cstr(vb.cstr("caught ") + vb.cstr(str(exception)), g=True))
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
        logging.info(vb.cstr(vb.cstr("n=") + vb.cstr(vb.cstr(n, g=True)), g=True))
