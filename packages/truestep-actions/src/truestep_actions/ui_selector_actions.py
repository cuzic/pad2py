"""Runtime support for generated desktop UI selectors and waits."""
from __future__ import annotations

from ctypes import c_void_p, sizeof
from dataclasses import dataclass
from math import isfinite
import re
from sys import float_info
from time import monotonic, sleep
from unicodedata import category

import psutil


# COM exposes UIA_E_ELEMENTNOTAVAILABLE as a signed HRESULT.
_UIA_E_ELEMENTNOTAVAILABLE = -2147220991  # 0x80040201
_E_ACCESSDENIED = -2147024891  # 0x80070005


@dataclass(frozen=True)
class ProcessPredicate:
    """Match a UIA element by executable name, with or without .exe."""

    expected_name: str

    def __call__(self, element) -> bool:
        try:
            actual_name = psutil.Process(element.process_id).name()
        except psutil.Error:
            return False
        return (
            actual_name.casefold().removesuffix(".exe")
            == self.expected_name.casefold().removesuffix(".exe")
        )

def window_title_pattern(title: str) -> str:
    """Convert PAD's window-title wildcards into a whole-title regex."""
    return r"\A" + re.escape(title).replace(r"\*", ".*").replace(r"\?", ".") + r"\Z"


def window_by_title_class(title: str, class_name: str):
    """Build criteria from runtime values using PAD's empty-field behavior."""
    if not isinstance(title, str) or not isinstance(class_name, str):
        raise TypeError("PAD window title and class must be strings")
    if not title and not class_name:
        raise ValueError("PAD window requires a title or class")

    from pywinauto import Desktop

    criteria = {}
    if title:
        if "*" in title or "?" in title:
            criteria["title_re"] = window_title_pattern(title)
        else:
            criteria["title"] = title
    if class_name:
        criteria["class_name"] = class_name
    return Desktop(backend="uia").window(**criteria)


def validate_wait_timeout(value: object) -> int | float:
    """A supplied wait duration must be a finite, nonnegative number."""
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or value < 0
        or value > float_info.max
        or (isinstance(value, float) and not isfinite(value))
    ):
        raise ValueError("PAD UI wait timeout must be a finite, nonnegative number of seconds")
    return value


def window_geometry_value(value: object) -> int:
    if type(value) not in (int, float) or not -(2**31) <= value < 2**31 or value != int(value):
        raise ValueError("PAD window geometry requires a 32-bit integer")
    return int(value)


def move_or_resize_window(
    selector, *, x: int | None = None, y: int | None = None,
    width: int | None = None, height: int | None = None,
) -> None:
    import win32gui

    hwnd = selector.wrapper_object().handle
    left, top, right, bottom = win32gui.GetWindowRect(hwnd)
    win32gui.MoveWindow(
        hwnd, left if x is None else x, top if y is None else y,
        right - left if width is None else width,
        bottom - top if height is None else height,
        True,
    )


def element_exists(selector) -> bool:
    """Probe the UI element without modifying its reusable search criteria."""
    resolve = getattr(type(selector), "_WindowSpecification__resolve_control", None)
    if resolve is None:
        return selector.exists(timeout=0, retry_interval=0)
    wrapper = _resolve_without_retry(selector, resolve, include_hidden=True)
    return wrapper is not None and _window_wrapper_is_live(wrapper)


def window_exists_after_search(selector) -> bool:
    """Check whether a window is found within PAD's deferred search."""
    return bool(_search_for_window(lambda: element_exists(selector), timeout=6))


def window_is_open(selector, *, instant_check: bool) -> bool:
    """Evaluate an IsOpen condition with a runtime InstantCheck value."""
    if type(instant_check) is not bool:
        raise TypeError("PAD InstantCheck must be a boolean")
    return element_exists(selector) if instant_check else window_exists_after_search(selector)


def _search_for_window(probe, *, timeout: int, deadline: float | None = None):
    """Apply the deadline to probe starts, including one probe at zero timeout."""
    search_end = monotonic() + timeout
    while deadline is None or monotonic() < deadline:
        try:
            result = probe()
            if result:
                return result
        except Exception as error:
            if getattr(error, "hresult", None) != _UIA_E_ELEMENTNOTAVAILABLE:
                raise
        now = monotonic()
        if now >= search_end or (deadline is not None and now >= deadline):
            return None
        sleep(0.1 if deadline is None else min(0.1, deadline - now))
        if monotonic() > search_end:
            return None
    return None


def window_matches_initial_foreground(selector, *, instant_check: bool) -> bool:
    """Compare the resolved window with the foreground HWND captured before lookup."""
    import win32gui
    from pywinauto.findwindows import ElementNotFoundError

    if type(instant_check) is not bool:
        raise TypeError("PAD InstantCheck must be a boolean")
    foreground = win32gui.GetForegroundWindow()
    resolve = getattr(type(selector), "_WindowSpecification__resolve_control", None)

    def probe():
        if resolve is None:
            try:
                wrapper = selector.wrapper_object()
            except ElementNotFoundError:
                return None
        else:
            wrapper = _resolve_without_retry(selector, resolve, include_hidden=True)
        if wrapper is not None and _window_wrapper_is_live(wrapper):
            return wrapper.handle
        return None

    target = _search_for_window(probe, timeout=0 if instant_check else 6)
    return target is not None and target == foreground


def window_content_matches(window, element, *, instant_check: bool, present: bool = True,
                           enabled: bool | None = None, deadline: float | None = None) -> bool:
    """Resolve the parent first, then inspect its child once for visibility and state."""
    if type(instant_check) is not bool:
        raise TypeError("PAD InstantCheck must be a boolean")
    def expired():
        return deadline is not None and monotonic() >= deadline

    if expired():
        return False
    resolve = getattr(type(window), "_WindowSpecification__resolve_control", None)
    if resolve is None:
        if not _search_for_window(
            lambda: element_exists(window), timeout=0 if instant_check else 6, deadline=deadline,
        ) or expired():
            return False
        if enabled is not None:
            return element_has_enabled_state(element, enabled=enabled, deadline=deadline)
        return element_exists(element) == present and not expired()

    def find_parent():
        if expired():
            return None
        wrapper = _resolve_without_retry(window, resolve, include_hidden=True)
        if (
            wrapper is not None and not expired() and wrapper.handle
            and not expired() and _window_wrapper_is_live(wrapper)
        ):
            return wrapper
        return None

    parent = _search_for_window(find_parent, timeout=0 if instant_check else 6, deadline=deadline)
    if parent is None or expired():
        return False
    parent_handle = parent.handle
    if expired():
        return False
    child_criteria = [{"handle": parent_handle}, *element.criteria[len(window.criteria):]]
    child_resolve = getattr(type(element), "_WindowSpecification__resolve_control")
    child = None
    try:
        child = _resolve_without_retry(element, child_resolve, include_hidden=True, criteria=child_criteria)
        if expired() or (child is not None and not _window_wrapper_is_live(child)):
            return False
        if expired():
            return False
        visible = child is not None and child.is_visible()
        if expired():
            return False
        if enabled is None:
            matches = visible == present
        else:
            matches = (
                visible and _window_wrapper_is_live(parent) and not expired()
                and _window_wrapper_is_live(child) and not expired() and child.is_enabled() == enabled
            )
    except Exception as error:
        if _window_observation_interrupted(parent, error, child=child, deadline=deadline):
            return False
        raise
    return (
        matches and not expired() and _window_wrapper_is_live(parent) and not expired()
        and (child is None or _window_wrapper_is_live(child)) and not expired()
    )


def _window_text_pattern(text: str) -> re.Pattern[str]:
    # .NET treats combining nonspacing marks and connector punctuation as word
    # characters. Python's \w instead includes other numbers such as superscripts.
    word_categories = {"Lu", "Ll", "Lt", "Lm", "Lo", "Mn", "Nd", "Pc"}
    space = r"[^\S\x1c-\x1f]"
    required_space, optional_space = space + "+", space + "*"
    parts = []
    for char in text:
        if char.isspace() and not "\x1c" <= char <= "\x1f":
            if parts and parts[-1] != required_space:
                parts.append(required_space)
        elif category(char) in word_categories:
            parts.append(re.escape(char))
        else:
            parts.extend((optional_space, re.escape(char), optional_space))
    pattern = "".join(parts)
    for adjacent in (required_space + optional_space, optional_space + required_space, optional_space * 2):
        pattern = pattern.replace(adjacent, optional_space)
    pattern = pattern.removeprefix(optional_space).removesuffix(optional_space)
    return re.compile(pattern, re.IGNORECASE)


def _visible_window_text(wrapper, *, deadline: float | None = None):
    from pywinauto.uia_defines import NoPatternInterfaceError

    def expired():
        return deadline is not None and monotonic() >= deadline

    if expired():
        return
    is_text_control = wrapper.element_info.control_type in ("Edit", "Document")
    if expired():
        return
    if is_text_control:
        try:
            interface = wrapper.iface_text
            if expired():
                return
            text_range = interface.DocumentRange
            if not expired():
                yield text_range.GetText(-1)
            return
        except NoPatternInterfaceError:
            if expired():
                return
    try:
        value = wrapper.iface_value
        if expired():
            return
        own_text = value.CurrentValue
    except NoPatternInterfaceError:
        if expired():
            return
        own_text = wrapper.window_text()
    if own_text:
        yield own_text
    if not is_text_control and not expired():
        for child in wrapper.children():
            if expired():
                return
            if child.is_visible():
                yield from _visible_window_text(child, deadline=deadline)


def window_text_matches(
    window, text: str, *, instant_check: bool, present: bool = True, deadline: float | None = None,
) -> bool:
    """Compare text exposed by visible UIA controls in a resolved window."""
    if not isinstance(text, str):
        raise TypeError("PAD window text must be a string")
    if type(instant_check) is not bool:
        raise TypeError("PAD InstantCheck must be a boolean")

    def expired():
        return deadline is not None and monotonic() >= deadline

    resolve = getattr(type(window), "_WindowSpecification__resolve_control", None)
    if resolve is None:
        raise TypeError("PAD window text requires a pywinauto WindowSpecification")

    def find():
        if expired():
            return None
        wrapper = _resolve_without_retry(window, resolve, include_hidden=True)
        if wrapper is not None and not expired() and _window_wrapper_is_live(wrapper):
            return wrapper
        return None

    root = _search_for_window(find, timeout=0 if instant_check else 6, deadline=deadline)
    if root is None or expired():
        return False
    try:
        contents = "\n".join(_visible_window_text(root, deadline=deadline))
    except Exception as error:
        if _window_observation_interrupted(root, error, deadline=deadline):
            return False
        raise
    if expired() or not _window_wrapper_is_live(root) or expired():
        return False
    found = _window_text_pattern(text).search(contents) is not None
    return found == present and not expired()


def wait_for_window_text(window, text: str, *, present: bool, timeout: int | float | None = None) -> None:
    """Poll for text under one deadline, with one probe for a zero timeout."""
    _wait_for_window_condition(
        lambda deadline: window_text_matches(
            window, text, instant_check=True, present=present, deadline=deadline,
        ),
        timeout=timeout, criterion="window text",
    )


def wait_for_window_element(
    window, element, *, present: bool, timeout: int | float | None = None,
    enabled: bool | None = None,
) -> None:
    """Wait for the selected child to become visible or absent under an existing parent."""
    if present and enabled is None and getattr(type(window), "_WindowSpecification__resolve_control", None) is None:
        if timeout is None:
            _wait_for_window_condition(lambda _deadline: element_exists(element), timeout=None, criterion="window content")
        else:
            wait_for_selector(element, "visible", desired=True, timeout=timeout)
        return
    _wait_for_window_condition(
        lambda deadline: window_content_matches(
            window, element, instant_check=True, present=present, enabled=enabled, deadline=deadline,
        ),
        timeout=timeout, criterion="window content",
    )


def wait_for_window_without_element(window, element, *, timeout: int | float | None = None) -> None:
    """Support flows generated before the two element waits shared one helper."""
    wait_for_window_element(window, element, present=False, timeout=timeout)


def _wait_for_window_condition(probe, *, timeout: int | float | None, criterion: str) -> None:
    from pywinauto.timings import TimeoutError

    if timeout is not None:
        timeout = validate_wait_timeout(timeout)
    deadline = monotonic() + timeout if timeout else None
    while True:
        matched = probe(deadline)
        remaining = deadline - monotonic() if deadline is not None else None
        if matched and (remaining is None or remaining > 0):
            return
        if timeout == 0 or (remaining is not None and remaining <= 0):
            break
        sleep(0.05 if remaining is None else min(0.05, remaining))
        if deadline is not None and monotonic() >= deadline:
            break
    raise TimeoutError(f"PAD UI wait timed out ({criterion})")


# Compatibility for previously generated flows.
window_exists = element_exists


def window_is_active(selector) -> bool:
    """Treat a missing or recently closed window as inactive."""
    from pywinauto.timings import TimeoutError

    resolve = getattr(type(selector), "_WindowSpecification__resolve_control", None)
    if resolve is not None:
        wrapper = _resolve_without_retry(selector, resolve, include_hidden=False)
        return wrapper is not None and _window_wrapper_is_active(wrapper)
    try:
        # wait_not performs a single active-state probe at zero timeout and
        # returns without resolving the wrapper again on success.
        selector.wait_not("active", timeout=0, retry_interval=0)
    except TimeoutError:
        return True
    return False


def wait_for_selector(
    selector, criterion: str, *, desired: bool, timeout: int | float, focus: bool = False,
    require_wrapper: bool = False, _deadline: float | None = None,
):
    """Honor the PAD deadline even if the backend reports a late match."""
    timeout = validate_wait_timeout(timeout)
    from pywinauto.timings import TimeoutError

    if type(focus) is not bool:
        raise TypeError("PAD wait FocusWindow must be a boolean")
    deadline = _deadline
    if deadline is None and timeout:
        deadline = monotonic() + timeout
    if criterion in ("exists", "active") and (desired or not (focus or require_wrapper)):
        resolve = getattr(type(selector), "_WindowSpecification__resolve_control", None)
        if resolve is not None:
            result = _wait_for_window_state(selector, resolve, criterion, desired, deadline)
            if focus:
                result.set_focus()
            return result if timeout or focus or require_wrapper else None
    if timeout == 0 and criterion in ("exists", "active") and not (focus or require_wrapper):
        # The positive pywinauto wait resolves the wrapper again after a match.
        matches = (
            selector.exists(timeout=0, retry_interval=0)
            if criterion == "exists" else window_is_active(selector)
        )
        if matches != desired:
            raise TimeoutError(f"PAD UI wait timed out ({criterion})")
        return None
    wait = selector.wait if desired else selector.wait_not
    wait_options = {"retry_interval": 0} if timeout == 0 else {}
    while True:
        remaining = deadline - monotonic() if deadline is not None else timeout
        if deadline is not None and remaining <= 0:
            raise TimeoutError(f"PAD UI wait timed out ({criterion})")
        result = wait(criterion, timeout=remaining, **wait_options)
        if deadline is not None and monotonic() >= deadline:
            raise TimeoutError(f"PAD UI wait timed out ({criterion})")
        needs_live_wrapper = focus or (desired and require_wrapper)
        usable = not needs_live_wrapper or (result is not None and _window_wrapper_is_live(result))
        remaining = deadline - monotonic() if deadline is not None else 0
        if (deadline is not None and remaining <= 0) or (not usable and deadline is None):
            raise TimeoutError(f"PAD UI wait timed out ({criterion})")
        if usable:
            if focus:
                result.set_focus()
            return result
        sleep(min(0.05, remaining))


def _resolve_without_retry(selector, resolve, *, include_hidden: bool, criteria=None):
    from pywinauto.controls import InvalidElement, InvalidWindowHandle
    from pywinauto.findbestmatch import MatchError
    from pywinauto.findwindows import ElementNotFoundError

    # pywinauto 0.6.8–0.6.9 wait() calls wrapper_object() with default
    # retries after checking exists(). Resolve once with the same search criteria.
    criteria = [dict(item) for item in (selector.criteria if criteria is None else criteria)]
    if include_hidden:
        for item in criteria:
            item.update(enabled_only=False, visible_only=False)
    try:
        return resolve(selector, criteria, timeout=0, retry_interval=0)[-1]
    except (ElementNotFoundError, MatchError, InvalidWindowHandle, InvalidElement):
        return None


def _wait_for_window_state(selector, resolve, criterion: str, desired: bool, deadline: float | None):
    from pywinauto.timings import TimeoutError

    while deadline is None or monotonic() < deadline:
        try:
            wrapper = _resolve_without_retry(selector, resolve, include_hidden=criterion == "exists")
        except Exception as error:
            if getattr(error, "hresult", None) != _UIA_E_ELEMENTNOTAVAILABLE:
                raise
            # An interrupted enumeration cannot establish that the target is absent.
            wrapper, matches = None, None
        else:
            if deadline is not None and monotonic() >= deadline:
                break
            matches = wrapper is not None and (
                _window_wrapper_is_active(wrapper, deadline=deadline)
                if criterion == "active" else _window_wrapper_is_live(wrapper)
            )
        remaining = deadline - monotonic() if deadline is not None else 0
        if matches == desired and (deadline is None or remaining > 0):
            return wrapper if matches else None
        if remaining <= 0:
            break
        sleep(min(0.05, remaining))
    raise TimeoutError(f"PAD UI wait timed out ({criterion})")


def _window_observation_interrupted(root, error: Exception, *, child=None, deadline: float | None = None) -> bool:
    hresult = getattr(error, "hresult", None)
    if hresult == _UIA_E_ELEMENTNOTAVAILABLE:
        return True
    if hresult != _E_ACCESSDENIED:
        return False
    for wrapper in (root, child):
        if deadline is not None and monotonic() >= deadline:
            return True
        if wrapper is not None and not _window_wrapper_is_live(wrapper):
            return True
    return deadline is not None and monotonic() >= deadline


def _window_wrapper_is_live(wrapper) -> bool:
    handle = getattr(wrapper, "handle", None)
    if not handle:
        return True
    from win32gui import IsWindow

    return bool(IsWindow(handle))


def _window_wrapper_is_active(wrapper, *, deadline: float | None = None) -> bool:
    from pywinauto.findwindows import ElementNotFoundError

    def expired():
        return deadline is not None and monotonic() >= deadline

    try:
        if expired() or not _window_wrapper_is_live(wrapper) or expired():
            return False
        return wrapper.is_active() and not expired() and _window_wrapper_is_live(wrapper) and not expired()
    except ElementNotFoundError:
        return False
    except Exception as error:
        if _window_observation_interrupted(wrapper, error, deadline=deadline):
            return False
        raise


def _wait_for_window_wrapper(selector):
    from pywinauto.findwindows import ElementNotFoundError

    resolve = getattr(type(selector), "_WindowSpecification__resolve_control", None)
    while True:
        try:
            if resolve is None:
                wrapper = selector.wrapper_object()
            else:
                wrapper = _resolve_without_retry(selector, resolve, include_hidden=False)
            if wrapper is not None and _window_wrapper_is_live(wrapper):
                return wrapper
        except ElementNotFoundError:
            pass
        except Exception as error:
            if getattr(error, "hresult", None) != _UIA_E_ELEMENTNOTAVAILABLE:
                raise
        sleep(0.05)


def focus_when_window_opens(selector) -> None:
    """Wait for a window and focus the wrapper that was resolved."""
    while True:
        wrapper = _wait_for_window_wrapper(selector)
        if _window_wrapper_is_live(wrapper):
            wrapper.set_focus()
            return
        sleep(0.05)


def element_has_enabled_state(selector, *, enabled: bool, deadline: float | None = None) -> bool:
    """Check the state of an existing element."""
    from pywinauto.findwindows import ElementNotFoundError

    def expired() -> bool:
        return deadline is not None and monotonic() >= deadline

    handle = None
    try:
        if expired():
            return False
        resolve = getattr(type(selector), "_WindowSpecification__resolve_control", None)
        if resolve is not None:
            wrapper = _resolve_without_retry(selector, resolve, include_hidden=True)
            if wrapper is None or expired():
                return False
        else:
            if not selector.exists(timeout=0, retry_interval=0) or expired():
                return False
            wrapper = selector.wrapper_object()
            if expired():
                return False
        handle = getattr(wrapper, "handle", None)
        if expired():
            return False
        if handle:
            from win32gui import IsWindow

            if not IsWindow(handle):
                return False
        if expired():
            return False
        matches = wrapper.is_enabled() == enabled
        # Backend calls can outlast the polling deadline.
        return matches and not expired() and (not handle or bool(IsWindow(handle))) and not expired()
    except ElementNotFoundError:
        return False
    except Exception as error:
        hresult = getattr(error, "hresult", None)
        if hresult == _UIA_E_ELEMENTNOTAVAILABLE:
            return False
        # A provider can return access denied if its native window disappears mid-read.
        if hresult == _E_ACCESSDENIED and (expired() or (handle and not IsWindow(handle))):
            return False
        raise


def wait_for_enabled_state(selector, *, enabled: bool, timeout: int | float | None = None) -> None:
    """Wait for an existing element to have the requested enabled state."""
    if timeout is not None:
        timeout = validate_wait_timeout(timeout)
    deadline = monotonic() + timeout if timeout else None
    while not element_has_enabled_state(selector, enabled=enabled, deadline=deadline):
        if timeout is None:
            sleep(0.05)
            continue
        remaining = deadline - monotonic() if deadline is not None else 0
        if remaining <= 0:
            from pywinauto.timings import TimeoutError

            raise TimeoutError("PAD UI wait timed out (enabled state)")
        sleep(min(0.05, remaining))


@dataclass(frozen=True)
class WindowHandlePredicate:
    """Match an enumerated UIA window by handle and, when known, process."""

    handle: int
    process_id: int | None = None

    def __call__(self, element) -> bool:
        return element.handle == self.handle and (
            self.process_id is None or element.process_id == self.process_id
        )


def window_by_handle(handle: int, *, process_id: int | None = None):
    """Look up a native handle through enumeration so closed windows are absent."""
    if type(handle) is not int or not 0 < handle < 1 << (8 * sizeof(c_void_p)):
        raise ValueError("PAD window requires a positive integer native handle that fits in a pointer")
    if process_id is not None and (type(process_id) is not int or process_id <= 0):
        raise ValueError("PAD window requires a positive integer process ID")

    from pywinauto import Desktop
    # Direct lookup by an expired HWND can raise a COM error in UIA.
    return Desktop(backend="uia").window(
        predicate_func=WindowHandlePredicate(handle, process_id), visible_only=False,
    )


def foreground_window(*, with_title: bool = False):
    import win32gui
    import win32process

    handle = win32gui.GetForegroundWindow()
    if not handle:
        raise ValueError("PAD window requires a positive integer native handle")
    _, process_id = win32process.GetWindowThreadProcessId(handle)
    if not process_id:
        raise RuntimeError("PAD foreground window closed before its process could be identified")
    window = window_by_handle(handle, process_id=process_id)
    if not with_title:
        return window
    resolve = getattr(type(window), "_WindowSpecification__resolve_control", None)
    if resolve is None:
        return window, window.window_text()
    wrapper = wait_for_selector(window, "exists", desired=True, timeout=0, require_wrapper=True)
    return window, wrapper.window_text()


def resolve_window_instance(value):
    """Accept a numeric HWND or an existing window specification."""
    if isinstance(value, int):
        return window_by_handle(value)
    if callable(getattr(value, "exists", None)) and callable(getattr(value, "wrapper_object", None)):
        return value
    raise TypeError("PAD WindowInstance requires a window specification or a positive integer handle")


def bind_window(selector, *, bring_to_front: bool = False, timeout: int | float | None = None):
    """Return a window specification tied to the acquired native handle."""
    if type(bring_to_front) is not bool:
        raise TypeError("PAD GetWindow BringWindowToFront must be a boolean")
    if timeout is not None:
        timeout = validate_wait_timeout(timeout)
    deadline = monotonic() + timeout if timeout else None

    def check_deadline():
        if deadline is not None and monotonic() >= deadline:
            from pywinauto.timings import TimeoutError

            raise TimeoutError("PAD UI wait timed out (exists)")

    if timeout is None:
        wrapper = _wait_for_window_wrapper(selector)
    else:
        wrapper = wait_for_selector(
            selector, "exists", desired=True, timeout=timeout, require_wrapper=True, _deadline=deadline,
        )
    process_id = wrapper.element_info.process_id
    check_deadline()
    if process_id is None:
        raise RuntimeError("PAD window closed before its process could be identified")
    handle = wrapper.handle
    check_deadline()
    window = window_by_handle(handle, process_id=process_id)
    from win32process import GetWindowThreadProcessId

    _, current_process_id = GetWindowThreadProcessId(handle)
    check_deadline()
    if current_process_id != process_id:
        raise RuntimeError("PAD window closed or changed process during acquisition")
    if bring_to_front:
        wrapper.set_focus()
    return window
