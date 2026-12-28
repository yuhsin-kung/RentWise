"""活躍度分析：回推驗證不能偷看後來的資料，人數要對得起來，結論要跟著數字改。"""

import json
import shutil
import subprocess
from datetime import date

import pandas as pd
import pytest

from rentwise import activity, frame, market, marketing, paths, segments, simulate, store
from rentwise.marketing import KINDS

DEMO = paths.ROOT / "demo" / "demo.db"
node = pytest.mark.skipif(not shutil.which("node"), reason="沒有 node")
END = pd.Timestamp("2026-12-26")


def looks(**people):
    """{人: 幾天前看過房}。"""
    rows = [{"user_id": who, "at": END - pd.Timedelta(days=d) + pd.Timedelta(hours=20), "action": "view", "listing_id": 1, "rent": 9000, "seconds": 30.0, "detail": None} for who, days in people.items() for d in days]
    events = pd.DataFrame(rows)
    return {"events": events.assign(day=events["at"].dt.normalize()), "users": pd.DataFrame({"user_id": list(people), "budget": 12000.0, "max_walk_m": None, "needs": None})}


def test_looking_back_never_uses_what_came_later():
    d = looks(A=[31, 5], B=[31], C=[60], D=[3], E=[59, 30], Z=[0])            # D、Z 是後來才開始用的，退回那天還不存在
    got = activity.looking_back(d)
    assert (got["day"], got["until"], got["all"]) == ("2026-11-26", "2026-12-26", [4, 1, 25.0])
    assert got["types"] == [[0, 0, None], [3, 1, 33.3], [0, 0, None], [0, 0, None], [1, 0, 0.0]]
    assert got["levels"]["r"] == [[1, 0, 0.0], [0, 0, None], [0, 0, None], [0, 0, None], [3, 1, 33.3]]
    alone = activity.looking_back({**d, "events": d["events"][(d["events"]["day"] <= END - pd.Timedelta(days=30)) | (d["events"]["user_id"] == "Z")]})
    assert [r[0] for r in alone["types"]] == [r[0] for r in got["types"]] and alone["all"][1] == 0          # 拿掉後來的紀錄，當時的分類不變


@pytest.fixture(scope="module")
def world():
    fair = market.fair(store.load(DEMO))
    made = simulate.generate(marketing.homes(DEMO), 300, end=date(2026, 12, 26))
    events, users = pd.DataFrame(made["events"]), pd.DataFrame(made["users"])
    at = pd.to_datetime(events["at"])
    clusters = pd.DataFrame({"user_id": users["user_id"], "cluster": [1 + i % 2 for i in range(len(users))]}).iloc[:-10]
    return {"events": events.assign(at=at, day=at.dt.normalize()), "users": users, "customer_clusters": clusters}, fair[fair["kind"].isin(KINDS)].reset_index(drop=True)


def test_everyone_has_one_type(world):
    data, fair = world
    D = activity.build(data, fair, {1: ("甲", "#2b6cb0"), 2: ("乙", "#e39a2d")})
    json.dumps(D, allow_nan=False)
    assert D["n"] == sum(t[1] for t in D["types"]) == sum(map(sum, D["grid"])) == sum(D["levels"]["r"]) == sum(D["levels"]["f"]) == sum(D["levels"]["m"])
    assert all(sum(g["types"]) == g["n"] and g["short"] <= g["judged"] <= g["active"] for g in D["clans"]) and sum(g["n"] for g in D["clans"]) <= 290
    assert sum(r[0] for r in D["back"]["types"]) == D["back"]["all"][0] and all(sum(r[1] for r in v) == D["back"]["all"][1] for v in D["back"]["levels"].values())
    assert D["judged"] >= sum(g["judged"] for g in D["clans"])
    assert activity.build(data, fair, {})["clans"] == []


def test_enough_days_and_people(world):
    assert activity.enough(world[0])[0] == 90 and activity.enough(world[0])[1] == 300
    assert activity.enough({"events": pd.DataFrame(columns=["day", "user_id"])}) == (0, 0)


def test_nobody_active_searched(world):
    data, fair = world
    assert activity.short_of_homes(data, [], fair).empty


@pytest.fixture(scope="module")
def run(tmp_path_factory, world):
    folder = tmp_path_factory.mktemp("js")
    (folder / "page.mjs").write_text(frame.script("activity"), encoding="utf-8")
    (folder / "data.json").write_text(json.dumps(activity.build(*world, {})), encoding="utf-8")

    def go(code):
        text = f'import {{ readFileSync }} from "node:fs"; import {{ headline, advice, spread }} from "./page.mjs"; const D = JSON.parse(readFileSync("data.json", "utf8")); console.log(JSON.stringify({code}))'
        out = subprocess.run(["node", "--input-type=module", "-e", text], capture_output=True, text=True, encoding="utf-8", cwd=folder)
        assert not out.returncode, out.stderr
        return json.loads(out.stdout)
    return go


@node
def test_the_words_follow_the_numbers(run):
    types = json.dumps([[n, k, 1, 1] for n, k in zip(segments.SEGMENTS, (10, 16, 0, 24, 50))], ensure_ascii=False)
    back = '{...D.back, types: [[20, 15, 75], [20, 13, 65], [5, 1, 20], [5, 0, 0], [40, 1, 2.5]]}'
    said = run(f"headline({{...D, n: 100, types: {types}, back: {back}}})")
    assert said[0] == "模擬使用者中，26% 在最近 7 天內仍有看房"
    assert said[1] == "退回 30 天前驗證：當時最近 7 天內有看房的人，之後 30 天有 70% 再次看房；當時已經 30 天以上沒看的人，只有 2.5%。"
    assert "不等於流失" in said[2] and "模擬設定" in said[2]
    assert [r[0][0] for r in run(f"advice({{...D, types: {types}}})")] == [n for n in segments.SEGMENTS if n != "一週以上未看房"]          # 沒有人的類型不列
    assert run("spread([[100, 1, 10], [29, 1, 90], [30, 1, 40], [0, 0, null]])") == 30          # 人太少的級距不算


@node
def test_features_that_do_not_exist_are_not_promised(run):
    """新上架、降價紀錄和收藏提醒還沒有做進這個版本，不能寫成現有功能。"""
    now = " ".join(r[3] for r in run("advice(D)"))
    assert "找房健檢" in now and not any(w in now for w in ("新上架", "降價紀錄", "提醒"))


@node
def test_no_sales_talk(run):
    assert not any(w in json.dumps(run("advice(D)"), ensure_ascii=False) for w in ("廣告", "促銷", "高價值", "忠誠", "顧客", "成交"))
