"""Resolve a UIA button uniquely and send at most one Invoke under a deadline."""
from __future__ import annotations

from dataclasses import dataclass
from time import monotonic, sleep
from typing import Literal

from .ui_selector_actions import _UIA_E_ELEMENTNOTAVAILABLE, validate_wait_timeout


@dataclass(frozen=True)
class DispatchResult:
    status: Literal["not_sent", "sent", "unknown"]
    reason: str | None = None
    stage: int | None = None
    candidates: int | None = None


def _find(criteria, parent):
    from pywinauto.findwindows import find_elements

    return find_elements(
        **criteria, backend="uia", parent=parent, top_level_only=parent is None,
        visible_only=True, enabled_only=False,
    )


def _prepare_invoke(element):
    from pywinauto.controls.uiawrapper import UIAWrapper

    return UIAWrapper(element).iface_invoke.Invoke


def invoke_button(path: tuple[dict[str, str], ...], *, timeout: int | float) -> DispatchResult:
    """Use one deadline for readiness and dispatch, with at most one physical send.

    Zero allows one immediate readiness and dispatch check. For a positive budget,
    an in-flight provider call can return late, but no new call starts after expiry.
    """
    timeout = validate_wait_timeout(timeout)
    if not path:
        raise ValueError("UIA selector path must contain at least one stage")
    deadline = monotonic() + timeout if timeout else None

    def expired():
        return deadline is not None and monotonic() >= deadline

    def resolve():
        parent = None
        for stage, criteria in enumerate(path, 1):
            if expired():
                return None, DispatchResult("not_sent", "deadline", stage)
            try:
                matches = _find(criteria, parent)
            except Exception as error:
                if getattr(error, "hresult", None) != _UIA_E_ELEMENTNOTAVAILABLE:
                    return None, DispatchResult("not_sent", str(error), stage)
                return None, DispatchResult("not_sent", "stale", stage)
            if expired():
                return None, DispatchResult("not_sent", "deadline", stage)
            if len(matches) != 1:
                reason = "missing" if not matches else "ambiguous"
                return None, DispatchResult("not_sent", reason, stage, len(matches))
            parent = matches[0]
        return parent, None

    while True:
        _, failure = resolve()
        if failure is None:
            # Re-resolve the entire path. A button observed during readiness can be destroyed.
            element, failure = resolve()
            if failure is None:
                try:
                    invoke = _prepare_invoke(element)
                except Exception as error:
                    reason = "stale" if getattr(error, "hresult", None) == _UIA_E_ELEMENTNOTAVAILABLE else str(error)
                    failure = DispatchResult("not_sent", reason, len(path))
                else:
                    if expired():
                        return DispatchResult("not_sent", "deadline", len(path))
                    try:
                        invoke()
                    except Exception as error:
                        return DispatchResult("unknown", str(error), len(path))
                    return DispatchResult("sent")
        if failure.reason not in ("missing", "stale") or deadline is None:
            return failure
        remaining = deadline - monotonic()
        if remaining <= 0:
            return DispatchResult("not_sent", "deadline", failure.stage, failure.candidates)
        sleep(min(0.05, remaining))
        if expired():
            return DispatchResult("not_sent", "deadline", failure.stage, failure.candidates)


class ButtonDispatchError(RuntimeError):
    def __init__(self, result: DispatchResult):
        self.result = result
        super().__init__(f"UIA button dispatch {result.status}: {result.reason}; "
                         f"stage={result.stage}, candidates={result.candidates}")


def press_button(path: tuple[dict[str, str], ...], *, timeout: int | float) -> None:
    """Keep a failed or unconfirmed send from advancing the generated flow."""
    result = invoke_button(path, timeout=timeout)
    if result.status != "sent":
        raise ButtonDispatchError(result)
