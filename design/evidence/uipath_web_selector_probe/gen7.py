import sys
from xml.sax.saxutils import quoteattr
exec(open("gen4.py").read().split("types = [")[0])
body = []
def click(label, attrs, pos):
    body.append(guard(label, f'<ui:Click {attrs}><ui:Click.CursorPosition><ui:CursorPosition {pos} /></ui:Click.CursorPosition>' + target("Click", "<webctrl id='box' />") + '</ui:Click>'))
click("sim-tl-10-5", 'SimulateClick="True"', 'Position="TopLeft" OffsetX="10" OffsetY="5"')
click("sim-center", 'SimulateClick="True"', 'Position="Center"')
click("sim-br-m5", 'SimulateClick="True"', 'Position="BottomRight" OffsetX="-5" OffsetY="-5"')
click("win-tl-10-5", 'SendWindowMessages="True"', 'Position="TopLeft" OffsetX="10" OffsetY="5"')
def typ(label, sel, attrs, text):
    body.append(guard(label, f'<ui:TypeInto {attrs} Text={quoteattr(text)}>' + target("TypeInto", sel) + '</ui:TypeInto>'))
typ("simtype-empty", "<webctrl id='s1' tag='INPUT' />", 'SimulateType="True" EmptyField="True"', "new")
typ("simtype-keep", "<webctrl id='s2' tag='INPUT' />", 'SimulateType="True"', "new")
typ("simtype-click", "<webctrl id='s3' tag='INPUT' />", 'SimulateType="True" ClickBeforeTyping="True"', "new")
typ("simtype-keys", "<webctrl id='s4' tag='INPUT' />", 'SimulateType="True"', "[" + chr(34) + "a[k(enter)]b" + chr(34) + "]")
gets = [("tr2c3", "<webctrl tag='TD' tableRow='2' tableCol='3' />"),
        ("tr1c1", "<webctrl tag='TD' tableRow='1' tableCol='1' />"),
        ("th1c2", "<webctrl tag='TH' tableRow='1' tableCol='2' />"),
        ("tr3c3", "<webctrl tag='TD' tableRow='3' tableCol='3' />"),
        ("tr3c2", "<webctrl tag='TD' tableRow='3' tableCol='2' />"),
        ("div-r4c2", "<webctrl tag='DIV' tableRow='4' tableCol='2' />"),
        ("div-r3c2", "<webctrl tag='DIV' tableRow='3' tableCol='2' />"),
        ("tr1-only", "<webctrl tag='TD' tableRow='1' />"),
        ("tr2-idx2", "<webctrl tag='TD' tableRow='2' idx='2' />"),
        ("t2-r2c1", "<webctrl tag='TD' tableRow='2' tableCol='1' idx='2' />"),
        ("t2-x21", "<webctrl tag='TD' tableRow='2' tableCol='1' aaname='x21' />")]
for label, sel in gets:
    body.append(guard("text-" + label, '<ui:GetValue>' + target("GetValue", sel) + '<ui:GetValue.Value><OutArgument x:TypeArguments="x:String">[t]</OutArgument></ui:GetValue.Value></ui:GetValue>'
        + f'<ui:AppendLine FileName={quoteattr(OUT)} Text={quoteattr(chr(91) + chr(34) + "TEXT " + label + "=[" + chr(34) + " + t + " + chr(34) + "]" + chr(34) + chr(93))} />'))
for label, sel in [("ga-r2c3", "<webctrl tag='TD' aaname='r2c23' />"), ("ga-d32", "<webctrl tag='DIV' aaname='d32' />"), ("ga-th", "<webctrl tag='TH' aaname='H2' />")]:
    for attr in ["tableRow", "tableCol"]:
        body.append(guard(f"attr-{label}-{attr}", f'<ui:GetAttribute Attribute="{attr}">' + target("GetAttribute", sel) + '<ui:GetAttribute.Result><OutArgument x:TypeArguments="x:Object">[o]</OutArgument></ui:GetAttribute.Result></ui:GetAttribute>'
            + f'<ui:AppendLine FileName={quoteattr(OUT)} Text={quoteattr(chr(91) + chr(34) + "ATTR " + label + " " + attr + "=[" + chr(34) + " + If(o Is Nothing, " + chr(34) + "<null>" + chr(34) + ", o.ToString) + " + chr(34) + "]" + chr(34) + chr(93))} />'))
body.append(guard("blur", '<ui:Click>' + target("Click", "<webctrl id='log' />") + '</ui:Click>'))
for i in "1234":
    body.append(guard(f"val-s{i}", f'<ui:GetAttribute Attribute="value">' + target("GetAttribute", f"<webctrl id='s{i}' tag='INPUT' />") + '<ui:GetAttribute.Result><OutArgument x:TypeArguments="x:Object">[o]</OutArgument></ui:GetAttribute.Result></ui:GetAttribute>'
        + f'<ui:AppendLine FileName={quoteattr(OUT)} Text={quoteattr(chr(91) + chr(34) + "VAL s" + i + "=[" + chr(34) + " + If(o Is Nothing, " + chr(34) + "<null>" + chr(34) + ", o.ToString) + " + chr(34) + "]" + chr(34) + chr(93))} />'))
body.append(guard("log", '<ui:GetValue>' + target("GetValue", "<webctrl id='log' />") + '<ui:GetValue.Value><OutArgument x:TypeArguments="x:String">[t]</OutArgument></ui:GetValue.Value></ui:GetValue><ui:AppendLine FileName=' + quoteattr(OUT) + ' Text="[&quot;LOG &quot; + t]" />'))
base = open("gen3.py").read()
head = base[base.index("xaml = f'''"):]
xaml_tpl = head[len("xaml = f'''"):head.index("'''\nopen(")]
xaml = eval("f'''" + xaml_tpl + "'''", {"sys": sys, "body": body, "quoteattr": quoteattr, "OUT": OUT})
open(sys.argv[1], "w", encoding="utf-8").write(xaml)
