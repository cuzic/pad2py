"""MCP client sessions (stdio) for the servers named in a binding."""
from __future__ import annotations

import asyncio
import os
import pathlib
import sys
import time
from collections import Counter
from contextlib import AsyncExitStack, asynccontextmanager, suppress
from typing import TextIO

from .errors import BEFORE, FlowError


# Grace period for the server to exit on its own after its stdin closes.
_PROCESS_EXIT_TIMEOUT = 2.0

# Extra time after terminate() before kill(); the server process only, never a tree.
_FORCE_KILL_TIMEOUT = 2.0

# Time for the event loop to observe a kill; only an unkillable process runs this out.
_KILL_REAP_TIMEOUT = 2.0

# Time for the writer to flush accepted messages before stdin closes.
_WRITER_FLUSH_TIMEOUT = 0.5

# How often to poll returncode while waiting for the process to die.
_EXIT_POLL_INTERVAL = 0.01


@asynccontextmanager
async def nojob_stdio_client(server, errlog: TextIO = sys.stderr,
                             exit_timeout: float = _PROCESS_EXIT_TIMEOUT,
                             kill_timeout: float = _FORCE_KILL_TIMEOUT):
    """Spawn an MCP server over stdio WITHOUT any kill scope, and connect to it.

    ``server`` is a ``StdioServerParameters`` (command/args/env/cwd/encoding). The framing is the
    same newline-delimited JSON-RPC over stdin/stdout as ``mcp.client.stdio.stdio_client`` (mcp
    2.3.0; the reader/writer/shutdown below are adapted from it), so the handshake, tool calls and
    error mapping are unchanged. What differs is the process management: the server is a PLAIN
    child (no new session or process group on POSIX, no Job Object on Windows) and teardown stops
    ONLY the server process — close stdin, wait, terminate, bounded wait, kill on refusal — never
    a tree kill, never a job. Applications the server launched therefore outlive the run on Windows
    exactly as on POSIX, and the harness can read their final state after teardown.

    Accepted: when the runner itself crashes, the orphaned server keeps running (there is no job to
    reap it) — the same as POSIX under the old transport, where only a clean teardown killed the
    group. A clean teardown never leaves the server behind: every wait is bounded and the
    escalation ends in a kill of the server process.
    """
    import anyio
    import anyio.lowlevel

    command = server.command
    if sys.platform == "win32":
        from mcp.os.win32.utilities import get_windows_executable_command
        command = await anyio.to_thread.run_sync(
            get_windows_executable_command, command, abandon_on_cancel=True)
    process = await _spawn_plain(command, server.args, server.env, errlog, server.cwd)

    # The spawn succeeded; no awaits until the task group is entered, or a
    # cancellation delivered in the gap would leak the live process.
    read_stream_writer, read_stream = anyio.create_memory_object_stream(0)
    write_stream, write_stream_reader = anyio.create_memory_object_stream(0)

    shutting_down = False
    writer_done = anyio.Event()

    async def stdout_reader() -> None:
        import logging

        from anyio.streams.text import TextReceiveStream
        assert process.stdout, "spawned server is missing stdout"
        stdout = TextReceiveStream(process.stdout, encoding=server.encoding,
                                   errors=server.encoding_error_handler)
        try:
            async with read_stream_writer:
                try:
                    # One line at a time; no read-ahead while a delivery is blocked.
                    buffer = ""
                    async for chunk in stdout:
                        lines = (buffer + chunk).split("\n")
                        buffer = lines.pop()
                        for line in lines:
                            try:
                                await read_stream_writer.send(_parse_line(line))
                            except (anyio.ClosedResourceError, anyio.BrokenResourceError):
                                return  # the session is gone; only the drain below remains
                finally:
                    await _drain_stdout(process)
        except anyio.ClosedResourceError:
            pass  # our own shutdown closed the stdout stream under the read
        except (anyio.BrokenResourceError, ConnectionError):
            # Teardown noise during shutdown, a real failure otherwise; either way
            # the session sees clean closure when the read stream closes.
            if not shutting_down:
                logging.getLogger(__name__).exception("Reading from the MCP server's stdout failed mid-session")

    async def stdin_writer() -> None:
        assert process.stdin, "spawned server is missing stdin"
        try:
            async with write_stream_reader:
                async for session_message in write_stream_reader:
                    json = session_message.message.model_dump_json(by_alias=True, exclude_unset=True)
                    data = (json + "\n").encode(encoding=server.encoding,
                                               errors=server.encoding_error_handler)
                    await process.stdin.send(data)
        except (anyio.ClosedResourceError, anyio.BrokenResourceError, OSError):
            # The server may still be alive: close the read stream so the session
            # sees the connection end instead of a request hanging forever.
            await read_stream_writer.aclose()
        finally:
            writer_done.set()

    async def shutdown() -> None:
        """Wind the transport down: stop traffic, flush, stop the server, release the streams."""
        # Unblock the reader into its drain: a server stuck writing stdout cannot
        # read its stdin, so draining is what lets the flush below complete.
        read_stream.close()
        # Bounded window for the writer to flush already-accepted messages.
        write_stream.close()
        with anyio.move_on_after(_WRITER_FLUSH_TIMEOUT) as flush_scope:
            await writer_done.wait()
        if flush_scope.cancelled_caught:
            await anyio.lowlevel.cancel_shielded_checkpoint()  # resync coverage on 3.11 (gh-106749)
        await _stop_server(process, exit_timeout, kill_timeout)
        for stream in (read_stream, write_stream, read_stream_writer, write_stream_reader):
            await stream.aclose()
        # One pass so unblocked tasks exit via their except paths before the cancel.
        await anyio.lowlevel.checkpoint()

    async with anyio.create_task_group() as tg:
        tg.start_soon(stdout_reader)
        tg.start_soon(stdin_writer)
        try:
            yield read_stream, write_stream
        finally:
            shutting_down = True
            # Shutdown must finish even under caller cancellation, or the server
            # process would leak; every wait inside is bounded. (Native
            # task.cancel() and the fallback's worker threads can still defeat it.)
            with anyio.CancelScope(shield=True):
                await shutdown()
            # Unstick pipe tasks a kill survivor's open pipe end could still block.
            tg.cancel_scope.cancel()
    # The cancel lands via throw(); one yield resyncs 3.11 coverage (gh-106749).
    await anyio.lowlevel.cancel_shielded_checkpoint()


async def _spawn_plain(command, args, env, errlog, cwd):
    """A plain child with stdin/stdout pipes: no process group or session on POSIX, no Job Object
    on Windows. On event loops without async subprocess support (notably the Windows
    SelectorEventLoop) anyio raises NotImplementedError and the spawn falls back to Popen with
    threaded file streams — still a plain child, still no job."""
    import subprocess
    import sys

    import anyio
    from mcp.client.stdio import get_default_environment
    full_env = get_default_environment() | (env or {})
    if sys.platform == "win32":
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)   # no console window per server
        try:
            return await anyio.open_process([command, *args], env=full_env, stderr=errlog, cwd=cwd,
                                            creationflags=flags)
        except NotImplementedError:
            popen_obj = subprocess.Popen([command, *args], stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=errlog, env=full_env,
                                         cwd=cwd, bufsize=0, creationflags=flags)
            return _PopenProcess(popen_obj)
    return await anyio.open_process([command, *args], env=full_env, stderr=errlog, cwd=cwd,
                                    start_new_session=False)


class _PopenProcess:
    """The anyio-Process surface the transport drives, over a plain ``subprocess.Popen`` (the
    Windows SelectorEventLoop fallback). No job, no group: terminate/kill hit this process only."""

    def __init__(self, popen_obj):
        from anyio.streams.file import FileReadStream, FileWriteStream
        self._popen = popen_obj
        self.stdin = FileWriteStream(popen_obj.stdin) if popen_obj.stdin else None
        self.stdout = FileReadStream(popen_obj.stdout) if popen_obj.stdout else None

    def terminate(self) -> None:
        self._popen.terminate()

    def kill(self) -> None:
        self._popen.kill()

    @property
    def pid(self) -> int:
        return self._popen.pid

    @property
    def returncode(self):
        return self._popen.poll()


def _parse_line(line: str):
    """Parse one stdout line, returning parse errors as values for the session to surface."""
    import logging

    import mcp_types as types
    from mcp.shared.message import SessionMessage
    try:
        message = types.jsonrpc_message_adapter.validate_json(line, by_name=False)
    except ValueError as exc:
        logging.getLogger(__name__).exception("Failed to parse JSONRPC message from server")
        return exc
    return SessionMessage(message)


async def _drain_stdout(process) -> None:
    """Consume and discard the server's remaining stdout (shielded, raw bytes, ends when shutdown
    closes the pipe), so a server flushing buffered output cannot block on a full pipe and miss
    its chance to exit."""
    import anyio
    assert process.stdout
    with anyio.CancelScope(shield=True):
        with suppress(anyio.EndOfStream, anyio.ClosedResourceError, anyio.BrokenResourceError,
                      ConnectionError, OSError):
            while True:
                await process.stdout.receive()


async def _stop_server(process, exit_timeout: float, kill_timeout: float) -> None:
    """Stop ONLY the server process: close stdin, wait for a clean exit, then terminate, then kill
    on refusal. Children the server spawned (launched applications) are deliberately left alive —
    this is the whole point of the transport (ui.md 5.6): no job, no process-group signal, no tree
    kill anywhere. Every wait is bounded, so a clean teardown cannot hang."""
    import logging

    import anyio
    assert process.stdin and process.stdout, "server process is spawned with pipes"

    await _close_pipe(process.stdin)
    if not await _wait_for_exit(process, exit_timeout):
        with suppress(ProcessLookupError, PermissionError, OSError):
            process.terminate()
        if not await _wait_for_exit(process, kill_timeout):
            with suppress(ProcessLookupError, PermissionError, OSError):
                process.kill()
            # Until the event loop observes the death, the transport cannot close.
            if not await _wait_for_exit(process, _KILL_REAP_TIMEOUT):
                logging.getLogger(__name__).warning(
                    "MCP server process %d is still alive after the kill escalation; abandoning it",
                    process.pid)

    # A kill survivor can hold the stdout pipe open; poison the reader anyway.
    await _close_pipe(process.stdout)
    _close_subprocess_transport(process)


async def _close_pipe(stream) -> None:
    """Close a pipe stream, tolerating one already closed, broken, or contended."""
    import anyio
    with suppress(OSError, anyio.BrokenResourceError, anyio.ClosedResourceError):
        await stream.aclose()


async def _wait_for_exit(process, timeout: float) -> bool:
    """Whether the process died within the timeout, by polling returncode (not process.wait(): on
    asyncio 3.11+ it also waits for pipe EOF, and a child that inherited the pipes makes an exited
    server look hung — and surviving children are now the normal case, not an accident)."""
    import anyio
    deadline = anyio.current_time() + timeout
    while process.returncode is None:
        if anyio.current_time() >= deadline:
            return False
        await anyio.sleep(_EXIT_POLL_INTERVAL)
    return True


def _close_subprocess_transport(process) -> None:
    """Close the asyncio subprocess transport, if there is one.

    The transport otherwise stays open (and warns at GC) while a surviving
    descendant holds a pipe end; nothing public exposes it, hence the attribute
    walk. No-op on trio and the Popen fallback. Surviving descendants are now
    expected (launched applications outlive the server), so this close matters.
    """
    transport = getattr(getattr(process, "_process", None), "_transport", None)
    # Duck-typed: uvloop's UVProcessTransport is not an asyncio.SubprocessTransport.
    close = getattr(transport, "close", None)
    if callable(close):
        # close() on <=3.12 can raise PermissionError re-killing a setuid child.
        with suppress(PermissionError):
            close()


class Servers:
    def __init__(self, binding, state_dir):
        self.binding, self.state = binding, pathlib.Path(state_dir)
        self._stack, self._sessions = AsyncExitStack(), {}
        self.records = []        # {capability, tool, position, status, reason, seconds}
        self.reason_counts = Counter()      # reasonCode of Unverifiable results (ExpectAlreadyTrue is counted at run end)

    async def _session(self, name):
        if name in self._sessions:
            return self._sessions[name]
        from mcp import ClientSession, StdioServerParameters
        spec = self.binding.servers[name]
        sub = {"$JOURNAL": str(self.state / ("journal-" + name)), "$STATE": str(self.state)}

        def fill(s):
            for k, v in sub.items():
                s = s.replace(k, v)
            return s
        cmd = [fill(c) for c in spec["command"]]
        cwd = spec.get("cwd")
        params = StdioServerParameters(
            command=cmd[0], args=cmd[1:], cwd=str(self.binding.base_dir / cwd) if cwd else None,
            env={**os.environ, "XDG_CONFIG_HOME": str(self.state / "config"),
                 **{k: fill(v) for k, v in spec.get("env", {}).items()}})
        try:
            r, w = await self._stack.enter_async_context(nojob_stdio_client(params))
            cs = await self._stack.enter_async_context(ClientSession(r, w))
            await cs.initialize()
        except Exception as e:           # cannot start/initialize the server
            raise FlowError("InternalError", f"server {name} did not start: {e}", BEFORE)
        self._sessions[name] = cs
        return cs

    async def call(self, server, tool, args, call_id, cap, pos, send_call_id, timeout_s=None):
        """One tool call. Returns the structured result without `verification`; raises FlowError."""
        sess = await self._session(server)
        payload = dict(args)
        if send_call_id and call_id:
            payload["callId"] = call_id
        t0 = time.time()
        try:
            res = await (sess.call_tool(tool, payload) if timeout_s is None
                         else asyncio.wait_for(sess.call_tool(tool, payload), timeout_s))
        except asyncio.TimeoutError:
            self.records.append({"capability": cap, "tool": tool, "position": pos, "status": "ERROR", "reason": "Cancelled",
                                 "seconds": time.time() - t0})
            raise FlowError("Cancelled", f"{tool} did not return within {timeout_s:.1f}s (timeout + grace)", BEFORE, cap, pos)
        except Exception as e:
            raise FlowError("InternalError", f"transport failure calling {tool}: {e}", BEFORE, cap, pos)
        dt = time.time() - t0
        d = res.model_dump(by_alias=True, exclude_none=True)
        meta_err = (d.get("_meta") or {}).get("truestep/error")
        if d.get("isError"):
            self.records.append({"capability": cap, "tool": tool, "position": pos, "status": "ERROR",
                                 "reason": (meta_err or {}).get("code"), "seconds": dt})
            if meta_err is None:
                text = (d.get("content") or [{}])[0].get("text", "")
                raise FlowError("InternalError", text, BEFORE, cap, pos)
            raise FlowError(meta_err["code"], meta_err.get("message", ""), meta_err.get("timing", BEFORE), cap, pos)
        out = dict(d.get("structuredContent") or {})
        v = out.pop("verification", None)
        if (v or {}).get("reasonCode"):
            self.reason_counts[v["reasonCode"]] += 1
        self.records.append({"capability": cap, "tool": tool, "position": pos, "status": (v or {}).get("status"),
                             "reason": (v or {}).get("reasonCode"), "seconds": dt})
        if v and v.get("status") == "VerificationFailed":
            raise FlowError("VerificationFailed", "", "MaybeAfterEffect", cap, pos)
        return out

    async def close(self):
        await self._stack.aclose()
