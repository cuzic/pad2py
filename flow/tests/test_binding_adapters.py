"""Binding adapters (catalog-and-binding.md section 2): the schemas, the shipped pad-ui
adapter file, the source-catalog generator rules, and the UI pipeline binder."""
import hashlib
import json
import pathlib

import pytest
from jsonschema import Draft202012Validator

from truestep.flow import source_catalog
from truestep_pywinauto.runner import adapters as runner_adapters
from truestep_pywinauto.runner import errors
from truestep_pywinauto.runner.binding import load_binding
from truestep_pywinauto.runner.check import check

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
SPEC = ROOT / "spec"


def load(p):
    return json.loads(pathlib.Path(p).read_text(encoding="utf-8"))


def validator(name):
    return Draft202012Validator(load(SPEC / "schema" / name))


# ---- schemas ----

def test_adapters_schema_is_valid():
    Draft202012Validator.check_schema(load(SPEC / "schema" / "adapters.schema.json"))


def test_shipped_pad_ui_adapters_validate_and_pin_the_current_source_catalog():
    doc = load(ROOT / "adapters" / "pad-ui.adapters.json")
    validator("adapters.schema.json").validate(doc)
    assert doc["flowirAdapters"] == "0.1"
    assert len(doc["adapters"]) == 6
    assert {a["provenance"] for a in doc["adapters"]} == {"guessed"}
    assert doc["sourceCatalog"]["name"] == "flowir-pad-source"
    fresh = hashlib.sha256((ROOT / "catalogs" / "pad.catalog.json").read_bytes()).hexdigest()
    assert doc["sourceCatalog"]["sha256"] == fresh


def test_runner_fixture_adapters_validate():
    doc = load(HERE / "fixtures" / "runner" / "pad-fs.adapters.json")
    validator("adapters.schema.json").validate(doc)


def test_adapters_schema_rejects_mixed_forms():
    v = validator("adapters.schema.json")
    bad = {"flowirAdapters": "0.1",
           "adapters": [{"capability": "pad.file.copy", "tool": "fs.copy_file", "provenance": "guessed",
                         "args": {"source": {"from": "Files", "const": "/x"}}}]}
    assert list(v.iter_errors(bad))


def _binding_doc(**kw):
    doc = {"flowirBinding": "0.2", "name": "t",
           "catalogs": [{"path": "c.json", "sha256": "a" * 64}],
           "servers": {"fs": {"transport": "stdio", "command": ["x"], "version": "1", "sha256": "a" * 64}},
           "capabilities": {"pad.file.copy": {"server": "fs", "tool": "fs.copy_file",
                                              "adapter": "pad.file.copy/fs.copy_file"}}}
    doc.update(kw)
    return doc


def test_binding_schema_takes_adapters_and_ui_launch_and_close():
    v = validator("binding.schema.json")
    v.validate(_binding_doc(
        adapters=[{"path": "a.json", "sha256": "b" * 64}],
        ui={"selectors": {"path": "s.json", "sha256": "c" * 64},
            "launch": {"allow": [{"name": "notepad", "args": "none"},
                                 {"path": "C:\\Windows\\notepad.exe", "args": "any", "sha256": "d" * 64}]},
            "close": {"ownPidsOnly": False}}))


def test_binding_schema_rejects_argnames_and_anonymous_allow_entries():
    v = validator("binding.schema.json")
    doc = _binding_doc()
    doc["capabilities"]["pad.file.copy"]["argNames"] = {"Files": "source"}
    assert list(v.iter_errors(doc))
    doc = _binding_doc(ui={"selectors": {"path": "s.json", "sha256": "c" * 64},
                          "launch": {"allow": [{"args": "any"}]}})
    assert list(v.iter_errors(doc))


def test_passthrough_data_matches_the_runner_fallback():
    d = load(SPEC / "data" / "passthrough-codes.json")
    assert len(d["passthrough"]) == 22
    assert frozenset(d["passthrough"]) == runner_adapters._FALLBACK_PASSTHROUGH


# ---- the source-catalog generator ----

def test_generator_declares_shape_only():
    cats = source_catalog.generate()
    for ns, cat in cats.items():
        for a in cat["actions"]:
            assert "callId" not in a["inputSchema"]["properties"], (ns, a["id"])
            assert "callId" not in a["inputSchema"].get("required", []), (ns, a["id"])
    pad = {a["id"]: a for a in cats["pad"]["actions"]}
    assert pad["pad.file.ifFile.exists"]["outputSchema"]["properties"]["result"] == {"type": "boolean"}
    for cap in ("pad.file.copy", "pad.file.delete", "pad.file.move", "pad.file.renameFiles.rename"):
        assert pad[cap]["inputSchema"]["properties"]["Files"] == {}, cap


# ---- load-time behavior through the real loader ----

TOOL = {"id": "fs.copy_file",
        "inputSchema": {"type": "object",
                        "properties": {"source": {}, "destination": {}, "ifExists": {}},
                        "required": ["source", "destination"], "additionalProperties": False}}

ADAPTER = {"capability": "pad.file.copy", "tool": "fs.copy_file", "provenance": "guessed",
           "args": {"source": {"from": "Files"}, "destination": {"from": "Destination"},
                    "ifExists": {"from": "IfFileExists", "ifAbsent": "DoNothing",
                                "map": [["DoNothing", "DoNothing"], ["Overwrite", "Overwrite"]]}},
           "result": {}, "errors": {"otherwise": "pad.file.ActionFailed"}}


def _binding_dir(d, adapter_sha=None):
    (d / "tools.json").write_text(json.dumps({"actions": [TOOL]}), encoding="utf-8")
    ad = {"flowirAdapters": "0.1", "adapters": [ADAPTER]}
    (d / "a.json").write_text(json.dumps(ad), encoding="utf-8")
    ref = {"path": "a.json"}
    if adapter_sha is not None:
        ref["sha256"] = adapter_sha
    raw = {"flowirBinding": "0.2", "name": "t",
           "servers": {"fs": {"transport": "stdio", "command": ["x"]}},
           "catalogs": [{"path": "tools.json"}], "adapters": [ref],
           "capabilities": {"pad.file.copy": {"server": "fs", "tool": "fs.copy_file",
                                              "adapter": "pad.file.copy/fs.copy_file"}}}
    (d / "b.json").write_text(json.dumps(raw), encoding="utf-8")
    return d / "b.json"


def _prog(args):
    return {"flowir": "0.1", "entry": "main", "globals": {"v": {"type": "any"}}, "inputs": {},
            "flows": {"main": {"body": [{"kind": "call", "capability": "pad.file.copy", "args": args}]}}}


def test_tampered_adapter_sha_is_refused(tmp_path):
    b = _binding_dir(tmp_path, adapter_sha="0" * 64)
    with pytest.raises(errors.LoadError) as ei:
        load_binding(b)
    assert "sha256" in str(ei.value)


def test_unmapped_literal_is_refused_at_load(tmp_path):
    b = _binding_dir(tmp_path)
    P, _ = check(_prog({"Files": "/a", "Destination": "/b", "IfFileExists": "AddSequentialSuffix"}),
                 load_binding(b))
    assert any("not mappable" in p for p in P)
    P, _ = check(_prog({"Files": "/a", "Destination": "/b", "IfFileExists": "Overwrite"}),
                 load_binding(b))
    assert P == []


def test_per_call_presence_is_refused_at_load(tmp_path):
    b = _binding_dir(tmp_path)
    P, _ = check(_prog({"Files": "/a"}), load_binding(b))
    assert any("Destination" in p and "not given" in p for p in P)
