import sys
from xml.sax.saxutils import quoteattr, escape
probes = [
 ("empty-span", "<webctrl id='e1' /><webctrl tag='SPAN' type='' />"),
 ("empty-input-noattr", "<webctrl id='e2' /><webctrl tag='INPUT' type='' />"),
 ("empty-input-emptyattr", "<webctrl id='e3' /><webctrl tag='INPUT' type='' />"),
 ("empty-button-noattr", "<webctrl id='e4' /><webctrl tag='BUTTON' type='' />"),
 ("empty-input-text", "<webctrl id='e5' /><webctrl tag='INPUT' type='' />"),
 ("empty-div", "<webctrl id='e6' /><webctrl tag='DIV' type='' />"),
 ("submit-button-noattr", "<webctrl id='e4' /><webctrl tag='BUTTON' type='submit' />"),
 ("class-token", "<webctrl id='c1' /><webctrl tag='P' class='q' />"),
 ("class-full", "<webctrl id='c1' /><webctrl tag='P' class='q r' />"),
 ("class-reorder", "<webctrl id='c1' /><webctrl tag='P' class='r q' />"),
 ("wild-case", "<webctrl id='c2' /><webctrl tag='P' class='q*' />"),
 ("exact-case-class", "<webctrl id='c2' /><webctrl tag='P' class='qx' />"),
]
_unused = [
 ("multi-noidx", "<webctrl tag='BUTTON' class='a' />"),
 ("idx1", "<webctrl tag='BUTTON' class='a' idx='1' />"),
 ("idx2", "<webctrl tag='BUTTON' class='a' idx='2' />"),
 ("idx3", "<webctrl tag='BUTTON' class='a' idx='3' />"),
 ("idx4", "<webctrl tag='BUTTON' class='a' idx='4' />"),
 ("idx0", "<webctrl tag='BUTTON' class='a' idx='0' />"),
 ("nested-idx2", "<webctrl tag='DIV' class='m' idx='2' />"),
 ("nested-idx3", "<webctrl tag='DIV' class='m' idx='3' />"),
 ("nested-noidx", "<webctrl tag='DIV' class='m' />"),
 ("rel-idx2", "<webctrl id='s3' /><webctrl tag='P' idx='2' />"),
 ("rel-idx1-from-s2", "<webctrl id='s2' /><webctrl tag='DIV' idx='2' />"),
 ("aaname-exact", "<webctrl tag='BUTTON' aaname='A4' />"),
 ("aaname-case", "<webctrl tag='BUTTON' aaname='a4' />"),
 ("aaname-wild", "<webctrl tag='BUTTON' aaname='A*' />"),
 ("aaname-div", "<webctrl tag='DIV' aaname='M3' />"),
 ("aaname-div-outer", "<webctrl tag='DIV' aaname='M1outerM2inner' />"),
 ("type-text", "<webctrl tag='INPUT' type='text' />"),
 ("type-text-idx2", "<webctrl tag='INPUT' type='text' idx='2' />"),
 ("type-submit", "<webctrl tag='BUTTON' type='submit' />"),
 ("type-submit-idx2", "<webctrl tag='BUTTON' type='submit' idx='2' />"),
 ("class-wild", "<webctrl tag='P' class='q*' idx='2' />"),
 ("id-wild", "<webctrl tag='INPUT' id='t?' idx='2' />"),
]
OUT = r"C:\pad2py-verify\out.txt"
body = []
for label, sel in probes:
    body.append(f'''
<Assign><Assign.To><OutArgument x:TypeArguments="x:String">[t]</OutArgument></Assign.To><Assign.Value><InArgument x:TypeArguments="x:String">[""]</InArgument></Assign.Value></Assign>
<TryCatch><TryCatch.Try><Sequence>
<ui:GetValue DisplayName={quoteattr(label)}><ui:GetValue.Target><ui:Target Selector={quoteattr(sel)}><ui:Target.TimeoutMS><InArgument x:TypeArguments="x:Int32">[3000]</InArgument></ui:Target.TimeoutMS></ui:Target></ui:GetValue.Target>
<ui:GetValue.Value><OutArgument x:TypeArguments="x:String">[t]</OutArgument></ui:GetValue.Value></ui:GetValue>
<ui:AppendLine FileName={quoteattr(OUT)} Text={quoteattr('["' + label + '|OK|" + t]')} />
</Sequence></TryCatch.Try><TryCatch.Catches><Catch x:TypeArguments="s:Exception"><ActivityAction x:TypeArguments="s:Exception"><ActivityAction.Argument><DelegateInArgument x:TypeArguments="s:Exception" Name="ex" /></ActivityAction.Argument>
<ui:AppendLine FileName={quoteattr(OUT)} Text={quoteattr('["' + label + '|ERR|" + ex.GetType().Name + ": " + ex.Message.Replace(vbCr, " ").Replace(vbLf, " ")]')} />
</ActivityAction></Catch></TryCatch.Catches></TryCatch>''')
xaml = f'''<Activity mc:Ignorable="sap sap2010" x:Class="Main" xmlns="http://schemas.microsoft.com/netfx/2009/xaml/activities" xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" xmlns:sap="http://schemas.microsoft.com/netfx/2009/xaml/activities/presentation" xmlns:sap2010="http://schemas.microsoft.com/netfx/2010/xaml/activities/presentation" xmlns:s="clr-namespace:System;assembly=System.Private.CoreLib" xmlns:ui="http://schemas.uipath.com/workflow/activities" xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml">
<TextExpression.NamespacesForImplementation><sco:Collection x:TypeArguments="x:String" xmlns:sco="clr-namespace:System.Collections.ObjectModel;assembly=System.Private.CoreLib"><x:String>System</x:String><x:String>UiPath.Core</x:String><x:String>UiPath.Core.Activities</x:String><x:String>Microsoft.VisualBasic</x:String></sco:Collection></TextExpression.NamespacesForImplementation>
<TextExpression.ReferencesForImplementation><sco:Collection x:TypeArguments="AssemblyReference" xmlns:sco="clr-namespace:System.Collections.ObjectModel;assembly=System.Private.CoreLib"><AssemblyReference>System.Private.CoreLib</AssemblyReference><AssemblyReference>System.Runtime</AssemblyReference><AssemblyReference>Microsoft.VisualBasic</AssemblyReference><AssemblyReference>Microsoft.VisualBasic.Core</AssemblyReference><AssemblyReference>UiPath.System.Activities</AssemblyReference><AssemblyReference>UiPath.UiAutomation.Activities</AssemblyReference></sco:Collection></TextExpression.ReferencesForImplementation>
<Sequence><Sequence.Variables><Variable x:TypeArguments="x:String" Name="t" /></Sequence.Variables>
<ui:OpenBrowser BrowserType="Edge" Url="http://127.0.0.1:8765/p2.html" DisplayName="Open"><ui:OpenBrowser.Body><ActivityAction x:TypeArguments="x:Object"><ActivityAction.Argument><DelegateInArgument x:TypeArguments="x:Object" Name="ContextTarget" /></ActivityAction.Argument><Sequence>
{"".join(body)}
<ui:CloseTab />
</Sequence></ActivityAction></ui:OpenBrowser.Body></ui:OpenBrowser>
<ui:AppendLine FileName={quoteattr(OUT)} Text="[&quot;DONE&quot;]" />
</Sequence></Activity>'''
open(sys.argv[1], "w", encoding="utf-8").write(xaml)
