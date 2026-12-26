"""Runtime text input for PAD Send Keys."""
from time import sleep

# 値の決まりは生成側と共有する(生成コードは keyboard_actions.keystroke_interval として呼ぶ)
from truestep.pad.action_rules import _CONTROL_KEYS
from truestep.pad.action_rules import keystroke_interval as keystroke_interval
from truestep.pad.action_rules import parse_send_keys as parse_send_keys


def send_text(text: str, *, interval: float, hardware_keys: bool = False) -> None:
    steps = parse_send_keys(text, hardware_keys=hardware_keys)
    pyautogui = None
    key_action = None
    if any(not isinstance(step, str) or step.isascii() or any(char in _CONTROL_KEYS for char in step)
           for step in steps):
        import pyautogui
    if any(isinstance(step, str) and not step.isascii() for step in steps):
        from pywinauto.keyboard import KeyAction as key_action

    for step in steps:
        if isinstance(step, str):
            _send_plain_text(step, interval, pyautogui, key_action)
        else:
            sequence, count = step
            if len(sequence) == 1:
                pyautogui.press(sequence[0], presses=count, interval=interval)
            else:
                pyautogui.hotkey(*sequence, interval=interval)


def _send_plain_text(text: str, interval: float, pyautogui, key_action) -> None:
    if text.isascii():
        pyautogui.typewrite(text, interval=interval)
        return

    for char in text:
        if char in _CONTROL_KEYS:
            pyautogui.press(_CONTROL_KEYS[char], interval=interval)
            continue
        encoded = char.encode("utf-16-le")
        for offset in range(0, len(encoded), 2):
            unit = int.from_bytes(encoded[offset:offset + 2], "little")
            key_action(chr(unit)).run()
        sleep(interval)
