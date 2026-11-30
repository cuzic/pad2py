"""Runtime text input for PAD Send Keys."""
from math import isfinite
import re
from time import sleep
from unicodedata import category


def keystroke_interval(milliseconds: object) -> float:
    message = "PAD Send Keys delay must be a finite, nonnegative number of milliseconds"
    if type(milliseconds) not in (int, float) or milliseconds < 0:
        raise ValueError(message)
    try:
        seconds = milliseconds / 1000
    except OverflowError:
        raise ValueError(message) from None
    if not isfinite(seconds):
        raise ValueError(message)
    return seconds


_SPECIAL_KEYS = {
    name: name for name in (
        "enter", "tab", "space", "home", "end", "insert", "delete",
        "left", "right", "up", "down", "pageup", "pagedown",
        *(f"f{number}" for number in range(1, 25)),
    )
}
_SPECIAL_KEYS.update({
    "return": "enter", "escape": "esc", "back": "backspace",
    "prior": "pageup", "next": "pagedown",
})
_MODIFIERS = {"control": "ctrl", "alt": "alt", "shift": "shift", "win": "win"}
_SHORTCUT = r"\{([A-Za-z]+)\}\(\{([A-Za-z0-9]+)\}\)"
_KEY_TOKEN = r"\{([A-Za-z0-9]+)(?::([0-9]+))?\}"
_SEND_KEYS_PARTS = re.compile(r"(\{[A-Za-z]+\}\(\{[A-Za-z0-9]+\}\)|\{[^{}]+\}|[{}])")
_CONTROL_KEYS = {"\b": "backspace", "\t": "tab", "\n": "enter"}
_TEXT_JOINERS = {"\u200c", "\u200d"}


def _key_name(name: str) -> str | None:
    name = name.casefold()
    return name if len(name) == 1 else _SPECIAL_KEYS.get(name)


def _parse_key(part: str) -> tuple[tuple[str, ...], int]:
    shortcut = re.fullmatch(_SHORTCUT, part)
    if shortcut:
        modifier = _MODIFIERS.get(shortcut[1].casefold())
        key = _key_name(shortcut[2])
        if modifier is not None and key is not None:
            return (modifier, key), 1
    token = re.fullmatch(_KEY_TOKEN, part)
    key = _key_name(token[1]) if token else None
    if key is None:
        raise ValueError(f"Unsupported PAD Send Keys token: {part!r}")
    count = int(token[2] or "1")
    if count < 1:
        raise ValueError("PAD Send Keys repeat count must be positive")
    return (key,), count


def parse_send_keys(text: str, *, hardware_keys: bool) -> list[str | tuple[tuple[str, ...], int]]:
    if not isinstance(text, str):
        raise TypeError("PAD Send Keys text must be a string")
    if type(hardware_keys) is not bool:
        raise TypeError("PAD SendTextAsHardwareKeys must be a boolean")
    text = text.replace("\r\n", "\n")
    if any((ord(char) < 32 and char not in _CONTROL_KEYS) or char == "\x7f" for char in text):
        raise ValueError("PAD Send Keys text contains an unsupported control character")
    parts = _SEND_KEYS_PARTS.split(text)
    steps = []
    for index, part in enumerate(parts):
        if index % 2:
            steps.append(_parse_key(part))
        elif part:
            if not part.isascii() and (
                hardware_keys or any(
                    not char.isprintable() and char not in _CONTROL_KEYS and char not in _TEXT_JOINERS
                    and category(char) != "Zs"
                    for char in part
                )
            ):
                raise ValueError("PAD Send Keys supports Unicode only for plain printable text without hardware keys")
            steps.append(part)
    return steps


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
