"""大數據課期末：同意、記錄、評分、看房模式和價格揭露。"""
import json
import random
import sqlite3
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from rentwise import emotion, favorites, marketing, paths, tour, visitor
from tests.test_app import ROWS, db, listing, open_app, page  # noqa: F401


def rows(sql, *values):
    with marketing.connect() as conn:
        return conn.execute(sql, values).fetchall()


@pytest.fixture
def guest(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "FAVORITES_DB", tmp_path / "favorites.db")
    return visitor.agree()


def press(at, key):
    next(b for b in at.button if b.key == key).click().run()
    assert not at.exception, at.exception
    return at


# ---------- 同意和代號 ----------

def test_nothing_is_kept_without_consent(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "FAVORITES_DB", tmp_path / "favorites.db")
    for state in ({"status": "no"}, {"status": "new"}, {"status": "yes"}, {"status": "yes", "user_id": "../../x"}, []):
        paths.VISITOR_FILE.write_text(json.dumps(state), encoding="utf-8")
        assert not visitor.on() and visitor.log("click", 1, 9000) is None and visitor.rate(1, 5) is None
        favorites.toggle(1, 9000, "房")
    assert not paths.MARKETING_DB.exists()


def test_public_site_never_records(guest, monkeypatch):
    monkeypatch.setattr(paths, "DEMO", True)
    assert not visitor.on() and visitor.who() is None and visitor.log("click", 1) is None


def test_codes_are_never_reused(guest):
    assert guest == "R-01"
    visitor.forget()
    assert visitor.status() == visitor.NO and rows("SELECT * FROM users") == []
    assert visitor.agree() == "R-02"
    paths.VISITOR_FILE.unlink()          # 檔案不見了，也不能和資料庫裡的重複
    assert visitor.status() == visitor.NEW and visitor.agree() == "R-03"


def test_deleting_removes_everything_of_this_person_only(guest):
    everything = {"shares": np.full(7, 1 / 7), "seconds": 3.0, "reads": 9}
    def use():
        visitor.log("click", 1, 9000); visitor.rate(1, 4); visitor.felt("photo", everything, 1); visitor.priced("photo", 1, 1, 4)
        favorites.toggle(1, 9000, "房")
    use()
    visitor.next_person()
    second = visitor.agree()
    assert favorites.saved() == {}           # 上一位的收藏看不到
    use()
    own = visitor.favorites_file()
    assert own.exists()
    visitor.forget()
    assert not own.exists()
    for table in ("users", "sessions", "events", "feedback", "emotion_logs", "experiments"):
        assert {x for (x,) in rows(f"SELECT user_id FROM {table}")} == {guest} != {second}


def test_pause_keeps_the_past_and_stops_the_future(guest):
    visitor.log("click", 1, 9000)
    visitor.pause()
    assert visitor.log("click", 2, 9000) is None and visitor.who() == guest
    visitor.resume()
    visitor.log("click", 3, 9000)
    assert rows("SELECT listing_id FROM events") == [(1,), (3,)]


def test_a_rebuilt_database_asks_again(guest):
    paths.MARKETING_DB.unlink()
    assert visitor.log("click", 1, 9000) is None and visitor.status() == visitor.NEW


def test_a_broken_database_does_not_stop_the_site(guest, monkeypatch):
    monkeypatch.setattr(marketing, "add", None)
    monkeypatch.setattr(marketing, "connect", lambda: (_ for _ in ()).throw(sqlite3.OperationalError("locked")))
    assert visitor.log("click", 1, 9000) is None


# ---------- 操作記錄 ----------

def test_visits_split_after_half_an_hour(guest, monkeypatch):
    for at in ("10:00:00", "10:20:00", "10:49:59", "11:20:00"):
        monkeypatch.setattr(visitor, "_now", lambda at=at: f"2026-12-27T{at}")
        visitor.log("click", 1, 9000)
    assert rows("SELECT started_at, ended_at FROM sessions") == [("2026-12-27T10:00:00", "2026-12-27T10:49:59"), ("2026-12-27T11:20:00", "2026-12-27T11:20:00")]


def test_same_search_is_kept_once(guest):
    for conditions in ({"district": "信義區"}, {"district": "信義區", "kind": ""}, {}, {"district": "大安區"}, {"district": "信義區"}):
        visitor.searched(conditions)
    assert [json.loads(x)["district"] for (x,) in rows("SELECT detail FROM events ORDER BY event_id")] == ["信義區", "大安區", "信義區"]


def test_time_spent_grows_in_one_row_and_ignores_nonsense(guest):
    row = visitor.watched(1, np.int64(9000), 3)
    assert visitor.watched(1, 9000, 8, row) == row
    for bad in (None, "x", -1, 0, float("nan"), float("inf"), 10 ** 9):
        assert visitor.watched(1, 9000, bad, row) == row
    assert rows("SELECT listing_id, rent, seconds FROM events") == [(1, 9000, 8.0)]


def test_favourites_and_compare_are_logged(guest):
    favorites.toggle(1, 9000, "房")
    favorites.toggle(1)
    favorites.add_to_compare(2, 8000, "房")
    favorites.toggle_compare(2)
    favorites.toggle_compare(2)
    assert [x for (x,) in rows("SELECT action FROM events ORDER BY event_id")] == ["favorite", "unfavorite", "favorite", "compare", "compare"]


def test_changing_a_rating_replaces_it(guest):
    visitor.rate(1, 4)
    visitor.rate(1, 2)
    assert visitor.rated(1) == 2 and len(rows("SELECT * FROM feedback")) == 1
    visitor.rate(1, None)
    assert visitor.rated(1) is None


def test_emotion_columns_follow_the_model():
    assert dict(zip(emotion.LABELS, visitor.COLUMNS)) == {"生氣": "angry", "厭惡": "disgust", "害怕": "fear", "開心": "happy", "平靜": "calm", "難過": "sad", "驚訝": "surprise"}


# ---------- 選房源、結論 ----------

LIKES = {"identity": None, "budget": None, "districts": [], "max_walk_m": None, "needs": []}
PICS = json.dumps([f"https://img1.591.com.tw/house/{i}.jpg" for i in range(4)])


def pool(**changes):
    """高、差不多、低各五間。"""
    out = []
    for i in range(15):
        rent = [20000, 16000, 12000][i % 3]
        out.append({"id": i + 1, "rent": rent, "predicted_rent": 16000, "rent_low": 14000, "rent_high": 18000, "social_housing": None, "images": PICS.replace("house/", f"house/{i}-"), "lat": i, "lng": i, "kind": "獨立套房",
                    "district": "信義區" if i < 6 else "大安區", "walk_m": 300, "has_elevator": 1} | changes)
    return pd.DataFrame(out)


def side(df, number):
    return int(df.loc[df["id"] == number, "rent"].iloc[0])


def test_two_of_each_price_and_nothing_seen():
    df = pool()
    for seed in range(20):
        got = tour.choose(df, LIKES, {1, 2, 3}, random.Random(seed))
        assert len(set(got)) == 6 and not {1, 2, 3} & set(got)
        assert sorted(side(df, n) for n in got) == [12000, 12000, 16000, 16000, 20000, 20000]


def test_preferences_come_first_then_loosen():
    df = pool()
    got = tour.choose(df, LIKES | {"districts": ["信義區"]}, set(), random.Random(1))
    assert set(got) == {1, 2, 3, 4, 5, 6}
    assert len(tour.choose(df, LIKES | {"districts": ["信義區"], "budget": 1000, "needs": ["電梯"]}, {1, 2, 3}, random.Random(1))) == 6


@pytest.mark.parametrize("changes", [{"images": "[]"}, {"predicted_rent": None}, {"social_housing": "社會住宅"}, {"predicted_rent": 5000}])
def test_unfit_homes_are_never_chosen(changes):
    assert tour.choose(pool(**changes), LIKES, set()) == []


@pytest.mark.parametrize("likings, said", [([(4, 3, 2)], "看完價格後，1 間評分降低"), ([(4, 4, 4)], "看完價格後，評分都沒有改變"), ([(2, 3, 5), (3, 1, 3)], "看完價格後，1 間評分提高"), ([(2, 2, 5), (5, 3, 3)], "看完價格後，1 間評分降低，1 間提高")])
def test_headline(likings, said):
    assert tour.headline([{"likings": x} for x in likings]) == said


@pytest.mark.parametrize("moods, camera, said", [([None, None, None], False, "未開啟攝影機"), ([5, None, None], True, "資料不足"), ([30, 10, 5], True, "看完價格後，開心分數下降 25 個百分點"), ([0, 0, 12], True, "看完價格後，開心分數上升 12 個百分點"),
                                                 ([15, 0, 12], True, "開心分數持續高於平常"), ([-15, 0, -12], True, "開心分數持續低於平常"), ([3, 9, 0], True, "變化未達門檻")])
def test_mood_words(moods, camera, said):
    assert tour.mood(moods, camera) == said


# ---------- 畫面 ----------

def test_first_visit_asks_and_no_means_no(db):  # noqa: F811
    paths.VISITOR_FILE.unlink()
    at = open_app()
    assert "不包含姓名、信箱、電話和 IP 位址" in page(at)
    press(at, "consent_no")
    assert visitor.status() == visitor.NO and "目前未參加研究" in page(at) and not paths.MARKETING_DB.exists()
    at = open_app(id="1")
    assert "開始看房模式" not in page(at) and not [x for x in at.segmented_control if str(x.key).startswith("like_")]


def test_yes_asks_preferences_and_saves_them(db):  # noqa: F811
    paths.VISITOR_FILE.unlink()
    at = press(open_app(), "consent_yes")
    pills = {x.key: x for x in at.get("button_group")} if not hasattr(at, "pills") else {x.key: x for x in at.pills}
    pills["my_identity"].set_value("學生").run()
    {x.key: x for x in at.pills}["my_budget"].set_value("18,000 元").run()
    {x.key: x for x in at.pills}["my_needs"].set_value(["電梯"]).run()
    press(at, "likes_save")
    assert visitor.likes() == {"identity": "學生", "budget": 18000, "districts": [], "max_walk_m": None, "needs": ["電梯"]}
    assert "研究記錄中，代號 R-01" in page(at)


def test_a_home_is_clicked_once_and_can_be_rated(db, guest):  # noqa: F811
    at = open_app(id="1")
    at.run()
    assert rows("SELECT action, listing_id, rent FROM events") == [("click", 1, 16000)]
    next(x for x in at.segmented_control if x.key == "like_1").set_value("喜歡").run()
    assert not at.exception and visitor.rated(1) == 4
    again = open_app(id="1")
    assert next(x for x in again.segmented_control if x.key == "like_1").value == "喜歡"


def test_cost_and_risk_are_logged_when_used(db, guest, monkeypatch):  # noqa: F811
    from rentwise import risk_ai
    monkeypatch.setattr(risk_ai, "api_key", lambda: None)
    at = open_app(id="1")
    assert [x for (x,) in rows("SELECT action FROM events")] == ["click"]          # 只是打開，不算試算
    next(x for x in at.number_input if x.label == "每週通勤幾天").set_value(3).run()
    press(at, "ask_1")
    assert [x for (x,) in rows("SELECT action FROM events ORDER BY event_id")] == ["click", "cost", "risk"]


def test_search_keeps_conditions_but_not_typed_words(db, guest):  # noqa: F811
    open_app(district="中正區", q="我的電話 0912345678")
    said = json.loads(rows("SELECT detail FROM events WHERE action = 'search'")[0][0])
    assert said["district"] == "中正區" and said["words"] is True and "0912" not in json.dumps(said)


def test_my_records_can_stop_swap_and_delete(db, guest):  # noqa: F811
    open_app(id="1")
    at = open_app(page="mine")
    assert "代號 R-01" in page(at)
    press(at, "stop")
    assert visitor.status() == visitor.PAUSED
    press(at, "again")
    press(at, "swap")
    assert visitor.status() == visitor.NEW and rows("SELECT COUNT(*) FROM users") == [(1,)]
    second = visitor.agree()
    at = press(press(open_app(page="mine"), "forget"), "forget_yes")
    assert visitor.status() == visitor.NO and rows("SELECT user_id FROM users") == [("R-01",)] != [(second,)]


@pytest.fixture
def homes(db):  # noqa: F811
    """六間可以進價格實驗的房源，加上編號 1。"""
    new = [listing(20 + i, rent=[20000, 16500, 12000][i % 3], images=PICS.replace("house/", f"house/{i}-")) for i in range(6)]
    with sqlite3.connect(db) as conn:
        pd.DataFrame(new).to_sql("listings", conn, index=False, if_exists="append")
        pd.DataFrame([(20 + i, 16500.0, 14500, 19000) for i in range(6)], columns=["id", "predicted_rent", "rent_low", "rent_high"]).to_sql("predictions", conn, index=False, if_exists="append")
    conn.close()


def answer(at, face):
    next(x for x in at.segmented_control if str(x.key).startswith("like_tour_")).set_value(face).run()
    return press(at, "tour_next")


def test_the_rent_stays_hidden_until_its_turn(homes, guest):
    at = press(open_app(page="see"), "camera_no")
    number = at.session_state["tour"]["homes"][0]
    rent = f"{[20000, 16500, 12000][(number - 20) % 3]:,}"
    assert "租金稍後揭曉" in page(at) and rent not in page(at) and "16,500" not in page(at)
    assert next(b for b in at.button if b.key == "tour_next").disabled          # 沒評分不能往下
    answer(at, "喜歡")
    assert rent in page(at) and 'class="gap' not in page(at)
    answer(at, "普通")
    assert 'class="gap' in page(at) and "16,500" in page(at)
    next(x for x in at.checkbox if x.key == f"tour_save_{number}").check().run()
    answer(at, "不喜歡")
    assert rows("SELECT arm, position, listing_id, liking, would_save FROM experiments") == [("photo", 1, number, 4, None), ("rent", 1, number, 3, None), ("fair_rent", 1, number, 2, 1)]
    assert number in favorites.saved() and "第 2 間，共 6 間" in page(at)
    press(at, "tour_out")
    assert "看完價格後，1 間評分降低" in page(at) and "未開啟攝影機" in page(at)


def test_the_known_home_is_rated_but_kept_out_of_the_experiment(homes, guest):
    at = press(open_app(page="see", **{"from": "1"}), "camera_no")
    assert "先看剛才那一間" in page(at) and "16,000" in page(at)
    answer(at, "普通")
    assert visitor.rated(1) == 3 and rows("SELECT COUNT(*) FROM experiments") == [(0,)] and "第 1 間，共 6 間" in page(at)
    for _ in range(18):
        answer(at, "普通")
    assert "評分都沒有改變" in page(at) and rows("SELECT MIN(position), MAX(position), COUNT(*) FROM experiments") == [(1, 6, 18)]
    press(at, "tour_out")
    at = open_app(page="see")
    assert "目前沒有未看過的房源" in page(at)          # 看過的不會再出現


@pytest.mark.skipif(not emotion.ready(), reason="還沒下載表情模型")
def test_camera_keeps_one_average_for_each_step(homes, guest, monkeypatch):
    import streamlit_webrtc
    state = SimpleNamespace(playing=True)
    monkeypatch.setattr(streamlit_webrtc, "webrtc_streamer", lambda *a, **k: SimpleNamespace(state=state))
    only = lambda name: np.eye(7)[emotion.LABELS.index(name)]
    at = press(press(open_app(page="see"), "camera_yes"), "usual_go")
    watch = at.session_state["watch"]
    for i in range(30):
        watch.add(only("平靜"), at=i * .2)
    at.run()
    for n, name in enumerate(("開心", "平靜", "平靜")):
        for i in range(10):
            watch.add(only(name), at=100 * (n + 1) + i * .2)
        answer(at, "喜歡")
    assert rows("SELECT stage, listing_id IS NULL, happy, calm FROM emotion_logs") == [("usual", 1, 0, 1), ("photo", 0, 1, 0), ("rent", 0, 0, 1), ("fair_rent", 0, 0, 1)]
    press(at, "camera_off")
    answer(at, "喜歡")
    assert len(rows("SELECT * FROM emotion_logs")) == 4             # 關掉攝影機還能評分，但不再記表情
    press(at, "tour_out")
    assert "開心分數下降 100 個百分點" in page(at)


def test_see_needs_consent(homes):
    assert "請先查看說明" in page(open_app(page="see"))


# ---------- 輪流體驗時，沒有參加的人收藏也要分開 ----------

def test_guests_never_see_each_other(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "FAVORITES_DB", tmp_path / "favorites.db")
    favorites.toggle(1, 9000, "原本的")
    visitor.next_person()
    assert favorites.saved() == {}                      # 還沒回答要不要參加，就已經看不到
    visitor.decline()
    favorites.toggle(2, 9000, "甲"); favorites.toggle(3, 9000, "甲")
    first, shelf = visitor.favorites_file(), visitor.shelf()
    visitor.next_person()
    assert visitor.agree() == "R-01" and favorites.saved() == {} and not first.exists()
    favorites.toggle(4, 9000, "試測")
    visitor.next_person()
    visitor.decline()
    assert favorites.saved() == {} and visitor.shelf() != shelf and visitor.visiting()
    assert (tmp_path / "favorites-R-01.db").exists()          # 有代號的收藏留著
    visitor.go_home()
    assert list(favorites.saved()) == [1] and not visitor.visiting() and visitor.shelf() is None
    visitor.next_person()
    assert visitor.shelf() not in (None, shelf)              # 號碼不重複用


def test_deleting_does_not_reveal_the_original_favourites(guest):
    visitor.next_person(); visitor.decline(); visitor.go_home()
    favorites.toggle(1, 9000, "原本的")
    visitor.agree()
    visitor.forget()
    assert visitor.status() == visitor.NO and favorites.saved() == {}
    visitor.go_home()
    assert list(favorites.saved()) == [1]


@pytest.mark.parametrize("bad", [-1, "1", 1.5, True, None, "../../x"])
def test_a_broken_guest_number_means_the_original(tmp_path, monkeypatch, bad):
    monkeypatch.setattr(paths, "FAVORITES_DB", tmp_path / "favorites.db")
    paths.VISITOR_FILE.write_text(json.dumps({"status": "no", "guest": bad, "guests": bad}), encoding="utf-8")
    assert visitor.favorites_file() == paths.FAVORITES_DB


def test_someone_who_declined_can_hand_over_and_go_home(db):  # noqa: F811
    favorites.toggle(1, 16000, "原本的")
    at = press(open_app(page="mine"), "swap")
    assert "這台電腦原本的收藏會保留" in page(at) and visitor.status() == visitor.NO
    press(at, "swap_yes")
    assert visitor.status() == visitor.NEW
    press(at, "consent_no")
    assert "收藏</span><b>1</b>" not in page(at)
    favorites.toggle(3, 30000, "訪客的")
    at = press(open_app(page="mine"), "swap")
    assert "這次的收藏會刪除" in page(at)
    press(open_app(page="mine"), "home")
    assert list(favorites.saved()) == [1]
