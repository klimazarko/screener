"""backtest.py: событийный бэктест с издержками, стопами и риск-модулем.

Занятие 5: слайды 16 (модель издержек), 30 (ядро), 33 (отчёт),
40 (портфель), 42 (тест на утечку), 44 (стресс-тест).
Стратегия и риск-модуль здесь те же, что в боте.

Запуск файла повторяет практику занятия 5:  python backtest.py
"""
import pandas as pd

from metrics import metrics


def make_slip_fn(k=0.7):
    """возвращает функцию: (объём сделки в руб., бар) -> доля цены"""
    def slip(order_rub, bar):
        day_turnover = bar["close"] * bar["volume"]
        sigma_day = bar["atr"] / bar["close"]          # грубая оценка σ дня
        share = order_rub / max(day_turnover, 1)
        impact = k * (share ** 0.5) * sigma_day
        half_spread = bar.get("spread", 0.0002) / 2
        return half_spread + impact
    return slip


COLS = ["type", "date", "price", "lots"]


def backtest(df, strategy, risk, capital=1e6, fee=0.0005, slip=0.0005):
    cash, pos, stop, trades, equity = capital, 0, None, [], []
    for i in range(60, len(df) - 1):
        hist, nxt = df.iloc[:i + 1], df.iloc[i + 1]   # сделка на t+1
        price, atr = nxt["open"], hist["atr"].iloc[-1]
        if pos and stop and nxt["low"] <= stop:       # стоп внутри бара
            fill = min(price, stop) * (1 - slip)
            cash += pos * fill * (1 - fee)
            trades.append(("stop", nxt.name, fill, pos))
            pos, stop = 0, None
        sig = strategy.decide_one(hist, pos)          # +1 / 0 / None
        if sig == +1 and pos == 0:
            size = risk.position_size(price, atr, cash)
            fill = price * (1 + slip)
            pos, stop = size, fill - risk.stop_dist(atr)
            cash -= size * fill * (1 + fee)
            trades.append(("buy", nxt.name, fill, size))
        elif sig == 0 and pos > 0:
            fill = price * (1 - slip)
            cash += pos * fill * (1 - fee)
            trades.append(("sell", nxt.name, fill, pos))
            pos, stop = 0, None
        equity.append((nxt.name, cash + pos * nxt["close"]))
    # колонки заданы явно: таблица без сделок тоже проходит через metrics
    return pd.Series(dict(equity)), pd.DataFrame(trades, columns=COLS)


def report(name, equity, trades, fee, slip, params, save=None):
    import matplotlib.pyplot as plt
    m = metrics(equity, trades)
    print(f"=== {name} ===")
    print(f"параметры: {params}, издержки: fee={fee}, slip={slip}")
    print(f"период: {equity.index[0].date()} .. {equity.index[-1].date()}")
    print(f"годовая {m['annual']:.1%}  Шарп {m['sharpe']}  "
          f"просадка {m['max_dd']:.1%} ({m['dd_days']} дн.)")
    print(f"сделок {m['n_trades']}  средняя {m['avg_trade_bp']} б.п.  "
          f"доля прибыльных {m['win_rate']}  PF {m['profit_factor']}")
    # исправление к слайду: два вызова .plot() подряд рисуют в одних осях,
    # поэтому капитал и просадка получают свои оси явно
    fig, (top, bottom) = plt.subplots(2, 1, figsize=(10, 6), sharex=True,
                                      height_ratios=[2, 1])
    equity.plot(ax=top, title=name)
    dd = equity / equity.cummax() - 1
    dd.plot(ax=bottom, title="просадка")
    fig.tight_layout()
    if save:
        fig.savefig(save, dpi=120)
        plt.close(fig)
    return m


# портфельный тест: общий капитал, общий риск-модуль

class TradeLog:
    """Сделки портфеля парами «покупка, продажа», как их ждёт metrics."""

    def __init__(self):
        self.rows, self.opened = [], {}

    def open(self, ticker, date, price, lots):
        self.opened[ticker] = (date, price, lots)

    def entry_price(self, ticker):
        return self.opened[ticker][1]

    def close(self, ticker, kind, date, price):
        d0, p0, lots = self.opened.pop(ticker)
        if lots > 0:                                   # лонг: купили, потом продали
            self.rows += [("buy", d0, p0, lots), (kind, date, price, lots)]
        else:                                          # шорт: откуп записан покупкой
            self.rows += [("buy", date, price, -lots), (kind, d0, p0, -lots)]

    def frame(self):
        return pd.DataFrame(self.rows, columns=COLS)


def mark(pos, bars):
    """Стоимость позиций по закрытию баров."""
    return sum(lots * bars[t]["close"] for t, lots in pos.items())


def _slip(slip_fn, order_rub, bar):
    return slip_fn(order_rub, bar) if slip_fn else 0.0005


def apply_stops(bars, pos, stop, cash, fee, slip_fn, log=None):
    """Стопы по всем бумагам. Гэп через стоп исполняется по цене открытия."""
    for t in list(pos):
        lots, bar, level = pos[t], bars[t], stop.get(t)
        if not level:
            continue
        hit_long = lots > 0 and bar["low"] <= level
        hit_short = lots < 0 and bar["high"] >= level
        if not (hit_long or hit_short):
            continue
        base = min(bar["open"], level) if lots > 0 else max(bar["open"], level)
        s = _slip(slip_fn, abs(lots) * base, bar)
        fill = base * (1 - s) if lots > 0 else base * (1 + s)
        cash += lots * fill - abs(lots) * fill * fee
        if log is not None:
            log.close(t, "stop", bar.name, fill)
        del pos[t]
        stop.pop(t, None)
    return cash, pos, stop


def execute(allowed, bars, pos, stop, cash, fee, slip_fn, log=None):
    """Разрешённые изменения исполняются по открытию следующего бара."""
    for t, a in allowed.items():
        bar, target, have = bars[t], a["lots"], pos.get(t, 0)
        if target == have:
            continue
        if have:                                       # закрытие текущей позиции
            s = _slip(slip_fn, abs(have) * bar["open"], bar)
            fill = bar["open"] * (1 - s) if have > 0 else bar["open"] * (1 + s)
            cash += have * fill - abs(have) * fill * fee
            if log is not None:
                log.close(t, "sell", bar.name, fill)
            del pos[t]
            stop.pop(t, None)
        if target:                                     # открытие новой
            s = _slip(slip_fn, abs(target) * bar["open"], bar)
            fill = bar["open"] * (1 + s) if target > 0 else bar["open"] * (1 - s)
            if target > 0:                             # покупка не больше денег
                target = min(target, int(cash / (fill * (1 + fee))))
            if target == 0:
                continue
            cash -= target * fill + abs(target) * fill * fee
            pos[t], stop[t] = target, a["stop"]
            if log is not None:
                log.open(t, bar.name, fill, target)
    return cash, pos, stop


def backtest_portfolio(data, strategy, risk, capital=1e6,
                       fee=0.0005, slip_fn=None):
    """data: словарь тикер -> DataFrame со свечами и atr

    Отличия от слайда 40:
    возвращает капитал и сделки, как ждёт пример с ёмкостью (слайд 43);
    капитал для риск-модуля считается по закрытию текущего бара, на слайде
    он считался по закрытию следующего, то есть с заглядыванием на бар вперёд.
    """
    idx = [set(df.index) for df in data.values()]
    dates = sorted(set.intersection(*idx))
    cash, pos, stop, equity = capital, {}, {}, []
    log, state, prev = TradeLog(), risk.state, capital
    risk.quiet = True                                  # выключатель в тесте не пишет в лог бота
    for i in range(60, len(dates) - 1):
        t, nxt = dates[i], dates[i + 1]
        hist = {k: df.loc[:t] for k, df in data.items()}
        bars = {k: df.loc[nxt] for k, df in data.items()}
        # 1) стопы по всем бумагам, 2) сигналы, 3) риск с общей экспозицией
        cash, pos, stop = apply_stops(bars, pos, stop, cash, fee, slip_fn, log)
        market = {k: {"candles": h, "ask": h["close"].iloc[-1],
                      "bid": h["close"].iloc[-1], "atr": h["atr"].iloc[-1]}
                  for k, h in hist.items()}
        now = cash + sum(lots * market[k]["ask"] for k, lots in pos.items())
        state.positions = dict(pos)                    # состояние как у бота
        state.entry_price = {k: log.entry_price(k) for k in pos}
        state.last_price = {k: m["ask"] for k, m in market.items()}
        state.equity, state.day_start_equity = now, prev
        if state.kill_until_new_day:                   # новый день: выключатель снят
            state.kill_switch, state.kill_until_new_day = False, False
        signal = strategy.decide(market, state)
        allowed = risk.check(signal, market, now)
        cash, pos, stop = execute(allowed, bars, pos, stop, cash,
                                  fee, slip_fn, log)
        prev = now
        equity.append((nxt, cash + mark(pos, bars)))
    risk.quiet = False
    return pd.Series(dict(equity)), log.frame()


def leak_test(df, make_strategy, risk, fee=0.0005, slip=0.0005):
    """make_strategy(lag) возвращает стратегию, у которой признаки
       сдвинуты на lag баров назад"""
    run = lambda lag: backtest(df, make_strategy(lag=lag), risk,
                               fee=fee, slip=slip)
    base, lagged = metrics(*run(0)), metrics(*run(1))
    a, b = base["avg_trade_bp"], lagged["avg_trade_bp"]
    drop = 1 - b / a if a else float("nan")
    verdict = "утечка" if drop > 0.5 else "чисто"
    return {"обычно": a, "сдвиг на бар": b, "падение": round(drop, 2),
            "вердикт": verdict}


WINDOWS = {"2008": ("2008-09-01", "2009-03-31"),
           "2014": ("2014-11-01", "2015-01-31"),
           "2020": ("2020-02-15", "2020-04-30"),
           "2022": ("2022-02-15", "2022-04-30")}


def stress(df, strategy, risk, warmup=60):
    rows = []
    for name, (a, b) in WINDOWS.items():
        start = df.index.get_indexer([pd.Timestamp(a)],
                                     method="nearest")[0]
        sub = df.iloc[max(0, start - warmup):]
        sub = sub.loc[:b]
        if len(sub) < warmup + 20:
            continue                                   # окна нет в базе
        eq, tr = backtest(sub, strategy, risk)
        m = metrics(eq.loc[a:], tr)
        rows.append({"окно": name, "результат": m["annual"],
                     "просадка": m["max_dd"], "сделок": m["n_trades"]})
    return pd.DataFrame(rows)


if __name__ == "__main__":
    import matplotlib
    matplotlib.use("Agg")
    import numpy as np
    import yaml
    if np.__version__ >= "2":                      # числа печатаются как на слайдах
        np.set_printoptions(legacy="1.25")

    from features import with_atr
    from risk import Risk
    from state import State
    from strategy import DonchianStrategy, Strategy

    cfg = yaml.safe_load(open("config.yaml", encoding="utf-8"))
    df = with_atr(pd.read_parquet("data/SBER.parquet")).loc["2020":]
    risk = Risk(cfg, State())
    strategy = Strategy(cfg)

    # практика занятия 5: два отчёта, без издержек и с ними
    for fee, slip, tag in [(0.0, 0.0, "без издержек"), (0.0005, 0.0005, "с издержками")]:
        eq, tr = backtest(df, strategy, risk, fee=fee, slip=slip)
        report(f"MA 20/50 {tag}", eq, tr, fee, slip, cfg["strategy"],
               save=f"report_{'gross' if fee == 0 else 'net'}.png")

    eq, tr = backtest(df, DonchianStrategy(cfg), risk)
    report("Дончиан 20/10", eq, tr, 0.0005, 0.0005, cfg["donchian"],
           save="report_donchian.png")

    print(leak_test(df, lambda lag: Strategy(cfg, lag=lag), risk))
    print(stress(with_atr(pd.read_parquet("data/SBER.parquet")), strategy, risk))
