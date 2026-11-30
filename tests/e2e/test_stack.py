"""The whole stack answers through nginx: health checks, and the security
headers on the Flask pages (src/dsv-nginx/nginx.conf)."""
import pytest

SECURITY_HEADERS = {
    "content-security-policy": "default-src 'self'",
    "strict-transport-security": "max-age=",
    "x-content-type-options": "nosniff",
    "x-frame-options": "SAMEORIGIN",
    "referrer-policy": "strict-origin-when-cross-origin",
    "cross-origin-resource-policy": "same-origin",
}


@pytest.mark.parametrize("path", ["/healthz", "/readyz"])
def test_health_check_passes(page, path):
    response = page.request.get(path)
    assert response.status == 200
    assert response.text() == "ok"


@pytest.mark.parametrize("path", ["/", "/inspections", "/info", "/search?q=pizza"])
def test_page_sends_security_headers(page, path):
    headers = page.goto(path).headers
    for name, expected in SECURITY_HEADERS.items():
        assert expected in headers.get(name, ""), f"{name} missing or wrong on {path}"
