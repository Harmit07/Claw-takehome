"""Proxy parsing, round-robin rotation, and proxied IP-echo verification."""

from __future__ import annotations

import random
import re
import threading
from urllib.parse import quote

import requests


class ProxyError(RuntimeError):
    """Base error for proxy configuration or egress failures."""


class ProxyConfigurationError(ProxyError):
    """Raised when no valid proxy is configured."""


class ProxyEgressError(ProxyError):
    """Raised when the IP-echo check fails through the configured proxy."""


def normalize_proxy_entry(raw: str) -> str:
    """Normalize a proxy entry into a standard URL.

    Supports:
      - http://user:pass@host:port (or https://, socks5h://)
      - host:port:user:pass (Webshare default export format)
      - host:port
    """
    entry = raw.strip()
    if not entry:
        raise ValueError("Empty proxy entry")

    if "://" in entry:
        return entry

    parts = entry.split(":")
    if len(parts) == 4:
        host, port, user, password = parts
        return f"http://{quote(user, safe='')}:{quote(password, safe='')}@{host}:{port}"
    if len(parts) == 2:
        host, port = parts
        return f"http://{host}:{port}"

    raise ValueError(f"Unrecognized proxy format: {entry!r}")


def parse_proxy_list(proxy_urls_raw: str, single_proxy_url: str = "") -> list[str]:
    """Parse comma- or newline-separated proxy entries into normalized URLs."""
    candidates: list[str] = []
    if proxy_urls_raw:
        for token in re.split(r"[\n,]+", proxy_urls_raw):
            token = token.strip()
            if token:
                candidates.append(normalize_proxy_entry(token))
    elif single_proxy_url:
        candidates.append(normalize_proxy_entry(single_proxy_url))

    return candidates


def build_requests_proxies(proxy_url: str) -> dict[str, str]:
    """Build a requests-compatible proxies mapping."""
    return {"http": proxy_url, "https": proxy_url}


class ProxyRotator:
    """Thread-safe round-robin proxy rotator with randomized cold-start offset."""

    def __init__(self, proxies: list[str]) -> None:
        if not proxies:
            raise ProxyConfigurationError(
                "No outbound proxy configured. Set PROXY_URLS, PROXY_URL, or PROXY_SECRET_ARN."
            )
        self._proxies = list(proxies)
        self._lock = threading.Lock()
        self._index = random.randrange(len(self._proxies))

    @property
    def pool_size(self) -> int:
        return len(self._proxies)

    def next_proxy(self) -> str:
        with self._lock:
            proxy = self._proxies[self._index % len(self._proxies)]
            self._index = (self._index + 1) % len(self._proxies)
            return proxy

    def next_proxies(self, max_attempts: int = 2) -> list[str]:
        """Return up to max_attempts distinct proxies in round-robin order."""
        count = min(max(1, max_attempts), len(self._proxies))
        return [self.next_proxy() for _ in range(count)]


def fetch_egress_ip(proxy_url: str, ip_echo_url: str, timeout: float = 15.0) -> str:
    """Fetch the public exit IP through the exact proxy path used for TMview."""
    session = requests.Session()
    session.trust_env = False
    try:
        resp = session.get(
            ip_echo_url,
            proxies=build_requests_proxies(proxy_url),
            timeout=timeout,
            headers={"Accept": "application/json"},
        )
        resp.raise_for_status()
        content_type = resp.headers.get("Content-Type", "")
        if "json" in content_type.lower():
            ip = str(resp.json().get("ip", "")).strip()
        else:
            ip = resp.text.strip()
        if not ip:
            raise ProxyEgressError("IP-echo service returned an empty IP.")
        return ip
    except requests.RequestException as exc:
        raise ProxyEgressError(f"IP-echo request failed via proxy: {exc}") from exc
    finally:
        session.close()
