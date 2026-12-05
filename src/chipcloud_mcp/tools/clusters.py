"""Cluster discovery and authentication health MCP tools."""

from __future__ import annotations

from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from chipcloud_mcp.client import ChipCloudClient
from chipcloud_mcp.tools import READ_ONLY_ANNOTATIONS, handle_chipcloud_errors


def register_cluster_tools(mcp: MCPServer[Any], client: ChipCloudClient) -> None:
    """Register ChipCloud auth-check and cluster discovery tools."""

    @mcp.tool(
        name="check_auth_status",
        title="检查芯片云认证与 License 状态",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    @handle_chipcloud_errors
    async def check_auth_status(
        force_refresh: Annotated[
            bool,
            Field(
                description="是否强制重新调用登录接口刷新 Bearer Token（默认 false，使用缓存 Token）"
            ),
        ] = False,
    ) -> dict[str, Any]:
        """检查芯片云平台认证连通性、License 状态（hasLicense / remainNum）与 Token 有效期。

        对应芯片云 API: GET /v1/admin/inner/login（端口 18083）。
        不会暴露任何明文密码或 Bearer Token。
        """
        return await client.check_auth_status(force_refresh=force_refresh)

    @mcp.tool(
        name="list_clusters",
        title="查询纳管集群列表",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    @handle_chipcloud_errors
    async def list_clusters(
        name: Annotated[
            str | None,
            Field(description="可选：按纳管集群名称模糊/精确筛选"),
        ] = None,
        cad_ip: Annotated[
            str | None,
            Field(description="可选：按管理平台 IP 地址筛选（cadIp）"),
        ] = None,
    ) -> dict[str, Any]:
        """查询芯片云纳管的集群列表，返回 clusterId、调度器类型（如 zscheduler）、主节点 IP 与纳管状态。

        对应芯片云 API: GET /manageCluster（端口 18083）。
        建议在调用作业、队列或节点查询工具前先调用本工具获取目标集群的 clusterId。
        """
        clusters = await client.list_clusters(name=name, cad_ip=cad_ip)
        return {
            "count": len(clusters),
            "filters": {"name": name, "cad_ip": cad_ip},
            "clusters": clusters,
        }
