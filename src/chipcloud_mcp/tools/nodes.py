"""Node resource and health monitoring MCP tools."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from chipcloud_mcp.client import ChipCloudClient
from chipcloud_mcp.tools import READ_ONLY_ANNOTATIONS, handle_chipcloud_errors

NodeStatusLiteral = Literal[
    "ok",
    "closed_Adm",
    "closed_Full",
    "closed_Busy",
    "closed_Wind",
    "closed_Loadmgr",
    "unreach",
    "unavail",
]


def register_node_tools(mcp: MCPServer[Any], client: ChipCloudClient) -> None:
    """Register ChipCloud node monitoring tools."""

    @mcp.tool(
        name="list_node_resources",
        title="查询节点资源与状态列表",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    @handle_chipcloud_errors
    async def list_node_resources(
        cluster_id: Annotated[
            str | None,
            Field(description="集群 ID（clusterId）；如已配置默认集群可省略"),
        ] = None,
        node_names: Annotated[
            list[str] | None,
            Field(description="可选：节点名列表筛选，如 ['zs01', 'zs02']"),
        ] = None,
        queue_names: Annotated[
            list[str] | None,
            Field(description="可选：所属队列名列表筛选，如 ['normal']"),
        ] = None,
        status: Annotated[
            list[NodeStatusLiteral] | None,
            Field(
                description=(
                    "可选：节点状态列表筛选，支持值："
                    "ok, closed_Adm, closed_Full, closed_Busy, closed_Wind, "
                    "closed_Loadmgr, unreach, unavail"
                )
            ),
        ] = None,
        node_types: Annotated[
            list[str] | None,
            Field(description="可选：节点类型列表筛选，如 ['slave']、['login']、['master']"),
        ] = None,
        sort_field: Annotated[
            str | None,
            Field(description="可选：排序字段（如 cpuRate、memoryRate、usedJobRate、systemLoad）"),
        ] = None,
        sort: Annotated[
            str | None,
            Field(description="可选：排序方向（如 asc / desc）"),
        ] = None,
    ) -> dict[str, Any]:
        """查询集群节点的实时 CPU/内存/磁盘/网络负载、作业槽占用、调度核心进程存活状态（processList）、SSH/VNC 会话数及节点健康状态。

        对应芯片云 API: POST /monitor-service/node/listNodeResource（端口 18090）。
        """
        cid = client.resolve_cluster_id(cluster_id)
        nodes = await client.list_node_resources(
            cluster_id=cid,
            node_names=node_names,
            queue_names=queue_names,
            status=list(status) if status else None,
            node_types=node_types,
            sort_field=sort_field,
            sort=sort,
        )
        return {
            "cluster_id": cid,
            "count": len(nodes),
            "nodes": nodes,
        }
