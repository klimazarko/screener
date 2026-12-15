"""tests/test_pairs_screener.py: проверки скринера пар на реальных данных.

Все цены в тестах настоящие: снимок дневных свечей Мосбиржи из
tests/data/real (см. tests/real.py), дивиденды из dividends.csv.
Ожидаемые значения считаются в самих тестах независимым способом,
а для конкретных пар записан реальный результат на этом снимке.
"""
import itertools

import numpy as np
import pandas as pd
import pytest
import yaml

import real
from moex import adjust_splits, check
from pairs_backtest import backtest_pair, run_window, signals
from pairs_data import adjust_dividends, candidate_pairs, prepare_base
from pairs_research import event_study_z, zscore
from pairs_screener import grade, screen_pair

CFG = yaml.safe_load(open("screener.yaml", encoding="utf-8"))
S, G = CFG["screener"], CFG["grade"]
IMOEX = pd.read_csv(real.DATA / "IMOEX.csv", index_col=0, parse_dates=True)["close"]
TICKERS = ["TATN", "TATNP", "SBER", "SBERP", "LKOH", "ROSN", "SNGS", "SNGSP",
           "VTBR", "GAZP", "CBOM", "BSPB", "MTLR", "MTLRP"]
PRICES = real.prices(*TICKERS)


def cfg(turnover=1e9, **extra):
    return {"screener": dict(S), "grade": dict(G), "no_short": [],
            "_turnover": {t: turnover for t in TICKERS}, **extra}


def logs(a, b):
    df = pd.concat([PRICES[a], PRICES[b]], axis=1, keys=["a", "b"]).dropna()
    return np.log(df["a"]), np.log(df["b"])


def window(a, b):
    """Окно проверки пары: Z и всё остальное, как считает скринер."""
    la, lb = logs(a, b)
    cut = int(len(la) * S["fit_share"])
    fit = pd.Series(np.arange(len(la)) < cut, index=la.index)
    return run_window(la, lb, fit, ~fit, S)


def real_dividends(ticker):
    d = pd.read_csv("dividends.csv", parse_dates=["date"])
    return d[d["ticker"] == ticker]


# данные ---------------------------------------------------------------------

def test_dividend_adjustment_k_on_real_sber_dividends():
    """Цены до отсечки умножаются на k = 1 - D/P, после отсечки и объём не меняются."""
    df = real.raw("SBER")
    divs = real_dividends("SBER")
    divs = divs[(divs["date"] > "2023-08-01") & (divs["date"] < df.index[-1])]
    assert len(divs) >= 2                             # в снимке есть реальные выплаты
    for _, d in divs.iterrows():
        adj, used = adjust_dividends(df, divs[divs["date"] == d["date"]])
        ex = df.index.get_loc(d["date"])              # с 31.07.2023 отсечка T+1
        k = 1 - d["amount"] / df["close"].iloc[ex - 1]
        assert len(used) == 1 and "пропущен" not in used[0]
        assert np.allclose(adj["close"].iloc[:ex], df["close"].iloc[:ex] * k)
        assert np.allclose(adj["close"].iloc[ex:], df["close"].iloc[ex:])
        assert (adj["volume"] == df["volume"]).all()
        # дневная доходность в день отсечки очищена от дивиденда
        assert np.isclose(adj["close"].iloc[ex] / adj["close"].iloc[ex - 1],
                          df["close"].iloc[ex] / df["close"].iloc[ex - 1] / k)


def test_dividend_that_does_not_match_price_is_skipped():
    """Дивиденд в файле поставлен на день, когда цена не падала: данные с ошибкой.
    С поправкой на реальной цене появился бы ложный скачок, поэтому он пропускается."""
    df = real.raw("SBER")
    quiet = df.index[200]                             # обычный день без отсечки
    amount = 0.4 * df["close"].iloc[199]              # дивиденд 40% цены
    adj, used = adjust_dividends(df, pd.DataFrame({"date": [quiet], "amount": [amount]}))
    assert np.allclose(adj["close"], df["close"]) and "пропущен" in used[0]


def test_pref_pairs_from_exchange_list():
    c = {"auto_pref_pairs": True, "pairs": [], "groups": [["SBER", "VTBR", "GAZP"]]}
    pairs = candidate_pairs(c, ["SBER", "SBERP", "VTBR", "TATN", "TATNP", "LKOH"])
    assert ("SBER", "SBERP") in pairs and ("TATN", "TATNP") in pairs
    assert ("SBER", "VTBR") in pairs
    assert all("GAZP" not in p for p in pairs)       # бумаги нет в списке биржи


def test_real_split_excluded_until_corrected(tmp_path):
    """Реальная консолидация ВТБ 5000 к 1 (15.07.2024): скачок цены больше 30%
    не удаляется молча, бумага исключается с причиной. После записи сплита
    в настройки она возвращается в базу, и скачка в данных нет."""
    real.write_raw_folder(tmp_path / "raw", ["VTBR"])
    c = {"raw_folder": str(tmp_path / "raw"), "adj_folder": str(tmp_path / "adj"),
         "max_zero_volume": 0.05, "max_gap_days": 30, "splits": {}}
    prices, _, table = prepare_base(c, ["VTBR"])
    assert "VTBR" not in prices and "скачок" in table["исключена"].iloc[0]
    c["splits"] = {"VTBR": [list(x) for x in real.SPLITS["VTBR"]]}
    prices, _, table = prepare_base(c, ["VTBR"])
    assert "VTBR" in prices and table["исключена"].iloc[0] == ""
    assert prices["VTBR"].pct_change().abs().max() < 0.3


def test_adjust_splits_keeps_traded_value():
    """Поправка на сплит меняет цены и объём в обратных пропорциях,
    оборот в рублях остаётся тем же."""
    df = real.raw("VTBR").dropna()
    adj = adjust_splits(df, real.SPLITS["VTBR"])
    before = adj.index < "2024-07-15"
    assert np.allclose((adj["close"] * adj["volume"])[before],
                       (df["close"] * df["volume"])[before])
    assert check(adj) == [] or "скачок" not in " ".join(check(adj))


def test_trading_halt_over_a_month_excluded(tmp_path):
    """Остановка торгов дольше месяца склеивает данные через дыру: бумага
    исключается. Праздничные паузы настоящих данных (до 10 дней) проходят."""
    sber = real.raw("SBER")
    halted = sber.drop(sber.index[300:360])          # из реальных данных убраны 60 торговых дней
    real.write_raw_folder(tmp_path / "raw", ["SBER"])
    halted.to_parquet(tmp_path / "raw" / "HALT.parquet")
    c = {"raw_folder": str(tmp_path / "raw"), "adj_folder": str(tmp_path / "adj"),
         "max_zero_volume": 0.05, "max_gap_days": 30, "splits": {}}
    prices, _, table = prepare_base(c, ["SBER", "HALT"])
    assert "SBER" in prices and "HALT" not in prices
    assert "остановка" in table.set_index("бумага").loc["HALT", "исключена"]


# Z-score и событийный анализ --------------------------------------------------

def test_zscore_window_ends_yesterday():
    """Сегодняшнее значение не входит в окно: среднее и σ считаются по вчерашним."""
    la, lb = logs("TATN", "TATNP")
    s = (la - lb).iloc[:100]
    z1 = zscore(s, 20, 0.0)
    s2 = s.copy()
    s2.iloc[-1] += 0.2                               # сдвигаем только последний день
    z2 = zscore(s2, 20, 0.0)
    mean, std = s.iloc[-21:-1].mean(), s.iloc[-21:-1].std()
    assert np.isclose(z2.iloc[-1], (s2.iloc[-1] - mean) / std)
    assert np.allclose(z1.iloc[:-1], z2.iloc[:-1], equal_nan=True)


def test_sigma_floor_limits_z_in_quiet_periods():
    """Нижняя граница σ не даёт Z раздуваться, когда спред почти стоит."""
    la, lb = logs("SBER", "SBERP")
    s = la - lb
    rolling = s.rolling(20).std().shift(1)
    floor = float(rolling.quantile(0.6))             # граница выше σ в 60% дней
    z_free, z_floor = zscore(s, 20, 0.0), zscore(s, 20, floor)
    active = rolling < floor
    assert active.sum() > 100                        # граница работала в реальных днях
    assert (z_floor.abs() <= z_free.abs() + 1e-12)[rolling.notna()].all()
    mean = s.rolling(20).mean().shift(1)
    expected = (s - mean) / rolling.clip(lower=floor)
    assert np.allclose(z_floor.dropna(), expected.dropna())


def test_event_study_counts_only_first_day_of_series():
    """Событие это первый день серии с |Z| >= порога, а не каждый такой день."""
    f, res = window("TATN", "TATNP")
    z, spread = res["z"].dropna(), res["spread"]
    horizon = 5
    ev = event_study_z(spread.reindex(z.index), z, S["z_in"], horizon, f["beta"])
    hot = z.abs() >= S["z_in"]
    # серия по знаку: смена знака внутри серии это тоже новое событие
    up, down = z >= S["z_in"], z <= -S["z_in"]
    firsts = (up & ~up.shift(fill_value=False)) | (down & ~down.shift(fill_value=False))
    n_expected = int(firsts.iloc[: len(z) - horizon].sum())
    assert hot.sum() > firsts.sum()                  # в реальных данных серии длиннее одного дня
    assert ev["n"] == n_expected


def test_real_pair_spread_moves_toward_mean_after_event():
    """На реальной паре обычка/преф после события спред в среднем возвращается."""
    f, res = window("TATN", "TATNP")
    z = res["z"].dropna()
    ev = event_study_z(res["spread"].reindex(z.index), z, S["z_in"], 5, f["beta"])
    assert ev["n"] >= 5 and ev["mean_bp"] > 0


# правила и бэктест ------------------------------------------------------------

def exits(pos):
    """Номера дней, в которые позиция закрылась."""
    return [i for i in range(1, len(pos)) if pos.iloc[i - 1] != 0 and pos.iloc[i] == 0]


def test_signal_rules_hold_on_every_real_day():
    """На реальных Z шести пар каждое решение сверяется с правилами из описания."""
    pairs = [("TATN", "TATNP"), ("SBER", "SBERP"), ("LKOH", "ROSN"),
             ("SNGS", "SNGSP"), ("MTLR", "MTLRP"), ("CBOM", "BSPB")]
    seen = set()
    for a, b in pairs:
        _, res = window(a, b)
        z = res["z"].dropna()
        pos, reasons = signals(z, S["z_in"], S["z_out"], S["z_stop"], res["max_days"])
        assert set(pos.unique()) <= {-1, 0, 1}
        ex = exits(pos)
        assert len(ex) == len(reasons)
        for i, why in zip(ex, reasons):
            side = pos.iloc[i - 1]
            x = -side * z.iloc[i]                    # > 0: спред ещё не вернулся
            if why == "возврат":
                assert x < S["z_out"]
            elif why == "стоп":
                assert x > S["z_stop"]
            else:
                assert S["z_out"] <= x <= S["z_stop"]
            seen.add(why)
        for i in range(1, len(pos)):                 # вход только на допустимом Z
            if pos.iloc[i - 1] == 0 and pos.iloc[i] != 0:
                v = z.iloc[i]
                assert (S["z_in"] <= v < S["z_stop"] and pos.iloc[i] == -1) or \
                       (-S["z_stop"] < v <= -S["z_in"] and pos.iloc[i] == 1)
    assert {"возврат", "стоп"} <= seen


def test_real_time_exit_after_max_days():
    """Реальная сделка SBER/SBERP, закрытая по времени: ровно max_days дней в позиции."""
    _, res = window("SBER", "SBERP")
    z = res["z"].dropna()
    pos, reasons = signals(z, S["z_in"], S["z_out"], S["z_stop"], res["max_days"])
    i = exits(pos)[reasons.index("время")]
    held = 0
    while pos.iloc[i - 1 - held] != 0:
        held += 1
    assert held == res["max_days"]


@pytest.mark.parametrize("a,b,day", [("TATNP", "LKOH", "2022-12-20"),
                                     ("ROSN", "SNGSP", "2024-07-18")])
def test_real_overshoot_is_not_a_stop(a, b, day):
    """Z перелетел среднее и ушёл за порог стопа на другую сторону: это возврат
    с прибылью, а не стоп. Оба случая взяты из реальных данных."""
    _, res = window(a, b)
    z = res["z"].dropna()
    pos, reasons = signals(z, S["z_in"], S["z_out"], S["z_stop"], res["max_days"])
    i = z.index.get_loc(pd.Timestamp(day))
    assert pos.iloc[i - 1] != 0 and pos.iloc[i] == 0
    assert -pos.iloc[i - 1] * z.iloc[i] < -S["z_stop"]
    assert reasons[exits(pos).index(i)] == "возврат"


def test_costs_are_four_operations_per_round_trip():
    """Разница между результатом до и после издержек равна числу смен позиции
    на (fee + slip). Позиция и доходность спреда пересчитаны здесь заново."""
    f, res = window("TATN", "TATNP")
    la, lb = logs("TATN", "TATNP")
    z = res["z"]
    net, trades = backtest_pair(la, lb, f["beta"], z, S, res["max_days"])
    side = S["fee"] + S["slip_bp"] / 1e4
    sig, _ = signals(z, S["z_in"], S["z_out"], S["z_stop"], res["max_days"])
    pos = sig.shift(1).fillna(0)
    spread_ret = (la.diff() - f["beta"] * lb.diff()).fillna(0) / (1 + abs(f["beta"]))
    gross = (pos * spread_ret).sum()
    changes = pos.diff().abs().fillna(pos.abs()).sum()
    assert np.isclose(gross - net.sum(), changes * side)
    closed = trades[trades["выход"] != "открыта"]
    assert np.allclose(closed["gross_bp"] - closed["net_bp"], 2 * side * 1e4)


def test_trade_on_next_bar_no_lookahead():
    """Будущие цены не меняют прошлые позиции и прошлый результат."""
    la, lb = logs("TATN", "TATNP")
    la, lb = la.iloc[:400], lb.iloc[:400]
    net1, _ = backtest_pair(la, lb, 1.0, zscore(la - lb, 20, 0.0), S, 20)
    la2 = la.copy()
    la2.iloc[300:] += 0.5                            # портим реальное будущее
    net2, _ = backtest_pair(la2, lb, 1.0, zscore(la2 - lb, 20, 0.0), S, 20)
    assert np.allclose(net1.iloc[:300], net2.iloc[:300])


# пара целиком и уровни ----------------------------------------------------------

def screen(a, b, c=None):
    return screen_pair(a, b, PRICES, c or cfg(), IMOEX)


def test_linked_pair_found_unlinked_rejected():
    r = screen("TATN", "TATNP")                       # обычка и преф Татнефти
    assert r["уровень"] in ["Хороший", "Отличный", "Топовый"]
    assert r["p_adf"] < G["p_adf_max"] and G["hl_min"] <= r["half_life"] <= G["hl_max"]
    for a, b in [("SBER", "GAZP"), ("SBER", "VTBR"), ("CBOM", "BSPB")]:
        r = screen(a, b)                             # бумаги без связи
        assert r["уровень"] == "—" and r["p_adf"] > G["p_adf_max"]


def test_grade_matches_real_rows():
    """grade() на реальных строках скринера."""
    c = cfg()
    tatn = screen("TATN", "TATNP")
    assert grade(tatn, c)[0] == "Хороший"
    assert grade(screen("SBER", "SBERP"), c)[0] in ["Базовый", "Хороший"]
    assert grade(screen("SBER", "GAZP"), c) == ("—", "ADF p < порога")
    c2 = cfg()
    c2["no_short"] = ["TATNP"]
    assert grade(tatn, c2) == ("—", "обе ноги шортятся")
    thin = cfg(turnover=3e5)                         # оборот 0,3 млн ₽ в день
    assert grade(screen("TATN", "TATNP", thin), thin) == ("—", "ликвидность")


def test_grade_names_first_failed_condition_on_real_row():
    """Одна реальная строка (TATN/TATNP). Пара проходит Хороший, а выше её
    останавливает удвоение издержек. Если ужесточить порог числа событий,
    пара опускается до Базового, и причина называет это условие."""
    r = screen("TATN", "TATNP")
    assert grade(r, cfg()) == ("Хороший", "издержки x2 в плюсе")
    assert r["avg_net_bp_x2"] <= 0
    strict = cfg()
    strict["grade"]["min_events"] = 10 ** 6
    assert grade(r, strict) == ("Базовый", "событий хватает")


def test_today_signal_uses_fit_beta():
    """Сегодняшний Z и пропорция берутся с β подбора, как весь бэктест.
    Тогда точка «сегодня» лежит на той же линии Z, что и бэктест."""
    r = screen("TATN", "TATNP")
    la, lb = logs("TATN", "TATNP")
    fit = pd.Series(np.arange(len(la)) < int(len(la) * S["fit_share"]), index=la.index)
    f, res = run_window(la, lb, fit, ~fit, S)
    a, b = PRICES["TATN"], PRICES["TATNP"]
    assert r["z_now"] == round(res["z"].iloc[-1], 2)
    assert r["h_shares"] == round(f["beta"] * a.iloc[-1] / b.iloc[-1], 3)


def test_all_snapshot_pairs_screen_without_errors():
    """Скринер проходит по всем парам снимка и возвращает строку с уровнем."""
    levels = {"—", "Базовый", "Хороший", "Отличный", "Топовый"}
    n = 0
    for a, b in itertools.combinations(TICKERS, 2):
        r = screen(a, b)
        if r:
            assert r["уровень"] in levels
            n += 1
    assert n >= 80
