"""strategy_mm.py: котировки по Авелланеде и Стойкову (занятие 7, слайд 47)."""
import math


def as_quotes(mid, q, sigma, gamma, k, t_left, tick, fee, q_max):
    var_t = sigma ** 2 * t_left                 # σ²(T − t)
    r = mid - q * gamma * var_t                 # резервационная цена
    spread = gamma * var_t + 2 / gamma * math.log(1 + gamma / k)
    half = spread / 2 + fee                     # комиссия внутрь спреда
    ask = math.ceil((r + half) / tick) * tick   # округление к шагу
    bid = math.floor((r - half) / tick) * tick
    if ask - bid < tick:                        # спред не уже шага
        ask = bid + tick
    if q >= q_max:                              # на границе инвентаря
        bid = None                              # только продаём
    if q <= -q_max:
        ask = None                              # только покупаем
    return bid, ask


if __name__ == "__main__":
    bid, ask = as_quotes(mid=280.00, q=2, sigma=0.8, gamma=0.05, k=15,
                         t_left=4, tick=0.01, fee=0.03, q_max=5)
    print(bid, ask)
