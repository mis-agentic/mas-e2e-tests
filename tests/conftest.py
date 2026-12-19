"""共用 fixtures：讀契約、讀環境變數、建 HTTP client。"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from dotenv import load_dotenv
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parent.parent
CONTRACTS = ROOT / "contracts"

load_dotenv(ROOT / ".env")


def load_schema(agent: str, name: str) -> dict:
    return json.loads((CONTRACTS / agent / f"{name}.schema.json").read_text(encoding="utf-8"))


def validator(agent: str, name: str) -> Draft202012Validator:
    schema = load_schema(agent, name)
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)


def require_env(*names: str) -> dict[str, str]:
    """缺任一環境變數就 skip，讓還沒上線的 Agent 不會讓整包測試變紅。"""
    values = {n: os.getenv(n, "") for n in names}
    missing = [n for n, v in values.items() if not v]
    if missing:
        pytest.skip(f"未設定 {', '.join(missing)}（見 .env.example）")
    return values


@pytest.fixture
def erp_client() -> Iterator[httpx.Client]:
    env = require_env("ERP_API_URL", "ERP_API_KEY")
    with httpx.Client(
        base_url=env["ERP_API_URL"],
        headers={"X-API-Key": env["ERP_API_KEY"]},
        timeout=30,
    ) as client:
        try:
            client.get("/healthz", timeout=3)
        except httpx.TransportError:
            url = env["ERP_API_URL"]
            pytest.skip(f"連不上 {url}（ERP 服務沒開？到 ../erp-agent docker compose up）")
        yield client


# ERP → Strategy → Risk 串接的 session fixture（tests/e2e 與 tests/scenarios 共用）
from tests.pipeline import pipeline  # noqa: E402, F401
