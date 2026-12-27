"""租屋偏好探索「你有多懂租？」：出題、報告、記錄、鏡頭。"""
import json
import random
import shutil
import subprocess
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from rentwise import emotion, explore, explore_page, marketing, paths, relax, store, suggest, visitor
from tests.test_app import db, open_app, page  # noqa: F401
from tests.test_study import guest, rows  # noqa: F401

NEEDS = {"kind": "獨立套房", "budget": 15000, "districts": [], "says": ["rent", "walk"]}


def raw(count=900, seed=5):
    """各種條件都有的虛構房源，欄位和 store.ready 一樣。"""
    r = np.random.default_rng(seed)
    rent = r.integers(14, 46, count) * 500
    fair = (rent * r.choice([.8, 1, 1.25], count)).round()
    return pd.DataFrame({"id": range(1, count + 1), "title": "套房", "description": "", "rent": rent, "predicted_rent": fair, "rent_low": fair * .9, "rent_high": fair * 1.1, "social_housing": None,
                         "images": [json.dumps([f"https://img1.591.com.tw/house/{i}-{k}.jpg" for k in range(4)]) for i in range(count)], "lat": 25 + np.arange(count) / 1e4, "lng": 121.5, "kind": "獨立套房",
                         "district": r.choice(["信義區", "大安區", "板橋區"], count), "city": "台北市", "ping": r.integers(5, 13, count).astype(float), "walk_m": r.integers(1, 20, count) * 80.0, "has_elevator": r.integers(0, 2, count), "has_balcony": r.integers(0, 2, count),
                         "can_pet": 0, "can_subsidy": 1, "floor_no": r.integers(1, 9, count).astype(float), "total_floor": 9.0, "floor": "4F", "is_rooftop_addition": 0, "is_basement": 0})


@pytest.fixture(scope="module")
def pool():
    return explore.ready(raw())


@pytest.fixture(scope="module")
def homes(pool):
    return pool.set_index("id", drop=False)


def played(pool, homes, rng, needs=NEEDS, choose=None, want=None):
    S = explore.new() | {"needs": needs}
    explore.begin(S, pool, set(), rng)
    S["answers"] = [{"id": n, "like": rng.randrange(3), "guess": int(homes.loc[n, "rent"]), "want": rng.randrange(3) if want is None else want} for n in S["homes"]]
    while p := explore.ask(S, pool, rng):
        explore.choose(S, choose(p) if choose else rng.randrange(2))
    return S


def prefer(key, otherwise=None):
    """每次問到 key 就選它，其他題選 otherwise 或第一間。"""
    return lambda p: p["wins"].index(key) if key in p["wins"] else p["wins"].index(otherwise) if otherwise in p["wins"] else 0


# ---------- 出題 ----------

def test_two_homes_of_each_price_band(pool, homes):
    for seed in range(10):
        S = explore.new() | {"needs": NEEDS}
        explore.begin(S, pool, {1, 2, 3}, random.Random(seed))
        bands = [explore.band(homes.loc[n]) for n in S["homes"]]
        assert sorted(bands) == ["high"] * 2 + ["low"] * 2 + ["near"] * 2 and len(set(S["homes"])) == 6 and not {1, 2, 3} & S["used"] - {1, 2, 3}
        assert not {1, 2, 3} & set(S["homes"])


def test_questions_isolate_two_things_and_respect_the_budget(pool, homes):
    over = 0
    for seed in range(25):
        S = played(pool, homes, random.Random(seed))
        assert len(S["pairs"]) == 6
        for i, p in enumerate(S["pairs"]):
            a, b = (homes.loc[n] for n in p["homes"])
            other = {"rent", "ping", "walk", "lift"} - set(p["type"])
            assert a["balc"] == b["balc"]
            if "rent" in other:
                assert abs(a["rent"] / b["rent"] - 1) < .07
            if "lift" in other:
                assert a["lift"] == b["lift"]
            if "lift" in p["type"]:                     # 比電梯一定有樓層，而且差不多高
                assert min(a["floor_no"], b["floor_no"]) >= 3 and abs(a["floor_no"] - b["floor_no"]) <= 1
            dearer = max(a["rent"], b["rent"])
            assert dearer > 15000 >= min(a["rent"], b["rent"]) if p["over"] else dearer <= 15000
            assert not p["over"] or i == 5               # 超出預算的只在最後一題
            over += p["over"]
    assert over


def test_balcony_is_never_a_question():
    assert not any("balc" in t for t in explore.TYPES) and "balc" not in explore.CHOSE


def test_paying_more_inside_the_budget_leads_to_the_limit_question(pool, homes):
    S = played(pool, homes, random.Random(2), choose=lambda p: p["wins"].index("rent") if p["over"] else prefer("walk", "rent")(p))
    assert S["pairs"][-1]["over"] and S["pairs"][-1]["type"] == ["rent", "walk"]
    r = explore.report(S, homes)
    assert r["title"] == "你願意在月租上限內多付一些，換取更近的捷運站" and "超過 15,000 元時，你選了租金較低的房源" in r["why"]
    assert next(x for x in r["chosen"] if x["name"] == "租金")["won"] == sum(p["win"] == "rent" for p in S["picks"] if not p["over"])       # 超出預算的不混進來


def test_going_over_the_budget_is_reported_with_the_amount(pool, homes):
    S = played(pool, homes, random.Random(2), choose=prefer("walk", "rent"))
    r = explore.report(S, homes)
    assert r["title"] == "有一題超出月租上限，你仍選了離捷運站較近的房源" and "月租上限仍維持 15,000 元" in r["why"] and r["rows"][0]["value"] == "15,000 元以下"


def test_a_stated_need_that_loses_is_asked_again(pool, homes):
    needs = NEEDS | {"says": ["lift", "ping"]}
    S = played(pool, homes, random.Random(4), needs, lambda p: p["wins"].index("rent") if "rent" in p["wins"] else p["wins"].index("ping") if "ping" in p["wins"] else 0)
    assert S["pairs"][-1]["again"] and not S["pairs"][-1]["over"]


def test_swapping_keeps_the_price_band(pool, homes):
    for want in ("high", "low", "near"):
        old = next(int(n) for n in pool["id"] if explore.band(homes.loc[n]) == want)
        new = explore.another(pool, NEEDS, {old}, old, random.Random(1))
        assert new != old and explore.band(homes.loc[new]) == want
    assert explore.another(pool, NEEDS, set(pool["id"]), 1, random.Random(1)) is None


def test_few_homes_give_fewer_questions(pool):
    S = explore.new() | {"needs": NEEDS}
    explore.begin(S, pool.head(3), set(), random.Random(1))
    assert len(S["homes"]) <= 3
    explore.begin(S, pool.head(0), set(), random.Random(1))
    assert S["homes"] == [] and S["pairs"] == [] and explore.ask(S, pool.head(0)) is None


@pytest.mark.parametrize("bad", [{}, {"kind": "別墅"}, {"budget": 1}, {"budget": "15000"}, {"budget": float("nan")}, {"says": ["rent"]}, {"says": None}, {"districts": "信義區"}])
def test_bad_needs_are_refused(bad):
    assert explore.clean(NEEDS)["says"] == ["rent", "walk"]
    assert explore.clean((NEEDS | bad) if bad else {}) is None


# ---------- 報告 ----------

def pick(win, lose, over=False, home=1, homes=(1, 2)):
    return {"type": [win or "rent", lose or "walk"], "win": win, "lose": lose, "home": home if win else None, "homes": list(homes), "over": over, "again": False}


def test_one_answer_is_only_a_record():
    t = explore.tally([pick("walk", "rent")])
    assert not any(explore.leaning(x) for x in t.values()) and explore.maybe(NEEDS, t) == []
    assert explore.headline(NEEDS, t, None, True)[0] == "你會依情況取捨不同條件"


def test_repeated_answers_become_a_question_not_a_conclusion(pool, homes):
    t = explore.tally([pick("ping", "rent"), pick("ping", "walk"), pick("rent", "walk")])
    assert [(k, lean) for k, lean, _ in explore.maybe(NEEDS, t)] == [("walk", "rarely"), ("ping", "often")]
    marks = {r["key"]: r["mark"] for r in explore.settings(NEEDS, [pick("ping", "walk")], [], homes)}
    assert marks["ping"] == relax.FREE and marks["walk"] == relax.KEEP and marks["rent"] == relax.LOCK             # 本人確認前，選出來的不會自己變成條件


def test_random_answers_never_set_a_condition(pool, homes):
    for seed in range(40):
        S = played(pool, homes, random.Random(seed))
        for r in explore.report(S, homes)["rows"]:
            assert (r["mark"] == relax.FREE) == (r["key"] not in {"rent", "kind", "place", *NEEDS["says"]})


def test_nothing_chosen_still_makes_a_report(pool, homes):
    S = played(pool, homes, random.Random(1), choose=lambda p: None, want=0)
    r = explore.report(S, homes)
    assert r["title"] == "這次還看不出你的租屋偏好" and next(x for x in r["rows"] if x["key"] == "walk")["value"] == "步行 10 分鐘內" and not r["maybe"]


def test_balcony_is_explained_instead_of_counted(pool, homes):
    S = played(pool, homes, random.Random(1), NEEDS | {"says": ["rent", "balc"]})
    r = explore.report(S, homes)
    assert "不代表沒有" in next(x for x in r["chosen"] if x["name"] == "陽台")["text"] and r["rows"][-1]["mark"] == relax.KEEP


def test_numbers_say_where_they_come_from(homes):
    ids = [int(x) for x in homes["id"][:3]]
    known = homes.copy()
    known.loc[ids, ["ping", "walk"]] = [[6, 4], [9, 7], [12, 12]]
    got = {r["key"]: r for r in explore.settings(NEEDS, [pick("walk", "rent", home=n) for n in ids], [], known)}
    assert (got["ping"]["value"], got["walk"]["value"]) == ("8 坪以上", "步行 10 分鐘內") and "坪數中位數為 9 坪" in got["ping"]["why"] and "你選擇的 3 間" in got["walk"]["why"]


def test_guessing_words():
    homes = [{"rent": 10000}] * 6
    say = lambda *guesses: explore.gut(homes, [{"guess": g, "like": 2, "want": 0} for g in guesses])
    assert [say(*[g] * 6)["title"] for g in (10000, 7000, 13000)] == ["你的猜價和多數開價相近", "多數房源的開價高於你的預期", "多數房源的開價低於你的預期"]
    mixed = say(10000, 7000, 13000, 7000, 13000, 10000)
    assert mixed["title"] == "你的猜價和開價互有高低" and [x for _, x in mixed["rows"]] == ["2 間", "2 間", "2 間", "約 2,000 元"] and "有 6 間房源的照片你原本喜歡" in mixed["minds"][0]
    assert not any("預算" in x for x in json.dumps(mixed, ensure_ascii=False).split())             # 猜不準和付得起多少無關


def test_the_title_matches_what_was_said_and_chosen():
    t = explore.tally([pick("walk", "ping"), pick("walk", "rent"), pick("rent", "lift"), pick("ping", "lift"), pick("rent", "ping")])
    title, why = explore.headline(NEEDS, t, None, True)
    assert title == "你在找房時，特別重視交通便利性" and why.startswith("你一開始最重視租金和捷運距離。") and "有 2 題" in why
    assert explore.headline(NEEDS | {"says": ["rent", "ping"]}, t, None, True)[0] == "這次你優先考慮捷運距離"
    assert [explore.compared(k, t[k]) for k in ("walk", "rent", "lift")] == ["2 次比較中，都優先選擇離捷運站較近的房源。", "3 次比較中，有 2 次選擇租金較低的房源，另 1 次優先考慮了捷運距離。", "2 次比較中，分別優先考慮了租金和室內空間。"]


def test_results_are_only_sorted_by_what_was_said():
    """沒說坪數重要，就不會自己從大坪數排起。"""
    sort = lambda *says: explore.order({"says": list(says)})[0]
    assert (sort("rent", "walk"), sort("ping", "lift"), sort("walk", "lift")) == ("租金由低到高", "坪數由大到小", store.FULLEST) and set(explore.SORTS) <= set(store.SORTS)


def test_recall_takes_the_biggest_change_and_a_random_one():
    S = {"answers": [0] * 6}
    for seed in range(20):
        got = explore.moments(S, {0: 11, 3: 40, 5: 20}, random.Random(seed))
        assert {"at": 3, "why": "change"} in got and len({x["at"] for x in got}) == 2 and sorted(x["why"] for x in got) == ["change", "random"]
    for nothing in ({}, {0: 1.0, 3: 9.9}):                  # 沒讀到，或沒有明顯變化
        assert [x["why"] for x in explore.moments(S, nothing, random.Random(1))] == ["random", "random"]


def node(name, *args):
    """跑 explore.js 裡的一個函式。"""
    code = f"import {{ {name} }} from {json.dumps((paths.ROOT / 'assets/explore/explore.js').as_uri())}; console.log({name}(...{json.dumps(args)}))"
    return subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, encoding="utf-8").stdout.strip()


@pytest.mark.skipif(not shutil.which("node"), reason="沒有 node")
def test_the_advice_only_names_conditions_that_are_on(homes):
    rows = explore.settings(NEEDS | {"districts": ["信義區", "大安區"]}, [pick("walk", "rent")], [], homes)
    said, mark = node("advice", rows), {x["key"]: x for x in rows}
    assert said.startswith("建議先在信義區、大安區找月租 15,000 元以下、步行 ") and said.endswith("可抵達捷運站的獨立套房。") and "電梯" not in said
    assert mark["lift"]["mark"] == 0 and mark["lift"]["off"] == "目前不限制是否有電梯。" and "want" not in node("link", rows, "租金由低到高")
    mark["lift"]["mark"], mark["rent"]["mark"] = 2, 0
    assert "有電梯的獨立套房" in node("advice", rows) and "15,000" not in node("advice", rows) and "want=" in node("link", rows, "租金由低到高") and "rent=" not in node("link", rows, "x")
    assert node("advice", [x | {"mark": 0} for x in rows]) == "目前沒有設定條件，會列出全部房源。"


@pytest.mark.skipif(not shutil.which("node"), reason="沒有 node")
def test_the_link_matches_the_health_check(pool, homes):
    """套用的網址要讓找房健檢讀到同樣的條件和重要程度。"""
    S = played(pool, homes, random.Random(3), NEEDS | {"districts": ["信義區", "大安區"], "says": ["lift", "balc"]})
    r = explore.report(S, homes)
    for row in r["rows"]:
        row["mark"] = row["mark"] or 1
    out = node("link", r["rows"], r["sort"])
    from urllib.parse import parse_qs
    params = parse_qs(out.removeprefix("?"))
    df = raw().assign(**{c: None for c in ("only_for", "road", "roommates", "monthly", "walk_station", "can_cook", "has_washer", "has_window", "below_market", "near_metro", "above_market", "commute")})
    found = relax.conditions(df, params)
    assert [c.name for c in found] == [{"月租上限": "每月租金", "搜尋地區": "地點", "最低坪數": "坪數", "捷運距離": "走到捷運"}.get(x["name"], x["name"]) for x in r["rows"]] and [c.levels[0].text for c in found][:2] == ["15,000 元以下", "獨立套房"]
    assert relax.importance(found, params["pick"][0]) == [x["mark"] for x in r["rows"]] and params["sort"] == [r["sort"]]


# ---------- 畫面和記錄 ----------

@pytest.fixture
def state(monkeypatch):
    kept = {}
    monkeypatch.setattr(explore_page.st, "session_state", kept)
    return kept


class Player:
    """不開瀏覽器，直接把動作送進 act。"""
    def __init__(self, state, pool, homes, camera=False):
        self.state, self.pool, self.homes = state, pool, homes
        state["explore"] = explore.new()

    @property
    def S(self):
        return self.state["explore"]

    def send(self, value=None, do="go", turn=None):
        explore_page.act(self.S, {"turn": self.S["turn"] if turn is None else turn, "do": do, "value": value}, self.pool, self.homes)
        return explore_page.view(self.S, self.homes, self.pool)

    def six(self, before=lambda stage, i: None):
        for i in range(6):
            before("look", i), self.send(2)
            before("guess", i), self.send(12000)
            before("reveal", i), self.send(i % 3)


def test_a_whole_run_is_recorded_apart_from_the_older_experiment(pool, homes, guest, state, monkeypatch):  # noqa: F811
    monkeypatch.setattr(explore_page, "can_watch", lambda: True)
    p = Player(state, pool, homes)
    p.send()
    assert p.send(NEEDS)["stage"] == "consent"
    p.send(False), p.six()
    for _ in range(6):
        p.send(0)
    assert p.S["stage"] == "report"
    p.send({"fits": 4, "marks": {"rent": 1, "bad": 2, "walk": 9}, "confirmed": {"ping": True, "x": True}, "applied": True}, do="note")
    assert rows("SELECT camera, finished_at IS NOT NULL, applied_at IS NOT NULL, fits, marks, confirmed FROM explore_runs") == [(0, 1, 1, 4, '{"rent": 1}', '{"ping": true}')]
    assert rows("SELECT COUNT(*), MIN(guess), MAX(position) FROM explore_homes") == [(6, 12000, 6)] and rows("SELECT COUNT(*) FROM explore_duels WHERE won IS NOT NULL") == [(6,)]
    assert rows("SELECT COUNT(*) FROM experiments") == [(0,)] and rows("SELECT COUNT(*) FROM explore_moods") == [(0,)]
    assert visitor.explored()["budget"] == 15000 and len(visitor.seen()) >= 16 and visitor.summary()["explored"] == 1
    p.send(do="again")
    assert p.S["stage"] == "needs" and p.S["needs"]["says"] == ["rent", "walk"]
    visitor.forget()
    assert all(rows(f"SELECT COUNT(*) FROM {t}") == [(0,)] for t in ("explore_runs", "explore_homes", "explore_duels", "explore_moods"))


def test_the_rent_is_not_sent_before_the_reveal(pool, homes, state):
    p = Player(state, pool, homes)
    p.send()
    sent = p.send(NEEDS)
    assert sent["stage"] == "look" and not sent["facts"]                  # 沒參加研究就不問鏡頭
    for data in (sent, p.send(1)):
        assert not {"rent", "fair", "low", "high"} & set(data) and f"{homes.loc[p.S['homes'][0], 'rent']:,}" not in json.dumps(data, ensure_ascii=False)
    assert p.send(9000)["rent"] == homes.loc[p.S["homes"][0], "rent"]


def test_clicks_that_do_not_belong_here_are_ignored(pool, homes, state):
    p = Player(state, pool, homes)
    p.send()
    p.send(NEEDS)
    turn = p.S["turn"]
    p.send(1)
    p.send(1, turn=turn)                                  # 連按兩下
    assert p.S["stage"] == "guess"
    for bad in (None, "9000", 1, 10 ** 9, float("nan"), True):
        p.send(bad)
    assert p.S["stage"] == "guess"
    explore_page.act(p.S, None, pool, homes), explore_page.act(p.S, "x", pool, homes)


def test_not_taking_part_leaves_no_trace(pool, homes, state):
    p = Player(state, pool, homes)
    p.send(), p.send(NEEDS), p.six()
    for _ in range(6):
        p.send(None)
    assert p.S["stage"] == "report" and not paths.MARKETING_DB.exists()


def test_camera_keeps_each_part_and_never_changes_the_report(pool, homes, guest, state, monkeypatch):  # noqa: F811
    monkeypatch.setattr(explore_page, "can_watch", lambda: True)
    p, watch = Player(state, pool, homes), emotion.Watch()
    state["watch"] = watch
    only = lambda name: np.eye(7)[emotion.LABELS.index(name)]
    p.send(), p.send(NEEDS)
    assert p.send(True)["stage"] == "usual"
    explore_page.go(p.S, "look")
    clock = iter(range(100, 10 ** 6, 100))

    def show(stage, i):
        at = next(clock)
        assert watch.part == f"explore:{i}:{stage}"
        for k in range(10):
            watch.add(only("驚訝" if stage == "reveal" and i == 4 else "平靜"), at=at + k * .2)
    p.six(show)
    assert watch.part is None and p.S["join"] is False           # 六間看完就不再讀
    assert rows("SELECT stage, COUNT(*) FROM explore_moods GROUP BY stage ORDER BY stage") == [("guess", 6), ("photo", 6), ("reveal", 6)]
    for _ in range(6):
        p.send(0)
    assert p.S["stage"] == "recall" and {"at": 4, "why": "change"} in p.S["recall"]
    shown = explore_page.view(p.S, homes, pool)
    assert "why" not in shown and not any(x in json.dumps(shown, ensure_ascii=False) for x in emotion.LABELS)          # 不說為什麼抽到，也不貼表情標籤
    for _ in range(2):
        last = p.send("覺得很意外" if p.S["recall"][p.S["at"]]["why"] == "change" else None)
    f = homes.loc[p.S["homes"][4]]
    assert last["camera"] == {"kind": "change", "count": 6, "stopped": False, "photo": last["camera"]["photo"], "where": f"{f['district']}獨立套房", "guess": 12000, "rent": f["rent"], "feel": "覺得很意外"} and last["camera"]["photo"]
    assert not any(x in json.dumps(last["camera"], ensure_ascii=False) for x in emotion.LABELS)
    assert sorted(rows("SELECT recall, recall_why FROM explore_homes WHERE recall_why IS NOT NULL"), key=str)[0][1] in ("change", "random") and rows("SELECT COUNT(*) FROM explore_homes WHERE recall_why = 'change' AND position = 5") == [(1,)]
    assert explore.report(p.S | {"moods": {}}, homes) == p.S["report"]


def test_turning_the_camera_off_midway_keeps_the_game(pool, homes, guest, state, monkeypatch):  # noqa: F811
    monkeypatch.setattr(explore_page, "can_watch", lambda: True)
    p = Player(state, pool, homes)
    state["watch"] = emotion.Watch()
    p.send(), p.send(NEEDS), p.send(True)
    explore_page.close_camera(p.S)
    assert p.S["stage"] == "look" and state["watch"].part is None
    p.six()
    assert p.S["stage"] == "duel"
    while p.S["stage"] == "duel":
        p.send(0)
    p.send(None)
    assert p.send(None)["camera"] == {"kind": "none", "count": 0, "stopped": True}


def test_a_steady_face_is_reported_as_no_clear_change(pool, homes):
    S = played(pool, homes, random.Random(1)) | {"asked_camera": True}
    S["recall"] = explore.moments(S, {i: 4 for i in range(6)}, random.Random(1))
    assert explore.camera(S, homes, {0: 4, 2: 1}) == {"kind": "flat", "count": 2, "stopped": False} and explore.camera(S | {"asked_camera": False}, homes, {}) is None


# ---------- 推薦 ----------

def test_choices_feed_the_second_way_and_moods_only_the_third(guest):  # noqa: F811
    run = visitor.explore_start(NEEDS, True)
    for i, want in enumerate((2, 1, 0)):
        visitor.explore_add("explore_homes", run, position=i + 1, listing_id=10 + i, rent=1, fair=1, low=1, high=1, liked=1, guess=1, want=want)
    visitor.explore_add("explore_duels", run, position=1, first="rent", second="walk", left_id=20, right_id=21, won="rent", picked=20, over_budget=0, again=0)
    visitor.explore_felt(run, "photo", {"shares": np.eye(7)[3], "seconds": 3, "reads": 9}, 12)
    visitor.log("click", 12, 1)
    assert suggest.interest(visitor.records()) == {10: 3, 11: 1, 20: 1}             # 看過但不考慮的不算


def test_kind_is_one_of_the_conditions_for_every_way():
    df = pd.DataFrame({"rent": [9000, 9000], "kind": ["雅房", "獨立套房"], "district": "信義區", "walk_m": 100.0})
    likes = {"budget": 10000, "kinds": ["獨立套房"], "districts": [], "max_walk_m": None, "needs": []}
    assert list(suggest.levels(df, likes)[0]) == [False, True] and list(suggest.levels(df, likes | {"kinds": None})[0]) == [True, True]


# ---------- 網站 ----------

def test_page_opens_and_the_recommend_page_links_to_it(db):  # noqa: F811
    assert "?page=explore" in page(open_app(page="match"))
    at = open_app(page="explore")
    assert not at.exception and "房源來自" in page(at)


def test_public_site_plays_without_recording(db, monkeypatch):  # noqa: F811
    monkeypatch.setattr(paths, "DEMO", True)
    assert not explore_page.can_watch() and not open_app(page="explore").exception
    assert not paths.MARKETING_DB.exists()


def test_public_homes_can_be_played(monkeypatch):
    """公開版的示範照片來自 Unsplash，每間也比較少張。"""
    df = raw().assign(images=[json.dumps([f"https://images.unsplash.com/photo-{i}-{k}" for k in range(3)]) for i in range(900)])
    assert explore.ready(df).empty
    monkeypatch.setattr(paths, "DEMO", True)
    S = explore.new() | {"needs": NEEDS}
    explore.begin(S, explore.ready(df), set(), random.Random(1))
    assert len(S["homes"]) == 6 and len(S["pairs"]) == 5
