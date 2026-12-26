import sys
from xml.sax.saxutils import quoteattr
exec(open("gen4.py").read().split("types = [")[0])
keys = open("keys6.txt").read().split()
body = []
for i, k in enumerate(keys):
    body.append(guard(f"key-{k}", f'<ui:TypeInto Activate="True" Text={quoteattr("[" + chr(34) + "[k(" + k + ")]" + chr(34) + "]")}>' + target("TypeInto", f"<webctrl id='q{i}' tag='INPUT' />") + '</ui:TypeInto>'))
body.append(guard("z1", f'<ui:TypeInto Activate="True" Text={quoteattr("[" + chr(34) + "a]b[[c" + chr(34) + "]")}>' + target("TypeInto", "<webctrl id='z1' tag='INPUT' />") + '</ui:TypeInto>'))
body.append(guard("z2-percent", '<ui:TypeInto Activate="True" Text="%[k(end)]q">' + target("TypeInto", "<webctrl id='z2' tag='INPUT' />") + '</ui:TypeInto>'))
for label, raw in [("pct-bracket", "%[abc]"), ("pct-pct", "%%x"), ("pct-tail", "50%"), ("pct-mid", "a%[b"), ("pct-only", "%x")]:
    body.append(guard(label, f'<ui:AppendLine FileName={quoteattr(OUT)} Text={quoteattr(raw)} />'))
body.append(guard("blur", '<ui:Click>' + target("Click", "<webctrl id='log' />") + '</ui:Click>'))
body.append(guard("log", '<ui:GetValue>' + target("GetValue", "<webctrl id='log' />") + '<ui:GetValue.Value><OutArgument x:TypeArguments="x:String">[t]</OutArgument></ui:GetValue.Value></ui:GetValue><ui:AppendLine FileName=' + quoteattr(OUT) + ' Text="[&quot;LOG &quot; + t]" />'))
base = open("gen3.py").read()
head = base[base.index("xaml = f'''"):]
xaml_tpl = head[len("xaml = f'''"):head.index("'''\nopen(")]
xaml = eval("f'''" + xaml_tpl + "'''", {"sys": sys, "body": body, "quoteattr": quoteattr, "OUT": OUT})
open(sys.argv[1], "w", encoding="utf-8").write(xaml)
