"""main.py: главный цикл бота.

Занятие 1 (слайд 58) плюс сверка при старте, проверки здоровья и сводка дня
из занятия 8 (слайды 18, 33, 34).

    python main.py            песочница брокера, нужен TOKEN в файле .env
    python main.py --demo     без сети и токена, цены случайные
    python main.py --demo --cycles 5
"""
import argparse
import datetime as dt
import os
import time

import yaml
from dotenv import load_dotenv

from execution import Broker, Execution, reconcile
from monitor import alert, daily_summary, health, log, log_error
from risk import Risk
from state import State
from strategy import Strategy

args = argparse.ArgumentParser()
args.add_argument("--demo", action="store_true")
args.add_argument("--cycles", type=int, default=0, help="0: работать без остановки")
args = args.parse_args()

load_dotenv()
cfg = yaml.safe_load(open("config.yaml", encoding="utf-8"))
STATE_FILE = cfg.get("state_file", "state.json")
state = State.load(STATE_FILE, capital=cfg.get("capital", 1_000_000))

if args.demo:
    from demo import DemoFeed
    feed, ACCOUNT = DemoFeed(cfg), "demo"
else:
    from feed import Feed
    cfg["token"] = os.environ["TOKEN"]             # токен живёт в .env
    feed, ACCOUNT = Feed(cfg), os.environ["ACCOUNT_ID"]

client = feed.client
strategy, risk = Strategy(cfg), Risk(cfg, state)
execution = Execution(cfg, state, client, ACCOUNT, feed.ticker_by_figi, feed.lot)
broker = Broker(client, ACCOUNT, feed.ticker_by_figi)

# сверка при старте: расхождение с брокером останавливает торговлю
diffs = reconcile(state, client, ACCOUNT, feed.ticker_by_figi)
if diffs:
    log_error("reconcile", diffs)
    state.kill(f"позиции расходятся с брокером: {diffs}")

day, cycle, reported = dt.date.today(), 0, set()
while True:
    now = dt.datetime.now()
    if now.date() != day:                       # новый торговый день
        day = now.date()
        state.new_day()
    market = feed.snapshot()                # свечи и стакан по тикерам
    state.mark({t: (m["bid"] + m["ask"]) / 2 for t, m in market.items()})
    signal = strategy.decide(market, state) # {"SBER": +1} или {}
    allowed = risk.check(signal, market)    # может урезать или обнулить
    for t, level in state.stops.items():    # стоп живёт у брокера и в боте
        if state.position(t) > 0 and market[t]["bid"] <= level:
            allowed[t] = {"lots": 0, "stop": None}
            log(f"СТОП {t}: bid {market[t]['bid']:.2f} ниже {level:.2f}")
    execution.apply(allowed, market)        # заявки в песочницу
    execution.sync()
    state.last_cycle = time.time()
    state.save(STATE_FILE)
    log(market, signal, allowed)

    problems = health(state, feed, broker, cfg)
    for p in problems:
        if p not in reported:                   # одно оповещение на проблему
            alert(p)
    reported = set(problems)
    if now.hour == 19 and not state.summary_sent:
        daily_summary(state, cfg)

    cycle += 1
    if args.cycles and cycle >= args.cycles:
        break
    time.sleep(cfg["loop_seconds"])
