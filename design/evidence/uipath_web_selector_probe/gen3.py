import sys
from xml.sax.saxutils import quoteattr
ATTRS = ["aaname", "innertext", "visibleinnertext"]
ids = [f"a{i}" for i in range(1, 35)]
texts = [
 ("css-idx1", "<webctrl css-selector='body&gt;div&gt;div' tag='DIV' idx='1' />"),
 ("css-idx3", "<webctrl css-selector='body&gt;div&gt;div' tag='DIV' idx='3' />"),
 ("css-idx4", "<webctrl css-selector='body&gt;div&gt;div' tag='DIV' idx='4' />"),
 ("css-noidx", "<webctrl css-selector='body&gt;div&gt;div' tag='DIV' />"),
 ("css-deep", "<webctrl css-selector='body&gt;div&gt;div&gt;div' tag='DIV' />"),
 ("wc-q", "<webctrl id='wc' /><webctrl tag='P' class='ab-?' />"),
 ("wc-mid", "<webctrl id='wc' /><webctrl tag='P' class='a*2' />"),
 ("wc-star-idx3", "<webctrl id='wc' /><webctrl tag='P' class='*' idx='3' />"),
 ("wc-star-idx4", "<webctrl id='wc' /><webctrl tag='P' class='*' idx='4' />"),
 ("wc-empty-idx1", "<webctrl id='wc' /><webctrl tag='P' class='' idx='1' />"),
 ("wc-empty-idx2", "<webctrl id='wc' /><webctrl tag='P' class='' idx='2' />"),
 ("an-ws-exact", "<webctrl tag='DIV' aaname='a b c' />"),
 ("an-ws-raw", "<webctrl tag='DIV' aaname='  a   b\n   c  ' />"),
 ("an-label-input", "<webctrl tag='INPUT' aaname='Age' />"),
 ("an-padded", "<webctrl tag='BUTTON' aaname='padded' />"),
 ("an-padded-raw", "<webctrl tag='BUTTON' aaname='  padded  ' />"),
 ("an-empty-input-idx1", "<webctrl id='an' /><webctrl tag='INPUT' aaname='' idx='1' />"),
 ("an-q", "<webctrl tag='A' aaname='Log ?ut' />"),
]
OUT = r"C:\pad2py-verify\out.txt"
def guard(label, inner):
    return f'''
<TryCatch><TryCatch.Try><Sequence>{inner}</Sequence></TryCatch.Try><TryCatch.Catches><Catch x:TypeArguments="s:Exception"><ActivityAction x:TypeArguments="s:Exception"><ActivityAction.Argument><DelegateInArgument x:TypeArguments="s:Exception" Name="ex" /></ActivityAction.Argument>
<ui:AppendLine FileName={quoteattr(OUT)} Text={quoteattr('["' + label + '|ERR|" + ex.GetType().Name + ": " + ex.Message.Replace(vbCr, " ").Replace(vbLf, " ")]')} />
</ActivityAction></Catch></TryCatch.Catches></TryCatch>'''
def target(act, sel):
    return f'<ui:{act}.Target><ui:Target Selector={quoteattr(sel)}><ui:Target.TimeoutMS><InArgument x:TypeArguments="x:Int32">[3000]</InArgument></ui:Target.TimeoutMS></ui:Target></ui:{act}.Target>'
body = []
for i in ids:
    for a in ATTRS:
        label = f"attr-{i}-{a}"
        inner = (f'<ui:GetAttribute Attribute="{a}">{target("GetAttribute", f"<webctrl id={chr(39)}{i}{chr(39)} />")}'
                 f'<ui:GetAttribute.Result><OutArgument x:TypeArguments="x:Object">[o]</OutArgument></ui:GetAttribute.Result></ui:GetAttribute>'
                 f'<ui:AppendLine FileName={quoteattr(OUT)} Text={quoteattr(chr(91) + chr(34) + label + "|OK|[" + chr(34) + " + If(o Is Nothing, " + chr(34) + "<null>" + chr(34) + ", o.ToString.Replace(vbCr, " + chr(34) + "\\r" + chr(34) + ").Replace(vbLf, " + chr(34) + "\\n" + chr(34) + ")) + " + chr(34) + "]" + chr(34) + "]")} />')
        body.append(guard(label, inner))
for label, sel in texts:
    inner = (f'<ui:GetValue DisplayName={quoteattr(label)}>{target("GetValue", sel)}'
             f'<ui:GetValue.Value><OutArgument x:TypeArguments="x:String">[t]</OutArgument></ui:GetValue.Value></ui:GetValue>'
             f'<ui:AppendLine FileName={quoteattr(OUT)} Text={quoteattr(chr(91) + chr(34) + label + "|OK|" + chr(34) + " + t]")} />')
    body.append(guard(label, inner))
xaml = f'''<Activity mc:Ignorable="sap sap2010" x:Class="Main" xmlns="http://schemas.microsoft.com/netfx/2009/xaml/activities" xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" xmlns:sap="http://schemas.microsoft.com/netfx/2009/xaml/activities/presentation" xmlns:sap2010="http://schemas.microsoft.com/netfx/2010/xaml/activities/presentation" xmlns:s="clr-namespace:System;assembly=System.Private.CoreLib" xmlns:ui="http://schemas.uipath.com/workflow/activities" xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml">
<TextExpression.NamespacesForImplementation><sco:Collection x:TypeArguments="x:String" xmlns:sco="clr-namespace:System.Collections.ObjectModel;assembly=System.Private.CoreLib"><x:String>System</x:String><x:String>UiPath.Core</x:String><x:String>UiPath.Core.Activities</x:String><x:String>Microsoft.VisualBasic</x:String></sco:Collection></TextExpression.NamespacesForImplementation>
<TextExpression.ReferencesForImplementation><sco:Collection x:TypeArguments="AssemblyReference" xmlns:sco="clr-namespace:System.Collections.ObjectModel;assembly=System.Private.CoreLib"><AssemblyReference>System.Private.CoreLib</AssemblyReference><AssemblyReference>System.Runtime</AssemblyReference><AssemblyReference>Microsoft.VisualBasic</AssemblyReference><AssemblyReference>Microsoft.VisualBasic.Core</AssemblyReference><AssemblyReference>UiPath.System.Activities</AssemblyReference><AssemblyReference>UiPath.UiAutomation.Activities</AssemblyReference></sco:Collection></TextExpression.ReferencesForImplementation>
<Sequence><Sequence.Variables><Variable x:TypeArguments="x:String" Name="t" /><Variable x:TypeArguments="x:Object" Name="o" /></Sequence.Variables>
<ui:OpenBrowser BrowserType="Edge" Url="http://127.0.0.1:8765/{sys.argv[2]}" DisplayName="Open"><ui:OpenBrowser.Body><ActivityAction x:TypeArguments="x:Object"><ActivityAction.Argument><DelegateInArgument x:TypeArguments="x:Object" Name="ContextTarget" /></ActivityAction.Argument><Sequence>
{"".join(body)}
<ui:CloseTab />
</Sequence></ActivityAction></ui:OpenBrowser.Body></ui:OpenBrowser>
<ui:AppendLine FileName={quoteattr(OUT)} Text="[&quot;DONE&quot;]" />
</Sequence></Activity>'''
open(sys.argv[1], "w", encoding="utf-8").write(xaml)
