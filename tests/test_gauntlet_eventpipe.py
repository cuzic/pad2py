from pathlib import Path
import sys

import pytest

from experiments.gauntlet.eventpipe.prepare import prepare
from experiments.gauntlet.eventpipe_observer import EventPipeObserver


@pytest.mark.parametrize(("records", "expected"), [
    ([{"kind": "commit", "count": 1, "value": "Aoki", "source": "btnSave#1"},
      {"kind": "finished", "lost": 0}], ("Aoki",)),
    ([{"kind": "finished", "lost": 0}], ()),
    ([{"kind": "finished", "lost": 1}], None),
    ([{"kind": "commit", "count": 2, "value": "Aoki", "source": "btnSave#1"},
      {"kind": "finished", "lost": 0}], None),
    ([], None),
])
def test_eventpipe_protocol_requires_complete_capture(records, expected):
    program = f"""
import json
print(json.dumps({{"kind": "ready"}}), flush=True)
assert input() == "stop"
for event in {records!r}:
    print(json.dumps(event), flush=True)
"""
    with EventPipeObserver([sys.executable, "-c", program], 1) as observer:
        assert observer.ready()
        result = observer.observe("SaveCommitted")
        assert (None if result is None else result.values) == expected


def test_eventpipe_fixture_conversion_uses_stable_ids_and_new_value():
    fixture = Path(__file__).resolve().parents[1] / "experiments/gauntlet/flow-from-designer.txt"
    code = prepare(fixture.read_text(encoding="utf-8"), "Aoki")
    scope = {}
    exec(compile(code, "<fixture>", "exec"), scope)
    field, button = scope["flow"].actions
    assert field.value == "Aoki"
    assert dict(field.target.path[-1])["auto_id"] == "txtName"
    assert dict(button.target.path[-2])["auto_id"] == "savePanel"


@pytest.mark.parametrize(("primary_commits", "ends", "verdict", "reason"), [
    (["record-a"], True, "confirmed", "matching_closed_operation"),
    ([], True, "unobserved", "no_matching_commit"),
    (["record-a", "record-a"], True, "refuted", "commit_count_or_value_mismatch"),
    (["record-b"], True, "refuted", "wrong_target"),
    (["record-a"], False, "unobserved", "operation_boundary_missing"),
])
def test_operation_oracle_uses_ids_and_closes_before_counting(primary_commits, ends, verdict, reason):
    import json
    from dump_daemon.pad_action_lib.fcis_runtime import judge
    from experiments.gauntlet.eventpipe.check_correlation import plan

    _, (expectation,) = plan()
    records = [
        ("started", "op-a", "record-a"),
        ("started", "op-b", "record-a"),
        ("committed", "op-b", "record-a"),
        ("finished", "op-b", "record-a"),
    ]
    records += [("committed", "op-a", target) for target in primary_commits]
    if ends:
        records.append(("finished", "op-a", "record-a"))
    records.append(("batch_finished", "", ""))
    payloads = [json.dumps(dict(sequence=number, phase=phase, operation=operation, target=target, value="Mori"))
                for number, (phase, operation, target) in enumerate(records, 1)]
    result = judge(expectation, {"status": "observed", "values": payloads})
    assert (result.verdict, result.reason) == (verdict, reason)
    assert result.commit_sequences == tuple(range(5, 5 + len(primary_commits)))
    assert judge(expectation, {"status": "observed", "values": payloads[:-1]}).reason == "capture_incomplete"
    assert judge(expectation, {"status": "observed", "values": payloads[1:]}).reason == "invalid_event"


def test_transmitted_ids_are_in_the_plan_and_expected_operation():
    import json
    from experiments.gauntlet.eventpipe.check_correlation import plan

    ids = ("253c6def19dc4b93a5b80ef5c97d66e0", "9496e12f3d2941b58e36fb31ede8c912")
    flow, (expectation,) = plan(ids)
    writes = [action for action in flow.actions if action.operation == "set_text"]
    assert tuple(action.value for action in writes) == ids
    assert [dict(action.target.path[-1])["auto_id"] for action in writes] == [
        "txtPrimaryOperation", "txtForeignOperation",
    ]
    assert json.loads(expectation.subject) == [ids[0], "record-a"]
