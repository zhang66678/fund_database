"""采集天天基金披露的货币基金收益, 保留原日期及缺失值."""

from datetime import date
from decimal import Decimal

import pandas as pd

from api.akshare_nav import _dates


# 天天基金历史表已核对为收益的终止份额, 日期为当前历史表末日.
# 519886/519887 原公告按每百万份披露, 下面转换为每万份.
HISTORICAL_MONEY_YIELD = {
    "000558.OF": (date(2015, 9, 9), 1),
    "000643.OF": (date(2015, 12, 9), 1),
    "000732.OF": (date(2015, 10, 11), 1),
    "000733.OF": (date(2015, 10, 11), 1),
    "163303.OF": (date(2015, 1, 21), 1),
    "240021.OF": (date(2015, 12, 17), 1),
    "519528.OF": (date(2015, 7, 23), 1),
    "519529.OF": (date(2015, 7, 21), 1),
    "519886.OF": (date(2014, 12, 18), 100),
    "519887.OF": (date(2014, 12, 17), 100),
}


def _yield_series(raw, dates, indicator, field, divisor):
    numbers = [Decimal(str(value)) / divisor if not pd.isna(value) else None for value in raw[indicator]]
    if any(value is not None and not value.is_finite() for value in numbers):
        raise ValueError('收益数值无效')
    return pd.Series(numbers, index=dates, name=field, dtype=object).dropna()


def fetch_money_yield(code, start, end, *, client=None):
    if client is None:
        import akshare as client

        client.set_timeout((10, 30))
    history = HISTORICAL_MONEY_YIELD.get(code)
    fields = (('每万份收益', 'income_per_10000', history[1] if history else 1),
              ('7日年化收益率', 'annualized_7d', 100))
    values = []
    failed = []
    symbol = code.removesuffix('.OF')
    if history:
        try:
            raw_history = client.fund_money_yield_hist_em(symbol=symbol)
        except Exception as exc:
            return pd.DataFrame(), [f'历史收益: {type(exc).__name__}']
    for indicator, field, divisor in fields:
        try:
            raw = raw_history if history else client.fund_open_fund_info_em(symbol=symbol, indicator=indicator)
            series = pd.Series(dtype=object, name=field)
            if not raw.empty:
                days = _dates(raw, '净值日期')
                if days.duplicated().any():
                    raise ValueError('收益日期重复')
                series = _yield_series(raw, days, indicator, field, divisor)
            values.append(series)
        except Exception as exc:
            failed.append(f'{indicator}: {type(exc).__name__}')
            values.append(pd.Series(dtype=object, name=field))
    frame = pd.concat(values, axis=1).sort_index()
    if not frame.empty:
        frame = frame.loc[(frame.index >= start) & (frame.index <= end)]
    frame.index.name = 'yield_date'
    return frame.reset_index().assign(ts_code=code), failed
