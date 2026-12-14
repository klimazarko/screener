"""hedge.py: дельта-хедж, пересчёт и порог (занятие 7, слайд 34)."""
from math import log, sqrt
from scipy.stats import norm


def call_delta(S, K, T, r, sigma):
    d1 = (log(S / K) + (r + sigma ** 2 / 2) * T) / (sigma * sqrt(T))
    return norm.cdf(d1)


def rehedge(S, K, T, r, sigma, sold_calls, hedge_lots, threshold=0.1):
    target = call_delta(S, K, T, r, sigma) * sold_calls  # нужно актива
    gap = target - hedge_lots                             # сколько не хватает
    if abs(gap) / sold_calls > threshold:                 # порог в дельтах
        return round(gap), target                         # +купить / -продать
    return 0, target


if __name__ == "__main__":
    lots, target = rehedge(S=103, K=100, T=30 / 365, r=0.16, sigma=0.35,
                           sold_calls=100, hedge_lots=50)
    print(f"целевой хедж {target:.0f} лотов, докупить {lots}")
