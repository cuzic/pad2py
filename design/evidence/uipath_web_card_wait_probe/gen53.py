import sys, uuid
from xml.sax.saxutils import quoteattr
E = "/home/cuzic/pad2py-web-integrated/design/evidence/uipath_web_selector_probe/"
OUT = r"C:\pad2py-verify\out.txt"
Q = chr(34)
def al(expr): return f'<ui:AppendLine FileName={quoteattr(OUT)} Text={quoteattr("[" + expr + "]")} />'
NOW = 'DateTime.Now.ToString("HH:mm:ss.fff")'
def guard(label, inner):
    return (f'<TryCatch><TryCatch.Try><Sequence>{al(Q + label + "|start|" + Q + " + " + NOW)}{inner}{al(Q + label + "|OK|" + Q + " + " + NOW)}</Sequence></TryCatch.Try>'
            '<TryCatch.Catches><Catch x:TypeArguments="s:Exception"><ActivityAction x:TypeArguments="s:Exception"><ActivityAction.Argument><DelegateInArgument x:TypeArguments="s:Exception" Name="ex" /></ActivityAction.Argument>'
            + al(Q + label + "|ERR|" + Q + " + " + NOW + " + " + Q + "|" + Q + " + ex.GetType().Name + " + Q + ": " + Q + " + ex.Message.Replace(vbCr, " + Q + " " + Q + ").Replace(vbLf, " + Q + " " + Q + ")")
            + '</ActivityAction></Catch></TryCatch.Catches></TryCatch>')
def tgt(act, sel, scope):
    return (f'<uix:{act}.Target><uix:TargetAnchorable ElementType="Text" FullSelectorArgument={quoteattr(sel)} '
            f'ScopeSelectorArgument={quoteattr(scope)} SearchSteps="Selector" /></uix:{act}.Target>')
def card(open_mode, close_mode, title, url=None, extra="", read=None):
    guid = str(uuid.uuid4())
    scope = f"<html app='msedge.exe' title='{title}' />"
    inner = ""
    if read:
        inner = (f'<uix:NGetText ScopeIdentifier="{guid}" TextString="[t]" Version="V3">' + tgt("NGetText", "<webctrl id='q' />", scope) + '</uix:NGetText>'
                 + al(f'"{read} q=" + t'))
    u = f' Url="http://127.0.0.1:8765/{url}"' if url else ""
    return (f'<uix:NApplicationCard AttachMode="ByInstance" CloseMode="{close_mode}" OpenMode="{open_mode}" ScopeGuid="{guid}" Version="V2" {extra}>'
            '<uix:NApplicationCard.Body><ActivityAction x:TypeArguments="x:Object"><ActivityAction.Argument><DelegateInArgument x:TypeArguments="x:Object" Name="WSSessionData" /></ActivityAction.Argument>'
            f'<Sequence>{inner}</Sequence></ActivityAction></uix:NApplicationCard.Body>'
            f'<uix:NApplicationCard.TargetApp><uix:TargetApp BrowserType="Edge" Selector={quoteattr(scope)}{u} /></uix:NApplicationCard.TargetApp></uix:NApplicationCard>')
def opener(t): return card("Always", "Never", f"p51 {t} start", f"p51a.html?t={t}")
body = [
    guard("o-i2", opener("i2")), guard("i2", card("IfNotOpen", "Always", "p51 i2 late", read="i2")),
    guard("i3", card("IfNotOpen", "Never", "p51 none", extra='Timeout="3"')),
    guard("i4", card("IfNotOpen", "Never", "p51 none")),
    guard("o-i5", opener("i5")), guard("i5", card("IfNotOpen", "Always", "p51 i5 late", "p51a.html?t=i5x", extra='Timeout="10"', read="i5")),
]
base = open(E + "gen3.py").read()
head = base[base.index("xaml = f'''"):]
xaml_tpl = head[len("xaml = f'''"):head.index("'''\nopen(")]
xaml_tpl = xaml_tpl.replace('xmlns:ui="http://schemas.uipath.com/workflow/activities"', 'xmlns:ui="http://schemas.uipath.com/workflow/activities" xmlns:uix="http://schemas.uipath.com/workflow/activities/uix"')
start = xaml_tpl.index("<ui:OpenBrowser"); end = xaml_tpl.index("</ui:OpenBrowser>") + len("</ui:OpenBrowser>")
xaml_tpl = xaml_tpl[:start] + '{"".join(body)}' + xaml_tpl[end:]
xaml = eval("f'''" + xaml_tpl + "'''", {"sys": sys, "body": body, "quoteattr": quoteattr, "OUT": OUT})
open(sys.argv[1], "w", encoding="utf-8").write(xaml)
