"""Active and historical job query MCP tools."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from chipcloud_mcp.client import ChipCloudClient
from chipcloud_mcp.tools import (
    READ_ONLY_ANNOTATIONS,
    extract_paginated_items,
    handle_chipcloud_errors,
)

JobStatusLiteral = Literal[
    "RUN",
    "PEND",
    "PSUSP",
    "SSUSP",
    "USUSP",
    "UNKWN",
    "ZOMBI",
    "DONE",
    "EXIT",
]


def register_job_tools(mcp: MCPServer[Any], client: ChipCloudClient) -> None:
    """Register ChipCloud active and historical job tools."""

    @mcp.tool(
        name="list_active_jobs",
        title="查询活动作业列表",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    @handle_chipcloud_errors
    async def list_active_jobs(
        cluster_id: Annotated[
            str | None,
            Field(description="集群 ID（clusterId）；如已配置默认集群可省略"),
        ] = None,
        current_page: Annotated[
            int,
            Field(ge=1, le=10000, description="页码，从 1 开始，默认 1"),
        ] = 1,
        page_size: Annotated[
            int,
            Field(ge=1, le=200, description="每页记录数，默认 10，最大 200"),
        ] = 10,
        user_name: Annotated[
            str | None,
            Field(description="可选：按作业提交用户名筛选（userName）"),
        ] = None,
        queue_name: Annotated[
            str | None,
            Field(description="可选：按运行队列名筛选（queueName）"),
        ] = None,
        exec_host: Annotated[
            str | None,
            Field(description="可选：按运行节点主机名筛选（execHost）"),
        ] = None,
        status: Annotated[
            JobStatusLiteral | None,
            Field(
                description="可选：按作业状态筛选：RUN/PEND/PSUSP/SSUSP/USUSP/UNKWN/ZOMBI/DONE/EXIT"
            ),
        ] = None,
        search_text: Annotated[
            str | None,
            Field(description="可选：按作业 ID 搜索（searchText）"),
        ] = None,
        single_mem_value: Annotated[
            str | None,
            Field(description="可选：内存数值筛选（singleMemValue）"),
        ] = None,
        min_runtime: Annotated[
            str | None,
            Field(description="可选：大于运行时长筛选，单位秒（minRuntime）"),
        ] = None,
        max_runtime: Annotated[
            str | None,
            Field(description="可选：小于运行时长筛选，单位秒（maxRuntime）"),
        ] = None,
        min_mem: Annotated[
            str | None,
            Field(description="可选：内存筛选下限/阈值（minMem，遵循平台原参数语义）"),
        ] = None,
        max_mem: Annotated[
            str | None,
            Field(description="可选：内存筛选上限/阈值（maxMem，遵循平台原参数语义）"),
        ] = None,
        order_by: Annotated[
            str | None,
            Field(description="可选：排序字段（orderBy）"),
        ] = None,
        ascend: Annotated[
            str | None,
            Field(description="可选：排序方向（ascend，如 asc/desc 或 true/false）"),
        ] = None,
    ) -> dict[str, Any]:
        """分页查询芯片云集群中的活动作业列表（运行中、排队中、挂起中等）。

        对应芯片云 API: GET /cluster/getJob（端口 18083）。
        """
        cid = client.resolve_cluster_id(cluster_id)
        raw = await client.list_active_jobs(
            cluster_id=cid,
            current_page=current_page,
            page_size=page_size,
            user_name=user_name,
            single_mem_value=single_mem_value,
            queue_name=queue_name,
            exec_host=exec_host,
            status=status,
            search_text=search_text,
            max_runtime=max_runtime,
            min_runtime=min_runtime,
            min_mem=min_mem,
            max_mem=max_mem,
            order_by=order_by,
            ascend=ascend,
        )
        jobs, total = extract_paginated_items(raw)
        return {
            "cluster_id": cid,
            "current_page": current_page,
            "page_size": page_size,
            "count": len(jobs),
            "total": total,
            "jobs": jobs,
        }

    @mcp.tool(
        name="get_active_job_detail",
        title="查询活动作业详情",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    @handle_chipcloud_errors
    async def get_active_job_detail(
        job_id: Annotated[
            str,
            Field(min_length=1, description="作业 ID（jobId，如 '519001'）"),
        ],
        cluster_id: Annotated[
            str | None,
            Field(description="集群 ID（clusterId）；如已配置默认集群可省略"),
        ] = None,
        job_index: Annotated[
            str,
            Field(description="数组作业编号（jobIndex），非数组作业默认传 '0'"),
        ] = "0",
    ) -> dict[str, Any]:
        """查询单个活动作业的详细信息，包含命令行、资源需求、进程 PIDs、峰值 CPU/内存、排队原因（pendReason）与挂起原因（suspReason）。

        对应芯片云 API: GET /cluster/getJobDetail（端口 18083）。
        """
        cid = client.resolve_cluster_id(cluster_id)
        detail = await client.get_active_job_detail(
            cluster_id=cid,
            job_id=job_id,
            job_index=job_index,
        )
        return {
            "cluster_id": cid,
            "job_id": job_id,
            "job_index": job_index,
            "detail": detail,
        }

    @mcp.tool(
        name="list_history_jobs",
        title="查询历史作业列表",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    @handle_chipcloud_errors
    async def list_history_jobs(
        cluster_id: Annotated[
            str | None,
            Field(description="集群 ID（clusterId）；如已配置默认集群可省略"),
        ] = None,
        page: Annotated[
            int,
            Field(ge=1, le=10000, description="页码，从 1 开始，默认 1"),
        ] = 1,
        size: Annotated[
            int,
            Field(ge=1, le=200, description="每页记录数，默认 10，最大 200"),
        ] = 10,
        queue_name: Annotated[
            str | None,
            Field(description="可选：作业运行队列名（queueName）"),
        ] = None,
        exec_host: Annotated[
            str | None,
            Field(description="可选：作业运行节点（execHost）"),
        ] = None,
        submit_host: Annotated[
            str | None,
            Field(description="可选：作业提交节点（submitHost）"),
        ] = None,
        job_id: Annotated[
            str | None,
            Field(description="可选：作业 ID（jobId）"),
        ] = None,
        project: Annotated[
            str | None,
            Field(description="可选：作业项目名称（project）"),
        ] = None,
        job_project: Annotated[
            str | None,
            Field(description="可选：作业项目名称兼容字段（jobProject）"),
        ] = None,
        user: Annotated[
            str | None,
            Field(description="可选：作业用户名（user）"),
        ] = None,
        user_group: Annotated[
            str | None,
            Field(description="可选：作业用户组（userGroup）"),
        ] = None,
        status: Annotated[
            JobStatusLiteral | None,
            Field(description="可选：作业状态筛选（历史作业常见 DONE / EXIT）"),
        ] = None,
        min_mem: Annotated[
            float | None,
            Field(ge=0, description="可选：大于作业内存（minMem）"),
        ] = None,
        max_mem: Annotated[
            float | None,
            Field(ge=0, description="可选：小于作业内存（maxMem）"),
        ] = None,
        min_runtime: Annotated[
            int | None,
            Field(ge=0, description="可选：大于作业运行时长，单位秒（minRuntime）"),
        ] = None,
        max_runtime: Annotated[
            int | None,
            Field(ge=0, description="可选：小于作业运行时长，单位秒（maxRuntime）"),
        ] = None,
        start_time: Annotated[
            int | str | None,
            Field(
                description="可选：查询开始时间，支持毫秒时间戳（如 1757412172423）或 ISO/日期时间字符串（如 '2025-09-09 00:00:00'）"
            ),
        ] = None,
        end_time: Annotated[
            int | str | None,
            Field(
                description="可选：查询结束时间，支持毫秒时间戳（如 1758016972423）或 ISO/日期时间字符串（如 '2025-09-16 23:59:59'）"
            ),
        ] = None,
        order_by: Annotated[
            str | None,
            Field(description="可选：排序字段（orderBy）"),
        ] = None,
        ascend: Annotated[
            str | None,
            Field(description="可选：排序方向（ascend）"),
        ] = None,
    ) -> dict[str, Any]:
        """分页查询芯片云历史作业列表，支持队列、用户、项目、状态、内存/运行时长以及时间区间过滤。

        对应芯片云 API: POST /jobInfo/jobHistoryPageNew（端口 18083）。
        返回记录中的 id 与 endTime 可用于调用 get_history_job_detail 查看完整历史详情。
        """
        cid = client.resolve_cluster_id(cluster_id)
        raw = await client.list_history_jobs(
            cluster_id=cid,
            page=page,
            size=size,
            queue_name=queue_name,
            exec_host=exec_host,
            submit_host=submit_host,
            job_id=job_id,
            project=project,
            job_project=job_project,
            user=user,
            user_group=user_group,
            status=status,
            min_mem=min_mem,
            max_mem=max_mem,
            min_runtime=min_runtime,
            max_runtime=max_runtime,
            start_time=start_time,
            end_time=end_time,
            order_by=order_by,
            ascend=ascend,
        )
        jobs, total = extract_paginated_items(raw)
        return {
            "cluster_id": cid,
            "page": page,
            "size": size,
            "count": len(jobs),
            "total": total,
            "jobs": jobs,
        }

    @mcp.tool(
        name="get_history_job_detail",
        title="查询历史作业详情",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    @handle_chipcloud_errors
    async def get_history_job_detail(
        record_id: Annotated[
            str,
            Field(
                min_length=1,
                description="历史作业数据库编号 id（来自 list_history_jobs 返回的 id 字段，如 '4194'）",
            ),
        ],
        end_time: Annotated[
            str,
            Field(
                min_length=1,
                description="作业完成时间（格式 'YYYY-MM-DD HH:MM:SS'，来自 list_history_jobs 返回的 endTime 字段，如 '2025-09-10 21:00:01'）",
            ),
        ],
    ) -> dict[str, Any]:
        """查询单条历史作业的详细信息，包括退出码/退出原因、排队与运行时长、峰值/平均内存与 CPU 指标等。

        对应芯片云 API: GET /jobInfo/getJobHistoryDetailNew（端口 18083）。
        """
        detail = await client.get_history_job_detail(
            record_id=record_id,
            end_time=end_time,
        )
        return {
            "id": record_id,
            "end_time": end_time,
            "detail": detail,
        }
