"""HTTP layer: response shape, status codes, auth, rate limit, health."""

import pytest
from fastapi.testclient import TestClient

from goldapi import config
from goldapi.api import create_app
from goldapi.pricing import Quote
from goldapi.security import limiter
from goldapi.store import PriceStore


def source(gold=None, silver=None, provider="allindiabullion", estimate=False):
    def fetch():
        out = {}
        if gold:
            out["gold"] = Quote("gold", provider, provider, gold, is_estimate=estimate, spot_per_gram=gold if estimate else None)
        if silver:
            out["silver"] = Quote("silver", provider, provider, silver, is_estimate=estimate, spot_per_gram=silver if estimate else None)
        if not out:
            raise ConnectionError("down")
        return out

    return fetch


def make_client(sources):
    store = PriceStore(sources, calibrate_against=("allindiabullion", "navkar"))
    store.refresh()
    return TestClient(create_app(store=store, start_background=False))


ALL_UP = {
    "allindiabullion": source(12900, 152.4),
    "navkar": source(12880, 150.3, provider="navkar"),
    "ibja": source(12489, provider="ibja"),
    "yahoo": source(11800, 135, provider="yahoo", estimate=True),
}
ALL_DOWN = {name: source() for name in ALL_UP}


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    monkeypatch.setattr(config, "API_KEYS", set())
    limiter.reset()


def test_gold_response_shape():
    r = make_client(ALL_UP).get("/gold")
    assert r.status_code == 200
    body = r.json()
    assert body["provider"] == "allindiabullion"
    assert body["is_estimate"] is False and body["stale"] is False
    assert body["prices"]["24k"]["per_gram"] == 12900
    assert body["prices"]["22k"] == {"per_gram": 11816.4, "per_10g": 118164.0, "per_tola": 137824.13, "derived": True}
    assert body["meta"]["location"] == "Surat, Gujarat"
    assert body["meta"]["warnings"] == []


def test_silver_response_shape():
    body = make_client(ALL_UP).get("/silver").json()
    assert body["prices"]["silver"]["per_kg"] == 152400


def test_yahoo_endpoint_is_estimate():
    body = make_client(ALL_UP).get("/gold/yahoo").json()
    assert body["is_estimate"] is True and body["meta"]["is_estimate"] is True


def test_all_down_returns_503():
    r = make_client(ALL_DOWN).get("/gold")
    assert r.status_code == 503
    assert r.json() == {"status": "error", "message": "All sources are down"}


def test_auth(monkeypatch):
    monkeypatch.setattr(config, "API_KEYS", {"secret"})
    c = make_client(ALL_UP)
    assert c.get("/gold").status_code == 401
    assert c.get("/gold", headers={"X-API-Key": "wrong"}).status_code == 401
    assert c.get("/gold", headers={"X-API-Key": "secret"}).status_code == 200
    assert c.get("/gold?api_key=secret").status_code == 200
    assert c.get("/health").status_code == 200  # health stays public


def test_rate_limit(monkeypatch):
    monkeypatch.setattr(config, "RATE_LIMIT_REQUESTS", 2)
    c = make_client(ALL_UP)
    assert [c.get("/gold").status_code for _ in range(3)] == [200, 200, 429]
    assert "retry-after" in c.get("/gold").headers


def test_health_ok():
    r = make_client(ALL_UP).get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["endpoints"]["/gold"]["provider"] == "allindiabullion"
    assert body["sources"]["ibja"]["ok"] is True


def test_health_degraded_when_a_source_fails():
    r = make_client({**ALL_UP, "ibja": source()}).get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "degraded"
    assert r.json()["sources"]["ibja"]["last_error"]


def test_health_down_returns_503():
    r = make_client(ALL_DOWN).get("/health")
    assert r.status_code == 503 and r.json()["status"] == "down"
