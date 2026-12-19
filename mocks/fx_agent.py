"""假的 FX Agent：還沒有真的外匯 Agent，先依 ERP 報告的幣別／月份產生報價。

格式是 Risk v3 review request 的 `market` 區塊（TWD_PER_FOREIGN）。
即期價沿用 Risk_agent/examples/tw/phase1_input.json 的教學數字；遠期價等於即期價
（跟 Risk 自己的樣本一樣），只為了讓流程串得起來，不代表真實市場。
"""

from __future__ import annotations

SPOT_TWD = {"USD": "32.0000", "EUR": "35.0000", "JPY": "0.2200"}


def market_for(report: dict, snapshot_id: str = "MOCK-FX-E2E") -> dict:
    periods: dict[str, set[str]] = {}
    for row in report["exposures"]:
        periods.setdefault(row["currency"], set()).add(row["period"])
    return {
        "snapshot_id": snapshot_id,
        "as_of": report["generated_at"],
        "quote_convention": "TWD_PER_FOREIGN",
        "source": {"kind": "SYNTHETIC_DEMO", "reference": "mas-e2e-tests mocks/fx_agent.py"},
        "quotes": [
            {
                "currency": currency,
                "spot_twd": SPOT_TWD[currency],
                "forward_rates": [
                    {"period": p, "rate_twd": SPOT_TWD[currency]} for p in sorted(months)
                ],
            }
            for currency, months in sorted(periods.items())
        ],
    }


def empty_inventory(as_of: str) -> dict:
    """還沒有庫存／Execution Agent：明確宣告目前沒有既有避險合約。"""
    return {
        "as_of": as_of,
        "completeness": "CONFIRMED_COMPLETE",
        "cash_scope": "EXCLUDED",
        "existing_hedges": [],
        "source": {"kind": "SYNTHETIC_DEMO", "reference": "mas-e2e-tests: no existing hedges"},
    }
