"""Application configuration loaded from environment variables or AWS Secrets Manager."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

_SECRET_CACHE: dict[str, str] = {}


def load_local_env(env_path: str | Path = ".env") -> None:
    """Populate os.environ from a local .env file without overriding existing vars."""
    path = Path(env_path)
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _fetch_secret_string(secret_id: str) -> str:
    """Fetch and cache a secret string from AWS Secrets Manager."""
    if secret_id in _SECRET_CACHE:
        return _SECRET_CACHE[secret_id]

    import boto3  # Pre-installed in AWS Lambda Python runtimes

    client = boto3.client("secretsmanager")
    response = client.get_secret_value(SecretId=secret_id)
    secret_str = response.get("SecretString", "")
    _SECRET_CACHE[secret_id] = secret_str
    return secret_str


def resolve_proxy_inputs() -> tuple[str, str]:
    """Return (proxy_urls_raw, single_proxy_url) from Secrets Manager or env vars."""
    secret_arn = os.environ.get("PROXY_SECRET_ARN", "").strip()
    if secret_arn:
        secret_str = _fetch_secret_string(secret_arn).strip()
        if secret_str.startswith("{"):
            data = json.loads(secret_str)
            return (
                str(data.get("PROXY_URLS", "")).strip(),
                str(data.get("PROXY_URL", "")).strip(),
            )
        return secret_str, ""

    return (
        os.environ.get("PROXY_URLS", "").strip(),
        os.environ.get("PROXY_URL", "").strip(),
    )


@dataclass(frozen=True)
class Settings:
    proxy_urls_raw: str
    proxy_url: str
    tmview_base_url: str = "https://www.tmdn.org/tmview"
    tmview_page_size: int = 30
    ip_echo_url: str = "https://api.ipify.org?format=json"
    request_timeout_sec: float = 20.0
    request_delay_ms: int = 300

    @classmethod
    def from_env(cls, env_path: Optional[str | Path] = ".env") -> "Settings":
        if env_path is not None:
            load_local_env(env_path)
        proxy_urls_raw, proxy_url = resolve_proxy_inputs()
        return cls(
            proxy_urls_raw=proxy_urls_raw,
            proxy_url=proxy_url,
            tmview_base_url=os.environ.get(
                "TMVIEW_BASE_URL", "https://www.tmdn.org/tmview"
            ).rstrip("/"),
            tmview_page_size=int(os.environ.get("TMVIEW_PAGE_SIZE", "30")),
            ip_echo_url=os.environ.get(
                "IP_ECHO_URL", "https://api.ipify.org?format=json"
            ).strip(),
            request_timeout_sec=float(os.environ.get("REQUEST_TIMEOUT_SEC", "20")),
            request_delay_ms=int(os.environ.get("REQUEST_DELAY_MS", "300")),
        )
