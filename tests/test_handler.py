import json
from unittest.mock import patch

import pytest

from app.handler import lambda_handler, reset_runtime_cache


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    reset_runtime_cache()
    monkeypatch.delenv("PROXY_SECRET_ARN", raising=False)
    monkeypatch.delenv("PROXY_URL", raising=False)
    monkeypatch.setenv(
        "PROXY_URLS",
        "http://u1:p1@10.0.0.1:8080,http://u2:p2@10.0.0.2:8080",
    )
    monkeypatch.setenv("REQUEST_DELAY_MS", "0")
    yield
    reset_runtime_cache()


def test_health_endpoint_returns_exact_shape() -> None:
    event = {
        "requestContext": {"http": {"method": "GET"}},
        "rawPath": "/health",
        "queryStringParameters": None,
    }
    with patch("app.handler.fetch_egress_ip", return_value="203.0.113.42") as mock_ip:
        resp = lambda_handler(event)

    assert resp["statusCode"] == 200
    body = json.loads(resp["body"])
    assert body == {"status": "ok", "egress_ip": "203.0.113.42"}
    mock_ip.assert_called_once()


def test_search_endpoint_defaults_page_to_1_and_matches_schema() -> None:
    event = {
        "requestContext": {"http": {"method": "GET"}},
        "rawPath": "/search",
        "queryStringParameters": {"q": "nike"},
    }
    sample_row = {
        "name": "NIKE",
        "office": "CR",
        "status": "Registered",
        "application_number": "2002-000163",
        "nice_classes": [9],
        "applicant": "NIKE INNOVATE C.V.",
        "application_date": "2002-01-10",
        "st13": "CR500002002000163",
        "source_url": "https://www.tmdn.org/tmdsview-cdc/trademark/data/CR500002002000163",
    }

    with (
        patch("app.tmview.TMviewClient.search", return_value=(15989, [sample_row])) as mock_search,
        patch("app.handler.fetch_egress_ip", return_value="198.51.100.7") as mock_ip,
    ):
        resp = lambda_handler(event)

    assert resp["statusCode"] == 200
    body = json.loads(resp["body"])
    assert set(body.keys()) == {
        "query",
        "page",
        "total_results",
        "count",
        "results",
        "egress_ip",
        "fetched_live_at",
    }
    assert body["query"] == "nike"
    assert body["page"] == 1
    assert body["total_results"] == 15989
    assert body["count"] == 1
    assert body["results"] == [sample_row]
    assert body["egress_ip"] == "198.51.100.7"
    assert body["fetched_live_at"].endswith("Z")

    # Verify both TMview search and IP echo used the exact same selected proxy URL
    assert mock_search.call_args.kwargs["proxy_url"] == mock_ip.call_args.kwargs["proxy_url"]


def test_search_requires_q_and_valid_page() -> None:
    missing_q = {
        "requestContext": {"http": {"method": "GET"}},
        "rawPath": "/search",
        "queryStringParameters": {},
    }
    assert lambda_handler(missing_q)["statusCode"] == 400

    bad_page = {
        "requestContext": {"http": {"method": "GET"}},
        "rawPath": "/search",
        "queryStringParameters": {"q": "nike", "page": "0"},
    }
    assert lambda_handler(bad_page)["statusCode"] == 400


def test_missing_proxy_configuration_returns_503(monkeypatch) -> None:
    monkeypatch.delenv("PROXY_URLS", raising=False)
    reset_runtime_cache()
    event = {
        "requestContext": {"http": {"method": "GET"}},
        "rawPath": "/health",
    }
    resp = lambda_handler(event)
    assert resp["statusCode"] == 503
