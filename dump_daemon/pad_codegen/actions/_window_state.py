"""`UIAutomation.*Window`(ウィンドウ単位の状態・位置操作)系の共有ヘルパー。

`window.py`(`Title`/`Class`ベース)・`ui_element.py`(`Control`ベース)両方の
`SetWindowState`/`MoveWindow`/`ResizeWindow`系セレクタが共有する。
"""
from __future__ import annotations

from ...pad_action_lib.ui_selector_actions import window_geometry_value
from ...pad_dsl import VarRef
from ..render import render_simple_var_ref

# UIAutomation.WindowState.* の列挙値 → pywinautoの`WindowSpecification`メソッド名
# (知見27で実機確認済みの対応、知見118の追記で`Control`/`WindowInstance`ベースの
# 兄弟セレクタにも同じ対応が使えると確認)。
WINDOW_STATE_TO_PYWINAUTO_METHOD = {
    "UIAutomation.WindowState.Maximized": "maximize",
    "UIAutomation.WindowState.Minimized": "minimize",
    "UIAutomation.WindowState.Restored": "restore",
}

# UIAutomation.Visibility.* の列挙値 → 表示/非表示の真偽値(知見120、decompile確認済み:
# `SetWindowVisibility`の実行ロジックは`Visibility == Visibility.Visible`で判定する)。
VISIBILITY_VALUE_TO_BOOL = {
    "UIAutomation.Visibility.Visible": True,
    "UIAutomation.Visibility.Hidden": False,
}


def render_move_or_resize(
    prefix: str,
    window_expr: str,
    **geometry: object,
) -> list[str] | None:
    """ウィンドウの移動・リサイズのPythonコードを生成する。

    design/dsl_format_findings.md 知見119(実機確認済み): pywinautoの`WindowSpecification`
    には(想定していた)`move_window()`メソッド自体が無い(UIAバックエンドのラッパーで
    `AttributeError`になることをVM上の実venvでNotepadを使い確認した)。代わりに
    `win32gui.MoveWindow(hwnd, x, y, width, height, repaint)`(既存の依存関係pywin32、
    常にx/y/width/height全てを要求する)が実機で正しく動くことを確認した。PADの
    `MoveWindow`はX/Yのみ・`ResizeWindow`はWidth/Heightのみを指定するため、指定されて
    いない側は`win32gui.GetWindowRect()`で現在値を読み取って保持する。
    """
    rendered = {}
    for name, value in geometry.items():
        if isinstance(value, VarRef):
            variable = render_simple_var_ref(value)
            if variable is None:
                return None
            rendered[name] = f"ui_selector_actions.window_geometry_value({variable})"
        elif isinstance(value, (int, float)):
            rendered[name] = repr(window_geometry_value(value))
        else:
            return None
    arguments = ", ".join(f"{name}={expr}" for name, expr in rendered.items())
    return [f"{prefix}ui_selector_actions.move_or_resize_window({window_expr}, {arguments})"]


def render_set_visibility(prefix: str, window_expr: str, *, visible: bool) -> list[str]:
    """ウィンドウの表示/非表示切り替え(`UIAutomation.SetWindowVisibility`、知見120)。

    pywinautoの`WindowSpecification`に`hide()`/`show()`に相当するメソッドは無い
    (VM上の実venvで`dir(w.wrapper_object())`に`hide`/`show`/`visib`を含む名前が
    `get_show_state`/`is_visible`/`verify_visible`しか無いことを確認した)。
    `win32gui.ShowWindow(hwnd, SW_SHOW/SW_HIDE)`(既存の依存関係pywin32)が実機で
    正しく動くことを確認した。
    """
    flag = "win32con.SW_SHOW" if visible else "win32con.SW_HIDE"
    return [
        f"{prefix}win32gui.ShowWindow({window_expr}.wrapper_object().handle, {flag})",
    ]
