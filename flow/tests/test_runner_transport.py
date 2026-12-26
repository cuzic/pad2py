"""The no-job stdio transport (``runner/client.py``): a fake MCP server over the owned spawn.

The portable contract (ui.md 5.6): teardown stops ONLY the server process — a child the server
spawned (a launched application) is still alive afterwards, while the server itself is dead.
POSIX-only: the fake server uses signals and the test reaps with ``waitpid``.
"""
from __future__ import annotations

import asyncio
import os
import signal
import sys
import time

import pytest

from truestep_pywinauto.runner.client import nojob_stdio_client

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX process semantics")

FAKE_SERVER = """\
import json, os, signal, subprocess, sys

info_path, mode = sys.argv[1], sys.argv[2]
child = 0
if mode == "sleeper":
    # A plain grandchild that outlives us, like a launched application: no pipes shared.
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, close_fds=True)
    child = p.pid
with open(info_path, "w") as f:
    f.write(f"{os.getpid()} {child}")
if mode == "stubborn":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    while True:
        signal.pause()                     # never reads stdin, never exits on its own
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    try:
        msg = json.loads(line)
    except ValueError:
        continue
    if "id" not in msg:                    # a notification (initialized): nothing to answer
        continue
    if msg.get("method") == "initialize":
        result = {"protocolVersion": "2025-11-25", "capabilities": {},
                  "serverInfo": {"name": "fake", "version": "0"}}
    elif msg.get("method") == "tools/list":
        result = {"tools": []}
    else:
        result = {}
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result}) + "\\n")
    sys.stdout.flush()
# stdin EOF does NOT end us: we linger like a server that outlives the stdin close, so the
# teardown must escalate (terminate, then kill). SIGTERM still kills us (the default action);
# only the judgment of WHAT ELSE dies differs between the transports.
while True:
    signal.pause()
"""


def _server_script(tmp_path) -> str:
    p = tmp_path / "fake_server.py"
    p.write_text(FAKE_SERVER, encoding="utf-8")
    return str(p)


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _wait_reaped(pid: int, timeout: float = 10.0) -> bool:
    """Whether the child is dead: reaped by us, or already reaped by the transport."""
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        try:
            done_pid, _ = os.waitpid(pid, os.WNOHANG)
        except ChildProcessError:
            return True                    # someone else reaped it: dead either way
        if done_pid == pid:
            return True
        time.sleep(0.02)
    return False


def _kill(pid: int) -> None:
    try:
        os.kill(pid, signal.SIGKILL)
    except ProcessLookupError:
        return
    t0 = time.monotonic()
    while _alive(pid) and time.monotonic() - t0 < 10:
        time.sleep(0.02)
    try:
        os.waitpid(pid, os.WNOHANG)
    except ChildProcessError:
        pass


def _session_test(script, info):
    """Handshake plus one request over the owned transport; returns the session result."""
    from mcp import ClientSession

    async def go():
        from mcp import StdioServerParameters
        params = StdioServerParameters(command=sys.executable, args=["-u", script, info, "sleeper"],
                                       env={"PYTHONUTF8": "1"})
        async with nojob_stdio_client(params) as (r, w):
            async with ClientSession(r, w) as cs:
                await cs.initialize()
                tools = await cs.list_tools()
                return tools.tools
    return asyncio.run(go())


def test_teardown_leaves_the_server_child_alive_and_the_server_dead(tmp_path):
    script, info = _server_script(tmp_path), str(tmp_path / "info")
    assert _session_test(script, info) == []          # the handshake and a request work
    server_pid, child_pid = (int(x) for x in open(info).read().split())
    assert server_pid and child_pid
    try:
        assert _wait_reaped(server_pid), "the server process must be dead after teardown"
        assert _alive(child_pid), "a child the server spawned must survive the teardown"
    finally:
        _kill(child_pid)
    assert not _alive(child_pid)


def test_teardown_kills_a_server_that_refuses_to_exit(tmp_path):
    from mcp import ClientSession, StdioServerParameters

    script, info = _server_script(tmp_path), str(tmp_path / "info2")
    params = StdioServerParameters(command=sys.executable, args=["-u", script, info, "stubborn"],
                                   env={"PYTHONUTF8": "1"})

    async def go():
        async with nojob_stdio_client(params, exit_timeout=0.3, kill_timeout=0.3) as (r, w):
            async with ClientSession(r, w):
                pass                     # no handshake: teardown runs on context exit

    t0 = time.monotonic()
    asyncio.run(go())
    assert time.monotonic() - t0 < 0.3 + 0.3 + 2.0 + 10   # bounded: exit wait + kill wait + reap wait + slack
    server_pid = int(open(info).read().split()[0])
    try:
        assert _wait_reaped(server_pid), "even a SIGTERM-ignoring server must die at teardown"
    finally:
        _kill(server_pid)


def test_spawn_failure_raises_oserror(tmp_path):
    from mcp import StdioServerParameters

    async def go():
        async with nojob_stdio_client(StdioServerParameters(command=str(tmp_path / "no-such-server"))):
            pass

    with pytest.raises(OSError):
        asyncio.run(go())
