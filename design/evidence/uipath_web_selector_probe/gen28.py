import sys
from xml.sax.saxutils import quoteattr
exec(open("gen4.py").read().split("types = [")[0])
Q = chr(34)
body = []
def read(tag):
    body.append(guard("read-" + tag, '<Delay Duration="00:00:01.5" /><ui:GetValue>' + target("GetValue", "<webctrl id='s' />") + '<ui:GetValue.Value><OutArgument x:TypeArguments="x:String">[t]</OutArgument></ui:GetValue.Value></ui:GetValue>' + f'<ui:AppendLine FileName={quoteattr(OUT)} Text={quoteattr("[" + Q + "S " + tag + " " + Q + " + t]")} />'))
def state(act, win, tag):
    body.append(guard(tag, f'<ui:{act} Window={quoteattr("[" + win + "]")} />'))
read("initial")
state("RestoreWindow", "browser.Element", "restore1"); read("after-restore1")
state("MaximizeWindow", "browser.Element", "max1"); read("after-max1")
state("RestoreWindow", "browser.Element.GetTopLevelWindow", "restore2"); read("after-restore2")
state("MaximizeWindow", "browser.Element.GetTopLevelWindow", "max2"); read("after-max2")
state("MinimizeWindow", "browser.Element", "min1"); read("after-min1")
state("RestoreWindow", "browser.Element", "restore3"); read("after-restore3")
state("MaximizeWindow", "browser.Element", "max3"); read("after-max3")
state("MaximizeWindow", "browser.Element", "max4-again"); read("after-max4")
base = open("gen3.py").read()
head = base[base.index("xaml = f'''"):]
xaml_tpl = head[len("xaml = f'''"):head.index("'''\nopen(")]
xaml_tpl = xaml_tpl.replace('<Variable x:TypeArguments="x:Object" Name="o" />', '<Variable x:TypeArguments="x:Object" Name="o" /><Variable x:TypeArguments="ui:Browser" Name="browser" />')
xaml_tpl = xaml_tpl.replace('<ui:OpenBrowser BrowserType="Edge"', '<ui:OpenBrowser UiBrowser="[browser]" BrowserType="Edge"')
assert 'UiBrowser' in xaml_tpl
xaml = eval("f'''" + xaml_tpl + "'''", {"sys": sys, "body": body, "quoteattr": quoteattr, "OUT": OUT})
open(sys.argv[1], "w", encoding="utf-8").write(xaml)
