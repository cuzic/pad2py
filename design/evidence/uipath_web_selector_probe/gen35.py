import sys
from xml.sax.saxutils import quoteattr
exec(open("gen34.py").read().split("# 1. Find Element")[0])
for el in ["w9", "w12", "w13", "w10", "w11", "w14"]:
    inner = start() + f'<ui:WaitUiElementAppear FoundElement="{{x:Null}}" WaitVisible="True" WaitActive="False">' + tgt("WaitUiElementAppear", f"<webctrl id='{el}' />") + '</ui:WaitUiElementAppear>'
    body.append(guard("v-" + el, inner + say(Q + "FIND v-" + el + " ms=" + Q + " + " + ELAPSED)))
# Append Line: 改行で終わるファイル(al.txt を消してから x → p+vbCrLf → q)、空のファイル(al0.txt)、BOM の無いファイル(alk.txt、"k")
def app(f, text):
    return f'<ui:AppendLine FileName={quoteattr(f)} Text={quoteattr(text)} />'
def dump(label, f):
    return f'<ui:ReadTextFile FileName={quoteattr(f)} Content="[t]" />' + say(Q + label + " [" + Q + " + " + esc("t") + " + " + Q + "]" + Q)
D = "C:\\pad2py-verify\\"
seq = [app(AL, "x"), app(AL, "[" + Q + "p" + Q + " + vbCrLf]"), app(AL, "q"), dump("AL", AL),
       app(D + "al0.txt", "r"), dump("AL0", D + "al0.txt"), app(D + "alk.txt", "m"), dump("ALK", D + "alk.txt")]
body.append(guard("appendline", "".join(seq)))
base = open("gen3.py").read()
head = base[base.index("xaml = f'''"):]
xaml_tpl = head[len("xaml = f'''"):head.index("'''\nopen(")]
xaml_tpl = xaml_tpl.replace('<Variable x:TypeArguments="x:Object" Name="o" />', '<Variable x:TypeArguments="x:Object" Name="o" /><Variable x:TypeArguments="s:DateTime" Name="st" />')
xaml = eval("f'''" + xaml_tpl + "'''", {"sys": sys, "body": body, "quoteattr": quoteattr, "OUT": OUT})
open(sys.argv[1], "w", encoding="utf-8").write(xaml)
