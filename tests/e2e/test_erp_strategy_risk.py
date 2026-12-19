"""ERP → Strategy → Risk 串接：三個 Agent 都用自己的公開入口，彼此只交換 JSON 檔。

    Risk publish-rules ──policy──┐
    ERP /v1/exposures/analyze ───┼─→ Strategy ──review_request──→ Risk review-and-dispatch
    mocks/fx_agent（市場、庫存）─┘

不需要 docker 或 .env：
- ERP 在 ../erp-agent 自己的 .venv 裡建暫存 SQLite 跑（scripts/erp_export_report.py）
- Strategy 與 Risk 在本 repo 的環境跑（pyproject 的 agents group）
- Risk 只准把 DB 與輸出放在 Risk_agent/ 內，所以產物在 Risk_agent/artifacts/mas-e2e/（已 gitignore）

注意：Risk 只接受「台北時間今天」的 ERP 截至日（max_erp_age_days=1），所以 as_of_date 用今天。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import pytest

from mocks.fx_agent import empty_inventory, market_for
from tests.conftest import ROOT, validator

pytestmark = pytest.mark.e2e

AGENTS = ROOT.parent
ERP = AGENTS / "erp-agent"
STRATEGY = AGENTS / "Optimization-Strategy-Agent"
RISK = AGENTS / "Risk_agent"

TODAY_TAIPEI = datetime.now(timezone(timedelta(hours=8))).date().isoformat()
# Risk policy_package.erp_request_template 規定的查詢範圍
ERP_REQUEST = {
    "entity_ids": ["TW01"],
    "as_of_date": TODAY_TAIPEI,
    "horizon_months": 6,
    "currencies": None,
    "include_overdue_summary": True,
    "scenario": "baseline",
}


def _require_repos() -> None:
    missing = [p.name for p in (ERP, STRATEGY, RISK) if not p.is_dir()]
    if missing:
        pytest.skip(f"旁邊沒有 {', '.join(missing)} repo")
    if not (ERP / ".venv").is_dir() or shutil.which("uv") is None:
        pytest.skip("erp-agent 還沒 uv sync，或找不到 uv")


def _run(cmd: list[str], cwd: Path, env: dict[str, str] | None = None) -> str:
    done = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, (
        f"{' '.join(cmd[:4])} 失敗（exit {done.returncode}）\n"
        f"stdout:\n{done.stdout[-2000:]}\nstderr:\n{done.stderr[-2000:]}"
    )
    return done.stdout


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _risk_validate(schema: str, value: dict) -> None:
    """用 Risk 自己的 validate（會解 v3_common.json 的 $ref）。"""
    if str(RISK) not in sys.path:
        sys.path.insert(0, str(RISK))
    from risk_agent.contracts import validate

    validate(schema, value)


@pytest.fixture(scope="module")
def workdir() -> Path:
    _require_repos()
    path = RISK / "artifacts" / "mas-e2e" / uuid4().hex[:12]
    path.mkdir(parents=True)
    return path


@pytest.fixture(scope="module")
def risk_env(workdir: Path) -> dict[str, str]:
    # publish 與 review 必須共用同一個 Risk DB
    return {**os.environ, "RISK_DATABASE_URL": f"sqlite:///{workdir / 'risk.sqlite'}"}


@pytest.fixture(scope="module")
def erp_report(workdir: Path) -> dict:
    out = workdir / "erp_report.json"
    _run(
        [
            "uv",
            "run",
            "--project",
            ".",
            "python",
            str(ROOT / "scripts" / "erp_export_report.py"),
            "--output",
            str(out),
            "--request",
            json.dumps(ERP_REQUEST),
            "--idempotency-key",
            workdir.name,
        ],
        cwd=ERP,
        env={k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"},
    )
    return _read(out)


@pytest.fixture(scope="module")
def policy(workdir: Path, risk_env: dict[str, str]) -> dict:
    out = workdir / "policy.json"
    _run(
        [
            sys.executable,
            "-m",
            "risk_agent",
            "publish-rules",
            "--mode",
            "offline",
            "--output",
            str(out),
        ],
        cwd=RISK,
        env=risk_env,
    )
    package = _read(out)
    assert "policy_bundle_id" in package, f"Risk 沒發布規範包：{package}"
    return package


@pytest.fixture(scope="module")
def review_request(workdir: Path, erp_report: dict, policy: dict) -> dict:
    data = {
        "erp_context": {
            "request": ERP_REQUEST,
            "idempotency_key": workdir.name,
            "report": erp_report,
        },
        "market": market_for(erp_report, snapshot_id=f"MOCK-FX-{workdir.name}"),
        "inventory": empty_inventory(erp_report["generated_at"]),
    }
    (workdir / "strategy_input.json").write_text(json.dumps(data, ensure_ascii=False), "utf-8")
    out = workdir / "review_request.json"
    _run(
        [
            sys.executable,
            "-m",
            "strategy",
            "--policy",
            str(workdir / "policy.json"),
            "--input",
            str(workdir / "strategy_input.json"),
            "--output",
            str(out),
            "--case-id",
            f"E2E-{workdir.name}",
        ],
        cwd=STRATEGY,
    )
    return _read(out)


@pytest.fixture(scope="module")
def review_result(workdir: Path, review_request: dict, risk_env: dict[str, str]) -> dict:
    out = workdir / "review_result.json"
    _run(
        [
            sys.executable,
            "-m",
            "risk_agent",
            "review-and-dispatch",
            "--mode",
            "offline",
            "--input",
            str(workdir / "review_request.json"),
            "--output",
            str(out),
        ],
        cwd=RISK,
        env=risk_env,
    )
    return _read(out)


# ---- ERP → Strategy／Risk：ERP 真實輸出要符合兩邊的契約 ----


def test_erp_report_is_usable(erp_report: dict) -> None:
    """Strategy 遇到非 COMPLETED／PASSED 會直接停止求解。"""
    assert erp_report["status"] == "COMPLETED"
    assert erp_report["validation_status"] == "PASSED"
    assert erp_report["as_of_date"] == TODAY_TAIPEI
    assert erp_report["exposures"], "ERP 沒有任何曝險，後面測不到東西"


def test_erp_report_matches_erp_contract_snapshot(erp_report: dict) -> None:
    errors = list(validator("erp", "exposure-report-v1").iter_errors(erp_report))
    assert not errors, [e.message for e in errors]


def test_erp_report_matches_risk_v3_erp_schema(erp_report: dict) -> None:
    """Risk 鎖定 ERP 原生格式 1.0.0；ERP 改格式時這裡先紅。"""
    _risk_validate("v3_erp_report", erp_report)


def test_erp_request_matches_risk_template(policy: dict) -> None:
    """我們（Orchestrator）打 ERP 的參數要跟 Risk 規範包要求的一致。"""
    template = dict(policy["erp_request_template"])
    assert template.pop("as_of_date") == "SET_BY_OPTIMIZATION"  # 由呼叫端填當天日期
    assert {k: v for k, v in ERP_REQUEST.items() if k != "as_of_date"} == template


# ---- Strategy → Risk ----


def test_strategy_solves_real_erp_report(review_request: dict, erp_report: dict) -> None:
    proposal = review_request["proposal"]
    assert proposal["solve_status"] == "OPTIMAL", proposal.get("conflict_rule_ids")
    assert proposal["legs"]
    erp_keys = {
        f"{row['entity_id']}|{row['period']}|{row['currency']}" for row in erp_report["exposures"]
    }
    assert {leg["exposure_key"] for leg in proposal["legs"]} <= erp_keys, "提案出現 ERP 沒有的部位"


def test_strategy_output_matches_risk_review_schema(review_request: dict) -> None:
    _risk_validate("v3_review_request", review_request)


def test_strategy_carries_erp_report_unchanged(review_request: dict, erp_report: dict) -> None:
    """Risk 用 erp_context 重驗 ERP；Strategy 不能改動報告內容。"""
    assert review_request["erp_context"]["report"] == erp_report


def test_strategy_binds_to_published_policy(review_request: dict, policy: dict) -> None:
    for key in ("policy_bundle_id", "policy_hash", "company_profile_hash"):
        assert review_request[key] == policy[key], key


# ---- Risk 審查結果 ----


def test_risk_approves_strategy_proposal(review_result: dict) -> None:
    review = review_result["review"]
    failed = [
        (c["rule_id"], c.get("actual"), c.get("limit"))
        for c in review["checks"]
        if c["status"] == "FAIL"
    ]
    assert review["decision"] == "APPROVE", failed
    assert not failed
    assert review["execution_allowed"] is False  # DEMO 只能送測，永遠不准真的下單


def test_risk_delivery_passed(review_result: dict) -> None:
    """Risk 核准後會回頭在本 repo 跑契約測試並重算；沒有接收證據不能算成功。"""
    delivery = review_result["delivery"]
    assert delivery is not None
    assert delivery["status"] == "PASSED", delivery.get("reason")
