"""验证只读查询接口的服务口径和缺失处理."""

from hashlib import sha256

import pandas as pd
import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient

from api.akshare_nav import split_records
from database.connection import connect
from database.schema import initialize
from scripts.update_fund_splits import save_splits
from web_api.main import create_app


@pytest.fixture
def database(tmp_path):
    path = tmp_path / "web.duckdb"
    with connect(path) as db:
        initialize(db)
        db.execute("INSERT INTO fund_basic (ts_code, name) VALUES ('000001.OF', '测试基金')")
        db.executemany(
            "INSERT INTO fund_nav (ts_code, nav_date, ann_date, unit_nav, adj_nav) VALUES ('000001.OF', ?, ?, ?, ?)",
            [
                ("2024-01-02", "2024-01-02", 1.0, 1.0),
                ("2024-01-02", "2024-01-03", 1.01, 1.01),
                ("2024-01-04", "2024-01-04", 1.1, 1.1),
                ("2024-01-05", "2024-01-05", 1.05, 1.05),
            ],
        )
        db.executemany("INSERT INTO trade_calendar VALUES ('SSE', ?, 1)",
                       [(f"2024-01-0{day}",) for day in range(2, 6)])
    return path


def test_search_coverage_and_analysis_read_existing_database(database):
    before = sha256(database.read_bytes()).digest()
    with TestClient(create_app(database)) as client:
        search = client.get("/api/v1/funds", params={"keyword": "测试"})
        assert search.json() == {"funds": [{"code": "000001.OF", "name": "测试基金"}], "truncated": False}
        assert client.get("/api/v1/funds/000001/coverage").json() == {
            "start_date": "2024-01-02", "end_date": "2024-01-05",
        }
        route = "/api/v1/funds/000001.OF/analysis"
        response = client.get(route, params={"start_date": "2024-01-02", "end_date": "2024-01-05"})
        assert response.status_code == 200
        result = response.json()
        assert result["nav"][0]["unit_nav"] == 1.01
        assert result["nav"][0]["accum_nav"] is None
        assert result["performance"][1] == {
            "nav_date": "2024-01-03", "cumulative_return": None, "drawdown": None,
        }
        assert result["metrics"] is None
        assert "超过 1%" in result["metrics_error"]
        continuous = client.get(route, params={"start_date": "2024-01-04", "end_date": "2024-01-05"})
        assert continuous.status_code == 200
        assert continuous.json()["metrics"]["metrics"]["max_drawdown"] == pytest.approx(1 - 1.05 / 1.1)
        assert client.post(route).status_code == 405
    assert sha256(database.read_bytes()).digest() == before


def test_missing_database_returns_unavailable_without_creating_file(tmp_path):
    path = tmp_path / "missing.duckdb"
    with TestClient(create_app(path)) as client:
        response = client.get("/api/v1/funds", params={"keyword": "000001"})
    assert response.status_code == 503
    assert not path.exists()


def test_analysis_with_no_nav_in_range_returns_fund_details(database):
    with connect(database) as db:
        db.execute("UPDATE fund_basic SET found_date='2020-01-01' WHERE ts_code='000001.OF'")
        db.execute("""INSERT INTO fund_dividend (ts_code, ann_date, ex_date, div_cash, div_proc)
                   VALUES ('000001.OF','2024-01-19','2024-01-20',0.05,'实施')""")

    params = {"start_date": "2024-01-03", "end_date": "2024-01-03"}
    with TestClient(create_app(database)) as client:
        response = client.get("/api/v1/funds/000001/analysis", params=params)
        assert response.status_code == 200
        result = response.json()
        assert result["fund"] == {"code": "000001.OF", "name": "测试基金"}
        assert result["actual_range"] is None and result["nav"] == result["performance"] == []
        assert result["metrics"] is None
        assert result["details"]["basic"]["found_date"] == "2020-01-01"
        assert result["details"]["dividends"][0]["div_cash"] == 0.05
        assert client.get("/api/v1/funds/999999/analysis", params=params).status_code == 404


def test_split_import_and_dividend_display_on_existing_database(database):
    with connect(database) as db:
        db.execute("DROP TABLE fund_split")
        db.execute("""INSERT INTO fund_dividend (ts_code, ann_date, ex_date, div_cash, div_proc)
                      VALUES ('000001.OF','2024-01-19','2024-01-20',0.05,'实施')""")
    url = "/api/v1/funds/000001/analysis?start_date=2024-01-04&end_date=2024-01-05"
    with TestClient(create_app(database)) as client:
        before = client.get(url).json()["details"]
        assert [record["div_cash"] for record in before["dividends"]] == [0.05]

        raw = pd.DataFrame({"拆分折算日": ["2024-01-21", "2024-01-18", "2024-01-22"],
                            "拆分折算比例": ["1:1.0410", "1:0.6048", "暂未披露"]})
        frame = pd.DataFrame([("000001", day, ratio) for day, ratio in split_records(raw)],
                             columns=["ts_code", "event_date", "split_ratio"])
        assert save_splits(database, frame) == {"inserted": 2, "updated": 0, "unchanged": 0}
        assert save_splits(database, frame)["unchanged"] == 2
        with pytest.raises(ValueError):
            save_splits(database, pd.concat([frame, frame.iloc[:1].assign(split_ratio="1.1000")]))

        after = client.get(url).json()["details"]
        assert not after["errors"]
        assert [(r["split_date"], r["split_ratio"], r["div_cash"]) for r in after["dividends"]] == [
            ("2024-01-21", 1.041, None), (None, None, 0.05), ("2024-01-18", 0.6048, None),
        ]


def test_benchmark_disclosures_and_comparison_reuse_local_data(database):
    with connect(database) as db:
        db.execute("UPDATE fund_basic SET found_date='2020-01-01', fund_type='混合型' WHERE ts_code='000001.OF'")
        db.execute("INSERT INTO fund_basic (ts_code, name) VALUES ('000002.OF', '对照基金')")
        db.execute("""INSERT INTO fund_nav (ts_code, nav_date, ann_date, unit_nav, adj_nav) VALUES
                   ('000002.OF','2024-01-02','2024-01-02',1,1),
                   ('000002.OF','2024-01-03','2024-01-03',1.1,1.1),
                   ('000002.OF','2024-01-04','2024-01-04',1.05,1.05),
                   ('000002.OF','2024-01-05','2024-01-05',1.2,1.2)""")
        db.execute("""INSERT INTO index_daily VALUES ('000300.SH','2024-01-02',100),
                   ('000300.SH','2024-01-04',110),('000905.SH','2024-01-04',120)""")
        db.execute("""INSERT INTO fund_category (ts_code, source, snapshot_date, category)
                   VALUES ('000001.OF','akshare_eastmoney','2024-01-05','混合型-偏股')""")
        db.execute("""INSERT INTO fund_dividend (ts_code, ann_date, ex_date, div_cash, div_proc) VALUES
                   ('000001.OF','2024-01-19','2024-01-20',0.05,'实施'),
                   ('000001.OF','2024-01-18','2024-01-20',NULL,'预案')""")
        db.execute("""INSERT INTO fund_manager (ts_code, name, begin_date, ann_date) VALUES
                   ('000001.OF','经理甲','2023-01-01','2023-01-02')""")
        db.execute("INSERT INTO fund_asset VALUES ('000001.OF','2024-01-31','2023-12-31',10000,NULL)")

    with TestClient(create_app(database)) as client:
        analysis = client.get("/api/v1/funds/000001/analysis", params={
            "start_date": "2024-01-02", "end_date": "2024-01-04", "benchmarks": ["000300.SH", "000905.SH"],
        })
        assert analysis.status_code == 200
        result = analysis.json()
        benchmark, = result["benchmarks"]
        assert [point["cumulative_return"] for point in benchmark["points"]] == [0, None, pytest.approx(0.1)]
        assert "区间首日" in result["benchmark_errors"]["000905.SH"]
        assert result["peer_returns"]["as_of"] == "2024-01-05"
        assert result["peer_returns"]["category"] == "混合型-偏股"
        assert result["peer_returns"]["category_source"] == "akshare_eastmoney"
        details = result["details"]
        assert details["basic"]["found_date"] == "2020-01-01"
        assert [record["div_cash"] for record in details["dividends"]] == [0.05, None]
        assert details["managers"][0]["end_date"] is None
        assert details["asset"]["total_netasset"] is None

        comparison = client.get("/api/v1/comparison", params={
            "codes": ["000001", "000002.OF"], "start_date": "2024-01-01", "end_date": "2024-01-31",
        })
        assert comparison.status_code == 200
        result = comparison.json()
        assert result["actual_range"] == {"start_date": "2024-01-02", "end_date": "2024-01-05"}
        assert result["returns"]["000001.OF"][:2] == [0, None]
        assert result["returns"]["000002.OF"][0] == 0
        assert result["metrics"]["000001.OF"] is None and result["metrics"]["000002.OF"] is not None

        duplicate = client.get("/api/v1/comparison", params={
            "codes": ["000001", "000001.OF"], "start_date": "2024-01-02", "end_date": "2024-01-05",
        })
        assert duplicate.status_code == 422
