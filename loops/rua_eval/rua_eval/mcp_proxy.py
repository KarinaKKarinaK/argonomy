"""A stdio MCP server that forwards robot tools to an evaluator's ToolBridge.

Agent CLIs (Claude Code, Codex) launch this as their only MCP server:

    python -m rua_eval.mcp_proxy --socket /path/to/tools.sock
"""

import argparse
import asyncio
import json
from typing import Any

import mcp.types as types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from rua_eval.bridge import LINE_LIMIT


async def serve(socket_path: str) -> None:
    reader, writer = await asyncio.open_unix_connection(socket_path, limit=LINE_LIMIT)
    lock = asyncio.Lock()

    async def request(payload: dict) -> dict:
        async with lock:
            writer.write(json.dumps(payload).encode() + b"\n")
            await writer.drain()
            return json.loads(await reader.readline())

    async def list_tools(context: Any, params: Any) -> types.ListToolsResult:
        del context, params
        tools = (await request({"op": "list"}))["tools"]
        return types.ListToolsResult(
            tools=[
                types.Tool(name=t["name"], description=t["description"], inputSchema=t["parameters_schema"])
                for t in tools
            ]
        )

    async def call_tool(context: Any, params: types.CallToolRequestParams) -> types.CallToolResult:
        del context
        reply = await request({"op": "call", "name": params.name, "arguments": params.arguments or {}})
        content: list = [types.TextContent(text=reply["text"])]
        for image in reply["images"]:
            content.append(types.TextContent(text=f"Camera: {image['camera']}"))
            content.append(types.ImageContent(data=image["data"], mimeType="image/jpeg"))
        return types.CallToolResult(content=content, isError=reply["is_error"])

    server = Server("rua", on_list_tools=list_tools, on_call_tool=call_tool)
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", required=True)
    asyncio.run(serve(parser.parse_args().socket))


if __name__ == "__main__":
    main()
