"""make_demo_data.py: учебные данные без сети.

Файла нет на слайдах. Он создаёт синтетические дневные свечи с теми же
именами файлов, что на слайдах, чтобы код запускался сразу:
    python make_demo_data.py
Цены СЛУЧАЙНЫЕ и к настоящим бумагам отношения не имеют. Выводы о рынке
по ним делать нельзя. Настоящую историю с Московской биржи выгружает
    python feed.py
и она заменяет учебные файлы.
"""
from pathlib import Path

import numpy as np
import pandas as pd

START, END, SEED = "2018-01-03", "2025-12-30", 7
#           старт  бета  шум    оборот бумаг в день
STOCKS = {"SBER": (220, 1.1, 0.012, 4e7),
          "GAZP": (140, 0.9, 0.013, 3e7),
          "LKOH": (4200, 0.8, 0.012, 9e5),
          "VTBR": (95, 1.2, 0.016, 2e7),
          "CBOM": (6.0, 0.6, 0.011, 8e7),
          "BSPB": (55, 0.7, 0.014, 1.5e6)}


def market_returns(rng, n, dates):
    """Рынок: смена спокойных и нервных режимов, два обвала для стресс-теста."""
    vol, r = np.empty(n), np.empty(n)
    level = 0.010
    for i in range(n):
        level = 0.94 * level + 0.06 * 0.010 + 0.0012 * rng.standard_normal()
        vol[i] = max(level, 0.004)
    trend = np.zeros(n)
    block = 0
    while block < n:                                   # тренды по 2-5 месяцев
        length = int(rng.integers(40, 110))
        trend[block:block + length] = rng.normal(0.0003, 0.0006)
        block += length
    r = trend + vol * rng.standard_normal(n)
    for a, b, drop in [("2020-02-20", "2020-03-18", -0.022),
                       ("2022-02-16", "2022-02-24", -0.06)]:
        mask = (dates >= a) & (dates <= b)
        r[mask] = drop + 0.02 * rng.standard_normal(mask.sum())
    return r


def ohlcv(rng, close, shares):
    n = len(close)
    prev = np.r_[close[0], close[:-1]]
    open_ = prev * (1 + 0.003 * rng.standard_normal(n))
    span = np.abs(close - open_) + close * np.abs(0.006 * rng.standard_normal(n))
    high = np.maximum(open_, close) + 0.4 * span * rng.random(n)
    low = np.minimum(open_, close) - 0.4 * span * rng.random(n)
    volume = shares * np.exp(0.35 * rng.standard_normal(n))
    volume *= 1 + 8 * np.abs(close / prev - 1)             # в сильные дни объём выше
    return pd.DataFrame({"open": open_, "high": high, "low": low, "close": close,
                         "volume": volume.round()})


def main(folder="data"):
    rng = np.random.default_rng(SEED)
    dates = pd.bdate_range(START, END)
    dates.name = "begin"
    n = len(dates)
    rm = market_returns(rng, n, dates)
    Path(folder).mkdir(exist_ok=True)
    frames = {}

    idx = ohlcv(rng, 2300 * np.exp(np.cumsum(rm)), 5e7)
    frames["IMOEX"] = idx
    for t, (p0, beta, noise, shares) in STOCKS.items():
        r = beta * rm + noise * rng.standard_normal(n)
        frames[t] = ohlcv(rng, p0 * np.exp(np.cumsum(r)), shares)

    # SBERP: коинтегрирована с SBER, спред возвращается к среднему за 1-2 недели
    spread, s = np.empty(n), 0.0
    for i in range(n):
        s = 0.92 * s + 0.006 * rng.standard_normal()
        spread[i] = s
    frames["SBERP"] = ohlcv(rng, frames["SBER"]["close"].to_numpy() * 0.93
                            * np.exp(spread), 6e6)

    # XXXX: бумага со сплитом 10:1 15 июля 2024 года, история не скорректирована
    r = 0.9 * rm + 0.015 * rng.standard_normal(n)
    x = ohlcv(rng, 1500 * np.exp(np.cumsum(r)), 3e5)
    after = dates >= "2024-07-15"
    x.loc[after, ["open", "high", "low", "close"]] /= 10
    x.loc[after, "volume"] *= 10
    frames["XXXX"] = x

    for t, df in frames.items():
        df.index = dates
        df = df.round(4)
        df.to_parquet(f"{folder}/{t}.parquet")
        frames[t] = df
    frames["SBER"].loc["2024":].to_csv("sber_daily.csv")

    last = pd.DataFrame({
        "SECID": list(STOCKS) + ["SBERP"],
        "turnover_21d": [(frames[t]["close"] * frames[t]["volume"]).tail(21).mean()
                         for t in list(STOCKS) + ["SBERP"]]})
    last.sort_values("turnover_21d", ascending=False).to_csv(
        "universe_2025-09.csv", index=False)

    Path(folder, "DEMO_DATA.txt").write_text(
        "В этой папке учебные синтетические данные из make_demo_data.py.\n"
        "Цены случайные. Настоящую историю выгружает python feed.py.\n",
        encoding="utf-8")
    print(f"учебные данные: {len(frames)} файлов в {folder}/, {n} дней, "
          f"{dates[0].date()} .. {dates[-1].date()}")
    print("цены случайные, для выводов о рынке не годятся")


if __name__ == "__main__":
    main()
