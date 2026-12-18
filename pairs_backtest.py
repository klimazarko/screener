"""pairs_backtest.py: правила пары и честный бэктест.

Правила: вход при |Z| от z_in, выход при возврате к z_out, стоп при z_stop,
выход по времени через несколько полураспадов.
Позиция сдвинута на день (сигнал вчера, позиция сегодня), издержки
считаются на каждой смене позиции, 4 операции на круг.
Проверки: тест на заглядывание (сдвиг на бар), итог по годам из тех же сделок,
карта параметров.
"""
import numpy as np, pandas as pd

from pairs_research import fit_pair, z_window, zscore


# 1. Сигналы ---------------------------------------------------------------

def signals(z, z_in, z_out, z_stop, max_days):
    """+1 купили спред (A купили, B продали), -1 продали спред, 0 вне рынка.

    Вход: |Z| дошёл до z_in, но ещё не за стопом.
    Выход: Z вернулся ближе z_out к среднему (или перелетел его), стоп, если
    Z ушёл дальше z_stop в ту же сторону, или max_days дней в сделке.
    Стоп смотрит на сторону сделки, а не на модуль Z: если Z за день
    перелетел с +2 на -3,6, это прибыльный возврат, а не стоп. От этого зависит стоимость риска в бизнес-плане.
    Возвращает позицию на каждый день и причину каждого выхода по порядку.
    """
    pos, days, out, reasons = 0, 0, [], []
    for v in z:
        if pos == 0:
            if z_in <= v < z_stop:
                pos, days = -1, 0
            elif -z_stop < v <= -z_in:
                pos, days = 1, 0
        else:
            days += 1
            reason = None
            # смотрим на Z со стороны позиции: x > 0 значит спред ещё не вернулся
            x = -pos * v
            if x < z_out:                   # дошёл до среднего или перелетел его
                reason = "возврат"
            elif x > z_stop:                # ушёл дальше против нас: связь рвётся
                reason = "стоп"
            elif days >= max_days:
                reason = "время"
            if reason:
                pos = 0
                reasons.append(reason)
        out.append(pos)
    return pd.Series(out, index=z.index), reasons


# 2. Бэктест ---------------------------------------------------------------

def backtest_pair(la, lb, beta, z, s, max_days, cost_mult=1.0, lag=1):
    """Дневной бэктест пары.

    Позиция сдвинута на lag баров: сигнал вчера, позиция сегодня.
    Капитал делится на ноги как 1 : β, β не меняется внутри сделки.
    Издержки: каждая операция стоит fee + slip от объёма ноги. На входе
    две операции (обе ноги), на выходе ещё две: всего 2 x (fee + slip)
    от капитала пары.
    """
    side_cost = (s["fee"] + s["slip_bp"] / 1e4) * cost_mult
    sig, reasons = signals(z, s["z_in"], s["z_out"], s["z_stop"], max_days)
    pos = sig.shift(lag).fillna(0)
    spread_ret = (la.diff() - beta * lb.diff()).fillna(0) / (1 + abs(beta))
    gross = pos * spread_ret
    trade = pos.diff().abs().fillna(pos.abs())          # 1 на входе и на выходе
    net = gross - trade * side_cost

    rows = []
    block = (pos != pos.shift()).cumsum()
    for _, part in pos.groupby(block):
        if part.iloc[0] == 0:
            continue
        g = gross.loc[part.index].sum()
        rows.append({"вход": part.index[0], "дней": len(part),
                     "сторона": int(part.iloc[0]), "gross_bp": g * 1e4,
                     "net_bp": (g - 2 * side_cost) * 1e4})
    trades = pd.DataFrame(rows, columns=["вход", "дней", "сторона",
                                         "gross_bp", "net_bp"])
    # причина выхода по порядку сделок; последняя может быть ещё открыта
    trades["выход"] = (reasons + ["открыта"] * len(trades))[:len(trades)]
    return net, trades


def stats(net, trades):
    """Метрики на дневных доходностях пары."""
    equity = (1 + net).cumprod()
    dd = equity / equity.cummax() - 1
    years = len(net) / 252
    total = equity.iloc[-1] - 1
    cagr = (1 + total) ** (1 / years) - 1 if years > 0 else np.nan
    downside = net[net < 0].std() * np.sqrt(252)          # downside deviation
    vol = net.std() * np.sqrt(252)
    n = len(trades)
    pnl = trades["net_bp"]
    wins, losses = pnl[pnl > 0], pnl[pnl <= 0]
    std = pnl.std() if n > 1 else np.nan
    return {"n_trades": n,
            "trades_year": round(n / years, 1) if years else 0,
            "avg_gross_bp": round(trades["gross_bp"].mean(), 1) if n else np.nan,
            "avg_net_bp": round(pnl.mean(), 1) if n else np.nan,
            "t_stat": round(pnl.mean() / std * np.sqrt(n), 2) if n > 1 and std > 0 else np.nan,
            "share_pos": round((pnl > 0).mean(), 2) if n else np.nan,
            "profit_factor": round(wins.sum() / -losses.sum(), 2) if len(losses) and losses.sum() < 0 else np.nan,
            "days_avg": round(trades["дней"].mean(), 1) if n else np.nan,
            "bp_per_day": round(pnl.sum() / trades["дней"].sum(), 1) if n else np.nan,
            "total_%": round(total * 100, 2),
            "cagr_%": round(cagr * 100, 2),
            "vol_%": round(vol * 100, 2),
            "sharpe": round(net.mean() / net.std() * np.sqrt(252), 2) if net.std() > 0 else 0.0,
            "sortino": round(net.mean() * 252 / downside, 2) if downside > 0 else np.nan,
            "max_dd_%": round(dd.min() * 100, 2),
            "calmar": round(cagr / -dd.min(), 2) if dd.min() < 0 else np.nan}


# 3. Одно окно: подбор на fit, торговля на test ------------------------------

def run_window(la, lb, fit, test, s, cost_mult=1.0, lag=1):
    """Всё, что знает стратегия, берётся только из окна fit.

    fit, test: булевы маски по датам. β, полураспад, окно Z и нижняя
    граница σ считаются на fit. Торговля и метрики только на test.
    """
    f = fit_pair(la[fit], lb[fit], s["beta_short_days"])
    hl = f["half_life"]
    if not np.isfinite(hl) or hl <= 0:
        return f, None
    window = z_window(hl, s)
    max_days = max(5, int(round(s["max_hold_hl"] * hl)))
    spread = la - f["beta"] * lb
    floor = spread[fit].std() * s["sigma_floor"]
    z = zscore(spread, window, floor)
    net, trades = backtest_pair(la[test], lb[test], f["beta"], z[test], s,
                                max_days, cost_mult=cost_mult, lag=lag)
    return f, {"window": window, "max_days": max_days, "z": z,
               "spread": spread, "net": net, "trades": trades}


def walk_forward_pair(la, lb, s, years_fit=2):
    """Walk-forward: два года подбор, следующий год проверка."""
    rows, yr = [], la.index.year
    for y in range(yr.min() + years_fit, yr.max() + 1):
        fit = (yr >= y - years_fit) & (yr < y)
        test = yr == y
        if fit.sum() < 250 or test.sum() < 60:
            continue
        f, res = run_window(la, lb, fit, test, s)
        if res is None:
            rows.append({"year": y, "n_trades": 0, "total_%": 0.0})
            continue
        st = stats(res["net"], res["trades"])
        rows.append({"year": y, "n_trades": st["n_trades"],
                     "total_%": st["total_%"], "sharpe": st["sharpe"]})
    return pd.DataFrame(rows)


def yearly_from_run(net, min_days=20):
    """Итог по календарным годам из тех же сделок, что и в основном прогоне.

    net: дневная доходность на проверочном окне (индекс по датам). Год, в котором
    меньше min_days дней, пропускаем. Годы дают тот же итог, что и «Доходность»."""
    rows = []
    for y, g in net.groupby(net.index.year):
        if len(g) >= min_days:
            rows.append({"year": int(y), "total_%": round(((1 + g).prod() - 1) * 100, 2)})
    return pd.DataFrame(rows, columns=["year", "total_%"])


def param_map(la, lb, fit, test, s, z_ins=(1.5, 2.0, 2.5), z_outs=(0.0, 0.5, 1.0)):
    """Карта параметров: устойчивый результат выглядит плато,
    одинокий пик описывает шум. Возвращает итог теста в % по сетке."""
    grid = {}
    for zi in z_ins:
        for zo in z_outs:
            _, res = run_window(la, lb, fit, test, {**s, "z_in": zi, "z_out": zo})
            grid[(zi, zo)] = stats(res["net"], res["trades"])["total_%"] if res else np.nan
    out = pd.Series(grid).unstack()
    out.index.name, out.columns.name = "z_in", "z_out"
    return out
