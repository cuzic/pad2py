import logging

from pad2py_runtime import vb


def Main():
    n: int = 0
    _retry_max = round(vb.cdbl("3"))
    for _retry_attempt in range(_retry_max):
        try:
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
            break
        except Exception:
            if _retry_attempt == _retry_max - 1:
                raise
    logging.info(vb.cstr(vb.cstr("n=") + vb.cstr(vb.cstr(n, g=True)), g=True))
