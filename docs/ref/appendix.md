# Colors

The colors for inspection results. They come from Toronto Public Health's DineSafe signs, sampled from the images in `src/dsv-app/static/imgs/`.

| Token | Hex | Result | Severity |
| --- | --- | --- | --- |
| `--dinesafe-green` | `#00875F` | Pass | Minor |
| `--dinesafe-yellow` | `#FBEF45` | Conditional Pass | Significant |
| `--dinesafe-red` | `#F04B45` | Closed | Crucial |

They're defined in two places, because Grafana can't read CSS:

- `src/dsv-app/static/style.css`, in `:root`
- `src/dsv-analytics/provisioning/dashboards/dinesafe.json`

If you change one, change both. A test in `src/dsv-app/tests/test_dashboard.py` fails when they differ.
