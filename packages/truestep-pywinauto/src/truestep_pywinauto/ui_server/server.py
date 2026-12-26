"""MCP stdio server ``ui`` (level L0): ``truestep-ui-server --journal-dir DIR``.

The MCP library and pywinauto are imported only here and in ``uia_backend``; the tools themselves are in ``tools``.
Failure: ``isError`` with ``{code, message, timing, ...}`` in the text and in ``_meta["truestep/error"]``.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import traceback

from .catalog import INPUT, build
from .journal import Journal
from .model import Clock, ToolError
from .tools import UiTools


def handle(tools: UiTools, name: str, args: dict) -> tuple[bool, dict]:
    """(is_error, payload). The one place where an exception becomes a reply."""
    try:
        return False, tools.call(name, args)
    except ToolError as e:
        return True, e.to_dict()
    except Exception as e:
        return True, ToolError("InternalError", f"{type(e).__name__}: {str(e)[:200]}", "MaybeAfterEffect",
                               tb=traceback.format_exc()[-600:]).to_dict()


def to_result(is_error: bool, payload: dict):
    """The MCP reply of one call: the payload as text, structured on success, in ``_meta["truestep/error"]`` on failure."""
    import mcp_types as types
    content = [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]
    if is_error:
        return types.CallToolResult(content=content, is_error=True, meta={"truestep/error": payload})
    return types.CallToolResult(content=content, structured_content=payload, is_error=False)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="truestep-ui-server", description="flow generic UI tools (L0), MCP over stdio")
    ap.add_argument("--journal-dir", required=True)
    ap.add_argument("--catalog", action="store_true", help="print the catalog and exit")
    a = ap.parse_args(argv)
    if a.catalog:
        print(json.dumps(build(), indent=1, ensure_ascii=False))
        return 0
    try:
        import anyio
        import mcp_types as types
        from mcp.server.lowlevel.server import Server
        from mcp.server.stdio import stdio_server
    except ImportError:
        print("the MCP server needs the 'ui' extra: pip install truestep-pywinauto[ui]", file=sys.stderr)
        return 2
    from .uia_backend import UiaBackend
    tools = UiTools(UiaBackend(), Journal(a.journal_dir))
    desc = {x["id"]: x["description"] for x in build()["actions"]}

    async def list_tools(ctx, params):
        return types.ListToolsResult(tools=[types.Tool(name=n, description=desc[n], input_schema=s) for n, s in INPUT.items()])

    async def call_tool(ctx, params):
        return to_result(*handle(tools, params.name, dict(params.arguments or {})))

    server = Server("truestep-ui", on_list_tools=list_tools, on_call_tool=call_tool)

    async def run():
        async with stdio_server() as (r, w):
            await server.run(r, w, server.create_initialization_options())
    anyio.run(run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
