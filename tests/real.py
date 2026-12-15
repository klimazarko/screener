"""tests/real.py: реальные свечи Мосбиржи для тестов.

В tests/data/real лежит снимок дневных свечей MOEX ISS (режим TQBR и индекс
IMOEX) с 2022-06-01 по 2026-12-07, цены как отдаёт биржа, без поправок.
Снимок собирает tools/make_snapshot.py. Случайных или придуманных цен
в тестах нет.
"""
from pathlib import Path

import pandas as pd

from moex import adjust_splits

DATA = Path(__file__).parent / "data" / "real"
SNAPSHOT_END = pd.Timestamp("2026-12-07")
# консолидация акций ВТБ 5000 к 1, первый день торгов после неё. Коэффициент
# меньше единицы: цены до даты умножаются на 5000, объём делится.
SPLITS = {"VTBR": [("2024-07-15", 1 / 5000)]}


def raw(ticker):
    """Свечи как с биржи, без поправок."""
    df = pd.read_csv(DATA / f"{ticker}.csv", index_col=0, parse_dates=True)
    df.index.name = "begin"
    return df


def adjusted(ticker):
    """Свечи с поправкой на известные сплиты."""
    df = raw(ticker)
    return adjust_splits(df, SPLITS[ticker]) if ticker in SPLITS else df


def close(ticker):
    return adjusted(ticker)["close"]


def prices(*tickers):
    return {t: close(t) for t in tickers}


def write_raw_folder(folder, tickers):
    """Раскладывает свечи по parquet, как это делает moex.build_base."""
    Path(folder).mkdir(parents=True, exist_ok=True)
    for t in tickers:
        raw(t).to_parquet(Path(folder) / f"{t}.parquet")
