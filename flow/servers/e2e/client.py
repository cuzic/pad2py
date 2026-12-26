"""End-to-end check: official MCP Python SDK against the Truestep.Flow.Fs and Truestep.Flow.Zip stdio servers.

Run:  uv run --with mcp python truestep/servers/e2e/client.py
"""
import asyncio, json, os, pathlib, subprocess, sys, tempfile

HERE = pathlib.Path(__file__).resolve().parent
PROJ = HERE.parent / "Truestep.Flow.Fs"
ZIP_PROJ = HERE.parent / "Truestep.Flow.Zip"

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def server_params(proj, tmp):
    """The server with its journal and key under `tmp` (never the user's own state)."""
    return StdioServerParameters(
        command="dotnet",
        args=["run", "--project", str(proj), "-c", "Release", "--no-build", "--",
              "--journal-dir", str(tmp / ("journal-" + proj.name)), "--journal-allow-volatile"],
        env={**os.environ, "XDG_CONFIG_HOME": str(tmp / "config")})


def check_journal_facts(init):
    """initialize carries the journal facts in _meta[truestep/journal]."""
    facts = dump(init)["_meta"]["truestep/journal"]
    assert len(facts["journalId"]) == 26 and facts["retentionDays"] >= 1 and facts["level"] == "io", facts
    print("journal facts:", json.dumps(facts))


def dump(m):
    """Wire-format (camelCase) view, independent of the SDK's attribute naming."""
    return m.model_dump(by_alias=True, exclude_none=True)


def err(d):
    """Error shape: {code, message} in _meta["truestep/error"]; no structuredContent."""
    return d["_meta"]["truestep/error"]


def show(label, res):
    d = dump(res)
    print(f"--- {label}: isError={d.get('isError', False)}")
    print("    structured:", json.dumps(d.get("structuredContent"), ensure_ascii=False))
    print("    _meta     :", json.dumps(d.get("_meta"), ensure_ascii=False))
    print("    text      :", d["content"][0]["text"] if d.get("content") else None)
    return d


async def zip_main(tmp):
    subprocess.run(["dotnet", "build", str(ZIP_PROJ), "-c", "Release", "-v", "q", "--nologo"], check=True, stdout=subprocess.DEVNULL)
    params = server_params(ZIP_PROJ, tmp)
    z = tmp / "e2e.zip"
    out = tmp / "unzipped"
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as s:
            check_journal_facts(await s.initialize())
            names = sorted(t.name for t in (await s.list_tools()).tools)
            print("zip tools:", names)
            assert names == ["zip.compress", "zip.extract"]
            c = show("zip.compress", await s.call_tool("zip.compress", {"archive": str(z), "sources": [str(tmp / "a.txt")]}))
            assert not c.get("isError") and c["structuredContent"]["verification"]["status"] == "Verified"
            x = show("zip.extract", await s.call_tool("zip.extract", {"archive": str(z), "destination": str(out)}))
            assert not x.get("isError") and x["structuredContent"]["verification"]["status"] == "Verified"
            assert (out / "a.txt").read_text(encoding="utf-8") == "hello"
            # zip-slip: refused, nothing written outside
            import zipfile
            evil = tmp / "evil.zip"
            with zipfile.ZipFile(evil, "w") as zf:
                zf.writestr("../escaped.txt", "x")
            e = show("zip.extract zip-slip", await s.call_tool("zip.extract", {"archive": str(evil), "destination": str(tmp / "safe")}))
            assert e["isError"] and err(e)["code"] == "FormatError" and not (tmp / "escaped.txt").exists()


async def main():
    subprocess.run(["dotnet", "build", str(PROJ), "-c", "Release", "-v", "q", "--nologo"], check=True, stdout=subprocess.DEVNULL)
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="truestep-e2e-"))
    params = server_params(PROJ, tmp)
    (tmp / "a.txt").write_text("hello", encoding="utf-8")
    (tmp / "sj.txt").write_bytes("日本語テキスト".encode("shift_jis"))
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as s:
            check_journal_facts(await s.initialize())
            tools = (await s.list_tools()).tools
            for t in tools:
                d = dump(t)
                print(f"== {d['name']}  annotations={d['annotations']}")
                a = d["annotations"]
                assert a["openWorldHint"] is False
                print("   inputSchema :", json.dumps(d["inputSchema"], ensure_ascii=False))
                assert "verification" in d["outputSchema"]["properties"]
                print("   outputSchema:", json.dumps(d["outputSchema"], ensure_ascii=False))
            show("copy_file", await s.call_tool("fs.copy_file", {"source": str(tmp / "a.txt"), "destination": str(tmp / "b.txt"), "callId": "cp-1"}))
            cp = (await s.call_tool("fs.copy_file", {"source": str(tmp / "a.txt"), "destination": str(tmp / "c.txt"), "callId": "cp-v"}))
            cpd = dump(cp)
            print("--- verification field of a fresh copy:", json.dumps(cpd["structuredContent"]["verification"], ensure_ascii=False))
            assert cpd["structuredContent"]["verification"]["status"] == "Verified"
            assert cpd["structuredContent"]["verification"]["evidence"]["size"] == 5
            show("copy_file again (DoNothing)", await s.call_tool("fs.copy_file", {"source": str(tmp / "a.txt"), "destination": str(tmp / "b.txt"), "callId": "cp-2"}))
            s1 = show("copy_file suffix", await s.call_tool("fs.copy_file", {"source": str(tmp / "a.txt"), "destination": str(tmp / "b.txt"), "ifExists": "AddSequentialSuffix", "callId": "cp-3"}))
            s2 = show("copy_file suffix retry, same callId (must not copy again)", await s.call_tool("fs.copy_file", {"source": str(tmp / "a.txt"), "destination": str(tmp / "b.txt"), "ifExists": "AddSequentialSuffix", "callId": "cp-3"}))
            assert s1["structuredContent"] == s2["structuredContent"] and not (tmp / "b (2).txt").exists()
            c0 = show("copy_file suffix without callId", await s.call_tool("fs.copy_file", {"source": str(tmp / "a.txt"), "destination": str(tmp / "b.txt"), "ifExists": "AddSequentialSuffix"}))
            assert c0["isError"] and err(c0)["code"] == "InvalidArgument" and "structuredContent" not in c0
            show("read_text shift_jis", await s.call_tool("fs.read_text", {"path": str(tmp / "sj.txt"), "encoding": "shift_jis"}))
            rm = show("read_text missing", await s.call_tool("fs.read_text", {"path": str(tmp / "nope.txt")}))
            assert rm["isError"] and err(rm)["code"] == "FileNotFound" and "structuredContent" not in rm
            assert rm["content"][0]["text"].startswith("FileNotFound: ")
            ru = show("read_text unknown argument", await s.call_tool("fs.read_text", {"path": str(tmp / "a.txt"), "callId": "x"}))
            assert ru["isError"] and err(ru)["code"] == "InvalidArgument"
            d1 = show("delete_file #1", await s.call_tool("fs.delete_file", {"path": str(tmp / "b.txt"), "callId": "c-1"}))
            d2 = show("delete_file #2 same callId (cached)", await s.call_tool("fs.delete_file", {"path": str(tmp / "b.txt"), "callId": "c-1"}))
            assert not d1.get("isError") and not d2.get("isError") and d1["structuredContent"] == d2["structuredContent"]
            d3 = show("delete_file same callId, other args", await s.call_tool("fs.delete_file", {"path": str(tmp / "a.txt"), "callId": "c-1"}))
            assert d3["isError"] and err(d3)["code"] == "IdempotencyKeyReused"
            d4 = show("delete_file without callId", await s.call_tool("fs.delete_file", {"path": str(tmp / "a.txt")}))
            assert d4["isError"] and err(d4)["code"] == "InvalidArgument"
    await zip_main(tmp)
    print("E2E OK")


asyncio.run(main())
