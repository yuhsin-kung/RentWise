"""功能測試：假資料從爬蟲格式一路走到清洗、訓練與預測；不連網、不碰真實資料。"""

import json
import sqlite3
from contextlib import closing
import zipfile

import numpy as np
import pandas as pd
import pytest

from rentwise import clean, crawl_591, predict, train


@pytest.fixture
def project(tmp_path, monkeypatch):
    crawl, app, moi = tmp_path / "crawl.db", tmp_path / "data" / "app.db", tmp_path / "moi"
    moi.mkdir()
    monkeypatch.setattr(clean, "APP_DB", app)
    monkeypatch.setattr(train, "APP_DB", app)
    monkeypatch.setattr(train, "MODEL_DIR", tmp_path)
    monkeypatch.setattr(train, "MODEL_FILE", tmp_path / "m.joblib")
    monkeypatch.setattr(train, "REPORT_FILE", tmp_path / "r.json")

    rng = np.random.default_rng(0)
    db = crawl_591.open_db(crawl)
    for i in range(160):
        ping = round(float(rng.uniform(4, 14)), 1)
        row = dict(id=i, status="done", district=["士林區", "北投區"][i % 2], road="測試路", kind="獨立套房", title="限女雅房" if i == 7 else f"房{i}",
                   rent=round(5000 + 1200 * ping + rng.normal(0, 400)), ping=ping, floor="3F", total_floor=5,
                   building_type="公寓", elevator="無", cooking="可開伙", pets="可議 (須詢問)", deposit="二個月租金",
                   lat=25.05 + i / 1000, lng=121.5, equipment="冷氣、1陽台", description=f"描述{i}", images="[]",
                   posted_at="2026-12-01")
        db.execute(f"INSERT INTO listings ({','.join(row)}) VALUES ({','.join('?' * len(row))})", list(row.values()))
    db.execute("INSERT INTO listings (id, status) VALUES (999, 'pending')")
    db.commit()
    db.close()

    base = {"鄉鎮市區": "士林區", "土地位置建物門牌": "臺北市士林區文林路１號", "租賃年月日": "1140512", "租賃層次": "三層",
            "總樓層數": "5", "建物型態": "公寓(5樓含以下無電梯)", "建築完成年月": "0800101", "建物總面積平方公尺": "33.06",
            "有無附傢俱": "有", "總額元": "20000", "車位總額元": "2000", "備註": "", "編號": "A",
            "出租型態": "獨立套房", "有無電梯": "無", "租賃住宅服務": ""}
    rows = [base, base, {**base, "編號": "B", "備註": "親友間交易"}, {**base, "編號": "C", "出租型態": ""},
            {**base, "編號": "D", "租賃住宅服務": "社會住宅代管"}]
    text = pd.DataFrame([dict.fromkeys(base, "english header"), *rows]).to_csv(index=False)
    with zipfile.ZipFile(moi / "115S3.zip", "w") as z:
        for prefix in "af":
            z.writestr(f"{prefix}_lvr_land_c.csv", text)
    monkeypatch.setattr(clean, "add_walk", lambda df, add=clean.add_walk: add(df, tmp_path / "none.npz"))
    monkeypatch.setattr(clean, "load_crawl", lambda load=clean.load_crawl: load(crawl))
    monkeypatch.setattr(clean, "load_events", lambda load=clean.load_events: load(crawl))
    monkeypatch.setattr(clean, "load_moi", lambda load=clean.load_moi: load(moi))
    return tmp_path, app


def test_crawl_to_prediction(project):
    folder, app = project
    clean.main()
    with closing(sqlite3.connect(app)) as db, db:
        listings, moi = pd.read_sql("SELECT * FROM listings", db), pd.read_sql("SELECT * FROM moi_rentals", db)
        assert {"events", "pulse"} <= {x[0] for x in db.execute("SELECT name FROM sqlite_master")}
    assert len(listings) == 160                       # 待抓取的不會混進來
    assert listings["can_pet"].isna().all()           # 可議 = 未知
    assert listings["electric_per_kwh"].isna().all()  # 沒寫 ≠ 0
    assert listings["walk_m"].isna().all()            # 沒有路網檔 = 未知
    assert listings["kind_conflict"].notna().sum() == 1
    assert "social_housing" in listings
    assert len(moi) == 1                              # 重複、親友、未分類、社會住宅都排除
    assert moi.loc[0, ["rent", "ping", "road", "floor_no", "rental_service"]].tolist() == [18000, 10.0, "文林路", 3, "未標示"]

    train.main()
    report = json.loads((folder / "r.json").read_text(encoding="utf-8"))
    assert report["測試集"][report["採用模型"]]["誤差中位數%"] < 10
    bundle = predict.load_model(folder / "m.joblib")
    small, large = predict.predict_rent(bundle, listings.assign(ping=[5.0, 13.0] * 80))[:2]
    assert small < large
    with closing(sqlite3.connect(app)) as db, db:
        assert db.execute("SELECT COUNT(*) FROM predictions WHERE rent_low < predicted_rent AND predicted_rent < rent_high").fetchone()[0] == 159
        assert db.execute("SELECT COUNT(*) FROM predictions").fetchone()[0] == 159   # 房型矛盾的不給預估


class FakeClient:
    """代替 591：第一次列表頁有兩間，其中一間已下架。"""

    def get(self, url, params=None):
        if params:
            return ("<p>找到 2 間</p>" + "".join(
                f'<div class="item" data-id="{i}"><a class="link" title="房{i}"></a>深坑區 雅房</div>' for i in (1, 2))
                if params["kind"] == 4 else "<p>找到 0 間</p>")
        return None if url.endswith("/2") else (
            '<h1>房1</h1><div class="house-price"><strong>6,000</strong></div><div class="pattern"><span>5坪</span></div>')


def test_crawler_resumes_without_refetching(tmp_path):
    db = crawl_591.open_db(tmp_path / "c.db")
    crawl_591.scan_lists(db, FakeClient(), ["深坑區"])
    crawl_591.crawl_details(db, FakeClient(), None, ["深坑區"])
    assert dict(db.execute("SELECT id, status FROM listings").fetchall()) == {1: "done", 2: "gone"}

    class NoNetwork:
        def get(self, *a, **k):
            raise AssertionError("已完成的不應重抓")
    crawl_591.scan_lists(db, NoNetwork(), ["深坑區"])
    crawl_591.crawl_details(db, NoNetwork(), None, ["深坑區"])
    db.close()
