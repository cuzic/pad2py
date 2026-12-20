# pywinauto 側: TKProbe の TextBox に type_keys する。引数: flags(0/1)
import sys, time
from pywinauto import Desktop
TEXT = "a b\tc\nd\re\r\nf"
w = Desktop(backend="uia").window(title="TKProbe")
w.wait("exists ready", timeout=30)
e = w.child_window(control_type="Edit")
if sys.argv[1] == "1":
    e.type_keys(TEXT, with_spaces=True, with_tabs=True, with_newlines=True)
else:
    e.type_keys(TEXT)
time.sleep(1)
