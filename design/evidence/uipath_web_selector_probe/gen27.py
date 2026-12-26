import sys
from xml.sax.saxutils import quoteattr
exec(open("gen4.py").read().split("types = [")[0])
Q = chr(34)
body = []
def exists(label, sel_expr, var_decl):
    # sel_expr: VB expression for the Selector (without brackets)
    tgt = f'<ui:UiElementExists.Target><ui:Target Selector={quoteattr("[" + sel_expr + "]")}><ui:Target.TimeoutMS><InArgument x:TypeArguments="x:Int32">[2000]</InArgument></ui:Target.TimeoutMS></ui:Target></ui:UiElementExists.Target>'
    inner = var_decl + f'<ui:UiElementExists Exists="[b]">{tgt}</ui:UiElementExists>' + f'<ui:AppendLine FileName={quoteattr(OUT)} Text={quoteattr("[" + Q + "EX " + label + " " + Q + " + b.ToString]")} />'
    body.append(guard(label, inner))
def setv(value_expr, typ="x:String", name="v"):
    return f'<Assign><Assign.To><OutArgument x:TypeArguments="{typ}">[{name}]</OutArgument></Assign.To><Assign.Value><InArgument x:TypeArguments="{typ}">[{value_expr}]</InArgument></Assign.Value></Assign>'
def fmt(template, arg="v"):
    return f'String.Format({Q}{template}{Q}, {arg})'
S = lambda s: Q + s + Q
# 1: padded aaname via String.Format (exact whitespace)
exists("fmt-pad", fmt("<webctrl aaname='      {0}        ' tag='DIV' />"), setv(S("INV123")))
# 2: no padding -> exact match fails?
exists("fmt-nopad", fmt("<webctrl aaname='{0}' tag='DIV' />"), setv(S("INV123")))
# 3: value with wildcard char
exists("fmt-wild", fmt("<webctrl aaname='      {0}        ' tag='DIV' />"), setv(S("INV*")))
exists("fmt-wild2", fmt("<webctrl aaname='{0}' id='lit' />"), setv(S("INV*")))
# 4: concatenation, button aaname
exists("cat-btn", S("<webctrl aaname='") + " + v + " + S("' tag='BUTTON' />"), setv(S("@alice")))
exists("cat-btn-no", S("<webctrl aaname='") + " + v + " + S("' tag='BUTTON' />"), setv(S("@bob")))
# 5: table cell with tableCol/tableRow/idx like the corpus
exists("fmt-cell", fmt("<webctrl aaname='     {0}     ' tableCol='2' tableRow='1' idx='1' />"), setv(S("VIN9")))
exists("fmt-cell-row2", fmt("<webctrl aaname='     {0}     ' tableCol='2' tableRow='1' idx='1' />"), setv(S("VIN8")))
# 6: integer argument
exists("fmt-int", fmt("<webctrl aaname='{0}' id='n1' />", "n"), setv("123", "x:Int32", "n"))
# 7: full selector with wildcard title and dynamic id
exists("fmt-full", fmt("<html app='msedge.exe' title='p*' /><webctrl id='{0}' />"), setv(S("b1")))
# 8: value with apostrophe (XML attr break)
exists("fmt-apos", fmt("<webctrl aaname='{0}' tag='BUTTON' />"), setv(S("@al'ice")))
base = open("gen3.py").read()
head = base[base.index("xaml = f'''"):]
xaml_tpl = head[len("xaml = f'''"):head.index("'''\nopen(")]
decl = '<Variable x:TypeArguments="x:Boolean" Name="b" /><Variable x:TypeArguments="x:String" Name="v" /><Variable x:TypeArguments="x:Int32" Name="n" />'
xaml_tpl = xaml_tpl.replace('<Variable x:TypeArguments="x:Object" Name="o" />', '<Variable x:TypeArguments="x:Object" Name="o" />' + decl)
xaml = eval("f'''" + xaml_tpl + "'''", {"sys": sys, "body": body, "quoteattr": quoteattr, "OUT": OUT})
open(sys.argv[1], "w", encoding="utf-8").write(xaml)
