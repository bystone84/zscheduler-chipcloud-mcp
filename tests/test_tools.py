"""End-to-end tests for MCP tools, resources, prompts, and composite diagnostics."""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import Any, cast

import httpx
import pytest
import respx
from mcp.server.mcpserver.exceptions import ToolError

from chipcloud_mcp.config import ChipCloudSettings
from chipcloud_mcp.server import create_mcp_server
from tests.conftest import ADMIN_BASE, CLUSTER_ID, CONFIGURE_BASE, MONITOR_BASE


def _extract_tool_json(result: Any) -> dict[str, Any]:
    """Extract JSON dict from MCPServer.call_tool return value."""
    structured = getattr(result, "structured_content", None)
    if isinstance(structured, dict):
        return structured
    content = getattr(result, "content", None)
    if isinstance(content, list) and content:
        return cast(dict[str, Any], json.loads(content[0].text))
    if isinstance(result, tuple):
        content_list, structured_obj = result
        if isinstance(structured_obj, dict):
            return structured_obj
        return cast(dict[str, Any], json.loads(content_list[0].text))
    if isinstance(result, list):
        return cast(dict[str, Any], json.loads(result[0].text))
    if isinstance(result, dict):
        return result
    raise AssertionError(f"Unexpected tool result type: {type(result)}")


async def test_mcp_registers_all_tools_resources_and_prompts(settings: ChipCloudSettings) -> None:
    mcp, client = create_mcp_server(settings)
    try:
        tools = await mcp.list_tools()
        tool_names = {t.name for t in tools}
        expected = {
            "check_auth_status",
            "list_clusters",
            "list_active_jobs",
            "get_active_job_detail",
            "list_history_jobs",
            "get_history_job_detail",
            "list_queue_names",
            "list_queue_resources",
            "list_queue_configs",
            "list_node_resources",
            "get_cluster_health_summary",
            "diagnose_pending_jobs",
        }
        assert tool_names == expected
        for tool in tools:
            assert tool.annotations is not None
            assert tool.annotations.read_only_hint is True
            assert tool.annotations.destructive_hint is False

        resources = await mcp.list_resources()
        resource_uris = {str(r.uri) for r in resources}
        assert "chipcloud://reference/enums" in resource_uris
        assert "chipcloud://clusters" in resource_uris

        prompts = await mcp.list_prompts()
        prompt_names = {p.name for p in prompts}
        assert {"cluster_inspection_report", "troubleshoot_job"} <= prompt_names

        enum_items = await mcp.read_resource("chipcloud://reference/enums")
        assert isinstance(enum_items, Iterable)
        first_item = next(iter(enum_items))
        raw_text = getattr(first_item, "content", None)
        assert isinstance(raw_text, str)
        enums = json.loads(raw_text)
        assert enums["node_statuses"]["closed_Loadmgr"]
        assert enums["queue_statuses"]["Open:Active"]
    finally:
        await client.aclose()


@respx.mock
async def test_cluster_health_summary_aggregates_and_degrades_gracefully(
    settings: ChipCloudSettings,
) -> None:
    respx.get(f"{ADMIN_BASE}/v1/admin/inner/login").mock(
        return_value=httpx.Response(200, json={"token": "tok-diag", "expireSecond": 3600})
    )
    respx.get(f"{ADMIN_BASE}/manageCluster").mock(
        return_value=httpx.Response(
            200, json=[{"clusterId": CLUSTER_ID, "clusterName": "prod-hpc", "status": "successful"}]
        )
    )
    respx.post(f"{MONITOR_BASE}/monitor-service/node/listNodeResource").mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "nodeName": "node-ok",
                    "ip": "10.0.66.51",
                    "status": "ok",
                    "nodeType": "slave",
                    "cpuTotal": 64,
                    "jobSlotTotal": 64,
                    "usedJobTotal": 60,
                    "usedJobRate": 94,
                    "runJobTotal": 12,
                    "cpuRate": 91,
                    "memoryRate": 60,
                    "diskRate": 20,
                    "processList": [{"name": "sscheduler", "status": 1}],
                },
                {
                    "nodeName": "node-bad",
                    "ip": "10.0.66.52",
                    "status": "unreach",
                    "nodeType": "slave",
                    "cpuTotal": 64,
                    "jobSlotTotal": 64,
                    "usedJobTotal": 0,
                    "usedJobRate": 0,
                    "runJobTotal": 0,
                    "cpuRate": 0,
                    "memoryRate": 0,
                    "diskRate": 0,
                    "processList": [
                        {"name": "loadmgr", "status": 1},
                        {"name": "sscheduler", "status": 0},
                    ],
                },
            ],
        )
    )
    respx.post(f"{MONITOR_BASE}/monitor-service/queue/listQueueResource").mock(
        return_value=httpx.Response(
            200,
            json=[
                {"queueName": "ALL", "pendJoTotal": 15, "avgPendDurationLong": 300},
                {
                    "queueName": "sim_gpu",
                    "pendJoTotal": 15,
                    "usedJobTotal": 60,
                    "jobSlotTotal": 64,
                    "slotUsedRate": 94,
                    "avgPendDuration": "5m",
                    "avgPendDurationLong": 300,
                },
            ],
        )
    )
    # Simulate configure service (:18082) returning 500 to verify graceful partial degradation
    respx.get(f"{CONFIGURE_BASE}/configure/queue/queueList").mock(
        return_value=httpx.Response(500, json={"message": "configure svc down"})
    )

    mcp, client = create_mcp_server(settings)
    try:
        result = await mcp.call_tool(
            "get_cluster_health_summary",
            {"cluster_id": CLUSTER_ID, "high_util_threshold": 85},
        )
        data = _extract_tool_json(result)
        assert data["health_status"] == "critical"
        assert data["cluster_info"]["clusterName"] == "prod-hpc"
        assert data["node_summary"]["total_nodes"] == 2
        assert len(data["node_summary"]["critical_nodes"]) == 1
        assert data["node_summary"]["critical_nodes"][0]["nodeName"] == "node-bad"
        assert data["node_summary"]["process_anomaly_nodes"][0]["unhealthyProcesses"] == [
            "sscheduler"
        ]
        assert len(data["node_summary"]["high_utilization_nodes"]) == 1
        assert data["queue_summary"]["top_pending_queues"][0]["queueName"] == "sim_gpu"
        assert any("list_queue_configs failed" in w for w in data["warnings"])
    finally:
        await client.aclose()


@respx.mock
async def test_diagnose_pending_jobs_aggregates_reasons(settings: ChipCloudSettings) -> None:
    respx.get(f"{ADMIN_BASE}/v1/admin/inner/login").mock(
        return_value=httpx.Response(200, json={"token": "tok-pend", "expireSecond": 3600})
    )
    respx.get(f"{ADMIN_BASE}/cluster/getJob").mock(
        return_value=httpx.Response(
            200,
            json=[
                {"id": "1001", "jobIndex": 0, "user": "alice", "queue": "normal", "slots": 4},
                {"id": "1002", "jobIndex": 0, "user": "bob", "queue": "normal", "slots": 4},
            ],
        )
    )
    respx.get(f"{CONFIGURE_BASE}/configure/queue/queueList").mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "name": "normal",
                    "status": "Open:Active",
                    "UJOB_LIMIT": "4",
                    "QJOB_LIMIT": "64",
                    "npend": "2",
                    "nrun": "64",
                }
            ],
        )
    )
    respx.get(f"{ADMIN_BASE}/cluster/getJobDetail").mock(
        side_effect=[
            httpx.Response(
                200,
                json={
                    "jobId": "1001",
                    "user": "alice",
                    "queue": "normal",
                    "pendReason": ["Queue job limit reached"],
                },
            ),
            httpx.Response(
                200,
                json={
                    "jobId": "1002",
                    "user": "bob",
                    "queue": "normal",
                    "pendReason": ["Queue job limit reached", "Insufficient memory"],
                },
            ),
        ]
    )

    mcp, client = create_mcp_server(settings)
    try:
        result = await mcp.call_tool(
            "diagnose_pending_jobs",
            {"cluster_id": CLUSTER_ID, "sample_size": 5},
        )
        data = _extract_tool_json(result)
        assert data["sampled_pending_count"] == 2
        assert data["pend_reason_distribution"][0] == {
            "reason": "Queue job limit reached",
            "count": 2,
        }
        assert "normal" in data["related_queue_configs"]
        assert data["related_queue_configs"]["normal"]["QJOB_LIMIT"] == "64"
    finally:
        await client.aclose()


async def test_missing_cluster_id_raises_structured_tool_error(settings: ChipCloudSettings) -> None:
    mcp, client = create_mcp_server(settings)
    try:
        with pytest.raises(ToolError) as exc_info:
            await mcp.call_tool("list_queue_names", {})
        msg = str(exc_info.value)
        json_start = msg.index("{")
        payload = json.loads(msg[json_start:])
        assert payload["error"] == "CHIPCLOUD_VALIDATION_ERROR"
        assert "cluster_id" in payload["message"]
    finally:
        await client.aclose()
