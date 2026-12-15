"""Защита от синтетики: в проекте работают только реальные данные.

Тест падает, если в коде появилась генерация случайных цен или демо-данных,
или если снимок свечей в tests/data/real перестал быть настоящим рядом
из ISS (даты по порядку, цены положительные, без дубликатов).
"""
import re
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
FORBIDDEN = re.compile(r"np\.random|numpy\.random|import random|Math\.random|default_rng|make_demo|--demo")


def sources():
    for pat in ("*.py", "tools/*.py", "tests/*.py", "site/*.js", "site/*.html", "site/api/*.js"):
        for f in ROOT.glob(pat):
            if f.name != Path(__file__).name:
                yield f


def test_no_random_or_demo_generation_in_code():
    bad = [f"{f.relative_to(ROOT)}: {m.group(0)}"
           for f in sources() for m in [FORBIDDEN.search(f.read_text(encoding="utf-8"))] if m]
    assert not bad, bad


def test_snapshot_is_clean_market_history():
    files = sorted((ROOT / "tests" / "data" / "real").glob("*.csv"))
    assert len(files) >= 10
    for f in files:
        df = pd.read_csv(f, index_col=0, parse_dates=True)
        assert df.index.is_monotonic_increasing and not df.index.has_duplicates, f.name
        assert df.index[0] >= pd.Timestamp("2022-06-01") and df.index[-1] <= pd.Timestamp("2026-12-07"), f.name
        assert (df["close"].dropna() > 0).all(), f.name
