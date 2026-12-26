"""`ActionRecord` → Pythonコードのディスパッチ。

各アクションファミリーモジュール(`scripting`/`mouse_keyboard`/`window`/`ui_element`)は
互いを一切知らない(疎結合)。`generate_action()`は各ファミリーの`generate()`を順番に
試し、最初に`None`以外を返したものを採用する——全て`None`なら、でっち上げたコードを
出力せず安全な`# TODO`コメント(関連UI要素のヒント付き)にフォールバックする。
"""
from __future__ import annotations

from truestep.pad.dsl import ActionRecord
from ..context import CodegenContext
from ..render import INDENT
from ..selectors import _ui_element_hint
from . import (
    clipboard,
    cmd,
    compression,
    cryptography,
    database,
    display,
    excel,
    file,
    folder,
    mouse_keyboard,
    outlook,
    pad_datetime,
    pdf,
    powerpoint,
    scripting,
    services,
    text,
    ui_element,
    variables,
    web,
    window,
    word,
    xml,
)

_FAMILIES = (
    scripting,
    mouse_keyboard,
    window,
    ui_element,
    text,
    pad_datetime,
    variables,
    file,
    folder,
    compression,
    cryptography,
    database,
    web,
    xml,
    cmd,
    clipboard,
    pdf,
    excel,
    word,
    powerpoint,
    display,
    services,
    outlook,
)


# Skipping these UI actions can leave subsequent operations using stale state or focus.
_REQUIRED_UI_ACTIONS = {
    "FocusTextField": "UI focus action",
    "PressButton": "UI button action",
    "PopulateTextField": "UI text entry action",
    "DragAndDropElement": "UI drag and drop action",
    "HoverOnElement": "UI hover action",
    "SelectTab": "UI control state action",
    "SelectRadioButton": "UI control state action",
    "SetCheckboxState": "UI control state action",
    "GetUIControl": "UI control acquisition",
    "TakeScreenshotOfUIElement": "UI screenshot action",
}

_REQUIRED_UI_ACTION_FAMILIES = {
    "FocusWindow": "UI focus action",
    "Click": "UI click action",
    "GetWindow": "window acquisition",
    "TakeScreenshotOfUIElement": "UI screenshot action",
    "CloseWindow": "window close action",
    "MoveWindow": "window geometry action",
    "ResizeWindow": "window geometry action",
    "SetWindowState": "window state action",
    "SetWindowVisibility": "window state action",
}


def generate_action(node: ActionRecord, indent: int, ctx: CodegenContext) -> list[str]:
    for family in _FAMILIES:
        result = family.generate(node, indent, ctx)
        if result is not None:
            return result
    prefix = INDENT * indent
    action_id = node.action_id
    lines = [f"{prefix}# TODO: map PAD action: {action_id}{_ui_element_hint(node, ctx)}"]
    namespace, _, name = action_id.partition(".")
    if namespace == "UIAutomation":
        family_name, separator, _ = name.partition(".")
        category = _REQUIRED_UI_ACTION_FAMILIES.get(family_name) if separator else _REQUIRED_UI_ACTIONS.get(name)
        if category is not None:
            message = f"Could not convert PAD {category}: {action_id}"
            lines.append(f"{prefix}raise NotImplementedError({message!r})")
    if action_id == "MouseAndKeyboard.SendKeys.FocusAndSendKeys":
        lines.append(f"{prefix}raise NotImplementedError('Could not convert PAD Send Keys text to pyautogui')")
    return lines
