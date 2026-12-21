"""Parser tests against real pages saved on 2026-12-21.

When a site changes its layout, re-download the page into tests/fixtures/ and
these tests show exactly which parser broke.
"""

from pathlib import Path

import pytest

from goldapi import config
from goldapi.pricing import ParseError
from goldapi.sources import allindiabullion, ibja, navkar

FIXTURES = Path(__file__).parent / "fixtures"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


# --- All India Bullion ---


def test_aib_reads_999_with_gst_rates():
    q = allindiabullion.parse(fixture("aib.html"))
    assert q["gold"].per_gram == pytest.approx(12893.4)  # ₹1,28,934 per 10 g
    assert q["silver"].per_gram == pytest.approx(152.388)  # ₹1,52,388 per kg
    assert q["gold"].per_gram_22k is None  # AIB only derives 22K, so we derive it too


def test_aib_reads_source_time():
    q = allindiabullion.parse(fixture("aib.html"))
    assert q["gold"].source_time == "2026-12-21T18:53:00+05:30"


def test_aib_unit_decides_gold_vs_silver():
    html = """<div><p>999 WITH GST</p><p>PER KG</p><p>₹1,50,000</p>
              <p>999 WITH GST</p><p>PER 10 G</p><p>₹1,30,000</p></div>"""
    q = allindiabullion.parse(html)
    assert q["gold"].per_gram == 13000
    assert q["silver"].per_gram == 150


def test_aib_layout_change_raises():
    with pytest.raises(ParseError):
        allindiabullion.parse("<html><body>Gold rate coming soon</body></html>")


def test_aib_rejects_out_of_range(monkeypatch):
    monkeypatch.setattr(config, "GOLD_MAX_PER_GRAM", 10000)
    q = allindiabullion.parse(fixture("aib.html"))
    assert "gold" not in q and "silver" in q


# --- Navkar ---


def test_navkar_reads_named_rows():
    q = navkar.parse(fixture("navkar.txt"))
    assert q["gold"].per_gram == pytest.approx(12882.1)  # GOLD 999 IMP T+2 bid
    assert q["silver"].per_gram == pytest.approx(150.346)  # SILVER COSTING bid


def test_navkar_falls_back_to_gold_costing():
    feed = "\t9054\tGOLD COSTING \t125279\t125309\t0\t0\t\n"
    assert navkar.parse(feed)["gold"].per_gram == pytest.approx(12527.9)


def test_navkar_never_guesses_gold_from_other_rows():
    # No gold 999 rows: the USD/oz GOLD row and silver-per-kg (which falls in
    # the gold per-10g range) must NOT be returned as gold.
    feed = "\t9052\tGOLD\t3643.90\t3643.90\t0\t0\t\n\t7543\tSILVER COSTING\t150346\t150400\t0\t0\t\n"
    q = navkar.parse(feed)
    assert "gold" not in q
    assert q["silver"].per_gram == pytest.approx(150.346)


def test_navkar_empty_feed_raises():
    with pytest.raises(ParseError):
        navkar.parse("")


# --- IBJA ---


def test_ibja_reads_999_and_real_916():
    q = ibja.parse(fixture("ibja.html"))["gold"]
    assert q.per_gram == pytest.approx(12489.0)  # PM 999, per 10 g / 10
    assert q.per_gram_22k == pytest.approx(11439.9)  # PM 916


def test_ibja_uses_am_when_pm_not_published():
    html = '<span id="lblGold999_AM">125085</span><span id="lblGold999_PM"></span>'
    q = ibja.parse(html)["gold"]
    assert q.per_gram == pytest.approx(12508.5)
    assert q.per_gram_22k is None


def test_ibja_missing_raises():
    with pytest.raises(ParseError):
        ibja.parse("<html></html>")
