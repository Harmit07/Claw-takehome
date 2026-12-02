import pytest

from app.proxy import (
    ProxyConfigurationError,
    ProxyRotator,
    normalize_proxy_entry,
    parse_proxy_list,
)


def test_normalize_proxy_entry_formats() -> None:
    assert (
        normalize_proxy_entry("http://user:pass@1.2.3.4:8080")
        == "http://user:pass@1.2.3.4:8080"
    )
    assert (
        normalize_proxy_entry("1.2.3.4:8080:myuser:p@ss")
        == "http://myuser:p%40ss@1.2.3.4:8080"
    )
    assert normalize_proxy_entry("1.2.3.4:8080") == "http://1.2.3.4:8080"


def test_parse_proxy_list_supports_commas_and_newlines() -> None:
    raw = "1.1.1.1:8000:u1:p1,\nhttp://u2:p2@2.2.2.2:9000\n"
    parsed = parse_proxy_list(raw)
    assert parsed == [
        "http://u1:p1@1.1.1.1:8000",
        "http://u2:p2@2.2.2.2:9000",
    ]


def test_rotator_requires_non_empty_proxies() -> None:
    with pytest.raises(ProxyConfigurationError):
        ProxyRotator([])


def test_rotator_cycles_through_all_proxies() -> None:
    proxies = ["http://p1:80", "http://p2:80", "http://p3:80"]
    rotator = ProxyRotator(proxies)
    seen = [rotator.next_proxy() for _ in range(6)]
    assert set(seen[:3]) == set(proxies)
    assert seen[:3] == seen[3:6]
