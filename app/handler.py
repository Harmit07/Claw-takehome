"""AWS Lambda + API Gateway handler for /health and /search."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

from app.config import Settings
from app.proxy import (
    ProxyConfigurationError,
    ProxyError,
    ProxyRotator,
    fetch_egress_ip,
    parse_proxy_list,
)
from app.tmview import TMviewClient, TMviewError

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

_SETTINGS: Settings | None = None
_ROTATOR: ProxyRotator | None = None
_CLIENT: TMviewClient | None = None


def _get_runtime() -> tuple[Settings, ProxyRotator, TMviewClient]:
    """Lazily initialize and cache config, proxy rotator, and TMview client."""
    global _SETTINGS, _ROTATOR, _CLIENT
    if _SETTINGS is None:
        _SETTINGS = Settings.from_env()
    if _ROTATOR is None:
        proxies = parse_proxy_list(_SETTINGS.proxy_urls_raw, _SETTINGS.proxy_url)
        _ROTATOR = ProxyRotator(proxies)
    if _CLIENT is None:
        _CLIENT = TMviewClient(
            base_url=_SETTINGS.tmview_base_url,
            page_size=_SETTINGS.tmview_page_size,
            timeout_sec=_SETTINGS.request_timeout_sec,
            request_delay_ms=_SETTINGS.request_delay_ms,
        )
    return _SETTINGS, _ROTATOR, _CLIENT


def reset_runtime_cache() -> None:
    """Reset cached singletons (used by unit tests)."""
    global _SETTINGS, _ROTATOR, _CLIENT
    _SETTINGS = None
    _ROTATOR = None
    _CLIENT = None


def _json_response(status_code: int, body: dict[str, Any]) -> dict[str, Any]:
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json",
            "Cache-Control": "no-store",
        },
        "body": json.dumps(body, ensure_ascii=False),
    }


def _extract_method_and_path(event: dict[str, Any]) -> tuple[str, str]:
    # API Gateway HTTP API (v2)
    http_ctx = event.get("requestContext", {}).get("http")
    if isinstance(http_ctx, dict):
        method = str(http_ctx.get("method", "GET")).upper()
        path = str(event.get("rawPath") or "/")
        return method, path

    # API Gateway REST API (v1)
    method = str(event.get("httpMethod", "GET")).upper()
    path = str(event.get("resource") or event.get("path") or "/")
    return method, path


def _normalize_path(path: str, event: dict[str, Any]) -> str:
    stage = event.get("requestContext", {}).get("stage")
    if stage and stage != "$default" and path.startswith(f"/{stage}/"):
        path = path[len(stage) + 1 :]
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")
    return path


def _handle_health(settings: Settings, rotator: ProxyRotator) -> dict[str, Any]:
    last_error: Exception | None = None
    for proxy_url in rotator.next_proxies(max_attempts=2):
        try:
            egress_ip = fetch_egress_ip(
                proxy_url=proxy_url,
                ip_echo_url=settings.ip_echo_url,
                timeout=settings.request_timeout_sec,
            )
            return _json_response(200, {"status": "ok", "egress_ip": egress_ip})
        except ProxyError as exc:
            last_error = exc
            logger.warning("Health check proxy attempt failed: %s", exc)

    return _json_response(
        502,
        {"status": "error", "error": f"Failed to verify proxy egress IP: {last_error}"},
    )


def _handle_search(
    query_params: dict[str, Any],
    settings: Settings,
    rotator: ProxyRotator,
    client: TMviewClient,
) -> dict[str, Any]:
    query = str(query_params.get("q") or "").strip()
    if not query:
        return _json_response(400, {"error": "Missing required query parameter 'q'."})

    raw_page = query_params.get("page", "1")
    try:
        page = int(str(raw_page).strip() or "1")
    except ValueError:
        return _json_response(400, {"error": "Query parameter 'page' must be an integer >= 1."})
    if page < 1:
        return _json_response(400, {"error": "Query parameter 'page' must be >= 1."})

    last_error: Exception | None = None
    for proxy_url in rotator.next_proxies(max_attempts=2):
        try:
            total_results, results = client.search(query=query, page=page, proxy_url=proxy_url)
            egress_ip = fetch_egress_ip(
                proxy_url=proxy_url,
                ip_echo_url=settings.ip_echo_url,
                timeout=settings.request_timeout_sec,
            )
            fetched_live_at = (
                datetime.now(timezone.utc)
                .isoformat(timespec="seconds")
                .replace("+00:00", "Z")
            )
            return _json_response(
                200,
                {
                    "query": query,
                    "page": page,
                    "total_results": total_results,
                    "count": len(results),
                    "results": results,
                    "egress_ip": egress_ip,
                    "fetched_live_at": fetched_live_at,
                },
            )
        except (TMviewError, ProxyError) as exc:
            last_error = exc
            logger.warning("Search proxy attempt failed: %s", exc)

    return _json_response(
        502,
        {"error": f"Upstream TMview request failed via proxy: {last_error}"},
    )


def lambda_handler(event: dict[str, Any], context: Any = None) -> dict[str, Any]:
    """AWS Lambda entry point for GET /health and GET /search."""
    method, raw_path = _extract_method_and_path(event or {})
    path = _normalize_path(raw_path, event or {})

    if method != "GET" or path not in {"/health", "/search"}:
        return _json_response(404, {"error": "Not found"})

    try:
        settings, rotator, client = _get_runtime()
    except ProxyConfigurationError as exc:
        return _json_response(503, {"error": str(exc)})

    query_params = (event or {}).get("queryStringParameters") or {}

    if path == "/health":
        return _handle_health(settings, rotator)
    return _handle_search(query_params, settings, rotator, client)
