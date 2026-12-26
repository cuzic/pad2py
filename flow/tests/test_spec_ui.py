"""UI selectors and expectations (spec/ui.md): schemas, examples, data tables, static-position vectors."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

SPEC = Path(__file__).resolve().parents[1] / "spec"
SCHEMA_FILES = {"selectors": "selectors.schema.json", "expectations": "expectations.schema.json"}
_schemas = {p.name: json.loads(p.read_text(encoding="utf-8")) for p in (SPEC / "schema").glob("*.schema.json")}
_registry = Registry().with_resources((uri, Resource.from_contents(s)) for n, s in _schemas.items() for uri in (n, s["$id"]))


def load(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def validator(kind: str) -> Draft202012Validator:
    return Draft202012Validator(_schemas[SCHEMA_FILES[kind]], registry=_registry)


def files(validity: str) -> list[Path]:
    return sorted((SPEC / "examples" / "ui" / validity).glob("*.json"))


def kind_of(p: Path) -> str:
    return p.name.split(".")[-2]


def leaves(errors):
    for e in errors:
        if e.context:
            yield from leaves(e.context)
        yield e


INVALID_REASON = {
    "approved-without-approver.expectations.json": ("positions/main.3/approval", "required"),
    "absent-before.expectations.json": ("positions/main.3/expect", "oneOf"),
    "derived-null-without-reason.expectations.json": ("positions/main.0", "required"),
    "selectors-hash-in-file.expectations.json": ("", "additionalProperties"),
    "iteration-in-position.expectations.json": ("positions", "pattern"),
    "processname-in-control-path.selectors.json": ("screens/Gauntlet/controls/Name field/path/0/match", "enum"),
    "regex-operator.selectors.json": ("screens/Gauntlet/window/0/match/Name", "enum"),
    "controltype-as-match.selectors.json": ("screens/Gauntlet/controls/Name field/path/0/match", "enum"),
}


@pytest.mark.parametrize("p", files("valid"), ids=lambda p: p.name)
def test_valid_example(p: Path) -> None:
    validator(kind_of(p)).validate(load(p))


@pytest.mark.parametrize("p", files("invalid"), ids=lambda p: p.name)
def test_invalid_example(p: Path) -> None:
    errors = list(validator(kind_of(p)).iter_errors(load(p)))
    assert errors, f"{p.name} unexpectedly validates"
    got = {("/".join(str(x) for x in e.absolute_path), e.validator) for e in leaves(errors)}
    assert INVALID_REASON[p.name] in got, f"{p.name}: got {sorted(got)}"


def test_every_invalid_example_has_a_reason() -> None:
    assert {p.name for p in files("invalid")} == set(INVALID_REASON)


def resolve(sel: dict, ref: str) -> dict:
    screen, _, control = ref.partition("/")
    s = sel["screens"][screen]
    r = {"ref": ref, "window": s["window"]}
    if control:
        r["path"] = s["controls"][control]["path"]
        r["controlType"] = s["controls"][control]["controlType"]
    return r


def test_example_target_selectors_equal_current_resolution() -> None:
    """The load-time check U3 on the shared example pair."""
    sel = load(SPEC / "examples/ui/valid/gauntlet.selectors.json")
    exp = load(SPEC / "examples/ui/valid/gauntlet.expectations.json")
    for pos, v in exp["positions"].items():
        assert v["targetSelector"] == resolve(sel, v["target"]), pos


def test_example_within_ms_is_latency_plus_floor() -> None:
    exp = load(SPEC / "examples/ui/valid/gauntlet.expectations.json")
    floor = exp["derivation"]["floorMs"]
    for v in exp["positions"].values():
        if v["expect"] and v["origin"] == "derived":
            assert v["expect"]["withinMs"] == max(v["evidence"]["latencyMs"]) + floor


def static_position(pos: str) -> str:
    return re.sub(r"#[0-9]+", "", re.sub(r"\[[0-9]+\]", "", pos))


def test_static_position_vectors() -> None:
    vectors = load(SPEC / "data" / "ui-static-position-vectors.json")["vectors"]
    assert vectors
    for v in vectors:
        assert static_position(v["position"]) == v["static"], v


def test_pad_keys_table() -> None:
    d = load(SPEC / "data" / "pad-keys.json")
    names = [n for k in d["keys"] for n in k["names"]]
    assert len(names) == len(set(names)), "duplicate key name"
    assert all(n == n.lower() for n in names)
    vks = [k["vk"] for k in d["keys"]]
    assert all(re.fullmatch(r"0x[0-9A-F]{2}", v) for v in vks) and len(vks) == len(set(vks))
    assert {k["confidence"] for k in d["keys"]} <= {"high", "medium", "uncertain"}
    # the 27 names the reference implementation exercised
    base = {"enter", "tab", "home", "end", "esc", "escape", "backspace", "delete", "left", "right", "up", "down",
            "pageup", "pagedown", "space"} | {f"f{i}" for i in range(1, 13)}
    assert base <= set(names) and len(base) == 27
    assert {"control", "shift", "alt", "win"} <= set(names)


def test_pad_attribute_and_tag_tables() -> None:
    a = load(SPEC / "data" / "pad-selector-attributes.json")
    assert {x["flowir"] for x in a["attributes"]} == {"Name", "AutomationId", "ClassName", "ProcessName"}
    assert {x["flowir"] for x in a["operators"]} == {"eq", "ne", "contains", "startsWith", "endsWith"}
    t = load(SPEC / "data" / "pad-element-tags.json")["tags"]
    assert {"button", "edit", "text", "window", "document"} <= set(t)
    assert set(t["document"]["controlTypes"]) == {"Document", "Edit"}
