"""租屋數據研究中心：計算對不對，每一頁打不打得開，真人和模擬會不會混在一起。"""

import json
from datetime import date

import pandas as pd
import pytest
import streamlit_webrtc
from streamlit.testing.v1 import AppTest

from rentwise import emotion, insights, marketing, paths, segments, simulate
from rentwise.marketing import REAL, SIMULATED

DEMO = paths.ROOT / "demo" / "demo.db"
END = date(2026, 12, 26)


def log(*rows):
    out = pd.DataFrame(rows, columns=["session_id", "user_id", "at", "action", "listing_id", "rent"])
    at = pd.to_datetime(out["at"])
    return out.assign(at=at, day=at.dt.normalize())


HOMES = pd.DataFrame({"id": [1, 2], "district": ["大安區", "三重區"], "has_balcony": [1, 0], "has_elevator": [1, 0], "can_cook": [1, None], "can_pet": [0, 0]})
EVENTS = log((1, "A", "2026-12-26 20:10", "search", None, None), (1, "A", "2026-12-26 20:11", "click", 1, 9000), (1, "A", "2026-12-26 22:30", "favorite", 1, 9000),
             (2, "B", "2026-12-20 09:00", "click", 1, 9000), (2, "B", "2026-12-20 09:05", "click", 2, 20000), (2, "B", "2026-12-20 09:06", "compare", 2, 20000),
             (3, "C", "2026-11-20 13:00", "click", 2, 20000), (3, "C", "2026-11-20 13:05", "favorite", 2, 20000))


def test_filters():
    assert len(insights.among(EVENTS, HOMES)) == 8
    assert set(insights.among(EVENTS, HOMES, area="三重區")["user_id"]) == {"B", "C"}
    assert set(insights.among(EVENTS, HOMES, rent="8 千–1.2 萬")["user_id"]) == {"A", "B"}
    assert set(insights.among(EVENTS, HOMES, rent="2–3 萬", people=["B"])["user_id"]) == {"B"}        # 2 萬整算在 2–3 萬


def test_window_and_totals():
    now, before = insights.window(EVENTS, pd.Timestamp(END), insights.RECENT)
    assert set(now["user_id"]) == {"A", "B"} and set(before["user_id"]) == {"C"}
    assert insights.totals(now) == {"people": 2, "views": 3, "saves": 1, "rate": 50}
    assert insights.window(EVENTS, pd.Timestamp(END), insights.ALL)[1] is None
    assert insights.window(now, pd.Timestamp(END), insights.RECENT)[1] is None           # 前一段沒有資料就不比
    assert insights.totals(EVENTS.iloc[:1])["rate"] is None
    days = insights.daily(now, pd.Timestamp("2026-12-19"), pd.Timestamp(END))
    assert list(days) == [0, 1, 0, 0, 0, 0, 0, 1]


def test_funnel_needs_every_step_before():
    assert insights.funnel(EVENTS) == {"看過房源": 3, "收藏": 2, "加入比較": 0, "前往 591": 0}      # B 沒收藏就比較，不算


def test_visits_are_counted_once_by_start_time():
    z = insights.hours(EVENTS)
    assert z.sum() == 3 and z[5][10] == 1 and z[6][4] == 1            # A 週六 20 點開始，跨到 22 點仍算一次


def test_save_rates_ignore_repeats_and_small_groups():
    rows = [(i, f"U{i}", "2026-12-26 20:00", "click", 1 + i % 2, 9000) for i in range(80)]
    rows += [rows[0], (0, "U0", "2026-12-26 20:01", "favorite", 1, 9000), (2, "U2", "2026-12-26 20:01", "favorite", 1, 9000), (0, "U0", "2026-12-26 20:01", "risk", 1, 9000)]
    seen = insights.pairs(log(*rows), HOMES)
    assert len(seen) == 80 and seen["saved"].sum() == 2
    assert insights.by_rent(seen) == {"8 千–1.2 萬": 2.5}
    assert insights.by_equipment(seen)["陽台"] == (0, 5) and "可養寵物" not in insights.by_equipment(seen)      # 沒有一間可養，比不出來
    assert insights.by_risk(seen)[0] is None


def test_names_and_axes():
    assert insights.short_names([{"cluster": 1, "name": "甲、乙"}, {"cluster": 2, "name": "丙、乙"}]) == {1: "甲", 2: "丙"}
    assert insights.short_names([{"cluster": 1, "name": "甲、乙"}, {"cluster": 2, "name": "甲、丁"}]) == {1: "甲、乙", 2: "甲、丁"}
    weights = {name: 0 for name in segments.FEATURES.values()} | {"看可養寵物的比例": -.9}
    assert insights.ends(weights) == ("找可養寵物", "不養寵物")
    assert [insights.clock(h) for h in (0, 8, 12, 14, 20, 24)] == ["凌晨 0 點", "早上 8 點", "中午 12 點", "下午 2 點", "晚上 8 點", "晚上 12 點"]
    assert insights.between(20, 22) == "晚上 8 點到 10 點" and insights.between(10, 12) == "早上 10 點到中午 12 點"


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """400 人的模擬資料，已經分好群。"""
    folder = tmp_path_factory.mktemp("marketing")
    homes = marketing.homes(DEMO)
    with marketing.connect(folder / "marketing.db") as db:
        simulate.save(db, simulate.generate(homes, 400, end=END))
        kept, _ = segments.run(db, homes)
    (folder / "clusters.json").write_text(json.dumps(kept), encoding="utf-8")
    return folder


@pytest.fixture
def ready(built, tmp_path, monkeypatch):
    for name, file in (("MARKETING_DB", "marketing.db"), ("CLUSTERS_FILE", "clusters.json")):
        (tmp_path / file).write_bytes((built / file).read_bytes())
        monkeypatch.setattr(paths, name, tmp_path / file)
    monkeypatch.setattr(paths, "APP_DB", DEMO)
    return tmp_path


def text(page):
    return " ".join(h.proto.body for h in page.get("html") if "<style>" not in h.proto.body)


def visit(name="overview", **state):
    """打開後台的某一頁。AppTest 不能換頁，所以把那一頁設成預設頁。"""
    page = AppTest.from_string(f"""
import streamlit as st
from rentwise import backstage
real = st.Page
st.Page = lambda run, **k: real(run, **{{**k, "default": k["url_path"] == "{name}"}})
try:
    home = real(lambda: None, title="找房", url_path="home")
    pages = backstage.pages(home)
finally:
    st.Page = real
st.navigation([home, *pages], position="hidden").run()
""", default_timeout=60)
    for k, v in state.items():
        page.session_state["bo_" + k] = v
    page.run()
    assert not page.exception, page.exception
    assert not page.get("markdown") and ">None<" not in text(page)
    return page


@pytest.mark.parametrize("name, words", [("overview", "曾收藏"), ("behaviour", "造訪最多"), ("groups", "依瀏覽與收藏紀錄分成"), ("value", "改良版 RFM"), ("mood", "目前資料不足"), ("strategy", "各族群的找房體驗"), ("trial", "目前資料不足"), ("conditions", "哪些租屋條件最難被滿足？")])
def test_every_page_opens(ready, name, words):
    page = visit(name)
    assert words in text(page)
    said = text(page)
    want = "真實房源" if name == "conditions" else "真人研究" if name in ("mood", "trial") else "模擬使用者"
    assert f"資料來源：{want}</b>" in said and said.count("資料來源：") == 1 and "本站有四種資料，分開計算" in said


def test_filters_change_the_numbers(ready):
    page = visit()
    whole = text(page)
    page.selectbox(key="bo_period").set_value(insights.ALL).run()
    assert "全部期間有 400 位使用者" in text(page) and "比前 30 天" in whole and "比前 30 天" not in text(page)
    page.selectbox(key="bo_group").set_value(1).run()
    assert not page.exception and "全部期間有 400 位使用者" not in text(page)
    page.selectbox(key="bo_area").set_value("大安區").run()
    page.selectbox(key="bo_rent").set_value("3 萬以上").run()
    assert not page.exception


def test_nothing_matches(ready, monkeypatch):
    monkeypatch.setattr(insights, "among", lambda events, *a, **k: events.iloc[:0])
    for name in ("overview", "behaviour"):
        assert "換個條件試試" in text(visit(name))


@pytest.mark.parametrize("name", ["overview", "behaviour", "groups", "value"])
def test_real_people_are_kept_apart(ready, name):
    assert "還沒有真人資料" in text(visit(name, source="真人"))
    with marketing.connect() as db:
        marketing.add(db, "users", [{"user_id": "R1", "source": REAL, "created_at": "2026-12-25"}])
        marketing.add(db, "sessions", [{"session_id": 999999, "user_id": "R1", "started_at": "2026-12-25T20:00:00"}])
        marketing.add(db, "events", [{"session_id": 999999, "user_id": "R1", "at": "2026-12-25T20:00:00", "action": "click", "listing_id": int(marketing.homes(DEMO)["id"].iloc[0]), "rent": 9000}])
    import streamlit as st
    st.cache_data.clear()
    said = text(visit(name, source="真人", group=2))          # 剛才在模擬資料選過族群，真人沒有分群
    assert "資料來源：真人研究</b><span>1 位" in said and "資料來源：模擬使用者" not in said
    assert {"overview": "1 位體驗者，0 位完成三個步驟", "behaviour": "暫時無法計算可靠的比例", "groups": "需要 100 位看過至少", "value": "--source real"}[name] in said


def test_old_grouping_is_not_mixed_with_new_people(ready):
    kept = json.loads(paths.CLUSTERS_FILE.read_text(encoding="utf-8"))
    paths.CLUSTERS_FILE.write_text(json.dumps(kept | {"計算時間": "2020-01-01T00:00:00"}), encoding="utf-8")
    assert "還沒有分群結果" in text(visit("groups"))
    assert "還沒有分群結果" in text(visit())


def test_missing_files_say_what_to_do(ready, monkeypatch):
    monkeypatch.setattr(paths, "MARKETING_DB", ready / "空的.db")
    assert "rentwise.simulate" in text(visit())
    monkeypatch.setattr(paths, "APP_DB", ready / "沒有.db")
    assert "目前尚無房源資料" in visit().error[0].value


@pytest.mark.skipif(not emotion.ready(), reason="還沒下載表情模型")
def test_emotion_page_asks_first(ready, monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr(streamlit_webrtc, "webrtc_streamer", lambda *a, **k: SimpleNamespace(state=SimpleNamespace(playing=False)))
    page = visit("emotion")
    assert [b.label for b in page.button] == ["我同意，開始體驗"]
    page.button[0].click().run()
    assert not page.exception and "先記錄 5 秒，作為比較基準" in text(page) and "攝影機尚未開啟" in text(page)


def test_the_two_sides_are_linked(ready):
    from rentwise import ui
    links = {k: "?" for k, *_ in ui.PAGES}
    assert 'href="overview"' in ui.nav(0, "", links)
    labels = [x.proto.label for x in visit().get("page_link")]
    assert labels == ["行為總覽", "租客分群", "活躍度分析", "市場條件分析", "推薦成效研究", "瀏覽與收藏", "服務改善建議", "表情模型示範", "舊版看房研究", "回到租得懂"]


def test_public_site_has_no_back_office(monkeypatch):
    from rentwise import ui
    monkeypatch.setattr(paths, "DEMO", True)
    assert "overview" not in ui.nav(0, "", {k: "?" for k, *_ in ui.PAGES})
