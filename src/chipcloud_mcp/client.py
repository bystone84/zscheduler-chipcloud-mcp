"""Async HTTP client for all ChipCloud (芯片云) REST APIs with retries and auth refresh."""

from __future__ import annotations

import asyncio
import logging
import random
import time
import uuid
from typing import Any

import httpx

from chipcloud_mcp.auth import TokenManager
from chipcloud_mcp.config import ChipCloudSettings
from chipcloud_mcp.models import (
    ChipCloudAPIError,
    ChipCloudAuthError,
    ChipCloudConnectionError,
    ChipCloudValidationError,
    parse_epoch_millis,
)

logger = logging.getLogger(__name__)

_RETRYABLE_STATUS_CODES = frozenset({429, 502, 503, 504})


class ChipCloudClient:
    """Production async client wrapping all 10 documented ChipCloud APIs."""

    def __init__(
        self,
        settings: ChipCloudSettings,
        *,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.settings = settings
        self._owns_http_client = http_client is None
        self._http = http_client or httpx.AsyncClient(
            timeout=httpx.Timeout(
                connect=settings.chipcloud_connect_timeout,
                read=settings.chipcloud_read_timeout,
                write=settings.chipcloud_write_timeout,
                pool=settings.chipcloud_pool_timeout,
            ),
            limits=httpx.Limits(
                max_connections=settings.chipcloud_max_connections,
                max_keepalive_connections=settings.chipcloud_max_keepalive_connections,
            ),
            verify=settings.ssl_verify_arg,
            trust_env=settings.chipcloud_trust_env_proxy,
            follow_redirects=False,
        )
        self.token_manager = TokenManager(settings, self._http)

    async def __aenter__(self) -> ChipCloudClient:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        if self._owns_http_client:
            await self._http.aclose()

    def resolve_cluster_id(self, cluster_id: str | None) -> str:
        """Resolve cluster_id from explicit input or configured CHIPCLOUD_DEFAULT_CLUSTER_ID."""
        resolved = (cluster_id or "").strip() or (
            self.settings.chipcloud_default_cluster_id or ""
        ).strip()
        if not resolved:
            raise ChipCloudValidationError(
                "cluster_id is required. Call `list_clusters` first to discover available "
                "clusterId values, or configure CHIPCLOUD_DEFAULT_CLUSTER_ID."
            )
        return resolved

    async def _request(
        self,
        method: str,
        base_url: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> Any:
        url = f"{base_url}{path}"
        request_id = uuid.uuid4().hex[:12]
        max_attempts = 1 + self.settings.chipcloud_max_retries
        reauthed = False

        for attempt in range(1, max_attempts + 1):
            token = await self.token_manager.get_token()
            headers = {
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
                "X-Request-ID": request_id,
            }
            start = time.monotonic()

            try:
                response = await self._http.request(
                    method=method,
                    url=url,
                    params=params,
                    json=json_body,
                    headers=headers,
                )
            except (
                httpx.TimeoutException,
                httpx.ConnectError,
                httpx.RemoteProtocolError,
                httpx.ReadError,
            ) as exc:
                duration_ms = round((time.monotonic() - start) * 1000, 1)
                if attempt < max_attempts:
                    delay = self._backoff_seconds(attempt)
                    logger.warning(
                        "Transient upstream error; retrying",
                        extra={
                            "request_id": request_id,
                            "method": method,
                            "endpoint": path,
                            "attempt": attempt,
                            "max_attempts": max_attempts,
                            "delay_seconds": round(delay, 3),
                            "duration_ms": duration_ms,
                            "error_type": exc.__class__.__name__,
                        },
                    )
                    await asyncio.sleep(delay)
                    continue
                raise ChipCloudConnectionError(
                    f"Upstream request {method} {path} failed after {attempt} attempt(s): "
                    f"{exc.__class__.__name__}.",
                    endpoint=path,
                    details={"request_id": request_id, "attempts": attempt},
                ) from exc
            except httpx.HTTPError as exc:
                raise ChipCloudConnectionError(
                    f"HTTP transport error calling {method} {path}: {exc.__class__.__name__}.",
                    endpoint=path,
                    details={"request_id": request_id},
                ) from exc

            duration_ms = round((time.monotonic() - start) * 1000, 1)

            # Handle expired/revoked Bearer token with a single automatic re-login retry.
            if response.status_code == 401:
                if not reauthed and await self.token_manager.invalidate(token):
                    reauthed = True
                    logger.info(
                        "Upstream returned 401; refreshing token and retrying request",
                        extra={
                            "request_id": request_id,
                            "method": method,
                            "endpoint": path,
                            "duration_ms": duration_ms,
                        },
                    )
                    continue
                raise ChipCloudAuthError(
                    f"ChipCloud API rejected authentication (HTTP 401) for {method} {path}.",
                    status_code=401,
                    endpoint=path,
                    details={"request_id": request_id},
                )

            if response.status_code in _RETRYABLE_STATUS_CODES and attempt < max_attempts:
                delay = self._backoff_seconds(
                    attempt, retry_after=response.headers.get("Retry-After")
                )
                logger.warning(
                    "Retryable HTTP status from upstream; backing off",
                    extra={
                        "request_id": request_id,
                        "method": method,
                        "endpoint": path,
                        "status_code": response.status_code,
                        "attempt": attempt,
                        "delay_seconds": round(delay, 3),
                        "duration_ms": duration_ms,
                    },
                )
                await asyncio.sleep(delay)
                continue

            if response.status_code >= 400:
                snippet = self._extract_error_message(response)
                logger.error(
                    "ChipCloud API returned error response",
                    extra={
                        "request_id": request_id,
                        "method": method,
                        "endpoint": path,
                        "status_code": response.status_code,
                        "duration_ms": duration_ms,
                    },
                )
                raise ChipCloudAPIError(
                    f"ChipCloud API {method} {path} failed with HTTP {response.status_code}"
                    f"{f': {snippet}' if snippet else ''}.",
                    status_code=response.status_code,
                    endpoint=path,
                    details={"request_id": request_id},
                )

            logger.info(
                "ChipCloud API request completed",
                extra={
                    "request_id": request_id,
                    "method": method,
                    "endpoint": path,
                    "status_code": response.status_code,
                    "duration_ms": duration_ms,
                },
            )

            return self._parse_json_response(response, path=path, request_id=request_id)

        raise ChipCloudConnectionError(
            f"Upstream request {method} {path} failed unexpectedly.",
            endpoint=path,
            details={"request_id": request_id},
        )

    def _backoff_seconds(self, attempt: int, retry_after: str | None = None) -> float:
        if retry_after:
            try:
                parsed = float(retry_after)
                if 0 < parsed <= 60:
                    return parsed
            except ValueError:
                pass
        base = float(self.settings.chipcloud_retry_backoff_base) * float(2 ** (attempt - 1))
        # Bounded jitter in [0.5 * base, 1.0 * base] to avoid retry storms.
        jitter = random.uniform(0.5, 1.0)  # noqa: S311
        return float(min(base * jitter, 15.0))

    @staticmethod
    def _extract_error_message(response: httpx.Response) -> str:
        try:
            payload = response.json()
            if isinstance(payload, dict):
                for key in ("message", "msg", "error", "detail"):
                    val = payload.get(key)
                    if isinstance(val, str) and val.strip():
                        return val.strip()[:300]
        except ValueError:
            pass
        text = response.text.strip()
        return text[:300] if text else ""

    @staticmethod
    def _parse_json_response(response: httpx.Response, *, path: str, request_id: str) -> Any:
        if not response.content:
            return None
        try:
            data = response.json()
        except ValueError as exc:
            raise ChipCloudAPIError(
                f"ChipCloud API {path} returned invalid JSON.",
                status_code=response.status_code,
                endpoint=path,
                details={"request_id": request_id},
            ) from exc

        # Detect non-200 business error envelopes if an enterprise gateway wraps responses.
        if (
            isinstance(data, dict)
            and "code" in data
            and "data" in data
            and isinstance(data["code"], int)
            and data["code"] not in (0, 200)
        ):
            msg = data.get("message") or data.get("msg") or f"business code {data['code']}"
            raise ChipCloudAPIError(
                f"ChipCloud API {path} returned error: {msg}.",
                status_code=response.status_code,
                endpoint=path,
                details={"request_id": request_id, "business_code": data["code"]},
            )
        return data

    # ==================================================================
    # Section 1: User Authentication API
    # ==================================================================
    async def check_auth_status(self, *, force_refresh: bool = False) -> dict[str, Any]:
        """Verify login/token status without leaking secrets."""
        return await self.token_manager.verify_and_get_status(force_refresh=force_refresh)

    # ==================================================================
    # Section 2: Cluster Info API (:18083)
    # ==================================================================
    async def list_clusters(
        self,
        *,
        name: str | None = None,
        cad_ip: str | None = None,
    ) -> list[dict[str, Any]]:
        """GET /manageCluster — Query managed clusters."""
        params: dict[str, Any] = {
            "name": name or "",
            "cadIp": cad_ip or "",
        }
        data = await self._request(
            "GET",
            self.settings.admin_base_url,
            "/manageCluster",
            params=params,
        )
        return self._ensure_list(data)

    # ==================================================================
    # Section 3: Job APIs (:18083)
    # ==================================================================
    async def list_active_jobs(
        self,
        *,
        cluster_id: str | None = None,
        current_page: int = 1,
        page_size: int = 10,
        user_name: str | None = None,
        single_mem_value: str | None = None,
        queue_name: str | None = None,
        exec_host: str | None = None,
        status: str | None = None,
        search_text: str | None = None,
        max_runtime: str | None = None,
        min_runtime: str | None = None,
        min_mem: str | None = None,
        max_mem: str | None = None,
        order_by: str | None = None,
        ascend: str | None = None,
    ) -> Any:
        """GET /cluster/getJob — Query active jobs."""
        cid = self.resolve_cluster_id(cluster_id)
        params: dict[str, Any] = {
            "clusterId": cid,
            "currentPage": current_page,
            "pageSize": page_size,
        }
        optional_map = {
            "userName": user_name,
            "singleMemValue": single_mem_value,
            "queueName": queue_name,
            "execHost": exec_host,
            "status": status,
            "searchText": search_text,
            "maxRuntime": max_runtime,
            "minRuntime": min_runtime,
            "minMem": min_mem,
            "maxMem": max_mem,
            "orderBy": order_by,
            "ascend": ascend,
        }
        for key, value in optional_map.items():
            if value is not None and value != "":
                params[key] = value

        return await self._request(
            "GET",
            self.settings.admin_base_url,
            "/cluster/getJob",
            params=params,
        )

    async def get_active_job_detail(
        self,
        *,
        cluster_id: str | None = None,
        job_id: str,
        job_index: str = "0",
    ) -> dict[str, Any]:
        """GET /cluster/getJobDetail — Query active job detail."""
        cid = self.resolve_cluster_id(cluster_id)
        if not job_id.strip():
            raise ChipCloudValidationError("job_id must not be empty.")
        params = {
            "clusterId": cid,
            "jobId": job_id.strip(),
            "jobIndex": str(job_index).strip() or "0",
        }
        data = await self._request(
            "GET",
            self.settings.admin_base_url,
            "/cluster/getJobDetail",
            params=params,
        )
        return self._ensure_dict(data)

    async def list_history_jobs(
        self,
        *,
        cluster_id: str | None = None,
        page: int = 1,
        size: int = 10,
        queue_name: str | None = None,
        exec_host: str | None = None,
        submit_host: str | None = None,
        job_id: str | None = None,
        project: str | None = None,
        job_project: str | None = None,
        user: str | None = None,
        user_group: str | None = None,
        status: str | None = None,
        min_mem: float | None = None,
        max_mem: float | None = None,
        min_runtime: int | None = None,
        max_runtime: int | None = None,
        start_time: int | str | None = None,
        end_time: int | str | None = None,
        order_by: str | None = None,
        ascend: str | None = None,
    ) -> Any:
        """POST /jobInfo/jobHistoryPageNew — Query historical jobs."""
        cid = self.resolve_cluster_id(cluster_id)
        start_ms = parse_epoch_millis(start_time, "start_time")
        end_ms = parse_epoch_millis(end_time, "end_time")
        if start_ms is not None and end_ms is not None and start_ms > end_ms:
            raise ChipCloudValidationError("start_time must be less than or equal to end_time.")

        body: dict[str, Any] = {
            "page": page,
            "size": size,
            "clusterId": cid,
            "queueName": queue_name or "",
            "execHost": exec_host or "",
            "submitHost": submit_host or "",
            "jobId": job_id or "",
            "project": project or job_project or "",
            "user": user or "",
            "userGroup": user_group or "",
            "status": status or "",
            "orderBy": order_by or "",
            "ascend": ascend or "",
        }
        if job_project:
            body["jobProject"] = job_project
        if min_mem is not None:
            body["minMem"] = min_mem
        if max_mem is not None:
            body["maxMem"] = max_mem
        if min_runtime is not None:
            body["minRuntime"] = min_runtime
        if max_runtime is not None:
            body["maxRuntime"] = max_runtime
        if start_ms is not None:
            body["startTime"] = start_ms
        if end_ms is not None:
            body["endTime"] = end_ms

        return await self._request(
            "POST",
            self.settings.admin_base_url,
            "/jobInfo/jobHistoryPageNew",
            json_body=body,
        )

    async def get_history_job_detail(
        self,
        *,
        record_id: str,
        end_time: str,
    ) -> dict[str, Any]:
        """GET /jobInfo/getJobHistoryDetailNew — Query historical job detail."""
        if not record_id.strip():
            raise ChipCloudValidationError("record_id (id) must not be empty.")
        if not end_time.strip():
            raise ChipCloudValidationError(
                "end_time is required (format: 'YYYY-MM-DD HH:MM:SS', e.g. '2025-09-10 21:00:01')."
            )
        params = {
            "id": record_id.strip(),
            "endTime": end_time.strip(),
        }
        data = await self._request(
            "GET",
            self.settings.admin_base_url,
            "/jobInfo/getJobHistoryDetailNew",
            params=params,
        )
        return self._ensure_dict(data)

    # ==================================================================
    # Section 4: Queue APIs (:18090 & :18082)
    # ==================================================================
    async def list_queue_names(self, *, cluster_id: str | None = None) -> list[str]:
        """GET /monitor-service/queue/listQueueNames — Query queue name list."""
        cid = self.resolve_cluster_id(cluster_id)
        data = await self._request(
            "GET",
            self.settings.monitor_base_url,
            "/monitor-service/queue/listQueueNames",
            params={"clusterId": cid},
        )
        items = self._ensure_list(data)
        return [str(item) for item in items]

    async def list_queue_resources(
        self,
        *,
        cluster_id: str | None = None,
        queue_names: list[str] | None = None,
        sort: str | None = None,
        sort_field: str | None = None,
    ) -> list[dict[str, Any]]:
        """POST /monitor-service/queue/listQueueResource — Query queue resources."""
        cid = self.resolve_cluster_id(cluster_id)
        body: dict[str, Any] = {
            "clusterId": cid,
            "queueNames": queue_names or [],
            "sort": sort or "",
            "sortField": sort_field or "",
        }
        data = await self._request(
            "POST",
            self.settings.monitor_base_url,
            "/monitor-service/queue/listQueueResource",
            json_body=body,
        )
        return self._ensure_list(data)

    async def list_queue_configs(self, *, cluster_id: str | None = None) -> list[dict[str, Any]]:
        """GET /configure/queue/queueList — Query queue scheduler configurations."""
        cid = self.resolve_cluster_id(cluster_id)
        data = await self._request(
            "GET",
            self.settings.configure_base_url,
            "/configure/queue/queueList",
            params={"clusterId": cid},
        )
        return self._ensure_list(data)

    # ==================================================================
    # Section 5: Node API (:18090)
    # ==================================================================
    async def list_node_resources(
        self,
        *,
        cluster_id: str | None = None,
        node_names: list[str] | None = None,
        queue_names: list[str] | None = None,
        status: list[str] | None = None,
        node_types: list[str] | None = None,
        sort_field: str | None = None,
        sort: str | None = None,
    ) -> list[dict[str, Any]]:
        """POST /monitor-service/node/listNodeResource — Query compute/login node resources."""
        cid = self.resolve_cluster_id(cluster_id)
        body: dict[str, Any] = {
            "clusterId": cid,
            "nodeNames": node_names or [],
            "queueNames": queue_names or [],
            "status": status or [],
            "nodeTypes": node_types or [],
            "sortField": sort_field or "",
            "sort": sort or "",
        }
        data = await self._request(
            "POST",
            self.settings.monitor_base_url,
            "/monitor-service/node/listNodeResource",
            json_body=body,
        )
        return self._ensure_list(data)

    # ==================================================================
    # Payload helpers
    # ==================================================================
    @staticmethod
    def _ensure_list(data: Any) -> list[Any]:
        if data is None:
            return []
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            for key in ("data", "records", "list", "rows", "items"):
                candidate = data.get(key)
                if isinstance(candidate, list):
                    return candidate
        return [data]

    @staticmethod
    def _ensure_dict(data: Any) -> dict[str, Any]:
        if data is None:
            return {}
        if isinstance(data, dict):
            if "data" in data and isinstance(data["data"], dict) and len(data) <= 4:
                return data["data"]
            return data
        return {"value": data}
