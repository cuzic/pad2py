from types import SimpleNamespace

import pytest

from dump_daemon.pad_action_lib import ui_dispatch as dispatch


PATH = ({"title": "Gauntlet"}, {"auto_id": "savePanel"}, {"title": "保存"})


@pytest.mark.parametrize(
    ("mode", "status", "reason", "stage", "candidates", "sent"),
    [
        ("plain", "sent", None, None, None, ["old"]),
        ("late", "sent", None, None, None, ["old"]),
        ("missing", "not_sent", "deadline", 2, 0, []),
        ("ambiguous", "not_sent", "ambiguous", 2, 2, []),
        ("recreated", "sent", None, None, None, ["new"]),
        ("late_prepare", "not_sent", "deadline", 3, None, []),
        ("lost_response", "unknown", "response lost", 3, None, ["old"]),
    ],
)
def test_invoke_button_uses_single_deadline_and_never_resends(
    monkeypatch, mode, status, reason, stage, candidates, sent,
):
    clock = 0.0
    resolved_buttons = 0
    sends = []
    root, panel = object(), object()

    def advance(seconds):
        nonlocal clock
        clock += seconds

    def find(criteria, parent):
        nonlocal resolved_buttons
        assert clock < 0.2
        if parent is None:
            assert criteria == PATH[0]
            return [root]
        if parent is root:
            assert criteria == PATH[1]
            if mode == "ambiguous":
                return [panel, object()]
            return [] if mode == "missing" else [panel]
        assert parent is panel and criteria == PATH[2]
        if mode == "late" and clock < 0.1:
            return []
        resolved_buttons += 1
        return [SimpleNamespace(generation="new" if mode == "recreated" and resolved_buttons > 1 else "old")]

    def prepare(element):
        if mode == "late_prepare":
            advance(0.2)

        def invoke():
            sends.append(element.generation)
            if mode == "lost_response":
                raise RuntimeError("response lost")

        return invoke

    monkeypatch.setattr(dispatch, "monotonic", lambda: clock)
    monkeypatch.setattr(dispatch, "sleep", advance)
    monkeypatch.setattr(dispatch, "_find", find)
    monkeypatch.setattr(dispatch, "_prepare_invoke", prepare)
    assert dispatch.invoke_button(PATH, timeout=0.2) == dispatch.DispatchResult(status, reason, stage, candidates)
    assert sends == sent


@pytest.mark.parametrize("change", [None, "different-target", "physical-press", "text-wait"])
def test_experimental_conversion_only_pairs_the_same_uia_button(tmp_path, change):
    from pathlib import Path
    from dump_daemon.pad2py_cli import main

    fixture = Path(__file__).resolve().parents[1] / "experiments/gauntlet/flow-from-designer.txt"
    source = fixture.read_text(encoding="utf-8")
    if change == "different-target":
        source = source.replace("Element: appmask['Gauntlet']['Save button']", "Element: appmask['Gauntlet']['Name field']")
    elif change == "physical-press":
        source = source.replace("Simulate: False", "Simulate: True")
    elif change == "text-wait":
        source = source.replace(
            "WindowToContainElement Element: appmask['Gauntlet']['Save button']",
            "WindowToContainText Window: appmask['Gauntlet'] Text: $'''保存'''",
        )
    input_path = tmp_path / "flow.txt"
    input_path.write_text(source, encoding="utf-8")
    normal = tmp_path / "normal.py"
    trial = tmp_path / "trial.py"
    assert main(["--strict", str(input_path), "-o", str(normal)]) == 0
    assert main(["--strict", "--experimental-ui-dispatch", str(input_path), "-o", str(trial)]) == 0
    code = trial.read_text(encoding="utf-8")
    if change is None:
        assert "ui_dispatch.press_button(" in code
        assert "'title': '保存', 'control_type': 'Button'" in code
        assert "timeout=5" in code
        assert "wait_for_window_element(" not in code
        assert ".invoke()" not in code
    else:
        assert trial.read_bytes() == normal.read_bytes()


def test_experimental_conversion_pairs_inside_nested_blocks(tmp_path):
    from pathlib import Path
    from dump_daemon.pad2py_cli import main

    fixture = Path(__file__).resolve().parents[1] / "experiments/gauntlet/flow-from-designer.txt"
    wait = "WAIT (UIAutomation.WaitForWindowContent.WindowToContainElement"
    press = "UIAutomation.PressButton Button: appmask['Gauntlet']['Save button'] Simulate: False"
    source = (
        fixture.read_text(encoding="utf-8")
        .replace(wait, "IF 1 = 1 THEN\n    " + wait)
        .replace(press, "    " + press + "\nEND")
    )
    input_path = tmp_path / "flow.txt"
    input_path.write_text(source, encoding="utf-8")
    trial = tmp_path / "trial.py"
    assert main(["--strict", "--experimental-ui-dispatch", str(input_path), "-o", str(trial)]) == 0
    code = trial.read_text(encoding="utf-8")
    assert "    ui_dispatch.press_button(" in code
    assert "wait_for_window_element(" not in code
