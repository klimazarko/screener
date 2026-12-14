"""features.py: признаки из свечей и режим рынка (занятие 4, слайды 32 и 35)."""
import pandas as pd, numpy as np


def features(df, fast=20, slow=50):
    f = pd.DataFrame(index=df.index)
    f["ret1"]  = df["close"].pct_change()
    f["ma_f"]  = df["close"].rolling(fast).mean()
    f["ma_s"]  = df["close"].rolling(slow).mean()
    f["trend"] = (f["ma_f"] - f["ma_s"]) / f["ma_s"]
    delta = df["close"].diff()
    up   = delta.clip(lower=0).rolling(14).mean()
    down = -delta.clip(upper=0).rolling(14).mean()
    f["rsi"] = 100 - 100 / (1 + up / down)
    tr = np.maximum(df["high"] - df["low"],
         np.maximum((df["high"] - df["close"].shift()).abs(),
                    (df["low"]  - df["close"].shift()).abs()))
    f["atr"] = tr.rolling(14).mean()
    f["atr_pct"] = f["atr"] / df["close"]
    v = df["volume"]
    f["vol_z"] = (v - v.rolling(20).mean()) / v.rolling(20).std()
    return f.dropna()


def with_atr(df):
    """Свечи плюс колонка atr: такой таблицы ждёт backtest.py."""
    out = df.copy()
    out["atr"] = features(df)["atr"]
    return out.dropna(subset=["atr"])


def regime(df, fast=20, slow=50, lookback=250):
    c = df["close"]
    atr_pct = features(df)["atr_pct"]
    vol_hi = atr_pct > atr_pct.rolling(lookback).quantile(0.9)
    # исправление к слайду: признаки короче свечей на период прогрева,
    # маску нужно привести к индексу свечей, иначе pandas падает с IndexingError
    vol_hi = vol_hi.reindex(df.index, fill_value=False)
    ma_f, ma_s = c.rolling(fast).mean(), c.rolling(slow).mean()
    spread = (ma_f - ma_s).abs() / ma_s
    trending = spread > spread.rolling(lookback).median()
    out = pd.Series("range", index=df.index)         # боковик
    out[trending] = "trend"
    out[vol_hi] = "panic"                            # паника перекрывает всё
    return out


if __name__ == "__main__":
    sber = pd.read_parquet("data/SBER.parquet")
    print(features(sber).tail(3).round(4))
    r = regime(sber)
    print(r.value_counts(normalize=True).round(2))
    print(sber["close"].pct_change().groupby(r).agg(["mean", "std"]))
