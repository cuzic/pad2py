"""Render the Gauntlet-shaped PAD flow as a declarative, replayable Python plan."""
from ast import literal_eval

from ...pad_action_lib.keyboard_actions import keystroke_interval, parse_send_keys
from ...pad_action_lib.ui_selector_actions import validate_wait_timeout
from ...pad_dsl import ActionRecord, ConditionalNode, EnumRef, IfActionRecord, SetVariableRecord, UiElementRef, WaitActionRecord
from ..context import CodegenContext
from ..render import iter_conversion_todos
from ..selectors import _repository_selector_steps
from .experimental_dispatch import button_selector, ui_invoke_target


def _literal_stages(steps):
    if not steps:
        raise ValueError("FCIS needs a static PAD repository selector")
    try:
        stages = [{name: literal_eval(expr) for name, expr in stage.items()} for stage in steps]
    except (ValueError, SyntaxError) as error:
        raise ValueError("FCIS needs literal selector criteria") from error
    if any(not isinstance(value, str) for stage in stages for value in stage.values()):
        raise ValueError("FCIS needs string selector criteria")
    return stages


def _kwargs(stage):
    return ", ".join(f"{name}={value!r}" for name, value in stage.items())


def generate_ui_segment(nodes, ctx: CodegenContext, render_python) -> str | None:
    """Keep independent constant setup and marker writes outside the replayable UI plan."""
    ui_steps = [
        index for index, node in enumerate(nodes)
        if isinstance(node, WaitActionRecord) or ui_invoke_target(node) is not None
    ]
    if len(ui_steps) != 1:
        return None
    index = ui_steps[0]
    node = nodes[index]
    if isinstance(node, WaitActionRecord):
        if (
            node.action_id != "UIAutomation.WaitForWindowContent.WindowToContainElement"
            or set(node.params) != {"Element"}
            or not isinstance(node.params["Element"], UiElementRef)
        ):
            return None
        target = node.params["Element"]
        timeout = node.timeout_seconds
        if timeout is not None:
            validate_wait_timeout(timeout)
        operation = "wait_for_element"
        control_types = ("Button", "Edit")
    else:
        target = ui_invoke_target(node)
        timeout = 0
        operation = "press_button"
        control_types = ("Button",)
    before, after = nodes[:index], nodes[index + 1:]
    for node in before + after:
        if isinstance(node, SetVariableRecord) and type(node.value) in (str, int, float, bool):
            continue
        if (
            isinstance(node, ActionRecord)
            and node.action_id == "File.WriteText"
            and node.output_var is None and not node.output_vars
            and all(
                (isinstance(value, str) and "%" not in value) or isinstance(value, (bool, EnumRef))
                for value in node.params.values()
            )
        ):
            continue
        return None
    stages = _literal_stages(_repository_selector_steps(target.path, ctx, match_control_types=control_types))
    if len(stages) < 2 or (operation == "press_button" and stages[-1].get("control_type") != "Button"):
        return None
    selector = f"window({_kwargs(stages[0])})" + "".join(f".child({_kwargs(stage)})" for stage in stages[1:])
    parts = [
        "from dump_daemon.pad_action_lib.fcis_runtime import Flow, run_plan, ui, window",
        "",
        f"target = {selector}",
        f"flow = Flow(ui.{operation}(target, timeout={timeout!r}, step_id={str(index + 1)!r}))",
        "",
    ]
    callbacks = []
    for name, segment in (("before", before), ("after", after)):
        if segment:
            source = render_python(segment)
            if any(iter_conversion_todos(source)):
                raise ValueError("FCIS setup and marker writes must be convertible")
            parts.append(f"def {name}():")
            parts.extend(f"    {line}" if line else "" for line in source.splitlines())
            parts.append("")
            callbacks.append(f", {name}={name}")
    parts.extend(["if __name__ == '__main__':", f"    raise SystemExit(run_plan(flow{''.join(callbacks)}))"])
    return "\n".join(parts) + "\n"


def generate_invoke_branch(nodes, ctx: CodegenContext) -> str | None:
    if len(nodes) != 1 or not isinstance(nodes[0], ConditionalNode) or len(nodes[0].arms) != 1:
        return None
    condition, body = nodes[0].arms[0]
    if (
        not isinstance(condition, IfActionRecord)
        or condition.action_id != "UIAutomation.IfWindowContains.WindowContainsElement"
        or set(condition.params) != {"Element", "InstantCheck"}
        or condition.params["InstantCheck"] is not True
        or len(body) != 1
    ):
        return None
    target = ui_invoke_target(body[0])
    if target is None or target != condition.params["Element"]:
        return None
    stages = _literal_stages(_repository_selector_steps(target.path, ctx, match_control_types=("Button",)))
    if len(stages) < 2 or stages[-1].get("control_type") != "Button":
        return None
    selector = f"window({_kwargs(stages[0])})" + "".join(f".child({_kwargs(stage)})" for stage in stages[1:])
    return f"""from dump_daemon.pad_action_lib.fcis_runtime import Flow, run_plan, ui, window

target = {selector}

flow = Flow(
    ui.if_present(target, step_id="1", then=ui.press_button(target, timeout=0, step_id="1.1")),
)

if __name__ == "__main__":
    raise SystemExit(run_plan(flow))
"""


def generate_plan(nodes, ctx: CodegenContext) -> str:
    unsupported = "FCIS supports a text focus and literal SendKeys followed by a matching wait and UIA press"
    if len(nodes) != 4:
        raise ValueError(unsupported)
    focus, keys, wait, press = nodes
    if (
        not isinstance(focus, ActionRecord)
        or focus.action_id != "UIAutomation.FocusTextField"
        or set(focus.params) != {"TextField"}
        or focus.output_var is not None or focus.output_vars
        or not isinstance(keys, ActionRecord)
        or keys.action_id != "MouseAndKeyboard.SendKeys.FocusAndSendKeys"
        or keys.output_var is not None or keys.output_vars
        or set(keys.params) - {"TextToSend", "DelayBetweenKeystrokes", "SendTextAsHardwareKeys"}
        or keys.params.get("SendTextAsHardwareKeys", False) is not False
    ):
        raise ValueError(unsupported)
    target = focus.params["TextField"]
    text = keys.params.get("TextToSend")
    if (
        not isinstance(target, UiElementRef)
        or not isinstance(text, str)
        or not text or not text.isascii() or not text.isprintable() or "%" in text
        or parse_send_keys(text, hardware_keys=False) != [text]
    ):
        raise ValueError(unsupported)
    interval = keystroke_interval(keys.params.get("DelayBetweenKeystrokes", 10))
    field = _literal_stages(_repository_selector_steps(target.path, ctx, match_control_types=("Edit",)))
    button = _literal_stages(button_selector(wait, press, ctx))
    validate_wait_timeout(wait.timeout_seconds)
    if len(field) < 2 or len(button) < 2 or field[0] != button[0] or field[-1].get("control_type") != "Edit":
        raise ValueError("FCIS needs an edit and button in the same statically selected window")
    field_expr = "main_window" + "".join(f".child({_kwargs(stage)})" for stage in field[1:])
    button_expr = "main_window" + "".join(f".child({_kwargs(stage)})" for stage in button[1:])
    return f"""from dump_daemon.pad_action_lib.fcis_runtime import Flow, run_plan, ui, window

main_window = window({_kwargs(field[0])})
name_field = {field_expr}
save_button = {button_expr}

flow = Flow(
    ui.focus_and_type(name_field, {text!r}, interval={interval!r}, step_id="1-2"),
    ui.press_button(save_button, timeout={wait.timeout_seconds!r}, step_id="3-4"),
)

if __name__ == "__main__":
    raise SystemExit(run_plan(flow))
"""
