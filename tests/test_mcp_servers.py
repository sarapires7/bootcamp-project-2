import asyncio
import os
import sys

from fastmcp import Client
from fastmcp.client.transports import StdioTransport

from sentinel import config


def _call(server: str, tool: str, args: dict, scenario: str = "base", date: str = "2026-11-24") -> dict:
    env = {"SENTINEL_DATE": date, "SENTINEL_SCENARIO": scenario, "SENTINEL_STATE_DIR": os.environ["SENTINEL_STATE_DIR"]}
    transport = StdioTransport(command=sys.executable, args=["-m", f"mcp_servers.{server}"], env=env, cwd=str(config.ROOT))

    async def go():
        async with Client(transport) as c:
            return (await c.call_tool(tool, args, raise_on_error=False)).structured_content

    return asyncio.run(go())


def test_market_prices_and_fault():
    ok = _call("market", "get_prices", {"tickers": ["NVDA"]})
    assert ok["prices"][0]["ticker"] == "NVDA" and ok["prices"][0]["stale"] is False
    down = _call("market", "get_prices", {"tickers": ["NVDA"]}, scenario="market_feed_down")
    assert down["error_code"] == "unavailable" and down["retryable"] is True


def test_swisslife_missing_cost():
    res = _call("swisslife", "get_fixed_costs", {}, scenario="missing_cost")
    assert res["missing"] == ["14_hausrat_mobiliar_de"]
    assert all(c["excerpt"] for c in res["contracts"] if not c["missing"])


def test_portfolio_plan_contribution():
    res = _call("portfolio", "plan_contribution", {"amount_chf": 2000}, date="2026-12-03")
    assert res["variants"][0]["buys_total_chf"] <= 2000
