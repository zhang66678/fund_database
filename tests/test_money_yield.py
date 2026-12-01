from datetime import date
from decimal import Decimal
from functools import partial

import pandas as pd
import pytest

from api.akshare_money import fetch_money_yield
from database.connection import connect
from database.schema import initialize
from etl.nav_quality import audit_nav
from etl.update_funds import update_funds


def test_money_update_preserves_weekends_signed_yield_and_prior_values(tmp_path, monkeypatch):
    from etl import update_fund_data

    db_path = tmp_path / "test.duckdb"
    code = "000198.OF"
    friday, saturday = date(2026, 6, 12), date(2026, 6, 13)
    with connect(db_path) as db:
        initialize(db)
        db.execute("INSERT INTO fund_basic(ts_code,found_date,fund_type) VALUES (?,?,'货币型')", [code, friday])
        db.execute("INSERT INTO fund_nav VALUES (?,?,?,1,1,2,NULL)", [code, friday, friday])

    class AKShare:
        daily = 0
        unavailable = False

        def fund_open_fund_info_em(self, *, symbol, indicator):
            assert symbol == code[:6]
            if self.unavailable and indicator == "7日年化收益率":
                raise ValueError("temporarily unavailable")
            values = [-0.0245, self.daily] if indicator == "每万份收益" else [1.2345, None]
            return pd.DataFrame({"净值日期": [friday, saturday], indicator: values})

    source = AKShare()
    monkeypatch.setattr(update_fund_data, "fetch_money_yield", partial(fetch_money_yield, client=source))
    first = update_funds(None, db_path, end=saturday, datasets=["nav"])
    assert first["status"] == "completed"
    assert first["funds"][0]["counts"]["fund_money_yield"]["inserted"] == 2
    assert "nav_audit" not in first["funds"][0]
    source.daily = 0.344
    source.unavailable = True
    second = update_funds(None, db_path, end=saturday, datasets=["money"])
    assert second["status"] == "partial"
    assert second["funds"][0]["counts"]["fund_money_yield"]["updated"] == 1

    with connect(db_path, read_only=True) as db:
        assert db.execute("SELECT yield_date,income_per_10000,annualized_7d FROM fund_money_yield ORDER BY yield_date").fetchall() == [
            (friday, Decimal("-0.0245"), Decimal("0.012345")), (saturday, Decimal("0.344"), None),
        ]
        assert db.execute("SELECT nav_date,adj_nav FROM fund_nav").fetchall() == [(friday, 2)]
    candidates, count = audit_nav(db_path, codes=[code])
    assert candidates.empty and count == 0


def test_money_analysis_uses_yield_series_and_never_returns_legacy_nav(tmp_path):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from web_api.main import create_app

    db_path = tmp_path / "test.duckdb"
    with connect(db_path) as db:
        initialize(db)
        db.execute("INSERT INTO fund_basic(ts_code,name,fund_type) VALUES "
                   "('000198.OF','天弘余额宝','货币型'),('003816.OF','银华货币-B','货币型'),"
                   "('007696.OF','嘉实融享','货币型'),('004473.OF','前海开源尊享 A','货币型'),"
                   "('017984.OF','泰康薪意保货币-D','货币型')")
        db.execute("INSERT INTO fund_nav VALUES "
                   "('003816.OF','2026-06-01','2026-06-01',100,100,100,NULL),"
                   "('007696.OF','2026-06-01','2026-06-01',102,102,102,NULL),"
                   "('004473.OF','2019-08-20','2019-08-20',121.355,124.619,124.619,NULL)")
        db.execute("INSERT INTO fund_money_yield VALUES ('000198.OF','2026-06-01',0.34,0.01345)")

    with TestClient(create_app(db_path)) as client:
        assert client.get("/api/v1/funds?keyword=000198").json()["funds"][0]["code"] == "000198.OF"
        assert client.get("/api/v1/funds/000198/coverage").json() == {
            "start_date": "2026-06-01", "end_date": "2026-06-01", "money_market": True,
        }
        assert client.get("/api/v1/funds?keyword=银华日利").json()["funds"] == [
            {"code": "003816.OF", "name": "银华日利 B"},
        ]
        assert client.get("/api/v1/funds/003816/coverage").json() == {
            "start_date": "2026-06-01", "end_date": "2026-06-01",
        }
        coverage = client.get("/api/v1/funds/017984/coverage")
        assert coverage.status_code == 200 and coverage.json() is None
        params = {"start_date": "2026-06-01", "end_date": "2026-06-02"}
        data = client.get("/api/v1/funds/000198/analysis", params=params).json()
        assert data["nav"] == [] and data["metrics"] is None
        assert data["money_yield"] == [{"yield_date": "2026-06-01", "income_per_10000": 0.34, "annualized_7d": 0.01345}]
        nav = client.get("/api/v1/funds/003816/analysis", params=params).json()
        assert nav["nav"][0]["unit_nav"] == 100 and nav["money_yield"] is None
        for code, start, unit in [("007696", "2026-06-01", 102), ("004473", "2019-08-20", 121.355)]:
            assert client.get(f"/api/v1/funds/{code}/coverage").json() == {"start_date": start, "end_date": start}
            nav = client.get(f"/api/v1/funds/{code}/analysis", params={"start_date": start, "end_date": start}).json()
            assert nav["nav"][0]["unit_nav"] == unit and nav["money_yield"] is None
        absent = client.get("/api/v1/funds/017984/analysis", params=params).json()
        assert absent["money_yield"] == absent["nav"] == [] and absent["actual_range"] is None
        assert client.get("/api/v1/comparison", params={**params, "codes": ["000198", "003816"]}).status_code == 422


def test_disclosed_nav_money_class_uses_tushare_nav_update(tmp_path, monkeypatch):
    from etl import update_fund_data

    db_path = tmp_path / "test.duckdb"
    code, before, day = "003816.OF", date(2026, 6, 1), date(2026, 6, 2)
    with connect(db_path) as db:
        initialize(db)
        db.execute("INSERT INTO fund_basic(ts_code,found_date,fund_type) VALUES (?,?,'货币型')", [code, before])
        db.execute("INSERT INTO fund_nav VALUES (?,?,?,100,100,100,NULL)", [code, before, before])
        db.execute("INSERT INTO trade_calendar VALUES ('SSE',?,1),('SSE',?,1)", [before, day])

    class Tushare:
        def query(self, endpoint, fields, **params):
            assert endpoint == "fund_nav" and params["ts_code"] == code
            return pd.DataFrame([[code, "20260602", "20260602", "100.1", "100.1", "100.1", None]],
                                columns=fields.split(","))

    monkeypatch.setattr(update_fund_data, "fetch_money_yield", lambda *_: pytest.fail("应按净值披露采集"))
    result = update_funds(Tushare(), db_path, end=day, datasets=["nav"])
    assert result["status"] == "completed"
    assert result["funds"][0]["counts"]["fund_nav"]["inserted"] == 1
    assert update_funds(None, db_path, end=day, datasets=["money"])["target_count"] == 0
    _, count = audit_nav(db_path, codes=[code])
    assert count == 1


def test_historical_money_update_resumes_until_last_disclosure(tmp_path, monkeypatch):
    from etl import update_fund_data

    db_path = tmp_path / "test.duckdb"
    code = "519886.OF"
    first, last = date(2014, 12, 17), date(2014, 12, 18)
    with connect(db_path) as db:
        initialize(db)
        db.execute("INSERT INTO fund_basic(ts_code,found_date,fund_type) VALUES (?,?,'货币型')", [code, first])

    calls = []

    class AKShare:
        def fund_money_yield_hist_em(self, *, symbol):
            calls.append(symbol)
            return pd.DataFrame({"净值日期": [first, last],
                                 "每万份收益": [0.1977, 1.0689], "7日年化收益率": [85.071, 85.85]})

    monkeypatch.setattr(update_fund_data, "fetch_money_yield", partial(fetch_money_yield, client=AKShare()))
    update_funds(None, db_path, end=first, datasets=["money"])
    update_funds(None, db_path, end=last, datasets=["money"])
    update_funds(None, db_path, end=last, datasets=["money"])
    assert calls == ["519886", "519886"]
    update_funds(None, db_path, end=last, datasets=["money"], full_history=True)
    assert calls == ["519886"] * 3
    with connect(db_path, read_only=True) as db:
        assert db.execute("SELECT yield_date,income_per_10000,annualized_7d FROM fund_money_yield ORDER BY yield_date").fetchall() == [
            (first, Decimal("0.001977"), Decimal("0.85071")),
            (last, Decimal("0.010689"), Decimal("0.8585")),
        ]
