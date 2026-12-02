"""Live TMview client with session cookie priming and strict response mapping."""

from __future__ import annotations

import time
from typing import Any

import requests

from app.proxy import build_requests_proxies

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


class TMviewError(RuntimeError):
    """Base error raised when TMview upstream calls fail."""


class TMviewRejectedError(TMviewError):
    """Raised when TMview WAF / F5 BIG-IP ASM rejects the request."""


def _format_application_date(raw_value: Any) -> str:
    if not raw_value:
        return ""
    value = str(raw_value).strip()
    if "T" in value and len(value) >= 10:
        return value[:10]
    return value


def _format_nice_classes(raw_classes: Any) -> list[int]:
    if not isinstance(raw_classes, list):
        return []
    parsed: list[int] = []
    for entry in raw_classes:
        try:
            parsed.append(int(entry))
        except (TypeError, ValueError):
            continue
    return parsed


def _format_applicant(raw_applicant: Any) -> str:
    if isinstance(raw_applicant, list):
        return ", ".join(str(name).strip() for name in raw_applicant if str(name).strip())
    if raw_applicant is None:
        return ""
    return str(raw_applicant).strip()


def map_tmview_item(item: dict[str, Any]) -> dict[str, Any]:
    """Map one raw TMview tradeMarks object to the required output schema."""
    st13 = str(item.get("ST13") or "").strip()
    source_url = str(item.get("tmOfficeURL") or "").strip()
    if not source_url and st13:
        source_url = f"https://www.tmdn.org/tmdsview-cdc/trademark/data/{st13}"

    return {
        "name": str(item.get("tmName") or "").strip(),
        "office": str(item.get("tmOffice") or "").strip(),
        "status": str(item.get("tradeMarkStatus") or "").strip(),
        "application_number": str(item.get("applicationNumber") or "").strip(),
        "nice_classes": _format_nice_classes(item.get("niceClass")),
        "applicant": _format_applicant(item.get("applicantName")),
        "application_date": _format_application_date(item.get("applicationDate")),
        "st13": st13,
        "source_url": source_url,
    }


def map_tmview_response(payload: dict[str, Any]) -> tuple[int, list[dict[str, Any]]]:
    """Extract (total_results, mapped_results) from TMview's JSON response."""
    raw_items = payload.get("tradeMarks")
    if not isinstance(raw_items, list):
        raise TMviewError("Unexpected TMview response: missing 'tradeMarks' list.")

    total_raw = payload.get("totalResults", len(raw_items))
    try:
        total_results = int(total_raw)
    except (TypeError, ValueError):
        total_results = len(raw_items)

    results = [map_tmview_item(item) for item in raw_items if isinstance(item, dict)]
    return total_results, results


class TMviewClient:
    """HTTP client for live TMview search queries routed through a given proxy."""

    def __init__(
        self,
        base_url: str = "https://www.tmdn.org/tmview",
        page_size: int = 30,
        timeout_sec: float = 20.0,
        request_delay_ms: int = 300,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.page_size = page_size
        self.timeout_sec = timeout_sec
        self.request_delay_ms = request_delay_ms

    def search(self, query: str, page: int, proxy_url: str) -> tuple[int, list[dict[str, Any]]]:
        """Prime session cookies on /tmview/ then POST to /api/search/results."""
        session = requests.Session()
        session.trust_env = False
        proxies = build_requests_proxies(proxy_url)

        base_headers = {
            "User-Agent": DEFAULT_USER_AGENT,
            "Accept-Language": "en-US,en;q=0.9",
        }

        try:
            # Step 1: Prime session cookies (traefik_persistence + F5 BIG-IP ASM TS* cookies)
            landing_resp = session.get(
                f"{self.base_url}/",
                headers={
                    **base_headers,
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                },
                proxies=proxies,
                timeout=self.timeout_sec,
            )
            if "Request Rejected" in landing_resp.text:
                raise TMviewRejectedError("TMview landing page rejected by WAF.")
            landing_resp.raise_for_status()

            if self.request_delay_ms > 0:
                time.sleep(self.request_delay_ms / 1000.0)

            # Step 2: Call internal JSON search endpoint
            search_headers = {
                **base_headers,
                "Accept": "application/json",
                "Content-Type": "application/json; charset=utf-8",
                "Origin": "https://www.tmdn.org",
                "Referer": f"{self.base_url}/",
            }
            xsrf_token = session.cookies.get("XSRF-TOKEN")
            if xsrf_token:
                search_headers["X-XSRF-Token"] = xsrf_token

            search_body = {
                "page": str(page),
                "pageSize": str(self.page_size),
                "criteria": "C",
                "basicSearch": query,
            }
            api_resp = session.post(
                f"{self.base_url}/api/search/results?translate=true",
                headers=search_headers,
                json=search_body,
                proxies=proxies,
                timeout=self.timeout_sec,
            )
            if "Request Rejected" in api_resp.text:
                raise TMviewRejectedError(
                    "TMview search endpoint rejected request (missing cookies or blocked IP)."
                )
            api_resp.raise_for_status()

            try:
                data = api_resp.json()
            except ValueError as exc:
                raise TMviewError("TMview returned non-JSON response.") from exc

            return map_tmview_response(data)
        except requests.RequestException as exc:
            raise TMviewError(f"TMview upstream request failed: {exc}") from exc
        finally:
            session.close()
