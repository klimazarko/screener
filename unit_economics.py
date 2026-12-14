"""unit_economics.py: калькулятор бизнес-плана стратегии (занятие 1, слайд 17)."""


def unit_economics(edge_bp, cost_bp, risk_bp, trades_per_year,
                   capital_share, fixed_costs, capital):
    margin_bp = edge_bp - cost_bp - risk_bp
    annual = margin_bp / 1e4 * capital_share * trades_per_year
    gross = annual * capital
    breakeven = fixed_costs / annual if annual > 0 else float("inf")
    return {"маржа_бп": margin_bp, "годовых_%": round(annual * 100, 2),
            "результат_руб": round(gross),
            "чистыми_руб": round(gross - fixed_costs),
            # при марже <= 0 безубыточного капитала нет: round(inf) падал с ошибкой
            "безубыток_капитал": round(breakeven) if annual > 0 else breakeven}


if __name__ == "__main__":
    print(unit_economics(edge_bp=45, cost_bp=15, risk_bp=8,
                         trades_per_year=120, capital_share=0.3,
                         fixed_costs=50_000, capital=1_000_000))
    # {'маржа_бп': 22, 'годовых_%': 7.92, 'результат_руб': 79200,
    #  'чистыми_руб': 29200, 'безубыток_капитал': 631313}
