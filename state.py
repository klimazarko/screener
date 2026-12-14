"""State: позиции, заявки, результат дня. Сохраняется на диск после каждого цикла.

Файла нет на слайдах целиком: слайды используют его методы. Здесь собрано всё,
что вызывают risk.py, execution.py, monitor.py, main.py и тесты.
Позиции считаются в бумагах. В биржевые лоты их переводит Execution.apply.
"""
import json
import time
from pathlib import Path

HOUR = 3600


class Positions(dict):
    """Словарь {тикер: число бумаг}.

    На слайдах позиции читают двумя способами: state.positions.items()
    и state.positions(). Поддержаны оба: вызов возвращает ненулевые позиции.
    """

    def __call__(self):
        return {t: lots for t, lots in self.items() if lots}


class State:
    def __init__(self, day_start_equity=1_000_000, equity=None):
        self.day_start_equity = day_start_equity
        self.equity = day_start_equity if equity is None else equity
        self.peak_equity = max(self.day_start_equity, self.equity)
        self.cash = self.equity
        self.positions = {}
        self.entry_price = {}          # тикер -> средняя цена входа
        self.last_price = {}           # тикер -> последняя цена
        self.stops = {}                # тикер -> цена стопа
        self.stop_ids = {}             # тикер -> id стоп-заявки у брокера
        self.orders = {}               # id заявки -> её описание и статус
        self.order_times = []          # когда отправляли заявки
        self.fills = []                # измерение проскальзывания
        self.trades = []               # закрытые сделки
        self.rejected = []             # когда брокер отклонял заявки
        self.day_start_ts = time.time()
        self.last_cycle = time.time()
        self.kill_switch = False
        self.kill_reason = ""
        self.kill_until_new_day = False
        self.summary_sent = False

    # позиции: словарь, который можно вызвать
    @property
    def positions(self):
        return self._positions

    @positions.setter
    def positions(self, value):
        self._positions = Positions(value)

    def position(self, ticker):
        return self._positions.get(ticker, 0)

    # результат
    def daily_pnl_pct(self):
        return (self.equity / self.day_start_equity - 1) * 100

    def drawdown_pct(self):
        return (self.equity / self.peak_equity - 1) * 100

    def exposure(self):
        """Сумма позиций по модулю, в рублях."""
        total = 0.0
        for t, lots in self._positions.items():
            p = self.last_price.get(t, self.entry_price.get(t, 0.0))
            total += abs(lots * p)
        return total

    def mark(self, prices):
        """Переоценка по последним ценам: {тикер: цена}."""
        self.last_price.update(prices)
        value = sum(lots * self.last_price.get(t, 0.0)
                    for t, lots in self._positions.items())
        self.equity = self.cash + value
        self.peak_equity = max(self.peak_equity, self.equity)

    # сделки и заявки
    def trades_last_hour(self):
        now = time.time()
        return sum(1 for ts in self.order_times if now - ts < HOUR)

    def trades_today(self):
        return [t for t in self.trades if t["ts"] > self.day_start_ts]

    def rejected_today(self):
        return sum(1 for ts in self.rejected if ts > self.day_start_ts)

    def avg_trade_bp(self, n):
        """Средняя закрытая сделка в б.п. по последним n сделкам."""
        if n == 0:
            return 0.0
        if len(self.trades) < n:
            return float("nan")        # сделок мало: сравнение с порогом ложно
        last = self.trades[-n:]
        return sum(t["pnl_bp"] for t in last) / n

    def note_order(self):
        self.order_times.append(time.time())

    def apply_fill(self, ticker, lots, price, fee=0.0):
        """Исполнение: lots со знаком (плюс покупка, минус продажа), в бумагах."""
        pos = self.position(ticker)
        self.cash -= lots * price + fee
        new = pos + lots
        if pos == 0 or pos * lots > 0:                 # открытие или добавка
            total = abs(pos) * self.entry_price.get(ticker, price) + abs(lots) * price
            self.entry_price[ticker] = total / abs(new)
        else:                                          # сокращение или переворот
            closed = min(abs(lots), abs(pos))
            entry = self.entry_price[ticker]
            side = 1 if pos > 0 else -1
            self.trades.append({"ticker": ticker, "lots": closed,
                                "entry": entry, "exit": price,
                                "pnl_bp": side * (price / entry - 1) * 1e4,
                                "ts": time.time()})
            if new * pos < 0:                          # переворот: остаток по новой цене
                self.entry_price[ticker] = price
        self._positions[ticker] = new
        if new == 0:
            self.entry_price.pop(ticker, None)
            self.stops.pop(ticker, None)
            self.stop_ids.pop(ticker, None)
        self.mark({ticker: price})

    def update_order(self, oid, status, lots_executed):
        """Статус заявки от брокера. Новое исполнение сразу попадает в позицию."""
        o = self.orders[oid]
        name = getattr(status, "name", str(status)).upper()
        if "PARTIALLYFILL" in name:
            o["status"] = "partial"
        elif name.endswith("FILL"):
            o["status"] = "filled"
        elif "REJECTED" in name:
            if o["status"] != "rejected":
                self.rejected.append(time.time())
            o["status"] = "rejected"
        elif "CANCEL" in name:
            o["status"] = "cancelled"
        new_lots = lots_executed - o.get("done", 0)    # в лотах брокера
        if new_lots > 0:
            side = 1 if o["lots"] > 0 else -1
            ticker = o.get("ticker", o["figi"])
            self.apply_fill(ticker, side * new_lots * o.get("lot", 1), o["price"])
            o["done"] = lots_executed

    # выключатель
    def kill(self, reason, until_new_day=False):
        self.kill_switch = True
        self.kill_reason = reason
        self.kill_until_new_day = until_new_day

    def new_day(self):
        self.day_start_equity = self.equity
        self.day_start_ts = time.time()
        self.summary_sent = False
        if self.kill_until_new_day:
            self.kill_switch, self.kill_reason = False, ""
            self.kill_until_new_day = False

    # диск
    FIELDS = ["day_start_equity", "equity", "peak_equity", "entry_price",
              "last_price", "stops", "stop_ids", "orders", "order_times", "fills", "trades",
              "rejected", "day_start_ts", "last_cycle", "kill_switch",
              "kill_reason", "kill_until_new_day", "summary_sent"]

    def save(self, path):
        data = {k: getattr(self, k) for k in self.FIELDS}
        data["positions"] = dict(self._positions)
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        tmp.replace(path)                              # запись без полуфайла

    @classmethod
    def load(cls, path, capital=1_000_000):
        path = Path(path)
        if not path.exists():
            return cls(day_start_equity=capital, equity=capital)
        data = json.loads(path.read_text(encoding="utf-8"))
        st = cls(day_start_equity=data["day_start_equity"], equity=data["equity"])
        for k in cls.FIELDS:
            if k in data:
                setattr(st, k, data[k])
        st.positions = data.get("positions", {})
        st.peak_equity = max(st.peak_equity, st.equity)
        value = sum(lots * st.last_price.get(t, 0.0)
                    for t, lots in st.positions.items())
        st.cash = st.equity - value        # equity в файле главное число
        return st
