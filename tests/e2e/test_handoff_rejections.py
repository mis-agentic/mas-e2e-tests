"""交接出錯時要被擋下來：上游給壞資料，下游必須拒絕，而不是默默算下去。

每個情境都從 baseline（真的 ERP 報告＋Strategy 提案）改一個地方，再送給下一個 Agent。
"""

from __future__ import annotations

import copy
from datetime import date, timedelta

import pytest

from tests.pipeline import Pipeline, failed_rules, rehash

pytestmark = pytest.mark.e2e


def _rejected_by(pipeline: Pipeline, request: dict, rule: str) -> dict:
    result = pipeline.review(request)
    assert result["review"]["decision"] == "REJECT"
    assert rule in failed_rules(result), failed_rules(result)
    assert result["delivery"] is None, "被退回的案件不能產生送測包"
    return result


# ---- ERP → Strategy ----


@pytest.mark.parametrize(
    ("status", "validation_status"),
    [("PARTIAL", "PASSED"), ("FAILED", "FAILED"), ("COMPLETED", "FAILED")],
)
def test_strategy_refuses_unvalidated_erp_report(
    pipeline: Pipeline, status: str, validation_status: str
) -> None:
    data = pipeline.strategy_input()
    data["erp_context"]["report"].update(status=status, validation_status=validation_status)
    done = pipeline.strategy_refuses(data)
    assert done.returncode != 0
    assert "ERP 報表未通過驗證" in done.stderr


def test_strategy_refuses_unconfirmed_inventory(pipeline: Pipeline) -> None:
    """庫存不確定時不能當成「沒有既有避險」去求解，否則會重複避險。"""
    data = pipeline.strategy_input()
    data["inventory"]["completeness"] = "UNKNOWN"
    done = pipeline.strategy_refuses(data)
    assert done.returncode != 0
    assert "避險庫存未確認完整" in done.stderr


# ---- Strategy → Risk：計算依據 ----


def test_risk_detects_erp_report_tampered_after_solve(pipeline: Pipeline) -> None:
    """Strategy 求解後 ERP 數字被改、context_hash 沒跟著變 → Risk 要發現。"""
    request = pipeline.new_case("tampered")
    row = request["erp_context"]["report"]["exposures"][0]
    row["net_exposure"] = "1.0000"
    _rejected_by(pipeline, request, "CONTEXT_HASH")


def test_risk_rejects_stale_erp_report(pipeline: Pipeline) -> None:
    """ERP 截至日超過一天（台北日期），就算 hash 誠實重算也要退回重抓。"""
    request = pipeline.new_case("stale")
    old = date.fromisoformat(request["erp_context"]["request"]["as_of_date"]) - timedelta(days=3)
    request["erp_context"]["request"]["as_of_date"] = old.isoformat()
    request["erp_context"]["report"]["as_of_date"] = old.isoformat()
    result = _rejected_by(pipeline, rehash(request), "ERP_DATE")
    assert result["review"]["required_action"] == "REBUILD_CONTEXT"


def test_risk_rejects_erp_scope_outside_template(pipeline: Pipeline) -> None:
    """Orchestrator 若只查部分幣別，分母會變小、避險比例被灌水 → Risk 要拒絕。"""
    request = pipeline.new_case("scope")
    request["erp_context"]["request"]["currencies"] = ["USD"]
    done = pipeline.risk_refuses(rehash(request))
    assert done.returncode != 0  # Risk 的 schema 規定 currencies 只能是 null，輸入驗證就拒收
    assert '"status": "ERROR"' in done.stdout


def test_risk_rejects_proposal_on_other_market_snapshot(pipeline: Pipeline) -> None:
    request = pipeline.new_case("snapshot")
    request["proposal"]["market_snapshot_id"] = "SOME-OTHER-SNAPSHOT"
    _rejected_by(pipeline, request, "MARKET_BINDING")


# ---- Strategy → Risk：提案內容 ----


@pytest.mark.parametrize("fee", ["0.0000", "1.0000", "999999.0000"])
def test_risk_rejects_fee_not_from_risk_schedule(pipeline: Pipeline, fee: str) -> None:
    """手續費必須精確等於 Risk 發布的費率表：低報、高報、填 0 都擋。"""
    request = pipeline.new_case(f"fee-{fee.split('.')[0]}")
    request["proposal"]["legs"][0]["fee_twd"] = fee
    result = _rejected_by(pipeline, request, "FEE_VERIFICATION")
    assert result["review"]["metrics"] is None


def test_risk_rejects_leg_without_erp_exposure(pipeline: Pipeline) -> None:
    """提案出現 ERP 沒有的部位（例如 horizon 外的月份）→ 不能核准。"""
    request = pipeline.new_case("leg-scope")
    leg = copy.deepcopy(request["proposal"]["legs"][0])
    entity = leg["exposure_key"].split("|")[0]
    leg.update(
        trade_id="NEW-OUT-OF-SCOPE",
        period="2030-01",
        exposure_key=f"{entity}|2030-01|{leg['currency']}",
    )
    request["proposal"]["legs"].append(leg)
    result = pipeline.review(request)
    assert result["review"]["decision"] == "REJECT", failed_rules(result)
