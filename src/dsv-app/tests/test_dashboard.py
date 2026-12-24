import json
import re
from pathlib import Path

from style_css import STYLE_CSS


def test_dashboard_returns_200(client):
    resp = client.get("/dashboard")
    assert resp.status_code == 200


def test_dashboard_contains_iframe(client):
    resp = client.get("/dashboard")
    assert b"<iframe" in resp.data
    assert b"/analytics/d/dinesafe" in resp.data
    assert b"kiosk" in resp.data


def test_dashboard_has_home_link(client):
    resp = client.get("/dashboard")
    assert b'href="/"' in resp.data
    assert b'href="/info"' in resp.data


# The Grafana dashboard can't read CSS variables, so its status colours are
# hard-coded copies of the --dinesafe-* tokens in style.css. Keep them in sync.
_APP_DIR = Path(__file__).resolve().parent.parent
_DASHBOARD_JSON = _APP_DIR.parent / "dsv-analytics" / "provisioning" / "dashboards" / "dinesafe.json"
_STATUS_TOKENS = {"Pass": "green", "Conditional Pass": "yellow", "Closed": "red"}
# Matches the .sev-* classes in style.css.
_SEVERITY_TOKENS = {"Crucial": "red", "Significant": "yellow", "Minor": "green"}


def _css_status_colours():
    tokens = dict(re.findall(r"--dinesafe-(\w+):\s*(#[0-9A-Fa-f]{6})", STYLE_CSS.read_text()))
    return {key: tokens[name].upper() for key, name in {**_STATUS_TOKENS, **_SEVERITY_TOKENS}.items()}


def _panel_status(title):
    # "<status> - <severity> Infractions" panels are coloured by severity.
    severity = re.search(r" - (\w+) Infractions$", title)
    if severity:
        return severity[1]
    # Longest prefix first so "Conditional Pass ..." isn't matched as "Pass".
    for status in sorted(_STATUS_TOKENS, key=len, reverse=True):
        if title.startswith(status):
            return status
    return None


def _all_panels(dashboard):
    # Top-level panels plus the ones nested inside collapsed rows.
    for panel in dashboard["panels"]:
        yield panel
        yield from panel.get("panels", [])


def test_dashboard_status_colours_match_css():
    expected = _css_status_colours()
    dashboard = json.loads(_DASHBOARD_JSON.read_text())
    checked = 0
    for panel in _all_panels(dashboard):
        defaults = panel.get("fieldConfig", {}).get("defaults", {})
        status = _panel_status(panel.get("title", ""))
        if status and panel["type"] != "row":
            colours = []
            if defaults.get("color", {}).get("mode") == "fixed":
                colours.append(defaults["color"]["fixedColor"])
            if panel["type"] == "stat" and "thresholds" in defaults:
                colours.append(defaults["thresholds"]["steps"][0]["color"])
            assert colours, f"panel {panel['title']!r} has no status colour"
            for colour in colours:
                assert colour.upper() == expected[status], f"panel {panel['title']!r}"
                checked += 1
        for override in panel.get("fieldConfig", {}).get("overrides", []):
            # "Pass %" fields share the "Pass" colour.
            status = str(override["matcher"].get("options")).removesuffix(" %")
            if status in expected:
                for prop in override["properties"]:
                    if prop["id"] == "color":
                        assert prop["value"]["fixedColor"].upper() == expected[status], \
                            f"panel {panel['title']!r} override {status!r}"
                        checked += 1
    # Guards against the walk silently matching nothing after a dashboard rework.
    assert checked >= 12


# ---------------------------------------------------------------------------
# Template variables and repeats: one query per panel type
# ---------------------------------------------------------------------------

def _dashboard():
    return json.loads(_DASHBOARD_JSON.read_text())


def _variable_values(dashboard):
    # {variable name: [option values]}, without the "All" option.
    return {
        var["name"]: [o["value"] for o in var["options"] if o["value"] != "$__all"]
        for var in dashboard["templating"]["list"]
    }


def _panel_by_title(dashboard, title):
    matches = [p for p in _all_panels(dashboard) if p.get("title") == title]
    assert len(matches) == 1, f"expected one panel titled {title!r}, found {len(matches)}"
    return matches[0]


def test_dashboard_has_hidden_status_and_severity_variables():
    variables = {v["name"]: v for v in _dashboard()["templating"]["list"]}
    assert set(variables) == {"status", "severity"}
    for var in variables.values():
        assert var["type"] == "custom"
        assert var["hide"] == 2
        assert var["multi"] is True
        assert var["includeAll"] is True
        assert var["current"]["value"] == ["$__all"]
    options = [(o["text"], o["value"]) for o in variables["status"]["options"] if o["value"] != "$__all"]
    assert options == [("Closed", "Closed"), ("Conditional Pass", "Conditional Pass"), ("Pass", "Pass")]
    options = [(o["text"], o["value"]) for o in variables["severity"]["options"] if o["value"] != "$__all"]
    assert options == [("Crucial", "C - Crucial"), ("Significant", "S - Significant"), ("Minor", "M - Minor")]


def test_dashboard_infractions_are_one_repeated_row_and_barchart():
    dashboard = _dashboard()
    ids = {p["id"] for p in _all_panels(dashboard)}
    assert ids.isdisjoint(range(20, 27))
    row = _panel_by_title(dashboard, "Inspection Status - ${status}")
    assert row["type"] == "row"
    assert row["repeat"] == "status"
    chart = _panel_by_title(dashboard, "${status} - ${severity:text} Infractions")
    assert chart["type"] == "barchart"
    assert (chart["repeat"], chart["repeatDirection"], chart["maxPerRow"]) == ("severity", "h", 3)
    [target] = chart["targets"]
    assert "establishment_status = ${status:sqlstring} AND severity = ${severity:sqlstring}" in target["rawSql"]
    # The repeated chart sits right under its row.
    panels = dashboard["panels"]
    assert panels[panels.index(row) + 1] is chart


def test_dashboard_establishment_type_is_one_repeated_barchart():
    row = _panel_by_title(_dashboard(), "Establishment Type")
    assert row["collapsed"] is True
    assert [p["type"] for p in row["panels"]] == ["text", "barchart"]
    chart = row["panels"][1]
    assert chart["title"] == "${status} by Establishment Type"
    assert (chart["repeat"], chart["repeatDirection"], chart["maxPerRow"]) == ("status", "h", 3)
    [target] = chart["targets"]
    assert "establishment_status = ${status:sqlstring}" in target["rawSql"]


def test_dashboard_status_stats_are_one_panel():
    dashboard = _dashboard()
    stats = [p for p in _all_panels(dashboard) if p["type"] == "stat" and p["title"] != "Total Inspections"]
    assert len(stats) == 1
    stat = stats[0]
    assert stat["gridPos"] == {"h": 4, "w": 18, "x": 6, "y": 1}
    assert stat["options"]["textMode"] == "value_and_name"
    [target] = stat["targets"]
    names = ["Pass", "Pass %", "Conditional Pass", "Conditional Pass %", "Closed", "Closed %"]
    aliases = re.findall(r'AS "([^"]+)"', target["rawSql"])
    assert aliases == names
    overrides = {o["matcher"]["options"]: o for o in stat["fieldConfig"]["overrides"]}
    for name in names:
        assert overrides[name]["matcher"]["id"] == "byName"
        props = {p["id"]: p["value"] for p in overrides[name]["properties"]}
        if name.endswith("%"):
            assert (props["unit"], props["decimals"]) == ("percentunit", 1)
        else:
            assert (props["unit"], props["decimals"]) == ("locale", 0)


def test_dashboard_queries_take_values_from_variables():
    dashboard = _dashboard()
    stat = next(p for p in _all_panels(dashboard) if p["type"] == "stat" and p["title"] != "Total Inspections")
    for panel in _all_panels(dashboard):
        for target in panel.get("targets", []):
            sql = target["rawSql"]
            for severity in ("'C - Crucial'", "'S - Significant'", "'M - Minor'"):
                assert severity not in sql, f"panel {panel['title']!r}"
            if panel is not stat:
                for status in ("'Pass'", "'Conditional Pass'", "'Closed'"):
                    assert status not in sql, f"panel {panel['title']!r}"
            # Quote variables with :sqlstring only, never '${var}'.
            assert not re.search(r"'\$\{?\w+", sql), f"panel {panel['title']!r}"


def test_dashboard_queries_name_the_schema():
    # So a session's search_path or a temporary table can't change what they read.
    for panel in _all_panels(_dashboard()):
        for target in panel.get("targets", []):
            assert re.findall(r"FROM\s+(\w\S*)", target["rawSql"])[0] == "public.inspections", panel["title"]


def test_dashboard_queries_per_load():
    # Each panel with targets runs once per option of every variable it, or
    # the row it sits in, repeats on. Panels inside collapsed rows count too.
    dashboard = _dashboard()
    values = _variable_values(dashboard)
    total = 0
    row_repeat = None
    for panel in dashboard["panels"]:
        if panel["type"] == "row":
            row_repeat = panel.get("repeat")
            for nested in panel.get("panels", []):
                if nested.get("targets"):
                    total += len(values.get(nested.get("repeat"), [None])) * len(values.get(row_repeat, [None]))
        elif panel.get("targets"):
            total += len(values.get(panel.get("repeat"), [None])) * len(values.get(row_repeat, [None]))
    assert total <= 20
    assert total == 16


def test_dashboard_repeated_barcharts_colour_each_option():
    dashboard = _dashboard()
    values = _variable_values(dashboard)
    expected = _css_status_colours()
    severity_text = {"C - Crucial": "Crucial", "S - Significant": "Significant", "M - Minor": "Minor"}
    for panel in _all_panels(dashboard):
        if panel["type"] != "barchart" or "repeat" not in panel:
            continue
        variable = panel["repeat"]
        alias = '"${severity:text}"' if variable == "severity" else '"${status}"'
        assert f"AS {alias}" in panel["targets"][0]["rawSql"], f"panel {panel['title']!r}"
        overrides = {o["matcher"]["options"]: o for o in panel["fieldConfig"]["overrides"]}
        for value in values[variable]:
            name = severity_text.get(value, value)
            props = {p["id"]: p["value"] for p in overrides[name]["properties"]}
            assert props["color"]["fixedColor"].upper() == expected[name]
            assert props["displayName"] == "Inspections"
