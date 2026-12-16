import sys
from xml.sax.saxutils import quoteattr
OUT = r"C:\pad2py-verify\out.txt"
def target(act, sel):
    return f'<ui:{act}.Target><ui:Target Selector={quoteattr(sel)}><ui:Target.TimeoutMS><InArgument x:TypeArguments="x:Int32">[3000]</InArgument></ui:Target.TimeoutMS></ui:Target></ui:{act}.Target>'
def guard(label, inner):
    return f'''
<TryCatch><TryCatch.Try><Sequence>{inner}<ui:AppendLine FileName={quoteattr(OUT)} Text={quoteattr(chr(91)+chr(34)+label+"|OK"+chr(34)+chr(93))} /></Sequence></TryCatch.Try><TryCatch.Catches><Catch x:TypeArguments="s:Exception"><ActivityAction x:TypeArguments="s:Exception"><ActivityAction.Argument><DelegateInArgument x:TypeArguments="s:Exception" Name="ex" /></ActivityAction.Argument>
<ui:AppendLine FileName={quoteattr(OUT)} Text={quoteattr('["' + label + '|ERR|" + ex.GetType().Name + ": " + ex.Message.Replace(vbCr, " ").Replace(vbLf, " ")]')} />
</ActivityAction></Catch></TryCatch.Catches></TryCatch>'''
types = [
 ("i1", "ab[k(enter)]cd"), ("i2", "x[d(shift)]y[u(shift)]z"), ("i3", "[k(back)][k(back)]"),
 ("i4", "a[k(tab)]b"), ("i6", "[d(ctrl)]a[u(ctrl)]X"), ("i7", "a[b]c"), ("i8", "[k(nosuchkey)]"),
 ("i9", "[K(ENTER)]q"), ("i10", "zz"), ("i12", "[k(down)][k(del)][k(f8)][k(pgdn)]e"),
]
body = []
for i, text in types:
    body.append(guard(f"type-{i}", f'<ui:TypeInto Activate="True" Text={quoteattr("[" + chr(34) + text.replace(chr(34), chr(34)*2) + chr(34) + "]")}>{target("TypeInto", f"<webctrl id={chr(39)}{i}{chr(39)} tag={chr(39)}INPUT{chr(39)} />")}</ui:TypeInto>'))
body.append(guard("type-i11-empty", '<ui:TypeInto Activate="True" EmptyField="True" Text="new">' + target("TypeInto", "<webctrl id='i11' tag='INPUT' />") + '</ui:TypeInto>'))
clicks = [("c-tl-10-5", "TopLeft", "10", "5"), ("c-center", "Center", None, None), ("c-center-10-0", "Center", "10", "0"),
          ("c-br-m5-m5", "BottomRight", "-5", "-5"), ("c-tl-0-0", "TopLeft", "0", "0"), ("c-tr-0-0", "TopRight", "0", "0"), ("c-bl-0-0", "BottomLeft", "0", "0")]
for label, pos, x, y in clicks:
    off = "".join(f' Offset{k}="{v}"' for k, v in (("X", x), ("Y", y)) if v is not None)
    body.append(guard(label, f'<ui:Click ClickType="CLICK_SINGLE" MouseButton="BTN_LEFT"><ui:Click.CursorPosition><ui:CursorPosition Position="{pos}"{off} /></ui:Click.CursorPosition>{target("Click", "<webctrl id=" + chr(39) + "box" + chr(39) + " />")}</ui:Click>'))
body.append(guard("log", f'<ui:GetValue>{target("GetValue", "<webctrl id=" + chr(39) + "log" + chr(39) + " />")}<ui:GetValue.Value><OutArgument x:TypeArguments="x:String">[t]</OutArgument></ui:GetValue.Value></ui:GetValue><ui:AppendLine FileName={quoteattr(OUT)} Text="[&quot;LOG &quot; + t]" />'))
for i in ["i1","i2","i3","i4","i5","i6","i7","i8","i9","i10","i11","i12"]:
    body.append(guard(f"val-{i}", f'<ui:GetAttribute Attribute="value">{target("GetAttribute", "<webctrl id=" + chr(39) + i + chr(39) + " />")}<ui:GetAttribute.Result><OutArgument x:TypeArguments="x:Object">[o]</OutArgument></ui:GetAttribute.Result></ui:GetAttribute><ui:AppendLine FileName={quoteattr(OUT)} Text={quoteattr(chr(91)+chr(34)+"VAL "+i+"=["+chr(34)+" + If(o Is Nothing, "+chr(34)+"<null>"+chr(34)+", o.ToString) + "+chr(34)+"]"+chr(34)+chr(93))} />'))
base = open("gen3.py").read()
head = base[base.index("xaml = f'''"):]
xaml_tpl = head[len("xaml = f'''"):head.index("'''\nopen(")]
xaml = eval("f'''" + xaml_tpl + "'''", {"sys": sys, "body": body, "quoteattr": quoteattr, "OUT": OUT})
open(sys.argv[1], "w", encoding="utf-8").write(xaml)
