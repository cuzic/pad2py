import sys
from xml.sax.saxutils import quoteattr
exec(open("gen4.py").read().split("types = [")[0])
Q = chr(34)
body = []; vars_ = []
def esc(expr):
    return expr + ".Replace(vbCr, " + Q + "\\r" + Q + ").Replace(vbLf, " + Q + "\\n" + Q + ").Replace(vbTab, " + Q + "\\t" + Q + ").Replace(ChrW(160), " + Q + "~" + Q + ")"
def extract(label, sel, meta, maxn="100", var=None, report=True):
    var = var or "d_" + label.replace("-", "_")
    if var not in vars_: vars_.append(var)
    inner = (f'<ui:ExtractData DataTable="[{var}]" ExtractMetadata={quoteattr(meta)} MaxNumberOfResults="{maxn}" DelayBetweenPagesMS="{{x:Null}}" NextLinkSelector="{{x:Null}}">'
        + target("ExtractData", sel) + '</ui:ExtractData>')
    if report:
        inner += (f'<ui:OutputDataTable DataTable="[{var}]" Text="[t]" />'
            + f'<ui:AppendLine FileName={quoteattr(OUT)} Text={quoteattr("[" + Q + "DT " + label + " cols=" + Q + " + " + var + ".Columns.Count.ToString + " + Q + " rows=" + Q + " + " + var + ".Rows.Count.ToString + " + Q + " text=[" + Q + " + " + esc("t") + " + " + Q + "]" + Q + "]")} />')
    body.append(guard(label, inner))
T = "<extract-table get_columns_name='1' get_empty_columns='1' columns_name_source='Longest' />"
for tid in ["t1", "t4", "t5", "t6", "t7", "t8", "t9", "t10", "t11", "t3"]:
    extract(tid, f"<webctrl id='{tid}' tag='TABLE' />", T)
extract("t1-max2", "<webctrl id='t1' tag='TABLE' />", T, "2")
extract("t4-noempty", "<webctrl id='t4' tag='TABLE' />", "<extract-table get_columns_name='1' get_empty_columns='0' columns_name_source='Longest' />")
extract("t1-nonames", "<webctrl id='t1' tag='TABLE' />", "<extract-table get_columns_name='0' get_empty_columns='1' columns_name_source='Longest' />")
extract("t10-nosource", "<webctrl id='t10' tag='TABLE' />", "<extract-table get_columns_name='1' get_empty_columns='1' />")
extract("t1-cols", "<webctrl id='t1' tag='TABLE' />", "<extract-table get_columns_name='1' get_empty_columns='1' columns_name_source='Longest'><column name='C0' attr='text' /><column name='C1' attr='fulltext' name2='C1 Url' attr2='href' /></extract-table>")
extract("merge-a", "<webctrl id='t9' tag='TABLE' />", T, var="d_merge", report=False)
extract("merge-b", "<webctrl id='t1' tag='TABLE' />", T, "3", var="d_merge")
L1 = "<extract><column exact='1' name='Title' attr='text' name2='Url' attr2='href'><webctrl tag='div' class='item'/><webctrl tag='a' class='title' idx='1'/></column><column exact='1' name='Price' attr='text'><webctrl tag='div' class='item'/><webctrl tag='span' class='price' idx='1'/></column></extract>"
extract("list", "<webctrl id='list' tag='DIV' />", L1)
extract("list-full", "<webctrl id='list' tag='DIV' />", L1.replace("attr='text' name2", "attr='fulltext' name2"))
L2 = L1.replace("<extract>", "<extract><row exact='1'><webctrl tag='div' class='item'/></row>")
extract("list-row", "<webctrl id='list' tag='DIV' />", L2)
extract("list-max2", "<webctrl id='list' tag='DIV' />", L1, "2")
L3 = "<extract><column exact='1' name='Price' attr='text'><webctrl tag='div' class='item'/><webctrl tag='span' class='price' idx='1'/></column></extract>"
extract("list-price", "<webctrl id='list' tag='DIV' />", L3)
for i, v in [("s1", "a[[b"), ("s2", "x[1] y")]:
    body.append(guard("secure-" + i, f'<ui:TypeSecureText SecureText={quoteattr("[New System.Net.NetworkCredential(" + Q + Q + ", " + Q + v + Q + ").SecurePassword]")}>' + target("TypeSecureText", f"<webctrl id='{i}' />") + '</ui:TypeSecureText>'))
body.append(guard("log", '<ui:GetValue>' + target("GetValue", "<webctrl id='log' />") + '<ui:GetValue.Value><OutArgument x:TypeArguments="x:String">[t]</OutArgument></ui:GetValue.Value></ui:GetValue>' + f'<ui:AppendLine FileName={quoteattr(OUT)} Text={quoteattr("[" + Q + "LOG " + Q + " + t]")} />'))
base = open("gen3.py").read()
head = base[base.index("xaml = f'''"):]
xaml_tpl = head[len("xaml = f'''"):head.index("'''\nopen(")]
decl = "".join(f'<Variable x:TypeArguments="sd:DataTable" Name="{v}" xmlns:sd="clr-namespace:System.Data;assembly=System.Data.Common" />' for v in vars_)
xaml_tpl = xaml_tpl.replace('<Variable x:TypeArguments="x:Object" Name="o" />', '<Variable x:TypeArguments="x:Object" Name="o" />' + decl)
xaml = eval("f'''" + xaml_tpl + "'''", {"sys": sys, "body": body, "quoteattr": quoteattr, "OUT": OUT})
open(sys.argv[1], "w", encoding="utf-8").write(xaml)
