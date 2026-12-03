"""ERP Agent 對外契約：不需啟動任何服務。

目的：讓 Strategy / Orchestrator 的負責人知道「ERP 給你的東西長這樣」，
ERP 改格式時這裡會先紅。
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from tests.conftest import CONTRACTS, validator

pytestmark = pytest.mark.contract

ERP_REPO_SCHEMAS = CONTRACTS.parent.parent / "erp-agent" / "docs" / "schemas"
SCHEMAS = ["exposure-report-v1", "mas-task-v1", "mas-result-v1"]

VALID_TASK = {
    "task_id": "e2e-task-001",
    "source_agent": "orchestrator",
    "target_agent": "erp_agent",
    "action": "analyze_fx_exposure",
    "parameters": {
        "entity_ids": ["TW01"],
        "as_of_date": "2026-11-27",
        "horizon_months": 6,
        "currencies": ["USD"],
        "scenario": "fixture_only",
    },
}

VALID_REPORT = {
    "schema_version": "1.0.0",
    "run_id": "00000000-0000-4000-8000-000000000001",
    "status": "COMPLETED",
    "validation_status": "PASSED",
    "as_of_date": "2026-11-27",
    "generated_at": "2026-11-27T00:00:00Z",
    "horizon_months": 6,
    "existing_hedges_included": False,
    "exposures": [
        {
            "entity_id": "TW01",
            "functional_currency": "TWD",
            "currency": "USD",
            "period": "2027-01",
            "ar_open": "1400000.0000",
            "ap_open": "1000000.0000",
            "net_exposure": "400000.0000",
            "direction": "NET_INFLOW",
            "source_ar_count": 1,
            "source_ap_count": 1,
        }
    ],
    "overdue_summary": [],
    "data_quality_issues": [],
    "provenance": {
        "source_system": "erp_demo",
        "data_version": "fixture",
        "input_hash": "sha256:" + "0" * 64,
        "source_entity_count": 1,
        "source_ar_count": 1,
        "source_ap_count": 1,
        "source_allocation_count": 0,
    },
}


@pytest.mark.parametrize("name", SCHEMAS)
def test_schema_is_valid_json_schema(name: str) -> None:
    validator("erp", name)  # check_schema 失敗會直接丟例外


@pytest.mark.parametrize("name", SCHEMAS)
def test_snapshot_matches_erp_repo(name: str) -> None:
    """contracts/erp 是快照；ERP repo 改了 schema 但沒同步時提醒。"""
    upstream = ERP_REPO_SCHEMAS / f"{name}.schema.json"
    if not upstream.exists():
        pytest.skip("旁邊沒有 erp-agent repo，略過漂移檢查")
    ours = json.loads((CONTRACTS / "erp" / f"{name}.schema.json").read_text(encoding="utf-8"))
    theirs = json.loads(Path(upstream).read_text(encoding="utf-8"))
    assert ours == theirs, "ERP 契約已變更，執行 uv run python scripts/sync_contracts.py 後檢查差異"


def test_valid_task_accepted() -> None:
    assert not list(validator("erp", "mas-task-v1").iter_errors(VALID_TASK))


@pytest.mark.parametrize(
    ("path", "bad_value"),
    [
        (("target_agent",), "risk_agent"),
        (("action",), "delete_everything"),
        (("parameters", "horizon_months"), 7),  # 只允許 3~6 個月
        (("parameters", "currencies"), ["usd"]),  # 幣別要大寫 ISO
        (("parameters", "scenario"), "unknown"),
    ],
)
def test_invalid_task_rejected(path: tuple[str, ...], bad_value: object) -> None:
    task = copy.deepcopy(VALID_TASK)
    node = task
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = bad_value
    assert list(validator("erp", "mas-task-v1").iter_errors(task))


def test_valid_report_accepted() -> None:
    assert not list(validator("erp", "exposure-report-v1").iter_errors(VALID_REPORT))


@pytest.mark.parametrize("amount", ["400000", "400000.00", "4e5", "400,000.0000"])
def test_amount_must_be_four_decimal_string(amount: str) -> None:
    """金額一律四位小數字串，Strategy 不能收到 float 或其他格式。"""
    report = copy.deepcopy(VALID_REPORT)
    report["exposures"][0]["net_exposure"] = amount
    assert list(validator("erp", "exposure-report-v1").iter_errors(report))


def test_result_envelope_wraps_report() -> None:
    envelope = {
        "task_id": VALID_TASK["task_id"],
        "status": "COMPLETED",
        "run_id": VALID_REPORT["run_id"],
        "result": VALID_REPORT,
    }
    assert not list(validator("erp", "mas-result-v1").iter_errors(envelope))
