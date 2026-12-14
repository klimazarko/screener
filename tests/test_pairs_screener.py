"""tests/test_pairs_screener.py: проверки скринера пар.

Те же идеи, что в tests/test_backtest.py курса: сделка на следующем баре,
нет заглядывания вперёд, издержки считаются точно. Плюс проверки данных
из занятия 2: дивиденды, сплит, список пар с биржи.
"""
import numpy as np
import pandas as pd

from pairs_backtest import backtest_pair, signals
from pairs_data import adjust_dividends, candidate_pairs
from pairs_research import event_study_z, zscore
from pairs_screener import grade, screen_pair

S = {"fit_share": 0.6, "beta_short_days": 120, "recent_days": 250,
     "z_window_hl": 3, "z_window_min": 20, "z_window_max": 40,
     "sigma_floor": 0.25, "max_hold_hl": 4, "z_in": 2.0, "z_out": 0.5,
     "z_stop": 3.5, "fee": 0.0005, "slip_bp": 10}
G = {"p_adf_max": 0.05, "hl_min": 2, "hl_max": 40, "min_events": 20,
     "min_trades": 5, "beta_drift_max": 0.2, "market_beta_max": 0.2,
     "t_stat_min": 2.0, "p_kpss_min": 0.05, "p_adf_test_max": 0.10,
     "wf_pos_share_min": 0.5, "min_turnover_mln": 50,
     "p_adf_recent_max": 0.10, "hl_growth_max": 2.0}


def make_pair(n=1500, seed=0, phi=0.9, linked=True, noise=0.008):
    """B случайное блуждание, A = B + спред.

    linked=True: спред возвращается к нулю (AR(1) с phi < 1).
    linked=False: спред тоже блуждает, связи нет.
    """
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2019-01-01", periods=n)
    lb = np.log(100) + np.cumsum(0.015 * rng.standard_normal(n))
    s, spread = 0.0, []
    for _ in range(n):
        s = (phi if linked else 1.0) * s + noise * rng.standard_normal()
        spread.append(s)
    return (pd.Series(np.exp(lb + np.array(spread)), idx),
            pd.Series(np.exp(lb), idx))


def cfg(turnover=1e9):
    return {"screener": S, "grade": G, "no_short": [],
            "_turnover": {"A": turnover, "B": turnover}}


# данные ---------------------------------------------------------------------

def test_dividend_adjustment_k():
    idx = pd.bdate_range("2024-07-01", periods=4)
    df = pd.DataFrame({c: [100.0, 100.0, 90.0, 90.0] for c in
                       ["open", "high", "low", "close"]}, index=idx)
    df["volume"] = 1000.0
    divs = pd.DataFrame({"date": [idx[2]], "amount": [10.0]})
    adj, used = adjust_dividends(df, divs)
    # до отсечки цены x (1 - 10/100) = 0.9, после отсечки и объём не тронуты
    assert np.allclose(adj["close"], 90.0)
    assert (adj["volume"] == 1000.0).all()
    assert len(used) == 1


def test_pref_pairs_from_exchange_list():
    c = {"auto_pref_pairs": True, "pairs": [], "groups": [["SBER", "VTBR", "OLD"]]}
    pairs = candidate_pairs(c, ["SBER", "SBERP", "VTBR", "TATN", "TATNP", "GAZP"])
    assert ("SBER", "SBERP") in pairs and ("TATN", "TATNP") in pairs
    assert ("SBER", "VTBR") in pairs
    assert all("OLD" not in p for p in pairs)       # бумаги нет в списке биржи


# Z-score и событийный анализ --------------------------------------------------

def test_zscore_window_ends_yesterday():
    s = pd.Series(np.random.default_rng(1).standard_normal(100))
    z1 = zscore(s, 20, 0.0)
    s2 = s.copy(); s2.iloc[-1] = 100.0               # меняем только сегодня
    z2 = zscore(s2, 20, 0.0)
    mean, std = s.iloc[-21:-1].mean(), s.iloc[-21:-1].std()
    assert np.isclose(z2.iloc[-1], (100.0 - mean) / std)
    assert np.allclose(z1.iloc[:-1], z2.iloc[:-1], equal_nan=True)


def test_sigma_floor_in_quiet_market():
    s = pd.Series([0.0] * 30 + [0.001])              # тихий рынок, σ почти ноль
    assert abs(zscore(s, 20, 0.01).iloc[-1]) < 1     # без границы Z был бы огромным


def test_event_study_counts_only_first_day():
    idx = pd.bdate_range("2024-01-01", periods=10)
    z = pd.Series([0, 2.5, 2.6, 1.0, 0, -2.2, 0, 0, 0, 0.0], idx)
    spread = pd.Series([0, 0.02, 0.02, 0.01, 0, -0.02, 0, 0, 0, 0.0], idx)
    ev = event_study_z(spread, z, 2.0, horizon=2, beta=1.0)
    assert ev["n"] == 2                              # день 2 не новое событие
    assert ev["mean_bp"] > 0                         # спред вернулся к среднему


# правила и бэктест ------------------------------------------------------------

def test_signals_entry_exit_stop_time():
    z = pd.Series([0, 2.1, 1.0, 0.3, 0, -2.2, -3.6, 0, 2.5, 2.4, 2.3, 2.2])
    pos, reasons = signals(z, 2.0, 0.5, 3.5, max_days=3)
    assert list(pos) == [0, -1, -1, 0, 0, 1, 0, 0, -1, -1, -1, 0]
    assert reasons == ["возврат", "стоп", "время"]


def test_cost_four_operations():
    """Спред стоит на месте: сделка теряет ровно 2 x (fee + slip)."""
    idx = pd.bdate_range("2024-01-01", periods=6)
    la = pd.Series(np.log(100.0), idx); lb = la.copy()
    z = pd.Series([0, 2.5, 1.0, 0.1, 0, 0], idx)
    net, trades = backtest_pair(la, lb, 1.0, z, S, max_days=10)
    side = S["fee"] + S["slip_bp"] / 1e4
    assert np.isclose(net.sum(), -2 * side)
    assert np.isclose(trades["net_bp"].iloc[0], -2 * side * 1e4)
    assert trades["выход"].iloc[0] == "возврат"


def test_trade_on_next_bar_no_lookahead():
    """Будущие цены не меняют прошлые позиции и прошлый результат."""
    a, b = make_pair(400)
    la, lb = np.log(a), np.log(b)
    net1, _ = backtest_pair(la, lb, 1.0, zscore(la - lb, 20, 0.0), S, 20)
    la2 = la.copy(); la2.iloc[300:] += 0.5           # ломаем будущее
    net2, _ = backtest_pair(la2, lb, 1.0, zscore(la2 - lb, 20, 0.0), S, 20)
    assert np.allclose(net1.iloc[:300], net2.iloc[:300])


# пара целиком и уровни ----------------------------------------------------------

def test_linked_pair_found_unlinked_rejected():
    a, b = make_pair(linked=True, noise=0.02)
    r = screen_pair("A", "B", {"A": a, "B": b}, cfg())
    assert r["уровень"] in ["Хороший", "Отличный", "Топовый"]
    assert 2 <= r["half_life"] <= 40

    a, b = make_pair(linked=False, seed=3)
    r = screen_pair("A", "B", {"A": a, "B": b}, cfg())
    assert r["уровень"] == "—"


def test_grade_levels_step_by_step():
    r = {"a": "A", "b": "B", "p_adf": 0.01, "half_life": 8, "ev_n": 40,
         "ev_mean_bp": 60, "n_trades": 30, "avg_net_bp": 20, "total_%": 5,
         "beta_drift": 0.05, "market_beta": 0.02, "avg_net_bp_x2": 5,
         "t_stat": 2.5, "p_kpss": 0.1, "p_adf_test": 0.02, "wf_pos_share": 0.75,
         "leak": "чисто", "sharpe": 1.2, "turnover_mln": 100,
         "p_adf_recent": 0.03, "hl_recent": 10, "z_now": 2.3}
    c = cfg()
    assert grade(r, c) == ("Топовый", "")
    assert grade({**r, "z_now": 0.4}, c) == ("Отличный", "сигнал сейчас")
    assert grade({**r, "hl_recent": 30}, c) == ("Отличный", "полураспад не вырос")
    assert grade({**r, "sharpe": 3.1}, c) == ("Хороший", "Sharpe не больше 2")
    assert grade({**r, "ev_mean_bp": 20}, c) == ("Базовый", "событие больше издержек")
    assert grade({**r, "p_adf": 0.3}, c) == ("—", "ADF p < порога")
    c["no_short"] = ["B"]
    assert grade(r, c) == ("—", "обе ноги шортятся")
    assert grade({**r, "turnover_mln": 0.3}, cfg()) == ("—", "ликвидность")


def test_split_excluded_until_corrected(tmp_path):
    """Скачок больше 30% не удаляется молча: бумага исключается с причиной,
    после записи сплита в настройки возвращается в базу."""
    idx = pd.bdate_range("2024-01-01", periods=40)
    close = np.r_[np.full(20, 1000.0), np.full(20, 100.0)]
    df = pd.DataFrame({c: close for c in ["open", "high", "low", "close"]}, index=idx)
    df["volume"] = 1000.0
    (tmp_path / "raw").mkdir()
    df.to_parquet(tmp_path / "raw" / "XXXX.parquet")
    c = {"raw_folder": str(tmp_path / "raw"), "adj_folder": str(tmp_path / "adj"),
         "max_zero_volume": 0.05, "splits": {}}
    from pairs_data import prepare_base
    prices, _, table = prepare_base(c, ["XXXX"])
    assert "XXXX" not in prices and "скачок" in table["исключена"].iloc[0]
    c["splits"] = {"XXXX": [[str(idx[20].date()), 10]]}
    prices, _, table = prepare_base(c, ["XXXX"])
    assert "XXXX" in prices and table["исключена"].iloc[0] == ""


def test_overshoot_is_not_a_stop():
    """Z перелетел среднее и ушёл за -3,5: это возврат с прибылью, а не стоп."""
    z = pd.Series([0, 2.5, -3.6, 0])
    pos, reasons = signals(z, 2.0, 0.5, 3.5, max_days=10)
    assert list(pos) == [0, -1, 0, 0] and reasons == ["возврат"]


def test_dividend_that_does_not_match_price_is_skipped():
    """Дивиденд 30 при цене 100, но цена в отсечку не упала: в данных ошибка.
    С поправкой появился бы ложный скачок на 43%, поэтому дивиденд пропускается."""
    idx = pd.bdate_range("2024-08-01", periods=4)
    df = pd.DataFrame({c: [100.0, 100.0, 101.0, 101.0] for c in
                       ["open", "high", "low", "close"]}, index=idx)
    df["volume"] = 1000.0
    adj, used = adjust_dividends(df, pd.DataFrame({"date": [idx[2]], "amount": [30.0]}))
    assert np.allclose(adj["close"], df["close"]) and "пропущен" in used[0]


def test_today_signal_uses_fit_beta():
    """Сегодняшний Z и пропорция берутся с β подбора, как весь бэктест.
    Тогда точка «сегодня» лежит на той же линии Z, что и бэктест."""
    from pairs_backtest import run_window
    a, b = make_pair(linked=True, noise=0.02)
    r = screen_pair("A", "B", {"A": a, "B": b}, cfg())
    la, lb = np.log(a), np.log(b)
    fit = pd.Series(np.arange(len(a)) < int(len(a) * S["fit_share"]), index=a.index)
    f, res = run_window(la, lb, fit, ~fit, S)
    assert r["z_now"] == round(res["z"].iloc[-1], 2)
    assert r["h_shares"] == round(f["beta"] * a.iloc[-1] / b.iloc[-1], 3)


def test_long_trading_halt_excluded(tmp_path):
    """Остановка торгов дольше месяца: данные склеены через дыру, бумага исключается.
    Праздничная пауза в 10 дней проходит."""
    from pairs_data import prepare_base
    (tmp_path / "raw").mkdir()
    def save(name, idx):
        df = pd.DataFrame({c: np.full(len(idx), 100.0) for c in ["open", "high", "low", "close"]}, index=idx)
        df["volume"] = 1000.0
        df.to_parquet(tmp_path / "raw" / f"{name}.parquet")
    holiday = pd.bdate_range("2024-01-01", periods=300).delete(range(100, 106))   # 8 дней паузы
    halt = pd.bdate_range("2024-01-01", periods=300).delete(range(100, 160))      # ~84 дня
    save("OKAY", holiday); save("HALT", halt)
    c = {"raw_folder": str(tmp_path / "raw"), "adj_folder": str(tmp_path / "adj"),
         "max_zero_volume": 0.05, "max_gap_days": 30, "splits": {}}
    prices, _, table = prepare_base(c, ["OKAY", "HALT"])
    assert "OKAY" in prices and "HALT" not in prices
    assert "остановка" in table.set_index("бумага").loc["HALT", "исключена"]
