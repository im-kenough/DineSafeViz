# Inspections dashboard

The Grafana dashboard at `/dashboard`. It shows statistics about the inspections, not the health of the site.

| | |
| --- | --- |
| Source | `src/dsv-analytics/provisioning/dashboards/dinesafe.json` |
| Address | `/analytics/d/dinesafe/dinesafe-inspections?kiosk`, in a frame on `/dashboard` |
| Data source | `src/dsv-analytics/provisioning/datasources/datasource.yml` |
| Default range | Last 90 days. It doesn't refresh by itself |
| Visitors see it as | An anonymous viewer |

## Panels

| Row | Shows | Queries |
| --- | --- | --- |
| Inspection Overview | Total, results, inspections over time and by day of week | 4 |
| Establishment Type | One chart per result: closed, conditional pass, pass | 3 |
| Inspection Status, one row per result | The most common infractions, one chart per severity | 9 |

Grafana loads the lower rows only when you scroll to them.

## Good to know

- **Establishment types end on November 9, 2023.** Only historical rows have a type, so those charts are empty in the default range. The note on the dashboard says December 31, 2023, which is wrong.
- **Categories mix two sources.** Historical rows have no category, so the charts use the infraction text for them.
- **Time limits.** Queries stop after 10 seconds. See [Extra care for `dinesafe_grafana`](3-3-database.md#extra-care-for-dinesafe_grafana).
- **Shared connections.** All visitors share 5 database connections.

## Change the dashboard

Changes you make in Grafana are lost on the next restart. To keep one, export the dashboard as JSON and commit it to `dinesafe.json`.

If you change a status color, also change it in the CSS. See [Colors](appendix.md).
