"""pairs_data.py: база истории для скринера пар (занятие 2, практика «база истории»).

Правила занятия 2, которые здесь выполняются:
  список бумаг берём у биржи и сохраняем с датой в имени (слайд 35-36)
  один parquet на бумагу, проверка check() при каждой выгрузке (слайд 37)
  сырая и скорректированная версии хранятся отдельно (слайды 28, 41)
  папка базы с версией data_v1, рядом описание базы (слайд 40)
  скачок больше 30% не удаляем молча: корректируем сплит или исключаем
  бумагу с указанием причины (слайды 37, 39)
"""
from datetime import date
from itertools import combinations
from pathlib import Path

import numpy as np
import pandas as pd

from feed import INDEX_BASE, adjust_splits, build_base, check, securities

PRICE_COLS = ["open", "high", "low", "close"]


# 1. Какие пары проверять ---------------------------------------------------

def exchange_list(cfg):
    """Последний сохранённый список бумаг TQBR (universe_ГГГГ-ММ-ДД.csv).

    Нет файла (учебные данные): список равен бумагам из папки с сырыми данными.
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
    secs = securities()                                 # функция занятия 2
    secs.to_csv(base / f"universe_{date.today()}.csv", index=False)
    pairs = candidate_pairs(cfg, secs["SECID"])
    tickers = sorted({t for p in pairs for t in p})
    print(f"пар к проверке {len(pairs)}, бумаг {len(tickers)}")
    build_base(tickers, cfg["start"], folder=str(raw))
    build_base([cfg["index"]], cfg["start"], folder=str(raw), base=INDEX_BASE)


# 3. Корректировка и описание базы -----------------------------------------

def adjust_dividends(df, divs):
    """Цены до отсечки умножаем на k = 1 - D/P (занятие 2, слайд 28).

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
        splits = cfg.get("splits", {}).get(t)
        if splits:
            df = adjust_splits(df, splits)              # функция занятия 2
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
    """README базы: источник, период, часовой пояс, исключения (слайд 40)."""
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
