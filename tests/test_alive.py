"""當場確認房源還在不在。全部用假的回應，不連外。"""

import sqlite3
from types import SimpleNamespace

import pandas as pd
import pytest
import requests

from rentwise import alive, clean, paths


@pytest.fixture(autouse=True)
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(alive, "ALIVE_DB", tmp_path / "alive.db")
    monkeypatch.setattr(paths, "CRAWL_DB", tmp_path / "crawl.db")
    monkeypatch.setattr(alive, "GAP", 0)
    return tmp_path


def site(code, text="", calls=None):
    def get(url, **more):
        if calls is not None:
            calls.append(url)
        return SimpleNamespace(status_code=code, text=text)
    return get


@pytest.mark.parametrize("code,text,state", [(200, '<div class="house-price">', alive.HERE), (404, "", alive.GONE), (410, "", alive.GONE), (200, "很抱歉，您查詢的物件不存在", alive.GONE),
                                             (200, "請稍候", alive.UNSURE), (500, "", alive.UNSURE), (0, "", alive.UNSURE)])
def test_reads_the_answer(code, text, state):
    assert alive.read(code, text) == state


def test_asks_once_and_remembers():
    calls = []
    assert alive.check(5, site(404, calls=calls))[0] == alive.GONE and alive.check(5, site(200, calls=calls))[0] == alive.GONE
    assert calls == ["https://rent.591.com.tw/5"] and list(alive.gone()) == [5]


def test_unsure_is_not_remembered():
    def broken(url, **more):
        raise requests.ConnectionError
    assert alive.check(5, broken)[0] == alive.UNSURE and alive.gone() == {}
    assert alive.check(5, site(200, "house-price"))[0] == alive.HERE


def test_stops_asking_after_being_refused():
    calls = []
    assert alive.check(5, site(403, calls=calls))[0] == alive.UNSURE
    assert alive.check(6, site(200, "house-price", calls))[0] == alive.UNSURE and len(calls) == 1 and alive.gone() == {}


def test_respects_the_crawlers_rest(folder):
    with sqlite3.connect(folder / "crawl.db") as db:
        db.execute("CREATE TABLE meta (key, value)")
        db.execute("INSERT INTO meta VALUES ('blocked_at', ?)", (alive.stamp(),))
    db.close()
    assert alive.check(5, lambda *a, **k: pytest.fail("休息中不應該再問"))[0] == alive.UNSURE


def test_homes_missing_for_days_are_hidden_but_recent_ones_are_not():
    df = pd.DataFrame({"id": [1, 2, 3], "listed": [1, 1, 1], "missed": [1, 1, 0], "last_seen_at": ["2026-12-22 10:00:00", "2026-12-26 10:00:00", "2026-12-26 20:00:00"]})
    assert clean.hide_missing(df, "2026-12-26 18:51:21")["listed"].tolist() == [0, 1, 1]
