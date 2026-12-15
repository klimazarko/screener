"""tools/make_snapshot.py: собирает снимок реальных свечей MOEX для тестов.

Скачивает дневные свечи бумаг и индекса IMOEX с ISS и пишет по одному csv
на бумагу в tests/data/real. Нужен доступ в интернет, токен не нужен.

Запуск из корня проекта:
  python tools/make_snapshot.py --end 2026-12-07

Параметр --end фиксирует последний день снимка, чтобы результаты тестов
не менялись от запуска к запуску.
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from moex import INDEX_BASE, candles                # noqa: E402

TICKERS = ["TATN", "TATNP", "SBER", "SBERP", "LKOH", "ROSN", "SNGS", "SNGSP",
           "VTBR", "GAZP", "CBOM", "BSPB", "MTLR", "MTLRP"]

if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("--start", default="2022-06-01")
    args.add_argument("--end", required=True)
    args = args.parse_args()
    out = ROOT / "tests" / "data" / "real"
    out.mkdir(parents=True, exist_ok=True)
    for t in TICKERS + ["IMOEX"]:
        index = t == "IMOEX"
        df = candles(t, args.start, base=INDEX_BASE) if index else candles(t, args.start)
        df = df[~df.index.duplicated()].sort_index().loc[:args.end]
        df.index = df.index.normalize()
        df.index.name = "date"
        if index:
            df = df.drop(columns="volume")           # у индекса объёма нет
        df.to_csv(out / f"{t}.csv")
        print(t, len(df), df.index[0].date(), df.index[-1].date())
