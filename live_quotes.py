"""Быстрое обновление спреда и Z по последним сделкам сайта."""
import json
import math
import statistics
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path

import pandas as pd
import numpy as np

from moex import last_prices


def prepare_models(table, cfg):
    """Восстанавливает параметры из сохранённых свечей для старого расчёта."""
    from pairs_research import fit_pair

    result = table.copy()
    if "live_history" in result:
        return result
    result["live_history"] = pd.Series(None, index=result.index, dtype=object)
    result["live_beta"] = float("nan")
    result["live_floor"] = float("nan")
    folder = Path(cfg["adj_folder"])
    cache = {}
    for ticker in set(result["a"]) | set(result["b"]):
        path = folder / f"{ticker}.parquet"
        if path.exists():
            cache[ticker] = pd.read_parquet(path)["close"]
    s = cfg["screener"]
    for i, row in result.iterrows():
        if row["a"] not in cache or row["b"] not in cache or pd.isna(row.get("z_window")):
            continue
        prices = pd.concat([cache[row["a"]], cache[row["b"]]], axis=1).dropna()
        prices = prices.loc[:str(row["price_date"])]
        cut = int(len(prices) * s["fit_share"])
        if cut < 250:
            continue
        la, lb = np.log(prices.iloc[:, 0]), np.log(prices.iloc[:, 1])
        beta = fit_pair(la.iloc[:cut], lb.iloc[:cut], s["beta_short_days"])["beta"]
        spread = la - beta * lb
        window = int(row["z_window"])
        result.at[i, "live_beta"] = float(beta)
        result.at[i, "live_floor"] = float(spread.iloc[:cut].std() * s["sigma_floor"])
        result.at[i, "live_history"] = json.dumps(spread.tail(window + 1).tolist())
    return result


def apply_quotes(table, cfg):
    from pairs_screener import grade, signal_text

    quotes = last_prices().set_index("SECID")
    today = datetime.now(ZoneInfo("Europe/Moscow")).date().isoformat()
    result = table.copy()
    for key in ("quote_a", "quote_b"):
        result[key] = float("nan")
    for key in ("quote_time_a", "quote_time_b"):
        result[key] = pd.Series(None, index=result.index, dtype=object)
    updated = []
    for i, row in result.iterrows():
        try:
            a, b = row["a"], row["b"]
            qa, qb = quotes.loc[a], quotes.loc[b]
            pa, pb = float(qa["LAST"]), float(qb["LAST"])
            if (not all(math.isfinite(p) and p > 0 for p in (pa, pb))
                    or float(qa["VOLTODAY"]) <= 0 or float(qb["VOLTODAY"]) <= 0
                    or str(qa["SYSTIME"])[:10] != today or str(qb["SYSTIME"])[:10] != today):
                continue
            beta, floor = float(row["live_beta"]), float(row["live_floor"])
            history = json.loads(row["live_history"])
            window = int(row["z_window"])
            spread = math.log(pa) - beta * math.log(pb)
            if str(row["price_date"]) == today:
                history[-1] = spread
            elif str(row["price_date"]) < today:
                history.append(spread)
            else:
                continue
            prior = history[-window-1:-1]
            if len(prior) != window:
                continue
            mean = statistics.mean(prior)
            sigma = max(statistics.stdev(prior), floor)
            if not math.isfinite(sigma) or sigma <= 0:
                continue
            values = row.to_dict()
            values.update(z_now=round((spread - mean) / sigma, 2),
                          spread_now=round(spread, 6), spread_mean=round(mean, 6),
                          h_shares=round(beta * pa / pb, 3), price_date=today,
                          quote_mode="последние сделки сайта",
                          quote_a=pa, quote_b=pb,
                          quote_time_a=str(qa["SYSTIME"]), quote_time_b=str(qb["SYSTIME"]))
            values["уровень"], values["почему_не_выше"] = grade(values, cfg)
            values["сигнал"] = signal_text(values, cfg["screener"])
            for key in ("z_now", "spread_now", "spread_mean", "h_shares", "price_date",
                        "quote_mode", "quote_a", "quote_b", "quote_time_a", "quote_time_b",
                        "уровень", "почему_не_выше", "сигнал"):
                result.at[i, key] = values[key]
            updated.append(i)
        except (KeyError, ValueError, TypeError, IndexError, json.JSONDecodeError):
            continue
    return result.loc[updated].copy()
