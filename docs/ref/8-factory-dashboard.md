# Software factory dashboard

A read-only web page that shows each factory job moving through the loop.
It reads `factory/board.json` and `factory/backlog.md`, and refreshes itself.

## Start it

```
cd factory && python3 -m http.server 8765 -b 127.0.0.1
```

- Open http://127.0.0.1:8765/dashboard.html
- Stop it with Ctrl+C.

## Notes

- **Why a server:** browsers block a page opened from disk (`file://`) from reading `board.json`.
- **Local only:** `-b 127.0.0.1` keeps it off the network. Don't change it.
- **Empty board:** `board.json` is gitignored and written only by `/factory`. No jobs run yet means nothing to show.
- **Port in use:** pick another port and use it in the URL.
