"""research.py: исследование до стратегии.

Занятие 2 (слайды 44 и 50), занятие 4 (слайд 40).
"""
from itertools import combinations

import numpy as np, pandas as pd


def event_study(prices, index_prices, events, horizon=5):
    """prices, index_prices: Series close; events: список дат"""
    rows = []
    for t in events:
        if t not in prices.index:
            continue
        i = prices.index.get_loc(t)
        if i + horizon >= len(prices):
            continue
        r_stock = prices.iloc[i + horizon] / prices.iloc[i] - 1
        idx = index_prices
        r_index = idx.iloc[i + horizon] / idx.iloc[i] - 1
        rows.append(r_stock - r_index)             # избыточная доходность
    r = pd.Series(rows) * 1e4                      # в базисных пунктах
    return {"n": len(r), "mean_bp": round(r.mean(), 1),
            "std_bp": round(r.std(), 1),
            "t_stat": round(r.mean() / (r.std() / np.sqrt(len(r))), 2),
            "share_pos": round((r > 0).mean(), 2)}


def fake_volume_score(trades, book):
    """trades: [ts, price, qty]; book: [ts, bid, ask, depth_1pct]"""
    sizes = trades["qty"]
    repeat = sizes.value_counts(normalize=True).head(5).sum()  # 5 частых
    gaps = trades["ts"].diff().dt.total_seconds().dropna()
    regularity = 1 - gaps.std() / gaps.mean()   # 1 = ровные интервалы
    turnover = (trades["price"] * trades["qty"]).sum()
    depth_ratio = turnover / book["depth_1pct"].mean()  # к глубине
    impact = trades["price"].pct_change().abs().corr(trades["qty"])
    flags = {"повторы размеров": repeat > 0.6,
             "ровные интервалы": regularity > 0.7,
             "оборот без глубины": depth_ratio > 50,
             "цена не реагирует": impact < 0.05}
    return sum(flags.values()), flags


def half_life(spread):
    """Полураспад спреда: та же функция, что в notebook_05 (занятие 4)."""
    lag = spread.shift(1).dropna()
    delta = spread.diff().dropna()
    phi = np.polyfit(lag, delta, 1)[0]          # delta = phi * lag + c
    return -np.log(2) / phi if phi < 0 else np.inf


def adf_pvalue(series):
    """p-value теста ADF. На слайдах вызов записан как adfuller(spread)[1].

    В statsmodels 0.15 такой вызов даёт предупреждение, а с версии 0.16
    функция возвращает объект. Обёртка работает в старых и новых версиях.
    """
    from statsmodels.tsa.stattools import adfuller
    try:
        res = adfuller(series, result_object=False)
    except TypeError:                                 # старые версии statsmodels
        res = adfuller(series)
    return res[1] if isinstance(res, tuple) else res.pvalue


def find_pairs(prices, tickers, p_max=0.05, hl_min=2, hl_max=40):
    rows = []
    for a, b in combinations(tickers, 2):
        la, lb = np.log(prices[a]), np.log(prices[b])
        beta = np.polyfit(lb, la, 1)[0]
        spread = la - beta * lb
        p = adf_pvalue(spread)
        hl = half_life(spread)                        # из занятия 4
        if p < p_max and hl_min <= hl <= hl_max:
            rows.append((a, b, round(beta, 3), round(p, 4), round(hl, 1)))
    cols = ["a", "b", "beta", "p_adf", "half_life"]
    return pd.DataFrame(rows, columns=cols).sort_values("p_adf")


def demo_tape(fake, n=400, seed=0):
    """Учебная лента сделок и стакан: нарисованный объём или живая торговля."""
    rng = np.random.default_rng(seed)
    if fake:
        gaps = rng.normal(2.0, 0.2, n).clip(0.5)             # ровные интервалы
        qty = rng.choice([1000, 2000, 5000], n)              # круглые размеры
        px = 12.50 + rng.choice([-0.01, 0.0, 0.01], n)       # цена стоит
        depth = 30_000.0                                     # стакан пустой
    else:
        gaps = rng.exponential(2.0, n)
        qty = rng.lognormal(5, 1, n).round()
        px = 280 + np.cumsum(rng.normal(0, 0.02, n) * np.sqrt(qty / qty.mean()))
        depth = 80_000_000.0
    ts = pd.Timestamp("2025-09-01 10:00") + pd.to_timedelta(np.cumsum(gaps), unit="s")
    trades = pd.DataFrame({"ts": ts, "price": px, "qty": qty})
    book = pd.DataFrame({"ts": ts[::20], "bid": px[::20] - 0.01,
                         "ask": px[::20] + 0.01, "depth_1pct": depth})
    return trades, book


if __name__ == "__main__":
    if np.__version__ >= "2":                      # числа печатаются как на слайдах
        np.set_printoptions(legacy="1.25")
    sber = pd.read_parquet("data/SBER.parquet")
    imoex = pd.read_parquet("data/IMOEX.parquet")

    # пример: дни, когда цена закрылась выше MA50 после дня ниже
    above = sber["close"] > sber["close"].rolling(50).mean()
    # исправление к слайду: ~above.shift().fillna(False) в новых pandas
    # даёт неверную маску, пустое значение задаём прямо в shift
    events = sber.index[above & ~above.shift(fill_value=False)]
    print(event_study(sber["close"], imoex["close"], events))

    for name, fake in [("живая лента", False), ("нарисованный объём", True)]:
        trades, book = demo_tape(fake)
        score, flags = fake_volume_score(trades, book)
        print(name, score, "из 4:", [k for k, v in flags.items() if v])

    banks = ["SBER", "SBERP", "VTBR", "CBOM", "BSPB"]
    prices = pd.concat({t: pd.read_parquet(f"data/{t}.parquet")["close"]
                        for t in banks}, axis=1).dropna()
    print(find_pairs(prices, banks))
