"""ERP → Strategy → Risk 正常流程：真的 ERP 報告一路走到 Risk 核准。

流程說明見 tests/pipeline.py。
"""

from __future__ import annotations

import pytest

from tests.conftest import validator
from tests.pipeline import ERP_REQUEST, TODAY_TAIPEI, Pipeline, failed_rules, risk_validate

pytestmark = pytest.mark.e2e


@pytest.fixture(scope="module")
def review_result(pipeline: Pipeline) -> dict:
    return pipeline.review(pipeline.baseline_request)


# ---- ERP → Strategy／Risk：ERP 真實輸出要符合兩邊的契約 ----


def test_erp_report_is_usable(pipeline: Pipeline) -> None:
    """Strategy 遇到非 COMPLETED／PASSED 會直接停止求解。"""
    report = pipeline.erp_report
    assert report["status"] == "COMPLETED"
    assert report["validation_status"] == "PASSED"
    assert report["as_of_date"] == TODAY_TAIPEI
    assert report["exposures"], "ERP 沒有任何曝險，後面測不到東西"


def test_erp_report_matches_erp_contract_snapshot(pipeline: Pipeline) -> None:
    errors = list(validator("erp", "exposure-report-v1").iter_errors(pipeline.erp_report))
    assert not errors, [e.message for e in errors]


def test_erp_report_matches_risk_v3_erp_schema(pipeline: Pipeline) -> None:
    """Risk 鎖定 ERP 原生格式 1.0.0；ERP 改格式時這裡先紅。"""
    risk_validate("v3_erp_report", pipeline.erp_report)


def test_erp_request_matches_risk_template(pipeline: Pipeline) -> None:
    """我們（Orchestrator）打 ERP 的參數要跟 Risk 規範包要求的一致。"""
    template = dict(pipeline.policy["erp_request_template"])
    assert template.pop("as_of_date") == "SET_BY_OPTIMIZATION"  # 由呼叫端填當天日期
    assert {k: v for k, v in ERP_REQUEST.items() if k != "as_of_date"} == template


# ---- Strategy → Risk ----


def test_strategy_solves_real_erp_report(pipeline: Pipeline) -> None:
    proposal = pipeline.baseline_request["proposal"]
    assert proposal["solve_status"] == "OPTIMAL", proposal.get("conflict_rule_ids")
    assert proposal["legs"]
    erp_keys = {
        f"{row['entity_id']}|{row['period']}|{row['currency']}"
        for row in pipeline.erp_report["exposures"]
    }
    assert {leg["exposure_key"] for leg in proposal["legs"]} <= erp_keys, "提案出現 ERP 沒有的部位"


def test_strategy_output_matches_risk_review_schema(pipeline: Pipeline) -> None:
    risk_validate("v3_review_request", pipeline.baseline_request)


def test_strategy_carries_erp_report_unchanged(pipeline: Pipeline) -> None:
    """Risk 用 erp_context 重驗 ERP；Strategy 不能改動報告內容。"""
    assert pipeline.baseline_request["erp_context"]["report"] == pipeline.erp_report


def test_strategy_binds_to_published_policy(pipeline: Pipeline) -> None:
    policy = pipeline.policy
    for key in ("policy_bundle_id", "policy_hash", "company_profile_hash"):
        assert pipeline.baseline_request[key] == policy[key], key


# ---- Risk 審查結果 ----


def test_risk_approves_strategy_proposal(review_result: dict) -> None:
    review = review_result["review"]
    assert review["decision"] == "APPROVE", failed_rules(review_result)
    assert not failed_rules(review_result)
    assert review["execution_allowed"] is False  # DEMO 只能送測，永遠不准真的下單


def test_risk_delivery_passed(review_result: dict) -> None:
    """Risk 核准後會回頭在本 repo 跑契約測試並重算；沒有接收證據不能算成功。"""
    delivery = review_result["delivery"]
    assert delivery is not None
    assert delivery["status"] == "PASSED", delivery.get("reason")
