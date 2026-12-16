from datetime import date
from decimal import Decimal
from threading import Event, get_ident

import pandas as pd
import pytest

from database.connection import connect
from database.schema import initialize
from api.akshare_nav import fetch_nav
from etl.update_funds import update_funds
from etl import nav_update_audit
from etl.update_scope import read_disclosure_overrides


CODE = "000001.OF"
DAYS = [date(2020, 1, day) for day in (1, 2, 3)]


def _database(tmp_path):
    path = tmp_path / "daily.duckdb"
    with connect(path) as db:
        initialize(db)
        db.execute("INSERT INTO fund_basic(ts_code,found_date,purc_startdate,fund_type) VALUES (?,?,?,'混合型')",
                   [CODE, DAYS[0], DAYS[0]])
        db.execute("INSERT INTO fund_nav VALUES (?,?,?,1,1,2,NULL)", [CODE, DAYS[0], DAYS[0]])
        db.executemany("INSERT INTO trade_calendar VALUES ('SSE',?,1)", [(day,) for day in DAYS])
    return path


def _reference():
    unit = pd.Series({day: 1 + index / 100 for index,day in enumerate(DAYS)})
    return unit, unit.copy(), {}, set()


class Source:
    def __init__(self, rows):
        self.rows = rows

    def query(self, endpoint, fields, **params):
        assert endpoint == "fund_nav"
        return pd.DataFrame([dict(ts_code=params["ts_code"],nav_date=day.strftime('%Y%m%d'),ann_date=day.strftime('%Y%m%d'),
                                  unit_nav=str(unit),accum_nav=str(accum),adj_nav=str(adj))
                             for day,unit,accum,adj in self.rows],columns=fields.split(','))


def test_locally_adjusted_nav_fetches_units_and_applies_cash_dividend(tmp_path, monkeypatch):
    from api.fund_fields import UNIT_NAV_FIELDS

    path = _database(tmp_path)
    with connect(path) as db:
        db.execute("INSERT INTO fund_nav_local_adjustment VALUES (?,?)", [CODE, DAYS[0]])
        db.execute("UPDATE fund_basic SET due_date=? WHERE ts_code=?", [DAYS[1], CODE])

    class UnitSource(Source):
        def query(self, endpoint, fields, **params):
            if endpoint == "fund_div":
                rows = [] if params["offset"] else [
                    dict(ts_code=CODE, ann_date="20200101", record_date="20200102", ex_date="20200102",
                         pay_date="20200102", net_ex_date="20200102", div_cash="0.2", div_proc="实施")
                ]
                return pd.DataFrame(rows, columns=fields.split(','))
            assert fields == UNIT_NAV_FIELDS
            assert params["start_date"] == params["end_date"] == "20200102"
            return super().query(endpoint, fields, **params)

    monkeypatch.setattr("etl.update_fund_data.fetch_split_ratios", lambda code: {})
    result = update_funds(UnitSource([(DAYS[1], .82, 1.02, 0)]), path, end=DAYS[2], datasets=["nav"])
    assert result["status"] == "completed"
    with connect(path, read_only=True) as db:
        assert db.execute("SELECT nav_date, accum_nav, adj_nav FROM fund_nav ORDER BY nav_date").fetchall() == [
            (DAYS[0], Decimal(1), Decimal(2)), (DAYS[1], None, Decimal("2.05"))
        ]


def test_new_fund_first_week_before_open_does_not_require_daily_nav(tmp_path, monkeypatch):
    path = _database(tmp_path)
    with connect(path) as db:
        db.execute("UPDATE fund_basic SET purc_startdate=NULL")
    monkeypatch.setattr(nav_update_audit, "fetch_reference", lambda *_: pytest.fail("成立首周无需逐日复核"))
    result = update_funds(Source([]), path, end=DAYS[2], datasets=["nav"])
    summary = result["funds"][0]["nav_audit"]
    assert summary["pending_disclosure_dates"] == [str(d) for d in DAYS[1:]]
    assert not summary["missing_open_dates"]


@pytest.mark.parametrize("case", ["normal", "jump", "missing", "akshare_failure", "conflict", "late_failure"])
def test_daily_entry_checks_and_repairs_before_write(tmp_path, monkeypatch, case):
    path = _database(tmp_path)
    rows = [(DAYS[1],1.01,1.01,2.02),(DAYS[2],1.02,1.02,2.04)]
    if case == "missing":
        rows = rows[1:]
    if case in {"jump", "akshare_failure", "conflict"}:
        rows = [(day,unit,accum,Decimal(str(adj))*Decimal('2.5')) for day,unit,accum,adj in rows]
    if case == "late_failure":
        rows[-1] = (DAYS[2],1.02,1.02,Decimal('5.1'))
    calls = []

    def fetch(code, day):
        calls.append(code)
        if case in {"akshare_failure", "late_failure"}:
            raise ValueError("simulated failure")
        if case == "conflict":
            unit,accum,cash,splits = _reference()
            unit.loc[DAYS[1]] = 1.2
            return unit,accum,cash,splits
        return _reference()

    monkeypatch.setattr(nav_update_audit,"fetch_reference",fetch)
    result = update_funds(Source(rows),path,end=DAYS[2],datasets=['nav'])
    assert calls == ([] if case == "normal" else [CODE])
    assert result['status'] == ('partial' if case in {'akshare_failure','late_failure','conflict'} else 'completed')
    with connect(path,read_only=True) as db:
        nav = db.execute('SELECT nav_date,ann_date,adj_nav FROM fund_nav ORDER BY nav_date').fetchall()
    if case in {'akshare_failure','late_failure','conflict'}:
        assert len(nav) == (2 if case == 'late_failure' else 1)
        assert result['funds'][0]['nav_audit']['unresolved']
    else:
        assert [r[2] for r in nav] == list(map(Decimal,['2','2.02','2.04']))
        assert nav[1][1] == DAYS[1]
        again = update_funds(Source(rows),path,end=DAYS[2],datasets=['nav'])
        assert again['funds'][0]['counts']['fund_nav']['inserted'] == 0


@pytest.mark.parametrize("adj, expected_days", [
    (2.04, [DAYS[0], DAYS[2]]),
    (5.1, [DAYS[0]]),
])
def test_unfilled_gap_does_not_block_later_nav_audit(tmp_path, monkeypatch, adj, expected_days):
    path = _database(tmp_path)
    calls = []

    def fetch(code, day):
        calls.append(day)
        raise ValueError("AKShare 缺少当日单位净值")

    monkeypatch.setattr(nav_update_audit, "fetch_reference", fetch)
    result = update_funds(Source([(DAYS[2], 1.02, 1.02, adj)]), path, end=DAYS[2], datasets=["nav"], full_history=True)
    audit = result["funds"][0]["nav_audit"]
    assert result["status"] == "partial"
    assert audit["missing_open_dates"] == [str(DAYS[1])]
    assert audit.get("blocked_from") == (str(DAYS[2]) if adj == 5.1 else None)
    assert calls == ([DAYS[1], DAYS[2]] if adj == 5.1 else [DAYS[1]])
    with connect(path, read_only=True) as db:
        assert [row[0] for row in db.execute("SELECT nav_date FROM fund_nav ORDER BY nav_date").fetchall()] == expected_days


def test_known_dividend_and_weekend_need_no_akshare(tmp_path,monkeypatch):
    path = _database(tmp_path)
    with connect(path) as db:
        db.execute("INSERT INTO fund_dividend(ts_code,ann_date,ex_date,net_ex_date,div_cash,div_proc) VALUES (?,?,?,?,0.2,'实施')",
                   [CODE,DAYS[0],DAYS[1],DAYS[1]])
        db.execute("INSERT INTO trade_calendar VALUES ('SSE','2020-01-04',0)")
        db.execute("INSERT INTO trade_calendar VALUES ('SSE','2020-01-05',0)")
    monkeypatch.setattr(nav_update_audit,'fetch_reference',lambda *args:pytest.fail('正常分红不应查询 AKShare'))
    result=update_funds(Source([(DAYS[1],0.8,1,2),(DAYS[2],0.81,1.01,2.025)]),path,end=date(2020,1,5),datasets=['nav'])
    assert result['status']=='completed'
    assert result['funds'][0]['nav_audit']['missing_open_dates']==[]


def test_daily_update_repairs_cash_addition_return_to_ex_date_base(tmp_path, monkeypatch):
    path = _database(tmp_path)
    before, day = DAYS[:2]
    with connect(path) as db:
        db.execute("""INSERT INTO fund_dividend(ts_code,ann_date,ex_date,div_cash,div_proc)
                      VALUES (?,?,?,0.2,'实施')""", [CODE, before, day])
    unit = pd.Series({before: 1, day: 0.88})
    accum = pd.Series({before: 1, day: 1.08})
    monkeypatch.setattr(nav_update_audit, "fetch_reference", lambda *_: (unit, accum, {day: 0.2}, set()))

    result = update_funds(Source([(day, 0.88, 1.08, 2.16)]), path, end=day, datasets=["nav"])
    assert result["status"] == "completed"
    assert result["funds"][0]["nav_audit"]["corrected_dates"] == [str(day)]
    with connect(path, read_only=True) as db:
        assert db.execute("SELECT adj_nav FROM fund_nav WHERE nav_date=?", [day]).fetchone()[0] == Decimal("2.2")


@pytest.mark.parametrize(("category", "today", "incoming", "override", "pending"), [
    (None, "2026-11-28", [], False, True),
    (None, "2026-11-29", [], False, False),
    ("FOF-稳健型", "2026-12-02", [], False, True),
    ("FOF-稳健型", "2026-12-03", [], False, False),
    ("QDII-混合", "2026-12-01", [], False, True),
    ("QDII-混合", "2026-12-02", [], False, False),
    ("FOF-稳健型", "2026-11-30", [], True, False),
    ("FOF-稳健型", "2026-12-01", [("2026-11-30", 2.02)], False, False),
    ("FOF-稳健型", "2026-11-30", [("2026-11-27", 5)], False, False),
])
def test_disclosure_grace_applies_only_to_trailing_missing_dates(tmp_path, monkeypatch, category,
                                                            today, incoming, override, pending):
    from importlib import import_module

    path = _database(tmp_path)
    prev = date(2026, 11, 26)
    missing = date(2026, 11, 27)

    class ClockDate(date):
        @classmethod
        def today(cls):
            return date.fromisoformat(today)

    monkeypatch.setattr(import_module("etl.update_funds"), "date", ClockDate)
    with connect(path) as db:
        db.execute("DELETE FROM fund_nav")
        db.execute("INSERT INTO fund_nav VALUES (?,?,?,1,1,2,NULL)", [CODE, prev, prev])
        db.executemany("INSERT INTO trade_calendar VALUES ('SSE',?,?)", [
            (day, int(day.weekday() < 5)) for day in pd.date_range(prev, today).date
        ])
        if category:
            db.execute("""INSERT INTO fund_category (ts_code,source,snapshot_date,category)
                          VALUES (?,'akshare_eastmoney',?,?)""", [CODE, prev, category])
    overrides = None
    if override:
        config = tmp_path / "rules.csv"
        config.write_text("ts_code,days,day_type\n000001,0,calendar\n", encoding="utf-8")
        overrides = read_disclosure_overrides(config)
    calls = []

    def fetch(code, day):
        calls.append((code, day))
        raise ValueError("reference unavailable")

    monkeypatch.setattr(nav_update_audit, "fetch_reference", fetch)
    rows = [(date.fromisoformat(day), 1.01, 1.01, adj) for day, adj in incoming]
    end = max([missing, *[row[0] for row in rows]])
    result = update_funds(Source(rows), path, end=end, refresh_days=1, datasets=["nav"], disclosure_overrides=overrides)
    audit = result["funds"][0]["nav_audit"]
    assert calls == ([] if pending else [(CODE, missing)])
    assert audit["pending_disclosure_dates"] == ([str(missing)] if pending else [])
    assert audit["missing_open_dates"] == ([] if pending or (rows and rows[0][0] == missing) else [str(missing)])
    assert result["pending_disclosure_funds"] == int(pending)
    assert result["status"] == ("completed" if pending else "partial")


def test_update_command_fetches_calendar_and_fills_gap(tmp_path,monkeypatch):
    import sys
    import json
    from scripts import update_database

    path=_database(tmp_path)
    with connect(path) as db:
        db.execute('DELETE FROM trade_calendar')

    class WithCalendar(Source):
        def query(self,endpoint,fields,**params):
            if endpoint=='trade_cal':
                dates=pd.date_range(params['start_date'],params['end_date'])
                return pd.DataFrame({'exchange':'SSE','cal_date':dates.strftime('%Y%m%d'),'is_open':1})
            return super().query(endpoint,fields,**params)

    source=WithCalendar([(DAYS[2],1.02,1.02,2.04)])
    monkeypatch.setattr(update_database,'ROOT',tmp_path)
    monkeypatch.setattr(update_database,'Source',lambda:source)
    monkeypatch.setattr(nav_update_audit,'fetch_reference',lambda code, day:_reference())
    monkeypatch.setattr(sys,'argv',['update_database','--database',str(path),'--codes',CODE,
                                   '--datasets','nav','--end-date','2020-01-03'])
    assert update_database.main()==0
    summary=json.loads(next((tmp_path/'logs/database').glob('database_update_*.json')).read_text(encoding='utf-8'))
    assert summary['funds'][0]['nav_audit']['filled_dates']==['2020-01-02']
    with connect(path,read_only=True) as db:
        assert db.execute('SELECT count(*) FROM trade_calendar').fetchone()[0]==3
        assert db.execute('SELECT count(*) FROM fund_nav').fetchone()[0]==3


def test_normal_fund_is_written_while_akshare_waits(tmp_path, monkeypatch):
    from importlib import import_module

    updater = import_module("etl.update_funds")
    path = _database(tmp_path)
    other = "000002.OF"
    with connect(path) as db:
        db.execute("INSERT INTO fund_basic(ts_code,found_date,fund_type) VALUES (?,?,'混合型')", [other, DAYS[0]])
        db.execute("INSERT INTO fund_nav VALUES (?,?,?,1,1,2,NULL)", [other, DAYS[0], DAYS[0]])
    started, written = Event(), Event()
    writer = get_ident()

    class TwoFunds(Source):
        def query(self, endpoint, fields, **params):
            if params["ts_code"] == other:
                return Source([(DAYS[1], 1.01, 1.01, 2.02), *self.rows]).query(endpoint, fields, **params)
            return super().query(endpoint, fields, **params)

    def fetch(code, day):
        assert get_ident() != writer and code == CODE and day == DAYS[1]
        started.set()
        assert written.wait(5), "正常基金应在 AKShare 返回前入库"
        return _reference()

    original_save = updater.save_fund_update
    order = []

    def save(connection, prepared):
        assert get_ident() == writer
        record = original_save(connection, prepared)
        order.append(record["code"])
        if record["code"] == other:
            assert started.wait(5)
            written.set()
        return record

    monkeypatch.setattr(nav_update_audit, "fetch_reference", fetch)
    monkeypatch.setattr(updater, "save_fund_update", save)
    result = update_funds(TwoFunds([(DAYS[2], 1.02, 1.02, 2.04)]), path, end=DAYS[2], datasets=["nav"])
    assert order == [other, CODE]
    assert [record["code"] for record in result["funds"]] == [CODE, other]
    assert result["status"] == "completed"


def test_deferred_review_writes_safe_prefix_and_exports_retry_file(tmp_path, monkeypatch):
    import json
    import sys
    from scripts import update_database

    path = _database(tmp_path)
    source = Source([(DAYS[1], 1.01, 1.01, 2.02), (DAYS[2], 1.02, 1.02, 5.1)])
    monkeypatch.setattr(update_database, "ROOT", tmp_path)
    monkeypatch.setattr(update_database, "Source", lambda: source)
    monkeypatch.setattr(nav_update_audit, "fetch_reference", lambda *args: pytest.fail("暂缓模式不请求 AKShare"))
    monkeypatch.setattr(sys, "argv", ["update_database", "--database", str(path), "--datasets", "nav",
                                     "--end-date", str(DAYS[2]), "--akshare-workers", "0"])
    assert update_database.main() == 1
    log_dir = tmp_path / "logs/database"
    summary = json.loads(next(log_dir.glob("database_update_*.json")).read_text(encoding="utf-8"))
    assert pd.read_csv(summary["akshare_pending_file"]).ts_code.tolist() == [CODE]
    audit = summary["funds"][0]["nav_audit"]
    assert audit["akshare_deferred"] and audit["unresolved"][0]["nav_date"] == str(DAYS[2])
    with connect(path, read_only=True) as db:
        assert db.execute("SELECT max(nav_date) FROM fund_nav").fetchone()[0] == DAYS[1]


@pytest.mark.parametrize("missing", ["单位净值走势", "累计净值走势"])
def test_akshare_skips_remaining_requests_when_day_is_missing(missing):
    calls = []

    class Akshare:
        def fund_open_fund_info_em(self, *, symbol, indicator):
            calls.append(indicator)
            assert indicator in ("单位净值走势", "累计净值走势")
            day = DAYS[0] if indicator == missing else DAYS[1]
            return pd.DataFrame({"净值日期": [str(day)], indicator.removesuffix("走势"): [1.0]})

    with pytest.raises(ValueError, match="缺少当日"):
        fetch_nav(Akshare(), CODE, required_date=DAYS[1])
    assert calls == (["单位净值走势"] if missing == "单位净值走势" else ["单位净值走势", "累计净值走势"])
