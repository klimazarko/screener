"""tests/test_risk.py: риск-модуль под тестами (занятие 3, слайд 35).

Первые три теста взяты со слайда. Остальные проверяют лимиты, которых
на слайде нет: частоту сделок, запрет усреднения и закрытие позиции.
"""
import time

import pytest
from risk import Risk, beta_neutral_weights, coint_lots
from state import State

CFG = {"risk": {"risk_per_trade_pct": 1.0, "stop_atr_mult": 2.0,
                "max_position_pct": 20.0, "max_exposure_pct": 60.0,
                "max_daily_loss_pct": 2.0, "max_trades_per_hour": 20}}

def make(daily_pnl_pct=0.0):
    st = State(day_start_equity=1e6, equity=1e6 * (1 + daily_pnl_pct / 100))
    return Risk(CFG, st)

def test_position_size_by_risk():
    r = make()
    # риск 1% от 1e6 = 10 000; стоп 2*ATR = 10 руб -> 1000 лотов
    assert r.position_size(price=250, atr=5, capital=1e6) == 800  # по капиталу

def test_kill_switch_blocks_everything():
    r = make(daily_pnl_pct=-2.5)
    market = {"SBER": {"ask": 250, "atr": 5}}
    assert r.check({"SBER": +1}, market, 1e6) == {}

def test_exposure_limit():
    r = make()
    market = {t: {"ask": 250, "atr": 5} for t in ["A", "B", "C", "D"]}
    out = r.check({t: +1 for t in market}, market, 1e6)
    assert sum(abs(v["lots"]) * 250 for v in out.values()) <= 600_000


# дополнения к слайду

def test_position_size_by_risk_when_stop_is_wide():
    r = make()
    # стоп 2*ATR = 100 руб -> 100 бумаг по риску, по капиталу было бы 800
    assert r.position_size(price=250, atr=50, capital=1e6) == 100

def test_trades_per_hour_limit():
    r = make()
    r.state.order_times = [time.time()] * 20
    assert r.check({"SBER": +1}, {"SBER": {"ask": 250, "atr": 5}}, 1e6) == {}

def test_no_adding_to_loser():
    r = make()
    r.state.positions = {"SBER": 100}
    r.state.entry_price = {"SBER": 260}                  # купили по 260, сейчас 250
    market = {"SBER": {"ask": 250, "atr": 5}}
    assert r.check({"SBER": +1}, market, 1e6) == {}
    r.state.entry_price = {"SBER": 240}                  # позиция в прибыли
    assert "SBER" in r.check({"SBER": +1}, market, 1e6)

def test_close_passes_even_over_exposure_limit():
    r = make()
    r.state.positions = {"SBER": 4000}
    r.state.last_price = {"SBER": 250}                   # экспозиция 1 млн при лимите 600 тыс.
    out = r.check({"SBER": 0}, {"SBER": {"ask": 250, "atr": 5}}, 1e6)
    assert out == {"SBER": {"lots": 0, "stop": None}}

def test_short_stop_is_above_price():
    out = make().check({"SBER": -1}, {"SBER": {"ask": 250, "atr": 5}}, 1e6)
    assert out["SBER"]["lots"] == -800 and out["SBER"]["stop"] == 260

def test_beta_neutral_weights():
    w_a, w_b = beta_neutral_weights(1.2, 0.8, capital=1_000_000)
    assert (w_a, w_b) == (400000.0, -600000.0)
    assert 1.2 * w_a == pytest.approx(0.8 * -w_b)

def test_coint_lots():
    assert coint_lots(0.5, price_a=200, price_b=100, lots_a=10) == 10
