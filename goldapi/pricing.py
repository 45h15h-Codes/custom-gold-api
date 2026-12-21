"""Quote type, unit conversions and sanity checks."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from goldapi import config

TROY_OZ_TO_GRAM = 31.1035
TOLA = 11.6638
FINENESS_22K = 0.916  # 22K gold = 916 fineness
IST = timezone(timedelta(hours=5, minutes=30))

ACTUAL = "actual Indian market rate"
ESTIMATE = "estimate: international spot × assumed Indian duty/premium"


class ParseError(Exception):
    """The source responded, but the expected rate wasn't found or failed validation."""


@dataclass(frozen=True)
class Quote:
    metal: str  # "gold" | "silver"
    provider: str  # short id, e.g. "allindiabullion"
    source: str  # human-readable label
    per_gram: float  # gold: 24K (999); silver: 999
    per_gram_22k: float | None = None  # gold: set only when the source publishes a real 916 rate
    is_estimate: bool = False
    accuracy: str = ACTUAL
    source_time: str | None = None  # ISO time the source says the rate is from
    spot_per_gram: float | None = None  # estimates only: raw international spot in INR/g


def gold_ok(per_gram: float) -> bool:
    return config.GOLD_MIN_PER_GRAM < per_gram < config.GOLD_MAX_PER_GRAM


def silver_ok(per_gram: float) -> bool:
    return config.SILVER_MIN_PER_KG < per_gram * 1000 < config.SILVER_MAX_PER_KG


def _units(per_gram: float) -> dict:
    return {
        "per_gram": round(per_gram, 2),
        "per_10g": round(per_gram * 10, 2),
        "per_tola": round(per_gram * TOLA, 2),
    }


def gold_prices(q: Quote) -> dict:
    derived = q.per_gram_22k is None
    g22 = q.per_gram * FINENESS_22K if derived else q.per_gram_22k
    return {
        "22k": {**_units(g22), "derived": derived},
        "24k": _units(q.per_gram),
    }


def silver_prices(q: Quote) -> dict:
    return {"silver": {**_units(q.per_gram), "per_kg": round(q.per_gram * 1000, 2)}}


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat()
