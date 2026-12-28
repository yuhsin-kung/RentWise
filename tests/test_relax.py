"""找房健檢：放寬條件的計算、網址和畫面。"""

import re
from html import unescape
from itertools import product
from urllib.parse import parse_qs

import pandas as pd
import pytest

from rentwise import paths, relax, store, ui
from tests.test_app import db, listing, open_app, page  # noqa: F401

LOCK, KEEP, FREE = relax.LOCK, relax.KEEP, relax.FREE
ASK = {"rent": ["0", "12000"], "kind": ["獨立套房"], "district": ["大安區"], "ping": ["10 坪以上"], "walk": ["5 分鐘內"], "want": ["有電梯", "有陽台"]}
LIFT = {"has_elevator": 1, "elevator": "有"}


def home(n, **changes):
    return listing(n, **{"district": "大安區", "rent": 11000, "ping": 10.0, "walk_m": 200.0, "road": f"第{n}路", **changes})


# 1～6：大安區小套房，沒電梯；11～16：信義區小套房，有電梯；21～32：新北，10 坪，沒電梯，有陽台；40：太貴
HOMES = ([home(n, ping=5.5) for n in range(1, 7)] + [home(n, ping=5.5, district="信義區", lat=25.033, lng=121.567, **LIFT) for n in range(11, 17)]
         + [home(n, district="板橋區", city="新北市", has_balcony=1) for n in range(21, 33)] + [home(40, rent=20000, has_balcony=1, **LIFT)])


@pytest.fixture
def homes(db):          # noqa: F811
    import sqlite3
    with sqlite3.connect(db) as conn:
        pd.DataFrame(HOMES).to_sql("listings", conn, index=False, if_exists="replace")
        conn.execute("DELETE FROM predictions")
    conn.close()
    return store.load(db)


def solve(df, params, marks=None):
    found = relax.conditions(df, params)
    marks = marks or relax.importance(found)
    plans, now = relax.plans(df, found, marks)
    return found, marks, {x.kind: x for x in plans}, now


# ---------- 算改法 ----------

def test_rent_and_kind_are_locked_at_first(homes):
    found = relax.conditions(homes, ASK)
    assert dict(zip([c.key for c in found], relax.importance(found))) == {"rent": LOCK, "kind": LOCK, "place": FREE, "ping": FREE, "walk": FREE, "want:有電梯": FREE, "want:有陽台": FREE}
    assert relax.importance(found, "0011222") == [0, 0, 1, 1, 2, 2, 2]
    assert relax.importance(found, "9") == relax.importance(found, "3333333") == relax.importance(found)


def test_three_plans_are_really_different(homes):
    found, marks, plans, now = solve(homes, ASK, [LOCK, LOCK, FREE, FREE, FREE, KEEP, FREE])
    assert now == 0 and list(plans) == ["least", "fit", "most"]
    assert set(plans["least"].homes["id"]) == {1, 2, 3, 4, 5, 6} and relax.headline(plans["least"], found, marks) == "留在大安區"
    assert set(plans["fit"].homes["id"]) == {11, 12, 13, 14, 15, 16} and relax.headline(plans["fit"], found, marks) == "保留電梯"
    assert len(plans["most"].homes) == 12 and relax.headline(plans["most"], found, marks) == "擴大搜尋地區，共調整 2 項"


@pytest.mark.parametrize("marks", [[a, 2, b, 0, 0, c, 0] for a, b, c in product((0, 1, 2), repeat=3)])
def test_locked_conditions_never_change(homes, marks):
    found, _, plans, now = solve(homes, ASK, marks)
    for x in plans.values():
        assert not any(i for i, m in zip(x.combo, marks) if m == LOCK) and len(x.homes) > now
    sets = [frozenset(x.homes["id"]) for x in plans.values()]
    assert len(set(sets)) == len(sets)


def test_no_fit_plan_without_anything_to_keep(homes):
    assert "fit" not in solve(homes, ASK)[2]


def test_same_result_is_shown_once(homes):
    _, _, plans, _ = solve(homes, ASK, [LOCK, LOCK, KEEP, FREE, FREE, FREE, FREE])
    assert "fit" not in plans and plans["least"].also == "fit"


def test_applying_a_plan_gives_the_same_homes(homes):
    found, _, plans, _ = solve(homes, {**ASK, "view": ["地圖"], "pick": ["2200010"]}, [LOCK, LOCK, FREE, FREE, FREE, KEEP, FREE])
    for x in plans.values():
        params = relax.applied({**ASK, "view": ["地圖"], "pick": ["2200010"]}, found, x.combo)
        assert set(store.search(homes, **relax.read(params))["id"]) == set(x.homes["id"])
        assert params["rent"] == ["0", "12000"] and not {"view", "pick"} & set(params)


def test_too_many_combinations_still_answers(homes, monkeypatch):
    monkeypatch.setattr(relax, "LIMIT", 3)
    _, _, plans, now = solve(homes, ASK, [LOCK, LOCK, FREE, FREE, FREE, KEEP, FREE])
    assert plans and all(len(x.homes) >= relax.ENOUGH and not any(x.combo[:2]) for x in plans.values())


def test_everything_locked_says_what_to_release(homes):
    found, marks, plans, now = solve(homes, ASK, [LOCK] * 7)
    assert not plans and now == 0 and relax.alone(homes, found, marks) == 0
    marks = [LOCK, LOCK, LOCK, FREE, FREE, LOCK, FREE]
    found, _, plans, _ = solve(homes, ASK, marks)
    out = {found[j].key: n for j, n in relax.unlock(homes, found, marks)}
    assert not plans and out == {"rent": 0, "kind": 0, "place": 6, "want:有電梯": 6}


@pytest.mark.parametrize("params", [{}, {"rent": ["a", "b"], "ping": ["x"], "want": ["x"], "city": ["火星"], "district": ["x"], "total": ["nan"], "to": ["x"]}, {"rent": ["5"]}, {"rent": ["9", "1"]}])
def test_broken_address_is_ignored(homes, params):
    assert relax.conditions(homes, params) == [] and relax.said({k: v for k, v in params.items() if k != "ping"}) == {}


def test_every_level_is_wider_than_the_last(homes):
    params = {"rent": ["5000", "11000"], "total": ["12000"], "kind": ["獨立套房"], "city": ["台北市"], "ping": ["8 坪以上"], "walk": ["15 分鐘內"], "station": ["東門"], "floor": ["2～5 樓"],
              "want": list(store.WANTS), "avoid": list(store.AVOIDS), "mates": ["全女"]}
    found = relax.conditions(homes, params, homes["id"] < 20)
    assert len(found) == 10 + len(store.WANTS) + len(store.AVOIDS)
    for c in found:
        assert all((~a.mask | b.mask).all() for a, b in zip(c.levels, c.levels[1:])), c.name


def test_place_widens_step_by_step():
    names = lambda **chosen: [x[0] for x in relax._place({"city": None, "districts": [], **chosen})]
    assert names(districts=["信義區"]) == ["信義區", "信義區和相鄰 4 區", "全台北市", "全雙北"]
    assert names(districts=["永和區"]) == ["永和區", "永和區和相鄰 4 區", "全雙北"]          # 相鄰的跨縣市
    assert names(city="台北市") == ["台北市", "全雙北"] and names() == []


# ---------- 說法 ----------

def test_unknown_is_not_called_missing(homes):
    found, _, plans, _ = solve(homes, ASK, [LOCK, LOCK, FREE, FREE, FREE, KEEP, FREE])
    said = relax.price_paid(plans["least"], found)
    assert "都沒有電梯" in said and "刊登都沒有列出陽台" in said
    some = homes["has_elevator"].astype(float).where(homes["id"] != 1)
    said = relax.price_paid(plans["least"]._replace(homes=plans["least"].homes.assign(has_elevator=some)), found)
    assert "刊登都沒有列出電梯" in said and "都沒有電梯" not in said
    some = homes["has_elevator"].where(homes["id"] != 1, 1)
    assert "6 間裡有 1 間有電梯" in relax.price_paid(plans["least"]._replace(homes=plans["least"].homes.assign(has_elevator=some)), found)


# ---------- 疑似同一間 ----------

def alike(*rows):
    return relax.alike(pd.DataFrame([home(i + 1, **{"road": "同一路", "lat": 25.03, "lng": 121.54, **x}) for i, x in enumerate(rows)])).nunique()


@pytest.mark.parametrize("other,groups", [({}, 1), ({"rent": 11500, "ping": 9.5}, 1), ({"rent": 12000}, 2), ({"ping": 8.0}, 2), ({"floor_no": 5.0}, 2), ({"kind": "雅房"}, 2),
                                          ({"lat": 25.035}, 2), ({"road": None}, 2), ({"ping": None}, 2)])
def test_alike(other, groups):
    assert alike({}, other) == groups


# ---------- 畫面 ----------

def query(link):
    return parse_qs(unescape(link).removeprefix("?"))


def links(html, text):
    return [query(x) for x in re.findall(rf'<a [^>]*href="([^"]+)"[^>]*>{text}', html)]


def test_whole_flow_and_back(homes):
    at = open_app(**ASK)
    assert "目前沒有完全符合的房源" in page(at) and "目前沒有符合條件的房源" not in page(at)
    at = open_app(**links(page(at), "幫我找更多選擇")[0])
    assert "哪些條件對你最重要？" in page(at) and "只放寬其中一項，最多有 0 間" in page(at)
    at.segmented_control(key="mark_want:有電梯").set_value(KEEP).run()
    step = links(page(at), "查看建議方案")[0]
    assert step["pick"] == ["2200010"]
    at = open_app(**step)
    html, goes = page(at), links(page(at), r"套用並查看 \d+ 間")
    assert "有 3 種調整方式" in html and [int(x) for x in re.findall(r"套用並查看 (\d+) 間", html)] == [6, 6, 12] and len({str(x) for x in goes}) == 3
    for go, n in zip(goes, (6, 6, 12)):
        done = page(open_app(**go))
        assert f"符合條件的房源 {n} 間" in done and "已調整" in done
        assert links(done, "還原搜尋條件")[0] == ASK


def test_few_homes_get_one_line(homes):
    html = page(open_app(district=["大安區"], want=["有電梯"]))
    assert 'class="mini"' in html and 'class="fewer"' not in html and "已調整條件" not in html
    assert 'class="mini"' not in page(open_app(district=["大安區"], kind=["獨立套房"]))


def test_one_condition_keeps_the_old_message(homes):
    assert "目前沒有符合條件的房源" in page(open_app(kind=["雅房"]))


def test_too_many_locks_page(homes):
    html = page(open_app(**ASK, page="plans", pick="2220020"))
    assert "保留所有必要條件時，最多找到" in html and links(html, "放寬這項條件")[0]["pick"] == ["2200020"]
    assert "放寬這項條件" in page(open_app(kind=["雅房"], page="plans", pick="2"))


@pytest.mark.parametrize("name", ["fix", "plans"])
def test_opened_without_conditions(homes, name):
    assert "回到搜尋結果" in page(open_app(page=name))


def test_searched_words_are_a_condition(homes):
    html = page(open_app(q="沒有這條路", district=["大安區"], page="fix"))
    assert "搜尋的字" in html and "「沒有這條路」" in html


def test_same_home_is_merged_only_after_a_plan(homes, db):         # noqa: F811
    import sqlite3
    with sqlite3.connect(db) as conn:
        pd.DataFrame([home(50 + i, rent=9000, road="同一路", lat=25.03, lng=121.54) for i in range(3)]).to_sql("listings", conn, index=False, if_exists="replace")
    conn.close()
    assert "符合條件的房源 3 間" in page(open_app(rent=["0", "10000"])) and "others" not in page(open_app(rent=["0", "10000"])).split("</style>")[-1]
    html = page(open_app(rent=["0", "10000"], was="rent=0&rent=5000"))
    assert "符合條件的房源 1 間" in html and "查看其他 2 則刊登" in html and {x["id"][0] for x in links(html, "9,000 元")} == {"50", "51"}


def test_text_is_escaped():
    out = ui.relaxed([("搜尋的字", "<script>", "不限")], "?a=1") + ui.other_posts([({"rent": 1, "ping": 1.0, "poster_type": "<b>"}, "?")])
    assert "<script>" not in out and "，<b>" not in out
