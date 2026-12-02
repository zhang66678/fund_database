"""分红异常复核, 失败保护和独立写入的回归检查."""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace
import subprocess
import sys

import pandas as pd
import pytest

from api.akshare_dividend import fetch_dividends
from api.fund_fields import DIV_FIELDS
from database.connection import connect
from database.schema import initialize
from etl.update_funds import update_funds


CODE = "003816.OF"
ROW = dict(ts_code=CODE, ann_date="20250101", div_proc="实施", record_date="20250102",
           ex_date="20250102", pay_date="20250103", div_cash="0.2", net_ex_date="20250102")
EVENT = dict(ex_date="2025-01-02", record_date="2025-01-02", pay_date="2025-01-03", div_cash="0.2")


@pytest.fixture
def database(tmp_path):
    path = tmp_path / "fund.duckdb"
    with connect(path) as db:
        initialize(db)
        db.execute("INSERT INTO fund_basic(ts_code,name,found_date) VALUES (?,?,'2020-01-01')", [CODE, CODE])
    return path


def run(database, rows, *, akshare_workers=1, codes=None):
    class Source:
        def query(self, endpoint, fields, **params):
            assert endpoint == "fund_div"
            if isinstance(rows, Exception):
                raise rows
            return pd.DataFrame([] if params["offset"] else rows, columns=fields.split(","))
    return update_funds(Source(), database, end=date(2025, 2, 1), datasets=["dividend"], codes=codes,
                        workers=2, akshare_workers=akshare_workers)


def test_normal_and_complementary_dividends_need_no_review(database, monkeypatch):
    monkeypatch.setattr("etl.update_funds.review_dividends", lambda *args: pytest.fail("unnecessary request"))
    result = run(database, [ROW, {**ROW, "net_ex_date": None}])
    assert result["status"] == "completed"
    assert "dividend_audit" not in result["funds"][0]
    assert result["funds"][0]["counts"]["fund_dividend"]["inserted"] == 1


def test_verified_zero_dividend_is_skipped_but_unknown_zero_is_quarantined(database, monkeypatch):
    code = "000255.OF"
    with connect(database) as db:
        db.execute("INSERT INTO fund_basic(ts_code, name, found_date) VALUES (?,?,'2013-09-06')", [code, code])
    monkeypatch.setattr("etl.update_funds.review_dividends", lambda *args: pytest.fail("unnecessary request"))
    verified = dict(ts_code=code, ann_date="20190117", div_proc="实施", record_date="20190121",
                    ex_date="20190121", pay_date="20190122", div_cash="0.0")
    positive = {**ROW, "ts_code": code}
    result = run(database, [positive, verified, verified], codes=[code])
    assert result["status"] == "completed"
    assert result["funds"][0]["details"]["fund_dividend"]["verified_no_dividend_rows"] == 2
    with connect(database, read_only=True) as db:
        assert db.execute("SELECT checked_through FROM fund_dividend_sync WHERE ts_code=?", [code]).fetchone() == (date(2025, 2, 1),)
    unresolved = run(database, [positive, {**verified, "pay_date": "20190123"}], codes=[code])
    assert unresolved["status"] == "partial"
    with connect(database, read_only=True) as db:
        assert db.execute("SELECT div_cash FROM fund_dividend WHERE ts_code=?", [code]).fetchall() == [(Decimal("0.2"),)]


def test_full_dividend_fetch_respects_announcement_cutoff(database, monkeypatch):
    monkeypatch.setattr("etl.update_funds.review_dividends", lambda *args: pytest.fail("unnecessary request"))
    with connect(database) as db:
        db.execute("INSERT INTO fund_dividend(ts_code,ann_date,ex_date,div_proc,div_cash) "
                   "VALUES (?,'2025-02-02','2025-02-03','实施',0.15)", [CODE])
    boundary = {**ROW, "ann_date": "20250201", "ex_date": "20250203", "record_date": "20250203",
                "net_ex_date": "20250203", "pay_date": "20250204"}
    later = {**boundary, "ann_date": "20250203", "div_cash": "0.25"}
    result = run(database, [ROW, boundary, later])
    assert result["status"] == "completed"
    assert result["funds"][0]["details"]["fund_dividend"]["end"] == "2025-02-01"
    with connect(database, read_only=True) as db:
        assert db.execute("SELECT ann_date FROM fund_dividend ORDER BY ann_date").fetchall() == [
            (date(2025, 1, 1),), (date(2025, 2, 1),), (date(2025, 2, 2),)
        ]


@pytest.mark.parametrize("field,value", [("div_cash", "0.3"), ("pay_date", "20250104"),
                                         ("net_ex_date", "20250103")])
def test_conflict_uses_only_akshare_supported_version(database, monkeypatch, field, value):
    calls = []
    monkeypatch.setattr("etl.update_funds.review_dividends", lambda *args: (calls.append(args) or [EVENT], None))
    result = run(database, [ROW, {**ROW, field: value}])
    assert len(calls) == 1
    assert result["status"] == "completed", result
    audit = result["funds"][0]["dividend_audit"]
    assert audit["confirmed_rows"] == 1 and not audit["unresolved"]
    assert pd.read_csv(audit["review_file"]).shape[0] == 1
    with connect(database, read_only=True) as db:
        assert db.execute("SELECT div_cash,pay_date,net_ex_date FROM fund_dividend").fetchall() == [
            (Decimal("0.2000000000"), date(2025, 1, 3), date(2025, 1, 2))]


@pytest.mark.parametrize("case", ["unconfirmed_field", "missing_ann", "invalid_amount", "fetch_failed", "deferred"])
def test_unresolved_anomaly_preserves_existing_and_reports_partial(database, monkeypatch, case):
    with connect(database) as db:
        db.execute("INSERT INTO fund_dividend(ts_code,ann_date,ex_date,div_proc,div_cash) "
                   "VALUES (?,'2025-01-01','2025-01-02','实施',0.1)", [CODE])
    rows = [ROW, {**ROW, "div_cash": "0.3"}]
    if case == "unconfirmed_field":
        rows = [{**ROW, "account_date": day} for day in ["20250103", "20250104"]]
    elif case == "missing_ann":
        rows = [{**ROW, "ann_date": None}]
    elif case == "invalid_amount":
        rows = [{**ROW, "div_cash": "NaN"}]
    monkeypatch.setattr("etl.update_funds.review_dividends", lambda *args:
                        (None, "offline failure") if case == "fetch_failed" else ([EVENT], None))
    if case == "deferred":
        monkeypatch.setattr("etl.update_funds.review_dividends", lambda *args: pytest.fail("deferred request"))
    result = run(database, rows, akshare_workers=0 if case == "deferred" else 1)
    assert result["status"] == "partial"
    assert result["funds"][0]["dividend_audit"]["unresolved"]
    if case == "deferred":
        assert result["funds"][0]["dividend_audit"]["akshare_deferred"]
    with connect(database, read_only=True) as db:
        assert db.execute("SELECT div_cash FROM fund_dividend").fetchall() == [(Decimal("0.1000000000"),)]


def test_missing_source_history_does_not_invent_announcement(database, monkeypatch):
    with connect(database) as db:
        db.execute("INSERT INTO fund_dividend(ts_code,ann_date,ex_date,div_proc,div_cash) "
                   "VALUES (?,'2025-01-01','2025-01-02','实施',0.2)", [CODE])
    calls = []
    monkeypatch.setattr("etl.update_funds.review_dividends", lambda *args: (calls.append(args) or [EVENT], None))
    result = run(database, [])
    assert calls and result["status"] == "partial"
    assert result["funds"][0]["dividend_audit"]["reference_events"] == 1
    with connect(database, read_only=True) as db:
        assert db.execute("SELECT count(*) FROM fund_dividend").fetchone()[0] == 1


def test_normal_groups_survive_unresolved_group(database, monkeypatch):
    monkeypatch.setattr("etl.update_funds.review_dividends", lambda *args: ([], None))
    good = {**ROW, "ann_date": "20250201", "ex_date": "20250202", "record_date": "20250202", "pay_date": "20250203"}
    result = run(database, [ROW, {**ROW, "div_cash": "0.3"}, good])
    assert result["status"] == "partial"
    with connect(database, read_only=True) as db:
        assert db.execute("SELECT ex_date FROM fund_dividend").fetchall() == [(date(2025, 2, 2),)]


def test_invalid_versions_are_quarantined_without_an_online_review(database, monkeypatch):
    monkeypatch.setattr("etl.update_funds.review_dividends", lambda *args: pytest.fail("unnecessary request"))
    missing = {**ROW, "ann_date": None, "ex_date": None, "div_cash": "0"}
    invalid = {**ROW, "ann_date": "20250102", "record_date": "20250103"}
    result = run(database, [ROW, missing, invalid])
    assert result["status"] == "partial"
    assert len(result["funds"][0]["dividend_audit"]["unresolved"]) == 2
    with connect(database, read_only=True) as db:
        assert db.execute("SELECT ann_date FROM fund_dividend").fetchall() == [(date(2025, 1, 1),)]


@pytest.mark.parametrize("ratio, expected_calls", [("1.1004", 0), ("1.25", 1)])
def test_empty_dividend_history_checks_that_split_explains_nav(database, monkeypatch, ratio, expected_calls):
    with connect(database) as db:
        db.execute("INSERT INTO fund_nav(ts_code,ann_date,nav_date,unit_nav,accum_nav,adj_nav) VALUES "
                   "(?,'2025-01-01','2025-01-01',1.1,1.1,1.1),"
                   "(?,'2025-01-02','2025-01-02',1,1.1,1.1004)", [CODE, CODE])
        db.execute("INSERT INTO fund_split VALUES (?,'2025-01-02',?)", [CODE, ratio])
    calls = []
    monkeypatch.setattr("etl.update_funds.review_dividends", lambda code, day: (calls.append(code) or [], None))
    result = run(database, [])
    assert len(calls) == expected_calls
    assert result["status"] == ("partial" if expected_calls else "completed")


def test_same_fund_reviews_dividend_before_nav(database, monkeypatch):
    calls = []
    monkeypatch.setattr("etl.update_funds.review_dividends", lambda *args: ([EVENT], None))

    def nav_audit(connection, prepared, **kwargs):
        assert prepared[0]["dividend_audit"]["confirmed_rows"] == 1
        assert len(prepared[2]["fund_dividend"]) == 1
        reference, error = yield CODE, date(2025, 1, 2)
        assert reference == "nav reference" and error is None
        calls.append("nav checked")

    monkeypatch.setattr("etl.update_funds.audit_update", nav_audit)
    monkeypatch.setattr("etl.update_funds.review_reference", lambda *args: ("nav reference", None))
    result = run(database, [ROW, {**ROW, "div_cash": "0.3"}])
    assert result["status"] == "completed" and calls == ["nav checked"]
    assert result["funds"][0]["counts"]["fund_dividend"]["inserted"] == 1


def test_akshare_parser_preserves_decimal_precision_and_units():
    frame = pd.DataFrame({"除息日": ["2025-01-02"], "权益登记日": ["2025-01-02"],
                          "分红发放日": ["2025-01-03"], "每10份分红": ["每10份派现金120.5200元"]})
    client = SimpleNamespace(fund_open_fund_info_em=lambda **kwargs: frame)
    assert fetch_dividends(client, CODE)[0]["div_cash"] == "12.0520"
    frame.loc[0, "每10份分红"] = "每份派现金12元"
    with pytest.raises(ValueError, match="单位与表头"):
        fetch_dividends(client, CODE)


@pytest.mark.parametrize("case", ["success", "failure", "timeout"])
def test_dividend_review_uses_project_environment_and_reports_failures(monkeypatch, case):
    from etl.dividend_update_audit import review_dividends
    monkeypatch.setattr("importlib.util.find_spec", lambda name: object())

    def child(command, **options):
        assert command == [sys.executable, "-X", "utf8", "-m", "api.akshare_dividend", CODE]
        assert options["timeout"] == 180
        if case == "timeout":
            raise subprocess.TimeoutExpired(command, 180)
        return SimpleNamespace(returncode=1 if case == "failure" else 0, stdout="[]", stderr="request failed")

    monkeypatch.setattr(subprocess, "run", child)
    reference, error = review_dividends(CODE)
    if case == "success":
        assert reference == [] and error is None
    else:
        assert reference is None and error


def test_dividend_deferred_cli_exports_retry_file(database, tmp_path, monkeypatch):
    import json
    from scripts import update_database

    class Source:
        def query(self, endpoint, fields, **params):
            return pd.DataFrame([] if params["offset"] else [ROW, {**ROW, "div_cash": "0.3"}],
                                columns=DIV_FIELDS.split(","))

    monkeypatch.setattr(update_database, "ROOT", tmp_path)
    monkeypatch.setattr(update_database, "Source", Source)
    monkeypatch.setattr("etl.update_funds.review_dividends", lambda *args: pytest.fail("deferred request"))
    monkeypatch.setattr(sys, "argv", ["update_database", "--database", str(database),
                                     "--datasets", "dividend", "--akshare-workers", "0"])
    assert update_database.main() == 1
    summary = json.loads(next((tmp_path / "logs/database").glob("*.json")).read_text(encoding="utf-8"))
    assert pd.read_csv(summary["akshare_pending_file"]).ts_code.tolist() == [CODE]
