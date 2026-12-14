"""monitor.py: лог, оповещения в Telegram, проверки здоровья, сводка дня.

Занятие 1 (log), занятие 8 (слайды 21, 33, 34).
"""
import os
import time
from pathlib import Path

import pandas as pd
import requests

LOG_FILE = Path("logs") / "bot.log"


def _write(line):
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {line}"
    print(line, flush=True)
    LOG_FILE.parent.mkdir(exist_ok=True)
    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def log(*parts):
    """log("текст") пишет строку. log(market, signal, allowed) пишет строку цикла."""
    if len(parts) == 3 and isinstance(parts[0], dict):
        market, signal, allowed = parts
        quotes = "  ".join(f"{t} {m['bid']:.2f}/{m['ask']:.2f}"
                           for t, m in market.items())
        _write(f"{quotes} | сигнал {signal or '{}'} | разрешено {allowed or '{}'}")
    else:
        _write(" ".join(str(p) for p in parts))


def log_error(where, details):
    _write(f"ОШИБКА {where}: {details}")


def alert(text):
    """Сообщение в Telegram. Без TG_TOKEN и TG_CHAT текст уходит только в лог.

    Отличие от слайда: адрес собирается при вызове. На слайде он собирается
    при импорте, и без переменной TG_TOKEN не запускается даже тест.
    """
    token, chat = os.environ.get("TG_TOKEN"), os.environ.get("TG_CHAT")
    if not (token and chat):
        _write("ОПОВЕЩЕНИЕ (Telegram не настроен): " + text.replace("\n", " | "))
        return
    TG = f"https://api.telegram.org/bot{token}/sendMessage"
    try:
        requests.post(TG, timeout=5, json={"chat_id": chat, "text": text})
    except requests.RequestException as e:
        log_error("telegram", e)


def health(state, feed, broker, cfg):
    problems = []
    if time.time() - state.last_cycle > 3 * cfg["loop_seconds"]:
        problems.append("heartbeat: цикл не завершался")
    if time.time() - feed.last_data_ts > 120:
        problems.append("данные: стакан старше 2 минут")
    if state.positions() != broker.positions():
        problems.append(f"позиции: бот {state.positions()} "
                        f"брокер {broker.positions()}")
    if state.daily_pnl_pct() < -0.75 * cfg["risk"]["max_daily_loss_pct"]:
        problems.append(f"просадка {state.daily_pnl_pct():.1f}% у лимита")
    if state.avg_trade_bp(50) < cfg["stop_rules"]["min_avg_trade_bp"]:
        problems.append("средняя сделка ниже порога на 50 сделках")
    if state.kill_switch:
        problems.append(f"KILL SWITCH: {state.kill_reason}")
    return problems


def daily_summary(state, cfg):
    fills = [f for f in state.fills if f["ts"] > state.day_start_ts]
    fills = [f for f in fills if f["slip_bp"] is not None]
    trades = state.trades_today()
    slip = (sum(f["slip_bp"] for f in fills) / len(fills)) if fills else 0
    lines = [
        f"Сводка {time.strftime('%d.%m')}",
        f"Результат дня: {state.daily_pnl_pct():+.2f}% "
        f"(лимит {cfg['risk']['max_daily_loss_pct']}%)",
        f"Сделок: {len(trades)}, "
        f"средняя {state.avg_trade_bp(len(trades)):+.1f} б.п.",
        f"Проскальзывание: {slip:.1f} б.п. "
        f"(в тесте {cfg['backtest']['slip_bp']})",
        f"Просадка от пика: {state.drawdown_pct():.1f}%",
        f"Позиции: {state.positions() or 'нет'}",
        f"Отклонённых заявок: {state.rejected_today()}",
    ]
    alert("\n".join(lines))
    state.summary_sent = True


def record_fill(state, ticker, decision_mid, fills, lots_wanted):
    """decision_mid: середина спреда в момент сигнала;
       fills: список (цена, лоты) по факту"""
    lots_done = sum(l for _, l in fills)
    total = sum(p * l for p, l in fills)
    avg = total / lots_done if lots_done else None
    slip_bp = (avg / decision_mid - 1) * 1e4 if avg else None
    fill_rate = lots_done / lots_wanted
    state.fills.append({"ticker": ticker, "decision_mid": decision_mid,
                        "avg": avg, "slip_bp": slip_bp,
                        "fill_rate": fill_rate, "ts": time.time()})
    return slip_bp, fill_rate


def slippage_report(state):
    df = pd.DataFrame(state.fills)
    return df.groupby("ticker")["slip_bp"].agg(["mean", "median",
                                                 "count"])
