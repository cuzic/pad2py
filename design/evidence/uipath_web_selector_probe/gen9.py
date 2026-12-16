import sys
from xml.sax.saxutils import quoteattr
exec(open("gen4.py").read().split("types = [")[0])
body = []
body.append(guard("sim-nopos", '<ui:Click SimulateClick="True">' + target("Click", "<webctrl id='box' />") + '</ui:Click>'))
for i in ["a1", "a2", "a3", "a4", "a5"]:
    body.append(guard(f"aaname-{i}", '<ui:GetAttribute Attribute="aaname">' + target("GetAttribute", f"<webctrl id='{i}' />") + '<ui:GetAttribute.Result><OutArgument x:TypeArguments="x:Object">[o]</OutArgument></ui:GetAttribute.Result></ui:GetAttribute>'
        + f'<ui:AppendLine FileName={quoteattr(OUT)} Text={quoteattr(chr(91)+chr(34)+"AANAME "+i+"=["+chr(34)+" + If(o Is Nothing, "+chr(34)+"<null>"+chr(34)+", o.ToString) + "+chr(34)+"]"+chr(34)+chr(93))} />'))
body.append(guard("held", '<ui:TypeInto Text="%[d(shift)]ab">' + target("TypeInto", "<webctrl id='k1' tag='INPUT' />") + '</ui:TypeInto>'))
body.append(guard("after", '<ui:TypeInto Text="cd">' + target("TypeInto", "<webctrl id='k2' tag='INPUT' />") + '</ui:TypeInto>'))
body.append(guard("ta-empty", '<ui:TypeInto EmptyField="True" Text="new">' + target("TypeInto", "<webctrl id='ta' tag='TEXTAREA' />") + '</ui:TypeInto>'))
body.append(guard("release", '<ui:TypeInto Text="%[u(shift)]">' + target("TypeInto", "<webctrl id='k2' tag='INPUT' />") + '</ui:TypeInto>'))
for i in ["k1", "k2"]:
    body.append(guard(f"val-{i}", '<ui:GetAttribute Attribute="value">' + target("GetAttribute", f"<webctrl id='{i}' tag='INPUT' />") + '<ui:GetAttribute.Result><OutArgument x:TypeArguments="x:Object">[o]</OutArgument></ui:GetAttribute.Result></ui:GetAttribute>'
        + f'<ui:AppendLine FileName={quoteattr(OUT)} Text={quoteattr(chr(91)+chr(34)+"VAL "+i+"=["+chr(34)+" + If(o Is Nothing, "+chr(34)+"<null>"+chr(34)+", o.ToString) + "+chr(34)+"]"+chr(34)+chr(93))} />'))
body.append(guard("ta-text", '<ui:GetValue>' + target("GetValue", "<webctrl id='ta' tag='TEXTAREA' />") + '<ui:GetValue.Value><OutArgument x:TypeArguments="x:String">[t]</OutArgument></ui:GetValue.Value></ui:GetValue>'
    + f'<ui:AppendLine FileName={quoteattr(OUT)} Text={quoteattr(chr(91)+chr(34)+"TA=["+chr(34)+" + t.Replace(vbLf, "+chr(34)+"/"+chr(34)+").Replace(vbCr, "+chr(34)+chr(34)+") + "+chr(34)+"]"+chr(34)+chr(93))} />'))
body.append(guard("log", '<ui:GetValue>' + target("GetValue", "<webctrl id='log' />") + '<ui:GetValue.Value><OutArgument x:TypeArguments="x:String">[t]</OutArgument></ui:GetValue.Value></ui:GetValue><ui:AppendLine FileName=' + quoteattr(OUT) + ' Text="[&quot;LOG &quot; + t]" />'))
base = open("gen3.py").read()
head = base[base.index("xaml = f'''"):]
xaml_tpl = head[len("xaml = f'''"):head.index("'''\nopen(")]
xaml = eval("f'''" + xaml_tpl + "'''", {"sys": sys, "body": body, "quoteattr": quoteattr, "OUT": OUT})
open(sys.argv[1], "w", encoding="utf-8").write(xaml)
