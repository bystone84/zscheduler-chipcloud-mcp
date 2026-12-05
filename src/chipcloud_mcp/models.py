"""Domain enums, exception hierarchy, reference metadata, and parsing helpers."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


class LoginType(StrEnum):
    """ChipCloud user authentication type (Section 1.2.1)."""

    LOCAL = "LOCAL"
    AD = "AD"
    LDAP = "LDAP"
    NIS = "NIS"


class ClusterType(StrEnum):
    """ChipCloud cluster type (Section 2.2.1)."""

    LOCAL = "local"
    REMOTE = "remote"


class JobStatus(StrEnum):
    """ChipCloud job status enum (Section 3.2.1)."""

    RUN = "RUN"
    PEND = "PEND"
    PSUSP = "PSUSP"
    SSUSP = "SSUSP"
    USUSP = "USUSP"
    UNKWN = "UNKWN"
    ZOMBI = "ZOMBI"
    DONE = "DONE"
    EXIT = "EXIT"


class QueueStatus(StrEnum):
    """ChipCloud queue status enum (Section 4.2.1)."""

    OPEN_ACTIVE = "Open:Active"
    OPEN_INACTIVE = "Open:Inactive"
    CLOSED_ACTIVE = "Closed:Active"
    CLOSED_INACTIVE = "Closed:Inactive"


class NodeStatus(StrEnum):
    """ChipCloud node status enum (Section 5.2.1)."""

    OK = "ok"
    CLOSED_ADM = "closed_Adm"
    CLOSED_FULL = "closed_Full"
    CLOSED_BUSY = "closed_Busy"
    CLOSED_WIND = "closed_Wind"
    CLOSED_LOADMGR = "closed_Loadmgr"
    UNREACH = "unreach"
    UNAVAIL = "unavail"


ENUM_REFERENCE: dict[str, dict[str, str]] = {
    "login_types": {
        "LOCAL": "平台用户",
        "AD": "AD域控用户",
        "LDAP": "LDAP域控用户",
        "NIS": "NIS用户",
    },
    "cluster_types": {
        "local": "本地集群",
        "remote": "远端集群",
    },
    "job_statuses": {
        "RUN": "运行中",
        "PEND": "排队中",
        "PSUSP": "排队挂起中",
        "SSUSP": "系统挂起中",
        "USUSP": "用户挂起中",
        "UNKWN": "未知",
        "ZOMBI": "僵尸态",
        "DONE": "已完成",
        "EXIT": "已退出",
    },
    "queue_statuses": {
        "Open:Active": "开启：激活（可接收并调度作业）",
        "Open:Inactive": "开启：灭活（可接收作业，暂停调度）",
        "Closed:Active": "关闭：激活（不接收新作业，已有作业继续调度）",
        "Closed:Inactive": "关闭：灭活（既不接收新作业也不调度）",
    },
    "node_statuses": {
        "ok": "节点正常，可接收作业",
        "closed_Adm": "节点已被管理员关闭，不可接收作业",
        "closed_Full": "已达到节点最大可运行作业槽数，不可接收作业",
        "closed_Busy": "主机负载超过配置阈值，不可接收作业",
        "closed_Wind": "主机因分发窗口配置关闭，不可接收作业",
        "closed_Loadmgr": "节点loadmgr进程异常，sscheduler进程正常",
        "unreach": "节点loadmgr进程正常，sscheduler进程异常",
        "unavail": "节点宕机，或节点loadmgr和sscheduler进程异常",
    },
}


class ChipCloudError(Exception):
    """Base exception for all ChipCloud MCP errors."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "CHIPCLOUD_ERROR",
        status_code: int | None = None,
        endpoint: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.endpoint = endpoint
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "error": self.code,
            "message": self.message,
        }
        if self.status_code is not None:
            payload["status_code"] = self.status_code
        if self.endpoint:
            payload["endpoint"] = self.endpoint
        if self.details:
            payload["details"] = self.details
        return payload


class ChipCloudAuthError(ChipCloudError):
    """Raised when login or Bearer token authentication fails."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        endpoint: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            message,
            code="CHIPCLOUD_AUTH_ERROR",
            status_code=status_code,
            endpoint=endpoint,
            details=details,
        )


class ChipCloudAPIError(ChipCloudError):
    """Raised when ChipCloud returns a non-success HTTP status or malformed payload."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        endpoint: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            message,
            code="CHIPCLOUD_API_ERROR",
            status_code=status_code,
            endpoint=endpoint,
            details=details,
        )


class ChipCloudConnectionError(ChipCloudError):
    """Raised on network failures or upstream timeouts after retries are exhausted."""

    def __init__(
        self,
        message: str,
        *,
        endpoint: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            message,
            code="CHIPCLOUD_CONNECTION_ERROR",
            endpoint=endpoint,
            details=details,
        )


class ChipCloudValidationError(ChipCloudError):
    """Raised when tool input parameters fail domain validation."""

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message, code="CHIPCLOUD_VALIDATION_ERROR", details=details)


def parse_epoch_millis(value: int | str | None, field_name: str) -> int | None:
    """Convert an integer timestamp or ISO/datetime string into epoch milliseconds.

    Accepts:
    - ``None`` -> ``None``
    - ``int``: if >= 10**11 treated as milliseconds; otherwise treated as seconds and * 1000.
    - ``str``: numeric string, ``YYYY-MM-DD HH:MM:SS``, or ISO-8601 (e.g. ``2025-09-10T21:00:01Z``).
      Naive datetimes without timezone offset are interpreted in the server's local timezone.
    """
    if value is None:
        return None

    if isinstance(value, bool):
        raise ChipCloudValidationError(
            f"{field_name} must be an integer timestamp or datetime string."
        )

    if isinstance(value, int):
        if value < 0:
            raise ChipCloudValidationError(f"{field_name} must be a non-negative timestamp.")
        return value if value >= 100_000_000_000 else value * 1000

    cleaned = value.strip()
    if not cleaned:
        return None

    if cleaned.isdigit():
        num = int(cleaned)
        return num if num >= 100_000_000_000 else num * 1000

    normalized = cleaned.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise ChipCloudValidationError(
            f"Invalid {field_name} value '{value}'. Expected epoch milliseconds or "
            "ISO-8601 / 'YYYY-MM-DD HH:MM:SS' datetime string."
        ) from exc

    if dt.tzinfo is None:
        local_tz = datetime.now(UTC).astimezone().tzinfo
        dt = dt.replace(tzinfo=local_tz)
    return int(dt.timestamp() * 1000)
