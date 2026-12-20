"""FX → Strategy → Risk：市場資料有問題時要被擋下來。

FX Agent 還沒接上，這裡拿 mocks/fx_agent.py 的報價改壞一個地方。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from tests.pipeline import Pipeline, failed_rules, rehash

pytestmark = pytest.mark.e2e


def _rejected(pipeline: Pipeline, request: dict, rule: str) -> None:
    result = pipeline.review(rehash(request))
    assert result["review"]["decision"] == "REJECT"
    assert rule in failed_rules(result), failed_rules(result)
    assert result["delivery"] is None


@pytest.mark.parametrize(("label", "offset"), [("stale", -901), ("weekend", -172800),
                                               ("future", 600)])  # fmt: skip
def test_risk_rejects_quote_time(pipeline: Pipeline, label: str, offset: int) -> None:
    """超過 900 秒（含週末沒開市的舊價）或時間在未來的報價。"""
    request = pipeline.new_case(f"fx-{label}")
    stamp = datetime.now(UTC) + timedelta(seconds=offset)
    request["market"]["as_of"] = stamp.isoformat(timespec="seconds")
    _rejected(pipeline, request, "MARKET_TIME")


def test_risk_rejects_missing_currency(pipeline: Pipeline) -> None:
    request = pipeline.new_case("fx-currency")
    request["market"]["quotes"].pop()
    _rejected(pipeline, request, "INPUT_SEMANTICS")


def test_risk_rejects_missing_forward_period(pipeline: Pipeline) -> None:
    request = pipeline.new_case("fx-period")
    request["market"]["quotes"][0]["forward_rates"].pop()
    _rejected(pipeline, request, "INPUT_SEMANTICS")


def test_risk_rejects_duplicate_currency(pipeline: Pipeline) -> None:
    request = pipeline.new_case("fx-dup")
    quotes = request["market"]["quotes"]
    quotes[-1] = quotes[0]
    _rejected(pipeline, request, "INPUT_SEMANTICS")


@pytest.mark.parametrize("missing", ["currency", "period"])
def test_strategy_refuses_incomplete_market(pipeline: Pipeline, missing: str) -> None:
    data = pipeline.strategy_input()
    quotes = data["market"]["quotes"]
    if missing == "currency":
        quotes.pop()
    else:
        quotes[0]["forward_rates"].pop()
    assert pipeline.strategy_refuses(data).returncode != 0


@pytest.mark.xfail(
    strict=True, raises=AssertionError, reason="目前沒有任何一關檢查匯率方向／合理範圍"
)
def test_inverted_quote_is_not_approved(pipeline: Pipeline) -> None:
    """FX 把 USD 報成「1 TWD = 幾 USD」（即期、遠期一起反過來）不應該被核准。"""
    data = pipeline.strategy_input()
    usd = next(q for q in data["market"]["quotes"] if q["currency"] == "USD")
    inverted = str((1 / Decimal(usd["spot_twd"])).quantize(Decimal("0.00000001")))
    usd["spot_twd"] = inverted
    for forward in usd["forward_rates"]:
        forward["rate_twd"] = inverted
    result = pipeline.review(pipeline.solve(data, "fx-inverted"))
    assert result["review"]["decision"] != "APPROVE"
