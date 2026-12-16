import sys, uuid
from xml.sax.saxutils import quoteattr
exec(open("gen11.py").read().split("def actions(")[0].replace('p11', 'p15'))
Q = chr(34)
SEC = lambda s: "[New System.Net.NetworkCredential(" + Q + Q + ", " + Q + s + Q + ").SecurePassword]"
def body_fn(prefix):
    def fn(guid, scope):
        s = ""
        cases = [("b1", 'Text="a[[b"'), ("b2", 'Text=' + quoteattr("[" + Q + "a[[b" + Q + " + String.Empty]")),
                 ("b3", 'SecureText=' + quoteattr(SEC("a[[b"))), ("b4", 'SecureText=' + quoteattr(SEC("x[1] y"))),
                 ("b5", 'Text=' + quoteattr("[" + Q + "x[1] y" + Q + " + String.Empty]"))]
        for i, attr in cases:
            s += guard(f"{prefix}-type-{i}", f'<uix:NTypeInto ScopeIdentifier="{guid}" Version="V5" {attr}>' + tgt("NTypeInto", f"<webctrl id='{i}' />", scope) + '</uix:NTypeInto>')
        return s
    return fn
body = [card("default", "", body_fn("default")), card("hardware", 'InteractionMode="HardwareEvents"', body_fn("hardware")),
        card("chromium", 'InteractionMode="DebuggerApi"', body_fn("chromium"))]
base = open("gen3.py").read()
head = base[base.index("xaml = f'''"):]
xaml_tpl = head[len("xaml = f'''"):head.index("'''\nopen(")]
xaml_tpl = xaml_tpl.replace('xmlns:ui="http://schemas.uipath.com/workflow/activities"', 'xmlns:ui="http://schemas.uipath.com/workflow/activities" xmlns:uix="http://schemas.uipath.com/workflow/activities/uix"')
start = xaml_tpl.index("<ui:OpenBrowser"); end = xaml_tpl.index("</ui:OpenBrowser>") + len("</ui:OpenBrowser>")
xaml_tpl = xaml_tpl[:start] + '{"".join(body)}' + xaml_tpl[end:]
xaml = eval("f'''" + xaml_tpl + "'''", {"sys": sys, "body": body, "quoteattr": quoteattr, "OUT": OUT})
open(sys.argv[1], "w", encoding="utf-8").write(xaml)
