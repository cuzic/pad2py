import hashlib
import re

from truestep_pywinauto.runner import position as P


def test_grammar_examples_from_the_spec():
    base = P.entry("main")
    assert P.stmt(base, 3) == "main.3"
    assert P.stmt(P.iteration("main.3", 2), 1) == "main.3[2].1"
    assert P.stmt(P.callee("main.5", "send_report"), 0) == "main.5:send_report.0"
    assert P.stmt(P.iteration(P.stmt(P.branch("main.4", "b"), 1), 3), 0) == "main.4.b.1[3].0"
    assert P.catch_arm("main.4", 1) == "main.4.c1" and P.branch("main.4", "f") == "main.4.f"
    assert P.fan_out("main.4[1].0", 2) == "main.4[1].0#2"
    for pos in ("main.3[2].1", "main.5:send_report.0", "main.4.b.1[3].0", "main.4[1].0#2", "main.3.t.0", "a%E3%81%82.0.o"):
        assert P.POSITION_RE.match(pos), pos
    assert not P.POSITION_RE.match("main.x")


def test_flow_names_are_percent_encoded_in_utf8_uppercase():
    assert P.encode_flow_name("a-b_C9") == "a-b_C9"
    assert P.encode_flow_name("a b") == "a%20b"
    assert P.encode_flow_name("あ") == "%E3%81%82"
    assert P.encode_flow_name("a#b.c") == "a%23b%2Ec"


def test_run_id_and_call_id():
    rid = P.new_run_id()
    assert re.fullmatch(r"r-[0-9A-HJKMNP-TV-Z]{26}", rid)
    assert P.new_run_id() != rid
    assert P.call_id(rid, "main.3[2].1") == f"{rid}/main.3[2].1"


def test_long_call_id_uses_hash_of_the_position():
    rid = "r-" + "0" * 26
    pos = "main" + ".0" * 120
    cid = P.call_id(rid, pos)
    assert cid == f"{rid}/~{hashlib.sha256(pos.encode()).hexdigest()[:32]}" and len(cid) <= 200
    assert P.call_id(rid, "main.0") == f"{rid}/main.0"
