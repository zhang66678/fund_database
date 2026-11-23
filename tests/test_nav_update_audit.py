from datetime import date
from decimal import Decimal

import pandas as pd
import pytest

from database.connection import connect
from database.schema import initialize
from etl.update_funds import update_funds
from etl import nav_update_audit


CODE = "000001.OF"
DAYS = [date(2020, 1, day) for day in (1, 2, 3)]


def _database(tmp_path):
    path = tmp_path / "daily.duckdb"
    with connect(path) as db:
        initialize(db)
        db.execute("INSERT INTO fund_basic(ts_code,found_date,fund_type) VALUES (?,?,'混合型')", [CODE, DAYS[0]])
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
        return pd.DataFrame([dict(ts_code=CODE,nav_date=day.strftime('%Y%m%d'),ann_date=day.strftime('%Y%m%d'),
                                  unit_nav=str(unit),accum_nav=str(accum),adj_nav=str(adj))
                             for day,unit,accum,adj in self.rows],columns=fields.split(','))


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

    def fetch(code):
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


def test_known_dividend_and_weekend_need_no_akshare(tmp_path,monkeypatch):
    path = _database(tmp_path)
    with connect(path) as db:
        db.execute("INSERT INTO fund_dividend(ts_code,ann_date,ex_date,net_ex_date,div_cash,div_proc) VALUES (?,?,?,?,0.2,'实施')",
                   [CODE,DAYS[0],DAYS[1],DAYS[1]])
        db.execute("INSERT INTO trade_calendar VALUES ('SSE','2020-01-04',0)")
        db.execute("INSERT INTO trade_calendar VALUES ('SSE','2020-01-05',0)")
    monkeypatch.setattr(nav_update_audit,'fetch_reference',lambda code:pytest.fail('正常分红不应查询 AKShare'))
    result=update_funds(Source([(DAYS[1],0.8,1,2),(DAYS[2],0.81,1.01,2.025)]),path,end=date(2020,1,5),datasets=['nav'])
    assert result['status']=='completed'
    assert result['funds'][0]['nav_audit']['missing_open_dates']==[]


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
    monkeypatch.setattr(nav_update_audit,'fetch_reference',lambda code:_reference())
    monkeypatch.setattr(sys,'argv',['update_database','--database',str(path),'--codes',CODE,
                                   '--datasets','nav','--end-date','2020-01-03'])
    assert update_database.main()==0
    summary=json.loads(next((tmp_path/'logs/database').glob('database_update_*.json')).read_text(encoding='utf-8'))
    assert summary['funds'][0]['nav_audit']['filled_dates']==['2020-01-02']
    with connect(path,read_only=True) as db:
        assert db.execute('SELECT count(*) FROM trade_calendar').fetchone()[0]==3
        assert db.execute('SELECT count(*) FROM fund_nav').fetchone()[0]==3
