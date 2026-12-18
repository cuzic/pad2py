import sys
exec(open("gen29.py").read().split("S = lambda")[0])
def W(sel):  # 静的セレクタを VB の文字列式に
    return Q + sel + Q
T = lambda label, sel: text(label, W(sel), "")
E = lambda label, sel: exists(label, W(sel), "")
# innertext のワイルドカード
T("it-mid", "<webctrl tag='SPAN' innertext='*10 ent*' />")
T("it-q", "<webctrl tag='SPAN' innertext='?how 2*' />")
E("it-case-ex", "<webctrl tag='SPAN' innertext='*SHOW*' />")
T("it-case", "<webctrl tag='SPAN' innertext='show*' />")
T("it-hidden", "<webctrl tag='P' innertext='*hid*' />")
E("it-full-ex", "<webctrl tag='SPAN' innertext='10 ent*' />")
T("vit-mid", "<webctrl tag='P' visibleinnertext='vis*' />")
E("vit-hidden-ex", "<webctrl tag='P' visibleinnertext='*hid*' />")
T("it-div-class", "<webctrl tag='DIV' class='hero' innertext='*Show*' />")
# parentid のワイルドカード
T("pid-star", "<webctrl parentid='ui-panel-*-content' tag='SPAN' />")
T("pid-star-any", "<webctrl parentid='ui-panel-*-content' />")
E("pid-q-ex", "<webctrl parentid='ui-panel-?-content' tag='SPAN' />")
T("pid-q", "<webctrl parentid='ui-panel-?-content' />")
E("pid-case-ex", "<webctrl parentid='ui-PANEL-*' tag='B' />")
T("pid-case", "<webctrl parentid='Ui-panel-*' />")
# matching:innertext='regex'
R = lambda label, pat, extra="": T(label, f"<webctrl tag='BUTTON' innertext='{pat}' matching:innertext='regex'{extra} />")
R("re-alt", "(Round.*|Start|Reset)")
R("re-part", "tart")
R("re-case", "RESET")
R("re-anchor", "^StartX$")
R("re-dot", "Start.")
R("re-idx2", "Start", " idx='2'")
T("re-class", "<webctrl tag='DIV' class='g2' /><webctrl tag='BUTTON' innertext='^Start' matching:innertext='regex' />")
E("re-none-ex", "<webctrl tag='BUTTON' innertext='^Stop$' matching:innertext='regex' />")
T("re-off", "<webctrl tag='BUTTON' innertext='Start.' matching:innertext='exact' />")
base = open("gen3.py").read()
head = base[base.index("xaml = f'''"):]
xaml_tpl = head[len("xaml = f'''"):head.index("'''\nopen(")]
decl = '<Variable x:TypeArguments="x:Boolean" Name="b" /><Variable x:TypeArguments="x:String" Name="v" /><Variable x:TypeArguments="x:Int32" Name="n" />'
xaml_tpl = xaml_tpl.replace('<Variable x:TypeArguments="x:Object" Name="o" />', '<Variable x:TypeArguments="x:Object" Name="o" />' + decl)
xaml = eval("f'''" + xaml_tpl + "'''", {"sys": sys, "body": body, "quoteattr": quoteattr, "OUT": OUT})
open(sys.argv[1], "w", encoding="utf-8").write(xaml)
