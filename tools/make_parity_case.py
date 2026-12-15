"""tools/make_parity_case.py: эталоны для сверки сайта с Python на реальных данных.

Берёт реальные свечи из tests/data/real и реальные дивиденды из dividends.csv,
запускает Python-скринер и сохраняет для каждого случая
  in.json  входные данные и настройки (их читает tools/parity.js)
  py.csv   таблица, которую посчитал Python

Запуск из корня проекта:  python tools/make_parity_case.py
Проверка сайта:           node tools/parity.js tests/fixtures/parity/case1/in.json \
                                               tests/fixtures/parity/case1/py.csv
"""
import json
import sys
import tempfile
from pathlib import Path

import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import real                                        # noqa: E402
from pairs_screener import run                     # noqa: E402

BASE = yaml.safe_load(open(ROOT / "screener.yaml", encoding="utf-8"))

# три набора настоящих бумаг и настроек. В третьем есть реальная консолидация ВТБ.
CASES = {
    "case1": dict(
        tickers=["TATN", "TATNP", "SBER", "SBERP", "LKOH", "ROSN"],
        groups=[["LKOH", "ROSN", "TATN"]], splits={}, no_short=[], screener={}),
    "case2": dict(
        tickers=["SNGS", "SNGSP", "MTLR", "MTLRP", "GAZP", "LKOH"],
        groups=[["GAZP", "LKOH", "SNGS"], ["MTLR", "GAZP"]], splits={}, no_short=[],
        screener=dict(fit_share=0.5, z_window_hl=2.0, max_hold_hl=4.0, z_in=1.5,
                      z_out=1.0, fee=0.001, slip_bp=20.0)),
    "case3": dict(
        tickers=["VTBR", "SBER", "SBERP", "CBOM", "BSPB"],
        groups=[["SBER", "VTBR", "CBOM", "BSPB"]],
        splits={"VTBR": [[d, r] for d, r in real.SPLITS["VTBR"]]}, no_short=["CBOM"],
        screener=dict(z_in=2.5, z_out=0.0, slip_bp=5.0)),
}


def bars(df):
    out = []
    for d, r in df.iterrows():
        out.append({"d": f"{d:%Y-%m-%d}", **{k: (None if pd.isna(r[c]) else float(r[c]))
                                              for k, c in zip("ohlcv", ["open", "high", "low", "close", "volume"])
                                              if c in r}})
    return out


def main():
    divs_all = pd.read_csv(ROOT / "dividends.csv", parse_dates=["date"])
    for name, spec in CASES.items():
        out = ROOT / "tests" / "fixtures" / "parity" / name
        out.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            real.write_raw_folder(tmp / "raw", spec["tickers"] + ["IMOEX"])
            divs = divs_all[divs_all["ticker"].isin(spec["tickers"])]
            divs.to_csv(tmp / "divs.csv", index=False)
            cfg = {**BASE,
                   "base_folder": str(tmp), "raw_folder": str(tmp / "raw"),
                   "adj_folder": str(tmp / "adj"), "dividends_file": str(tmp / "divs.csv"),
                   "out_file": str(out / "py.csv"), "start": "2022-06-01",
                   "pairs": [], "groups": spec["groups"], "splits": spec["splits"],
                   "no_short": spec["no_short"],
                   "screener": {**BASE["screener"], **spec["screener"]}}
            table = run(cfg)
            table.to_csv(cfg["out_file"], index=False, encoding="utf-8-sig")
        raw = {t: bars(real.raw(t)) for t in spec["tickers"]}
        raw["IMOEX"] = bars(real.raw("IMOEX"))
        divs_json = {t: [{"d": f"{r['date']:%Y-%m-%d}", "v": float(r["amount"])}
                         for _, r in g.iterrows()]
                     for t, g in divs.groupby("ticker")}
        cfg_json = {k: v for k, v in cfg.items() if not k.startswith("_")}
        for k in ("base_folder", "raw_folder", "adj_folder", "dividends_file", "out_file"):
            cfg_json[k] = k if k != "dividends_file" else "dividends.csv"
        json.dump({"raw": raw, "cfg": cfg_json, "divs": divs_json},
                  open(out / "in.json", "w", encoding="utf-8"), ensure_ascii=False)
        print(name, len(table), "пар,", table["уровень"].value_counts().to_dict())


if __name__ == "__main__":
    main()
