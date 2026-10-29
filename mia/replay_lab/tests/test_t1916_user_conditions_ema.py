from market_contracts.indicators import ema as shared_ema
from replay_lab.tools import user_conditions_study


def test_user_conditions_study_uses_shared_ema_without_changing_values():
    assert user_conditions_study.ema is shared_ema
    assert user_conditions_study.ema([10.0, 11.0, 12.0, 13.0], 3) == [None, None, 11.0, 12.0]
