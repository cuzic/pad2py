import sys, uuid
from xml.sax.saxutils import quoteattr
exec(open("gen11.py").read().split("def actions(")[0].replace('p11', 'p13'))
Q = chr(34)
def esc(expr):
    return expr + ".Replace(vbCr, " + Q + "\\r" + Q + ").Replace(vbLf, " + Q + "\\n" + Q + ").Replace(ChrW(160), " + Q + "~" + Q + ")"
def body_fn(prefix, typing):
    def fn(guid, scope):
        s = ""
        if typing:
            for i, ver in [("v5", ' Version="V5"'), ("v3", ' Version="V3"'), ("vn", "")]:
                s += guard(f"{prefix}-type-{i}", f'<uix:NTypeInto ScopeIdentifier="{guid}"{ver} Text="new">' + tgt("NTypeInto", f"<webctrl id='{i}' />", scope) + '</uix:NTypeInto>')
            for i, text in [("b1", "a[[b"), ("b2", "x[1] item"), ("b3", "a]b")]:
                s += guard(f"{prefix}-type-{i}", f'<uix:NTypeInto ScopeIdentifier="{guid}" Version="V5" Text={quoteattr(text)}>' + tgt("NTypeInto", f"<webctrl id='{i}' />", scope) + '</uix:NTypeInto>')
        for i in ["n1", "n2"]:
            s += guard(f"{prefix}-gettext-{i}", f'<uix:NGetText ScopeIdentifier="{guid}" TextString="[t]" Version="V3">' + tgt("NGetText", f"<webctrl id='{i}' />", scope) + '</uix:NGetText>'
                + f'<ui:AppendLine FileName={quoteattr(OUT)} Text={quoteattr("[" + Q + "MTEXT " + prefix + " " + i + "=[" + Q + " + " + esc("t") + " + " + Q + "]" + Q + "]")} />')
        return s
    return fn
body = [card("default", "", body_fn("default", True)), card("simulate", 'InteractionMode="Simulate"', body_fn("simulate", False)),
        card("chromium", 'InteractionMode="DebuggerApi"', body_fn("chromium", False))]
base = open("gen3.py").read()
head = base[base.index("xaml = f'''"):]
xaml_tpl = head[len("xaml = f'''"):head.index("'''\nopen(")]
xaml_tpl = xaml_tpl.replace('xmlns:ui="http://schemas.uipath.com/workflow/activities"', 'xmlns:ui="http://schemas.uipath.com/workflow/activities" xmlns:uix="http://schemas.uipath.com/workflow/activities/uix"')
start = xaml_tpl.index("<ui:OpenBrowser"); end = xaml_tpl.index("</ui:OpenBrowser>") + len("</ui:OpenBrowser>")
xaml_tpl = xaml_tpl[:start] + '{"".join(body)}' + xaml_tpl[end:]
xaml = eval("f'''" + xaml_tpl + "'''", {"sys": sys, "body": body, "quoteattr": quoteattr, "OUT": OUT})
open(sys.argv[1], "w", encoding="utf-8").write(xaml)
