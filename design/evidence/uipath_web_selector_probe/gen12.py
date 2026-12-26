import sys, uuid
from xml.sax.saxutils import quoteattr
exec(open("gen11.py").read().split("def actions(")[0].replace('p11', 'p12'))
exec(open("gen4.py").read().split("types = [")[0].replace("def guard", "def guard_classic").replace("def target", "def target_classic"))
Q = chr(34)
def esc(expr):
    return expr + ".Replace(vbCr, " + Q + "\\r" + Q + ").Replace(vbLf, " + Q + "\\n" + Q + ").Replace(vbTab, " + Q + "\\t" + Q + ")"
def modern(guid, scope):
    s = guard("m-type-default", f'<uix:NTypeInto ScopeIdentifier="{guid}" Version="V5" Text="new">' + tgt("NTypeInto", "<webctrl id='m1' />", scope) + '</uix:NTypeInto>')
    for i in ["g1", "g5", "g3", "g2", "gh"]:
        s += guard(f"m-gettext-{i}", f'<uix:NGetText ScopeIdentifier="{guid}" TextString="[t]" Version="V3">' + tgt("NGetText", f"<webctrl id='{i}' />", scope) + '</uix:NGetText>'
                   + f'<ui:AppendLine FileName={quoteattr(OUT)} Text={quoteattr("[" + Q + "MTEXT " + i + "=[" + Q + " + " + esc("t") + " + " + Q + "]" + Q + "]")} />')
    return s
body = [card("modern", "", modern)]
classic = []
classic.append(guard_classic("c-simclick", '<ui:Click SimulateClick="True">' + target_classic("Click", "<webctrl id='box' />") + '</ui:Click>'))
for label, sel in [("placeholder", "<webctrl tag='INPUT' placeholder='Ask anything' />"), ("isleaf0", "<webctrl tag='DIV' class='lf' isleaf='0' />"), ("isleaf1", "<webctrl tag='DIV' class='lf' isleaf='1' />")]:
    classic.append(guard_classic(f"c-{label}", '<ui:GetAttribute Attribute="outerHTML">' + target_classic("GetAttribute", sel) + '<ui:GetAttribute.Result><OutArgument x:TypeArguments="x:Object">[o]</OutArgument></ui:GetAttribute.Result></ui:GetAttribute>'
        + f'<ui:AppendLine FileName={quoteattr(OUT)} Text={quoteattr("[" + Q + "SEL " + label + "=[" + Q + " + If(o Is Nothing, " + Q + "<null>" + Q + ", o.ToString) + " + Q + "]" + Q + "]")} />'))
classic.append(guard_classic("c-log", '<ui:GetValue>' + target_classic("GetValue", "<webctrl id='log' />") + '<ui:GetValue.Value><OutArgument x:TypeArguments="x:String">[t]</OutArgument></ui:GetValue.Value></ui:GetValue><ui:AppendLine FileName=' + quoteattr(OUT) + ' Text="[&quot;LOG classic &quot; + t]" />'))
base = open("gen3.py").read()
head = base[base.index("xaml = f'''"):]
xaml_tpl = head[len("xaml = f'''"):head.index("'''\nopen(")]
xaml_tpl = xaml_tpl.replace('xmlns:ui="http://schemas.uipath.com/workflow/activities"', 'xmlns:ui="http://schemas.uipath.com/workflow/activities" xmlns:uix="http://schemas.uipath.com/workflow/activities/uix"')
xaml_tpl = xaml_tpl.replace('{"".join(body)}', '{"".join(classic)}')
start = xaml_tpl.index("<ui:OpenBrowser")
xaml_tpl = xaml_tpl[:start] + '{"".join(body)}' + xaml_tpl[start:]
xaml = eval("f'''" + xaml_tpl + "'''", {"sys": sys, "body": body, "classic": classic, "quoteattr": quoteattr, "OUT": OUT})
open(sys.argv[1], "w", encoding="utf-8").write(xaml)
