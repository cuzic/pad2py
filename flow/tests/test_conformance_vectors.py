"""Golden vectors: schema validity, replay against pad_action_lib, and no drift."""
from __future__ import annotations

import copy
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

CONF = Path(__file__).resolve().parents[1] / "conformance"
sys.path.insert(0, str(CONF / "tools"))
import export_vectors  # noqa: E402
import vector_runner  # noqa: E402

VECTORS = CONF / "vectors"
SCHEMA = json.loads((VECTORS / "schema.json").read_text(encoding="utf-8"))
FILES = sorted(VECTORS.glob("*/*.json"))
ALL = [(p, v) for p in FILES for v in json.loads(p.read_text(encoding="utf-8"))["vectors"]]

posix_only = pytest.mark.skipif(os.name != "posix", reason="the exporter and its drift check are POSIX-only")


def test_schema_is_valid_and_files_exist() -> None:
    Draft202012Validator.check_schema(SCHEMA)
    assert FILES


@pytest.mark.parametrize("path", FILES, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_file_validates_against_schema(path: Path) -> None:
    doc = json.loads(path.read_text(encoding="utf-8"))
    Draft202012Validator(SCHEMA).validate(doc)
    assert doc["formatVersion"] == 1


def test_ids_are_unique_and_match_layout() -> None:
    ids = [v["id"] for _, v in ALL]
    assert len(ids) == len(set(ids))
    for p, v in ALL:
        assert p.parent.name == v["area"] and p.stem == v["action"]


def test_error_codes_are_the_schema_enum() -> None:
    enum = SCHEMA["$defs"]["errorCode"]["enum"]
    assert sorted(vector_runner.ERROR_CODES) == sorted(enum)
    used = set(vector_runner.ERROR_BY_TYPE.values()) | set(vector_runner.ERROR_BY_VECTOR.values())
    assert used <= set(enum)


@pytest.mark.parametrize("vec", [v for _, v in ALL], ids=lambda v: v["id"])
def test_vector_replays_against_reference(vec: dict) -> None:
    assert vector_runner.matches_expect(vec["expect"], vector_runner.run_vector(vec)) == []


@posix_only
def test_vector_files_are_up_to_date() -> None:
    built = export_vectors.build()
    assert sorted(built) == sorted(f"{p.parent.name}/{p.name}" for p in FILES), "stale or missing vector files"
    for rel, vecs in built.items():
        assert (VECTORS / rel).read_text(encoding="utf-8") == export_vectors.file_text(vecs), rel


@posix_only
def test_check_mode_passes_and_vm_change_guard_exists() -> None:
    assert export_vectors.main(["--check"]) == 0


def test_vm_verified_vectors_are_exactly_the_audited_ones() -> None:
    vm = {v["id"] for _, v in ALL if v["provenance"] == "vm-verified"}
    assert vm == set(export_vectors.PROV["vmVerified"])
    assert not vm & set(export_vectors.PROV["guessedAfterAudit"])


# ----------------------------------------------------------- vm-verified guard (FI6 round 2)


def test_vm_verified_vectors_are_reconfirmed() -> None:
    """A vector (action, args or expect) that changed without `--reconfirm <id>` fails here."""
    assert export_vectors.vm_guard([v for _, v in ALL], export_vectors.PROV) == []


def test_vm_guard_detects_a_changed_expectation_or_arguments() -> None:
    vectors = copy.deepcopy([v for _, v in ALL])
    target = next(v for v in vectors if v["provenance"] == "vm-verified")
    target["expect"] = {"result": "tampered"}
    assert export_vectors.vm_guard(vectors, export_vectors.PROV) == [target["id"]]
    # the evidence binds inputs and outcome: changing the args alone is detected as well
    vectors = copy.deepcopy([v for _, v in ALL])
    target = next(v for v in vectors if v["provenance"] == "vm-verified")
    target["args"] = {**target["args"], "Extra": "x"}
    assert export_vectors.vm_guard(vectors, export_vectors.PROV) == [target["id"]]
    # a vm-verified vector without a recorded commit is unconfirmed as well
    prov = copy.deepcopy(export_vectors.PROV)
    del prov["vmVerified"][target["id"]]["reconfirmedAt"]
    assert target["id"] in export_vectors.vm_guard([v for _, v in ALL], prov)


@posix_only
def test_export_requires_per_vector_reconfirmation(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    prov = copy.deepcopy(export_vectors.PROV)
    vid = next(iter(prov["vmVerified"]))
    other = list(prov["vmVerified"])[1]
    prov["vmVerified"][vid]["vectorSha256"] = "0" * 64
    prov["vmVerified"][other]["vectorSha256"] = "0" * 64
    monkeypatch.setattr(export_vectors, "PROV", prov)
    monkeypatch.setattr(export_vectors, "PROVENANCE_FILE", Path(os.devnull))
    head = subprocess.run(["git", "-C", str(CONF), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    assert export_vectors.main([]) == 1  # nothing listed: refused
    assert export_vectors.main(["--reconfirmed-at", head]) == 1  # no id
    assert export_vectors.main(["--reconfirm", vid, "--reconfirmed-at", head]) == 1  # the other changed id is not listed
    assert export_vectors.main(["--reconfirm", vid, "--reconfirm", other]) == 1  # no commit
    assert export_vectors.main(["--reconfirm", vid, "--reconfirm", other, "--reconfirmed-at", "deadbeef" * 5]) == 1  # no such commit
    with pytest.raises(SystemExit):  # a dangling option is an error, not an IndexError
        export_vectors.main(["--reconfirm", vid, "--reconfirm", other, "--reconfirmed-at"])
    out = capsys.readouterr().out
    assert "NOT RE-CONFIRMED" in out
    if export_vectors.commit_exists("deadbeef" * 5)[0] is not None:  # a shallow clone cannot say "does not exist"
        assert "does not exist" in out


def test_option_without_value_is_an_error_not_an_index_error() -> None:
    with pytest.raises(SystemExit):
        export_vectors._option_values(["--reconfirmed-at"], "--reconfirmed-at")


def test_commit_exists_distinguishes_missing_from_unavailable() -> None:
    ok, why = export_vectors.commit_exists("deadbeef" * 5)
    if ok is None:
        pytest.skip(f"git cannot decide here: {why}")
    assert ok is False
    assert export_vectors.commit_exists("0" * 40, repo=Path(os.devnull))[0] is None  # not a repository: unavailable, with a reason


def test_reconfirmed_commits_are_full_hashes_that_exist() -> None:
    commits = {e["reconfirmedAt"] for e in export_vectors.PROV["vmVerified"].values()}
    assert all(re.fullmatch(r"[0-9a-f]{40}", c) for c in commits)
    for c in sorted(commits):
        exists, why = export_vectors.commit_exists(c)
        if not exists:  # 取り込み前のリポジトリのコミット(履歴なしで取り込んだので、ここの履歴にはない)
            pytest.skip(f"existence of commit {c} was not checked: {why or 'not in this history (imported without history)'}")


def test_vm_evidence_expectations_match_the_vectors() -> None:
    """`evidenceExpect` is written by hand from the VM note; the vector must satisfy it."""
    by_id = {v["id"]: v for _, v in ALL}
    hand = {k: e["evidenceExpect"] for k, e in export_vectors.PROV["vmVerified"].items() if "evidenceExpect" in e}
    assert "Variables.JoinDataTable.table_join_inner" in hand
    for vid, expect in hand.items():
        assert vector_runner.matches_expect(expect, by_id[vid]["expect"]) == [], vid


def test_findings_evidence_is_verified_against_the_pinned_commit() -> None:
    findings = export_vectors.findings_text()
    if findings is None:
        pytest.skip(f"{export_vectors.PAD2PY_REPO} at commit {export_vectors.FINDINGS_COMMIT} is not available: "
                    "the findings evidence of the vm-verified vectors was NOT verified")
    for vid, e in export_vectors.PROV["vmVerified"].items():
        if e["evidenceFrom"] == "findings":
            assert export_vectors._norm(e["evidence"]) in export_vectors._norm(findings), vid


# ------------------------------------------------------------------ tables and numbers


def test_table_columns_come_from_the_result_not_the_first_argument() -> None:
    by_id = {v["id"]: v for _, v in ALL}
    cols = lambda vid: by_id[vid]["expect"]["result"]["$table"]["columns"]  # noqa: E731
    assert cols("Variables.JoinDataTable.table_join_inner") == ["Name", "Age", "Name (2)", "City"]
    assert cols("Variables.AddColumnToDataTable.table_insert_column") == ["a", "new", "b"]
    assert cols("Variables.AddColumnToDataTable.table_add_column_with_default") == ["a", "b"]
    assert cols("Variables.DeleteColumnFromDataTable.table_delete_column_by_name") == ["b"]


def test_table_node_rejects_ragged_rows_and_underivable_columns() -> None:
    with pytest.raises(vector_runner.TableError):
        vector_runner.table_node([{"a": 1}, {"a": 2, "b": 3}], None, None)
    with pytest.raises(vector_runner.TableError):
        vector_runner.table_node([], None, None)
    assert vector_runner.table_node([], ["a"], None) == {"$table": {"columns": ["a"], "rows": []}}


def test_numbers_compare_by_exact_decimal_value_and_int_is_distinct() -> None:
    eq = vector_runner.values_equal
    assert eq({"$number": "2"}, {"$number": "2.0"})
    assert eq({"$number": "1.5"}, {"$number": "1.50"})
    assert not eq({"$number": "0.3"}, {"$number": "0.30000000000000004"})  # no tolerance
    assert not eq({"$int": "100"}, {"$number": "100.5"})  # different tags never match
    assert vector_runner.encode_value(1.5, None) == {"$number": "1.5"}


def test_numeric_tag_is_decided_by_value_not_type() -> None:
    from decimal import Decimal

    enc = vector_runner.encode_value
    for v in (2, 2.0, Decimal("2"), Decimal("2.00"), 1e2, -3.0):
        assert list(enc(v, None)) == ["$int"], v
    assert enc(2.0, None) == {"$int": "2"}
    assert enc(Decimal("1234.50"), None) == {"$number": "1234.5"}  # canonical: no trailing zeros
    assert enc(1234.5, None) == {"$number": "1234.5"}
    with pytest.raises(ValueError):
        vector_runner.decode_value({"$number": "2.0"}, Path("/"))  # integral values are $int
    with pytest.raises(ValueError):
        enc(float("nan"), None)


def test_no_integral_or_noncanonical_number_in_the_vector_files() -> None:
    def walk(v):
        if isinstance(v, dict):
            if set(v) == {"$number"}:
                yield v["$number"]
            for x in v.values():
                yield from walk(x)
        elif isinstance(v, list):
            for x in v:
                yield from walk(x)

    for p in FILES:
        for t in walk(json.loads(p.read_text(encoding="utf-8"))):
            assert re.fullmatch(r"-?[0-9]+\.[0-9]*[1-9]", t), (p.name, t)


def test_encoder_errors_are_not_recorded_as_expected_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    """An encoder / harness error must fail the export, even for a vector that has an expected error."""
    vid = "Variables.AddRowToDataTable.table_add_row_list_wrong_length_raises"
    vec = next(v for _, v in ALL if v["id"] == vid)
    assert vector_runner.run_vector(vec)["error"]["code"] == "InvalidArgument"  # the reference's own error
    monkeypatch.setitem(vector_runner.ADAPTERS, vec["action"], lambda kw: [{"a": 0.1 + 0.2}])
    with pytest.raises(ValueError, match="artefact"):
        vector_runner.run_vector({**vec, "id": "x"})
    def bad_adapter(kw):
        raise vector_runner.HarnessError("bad input")
    monkeypatch.setitem(vector_runner.ADAPTERS, vec["action"], bad_adapter)
    with pytest.raises(vector_runner.HarnessError):
        vector_runner.run_vector(vec)


def test_float_artefacts_are_refused_and_no_float_or_decimal_tags_exist() -> None:
    with pytest.raises(ValueError):
        vector_runner.encode_value(3.7 - 3, None)  # 0.7000000000000002
    text = "".join(p.read_text(encoding="utf-8") for p in FILES)
    assert '"$float"' not in text and '"$decimal"' not in text
