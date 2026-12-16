import sys
from xml.sax.saxutils import quoteattr
exec(open("gen4.py").read().split("types = [")[0])
Q = chr(34)
body = []; vars_ = []
def esc(expr):
    return expr + ".Replace(vbCr, " + Q + "\\r" + Q + ").Replace(vbLf, " + Q + "\\n" + Q + ").Replace(ChrW(160), " + Q + "~" + Q + ")"
def extract(label, sel, meta, maxn="100", var=None, report=True, nl=None, coe=False):
    var = var or "d_" + label.replace("-", "_")
    if var not in vars_: vars_.append(var)
    attrs = f'DataTable="[{var}]" ExtractMetadata={quoteattr(meta)} MaxNumberOfResults="{maxn}" DelayBetweenPagesMS="{{x:Null}}"'
    attrs += f' NextLinkSelector={quoteattr(nl)} SimulateClick="True"' if nl else ' NextLinkSelector="{x:Null}"'
    if coe: attrs += ' ContinueOnError="True"'
    inner = f'<ui:ExtractData {attrs}>' + target("ExtractData", sel) + '</ui:ExtractData>'
    if report:
        inner += (f'<ui:OutputDataTable DataTable="[{var}]" Text="[t]" />'
        + f'<ui:AppendLine FileName={quoteattr(OUT)} Text={quoteattr("[" + Q + "DT " + label + " rows=" + Q + " + " + var + ".Rows.Count.ToString + " + Q + " text=[" + Q + " + " + esc("t") + " + " + Q + "]" + Q + "]")} />')
    body.append(guard(label, inner))
def col(name, chain, attr="text", extra=""):
    return f"<column exact='1' name='{name}' attr='{attr}'{extra}>{chain}</column>"
W = lambda **kw: "<webctrl " + " ".join(f"{k.rstrip('_')}='{v}'" for k, v in kw.items()) + "/>"
R = lambda i: f"<webctrl id='{i}' tag='DIV' />"
I1 = W(tag="i", idx="1")
extract("class-a", R("r5"), "<extract>" + col("C", W(tag="div", class_="a") + I1) + "</extract>")
extract("class-ab", R("r5"), "<extract>" + col("C", W(tag="div", class_="a b") + I1) + "</extract>")
extract("class-ab-space", R("r5"), "<extract>" + col("C", W(tag="div", class_="a b ") + I1) + "</extract>")
extract("class-star", R("r5"), "<extract>" + col("C", W(tag="div", class_="a*") + I1) + "</extract>")
extract("text", R("r6"), "<extract>" + col("T", W(tag="div", class_="it")) + "</extract>")
extract("fulltext", R("r6"), "<extract>" + col("T", W(tag="div", class_="it"), attr="fulltext") + "</extract>")
extract("span-text", R("r6"), "<extract>" + col("T", W(tag="div", class_="it") + W(tag="span", idx="1")) + "</extract>")
extract("span-full", R("r6"), "<extract>" + col("T", W(tag="div", class_="it") + W(tag="span", idx="1"), attr="fulltext") + "</extract>")
extract("two-repeats", R("r7"), "<extract>" + col("S", W(tag="ul") + W(tag="li") + W(tag="span", idx="1")) + "</extract>")
extract("row-deeper", R("r7"), "<extract><row exact='1'>" + W(tag="ul", idx="1") + W(tag="li") + W(tag="span", idx="1") + "</row>" + col("S", W(tag="ul", idx="1") + W(tag="li") + W(tag="span", idx="1")) + "</extract>")
extract("row-mismatch", R("r7"), "<extract><row exact='1'>" + W(tag="ul", idx="2") + W(tag="li") + "</row>" + col("S", W(tag="ul", idx="1") + W(tag="li") + W(tag="span", idx="1")) + "</extract>")
TL = "<extract>" + col("Name", W(tag="tbody", idx="1") + W(tag="tr") + W(tag="td", idx="1")) + col("Val", W(tag="tbody", idx="1") + W(tag="tr") + W(tag="td", idx="2")) + "</extract>"
extract("list-merge-a", "<webctrl id='t' tag='TABLE' />", TL, var="d_m", report=False)
extract("list-merge-b", R("r7"), "<extract>" + col("Name", W(tag="ul") + W(tag="li", idx="1") + W(tag="span", idx="1")) + col("Extra", W(tag="ul") + W(tag="li", idx="2")) + "</extract>", var="d_m", maxn="3")
extract("list-nl", "<webctrl id='t' tag='TABLE' />", TL, nl="<webctrl id='next' tag='A' />", coe=True)
base = open("gen3.py").read()
head = base[base.index("xaml = f'''"):]
xaml_tpl = head[len("xaml = f'''"):head.index("'''\nopen(")]
decl = "".join(f'<Variable x:TypeArguments="sd:DataTable" Name="{v}" xmlns:sd="clr-namespace:System.Data;assembly=System.Data.Common" />' for v in vars_)
xaml_tpl = xaml_tpl.replace('<Variable x:TypeArguments="x:Object" Name="o" />', '<Variable x:TypeArguments="x:Object" Name="o" />' + decl)
xaml = eval("f'''" + xaml_tpl + "'''", {"sys": sys, "body": body, "quoteattr": quoteattr, "OUT": OUT})
open(sys.argv[1], "w", encoding="utf-8").write(xaml)
