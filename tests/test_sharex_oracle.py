from hashlib import sha256
from pathlib import Path

from dump_daemon.pad2py_cli import convert
from experiments.sharex_oracle.trial import match_hash, pad_source


def test_sharex_pad_source_maps_wait_and_invoke_to_the_same_control():
    template = Path(__file__).resolve().parents[1] / "experiments/gauntlet/flow-from-designer.txt"
    code = convert(pad_source(template.read_text(encoding="utf-8")))
    assert "# TODO" not in code
    assert "wait_for_window_element(" in code
    assert code.count("auto_id='btnStartHashCheck'") == 2
    assert ".invoke()" in code


def test_hash_result_requires_the_full_sha256():
    wanted = sha256(b"expected").hexdigest()
    assert match_hash("SHA-256: " + wanted.upper(), wanted)
    assert not match_hash("SHA-256: " + sha256(b"wrong").hexdigest(), wanted)
    assert not match_hash("prefix " + wanted + "1", wanted)


def test_checked_in_sharex_python_is_the_designer_roundtrip_conversion():
    experiment = Path(__file__).resolve().parents[1] / "experiments/sharex_oracle"
    native = (experiment / "flow-from-designer.txt").read_text(encoding="utf-8")
    assert convert(native) == (experiment / "generated.py").read_text(encoding="utf-8")


def test_sharex_observer_requires_a_new_digest():
    from experiments.sharex_oracle.trial import fresh_hash

    wanted = sha256(b"expected").hexdigest()
    wrong = sha256(b"wrong").hexdigest()
    assert fresh_hash("", wanted).values == (wanted,)
    assert fresh_hash(wanted, f"SHA-256: {wanted.upper()}").values == ()
    assert fresh_hash(wanted, wrong).values == (wrong,)
    assert fresh_hash("", f"{wanted}\n{wrong}").values == ()


def test_sharex_journal_replays_matching_wrong_and_stale_results(tmp_path):
    from experiments.sharex_oracle.trial import evaluate

    wanted = sha256(b"expected").hexdigest()
    wrong = sha256(b"wrong").hexdigest()
    for name, before, after, verdict in (
        ("fresh", wrong, wanted, "confirmed"),
        ("other-file", "", wrong, "refuted"),
        ("stale", wanted, wanted, "unobserved"),
    ):
        result = evaluate(before, after, wanted, tmp_path / f"{name}.jsonl")
        assert result["verdict"] == verdict
