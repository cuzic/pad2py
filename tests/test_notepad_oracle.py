import io

from dump_daemon.pad2py_cli import convert
from dump_daemon.pad_action_lib.fcis_runtime import Expectation, Flow, Live, Replay, WindowsBackend, run
from experiments.notepad_oracle.trial import attribution, file_state, source


def test_notepad_generated_save_uses_document_target_and_save_key():
    output = convert(source("pad2py-oracle-test-a", "Suzuki"))
    assert "class_name='Notepad'" in output and "pad2py" in output
    assert "{Control}({A})Suzuki{Control}({S})" in output
    assert "# TODO" not in output


def test_file_state_and_operation_attribution_are_independent():
    flow = Flow()
    conditions = (Expectation("target-content", "target-file", "a.txt", ("Suzuki",)),)
    journal = io.StringIO()
    live = Live(WindowsBackend(), journal, observers={"target-file": lambda _: file_state("before", "Suzuki")})
    result = run(flow, live, expectations=conditions)
    assert run(flow, Replay(journal.getvalue().splitlines()), expectations=conditions) == result
    assert result.judgments[0].verdict == "confirmed"
    assert attribution(result.judgments[0].verdict, exclusive=False) == "unobserved"
    assert attribution(result.judgments[0].verdict, exclusive=True) == "confirmed"
    assert file_state("Suzuki", "Suzuki").values == ()
