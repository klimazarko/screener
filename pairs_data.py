"""pairs_data.py: база истории для скринера пар.

Правила работы с данными:
  список бумаг берём у биржи и сохраняем с датой в имени
  один parquet на бумагу, проверка check() при каждой выгрузке
  сырая и скорректированная версии хранятся отдельно
  папка базы с версией (data_v1), рядом описание базы
  скачок больше 30% не удаляем молча: корректируем сплит или исключаем
  бумагу с указанием причины
"""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from concurrent.futures import ThreadPoolExecutor
from itertools import combinations
from pathlib import Path

import numpy as np
import pandas as pd

from moex import (BASE, INDEX_BASE, adjust_splits, build_base, candles, check,
                  last_prices, securities)

PRICE_COLS = ["open", "high", "low", "close"]


# 1. Какие пары проверять ---------------------------------------------------

def exchange_list(cfg):
    """Последний сохранённый список бумаг TQBR (universe_ГГГГ-ММ-ДД.csv).

    Нет файла: список равен бумагам из папки с сырыми данными.
    """
    base = Path(cfg["base_folder"])
    files = sorted(base.glob("universe_*.csv"))
    if files:
        return list(pd.read_csv(files[-1])["SECID"]), files[-1].name
    raw = Path(cfg["raw_folder"])
    return sorted(p.stem for p in raw.glob("*.parquet")), "файлы в " + str(raw)


def candidate_pairs(cfg, secids):
    """Пары обычка/преф находим по списку биржи: есть X и XP.

    Секторные пары: все сочетания внутри группы из настроек.
    Пара остаётся, только если обе бумаги есть в списке биржи на дату.
    """
    secids = set(secids)
    pairs = []
    if cfg.get("auto_pref_pairs", True):
        pairs += [(t, t + "P") for t in sorted(secids) if t + "P" in secids]
    pairs += [tuple(p) for p in cfg.get("pairs", [])]
    for group in cfg.get("groups", []):
        pairs += list(combinations(group, 2))
    pairs = [p for p in dict.fromkeys(pairs) if p[0] in secids and p[1] in secids]
    return pairs


# 2. Выгрузка сырых данных --------------------------------------------------

def download(cfg):
    """Одна команда пересобирает базу: список биржи, свечи бумаг и индекса."""
    base, raw = Path(cfg["base_folder"]), Path(cfg["raw_folder"])
    raw.mkdir(parents=True, exist_ok=True)
    secs = securities()
    secs.to_csv(base / f"universe_{date.today()}.csv", index=False)
    pairs = candidate_pairs(cfg, secs["SECID"])
    tickers = sorted({t for p in pairs for t in p})
    print(f"пар к проверке {len(pairs)}, бумаг {len(tickers)}")
    build_base(tickers, cfg["start"], folder=str(raw))
    build_base([cfg["index"]], cfg["start"], folder=str(raw), base=INDEX_BASE)


def refresh_from_site(cfg):
    """Докачивает хвост свечей через сайт; сохраняет историю между запусками."""
    base, raw = Path(cfg["base_folder"]), Path(cfg["raw_folder"])
    base.mkdir(parents=True, exist_ok=True)
    raw.mkdir(parents=True, exist_ok=True)
    today = datetime.now(ZoneInfo("Europe/Moscow")).date()
    files = sorted(base.glob("universe_*.csv"))
    if not files or files[-1].stem != f"universe_{today}":
        try:
            secs = securities()
            if secs.empty:
                raise ValueError("Пустой список бумаг")
            secs.to_csv(base / f"universe_{today}.csv", index=False)
        except (OSError, ValueError, KeyError) as exc:
            if not files:
                raise RuntimeError("Не удалось получить список бумаг с сайта") from exc
            print("Используется сохранённый список бумаг.", flush=True)
        except Exception:
            if not files:
                raise RuntimeError("Не удалось получить список бумаг с сайта") from None
            print("Используется сохранённый список бумаг.", flush=True)
    secids, _ = exchange_list(cfg)
    pairs = candidate_pairs(cfg, secids)
    tickers = sorted({t for pair in pairs for t in pair} | {cfg["index"]})
    if not pairs:
        raise RuntimeError("В списке бумаг нет пар")

    def update(t):
        path = raw / f"{t}.parquet"
        old = pd.read_parquet(path) if path.exists() else None
        start = cfg["start"]
        if old is not None and not old.empty:
            start = max(pd.Timestamp(cfg["start"]), old.index[-1] - timedelta(days=7)).date().isoformat()
        fresh = candles(t, start, base=INDEX_BASE if t == cfg["index"] else BASE)
        if fresh.empty:
            print(f"Сайт не вернул новых свечей для {t}.", flush=True)
            return
        merged = pd.concat([old, fresh]) if old is not None else fresh
        merged = merged[~merged.index.duplicated(keep="last")].sort_index()
        tmp = path.with_suffix(".tmp")
        merged.to_parquet(tmp)
        tmp.replace(path)

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(update, tickers))

    # Если сайт отдаёт последние сделки, обновляем дневную свечу как в браузере.
    # При недоступности котировок остаются дневные свечи, полученные выше.
    quoted = set()
    try:
        quotes = last_prices()
    except Exception as exc:
        print(f"Последние сделки недоступны ({type(exc).__name__}); используются свечи.", flush=True)
        return quoted
    for _, q in quotes.iterrows():
        t, price, volume = q["SECID"], q["LAST"], q["VOLTODAY"]
        day = str(q["SYSTIME"])[:10]
        if t not in tickers or not pd.notna(price) or not pd.notna(volume) or price <= 0 or volume <= 0:
            continue
        if day != today.isoformat():
            continue
        path = raw / f"{t}.parquet"
        if not path.exists():
            continue
        df = pd.read_parquet(path)
        stamp = pd.Timestamp(day)
        if df.empty or df.index[-1].normalize() > stamp:
            continue
        if df.index[-1].normalize() == stamp:
            ix = df.index[-1]
            df.loc[ix, "close"] = price
            df.loc[ix, "high"] = max(df.loc[ix, "high"], price)
            df.loc[ix, "low"] = min(df.loc[ix, "low"], price)
            df.loc[ix, "volume"] = volume
        else:
            df.loc[stamp] = [price, price, price, price, volume]
        tmp = path.with_suffix(".tmp")
        df.to_parquet(tmp)
        tmp.replace(path)
        quoted.add(t)
    return quoted


# 3. Корректировка и описание базы -----------------------------------------

def adjust_dividends(df, divs):
    """Цены до отсечки умножаем на k = 1 - D/P.

    P берём на последний день торгов перед отсечкой. Объём не меняется.
    divs: строки dividends.csv одной бумаги (date = дата закрытия реестра, amount).
    """
    out = df.copy()
    used = []
    for _, d in divs.sort_values("date").iterrows():
        # первый день без дивиденда: при расчётах T+1 (с 31.07.2023) это день
        # закрытия реестра, при T+2 (раньше) торговый день перед ним
        ex = int(out.index.searchsorted(pd.Timestamp(d["date"])))
        if ex >= len(out):                              # отсечка после конца истории
            continue
        if pd.Timestamp(d["date"]) < pd.Timestamp("2023-07-31"):
            ex -= 1
        if ex <= 0:                                     # отсечка до начала истории
            continue
        before = np.arange(len(out)) < ex
        p = out["close"].iloc[ex - 1]
        if d["amount"] / p > 0.5:                       # так не бывает: ошибка в файле
            used.append(f"{d['date']:%Y-%m-%d} пропущен ({d['amount']} при цене {p:.2f})")
            continue
        k = 1 - d["amount"] / p
        p_ex = out["close"].iloc[ex]
        # дивиденд не сходится с ценой: без поправки скачка нет, с поправкой он
        # больше 30%. Так бывает, когда в источнике дивидендов ошибка в дате
        if abs(p_ex / (p * k) - 1) > 0.3 and abs(p_ex / p - 1) <= 0.3:
            used.append(f"{d['date']:%Y-%m-%d} не сходится с ценой, пропущен")
            continue
        out.loc[before, PRICE_COLS] = out.loc[before, PRICE_COLS] * k
        used.append(f"{d['date']:%Y-%m-%d} {d['amount']}")
    return out, used


def prepare_base(cfg, tickers):
    """Сырые свечи -> проверки -> сплиты и дивиденды -> папка adj.

    Возвращает цены закрытия, обороты и таблицу базы (она же идёт в описание).
    """
    raw, adj = Path(cfg["raw_folder"]), Path(cfg["adj_folder"])
    adj.mkdir(parents=True, exist_ok=True)
    div_file = cfg.get("dividends_file")
    divs = (pd.read_csv(div_file, parse_dates=["date"])
            if div_file and Path(div_file).exists() else None)

    prices, turnover, rows = {}, {}, []
    for t in tickers:
        row = {"бумага": t, "строк": 0, "период": "", "проблемы": "",
               "сплиты": "", "дивиденды": "", "исключена": ""}
        path = raw / f"{t}.parquet"
        if not path.exists():
            row["исключена"] = "нет файла"
            rows.append(row)
            continue
        df = pd.read_parquet(path)
        df = df[~df.index.duplicated()].sort_index()
        max_age = cfg.get("_max_price_age_days")
        if df.empty or (max_age is not None and
                        (datetime.now(ZoneInfo("Europe/Moscow")).date() - df.index[-1].date()).days > max_age):
            row["исключена"] = "нет свежих свечей"
            rows.append(row)
            continue
        splits = cfg.get("splits", {}).get(t)
        if splits:
            df = adjust_splits(df, splits)
            row["сплиты"] = "; ".join(f"{d} {k}:1" for d, k in splits)
        if divs is not None:
            df, used = adjust_dividends(df, divs[divs["ticker"] == t])
            row["дивиденды"] = f"{len(used)} шт." if used else "нет в файле"
        problems = check(df)                            # проверка после поправок
        zero = (df["volume"] <= 0).mean()
        if zero > cfg["max_zero_volume"]:
            problems.append(f"дней без торгов {zero:.0%}")
        # праздники дают паузу до 10 дней; месяц без торгов это остановка бумаги
        gap = df.index.to_series().diff().dt.days.max()
        if gap > cfg.get("max_gap_days", 30):
            problems.append(f"остановка торгов {int(gap)} дн.")
        row.update({"строк": len(df), "проблемы": ", ".join(problems) or "OK",
                    "период": f"{df.index[0]:%Y-%m-%d} .. {df.index[-1]:%Y-%m-%d}"})
        # пропуски больше 5 дней бывают у всех бумаг в праздники: это норма (длинные остановки отсеяны выше)
        serious = [p for p in problems if not p.startswith("пропуск")]
        if serious:
            row["исключена"] = ", ".join(serious)
        else:
            df.to_parquet(adj / f"{t}.parquet")
            prices[t] = df["close"]
            turnover[t] = (df["close"] * df["volume"]).tail(21).mean()
        rows.append(row)
    return prices, turnover, pd.DataFrame(rows)


def load_index(cfg):
    path = Path(cfg["raw_folder"]) / f"{cfg['index']}.parquet"
    return pd.read_parquet(path)["close"] if path.exists() else None


def md_table(df):
    """Таблица в markdown без дополнительных библиотек."""
    head = "| " + " | ".join(df.columns) + " |"
    sep = "|" + "---|" * len(df.columns)
    body = ["| " + " | ".join(str(v) for v in row) + " |" for row in df.values]
    return [head, sep, *body]


def describe_base(cfg, table, list_source):
    """README базы: источник, период, часовой пояс, исключения."""
    lines = [f"# Описание базы {Path(cfg['base_folder']).name}", "",
             f"- источник: {cfg.get('source', 'MOEX ISS, режим TQBR, дневные свечи')}",
             f"- список бумаг: {list_source}",
             f"- начало истории: {cfg.get('start', 'из файлов')}",
             f"- описание собрано: {date.today()}",
             "- таймфрейм: 1 день, время московское, как отдаёт ISS",
             f"- сырые свечи: {cfg['raw_folder']}, скорректированные: {cfg['adj_folder']}",
             "- поправки: сплиты из настроек (splits), дивиденды k = 1 - D/P "
             f"из {cfg.get('dividends_file')}",
             "- пересборка одной командой: python pairs_screener.py --download", "",
             "## Бумаги", "", *md_table(table), ""]
    excluded = table[table["исключена"] != ""]
    lines += ["## Исключены", ""]
    lines += ([f"- {r['бумага']}: {r['исключена']}" for _, r in excluded.iterrows()]
              or ["- нет"])
    path = Path(cfg["base_folder"]) / "README_data.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
