"""uipath_dsl の単体テスト。

フィクスチャは design/evidence/uipath_xaml_probe/ に保存した、実機UiPath
Studio(2021.4.4)の `xaml_probe` プロジェクトから実際に書き出された
`Main.xaml`/`Sub1.xaml` そのもの(design/uipath_xaml_findings.md 知見1〜36参照)。
"""
from __future__ import annotations

import html
from pathlib import Path

import pytest

from lxml import etree

from dump_daemon.uipath_dsl import (
    ActivateNode,
    AddDataColumnNode,
    AddDataRowNode,
    AppendLineNode,
    AssignNode,
    AttachWindowNode,
    BreakNode,
    ContinueNode,
    ReturnNode,
    StartTimerNode,
    StopTimerNode,
    ResetTimerNode,
    ResumeTimerNode,
    BeepNode,
    IfElseIfBlockNode,
    IfElseIfV2Node,
    AddLogFieldsNode,
    RemoveLogFieldsNode,
    DeserializeJsonNode,
    GoBackNode,
    NavigateToNode,
    GetFromClipboardNode,
    DeserializeJsonArrayNode,
    CopyFolderXNode,
    MoveFolderXNode,
    StartProcessNode,
    GetSecureCredentialNode,
    AddCredentialNode,
    RequestCredentialNode,
    SplitTextNode,
    CombineTextNode,
    GetIMAPMailMessagesNode,
    GetPOP3MailMessagesNode,
    SaveMailAttachmentsNode,
    SelectFolderNode,
    GetUsernamePasswordXNode,
    GetEnvironmentFolderNode,
    GetProcessesNode,
    ReadRangeNode,
    WriteRangeNode,
    ReadCellNode,
    WriteCellNode,
    ReadColumnNode,
    ReadRowNode,
    BuildDataTableNode,
    CheckNode,
    ClearDataTableNode,
    ClickNode,
    CloseApplicationNode,
    CloseTabNode,
    CloseWindowNode,
    CommentNode,
    CommentOutNode,
    CopyFileNode,
    CreateFileNode,
    DatabaseConnectNode,
    DatabaseDisconnectNode,
    DelayNode,
    DeleteFileNode,
    DeleteFolderNode,
    DoWhileNode,
    ExcelApplicationScopeNode,
    ExcelAppendRangeNode,
    ExcelGetWorkbookSheetsNode,
    ExcelCopySheetNode,
    ExcelReadCellNode,
    ExcelReadRangeNode,
    ExcelWriteCellNode,
    ExcelWriteRangeNode,
    ExecuteNonQueryNode,
    InsertDataTableNode,
    BulkInsertNode,
    DatabaseTransactionNode,
    ExtractTextNode,
    FindAndReplaceNode,
    ChangeCaseNode,
    GetLastDownloadedFileNode,
    CheckTrueNode,
    CheckFalseNode,
    VerifyExpressionNode,
    VerifyExpressionWithOperatorNode,
    CreateDirectoryNode,
    MergeDataTableNode,
    FormatValueNode,
    ExecuteQueryNode,
    ExtractPdfPageRangeNode,
    ForEachFileNode,
    ForEachFolderNode,
    ForEachNode,
    ParallelForEachNode,
    RepeatNumberOfTimesXNode,
    GenerateDataTableNode,
    GetAttributeNode,
    GetOcrTextNode,
    ReadPDFWithOCRNode,
    GetOutlookMailMessagesNode,
    MarkMailAsReadXNode,
    DeleteMailXNode,
    MoveMailXNode,
    GetPasswordNode,
    GetPdfPageCountNode,
    GetRowItemNode,
    UpdateRowItemNode,
    GetTextNode,
    HighlightNode,
    HoverNode,
    HttpClientNode,
    DownloadFileFromUrlNode,
    IfNode,
    InputDialogNode,
    InvokeCodeNode,
    InvokePowerShellNode,
    InvokeVBScriptNode,
    InvokeWorkflowFileNode,
    JoinPdfNode,
    ExportPdfPageAsImageNode,
    ExtractImagesFromPdfNode,
    KillProcessNode,
    Literal,
    LoadImageNode,
    LookupDataTableNode,
    FilterDataTableNode,
    FilterOperationArgument,
    JoinDataTablesNode,
    JoinOperationArgument,
    RemoveDuplicateRowsNode,
    LogMessageNode,
    ManagePdfPasswordNode,
    MessageBoxNode,
    ModernApplicationCardNode,
    ModernCheckStateNode,
    ModernMouseScrollNode,
    ModernSetTextNode,
    ModernTargetInfo,
    MoveFileNode,
    MultipleAssignNode,
    OpenApplicationNode,
    OpenBrowserNode,
    OutputDataTableNode,
    ParallelNode,
    PathExistsNode,
    FileExistsXNode,
    FolderExistsXNode,
    ReadCsvFileNode,
    ReadPdfTextNode,
    ReadTextFileNode,
    WriteTextFileNode,
    ExtractFilesNode,
    CompressFilesNode,
    IsMatchNode,
    ReplaceNode,
    MatchesNode,
    TextToLeftRightNode,
    GetEnvironmentVariableNode,
    SetEnvironmentVariableNode,
    FindAndReplaceTextModificationNode,
    TrimTextModificationNode,
    ToUpperLowerTextModificationNode,
    ModifyTextNode,
    FindStartEndDateModificationNode,
    ModifyDateNode,
    RefreshBrowserNode,
    RemoveDataColumnNode,
    RemoveDataRowNode,
    RenameFileNode,
    RenameFolderNode,
    RethrowNode,
    RetryScopeNode,
    SaveImageNode,
    SelectFileNode,
    SelectItemNode,
    SelectMultipleItemsNode,
    SendHotkeyNode,
    SendMailNode,
    SendOutlookMailNode,
    SequenceNode,
    SequenceXNode,
    SetToClipboardNode,
    SortDataTableNode,
    SwitchNode,
    TakeScreenshotNode,
    TerminateWorkflowNode,
    ThrowNode,
    TryCatchNode,
    TypeIntoNode,
    UiElementExistsNode,
    WaitUiElementAppearNode,
    UnknownActivityNode,
    VbExpr,
    WhileNode,
    WindowStateNode,
    WordApplicationScopeNode,
    PowerPointApplicationScopeNode,
    FindAndReplaceTextInPresentationNode,
    InsertTextInPresentationNode,
    SavePresentationFileAsNode,
    InsertSlideNode,
    DeleteSlideNode,
    WordReplaceTextNode,
    WordAppendTextNode,
    WordSaveAsNode,
    WordReadTextNode,
    WordAddImageNode,
    WordInsertDataTableNode,
    WordReplacePictureNode,
    WriteCsvFileNode,
    AppendCsvFileNode,
    DeserializeXmlNode,
    ExecuteXPathNode,
    GetXMLNodeAttributesNode,
    WriteLineNode,
    parse_activity,
    parse_workflow_file,
)

FIXTURE_DIR = Path(__file__).parent.parent / "design" / "evidence" / "uipath_xaml_probe"


@pytest.fixture(scope="module")
def main_wf():
    return parse_workflow_file(FIXTURE_DIR / "Main.xaml")


def test_class_name_and_top_level_sequence(main_wf):
    assert main_wf.class_name == "Main"
    assert isinstance(main_wf.root, SequenceNode)
    assert main_wf.root.variables[0].name == "content"
    assert main_wf.root.variables[0].type_arguments == "x:String"


def test_assign_with_vb_expr(main_wf):
    first = main_wf.root.body[0]
    assert isinstance(first, AssignNode)
    assert isinstance(first.target, VbExpr)
    assert first.target.text == "result"
    assert isinstance(first.value, VbExpr)
    assert "CStr(1 Mod 3)" in first.value.text


def test_message_box_with_literal_text(main_wf):
    mb = main_wf.root.body[1]
    assert isinstance(mb, MessageBoxNode)
    assert isinstance(mb.text, VbExpr)
    assert mb.text.text == '"Hello from pad2py"'


def test_assign_to_object_typed_var_stays_bracketed(main_wf):
    """`result`は`x:Object`型(知見13)のため、単純な文字列リテラル代入でも
    `[...]`角括弧形(VbExpr)のまま——`Literal`にはならない。"""
    assign_ok = main_wf.root.body[2]
    assert isinstance(assign_ok, AssignNode)
    assert isinstance(assign_ok.value, VbExpr)
    assert assign_ok.value.text == '"ok"'


def test_if_with_unknown_child_in_then(main_wf):
    if_node = main_wf.root.body[3]
    assert isinstance(if_node, IfNode)
    assert isinstance(if_node.condition, VbExpr)
    assert if_node.condition.text == 'result="ok"'
    assert len(if_node.then_body) == 1
    # HttpClient is Tier1-in-scope but appears here only to exercise the
    # "unknown nested inside known" path is not the point — it's handled.
    assert isinstance(if_node.then_body[0], HttpClientNode)
    assert if_node.else_body == []


def test_for_each(main_wf):
    for_each = main_wf.root.body[4]
    assert isinstance(for_each, ForEachNode)
    assert for_each.item_var == "item"
    assert isinstance(for_each.values, VbExpr)
    assert len(for_each.body) == 1
    assert isinstance(for_each.body[0], MessageBoxNode)
    assert for_each.body[0].text == VbExpr(text="item")


def test_for_each_row():
    """知見118: `ui:ForEachRow`(`UiPath.System.Activities`、
    `HarshadRanganathan/uipath-learning`の実機XAMLで発見)。`ui:ForEach`
    (知見5)と直接の子要素構造が同じで、反復対象の属性名のみ`DataTable`
    に変わる——既存の`ForEachNode`をそのまま再利用する(新しいノード型は
    追加しない)。"""
    xml = (
        f"<ui:ForEachRow {_UI_XMLNS} "
        'DataTable="[dt]" DisplayName="For each row">'
        "<ui:ForEachRow.Body>"
        '<ActivityAction x:TypeArguments="sd:DataRow">'
        "<ActivityAction.Argument>"
        '<DelegateInArgument x:TypeArguments="sd:DataRow" Name="row" />'
        "</ActivityAction.Argument>"
        '<Sequence DisplayName="Body">'
        '<ui:SetToClipboard Text="[row]" />'
        "</Sequence>"
        "</ActivityAction>"
        "</ui:ForEachRow.Body>"
        "</ui:ForEachRow>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ForEachNode)
    assert node.item_var == "row"
    assert node.values == VbExpr(text="dt")
    assert len(node.body) == 1


def test_base_wf_for_each_implicit_body_content_property():
    """知見155: 基本WF版`System.Activities.Statements.ForEach<T>`
    (`ui:`プレフィックス無し、`WF_NS`)——UiPathプログラマがVB式ベースの
    ループを書く際に`ui:ForEach`ではなく直接使う実例を実機確認した
    (`plaah/web-application-with-rpa-dhl`等5件)。`Body`はContent
    Propertyのため、`<ForEach.Body>`ラッパー無しで`ActivityAction`が
    直接の子として置かれる暗黙形が実機で最も多かった。"""
    xml = (
        f"<ForEach {_UI_XMLNS} "
        'x:TypeArguments="x:String" DisplayName="For each file" '
        'Values="[Directory.GetFiles(folder)]">'
        '<ActivityAction x:TypeArguments="x:String">'
        "<ActivityAction.Argument>"
        '<DelegateInArgument x:TypeArguments="x:String" Name="filePath" />'
        "</ActivityAction.Argument>"
        '<Sequence DisplayName="Body">'
        '<WriteLine Text="[filePath]" />'
        "</Sequence>"
        "</ActivityAction>"
        "</ForEach>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ForEachNode)
    assert node.item_var == "filePath"
    assert node.values == VbExpr(text="Directory.GetFiles(folder)")
    assert len(node.body) == 1
    assert isinstance(node.body[0], WriteLineNode)


def test_base_wf_for_each_explicit_body_wrapper():
    """知見155: 基本WF版`ForEach<T>`で`.Body`を明示的にラップする形
    (`R1zzabh/signalforge`の実機XAMLで確認済み)も同じ`ForEachNode`へ
    変換される。"""
    xml = (
        f"<ForEach {_UI_XMLNS} "
        'x:TypeArguments="x:String" Values="[incidentIds]" '
        'DisplayName="Process each incident">'
        "<ForEach.Body>"
        '<ActivityAction x:TypeArguments="x:String">'
        "<ActivityAction.Argument>"
        '<DelegateInArgument x:TypeArguments="x:String" Name="incidentId" />'
        "</ActivityAction.Argument>"
        '<Sequence DisplayName="Body">'
        '<WriteLine Text="[incidentId]" />'
        "</Sequence>"
        "</ActivityAction>"
        "</ForEach.Body>"
        "</ForEach>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ForEachNode)
    assert node.item_var == "incidentId"
    assert node.values == VbExpr(text="incidentIds")


def test_parallel_for_each_implicit_body_direct_child():
    """知見270: `ParallelForEach`(裸のcore WFタグ、`WF_NS`、discovery-
    fresh-pass-8で発見)。実機`mariokellner/UiPath-Parallel-Background-
    RE-Framework`の`Main.xaml`で確認した構成——`.Body`明示ラップ無し、
    `ActivityAction`が直接の子(`ForEach`の暗黙形と同じ)。"""
    xml = (
        f"<ParallelForEach {_UI_XMLNS} "
        'x:TypeArguments="x:Int32" DisplayName="Create Workers" '
        'Values="[Enumerable.Range(1, cint(Config(&quot;N&quot;)))]">'
        '<ActivityAction x:TypeArguments="x:Int32">'
        "<ActivityAction.Argument>"
        '<DelegateInArgument x:TypeArguments="x:Int32" Name="WorkerNumber" />'
        "</ActivityAction.Argument>"
        '<Sequence DisplayName="Per Worker">'
        '<WriteLine Text="[WorkerNumber]" />'
        "</Sequence>"
        "</ActivityAction>"
        "</ParallelForEach>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ParallelForEachNode)
    assert node.item_var == "WorkerNumber"
    assert node.values == VbExpr(text='Enumerable.Range(1, cint(Config("N")))')
    assert len(node.body) == 1
    assert isinstance(node.body[0], WriteLineNode)


def test_parallel_for_each_explicit_body_wrapper():
    """知見270: `ParallelForEach`の`.Body`明示ラップ形——公式
    `UiPath-Services/StudioTemplates`の`OrchestrationProcess`テンプレート
    で確認した`Values="[TaskList]"`の単一タスク反復構成。"""
    xml = (
        f"<ParallelForEach {_UI_XMLNS} "
        'x:TypeArguments="x:String" Values="[TaskList]" '
        'DisplayName="Parallel for each task">'
        "<ParallelForEach.Body>"
        '<ActivityAction x:TypeArguments="x:String">'
        "<ActivityAction.Argument>"
        '<DelegateInArgument x:TypeArguments="x:String" Name="task" />'
        "</ActivityAction.Argument>"
        '<Sequence DisplayName="Body">'
        '<WriteLine Text="[task]" />'
        "</Sequence>"
        "</ActivityAction>"
        "</ParallelForEach.Body>"
        "</ParallelForEach>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ParallelForEachNode)
    assert node.item_var == "task"
    assert node.values == VbExpr(text="TaskList")
    assert len(node.body) == 1


def test_try_catch(main_wf):
    try_catch = main_wf.root.body[5]
    assert isinstance(try_catch, TryCatchNode)
    assert try_catch.variables[0].name == "myVar"
    assert try_catch.variables[0].default == "init"
    assert len(try_catch.catches) == 1
    catch = try_catch.catches[0]
    assert catch.exception_type == "System.Exception"  # 接頭辞 s: を名前空間で解決
    assert catch.var_name == "exception"
    assert catch.body == []


def test_variable_default_literal_child_element_form():
    """知見7が記録した`Variable.Default`の2つの直列化形のうち、本fixtureには
    実例が無かった`<Literal>`子要素形(公式ドキュメント上は確認済み)を
    合成XMLで確認する——属性形(`test_try_catch`のMain.xaml実例)とは別の
    直列化だが同じ`VariableDecl.default`文字列に正規化されることを検証する。
    """
    xml = (
        '<Sequence xmlns="http://schemas.microsoft.com/netfx/2009/xaml/activities" '
        'xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml" DisplayName="Seq">'
        "<Sequence.Variables>"
        '<Variable x:TypeArguments="x:String" Name="myVar">'
        "<Variable.Default>"
        '<Literal x:TypeArguments="x:String">init</Literal>'
        "</Variable.Default>"
        "</Variable>"
        "</Sequence.Variables>"
        "</Sequence>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, SequenceNode)
    assert len(node.variables) == 1
    assert node.variables[0].name == "myVar"
    assert node.variables[0].type_arguments == "x:String"
    assert node.variables[0].default == "init"


def test_switch(main_wf):
    switch = main_wf.root.body[6]
    assert isinstance(switch, SwitchNode)
    assert switch.type_arguments == "x:Int32"
    assert isinstance(switch.expression, VbExpr)
    assert switch.expression.text == "result"
    assert len(switch.arms) == 1
    assert switch.arms[0].key == "1"
    assert isinstance(switch.arms[0].body[0], AssignNode)


def test_switch_default_arm_from_property_element():
    """知見40: `Switch`の`Default`アームは`x:Key`付き辞書エントリ(知見21)とは
    別の`<Switch.Default>`プロパティ要素として直列化される——実機
    (pad2py-pad-host VM)で確認した実例をそのまま合成XMLで再現する。
    修正前は`_activity_children()`がプロパティ要素を除外するため、この
    アームが無言で読み捨てられるバグがあった。"""
    xml = (
        '<Switch xmlns="http://schemas.microsoft.com/netfx/2009/xaml/activities" '
        'xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml" '
        'x:TypeArguments="x:Int32" DisplayName="Switch" Expression="[result]">'
        "<Switch.Default>"
        '<Assign DisplayName="Assign">'
        "<Assign.To>"
        '<OutArgument x:TypeArguments="x:String">[content]</OutArgument>'
        "</Assign.To>"
        "<Assign.Value>"
        '<InArgument x:TypeArguments="x:String">defaultcase</InArgument>'
        "</Assign.Value>"
        "</Assign>"
        "</Switch.Default>"
        '<Assign x:Key="1" DisplayName="Assign">'
        "<Assign.To>"
        '<OutArgument x:TypeArguments="x:String">[content]</OutArgument>'
        "</Assign.To>"
        "<Assign.Value>"
        '<InArgument x:TypeArguments="x:String">case1</InArgument>'
        "</Assign.Value>"
        "</Assign>"
        "</Switch>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, SwitchNode)
    assert len(node.arms) == 2
    default_arm, case_arm = node.arms
    assert default_arm.key is None
    assert isinstance(default_arm.body[0], AssignNode)
    assert default_arm.body[0].value == Literal(value="defaultcase")
    assert case_arm.key == "1"
    assert isinstance(case_arm.body[0], AssignNode)
    assert case_arm.body[0].value == Literal(value="case1")


def test_click_selector(main_wf):
    click = main_wf.root.body[8]
    assert isinstance(click, ClickNode)
    assert click.selector is not None
    assert "notepad.exe" in click.selector
    assert "<ctrl name='Text Editor' role='editable text' />" in click.selector
    # 知見71: ClickType/MouseButton/KeyModifiersも実機XAMLの生テキストの
    # まま捕捉される(単純な左シングルクリック・修飾キー無しの実例)。
    assert click.click_type == "CLICK_SINGLE"
    assert click.mouse_button == "BTN_LEFT"
    assert click.key_modifiers == "None"
    # 知見73: `ui:Click.CursorPosition`配下の`Position`属性も捕捉される。
    assert click.cursor_position == "Center"


_UI_XMLNS = (
    'xmlns="http://schemas.microsoft.com/netfx/2009/xaml/activities" '
    'xmlns:ui="http://schemas.uipath.com/workflow/activities" '
    'xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"'
)


def test_type_into_selector_and_nullable_attrs():
    """知見110: `ui:TypeInto`。`UiPath/skills`公式リポジトリの実機保存済み
    XAML(Classicパッケージ用テストフィクスチャ)の属性構成をそのまま
    合成XMLで再現する——`ClickBeforeTyping`/`EmptyField`以外は全て
    `{x:Null}`(nullable、`None`に正規化される)。"""
    xml = (
        f"<ui:TypeInto {_UI_XMLNS} "
        'ActivateBefore="{x:Null}" AlterIfDisabled="{x:Null}" ContinueOnError="{x:Null}" '
        'DelayBefore="{x:Null}" DelayBetweenKeys="{x:Null}" DelayMS="{x:Null}" '
        'SendWindowMessages="{x:Null}" SimulateType="{x:Null}" ClickBeforeTyping="NONE" '
        'DisplayName="Type Into \'Account Number\'" EmptyField="False" Text="8891245">'
        "<ui:TypeInto.Target>"
        "<ui:Target Selector=\"&lt;wnd title='Vendor Master' /&gt;&lt;wnd ctrlid='txtAccountNumber' /&gt;\" />"
        "</ui:TypeInto.Target>"
        "</ui:TypeInto>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, TypeIntoNode)
    assert "txtAccountNumber" in node.selector
    assert node.text == Literal(value="8891245")
    assert node.empty_field == Literal(value="False")
    assert node.click_before_typing == Literal(value="NONE")
    assert node.activate_before is None
    assert node.alter_if_disabled is None
    assert node.continue_on_error is None
    assert node.delay_before is None
    assert node.delay_ms is None
    assert node.delay_between_keys is None
    assert node.send_window_messages is None
    assert node.simulate_type is None


def test_type_into_legacy_activate_attribute_name():
    """知見110: 古い(2017〜2021年頃の)サードパーティ実機XAMLでは
    `ActivateBefore`ではなく`Activate`という属性名で同じ意味の値が
    直列化されている(パッケージバージョン間のリネームと推定)。
    どちらの属性名でも`activate_before`フィールドに正規化される。"""
    xml = (
        f"<ui:TypeInto {_UI_XMLNS} "
        'Activate="False" ClickBeforeTyping="True" DisplayName="T" '
        'EmptyField="True" Text="hi">'
        "<ui:TypeInto.Target>"
        "<ui:Target Selector=\"&lt;wnd title='Notepad' /&gt;\" />"
        "</ui:TypeInto.Target>"
        "</ui:TypeInto>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, TypeIntoNode)
    assert node.activate_before == Literal(value="False")
    assert node.click_before_typing == Literal(value="True")
    assert node.empty_field == Literal(value="True")


def test_type_secure_text_reuses_type_into_node():
    """知見158: `ui:TypeSecureText`(GitHub code searchで544件ヒット
    ——`piyushagarwal08/JU-Notes`等の実機XAMLで確認)。`ui:TypeInto`
    (知見110)と属性構成が全く同じで、入力文字列の属性名のみ`Text`
    ではなく`SecureText`——意味論・コード生成が完全に同じため、
    新しいノード型を追加せず既存の`TypeIntoNode`をそのまま再利用する。"""
    xml = (
        f"<ui:TypeSecureText {_UI_XMLNS} "
        'Activate="True" DisplayName="Type Secure Text password" '
        'SecureText="[Password]">'
        "<ui:TypeSecureText.Target>"
        "<ui:Target Selector=\"&lt;ctrl automationid='pass' /&gt;\" />"
        "</ui:TypeSecureText.Target>"
        "</ui:TypeSecureText>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, TypeIntoNode)
    assert "automationid='pass'" in node.selector
    assert node.text == VbExpr(text="Password")
    assert node.activate_before == Literal(value="True")
    assert node.display_name == "Type Secure Text password"


def test_get_text_selector_and_output_binding():
    """知見111: `ui:GetText`。`UiPath/skills`公式リポジトリの実機保存済み
    XAMLの属性構成をそのまま合成XMLで再現する——`ContinueOnError`/
    `DelayMS`は`{x:Null}`(nullable)、`Text`は出力先の`VbExpr`。"""
    xml = (
        f"<ui:GetText {_UI_XMLNS} "
        'ContinueOnError="{x:Null}" DelayBefore="{x:Null}" DelayMS="{x:Null}" '
        'DisplayName="Get Text \'balance\'" Text="[balanceText]">'
        "<ui:GetText.Target>"
        "<ui:Target Selector=\"&lt;webctrl aaname='Current balance' tag='SPAN' /&gt;\" />"
        "</ui:GetText.Target>"
        "</ui:GetText>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, GetTextNode)
    assert "Current balance" in node.selector
    assert node.text == VbExpr(text="balanceText")
    assert node.delay_before is None
    assert node.delay_ms is None
    assert node.continue_on_error is None


def test_get_full_text_reuses_get_text_node():
    """知見159: `ui:GetFullText`(`GetText`とは別の活動、GitHub code
    searchで300件ヒット)。`Target`構造は同じだが、出力`Text`は属性形
    ではなくプロパティ要素形(`<ui:GetFullText.Text><OutArgument>...
    </OutArgument></ui:GetFullText.Text>`)で直列化される——同じ
    `GetTextNode`を`full_text=True`で返す。"""
    xml = (
        f"<ui:GetFullText {_UI_XMLNS} "
        'DisplayName="Get Full Text \'editable text\'" IgnoreHidden="False">'
        "<ui:GetFullText.Target>"
        "<ui:Target Selector=\"&lt;wnd title='Notepad' /&gt;\" />"
        "</ui:GetFullText.Target>"
        "<ui:GetFullText.Text>"
        '<OutArgument x:TypeArguments="ui:GenericValue">[txt]</OutArgument>'
        "</ui:GetFullText.Text>"
        "</ui:GetFullText>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, GetTextNode)
    assert node.full_text is True
    assert "Notepad" in node.selector
    assert node.text == VbExpr(text="txt")
    assert node.ignore_hidden == Literal(value="False")
    assert node.display_name == "Get Full Text 'editable text'"


def test_get_value_reuses_get_text_node():
    """知見167: `ui:GetValue`(`ui:GetText`の裏のCLR型名そのものがタグ名
    として直列化される実例、GitHub code searchで1262件ヒット)。
    `DisplayName`は常に`"Get Text '...'"`になり(`HarshadRanganathan/
    uipath-learning`等の実機XAMLで確認)、意味論が`GetText`そのものの
    ため`full_text=False`(既定)のまま同じ`GetTextNode`を返す——
    `GetFullText`とは出力プロパティ名(`Value`、`Text`ではない)のみ
    異なる。"""
    xml = (
        f"<ui:GetValue {_UI_XMLNS} "
        'DisplayName="Get Text \'text  6/6/2016\'" ContinueOnError="{x:Null}">'
        "<ui:GetValue.Target>"
        "<ui:Target Selector=\"&lt;ctrl role='text' /&gt;\" />"
        "</ui:GetValue.Target>"
        "<ui:GetValue.Value>"
        '<OutArgument x:TypeArguments="ui:GenericValue">[inv_date]</OutArgument>'
        "</ui:GetValue.Value>"
        "</ui:GetValue>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, GetTextNode)
    assert node.full_text is False
    assert "role='text'" in node.selector
    assert node.text == VbExpr(text="inv_date")
    assert node.continue_on_error is None
    assert node.display_name == "Get Text 'text  6/6/2016'"


def test_select_file_properties():
    """知見192: `ui:SelectFile`(GitHub code searchで157件ヒット)。
    実機`GSA/RPA-OSS`の`CatalogFramework/Main.xaml`で確認した
    `Filter`+`SelectedFile`(出力)の構成。"""
    xml = (
        f"<ui:SelectFile {_UI_XMLNS} DisplayName=\"Select Input File for Execution\" "
        'Filter="Excel Files (*.xls, *.xlsx)|*.xls;*.xlsx" '
        'SelectedFile="[inputFileFullAddress]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, SelectFileNode)
    assert node.filter == Literal(value="Excel Files (*.xls, *.xlsx)|*.xls;*.xlsx")
    assert node.selected_file == VbExpr(text="inputFileFullAddress")
    assert node.selected_files is None
    assert node.multiselect is None
    assert node.initial_directory is None


def test_select_folder_properties():
    """知見252: `ui:SelectFolder`(`SelectFile`(知見192)のフォルダ版、
    タグ名限定GitHub検索で211件ヒット)。実機2件
    (`cameronmcnz/uipath-tutorials`の`SelectedFolderProject/
    Main.xaml`、`rohanbaraskar/UiPath-11`の`Get_Driectory_info/
    Main.xaml`)+ground-truthいずれも一致した唯一の属性構成
    ——`SelectedFolder`(出力)のみ、`Filter`等の入力プロパティ自体が
    存在しない。"""
    xml = (
        f"<ui:SelectFolder {_UI_XMLNS} DisplayName=\"Select Folder\" "
        'SelectedFolder="[selectedFolder]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, SelectFolderNode)
    assert node.selected_folder == VbExpr(text="selectedFolder")
    assert node.display_name == "Select Folder"


def test_get_username_password_x_properties():
    """知見253: `uas:GetUsernamePasswordX`(タグ名限定GitHub検索で67件
    ヒット、`UiPath.Activities.System`名前空間)。実機2件
    (`tudor555/Best-Flight`・`adithya0414/GetEmailsWith_IMAP-
    Filtering`)で確認した構成——いずれも`CredentialsSource=
    "CredentialsManager"`+`OrchestratorCredentialName="{x:Null}"`で
    完全一致。"""
    xml = (
        f'<uas:GetUsernamePasswordX {_SYSTEM_XMLNS} '
        'OrchestratorCredentialName="{x:Null}" TimeoutInSeconds="{x:Null}" '
        'AutosubmitTimeoutSeconds="10" Credential="[gmail_Credentials]" '
        'CredentialName="UiPath: Gmail" CredentialsSource="CredentialsManager" '
        'DisplayName="Get Username/Password" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, GetUsernamePasswordXNode)
    assert node.credential == VbExpr(text="gmail_Credentials")
    assert node.credential_name == Literal(value="UiPath: Gmail")
    assert node.credentials_source == "CredentialsManager"
    assert node.orchestrator_credential_name is None
    assert node.display_name == "Get Username/Password"


def test_select_item_selector_and_alter_if_disabled():
    """知見112: `ui:SelectItem`。`UiPath/skills`公式リポジトリの実機保存済み
    XAMLの属性構成をそのまま合成XMLで再現する——`ContinueOnError`/
    `DelayAfter`/`DelayBefore`/`Items`は`{x:Null}`(nullable)、
    `AlterIfDisabled`は公式ドキュメントで確認済みの既定(`True`相当)が
    明示的な実例として現れる。design-time snapshotの`Items`子要素は
    捕捉しない(実行時には使われないため)。"""
    xml = (
        f"<ui:SelectItem {_UI_XMLNS} xmlns:scg=\"clr-namespace:System.Collections.Generic;assembly=System\" "
        'ContinueOnError="{x:Null}" DelayAfter="{x:Null}" DelayBefore="{x:Null}" '
        'Items="{x:Null}" AlterIfDisabled="True" DisplayName="Select Benefits Plan" '
        'Item="[BenefitPlan]">'
        "<ui:SelectItem.Target>"
        "<ui:Target Selector=\"&lt;webctrl id='benefitPlanDropdown' tag='SELECT' /&gt;\" />"
        "</ui:SelectItem.Target>"
        "</ui:SelectItem>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, SelectItemNode)
    assert "benefitPlanDropdown" in node.selector
    assert node.item == VbExpr(text="BenefitPlan")
    assert node.alter_if_disabled == Literal(value="True")
    assert node.delay_before is None
    assert node.delay_after is None
    assert node.continue_on_error is None


def test_select_multiple_items_properties():
    """知見262: `ui:SelectMultipleItems`(`SelectItemNode`の複数選択版、
    タグ名限定GitHub検索で11件ヒット)。実機`cecilioalvarez/uipath001`
    の`web1.xaml`で確認した構成——`MultipleItems`はVB配列リテラル、
    `.Target`は`SelectItemNode`と同じ構造。"""
    xml = (
        f"<ui:SelectMultipleItems {_UI_XMLNS} "
        'AddToSelection="{x:Null}" AlterIfDisabled="{x:Null}" '
        'ContinueOnError="{x:Null}" DelayAfter="{x:Null}" DelayBefore="{x:Null}" '
        "DisplayName=\"Select Multiple Items 'SELECT'\" "
        'MultipleItems="[{&quot;Saab&quot;,&quot;Opel&quot; }]">'
        "<ui:SelectMultipleItems.Target>"
        "<ui:Target Selector=\"&lt;webctrl name='cars' tag='SELECT' /&gt;\" />"
        "</ui:SelectMultipleItems.Target>"
        "</ui:SelectMultipleItems>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, SelectMultipleItemsNode)
    assert "cars" in node.selector
    assert node.multiple_items == VbExpr(text='{"Saab","Opel" }')
    assert node.add_to_selection is None
    assert node.alter_if_disabled is None
    assert node.continue_on_error is None
    assert node.delay_before is None
    assert node.delay_after is None


def test_ui_element_exists_selector_and_output_binding():
    """知見113: `ui:UiElementExists`(DisplayNameは「Element Exists」)。
    実機確認済みの実タグ名は`ui:ElementExists`ではなく`ui:UiElementExists`
    (公式ドキュメントの裏のCLR型名`UiPath.Core.Activities.
    UiElementExists`とも一致)。"""
    xml = (
        f"<ui:UiElementExists {_UI_XMLNS} "
        'DisplayName="Element Exists" Exists="[notepadOpened]">'
        "<ui:UiElementExists.Target>"
        "<ui:Target Selector=\"&lt;wnd title='Notepad' /&gt;\" />"
        "</ui:UiElementExists.Target>"
        "</ui:UiElementExists>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, UiElementExistsNode)
    assert "Notepad" in node.selector
    assert node.exists == VbExpr(text="notepadOpened")


def test_wait_ui_element_appear_standalone_properties():
    """知見264: `ui:WaitUiElementAppear`(DisplayNameは「Find Element」、
    タグ名限定GitHub検索で746件ヒット)。実機`piyushagarwal08/JU-Notes`
    の`UiPath/BlankProcess1/Flowchart.xaml`で確認した構成——
    `ui:AnchorBase`配下ではない完全な単独使用例。"""
    xml = (
        f"<ui:WaitUiElementAppear {_UI_XMLNS} "
        'FoundElement="{x:Null}" WaitActive="{x:Null}" WaitVisible="{x:Null}" '
        "DisplayName=\"Find Element 'FOOTER'\">"
        "<ui:WaitUiElementAppear.Target>"
        "<ui:Target Selector=\"&lt;webctrl tag='FOOTER' /&gt;\" />"
        "</ui:WaitUiElementAppear.Target>"
        "</ui:WaitUiElementAppear>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, WaitUiElementAppearNode)
    assert "FOOTER" in node.selector
    assert node.found_element is None
    assert node.wait_active is None
    assert node.wait_visible is None


def test_wait_ui_element_appear_with_wait_active_and_visible_false():
    """知見264: `HarshadRanganathan/uipath-learning`の実機XAMLで確認した
    構成——`WaitActive`/`WaitVisible`が明示的な`"False"`。"""
    xml = (
        f"<ui:WaitUiElementAppear {_UI_XMLNS} "
        'FoundElement="{x:Null}" WaitActive="False" WaitVisible="False" '
        "DisplayName=\"Anchor Find Element 'push button Close'\">"
        "<ui:WaitUiElementAppear.Target>"
        "<ui:Target Selector=\"&lt;wnd cls='Notepad' /&gt;&lt;ctrl name='Close' /&gt;\" />"
        "</ui:WaitUiElementAppear.Target>"
        "</ui:WaitUiElementAppear>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, WaitUiElementAppearNode)
    assert node.wait_active == Literal(value="False")
    assert node.wait_visible == Literal(value="False")


def test_database_connect_and_disconnect():
    """知見114: `ui:DatabaseConnect`/`ui:DatabaseDisconnect`。
    `allenlooplee/RPABook`の実機保存済みXAMLの属性構成を合成XMLで再現する。"""
    connect_xml = (
        f"<ui:DatabaseConnect {_UI_XMLNS} "
        'DatabaseConnection="[PostDbConnection]" DisplayName="Connect" '
        'ProviderName="System.Data.SQLite" '
        'ConnectionString="Data Source=db.sqlite;Version=3;" />'
    )
    connect = parse_activity(etree.fromstring(connect_xml))
    assert isinstance(connect, DatabaseConnectNode)
    assert connect.database_connection == VbExpr(text="PostDbConnection")
    assert connect.provider_name == Literal(value="System.Data.SQLite")
    assert connect.connection_string == Literal(value="Data Source=db.sqlite;Version=3;")
    assert connect.secure_connection_string is None

    disconnect_xml = (
        f"<ui:DatabaseDisconnect {_UI_XMLNS} "
        'DatabaseConnection="[PostDbConnection]" DisplayName="Disconnect" />'
    )
    disconnect = parse_activity(etree.fromstring(disconnect_xml))
    assert isinstance(disconnect, DatabaseDisconnectNode)
    assert disconnect.database_connection == VbExpr(text="PostDbConnection")


def test_execute_query_and_execute_non_query():
    """知見114: `ui:ExecuteQuery`/`ui:ExecuteNonQuery`。空の`Parameters`
    辞書(`_xkey_dict_entries`経由)も合わせて確認する。"""
    query_xml = (
        f"<ui:ExecuteQuery {_UI_XMLNS} "
        'xmlns:scg="clr-namespace:System.Collections.Generic;assembly=System" '
        'ContinueOnError="{x:Null}" TimeoutMS="{x:Null}" CommandType="Text" '
        'DataTable="[PostTable]" DisplayName="Execute Query" '
        'ExistingDbConnection="[PostDbConnection]" Sql="SELECT * FROM post">'
        "<ui:ExecuteQuery.Parameters>"
        '<scg:Dictionary x:TypeArguments="x:String, Argument" />'
        "</ui:ExecuteQuery.Parameters>"
        "</ui:ExecuteQuery>"
    )
    query = parse_activity(etree.fromstring(query_xml))
    assert isinstance(query, ExecuteQueryNode)
    assert query.sql == Literal(value="SELECT * FROM post")
    assert query.existing_db_connection == VbExpr(text="PostDbConnection")
    assert query.data_table == VbExpr(text="PostTable")
    assert query.command_type == "Text"
    assert query.parameters == {}
    assert query.continue_on_error is None
    assert query.timeout_ms is None

    non_query_xml = (
        f"<ui:ExecuteNonQuery {_UI_XMLNS} "
        'xmlns:scg="clr-namespace:System.Collections.Generic;assembly=System" '
        'ContinueOnError="{x:Null}" TimeoutMS="{x:Null}" CommandType="Text" '
        'AffectedRecords="[rows]" DisplayName="Execute Non Query" '
        'ExistingDbConnection="[PostDbConnection]" Sql="DELETE FROM post WHERE id=1">'
        "<ui:ExecuteNonQuery.Parameters>"
        '<scg:Dictionary x:TypeArguments="x:String, Argument" />'
        "</ui:ExecuteNonQuery.Parameters>"
        "</ui:ExecuteNonQuery>"
    )
    non_query = parse_activity(etree.fromstring(non_query_xml))
    assert isinstance(non_query, ExecuteNonQueryNode)
    assert non_query.sql == Literal(value="DELETE FROM post WHERE id=1")
    assert non_query.affected_records == VbExpr(text="rows")
    assert non_query.command_type == "Text"
    assert non_query.parameters == {}


def test_insert_data_table_and_bulk_insert_properties():
    """知見230: `ui:InsertDataTable`/`ui:BulkInsert`(`ExecuteQuery`/
    `ExecuteNonQuery`と同じ`UiPath.Database.Activities`)。実機
    `allenlooplee/RPABook`の`SQLiteProcess.xaml`・`andresporras3423/
    scrapingRealState`の`fincaRaiz.xaml`で確認した属性構成——
    `BulkInsert`の`TableName`はスキーマ修飾名(`"stage.datosVivienda"`)
    も実機確認済み。"""
    insert_xml = (
        f"<ui:InsertDataTable {_UI_XMLNS} "
        'AffectedRecords="{x:Null}" ContinueOnError="{x:Null}" '
        'DataTable="[PostTable]" DisplayName="Insert" '
        'ExistingDbConnection="[PostDbConnection]" TableName="post" />'
    )
    insert_node = parse_activity(etree.fromstring(insert_xml))
    assert isinstance(insert_node, InsertDataTableNode)
    assert insert_node.data_table == VbExpr(text="PostTable")
    assert insert_node.table_name == Literal(value="post")
    assert insert_node.existing_db_connection == VbExpr(text="PostDbConnection")
    assert insert_node.affected_records is None
    assert insert_node.continue_on_error is None

    bulk_xml = (
        f"<ui:BulkInsert {_UI_XMLNS} "
        'AffectedRecords="[rows]" ContinueOnError="{x:Null}" '
        'DataTable="[ExtractDataTable]" DisplayName="Bulk Insert" '
        'ExistingDbConnection="[db_conn]" TableName="stage.datosVivienda" />'
    )
    bulk_node = parse_activity(etree.fromstring(bulk_xml))
    assert isinstance(bulk_node, BulkInsertNode)
    assert bulk_node.table_name == Literal(value="stage.datosVivienda")
    assert bulk_node.affected_records == VbExpr(text="rows")


def test_database_transaction_unwraps_body_sequence():
    """知見231: `ui:DatabaseTransaction`(公式表示名「Start
    Transaction」、`InsertDataTable`/`BulkInsert`と同じ`UiPath.
    Database.Activities`)。実機`Uipathtutorials/Usecases`の
    `Beginners/DatabaseActivities.xaml`で確認した構造——
    `AttachWindow`(知見153)・`CommentOut`(知見225)と同じ
    `ActivityAction`ラップ無しの直接`Sequence`。"""
    xml = (
        f"<ui:DatabaseTransaction {_UI_XMLNS} "
        'ContinueOnError="{x:Null}" DatabaseConnection="[Con]" '
        'DisplayName="Start Transaction" UseTransaction="True">'
        "<ui:DatabaseTransaction.Body>"
        '<Sequence DisplayName="Do">'
        '<ui:ExecuteNonQuery Sql="DELETE FROM t" '
        'ExistingDbConnection="[Con]" AffectedRecords="[rows]" />'
        "</Sequence>"
        "</ui:DatabaseTransaction.Body>"
        "</ui:DatabaseTransaction>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, DatabaseTransactionNode)
    assert node.database_connection == VbExpr(text="Con")
    assert node.use_transaction == "True"
    assert len(node.body) == 1
    assert isinstance(node.body[0], ExecuteNonQueryNode)


def test_database_transaction_self_connecting_mode_properties():
    """知見231: `UseTransaction`に加え、`ConnectionString`/
    `ProviderName`での自己接続モード(実機`angelagongli/
    TheSixFootOffice`の`PullOfficeSetting.xaml`、MySQL例)も属性として
    捕捉する(コード生成側は`DatabaseConnect`同様`System.Data.SQLite`
    以外は未確認として`# TODO`へ倒す)。"""
    xml = (
        f"<ui:DatabaseTransaction {_UI_XMLNS} "
        'ContinueOnError="{x:Null}" DatabaseConnection="[DB_Connection]" '
        'ConnectionString="Host=localhost;Port=3306;Database=Office_DB;" '
        'ProviderName="MySql.Data.MySqlClient" UseTransaction="True">'
        "<ui:DatabaseTransaction.Body>"
        '<Sequence DisplayName="Do" />'
        "</ui:DatabaseTransaction.Body>"
        "</ui:DatabaseTransaction>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, DatabaseTransactionNode)
    assert node.provider_name == Literal(value="MySql.Data.MySqlClient")
    assert node.connection_string is not None


_SYSTEM_TEXT_XMLNS = (
    'xmlns="http://schemas.microsoft.com/netfx/2009/xaml/activities" '
    'xmlns:uast="clr-namespace:UiPath.Activities.System.Text;'
    'assembly=UiPath.System.Activities" '
    'xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"'
)

_SYSTEM_XMLNS = (
    'xmlns="http://schemas.microsoft.com/netfx/2009/xaml/activities" '
    'xmlns:uas="clr-namespace:UiPath.Activities.System;'
    'assembly=UiPath.System.Activities" '
    'xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"'
)


def test_extract_text_properties():
    """知見232: `uast:ExtractText`(タグ名限定GitHub検索で41件ヒット、
    知見220で発見済みだった`uast:`名前空間を初めて実装対象に採用)。
    実機`sree-hari-s/ACME-REFramework`の`Check_PDF.xaml`で確認した
    属性構成——ground-truthには無い`Result`(単数)属性を実機は常に
    使い、`FirstMatch`/`Results`(複数)は`{x:Null}`のまま。"""
    xml = (
        f"<uast:ExtractText {_SYSTEM_TEXT_XMLNS} "
        'FirstMatch="{x:Null}" Results="{x:Null}" '
        'DisplayName="Extract Text" EndingText="Check Date" '
        'ExtractBaseURLOnly="False" ExtractOptions="BetweenStrings" '
        'IgnoreDuplicates="False" MatchCase="False" '
        'Result="[out_CheckNumber]" Source="[str_PDFData]" '
        'StartingText="Check Number " />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ExtractTextNode)
    assert node.source == VbExpr(text="str_PDFData")
    assert node.starting_text == Literal(value="Check Number ")
    assert node.ending_text == Literal(value="Check Date")
    assert node.result == VbExpr(text="out_CheckNumber")
    assert node.extract_options == "BetweenStrings"
    assert node.match_case == "False"
    assert node.ignore_duplicates == "False"
    assert node.extract_base_url_only == "False"


def test_find_and_replace_standalone_properties():
    """知見279: `uast:FindAndReplace`(単独活動、discovery-fresh-
    pass-11で発見——`ModifyText`配下専用の`FindAndReplaceText
    Modification`(知見224)とは別のクラス)。実機`wan-chee-tin/
    hr-offer-letter-automation`の`Framework/Process.xaml`で確認した
    構成——同じ変数(`EmailBody`)へ`Source`/`Result`を往復させる
    文字列テンプレート置換パターン。"""
    xml = (
        f"<uast:FindAndReplace {_SYSTEM_TEXT_XMLNS} "
        'DisplayName="Find and Replace - Full Name" MatchCase="False" '
        'ReplaceWith="[CandidateFullName]" Result="[EmailBody]" '
        'Source="[EmailBody]" ValueToFind="_FullName" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, FindAndReplaceNode)
    assert node.source == VbExpr(text="EmailBody")
    assert node.value_to_find == Literal(value="_FullName")
    assert node.replace_with == VbExpr(text="CandidateFullName")
    assert node.match_case == "False"
    assert node.result == VbExpr(text="EmailBody")


def test_change_case_standalone_properties_with_upper_case():
    """知見279: `uast:ChangeCase`(単独活動、discovery-fresh-pass-11が
    `ChangeCaseOptions`属性名で再発見——`ModifyText`配下専用の
    `ToUpperLowerTextModification`(知見224)とは別のクラス)。実機
    `RajdipDuttaa/ACME_Data_Extraction`の`PDFExtraction.xaml`で確認
    した構成——`ChangeCaseOptions="UpperCase"`(`itsdevdeep/
    CPQ-Automation`で確認済みの`"LowerCase"`とは別の値を独立確認)。"""
    xml = (
        f"<uast:ChangeCase {_SYSTEM_TEXT_XMLNS} "
        'ChangeCaseOptions="UpperCase" DisplayName="Change Case: Client ID" '
        'Result="[str_ClientID]" Source="[str_ClientID]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ChangeCaseNode)
    assert node.source == VbExpr(text="str_ClientID")
    assert node.change_case_options == "UpperCase"
    assert node.result == VbExpr(text="str_ClientID")


def test_split_text_properties():
    """知見249: `uast:SplitText`(タグ名限定GitHub検索で22件ヒット、
    知見232で発見済みの`uast:`名前空間)。実機
    `liamsrowley/uipath-product-tracker`の
    `GetBrandAndLinksDictionary.xaml`で確認した構成——
    `SeparatorKey="NewLine"`時の`Separator`の実際の直列化値は
    (`ui:TextToLeftRight`の実CRLFバイトとは違い)文字そのまま
    `"NewLine"`というラベルだった。"""
    xml = (
        f"<uast:SplitText {_SYSTEM_TEXT_XMLNS} "
        'DisplayName="Split Brand Links into Enumerable" '
        'Results="[EnumerableLinks]" Separator="NewLine" '
        'SeparatorKey="NewLine" Source="[BrandLinks]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, SplitTextNode)
    assert node.source == VbExpr(text="BrandLinks")
    assert node.separator == "NewLine"
    assert node.separator_key == "NewLine"
    assert node.results == VbExpr(text="EnumerableLinks")


def test_combine_text_properties():
    """知見249: `uast:CombineText`(タグ名限定GitHub検索で12件ヒット)。
    実機`mhmdreda99/UipathProjects`の`randomweather/Main.xaml`で確認
    した構成——`SplitText`と同じ`SeparatorKey="NewLine"`→文字そのまま
    `"NewLine"`という直列化規約を2つ目の独立サンプルで再確認した。"""
    xml = (
        f"<uast:CombineText {_SYSTEM_TEXT_XMLNS} "
        'DisplayName="Combine Text" Result="[Output_all]" '
        'Separator="NewLine" SeparatorKey="NewLine" '
        'Source="[parts]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, CombineTextNode)
    assert node.source == VbExpr(text="parts")
    assert node.separator == "NewLine"
    assert node.separator_key == "NewLine"
    assert node.result == VbExpr(text="Output_all")


def test_get_last_downloaded_file_unwraps_body_sequence():
    """知見233: `ui:GetLastDownloadedFile`(公式表示名「Wait for
    Download」、タグ名限定GitHub検索で129件ヒット)。実機
    `alvaroqr14/UiPath_Ejemplo_WaitForDownload`で確認した構造——
    `ModifyText`(知見224)と同じ`ActivityAction`(`DelegateInArgument`
    無し)+`Sequence`。"""
    xml = (
        f"<ui:GetLastDownloadedFile {_UI_XMLNS} "
        'FileResource="{x:Null}" DisplayName="Wait for Download" '
        'DownloadFolder="[dlFolder]" File="[file_Studio]" '
        'IgnoreFiles="xlsx, crdownload" Timeout="30">'
        "<ui:GetLastDownloadedFile.Body>"
        "<ActivityAction>"
        '<Sequence DisplayName="Do">'
        '<ui:SendHotkey DisplayName="Esc" Key="esc" />'
        "</Sequence>"
        "</ActivityAction>"
        "</ui:GetLastDownloadedFile.Body>"
        "</ui:GetLastDownloadedFile>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, GetLastDownloadedFileNode)
    assert node.download_folder == VbExpr(text="dlFolder")
    assert node.file == VbExpr(text="file_Studio")
    assert node.timeout == Literal(value="30")
    assert node.ignore_files == Literal(value="xlsx, crdownload")
    assert node.file_resource is None
    assert len(node.body) == 1
    assert isinstance(node.body[0], SendHotkeyNode)


def test_check_true_and_check_false_properties():
    """知見234: `ui:CheckTrue`/`ui:CheckFalse`(タグ名限定GitHub検索で
    303件/33件ヒット)。実機`flindersuni/rpa-Flinders.Helpers`の
    `LoginToFlindersDashboard/Main.xaml`で確認した属性構成——
    `Expression`+`ErrorMessage`の2属性のみ。"""
    true_xml = (
        f"<ui:CheckTrue {_UI_XMLNS} "
        'DisplayName="Check True" ErrorMessage="[processMessage]" '
        'Expression="[processSuccessful]" />'
    )
    true_node = parse_activity(etree.fromstring(true_xml))
    assert isinstance(true_node, CheckTrueNode)
    assert true_node.expression == VbExpr(text="processSuccessful")
    assert true_node.error_message == VbExpr(text="processMessage")

    false_xml = (
        f"<ui:CheckFalse {_UI_XMLNS} "
        'DisplayName="Check False" '
        'ErrorMessage="A credential name must be supplied" '
        'Expression="[String.IsNullOrWhiteSpace(credentialName)]" />'
    )
    false_node = parse_activity(etree.fromstring(false_xml))
    assert isinstance(false_node, CheckFalseNode)
    assert false_node.expression == VbExpr(text="String.IsNullOrWhiteSpace(credentialName)")
    assert false_node.error_message == Literal(value="A credential name must be supplied")


_TESTING_XMLNS = (
    'xmlns="http://schemas.microsoft.com/netfx/2009/xaml/activities" '
    'xmlns:uta="clr-namespace:UiPath.Testing.Activities;'
    'assembly=UiPath.Testing.Activities" '
    'xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"'
)


def test_verify_expression_properties():
    """知見278: `uta:VerifyExpression`(discovery-fresh-pass-11で発見、
    `UiPath.Testing.Activities`パッケージ、タグ名限定GitHub検索で
    2644件ヒット)。実機`flindersuni/rpa-Flinders.Foundation`の
    `TestCases/TestDetectEnvironmentTest.xaml`(`CheckTrue`/
    `CheckFalse`と同じ作者の別リポジトリ)で確認した構成——`Result`は
    未使用(純粋なアサーション用途)、`ContinueOnFailure="True"`。"""
    xml = (
        f"<uta:VerifyExpression {_TESTING_XMLNS} "
        'KeepScreenshots="{x:Null}" ScreenshotsPath="{x:Null}" '
        'ContinueOnFailure="True" DisplayName="Verify Expression" '
        'Expression="[detectedEnvironment = &quot;test&quot;]" '
        'TakeScreenshotInCaseOfFailingAssertion="False" '
        'TakeScreenshotInCaseOfSucceedingAssertion="False" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, VerifyExpressionNode)
    assert node.expression == VbExpr(text='detectedEnvironment = "test"')
    assert node.continue_on_failure == "True"
    assert node.result is None
    assert node.take_screenshot_in_case_of_failing_assertion == "False"
    assert node.take_screenshot_in_case_of_succeeding_assertion == "False"


def test_verify_expression_with_result_bound():
    """知見278: `Result`が捕捉されている場合も確認する(合成データ、
    discovery-fresh-pass-11が報告した`VerifyExpressionWithOperator`の
    実機確認済みパターンを単純な`VerifyExpression`で再現)。"""
    xml = (
        f"<uta:VerifyExpression {_TESTING_XMLNS} "
        'ContinueOnFailure="True" Expression="[x = 1]" Result="[Passed]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, VerifyExpressionNode)
    assert node.result == VbExpr(text="Passed")


def test_verify_expression_with_operator_equality_vb_expressions():
    """知見281: `uta:VerifyExpressionWithOperator`(`VerifyExpression`
    (知見278)の姉妹活動、discovery-fresh-pass-12が深掘り——タグ名限定
    GitHub検索で約3684件ヒット)。実機`psri981/Group8-300-762`の
    `TestCases/TestGetAndAddCrewInfo.xaml`で確認した構成——
    `FirstExpression`/`SecondExpression`はVB式(`[OutputProducers]`/
    `["Antoine Fuqua"]`)、`Operator="Equality"`。"""
    xml = (
        f"<uta:VerifyExpressionWithOperator {_TESTING_XMLNS} "
        'AlternativeVerificationTitle="{x:Null}" KeepScreenshots="{x:Null}" '
        'OutputMessageFormat="{x:Null}" Result="{x:Null}" '
        'ScreenshotsPath="{x:Null}" ContinueOnFailure="True" '
        'DisplayName="Verify Expression with Operator" Operator="Equality" '
        'TakeScreenshotInCaseOfFailingAssertion="False" '
        'TakeScreenshotInCaseOfSucceedingAssertion="False">'
        "<uta:VerifyExpressionWithOperator.FirstExpression>"
        '<InArgument x:TypeArguments="x:String">[OutputDirector]</InArgument>'
        "</uta:VerifyExpressionWithOperator.FirstExpression>"
        "<uta:VerifyExpressionWithOperator.SecondExpression>"
        '<InArgument x:TypeArguments="x:String">[&quot;Antoine Fuqua&quot;]'
        "</InArgument>"
        "</uta:VerifyExpressionWithOperator.SecondExpression>"
        "</uta:VerifyExpressionWithOperator>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, VerifyExpressionWithOperatorNode)
    assert node.first_expression == VbExpr(text="OutputDirector")
    assert node.second_expression == VbExpr(text='"Antoine Fuqua"')
    assert node.operator == "Equality"
    assert node.continue_on_failure == "True"
    assert node.result is None


def test_verify_expression_with_operator_greater_than():
    """知見281: 実機`matheus-tam/CICD_Demo`の`TestCase.xaml`で確認した
    構成——`Operator="GreaterThan"`。"""
    xml = (
        f"<uta:VerifyExpressionWithOperator {_TESTING_XMLNS} "
        'ContinueOnFailure="True" Operator="GreaterThan">'
        "<uta:VerifyExpressionWithOperator.FirstExpression>"
        '<InArgument x:TypeArguments="x:Int32">[2]</InArgument>'
        "</uta:VerifyExpressionWithOperator.FirstExpression>"
        "<uta:VerifyExpressionWithOperator.SecondExpression>"
        '<InArgument x:TypeArguments="x:Int32">[1]</InArgument>'
        "</uta:VerifyExpressionWithOperator.SecondExpression>"
        "</uta:VerifyExpressionWithOperator>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, VerifyExpressionWithOperatorNode)
    assert node.first_expression == VbExpr(text="2")
    assert node.second_expression == VbExpr(text="1")
    assert node.operator == "GreaterThan"


def test_create_directory_properties():
    """知見235: `ui:CreateDirectory`(`CopyFile`/`MoveFile`/
    `CreateFile`の兄弟活動、タグ名限定GitHub検索で1760件ヒット)。
    実機`PacktPublishing/Robotic-Process-Automation-Projects`の
    `Chapter 05/Framework/TakeScreenshot.xaml`で確認した構成——
    `If.Else`内の実際に有効な実例(`CommentOut`無効化ではない)。"""
    xml = (
        f"<ui:CreateDirectory {_UI_XMLNS} "
        'ContinueOnError="{x:Null}" DisplayName="Create directory" '
        'Path="[screenshotFileInfo.DirectoryName]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, CreateDirectoryNode)
    assert node.path == VbExpr(text="screenshotFileInfo.DirectoryName")
    assert node.continue_on_error is None
    assert node.output is None


def test_merge_data_table_properties():
    """知見236: `ui:MergeDataTable`(`JoinDataTables`等と同じDataTable
    表現の延長、タグ名限定GitHub検索で319件ヒット)。実機
    `HarshadRanganathan/uipath-learning`の`Excel & Data Tables/
    Excel_Merge_Sheets_Approach_1.xaml`で確認した連鎖マージ構成。"""
    xml = (
        f"<ui:MergeDataTable {_UI_XMLNS} "
        'Destination="[dt2]" DisplayName="Merge data table" '
        'MissingSchemaAction="Add" Source="[dt1]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, MergeDataTableNode)
    assert node.destination == VbExpr(text="dt2")
    assert node.source == VbExpr(text="dt1")
    assert node.missing_schema_action == "Add"


def test_format_value_currency_number_format_provider():
    """知見237: `ui:FormatValue`(タグ名限定GitHub検索で13件ヒットと
    やや薄い)。実機`psri981/Group8-300-762`の`Main.xaml`で確認した
    `CurrencyNumberFormatProvider`構成——`CommentOut`無効化ではない
    実際に有効な実例。"""
    xml = (
        f"<ui:FormatValue {_UI_XMLNS} "
        'DisplayName="Format Value" Value="[genericVal]">'
        "<ui:FormatValue.Format>"
        '<ui:CurrencyNumberFormatProvider DecimalDigits="0" '
        'DecimalSeparator="." GroupSeparator="," Symbol="$" />'
        "</ui:FormatValue.Format>"
        "</ui:FormatValue>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, FormatValueNode)
    assert node.value == VbExpr(text="genericVal")
    assert node.format_kind == "CurrencyNumberFormatProvider"
    assert node.decimal_digits == "0"
    assert node.symbol == "$"


def test_format_value_date_time_format_provider():
    """知見237: 実機`mtayyab153/RPA`の`HBL Reporting Date Format/
    Main.xaml`で確認した`DateTimeFormatProvider`構成——`ForEachRow`
    内の実際に有効な実例(`CommentOut`無効化ではない)。"""
    xml = (
        f"<ui:FormatValue {_UI_XMLNS} "
        'DisplayName="Format Value" Value="[tes]">'
        "<ui:FormatValue.Format>"
        '<ui:DateTimeFormatProvider Pattern="dddd, dd MMMM yyyy" />'
        "</ui:FormatValue.Format>"
        "</ui:FormatValue>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, FormatValueNode)
    assert node.format_kind == "DateTimeFormatProvider"
    assert node.pattern == "dddd, dd MMMM yyyy"


def test_excel_read_range_and_write_range():
    """知見115: `ui:ExcelReadRange`/`ui:ExcelWriteRange`。`Range`の
    ネスト`InArgument`+`Literal`形(`HarshadRanganathan/uipath-learning`の
    実例)、`StartingCell`の属性直書き形(`allenlooplee/RPABook`の実例)を
    合成XMLで再現する。"""
    read_xml = (
        f"<ui:ExcelReadRange {_UI_XMLNS} "
        'AddHeaders="False" DataTable="[dt]" DisplayName="Read Range" '
        'SheetName="Sheet1">'
        "<ui:ExcelReadRange.Range>"
        '<InArgument x:TypeArguments="x:String">'
        '<Literal x:TypeArguments="x:String" Value="" />'
        "</InArgument>"
        "</ui:ExcelReadRange.Range>"
        "</ui:ExcelReadRange>"
    )
    read_node = parse_activity(etree.fromstring(read_xml))
    assert isinstance(read_node, ExcelReadRangeNode)
    assert read_node.sheet_name == "Sheet1"
    assert read_node.range == Literal(value="")
    assert read_node.add_headers == "False"
    assert read_node.data_table == VbExpr(text="dt")

    write_xml = (
        f"<ui:ExcelWriteRange {_UI_XMLNS} "
        'AddHeaders="True" DataTable="[uploadTable]" DisplayName="Write Range" '
        'SheetName="Sheet2" StartingCell="A1" />'
    )
    write_node = parse_activity(etree.fromstring(write_xml))
    assert isinstance(write_node, ExcelWriteRangeNode)
    assert write_node.sheet_name == "Sheet2"
    assert write_node.starting_cell == "A1"
    assert write_node.add_headers == "True"
    assert write_node.data_table == VbExpr(text="uploadTable")


def test_excel_append_range_properties():
    """知見117: `ui:ExcelAppendRange`。`allenlooplee/RPABook`の実機保存済み
    XAMLの属性構成をそのまま合成XMLで再現する——`AddHeaders`/
    `StartingCell`は無い(確認済み)。"""
    xml = (
        f"<ui:ExcelAppendRange {_UI_XMLNS} "
        'DataTable="[checklogTable]" DisplayName="Append Range" SheetName="Sheet1" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ExcelAppendRangeNode)
    assert node.sheet_name == "Sheet1"
    assert node.data_table == VbExpr(text="checklogTable")
    assert node.display_name == "Append Range"


def test_read_range_properties():
    """知見256: `ui:ReadRange`(`ExcelApplicationScope`配下限定の
    `ExcelReadRangeNode`とは別の、`WorkbookPath`を自分自身の属性として
    持つスコープ無し"Workbook"系活動ファミリー、タグ名限定GitHub検索で
    3904件ヒット——本調査で見つかった単独最高ヒット数)。実機
    `PacktPublishing/Robotic-Process-Automation-Projects`の
    `Chapter 02/ReadExcelRequest.xaml`で確認した属性構成——
    `WorkbookPath`は動的VB式、`Range`はネストした空文字列`Literal`形。"""
    xml = (
        f"<ui:ReadRange {_UI_XMLNS} "
        'AddHeaders="False" DataTable="[dtRequest]" DisplayName="Read Range" '
        'SheetName="Sheet1" WorkbookPath="[RequestFilePath]">'
        "<ui:ReadRange.Range>"
        '<InArgument x:TypeArguments="x:String">'
        '<Literal x:TypeArguments="x:String" Value="" />'
        "</InArgument>"
        "</ui:ReadRange.Range>"
        "</ui:ReadRange>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ReadRangeNode)
    assert node.workbook_path == VbExpr(text="RequestFilePath")
    assert node.sheet_name == Literal(value="Sheet1")
    assert node.add_headers == "False"
    assert node.range == Literal(value="")
    assert node.data_table == VbExpr(text="dtRequest")
    assert node.display_name == "Read Range"


def test_read_range_with_dynamic_sheet_name_and_null_range():
    """知見256: `mihhdu/Enhanced-REFramework`の実機XAMLで確認した
    2つ目の構成——`SheetName`が動的VB式(`"[sheet]"`)、`Range`が
    属性直書きの`{x:Null}`形(ネストしたプロパティ要素ではない)。"""
    xml = (
        f"<ui:ReadRange {_UI_XMLNS} "
        'Range="{x:Null}" AddHeaders="True" DataTable="[configTable]" '
        'DisplayName="Read range settings" SheetName="[sheet]" '
        'WorkbookPath="[in_configFile]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ReadRangeNode)
    assert node.workbook_path == VbExpr(text="in_configFile")
    assert node.sheet_name == VbExpr(text="sheet")
    assert node.add_headers == "True"
    assert node.range is None
    assert node.data_table == VbExpr(text="configTable")


def test_write_range_properties():
    """知見257: `ui:WriteRange`(`ReadRangeNode`の書き込み側、同じ
    スコープ無し"Workbook"系ファミリー、タグ名限定GitHub検索で2892件
    ヒット)。実機`piyushagarwal08/JU-Notes`の`UiPath/Data/Main.xaml`で
    確認した構成——`WorkbookPath`が角括弧無しの素のリテラルパス、
    `StartingCell`/`Password`が属性直書き。"""
    xml = (
        f"<ui:WriteRange {_UI_XMLNS} "
        'AddHeaders="False" DataTable="[ExtractDataTable]" '
        'DisplayName="Write Range" Password="{x:Null}" SheetName="Sheet1" '
        'StartingCell="A1" WorkbookPath="C:\\Users\\piyus\\Desktop\\Gujrat.xlsx" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, WriteRangeNode)
    assert node.workbook_path == Literal(value="C:\\Users\\piyus\\Desktop\\Gujrat.xlsx")
    assert node.sheet_name == Literal(value="Sheet1")
    assert node.starting_cell == Literal(value="A1")
    assert node.add_headers == "False"
    assert node.data_table == VbExpr(text="ExtractDataTable")
    assert node.display_name == "Write Range"


def test_write_range_with_dynamic_workbook_path_and_nested_starting_cell():
    """知見257: `manickakrish/Filter_ExcelDatatable`の実機XAMLで確認した
    構成——`WorkbookPath`が文字列連結を含む動的VB式
    (`DateAndTime.Now.ToString(...)`)、`StartingCell`がネストした
    空文字列`Literal`形(`ExcelWriteRangeNode`と同じ「常にA1既定へ
    倒れる」判断の対象)。"""
    xml = (
        f"<ui:WriteRange {_UI_XMLNS} "
        'AddHeaders="True" DataTable="[ExtractDataTable]" '
        'DisplayName="Write Range" SheetName="Sheet1" '
        'WorkbookPath="[&quot;Original/&quot; + DateAndTime.Now.ToString(&quot;dd_MM_yyyy&quot;) + &quot;.xlsx&quot;]">'
        "<ui:WriteRange.StartingCell>"
        '<InArgument x:TypeArguments="x:String">'
        '<Literal x:TypeArguments="x:String" Value="" />'
        "</InArgument>"
        "</ui:WriteRange.StartingCell>"
        "</ui:WriteRange>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, WriteRangeNode)
    assert node.workbook_path == VbExpr(
        text='"Original/" + DateAndTime.Now.ToString("dd_MM_yyyy") + ".xlsx"'
    )
    assert node.starting_cell == Literal(value="")
    assert node.add_headers == "True"


def test_read_cell_properties():
    """知見259: `ui:ReadCell`(`ExcelReadCellNode`の単独動作版、同じ
    スコープ無し"Workbook"系ファミリー、タグ名限定GitHub検索で53件
    ヒット)。実機`masiref/HandyML`の`HandyML_Predictor/Main.xaml`で
    確認した構成。"""
    xml = (
        f"<ui:ReadCell {_UI_XMLNS} "
        'Cell="B1" DisplayName="Model path" SheetName="HandyML_Predictor" '
        'WorkbookPath="[str_Filepath]">'
        "<ui:ReadCell.Result>"
        '<OutArgument x:TypeArguments="x:String">[str_ModelPath]</OutArgument>'
        "</ui:ReadCell.Result>"
        "</ui:ReadCell>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ReadCellNode)
    assert node.workbook_path == VbExpr(text="str_Filepath")
    assert node.sheet_name == Literal(value="HandyML_Predictor")
    assert node.cell == Literal(value="B1")
    assert node.result == VbExpr(text="str_ModelPath")


def test_write_cell_properties_with_dynamic_cell_and_literal_workbook_path():
    """知見259: `ui:WriteCell`(`ReadCellNode`の書き込み側、タグ名限定
    GitHub検索で465件ヒット)。実機`vajrang-b/UiPathIn30Days`の
    `Task15/Main.xaml`で確認した構成——`Cell`が知見119と同じ連番
    セル指定パターン、`WorkbookPath`が角括弧無しのリテラルパス。"""
    xml = (
        f"<ui:WriteCell {_UI_XMLNS} "
        'Cell="[&quot;D&quot;+(Cell_Index+2).ToString]" '
        'DisplayName="Write Cell Workbook" SheetName="Sheet1" '
        'Text="[Full_Name]" WorkbookPath="Input1.xlsx" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, WriteCellNode)
    assert node.workbook_path == Literal(value="Input1.xlsx")
    assert node.sheet_name == Literal(value="Sheet1")
    assert node.cell == VbExpr(text='"D"+(Cell_Index+2).ToString')
    assert node.text == VbExpr(text="Full_Name")


def test_read_column_properties():
    """知見268: `ui:ReadColumn`(discovery-fresh-pass-8で発見、`ReadRangeNode`
    /`ReadCellNode`と同じスコープ無し"Workbook"系ファミリー、タグ名限定
    GitHub検索で12件ヒット)。実機`CertifaiAI/rpa-insurance-fraud`の
    `workflow/ClaimFormOps/GetEachValue.xaml`で確認した構成。"""
    xml = (
        f"<ui:ReadColumn {_UI_XMLNS} "
        'DisplayName="Read Column B1" Result="[temp1]" '
        'SheetName="ClaimsForm" StartingCell="B1" WorkbookPath="[excel_path]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ReadColumnNode)
    assert node.workbook_path == VbExpr(text="excel_path")
    assert node.sheet_name == Literal(value="ClaimsForm")
    assert node.starting_cell == Literal(value="B1")
    assert node.result == VbExpr(text="temp1")
    assert node.display_name == "Read Column B1"


def test_read_row_properties_with_dynamic_sheet_name():
    """知見268: `ui:ReadRow`(`ReadColumnNode`の水平方向の鏡像、タグ名
    限定GitHub検索で11件ヒット)。実機`S1L3NTANG3L/UIPath-Mark-Splitter`の
    `Process Only/Main.xaml`で確認した構成——`SheetName`が動的VB式。"""
    xml = (
        f"<ui:ReadRow {_UI_XMLNS} "
        'DisplayName="Read studentNumbers Row" Result="[studentNumbers]" '
        'SheetName="[markSchemaSheet]" StartingCell="A2" '
        'WorkbookPath="[markSchemaPath]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ReadRowNode)
    assert node.workbook_path == VbExpr(text="markSchemaPath")
    assert node.sheet_name == VbExpr(text="markSchemaSheet")
    assert node.starting_cell == Literal(value="A2")
    assert node.result == VbExpr(text="studentNumbers")


def test_excel_write_cell_with_dynamic_cell_expression():
    """知見119: `Cell`は`PacktPublishing/
    Robotic-Process-Automation-Projects`の実機XAMLで動的な実例
    (`Cell="[&quot;B&quot;+intCounter.ToString]"`)を発見し`Expr`へ昇格
    した。"""
    xml = (
        f"<ui:ExcelWriteCell {_UI_XMLNS} "
        'Cell="[&quot;B&quot;+intCounter.ToString]" DisplayName="Write Cell" '
        'SheetName="Sheet1" Text="[strAdult]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ExcelWriteCellNode)
    assert node.cell == VbExpr(text='"B"+intCounter.ToString')
    assert node.sheet_name == "Sheet1"
    assert node.text == VbExpr(text="strAdult")
    # 知見135: `DisplayName`は当初捕捉されていなかった。
    assert node.display_name == "Write Cell"


def test_excel_read_cell_properties():
    """知見119: `ui:ExcelReadCell`(`ExcelWriteCellNode`と対になる読み取り
    側)。`.Result`はネストした`OutArgument`要素形
    (`_in_argument_property_expr`、知見115で確立した共通パーサーを
    `InArgument`以外のタグ名でも再利用できることを確認)。"""
    xml = (
        f"<ui:ExcelReadCell {_UI_XMLNS} "
        'Cell="[&quot;A&quot;+intCounter.ToString]" DisplayName="Read Cell" '
        'SheetName="Sheet1">'
        "<ui:ExcelReadCell.Result>"
        '<OutArgument x:TypeArguments="x:String">[strImagePath]</OutArgument>'
        "</ui:ExcelReadCell.Result>"
        "</ui:ExcelReadCell>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ExcelReadCellNode)
    assert node.cell == VbExpr(text='"A"+intCounter.ToString')
    assert node.sheet_name == "Sheet1"
    assert node.result == VbExpr(text="strImagePath")
    assert node.display_name == "Read Cell"


def test_excel_get_workbook_sheets_properties():
    """知見284: `ui:ExcelGetWorkbookSheets`(discovery-fresh-pass-13が
    発見、タグ名限定GitHub検索で128件ヒット)。実機`Shivamkr99/
    Sales-Report-Automation`・`Orica-4S/Capybara_Fin028_Performer_Part3`
    で確認した構成——`Sheets`はプレーン属性形(`ExcelReadCellNode.Result`
    のような`<Foo.Result>`プロパティ要素形ではない)。"""
    xml = (
        f"<ui:ExcelGetWorkbookSheets {_UI_XMLNS} "
        'DisplayName="Get Workbook Sheets" Sheets="[sheetnames]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ExcelGetWorkbookSheetsNode)
    assert node.sheets == VbExpr(text="sheetnames")
    assert node.display_name == "Get Workbook Sheets"


def test_excel_copy_sheet_same_workbook_properties():
    """知見285: `ui:ExcelCopySheet`(discovery-fresh-pass-13が発見、
    タグ名限定GitHub検索で56件ヒット)。実機`Jeehay28/rpa-uipath`の
    `02_source/02_Excel_Reports/Copy_AllSheets.xaml`で確認した
    同一ワークブック内コピーの構成——`DestinationFilePath`/
    `DestinationSheetName`はどちらも`{x:Null}`、`SheetName`はVB式。"""
    xml = (
        f"<ui:ExcelCopySheet {_UI_XMLNS} "
        'DestinationFilePath="{x:Null}" DestinationSheetName="{x:Null}" '
        'DisplayName="Copy Sheet" SheetName="[in_SheetName_01]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ExcelCopySheetNode)
    assert node.sheet_name == VbExpr(text="in_SheetName_01")
    assert node.destination_file_path is None
    assert node.destination_sheet_name is None
    assert node.display_name == "Copy Sheet"


def test_excel_copy_sheet_cross_workbook_properties():
    """知見285: discovery-fresh-pass-13の報告(「実機は常にnull」)を
    独立に再検証した結果見つけた、別ワークブックへのコピーの実機構成
    (`jaydeepsinghchouhan/AcroScholar`の`Main.xaml`)——
    `DestinationFilePath`/`DestinationSheetName`はどちらも実際の値を
    持つ(公式ドキュメント確認済みの「別ワークブックへコピー」の
    使い方)。"""
    xml = (
        f"<ui:ExcelCopySheet {_UI_XMLNS} "
        'DestinationFilePath="D:\\Output\\NewScholarship.xlsx" '
        'DestinationSheetName="Scholarship" DisplayName="Copy Sheet" '
        'SheetName="Scholarship" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ExcelCopySheetNode)
    assert node.sheet_name == Literal(value="Scholarship")
    assert node.destination_file_path == Literal(value="D:\\Output\\NewScholarship.xlsx")
    assert node.destination_sheet_name == Literal(value="Scholarship")


def test_comment_properties():
    """知見119: `ui:Comment`(`PacktPublishing/
    Robotic-Process-Automation-Projects`の実機XAMLで発見)。`Text`は常に
    生のリテラル文字列(VbExprでは無い)。"""
    xml = f'<ui:Comment {_UI_XMLNS} Text="// Attach a browser" />'
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, CommentNode)
    assert node.text == "// Attach a browser"


def test_write_line_properties():
    """知見147: `WriteLine`(.NET Workflow Foundation本体の標準活動、
    `WF_NS`——UiPath独自ではないため`ui:`接頭辞が無い)。`RealBenTen10/
    Handle-Order`等、実機検証を通じて非常に高頻度で「unknown activity」
    として素通りしていたことが判明——基本的な活動にも関わらず長らく
    未実装だった。"""
    xml = f'<WriteLine {_UI_XMLNS} DisplayName="Print it" Text="[&quot;hi&quot;]" />'
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, WriteLineNode)
    assert node.text == VbExpr(text='"hi"')
    assert node.display_name == "Print it"


def test_throw_properties():
    """知見148: `Throw`(.NET Workflow Foundation本体の標準活動、
    `WriteLine`と同じ`WF_NS`)。`Exception`属性は実機で`[New Exception(
    "message")]`という、知見148で新規対応した`New ClassName(arg)`構文が
    使われていた(`Manyakarthik/210701152-CS19P21-ARPA`)。"""
    xml = (
        f"<Throw {_UI_XMLNS} DisplayName=\"Boom\" "
        'Exception="[New Exception(&quot;boom&quot;)]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ThrowNode)
    assert node.exception == VbExpr(text='New Exception("boom")')
    assert node.display_name == "Boom"


def test_rethrow_properties():
    """知見149: `Rethrow`(.NET Workflow Foundation本体の標準活動、
    `Throw`の対になる属性無しのリーフ活動)。`Catch`ブロック内で現在
    捕捉中の例外を再発生させる定石パターン。"""
    xml = f'<Rethrow {_UI_XMLNS} DisplayName="Re-raise" />'
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, RethrowNode)
    assert node.display_name == "Re-raise"


def test_terminate_workflow_properties():
    """知見150: `TerminateWorkflow`(.NET Workflow Foundation本体の標準
    活動、`Throw`・`Rethrow`と対になる、ワークフロー全体を即座に停止する
    活動)。実機で確認した`Reason`属性(`Siva-PythonPirates/CS19P21-ARPA`
    等)に加え、`Exception`属性も同時に持つ実例(`jyjang1222/
    learning-uipath`)も確認済み——両方をパーサーで保持する。"""
    xml = (
        f"<TerminateWorkflow {_UI_XMLNS} DisplayName=\"Stop\" "
        'Reason="[&quot;fatal&quot;]" Exception="[exception]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, TerminateWorkflowNode)
    assert node.reason == VbExpr(text='"fatal"')
    assert node.exception == VbExpr(text="exception")
    assert node.display_name == "Stop"


def test_delay_properties():
    """知見151: `ui:Delay`(UiPath独自の待機活動——GitHub code searchで
    10000件超ヒットする最頻出活動の1つ)。`Duration`属性は実機確認した
    全件(`AI-Dep/AI-Antigravity`・`UiPath/skills`)で`[...]`角括弧の無い
    生の.NET TimeSpanリテラル(`"00:00:01"`等)だった。"""
    xml = f'<ui:Delay {_UI_XMLNS} DisplayName="Wait" Duration="00:00:00.500" />'
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, DelayNode)
    assert node.duration == Literal(value="00:00:00.500")
    assert node.display_name == "Wait"


def test_system_activities_delay_is_parsed_like_ui_delay():
    """既定の名前空間の `Delay`(System.Activities.Statements.Delay)も `Duration` が
    TimeSpan の同じ活動として読む(probe run 28 の `Delay Duration="00:00:01.5"`)。"""
    xml = f'<Delay {_UI_XMLNS} Duration="00:00:01.5" />'
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, DelayNode)
    assert node.duration == Literal(value="00:00:01.5")


def test_send_hotkey_properties():
    """知見152: `ui:SendHotkey`(GitHub code searchで1936件ヒットする
    `Click`/`TypeInto`と同じ基本UI Automation活動)。`KeyModifiers`は
    `.NET`の`[Flags]`列挙型のToString()直列化形式(`", "`区切り、
    `cameronmcnz/uipath-tutorials`の実機XAMLで`"Ctrl, Shift"`を確認)。"""
    xml = (
        f"<ui:SendHotkey {_UI_XMLNS} DisplayName=\"Save\" "
        'Key="s" KeyModifiers="Ctrl">'
        "<ui:SendHotkey.Target>"
        "<ui:Target Selector=\"&lt;wnd title='Notepad' /&gt;\" />"
        "</ui:SendHotkey.Target>"
        "</ui:SendHotkey>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, SendHotkeyNode)
    assert "Notepad" in node.selector
    assert node.key == Literal(value="s")
    assert node.key_modifiers == Literal(value="Ctrl")
    assert node.display_name == "Save"


def test_send_hotkey_with_no_target_has_none_selector():
    """知見152: `AI-Dep/AI-Antigravity`の実機XAMLで、`ui:SendHotkey.Target`
    自体が省略された自己終了タグ(`<ui:SendHotkey Key="esc" ... />`)を
    確認済み——現在フォーカス中のウィンドウへグローバルに送信する意味論
    と推定されるが、本パーサーでは`selector=None`として保持するのみ
    (コード生成側で`# TODO`へ倒す、未対応)。"""
    xml = f'<ui:SendHotkey {_UI_XMLNS} Key="esc" DisplayName="Close" />'
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, SendHotkeyNode)
    assert node.selector is None
    assert node.key == Literal(value="esc")


def test_hover_selector_and_cursor_position():
    """知見157: `ui:Hover`(GitHub code searchで151件ヒット)。`Click`
    (知見9)と`Target`/`CursorPosition`の構造が全く同じ(`sujan5757/
    RPAWorks`の実機XAMLで確認)——`ClickType`/`MouseButton`/
    `KeyModifiers`が無い点のみ異なる。"""
    xml = (
        f"<ui:Hover {_UI_XMLNS} DisplayName=\"Hover link\">"
        "<ui:Hover.Target>"
        "<ui:Target Selector=\"&lt;wnd app='notepad.exe' /&gt;\" />"
        "</ui:Hover.Target>"
        "<ui:Hover.CursorPosition>"
        '<ui:CursorPosition Position="Center" />'
        "</ui:Hover.CursorPosition>"
        "</ui:Hover>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, HoverNode)
    assert "notepad.exe" in node.selector
    assert node.cursor_position == "Center"
    assert node.display_name == "Hover link"


def test_activate_selector_and_properties():
    """知見162: `ui:Activate`(GitHub code searchで604件ヒット)。
    `UiPath/skills`公式リポジトリのStudio実機ground-truthコーパス+
    `Digital-RPA/MRE_B2BE`等の実機XAMLで確認した構造は`Target`+
    `DelayBefore`/`DelayMS`/`ContinueOnError`のみ——`Click`/`Hover`
    より単純で`CursorPosition`自体を持たない。"""
    xml = (
        f"<ui:Activate {_UI_XMLNS} DisplayName=\"Activate 'chrome.exe'\">"
        "<ui:Activate.Target>"
        "<ui:Target Selector=\"&lt;wnd app='chrome.exe' /&gt;\" />"
        "</ui:Activate.Target>"
        "</ui:Activate>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ActivateNode)
    assert "chrome.exe" in node.selector
    assert node.display_name == "Activate 'chrome.exe'"
    assert node.delay_before is None
    assert node.delay_ms is None
    assert node.continue_on_error is None


def test_target_selector_normalizes_x_null_to_none():
    """知見163: `_target_selector`(`Click`/`Hover`/`Activate`/`TypeInto`/
    `TypeSecureText`/`SendHotkey`/`GetText`/`GetFullText`/`SelectItem`/
    `UiElementExists`の10箇所で重複していたインライン実装を統合した
    共通ヘルパー)。`UiPath/skills`公式リポジトリのStudio実機
    ground-truthコーパス(`Activate.xaml`)で発見した`Selector=
    "{x:Null}"`(未設定)という実例——修正前は文字列`"{x:Null}"`が
    そのまま`selector`に残り、`if not node.selector:`判定を素通りして
    `# TODO: ... had no mappable attributes: {x:Null}`という紛らわしい
    文言になっていた。知見13の`{x:Null}`→`None`正規化規約に揃えた。"""
    xml = (
        f"<ui:Activate {_UI_XMLNS} DisplayName=\"Activate\">"
        "<ui:Activate.Target>"
        '<ui:Target Selector="{x:Null}" />'
        "</ui:Activate.Target>"
        "</ui:Activate>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ActivateNode)
    assert node.selector is None


@pytest.mark.parametrize("selector, expected", [
    ("[&quot;&lt;webctrl id='a' title=&quot;&quot;q&quot;&quot; /&gt;&quot;]", "<webctrl id='a' title=\"q\" />"),
    ("[&quot;&lt;webctrl id='&quot; + v + &quot;' /&gt;&quot;]", "[\"<webctrl id='\" + v + \"' />\"]"),
])
def test_constant_vb_string_selector_reads_as_static(selector, expected):
    """定数の VB 文字列だけを静的セレクタにする(連結などの式はそのまま)。"""
    xml = (f"<ui:Activate {_UI_XMLNS}><ui:Activate.Target><ui:Target Selector=\"{selector}\" />"
           "</ui:Activate.Target></ui:Activate>")
    assert parse_activity(etree.fromstring(xml)).selector == expected


def test_set_focus_reuses_activate_node():
    """知見164: `ui:SetFocus`(GitHub code searchで68件ヒット)は
    `DisplayName`が`"Set Focus '...'"`になる`Activate`の同義の別活動
    (`JoeIaquinto/UiPath-VidCreator`等の実機XAMLで確認)——属性構成が
    完全に同一(`Target`+`DelayBefore`/`DelayMS`/`ContinueOnError`)
    なため同じ`ActivateNode`を返す。"""
    xml = (
        f"<ui:SetFocus {_UI_XMLNS} DisplayName=\"Set Focus 'obs64.exe OBS'\">"
        "<ui:SetFocus.Target>"
        "<ui:Target Selector=\"&lt;wnd app='obs64.exe' /&gt;\" />"
        "</ui:SetFocus.Target>"
        "</ui:SetFocus>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ActivateNode)
    assert "obs64.exe" in node.selector
    assert node.display_name == "Set Focus 'obs64.exe OBS'"


def test_check_selector_and_action():
    """知見165: `ui:Check`(チェックボックス操作、GitHub code searchで
    805件ヒット)。実機(`PacktPublishing/Robotic-Process-Automation-
    RPA-for-Developers`・`miyaichi/UiLession`)で確認した`Action`は
    `"Check"`/`"Uncheck"`の2種、`Target`+`ContinueOnError`/
    `DelayAfter`/`DelayBefore`。"""
    xml = (
        f"<ui:Check {_UI_XMLNS} Action=\"Uncheck\" DisplayName=\"Check 'INPUT'\">"
        "<ui:Check.Target>"
        "<ui:Target Selector=\"&lt;webctrl name='lname' tag='INPUT' type='checkbox' /&gt;\" />"
        "</ui:Check.Target>"
        "</ui:Check>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, CheckNode)
    assert "checkbox" in node.selector
    assert node.action == "Uncheck"
    assert node.display_name == "Check 'INPUT'"
    assert node.delay_before is None
    assert node.delay_after is None
    assert node.continue_on_error is None


def test_highlight_selector_color_and_time():
    """知見166: `ui:Highlight`(要素の視覚的ハイライト、GitHub code
    searchで289件ヒット)。実機(`PacktPublishing/Robotic-Process-
    Automation-RPA-for-Developers`・`SuneetPatil/IRCTC-tatkal-booking`)
    で確認した属性は`Color`(`"Blue"`/`"Gold"`等)・`HighlightTime`
    (ミリ秒)+`Target`のみ——出力を一切持たない。"""
    xml = (
        f"<ui:Highlight {_UI_XMLNS} Color=\"Gold\" HighlightTime=\"1000\" "
        'DisplayName="Highlight \'TEXTAREA\'">'
        "<ui:Highlight.Target>"
        "<ui:Target Selector=\"&lt;webctrl tag='TEXTAREA' /&gt;\" />"
        "</ui:Highlight.Target>"
        "</ui:Highlight>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, HighlightNode)
    assert "TEXTAREA" in node.selector
    assert node.color == "Gold"
    assert node.highlight_time == Literal(value="1000")
    assert node.display_name == "Highlight 'TEXTAREA'"


def test_kill_process_properties():
    """知見169: `ui:KillProcess`(GitHub code searchで1514件ヒット——
    REFrameworkの標準サブワークフロー`KillAllProcesses.xaml`で多用
    される)。`Target`/`Selector`を一切持たず、`ProcessName`(実機
    確認済みの値は`"iexplore"`/`"msedge"`、`.exe`拡張子を含まない)で
    指定した名前に一致する全プロセスを終了する。実機(`piyushagarwal08/
    JU-Notes`・`vajrang-b/UiPathIn30Days`)で確認した属性構成を再現
    する。"""
    xml = (
        f"<ui:KillProcess {_UI_XMLNS} "
        'AppliesTo="{x:Null}" ContinueOnError="{x:Null}" Process="{x:Null}" '
        'DisplayName="Kill Process edge" ProcessName="msedge" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, KillProcessNode)
    assert node.process_name == Literal(value="msedge")
    assert node.display_name == "Kill Process edge"
    assert node.process is None
    assert node.applies_to is None
    assert node.continue_on_error is None


def test_get_processes_properties():
    """知見255: `ui:GetProcesses`。実機`crcnum4/UP_Underwriter_Dashboard`
    の`Framework/KillAllProcesses.xaml`で確認した`Processes`(出力)+
    `ContinueOnError`のみの構成。"""
    xml = (
        f"<ui:GetProcesses {_UI_XMLNS} "
        'ContinueOnError="{x:Null}" DisplayName="Get Processes" '
        'Processes="[processes]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, GetProcessesNode)
    assert node.processes == VbExpr(text="processes")
    assert node.continue_on_error is None
    assert node.display_name == "Get Processes"


def test_kill_process_with_process_object_and_applies_to_all():
    """知見255: 同じ`crcnum4/UP_Underwriter_Dashboard`の実機サンプルで
    発見した、`ProcessName`の代わりに`GetProcesses`の出力をループした
    `Process`オブジェクトを直接渡す構成(`AppliesTo="All"`は知見169の
    `{x:Null}`既定値と同じ意味、公式ドキュメントで確認済み)。"""
    xml = (
        f"<ui:KillProcess {_UI_XMLNS} "
        'ContinueOnError="{x:Null}" ProcessName="{x:Null}" AppliesTo="All" '
        'DisplayName="Kill Process" '
        'Process="[CType( currentProcess, System.Diagnostics.Process)]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, KillProcessNode)
    assert node.process_name is None
    assert node.process == VbExpr(
        text="CType( currentProcess, System.Diagnostics.Process)"
    )
    assert node.applies_to == Literal(value="All")
    assert node.continue_on_error is None


def test_close_tab_properties():
    """知見170: `ui:CloseTab`(GitHub code searchで782件ヒット)。
    `Target`/`Selector`を一切持たず、唯一の属性`Browser`(`UiBrowser`
    型変数参照)が`{x:Null}`の場合(ほとんどのREFramework実例)と
    動的VB式(`[firefox]`、`piyushagarwal08/JU-Notes`)の両方を確認
    済み。"""
    xml = f'<ui:CloseTab {_UI_XMLNS} Browser="{{x:Null}}" DisplayName="Close Tab" />'
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, CloseTabNode)
    assert node.browser is None
    assert node.display_name == "Close Tab"


def test_close_tab_with_browser_variable_reference():
    xml = f'<ui:CloseTab {_UI_XMLNS} Browser="[firefox]" DisplayName="Close Tab" />'
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, CloseTabNode)
    assert node.browser == VbExpr(text="firefox")


def test_refresh_browser_properties():
    """知見175: `ui:RefreshBrowser`(GitHub code searchで59件ヒット)。
    `CloseTab`(知見170)と同じ属性構成(`Browser`のみ)——実機
    `PakamTharunReddy/RPA`で確認した`{x:Null}`の実例。"""
    xml = f'<ui:RefreshBrowser {_UI_XMLNS} Browser="{{x:Null}}" DisplayName="Refresh Browser" />'
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, RefreshBrowserNode)
    assert node.browser is None
    assert node.display_name == "Refresh Browser"


def test_refresh_browser_with_browser_variable_reference():
    """実機`csut017/CrowdMarkLoad`で確認した`[browser]`の実例。"""
    xml = f'<ui:RefreshBrowser {_UI_XMLNS} Browser="[browser]" DisplayName="Refresh Browser" />'
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, RefreshBrowserNode)
    assert node.browser == VbExpr(text="browser")


def test_go_back_properties():
    """知見242: `ui:GoBack`(タグ名限定GitHub検索で88件ヒット)。
    `RefreshBrowser`(知見175)と同じ属性構成——実機
    `DfDganeshh/DomainChecker`の`Framework/Process.xaml`で確認した
    `{x:Null}`の実例。"""
    xml = f'<ui:GoBack {_UI_XMLNS} Browser="{{x:Null}}" DisplayName="Go Back" />'
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, GoBackNode)
    assert node.browser is None
    assert node.display_name == "Go Back"


def test_go_back_with_browser_variable_reference():
    """実機`piyushagarwal08/JU-Notes`の`UiPath/ACME_Testing/Main.xaml`で
    確認した変数参照の実例。"""
    xml = f'<ui:GoBack {_UI_XMLNS} Browser="[ACME]" DisplayName="Go Back" />'
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, GoBackNode)
    assert node.browser == VbExpr(text="ACME")


def test_navigate_to_with_literal_url():
    """知見242: `ui:NavigateTo`(タグ名限定GitHub検索で423件ヒット——
    8回目発見パス全体で最高の実機利用率)。実機`lin8231/762-impl`の
    `FindPHEVs.xaml`で確認した静的リテラル`Url`の実例、`Browser`は
    常に`{x:Null}`。"""
    xml = (
        f"<ui:NavigateTo {_UI_XMLNS} Browser=\"{{x:Null}}\" "
        'DisplayName="Navigate To" Url="https://www.trademe.co.nz/a/motors" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, NavigateToNode)
    assert node.browser is None
    assert node.url == Literal(value="https://www.trademe.co.nz/a/motors")


def test_navigate_to_with_vb_expression_url():
    """実機`CsKoushik9/Google-Search-using-RPA`の`GoogleSearch.xaml`で
    確認した動的VB式`Url`の実例(文字列連結)。"""
    xml = (
        f"<ui:NavigateTo {_UI_XMLNS} Browser=\"{{x:Null}}\" "
        'DisplayName="Navigate To" Url="[&quot;http://localhost/search?q=&quot;+search]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, NavigateToNode)
    assert node.url == VbExpr(text='"http://localhost/search?q="+search')


def test_get_from_clipboard_with_property_element_result():
    """知見243: `ui:GetFromClipboard`(タグ名限定GitHub検索で86件
    ヒット)。`SetToClipboard`の逆方向——実機
    `tylorbunting/P006---Update-COVID19-Dashboard`の`Main.xaml`で
    確認した構成、`Result`はプロパティ要素形
    (`<ui:GetFromClipboard.Result><OutArgument .../></...>`)、
    `TimeoutMS="{x:Null}"`。"""
    xml = (
        f"<ui:GetFromClipboard {_UI_XMLNS} TimeoutMS=\"{{x:Null}}\" "
        'DisplayName="Get From Clipboard">'
        "<ui:GetFromClipboard.Result>"
        '<OutArgument x:TypeArguments="ui:GenericValue">[var_Clipboard]</OutArgument>'
        "</ui:GetFromClipboard.Result>"
        "</ui:GetFromClipboard>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, GetFromClipboardNode)
    assert node.result == VbExpr(text="var_Clipboard")
    assert node.display_name == "Get From Clipboard"


def test_get_from_clipboard_with_nonzero_timeout():
    """実機`datasherlock/aws-workspace-login-rpa`の`Code/Get
    Authorization Code.xaml`で確認した`TimeoutMS="5000"`(非null)の
    実例——`TimeoutMS`はモデル化しないが、パース自体はその有無に
    関わらず`Result`を正しく取り出せることを確認する。"""
    xml = (
        f"<ui:GetFromClipboard {_UI_XMLNS} TimeoutMS=\"5000\" "
        'DisplayName="Get from clipboard">'
        "<ui:GetFromClipboard.Result>"
        '<OutArgument x:TypeArguments="x:String">[AuthCode]</OutArgument>'
        "</ui:GetFromClipboard.Result>"
        "</ui:GetFromClipboard>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, GetFromClipboardNode)
    assert node.result == VbExpr(text="AuthCode")


def test_close_application_selector_and_properties():
    """知見171: `ui:CloseApplication`(GitHub code searchで532件
    ヒット)。`Target`+`DisplayName`/`ContinueOnError`のみという
    `Activate`(知見162)と同じ属性構成——実機
    `allenlooplee/RPABook`(`CloseNotepad.xaml`)で確認。"""
    xml = (
        f"<ui:CloseApplication {_UI_XMLNS} DisplayName=\"Close application\">"
        "<ui:CloseApplication.Target>"
        "<ui:Target Selector=\"&lt;wnd app='notepad.exe' /&gt;\" />"
        "</ui:CloseApplication.Target>"
        "</ui:CloseApplication>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, CloseApplicationNode)
    assert "notepad.exe" in node.selector
    assert node.display_name == "Close application"
    assert node.continue_on_error is None


def test_close_application_no_selector():
    """実機`HarshadRanganathan/uipath-learning`(`Web_Recording.xaml`)で
    確認した`Selector="{x:Null}"`(未設定)のケース。"""
    xml = (
        f"<ui:CloseApplication {_UI_XMLNS} DisplayName=\"Close application\">"
        "<ui:CloseApplication.Target>"
        '<ui:Target Selector="{x:Null}" />'
        "</ui:CloseApplication.Target>"
        "</ui:CloseApplication>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, CloseApplicationNode)
    assert node.selector is None


def test_close_window_selector_and_properties():
    """知見172: `ui:CloseWindow`(GitHub code searchで276件ヒット)。
    `CloseApplication`(知見171)と同じ`close()`意味論だが、`Selector`
    をフラット属性として直接持つ「Classic」世代の活動——実機
    `Klaus-in-Tech/Ford.com-scrapper`(`CloseAllApplications.xaml`)
    等で確認。"""
    xml = (
        f"<ui:CloseWindow {_UI_XMLNS} DisplayName=\"Close Window\" "
        "Selector=\"&lt;wnd app='notepad.exe' /&gt;\" />"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, CloseWindowNode)
    assert "notepad.exe" in node.selector
    assert node.display_name == "Close Window"
    assert node.use_window is None
    assert node.continue_on_error is None


def test_close_window_selector_x_null_normalizes_to_none():
    """実機`SuneetPatil/IRCTC-tatkal-booking`(`UseWindow`使用時に
    `Selector="{x:Null}"`になる実例)で確認した正規化が必要なケース——
    `_attr`はフラット属性を生取得するだけで`{x:Null}`正規化を行わない
    ため、本パーサーで明示的に正規化する。"""
    xml = (
        f"<ui:CloseWindow {_UI_XMLNS} DisplayName=\"Close Window\" "
        'Selector="{x:Null}" '
        'UseWindow="[browser_window.Element.GetTopLevelWindow]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, CloseWindowNode)
    assert node.selector is None
    assert node.use_window == VbExpr(text="browser_window.Element.GetTopLevelWindow")


def test_maximize_window_properties():
    """知見173: `ui:MaximizeWindow`/`ui:MinimizeWindow`/`ui:RestoreWindow`。
    `Window`+`DisplayName`/`ContinueOnError`のみという同一属性構成——
    実機`PacktPublishing/Robotic-Process-Automation-Projects`等で確認。"""
    xml = f'<ui:MaximizeWindow {_UI_XMLNS} Window="{{x:Null}}" DisplayName="Maximize Window" />'
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, WindowStateNode)
    assert node.method == "maximize"
    assert node.window is None
    assert node.display_name == "Maximize Window"
    assert node.continue_on_error is None


def test_minimize_window_with_saved_window_variable_reference():
    """実機`Apress/Robotic-Process-Automation-Using-UiPath-StudioX`で
    確認した、StudioXの保存済み`Window`型変数参照を`Window`に指定する
    実例。"""
    xml = (
        f"<ui:MinimizeWindow {_UI_XMLNS} DisplayName=\"Minimize Window\" "
        'Window="[Saved.Values(Of Window)(&quot;ActiveWindow&quot;)]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, WindowStateNode)
    assert node.method == "minimize"
    assert node.window == VbExpr(text='Saved.Values(Of Window)("ActiveWindow")')


def test_restore_window_properties():
    xml = f'<ui:RestoreWindow {_UI_XMLNS} DisplayName="Restore Window" />'
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, WindowStateNode)
    assert node.method == "restore"


def test_generate_data_table_properties():
    """知見197: `ui:GenerateDataTable`(GitHub code searchで180件
    ヒット)。実機`vajrang-b/UiPathIn30Days`で確認した`CSVParsing`+
    `ColumnSeparators`+`UseColumnHeader`——ground-truthコーパスには
    無かった属性群(知見128の既存の注意を裏付ける)。"""
    xml = (
        f"<ui:GenerateDataTable {_UI_XMLNS} "
        'ColumnSizes="{x:Null}" Positions="{x:Null}" CSVParsing="False" '
        'ColumnSeparators=";" DataTable="[Out_DT]" '
        'DisplayName="Generate Data Table From Text" Input="[Out_Text]" '
        'NewLineSeparator="&#10;" UseColumnHeader="True" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, GenerateDataTableNode)
    assert node.input == VbExpr(text="Out_Text")
    assert node.data_table == VbExpr(text="Out_DT")
    assert node.column_separators == Literal(value=";")
    assert node.new_line_separator == Literal(value="\n")
    assert node.use_column_header == "True"
    assert node.csv_parsing == "False"
    assert node.positions is None
    assert node.column_sizes is None


def test_get_attribute_selector_and_properties():
    """知見174: `ui:GetAttribute`(GitHub code searchで274件ヒット)。
    `Target`+`Attribute`+`Result`+`ContinueOnError`という構成——実機
    `iamgauravjoshi/Shopping-Bot-using-RPA`で確認した`Attribute=
    "innerText"`の実例。"""
    xml = (
        f"<ui:GetAttribute {_UI_XMLNS} DisplayName=\"Get Attribute\" "
        'Attribute="innerText">'
        "<ui:GetAttribute.Result>"
        '<OutArgument x:TypeArguments="x:String">[out_Rating]</OutArgument>'
        "</ui:GetAttribute.Result>"
        "<ui:GetAttribute.Target>"
        "<ui:Target Selector=\"&lt;wnd cls='Notepad' /&gt;\" />"
        "</ui:GetAttribute.Target>"
        "</ui:GetAttribute>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, GetAttributeNode)
    assert "Notepad" in node.selector
    assert node.display_name == "Get Attribute"
    assert node.attribute == "innerText"
    assert node.result == VbExpr(text="out_Rating")
    assert node.continue_on_error is None


def test_get_password_with_flat_result_attribute():
    """知見176: `ui:GetPassword`(GitHub code searchで540件ヒット)。
    実機`Parmeetkour/RPA`・`akritimangal/AssignmentsBOT`で確認した
    フラット属性形`Result="[pw]"`。`ProtectedPassword`(DPAPI暗号化
    バイナリ)自体は本トランスパイラが扱う必要が無いため、ノードには
    保持しない。"""
    xml = (
        f"<ui:GetPassword {_UI_XMLNS} DisplayName=\"Get Password\" "
        'ProtectedPassword="AQAAANCMnd8BFdERjHoAwE/Cl" Result="[pw]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, GetPasswordNode)
    assert node.display_name == "Get Password"
    assert node.result == VbExpr(text="pw")


def test_get_password_with_no_result_captured():
    """実機`vajrang-b/UiPathIn30Days`で確認した、`Result`プロパティ
    要素が`VisualBasicReference`(通常のOutArgument直書きとは別の
    特殊な参照形)でラップされているため値を抽出できないケース——
    でっち上げず`result=None`になることを確認する。"""
    xml = (
        f"<ui:GetPassword {_UI_XMLNS} DisplayName=\"Get Password\" "
        'ProtectedPassword="AQAAANCMnd8BFdERjHoAwE/Cl">'
        "<ui:GetPassword.Result>"
        '<OutArgument x:TypeArguments="x:String">'
        '<VisualBasicReference x:TypeArguments="x:String" ExpressionText="Password" />'
        "</OutArgument>"
        "</ui:GetPassword.Result>"
        "</ui:GetPassword>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, GetPasswordNode)
    assert node.result is None


def test_get_secure_credential_properties():
    """知見248: `ui:GetSecureCredential`(タグ名限定GitHub検索で174件
    ヒット)。公式`UiPath/Community.Activities`リポジトリのREFramework
    テンプレート(`Templates/ReFrameWork/Framework/
    GetAppCredentials.xaml`)で確認した実例——`GetPasswordNode`
    (知見176、XAML自体に埋め込まれたDPAPI暗号化バイナリで永久に
    `# TODO`)とは違い、`Target`は単なる実行時のWindows資格情報
    マネージャー検索キー。"""
    xml = (
        f"<ui:GetSecureCredential {_UI_XMLNS} "
        'CredentialType="Generic" DisplayName="Get secure credential" '
        'Password="[out_Password]" PersistanceType="Enterprise" '
        'Result="[credentialFound]" Target="[in_Credential]" '
        'Username="[out_Username]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, GetSecureCredentialNode)
    assert node.target == VbExpr(text="in_Credential")
    assert node.credential_type == "Generic"
    assert node.persistance_type == "Enterprise"
    assert node.result == VbExpr(text="credentialFound")
    assert node.username == VbExpr(text="out_Username")
    assert node.password == VbExpr(text="out_Password")


def test_add_credential_properties():
    """知見248: `ui:AddCredential`(タグ名限定GitHub検索で125件ヒット)。
    同じ公式REFrameworkテンプレートで確認した実例——`Result`属性自体
    は実機サンプルに現れない。"""
    xml = (
        f"<ui:AddCredential {_UI_XMLNS} "
        'CredentialType="Generic" DisplayName="Add Credential" '
        'Password="[stringPassword]" PersistanceType="Enterprise" '
        'Target="[in_Credential]" Username="[out_Username]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, AddCredentialNode)
    assert node.target == VbExpr(text="in_Credential")
    assert node.username == VbExpr(text="out_Username")
    assert node.password == VbExpr(text="stringPassword")
    assert node.secure_password is None
    assert node.result is None


def test_request_credential_properties():
    """知見248: `ui:RequestCredential`(タグ名限定GitHub検索で123件
    ヒット)。同じ公式REFrameworkテンプレートで確認した実例——
    `GetSecureCredential`で見つからなかった場合のフォールバック
    プロンプト。"""
    xml = (
        f"<ui:RequestCredential {_UI_XMLNS} "
        'DisplayName="Request Credential" '
        'Message="[&quot;Please provide credentials&quot;]" '
        'Password="[stringPassword]" Result="[credentialFound]" '
        'Title="Hello! This is Robot" Username="[out_Username]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, RequestCredentialNode)
    assert node.title == Literal(value="Hello! This is Robot")
    assert node.message == VbExpr(text='"Please provide credentials"')
    assert node.result == VbExpr(text="credentialFound")
    assert node.username == VbExpr(text="out_Username")
    assert node.password == VbExpr(text="stringPassword")


def test_lookup_data_table_properties():
    """知見196: `ui:LookupDataTable`(GitHub code searchで197件ヒット)。
    実機`PacktPublishing/Robotic-Process-Automation-RPA-for-Developers`
    で確認した`LookupColumnName`+`LookupValue`+`TargetColumnName`+
    `CellValue`(プロパティ要素形の`OutArgument`)+`RowIndex`(flat属性)
    の構成。"""
    xml = (
        f"<ui:LookupDataTable {_UI_XMLNS} "
        'LookupColumnIndex="{x:Null}" LookupDataColumn="{x:Null}" '
        'TargetColumnIndex="{x:Null}" TargetDataColumn="{x:Null}" '
        'DataTable="[dt]" DisplayName="Lookup data table" '
        'LookupColumnName="Name" LookupValue="John Gates" '
        'RowIndex="[rowIndex]" TargetColumnName="Name">'
        "<ui:LookupDataTable.CellValue>"
        '<OutArgument x:TypeArguments="ui:GenericValue">[cellValue]</OutArgument>'
        "</ui:LookupDataTable.CellValue>"
        "</ui:LookupDataTable>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, LookupDataTableNode)
    assert node.data_table == VbExpr(text="dt")
    assert node.lookup_column_name == Literal(value="Name")
    assert node.lookup_value == Literal(value="John Gates")
    assert node.target_column_name == Literal(value="Name")
    assert node.cell_value == VbExpr(text="cellValue")
    assert node.row_index == VbExpr(text="rowIndex")
    assert node.lookup_column_index is None
    assert node.lookup_data_column is None
    assert node.target_column_index is None
    assert node.target_data_column is None


def test_sort_data_table_properties_with_order_alias_and_decending_typo():
    """知見195/206: 実機`PacktPublishing/Robotic-Process-Automation-
    RPA-for-Developers`で確認した構成——属性名`Order`(ground-truthの
    `SortOrder`とは別名)+値`"Decending"`(`"Descending"`の誤字)。"""
    xml = (
        f"<ui:SortDataTable {_UI_XMLNS} "
        'ColumnIndex="{x:Null}" DataColumn="{x:Null}" ColumnName="Age" '
        'DataTable="[dt]" DisplayName="Sort data table" '
        'Order="Decending" OutputDataTable="[dtProcessed]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, SortDataTableNode)
    assert node.data_table == VbExpr(text="dt")
    assert node.output_data_table == VbExpr(text="dtProcessed")
    assert node.column_name == Literal(value="Age")
    assert node.column_index is None
    assert node.data_column is None
    assert node.sort_order == "Decending"


def test_sort_data_table_prefers_sort_order_attribute_over_order_alias():
    """知見195/206: 実機`ShonHarsh/RPADev-S06P01-GetAndSortData-
    WindowsLegacy`では`Order`と`SortOrder`が同じ値で**両方同時に**
    直列化されていた——ground-truthの正式名`SortOrder`を優先する。"""
    xml = (
        f"<ui:SortDataTable {_UI_XMLNS} "
        'ColumnIndex="{x:Null}" DataColumn="{x:Null}" ColumnName="Name" '
        'DisplayName="Sort Data Table" Order="Ascending" '
        'SortOrder="Ascending">'
        '<ui:SortDataTable.DataTable>'
        '<InArgument x:TypeArguments="sd:DataTable">[dataTable]</InArgument>'
        "</ui:SortDataTable.DataTable>"
        '<ui:SortDataTable.OutputDataTable>'
        '<OutArgument x:TypeArguments="sd:DataTable">[dataTable]</OutArgument>'
        "</ui:SortDataTable.OutputDataTable>"
        "</ui:SortDataTable>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, SortDataTableNode)
    assert node.data_table == VbExpr(text="dataTable")
    assert node.output_data_table == VbExpr(text="dataTable")
    assert node.column_name == Literal(value="Name")
    assert node.sort_order == "Ascending"


_SCG_XMLNS = (
    'xmlns="http://schemas.microsoft.com/netfx/2009/xaml/activities" '
    'xmlns:ui="http://schemas.uipath.com/workflow/activities" '
    'xmlns:scg="clr-namespace:System.Collections.Generic;assembly=mscorlib" '
    'xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"'
)


def test_filter_data_table_properties_with_string_columns_and_no_select_columns():
    """知見207: 実機`cameronmcnz/uipath-tutorials`(`DeleteEmpty/Main.
    xaml`)で確認した構成——`Operator="EMPTY"`+`Column`が`x:Int32`型
    (列インデックス)+`Operand`無し+`SelectColumns`が単一の`<x:Null/>`
    (「未選択」のシリアライズ形、`select_columns`は空リストになる)。"""
    xml = (
        f"<ui:FilterDataTable {_SCG_XMLNS} "
        'DataTable="[ExtractDataTable]" DisplayName="Filter Data Table" '
        'FilterRowsMode="Remove" OutputDataTable="[ExtractDataTable]" '
        'SelectColumnsMode="Keep">'
        "<ui:FilterDataTable.Filters>"
        '<scg:List x:TypeArguments="ui:FilterOperationArgument" Capacity="4">'
        '<ui:FilterOperationArgument Operand="{x:Null}" BooleanOperator="And" '
        'Operator="EMPTY">'
        "<ui:FilterOperationArgument.Column>"
        '<InArgument x:TypeArguments="x:Int32">[0]</InArgument>'
        "</ui:FilterOperationArgument.Column>"
        "</ui:FilterOperationArgument>"
        "</scg:List>"
        "</ui:FilterDataTable.Filters>"
        "<ui:FilterDataTable.SelectColumns>"
        '<scg:List x:TypeArguments="InArgument" Capacity="4">'
        "<x:Null/>"
        "</scg:List>"
        "</ui:FilterDataTable.SelectColumns>"
        "</ui:FilterDataTable>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, FilterDataTableNode)
    assert node.data_table == VbExpr(text="ExtractDataTable")
    assert node.output_data_table == VbExpr(text="ExtractDataTable")
    assert node.filter_rows_mode == "Remove"
    assert node.select_columns_mode == "Keep"
    assert node.select_columns == []
    assert len(node.filters) == 1
    filt = node.filters[0]
    assert isinstance(filt, FilterOperationArgument)
    assert filt.boolean_operator == "And"
    assert filt.operator == "EMPTY"
    assert filt.column == VbExpr(text="0")
    assert filt.column_type == "x:Int32"
    assert filt.operand is None


def test_filter_data_table_properties_with_select_columns_and_multiple_filters():
    """知見207: 実機`PacktPublishing/Robotic-Process-Automation-RPA-
    for-Developers`(`Section 6/DataManipulation_DataTables.xaml`)で
    確認した構成——`Operator="GTE"`を2件`BooleanOperator="And"`で結合、
    `Column`が`x:String`型(列名)+`Operand`が`x:Double`型、
    `SelectColumns`に実際の列名3件+`OutputDataTable`が`DataTable`とは
    別の変数。"""
    xml = (
        f"<ui:FilterDataTable {_SCG_XMLNS} "
        'DataTable="[dt]" DisplayName="Filter data table" '
        'FilterRowsMode="Keep" OutputDataTable="[dtProcessed]" '
        'SelectColumnsMode="Keep">'
        "<ui:FilterDataTable.Filters>"
        '<scg:List x:TypeArguments="ui:FilterOperationArgument" Capacity="4">'
        '<ui:FilterOperationArgument BooleanOperator="And" Operator="GTE">'
        "<ui:FilterOperationArgument.Column>"
        '<InArgument x:TypeArguments="x:String">["Age"]</InArgument>'
        "</ui:FilterOperationArgument.Column>"
        "<ui:FilterOperationArgument.Operand>"
        '<InArgument x:TypeArguments="x:Double">[60.0]</InArgument>'
        "</ui:FilterOperationArgument.Operand>"
        "</ui:FilterOperationArgument>"
        '<ui:FilterOperationArgument BooleanOperator="And" Operator="GTE">'
        "<ui:FilterOperationArgument.Column>"
        '<InArgument x:TypeArguments="x:String">["Salary"]</InArgument>'
        "</ui:FilterOperationArgument.Column>"
        "<ui:FilterOperationArgument.Operand>"
        '<InArgument x:TypeArguments="x:Double">[70000.0]</InArgument>'
        "</ui:FilterOperationArgument.Operand>"
        "</ui:FilterOperationArgument>"
        "</scg:List>"
        "</ui:FilterDataTable.Filters>"
        "<ui:FilterDataTable.SelectColumns>"
        '<scg:List x:TypeArguments="InArgument" Capacity="4">'
        '<InArgument x:TypeArguments="x:String">["Name"]</InArgument>'
        '<InArgument x:TypeArguments="x:String">["Age"]</InArgument>'
        '<InArgument x:TypeArguments="x:String">["Salary"]</InArgument>'
        "</scg:List>"
        "</ui:FilterDataTable.SelectColumns>"
        "</ui:FilterDataTable>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, FilterDataTableNode)
    assert node.data_table == VbExpr(text="dt")
    assert node.output_data_table == VbExpr(text="dtProcessed")
    assert node.filter_rows_mode == "Keep"
    assert node.select_columns == [
        VbExpr(text='"Name"'),
        VbExpr(text='"Age"'),
        VbExpr(text='"Salary"'),
    ]
    assert len(node.filters) == 2
    assert node.filters[0].column == VbExpr(text='"Age"')
    assert node.filters[0].column_type == "x:String"
    assert node.filters[0].operand == VbExpr(text="60.0")
    assert node.filters[1].column == VbExpr(text='"Salary"')
    assert node.filters[1].operand == VbExpr(text="70000.0")


def test_join_data_tables_properties_with_duplicate_key_column():
    """知見208: 実機2件(`TharakaMadushankaWanshathilaka/UiPath-Demo-
    Data-Tables`・`SuatOzcan/UiPathRoboticProcessAutomation`)で確認した
    「蔵書(OverdueBooks)とユーザー(Users)を共通の'ID'列でInner結合する」
    構成——`BooleanOperator="And"`+`Operator="EQ"`+`Column1`/`Column2`
    両方`x:String`型。"""
    xml = (
        f"<ui:JoinDataTables {_SCG_XMLNS} "
        'DataTable1="[OverdueBooks]" DataTable2="[Users]" '
        'DisplayName="Join Data Tables" JoinType="Inner" '
        'OutputDataTable="[BarrowedBooks]">'
        "<ui:JoinDataTables.Arguments>"
        '<scg:List x:TypeArguments="ui:JoinOperationArgument" Capacity="4">'
        '<ui:JoinOperationArgument Operand="{x:Null}" BooleanOperator="And" '
        'Operator="EQ">'
        "<ui:JoinOperationArgument.Column1>"
        '<InArgument x:TypeArguments="x:String">["ID"]</InArgument>'
        "</ui:JoinOperationArgument.Column1>"
        "<ui:JoinOperationArgument.Column2>"
        '<InArgument x:TypeArguments="x:String">["ID"]</InArgument>'
        "</ui:JoinOperationArgument.Column2>"
        "</ui:JoinOperationArgument>"
        "</scg:List>"
        "</ui:JoinDataTables.Arguments>"
        "</ui:JoinDataTables>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, JoinDataTablesNode)
    assert node.data_table1 == VbExpr(text="OverdueBooks")
    assert node.data_table2 == VbExpr(text="Users")
    assert node.output_data_table == VbExpr(text="BarrowedBooks")
    assert node.join_type == "Inner"
    assert len(node.arguments) == 1
    arg = node.arguments[0]
    assert isinstance(arg, JoinOperationArgument)
    assert arg.boolean_operator == "And"
    assert arg.operator == "EQ"
    assert arg.column1 == VbExpr(text='"ID"')
    assert arg.column1_type == "x:String"
    assert arg.column2 == VbExpr(text='"ID"')
    assert arg.column2_type == "x:String"


def test_remove_duplicate_rows_properties():
    """知見214: 実機2件(`cameronmcnz/uipath-tutorials`の
    `DedupeExcel/Main.xaml`・`mennatullahra/UiPath-ExcelDataManipulation`)
    で確認した`DataTable`+`OutputDataTable`のみの構成——両実機とも
    `OutputDataTable`が`DataTable`と同じ変数(インプレース上書き)。"""
    xml = (
        f"<ui:RemoveDuplicateRows {_UI_XMLNS} "
        'DataTable="[input]" DisplayName="Remove Duplicate Rows" '
        'OutputDataTable="[input]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, RemoveDuplicateRowsNode)
    assert node.data_table == VbExpr(text="input")
    assert node.output_data_table == VbExpr(text="input")


def test_load_image_properties():
    """知見178: `ui:LoadImage`(GitHub code searchで58件ヒット、OCR系
    活動の入力として使われる)。実機`cameronmcnz/uipath-tutorials`で
    確認した`FileName="[file.ToString]"`+`Image="[memeImage]"`の
    実例。"""
    xml = (
        f"<ui:LoadImage {_UI_XMLNS} DisplayName=\"Load Image\" "
        'FileName="[file.ToString]" Image="[memeImage]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, LoadImageNode)
    assert node.file_name == VbExpr(text="file.ToString")
    assert node.image == VbExpr(text="memeImage")
    assert node.display_name == "Load Image"


def test_save_image_properties():
    """知見179: `ui:SaveImage`(`LoadImage`知見178の正反対)。実機
    `UiPath/Community.Activities`公式REFrameworkテンプレートで確認した
    `FileName="[io_FilePath]"`+`Image="[screenshot]"`の実例。"""
    xml = (
        f"<ui:SaveImage {_UI_XMLNS} DisplayName=\"Save screenshot\" "
        'FileName="[io_FilePath]" Image="[screenshot]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, SaveImageNode)
    assert node.file_name == VbExpr(text="io_FilePath")
    assert node.image == VbExpr(text="screenshot")
    assert node.display_name == "Save screenshot"


def test_take_screenshot_with_no_selector_properties():
    """知見179: `ui:TakeScreenshot`(`UiPath/Community.Activities`公式
    REFrameworkテンプレート)。実機で`Target`が`{x:Null}`(画面全体)の
    実例。"""
    xml = (
        f"<ui:TakeScreenshot {_UI_XMLNS} DisplayName=\"Take screenshot\" "
        'WaitBefore="{x:Null}" Screenshot="[screenshot]">'
        "<ui:TakeScreenshot.Target>"
        '<ui:Target Selector="{x:Null}" />'
        "</ui:TakeScreenshot.Target>"
        "</ui:TakeScreenshot>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, TakeScreenshotNode)
    assert node.selector is None
    assert node.wait_before is None
    assert node.screenshot == VbExpr(text="screenshot")
    assert node.display_name == "Take screenshot"


def test_take_screenshot_with_selector_properties():
    """実機`spritlesoftware/Uipath-RPA-AutomationProjects`で確認した、
    セレクタ指定の実例。"""
    xml = (
        f"<ui:TakeScreenshot {_UI_XMLNS} DisplayName=\"Take Screenshot 'Desktop'\" "
        'Screenshot="[screenShot]">'
        "<ui:TakeScreenshot.Target>"
        "<ui:Target Selector=\"&lt;wnd app='explorer.exe' cls='WorkerW' /&gt;\" />"
        "</ui:TakeScreenshot.Target>"
        "</ui:TakeScreenshot>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, TakeScreenshotNode)
    assert "WorkerW" in node.selector
    assert node.screenshot == VbExpr(text="screenShot")


def test_get_ocr_text_google_ocr_engine_properties():
    """知見180: `ui:GetOCRText`。`OCREngine`デリゲートが`ui:GoogleOCR`
    (UiPath公式ドキュメントで「Tesseract OCR」と確認済み)をラップする
    実例——実機`PacktPublishing/Robotic-Process-Automation-RPA-for-
    Developers`で確認した`Language="eng"`+`Scale="1"`の実例。"""
    xml = (
        f"<ui:GetOCRText {_UI_XMLNS} DisplayName=\"Get OCR Text\">"
        "<ui:GetOCRText.OCREngine>"
        '<ActivityFunc x:TypeArguments="sd:Image">'
        '<ActivityFunc.Argument>'
        '<DelegateInArgument x:TypeArguments="sd:Image" Name="Image" />'
        "</ActivityFunc.Argument>"
        '<ui:GoogleOCR Language="eng" Scale="1" Image="[Image]" />'
        "</ActivityFunc>"
        "</ui:GetOCRText.OCREngine>"
        "<ui:GetOCRText.Target>"
        '<ui:Target Selector="{x:Null}" />'
        "</ui:GetOCRText.Target>"
        "<ui:GetOCRText.Text>"
        '<OutArgument x:TypeArguments="ui:GenericValue">[result]</OutArgument>'
        "</ui:GetOCRText.Text>"
        "</ui:GetOCRText>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, GetOcrTextNode)
    assert node.engine_tag == "GoogleOCR"
    assert node.language == Literal(value="eng")
    assert node.scale == "1"
    assert node.text == VbExpr(text="result")
    assert node.selector is None


def test_get_ocr_text_normalizes_x_null_scale_to_none():
    """実機で確認した`Scale="{x:Null}"`——`_attr`が`{x:Null}`正規化を
    行わないフラット文字列属性(知見172と同種のバグを避ける、新しい
    `_attr_or_none`ヘルパーで対応)。"""
    xml = (
        f"<ui:GetOCRText {_UI_XMLNS} DisplayName=\"Get OCR Text\">"
        "<ui:GetOCRText.OCREngine>"
        '<ActivityFunc x:TypeArguments="sd:Image">'
        '<ActivityFunc.Argument>'
        '<DelegateInArgument x:TypeArguments="sd:Image" Name="Image" />'
        "</ActivityFunc.Argument>"
        '<ui:GoogleOCR Scale="{x:Null}" Profile="{x:Null}" Image="[Image]" />'
        "</ActivityFunc>"
        "</ui:GetOCRText.OCREngine>"
        "<ui:GetOCRText.Text>"
        '<OutArgument x:TypeArguments="ui:GenericValue">[result]</OutArgument>'
        "</ui:GetOCRText.Text>"
        "</ui:GetOCRText>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, GetOcrTextNode)
    assert node.scale is None
    assert node.profile is None


def test_get_ocr_text_with_microsoft_ocr_engine():
    """実機で確認した`ui:MicrosoftOCR`(71件ヒット、Tesseractとは別の
    エンジン)——タグ名をそのまま保持し、未確認のまま`# TODO`へ倒せる
    ようにする。"""
    xml = (
        f"<ui:GetOCRText {_UI_XMLNS} DisplayName=\"Get OCR Text\">"
        "<ui:GetOCRText.OCREngine>"
        '<ActivityFunc x:TypeArguments="sd:Image">'
        '<ActivityFunc.Argument>'
        '<DelegateInArgument x:TypeArguments="sd:Image" Name="Image" />'
        "</ActivityFunc.Argument>"
        '<ui:MicrosoftOCR Image="[Image]" />'
        "</ActivityFunc>"
        "</ui:GetOCRText.OCREngine>"
        "<ui:GetOCRText.Text>"
        '<OutArgument x:TypeArguments="ui:GenericValue">[result]</OutArgument>'
        "</ui:GetOCRText.Text>"
        "</ui:GetOCRText>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, GetOcrTextNode)
    assert node.engine_tag == "MicrosoftOCR"


def test_read_pdf_with_ocr_with_google_ocr_engine_and_all_range():
    """知見266: `ui:ReadPDFWithOCR`(タグ名限定GitHub検索で273件ヒット
    ——10回目発見パスの最後の未着手候補)。実機`vajrang-b/
    UiPathIn30Days`で確認した構成——`OCREngine`配下は`GetOcrTextNode`
    (知見180)と同じ`ActivityFunc`デリゲート構造。"""
    xml = (
        f"<ui:ReadPDFWithOCR {_UI_XMLNS} "
        'DegreeOfParallelism="-1" DisplayName="Read PDF With OCR" '
        'FileName="SamplePdf.pdf" ImageDpi="150" Range="All" '
        'Text="[OcrOutput]">'
        "<ui:ReadPDFWithOCR.OCREngine>"
        '<ActivityFunc x:TypeArguments="sd:Image, scg:IEnumerable(scg:KeyValuePair(sd1:Rectangle, x:String))">'
        "<ActivityFunc.Argument>"
        '<DelegateInArgument x:TypeArguments="sd:Image" Name="Image" />'
        "</ActivityFunc.Argument>"
        '<ui:GoogleOCR ComputeSkewAngle="False" DisplayName="Tesseract OCR" '
        'ExtractWords="False" Image="[Image]" NoopExecution="False" />'
        "</ActivityFunc>"
        "</ui:ReadPDFWithOCR.OCREngine>"
        "</ui:ReadPDFWithOCR>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ReadPDFWithOCRNode)
    assert node.engine_tag == "GoogleOCR"
    assert node.file_name == Literal(value="SamplePdf.pdf")
    assert node.range == Literal(value="All")
    assert node.image_dpi == Literal(value="150")
    assert node.text == VbExpr(text="OcrOutput")
    assert node.extract_words == "False"
    assert node.compute_skew_angle == "False"


def test_read_pdf_with_ocr_with_microsoft_ocr_engine_and_single_page_range():
    """知見266: `piyushagarwal08/JU-Notes`の実機XAMLで確認した構成——
    `ui:MicrosoftOCR`(知見180で既に別エンジンとして確認済み)+
    `Range`が単一ページ番号の静的リテラル。"""
    xml = (
        f"<ui:ReadPDFWithOCR {_UI_XMLNS} "
        'DegreeOfParallelism="-1" DisplayName="Read PDF With OCR" '
        'FileName="C:\\Scan.pdf" ImageDpi="150" Range="6" Text="[show]">'
        "<ui:ReadPDFWithOCR.OCREngine>"
        '<ActivityFunc x:TypeArguments="sd:Image, scg:IEnumerable(scg:KeyValuePair(sd:Rectangle, x:String))">'
        "<ActivityFunc.Argument>"
        '<DelegateInArgument x:TypeArguments="sd:Image" Name="Image" />'
        "</ActivityFunc.Argument>"
        '<ui:MicrosoftOCR ComputeSkewAngle="False" DisplayName="Microsoft OCR" '
        'ExtractWords="False" Image="[Image]" Text="[show]" />'
        "</ActivityFunc>"
        "</ui:ReadPDFWithOCR.OCREngine>"
        "</ui:ReadPDFWithOCR>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ReadPDFWithOCRNode)
    assert node.engine_tag == "MicrosoftOCR"
    assert node.range == Literal(value="6")


def test_add_data_row_properties():
    """知見181: `ui:AddDataRow`(GitHub code searchで2120件ヒット——
    `BuildDataTable`直後に続く定番パターン)。実機`cameronmcnz/
    uipath-tutorials`で確認した`ArrayRow="[{&quot;Hello World&quot;, -1}]"`
    の実例。"""
    xml = (
        f"<ui:AddDataRow {_UI_XMLNS} DisplayName=\"Add Data Row\" "
        'DataRow="{x:Null}" ArrayRow="[{&quot;Hello World&quot;, -1}]" '
        'DataTable="[MyDataTable]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, AddDataRowNode)
    assert node.array_row == VbExpr(text='{"Hello World", -1}')
    assert node.data_row is None
    assert node.data_table == VbExpr(text="MyDataTable")
    assert node.display_name == "Add Data Row"


def test_remove_data_row_with_row_index_properties():
    """知見182: `ui:RemoveDataRow`(`AddDataRow`知見181の正反対)。実機
    `samaypatel27/Stock-Market-Scrapper`で確認した`RowIndex="0"`
    (読み込んだヘッダー行を削除する定番パターン)の実例。"""
    xml = (
        f"<ui:RemoveDataRow {_UI_XMLNS} DisplayName=\"Removes Heading row\" "
        'Row="{x:Null}" RowIndex="0" DataTable="[read2_dt]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, RemoveDataRowNode)
    assert node.data_table == VbExpr(text="read2_dt")
    assert node.row is None
    assert node.row_index == Literal(value="0")
    assert node.display_name == "Removes Heading row"


def test_remove_data_row_with_row_properties():
    """実機`UiPath-Services/OrchestratorManager`で確認した、複雑なLINQ式
    `Row`の実例。"""
    xml = (
        f"<ui:RemoveDataRow {_UI_XMLNS} DisplayName=\"Remove Data Row\" "
        'RowIndex="{x:Null}" DataTable="[io_UsersData]" '
        'Row="[io_UsersData.AsEnumerable().Where(Function(Row) Convert.ToInt64(Row(&quot;ID&quot;)) = UserID).First()]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, RemoveDataRowNode)
    assert node.row_index is None
    assert "AsEnumerable" in node.row.text


def test_get_row_item_with_column_name_properties():
    """知見183: `ui:GetRowItem`(実機6件全てが`ColumnName`を使用)。
    実機`cameronmcnz/uipath-tutorials`で確認した
    `ColumnName="lastname"`の実例。"""
    xml = (
        f"<ui:GetRowItem {_UI_XMLNS} DisplayName=\"Get Row Item\" "
        'Column="{x:Null}" ColumnIndex="{x:Null}" ColumnName="lastname" '
        'Row="[row]">'
        "<ui:GetRowItem.Value>"
        '<OutArgument x:TypeArguments="x:String">[output]</OutArgument>'
        "</ui:GetRowItem.Value>"
        "</ui:GetRowItem>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, GetRowItemNode)
    assert node.row == VbExpr(text="row")
    assert node.column_name == Literal(value="lastname")
    assert node.column_index is None
    assert node.column is None
    assert node.value == VbExpr(text="output")


def test_update_row_item_with_column_name_properties():
    """知見216: `ui:UpdateRowItem`(`GetRowItem`の対になる書き込み側)。
    実機`Andrew-SOA/Loan_Approval`で確認した
    `ColumnName="Loan Approved"`+`Value="[&quot;Yes&quot;]"`の実例。"""
    xml = (
        f"<ui:UpdateRowItem {_UI_XMLNS} "
        'ColumnIndex="{x:Null}" ColumnName="Loan Approved" '
        'DisplayName="Update Row Item Loan Approved" Row="[i_DataRow]" '
        'Value="[&quot;Yes&quot;]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, UpdateRowItemNode)
    assert node.row == VbExpr(text="i_DataRow")
    assert node.column_name == Literal(value="Loan Approved")
    assert node.column_index is None
    assert node.column is None
    assert node.value == VbExpr(text='"Yes"')


_COMPRESSION_XMLNS = (
    'xmlns="http://schemas.microsoft.com/netfx/2009/xaml/activities" '
    'xmlns:uascw="clr-namespace:UiPath.Activities.System.Compression.'
    'Workflow;assembly=UiPath.System.Activities" '
    'xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"'
)


def test_extract_files_properties():
    """知見217: `uascw:ExtractFiles`(`UiPath.System.Activities`
    パッケージ内だが`ui:`とは別の名前空間)。実機
    `duyphat2003/Working-with-files-and-folders_Practice-solution`で
    確認した構成——`Content`/`File`/`DestinationFolderInfo`/
    `Password`は常に`{x:Null}`。"""
    xml = (
        f"<uascw:ExtractFiles {_COMPRESSION_XMLNS} "
        'Content="{x:Null}" DestinationFolderInfo="{x:Null}" '
        'File="{x:Null}" Password="{x:Null}" CodePage="Default" '
        'DestinationFolder="[ExtractedFolderPath]" '
        'DisplayName="Unzip Input File" ExtractToADedicatedFolder="False" '
        'FileToExtract="[InputFilePath]" SkipUnsupportedFiles="False" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ExtractFilesNode)
    assert node.file_to_extract == VbExpr(text="InputFilePath")
    assert node.destination_folder == VbExpr(text="ExtractedFolderPath")
    assert node.code_page == "Default"
    assert node.extract_to_a_dedicated_folder == "False"
    assert node.skip_unsupported_files == "False"
    assert node.content is None
    assert node.file is None
    assert node.destination_folder_info is None
    assert node.password is None


def test_compress_files_properties_with_folder_content():
    """知見218: `uascw:CompressFiles`(`ExtractFiles`と同じ名前空間)。
    実機`Apress/Robotic-Process-Automation-Using-UiPath-StudioX`の
    `Chapter_9_CompressedFileActivtiesExercise`で確認した構成——
    `ContentToArchive`にフォルダパス1件、`Password`/
    `ResourcesToArchive`/`CompressedResource`は常に`{x:Null}`、
    `EncryptionAlgorithm`/`SecurePassword`/
    `AllowDuplicateContentNames`は実機XAMLに属性自体が無い。"""
    xml = (
        '<uascw:CompressFiles '
        'xmlns="http://schemas.microsoft.com/netfx/2009/xaml/activities" '
        'xmlns:uascw="clr-namespace:UiPath.Activities.System.Compression.'
        'Workflow;assembly=UiPath.System.Activities" '
        'xmlns:scg="clr-namespace:System.Collections.Generic;'
        'assembly=mscorlib" '
        'xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml" '
        'Password="{x:Null}" CodePage="Default" '
        'CompressedFileName="C:\\out.zip" CompressionLevel="Normal" '
        'DisplayName="Compress/Zip Files" OverrideExistingFile="True">'
        "<uascw:CompressFiles.ContentToArchive>"
        '<scg:List x:TypeArguments="InArgument(x:String)" Capacity="4">'
        '<InArgument x:TypeArguments="x:String">C:\\MoveForward</InArgument>'
        "</scg:List>"
        "</uascw:CompressFiles.ContentToArchive>"
        "</uascw:CompressFiles>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, CompressFilesNode)
    assert node.content_to_archive == [Literal(value="C:\\MoveForward")]
    assert node.compressed_file_name == Literal(value="C:\\out.zip")
    assert node.code_page == "Default"
    assert node.compression_level == "Normal"
    assert node.override_existing_file == "True"
    assert node.password is None
    assert node.secure_password is None
    assert node.encryption_algorithm is None
    assert node.allow_duplicate_content_names is None


def test_clear_data_table_properties():
    """知見184: `ui:ClearDataTable`(GitHub code searchで225件ヒット)。
    実機`jeffdnganga/DSRIncentivesPostingPerformer`で確認した
    `DataTable="[dt_invoicePostingResults]"`の実例——`DataTable`のみの
    最も単純な構成。"""
    xml = (
        f"<ui:ClearDataTable {_UI_XMLNS} DisplayName=\"Clear Data Table\" "
        'DataTable="[dt]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ClearDataTableNode)
    assert node.data_table == VbExpr(text="dt")
    assert node.display_name == "Clear Data Table"


def test_output_data_table_properties():
    """知見184: `ui:OutputDataTable`(GitHub code searchで894件ヒット)。
    実機`vajrang-b/UiPathIn30Days`で確認した`Text="[Out_Str]"`の
    実例。"""
    xml = (
        f"<ui:OutputDataTable {_UI_XMLNS} DisplayName=\"Output Data Table\" "
        'DataTable="[Out_DT]" Text="[Out_Str]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, OutputDataTableNode)
    assert node.data_table == VbExpr(text="Out_DT")
    assert node.text == VbExpr(text="Out_Str")


def test_add_data_column_properties():
    """知見198: `ui:AddDataColumn`(GitHub code searchで856件ヒット)。
    実機`HarshadRanganathan/uipath-learning`で確認した`AllowDBNull`/
    `AutoIncrement`/`MaxLength`/`Unique`が明示的な値を持つ実例。"""
    xml = (
        f"<ui:AddDataColumn {_UI_XMLNS} x:TypeArguments=\"x:Object\" "
        'Column="{x:Null}" DefaultValue="{x:Null}" AllowDBNull="True" '
        'AutoIncrement="False" ColumnName="C" DataTable="[dt]" '
        'DisplayName="Add data column" MaxLength="100" Unique="False" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, AddDataColumnNode)
    assert node.data_table == VbExpr(text="dt")
    assert node.column_name == Literal(value="C")
    assert node.allow_db_null == "True"
    assert node.auto_increment == "False"
    assert node.unique == "False"
    assert node.column is None
    assert node.default_value is None


def test_remove_data_column_properties():
    """知見198: `ui:RemoveDataColumn`(GitHub code searchで273件
    ヒット、`AddDataColumn`の正反対)。実機`cameronmcnz/uipath-
    tutorials`で確認した実例。"""
    xml = (
        f"<ui:RemoveDataColumn {_UI_XMLNS} Column=\"{{x:Null}}\" "
        'ColumnIndex="{x:Null}" ColumnName="firstname" '
        'DataTable="[input]" DisplayName="Remove Data Column" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, RemoveDataColumnNode)
    assert node.data_table == VbExpr(text="input")
    assert node.column_name == Literal(value="firstname")
    assert node.column is None
    assert node.column_index is None


def test_read_csv_file_properties():
    """知見185: `ui:ReadCsvFile`(`UiPath.Excel.Activities`名前空間、
    GitHub code searchで657件ヒット)。実機`HarshadRanganathan/
    uipath-learning`で確認した`FilePath="[csvpath]"`の実例。"""
    xml = (
        f"<ui:ReadCsvFile {_UI_XMLNS} DisplayName=\"Read CSV\" "
        'Encoding="{x:Null}" FilePath="[csvpath]" DataTable="[dataTable]" '
        'Delimitator="Comma" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ReadCsvFileNode)
    assert node.file_path == VbExpr(text="csvpath")
    assert node.data_table == VbExpr(text="dataTable")
    assert node.delimitator == "Comma"
    assert node.encoding is None
    assert node.path_resource is None


def test_read_pdf_text_with_range_all():
    """知見199: `ui:ReadPDFText`(GitHub code searchで539件ヒット)。
    実機`marcelocruzrpa/uipath-ai-skills`で確認した`Range="All"`の
    実例。"""
    xml = (
        f"<ui:ReadPDFText {_UI_XMLNS} PreserveFormatting=\"{{x:Null}}\" "
        'DisplayName="Read PDF Text" FileName="[CurrentFile.FullName]" '
        'Range="All" Text="[strInvoiceText]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ReadPdfTextNode)
    assert node.file_name == VbExpr(text="CurrentFile.FullName")
    assert node.text == VbExpr(text="strInvoiceText")
    assert node.range == Literal(value="All")
    assert node.preserve_formatting is None


def test_read_pdf_text_with_single_page_range():
    """知見199: 実機`PacktPublishing/Robotic-Process-Automation-RPA-
    for-Developers`で確認した単一ページ番号`Range="2"`の実例。"""
    xml = (
        f"<ui:ReadPDFText {_UI_XMLNS} DisplayName=\"Read PDF Text\" "
        'FileName="inputs/PDF/RPA.pdf" Range="2" Text="[pdfText]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ReadPdfTextNode)
    assert node.range == Literal(value="2")


_PDF_XMLNS = 'xmlns:upap="clr-namespace:UiPath.PDF.Activities.PDF;assembly=UiPath.PDF.Activities"'


def test_get_pdf_page_count_properties():
    """知見200: `GetPDFPageCount`(`upap:`名前空間——知見193で発見した
    `clr-namespace:UiPath.PDF.Activities.PDF;assembly=UiPath.PDF.
    Activities`)。実機`vajrang-b/UiPathIn30Days`で確認した実例。"""
    xml = (
        f"<upap:GetPDFPageCount {_PDF_XMLNS} "
        'DisplayName="Get PDF Page Count" FileName="Sample PDF file.pdf" '
        'PageCount="[Pdf_PageCount1]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, GetPdfPageCountNode)
    assert node.file_name == Literal(value="Sample PDF file.pdf")
    assert node.page_count == VbExpr(text="Pdf_PageCount1")


def test_extract_pdf_page_range_properties():
    """知見200: `ExtractPDFPageRange`(`GetPDFPageCount`と同じ`upap:`
    名前空間)。実機`vajrang-b/UiPathIn30Days`で確認した
    `Range="8-22"`の実例。"""
    xml = (
        f"<upap:ExtractPDFPageRange {_PDF_XMLNS} "
        'DisplayName="Extract PDF Page Range" FileName="Sample PDF file.pdf" '
        'OutputFileName="Sample PDF file pages 8 to 22.pdf" Range="8-22" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ExtractPdfPageRangeNode)
    assert node.file_name == Literal(value="Sample PDF file.pdf")
    assert node.output_file_name == Literal(value="Sample PDF file pages 8 to 22.pdf")
    assert node.range == Literal(value="8-22")


def test_join_pdf_properties():
    """知見201: `JoinPDF`(`GetPDFPageCount`/`ExtractPDFPageRange`
    知見200と同じ`upap:`名前空間)。実機`vajrang-b/UiPathIn30Days`で
    確認したVB.NET配列リテラル構文の`FileList`の実例。"""
    xml = (
        f"<upap:JoinPDF {_PDF_XMLNS} DisplayName=\"Join PDF Files\" "
        'FileList="[{&quot;PDF Sample2.pdf&quot;,&quot;Sample PDF file.pdf&quot;}]" '
        'OutputFileName="Combined PDF File.pdf" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, JoinPdfNode)
    assert node.file_list == VbExpr(text='{"PDF Sample2.pdf","Sample PDF file.pdf"}')
    assert node.output_file_name == Literal(value="Combined PDF File.pdf")


def test_export_pdf_page_as_image_properties_with_dynamic_page_number():
    """知見209: `ExportPDFPageAsImage`(`GetPDFPageCount`/
    `ExtractPDFPageRange`/`JoinPDF`知見200・201と同じ`upap:`名前空間)。
    実機`Sundsvallskommun/RPA_Sammanstallning-av-PDF`(実在のスウェーデン
    自治体のRPAリポジトリ)で確認した構成——`PageNumber`が動的な
    `[Index]`、`OutputFileName`が文字列連結式。"""
    xml = (
        f"<upap:ExportPDFPageAsImage {_PDF_XMLNS} "
        'DisplayName="Export PDF Page As Image" FileName="[FilePathPDF]" '
        'ImageDpi="150" OutputFileName="[TempMergeFolderPath + '
        "&quot;tempImage&quot; + Index.ToString + &quot;.jpeg&quot;]\" "
        'PageNumber="[Index]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ExportPdfPageAsImageNode)
    assert node.file_name == VbExpr(text="FilePathPDF")
    assert node.output_file_name == VbExpr(
        text='TempMergeFolderPath + "tempImage" + Index.ToString + ".jpeg"'
    )
    assert node.page_number == VbExpr(text="Index")
    assert node.image_dpi == "150"


def test_export_pdf_page_as_image_properties_with_literal_page_number():
    """知見209: 実機`vajrang-b/UiPathIn30Days`で確認した、全て静的な
    リテラル属性の構成。"""
    xml = (
        f"<upap:ExportPDFPageAsImage {_PDF_XMLNS} "
        'DisplayName="PDF Document to image" FileName="sample.pdf" '
        'ImageDpi="150" OutputFileName="Output\\pdfimage.png" '
        'PageNumber="1" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ExportPdfPageAsImageNode)
    assert node.file_name == Literal(value="sample.pdf")
    assert node.output_file_name == Literal(value="Output\\pdfimage.png")
    assert node.page_number == Literal(value="1")
    assert node.image_dpi == "150"


def test_extract_images_from_pdf_properties():
    """知見209: `ExtractImagesFromPDF`(`ExportPDFPageAsImage`等と同じ
    `upap:`名前空間)。実機`vajrang-b/UiPathIn30Days`で確認した構成
    ——`ImageExtension`属性は一度も確認できなかった。"""
    xml = (
        f"<upap:ExtractImagesFromPDF {_PDF_XMLNS} "
        'DisplayName="Extract Images From PDF document" '
        'FileName="SamplePdf1_12mb_6pages (1).pdf" OutputFolderName="Output" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ExtractImagesFromPdfNode)
    assert node.file_name == Literal(value="SamplePdf1_12mb_6pages (1).pdf")
    assert node.output_folder_name == Literal(value="Output")
    assert node.image_extension is None


def test_manage_pdf_password_with_new_owner_password():
    """知見202: `ManagePDFPassword`(`GetPDFPageCount`/
    `ExtractPDFPageRange`/`JoinPDF`知見200・201と同じ`upap:`名前空間)。
    実機`vajrang-b/UiPathIn30Days`で確認した`NewOwnerPassword`単独
    使用の実例。"""
    xml = (
        f"<upap:ManagePDFPassword {_PDF_XMLNS} "
        'DisplayName="Manage PDF Password" '
        'FileName="SamplePdf1_12mb_6pages (1).pdf" NewOwnerPassword="1234" '
        'OutputFileName="output\\password.pdf" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ManagePdfPasswordNode)
    assert node.file_name == Literal(value="SamplePdf1_12mb_6pages (1).pdf")
    assert node.new_owner_password == Literal(value="1234")
    assert node.new_user_password is None
    assert node.old_user_password is None
    assert node.old_owner_password is None


def test_manage_pdf_password_with_new_user_password():
    """知見202: 実機`vajrang-b/UiPathIn30Days`で確認した
    `NewUserPassword`単独使用の実例。"""
    xml = (
        f"<upap:ManagePDFPassword {_PDF_XMLNS} "
        'DisplayName="Manage PDF Password for security for current file." '
        'FileName="SamplePdf1_12mb_6pages (1).pdf" NewUserPassword="1234" '
        'OutputFileName="Output\\password.pdf" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ManagePdfPasswordNode)
    assert node.new_user_password == Literal(value="1234")
    assert node.new_owner_password is None


def test_write_csv_file_properties():
    """知見185: `ui:WriteCsvFile`(`ReadCsvFile`の正反対)。実機
    `allenlooplee/RPABook`で確認した実例。"""
    xml = (
        f"<ui:WriteCsvFile {_UI_XMLNS} DisplayName=\"Write CSV\" "
        'Encoding="{x:Null}" AddHeaders="True" DataTable="[TestData]" '
        'Delimitator="Comma" FilePath="out.csv" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, WriteCsvFileNode)
    assert node.file_path == Literal(value="out.csv")
    assert node.data_table == VbExpr(text="TestData")
    assert node.add_headers == "True"
    assert node.delimitator == "Comma"


def test_append_csv_file_properties():
    """知見272: `ui:AppendCsvFile`(`WriteCsvFile`(知見185)の追記側、
    discovery-fresh-pass-9で「未実装」として発見、タグ名限定GitHub
    検索で48件ヒット)。実機`piyushagarwal08/JU-Notes`の`UiPath/
    Vendor_Certification/Process.xaml`で確認した構成——`AddHeaders`/
    `ShouldQuote`属性は無い(ground-truthで確認済み)。"""
    xml = (
        f"<ui:AppendCsvFile {_UI_XMLNS} DisplayName=\"Append To CSV\" "
        'Encoding="{x:Null}" DataTable="[dtAppend]" '
        'Delimitator="Comma" FilePath="Data\\vendor.csv" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, AppendCsvFileNode)
    assert node.file_path == Literal(value="Data\\vendor.csv")
    assert node.data_table == VbExpr(text="dtAppend")
    assert node.delimitator == "Comma"
    assert node.encoding is None


def test_deserialize_xml_properties():
    """知見228: `ui:DeserializeXml`(`UiPath.WebAPI.Activities`
    名前空間だがタグは`ui:`、タグ名限定GitHub検索で54件ヒット)。実機
    `Sundsvallskommun/RPA-openeplatformapi`の`Get Case Status.xaml`で
    確認した構成——`XMLString`+`XMLDocument`のプレーンな属性2つ。"""
    xml = (
        f"<ui:DeserializeXml {_UI_XMLNS} DisplayName=\"Deserialize XML\" "
        'XMLDocument="[ResultAsXMLDocument]" XMLString="[ResultString]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, DeserializeXmlNode)
    assert node.xml_string == VbExpr(text="ResultString")
    assert node.xml_document == VbExpr(text="ResultAsXMLDocument")


def test_execute_xpath_properties():
    """知見228: `ui:ExecuteXPath`(`DeserializeXml`の兄弟活動、タグ名
    限定GitHub検索で31件ヒット)。実機`Sundsvallskommun/
    RPA-openeplatformapi`で確認した「`string()`ラップされたXPath式で
    単一文字列を抜き出す」定番用途——`XMLString`は`{{x:Null}}`のまま
    `ExistingXML`だけが使われる構成。"""
    xml = (
        f'<ui:ExecuteXPath {_UI_XMLNS} XMLString="{{x:Null}}" '
        'DisplayName="Execute XPath" ExistingXML="[ResultAsXMLDocument]" '
        'Result="[statusName]" XPathExpression="string(//Status/name)" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ExecuteXPathNode)
    assert node.xml_string is None
    assert node.existing_xml == VbExpr(text="ResultAsXMLDocument")
    assert node.xpath_expression == Literal(value="string(//Status/name)")
    assert node.result == VbExpr(text="statusName")


def test_get_xml_node_attributes_properties():
    """知見280: `ui:GetXMLNodeAttributes`(discovery-fresh-pass-11で
    発見、`DeserializeXml`/`ExecuteXPath`と同じ`UiPath.WebAPI.
    Activities`名前空間、タグ名限定GitHub検索で5件ヒットのみだが実機
    2件で確認済み)。実機`fc205/DependencyViewer`の
    `ProcessPackage.xaml`で確認した構成——`Attributes`(出力)+
    `ExistingXMLNode`(入力)の2属性のみ。"""
    xml = (
        f"<ui:GetXMLNodeAttributes {_UI_XMLNS} "
        'DisplayName="Get XML Node Attributes" '
        'Attributes="[aDependencyAttributes]" ExistingXMLNode="[dependency]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, GetXMLNodeAttributesNode)
    assert node.attributes == VbExpr(text="aDependencyAttributes")
    assert node.existing_xml_node == VbExpr(text="dependency")


def test_invoke_powershell_properties():
    """知見186: `ui:InvokePowerShell`(GitHub code searchで337件
    ヒット)。実機`nestorzamili/RPA-Grafana-Kibana`で確認した
    `PowerShellProcess="PowerShellCore"`+空の`Parameters`/
    `PowerShellVariables`の実例。"""
    xml = (
        f"<ui:InvokePowerShell {_UI_XMLNS} DisplayName=\"Invoke Power Shell\" "
        'ContinueOnError="{x:Null}" CommandText="node script.js" '
        'IsScript="True" PowerShellProcess="PowerShellCore">'
        "<ui:InvokePowerShell.Parameters>"
        '<scg:Dictionary xmlns:scg="clr-namespace:System.Collections.Generic;'
        'assembly=System.Private.CoreLib" x:TypeArguments="x:String, InArgument" />'
        "</ui:InvokePowerShell.Parameters>"
        "<ui:InvokePowerShell.PowerShellVariables>"
        '<scg:Dictionary xmlns:scg="clr-namespace:System.Collections.Generic;'
        'assembly=System.Private.CoreLib" x:TypeArguments="x:String, Argument" />'
        "</ui:InvokePowerShell.PowerShellVariables>"
        "</ui:InvokePowerShell>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, InvokePowerShellNode)
    assert node.command_text == Literal(value="node script.js")
    assert node.powershell_process == "PowerShellCore"
    assert node.is_script == "True"
    assert node.continue_on_error is None
    assert node.has_parameters is False
    assert node.has_powershell_variables is False


def test_invoke_powershell_with_non_empty_parameters():
    """実機で確認したことはないが、`Parameters`が空でない場合に
    正しく`has_parameters=True`になることを合成データで確認する。"""
    xml = (
        f"<ui:InvokePowerShell {_UI_XMLNS} DisplayName=\"Invoke Power Shell\" "
        'CommandText="Get-Process" PowerShellProcess="PowerShellCore">'
        "<ui:InvokePowerShell.Parameters>"
        '<scg:Dictionary xmlns:scg="clr-namespace:System.Collections.Generic;'
        'assembly=System.Private.CoreLib" x:TypeArguments="x:String, InArgument">'
        '<x:String x:Key="Name">[InArgument(GetType(x:String))]</x:String>'
        "</scg:Dictionary>"
        "</ui:InvokePowerShell.Parameters>"
        "</ui:InvokePowerShell>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, InvokePowerShellNode)
    assert node.has_parameters is True


def test_invoke_vbscript_with_arguments_and_batch_mode():
    """知見276: `ui:InvokeVBScript`(discovery-fresh-pass-10で発見、
    タグ名限定GitHub検索で約30件ヒット)。実機`mvillanuevas/
    ReporteRegulatorio`の`Procesos/Timbrado_OH.xaml`で確認した構成
    ——`RunInBatchMode="True"`+`KillOnTimeout="False"`+
    `UnicodeSupport="True"`、`.Arguments`は動的VB式の位置引数リスト。"""
    xml = (
        f"<ui:InvokeVBScript {_UI_XMLNS} "
        'xmlns:scg="clr-namespace:System.Collections.Generic;'
        'assembly=System.Private.CoreLib" '
        'TimeoutMS="{x:Null}" DisplayName="Invoke VBScript" '
        'FileName=".scripts\\Hidrocarburos.vbs" KillOnTimeout="False" '
        'Result="[vbsResult]" RunInBatchMode="True" UnicodeSupport="True" '
        'WaitForOutput="True">'
        "<ui:InvokeVBScript.Arguments>"
        '<scg:List x:TypeArguments="InArgument(x:String)" Capacity="4">'
        '<InArgument x:TypeArguments="x:String">[WorkbookPath]</InArgument>'
        "</scg:List>"
        "</ui:InvokeVBScript.Arguments>"
        "</ui:InvokeVBScript>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, InvokeVBScriptNode)
    assert node.file_name == Literal(value=".scripts\\Hidrocarburos.vbs")
    assert node.result == VbExpr(text="vbsResult")
    assert node.arguments == [VbExpr(text="WorkbookPath")]
    assert node.wait_for_output == "True"
    assert node.run_in_batch_mode == "True"
    assert node.kill_on_timeout == "False"
    assert node.unicode_support == "True"
    assert node.timeout_ms is None


def test_invoke_vbscript_ground_truth_no_arguments():
    """知見276: 公式Studio ground-truth(`marcelocruzrpa/
    uipath-ai-skills`)の確認済み構成——`.Arguments`が空リスト。"""
    xml = (
        f"<ui:InvokeVBScript {_UI_XMLNS} "
        'xmlns:scg="clr-namespace:System.Collections.Generic;'
        'assembly=System.Private.CoreLib" '
        'FileName="{x:Null}" KillOnTimeout="{x:Null}" Result="{x:Null}" '
        'RunInBatchMode="{x:Null}" TimeoutMS="{x:Null}" '
        'UnicodeSupport="{x:Null}" WaitForOutput="True">'
        "<ui:InvokeVBScript.Arguments>"
        '<scg:List x:TypeArguments="InArgument(x:String)" Capacity="0" />'
        "</ui:InvokeVBScript.Arguments>"
        "</ui:InvokeVBScript>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, InvokeVBScriptNode)
    assert node.file_name is None
    assert node.result is None
    assert node.arguments == []
    assert node.wait_for_output == "True"


def test_retry_scope_with_empty_condition_properties():
    """知見187: `ui:RetryScope`(GitHub code searchで3280件ヒット
    ——`UiPath/skills`公式リポジトリのREFramework標準サブワークフロー
    資産(`SetTransactionStatus.xaml`)で確認)。`Condition`が空の
    `ActivityFunc`で、`ActivityBody`が`ui:LogMessage`を1件持つ単純な
    実例。"""
    xml = (
        f"<ui:RetryScope {_UI_XMLNS} DisplayName=\"Retry\" "
        'NumberOfRetries="3">'
        "<ui:RetryScope.ActivityBody>"
        "<ActivityAction>"
        '<Sequence DisplayName="Action">'
        '<ui:LogMessage DisplayName="Log" Level="Info" Message="[&quot;x&quot;]" />'
        "</Sequence>"
        "</ActivityAction>"
        "</ui:RetryScope.ActivityBody>"
        "<ui:RetryScope.Condition>"
        '<ActivityFunc x:TypeArguments="x:Boolean" />'
        "</ui:RetryScope.Condition>"
        "</ui:RetryScope>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, RetryScopeNode)
    assert node.number_of_retries == Literal(value="3")
    assert node.condition_has_body is False
    assert node.retry_interval is None
    assert len(node.body) == 1
    assert isinstance(node.body[0], LogMessageNode)


def test_retry_scope_with_non_empty_condition():
    """実機`liamsrowley/UiPath-REFramework-CalculateClientSecurityHash`
    で確認した、Modern活動による要素状態チェックを含む非空の
    `Condition`の実例(合成データで再現)。"""
    xml = (
        f"<ui:RetryScope {_UI_XMLNS} DisplayName=\"Retry\" "
        'NumberOfRetries="3" RetryInterval="00:10:00">'
        "<ui:RetryScope.ActivityBody>"
        "<ActivityAction>"
        '<Sequence DisplayName="Action" />'
        "</ActivityAction>"
        "</ui:RetryScope.ActivityBody>"
        "<ui:RetryScope.Condition>"
        '<ActivityFunc x:TypeArguments="x:Boolean">'
        '<ui:LogMessage DisplayName="Check" Level="Info" Message="[&quot;x&quot;]" />'
        "</ActivityFunc>"
        "</ui:RetryScope.Condition>"
        "</ui:RetryScope>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, RetryScopeNode)
    assert node.condition_has_body is True
    assert node.retry_interval == Literal(value="00:10:00")


def test_move_file_properties():
    """知見188: `ui:MoveFile`(`CopyFile`知見117の正反対、GitHub code
    searchで575件ヒット)。実機`cameronmcnz/uipath-tutorials`で確認した
    実例。"""
    xml = (
        f"<ui:MoveFile {_UI_XMLNS} DisplayName=\"Move File\" "
        'ContinueOnError="{x:Null}" Overwrite="False" '
        'Path="[file.ToString]" Destination="processed" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, MoveFileNode)
    assert node.path == VbExpr(text="file.ToString")
    assert node.destination == Literal(value="processed")
    assert node.overwrite == "False"
    assert node.continue_on_error is None


def test_copy_folder_x_properties():
    """知見246: `ui:CopyFolderX`(`CopyFile`(知見117)のフォルダ版、
    タグ名限定GitHub検索で24件ヒット)。実機
    `RobotGod1/IndianaOverheadAdjustment.RPA.Uipath.Process`の
    `Project/SetUpEnvironmentIfNeeded.xaml`で確認した実例。"""
    xml = (
        f"<ui:CopyFolderX {_UI_XMLNS} ContinueOnError=\"{{x:Null}}\" "
        'DisplayName="Copy Folder" From="External_Config_Files" '
        'IncludeSubfolders="True" Overwrite="True" '
        'To="[in_Config(&quot;ProcessRootFolder&quot;).ToString()]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, CopyFolderXNode)
    assert node.from_ == Literal(value="External_Config_Files")
    assert node.to == VbExpr(text='in_Config("ProcessRootFolder").ToString()')
    assert node.include_subfolders == "True"
    assert node.overwrite == "True"
    assert node.continue_on_error is None


def test_move_folder_x_properties():
    """知見246: `ui:MoveFolderX`(`MoveFile`(知見188)のフォルダ版、
    タグ名限定GitHub検索で28件ヒット)。実機公式`Apress/Robotic-
    Process-Automation-Using-UiPath-StudioX`の
    `Chapter_9_FolderActivitiesExercise/Main.xaml`で確認した実例
    ——`CopyFolderX`と違い`IncludeSubfolders`が無い。"""
    xml = (
        f"<ui:MoveFolderX {_UI_XMLNS} DisplayName=\"Move Folder\" "
        'From="C:\\BookSamples\\Chapter_09\\Resumes\\20200909" '
        'Overwrite="True" To="C:\\BookSamples\\Chapter_09\\Archive" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, MoveFolderXNode)
    assert node.from_ == Literal(value="C:\\BookSamples\\Chapter_09\\Resumes\\20200909")
    assert node.to == Literal(value="C:\\BookSamples\\Chapter_09\\Archive")
    assert node.overwrite == "True"


def test_path_exists_with_file_path_type():
    """知見188: `ui:PathExists`(GitHub code searchで558件ヒット)。
    実機`PacktPublishing/Robotic-Process-Automation-Projects`で確認した
    `PathType="File"`の実例。"""
    xml = (
        f"<ui:PathExists {_UI_XMLNS} DisplayName=\"Path Exists\" "
        'Exists="[boolFileExists]" Path="[path]" PathType="File" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, PathExistsNode)
    assert node.path == VbExpr(text="path")
    assert node.exists == VbExpr(text="boolFileExists")
    assert node.path_type == "File"
    assert node.resource is None


def test_path_exists_with_folder_path_type():
    """実機`cristinegulescu/startUiPathFromSalesforce`で確認した
    `PathType="Folder"`の実例。"""
    xml = (
        f"<ui:PathExists {_UI_XMLNS} DisplayName=\"Path Exists\" "
        'Exists="[found]" Path="[folder]" PathType="Folder" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, PathExistsNode)
    assert node.path_type == "Folder"


def test_file_exists_x_properties():
    """知見219: `ui:FileExistsX`(`PathExists`の`PathType="File"`固定
    版と推測、GitHub code searchで「`"ui:FileExistsX"`」タグ名限定
    422件ヒット)。実機`bogdanripa/Log-Me-In`で確認した実例。"""
    xml = (
        f"<ui:FileExistsX {_UI_XMLNS} DisplayName=\"File Exists\" "
        'Exists="[dontInit]" Path="selector3.txt" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, FileExistsXNode)
    assert node.path == Literal(value="selector3.txt")
    assert node.exists == VbExpr(text="dontInit")


def test_folder_exists_x_properties():
    """知見219: `ui:FolderExistsX`(`FileExistsX`と対になるフォルダ版、
    GitHub code searchで「`"ui:FolderExistsX"`」タグ名限定227件
    ヒット)。実機`Gokula-Krishnan9991/UIPATH-Projects`で確認した実例。"""
    xml = (
        f"<ui:FolderExistsX {_UI_XMLNS} "
        'DisplayName="Folder Exists-Check if folder exists" '
        'Exists="[Folder_Exists]" '
        'Path="[in_Config(&quot;Report_ Folder_Path&quot;).ToString+in_WIID]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, FolderExistsXNode)
    assert node.path == VbExpr(
        text='in_Config("Report_ Folder_Path").ToString+in_WIID'
    )
    assert node.exists == VbExpr(text="Folder_Exists")


def test_delete_file_properties():
    """知見189: `ui:DeleteFileX`(GitHub code searchで508件ヒット、全件
    `ui:DeleteFileX`——非X形は実機で一度も確認できず)。実機
    `vajrang-b/UiPathIn30Days`で確認した実例。"""
    xml = f'<ui:DeleteFileX {_UI_XMLNS} DisplayName="Delete File" Path="a.txt" />'
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, DeleteFileNode)
    assert node.path == Literal(value="a.txt")
    assert node.display_name == "Delete File"


def test_delete_folder_properties():
    """知見189: `ui:DeleteFolderX`(`DeleteFile`の兄弟活動、GitHub code
    searchで173件ヒット)。実機`happycodingandlife/UiPath-Generate-
    Yearly_Report_Performer`で確認した`Recursive="True"`の実例。"""
    xml = (
        f"<ui:DeleteFolderX {_UI_XMLNS} DisplayName=\"Delete Folder\" "
        'Path="[folder]" Recursive="True" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, DeleteFolderNode)
    assert node.path == VbExpr(text="folder")
    assert node.recursive == "True"


def test_for_each_file_properties():
    """知見190: `ui:ForEachFileX`(GitHub code searchで738件ヒット)。
    実機`marcelocruzrpa/uipath-ai-skills`資産(`PDFExtraction_Main.
    xaml`)で確認した、2変数デリゲート(`CurrentFile`/`CurrentIndex`)+
    `IncludeSubDirectories="True"`の実例。"""
    xml = (
        f"<ui:ForEachFileX {_UI_XMLNS} DisplayName=\"For Each File\" "
        'Folder="[folder]" IncludeSubDirectories="True" OrderBy="NameAscFirst">'
        "<ui:ForEachFileX.Body>"
        '<ActivityAction x:TypeArguments="si:FileInfo, x:Int32">'
        '<ActivityAction.Argument1>'
        '<DelegateInArgument x:TypeArguments="si:FileInfo" Name="CurrentFile" />'
        "</ActivityAction.Argument1>"
        '<ActivityAction.Argument2>'
        '<DelegateInArgument x:TypeArguments="x:Int32" Name="CurrentIndex" />'
        "</ActivityAction.Argument2>"
        '<Sequence DisplayName="Do" />'
        "</ActivityAction>"
        "</ui:ForEachFileX.Body>"
        "</ui:ForEachFileX>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ForEachFileNode)
    assert node.folder == VbExpr(text="folder")
    assert node.include_sub_directories == "True"
    assert node.order_by == "NameAscFirst"
    assert node.item_var == "CurrentFile"
    assert node.index_var == "CurrentIndex"
    assert node.body == []


def test_for_each_folder_properties():
    """知見190: `ui:ForEachFolderX`(`ForEachFile`の兄弟活動、GitHub
    code searchで40件ヒット)。"""
    xml = (
        f"<ui:ForEachFolderX {_UI_XMLNS} DisplayName=\"For Each Folder\" "
        'Folder="[folder]" IncludeSubFolders="False" OrderBy="NameAscFirst">'
        "<ui:ForEachFolderX.Body>"
        '<ActivityAction x:TypeArguments="si:DirectoryInfo, x:Int32">'
        '<ActivityAction.Argument1>'
        '<DelegateInArgument x:TypeArguments="si:DirectoryInfo" Name="CurrentFolder" />'
        "</ActivityAction.Argument1>"
        '<ActivityAction.Argument2>'
        '<DelegateInArgument x:TypeArguments="x:Int32" Name="CurrentIndex" />'
        "</ActivityAction.Argument2>"
        '<Sequence DisplayName="Do" />'
        "</ActivityAction>"
        "</ui:ForEachFolderX.Body>"
        "</ui:ForEachFolderX>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ForEachFolderNode)
    assert node.folder == VbExpr(text="folder")
    assert node.include_sub_folders == "False"
    assert node.item_var == "CurrentFolder"
    assert node.index_var == "CurrentIndex"


def test_rename_file_properties():
    """知見191: `ui:RenameFileX`(GitHub code searchで123件ヒット
    ——`DeleteFileX`(知見189)と同じ「X」付きファイルシステム操作系
    活動ファミリー)。実機`KooBonchan/wine-bouti`で確認した
    `KeepExtension="True"`の実例。"""
    xml = (
        f"<ui:RenameFileX {_UI_XMLNS} DisplayName=\"Rename File\" "
        'FilePath="[path]" NewName="[newname]" KeepExtension="True" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, RenameFileNode)
    assert node.file_path == VbExpr(text="path")
    assert node.new_name == VbExpr(text="newname")
    assert node.keep_extension == "True"
    assert node.file_resource is None


def test_rename_folder_properties():
    """知見191: `ui:RenameFolderX`(`RenameFile`の兄弟活動)。実機
    `PakamTharunReddy/RPA`で確認した実例。"""
    xml = (
        f"<ui:RenameFolderX {_UI_XMLNS} DisplayName=\"Rename Folder\" "
        'FolderPath="dummy" NewName="Dummy" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, RenameFolderNode)
    assert node.folder_path == Literal(value="dummy")
    assert node.new_name == Literal(value="Dummy")


def test_create_file_properties():
    """知見191: `ui:CreateFile`(GitHub code searchで266件ヒット——
    `DeleteFileX`等とは違い非X形のまま)。実機`piyushagarwal08/JU-
    Notes`で確認した実例。"""
    xml = (
        f"<ui:CreateFile {_UI_XMLNS} DisplayName=\"Create File\" "
        'ContinueOnError="{x:Null}" Name="Anuj.txt" Path="C:/Hello/" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, CreateFileNode)
    assert node.path == Literal(value="C:/Hello/")
    assert node.name == Literal(value="Anuj.txt")
    assert node.output is None
    assert node.continue_on_error is None


def test_log_message_properties():
    xml = (
        f"<ui:LogMessage {_UI_XMLNS} "
        'DisplayName="Log Message" Level="Info" Message="[&quot;done&quot;]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, LogMessageNode)
    assert node.message == VbExpr(text='"done"')
    assert node.level == "Info"
    assert node.display_name == "Log Message"


def test_log_message_level_as_enum_reference():
    """知見124: `Level`が`[UiPath.Core.Activities.LogLevel.Info]`という
    `[...]`角括弧VB式で列挙の完全修飾名を参照する実例(実機XAMLで発見)。
    確認済みのプレフィックスが前置されている場合のみ末尾のメンバー名
    (`"Info"`)を取り出し、以降は確認済みの Level の経路へ流す。"""
    xml = (
        f"<ui:LogMessage {_UI_XMLNS} "
        'DisplayName="Log Message" '
        'Level="[UiPath.Core.Activities.LogLevel.Info]" '
        'Message="[&quot;done&quot;]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, LogMessageNode)
    assert node.level == "Info"


def test_log_message_level_as_enum_reference_extracts_any_member():
    """知見124: 確認済みプレフィックスに続くメンバー名(`"Warn"`)を取り出して`level`に
    保持する。メンバー名が確認済みかどうかはコード生成側(`_LOG_LEVEL_METHODS`)で判断する。"""
    xml = (
        f"<ui:LogMessage {_UI_XMLNS} "
        'Level="[UiPath.Core.Activities.LogLevel.Warn]" '
        'Message="[&quot;done&quot;]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, LogMessageNode)
    assert node.level == "Warn"


def test_input_dialog_properties():
    """知見131: `ui:InputDialog`(`UiPath.Core.Activities`、
    `cameronmcnz/uipath-tutorials`の`NumberGuesser`の実機XAMLの属性構成を
    そのまま合成XMLで再現する)。"""
    xml = (
        f"<ui:InputDialog {_UI_XMLNS} "
        'Options="{x:Null}" DisplayName="Input Dialog" IsPassword="False" '
        'Label="Pick a number between 1 and 10" Title="What will you choose?">'
        "<ui:InputDialog.Result>"
        '<OutArgument x:TypeArguments="x:Int32">[guess]</OutArgument>'
        "</ui:InputDialog.Result>"
        "</ui:InputDialog>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, InputDialogNode)
    assert node.title == Literal(value="What will you choose?")
    assert node.label == Literal(value="Pick a number between 1 and 10")
    assert node.is_password == "False"
    assert node.options is None
    assert node.result == VbExpr(text="guess")
    assert node.display_name == "Input Dialog"


def test_get_outlook_mail_messages_properties():
    """知見120: `ui:GetOutlookMailMessages`(`SendOutlookMailNode`と対になる
    受信側)。`cameronmcnz/uipath-tutorials`の実機XAMLの属性構成を合成XML
    で再現する——`Filter`はOutlookのDASL/Jetフィルタ構文そのもの
    (`]`で終わらないため`_parse_expr`がVB式の`[...]`角括弧記法と誤認
    しない)。"""
    xml = (
        f"<ui:GetOutlookMailMessages {_UI_XMLNS} "
        "Account=\"{x:Null}\" Filter=\"[importance]='normal'\" "
        'TimeoutMS="{x:Null}" DisplayName="Get Outlook Mail Messages" '
        'GetAttachements="False" MailFolder="Inbox" MarkAsRead="False" '
        'Messages="[MessageBox]" OnlyUnreadMessages="False" Top="30" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, GetOutlookMailMessagesNode)
    assert node.messages == VbExpr(text="MessageBox")
    assert node.account is None
    assert node.filter == Literal(value="[importance]='normal'")
    assert node.mail_folder == "Inbox"
    assert node.get_attachments == "False"
    assert node.mark_as_read == "False"
    assert node.only_unread_messages == "False"
    assert node.top == Literal(value="30")


def test_get_imap_mail_messages_properties():
    """知見250: `ui:GetIMAPMailMessages`(タグ名限定GitHub検索で579件
    ヒット)。実機`cameronmcnz/uipath-tutorials`の
    `GmailAttachments/Main.xaml`で確認した構成——`Password`が平文の
    フラット属性(`SecurePassword`は`{x:Null}`)。"""
    xml = (
        f"<ui:GetIMAPMailMessages {_UI_XMLNS} TimeoutMS=\"{{x:Null}}\" "
        'DeleteMessages="False" DisplayName="Get IMAP Mail Messages" '
        'Email="arpeeyeah@gmail.com" EnableSSL="True" '
        'MailFolder="Inbox" MarkAsRead="False" Messages="[EmailMessages]" '
        'OnlyUnreadMessages="False" Password="100thMeridian" Port="993" '
        'SecureConnection="Auto" Server="imap.gmail.com" Top="30" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, GetIMAPMailMessagesNode)
    assert node.server == Literal(value="imap.gmail.com")
    assert node.port == Literal(value="993")
    assert node.email == Literal(value="arpeeyeah@gmail.com")
    assert node.password == Literal(value="100thMeridian")
    assert node.secure_password is None
    assert node.enable_ssl == "True"
    assert node.secure_connection == "Auto"
    assert node.mail_folder == Literal(value="Inbox")
    assert node.top == Literal(value="30")
    assert node.mark_as_read == "False"
    assert node.only_unread_messages == "False"
    assert node.delete_messages == "False"
    assert node.order_by_date is None
    assert node.messages == VbExpr(text="EmailMessages")


def test_get_imap_mail_messages_with_secure_password_and_order_by_date():
    """実機`JAYASIMMA/Loan_Apply_Utility_Bot`の`Main.xaml`で確認した
    実例——`Password`が`{x:Null}`で`SecurePassword`が設定され、
    `OrderByDate="NewestFirst"`+動的VB式の`Server`/`MailFolder`/`Top`。"""
    xml = (
        f"<ui:GetIMAPMailMessages {_UI_XMLNS} ClientName=\"{{x:Null}}\" "
        'ClientVersion="{x:Null}" FilterExpression="{x:Null}" '
        'Password="{x:Null}" UseOAuth="{x:Null}" DeleteMessages="False" '
        'DisplayName="Get IMAP Mail Messages" Email="[str_UserName]" '
        'EnableSSL="True" IgnoreCRL="False" '
        'MailFolder="[Config(&quot;FolderName&quot;).ToString]" '
        'MarkAsRead="True" Messages="[List_Mails]" '
        'OnlyUnreadMessages="False" OrderByDate="NewestFirst" '
        'Port="[Convert.ToInt32(Config(&quot;Port&quot;))]" '
        'SecureConnection="Auto" SecurePassword="[Password]" '
        'Server="[Config(&quot;Server&quot;).ToString]" '
        'Top="[Convert.ToInt32(Config(&quot;TopMails&quot;))]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, GetIMAPMailMessagesNode)
    assert node.password is None
    assert node.secure_password == VbExpr(text="Password")
    assert node.mark_as_read == "True"
    assert node.order_by_date == "NewestFirst"
    assert node.ignore_crl == "False"
    assert node.messages == VbExpr(text="List_Mails")


def test_get_pop3_mail_messages_properties():
    """知見268続き: `ui:GetPOP3MailMessages`(`GetIMAPMailMessages`の
    POP3版、タグ名限定GitHub検索で14件ヒット)。実機`210927-Reston-
    UiPath/Mishuba`の`GetMailByPOP3.xaml`で確認した構成——
    `EnableSSL="False"`+`SecureConnection="Auto"`+`Port="995"`という
    一見矛盾する組み合わせ(実際はSSL接続)、平文`Password`。"""
    xml = (
        f"<ui:GetPOP3MailMessages {_UI_XMLNS} SecurePassword=\"{{x:Null}}\" "
        'TimeoutMS="{x:Null}" DeleteMessages="True" '
        'DisplayName="Get POP3 Mail Messages" '
        'Email="fakeMarielleNolasco@gmail.com" EnableSSL="False" '
        'Messages="[messages]" Password="f@k3Mars" Port="995" '
        'SecureConnection="Auto" Server="pop.gmail.com" Top="30" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, GetPOP3MailMessagesNode)
    assert node.server == Literal(value="pop.gmail.com")
    assert node.port == Literal(value="995")
    assert node.email == Literal(value="fakeMarielleNolasco@gmail.com")
    assert node.password == Literal(value="f@k3Mars")
    assert node.secure_password is None
    assert node.enable_ssl == "False"
    assert node.secure_connection == "Auto"
    assert node.top == Literal(value="30")
    assert node.delete_messages == "True"
    assert node.messages == VbExpr(text="messages")


def test_get_pop3_mail_messages_with_secure_password_and_dynamic_server():
    """知見268続き: 実機`rafifrizqullah111/RPA-Email-Automation`の
    `Main.xaml`で確認した実例——`SecurePassword`経由、動的VB式の
    `Server`/`Port`/`Email`。"""
    xml = (
        f"<ui:GetPOP3MailMessages {_UI_XMLNS} Password=\"{{x:Null}}\" "
        'TimeoutMS="{x:Null}" UseOAuth="{x:Null}" '
        'DeleteMessages="False" Email="[email_username]" '
        'EnableSSL="False" IgnoreCRL="False" Messages="[email_inbox]" '
        'Port="[int_port_pop_server]" SecureConnection="Auto" '
        'SecurePassword="[email_password]" Server="[str_pop_server]" '
        'Top="200" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, GetPOP3MailMessagesNode)
    assert node.server == VbExpr(text="str_pop_server")
    assert node.port == VbExpr(text="int_port_pop_server")
    assert node.email == VbExpr(text="email_username")
    assert node.password is None
    assert node.secure_password == VbExpr(text="email_password")
    assert node.ignore_crl == "False"
    assert node.top == Literal(value="200")
    assert node.delete_messages == "False"
    assert node.messages == VbExpr(text="email_inbox")


def test_save_mail_attachments_properties():
    """知見251: `ui:SaveMailAttachments`(`GetIMAPMailMessages`
    (知見250)の後続活動、タグ名限定GitHub検索で329件ヒット)。実機
    `cameronmcnz/uipath-tutorials`の`GmailAttachments/Main.xaml`で
    確認した実例——`OverwriteExisting`/`ExcludeInlineAttachments`
    いずれも未設定。"""
    xml = (
        f"<ui:SaveMailAttachments {_UI_XMLNS} Attachments=\"{{x:Null}}\" "
        'DisplayName="Save Attachments" FolderPath="attachments" '
        'Message="[email]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, SaveMailAttachmentsNode)
    assert node.message == VbExpr(text="email")
    assert node.folder_path == Literal(value="attachments")
    assert node.exclude_inline_attachments is None
    assert node.overwrite_existing is None
    assert node.attachments is None


def test_save_mail_attachments_with_overwrite_and_exclude_inline():
    """実機`JAYASIMMA/Loan_Apply_Utility_Bot`の`Main.xaml`で確認した
    実例——`ExcludeInlineAttachments="False"`+`OverwriteExisting="True"`
    +動的VB式の`FolderPath`。"""
    xml = (
        f"<ui:SaveMailAttachments {_UI_XMLNS} Attachments=\"{{x:Null}}\" "
        'DisplayName="Save Attachments" '
        'ExcludeInlineAttachments="False" '
        'FolderPath="[Config(&quot;PathToSaveExcel&quot;).ToString]" '
        'Message="[Mail]" OverwriteExisting="True" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, SaveMailAttachmentsNode)
    assert node.message == VbExpr(text="Mail")
    assert node.folder_path == VbExpr(text='Config("PathToSaveExcel").ToString')
    assert node.exclude_inline_attachments == "False"
    assert node.overwrite_existing == "True"


_MAIL_BUSINESS_XMLNS = (
    'xmlns="http://schemas.microsoft.com/netfx/2009/xaml/activities" '
    'xmlns:umab="clr-namespace:UiPath.Mail.Activities.Business;'
    'assembly=UiPath.Mail.Activities" '
    'xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"'
)


def test_mark_mail_as_read_x_properties():
    """知見229: `umab:MarkMailAsReadX`(`GetOutlookMailMessages`が生成
    する`MailMessage`変数に対する兄弟操作、タグ名限定GitHub検索で
    32件ヒット)。実機`MaxineXiong/Gmail-Automation-RPA`で確認した
    `MarkAs="Read"`/`"Unread"`の両方。"""
    xml = (
        f"<umab:MarkMailAsReadX {_MAIL_BUSINESS_XMLNS} "
        'DisplayName="Mark the current email as READ" '
        'MailMessage="[CurrentMail]" MarkAs="Read" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, MarkMailAsReadXNode)
    assert node.mail_message == VbExpr(text="CurrentMail")
    assert node.mark_as == "Read"


def test_delete_mail_x_properties():
    """知見229: `umab:DeleteMailX`(タグ名限定GitHub検索で31件ヒット)。
    実機`Apress/Robotic-Process-Automation-Using-UiPath-StudioX`で
    確認した`MailMessage`のみの単一属性。"""
    xml = (
        f"<umab:DeleteMailX {_MAIL_BUSINESS_XMLNS} "
        'DisplayName="Delete current email" MailMessage="[CurrentMail]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, DeleteMailXNode)
    assert node.mail_message == VbExpr(text="CurrentMail")


def test_move_mail_x_properties():
    """知見229: `umab:MoveMailX`(タグ名限定GitHub検索で19件ヒット)。
    実機`MaxineXiong/Gmail-Automation-RPA`で確認した
    `MailFolder="UiPath Test"`——Inboxと同じ階層に並ぶトップレベル
    フォルダの表示名そのもの。"""
    xml = (
        f"<umab:MoveMailX {_MAIL_BUSINESS_XMLNS} "
        'DisplayName="Move the current email" MailFolder="UiPath Test" '
        'MailMessage="[CurrentMail]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, MoveMailXNode)
    assert node.mail_message == VbExpr(text="CurrentMail")
    assert node.mail_folder == Literal(value="UiPath Test")


def test_invoke_workflow_file(main_wf):
    invoke = main_wf.root.body[9]
    assert isinstance(invoke, InvokeWorkflowFileNode)
    assert invoke.workflow_file == "Sub1.xaml"
    assert invoke.arguments["in_text"] == Literal(value="hello")
    # 知見72: `ContinueOnError="{x:Null}"`(実機の確認済み実例)は未設定
    # (`None`)として捕捉される。
    assert invoke.continue_on_error is None


def test_multiple_assign_operations():
    """知見122: `ui:MultipleAssign.AssignOperations`配下の`scg:List
    <ui:AssignOperation>`。`cameronmcnz/uipath-tutorials`の実機XAMLの
    属性構成をそのまま合成XMLで再現する——各`AssignOperation`の
    `.To`/`.Value`は単一の`Assign`と全く同じ構造。"""
    xml = (
        '<ui:MultipleAssign '
        'xmlns:ui="http://schemas.uipath.com/workflow/activities" '
        'xmlns:scg="clr-namespace:System.Collections.Generic;assembly=System" '
        'xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml" '
        'DisplayName="Multiple Assign">'
        "<ui:MultipleAssign.AssignOperations>"
        '<scg:List x:TypeArguments="ui:AssignOperation" Capacity="4">'
        "<ui:AssignOperation>"
        "<ui:AssignOperation.To>"
        '<OutArgument x:TypeArguments="x:Int32">[count]</OutArgument>'
        "</ui:AssignOperation.To>"
        "<ui:AssignOperation.Value>"
        '<InArgument x:TypeArguments="x:Int32">0</InArgument>'
        "</ui:AssignOperation.Value>"
        "</ui:AssignOperation>"
        "<ui:AssignOperation>"
        "<ui:AssignOperation.To>"
        '<OutArgument x:TypeArguments="x:Int32">[secretNumber]</OutArgument>'
        "</ui:AssignOperation.To>"
        "<ui:AssignOperation.Value>"
        '<InArgument x:TypeArguments="x:Int32">5</InArgument>'
        "</ui:AssignOperation.Value>"
        "</ui:AssignOperation>"
        "</scg:List>"
        "</ui:MultipleAssign.AssignOperations>"
        "</ui:MultipleAssign>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, MultipleAssignNode)
    assert node.display_name == "Multiple Assign"
    assert len(node.assignments) == 2
    assert node.assignments[0] == AssignNode(target=VbExpr(text="count"), value=Literal(value="0"))
    assert node.assignments[1] == AssignNode(
        target=VbExpr(text="secretNumber"), value=Literal(value="5")
    )


def test_multiple_assign_to_with_nested_csharp_reference_is_none_not_whitespace():
    """知見136: `.To`が`<CSharpReference>`(知見129のC#式言語形)を
    ネストして持つ場合、`OutArgument`自身の`.text`はタグ間の空白
    (改行+インデント)のみ——これを無視せずそのまま使うと`AssignNode.
    target`が空白文字列の`Literal`になり、`'\n    ' = value`という
    構文的に無効なPythonコードを生成してしまっていた(`ShonHarsh/
    Wordle-Default-Word-Engine`の実機XAMLで発見)。`target`は`None`に
    なるべき(未対応のC#式言語形として、でっち上げた空白文字列を使わず
    `# TODO`へ委ねる)。"""
    xml = (
        '<ui:MultipleAssign '
        'xmlns:ui="http://schemas.uipath.com/workflow/activities" '
        'xmlns:scg="clr-namespace:System.Collections.Generic;assembly=System" '
        'xmlns:mv="clr-namespace:Microsoft.VisualBasic.Activities;assembly=System.Activities" '
        'xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml" '
        'DisplayName="Multiple Assign">'
        "<ui:MultipleAssign.AssignOperations>"
        '<scg:List x:TypeArguments="ui:AssignOperation" Capacity="4">'
        "<ui:AssignOperation>"
        "<ui:AssignOperation.To>"
        '<OutArgument x:TypeArguments="x:String">\n'
        '  <CSharpReference x:TypeArguments="x:String">message</CSharpReference>\n'
        "</OutArgument>"
        "</ui:AssignOperation.To>"
        "<ui:AssignOperation.Value>"
        '<InArgument x:TypeArguments="x:String">done</InArgument>'
        "</ui:AssignOperation.Value>"
        "</ui:AssignOperation>"
        "</scg:List>"
        "</ui:MultipleAssign.AssignOperations>"
        "</ui:MultipleAssign>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, MultipleAssignNode)
    assert node.assignments[0].target is None


def test_while_and_do_while(main_wf):
    while_node = main_wf.root.body[10]
    assert isinstance(while_node, WhileNode)
    assert isinstance(while_node.condition, VbExpr)
    assert while_node.condition.text == 'result<>"x"'
    assert while_node.body == []

    do_while_node = main_wf.root.body[11]
    assert isinstance(do_while_node, DoWhileNode)
    assert do_while_node.condition is None  # Condition属性が省略されている実例
    assert do_while_node.body == []


def test_do_while_condition_as_visual_basic_value_property_element():
    """知見122: `Condition`は通常`[...]`角括弧の属性形だが、
    `cameronmcnz/uipath-tutorials`の実機XAMLで`<ui:InterruptibleDoWhile.
    Condition><mva:VisualBasicValue ExpressionText="..." />
    </ui:InterruptibleDoWhile.Condition>`という、省略されない要素形
    そのものを発見した——`ExpressionText`は角括弧無しの生のVB式テキスト。
    """
    xml = (
        '<ui:InterruptibleDoWhile '
        'xmlns:ui="http://schemas.uipath.com/workflow/activities" '
        'xmlns:mva="clr-namespace:Microsoft.VisualBasic.Activities;assembly=System.Activities" '
        'DisplayName="Do While">'
        "<ui:InterruptibleDoWhile.Body>"
        '<Sequence DisplayName="Body" />'
        "</ui:InterruptibleDoWhile.Body>"
        "<ui:InterruptibleDoWhile.Condition>"
        '<mva:VisualBasicValue x:TypeArguments="x:Boolean" '
        'xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml" '
        'ExpressionText="guess &lt;&gt; secretNumber" />'
        "</ui:InterruptibleDoWhile.Condition>"
        "</ui:InterruptibleDoWhile>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, DoWhileNode)
    assert node.condition == VbExpr(text="guess <> secretNumber")


def test_if_condition_as_visual_basic_value_property_element():
    """知見123: While/DoWhile(知見122)と同じ`<X.Condition><mva:
    VisualBasicValue ExpressionText="..." /></X.Condition>`形は`If`
    でも同じ仕組み(`_condition_expr`)で起こりうるため、`If.Condition`
    にもフォールバックを適用する(`If`固有の実機確認はまだ無いが、
    `Condition`は`If`/`While`/`DoWhile`いずれも共通の`[...]`省略記法が
    `VisualBasicValue`の糖衣であるという同一の仕組みに基づくため、
    合成XMLで構造を確認する)。"""
    xml = (
        '<If xmlns="http://schemas.microsoft.com/netfx/2009/xaml/activities" '
        'xmlns:mva="clr-namespace:Microsoft.VisualBasic.Activities;assembly=System.Activities" '
        'xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml" '
        'DisplayName="If">'
        "<If.Condition>"
        '<mva:VisualBasicValue x:TypeArguments="x:Boolean" '
        'ExpressionText="count &gt; 0" />'
        "</If.Condition>"
        "<If.Then>"
        '<Sequence DisplayName="Then" />'
        "</If.Then>"
        "</If>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, IfNode)
    assert node.condition == VbExpr(text="count > 0")


def test_switch_expression_as_visual_basic_value_property_element():
    """知見123: `Switch.Expression`も`Condition`系と同じ`_condition_expr`
    経由でパースされるため、`<Switch.Expression><mva:VisualBasicValue
    ExpressionText="..." /></Switch.Expression>`形も同様にフォールバック
    される(合成XMLで構造を確認)。"""
    xml = (
        '<Switch xmlns="http://schemas.microsoft.com/netfx/2009/xaml/activities" '
        'xmlns:mva="clr-namespace:Microsoft.VisualBasic.Activities;assembly=System.Activities" '
        'xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml" '
        'x:TypeArguments="x:String" DisplayName="Switch">'
        "<Switch.Expression>"
        '<mva:VisualBasicValue x:TypeArguments="x:String" '
        'ExpressionText="choice" />'
        "</Switch.Expression>"
        "</Switch>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, SwitchNode)
    assert node.expression == VbExpr(text="choice")


def test_append_line_and_read_text_file(main_wf):
    append = main_wf.root.body[12]
    assert isinstance(append, AppendLineNode)
    assert append.file_name == Literal(value="out.txt")
    assert append.text == Literal(value="hello")

    read = main_wf.root.body[13]
    assert isinstance(read, ReadTextFileNode)
    assert read.content == VbExpr(text="content")


def test_write_text_file_properties():
    """知見212: `ui:WriteTextFile`(`ReadTextFile`の対になる書き込み側)。
    実機3件(`PacktPublishing/Robotic-Process-Automation-RPA-for-
    Developers`・`spritlesoftware/Uipath-RPA-AutomationProjects`・
    `vajrang-b/UiPathIn30Days`)で確認した`FileName`+`Text`のみの構成
    ——`File`/`Output`は常に`{x:Null}`。"""
    xml = (
        f"<ui:WriteTextFile {_UI_XMLNS} "
        'DisplayName="Write Text File" FileName="outputs\\RPA.txt" '
        'Text="[pdfText]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, WriteTextFileNode)
    assert node.file_name == Literal(value="outputs\\RPA.txt")
    assert node.text == VbExpr(text="pdfText")
    assert node.file is None
    assert node.output is None


def test_is_match_properties_with_builder_wizard_noise():
    """知見213: `ui:IsMatch`。実機`mehmetbesli/UiPathExamples`で確認
    した構成——`BuilderPattern`/`Model`/`IsBuilderTabModified`は
    Studioの正規表現ビルダーウィザードのUI状態メタデータで、ランタイム
    の意味論には無関係(無視する)。"""
    xml = (
        f"<ui:IsMatch {_UI_XMLNS} "
        'BuilderPattern="^([0-9]{2})$" DisplayName="Is Match" '
        'Input="[girilen_sayi.ToString]" IsBuilderTabModified="True" '
        'Pattern="^([0-9]{2})$" RegexOption="IgnoreCase" '
        'Result="[deger_dogruMU]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, IsMatchNode)
    assert node.input == VbExpr(text="girilen_sayi.ToString")
    assert node.pattern == Literal(value="^([0-9]{2})$")
    assert node.regex_option == "IgnoreCase"
    assert node.result == VbExpr(text="deger_dogruMU")


def test_replace_properties():
    """知見220: `ui:Replace`(`IsMatch`と同じ正規表現ビルダー系の兄弟
    活動)。実機`LowyShin/lwrpa-uip-moveoldfiles`で確認した構成——
    `Input`と`Result`が同じ変数(インプレース上書き)。"""
    xml = (
        f"<ui:Replace {_UI_XMLNS} "
        'Input="[kValue]" IsBuilderTabModified="False" Pattern="}{" '
        'RegexOption="IgnoreCase, Compiled" Replacement="},{" '
        'Result="[kValue]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ReplaceNode)
    assert node.input == VbExpr(text="kValue")
    assert node.pattern == Literal(value="}{")
    assert node.replacement == Literal(value="},{")
    assert node.regex_option == "IgnoreCase, Compiled"
    assert node.result == VbExpr(text="kValue")


def test_matches_properties_with_first_match_output():
    """知見221: `ui:Matches`(`IsMatch`/`Replace`と同じ正規表現ビルダー
    系の兄弟活動)。実機`mantri13/Usecase2_ActiveLoans`で確認した
    「ラベルの後の値だけ抜き出す」という`FirstMatch`出力の定番用途。"""
    xml = (
        f"<ui:Matches {_UI_XMLNS} "
        'DisplayName="Find Bank Account Name" '
        'FirstMatch="[out_BankAcctName]" Input="[in_LoanDetails]" '
        'IsBuilderTabModified="True" Pattern="(?&lt;=Branch:\\s*).*" '
        'RegexOption="IgnoreCase, Compiled" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, MatchesNode)
    assert node.input == VbExpr(text="in_LoanDetails")
    assert node.pattern == Literal(value="(?<=Branch:\\s*).*")
    assert node.regex_option == "IgnoreCase, Compiled"
    assert node.first_match == VbExpr(text="out_BankAcctName")
    assert node.result is None


def test_text_to_left_right_properties_custom_separator():
    """知見222: `ui:TextToLeftRight`。実機
    `DariusDangi/GenerateYearlyReports`で確認した構成——
    `SeparatorKey="Custom"`で`FullText`/`TextToLeft`が同じ変数
    (インプレース上書き)。"""
    xml = (
        f"<ui:TextToLeftRight {_UI_XMLNS} "
        'DisplayName="Text To Left/Right" FullText="[TempString]" '
        'Separator="TaxID: " SeparatorKey="Custom" '
        'TextToLeft="[TempString]" TextToRight="[out_TaxId]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, TextToLeftRightNode)
    assert node.full_text == VbExpr(text="TempString")
    assert node.separator == Literal(value="TaxID: ")
    assert node.separator_key == "Custom"
    assert node.text_to_left == VbExpr(text="TempString")
    assert node.text_to_right == VbExpr(text="out_TaxId")


def test_text_to_left_right_properties_newline_separator():
    """知見222: `SeparatorKey="NewLine"`時は`Separator`属性に
    `&#13;&#10;`(CRLF)が実際の分割文字として入る
    (`adithya0414/StringManipulation_StringActivities`で確認)。"""
    xml = (
        f"<ui:TextToLeftRight {_UI_XMLNS} "
        'FullText="[FullText]" Separator="&#13;&#10;" '
        'SeparatorKey="NewLine" TextToLeft="[Left]" TextToRight="[Right]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, TextToLeftRightNode)
    assert node.separator == Literal(value="\r\n")
    assert node.separator_key == "NewLine"


def test_get_environment_variable_properties():
    """知見215: `ui:GetEnvironmentVariable`。実機
    `jainsamyak/UiPath-Attendance-Framework-UAF`で確認した`Variable`
    の値——`"MachineName"`は.NET`System.Environment`の既知プロパティ
    名(実際のOS環境変数ではない)。"""
    xml = (
        f"<ui:GetEnvironmentVariable {_UI_XMLNS} "
        'DisplayName="Get environment variable" Variable="MachineName" '
        'VariableValue="[machine]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, GetEnvironmentVariableNode)
    assert node.variable == Literal(value="MachineName")
    assert node.variable_value == VbExpr(text="machine")


def test_set_environment_variable_properties():
    """知見223: `ui:SetEnvironmentVariable`(`GetEnvironmentVariable`の
    兄弟活動)。ground-truth(`Name="{x:Null}" Value="{x:Null}"`)・
    UiPath公式ドキュメントいずれも`Name`/`Value`の2つのInArgumentのみ
    で、常にOS環境変数として設定する(`Get`側と違い2経路判断は無い)。"""
    xml = (
        f"<ui:SetEnvironmentVariable {_UI_XMLNS} "
        'DisplayName="Set environment variable" Name="MY_VAR" '
        'Value="[someValue]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, SetEnvironmentVariableNode)
    assert node.name == Literal(value="MY_VAR")
    assert node.value == VbExpr(text="someValue")


def test_get_environment_folder_properties():
    """知見254: `ui:GetEnvironmentFolder`(`GetEnvironmentVariable`とは
    別のタグ)。実機`flindersuni/rpa-Flinders.Foundation`の
    `GetCommonDataDirectory.xaml`で確認した`SpecialFolder="MyDocuments"`
    +`FolderPath`(出力)の構成。"""
    xml = (
        f"<ui:GetEnvironmentFolder {_UI_XMLNS} "
        'DisplayName="Get Environment Folder" '
        'FolderPath="[rpaCommonDataDir]" SpecialFolder="MyDocuments" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, GetEnvironmentFolderNode)
    assert node.folder_path == VbExpr(text="rpaCommonDataDir")
    assert node.special_folder == "MyDocuments"
    assert node.display_name == "Get Environment Folder"


_TEXT_MODIFICATIONS_XMLNS = (
    'xmlns="http://schemas.microsoft.com/netfx/2009/xaml/activities" '
    'xmlns:ui="http://schemas.uipath.com/workflow/activities" '
    'xmlns:ucat="clr-namespace:UiPath.Core.Activities.TextModifications;'
    'assembly=UiPath.System.Activities" '
    'xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"'
)

_DATE_MODIFICATIONS_XMLNS = (
    'xmlns="http://schemas.microsoft.com/netfx/2009/xaml/activities" '
    'xmlns:ui="http://schemas.uipath.com/workflow/activities" '
    'xmlns:ucad="clr-namespace:UiPath.Core.Activities.DateModifications;'
    'assembly=UiPath.System.Activities" '
    'xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"'
)


def test_modify_text_wraps_find_and_replace_trim_and_case_children():
    """知見224: `ui:ModifyText`。実機
    `Apress/Robotic-Process-Automation-Using-UiPath-StudioX`
    `Chapter_3-TextManipulationExercise/Main.xaml`で確認した構成——
    `SourceText`/`OutputText`+`.Body`配下`ActivityAction`
    (`DelegateInArgument`無し)+`Sequence`に`FindAndReplace`/`Trim`/
    `ToUpperLower`TextModificationを順番に並べる。"""
    xml = (
        f"<ui:ModifyText {_TEXT_MODIFICATIONS_XMLNS} "
        'DisplayName="Modify Text" OutputText="[Saved]" SourceText="[Raw]">'
        "<ui:ModifyText.Body>"
        "<ActivityAction>"
        '<Sequence DisplayName="Do">'
        '<ucat:FindAndReplaceTextModification DisplayName="Find and '
        'replace text" ReplaceText="_" SearchText="%" />'
        '<ucat:TrimTextModification DisplayName="Trim text" />'
        '<ucat:ToUpperLowerTextModification '
        'DisplayName="Text to Upper/Lowercase" '
        'ModificationType="Lowercase" />'
        "</Sequence>"
        "</ActivityAction>"
        "</ui:ModifyText.Body>"
        "</ui:ModifyText>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ModifyTextNode)
    assert node.source_text == VbExpr(text="Raw")
    assert node.output_text == VbExpr(text="Saved")
    assert len(node.body) == 3
    find_replace, trim, case = node.body
    assert isinstance(find_replace, FindAndReplaceTextModificationNode)
    assert find_replace.search_text == Literal(value="%")
    assert find_replace.replace_text == Literal(value="_")
    assert find_replace.match_case is None
    assert isinstance(trim, TrimTextModificationNode)
    assert isinstance(case, ToUpperLowerTextModificationNode)
    assert case.modification_type == "Lowercase"


def test_modify_date_wraps_find_start_end_date_modification_child():
    """知見273: `ui:ModifyDate`(discovery-fresh-pass-9で発見、タグ名
    限定GitHub検索で12件ヒット)。実機`AravindS-26/Fitness_Tracker`の
    `Main.xaml`で確認した構成——`SourceDate`/`OutDate`+`.Body`配下
    `ActivityAction`+`Sequence`に`FindStartEndDateModification
    Location="LastDay" TimeUnit="Month"`(今月の最終日を求める)1個
    のみ。`SourceDate="[Today]"`というVB組み込み識別子も確認。"""
    xml = (
        f"<ui:ModifyDate {_DATE_MODIFICATIONS_XMLNS} "
        'CustomDateFormat="{x:Null}" OutText="{x:Null}" '
        'DisplayName="Modify Date" OutDate="[lastday]" SourceDate="[Today]">'
        "<ui:ModifyDate.Body>"
        "<ActivityAction>"
        '<Sequence DisplayName="Do">'
        '<ucad:FindStartEndDateModification '
        'DisplayName="Find Start/End of Week/Month/Year" '
        'Location="LastDay" TimeUnit="Month" />'
        "</Sequence>"
        "</ActivityAction>"
        "</ui:ModifyDate.Body>"
        "</ui:ModifyDate>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ModifyDateNode)
    assert node.source_date == VbExpr(text="Today")
    assert node.out_date == VbExpr(text="lastday")
    assert node.out_text is None
    assert node.custom_date_format is None
    assert len(node.body) == 1
    child = node.body[0]
    assert isinstance(child, FindStartEndDateModificationNode)
    assert child.location == "LastDay"
    assert child.time_unit == "Month"


def test_find_and_replace_text_modification_with_match_case():
    """知見224: `MatchCase="True"`が実機(`ok-omes-escrow/...`)で確認
    できた唯一の非既定値——省略時は公式ドキュメント確認済みの既定
    `False`(大文字小文字を区別しない一致)。"""
    xml = (
        f"<ucat:FindAndReplaceTextModification {_TEXT_MODIFICATIONS_XMLNS} "
        'MatchCase="True" ReplaceText="[Config(&quot;x&quot;).ToString]" '
        'SearchText="&lt;ProcessName&gt;" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, FindAndReplaceTextModificationNode)
    assert node.match_case == "True"
    assert node.search_text == Literal(value="<ProcessName>")


def test_invoke_code(main_wf):
    invoke_code = main_wf.root.body[14]
    assert isinstance(invoke_code, InvokeCodeNode)
    assert invoke_code.code == "content=content.ToUpper()"
    assert invoke_code.arguments["myArg"] == VbExpr(text="content")


def test_break_and_parallel(main_wf):
    assert isinstance(main_wf.root.body[15], BreakNode)
    parallel = main_wf.root.body[16]
    assert isinstance(parallel, ParallelNode)
    assert len(parallel.branches) == 1
    assert isinstance(parallel.branches[0], AssignNode)


def test_continue_properties():
    """知見226: `ui:Continue`(`Break`(知見18)と同じ属性無しの
    自己終了タグ、タグ名限定GitHub検索で458件ヒット)。ground-truth・
    実機(`PacktPublishing/Robotic-Process-Automation-RPA-for-
    Developers`の`ControlFlows.xaml`等)いずれも`<ui:Continue />`に
    完全一致。"""
    xml = f"<ui:Continue {_UI_XMLNS} />"
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ContinueNode)


def test_return_properties():
    """知見238: `ui:Return`(`Break`/`Continue`と同じ属性無しの
    自己終了タグ、タグ名限定GitHub検索で82件ヒット)。実機
    `crcnum4/UP_Loan_Prescreen`の`Meridian/AutoApprove.xaml`で確認
    した構成——`ui:IfElseIfBlock.Then`内の早期終了として使用、
    `<ui:Return />`に完全一致。"""
    xml = f"<ui:Return {_UI_XMLNS} />"
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ReturnNode)


def test_start_timer_properties():
    """知見271: `ui:StartTimer`(discovery-fresh-pass-9で発見、タグ名
    限定GitHub検索で14件ヒット)。実機`paulsamuel-w-e/UiPath-Projects`
    の`SimpleWorkflow/Main.xaml`で確認した構成——`Timer`属性1個のみ。"""
    xml = f"<ui:StartTimer {_UI_XMLNS} DisplayName=\"Start Timer\" Timer=\"[start_time]\" />"
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, StartTimerNode)
    assert node.timer == VbExpr(text="start_time")
    assert node.display_name == "Start Timer"


def test_stop_timer_properties():
    """知見271: `ui:StopTimer`。実機`paulsamuel-w-e/UiPath-Projects`で
    確認した構成——`StartTimer`と同じ変数を参照する。"""
    xml = f"<ui:StopTimer {_UI_XMLNS} DisplayName=\"Stop Timer\" Timer=\"[start_time]\" />"
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, StopTimerNode)
    assert node.timer == VbExpr(text="start_time")


def test_reset_timer_properties():
    """知見271: `ui:ResetTimer`。実機`WasserstromPAteam/
    GPO-Roster-Avendra`で確認した構成——`Timer11`という変数名。"""
    xml = f"<ui:ResetTimer {_UI_XMLNS} DisplayName=\"Reset Timer\" Timer=\"[Timer11]\" />"
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ResetTimerNode)
    assert node.timer == VbExpr(text="Timer11")


def test_resume_timer_properties():
    """知見271: `ui:ResumeTimer`。ground-truth(`marcelocruzrpa/
    uipath-ai-skills`)で確認した構成——`Timer`属性1個のみ。"""
    xml = f"<ui:ResumeTimer {_UI_XMLNS} DisplayName=\"Resume Timer\" Timer=\"[Timer11]\" />"
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ResumeTimerNode)
    assert node.timer == VbExpr(text="Timer11")


def test_beep_properties():
    """知見277: `ui:Beep`(discovery-fresh-pass-10で発見、`Break`/
    `Continue`/`Return`と同じ属性無しの自己終了タグ、タグ名限定GitHub
    検索で約13件ヒット)。実機`kckustomac/rpa-devops`の`Main.xaml`で
    確認した構成——`<ui:Beep />`に完全一致。"""
    xml = f"<ui:Beep {_UI_XMLNS} />"
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, BeepNode)


def test_if_else_if_v2_simple_if_else():
    """知見239: `ui:IfElseIfV2`(タグ名限定GitHub検索で390件ヒット)。
    実機`vajrang-b/UiPathIn30Days`(`Task30/Main.xaml`等)相当の構成——
    `Condition`+`.Then`+`.Else`はあるが`.ElseIfs`
    (`BindingList<ui:IfElseIfBlock>`)が常に空のif/else構成。`.Then`/
    `.Else`は`If.Then`/`.Else`(知見5、複数ステップの時だけラップ)とは
    異なり実機では常に`Sequence`でラップされる。"""
    xml = (
        f"<ui:IfElseIfV2 {_UI_XMLNS} "
        'xmlns:sc="clr-namespace:System.ComponentModel;assembly=System.ComponentModel.TypeConverter" '
        'Condition="[CInt(CurrentRow(0))&lt;100]" DisplayName="Else if">'
        "<ui:IfElseIfV2.Else>"
        '<Sequence DisplayName="Else"><ui:Break /></Sequence>'
        "</ui:IfElseIfV2.Else>"
        "<ui:IfElseIfV2.ElseIfs>"
        '<sc:BindingList x:TypeArguments="ui:IfElseIfBlock" AllowEdit="True" '
        'AllowNew="True" AllowRemove="True" RaiseListChangedEvents="True" />'
        "</ui:IfElseIfV2.ElseIfs>"
        "<ui:IfElseIfV2.Then>"
        '<Sequence DisplayName="Then"><ui:Continue /></Sequence>'
        "</ui:IfElseIfV2.Then>"
        "</ui:IfElseIfV2>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, IfElseIfV2Node)
    assert node.condition == VbExpr(text="CInt(CurrentRow(0))<100")
    assert len(node.then_body) == 1
    assert isinstance(node.then_body[0], ContinueNode)
    assert node.else_ifs == []
    assert len(node.else_body) == 1
    assert isinstance(node.else_body[0], BreakNode)


def test_if_else_if_v2_populated_else_ifs():
    """知見239: `ui:IfElseIfV2.ElseIfs`が実際に1件以上の
    `ui:IfElseIfBlock BlockType="ElseIf"`を含むif/elif/else構成。
    実機`HarshShindeTR/APISanity/Main.xaml`・`SagarYelmarTR/
    TaxCaddy_sanity/Main.xaml`で確認済みの構造。`IfElseIfBlock.Then`は
    単一アクティビティでも常に`Sequence DisplayName="Body"`で明示的に
    ラップされる(知見224の`ModifyText`と同じ「常にラップ」構造)。"""
    xml = (
        f"<ui:IfElseIfV2 {_UI_XMLNS} "
        'xmlns:sc="clr-namespace:System.ComponentModel;assembly=System.ComponentModel.TypeConverter" '
        'Condition="[in_Dispatcher]" DisplayName="Else If">'
        "<ui:IfElseIfV2.Else>"
        '<Sequence DisplayName="Else"><ui:Break /></Sequence>'
        "</ui:IfElseIfV2.Else>"
        "<ui:IfElseIfV2.ElseIfs>"
        '<sc:BindingList x:TypeArguments="ui:IfElseIfBlock" AllowEdit="True" '
        'AllowNew="True" AllowRemove="True" RaiseListChangedEvents="True">'
        '<ui:IfElseIfBlock BlockType="ElseIf" Condition="[isBusinessException]" '
        'DisplayName="If else if block">'
        "<ui:IfElseIfBlock.Then>"
        '<Sequence DisplayName="Body"><ui:Continue /></Sequence>'
        "</ui:IfElseIfBlock.Then>"
        "</ui:IfElseIfBlock>"
        "</sc:BindingList>"
        "</ui:IfElseIfV2.ElseIfs>"
        "<ui:IfElseIfV2.Then>"
        '<Sequence DisplayName="Then"><ui:Break /></Sequence>'
        "</ui:IfElseIfV2.Then>"
        "</ui:IfElseIfV2>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, IfElseIfV2Node)
    assert node.condition == VbExpr(text="in_Dispatcher")
    assert len(node.else_ifs) == 1
    block = node.else_ifs[0]
    assert isinstance(block, IfElseIfBlockNode)
    assert block.display_name == "If else if block"
    assert block.condition == VbExpr(text="isBusinessException")
    assert len(block.then_body) == 1
    assert isinstance(block.then_body[0], ContinueNode)


def test_add_log_fields_properties():
    """知見240: `ui:AddLogFields`(タグ名限定GitHub検索で1880件ヒット、
    今回の発見パス全体で最も高い実機利用率)。ground-truth
    (`marcelocruzrpa/uipath-ai-skills`)は空の`Fields=Dictionary<String,
    InArgument>`のみ。実機は公式`UiPath/Community.Activities`の
    REFrameworkテンプレート(`Templates/ReFrameWork/Main.xaml`)で確認
    ——populated時は`<scg:Dictionary>`ラッパー自体が無くなり各エントリが
    `x:Key`付き`<InArgument x:TypeArguments="x:String" x:Key="...">`
    として直接の子になる(知見104の`HttpClient.Headers`と同じ
    `_xkey_dict_entries`直列化パターン)。"""
    xml = (
        f"<ui:AddLogFields {_UI_XMLNS} "
        'xmlns:scg="clr-namespace:System.Collections.Generic;'
        'assembly=System.Private.CoreLib" DisplayName="Add Log Fields">'
        "<ui:AddLogFields.Fields>"
        '<InArgument x:TypeArguments="x:String" x:Key="logF_BusinessProcessName">'
        '[Config("logF_BusinessProcessName").ToString]</InArgument>'
        "</ui:AddLogFields.Fields>"
        "</ui:AddLogFields>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, AddLogFieldsNode)
    assert node.fields == {
        "logF_BusinessProcessName": VbExpr(text='Config("logF_BusinessProcessName").ToString')
    }


def test_add_log_fields_empty_fields():
    """知見240: ground-truthの空`Fields`形
    (`<scg:Dictionary x:TypeArguments="x:String, InArgument" />`、
    子要素無しの自己終了タグ)も空dictとして正しくパースされることを
    確認する。"""
    xml = (
        f"<ui:AddLogFields {_UI_XMLNS} "
        'xmlns:scg="clr-namespace:System.Collections.Generic;'
        'assembly=System.Private.CoreLib">'
        "<ui:AddLogFields.Fields>"
        '<scg:Dictionary x:TypeArguments="x:String, InArgument" />'
        "</ui:AddLogFields.Fields>"
        "</ui:AddLogFields>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, AddLogFieldsNode)
    assert node.fields == {}


def test_remove_log_fields_properties():
    """知見240: `ui:RemoveLogFields`(`AddLogFields`の対、GitHubタグ名
    限定検索で918件ヒット)。実機は同じ公式REFrameworkテンプレート
    (`Templates/ReFrameWork/Framework/SetTransactionStatus.xaml`)で確認
    ——`<scg:List x:TypeArguments="InArgument(x:String)" Capacity="N">`
    配下に素のテキストのフィールド名リテラルが並ぶ、既存の
    `_parse_property_element_list`(知見207・218)がそのまま対応する形。"""
    xml = (
        f"<ui:RemoveLogFields {_UI_XMLNS} "
        'xmlns:scg="clr-namespace:System.Collections.Generic;'
        'assembly=System.Private.CoreLib" '
        'DisplayName="Remove Transaction log fields">'
        "<ui:RemoveLogFields.Fields>"
        '<scg:List x:TypeArguments="InArgument(x:String)" Capacity="2">'
        '<InArgument x:TypeArguments="x:String">logF_TransactionStatus</InArgument>'
        '<InArgument x:TypeArguments="x:String">logF_TransactionNumber</InArgument>'
        "</scg:List>"
        "</ui:RemoveLogFields.Fields>"
        "</ui:RemoveLogFields>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, RemoveLogFieldsNode)
    assert node.fields == [
        Literal(value="logF_TransactionStatus"),
        Literal(value="logF_TransactionNumber"),
    ]


def test_remove_log_fields_empty_fields():
    """知見240: ground-truthの空`Fields`形
    (`<scg:List x:TypeArguments="InArgument(x:String)" Capacity="0" />`)
    も空リストとして正しくパースされることを確認する。"""
    xml = (
        f"<ui:RemoveLogFields {_UI_XMLNS} "
        'xmlns:scg="clr-namespace:System.Collections.Generic;'
        'assembly=System.Private.CoreLib">'
        "<ui:RemoveLogFields.Fields>"
        '<scg:List x:TypeArguments="InArgument(x:String)" Capacity="0" />'
        "</ui:RemoveLogFields.Fields>"
        "</ui:RemoveLogFields>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, RemoveLogFieldsNode)
    assert node.fields == []


def test_deserialize_json_properties():
    """知見241: `ui:DeserializeJson<njl:JObject>`(タグ名限定GitHub検索で
    1230件ヒット)。実機`andumorie/uipath-face-recognition-framework`の
    `Main-Identify.xaml`相当の構成——`x:TypeArguments="njl:JObject"`+
    `JsonObject`(出力変数名の素のVB式)+`JsonString`(入力)。"""
    xml = (
        f"<ui:DeserializeJson {_UI_XMLNS} "
        'x:TypeArguments="njl:JObject" DisplayName="Deserialize JSON" '
        'JsonObject="[DesResponse]" JsonString="[FormOutput]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, DeserializeJsonNode)
    assert node.type_argument == "njl:JObject"
    assert node.json_object == VbExpr(text="DesResponse")
    assert node.json_string == VbExpr(text="FormOutput")


def test_deserialize_json_with_csharp_expression_arguments_declines_to_none():
    """知見241: `hknaksoy/AI-Powered-Document-Analyzer-UiPath`の
    `Main.xaml`相当の構成——C#式言語プロジェクト(知見129・136で既に
    確立済みの「`CSharpValue`/`CSharpReference`はでっち上げず`None`へ
    倒す」既存方針)が`JsonObject`/`JsonString`をプロパティ要素形
    (`<InArgument><CSharpReference>...</CSharpReference></InArgument>`)
    で直列化する場合、両方とも`None`になることを確認する(新規コードは
    一切不要、既存の`_in_argument_property_expr`がそのまま対応)。"""
    xml = (
        f"<ui:DeserializeJson {_UI_XMLNS} x:TypeArguments=\"njl:JObject\" "
        'JsonSample="{x:Null}" DisplayName="Deserialize JSON">'
        "<ui:DeserializeJson.JsonObject>"
        '<OutArgument x:TypeArguments="njl:JObject">'
        '<CSharpReference x:TypeArguments="njl:JObject">resp</CSharpReference>'
        "</OutArgument>"
        "</ui:DeserializeJson.JsonObject>"
        "<ui:DeserializeJson.JsonString>"
        '<InArgument x:TypeArguments="x:String">'
        '<CSharpValue x:TypeArguments="x:String">responseString</CSharpValue>'
        "</InArgument>"
        "</ui:DeserializeJson.JsonString>"
        "</ui:DeserializeJson>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, DeserializeJsonNode)
    assert node.json_object is None
    assert node.json_string is None


def test_deserialize_json_array_properties():
    """知見245: `ui:DeserializeJsonArray`(`DeserializeJson<njl:JObject>`
    (知見241)の兄弟活動、タグ名限定GitHub検索で142件ヒット)。
    `DeserializeJson`と違いジェネリックではない(`x:TypeArguments`無し)
    ——実機`base64ai/uipath-samples`の`Sequences/Base64.ai Facial
    Recognition.xaml`相当の構成。"""
    xml = (
        f"<ui:DeserializeJsonArray {_UI_XMLNS} "
        'DisplayName="Deserialize JSON Array" '
        'JsonArray="[formattedJson]" JsonString="[base64aiResponse]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, DeserializeJsonArrayNode)
    assert node.json_array == VbExpr(text="formattedJson")
    assert node.json_string == VbExpr(text="base64aiResponse")


def test_deserialize_json_array_with_chained_json_object_source():
    """実機`vajrang-b/UiPathIn30Days`の`SourceCode/2024/Projects/April
    2024/RandomuserMeApi/Main.xaml`相当の構成——`JsonString`が別の
    `DeserializeJson`出力からの`JObject("key").ToString()`連鎖式。"""
    xml = (
        f"<ui:DeserializeJsonArray {_UI_XMLNS} "
        'DisplayName="Deserialize JSON Array" '
        'JsonArray="[_out_DeserializeJsonArray_1__JsonArray]" '
        'JsonString="[_out_DeserializeJson_Generic_1_1__JsonObject(&quot;results&quot;).ToString()]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, DeserializeJsonArrayNode)
    assert node.json_array == VbExpr(text="_out_DeserializeJsonArray_1__JsonArray")
    assert node.json_string == VbExpr(
        text='_out_DeserializeJson_Generic_1_1__JsonObject("results").ToString()'
    )


def test_repeat_number_of_times_x_properties():
    """知見227: `ui:RepeatNumberOfTimesX`(`ForEach`(知見5)と同じ
    `ActivityAction`+`DelegateInArgument`構造、タグ名限定GitHub検索で
    265件ヒット)。実機`vajrang-b/UiPathIn30Days`相当の構成——
    `NumberOfTimes`+`StartAt`+`CurrentItem`。"""
    xml = (
        f"<ui:RepeatNumberOfTimesX {_UI_XMLNS} "
        'DisplayName="Repeat" NumberOfTimes="[arrayLength]" StartAt="1">'
        "<ui:RepeatNumberOfTimesX.Body>"
        '<ActivityAction x:TypeArguments="x:Int32">'
        "<ActivityAction.Argument>"
        '<DelegateInArgument x:TypeArguments="x:Int32" Name="CurrentItem" />'
        "</ActivityAction.Argument>"
        '<Sequence DisplayName="Do">'
        '<ui:LogMessage DisplayName="Log" Level="Info" Message="[CurrentItem]" />'
        "</Sequence>"
        "</ActivityAction>"
        "</ui:RepeatNumberOfTimesX.Body>"
        "</ui:RepeatNumberOfTimesX>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, RepeatNumberOfTimesXNode)
    assert node.number_of_times == VbExpr(text="arrayLength")
    assert node.start_at == Literal(value="1")
    assert node.item_var == "CurrentItem"
    assert len(node.body) == 1
    assert isinstance(node.body[0], LogMessageNode)


def test_repeat_number_of_times_x_start_at_omitted():
    """知見227: 実機`Apress/Robotic-Process-Automation-Using-UiPath-
    StudioX`で確認済み——`StartAt`省略も実在する(公式ドキュメント
    確認済みの既定値`1`はコード生成側で補う、パーサー自体は`None`の
    まま保持する)。"""
    xml = (
        f"<ui:RepeatNumberOfTimesX {_UI_XMLNS} "
        'DisplayName="Repeat Number Of Times" NumberOfTimes="[3]">'
        "<ui:RepeatNumberOfTimesX.Body>"
        '<ActivityAction x:TypeArguments="x:Int32">'
        "<ActivityAction.Argument>"
        '<DelegateInArgument x:TypeArguments="x:Int32" Name="CurrentItem" />'
        "</ActivityAction.Argument>"
        '<Sequence DisplayName="Do" />'
        "</ActivityAction>"
        "</ui:RepeatNumberOfTimesX.Body>"
        "</ui:RepeatNumberOfTimesX>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, RepeatNumberOfTimesXNode)
    assert node.start_at is None


def test_excel_application_scope(main_wf):
    scope = main_wf.root.body[17]
    assert isinstance(scope, ExcelApplicationScopeNode)
    assert scope.workbook_path == "wb.xlsx"
    assert scope.scope_var == "ExcelWorkbookScope"
    assert len(scope.body) == 1
    assert isinstance(scope.body[0], ExcelWriteCellNode)
    assert scope.body[0].cell == Literal(value="A1")
    assert scope.body[0].sheet_name == "Sheet1"


def test_comment_out_unwraps_body_sequence():
    """知見225: `ui:CommentOut`(タグ名限定GitHub検索で5056件ヒット
    ——既実装活動の中でも最多クラス)。実機
    `SuneetPatil/IRCTC-tatkal-booking`で確認した構造——
    `AttachWindow`(知見153)と同じ`ActivityAction`ラップ無しの
    直接`Sequence`、属性は`DisplayName`のみ。"""
    xml = (
        f"<ui:CommentOut {_UI_XMLNS} "
        'DisplayName="Comment Out">'
        "<ui:CommentOut.Body>"
        '<Sequence DisplayName="Ignored Activities">'
        '<ui:SendHotkey DisplayName="Esc" Key="esc" />'
        "</Sequence>"
        "</ui:CommentOut.Body>"
        "</ui:CommentOut>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, CommentOutNode)
    assert node.display_name == "Comment Out"
    assert len(node.body) == 1
    assert isinstance(node.body[0], SendHotkeyNode)


def test_attach_window_unwraps_body_sequence():
    """知見153: `ui:AttachWindow`(GitHub code searchで1100件ヒット)。
    `AI-Dep/AI-Antigravity`の実機XAMLで確認した構造——
    `ExcelApplicationScope`/`WordApplicationScope`とは違い
    `ActivityAction`+`DelegateInArgument`のラッパーを持たず、
    `.Body`配下に直接`Sequence`が1つ入るだけの単純な形
    (`ForEach.Body`/`While.Body`と同じ`_unwrap_body_sequence`パターン)。"""
    xml = (
        f"<ui:AttachWindow {_UI_XMLNS} "
        'DisplayName="Attach to Notepad" '
        'Selector="&lt;wnd app=\'notepad.exe\' /&gt;">'
        "<ui:AttachWindow.Body>"
        '<Sequence DisplayName="Body">'
        '<ui:SendHotkey DisplayName="Esc" Key="esc" />'
        "</Sequence>"
        "</ui:AttachWindow.Body>"
        "</ui:AttachWindow>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, AttachWindowNode)
    assert "notepad.exe" in node.selector
    assert node.display_name == "Attach to Notepad"
    assert len(node.body) == 1
    assert isinstance(node.body[0], SendHotkeyNode)


def test_window_scope_reuses_attach_window_node():
    """知見158: `ui:WindowScope`(GitHub code searchで1688件ヒット
    ——`AttachWindow`の1100件より多い!)は`AttachWindow`と同義の別
    活動(`DisplayName`が常に`"Attach Window '...'"`になる、実機9件以上
    で確認)。構造は`OpenApplication`(知見154)と同じ`ActivityAction`+
    `DelegateInArgument`のラッパーを持つが、意味論は`AttachWindow`と
    同じため同じ`AttachWindowNode`を返す。"""
    xml = (
        f"<ui:WindowScope {_UI_XMLNS} "
        'ApplicationWindow="{x:Null}" SearchScope="{x:Null}" '
        'TimeoutMS="{x:Null}" Window="{x:Null}" '
        'DisplayName="Attach Window \'Calculator Applicati\'" '
        'Selector="&lt;wnd app=\'notepad.exe\' /&gt;">'
        "<ui:WindowScope.Body>"
        '<ActivityAction x:TypeArguments="x:Object">'
        "<ActivityAction.Argument>"
        '<DelegateInArgument x:TypeArguments="x:Object" Name="ContextTarget" />'
        "</ActivityAction.Argument>"
        '<Sequence DisplayName="Do">'
        '<ui:SendHotkey DisplayName="Esc" Key="esc" />'
        "</Sequence>"
        "</ActivityAction>"
        "</ui:WindowScope.Body>"
        "</ui:WindowScope>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, AttachWindowNode)
    assert "notepad.exe" in node.selector
    assert node.display_name == "Attach Window 'Calculator Applicati'"
    assert len(node.body) == 1
    assert isinstance(node.body[0], SendHotkeyNode)
    assert node.application_window is None
    assert node.search_scope is None
    assert node.timeout_ms is None
    assert node.window is None


def test_browser_scope_reuses_attach_window_node():
    """知見161: `ui:BrowserScope`(「Attach Browser」、GitHub code
    searchで3388件ヒット——`WindowScope`よりさらに多い)。構造は
    `WindowScope`と同じ`ActivityAction`+`DelegateInArgument`ラッパー
    (`PacktPublishing/Robotic-Process-Automation-Projects`等の実機XAML
    で確認)で、意味論も同じ(既存ブラウザに接続して`Body`を実行)ため
    同じ`AttachWindowNode`を返す。"""
    xml = (
        f"<ui:BrowserScope {_UI_XMLNS} "
        'Browser="{x:Null}" SearchScope="{x:Null}" TimeoutMS="{x:Null}" '
        'UiBrowser="{x:Null}" BrowserType="Chrome" '
        'DisplayName="Attach Browser \'chrome.exe Home\'" '
        'Selector="&lt;html app=\'chrome.exe\' /&gt;">'
        "<ui:BrowserScope.Body>"
        '<ActivityAction x:TypeArguments="x:Object">'
        "<ActivityAction.Argument>"
        '<DelegateInArgument x:TypeArguments="x:Object" Name="ContextTarget" />'
        "</ActivityAction.Argument>"
        '<Sequence DisplayName="Do">'
        '<ui:SendHotkey DisplayName="Esc" Key="esc" />'
        "</Sequence>"
        "</ActivityAction>"
        "</ui:BrowserScope.Body>"
        "</ui:BrowserScope>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, AttachWindowNode)
    assert "chrome.exe" in node.selector
    assert node.display_name == "Attach Browser 'chrome.exe Home'"
    assert len(node.body) == 1
    assert isinstance(node.body[0], SendHotkeyNode)
    assert node.browser is None
    assert node.browser_type == "Chrome"
    assert node.ui_browser is None
    assert node.search_scope is None
    assert node.timeout_ms is None


def test_browser_scope_null_selector_with_browser_is_not_a_selector():
    """実コーパス(PacktPublishing の 5 件)の `Browser="[b]" Selector="{x:Null}"` は Browser だけの指定。"""
    xml = (
        f"<ui:BrowserScope {_UI_XMLNS} "
        'Selector="{x:Null}" Browser="[b]" BrowserType="Chrome" DisplayName="Attach Browser">'
        "<ui:BrowserScope.Body>"
        '<ActivityAction x:TypeArguments="x:Object"><Sequence /></ActivityAction>'
        "</ui:BrowserScope.Body>"
        "</ui:BrowserScope>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert node.selector is None


def test_open_application_unwraps_activity_action_body():
    """知見154: `ui:OpenApplication`。`AttachWindow`(知見153)とは違い
    `ActivityAction`+`DelegateInArgument`のラッパーを持つ(実機
    `PacktPublishing/Robotic-Process-Automation-RPA-for-Developers`の
    `KeyboardActions.xaml`で確認: `DelegateInArgument.Name`は
    `"ContextTarget"`固定)——`ExcelApplicationScope`と同じ構造。"""
    xml = (
        f"<ui:OpenApplication {_UI_XMLNS} "
        'DisplayName="Open Application \'notepad.exe\'" '
        'FileName="C:\\Windows\\System32\\notepad.exe" '
        'Selector="&lt;wnd app=\'notepad.exe\' /&gt;">'
        "<ui:OpenApplication.Body>"
        '<ActivityAction x:TypeArguments="x:Object">'
        "<ActivityAction.Argument>"
        '<DelegateInArgument x:TypeArguments="x:Object" Name="ContextTarget" />'
        "</ActivityAction.Argument>"
        '<Sequence DisplayName="Do">'
        '<ui:SendHotkey DisplayName="Esc" Key="esc" />'
        "</Sequence>"
        "</ActivityAction>"
        "</ui:OpenApplication.Body>"
        "</ui:OpenApplication>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, OpenApplicationNode)
    assert node.file_name == Literal(value="C:\\Windows\\System32\\notepad.exe")
    assert "notepad.exe" in node.selector
    assert len(node.body) == 1
    assert isinstance(node.body[0], SendHotkeyNode)


def test_open_application_dynamic_file_name_and_nullable_attrs():
    """知見154: `FileName`は実機で動的VB式の実例も確認済み
    (`piyushagarwal08/JU-Notes`の`[in_Config("UiDemoPath").ToString]`)。
    `Arguments`/`WorkingDirectory`/`ApplicationWindow`/`TimeoutMS`/
    `ContinueOnError`は`{x:Null}`(未設定、`None`に正規化される)。"""
    xml = (
        f"<ui:OpenApplication {_UI_XMLNS} "
        'ApplicationWindow="{x:Null}" Arguments="{x:Null}" '
        'TimeoutMS="{x:Null}" WorkingDirectory="{x:Null}" '
        'DisplayName="Open Application" '
        'FileName="[in_Config(&quot;UiDemoPath&quot;).ToString]" '
        'Selector="&lt;wnd app=\'uidemo.exe\' /&gt;" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, OpenApplicationNode)
    assert node.file_name == VbExpr(text='in_Config("UiDemoPath").ToString')
    assert node.arguments is None
    assert node.working_directory is None
    assert node.application_window is None
    assert node.timeout_ms is None
    assert node.continue_on_error is None
    assert node.body == []


def test_start_process_properties():
    """知見247: `ui:StartProcess`(タグ名限定GitHub検索で458件ヒット)。
    `.NET Process.Start()`相当のOSレベルプロセス起動——実機
    `cameronmcnz/uipath-tutorials`の`Xample07/Main.xaml`で確認した
    実例。"""
    xml = (
        f"<ui:StartProcess {_UI_XMLNS} Arguments=\"{{x:Null}}\" "
        'WorkingDirectory="{x:Null}" DisplayName="Start Process" '
        'FileName="[file.ToString]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, StartProcessNode)
    assert node.file_name == VbExpr(text="file.ToString")
    assert node.arguments is None
    assert node.working_directory is None
    assert node.execution_type is None
    assert node.continue_on_error is None


def test_open_browser_url_and_browser_type():
    """知見168: `ui:OpenBrowser`(GitHub code searchで2648件ヒット)。
    `OpenApplication`と同じ`ActivityAction`+`DelegateInArgument`
    ラッパーを持つが`Target`/`Selector`は一切持たない(既存ウィンドウ
    に接続するのではなく新しいブラウザインスタンスを起動する活動の
    ため)。実機(`PacktPublishing/Robotic-Process-Automation-RPA-for-
    Developers`)で確認した属性構成をそのまま再現する。"""
    xml = (
        f"<ui:OpenBrowser {_UI_XMLNS} "
        'UiBrowser="{x:Null}" BrowserType="IE" DisplayName="Open Browser" '
        'Hidden="False" NewSession="True" Private="False" '
        'Url="https://www.google.com/">'
        "<ui:OpenBrowser.Body>"
        '<ActivityAction x:TypeArguments="x:Object">'
        "<ActivityAction.Argument>"
        '<DelegateInArgument x:TypeArguments="x:Object" Name="ContextTarget" />'
        "</ActivityAction.Argument>"
        '<Sequence DisplayName="Do">'
        '<ui:SendHotkey DisplayName="Esc" Key="esc" />'
        "</Sequence>"
        "</ActivityAction>"
        "</ui:OpenBrowser.Body>"
        "</ui:OpenBrowser>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, OpenBrowserNode)
    assert node.url == Literal(value="https://www.google.com/")
    assert node.browser_type == "IE"
    assert node.hidden == Literal(value="False")
    assert node.new_session == Literal(value="True")
    assert node.private == Literal(value="False")
    assert node.ui_browser is None
    assert node.communication_method is None
    assert len(node.body) == 1
    assert isinstance(node.body[0], SendHotkeyNode)


def test_open_browser_dynamic_url_and_output_binding():
    """知見168: `Url`は実機で動的VB式(`[NewsUrl]`、`allenlooplee/
    RPABook`)の実例も確認済み。`UiBrowser`は出力バインディングの実例
    (`[firefox]`、`piyushagarwal08/JU-Notes`)を確認済み。"""
    xml = (
        f"<ui:OpenBrowser {_UI_XMLNS} "
        'BrowserType="Firefox" UiBrowser="[firefox]" Url="[NewsUrl]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, OpenBrowserNode)
    assert node.url == VbExpr(text="NewsUrl")
    assert node.ui_browser == VbExpr(text="firefox")
    assert node.body == []


def test_word_application_scope_and_replace_text_in_document():
    """知見121: `ui:WordApplicationScope`+`ui:ReplaceTextInDocument`
    (`UiPath/skills`公式リポジトリの実機XAMLの属性構成をそのまま合成XML
    で再現する)。`_parse_excel_application_scope`と同じ
    `ActivityAction`+`DelegateInArgument`構造。"""
    xml = (
        f"<ui:WordApplicationScope {_UI_XMLNS} "
        'DisplayName="Word Application Scope" FileName="Output\\OfferLetter.docx" '
        'Visible="False">'
        "<ui:WordApplicationScope.Body>"
        '<ActivityAction x:TypeArguments="ui:WordDocument">'
        "<ActivityAction.Argument>"
        '<DelegateInArgument x:TypeArguments="ui:WordDocument" Name="WordDocumentScope" />'
        "</ActivityAction.Argument>"
        '<ui:ReplaceTextInDocument DisplayName="Replace Text in Document" '
        'Search="{{Candidate}}" Replace="[candidate]" />'
        "</ActivityAction>"
        "</ui:WordApplicationScope.Body>"
        "</ui:WordApplicationScope>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, WordApplicationScopeNode)
    assert node.file_name == "Output\\OfferLetter.docx"
    assert node.scope_var == "WordDocumentScope"
    assert len(node.body) == 1
    replace = node.body[0]
    assert isinstance(replace, WordReplaceTextNode)
    assert replace.search == Literal(value="{{Candidate}}")
    assert replace.replace == VbExpr(text="candidate")
    assert replace.display_name == "Replace Text in Document"


def test_power_point_application_scope_full_body():
    """知見274: `ui:PowerPointApplicationScope`(discovery-fresh-pass-9
    が発見、タグ名限定GitHub検索で多数の実機ヒット)。実機2件(公式
    `UiPath-Services/StudioTemplates`の`CreatePowerPointPresentation`
    テンプレート、`Apress/Robotic-Process-Automation-Using-UiPath-
    StudioX`の`Chapter_10-PresentationAutomationExercise/Main.xaml`)
    で確認した構成を合成XMLで再現する——`AutoSave="False"`+
    `CreateIfNotExists="True"`、子活動は明示的な`Presentation`引数を
    取る(`ExcelApplicationScope`/`WordApplicationScope`とは違う構造)。"""
    xml = (
        f"<ui:PowerPointApplicationScope {_UI_XMLNS} "
        'DisplayName="Use PowerPoint Presentation" Password="{x:Null}" '
        'AutoSave="False" CreateIfNotExists="True" '
        'PresentationPath="C:\\BookSamples\\Chapter_10\\ReportTemplate.pptm">'
        "<ui:PowerPointApplicationScope.Body>"
        '<ActivityAction x:TypeArguments="ui:IPresentationQuickHandle">'
        "<ActivityAction.Argument>"
        '<DelegateInArgument x:TypeArguments="ui:IPresentationQuickHandle" '
        'Name="ReportTemplatePPT" />'
        "</ActivityAction.Argument>"
        '<Sequence DisplayName="Do">'
        '<ui:FindAndReplaceTextInPresentation NumberOfReplacements="{x:Null}" '
        'DisplayName="Replace Text in Presentation" MatchCase="False" '
        'Presentation="[ReportTemplatePPT]" '
        'ReplaceWith="[Notes.Sheet(&quot;Date&quot;).Cell(&quot;Today&quot;)]" '
        'SearchFor="&lt;REPORTDATE&gt;" WholeWordsOnly="False" />'
        '<ui:InsertTextInPresentation DisplayName="Add Text to Slide" '
        'Presentation="[ReportTemplatePPT]" ShapeName="Title 1" '
        'SlideIndex="3" Text="Top Trending Products List" />'
        '<ui:SavePresentationFileAs DisplayName="Save PowerPoint File As" '
        'FilePath="[string.Format(&quot;C:\\Report_{0}&quot;, today)]" '
        'Presentation="[ReportTemplatePPT]" />'
        "</Sequence>"
        "</ActivityAction>"
        "</ui:PowerPointApplicationScope.Body>"
        "</ui:PowerPointApplicationScope>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, PowerPointApplicationScopeNode)
    assert node.presentation_path == "C:\\BookSamples\\Chapter_10\\ReportTemplate.pptm"
    assert node.scope_var == "ReportTemplatePPT"
    assert node.password is None
    assert node.auto_save == "False"
    assert node.create_if_not_exists == "True"
    assert len(node.body) == 3
    find_replace, insert_text, save_as = node.body
    assert isinstance(find_replace, FindAndReplaceTextInPresentationNode)
    assert find_replace.presentation == VbExpr(text="ReportTemplatePPT")
    assert find_replace.search_for == Literal(value="<REPORTDATE>")
    assert find_replace.replace_with == VbExpr(text='Notes.Sheet("Date").Cell("Today")')
    assert find_replace.match_case == "False"
    assert find_replace.number_of_replacements is None
    assert isinstance(insert_text, InsertTextInPresentationNode)
    assert insert_text.shape_name == Literal(value="Title 1")
    assert insert_text.slide_index == Literal(value="3")
    assert insert_text.text == Literal(value="Top Trending Products List")
    assert isinstance(save_as, SavePresentationFileAsNode)
    assert save_as.presentation == VbExpr(text="ReportTemplatePPT")
    assert save_as.file_path == VbExpr(text='string.Format("C:\\Report_{0}", today)')


def test_insert_slide_properties():
    """知見275: `ui:InsertSlide`(discovery-fresh-pass-10で発見、
    `ui:PowerPointApplicationScope`第2波活動の1件、タグ名限定GitHub
    検索で8件ヒット)。実機4件(公式`UiPath-Services/StudioTemplates`
    テンプレート含む)全てで完全に同一の構成を確認——`InsertType="End"`
    +`LayoutName="Title and Content"`+`SlideMasterName="(default)"`、
    `InsertedAtPosition`は新しいスライドの1始まり番号を返す出力。"""
    xml = (
        f"<ui:InsertSlide {_UI_XMLNS} "
        'DisplayName="Add New Slide" InsertPosition="{x:Null}" '
        'InsertType="End" InsertedAtPosition="[Saved.Values(Of Int32)'
        '(&quot;Added Slide Number&quot;)]" LayoutName="Title and Content" '
        'Presentation="[PowerPoint]" SlideMasterName="(default)" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, InsertSlideNode)
    assert node.presentation == VbExpr(text="PowerPoint")
    assert node.insert_type == "End"
    assert node.layout_name == Literal(value="Title and Content")
    assert node.slide_master_name == "(default)"
    assert node.inserted_at_position == VbExpr(
        text='Saved.Values(Of Int32)("Added Slide Number")'
    )


def test_delete_slide_properties():
    """知見275: `ui:DeleteSlide`(本調査最小の属性構成——`Presentation`
    +`DeletePosition`のみ)。実機`Apress/Robotic-Process-Automation-
    Using-UiPath-StudioX`で確認した構成。"""
    xml = (
        f"<ui:DeleteSlide {_UI_XMLNS} "
        'DeletePosition="1" DisplayName="Delete Slide" '
        'Presentation="[ReportTemplatePPT]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, DeleteSlideNode)
    assert node.presentation == VbExpr(text="ReportTemplatePPT")
    assert node.delete_position == Literal(value="1")


def test_word_replace_text_alternate_tag_name():
    """知見121: 実機で2つの異なるタグ名(`ui:ReplaceTextInDocument`/
    `ui:WordReplaceText`)を確認した——どちらも同じ`WordReplaceTextNode`
    へパースされる。"""
    xml = f'<ui:WordReplaceText {_UI_XMLNS} DisplayName="Replace Text" Search="[a]" Replace="[b]" />'
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, WordReplaceTextNode)
    assert node.search == VbExpr(text="a")
    assert node.replace == VbExpr(text="b")


_WORD_XMLNS = (
    'xmlns="http://schemas.microsoft.com/netfx/2009/xaml/activities" '
    'xmlns:p="http://schemas.uipath.com/workflow/activities/word" '
    'xmlns:ui="http://schemas.uipath.com/workflow/activities" '
    'xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"'
)


def test_word_application_scope_under_word_namespace_with_file_path_attribute():
    """知見258: Excel/Word/マウスキーボード網羅性向上の調査パスで発見した、
    知見121のground-truth(`UI_NS`+`FileName`属性)とは別の実機2件
    (`starmanfrommars/Robotic-Process-Automation-Lab`・`Apress/
    Robotic-Process-Automation-Using-UiPath-StudioX`)の直列化規約
    ——専用スキーマURI(`WORD_NS`)+`FilePath`属性。これを確認できる
    までは`WordApplicationScope`配下の`WordAppendText`/`WordSaveAs`/
    `WordReadText`が実機では一度も正しくパースされていなかった
    (名前空間不一致で丸ごと`UnknownActivityNode`へ落ちていた)。"""
    xml = (
        f"<p:WordApplicationScope {_WORD_XMLNS} "
        'DisplayName="Use Word File" FilePath="[docPath]">'
        "<p:WordApplicationScope.Body>"
        '<ActivityAction x:TypeArguments="ui:WordDocument">'
        "<ActivityAction.Argument>"
        '<DelegateInArgument x:TypeArguments="ui:WordDocument" Name="WordDocumentScope" />'
        "</ActivityAction.Argument>"
        '<p:WordAppendText DisplayName="Append Text" Text="." />'
        "</ActivityAction>"
        "</p:WordApplicationScope.Body>"
        "</p:WordApplicationScope>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, WordApplicationScopeNode)
    assert node.file_name == "[docPath]"
    assert len(node.body) == 1
    assert isinstance(node.body[0], WordAppendTextNode)


def test_word_append_text_properties():
    """知見258: `ui:WordAppendText`(実機2件で確認、143件ヒット)。
    `starmanfrommars/Robotic-Process-Automation-Lab`の実機XAMLで
    確認した構成——`Text`のみ、`NewLine`は現れない(公式ドキュメント
    確認済みの既定`True`)。"""
    xml = f'<p:WordAppendText {_WORD_XMLNS} DisplayName="Append Text" Text="." />'
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, WordAppendTextNode)
    assert node.text == Literal(value=".")
    assert node.new_line is None
    assert node.display_name == "Append Text"


def test_word_save_as_properties():
    """知見258: `ui:WordSaveAs`(実機2件で確認、65件ヒット)。拡張子
    無しのパス文字列を確認済み。"""
    xml = (
        f"<p:WordSaveAs {_WORD_XMLNS} "
        'DisplayName="Save Document As" FilePath="[outputPath]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, WordSaveAsNode)
    assert node.file_path == VbExpr(text="outputPath")
    assert node.save_as_file_type is None
    assert node.replace_existing is None


def test_word_read_text_properties():
    """知見258: `ui:WordReadText`(実機2件で確認、67件ヒット)。`Text`
    は出力(ドキュメント全文)。"""
    xml = f'<p:WordReadText {_WORD_XMLNS} DisplayName="Read Text" Text="[extractedText]" />'
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, WordReadTextNode)
    assert node.text == VbExpr(text="extractedText")


def test_word_add_image_properties_with_explicit_defaults():
    """知見260: `ui:WordAddImage`(実機3件で確認、49件ヒット)。
    `spritlesoftware/Uipath-RPA-AutomationProjects`の実機XAMLで確認
    した構成——`InsertRelativeTo`/`Position`が明示的に確認済みの
    既定値。"""
    xml = (
        f"<p:WordAddImage {_WORD_XMLNS} "
        'DisplayName="Add Picture" ImagePath="C:\\Users\\SPRITLE\\Pictures\\Cmd.png" '
        'InsertRelativeTo="Document" Position="End" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, WordAddImageNode)
    assert node.image_path == Literal(value="C:\\Users\\SPRITLE\\Pictures\\Cmd.png")
    assert node.insert_relative_to == "Document"
    assert node.position == "End"


def test_word_add_image_properties_with_omitted_defaults():
    """知見260: `Apress/Robotic-Process-Automation-Using-UiPath-StudioX`
    の実機XAMLで確認した構成——`InsertRelativeTo`/`Position`が完全に
    省略される実例(公式ドキュメント確認済みの既定値と同じ意味)。"""
    xml = (
        f"<p:WordAddImage {_WORD_XMLNS} "
        'DisplayName="Add Picture" ImagePath="C:\\BookSamples\\Chapter_06\\Input\\Damage_Evidence.jpg" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, WordAddImageNode)
    assert node.insert_relative_to is None
    assert node.position is None


def test_word_insert_data_table_properties_with_replace_position():
    """知見261: `ui:WordInsertDataTable`(実機2件で確認、28件ヒット)。
    `Apress/Robotic-Process-Automation-Using-UiPath-StudioX`の実機
    XAMLで確認した構成——`InsertRelativeTo="Text"`+`Position=
    "Replace"`、`DataTable`は「Modern Excel」ハンドルAPI呼び出し
    (`render_expr`未対応、VbExprとしてはそのまま捕捉される)。"""
    xml = (
        f"<p:WordInsertDataTable {_WORD_XMLNS} "
        'Bookmark="{x:Null}" OccurrenceIndex="{x:Null}" '
        'DataTable="[Invoice_Details.Table(&quot;Table1&quot;)]" '
        'DisplayName="Insert DataTable in Document" '
        'InsertRelativeTo="Text" Position="Replace" '
        'Text="&lt;INVOICEDETAILS&gt;" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, WordInsertDataTableNode)
    assert node.data_table == VbExpr(text='Invoice_Details.Table("Table1")')
    assert node.insert_relative_to == "Text"
    assert node.position == "Replace"
    assert node.text == Literal(value="<INVOICEDETAILS>")
    assert node.occurrence is None
    assert node.occurrence_index is None


def test_word_insert_data_table_with_curly_brace_escaped_text():
    """知見261: `hannannoor/supplyr-rpa`の実機XAMLで発見した、XAML標準の
    `{}`マークアップ拡張エスケープ接頭辞(`Text="{}{{LINE_ITEMS}}"`、
    実際の値は`{{LINE_ITEMS}}`のみ)——`_parse_expr`の汎用修正で対応
    できることを確認する(`ui:WordInsertDataTable`専用のロジックでは
    ない)。"""
    xml = (
        f"<p:WordInsertDataTable {_WORD_XMLNS} "
        'DataTable="[dt_POLines]" DisplayName="Insert DataTable in Document" '
        'InsertRelativeTo="Text" Position="After" Text="{}{{LINE_ITEMS}}" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, WordInsertDataTableNode)
    assert node.text == Literal(value="{{LINE_ITEMS}}")
    assert node.data_table == VbExpr(text="dt_POLines")
    assert node.position == "After"


def test_word_replace_picture_properties():
    """知見263: `ui:WordReplacePicture`(実機3件で確認、25件ヒット)。
    `Apress/Robotic-Process-Automation-Using-UiPath-StudioX`の実機
    XAMLで確認した構成——`PictureAltText`/`PicturePath`のみ。"""
    xml = (
        f"<p:WordReplacePicture {_WORD_XMLNS} "
        'DisplayName="Replace Picture" PictureAltText="&lt;SIGNATURE&gt;" '
        'PicturePath="C:\\BookSamples\\Chapter_06\\Input\\Signature.png" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, WordReplacePictureNode)
    assert node.picture_alt_text == Literal(value="<SIGNATURE>")
    assert node.picture_path == Literal(
        value="C:\\BookSamples\\Chapter_06\\Input\\Signature.png"
    )


def test_word_replace_picture_with_dynamic_values():
    """知見263: `ashimariyam/Employee_Onboarding_UiPath`の実機XAMLで
    確認した構成——`PicturePath`が動的VB式(`CurrentRow(...).ToString`)。"""
    xml = (
        f"<p:WordReplacePicture {_WORD_XMLNS} "
        'DisplayName="Replace Picture" PictureAltText="NEWCANDIDATE" '
        'PicturePath="[CurrentRow(&quot;PictureFIlePath&quot;).ToString]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, WordReplacePictureNode)
    assert node.picture_alt_text == Literal(value="NEWCANDIDATE")
    assert node.picture_path == VbExpr(text='CurrentRow("PictureFIlePath").ToString')


def test_send_outlook_mail_and_set_to_clipboard(main_wf):
    mail = main_wf.root.body[18]
    assert isinstance(mail, SendOutlookMailNode)
    assert mail.to == Literal(value="a@b.com")
    assert mail.subject == Literal(value="hi")

    clip = main_wf.root.body[19]
    assert isinstance(clip, SetToClipboardNode)
    assert clip.text == Literal(value="cliptext")


def test_send_mail_smtp_properties():
    """知見116: `ui:SendMail`(DisplayName「Send SMTP Mail Message」)。
    `cameronmcnz/uipath-tutorials`の実機保存済みXAML(Gmail SMTP送信)の
    属性構成をそのまま合成XMLで再現する。"""
    xml = (
        f"<ui:SendMail {_UI_XMLNS} "
        'xmlns:scg="clr-namespace:System.Collections.Generic;assembly=System" '
        'Bcc="{x:Null}" Cc="{x:Null}" From="{x:Null}" MailMessage="{x:Null}" '
        'Name="{x:Null}" TimeoutMS="{x:Null}" '
        'Body="Catch me outside, will you." DisplayName="Send SMTP Mail Message" '
        'Email="arpeeyeah@gmail.com" EnableSSL="True" IsBodyHtml="False" '
        'Password="100thMeridian" Port="465" SecureConnection="Auto" '
        'Server="smtp.gmail.com" Subject="Look at this attachment!" '
        'To="cameronmcnz@outlook.com">'
        "<ui:SendMail.Files>"
        '<scg:List x:TypeArguments="InArgument(x:String)" Capacity="0" />'
        "</ui:SendMail.Files>"
        "</ui:SendMail>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, SendMailNode)
    assert node.to == Literal(value="cameronmcnz@outlook.com")
    assert node.server == Literal(value="smtp.gmail.com")
    assert node.port == Literal(value="465")
    assert node.enable_ssl == "True"
    assert node.secure_connection == "Auto"
    assert node.has_populated_files is False
    assert node.from_ is None
    assert node.mail_message is None


def test_copy_file_properties():
    """知見117: `ui:CopyFile`。`allenlooplee/RPABook`の実機保存済みXAMLの
    属性構成をそのまま合成XMLで再現する。"""
    xml = (
        f"<ui:CopyFile {_UI_XMLNS} "
        'ContinueOnError="{x:Null}" Destination="[uploadFileName]" '
        'DisplayName="Copy File" Overwrite="False" Path="youqian.xlsx" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, CopyFileNode)
    assert node.path == Literal(value="youqian.xlsx")
    assert node.destination == VbExpr(text="uploadFileName")
    assert node.overwrite == "False"
    assert node.continue_on_error is None


def test_build_data_table_extracts_column_names_from_embedded_schema():
    """知見117: `ui:BuildDataTable`。`TableInfo`に埋め込まれた.NET DataSetの
    XMLスキーマから列名を抜き出す——`marcelocruzrpa/uipath-ai-skills`の
    ground-truth実例の構造をそのまま合成XMLで再現する。"""
    table_info = (
        "<NewDataSet>"
        '<xs:schema id="NewDataSet" xmlns="" '
        'xmlns:xs="http://www.w3.org/2001/XMLSchema" '
        'xmlns:msdata="urn:schemas-microsoft-com:xml-msdata">'
        '<xs:element name="NewDataSet" msdata:IsDataSet="true">'
        "<xs:complexType><xs:choice minOccurs=\"0\" maxOccurs=\"unbounded\">"
        '<xs:element name="TableName"><xs:complexType><xs:sequence>'
        '<xs:element name="Column1" minOccurs="0" />'
        '<xs:element name="Column2" type="xs:int" minOccurs="0" />'
        "</xs:sequence></xs:complexType></xs:element>"
        "</xs:choice></xs:complexType></xs:element>"
        "</xs:schema></NewDataSet>"
    )
    xml = (
        f"<ui:BuildDataTable {_UI_XMLNS} "
        f'DataTable="[checklogTable]" DisplayName="Build Data Table" '
        f'TableInfo="{html.escape(table_info)}" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, BuildDataTableNode)
    assert node.data_table == VbExpr(text="checklogTable")
    assert node.columns == ["Column1", "Column2"]
    assert node.has_rows is False
    with_rows = table_info.replace("</NewDataSet>", "<TableName><Column1>a</Column1></TableName></NewDataSet>")
    node = parse_activity(etree.fromstring(xml.replace(html.escape(table_info), html.escape(with_rows))))
    assert node.columns == ["Column1", "Column2"] and node.has_rows is True


def test_build_data_table_with_unparseable_table_info_returns_empty_columns():
    xml = (
        f"<ui:BuildDataTable {_UI_XMLNS} "
        'DataTable="[dt]" TableInfo="not valid xml &lt;" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, BuildDataTableNode)
    assert node.columns == []


def test_library_call_is_unknown_activity(main_wf):
    """Libraryはdesign/uipath_transpiler_roadmap.md Phase 1でv1スコープ外と
    決定済み——`p:NewActivity`(xaml_probe_libのLibrary呼び出し)は
    `UnknownActivityNode`として素通しされ、架空の変換はされないことを確認する。"""
    last = main_wf.root.body[-1]
    assert isinstance(last, UnknownActivityNode)
    assert last.tag.endswith("NewActivity")
    assert last.attrs.get("in_greeting") == "hellofromlib"


def test_http_client_extra_attrs_preserved(main_wf):
    if_node = main_wf.root.body[3]
    http = if_node.then_body[0]
    assert isinstance(http, HttpClientNode)
    assert http.method == "GET"
    assert isinstance(http.endpoint, Literal)
    assert "example.com" in http.endpoint.value
    # 主要属性(EndPoint/Method)以外も取りこぼしていないことを確認
    assert any(k.endswith("DisplayName") or k == "DisplayName" for k in http.extra_attrs)


def test_sub1_workflow_arguments():
    wf = parse_workflow_file(FIXTURE_DIR / "Sub1.xaml")
    assert wf.class_name == "Sub1"
    assert wf.arguments == {"in_text": "InArgument(x:String)"}
    assert isinstance(wf.root, SequenceNode)
    assign = wf.root.body[0]
    assert isinstance(assign, AssignNode)
    assert assign.target == VbExpr(text="in_text")
    assert assign.value == Literal(value="test2")


def test_parse_workflow_file_tolerates_assembly_qualified_clr_namespace_xmlns(tmp_path):
    """知見132: `xmlns:mv="clr-namespace:Microsoft.VisualBasic;assembly=
    Microsoft.VisualBasic, Version=10.0.0.0, Culture=neutral,
    PublicKeyToken=..."`形(`mnsy1/UiPath_ACMEVerifyAccountPositions`の
    実機XAML、REFrameworkの`RetryCurrentTransaction.xaml`で発見——
    REFramework系の多数の実プロジェクトで共通して使われる典型的な
    ファイル)。libxml2がこの値を「valid URIではない」と過剰に厳格な
    検証で拒否する既知の挙動があり、修正前は`lxml.etree.XMLSyntaxError`
    でワークフロー全体のパースが完全に失敗していた。"""
    xaml = (
        '<Activity x:Class="Test" '
        'xmlns="http://schemas.microsoft.com/netfx/2009/xaml/activities" '
        'xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml" '
        'xmlns:mv="clr-namespace:Microsoft.VisualBasic;assembly='
        'Microsoft.VisualBasic, Version=10.0.0.0, Culture=neutral, '
        'PublicKeyToken=b03f5f7f11d50a3a">'
        '<Sequence DisplayName="Body" />'
        "</Activity>"
    )
    path = tmp_path / "Test.xaml"
    path.write_text(xaml, encoding="utf-8")
    wf = parse_workflow_file(path)
    assert wf.class_name == "Test"
    assert isinstance(wf.root, SequenceNode)


def test_parse_workflow_file_treats_null_class_name_as_unset(tmp_path):
    """知見145: `x:Class="{x:Null}"`(`bacdillon/UiPath-Automation`の
    実機XAMLで発見——Studioでクラス名が未設定/削除された状態の
    ワークフロー)。`_parse_expr`(知見13)が属性値の`{x:Null}`を一般に
    「未設定」として`None`へ正規化する規約を`x:Class`にも適用する——
    正規化せずに放置すると、修正前は`class_name`にリテラル文字列
    `"{x:Null}"`がそのまま残り、`uipath_codegen`が生成するPython関数
    定義の名前に埋め込まれ`def {x:Null}(...):`という構文的に無効な
    コードになっていた。"""
    xaml = (
        '<Activity x:Class="{x:Null}" '
        'xmlns="http://schemas.microsoft.com/netfx/2009/xaml/activities" '
        'xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml">'
        '<Sequence DisplayName="Body" />'
        "</Activity>"
    )
    path = tmp_path / "Test.xaml"
    path.write_text(xaml, encoding="utf-8")
    wf = parse_workflow_file(path)
    assert wf.class_name == ""
    assert isinstance(wf.root, SequenceNode)


def test_parse_workflow_file_normalizes_identifier_case_against_declaration(tmp_path):
    """知見130(【重大、未解決】として記録)の実修正: VB.NETは識別子の
    大文字小文字を区別しないため、ワークフロー引数`out_RequirementLanCur`
    (小文字`o`)の宣言と、本体`Assign.To`内の`[Out_RequirementLanCur]`
    (大文字`O`)という別表記の参照が、`TanMzCs2025/
    EDSAChallengeTania2025_AmazonProductSearchAndFilter`の実機XAML
    (`Browser_ValidateLangAndCur.xaml`)で実際に混在していた——これを
    放置すると関数の仮引数`out_RequirementLanCur`と本体内の無関係な
    ローカル変数`Out_RequirementLanCur`という2つの別々のPython識別子に
    なってしまう(構文的に正しいが意味的に誤ったコードを静かに生成する
    既知の限界)。`parse_workflow_file`の入口でXML木全体を正規化する
    ことで、どちらも宣言時の表記(`out_RequirementLanCur`)に揃う。"""
    xaml = (
        '<Activity x:Class="Test" '
        'xmlns="http://schemas.microsoft.com/netfx/2009/xaml/activities" '
        'xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml">'
        "<x:Members>"
        '<x:Property Name="out_RequirementLanCur" Type="OutArgument(x:Boolean)" />'
        "</x:Members>"
        '<Sequence DisplayName="Body">'
        '<Assign DisplayName="Set it">'
        "<Assign.To>"
        '<OutArgument x:TypeArguments="x:Boolean">[Out_RequirementLanCur]</OutArgument>'
        "</Assign.To>"
        "<Assign.Value>"
        '<InArgument x:TypeArguments="x:Boolean">True</InArgument>'
        "</Assign.Value>"
        "</Assign>"
        "</Sequence>"
        "</Activity>"
    )
    path = tmp_path / "Test.xaml"
    path.write_text(xaml, encoding="utf-8")
    wf = parse_workflow_file(path)
    assert "out_RequirementLanCur" in wf.arguments
    assign = wf.root.body[0]
    assert isinstance(assign, AssignNode)
    assert assign.target == VbExpr(text="out_RequirementLanCur")


def test_parse_workflow_file_normalizes_local_variable_identifier_case(tmp_path):
    """知見130: 「通常のローカル変数の読み書きでも理論上同じように
    起こりうる」という記録の、ローカル変数版の回帰テスト——`<Variable
    Name="myVar">`宣言と本体内の`[MyVar]`参照という表記揺れも同様に
    宣言時の表記へ正規化される。"""
    xaml = (
        '<Activity x:Class="Test" '
        'xmlns="http://schemas.microsoft.com/netfx/2009/xaml/activities" '
        'xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml">'
        '<Sequence DisplayName="Body">'
        "<Sequence.Variables>"
        '<Variable x:TypeArguments="x:String" Name="myVar" />'
        "</Sequence.Variables>"
        '<Assign DisplayName="Set it">'
        "<Assign.To>"
        '<OutArgument x:TypeArguments="x:String">[MyVar]</OutArgument>'
        "</Assign.To>"
        "<Assign.Value>"
        '<InArgument x:TypeArguments="x:String">hi</InArgument>'
        "</Assign.Value>"
        "</Assign>"
        "</Sequence>"
        "</Activity>"
    )
    path = tmp_path / "Test.xaml"
    path.write_text(xaml, encoding="utf-8")
    wf = parse_workflow_file(path)
    assign = wf.root.body[0]
    assert isinstance(assign, AssignNode)
    assert assign.target == VbExpr(text="myVar")


def test_parse_workflow_file_identifier_case_normalization_skips_member_access(tmp_path):
    """知見130の修正: メンバアクセス(`.`直後、例: `obj.MyVar`の`MyVar`)は
    変数名ではなくメソッド/プロパティ名のため、たまたま宣言済み変数名と
    同じ文字列でも書き換えない——`CurrentRow("MyVar").ToString()`のような
    式が壊れないことを確認する(文字列リテラルの内側も同様に対象外)。"""
    xaml = (
        '<Activity x:Class="Test" '
        'xmlns="http://schemas.microsoft.com/netfx/2009/xaml/activities" '
        'xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml">'
        '<Sequence DisplayName="Body">'
        "<Sequence.Variables>"
        '<Variable x:TypeArguments="x:String" Name="myVar" />'
        "</Sequence.Variables>"
        '<Assign DisplayName="Set it">'
        "<Assign.To>"
        '<OutArgument x:TypeArguments="x:String">[myVar]</OutArgument>'
        "</Assign.To>"
        "<Assign.Value>"
        '<InArgument x:TypeArguments="x:String">[obj.MyVar.ToString()]</InArgument>'
        "</Assign.Value>"
        "</Assign>"
        "</Sequence>"
        "</Activity>"
    )
    path = tmp_path / "Test.xaml"
    path.write_text(xaml, encoding="utf-8")
    wf = parse_workflow_file(path)
    assign = wf.root.body[0]
    assert isinstance(assign, AssignNode)
    assert assign.value == VbExpr(text="obj.MyVar.ToString()")


_FILE_OPERATIONS_XMLNS = (
    'xmlns="http://schemas.microsoft.com/netfx/2009/xaml/activities" '
    'xmlns:uasf="clr-namespace:UiPath.Activities.System.FileOperations;'
    'assembly=UiPath.System.Activities" '
    'xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"'
)


def test_download_file_from_url_vb_expression_attrs_and_enum_conflict_resolution():
    """知見282: `uasf:DownloadFileFromUrl`(discovery-fresh-pass-12が報告、
    `UiPath.System.Activities`パッケージ)。実機`RajdipDuttaa/
    ACME_Data_Extraction`の`DownloadCheckRequestPDF.xaml`で確認した
    構成——`Url`/`FileName`はVB式のプレーン属性、`ConflictResolution`は
    列挙型のフルパス参照をVB式として埋め込む形(`[UiPath.Activities.
    System.FileOperations.FileConflictBehavior.Replace]`)。"""
    xml = (
        f"<uasf:DownloadFileFromUrl {_FILE_OPERATIONS_XMLNS} "
        'DisplayName="Download Check Request PDF" '
        'Url="[str_PDFDownloadURL]" FileName="[str_PDFReportPath]" '
        "ConflictResolution=\"[UiPath.Activities.System.FileOperations."
        'FileConflictBehavior.Replace]" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, DownloadFileFromUrlNode)
    assert node.url == VbExpr(text="str_PDFDownloadURL")
    assert node.file_name == VbExpr(text="str_PDFReportPath")
    assert node.conflict_resolution == VbExpr(
        text="UiPath.Activities.System.FileOperations.FileConflictBehavior.Replace"
    )
    assert node.timeout is None
    assert node.user_agent_header is None
    assert node.response_attachment is None


def test_download_file_from_url_plain_literal_conflict_resolution():
    """知見282: `ConflictResolution`はプレーンな文字列リテラル形
    (`"Rename"`、`Adam974Moran/UiPathInvoicesTestTask`等の実機で確認)
    も取りうる——VB式参照形(上記テスト)との2形式どちらも`Expr`として
    そのまま捕捉され、どちらを実際の`"Rename"`/`"Replace"`へ解決するかは
    `uipath_codegen`側の責務(`test_uipath_codegen.py`で確認済み)。"""
    xml = (
        f"<uasf:DownloadFileFromUrl {_FILE_OPERATIONS_XMLNS} "
        'Url="https://example.com/report.pdf" FileName="report.pdf" '
        'ConflictResolution="Rename" />'
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, DownloadFileFromUrlNode)
    assert node.url == Literal(value="https://example.com/report.pdf")
    assert node.file_name == Literal(value="report.pdf")
    assert node.conflict_resolution == Literal(value="Rename")


_UIX_XMLNS = (
    'xmlns="http://schemas.microsoft.com/netfx/2009/xaml/activities" '
    'xmlns:uix="http://schemas.uipath.com/workflow/activities/uix" '
    'xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"'
)

_MODERN_FIXTURE_DIR = Path(__file__).parent / "fixtures"


def _modern_nclick_xml(target_inner: str, nclick_attrs: str = "") -> str:
    """`uix:NClick` 単体の合成 XML。カードの外に置いてもパースできる
    (design/adr-uipath-modern-ui.md 段階A: パーサーは文脈に依存しない)。"""
    return (
        f"<uix:NClick {_UIX_XMLNS} {nclick_attrs}>"
        "<uix:NClick.Target>"
        f"{target_inner}"
        "</uix:NClick.Target>"
        "</uix:NClick>"
    )


def test_modern_application_card_with_nclick_from_finding39_fixture():
    """design/adr-uipath-modern-ui.md 段階Aの検証: 知見39から再構成した
    `tests/fixtures/uix_nclick_notepad.xaml` が `ModernApplicationCardNode`
    になり、`body` に `ClickNode` を持つこと。"""
    wf = parse_workflow_file(_MODERN_FIXTURE_DIR / "uix_nclick_notepad.xaml")
    card = wf.root.body[0]
    assert isinstance(card, ModernApplicationCardNode)
    assert card.display_name == "Use Application: Untitled - Notepad"
    assert card.attach_mode == "ByInstance"
    assert len(card.body) == 1
    assert isinstance(card.body[0], ClickNode)
    assert card.body[0].display_name == "Click 'editable text'"


def test_modern_nclick_selector_concatenation_and_enum_mapping():
    """`NClick` のセレクタが Scope と Full を連結したものになり、列挙値が
    Classic の語彙に写ること(知見39、段階A)。"""
    wf = parse_workflow_file(_MODERN_FIXTURE_DIR / "uix_nclick_notepad.xaml")
    click = wf.root.body[0].body[0]
    assert isinstance(click, ClickNode)
    assert click.selector == (
        "<wnd app='notepad.exe' cls='Notepad' title='Untitled - Notepad' />"
        "<wnd aaname='Horizontal' cls='Edit' />"
        "<ctrl name='Text Editor' role='editable text' />"
    )
    assert click.click_type == "CLICK_SINGLE"
    assert click.mouse_button == "BTN_LEFT"
    assert click.key_modifiers == "None"


def test_modern_nclick_modern_target_keeps_fuzzy_without_base64():
    """`modern_target` に Fuzzy と SearchSteps が入り、Base64 の値は
    入らないこと(存在のみ記録)。"""
    wf = parse_workflow_file(_MODERN_FIXTURE_DIR / "uix_nclick_notepad.xaml")
    click = wf.root.body[0].body[0]
    assert isinstance(click, ClickNode)
    modern = click.modern_target
    assert isinstance(modern, ModernTargetInfo)
    assert modern.fuzzy_selector is not None
    assert "automationid=''" in modern.fuzzy_selector
    assert modern.search_steps == "Selector, FuzzySelector, Image"
    assert modern.element_type == "InputBox"
    assert modern.friendly_name == "'editable text'"
    assert "ZHVtbXktaW1hZ2UtZGF0YQ==" not in repr(modern)
    assert modern.design_time_attributes == [
        "DesignTimeRectangle",
        "ImageBase64",
        "InformativeScreenshot",
    ]
    assert modern.unknown_attributes == []


def test_modern_nclick_missing_or_nonliteral_selector_parts_give_none():
    """Scope か Full が欠けている・`{x:Null}`・空・非リテラルの場合、
    セレクタは `None` になる(既存の「no selector captured」の `# TODO`
    に倒れる)。`modern_target` 自体は保持される。"""
    full = "&lt;ctrl name='Text Editor' /&gt;"
    scope = "&lt;wnd app='notepad.exe' /&gt;"
    cases = {
        "missing scope": f"<uix:TargetAnchorable FullSelectorArgument=\"{full}\" />",
        "missing full": f"<uix:TargetAnchorable ScopeSelectorArgument=\"{scope}\" />",
        "null full": (
            f"<uix:TargetAnchorable ScopeSelectorArgument=\"{scope}\" "
            'FullSelectorArgument="{x:Null}" />'
        ),
        "empty scope": (
            f"<uix:TargetAnchorable ScopeSelectorArgument=\"\" "
            f"FullSelectorArgument=\"{full}\" />"
        ),
        "vb scope": (
            "<uix:TargetAnchorable ScopeSelectorArgument=\"[winSelector]\" "
            f"FullSelectorArgument=\"{full}\" />"
        ),
    }
    for desc, target_inner in cases.items():
        node = parse_activity(
            etree.fromstring(_modern_nclick_xml(target_inner))
        )
        assert isinstance(node, ClickNode), desc
        assert node.selector is None, desc
        assert isinstance(node.modern_target, ModernTargetInfo), desc


def test_modern_nclick_without_target_has_none_selector():
    """`Target` 自体が無い `NClick` もセレクタ `None` で正規化される
    (祖先カードのセレクタで補うことは実機未確認のためしない)。"""
    xml = f"<uix:NClick {_UIX_XMLNS} ClickType=\"Single\" MouseButton=\"Left\" />"
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ClickNode)
    assert node.selector is None
    assert node.click_type == "CLICK_SINGLE"
    assert node.mouse_button == "BTN_LEFT"
    assert isinstance(node.modern_target, ModernTargetInfo)


def test_modern_nclick_unmapped_enums_keep_raw_values():
    """実機未確認の列挙値(`Double`/`Right` 等)は写さず生のまま保持する
    (既存の `_CLICK_TYPE_KWARGS` 等に無い値として `# TODO` に倒れる)。"""
    xml = _modern_nclick_xml(
        "<uix:TargetAnchorable "
        "ScopeSelectorArgument=\"&lt;wnd app='notepad.exe' /&gt;\" "
        "FullSelectorArgument=\"&lt;ctrl name='Text Editor' /&gt;\" />",
        nclick_attrs='ClickType="Double" MouseButton="Right" KeyModifiers="Ctrl"',
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ClickNode)
    assert node.click_type == "Double"
    assert node.mouse_button == "Right"
    assert node.key_modifiers == "Ctrl"
    assert node.selector is not None


def test_modern_nclick_unknown_attrs_recorded_and_namespaced_ignored():
    """許可リストに無い属性名は記録され、`sap:` 等の名前空間付き属性は
    判定の対象外になること。"""
    xml = (
        f"<uix:NClick {_UIX_XMLNS} "
        'xmlns:sap="http://schemas.microsoft.com/netfx/2009/xaml/activities/presentation" '
        'ClickType="Single" MouseButton="Left" sap:VirtualizedContainerService.HintSize="412,166">'
        "<uix:NClick.Target>"
        '<uix:TargetAnchorable BrowserURL="https://example.com/app" '
        "ScopeSelectorArgument=\"&lt;html title='app' /&gt;\" "
        "FullSelectorArgument=\"&lt;webctrl tag='SPAN' /&gt;\" />"
        "</uix:NClick.Target>"
        "</uix:NClick>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ClickNode)
    assert node.modern_target is not None
    assert node.modern_target.unknown_attributes == ["BrowserURL"]


def test_other_uix_activity_stays_unknown():
    """段階A・Bの対象外の `uix:` 活動は引き続き `UnknownActivityNode` に
    なること(`NTypeInto`/`NGetText` は段階Bで対応済みのため対象から外す)。"""
    for tag in ("NFutureActivity",):
        xml = f"<uix:{tag} {_UIX_XMLNS} DisplayName=\"{tag}\" />"
        node = parse_activity(etree.fromstring(xml))
        assert isinstance(node, UnknownActivityNode), tag
        assert node.tag == f"{{http://schemas.uipath.com/workflow/activities/uix}}{tag}"


def test_modern_github_browser_excerpt_card_and_nested_clicks():
    """GitHub 上の実在 Modern XAML の抜粋フィクスチャ
    (取得元 https://github.com/atenbensel/AMS-Alert-Reponse/blob/main/Main.xaml、
    取得日 2026-11-30——`CommentOut` を含まないことを確認済み)。
    カードの `TargetApp` 子要素からセレクタを捕捉し、入れ子の `NClick` が
    `ClickNode` に、`NTypeInto` が `UnknownActivityNode` のままになること。"""
    wf = parse_workflow_file(_MODERN_FIXTURE_DIR / "uix_nclick_github_ams.xaml")
    card = wf.root.body[0]
    assert isinstance(card, ModernApplicationCardNode)
    assert card.display_name == "Use Browser Chrome: Care Center AMS"
    assert card.attach_mode == "ByInstance"
    assert card.selector == "<html app='chrome.exe' title='Care Center AMS'/>"
    repeat = card.body[0]
    assert isinstance(repeat, RepeatNumberOfTimesXNode)
    kinds = [type(n).__name__ for n in repeat.body]
    assert kinds.count("ClickNode") == 2
    # 段階Bで `NTypeInto` に対応したため `TypeIntoNode` になる(段階Aの時点
    # では `UnknownActivityNode` だった)。
    ntypeinto = next(
        n for n in repeat.body if getattr(n, "display_name", "") == "Type Into 'Resolution Comments:'"
    )
    assert isinstance(ntypeinto, TypeIntoNode)
    assert isinstance(ntypeinto.modern_target, ModernTargetInfo)
    first_click = next(n for n in repeat.body if isinstance(n, ClickNode))
    assert first_click.modern_target is not None
    assert first_click.modern_target.search_steps == "FuzzySelector, Image"
    assert "BrowserURL" in first_click.modern_target.unknown_attributes
    assert "ImageBase64" in first_click.modern_target.design_time_attributes
    assert "iVBOR" not in repr(first_click.modern_target)


def _modern_type_into_xml(target_inner: str, ntypeinto_attrs: str = "") -> str:
    """`uix:NTypeInto` 単体の合成 XML(段階B)。"""
    return (
        f"<uix:NTypeInto {_UIX_XMLNS} {ntypeinto_attrs}>"
        "<uix:NTypeInto.Target>"
        f"{target_inner}"
        "</uix:NTypeInto.Target>"
        "</uix:NTypeInto>"
    )


def test_modern_type_into_acme_login_fixture():
    """GitHub 上の実在 Modern XAML(取得元
    https://github.com/DiegoReports/project-REF-Uipath/blob/main/ACME/ACME_Login.xaml、
    取得日 2026-11-30、MIT License Copyright 2019 UiPath、
    `CommentOut` を含まないことを確認済み)。`NTypeInto` が `TypeIntoNode`
    になり、`Text`/`SecureText`・`ClickBeforeMode`・`EmptyFieldMode`・
    `ActivateBefore` が正規化され、`VerifyOptions` が記録されること。"""
    wf = parse_workflow_file(_MODERN_FIXTURE_DIR / "uix_ntypeinto_acme_login.xaml")
    card = wf.root.body[0]
    assert isinstance(card, ModernApplicationCardNode)
    # 本体の Sequence が変数を宣言しているので、その Sequence ごと残る(知見354)
    (body_seq,) = card.body
    assert isinstance(body_seq, SequenceNode) and body_seq.variables
    type_intos = [n for n in body_seq.body if isinstance(n, TypeIntoNode)]
    assert len(type_intos) == 2
    email, password = type_intos
    assert email.display_name == "Type Into 'Email'"
    assert email.text == VbExpr(text="str_Username")
    assert email.click_before_typing == Literal("True")
    assert email.empty_field == Literal("SingleLine")
    assert email.activate_before == Literal("True")
    assert email.selector is not None
    assert "<html app='msedge.exe'" in email.selector
    assert "<webctrl id='email'" in email.selector
    assert email.modern_target is not None
    assert email.modern_target.search_steps == "FuzzySelector, CV"
    assert email.modern_target.has_verify_options is True
    assert "Guid" in email.modern_target.unknown_attributes
    assert password.display_name == "Type Into 'Password'"
    assert password.text == VbExpr(text="strPassword")
    assert password.modern_target is not None
    assert password.modern_target.has_verify_options is True


def test_modern_type_into_click_before_mode_mapping():
    """`ClickBeforeMode` は `None`→未設定・`Single`→`"True"` のみ写し、
    それ以外(`Double` 等)は生のまま保持して既存のガードで `# TODO` に
    倒れること。VB式も安全側(実コード生成されない側)に倒れること。"""
    target = (
        "<uix:TargetAnchorable "
        "ScopeSelectorArgument=\"&lt;wnd app='notepad.exe' /&gt;\" "
        "FullSelectorArgument=\"&lt;ctrl name='x' /&gt;\" />"
    )
    node = parse_activity(
        etree.fromstring(_modern_type_into_xml(target, 'ClickBeforeMode="Single"'))
    )
    assert isinstance(node, TypeIntoNode)
    assert node.click_before_typing == Literal("True")
    for raw in ("None", None):
        attrs = "" if raw is None else f'ClickBeforeMode="{raw}"'
        node = parse_activity(etree.fromstring(_modern_type_into_xml(target, attrs)))
        assert isinstance(node, TypeIntoNode)
        assert node.click_before_typing is None, raw
    for raw in ("Double", "[clickMode]"):
        node = parse_activity(
            etree.fromstring(_modern_type_into_xml(target, f'ClickBeforeMode="{raw}"'))
        )
        assert isinstance(node, TypeIntoNode)
        assert node.click_before_typing == Literal(raw), raw


def test_modern_type_into_interaction_and_clipboard_modes():
    """`InteractionMode` は `"HardwareEvents"`・未設定以外が
    `unsupported_options` に入り、`ClipboardMode` は `"Never"`・未設定
    以外が入ること。どちらもコード生成で `# TODO` に倒れる。"""
    target = (
        "<uix:TargetAnchorable "
        "ScopeSelectorArgument=\"&lt;wnd app='notepad.exe' /&gt;\" "
        "FullSelectorArgument=\"&lt;ctrl name='x' /&gt;\" />"
    )
    node = parse_activity(
        etree.fromstring(
            _modern_type_into_xml(target, 'InteractionMode="SameAsCard"')
        )
    )
    assert isinstance(node, TypeIntoNode)
    assert node.modern_target is not None
    assert node.modern_target.unsupported_options == ["InteractionMode='SameAsCard'"]
    node = parse_activity(
        etree.fromstring(
            _modern_type_into_xml(
                target, 'InteractionMode="Simulate" ClipboardMode="Always"'
            )
        )
    )
    assert isinstance(node, TypeIntoNode)
    assert node.modern_target is not None
    assert node.modern_target.unsupported_options == [
        "ClipboardMode='Always'",
        "InteractionMode='Simulate'",
    ]
    node = parse_activity(
        etree.fromstring(
            _modern_type_into_xml(
                target, 'InteractionMode="HardwareEvents" ClipboardMode="Never"'
            )
        )
    )
    assert isinstance(node, TypeIntoNode)
    assert node.modern_target is not None
    assert node.modern_target.unsupported_options == []


def test_modern_type_into_missing_text_and_selector():
    """`Text`/`SecureText` が無ければ `text` は `None`、Scope か Full が
    欠ければセレクタは `None`(いずれも既存の `# TODO` に倒れる)。"""
    target = (
        "<uix:TargetAnchorable "
        "ScopeSelectorArgument=\"&lt;wnd app='notepad.exe' /&gt;\" "
        "FullSelectorArgument=\"&lt;ctrl name='x' /&gt;\" />"
    )
    node = parse_activity(etree.fromstring(_modern_type_into_xml(target)))
    assert isinstance(node, TypeIntoNode)
    assert node.text is None
    assert node.selector is not None
    node = parse_activity(
        etree.fromstring(
            _modern_type_into_xml(
                "<uix:TargetAnchorable FullSelectorArgument=\"&lt;ctrl /&gt;\" />",
                ntypeinto_attrs='Text="hi"',
            )
        )
    )
    assert isinstance(node, TypeIntoNode)
    assert node.selector is None
    assert node.text == Literal("hi")


def test_modern_get_text_both_output_forms():
    """再構成フィクスチャ(`TextString` 属性形と `<NGetText.Text>` 子要素形
    の両方)から `GetTextNode` になり、出力先が捕捉されること。"""
    wf = parse_workflow_file(_MODERN_FIXTURE_DIR / "uix_ngettext_reconstructed.xaml")
    card = wf.root.body[0]
    assert isinstance(card, ModernApplicationCardNode)
    assert len(card.body) == 2
    by_attr, by_child = card.body
    assert isinstance(by_attr, GetTextNode)
    assert by_attr.text == VbExpr(text="statusText")
    assert by_attr.full_text is False
    assert by_attr.selector is not None
    assert "<wnd app='notepad.exe'" in by_attr.selector
    assert isinstance(by_child, GetTextNode)
    assert by_child.text == VbExpr(text="windowTitle")
    assert by_child.full_text is False
    assert by_child.modern_target is not None
    assert by_child.modern_target.search_steps == "Selector, FuzzySelector, Image"


def test_modern_nclick_verify_options_flag():
    """段階Bのついでの整合性修正: `VerifyOptions` 子要素を持つ `NClick`
    (実機2件で確認)で `has_verify_options` が立つこと。既存フィクスチャに
    `VerifyOptions` は無いため段階Aのテスト結果は変わらない。"""
    xml = (
        f"<uix:NClick {_UIX_XMLNS} ClickType=\"Single\" MouseButton=\"Left\">"
        "<uix:NClick.Target>"
        "<uix:TargetAnchorable "
        "ScopeSelectorArgument=\"&lt;wnd app='notepad.exe' /&gt;\" "
        "FullSelectorArgument=\"&lt;ctrl name='x' /&gt;\" />"
        "</uix:NClick.Target>"
        "<uix:NClick.VerifyOptions>"
        '<uix:VerifyExecutionOptions DisplayName="{x:Null}" Mode="Appears" />'
        "</uix:NClick.VerifyOptions>"
        "</uix:NClick>"
    )
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, ClickNode)
    assert node.modern_target is not None
    assert node.modern_target.has_verify_options is True


def test_modern_hover_and_keyboard_shortcuts_parse_reconstructed_xaml():
    wf = parse_workflow_file(_MODERN_FIXTURE_DIR / "uix_hover_shortcuts_reconstructed.xaml")
    card = wf.root.body[0]
    assert isinstance(card, ModernApplicationCardNode)
    hover, shortcut = card.body

    assert isinstance(hover, HoverNode)
    assert hover.selector == "<wnd cls='DemoWindow' /><ctrl name='Menu' />"
    assert hover.hover_time == "3"
    assert hover.modern_target is not None
    assert hover.modern_target.fuzzy_selector == "<ctrl name='Men*' />"
    assert hover.modern_target.search_steps == "Selector, FuzzySelector, Image"
    assert hover.modern_target.unknown_attributes == ["Guid", "Version"]
    assert hover.modern_target.design_time_attributes == ["ImageBase64"]
    assert "TEST_ONLY_BASE64" not in repr(hover)

    assert isinstance(shortcut, SendHotkeyNode)
    assert shortcut.selector == "<wnd cls='DemoWindow' /><ctrl name='Editor' />"
    assert shortcut.key == Literal("a")
    assert shortcut.key_modifiers == Literal("Ctrl")
    assert shortcut.activate == Literal("True")
    assert shortcut.modern_target is not None
    assert shortcut.modern_target.has_verify_options
    assert shortcut.modern_target.unsupported_options == []


@pytest.mark.parametrize("tag", ["NHover", "NKeyboardShortcuts"])
def test_modern_hover_and_shortcuts_require_scope_and_full(tag):
    node = parse_activity(etree.fromstring(
        f'<uix:{tag} {_UIX_XMLNS}>'
        f'<uix:{tag}.Target><uix:TargetAnchorable FullSelectorArgument="&lt;ctrl /&gt;" />'
        f'</uix:{tag}.Target></uix:{tag}>'
    ))
    assert isinstance(node, (HoverNode, SendHotkeyNode))
    assert node.selector is None


def test_modern_hover_excerpt_retains_dynamic_full_selector_template():
    wf = parse_workflow_file(_MODERN_FIXTURE_DIR / "uix_hover_sandata_excerpt.xaml")
    hover = wf.root.body[0]
    assert isinstance(hover, HoverNode)
    assert hover.hover_time == "2"
    assert hover.selector is not None and hover.selector.startswith("<html ")
    assert hover.modern_target is not None
    assert list(hover.modern_target.web_selector_variables.values()) == ["rowPosition"]
    assert hover.modern_target.search_steps == "Selector"
    assert "BrowserURL" in hover.modern_target.unknown_attributes


def test_modern_select_and_check_parse_mit_excerpt():
    wf = parse_workflow_file(_MODERN_FIXTURE_DIR / "uix_select_check_form_filling_excerpt.xaml")
    select, check = wf.root.body
    assert isinstance(select, SelectItemNode)
    assert select.item == VbExpr(text='CurrentRow("Loan Term").ToString')
    assert select.selector is not None and select.selector.startswith("<html ")
    assert isinstance(check, ModernCheckStateNode)
    assert not check.wait_for_disappearance
    assert check.timeout_seconds == 5
    assert check.modern_target.unsupported_options == []
    assert isinstance(check.then_body[0], SequenceNode)
    assert check.then_body[0].display_name == "Target appears"
    assert isinstance(check.else_body[0], SequenceNode)
    assert check.else_body[0].display_name == "Target does not appear"


def test_modern_select_check_and_shortcut_parse_reconstructed_xaml():
    wf = parse_workflow_file(_MODERN_FIXTURE_DIR / "uix_select_check_shortcut_reconstructed.xaml")
    select, check, shortcut = wf.root.body
    assert isinstance(select, SelectItemNode)
    assert select.selector == "<wnd cls='DemoWindow' /><ctrl name='Options' />"
    assert select.item == Literal("Sample")
    assert select.modern_target is not None
    assert select.modern_target.fuzzy_selector == "<ctrl name='Opt*' />"
    assert select.modern_target.design_time_attributes == ["ImageBase64"]
    assert "TEST_ONLY_BASE64" not in repr(select)
    assert isinstance(check, ModernCheckStateNode)
    assert check.wait_for_disappearance
    assert check.timeout_seconds == 15
    assert check.then_body[0].display_name == "Target disappears"
    assert check.else_body[0].display_name == "Target does not disappear"
    assert isinstance(shortcut, SendHotkeyNode)
    assert shortcut.key == Literal("s")
    assert shortcut.key_modifiers == Literal("Ctrl, Shift")


@pytest.mark.parametrize(
    ("body", "key", "modifiers"),
    [
        ("[k(TaB)]", "tab", "None"),
        ("[d(ctrl)][k(End)][u(ctrl)]", "end", "Ctrl"),
        ("[d(ctrl)][d(shift)]v[u(shift)][u(ctrl)]", "v", "Ctrl, Shift"),
        ("[d(shift)][k(f3)][u(shift)]", "f3", "Shift"),
        ("[k(F22)]", None, None),
        ("[k(unknown)]", None, None),
        ("[d(ctrl)]a[u(alt)]", None, None),
        ("[d(ctrl)d(ctrl)]a[u(ctrl)u(ctrl)]", None, None),
        ("[d(win)]a[u(win)]", None, None),
        ("[k(tab)]junk", None, None),
        ("[k(tab)][u(hk)][d(hk)][k(enter)]", None, None),
    ],
)
def test_modern_keyboard_shortcuts_parse_one_balanced_chord(body, key, modifiers):
    xml = f'<uix:NKeyboardShortcuts {_UIX_XMLNS} Shortcuts="[d(hk)]{body}[u(hk)]" />'
    node = parse_activity(etree.fromstring(xml))
    assert isinstance(node, SendHotkeyNode)
    assert node.key == (Literal(key) if key is not None else None)
    assert node.key_modifiers == (Literal(modifiers) if modifiers is not None else None)
    assert node.modern_target is not None
    assert node.modern_target.unsupported_options == ([] if key is not None else ["Shortcuts format"])


def test_modern_check_attribute_and_url_parse_reconstructed_xaml():
    wf = parse_workflow_file(_MODERN_FIXTURE_DIR / "uix_check_attribute_url_reconstructed.xaml")
    card = wf.root.body[0]
    assert isinstance(card, ModernApplicationCardNode)
    url, check, attribute, state = card.body
    assert isinstance(url, NavigateToNode)
    assert url.url == Literal("https://example.test/demo")
    assert url.browser is None and url.modern_target is not None
    assert isinstance(check, CheckNode)
    assert check.selector == "<wnd cls='DemoWindow' /><ctrl name='Option' />"
    assert check.action == "Check"
    assert check.modern_target is not None
    assert check.modern_target.fuzzy_selector == "<ctrl name='Opt*' />"
    assert check.modern_target.unknown_attributes == ["Guid"]
    assert check.modern_target.design_time_attributes == ["ImageBase64"]
    assert "TEST_ONLY_BASE64" not in repr(check)
    assert isinstance(attribute, GetAttributeNode)
    assert attribute.selector == check.selector
    assert attribute.attribute == "checked"
    assert attribute.result == VbExpr(text="isChecked")
    assert isinstance(state, ModernCheckStateNode)
    assert state.then_body and state.else_body


def test_modern_dynamic_url_parses_mit_excerpt():
    wf = parse_workflow_file(_MODERN_FIXTURE_DIR / "uix_go_to_url_excerpt.xaml")
    (nav,) = wf.root.body
    assert isinstance(nav, NavigateToNode)
    assert nav.url == VbExpr(text="in_strUrl")
    assert nav.modern_target is not None


def test_modern_go_to_url_csharp_and_get_attribute_input_binding_are_explicit():
    url = parse_activity(etree.fromstring(
        f'<uix:NGoToUrl {_UIX_XMLNS}><uix:NGoToUrl.Url><InArgument>'
        '<CSharpValue>Homepage2</CSharpValue></InArgument></uix:NGoToUrl.Url></uix:NGoToUrl>'
    ))
    attribute = parse_activity(etree.fromstring(
        f'<uix:NGetAttribute {_UIX_XMLNS} Attribute="href" InUiElement="[item]">'
        '<uix:NGetAttribute.Result><OutArgument>[result]</OutArgument>'
        '</uix:NGetAttribute.Result></uix:NGetAttribute>'
    ))
    assert isinstance(url, NavigateToNode) and url.modern_target is not None
    assert url.url is None and url.modern_target.unsupported_options == ["Url property element"]
    assert isinstance(attribute, GetAttributeNode) and attribute.modern_target is not None
    assert attribute.result == VbExpr(text="result")
    assert attribute.modern_target.unsupported_options == ["InUiElement"]


def test_modern_scroll_set_text_and_wait_parse_reconstructed_xaml():
    wf = parse_workflow_file(_MODERN_FIXTURE_DIR / "uix_scroll_set_text_reconstructed.xaml")
    scroll, set_text, wait = wf.root.body
    assert isinstance(scroll, ModernMouseScrollNode)
    assert scroll.selector == "<wnd cls='DemoWindow' /><ctrl name='List' />"
    assert scroll.direction == "Down"
    assert scroll.movement_units == Literal("5")
    assert scroll.modern_target.fuzzy_selector == "<ctrl name='Lis*' />"
    assert scroll.modern_target.unknown_attributes == ["Guid"]
    assert scroll.modern_target.design_time_attributes == ["ImageBase64"]
    assert "TEST_ONLY_BASE64" not in repr(scroll)
    assert isinstance(set_text, ModernSetTextNode)
    assert set_text.text == VbExpr(text="replacement")
    assert set_text.selector == "<wnd cls='DemoWindow' /><wnd cls='Edit' />"
    assert isinstance(wait, ModernCheckStateNode)
    assert wait.modern_target.unsupported_options == ["OutUiElement"]
    assert wait.then_body and wait.else_body


def test_modern_wait_and_scroll_preserve_unsupported_options_from_mit_excerpt():
    wf = parse_workflow_file(_MODERN_FIXTURE_DIR / "uix_wait_scroll_excerpt.xaml")
    wait, scroll = wf.root.body
    assert isinstance(wait, ModernCheckStateNode)
    assert "OutUiElement" in wait.modern_target.unsupported_options
    assert isinstance(scroll, ModernMouseScrollNode)
    assert "SearchedElement" in scroll.modern_target.unsupported_options
    assert scroll.movement_units == Literal("10")


def test_modern_launch_reads_target_app_and_empty_inargument():
    wf = parse_workflow_file(_MODERN_FIXTURE_DIR / "uix_application_card_launch_reconstructed.xaml")
    desktop, browser = wf.root.body
    assert isinstance(desktop, ModernApplicationCardNode)
    assert desktop.file_path == Literal(r"C:\Apps\Demo.exe")
    assert desktop.selector == "<wnd app='demo.exe' cls='DemoWindow' title='Demo' />"
    assert desktop.working_directory is None
    assert desktop.close_mode == "Never"
    assert isinstance(browser, ModernApplicationCardNode)
    assert browser.url == Literal("https://example.test/start")
    assert browser.browser_type == "Chrome"
    assert browser.file_path is None


def test_modern_launch_reads_mit_target_app_excerpt():
    wf = parse_workflow_file(_MODERN_FIXTURE_DIR / "uix_application_card_launch_excerpt.xaml")
    desktop, browser = wf.root.body
    assert isinstance(desktop, ModernApplicationCardNode)
    assert isinstance(desktop.file_path, Literal)
    assert isinstance(desktop.arguments, Literal)
    assert desktop.open_mode.endswith("NAppOpenMode.Always]")
    assert desktop.working_directory is None
    assert "iVBOR" not in repr(desktop)
    assert isinstance(browser, ModernApplicationCardNode)
    assert browser.close_mode == "IfOpenedByAppBrowser"
    assert browser.open_mode == "IfNotOpen"
    assert browser.browser_type == "Chrome"


def test_studiox_sequence_x_preserves_root_and_nested_variables():
    wf = parse_workflow_file(_MODERN_FIXTURE_DIR / "ueab_sequence_x_reconstructed.xaml")
    assert isinstance(wf.root, SequenceXNode)
    assert wf.root.display_name == "Single Excel Process Scope"
    assert [(var.name, var.default) for var in wf.root.variables] == [("outerMessage", "outer value")]
    assert isinstance(wf.root.body[1], SequenceNode)
    inner = wf.root.body[1].body[0]
    assert isinstance(inner, SequenceXNode)
    assert [(var.name, var.default) for var in inner.variables] == [("innerMessage", "inner value")]
    excel = inner.body[1]
    assert isinstance(excel, UnknownActivityNode)
    assert excel.tag.endswith("}ExcelApplicationCard")
