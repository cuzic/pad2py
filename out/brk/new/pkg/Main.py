import logging

from pad2py_runtime import vb


def Main():
    n: int = 0
    # TODO: unknown activity: {http://schemas.microsoft.com/netfx/2009/xaml/activities}While attrs={'Condition': '[n <
    #   50]'}
    logging.info(vb.cstr(vb.cstr("n=") + vb.cstr(vb.cstr(n, g=True)), g=True))
