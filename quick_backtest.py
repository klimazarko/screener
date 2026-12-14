"""quick_backtest.py: векторный бэктест за 15 строк (занятие 1, слайд 71).

Здесь нет комиссий, нет стопов, нет проверки на будущем. Лучшая пара из перебора
описывает прошлое. Честная проверка появляется в занятии 5.
"""
import numpy as np, pandas as pd

df = pd.read_csv("sber_daily.csv", index_col=0, parse_dates=True)


def sharpe(df, fast, slow):
    c = df["close"]
    signal = (c.rolling(fast).mean() > c.rolling(slow).mean())
    # исправление к слайду: shift(1).astype(int) падает на пустом первом значении
    position = signal.shift(1, fill_value=False).astype(int)  # сигнал вчера, позиция сегодня
    ret = position * c.pct_change()
    return ret.mean() / ret.std() * np.sqrt(252)


results = []
for fast in range(5, 60):
    for slow in range(20, 200, 3):
        if fast < slow:
            results.append((fast, slow, sharpe(df, fast, slow)))
best = sorted(results, key=lambda r: -r[2])[:5]
print([(fast, slow, round(float(s), 2)) for fast, slow, s in best])
