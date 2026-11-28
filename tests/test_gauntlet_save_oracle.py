from pathlib import Path

import pytest

from experiments.gauntlet.save_oracle import learn, observe, read_native_archive, record, replay, verdict


EVIDENCE = Path(__file__).resolve().parents[1] / "experiments/gauntlet/evidence"


def test_independent_native_observations_agree():
    samples = [read_native_archive(EVIDENCE / f"pad-native-{name}.zip")
               for name in ("recreate-947e6eba", "duplicate-first-dfd7d584")]
    expected = learn(samples)
    assert expected.value == "Yamada"
    ledger, report = samples[0]
    different = ledger.replace(b"Yamada", b"Other")
    with pytest.raises(ValueError, match="must agree"):
        learn(samples + [(different, {**report, "events": different.decode().splitlines()})])


@pytest.mark.parametrize(("data", "dispatch", "answer"), [
    (b"save\t1\t2026-11-24T04:06:52Z\tbtnSave#1\tYamada\n", "unknown", "confirmed"),
    (b"save\t1\t2026-11-24T04:06:52Z\tbtnSave#1\tOther\n", "complete", "refuted"),
    (b"wrong\t0\t2026-11-24T04:06:52Z\tbtnSave#duplicate\tYamada\n", "complete", "refuted"),
    (b"", "not_sent", "unobserved"),
    (None, "unknown", "unobserved"),
    (b"broken row", "unknown", "unobserved"),
])
def test_save_oracle_depends_on_ledger_and_replays(data, dispatch, answer):
    expected = learn([read_native_archive(EVIDENCE / "pad-native-recreate-947e6eba.zip")])
    fact = observe(b"", data)
    assert verdict(expected, fact) == answer
    event = record(expected, fact, dispatch)
    assert replay(event) == answer
    with pytest.raises(ValueError, match="diverged"):
        replay({**event, "verdict": "tampered"})


def test_checks_only_new_rows_and_refuses_replaced_ledger():
    ledger = b"save\t1\t2026-11-24T04:06:52Z\tbtnSave#1\tYamada\n"
    expected = learn([read_native_archive(EVIDENCE / "pad-native-recreate-947e6eba.zip")])
    second = ledger.replace(b"save\t1", b"save\t2")
    assert verdict(expected, observe(ledger, ledger + second)) == "confirmed"
    assert verdict(expected, observe(b"", ledger + second)) == "refuted"
    assert observe(ledger, b"") is None


def test_visible_acknowledgement_and_input_can_disagree():
    from experiments.gauntlet.save_oracle_views import classify

    assert classify({"input": "Yamada", "status": "保 存 しました"}, "Yamada") == "ack_matches_input"
    assert classify({"input": "Wrong", "status": "保存しました"}, "Yamada") == "ack_input_mismatch"
    assert classify({"input": "Yamada", "status": "保存中…"}, "Yamada") == "unobserved"
    assert classify({"input": "Yamada", "status": None}, "Yamada") == "unobserved"


def test_saved_input_candidate_must_be_supported_by_pad_observation():
    from experiments.gauntlet.save_oracle import bind_saved_input

    expected = learn([read_native_archive(EVIDENCE / "pad-native-recreate-947e6eba.zip")])
    assert bind_saved_input(expected, reference_input="Yamada", planned_input="Aoki").value == "Aoki"
    with pytest.raises(ValueError, match="did not save the planned input"):
        bind_saved_input(expected, reference_input="Other", planned_input="Aoki")


def test_native_binding_needs_distinct_inputs_and_agreement_across_observers():
    from experiments.gauntlet.save_oracle import bind_from_native_runs, rows

    def sample(value):
        ledger = f"save\t1\t2026-11-24T04:06:52Z\tbtnSave#1\t{value}\n".encode()
        report = {
            "designer_idle": True, "errors": [], "events": rows(ledger), "input_before": "",
            "input_after": value, "eventpipe_ready_before_run": True,
            "eventpipe_events": [{"count": 1, "value": value}],
        }
        return ledger, report

    yamada, aoki = sample("Yamada"), sample("Aoki")
    assert bind_from_native_runs([yamada, aoki], planned_input="Mori").value == "Mori"
    with pytest.raises(ValueError, match="distinct"):
        bind_from_native_runs([yamada, yamada], planned_input="Mori")
    with pytest.raises(ValueError, match="must differ"):
        bind_from_native_runs([yamada, aoki], planned_input="Aoki")
    with pytest.raises(ValueError, match="did not agree"):
        bind_from_native_runs([yamada, (aoki[0], {**aoki[1], "eventpipe_events": []})], planned_input="Mori")
