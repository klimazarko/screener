"""Единая точка импорта SDK брокера (T-Invest API).

На слайдах пакет называется tinkoff-investments (импорт tinkoff.invest).
Актуальное имя пакета t-tech-investments (импорт t_tech.invest).
Модуль пробует оба имени. Если SDK не установлен, подставляются учебные
заглушки: тесты, бэктест и демо-режим работают без брокера, а попытка
открыть Client даёт понятную ошибку.
"""
from decimal import Decimal
from enum import Enum
from types import SimpleNamespace

try:                                              # актуальное имя пакета
    from t_tech.invest import (Client, OrderDirection, OrderType,
                               StopOrderDirection, StopOrderType,
                               StopOrderExpirationType)
    from t_tech.invest.constants import INVEST_GRPC_API_SANDBOX
    from t_tech.invest.utils import decimal_to_quotation
    SDK = "t_tech.invest"
except ImportError:
    try:                                          # имя со слайдов
        from tinkoff.invest import (Client, OrderDirection, OrderType,
                                    StopOrderDirection, StopOrderType,
                                    StopOrderExpirationType)
        from tinkoff.invest.constants import INVEST_GRPC_API_SANDBOX
        from tinkoff.invest.utils import decimal_to_quotation
        SDK = "tinkoff.invest"
    except ImportError:
        SDK = None
        INVEST_GRPC_API_SANDBOX = "sandbox-invest-public-api.tbank.ru:443"

        def Client(*args, **kwargs):
            raise ImportError(
                "SDK брокера не установлен. Команда установки есть в README.md, "
                "раздел «Доступ к брокеру». Без SDK работают тесты, бэктест "
                "и запуск python main.py --demo")

        class OrderDirection(Enum):
            ORDER_DIRECTION_BUY = 1
            ORDER_DIRECTION_SELL = 2

        class OrderType(Enum):
            ORDER_TYPE_LIMIT = 1
            ORDER_TYPE_MARKET = 2

        class StopOrderDirection(Enum):
            STOP_ORDER_DIRECTION_BUY = 1
            STOP_ORDER_DIRECTION_SELL = 2

        class StopOrderType(Enum):
            STOP_ORDER_TYPE_TAKE_PROFIT = 1
            STOP_ORDER_TYPE_STOP_LOSS = 2

        class StopOrderExpirationType(Enum):
            STOP_ORDER_EXPIRATION_TYPE_GOOD_TILL_CANCEL = 1
            STOP_ORDER_EXPIRATION_TYPE_GOOD_TILL_DATE = 2

        def decimal_to_quotation(value):
            value = Decimal(value)
            units = int(value)
            nano = int((value - units) * Decimal("1e9"))
            return SimpleNamespace(units=units, nano=nano)


def price(q):
    """Цена из формата брокера (units и nano) в обычное число."""
    return q.units + q.nano / 1e9
