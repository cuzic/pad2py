import sys
from xml.sax.saxutils import quoteattr
exec(open("gen4.py").read().split("types = [")[0])
body = []
Q = chr(34)
def esc(expr):  # make newlines/tabs visible
    return expr + ".Replace(vbCr, " + Q + "\\r" + Q + ").Replace(vbLf, " + Q + "\\n" + Q + ").Replace(vbTab, " + Q + "\\t" + Q + ")"
def append(label, expr):
    return f'<ui:AppendLine FileName={quoteattr(OUT)} Text={quoteattr("[" + Q + label + "=[" + Q + " + " + expr + " + " + Q + "]" + Q + "]")} />'
def getattr_(label, sel, attr):
    body.append(guard(label, f'<ui:GetAttribute Attribute="{attr}">' + target("GetAttribute", sel) + '<ui:GetAttribute.Result><OutArgument x:TypeArguments="x:Object">[o]</OutArgument></ui:GetAttribute.Result></ui:GetAttribute>'
        + append(label, esc("If(o Is Nothing, " + Q + "<null>" + Q + ", o.ToString)"))))
ids = ["r1","r2","r3","r4","r5","r6","r7","l1","l2","l3","l4","pc1","pc2","pc3","t1","ph1","dt1"]
for i in ids:
    for attr in ["aria-role", "isleaf", "parentclass", "tabindex", "placeholder", "data-testid"]:
        getattr_(f"A {i} {attr}", f"<webctrl id='{i}' />", attr)
for i in ["g1","g5","g3","g2","g9","l2"]:
    for attr in ["innertext", "visibleinnertext"]:
        getattr_(f"A {i} {attr}", f"<webctrl id='{i}' />", attr)
getattr_("A html htmlwindowname", "<html app='msedge.exe' />", "htmlwindowname")
def gettext(label, sel):
    body.append(guard(label, '<ui:GetValue>' + target("GetValue", sel) + '<ui:GetValue.Value><OutArgument x:TypeArguments="x:String">[t]</OutArgument></ui:GetValue.Value></ui:GetValue>' + append(label, esc("t"))))
for label, sel in [
    ("S role-div-button", "<webctrl tag='DIV' aria-role='button' />"),
    ("S role-button-button", "<webctrl tag='BUTTON' aria-role='button' />"),
    ("S role-h2-heading", "<webctrl tag='H2' aria-role='heading' />"),
    ("S role-a-link", "<webctrl tag='A' aria-role='link' />"),
    ("S isleaf-div-1-idx2", "<webctrl tag='DIV' isleaf='1' idx='2' />"),
    ("S isleaf-div-1-idx3", "<webctrl tag='DIV' isleaf='1' idx='3' />"),
    ("S pc-whole", "<webctrl tag='BUTTON' parentclass='p1 x' />"),
    ("S pc-token", "<webctrl tag='BUTTON' parentclass='p1' />"),
    ("S tabindex0", "<webctrl tag='DIV' tabindex='0' />"),
    ("S placeholder", "<webctrl tag='INPUT' placeholder='Ask anything' />"),
    ("S testid", "<webctrl tag='DIV' data-testid='sendDM' />"),
    ("S innertext-g5", "<webctrl tag='DIV' innertext='shownHIDDENtail' />"),
    ("S innertext-g5b", "<webctrl tag='DIV' innertext='showntail' />"),
    ("S vit-g5", "<webctrl tag='DIV' visibleinnertext='showntail' />"),
    ("S winname", "<html htmlwindowname='WI-Update' /><webctrl id='r7' />"),
    ("S winname-bad", "<html htmlwindowname='nope' /><webctrl id='r7' />"),
]:
    gettext(label, sel)
for i in ["g1","g5","g3","g2","g9"]:
    for ih in ["True", "False"]:
        label = f"F {i} ih={ih}"
        body.append(guard(label, f'<ui:GetFullText IgnoreHidden="{ih}">' + target("GetFullText", f"<webctrl id='{i}' />") + '<ui:GetFullText.Text><OutArgument x:TypeArguments="x:String">[t]</OutArgument></ui:GetFullText.Text></ui:GetFullText>' + append(label, esc("t"))))
base = open("gen3.py").read()
head = base[base.index("xaml = f'''"):]
xaml_tpl = head[len("xaml = f'''"):head.index("'''\nopen(")]
xaml = eval("f'''" + xaml_tpl + "'''", {"sys": sys, "body": body, "quoteattr": quoteattr, "OUT": OUT})
open(sys.argv[1], "w", encoding="utf-8").write(xaml)
