import sys
from xml.sax.saxutils import quoteattr
exec(open("gen4.py").read().split("types = [")[0])  # OUT, target, guard
body = []
types = [("k1", "[k(alt)][k(up)][k(left)][k(right)][k(home)][k(end)][k(esc)][k(pgup)]"),
         ("k2", "[k(f1)][k(f4)][k(f12)][k(space)][k(ins)][k(num0)][k(lwin)]"),
         ("k3", "a]b[[c"), ("k4", "[k(end)]X"), ("k5", "[d(ctrl)][k(a)][u(ctrl)]")]
for i, text in types:
    body.append(guard(f"type-{i}", f'<ui:TypeInto Activate="True" Text={quoteattr("[" + chr(34) + text + chr(34) + "]")}>' + target("TypeInto", f"<webctrl id='{i}' tag='INPUT' />") + '</ui:TypeInto>'))
body.append(guard("blur", '<ui:Click>' + target("Click", "<webctrl id='g1' />") + '</ui:Click>'))
for i in ["g1","g2","g3","g4","g5","g6","g7","g8"]:
    body.append(guard(f"text-{i}", '<ui:GetValue>' + target("GetValue", f"<webctrl id='{i}' />") + '<ui:GetValue.Value><OutArgument x:TypeArguments="x:String">[t]</OutArgument></ui:GetValue.Value></ui:GetValue>'
        + f'<ui:AppendLine FileName={quoteattr(OUT)} Text={quoteattr(chr(91)+chr(34)+"TEXT "+i+"=["+chr(34)+" + t.Replace(vbCr, "+chr(34)+"\\r"+chr(34)+").Replace(vbLf, "+chr(34)+"\\n"+chr(34)+").Replace(vbTab, "+chr(34)+"\\t"+chr(34)+") + "+chr(34)+"]"+chr(34)+chr(93))} />'))
for i in ["e1","e2","e3","e4","e5","e6","e7","e8","e9","b1","b2","b3","b4","b5","l1","l2","l3","l4","e10","e11"]:
    body.append(guard(f"aaname-{i}", '<ui:GetAttribute Attribute="aaname">' + target("GetAttribute", f"<webctrl id='{i}' />") + '<ui:GetAttribute.Result><OutArgument x:TypeArguments="x:Object">[o]</OutArgument></ui:GetAttribute.Result></ui:GetAttribute>'
        + f'<ui:AppendLine FileName={quoteattr(OUT)} Text={quoteattr(chr(91)+chr(34)+"AANAME "+i+"=["+chr(34)+" + If(o Is Nothing, "+chr(34)+"<null>"+chr(34)+", o.ToString) + "+chr(34)+"]"+chr(34)+chr(93))} />'))
body.append(guard("log", '<ui:GetValue>' + target("GetValue", "<webctrl id='log' />") + '<ui:GetValue.Value><OutArgument x:TypeArguments="x:String">[t]</OutArgument></ui:GetValue.Value></ui:GetValue><ui:AppendLine FileName=' + quoteattr(OUT) + ' Text="[&quot;LOG &quot; + t]" />'))
base = open("gen3.py").read()
head = base[base.index("xaml = f'''"):]
xaml_tpl = head[len("xaml = f'''"):head.index("'''\nopen(")]
xaml = eval("f'''" + xaml_tpl + "'''", {"sys": sys, "body": body, "quoteattr": quoteattr, "OUT": OUT})
open(sys.argv[1], "w", encoding="utf-8").write(xaml)
