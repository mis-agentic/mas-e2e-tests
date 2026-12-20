# 契約快照

每個 Agent 對外的輸入／輸出 JSON Schema，一個 Agent 一個資料夾。

| 資料夾 | 來源 |
| --- | --- |
| `erp/` | `erp-agent/docs/schemas/`（用 `scripts/sync_contracts.py` 同步） |
| `fx/` | Risk 的 `schemas/v3_common.json` 裡的 `market` 區塊（FX 要交給 Strategy 的格式） |
| `strategy/`、`risk/`、`execution/` | 待各 Agent 負責人提供 |

改契約時要先在這裡發 PR，讓上下游的 Agent 都看過再合併。
