"""pairs_screener.py: скринер пар для Mean-Reversion стратегии (Трек А).

Программа проходит по парам акций MOEX и отбирает те, где выполняется
гипотеза: спред пары возвращается к среднему, и после издержек на этом
остаются деньги. Каждой паре ставится уровень сигнала: Базовый, Хороший,
Отличный или Топовый.

Модули:
  pairs_data.py       база истории: список биржи, выгрузка, проверки, поправки
  pairs_research.py   связь пары, Z-score, событийный анализ, бета к рынку
  pairs_backtest.py   правила, бэктест, метрики, итог по годам, карта параметров
  pairs_screener.py   этот файл: уровни сигнала, бизнес-план, таблица, график

Запуск (Terminal, из папки проекта):
  python pairs_screener.py --download          выгрузить базу с MOEX и проверить
  python pairs_screener.py                     проверить уже выгруженную базу
  python pairs_screener.py --plot SBER SBERP   график спреда и Z с сигналами
"""
import argparse
import json
import fcntl
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np, pandas as pd
import yaml

from pairs_backtest import param_map, run_window, stats, yearly_from_run
from pairs_data import (candidate_pairs, describe_base, download, exchange_list,
                        load_index, prepare_base, refresh_from_site)
from pairs_research import (adf_pvalue, event_study_z, market_beta,
                            recent_link, zscore)
from unit_economics import unit_economics

LEVELS = ["—", "Базовый", "Хороший", "Отличный", "Топовый"]


# 1. Одна пара целиком ------------------------------------------------------

def screen_pair(a, b, prices, cfg, index_close=None):
    s = cfg["screener"]
    df = pd.concat([prices[a], prices[b]], axis=1, keys=["a", "b"]).dropna()
    la, lb = np.log(df["a"]), np.log(df["b"])
    cut = int(len(df) * s["fit_share"])
    if cut < 250 or len(df) - cut < 120:
        return None                                     # мало истории
    fit = pd.Series(np.arange(len(df)) < cut, index=df.index)
    test = ~fit

    # шаг 1: связь на обучающем окне и событийный анализ (до стратегии)
    f, res = run_window(la, lb, fit, test, s)
    hl = f["half_life"]
    row = {"a": a, "b": b, "price_date": df.index[-1].strftime("%Y-%m-%d"),
           "beta": round(f["beta"], 3),
           "p_adf": round(f["p_adf"], 4), "p_kpss": round(f["p_kpss"], 3),
           "half_life": round(hl, 1) if np.isfinite(hl) else np.inf,
           "beta_drift": round(f["beta_drift"], 2)}
    if res is None:
        row["уровень"] = LEVELS[0]
        row["почему_не_выше"] = "полураспад в коридоре"
        return row
    ev = event_study_z(res["spread"][fit], res["z"][fit], s["z_in"],
                       max(1, int(round(hl))), f["beta"])
    row.update({f"ev_{k}": v for k, v in ev.items()})

    # шаг 2: бэктест на новых данных, издержки x2, сдвиг на бар
    base = stats(res["net"], res["trades"])
    _, r2 = run_window(la, lb, fit, test, s, cost_mult=2)
    _, rl = run_window(la, lb, fit, test, s, lag=2)
    lagged = stats(rl["net"], rl["trades"])
    a0, a1 = base["avg_gross_bp"], lagged["avg_gross_bp"]
    drop = 1 - a1 / a0 if a0 and a0 > 0 and not np.isnan(a1) else np.nan
    wf = yearly_from_run(res["net"])
    trades = res["trades"]

    # шаг 3: жива ли связь сейчас, рыночная бета, сегодняшний сигнал
    p_recent, hl_recent = recent_link(la, lb, f["beta"], s["recent_days"])
    z_now = res["z"].iloc[-1]                           # на β подбора, как весь бэктест
    stops = trades[trades["выход"] == "стоп"]

    row.update({
        "z_window": res["window"], "max_days": res["max_days"],
        "p_adf_test": round(adf_pvalue(res["spread"][test]), 4),
        **base,
        "total_%_costs_x2": stats(r2["net"], r2["trades"])["total_%"],
        "avg_net_bp_x2": stats(r2["net"], r2["trades"])["avg_net_bp"],
        "leak_drop": round(drop, 2) if not np.isnan(drop) else np.nan,
        "leak": "утечка" if drop > 0.5 else "чисто",
        "wf_years": len(wf),
        "wf_pos_share": round((wf["total_%"] > 0).mean(), 2) if len(wf) else np.nan,
        "wf_median_%": round(wf["total_%"].median(), 2) if len(wf) else np.nan,
        "market_beta": round(market_beta(la[fit], lb[fit], f["beta"], index_close), 3),
        "p_adf_recent": round(p_recent, 4),
        "hl_recent": round(hl_recent, 1) if np.isfinite(hl_recent) else np.inf,
        "stop_share": round(len(stops) / len(trades), 2) if len(trades) else np.nan,
        "risk_bp": round(len(stops) / len(trades) * -stops["net_bp"].mean(), 1)
                   if len(stops) else 0.0,
        "kelly_half": kelly_half(trades),
        "exits": ", ".join(f"{k}:{(trades['выход'] == k).sum()}"
                           for k in ["возврат", "стоп", "время", "открыта"]),
        "z_now": round(z_now, 2),
        "spread_now": round(float(res["spread"].iloc[-1]), 6),
        "spread_mean": round(float(res["spread"].rolling(res["window"]).mean().shift(1).iloc[-1]), 6),
        "live_beta": float(f["beta"]),
        "live_floor": float(res["spread"][fit].std() * s["sigma_floor"]),
        "live_history": json.dumps(res["spread"].tail(res["window"] + 1).tolist()),
        "h_shares": round(f["beta"] * df["a"].iloc[-1] / df["b"].iloc[-1], 3),
        "turnover_mln": round(min(cfg["_turnover"][a], cfg["_turnover"][b]) / 1e6, 1)})
    row["уровень"], row["почему_не_выше"] = grade(row, cfg)
    row["сигнал"] = signal_text(row, s)
    row["проверить"] = "Sharpe > 2: искать ошибку" if row["sharpe"] > 2 else ""
    return row


def kelly_half(trades):
    """Половина Келли f* = p - q/b.

    p доля прибыльных сделок, b средний выигрыш к среднему проигрышу.
    """
    pnl = trades["net_bp"]
    wins, losses = pnl[pnl > 0], pnl[pnl <= 0]
    if len(wins) == 0 or len(losses) == 0 or losses.mean() == 0:
        return np.nan
    p = len(wins) / len(pnl)
    b = wins.mean() / -losses.mean()
    return round(max(0.0, p - (1 - p) / b) / 2, 2)


# 2. Уровень сигнала --------------------------------------------------------

def grade(r, cfg):
    """Четыре уровня. Каждый следующий включает условия предыдущего.

    Возвращает уровень и первое невыполненное условие следующего уровня,
    чтобы в таблице было видно, почему пара не поднялась выше.
    """
    g, s = cfg["grade"], cfg["screener"]
    cost_bp = 2 * (s["fee"] * 1e4 + s["slip_bp"])
    no_short = set(cfg.get("no_short", []))
    steps = [
        [("ADF p < порога", r["p_adf"] < g["p_adf_max"]),
         ("полураспад в коридоре", g["hl_min"] <= r["half_life"] <= g["hl_max"]),
         ("ликвидность", r["turnover_mln"] >= g["min_turnover_mln"]),
         ("обе ноги шортятся", r["a"] not in no_short and r["b"] not in no_short)],
        [("событий хватает", r["ev_n"] >= g["min_events"]),
         ("событие больше издержек", r["ev_mean_bp"] > cost_bp),
         ("сделок хватает", r["n_trades"] >= g["min_trades"]),
         ("после издержек в плюсе", r["avg_net_bp"] > 0 and r["total_%"] > 0),
         ("β не плывёт", r["beta_drift"] <= g["beta_drift_max"]),
         ("спред не ходит за рынком", not abs(r["market_beta"]) > g["market_beta_max"])],
        [("издержки x2 в плюсе", r["avg_net_bp_x2"] > 0),
         ("t-stat сделок", r["t_stat"] >= g["t_stat_min"]),
         ("KPSS не против", r["p_kpss"] > g["p_kpss_min"]),
         ("связь на тесте", r["p_adf_test"] < g["p_adf_test_max"]),
         ("годы в плюсе", r["wf_pos_share"] >= g["wf_pos_share_min"]),
         ("leak-тест", r["leak"] == "чисто"),
         ("Sharpe не больше 2", r["sharpe"] <= 2)],
        [("связь жива сейчас", r["p_adf_recent"] < g["p_adf_recent_max"]),
         ("полураспад не вырос", r["hl_recent"] <= g["hl_growth_max"] * r["half_life"]),
         ("сигнал сейчас", s["z_in"] <= abs(r["z_now"]) < s["z_stop"])],
    ]
    level = 0
    for checks in steps:
        failed = [name for name, ok in checks if not ok]
        if failed:
            return LEVELS[level], failed[0]
        level += 1
    return LEVELS[level], ""


def signal_text(r, s):
    z = r["z_now"]
    if np.isnan(z) or abs(z) < s["z_in"]:
        return "нет"
    if abs(z) >= s["z_stop"]:
        return "за стопом"
    lots = f"на 1 акцию {r['a']} {r['h_shares']} акций {r['b']}"
    if z > 0:
        return f"продать {r['a']}, купить {r['b']} ({lots})"
    return f"купить {r['a']}, продать {r['b']} ({lots})"


# 3. Бизнес-план: три прогона ----------------------------------------------

def business_plan(r, cfg):
    s, bp = cfg["screener"], cfg["business"]
    cost_bp = 2 * (s["fee"] * 1e4 + s["slip_bp"])       # 4 операции на круг
    risk_bp = max(r["risk_bp"], bp["risk_bp_min"])       # доля стопов x средний стоп
    runs = {"база": (cost_bp, r["trades_year"]),
            "издержки x2": (2 * cost_bp, r["trades_year"]),
            "сделок /2": (cost_bp, r["trades_year"] / 2)}
    out = {name: unit_economics(edge_bp=r["avg_gross_bp"], cost_bp=c,
                                risk_bp=risk_bp, trades_per_year=n,
                                capital_share=bp["capital_share"],
                                fixed_costs=bp["fixed_costs"], capital=bp["capital"])
           for name, (c, n) in runs.items()}
    return pd.DataFrame(out).T


# 4. Запуск -----------------------------------------------------------------

def run(cfg):
    secids, list_source = exchange_list(cfg)
    pairs = candidate_pairs(cfg, secids)
    tickers = sorted({t for p in pairs for t in p})
    prices, cfg["_turnover"], base_table = prepare_base(cfg, tickers)
    readme = describe_base(cfg, base_table, list_source)
    bad = base_table.loc[base_table["исключена"] != "", ["бумага", "исключена"]]
    for _, r in bad.iterrows():
        print(f"{r['бумага']} исключена: {r['исключена']}")
    print(f"описание базы: {readme}")

    index_close = load_index(cfg)
    rows = [screen_pair(a, b, prices, cfg, index_close)
            for a, b in pairs if a in prices and b in prices]
    table = pd.DataFrame([r for r in rows if r])
    if table.empty:
        return table
    table["rank"] = table["уровень"].map(LEVELS.index)
    return (table.sort_values(["rank", "t_stat"], ascending=False)
                 .drop(columns="rank").reset_index(drop=True))


def plot_pair(a, b, cfg, path=None):
    """Спред и Z с отметками сделок: график до бэктеста."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    s = cfg["screener"]
    prices, _, _ = prepare_base(cfg, [a, b])
    df = pd.concat([prices[a], prices[b]], axis=1, keys=["a", "b"]).dropna()
    la, lb = np.log(df["a"]), np.log(df["b"])
    cut = int(len(df) * s["fit_share"])
    fit = pd.Series(np.arange(len(df)) < cut, index=df.index)
    f, res = run_window(la, lb, fit, ~fit, s)
    z, tr = res["z"], res["trades"]
    fig, ax = plt.subplots(2, 1, figsize=(11, 6), sharex=True)
    ax[0].plot(res["spread"], lw=0.8, color="#33475b")
    ax[0].set_title(f"Спред log {a} − {f['beta']:.2f}·log {b}")
    ax[1].plot(z, lw=0.8, color="#33475b")
    for lvl, col in [(s["z_in"], "green"), (s["z_out"], "orange"), (s["z_stop"], "red")]:
        for sign in (1, -1):
            ax[1].axhline(sign * lvl, color=col, ls="--", lw=0.8)
    for side, mark, col in [(1, "^", "green"), (-1, "v", "red")]:
        # позиция открывается на следующий день после сигнала: метку ставим
        # на день сигнала, там, где Z пересёк порог
        d = tr.loc[tr["сторона"] == side, "вход"]
        d = z.index[z.index.get_indexer(d) - 1]
        ax[1].scatter(d, z.reindex(d), marker=mark, color=col, s=30, zorder=3,
                      label="купить спред" if side == 1 else "продать спред")
    for x in ax:
        x.axvline(df.index[cut], color="gray", lw=1)
    ax[1].legend(loc="upper left", fontsize=8)
    ax[1].set_title(f"Z-score, окно {res['window']} дней. Слева от серой линии "
                    f"обучение, справа проверка, треугольники — сигналы на вход")
    path = path or f"pair_{a}_{b}.png"
    fig.tight_layout()
    fig.savefig(path, dpi=120)
    print("график:", path)


SHORT = ["a", "b", "уровень", "почему_не_выше", "сигнал", "z_now", "p_adf",
         "half_life", "ev_mean_bp", "n_trades", "avg_net_bp", "t_stat",
         "total_%", "wf_pos_share", "проверить"]

def refresh_snapshot(config_path="screener.yaml", max_age=60):
    """Один расчёт за раз для бота и фоновой рассылки."""
    cfg = yaml.safe_load(Path(config_path).read_text(encoding="utf-8"))
    out = Path(cfg["out_file"])
    with open(".screener-refresh.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if max_age and out.exists() and time.time() - out.stat().st_mtime < max_age:
            return pd.read_csv(out, encoding="utf-8-sig")
        try:
            quoted = refresh_from_site(cfg)
            cfg["_max_price_age_days"] = 14
            table = run(cfg)
            if table.empty:
                raise RuntimeError("Ни одной пары не рассчитано")
            table["quote_mode"] = [
                "последние сделки" if a in quoted and b in quoted else "дневные свечи"
                for a, b in zip(table["a"], table["b"])
            ]
            tmp = out.with_suffix(".tmp")
            table.to_csv(tmp, index=False, encoding="utf-8-sig")
            tmp.replace(out)
            print(f"Расчёт обновлён: {len(table)} пар.", flush=True)
            return table
        except Exception as exc:
            print(f"Обновление скринера не удалось: {type(exc).__name__}: {exc}", flush=True)
            raise

if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("--download", action="store_true",
                      help="сначала выгрузить базу с MOEX ISS")
    args.add_argument("--config", default="screener.yaml")
    args.add_argument("--plot", nargs=2, metavar=("A", "B"))
    args.add_argument("--telegram-bot", action="store_true")
    args.add_argument("--telegram-scan", action="store_true")
    args.add_argument("--market-hours", action="store_true")
    args = args.parse_args()

    cfg = yaml.safe_load(open(args.config, encoding="utf-8"))
    if args.telegram_bot:
        from telegram_notify import run_telegram_bot
        run_telegram_bot(args.config, refresh_snapshot)
        raise SystemExit
    if args.telegram_scan:
        if args.market_hours:
            now = datetime.now(ZoneInfo("Europe/Moscow"))
            if now.weekday() >= 5 or not (590 <= now.hour * 60 + now.minute <= 1430):
                raise SystemExit
        from telegram_notify import notify_signals
        table = refresh_snapshot(args.config, max_age=0)
        if args.market_hours and "price_date" in table:
            today = datetime.now(ZoneInfo("Europe/Moscow")).date().isoformat()
            table = table[table["price_date"] == today]
        if not args.market_hours:
            notify_signals(table, cfg)
        raise SystemExit
    if args.download:
        download(cfg)
    if args.plot:
        plot_pair(*args.plot, cfg)
        raise SystemExit

    table = run(cfg)
    if table.empty:
        raise SystemExit("ни одной пары не проверено")
    pd.set_option("display.width", 250, "display.max_columns", 20,
                  "display.max_colwidth", 60)
    print(table[SHORT].to_string())
    out = cfg["out_file"]
    table.to_csv(out, index=False, encoding="utf-8-sig")
    print("\nполная таблица:", out)

    best = table.iloc[0]
    if best["уровень"] != LEVELS[0] and best.get("n_trades", 0) > 0:
        a, b = best["a"], best["b"]
        print(f"\nбизнес-план {a}/{b}, три прогона:")
        print(business_plan(best, cfg).to_string())
        prices, _, _ = prepare_base(cfg, [a, b])
        df = pd.concat([prices[a], prices[b]], axis=1, keys=["a", "b"]).dropna()
        la, lb = np.log(df["a"]), np.log(df["b"])
        cut = int(len(df) * cfg["screener"]["fit_share"])
        fit = pd.Series(np.arange(len(df)) < cut, index=df.index)
        print(f"\nкарта параметров {a}/{b}, итог теста в %:")
        print(param_map(la, lb, fit, ~fit, cfg["screener"]).round(2).to_string())
        print(f"\nрезультат по годам {a}/{b}:")
        _, res = run_window(la, lb, fit, ~fit, cfg["screener"])
        print(yearly_from_run(res["net"]).to_string(index=False))
