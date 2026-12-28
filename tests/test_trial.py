"""大數據課期末第 6 步：三種推薦、真人分析、體驗流程、Gemini 行銷策略。"""
import json
import random
import sqlite3

import numpy as np
import pandas as pd
import pytest

from rentwise import findings, insights, marketing, paths, risk_ai, segments, strategy, suggest, trial, visitor
from rentwise.marketing import REAL
from tests import people
from tests.test_app import db, listing, open_app, page  # noqa: F401
from tests.test_backstage import built, ready, text, visit  # noqa: F401
from tests.test_study import guest, press, rows  # noqa: F401

LIKES = {"identity": None, "budget": None, "districts": [], "max_walk_m": None, "needs": []}


# ---------- 三種推薦 ----------

def pool(count=80):
    """一半採光好；租金從 8,000 到 24,000。"""
    return pd.DataFrame([{"id": i, "title": "採光佳" if i % 2 else "無採光", "description": "", "rent": 8000 + 200 * i, "predicted_rent": 8000 + 200 * i, "rent_low": 1, "rent_high": 10 ** 6, "social_housing": None,
                          "images": json.dumps([f"https://img1.591.com.tw/{i}-{k}.jpg" for k in range(4)]), "lat": i, "lng": i, "kind": "獨立套房" if i % 4 < 2 else "雅房", "district": "信義區" if i < 40 else "大安區",
                          "ping": 6.0, "walk_m": 300.0, "has_elevator": 0, "has_balcony": 0, "can_pet": 0} for i in range(1, count + 1)])


def empty():
    columns = {"users": ["user_id"], "events": ["event_id", "listing_id", "action", "seconds"], "feedback": ["listing_id", "liking"], "emotion_logs": ["log_id", "user_id", "listing_id", "stage", "happy"], "experiments": ["experiment", "arm", "listing_id", "liking"]}
    return {k: pd.DataFrame(columns=v) for k, v in columns.items()}


def did(*actions):
    return pd.DataFrame([{"event_id": i, "listing_id": n, "action": a, "seconds": s} for i, (n, a, s) in enumerate(actions)])


def test_interest_counts_actions_and_drops_dislikes():
    mine = empty() | {"events": did((1, "click", None), (1, "click", None), (1, "view", 40), (2, "click", None), (2, "favorite", None), (2, "unfavorite", None), (3, "click", None), (3, "favorite", None), (4, "click", None), (5, "view", 10)),
                      "feedback": pd.DataFrame({"listing_id": [4, 4, 2], "liking": [5, 1, 4]})}
    assert suggest.interest(mine) == {1: 2, 2: 3, 3: 3}


def test_every_way_stays_inside_the_stated_conditions():
    df, likes = pool(), LIKES | {"budget": 15000, "districts": ["信義區"]}
    mine = empty() | {"events": did((5, "favorite", None))}
    for seed in range(8):
        arms = suggest.pick(df, likes, mine, {5}, rng=random.Random(seed))
        assert set(arms) == {"A", "B"} and all(len(set(x)) == 3 for x in arms.values())
        chosen = df[df["id"].isin(arms["A"] + arms["B"])]
        assert (chosen["rent"] <= 15000).all() and (chosen["district"] == "信義區").all() and 5 not in set(chosen["id"])


def test_behaviour_pulls_towards_what_was_kept():
    df, mine = pool(), empty() | {"events": did((70, "favorite", None), (74, "favorite", None))}
    arms = suggest.pick(df, LIKES, mine, {70, 74}, rng=random.Random(1))
    chosen = df[df["id"].isin(arms["B"])]
    assert (chosen["rent"] - 22400).abs().max() <= 2000 and set(chosen["kind"]) == {"雅房"}


def moods(changes, usual=.1):
    return pd.DataFrame([{"log_id": 0, "user_id": "R-01", "listing_id": None, "stage": "usual", "happy": usual}] + [{"log_id": i + 1, "user_id": "R-01", "listing_id": n, "stage": "photo", "happy": usual + v} for i, (n, v) in enumerate(changes.items())])


def test_mood_adds_a_third_way_that_leans_to_what_cheered():
    df = pool()
    mine = empty() | {"events": did((40, "favorite", None)), "emotion_logs": moods({1: .5, 3: .5, 5: .4, 2: 0, 4: 0, 6: .1})}
    bright = lambda ids: sum(n % 2 for n in ids)
    found = [suggest.pick(df, LIKES, mine, {40}, rng=random.Random(s)) for s in range(10)]
    assert sum(bright(x["C"]) for x in found) > sum(bright(x["B"]) for x in found)
    assert "C" not in suggest.pick(df, LIKES, mine | {"emotion_logs": moods({1: .5, 2: 0})}, set())          # 讀到表情的太少
    flat = suggest.pick(df, LIKES, mine | {"emotion_logs": moods({1: .01, 2: 0, 3: 0})}, set())
    assert flat["C"] == flat["B"]                                    # 表情沒有差別，就不要硬加


def test_words_about_light_and_decoration():
    said = ["採光佳", "無採光", "沒有採光", "採光差", "全新裝潢", "新裝潢好房", "裝潢"]
    df = pd.DataFrame({"title": said, "has_balcony": 0, "has_elevator": None})
    out = suggest.looks(df)
    assert list(out["採光好"]) == [1, 0, 0, 0, 0, 0, 0] and list(out["新裝潢"]) == [0, 0, 0, 0, 1, 1, 0]


def test_group_mean_is_mixed_in():
    about = suggest.traits(pool())
    group = pd.Series({"rent": 30000, "ping": 20, "walk_m": 900, "elevator": 1, "balcony": 1, "pet": 0})
    own, mixed = suggest.profile({0: 3}, about, None), suggest.profile({0: 3}, about, group)
    assert own["elevator"] == 0 and mixed["elevator"] == .5 and mixed["獨立套房"] == own["獨立套房"]
    assert suggest.profile({}, about, None) is None and suggest.profile({}, about, group)["elevator"] == 1


def test_a_real_person_finds_the_nearest_simulated_group(ready):  # noqa: F811
    homes = marketing.homes(paths.APP_DB)
    with marketing.connect() as db:
        groups = marketing.read(db, "customer_clusters", "simulated")
        code = groups.loc[groups["cluster"] == groups["cluster"].max(), "user_id"].iloc[0]
        mine = {t: pd.read_sql(f"SELECT * FROM {t} WHERE user_id = ?", db, params=[code]) for t in ("users", "events")}
    near = suggest.nearest_group(mine, homes)
    assert near["budget"] > segments.features(mine["users"], mine["events"], homes)["budget"].iloc[0] * .4 and len(near) == len(segments.FEATURES)
    assert suggest.nearest_group({"users": mine["users"], "events": mine["events"].head(0)}, homes) is None


def test_nobody_grouped_yet(guest):  # noqa: F811
    assert suggest.nearest_group(visitor.records(), pd.DataFrame(columns=["id", "ping", "walk_m", "has_elevator", "has_balcony", "can_pet"])) is None


# ---------- 真人分析 ----------

def test_mood_is_compared_with_the_latest_usual():
    logs = pd.DataFrame([(1, "a", None, "usual", .1), (2, "a", 1, "photo", .3), (3, "a", None, "usual", .5), (4, "a", 2, "photo", .3), (5, "b", 1, "photo", .9)], columns=["log_id", "user_id", "listing_id", "stage", "happy"])
    out = findings.moods(logs)
    assert list(out["user_id"]) == ["a", "a"] and np.allclose(out["change"], [20, -20])          # b 沒有記平常，不能比


def test_numbers_from_known_people(tmp_path):
    people.add(8, 1)
    data = insights.load(REAL)
    done = findings.progress(data)
    assert len(done) == 8 and done["done"].all() and not done["three"].iloc[0] and done["three"].iloc[1:].all() and list(done["of"])[:2] == [6, 9]
    seen = findings.priced(data["experiments"])
    lines = findings.reveal(seen)
    assert len(seen) == 48 and findings.biggest_change(lines)[0] == "高於預估範圍" and findings.biggest_change(lines)[1] < -1
    felt = findings.with_moods(seen, data["emotion_logs"])
    without, have = findings.by_look(felt)["採光好"]
    assert len(felt) == 42 and have - without > 20
    table, same, total = findings.agreement(felt)
    assert total == 42 == table.to_numpy().sum() and 0 <= same <= 42
    tests = findings.compared(data["experiments"])
    scores = findings.arm_scores(tests)
    assert len(scores) == 7 and len(findings.arm_scores(findings.compared(data["experiments"], ["A", "B"]))) == 8
    assert findings.favourites(scores).sum() >= 7 and list(findings.by_position(tests)) == ["第 1 到 3 間", "第 4 到 6 間", "第 7 到 9 間"] and findings.shared(tests) == 0


def test_a_home_taken_down_midway_does_not_block_finishing(guest):  # noqa: F811
    for number, of in ((1, 3), (2, 2)):                # 第三間評之前下架了
        visitor.recommended(number, number, 4, False, ["A"], {"of": of})
    assert findings.progress(visitor.records())["done"].all()


def test_nothing_yet_is_not_an_error():
    data = insights.load(REAL)
    seen = findings.priced(data["experiments"])
    assert findings.progress(data).empty and seen.empty and findings.reveal(seen) == {} and findings.biggest_change({}) is None
    assert findings.compared(data["experiments"]).empty and findings.with_moods(seen, data["emotion_logs"]).empty


def test_old_database_gets_the_new_column(tmp_path):
    file = tmp_path / "old.db"
    with sqlite3.connect(file) as old:
        old.executescript(marketing.SCHEMA)
        old.execute("ALTER TABLE experiments DROP COLUMN detail")
        old.execute("INSERT INTO users (user_id, source, created_at) VALUES ('R-01', 'real', '2026')")
    old.close()
    for _ in range(2):
        with marketing.connect(file) as now:
            assert "detail" in {x[1] for x in now.execute("PRAGMA table_info(experiments)")} and now.execute("SELECT COUNT(*) FROM users").fetchone() == (1,)


# ---------- 名單和評分的記錄 ----------

def test_plan_survives_and_is_cleared_for_the_next_person(guest):  # noqa: F811
    visitor.save_plan({"A": [1], "B": [1, 2]}, [2, 1])
    visitor.pause(), visitor.resume()
    assert visitor.plan() == {"arms": {"A": [1], "B": [1, 2]}, "homes": [2, 1]}
    visitor.next_person()
    assert visitor.plan() is None
    visitor.agree()
    paths.VISITOR_FILE.write_text(json.dumps({"status": "yes", "user_id": "R-02", "plan": {"arms": {"A": ["x"]}, "homes": [1]}}), encoding="utf-8")
    assert visitor.plan() is None


def test_a_home_chosen_twice_is_kept_for_both_and_never_doubled(guest):  # noqa: F811
    for liking in (2, 4):
        visitor.recommended(1, 7, liking, True, ["A", "B"], {"of": 5})
    assert rows("SELECT arm, liking, would_save FROM experiments") == [("A", 4, 1), ("B", 4, 1)] and visitor.summary()["ratings"] == 1


# ---------- 前台 ----------

@pytest.fixture
def many(db):  # noqa: F811
    """30 間可以推薦的房源。"""
    pics = json.dumps([f"https://img1.591.com.tw/house/{i}.jpg" for i in range(4)])
    new = [listing(100 + i, rent=12000 + 100 * i, images=pics.replace("house/", f"house/{i}-"), lat=25.03 + i / 1000) for i in range(30)]
    with sqlite3.connect(db) as conn:
        pd.DataFrame(new).to_sql("listings", conn, index=False, if_exists="append")
        pd.DataFrame([(100 + i, 14000.0, 12500, 15500) for i in range(30)], columns=["id", "predicted_rent", "rent_low", "rent_high"]).to_sql("predictions", conn, index=False, if_exists="append")
    conn.close()


def toured(count=6):
    for i in range(count):
        for stage in findings.STAGES:
            visitor.priced(stage, i + 1, 100 + i, 4, True if stage == "fair_rent" else None)


def test_flow_points_to_the_next_step(many, guest):  # noqa: F811
    here = lambda at: next(b for b in at.button if b.key == "flow_go").label
    at = open_app(page="try")
    assert "已完成 0／3" in page(at) and here(at) == "開始挑戰"
    run = visitor.explore_start({"kind": "獨立套房", "budget": 15000, "districts": [], "says": ["rent", "lift"]}, False)
    assert here(open_app(page="try")) == "開始挑戰"          # 中途離開不算玩完
    visitor.explore_update(run, done=True)
    assert here(open_app(page="rate")) == "去找房"            # 還沒找房就直接打開評分，會回到流程
    for n in range(100, 105):
        visitor.log("click", n, 12000)
    at = open_app(page="try")
    assert "已完成" in page(at) and "已完成，看過 5 間" in page(at) and here(at) == "開始評分"
    likes = trial.wishes()
    assert likes["budget"] == 15000 and likes["kinds"] == ["獨立套房"] and likes["needs"] == ["電梯"] and likes["max_walk_m"] is None


def test_people_who_used_the_older_tour_can_go_on(many, guest):  # noqa: F811
    toured()
    assert next(b for b in open_app(page="try").button if b.key == "flow_go").label == "去找房" and trial.wishes() == visitor.likes()


def test_flow_needs_consent(many):
    assert "請先查看說明" in page(open_app(page="try")) and "請先查看說明" in page(open_app(page="rate"))
    visitor.agree(), visitor.pause()
    press(open_app(page="rate"), "again")
    assert visitor.on()


def test_rating_hides_the_method_remembers_the_place_and_ends_with_results(many, guest):  # noqa: F811
    for n in range(100, 105):
        visitor.log("click", n, 12000)
    toured()
    at = open_app(page="rate")
    order = visitor.plan()["homes"]
    assert not set(order) & set(range(100, 106)) and set(visitor.plan()["arms"]) == {"A", "B"}
    for i, number in enumerate(order):
        assert f"第 {i + 1} 間，共 {len(order)} 間" in page(at) and not any(x in page(at) for x, _ in findings.NAMES.values())
        assert next(b for b in at.button if b.key == "trial_next").disabled
        next(x for x in at.segmented_control if x.key == f"like_pick_{number}").set_value("喜歡").run()
        if i == 1:
            at = press(at, "trial_next")
            at = open_app(page="rate")                  # 重新整理，接著同一份名單
            assert visitor.plan()["homes"] == order
        else:
            press(at, "trial_next")
    assert "平均評分相同" in page(at) and "A・條件篩選" in page(at) and "只比較前兩種" in page(at)
    assert findings.progress(insights.load(REAL))["done"].all() and rows("SELECT MIN(position), MAX(position) FROM experiments WHERE experiment = 'recommend'") == [(1, len(order))]
    assert "三步都完成了" in page(open_app(page="try"))


@pytest.mark.parametrize("scores, said", [({"A": 3, "B": 4, "C": 3.5}, "這次你給「B・條件＋偏好與行為」的平均分數較高"), ({"A": 4, "B": 4}, "這次幾種推薦的平均評分相同"), ({"A": 1, "B": 4, "C": 4}, "這次你給「B・條件＋偏好與行為」和「C・B＋照片階段表情」的平均分數較高")])
def test_result_headline(scores, said):
    assert trial.headline(scores) == said


# ---------- 後台 ----------

def test_real_pages_show_results(ready):  # noqa: F811
    people.add(8, 1)
    import streamlit as st
    st.cache_data.clear()
    said = text(visit("overview", source="真人"))
    assert "8 位體驗者，8 位完成三個步驟" in said and "6 間，只比較 A 和 B" in said
    assert "開價高於預估範圍的房源，評分下降最多" in text(visit("mood")) and "42 次中有" in text(visit("mood"))
    said = text(visit("trial"))
    assert "真人資料：7 位完成三種推薦的評分" in said and "另有 1 位沒有 C 的評分" in said


def test_few_people_get_no_conclusion(ready):  # noqa: F811
    people.add(2, 0)
    import streamlit as st
    st.cache_data.clear()
    assert "目前只有 2 位完成評分" in text(visit("trial")) and "目前資料不足" in text(visit("mood"))


# ---------- Gemini ----------

GROUP = {"cluster": 1, "人數": 537, "平均": {"平均瀏覽租金": 8947.0, "平均瀏覽坪數": 5.7, "平均瀏覽秒數": 39.0, "收藏比例": .133, "比較次數": 1.6, "到捷運步行公尺": 799.0, "租金預算": 9524.0, "看有電梯的比例": .107, "看有陽台的比例": .321, "看可養寵物的比例": .124},
         "和整體差幾個標準差": {"平均瀏覽租金": -1.1, "平均瀏覽坪數": -.9, "平均瀏覽秒數": -.6, "收藏比例": 0, "比較次數": -.1, "到捷運步行公尺": .4, "租金預算": -1.1, "看有電梯的比例": -.8, "看有陽台的比例": -.7, "看可養寵物的比例": -.1}}
ANSWER = strategy.AiStrategy(wants=["平均預算 9,524 元，租金是重點", "看的房源有 45% 有電梯", "他們多半是學生"], actions=["先推 9,524 元以內的房源", "把每月總支出寫清楚"], copy_text="把水電和管理費一次算給你看。")


def test_only_group_numbers_are_sent():
    said = strategy.build_input("低預算小坪數", GROUP, 1845)
    data = json.loads(said.split("\n", 1)[1].rsplit("\n", 1)[0])
    assert data["人數"] == "537 人，占 29%" and data["平均預算"] == "9,524 元" and data["和其他群比"] == "低預算小坪數、不挑電梯陽台、看得快、離捷運遠也看"
    assert "R-" not in said and "user" not in said


def test_sentences_with_wrong_numbers_or_guesses_are_dropped():
    out, dropped = strategy.check(ANSWER, strategy.build_input("低預算小坪數", GROUP, 1845))
    assert out == {"wants": [ANSWER.wants[0]], "actions": ANSWER.actions, "copy": ANSWER.copy_text} and dropped == 2
    for bad in ("九千五以內也有好房間", "全台最便宜", "5 分鐘找到房", ""):
        assert not strategy.fine(bad, strategy.build_input("x", GROUP, 1845))


@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.setattr(risk_ai, "CACHE_DB", tmp_path / "ai.db")
    monkeypatch.setattr(risk_ai, "api_key", lambda: "test")
    asked = []
    monkeypatch.setattr(risk_ai, "call_gemini", lambda prompt, key, **more: (asked.append(prompt) or ANSWER, "fake"))
    return asked


def test_page_asks_only_when_pressed_and_keeps_the_answer(ready, cache):  # noqa: F811
    at = visit("strategy")
    assert "尚未產生這一群的建議" in text(at) and "只送出模擬資料的族群統計數字" in text(at) and cache == []
    at.button(key="idea_make").click().run()
    assert not at.exception and len(cache) == 1 and ANSWER.copy_text in text(at) and "第 1 份" in text(at)
    assert ANSWER.copy_text in text(visit("strategy")) and len(cache) == 1            # 再打開是存好的，不重問
    at.button(key="idea_make").click().run()
    assert len(cache) == 2 and "第 2 份" in cache[1] and "第 2 份" in text(at)


def test_no_key_says_why(ready, cache, monkeypatch):  # noqa: F811
    monkeypatch.setattr(risk_ai, "api_key", lambda: None)
    at = visit("strategy")
    at.button(key="idea_make").click().run()
    assert "尚未設定 Gemini 金鑰" in at.warning[0].value and "尚未產生這一群的建議" in text(at)


def test_real_people_have_no_groups_to_advise(ready, cache):  # noqa: F811
    assert "請切換到「模擬」" in text(visit("strategy", source="真人"))


# ---------- 試測或正式研究 ----------

def stages(at):
    return page(at).count("目前為試測"), page(at).count("目前為正式研究"), page(at).count("是試測代號，請先換下一位")


def test_everyone_sees_whether_it_is_a_trial_run(many, monkeypatch):
    """同意視窗和流程頁會同時出現標示，不能互相衝突。"""
    monkeypatch.setattr(marketing, "FORMAL_FROM", "2999-01-03")
    paths.VISITOR_FILE.unlink(missing_ok=True)
    at = open_app(page="try")
    assert stages(at) == (2, 0, 0) and "2999 年 1 月 3 日開始" in page(at)
    visitor.agree()
    at = open_app(page="try")
    assert stages(at) == (1, 0, 0) and "代號 R-01 的紀錄只用來檢查流程" in page(at)
    assert stages(open_app()) == (0, 0, 0) and "代號 R-01（試測）" in page(open_app())


def test_a_trial_code_is_stopped_once_the_study_starts(many, monkeypatch):
    monkeypatch.setattr(marketing, "FORMAL_FROM", "2999-01-03")
    visitor.agree()
    monkeypatch.setattr(marketing, "FORMAL_FROM", "2000-01-01")
    for where in ({}, {"page": "try"}, {"page": "explore"}, {"page": "rate"}):         # 不管從哪裡進來都看得到，而且只有一個
        assert stages(open_app(**where)) == (0, 0, 1), where
    at = press(open_app(page="try"), "phase_swap")
    assert "換人後不能再用這個代號繼續" in page(at) and visitor.who() == "R-01"
    press(at, "swap_yes")
    assert visitor.status() == visitor.NEW and visitor.agree() == "R-02" and visitor.pilot() is False
    at = open_app(page="try")
    assert stages(at) == (0, 1, 0) and "代號 R-02（正式研究）" in page(open_app())
