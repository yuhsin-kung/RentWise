import sqlite3
from contextlib import closing

import numpy as np
import pytest

from rentwise import opendata as o

GARBAGE = """行政區,里別,分隊,局編,車號,路線,車次,抵達時間,離開時間,地點,經度,緯度
士林區,甲里,隊,1,A,甲線,第1車,2110,2115,近的,121.5000,"25.0510,"
士林區,甲里,隊,1,A,甲線,第1車,2411,2413,遠的,121.5000,25.0520
士林區,甲里,隊,1,A,甲線,第1車,2100,2105,壞座標,0,0
"""
INDEX = """住宅租金指數類別,期別,季指數,季變動率,標準租金單價（新台幣元每坪每月）
公寓,107Q3,83.85,-,801
全市,115Q2,110.14,0.60,"1,462"
,,,,
"""


@pytest.fixture
def files(tmp_path, monkeypatch):
    for name, text in zip(o.FILES, (GARBAGE, INDEX)):
        (tmp_path / name).write_text(text, encoding="utf-8-sig")
    monkeypatch.setattr(o, "OPENDATA_DIR", tmp_path)
    monkeypatch.setattr(o, "APP_DB", tmp_path / "app.db")
    return tmp_path


@pytest.fixture
def around(files):
    o.main(["--local"])
    return o.Surroundings(files / "app.db")


@pytest.mark.parametrize("raw,expected", [("2130", "21:30"), ("2411", "00:11"), ("930", None), ("2175", None), ("", None)])
def test_clock(raw, expected):
    assert o.clock(raw) == expected


def test_import_cleans_dirty_rows(around, files):
    assert around.stops["place"].tolist() == ["近的", "遠的"]    # 多餘逗號修好，壞座標排除
    with closing(sqlite3.connect(files / "app.db")) as db, db:
        assert db.execute("SELECT * FROM rent_index").fetchall() == [
            ("公寓", "107Q3", 83.85, None, 801), ("全市", "115Q2", 110.14, .6, 1462)]


def test_garbage_is_sorted_and_limited_by_distance(around):
    found = around.garbage("台北市", 25.05, 121.5)
    assert [(f["place"], f["arrive"], f["meters"]) for f in found] == [("近的", "21:10", 111), ("遠的", "00:11", 222)]
    assert [f["place"] for f in around.garbage("台北市", 25.05, 121.5, radius=150)] == ["近的"]
    assert around.garbage("台北市", 25.2, 121.5) == []


def test_outside_taipei_or_missing_position_is_unknown(around):
    for place in (("新北市", 25.05, 121.5), ("台北市", np.nan, np.nan), ("台北市", None, None)):
        assert around.garbage(*place) is None


class Reply:
    def __init__(self, text):
        self.content = text.encode("utf-8-sig")

    def raise_for_status(self):
        pass


def test_bad_download_keeps_old_files(files, monkeypatch):
    before = {n: (files / n).read_bytes() for n in o.FILES}
    pages = iter([Reply(GARBAGE + "\n"), Reply("<html>維護中</html>")])
    monkeypatch.setattr(o.requests, "get", lambda *a, **k: next(pages))
    with pytest.raises(ValueError):
        o.download(files)
    assert before == {n: (files / n).read_bytes() for n in o.FILES}


def test_download_replaces_files(files, monkeypatch):
    pages = iter([Reply(GARBAGE), Reply(INDEX)])
    monkeypatch.setattr(o.requests, "get", lambda *a, **k: next(pages))
    o.download(files)
    o.main(["--local"])
    assert len(o.Surroundings(files / "app.db").stops) == 2
