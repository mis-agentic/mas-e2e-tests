"""在 erp-agent 自己的環境裡產出一份真的 ExposureReport，寫成 JSON。

不需 MySQL 或 docker：建暫存 SQLite → 匯入 FinanceBenchmark → 建情境 → 打 REST API。
由 tests/e2e/test_erp_strategy_risk.py 以下列方式呼叫（cwd 必須是 erp-agent）：

    uv run --project ../erp-agent python scripts/erp_export_report.py \
        --output out.json --request '{"entity_ids": ["TW01"], ...}'
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

ERP_ROOT = Path.cwd()
sys.path.insert(0, str(ERP_ROOT))  # erp-agent 的 scripts.seed_demo 要從 repo 根目錄 import


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    parser.add_argument(
        "--request", required=True, help="POST /v1/exposures/analyze 的 body（JSON）"
    )
    parser.add_argument("--idempotency-key", default="mas-e2e")
    args = parser.parse_args()

    tmp = Path(tempfile.mkdtemp(prefix="mas-e2e-erp-"))
    url = f"sqlite:///{(tmp / 'erp.db').as_posix()}"
    os.environ["DATABASE_URL"] = url
    os.environ["ERP_ADMIN_DATABASE_URL"] = url

    from alembic import command
    from alembic.config import Config
    from erp_agent.api.main import create_app
    from erp_agent.config import Settings
    from erp_agent.database.engine import database_engine
    from erp_agent.ingestion.load_mysql import import_source
    from erp_agent.ingestion.mapping import MAPPING_PATH, read_mapping
    from erp_agent.ingestion.profile import profile
    from erp_agent.ingestion.scenario_builder import (
        build_scenarios,
        read_scenario,
        register_fixture,
    )
    from erp_agent.ingestion.source_manifest import SOURCE_PATH
    from erp_agent.ingestion.source_reader import load_source
    from fastapi.testclient import TestClient
    from scripts.seed_demo import seed

    if not SOURCE_PATH.is_file():
        sys.exit(f"找不到 FinanceBenchmark 原始檔：{SOURCE_PATH}")

    command.upgrade(Config("alembic.ini"), "head")
    engine = database_engine(url)
    identity, sheets = load_source(SOURCE_PATH)
    manifest, _ = profile(identity, sheets)
    import_source(engine, manifest, sheets, read_mapping(MAPPING_PATH))
    build_scenarios(engine, read_scenario())
    seed(engine, finance=True)
    register_fixture(engine)
    engine.dispose()

    settings = Settings(
        _env_file=None,
        database_url=url,
        erp_read_database_url=url,
        session_database=str(tmp / "session.db"),
        mcp_internal_token="mas-e2e",
        demo_api_keys_json=(
            '{"mas-e2e":{"tenant_id":"DEMO_A","actor_id":"mas-e2e","entity_ids":["TW01"]}}'
        ),
    )
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/v1/exposures/analyze",
            json=json.loads(args.request),
            headers={"X-API-Key": "mas-e2e", "Idempotency-Key": args.idempotency_key},
        )
    if response.status_code != 200:
        sys.exit(f"ERP 回 {response.status_code}：{response.text}")
    Path(args.output).write_text(
        json.dumps(response.json(), ensure_ascii=False, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
