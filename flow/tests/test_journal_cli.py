"""The read-only journal tool (`truestep-journal list` / `show`) on hand-made journals in the documented line format."""

from __future__ import annotations

import json
import os
import zlib
from pathlib import Path

import pytest

from truestep.flow import journal_cli as jc

VECTORS = Path(__file__).resolve().parents[1] / "conformance" / "journal" / "line-vectors.json"


def segment(directory: Path, name: str, rows: list[dict], *, torn_tail: bytes = b"") -> Path:
    header = {"v": 1, "t": "Segment", "journalId": "J", "pid": 4242, "host": "h", "bootId": "b"}
    path = directory / name
    path.write_bytes(b"".join(jc.encode_row(r) for r in [header, *rows]) + torn_tail)
    return path


def row(t: str, rev: int, callId: str = "c1", tool: str = "fs.delete_file", **extra) -> dict:
    return {"v": 1, "t": t, "rev": rev, "tool": tool, "callId": callId, "at": "2026-11-25T00:00:00.000Z", "startedAt": "2026-11-25T00:00:00.000Z", **extra}


def test_line_vectors_are_shared_with_the_servers():
    for v in json.loads(VECTORS.read_text())["lines"]:
        body = v["json"].encode()
        assert format(zlib.crc32(body) & 0xFFFFFFFF, "08x") == v["crc32"]
        assert jc.decode_line(body + b"\t" + v["crc32"].encode())["t"] in {"Started", "Finished", "Segment"}


def test_decode_rejects_damage():
    line = jc.encode_row(row("Started", 1)).rstrip(b"\n")
    assert jc.decode_line(line) is not None
    assert jc.decode_line(line[:-1] + b"0") is None or line.endswith(b"0")
    assert jc.decode_line(b"garbage") is None
    assert jc.decode_line(line[:10]) is None


def test_state_is_the_row_with_the_greatest_rev(tmp_path: Path):
    segment(tmp_path, "seg-A.jsonl", [row("Claimed", 1), row("Started", 2), row("Finished", 3, result={"deleted": "x"})])
    entries, _ = jc.scan(tmp_path)
    assert jc.state_of(entries[("fs.delete_file", "c1")]) == "Finished"
    assert [r["t"] for r in entries[("fs.delete_file", "c1")].history] == ["Claimed", "Started", "Finished"]


def test_rows_of_an_adopted_segment_do_not_count_and_copies_count_only_after_their_adopted_row(tmp_path: Path):
    segment(tmp_path, "seg-A.jsonl", [row("Started", 2)])
    copied = {**row("Unknown", 3, cause="OwnerDied"), "adoptedFrom": "seg-A.jsonl"}
    # copy without the commit row: ignored, A still decides
    segment(tmp_path, "seg-B.jsonl", [copied])
    entries, _ = jc.scan(tmp_path)
    assert jc.state_of(entries[("fs.delete_file", "c1")]) == "Started"
    # with the commit row: B decides and A is ignored
    segment(tmp_path, "seg-B.jsonl", [copied, {"v": 1, "t": "Adopted", "from": "seg-A.jsonl", "count": 1}])
    entries, _ = jc.scan(tmp_path)
    assert jc.state_of(entries[("fs.delete_file", "c1")]) == "Unknown"


def test_a_torn_last_line_is_ignored(tmp_path: Path):
    line = jc.encode_row(row("Finished", 3))
    segment(tmp_path, "seg-A.jsonl", [row("Started", 2)], torn_tail=line[: len(line) // 2])
    entries, segs = jc.scan(tmp_path)
    assert jc.state_of(entries[("fs.delete_file", "c1")]) == "Started"


def test_list_and_show(tmp_path: Path, capsys):
    segment(tmp_path, "seg-A.jsonl", [row("Started", 2), row("Finished", 3, "c2", "fs.copy_file"), row("Unknown", 2, "c3", cause="OwnerDied")])
    assert jc.main(["--dir", str(tmp_path), "list", "--json"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert {(i["callId"], i["state"]) for i in listed} == {("c1", "Started"), ("c2", "Finished"), ("c3", "Unknown")}
    assert jc.main(["--dir", str(tmp_path), "list", "--state", "unknown", "--json"]) == 0
    assert [i["callId"] for i in json.loads(capsys.readouterr().out)] == ["c3"]
    assert jc.main(["--dir", str(tmp_path), "show", "c3"]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown[0]["rows"][0]["cause"] == "OwnerDied"
    assert jc.main(["--dir", str(tmp_path), "show", "nope"]) == 1


@pytest.mark.skipif(os.name == "nt", reason="the journal server locks segments with POSIX flock")
def test_owner_is_alive_while_its_segment_lock_is_held(tmp_path: Path):
    import fcntl

    path = segment(tmp_path, "seg-A.jsonl", [row("Started", 2)])
    assert jc.owner_status(tmp_path, "seg-A.jsonl") == "dead"
    fd = os.open(path, os.O_RDWR)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert jc.owner_status(tmp_path, "seg-A.jsonl") == "alive"
        entries, segs = jc.scan(tmp_path)
        assert jc.owner_status(tmp_path, entries[("fs.delete_file", "c1")].segment) == "alive"
    finally:
        os.close(fd)


@pytest.mark.parametrize("name", jc.MUTATING)
def test_mutating_commands_are_not_implemented_and_say_so(name: str, tmp_path: Path, capsys):
    assert jc.main(["--dir", str(tmp_path), name]) == 2
    assert "not implemented" in capsys.readouterr().err
