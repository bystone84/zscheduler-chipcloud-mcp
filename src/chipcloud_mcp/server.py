"""MCP Server factory, Resources, Prompts, and production Streamable HTTP ASGI app."""

from __future__ import annotations

import hmac
import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Receive, Scope, Send

from chipcloud_mcp import __version__
from chipcloud_mcp.client import ChipCloudClient
from chipcloud_mcp.config import ChipCloudSettings
from chipcloud_mcp.models import ENUM_REFERENCE, ChipCloudError
from chipcloud_mcp.tools import register_all_tools

logger = logging.getLogger(__name__)

_SERVER_INSTRUCTIONS = """
ChipCloud (芯片云) HPC 调度与监控 MCP Server。
使用建议：
1. 若未知目标集群 clusterId，请先调用 `list_clusters` 获取纳管集群清单。
2. 日常巡检或全局排查请优先调用复合工具 `get_cluster_health_summary`；定位作业排队原因请优先调用 `diagnose_pending_jobs`。
3. 所有工具均为只读查询（readOnly），可安全重复调用；状态枚举释义可查阅资源 `chipcloud://reference/enums`。
""".strip()


class _McpBearerAuthMiddleware:
    """ASGI middleware enforcing constant-time Bearer token auth on the MCP endpoint.

    Health probes (`/healthz`, `/readyz`) are excluded so Kubernetes liveness/readiness
    checks work without credentials.
    """

    def __init__(self, app: ASGIApp, *, expected_token: str, protected_path: str) -> None:
        self._app = app
        self._expected_token = expected_token
        self._protected_path = protected_path.rstrip("/") or "/mcp"

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        path = (scope.get("path") or "").rstrip("/")
        if path == self._protected_path or path.startswith(f"{self._protected_path}/"):
            auth_header = ""
            for raw_k, raw_v in scope.get("headers", ()):
                if raw_k.lower() == b"authorization":
                    auth_header = raw_v.decode("latin-1").strip()
                    break

            provided = ""
            if auth_header.lower().startswith("bearer "):
                provided = auth_header[7:].strip()

            if not provided or not hmac.compare_digest(provided, self._expected_token):
                response = JSONResponse(
                    {"error": "unauthorized", "message": "Invalid or missing Bearer token."},
                    status_code=401,
                    headers={"WWW-Authenticate": "Bearer"},
                )
                await response(scope, receive, send)
                return

        await self._app(scope, receive, send)


def create_mcp_server(
    settings: ChipCloudSettings,
    *,
    client: ChipCloudClient | None = None,
) -> tuple[MCPServer[Any], ChipCloudClient]:
    """Create and configure the ChipCloud MCPServer with tools, resources, prompts, and probes."""
    resolved_client = client or ChipCloudClient(settings)

    mcp: MCPServer[Any] = MCPServer(
        name="chipcloud-mcp",
        title="ChipCloud (芯片云) HPC MCP Server",
        description="Production MCP server for ChipCloud cluster, job, queue, and node APIs.",
        instructions=_SERVER_INSTRUCTIONS,
        version=__version__,
        log_level=settings.chipcloud_log_level,
    )

    # Register all API + diagnostic tools
    register_all_tools(mcp, resolved_client)

    # ------------------------------------------------------------------
    # MCP Resources
    # ------------------------------------------------------------------
    @mcp.resource(
        "chipcloud://reference/enums",
        name="chipcloud_enums",
        title="芯片云状态枚举字典",
        description="登录类型、集群类型、作业状态、队列状态与节点状态的完整枚举取值及中文释义",
        mime_type="application/json",
    )
    def get_enum_reference() -> str:
        return json.dumps(ENUM_REFERENCE, ensure_ascii=False, indent=2)

    @mcp.resource(
        "chipcloud://clusters",
        name="chipcloud_clusters",
        title="芯片云纳管集群清单",
        description="实时获取芯片云纳管的所有集群元数据列表",
        mime_type="application/json",
    )
    async def get_clusters_resource() -> str:
        clusters = await resolved_client.list_clusters()
        return json.dumps(
            {"count": len(clusters), "clusters": clusters},
            ensure_ascii=False,
            indent=2,
        )

    # ------------------------------------------------------------------
    # MCP Prompts
    # ------------------------------------------------------------------
    @mcp.prompt(
        name="cluster_inspection_report",
        title="集群日常巡检报告",
        description="生成指定芯片云集群的健康巡检报告（节点状态、资源水位、队列排队压力与风险建议）",
    )
    def cluster_inspection_report(cluster_id: str = "") -> str:
        target = (
            f"cluster_id={cluster_id}"
            if cluster_id
            else "请先调用 `list_clusters` 列出全部集群并逐一巡检"
        )
        return (
            f"请对芯片云集群（{target}）执行全面巡检并输出中文运维报告：\n"
            "1. 调用 `get_cluster_health_summary` 获取总体健康度、节点状态分布、异常进程与高负载节点。\n"
            "2. 若存在排队积压，调用 `diagnose_pending_jobs` 分析主要排队原因与队列配额瓶颈。\n"
            "3. 输出结构化结论：健康评级、关键风险清单（按严重程度排序）、根因分析与可执行修复建议。"
        )

    @mcp.prompt(
        name="troubleshoot_job",
        title="作业故障与排队排查",
        description="系统排查指定活动或历史作业的排队原因、挂起状态或异常退出问题",
    )
    def troubleshoot_job(cluster_id: str, job_id: str, job_index: str = "0") -> str:
        return (
            f"请排查集群 `{cluster_id}` 中作业 `{job_id}`（jobIndex={job_index}）的运行/排队异常：\n"
            "1. 先调用 `get_active_job_detail` 查看实时状态、pendReason、suspReason、资源需求（effectiveResreq）与峰值指标。\n"
            "2. 若活动作业不存在，调用 `list_history_jobs(cluster_id=..., job_id=...)` 与 `get_history_job_detail` 检查退出码（exitCode）与退出原因（exitReason）。\n"
            "3. 结合 `list_queue_configs` 与 `list_node_resources` 判断是队列配额限制、节点故障还是作业自身资源需求过高，并给出明确处理建议。"
        )

    # ------------------------------------------------------------------
    # Health & Readiness HTTP endpoints (for Streamable HTTP / K8s)
    # ------------------------------------------------------------------
    @mcp.custom_route("/healthz", methods=["GET"])  # type: ignore[untyped-decorator]
    async def healthz(_request: Request) -> Response:
        return JSONResponse(
            {
                "status": "ok",
                "service": "chipcloud-mcp",
                "version": __version__,
            }
        )

    @mcp.custom_route("/readyz", methods=["GET"])  # type: ignore[untyped-decorator]
    async def readyz(_request: Request) -> Response:
        try:
            auth_status = await resolved_client.check_auth_status(force_refresh=False)
            return JSONResponse(
                {
                    "status": "ready",
                    "service": "chipcloud-mcp",
                    "version": __version__,
                    "upstream_auth": {
                        "authenticated": auth_status["authenticated"],
                        "auth_mode": auth_status["auth_mode"],
                        "has_license": auth_status["has_license"],
                    },
                }
            )
        except ChipCloudError as exc:
            logger.warning("Readiness probe failed", extra={"error_code": exc.code})
            return JSONResponse(
                {
                    "status": "not_ready",
                    "service": "chipcloud-mcp",
                    "error": exc.code,
                    "message": exc.message,
                },
                status_code=503,
            )

    return mcp, resolved_client


def create_http_app(
    settings: ChipCloudSettings,
    *,
    client: ChipCloudClient | None = None,
) -> Starlette:
    """Build the production Streamable HTTP ASGI application with lifecycle & security layers."""
    owns_client = client is None
    mcp, resolved_client = create_mcp_server(settings, client=client)

    transport_security: TransportSecuritySettings | None = None
    if settings.mcp_enable_dns_rebinding_protection:
        transport_security = TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=settings.allowed_hosts_list,
            allowed_origins=settings.allowed_origins_list,
        )
    else:
        transport_security = TransportSecuritySettings(enable_dns_rebinding_protection=False)

    starlette_app = mcp.streamable_http_app(
        streamable_http_path=settings.mcp_path,
        json_response=settings.mcp_json_response,
        stateless_http=settings.mcp_stateless_http,
        transport_security=transport_security,
        host=settings.mcp_host,
    )

    inner_lifespan = starlette_app.router.lifespan_context

    @asynccontextmanager
    async def combined_lifespan(app: Starlette) -> AsyncIterator[None]:
        logger.info(
            "Starting ChipCloud MCP Streamable HTTP server",
            extra={
                "host": settings.mcp_host,
                "port": settings.mcp_port,
                "mcp_path": settings.mcp_path,
                "stateless_http": settings.mcp_stateless_http,
                "inbound_auth_enabled": settings.mcp_server_auth_token is not None,
            },
        )
        async with inner_lifespan(app):
            try:
                yield
            finally:
                if owns_client:
                    await resolved_client.aclose()
                logger.info("ChipCloud MCP Streamable HTTP server stopped")

    starlette_app.router.lifespan_context = combined_lifespan

    if settings.mcp_server_auth_token is not None:
        starlette_app.add_middleware(
            _McpBearerAuthMiddleware,
            expected_token=settings.mcp_server_auth_token.get_secret_value(),
            protected_path=settings.mcp_path,
        )

    if settings.cors_origins_list:
        starlette_app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins_list,
            allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
            allow_headers=[
                "Authorization",
                "Content-Type",
                "Mcp-Session-Id",
                "MCP-Protocol-Version",
            ],
            expose_headers=["Mcp-Session-Id"],
        )

    return starlette_app
