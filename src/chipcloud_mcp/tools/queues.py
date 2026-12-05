"""Queue discovery, resource monitoring, and configuration MCP tools."""

from __future__ import annotations

from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from chipcloud_mcp.client import ChipCloudClient
from chipcloud_mcp.tools import READ_ONLY_ANNOTATIONS, handle_chipcloud_errors


def register_queue_tools(mcp: MCPServer[Any], client: ChipCloudClient) -> None:
    """Register ChipCloud queue tools across monitor-service (:18090) and configure (:18082)."""

    @mcp.tool(
        name="list_queue_names",
        title="查询队列名称列表",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    @handle_chipcloud_errors
    async def list_queue_names(
        cluster_id: Annotated[
            str | None,
            Field(description="集群 ID（clusterId）；如已配置默认集群可省略"),
        ] = None,
    ) -> dict[str, Any]:
        """查询指定集群下的所有队列名称列表。

        对应芯片云 API: GET /monitor-service/queue/listQueueNames（端口 18090）。
        """
        cid = client.resolve_cluster_id(cluster_id)
        names = await client.list_queue_names(cluster_id=cid)
        return {
            "cluster_id": cid,
            "count": len(names),
            "queue_names": names,
        }

    @mcp.tool(
        name="list_queue_resources",
        title="查询队列实时资源列表",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    @handle_chipcloud_errors
    async def list_queue_resources(
        cluster_id: Annotated[
            str | None,
            Field(description="集群 ID（clusterId）；如已配置默认集群可省略"),
        ] = None,
        queue_names: Annotated[
            list[str] | None,
            Field(description="可选：指定查询的队列名列表，空或不传表示查询全部队列"),
        ] = None,
        sort: Annotated[
            str | None,
            Field(description="可选：排序方向（如 asc / desc）"),
        ] = None,
        sort_field: Annotated[
            str | None,
            Field(
                description="可选：排序字段（如 cpuRate、memoryRate、slotUsedRate、avgPendDurationLong）"
            ),
        ] = None,
    ) -> dict[str, Any]:
        """查询队列的计算节点数、CPU/内存利用率、总/已用/排队作业槽数及平均排队时长。

        对应芯片云 API: POST /monitor-service/queue/listQueueResource（端口 18090）。
        """
        cid = client.resolve_cluster_id(cluster_id)
        resources = await client.list_queue_resources(
            cluster_id=cid,
            queue_names=queue_names,
            sort=sort,
            sort_field=sort_field,
        )
        return {
            "cluster_id": cid,
            "count": len(resources),
            "queues": resources,
        }

    @mcp.tool(
        name="list_queue_configs",
        title="查询队列调度配置列表",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    @handle_chipcloud_errors
    async def list_queue_configs(
        cluster_id: Annotated[
            str | None,
            Field(description="集群 ID（clusterId）；如已配置默认集群可省略"),
        ] = None,
    ) -> dict[str, Any]:
        """查询队列的调度配置与配额限制，包括队列状态（Open:Active 等）、调度策略、优先级、QJOB/UJOB/HJOB/PJOB_LIMIT 以及内存/Swap 阈值。

        对应芯片云 API: GET /configure/queue/queueList（端口 18082）。
        """
        cid = client.resolve_cluster_id(cluster_id)
        configs = await client.list_queue_configs(cluster_id=cid)
        return {
            "cluster_id": cid,
            "count": len(configs),
            "queues": configs,
        }
