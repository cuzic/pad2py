"""Converter semantics that the placeholder tier-1 fixtures never reached: block-error modes,
interpolation, rollback, notes of containers, source error codes, source catalogs."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from truestep.flow import pad2flowir, source_catalog, uipath2flowir
from truestep.flow.convert_common import SECRET_EXPR_NOTE, walk_statements
from test_spec_schemas import catalog_rule_violations, validator

FIX = Path(__file__).parent / "fixtures"
ROOT = Path(__file__).resolve().parents[1]


def pad(name):
    return pad2flowir.convert_file(FIX / name)


def kinds(stmts):
    return [s["kind"] for s in stmts]


def test_block_repeat_wraps_each_action_not_the_block():
    p, r = pad("synth_block_error_repeat.txt")
    body = p["flows"]["main"]["body"]
    assert kinds(body) == ["retry", "retry"]
    assert [kinds(b["body"]) for b in body] == [["call"], ["call"]]   # copy and delete retried separately
    item = next(i for i in r["items"] if i["path"] == "main/0/onError")
    assert item["status"] == "approximated" and any("MaybeAfterEffect" in n for n in item["notes"])


def test_block_next_wraps_each_action_incl_nested():
    p, _ = pad("synth_block_error_next.txt")
    body = p["flows"]["main"]["body"]
    assert kinds(body) == ["try", "if", "forRange"]
    assert kinds(body[1]["then"]) == ["try"] and kinds(body[2]["body"]) == ["try"]


def test_block_default_is_one_try_and_unsupported_cases_stay_visible():
    p, _ = pad("synth_block_error_default.txt")
    assert kinds(p["flows"]["main"]["body"])[0] == "try"
    p, r = pad("synth_block_error_unsupported.txt")
    top = {i["path"]: i for i in r["items"] if i["path"].endswith("/onError")}
    assert all(i["status"] == "unsupported" for i in top.values()) and len(top) == 4


def test_action_level_modes_and_codes():
    p, r = pad("synth_action_error_modes.txt")
    body = p["flows"]["main"]["body"]
    assert body[0]["catch"][0]["codes"] == ["pad.scripting.RunPythonScriptError"]
    assert body[1]["kind"] == "retry" and body[1]["on"] == ["*"]
    assert body[2]["kind"] == "retry" and body[2]["on"] == ["pad.file.DeleteFileError"]
    assert body[3]["kind"] == "try" and body[3]["catch"][0]["body"] == []
    paths = {i["path"] for i in r["items"] if i["status"] == "unsupported"}
    assert "main/4/onError" in paths and "main/5/onError" in paths   # shadowed case; mixed modes


def test_interpolation_expressions_and_text():
    p, r = pad("synth_interpolation.txt")
    by = {s["origin"]["path"]: s for s in walk_statements(p["flows"]["main"]["body"])}
    assert by["main/3"]["value"]["args"][1] == {"op": "text", "args": [{"op": "pad.add", "args": [{"var": "A"}, {"var": "B"}]}]}
    assert by["main/6"]["value"] == "rate 5%"
    assert by["main/10/body/0"]["value"]["args"][1] == {"op": "text", "args": [{"var": "LoopIndex"}]}
    assert by["main/7"]["kind"] == by["main/8"]["kind"] == "unsupported"


def test_failed_container_leaves_one_item_per_construct_and_its_own_notes():
    _, r = pad("synth_interpolation.txt")
    keys = [i["path"] + "|" + i["kind"] for i in r["items"]]
    assert len(keys) == len(set(keys))
    assert {i["path"]: i["status"] for i in r["items"]}["main/13/arm0/0"] == "unsupported"
    loop = next(i for i in r["items"] if i["path"] == "main/12")
    assert loop["status"] == "approximated" and any("ordering" in n for n in loop["notes"])
    plain = next(i for i in r["items"] if i["path"] == "main/10")
    assert plain["status"] == "converted"   # its child's pad.add note is the child's


def test_uipath_codes_scope_path_and_container_notes():
    p, r = uipath2flowir.convert_path(FIX / "uipath_conv" / "errors")
    body = p["flows"]["Main"]["body"]
    assert body[0]["body"][0]["code"] == "uipath.BusinessRuleException"
    assert [c["codes"] for c in body[0]["catch"]] == [["uipath.BusinessRuleException"], ["uipath.IOException"]]
    assert body[1]["body"][0]["code"] == "uipath.IOException" and body[1]["catch"][0]["codes"] == ["*"]
    st = {i["action"]: i for i in r["items"]}
    assert st["TryCatch"]["status"] == st["RetryScope"]["status"] == st["While"]["status"] == "approximated"
    assert any("MaybeAfterEffect" in n for n in st["RetryScope"]["notes"])
    p, _ = uipath2flowir.convert_path(FIX / "uipath_conv" / "expression_scope")
    assert p["flows"]["Main"]["body"][0]["open"]["args"]["workbookPath"] == {"var": "who"}


def test_source_catalogs_are_current_valid_and_cover_the_goldens():
    assert source_catalog.main(["--check"]) == 0
    for ns in ("pad", "uipath"):
        cat = json.loads((ROOT / "catalogs" / f"{ns}.catalog.json").read_text(encoding="utf-8"))
        validator("catalog.schema.json").validate(cat)
        assert catalog_rule_violations(cat) == []
    caps = {}
    for ns in ("pad", "uipath"):
        for a in json.loads((ROOT / "catalogs" / f"{ns}.catalog.json").read_text(encoding="utf-8"))["actions"]:
            caps[a["id"]] = a
    for g in (ROOT / "tests" / "golden" / "flowir").rglob("*.program.json"):
        prog = json.loads(g.read_text(encoding="utf-8"))
        for flow in prog["flows"].values():
            for st in walk_statements(flow["body"]):
                calls = [st] if st["kind"] == "call" else [st["open"], st["close"]] if st["kind"] == "scope" else []
                for c in calls:
                    if c["capability"].startswith(("pad.", "uipath.")):
                        assert c["capability"] in caps, (g.name, c["capability"])
                        assert set(c.get("args", {})) <= set(caps[c["capability"]]["inputSchema"]["properties"]), (g.name, c["capability"])


def test_loop_limit_is_uncatchable_in_the_spec_data():
    d = json.loads((ROOT / "spec" / "data" / "halting-codes.json").read_text(encoding="utf-8"))
    assert "LoopLimitExceeded" in d["uncatchableTerminal"]
    assert {"FocusLost", "ElementAmbiguous"} <= set(d["uncatchableTerminal"])


def test_interpolation_percent_escape_and_adjacent_markers():
    p, _ = pad("synth_interpolation.txt")
    by = {s["origin"]["path"]: s for s in walk_statements(p["flows"]["main"]["body"])}
    tail = [by[k]["value"] for k in sorted(by, key=lambda k: int(k.split("/")[1])) if by[k].get("var") in ("P1", "P2", "P3", "P4")]
    assert tail[0] == "%USERPROFILE%"                      # '%%' is a literal percent, not a variable read
    assert "USERPROFILE" not in p.get("inputs", {})
    assert tail[1]["args"][0] == "50% of "                 # literal percent before a real interpolation
    assert tail[2]["args"][1] == "%"                       # trailing '%%'
    assert tail[3]["args"][1:3] == [{"op": "text", "args": [{"var": "A"}]}, {"op": "text", "args": [{"var": "B"}]}]


_SECRET_MARKERS = ("AQAAANCMnd8SYNTHETICCIPHERTEXT", "hunter2-synthetic")


def test_secrets_never_reach_programs_or_reports():
    import glob
    for f in glob.glob(str(ROOT / "tests" / "golden" / "flowir" / "*" / "*.json")):
        text = Path(f).read_text(encoding="utf-8")
        for m in _SECRET_MARKERS:
            assert m not in text, (f, m)
    p, r = pad("synth_secret.txt")
    assert p["secrets"] == ["synth_secret.main-0.1"]
    assert p["flows"]["main"]["body"][0]["value"] == {"$secret": {"id": "synth_secret.main-0.1"}}
    assert any(a["code"] == "secret-to-provision" and "flowir secret set" in a["detail"] for a in r["assumptions"])
    blob = json.dumps(p) + json.dumps(r)
    assert all(m not in blob for m in _SECRET_MARKERS)
    assert "\\u0000" not in blob and "\x00" not in blob


def test_loop_limit_clamp_is_reported():
    _, r = pad("synth_secret.txt")
    assert any(a["code"] == "loop-max-clamped" and a["value"] == 10_000_000 for a in r["assumptions"])


_DP = "AQAASYNTHDPAPI"
_KEYWORD_LINES = [
    f"EXIT Code: 1 ErrorMessage: P'{_DP}'",
    f"THROW ERROR P'{_DP}'",
    f"GOTO P'{_DP}'",
    f"LABEL P'{_DP}'",
    f"WAIT P'{_DP}'",
    f"EXIT Code: 1 ErrorMessage: $'''boom''' P'{_DP}'",
    f"File.Delete Files: P'{_DP}'",
]


@pytest.mark.parametrize("line", _KEYWORD_LINES)
def test_dpapi_ciphertext_never_reaches_output_in_any_keyword_line(line):
    for text in (line + "\n", f"IF A = 1 THEN\n    {line}\nEND\n"):
        p, r = pad2flowir.convert_text(text, "t.txt")
        blob = json.dumps(p, ensure_ascii=False) + json.dumps(r, ensure_ascii=False)
        assert _DP not in blob and "\\u0000" not in blob and "\x00" not in blob, blob


def test_choke_point_redacts_strings_that_bypass_call_sites():
    from truestep.flow.convert_common import redact_tree
    hits = []
    out = redact_tree({"a": [f"x P'{_DP}'", {"origin": {"path": "main/3"}, "k": f"DpapiSensitiveLiteral({_DP})"}]}, hits)
    assert _DP not in json.dumps(out) and hits == [None, "main/3"]


def test_padtext_is_copy_and_pickle_safe():
    import copy
    import pickle
    from truestep.pad.dsl.tokens import PadText
    t = PadText("%X%", "%%X%%")
    for c in (copy.copy(t), copy.deepcopy(t), pickle.loads(pickle.dumps(t))):
        assert c == "%X%" and c.raw == "%%X%%" and isinstance(c, PadText)


def test_pad_plaintext_password_becomes_secret_reference():
    p, r = pad2flowir.convert_text("Compression.ZipFiles ArchivePath: $'''a''' FilesOrFoldersToZip: $'''b''' CompressionLevel: Compression.CompressionLevel.BestBalanceOfSpeedAndCompression Password: $'''hunter2-plain''' ArchiveComment: $'''c''' ZipFile=> ZipFile\n", "t.txt")
    blob = json.dumps(p) + json.dumps(r)
    assert "hunter2-plain" not in blob and p["secrets"]
    assert any(a["code"] == "secret-to-provision" and "plaintext password in source; provision as secret" in a["detail"]
               for a in r["assumptions"])


_UI_NS = ('xmlns="http://schemas.microsoft.com/netfx/2009/xaml/activities" '
          'xmlns:ui="http://schemas.uipath.com/workflow/activities" '
          'xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"')


def test_uipath_credential_outputs_are_assigned_from_secret_reference(tmp_path):
    (tmp_path / "Main.xaml").write_text(
        f'<Activity x:Class="Main" {_UI_NS}><Sequence DisplayName="Main"><Sequence.Variables>'
        '<Variable x:TypeArguments="x:String" Name="pw" /><Variable x:TypeArguments="x:String" Name="user" />'
        '<Variable x:TypeArguments="x:Boolean" Name="found" /></Sequence.Variables>'
        '<ui:GetSecureCredential CredentialType="Generic" Password="[pw]" PersistanceType="Enterprise" '
        'Result="[found]" Target="[&quot;tgt&quot;]" Username="[user]" />'
        '</Sequence></Activity>', encoding="utf-8")
    p, r = uipath2flowir.convert_path(tmp_path)
    body = next(iter(p["flows"].values()))["body"]
    assigns = [s for s in body if s["kind"] == "assign" and s["var"] == "pw"]
    assert assigns and "$secret" in assigns[0]["value"] and p["secrets"]
    call = next(s for s in body if s["kind"] == "call")
    assert "Password" not in call["args"] and call["args"]["credentialType"] == "Generic"
    assert any(a["code"] == "secret-to-provision" for a in r["assumptions"])


def test_literals_with_key_colon_and_apostrophe_text_are_preserved():
    text = ("SET A TO $'''Hotkey: Ctrl+S'''\nSET B TO $'''Token: none'''\nSET C TO $'''It's P's turn, isn't it'''\n"
            "SET D TO $'''Enter key: value'''\nDisplay.ShowMessageDialog.ShowMessage Title: $'''Primary key: ID''' Message: $'''m''' Icon: Display.Icon.None Buttons: Display.Buttons.OK DefaultButton: Display.DefaultButton.Button1 IsTopMost: False ButtonPressed=> B\n")
    p, r = pad2flowir.convert_text(text, "t.txt")
    vals = [s["value"] for s in p["flows"]["main"]["body"] if s["kind"] == "assign"]
    assert vals == ["Hotkey: Ctrl+S", "Token: none", "It's P's turn, isn't it", "Enter key: value"]
    assert "Primary key: ID" in json.dumps(p) and "<redacted>" not in json.dumps(p) and "<secret>" not in json.dumps(p)
    assert all(i["status"] == "converted" for i in r["items"] if i["path"] in ("main/0", "main/1", "main/2", "main/3"))
    assert not any(a["code"] == "secret-redacted" for a in r["assumptions"])


def test_report_messages_survive_the_safety_net():
    _, r = pad2flowir.convert_text("Compression.ZipFiles ArchivePath: $'''a''' FilesOrFoldersToZip: $'''b''' CompressionLevel: Compression.CompressionLevel.BestBalanceOfSpeedAndCompression Password: $'''hunter2-plain''' ArchiveComment: $'''c''' ZipFile=> ZipFile\n", "t.txt")
    from truestep.flow.convert_common import PLAINTEXT_SECRET_DETAIL
    a = next(a for a in r["assumptions"] if a["code"] == "secret-to-provision")
    assert a["detail"] == PLAINTEXT_SECRET_DETAIL.format(field="Password", sid=a["value"])
    item = next(i for i in r["items"] if i["path"] == "main/0")
    assert item["status"] == "approximated" and any("plaintext" in n for n in item["notes"])


def test_safety_net_firing_marks_item_approximated():
    from truestep.flow.convert_common import Report, finish_redaction
    rep = Report("t", "c", "f.txt", "p")
    rep.item("main/0", "SET", "set", "converted", "assign")
    prog, out = finish_redaction(rep, {"flows": {"main": {"body": [{"origin": {"path": "main/0"}, "value": f"P'{_DP}'"}]}}})
    assert _DP not in json.dumps(prog) and _DP not in json.dumps(out)
    assert out["items"][0]["status"] == "approximated" and out["items"][0]["notes"]
    assert any(a["code"] == "secret-redacted" and a["path"] == "main/0" for a in out["assumptions"])


def test_pad_password_param_with_variable_read_keeps_the_read():
    text = ("SET Pw TO P'AQAASYNTH'\n"
            "Database.Connect ConnectionString: $'''Server=s;Pwd=%Pw%''' Connection=> C\n"
            "SET Key TO Other\n"
            "Cryptography.EncryptTextWithAES Text: $'''x''' EncryptionKey: $'''%Key%''' EncodingType: Cryptography.EncodingType.Base64 Encrypted=> E\n")
    p, r = pad2flowir.convert_text(text, "t.txt")
    body = p["flows"]["main"]["body"]
    conn = next(s for s in body if s["kind"] == "call" and "ConnectionString" in s["args"])
    blob = json.dumps(conn["args"])
    assert "$secret" not in blob and '"var": "Pw"' in blob
    enc = next(s for s in body if s["kind"] == "call" and "ncrypt" in s["capability"])
    assert enc["args"]["EncryptionKey"] == {"op": "text", "args": [{"var": "Key"}]}
    assert p["secrets"] == ["t.main-0.1"]   # only the real DPAPI value
    for path in ("main/1", "main/3"):
        it = next(i for i in r["items"] if i["path"] == path)
        assert it["status"] == "approximated" and any("bound to a `$secret`" in n for n in it["notes"])


def test_uipath_password_expression_is_kept_literal_becomes_secret(tmp_path):
    def conv(expr):
        (tmp_path / "Main.xaml").write_text(
            f'<Activity x:Class="Main" {_UI_NS}><Sequence DisplayName="Main"><Sequence.Variables>'
            '<Variable x:TypeArguments="x:String" Name="pw" /></Sequence.Variables>'
            f'<ui:AddCredential Password="{expr}" Username="[&quot;u&quot;]" Target="[&quot;t&quot;]" /></Sequence></Activity>', encoding="utf-8")
        p, r = uipath2flowir.convert_path(tmp_path)
        return next(iter(p["flows"].values()))["body"], p, r
    body, p, r = conv("[pw]")
    call = next(s for s in body if s["kind"] == "call")
    assert "$secret" not in json.dumps(call["args"]) and "pw" in json.dumps(call["args"]) and not p.get("secrets")
    body, p, r = conv("[&quot;hunter2-x&quot;]")
    call = next(s for s in body if s["kind"] == "call")
    assert "$secret" in json.dumps(call["args"]) and "hunter2-x" not in json.dumps(p) + json.dumps(r) and p["secrets"]


# ---- round 5: inline credentials in mixed values / connection strings
_INLINE = "inline credential in connection string/value; move the credential into the binding as a secret"
Q = "$" + "'" * 3


def _q(s):
    return Q + s + "'" * 3


def _no_leak(p, r, *needles):
    blob = json.dumps(p, ensure_ascii=False) + json.dumps(r, ensure_ascii=False)
    for n in needles:
        assert n not in blob, n


def _pad_unsupported(text, needle="hunter2"):
    p, r = pad2flowir.convert_text(text, "t.txt")
    its = [i for i in r["items"] if i["status"] == "unsupported"]
    assert its and all(_INLINE in i["reason"] for i in its)
    assert not p.get("secrets")
    _no_leak(p, r, needle)
    return p, r


def test_pad_password_literal_mixed_with_variable_is_unsupported():
    _pad_unsupported(f"Ftp.OpenFTPConnection Host: {_q('h')} Password: {_q('hunter2%S%')} Connection=> C\n")


def test_pad_connection_string_inline_password_is_unsupported_and_redacted():
    p, r = _pad_unsupported(f"Database.Connect ConnectionString: {_q('Server=%D%;Password=hunter2')} Connection=> C\n")
    from truestep.flow.convert_common import redact_source_text
    raw = redact_source_text(f"Database.Connect ConnectionString: {_q('Server=%D%;Password=hunter2;Pwd=%P%')} X")
    assert raw == "<redacted>"
    _pad_unsupported(f"Database.Connect ConnectionString: {_q('Server=s;Pwd=hunter2;X=1')} Connection=> C\n")
    _pad_unsupported(f"Database.Connect ConnectionString: {_q('Server=s;user password=hunter2')} Connection=> C\n")
    _pad_unsupported(f"Database.Connect ConnectionString: {_q('Server=s;PWD=%Pw%hunter2')} Connection=> C\n")


def test_pad_connection_string_variable_password_and_plain_text_stay():
    p, r = pad2flowir.convert_text(f"Database.Connect ConnectionString: {_q('Server=%D%;Password=%P%')} Connection=> C\n", "t.txt")
    it = r["items"][0]
    assert it["status"] == "approximated" and any("bound to a `$secret`" in n for n in it["notes"])
    p, r = pad2flowir.convert_text(f"Database.Connect ConnectionString: {_q('Server=s;Trusted=yes')} Connection=> C\n", "t.txt")
    assert r["items"][0]["status"] == "converted"


def _ui(tmp_path, activity):
    (tmp_path / "Main.xaml").write_text(
        f'<Activity x:Class="Main" {_UI_NS}><Sequence DisplayName="Main"><Sequence.Variables>'
        '<Variable x:TypeArguments="x:String" Name="srv" /><Variable x:TypeArguments="x:String" Name="pw" />'
        f'</Sequence.Variables>{activity}</Sequence></Activity>', encoding="utf-8")
    return uipath2flowir.convert_path(tmp_path)


def test_uipath_password_concat_of_literals_is_a_secret(tmp_path):
    p, r = _ui(tmp_path, '<ui:AddCredential Password="[&quot;hun&quot; + &quot;ter2&quot;]" Username="[&quot;u&quot;]" Target="[&quot;t&quot;]" />')
    assert p["secrets"]
    _no_leak(p, r, "hun", "ter2")


def test_uipath_password_literal_mixed_with_variable_is_unsupported(tmp_path):
    p, r = _ui(tmp_path, '<ui:AddCredential Password="[srv + &quot;ter2&quot;]" Username="[&quot;u&quot;]" Target="[&quot;t&quot;]" />')
    assert any(i["status"] == "unsupported" and _INLINE in i["reason"] for i in r["items"])
    _no_leak(p, r, "ter2")


@pytest.mark.parametrize("expr", ["[&quot;Server=s;Password=hunter2&quot;]",
                                  "[&quot;Server=&quot; + srv + &quot;;Password=hunter2&quot;]",
                                  "[&quot;Server=s;pwd=&quot; + &quot;hunter2&quot;]"])
def test_uipath_connection_string_inline_password_is_unsupported(tmp_path, expr):
    p, r = _ui(tmp_path, f'<ui:DatabaseConnect ConnectionString="{expr}" ProviderName="[&quot;System.Data.SqlClient&quot;]" DisplayName="C" />')
    assert any(i["status"] == "unsupported" and _INLINE in i["reason"] for i in r["items"])
    assert not p.get("secrets")
    _no_leak(p, r, "hunter2")


def test_uipath_connection_string_variable_password_is_kept_with_note(tmp_path):
    p, r = _ui(tmp_path, '<ui:DatabaseConnect ConnectionString="[&quot;Server=s;Password=&quot; + pw]" ProviderName="[&quot;x&quot;]" DisplayName="C" />')
    its = [i for i in r["items"] if i["status"] != "unsupported" and i["kind"] == "DatabaseConnectNode"]
    assert its and any("bound to a `$secret`" in n for i in its for n in i.get("notes", []))


_BLOB = "AQAAANCMnd8BFdERjHoAwE/Cl+sBAAAA1234abcd=="


def test_uipath_get_password_dpapi_becomes_secret_reference(tmp_path):
    p, r = _ui(tmp_path, f'<ui:GetPassword ProtectedPassword="{_BLOB}" Result="[pw]" DisplayName="G" />')
    body = next(iter(p["flows"].values()))["body"]
    st = next(s for s in body if s["kind"] == "assign" and s.get("value", {}).get("$secret"))
    assert st["value"]["$secret"]["id"] in p["secrets"]
    assert any(i["status"] == "approximated" and i["kind"] == "GetPasswordNode" for i in r["items"])
    _no_leak(p, r, _BLOB, "AQAAANCM")


def test_safety_net_matches_bare_dpapi_blob():
    from truestep.flow.convert_common import redact
    assert _BLOB not in redact(f"x {_BLOB} y") and redact("x AQAAAB y") == "x AQAAAB y"
    p, r = pad2flowir.convert_text(f"SET V TO {_q('a ' + _BLOB + ' b')}\n", "t.txt")
    _no_leak(p, r, _BLOB)
    assert any(a["code"] == "secret-redacted" for a in r["assumptions"])


# ---- round 6: structural, conservative credential handling (two accepted shapes, everything else redacted whole)
_UI_FIELD = ('<ui:AddCredential Password="{e}" Username="[&quot;u&quot;]" Target="[&quot;t&quot;]" />')
_UI_CONN = '<ui:DatabaseConnect ConnectionString="{e}" ProviderName="[&quot;x&quot;]" DisplayName="C" />'
_Q = "&quot;"


@pytest.mark.parametrize("tmpl,expr", [
    (_UI_FIELD, f"[If(String.IsNullOrEmpty(pw), {_Q}hunter2{_Q}, pw)]"),
    (_UI_FIELD, f"[pw + {_Q}ter2{_Q}.ToUpper()]"),
    (_UI_FIELD, f"[{_Q}hunter2{_Q}.Trim()]"),
    (_UI_FIELD, "[pw.Trim()]"),
    (_UI_FIELD, "[pw &amp; pw]"),
    (_UI_CONN, f"[{_Q}Server=s;Password={_Q} + If(pw Is Nothing, {_Q}hunter2{_Q}, pw)]"),
    (_UI_CONN, f"[{_Q}Server=s;Password={_Q} + pw.Trim()]"),
    (_UI_CONN, f"[{_Q}Server=s;Password={{hun;ter2}}{_Q}]"),
    (_UI_CONN, f"[{_Q}Server=s;Password=hun;ter2{_Q}]"),
])
def test_uipath_credential_other_shapes_are_unsupported_and_fully_redacted(tmp_path, tmpl, expr):
    p, r = _ui(tmp_path, tmpl.format(e=expr))
    assert any(i["status"] == "unsupported" and _INLINE in i["reason"] for i in r["items"])
    assert not p.get("secrets")
    _no_leak(p, r, "hunter2", "ter2", "hun;", "{hun", "Server=s")


@pytest.mark.parametrize("text", [
    f"Ftp.OpenFTPConnection Host: {_q('h')} Password: {_q('%P + ' + chr(39) + 'ter2' + chr(39) + '%')} Connection=> C\n",
    f"Ftp.OpenFTPConnection Host: {_q('h')} Password: {_q('%' + chr(39) + 'hunter2' + chr(39) + '%')} Connection=> C\n",
    f"Database.Connect ConnectionString: {_q('Server=s;Password=%' + chr(39) + 'hunter2' + chr(39) + '%')} Connection=> C\n",
    f"Database.Connect ConnectionString: {_q('Server=s;PWD={hun;ter2}')} Connection=> C\n",
    f"Database.Connect ConnectionString: {_q('Server=s;Password=' + chr(34) + 'hun;ter2' + chr(34))} Connection=> C\n",
    f"Database.Connect ConnectionString: {_q('Server=s;Password=%P% hunter2')} Connection=> C\n",
])
def test_pad_credential_other_shapes_are_unsupported_and_fully_redacted(text):
    p, r = _pad_unsupported(text, "hunter2")
    _no_leak(p, r, "ter2", "hun;", "Server=s", "%P% ")


@pytest.mark.parametrize("line", [
    f"@@@ {_q('Server=s;PWD={hun;ter2}')}",
    f"Foo bar {_q('Server=s;Password=' + chr(34) + 'hun;ter2' + chr(34))} =>",
    f"@@@ {_q('Server=s;Password=%P% hunter2')}",
])
def test_pad_unrecognised_line_with_credential_key_is_redacted_whole(line):
    p, r = pad2flowir.convert_text(line + "\n", "t.txt")
    _no_leak(p, r, "hun", "ter2", "Server=s")


def test_pad_unrecognised_line_without_credential_keeps_raw():
    p, r = pad2flowir.convert_text("@@@ plain line\n", "t.txt")
    assert "plain line" in json.dumps(p)


def test_credential_secret_never_in_any_output_property(tmp_path):
    """Property-style: generated shapes around a secret never leak the secret substring."""
    import itertools
    sec = "Zq9xK7"
    pad_values = [f"{sec}", f"%P%{sec}", f"{sec}%P%", f"%P + '{sec}'%", f"%'{sec}'%", f"%If(P, '{sec}', Q)%",
                  f"{sec[:3]};{sec[3:]}", f"{{{sec[:3]};{sec[3:]}}}", f'"{sec[:3]};{sec[3:]}"', f"%P% {sec}"]
    pad_templates = ["Ftp.OpenFTPConnection Host: {q} Password: {v} Connection=> C\n"]
    for val, tpl in itertools.product(pad_values, pad_templates):
        text = tpl.format(q=_q("h"), v=_q(val))
        p, r = pad2flowir.convert_text(text, "t.txt")
        blob = json.dumps(p) + json.dumps(r)
        assert sec not in blob and sec[:3] + ";" not in blob, text
    for key in ("Password", "pwd", "User Password", "PASSWORD "):
        for val in pad_values:
            for pre, post in (("", ""), ("Server=s;", ";X=1"), ("Server=%D%;", "")):
                cs = f"{pre}{key}={val}{post}"
                p, r = pad2flowir.convert_text(f"Database.Connect ConnectionString: {_q(cs)} Connection=> C\n", "t.txt")
                blob = json.dumps(p) + json.dumps(r)
                assert sec not in blob and sec[:3] + ";" not in blob, cs
    ui_values = [f"{_Q}{sec}{_Q}", f"pw + {_Q}{sec}{_Q}", f"If(pw Is Nothing, {_Q}{sec}{_Q}, pw)", f"{_Q}{sec}{_Q}.ToUpper()",
                 f"String.Format({_Q}{{0}}{sec}{_Q}, pw)", f"pw + {_Q}{sec[:3]}{_Q} + {_Q}{sec[3:]}{_Q}", f"{_Q}{sec[:3]}{_Q} + pw.Trim()"]
    sub = tmp_path
    for i, val in enumerate(ui_values):
        d = sub / f"f{i}"
        d.mkdir()
        _ui(d, _UI_FIELD.format(e=f"[{val}]"))
        p, r = uipath2flowir.convert_path(d)
        assert sec not in json.dumps(p) + json.dumps(r) and sec[:3] + _Q not in json.dumps(p), val
        d2 = sub / f"c{i}"
        d2.mkdir()
        cs = f"[{_Q}Server=s;Password={_Q} + ({val})]"
        _ui(d2, _UI_CONN.format(e=cs))
        p, r = uipath2flowir.convert_path(d2)
        assert sec not in json.dumps(p) + json.dumps(r), val


# ---- round 7: fail closed by construction (credential-bearing statements, templates only)
_FTP = "Ftp.OpenFTPConnection Host: {q} Password: {v} Connection=> C\n"
_DBC = "Database.Connect ConnectionString: {v} Connection=> C\n"


@pytest.mark.parametrize("text", [
    "Ftp.OpenFTPConnection Host: 'h' Password: 'hunter2' Connection=> C\n",
    _DBC.format(v=_q("%'Server=s;Password=hunter2'%")),
    _DBC.format(v=_q("%CS + ';Password=hunter2'%")),
    _DBC.format(v=_q("%If(c, 'Server=s;Password=hunter2', CS)%")),
    _DBC.format(v=_q("%If(c, 'Jet OLEDB:Database Password=hunter2', CS)%")),
    _DBC.format(v=_q("Provider=x;Jet OLEDB:Database Password=hunter2")),
    _DBC.format(v=_q("Server=s;User Password=hunter2")),
])
def test_pad_round7_credential_bearing_is_template_only(text):
    p, r = pad2flowir.convert_text(text, "t.txt")
    its = [i for i in r["items"] if i["status"] == "unsupported"]
    assert its and all(i["reason"] == _INLINE for i in its)
    assert not p.get("secrets")
    _no_leak(p, r, "hunter2", "Server=s", "Jet OLEDB")


def test_pad_number_and_variable_in_credential_position():
    p, r = pad2flowir.convert_text(_FTP.format(q=_q("h"), v="739215"), "t.txt")
    assert p["secrets"]
    _no_leak(p, r, "739215")
    p, r = pad2flowir.convert_text(_FTP.format(q=_q("h"), v="P"), "t.txt")   # a bare variable read
    assert any(SECRET_EXPR_NOTE.format(field="Password") in (i.get("notes") or []) for i in r["items"])
    p, r = pad2flowir.convert_text(_DBC.format(v=_q("Provider=x;Jet OLEDB:Database Password=%P%")), "t.txt")
    assert not [i for i in r["items"] if i["status"] == "unsupported"]


def test_uipath_round7_hidden_password_in_conditional_and_jet_key(tmp_path):
    for i, e in enumerate([f"[If(pw Is Nothing, {_Q}Server=s;Password=hunter2{_Q}, srv)]",
                           f"[{_Q}Provider=x;Jet OLEDB:Database Password=hunter2{_Q}]"]):
        d = tmp_path / f"d{i}"
        d.mkdir()
        p, r = _ui(d, _UI_CONN.format(e=e))
        its = [x for x in r["items"] if x["status"] == "unsupported"]
        assert its and all(x["reason"] == _INLINE for x in its)
        _no_leak(p, r, "hunter2", "Server=s", "Jet OLEDB")


def test_pad_raw_key_list_includes_token_and_credential():
    for key in ("AccessToken", "Credential"):
        p, r = pad2flowir.convert_text(f"@@@ Foo.Bar {key}: {_q('hunter2')}\n", "t.txt")
        _no_leak(p, r, "hunter2")


def test_credential_leak_property_round7(tmp_path):
    """Generated nested shapes (conditionals, numbers, PAD expressions) never leak the secret substring."""
    import itertools
    sec = "Zq9xK7"
    cs_vals = [f"Server=s;Password={sec}", f"%'Server=s;Pwd={sec}'%", f"%If(c, 'Server=s;Password={sec}', CS)%",
               f"%If(c, '{sec};Password=1', CS)%", f"Jet OLEDB:Database Password={sec}", f"%CS + ';User Password={sec}'%",
               f"Server=%If(c, 'a;Pwd={sec}', b)%"]
    for v in cs_vals:
        p, r = pad2flowir.convert_text(_DBC.format(v=_q(v)), "t.txt")
        assert sec not in json.dumps(p) + json.dumps(r), v
    pw_vals = [sec, f"%'{sec}'%", f"%If(c, '{sec}', Q)%", "739215", "0.5", f"%P + {sec}%", f"{sec}%P%"]
    for v in pw_vals:
        text = _FTP.format(q=_q("h"), v=v if v[0].isdigit() else _q(v))
        p, r = pad2flowir.convert_text(text, "t.txt")
        blob = json.dumps(p) + json.dumps(r)
        assert sec not in blob and "739215" not in blob, v
    # a bare quoted token and a number as the password
    for v in (f"'{sec}'", "739215"):
        p, r = pad2flowir.convert_text(_FTP.format(q=_q("h"), v=v), "t.txt")
        blob = json.dumps(p) + json.dumps(r)
        assert sec not in blob and "739215" not in blob, v
    ui_vals = [f"If(c, {_Q}Server=s;Password={sec}{_Q}, srv)", f"If(c, If(d, {_Q}x;Pwd={sec}{_Q}, srv), srv)",
               f"{_Q}Provider=x;Jet OLEDB:Database Password={sec}{_Q}", f"String.Format({_Q}Password={{0}}{sec}{_Q}, srv)"]
    for i, val in enumerate(ui_vals):
        d = tmp_path / f"u{i}"
        d.mkdir()
        p, r = _ui(d, _UI_CONN.format(e=f"[{val}]"))
        assert sec not in json.dumps(p) + json.dumps(r), val


# ---- round 8: one choke point for every node kind -----------------------------------------------------------
_CS = "Server=s;Password=hunter2"
_UI_NODES = [   # reviewer's shapes: statements that never went through the old classifier
    f'<ui:LogMessage Message="[&quot;{_CS}&quot;]" Level="Info" />',
    f'<WriteLine Text="[&quot;{_CS}&quot;]" />',
    f'<Throw Exception="[New Exception(&quot;{_CS}&quot;)]" />',
    f'<If Condition="[srv = &quot;{_CS}&quot;]"><If.Then><Sequence /></If.Then></If>',
    f'<If Condition="[srv = &quot;x&quot;]"><If.Then><WriteLine Text="[&quot;{_CS}&quot;]" /></If.Then></If>',
    f'<Assign><Assign.To><OutArgument x:TypeArguments="x:String">[srv]</OutArgument></Assign.To>'
    f'<Assign.Value><InArgument x:TypeArguments="x:String">[&quot;{_CS}&quot;]</InArgument></Assign.Value></Assign>',
    f'<ui:InterruptibleWhile Condition="[srv = &quot;{_CS}&quot;]"><Sequence /></ui:InterruptibleWhile>',
    f'<ui:MessageBox Text="[&quot;{_CS}&quot;]" />',
    f'<ui:FooBarBaz Bogus="{_CS}" />',
]


@pytest.mark.parametrize("act", _UI_NODES)
def test_uipath_round8_every_node_kind_is_checked(tmp_path, act):
    p, r = _ui(tmp_path, act)
    its = [x for x in r["items"] if x["status"] == "unsupported"]
    assert its and all(x["reason"] in (_INLINE,) or x["reason"].startswith("inside unsupported") or "not recognised" in x["reason"]
                       for x in its), its
    _no_leak(p, r, "hunter2", "Server=s")


def test_uipath_round8_variable_default_is_checked(tmp_path):
    (tmp_path / "Main.xaml").write_text(
        f'<Activity x:Class="Main" {_UI_NS}><Sequence DisplayName="Main"><Sequence.Variables>'
        f'<Variable x:TypeArguments="x:String" Name="srv" Default="{_CS}" />'
        '</Sequence.Variables></Sequence></Activity>', encoding="utf-8")
    p, r = uipath2flowir.convert_path(tmp_path)
    assert [x for x in r["items"] if x["status"] == "unsupported"]
    _no_leak(p, r, "hunter2", "Server=s")


def test_uipath_round8_container_not_blocked_by_clean_siblings(tmp_path):
    p, r = _ui(tmp_path, f'<WriteLine Text="[&quot;ok&quot;]" /><WriteLine Text="[&quot;{_CS}&quot;]" />')
    sts = {x["status"] for x in r["items"]}
    assert "unsupported" in sts and "converted" in sts or "approximated" in sts
    _no_leak(p, r, "hunter2")


_PAD_NODES = [
    f"SET CS TO {_q(_CS)}\n",
    f"SET CS TO %'{_CS}'%\n",                 # the reason must not quote the value
    f"IF CS = {_q('Password=hunter2')} THEN\nEND\n",
    f"IF CS = 1 THEN\nELSE IF CS = {_q('Server=s;Pwd=hunter2')} THEN\nEND\n",
    f"LOOP WHILE CS = {_q('Password=hunter2')}\nEND\n",
    f"LOOP FOREACH x IN [{_q('Password=hunter2')}]\nEND\n",
    f"SWITCH CS\n    CASE = {_q('Password=hunter2')}\n    DEFAULT\nEND\n",
    f"Display.ShowMessage Message: {_q('Password=hunter2')}\n",
    f"@@@ Foo.Bar Password: {_q('hunter2')}\n",
    f"IF Contains({_q('Password=hunter2')}, 'a', False) THEN\nEND\n",
]


@pytest.mark.parametrize("text", _PAD_NODES)
def test_pad_round8_every_node_kind_is_checked(text):
    p, r = pad2flowir.convert_text(text, "t.txt")
    its = [x for x in r["items"] if x["status"] == "unsupported"]
    assert its, text
    _no_leak(p, r, "hunter2", "Server=s", "Password=")


def test_pad_round8_set_with_percent_reason_is_template_only():
    p, r = pad2flowir.convert_text(f"SET CS TO %'{_CS}'%\n", "t.txt")
    its = [x for x in r["items"] if x["status"] == "unsupported"]
    assert its and all(x["reason"] == _INLINE for x in its)
    _no_leak(p, r, "hunter2")


def test_unsupported_reason_with_credential_key_is_replaced():
    from truestep.flow.convert_common import Unsupported
    u = Unsupported("bad thing 'Server=s;Password=hunter2'")
    assert u.reason == _INLINE and "bad thing 'Server=s;Password=hunter2'" in u.taint


@pytest.mark.parametrize("text", ["Server=s;Password\t=x", "Server=s;Password\n=x", "Server=s;Password \t =x",
                                  "Server=s;UserPass=x", "DbPass=x", "a;MyPwd =x"])
def test_key_with_whitespace_before_equals_or_pass_substring(text):
    from truestep.flow.convert_common import has_cred_key
    assert has_cred_key(text)


@pytest.mark.parametrize("src", ["# Server=s;Password=hunter2\nSET A TO 1\n",
                                 "/# Server=s;Password=hunter2 #/\nSET A TO 1\n",
                                 "IF 1 = 1\n    # Server=s;Password=hunter2\n    SET A TO 1\nEND\n"])
def test_credential_comment_is_omitted(src):
    p, r = pad2flowir.convert_text(src, "t.txt")
    dump = json.dumps([p, r], ensure_ascii=False)
    assert "hunter2" not in dump and "Password" not in dump
    assert "comment omitted: contained a credential-like key" in dump


@pytest.mark.parametrize("text", ["Jet OLEDB:Database Password=x", "PWD=x", "Server=s;Pass word=x", "PASSWORD = x ;",
                                  "x = \"Password=a\"", "User Password=x"])
def test_round8_key_match_still_finds_keys(text):
    from truestep.flow.convert_common import has_cred_key
    assert has_cred_key(text)


def test_credential_leak_property_round8_every_kind(tmp_path):
    """Every node kind x every credential-bearing value shape never leaks the secret."""
    sec = "Zq9xK7"
    vals = [f"Server=s;Password={sec}", f"Jet OLEDB:Database Password={sec}", f"x;Pwd={sec}"]
    pad_tpl = ["SET V TO {q}\n", "SET V TO %'{v}'%\n", "IF V = {q} THEN\nEND\n", "LOOP WHILE V = {q}\nEND\n",
               "LOOP FOREACH x IN [{q}]\nEND\n", "SWITCH V\n    CASE = {q}\nEND\n", "Display.ShowMessage Message: {q}\n",
               "IF Contains({q}, 'a', False) THEN\nEND\n", "Foo.Bar Whatever: {q}\n", "WAIT {q}\n"]
    for t in pad_tpl:
        for v in vals:
            p, r = pad2flowir.convert_text(t.format(q=_q(v), v=v), "t.txt")
            assert sec not in json.dumps(p) + json.dumps(r), (t, v)
    ui_tpl = ['<ui:LogMessage Message="[&quot;{v}&quot;]" Level="Info" />', '<WriteLine Text="[&quot;{v}&quot;]" />',
              '<Throw Exception="[New Exception(&quot;{v}&quot;)]" />',
              '<If Condition="[srv = &quot;{v}&quot;]"><If.Then><Sequence /></If.Then></If>',
              '<ui:InterruptibleWhile Condition="[srv = &quot;{v}&quot;]"><Sequence /></ui:InterruptibleWhile>',
              '<ui:MessageBox Text="[&quot;{v}&quot;]" />', '<ui:FooBarBaz Bogus="{v}" />',
              '<ui:LogMessage Message="[&quot;x&quot;]" Level="Info" Extra="{v}" />']
    n = 0
    for t in ui_tpl:
        for v in vals:
            d = tmp_path / f"d{n}"
            d.mkdir()
            n += 1
            p, r = _ui(d, t.format(v=v))
            assert sec not in json.dumps(p) + json.dumps(r), (t, v)


def test_uipath_round8_unknown_password_attribute_never_leaks(tmp_path):
    p, r = _ui(tmp_path, '<ui:LogMessage Message="[&quot;x&quot;]" Level="Info" FooPassword="hunter2" />')
    _no_leak(p, r, "hunter2")


def test_uipath_literal_boolean_attributes_are_json_booleans(tmp_path):
    p, _ = uipath2flowir.convert_path(FIX / "uipath_conv" / "literal_args")
    copies = [s for s in walk_statements(p["flows"][p["entry"]]["body"]) if s.get("capability") == "uipath.copyFile"]
    assert [c["args"]["overwrite"] for c in copies] == [False, True]


def test_uipath_typed_literal_only_for_known_argument_types():
    f = uipath2flowir.UiPathConverter.typed_literal
    assert f("overwrite", "False") is False and f("is_draft", " tRUE ") is True
    assert f("timeout_ms", "42") == {"$int": "42"}
    assert f("text", "true") == "true"        # not in the type table: stays a string
    assert f("some_id", "42") == "42"
    assert f("overwrite", "Normal") == "Normal"


def test_pad_single_variable_template_is_wrapped_in_text():
    p, r = pad2flowir.convert_text("SET Count TO 3\n"
                                   "File.WriteText File: $'''/x/a.txt''' TextToWrite: $'''%Count%''' IfFileExists: File.IfFileExists.Overwrite\n"
                                   "File.WriteText File: $'''/x/b.txt''' TextToWrite: $'''n=%Count%''' IfFileExists: File.IfFileExists.Overwrite\n",
                                   "t.txt")
    calls = [s for s in walk_statements(p["flows"]["main"]["body"]) if s["kind"] == "call"]
    assert calls[0]["args"]["TextToWrite"] == {"op": "text", "args": [{"var": "Count"}]}
    assert calls[1]["args"]["TextToWrite"] == {"op": "concat", "args": ["n=", {"op": "text", "args": [{"var": "Count"}]}]}


def test_pad_template_of_a_string_valued_expression_is_not_double_wrapped():
    assert pad2flowir._is_string_valued({"op": "text", "args": [{"var": "A"}]})
    assert not pad2flowir._is_string_valued({"var": "A"})
