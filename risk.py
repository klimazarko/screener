"""risk.py: размер позиции, стоп, лимиты, аварийный выключатель.

Занятие 3 (слайды 33-34) заменяет версию занятия 1. Версия занятия 1 лежит
в папке tradebot_lesson01. Веса пары добавлены в занятии 7 (слайд 15).
"""
from monitor import log


class Risk:                       # self.c = cfg["risk"]
    def __init__(self, cfg, state):
        self.c, self.state = cfg["risk"], state
        self.quiet = False            # бэктест включает тишину: лог нужен боту

    def stop_dist(self, atr):
        return self.c["stop_atr_mult"] * atr

    def position_size(self, price, atr, capital):
        stop_dist = self.c["stop_atr_mult"] * atr
        risk_rub = capital * self.c["risk_per_trade_pct"] / 100
        lots_by_risk = risk_rub / stop_dist
        lots_by_cap = capital * self.c["max_position_pct"] / 100 / price
        return int(min(lots_by_risk, lots_by_cap))

    def adds_to_loser(self, ticker, side, price):
        """Запрет усреднения: добавка к позиции, которая сейчас в убытке."""
        if self.c.get("allow_add_to_loser", False):
            return False
        pos = self.state.position(ticker)
        if pos == 0 or pos * side < 0:
            return False
        entry = self.state.entry_price.get(ticker, price)
        return (price - entry) * side < 0

    def check(self, signal, market, capital=None):
        if capital is None:                          # main.py из занятия 1
            capital = self.state.equity
        if self.state.kill_switch:                   # выключатель уже сработал
            return {}
        if self.state.daily_pnl_pct() < -self.c["max_daily_loss_pct"]:
            self.state.kill(f"дневной убыток {self.state.daily_pnl_pct():.1f}%",
                            until_new_day=True)
            if not self.quiet:
                log(f"KILL SWITCH: {self.state.kill_reason}")
            return {}                                # kill switch
        if self.state.trades_last_hour() >= self.c["max_trades_per_hour"]:
            return {}
        out, exposure = {}, self.state.exposure()
        for t, side in signal.items():               # side: +1 / -1 / 0
            m = market[t]
            if side == 0:
                # исправление к слайду: закрытие проходит всегда, лимит
                # экспозиции не должен мешать уменьшать позицию
                out[t] = {"lots": 0, "stop": None}
                continue
            if self.adds_to_loser(t, side, m["ask"]):
                continue
            lots = self.position_size(m["ask"], m["atr"], capital) * side
            limit = capital * self.c["max_exposure_pct"] / 100
            if exposure + abs(lots * m["ask"]) > limit:
                continue
            stop = m["ask"] - side * self.c["stop_atr_mult"] * m["atr"]
            out[t] = {"lots": lots, "stop": stop}
            exposure += abs(lots * m["ask"])
        return out


def beta_neutral_weights(beta_a, beta_b, capital, long_a=True):
    """веса ног: beta_a * w_a == beta_b * w_b, w_a + w_b == capital"""
    w_a = capital * beta_b / (beta_a + beta_b)
    w_b = capital - w_a
    return (w_a, -w_b) if long_a else (-w_a, w_b)


def coint_lots(beta_coint, price_a, price_b, lots_a):
    """число лотов B по коэффициенту хеджа из коинтеграции"""
    return round(beta_coint * lots_a * price_a / price_b)


if __name__ == "__main__":
    print(beta_neutral_weights(1.2, 0.8, capital=1_000_000))
    # (400000.0, -600000.0): лонг 400 тыс. A, шорт 600 тыс. B
    print(coint_lots(0.98, price_a=280, price_b=275, lots_a=100))
