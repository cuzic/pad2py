import sys
from xml.sax.saxutils import quoteattr
exec(open("gen4.py").read().split("types = [")[0])
Q = chr(34)
body = []; vars_ = []
T = "<extract-table get_columns_name='1' get_empty_columns='1' columns_name_source='Longest' />"
def esc(expr):
    return expr + ".Replace(vbCr, " + Q + "\\r" + Q + ").Replace(vbLf, " + Q + "\\n" + Q + ")"
def say(text_expr):
    return f'<ui:AppendLine FileName={quoteattr(OUT)} Text={quoteattr("[" + text_expr + "]")} />'
def now(var="st"):
    return f'<Assign><Assign.To><OutArgument x:TypeArguments="s:DateTime">[{var}]</OutArgument></Assign.To><Assign.Value><InArgument x:TypeArguments="s:DateTime">[DateTime.Now]</InArgument></Assign.Value></Assign>'
def report(label, var):
    return (f'<If Condition="[{var} Is Nothing]"><If.Then>' + say(Q + "DT " + label + " NOTHING ms=" + Q + " + CInt((DateTime.Now - st).TotalMilliseconds).ToString") + '</If.Then><If.Else><Sequence>'
        + f'<ui:OutputDataTable DataTable="[{var}]" Text="[t]" />'
        + say(Q + "DT " + label + " ms=" + Q + " + CInt((DateTime.Now - st).TotalMilliseconds).ToString + " + Q + " rows=" + Q + " + " + var + ".Rows.Count.ToString + " + Q + " text=[" + Q + " + " + esc("t") + " + " + Q + "]" + Q)
        + '</Sequence></If.Else></If>')
def extract(label, sel, var, maxn="100", coe=None, nl=None, delay=None, rep=True, timeout=3000):
    if var not in vars_: vars_.append(var)
    attrs = f'DataTable="[{var}]" ExtractMetadata={quoteattr(T)} MaxNumberOfResults="{maxn}"'
    attrs += f' DelayBetweenPagesMS="{delay}"' if delay else ' DelayBetweenPagesMS="{x:Null}"'
    attrs += f' NextLinkSelector={quoteattr(nl)}' if nl else ' NextLinkSelector="{x:Null}"'
    if coe: attrs += f' ContinueOnError="{coe}"'
    tgt = f'<ui:ExtractData.Target><ui:Target Selector={quoteattr(sel)}><ui:Target.TimeoutMS><InArgument x:TypeArguments="x:Int32">[{timeout}]</InArgument></ui:Target.TimeoutMS></ui:Target></ui:ExtractData.Target>'
    inner = now() + f'<ui:ExtractData {attrs}>' + tgt + '</ui:ExtractData>'
    if rep: inner += report(label, var)
    body.append(guard(label, inner))
def nav(url):
    body.append(guard("nav-" + url, f'<ui:NavigateTo Url="http://127.0.0.1:8765/{url}" />'))
def label(tag):
    body.append(guard("label-" + tag, '<ui:GetValue>' + target("GetValue", "<webctrl id='label' />") + '<ui:GetValue.Value><OutArgument x:TypeArguments="x:String">[t]</OutArgument></ui:GetValue.Value></ui:GetValue>' + say(Q + "LABEL " + tag + " " + Q + " + t")))
GOOD = "<webctrl id='t' tag='TABLE' />"
def ms(label):
    body.append(say(Q + "MS " + label + " " + Q + " + CInt((DateTime.Now - st).TotalMilliseconds).ToString"))
extract("coe-nav", GOOD, "d_a", coe="True", nl="<webctrl id='next' tag='A' />"); ms("coe-nav")
label("after-coe-nav")
nav("p17j.html")
extract("js-max4", GOOD, "d_e", maxn="4", nl="<webctrl id='jsnext' tag='A' />"); ms("js-max4")
nav("p17j.html")
extract("coe-js", GOOD, "d_b", coe="True", nl="<webctrl id='jsnext' tag='A' />"); ms("coe-js")
nav("p17j.html")
extract("js-err", GOOD, "d_c", nl="<webctrl id='jsnext' tag='A' />"); ms("js-err")
nav("p17j.html")
extract("js-err-t10", GOOD, "d_d", nl="<webctrl id='jsnext' tag='A' />", timeout=10000); ms("js-err-t10")
nav("p17a.html")
extract("nav-max0", GOOD, "d_f", maxn="0", coe="True", nl="<webctrl id='next' tag='A' />"); ms("nav-max0")
base = open("gen3.py").read()
head = base[base.index("xaml = f'''"):]
xaml_tpl = head[len("xaml = f'''"):head.index("'''\nopen(")]
decl = "".join(f'<Variable x:TypeArguments="sd:DataTable" Name="{v}" xmlns:sd="clr-namespace:System.Data;assembly=System.Data.Common" />' for v in vars_)
decl += '<Variable x:TypeArguments="s:DateTime" Name="st" />'
xaml_tpl = xaml_tpl.replace('<Variable x:TypeArguments="x:Object" Name="o" />', '<Variable x:TypeArguments="x:Object" Name="o" />' + decl)
xaml = eval("f'''" + xaml_tpl + "'''", {"sys": sys, "body": body, "quoteattr": quoteattr, "OUT": OUT})
open(sys.argv[1], "w", encoding="utf-8").write(xaml)
