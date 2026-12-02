from unittest.mock import MagicMock, patch

import pytest

from app.tmview import TMviewClient, TMviewRejectedError, map_tmview_response


def test_map_tmview_response_exact_fields() -> None:
    raw_payload = {
        "page": 1,
        "totalPages": 533,
        "totalResults": 15989,
        "tradeMarks": [
            {
                "ST13": "CR500002002000163",
                "tmName": "NIKE",
                "tmOffice": "CR",
                "tmOfficeURL": "https://www.tmdn.org/tmdsview-cdc/trademark/data/CR500002002000163",
                "applicationNumber": "2002-000163",
                "tradeMarkStatus": "Registered",
                "niceClass": [25, 35],
                "applicantName": ["NIKE INNOVATE C.V."],
                "applicationDate": "2002-01-10T12:00:00.000Z",
            }
        ],
    }

    total_results, results = map_tmview_response(raw_payload)
    assert total_results == 15989
    assert results == [
        {
            "name": "NIKE",
            "office": "CR",
            "status": "Registered",
            "application_number": "2002-000163",
            "nice_classes": [25, 35],
            "applicant": "NIKE INNOVATE C.V.",
            "application_date": "2002-01-10",
            "st13": "CR500002002000163",
            "source_url": "https://www.tmdn.org/tmdsview-cdc/trademark/data/CR500002002000163",
        }
    ]


def test_tmview_client_primes_cookies_and_sends_pagination() -> None:
    landing_resp = MagicMock(status_code=200, text="<html></html>")
    search_resp = MagicMock(status_code=200, text="{}")
    search_resp.json.return_value = {
        "totalResults": 100,
        "tradeMarks": [
            {
                "ST13": "EM0001",
                "tmName": "NIKE",
                "tmOffice": "EM",
                "tradeMarkStatus": "Registered",
                "applicationNumber": "0001",
                "niceClass": [25],
                "applicantName": ["NIKE, Inc."],
                "applicationDate": "2020-05-01T12:00:00.000Z",
            }
        ],
    }

    mock_session = MagicMock()
    mock_session.cookies = {"XSRF-TOKEN": "xsrf-123"}
    mock_session.get.return_value = landing_resp
    mock_session.post.return_value = search_resp

    with patch("app.tmview.requests.Session", return_value=mock_session):
        client = TMviewClient(request_delay_ms=0)
        total, results = client.search("nike", page=2, proxy_url="http://u:p@1.2.3.4:8080")

    assert total == 100
    assert len(results) == 1
    assert results[0]["source_url"] == "https://www.tmdn.org/tmdsview-cdc/trademark/data/EM0001"

    mock_session.get.assert_called_once()
    post_kwargs = mock_session.post.call_args.kwargs
    assert post_kwargs["json"] == {
        "page": "2",
        "pageSize": "30",
        "criteria": "C",
        "basicSearch": "nike",
    }
    assert post_kwargs["headers"]["X-XSRF-Token"] == "xsrf-123"
    assert post_kwargs["proxies"] == {
        "http": "http://u:p@1.2.3.4:8080",
        "https": "http://u:p@1.2.3.4:8080",
    }


def test_tmview_client_detects_waf_request_rejected_html() -> None:
    landing_resp = MagicMock(status_code=200, text="<html></html>")
    rejected_resp = MagicMock(
        status_code=200,
        text="<html><head><title>Request Rejected</title></head><body>The requested URL was rejected.</body></html>",
    )

    mock_session = MagicMock()
    mock_session.cookies = {}
    mock_session.get.return_value = landing_resp
    mock_session.post.return_value = rejected_resp

    with patch("app.tmview.requests.Session", return_value=mock_session):
        client = TMviewClient(request_delay_ms=0)
        with pytest.raises(TMviewRejectedError):
            client.search("nike", page=1, proxy_url="http://u:p@1.2.3.4:8080")
