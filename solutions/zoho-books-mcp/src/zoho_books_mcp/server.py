from __future__ import annotations

import argparse
import base64
import json
import sys
from contextlib import asynccontextmanager
from importlib.resources import files

import anyio
import httpx
from mcp.server import Server, ServerRequestContext
from mcp.server.stdio import stdio_server
from mcp.types import (
    BlobResourceContents,
    CallToolRequestParams,
    CallToolResult,
    EmbeddedResource,
    ListToolsResult,
    PaginatedRequestParams,
    TextContent,
    Tool,
    ToolAnnotations,
)

from zoho_books_mcp.zoho import Config, ZohoClient, ZohoError

MANIFESTS = files("zoho_books_mcp") / "manifests"


def server_names() -> list[str]:
    return sorted(p.name.removesuffix(".json") for p in MANIFESTS.iterdir() if p.name.endswith(".json"))


def load_manifest(name: str) -> dict:
    return json.loads((MANIFESTS / f"{name}.json").read_text())


def to_tool(spec: dict) -> Tool:
    op = spec["operation_type"]
    return Tool(
        name=spec["name"],
        title=spec["title"],
        description=spec["description"],
        input_schema=spec["input_schema"],
        annotations=ToolAnnotations(
            title=spec["title"],
            read_only_hint=op == "read",
            destructive_hint=True if op == "delete" else None,
            idempotent_hint=True if spec["method"] in {"PUT", "DELETE"} else None,
            open_world_hint=True,
        ),
    )


def build_server(manifest: dict, make_client) -> Server:
    specs = {t["name"]: t for t in manifest["tools"]}
    tools = ListToolsResult(tools=[to_tool(t) for t in manifest["tools"]])

    @asynccontextmanager
    async def lifespan(_server):
        async with httpx.AsyncClient(timeout=60) as http:
            yield make_client(http)

    async def list_tools(ctx: ServerRequestContext, params: PaginatedRequestParams | None) -> ListToolsResult:
        return tools

    async def call_tool(ctx: ServerRequestContext, params: CallToolRequestParams) -> CallToolResult:
        spec = specs.get(params.name)
        if spec is None:
            return CallToolResult(content=[TextContent(type="text", text=f"unknown tool {params.name}")], is_error=True)
        arguments = params.arguments or {}
        missing = [n for n in spec["input_schema"].get("required", []) if n not in arguments]
        unknown = [n for n in arguments if n not in spec["input_schema"]["properties"]]
        if missing or unknown:
            problems = [f"missing required arguments: {', '.join(missing)}"] if missing else []
            problems += [f"unknown arguments: {', '.join(unknown)}"] if unknown else []
            return CallToolResult(content=[TextContent(type="text", text="; ".join(problems))], is_error=True)
        client: ZohoClient = ctx.lifespan_context
        try:
            response = await client.call(spec, arguments)
        except (ZohoError, OSError, httpx.HTTPError) as e:
            return CallToolResult(content=[TextContent(type="text", text=str(e))], is_error=True)
        if response.json is not None:
            return CallToolResult(
                content=[TextContent(type="text", text=json.dumps(response.json))],
                structured_content=response.json,
            )
        blob = BlobResourceContents(
            uri=f"zohobooks://{params.name}",
            mime_type=response.content_type or "application/octet-stream",
            blob=base64.b64encode(response.data).decode(),
        )
        return CallToolResult(content=[EmbeddedResource(type="resource", resource=blob)])

    return Server(
        f"zoho-books-{manifest['server']}",
        version="0.1.0",
        title=manifest["title"],
        instructions=manifest["instructions"],
        lifespan=lifespan,
        on_list_tools=list_tools,
        on_call_tool=call_tool,
    )


async def serve(server: Server) -> None:
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


def main() -> None:
    parser = argparse.ArgumentParser(prog="zoho-books-mcp")
    parser.add_argument("server", choices=server_names())
    args = parser.parse_args()
    try:
        config = Config.from_env()
    except ZohoError as e:
        sys.exit(f"zoho-books-mcp: {e}")
    server = build_server(load_manifest(args.server), lambda http: ZohoClient(config, http))
    anyio.run(serve, server)


if __name__ == "__main__":
    main()
