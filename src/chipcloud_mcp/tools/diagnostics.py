"""High-value composite AIOps/HPC diagnostic MCP tools."""

from __future__ import annotations

import asyncio
from collections import Counter
from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from chipcloud_mcp.client import ChipCloudClient
from chipcloud_mcp.models import ENUM_REFERENCE
from chipcloud_mcp.tools import (
    READ_ONLY_ANNOTATIONS,
    extract_paginated_items,
    handle_chipcloud_errors,
)

_CRITICAL_NODE_STATUSES = frozenset({"closed_Loadmgr", "unreach", "unavail"})
_CLOSED_NODE_STATUSES = frozenset({"closed_Adm", "closed_Full", "closed_Busy", "closed_Wind"})


def _safe_int(val: Any, default: int = 0) -> int:
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def register_diagnostic_tools(mcp: MCPServer[Any], client: ChipCloudClient) -> None:
    """Register composite cluster health and pending-job triage tools."""

    @mcp.tool(
        name="get_cluster_health_summary",
        title="集群健康全景摘要（复合诊断）",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    @handle_chipcloud_errors
    async def get_cluster_health_summary(
        cluster_id: Annotated[
            str | None,
            Field(description="集群 ID（clusterId）；如已配置默认集群可省略"),
        ] = None,
        high_util_threshold: Annotated[
            int,
            Field(
                ge=50, le=100, description="高负载告警阈值百分比（CPU/内存/磁盘/作业槽），默认 85"
            ),
        ] = 85,
    ) -> dict[str, Any]:
        """并发聚合集群元数据、节点监控、队列资源与队列配置，一次性输出集群健康全景报告。

        适用于日常巡检、故障定位与容量评估，自动识别：
        - 异常/不可达/宕机/进程异常节点（unavail / unreach / closed_Loadmgr / process status != 1）
        - 高负载节点（CPU / 内存 / 磁盘 / 作业槽 >= 阈值）
        - 处于关闭或灭活状态的队列以及排队压力最大的队列
        支持部分降级：若某个子服务短暂不可用，仍返回其余维度并记录 warnings。
        """
        cid = client.resolve_cluster_id(cluster_id)
        warnings: list[str] = []

        gather_results: tuple[
            list[dict[str, Any]] | BaseException,
            list[dict[str, Any]] | BaseException,
            list[dict[str, Any]] | BaseException,
            list[dict[str, Any]] | BaseException,
        ] = await asyncio.gather(
            client.list_clusters(),
            client.list_node_resources(cluster_id=cid),
            client.list_queue_resources(cluster_id=cid),
            client.list_queue_configs(cluster_id=cid),
            return_exceptions=True,
        )
        clusters_res, nodes_res, queue_res_list, queue_cfg_list = gather_results

        cluster_meta: dict[str, Any] | None = None
        if isinstance(clusters_res, BaseException):
            warnings.append(f"list_clusters failed: {clusters_res}")
        else:
            for item in clusters_res:
                if str(item.get("clusterId") or item.get("id") or "") == cid:
                    cluster_meta = item
                    break

        nodes: list[dict[str, Any]] = []
        if isinstance(nodes_res, BaseException):
            warnings.append(f"list_node_resources failed: {nodes_res}")
        else:
            nodes = nodes_res

        queue_resources: list[dict[str, Any]] = []
        if isinstance(queue_res_list, BaseException):
            warnings.append(f"list_queue_resources failed: {queue_res_list}")
        else:
            queue_resources = queue_res_list

        queue_configs: list[dict[str, Any]] = []
        if isinstance(queue_cfg_list, BaseException):
            warnings.append(f"list_queue_configs failed: {queue_cfg_list}")
        else:
            queue_configs = queue_cfg_list

        # Aggregate node health
        node_status_counts: Counter[str] = Counter()
        critical_nodes: list[dict[str, Any]] = []
        closed_nodes: list[dict[str, Any]] = []
        high_util_nodes: list[dict[str, Any]] = []
        process_anomaly_nodes: list[dict[str, Any]] = []

        total_cpu = 0
        total_slots = 0
        used_slots = 0
        running_jobs_on_nodes = 0

        for node in nodes:
            status = str(node.get("status") or "unknown")
            node_status_counts[status] += 1

            total_cpu += _safe_int(node.get("cpuTotal"))
            total_slots += _safe_int(node.get("jobSlotTotal"))
            used_slots += _safe_int(node.get("usedJobTotal"))
            running_jobs_on_nodes += _safe_int(node.get("runJobTotal"))

            node_brief = {
                "nodeName": node.get("nodeName"),
                "ip": node.get("ip"),
                "status": status,
                "statusDesc": ENUM_REFERENCE["node_statuses"].get(status, "未知状态"),
                "nodeType": node.get("nodeType"),
                "cpuRate": node.get("cpuRate"),
                "memoryRate": node.get("memoryRate"),
                "diskRate": node.get("diskRate"),
                "usedJobRate": node.get("usedJobRate"),
            }

            if status in _CRITICAL_NODE_STATUSES:
                critical_nodes.append(node_brief)
            elif status in _CLOSED_NODE_STATUSES:
                closed_nodes.append(node_brief)

            if (
                _safe_float(node.get("cpuRate")) >= high_util_threshold
                or _safe_float(node.get("memoryRate")) >= high_util_threshold
                or _safe_float(node.get("diskRate")) >= high_util_threshold
                or _safe_float(node.get("usedJobRate")) >= high_util_threshold
            ):
                high_util_nodes.append(node_brief)

            proc_list = node.get("processList")
            if isinstance(proc_list, list):
                dead_procs = [
                    p.get("name")
                    for p in proc_list
                    if isinstance(p, dict) and _safe_int(p.get("status"), 1) != 1
                ]
                if dead_procs:
                    process_anomaly_nodes.append(
                        {
                            "nodeName": node.get("nodeName"),
                            "ip": node.get("ip"),
                            "status": status,
                            "unhealthyProcesses": dead_procs,
                        }
                    )

        # Aggregate queue pressure & non-active queues
        non_active_queues = [
            {
                "name": cfg.get("name"),
                "status": cfg.get("status"),
                "statusDesc": ENUM_REFERENCE["queue_statuses"].get(
                    str(cfg.get("status") or ""), "未知状态"
                ),
                "npend": cfg.get("npend"),
                "nrun": cfg.get("nrun"),
            }
            for cfg in queue_configs
            if cfg.get("status") != "Open:Active"
        ]

        queues_by_pending = sorted(
            [
                {
                    "queueName": q.get("queueName"),
                    "pendSlots": _safe_int(q.get("pendJoTotal", q.get("pendJobTotal"))),
                    "usedSlots": _safe_int(q.get("usedJobTotal")),
                    "totalSlots": _safe_int(q.get("jobSlotTotal")),
                    "slotUsedRate": q.get("slotUsedRate"),
                    "avgPendDuration": q.get("avgPendDuration"),
                    "avgPendDurationLong": _safe_int(q.get("avgPendDurationLong")),
                }
                for q in queue_resources
                if str(q.get("queueName") or "").upper() != "ALL"
            ],
            key=lambda x: (x["pendSlots"], x["avgPendDurationLong"]),
            reverse=True,
        )

        slot_utilization_pct = (
            round((used_slots / total_slots) * 100, 1) if total_slots > 0 else 0.0
        )

        health_status = "healthy"
        if critical_nodes or process_anomaly_nodes:
            health_status = "critical"
        elif closed_nodes or high_util_nodes or non_active_queues or warnings:
            health_status = "degraded"

        return {
            "cluster_id": cid,
            "health_status": health_status,
            "cluster_info": cluster_meta,
            "node_summary": {
                "total_nodes": len(nodes),
                "status_distribution": dict(node_status_counts),
                "total_cpu_cores": total_cpu,
                "total_job_slots": total_slots,
                "used_job_slots": used_slots,
                "slot_utilization_pct": slot_utilization_pct,
                "running_jobs_total": running_jobs_on_nodes,
                "critical_nodes": critical_nodes,
                "closed_nodes": closed_nodes,
                "process_anomaly_nodes": process_anomaly_nodes,
                "high_utilization_nodes": high_util_nodes,
            },
            "queue_summary": {
                "total_queues_configured": len(queue_configs),
                "non_active_queues": non_active_queues,
                "top_pending_queues": queues_by_pending[:10],
            },
            "warnings": warnings,
        }

    @mcp.tool(
        name="diagnose_pending_jobs",
        title="排队作业根因分析（复合诊断）",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    @handle_chipcloud_errors
    async def diagnose_pending_jobs(
        cluster_id: Annotated[
            str | None,
            Field(description="集群 ID（clusterId）；如已配置默认集群可省略"),
        ] = None,
        queue_name: Annotated[
            str | None,
            Field(description="可选：限定排查指定队列的排队作业"),
        ] = None,
        user_name: Annotated[
            str | None,
            Field(description="可选：限定排查指定用户的排队作业"),
        ] = None,
        sample_size: Annotated[
            int,
            Field(
                ge=1,
                le=25,
                description="最多并发深入查询详情的排队作业数量（默认 10，最大 25，避免对上游造成过大压力）",
            ),
        ] = 10,
    ) -> dict[str, Any]:
        """自动抓取 PEND 排队作业并并发查询作业详情，聚合 pendReason 根因分布、关联队列配额限制与节点状态。

        一步定位「为什么作业一直在排队」，省去人工逐个查看 getJobDetail 和 queueList。
        """
        cid = client.resolve_cluster_id(cluster_id)
        warnings: list[str] = []

        pending_raw, queue_configs_res = await asyncio.gather(
            client.list_active_jobs(
                cluster_id=cid,
                current_page=1,
                page_size=sample_size,
                queue_name=queue_name,
                user_name=user_name,
                status="PEND",
            ),
            client.list_queue_configs(cluster_id=cid),
            return_exceptions=True,
        )

        if isinstance(pending_raw, BaseException):
            raise pending_raw

        pending_jobs, total_pending = extract_paginated_items(pending_raw)

        queue_cfg_map: dict[str, dict[str, Any]] = {}
        if isinstance(queue_configs_res, BaseException):
            warnings.append(f"list_queue_configs failed: {queue_configs_res}")
        else:
            for cfg in queue_configs_res:
                qname = cfg.get("name")
                if isinstance(qname, str):
                    queue_cfg_map[qname] = cfg

        semaphore = asyncio.Semaphore(5)

        async def _fetch_detail(job: dict[str, Any]) -> dict[str, Any]:
            jid = str(job.get("id") or job.get("jobId") or "")
            jidx = str(job.get("jobIndex") if job.get("jobIndex") is not None else "0")
            async with semaphore:
                try:
                    detail = await client.get_active_job_detail(
                        cluster_id=cid,
                        job_id=jid,
                        job_index=jidx,
                    )
                    return {"job": job, "detail": detail, "error": None}
                except Exception as exc:  # noqa: BLE001
                    return {"job": job, "detail": None, "error": str(exc)}

        detail_results = await asyncio.gather(*[_fetch_detail(j) for j in pending_jobs])

        reason_counter: Counter[str] = Counter()
        affected_queues: set[str] = set()
        sampled_jobs: list[dict[str, Any]] = []

        for item in detail_results:
            job = item["job"]
            detail = item["detail"]
            qname = str(job.get("queue") or (detail.get("queue") if detail else "") or "")
            if qname:
                affected_queues.add(qname)

            if item["error"]:
                warnings.append(f"get_active_job_detail({job.get('id')}) failed: {item['error']}")
                sampled_jobs.append(
                    {
                        "jobId": job.get("id"),
                        "user": job.get("user"),
                        "queue": qname,
                        "submitTime": job.get("submitTime"),
                        "pendReason": [],
                        "detailError": item["error"],
                    }
                )
                continue

            assert detail is not None
            raw_reasons = detail.get("pendReason")
            reasons: list[str] = []
            if isinstance(raw_reasons, list):
                for r in raw_reasons:
                    text = str(r).strip()
                    if text:
                        reasons.append(text)
                        reason_counter[text] += 1
            elif isinstance(raw_reasons, str) and raw_reasons.strip():
                reasons.append(raw_reasons.strip())
                reason_counter[raw_reasons.strip()] += 1

            sampled_jobs.append(
                {
                    "jobId": detail.get("jobId") or job.get("id"),
                    "jobIndex": job.get("jobIndex", 0),
                    "user": detail.get("user") or job.get("user"),
                    "queue": qname,
                    "submitTime": detail.get("submitTime") or job.get("submitTime"),
                    "slots": job.get("slots"),
                    "effectiveResreq": detail.get("effectiveResreq"),
                    "pendReason": reasons,
                }
            )

        related_queue_configs = {
            q: {
                "status": queue_cfg_map[q].get("status"),
                "specificationName": queue_cfg_map[q].get("specificationName"),
                "PRIORITY": queue_cfg_map[q].get("PRIORITY"),
                "QJOB_LIMIT": queue_cfg_map[q].get("QJOB_LIMIT"),
                "UJOB_LIMIT": queue_cfg_map[q].get("UJOB_LIMIT"),
                "HJOB_LIMIT": queue_cfg_map[q].get("HJOB_LIMIT"),
                "PJOB_LIMIT": queue_cfg_map[q].get("PJOB_LIMIT"),
                "MEM": queue_cfg_map[q].get("MEM"),
                "SWP": queue_cfg_map[q].get("SWP"),
                "npend": queue_cfg_map[q].get("npend"),
                "nrun": queue_cfg_map[q].get("nrun"),
            }
            for q in sorted(affected_queues)
            if q in queue_cfg_map
        }

        return {
            "cluster_id": cid,
            "filters": {"queue_name": queue_name, "user_name": user_name},
            "sampled_pending_count": len(pending_jobs),
            "total_pending_reported": total_pending,
            "pend_reason_distribution": [
                {"reason": reason, "count": count} for reason, count in reason_counter.most_common()
            ],
            "related_queue_configs": related_queue_configs,
            "sampled_jobs": sampled_jobs,
            "warnings": warnings,
        }
