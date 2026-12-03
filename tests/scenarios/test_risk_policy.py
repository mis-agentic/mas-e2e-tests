"""業務規則情境。Risk Agent 介面定好後，把 skip 拿掉並實作。"""

import pytest

pytestmark = pytest.mark.scenario


@pytest.mark.skip(reason="等 Risk Agent API")
def test_hedge_ratio_above_80_percent_is_rejected() -> None:
    """提案避險比例 > 曝險部位 80% → Risk 必須退回。"""


@pytest.mark.skip(reason="等 Risk Agent API")
def test_hedge_ratio_exactly_80_percent_is_accepted() -> None:
    """邊界值：剛好 80% 應通過（跟 Risk 負責人確認是 > 還是 >=）。"""


@pytest.mark.skip(reason="等 Strategy / Risk 的辯論迴圈")
def test_debate_loop_terminates() -> None:
    """Strategy ⇄ Risk 來回有上限，超過要停下並回報，不能無限迴圈。"""


@pytest.mark.skip(reason="等 Execution Agent API")
def test_execution_is_idempotent() -> None:
    """同一筆指令重送不會重複下單、重複拋帳。"""
