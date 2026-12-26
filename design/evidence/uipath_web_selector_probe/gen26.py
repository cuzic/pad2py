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
    attrs += f' DelayBetweenPagesMS="{delay}"' if delay is not None else ' DelayBetweenPagesMS="{x:Null}"'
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
def tgt(sel, timeout):
    t = f'<ui:Target.TimeoutMS><InArgument x:TypeArguments="x:Int32">[{timeout}]</InArgument></ui:Target.TimeoutMS>' if timeout else ''
    return f'<ui:WaitUiElementAppear.Target><ui:Target Selector={quoteattr(sel)}>{t}</ui:Target></ui:WaitUiElementAppear.Target>'
def find(label, el, vis="False", act="False", timeout=3000, coe=None, navfirst=False):
    if navfirst: nav("p24.html")
    c = f' ContinueOnError="{coe}"' if coe else ''
    inner = now() + f'<ui:WaitUiElementAppear FoundElement="{{x:Null}}" WaitVisible="{vis}" WaitActive="{act}"{c}>' + tgt(f"<webctrl id='{el}' />", timeout) + '</ui:WaitUiElementAppear>'
    inner += say(Q + "FIND " + label + " ms=" + Q + " + CInt((DateTime.Now - st).TotalMilliseconds).ToString")
    body.append(guard(label, inner))
GOOD = "<webctrl id='t' tag='TABLE' />"
def logline(tag):
    body.append(guard("log-" + tag, '<ui:GetValue>' + target("GetValue", "<webctrl id='log' />") + '<ui:GetValue.Value><OutArgument x:TypeArguments="x:String">[t]</OutArgument></ui:GetValue.Value></ui:GetValue>' + say(Q + "LOG " + tag + " " + Q + " + t")))
def find_raw(label, el, attrs):
    inner = now() + f'<ui:WaitUiElementAppear FoundElement="{{x:Null}}"{attrs}>' + tgt(f"<webctrl id='{el}' />", 3000) + '</ui:WaitUiElementAppear>'
    inner += say(Q + "FIND " + label + " ms=" + Q + " + CInt((DateTime.Now - st).TotalMilliseconds).ToString")
    body.append(guard(label, inner))
nav("p24.html")
find_raw("null-hid", "hid", ' WaitVisible="{x:Null}" WaitActive="{x:Null}"')
find_raw("absent-hid", "hid", '')
find_raw("null-now", "now", ' WaitVisible="{x:Null}" WaitActive="{x:Null}"')
for m, delay in (("imm", 0), ("imm", None)):
    tag = f"{m}-{delay}"
    nav(f"p25.html?m={m}")
    body.append(guard("t0-" + tag, say(Q + "T0 " + tag + " " + Q + " + DateTimeOffset.UtcNow.ToUnixTimeMilliseconds.ToString")))
    extract(tag, GOOD, "d_" + tag.replace("-", "_"), coe="True", nl="<webctrl id='next' tag='A' />", delay=delay)
    logline(tag)
base = open("gen3.py").read()
head = base[base.index("xaml = f'''"):]
xaml_tpl = head[len("xaml = f'''"):head.index("'''\nopen(")]
decl = "".join(f'<Variable x:TypeArguments="sd:DataTable" Name="{v}" xmlns:sd="clr-namespace:System.Data;assembly=System.Data.Common" />' for v in vars_)
decl += '<Variable x:TypeArguments="s:DateTime" Name="st" />'
xaml_tpl = xaml_tpl.replace('<Variable x:TypeArguments="x:Object" Name="o" />', '<Variable x:TypeArguments="x:Object" Name="o" />' + decl)
xaml = eval("f'''" + xaml_tpl + "'''", {"sys": sys, "body": body, "quoteattr": quoteattr, "OUT": OUT})
open(sys.argv[1], "w", encoding="utf-8").write(xaml)
