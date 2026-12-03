"""把旁邊 erp-agent repo 的最新 schema 複製進 contracts/erp/。"""

import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT.parent / "erp-agent" / "docs" / "schemas"
DST = ROOT / "contracts" / "erp"

for name in ["exposure-report-v1", "mas-task-v1", "mas-result-v1"]:
    shutil.copyfile(SRC / f"{name}.schema.json", DST / f"{name}.schema.json")
    print(f"synced {name}")
