import sys
from xml.sax.saxutils import quoteattr
exec(open("gen4.py").read().split("types = [")[0])
Q = chr(34)
AL = r"C:\pad2py-verify\al.txt"
body = []
def esc(expr):
    return expr + ".Replace(vbCr, " + Q + "\\r" + Q + ").Replace(vbLf, " + Q + "\\n" + Q + ").Replace(vbTab, " + Q + "\\t" + Q + ")"
def say(text_expr):
    return f'<ui:AppendLine FileName={quoteattr(OUT)} Text={quoteattr("[" + text_expr + "]")} />'
def assign(var, typ, expr):
    return f'<Assign><Assign.To><OutArgument x:TypeArguments="{typ}">[{var}]</OutArgument></Assign.To><Assign.Value><InArgument x:TypeArguments="{typ}">[{expr}]</InArgument></Assign.Value></Assign>'
EPOCH = "CLng((DateTime.UtcNow - New DateTime(1970, 1, 1)).TotalMilliseconds).ToString"
def start():
    return assign("st", "s:DateTime", "DateTime.Now") + say(Q + "T0 " + Q + " + " + EPOCH)
ELAPSED = "CInt((DateTime.Now - st).TotalMilliseconds).ToString"
def tgt(act, sel, timeout=3000):
    return f'<ui:{act}.Target><ui:Target Selector={quoteattr(sel)}><ui:Target.TimeoutMS><InArgument x:TypeArguments="x:Int32">[{timeout}]</InArgument></ui:Target.TimeoutMS></ui:Target></ui:{act}.Target>'
# 1. Find Element の WaitVisible の境界(知見321 の続き)
for el in ["w0", "w1", "w2", "w3", "w4", "w5", "w6", "w8"]:
    inner = start() + f'<ui:WaitUiElementAppear FoundElement="{{x:Null}}" WaitVisible="True" WaitActive="False">' + tgt("WaitUiElementAppear", f"<webctrl id='{el}' />") + '</ui:WaitUiElementAppear>'
    body.append(guard("v-" + el, inner + say(Q + "FIND v-" + el + " ms=" + Q + " + " + ELAPSED)))
# 2. outerHTML(元の文字列か DOM の直列化か)。綴り outerHtml も 1 つ
for label, attr, el in [("oh-o1", "outerHTML", "o1"), ("oh-o2", "outerHTML", "o2"), ("oh-o3", "outerHTML", "o3"),
                        ("oh-o4", "outerHTML", "o4"), ("oh-o5", "outerHTML", "o5"), ("oh-case-o1", "outerHtml", "o1")]:
    inner = (f'<ui:GetAttribute Attribute="{attr}">' + tgt("GetAttribute", f"<webctrl id='{el}' />")
             + '<ui:GetAttribute.Result><OutArgument x:TypeArguments="x:Object">[o]</OutArgument></ui:GetAttribute.Result></ui:GetAttribute>'
             + say(Q + "SEL " + label + "=[" + Q + " + If(o Is Nothing, " + Q + "<null>" + Q + ", " + esc("o.ToString") + ") + " + Q + "]" + Q))
    body.append(guard(label, inner))
# 3. ContinueOnError: 見つからない要素で、続くか・出力の値・かかった時間
missing = "<webctrl id='nosuch' />"
body.append(guard("coe-gettext", assign("t", "x:String", Q + "before" + Q) + start()
    + '<ui:GetValue ContinueOnError="True">' + tgt("GetValue", missing) + '<ui:GetValue.Value><OutArgument x:TypeArguments="x:String">[t]</OutArgument></ui:GetValue.Value></ui:GetValue>'
    + say(Q + "COE gettext ms=" + Q + " + " + ELAPSED + " + " + Q + " t=[" + Q + " + If(t Is Nothing, " + Q + "<null>" + Q + ", t) + " + Q + "]" + Q)))
body.append(guard("coe-getattr", assign("o", "x:Object", Q + "before" + Q) + start()
    + '<ui:GetAttribute Attribute="innertext" ContinueOnError="True">' + tgt("GetAttribute", missing) + '<ui:GetAttribute.Result><OutArgument x:TypeArguments="x:Object">[o]</OutArgument></ui:GetAttribute.Result></ui:GetAttribute>'
    + say(Q + "COE getattr ms=" + Q + " + " + ELAPSED + " + " + Q + " o=[" + Q + " + If(o Is Nothing, " + Q + "<null>" + Q + ", o.ToString) + " + Q + "]" + Q)))
body.append(guard("coe-click", start() + '<ui:Click ContinueOnError="True">' + tgt("Click", missing) + '</ui:Click>'
    + say(Q + "COE click ms=" + Q + " + " + ELAPSED)))
body.append(guard("coe-type", start() + '<ui:TypeInto ContinueOnError="True" Text="zz">' + tgt("TypeInto", missing) + '</ui:TypeInto>'
    + say(Q + "COE type ms=" + Q + " + " + ELAPSED)))
body.append(guard("coe-false", start() + '<ui:Click ContinueOnError="False">' + tgt("Click", missing) + '</ui:Click>'
    + say(Q + "COE false ms=" + Q + " + " + ELAPSED)))
# 4. DelayMS: Click・Type Into(本物の入力と Simulate)。ページの時刻(Date.now)と T0 を比べる
for label, el, extra in [("dms-click", "d1", ' DelayMS="1500"'), ("dms-click-base", "d2", ""),
                         ("dms-simclick", "d3", ' SimulateClick="True" DelayMS="1500"'), ("dms-simclick-base", "d4", ' SimulateClick="True"')]:
    body.append(guard(label, start() + f'<ui:Click{extra}>' + tgt("Click", f"<webctrl id='{el}' />") + '</ui:Click>'
        + say(Q + "DMS " + label + " ms=" + Q + " + " + ELAPSED + " + " + Q + " end=" + Q + " + " + EPOCH)))
for label, el, extra in [("dms-type", "k1", ' DelayMS="1000"'), ("dms-type-base", "k2", ""),
                         ("dms-simtype", "k3", ' SimulateType="True" DelayMS="1000"'), ("dms-simtype-base", "k4", ' SimulateType="True"')]:
    body.append(guard(label, start() + f'<ui:TypeInto Text="abc"{extra}>' + tgt("TypeInto", f"<webctrl id='{el}' />") + '</ui:TypeInto>'
        + say(Q + "DMS " + label + " ms=" + Q + " + " + ELAPSED + " + " + Q + " end=" + Q + " + " + EPOCH)))
body.append(guard("log", '<ui:GetValue>' + tgt("GetValue", "<webctrl id='log' />") + '<ui:GetValue.Value><OutArgument x:TypeArguments="x:String">[t]</OutArgument></ui:GetValue.Value></ui:GetValue>' + say(Q + "LOG " + Q + " + t")))
# 5. Append Line の行末と、文字列の中の改行(al.txt は実行前に消す)
al = [f'<ui:AppendLine FileName={quoteattr(AL)} Text="x" />',
      f'<ui:AppendLine FileName={quoteattr(AL)} Text={quoteattr("[" + Q + "y" + Q + " + vbLf + " + Q + "z" + Q + "]")} />',
      f'<ui:AppendLine FileName={quoteattr(AL)} Text={quoteattr("[" + Q + "p" + Q + " + vbCrLf]")} />',
      f'<ui:ReadTextFile FileName={quoteattr(AL)} Content="[t]" />',
      say(Q + "AL [" + Q + " + " + esc("t") + " + " + Q + "]" + Q)]
body.append(guard("appendline", "".join(al)))
base = open("gen3.py").read()
head = base[base.index("xaml = f'''"):]
xaml_tpl = head[len("xaml = f'''"):head.index("'''\nopen(")]
xaml_tpl = xaml_tpl.replace('<Variable x:TypeArguments="x:Object" Name="o" />', '<Variable x:TypeArguments="x:Object" Name="o" /><Variable x:TypeArguments="s:DateTime" Name="st" />')
xaml = eval("f'''" + xaml_tpl + "'''", {"sys": sys, "body": body, "quoteattr": quoteattr, "OUT": OUT})
open(sys.argv[1], "w", encoding="utf-8").write(xaml)
