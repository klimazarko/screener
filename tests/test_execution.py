"""tests/test_execution.py: исполнение на учебной заглушке брокера.

Файла нет на слайдах. Он проверяет код слайдов 17-21 занятия 8 без сети:
заявку без дублей, сверку позиций, спред-бота, TWAP и измерение проскальзывания.
"""
import pytest

import execution
from demo import DemoClient
from execution import Broker, Execution, follow_bid, reconcile, twap
from monitor import health, record_fill, slippage_report
from state import State

FIGI = "FIGI_SBER"
MAP = {FIGI: "SBER"}


class FakeFeed:
    def __init__(self, client):
        self.client, self.figi, self.last_data_ts = client, {"SBER": FIGI}, 0

    def snapshot(self):
        self.client.step()
        bid, ask = self.client.bid_ask(FIGI)
        import time
        self.last_data_ts = time.time()
        return {"SBER": {"bid": bid, "ask": ask}}


def setup(mid=280.00, spread_ticks=4):
    client = DemoClient({FIGI: mid}, spread_ticks=spread_ticks)
    client.frozen = True                         # цена стоит, тест предсказуем
    state = State()
    exe = Execution({}, state, client, "acc", MAP)
    return client, state, exe


def test_limit_at_ask_fills_and_updates_position():
    client, state, exe = setup()
    oid = exe.limit(FIGI, 10, 280.02)            # ask равен 280.02
    exe.sync()
    assert state.orders[oid]["status"] == "filled"
    assert state.position("SBER") == 10
    assert state.cash == 1_000_000 - 10 * 280.02


def test_timeout_retry_does_not_duplicate_order():
    client, state, exe = setup()
    client.timeouts_left = 1                     # заявка дошла, ответ потерялся
    exe.limit(FIGI, 10, 280.02)
    exe.sync()
    assert len(client._orders) == 1              # повтор с тем же ключом
    assert state.position("SBER") == 10


def test_passive_order_waits_then_cancels():
    client, state, exe = setup()
    oid = exe.limit(FIGI, 10, 279.90)            # ниже рынка
    exe.sync()
    assert state.orders[oid]["status"] == "new" and state.position("SBER") == 0
    exe.cancel(oid)
    assert state.orders[oid]["status"] == "cancelled"


def test_reconcile_finds_difference():
    client, state, exe = setup()
    exe.limit(FIGI, 10, 280.02)
    exe.sync()
    assert reconcile(state, client, "acc", MAP) == []
    state.positions["SBER"] = 7                  # состояние бота испорчено
    assert reconcile(state, client, "acc", MAP) == [("SBER", 7, 10)]


def test_health_reports_position_mismatch_and_kill_switch():
    client, state, exe = setup()
    feed, broker = FakeFeed(client), Broker(client, "acc", MAP)
    feed.snapshot()
    cfg = {"loop_seconds": 5, "risk": {"max_daily_loss_pct": 2.0},
           "stop_rules": {"min_avg_trade_bp": 5}}
    assert health(state, feed, broker, cfg) == []
    state.positions["SBER"] = 3
    state.kill("проверка")
    problems = health(state, feed, broker, cfg)
    assert any("позиции" in p for p in problems)
    assert any("KILL SWITCH" in p for p in problems)


def test_follow_bid_quotes_one_step_inside_spread(monkeypatch):
    client, state, exe = setup(spread_ticks=4)   # bid 279.98, ask 280.02
    monkeypatch.setattr(execution.time, "sleep", lambda s: None)
    feed = FakeFeed(client)
    assert follow_bid(exe, feed, "SBER", 5, max_seconds=0.05) is None
    prices = {o["price"] for o in state.orders.values()}
    assert prices == {279.99}                    # один раз встал, не перевыставлял
    assert all(o["status"] == "cancelled" for o in state.orders.values())


def test_follow_bid_fills_when_market_comes(monkeypatch):
    client, state, exe = setup(spread_ticks=4)
    feed = FakeFeed(client)
    def sleep(_):                                # рынок опускается к нашей заявке
        client.set_mid(FIGI, client.mid[FIGI] - 0.03)
    monkeypatch.setattr(execution.time, "sleep", sleep)
    price = follow_bid(exe, feed, "SBER", 5, max_seconds=5)
    assert price == 279.99 and state.position("SBER") == 5
    assert len(client._orders) == 1              # вторую заявку бот не выставил


def test_twap_buys_everything_and_returns_average(monkeypatch):
    client, state, exe = setup(spread_ticks=2)   # bid 279.99, ask 280.01
    monkeypatch.setattr(execution.time, "sleep", lambda s: None)
    feed = FakeFeed(client)
    avg = twap(exe, feed, "SBER", 20, minutes=0.001, slices=10)
    exe.sync()
    assert state.position("SBER") == 20
    assert avg == pytest.approx(280.01)          # в стоячем рынке берём по ask


def test_apply_opens_with_stop_and_closes(monkeypatch):
    client, state, exe = setup()
    market = {"SBER": {"bid": 279.98, "ask": 280.02}}
    exe.apply({"SBER": {"lots": 100, "stop": 270.0}}, market)
    assert state.position("SBER") == 100 and state.stops == {"SBER": 270.0}
    assert len(client.stops) == 1                # стоп стоит и у брокера
    exe.apply({"SBER": {"lots": 100, "stop": 270.0}}, market)
    assert len(client._orders) == 1              # повторный сигнал заявку не плодит
    exe.apply({"SBER": {"lots": 0, "stop": None}}, market)
    assert state.position("SBER") == 0 and state.stops == {}
    assert client.cancelled_stops == ["stop-1"]  # стоп у брокера снят
    trade = state.trades[-1]
    assert round(trade["pnl_bp"], 1) == round((279.98 / 280.02 - 1) * 1e4, 1)


def test_record_fill_and_report():
    state = State()
    slip, rate = record_fill(state, "SBER", 280.00, [(280.05, 6), (280.10, 2)], 10)
    assert rate == 0.8
    assert round(slip, 2) == round(((280.05 * 6 + 280.10 * 2) / 8 / 280 - 1) * 1e4, 2)
    assert record_fill(state, "SBER", 280.00, [], 10) == (None, 0.0)
    assert slippage_report(state).loc["SBER", "count"] == 1


def test_state_survives_restart(tmp_path):
    client, state, exe = setup()
    exe.apply({"SBER": {"lots": 50, "stop": 270.0}},
              {"SBER": {"bid": 279.98, "ask": 280.02}})
    path = tmp_path / "state" / "state.json"
    state.save(path)
    again = State.load(path)
    assert again.positions() == {"SBER": 50} and again.stops == {"SBER": 270.0}
    assert again.equity == state.equity and again.cash == state.cash
    assert again.positions.items() == state.positions.items()
