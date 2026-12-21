"""All settings, overridable via environment variables.

Other modules read these as `config.NAME` at call time (not `from config import NAME`),
so tests can monkeypatch them.
"""

import logging
import os

log = logging.getLogger("gold-api")


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return float(raw)
    except ValueError:
        log.warning("Invalid value for %s=%r, using default %s", name, raw, default)
        return default


# --- Refresh & freshness ---
# Sources are fetched in the background every REFRESH_INTERVAL_SECONDS.
REFRESH_INTERVAL_SECONDS = _env_float("REFRESH_INTERVAL_SECONDS", 60)
# A quote older than this is "stale".
FRESH_MAX_AGE_SECONDS = _env_float("FRESH_MAX_AGE_SECONDS", 300)
# When all live sources fail, the last real rate is served (marked stale) up to this age;
# after that the Yahoo estimate is used instead.
STALE_MAX_AGE_SECONDS = _env_float("STALE_MAX_AGE_SECONDS", 1800)
# Max time one refresh waits for a source before moving on.
SOURCE_TIMEOUT_SECONDS = _env_float("SOURCE_TIMEOUT_SECONDS", 10)

# --- Circuit breaker: a failing source is paused, doubling each time, up to the max ---
BREAKER_BASE_SECONDS = _env_float("BREAKER_BASE_SECONDS", 60)
BREAKER_MAX_SECONDS = _env_float("BREAKER_MAX_SECONDS", 600)

# --- Cross-check: two real sources differing by more than this fraction is flagged ---
CROSS_CHECK_TOLERANCE = _env_float("CROSS_CHECK_TOLERANCE", 0.03)

# --- Auth & rate limit ---
API_KEYS = {k.strip() for k in os.getenv("API_KEYS", "").split(",") if k.strip()}
RATE_LIMIT_REQUESTS = int(_env_float("RATE_LIMIT_REQUESTS", 60))
RATE_LIMIT_WINDOW_SECONDS = _env_float("RATE_LIMIT_WINDOW_SECONDS", 60)

# --- Sanity ranges for scraped values (INR) ---
GOLD_MIN_PER_GRAM = _env_float("GOLD_MIN_PER_GRAM", 8000)
GOLD_MAX_PER_GRAM = _env_float("GOLD_MAX_PER_GRAM", 25000)
SILVER_MIN_PER_KG = _env_float("SILVER_MIN_PER_KG", 30000)
SILVER_MAX_PER_KG = _env_float("SILVER_MAX_PER_KG", 500000)

# --- Yahoo estimate ---
# Default premium over international spot. Once a real source and Yahoo succeed
# together, the premium is calibrated from them and these are only a fallback.
# Defaults = premiums measured against allindiabullion on 2026-12-21.
GOLD_YAHOO_PREMIUM = _env_float("GOLD_YAHOO_PREMIUM", 1.19)
SILVER_YAHOO_PREMIUM = _env_float("SILVER_YAHOO_PREMIUM", 1.20)
CALIBRATION_MAX_AGE_SECONDS = _env_float("CALIBRATION_MAX_AGE_SECONDS", 7 * 24 * 3600)
