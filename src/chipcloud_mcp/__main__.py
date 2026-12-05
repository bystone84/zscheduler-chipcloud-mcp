"""CLI entrypoint supporting both stdio and Streamable HTTP MCP transports."""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
from typing import Literal

import uvicorn

from chipcloud_mcp import __version__
from chipcloud_mcp.config import ChipCloudSettings
from chipcloud_mcp.logging_config import configure_logging
from chipcloud_mcp.server import create_http_app, create_mcp_server

logger = logging.getLogger(__name__)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="chipcloud-mcp",
        description="Production MCP Server for ChipCloud (芯片云) APIs.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    parser.add_argument(
        "--env-file",
        default=None,
        help=(
            "Path to a .env file to load (overrides default .env / CHIPCLOUD_ENV_FILE). "
            "Recommended for stdio agents that scrub secret env vars (e.g. dsh, OpenCode)."
        ),
    )
    parser.add_argument(
        "--transport",
        choices=["stdio", "streamable-http"],
        default=None,
        help="MCP transport protocol (overrides MCP_TRANSPORT env var).",
    )
    parser.add_argument(
        "--host",
        default=None,
        help="Bind host for streamable-http mode (overrides MCP_HOST).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help="Bind port for streamable-http mode (overrides MCP_PORT).",
    )
    parser.add_argument(
        "--path",
        default=None,
        help="HTTP mount path for Streamable HTTP endpoint (overrides MCP_PATH).",
    )
    parser.add_argument(
        "--stateless",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Enable/disable stateless Streamable HTTP mode (overrides MCP_STATELESS_HTTP).",
    )
    parser.add_argument(
        "--json-response",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Return JSON instead of SSE streams in HTTP mode (overrides MCP_JSON_RESPONSE).",
    )
    parser.add_argument(
        "--log-level",
        choices=["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"],
        default=None,
        help="Logging level (overrides CHIPCLOUD_LOG_LEVEL).",
    )
    parser.add_argument(
        "--log-format",
        choices=["json", "text"],
        default=None,
        help="Logging format written to stderr (overrides CHIPCLOUD_LOG_FORMAT).",
    )
    return parser


async def _run_stdio(settings: ChipCloudSettings) -> None:
    mcp, client = create_mcp_server(settings)
    logger.info(
        "Starting ChipCloud MCP server in stdio mode",
        extra={
            "admin_url": settings.admin_base_url,
            "monitor_url": settings.monitor_base_url,
            "configure_url": settings.configure_base_url,
        },
    )
    try:
        await mcp.run_stdio_async()
    finally:
        await client.aclose()
        logger.info("ChipCloud MCP stdio server stopped")


def _run_http(settings: ChipCloudSettings) -> None:
    app = create_http_app(settings)
    uvicorn.run(
        app,
        host=settings.mcp_host,
        port=settings.mcp_port,
        log_level=settings.chipcloud_log_level.lower(),
        access_log=True,
    )


def main(argv: list[str] | None = None) -> None:
    parser = _build_parser()
    args = parser.parse_args(argv)

    overrides: dict[str, object] = {}
    if args.transport is not None:
        overrides["mcp_transport"] = args.transport
    if args.host is not None:
        overrides["mcp_host"] = args.host
    if args.port is not None:
        overrides["mcp_port"] = args.port
    if args.path is not None:
        overrides["mcp_path"] = args.path
    if args.stateless is not None:
        overrides["mcp_stateless_http"] = args.stateless
    if args.json_response is not None:
        overrides["mcp_json_response"] = args.json_response
    if args.log_level is not None:
        overrides["chipcloud_log_level"] = args.log_level
    if args.log_format is not None:
        overrides["chipcloud_log_format"] = args.log_format

    env_file = args.env_file or os.environ.get("CHIPCLOUD_ENV_FILE")
    if env_file is not None:
        env_file = os.path.expanduser(env_file)
        if not os.path.isfile(env_file):
            print(
                f"[chipcloud-mcp] Configuration error: env file not found: {env_file}",
                file=sys.stderr,
            )
            sys.exit(2)
        overrides["_env_file"] = env_file

    try:
        settings = ChipCloudSettings(**overrides)  # type: ignore[arg-type]
    except Exception as exc:
        print(f"[chipcloud-mcp] Configuration error: {exc}", file=sys.stderr)
        sys.exit(2)

    configure_logging(level=settings.chipcloud_log_level, log_format=settings.chipcloud_log_format)

    transport: Literal["stdio", "streamable-http"] = settings.mcp_transport
    if transport == "stdio":
        asyncio.run(_run_stdio(settings))
    else:
        _run_http(settings)


if __name__ == "__main__":
    main()
