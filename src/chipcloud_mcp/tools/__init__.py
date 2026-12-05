"""MCP tool registration and shared helpers for ChipCloud tools."""

from __future__ import annotations

import functools
import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from chipcloud_mcp.client import ChipCloudClient
from chipcloud_mcp.models import ChipCloudError

logger = logging.getLogger(__name__)

READ_ONLY_ANNOTATIONS = ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=True,
)


def handle_chipcloud_errors[**P, R](
    func: Callable[P, Awaitable[R]],
) -> Callable[P, Awaitable[R]]:
    """Wrap tool coroutines so domain errors become structured MCP ToolError responses."""

    @functools.wraps(func)
    async def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return await func(*args, **kwargs)
        except ToolError:
            raise
        except ChipCloudError as exc:
            logger.warning(
                "Tool call failed with ChipCloudError",
                extra={
                    "tool": func.__name__,
                    "error_code": exc.code,
                    "status_code": exc.status_code,
                },
            )
            raise ToolError(json.dumps(exc.to_dict(), ensure_ascii=False)) from exc
        except Exception as exc:
            logger.exception(
                "Unexpected error during tool execution", extra={"tool": func.__name__}
            )
            raise ToolError(
                json.dumps(
                    {
                        "error": "INTERNAL_ERROR",
                        "message": f"Unexpected internal error in {func.__name__}: {exc.__class__.__name__}.",
                    },
                    ensure_ascii=False,
                )
            ) from exc

    return wrapper


def extract_paginated_items(raw: Any) -> tuple[list[dict[str, Any]], int | None]:
    """Normalize list or paginated-dict upstream responses into (items, optional_total)."""
    if isinstance(raw, list):
        return raw, None
    if isinstance(raw, dict):
        total = raw.get("total")
        total_int = int(total) if isinstance(total, int) else None
        for key in ("records", "list", "rows", "items", "data"):
            val = raw.get(key)
            if isinstance(val, list):
                return val, total_int
        if isinstance(raw.get("data"), dict):
            nested = raw["data"]
            nested_total = nested.get("total")
            if isinstance(nested_total, int):
                total_int = nested_total
            for key in ("records", "list", "rows", "items"):
                val = nested.get(key)
                if isinstance(val, list):
                    return val, total_int
    return [], None


def register_all_tools(mcp: MCPServer[Any], client: ChipCloudClient) -> None:
    """Register all ChipCloud API and composite diagnostic tools on the MCP server."""
    from chipcloud_mcp.tools.clusters import register_cluster_tools
    from chipcloud_mcp.tools.diagnostics import register_diagnostic_tools
    from chipcloud_mcp.tools.jobs import register_job_tools
    from chipcloud_mcp.tools.nodes import register_node_tools
    from chipcloud_mcp.tools.queues import register_queue_tools

    register_cluster_tools(mcp, client)
    register_job_tools(mcp, client)
    register_queue_tools(mcp, client)
    register_node_tools(mcp, client)
    register_diagnostic_tools(mcp, client)
