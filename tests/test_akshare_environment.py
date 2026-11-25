"""验证 AKShare 子进程使用当前环境, 保留超时和失败反馈."""

from datetime import date
import importlib.util
import json
import subprocess
import sys
from types import SimpleNamespace

import pytest

from etl import nav_update_audit
from scripts import repair_nav, update_fund_categories


DAY = date(2026, 6, 1)
CASES = [
    (lambda: nav_update_audit.fetch_reference("000001.OF", DAY), "api.akshare_nav", 180,
     json.dumps({"unit": [[str(DAY), 1]], "accum": [[str(DAY), 1]], "cash": [], "splits": []})),
    (lambda: repair_nav._akshare_candidate("000001.OF", DAY, DAY), "etl.nav_reconcile", 180,
     "nav_date,unit_nav,reference_adj_nav\n2026-06-01,1,1\n"),
    (update_fund_categories._fetch_list, None, 90, "code,category\n000001,test\n"),
]


@pytest.mark.parametrize("call,module,timeout,stdout", CASES)
def test_requests_use_current_python_and_keep_timeout(monkeypatch, call, module, timeout, stdout):
    def run(command, **options):
        assert command[:3] == [sys.executable, "-X", "utf8"]
        assert options["timeout"] == timeout
        if module:
            assert command[3:5] == ["-m", module]
        return SimpleNamespace(returncode=0, stdout=stdout, stderr="")

    monkeypatch.setattr(subprocess, "run", run)
    result = call()
    if module == "api.akshare_nav":
        assert result[0].loc[DAY] == 1
    else:
        assert len(result) == 1


@pytest.mark.parametrize("call,module,timeout,stdout", CASES)
def test_missing_dependency_does_not_try_another_project(monkeypatch, call, module, timeout, stdout):
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: None)
    monkeypatch.setattr(update_fund_categories, "find_spec", lambda name: None)
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: pytest.fail("依赖缺失时不应启动其他环境"))
    with pytest.raises(ValueError, match="requirements.txt"):
        call()


@pytest.mark.parametrize("call,module,timeout,stdout", CASES)
def test_child_failure_is_reported(monkeypatch, call, module, timeout, stdout):
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs:
                        SimpleNamespace(returncode=1, stdout="", stderr="request failed"))
    with pytest.raises(ValueError, match="AKShare"):
        call()


def test_daily_review_timeout_becomes_readable_error(monkeypatch):
    def run(command, **options):
        raise subprocess.TimeoutExpired(command, options["timeout"])

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(ValueError, match="180 秒"):
        nav_update_audit.fetch_reference("000001.OF", DAY)
