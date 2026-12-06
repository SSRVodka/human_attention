"""General-LLM-only tools: adapter searches, DeepSeek, and MCP servers."""

import asyncio
import json
import re
from mcp import ClientSession
from mcp.client.sse import sse_client
from mcp.client.streamable_http import streamablehttp_client

from ... import config
from ...domain.contracts import Source
from .. import sources
from . import deepseek


async def remote(server, name=None, arguments=None):
    token = config.get(server.get("token_env", ""), "")
    if server.get("token_env") and not token:
        raise ValueError("MCP credentials missing")
    headers = {"Authorization": "Bearer " + token} if token else {}
    transport = {"sse": sse_client, "http": streamablehttp_client}[
        server.get("transport", "http")
    ]
    async with asyncio.timeout(25):
        async with transport(
            server["url"], headers=headers, timeout=15, sse_read_timeout=20
        ) as streams:
            async with ClientSession(streams[0], streams[1]) as session:
                await session.initialize()
                if name is None:
                    return (await session.list_tools()).tools
                result = await session.call_tool(name, arguments or {})
                if result.isError:
                    raise ValueError("MCP tool reported failure")
                return result.model_dump(mode="json")


def catalog(allowed, enabled_kinds):
    tools, routes = [], {}
    if "deepseek_search" in allowed and config.get("DEEPSEEK_API_KEY", "").strip():
        tools.append(deepseek.DEFINITION)
        routes["deepseek_search"] = ("deepseek", "search")
    for kind in ("google_news", "arxiv", "github"):
        name = "local_" + kind
        if name in allowed and kind in enabled_kinds:
            tools.append(
                {
                    "type": "function",
                    "function": {
                        "name": name,
                        "description": "Search " + kind,
                        "parameters": {
                            "type": "object",
                            "properties": {
                                "query": {"type": "string", "maxLength": 300}
                            },
                            "required": ["query"],
                        },
                    },
                }
            )
            routes[name] = ("local", kind)
    for label, server in list(config.section("MCP_SERVERS").items())[:3]:
        if not server.get("enabled", False) or (
            server.get("token_env") and not config.get(server["token_env"])
        ):
            continue
        requested = {
            name for name in server.get("tools", []) if f"{label}__{name}" in allowed
        }
        if not requested:
            continue
        try:
            for tool in asyncio.run(remote(server)):
                if tool.name in requested:
                    name = label + "__" + tool.name
                    tools.append(
                        {
                            "type": "function",
                            "function": {
                                "name": name,
                                "description": tool.description or name,
                                "parameters": tool.inputSchema,
                            },
                        }
                    )
                    routes[name] = (server, tool.name)
        except Exception:
            continue
    return tools, routes


def invoke(route, arguments, h):
    server, name = route
    if server == "deepseek":
        return deepseek.search(h, arguments)
    if server == "local":
        query = arguments["query"]
        cfg = {
            "name": "AI discovery",
            "topics": query,
            "target": query,
            "query_mode": "keywords",
        }
        result = sources.fetch(Source(id=name, kind=name, config=cfg), None, h)
        return [r.model_dump() for r in result.items[:10]]
    return asyncio.run(remote(server, name, arguments))


def evidence(value):
    """Normalize common structured search results; retain only returned HTTP URLs."""
    found = []
    if isinstance(value, list):
        for entry in value:
            found.extend(evidence(entry))
    elif isinstance(value, dict):
        url = value.get("url") or value.get("link")
        if isinstance(url, str) and url.startswith(("https://", "http://")):
            found.append(
                {
                    "url": url,
                    "title": value.get("title", ""),
                    "text": value.get("text")
                    or value.get("content")
                    or value.get("snippet", ""),
                    "published": value.get("published") or value.get("published_date"),
                }
            )
        for key, entry in value.items():
            if isinstance(entry, (dict, list)):
                found.extend(evidence(entry))
            elif key == "text" and isinstance(entry, str):
                try:
                    found.extend(evidence(json.loads(entry)))
                except (ValueError, TypeError):
                    for url in re.findall(r'https?://[^\s<>"\)\]]+', entry):
                        found.append(
                            {
                                "url": url.rstrip(".,;"),
                                "title": "",
                                "text": entry[:4000],
                                "published": None,
                            }
                        )
    return found[:30]
