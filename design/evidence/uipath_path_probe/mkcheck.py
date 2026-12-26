import sys; sys.path.insert(0, "/home/cuzic/pad2py-web-integrated"); sys.path.insert(0, "/home/cuzic/tmp/r54")
from dump_daemon.uipath_codegen.render import VB_NET_HELPERS
from paths import P
out = [VB_NET_HELPERS["_vb_path_dirname"], VB_NET_HELPERS["_vb_full_path"], open("/home/cuzic/tmp/r54/cand.py").read()]
out.append(f"""
import os, sys
os.chdir(sys.argv[1])
P = {P!r} + [None]
def nz(v): return "<null>" if v is None else "[" + v + "]"
def t(label, f):
    try: print(label + "=" + nz(f()))
    except BaseException as e: print(label + " ERR " + type(e).__name__ + " " + str(e)[:60])
for i, p in enumerate(P):
    t(f"gfn{{i}}", lambda: _vb_path_filename(p)); t(f"gext{{i}}", lambda: _vb_path_ext(p)); t(f"gstem{{i}}", lambda: _vb_path_stem(p))
    t(f"fifull{{i}}", lambda: _net_file_info(p)); t(f"finame{{i}}", lambda: _vb_path_filename(_net_file_info(p)))
    t(f"fidir{{i}}", lambda: _vb_path_dirname(_net_file_info(p))); t(f"fiext{{i}}", lambda: _vb_path_ext(_net_file_info(p), info=True))
""")
open("/home/cuzic/tmp/r54/check57.py", "w").write("\n".join(out))
