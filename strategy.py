"""strategy.py: правила сигнала.

Занятие 4 (слайды 36 и 38), занятие 5 (decide_one и lag для теста на утечку),
занятие 6 (слайды 35 и 36).
Сигнал: +1 открыть лонг, -1 открыть шорт, 0 закрыть. Нет ключа: ничего не делать.
"""
from pathlib import Path

import numpy as np
import pandas as pd

from features import features


class Strategy:
    """Направленное правило: тренд, RSI и фильтр режима по волатильности."""

    def __init__(self, cfg, lag=0):
        p = cfg["strategy"]
        self.fast, self.slow = p["fast"], p["slow"]
        self.rsi_max, self.atr_max = p["rsi_max"], p["atr_pct_max"]
        self.lag = lag                 # сдвиг признаков для теста на утечку

    def _last(self, candles):
        # берём хвост свечей: скользящим окнам хватает, а бэктест идёт быстрее
        tail = candles.tail(self.slow + 30 + self.lag)
        return features(tail, self.fast, self.slow).iloc[-1 - self.lag]

    def decide(self, market, state):
        signal = {}
        for t, m in market.items():
            f = self._last(m["candles"])
            calm  = f["atr_pct"] < self.atr_max       # фильтр режима
            long  = f["trend"] > 0 and f["rsi"] < self.rsi_max and calm
            flat  = f["trend"] < 0
            if long and state.position(t) == 0:
                signal[t] = +1
            elif flat and state.position(t) > 0:
                signal[t] = 0                         # закрыть
        return signal

    def decide_one(self, hist, pos):
        """Тот же код, что decide, для одной бумаги: +1 / 0 / None."""
        f = self._last(hist)
        calm = f["atr_pct"] < self.atr_max
        long = f["trend"] > 0 and f["rsi"] < self.rsi_max and calm
        flat = f["trend"] < 0
        if long and pos == 0:
            return +1
        if flat and pos > 0:
            return 0
        return None


class PairStrategy:
    def __init__(self, cfg):
        p = cfg["pair"]
        self.a, self.b, self.beta = p["a"], p["b"], p["beta"]
        self.win, self.z_in, self.z_out, self.z_stop = (
            p["window"], p["z_in"], p["z_out"], p["z_stop"])

    def zscore(self, market):
        la = np.log(market[self.a]["candles"]["close"])
        lb = np.log(market[self.b]["candles"]["close"])
        s = la - self.beta * lb
        return ((s - s.rolling(self.win).mean())
                / s.rolling(self.win).std()).iloc[-1]

    def decide(self, market, state):
        z, pos = self.zscore(market), state.position(self.a)
        if pos == 0 and z > self.z_in:
            return {self.a: -1, self.b: +1}      # спред высок: шорт A, лонг B
        if pos == 0 and z < -self.z_in:
            return {self.a: +1, self.b: -1}
        if pos != 0 and (abs(z) < self.z_out or abs(z) > self.z_stop):
            return {self.a: 0, self.b: 0}        # выход или стоп по z
        return {}


class DonchianStrategy:
    def __init__(self, cfg):
        p = cfg["donchian"]
        self.n_in, self.n_out = p["n_in"], p["n_out"]  # 20/10 у черепах
        self.atr_max = p["atr_pct_max"]

    def decide_one(self, hist, pos):
        c = hist["close"].iloc[-1]
        f = features(hist.tail(90)).iloc[-1]
        hi = hist["high"].rolling(self.n_in).max().iloc[-2]  # прошлые
        lo = hist["low"].rolling(self.n_out).min().iloc[-2]
        calm = f["atr_pct"] < self.atr_max               # фильтр режима
        if pos == 0 and c > hi and calm:
            return +1                                    # пробой вверх
        if pos > 0 and c < lo:
            return 0                                     # выход по каналу
        return None                                  # стоп ведёт risk.py


def universe_on(date, folder="."):
    """Список бумаг на дату: последний файл universe_ГГГГ-ММ.csv не позже даты.

    Файлы пишет feed.build_universe. Если файлов нет, возвращает None:
    тогда momentum_weights берёт все бумаги из таблицы цен.
    """
    month = pd.Timestamp(date).strftime("%Y-%m")
    files = sorted(p for p in Path(folder).glob("universe_*.csv")
                   if p.stem.split("_")[1] <= month)
    if not files:
        return None
    return pd.read_csv(files[-1])["SECID"].tolist()


def momentum_weights(prices, universe_at, top=8, lookback=252, skip=21):
    """prices: close по бумагам; universe_at(date) -> список тикеров"""
    weights = {}
    for date in prices.resample("ME").last().index:
        hist = prices.loc[:date]
        if len(hist) < lookback + skip + 1:
            continue
        universe = universe_at(date)
        if universe is None:
            universe = list(hist.columns)
        tickers = [t for t in universe if t in hist.columns]
        mom = hist.iloc[-1 - skip] / hist.iloc[-1 - lookback] - 1
        mom = mom[tickers]
        picks = mom.dropna().nlargest(top).index
        weights[date] = {t: 1 / top for t in picks}
    return weights


if __name__ == "__main__":
    tickers = ["SBER", "SBERP", "GAZP", "LKOH", "VTBR", "CBOM", "BSPB"]
    prices = pd.concat({t: pd.read_parquet(f"data/{t}.parquet")["close"]
                        for t in tickers}, axis=1)
    w = momentum_weights(prices, universe_at=lambda d: universe_on(d), top=3)
    print(list(w.items())[-1])       # последний портфель
