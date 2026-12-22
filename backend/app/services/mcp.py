"""MCP server connections: config validation, tool loading, connectivity test."""

import asyncio
import logging
from typing import Any

from app.models import McpServer
from app.schemas import McpTestResult, McpToolInfo, McpToolsResult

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


async def load_enabled_tool_groups(servers: list[McpServer]) -> dict[str, list]:
    """Load tools from enabled servers concurrently, grouped by server name;
    a broken server never blocks chat, and slow servers don't stack their
    connect timeouts. Empty groups (unavailable servers) are omitted."""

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
    return {s.name: g for s, g in zip(servers, groups) if g}


async def load_enabled_tools(servers: list[McpServer]) -> list:
    groups = await load_enabled_tool_groups(servers)
    return [tool for group in groups.values() for tool in group]


def _tool_info(tool: Any) -> McpToolInfo:
    """Extract name/description/JSON-schema from a langchain tool, defensively."""
    schema: dict[str, Any] = {}
    try:
        raw = getattr(tool, "args_schema", None)
        if isinstance(raw, dict):
            schema = raw
        elif raw is not None and hasattr(raw, "model_json_schema"):
            schema = raw.model_json_schema()
    except Exception:  # noqa: BLE001 - schema is best-effort metadata
        schema = {}
    if not schema:
        schema = {"type": "object", "properties": getattr(tool, "args", {}) or {}}
    return McpToolInfo(
        name=tool.name,
        description=getattr(tool, "description", "") or "",
        input_schema=schema,
    )


async def fetch_tools(transport: str, config: dict) -> McpToolsResult:
    """Probe a server and return full tool metadata; doubles as a status check."""
    try:
        validate_config(transport, config)
    except ValueError as exc:
        return McpToolsResult(ok=False, detail=str(exc))
    try:
        tools = await _tools_from_connection("probe", transport, config)
        return McpToolsResult(
            ok=True,
            detail=f"发现 {len(tools)} 个工具",
            tools=[_tool_info(t) for t in tools],
        )
    except Exception as exc:  # noqa: BLE001 - surface any connection error
        return McpToolsResult(ok=False, detail=str(exc)[:400])


async def test_connection(transport: str, config: dict) -> McpTestResult:
    result = await fetch_tools(transport, config)
    return McpTestResult(
        ok=result.ok, tools=[t.name for t in result.tools], detail=result.detail
    )