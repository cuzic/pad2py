# 案: エスケープの関数で空白・タブ・改行を UiPath と同じキーにする
import time
from pywinauto import Desktop
def _pywinauto_type_keys_escape(s):
    out = []
    for ch in s:
        if ch in "~^%+(){}":
            out.append("{" + ch + "}")
        else:
            out.append({" ": "{SPACE}", "\t": "{TAB}", "\r": "{ENTER}", "\n": "^{ENTER}"}.get(ch, ch))
    return "".join(out)
TEXT = "a b\tc\nd\re\r\nf"
w = Desktop(backend="uia").window(title="TKProbe")
w.wait("exists ready", timeout=30)
w.child_window(control_type="Edit").type_keys(_pywinauto_type_keys_escape(TEXT))
time.sleep(1)
