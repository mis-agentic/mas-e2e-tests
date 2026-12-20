# mas-e2e-tests

企業跨國資金與外匯避險 Multi-Agent System 的**跨 Agent 測試**。
各 Agent 自己的單元測試留在各自 repo；這裡只測 Agent 之間的契約與整條流程。

## 資料夾配置

本 repo 要跟其他 Agent repo 放在同一層：

```
agentic_course/
├── erp-agent/
├── Optimization-Strategy-Agent/
├── Risk_agent/
└── mas-e2e-tests/   ← 這裡
```

## 測試分類

| 目錄 | marker | 需要服務？ | 內容 |
| --- | --- | --- | --- |
| `tests/contract/` | `contract` | 否 | 各 Agent 輸入／輸出是否符合 `contracts/` 的 JSON Schema |
| `tests/e2e/` | `e2e` | 是 | 對真的在跑的 Agent 打 API、走完整流程 |
| `tests/scenarios/` | `scenario` | 視情況 | 避險上限 80%、辯論退回、重送不重複拋帳 |
| `tests/eval/` | `eval` | 是（會呼叫 LLM） | Agent 行為穩定度 |

## 執行

```bash
uv sync
uv run pytest -m contract          # 離線契約測試
cp .env.example .env               # 填 ERP_API_URL / ERP_API_KEY
uv run pytest -m e2e               # 需先在 ../erp-agent 跑 docker compose up
uv run pytest                      # 全部（沒設定的會 skip）
```

ERP → Strategy → Risk 串接（不需 docker／.env，約 15 秒）：

```bash
(cd ../erp-agent && uv sync)       # 第一次要先裝 ERP 的環境
uv run pytest tests/e2e tests/scenarios -v
```

| 檔案 | 內容 |
| --- | --- |
| `tests/pipeline.py` | 共用流程：一次 session 產一份真的 ERP 報告與 Risk 規範包 |
| `tests/e2e/test_erp_strategy_risk.py` | 正常流程走到 Risk 核准、送測通過 |
| `tests/contract/test_fx_contract.py` | FX 要給的 `market` 格式；真的 FX Agent（`../FNiggaAgent`）目前缺什麼（xfail） |
| `tests/e2e/test_fx_handoff.py` | 報價過期、缺幣別／月份、匯率方向反了（xfail） |
| `tests/e2e/test_handoff_rejections.py` | 交接出錯要被擋：ERP 未驗證、庫存不明、hash 被竄改、資料過期、手續費不符… |
| `tests/scenarios/test_risk_policy.py` | 避險上限 80% 的邊界值；Strategy ⇄ Risk 退回升版、到重算上限會停（需 Strategy 有 `--revise`） |

ERP 在自己的 `.venv` 用暫存 SQLite 跑（`scripts/erp_export_report.py`），Strategy 和 Risk 在本 repo 的環境跑；
市場報價與庫存還沒有對應的 Agent，先用 `mocks/fx_agent.py`。Risk 的產物會寫在
`../Risk_agent/artifacts/mas-e2e/`（Risk 不准寫到自己 repo 以外，已被 gitignore）：
全部通過會自動刪掉，有失敗或設 `MAS_E2E_KEEP=1` 會保留。

`tests/e2e/test_erp_live.py` 打的是 docker 裡的 ERP，服務沒開時會 skip。

ERP 契約有變更時：

```bash
uv run python scripts/sync_contracts.py
git diff contracts/
```
