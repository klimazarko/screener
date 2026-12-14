"""demo.py: учебная заглушка брокера и поток данных без сети.

Файла нет на слайдах. Он нужен, чтобы запускать бота и тесты без токена:
    python main.py --demo
DemoClient повторяет ту часть интерфейса SDK, которую вызывает курс.
Цены случайные, начинаются от последнего закрытия из папки data.
"""
import json
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd

from features import features
from sdk import decimal_to_quotation, price

TICK = 0.01


def q(x):
    return decimal_to_quotation(str(round(x, 2)))


class DemoClient:
    def __init__(self, mids, seed=0, spread_ticks=2):
        self.mid = dict(mids)                     # figi -> середина спреда
        self.rng = np.random.default_rng(seed)
        self.spread_ticks = spread_ticks
        self._orders, self._positions = {}, {}
        self.positions_file = None                # где «брокер» хранит позиции
        self.timeouts_left = 0                    # для теста повторной отправки
        self.frozen = False                       # для тестов: цена стоит
        self.orders = SimpleNamespace(post_order=self._post_order,
                                      get_order_state=self._get_order_state,
                                      cancel_order=self._cancel_order)
        self.stop_orders = SimpleNamespace(post_stop_order=self._post_stop,
                                           cancel_stop_order=self._cancel_stop)
        self.operations = SimpleNamespace(get_positions=self._get_positions)
        self.market_data = SimpleNamespace(get_order_book=self._book)
        self.instruments = SimpleNamespace(find_instrument=self._find)
        self.users = SimpleNamespace(get_accounts=lambda: SimpleNamespace(
            accounts=[SimpleNamespace(id="demo")]))
        self.stops, self.cancelled_stops = [], []

    # позиции «брокера» переживают перезапуск, как у настоящего
    def load_positions(self, path):
        self.positions_file = Path(path)
        if self.positions_file.exists():
            self._positions = json.loads(self.positions_file.read_text())

    def save_positions(self):
        if self.positions_file:
            self.positions_file.parent.mkdir(parents=True, exist_ok=True)
            self.positions_file.write_text(json.dumps(self._positions))

    # рынок
    def bid_ask(self, figi):
        half = self.spread_ticks * TICK / 2
        m = self.mid[figi]
        return round(m - half, 2), round(m + half, 2)

    def step(self):
        if self.frozen:
            return
        for figi in self.mid:
            move = self.rng.choice([-2, -1, 0, 0, 1, 2]) * TICK
            self.set_mid(figi, self.mid[figi] + move)

    def set_mid(self, figi, value):
        """Цена сдвинулась: заявки, до которых дошёл рынок, исполняются."""
        self.mid[figi] = round(value, 2)
        for o in self._orders.values():
            self._try_fill(o)

    def _book(self, figi, depth=10):
        self.step()
        bid, ask = self.bid_ask(figi)
        lvl = lambda p, i: SimpleNamespace(
            price=q(p), quantity=int(self.rng.integers(50, 500)))
        return SimpleNamespace(
            bids=[lvl(bid - i * TICK, i) for i in range(depth)],
            asks=[lvl(ask + i * TICK, i) for i in range(depth)])

    def _find(self, query):
        return SimpleNamespace(instruments=[SimpleNamespace(
            ticker=query, figi="FIGI_" + query, class_code="TQBR", lot=1)])

    # заявки
    def _try_fill(self, o):
        if o["status"] != "new":
            return
        bid, ask = self.bid_ask(o["figi"])
        buy = o["side"] > 0
        if (buy and o["price"] >= ask - 1e-9) or (not buy and o["price"] <= bid + 1e-9):
            o["status"], o["done"] = "fill", o["lots"]
            self._positions[o["figi"]] = (self._positions.get(o["figi"], 0)
                                          + o["side"] * o["lots"])
            self.save_positions()

    def _post_order(self, figi, quantity, direction, price, account_id,
                    order_id, order_type):
        if order_id not in self._orders:          # тот же ключ: та же заявка
            side = 1 if direction.name.endswith("BUY") else -1
            self._orders[order_id] = {"figi": figi, "lots": quantity, "side": side,
                                      "price": price.units + price.nano / 1e9,
                                      "status": "new", "done": 0}
            self._try_fill(self._orders[order_id])
        if self.timeouts_left:                    # заявка дошла, ответ потерян
            self.timeouts_left -= 1
            raise TimeoutError("ответ от брокера не пришёл")
        return SimpleNamespace(order_id=order_id)

    def _get_order_state(self, account_id, order_id):
        o = self._orders[order_id]
        self._try_fill(o)
        names = {"new": "EXECUTION_REPORT_STATUS_NEW",
                 "fill": "EXECUTION_REPORT_STATUS_FILL",
                 "cancelled": "EXECUTION_REPORT_STATUS_CANCELLED"}
        return SimpleNamespace(
            execution_report_status=SimpleNamespace(name=names[o["status"]]),
            lots_executed=o["done"])

    def _cancel_order(self, account_id, order_id):
        o = self._orders[order_id]
        if o["status"] == "new":
            o["status"] = "cancelled"

    def _post_stop(self, **kw):
        self.stops.append(kw)
        return SimpleNamespace(stop_order_id=f"stop-{len(self.stops)}")

    def _cancel_stop(self, account_id, stop_order_id):
        self.cancelled_stops.append(stop_order_id)

    def _get_positions(self, account_id):
        return SimpleNamespace(securities=[
            SimpleNamespace(figi=f, balance=b)
            for f, b in self._positions.items()])


class DemoFeed:
    """Тот же контракт, что у Feed: snapshot() и словарь figi."""

    def __init__(self, cfg, seed=0):
        self.tickers = cfg["tickers"]
        self.figi = {t: "FIGI_" + t for t in self.tickers}
        self.ticker_by_figi = {f: t for t, f in self.figi.items()}
        self.lot = {t: 1 for t in self.tickers}
        self.history = {t: pd.read_parquet(f"data/{t}.parquet")
                        for t in self.tickers}
        mids = {self.figi[t]: float(h["close"].iloc[-1])
                for t, h in self.history.items()}
        self.client = DemoClient(mids, seed=seed)
        folder = Path(cfg.get("state_file", "state.json")).parent
        self.client.load_positions(folder / "demo_broker.json")
        self.last_data_ts = 0.0

    def snapshot(self):
        out = {}
        for t, figi in self.figi.items():
            ob = self.client.market_data.get_order_book(figi=figi, depth=10)
            hist = self.history[t]
            out[t] = {"bid": price(ob.bids[0].price),
                      "ask": price(ob.asks[0].price),
                      "bids": ob.bids, "asks": ob.asks,
                      "candles": hist,
                      "atr": float(features(hist)["atr"].iloc[-1])}
        self.last_data_ts = time.time()
        return out
