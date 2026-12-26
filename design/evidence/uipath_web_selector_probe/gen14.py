import sys
from xml.sax.saxutils import quoteattr
exec(open("gen4.py").read().split("types = [")[0])
Q = chr(34)
body = []
def esc(expr):
    return expr + ".Replace(vbCr, " + Q + "\\r" + Q + ").Replace(vbLf, " + Q + "\\n" + Q + ").Replace(vbTab, " + Q + "\\t" + Q + ").Replace(ChrW(160), " + Q + "~" + Q + ")"
def extract(label, sel, meta, maxn="100"):
    body.append(guard(label, f'<ui:ExtractData DataTable="[dt]" ExtractMetadata={quoteattr(meta)} MaxNumberOfResults="{maxn}" DelayBetweenPagesMS="{{x:Null}}" NextLinkSelector="{{x:Null}}">'
        + target("ExtractData", sel) + '</ui:ExtractData>'
        + '<ui:OutputDataTable DataTable="[dt]" Text="[t]" />'
        + f'<ui:AppendLine FileName={quoteattr(OUT)} Text={quoteattr("[" + Q + "DT " + label + " cols=" + Q + " + dt.Columns.Count.ToString + " + Q + " rows=" + Q + " + dt.Rows.Count.ToString + " + Q + " text=[" + Q + " + " + esc("t") + " + " + Q + "]" + Q + "]")} />'))
T = "<extract-table get_columns_name='1' get_empty_columns='1' columns_name_source='Longest' />"
extract("t1", "<webctrl id='t1' tag='TABLE' />", T)
extract("t1-max2", "<webctrl id='t1' tag='TABLE' />", T, "2")
extract("t1-max0", "<webctrl id='t1' tag='TABLE' />", T, "0")
extract("t1-noempty", "<webctrl id='t1' tag='TABLE' />", "<extract-table get_columns_name='1' get_empty_columns='0' columns_name_source='Longest' />")
extract("t1-nonames", "<webctrl id='t1' tag='TABLE' />", "<extract-table get_columns_name='0' get_empty_columns='1' columns_name_source='Longest' />")
extract("t2", "<webctrl id='t2' tag='TABLE' />", T)
extract("t3", "<webctrl id='t3' tag='TABLE' />", T)
extract("t1-cols", "<webctrl id='t1' tag='TABLE' />", "<extract-table get_columns_name='1' get_empty_columns='1' columns_name_source='Longest'><column name='C0' attr='text' /><column name='C1' attr='text' /></extract-table>")
L1 = "<extract><column exact='1' name='Title' attr='text' name2='Url' attr2='href'><webctrl tag='div' class='item'/><webctrl tag='a' class='title' idx='1'/></column><column exact='1' name='Price' attr='text'><webctrl tag='div' class='item'/><webctrl tag='span' class='price' idx='1'/></column></extract>"
extract("list", "<webctrl id='list' tag='DIV' />", L1)
L2 = "<extract><row exact='1'><webctrl tag='div' class='item'/></row><column exact='1' name='Title' attr='text' name2='Url' attr2='href'><webctrl tag='div' class='item'/><webctrl tag='a' class='title' idx='1'/></column><column exact='1' name='Price' attr='text'><webctrl tag='div' class='item'/><webctrl tag='span' class='price' idx='1'/></column></extract>"
extract("list-row", "<webctrl id='list' tag='DIV' />", L2)
extract("list-max2", "<webctrl id='list' tag='DIV' />", L1, "2")
extract("list-page", "<html app='msedge.exe' />", L1)
base = open("gen3.py").read()
head = base[base.index("xaml = f'''"):]
xaml_tpl = head[len("xaml = f'''"):head.index("'''\nopen(")]
xaml_tpl = xaml_tpl.replace('<Variable x:TypeArguments="x:Object" Name="o" />', '<Variable x:TypeArguments="x:Object" Name="o" /><Variable x:TypeArguments="sd:DataTable" Name="dt" xmlns:sd="clr-namespace:System.Data;assembly=System.Data.Common" />')
xaml = eval("f'''" + xaml_tpl + "'''", {"sys": sys, "body": body, "quoteattr": quoteattr, "OUT": OUT})
open(sys.argv[1], "w", encoding="utf-8").write(xaml)
