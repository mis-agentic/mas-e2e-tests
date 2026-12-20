"""FX → Strategy 的契約：Strategy 會把 `market` 原封不動放進送 Risk 的審查內容，
所以 FX 給的格式要符合 Risk 定義的 market schema。

後半段檢查真的 FX Agent（../FNiggaAgent）目前給什麼。標 xfail 的是已知缺口，
strict=True：FX 補上之後會變紅，提醒回來改測試。
"""

from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess

import pytest

from mocks.fx_agent import market_for
from tests.conftest import CONTRACTS, ROOT, validator

pytestmark = pytest.mark.contract

FX = ROOT.parent / "FNiggaAgent"
RISK_COMMON = ROOT.parent / "Risk_agent" / "schemas" / "v3_common.json"

REPORT = {
    "generated_at": "2026-12-01T00:00:00Z",
    "exposures": [
        {"currency": "USD", "period": "2027-01"},
        {"currency": "EUR", "period": "2027-02"},
        {"currency": "JPY", "period": "2027-01"},
    ],
}


def _errors(market: dict) -> list:
    return list(validator("fx", "market").iter_errors(market))


def test_snapshot_matches_risk_repo() -> None:
    if not RISK_COMMON.exists():
        pytest.skip("旁邊沒有 Risk_agent repo，略過漂移檢查")
    theirs = json.loads(RISK_COMMON.read_text(encoding="utf-8"))["$defs"]["market"]
    ours = json.loads((CONTRACTS / "fx" / "market.schema.json").read_text(encoding="utf-8"))
    ours.pop("$schema")
    assert ours == theirs, "Risk 的 market 格式已變更，執行 scripts/sync_contracts.py"


def test_mock_market_matches_contract() -> None:
    assert not _errors(market_for(REPORT))


@pytest.mark.parametrize(
    ("path", "bad_value"),
    [
        (("quote_convention",), "FOREIGN_PER_TWD"),
        (("source", "kind"), "YAHOO"),
        (("as_of",), "2026-12-01"),  # 只有日期，不是時間
        (("quotes", 0, "currency"), "CNY"),
        (("quotes", 0, "spot_twd"), 32.0),  # 要字串
        (("quotes", 0, "spot_twd"), "0.0000"),
        (("quotes", 0, "spot_twd"), "-32.0000"),
        (("quotes", 0, "forward_rates", 0, "period"), "2027-13"),
        (("quotes", 0, "forward_rates", 0, "rate_twd"), "3.2e1"),
    ],
)
def test_invalid_market_rejected(path: tuple, bad_value: object) -> None:
    market = copy.deepcopy(market_for(REPORT))
    node = market
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = bad_value
    assert _errors(market)


# ---- 真的 FX Agent 的輸出 ----


def _fx_output(*symbols: str) -> dict:
    if not FX.is_dir() or shutil.which("uv") is None:
        pytest.skip("旁邊沒有 FNiggaAgent repo，或找不到 uv")
    done = subprocess.run(
        ["uv", "run", "--frozen", "--project", ".", "python",
         str(ROOT / "scripts" / "fx_sample_output.py"), *symbols],
        cwd=FX, capture_output=True, text=True, timeout=300,
        env={k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"},
    )  # fmt: skip
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


def test_fx_output_has_provenance() -> None:
    out = _fx_output("USDTWD", "EURTWD", "JPYTWD")
    assert set(out) == {"data", "source", "fetched_at", "warnings"}
    assert [row["symbol"] for row in out["data"]] == ["USDTWD", "EURTWD", "JPYTWD"]
    assert all(row["last"] > 0 for row in out["data"])


def test_fx_failed_symbol_is_only_a_warning() -> None:
    """抓失敗的幣別不會丟錯，只是從 data 消失：接的人一定要自己檢查幣別齊不齊。"""
    out = _fx_output("USDTWD", "BADTWD")
    assert [row["symbol"] for row in out["data"]] == ["USDTWD"]
    assert any("BADTWD" in w for w in out["warnings"])


@pytest.mark.xfail(
    strict=True, raises=AssertionError, reason="FX 只給 last_date，Risk 需要報價時間（900 秒時效）"
)
def test_fx_quote_has_timestamp() -> None:
    row = _fx_output("USDTWD")["data"][0]
    assert "T" in (row.get("as_of") or row["last_date"])


@pytest.mark.xfail(
    strict=True, raises=AssertionError, reason="FX 沒有遠期匯率，Strategy 求解與 Risk 檢查都需要"
)
def test_fx_provides_forward_rates() -> None:
    assert "forward_rates" in _fx_output("USDTWD")["data"][0]
