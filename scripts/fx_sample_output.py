"""在 FNiggaAgent 自己的環境裡呼叫它的 MCP 工具函式，用固定行情取代 Yahoo（不連外網）。

用法：uv run --project ../FNiggaAgent python scripts/fx_sample_output.py USDTWD EURTWD BADSYM
BAD 開頭的代號會模擬抓取失敗。
"""

import json
import sys

from hedge_data import core, server


def fake_series(sym: str, range_: str = "3mo", interval: str = "1d", client=None) -> dict:
    if sym.startswith("BAD"):
        raise ValueError(f"no data for {sym}")
    day = 1_700_000_000
    points = [(day + i * 86400, 32.0 + i * 0.01) for i in range(30)]
    return {"symbol": sym, "currency": "TWD", "exchange": "CCY", "points": points}


core.fetch_series = fake_series
print(json.dumps(server.get_market_summary(sys.argv[1:])))
