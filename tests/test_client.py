"""Tests for ChipCloudClient covering all 10 documented endpoints, retries, and 401 refresh."""

from __future__ import annotations

import json

import httpx
import pytest
import respx

from chipcloud_mcp.client import ChipCloudClient
from chipcloud_mcp.config import ChipCloudSettings
from chipcloud_mcp.models import ChipCloudAPIError, ChipCloudConnectionError
from tests.conftest import ADMIN_BASE, CLUSTER_ID, CONFIGURE_BASE, MONITOR_BASE


def _mock_login(token: str = "tok-1") -> respx.Route:
    return respx.get(f"{ADMIN_BASE}/v1/admin/inner/login").mock(
        return_value=httpx.Response(
            200,
            json={"remainNum": 16, "hasLicense": 1, "expireSecond": 3180502015, "token": token},
        )
    )


@respx.mock
async def test_all_documented_endpoints(settings: ChipCloudSettings) -> None:
    _mock_login("tok-all")

    clusters_route = respx.get(f"{ADMIN_BASE}/manageCluster").mock(
        return_value=httpx.Response(200, json=[{"clusterId": CLUSTER_ID, "clusterName": "c1"}])
    )
    active_jobs_route = respx.get(f"{ADMIN_BASE}/cluster/getJob").mock(
        return_value=httpx.Response(200, json=[{"id": "519001", "status": "RUN"}])
    )
    active_detail_route = respx.get(f"{ADMIN_BASE}/cluster/getJobDetail").mock(
        return_value=httpx.Response(
            200, json={"jobId": "519001", "status": "RUN", "pendReason": []}
        )
    )
    history_jobs_route = respx.post(f"{ADMIN_BASE}/jobInfo/jobHistoryPageNew").mock(
        return_value=httpx.Response(200, json=[{"id": "4194", "jobId": "206901", "status": "DONE"}])
    )
    history_detail_route = respx.get(f"{ADMIN_BASE}/jobInfo/getJobHistoryDetailNew").mock(
        return_value=httpx.Response(200, json={"id": "4194", "jobId": "206901", "status": "DONE"})
    )
    queue_names_route = respx.get(f"{MONITOR_BASE}/monitor-service/queue/listQueueNames").mock(
        return_value=httpx.Response(200, json=["ALL", "normal"])
    )
    queue_res_route = respx.post(f"{MONITOR_BASE}/monitor-service/queue/listQueueResource").mock(
        return_value=httpx.Response(200, json=[{"queueName": "normal", "pendJoTotal": 2}])
    )
    queue_cfg_route = respx.get(f"{CONFIGURE_BASE}/configure/queue/queueList").mock(
        return_value=httpx.Response(200, json=[{"name": "normal", "status": "Open:Active"}])
    )
    node_res_route = respx.post(f"{MONITOR_BASE}/monitor-service/node/listNodeResource").mock(
        return_value=httpx.Response(200, json=[{"nodeName": "zs02", "status": "ok"}])
    )

    async with ChipCloudClient(settings) as client:
        clusters = await client.list_clusters(name="c1")
        active = await client.list_active_jobs(cluster_id=CLUSTER_ID, status="RUN", page_size=20)
        detail = await client.get_active_job_detail(
            cluster_id=CLUSTER_ID, job_id="519001", job_index="0"
        )
        history = await client.list_history_jobs(
            cluster_id=CLUSTER_ID,
            queue_name="normal",
            min_runtime=3600,
            start_time="2025-09-09T00:00:00Z",
            end_time="2025-09-10T00:00:00Z",
        )
        hdetail = await client.get_history_job_detail(
            record_id="4194", end_time="2025-09-10 21:00:01"
        )
        qnames = await client.list_queue_names(cluster_id=CLUSTER_ID)
        qres = await client.list_queue_resources(cluster_id=CLUSTER_ID, queue_names=["normal"])
        qcfg = await client.list_queue_configs(cluster_id=CLUSTER_ID)
        nodes = await client.list_node_resources(
            cluster_id=CLUSTER_ID, node_types=["slave"], status=["ok"]
        )

    assert clusters[0]["clusterId"] == CLUSTER_ID
    assert active[0]["id"] == "519001"
    assert detail["jobId"] == "519001"
    assert history[0]["id"] == "4194"
    assert hdetail["jobId"] == "206901"
    assert qnames == ["ALL", "normal"]
    assert qres[0]["queueName"] == "normal"
    assert qcfg[0]["status"] == "Open:Active"
    assert nodes[0]["nodeName"] == "zs02"

    # Verify Authorization header on every service port
    for route in (
        clusters_route,
        active_jobs_route,
        active_detail_route,
        history_jobs_route,
        history_detail_route,
        queue_names_route,
        queue_res_route,
        queue_cfg_route,
        node_res_route,
    ):
        assert route.call_count == 1
        assert route.calls[0].request.headers["Authorization"] == "Bearer tok-all"

    # Verify POST body structure for history and nodes
    history_body = json.loads(history_jobs_route.calls[0].request.content)
    assert history_body["clusterId"] == CLUSTER_ID
    assert history_body["minRuntime"] == 3600
    assert history_body["startTime"] == 1757376000000
    assert history_body["endTime"] == 1757462400000

    node_body = json.loads(node_res_route.calls[0].request.content)
    assert node_body["nodeTypes"] == ["slave"]
    assert node_body["status"] == ["ok"]
    assert node_body["nodeNames"] == []


@respx.mock
async def test_client_auto_relogins_on_401(settings: ChipCloudSettings) -> None:
    login_route = respx.get(f"{ADMIN_BASE}/v1/admin/inner/login").mock(
        side_effect=[
            httpx.Response(200, json={"token": "expired-token", "expireSecond": 3600}),
            httpx.Response(200, json={"token": "fresh-token", "expireSecond": 3600}),
        ]
    )
    cluster_route = respx.get(f"{ADMIN_BASE}/manageCluster").mock(
        side_effect=[
            httpx.Response(401, json={"message": "token expired"}),
            httpx.Response(200, json=[{"clusterId": CLUSTER_ID}]),
        ]
    )

    async with ChipCloudClient(settings) as client:
        clusters = await client.list_clusters()

    assert clusters == [{"clusterId": CLUSTER_ID}]
    assert login_route.call_count == 2
    assert cluster_route.call_count == 2
    assert cluster_route.calls[0].request.headers["Authorization"] == "Bearer expired-token"
    assert cluster_route.calls[1].request.headers["Authorization"] == "Bearer fresh-token"


@respx.mock
async def test_client_retries_503_then_succeeds(settings: ChipCloudSettings) -> None:
    _mock_login("tok-retry")
    route = respx.get(f"{MONITOR_BASE}/monitor-service/queue/listQueueNames").mock(
        side_effect=[
            httpx.Response(503, text="Service Unavailable"),
            httpx.Response(200, json=["normal"]),
        ]
    )

    async with ChipCloudClient(settings) as client:
        names = await client.list_queue_names(cluster_id=CLUSTER_ID)

    assert names == ["normal"]
    assert route.call_count == 2


@respx.mock
async def test_client_raises_connection_error_after_timeout_retries(
    settings: ChipCloudSettings,
) -> None:
    _mock_login("tok-timeout")
    route = respx.get(f"{ADMIN_BASE}/manageCluster").mock(
        side_effect=httpx.ReadTimeout("timed out")
    )

    async with ChipCloudClient(settings) as client:
        with pytest.raises(ChipCloudConnectionError, match="failed after 3 attempt"):
            await client.list_clusters()

    assert route.call_count == 3


@respx.mock
async def test_client_raises_api_error_on_400(settings: ChipCloudSettings) -> None:
    _mock_login("tok-err")
    respx.get(f"{ADMIN_BASE}/cluster/getJob").mock(
        return_value=httpx.Response(400, json={"message": "invalid clusterId"})
    )

    async with ChipCloudClient(settings) as client:
        with pytest.raises(ChipCloudAPIError, match="invalid clusterId"):
            await client.list_active_jobs(cluster_id=CLUSTER_ID)
