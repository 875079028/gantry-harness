"""MCP server connections: config validation, tool loading, connectivity test."""

import asyncio
import logging
from typing import Any

from app.models import McpServer
from app.schemas import McpTestResult

log = logging.getLogger(__name__)

CONNECT_TIMEOUT = 15


def validate_config(transport: str, config: dict[str, Any]) -> None:
    # stdio 会在宿主进程内 spawn 子进程，绕过沙箱隔离，已整体禁用。
    if transport == "stdio":
        raise ValueError("stdio 协议已禁用，仅支持 sse / streamable_http")
    if transport not in ("sse", "streamable_http"):
        raise ValueError(f"未知协议：{transport}")
    url = config.get("url", "")
    if not url.startswith(("http://", "https://")):
        raise ValueError("必须填写 http(s) 地址")


def build_connection(name: str, transport: str, config: dict[str, Any]) -> dict:
    conn: dict[str, Any] = {"transport": transport, "url": config["url"]}
    if config.get("headers"):
        conn["headers"] = config["headers"]
    return conn


async def _tools_from_connection(name: str, transport: str, config: dict) -> list:
    from langchain_mcp_adapters.client import MultiServerMCPClient

    client = MultiServerMCPClient({name: build_connection(name, transport, config)})
    return await asyncio.wait_for(client.get_tools(), timeout=CONNECT_TIMEOUT)


async def load_enabled_tools(servers: list[McpServer]) -> list:
    """Load tools from enabled servers concurrently; a broken server never
    blocks chat, and slow servers don't stack their connect timeouts."""

    async def _load(server: McpServer) -> list:
        if server.transport == "stdio":  # 存量 stdio 记录不再加载
            log.warning("MCP server '%s' uses disabled stdio transport, skipped", server.name)
            return []
        try:
            return await _tools_from_connection(
                server.name, server.transport, server.config_json
            )
        except Exception as exc:  # noqa: BLE001 - degrade gracefully per server
            log.warning("MCP server '%s' unavailable: %s", server.name, exc)
            return []

    groups = await asyncio.gather(*(_load(s) for s in servers))
    return [tool for group in groups for tool in group]


async def test_connection(transport: str, config: dict) -> McpTestResult:
    try:
        validate_config(transport, config)
    except ValueError as exc:
        return McpTestResult(ok=False, detail=str(exc))
    try:
        tools = await _tools_from_connection("test", transport, config)
        return McpTestResult(
            ok=True, tools=[t.name for t in tools], detail=f"发现 {len(tools)} 个工具"
        )
    except Exception as exc:  # noqa: BLE001 - surface any connection error
        return McpTestResult(ok=False, detail=str(exc)[:400])