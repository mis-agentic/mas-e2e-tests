"""把旁邊 repo 的最新 schema 同步進 contracts/（ERP；FX 用 Risk 定義的 market 區塊）。"""

import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT.parent / "erp-agent" / "docs" / "schemas"
DST = ROOT / "contracts" / "erp"

for name in ["exposure-report-v1", "mas-task-v1", "mas-result-v1"]:
    shutil.copyfile(SRC / f"{name}.schema.json", DST / f"{name}.schema.json")
    print(f"synced {name}")

common = ROOT.parent / "Risk_agent" / "schemas" / "v3_common.json"
market = json.loads(common.read_text(encoding="utf-8"))["$defs"]["market"]
market = {"$schema": "https://json-schema.org/draft/2020-12/schema", **market}
(ROOT / "contracts" / "fx" / "market.schema.json").write_text(
    json.dumps(market, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
)
print("synced fx/market")
