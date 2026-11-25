"""按原始份额读取天天基金分红, 保留明确日期和十进制每份金额."""

from api.akshare_nav import _dates, _dividend_amounts


def fetch_dividends(client, code):
    frame = client.fund_open_fund_info_em(symbol=code.removesuffix(".OF"), indicator="分红送配详情")
    amounts = _dividend_amounts(frame)
    if frame.empty:
        return []
    records = _dates(frame, "权益登记日")
    payments = _dates(frame, "分红发放日")
    rows = []
    for day, record, payment in zip(amounts, records, payments, strict=True):
        if not record <= day <= payment or amounts[day] <= 0:
            raise ValueError("AKShare 分红日期或金额无效")
        rows.append(dict(ex_date=str(day), record_date=str(record), pay_date=str(payment),
                         div_cash=str(amounts[day])))
    return rows


if __name__ == "__main__":
    import json
    import sys
    import akshare

    akshare.set_timeout((10, 30))
    try:
        print(json.dumps(fetch_dividends(akshare, sys.argv[1])))
    except Exception as exc:
        raise SystemExit(str(exc)) from None
