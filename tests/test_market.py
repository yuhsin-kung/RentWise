import re
import sqlite3
from base64 import b64decode

import numpy as np
import pandas as pd
import pytest

from rentwise import costs, market, ui


def homes(n=60, **changes):
    row = dict(kind="獨立套房", city="台北市", district="中正區", rent=15000, ping=8.0, walk_m=240.0, social_housing=None, after_subsidy=False, title="套房",
               can_subsidy=0, can_cook=0, can_pet=0, has_elevator=1)
    return pd.DataFrame([{**row, "id": i, **{k: v(i) if callable(v) else v for k, v in changes.items()}} for i in range(n)])


def test_fair_leaves_out_social_housing_and_subsidised_prices():
    df = homes(4, social_housing=lambda i: "社會住宅" if i == 0 else None, after_subsidy=lambda i: i == 1, district=lambda i: "士林區" if i == 3 else "中正區")
    assert market.fair(df)["id"].tolist() == [2, 3]
    assert market.fair(df, "獨立套房", "台北市", ["士林區"])["id"].tolist() == [3]
    assert market.fair(df, "雅房").empty


def test_summary_and_affordable():
    rent = pd.Series([10000, 12000, 15000, 20000, 90000])
    assert market.summary(rent) == {"total": 5, "low": 12000, "middle": 15000, "high": 20000}
    assert market.affordable(rent, 15000) == .6


@pytest.mark.parametrize("kind,step", [("獨立套房", 1000), ("整層住家", 5000)])
def test_bins_count_everything_once_and_match_the_budget(kind, step):
    rent = pd.Series(np.random.default_rng(1).integers(5, 60, 500) * 1000)
    rows = market.bins(rent, kind)
    assert sum(n for *_, n in rows) == 500
    assert all(b is None or b - a == step for a, b, _ in rows) and all(b for _, b, _ in rows[:-1])
    # 圖上深色的長條加起來，要等於文字寫的「預算內幾間」
    assert sum(n for _, b, n in rows if b and b <= 15000) == (rent <= 15000).sum()


def test_bins_with_one_price():
    assert sum(n for *_, n in market.bins(pd.Series([15000] * 30), "雅房")) == 30


def test_districts_are_sorted_and_small_ones_dropped():
    df = pd.concat([homes(6, district="大安區", rent=20000), homes(6, district="板橋區", city="新北市", rent=12000), homes(4, district="八里區", rent=5000)])
    out = market.districts_table(df)
    assert out["total"].tolist() == [6, 6]          # 間數不能跟著四捨五入
    assert out["district"].tolist() == ["板橋區", "大安區"] and out["middle"].tolist() == [12000, 20000]
    assert market.districts_table(df, per_ping=True)["middle"].tolist() == [1500, 2500]


def test_walk_compares_inside_the_same_district():
    """遠的都在便宜的區時，要說出不是距離造成的。"""
    df = pd.concat([homes(20, district="大安區", rent=20000, walk_m=100.0), homes(5, district="板橋區", rent=10000, walk_m=100.0),
                    homes(20, district="板橋區", rent=10000, walk_m=2000.0)])
    table = market.walk_table(df)
    assert table["name"].tolist() == ["5 分鐘內", "15 分鐘以上"] and table["total"].tolist() == [25, 20]
    assert "低 50%" in market.walk_words(table) and "差異就不明顯" in market.walk_words(table)


def test_walk_words_other_cases():
    table = lambda *rows: pd.DataFrame(rows, columns=["name", "middle", "total", "same"])
    assert "樣本較少" in market.walk_words(table(("5 分鐘內", 1, 9, 1.0)))
    assert "租金未低於" in market.walk_words(table(("5 分鐘內", 100, 9, 1.0), ("15 分鐘以上", 110, 9, 1.0)))
    assert "僅低約 10%" in market.walk_words(table(("5 分鐘內", 100, 9, 1.0), ("15 分鐘以上", 74, 9, .9)))
    assert "與整體結果相近" in market.walk_words(table(("5 分鐘內", 100, 9, 1.0), ("15 分鐘以上", 90, 9, .91)))
    assert market.walk_words(table(("5 分鐘內", 100, 9, 1.0), ("15 分鐘以上", 90, 9, .9))).endswith("低 10%。")


def test_walk_puts_each_home_in_one_band():
    df = homes(60, walk_m=lambda i: i * 40.0)
    assert market.walk_table(df)["total"].sum() == 60


def test_size_trend():
    df = homes(100, ping=lambda i: 5 + i % 10, rent=lambda i: 5000 + 1000 * (5 + i % 10))
    _, trend = market.size_trend(df)
    assert trend["slope"] == pytest.approx(1000) and trend["r"] == pytest.approx(1)
    assert market.size_words(trend) == "坪數每增加 1 坪，月租金平均高出約 1,000 元。"
    assert market.size_trend(homes(10))[1] is None and "樣本較少" in market.size_words(None)
    assert "關聯較弱" in market.size_words({"slope": 1, "base": 1, "r": .1})


def test_kinds_table_and_html():
    df = pd.concat([homes(6, can_subsidy=lambda i: int(i < 3)), homes(6, kind="雅房", rent=8000), homes(2, kind="分租套房")])
    rows = market.kinds_table(df)
    assert [r["kind"] for r in rows] == ["雅房", "獨立套房"] and rows[1]["subsidy"] == .5
    html = ui.kinds(rows, "雅房")
    assert html.count("class=on") == 1 and "50%" in html


def test_rent_index(tmp_path):
    path = tmp_path / "a.db"
    with sqlite3.connect(path) as db:
        assert market.rent_index(path).empty
        db.execute("CREATE TABLE rent_index (kind, season, rent_index)")
        db.executemany("INSERT INTO rent_index VALUES (?,?,?)", [("全市", "108Q1", 90.0), ("全市", "107Q4", 88.0), ("大樓", "107Q4", 1.0)])
    db.close()
    out = market.rent_index(path)
    assert out["season"].tolist() == ["107Q4", "108Q1"] and market.season_name("107Q4") == "107 年第 4 季"
    assert list(market.index_chart(out).data[1].text) == ["88", "90"]


def test_charts_match_the_numbers():
    df = homes(200, rent=lambda i: 8000 + i * 100, ping=lambda i: 5 + i % 9, walk_m=lambda i: i * 10.0, district=lambda i: "大安區" if i % 2 else "士林區")
    fig = market.rent_chart(df["rent"], "獨立套房", 15000)
    assert sum(fig.data[0].y) == 200
    assert sum(n for n, c in zip(fig.data[0].y, fig.data[0].marker.color) if c == market.MAIN) == (df["rent"] <= 15000).sum()
    table = market.districts_table(df)
    area = market.district_chart(table, ["大安區"])
    assert list(area.data[1].marker.color).count(market.MAIN) == 1
    assert list(market.walk_chart(market.walk_table(df)).data[0].x) == market.walk_table(df)["middle"].tolist()[::-1]
    here, trend = market.size_trend(df)
    size = market.size_chart(here, trend, str)
    assert len(size.data) == 2 and len(size.data[0].x) == len(here)


def test_share_bar_adds_up():
    f = dict(id=1, kind="獨立套房", rent=10000, title="好房", description="", management_monthly=500)
    month = costs.monthly(f, extra=600)
    html = ui.share_bar(month["lines"])
    assert "租金 10,000 元" in html and "管理費 500 元" in html and html.count("<i ") == 4
    assert "width:50.0%" in ui.share_bar(month["lines"], month["average"] * 2)
    assert ui.share_key([month]).count("<span>") == 4 and ui.share_bar([]) == ""
    both = ui.cost_compare([f, {**f, "title": "<b>"}], [month, costs.monthly({**f, "management_monthly": 0})])
    assert both.count("<li>") == 2 and "&lt;b&gt;" in both


def test_roads():
    assert [market.road_of(x) for x in ("安居街34巷", "北新路二段", "忠孝東路五段790巷", "市民大道四段", "中正南路99號", None, "某某里")] == ["安居街", "北新路二段", "忠孝東路五段", "市民大道四段", "中正南路", None, None]
    df = homes(12, road=lambda i: "松江路12巷" if i < 6 else "農安街", rent=lambda i: 20000 if i < 6 else 9000)
    assert market.roads_table(df)["district"].tolist() == ["農安街", "松江路"]
    two = pd.concat([df, homes(6, district="大安區", road="安居街")])
    assert "大安區 安居街" in market.roads_table(two)["district"].tolist()
    assert market.roads_table(homes(6, road=None)).empty and market.roads_table(homes(3, road="松江路")).empty


def test_floors_separate_lifts_and_rooftops():
    df = pd.concat([homes(30, floor_no=4.0, is_rooftop_addition=0, has_elevator=1, rent=20000), homes(30, floor_no=4.0, is_rooftop_addition=0, has_elevator=0, rent=16000),
                    homes(20, floor_no=5.0, is_rooftop_addition=1, has_elevator=0, rent=12000), homes(3, floor_no=2.0, is_rooftop_addition=0)])
    table = market.floor_table(df)
    assert table[["name", "lift", "middle", "total"]].values.tolist() == [["4 樓", 1, 20000, 30], ["4 樓", 0, 16000, 30], ["頂樓加蓋", 0, 12000, 20]]
    assert market.floor_words(df) == "在同一行政區內，有電梯房源的租金約高出 25%。頂樓加蓋的租金比一般無電梯房源低約 25%。"
    assert "樣本較少" in market.floor_words(df.head(10))
    assert [t.name for t in market.floor_chart(table).data] == ["有電梯", "無電梯"]


def test_radar_uses_the_scores():
    x = {"home": {"id": 1, "title": "<b>"}, "scores": {"甲": 100, "乙": 0, "丙": 50}}
    html = ui.radars([x, x], ["甲", "乙", "丙"])
    assert html.count("<figure>") == 2 and "甲 100 分、乙 0 分、丙 50 分" in html and "<b>" not in html
    drawn = b64decode(re.search(r"base64,([^\"]+)", html)[1]).decode()
    assert "150.0,40.0 150.0,106.0" in drawn          # 滿分在最外圈，0 分在中心
