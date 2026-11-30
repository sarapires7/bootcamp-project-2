from datetime import date

import pytest

from sentinel.calc.contribution import plan_contribution
from sentinel.calc.exposure import compute_exposure
from sentinel.calc.fx import to_chf
from sentinel.calc.goals import compute_goal_risk, max_risk_fraction
from sentinel.calc.metrics import goals_of, reserve_of
from sentinel.calc.rebalance import simulate_rebalance
from sentinel.calc.reserve import compute_reserve
from sentinel.schemas.domain import FixedCost, Goal


def test_fx_to_chf():
    assert to_chf(100, "USD", {"USD": 0.88, "CHF": 1}) == pytest.approx(88.0)
    with pytest.raises(ValueError):
        to_chf(1, "JPY", {"CHF": 1})


def test_hidden_concentration_lookthrough(snap):
    exp = compute_exposure(snap("hidden_concentration", "2026-11-24"))
    nv = next(r for r in exp["by_issuer"] if r["issuer"] == "NVIDIA")
    assert nv["direct_pct"] < 0.08 < nv["lookthrough_pct"]
    assert set(nv["via_etfs_chf"]) == {"CSPX", "SWDA", "TECH"}
    assert any(v["type"] == "issuer_limit" and v["ref"] == "NVIDIA" for v in exp["violations"])


def test_base_portfolio_respects_ips(snap):
    exp = compute_exposure(snap("quiet", "2026-11-20"))
    assert exp["violations"] == [] and exp["drift_alerts"] == []
    assert exp["total_value_chf"] == pytest.approx(sum(p["value_chf"] for p in exp["positions"]), abs=0.05)


def test_glide_path_numeric_example():
    # README example: 80,000 CHF by 2027-06-30, evaluated on 2026-12-02 (210 days ≈ 6.90 months).
    f = max_risk_fraction(date(2026, 12, 2), date(2027, 6, 30))
    assert f == pytest.approx((210 / 30.4375 - 1) / 11)
    assert max_risk_fraction(date(2026, 1, 1), date(2027, 6, 30)) == 1.0
    assert max_risk_fraction(date(2027, 6, 15), date(2027, 6, 30)) == 0.0
    g = Goal(id="g", name="Down payment", amount_chf=80000, due_date=date(2027, 6, 30), priority=1)
    r = compute_goal_risk([g], date(2026, 12, 2), cash_chf=9000, money_market_chf=34500, reserve_required_chf=7828.2)
    row = r["goals"][0]
    assert row["required_safe_chf"] == pytest.approx(37095.39, abs=0.01)
    assert row["allocated_safe_chf"] == pytest.approx(35671.8)
    assert row["shortfall_chf"] == pytest.approx(1423.59, abs=0.01)
    assert row["status"] == "at_risk"


def test_goal_status_thresholds():
    g = Goal(id="g", name="x", amount_chf=10000, due_date=date(2027, 1, 1), priority=1)
    today = date(2026, 12, 20)  # < 1 month: everything safe
    assert compute_goal_risk([g], today, 10000, 0, 0)["goals"][0]["status"] == "on_track"
    assert compute_goal_risk([g], today, 9500, 0, 0)["goals"][0]["status"] == "at_risk"
    assert compute_goal_risk([g], today, 5000, 0, 0)["goals"][0]["status"] == "off_track"


def test_goal_priority_allocation():
    a = Goal(id="a", name="a", amount_chf=10000, due_date=date(2027, 1, 1), priority=1)
    b = Goal(id="b", name="b", amount_chf=10000, due_date=date(2027, 1, 1), priority=2)
    r = compute_goal_risk([b, a], date(2026, 12, 20), 12000, 0, 0)["goals"]
    assert r[0]["goal_id"] == "a" and r[0]["status"] == "on_track"
    assert r[1]["allocated_safe_chf"] == pytest.approx(2000)


def test_reserve_missing_cost_is_incomplete_not_estimated():
    costs = [FixedCost(doc_id="rent", provider="x", contract_type="rental", monthly_cost_amount=2000, currency="CHF", excerpt="e", page=1, start_date="2024-01-01"),
             FixedCost(doc_id="null", provider="y", contract_type="household", monthly_cost_amount=None, currency=None, excerpt=None, page=None, start_date="2024-01-01", missing=True)]
    r = compute_reserve(costs, 3, 10000, {"CHF": 1.0})
    assert r["status"] == "incomplete" and r["required_chf"] == 6000
    assert r["missing"][0]["doc_id"] == "null"


def test_low_reserve_scenario(snap):
    r = reserve_of(snap("low_reserve", "2026-11-24"))
    assert r["status"] == "below" and r["shortfall_chf"] == pytest.approx(268.2)
    assert any(c["doc_id"] == "13_leasing_auto_de" for c in r["contracts"])
    # Before the contract starts (2026-11-22) the reserve is ok
    assert reserve_of(snap("low_reserve", "2026-11-20"))["status"] == "ok"


def test_rebalance_reduces_goal_shortfall(snap):
    s = snap("demo", "2026-12-02")
    sim = simulate_rebalance(s, [{"ticker": "CHFMM", "side": "buy", "quantity": 15}, {"ticker": "SWDA", "side": "sell", "quantity": 17}])
    assert sim["valid"]
    assert sim["legs"][0]["ticker"] == "CHFMM"  # original order kept in the output
    assert sim["goal_shortfall_delta"]["apartment_down_payment"] < 0


def test_rebalance_rejects_short_sale(snap):
    sim = simulate_rebalance(snap(), [{"ticker": "NVDA", "side": "sell", "quantity": 1000}])
    assert not sim["valid"] and "larger than the position" in sim["errors"][0]


def test_contribution_goal_first_and_within_amount(snap):
    s = snap("base", "2026-12-03")
    plan = plan_contribution(s, 2000)
    v = plan["variants"][0]
    assert v["buys_total_chf"] <= 2000
    assert v["allocations"][0]["bucket"] == "goal:apartment_down_payment"
    assert all(l["side"] == "buy" and l["ticker"] in s.policy.whitelist for l in v["legs"])
    assert plan["simulation"]["drift_delta_pp"] < 0
    assert plan["simulation"]["goal_shortfall_delta"]["apartment_down_payment"] < 0


def test_contribution_reserve_first(snap):
    plan = plan_contribution(snap("low_reserve", "2026-11-24"), 200)
    v = plan["variants"][0]
    assert v["allocations"][0]["bucket"] == "reserve" and v["legs"] == []
    plan2 = plan_contribution(snap("low_reserve", "2026-11-24"), 2000)
    buckets = [a["bucket"] for a in plan2["variants"][0]["allocations"]]
    assert buckets[0] == "reserve" and buckets[1].startswith("goal:")
    equity = [l for l in plan2["variants"][0]["legs"] if l["ticker"] not in ("CHFMM",)]
    assert sum(l["value_chf"] for l in equity) <= 2000 - 268.2 - 683.87 + 1e-6
