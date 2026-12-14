"""execution.py: заявки и их состояния.

Занятие 3 (слайд 44: стоп-заявка), занятие 8 (слайды 17-20: лимитная заявка
без дублей, сверка позиций, спред-бот, TWAP).
Код работы с брокером проверен на учебной заглушке из demo.py. Названия
методов SDK сверяйте с документацией: они меняются между версиями.
"""
import time
import uuid
from decimal import Decimal

from monitor import log, log_error, record_fill
from sdk import (OrderDirection, OrderType, StopOrderDirection, StopOrderType,
                 StopOrderExpirationType, decimal_to_quotation)

DONE = ("filled", "cancelled", "rejected")
EPS = 1e-9          # сравнение цен: 280.02 − 280.01 в числах с плавающей точкой меньше 0.01


def place_stop(client, account_id, figi, lots, stop_price):
    return client.stop_orders.post_stop_order(
        figi=figi, quantity=lots, account_id=account_id,
        stop_price=decimal_to_quotation(Decimal(str(stop_price))),
        direction=StopOrderDirection.STOP_ORDER_DIRECTION_SELL,
        stop_order_type=StopOrderType.STOP_ORDER_TYPE_STOP_LOSS,
        expiration_type=StopOrderExpirationType
            .STOP_ORDER_EXPIRATION_TYPE_GOOD_TILL_CANCEL,
    )


class Execution:      # импорты: uuid, Decimal, OrderDirection, OrderType
    def __init__(self, cfg, state, client, account_id,
                 ticker_by_figi=None, lot=None):
        self.state, self.client, self.acc = state, client, account_id
        self.ticker_by_figi = ticker_by_figi or {}
        self.figi = {t: f for f, t in self.ticker_by_figi.items()}
        self.lot = lot or {}                    # бумаг в одном лоте брокера

    def limit(self, figi, lots, price):
        key = str(uuid.uuid4())     # повтор с тем же key не создаст дубль
        side = (OrderDirection.ORDER_DIRECTION_BUY if lots > 0
                else OrderDirection.ORDER_DIRECTION_SELL)
        for attempt in range(3):    # тайм-аут: повторяем с тем же key
            try:
                r = self.client.orders.post_order(
                    figi=figi, quantity=abs(lots), direction=side,
                    price=decimal_to_quotation(Decimal(str(price))),
                    account_id=self.acc, order_id=key,
                    order_type=OrderType.ORDER_TYPE_LIMIT)
                break
            except TimeoutError as e:
                log_error("post_order", f"тайм-аут, попытка {attempt + 1}: {e}")
                if attempt == 2:
                    raise
        ticker = self.ticker_by_figi.get(figi, figi)
        self.state.orders[r.order_id] = {"figi": figi, "lots": lots,
                                         "price": price, "status": "new",
                                         "ticker": ticker, "done": 0,
                                         "lot": self.lot.get(ticker, 1),
                                         "ts": time.time()}
        self.state.note_order()
        return r.order_id

    def sync(self):
        for oid in list(self.state.orders):
            o = self.state.orders[oid]
            if o["status"] in DONE:
                continue                        # заявка завершена, не опрашиваем
            st = self.client.orders.get_order_state(account_id=self.acc,
                                                    order_id=oid)
            self.state.update_order(oid, st.execution_report_status,
                                    st.lots_executed)
            if o["status"] == "filled" and o.get("stop"):
                self.protect(o)                 # позиция открыта: ставим стоп

    def cancel(self, oid):
        try:
            self.client.orders.cancel_order(account_id=self.acc, order_id=oid)
        except Exception as e:                  # например, заявка уже исполнена
            log_error("cancel_order", e)
        # что успело исполниться до снятия: без этого шага исполнение теряется
        st = self.client.orders.get_order_state(account_id=self.acc,
                                                order_id=oid)
        self.state.update_order(oid, st.execution_report_status,
                                st.lots_executed)
        if self.state.orders[oid]["status"] in ("new", "partial"):
            self.state.orders[oid]["status"] = "cancelled"

    def protect(self, o):
        """Стоп живёт у брокера и в боте."""
        t = o["ticker"]
        if self.state.position(t) <= 0:         # стоп-заявка курса только для лонга
            return
        self.state.stops[t] = o["stop"]
        try:
            r = place_stop(self.client, self.acc, o["figi"],
                           abs(o["lots"]), round(o["stop"], 2))
            self.state.stop_ids[t] = r.stop_order_id
        except Exception as e:                  # стоп у брокера не встал
            log_error("stop", f"{t}: {e}")
        o["stop"] = None

    def unprotect(self, t):
        """Перед закрытием позиции снимаем стоп у брокера: иначе продадим дважды."""
        sid = self.state.stop_ids.pop(t, None)
        if sid:
            try:
                self.client.stop_orders.cancel_stop_order(account_id=self.acc,
                                                          stop_order_id=sid)
            except Exception as e:
                log_error("cancel_stop", f"{t}: {e}")

    def active(self, t, ttl):
        """Есть ли по бумаге живая заявка. Старые заявки снимаются."""
        found = False
        for oid, o in self.state.orders.items():
            if o["ticker"] != t or o["status"] in DONE:
                continue
            if time.time() - o["ts"] > ttl:
                self.cancel(oid)
            else:
                found = True
        return found

    def apply(self, allowed, market, ttl=60):
        """Разрешённые изменения превращаются в заявки.

        allowed: {тикер: {"lots": целевая позиция в бумагах, "stop": цена стопа}}.
        Покупка ставится по ask, продажа по bid. Пока по бумаге есть живая
        заявка, новая не отправляется.
        """
        for t, a in allowed.items():
            m, have = market[t], self.state.position(t)
            delta = a["lots"] - have
            lots = int(abs(delta) // self.lot.get(t, 1))      # лоты брокера
            if lots == 0 or self.active(t, ttl):
                continue
            if a["lots"] == 0:
                self.unprotect(t)
            px = m["ask"] if delta > 0 else m["bid"]
            oid = self.limit(self.figi.get(t, t), lots if delta > 0 else -lots, px)
            self.state.orders[oid]["stop"] = a.get("stop")
            self.sync()
            done = self.state.orders[oid]["done"]
            slip, rate = record_fill(self.state, t, (m["bid"] + m["ask"]) / 2,
                                     [(px, done)] if done else [], lots)
            log(f"заявка {t} {'+' if delta > 0 else '-'}{lots} по {px:.2f}: "
                f"исполнено {rate:.0%}")


class Broker:
    """Позиции со стороны брокера: нужны сверке и проверке здоровья."""

    def __init__(self, client, account_id, figi_to_ticker):
        self.client, self.acc, self.map = client, account_id, figi_to_ticker

    def positions(self):
        resp = self.client.operations.get_positions(account_id=self.acc)
        return {self.map[p.figi]: int(p.balance)
                for p in resp.securities
                if p.figi in self.map and int(p.balance)}


def reconcile(state, client, account_id, figi_to_ticker):
    """сравнивает state.json с позициями у брокера"""
    resp = client.operations.get_positions(account_id=account_id)
    broker = {figi_to_ticker[p.figi]: int(p.balance)
              for p in resp.securities if p.figi in figi_to_ticker}
    ours = {t: lots for t, lots in state.positions.items() if lots}
    diffs = []
    for t in set(broker) | set(ours):
        if broker.get(t, 0) != ours.get(t, 0):
            diffs.append((t, ours.get(t, 0), broker.get(t, 0)))
    return diffs

# в main.py при старте:
# diffs = reconcile(state, client, ACCOUNT, feed.ticker_by_figi)
# if diffs: log_error("reconcile", diffs); state.kill_switch = True


def follow_bid(exe, feed, ticker, lots, max_seconds=300, step=0.01):
    oid, my_price, t0 = None, None, time.time()
    while time.time() - t0 < max_seconds:
        book = feed.snapshot()[ticker]
        target = round(book["bid"] + step, 6)   # на шаг лучше bid, в спреде
        if target >= book["ask"] - EPS:
            target = book["bid"]         # спред в один шаг: стоим на bid
        if oid is None or abs(target - my_price) >= step - EPS:
            if oid:
                exe.cancel(oid)
                # исправление к слайду: заявка могла исполниться, пока мы ждали.
                # Без проверки бот выставит вторую и купит двойной объём
                if exe.state.orders[oid]["status"] == "filled":
                    return my_price
            oid = exe.limit(feed.figi[ticker], lots, target)
            my_price = target
        exe.sync()
        if exe.state.orders[oid]["status"] == "filled":
            return my_price
        time.sleep(1)
    if oid:
        exe.cancel(oid)
        if exe.state.orders[oid]["status"] == "filled":
            return my_price
    return None                  # не исполнились: решает стратегия


def twap(exe, feed, ticker, total_lots, minutes=10, slices=10):
    per, wait, fills = total_lots // slices, minutes * 60 / slices, []
    for i in range(slices):
        price = follow_bid(exe, feed, ticker, per, max_seconds=wait * 0.8)
        if price is None:            # лимиткой не вышло: берём по ask
            book = feed.snapshot()[ticker]
            oid = exe.limit(feed.figi[ticker], per, book["ask"])
            price = book["ask"]
        fills.append(price)
        time.sleep(max(0, wait - (wait * 0.8)))
    avg = sum(fills) / len(fills)
    log(f"TWAP {ticker}: {total_lots} лотов, средняя {avg:.2f}")
    return avg
