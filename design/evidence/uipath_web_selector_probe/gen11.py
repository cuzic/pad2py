import sys, uuid
from xml.sax.saxutils import quoteattr
OUT = r"C:\pad2py-verify\out.txt"
Q = chr(34)
def tgt(act, sel, scope):
    return (f'<uix:{act}.Target><uix:TargetAnchorable ElementType="Text" FullSelectorArgument={quoteattr(sel)} '
            f'ScopeSelectorArgument={quoteattr(scope)} SearchSteps="Selector" /></uix:{act}.Target>')
def guard(label, inner):
    return (f'<TryCatch><TryCatch.Try><Sequence>{inner}<ui:AppendLine FileName={quoteattr(OUT)} Text={quoteattr("[" + Q + label + "|OK" + Q + "]")} /></Sequence></TryCatch.Try>'
            '<TryCatch.Catches><Catch x:TypeArguments="s:Exception"><ActivityAction x:TypeArguments="s:Exception"><ActivityAction.Argument><DelegateInArgument x:TypeArguments="s:Exception" Name="ex" /></ActivityAction.Argument>'
            f'<ui:AppendLine FileName={quoteattr(OUT)} Text={quoteattr("[" + Q + label + "|ERR|" + Q + " + ex.GetType().Name + " + Q + ": " + Q + " + ex.Message.Replace(vbCr, " + Q + " " + Q + ").Replace(vbLf, " + Q + " " + Q + ")]")} />'
            '</ActivityAction></Catch></TryCatch.Catches></TryCatch>')
def card(name, mode_attr, inner_fn):
    guid = str(uuid.uuid4())
    scope = "<html app='msedge.exe' title='p11' />"
    inner = inner_fn(guid, scope)
    inner += guard(f"{name}-log", f'<uix:NGetText ScopeIdentifier="{guid}" TextString="[t]" Version="V3">' + tgt("NGetText", "<webctrl id='log' />", scope) + '</uix:NGetText>'
                   + f'<ui:AppendLine FileName={quoteattr(OUT)} Text={quoteattr("[" + Q + "LOG " + name + " " + Q + " + t]")} />')
    return guard(name, f'<uix:NApplicationCard AttachMode="ByInstance" CloseMode="Always" OpenMode="Always" ScopeGuid="{guid}" Version="V2" {mode_attr}>'
        '<uix:NApplicationCard.Body><ActivityAction x:TypeArguments="x:Object"><ActivityAction.Argument><DelegateInArgument x:TypeArguments="x:Object" Name="WSSessionData" /></ActivityAction.Argument>'
        f'<Sequence>{inner}</Sequence></ActivityAction></uix:NApplicationCard.Body>'
        f'<uix:NApplicationCard.TargetApp><uix:TargetApp BrowserType="Edge" Selector={quoteattr(scope)} Url="http://127.0.0.1:8765/p11.html" /></uix:NApplicationCard.TargetApp></uix:NApplicationCard>')
def actions(prefix):
    def fn(guid, scope):
        s = guard(f"{prefix}-click", f'<uix:NClick ScopeIdentifier="{guid}" Version="V5">' + tgt("NClick", "<webctrl id='box' />", scope) + '</uix:NClick>')
        for i, attrs in [("i1", 'ClickBeforeMode="None" EmptyFieldMode="SingleLine"'), ("i2", 'ClickBeforeMode="Single" EmptyFieldMode="SingleLine"'),
                         ("i3", 'ClickBeforeMode="None" EmptyFieldMode="None"'), ("i4", 'ClickBeforeMode="None" EmptyFieldMode="SingleLine"')]:
            text = "a[k(enter)]b" if i == "i4" else "new"
            s += guard(f"{prefix}-type-{i}", f'<uix:NTypeInto ActivateBefore="True" ScopeIdentifier="{guid}" Version="V5" {attrs} Text={quoteattr(text)}>' + tgt("NTypeInto", f"<webctrl id='{i}' />", scope) + '</uix:NTypeInto>')
        return s
    return fn
body = [card("default", "", actions("default")), card("simulate", 'InteractionMode="Simulate"', actions("simulate")),
        card("hardware", 'InteractionMode="HardwareEvents"', actions("hardware")), card("chromium", 'InteractionMode="DebuggerApi"', actions("chromium"))]
base = open("gen3.py").read()
head = base[base.index("xaml = f'''"):]
xaml_tpl = head[len("xaml = f'''"):head.index("'''\nopen(")]
xaml_tpl = xaml_tpl.replace('xmlns:ui="http://schemas.uipath.com/workflow/activities"', 'xmlns:ui="http://schemas.uipath.com/workflow/activities" xmlns:uix="http://schemas.uipath.com/workflow/activities/uix"')
# no outer OpenBrowser: cards open their own tabs
start = xaml_tpl.index("<ui:OpenBrowser"); end = xaml_tpl.index("</ui:OpenBrowser>") + len("</ui:OpenBrowser>")
xaml_tpl = xaml_tpl[:start] + '{"".join(body)}' + xaml_tpl[end:]
xaml = eval("f'''" + xaml_tpl + "'''", {"sys": sys, "body": body, "quoteattr": quoteattr, "OUT": OUT})
open(sys.argv[1], "w", encoding="utf-8").write(xaml)
