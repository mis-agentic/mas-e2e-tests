"""對真的在跑的 ERP Agent 打 API。

先在 ../erp-agent 執行 docker compose up -d --build，
再把 .env 的 ERP_API_URL / ERP_API_KEY 填好。沒填會 skip。
"""

from __future__ import annotations

import uuid

import httpx
import pytest

from tests.conftest import validator

pytestmark = pytest.mark.e2e

FIXTURE_REQUEST = {
    "entity_ids": ["TW01"],
    "as_of_date": "2026-11-27",
    "horizon_months": 6,
    "currencies": ["USD"],
    "include_overdue_summary": True,
    "scenario": "fixture_only",
}


def analyze(client: httpx.Client, body: dict, idem_key: str) -> httpx.Response:
    return client.post("/v1/exposures/analyze", json=body, headers={"Idempotency-Key": idem_key})


def test_healthz(erp_client: httpx.Client) -> None:
    assert erp_client.get("/healthz").status_code == 200


def test_fixture_only_golden_value(erp_client: httpx.Client) -> None:
    resp = analyze(erp_client, FIXTURE_REQUEST, f"e2e-{uuid.uuid4()}")
    assert resp.status_code == 200, resp.text
    report = resp.json()
    assert not list(validator("erp", "exposure-report-v1").iter_errors(report))

    usd_jan = [
        e for e in report["exposures"] if e["currency"] == "USD" and e["period"] == "2027-01"
    ]
    assert usd_jan, "fixture_only 應該要有 USD 2027-01 的曝險"
    assert usd_jan[0]["net_exposure"] == "400000.0000"
    assert usd_jan[0]["direction"] == "NET_INFLOW"


def test_idempotency_replay_returns_same_run(erp_client: httpx.Client) -> None:
    key = f"e2e-{uuid.uuid4()}"
    first = analyze(erp_client, FIXTURE_REQUEST, key).json()
    second = analyze(erp_client, FIXTURE_REQUEST, key).json()
    assert first["run_id"] == second["run_id"]


def test_idempotency_conflict(erp_client: httpx.Client) -> None:
    key = f"e2e-{uuid.uuid4()}"
    analyze(erp_client, FIXTURE_REQUEST, key)
    changed = {**FIXTURE_REQUEST, "horizon_months": 3}
    assert analyze(erp_client, changed, key).status_code == 409


def test_missing_api_key_is_401(erp_client: httpx.Client) -> None:
    resp = httpx.post(
        f"{erp_client.base_url}/v1/exposures/analyze", json=FIXTURE_REQUEST, timeout=30
    )
    assert resp.status_code == 401
