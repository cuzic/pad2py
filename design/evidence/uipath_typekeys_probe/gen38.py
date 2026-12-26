import json, pathlib, uuid
from xml.sax.saxutils import quoteattr
R = pathlib.Path("proj38"); R.mkdir(exist_ok=True)
HDR = open("/home/cuzic/tmp/r10/Main35.xaml").read().split("<Sequence>",1)[0]
OUT = r"C:\pad2py-verify\out.txt"
SEL = "<wnd app='powershell.exe' title='TKProbe' /><wnd ctrlname='tb' />"
def target(sel):
    return (f'<ui:TypeInto.Target><ui:Target Selector={quoteattr(sel)}><ui:Target.TimeoutMS>'
            '<InArgument x:TypeArguments="x:Int32">[10000]</InArgument></ui:Target.TimeoutMS></ui:Target></ui:TypeInto.Target>')
text = '[&quot;a b&quot; &amp; vbTab &amp; &quot;c&quot; &amp; vbLf &amp; &quot;d&quot; &amp; vbCr &amp; &quot;e&quot; &amp; vbCrLf &amp; &quot;f&quot;]'
body = (f'<TryCatch><TryCatch.Try><Sequence><ui:TypeInto Activate="True" Text="{text}">{target(SEL)}</ui:TypeInto>'
        f'<ui:AppendLine FileName="{OUT}" Text="TYPE|OK" /></Sequence></TryCatch.Try><TryCatch.Catches>'
        '<Catch x:TypeArguments="s:Exception"><ActivityAction x:TypeArguments="s:Exception"><ActivityAction.Argument>'
        '<DelegateInArgument x:TypeArguments="s:Exception" Name="ex" /></ActivityAction.Argument>'
        f"<ui:AppendLine FileName=\"{OUT}\" Text='[\"TYPE|ERR|\" + ex.GetType().Name + \": \" + ex.Message]' />"
        '</ActivityAction></Catch></TryCatch.Catches></TryCatch>')
h = HDR.replace('x:Class="Main"', 'x:Class="Main"')
(R/"Main.xaml").write_text(h + "<Sequence>" + body + "</Sequence></Activity>\n")
pj = json.load(open("/home/cuzic/tmp/r36/project.json"))
pj["name"] = "pad2py_typekeys_probe"; pj["entryPoints"][0]["uniqueId"] = str(uuid.uuid4())
json.dump(pj, open(R/"project.json","w"), indent=1)
