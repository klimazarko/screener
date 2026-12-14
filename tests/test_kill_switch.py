"""tests/test_kill_switch.py: выключатель под тестом.

Три гарантии со слайда 62 занятия 1 в интерфейсе risk.py занятия 3:
сигнал теперь направление (+1 / -1 / 0), размер считает риск-модуль.
Тесты в исходном виде лежат в папке tradebot_lesson01.
"""
from risk import Risk
from state import State

CFG = {"risk": {"risk_per_trade_pct": 1.0, "stop_atr_mult": 2.0,
                "max_position_pct": 20.0, "max_exposure_pct": 60.0,
                "max_daily_loss_pct": 2.0, "max_trades_per_hour": 20}}
MARKET = {t: {"ask": 250, "atr": 5} for t in ["SBER", "GAZP"]}


def test_kill_switch_zeroes_signal():
    st = State(day_start_equity=1_000_000, equity=970_000)   # −3% за день
    r = Risk(CFG, st)
    assert r.check({"SBER": +1, "GAZP": +1}, MARKET) == {}
    assert st.kill_switch and "дневной убыток" in st.kill_reason


def test_position_cap_trims_signal():
    st = State(day_start_equity=1_000_000, equity=1_000_000)
    out = Risk(CFG, st).check({"SBER": +1}, MARKET)
    # по риску вышло бы 1000 бумаг, лимит 20% капитала режет до 800
    assert out["SBER"]["lots"] == 800


def test_no_limits_hit_passes_signal():
    st = State(day_start_equity=1_000_000, equity=1_005_000)
    out = Risk(CFG, st).check({"SBER": +1}, MARKET)
    assert out["SBER"]["lots"] > 0 and out["SBER"]["stop"] == 250 - 2 * 5


def test_kill_switch_resets_on_new_day():
    st = State(day_start_equity=1_000_000, equity=970_000)
    r = Risk(CFG, st)
    r.check({"SBER": +1}, MARKET)
    st.new_day()                                              # новый день: счёт от 970 000
    assert r.check({"SBER": +1}, MARKET) != {}
