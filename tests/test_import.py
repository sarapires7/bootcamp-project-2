from sentinel import config
from sentinel.calc.contribution import plan_contribution
from sentinel.portfolio_io.csv_import import import_portfolio


def test_sample_import(snap):
    res = import_portfolio(config.DATA_DIR / "sample_import.csv")
    assert [r["line"] for r in res["rejected"]] == [7]  # MSFT,abc
    assert [u["ticker"] for u in res["unsupported"]] == ["TSLA"]
    assert {r["ticker"] for r in res["imported"]} == {"NVDA", "SWDA", "CHFMM", "NESN", "CASH_CHF"}
    s = snap("base", "2026-12-03")
    legs = plan_contribution(s, 5000)["variants"][0]["legs"]
    assert all(l["ticker"] != "TSLA" for l in legs)
