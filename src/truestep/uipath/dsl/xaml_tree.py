"""UiPath `.xaml`(WFアクティビティ木のXML)を`uipath_dsl.types`のIRへ変換する
ツリーウォーカー。

`pad_dsl`のような「テキスト→トークン列→indentベースでブロック木」という
2段階パースは不要——XMLなので`lxml`で直接パースし、XML要素の親子関係を
そのままIRの親子関係に写す1段階変換になっている
(`src/truestep/uipath/dsl/types.py`のモジュールdocstring参照)。

対話的セッション内の実行は前提にしない——ローカルの`.xaml`ファイルを直接
読むだけで完結する(PAD側の`clipwire`越しの実機操作が不要という、
design/uipath_xaml_findings.md 知見1の利点をそのまま活かす設計)。
"""
from __future__ import annotations

import keyword
import math
import functools
import re
from contextvars import ContextVar
from pathlib import Path

from lxml import etree

from truestep.uipath.expr import StringLiteral, parse_vb_expr
from truestep.uipath.selector import is_full_web_selector, is_web_selector, is_window_selector
from truestep.uipath.selector.dynamic import web_selector_template
from .object_repository import ObjectRepository, UIX_NS
from .types import (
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
    BuildDataTableNode,
    CatchArm,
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
    Expr,
    ExcelApplicationScopeNode,
    ExcelAppendRangeNode,
    ExcelGetWorkbookSheetsNode,
    ExcelCopySheetNode,
    ReadRangeNode,
    WriteRangeNode,
    ReadCellNode,
    WriteCellNode,
    ReadColumnNode,
    ReadRowNode,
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
    FlowchartNode,
    FlowDecisionNode,
    FlowNode,
    FlowStepNode,
    FlowSwitchArm,
    FlowSwitchNode,
    ForEachFileNode,
    ForEachFolderNode,
    ForEachNode,
    ParallelForEachNode,
    RepeatNumberOfTimesXNode,
    GenerateDataTableNode,
    GetAttributeNode,
    ModernExtractTableNode,
    ExtractDataNode,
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
    GetProcessesNode,
    KillProcessNode,
    Literal,
    LoadImageNode,
    LookupDataTableNode,
    SortDataTableNode,
    FilterDataTableNode,
    FilterOperationArgument,
    JoinDataTablesNode,
    JoinOperationArgument,
    RemoveDuplicateRowsNode,
    ExportPdfPageAsImageNode,
    ExtractImagesFromPdfNode,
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
    Node,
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
    GetEnvironmentFolderNode,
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
    SwitchArm,
    SwitchNode,
    TakeScreenshotNode,
    TerminateWorkflowNode,
    ThrowNode,
    TryCatchNode,
    TypeIntoNode,
    UiElementExistsNode,
    WaitUiElementAppearNode,
    UnknownActivityNode,
    VariableDecl,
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
    WorkflowFile,
    WriteCsvFileNode,
    AppendCsvFileNode,
    DeserializeXmlNode,
    ExecuteXPathNode,
    GetXMLNodeAttributesNode,
    WriteLineNode,
)

# 知見1〜36で確認済みの主要XML名前空間URI。
WF_NS = "http://schemas.microsoft.com/netfx/2009/xaml/activities"
EXCEL_BUSINESS_NS = "clr-namespace:UiPath.Excel.Activities.Business;assembly=UiPath.Excel.Activities"
UI_NS = "http://schemas.uipath.com/workflow/activities"
X_NS = "http://schemas.microsoft.com/winfx/2006/xaml"
SAP_NS = "http://schemas.microsoft.com/netfx/2009/xaml/activities/presentation"
# 知見39: Modern UI Automation 活動(`uix:NApplicationCard`/`uix:NClick`等)
# の名前空間。design/adr-uipath-modern-ui.md 段階Aで `NApplicationCard` と
# `NClick` だけを `_DISPATCH` に登録し、そのほかの `uix:` 活動はこれまで
# どおり `UnknownActivityNode` のまま残す。
_OBJECT_REPOSITORY: ContextVar[ObjectRepository | None] = ContextVar(
    "uipath_object_repository", default=None
)
# 知見193・知見200: `UiPath.PDF.Activities`パッケージのうち
# `GetPDFPageCount`/`JoinPDF`/`ExtractPDFPageRange`等のPDFファイル
# 操作系活動群だけが使う、本調査で初めて遭遇した非`http://schemas.
# uipath.com/...`形の名前空間——`ReadPDFText`/`ReadPDFWithOCR`自体は
# 通常の`UI_NS`のまま。XAMLの`xmlns:upap`はCLRネームスペース文字列
# そのものをXML名前空間URIとして使う(lxmlは常に解決済みの完全URIを
# `elem.tag`へ渡すため、既存の`(namespace, tag)`ディスパッチ機構は
# この形式でも構造的にそのまま使える)。
PDF_NS = "clr-namespace:UiPath.PDF.Activities.PDF;assembly=UiPath.PDF.Activities"
# 知見217: `UiPath.System.Activities`パッケージ内だが、`ExtractFiles`/
# `CompressFiles`だけが使う別の非`UI_NS`名前空間——`PDF_NS`と同じ理由
# (CLRネームスペース文字列そのものをXML名前空間URIとして使う形)で
# 既存の`(namespace, tag)`ディスパッチ機構のまま対応できる。
COMPRESSION_NS = (
    "clr-namespace:UiPath.Activities.System.Compression.Workflow;"
    "assembly=UiPath.System.Activities"
)
# 知見224: `ui:ModifyText`の`Body`配下の子活動(`FindAndReplace`/
# `Trim`/`ToUpperLower`TextModification)だけが使う、`PDF_NS`/
# `COMPRESSION_NS`とも`uast:`(知見220、`ChangeCase`等)とも異なる
# 5番目の非`UI_NS`名前空間——これらはツールボックスの独立した
# 活動ではなく`ModifyText`内部専用の子活動のため`ui:`配下に無い。
TEXT_MODIFICATIONS_NS = (
    "clr-namespace:UiPath.Core.Activities.TextModifications;"
    "assembly=UiPath.System.Activities"
)
# 知見229: `MarkMailAsReadX`/`DeleteMailX`/`MoveMailX`だけが使う、
# `UiPath.Mail.Activities`パッケージ内の非`UI_NS`名前空間——`PDF_NS`/
# `COMPRESSION_NS`/`TEXT_MODIFICATIONS_NS`と同じ理由(CLRネームスペース
# 文字列そのものをXML名前空間URIとして使う形)で既存の
# `(namespace, tag)`ディスパッチ機構のまま対応できる。
MAIL_BUSINESS_NS = (
    "clr-namespace:UiPath.Mail.Activities.Business;"
    "assembly=UiPath.Mail.Activities"
)
# 知見220で発見した`uast:`名前空間(`ChangeCase`等——実機ヒット数が
# 低く(7件)見送り済み)——知見232の`ExtractText`(41件ヒット)で
# 初めて実装対象として採用し、ここで初めて定数化する。
SYSTEM_TEXT_NS = (
    "clr-namespace:UiPath.Activities.System.Text;assembly=UiPath.System.Activities"
)
# 知見253: `uas:GetUsernamePasswordX`が使う、`SYSTEM_TEXT_NS`の兄弟
# 名前空間(`.Text`サブパッケージが無い、`UiPath.Activities.System`
# 直下)——同じ`UiPath.System.Activities`アセンブリ内の別パッケージ。
SYSTEM_NS = "clr-namespace:UiPath.Activities.System;assembly=UiPath.System.Activities"
# 知見258: `UiPath.Word.Activities`——知見121実装時の実機ground-truth
# (`UiPath/skills`の`word-scope-file-path`テストタスク)は`ui:`の
# 汎用カタログ名前空間(`UI_NS`)+`FileName`属性だったが、独立に発見した
# 実機2件(`starmanfrommars/Robotic-Process-Automation-Lab`・
# `Apress/Robotic-Process-Automation-Using-UiPath-StudioX`)は
# 専用スキーマURI(別名`p:`)+`FilePath`属性という別の直列化規約
# ——同じCLRクラスがStudio/プロジェクトの種類によって異なるXAML
# 名前空間URIで直列化される実例(知見237/253の`uast:`/`uas:`とは違い、
# こちらは「別名前空間」ではなく「本当に異なるURI文字列」)。両方を
# ディスパッチ登録する。
WORD_NS = "http://schemas.uipath.com/workflow/activities/word"
# 知見273: `ModifyDate`内部専用の子活動(`FindStartEndDateModification`
# 等)が使う、`TEXT_MODIFICATIONS_NS`(`ModifyText`専用、知見224)と
# 同じ理由の非`UI_NS`名前空間——ツールボックスの独立した活動ではなく
# `ModifyDate`内部専用のため`ui:`配下に無い。
DATE_MODIFICATIONS_NS = (
    "clr-namespace:UiPath.Core.Activities.DateModifications;"
    "assembly=UiPath.System.Activities"
)
# 知見278: `uta:VerifyExpression`等が使う、`UiPath.Testing.Activities`
# パッケージ専用の非`UI_NS`名前空間——`PDF_NS`/`TEXT_MODIFICATIONS_NS`
# と同じ理由(CLRネームスペース文字列そのものをXML名前空間URIとして
# 使う形)で既存の`(namespace, tag)`ディスパッチ機構のまま対応できる。
TESTING_NS = "clr-namespace:UiPath.Testing.Activities;assembly=UiPath.Testing.Activities"
# 知見282: `uasf:DownloadFileFromUrl`が使う、`UiPath.System.Activities`
# パッケージ内の非`UI_NS`名前空間(本調査初出、`SYSTEM_TEXT_NS`/
# `SYSTEM_NS`の兄弟)。
FILE_OPERATIONS_NS = (
    "clr-namespace:UiPath.Activities.System.FileOperations;"
    "assembly=UiPath.System.Activities"
)


def _split_tag(tag: str) -> tuple[str | None, str]:
    """lxmlの`{namespace-uri}localname`形式を`(namespace_uri, localname)`に分解する。
    無名前空間タグ(通常は無い)は`(None, tag)`。"""
    if tag.startswith("{"):
        ns, _, local = tag[1:].partition("}")
        return ns, local
    return None, tag


def _is_property_element(local_name: str) -> bool:
    """`<Assign.To>`/`<Sequence.Variables>`のようなプロパティ要素構文
    (ドット区切り)かどうか。実際の子アクティビティとの判別に使う——
    ドットを含む要素はプロパティ値であって子アクティビティではない。"""
    return "." in local_name


def _parse_expr(raw: str | None, type_arguments: str | None = None) -> Expr:
    """属性値/テキストノードをIRの`Expr`に変換する(知見13: `[...]`角括弧なら
    VB式、それ以外は生リテラル、`{x:Null}`/`None`は未設定)。

    知見261: `hannannoor/supplyr-rpa`の実機XAML(`ui:WordInsertDataTable`
    の`Text`属性)で`Text="{}{{LINE_ITEMS}}"`という実例を発見した——
    先頭の`{}`はXAML標準の「値が`{`で始まるマークアップ拡張と誤認され
    ないようにする」エスケープ接頭辞(`{x:Null}`等とは無関係な、WPF/
    XAMLの一般的な構文規則)で、実際の値は`{{LINE_ITEMS}}`のみ
    (テンプレート内の実際のプレースホルダ表記と一致、同じXAML内の
    注釈コメントで確認済み)。この先頭エスケープを除去しないと、
    生成コードが誤った(`{}`を含む)文字列でプレースホルダ検索し、
    実機では一度も一致せず常に失敗する——活動固有ではない汎用的な
    XAML構文規則のため、このヘルパー自身で対応する(`[...]`角括弧
    判定より前に、`{x:Null}`判定の直後でチェックする)。"""
    if raw is None:
        return None
    if raw == "{x:Null}":
        return None
    stripped = raw.strip()
    if stripped.startswith("{}"):
        stripped = stripped[2:]
        raw = stripped
    if raw.startswith("%[") and raw.endswith("]"):
        # 知見306(UiPath 実機): 式に見えるリテラルは先頭に `%` を付けて保存される。
        # `%[abc]` は文字列 `[abc]`。`%%x`・`50%`・`%[k(end)]q` などはそのまま。
        return Literal(value=raw[1:])
    if stripped.startswith("[") and stripped.endswith("]"):
        return VbExpr(text=stripped[1:-1])
    return Literal(value=raw, type_arguments=type_arguments)


def _arg_type(arg: etree._Element | None) -> str | None:
    """`<InArgument x:TypeArguments="…">` の型(知見370)。"""
    return None if arg is None else _attr(arg, "TypeArguments", X_NS) or _attr(arg, "TypeArguments")


def _attr(elem: etree._Element, name: str, ns: str | None = None) -> str | None:
    """名前空間付き/無し属性を取得する簡易ヘルパー。"""
    key = f"{{{ns}}}{name}" if ns else name
    return elem.get(key)


def _attr_expr(elem: etree._Element, name: str) -> Expr:
    return _parse_expr(_attr(elem, name))


def _direct_children(elem: etree._Element) -> list[etree._Element]:
    """コメント/処理命令を除いた直接の子要素。"""
    return [c for c in elem if isinstance(c.tag, str)]


def _find_property_element(
    elem: etree._Element, local_property_name: str
) -> etree._Element | None:
    """`<ParentTag.PropertyName>`形式の直接の子を探す(タグ名の一致は
    ローカル名のサフィックスで判定——親タグ名自体は名前空間プレフィックス
    込みで変わりうるため、`.PropertyName`で終わるかで見る)。"""
    for child in _direct_children(elem):
        _, local = _split_tag(child.tag)
        if local == local_property_name or local.endswith(f".{local_property_name}"):
            return child
    return None


def _activity_children(elem: etree._Element) -> list[etree._Element]:
    """プロパティ要素(ドット区切り)を除いた、実際の子アクティビティ要素。"""
    result = []
    for child in _direct_children(elem):
        _, local = _split_tag(child.tag)
        if _is_property_element(local):
            continue
        result.append(child)
    return result


def _parse_body(elem: etree._Element) -> list[Node]:
    """直接の子アクティビティ列をパースする(`Sequence`/`If.Then`等の中身)。"""
    return [parse_activity(child) for child in _activity_children(elem)]


def _single_body(elem: etree._Element | None) -> list[Node]:
    """`If.Then`/`If.Else`のように0〜1個の子を持ちうるプロパティ要素の中身を
    ノード列として返す(知見5: 複数ステップなら`Sequence`で自動ラップされる
    ので、ここではラップを解かずそのまま1要素のリストにする——呼び出し側が
    `SequenceNode`かどうかで複数ステップかを判断できる)。"""
    if elem is None:
        return []
    return _parse_body(elem)


def _parse_variable_default(var_elem: etree._Element) -> str | None:
    """`Variable.Default`の値を取得する。知見7が記録した2つの直列化形の
    両方に対応する——(1)本fixtureの実例である属性形(`Default="init"`)、
    (2)公式ドキュメント上は確認されているが本fixtureには実例が無かった
    子要素形(`<Variable.Default><Literal x:TypeArguments="...">init
    </Literal></Variable.Default>`)。後者は`Literal`要素の`.text`を使う
    (`Literal`自身の`x:TypeArguments`は変数本体の型と一致するはずという
    前提——実機で不一致の実例が出た場合は要再検討)。属性形が優先
    (両方が同時に存在する実例は無いはずだが、存在する場合は属性を信じる)。
    """
    attr_default = _attr(var_elem, "Default")
    if attr_default is not None:
        return attr_default
    default_elem = _find_property_element(var_elem, "Default")
    if default_elem is None:
        return None
    children = _direct_children(default_elem)
    if not children:
        return None
    # 知見350: `<Literal Value="10" />` と `<mva:VisualBasicValue ExpressionText="…" />` も読む
    local = _split_tag(children[0].tag)[1]
    if local == "Literal" and _attr(children[0], "Value") is not None:
        return _attr(children[0], "Value")
    if local == "VisualBasicValue" and _attr(children[0], "ExpressionText") is not None:
        return f"[{_attr(children[0], 'ExpressionText')}]"
    return children[0].text


def _variable_default_is_literal(var_elem: etree._Element) -> bool:
    default_elem = _find_property_element(var_elem, "Default")
    children = _direct_children(default_elem) if default_elem is not None else []
    return bool(children) and _split_tag(children[0].tag)[1] == "Literal"


def _variable_default_unreadable(var_elem: etree._Element) -> bool:
    """`<Variable.Default>` の子が Literal・VisualBasicValue 以外(C# の CSharpValue など)。"""
    default_elem = _find_property_element(var_elem, "Default") if _attr(var_elem, "Default") is None else None
    children = _direct_children(default_elem) if default_elem is not None else []
    return bool(children) and _split_tag(children[0].tag)[1] not in ("Literal", "VisualBasicValue")


def _parse_variables(elem: etree._Element) -> list[VariableDecl]:
    """`Sequence.Variables`/`TryCatch.Variables`配下の`<Variable>`列。"""
    container = _find_property_element(elem, "Variables")
    if container is None:
        return []
    decls = []
    for var_elem in _direct_children(container):
        _, local = _split_tag(var_elem.tag)
        if local != "Variable":
            continue
        decls.append(
            VariableDecl(
                name=_attr(var_elem, "Name") or "",
                type_arguments=_attr(var_elem, "TypeArguments", X_NS)
                or _attr(var_elem, "TypeArguments")
                or "x:Object",
                default=_parse_variable_default(var_elem),
                default_unreadable=_variable_default_unreadable(var_elem),
                default_literal=_attr(var_elem, "Default") is None and _variable_default_is_literal(var_elem),
            )
        )
    return decls


def _parse_sequence(elem: etree._Element) -> SequenceNode:
    # SequenceX shares the direct children and Variables layout with Sequence,
    # but its Excel process scope needs a distinct code generation path.
    node_type = (
        SequenceXNode if _split_tag(elem.tag) == (EXCEL_BUSINESS_NS, "SequenceX") else SequenceNode
    )
    return node_type(
        variables=_parse_variables(elem),
        body=_parse_body(elem),
        display_name=_attr(elem, "DisplayName"),
    )


def _find_sequence_child(elem: etree._Element) -> etree._Element | None:
    for child in _activity_children(elem):
        ns, local = _split_tag(child.tag)
        if (ns, local) == (WF_NS, "Sequence"):
            return child
    return None


def _unwrap_body_sequence(body_prop_elem: etree._Element | None) -> list[Node]:
    """`ForEach.Body`/`While.Body`/`DoWhile.Body`/`ExcelApplicationScope.Body`
    のように、本体が**常に**(ステップ数によらず、0個でも)`<Sequence
    DisplayName="Body"/"Do">`でラップされるコンテナ(知見22: `ForEach`と
    `ExcelApplicationScope`は`ActivityAction`+`DelegateInArgument`を共用する
    同型構造)向けのヘルパー。`If.Then`/`If.Else`(複数ステップの時だけ
    `Sequence`でラップされる可変長コンテナ、知見5)とは異なる挙動のため
    `_single_body`とは別関数にしている。

    ラップ用`Sequence`自身がローカル変数を宣言している場合は、その Sequence ごと残す(変数の初期化を
    落とさない。前は読み捨てて NameError か誤った値になった、コーパスで 400 か所ほど、知見354)。
    """
    if body_prop_elem is None:
        return []
    seq = _find_sequence_child(body_prop_elem)
    if seq is None:
        return _parse_body(body_prop_elem)
    variables = _parse_variables(seq)
    if variables:
        return [_parse_sequence(seq)]
    return _parse_body(seq)


def _argument_text(prop_elem: etree._Element | None) -> str | None:
    """`<Assign.To><OutArgument ...>[result]</OutArgument></Assign.To>`の
    ように、プロパティ要素(`Assign.To`)自身ではなく**その子の`OutArgument`/
    `InArgument`要素**がテキストを持つ(プロパティ要素自身の`.text`は
    タグ間の空白のみ)。この子要素を見つけてその`.text`を返す。

    知見136: `OutArgument`/`InArgument`要素自身がテキストを持たず、
    代わりに`<CSharpReference>`/`<CSharpValue>`(知見129のC#式言語形)
    等のネストした子要素を持つ場合、`.text`はそのネスト要素の開始タグ
    直前の空白(改行+インデント)のみを返す——これを無視せずそのまま
    `Literal`の値として使うと、`'\n    ' = value`のような構文的に無効な
    Pythonコードを生成してしまう実害を`ShonHarsh/
    Wordle-Default-Word-Engine`の実機XAMLで発見した。テキストが空白のみ
    かつネストした子要素が存在する場合は、未対応の形として`None`を返し
    ——でっち上げた空白文字列を使わず、呼び出し元の既存の
    `# TODO`フォールバックに委ねる。"""
    if prop_elem is None:
        return None
    children = _direct_children(prop_elem)
    if not children:
        return None
    arg_elem = children[0]
    text = arg_elem.text
    if text is not None and text.strip() == "" and _direct_children(arg_elem):
        return None
    return text


def _value_arg_type(prop_elem: etree._Element | None) -> str | None:
    children = _direct_children(prop_elem) if prop_elem is not None else []
    return _arg_type(children[0]) if children else None


def _parse_assign(elem: etree._Element) -> AssignNode:
    to_elem = _find_property_element(elem, "To")
    value_elem = _find_property_element(elem, "Value")
    target = _parse_expr(_argument_text(to_elem))
    value = _parse_expr(_argument_text(value_elem), _value_arg_type(value_elem))
    return AssignNode(target=target, value=value)


def _parse_multiple_assign(elem: etree._Element) -> MultipleAssignNode:
    """知見122: `ui:MultipleAssign.AssignOperations`配下の`scg:List
    <ui:AssignOperation>`。各`AssignOperation`の`.To`/`.Value`は単一の
    `Assign`(`_parse_assign`)と全く同じ構造——同じ`_argument_text`
    ヘルパーをそのまま再利用する。"""
    ops_elem = _find_property_element(elem, "AssignOperations")
    assignments: list[AssignNode] = []
    if ops_elem is not None:
        for list_elem in _direct_children(ops_elem):
            for op_elem in _direct_children(list_elem):
                to_elem = _find_property_element(op_elem, "To")
                value_elem = _find_property_element(op_elem, "Value")
                target = _parse_expr(_argument_text(to_elem))
                value = _parse_expr(_argument_text(value_elem), _value_arg_type(value_elem))
                assignments.append(AssignNode(target=target, value=value))
    return MultipleAssignNode(assignments=assignments, display_name=_attr(elem, "DisplayName"))


def _parse_message_box(elem: etree._Element) -> MessageBoxNode:
    return MessageBoxNode(
        text=_attr_expr(elem, "Text"),
        caption=_attr_expr(elem, "Caption"),
        buttons=_attr(elem, "Buttons"),
        chosen_button=_attr_expr(elem, "ChosenButton"),
    )


def _parse_input_dialog(elem: etree._Element) -> InputDialogNode:
    return InputDialogNode(
        title=_attr_expr(elem, "Title"),
        label=_attr_expr(elem, "Label"),
        is_password=_attr(elem, "IsPassword"),
        options=_attr_expr(elem, "Options"),
        result=_in_argument_property_expr(elem, "Result"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_get_secure_credential(elem: etree._Element) -> GetSecureCredentialNode:
    return GetSecureCredentialNode(
        target=_attr_expr(elem, "Target") or _in_argument_property_expr(elem, "Target"),
        credential_type=_attr_or_none(elem, "CredentialType"),
        persistance_type=_attr_or_none(elem, "PersistanceType"),
        result=_attr_expr(elem, "Result") or _in_argument_property_expr(elem, "Result"),
        username=_attr_expr(elem, "Username") or _in_argument_property_expr(elem, "Username"),
        password=_attr_expr(elem, "Password") or _in_argument_property_expr(elem, "Password"),
        continue_on_error=_attr_expr(elem, "ContinueOnError"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_add_credential(elem: etree._Element) -> AddCredentialNode:
    return AddCredentialNode(
        target=_attr_expr(elem, "Target") or _in_argument_property_expr(elem, "Target"),
        credential_type=_attr_or_none(elem, "CredentialType"),
        persistance_type=_attr_or_none(elem, "PersistanceType"),
        username=_attr_expr(elem, "Username") or _in_argument_property_expr(elem, "Username"),
        password=_attr_expr(elem, "Password") or _in_argument_property_expr(elem, "Password"),
        secure_password=_attr_expr(elem, "SecurePassword")
        or _in_argument_property_expr(elem, "SecurePassword"),
        result=_attr_expr(elem, "Result") or _in_argument_property_expr(elem, "Result"),
        continue_on_error=_attr_expr(elem, "ContinueOnError"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_request_credential(elem: etree._Element) -> RequestCredentialNode:
    return RequestCredentialNode(
        title=_attr_expr(elem, "Title") or _in_argument_property_expr(elem, "Title"),
        message=_attr_expr(elem, "Message") or _in_argument_property_expr(elem, "Message"),
        result=_attr_expr(elem, "Result") or _in_argument_property_expr(elem, "Result"),
        username=_attr_expr(elem, "Username") or _in_argument_property_expr(elem, "Username"),
        password=_attr_expr(elem, "Password") or _in_argument_property_expr(elem, "Password"),
        continue_on_error=_attr_expr(elem, "ContinueOnError"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_get_username_password_x(elem: etree._Element) -> GetUsernamePasswordXNode:
    return GetUsernamePasswordXNode(
        credential=_attr_expr(elem, "Credential")
        or _in_argument_property_expr(elem, "Credential"),
        credential_name=_attr_expr(elem, "CredentialName")
        or _in_argument_property_expr(elem, "CredentialName"),
        credentials_source=_attr_or_none(elem, "CredentialsSource"),
        orchestrator_credential_name=_attr_expr(elem, "OrchestratorCredentialName"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_if(elem: etree._Element) -> IfNode:
    then_elem = _find_property_element(elem, "Then")
    else_elem = _find_property_element(elem, "Else")
    return IfNode(
        condition=_condition_expr(elem, "Condition"),
        then_body=_single_body(then_elem),
        else_body=_single_body(else_elem),
    )


def _parse_if_else_if_block(elem: etree._Element) -> IfElseIfBlockNode:
    then_elem = _find_property_element(elem, "Then")
    return IfElseIfBlockNode(
        display_name=_attr(elem, "DisplayName"),
        condition=_condition_expr(elem, "Condition"),
        then_body=_unwrap_body_sequence(then_elem),
    )


def _parse_if_else_if_v2(elem: etree._Element) -> IfElseIfV2Node:
    then_elem = _find_property_element(elem, "Then")
    else_elem = _find_property_element(elem, "Else")
    else_ifs_elem = _find_property_element(elem, "ElseIfs")
    else_ifs: list[IfElseIfBlockNode] = []
    if else_ifs_elem is not None:
        binding_lists = _direct_children(else_ifs_elem)
        if binding_lists:
            for block_elem in _direct_children(binding_lists[0]):
                _, local = _split_tag(block_elem.tag)
                if local == "IfElseIfBlock":
                    else_ifs.append(_parse_if_else_if_block(block_elem))
    return IfElseIfV2Node(
        display_name=_attr(elem, "DisplayName"),
        condition=_condition_expr(elem, "Condition"),
        then_body=_unwrap_body_sequence(then_elem),
        else_ifs=else_ifs,
        else_body=_unwrap_body_sequence(else_elem),
    )


def _parse_add_log_fields(elem: etree._Element) -> AddLogFieldsNode:
    return AddLogFieldsNode(
        display_name=_attr(elem, "DisplayName"),
        fields=_xkey_dict_entries(_find_property_element(elem, "Fields")),
    )


def _parse_remove_log_fields(elem: etree._Element) -> RemoveLogFieldsNode:
    return RemoveLogFieldsNode(
        display_name=_attr(elem, "DisplayName"),
        fields=_parse_property_element_list(elem, "Fields"),
    )


def _parse_deserialize_json(elem: etree._Element) -> DeserializeJsonNode:
    return DeserializeJsonNode(
        display_name=_attr(elem, "DisplayName"),
        type_argument=_attr(elem, "TypeArguments", X_NS) or _attr(elem, "TypeArguments"),
        json_string=_attr_expr(elem, "JsonString") or _in_argument_property_expr(elem, "JsonString"),
        json_object=_attr_expr(elem, "JsonObject") or _in_argument_property_expr(elem, "JsonObject"),
    )


def _parse_deserialize_json_array(elem: etree._Element) -> DeserializeJsonArrayNode:
    return DeserializeJsonArrayNode(
        display_name=_attr(elem, "DisplayName"),
        json_string=_attr_expr(elem, "JsonString") or _in_argument_property_expr(elem, "JsonString"),
        json_array=_attr_expr(elem, "JsonArray") or _in_argument_property_expr(elem, "JsonArray"),
    )


def _find_activity_action(elem: etree._Element) -> etree._Element | None:
    for child in _direct_children(elem):
        _, local = _split_tag(child.tag)
        if local == "ActivityAction":
            return child
    return None


def _parse_for_each(elem: etree._Element) -> ForEachNode:
    """`ui:ForEach`(知見5、`.Body`配下に`ActivityAction`+
    `DelegateInArgument`)と基本WF版`System.Activities.Statements.
    ForEach<T>`(知見155)の両方を扱う——後者は`Body`がContent
    Property(`.NET`のXAMLで省略可能な唯一のプロパティ)のため、
    `<ForEach.Body>`での明示ラップと、`<ForEach>`直下に`ActivityAction`
    を直接子として置く暗黙形の両方が実機で確認済み(`R1zzabh/
    signalforge`は前者、`plaah/web-application-with-rpa-dhl`・
    `rufoabrahamguyo/sow-calix`・`NihadVeliyev/Student-Placement-
    Eligibility-Automation-using-UiPath-and-Excel`・`EnnioArnold/
    Dispatcher-Framework`は後者)。`.Body`が見つからない場合は`elem`
    自身の直接の子から`ActivityAction`を探すフォールバックで両形式に
    対応する。"""
    body_elem = _find_property_element(elem, "Body")
    if body_elem is None:
        body_elem = elem
    action = _find_activity_action(body_elem)
    item_var = ""
    body: list[Node] = []
    if action is not None:
        arg_elem = _find_property_element(action, "Argument")
        if arg_elem is not None:
            for d in _direct_children(arg_elem):
                item_var = _attr(d, "Name") or ""
        body = _unwrap_body_sequence(action)
    return ForEachNode(
        item_var=item_var,
        values=_attr_expr(elem, "Values"),
        body=body,
        type_arguments=_attr(elem, "TypeArguments", X_NS) or "x:Object",
    )


def _parse_parallel_for_each(elem: etree._Element) -> ParallelForEachNode:
    """知見270: `ParallelForEach`(裸のcore WFタグ、`WF_NS`)——`ForEach`
    (知見5・155)と同じ`.Body`明示ラップ/直接子の両形式に対応する。構造
    パース自体は`_parse_for_each`と全く同じロジックだが、意味論上の
    区別(並行実行の近似)のため別のノード型(`ParallelForEachNode`)を
    返す。"""
    body_elem = _find_property_element(elem, "Body")
    if body_elem is None:
        body_elem = elem
    action = _find_activity_action(body_elem)
    item_var = ""
    body: list[Node] = []
    if action is not None:
        arg_elem = _find_property_element(action, "Argument")
        if arg_elem is not None:
            for d in _direct_children(arg_elem):
                item_var = _attr(d, "Name") or ""
        body = _unwrap_body_sequence(action)
    return ParallelForEachNode(
        item_var=item_var,
        values=_attr_expr(elem, "Values"),
        body=body,
        type_arguments=_attr(elem, "TypeArguments", X_NS) or "x:Object",
    )


def _parse_repeat_number_of_times_x(
    elem: etree._Element,
) -> RepeatNumberOfTimesXNode:
    body_elem = _find_property_element(elem, "Body")
    action = _find_activity_action(body_elem) if body_elem is not None else None
    item_var = "CurrentItem"
    body: list[Node] = []
    if action is not None:
        arg_elem = _find_property_element(action, "Argument")
        if arg_elem is not None:
            for d in _direct_children(arg_elem):
                item_var = _attr(d, "Name") or item_var
        body = _unwrap_body_sequence(action)
    return RepeatNumberOfTimesXNode(
        number_of_times=_attr_expr(elem, "NumberOfTimes")
        or _in_argument_property_expr(elem, "NumberOfTimes"),
        start_at=_attr_expr(elem, "StartAt")
        or _in_argument_property_expr(elem, "StartAt"),
        item_var=item_var,
        body=body,
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_for_each_row(elem: etree._Element) -> ForEachNode:
    """知見118: `ui:ForEachRow`(`UiPath.System.Activities`、`SuneetPatil/
    IRCTC-tatkal-booking`等の実機XAMLで発見)。`ui:ForEach`(知見5)と
    直接の子要素構造が全く同じ(`.Body`→`ActivityAction`+
    `DelegateInArgument`→`Sequence`)で、唯一の違いは反復対象を指す属性名
    (`Values`ではなく`DataTable`)——意味論も「反復対象の各要素を
    `item_var`へ束縛してbodyを実行する」で完全に同じ(`DataTable`は
    `list[dict]`表現、知見114・115で確立)のため、既存の`ForEachNode`/
    `_generate_for_each`をそのまま再利用する(新しいノード型・生成関数は
    不要)。`TypeArguments`は実機で`sd:DataRow`固定だったが、`ForEachNode.
    type_arguments`自体はコード生成に影響しない(デバッグ情報としての
    保持のみ)ため、確認済みの値のままそのまま使う。"""
    body_elem = _find_property_element(elem, "Body")
    action = _find_activity_action(body_elem) if body_elem is not None else None
    item_var = ""
    body: list[Node] = []
    if action is not None:
        arg_elem = _find_property_element(action, "Argument")
        if arg_elem is not None:
            for d in _direct_children(arg_elem):
                item_var = _attr(d, "Name") or ""
        body = _unwrap_body_sequence(action)
    return ForEachNode(
        item_var=item_var,
        values=_attr_expr(elem, "DataTable"),
        body=body,
        type_arguments=_attr(elem, "TypeArguments", X_NS) or "sd:DataRow",
    )


def _qualified_type_name(elem: etree._Element, name: str) -> str:
    """`s:Exception` の接頭辞を解決する。clr-namespace なら `System.Exception`、UiPath の活動の名前空間なら
    `ui:BusinessRuleException`(接頭辞が `s1:` などでも同じ名前になる)。解決できなければそのまま。"""
    prefix, sep, local = name.rpartition(":")
    namespace = elem.nsmap.get(prefix) if sep else None
    if namespace and namespace.startswith("clr-namespace:"):
        return namespace[len("clr-namespace:"):].split(";")[0] + "." + local
    if namespace == UI_NS:
        return "ui:" + local
    return name


def _parse_try_catch(elem: etree._Element) -> TryCatchNode:
    catches_elem = _find_property_element(elem, "Catches")
    catches: list[CatchArm] = []
    if catches_elem is not None:
        for catch_elem in _direct_children(catches_elem):
            _, local = _split_tag(catch_elem.tag)
            if local != "Catch":
                continue
            exc_type = _qualified_type_name(catch_elem, _attr(catch_elem, "TypeArguments", X_NS) or _attr(
                catch_elem, "TypeArguments"
            ) or "")
            action = _find_activity_action(catch_elem)
            var_name = None
            body: list[Node] = []
            if action is not None:
                arg_elem = _find_property_element(action, "Argument")
                if arg_elem is not None:
                    for d in _direct_children(arg_elem):
                        var_name = _attr(d, "Name")
                # Handler は ActivityAction の Content Property。実コーパスの Catch(508 件)は
                # すべて `<ActivityAction.Handler>` を書かず本体を直接の子に置く形だった。
                handler = _find_property_element(action, "Handler")
                body = _single_body(handler if handler is not None else action)
            catches.append(CatchArm(exception_type=exc_type, var_name=var_name, body=body))
    finally_elem = _find_property_element(elem, "Finally")
    return TryCatchNode(
        try_body=_single_body(_find_property_element(elem, "Try")),
        variables=_parse_variables(elem),
        catches=catches,
        finally_body=_single_body(finally_elem),
    )


def _parse_switch(elem: etree._Element) -> SwitchNode:
    """`Switch`の`case`群は`IDictionary<TKey, Activity>`(知見21、`x:Key`は
    アクティビティ要素自身の属性)だが、`Default`は辞書のキーではなく
    .NETの`Switch<T>.Default`という**別のプロパティ**で、`<Switch.Default>`
    というプロパティ要素として直列化される(知見40で実機確認——当初は
    `Default`も何らかの特別な`x:Key`を持つ辞書エントリだろうと誤って
    仮定しており、`_activity_children()`がプロパティ要素を除外するため
    `<Switch.Default>`配下の活動が完全に無言で読み捨てられるバグがあった)。
    """
    arms: list[SwitchArm] = []
    default_elem = _find_property_element(elem, "Default")
    if default_elem is not None:
        default_children = _direct_children(default_elem)
        if default_children:
            arms.append(SwitchArm(key=None, body=[parse_activity(default_children[0])]))
    for child in _activity_children(elem):
        key = _attr(child, "Key", X_NS) or _attr(child, "Key")
        arms.append(SwitchArm(key=key, body=[parse_activity(child)]))
    return SwitchNode(
        expression=_condition_expr(elem, "Expression"),
        type_arguments=_attr(elem, "TypeArguments", X_NS) or _attr(elem, "TypeArguments") or "",
        arms=arms,
    )


def _condition_expr(elem: etree._Element, attr_name: str) -> Expr:
    """知見122: `Condition`は通常`[...]`角括弧の属性形(`_attr_expr`、
    知見14で確認済みの「角括弧式の正体は`VisualBasicValue`の省略記法」
    という理解の通り)だが、`cameronmcnz/uipath-tutorials`の実機XAMLで
    `<X.Condition><mva:VisualBasicValue ExpressionText="..." />
    </X.Condition>`という、省略されない要素形そのものに実際に出会った
    ——`ExpressionText`は角括弧無しの生のVB式テキストを保持する。属性形
    が無い場合のみこの要素形へフォールバックする。"""
    direct = _attr_expr(elem, attr_name)
    if direct is not None:
        return direct
    prop_elem = _find_property_element(elem, attr_name)
    if prop_elem is None:
        return None
    for child in _direct_children(prop_elem):
        _, local = _split_tag(child.tag)
        if local == "VisualBasicValue":
            text = _attr(child, "ExpressionText")
            if text is not None:
                return VbExpr(text=text)
    return None


def _parse_while(elem: etree._Element) -> WhileNode:
    body_elem = _find_property_element(elem, "Body")
    return WhileNode(
        condition=_condition_expr(elem, "Condition"), body=_unwrap_body_sequence(body_elem)
    )


def _parse_do_while(elem: etree._Element) -> DoWhileNode:
    body_elem = _find_property_element(elem, "Body")
    return DoWhileNode(
        condition=_condition_expr(elem, "Condition"), body=_unwrap_body_sequence(body_elem)
    )


def _parse_parallel(elem: etree._Element) -> ParallelNode:
    return ParallelNode(branches=[parse_activity(c) for c in _activity_children(elem)])


def _cursor_offset(cursor_elem: etree._Element, attr_name: str) -> str | None:
    """知見105: `OffsetX`/`OffsetY`は属性形(`OffsetX="5"`)と、プロパティ
    要素形(`<CursorPosition.OffsetX><InArgument x:TypeArguments="x:Int32"
    /></CursorPosition.OffsetX>`、`InArgument`が空なら未設定)の両方が
    実機で確認済み(`PacktPublishing/Robotic-Process-Automation-Projects`
    の実例)。"""
    direct = _attr(cursor_elem, attr_name)
    if direct is not None:
        return direct
    prop_elem = _find_property_element(cursor_elem, attr_name)
    if prop_elem is None:
        return None
    children = _direct_children(prop_elem)
    if not children:
        return None
    return children[0].text


def _target_timeout(elem: etree._Element) -> Expr:
    """知見297: Classic のタイムアウトは Target に格納される。"""
    prop = _find_property_element(elem, "Target")
    if prop is not None:
        for target in _direct_children(prop):
            if _split_tag(target.tag)[1] == "Target":
                return _attr_expr(target, "TimeoutMS") or _in_argument_property_expr(target, "TimeoutMS")
    return None


def _target_selector(elem: etree._Element) -> str | None:
    """知見163: `<X.Target><ui:Target Selector="..." /></X.Target>`から
    `Selector`属性を取得する共通ヘルパー——`Click`/`Hover`/`Activate`/
    `TypeInto`/`TypeSecureText`/`SendHotkey`/`GetText`/`GetFullText`/
    `SelectItem`/`UiElementExists`の10箇所で同一のインライン実装が
    重複していた(バグ修正+重複解消を1回で行う、知見133・141と同じ
    パターン)。知見128のStudio実機ground-truthコーパス(`Activate.xaml`
    等)で`Selector="{x:Null}"`(未設定)という実例を発見した際、
    重複していた10箇所全てが`_parse_expr`(知見13の`{x:Null}`→
    `None`正規化規約)を経由せず`_attr()`で生テキストを直接読んでいた
    ため、この規約から漏れて`selector`に文字列`"{x:Null}"`がそのまま
    残っていた(本来`None`であるべき値が真値として`if not node.
    selector:`判定を素通りし、`# TODO: ... had no mappable attributes:
    {x:Null}`という紛らわしい文言になっていた——でっち上げではない
    ため動作は安全側のままだったが、`None`の場合の「no selector
    captured」という分かりやすい文言には倒れていなかった)。"""
    target_prop = _find_property_element(elem, "Target")
    if target_prop is None:
        return None
    selector = None
    for child in _direct_children(target_prop):
        _, local = _split_tag(child.tag)
        if local == "Target":
            selector = _attr(child, "Selector")
    if selector == "{x:Null}":
        return None
    if selector and selector.startswith("[") and selector.endswith("]"):
        # 定数の VB 文字列(`["<webctrl .../>"]`)は値が同じ静的セレクタとして読む(実機 run 29〜33 の形)。
        constant, _ = parse_vb_expr(selector[1:-1])
        if isinstance(constant, StringLiteral):
            return constant.value
    return selector


# design/adr-uipath-modern-ui.md 段階A: `uix:NClick` と
# `uix:TargetAnchorable` の確認済み属性の許可リスト(知見39の実機 Notepad 例
# + 実機 `atenbensel/AMS-Alert-Reponse` の `Main.xaml`(2026-11-30 取得)の
# `NClick` 要素構成で確認)。ここに無い非名前空間属性は
# `ModernTargetInfo.unknown_attributes` へ記録し、コード生成時に
# `# WARNING:` へ列挙する——挙動に影響しうる未知の属性があっても
# `# TODO` にはしない(実際の XAML には版ごとに属性が増えるため)。
_MODERN_NCLICK_KNOWN_ATTRS = frozenset(
    {"ClickType", "DisplayName", "KeyModifiers", "MouseButton"}
)
# 段階B: `uix:NTypeInto` の確認済み属性(実機5ファイル11件 + UiPath
# 公式ドキュメントの TypeInto API リファレンスで確認)。`Text` は入力文字列
# 属性、`SecureText` はパスワード入力用(＋付随する `IsPassword` メタデータ、
# Classic の `ui:TypeSecureText` と同じく `text` へ入れる)。
# ここに無い属性(`Timeout`/`HealingAgentBehavior`/`ScopeIdentifier`/
# `Version` 等)は `unknown_attributes` へ回り `# WARNING:` になる。
_MODERN_NTYPEINTO_KNOWN_ATTRS = frozenset(
    {
        "DisplayName",
        "Text",
        "SecureText",
        "IsPassword",
        "ActivateBefore",
        "ClickBeforeMode",
        "EmptyFieldMode",
        "ClipboardMode",
        "InteractionMode",
    }
)
# 段階B: `uix:NGetText` の確認済み属性(実機3ファイル7件で確認)。
# 出力先は `TextString` 属性か `<NGetText.Text>` 子要素形のいずれか。
_MODERN_NGETTEXT_KNOWN_ATTRS = frozenset({"DisplayName", "TextString"})
_MODERN_NHOVER_KNOWN_ATTRS = frozenset({"DisplayName", "HoverTime", "InteractionMode"})
_MODERN_SHORTCUT_DEFAULTS = {
    "ActivateBefore": "True",
    "ClickBeforeMode": "None",
    "DelayBetweenShortcuts": "{x:Null}",
    "DelayBetweenKeys": "{x:Null}",
    "InteractionMode": "HardwareEvents",
}
_MODERN_NSHORTCUTS_KNOWN_ATTRS = frozenset(
    {"DisplayName", "Shortcuts", *_MODERN_SHORTCUT_DEFAULTS}
)
_MODERN_SHORTCUT_PART = re.compile(r"\[((?:[duk]\([A-Za-z0-9]+\))+)\]|([a-z0-9])")
_MODERN_SHORTCUT_EVENT = re.compile(r"([duk])\(([A-Za-z0-9]+)\)")
_MODERN_SHORTCUT_MODIFIERS = {"ctrl": "Ctrl", "alt": "Alt", "shift": "Shift"}
_MODERN_SHORTCUT_NAMED_KEYS = frozenset({"tab", "enter", "down", "end", "del", "f3", "f4"})
_MODERN_SELECT_GUARDED = (
    "AlterIfDisabled", "ContinueOnError", "DelayAfter", "DelayBefore",
    "InteractionMode", "InUiElement", "OutUiElement",
)
_MODERN_SELECT_KNOWN_ATTRS = frozenset({"DisplayName", "Item", *_MODERN_SELECT_GUARDED})
_MODERN_CHECK_GUARDED = ("Exists", "InUiElement", "OutUiElement", "DelayBefore")
_MODERN_CHECK_KNOWN_ATTRS = frozenset({
    "DisplayName", "Mode", "Timeout", "EnableIfExists", "EnableIfNotExists",
    *_MODERN_CHECK_GUARDED,
})
_MODERN_TARGET_KNOWN_ATTRS = frozenset(
    {
        "ElementType",
        "FriendlyName",
        "FullSelectorArgument",
        "FuzzySelectorArgument",
        "ScopeSelectorArgument",
        "Reference",
        "SearchSteps",
        "ImageBase64",
        "InformativeScreenshot",
        "DesignTimeRectangle",
    }
)
# 値を保持せず存在だけ記録するデザイン時メタデータ(Base64 の値を
# 生成コードやテスト出力へ流さないため)。
_MODERN_TARGET_DESIGN_TIME_ATTRS = frozenset(
    {"ImageBase64", "DesignTimeRectangle", "InformativeScreenshot"}
)
# 実機確認済みの列挙値だけ Classic の語彙へ写す(知見39)。ここに無い値
# (`Double`/`Right` 等)は生のまま保持し、既存の `_CLICK_TYPE_KWARGS`/
# `_MOUSE_BUTTON_KWARGS` に無い値として `# TODO` へ倒れる。
_MODERN_CLICK_TYPE_MAP = {"Single": "CLICK_SINGLE"}
_MODERN_MOUSE_BUTTON_MAP = {"Left": "BTN_LEFT"}


def _modern_unknown_attrs(elem: etree._Element, known: frozenset[str]) -> list[str]:
    """許可リストに無い非名前空間属性名をソート済みで返す。`sap:`/
    `sap2010:` 等の名前空間付き属性(デザイナーの表示用メタデータ)は
    判定の対象外とする。"""
    return sorted(key for key in elem.attrib if not key.startswith("{") and key not in known)


def _modern_selector_part(raw: str | None) -> str | None:
    """`ScopeSelectorArgument`/`FullSelectorArgument` の1片を取り出す。
    欠落・`{x:Null}`・空・変数参照など文字列リテラルでない場合は `None`
    (呼び出し側がセレクタ全体を `None` にし、既存の「no selector
    captured」の `# TODO` に倒れる)。"""
    expr = _parse_expr(raw)
    if not isinstance(expr, Literal):
        return None
    if not expr.value.strip():
        return None
    return expr.value


def _modern_target_anchor(elem: etree._Element) -> etree._Element | None:
    target_prop = _find_property_element(elem, "Target")
    if target_prop is not None:
        for child in _direct_children(target_prop):
            if _split_tag(child.tag)[1] == "TargetAnchorable":
                return child
    return None


def _parse_modern_target(
    elem: etree._Element, known_attrs: frozenset[str]
) -> tuple[str | None, ModernTargetInfo]:
    """Modern UI 活動共通のターゲット抽出
    (段階Aで `_parse_modern_click` 内にあった処理を段階Bで共通化したもの
    ——`NClick` の振る舞いは変えない)。`Target` 配下の最初の
    `TargetAnchorable` から Scope+Full 連結セレクタと `ModernTargetInfo`
    を作る。`VerifyOptions` 子要素があれば `has_verify_options` を立てる
    (実行後の検証は再現しないが `# WARNING:` に留める、段階Aの Fuzzy
    フォールバックと同じ基準)。"""
    target_anchor = _modern_target_anchor(elem)
    selector: str | None = None
    fuzzy_selector: str | None = None
    search_steps: str | None = None
    element_type: str | None = None
    friendly_name: str | None = None
    design_time_attributes: list[str] = []
    target_unknowns: list[str] = []
    reference = None
    repository_status = None
    web_selector_variables: dict[str, str] = {}
    web_selector_concat = None
    web_selector_format = False
    if target_anchor is not None:
        raw_scope = _attr_or_none(target_anchor, "ScopeSelectorArgument")
        raw_full = _attr_or_none(target_anchor, "FullSelectorArgument")
        scope = _modern_selector_part(raw_scope)
        full = _modern_selector_part(raw_full)
        fuzzy_selector = _attr_or_none(target_anchor, "FuzzySelectorArgument")
        search_steps = _attr_or_none(target_anchor, "SearchSteps")
        reference = _attr_or_none(target_anchor, "Reference")
        scope_missing = raw_scope is None or not raw_scope.strip()
        full_expr = _parse_expr(raw_full)
        if scope_missing and is_full_web_selector(full):
            selector = full
        elif isinstance(full_expr, VbExpr) and (scope_missing or is_web_selector(scope)):
            dynamic = web_selector_template(scope or "", full_expr.text)
            if dynamic is not None:
                selector, web_selector_variables, concat_template, web_selector_format = dynamic
                if concat_template is not None:
                    web_selector_concat = (full_expr.text, concat_template)
        if reference:
            # Retain the existing repository diagnostic for expressions; a
            # descriptor must not take precedence over an inline VB template.
            if (selector is not None and not web_selector_variables) or (scope is not None and full is not None):
                repository_status = "inline"
            else:
                repo = _OBJECT_REPOSITORY.get()
                descriptor = repo.target(reference) if repo is not None else None
                if descriptor is None:
                    repository_status = "local descriptor unavailable"
                else:
                    repo_steps = descriptor.get("SearchSteps")
                    fuzzy_selector = fuzzy_selector or descriptor.get("FuzzySelectorArgument")
                    recovered, repository_status = _recover_repository_selector(
                        raw_scope, raw_full, search_steps, descriptor
                    )
                    search_steps = search_steps or repo_steps
                    if recovered is not None and not web_selector_variables:
                        scope, full = recovered
        if scope is not None and full is not None:
            selector = scope + full
        element_type = _attr_or_none(target_anchor, "ElementType")
        friendly_name = _attr_or_none(target_anchor, "FriendlyName")
        design_time_attributes = sorted(
            name
            for name in _MODERN_TARGET_DESIGN_TIME_ATTRS
            if _attr_or_none(target_anchor, name) is not None
        )
        target_unknowns = _modern_unknown_attrs(target_anchor, _MODERN_TARGET_KNOWN_ATTRS)
    activity_unknowns = _modern_unknown_attrs(elem, known_attrs)
    modern = ModernTargetInfo(
        fuzzy_selector=fuzzy_selector,
        search_steps=search_steps,
        element_type=element_type,
        friendly_name=friendly_name,
        unknown_attributes=sorted(set(activity_unknowns) | set(target_unknowns)),
        design_time_attributes=design_time_attributes,
        has_verify_options=_find_property_element(elem, "VerifyOptions") is not None,
        object_reference=reference,
        object_repository_status=repository_status,
        web_selector_variables=web_selector_variables,
        web_selector_concat=web_selector_concat,
        web_selector_format=web_selector_format,
    )
    return selector, modern


def _recover_repository_selector(
    raw_scope: str | None,
    raw_full: str | None,
    search_steps: str | None,
    descriptor: dict[str, str],
) -> tuple[tuple[str, str] | None, str]:
    """Fill absent selector parts without replacing expressions or mixing targets."""
    scope = _modern_selector_part(descriptor.get("ScopeSelectorArgument"))
    full = _modern_selector_part(descriptor.get("FullSelectorArgument"))
    if scope is None or full is None:
        return None, "descriptor has no complete strict selector"
    for steps in (search_steps, descriptor.get("SearchSteps")):
        if steps and "Selector" not in {part.strip() for part in steps.split(",")}:
            return None, "strict selector disabled"
    for inline, stored in ((raw_scope, scope), (raw_full, full)):
        if inline and inline.strip() and _modern_selector_part(inline) != stored:
            return None, "inline selector disagrees with descriptor or is an expression"
    if any(marker in part for part in (scope, full) for marker in ("{{", "}}")):
        return None, "parameterized descriptor"
    try:
        for part in (scope, full):
            root = etree.fromstring(
                f"<selector>{part}</selector>".encode("utf-8"),
                parser=etree.XMLParser(resolve_entities=False, no_network=True),
            )
            if len(root) == 0 or any(not isinstance(child.tag, str) for child in root):
                return None, "invalid strict selector"
    except etree.XMLSyntaxError:
        return None, "invalid strict selector"
    return (scope, full), "resolved"


def _modern_web_timings(elem: etree._Element, selector: str | None, modern: ModernTargetInfo) -> dict[str, Expr]:
    """Web だけで使用するミリ秒の XAML 属性（知見297）。

    Modern の `DelayBefore`/`DelayAfter` は秒単位（`_parse_modern_check` と同じ
    前提）で、Classic のミリ秒のフィールドへ渡すと待機が約 1000 分の 1 になる。
    暗黙に変換せず、値が設定されていれば `unsupported_options` に入れて TODO に
    する（コードレビューの指摘、2026-12-01）。`TimeoutMS` はミリ秒の属性なので
    そのまま渡す。
    """
    if not is_web_selector(selector):
        return {}
    seconds = ("DelayBefore", "DelayAfter")
    modern.unknown_attributes = [
        name for name in modern.unknown_attributes if name not in (*seconds, "TimeoutMS")
    ]
    modern.unsupported_options.extend(
        name for name in seconds
        if _modern_argument_is_bound(elem, name) and name not in modern.unsupported_options
    )
    return {"timeout_ms": _attr_expr(elem, "TimeoutMS")}


def _web_interaction_mode(elem: etree._Element) -> str | None:
    if _find_property_element(elem, "InteractionMode") is not None:
        return "(property element)"
    return _attr_or_none(elem, "InteractionMode")


def _parse_modern_click(elem: etree._Element) -> ClickNode:
    """`uix:NClick`(知見39、design/adr-uipath-modern-ui.md 段階A)を既存の
    `ClickNode` へ正規化する。セレクタは同じ `TargetAnchorable` の
    `ScopeSelectorArgument` と `FullSelectorArgument` をこの順に連結した
    もの(連結結果は Classic の1本のセレクタと同じ形になり、
    `selector_text_to_pywinauto` にそのまま渡せる)。`ScopeSelectorArgument`
    が無いときに祖先カードのセレクタで補うことは、実機で確認できていない
    のでしない——パーサーは文脈に依存せず、カードの外の `NClick` も同じ
    規則で扱う。Modern 固有の情報は `modern_target` に保持する(捨てない)。
    """
    selector, modern = _parse_modern_target(elem, _MODERN_NCLICK_KNOWN_ATTRS)
    raw_click_type = _attr(elem, "ClickType")
    raw_mouse_button = _attr(elem, "MouseButton")
    web_options = []
    if is_web_selector(selector):
        modern.web_interaction_mode = _web_interaction_mode(elem)
        for name in ("ContinueOnError", "InUiElement", "OutUiElement"):
            default = "False" if name == "ContinueOnError" else None
            if _modern_argument_is_bound(elem, name) and (
                _attr_or_none(elem, name) != default or _find_property_element(elem, name) is not None
            ):
                web_options.append(name)
    return ClickNode(
        selector=selector,
        web_unsupported_options=web_options,
        display_name=_attr(elem, "DisplayName"),
        click_type=_MODERN_CLICK_TYPE_MAP.get(raw_click_type, raw_click_type),
        mouse_button=_MODERN_MOUSE_BUTTON_MAP.get(raw_mouse_button, raw_mouse_button),
        # `KeyModifiers`: 実機確認済みの `None` はそのまま、それ以外の値も
        # 生で保持する(既存の `_KEY_MODIFIERS_CONFIRMED_DEFAULTS` に無い値
        # として `# TODO` へ倒れる)。
        key_modifiers=_attr(elem, "KeyModifiers"),
        modern_target=modern,
        **_modern_web_timings(elem, selector, modern),
    )


def _parse_modern_type_into(elem: etree._Element) -> TypeIntoNode:
    """`uix:NTypeInto`(design/adr-uipath-modern-ui.md 段階B、実機5ファイル
    11件で確認)を既存の `TypeIntoNode` へ正規化する。セレクタ合成は
    `_parse_modern_target` で `NClick` と共通。列挙値の写像は実例と公式
    ドキュメントで確認できたものだけ——`ClickBeforeMode` は `None`→未設定・
    `Single`→`"True"`(入力前のシングルクリック、Classic の
    `ClickBeforeTyping="True"` と同じ `.click_input()`)のみ写し、
    `Double`(ドキュメント上の語彙だが実例未確認)等は生のまま入れて既存の
    ガードで `# TODO` に倒す。`EmptyFieldMode` は生のまま `empty_field`
    へ入れる(`"SingleLine"` は実機11件全てで確認＋消去の機構が公式
    ドキュメントで `[End, Shift+Home, Del]` と確認済みのためコード生成側が
    再現する。それ以外は既存のガードで `# TODO`)。`Text` 属性が無ければ
    `SecureText` 属性を使う(Classic の `ui:TypeSecureText` と同じ判断)。
    デスクトップの `InteractionMode` は `"HardwareEvents"`(生成コードの `type_keys()`
    そのもの、ドキュメント上の語彙)以外が明示されれば
    `unsupported_options` へ入れて `# TODO` に倒す(`SameAsCard` はカード
    継承の解決が未確認のため再現できない)。`ClipboardMode` も `"Never"`
    (1文字ずつ入力、生成コードと同じ)以外は同様に `# TODO`。
    `ActivateBefore` は Classic と同じ真偽値のためそのまま渡す。
    """
    selector, modern = _parse_modern_target(elem, _MODERN_NTYPEINTO_KNOWN_ATTRS)
    raw_click_before = _attr_or_none(elem, "ClickBeforeMode")
    raw_empty_field = _attr_or_none(elem, "EmptyFieldMode")
    if is_web_selector(selector):
        # 知見312(UiPath 実機、Web の NTypeInto V5): 省略時はクリックしてから 1 行を消して入力した。
        raw_click_before = "Single" if raw_click_before is None else raw_click_before
        raw_empty_field = "SingleLine" if raw_empty_field is None else raw_empty_field
    if raw_click_before in (None, "None"):
        click_before_typing: Expr = None
    elif raw_click_before == "Single":
        click_before_typing = Literal("True")
    else:
        # 生のまま保持し、既存のガードで `# TODO` に倒す。`_attr_expr` を
        # 使わないのは、VB式が `VbExpr` になると `_literal_str` が `None`
        # を返して「クリックしない」扱いで実コード生成されてしまう(危険側)
        # ため——`Literal` の生値ならガードが確実に `# TODO` に倒す(安全側)。
        click_before_typing = Literal(raw_click_before)
    empty_field: Expr = None if raw_empty_field is None else Literal(raw_empty_field)
    raw_clipboard = _attr_or_none(elem, "ClipboardMode")
    if raw_clipboard is not None and raw_clipboard != "Never":
        modern.unsupported_options.append(f"ClipboardMode={raw_clipboard!r}")
    raw_interaction = _attr_or_none(elem, "InteractionMode")
    if is_web_selector(selector):
        modern.web_interaction_mode = _web_interaction_mode(elem)
        modern.unsupported_options.extend(
            name for name in ("ClickBeforeMode", "EmptyFieldMode", "ClipboardMode", "ActivateBefore",
                              "DelayBetweenKeys", "DeselectAfter", "InUiElement", "OutUiElement")
            if _find_property_element(elem, name) is not None
            or (name in ("DelayBetweenKeys", "DeselectAfter", "InUiElement", "OutUiElement")
                and _modern_argument_is_bound(elem, name))
        )
    elif raw_interaction is not None and raw_interaction != "HardwareEvents":
        modern.unsupported_options.append(f"InteractionMode={raw_interaction!r}")
    modern.unsupported_options.sort()
    return TypeIntoNode(
        selector=selector,
        display_name=_attr(elem, "DisplayName"),
        text=_attr_expr(elem, "Text") or _attr_expr(elem, "SecureText"),
        secure=_attr_expr(elem, "Text") is None and _attr_expr(elem, "SecureText") is not None,
        empty_field=empty_field,
        click_before_typing=click_before_typing,
        activate_before=_attr_expr(elem, "ActivateBefore"),
        modern_target=modern,
        **_modern_web_timings(elem, selector, modern),
    )


def _parse_modern_get_text(elem: etree._Element) -> GetTextNode:
    """`uix:NGetText`(design/adr-uipath-modern-ui.md 段階B、実機3ファイル
    7件で確認、可視テキストの取得)を既存の `GetTextNode`
    (`full_text=False` のまま)へ正規化する。セレクタ合成は
    `_parse_modern_target` で共通。出力先は `TextString` 属性(実機3件)か
    `<NGetText.Text><OutArgument>...</OutArgument></NGetText.Text>` という
    子要素形(実機1件、`GetFullText`/`GetValue` と同じ抽出方法)のいずれか。
    """
    selector, modern = _parse_modern_target(elem, _MODERN_NGETTEXT_KNOWN_ATTRS)
    return GetTextNode(
        selector=selector,
        display_name=_attr(elem, "DisplayName"),
        text=_attr_expr(elem, "TextString") or _in_argument_property_expr(elem, "Text"),
        modern_target=modern,
        **_modern_web_timings(elem, selector, modern),
    )


def _parse_modern_hover(elem: etree._Element) -> HoverNode:
    """実例の HoverTime は移動後の滞留秒数で、Classic の DelayBefore
    とは順序が異なる。Classic のマウス移動を使い、滞留は生成時に警告する。
    明示された非 HardwareEvents の入力方式はマウス移動で代用しない。
    """
    selector, modern = _parse_modern_target(elem, _MODERN_NHOVER_KNOWN_ATTRS)
    interaction = _attr(elem, "InteractionMode")
    if interaction not in (None, "HardwareEvents"):
        modern.unsupported_options.append(f"InteractionMode={interaction!r}")
    if _find_property_element(elem, "InteractionMode") is not None:
        modern.unsupported_options.append("InteractionMode property element")
    hover_time = _attr(elem, "HoverTime")
    if _find_property_element(elem, "HoverTime") is not None:
        hover_time = "property element"
    return HoverNode(
        selector=selector,
        display_name=_attr(elem, "DisplayName"),
        modern_target=modern,
        **_modern_web_timings(elem, selector, modern),
        hover_time=hover_time,
    )


def _parse_modern_single_shortcut(raw: str | None) -> tuple[str, str] | None:
    """hk で囲んだ1打鍵を読み、前後の修飾キーが逆順で対応することを確認する。
    同方向の複数イベントを一つの角括弧にまとめた Studio の記録形も扱う。
    """
    if raw is None or not raw.startswith("[d(hk)]") or not raw.endswith("[u(hk)]"):
        return None
    body = raw[len("[d(hk)]"):-len("[u(hk)]")]
    events: list[tuple[str, str]] = []
    end = 0
    for part in _MODERN_SHORTCUT_PART.finditer(body):
        if part.start() != end:
            return None
        end = part.end()
        group, character = part.groups()
        if group is None:
            events.append(("literal", character))
            continue
        tokens = _MODERN_SHORTCUT_EVENT.findall(group.lower())
        if len(tokens) > 1 and {action for action, _ in tokens} not in ({"d"}, {"u"}):
            return None
        events.extend(tokens)
    if end != len(body):
        return None

    presses = [i for i, (action, _) in enumerate(events) if action in ("k", "literal")]
    if len(presses) != 1:
        return None
    press = presses[0]
    action, key = events[press]
    if action == "k" and key not in _MODERN_SHORTCUT_NAMED_KEYS:
        return None
    modifiers = [name for _, name in events[:press]]
    if len(set(modifiers)) != len(modifiers) or any(
        name not in _MODERN_SHORTCUT_MODIFIERS for name in modifiers
    ):
        return None
    if events[:press] != [("d", name) for name in modifiers] or events[press + 1:] != [
        ("u", name) for name in reversed(modifiers)
    ]:
        return None
    return key, ", ".join(_MODERN_SHORTCUT_MODIFIERS[name] for name in modifiers) or "None"


def _modern_string_argument(elem: etree._Element, name: str, modern: ModernTargetInfo, *, web: bool) -> Expr:
    """Recognize the Inline InArgument form without treating C# as a literal."""
    prop = _find_property_element(elem, name)
    if prop is None or not web:
        if prop is not None:
            modern.unsupported_options.append(f"{name} property element")
        return _attr_expr(elem, name)
    children = _direct_children(prop)
    if (
        _attr_or_none(elem, name) is None and not (prop.text or "").strip()
        and len(children) == 1 and _split_tag(children[0].tag)[1] == "InArgument"
    ):
        arg = children[0]
        nested = _direct_children(arg)
        if not nested or (
            len(nested) == 1 and _split_tag(nested[0].tag)[1] == "Literal"
            and not (arg.text or "").strip() and not _direct_children(nested[0])
        ):
            value = _in_argument_property_expr(elem, name)
            if value is not None:
                return value
    modern.unsupported_options.append(f"{name} property element")
    return None


def _parse_modern_keyboard_shortcuts(elem: etree._Element) -> SendHotkeyNode:
    """記録形式の単一操作だけを Classic の Key/KeyModifiers に写す。
    複数操作、未確認のキー表記や VB 式はキーとして解釈しない。
    ActivateBefore=False は現在のウィンドウへの送信になるため、ターゲット
    に送信する Classic の Activate=False には写さない。クリック・待機・
    入力方式の明示的な非既定オプションも推測せず TODO にする。
    """
    selector, modern = _parse_modern_target(elem, _MODERN_NSHORTCUTS_KNOWN_ATTRS)
    web = is_web_selector(selector)
    if web:
        modern.web_interaction_mode = _web_interaction_mode(elem)
    for name, expected in _MODERN_SHORTCUT_DEFAULTS.items():
        if web and name == "InteractionMode":
            continue
        raw = _attr(elem, name)
        if raw not in (None, expected):
            modern.unsupported_options.append(f"{name}={raw!r}")
        if _find_property_element(elem, name) is not None:
            modern.unsupported_options.append(f"{name} property element")
    if web:
        shortcut_arg = _modern_string_argument(elem, "Shortcuts", modern, web=True)
        if isinstance(shortcut_arg, VbExpr):
            raw_shortcut = f"[{shortcut_arg.text}]"
            if not raw_shortcut.startswith("[d(hk)]"):
                constant, _ = parse_vb_expr(shortcut_arg.text)
                raw_shortcut = constant.value if isinstance(constant, StringLiteral) else None
        else:
            raw_shortcut = shortcut_arg.value if isinstance(shortcut_arg, Literal) else None
        shortcut = _parse_modern_single_shortcut(raw_shortcut)
        if shortcut is None and "Shortcuts property element" not in modern.unsupported_options:
            modern.unsupported_options.append("Shortcuts format")
    else:
        shortcut = _parse_modern_single_shortcut(_attr(elem, "Shortcuts"))
        if shortcut is None or _find_property_element(elem, "Shortcuts") is not None:
            modern.unsupported_options.append("Shortcuts format")
            shortcut = None
    return SendHotkeyNode(
        selector=selector,
        display_name=_attr(elem, "DisplayName"),
        key=Literal(shortcut[0]) if shortcut is not None else None,
        key_modifiers=Literal(shortcut[1]) if shortcut is not None else None,
        activate=Literal("True") if _attr(elem, "ActivateBefore") == "True" else None,
        modern_target=modern,
    )


def _modern_argument_is_bound(elem: etree._Element, name: str) -> bool:
    """属性値、または空の InArgument/OutArgument 以外のプロパティを検出する。"""
    if _attr_or_none(elem, name) is not None:
        return True
    prop = _find_property_element(elem, name)
    if prop is None:
        return False
    return bool((prop.text or "").strip()) or any(
        _split_tag(child.tag)[1] not in {"InArgument", "OutArgument"}
        or _direct_children(child)
        or (child.text or "").strip()
        or any(not key.startswith("{") for key in child.attrib)
        for child in _direct_children(prop)
    )


def _parse_modern_select_item(elem: etree._Element) -> SelectItemNode:
    """実例の Item 属性は Classic と同じ。Items の一覧は設計時の候補。
    実行方式や UIElement 引数を伴う選択は汎用 select() で代用しない。
    """
    selector, modern = _parse_modern_target(elem, _MODERN_SELECT_KNOWN_ATTRS)
    modern.unsupported_options.extend(
        name for name in _MODERN_SELECT_GUARDED if _modern_argument_is_bound(elem, name)
    )
    return SelectItemNode(
        selector=selector,
        display_name=_attr(elem, "DisplayName"),
        item=_modern_string_argument(elem, "Item", modern, web=is_web_selector(selector)),
        modern_target=modern,
        **_modern_web_timings(elem, selector, modern),
    )


def _parse_modern_check_state(elem: etree._Element) -> ModernCheckStateNode:
    """省略時は出現待ち。WaitDisappear でも IfExists は待機成功側。
    False の分岐フラグは Studio が保存した空の Sequence も無効にする。
    非リテラルの待機時間と変数参照の出力は TODO に残す。
    """
    selector, modern = _parse_modern_target(elem, _MODERN_CHECK_KNOWN_ATTRS)
    modern.unsupported_options.extend(
        name for name in _MODERN_CHECK_GUARDED if _modern_argument_is_bound(elem, name)
    )
    mode = _attr(elem, "Mode")
    if mode not in (None, "WaitDisappear") or _find_property_element(elem, "Mode") is not None:
        modern.unsupported_options.append("Mode")

    target = _modern_target_anchor(elem)
    visibility = _attr(target, "Visibility") if target is not None else None
    supported_visibility = (None, "Interactive", "None") if is_web_selector(selector) else (None, "Interactive")
    if target is not None and (
        visibility not in supported_visibility
        or _find_property_element(target, "Visibility") is not None
    ):
        modern.unsupported_options.append("Visibility")

    timeout = _attr_expr(elem, "Timeout") or _in_argument_property_expr(elem, "Timeout")
    timeout_seconds = 5.0
    if isinstance(timeout, Literal) and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", timeout.value):
        timeout_seconds = float(timeout.value)
        if not math.isfinite(timeout_seconds):
            modern.unsupported_options.append("Timeout")
    elif timeout is not None or _modern_argument_is_bound(elem, "Timeout"):
        modern.unsupported_options.append("Timeout")

    for name in ("EnableIfExists", "EnableIfNotExists"):
        if _attr(elem, name) not in (None, "False") or _find_property_element(elem, name) is not None:
            modern.unsupported_options.append(name)

    return ModernCheckStateNode(
        selector=selector,
        display_name=_attr(elem, "DisplayName"),
        wait_for_disappearance=mode == "WaitDisappear",
        web_check_visibility=visibility != "None",
        timeout_seconds=timeout_seconds,
        then_body=_single_body(_find_property_element(elem, "IfExists"))
        if _attr(elem, "EnableIfExists") != "False" else [],
        else_body=_single_body(_find_property_element(elem, "IfNotExists"))
        if _attr(elem, "EnableIfNotExists") != "False" else [],
        modern_target=modern,
    )


_MODERN_CHECK_OPTIONS = (
    "AlterIfDisabled", "ContinueOnError", "DelayAfter", "DelayBefore", "InteractionMode",
    "InUiElement", "OutUiElement",
)
_MODERN_GET_ATTRIBUTE_OPTIONS = (
    "ContinueOnError", "DelayAfter", "DelayBefore", "InUiElement", "OutUiElement",
)
_MODERN_GO_TO_URL_OPTIONS = ("ContinueOnError", "DelayAfter", "DelayBefore", "InUiElement", "InScope")


def _parse_modern_check(elem: etree._Element) -> CheckNode:
    """Check/Uncheck は Classic と同じ状態設定。Toggle は単発の反転。
    Modern の秒単位の待機を Classic のミリ秒へ暗黙には渡さない。
    """
    selector, modern = _parse_modern_target(
        elem, frozenset({"DisplayName", "Action", *_MODERN_CHECK_OPTIONS})
    )
    action = _attr(elem, "Action")
    if action not in ("Check", "Uncheck", "Toggle") or _find_property_element(elem, "Action") is not None:
        modern.unsupported_options.append(f"Action={action!r}")
    modern.unsupported_options.extend(
        name for name in _MODERN_CHECK_OPTIONS if _modern_argument_is_bound(elem, name)
    )
    return CheckNode(
        selector=selector,
        display_name=_attr(elem, "DisplayName"),
        action=action,
        modern_target=modern,
        **_modern_web_timings(elem, selector, modern),
    )


def _parse_modern_get_attribute(elem: etree._Element) -> GetAttributeNode:
    """実例の Result/OutArgument と属性名を Classic と同じ IR に保持する。
    DOM・アクセシビリティ属性を UIA の近似値で置き換えると結果の値や型が
    変わりうるため、Classic と同じ変換境界を適用する。
    """
    selector, modern = _parse_modern_target(
        elem, frozenset({"DisplayName", "Attribute", "Result", *_MODERN_GET_ATTRIBUTE_OPTIONS})
    )
    modern.unsupported_options.extend(
        name for name in _MODERN_GET_ATTRIBUTE_OPTIONS if _modern_argument_is_bound(elem, name)
    )
    return GetAttributeNode(
        selector=selector,
        display_name=_attr(elem, "DisplayName"),
        attribute=_attr(elem, "Attribute"),
        result=_in_argument_property_expr(elem, "Result"),
        modern_target=modern,
        **_modern_web_timings(elem, selector, modern),
    )


def _unhandled_modern_activity(elem: etree._Element) -> UnknownActivityNode:
    return UnknownActivityNode(tag=elem.tag, display_name=_attr(elem, "DisplayName"), attrs=dict(elem.attrib))


def _parse_modern_get_attribute_generic(elem: etree._Element) -> Node:
    """知見299: Web の String 出力を既存の属性取得へ正規化する。"""
    node = _parse_modern_get_attribute(elem)
    if not is_web_selector(node.selector):
        return _unhandled_modern_activity(elem)
    type_argument = elem.get("{http://schemas.microsoft.com/winfx/2006/xaml}TypeArguments")
    if type_argument != "x:String":
        node.modern_target.unsupported_options.append(f"TypeArguments={type_argument!r}")
    if _modern_argument_is_bound(elem, "Timeout"):
        node.modern_target.unsupported_options.append("Timeout")
    node.result = _attr_expr(elem, "Result") or node.result
    if not isinstance(node.result, VbExpr) or not re.fullmatch(r"[A-Za-z_]\w*", node.result.text):
        node.modern_target.unsupported_options.append("Result needs a simple variable")
    return node


_XSI_TYPE = "{http://www.w3.org/2001/XMLSchema-instance}type"


def _extract_table_columns(metadata: str, settings: str) -> tuple[tuple[str, str], ...]:
    """知見299: 自動認識された単一表のテキスト列だけを受ける。"""
    try:
        documents = [
            etree.fromstring(value.encode(), parser=etree.XMLParser(resolve_entities=False, no_network=True))
            for value in (metadata, settings)
        ]
    except etree.XMLSyntaxError:
        return ()
    if any(doc.getroottree().docinfo.doctype for doc in documents):
        return ()
    extract, table = documents
    if (
        extract.tag != "extract-table"
        or dict(extract.attrib) != {"get_columns_name": "1", "get_empty_columns": "1", "columns_name_source": "Longest"}
        or table.tag != "Table" or dict(table.attrib) != {"Type": "Table"}
        or not len(extract) or len(extract) != len(table)
    ):
        return ()
    columns = []
    for index, (column, configured) in enumerate(zip(extract, table)):
        source = column.get("name")
        output = configured.get("Name")
        if (
            not source or not output or column.tag != "column" or len(column)
            or dict(column.attrib) != {"name": source, "attr": "text"}
            or configured.tag != "Column" or dict(configured.attrib) != {
                _XSI_TYPE: "DataColumn", "ReferenceName": source, "ReferenceIdx": str(index), "Name": output,
            }
            or len(configured) != 1 or configured[0].tag != "Format" or len(configured[0])
            or dict(configured[0].attrib) != {_XSI_TYPE: "TextColumnFormat"}
        ):
            return ()
        columns.append((source, output))
    if len({name for _, name in columns}) != len(columns):
        return ()
    return tuple(columns)


def _parse_modern_extract_data(elem: etree._Element) -> Node:
    guard = ("NextLink", "InUiElement", "OutUiElement", "DelayBetweenPages", "InteractionMode",
             "AppendResults", "ContinueOnError", "GenerateDataType", "Timeout")
    selector, modern = _parse_modern_target(elem, frozenset({
        "DisplayName", "DataTable", "ExtractMetadata", "ExtractDataSettings",
        "LimitExtractionTo", "MaximumResults", *guard,
    }))
    if not is_web_selector(selector):
        return _unhandled_modern_activity(elem)
    for name in guard:
        if not _modern_argument_is_bound(elem, name):
            continue
        if name in ("AppendResults", "ContinueOnError", "GenerateDataType") and (
            _attr(elem, name) == "False" and _find_property_element(elem, name) is None
        ):
            continue
        modern.unsupported_options.append(name)
    if (
        _attr(elem, "MaximumResults") != "0"
        or _attr(elem, "LimitExtractionTo") not in (None, "None", "Rows")
        or any(_find_property_element(elem, name) is not None for name in ("MaximumResults", "LimitExtractionTo"))
    ):
        modern.unsupported_options.append("extraction limit")
    output = _attr_expr(elem, "DataTable") or _in_argument_property_expr(elem, "DataTable")
    if not isinstance(output, VbExpr) or not re.fullmatch(r"[A-Za-z_]\w*", output.text):
        modern.unsupported_options.append("DataTable needs a simple variable")
    columns = _extract_table_columns(_attr(elem, "ExtractMetadata") or "", _attr(elem, "ExtractDataSettings") or "")
    if not columns:
        modern.unsupported_options.append("ExtractMetadata/ExtractDataSettings")
    return ModernExtractTableNode(
        selector=selector, output=output, columns=columns, display_name=_attr(elem, "DisplayName"),
        modern_target=modern, **_modern_web_timings(elem, selector, modern),
    )


def _parse_modern_go_to_url(elem: etree._Element) -> NavigateToNode:
    """実例では Target がなく、URL はカードのブラウザーへ渡される。
    W1 の生成コードはスコープまたは現在のページに遷移を指示する。
    未確認の追加オプションは TODO にする。
    """
    selector, modern = _parse_modern_target(
        elem, frozenset({"DisplayName", "Url", *_MODERN_GO_TO_URL_OPTIONS})
    )
    modern.unsupported_options.extend(
        name for name in _MODERN_GO_TO_URL_OPTIONS if _modern_argument_is_bound(elem, name)
    )
    url = _modern_string_argument(
        elem, "Url", modern,
        web=is_web_selector(selector) or _find_property_element(elem, "Target") is None,
    )
    return NavigateToNode(display_name=_attr(elem, "DisplayName"), url=url, modern_target=modern)


_MODERN_MOUSE_SCROLL_GUARDED = (
    "KeyModifiers", "SearchedElement", "ScrollType", "ScrollContainer",
    "InUiElement", "OutUiElement", "InScope", "ContinueOnError", "DelayBefore", "DelayAfter",
)
_MODERN_SET_TEXT_GUARDED = (
    "InUiElement", "OutUiElement", "ContinueOnError", "DelayBefore", "DelayAfter",
    "AlterIfDisabled", "InteractionMode",
)


def _modern_web_scroll_target(
    elem: etree._Element, main_selector: str | None, main_target: ModernTargetInfo,
) -> tuple[str, ModernTargetInfo] | None:
    prop = _find_property_element(elem, "SearchedElement")
    if prop is None or _attr_or_none(elem, "SearchedElement") is not None:
        return None
    children = _direct_children(prop)
    if len(children) != 1 or children[0].tag != f"{{{UIX_NS}}}SearchedElement":
        return None
    searched = children[0]
    if any(_modern_argument_is_bound(searched, name) for name in ("Timeout", "InUiElement", "OutUiElement")):
        return None
    supported_properties = {"Target", "Timeout", "InUiElement", "OutUiElement"}
    if _modern_unknown_attrs(searched, frozenset(supported_properties)) or any(
        _split_tag(child.tag)[1].removeprefix("SearchedElement.") not in supported_properties
        for child in _direct_children(searched)
    ):
        return None
    selector, modern = _parse_modern_target(searched, frozenset())
    if not is_web_selector(selector):
        return None
    if _find_property_element(elem, "Target") is not None and (
        main_selector != selector or main_target.web_selector_variables != modern.web_selector_variables
        or main_target.web_selector_concat != modern.web_selector_concat
        or main_target.web_selector_format != modern.web_selector_format
    ):
        return None
    return selector, modern


def _parse_modern_mouse_scroll(elem: etree._Element) -> ModernMouseScrollNode:
    """Web の検索対象へのスクロールと、既存の固定距離操作を区別する。"""
    selector, modern = _parse_modern_target(elem, frozenset({
        "DisplayName", "Direction", "MovementUnits", "InteractionMode", *_MODERN_MOUSE_SCROLL_GUARDED,
    }))
    searched = _modern_web_scroll_target(elem, selector, modern)
    searched_target = None
    if searched is not None:
        selector, searched_target = searched
    modern.unsupported_options.extend(
        name for name in _MODERN_MOUSE_SCROLL_GUARDED
        if (name != "SearchedElement" or searched is None) and _modern_argument_is_bound(elem, name)
    )
    if _attr(elem, "InteractionMode") != "HardwareEvents" or _find_property_element(elem, "InteractionMode") is not None:
        modern.unsupported_options.append("InteractionMode (requires HardwareEvents)")
    for name in ("Direction", "MovementUnits"):
        if _find_property_element(elem, name) is not None:
            modern.unsupported_options.append(f"{name} property element")
    return ModernMouseScrollNode(
        selector=selector, display_name=_attr(elem, "DisplayName"),
        direction=_attr(elem, "Direction"), movement_units=_attr_expr(elem, "MovementUnits"),
        modern_target=modern, searched_target=searched_target,
    )


def _parse_modern_set_text(elem: etree._Element) -> ModernSetTextNode:
    """テキスト属性のリテラル・VB 式を保持する。実例の CSharpValue は
    式バックエンドの対象外であり、空文字として実行しない。
    """
    selector, modern = _parse_modern_target(elem, frozenset({
        "DisplayName", "Text", *_MODERN_SET_TEXT_GUARDED,
    }))
    modern.unsupported_options.extend(
        name for name in _MODERN_SET_TEXT_GUARDED if _modern_argument_is_bound(elem, name)
    )
    return ModernSetTextNode(
        selector=selector, display_name=_attr(elem, "DisplayName"), text=_modern_string_argument(elem, "Text", modern, web=is_web_selector(selector)),
        modern_target=modern,
    )


@functools.lru_cache(maxsize=256)  # 1 つの活動で何度も同じ式を解析しないように
def _is_classic_web_selector(selector: str | None) -> bool:
    """Classic の Selector が Web セレクタか。VB 式の動的セレクタ(String.Format・連結)も含める。

    コード生成は同じ形の式を Modern と同じく値を差し込んで変換する(知見322)。"""
    if is_web_selector(selector):
        return True
    if not selector or not selector.startswith("[") or not selector.endswith("]"):
        return False
    return web_selector_template("", selector[1:-1]) is not None


def _parse_click(elem: etree._Element) -> ClickNode:
    selector = _target_selector(elem)
    cursor_position = None
    cursor_offset_x = None
    cursor_offset_y = None
    cursor_position_prop = _find_property_element(elem, "CursorPosition")
    if cursor_position_prop is not None:
        for child in _direct_children(cursor_position_prop):
            _, local = _split_tag(child.tag)
            if local == "CursorPosition":
                cursor_position = _attr(child, "Position")
                cursor_offset_x = _cursor_offset(child, "OffsetX")
                cursor_offset_y = _cursor_offset(child, "OffsetY")
    simulate = _is_classic_web_selector(selector) and _attr_or_none(elem, "SimulateClick") == "True"
    web_options = [
        name for name in ("SimulateClick", "SendWindowMessages", "ContinueOnError", "AlterIfDisabled")
        if _is_classic_web_selector(selector) and _attr_or_none(elem, name) not in (None, "False")
        and not (simulate and name == "SimulateClick")
    ]
    return ClickNode(
        selector=selector,
        web_unsupported_options=web_options,
        web_simulate_click=simulate,
        display_name=_attr(elem, "DisplayName"),
        click_type=_attr(elem, "ClickType"),
        mouse_button=_attr(elem, "MouseButton"),
        key_modifiers=_attr(elem, "KeyModifiers"),
        cursor_position=cursor_position,
        cursor_offset_x=cursor_offset_x,
        cursor_offset_y=cursor_offset_y,
        delay_before=_attr_expr(elem, "DelayBefore"),
        delay_ms=_attr_expr(elem, "DelayMS"),
        timeout_ms=_target_timeout(elem) if _is_classic_web_selector(selector) else None,
        delay_after=_attr_expr(elem, "DelayAfter") if _is_classic_web_selector(selector) else None,
    )


def _parse_hover(elem: etree._Element) -> HoverNode:
    selector = _target_selector(elem)
    cursor_position = None
    cursor_offset_x = None
    cursor_offset_y = None
    cursor_position_prop = _find_property_element(elem, "CursorPosition")
    if cursor_position_prop is not None:
        for child in _direct_children(cursor_position_prop):
            _, local = _split_tag(child.tag)
            if local == "CursorPosition":
                cursor_position = _attr(child, "Position")
                cursor_offset_x = _cursor_offset(child, "OffsetX")
                cursor_offset_y = _cursor_offset(child, "OffsetY")
    return HoverNode(
        selector=selector,
        display_name=_attr(elem, "DisplayName"),
        cursor_position=cursor_position,
        cursor_offset_x=cursor_offset_x,
        cursor_offset_y=cursor_offset_y,
        delay_before=_attr_expr(elem, "DelayBefore"),
        delay_ms=_attr_expr(elem, "DelayMS"),
        send_window_messages=_attr_expr(elem, "SendWindowMessages"),
        simulate_hover=_attr_expr(elem, "SimulateHover"),
        timeout_ms=_target_timeout(elem) if _is_classic_web_selector(selector) else None,
    )


def _parse_activate(elem: etree._Element) -> ActivateNode:
    selector = _target_selector(elem)
    return ActivateNode(
        selector=selector,
        display_name=_attr(elem, "DisplayName"),
        delay_before=_attr_expr(elem, "DelayBefore"),
        delay_ms=_attr_expr(elem, "DelayMS"),
        continue_on_error=_attr_expr(elem, "ContinueOnError"),
    )


def _parse_check(elem: etree._Element) -> CheckNode:
    selector = _target_selector(elem)
    return CheckNode(
        selector=selector,
        display_name=_attr(elem, "DisplayName"),
        action=_attr(elem, "Action"),
        delay_before=_attr_expr(elem, "DelayBefore"),
        delay_after=_attr_expr(elem, "DelayAfter"),
        continue_on_error=_attr_expr(elem, "ContinueOnError"),
        timeout_ms=_target_timeout(elem) if _is_classic_web_selector(selector) else None,
    )


def _parse_highlight(elem: etree._Element) -> HighlightNode:
    return HighlightNode(
        selector=_target_selector(elem),
        display_name=_attr(elem, "DisplayName"),
        color=_attr(elem, "Color"),
        highlight_time=_attr_expr(elem, "HighlightTime"),
    )


def _parse_close_application(elem: etree._Element) -> CloseApplicationNode:
    return CloseApplicationNode(
        selector=_target_selector(elem),
        display_name=_attr(elem, "DisplayName"),
        continue_on_error=_attr_expr(elem, "ContinueOnError"),
    )


def _parse_close_window(elem: etree._Element) -> CloseWindowNode:
    selector = _attr(elem, "Selector")
    if selector == "{x:Null}":
        selector = None
    return CloseWindowNode(
        selector=selector,
        use_window=_attr_expr(elem, "UseWindow"),
        display_name=_attr(elem, "DisplayName"),
        continue_on_error=_attr_expr(elem, "ContinueOnError"),
    )


def _parse_window_state(elem: etree._Element, method: str) -> WindowStateNode:
    return WindowStateNode(
        method=method,
        window=_attr_expr(elem, "Window"),
        display_name=_attr(elem, "DisplayName"),
        continue_on_error=_attr_expr(elem, "ContinueOnError"),
    )


def _parse_maximize_window(elem: etree._Element) -> WindowStateNode:
    return _parse_window_state(elem, "maximize")


def _parse_minimize_window(elem: etree._Element) -> WindowStateNode:
    return _parse_window_state(elem, "minimize")


def _parse_restore_window(elem: etree._Element) -> WindowStateNode:
    return _parse_window_state(elem, "restore")


def _parse_generate_data_table(elem: etree._Element) -> GenerateDataTableNode:
    data_table = _attr_expr(elem, "DataTable") or _in_argument_property_expr(
        elem, "DataTable"
    )
    return GenerateDataTableNode(
        display_name=_attr(elem, "DisplayName"),
        input=_attr_expr(elem, "Input"),
        data_table=data_table,
        column_separators=_attr_expr(elem, "ColumnSeparators"),
        new_line_separator=_attr_expr(elem, "NewLineSeparator"),
        use_column_header=_attr(elem, "UseColumnHeader"),
        csv_parsing=_attr(elem, "CSVParsing"),
        auto_detect_types=_attr(elem, "AutoDetectTypes"),
        positions=_attr_expr(elem, "Positions"),
        column_sizes=_attr_expr(elem, "ColumnSizes"),
    )


def _parse_get_attribute(elem: etree._Element) -> GetAttributeNode:
    selector = _target_selector(elem)
    return GetAttributeNode(
        selector=selector,
        display_name=_attr(elem, "DisplayName"),
        attribute=_attr(elem, "Attribute"),
        result=_in_argument_property_expr(elem, "Result"),
        continue_on_error=_attr_expr(elem, "ContinueOnError"),
        timeout_ms=_target_timeout(elem) if _is_classic_web_selector(selector) else None,
    )


def _parse_get_password(elem: etree._Element) -> GetPasswordNode:
    result = _attr_expr(elem, "Result") or _in_argument_property_expr(elem, "Result")
    return GetPasswordNode(
        display_name=_attr(elem, "DisplayName"),
        result=result,
        protected_password=_attr(elem, "ProtectedPassword"),
    )


def _parse_load_image(elem: etree._Element) -> LoadImageNode:
    return LoadImageNode(
        file_name=_attr_expr(elem, "FileName"),
        image=_attr_expr(elem, "Image"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_lookup_data_table(elem: etree._Element) -> LookupDataTableNode:
    cell_value = _attr_expr(elem, "CellValue") or _in_argument_property_expr(
        elem, "CellValue"
    )
    row_index = _attr_expr(elem, "RowIndex") or _in_argument_property_expr(
        elem, "RowIndex"
    )
    return LookupDataTableNode(
        display_name=_attr(elem, "DisplayName"),
        data_table=_attr_expr(elem, "DataTable"),
        lookup_column_name=_attr_expr(elem, "LookupColumnName"),
        lookup_column_index=_attr_expr(elem, "LookupColumnIndex"),
        lookup_data_column=_attr_expr(elem, "LookupDataColumn"),
        lookup_value=_attr_expr(elem, "LookupValue"),
        target_column_name=_attr_expr(elem, "TargetColumnName"),
        target_column_index=_attr_expr(elem, "TargetColumnIndex"),
        target_data_column=_attr_expr(elem, "TargetDataColumn"),
        cell_value=cell_value,
        row_index=row_index,
    )


def _parse_sort_data_table(elem: etree._Element) -> SortDataTableNode:
    data_table = _attr_expr(elem, "DataTable") or _in_argument_property_expr(
        elem, "DataTable"
    )
    output_data_table = _attr_expr(elem, "OutputDataTable") or _in_argument_property_expr(
        elem, "OutputDataTable"
    )
    column_name = _attr_expr(elem, "ColumnName") or _in_argument_property_expr(
        elem, "ColumnName"
    )
    return SortDataTableNode(
        display_name=_attr(elem, "DisplayName"),
        data_table=data_table,
        output_data_table=output_data_table,
        column_name=column_name,
        column_index=_attr_expr(elem, "ColumnIndex"),
        data_column=_attr_expr(elem, "DataColumn"),
        sort_order=_attr(elem, "SortOrder") or _attr(elem, "Order"),
    )


def _in_argument_type_arguments(elem: etree._Element, prop_name: str) -> str | None:
    """`<X.PropName><InArgument x:TypeArguments="...">...</InArgument>
    </X.PropName>`の`x:TypeArguments`属性を取り出す(知見207、
    `FilterOperationArgument.Column`が列名(`x:String`)か列インデックス
    (`x:Int32`)かを判別するために必要——`_in_argument_property_expr`は
    値のみ返すため別ヘルパーとして分離)。"""
    prop_elem = _find_property_element(elem, prop_name)
    if prop_elem is None:
        return None
    children = _direct_children(prop_elem)
    if not children:
        return None
    return _attr(children[0], "TypeArguments", X_NS) or _attr(children[0], "TypeArguments")


def _parse_filter_operation_argument(elem: etree._Element) -> FilterOperationArgument:
    return FilterOperationArgument(
        boolean_operator=_attr(elem, "BooleanOperator"),
        operator=_attr(elem, "Operator"),
        column=_in_argument_property_expr(elem, "Column"),
        column_type=_in_argument_type_arguments(elem, "Column"),
        operand=_attr_expr(elem, "Operand") or _in_argument_property_expr(elem, "Operand"),
    )


def _parse_filter_data_table_select_columns(elem: etree._Element) -> list[Expr]:
    """知見207: `<ui:FilterDataTable.SelectColumns><scg:List ...>`配下。
    実機で「未選択」を意味する単一の`<x:Null/>`要素(空リストの代わりの
    シリアライズ形)を確認したため、これは結果から除外する(実際の列名
    要素のみ収集する)。知見218で`_parse_property_element_list()`へ
    一般化、本関数はそれに委譲する薄いラッパー。"""
    return _parse_property_element_list(elem, "SelectColumns")


def _parse_filter_data_table(elem: etree._Element) -> FilterDataTableNode:
    filters: list[FilterOperationArgument] = []
    filters_elem = _find_property_element(elem, "Filters")
    if filters_elem is not None:
        for list_elem in _direct_children(filters_elem):
            for op_elem in _direct_children(list_elem):
                filters.append(_parse_filter_operation_argument(op_elem))
    return FilterDataTableNode(
        display_name=_attr(elem, "DisplayName"),
        data_table=_attr_expr(elem, "DataTable")
        or _in_argument_property_expr(elem, "DataTable"),
        output_data_table=_attr_expr(elem, "OutputDataTable")
        or _in_argument_property_expr(elem, "OutputDataTable"),
        filter_rows_mode=_attr(elem, "FilterRowsMode"),
        select_columns_mode=_attr(elem, "SelectColumnsMode"),
        filters=filters,
        select_columns=_parse_filter_data_table_select_columns(elem),
    )


def _parse_join_operation_argument(elem: etree._Element) -> JoinOperationArgument:
    return JoinOperationArgument(
        boolean_operator=_attr(elem, "BooleanOperator"),
        operator=_attr(elem, "Operator"),
        column1=_in_argument_property_expr(elem, "Column1"),
        column1_type=_in_argument_type_arguments(elem, "Column1"),
        column2=_in_argument_property_expr(elem, "Column2"),
        column2_type=_in_argument_type_arguments(elem, "Column2"),
    )


def _parse_join_data_tables(elem: etree._Element) -> JoinDataTablesNode:
    arguments: list[JoinOperationArgument] = []
    args_elem = _find_property_element(elem, "Arguments")
    if args_elem is not None:
        for list_elem in _direct_children(args_elem):
            for arg_elem in _direct_children(list_elem):
                arguments.append(_parse_join_operation_argument(arg_elem))
    return JoinDataTablesNode(
        display_name=_attr(elem, "DisplayName"),
        data_table1=_attr_expr(elem, "DataTable1")
        or _in_argument_property_expr(elem, "DataTable1"),
        data_table2=_attr_expr(elem, "DataTable2")
        or _in_argument_property_expr(elem, "DataTable2"),
        output_data_table=_attr_expr(elem, "OutputDataTable")
        or _in_argument_property_expr(elem, "OutputDataTable"),
        join_type=_attr(elem, "JoinType"),
        arguments=arguments,
    )


def _parse_remove_duplicate_rows(elem: etree._Element) -> RemoveDuplicateRowsNode:
    return RemoveDuplicateRowsNode(
        display_name=_attr(elem, "DisplayName"),
        data_table=_attr_expr(elem, "DataTable")
        or _in_argument_property_expr(elem, "DataTable"),
        output_data_table=_attr_expr(elem, "OutputDataTable")
        or _in_argument_property_expr(elem, "OutputDataTable"),
    )


def _parse_save_image(elem: etree._Element) -> SaveImageNode:
    return SaveImageNode(
        file_name=_attr_expr(elem, "FileName"),
        image=_attr_expr(elem, "Image"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_take_screenshot(elem: etree._Element) -> TakeScreenshotNode:
    return TakeScreenshotNode(
        selector=_target_selector(elem),
        wait_before=_attr_expr(elem, "WaitBefore"),
        screenshot=_attr_expr(elem, "Screenshot"),
        display_name=_attr(elem, "DisplayName"),
    )


def _attr_or_none(elem: etree._Element, name: str) -> str | None:
    """フラット文字列属性を取得し、知見13の規約(`{x:Null}`→`None`)を
    適用する——`_attr_expr`(`Expr`へ変換)とは違い、プレーンな
    `str | None`のまま欲しい場合に使う(知見172と同種のバグを避ける)。"""
    value = _attr(elem, name)
    if value == "{x:Null}":
        return None
    return value


def _parse_get_ocr_text(elem: etree._Element) -> GetOcrTextNode:
    engine_tag: str | None = None
    language: Expr = None
    scale: str | None = None
    profile: str | None = None
    allowed_characters: Expr = None
    denied_characters: Expr = None
    invert: str | None = None
    compute_skew_angle: str | None = None
    extract_words: str | None = None
    filter_region: Expr = None
    engine_prop = _find_property_element(elem, "OCREngine")
    if engine_prop is not None:
        func_children = _activity_children(engine_prop)
        if func_children:
            engine_children = _activity_children(func_children[0])
            if engine_children:
                engine_elem = engine_children[0]
                _, engine_tag = _split_tag(engine_elem.tag)
                language = _attr_expr(engine_elem, "Language")
                scale = _attr_or_none(engine_elem, "Scale")
                profile = _attr_or_none(engine_elem, "Profile")
                allowed_characters = _attr_expr(engine_elem, "AllowedCharacters")
                denied_characters = _attr_expr(engine_elem, "DeniedCharacters")
                invert = _attr_or_none(engine_elem, "Invert")
                compute_skew_angle = _attr_or_none(engine_elem, "ComputeSkewAngle")
                extract_words = _attr_or_none(engine_elem, "ExtractWords")
                filter_region = _attr_expr(engine_elem, "FilterRegion")
    return GetOcrTextNode(
        selector=_target_selector(elem),
        engine_tag=engine_tag,
        language=language,
        scale=scale,
        profile=profile,
        allowed_characters=allowed_characters,
        denied_characters=denied_characters,
        invert=invert,
        compute_skew_angle=compute_skew_angle,
        extract_words=extract_words,
        filter_region=filter_region,
        text=_in_argument_property_expr(elem, "Text"),
        words_info=_attr_expr(elem, "WordsInfo"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_read_pdf_with_ocr(elem: etree._Element) -> ReadPDFWithOCRNode:
    engine_tag: str | None = None
    language: Expr = None
    scale: str | None = None
    profile: str | None = None
    allowed_characters: Expr = None
    denied_characters: Expr = None
    invert: str | None = None
    compute_skew_angle: str | None = None
    extract_words: str | None = None
    filter_region: Expr = None
    engine_prop = _find_property_element(elem, "OCREngine")
    if engine_prop is not None:
        func_children = _activity_children(engine_prop)
        if func_children:
            engine_children = _activity_children(func_children[0])
            if engine_children:
                engine_elem = engine_children[0]
                _, engine_tag = _split_tag(engine_elem.tag)
                language = _attr_expr(engine_elem, "Language")
                scale = _attr_or_none(engine_elem, "Scale")
                profile = _attr_or_none(engine_elem, "Profile")
                allowed_characters = _attr_expr(engine_elem, "AllowedCharacters")
                denied_characters = _attr_expr(engine_elem, "DeniedCharacters")
                invert = _attr_or_none(engine_elem, "Invert")
                compute_skew_angle = _attr_or_none(engine_elem, "ComputeSkewAngle")
                extract_words = _attr_or_none(engine_elem, "ExtractWords")
                filter_region = _attr_expr(engine_elem, "FilterRegion")
    return ReadPDFWithOCRNode(
        file_name=_attr_expr(elem, "FileName"),
        range=_attr_expr(elem, "Range"),
        text=_attr_expr(elem, "Text") or _in_argument_property_expr(elem, "Text"),
        image_dpi=_attr_expr(elem, "ImageDpi"),
        engine_tag=engine_tag,
        language=language,
        scale=scale,
        profile=profile,
        allowed_characters=allowed_characters,
        denied_characters=denied_characters,
        invert=invert,
        compute_skew_angle=compute_skew_angle,
        extract_words=extract_words,
        filter_region=filter_region,
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_add_data_row(elem: etree._Element) -> AddDataRowNode:
    return AddDataRowNode(
        array_row=_attr_expr(elem, "ArrayRow"),
        data_row=_attr_expr(elem, "DataRow"),
        data_table=_attr_expr(elem, "DataTable"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_remove_data_row(elem: etree._Element) -> RemoveDataRowNode:
    return RemoveDataRowNode(
        data_table=_attr_expr(elem, "DataTable"),
        row=_attr_expr(elem, "Row"),
        row_index=_attr_expr(elem, "RowIndex"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_get_row_item(elem: etree._Element) -> GetRowItemNode:
    row = _attr_expr(elem, "Row") or _in_argument_property_expr(elem, "Row")
    value = _attr_expr(elem, "Value") or _in_argument_property_expr(elem, "Value")
    return GetRowItemNode(
        row=row,
        column=_attr_expr(elem, "Column"),
        column_index=_attr_expr(elem, "ColumnIndex"),
        column_name=_attr_expr(elem, "ColumnName"),
        value=value,
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_update_row_item(elem: etree._Element) -> UpdateRowItemNode:
    row = _attr_expr(elem, "Row") or _in_argument_property_expr(elem, "Row")
    value = _attr_expr(elem, "Value") or _in_argument_property_expr(elem, "Value")
    return UpdateRowItemNode(
        row=row,
        column=_attr_expr(elem, "Column"),
        column_index=_attr_expr(elem, "ColumnIndex"),
        column_name=_attr_expr(elem, "ColumnName"),
        value=value,
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_clear_data_table(elem: etree._Element) -> ClearDataTableNode:
    return ClearDataTableNode(
        data_table=_attr_expr(elem, "DataTable"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_output_data_table(elem: etree._Element) -> OutputDataTableNode:
    text = _attr_expr(elem, "Text") or _in_argument_property_expr(elem, "Text")
    return OutputDataTableNode(
        data_table=_attr_expr(elem, "DataTable"),
        text=text,
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_add_data_column(elem: etree._Element) -> AddDataColumnNode:
    return AddDataColumnNode(
        display_name=_attr(elem, "DisplayName"),
        data_table=_attr_expr(elem, "DataTable"),
        column_name=_attr_expr(elem, "ColumnName"),
        column=_attr_expr(elem, "Column"),
        default_value=_attr_expr(elem, "DefaultValue"),
        allow_db_null=_attr_or_none(elem, "AllowDBNull"),
        auto_increment=_attr_or_none(elem, "AutoIncrement"),
        unique=_attr_or_none(elem, "Unique"),
    )


def _parse_remove_data_column(elem: etree._Element) -> RemoveDataColumnNode:
    return RemoveDataColumnNode(
        display_name=_attr(elem, "DisplayName"),
        data_table=_attr_expr(elem, "DataTable"),
        column_name=_attr_expr(elem, "ColumnName"),
        column=_attr_expr(elem, "Column"),
        column_index=_attr_expr(elem, "ColumnIndex"),
    )


def _parse_read_csv_file(elem: etree._Element) -> ReadCsvFileNode:
    return ReadCsvFileNode(
        file_path=_attr_expr(elem, "FilePath"),
        data_table=_attr_expr(elem, "DataTable"),
        path_resource=_attr_expr(elem, "PathResource"),
        delimitator=_attr_or_none(elem, "Delimitator"),
        encoding=_attr_expr(elem, "Encoding"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_read_pdf_text(elem: etree._Element) -> ReadPdfTextNode:
    text = _attr_expr(elem, "Text") or _in_argument_property_expr(elem, "Text")
    return ReadPdfTextNode(
        display_name=_attr(elem, "DisplayName"),
        file_name=_attr_expr(elem, "FileName"),
        text=text,
        range=_attr_expr(elem, "Range"),
        preserve_formatting=_attr_expr(elem, "PreserveFormatting"),
    )


def _parse_get_pdf_page_count(elem: etree._Element) -> GetPdfPageCountNode:
    file_name = _attr_expr(elem, "FileName") or _in_argument_property_expr(
        elem, "FileName"
    )
    page_count = _attr_expr(elem, "PageCount") or _in_argument_property_expr(
        elem, "PageCount"
    )
    return GetPdfPageCountNode(
        display_name=_attr(elem, "DisplayName"),
        file_name=file_name,
        page_count=page_count,
    )


def _parse_extract_pdf_page_range(elem: etree._Element) -> ExtractPdfPageRangeNode:
    return ExtractPdfPageRangeNode(
        display_name=_attr(elem, "DisplayName"),
        file_name=_attr_expr(elem, "FileName"),
        output_file_name=_attr_expr(elem, "OutputFileName"),
        range=_attr_expr(elem, "Range"),
    )


def _parse_join_pdf(elem: etree._Element) -> JoinPdfNode:
    return JoinPdfNode(
        display_name=_attr(elem, "DisplayName"),
        file_list=_attr_expr(elem, "FileList"),
        output_file_name=_attr_expr(elem, "OutputFileName"),
    )


def _parse_export_pdf_page_as_image(elem: etree._Element) -> ExportPdfPageAsImageNode:
    return ExportPdfPageAsImageNode(
        display_name=_attr(elem, "DisplayName"),
        file_name=_attr_expr(elem, "FileName") or _in_argument_property_expr(
            elem, "FileName"
        ),
        output_file_name=_attr_expr(elem, "OutputFileName")
        or _in_argument_property_expr(elem, "OutputFileName"),
        page_number=_attr_expr(elem, "PageNumber")
        or _in_argument_property_expr(elem, "PageNumber"),
        image_dpi=_attr(elem, "ImageDpi"),
    )


def _parse_extract_images_from_pdf(elem: etree._Element) -> ExtractImagesFromPdfNode:
    return ExtractImagesFromPdfNode(
        display_name=_attr(elem, "DisplayName"),
        file_name=_attr_expr(elem, "FileName") or _in_argument_property_expr(
            elem, "FileName"
        ),
        output_folder_name=_attr_expr(elem, "OutputFolderName")
        or _in_argument_property_expr(elem, "OutputFolderName"),
        image_extension=_attr_expr(elem, "ImageExtension")
        or _in_argument_property_expr(elem, "ImageExtension"),
    )


def _parse_manage_pdf_password(elem: etree._Element) -> ManagePdfPasswordNode:
    return ManagePdfPasswordNode(
        display_name=_attr(elem, "DisplayName"),
        file_name=_attr_expr(elem, "FileName"),
        output_file_name=_attr_expr(elem, "OutputFileName"),
        new_user_password=_attr_expr(elem, "NewUserPassword"),
        new_owner_password=_attr_expr(elem, "NewOwnerPassword"),
        old_user_password=_attr_expr(elem, "OldUserPassword"),
        old_owner_password=_attr_expr(elem, "OldOwnerPassword"),
    )


def _parse_write_csv_file(elem: etree._Element) -> WriteCsvFileNode:
    return WriteCsvFileNode(
        file_path=_attr_expr(elem, "FilePath"),
        data_table=_attr_expr(elem, "DataTable"),
        add_headers=_attr_or_none(elem, "AddHeaders"),
        delimitator=_attr_or_none(elem, "Delimitator"),
        should_quote=_attr_or_none(elem, "ShouldQuote"),
        encoding=_attr_expr(elem, "Encoding"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_append_csv_file(elem: etree._Element) -> AppendCsvFileNode:
    return AppendCsvFileNode(
        file_path=_attr_expr(elem, "FilePath"),
        data_table=_attr_expr(elem, "DataTable"),
        delimitator=_attr_or_none(elem, "Delimitator"),
        encoding=_attr_expr(elem, "Encoding"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_deserialize_xml(elem: etree._Element) -> DeserializeXmlNode:
    return DeserializeXmlNode(
        display_name=_attr(elem, "DisplayName"),
        xml_string=_attr_expr(elem, "XMLString")
        or _in_argument_property_expr(elem, "XMLString"),
        xml_document=_attr_expr(elem, "XMLDocument")
        or _in_argument_property_expr(elem, "XMLDocument"),
    )


def _parse_execute_xpath(elem: etree._Element) -> ExecuteXPathNode:
    return ExecuteXPathNode(
        display_name=_attr(elem, "DisplayName"),
        existing_xml=_attr_expr(elem, "ExistingXML")
        or _in_argument_property_expr(elem, "ExistingXML"),
        xml_string=_attr_expr(elem, "XMLString")
        or _in_argument_property_expr(elem, "XMLString"),
        xpath_expression=_attr_expr(elem, "XPathExpression")
        or _in_argument_property_expr(elem, "XPathExpression"),
        result=_attr_expr(elem, "Result")
        or _in_argument_property_expr(elem, "Result"),
    )


def _parse_get_xml_node_attributes(elem: etree._Element) -> GetXMLNodeAttributesNode:
    return GetXMLNodeAttributesNode(
        display_name=_attr(elem, "DisplayName"),
        attributes=_attr_expr(elem, "Attributes")
        or _in_argument_property_expr(elem, "Attributes"),
        existing_xml_node=_attr_expr(elem, "ExistingXMLNode")
        or _in_argument_property_expr(elem, "ExistingXMLNode"),
    )


def _dict_property_has_entries(elem: etree._Element, prop_name: str) -> bool:
    """`<X.PropName><scg:Dictionary .../></X.PropName>`形のプロパティ
    (`InvokePowerShell.Parameters`等)が空でない(子要素を1つ以上持つ)
    かどうかを判定する。"""
    prop_elem = _find_property_element(elem, prop_name)
    if prop_elem is None:
        return False
    children = _direct_children(prop_elem)
    if not children:
        return False
    dict_children = _direct_children(children[0])
    return len(dict_children) > 0


def _parse_invoke_powershell(elem: etree._Element) -> InvokePowerShellNode:
    input_ = _attr_expr(elem, "Input") or _in_argument_property_expr(elem, "Input")
    errors = _attr_expr(elem, "Errors") or _in_argument_property_expr(elem, "Errors")
    pipeline_output = _attr_expr(elem, "PipelineOutput") or _in_argument_property_expr(
        elem, "PipelineOutput"
    )
    return InvokePowerShellNode(
        command_text=_attr_expr(elem, "CommandText"),
        is_script=_attr_or_none(elem, "IsScript"),
        powershell_process=_attr_or_none(elem, "PowerShellProcess"),
        continue_on_error=_attr_expr(elem, "ContinueOnError"),
        has_parameters=_dict_property_has_entries(elem, "Parameters"),
        has_powershell_variables=_dict_property_has_entries(elem, "PowerShellVariables"),
        input=input_,
        errors=errors,
        pipeline_output=pipeline_output,
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_invoke_vbscript(elem: etree._Element) -> InvokeVBScriptNode:
    return InvokeVBScriptNode(
        file_name=_attr_expr(elem, "FileName"),
        arguments=_parse_property_element_list(elem, "Arguments"),
        result=_attr_expr(elem, "Result") or _in_argument_property_expr(elem, "Result"),
        wait_for_output=_attr_or_none(elem, "WaitForOutput"),
        run_in_batch_mode=_attr_or_none(elem, "RunInBatchMode"),
        unicode_support=_attr_or_none(elem, "UnicodeSupport"),
        kill_on_timeout=_attr_or_none(elem, "KillOnTimeout"),
        timeout_ms=_attr_expr(elem, "TimeoutMS"),
        display_name=_attr(elem, "DisplayName"),
    )


def _activity_func_has_body(func_elem: etree._Element) -> bool:
    """`<X.Condition><ActivityFunc ...>...</ActivityFunc></X.Condition>`
    形の`ActivityFunc`が実際の活動本体を持つかどうかを判定する
    (`Argument`等のプロパティ要素は無視し、実際の子活動のみを見る)。"""
    return len(_activity_children(func_elem)) > 0


def _parse_retry_scope(elem: etree._Element) -> RetryScopeNode:
    body_elem = _find_property_element(elem, "ActivityBody")
    action = _find_activity_action(body_elem) if body_elem is not None else None
    body = _unwrap_body_sequence(action) if action is not None else []
    condition_has_body = False
    condition_elem = _find_property_element(elem, "Condition")
    if condition_elem is not None:
        func_children = _activity_children(condition_elem)
        if func_children:
            condition_has_body = _activity_func_has_body(func_children[0])
    return RetryScopeNode(
        body=body,
        number_of_retries=_attr_expr(elem, "NumberOfRetries"),
        retry_interval=_attr_expr(elem, "RetryInterval"),
        condition_has_body=condition_has_body,
        log_retried_exceptions=_attr_expr(elem, "LogRetriedExceptions"),
        retried_exceptions_log_level=_attr_expr(elem, "RetriedExceptionsLogLevel"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_move_file(elem: etree._Element) -> MoveFileNode:
    return MoveFileNode(
        path=_attr_expr(elem, "Path"),
        destination=_attr_expr(elem, "Destination"),
        overwrite=_attr_or_none(elem, "Overwrite"),
        destination_resource=_attr_expr(elem, "DestinationResource"),
        path_resource=_attr_expr(elem, "PathResource"),
        continue_on_error=_attr_expr(elem, "ContinueOnError"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_copy_folder_x(elem: etree._Element) -> CopyFolderXNode:
    return CopyFolderXNode(
        from_=_attr_expr(elem, "From"),
        to=_attr_expr(elem, "To"),
        include_subfolders=_attr_or_none(elem, "IncludeSubfolders"),
        overwrite=_attr_or_none(elem, "Overwrite"),
        from_resource=_attr_expr(elem, "FromResource"),
        to_resource=_attr_expr(elem, "ToResource"),
        continue_on_error=_attr_expr(elem, "ContinueOnError"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_move_folder_x(elem: etree._Element) -> MoveFolderXNode:
    return MoveFolderXNode(
        from_=_attr_expr(elem, "From"),
        to=_attr_expr(elem, "To"),
        overwrite=_attr_or_none(elem, "Overwrite"),
        continue_on_error=_attr_expr(elem, "ContinueOnError"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_path_exists(elem: etree._Element) -> PathExistsNode:
    return PathExistsNode(
        path=_attr_expr(elem, "Path"),
        exists=_attr_expr(elem, "Exists"),
        resource=_attr_expr(elem, "Resource"),
        path_type=_attr_or_none(elem, "PathType"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_file_exists_x(elem: etree._Element) -> FileExistsXNode:
    return FileExistsXNode(
        display_name=_attr(elem, "DisplayName"),
        path=_attr_expr(elem, "Path") or _in_argument_property_expr(elem, "Path"),
        exists=_attr_expr(elem, "Exists") or _in_argument_property_expr(elem, "Exists"),
    )


def _parse_folder_exists_x(elem: etree._Element) -> FolderExistsXNode:
    return FolderExistsXNode(
        display_name=_attr(elem, "DisplayName"),
        path=_attr_expr(elem, "Path") or _in_argument_property_expr(elem, "Path"),
        exists=_attr_expr(elem, "Exists") or _in_argument_property_expr(elem, "Exists"),
    )


def _parse_delete_file(elem: etree._Element) -> DeleteFileNode:
    path = _attr_expr(elem, "Path") or _in_argument_property_expr(elem, "Path")
    return DeleteFileNode(
        path=path,
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_delete_folder(elem: etree._Element) -> DeleteFolderNode:
    path = _attr_expr(elem, "Path") or _in_argument_property_expr(elem, "Path")
    return DeleteFolderNode(
        path=path,
        recursive=_attr_or_none(elem, "Recursive"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_two_arg_delegate_vars(action: etree._Element | None) -> tuple[str, str]:
    """`ActivityAction<T1, T2>`の`Argument1`/`Argument2`プロパティ要素
    から、各`DelegateInArgument`の`Name`を抜き出す(`ForEachFileX`/
    `ForEachFolderX`等の2変数デリゲート向け——`ForEachNode`の単一
    `Argument`抽出とは別の構造)。"""
    item_var = ""
    index_var = ""
    if action is None:
        return item_var, index_var
    arg1_elem = _find_property_element(action, "Argument1")
    if arg1_elem is not None:
        for d in _direct_children(arg1_elem):
            item_var = _attr(d, "Name") or ""
    arg2_elem = _find_property_element(action, "Argument2")
    if arg2_elem is not None:
        for d in _direct_children(arg2_elem):
            index_var = _attr(d, "Name") or ""
    return item_var, index_var


def _parse_for_each_file(elem: etree._Element) -> ForEachFileNode:
    body_elem = _find_property_element(elem, "Body")
    action = _find_activity_action(body_elem) if body_elem is not None else None
    item_var, index_var = _parse_two_arg_delegate_vars(action)
    body = _unwrap_body_sequence(action) if action is not None else []
    return ForEachFileNode(
        folder=_attr_expr(elem, "Folder"),
        include_sub_directories=_attr_or_none(elem, "IncludeSubDirectories"),
        order_by=_attr_or_none(elem, "OrderBy"),
        skip_without_permission=_attr_or_none(elem, "SkipFolderWithoutPermission"),
        item_var=item_var,
        index_var=index_var,
        body=body,
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_for_each_folder(elem: etree._Element) -> ForEachFolderNode:
    body_elem = _find_property_element(elem, "Body")
    action = _find_activity_action(body_elem) if body_elem is not None else None
    item_var, index_var = _parse_two_arg_delegate_vars(action)
    body = _unwrap_body_sequence(action) if action is not None else []
    return ForEachFolderNode(
        folder=_attr_expr(elem, "Folder"),
        include_sub_folders=_attr_or_none(elem, "IncludeSubFolders"),
        order_by=_attr_or_none(elem, "OrderBy"),
        skip_without_permission=_attr_or_none(elem, "SkipFoldersWithoutPermission"),
        item_var=item_var,
        index_var=index_var,
        body=body,
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_rename_file(elem: etree._Element) -> RenameFileNode:
    return RenameFileNode(
        file_path=_attr_expr(elem, "FilePath"),
        new_name=_attr_expr(elem, "NewName"),
        keep_extension=_attr_or_none(elem, "KeepExtension"),
        file_resource=_attr_expr(elem, "FileResource"),
        output_file_resource=_attr_expr(elem, "OutputFileResource"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_rename_folder(elem: etree._Element) -> RenameFolderNode:
    return RenameFolderNode(
        folder_path=_attr_expr(elem, "FolderPath"),
        new_name=_attr_expr(elem, "NewName"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_create_file(elem: etree._Element) -> CreateFileNode:
    output = _attr_expr(elem, "Output") or _in_argument_property_expr(elem, "Output")
    return CreateFileNode(
        path=_attr_expr(elem, "Path"),
        name=_attr_expr(elem, "Name"),
        output=output,
        path_resource=_attr_expr(elem, "PathResource"),
        continue_on_error=_attr_expr(elem, "ContinueOnError"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_get_processes(elem: etree._Element) -> GetProcessesNode:
    return GetProcessesNode(
        processes=_attr_expr(elem, "Processes")
        or _in_argument_property_expr(elem, "Processes"),
        continue_on_error=_attr_expr(elem, "ContinueOnError"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_kill_process(elem: etree._Element) -> KillProcessNode:
    return KillProcessNode(
        process_name=_attr_expr(elem, "ProcessName"),
        display_name=_attr(elem, "DisplayName"),
        process=_attr_expr(elem, "Process"),
        applies_to=_attr_expr(elem, "AppliesTo"),
        continue_on_error=_attr_expr(elem, "ContinueOnError"),
    )


def _parse_close_tab(elem: etree._Element) -> CloseTabNode:
    return CloseTabNode(
        browser=_attr_expr(elem, "Browser"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_refresh_browser(elem: etree._Element) -> RefreshBrowserNode:
    return RefreshBrowserNode(
        browser=_attr_expr(elem, "Browser"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_go_back(elem: etree._Element) -> GoBackNode:
    return GoBackNode(
        browser=_attr_expr(elem, "Browser"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_modern_navigate_browser(elem: etree._Element) -> Node:
    """知見298: Studio の Go Back は Action を省略して保存する。"""
    action = _attr_or_none(elem, "Action")
    factory = {None: GoBackNode, "Refresh": RefreshBrowserNode, "CloseTab": CloseTabNode}.get(action)
    options = ("InUiElement", "InScope", "ContinueOnError", "DelayBefore", "DelayAfter", "TimeoutMS")
    if (
        factory is None or _find_property_element(elem, "Action") is not None
        or any(_modern_argument_is_bound(elem, name) for name in options)
    ):
        return UnknownActivityNode(tag=elem.tag, display_name=_attr(elem, "DisplayName"), attrs=dict(elem.attrib))
    return factory(display_name=_attr(elem, "DisplayName"))


def _parse_navigate_to(elem: etree._Element) -> NavigateToNode:
    return NavigateToNode(
        browser=_attr_expr(elem, "Browser"),
        url=_attr_expr(elem, "Url") or _in_argument_property_expr(elem, "Url"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_type_into(elem: etree._Element) -> TypeIntoNode:
    selector = _target_selector(elem)
    # `Activate`/`ActivateBefore`の表記揺れ(`TypeIntoNode`のdocstring参照)。
    # 同じXAMLに両方が同時に現れた実例は確認していないため、どちらかが
    # 存在すればそれを使う(両方無ければ`_attr_expr`が自然に`None`を返す)。
    activate_before = _attr_expr(elem, "ActivateBefore")
    if activate_before is None and _attr(elem, "Activate") is not None:
        activate_before = _attr_expr(elem, "Activate")
    return TypeIntoNode(
        selector=selector,
        display_name=_attr(elem, "DisplayName"),
        text=_attr_expr(elem, "Text"),
        empty_field=_attr_expr(elem, "EmptyField"),
        click_before_typing=_attr_expr(elem, "ClickBeforeTyping"),
        simulate_type=_attr_expr(elem, "SimulateType"),
        send_window_messages=_attr_expr(elem, "SendWindowMessages"),
        delay_before=_attr_expr(elem, "DelayBefore"),
        delay_ms=_attr_expr(elem, "DelayMS"),
        delay_between_keys=_attr_expr(elem, "DelayBetweenKeys"),
        activate_before=activate_before,
        alter_if_disabled=_attr_expr(elem, "AlterIfDisabled"),
        continue_on_error=_attr_expr(elem, "ContinueOnError"),
        timeout_ms=_target_timeout(elem) if _is_classic_web_selector(selector) else None,
        delay_after=_attr_expr(elem, "DelayAfter") if _is_classic_web_selector(selector) else None,
    )


def _parse_type_secure_text(elem: etree._Element) -> TypeIntoNode:
    """`<ui:TypeSecureText>`(知見158、GitHub code searchで544件ヒット
    ——`piyushagarwal08/JU-Notes`等の実機XAMLで確認)。`ui:TypeInto`
    (知見110)と属性構成が全く同じ(`ClickBeforeTyping`/`DelayBefore`/
    `DelayBetweenKeys`/`DelayMS`/`EmptyField`/`SendWindowMessages`/
    `SimulateType`/`Activate`)で、唯一の違いは入力文字列を保持する
    属性名が`Text`ではなく`SecureText`(本来`System.Security.
    SecureString`型だが、本トランスパイラはどの変数もPythonの通常の
    識別子として扱うため.NET型の違いは意識する必要が無い)。意味論・
    コード生成はTypeIntoと完全に同じため、新しいノード型を追加せず
    既存の`TypeIntoNode`をそのまま返す(`ui:ForEachRow`が`ForEachNode`
    を再利用するのと同じ設計)。"""
    selector = _target_selector(elem)
    activate_before = _attr_expr(elem, "ActivateBefore")
    if activate_before is None and _attr(elem, "Activate") is not None:
        activate_before = _attr_expr(elem, "Activate")
    return TypeIntoNode(
        selector=selector,
        display_name=_attr(elem, "DisplayName"),
        text=_attr_expr(elem, "SecureText"),
        secure=True,
        empty_field=_attr_expr(elem, "EmptyField"),
        click_before_typing=_attr_expr(elem, "ClickBeforeTyping"),
        simulate_type=_attr_expr(elem, "SimulateType"),
        send_window_messages=_attr_expr(elem, "SendWindowMessages"),
        delay_before=_attr_expr(elem, "DelayBefore"),
        delay_ms=_attr_expr(elem, "DelayMS"),
        delay_between_keys=_attr_expr(elem, "DelayBetweenKeys"),
        activate_before=activate_before,
        alter_if_disabled=_attr_expr(elem, "AlterIfDisabled"),
        continue_on_error=_attr_expr(elem, "ContinueOnError"),
    )


def _parse_send_hotkey(elem: etree._Element) -> SendHotkeyNode:
    selector = _target_selector(elem)
    return SendHotkeyNode(
        selector=selector,
        display_name=_attr(elem, "DisplayName"),
        key=_attr_expr(elem, "Key"),
        key_modifiers=_attr_expr(elem, "KeyModifiers"),
        click_before_typing=_attr_expr(elem, "ClickBeforeTyping"),
        empty_field=_attr_expr(elem, "EmptyField"),
        send_window_messages=_attr_expr(elem, "SendWindowMessages"),
        delay_before=_attr_expr(elem, "DelayBefore"),
        delay_between_keys=_attr_expr(elem, "DelayBetweenKeys"),
        delay_ms=_attr_expr(elem, "DelayMS"),
        activate=_attr_expr(elem, "Activate"),
    )


def _parse_get_text(elem: etree._Element) -> GetTextNode:
    selector = _target_selector(elem)
    return GetTextNode(
        selector=selector,
        display_name=_attr(elem, "DisplayName"),
        text=_attr_expr(elem, "Text"),
        delay_before=_attr_expr(elem, "DelayBefore"),
        delay_ms=_attr_expr(elem, "DelayMS"),
        continue_on_error=_attr_expr(elem, "ContinueOnError"),
        timeout_ms=_target_timeout(elem) if _is_classic_web_selector(selector) else None,
        delay_after=_attr_expr(elem, "DelayAfter") if _is_classic_web_selector(selector) else None,
    )


def _parse_extract_data(elem: etree._Element) -> ExtractDataNode:
    """知見315・316: Classic の Extract Structured Data。"""
    next_link = _attr(elem, "NextLinkSelector")
    return ExtractDataNode(
        selector=_target_selector(elem),
        display_name=_attr(elem, "DisplayName"),
        data_table=_attr_expr(elem, "DataTable") or _in_argument_property_expr(elem, "DataTable"),
        metadata=_attr(elem, "ExtractMetadata"),
        max_results=_attr_expr(elem, "MaxNumberOfResults"),
        next_link_selector=None if next_link in (None, "{x:Null}") else next_link,
        delay_between_pages=_attr_expr(elem, "DelayBetweenPagesMS"),
        simulate_click=_attr_expr(elem, "SimulateClick"),
        continue_on_error=_attr_expr(elem, "ContinueOnError"),
        timeout_ms=_target_timeout(elem),
        delay_before=_attr_expr(elem, "DelayBefore"),
        delay_after=_attr_expr(elem, "DelayAfter"),
    )


def _parse_get_full_text(elem: etree._Element) -> GetTextNode:
    """知見159: `ui:GetFullText`(`GetText`とは別の活動、GitHub code
    searchで300件ヒット)。`Target`構造は`GetText`と同じだが、出力
    `Text`はプロパティ要素形(`_in_argument_property_expr`、知見115)で
    直列化される——同じ`GetTextNode`を`full_text=True`で返す。"""
    selector = _target_selector(elem)
    return GetTextNode(
        selector=selector,
        display_name=_attr(elem, "DisplayName"),
        text=_in_argument_property_expr(elem, "Text"),
        delay_before=_attr_expr(elem, "DelayBefore"),
        delay_ms=_attr_expr(elem, "DelayMS"),
        continue_on_error=_attr_expr(elem, "ContinueOnError"),
        full_text=True,
        ignore_hidden=_attr_expr(elem, "IgnoreHidden"),
        timeout_ms=_target_timeout(elem) if _is_classic_web_selector(selector) else None,
        delay_after=_attr_expr(elem, "DelayAfter") if _is_classic_web_selector(selector) else None,
    )


def _parse_get_value(elem: etree._Element) -> GetTextNode:
    """知見167: `ui:GetValue`(`ui:GetText`の裏のCLR型名そのものが
    タグ名として直列化される実例、GitHub code searchで1262件ヒット
    ——知見111が記録していた「公式ドキュメントは裏のCLR型を`UiPath.
    Core.Activities.GetValue`と記載しているが実機XAML上の属性名は
    常に`Text`」という話とは別に、**タグ名自体が`GetValue`になる**
    実例を知見164で発見した)。`DisplayName`は常に`"Get Text '...'"`
    になり(`HarshadRanganathan/uipath-learning`等の実機XAMLで確認)、
    `GetFullText`(知見159)とは違い意味論が`GetText`そのもの(可視
    テキストのみ)なので`full_text=False`(既定)のまま同じ`GetTextNode`
    を返す。出力プロパティ名は`Text`ではなく`Value`(`_in_argument_
    property_expr`、知見159と同じプロパティ要素形)。実機確認した
    属性は`ContinueOnError`+`Target`のみ——`DelayBefore`/`DelayMS`は
    実機で一度も確認できなかった(`ui:GetText`の属性形とは違い、常に
    省略されるらしい)。"""
    selector = _target_selector(elem)
    return GetTextNode(
        selector=selector,
        timeout_ms=_target_timeout(elem) if _is_classic_web_selector(selector) else None,
        display_name=_attr(elem, "DisplayName"),
        text=_in_argument_property_expr(elem, "Value"),
        continue_on_error=_attr_expr(elem, "ContinueOnError"),
    )


def _parse_select_file(elem: etree._Element) -> SelectFileNode:
    return SelectFileNode(
        display_name=_attr(elem, "DisplayName"),
        filter=_attr_expr(elem, "Filter"),
        initial_directory=_attr_expr(elem, "InitialDirectory"),
        multiselect=_attr_expr(elem, "Multiselect"),
        selected_file=_attr_expr(elem, "SelectedFile"),
        selected_files=_attr_expr(elem, "SelectedFiles"),
    )


def _parse_select_folder(elem: etree._Element) -> SelectFolderNode:
    return SelectFolderNode(
        display_name=_attr(elem, "DisplayName"),
        selected_folder=_attr_expr(elem, "SelectedFolder"),
    )


def _parse_select_item(elem: etree._Element) -> SelectItemNode:
    selector = _target_selector(elem)
    return SelectItemNode(
        selector=selector,
        display_name=_attr(elem, "DisplayName"),
        item=_attr_expr(elem, "Item"),
        delay_before=_attr_expr(elem, "DelayBefore"),
        delay_after=_attr_expr(elem, "DelayAfter"),
        continue_on_error=_attr_expr(elem, "ContinueOnError"),
        alter_if_disabled=_attr_expr(elem, "AlterIfDisabled"),
        timeout_ms=_target_timeout(elem) if _is_classic_web_selector(selector) else None,
    )


def _parse_select_multiple_items(elem: etree._Element) -> SelectMultipleItemsNode:
    selector = _target_selector(elem)
    return SelectMultipleItemsNode(
        selector=selector,
        display_name=_attr(elem, "DisplayName"),
        multiple_items=_attr_expr(elem, "MultipleItems"),
        add_to_selection=_attr_expr(elem, "AddToSelection"),
        alter_if_disabled=_attr_expr(elem, "AlterIfDisabled"),
        continue_on_error=_attr_expr(elem, "ContinueOnError"),
        delay_before=_attr_expr(elem, "DelayBefore"),
        delay_after=_attr_expr(elem, "DelayAfter"),
    )


def _parse_ui_element_exists(elem: etree._Element) -> UiElementExistsNode:
    selector = _target_selector(elem)
    return UiElementExistsNode(
        selector=selector,
        display_name=_attr(elem, "DisplayName"),
        exists=_attr_expr(elem, "Exists"),
        timeout_ms=_target_timeout(elem) if _is_classic_web_selector(selector) else None,
    )


def _parse_wait_ui_element_appear(elem: etree._Element) -> WaitUiElementAppearNode:
    selector = _target_selector(elem)
    return WaitUiElementAppearNode(
        selector=selector,
        display_name=_attr(elem, "DisplayName"),
        found_element=_attr_expr(elem, "FoundElement"),
        wait_active=_attr_expr(elem, "WaitActive"),
        wait_visible=_attr_expr(elem, "WaitVisible"),
        timeout_ms=_target_timeout(elem) if _is_classic_web_selector(selector) else None,
        continue_on_error=_attr_expr(elem, "ContinueOnError"),
    )


def _parse_database_connect(elem: etree._Element) -> DatabaseConnectNode:
    return DatabaseConnectNode(
        connection_string=_attr_expr(elem, "ConnectionString"),
        secure_connection_string=_attr_expr(elem, "SecureConnectionString"),
        provider_name=_attr_expr(elem, "ProviderName"),
        database_connection=_attr_expr(elem, "DatabaseConnection"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_database_disconnect(elem: etree._Element) -> DatabaseDisconnectNode:
    return DatabaseDisconnectNode(
        database_connection=_attr_expr(elem, "DatabaseConnection"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_execute_query(elem: etree._Element) -> ExecuteQueryNode:
    parameters = _xkey_dict_entries(_find_property_element(elem, "Parameters"))
    return ExecuteQueryNode(
        sql=_attr_expr(elem, "Sql"),
        parameters=parameters,
        existing_db_connection=_attr_expr(elem, "ExistingDbConnection"),
        data_table=_attr_expr(elem, "DataTable"),
        command_type=_attr(elem, "CommandType"),
        continue_on_error=_attr_expr(elem, "ContinueOnError"),
        timeout_ms=_attr_expr(elem, "TimeoutMS"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_execute_non_query(elem: etree._Element) -> ExecuteNonQueryNode:
    parameters = _xkey_dict_entries(_find_property_element(elem, "Parameters"))
    return ExecuteNonQueryNode(
        sql=_attr_expr(elem, "Sql"),
        parameters=parameters,
        existing_db_connection=_attr_expr(elem, "ExistingDbConnection"),
        affected_records=_attr_expr(elem, "AffectedRecords"),
        command_type=_attr(elem, "CommandType"),
        continue_on_error=_attr_expr(elem, "ContinueOnError"),
        timeout_ms=_attr_expr(elem, "TimeoutMS"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_insert_data_table(elem: etree._Element) -> InsertDataTableNode:
    return InsertDataTableNode(
        data_table=_attr_expr(elem, "DataTable"),
        table_name=_attr_expr(elem, "TableName"),
        existing_db_connection=_attr_expr(elem, "ExistingDbConnection"),
        affected_records=_attr_expr(elem, "AffectedRecords"),
        continue_on_error=_attr_expr(elem, "ContinueOnError"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_bulk_insert(elem: etree._Element) -> BulkInsertNode:
    return BulkInsertNode(
        data_table=_attr_expr(elem, "DataTable"),
        table_name=_attr_expr(elem, "TableName"),
        existing_db_connection=_attr_expr(elem, "ExistingDbConnection"),
        affected_records=_attr_expr(elem, "AffectedRecords"),
        continue_on_error=_attr_expr(elem, "ContinueOnError"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_database_transaction(elem: etree._Element) -> DatabaseTransactionNode:
    body_elem = _find_property_element(elem, "Body")
    body = _unwrap_body_sequence(body_elem) if body_elem is not None else []
    return DatabaseTransactionNode(
        database_connection=_attr_expr(elem, "DatabaseConnection"),
        use_transaction=_attr(elem, "UseTransaction"),
        continue_on_error=_attr_expr(elem, "ContinueOnError"),
        connection_string=_attr_expr(elem, "ConnectionString"),
        secure_connection_string=_attr_expr(elem, "SecureConnectionString"),
        provider_name=_attr_expr(elem, "ProviderName"),
        body=body,
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_extract_text(elem: etree._Element) -> ExtractTextNode:
    return ExtractTextNode(
        display_name=_attr(elem, "DisplayName"),
        source=_attr_expr(elem, "Source") or _in_argument_property_expr(elem, "Source"),
        starting_text=_attr_expr(elem, "StartingText")
        or _in_argument_property_expr(elem, "StartingText"),
        ending_text=_attr_expr(elem, "EndingText")
        or _in_argument_property_expr(elem, "EndingText"),
        result=_attr_expr(elem, "Result") or _in_argument_property_expr(elem, "Result"),
        extract_options=_attr(elem, "ExtractOptions"),
        match_case=_attr(elem, "MatchCase"),
        ignore_duplicates=_attr(elem, "IgnoreDuplicates"),
        extract_base_url_only=_attr(elem, "ExtractBaseURLOnly"),
    )


def _parse_find_and_replace(elem: etree._Element) -> FindAndReplaceNode:
    return FindAndReplaceNode(
        display_name=_attr(elem, "DisplayName"),
        source=_attr_expr(elem, "Source") or _in_argument_property_expr(elem, "Source"),
        value_to_find=_attr_expr(elem, "ValueToFind")
        or _in_argument_property_expr(elem, "ValueToFind"),
        replace_with=_attr_expr(elem, "ReplaceWith")
        or _in_argument_property_expr(elem, "ReplaceWith"),
        match_case=_attr_or_none(elem, "MatchCase"),
        result=_attr_expr(elem, "Result") or _in_argument_property_expr(elem, "Result"),
    )


def _parse_change_case(elem: etree._Element) -> ChangeCaseNode:
    return ChangeCaseNode(
        display_name=_attr(elem, "DisplayName"),
        source=_attr_expr(elem, "Source") or _in_argument_property_expr(elem, "Source"),
        change_case_options=_attr_or_none(elem, "ChangeCaseOptions"),
        result=_attr_expr(elem, "Result") or _in_argument_property_expr(elem, "Result"),
    )


def _parse_split_text(elem: etree._Element) -> SplitTextNode:
    return SplitTextNode(
        display_name=_attr(elem, "DisplayName"),
        source=_attr_expr(elem, "Source") or _in_argument_property_expr(elem, "Source"),
        separator=_attr_or_none(elem, "Separator"),
        separator_key=_attr_or_none(elem, "SeparatorKey"),
        results=_attr_expr(elem, "Results") or _in_argument_property_expr(elem, "Results"),
    )


def _parse_combine_text(elem: etree._Element) -> CombineTextNode:
    return CombineTextNode(
        display_name=_attr(elem, "DisplayName"),
        source=_attr_expr(elem, "Source") or _in_argument_property_expr(elem, "Source"),
        separator=_attr_or_none(elem, "Separator"),
        separator_key=_attr_or_none(elem, "SeparatorKey"),
        result=_attr_expr(elem, "Result") or _in_argument_property_expr(elem, "Result"),
    )


def _parse_get_last_downloaded_file(
    elem: etree._Element,
) -> GetLastDownloadedFileNode:
    body_elem = _find_property_element(elem, "Body")
    action = _find_activity_action(body_elem) if body_elem is not None else None
    body = _unwrap_body_sequence(action) if action is not None else []
    return GetLastDownloadedFileNode(
        display_name=_attr(elem, "DisplayName"),
        download_folder=_attr_expr(elem, "DownloadFolder")
        or _in_argument_property_expr(elem, "DownloadFolder"),
        file=_attr_expr(elem, "File") or _in_argument_property_expr(elem, "File"),
        timeout=_attr_expr(elem, "Timeout")
        or _in_argument_property_expr(elem, "Timeout"),
        ignore_files=_attr_expr(elem, "IgnoreFiles")
        or _in_argument_property_expr(elem, "IgnoreFiles"),
        file_resource=_attr_expr(elem, "FileResource")
        or _in_argument_property_expr(elem, "FileResource"),
        body=body,
    )


def _parse_check_true(elem: etree._Element) -> CheckTrueNode:
    return CheckTrueNode(
        display_name=_attr(elem, "DisplayName"),
        expression=_attr_expr(elem, "Expression")
        or _in_argument_property_expr(elem, "Expression"),
        error_message=_attr_expr(elem, "ErrorMessage")
        or _in_argument_property_expr(elem, "ErrorMessage"),
    )


def _parse_verify_expression(elem: etree._Element) -> VerifyExpressionNode:
    return VerifyExpressionNode(
        display_name=_attr(elem, "DisplayName"),
        expression=_attr_expr(elem, "Expression")
        or _in_argument_property_expr(elem, "Expression"),
        continue_on_failure=_attr_or_none(elem, "ContinueOnFailure"),
        result=_attr_expr(elem, "Result") or _in_argument_property_expr(elem, "Result"),
        alternative_verification_title=_attr_expr(elem, "AlternativeVerificationTitle"),
        output_message_format=_attr_expr(elem, "OutputMessageFormat"),
        keep_screenshots=_attr_expr(elem, "KeepScreenshots"),
        screenshots_path=_attr_expr(elem, "ScreenshotsPath"),
        take_screenshot_in_case_of_failing_assertion=_attr_or_none(
            elem, "TakeScreenshotInCaseOfFailingAssertion"
        ),
        take_screenshot_in_case_of_succeeding_assertion=_attr_or_none(
            elem, "TakeScreenshotInCaseOfSucceedingAssertion"
        ),
    )


def _parse_verify_expression_with_operator(
    elem: etree._Element,
) -> VerifyExpressionWithOperatorNode:
    return VerifyExpressionWithOperatorNode(
        display_name=_attr(elem, "DisplayName"),
        first_expression=_attr_expr(elem, "FirstExpression")
        or _in_argument_property_expr(elem, "FirstExpression"),
        second_expression=_attr_expr(elem, "SecondExpression")
        or _in_argument_property_expr(elem, "SecondExpression"),
        operator=_attr_or_none(elem, "Operator"),
        continue_on_failure=_attr_or_none(elem, "ContinueOnFailure"),
        result=_attr_expr(elem, "Result") or _in_argument_property_expr(elem, "Result"),
        alternative_verification_title=_attr_expr(elem, "AlternativeVerificationTitle"),
        output_message_format=_attr_expr(elem, "OutputMessageFormat"),
        keep_screenshots=_attr_expr(elem, "KeepScreenshots"),
        screenshots_path=_attr_expr(elem, "ScreenshotsPath"),
        take_screenshot_in_case_of_failing_assertion=_attr_or_none(
            elem, "TakeScreenshotInCaseOfFailingAssertion"
        ),
        take_screenshot_in_case_of_succeeding_assertion=_attr_or_none(
            elem, "TakeScreenshotInCaseOfSucceedingAssertion"
        ),
    )


def _parse_check_false(elem: etree._Element) -> CheckFalseNode:
    return CheckFalseNode(
        display_name=_attr(elem, "DisplayName"),
        expression=_attr_expr(elem, "Expression")
        or _in_argument_property_expr(elem, "Expression"),
        error_message=_attr_expr(elem, "ErrorMessage")
        or _in_argument_property_expr(elem, "ErrorMessage"),
    )


def _parse_create_directory(elem: etree._Element) -> CreateDirectoryNode:
    return CreateDirectoryNode(
        display_name=_attr(elem, "DisplayName"),
        path=_attr_expr(elem, "Path") or _in_argument_property_expr(elem, "Path"),
        continue_on_error=_attr_expr(elem, "ContinueOnError")
        or _in_argument_property_expr(elem, "ContinueOnError"),
        output=_attr_expr(elem, "Output")
        or _in_argument_property_expr(elem, "Output"),
    )


def _parse_merge_data_table(elem: etree._Element) -> MergeDataTableNode:
    return MergeDataTableNode(
        display_name=_attr(elem, "DisplayName"),
        destination=_attr_expr(elem, "Destination")
        or _in_argument_property_expr(elem, "Destination"),
        source=_attr_expr(elem, "Source")
        or _in_argument_property_expr(elem, "Source"),
        missing_schema_action=_attr(elem, "MissingSchemaAction"),
    )


def _parse_format_value(elem: etree._Element) -> FormatValueNode:
    format_elem = _find_property_element(elem, "Format")
    format_kind: str | None = None
    decimal_digits: str | None = None
    decimal_separator: str | None = None
    group_separator: str | None = None
    symbol: str | None = None
    pattern: str | None = None
    if format_elem is not None:
        children = _direct_children(format_elem)
        if children:
            child = children[0]
            _, format_kind = _split_tag(child.tag)
            if format_kind in (
                "GeneralNumberFormatProvider",
                "CurrencyNumberFormatProvider",
            ):
                decimal_digits = _attr(child, "DecimalDigits")
                decimal_separator = _attr(child, "DecimalSeparator")
                group_separator = _attr(child, "GroupSeparator")
                if format_kind == "CurrencyNumberFormatProvider":
                    symbol = _attr(child, "Symbol")
            elif format_kind == "DateTimeFormatProvider":
                pattern = _attr(child, "Pattern")
    return FormatValueNode(
        display_name=_attr(elem, "DisplayName"),
        value=_attr_expr(elem, "Value") or _in_argument_property_expr(elem, "Value"),
        format_kind=format_kind,
        decimal_digits=decimal_digits,
        decimal_separator=decimal_separator,
        group_separator=group_separator,
        symbol=symbol,
        pattern=pattern,
    )


def _parse_copy_file(elem: etree._Element) -> CopyFileNode:
    return CopyFileNode(
        path=_attr_expr(elem, "Path"),
        destination=_attr_expr(elem, "Destination"),
        overwrite=_attr(elem, "Overwrite"),
        destination_resource=_attr_expr(elem, "DestinationResource"),
        path_resource=_attr_expr(elem, "PathResource"),
        continue_on_error=_attr_expr(elem, "ContinueOnError"),
        display_name=_attr(elem, "DisplayName"),
    )


_XS_NS = {"xs": "http://www.w3.org/2001/XMLSchema"}


def _build_data_table_columns(table_info: str | None) -> list[str]:
    """知見117: `TableInfo`属性に埋め込まれた.NET `DataSet`のXMLスキーマ
    (`xs:schema`)から列名のみを抜き出す——`xs:complexType/xs:sequence/
    xs:element`という階層(`TableName`要素直下の列定義のみに一致し、
    外側の`NewDataSet`/`TableName`自身の`xs:element`は`xs:choice`配下の
    ため一致しない)で絞り込む。パース失敗時は空リストを返す(呼び出し側が
    `# TODO`へ倒す判断をする)。"""
    if not table_info:
        return []
    try:
        root = etree.fromstring(table_info.encode())
    except etree.XMLSyntaxError:
        return []
    elements = root.findall(".//xs:complexType/xs:sequence/xs:element", _XS_NS)
    return [name for el in elements if (name := el.get("name")) is not None]


def _build_data_table_has_rows(table_info: str | None) -> bool:
    try:
        root = etree.fromstring(table_info.encode()) if table_info else None
    except etree.XMLSyntaxError:
        return False
    return root is not None and any(
        isinstance(child.tag, str) and child.tag != f"{{{_XS_NS['xs']}}}schema" for child in root
    )


def _parse_build_data_table(elem: etree._Element) -> BuildDataTableNode:
    table_info = _attr(elem, "TableInfo")
    return BuildDataTableNode(
        data_table=_attr_expr(elem, "DataTable"),
        columns=_build_data_table_columns(table_info),
        has_rows=_build_data_table_has_rows(table_info),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_invoke_workflow_file(elem: etree._Element) -> InvokeWorkflowFileNode:
    args: dict[str, Expr] = {}
    args_elem = _find_property_element(elem, "Arguments")
    if args_elem is not None:
        for arg in _direct_children(args_elem):
            key = _attr(arg, "Key", X_NS) or _attr(arg, "Key")
            if key:
                args[key] = _parse_expr(arg.text, _arg_type(arg))
    return InvokeWorkflowFileNode(
        workflow_file=_attr(elem, "WorkflowFileName") or "",
        arguments=args,
        continue_on_error=_attr_expr(elem, "ContinueOnError"),
    )


def _parse_append_line(elem: etree._Element) -> AppendLineNode:
    return AppendLineNode(
        file_name=_attr_expr(elem, "FileName"),
        text=_attr_expr(elem, "Text"),
        encoding=_attr(elem, "Encoding"),
        use_default_encoding=_attr(elem, "UseDefaultEncoding"),
    )


def _parse_read_text_file(elem: etree._Element) -> ReadTextFileNode:
    return ReadTextFileNode(
        file_name=_attr_expr(elem, "FileName"),
        content=_attr_expr(elem, "Content"),
        encoding=_attr(elem, "Encoding"),
    )


def _parse_write_text_file(elem: etree._Element) -> WriteTextFileNode:
    return WriteTextFileNode(
        display_name=_attr(elem, "DisplayName"),
        file_name=_attr_expr(elem, "FileName") or _in_argument_property_expr(
            elem, "FileName"
        ),
        text=_attr_expr(elem, "Text") or _in_argument_property_expr(elem, "Text"),
        file=_attr_expr(elem, "File") or _in_argument_property_expr(elem, "File"),
        output=_attr_expr(elem, "Output") or _in_argument_property_expr(elem, "Output"),
    )


def _parse_extract_files(elem: etree._Element) -> ExtractFilesNode:
    return ExtractFilesNode(
        display_name=_attr(elem, "DisplayName"),
        file_to_extract=_attr_expr(elem, "FileToExtract")
        or _in_argument_property_expr(elem, "FileToExtract"),
        destination_folder=_attr_expr(elem, "DestinationFolder")
        or _in_argument_property_expr(elem, "DestinationFolder"),
        content=_attr_expr(elem, "Content") or _in_argument_property_expr(elem, "Content"),
        file=_attr_expr(elem, "File") or _in_argument_property_expr(elem, "File"),
        destination_folder_info=_attr_expr(elem, "DestinationFolderInfo")
        or _in_argument_property_expr(elem, "DestinationFolderInfo"),
        password=_attr_expr(elem, "Password")
        or _in_argument_property_expr(elem, "Password"),
        code_page=_attr(elem, "CodePage"),
        extract_to_a_dedicated_folder=_attr(elem, "ExtractToADedicatedFolder"),
        skip_unsupported_files=_attr(elem, "SkipUnsupportedFiles"),
    )


def _parse_property_element_list(elem: etree._Element, prop_name: str) -> list[Expr]:
    """`<X.PropName><scg:List ...>item1 item2...</scg:List></X.PropName>`
    形の汎用パーサー(知見207の`_parse_filter_data_table_select_columns`
    を一般化)。「未選択」を意味する`<x:Null/>`要素は結果から除外する。"""
    prop_elem = _find_property_element(elem, prop_name)
    result: list[Expr] = []
    if prop_elem is None:
        return result
    for list_elem in _direct_children(prop_elem):
        for item in _direct_children(list_elem):
            _, local = _split_tag(item.tag)
            if local == "Null":
                continue
            nested = _direct_children(item)
            if nested:
                value = _attr(nested[0], "Value")
                expr = _parse_expr(value) if value is not None else None
            else:
                expr = _parse_expr(item.text)
            if expr is not None:
                result.append(expr)
    return result


def _parse_compress_files(elem: etree._Element) -> CompressFilesNode:
    return CompressFilesNode(
        display_name=_attr(elem, "DisplayName"),
        content_to_archive=_parse_property_element_list(elem, "ContentToArchive"),
        compressed_file_name=_attr_expr(elem, "CompressedFileName")
        or _in_argument_property_expr(elem, "CompressedFileName"),
        compressed_file_info=_attr_expr(elem, "CompressedFileInfo")
        or _in_argument_property_expr(elem, "CompressedFileInfo"),
        compressed_resource=_attr_expr(elem, "CompressedResource")
        or _in_argument_property_expr(elem, "CompressedResource"),
        resources_to_archive=_attr_expr(elem, "ResourcesToArchive")
        or _in_argument_property_expr(elem, "ResourcesToArchive"),
        password=_attr_expr(elem, "Password")
        or _in_argument_property_expr(elem, "Password"),
        secure_password=_attr_expr(elem, "SecurePassword")
        or _in_argument_property_expr(elem, "SecurePassword"),
        code_page=_attr(elem, "CodePage"),
        compression_level=_attr(elem, "CompressionLevel"),
        encryption_algorithm=_attr(elem, "EncryptionAlgorithm"),
        override_existing_file=_attr(elem, "OverrideExistingFile"),
        allow_duplicate_content_names=_attr(elem, "AllowDuplicateContentNames"),
    )


def _parse_is_match(elem: etree._Element) -> IsMatchNode:
    return IsMatchNode(
        display_name=_attr(elem, "DisplayName"),
        input=_attr_expr(elem, "Input") or _in_argument_property_expr(elem, "Input"),
        pattern=_attr_expr(elem, "Pattern")
        or _in_argument_property_expr(elem, "Pattern"),
        regex_option=_attr(elem, "RegexOption"),
        result=_attr_expr(elem, "Result") or _in_argument_property_expr(elem, "Result"),
    )


def _parse_replace(elem: etree._Element) -> ReplaceNode:
    return ReplaceNode(
        display_name=_attr(elem, "DisplayName"),
        input=_attr_expr(elem, "Input") or _in_argument_property_expr(elem, "Input"),
        pattern=_attr_expr(elem, "Pattern")
        or _in_argument_property_expr(elem, "Pattern"),
        replacement=_attr_expr(elem, "Replacement")
        or _in_argument_property_expr(elem, "Replacement"),
        regex_option=_attr(elem, "RegexOption"),
        result=_attr_expr(elem, "Result") or _in_argument_property_expr(elem, "Result"),
    )


def _parse_text_to_left_right(elem: etree._Element) -> TextToLeftRightNode:
    return TextToLeftRightNode(
        display_name=_attr(elem, "DisplayName"),
        full_text=_attr_expr(elem, "FullText")
        or _in_argument_property_expr(elem, "FullText"),
        separator=_attr_expr(elem, "Separator")
        or _in_argument_property_expr(elem, "Separator"),
        separator_key=_attr(elem, "SeparatorKey"),
        text_to_left=_attr_expr(elem, "TextToLeft")
        or _in_argument_property_expr(elem, "TextToLeft"),
        text_to_right=_attr_expr(elem, "TextToRight")
        or _in_argument_property_expr(elem, "TextToRight"),
    )


def _parse_matches(elem: etree._Element) -> MatchesNode:
    return MatchesNode(
        display_name=_attr(elem, "DisplayName"),
        input=_attr_expr(elem, "Input") or _in_argument_property_expr(elem, "Input"),
        pattern=_attr_expr(elem, "Pattern")
        or _in_argument_property_expr(elem, "Pattern"),
        regex_option=_attr(elem, "RegexOption"),
        first_match=_attr_expr(elem, "FirstMatch")
        or _in_argument_property_expr(elem, "FirstMatch"),
        result=_attr_expr(elem, "Result") or _in_argument_property_expr(elem, "Result"),
    )


def _parse_get_environment_variable(
    elem: etree._Element,
) -> GetEnvironmentVariableNode:
    return GetEnvironmentVariableNode(
        display_name=_attr(elem, "DisplayName"),
        variable=_attr_expr(elem, "Variable")
        or _in_argument_property_expr(elem, "Variable"),
        variable_value=_attr_expr(elem, "VariableValue")
        or _in_argument_property_expr(elem, "VariableValue"),
    )


def _parse_set_environment_variable(
    elem: etree._Element,
) -> SetEnvironmentVariableNode:
    return SetEnvironmentVariableNode(
        display_name=_attr(elem, "DisplayName"),
        name=_attr_expr(elem, "Name") or _in_argument_property_expr(elem, "Name"),
        value=_attr_expr(elem, "Value") or _in_argument_property_expr(elem, "Value"),
    )


def _parse_get_environment_folder(
    elem: etree._Element,
) -> GetEnvironmentFolderNode:
    return GetEnvironmentFolderNode(
        display_name=_attr(elem, "DisplayName"),
        folder_path=_attr_expr(elem, "FolderPath")
        or _in_argument_property_expr(elem, "FolderPath"),
        special_folder=_attr_or_none(elem, "SpecialFolder"),
    )


def _parse_find_and_replace_text_modification(
    elem: etree._Element,
) -> FindAndReplaceTextModificationNode:
    return FindAndReplaceTextModificationNode(
        display_name=_attr(elem, "DisplayName"),
        search_text=_attr_expr(elem, "SearchText")
        or _in_argument_property_expr(elem, "SearchText"),
        replace_text=_attr_expr(elem, "ReplaceText")
        or _in_argument_property_expr(elem, "ReplaceText"),
        match_case=_attr(elem, "MatchCase"),
    )


def _parse_trim_text_modification(elem: etree._Element) -> TrimTextModificationNode:
    return TrimTextModificationNode(display_name=_attr(elem, "DisplayName"))


def _parse_to_upper_lower_text_modification(
    elem: etree._Element,
) -> ToUpperLowerTextModificationNode:
    return ToUpperLowerTextModificationNode(
        display_name=_attr(elem, "DisplayName"),
        modification_type=_attr(elem, "ModificationType"),
    )


def _parse_modify_text(elem: etree._Element) -> ModifyTextNode:
    body_elem = _find_property_element(elem, "Body")
    action = _find_activity_action(body_elem) if body_elem is not None else None
    body = _unwrap_body_sequence(action) if action is not None else []
    return ModifyTextNode(
        display_name=_attr(elem, "DisplayName"),
        source_text=_attr_expr(elem, "SourceText")
        or _in_argument_property_expr(elem, "SourceText"),
        output_text=_attr_expr(elem, "OutputText")
        or _in_argument_property_expr(elem, "OutputText"),
        body=body,
    )


def _parse_find_start_end_date_modification(
    elem: etree._Element,
) -> FindStartEndDateModificationNode:
    return FindStartEndDateModificationNode(
        display_name=_attr(elem, "DisplayName"),
        location=_attr(elem, "Location"),
        time_unit=_attr(elem, "TimeUnit"),
    )


def _parse_modify_date(elem: etree._Element) -> ModifyDateNode:
    body_elem = _find_property_element(elem, "Body")
    action = _find_activity_action(body_elem) if body_elem is not None else None
    body = _unwrap_body_sequence(action) if action is not None else []
    return ModifyDateNode(
        display_name=_attr(elem, "DisplayName"),
        source_date=_attr_expr(elem, "SourceDate")
        or _in_argument_property_expr(elem, "SourceDate"),
        out_date=_attr_expr(elem, "OutDate") or _in_argument_property_expr(elem, "OutDate"),
        out_text=_attr_expr(elem, "OutText") or _in_argument_property_expr(elem, "OutText"),
        use_custom_date_format=_attr_or_none(elem, "UseCustomDateFormat"),
        custom_date_format=_attr_expr(elem, "CustomDateFormat"),
        format_as_text=_attr_or_none(elem, "FormatAsText"),
        body=body,
    )


def _parse_invoke_code(elem: etree._Element) -> InvokeCodeNode:
    args: dict[str, Expr] = {}
    args_elem = _find_property_element(elem, "Arguments")
    if args_elem is not None:
        for arg in _direct_children(args_elem):
            key = _attr(arg, "Key", X_NS) or _attr(arg, "Key")
            if key:
                args[key] = _parse_expr(arg.text, _arg_type(arg))
    return InvokeCodeNode(code=_attr(elem, "Code") or "", arguments=args)


def _parse_set_to_clipboard(elem: etree._Element) -> SetToClipboardNode:
    return SetToClipboardNode(text=_attr_expr(elem, "Text"))


def _parse_get_from_clipboard(elem: etree._Element) -> GetFromClipboardNode:
    return GetFromClipboardNode(
        display_name=_attr(elem, "DisplayName"),
        result=_attr_expr(elem, "Result") or _in_argument_property_expr(elem, "Result"),
    )


def _parse_excel_write_cell(elem: etree._Element) -> ExcelWriteCellNode:
    return ExcelWriteCellNode(
        cell=_attr_expr(elem, "Cell"),
        sheet_name=_attr(elem, "SheetName") or "",
        text=_attr_expr(elem, "Text"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_excel_read_cell(elem: etree._Element) -> ExcelReadCellNode:
    return ExcelReadCellNode(
        cell=_attr_expr(elem, "Cell"),
        sheet_name=_attr(elem, "SheetName") or "",
        result=_in_argument_property_expr(elem, "Result"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_excel_get_workbook_sheets(elem: etree._Element) -> ExcelGetWorkbookSheetsNode:
    return ExcelGetWorkbookSheetsNode(
        sheets=_attr_expr(elem, "Sheets"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_excel_copy_sheet(elem: etree._Element) -> ExcelCopySheetNode:
    return ExcelCopySheetNode(
        sheet_name=_attr_expr(elem, "SheetName"),
        destination_file_path=_attr_expr(elem, "DestinationFilePath"),
        destination_sheet_name=_attr_expr(elem, "DestinationSheetName"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_comment(elem: etree._Element) -> CommentNode:
    return CommentNode(text=_attr(elem, "Text") or "")


def _parse_comment_out(elem: etree._Element) -> CommentOutNode:
    body_elem = _find_property_element(elem, "Body")
    body = _unwrap_body_sequence(body_elem) if body_elem is not None else []
    return CommentOutNode(display_name=_attr(elem, "DisplayName"), body=body)


def _parse_delay(elem: etree._Element) -> DelayNode:
    return DelayNode(
        duration=_attr_expr(elem, "Duration"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_write_line(elem: etree._Element) -> WriteLineNode:
    return WriteLineNode(
        text=_attr_expr(elem, "Text"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_throw(elem: etree._Element) -> ThrowNode:
    return ThrowNode(
        exception=_attr_expr(elem, "Exception"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_rethrow(elem: etree._Element) -> RethrowNode:
    return RethrowNode(display_name=_attr(elem, "DisplayName"))


def _parse_terminate_workflow(elem: etree._Element) -> TerminateWorkflowNode:
    return TerminateWorkflowNode(
        reason=_attr_expr(elem, "Reason"),
        exception=_attr_expr(elem, "Exception"),
        display_name=_attr(elem, "DisplayName"),
    )


_LOG_LEVEL_ENUM_PREFIX = "UiPath.Core.Activities.LogLevel."


def _parse_log_level(elem: etree._Element) -> str | None:
    """知見122で発見・保留した`Level`の列挙参照形(知見124で解決)。
    `Level="Info"`のような生の文字列が通常形だが、`[UiPath.Core.
    Activities.LogLevel.Info]`という、`[...]`角括弧で囲まれたVB式として
    .NET列挙の完全修飾名を参照する実例も実機XAMLで見つかった。角括弧の
    中身が確認済みの列挙プレフィックスで始まる場合のみ末尾のメンバー名
    (`"Info"`)を取り出し、以降は既存の`_LOG_LEVEL_METHODS`(知見341 で
    確かめた 5 つ)にそのまま流す——未知の形は無理に解釈せず、
    生のテキストをそのまま返して`# TODO`側の診断メッセージに委ねる。"""
    raw = _attr(elem, "Level")
    if raw is None:
        return None
    if raw.startswith("[") and raw.endswith("]"):
        inner = raw[1:-1].strip()
        if inner.startswith(_LOG_LEVEL_ENUM_PREFIX):
            return inner[len(_LOG_LEVEL_ENUM_PREFIX):]
        return raw
    return raw


def _parse_log_message(elem: etree._Element) -> LogMessageNode:
    return LogMessageNode(
        message=_attr_expr(elem, "Message"),
        level=_parse_log_level(elem),
        display_name=_attr(elem, "DisplayName"),
    )


def _in_argument_property_expr(elem: etree._Element, prop_name: str) -> Expr:
    """`<X.PropName><InArgument x:TypeArguments="...">...</InArgument>
    </X.PropName>`形のプロパティを`Expr`へ変換する(知見115、`ui:
    ExcelReadRange.Range`で確認済み)。`InArgument`の内容は直接テキスト
    (`VbExpr`/生リテラル)か、ネストした`<Literal x:TypeArguments="..."
    Value="..." />`要素(属性`Value`、空文字列を含む)のいずれか。"""
    prop_elem = _find_property_element(elem, prop_name)
    if prop_elem is None:
        return None
    children = _direct_children(prop_elem)
    if not children:
        return None
    in_arg = children[0]
    nested = _direct_children(in_arg)
    if nested:
        value = _attr(nested[0], "Value")
        if value is not None and _split_tag(nested[0].tag)[1] == "Literal":
            return Literal(value)
        return _parse_expr(value) if value is not None else None
    return _parse_expr(in_arg.text)


def _parse_excel_read_range(elem: etree._Element) -> ExcelReadRangeNode:
    return ExcelReadRangeNode(
        sheet_name=_attr(elem, "SheetName") or "",
        range=_in_argument_property_expr(elem, "Range"),
        add_headers=_attr(elem, "AddHeaders"),
        data_table=_attr_expr(elem, "DataTable"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_excel_write_range(elem: etree._Element) -> ExcelWriteRangeNode:
    return ExcelWriteRangeNode(
        sheet_name=_attr(elem, "SheetName") or "",
        starting_cell=_attr(elem, "StartingCell"),
        add_headers=_attr(elem, "AddHeaders"),
        data_table=_attr_expr(elem, "DataTable"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_excel_append_range(elem: etree._Element) -> ExcelAppendRangeNode:
    return ExcelAppendRangeNode(
        sheet_name=_attr(elem, "SheetName") or "",
        data_table=_attr_expr(elem, "DataTable"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_read_range(elem: etree._Element) -> ReadRangeNode:
    return ReadRangeNode(
        workbook_path=_attr_expr(elem, "WorkbookPath")
        or _in_argument_property_expr(elem, "WorkbookPath"),
        sheet_name=_attr_expr(elem, "SheetName")
        or _in_argument_property_expr(elem, "SheetName"),
        range=_attr_expr(elem, "Range") or _in_argument_property_expr(elem, "Range"),
        add_headers=_attr_or_none(elem, "AddHeaders"),
        data_table=_attr_expr(elem, "DataTable"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_write_range(elem: etree._Element) -> WriteRangeNode:
    return WriteRangeNode(
        workbook_path=_attr_expr(elem, "WorkbookPath")
        or _in_argument_property_expr(elem, "WorkbookPath"),
        sheet_name=_attr_expr(elem, "SheetName")
        or _in_argument_property_expr(elem, "SheetName"),
        starting_cell=_attr_expr(elem, "StartingCell")
        or _in_argument_property_expr(elem, "StartingCell"),
        add_headers=_attr_or_none(elem, "AddHeaders"),
        data_table=_attr_expr(elem, "DataTable")
        or _in_argument_property_expr(elem, "DataTable"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_read_cell(elem: etree._Element) -> ReadCellNode:
    return ReadCellNode(
        workbook_path=_attr_expr(elem, "WorkbookPath")
        or _in_argument_property_expr(elem, "WorkbookPath"),
        sheet_name=_attr_expr(elem, "SheetName")
        or _in_argument_property_expr(elem, "SheetName"),
        cell=_attr_expr(elem, "Cell") or _in_argument_property_expr(elem, "Cell"),
        result=_attr_expr(elem, "Result") or _in_argument_property_expr(elem, "Result"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_write_cell(elem: etree._Element) -> WriteCellNode:
    return WriteCellNode(
        workbook_path=_attr_expr(elem, "WorkbookPath")
        or _in_argument_property_expr(elem, "WorkbookPath"),
        sheet_name=_attr_expr(elem, "SheetName")
        or _in_argument_property_expr(elem, "SheetName"),
        cell=_attr_expr(elem, "Cell") or _in_argument_property_expr(elem, "Cell"),
        text=_attr_expr(elem, "Text") or _in_argument_property_expr(elem, "Text"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_read_column(elem: etree._Element) -> ReadColumnNode:
    return ReadColumnNode(
        workbook_path=_attr_expr(elem, "WorkbookPath")
        or _in_argument_property_expr(elem, "WorkbookPath"),
        sheet_name=_attr_expr(elem, "SheetName")
        or _in_argument_property_expr(elem, "SheetName"),
        starting_cell=_attr_expr(elem, "StartingCell")
        or _in_argument_property_expr(elem, "StartingCell"),
        result=_attr_expr(elem, "Result") or _in_argument_property_expr(elem, "Result"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_read_row(elem: etree._Element) -> ReadRowNode:
    return ReadRowNode(
        workbook_path=_attr_expr(elem, "WorkbookPath")
        or _in_argument_property_expr(elem, "WorkbookPath"),
        sheet_name=_attr_expr(elem, "SheetName")
        or _in_argument_property_expr(elem, "SheetName"),
        starting_cell=_attr_expr(elem, "StartingCell")
        or _in_argument_property_expr(elem, "StartingCell"),
        result=_attr_expr(elem, "Result") or _in_argument_property_expr(elem, "Result"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_attach_window(elem: etree._Element) -> AttachWindowNode:
    body_elem = _find_property_element(elem, "Body")
    body = _unwrap_body_sequence(body_elem)
    return AttachWindowNode(
        selector=_attr_or_none(elem, "Selector"),
        body=body,
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_window_scope(elem: etree._Element) -> AttachWindowNode:
    """知見158: `ui:WindowScope`(`AttachWindow`と同義の別活動——`.Body`
    の構造は`ActivityAction`+`DelegateInArgument`、`OpenApplication`
    (知見154)と同じ抽出方法)。同じ`AttachWindowNode`を返す。"""
    body_elem = _find_property_element(elem, "Body")
    action = _find_activity_action(body_elem) if body_elem is not None else None
    body = _unwrap_body_sequence(action) if action is not None else []
    return AttachWindowNode(
        selector=_attr_or_none(elem, "Selector"),
        body=body,
        display_name=_attr(elem, "DisplayName"),
        application_window=_attr_expr(elem, "ApplicationWindow"),
        search_scope=_attr_expr(elem, "SearchScope"),
        timeout_ms=_attr_expr(elem, "TimeoutMS"),
        window=_attr_expr(elem, "Window"),
    )


def _parse_browser_scope(elem: etree._Element) -> AttachWindowNode:
    """知見161: `ui:BrowserScope`(「Attach Browser」、`WindowScope`
    (知見158)と同じ`ActivityAction`+`DelegateInArgument`構造の同義
    活動)。同じ`AttachWindowNode`を返す。"""
    body_elem = _find_property_element(elem, "Body")
    action = _find_activity_action(body_elem) if body_elem is not None else None
    body = _unwrap_body_sequence(action) if action is not None else []
    return AttachWindowNode(
        is_browser_scope=True,
        selector=_attr_or_none(elem, "Selector"),
        body=body,
        display_name=_attr(elem, "DisplayName"),
        search_scope=_attr_expr(elem, "SearchScope"),
        timeout_ms=_attr_expr(elem, "TimeoutMS"),
        browser=_attr_expr(elem, "Browser"),
        browser_type=_attr(elem, "BrowserType"),
        ui_browser=_attr_expr(elem, "UiBrowser"),
        continue_on_error=_attr_expr(elem, "ContinueOnError"),
    )


def _parse_modern_card_mode(elem: etree._Element, kind: str, *, web: bool) -> str | None:
    name = f"{kind}Mode"
    prop = _find_property_element(elem, name)
    if prop is None:
        return _attr_or_none(elem, name)
    if web:
        children = _direct_children(prop)
        if len(children) == 1 and _split_tag(children[0].tag)[1] == "InArgument":
            values = _direct_children(children[0])
            if not values:
                return (children[0].text or "").strip() or "(property element)"
            if len(values) == 1:
                value = values[0]
                if _split_tag(value.tag)[1] == "Literal" and _attr(value, "Value") is not None:
                    return _attr(value, "Value")
                if _split_tag(value.tag)[1] == "CSharpValue":
                    qualified = (value.text or "").strip()
                    if qualified.startswith(f"UiPath.UIAutomationNext.Enums.NApp{kind}Mode."):
                        return f"[{qualified}]"
        elif not children and (prop.text or "").strip():
            return prop.text.strip()
    return "(property element)"


def _parse_modern_application_card(elem: etree._Element) -> ModernApplicationCardNode:
    """起動情報は TargetApp の属性と InArgument から取り出す(知見292)。
    空の InArgument は未設定扱いとし、未対応の式形は起動を止める。
    段階Aのカード直下 Selector/FilePath もフォールバックとして扱う。
    """
    body_elem = _find_property_element(elem, "Body")
    action = _find_activity_action(body_elem) if body_elem is not None else None
    body = _unwrap_body_sequence(action) if action is not None else []
    target_app_prop = _find_property_element(elem, "TargetApp")
    target = next(
        (child for child in _direct_children(target_app_prop) if _split_tag(child.tag)[1] == "TargetApp"),
        None,
    ) if target_app_prop is not None else None
    unsupported = []
    if target_app_prop is not None and target is None:
        unsupported.append("TargetApp structure")

    def target_value(name: str) -> Expr:
        if target is None:
            return None
        value = _attr_expr(target, name) or _in_argument_property_expr(target, name)
        if value is None and _modern_argument_is_bound(target, name):
            unsupported.append(f"TargetApp.{name} expression")
        return value

    selector_value = target_value("Selector")
    selector = _attr_or_none(elem, "Selector")
    if selector is None and isinstance(selector_value, Literal):
        selector = selector_value.value
    file_path = target_value("FilePath") or _attr_expr(elem, "FilePath")
    url = target_value("Url")
    arguments = target_value("Arguments")
    working_directory = target_value("WorkingDirectory")
    for name in ("InUiElement", "OutUiElement", "ContinueOnError", "ResizeWindow"):
        if _modern_argument_is_bound(elem, name):
            unsupported.append(name)
    for name in ("IsIncognito", "WebDriverMode"):
        if (
            _attr_or_none(elem, name) not in (None, "False")
            or _find_property_element(elem, name) is not None
        ):
            unsupported.append(name)
    browser_type = _attr_or_none(target, "BrowserType") if target is not None else None
    web = is_web_selector(selector) or (
        not is_window_selector(selector) and (browser_type is not None or url is not None)
    )
    open_mode = _parse_modern_card_mode(elem, "Open", web=web)
    close_mode = _parse_modern_card_mode(elem, "Close", web=web)
    return ModernApplicationCardNode(
        display_name=_attr(elem, "DisplayName"),
        attach_mode=_attr_or_none(elem, "AttachMode"),
        open_mode=open_mode,
        close_mode=close_mode,
        selector=selector,
        file_path=file_path,
        url=url,
        browser_type=browser_type,
        arguments=arguments,
        working_directory=working_directory,
        unsupported_launch_options=unsupported,
        web_interaction_mode=_web_interaction_mode(elem) if web else None,
        timeout=_attr_expr(elem, "Timeout") or _in_argument_property_expr(elem, "Timeout"),
        body=body,
    )


def _parse_open_application(elem: etree._Element) -> OpenApplicationNode:
    body_elem = _find_property_element(elem, "Body")
    action = _find_activity_action(body_elem) if body_elem is not None else None
    body = _unwrap_body_sequence(action) if action is not None else []
    return OpenApplicationNode(
        file_name=_attr_expr(elem, "FileName"),
        selector=_attr_or_none(elem, "Selector"),
        arguments=_attr_expr(elem, "Arguments"),
        working_directory=_attr_expr(elem, "WorkingDirectory"),
        application_window=_attr_expr(elem, "ApplicationWindow"),
        timeout_ms=_attr_expr(elem, "TimeoutMS"),
        continue_on_error=_attr_expr(elem, "ContinueOnError"),
        body=body,
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_start_process(elem: etree._Element) -> StartProcessNode:
    return StartProcessNode(
        file_name=_attr_expr(elem, "FileName") or _in_argument_property_expr(elem, "FileName"),
        arguments=_attr_expr(elem, "Arguments") or _in_argument_property_expr(elem, "Arguments"),
        working_directory=_attr_expr(elem, "WorkingDirectory")
        or _in_argument_property_expr(elem, "WorkingDirectory"),
        execution_type=_attr_or_none(elem, "ExecutionType"),
        timeout=_attr_expr(elem, "Timeout"),
        continue_on_error=_attr_expr(elem, "ContinueOnError"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_open_browser(elem: etree._Element) -> OpenBrowserNode:
    body_elem = _find_property_element(elem, "Body")
    action = _find_activity_action(body_elem) if body_elem is not None else None
    body = _unwrap_body_sequence(action) if action is not None else []
    return OpenBrowserNode(
        url=_attr_expr(elem, "Url"),
        browser_type=_attr(elem, "BrowserType"),
        hidden=_attr_expr(elem, "Hidden"),
        new_session=_attr_expr(elem, "NewSession"),
        private=_attr_expr(elem, "Private"),
        ui_browser=_attr_expr(elem, "UiBrowser"),
        communication_method=_attr_expr(elem, "CommunicationMethod"),
        body=body,
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_excel_application_scope(elem: etree._Element) -> ExcelApplicationScopeNode:
    body_elem = _find_property_element(elem, "Body")
    action = _find_activity_action(body_elem) if body_elem is not None else None
    scope_var = "ExcelWorkbookScope"
    body: list[Node] = []
    if action is not None:
        arg_elem = _find_property_element(action, "Argument")
        if arg_elem is not None:
            for d in _direct_children(arg_elem):
                scope_var = _attr(d, "Name") or scope_var
        body = _unwrap_body_sequence(action)
    return ExcelApplicationScopeNode(
        workbook_path=_attr(elem, "WorkbookPath") or "", scope_var=scope_var, body=body
    )


def _parse_word_application_scope(elem: etree._Element) -> WordApplicationScopeNode:
    """知見121: `ui:WordApplicationScope`。`_parse_excel_application_scope`
    と完全に同じ構造パーサー(`ActivityAction`+`DelegateInArgument`)。

    知見258: ファイルパス属性名は`FileName`(`UI_NS`配下の実機
    ground-truthで確認済み)/`FilePath`(`WORD_NS`配下の実機2件で確認済み)
    の両方が実在する——属性名自体は名前空間と1:1に対応するとは限らない
    ため、どちらの名前空間でディスパッチされても両方の属性名を試す。"""
    body_elem = _find_property_element(elem, "Body")
    action = _find_activity_action(body_elem) if body_elem is not None else None
    scope_var = "WordDocumentScope"
    body: list[Node] = []
    if action is not None:
        arg_elem = _find_property_element(action, "Argument")
        if arg_elem is not None:
            for d in _direct_children(arg_elem):
                scope_var = _attr(d, "Name") or scope_var
        body = _unwrap_body_sequence(action)
    return WordApplicationScopeNode(
        file_name=_attr(elem, "FileName") or _attr(elem, "FilePath") or "",
        scope_var=scope_var,
        body=body,
    )


def _parse_power_point_application_scope(
    elem: etree._Element,
) -> PowerPointApplicationScopeNode:
    """知見274: `ui:PowerPointApplicationScope`。`_parse_word_application_
    scope`と同じ構造パーサー(`ActivityAction`+`DelegateInArgument`)
    だが、ファイルパス属性(`PresentationPath`)は実機で動的式の実例が
    無いため`WordApplicationScopeNode.file_name`と同じ判断で`_attr`
    (プレーン文字列)のまま。"""
    body_elem = _find_property_element(elem, "Body")
    action = _find_activity_action(body_elem) if body_elem is not None else None
    scope_var = "PowerPointPresentationScope"
    body: list[Node] = []
    if action is not None:
        arg_elem = _find_property_element(action, "Argument")
        if arg_elem is not None:
            for d in _direct_children(arg_elem):
                scope_var = _attr(d, "Name") or scope_var
        body = _unwrap_body_sequence(action)
    return PowerPointApplicationScopeNode(
        presentation_path=_attr(elem, "PresentationPath") or "",
        scope_var=scope_var,
        password=_attr_expr(elem, "Password"),
        create_if_not_exists=_attr_or_none(elem, "CreateIfNotExists"),
        auto_save=_attr_or_none(elem, "AutoSave"),
        template_path=_attr_expr(elem, "TemplatePath"),
        body=body,
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_find_and_replace_text_in_presentation(
    elem: etree._Element,
) -> FindAndReplaceTextInPresentationNode:
    return FindAndReplaceTextInPresentationNode(
        presentation=_attr_expr(elem, "Presentation"),
        search_for=_attr_expr(elem, "SearchFor"),
        replace_with=_attr_expr(elem, "ReplaceWith"),
        match_case=_attr_or_none(elem, "MatchCase"),
        whole_words_only=_attr_or_none(elem, "WholeWordsOnly"),
        number_of_replacements=_attr_expr(elem, "NumberOfReplacements"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_insert_text_in_presentation(elem: etree._Element) -> InsertTextInPresentationNode:
    return InsertTextInPresentationNode(
        presentation=_attr_expr(elem, "Presentation"),
        shape_name=_attr_expr(elem, "ShapeName"),
        slide_index=_attr_expr(elem, "SlideIndex"),
        text=_attr_expr(elem, "Text"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_save_presentation_file_as(elem: etree._Element) -> SavePresentationFileAsNode:
    return SavePresentationFileAsNode(
        presentation=_attr_expr(elem, "Presentation"),
        file_path=_attr_expr(elem, "FilePath"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_insert_slide(elem: etree._Element) -> InsertSlideNode:
    return InsertSlideNode(
        presentation=_attr_expr(elem, "Presentation"),
        insert_type=_attr_or_none(elem, "InsertType"),
        layout_name=_attr_expr(elem, "LayoutName"),
        slide_master_name=_attr_or_none(elem, "SlideMasterName"),
        inserted_at_position=_attr_expr(elem, "InsertedAtPosition")
        or _in_argument_property_expr(elem, "InsertedAtPosition"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_delete_slide(elem: etree._Element) -> DeleteSlideNode:
    return DeleteSlideNode(
        presentation=_attr_expr(elem, "Presentation"),
        delete_position=_attr_expr(elem, "DeletePosition"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_word_replace_text(elem: etree._Element) -> WordReplaceTextNode:
    return WordReplaceTextNode(
        search=_attr_expr(elem, "Search"),
        replace=_attr_expr(elem, "Replace"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_word_append_text(elem: etree._Element) -> WordAppendTextNode:
    return WordAppendTextNode(
        text=_attr_expr(elem, "Text") or _in_argument_property_expr(elem, "Text"),
        new_line=_attr_or_none(elem, "NewLine"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_word_save_as(elem: etree._Element) -> WordSaveAsNode:
    return WordSaveAsNode(
        file_path=_attr_expr(elem, "FilePath")
        or _in_argument_property_expr(elem, "FilePath"),
        save_as_file_type=_attr_or_none(elem, "SaveAsFileType"),
        replace_existing=_attr_or_none(elem, "ReplaceExisting"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_word_read_text(elem: etree._Element) -> WordReadTextNode:
    return WordReadTextNode(
        text=_attr_expr(elem, "Text") or _in_argument_property_expr(elem, "Text"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_word_add_image(elem: etree._Element) -> WordAddImageNode:
    return WordAddImageNode(
        image_path=_attr_expr(elem, "ImagePath")
        or _in_argument_property_expr(elem, "ImagePath"),
        insert_relative_to=_attr_or_none(elem, "InsertRelativeTo"),
        position=_attr_or_none(elem, "Position"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_word_insert_data_table(elem: etree._Element) -> WordInsertDataTableNode:
    return WordInsertDataTableNode(
        data_table=_attr_expr(elem, "DataTable")
        or _in_argument_property_expr(elem, "DataTable"),
        insert_relative_to=_attr_or_none(elem, "InsertRelativeTo"),
        position=_attr_or_none(elem, "Position"),
        text=_attr_expr(elem, "Text") or _in_argument_property_expr(elem, "Text"),
        occurrence=_attr_or_none(elem, "Occurrence"),
        occurrence_index=_attr_expr(elem, "OccurrenceIndex"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_word_replace_picture(elem: etree._Element) -> WordReplacePictureNode:
    return WordReplacePictureNode(
        picture_alt_text=_attr_expr(elem, "PictureAltText")
        or _in_argument_property_expr(elem, "PictureAltText"),
        picture_path=_attr_expr(elem, "PicturePath")
        or _in_argument_property_expr(elem, "PicturePath"),
        display_name=_attr(elem, "DisplayName"),
    )


_SEND_OUTLOOK_MAIL_KNOWN_ATTRS = {
    "To", "Subject", "Body", "Cc", "Bcc", "Importance", "Sensitivity", "IsBodyHtml", "IsDraft",
}


def _parse_send_outlook_mail(elem: etree._Element) -> SendOutlookMailNode:
    """知見98: `Cc`/`Bcc`/`Importance`/`Sensitivity`/`IsBodyHtml`/`IsDraft`も
    `To`/`Subject`/`Body`と同じく専用フィールドへ昇格する。`Files`
    (`scg:List`プロパティ要素、実機フィクスチャでは`Capacity="0"`で子要素
    なし)は1件以上のエントリを持つかどうかだけを記録する(知見96の
    `HttpClient.Headers`と同じ理由——populated時の実直列化形は未確認)。"""
    extra = {
        k: v for k, v in elem.attrib.items() if _split_tag(k)[1] not in _SEND_OUTLOOK_MAIL_KNOWN_ATTRS
    }
    has_populated_files = False
    files_elem = _find_property_element(elem, "Files")
    if files_elem is not None:
        for list_elem in _direct_children(files_elem):
            if _direct_children(list_elem):
                has_populated_files = True
    return SendOutlookMailNode(
        to=_attr_expr(elem, "To"),
        subject=_attr_expr(elem, "Subject"),
        body=_attr_expr(elem, "Body"),
        cc=_attr_expr(elem, "Cc"),
        bcc=_attr_expr(elem, "Bcc"),
        importance=_attr(elem, "Importance"),
        sensitivity=_attr(elem, "Sensitivity"),
        is_body_html=_attr(elem, "IsBodyHtml"),
        is_draft=_attr(elem, "IsDraft"),
        has_populated_files=has_populated_files,
        extra_attrs=extra,
    )


def _parse_get_outlook_mail_messages(elem: etree._Element) -> GetOutlookMailMessagesNode:
    """知見120: `ui:GetOutlookMailMessages`。"""
    return GetOutlookMailMessagesNode(
        messages=_attr_expr(elem, "Messages"),
        account=_attr_expr(elem, "Account"),
        filter=_attr_expr(elem, "Filter"),
        mail_folder=_attr(elem, "MailFolder"),
        get_attachments=_attr(elem, "GetAttachements"),
        mark_as_read=_attr(elem, "MarkAsRead"),
        only_unread_messages=_attr(elem, "OnlyUnreadMessages"),
        top=_attr_expr(elem, "Top"),
        timeout_ms=_attr_expr(elem, "TimeoutMS"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_get_imap_mail_messages(elem: etree._Element) -> GetIMAPMailMessagesNode:
    return GetIMAPMailMessagesNode(
        messages=_attr_expr(elem, "Messages") or _in_argument_property_expr(elem, "Messages"),
        server=_attr_expr(elem, "Server") or _in_argument_property_expr(elem, "Server"),
        port=_attr_expr(elem, "Port") or _in_argument_property_expr(elem, "Port"),
        email=_attr_expr(elem, "Email") or _in_argument_property_expr(elem, "Email"),
        password=_attr_expr(elem, "Password") or _in_argument_property_expr(elem, "Password"),
        secure_password=_attr_expr(elem, "SecurePassword")
        or _in_argument_property_expr(elem, "SecurePassword"),
        enable_ssl=_attr_or_none(elem, "EnableSSL"),
        secure_connection=_attr_or_none(elem, "SecureConnection"),
        mail_folder=_attr_expr(elem, "MailFolder") or _in_argument_property_expr(elem, "MailFolder"),
        top=_attr_expr(elem, "Top") or _in_argument_property_expr(elem, "Top"),
        mark_as_read=_attr_or_none(elem, "MarkAsRead"),
        only_unread_messages=_attr_or_none(elem, "OnlyUnreadMessages"),
        delete_messages=_attr_or_none(elem, "DeleteMessages"),
        order_by_date=_attr_or_none(elem, "OrderByDate"),
        timeout_ms=_attr_expr(elem, "TimeoutMS"),
        client_name=_attr_expr(elem, "ClientName"),
        client_version=_attr_expr(elem, "ClientVersion"),
        filter_expression=_attr_expr(elem, "FilterExpression"),
        use_oauth=_attr_expr(elem, "UseOAuth"),
        ignore_crl=_attr_or_none(elem, "IgnoreCRL"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_get_pop3_mail_messages(elem: etree._Element) -> GetPOP3MailMessagesNode:
    return GetPOP3MailMessagesNode(
        messages=_attr_expr(elem, "Messages") or _in_argument_property_expr(elem, "Messages"),
        server=_attr_expr(elem, "Server") or _in_argument_property_expr(elem, "Server"),
        port=_attr_expr(elem, "Port") or _in_argument_property_expr(elem, "Port"),
        email=_attr_expr(elem, "Email") or _in_argument_property_expr(elem, "Email"),
        password=_attr_expr(elem, "Password") or _in_argument_property_expr(elem, "Password"),
        secure_password=_attr_expr(elem, "SecurePassword")
        or _in_argument_property_expr(elem, "SecurePassword"),
        enable_ssl=_attr_or_none(elem, "EnableSSL"),
        secure_connection=_attr_or_none(elem, "SecureConnection"),
        top=_attr_expr(elem, "Top") or _in_argument_property_expr(elem, "Top"),
        delete_messages=_attr_or_none(elem, "DeleteMessages"),
        timeout_ms=_attr_expr(elem, "TimeoutMS"),
        use_oauth=_attr_expr(elem, "UseOAuth"),
        ignore_crl=_attr_or_none(elem, "IgnoreCRL"),
        connection_mode=_attr_or_none(elem, "ConnectionMode"),
        use_is_connection=_attr_or_none(elem, "UseISConnection"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_save_mail_attachments(elem: etree._Element) -> SaveMailAttachmentsNode:
    return SaveMailAttachmentsNode(
        message=_attr_expr(elem, "Message") or _in_argument_property_expr(elem, "Message"),
        folder_path=_attr_expr(elem, "FolderPath")
        or _in_argument_property_expr(elem, "FolderPath"),
        exclude_inline_attachments=_attr_or_none(elem, "ExcludeInlineAttachments"),
        overwrite_existing=_attr_or_none(elem, "OverwriteExisting"),
        attachments=_attr_expr(elem, "Attachments")
        or _in_argument_property_expr(elem, "Attachments"),
        display_name=_attr(elem, "DisplayName"),
    )


def _parse_mark_mail_as_read_x(elem: etree._Element) -> MarkMailAsReadXNode:
    return MarkMailAsReadXNode(
        display_name=_attr(elem, "DisplayName"),
        mail_message=_attr_expr(elem, "MailMessage")
        or _in_argument_property_expr(elem, "MailMessage"),
        mark_as=_attr(elem, "MarkAs"),
    )


def _parse_delete_mail_x(elem: etree._Element) -> DeleteMailXNode:
    return DeleteMailXNode(
        display_name=_attr(elem, "DisplayName"),
        mail_message=_attr_expr(elem, "MailMessage")
        or _in_argument_property_expr(elem, "MailMessage"),
    )


def _parse_move_mail_x(elem: etree._Element) -> MoveMailXNode:
    return MoveMailXNode(
        display_name=_attr(elem, "DisplayName"),
        mail_message=_attr_expr(elem, "MailMessage")
        or _in_argument_property_expr(elem, "MailMessage"),
        mail_folder=_attr_expr(elem, "MailFolder")
        or _in_argument_property_expr(elem, "MailFolder"),
    )


def _parse_send_mail(elem: etree._Element) -> SendMailNode:
    """知見116: `ui:SendMail`(DisplayName「Send SMTP Mail Message」/
    「Send SMTP Email」)。`Files`のpopulated判定は`_parse_send_outlook_mail`
    と同じロジック(知見75・92〜95)。"""
    has_populated_files = False
    files_elem = _find_property_element(elem, "Files")
    if files_elem is not None:
        for list_elem in _direct_children(files_elem):
            if _direct_children(list_elem):
                has_populated_files = True
    return SendMailNode(
        to=_attr_expr(elem, "To"),
        cc=_attr_expr(elem, "Cc"),
        bcc=_attr_expr(elem, "Bcc"),
        subject=_attr_expr(elem, "Subject"),
        body=_attr_expr(elem, "Body"),
        is_body_html=_attr(elem, "IsBodyHtml"),
        email=_attr_expr(elem, "Email"),
        password=_attr_expr(elem, "Password"),
        server=_attr_expr(elem, "Server"),
        port=_attr_expr(elem, "Port"),
        enable_ssl=_attr(elem, "EnableSSL"),
        secure_connection=_attr(elem, "SecureConnection"),
        from_=_attr_expr(elem, "From"),
        name=_attr_expr(elem, "Name"),
        reply_to=_attr_expr(elem, "ReplyTo"),
        use_oauth=_attr(elem, "UseOAuth"),
        mail_message=_attr_expr(elem, "MailMessage"),
        continue_on_error=_attr_expr(elem, "ContinueOnError"),
        timeout_ms=_attr_expr(elem, "TimeoutMS"),
        has_populated_files=has_populated_files,
        display_name=_attr(elem, "DisplayName"),
    )


_HTTP_CLIENT_FALLBACK_COLLECTION_PROPS = ("Cookies", "Parameters", "UrlSegments", "Attachments")


def _xkey_dict_entries(prop_elem: etree._Element | None) -> dict[str, Expr]:
    """`x:Key`付き辞書エントリの共通パーサー(知見104で`ui:HttpClient.
    Headers`向けに実装、知見114で`ui:ExecuteQuery`/`ui:ExecuteNonQuery`の
    `Parameters`にも再利用——同じ`scg:Dictionary`/`x:Key`直列化パターンが
    複数の活動で共有されているため)。

    知見104: 空の場合は`<scg:Dictionary x:TypeArguments="x:String,
    InArgument(x:String)" />`(子要素なしの自己終了タグ)だが、populated時は
    この`scg:Dictionary`ラッパー自体が無くなり、各エントリが直接の子
    `<InArgument x:Key="...">`になる——値は直接テキスト形
    (`<InArgument x:Key="content-Type">application/json</InArgument>`、
    `VamsiyadavChakka/OrchestratorAPI-s`の実例)とネストした`<Literal>`
    子要素形(`<InArgument x:Key="Content-Type"><Literal>text/plain
    </Literal></InArgument>`、`vajrang-b/UiPathIn30Days`の実例)の両方が
    実在するため、両対応する。"""
    if prop_elem is None:
        return {}
    entries: dict[str, Expr] = {}
    for child in _direct_children(prop_elem):
        key = _attr(child, "Key", X_NS) or _attr(child, "Key")
        if key is None:
            continue
        nested = _direct_children(child)
        text = nested[0].text if nested else child.text
        entries[key] = _parse_expr(text)
    return entries


def _parse_http_client(elem: etree._Element) -> HttpClientNode:
    """知見96: `Body`/`TimeoutMS`も`EndPoint`/`Method`と同じく専用フィールドへ
    昇格する(それまでは`extra_attrs`の生文字列止まりだった)。

    知見104: `Headers`は実際にpopulated時の直列化形を確認できたため
    `headers`フィールドへパースする。`Cookies`/`Parameters`/
    `UrlSegments`/`Attachments`(同じ`InArgument x:Key`形のはずだが、
    populated時の意味論——`Parameters`がクエリ文字列かフォームデータか等
    ——がまだ未確認)は引き続き「1件以上のエントリを持つかどうか」だけを
    `has_populated_collections`として記録し、中身のパースはしない
    (でっち上げ回避)。"""
    known = {"EndPoint", "Method", "Body", "TimeoutMS"}
    extra = {k: v for k, v in elem.attrib.items() if _split_tag(k)[1] not in known}
    headers = _xkey_dict_entries(_find_property_element(elem, "Headers"))
    has_populated = False
    for prop_name in _HTTP_CLIENT_FALLBACK_COLLECTION_PROPS:
        prop_elem = _find_property_element(elem, prop_name)
        if prop_elem is None:
            continue
        for dict_elem in _direct_children(prop_elem):
            if _direct_children(dict_elem):
                has_populated = True
    return HttpClientNode(
        endpoint=_attr_expr(elem, "EndPoint"),
        method=_attr(elem, "Method") or "GET",
        body=_attr_expr(elem, "Body"),
        timeout_ms=_attr(elem, "TimeoutMS"),
        headers=headers,
        has_populated_collections=has_populated,
        extra_attrs=extra,
    )


def _parse_download_file_from_url(elem: etree._Element) -> DownloadFileFromUrlNode:
    return DownloadFileFromUrlNode(
        display_name=_attr(elem, "DisplayName"),
        url=_attr_expr(elem, "Url") or _in_argument_property_expr(elem, "Url"),
        file_name=_attr_expr(elem, "FileName")
        or _in_argument_property_expr(elem, "FileName"),
        conflict_resolution=_attr_expr(elem, "ConflictResolution"),
        timeout=_attr_expr(elem, "Timeout"),
        user_agent_header=_attr_expr(elem, "UserAgentHeader"),
        response_attachment=_attr_expr(elem, "ResponseAttachment")
        or _in_argument_property_expr(elem, "ResponseAttachment"),
    )


_FLOW_NODE_LOCAL_NAMES = {"FlowStep", "FlowDecision", "FlowSwitch"}


def _flow_attr_reference(elem: etree._Element, attr_name: str) -> str | None:
    """`PropName="{x:Reference Name}"`(マークアップ拡張の属性値形、知見100
    で実機確認済み、例: `True="{x:Reference __ReferenceID0}"`)から`Name`を
    取り出す。該当しなければ`None`。"""
    raw = _attr(elem, attr_name)
    if raw is None:
        return None
    raw = raw.strip()
    if not (raw.startswith("{") and raw.endswith("}")):
        return None
    inner = raw[1:-1].strip()
    if not inner.startswith("x:Reference"):
        return None
    return inner[len("x:Reference"):].strip()


def _flow_make_placeholder(local_name: str) -> FlowStepNode | FlowDecisionNode | FlowSwitchNode:
    if local_name == "FlowDecision":
        return FlowDecisionNode(condition=None)
    if local_name == "FlowSwitch":
        return FlowSwitchNode(expression=None, type_arguments="")
    return FlowStepNode()


def _flow_prescan_names(root: etree._Element, name_to_node: dict[str, FlowNode]) -> None:
    """知見100: Flowchartのグラフは名前付きノード(`x:Name`)への`x:Reference`
    参照で循環・合流しうる——知見30がState Machine用に見込んでいた「名前→
    ノードのマップを先に構築してからx:Referenceを解決する2パス方式」を
    Flowchartでも採用する。1パス目は全体をブランケットに`iter()`で
    一度だけ走査し、`x:Name`を持つ`FlowStep`/`FlowDecision`/`FlowSwitch`
    要素それぞれに対し型だけ確定した空のプレースホルダを登録する——これに
    より2パス目で「まだ見ていない名前への前方参照」でも型を知らずに
    プレースホルダを作ってしまう(中身を誤った型で埋めることになる)
    心配が無くなる。"""
    for elem in root.iter():
        if not isinstance(elem.tag, str):  # XML comments / processing instructions: skipped
            continue
        _, local = _split_tag(elem.tag)
        if local not in _FLOW_NODE_LOCAL_NAMES:
            continue
        name = _attr(elem, "Name", X_NS) or _attr(elem, "Name")
        if name and name not in name_to_node:
            name_to_node[name] = _flow_make_placeholder(local)


def _resolve_flow_target(
    elem: etree._Element, prop_name: str, name_to_node: dict[str, FlowNode]
) -> FlowNode:
    """`elem`の`prop_name`プロパティ(`Next`/`True`/`False`)が指す先の
    `FlowNode`を解決する——知見100で確認した3つの直列化形(属性値形
    `{x:Reference Name}`、プロパティ要素+`<x:Reference>Name</x:Reference>`
    子要素形、プロパティ要素+ネストした本体定義形)のいずれにも対応する。
    本体定義形の場合、中身は(`_flow_prescan_names`で登録済みの)
    プレースホルダを返すだけで、実際の内容埋めは`_parse_flowchart`の
    ブランケット2パス目(`iter()`)がその要素を独立に処理する時に行う
    ——ここで再帰的にパースすると同じノードを2回処理してしまう。"""
    ref_name = _flow_attr_reference(elem, prop_name)
    if ref_name is not None:
        return name_to_node.get(ref_name)
    prop_elem = _find_property_element(elem, prop_name)
    if prop_elem is None:
        return None
    children = _direct_children(prop_elem)
    if not children:
        return None
    child = children[0]
    c_ns, c_local = _split_tag(child.tag)
    if (c_ns, c_local) == (X_NS, "Reference"):
        return name_to_node.get((child.text or "").strip())
    name = _attr(child, "Name", X_NS) or _attr(child, "Name")
    return name_to_node.get(name) if name else None


def _parse_flow_switch_arms(
    elem: etree._Element, name_to_node: dict[str, FlowNode]
) -> list[FlowSwitchArm]:
    """`FlowSwitch`の各ケース(`FlowSwitch`の直接の子、`x:Key`は知見21の
    UiPath本体`Switch`と同じ属性形、知見100で実機確認済み)と`Default`
    (`FlowSwitch.Default`プロパティ要素、知見40の`Switch.Default`と同じ
    規約)。ケースの対象が既に他所で本体定義済みのノードへの合流の場合、
    `<x:Reference x:Key="...">Name</x:Reference>`という形(実機未確認だが、
    他のプロパティでx:Keyを持つ要素への付与がXAML上可能なことから類推した
    防御的な対応——確実にクラッシュするよりは広く対応する)も扱う。"""
    arms: list[FlowSwitchArm] = []
    default_elem = _find_property_element(elem, "Default")
    if default_elem is not None:
        default_children = _direct_children(default_elem)
        if default_children:
            arms.append(FlowSwitchArm(key=None, node=_flow_node_from_element(
                default_children[0], name_to_node
            )))
    for child in _activity_children(elem):
        key = _attr(child, "Key", X_NS) or _attr(child, "Key")
        arms.append(FlowSwitchArm(key=key, node=_flow_node_from_element(child, name_to_node)))
    return arms


def _flow_node_from_element(elem: etree._Element, name_to_node: dict[str, FlowNode]) -> FlowNode:
    """直接の子要素から`FlowNode`を得る——`<x:Reference>Name</x:Reference>`
    (既に他所で本体定義済みのノードを指す)か、本体定義そのもの
    (`x:Name`で登録済みのプレースホルダを返す、中身の埋め込みは
    `_parse_flowchart`のブランケット2パス目が行う)かのいずれか。"""
    ns, local = _split_tag(elem.tag)
    if (ns, local) == (X_NS, "Reference"):
        return name_to_node.get((elem.text or "").strip())
    name = _attr(elem, "Name", X_NS) or _attr(elem, "Name")
    return name_to_node.get(name) if name else None


def _parse_flowchart(elem: etree._Element) -> FlowchartNode:
    """`<Flowchart>`(知見100、VM不使用——実際にStudioが保存した公開済み
    実機XAMLをGitHub上から直接確認して確定した直列化形)。

    `x:Name`付きの`FlowStep`/`FlowDecision`/`FlowSwitch`要素は文書中の
    どこに出現してもよい(`Flowchart.StartNode`の中、他ノードの`Next`/
    `True`/`False`/ケースの中、または`Flowchart`自身の直接の子として)
    ——2パス構成(`_flow_prescan_names`→本体埋め込み)でこれを扱う。
    本体埋め込みパスは`elem.iter()`でFlowchart全体を1回だけブランケット
    走査し、`FlowStep`/`FlowDecision`/`FlowSwitch`要素に出会うたびその
    プレースホルダへ中身を埋める——ネストの深さに関わらず各ノードが
    ちょうど1回だけ処理される(循環があっても`iter()`は単純な文書順
    走査なので無限ループしない)。
    """
    name_to_node: dict[str, FlowNode] = {}
    _flow_prescan_names(elem, name_to_node)

    for node_elem in elem.iter():
        if not isinstance(node_elem.tag, str):  # XML comments / processing instructions: skipped
            continue
        _, local = _split_tag(node_elem.tag)
        if local not in _FLOW_NODE_LOCAL_NAMES:
            continue
        name = _attr(node_elem, "Name", X_NS) or _attr(node_elem, "Name")
        if not name:
            continue
        target = name_to_node[name]
        if local == "FlowStep":
            assert isinstance(target, FlowStepNode)
            target.body = _parse_body(node_elem)
            target.next = _resolve_flow_target(node_elem, "Next", name_to_node)
        elif local == "FlowDecision":
            assert isinstance(target, FlowDecisionNode)
            target.condition = _attr_expr(node_elem, "Condition")
            target.true_branch = _resolve_flow_target(node_elem, "True", name_to_node)
            target.false_branch = _resolve_flow_target(node_elem, "False", name_to_node)
        else:  # FlowSwitch
            assert isinstance(target, FlowSwitchNode)
            target.expression = _attr_expr(node_elem, "Expression")
            target.type_arguments = (
                _attr(node_elem, "TypeArguments", X_NS) or _attr(node_elem, "TypeArguments") or ""
            )
            target.arms = _parse_flow_switch_arms(node_elem, name_to_node)

    start = _flow_start_node(elem, name_to_node)
    return FlowchartNode(variables=_parse_variables(elem), start=start)


def _flow_start_node(elem: etree._Element, name_to_node: dict[str, FlowNode]) -> FlowNode:
    """`Flowchart.StartNode`——中身がネストした本体定義か`<x:Reference>`か
    (知見100、両方の実例を確認済み)のいずれか。"""
    start_elem = _find_property_element(elem, "StartNode")
    if start_elem is None:
        return None
    children = _direct_children(start_elem)
    if not children:
        return None
    return _flow_node_from_element(children[0], name_to_node)


# (namespace_uri, local_name) -> パース関数。知見1〜36で実機確認済みの
# Tier1アクティビティ(design/uipath_transpiler_roadmap.md Phase 1決定)のみ
# 登録する。それ以外は`UnknownActivityNode`へフォールバックする。
_DISPATCH = {
    (WF_NS, "Sequence"): _parse_sequence,
    (EXCEL_BUSINESS_NS, "SequenceX"): _parse_sequence,
    (WF_NS, "Assign"): _parse_assign,
    (WF_NS, "If"): _parse_if,
    (WF_NS, "TryCatch"): _parse_try_catch,
    (WF_NS, "Switch"): _parse_switch,
    (WF_NS, "Parallel"): _parse_parallel,
    (WF_NS, "WriteLine"): _parse_write_line,
    (WF_NS, "Throw"): _parse_throw,
    (WF_NS, "Rethrow"): _parse_rethrow,
    (WF_NS, "TerminateWorkflow"): _parse_terminate_workflow,
    (UI_NS, "Delay"): _parse_delay,
    # System.Activities.Statements.Delay: Duration is InArgument<TimeSpan>, same as ui:Delay (Microsoft Learn).
    (WF_NS, "Delay"): _parse_delay,
    (UI_NS, "MessageBox"): _parse_message_box,
    (UI_NS, "InputDialog"): _parse_input_dialog,
    (UI_NS, "MultipleAssign"): _parse_multiple_assign,
    (UI_NS, "ForEach"): _parse_for_each,
    (UI_NS, "RepeatNumberOfTimesX"): _parse_repeat_number_of_times_x,
    (WF_NS, "ForEach"): _parse_for_each,
    (WF_NS, "ParallelForEach"): _parse_parallel_for_each,
    (UI_NS, "ForEachRow"): _parse_for_each_row,
    (UI_NS, "InterruptibleWhile"): _parse_while,
    (UI_NS, "InterruptibleDoWhile"): _parse_do_while,
    (UI_NS, "Break"): lambda elem: BreakNode(),
    (UI_NS, "Continue"): lambda elem: ContinueNode(),
    (UI_NS, "Return"): lambda elem: ReturnNode(display_name=_attr(elem, "DisplayName")),
    (UI_NS, "StartTimer"): lambda elem: StartTimerNode(
        timer=_attr_expr(elem, "Timer"), display_name=_attr(elem, "DisplayName")
    ),
    (UI_NS, "StopTimer"): lambda elem: StopTimerNode(
        timer=_attr_expr(elem, "Timer"), display_name=_attr(elem, "DisplayName")
    ),
    (UI_NS, "ResetTimer"): lambda elem: ResetTimerNode(
        timer=_attr_expr(elem, "Timer"), display_name=_attr(elem, "DisplayName")
    ),
    (UI_NS, "ResumeTimer"): lambda elem: ResumeTimerNode(
        timer=_attr_expr(elem, "Timer"), display_name=_attr(elem, "DisplayName")
    ),
    (UI_NS, "Beep"): lambda elem: BeepNode(display_name=_attr(elem, "DisplayName")),
    (UI_NS, "IfElseIfV2"): _parse_if_else_if_v2,
    (UI_NS, "AddLogFields"): _parse_add_log_fields,
    (UI_NS, "RemoveLogFields"): _parse_remove_log_fields,
    (UI_NS, "DeserializeJson"): _parse_deserialize_json,
    (UI_NS, "DeserializeJsonArray"): _parse_deserialize_json_array,
    (UI_NS, "Click"): _parse_click,
    (UI_NS, "Hover"): _parse_hover,
    (UI_NS, "Activate"): _parse_activate,
    (UI_NS, "Check"): _parse_check,
    (UI_NS, "Highlight"): _parse_highlight,
    (UI_NS, "CloseApplication"): _parse_close_application,
    (UI_NS, "CloseWindow"): _parse_close_window,
    (UI_NS, "MaximizeWindow"): _parse_maximize_window,
    (UI_NS, "MinimizeWindow"): _parse_minimize_window,
    (UI_NS, "RestoreWindow"): _parse_restore_window,
    (UI_NS, "GetProcesses"): _parse_get_processes,
    (UI_NS, "KillProcess"): _parse_kill_process,
    (UI_NS, "AddDataRow"): _parse_add_data_row,
    (UI_NS, "RemoveDataRow"): _parse_remove_data_row,
    (UI_NS, "GetRowItem"): _parse_get_row_item,
    (UI_NS, "UpdateRowItem"): _parse_update_row_item,
    (UI_NS, "ClearDataTable"): _parse_clear_data_table,
    (UI_NS, "OutputDataTable"): _parse_output_data_table,
    (UI_NS, "ExtractData"): _parse_extract_data,
    (UI_NS, "AddDataColumn"): _parse_add_data_column,
    (UI_NS, "RemoveDataColumn"): _parse_remove_data_column,
    (UI_NS, "ReadCsvFile"): _parse_read_csv_file,
    (UI_NS, "ReadPDFText"): _parse_read_pdf_text,
    (PDF_NS, "GetPDFPageCount"): _parse_get_pdf_page_count,
    (PDF_NS, "ExtractPDFPageRange"): _parse_extract_pdf_page_range,
    (PDF_NS, "JoinPDF"): _parse_join_pdf,
    (PDF_NS, "ExportPDFPageAsImage"): _parse_export_pdf_page_as_image,
    (PDF_NS, "ExtractImagesFromPDF"): _parse_extract_images_from_pdf,
    (COMPRESSION_NS, "ExtractFiles"): _parse_extract_files,
    (COMPRESSION_NS, "CompressFiles"): _parse_compress_files,
    (PDF_NS, "ManagePDFPassword"): _parse_manage_pdf_password,
    (UI_NS, "WriteCsvFile"): _parse_write_csv_file,
    (UI_NS, "AppendCsvFile"): _parse_append_csv_file,
    (UI_NS, "DeserializeXml"): _parse_deserialize_xml,
    (UI_NS, "ExecuteXPath"): _parse_execute_xpath,
    (UI_NS, "GetXMLNodeAttributes"): _parse_get_xml_node_attributes,
    (UI_NS, "InvokePowerShell"): _parse_invoke_powershell,
    (UI_NS, "InvokeVBScript"): _parse_invoke_vbscript,
    (UI_NS, "RetryScope"): _parse_retry_scope,
    (UI_NS, "MoveFile"): _parse_move_file,
    (UI_NS, "CopyFolderX"): _parse_copy_folder_x,
    (UI_NS, "MoveFolderX"): _parse_move_folder_x,
    (UI_NS, "PathExists"): _parse_path_exists,
    (UI_NS, "FileExistsX"): _parse_file_exists_x,
    (UI_NS, "FolderExistsX"): _parse_folder_exists_x,
    (UI_NS, "DeleteFileX"): _parse_delete_file,
    (UI_NS, "DeleteFolderX"): _parse_delete_folder,
    (UI_NS, "ForEachFileX"): _parse_for_each_file,
    (UI_NS, "ForEachFolderX"): _parse_for_each_folder,
    (UI_NS, "RenameFileX"): _parse_rename_file,
    (UI_NS, "RenameFolderX"): _parse_rename_folder,
    (UI_NS, "CreateFile"): _parse_create_file,
    (UI_NS, "GetOCRText"): _parse_get_ocr_text,
    (UI_NS, "ReadPDFWithOCR"): _parse_read_pdf_with_ocr,
    (UI_NS, "SaveImage"): _parse_save_image,
    (UI_NS, "TakeScreenshot"): _parse_take_screenshot,
    (UI_NS, "LoadImage"): _parse_load_image,
    (UI_NS, "LookupDataTable"): _parse_lookup_data_table,
    (UI_NS, "SortDataTable"): _parse_sort_data_table,
    (UI_NS, "FilterDataTable"): _parse_filter_data_table,
    (UI_NS, "JoinDataTables"): _parse_join_data_tables,
    (UI_NS, "RemoveDuplicateRows"): _parse_remove_duplicate_rows,
    (UI_NS, "CloseTab"): _parse_close_tab,
    (UI_NS, "RefreshBrowser"): _parse_refresh_browser,
    (UI_NS, "GoBack"): _parse_go_back,
    (UI_NS, "NavigateTo"): _parse_navigate_to,
    (UI_NS, "SetFocus"): _parse_activate,
    (UI_NS, "TypeInto"): _parse_type_into,
    (UI_NS, "TypeSecureText"): _parse_type_secure_text,
    (UI_NS, "SendHotkey"): _parse_send_hotkey,
    (UI_NS, "GetText"): _parse_get_text,
    (UI_NS, "GetFullText"): _parse_get_full_text,
    (UI_NS, "GetValue"): _parse_get_value,
    (UI_NS, "GenerateDataTable"): _parse_generate_data_table,
    (UI_NS, "GetAttribute"): _parse_get_attribute,
    (UI_NS, "GetPassword"): _parse_get_password,
    (UI_NS, "GetSecureCredential"): _parse_get_secure_credential,
    (UI_NS, "AddCredential"): _parse_add_credential,
    (UI_NS, "RequestCredential"): _parse_request_credential,
    (UI_NS, "SelectFile"): _parse_select_file,
    (UI_NS, "SelectFolder"): _parse_select_folder,
    (UI_NS, "SelectItem"): _parse_select_item,
    (UI_NS, "SelectMultipleItems"): _parse_select_multiple_items,
    (UI_NS, "UiElementExists"): _parse_ui_element_exists,
    (UI_NS, "WaitUiElementAppear"): _parse_wait_ui_element_appear,
    (UI_NS, "DatabaseConnect"): _parse_database_connect,
    (UI_NS, "DatabaseDisconnect"): _parse_database_disconnect,
    (UI_NS, "ExecuteQuery"): _parse_execute_query,
    (UI_NS, "ExecuteNonQuery"): _parse_execute_non_query,
    (UI_NS, "InsertDataTable"): _parse_insert_data_table,
    (UI_NS, "BulkInsert"): _parse_bulk_insert,
    (UI_NS, "DatabaseTransaction"): _parse_database_transaction,
    (SYSTEM_TEXT_NS, "ExtractText"): _parse_extract_text,
    (SYSTEM_TEXT_NS, "FindAndReplace"): _parse_find_and_replace,
    (SYSTEM_TEXT_NS, "ChangeCase"): _parse_change_case,
    (SYSTEM_TEXT_NS, "SplitText"): _parse_split_text,
    (SYSTEM_TEXT_NS, "CombineText"): _parse_combine_text,
    (SYSTEM_NS, "GetUsernamePasswordX"): _parse_get_username_password_x,
    (UI_NS, "GetLastDownloadedFile"): _parse_get_last_downloaded_file,
    (UI_NS, "CheckTrue"): _parse_check_true,
    (UI_NS, "CheckFalse"): _parse_check_false,
    (TESTING_NS, "VerifyExpression"): _parse_verify_expression,
    (TESTING_NS, "VerifyExpressionWithOperator"): _parse_verify_expression_with_operator,
    (UI_NS, "CreateDirectory"): _parse_create_directory,
    (UI_NS, "MergeDataTable"): _parse_merge_data_table,
    (UI_NS, "FormatValue"): _parse_format_value,
    (UI_NS, "InvokeWorkflowFile"): _parse_invoke_workflow_file,
    (UI_NS, "CopyFile"): _parse_copy_file,
    (UI_NS, "BuildDataTable"): _parse_build_data_table,
    (UI_NS, "AppendLine"): _parse_append_line,
    (UI_NS, "ReadTextFile"): _parse_read_text_file,
    (UI_NS, "WriteTextFile"): _parse_write_text_file,
    (UI_NS, "IsMatch"): _parse_is_match,
    (UI_NS, "Replace"): _parse_replace,
    (UI_NS, "Matches"): _parse_matches,
    (UI_NS, "TextToLeftRight"): _parse_text_to_left_right,
    (UI_NS, "GetEnvironmentVariable"): _parse_get_environment_variable,
    (UI_NS, "SetEnvironmentVariable"): _parse_set_environment_variable,
    (UI_NS, "GetEnvironmentFolder"): _parse_get_environment_folder,
    (UI_NS, "ModifyText"): _parse_modify_text,
    (UI_NS, "ModifyDate"): _parse_modify_date,
    (DATE_MODIFICATIONS_NS, "FindStartEndDateModification"): (
        _parse_find_start_end_date_modification
    ),
    (
        TEXT_MODIFICATIONS_NS,
        "FindAndReplaceTextModification",
    ): _parse_find_and_replace_text_modification,
    (TEXT_MODIFICATIONS_NS, "TrimTextModification"): _parse_trim_text_modification,
    (
        TEXT_MODIFICATIONS_NS,
        "ToUpperLowerTextModification",
    ): _parse_to_upper_lower_text_modification,
    (UI_NS, "InvokeCode"): _parse_invoke_code,
    (UI_NS, "SetToClipboard"): _parse_set_to_clipboard,
    (UI_NS, "GetFromClipboard"): _parse_get_from_clipboard,
    (UI_NS, "ExcelWriteCell"): _parse_excel_write_cell,
    (UI_NS, "ExcelReadCell"): _parse_excel_read_cell,
    (UI_NS, "ExcelGetWorkbookSheets"): _parse_excel_get_workbook_sheets,
    (UI_NS, "ExcelCopySheet"): _parse_excel_copy_sheet,
    (UI_NS, "Comment"): _parse_comment,
    (UI_NS, "CommentOut"): _parse_comment_out,
    (UI_NS, "LogMessage"): _parse_log_message,
    (UI_NS, "ExcelReadRange"): _parse_excel_read_range,
    (UI_NS, "ExcelWriteRange"): _parse_excel_write_range,
    (UI_NS, "ExcelAppendRange"): _parse_excel_append_range,
    (UI_NS, "ReadRange"): _parse_read_range,
    (UI_NS, "WriteRange"): _parse_write_range,
    (UI_NS, "ReadCell"): _parse_read_cell,
    (UI_NS, "WriteCell"): _parse_write_cell,
    (UI_NS, "ReadColumn"): _parse_read_column,
    (UI_NS, "ReadRow"): _parse_read_row,
    (UI_NS, "AttachWindow"): _parse_attach_window,
    (UI_NS, "WindowScope"): _parse_window_scope,
    (UI_NS, "BrowserScope"): _parse_browser_scope,
    (UIX_NS, "NApplicationCard"): _parse_modern_application_card,
    (UIX_NS, "NClick"): _parse_modern_click,
    (UIX_NS, "NTypeInto"): _parse_modern_type_into,
    (UIX_NS, "NGetText"): _parse_modern_get_text,
    (UIX_NS, "NHover"): _parse_modern_hover,
    (UIX_NS, "NKeyboardShortcuts"): _parse_modern_keyboard_shortcuts,
    (UIX_NS, "NSelectItem"): _parse_modern_select_item,
    (UIX_NS, "NCheckState"): _parse_modern_check_state,
    (UIX_NS, "NCheck"): _parse_modern_check,
    (UIX_NS, "NGetAttribute"): _parse_modern_get_attribute,
    (UIX_NS, "NGetAttributeGeneric"): _parse_modern_get_attribute_generic,
    (UIX_NS, "NExtractData"): _parse_modern_extract_data,
    (UIX_NS, "NNavigateBrowser"): _parse_modern_navigate_browser,
    (UIX_NS, "NGoToUrl"): _parse_modern_go_to_url,
    (UIX_NS, "NMouseScroll"): _parse_modern_mouse_scroll,
    (UIX_NS, "NSetText"): _parse_modern_set_text,
    (UI_NS, "OpenApplication"): _parse_open_application,
    (UI_NS, "StartProcess"): _parse_start_process,
    (UI_NS, "OpenBrowser"): _parse_open_browser,
    (UI_NS, "ExcelApplicationScope"): _parse_excel_application_scope,
    (UI_NS, "WordApplicationScope"): _parse_word_application_scope,
    (UI_NS, "PowerPointApplicationScope"): _parse_power_point_application_scope,
    (UI_NS, "FindAndReplaceTextInPresentation"): (
        _parse_find_and_replace_text_in_presentation
    ),
    (UI_NS, "InsertTextInPresentation"): _parse_insert_text_in_presentation,
    (UI_NS, "SavePresentationFileAs"): _parse_save_presentation_file_as,
    (UI_NS, "InsertSlide"): _parse_insert_slide,
    (UI_NS, "DeleteSlide"): _parse_delete_slide,
    (UI_NS, "ReplaceTextInDocument"): _parse_word_replace_text,
    (UI_NS, "WordReplaceText"): _parse_word_replace_text,
    (WORD_NS, "WordApplicationScope"): _parse_word_application_scope,
    (WORD_NS, "WordReplaceText"): _parse_word_replace_text,
    (WORD_NS, "WordAppendText"): _parse_word_append_text,
    (WORD_NS, "WordSaveAs"): _parse_word_save_as,
    (WORD_NS, "WordReadText"): _parse_word_read_text,
    (WORD_NS, "WordAddImage"): _parse_word_add_image,
    (WORD_NS, "WordInsertDataTable"): _parse_word_insert_data_table,
    (WORD_NS, "WordReplacePicture"): _parse_word_replace_picture,
    (UI_NS, "SendOutlookMail"): _parse_send_outlook_mail,
    (UI_NS, "GetOutlookMailMessages"): _parse_get_outlook_mail_messages,
    (UI_NS, "GetIMAPMailMessages"): _parse_get_imap_mail_messages,
    (UI_NS, "GetPOP3MailMessages"): _parse_get_pop3_mail_messages,
    (UI_NS, "SaveMailAttachments"): _parse_save_mail_attachments,
    (MAIL_BUSINESS_NS, "MarkMailAsReadX"): _parse_mark_mail_as_read_x,
    (MAIL_BUSINESS_NS, "DeleteMailX"): _parse_delete_mail_x,
    (MAIL_BUSINESS_NS, "MoveMailX"): _parse_move_mail_x,
    (UI_NS, "SendMail"): _parse_send_mail,
    (UI_NS, "HttpClient"): _parse_http_client,
    (FILE_OPERATIONS_NS, "DownloadFileFromUrl"): _parse_download_file_from_url,
}


def parse_activity(elem: etree._Element) -> Node:
    """1つのアクティビティ要素を`uipath_dsl.types.Node`へ変換する。

    注意: `sap2010:WorkflowViewState.IdRef`属性の値(例: `"ForEach`1_1"`,
    `"Switch`1_1"`)にはWF標準のジェネリック型引数個数を表す`` `1``が付くが、
    これは**IdRef文字列内の命名規則であって、実際のXML要素タグ名には
    付かない**(`<ui:ForEach ...>`/`<Switch ...>`がそのままのタグ名)。
    """
    ns, local = _split_tag(elem.tag)
    handler = _DISPATCH.get((ns, local))
    if handler is not None:
        return handler(elem)
    return UnknownActivityNode(
        tag=f"{{{ns}}}{local}" if ns else local,
        display_name=_attr(elem, "DisplayName"),
        attrs=dict(elem.attrib),
    )


def _find_members(root: etree._Element) -> dict[str, str]:
    """`<x:Members><x:Property Name="..." Type="..." /></x:Members>`
    (知見12、ワークフロー引数宣言)。"""
    members_elem = None
    for child in _direct_children(root):
        _, local = _split_tag(child.tag)
        if local == "Members":
            members_elem = child
            break
    if members_elem is None:
        return {}
    args = {}
    for prop in _direct_children(members_elem):
        _, local = _split_tag(prop.tag)
        if local != "Property":
            continue
        name = _attr(prop, "Name")
        type_ = _attr(prop, "Type")
        if name:
            args[name] = type_ or ""
    return args


def _find_argument_defaults(root: etree._Element, arguments: dict[str, str]) -> dict[str, Expr | None]:
    """知見350: ルートの `this:Cls.arg="既定値"` 属性と `<this:Cls.arg><InArgument …>…</InArgument>` 要素。
    中身の無い `<InArgument />` と `{x:Null}` は既定値なし。読めない式(C# の CSharpValue)は None。"""
    cls = (_attr(root, "Class", X_NS) or "").rpartition(".")[2]

    def arg_name(key: str) -> str | None:
        ns, local = _split_tag(key)
        owner, _, name = local.rpartition(".")
        return name if ns and ns.startswith("clr-namespace:") and owner == cls and name in arguments else None

    defaults: dict[str, Expr | None] = {}
    for key, raw in root.attrib.items():
        name = arg_name(key)
        if name and raw.strip() != "{x:Null}":
            defaults[name] = _parse_expr(raw)
    for child in _direct_children(root):
        name = arg_name(child.tag)
        holders = _direct_children(child) if name else []
        if not holders:
            continue
        inner = _direct_children(holders[0])
        if not inner:
            if (holders[0].text or "").strip():
                defaults[name] = _parse_expr(holders[0].text)
        elif _split_tag(inner[0].tag)[1] == "Literal":
            value = _attr(inner[0], "Value")
            defaults[name] = Literal(value=inner[0].text or "" if value is None else value)
        elif _split_tag(inner[0].tag)[1] == "VisualBasicValue" and _attr(inner[0], "ExpressionText") is not None:
            defaults[name] = VbExpr(text=_attr(inner[0], "ExpressionText"))
        else:
            defaults[name] = None
    return defaults


_IDENT_OR_STRING_RE = re.compile(r'"[^"]*"|\b[A-Za-z_][A-Za-z0-9_]*\b')
_BRACKETED_VB_EXPR_RE = re.compile(r"^\[(.*)\]$", re.DOTALL)


def _collect_declared_identifier_names(root: etree._Element) -> dict[str, str]:
    """知見130(【重大、未解決】として記録): VB.NETは識別子の大文字小文字を
    区別しないため、ワークフロー引数(`<x:Members><x:Property Name="...">`)
    や`<Variable Name="...">`の宣言と、本体内での参照とで大文字小文字の
    表記が揺れていても.NETコンパイラ上は同じ名前として解決される——
    しかし本トランスパイラの`render_expr`/`_render_node`は識別子参照を
    XAML中のテキストのまま素通りさせる文脈自由な純粋関数のため、揺れを
    放置すると意味的に誤った(2つの別々の)Python識別子を生成してしまう
    (`TanMzCs2025/EDSAChallengeTania2025_AmazonProductSearchAndFilter`の
    実機XAMLで発見、`out_RequirementLanCur`宣言 vs
    `Out_RequirementLanCur`参照)。

    `render.py`に文脈(宣言済み名前の集合)を渡す仕組みを新設する本格的な
    「スコープ対応のコード生成アーキテクチャ」は見送り、その代わりに
    ワークフロー全体を1回走査して宣言済みの名前(ワークフロー引数+
    (深さを問わない)全ての`Variable`)を小文字キーで収集し、`[...]`で
    囲まれたVB式の属性値テキストを宣言時の表記へ正規化する軽量な前処理
    パスとして実装する——`render.py`・`uipath_codegen/__init__.py`は
    一切変更せず、`parse_workflow_file`の入口でXML木を書き換えるだけで
    済む(宣言順で最初に見つかった表記を正規名として採用、`Variable`の
    `Name`属性自体や`[...]`で囲まれていない生リテラル値は対象外)。"""
    canonical: dict[str, str] = {}
    for name in _find_members(root):
        if keyword.iskeyword(name):
            # 変数と違い、引数名は呼び出し元の Invoke Workflow File の引数キーでも
            # あるため、片側だけ改名できない。誤変換せず拒否する。
            raise ValueError(f"workflow argument named after a Python keyword is unsupported: {name!r}")
        canonical.setdefault(name.lower(), name)
    for elem in root.iter():
        if not isinstance(elem.tag, str):  # XML comments / processing instructions: skipped
            continue
        _, local = _split_tag(elem.tag)
        if local != "Variable":
            continue
        name = _attr(elem, "Name")
        if name:
            # VBでは合法でもPythonの予約語(`pass`等)と同じ変数名は生成コードが
            # 構文エラーになるため、`_`を付けた名前へ宣言ごと改名する。
            if keyword.iskeyword(name):
                elem.set("Name", f"{name}_")
            canonical.setdefault(name.lower(), f"{name}_" if keyword.iskeyword(name) else name)
    return canonical


def _normalize_vb_expr_identifier_case(text: str, canonical: dict[str, str]) -> str:
    """`text`(VB式、`[...]`の内側)中の識別子トークンを`canonical`の表記へ
    正規化する。文字列リテラル(`"..."`)の内側とメンバアクセスの`.`直後
    (`obj.Foo`の`Foo`)は対象外——後者はメソッド/プロパティ名であり変数名
    ではないため、たまたま宣言済み変数名と同じ文字列でも書き換えない。"""

    def repl(match: re.Match[str]) -> str:
        token = match.group(0)
        if token.startswith('"'):
            return token
        if match.start() > 0 and text[match.start() - 1] == ".":
            return token
        return canonical.get(token.lower(), token)

    return _IDENT_OR_STRING_RE.sub(repl, text)


def _normalize_identifier_case_in_tree(root: etree._Element, canonical: dict[str, str]) -> None:
    if not canonical:
        return
    for elem in root.iter():
        if not isinstance(elem.tag, str):  # XML comments / processing instructions: skipped
            continue
        for attr_name, value in list(elem.attrib.items()):
            m = _BRACKETED_VB_EXPR_RE.match(value)
            if m is None:
                continue
            normalized = _normalize_vb_expr_identifier_case(m.group(1), canonical)
            if normalized != m.group(1):
                elem.set(attr_name, f"[{normalized}]")
        # 知見130追記: `<OutArgument x:TypeArguments="...">[Expr]</OutArgument>`
        # のように、VB式が属性値ではなく要素のテキスト内容として直列化
        # される形(`Assign.To`/`.Value`で頻出)もある——属性値と同じ
        # `[...]`検出・正規化を要素テキストにも適用する。
        if elem.text is not None:
            m = _BRACKETED_VB_EXPR_RE.match(elem.text)
            if m is not None:
                normalized = _normalize_vb_expr_identifier_case(m.group(1), canonical)
                if normalized != m.group(1):
                    elem.text = f"[{normalized}]"


def parse_workflow_file(
    path: str | Path, *, object_repository: ObjectRepository | None = None
) -> WorkflowFile:
    """Parse a workflow, optionally using an explicit project-local repository."""
    token = _OBJECT_REPOSITORY.set(object_repository)
    try:
        return _parse_workflow_file(path)
    finally:
        _OBJECT_REPOSITORY.reset(token)


def _parse_workflow_file(path: str | Path) -> WorkflowFile:
    """`.xaml`ファイル1つをパースして`WorkflowFile`を返す公開エントリポイント。

    対象はProcessプロジェクトの通常ワークフロー(`x:Class`付き、ルートが
    `Sequence`、`Flowchart`、または StudioX の `SequenceX`)のみ。
    Libraryの`ActivityBuilder`形(知見26)・State Machineはv1スコープ外で、
    このパーサーも未対応(遭遇すると`ValueError`)。
    """
    try:
        # 実機XAML(`<!-- -->`コメント入り)ではコメントノードの`tag`が文字列で
        # なく、`_split_tag`等の全走査がAttributeErrorで落ちるため読込時に捨てる。
        tree = etree.parse(str(path), etree.XMLParser(remove_comments=True, remove_pis=True))
    except etree.XMLSyntaxError as exc:
        # 知見132: `xmlns:mv="clr-namespace:Microsoft.VisualBasic;assembly=
        # Microsoft.VisualBasic, Version=10.0.0.0, Culture=neutral,
        # PublicKeyToken=..."`のような、アセンブリ完全修飾名を含む
        # `clr-namespace`形のxmlns値(`mnsy1/UiPath_ACMEVerifyAccountPositions`
        # の実機XAML、REFrameworkの`RetryCurrentTransaction.xaml`で発見
        # ——REFramework系の多数の実プロジェクトで共通して使われる極めて
        # 典型的なファイル)に対し、libxml2が「valid URIではない」と過剰に
        # 厳格な検証で拒否する既知の挙動(XML Namespaces仕様自体はxmlns値を
        # 厳密なRFC3986 URIに制限していない——空白・カンマを含むアセンブリ
        # 修飾名形式は.NET/WPF/WFの慣習として広く使われており、XAML自体は
        # 不正ではない)。このエラーメッセージに限定して`recover=True`の
        # 寛容パーサーへフォールバックする——他の種類のXML構文エラー
        # (閉じタグ不整合・切断されたファイル等)は従来通りそのまま
        # 例外を伝播させ、本物の壊れたファイルを誤って黒塗りしない。
        if "is not a valid URI" not in str(exc):
            raise
        tree = etree.parse(
            str(path), etree.XMLParser(recover=True, remove_comments=True, remove_pis=True)
        )
    root = tree.getroot()
    ns, local = _split_tag(root.tag)
    if local != "Activity":
        raise ValueError(f"unsupported root element: {root.tag!r} (expected Activity)")

    # 知見130: ワークフロー引数/変数の宣言と参照とで大文字小文字の表記が
    # 揺れていても.NET上は同じ識別子として解決されるため、以降の通常の
    # パース処理が読む前にXML木を正規化する(詳細は`_collect_declared_
    # identifier_names`のdocstring参照)。
    _normalize_identifier_case_in_tree(root, _collect_declared_identifier_names(root))

    class_name = _attr(root, "Class", X_NS) or _attr(root, "Class") or ""
    if class_name == "{x:Null}":
        # 知見145: `x:Class="{x:Null}"`(`bacdillon/UiPath-Automation`の
        # 実機XAMLで発見——Studioでクラス名が未設定/削除された状態の
        # ワークフロー)。`_parse_expr`(知見13)が属性値の`{x:Null}`を
        # 一般に「未設定」として`None`へ正規化する規約と同じものを、
        # ここでも適用する——`x:Class`はこの関数だけが`_attr()`で直接
        # 読んでおり`_parse_expr`を経由しないため、この規約から漏れて
        # いた。正規化せずに放置すると`uipath_codegen`側が生成する
        # Python関数定義`def {class_name}(...)`の名前にリテラル文字列
        # `"{x:Null}"`がそのまま埋め込まれ、`def {x:Null}(...):`という
        # 構文的に無効なコードになっていた(`_safe_func_name`の既存の
        # 「空文字列なら既定名`workflow`」という安全網は、`class_name`
        # が空文字列ではなく非空の`"{x:Null}"`という文字列だったため
        # 機能していなかった)。
        class_name = ""
    arguments = _find_members(root)
    variables = _parse_variables(root)

    seq_elem = None
    flowchart_elem = None
    for child in _activity_children(root):
        c_ns, c_local = _split_tag(child.tag)
        if (c_ns, c_local) in ((WF_NS, "Sequence"), (EXCEL_BUSINESS_NS, "SequenceX")):
            seq_elem = child
            break
        if (c_ns, c_local) == (WF_NS, "Flowchart"):
            flowchart_elem = child
            break
    if seq_elem is None and flowchart_elem is None:
        raise ValueError(
            "no top-level <Sequence>/<Flowchart> found — State Machine roots "
            "are out of v1 scope (design/uipath_transpiler_roadmap.md Phase 1)"
        )

    root_node = _parse_sequence(seq_elem) if seq_elem is not None else _parse_flowchart(flowchart_elem)
    return WorkflowFile(
        class_name=class_name,
        root=root_node,
        arguments=arguments,
        variables=variables,
        argument_defaults=_find_argument_defaults(root, arguments),
        # 知見129: C# 式のプロジェクト。生成器は VB しか読まないので、TODO の理由を添えるのに使う。
        extra={"csharp_expressions": True} if any(
            _split_tag(e.tag)[1] in ("CSharpValue", "CSharpReference") for e in root.iter()
        ) else {},
    )
