"""pairs_research.py: исследование пары до стратегии.

Источники:
  research.find_pairs, half_life, adf_pvalue     занятие 4 (поиск пар)
  research.event_study                           занятие 2, слайд 44
  ADF и KPSS, два теста на стационарность        лекция Диденко
  пропорция, окно, три ловушки Z, полураспад     лекция «Пары и z-score»
"""
import warnings

import numpy as np, pandas as pd

from research import adf_pvalue, half_life


def kpss_pvalue(series):
    """KPSS: гипотеза «ряд стационарен». Хорошо, когда p больше 0,05.

    ADF и KPSS проверяют одно и то же с разных сторон: ADF ищет возврат,
    KPSS ищет отсутствие тренда. Statsmodels отдаёт p только в пределах
    0,01..0,10 и предупреждает об этом, предупреждение глушим.
    """
    from statsmodels.tsa.stattools import kpss
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return kpss(series, regression="c", nlags="auto")[1]


def fit_pair(la, lb, beta_short_days):
    """Связь пары на обучающем окне, как research.find_pairs.

    β из регрессии логарифмов: пропорция в деньгах, а не в штуках.
    β на коротком окне считаем для сравнения: лекция предупреждает,
    что короткое окно шумит и торговать по нему нельзя.
    """
    beta = np.polyfit(lb, la, 1)[0]
    spread = la - beta * lb
    beta_short = np.polyfit(lb.tail(beta_short_days), la.tail(beta_short_days), 1)[0]
    return {"beta": beta,
            "p_adf": adf_pvalue(spread),
            "p_kpss": kpss_pvalue(spread),
            "half_life": half_life(spread),
            "beta_drift": abs(beta_short - beta) / abs(beta)}


def z_window(hl, s):
    """Окно Z в несколько полураспадов, в пределах 20..40 дней (лекция)."""
    return int(np.clip(round(s["z_window_hl"] * hl), s["z_window_min"], s["z_window_max"]))


def zscore(spread, window, sigma_floor):
    """Три ловушки из лекции.

    1. Сегодня не входит в окно: среднее и σ сдвинуты на день (shift(1)).
    2. Спред считается на одной β, её не пересчитываем внутри окна.
    3. В тихом рынке σ сжимается: у σ есть нижняя граница sigma_floor.
    """
    mean = spread.rolling(window).mean().shift(1)
    std = spread.rolling(window).std().shift(1).clip(lower=sigma_floor)
    return (spread - mean) / std


def event_study_z(spread, z, z_in, horizon, beta):
    """Событийный анализ в формате research.event_study (занятие 2, слайд 44).

    Событие: день, когда |Z| впервые за серию дошёл до z_in.
    Результат: как сдвинулся спред за horizon дней в сторону среднего,
    в б.п. от капитала пары (капитал делится на ноги как 1 : β).
    """
    up = z >= z_in
    down = z <= -z_in
    events = (up & ~up.shift(fill_value=False)) | (down & ~down.shift(fill_value=False))
    rows = []
    for t in z.index[events]:
        i = spread.index.get_loc(t)
        if i + horizon >= len(spread):
            continue
        side = -np.sign(z.iloc[i])                     # ждём возврата к среднему
        move = side * (spread.iloc[i + horizon] - spread.iloc[i]) / (1 + abs(beta))
        rows.append(move)
    r = pd.Series(rows, dtype=float) * 1e4
    if len(r) < 2:
        return {"n": len(r), "mean_bp": np.nan, "std_bp": np.nan,
                "t_stat": np.nan, "share_pos": np.nan}
    return {"n": len(r), "mean_bp": round(r.mean(), 1),
            "std_bp": round(r.std(), 1),
            "t_stat": round(r.mean() / (r.std() / np.sqrt(len(r))), 2),
            "share_pos": round((r > 0).mean(), 2)}


def market_beta(la, lb, beta, index_close):
    """Бета спреда к индексу: правильная пропорция убирает рынок.

    Близко к нулю: позиция рыночно-нейтральна. Далеко от нуля: в позиции
    осталась часть движения рынка (лекция, опрос 2, вопрос 2).
    """
    if index_close is None:
        return np.nan
    r_spread = (la.diff() - beta * lb.diff()) / (1 + abs(beta))
    r_index = np.log(index_close).diff()
    df = pd.concat([r_spread, r_index], axis=1, keys=["s", "m"]).dropna()
    if len(df) < 60:
        return np.nan
    return np.polyfit(df["m"], df["s"], 1)[0]


def recent_link(la, lb, beta, days):
    """Жива ли связь сейчас: ADF и полураспад на последних days днях.

    Рост полураспада лекция называет ранним признаком того, что связь
    слабеет. Это и есть регулярная проверка гипотезы.
    """
    spread = (la - beta * lb).tail(days)
    return adf_pvalue(spread), half_life(spread)
