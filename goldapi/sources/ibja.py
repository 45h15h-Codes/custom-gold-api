"""IBJA official rates (ibjarates.com). Gold per 10 g, excluding GST.

IBJA publishes a real 916 (22K) rate, so 22K is not derived here.
Rates are read from fixed element ids such as #lblGold999_PM; PM is used once
published, otherwise AM.
"""

from __future__ import annotations

from bs4 import BeautifulSoup

from goldapi import config, http
from goldapi.pricing import ParseError, Quote, gold_ok

NAME = "ibja"
LABEL = "ibjarates.com (official IBJA)"
URL = "https://ibjarates.com/"


def _value(soup: BeautifulSoup, label: str) -> float | None:
    for session in ("PM", "AM"):
        tag = soup.find(id=f"lbl{label}_{session}")
        if tag is None:
            continue
        try:
            val = float(tag.get_text(strip=True).replace(",", ""))
        except ValueError:
            continue
        if val > 0:
            return val
    return None


def parse(html: str) -> dict[str, Quote]:
    soup = BeautifulSoup(html, "lxml")
    g999 = _value(soup, "Gold999")
    g916 = _value(soup, "Gold916")
    if g999 is None or not gold_ok(g999 / 10):
        raise ParseError(f"IBJA 999 rate missing or out of range: {g999}")
    r24 = g999 / 10
    r22 = g916 / 10 if g916 else None
    if r22 is not None and not (0.85 * r24 < r22 < r24):
        r22 = None  # implausible 916 rate: fall back to deriving it
    return {"gold": Quote("gold", NAME, LABEL, r24, per_gram_22k=r22)}


def fetch() -> dict[str, Quote]:
    resp = http.session().get(URL, timeout=config.SOURCE_TIMEOUT_SECONDS)
    resp.raise_for_status()
    return parse(resp.text)
