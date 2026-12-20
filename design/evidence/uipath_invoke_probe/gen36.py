import json, pathlib, uuid
R = pathlib.Path("proj36")
HDR = open("/home/cuzic/tmp/r10/Main35.xaml").read().split("<Sequence>",1)[0]
OUT = r"C:\pad2py-verify\out.txt"
def act(cls, body, members=""):
    h = HDR.replace('x:Class="Main"', f'x:Class="{cls}"')
    h = h.replace("<TextExpression.NamespacesForImplementation>", members + "<TextExpression.NamespacesForImplementation>", 1)
    return h + "<Sequence>" + body + "</Sequence></Activity>\n"
def al(text):  # literal or VB
    return f'<ui:AppendLine FileName="{OUT}" Text="{text}" />'
def alx(expr):
    return f"<ui:AppendLine FileName=\"{OUT}\" Text='[{expr}]' />"
def tc(label, inner):
    return (f"<TryCatch><TryCatch.Try><Sequence>{inner}{al(label+'|OK')}</Sequence></TryCatch.Try><TryCatch.Catches>"
            '<Catch x:TypeArguments="s:Exception"><ActivityAction x:TypeArguments="s:Exception"><ActivityAction.Argument>'
            '<DelegateInArgument x:TypeArguments="s:Exception" Name="ex" /></ActivityAction.Argument>'
            + alx(f'"{label}|ERR|" + ex.GetType().Name + ": " + ex.Message.Replace(vbCr, " ").Replace(vbLf, " ")')
            + "</ActivityAction></Catch></TryCatch.Catches></TryCatch>\n")
def inv(path, args=""):
    a = f"<ui:InvokeWorkflowFile.Arguments>{args}</ui:InvokeWorkflowFile.Arguments>" if args else ""
    return f'<ui:InvokeWorkflowFile WorkflowFileName="{path}" UnSafe="False">{a}</ui:InvokeWorkflowFile>'
def mark(name): return act(name.replace("/","_"), al(f"HIT {name}"))

(R/"T.xaml").write_text(mark("root/T"))
(R/"Sub/T.xaml").write_text(mark("Sub/T"))
(R/"Sub/OnlySub.xaml").write_text(mark("Sub/OnlySub"))
caller = "".join(tc(l, al(f"TRY {l}") + inv(p)) for l, p in [
    ("c1", "T.xaml"), ("c4", r"Sub\T.xaml"), ("c5", r".\T.xaml")])
(R/"Sub/Caller.xaml").write_text(act("Caller", caller))
OM = '<x:Members><x:Property Name="o" Type="OutArgument(x:String)" /><x:Property Name="io" Type="InOutArgument(x:String)" /></x:Members>'
def setthrow(throw):
    b = ('<Assign><Assign.To><OutArgument x:TypeArguments="x:String">[o]</OutArgument></Assign.To><Assign.Value><InArgument x:TypeArguments="x:String">["set"]</InArgument></Assign.Value></Assign>'
         '<Assign><Assign.To><OutArgument x:TypeArguments="x:String">[io]</OutArgument></Assign.To><Assign.Value><InArgument x:TypeArguments="x:String">[io + "+changed"]</InArgument></Assign.Value></Assign>')
    if throw: b += '<Throw Exception="[New Exception(&quot;boom&quot;)]" />'
    return b
(R/"Sub/OutThrow.xaml").write_text(act("OutThrow", setthrow(True), OM))
(R/"Sub/OutOk.xaml").write_text(act("OutOk", setthrow(False), OM))

def outcase(label, path):
    reset = ''.join(f'<Assign><Assign.To><OutArgument x:TypeArguments="x:String">[{v}]</OutArgument></Assign.To><Assign.Value><InArgument x:TypeArguments="x:String">["before"]</InArgument></Assign.Value></Assign>' for v in ("v","w"))
    args = '<OutArgument x:TypeArguments="x:String" x:Key="o">[v]</OutArgument><InOutArgument x:TypeArguments="x:String" x:Key="io">[w]</InOutArgument>'
    return reset + tc(label, inv(path, args)) + alx(f'"{label} v=" + v + " w=" + w')

main = '<Sequence.Variables><Variable x:TypeArguments="x:String" Name="v" /><Variable x:TypeArguments="x:String" Name="w" /></Sequence.Variables>'
main += "".join(tc(l, al(f"TRY {l}") + inv(p)) for l, p in [
    ("a1", "T.xaml"), ("a2", r"Sub\Caller.xaml"), ("a3", "Sub/T.xaml"), ("a4", r"sub\t.xaml"),
    ("a5", r".\Sub\T.xaml"), ("a6", r"C:\pad2py-verify\proj36\Sub\T.xaml")])
main += outcase("o1", r"Sub\OutOk.xaml") + outcase("o2", r"Sub\OutThrow.xaml")
for lv in ["Trace", "Info", "Warn", "Error", "Fatal"]:
    main += f'<ui:LogMessage Level="{lv}" Message="[&quot;LV-{lv}&quot;]" />'
main += al("DONE")
(R/"Main.xaml").write_text(act("Main", main))
pj = json.load(open("/home/cuzic/tmp/r36/project.json"))
pj["name"] = "pad2py_invoke_probe"; pj["entryPoints"][0]["uniqueId"] = str(uuid.uuid4())
json.dump(pj, open(R/"project.json","w"), indent=1)
