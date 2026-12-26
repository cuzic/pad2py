"""The combination of the tool's own check and an observed ``expect`` (ui.md section 9.2). Pure.

``own`` and ``exp`` are verification dicts (``status``, ``reasonCode``, ``reason``, ``evidence``); ``exp`` is None when no
``expect`` was passed. The result is a verification dict.

    own \\ expect    Verified       VerificationFailed   Unverifiable(expect's reason)           not passed
    Verified        Verified       VerificationFailed   Unverifiable (selfCheck: Verified)      Verified
    Unverifiable    Verified       VerificationFailed   Unverifiable (expect's reason)          Unverifiable (own reason)
    VerificationFailed  VF         VF                   VF                                      VF
"""
from __future__ import annotations

from typing import Optional

from .model import verification

V, U, F = "Verified", "Unverifiable", "VerificationFailed"


def _ev(v: dict) -> dict:
    return dict(v.get("evidence") or {})


def _own_note(own: dict):
    return {"status": own["status"], **({"reasonCode": own["reasonCode"]} if own.get("reasonCode") else {}),
            **({"reason": own["reason"]} if own.get("reason") else {})}


def combine(own: dict, exp: Optional[dict]) -> dict:
    if own["status"] == F:
        out = dict(own)
        if exp is not None:
            out["evidence"] = {**_ev(own), "expect": exp["status"]}
        return out
    if exp is None:
        return own
    if exp["status"] == F:
        return {**exp, "evidence": {**_ev(exp), "selfCheck": _own_note(own)}}
    if exp["status"] == V:
        if own["status"] == V:
            return {**exp, "evidence": {**_ev(own), **_ev(exp)}}
        return {**exp, "evidence": {**_ev(exp), "selfCheck": _own_note(own)}}
    # expect Unverifiable: the weaker part is not hidden, an own Verified is never lowered silently
    return {**exp, "evidence": {**_ev(exp), "selfCheck": own["status"] if own["status"] == V else _own_note(own)}}
