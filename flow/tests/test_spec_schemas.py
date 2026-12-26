"""The flow spec schemas (spec/schema): examples, the generated catalog, expression vectors, secret-store AEAD."""
from __future__ import annotations

import base64
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "spec"
SCHEMAS = {p.name: json.loads(p.read_text(encoding="utf-8")) for p in sorted((SPEC / "schema").glob("*.schema.json"))}
REGISTRY = Registry().with_resources(
    (uri, Resource.from_contents(s)) for name, s in SCHEMAS.items() for uri in (name, s["$id"])
)
KINDS = {"program": "program.schema.json", "binding": "binding.schema.json",
         "secrets": "secrets.schema.json", "catalog": "catalog.schema.json"}
EXPR_VECTORS = ROOT / "conformance" / "expr-net" / "vectors.json"
GEN = ROOT / "conformance" / "expr-net" / "gen.fsx"


def validator(name: str) -> Draft202012Validator:
    return Draft202012Validator(SCHEMAS[name], registry=REGISTRY)


def load(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def catalog_rule_violations(cat: dict) -> list[str]:
    """Rules across fields of one action (catalog-and-binding.md section 1)."""
    out = []
    # A source catalog (truestep-*-source) declares the shape only: it keeps requiresCallId but
    # carries no callId parameter (catalog-and-binding.md section 4a), so the callId-parameter
    # rule below does not apply to it.
    source = (cat.get("server") or {}).get("name", "").endswith("-source")
    for a in cat["actions"]:
        s, ann, props = a["safety"], a["annotations"], a["inputSchema"]["properties"]
        req = set(a["inputSchema"].get("required", []))
        if a["requiresCallId"] != (not s["idempotent"]):
            out.append(f"{a['id']}: requiresCallId must equal 'worst case not idempotent'")
        if not source and a["requiresCallId"] != ("callId" in props and "callId" in req):
            out.append(f"{a['id']}: callId must be a required parameter exactly when requiresCallId")
        if ann != {"readOnlyHint": s["effect"] == "ReadOnly", "destructiveHint": s["effect"] == "Destructive",
                   "idempotentHint": s["idempotent"], "openWorldHint": ann["openWorldHint"]}:
            out.append(f"{a['id']}: annotations not derived from safety")
        if "acquires" in (a.get("resource") or {}) and (not s["idempotent"] or a["requiresCallId"]):
            out.append(f"{a['id']}: an acquires action must be idempotent with requiresCallId false")
        codes = [e["code"] for e in a["errors"]]
        if len(codes) != len(set(codes)):
            out.append(f"{a['id']}: duplicate error codes")
    return out


def _leaves(errors):
    for e in errors:
        if e.context:
            yield from _leaves(e.context)
        yield e


INVALID_REASON: dict[str, tuple[str, str]] = {
    "program/bare-json-number.program.json": ("flows/main/body/0/value", "oneOf"),
    "program/callid-in-args.program.json": ("flows/main/body/0/args", "not"),
    "program/catch-without-codes.program.json": ("flows/main/body/0/catch/0", "required"),
    "program/culture-en-us.program.json": ("culture", "enum"),
    "program/datetime-without-offset.program.json": ("globals/t/init/$datetime", "pattern"),
    "program/extra-field-on-statement.program.json": ("flows/main/body/0", "unevaluatedProperties"),
    "program/number-integral-value.program.json": ("globals/x/init/$number", "pattern"),
    "program/number-leading-zero.program.json": ("globals/x/init/$number", "pattern"),
    "program/plain-array-expression.program.json": ("flows/main/body/0/value", "oneOf"),
    "program/secret-with-value.program.json": ("flows/main/body/0/args/password/$secret", "additionalProperties"),
    "program/secret-with-version.program.json": ("flows/main/body/0/args/password/$secret", "additionalProperties"),
    "program/throw-without-flow-prefix.program.json": ("flows/main/body/0/code", "pattern"),
    "program/try-without-catch-or-finally.program.json": ("flows/main/body/0", "anyOf"),
    "program/unknown-kind.program.json": ("flows/main/body/0/kind", "enum"),
    "program/while-without-max.program.json": ("flows/main/body/0", "required"),
    "binding/http-with-secret-store.binding.json": ("servers/office", "not"),
    "binding/plaintext-credential.binding.json": ("connections/crm/credentials/password", "type"),
    "binding/stdio-without-pin.binding.json": ("servers/fs", "required"),
    "binding/unknown-effect.binding.json": ("capabilities/fs.copy_file/safety/effect", "enum"),
    "secrets/plaintext-value.secrets.json": ("secrets/portal.password/versions/1", "additionalProperties"),
    "secrets/wrong-alg.secrets.json": ("secrets/portal.password/versions/1/alg", "const"),
    "catalog/acquires-not-idempotent.catalog.json": ("actions/0/requiresCallId", "const"),
    "catalog/no-verification.catalog.json": ("actions/0", "required"),
    "catalog/open-input-schema.catalog.json": ("actions/0/inputSchema/additionalProperties", "const"),
}


def examples(kind: str, validity: str) -> list[Path]:
    return sorted((SPEC / "examples" / kind / validity).glob("*.json"))


def test_schemas_are_valid() -> None:
    assert set(SCHEMAS) >= set(KINDS.values()) | {"expr-vectors.schema.json"}
    for s in SCHEMAS.values():
        Draft202012Validator.check_schema(s)


@pytest.mark.parametrize("kind", sorted(KINDS))
def test_every_kind_has_valid_and_invalid_examples(kind: str) -> None:
    assert examples(kind, "valid") and examples(kind, "invalid")


@pytest.mark.parametrize("path", [p for k in KINDS for p in examples(k, "valid")], ids=lambda p: f"{p.parent.parent.name}/{p.name}")
def test_valid_example(path: Path) -> None:
    kind = path.parent.parent.name
    doc = load(path)
    validator(KINDS[kind]).validate(doc)
    if kind == "catalog":
        assert catalog_rule_violations(doc) == []


@pytest.mark.parametrize("path", [p for k in KINDS for p in examples(k, "invalid")], ids=lambda p: f"{p.parent.parent.name}/{p.name}")
def test_invalid_example(path: Path) -> None:
    kind = path.parent.parent.name
    doc = load(path)
    errors = list(validator(KINDS[kind]).iter_errors(doc))
    if kind == "catalog" and not errors:
        assert catalog_rule_violations(doc), f"{path.name} is neither schema-invalid nor rule-invalid"
        return
    assert errors, f"{path.name} unexpectedly validates"
    # the example must fail for the reason it is named after: some error of the instance path and keyword
    expected = INVALID_REASON[f"{kind}/{path.name}"]
    got = {("/".join(str(x) for x in e.absolute_path), e.validator) for e in _leaves(errors)}
    assert expected in got, f"{path.name}: expected {expected}, got {sorted(got)}"


def test_generated_server_catalog_conforms() -> None:
    cat = load(ROOT / "servers" / "catalog.json")
    validator("catalog.schema.json").validate(cat)
    assert catalog_rule_violations(cat) == []


def test_program_examples_list_their_secrets() -> None:
    def refs(node):
        if isinstance(node, dict):
            if "$secret" in node:
                yield node["$secret"]["id"]
            for v in node.values():
                yield from refs(v)
        elif isinstance(node, list):
            for v in node:
                yield from refs(v)

    for p in examples("program", "valid"):
        doc = load(p)
        assert set(refs(doc["flows"])) <= set(doc.get("secrets", [])), p.name


# ---- expression vectors ----

def test_expr_vectors_validate() -> None:
    doc = load(EXPR_VECTORS)
    validator("expr-vectors.schema.json").validate(doc)
    ids = [v["id"] for v in doc["vectors"]]
    assert len(ids) == len(set(ids))


@pytest.mark.skipif(shutil.which("dotnet") is None, reason="dotnet SDK not installed: cannot regenerate the .NET vectors")
def test_expr_vectors_match_generator() -> None:
    out = subprocess.run(["dotnet", "fsi", str(GEN)], capture_output=True, text=True, timeout=600, cwd=ROOT)
    if "upper-case table differs" in out.stdout + out.stderr:
        pytest.skip("the runtime's Unicode tables differ from the pinned spec data")
    assert out.returncode == 0, out.stderr
    fresh, stored = json.loads(out.stdout), load(EXPR_VECTORS)
    # The runtime patch version may differ between machines; the vectors may not.
    assert fresh["vectors"] == stored["vectors"]


def _numbers(node):
    if isinstance(node, dict):
        for k, v in node.items():
            if k in ("$int", "$number") and isinstance(v, str):
                yield k, v
            else:
                yield from _numbers(v)
    elif isinstance(node, list):
        for v in node:
            yield from _numbers(v)


def test_expr_vectors_numeric_tag_follows_value() -> None:
    import re

    seen = set()
    for tag, text in _numbers(load(EXPR_VECTORS)["vectors"]):
        seen.add(tag)
        if tag == "$int":
            assert re.fullmatch(r"0|-?[1-9][0-9]*", text), text
        else:
            assert re.fullmatch(r"-?(0|[1-9][0-9]*)\.[0-9]*[1-9]", text), text
    assert seen == {"$int", "$number"}


def test_case_mapping_tables_match_recorded_digests() -> None:
    import hashlib

    rec = load(EXPR_VECTORS)["generator"]["unicode"]
    assert rec["version"] == "15.1.0"
    for which in ("upper", "lower"):
        data = (SPEC / "data" / f"unicode-15.1.0-case-{which}.txt").read_bytes()
        assert hashlib.sha256(data).hexdigest() == rec[f"{which}TableSha256"]


# ---- secret store AEAD (secrets.md section 5) ----

def _aad(store_id: str, sid: str, version: str, key_id: str, for_: str) -> bytes:
    return b"\x00".join(x.encode() for x in ("truestep-secret/v1", store_id, sid, version, key_id, for_))


def test_secret_store_aead_vector() -> None:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    tv = load(SPEC / "examples" / "secrets" / "aead-test-vector.json")
    aes = AESGCM(bytes.fromhex(tv["keyHex"]))
    for c in tv["cases"]:
        nonce, ct = base64.b64decode(c["nonce"]), base64.b64decode(c["ct"])
        aad = _aad(tv["storeId"], c["id"], c["version"], tv["keyId"], c["for"])
        if "expectError" in c:
            with pytest.raises(InvalidTag):
                aes.decrypt(nonce, ct, aad)
        else:
            assert aes.decrypt(nonce, ct, aad).decode() == c["plaintext"]

    store = load(SPEC / "examples" / "secrets" / "valid" / "office-pc-07.secrets.json")
    assert store["storeId"] == tv["storeId"]
    for sid, s in store["secrets"].items():
        for ver, e in s["versions"].items():
            aes.decrypt(base64.b64decode(e["nonce"]), base64.b64decode(e["ct"]), _aad(store["storeId"], sid, ver, e["keyId"], s.get("for", "")))


def test_acquires_action_must_be_idempotent_without_callid() -> None:
    """program.md section 9 (9): an ensure-session `open` is idempotent and has no callId."""
    base = {"id": "x.open", "requiresCallId": True, "safety": {"idempotent": False, "effect": "Mutating"},
            "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False,
                            "openWorldHint": False},
            "inputSchema": {"properties": {"callId": {}}, "required": ["callId"]}, "errors": [],
            "resource": {"acquires": "k", "reacquirable": True}}
    assert any("acquires" in v for v in catalog_rule_violations({"actions": [base]}))


def test_halting_codes_list_matches_registry_and_prose() -> None:
    """program.md 4.4 registry, the lists in 4.1 and 4.3 and data/halting-codes.json must name the same codes."""
    import re
    spec = (ROOT / "spec" / "program.md").read_text(encoding="utf-8")
    listed = set(load(ROOT / "spec" / "data" / "halting-codes.json")["halting"])
    reg = {m.group(1) for m in re.finditer(r"^\| `([A-Za-z.]+)`[^|\n]*\|[^|\n]*\|[^|\n]*\| no \(halting\) \|", spec, re.M)}
    assert reg == listed
    for anchor in ("- **Halting codes are never caught**", "1. **Halting errors**"):
        i = spec.index(anchor)
        para = spec[i:spec.index("\n\n", i)]
        head = para[: para.index("(exactly the codes") if "(exactly the codes" in para else para.index("that is, exactly")]
        assert set(re.findall(r"`([A-Z][A-Za-z]+)`", head)) == listed, anchor
    catalog = (ROOT / "spec" / "catalog-and-binding.md").read_text(encoding="utf-8")
    assert all(f"`{c}`" in catalog for c in listed - {"ResumeRefused", "ResumeExpired", "SecretUnavailable"})
