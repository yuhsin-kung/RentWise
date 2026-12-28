"""使用者行為總覽：流程的先後、第一次收藏前看幾間、結果不足的搜尋，和寫出來的結論對不對。"""

import json
import shutil
import subprocess
from datetime import date

import numpy as np
import pandas as pd
import pytest

from rentwise import conditions, frame, insights, journey, market, marketing, paths, relax, simulate, store
from rentwise.marketing import KINDS

DEMO = paths.ROOT / "demo" / "demo.db"
node = pytest.mark.skipif(not shutil.which("node"), reason="沒有 node")


def log(*rows):
    out = pd.DataFrame(rows, columns=["session_id", "user_id", "at", "action", "listing_id"])
    at = pd.to_datetime("2026-12-26 " + out["at"])
    return out.assign(at=at, day=at.dt.normalize(), rent=9000.0, seconds=np.nan, detail=None)


def test_the_flow_follows_the_order_of_time():
    events = log((1, "A", "10:00", "search", None), (1, "A", "10:01", "click", 1), (1, "A", "10:02", "favorite", 1), (1, "A", "10:03", "compare", 1),
                 (2, "B", "10:00", "favorite", 1), (2, "B", "10:01", "search", None), (2, "B", "10:02", "click", 2),          # 先收藏才搜尋，收藏不算
                 (3, "C", "10:00", "click", 1), (3, "C", "10:01", "favorite", 1))                                            # 沒搜尋過
    assert journey.flow(events) == [2, 2, 1, 1, 0]


def test_homes_seen_before_the_first_save():
    events = log((1, "A", "10:00", "search", None), (1, "A", "10:01", "click", 1), (1, "A", "10:02", "click", 1), (1, "A", "10:03", "click", 2), (1, "A", "10:04", "favorite", 2),
                 (1, "A", "10:05", "click", 3), (1, "A", "10:06", "favorite", 3), (2, "B", "10:00", "click", 1), (3, "C", "10:00", "click", 1), (3, "C", "10:01", "favorite", 1))
    got = journey.before_saving(events, {"A", "B"})
    assert got.to_dict("index") == {"A": {"homes": 2, "searches": 1, "visits": 1}}           # 重看不重複算，B 沒收藏，C 不是這段期間開始用的


def test_the_first_real_people_may_not_have_done_much(world):
    """真人測試剛開始時：沒有人搜尋、沒有人收藏，甚至只有搜尋。"""
    _, spot, fair = world
    users = pd.DataFrame({"user_id": ["A"], "max_walk_m": [None], "needs": [None], "budget": [None]})
    names = [n for n in relax.areas() if (fair["district"] == n).any()]
    for action, flow in (("click", [0] * 5), ("search", [1, 0, 0, 0, 0])):
        d = journey.build({"events": log((1, "A", "10:00", action, None if action == "search" else int(spot["id"].iloc[0]))), "users": users, "customer_clusters": pd.DataFrame(columns=["user_id", "cluster"])}, spot, fair, names, periods=["all"])["parts"]
        assert list(d) == ["0-all"]
        d = d["0-all"]
        assert d["flow"] == flow and d["first"]["n"] == 0 and d["seconds"] is None and d["trouble"]["of"] == flow[0]


USERS = pd.DataFrame({"user_id": ["A", "B"], "max_walk_m": [800, None], "needs": ['["電梯"]', None]})


def found(*rows):
    return journey.searches(pd.DataFrame([(u, pd.Timestamp("2026-12-26"), "search", json.dumps(d, ensure_ascii=False)) for u, d in rows], columns=["user_id", "day", "action", "detail"]), USERS, relax.areas())


def test_searches_use_what_was_typed_then_the_preferences():
    got = found(("A", {"district": "大安區", "kind": "雅房", "max_rent": 9000}), ("A", {"district": "台北市", "walk_minutes": 5, "wants": "有陽台、可申請租補"}), ("B", {"words": True}))
    a, b, c = (got.iloc[i] for i in range(3))
    assert (a["areas"], a["kinds"], a["budget"], a["walk"], a["needs"], a["picked"]) == (("大安區",), ("雅房",), 9000, 800, ("has_elevator",), True)
    assert len(b["areas"]) == 12 and not b["picked"] and b["walk"] == 5 * journey.SPEED and b["needs"] == ("has_balcony", "has_elevator")
    assert len(c["areas"]) == len(relax.areas()) and c["kinds"] == tuple(KINDS) and np.isinf(c["budget"]) and np.isnan(c["walk"]) and c["needs"] == ()


@pytest.fixture(scope="module")
def world():
    fair = market.fair(store.load(DEMO))
    made = simulate.generate(marketing.homes(DEMO), 150, end=date(2026, 12, 26))
    events = pd.DataFrame(made["events"])
    at = pd.to_datetime(events["at"])
    users = pd.DataFrame(made["users"])
    clusters = pd.DataFrame({"user_id": users["user_id"], "cluster": 1 + np.arange(len(users)) % 2})
    return {"events": events.assign(at=at, day=at.dt.normalize()), "users": users, "customer_clusters": clusters}, marketing.homes(DEMO), fair[fair["kind"].isin(KINDS)].reset_index(drop=True)


def test_supply_matches_a_plain_count(world):
    """每次搜尋一間一間數，要和整批算的一樣。"""
    data, _, fair = world
    near = relax.areas()
    all_found = journey.searches(data["events"], data["users"], near)
    left = journey.supply(all_found, fair, near)
    assert left[["base", "station", "now"]].notna().all().all() and (left["now"] <= left["station"]).all() and (left["station"] <= left["base"]).all()
    for i, x in all_found.sample(40, random_state=1).iterrows():
        def count(areas=x["areas"], top=x["budget"], walk=x["walk"], needs=x["needs"]):
            ok = fair["district"].isin(areas) & fair["kind"].isin(x["kinds"]) & (fair["rent"] <= top) & (fair["walk_m"] <= walk)
            for c in needs:
                ok &= fair[c] == 1
            return int(ok.sum())
        got = left.loc[i]
        assert (got["now"], got[journey.RAISE], got[journey.STATION]) == (count(), count(top=x["budget"] * 1.1), int((fair["district"].isin(x["areas"]) & fair["kind"].isin(x["kinds"]) & (fair["rent"] <= x["budget"]) & np.logical_and.reduce([np.ones(len(fair), bool), *[(fair[c] == 1) for c in x["needs"]]])).sum()))
        assert got[journey.AREA] == count(areas=[*x["areas"], *near[x["areas"][0]][1]])
        for name, column in journey.NEEDS.items():
            if column in x["needs"]:
                assert got[journey.OFF[name]] == count(needs=[c for c in x["needs"] if c != column])
            else:
                assert np.isnan(got[journey.OFF[name]])


@pytest.fixture(scope="module")
def data(world):
    records, spot, fair = world
    shown = store.load(DEMO)
    return journey.build(records, spot, fair, [n for n in relax.areas() if (fair["district"] == n).any()], {1: "甲", 2: "乙"}) | {"market": {k: v for k, v in conditions.scenarios(market.fair(shown)).items() if k in ("all", "rows")}, "real": False}


def test_every_part_adds_up(data):
    whole = data["parts"]["0-all"]
    assert whole["people"] == 150 == data["parts"]["1-all"]["people"] + data["parts"]["2-all"]["people"] and whole["new"] == 150
    for d in data["parts"].values():
        t, f = d["trouble"], d["flow"]
        assert f == sorted(f, reverse=True) and f[0] <= d["people"] and sum(x[1] for x in d["first"]["bars"]) == d["first"]["n"] <= d["new"]
        assert sum(d["dviews"]) == d["views"] and np.array(d["hours"]).shape == (7, 12)
        assert t["none"] <= t["steps"][2] <= t["of"] and t["steps"] == sorted(t["steps"]) and all(x["of"] >= journey.PAIR_LEAST for x in t["rows"])
    assert len(data["parts"]["0-30"]["daily"]) == insights.DAYS and len(whole["daily"]) == data["days"]
    json.dumps(data, allow_nan=False)


@pytest.fixture(scope="module")
def run(tmp_path_factory, data):
    folder = tmp_path_factory.mktemp("js")
    (folder / "page.mjs").write_text(frame.script("overview"), encoding="utf-8")
    (folder / "data.json").write_text(json.dumps(data), encoding="utf-8")

    def go(code):
        text = f'import {{ readFileSync }} from "node:fs"; import {{ headline, advice, biggest }} from "./page.mjs"; const D = JSON.parse(readFileSync("data.json", "utf8")); console.log(JSON.stringify({code}))'
        out = subprocess.run(["node", "--input-type=module", "-e", text], capture_output=True, text=True, encoding="utf-8", cwd=folder)
        assert not out.returncode, out.stderr
        return json.loads(out.stdout)
    return go


def one(**more):
    row = lambda name, share, of: {"name": name, "share": share, "done": 1, "more": 9, "of": of}
    return {"people": 100, "flow": [100, 100, 80, 60, 20], "first": {"n": 80, "homes": 4.5}, "trouble": {"of": 1000, "steps": [170, 260, 450], "none": 5, "rows": [row("不限開伙", 90, 30), row("不限電梯", 72, 200)]}} | more


@node
def test_the_words_follow_the_numbers(run):
    say = lambda d, real="false", period="30": run(f"headline({{...D, days: 90, real: {real}}}, {json.dumps(d)}, '{period}')")
    assert say(one()) == ["近 30 天內，80% 的模擬使用者曾收藏房源", "在這段期間開始使用並完成收藏的 80 人當中，第一次收藏時，瀏覽過的房源數中位數為 4.5 間。",
                          "把搜尋條件放到目前的真實房源計算，17% 的搜尋不到 12 間；加上捷運和設備偏好後，增加為 45%。放寬條件時以「不限電梯」最有效，適用的搜尋中有 72% 可以達到 12 間。"]        # 開伙只有 30 次適用，不拿來當結論
    nobody = one(first={"n": 0, "homes": None}, flow=[5, 5, 0, 0, 0], people=5, trouble={"of": 0, "steps": [0, 0, 0], "none": 0, "rows": []})
    assert say(nobody, "true", "all") == ["研究期間內，還沒有體驗者從搜尋走到收藏", "目前沒有搜尋紀錄，無法計算找房困難。"]
    late = say(one(first={"n": 0, "homes": None}), period="all")             # 收藏的都是更早開始用的人
    assert late[0] == "近 90 天內，80% 的模擬使用者曾收藏房源" and len(late) == 2
    assert run("biggest([100, 90, 40, 39, 0])") == [1, 50]


@node
def test_advice_needs_evidence(run):
    got = run(f"advice(D, {json.dumps(one())})")
    assert len(got) == 3 and all(len(x) == 4 for x in got) and "不限電梯" in got[0][0] and "加入比較" in got[2][0] and "減少 40 人" in got[2][0]
    assert run(f"advice(D, {json.dumps(one(flow=[5] * 5, first={'n': 0, 'homes': None}, trouble={'of': 9, 'steps': [0, 0, 0], 'none': 0, 'rows': []}))})") == []
    assert not any(w in json.dumps(got, ensure_ascii=False) for w in ("廣告", "促銷", "房東", "成交"))

