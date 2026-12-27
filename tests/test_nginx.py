"""nginx.conf and the VM snippet in the real nginx image.

The upstreams point at 127.0.0.1, where nothing listens, so a proxied
request returns 502. A 404 means nginx itself blocked the path.
"""
import http.client
import re
import time
import urllib.error
import urllib.request
import uuid
from contextlib import contextmanager

import pytest

from helpers import ROOT, compose_image, docker

IMAGE = compose_image("nginx")
# --mount fails on a missing source; -v would create a root-owned dir.
CONF = ["--mount", f"type=bind,src={ROOT}/src/dsv-nginx/nginx.conf,dst=/etc/nginx/nginx.conf,readonly"]
SNIPPETS = ["--mount", f"type=bind,src={ROOT}/src/dsv-nginx/snippets,dst=/etc/nginx/snippets,readonly"]
HOSTS = ["--add-host", "dsv-app:127.0.0.1", "--add-host", "dsv-analytics:127.0.0.1"]


@contextmanager
def running_nginx(*mounts):
    """A started nginx container as (name, URL), removed on exit. nginx exits on a
    config it can't read, so this fails with its error if the config is broken."""
    name = f"dsv-nginxtest-{uuid.uuid4().hex[:8]}"
    docker("run", "-d", "--name", name, "-p", "127.0.0.1::80", *HOSTS, *CONF, *mounts, IMAGE)
    try:
        ports = docker("port", name, "80/tcp", check=False).stdout.splitlines()
        assert ports, docker("logs", name).stderr
        url = f"http://127.0.0.1:{ports[0].rsplit(':', 1)[1]}"
        try:
            get(url + "/")
        except TimeoutError:
            pytest.fail(f"nginx didn't answer: {docker('logs', name).stderr}")
        yield name, url
    finally:
        docker("rm", "-f", name, check=False)


def get(url, headers=None):
    request = urllib.request.Request(url, headers=headers or {})
    for _ in range(200):
        try:
            with urllib.request.urlopen(request, timeout=3) as response:
                return response.status, response.headers
        except urllib.error.HTTPError as error:
            return error.code, error.headers
        except (urllib.error.URLError, ConnectionError):
            time.sleep(0.05)
    raise TimeoutError(url)


def proxy_headers(text):
    return re.findall(r"^\s*proxy_set_header\s+(.+?);", text, re.M)


def location_block(conf, header):
    """Body of the location whose opening line is `header`, e.g. "location / {"."""
    return re.search(rf"^\s*{re.escape(header)}\n(.*?)^\s*}}", conf, re.M | re.S)[1]


@pytest.fixture(scope="module")
def vm_nginx():
    with running_nginx(*SNIPPETS) as nginx:
        yield nginx


@pytest.fixture(scope="module")
def local_nginx():
    with running_nginx() as nginx:
        yield nginx


# Grafana 13.4.0 also signs in on a POST to /analytics/login/ (checked
# against the real image), so the block must cover more than the exact path.
@pytest.mark.parametrize("path", ["/analytics/login", "/analytics/login/", "/analytics/login/x"])
def test_vm_hides_grafana_login(vm_nginx, path):
    _, url = vm_nginx
    assert get(url + path)[0] == 404


def test_vm_still_proxies_the_rest_of_analytics(vm_nginx):
    _, url = vm_nginx
    assert get(url + "/analytics/")[0] == 502


def test_vm_blocks_basic_auth_to_grafana(vm_nginx):
    _, url = vm_nginx
    assert get(url + "/analytics/api/health", {"Authorization": "Basic YWRtaW46YWRtaW4="})[0] == 404


def test_local_allows_authorization_header(local_nginx):
    _, url = local_nginx
    assert get(url + "/analytics/api/health", {"Authorization": "Basic YWRtaW46YWRtaW4="})[0] == 502


def test_local_keeps_grafana_login(local_nginx):
    _, url = local_nginx
    assert get(url + "/analytics/login")[0] == 502


# Flask serves the app's .js files as text/javascript. A snippet stands in for
# the app, which isn't running here.
def test_javascript_is_compressed(tmp_path):
    body = "var filler = 1;" * 20
    (tmp_path / "js.conf").write_text(
        f'location = /test.js {{ default_type text/javascript; return 200 "{body}"; }}\n')
    tmp_path.chmod(0o755)
    mount = f"type=bind,src={tmp_path},dst=/etc/nginx/snippets,readonly"
    with running_nginx("--mount", mount) as (_, url):
        _, headers = get(url + "/test.js", {"Accept-Encoding": "gzip"})
    assert headers["Content-Encoding"] == "gzip"


def test_server_header_has_no_version(local_nginx):
    _, url = local_nginx
    _, headers = get(url + "/")
    assert headers["Server"] == "nginx"


def test_access_log_records_cloudflare_visitor_ip(local_nginx):
    name, url = local_nginx
    get(url + "/", headers={"CF-Connecting-IP": "203.0.113.7"})
    # The log line can arrive a moment after the response.
    deadline = time.monotonic() + 10
    while "cf=203.0.113.7" not in docker("logs", name).stdout:
        assert time.monotonic() < deadline, "the visitor's IP never showed up in the access log"
        time.sleep(0.05)


# /search is rate-limited per visitor (#348). The fixtures are module-scoped,
# so each test uses its own CF-Connecting-IP to get a fresh bucket.
def burst(url, headers=None, count=30, path="/search?q=que"):
    return [get(url + path, headers=headers)[0] for _ in range(count)]


def test_search_burst_is_rate_limited(local_nginx):
    _, url = local_nginx
    statuses = burst(url, {"CF-Connecting-IP": "203.0.113.10"})
    assert statuses[0] == 502
    assert set(statuses) <= {502, 429}
    assert 429 in statuses


def test_search_limit_leaves_other_routes_alone(local_nginx):
    _, url = local_nginx
    headers = {"CF-Connecting-IP": "203.0.113.11"}
    assert 429 in burst(url, headers)
    assert get(url + "/", headers=headers)[0] == 502
    assert get(url + "/establishment/x", headers=headers)[0] == 502


def test_search_limit_is_per_client(local_nginx):
    _, url = local_nginx
    assert 429 in burst(url, {"CF-Connecting-IP": "203.0.113.12"})
    assert get(url + "/search?q=que", headers={"CF-Connecting-IP": "198.51.100.12"})[0] == 502


def test_search_limit_falls_back_to_remote_addr(local_nginx):
    _, url = local_nginx
    assert 429 in burst(url)


# An IPv6 visitor owns a whole /64 network (the first four groups), so every
# address in it shares one budget. "::" stands for the groups that are zero.
@pytest.mark.parametrize("first, second", [
    ("2001:db8:1:2::1", "2001:db8:1:2:aaaa::3"),
    ("2001:db8:5::b:c:d", "2001:db8:5:0:1:2:3:4"),
    ("2001:db8::a:b:c:d", "2001:db8::1:b:c:d"),
    ("2001:db8:0:1::1", "2001:db8:0:1:2:3:4:5"),
    ("2001::a:b:c:d", "2001:0:0:0:1::"),
])
def test_ipv6_visitors_share_a_budget_per_network(local_nginx, first, second):
    _, url = local_nginx
    assert 429 in burst(url, {"CF-Connecting-IP": first})
    assert get(url + "/search?q=que", headers={"CF-Connecting-IP": second})[0] == 429


@pytest.mark.parametrize("first, second", [
    ("2001:db8:a:1::1", "2001:db8:a:2::1"),
    ("2001:db8:b::1", "2001:db8:b:1::1"),
    ("2001:db9::1", "2001:db9:1::1"),
])
def test_ipv6_networks_have_their_own_budgets(local_nginx, first, second):
    _, url = local_nginx
    assert 429 in burst(url, {"CF-Connecting-IP": first})
    assert get(url + "/search?q=que", headers={"CF-Connecting-IP": second})[0] == 502


# /inspections pages are the largest, so a scraper reading them all is slowed
# down. A person opens a quarter with up to 3 requests: the page and 2 months.
def test_inspections_allows_quick_browsing(local_nginx):
    _, url = local_nginx
    headers = {"CF-Connecting-IP": "203.0.113.20"}
    assert set(burst(url, headers, count=20, path="/inspections?year=2024&q=1")) == {502}


# Both routes share the visitor's one budget.
@pytest.mark.parametrize("path, other_path, visitor", [
    ("/inspections?year=2024&q=1", "/inspections/month?year=2024&m=2", "203.0.113.21"),
    ("/inspections/month?year=2024&m=2", "/inspections?year=2024&q=1", "203.0.113.22"),
])
def test_inspections_flood_is_rate_limited(local_nginx, path, other_path, visitor):
    _, url = local_nginx
    headers = {"CF-Connecting-IP": visitor}
    assert 429 in burst(url, headers, count=60, path=path)
    assert get(url + other_path, headers=headers)[0] == 429


def test_inspections_limit_leaves_other_routes_alone(local_nginx):
    _, url = local_nginx
    headers = {"CF-Connecting-IP": "203.0.113.23"}
    assert 429 in burst(url, headers, count=60, path="/inspections")
    assert get(url + "/", headers=headers)[0] == 502
    assert get(url + "/search?q=que", headers=headers)[0] == 502


# Grafana panel queries are rate-limited per visitor, loose enough for one
# reload of the dashboard (about 20 queries per load).
def query_burst(url, headers, count, path="/analytics/api/ds/query"):
    return [get(url + path, headers=headers)[0] for _ in range(count)]


def test_grafana_query_allows_a_dashboard_load(local_nginx):
    _, url = local_nginx
    assert set(query_burst(url, {"CF-Connecting-IP": "203.0.113.30"}, 50)) == {502}


def test_grafana_query_flood_is_rate_limited(local_nginx):
    _, url = local_nginx
    assert 429 in query_burst(url, {"CF-Connecting-IP": "203.0.113.31"}, 160)


# Every route that runs SQL shares the visitor's one budget.
@pytest.mark.parametrize("path, visitor", [
    ("/analytics/api/ds/query/", "203.0.113.32"),
    ("/analytics/api/v1/eval", "203.0.113.33"),
])
def test_other_grafana_sql_routes_share_the_limit(local_nginx, path, visitor):
    _, url = local_nginx
    headers = {"CF-Connecting-IP": visitor}
    assert 429 in query_burst(url, headers, 160, path)
    assert get(url + "/analytics/api/ds/query", headers=headers)[0] == 429


# The longest a query can run: when nginx stops waiting, Grafana cancels it.
def test_every_grafana_location_has_a_read_timeout():
    for path in ("nginx.conf", "snippets/vm-public.conf"):
        conf = (ROOT / "src/dsv-nginx" / path).read_text()
        blocks = re.findall(r"^\s*location .*?\{\n(.*?)^\s*\}", conf, re.M | re.S)
        grafana = [block for block in blocks if "proxy_pass" in block and "http://analytics;" in block]
        assert grafana
        for block in grafana:
            assert re.search(r"proxy_read_timeout\s+30s;", block), block


# Server-level proxy_set_header is inherited only by locations that set none of
# their own. One added line would silently drop X-Real-IP (rate limit, logs).
PROXY_HEADERS = [
    "Host $http_host",
    "X-Real-IP $remote_addr",
    "X-Forwarded-For $proxy_add_x_forwarded_for",
    "X-Forwarded-Proto $scheme",
]


def test_server_sets_proxy_headers_before_any_location():
    conf = (ROOT / "src/dsv-nginx/nginx.conf").read_text()
    server = re.split(r"^\s*location ", conf.split("server {", 1)[1], maxsplit=1, flags=re.M)[0]
    assert [" ".join(h.split()) for h in proxy_headers(server)] == PROXY_HEADERS


SQL_LOCATION = "location ~ ^/analytics/api/(ds/query|v1/eval) {"


@pytest.mark.parametrize("header", [SQL_LOCATION, "location = /search {", "location /inspections {", "location / {"])
def test_locations_inherit_proxy_headers(header):
    conf = (ROOT / "src/dsv-nginx/nginx.conf").read_text()
    assert proxy_headers(location_block(conf, header)) == []


def test_analytics_repeats_proxy_headers():
    conf = (ROOT / "src/dsv-nginx/nginx.conf").read_text()
    own = [" ".join(h.split()) for h in proxy_headers(location_block(conf, "location /analytics/ {"))]
    assert [h for h in own if not h.startswith(("Upgrade", "Connection"))] == PROXY_HEADERS


# Security headers (Mozilla Observatory). Set once in server {}; a location's
# own add_header would silently drop them all, so none may have one.
SECURITY_HEADERS = {
    "Strict-Transport-Security": "max-age=300; includeSubDomains",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "SAMEORIGIN",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
}


@pytest.mark.parametrize("path", ["/", "/search?q=que", "/analytics/"])
def test_security_headers_on_every_route(local_nginx, path):
    _, url = local_nginx
    _, headers = get(url + path, headers={"CF-Connecting-IP": "203.0.113.20"})
    for name, value in SECURITY_HEADERS.items():
        assert headers.get_all(name) == [value], name


def test_vm_login_404_keeps_security_headers(vm_nginx):
    _, url = vm_nginx
    _, headers = get(url + "/analytics/login")
    assert headers["X-Frame-Options"] == "SAMEORIGIN"


def test_app_pages_get_strict_csp(local_nginx):
    _, url = local_nginx
    _, headers = get(url + "/")
    directives = dict(d.strip().split(" ", 1) for d in headers["Content-Security-Policy"].split(";"))
    # Cloudflare Web Analytics injects its beacon script from this host.
    assert directives["script-src"] == "'self' https://static.cloudflareinsights.com"
    assert directives["style-src"] == "'self'"
    assert directives["connect-src"] == "'self'"
    assert directives["frame-ancestors"] == "'self'"
    assert directives["object-src"] == "'none'"


def test_grafana_gets_no_csp(local_nginx):
    _, url = local_nginx
    _, headers = get(url + "/analytics/")
    assert headers["Content-Security-Policy"] is None


def test_no_location_sets_its_own_add_header():
    conf = (ROOT / "src/dsv-nginx/nginx.conf").read_text()
    for header in ["location /analytics/ {", SQL_LOCATION, "location = /search {", "location / {"]:
        assert "add_header" not in location_block(conf, header), header
    # A line that isn't indented is at server level, next to the other headers.
    snippet = (ROOT / "src/dsv-nginx/snippets/vm-public.conf").read_text()
    assert not re.search(r"^\s+add_header", snippet, re.M)


# Routes that no visitor's page uses. Admins reach them through the SSH tunnel to
# Grafana: password reset, metrics (which show its version), the data source and
# alert rule testers (which use the database), and the old short links.
@pytest.mark.parametrize("path", [
    "/analytics/api/datasources/uid/dinesafe-postgres/health", "/analytics/api/v1/rule/test/grafana",
    "/analytics/api/short-urls", "/analytics/api/short-urls/",
    "/analytics/api/user/password/send-reset-email", "/analytics/api/user/password/reset",
    "/analytics/metrics", "/analytics//metrics", "/analytics/%6detrics",
])
def test_vm_hides_grafana_admin_routes(vm_nginx, path):
    _, url = vm_nginx
    assert get(url + path)[0] == 404


# The public site never needs a Grafana login, so requests that carry one get a
# 404. A cache must not keep that answer for visitors without one.
@pytest.mark.parametrize("header", [{"Authorization": "x"}, {"Cookie": "a=b; grafana_session=x"}])
def test_vm_blocks_grafana_logins_and_never_caches_the_404(vm_nginx, header):
    _, url = vm_nginx
    status, headers = get(url + "/analytics/", header)
    assert (status, headers["Cache-Control"]) == (404, "no-store")
    assert headers["X-Frame-Options"] == "SAMEORIGIN"
    status, headers = get(url + "/analytics/", {"Cookie": "a=b"})
    assert (status, headers["Cache-Control"]) == (502, None)


# Visitors only read Grafana. A 502 means nginx let the request through.
def write_status(url, method, headers=None):
    data = None if method == "DELETE" else b"{}"
    request = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(request, timeout=3) as response:
            return response.status
    except urllib.error.HTTPError as error:
        return error.code


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_vm_lets_visitors_only_read_grafana_apis(vm_nginx, method):
    _, url = vm_nginx
    path = url + "/analytics/apis/any.grafana.app/v1/namespaces/default/things"
    assert get(path)[0] == 502
    assert write_status(path, method) == 403


# The dashboard page and its Share button need these two.
@pytest.mark.parametrize("path", [
    "features.grafana.app/v0alpha1/namespaces/default/ofrep/v1/evaluate/flags",
    "shorturl.grafana.app/v1beta1/namespaces/default/shorturls",
])
def test_vm_keeps_the_writes_a_visitors_page_needs(vm_nginx, path):
    _, url = vm_nginx
    get(url + "/")  # waits until nginx answers
    assert write_status(f"{url}/analytics/apis/{path}", "POST") == 502


# Each short link adds a row to Grafana's database, so a visitor can make only a few.
def test_vm_limits_short_links_per_visitor(vm_nginx):
    _, url = vm_nginx
    get(url + "/")  # waits until nginx answers
    path = url + "/analytics/apis/shorturl.grafana.app/v1beta1/namespaces/default/shorturls"
    first = {"CF-Connecting-IP": "203.0.113.40"}
    assert [write_status(path, "POST", first) for _ in range(5)] == [502] * 5
    assert 429 in [write_status(path, "POST", first) for _ in range(20)]
    assert write_status(path, "POST", {"CF-Connecting-IP": "203.0.113.41"}) == 502


def test_redirects_name_no_scheme_or_host(local_nginx):
    """Behind Cloudflare nginx only sees http, so an absolute redirect would
    send visitors from https to http."""
    _, url = local_nginx
    get(url + "/")  # waits until nginx answers
    connection = http.client.HTTPConnection(url.removeprefix("http://"), timeout=3)
    connection.request("GET", "/analytics")
    response = connection.getresponse()
    connection.close()
    assert (response.status, response.headers["Location"]) == (301, "/analytics/")
