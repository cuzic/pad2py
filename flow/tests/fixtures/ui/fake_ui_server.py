"""A stand-in `ui` MCP server (stdio) for the runner tests: it records the arguments it receives.

Environment: FAKE_UI_LOG (JSONL file of received calls), FAKE_WAIT_SLEEP (seconds `ui.wait_element` sleeps),
FAKE_ALREADY_TRUE=1 (an observed expect answers Unverifiable/ExpectAlreadyTrue).
"""
import json
import os
import time

import anyio
import mcp_types as types
from mcp.server.lowlevel.server import Server
from mcp.server.stdio import stdio_server

TOOLS = ["ui.focus_element", "ui.send_keys", "ui.wait_element", "ui.press_button", "ui.click_element"]


async def list_tools(ctx, params):
    return types.ListToolsResult(tools=[types.Tool(name=n, description=n, input_schema={"type": "object"}) for n in TOOLS])


async def call_tool(ctx, params):
    args = dict(params.arguments or {})
    with open(os.environ["FAKE_UI_LOG"], "a", encoding="utf-8") as f:
        f.write(json.dumps({"tool": params.name, "args": args}, ensure_ascii=False) + "\n")
    if params.name == "ui.wait_element":
        time.sleep(float(os.environ.get("FAKE_WAIT_SLEEP", "0")))
    if "expect" in args and os.environ.get("FAKE_ALREADY_TRUE") == "1":
        v = {"status": "Unverifiable", "reasonCode": "ExpectAlreadyTrue"}
    elif "expect" in args and (args["expect"].get("provenance") or {}).get("state") == "approved":
        v = {"status": "Verified"}
    else:
        v = {"status": "Unverifiable", "reasonCode": "NoValidatedExpect"}
    sc = {"verification": v}
    return types.CallToolResult(content=[types.TextContent(type="text", text=json.dumps(sc))], structured_content=sc, is_error=False)


def main():
    server = Server("fake-ui", on_list_tools=list_tools, on_call_tool=call_tool)

    async def run():
        async with stdio_server() as (r, w):
            await server.run(r, w, server.create_initialization_options())
    anyio.run(run)


if __name__ == "__main__":
    main()
