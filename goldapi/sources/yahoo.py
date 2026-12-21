"""Yahoo Finance estimate: international spot (GC=F / SI=F) × USD/INR × premium.

Always an estimate. The store replaces the default premium with one calibrated
against a real source whenever it can (see store.PriceStore).
"""

from __future__ import annotations

import yfinance as yf

from goldapi import config
from goldapi.config import log
from goldapi.pricing import ESTIMATE, TROY_OZ_TO_GRAM, Quote

NAME = "yahoo"
LABEL = "Yahoo Finance (intl spot estimate)"
TICKERS = {"gold": "GC=F", "silver": "SI=F"}


def _premium(metal: str) -> float:
    return config.GOLD_YAHOO_PREMIUM if metal == "gold" else config.SILVER_YAHOO_PREMIUM


def fetch() -> dict[str, Quote]:
    usd_inr = yf.Ticker("USDINR=X").fast_info.last_price
    quotes: dict[str, Quote] = {}
    for metal, ticker in TICKERS.items():
        try:
            usd_oz = yf.Ticker(ticker).fast_info.last_price
        except Exception as e:  # one metal failing shouldn't drop the other
            log.warning("Yahoo %s failed: %s", ticker, e)
            continue
        spot = usd_oz / TROY_OZ_TO_GRAM * usd_inr
        quotes[metal] = Quote(
            metal,
            NAME,
            LABEL,
            spot * _premium(metal),
            is_estimate=True,
            accuracy=ESTIMATE,
            spot_per_gram=spot,
        )
    return quotes
