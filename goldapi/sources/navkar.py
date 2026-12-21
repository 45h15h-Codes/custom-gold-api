"""Navkar Gold live feed (Surat).

The feed is a tab-separated table: id, name, bid, ask, high, low. For example:
    9300    GOLD 999 IMP T+2    128821    128821    130124    128529
    7543    SILVER COSTING      150346    150400    0         0
Rows are matched by exact name, never by "any number that looks like a price".
(The feed also has a plain "GOLD" row in USD/oz and silver per kg, which fall
inside the gold per-10g range; guessing by number can return those as gold.)
"""

from __future__ import annotations

import time

from goldapi import config, http
from goldapi.pricing import ParseError, Quote, gold_ok, silver_ok

NAME = "navkar"
LABEL = "navkargold.com (Surat live feed)"
URL = "https://bcast.navkargold.com:7768/VOTSBroadcastStreaming/Services/xml/GetLiveRateByTemplateID/navkar"

# Row names to try, in order. Values are per 10 g (gold) and per kg (silver).
GOLD_ROWS = ("GOLD 999 IMP T+2", "GOLD 999 IMP (TODAY)", "GOLD 999 IMP (10-40 GRAM)", "GOLD COSTING")
SILVER_ROWS = ("SILVER COSTING",)


def _rows(text: str) -> dict[str, float]:
    """Row name -> bid price."""
    rows: dict[str, float] = {}
    for line in text.splitlines():
        cols = [c.strip() for c in line.strip().split("\t")]
        if len(cols) < 3:
            continue
        name = " ".join(cols[1].upper().split())
        try:
            rows.setdefault(name, float(cols[2].replace(",", "")))
        except ValueError:
            continue
    return rows


def _first(rows: dict[str, float], names: tuple[str, ...], divisor: int, ok) -> float | None:
    for name in names:
        val = rows.get(name)
        if val and ok(val / divisor):
            return val / divisor
    return None


def parse(text: str) -> dict[str, Quote]:
    rows = _rows(text)
    quotes: dict[str, Quote] = {}
    gold = _first(rows, GOLD_ROWS, 10, gold_ok)
    if gold is not None:
        quotes["gold"] = Quote("gold", NAME, LABEL, gold)
    silver = _first(rows, SILVER_ROWS, 1000, silver_ok)
    if silver is not None:
        quotes["silver"] = Quote("silver", NAME, LABEL, silver)
    if not quotes:
        raise ParseError(f"no known gold/silver row found (rows: {sorted(rows)[:10]})")
    return quotes


def fetch() -> dict[str, Quote]:
    resp = http.session().get(
        URL,
        params={"_": int(time.time() * 1000)},
        headers={
            "Accept": "text/plain, */*; q=0.01",
            "Origin": "https://navkargold.com",
            "Referer": "https://navkargold.com/",
        },
        timeout=config.SOURCE_TIMEOUT_SECONDS,
    )
    resp.raise_for_status()
    return parse(resp.text)
