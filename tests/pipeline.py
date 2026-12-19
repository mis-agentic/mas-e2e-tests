"""ERP → Strategy → Risk 串接的共用流程：三個 Agent 都走自己的公開入口，彼此只交換 JSON 檔。

    Risk publish-rules ──policy──┐
    ERP /v1/exposures/analyze ───┼─→ Strategy ──review_request──→ Risk review-and-dispatch
    mocks/fx_agent（市場、庫存）─┘

不需要 docker 或 .env：
- ERP 在 ../erp-agent 自己的 .venv 裡建暫存 SQLite 跑（scripts/erp_export_report.py）
- Strategy 與 Risk 在本 repo 的環境跑（pyproject 的 agents group）
- Risk 只准把 DB 與輸出放在 Risk_agent/ 內，所以產物在 Risk_agent/artifacts/mas-e2e/<run>/。
  全部通過就刪掉；有失敗或設 MAS_E2E_KEEP=1 會保留，方便查。

注意：Risk 只接受「台北時間今天」的 ERP 截至日（max_erp_age_days=1），所以 as_of_date 用今天。
"""

from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from functools import cached_property
from pathlib import Path
from uuid import uuid4

import pytest

from mocks.fx_agent import empty_inventory, market_for

ROOT = Path(__file__).resolve().parent.parent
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


def run(cmd: list[str], cwd: Path, env: dict[str, str] | None = None) -> str:
    done = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, (
        f"{' '.join(cmd[:4])} 失敗（exit {done.returncode}）\n"
        f"stdout:\n{done.stdout[-2000:]}\nstderr:\n{done.stderr[-2000:]}"
    )
    return done.stdout


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write(path: Path, value: dict) -> Path:
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    return path


def _risk_module():
    if str(RISK) not in sys.path:
        sys.path.insert(0, str(RISK))
    from risk_agent import contracts, v3_utils

    return contracts, v3_utils


def risk_validate(schema: str, value: dict) -> None:
    """用 Risk 自己的 validate（會解 v3_common.json 的 $ref）。"""
    _risk_module()[0].validate(schema, value)


def rehash(request: dict) -> dict:
    """改了計算依據後，用 Risk 的演算法重算 context_hash（模擬「誠實地」送新資料）。"""
    request["context_hash"] = _risk_module()[1].context_hash(request)
    return request


def failed_rules(result: dict) -> set[str]:
    return {c["rule_id"] for c in result["review"]["checks"] if c["status"] == "FAIL"}


class Pipeline:
    """一次 pytest session 共用一份 ERP 報告與 Risk 規範包；每個案件各自送審。"""

    def __init__(self, workdir: Path) -> None:
        self.workdir = workdir
        self.run_id = workdir.name
        # publish 與 review 必須共用同一個 Risk DB
        self.risk_env = {**os.environ, "RISK_DATABASE_URL": f"sqlite:///{workdir / 'risk.sqlite'}"}
        self._seq = 0

    def _name(self, prefix: str) -> str:
        self._seq += 1
        return f"{prefix}-{self._seq:02d}"

    def case_id(self, label: str) -> str:
        return f"E2E-{self.run_id}-{label}"[:100]

    @cached_property
    def erp_report(self) -> dict:
        out = self.workdir / "erp_report.json"
        run(
            ["uv", "run", "--project", ".", "python", str(ROOT / "scripts/erp_export_report.py"),
             "--output", str(out), "--request", json.dumps(ERP_REQUEST),
             "--idempotency-key", self.run_id],
            cwd=ERP,
            env={k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"},
        )  # fmt: skip
        return read(out)

    @cached_property
    def policy_path(self) -> Path:
        out = self.workdir / "policy.json"
        run(
            [sys.executable, "-m", "risk_agent", "publish-rules", "--mode", "offline",
             "--output", str(out)],
            cwd=RISK,
            env=self.risk_env,
        )  # fmt: skip
        package = read(out)
        assert "policy_bundle_id" in package, f"Risk 沒發布規範包：{package}"
        return out

    @property
    def policy(self) -> dict:
        return read(self.policy_path)

    def strategy_input(self, report: dict | None = None) -> dict:
        report = copy.deepcopy(report or self.erp_report)  # 別讓測試改到共用的報告
        return {
            "erp_context": {
                "request": ERP_REQUEST,
                "idempotency_key": self.run_id,
                "report": report,
            },
            "market": market_for(report, snapshot_id=f"MOCK-FX-{self.run_id}"),
            "inventory": empty_inventory(report["generated_at"]),
        }

    def solve(self, data: dict, label: str, extra: list[str] | None = None) -> dict:
        """呼叫 Strategy CLI；Strategy 拒絕求解時 run() 會 assert 失敗。"""
        return read(self.solve_path(data, label, extra))

    def solve_path(self, data: dict, label: str, extra: list[str] | None = None) -> Path:
        name = self._name("strategy")
        source = write(self.workdir / f"{name}-input.json", data)
        out = self.workdir / f"{name}-request.json"
        run(
            [sys.executable, "-m", "strategy", "--policy", str(self.policy_path),
             "--input", str(source), "--output", str(out), "--case-id", self.case_id(label),
             *(extra or [])],
            cwd=STRATEGY,
        )  # fmt: skip
        return out

    def revise(self, previous: dict, result: dict) -> subprocess.CompletedProcess[str]:
        """Strategy 依 Risk 退回結果升版（--revise）。成功時 .request 是新版；exit 3 代表拒絕。"""
        if not (STRATEGY / "strategy" / "revise.py").is_file():
            pytest.skip("Strategy 還沒有 --revise（Optimization-Strategy-Agent PR #1）")
        name = self._name("revise")
        prev = write(self.workdir / f"{name}-previous.json", previous)
        res = write(self.workdir / f"{name}-review.json", result)
        out = self.workdir / f"{name}-request.json"
        done = subprocess.run(
            [sys.executable, "-m", "strategy", "--policy", str(self.policy_path),
             "--revise", str(prev), "--review", str(res), "--output", str(out)],
            cwd=STRATEGY, capture_output=True, text=True, timeout=300,
        )  # fmt: skip
        done.request = read(out) if done.returncode == 0 else None  # type: ignore[attr-defined]
        return done

    def strategy_refuses(self, data: dict) -> subprocess.CompletedProcess[str]:
        name = self._name("strategy")
        source = write(self.workdir / f"{name}-input.json", data)
        return subprocess.run(
            [sys.executable, "-m", "strategy", "--policy", str(self.policy_path),
             "--input", str(source), "--output", str(self.workdir / f"{name}-request.json")],
            cwd=STRATEGY, capture_output=True, text=True, timeout=300,
        )  # fmt: skip

    def review(self, request: dict) -> dict:
        name = self._name("risk")
        source = write(self.workdir / f"{name}-request.json", request)
        out = self.workdir / f"{name}-result.json"
        run(
            [sys.executable, "-m", "risk_agent", "review-and-dispatch", "--mode", "offline",
             "--input", str(source), "--output", str(out)],
            cwd=RISK,
            env=self.risk_env,
        )  # fmt: skip
        return read(out)

    def risk_refuses(self, request: dict) -> subprocess.CompletedProcess[str]:
        """Risk 在輸入驗證就拒收（schema 不合）時不會產生審查結果，CLI 以非 0 結束。"""
        name = self._name("risk")
        source = write(self.workdir / f"{name}-request.json", request)
        return subprocess.run(
            [sys.executable, "-m", "risk_agent", "review-and-dispatch", "--mode", "offline",
             "--input", str(source), "--output", str(self.workdir / f"{name}-result.json")],
            cwd=RISK, env=self.risk_env, capture_output=True, text=True, timeout=300,
        )  # fmt: skip

    @cached_property
    def baseline_request(self) -> dict:
        return self.solve(self.strategy_input(), "baseline")

    def new_case(self, label: str) -> dict:
        """拿 baseline 提案開新案件，讓每個負面情境互不影響（Risk 同案同版改內容會拒絕）。"""
        request = copy.deepcopy(self.baseline_request)
        request["case_id"] = self.case_id(label)
        request["proposal"]["proposal_id"] = f"opt-{request['case_id']}"
        return request


@pytest.fixture(scope="session")
def pipeline(request: pytest.FixtureRequest) -> Iterator[Pipeline]:
    missing = [p.name for p in (ERP, STRATEGY, RISK) if not p.is_dir()]
    if missing:
        pytest.skip(f"旁邊沒有 {', '.join(missing)} repo")
    if not (ERP / ".venv").is_dir() or shutil.which("uv") is None:
        pytest.skip("erp-agent 還沒 uv sync，或找不到 uv")
    workdir = RISK / "artifacts" / "mas-e2e" / uuid4().hex[:12]
    workdir.mkdir(parents=True)
    yield Pipeline(workdir)
    if request.session.testsfailed or os.getenv("MAS_E2E_KEEP"):
        print(f"\n保留串接產物：{workdir}")
        return
    shutil.rmtree(workdir, ignore_errors=True)
    # Risk 核准後的送測包放在 artifacts/outbox/<case_id>/
    for outbox in (RISK / "artifacts" / "outbox").glob(f"E2E-{workdir.name}-*"):
        shutil.rmtree(outbox, ignore_errors=True)
