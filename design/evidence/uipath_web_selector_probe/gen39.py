import sys
from xml.sax.saxutils import quoteattr
# UiBrowser 変数(Browser 型)を入力に取る Classic の活動: Attach Browser・Navigate To・Go Back・Refresh・Close Tab。
# Open Browser / Attach Browser の出力 UiBrowser、別タブ、閉じたタブ・代入していない変数を指したとき。
exec(open("gen4.py").read().split("types = [")[0])
Q = chr(34)
U = "http://127.0.0.1:8765/"
def read(tag):
    return ('<Delay Duration="00:00:01" /><ui:GetValue>' + target("GetValue", "<webctrl id='m' />")
            + '<ui:GetValue.Value><OutArgument x:TypeArguments="x:String">[t]</OutArgument></ui:GetValue.Value></ui:GetValue>'
            + f'<ui:AppendLine FileName={quoteattr(OUT)} Text={quoteattr("[" + Q + "M " + tag + " " + Q + " + t]")} />')
def seq(inner):
    return f'<ActivityAction x:TypeArguments="x:Object"><ActivityAction.Argument><DelegateInArgument x:TypeArguments="x:Object" Name="ContextTarget" /></ActivityAction.Argument><Sequence>{inner}</Sequence></ActivityAction>'
def attach(var, inner, out=""):
    extra = f' UiBrowser="[{out}]"' if out else ""
    return f'<ui:BrowserScope Browser="[{var}]"{extra}><ui:BrowserScope.Body>{seq(inner)}</ui:BrowserScope.Body></ui:BrowserScope>'
def open_(page, var, inner):
    return f'<ui:OpenBrowser BrowserType="Edge" Url="{U}{page}" UiBrowser="[{var}]"><ui:OpenBrowser.Body>{seq(inner)}</ui:OpenBrowser.Body></ui:OpenBrowser>'
def nav(var, page):
    return f'<ui:NavigateTo Browser="[{var}]" Url="{U}{page}" />'
click = '<ui:Click ClickType="CLICK_SINGLE" MouseButton="BTN_LEFT">' + target("Click", "<webctrl id='k' />") + '</ui:Click>'
body = [
    guard("open-b", open_(sys.argv[2], "b", read("open-b"))),
    guard("attach-b", attach("b", read("attach-b"))),
    guard("nav-b", nav("b", "p39b.html") + attach("b", read("nav-b"))),
    guard("back-b", '<ui:GoBack Browser="[b]" />' + attach("b", read("back-b"))),
    guard("click-b", attach("b", click + read("click-b"))),
    guard("refresh-b", '<ui:RefreshBrowser Browser="[b]" />' + attach("b", read("refresh-b"))),
    guard("attach-out", attach("b", read("attach-out"), out="b2")),
    guard("nav-b2", nav("b2", "p39b.html") + attach("b", read("nav-b2-via-b"))),
    guard("open-c", open_("p39c.html", "c", read("open-c"))),
    guard("b-after-c", attach("b", read("b-after-c"))),
    guard("c-after-c", attach("c", read("c-after-c"))),
    # c が前面にある間に b を操作し、b と c の両方を読む(今のタブではなく変数のタブに効くか)。
    guard("nav-b-with-c", nav("b", "p39.html") + attach("b", read("nav-b-with-c-b")) + attach("c", read("nav-b-with-c-c"))),
    guard("back-b-with-c", '<ui:GoBack Browser="[b]" />' + attach("b", read("back-b-with-c-b")) + attach("c", read("back-b-with-c-c"))),
    guard("refresh-b-with-c", nav("b", "p39.html") + attach("b", click + read("click-b-with-c")) + '<ui:RefreshBrowser Browser="[b]" />'
          + attach("b", read("refresh-b-with-c-b")) + attach("c", read("refresh-b-with-c-c"))),
    guard("attach-out-with-c", attach("b", read("attach-out-with-c"), out="b3") + nav("b3", "p39b.html")
          + attach("b", read("nav-b3-b")) + attach("c", read("nav-b3-c"))),
    # Browser の無い Close Tab は、囲む Attach Browser のタブを閉じる。
    guard("open-d", open_("p39.html", "d", read("open-d"))),
    guard("close-in-scope", attach("d", "<ui:CloseTab />")),
    guard("d-after-close", attach("d", read("d-after-close"))),
    guard("b-after-close-d", attach("b", read("b-after-close-d"))),
    guard("c-after-close-d", attach("c", read("c-after-close-d"))),
    guard("close-b", '<ui:CloseTab Browser="[b]" />'),
    guard("c-after-close", attach("c", read("c-after-close"))),
    guard("attach-closed", attach("b", read("attach-closed"))),
    guard("nav-closed", nav("b", "p39.html")),
    guard("refresh-closed", '<ui:RefreshBrowser Browser="[b]" />'),
    guard("attach-null", attach("bn", read("attach-null"))),
    guard("nav-null", nav("bn", "p39.html")),
    guard("close-closed", '<ui:CloseTab Browser="[b]" />'),
    guard("back-closed", '<ui:GoBack Browser="[b]" />'),
    guard("close-null", '<ui:CloseTab Browser="[bn]" />'),
    guard("back-null", '<ui:GoBack Browser="[bn]" />'),
    guard("refresh-null", '<ui:RefreshBrowser Browser="[bn]" />'),
    guard("close-c", '<ui:CloseTab Browser="[c]" />'),
]
base = open("gen3.py").read()
head = base[base.index("xaml = f'''"):]
xaml_tpl = head[len("xaml = f'''"):head.index("'''\nopen(")]
start, end = xaml_tpl.index("<ui:OpenBrowser"), xaml_tpl.index("</ui:OpenBrowser>") + len("</ui:OpenBrowser>")
xaml_tpl = xaml_tpl[:start] + '{"".join(body)}' + xaml_tpl[end:]
xaml_tpl = xaml_tpl.replace('<Variable x:TypeArguments="x:Object" Name="o" />', "".join(
    f'<Variable x:TypeArguments="ui:Browser" Name="{v}" />' for v in ("b", "b2", "b3", "c", "d", "bn")))
xaml = eval("f'''" + xaml_tpl + "'''", {"sys": sys, "body": body, "quoteattr": quoteattr, "OUT": OUT})
open(sys.argv[1], "w", encoding="utf-8").write(xaml)
