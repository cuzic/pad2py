"""`IfActionRecord`/`ElseIfActionRecord`(`[ConditionAction]`カテゴリ)の条件式codegen。

`UIAutomation.IfWindow.*`ファミリー・`UIAutomation.IfImage.ExistsOnScreen`(実機確認済みの
単一画像・`FindAllImages: False`・`SearchAlgorithm: Legacy`の組み合わせのみ)に対応。
その他の未対応の設定モードは
`None`を返す。
"""
from __future__ import annotations

from truestep.pad.dsl import ElseIfActionRecord, IfActionRecord, ImageRepositoryRefList, UiElementRef, VarRef
from ..context import CodegenContext
from ..render import render_simple_var_ref
from ..selectors import _build_pywinauto_selector_expr, _window_expr_by_instance_or_title_class
from ._support import enum_last, safe_render

# design/dsl_format_findings.md 知見199(decompile確認済み): `IfWindowContainsAction`は
# `WaitForWindowContentAction`と全く同じ`WindowContainsActionBase`を共有する(知見196で
# 解決した`WAIT`側と同じ5兄弟セレクタ構造)。InstantCheck は親ウィンドウの検索に適用し、
# 子要素は親の解決後に一度だけ照会する。
_IF_WINDOW_CONTAINS_ELEMENT_MODES = {
    "UIAutomation.IfWindowContains.WindowContainsElement": False,
    "UIAutomation.IfWindowContains.WindowDoesNotContainElement": True,
}

# design/dsl_format_findings.md 知見68/69(実機確認済み): `File.IfFile.Exists`/
# `Folder.IfFolderExists.Exists`はUI要素セレクタを一切使わない単純な存在チェックで、
# `pad_action_lib`の対応する関数呼び出し1つに素直に変換できる(`IfImage`/
# `IfWindowContains`のような複数の設定可能なサブモードが無い)。
# `File.IfFile.DoesNotExist`/`Folder.IfFolderExists.DoesNotExist`は知見136・137
# (`ActionSelectorBase`一括列挙の監査で発見)で追加した兄弟セレクタ——`Exists`の単純な
# 否定(`FileExistsSelector`/`FileDoesNotExistSelector`、`FolderExistsSelector`/
# `FolderDoesNotExistSelector`はいずれも`IfFileAction`/`IfFolderExistsAction`の
# `CheckMode`を切り替えるだけの同一構造とVM上で確認済み)。`Folder`側は`FolderExistsSelector`
# という名前に`IfFolder`という部分文字列を含まないため、以前の型名部分一致での監査では
# 見逃していた(`ActionSelectorBase`を基底型として辿る正しい列挙方法で知見137で発見)。
_EXISTENCE_CHECKS: dict[str, tuple[str, str, bool]] = {
    "File.IfFile.Exists": ("File", "file_actions.if_file_exists", False),
    "File.IfFile.DoesNotExist": ("File", "file_actions.if_file_exists", True),
    "Folder.IfFolderExists.Exists": ("Path", "folder_actions.if_folder_exists", False),
    "Folder.IfFolderExists.DoesNotExist": ("Path", "folder_actions.if_folder_exists", True),
}

# design/dsl_format_findings.md 知見188(decompile確認済み): `IfService`列挙値自体が
# Win32標準の`SERVICE_STATE`定数(`SERVICE_STOPPED`=1/`SERVICE_RUNNING`=4/
# `SERVICE_PAUSED`=7)そのもの。`services_actions.get_service_status()`の戻り値と
# 直接比較するだけで済む(`IsInstalled`/`IsNotInstalled`は別経路の`is_service_installed()`)。
_SERVICE_STATUS_CHECKS: dict[str, int] = {
    "Services.IfService.IsRunning": 4,
    "Services.IfService.IsStopped": 1,
    "Services.IfService.IsPaused": 7,
}


def render_if_window_condition(header: IfActionRecord | ElseIfActionRecord, ctx: CodegenContext) -> str | None:
    """`UIAutomation.IfWindow.*`(`_generate_conditional()`のコメント参照)の条件式を
    pywinautoの真偽値式に変換する。セレクタが知見56の仕組みで解決できない場合、または
    `IfWindow`ファミリー以外(`IfImage`/`IfWindowContains`等、複数の設定可能なサブモードを
    持ち`IfWindow`より複雑であることが確認済み)の場合は`None`を返し、呼び出し元に安全な
    フォールバック(`NotImplementedError`)をさせる。

    `IsFocused`/`IsNotFocused`は、ウィンドウが存在しない場合にpywinautoの`wrapper_object()`
    が例外を投げてしまうのを避けるため、`exists()`を先に確認する防御的な合成式にしている
    (閉じているウィンドウはフォーカスされていないという素直な意味でFalseを返すと推測される。
    これは意味論そのものの推測ではなく、クラッシュを避けるための実装上のガード)。
    `IsOpen`/`IsNotOpen`は`exists()`の直接確認・否定のみ。調査根拠は`docs-local/`配下の
    リポジトリ非管理メモを参照(ソースコメントには残さない方針)。
    """
    existence_check = _EXISTENCE_CHECKS.get(header.action_id)
    if existence_check is not None:
        param_name, func_expr, negate = existence_check
        rendered = safe_render(header.params.get(param_name))
        if rendered is None:
            return None
        call = f"{func_expr}({rendered})"
        return f"not {call}" if negate else call

    status_check = _SERVICE_STATUS_CHECKS.get(header.action_id)
    if status_check is not None:
        service = safe_render(header.params.get("Service"))
        if service is None:
            return None
        return f"services_actions.get_service_status({service}) == {status_check}"

    if header.action_id in ("Services.IfService.IsInstalled", "Services.IfService.IsNotInstalled"):
        service = safe_render(header.params.get("Service"))
        if service is None:
            return None
        call = f"services_actions.is_service_installed({service})"
        return f"not {call}" if header.action_id == "Services.IfService.IsNotInstalled" else call

    if (
        header.action_id in _IF_WINDOW_CONTAINS_ELEMENT_MODES
        or header.action_id == "UIAutomation.IfWindowContains.WindowContainsElementInState"
    ):
        element = header.params.get("Element")
        if not isinstance(element, UiElementRef):
            return None
        selector_expr = _build_pywinauto_selector_expr(element.path, ctx, match_control_types=("Button", "Edit"))
        if selector_expr is None:
            return None
        check_state = header.action_id == "UIAutomation.IfWindowContains.WindowContainsElementInState"
        state = enum_last(header.params.get("State")) if check_state else None
        if check_state and state not in ("Enabled", "Disabled"):
            return None

        instant = header.params.get("InstantCheck", False)
        instant_expr = render_simple_var_ref(instant) if isinstance(instant, VarRef) else repr(instant)
        if len(element.path) > 1:
            if instant_expr is None or not isinstance(instant, (bool, VarRef)):
                return None
            window = _build_pywinauto_selector_expr(element.path[:1], ctx)
            if window is None:
                return None
            option = f", enabled={state == 'Enabled'}" if check_state else (
                ", present=False" if _IF_WINDOW_CONTAINS_ELEMENT_MODES[header.action_id] else ""
            )
            return (
                f"ui_selector_actions.window_content_matches({window}, {selector_expr}, "
                f"instant_check={instant_expr}{option})"
            )
        if check_state:
            return f"ui_selector_actions.element_has_enabled_state({selector_expr}, enabled={state == 'Enabled'})"
        call = f"ui_selector_actions.element_exists({selector_expr})"
        return f"not {call}" if _IF_WINDOW_CONTAINS_ELEMENT_MODES[header.action_id] else call

    if header.action_id in (
        "UIAutomation.IfWindowContains.WindowContainsText",
        "UIAutomation.IfWindowContains.WindowDoesNotContainText",
    ):
        window_ref = header.params.get("Window")
        if not isinstance(window_ref, UiElementRef):
            return None
        window = _build_pywinauto_selector_expr(window_ref.path, ctx)
        text = header.params.get("Text")
        if window is None or not isinstance(text, (str, VarRef)):
            return None
        text_expr = render_simple_var_ref(text) if isinstance(text, VarRef) else safe_render(text)
        instant = header.params.get("InstantCheck", False)
        instant_expr = render_simple_var_ref(instant) if isinstance(instant, VarRef) else repr(instant)
        if text_expr is None or instant_expr is None or not isinstance(instant, (bool, VarRef)):
            return None
        present = header.action_id.endswith(".WindowContainsText")
        return (
            f"ui_selector_actions.window_text_matches({window}, {text_expr}, "
            f"instant_check={instant_expr}, present={present})"
        )

    if header.action_id == "UIAutomation.IfImage.ExistsOnScreen":
        # design/dsl_format_findings.md 知見58・206(実機確認済み): 実機キャプチャで確認
        # できたのは`Images: [imgrepo['<1件>']] FindAllImages: False
        # SearchAlgorithm: UIAutomation.ImageFinderAlgorithm.Legacy`という組み合わせのみ。
        # 複数画像リスト(`FindAllImages: True`含む)・`Legacy`以外のアルゴリズムは
        # 実機未確認のため、でっち上げずTODOへ倒す。Toleranceの実際の画像照合アルゴリズムは
        # ブラックボックスのため、`ui_image_actions.image_exists_on_screen()`側で明記した
        # 近似(pyautoguiのconfidenceへの単純な線形変換)に委ねる。
        images = header.params.get("Images")
        find_all = header.params.get("FindAllImages")
        algorithm = enum_last(header.params.get("SearchAlgorithm"))
        tolerance = header.params.get("Tolerance")
        if (
            not isinstance(images, ImageRepositoryRefList)
            or len(images.names) != 1
            or find_all is not False
            or algorithm != "Legacy"
            or type(tolerance) is not int
        ):
            return None
        entry = ctx.image_repository.get(images.names[0])
        if entry is None:
            return None
        image_path = f"images/{entry.filename}"
        return (
            f"ui_image_actions.image_exists_on_screen({image_path!r}, "
            f"tolerance={tolerance}, script_file=globals().get('__file__'))"
        )

    if not header.action_id.startswith("UIAutomation.IfWindow."):
        return None
    mode_suffix = header.action_id.rsplit(".", 1)[-1]

    # design/dsl_format_findings.md 知見121(decompile確認済み): `IfWindow`も
    # `GetWindow`等(知見117〜120)と同じ3セレクタ構造(`Control`/`WindowInstance`/
    # `Title`+`Class`ベース)を、`IsOpen`/`IsNotOpen`/`IsFocused`/`IsNotFocused`の
    # 4モードそれぞれに持つ(計12セレクタ)。`Control`ベースの4つのみ結線済みだった
    # ため、`ByInstanceOrHandle`/`ByTitleClass`の兄弟セレクタ(計8つ)も同じ
    # `exists()`/`is_active()`ロジックへ結線する——ウィンドウ参照の取得元が
    # 違うだけで、以降の真偽値ロジックは完全に同一。
    if mode_suffix.endswith("ByInstanceOrHandle"):
        mode = mode_suffix[: -len("ByInstanceOrHandle")]
        window_expr = _window_expr_by_instance_or_title_class(header.params, "ByInstanceOrHandle")
    elif mode_suffix.endswith("ByTitleClass"):
        mode = mode_suffix[: -len("ByTitleClass")]
        window_expr = _window_expr_by_instance_or_title_class(header.params, "ByTitleClass")
    else:
        mode = mode_suffix
        window = header.params.get("Window")
        window_expr = (
            _build_pywinauto_selector_expr(window.path, ctx) if isinstance(window, UiElementRef) else None
        )
    if window_expr is None:
        return None
    instant = header.params.get("InstantCheck", False) if mode_suffix == mode else None
    instant_var = render_simple_var_ref(instant) if isinstance(instant, VarRef) else None
    if mode_suffix == mode and not (type(instant) is bool or instant_var is not None):
        return None
    if instant_var is not None:
        exists_expr = f"ui_selector_actions.window_is_open({window_expr}, instant_check={instant_var})"
    else:
        exists_fn = "window_exists_after_search" if instant is False else "element_exists"
        exists_expr = f"ui_selector_actions.{exists_fn}({window_expr})"
    if mode == "IsOpen":
        return exists_expr
    if mode == "IsNotOpen":
        return f"not {exists_expr}"
    if mode in ("IsFocused", "IsNotFocused"):
        if type(instant) is bool or instant_var is not None:
            active_expr = (
                f"ui_selector_actions.window_matches_initial_foreground({window_expr}, instant_check={instant_var or repr(instant)})"
            )
        else:
            active_expr = f"ui_selector_actions.window_is_active({window_expr})"
        return active_expr if mode == "IsFocused" else f"not {active_expr}"
    return None
