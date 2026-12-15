"""moex.py: данные Московской биржи через ISS (iss.moex.com).

Дневные свечи, список бумаг, проверка свечей и поправка на сплиты.
Время хранится московское, без часового пояса: ISS отдаёт его в таком виде.
Токен не нужен, нужен только доступ в интернет.
"""
from pathlib import Path

import pandas as pd
import requests

BASE = ("https://iss.moex.com/iss/engines/stock/markets/"
        "shares/boards/TQBR")                     # акции, режим TQBR
INDEX_BASE = ("https://iss.moex.com/iss/engines/stock/markets/"
              "index/boards/SNDX")                # индексы, например IMOEX


def candles(ticker, start, interval=24, base=BASE):
    """Свечи бумаги с даты start. interval=24 значит дневные."""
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
    df = pd.DataFrame(rows, columns=r["candles"]["columns"])
    df["begin"] = pd.to_datetime(df["begin"])
    keep = ["open", "high", "low", "close", "volume"]
    return df.set_index("begin")[keep]


def securities():
    """Все бумаги режима TQBR с оборотом за сегодня, по убыванию оборота."""
    r = requests.get(f"{BASE}/securities.json",
                     params={"iss.meta": "off"}, timeout=30).json()
    sec = pd.DataFrame(r["securities"]["data"], columns=r["securities"]["columns"])
    md = pd.DataFrame(r["marketdata"]["data"], columns=r["marketdata"]["columns"])
    df = sec.merge(md, on="SECID")
    cols = ["SECID", "SHORTNAME", "LOTSIZE", "VALTODAY"]
    return df[cols].sort_values("VALTODAY", ascending=False)


def check(df):
    """Проблемы в свечах. Пустой список значит данные чистые."""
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
    """Скачивает свечи бумаг и пишет по одному parquet на бумагу."""
    Path(folder).mkdir(parents=True, exist_ok=True)
    for t in tickers:
        df = candles(t, start, base=base)
        df = df[~df.index.duplicated()].sort_index()
        print(t, len(df), check(df) or "OK")
        df.to_parquet(f"{folder}/{t}.parquet")


def adjust_splits(df, events):
    """events: [(дата, коэффициент)]. Цены до даты делим, объём умножаем."""
    out = df.copy()
    for date, ratio in events:
        before = out.index < pd.Timestamp(date)
        cols = ["open", "high", "low", "close"]
        out.loc[before, cols] = out.loc[before, cols] / ratio
        out.loc[before, "volume"] = out.loc[before, "volume"] * ratio
    return out
