import sys
from xml.sax.saxutils import quoteattr
exec(open("gen4.py").read().split("types = [")[0])
body = []
for label, sel, attrs in [("c1", "<webctrl id='c1' tag='INPUT' />", 'SimulateType="True" ClickBeforeTyping="True"'),
                          ("c2", "<webctrl id='c2' tag='INPUT' />", 'SimulateType="True" ClickBeforeTyping="True" EmptyField="True"')]:
    body.append(guard("type-" + label, f'<ui:TypeInto {attrs} Text="new">' + target("TypeInto", sel) + '</ui:TypeInto>'))
for attr_target in ["a11", "f1", "f2", "h2", "b-rs", "b12", "b22", "c13", "inner", "outer2"]:
    sel = f"<webctrl tag='TD' aaname='{attr_target}' />" if attr_target != "h2" else "<webctrl tag='TH' aaname='h2' />"
    for attr in ["tableRow", "tableCol"]:
        body.append(guard(f"attr-{attr_target}-{attr}", f'<ui:GetAttribute Attribute="{attr}">' + target("GetAttribute", sel) + '<ui:GetAttribute.Result><OutArgument x:TypeArguments="x:Object">[o]</OutArgument></ui:GetAttribute.Result></ui:GetAttribute>'
            + f'<ui:AppendLine FileName={quoteattr(OUT)} Text={quoteattr(chr(91) + chr(34) + "ATTR " + attr_target + " " + attr + "=[" + chr(34) + " + If(o Is Nothing, " + chr(34) + "<null>" + chr(34) + ", o.ToString) + " + chr(34) + "]" + chr(34) + chr(93))} />'))
body.append(guard("log", '<ui:GetValue>' + target("GetValue", "<webctrl id='log' />") + '<ui:GetValue.Value><OutArgument x:TypeArguments="x:String">[t]</OutArgument></ui:GetValue.Value></ui:GetValue><ui:AppendLine FileName=' + quoteattr(OUT) + ' Text="[&quot;LOG &quot; + t]" />'))
base = open("gen3.py").read()
head = base[base.index("xaml = f'''"):]
xaml_tpl = head[len("xaml = f'''"):head.index("'''\nopen(")]
xaml = eval("f'''" + xaml_tpl + "'''", {"sys": sys, "body": body, "quoteattr": quoteattr, "OUT": OUT})
open(sys.argv[1], "w", encoding="utf-8").write(xaml)
