"""feed.py: данные. История с ISS Московской биржи, стакан от брокера.

Занятие 1 (слайды 56 и 60), занятие 2 (слайды 35, 36, 37, 41, 46),
занятие 3 (ATR в снимке рынка).
Время хранится московское, без часового пояса: ISS отдаёт его в таком виде.

Запуск файла выгружает базу для курса:  python feed.py
"""
import time
from pathlib import Path

import requests, pandas as pd

from features import features
from sdk import Client, INVEST_GRPC_API_SANDBOX, price

BASE = ("https://iss.moex.com/iss/engines/stock/markets/"
        "shares/boards/TQBR")
ISS = BASE                                        # имя из занятия 2
INDEX_BASE = ("https://iss.moex.com/iss/engines/stock/markets/"
              "index/boards/SNDX")                # индексы, например IMOEX


def candles(ticker, start, interval=24, base=BASE):
    rows, offset = [], 0
    while True:
        url = f"{base}/securities/{ticker}/candles.json"
        params = {"from": start, "interval": interval, "start": offset}
        r = requests.get(url, params=params, timeout=30).json()
        chunk = r["candles"]["data"]
        if not chunk:
            break
        rows += chunk
        offset += len(chunk)
    cols = r["candles"]["columns"]
    df = pd.DataFrame(rows, columns=cols)
    df["begin"] = pd.to_datetime(df["begin"])
    keep = ["open", "high", "low", "close", "volume"]
    return df.set_index("begin")[keep]


class Feed:
    def __init__(self, cfg):
        self.tickers = cfg["tickers"]
        self.client = Client(cfg["token"],
                             target=INVEST_GRPC_API_SANDBOX).__enter__()
        self.lot = {}
        self.figi = {t: self._figi(t) for t in self.tickers}
        self.ticker_by_figi = {f: t for t, f in self.figi.items()}
        self.history_start = cfg.get("history_start", "2024-01-01")
        self.history, self.history_day = {}, None
        self.last_data_ts = 0.0

    def _figi(self, ticker):
        r = self.client.instruments.find_instrument(query=ticker)
        same = [i for i in r.instruments if i.ticker == ticker]
        # у тикера бывает несколько площадок: берём основной режим TQBR
        tqbr = [i for i in same if getattr(i, "class_code", "") == "TQBR"]
        inst = (tqbr or same)[0]
        self.lot[ticker] = getattr(inst, "lot", 1) or 1
        return inst.figi

    def _refresh_history(self):
        """Дневные свечи для стратегии и ATR. Обновляются раз в день."""
        today = time.strftime("%Y-%m-%d")
        if self.history_day == today:
            return
        for t in self.tickers:
            self.history[t] = candles(t, self.history_start)
        self.history_day = today

    def snapshot(self):
        self._refresh_history()
        out = {}
        for t, figi in self.figi.items():
            md = self.client.market_data
            ob = md.get_order_book(figi=figi, depth=10)
            out[t] = {"bid": price(ob.bids[0].price),
                      "ask": price(ob.asks[0].price),
                      "bids": ob.bids, "asks": ob.asks}
            hist = self.history[t]
            out[t]["candles"] = hist
            out[t]["atr"] = float(features(hist)["atr"].iloc[-1])
        self.last_data_ts = time.time()
        return out


# занятие 2: список инструментов и отбор по обороту

def securities():
    r = requests.get(f"{ISS}/securities.json",
                     params={"iss.meta": "off"}, timeout=30).json()
    sec = pd.DataFrame(r["securities"]["data"],
                       columns=r["securities"]["columns"])
    md = pd.DataFrame(r["marketdata"]["data"],
                      columns=r["marketdata"]["columns"])
    df = sec.merge(md, on="SECID")
    cols = ["SECID", "SHORTNAME", "LOTSIZE", "VALTODAY"]
    return df[cols].sort_values("VALTODAY", ascending=False)


def avg_turnover(ticker, days=21, start=None):
    start = start or str((pd.Timestamp.now() - pd.Timedelta(days=90)).date())
    df = candles(ticker, start=start)               # из занятия 1
    turnover = df["close"] * df["volume"]
    return turnover.tail(days).mean()


def build_universe(top=40, pre=80, path=None):
    """Список ликвидных бумаг на сегодня: файл universe_ГГГГ-ММ.csv.

    Средний оборот считаем для первых pre бумаг по обороту дня:
    так запросов к ISS десятки, без этого их сотни.
    """
    secs = securities().head(pre).copy()
    secs["turnover_21d"] = [avg_turnover(t) for t in secs["SECID"]]
    liquid = (secs.sort_values("turnover_21d", ascending=False)
                  .head(top)
                  .reset_index(drop=True))
    path = path or f"universe_{pd.Timestamp.now():%Y-%m}.csv"
    liquid.to_csv(path, index=False)
    print(liquid[["SECID", "turnover_21d"]].head())
    return liquid


# занятие 2: выгрузка с проверками

def check(df):
    problems = []
    if df.index.duplicated().any():
        problems.append("дубликаты")
    if (df["close"] <= 0).any():
        problems.append("нулевые цены")
    jumps = df["close"].pct_change().abs()
    if (jumps > 0.3).any():
        problems.append("скачок больше 30%: сплит?")
    gaps = df.index.to_series().diff().dt.days
    if (gaps > 5).any():
        problems.append("пропуск больше 5 дней")
    return problems


def build_base(tickers, start, folder="data", base=BASE):
    Path(folder).mkdir(exist_ok=True)
    for t in tickers:
        df = candles(t, start, base=base)     # функция из занятия 1
        df = df[~df.index.duplicated()].sort_index()
        print(t, len(df), check(df) or "OK")
        df.to_parquet(f"{folder}/{t}.parquet")


def adjust_splits(df, events):
    """events: [(дата, коэффициент)], например (дата, 10)"""
    out = df.copy()
    for date, ratio in events:
        before = out.index < pd.Timestamp(date)
        cols = ["open", "high", "low", "close"]
        out.loc[before, cols] = out.loc[before, cols] / ratio
        out.loc[before, "volume"] = out.loc[before, "volume"] * ratio
    return out


# занятие 2: минута стакана в таблицу

def record_book(feed, ticker, seconds=60, step=1):
    rows = []
    for _ in range(seconds // step):
        book = feed.snapshot()[ticker]
        rows.append({"t": pd.Timestamp.now(),
                     "bid": book["bid"], "ask": book["ask"],
                     "bid_vol": book["bids"][0].quantity,
                     "ask_vol": book["asks"][0].quantity})
        time.sleep(step)
    df = pd.DataFrame(rows).set_index("t")
    df["spread"] = df["ask"] - df["bid"]
    df["imbalance"] = df["bid_vol"] / (df["bid_vol"] + df["ask_vol"])
    return df


if __name__ == "__main__":
    # настоящая база для курса: нужен доступ в интернет, токен не нужен
    START = "2018-01-01"
    build_base(["SBER", "SBERP", "GAZP", "LKOH", "VTBR", "CBOM", "BSPB"], START)
    build_base(["IMOEX"], START, base=INDEX_BASE)
    Path("data/DEMO_DATA.txt").unlink(missing_ok=True)   # данные теперь настоящие
    sber = candles("SBER", "2024-01-01")
    sber.to_csv("sber_daily.csv")
    build_universe()
