"""metrics.py: результат и сделки (занятие 5, слайд 31)."""
import numpy as np, pandas as pd


def metrics(equity, trades):
    r = equity.pct_change().dropna()
    ann = (equity.iloc[-1] / equity.iloc[0]) ** (252 / len(r)) - 1
    sharpe  = r.mean() / r.std() * np.sqrt(252)
    peak = equity.cummax(); dd = equity / peak - 1
    runs = (dd < 0).astype(int).groupby((dd == 0).cumsum())
    # результат по сделкам: пары вход/выход
    t = trades.copy(); t.columns = ["type", "date", "price", "lots"]
    entries = t[t.type == "buy"].reset_index(drop=True)
    exits = t[t.type != "buy"].reset_index(drop=True)
    # dropna: вход без выхода в конце истории в сделки не попадает
    pnl_bp = ((exits.price / entries.price - 1) * 1e4).dropna()
    wins, losses = pnl_bp[pnl_bp > 0], pnl_bp[pnl_bp <= 0]
    return {"annual": round(ann, 3), "sharpe": round(sharpe, 2),
            "max_dd": round(dd.min(), 3),
            "dd_days": int(runs.cumsum().max()),
            "n_trades": len(pnl_bp), "avg_trade_bp": round(pnl_bp.mean(), 1),
            "win_rate": round((pnl_bp > 0).mean(), 2),
            "profit_factor": round(wins.sum() / -losses.sum(), 2),
            "rr": round(wins.mean() / -losses.mean(), 2)}
