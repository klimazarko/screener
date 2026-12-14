"""tests/test_backtest.py: ядро бэктеста под тестами.

Слайд 40 занятия 5: apply_stops, execute и mark вынесены в отдельные функции,
каждая покрыта тестом. Дальше проверки самого теста: сделка на следующем баре,
гэп через стоп, отсутствие заглядывания вперёд.
"""
import numpy as np
import pandas as pd
import pytest

from backtest import (TradeLog, apply_stops, backtest, backtest_portfolio,
                      execute, leak_test, make_slip_fn, mark)
from features import with_atr
from metrics import metrics
from risk import Risk
from state import State

CFG = {"risk": {"risk_per_trade_pct": 1.0, "stop_atr_mult": 2.0,
                "max_position_pct": 20.0, "max_exposure_pct": 60.0,
                "max_daily_loss_pct": 2.0, "max_trades_per_hour": 20},
       "strategy": {"fast": 20, "slow": 50, "rsi_max": 70, "atr_pct_max": 0.04}}


def bar(open_, high, low, close, volume=1e6, atr=2.0, date="2025-01-10"):
    return pd.Series({"open": open_, "high": high, "low": low, "close": close,
                      "volume": volume, "atr": atr}, name=pd.Timestamp(date))


def candles(n=400, seed=1, drift=0.0005):
    rng = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(drift + 0.012 * rng.standard_normal(n)))
    open_ = np.r_[close[0], close[:-1]]
    df = pd.DataFrame({"open": open_, "high": np.maximum(open_, close) * 1.004,
                       "low": np.minimum(open_, close) * 0.996, "close": close,
                       "volume": rng.integers(8e5, 12e5, n)},
                      index=pd.bdate_range("2023-01-02", periods=n))
    return with_atr(df)


class Scripted:
    """Стратегия по сценарию: купить на баре с номером buy_at, продать на sell_at."""

    def __init__(self, buy_at, sell_at=None):
        self.buy_at, self.sell_at = buy_at, sell_at

    def decide_one(self, hist, pos):
        if len(hist) - 1 == self.buy_at and pos == 0:
            return +1
        if len(hist) - 1 == self.sell_at and pos > 0:
            return 0
        return None


# три функции портфельного теста

def test_mark_values_positions_at_close():
    bars = {"A": bar(100, 101, 99, 100), "B": bar(50, 51, 49, 50)}
    assert mark({"A": 10, "B": -4}, bars) == 10 * 100 - 4 * 50
    assert mark({}, bars) == 0


def test_apply_stops_sells_at_stop_level():
    bars = {"A": bar(100, 101, 94, 96)}
    cash, pos, stop = apply_stops(bars, {"A": 10}, {"A": 95.0}, 0.0, 0.0, None)
    assert pos == {} and stop == {}
    assert cash == pytest.approx(10 * 95.0 * (1 - 0.0005))     # проскальзывание 5 б.п.


def test_apply_stops_gap_fills_at_open():
    bars = {"A": bar(90, 91, 88, 89)}                            # открытие ниже стопа
    cash, pos, _ = apply_stops(bars, {"A": 10}, {"A": 95.0}, 0.0, 0.0, None)
    assert cash == pytest.approx(10 * 90 * (1 - 0.0005))        # по открытию, по стопу не продать


def test_apply_stops_keeps_position_above_stop():
    bars = {"A": bar(100, 101, 96, 97)}
    cash, pos, stop = apply_stops(bars, {"A": 10}, {"A": 95.0}, 5.0, 0.0, None)
    assert pos == {"A": 10} and cash == 5.0


def test_execute_opens_at_next_open_with_costs():
    bars = {"A": bar(100, 101, 99, 100)}
    allowed = {"A": {"lots": 10, "stop": 96.0}}
    cash, pos, stop = execute(allowed, bars, {}, {}, 10_000.0, 0.001, None)
    fill = 100 * 1.0005
    assert pos == {"A": 10} and stop == {"A": 96.0}
    assert cash == pytest.approx(10_000 - 10 * fill * 1.001)


def test_execute_never_spends_more_than_cash():
    bars = {"A": bar(100, 101, 99, 100)}
    cash, pos, _ = execute({"A": {"lots": 1000, "stop": 96.0}}, bars, {}, {},
                           5_000.0, 0.0005, None)
    assert pos["A"] == 49 and cash >= 0


def test_execute_closes_position_and_logs_pair():
    log, bars = TradeLog(), {"A": bar(110, 111, 109, 110)}
    log.open("A", pd.Timestamp("2025-01-02"), 100.0, 10)
    cash, pos, stop = execute({"A": {"lots": 0, "stop": None}}, bars,
                              {"A": 10}, {"A": 96.0}, 0.0, 0.0, None, log)
    assert pos == {} and stop == {}
    t = log.frame()
    assert list(t["type"]) == ["buy", "sell"]
    assert t["price"].iloc[1] / t["price"].iloc[0] - 1 == pytest.approx(0.1, abs=1e-3)


def test_slippage_grows_with_order_size():
    slip, b = make_slip_fn(k=0.7), {"close": 280, "volume": 1.8e7, "atr": 4.2}
    small, large = slip(5e6, b), slip(5e8, b)
    assert 0.0001 < small < large
    assert small == pytest.approx(0.0001 + 0.7 * (5e6 / (280 * 1.8e7)) ** 0.5 * 4.2 / 280)


# ядро

def test_trade_is_filled_on_next_bar_open():
    wide = {"risk": {**CFG["risk"], "stop_atr_mult": 50.0}}      # стоп не мешает
    df, risk = candles(), Risk(wide, State())
    eq, tr = backtest(df, Scripted(buy_at=100, sell_at=110), risk, fee=0, slip=0)
    buy, sell = tr.iloc[0], tr.iloc[1]
    assert buy["date"] == df.index[101] and buy["price"] == df["open"].iloc[101]
    assert sell["date"] == df.index[111] and sell["price"] == df["open"].iloc[111]


def test_future_bars_do_not_change_past_trades():
    df, risk = candles(), Risk(CFG, State())
    from strategy import Strategy
    full = backtest(df, Strategy(CFG), risk)[1]
    cut = backtest(df.iloc[:300], Strategy(CFG), risk)[1]
    same = full[full["date"] <= cut["date"].max()].reset_index(drop=True)
    pd.testing.assert_frame_equal(same, cut)


def test_costs_reduce_result():
    df, risk = candles(), Risk(CFG, State())
    s = Scripted(buy_at=100, sell_at=150)
    gross = backtest(df, s, risk, fee=0, slip=0)[0].iloc[-1]
    net = backtest(df, s, risk, fee=0.0005, slip=0.0005)[0].iloc[-1]
    assert net < gross


def test_stop_inside_bar_closes_position():
    df = candles()
    df.iloc[105, df.columns.get_loc("low")] = df["close"].iloc[100] * 0.5   # провал
    _, tr = backtest(df, Scripted(buy_at=100), Risk(CFG, State()))
    assert list(tr["type"]) == ["buy", "stop"]
    assert tr["date"].iloc[1] <= df.index[105]


def test_metrics_on_known_trades():
    eq = pd.Series([100.0, 101, 99, 102, 104],
                   index=pd.bdate_range("2025-01-01", periods=5))
    tr = pd.DataFrame([("buy", 1, 100.0, 1), ("sell", 2, 103.0, 1),
                       ("buy", 3, 100.0, 1), ("stop", 4, 99.0, 1),
                       ("buy", 5, 100.0, 1)],                       # вход без выхода
                      columns=["type", "date", "price", "lots"])
    m = metrics(eq, tr)
    assert m["n_trades"] == 2 and m["win_rate"] == 0.5
    assert m["avg_trade_bp"] == 100.0 and m["profit_factor"] == 3.0
    assert m["max_dd"] == pytest.approx(99 / 101 - 1, abs=1e-3)


def test_portfolio_respects_exposure_limit():
    from strategy import Strategy
    data = {t: candles(seed=i, drift=0.001) for i, t in enumerate("ABCDE")}
    risk = Risk(CFG, State())
    eq, tr = backtest_portfolio(data, Strategy(CFG), risk, capital=1e6)
    assert len(eq) == len(data["A"]) - 61 and len(tr) > 0
    assert set(tr["type"]) <= {"buy", "sell", "stop"}
    assert list(tr["type"].iloc[::2].unique()) == ["buy"]            # пары вход, выход


def test_leak_test_flags_strategy_that_sees_tomorrow():
    df, risk = candles(n=500), Risk(CFG, State())

    class Peek:                                   # подглядывает в закрытие завтра
        def __init__(self, lag=0):
            self.lag = lag

        def decide_one(self, hist, pos):
            i = len(hist) - 1 - self.lag
            up = df["close"].iloc[i + 1] > df["close"].iloc[i]
            if up and pos == 0:
                return +1
            if not up and pos > 0:
                return 0
            return None

    assert leak_test(df, Peek, risk, fee=0, slip=0)["вердикт"] == "утечка"
