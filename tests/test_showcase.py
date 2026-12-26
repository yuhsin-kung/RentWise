"""資料與模型成果頁：數字要和訓練報告、房源一致。"""

import sqlite3
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from rentwise import paths, showcase


@pytest.fixture
def homes():
    rows = [dict(id=i, district="大安區" if i < 60 else "坪林區", kind="雅房" if i % 2 else "獨立套房", rent=10_000 + i * 50, predicted_rent=(10_000 + i * 50) * (1.1 if i % 4 else 1.5)) for i in range(70)]
    return pd.DataFrame(rows + [dict(id=99, district="大安區", kind="雅房", rent=9000, predicted_rent=np.nan)])


def test_cleaning_counts(tmp_path):
    with sqlite3.connect(tmp_path / "a.db") as db:
        pd.DataFrame({"is_duplicate": [1, 0, 0], "is_commercial": [1, 1, 0], "is_outlier": [0, 0, 0]}).to_sql("listings", db, index=False)
    db.close()
    assert showcase.cleaning(tmp_path / "a.db") == {"全部": 3, "重複": 1, "商用": 2, "異常": 0}


def test_area_error_needs_enough_homes(homes):
    table = showcase.by_area(homes).set_index("district")
    assert table.loc["大安區", "total"] == 61 and round(table.loc["大安區", "error"], 1) == 10 and np.isnan(table.loc["坪林區", "error"])
    assert showcase.area_words(table.reset_index()) == ""


def test_weights_are_grouped_and_add_up():
    bundle = {"model": SimpleNamespace(feature_importances_=np.array([.5, .3, .2])), "columns": ["ping", "bedrooms", "lat"]}
    share = showcase.weights(bundle)
    assert share.sum() == pytest.approx(100) and share.index[0] == "坪數與格局" and share.iloc[0] == pytest.approx(80)
    assert showcase.weights({"bands": {}}) is None


def test_words_and_charts_use_the_report(homes, monkeypatch):
    monkeypatch.setattr(showcase, "cleaning", lambda path: {"全部": 9, "重複": 1, "商用": 1, "異常": 1})
    r = showcase.report()
    best = r["測試集"][r["採用模型"]]
    assert f"{best['誤差中位數%']}%" in showcase.top(r, 70) and f"{best['RMSE']:,}" in showcase.scores(r) and "（採用）" in showcase.scores(r) and "蒐集過 9 間" in showcase.data_steps(r)
    assert list(showcase.methods_chart(r).data[0].x)[::-1] == [x["誤差中位數%"] for x in r["測試集"].values()]
    dots = showcase.dots_chart(homes).data
    assert len(dots[0].x) + len(dots[1].x) == 70 and len(showcase.kinds_chart(homes).data) == 5
    monkeypatch.setattr(paths, "FAKE", True)
    assert "591" not in showcase.top(r, 70) + showcase.data_steps(r) and "目前顯示" not in showcase.top(r, 70)


def test_missing_report(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "REPORT_FILE", tmp_path / "no.json")
    assert showcase.report() is None
