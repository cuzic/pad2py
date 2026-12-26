"""`WaitActionRecord`(`WAIT (...)`構文、`[WaitAction]`カテゴリ)のcodegen。"""
from __future__ import annotations

from truestep.pad.dsl import UiElementRef, VarRef, WaitActionRecord
from ..context import CodegenContext
from ..render import INDENT, render_value
from ..selectors import (
    _build_pywinauto_selector_expr,
    _ui_element_hint,
    _window_expr_by_instance_or_title_class,
)
from ._support import enum_last, render_simple_var_ref, render_ui_wait_timeout

_WAIT_ACTION_TARGETS: dict[str, tuple[str, str, str]] = {
    "UIAutomation.WaitForWindow.ToOpen": ("Window", "wait", "exists"),
    "UIAutomation.WaitForWindow.ToClose": ("Window", "wait_not", "exists"),
    "UIAutomation.WaitForWindow.ToBecomeFocused": ("Window", "wait", "active"),
    "UIAutomation.WaitForWindow.ToLoseFocus": ("Window", "wait_not", "active"),
    # 2段以上の要素参照は下の`wait_for_window_element()`で扱う。ここに残るのはウィンドウ自体を
    # 指す1段の参照だけで、その存在待ちになる。
    "UIAutomation.WaitForWindowContent.WindowToContainElement": ("Element", "wait", "exists"),
    "UIAutomation.WaitForWindowContent.WindowToNotContainElement": ("Element", "wait_not", "exists"),
}

# design/dsl_format_findings.md 知見190・191(decompile確認済み): `conditions.py`の
# `IfWindow`側は`ByInstanceOrHandle`/`ByTitleClass`兄弟セレクタ(知見121)に既に対応済み
# だったが、`wait.py`側は`Control`ベースの素のセレクタしか持っていなかった未結線の
# ギャップ——`WaitForWindowAction`は`IfWindowAction`と全く同じ3セレクタ構造
# (`Control`/`WindowInstance`/`Title`+`Class`)を共有するため、`conditions.py`から
# 抽出した`_window_expr_by_instance_or_title_class()`で同じロジックを再利用する。
# `(method, wait_for, by)` — `by`は`_window_expr_by_instance_or_title_class()`の第2引数。
_WAIT_FOR_WINDOW_BY_INSTANCE_OR_TITLE_CLASS: dict[str, tuple[str, str, str]] = {
    "UIAutomation.WaitForWindow.ToOpenByInstanceOrHandle": ("wait", "exists", "ByInstanceOrHandle"),
    "UIAutomation.WaitForWindow.ToOpenByTitleClass": ("wait", "exists", "ByTitleClass"),
    "UIAutomation.WaitForWindow.ToCloseByInstanceOrHandle": ("wait_not", "exists", "ByInstanceOrHandle"),
    "UIAutomation.WaitForWindow.ToCloseByTitleClass": ("wait_not", "exists", "ByTitleClass"),
    "UIAutomation.WaitForWindow.ToBecomeFocusedByInstanceOrHandle": ("wait", "active", "ByInstanceOrHandle"),
    "UIAutomation.WaitForWindow.ToBecomeFocusedByTitleClass": ("wait", "active", "ByTitleClass"),
    "UIAutomation.WaitForWindow.ToLoseFocusByInstanceOrHandle": ("wait_not", "active", "ByInstanceOrHandle"),
    "UIAutomation.WaitForWindow.ToLoseFocusByTitleClass": ("wait_not", "active", "ByTitleClass"),
}

# wait_for文字列 → セレクタ式を埋め込んだ真偽値式。
_WAIT_CRITERIA_EXPR = {
    "exists": "ui_selector_actions.element_exists({sel})",
    "active": "ui_selector_actions.window_is_active({sel})",
}

# design/dsl_format_findings.md 知見188(decompile確認済み): `Services.WaitForService.*`は
# `IfService`と同じWin32標準`SERVICE_STATE`定数での状態比較(`services_actions.
# get_service_status()`)を無期限ポーリングするだけ(`CheckServiceActionBase`を共有、
# `IfService`と全く同じ照合ロジック)。
_WAIT_FOR_SERVICE_STATUS: dict[str, int] = {
    "Services.WaitForService.Started": 4,
    "Services.WaitForService.Stopped": 1,
    "Services.WaitForService.Paused": 7,
}

def generate(node: WaitActionRecord, indent: int, ctx: CodegenContext) -> list[str]:
    """Generate PAD WAIT actions with their specified timeout semantics.

    Timed UI waits use the selector helpers to enforce the deadline.
    Without a timeout, UI waits poll every 50 ms until the condition is met.
    Unsupported UI waits raise before the generated flow reaches a later action.
    """
    prefix = INDENT * indent
    timeout_desc = f"{render_value(node.timeout_seconds)}s" if node.timeout_seconds is not None else "none"
    if node.action_id in ("File.WaitForFile.Created", "File.WaitForFile.Deleted") and node.timeout_seconds is None:
        # design/dsl_format_findings.md 知見69(実機確認済み): `File.WaitForFile.Created`は
        # `IfFile.Exists`と同じ存在チェック(`pad_action_lib.file_actions.if_file_exists()`)を
        # 無期限ポーリングするだけ——pywinautoのセレクタは不要。
        # `File.WaitForFile.Deleted`は知見136(`ActionSelectorBase`一括列挙の監査で発見)で
        # 追加した兄弟セレクタ——`FileCreatedSelector`/`FileDeletedSelector`はいずれも
        # `WaitForFileAction`の`WaitFor`を切り替えるだけの同一構造とVM上で確認済みのため、
        # `Created`と同じ無期限ポーリングパターンの単純な否定で結線した。
        path = node.params.get("File")
        if isinstance(path, str):
            negate = "not " if node.action_id == "File.WaitForFile.Created" else ""
            return [
                f"{prefix}while {negate}file_actions.if_file_exists({render_value(path)}):",
                f"{prefix}{INDENT}time.sleep(0.05)",
            ]
    status_target = _WAIT_FOR_SERVICE_STATUS.get(node.action_id)
    if status_target is not None and node.timeout_seconds is None:
        service = node.params.get("Service")
        if isinstance(service, str):
            return [
                f"{prefix}while services_actions.get_service_status({render_value(service)}) != {status_target}:",
                f"{prefix}{INDENT}time.sleep(0.05)",
            ]
    if node.action_id in (
        "UIAutomation.WaitForWindowContent.WindowToContainText",
        "UIAutomation.WaitForWindowContent.WindowToNotContainText",
    ):
        window_ref = node.params.get("Window")
        text = node.params.get("Text")
        timeout = node.timeout_seconds
        if isinstance(window_ref, UiElementRef) and isinstance(text, (str, VarRef)):
            window = _build_pywinauto_selector_expr(window_ref.path, ctx)
            text_expr = render_simple_var_ref(text) if isinstance(text, VarRef) else render_value(text)
            timeout_expr = render_ui_wait_timeout(timeout) if timeout is not None else "None"
            if window is not None and text_expr is not None and timeout_expr is not None:
                present = node.action_id.endswith(".WindowToContainText")
                return [
                    f"{prefix}ui_selector_actions.wait_for_window_text({window}, {text_expr}, "
                    f"present={present}, timeout={timeout_expr})"
                ]
    if node.action_id in (
        "UIAutomation.WaitForWindowContent.WindowToContainElement",
        "UIAutomation.WaitForWindowContent.WindowToNotContainElement",
        "UIAutomation.WaitForWindowContent.WindowToContainElementInState",
    ):
        element = node.params.get("Element")
        timeout = node.timeout_seconds
        checks_state = node.action_id.endswith(".WindowToContainElementInState")
        state = enum_last(node.params.get("State")) if checks_state else None
        if (
            isinstance(element, UiElementRef) and len(element.path) > 1
            and (not checks_state or state in ("Enabled", "Disabled"))
        ):
            window = _build_pywinauto_selector_expr(element.path[:1], ctx)
            child = _build_pywinauto_selector_expr(element.path, ctx, match_control_types=("Button", "Edit"))
            timeout_expr = render_ui_wait_timeout(timeout) if timeout is not None else "None"
            if window is not None and child is not None and timeout_expr is not None:
                present = not node.action_id.endswith(".WindowToNotContainElement")
                enabled = f", enabled={state == 'Enabled'}" if checks_state else ""
                return [
                    f"{prefix}ui_selector_actions.wait_for_window_element("
                    f"{window}, {child}, present={present}, timeout={timeout_expr}{enabled})"
                ]
    selector_expr = None
    by_instance_or_title_class = _WAIT_FOR_WINDOW_BY_INSTANCE_OR_TITLE_CLASS.get(node.action_id)
    target = _WAIT_ACTION_TARGETS.get(node.action_id)
    if by_instance_or_title_class is not None:
        method, wait_for, by = by_instance_or_title_class
        selector_expr = _window_expr_by_instance_or_title_class(node.params, by)
    elif target is not None:
        param_name, method, wait_for = target
        element = node.params.get(param_name)
        if isinstance(element, UiElementRef):
            content_types = ("Button", "Edit") if param_name == "Element" else ("Button",)
            selector_expr = _build_pywinauto_selector_expr(element.path, ctx, match_control_types=content_types)

    if selector_expr is not None:
        focus_after_open = (
            node.params.get("FocusWindow", False)
            if node.action_id.startswith("UIAutomation.WaitForWindow.ToOpen") else False
        )
        timeout = node.timeout_seconds
        timeout_expr = render_ui_wait_timeout(timeout) if timeout is not None else None
        focus_variable = (
            render_simple_var_ref(focus_after_open) if isinstance(focus_after_open, VarRef) else None
        )
        if (isinstance(focus_after_open, bool) or focus_variable is not None) and (
            timeout is None or timeout_expr is not None
        ):
            validate_focus = []
            if focus_variable is not None:
                validate_focus = [
                    f"{prefix}if {focus_variable} is not True and {focus_variable} is not False:",
                    f"{prefix}{INDENT}raise TypeError('PAD wait FocusWindow must be a boolean')",
                ]
            if timeout_expr is None:
                condition_expr = _WAIT_CRITERIA_EXPR[wait_for].format(sel=selector_expr)
                loop_condition = condition_expr if method == "wait_not" else f"not {condition_expr}"
                wait_lines = [
                    f"{prefix}while {loop_condition}:",
                    f"{prefix}{INDENT}time.sleep(0.05)",
                ]
            else:
                focus_arg = (
                    f", focus={focus_variable}" if focus_variable is not None
                    else ", focus=True" if focus_after_open is True else ""
                )
                arguments = (
                    f"timeout={timeout_expr}, selector={selector_expr}, criterion={wait_for!r}, desired={method == 'wait'}"
                    if isinstance(timeout, VarRef)
                    else f"{selector_expr}, {wait_for!r}, desired={method == 'wait'}, timeout={timeout_expr}"
                )
                return [
                    *validate_focus,
                    f"{prefix}ui_selector_actions.wait_for_selector({arguments}{focus_arg})"
                ]
            if focus_variable is not None:
                return [
                    *validate_focus,
                    f"{prefix}if {focus_variable}:",
                    f"{prefix}{INDENT}ui_selector_actions.focus_when_window_opens({selector_expr})",
                    f"{prefix}else:",
                    *(f"{INDENT}{line}" for line in wait_lines),
                ]
            if focus_after_open is True:
                return [f"{prefix}ui_selector_actions.focus_when_window_opens({selector_expr})"]
            return wait_lines
    lines = [
        f"{prefix}# TODO: map PAD wait action: {node.action_id} "
        f"(timeout: {timeout_desc}){_ui_element_hint(node, ctx)}"
    ]
    if node.action_id.startswith("UIAutomation."):
        message = f"Could not convert PAD UI wait: {node.action_id}"
        lines.append(f"{prefix}raise NotImplementedError({message!r})")
    return lines
