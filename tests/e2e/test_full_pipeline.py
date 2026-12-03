"""完整流程：ERP + FX → Strategy ⇄ Risk → Execution。

其他 Agent 的 API 還沒定，先把要驗的事情寫成 TODO，介面定好再補。
"""

import pytest

pytestmark = pytest.mark.e2e


@pytest.mark.skip(reason="等 Strategy / Risk / Execution 的 API 契約")
def test_pipeline_happy_path() -> None:
    # 1. 送 MAS task 給 ERP，拿 ExposureReport
    # 2. FX Agent 給報價與波動率
    # 3. Strategy 產生避險提案
    # 4. Risk 審查通過
    # 5. Execution 拋帳，且帳上金額 = 提案金額
    ...
