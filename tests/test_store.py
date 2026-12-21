"""PriceStore: selection order, cross-check, stale fallback, circuit breaker, calibration."""

import time

import pytest

from goldapi import config
from goldapi.pricing import Quote
from goldapi.store import PriceStore

CHAIN = ("aib", "navkar", "yahoo")


class Clock:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


class FakeSource:
    """Returns a gold quote at `rate`, or raises when rate is None."""

    def __init__(self, name, rate, estimate=False):
        self.name, self.rate, self.estimate, self.calls = name, rate, estimate, 0

    def __call__(self):
        self.calls += 1
        if self.rate is None:
            raise ConnectionError(f"{self.name} down")
        if self.estimate:
            return {"gold": Quote("gold", self.name, self.name, self.rate * 1.1, is_estimate=True, spot_per_gram=self.rate)}
        return {"gold": Quote("gold", self.name, self.name, self.rate)}


@pytest.fixture
def setup():
    clock = Clock()
    srcs = {
        "aib": FakeSource("aib", 13000),
        "navkar": FakeSource("navkar", 12990),
        "yahoo": FakeSource("yahoo", 11000, estimate=True),  # spot 11000, default premium 1.1
    }
    store = PriceStore(srcs, calibrate_against=("aib", "navkar"), clock=clock)
    return store, srcs, clock


def test_primary_source_wins(setup):
    store, _, _ = setup
    store.refresh()
    sel = store.select("gold", CHAIN)
    assert sel.quote.provider == "aib" and not sel.stale and sel.warnings == []


def test_falls_back_to_secondary(setup):
    store, srcs, _ = setup
    srcs["aib"].rate = None
    store.refresh()
    assert store.select("gold", CHAIN).quote.provider == "navkar"


def test_cross_check_picks_source_closer_to_estimate(setup):
    store, srcs, _ = setup
    srcs["aib"].rate = 15200  # e.g. silver-per-kg misread as gold
    store.refresh()
    sel = store.select("gold", CHAIN)
    assert sel.quote.provider == "navkar"
    assert "disagree" in sel.warnings[0]


def test_disputed_value_never_calibrates_the_estimate(setup):
    store, srcs, clock = setup
    store.refresh()  # sources agree: premium calibrated to 13000/11000
    good = store.health()["calibration"]["gold"]["premium"]
    srcs["aib"].rate = 15200
    clock.advance(60)
    store.refresh()
    assert store.health()["calibration"]["gold"]["premium"] == good
    assert store.select("gold", CHAIN).quote.provider == "navkar"


def test_stale_real_rate_beats_estimate_then_expires(setup):
    store, srcs, clock = setup
    store.refresh()
    srcs["aib"].rate = srcs["navkar"].rate = None
    clock.advance(config.FRESH_MAX_AGE_SECONDS + 1)
    store._health["aib"].paused_until = store._health["navkar"].paused_until = 0
    store.refresh()

    sel = store.select("gold", CHAIN)
    assert sel.stale and sel.quote.provider == "aib"

    clock.advance(config.STALE_MAX_AGE_SECONDS)
    store.refresh()  # yahoo still fresh
    sel = store.select("gold", CHAIN)
    assert not sel.stale and sel.quote.is_estimate


def test_nothing_usable_returns_none(setup):
    store, srcs, _ = setup
    for s in srcs.values():
        s.rate = None
    store.refresh()
    assert store.select("gold", CHAIN) is None


def test_circuit_breaker_pauses_failing_source(setup):
    store, srcs, clock = setup
    srcs["aib"].rate = None
    store.refresh()
    assert srcs["aib"].calls == 1
    store.refresh()  # still paused
    assert srcs["aib"].calls == 1
    clock.advance(config.BREAKER_BASE_SECONDS + 1)
    store.refresh()
    assert srcs["aib"].calls == 2
    assert store.health()["sources"]["aib"]["consecutive_failures"] == 2


def test_breaker_resets_on_success(setup):
    store, srcs, clock = setup
    srcs["aib"].rate = None
    store.refresh()
    srcs["aib"].rate = 13000
    clock.advance(config.BREAKER_BASE_SECONDS + 1)
    store.refresh()
    h = store.health()["sources"]["aib"]
    assert h["ok"] and h["consecutive_failures"] == 0


def test_estimate_is_calibrated_against_real_source(setup):
    store, srcs, _ = setup
    store.refresh()
    est = store.select("gold", ("yahoo",)).quote
    assert est.per_gram == pytest.approx(13000)  # spot 11000 × (13000 / 11000)
    assert "calibrated against aib" in est.accuracy
    assert store.health()["calibration"]["gold"]["premium"] == pytest.approx(13000 / 11000, rel=1e-3)


def test_estimate_uses_default_premium_without_calibration(setup):
    store, srcs, _ = setup
    srcs["aib"].rate = srcs["navkar"].rate = None
    store.refresh()
    assert store.select("gold", ("yahoo",)).quote.per_gram == pytest.approx(12100)


def test_hanging_source_does_not_block_refresh(monkeypatch):
    monkeypatch.setattr(config, "SOURCE_TIMEOUT_SECONDS", -4.8)  # wait() timeout = 0.2s

    def hang():
        time.sleep(1)
        return {}

    store = PriceStore({"slow": hang, "fast": FakeSource("fast", 13000)})
    t0 = time.monotonic()
    store.refresh()
    assert time.monotonic() - t0 < 0.9
    assert store.select("gold", ("fast",)).quote.provider == "fast"
    store.refresh()  # previous 'slow' fetch still running: not started again
    assert store._health["slow"].in_flight
