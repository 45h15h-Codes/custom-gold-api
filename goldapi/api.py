"""FastAPI app and routes."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from goldapi import config
from goldapi.config import log
from goldapi.models import ErrorResponse, GoldResponse, SilverResponse
from goldapi.pricing import gold_prices, iso, silver_prices
from goldapi.security import APIError, guard, install_error_handlers
from goldapi.sources import SOURCES
from goldapi.store import PriceStore

SURAT = "Surat, Gujarat"

# Source order per endpoint. Real sources first, Yahoo estimate last.
CHAINS = {
    "/gold": ("gold", ("allindiabullion", "navkar", "yahoo"), SURAT),
    "/gold/ibja": ("gold", ("ibja", "yahoo"), None),
    "/gold/yahoo": ("gold", ("yahoo",), None),
    "/silver": ("silver", ("allindiabullion", "navkar", "yahoo"), SURAT),
    "/silver/yahoo": ("silver", ("yahoo",), None),
}
# Endpoints whose state decides /health status.
HEALTH_ENDPOINTS = ("/gold", "/silver")

ERRORS = {
    401: {"model": ErrorResponse, "description": "Missing or invalid API key"},
    429: {"model": ErrorResponse, "description": "Rate limit exceeded"},
    503: {"model": ErrorResponse, "description": "No usable rate from any source"},
}


def default_store() -> PriceStore:
    return PriceStore(SOURCES, calibrate_against=("allindiabullion", "navkar"))


def create_app(store: PriceStore | None = None, start_background: bool = True) -> FastAPI:
    store = store or default_store()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if not config.API_KEYS:
            log.warning("API_KEYS is not set: API authentication is DISABLED.")
        if start_background:
            store.start()
        yield
        if start_background:
            store.stop()

    app = FastAPI(title="Surat Gold & Silver Rate API", version="2.0.0", lifespan=lifespan)
    app.state.store = store
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET"], allow_headers=["*"])
    install_error_handlers(app)

    def serve(path: str, error_message: str) -> dict:
        metal, chain, location = CHAINS[path]
        if not store.ready:  # just started: wait for the first fetch cycle
            store.wait_ready(config.SOURCE_TIMEOUT_SECONDS + 5)
        sel = store.select(metal, chain)
        if sel is None:
            raise APIError(503, error_message)
        q = sel.quote
        return {
            "status": "ok",
            "currency": "INR",
            "provider": q.provider,
            "is_estimate": q.is_estimate,
            "stale": sel.stale,
            "prices": gold_prices(q) if metal == "gold" else silver_prices(q),
            "meta": {
                "source": q.source,
                "accuracy": q.accuracy,
                "is_estimate": q.is_estimate,
                "stale": sel.stale,
                "age_seconds": int(sel.age),
                "fetched_at": iso(sel.fetched_at),
                "source_time": q.source_time,
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "location": location,
                "warnings": sel.warnings,
            },
        }

    common = dict(dependencies=[Depends(guard)], responses=ERRORS, response_model_exclude_none=True)

    @app.get("/gold", response_model=GoldResponse, **common)
    def get_gold():
        """Surat gold: All India Bullion → Navkar → Yahoo estimate."""
        return serve("/gold", "All sources are down")

    @app.get("/gold/ibja", response_model=GoldResponse, **common)
    def get_gold_ibja():
        """Official IBJA rate (excludes GST), Yahoo estimate as fallback."""
        return serve("/gold/ibja", "IBJA and Yahoo both are down")

    @app.get("/gold/yahoo", response_model=GoldResponse, **common)
    def get_gold_yahoo():
        """Estimate only: international spot × calibrated premium."""
        return serve("/gold/yahoo", "Yahoo Finance is currently unavailable")

    @app.get("/silver", response_model=SilverResponse, **common)
    def get_silver():
        """Surat silver: All India Bullion → Navkar → Yahoo estimate."""
        return serve("/silver", "All sources are down for silver")

    @app.get("/silver/yahoo", response_model=SilverResponse, **common)
    def get_silver_yahoo():
        """Estimate only: international spot × calibrated premium."""
        return serve("/silver/yahoo", "Yahoo Finance is currently unavailable")

    @app.get("/health")
    def health():
        """Status of each source and of the main endpoints. 503 when /gold or /silver can't answer."""
        endpoints = {}
        for path in HEALTH_ENDPOINTS:
            metal, chain, _ = CHAINS[path]
            sel = store.select(metal, chain)
            endpoints[path] = (
                {
                    "provider": sel.quote.provider,
                    "is_estimate": sel.quote.is_estimate,
                    "stale": sel.stale,
                    "age_seconds": int(sel.age),
                    "warnings": sel.warnings,
                }
                if sel
                else None
            )
        info = store.health()
        if not store.ready:
            status = "starting"
        elif any(e is None for e in endpoints.values()):
            status = "down"
        elif any(
            e["is_estimate"] or e["stale"] or e["warnings"] for e in endpoints.values()
        ) or not all(s["ok"] for s in info["sources"].values()):
            status = "degraded"
        else:
            status = "ok"
        body = {
            "status": status,
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "endpoints": endpoints,
            **info,
        }
        return JSONResponse(body, status_code=503 if status == "down" else 200)

    @app.get("/")
    def root():
        return {
            "api": "Surat Gold & Silver Rate API",
            "auth_required": bool(config.API_KEYS),
            "endpoints": {
                "/gold": "Surat: All India Bullion -> Navkar -> Yahoo estimate",
                "/gold/ibja": "Official IBJA (excl. GST) -> Yahoo estimate",
                "/gold/yahoo": "Estimate: intl spot x calibrated premium",
                "/silver": "Surat: All India Bullion -> Navkar -> Yahoo estimate",
                "/silver/yahoo": "Estimate: intl spot x calibrated premium",
                "/health": "Source and endpoint status (no auth)",
                "/docs": "Interactive API docs",
            },
        }

    return app


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
