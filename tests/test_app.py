import html as html_lib
import os
import re
import sqlite3
import time

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from rentwise import alive, paths, predict, risk_ai, store, transit, ui

BANDS = {"全部": (-.25, -.12, .15, .3)}


CENTERS = {"士林區": (25.095, 121.525), "板橋區": (25.0137, 121.4637), "大安區": (25.03, 121.54)}


def listing(id, **changes):
    row = dict(id=id, city="台北市", district="中正區", kind="獨立套房", title=f"測試套房{id}", url=f"https://rent.591.com.tw/{id}", address="中正區金山南路一段",
               road="金山南路一段", lat=25.03 + id / 10000, lng=121.52, rent=16000, price_per_ping=2000.0, deposit="二個月租金", management_fee=None, water_fee=None,
               electric_fee=None, service_fee="收取服務費", rent_includes="網路", ping=8.0, layout=None, floor="4F", total_floor=4, building_type="公寓", age=None,
               elevator="無", balcony=None, cooking="不可開伙", pets="不可養寵物", min_lease="一年", move_in="可隨時遷入", metro=None, metro_distance_m=None,
               tags=None, equipment="冷氣", equipment_missing="電梯", description="全部住女生，屋內沒有開窗，近市場，生活方便", images='["https://img1.591.com.tw/house/a.jpg"]',
               poster_type="仲介", posted_at="2026-12-20", previous_rent=None, floor_no=4.0, is_rooftop_addition=0, is_basement=0, has_elevator=0, can_cook=0.0,
               can_pet=0.0, has_washer=1, has_balcony=0, has_window=None, female_only=1.0, service_fee_amount=None, bedrooms=None, kind_conflict=None,
               social_housing=None, walk_m=240.0, walk_station="東門", walk_exit="2", listed=1, is_duplicate=0, is_outlier=0, is_commercial=0)
    if changes.get("district") in CENTERS:          # 位置要和行政區對得起來，不然會被當成標錯
        lat, lng = CENTERS[changes["district"]]
        row |= dict(lat=lat + id / 10000, lng=lng)
    return {**row, **changes}


ROWS = [listing(1), listing(2, rent=9000, kind="雅房", district="士林區", can_pet=1.0, female_only=None, walk_m=2000.0),
        listing(3, city="新北市", district="板橋區", rent=30000, title="<img src=x onerror=alert(1)>壞標題", images="[]"),
        listing(4, rent=8000, social_housing="社會住宅"), listing(5, listed=0), listing(6, is_duplicate=1), listing(7, is_outlier=1), listing(8, is_commercial=1),
        listing(9, ping=None)]


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "app.db"
    with sqlite3.connect(path) as conn:
        pd.DataFrame(ROWS).to_sql("listings", conn, index=False)
        pd.DataFrame([(i, 16500.0, 14500, 19000) for i in (1, 2, 3, 4)], columns=["id", "predicted_rent", "rent_low", "rent_high"]).to_sql("predictions", conn, index=False)
    conn.close()
    model = tmp_path / "model.joblib"
    model.touch()
    monkeypatch.setattr(paths, "APP_DB", path)
    monkeypatch.setattr(paths, "MODEL_FILE", model)
    monkeypatch.setattr(paths, "FAVORITES_DB", tmp_path / "favorites.db")
    monkeypatch.setattr(predict, "load_model", lambda *a: {"bands": BANDS, "districts": []})
    monkeypatch.setattr(risk_ai, "CACHE_DB", tmp_path / "ai.db")
    monkeypatch.setattr(risk_ai, "api_key", lambda: None)       # 測試不連外
    monkeypatch.setattr(alive, "ALIVE_DB", tmp_path / "alive.db")
    monkeypatch.setattr(alive, "check", lambda number: (alive.UNSURE, "2026-12-27 01:00:00"))
    return path


def open_app(**query):
    import streamlit as st
    st.cache_resource.clear()
    at = AppTest.from_file(str(paths.ROOT / "app.py"), default_timeout=30)
    for k, v in query.items():
        at.query_params[k] = v
    at.run()
    assert not at.exception, at.exception
    return at


def page(at):
    return "\n".join(x.proto.body for x in at.get("html"))


# ---------- 讀取、篩選 ----------

def test_load_hides_what_should_not_be_shown(db):
    assert sorted(store.load(db)["id"]) == [1, 2, 3, 4, 9]


@pytest.mark.parametrize("filters,expected", [
    ({}, {1, 2, 3, 4, 9}), ({"city": "新北市"}, {3}), ({"districts": ["士林區"]}, {2}), ({"kinds": ["雅房"]}, {2}),
    ({"rent": (0, 10000)}, {2, 4}), ({"rent": (16000, store.RENT_MAX)}, {1, 3, 9}), ({"walk_minutes": 10}, {1, 3, 4, 9}), ({"stations": ["東門"], "city": "新北市"}, {3}),
    ({"min_ping": 5}, {1, 2, 3, 4}), ({"wants": ["可養寵物"]}, {2}), ({"wants": ["有對外窗"]}, set()),
    ({"wants": ["低於預估範圍"]}, {2}), ({"wants": ["近捷運"]}, {1, 3, 4, 9}), ({"avoids": ["高於預估範圍"]}, {1, 2, 4, 9}),
    ({"avoids": ["限女性"]}, {2}), ({"avoids": ["已確認的社會住宅"]}, {1, 2, 3, 9})])
def test_search(db, filters, expected):
    assert set(store.search(store.load(db), **filters)["id"]) == expected


def test_below_market_puts_social_and_unknown_last(db):
    assert list(store.search(store.load(db), sort=store.BELOW)["id"]) == [2, 1, 3, 9, 4]


@pytest.mark.parametrize("sort", store.SORTS)
def test_every_sort_works(db, sort):
    assert len(store.search(store.load(db), sort=sort)) == 5


def test_same_day_listings_with_photos_come_first(db):
    assert list(store.search(store.load(db))["id"]) == [9, 4, 2, 1, 3]


def test_photos_need_a_size():
    assert store.photos({"images": '["https://img1.591.com.tw/house/a.jpg", "javascript:alert(1)"]'}) == ["https://img1.591.com.tw/house/a.jpg!1000x.water2.jpg"]
    assert store.photos({"images": None}) == []


# ---------- 元件 ----------

def test_ruler_marks_position():
    f = dict(rent=16500, predicted_rent=16500, rent_low=14500, rent_high=19000)
    assert '<u style="left:50.0%' in ui.ruler(f, "接近預估租金")
    assert '<u style="left:98.5%' in ui.ruler({**f, "rent": 90000}, "明顯高於預估租金")
    assert "track" not in ui.ruler(f, predict.SOCIAL) and "track" not in ui.ruler({**f, "rent_low": None}, predict.UNKNOWN)


@pytest.mark.parametrize("rent,expected", [
    (12400, ("low", "比預估範圍低約 2,100 元")), (14450, ("low", "比預估範圍低不到 100 元")), (14500, ("ok", "在預估範圍內")), (19000, ("ok", "在預估範圍內")),
    (21600, ("over", "比預估範圍高約 2,600 元"))])
def test_verdict_measures_from_the_edge_of_the_range(rent, expected):
    assert ui.verdict(dict(rent=rent, rent_low=14500, rent_high=19000), "") == expected


def test_verdict_never_judges_social_or_unknown():
    f = dict(rent=1, rent_low=14500, rent_high=19000)
    assert ui.verdict(f, predict.SOCIAL) == ("none", predict.SOCIAL) and ui.verdict({**f, "rent_low": None}, predict.LABELS[0]) == ("none", predict.UNKNOWN)


def test_after_subsidy_rent_is_not_compared(db):
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE listings SET rent = 9000, description = '雙租補後$9000 (實際$16000)' WHERE id = 1")
    conn.close()
    df = store.load(db)
    f = store.record(df[df["id"] == 1].iloc[0])
    assert "扣除補助" in ui.verdict(f, predict.UNKNOWN)[1] and 1 not in set(store.search(df, wants=["低於預估範圍"])["id"])
    html = page(open_app(id="1"))
    assert "開價是扣掉租金補助後的金額" in html and "track" not in html.split("<style>")[0]


def test_subsidy_is_shown_filtered_and_explained(db):
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE listings SET description = '近捷運', tags = '近捷運、租金補貼', city = '台北市', district = '大安區', rent = 15000 WHERE id = 1")
        conn.execute("UPDATE listings SET description = '不可租補', tags = '' WHERE id = 2")
        conn.execute("UPDATE listings SET description = '近捷運', tags = '' WHERE id = 3")
    conn.close()
    df = store.load(db)
    found = set(store.search(df, wants=["可申請租補"])["id"])
    assert 1 in found and not found & {2, 3}
    home = page(open_app())
    assert ">可租補<" in home and ">不可租補<" in home and "未提及租補" not in home
    yes = page(open_app(id="1"))
    assert "刊登註明可申請租補" in yes and "3,600 元" in yes and "11,400 元" in yes and "不看父母" in yes
    no = page(open_app(id="2"))
    assert "租補：刊登註明不接受" in no and "等於每月負擔" not in no and "等於付" not in no


def test_card_puts_subsidy_right_after_the_price(db):
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE listings SET description = '近捷運', tags = '租金補貼', city = '台北市', district = '大安區', rent = 15000 WHERE id = 1")
        conn.execute("UPDATE listings SET description = '近捷運', tags = '' WHERE id = 3")
    conn.close()
    yes = page(open_app(id="1"))
    assert yes.index("元／月") < yes.index("租補：刊登註明可申請") < yes.index("<dt>房型</dt>")
    assert "等於付 <b>11,400 元</b>" in yes
    assert "若符合資格，每月最高可領" in page(open_app(id="3"))


def test_aid_does_not_promise_money_on_special_listings():
    base = {"status": "可申請租補", "most": 3600, "after": None}
    assert "已扣除補助" in ui.subsidy_brief({"after_subsidy": 1}, base)
    assert "3,600" not in ui.subsidy_brief({"social_housing": ui.CONFIRMED}, base)


def test_every_jump_link_has_a_section(db):
    for number in ("1", "2", "3"):
        html = page(open_app(id=number))
        links = re.findall(r'href="#at-(\w+)"', html)
        assert len(links) >= 7 and all(f'id="at-{x}"' in html for x in links)


def test_title_drops_symbols_but_keeps_words():
    assert ui.title_of({"title": "🔥秒殺!!!⭐近捷運 1房㎡", "kind": "雅房"}) == "秒殺! 近捷運 1房㎡"
    assert ui.title_of({"title": "🔥🔥", "kind": "雅房"}) == "雅房"


def test_chip_removes_only_its_own_condition():
    here = {"avoid": ["限女性", "社會住宅"], "kind": ["雅房"]}
    assert ui.without(here, "avoid", "限女性") == ui.link({"avoid": ["社會住宅"], "kind": ["雅房"]})
    assert "<b>" not in ui.chips(here, [("avoid", "x", "<b>")])


@pytest.mark.parametrize("total,shown", [(1, 1), (2, 2), (4, 3), (5, 5), (12, 5)])
def test_gallery_layout_fits_photo_count(total, shown):
    images = str([f"https://img1.591.com.tw/{i}.jpg" for i in range(total)]).replace("'", '"')
    html = ui.gallery({"images": images})
    assert f"gallery n{shown}" in html and html.count("<img") == total and html.count("class=extra") == total - shown


def test_link_keeps_search_conditions():
    here = {"kind": ["雅房", "獨立套房"], "id": ["5"]}
    assert ui.link(here, id=None).count("kind=") == 2 and "id=" not in ui.link(here, id=None)
    assert ui.link(here, id=7).endswith("id=7")


def test_texts_for_unknown_and_far():
    assert ui.walk_text({}) == "無法估算與捷運站的距離" and ui.ping_text(None) == "坪數未提供" and ui.floor_text({}) == "樓層未提供"
    assert ui.walk_text({"walk_station": "台北車站", "walk_m": 10}) == "步行至台北車站約 1 分鐘"
    assert ui.walk_text({"walk_station": "淡水", "walk_m": 8000}) == "距離淡水站 8.0 公里"


# ---------- 整頁 ----------

def test_brand_links_home_with_readable_name():
    assert 'href="?"' in ui.brand() and 'alt="租得懂 RentWise"' in ui.brand()
    assert ui.ICON_FILE.exists()


def test_search_page(db):
    at = open_app()
    html = page(at)
    assert html.count('class="home"') == 5 and "5 間" in html
    assert "社會住宅，承租須符合資格" in html and ">社會住宅</span>" in html
    assert "<img src=x" not in html and "&lt;img src=x" in html      # 房東寫的內容不能變成程式


def test_filter_in_url_and_reset_message(db):
    at = open_app(kind="雅房")
    assert page(at).count('class="home"') == 1 and "kind=%E9%9B%85%E6%88%BF&amp;id=2" in page(at)
    at.segmented_control(key="city").set_value("新北市").run()
    assert not at.exception and "目前沒有符合條件的房源" in page(at)


def test_counts_match_what_a_click_would_find(db):
    df = store.load(db)
    chosen = dict(wants=["近捷運"], kinds=["獨立套房"], rent=(0, 20000))
    left = store.counts(df, chosen)
    size = lambda **more: len(store.search(df, **{**chosen, **more}))
    assert left["wants"]["可養寵物"] == size(wants=["近捷運", "可養寵物"]) and left["wants"]["近捷運"] == size()
    assert left["avoids"]["限女性"] == size(avoids=["限女性"])
    assert left["kinds"].get("雅房", 0) == size(kinds=["雅房"]) and left["cities"].get("新北市", 0) == size(city="新北市")
    assert left["districts"]["中正區"] == size(districts=["中正區"])


def test_rent_bars_ignore_the_rent_filter(db):
    bars, beyond = store.rent_bars(store.load(db), {"rent": (0, 5000)})
    assert sum(bars) == 5 and beyond == 0
    assert bars[3] == 1 and bars[4] == 1 and bars[7] == 2        # 8,000 算在 6,001～8,000，16,000 算在 14,001～16,000
    html = ui.rent_bars(bars, 3, (0, 8000))
    assert html.count("class=on") == 4 and "3 間超過 80,000 元" in html


def test_tallies_mark_empty_options():
    css = ui.tallies({"want": [1234, 0]})
    assert 'nth-of-type(1)::after{content:"1,234"}' in css and "nth-of-type(2):not([data-selected])" in css and "nth-of-type(1):not" not in css


def test_price_shortcut_sets_the_slider(db):
    at = open_app()
    at.button(key="price_12000").click().run()
    assert not at.exception and tuple(at.slider(key="rent").value) == (8000, 12000) and page(at).count('class="home"') == 2
    assert "8,000～12,000 元" in page(at)


def test_more_button_says_how_many_and_changing_city_drops_other_districts(db):
    at = open_app(district="士林區", want="可養寵物")
    assert at.button(key="more_done").label == "看 1 間"
    at.segmented_control(key="city").set_value("新北市").run()
    assert not at.exception and at.button(key="more_done").label == "看 0 間"
    at.pills(key="want").set_value([]).run()
    assert at.pills(key="district").value == [] and page(at).count('class="home"') == 1


@pytest.mark.parametrize("kinds,label", [([], "不限"), (["雅房"], "雅房"), (["雅房", "獨立套房"], "雅房等 2 種")])
def test_kind_button_shows_the_choice(db, kinds, label):
    at = open_app(**({"kind": kinds} if kinds else {}))
    assert [x.proto.popover.label for x in at.get("popover")][1] == label


def test_rent_condition_can_be_removed():
    here = {"rent": ["0", "9000"], "kind": ["雅房"]}
    assert 'href="?kind=%E9%9B%85%E6%88%BF"' in ui.chips(here, [("rent", None, "9,000 元以下")])


def test_hidden_conditions_are_listed_and_removable(db):
    html = page(open_app(avoid="限女性", rent=["0", "20000"]))
    assert "排除限女性" in html and "清除全部條件" in html and html.count('class="home"') == 1
    assert "清除全部條件" not in page(open_app())


@pytest.mark.parametrize("rent,label", [(["0", "20000"], "20,000 元以下"), (["5000", "20000"], "5,000～20,000 元"), (["5000", "80000"], "5,000 元以上"), (["x"], "不限"), ([], "不限")])
def test_rent_button_shows_chosen_range(db, rent, label):
    at = open_app(**({"rent": rent} if rent else {}))
    assert label in [x.proto.popover.label for x in at.get("popover")]


def test_detail_page(db):
    with sqlite3.connect(db) as conn:          # 旁邊要有一間才會列相似房源
        conn.execute("UPDATE listings SET city='台北市', district='中正區', lat=25.0303, lng=121.52 WHERE id=3")
    conn.close()
    at = open_app(id="1", kind="獨立套房")
    html = page(at)
    for text in ("開價和預估租金", "附近的相似房源", "要注意的事", "費用和條件", "看房時可以逐項勾選", "16,000", "2 號出口"):
        assert text in html
    assert 'href="?kind=' in html and len(at.checkbox) > 10


def test_social_housing_shows_conditions(db):
    html = page(open_app(id="4"))
    assert 'class="social"' in html and predict.SOCIAL in html and "預估行情 14,500" not in html


@pytest.mark.parametrize("bad", ["abc", "999", "5", "9" * 30, "-1"])
def test_bad_id_is_friendly(db, bad):
    assert "找不到這間房源" in page(open_app(id=bad))


def test_opening_a_listing_never_calls_ai(db, monkeypatch):
    calls = []
    monkeypatch.setattr(risk_ai, "api_key", lambda: calls.append(1))
    at = open_app(id="1")
    assert calls == []
    at.button(key="ask_1").click().run()
    assert calls == [1] and "尚未設定 Gemini 金鑰" in at.warning[0].value


def test_missing_data_explains_what_to_do(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "APP_DB", tmp_path / "none.db")
    said = open_app().error[0].value
    assert "請稍後再試" in said and "uv run" not in said          # 指令只留給後台


def test_map_asks_for_a_place_first(db):
    app = open_app(view="地圖")
    html = page(app)
    assert not app.exception and "想在哪裡附近找房？" in html and 'class="hero"' not in html and "view=%E5%9C%B0%E5%9C%96&amp;to=" in html


def test_map_lists_homes_near_the_place(db):
    df = store.load(db)
    lat, lng = transit.places()["台大（國立臺灣大學）"]
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE listings SET city = '台北市', district = '大安區', lat = ?, lng = ? WHERE id IN (1, 2)", (lat, lng))
    conn.close()
    html = page(open_app(view="地圖", to="台大（國立臺灣大學）"))
    assert "台大 1.5 公里內，有" in html and "走路約 25 分鐘" in html and 'data-act="compare:1"' in html and "離台大最近的房源" in html and "走路 1 分鐘到台大" in html
    assert "台大 1.5 公里內、15 分鐘內，有" in page(open_app(view="地圖", to="台大（國立臺灣大學）", within="15 分鐘內"))
    assert "台大 3 公里內，有" in page(open_app(view="地圖", to="台大（國立臺灣大學）", near="3.0"))
    nobody = open_app(view="地圖", to="捷運淡水站", near="0.5")
    assert not nobody.exception and "可以加大搜尋半徑" in page(nobody) and nobody.slider(key="near").value == .5
    area = df["district"].iloc[0]
    assert "離捷運站最近的房源" in page(open_app(view="地圖", district=area))


def test_map_card_counts_warnings_and_lists_them_once_picked(db):
    f = store.record(store.load(db).iloc[0])
    cares = ["頂樓加蓋", "電費每度 6 元", "無電梯", "另收公共電費"]
    closed, opened = (ui.spot(f, "", "?", "走路 5 分鐘", cares=cares, opened=x, compared=x) for x in (False, True))
    assert "4 件事要注意" in closed and "頂樓加蓋" not in closed and ">加入比較<" in closed
    assert "頂樓加蓋" in opened and "另有 1 件" in opened and "件事要注意" not in opened and ">已加入比較<" in opened
    assert ui.spot_bar(0, "?") == "" and "再加一間" in ui.spot_bar(1, "?") and "去比較" in ui.spot_bar(2, "?page=saved")


def test_clear_all_keeps_the_map():
    assert 'class="clear" href="?view=%E5%9C%B0%E5%9C%96"' in ui.chips({"view": ["地圖"], "want": ["可申請租補"]}, [])
    assert 'class="clear" href="?"' in ui.chips({"want": ["可申請租補"]}, [])


def test_roommates_can_be_filtered_and_read(db):
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE listings SET description = ? WHERE id = 2", ("A房：上班族女孩\nB房：<b>學生</b>男孩\n水電瓦斯依帳單室友平分",))
    conn.close()
    found = page(open_app(mates="男女合住"))
    assert "符合條件的房源 1 間" in found and "室友：1 女 1 男" in found and "室友男女合住" in found
    detail = page(open_app(id="2"))
    assert "目前室友 1 女 1 男" in detail and "<dt>水電費</dt><dd>水電瓦斯依帳單室友平分" in detail and "<b>學生" not in detail
    assert 'id="at-mates"' not in page(open_app(id="1"))


def test_save_from_detail_then_compare(db):
    from rentwise import favorites
    app = open_app(id="1")
    app.button(key="keep").click().run()
    assert "收藏</span><b>1</b>" in page(app) and app.button(key="keep").label == "已收藏"
    favorites.toggle(3, 28000, "舊標題")
    favorites.toggle(999, 5000, "<b>下架的房</b>")
    html = page(open_app(page="saved"))
    assert "兩間都超出預算，" in html and "超出較少" in html and "2 間房源比較" in html and "最省" in html and "收藏後漲了 2,000 元" in html
    assert "可查看房源（2）" in html and "暫時無法查看（1）" in html and "收藏</span><b>3</b>" in html and "<b>下架的房" not in html and "<img src=x" not in html
    assert 'aria-pressed="true"' in page(open_app()) and "回到收藏" in page(open_app(page="saved", id="1"))


def test_detail_shows_fit_and_adds_to_compare(db):
    from rentwise import favorites
    app = open_app(id="1")
    html = page(app)
    assert '<details class="fit">' in html and "依每月住房總預算 15,000 元計算" in html and "捷運近" in html and "35%" in html and 'id="at-place"' in html
    app.button(key="side_by_side").click().run()
    assert not app.exception and app.button(key="side_by_side").label == "已加入比較" and app.button(key="keep").label == "已收藏" and "再加一間" in page(app)
    favorites.toggle(3)
    assert "比較清單有 2 間" in page(open_app(id="1"))
    app.button(key="side_by_side").click().run()
    assert app.button(key="side_by_side").label == "加入比較" and favorites.saved()[1]["compared"] is False
    mine = page(open_app(id="1", budget="20000", w="0-100-0-0-0"))
    assert "依每月住房總預算 20,000 元計算" in mine and "100%" in mine and "budget=20000" in mine and "w=0-100-0-0-0" in mine
    score = lambda **more: int(re.search(r"適合度 <b>(\d+)</b>", page(open_app(id="1", page="saved", budget="18000", **more)))[1])
    assert score(extra="9000") < score()                          # 從比較頁來，用那邊填的花費一起算
    assert "依每月住房總預算 15,000 元計算" in page(open_app(id="1", budget="abc", w="9-9", page="saved", care="亂寫"))


def test_saved_page_when_empty_or_single(db):
    from rentwise import favorites
    assert "還沒有收藏" in page(open_app(page="saved"))
    favorites.toggle(1, 16000, "一間")
    html = page(open_app(page="saved"))
    assert "選取 2～4 間房源" in html and "最適合你" not in html and "移出比較" not in html


def test_costs_follow_the_inputs(db):
    app = open_app(id="1")
    before = page(app)
    assert "每月花費" in before and "搬進去第一個月" in before and "每月約 16," in before
    app.slider(key="hot").set_value(600).run()
    app.number_input(key="extra").set_value(5000).run()
    assert "通勤、洗衣和其他" in page(app) and "每月約 2" in page(app)
    assert "通勤、洗衣和其他" in page(open_app(id="1", extra="1200"))


def test_advice_ranks_saved_homes_and_only_calls_ai_on_click(db, monkeypatch):
    from rentwise import advise, favorites
    favorites.toggle(1), favorites.toggle(2)
    calls = []

    def fake(prompt, key, **kw):
        calls.append(prompt)
        return advise.AiAdvice(opening="A 比較適合你。", homes=[], need_fields=[], need_unknown=False), "m"
    monkeypatch.setattr(risk_ai, "api_key", lambda: "k")
    monkeypatch.setattr(risk_ai, "call_gemini", fake)
    app = open_app(page="saved", care="省錢優先")
    order = lambda: re.findall(r'class="bout" data-act="compare:(\d)"', page(app))
    assert order() == ["2", "1"] and "，省錢優先" in page(app) and not calls
    app.segmented_control(key="care").set_value("近捷運").run()
    assert order() == ["1", "2"] and not calls
    app.button(key="ask").click().run()
    assert not app.exception and len(calls) == 1 and "比較適合你" in page(app)
    app.run()
    assert len(calls) == 1 and "比較適合你" in page(app)


def test_advice_custom_weights(db):
    from rentwise import favorites
    favorites.toggle(1), favorites.toggle(2)
    app = open_app(page="saved", care="自訂比重", budget="9000", aid="true")
    app.slider(key="w_預算").set_value(0).run()
    assert not app.exception and "0%" in page(app)


def test_one_saved_home_has_no_advice(db):
    from rentwise import favorites
    favorites.toggle(1)
    assert "適合度" not in page(open_app(page="saved"))


# ---------- 市場行情 ----------

@pytest.fixture
def busy(db):
    """行情頁要有夠多房源才畫得出來。"""
    more = [listing(100 + i, rent=10000 + i * 200, ping=5.0 + i % 8, walk_m=100.0 + i * 40, district="中正區" if i % 2 else "大安區", floor_no=1.0 + i % 5, has_elevator=i % 3 == 0) for i in range(60)]
    with sqlite3.connect(db) as conn:
        pd.DataFrame(more).to_sql("listings", conn, index=False, if_exists="append")
        pd.DataFrame({"kind": "全市", "season": [f"{y}Q{q}" for y in (113, 114) for q in range(1, 5)], "rent_index": range(100, 108)}).to_sql("rent_index", conn, index=False)
    conn.close()
    return db


def test_market_page_draws_every_chart(busy):
    app = open_app(page="market")
    html = page(app)
    assert 'href="?page=market" aria-current="page"' in html and "雙北獨立套房的刊登月租" in html
    assert len(app.get("plotly_chart")) == 5
    for text in ("間符合，占", "各行政區的刊登租金", "租金和哪些條件有關？", "坪數和租金的關係不明顯", "各房型的刊登租金", "漲了 7%", "平均每坪租金", "標準差"):
        assert text in html
    assert "哪一段比較便宜？" not in html


def test_market_page_looks_at_one_cause_at_a_time(busy):
    app = open_app(page="market")
    app.segmented_control(key="why").set_value("離捷運多遠").run()
    assert not app.exception and "分鐘內的" in page(app) and "坪數和租金的關係" not in page(app) and len(app.get("plotly_chart")) == 5
    app.segmented_control(key="why").set_value("樓層和電梯").run()
    assert not app.exception and "電梯" in page(app) and len(app.get("plotly_chart")) == 5
    app.segmented_control(key="by").set_value("每坪租金").run()
    assert not app.exception and "元／坪" in page(app) and 'class="boxkey"' not in page(app)


def test_market_page_follows_district_and_budget(busy):
    app = open_app(page="market")
    app.multiselect(key="areas").set_value(["大安區"]).run()
    assert not app.exception and "大安區各路段的刊登租金" in page(app) and "大安區獨立套房" in page(app)
    app.slider(key="can_pay_獨立套房").set_value(40_000).run()
    assert "占 100%" in page(app)
    link = html_lib.unescape(re.search(r'<a href="([^"]*)">查看這些房源', page(app))[1])
    assert "rent=0&rent=40000" in link and ui.link({}, district="大安區")[1:] in link
    app.button(key="all_areas").click().run()
    assert "各行政區的刊登租金" in page(app) and "雙北獨立套房" in page(app)


def test_market_page_keeps_its_filters_in_the_address(busy):
    assert "大安區獨立套房" in page(open_app(page="market", areas="大安區"))
    assert "回到行情" in page(open_app(page="market", areas="大安區", id="1"))


def test_market_page_says_when_there_is_too_little(db):
    app = open_app(page="market", look="雅房")
    assert "這個範圍的資料不足" in page(app) and not app.get("plotly_chart")


# ---------- 每月總支出、通勤、跨頁條件 ----------

def test_monthly_total_shows_when_it_is_used_and_matches_the_detail_page(db):
    df = store.load(db)
    total = f"{df.loc[df['id'] == 1, 'monthly'].iloc[0]:,.0f}"
    line = f"<span>每月</span>總支出約 <b>{total}</b> 元"
    assert line in page(open_app(sort=store.CHEAPEST)) and line not in page(open_app()) and f"每月總支出估計 {total} 元" in page(open_app(id="1"))


def test_total_filter_uses_everything_not_just_the_rent(db):
    df = store.load(db)
    cost = df.loc[df["id"] == 1, "monthly"].iloc[0]
    assert cost > 16000
    assert 1 not in set(store.search(df, total=16000)["id"]) and 1 in set(store.search(df, total=cost)["id"])
    html = page(open_app(total="12000"))
    assert html.count('class="home"') == 2 and "每月總支出 12,000 元以下" in html
    assert "總支出 12,000 元以下" in [x.proto.popover.label for x in open_app(total="12000").get("popover")]


def test_rent_after_subsidy_has_no_total(db):
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE listings SET rent = 9000, description = '雙租補後$9000 (實際$16000)' WHERE id = 1")
    conn.close()
    df = store.load(db)
    assert 1 not in set(store.search(df, total=70000)["id"]) and "總支出需另行確認" in page(open_app(sort=store.CHEAPEST))


def test_choosing_a_school_shows_filters_and_sorts_by_commute(db):
    school = "台大（國立臺灣大學）"
    html = page(open_app(to=school))
    assert "到台大約" in html and "到台大<span>×" in html
    near = open_app(to=school, within="15 分鐘內", sort=store.CLOSEST)
    assert not near.exception and page(near).count('class="home"') < 5
    assert "到台大約" in page(open_app(to=school, id="1")) and "到台大" not in page(open_app(to="亂寫", id="1"))
    assert store.CLOSEST not in open_app().selectbox(key="sort").options and open_app(to=school).selectbox(key="sort").value == store.CLOSEST
    assert open_app(to=school, sort="租金由低到高").selectbox(key="sort").value == "租金由低到高"


def test_walking_limit_means_the_chosen_station(db):
    """選了士林站再選步行 10 分鐘內，不能列出走到別站 10 分鐘的。"""
    places = transit.places()
    with sqlite3.connect(db) as conn:
        for number, station, city, area in ((1, "士林", "台北市", "士林區"), (2, "頂溪", "新北市", "永和區")):
            lat, lng = places[f"捷運{station}站"]
            conn.execute("UPDATE listings SET lat = ?, lng = ?, walk_station = ?, walk_m = 300, city = ?, district = ? WHERE id = ?", (lat, lng, station, city, area, number))
    conn.close()
    df = store.load(db)
    df = df.assign(**transit.commute(df, "捷運士林站"))
    near = set(store.search(df, walk_minutes=10)["id"])
    assert 1 in near and 2 not in near and df.set_index("id").loc[1, "commute_how"] == transit.ON_FOOT
    app = open_app(to="捷運士林站", walk="10 分鐘內")
    assert not app.exception and "步行至士林站 10 分鐘內" in page(app) and app.selectbox(key="walk").value == "10 分鐘內"
    assert {1, 2} <= set(store.search(store.load(db), walk_minutes=10)["id"])


def test_sort_follows_the_place_until_you_choose_one(db):
    app = open_app()
    app.pills(key="school_quick").set_value("台大（國立臺灣大學）").run()
    assert app.selectbox(key="sort").value == store.CLOSEST
    app.pills(key="school_quick").set_value(None).run()
    assert not app.exception and app.selectbox(key="sort").value == store.FULLEST
    app.selectbox(key="sort").set_value("租金由低到高").run()
    app.pills(key="school_quick").set_value("台大（國立臺灣大學）").run()
    assert app.selectbox(key="sort").value == "租金由低到高"


def test_conditions_follow_to_every_page(db):
    query = dict(city="台北市", district="中正區", kind="雅房", total="12000", ping="5 坪以上", want="近捷運", to="台大（國立臺灣大學）", station="東門")
    links = dict(re.findall(r'<a href="([^"]*)"[^>]*><span>(房源搜尋|個人推薦|租屋避雷|租屋行情|我的收藏)', page(open_app(**query))))
    from urllib.parse import parse_qs
    where = {name: parse_qs(href.replace("&amp;", "&").lstrip("?")) for href, name in links.items()}
    for name in ("房源搜尋", "個人推薦", "租屋避雷", "租屋行情", "我的收藏"):
        assert all(where[name][k] == [v] for k, v in query.items()), name
    assert where["租屋行情"]["areas"] == ["中正區"] and where["租屋行情"]["look"] == ["雅房"] and where["租屋行情"]["where"] == ["台北市"]
    assert where["個人推薦"]["budget"] == ["12000"]


def test_school_and_station_are_picked_separately(db):
    app = open_app()
    app.pills(key="school_quick").set_value("台大（國立臺灣大學）").run()
    assert not app.exception and "台大（國立臺灣大學）" in app.query_params["to"] and app.selectbox(key="school").value == "台大（國立臺灣大學）"
    app.segmented_control(key="by").set_value("捷運站").run()
    app.pills(key="line").set_value("板南線").run()
    assert "台大（國立臺灣大學）" in app.query_params["to"]         # 還沒點車站，先不換
    app.pills(key="stop").set_value("捷運府中站").run()
    assert not app.exception and "捷運府中站" in app.query_params["to"] and "到捷運府中站" in page(app)
    again = open_app(to="捷運府中站")
    assert again.pills(key="line").value == "板南線" and again.pills(key="stop").value == "捷運府中站"
    again.pills(key="stop").set_value(None).run()
    assert not again.exception and "to" not in again.query_params


def test_market_opens_on_the_searched_area_and_changes_carry_back(busy):
    app = open_app(page="market", areas="大安區", district="大安區", kind="獨立套房", ping="5 坪以上", rent=["0", "12000"])
    html = page(app)
    assert "大安區獨立套房" in html and "月租上限 12,000 元" in html
    assert "月租上限 9,000 元" not in page(open_app(page="market", areas="大安區", total="9000"))             # 總預算含水電，不能當成月租
    app.multiselect(key="areas").set_value(["中正區"]).run()
    back = re.search(r'<a href="([^"]*)"[^>]*><span>房源搜尋', page(app))[1]
    assert ui.link({}, district="中正區")[1:] in back and "ping=" in back and "areas" not in back


def test_home_points_to_homes_below_the_market(db):
    html = page(open_app())
    low = int(store.load(db)["below_market"].sum())
    assert f"{low} 則開價低於預估範圍" in html and ui.link({}, want="低於預估範圍") in html


def test_card_keeps_only_what_matters_first(db):
    df = store.load(db)
    f = store.record(df[df["id"] == 1].iloc[0])
    html = ui.card(f, predict.LABELS[2], "?id=1")
    assert "在預估範圍內" in html and "4/4 樓" in html and "中正區金山南路一段" in html
    assert "請留意" not in html and "總支出" not in html and "室友" not in html
    assert "租補" not in ui.tags({**f, "subsidy": "未提及租補"}, predict.LABELS[2]) and "可租補" in ui.tags({**f, "subsidy": "可申請租補"}, predict.LABELS[2])


def test_floor_filter_and_most_complete_first(db):
    df = store.load(db)
    assert len(store.search(df, floor="2～5 樓")) == 5 and store.search(df, floor="1 樓").empty
    assert store.search(df.assign(is_rooftop_addition=1), floor="2～5 樓").empty
    assert store.search(df, sort=store.FULLEST)["filled"].is_monotonic_decreasing
    assert "2～5 樓<span>×" in page(open_app(floor="2～5 樓"))


# ---------- 收藏超出預算、失效收藏 ----------

def test_saved_homes_all_over_budget(db):
    from rentwise import favorites
    favorites.toggle(1), favorites.toggle(3)
    html = page(open_app(page="saved", budget="8000"))
    assert "間都遠超出預算" in html and "尋找預算內房源" in html and "total=8000" in html and html.count("不列為優先推薦") == 2
    assert "都超出預算" not in page(open_app(page="saved", budget="40000"))


def test_lost_favourites_can_be_cleared(db):
    from rentwise import favorites
    favorites.toggle(1), favorites.toggle(999, 5000, "下架")
    app = open_app(page="saved")
    app.button(key="clear_lost").click().run()
    assert list(favorites.saved()) == [1] and "我的收藏（1）" in page(app) and "暫時無法查看" not in page(app)


# ---------- 全站推薦 ----------

def test_recommendation_starts_with_a_question_and_ends_with_reasons(busy):
    start = page(open_app(page="match"))
    assert "為什麼推薦" not in start and "社會住宅、開價已扣除補助" not in start
    html = page(open_app(page="match", budget="13000", w="35-25-15-10-15"))
    assert "前 4 名的推薦理由" in html and html.count('class="twho"') == 4 and html.count('class="radar"') == 4 and "w=35-25-15-10-15" in html


def test_recommendation_without_a_match_still_opens(busy):
    assert "為什麼推薦" not in page(open_app(page="match", budget="3000", w="35-25-15-10-15"))
    assert "為什麼推薦" not in page(open_app(page="match", to="亂寫", w="1-2-3"))


def test_recommendation_calls_ai_only_on_click(busy, monkeypatch):
    from rentwise import advise
    calls = []
    monkeypatch.setattr(risk_ai, "api_key", lambda: "k")
    monkeypatch.setattr(risk_ai, "call_gemini", lambda p, k, **kw: (calls.append(p), (advise.AiAdvice(opening="A 空間充足。", homes=[], need_fields=[], need_unknown=False), "m"))[1])
    app = open_app(page="match", budget="13000", w="35-25-15-10-15")
    assert not calls
    app.button(key="ask").click().run()
    assert not app.exception and len(calls) == 1 and "第 1 名空間充足" in page(app)


# ---------- AI 避雷助手 ----------

def test_paste_and_check_without_ai(db):
    app = open_app(page="check")
    app.button(key="check_sample").click().run()
    app.button(key="check_go").click().run()
    html = page(app)
    assert not app.exception and "押金 3 個月" in html and "每月總支出估計 11,280 元" in html and "看房和簽約前可以做的事" in html
    assert "金鑰" in app.warning[0].value                       # 沒有 AI 時說明原因，仍有規則分析


@pytest.mark.parametrize("text,message", [("太短", "至少 15 個字"), ("https://rent.591.com.tw/12345678901234567890", "不會開啟連結")])
def test_paste_needs_real_text(db, text, message):
    app = open_app(page="check")
    app.text_area(key="paste").set_value(text)
    app.button(key="check_go").click().run()
    assert message in app.warning[0].value and "分析結果" not in page(app)


def test_pasted_text_is_escaped_masked_and_kept_out_of_the_address(db, monkeypatch):
    sent = []

    def fake(prompt, key, **kw):
        sent.append(prompt)
        quote = "巷口到半夜都<b>很熱鬧</b>"
        return risk_ai.AiResult(summary="晚上可能較吵。", positives=[], findings=[dict(category="居住環境", title="夜間可能吵鬧", level="可能存在", severity="中", quote=quote, note=""),
                                                                       dict(category="居住環境", title="編造的", level="明確提及", severity="高", quote="原文沒有這句話", note="")], tips=[]), "m"
    monkeypatch.setattr(risk_ai, "api_key", lambda: "k")
    monkeypatch.setattr(risk_ai, "analyze", lambda *a, _real=risk_ai.analyze, **kw: _real(*a, **{**kw, "call": fake}))
    app = open_app(page="check")
    app.text_area(key="paste").set_value("套房出租，巷口到半夜都<b>很熱鬧</b>，請洽 0912-345-678 陳小姐")
    app.button(key="check_go").click().run()
    html = page(app)
    assert not app.exception and "夜間可能吵鬧" in html and "AI 判讀" in html and "編造的" not in html and "<b>很熱鬧" not in html
    assert "0912" not in sent[0] and "paste" not in app.query_params


def test_detail_never_says_missing_when_the_owner_wrote_it():
    f = dict(kind="雅房", rent=7000, title="雅房", description="禁寵物\n廁所四戶共用\n台水台電住戶均攤", service_fee="收取服務費", pets="不可養寵物", can_pet=0, deposit="二個月租金")
    report = ui.risk.analyze(f["description"], f["title"], f)
    html = ui.facts(f, report)
    assert "<dt>水電費</dt><dd>台水台電住戶均攤<small>取自刊登描述" in html and "需收取，金額未註明" in html
    asked = html[html.index("建議詢問"):]
    assert "管理費" in asked and "水費" not in asked and "電費" not in asked and "未提供" not in html
    left = ui.findings(report, ui.repeated(report, f))
    assert "寵物" not in left and "服務費" not in left and "共用" in left       # 同一件事只講一次
    assert "寵物" in ui.findings(report)                                           # 貼上描述的頁面沒有表格，照樣全列


def test_every_detail_heading_matches_its_button(db):
    html = page(open_app(id="2"))
    for key, name in re.findall(r'href="#at-(\w+)">([^<]+)</a>', html):
        assert f'id="at-{key}">{name}</h2>' in html


def test_gender_limit_comes_from_the_field_too():
    df = pd.DataFrame({"female_only": [1.0, None, None, None], "extra": [None, '{"性別": "此房屋限女生租住"}', '{"性別": "此房屋限男生租住"}', '{"性別": "此房屋男女皆可租住"}']})
    assert list(store.only_for(df)) == ["限女性", "限女性", "限男性", None]
    assert "<dt>性別</dt><dd>限男性</dd>" in ui.facts({"only_for": "限男性"}) and "性別" not in ui.facts({"deposit": "x"})


# ---------- 當場確認有沒有下架 ----------

def captions(app):
    return " ".join(x.value for x in app.caption)


def test_detail_page_says_when_the_home_is_still_there_or_unknown(db, monkeypatch):
    assert "目前無法確認" in captions(open_app(id="1"))
    monkeypatch.setattr(alive, "check", lambda number: (alive.HERE, "2026-12-27 01:05:00"))
    app = open_app(id="1")
    assert "01:05 確認，591 仍有這則刊登" in captions(app) and "這間已經下架了" not in page(app) and app.get("link_button")


def test_gone_home_is_marked_and_leaves_every_list(db, monkeypatch):
    def check(number):
        with alive.connect() as conn:
            conn.execute("INSERT OR REPLACE INTO checks VALUES (?,?,?)", (number, alive.GONE, "2026-12-27 01:05:00"))
        conn.close()
        return alive.GONE, "2026-12-27 01:05:00"
    monkeypatch.setattr(alive, "check", check)
    assert "id=1&" in page(open_app()) or 'id=1"' in page(open_app())
    app = open_app(id="1")
    assert "這間已經下架了" in page(app) and not app.get("link_button") and app.button(key="source_gone").disabled
    assert 'id=1"' not in page(open_app()) and "符合條件的房源 4 間" in page(open_app())
    assert "這間已經下架了" in page(open_app(id="1"))          # 直接打開網址仍看得到說明


def test_public_version_never_asks(db, monkeypatch):
    monkeypatch.setattr(paths, "DEMO", True)
    monkeypatch.setattr(alive, "check", lambda number: pytest.fail("公開版不應該連 591"))
    assert alive.gone() == {}


def test_prepared_listings_are_reused_until_the_new_ones_are_ready(db, monkeypatch):
    first, calls, load = store.ready(db), [], store.load
    monkeypatch.setattr(store, "load", lambda path: calls.append(1) or load(path))
    pd.testing.assert_frame_equal(store.ready(db), first)
    before = store.version(db)
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE listings SET listed=0 WHERE id=1")
    conn.close()
    now = time.time()
    os.utime(store.prepared(db), (now - 100, now - 100)), os.utime(db, (now - 50, now - 50))          # 資料剛換，整理還沒做完
    assert store.version(db) != db.stat().st_mtime_ns and 1 in set(store.ready(db)["id"]) and not calls
    assert 1 not in set(store.ready(db, fresh=True)["id"]) and len(calls) == 1 and store.version(db) != before
    old = now - store.WAIT - 100
    os.utime(store.prepared(db), (old - 50, old - 50)), os.utime(db, (old, old))                       # 等太久了，自己整理
    assert store.version(db) == db.stat().st_mtime_ns and len(store.ready(db)) == len(first) - 1 and len(calls) == 2
    store.prepared(db).write_bytes(b"broken")
    assert len(store.ready(db)) == len(first) - 1 and len(calls) == 3


def test_wrongly_placed_home_shows_no_walk_and_is_not_recommended(db):
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE listings SET city='新北市', district='板橋區' WHERE id=1")          # 座標仍在中正區
    conn.close()
    f = store.record(store.load(db).set_index("id", drop=False).loc[1])
    assert f["misplaced"] and f["walk_m"] is None and f["lat"] is None and not f["near_metro"]
    html = page(open_app(id="1"))
    assert "地圖位置可能標錯" in html and "東門" not in html


# ---------- 地圖範圍內的間數、行情提醒、更新時間 ----------

def test_map_counts_only_what_is_inside_the_circle(db):
    lat, lng = transit.places()["台大（國立臺灣大學）"]
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE listings SET district = '大安區', lat = ?, lng = ?, has_washer = 1 WHERE id IN (1, 9)", (lat, lng))
        conn.execute("UPDATE listings SET has_washer = 1")
    conn.close()
    washer = list(store.WANTS).index("有洗衣機") + 1
    shown = lambda app: re.search(rf'st-key-want button:nth-of-type\({washer}\)::after{{content:"(\d+)"', page(app))[1]
    inside, everywhere = open_app(view="地圖", to="台大（國立臺灣大學）", near="0.5"), open_app(to="台大（國立臺灣大學）", near="0.5")
    assert "有 2 間" in page(inside) and shown(inside) == "2" and inside.button(key="more_done").label == "看 2 間"
    assert shown(everywhere) == "5"                         # 清單不受地圖半徑影響
    inside.slider(key="near").set_value(5.0).run()
    total = re.search(r"5 公里內，有 (\d+) 間", page(inside))[1]
    assert int(total) > 2 and shown(inside) == total        # 拉半徑，間數跟著變


@pytest.mark.parametrize("near", ["abc", "nan", "999", "-3"])
def test_odd_radius_in_the_address_is_harmless(db, near):
    assert not open_app(view="地圖", to="台大（國立臺灣大學）", near=near).exception


def test_only_a_very_low_price_gets_the_strong_warning(db):
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE listings SET rent = 14300 WHERE id = 1")        # 低一點點；2 號 9,000 元是明顯偏低
    conn.close()
    app = open_app(want="低於預估範圍")
    html = page(app)
    assert html.count('class="home"') == 2 and html.count('class="toolow"') == 1 and "開價明顯偏低" in html
    assert any("以下房源的開價低於預估範圍" in x.value for x in app.caption) and not any("明顯" in x.value for x in app.caption)


def test_update_time_comes_from_the_site_not_the_file(db):
    with sqlite3.connect(db) as conn:
        conn.execute("ALTER TABLE listings ADD COLUMN last_seen_at TEXT")
        conn.execute("UPDATE listings SET last_seen_at = '2026-01-02 03:04:05'")
    conn.close()
    html = page(open_app())
    assert "更新於 2026/01/02 03:04" in html and "資料更新於 01/02 03:04" in html and 'class="old"' in html


def test_stale_note_appears_after_a_day(monkeypatch):
    from datetime import datetime
    now = datetime(2026, 12, 27, 12)
    assert ui.stale("2026/12/26 12:30", now) == "" and "已經 2 天沒有更新" in ui.stale("2026/12/25 11:00", now)
    monkeypatch.setattr(paths, "FAKE", True)
    assert ui.stale("2026/01/01 00:00", now) == "" and "更新" not in ui.count(3, "", "2026/01/01 00:00")


# ---------- 關鍵字、最近看過、關於、分享 ----------

def test_words_narrow_the_list_and_every_count(db):
    everything = page(open_app())
    app = open_app(q="測試")
    html = page(app)
    total = int(re.search(r"符合條件的房源 (\d+) 間", html)[1])
    assert total == 4 and "符合條件的房源 5 間" in everything and "「測試」" in html and "q=" not in re.search(r'href="([^"]*)" aria-label="移除「「測試」」條件"', html)[1]
    assert "符合條件的房源 1 間" in page(open_app(q="金山南路 測試套房9"))                 # 空格分開的每個詞都要有
    none = page(open_app(q="<b>沒有這條路</b>"))
    assert "目前沒有符合條件的房源" in none and "<b>沒有這條路" not in none
    app.text_input(key="q").set_value("測試套房2").run()
    assert not app.exception and "符合條件的房源 1 間" in page(app)


def test_words_accept_both_ways_of_writing_taiwan_and_suggest_the_school(db):
    app = open_app(q="臺大")
    assert "改用通勤時間找" in page(app) and "符合條件的房源 0 間" in page(app)
    assert "改用通勤時間找" not in page(open_app(q="金山南路"))


def test_share_button_and_fold(db):
    assert "data-copy" not in page(open_app()) and "複製搜尋連結" in page(open_app(kind="雅房"))
    assert "data-fold" in page(open_app(view="地圖", to="台大（國立臺灣大學）")) and "data-fold" not in page(open_app(view="地圖"))


def test_detail_shows_totals_dates_and_questions(db):
    html = page(open_app(id="1", days="5"))
    assert "每月總支出約" in html and "入住前要準備約" in html and "12/20 刊登" in html and "預估範圍" in html and "預估租金" in html
    assert "可以申請租金補貼嗎？" in html and "電費怎麼算" in html and 'data-copy="您好' in html and "你的每月住房總預算" not in html
    assert "比你的每月住房總預算 9,000 元多" in page(open_app(id="1", budget="9000"))
    bad = page(open_app(id="3"))
    assert "<img src=x" not in bad and "onerror=alert(1)>" not in bad


def test_about_page_is_honest_about_ai_and_data(db, monkeypatch):
    html = page(open_app(page="about"))
    assert all(f'id="at-{x}"' in html for x in ("project", "data", "limit", "privacy", "report")) and "這台電腦" in html and "Google Gemini" in html
    assert "?page=about#at-privacy" in page(open_app())
    monkeypatch.setattr(paths, "DEMO", True)
    public = ui.about("今天", 10, ai=False)
    assert "你的瀏覽器" in public and "沒有開放 AI 功能" in public and "Streamlit" in public
    monkeypatch.setattr(paths, "FAKE", True)
    assert "591" not in ui.about("今天", 10, ai=False)


def test_saved_page_keeps_what_was_saved(db):
    from rentwise import favorites
    favorites.toggle(1, 15000, "x"), favorites.toggle(999, 5000, "下架的")
    app = open_app(page="saved")
    html = page(app)
    assert "收藏後漲了 1,000 元" in html and "收藏時 5,000 元" in html and re.search(r"\d+/\d+ 收藏</span>", html) and app.get("download_button")


def test_recommendations_say_what_to_give_up():
    from rentwise import quiz
    score = {"預算": 90, "近捷運": 10, "空間": 20, "設備": 80, "安心": 90}
    assert quiz.misses({"subsidy": None, "monthly_silent": "管理費"}, score, "台大") == ["通勤較久", "空間較小", "刊登未提及租補", "未列出管理費"]
    from rentwise import subsidy
    assert quiz.misses({"subsidy": subsidy.YES}, dict.fromkeys(score, 90), "") == []


def test_model_page_is_reachable_and_hides_fake_homes(db, monkeypatch):
    from rentwise import showcase
    monkeypatch.setattr(showcase, "cleaning", lambda path: {"全部": 9, "重複": 1, "商用": 1, "異常": 1})
    assert "?page=model" in page(open_app(page="about")) and "?page=model" in page(open_app())
    app = open_app(page="model")
    html = page(app)
    assert "我們怎麼估租金" in html and "Dijkstra" in html and "一定要附原文" in html and len(app.get("plotly_chart")) == 5       # 測試用的模型沒有特徵比重
    monkeypatch.setattr(paths, "FAKE", True)
    app = open_app(page="model")
    assert len(app.get("plotly_chart")) == 1 and "591" not in page(app)


# ---------- 驗收後補的跨功能檢查 ----------

def over(html):
    """適合度旁邊寫的超出比例，沒有超出是 0。"""
    m = re.search(r"超出預算 (\d+)%", html)
    return int(m[1]) if m else 0


def paid(html):
    return int(re.search(r"每月總支出約</span><b>([\d,]+)", html)[1].replace(",", ""))


@pytest.mark.parametrize("entry", [{}, {"page": "match"}, {"page": "saved"}])
def test_fit_uses_the_same_costs_as_the_price_card(db, entry):
    """整層住家分租後，每月總支出和超出預算的比例要一起變，從哪個入口進來都一樣。"""
    seen = []
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE listings SET kind = '整層住家', rent = 39800, ping = 30, female_only = NULL WHERE id = 1")
    conn.close()
    for people in ("1", "2", "3"):
        html = page(open_app(id="1", budget="15000", share=people, extra="500", **entry))
        assert over(html) == max(0, round((paid(html) - 15000) / 150)), (people, paid(html))
        assert "已套用你調整的費用設定" in html
        seen.append(over(html))
    assert seen[0] > 100 > seen[1] > 0 == seen[2]


def test_fit_follows_the_inputs_right_away(db):
    app = open_app(id="1", budget="17000")
    assert over(page(app)) == 0 and "已套用你調整的費用設定" not in page(app)
    app.number_input(key="extra").set_value(9000).run()
    assert over(page(app)) > 40
    app.number_input(key="extra").set_value(0).run()
    app.number_input(key="days").set_value(5).run()
    app.number_input(key="fare").set_value(500).run()          # 通勤費也要算進去
    assert over(page(app)) > 40


def test_market_link_finds_exactly_the_same_homes(busy):
    """行情不算社會住宅和開價已扣補助的，連到搜尋後間數要相同。"""
    from rentwise import market
    assert set(market.LEFT_OUT) <= set(store.AVOIDS)
    more = [listing(200, rent=12000, social_housing="社會住宅"), listing(201, rent=12000, description="雙租補後$12000 (實際$16000)")]
    with sqlite3.connect(busy) as conn:
        pd.DataFrame(more).to_sql("listings", conn, index=False, if_exists="append")
    conn.close()
    assert store.load(busy).set_index("id").loc[201, "after_subsidy"]
    html = page(open_app(page="market"))
    said = int(re.search(r"元，有 ([\d,]+) 間符合", html)[1])
    from urllib.parse import parse_qs
    query = parse_qs(html_lib.unescape(re.search(r'<a href="\?([^"]*)">查看這些房源', html)[1]))
    found = page(open_app(**query))
    assert f"符合條件的房源 {said} 間" in found and "排除開價已扣補助" in found and "排除已確認的社會住宅" in found
    app = open_app(page="market", look="整層住家")
    assert not app.exception


def test_research_status_does_not_wait_for_591(db, monkeypatch):
    from rentwise import study
    order = []
    line = study.line
    monkeypatch.setattr(study, "line", lambda: (order.append("line"), line()))
    monkeypatch.setattr(alive, "check", lambda number: (order.append("591"), (alive.UNSURE, "2026-12-27 01:00:00"))[1])
    app = open_app(id="1")
    assert order == ["line", "591"] and "目前未參加研究" in page(app) and "目前無法確認" in captions(app)


def test_recommendations_follow_the_cost_settings(busy, monkeypatch):
    """改過合租人數等設定後，推薦、詳細頁和理由用同一套數字；沒改過就不重算。"""
    from rentwise import quiz
    with sqlite3.connect(busy) as conn:
        conn.execute("UPDATE listings SET kind = '整層住家', rent = 36000, ping = 36, female_only = NULL WHERE id = 100")
        conn.execute("INSERT INTO predictions VALUES (100, 36000, 30000, 42000)")
    conn.close()
    shown, times, real = [], [], store.with_costs
    monkeypatch.setattr(quiz, "show", lambda data, done: shown.append(data))
    monkeypatch.setattr(store, "with_costs", lambda *a: (times.append(1), real(*a))[1])
    open_app(page="match", w="35-25-15-10-15", budget="15000")
    assert not times and shown[-1]["own"] == "" and 100 not in [x["id"] for x in shown[-1]["homes"]] and not shown[-1]["homes"][0]["spend"]
    ask = dict(budget="15000", w="35-25-15-10-15", share="3", extra="500")
    open_app(page="match", **ask)
    data = shown[-1]
    home = next(x for x in data["homes"] if x["id"] == 100)
    assert times and "3 人合租" in data["own"] and "share=" not in data["usual"] and "budget=15000" in data["usual"] and "share=3" in data["query"]
    html = page(open_app(page="match", id="100", **ask))
    total = (2 * sum(a * b for a, b in zip(home["scores"], (35, 25, 15, 10, 15))) + 100) // 200
    assert f"適合度 <b>{total}</b>" in html and home["spend"] == f"每人每月總支出約 {paid(html):,} 元"


def test_fare_without_commuting_is_not_a_change(db):
    assert "已套用你調整的費用設定" not in page(open_app(id="1", fare="90")) and "已套用你調整的費用設定" in page(open_app(id="1", fare="90", days="5"))


def test_saved_cards_use_the_same_costs_as_the_fit(busy):
    """收藏頁卡片上的總支出，要和旁邊適合度用的費用設定相同。"""
    from rentwise import favorites
    with sqlite3.connect(busy) as conn:
        conn.execute("UPDATE listings SET kind = '整層住家', rent = 36000, ping = 36 WHERE id = 100")
    conn.close()
    favorites.toggle(100), favorites.toggle(101)
    cards = lambda **more: page(open_app(page="saved", **more))
    paid_by = lambda **more: paid(page(open_app(id="100", **more)))
    assert f'<span>每月</span>總支出約 <b>{paid_by():,}</b>' in cards() and "每人<span>每月</span>" not in cards()
    shared = dict(share="3", extra="500")
    assert f'每人<span>每月</span>總支出約 <b>{paid_by(**shared):,}</b>' in cards(**shared)


def test_total_filter_follows_the_cost_settings(busy, monkeypatch):
    """搜尋的每月總支出跟著費用設定，和詳細頁同一個數字；月租篩選不受影響；推薦共用同一份計算。"""
    from rentwise import quiz
    with sqlite3.connect(busy) as conn:
        conn.execute("UPDATE listings SET kind = '整層住家', rent = 36000, ping = 36 WHERE id = 100")
    conn.close()
    times, real = [], store.with_costs
    monkeypatch.setattr(store, "with_costs", lambda *a: (times.append(1), real(*a))[1])
    monkeypatch.setattr(quiz, "show", lambda data, done: None)
    ask = dict(share="3", extra="500")
    card = lambda html: 'id=100"' in html
    assert not card(page(open_app(total="15000", n="96"))) and not times
    html = page(open_app(total="15000", n="96", **ask))
    cost = paid(page(open_app(id="100", **ask)))
    assert card(html) and f"每人<span>每月</span>總支出約 <b>{cost:,}</b>" in html and cost <= 15000
    assert "整層住家 3 人合租（顯示每人金額）" in html and "每人每月用電平常 100 度" in html and "其他費用每月 500 元" in html
    assert not card(page(open_app(rent=["0", "15000"], n="96", **ask)))          # 月租篩選看刊登的金額
    plain = page(open_app(total="15000"))
    assert "每月總支出計算方式：1 人；每月用電平常 100 度" in plain and "改用一般用量" not in plain
    usual = re.search(r'<a href="([^"]*)">改用一般用量', html)[1]
    assert "share" not in usual and "extra" not in usual and "total=15000" in usual
    times.clear()
    open_app(total="15000", **ask)
    monkeypatch.setattr("streamlit.cache_resource.clear", lambda: None)          # 接著開的頁面留著快取
    open_app(page="match", w="35-25-15-10-15", budget="15000", **ask)
    open_app(page="fix", total="15000", kind="整層住家", **ask)
    assert len(times) == 1                                  # 推薦和找房健檢用搜尋算好的那一份


def test_health_check_counts_with_the_same_costs(busy):
    """找房健檢的間數和搜尋頁同一個基準，還原時不會改掉費用設定。"""
    from rentwise import relax
    with sqlite3.connect(busy) as conn:
        conn.execute("UPDATE listings SET kind = '整層住家', rent = 36000, ping = 36 WHERE id = 100")
    conn.close()
    ask = dict(total="13000", kind="整層住家", share="3")
    found = page(open_app(**ask))
    assert "符合條件的房源 1 間" in found and "符合條件的房源 1 間" not in page(open_app(**{**ask, "share": "1"}))
    for name in ("fix", "plans"):
        html = page(open_app(page=name, **ask))
        assert "整層住家 3 人合租" in html and "share=3" in html
    assert relax.pack({"total": ["9000"], "share": ["3"]}) == "total=9000" and relax.before({"was": ["total=9000&share=3"]}) == {"total": ["9000"]}
    assert "share=3" in ui.link(ui.stay({"share": ["3"], "total": ["9000"]})) and "total" not in ui.stay({"share": ["3"], "total": ["9000"]})


@pytest.mark.parametrize("status, said, other", [("社會住宅", "社會住宅，承租須符合資格", "可能是社會住宅，"), ("可能是社會住宅", "可能是社會住宅，請先確認承租資格", "社會住宅，承租須符合資格"), (None, None, "社會住宅，")])
def test_social_housing_is_said_the_same_way_everywhere(busy, monkeypatch, status, said, other):
    """確認的不推薦；可能的保留並標示；一般的不提。每一頁說法相同。"""
    from rentwise import favorites, quiz
    shown = []
    monkeypatch.setattr(quiz, "show", lambda data, done: shown.append(data))
    with sqlite3.connect(busy) as conn:
        conn.execute("UPDATE listings SET social_housing = NULL")
        conn.execute("UPDATE listings SET social_housing = ?, rent = 9000 WHERE id = 100", (status,))
    conn.close()
    favorites.toggle(100), favorites.toggle(101)
    open_app(page="match", w="100-0-0-0-0", budget="15000")
    mine = [x for x in shown[-1]["homes"] if x["id"] == 100]
    assert bool(mine) == (status != "社會住宅") and (not mine or (said or "無") in mine[0]["miss"] or said is None)
    clean = lambda html: html.replace("可能是社會住宅的會保留並標示", "")
    for html in (page(open_app(n="96")), page(open_app(id="100")), page(open_app(page="saved"))):
        assert (said is None or said in html) and other not in clean(html)


def test_compare_uses_the_weights_from_the_recommendations(busy):
    """在個人推薦拉過比重，比較頁和詳細頁的適合度都要一樣；想看別的重點仍可以改。"""
    from rentwise import favorites
    favorites.toggle(100), favorites.toggle(101)
    fit = lambda html: re.search(r"適合度 <b>(\d+)</b>", html)[1]
    ask = dict(budget="18000", w="80-5-5-5-5", share="2", extra="300")
    saved = page(open_app(page="saved", **ask))
    one = lambda **more: fit(page(open_app(id="100", **{**ask, **more})))
    card = lambda html: re.search(r'id=100".*?適合度 <b>(\d+)</b>', html[html.index("可查看房源"):], re.S)[1]
    assert "比重和個人推薦相同" in saved and card(saved) == one(page="match") == one() == one(page="saved")
    even = page(open_app(page="saved", care="均衡考量", **ask))
    assert "比重和個人推薦相同" not in even and card(even) == one(page="saved", care="均衡考量") != card(saved)
    mine = {"w_預算": "0", "w_近捷運": "10", "w_空間": "0", "w_設備": "0", "w_安心": "0", "care": "自訂比重"}
    assert card(page(open_app(page="saved", **ask, **mine))) == one(page="saved", **mine)
    assert "和個人推薦相同" not in page(open_app(page="saved", budget="18000", w="35-25-15-10-15"))


# ---------- 篩選面板、比較列、摘要、標籤顏色 ----------

def test_filter_panel_and_quick_row_stay_in_step(db):
    app = open_app(want="可開伙")
    assert app.button_group(key="want_life").value == ["可開伙"]
    app.button_group(key="want_money").set_value(["低於預估範圍"]).run()
    assert not app.exception and app.button_group(key="want").value == ["低於預估範圍", "可開伙"]
    app.button_group(key="want").set_value(["可養寵物"]).run()
    assert app.button_group(key="want_life").value == ["可養寵物"] and app.button_group(key="want_money").value == []
    app.selectbox(key="ping").set_value("8 坪以上").run()
    app.button(key="more_clear").click().run()
    assert not app.exception and app.button_group(key="want").value == [] and app.selectbox(key="ping").value == "不限"


def test_every_condition_has_a_place_in_the_panel():
    import ast
    tree = ast.parse((paths.ROOT / "app.py").read_text(encoding="utf-8"))
    groups = next(ast.literal_eval(x.value) for x in tree.body if isinstance(x, ast.Assign) and getattr(x.targets[0], "id", "") == "GROUPS")
    assert sorted(x for names in groups.values() for x in names) == sorted(store.WANTS)


def test_compare_tray_follows_the_list(db):
    from rentwise import favorites
    assert 'class="tray"' not in page(open_app())
    favorites.toggle(1)
    assert "已選 1／4 間" in page(open_app()) and "再加一間就能比較" in page(open_app())
    favorites.toggle(2)
    html = page(open_app())
    assert "已選 2／4 間" in html and "去比較" in html and html.count('class="picked"') == 2


def test_danger_is_shown_on_the_card(db):
    f = store.record(store.load(db).query("id == 1").iloc[0]) | {"rent": 9000, "rent_low": 14500, "rent_high": 19000}
    assert ui.danger(f) == "" and "付款" in ui.danger(f | {"description": "看房前請先匯款訂金2000元"})
    assert '<span class=danger>' in ui.card(f, predict.LABELS[1], "?", danger="要求看房前付款") and "danger" not in ui.card(f, predict.LABELS[1], "?")


def test_digest_puts_the_decision_first(db):
    from rentwise import costs
    f = store.record(store.load(db).query("id == 1").iloc[0])
    month = costs.monthly(f)
    total = round(month["average"], -1)
    over = ui.digest(f, predict.LABELS[2], month, total - 500, [])
    assert "比總預算多 500 元" in over and over.count("<li") == 4 and "在總預算內" in ui.digest(f, predict.LABELS[2], month, total, [])
    assert "預算" not in ui.digest(f, predict.LABELS[2], month, None, [])
    risky = ui.digest(f, predict.LABELS[2], month, None, ["要求看房前付款", "<b>頂樓加蓋"], True)
    assert 'class="danger"' in risky and "另有 1 件事要注意" in risky
    html = page(open_app(id="1"))
    assert html.index("這間房源的重點") < html.index('id="at-price"') < html.index('id="at-place"') < html.index('id="at-cost"') < html.index('id="at-risk"')


def test_own_budget_is_told_on_cards_and_the_bill(db):
    assert "比你的每月住房總預算多" not in page(open_app()) + page(open_app(id="1"))          # 沒設定過就不提醒
    assert "比你的每月住房總預算多" in page(open_app(budget="8000")) and "比你的每月住房總預算多" in page(open_app(id="1", budget="8000"))
