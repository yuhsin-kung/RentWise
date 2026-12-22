import re
import sqlite3

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from rentwise import paths, predict, risk_ai, store, ui

BANDS = {"全部": (-.25, -.12, .15, .3)}


def listing(id, **changes):
    row = dict(id=id, city="台北市", district="中正區", kind="獨立套房", title=f"測試套房{id}", url=f"https://rent.591.com.tw/{id}", address="中正區金山南路一段",
               road="金山南路一段", lat=25.03 + id / 10000, lng=121.52, rent=16000, price_per_ping=2000.0, deposit="二個月租金", management_fee=None, water_fee=None,
               electric_fee=None, service_fee="收取服務費", rent_includes="網路", ping=8.0, layout=None, floor="4F", total_floor=4, building_type="公寓", age=None,
               elevator="無", balcony=None, cooking="不可開伙", pets="不可養寵物", min_lease="一年", move_in="可隨時遷入", metro=None, metro_distance_m=None,
               tags=None, equipment="冷氣", equipment_missing="電梯", description="全部住女生，屋內沒有開窗，近市場，生活方便", images='["https://img1.591.com.tw/house/a.jpg"]',
               poster_type="仲介", posted_at="2026-12-20", previous_rent=None, floor_no=4.0, is_rooftop_addition=0, is_basement=0, has_elevator=0, can_cook=0.0,
               can_pet=0.0, has_washer=1, has_balcony=0, has_window=None, female_only=1.0, service_fee_amount=None, bedrooms=None, kind_conflict=None,
               social_housing=None, walk_m=240.0, walk_station="東門", walk_exit="2", listed=1, is_duplicate=0, is_outlier=0, is_commercial=0)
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
    ({"wants": ["低於行情"]}, {2}), ({"wants": ["近捷運"]}, {1, 3, 4, 9}), ({"avoids": ["高於行情"]}, {1, 2, 4, 9}),
    ({"avoids": ["限女性"]}, {2}), ({"avoids": ["社會住宅"]}, {1, 2, 3, 9})])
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
    assert '<u style="left:50.0%' in ui.ruler(f, "接近預估行情")
    assert '<u style="left:98.5%' in ui.ruler({**f, "rent": 90000}, "明顯高於預估行情")
    assert "track" not in ui.ruler(f, predict.SOCIAL) and "track" not in ui.ruler({**f, "rent_low": None}, predict.UNKNOWN)


@pytest.mark.parametrize("rent,expected", [
    (12400, ("low", "比行情低約 2,100 元")), (14450, ("low", "比行情低不到 100 元")), (14500, ("ok", "在行情範圍內")), (19000, ("ok", "在行情範圍內")),
    (21600, ("over", "比行情高約 2,600 元"))])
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
    assert "扣除補助" in ui.verdict(f, predict.UNKNOWN)[1] and 1 not in set(store.search(df, wants=["低於行情"])["id"])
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
    assert "可申請租補" in home and "刊登內容註明不可申請租補" in home and "未提及租補" in home
    yes = page(open_app(id="1"))
    assert "這間可以申請租補嗎？" in yes and "3,600 元" in yes and "11,400 元" in yes and "不看父母" in yes
    no = page(open_app(id="2"))
    assert "租補：不能申請" in no and "等於每月負擔" not in no and "等於付" not in no


def test_card_puts_subsidy_right_after_the_price(db):
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE listings SET description = '近捷運', tags = '租金補貼', city = '台北市', district = '大安區', rent = 15000 WHERE id = 1")
        conn.execute("UPDATE listings SET description = '近捷運', tags = '' WHERE id = 3")
    conn.close()
    yes = page(open_app(id="1"))
    assert yes.index("元／月") < yes.index("租補：可以申請") < yes.index("<dt>房型</dt>")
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
    assert html.count('class="row"') == 5 and "5 間" in html
    assert "社會住宅，承租須符合資格" in html and predict.SOCIAL in html
    assert "<img src=x" not in html and "&lt;img src=x" in html      # 房東寫的內容不能變成程式


def test_filter_in_url_and_reset_message(db):
    at = open_app(kind="雅房")
    assert page(at).count('class="row"') == 1 and "kind=%E9%9B%85%E6%88%BF&amp;id=2" in page(at)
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
    assert not at.exception and tuple(at.slider(key="rent").value) == (8000, 12000) and page(at).count('class="row"') == 2
    assert "8,000～12,000 元" in page(at)


def test_more_button_says_how_many_and_changing_city_drops_other_districts(db):
    at = open_app(district="士林區", want="可養寵物")
    assert at.button(key="more_done").label == "看 1 間"
    at.segmented_control(key="city").set_value("新北市").run()
    assert not at.exception and at.button(key="more_done").label == "看 0 間"
    at.pills(key="want").set_value([]).run()
    assert at.pills(key="district").value == [] and page(at).count('class="row"') == 1


@pytest.mark.parametrize("kinds,label", [([], "不限"), (["雅房"], "雅房"), (["雅房", "獨立套房"], "雅房等 2 種")])
def test_kind_button_shows_the_choice(db, kinds, label):
    at = open_app(**({"kind": kinds} if kinds else {}))
    assert [x.proto.popover.label for x in at.get("popover")][1] == label


def test_rent_condition_can_be_removed():
    here = {"rent": ["0", "9000"], "kind": ["雅房"]}
    assert 'href="?kind=%E9%9B%85%E6%88%BF"' in ui.chips(here, [("rent", None, "9,000 元以下")])


def test_hidden_conditions_are_listed_and_removable(db):
    html = page(open_app(avoid="限女性", rent=["0", "20000"]))
    assert "排除限女性" in html and "清除全部條件" in html and html.count('class="row"') == 1
    assert "清除全部條件" not in page(open_app())


@pytest.mark.parametrize("rent,label", [(["0", "20000"], "20,000 元以下"), (["5000", "20000"], "5,000～20,000 元"), (["5000", "80000"], "5,000 元以上"), (["x"], "不限"), ([], "不限")])
def test_rent_button_shows_chosen_range(db, rent, label):
    at = open_app(**({"rent": rent} if rent else {}))
    assert label in [x.proto.popover.label for x in at.get("popover")]


def test_detail_page(db):
    at = open_app(id="1", kind="獨立套房")
    html = page(at)
    for text in ("這間的開價符合行情嗎？", "附近的相似房源", "看房前有哪些事要留意？", "費用和條件", "看房時可以逐項核對", "16,000", "2 號出口"):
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
    assert "rentwise.update" in open_app().error[0].value


def test_map_page_shows_one_kind_at_a_time(db):
    app = open_app(view="地圖")
    html = page(app)
    assert not app.exception and "class=\"hero\"" not in html and "各區獨立套房行情" in html and "間獨立套房符合" in html
    only = page(open_app(view="地圖", kind="雅房"))
    assert "各區雅房行情" in only and "href=\"?view=" in only


def test_clear_all_keeps_the_map():
    assert 'class="clear" href="?view=%E5%9C%B0%E5%9C%96"' in ui.chips({"view": ["地圖"], "want": ["可申請租補"]}, [])
    assert 'class="clear" href="?"' in ui.chips({"want": ["可申請租補"]}, [])


def test_roommates_can_be_filtered_and_read(db):
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE listings SET description = ? WHERE id = 2", ("A房：上班族女孩\nB房：<b>學生</b>男孩\n水電瓦斯依帳單室友平分",))
    conn.close()
    found = page(open_app(mates="男女合住"))
    assert "1 間符合" in found and "室友：1 女 1 男" in found and "室友男女合住" in found
    detail = page(open_app(id="2"))
    assert "目前室友 1 女 1 男" in detail and "水電費分攤方式" in detail and "<b>學生" not in detail
    assert "室友與合住資訊" not in page(open_app(id="1"))


def test_save_from_detail_then_compare(db):
    from rentwise import favorites
    app = open_app(id="1")
    app.button(key="keep").click().run()
    assert "收藏<b>1</b>" in page(app) and app.button(key="keep").label == "已收藏，點選即可取消"
    favorites.toggle(3, 28000, "舊標題")
    favorites.toggle(999, 5000, "<b>下架的房</b>")
    html = page(open_app(page="saved"))
    assert "並排比較 2 間房源" in html and "最低" in html and "收藏後漲了 2,000 元" in html
    assert "我的收藏（3）" in html and "可查看房源（2）" in html and "暫時無法查看（1）" in html and "收藏<b>3</b>" in html and "<b>下架的房" not in html and "<img src=x" not in html
    assert 'aria-pressed="true"' in page(open_app()) and "回到收藏" in page(open_app(page="saved", id="1"))


def test_saved_page_when_empty_or_single(db):
    from rentwise import favorites
    assert "還沒有收藏" in page(open_app(page="saved"))
    favorites.toggle(1, 16000, "一間")
    html = page(open_app(page="saved"))
    assert "選取 2～4 間房源" in html and "並排比較 1 間" not in html and "移出比較" not in html


def test_costs_follow_the_inputs(db):
    app = open_app(id="1")
    before = page(app)
    assert "每月大概要花多少錢？" in before and "入住首月" in before and "每月約 16," in before
    app.slider(key="hot").set_value(600).run()
    app.number_input(key="extra").set_value(5000).run()
    assert "交通及其他費用" in page(app) and "每月約 2" in page(app)
    assert "交通及其他費用" in page(open_app(id="1", extra="1200"))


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
    assert "為收藏的房源評分並排序" in page(app) and page(app).index("測試套房2") < page(app).index("測試套房1") and not calls
    app.segmented_control(key="care").set_value("近捷運").run()
    assert page(app).index("測試套房1") < page(app).index("測試套房2") and not calls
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
    assert "算分數、排順序" not in page(open_app(page="saved"))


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
    assert 'href="?page=market" aria-current="page"' in html and "雙北租屋行情" in html
    assert len(app.get("plotly_chart")) == 6
    for text in ("預算內有哪些選擇？", "哪一區的租金較低？", "不同樓層、有無電梯，租金差多少？", "四種房型有什麼差異？", "上升 7%"):
        assert text in html
    assert "哪個路段的租金較低？" not in html


def test_market_page_follows_district_and_budget(busy):
    app = open_app(page="market")
    app.multiselect(key="areas").set_value(["大安區"]).run()
    assert not app.exception and "哪個路段的租金較低？" in page(app) and "大安區的獨立套房" in page(app)
    assert "district=" in page(app)
    app.slider(key="can_pay_獨立套房").set_value(40_000).run()
    assert "占 100%" in page(app)


def test_market_page_keeps_its_filters_in_the_address(busy):
    assert "大安區的獨立套房" in page(open_app(page="market", areas="大安區"))
    assert "回到行情" in page(open_app(page="market", areas="大安區", id="1"))


def test_market_page_says_when_there_is_too_little(db):
    app = open_app(page="market", look="雅房")
    assert "樣本較少，暫時無法估算行情" in page(app) and not app.get("plotly_chart")


# ---------- 每月總支出、通勤、跨頁條件 ----------

def test_monthly_total_is_on_the_card_and_matches_the_detail_page(db):
    df = store.load(db)
    total = f"{df.loc[df['id'] == 1, 'monthly'].iloc[0]:,.0f}"
    assert f"<span>每月</span>總支出約 <b>{total}</b> 元" in page(open_app()) and f"每月約 {total} 元" in page(open_app(id="1"))


def test_total_filter_uses_everything_not_just_the_rent(db):
    df = store.load(db)
    cost = df.loc[df["id"] == 1, "monthly"].iloc[0]
    assert cost > 16000
    assert 1 not in set(store.search(df, total=16000)["id"]) and 1 in set(store.search(df, total=cost)["id"])
    html = page(open_app(total="12000"))
    assert html.count('class="row"') == 2 and "每月總支出 12,000 元以下" in html
    assert "總支出 12,000 元以下" in [x.proto.popover.label for x in open_app(total="12000").get("popover")]


def test_rent_after_subsidy_has_no_total(db):
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE listings SET rent = 9000, description = '雙租補後$9000 (實際$16000)' WHERE id = 1")
    conn.close()
    df = store.load(db)
    assert 1 not in set(store.search(df, total=70000)["id"]) and "總支出需另行確認" in page(open_app())


def test_choosing_a_school_shows_filters_and_sorts_by_commute(db):
    school = "台大（國立臺灣大學）"
    html = page(open_app(to=school))
    assert "到台大約" in html and "到台大<span>×" in html
    near = open_app(to=school, within="15 分鐘內", sort=store.CLOSEST)
    assert not near.exception and page(near).count('class="row"') < 5
    assert "到台大約" in page(open_app(to=school, id="1")) and "到台大" not in page(open_app(to="亂寫", id="1"))
    assert store.CLOSEST not in open_app().selectbox(key="sort").options


def test_conditions_follow_to_every_page(db):
    query = dict(city="台北市", district="中正區", kind="雅房", total="12000", ping="5 坪以上", want="近捷運", to="台大（國立臺灣大學）", station="東門")
    links = dict(re.findall(r'<a href="([^"]*)"(?: aria-current="page")?>(找房|幫你選|AI 避雷|行情|收藏)', page(open_app(**query))))
    from urllib.parse import parse_qs
    where = {name: parse_qs(href.replace("&amp;", "&").lstrip("?")) for href, name in links.items()}
    for name in ("找房", "幫你選", "AI 避雷", "行情", "收藏"):
        assert all(where[name][k] == [v] for k, v in query.items()), name
    assert where["行情"]["areas"] == ["中正區"] and where["行情"]["look"] == ["雅房"] and where["行情"]["where"] == ["台北市"]
    assert where["幫你選"]["budget"] == ["12000"]


def test_market_opens_on_the_searched_area_and_changes_carry_back(busy):
    app = open_app(page="market", areas="大安區", district="大安區", kind="獨立套房", ping="5 坪以上", rent=["0", "12000"])
    html = page(app)
    assert "大安區的獨立套房" in html and "12,000 元以內" in html
    app.multiselect(key="areas").set_value(["中正區"]).run()
    back = re.search(r'<a href="([^"]*)">找房', page(app))[1]
    assert ui.link({}, district="中正區")[1:] in back and "ping=" in back and "areas" not in back


def test_home_introduces_the_four_features(db):
    html = page(open_app())
    for text in ("租金行情", "AI 避雷", "成本試算", "智慧推薦", "算清楚每個月的實際支出"):
        assert text in html


# ---------- 收藏超出預算、失效收藏 ----------

def test_saved_homes_all_over_budget(db):
    from rentwise import favorites
    favorites.toggle(1), favorites.toggle(3)
    html = page(open_app(page="saved", budget="8000"))
    assert "目前收藏的房源皆超出你的每月預算" in html and "total=8000" in html and html.count("不列為優先推薦") == 2
    assert "皆超出" not in page(open_app(page="saved", budget="40000"))


def test_lost_favourites_can_be_cleared(db):
    from rentwise import favorites
    favorites.toggle(1), favorites.toggle(999, 5000, "下架")
    app = open_app(page="saved")
    app.button(key="clear_lost").click().run()
    assert list(favorites.saved()) == [1] and "我的收藏（1）" in page(app) and "暫時無法查看" not in page(app)


# ---------- 全站推薦 ----------

def test_recommendation_needs_no_favourites_and_respects_the_budget(busy):
    app = open_app(page="match", budget="13000")
    html = page(app)
    assert "最適合你的 8 間" in html and html.count("收藏這間") == 8 and '<p class="level' not in html
    assert "社會住宅，承租須符合資格" not in html.split("<style>")[0]


def test_recommendation_explains_when_nothing_fits(busy):
    html = page(open_app(page="match", budget="3000"))
    assert "目前沒有每月 3,000 元以內的合適房源" in html and "每月總支出最低約" in html


def test_recommendation_calls_ai_only_on_click(busy, monkeypatch):
    from rentwise import advise
    calls = []
    monkeypatch.setattr(risk_ai, "api_key", lambda: "k")
    monkeypatch.setattr(risk_ai, "call_gemini", lambda p, k, **kw: (calls.append(p), (advise.AiAdvice(opening="A 空間充足。", homes=[], need_fields=[], need_unknown=False), "m"))[1])
    app = open_app(page="match", budget="13000")
    assert not calls
    app.button(key="ask").click().run()
    assert not app.exception and len(calls) == 1 and "第 1 名空間充足" in page(app)


# ---------- AI 避雷助手 ----------

def test_paste_and_check_without_ai(db):
    app = open_app(page="check")
    app.button(key="check_sample").click().run()
    app.button(key="check_go").click().run()
    html = page(app)
    assert not app.exception and "押金 3 個月" in html and "每月約 11,280 元" in html and "看房和簽約前可以做的事" in html
    assert "金鑰" in app.warning[0].value                       # 沒有 AI 時說明原因，仍有規則分析


@pytest.mark.parametrize("text,message", [("太短", "至少 15 個字"), ("https://rent.591.com.tw/12345678901234567890", "只有連結")])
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
