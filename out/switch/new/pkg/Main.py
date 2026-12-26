import logging

from pad2py_runtime import vb


def Main():
    n: int = 0
    logging.info(vb.cstr("a", g=True))
    logging.info(vb.cstr("b", g=True))
    if (lambda _t: _t[0] == _t[1])(vb.cmp(n, 0)):
        n = vb.add(n, 0)
    elif (lambda _t: _t[0] == _t[1])(vb.cmp(n, 1)):
        n = vb.add(n, 1)
    elif (lambda _t: _t[0] == _t[1])(vb.cmp(n, 2)):
        n = vb.add(n, 2)
    elif (lambda _t: _t[0] == _t[1])(vb.cmp(n, 3)):
        n = vb.add(n, 3)
    elif (lambda _t: _t[0] == _t[1])(vb.cmp(n, 4)):
        n = vb.add(n, 4)
    elif (lambda _t: _t[0] == _t[1])(vb.cmp(n, 5)):
        n = vb.add(n, 5)
    elif (lambda _t: _t[0] == _t[1])(vb.cmp(n, 6)):
        n = vb.add(n, 6)
    elif (lambda _t: _t[0] == _t[1])(vb.cmp(n, 7)):
        n = vb.add(n, 7)
    elif (lambda _t: _t[0] == _t[1])(vb.cmp(n, 8)):
        n = vb.add(n, 8)
    elif (lambda _t: _t[0] == _t[1])(vb.cmp(n, 9)):
        n = vb.add(n, 9)
    elif (lambda _t: _t[0] == _t[1])(vb.cmp(n, 10)):
        n = vb.add(n, 10)
    logging.info(vb.cstr(vb.cstr("n=") + vb.cstr(vb.cstr(n, g=True)), g=True))
