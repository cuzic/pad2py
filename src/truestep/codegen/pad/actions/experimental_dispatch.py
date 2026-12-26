"""Opt-in conversion of adjacent presence wait and UIA PressButton."""
from truestep.pad.dsl import ActionRecord, UiElementRef, WaitActionRecord
from ..context import CodegenContext
from ..selectors import _repository_selector_steps
from ._support import render_ui_wait_timeout


def ui_invoke_target(press) -> UiElementRef | None:
    if (
        not isinstance(press, ActionRecord)
        or press.action_id != "UIAutomation.PressButton"
        or press.output_var is not None or press.output_vars
        or set(press.params) - {"Button", "Simulate"}
        or press.params.get("Simulate", False) is not False
    ):
        return None
    target = press.params.get("Button")
    return target if isinstance(target, UiElementRef) and len(target.path) >= 2 else None


def button_selector(wait, press, ctx: CodegenContext) -> list[dict[str, str]] | None:
    if (
        not isinstance(wait, WaitActionRecord)
        or wait.action_id != "UIAutomation.WaitForWindowContent.WindowToContainElement"
        or set(wait.params) != {"Element"}
        or type(wait.timeout_seconds) not in (int, float)
    ):
        return None
    target = ui_invoke_target(press)
    if target is None or wait.params["Element"] != target:
        return None
    steps = _repository_selector_steps(target.path, ctx, match_control_types=("Button",))
    if steps is None or steps[-1].get("control_type") != repr("Button"):
        return None
    return steps


def generate_pair(wait, press, ctx: CodegenContext) -> str | None:
    steps = button_selector(wait, press, ctx)
    if steps is None:
        return None
    timeout = render_ui_wait_timeout(wait.timeout_seconds)
    path = ", ".join(
        "{" + ", ".join(f"{name!r}: {value}" for name, value in step.items()) + "}"
        for step in steps
    )
    return f"ui_dispatch.press_button(({path},), timeout={timeout})"
