"""`UIAutomation.Click.Click`(UI要素クリック)のcodegen。"""
from __future__ import annotations

from truestep.pad.dsl import ActionRecord, EnumRef, UiElementRef, VarRef
from ..context import CodegenContext
from ..render import INDENT, render_value
from ..selectors import _build_pywinauto_selector_expr, _get_repository_entry, _is_start_button_element
from ._support import enum_last, render_simple_var_ref, render_ui_wait_timeout
from ._window_state import (
    VISIBILITY_VALUE_TO_BOOL,
    WINDOW_STATE_TO_PYWINAUTO_METHOD,
    render_move_or_resize,
    render_set_visibility,
)

_CLICK_INPUT_ARGS = {
    "UIAutomation.ClickType.LeftClick": "",
    "UIAutomation.ClickType.RightClick": "button='right'",
    "UIAutomation.ClickType.DoubleClick": "double=True",
}
_VERIFIED_UIA_TYPES = ("Button", "Edit")

#: PAD の `GetWindow.Get`(タイムアウト指定なし)が使う探索期限(秒)。
GET_WINDOW_DEFAULT_TIMEOUT = 6


def _is_zero_offset(value: object) -> bool:
    return type(value) in (int, float) and value == 0


def _build_input_selector(element: UiElementRef, ctx: CodegenContext, control_type: str) -> str | None:
    entry = _get_repository_entry(ctx.repository.get("appmask", {}), element.path)
    if entry is not None and entry.element_type_name in _VERIFIED_UIA_TYPES:
        if entry.element_type_name != control_type:
            return None
    return _build_pywinauto_selector_expr(element.path, ctx, match_control_types=(control_type,))


def generate(node: ActionRecord, indent: int, ctx: CodegenContext) -> list[str] | None:
    prefix = INDENT * indent
    if node.action_id == "UIAutomation.Click.Click":
        # design/dsl_format_findings.md 知見56で、`_build_pywinauto_selector_expr()`が
        # 組み立てるセレクタ式自体は実機(Notepad/Calculatorの実ウィンドウ)で対象要素を
        # 一意に特定できると確認済み。これまでは知見38の方針(セレクタがDSLから直接
        # 取得できない)を理由に、この確証済みの式をTODOコメント中の「提案」止まりにしていたが、
        # 知見56がその制約自体を解消した(リポジトリ経由でセレクタが実際に得られる)ため、
        # 以下の条件を全て満たす場合——(1)セレクタが実機で解決できる、(2)実機で確認済みの
        # パラメータの組み合わせ(MousePositionRelativeToElement:
        # MiddleCenter・OffsetX/OffsetY: 0)
        # である——に限り、`.click_input()`(`pad_ui_helpers.py`でG1/G2実機検証済みの
        # pywinautoクリック方式)を使った実コードを生成する。それ以外のクリック種別・
        # 位置基準・オフセット(未検証)やセレクタが解決できない場合は、従来通り安全な
        # TODO+ヒントのままにする。
        element = node.params.get("Element")
        click_type = node.params.get("ClickType")
        click_args = _CLICK_INPUT_ARGS.get(click_type.value) if isinstance(click_type, EnumRef) else None
        if (
            isinstance(element, UiElementRef)
            and click_args is not None
            and node.params.get("MousePositionRelativeToElement")
            == EnumRef("UIAutomation.RectangleEdgePoint.MiddleCenter")
            and _is_zero_offset(node.params.get("OffsetX"))
            and _is_zero_offset(node.params.get("OffsetY"))
        ):
            if click_args == "" and _is_start_button_element(element.path, ctx):
                # design/dsl_format_findings.md 知見44・docs-local(Robin.Engine.dll再調査、
                # 知見59〜のVariableTrailer調査の副産物)で、この「Start Button」は
                # Attributes空の特殊タグ`:startbutton`だと確定済み——通常のUIAセレクタが
                # 組み立てられないため、Windows自体の既知の仕組み(Winキー押下でスタート
                # メニューの開閉をトグル)に対応付ける。
                return [f"{prefix}pyautogui.press('win')"]
            selector_expr = _build_pywinauto_selector_expr(
                element.path, ctx, match_control_types=_VERIFIED_UIA_TYPES,
            )
            if selector_expr is not None:
                return [f"{prefix}{selector_expr}.click_input({click_args})"]
    if node.action_id == "UIAutomation.Click.SimulateClick":
        element = node.params.get("Element")
        click_type = node.params.get("ClickType")
        if isinstance(element, UiElementRef) and click_type in (None, EnumRef("UIAutomation.ClickType.LeftClick")):
            entry = _get_repository_entry(ctx.repository.get("appmask", {}), element.path)
            if entry is not None and entry.element_type_name == "Button":
                selector_expr = _build_pywinauto_selector_expr(element.path, ctx, match_control_types=("Button",))
                if selector_expr is not None:
                    return [f"{prefix}{selector_expr}.invoke()"]
    if node.action_id in ("UIAutomation.GetWindow.Get", "UIAutomation.GetWindow.GetUseTimeout"):
        element = node.params.get("Control")
        bring_to_front = node.params.get("BringWindowToFront", False)
        focus_expr = (
            str(bring_to_front) if isinstance(bring_to_front, bool)
            else render_simple_var_ref(bring_to_front) if isinstance(bring_to_front, VarRef)
            else None
        )
        window_var = node.output_vars.get("WindowInstance")
        if isinstance(element, UiElementRef) and focus_expr is not None and window_var:
            selector_expr = _build_pywinauto_selector_expr(element.path, ctx)
            if selector_expr is not None:
                arguments = f"{selector_expr}, bring_to_front={focus_expr}"
                if node.action_id == "UIAutomation.GetWindow.GetUseTimeout":
                    timeout = node.params.get("Timeout", 5)
                    timeout_expr = render_ui_wait_timeout(timeout)
                    if timeout_expr is None:
                        return None
                    if isinstance(timeout, VarRef):
                        arguments = f"timeout={timeout_expr}, selector={selector_expr}, bring_to_front={focus_expr}"
                    else:
                        arguments += f", timeout={timeout_expr}"
                else:
                    # PAD 2.73 の `WindowContainers.Get` は `UseTimeout: False` のとき既定の
                    # 6秒(100 ms 間隔)だけ探し、見つからなければ WindowNotFoundException になる。
                    arguments += f", timeout={GET_WINDOW_DEFAULT_TIMEOUT}"
                lines = []
                if isinstance(bring_to_front, VarRef):
                    lines.extend([
                        f"{prefix}if {focus_expr} is not True and {focus_expr} is not False:",
                        f"{prefix}{INDENT}raise TypeError('PAD GetWindow BringWindowToFront must be a boolean')",
                    ])
                lines.append(f"{prefix}{window_var} = ui_selector_actions.bind_window({arguments})")
                return lines
    if node.action_id in ("UIAutomation.CloseWindow.Close", "UIAutomation.FocusWindow.Focus"):
        # design/dsl_format_findings.md 知見117の追記(decompile確認済み): `UIAutomation.
        # Actions.dll`の`CloseWindow`/`FocusWindow`も`GetWindow`と全く同じ3セレクタ構造
        # (`Control`ベース/`WindowInstance`ベース/`Title`+`Class`ベース)を持つ——`.Close`/
        # `.Focus`は`Control`(`UiElementRef`)ベースの兄弟セレクタで、知見56の
        # `_build_pywinauto_selector_expr()`がそのまま使える。
        element = node.params.get("Control")
        if isinstance(element, UiElementRef):
            selector_expr = _build_pywinauto_selector_expr(element.path, ctx)
            if selector_expr is not None:
                method = "close" if node.action_id == "UIAutomation.CloseWindow.Close" else "set_focus"
                return [f"{prefix}{selector_expr}.{method}()"]
    if node.action_id == "UIAutomation.MoveWindow.Move":
        # design/dsl_format_findings.md 知見119(decompile+実機確認済み): `MoveWindow`/
        # `ResizeWindow`/`SetWindowState`も`GetWindow`/`CloseWindow`/`FocusWindow`と
        # 全く同じ3セレクタ構造(`Control`/`WindowInstance`/`Title`+`Class`)を持つ——
        # `Control`ベースの兄弟セレクタ。`render_move_or_resize()`(`win32gui.MoveWindow`
        # 経由、pywinautoの`move_window()`は存在しないため)で実際に動くコードを生成する。
        element = node.params.get("Control")
        x = node.params.get("X")
        y = node.params.get("Y")
        if isinstance(element, UiElementRef):
            selector_expr = _build_pywinauto_selector_expr(element.path, ctx)
            if selector_expr is not None:
                return render_move_or_resize(prefix, selector_expr, x=x, y=y)
    if node.action_id == "UIAutomation.ResizeWindow.Resize":
        element = node.params.get("Control")
        width = node.params.get("Width")
        height = node.params.get("Height")
        if isinstance(element, UiElementRef):
            selector_expr = _build_pywinauto_selector_expr(element.path, ctx)
            if selector_expr is not None:
                return render_move_or_resize(
                    prefix, selector_expr, width=width, height=height
                )
    if node.action_id == "UIAutomation.SetWindowState.SetState":
        element = node.params.get("Control")
        state = node.params.get("State")
        if (
            isinstance(element, UiElementRef)
            and isinstance(state, EnumRef)
            and state.value in WINDOW_STATE_TO_PYWINAUTO_METHOD
        ):
            selector_expr = _build_pywinauto_selector_expr(element.path, ctx)
            if selector_expr is not None:
                method = WINDOW_STATE_TO_PYWINAUTO_METHOD[state.value]
                return [f"{prefix}{selector_expr}.{method}()"]
    if node.action_id == "UIAutomation.SetWindowVisibility.SetVisibility":
        # design/dsl_format_findings.md 知見120(decompile+実機確認済み): `Control`
        # ベースの兄弟セレクタ。
        element = node.params.get("Control")
        visibility = node.params.get("Visibility")
        if (
            isinstance(element, UiElementRef)
            and isinstance(visibility, EnumRef)
            and visibility.value in VISIBILITY_VALUE_TO_BOOL
        ):
            selector_expr = _build_pywinauto_selector_expr(element.path, ctx)
            if selector_expr is not None:
                return render_set_visibility(prefix, selector_expr, visible=VISIBILITY_VALUE_TO_BOOL[visibility.value])
    if node.action_id == "UIAutomation.GetWindow.GetForegroundWindow":
        # design/dsl_format_findings.md 知見117(decompile+実機確認済み):
        # `UIAutomation.Actions.dll`を逆コンパイルし、`GetWindow`アクションには
        # `Control`(UI要素参照)を使わない第3のセレクタ`GetForegroundWindow`
        # (`GetWindowMode.ForegroundWindow`)が存在すると確認した——`WindowTitle`/
        # `WindowInstance`の2つの出力のみを持ち、入力のUI要素参照は一切無い。
        # win32gui で取得した HWND を、特定ウィンドウの取得時と同じ方法で保持する。
        window_var = node.output_vars.get("WindowInstance")
        title_var = node.output_vars.get("WindowTitle")
        if window_var and title_var:
            return [
                f"{prefix}{window_var}, {title_var} = ui_selector_actions.foreground_window(with_title=True)"
            ]
        if window_var:
            return [f"{prefix}{window_var} = ui_selector_actions.foreground_window()"]
        if title_var:
            return [f"{prefix}{title_var} = ui_selector_actions.foreground_window(with_title=True)[1]"]
    if node.action_id == "UIAutomation.TakeScreenshotOfUIElement.TakeScreenshotOfUIElementAndSaveToFile":
        # design/dsl_format_findings.md 知見161(`ActionSelectorBase`一括列挙監査・decompile
        # 確認済み): `TakeScreenshotOfUIElement`の兄弟セレクタ(`SaveMode=File`固定)。
        # `Control`(`UIAutomation.Click.Click`の`Element`と同じ`UiElementRef`機構、
        # `_build_pywinauto_selector_expr()`がそのまま使える)で特定した要素を
        # pywinautoの`.capture_as_image()`(PIL Imageを返す、知見56で確証済みのセレクタ式
        # さえ解決できればクリックと同じ信頼度)で撮影し、`.save()`で保存する。`ImageFormat`
        # 列挙値(`Bmp`/`Png`/`Jpeg`/`Gif`/`Tiff`)はそのまま大文字化するだけでPILの
        # フォーマット文字列(`"BMP"`/`"PNG"`等)と一致する。`SaveMode=Clipboard`
        # (既定の兄弟セレクタ`TakeScreenshotOfUIElement`)はOSクリップボードへの画像書き込み
        # という別の未実装の仕組みが必要なため、でっち上げず安全にTODOへ倒す。
        element = node.params.get("Control")
        format_param = node.params.get("ImageFormat")
        image_format = enum_last(format_param)
        image_file = node.params.get("ImageFilePath")
        dest_var = node.output_vars.get("ImageFile")
        if (
            not isinstance(element, UiElementRef)
            or image_format not in ("Bmp", "Png", "Jpeg", "Gif", "Tiff")
            or format_param != EnumRef(f"UIAutomation.ImageFormat.{image_format}")
            or not dest_var
        ):
            return None
        image_file_path = (
            render_value(image_file) if isinstance(image_file, str) and image_file
            else render_simple_var_ref(image_file) if isinstance(image_file, VarRef)
            else None
        )
        if image_file_path is None:
            return None
        selector_expr = _build_pywinauto_selector_expr(element.path, ctx, match_control_types=_VERIFIED_UIA_TYPES)
        if selector_expr is None:
            return None
        return [
            f"{prefix}{selector_expr}.capture_as_image().save({image_file_path}, "
            f"format={image_format.upper()!r})",
            f"{prefix}{dest_var} = {image_file_path}",
        ]
    if node.action_id == "UIAutomation.FocusTextField":
        # design/dsl_format_findings.md 知見164(`[Action]`属性の網羅列挙監査で新規発見):
        # `FocusTextFieldInWindow`は`ActionSelectorBase`の兄弟セレクタを持たない単一の
        # フラットなアクション(`[Action(Name = "FocusTextField")]`、知見162で確認済みの
        # `Name`=`Id`の旧名)。パラメータは`TextField`(`UIAutomation.Click.Click`の
        # `Element`と同じ`UiElementRef`機構)のみで、動作も`.set_focus()`
        # (`UIAutomation.FocusWindow`系で既に実コード生成に使っている確証済みの
        # pywinauto操作)そのもの——曖昧さが無いため実機未確認でも安全に結線できる。
        element = node.params.get("TextField")
        if not isinstance(element, UiElementRef):
            return None
        selector_expr = _build_input_selector(element, ctx, "Edit")
        if selector_expr is None:
            return None
        return [f"{prefix}{selector_expr}.set_focus()"]
    if node.action_id == "UIAutomation.PressButton":
        # design/dsl_format_findings.md 知見167(decompile確認済み): `PressWindowButton`
        # (`[Action(Name = "PressButton")]`、知見162確認済みの`Name`=`Id`の旧名)は
        # `Button`パラメータが`Click.Click`の`Element`と同じ`UiElementRef`機構で、
        # `Simulate`(bool)で実行内容が完全に切り替わる——`Simulate=False`(既定)は
        # UIAの`InvokePattern`経由(`PressButtonInWindow`、pywinautoの標準`.invoke()`)、
        # `Simulate=True`はシミュレートクリック(`SimulateClickElementInWindow`、
        # 既に`Click.Click`で実機確認済みの`.click_input()`)——いずれも単一の
        # 曖昧さ無しライブラリ呼び出しなので実機未確認でも安全に結線できる。
        element = node.params.get("Button")
        simulate = node.params.get("Simulate", False)
        if not isinstance(element, UiElementRef) or not isinstance(simulate, (bool, VarRef)):
            return None
        selector_expr = _build_input_selector(element, ctx, "Button")
        if selector_expr is None:
            return None
        if isinstance(simulate, VarRef):
            value = render_simple_var_ref(simulate)
            if value is None:
                return None
            return [
                f"{prefix}if {value} is True:",
                f"{prefix}{INDENT}{selector_expr}.click_input()",
                f"{prefix}elif {value} is False:",
                f"{prefix}{INDENT}{selector_expr}.invoke()",
                f"{prefix}else:",
                f"{prefix}{INDENT}raise TypeError('PAD PressButton Simulate must be a boolean')",
            ]
        method = "click_input" if simulate else "invoke"
        return [f"{prefix}{selector_expr}.{method}()"]
    if node.action_id == "UIAutomation.HoverOnElement":
        # design/dsl_format_findings.md 知見168(decompile確認済み): `HoverOnElementInWindow`
        # (`[Action(Name = "HoverOnElement")]`、知見162の`Name`=`Id`)は`Element`パラメータが
        # `Click.Click`の`Element`と同じ`UiElementRef`機構のみで、動作は`r.HoverOnElementInWindow(e)`
        # ——クリックせずマウスを要素の中心へ移動するだけ。pywinautoの`click_input(button='move')`
        # (公式docstring上「クリックせず中心へ移動」の標準パターン、`move_mouse_input()`の内部実装
        # そのもの)が1:1対応する単一の曖昧さ無しライブラリ呼び出しのため、実機未確認でも
        # 安全に結線できる。
        element = node.params.get("Element")
        if not isinstance(element, UiElementRef):
            return None
        selector_expr = _build_pywinauto_selector_expr(element.path, ctx, match_control_types=_VERIFIED_UIA_TYPES)
        if selector_expr is None:
            return None
        return [f"{prefix}{selector_expr}.click_input(button='move')"]
    if node.action_id in ("UIAutomation.SelectTab", "UIAutomation.SelectRadioButton"):
        # design/dsl_format_findings.md 知見169(decompile確認済み): `SelectTabInWindow`
        # (`Tab`パラメータ)/`SelectRadioButtonInWindow`(`RadioButton`パラメータ)は、いずれも
        # ネイティブ側で`r.SelectTabInWindow(e)`/`r.SelectRadioButtonInWindow(e)`を呼ぶだけで
        # 他の分岐が無い——UIAの`SelectionItemPattern.Select()`相当。pywinautoの
        # `UIAWrapper.select()`(公式docstring: 「タブ項目・ラジオボタン・リスト項目に通常使う」)
        # が1:1対応する単一の曖昧さ無しライブラリ呼び出し。
        param_name = "Tab" if node.action_id == "UIAutomation.SelectTab" else "RadioButton"
        element = node.params.get(param_name)
        if not isinstance(element, UiElementRef):
            return None
        selector_expr = _build_pywinauto_selector_expr(element.path, ctx)
        if selector_expr is None:
            return None
        return [f"{prefix}{selector_expr}.select()"]
    if node.action_id == "UIAutomation.SetCheckboxState":
        # design/dsl_format_findings.md 知見169(decompile確認済み): `SetCheckboxStateInWindow`
        # はネイティブ側で`r.SetCheckboxStateInWindow(e, CheckboxState == CheckboxState.Checked)`
        # を呼ぶだけ——目的の真偽状態へ設定する意味論。UIAの`CheckBox`はTogglePattern
        # (`SelectionItemPattern`は無い、知見169調査でpywinauto `uia_controls.py`の
        # `ButtonWrapper.toggle()`のdocstringで確認済み: 「チェックボックスには`toggle()`、
        # ラジオボタンには代わりに`select()`を使うこと」の通り)しか実装せず、`Toggle()`は
        # 状態を一方向に切り替えるだけで直接「Checked/Uncheckedにする」操作が無い——
        # 現在の状態(`get_toggle_state()`、0=unchecked/1=checked)を読み、目的の状態と
        # 異なる場合のみ`toggle()`するという、TogglePatternで目的の状態にする標準的な
        # 冪等パターンで実装した(PAD固有の推測は無く、UIA自体の制約から導かれる唯一の方法)。
        element = node.params.get("Checkbox")
        checkbox_state = enum_last(node.params.get("CheckboxState"))
        if not (isinstance(element, UiElementRef) and checkbox_state in ("Checked", "Unchecked")):
            return None
        selector_expr = _build_pywinauto_selector_expr(element.path, ctx)
        if selector_expr is None:
            return None
        target = 1 if checkbox_state == "Checked" else 0
        return [
            f"{prefix}if {selector_expr}.get_toggle_state() != {target}:",
            f"{prefix}{INDENT}{selector_expr}.toggle()",
        ]
    if node.action_id == "UIAutomation.DragAndDropElement":
        # design/dsl_format_findings.md 知見170(decompile確認済み): `DragAndDropElementInWindow`
        # の`Control`(`ControlToDrag`に改名、`UiElementRef`)+`ControlToDropOver`
        # (同じく`UiElementRef`)はネイティブ側で`DragAndDropElementInWindow(dragElement,
        # dropElement, MouseDownOffsetX/Y, MouseUpOffsetX/Y, ClickType, RectangleEdgePoint
        # ForMouseDown/Up)`を呼ぶ——オフセット・矩形上の基準点を自由に設定できる9点グリッド式
        # だが、`Click.Click`で実機確認済み(知見56)なのは`ClickType=LeftClick`・
        # `RectangleEdgePoint=MiddleCenter`・オフセット0/0の組み合わせのみなので、同じ
        # 制約をここにも適用する。この組み合わせに限れば、pywinautoの`drag_mouse_input(dst=...)`
        # (`src`省略時は自分自身、`dst`に別のコントロールを渡すと`_calc_click_coords()`で
        # その中心座標を使う——まさにMiddleCenter+オフセット0/0の意味そのもの)に1:1対応する
        # 単一の曖昧さ無しライブラリ呼び出し。それ以外の組み合わせ(Right click・矩形基準点
        # 変更・オフセット有り)は実機未検証のため安全にTODOへ倒す。
        control = node.params.get("ControlToDrag")
        drop_over = node.params.get("ControlToDropOver")
        click_type = node.params.get("ClickType")
        down_x = node.params.get("MouseDownOffsetX", 0)
        down_y = node.params.get("MouseDownOffsetY", 0)
        up_x = node.params.get("MouseUpOffsetX", 0)
        up_y = node.params.get("MouseUpOffsetY", 0)
        down_edge = node.params.get("RectangleEdgePointForMouseDown")
        up_edge = node.params.get("RectangleEdgePointForMouseUp")
        middle_center = EnumRef("UIAutomation.RectangleEdgePoint.MiddleCenter")
        if (
            isinstance(control, UiElementRef)
            and isinstance(drop_over, UiElementRef)
            and click_type == EnumRef("UIAutomation.DragAndDropClickType.LeftClick")
            and all(_is_zero_offset(offset) for offset in (down_x, down_y, up_x, up_y))
            and down_edge == middle_center
            and up_edge == middle_center
        ):
            drag_expr = _build_pywinauto_selector_expr(control.path, ctx, match_control_types=_VERIFIED_UIA_TYPES)
            drop_expr = _build_pywinauto_selector_expr(drop_over.path, ctx, match_control_types=_VERIFIED_UIA_TYPES)
            if drag_expr is not None and drop_expr is not None:
                return [f"{prefix}{drag_expr}.drag_mouse_input(dst={drop_expr}.wrapper_object())"]
    if node.action_id == "UIAutomation.GetUIControl":
        # design/dsl_format_findings.md 知見175(decompile確認済み): `GetUIControl`は
        # `[Action(Category = "DataExtraction")]`のみ(`Id`/`Name`属性が無く、知見155の
        # 「クラス名そのものがaction_id」ルール通り`UIAutomation.GetUIControl`)で、
        # `ActionBase`直継承(`UIAutomationActionBase`ではない——ランタイムプロキシを
        # 一切使わない)。`Execute()`は`UIControl = Control;`のみ、つまり`Control`
        # (`UiElementRef`)をそのまま`UIControl`出力へ**無変換でecho**するだけ——
        # `UIAutomation.GetWindow.Get`(知見57)と同じパターンで、セレクタ式を
        # 実際に解決した結果を出力変数へ代入すれば、以降の他アクションで通常の
        # 変数参照として再利用できる。
        element = node.params.get("Control")
        output_var = node.output_var
        if not (isinstance(element, UiElementRef) and output_var):
            return None
        selector_expr = _build_pywinauto_selector_expr(element.path, ctx, match_control_types=_VERIFIED_UIA_TYPES)
        if selector_expr is None:
            return None
        return [f"{prefix}{output_var} = {selector_expr}"]
    return None
