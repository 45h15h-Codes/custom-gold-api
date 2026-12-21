"""Background price store.

A background thread fetches every source in parallel every REFRESH_INTERVAL_SECONDS
and keeps the latest quote per (source, metal). Requests never wait on a source:
they read from memory and pick the best quote for their source chain:

    1. fresh real quote, in chain order, cross-checked against the next real source
    2. last real quote up to STALE_MAX_AGE_SECONDS old, marked stale
    3. fresh estimate (Yahoo), with its premium calibrated against a real source
    4. nothing -> the endpoint returns 503

A source that fails is paused (circuit breaker) with exponential backoff.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass, field, replace
from typing import Callable, Iterable

from goldapi import config
from goldapi.config import log
from goldapi.pricing import Quote, iso

Fetcher = Callable[[], dict[str, Quote]]

# A calibrated premium outside this band means a bad source value: ignore it.
_CALIBRATION_BAND = (0.9, 1.5)


@dataclass
class SourceHealth:
    last_attempt: float | None = None
    last_success: float | None = None
    last_error: str | None = None
    last_error_at: float | None = None
    consecutive_failures: int = 0
    paused_until: float = 0.0
    in_flight: bool = False


@dataclass(frozen=True)
class Stored:
    quote: Quote
    fetched_at: float


@dataclass
class Selection:
    quote: Quote
    fetched_at: float
    age: float
    stale: bool
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Calibration:
    premium: float
    against: str
    at: float


class PriceStore:
    def __init__(
        self,
        sources: dict[str, Fetcher],
        calibrate_against: Iterable[str] = (),
        clock: Callable[[], float] = time.time,
    ):
        self.sources = sources
        self.calibrate_against = tuple(calibrate_against)
        self.clock = clock
        self._quotes: dict[tuple[str, str], Stored] = {}
        self._health = {name: SourceHealth() for name in sources}
        self._calibration: dict[str, Calibration] = {}
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=max(1, len(sources)), thread_name_prefix="source")
        self._ready = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # --- background loop ---

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="price-refresh", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.refresh()
            except Exception:  # never let the loop die
                log.exception("refresh cycle failed")
            self._stop.wait(config.REFRESH_INTERVAL_SECONDS)

    @property
    def ready(self) -> bool:
        return self._ready.is_set()

    def wait_ready(self, timeout: float) -> bool:
        return self._ready.wait(timeout)

    # --- fetching ---

    def refresh(self) -> None:
        """Run one fetch cycle: all eligible sources in parallel, bounded by the timeout."""
        cycle_start = self.clock()
        futures = []
        with self._lock:
            for name, fetch in self.sources.items():
                h = self._health[name]
                if h.in_flight:
                    continue  # previous fetch still hanging; don't pile up threads
                if cycle_start < h.paused_until:
                    continue  # circuit breaker open
                h.in_flight = True
                futures.append(self._pool.submit(self._run, name, fetch))
        if futures:
            wait(futures, timeout=config.SOURCE_TIMEOUT_SECONDS + 5)
        self._update_calibration(since=cycle_start)
        self._ready.set()

    def _run(self, name: str, fetch: Fetcher) -> None:
        started = self.clock()
        try:
            quotes = fetch()
            if not quotes:
                raise ValueError("source returned no quotes")
        except Exception as e:
            self._record_failure(name, started, e)
        else:
            self._record_success(name, started, quotes)

    def _record_success(self, name: str, started: float, quotes: dict[str, Quote]) -> None:
        now = self.clock()
        with self._lock:
            for metal, q in quotes.items():
                self._quotes[(name, metal)] = Stored(q, now)
            h = self._health[name]
            h.last_attempt = started
            h.last_success = now
            h.consecutive_failures = 0
            h.paused_until = 0.0
            h.in_flight = False

    def _record_failure(self, name: str, started: float, err: Exception) -> None:
        now = self.clock()
        with self._lock:
            h = self._health[name]
            h.last_attempt = started
            h.last_error = f"{type(err).__name__}: {err}"[:300]
            h.last_error_at = now
            h.consecutive_failures += 1
            pause = min(
                config.BREAKER_BASE_SECONDS * 2 ** (h.consecutive_failures - 1),
                config.BREAKER_MAX_SECONDS,
            )
            h.paused_until = now + pause
            h.in_flight = False
        log.warning("source %s failed (%d in a row, paused %ds): %s", name, h.consecutive_failures, pause, h.last_error)

    # --- calibration ---

    def _update_calibration(self, since: float) -> None:
        """Premium = real rate / spot, when both were fetched in this cycle.

        The calibrated estimate is also the referee when real sources disagree, so it
        must never learn from a disputed value: if two real sources were fetched this
        cycle and disagree, the previous calibration is kept.
        """
        with self._lock:
            for (name, metal), est in list(self._quotes.items()):
                if est.quote.spot_per_gram is None or est.fetched_at < since:
                    continue
                refs = [
                    (n, s)
                    for n in self.calibrate_against
                    if (s := self._quotes.get((n, metal))) and s.fetched_at >= since
                ]
                if not refs:
                    continue
                if len(refs) > 1:
                    a, b = refs[0][1].quote.per_gram, refs[1][1].quote.per_gram
                    if abs(a - b) / b > config.CROSS_CHECK_TOLERANCE:
                        continue
                ref_name, ref = refs[0]
                premium = ref.quote.per_gram / est.quote.spot_per_gram
                if _CALIBRATION_BAND[0] < premium < _CALIBRATION_BAND[1]:
                    self._calibration[metal] = Calibration(premium, ref_name, ref.fetched_at)
                else:
                    log.warning("ignoring %s calibration %.4f against %s", metal, premium, ref_name)

    def _calibrated(self, s: Stored) -> Stored:
        q = s.quote
        cal = self._calibration.get(q.metal)
        if q.spot_per_gram is None or cal is None:
            return s
        if self.clock() - cal.at > config.CALIBRATION_MAX_AGE_SECONDS:
            return s
        return replace(
            s,
            quote=replace(
                q,
                per_gram=q.spot_per_gram * cal.premium,
                accuracy=(
                    f"estimate: international spot × premium {cal.premium:.4f}, "
                    f"calibrated against {cal.against} at {iso(cal.at)}"
                ),
            ),
        )

    # --- selection ---

    def select(self, metal: str, chain: Iterable[str]) -> Selection | None:
        now = self.clock()
        with self._lock:
            entries = [self._calibrated(s) for n in chain if (s := self._quotes.get((n, metal)))]

        def age(s: Stored) -> float:
            return now - s.fetched_at

        fresh = [s for s in entries if age(s) <= config.FRESH_MAX_AGE_SECONDS]
        fresh_real = [s for s in fresh if not s.quote.is_estimate]
        fresh_est = [s for s in fresh if s.quote.is_estimate]

        if fresh_real:
            chosen, warnings = fresh_real[0], []
            if len(fresh_real) > 1:
                a, b = fresh_real[0], fresh_real[1]
                diff = abs(a.quote.per_gram - b.quote.per_gram) / b.quote.per_gram
                if diff > config.CROSS_CHECK_TOLERANCE:
                    msg = (
                        f"sources disagree by {diff:.1%}: {a.quote.provider}={a.quote.per_gram:.2f}, "
                        f"{b.quote.provider}={b.quote.per_gram:.2f}"
                    )
                    if fresh_est:
                        ref = fresh_est[0].quote.per_gram
                        chosen = min((a, b), key=lambda s: abs(s.quote.per_gram - ref))
                        msg += f"; using {chosen.quote.provider} (closer to the spot estimate)"
                    warnings.append(msg)
                    log.warning("%s: %s", metal, msg)
            return Selection(chosen.quote, chosen.fetched_at, age(chosen), False, warnings)

        stale_real = [
            s for s in entries if not s.quote.is_estimate and age(s) <= config.STALE_MAX_AGE_SECONDS
        ]
        if stale_real:
            chosen = max(stale_real, key=lambda s: s.fetched_at)
            return Selection(
                chosen.quote,
                chosen.fetched_at,
                age(chosen),
                True,
                ["live sources are failing; this is the last known real rate"],
            )

        if fresh_est:
            s = fresh_est[0]
            return Selection(s.quote, s.fetched_at, age(s), False)
        return None

    # --- health ---

    def health(self) -> dict:
        now = self.clock()
        with self._lock:
            sources = {
                name: {
                    "ok": h.consecutive_failures == 0 and h.last_success is not None,
                    "last_success": iso(h.last_success) if h.last_success else None,
                    "last_error": h.last_error,
                    "last_error_at": iso(h.last_error_at) if h.last_error_at else None,
                    "consecutive_failures": h.consecutive_failures,
                    "paused_until": iso(h.paused_until) if h.paused_until > now else None,
                }
                for name, h in self._health.items()
            }
            calibration = {
                metal: {"premium": round(c.premium, 4), "against": c.against, "at": iso(c.at)}
                for metal, c in self._calibration.items()
            }
        return {"sources": sources, "calibration": calibration}
