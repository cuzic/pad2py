import json, pathlib, uuid, sys
R = pathlib.Path("proj37"); (R/"Sub").mkdir(parents=True, exist_ok=True)
HDR = open("/home/cuzic/tmp/r10/Main35.xaml").read().split("<Sequence>",1)[0]
OUT = r"C:\pad2py-verify\out.txt"
def act(cls, body, members=""):
    h = HDR.replace('x:Class="Main"', f'x:Class="{cls}"')
    h = h.replace("<TextExpression.NamespacesForImplementation>", members + "<TextExpression.NamespacesForImplementation>", 1)
    return h + "<Sequence>" + body + "</Sequence></Activity>\n"
def alx(expr): return f"<ui:AppendLine FileName=\"{OUT}\" Text='[{expr}]' />"
def nz(v): return f'If({v} Is Nothing, "&lt;null&gt;", {v})'
OM = ('<x:Members><x:Property Name="o" Type="OutArgument(x:String)" /><x:Property Name="io" Type="InOutArgument(x:String)" />'
      '<x:Property Name="oi" Type="OutArgument(x:Int32)" /></x:Members>')
# 呼ばれる側: 何も代入せず、入ってきた値を記録するだけ
(R/"Sub/OutNone.xaml").write_text(act("OutNone", alx(f'"callee o=" + {nz("o")} + " io=" + {nz("io")} + " oi=" + oi.ToString'), OM))
def assign(v, t, val): return f'<Assign><Assign.To><OutArgument x:TypeArguments="{t}">[{v}]</OutArgument></Assign.To><Assign.Value><InArgument x:TypeArguments="{t}">[{val}]</InArgument></Assign.Value></Assign>'
args = ('<OutArgument x:TypeArguments="x:String" x:Key="o">[v]</OutArgument><InOutArgument x:TypeArguments="x:String" x:Key="io">[w]</InOutArgument>'
        '<OutArgument x:TypeArguments="x:Int32" x:Key="oi">[n]</OutArgument>')
main = ('<Sequence.Variables><Variable x:TypeArguments="x:String" Name="v" /><Variable x:TypeArguments="x:String" Name="w" />'
        '<Variable x:TypeArguments="x:Int32" Name="n" /></Sequence.Variables>')
main += assign("v", "x:String", '"before"') + assign("w", "x:String", '"beforeW"') + assign("n", "x:Int32", "5")
main += f'<ui:InvokeWorkflowFile WorkflowFileName="Sub\\OutNone.xaml" UnSafe="False"><ui:InvokeWorkflowFile.Arguments>{args}</ui:InvokeWorkflowFile.Arguments></ui:InvokeWorkflowFile>'
main += alx(f'"after v=" + {nz("v")} + " w=" + {nz("w")} + " n=" + n.ToString')
main += alx('"DONE"')
(R/"Main.xaml").write_text(act("Main", main))
pj = json.load(open("/home/cuzic/tmp/r36/project.json"))
pj["name"] = "pad2py_out_probe"; pj["entryPoints"][0]["uniqueId"] = str(uuid.uuid4())
json.dump(pj, open(R/"project.json","w"), indent=1)
