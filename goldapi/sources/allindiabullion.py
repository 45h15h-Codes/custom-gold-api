"""All India Bullion, Surat page: '999 WITH GST' rates for gold (per 10 g) and silver (per kg).

The page publishes 22K only as 24K × 0.916, so 22K is left to be derived.
"""

from __future__ import annotations

import re
from datetime import datetime

from bs4 import BeautifulSoup

from goldapi import config, http
from goldapi.pricing import IST, ParseError, Quote, gold_ok, silver_ok

NAME = "allindiabullion"
LABEL = "allindiabullion.com (Surat)"
URL = "https://allindiabullion.com/gold-rate/gujarat/surat"

# Layout: "999 WITH GST" / unit line ("PER 10 G" or "PER KG") / "₹1,28,956".
_UNIT = {"gold": (r"PER\s*10\s*G\b", 10), "silver": (r"PER\s*KG\b", 1000)}
_UPDATED = re.compile(r"(\d{1,2} [A-Za-z]+ \d{4}),? (?:at )?(\d{1,2}:\d{2}) IST")


def _rate(lines: list[str], metal: str) -> float | None:
    unit_re, divisor = _UNIT[metal]
    for i, line in enumerate(lines):
        if "999 WITH GST" not in line.upper():
            continue
        window = lines[i + 1 : i + 4]
        if not any(re.search(unit_re, w.upper()) for w in window):
            continue
        for w in window:
            m = re.search(r"₹\s*([\d,]+(?:\.\d+)?)", w)
            if m:
                return float(m.group(1).replace(",", "")) / divisor
    return None


def _source_time(text: str) -> str | None:
    m = _UPDATED.search(text)
    if not m:
        return None
    try:
        dt = datetime.strptime(f"{m.group(1)} {m.group(2)}", "%d %B %Y %H:%M")
    except ValueError:
        return None
    return dt.replace(tzinfo=IST).isoformat()


def parse(html: str) -> dict[str, Quote]:
    text = BeautifulSoup(html, "lxml").get_text(separator="\n", strip=True)
    lines = text.split("\n")
    when = _source_time(text)
    quotes: dict[str, Quote] = {}

    gold = _rate(lines, "gold")
    if gold is not None and gold_ok(gold):
        quotes["gold"] = Quote("gold", NAME, LABEL, gold, source_time=when)
    silver = _rate(lines, "silver")
    if silver is not None and silver_ok(silver):
        quotes["silver"] = Quote("silver", NAME, LABEL, silver, source_time=when)

    if not quotes:
        raise ParseError(f"no valid '999 WITH GST' rate found (gold={gold}, silver={silver})")
    return quotes


def fetch() -> dict[str, Quote]:
    resp = http.browser_session().get(URL, timeout=config.SOURCE_TIMEOUT_SECONDS)
    resp.raise_for_status()
    return parse(resp.text)
