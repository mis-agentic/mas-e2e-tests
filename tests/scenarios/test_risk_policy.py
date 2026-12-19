"""業務規則情境：拿真的 ERP 報告＋Strategy 提案，改一個部位的避險量再送 Risk。

避險上限是 Risk 的 INT_HEDGE_CAP：每個部位「既有＋新增避險本金 ≤ max_hedge_ratio × |淨曝險|」。
需要旁邊三個 Agent repo（見 tests/pipeline.py），CI 上沒有時會 skip。
"""

from __future__ import annotations

from decimal import ROUND_DOWN, Decimal

import pytest

from tests.pipeline import Pipeline, failed_rules

pytestmark = pytest.mark.scenario

TICK = Decimal("0.0001")  # 金額一律四位小數


def _hedge_cap_case(pipeline: Pipeline, label: str, extra: Decimal) -> tuple[dict, str, Decimal]:
    """挑最大的一個已避險部位，把它的避險總量設成「上限（四位小數無條件捨去）＋ extra」。"""
    request = pipeline.new_case(label)
    ratio = Decimal(pipeline.policy["limits"]["max_hedge_ratio"])
    exposures = {
        f"{r['entity_id']}|{r['period']}|{r['currency']}": abs(Decimal(r["net_exposure"]))
        for r in request["erp_context"]["report"]["exposures"]
    }
    legs = request["proposal"]["legs"]
    key = max({leg["exposure_key"] for leg in legs}, key=lambda k: exposures[k])
    mine = [leg for leg in legs if leg["exposure_key"] == key]
    target = (ratio * exposures[key]).quantize(TICK, rounding=ROUND_DOWN) + extra
    current = sum(Decimal(leg["notional"]) for leg in mine)
    # 等比例放大，最後一腿吸收四捨五入差，讓總量精確等於 target
    for leg in mine[:-1]:
        leg["notional"] = str((Decimal(leg["notional"]) * target / current).quantize(TICK))
    mine[-1]["notional"] = str(target - sum(Decimal(leg["notional"]) for leg in mine[:-1]))
    assert sum(Decimal(leg["notional"]) for leg in mine) == target
    return request, key, ratio * exposures[key]


def _hedge_cap_check(result: dict, key: str) -> dict:
    checks = [
        c for c in result["review"]["checks"]
        if c["rule_id"] == "INT_HEDGE_CAP" and c.get("field") == key
    ]  # fmt: skip
    assert len(checks) == 1, f"找不到 {key} 的 INT_HEDGE_CAP 檢查"
    return checks[0]


def test_hedge_ratio_above_80_percent_is_rejected(pipeline: Pipeline) -> None:
    """提案避險比例 > 曝險部位 80%（只多 0.0001）→ Risk 必須退回。"""
    request, key, cap = _hedge_cap_case(pipeline, "cap-over", TICK)
    result = pipeline.review(request)
    assert result["review"]["decision"] == "REJECT"
    assert _hedge_cap_check(result, key)["status"] == "FAIL", cap
    assert result["delivery"] is None


def test_hedge_ratio_exactly_80_percent_is_accepted(pipeline: Pipeline) -> None:
    """邊界值：剛好在上限（Risk 用 <=）這條規則要過。

    只看該部位的 INT_HEDGE_CAP；其他規則（剩餘曝險、單筆上限…）不在這個情境的範圍內。
    """
    request, key, cap = _hedge_cap_case(pipeline, "cap-exact", Decimal(0))
    result = pipeline.review(request)
    assert _hedge_cap_check(result, key)["status"] == "PASS", cap
    assert "INT_HEDGE_CAP" not in failed_rules(result)


def test_debate_loop_reaches_approval(pipeline: Pipeline) -> None:
    """Risk 退回（REOPTIMIZE）→ Strategy 同案升版 → Risk 核准。"""
    v1, _, _ = _hedge_cap_case(pipeline, "debate-ok", TICK)
    r1 = pipeline.review(v1)
    assert r1["review"]["required_action"] == "REOPTIMIZE", failed_rules(r1)

    done = pipeline.revise(v1, r1)
    assert done.returncode == 0, done.stderr
    v2 = done.request
    assert v2["proposal"]["version"] == 2
    for key in ("case_id", "context_hash"):
        assert v2[key] == v1[key], key
    assert v2["proposal"]["proposal_id"] == v1["proposal"]["proposal_id"]

    r2 = pipeline.review(v2)
    assert r2["review"]["decision"] == "APPROVE", failed_rules(r2)
    assert r2["review"]["review_attempt"] == 2
    assert r2["delivery"]["status"] == "PASSED", r2["delivery"].get("reason")


def test_debate_loop_terminates(pipeline: Pipeline) -> None:
    """Strategy ⇄ Risk 來回有上限，超過要停下並回報，不能無限迴圈。

    每一版都故意灌超過上限；到 Risk 的 max_review_attempts 時兩邊都要停。
    """
    maximum = pipeline.policy["calibration"]["max_review_attempts"]
    request, _, _ = _hedge_cap_case(pipeline, "debate-stop", TICK)
    for attempt in range(1, maximum + 1):
        result = pipeline.review(request)
        assert result["review"]["decision"] == "REJECT"
        assert result["review"]["review_attempt"] == attempt
        done = pipeline.revise(request, result)
        if attempt == maximum:
            assert result["review"]["required_action"] == "STOP_FOR_MANUAL_REVIEW"
            assert done.returncode == 3, "到上限了 Strategy 還在產生新版"
            assert "STOP_FOR_MANUAL_REVIEW" in done.stderr
            break
        assert done.returncode == 0, done.stderr
        request = done.request
        request["proposal"]["legs"][0]["notional"] = str(
            Decimal(request["proposal"]["legs"][0]["notional"]) * 2
        )  # 下一版也灌爆

    # Risk 也不再收這個案件
    request["proposal"]["version"] += 1
    closed = pipeline.review(request)
    assert closed["review"]["decision"] == "REJECT"
    assert "CASE_CLOSED" in failed_rules(closed)


@pytest.mark.skip(reason="等 Execution Agent API")
def test_execution_is_idempotent() -> None:
    """同一筆指令重送不會重複下單、重複拋帳。"""
