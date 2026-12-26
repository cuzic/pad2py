import sys
from xml.sax.saxutils import quoteattr
exec(open("gen4.py").read().split("types = [")[0])
Q = chr(34)
body = []
def tgt(act, sel_expr):
    return f'<ui:{act}.Target><ui:Target Selector={quoteattr("[" + sel_expr + "]")}><ui:Target.TimeoutMS><InArgument x:TypeArguments="x:Int32">[2000]</InArgument></ui:Target.TimeoutMS></ui:Target></ui:{act}.Target>'
def exists(label, sel_expr, pre):
    inner = pre + f'<ui:UiElementExists Exists="[b]">{tgt("UiElementExists", sel_expr)}</ui:UiElementExists>' + f'<ui:AppendLine FileName={quoteattr(OUT)} Text={quoteattr("[" + Q + "EX " + label + " " + Q + " + b.ToString]")} />'
    body.append(guard(label, inner))
def text(label, sel_expr, pre):
    inner = pre + f'<ui:GetValue>{tgt("GetValue", sel_expr)}<ui:GetValue.Value><OutArgument x:TypeArguments="x:String">[t]</OutArgument></ui:GetValue.Value></ui:GetValue>' + f'<ui:AppendLine FileName={quoteattr(OUT)} Text={quoteattr("[" + Q + "TX " + label + " [" + Q + " + t + " + Q + "]" + Q + "]")} />'
    body.append(guard(label, inner))
def setv(value_expr, typ="x:String", name="v"):
    return f'<Assign><Assign.To><OutArgument x:TypeArguments="{typ}">[{name}]</OutArgument></Assign.To><Assign.Value><InArgument x:TypeArguments="{typ}">[{value_expr}]</InArgument></Assign.Value></Assign>'
S = lambda s: Q + s + Q
ROW = S("<webctrl id='t' tag='TABLE' /><webctrl tableRow='{0}' tag='TD' tableCol='1' />")
# Selectors.xaml の形: String.Format に Int32
for n in ("2", "3", "0", "-1", "9"):
    text(f"row-int-{n}", f"String.Format({ROW}, n)", setv(n, "x:Int32", "n"))
exists("row-int-0-ex", f"String.Format({ROW}, n)", setv("0", "x:Int32", "n"))
text("row-str-2", S("<webctrl id='t' tag='TABLE' /><webctrl tableRow='") + " + v + " + S("' tag='TD' tableCol='1' />"), setv(S("2")))
text("row-str-02", S("<webctrl id='t' tag='TABLE' /><webctrl tableRow='") + " + v + " + S("' tag='TD' tableCol='1' />"), setv(S("02")))
# allenlooplee の形: title に 変数 + "*"
TITLE = lambda: S("<html app='msedge.exe' title='") + " + v + " + S("*' /><webctrl id='d1' />")
text("title-p29", TITLE(), setv(S("p29")))
exists("title-p29-ex", TITLE(), setv(S("p29")))
exists("title-P29-ex", TITLE(), setv(S("P29")))
exists("title-zz-ex", TITLE(), setv(S("zz")))
exists("title-empty-ex", TITLE(), setv(S("")))
base = open("gen3.py").read()
head = base[base.index("xaml = f'''"):]
xaml_tpl = head[len("xaml = f'''"):head.index("'''\nopen(")]
decl = '<Variable x:TypeArguments="x:Boolean" Name="b" /><Variable x:TypeArguments="x:String" Name="v" /><Variable x:TypeArguments="x:Int32" Name="n" />'
xaml_tpl = xaml_tpl.replace('<Variable x:TypeArguments="x:Object" Name="o" />', '<Variable x:TypeArguments="x:Object" Name="o" />' + decl)
xaml = eval("f'''" + xaml_tpl + "'''", {"sys": sys, "body": body, "quoteattr": quoteattr, "OUT": OUT})
open(sys.argv[1], "w", encoding="utf-8").write(xaml)
