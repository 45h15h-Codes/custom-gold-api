# Surat Gold & Silver Rate API

A FastAPI service that returns live gold (22K/24K) and silver rates for Surat, Gujarat, in INR.

A background job fetches every source once a minute. Requests are answered from memory in a few milliseconds and never wait on a slow website. If a source breaks, the API switches to the next one. If all real sources fail, it serves the last known rate (marked `stale`) and then a calibrated estimate, before giving up with a 503.

## Endpoints

| Endpoint | Source order |
|---|---|
| `GET /gold` | All India Bullion (Surat) → Navkar Gold → Yahoo estimate |
| `GET /gold/ibja` | IBJA official rate (excludes GST) → Yahoo estimate |
| `GET /gold/yahoo` | Yahoo estimate only |
| `GET /silver` | All India Bullion (Surat) → Navkar Gold → Yahoo estimate |
| `GET /silver/yahoo` | Yahoo estimate only |
| `GET /health` | Status of every source (no auth) |
| `GET /` | API info (no auth) |
| `GET /docs` | Interactive docs with the exact response schemas |

### How a rate is chosen

1. **Fresh real rate** (fetched in the last 5 min), in the order above. If the top two real sources differ by more than 3%, the one closer to the spot estimate is used and `meta.warnings` explains why.
2. **Last known real rate**, up to 30 min old, with `stale: true`.
3. **Yahoo estimate**: international spot × USD/INR × a premium. The premium is recalibrated every minute from the real rate whenever both are available (about 1.19 for gold, 1.20 for silver in Dec 2026), so the estimate stays close to the market.
4. Otherwise **503**.

### Example: `GET /gold`

```json
{
  "status": "ok",
  "currency": "INR",
  "provider": "allindiabullion",
  "is_estimate": false,
  "stale": false,
  "prices": {
    "22k": { "per_gram": 11811.73, "per_10g": 118117.28, "per_tola": 137769.64, "derived": true },
    "24k": { "per_gram": 12894.9, "per_10g": 128949.0, "per_tola": 150403.53 }
  },
  "meta": {
    "source": "allindiabullion.com (Surat)",
    "accuracy": "actual Indian market rate",
    "is_estimate": false,
    "stale": false,
    "age_seconds": 2,
    "fetched_at": "2026-12-21T13:29:29.011313+00:00",
    "source_time": "2026-12-21T18:58:00+05:30",
    "updated_at": "2026-12-21T13:29:31.120178+00:00",
    "location": "Surat, Gujarat",
    "warnings": []
  }
}
```

`/silver` has the same shape, with `prices.silver` containing `per_gram`, `per_10g`, `per_tola` and `per_kg`.

Field guide:

- **`is_estimate`**: `true` means the rate was calculated from international spot, not taken from an Indian market source.
- **`stale`**: `true` means live sources are failing and this is the last known real rate. See `meta.age_seconds`.
- **`22k.derived`**: `true` means 22K = 24K × 0.916 (All India Bullion and Navkar don't publish 22K). `false` means the source's own 916 rate (IBJA).
- **`meta.source_time`**: when the source says the rate is from, if it says. **`meta.fetched_at`**: when we fetched it.
- **`meta.warnings`**: anything worth knowing, such as two sources disagreeing.
- **Basis**: All India Bullion is "999 with GST". IBJA excludes GST, so it reads ~3% lower. Navkar is the dealer bid. None of them include making charges or hallmarking.
- 1 tola = 11.6638 g.

### Errors

```json
{ "status": "error", "message": "All sources are down" }
```

| Status | Meaning |
|---|---|
| `401` | Missing or invalid API key |
| `429` | Rate limit exceeded (see the `Retry-After` header) |
| `503` | No usable rate from any source |
| `500` | Unexpected server error |

## Monitoring: `GET /health`

`/health` returns `status`, one of the values below, along with each source's last success, last error, failure count and pause time, plus the current Yahoo calibration.

| `status` | HTTP | Meaning |
|---|---|---|
| `ok` | 200 | `/gold` and `/silver` serve fresh real rates, and every source works |
| `degraded` | 200 | Still answering, but some source is failing, or a rate is stale or estimated, or sources disagree |
| `down` | 503 | `/gold` or `/silver` would return 503 |
| `starting` | 200 | First fetch hasn't finished yet |

Point an uptime monitor (e.g. UptimeRobot, free) at `/health`. A plain HTTP check alerts on `down`. A keyword monitor for `"status":"ok"` also alerts on `degraded`, which is when a scraper breaks.

A source that fails is paused for 1 min, then 2, 4, 8, up to 10 min (circuit breaker), so a dead site doesn't slow down every refresh.

## Authentication

Auth is **off** unless `API_KEYS` is set:

```bash
API_KEYS=key-one,key-two
```

Send the key as a header (or `?api_key=` where you can't set headers):

```bash
curl -H "X-API-Key: key-one" https://your-host/gold
```

`/`, `/health` and `/docs` stay public.

## Configuration

All optional environment variables:

| Variable | Default | Purpose |
|---|---|---|
| `API_KEYS` | *(empty = auth off)* | Comma-separated valid API keys |
| `RATE_LIMIT_REQUESTS` / `RATE_LIMIT_WINDOW_SECONDS` | `60` / `60` | Requests allowed per client (API key, or IP when auth is off) per window |
| `REFRESH_INTERVAL_SECONDS` | `60` | How often sources are fetched |
| `FRESH_MAX_AGE_SECONDS` | `300` | Older than this, a rate counts as stale |
| `STALE_MAX_AGE_SECONDS` | `1800` | How long a stale real rate is served before falling back to the estimate |
| `SOURCE_TIMEOUT_SECONDS` | `10` | Per-source request timeout |
| `BREAKER_BASE_SECONDS` / `BREAKER_MAX_SECONDS` | `60` / `600` | Circuit-breaker pause after a failure (doubles each time) |
| `CROSS_CHECK_TOLERANCE` | `0.03` | Max allowed difference between two real sources (3%) |
| `GOLD_MIN_PER_GRAM` / `GOLD_MAX_PER_GRAM` | `8000` / `25000` | Scraped gold values outside this range are rejected |
| `SILVER_MIN_PER_KG` / `SILVER_MAX_PER_KG` | `30000` / `500000` | Same for silver |
| `GOLD_YAHOO_PREMIUM` / `SILVER_YAHOO_PREMIUM` | `1.19` / `1.20` | Premium used only until it is calibrated |
| `CALIBRATION_MAX_AGE_SECONDS` | `604800` (7 days) | Older calibrations are discarded |

If gold moves outside ₹8,000–25,000/g, adjust `GOLD_MAX_PER_GRAM`. Otherwise real rates get rejected and `/health` shows the parsers failing.

Prices, cache and rate-limit counters are kept in memory per process. With several workers or instances, each fetches on its own and counts its own rate limits. For that setup, move them to Redis.

## Project layout

```
main.py                   entry point (uvicorn main:app)
goldapi/
  api.py                  routes, /health, app factory
  store.py                background refresh, circuit breaker, cross-check, stale fallback, calibration
  security.py             API keys, rate limit, error responses
  models.py               response schemas
  pricing.py              Quote type, unit conversion, range checks
  config.py               environment settings
  http.py                 shared HTTP sessions
  sources/                one file per source: parse() + fetch()
tests/
  fixtures/               real pages saved on 2026-12-21
  test_parsers.py  test_store.py  test_api.py
```

## Development

Requires Python 3.10+.

```bash
pip install -r requirements-dev.txt
uvicorn main:app --reload
pytest
```

### When a source's website changes

`/health` shows that source failing with a `ParseError`. To fix it:

1. Save the new page into `tests/fixtures/` (overwrite the old file).
2. Run `pytest tests/test_parsers.py`. The failing test points at the parser.
3. Fix `parse()` in `goldapi/sources/<source>.py` and update the expected numbers in the test.

To add a source, create `goldapi/sources/<name>.py` with `NAME`, `parse()` and `fetch()`, register it in `goldapi/sources/__init__.py`, and add it to a chain in `goldapi/api.py`.

## Deployment

```procfile
web: uvicorn main:app --host 0.0.0.0 --port $PORT
```

Set `API_KEYS` in the platform's environment to turn on authentication. On free tiers that sleep when idle, the first request after waking waits for one fetch cycle (a few seconds).
