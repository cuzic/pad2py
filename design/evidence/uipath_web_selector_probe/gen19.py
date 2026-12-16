import sys
from xml.sax.saxutils import quoteattr
exec(open("gen4.py").read().split("types = [")[0])
Q = chr(34)
body = []; vars_ = []
def esc(expr):
    return expr + ".Replace(vbCr, " + Q + "\\r" + Q + ").Replace(vbLf, " + Q + "\\n" + Q + ")"
def extract(label, sel, meta, maxn="100"):
    var = "d_" + label.replace("-", "_")
    vars_.append(var)
    inner = (f'<ui:ExtractData DataTable="[{var}]" ExtractMetadata={quoteattr(meta)} MaxNumberOfResults="{maxn}" DelayBetweenPagesMS="{{x:Null}}" NextLinkSelector="{{x:Null}}">'
        + target("ExtractData", sel) + '</ui:ExtractData>'
        + f'<ui:OutputDataTable DataTable="[{var}]" Text="[t]" />'
        + f'<ui:AppendLine FileName={quoteattr(OUT)} Text={quoteattr("[" + Q + "DT " + label + " rows=" + Q + " + " + var + ".Rows.Count.ToString + " + Q + " text=[" + Q + " + " + esc("t") + " + " + Q + "]" + Q + "]")} />')
    body.append(guard(label, inner))
def col(name, chain, attr="text", extra=""):
    return f"<column exact='1' name='{name}' attr='{attr}'{extra}>{chain}</column>"
W = lambda **kw: "<webctrl " + " ".join(f"{k.rstrip('_')}='{v}'" for k, v in kw.items()) + "/>"
R1 = "<webctrl id='r1' tag='DIV' />"; R2 = "<webctrl id='r2' tag='DIV' />"; R3 = "<webctrl id='r3' tag='DIV' />"; R4 = "<webctrl id='r4' tag='DIV' />"
# r1: is the repeat node a descendant or a child? is the idx step a child or a descendant?
extract("r1-b1", R1, "<extract>" + col("B", W(tag="div", class_="it") + W(tag="b", idx="1")) + "</extract>")
extract("r1-b2", R1, "<extract>" + col("B", W(tag="div", class_="it") + W(tag="b", idx="2")) + "</extract>")
extract("r1-self", R1, "<extract>" + col("B", W(tag="div", class_="it")) + "</extract>")
extract("r1-anydiv", R1, "<extract>" + col("B", W(tag="div")) + "</extract>")
# r2: prefix with idx then repeat
extract("r2-div2-p", R2, "<extract>" + col("P", W(tag="div", idx="2") + W(tag="p")) + "</extract>")
extract("r2-div-p1", R2, "<extract>" + col("P", W(tag="div") + W(tag="p", idx="1")) + "</extract>")
extract("r2-div-p2", R2, "<extract>" + col("P", W(tag="div") + W(tag="p", idx="2")) + "</extract>")
# r3: repeat in the middle
extract("r3-ul1-li", R3, "<extract>" + col("S", W(tag="ul", class_="L", idx="1") + W(tag="li") + W(tag="span", idx="1")) + "</extract>")
extract("r3-ul-li1", R3, "<extract>" + col("S", W(tag="ul", class_="L") + W(tag="li", idx="1") + W(tag="span", idx="1")) + "</extract>")
# r4: rows by the first column, by a row element, two columns, name2/attr2, nested repeat
C1 = col("T", W(tag="div", class_="card") + W(tag="a", class_="t", idx="1"), extra=" name2='U' attr2='href'")
C2 = col("P", W(tag="div", class_="card") + W(tag="span", class_="p", idx="1"))
extract("r4-tp", R4, "<extract>" + C1 + C2 + "</extract>")
extract("r4-pt", R4, "<extract>" + C2 + C1 + "</extract>")
extract("r4-row", R4, "<extract><row exact='1'>" + W(tag="div", class_="card") + "</row>" + C1 + C2 + "</extract>")
extract("r4-max2", R4, "<extract>" + C1 + C2 + "</extract>", "2")
extract("r4-fulltext", R4, "<extract>" + col("T", W(tag="div", class_="card") + W(tag="a", class_="t", idx="1"), attr="fulltext") + "</extract>")
extract("r4-href", R4, "<extract>" + col("U", W(tag="div", class_="card") + W(tag="a", class_="t", idx="1"), attr="href") + "</extract>")
base = open("gen3.py").read()
head = base[base.index("xaml = f'''"):]
xaml_tpl = head[len("xaml = f'''"):head.index("'''\nopen(")]
decl = "".join(f'<Variable x:TypeArguments="sd:DataTable" Name="{v}" xmlns:sd="clr-namespace:System.Data;assembly=System.Data.Common" />' for v in vars_)
xaml_tpl = xaml_tpl.replace('<Variable x:TypeArguments="x:Object" Name="o" />', '<Variable x:TypeArguments="x:Object" Name="o" />' + decl)
xaml = eval("f'''" + xaml_tpl + "'''", {"sys": sys, "body": body, "quoteattr": quoteattr, "OUT": OUT})
open(sys.argv[1], "w", encoding="utf-8").write(xaml)
