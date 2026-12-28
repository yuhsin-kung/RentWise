"""市場條件分析：Python 準備的數字、瀏覽器裡的計算和寫出來的結論對不對，四種資料的人數會不會混在一起。"""

import json
import shutil
import sqlite3
from contextlib import closing
import subprocess

import pandas as pd
import pytest

from rentwise import conditions, frame, market, marketing, paths, relax, store
from rentwise.marketing import KINDS, PILOT, REAL, SIMULATED
from rentwise.walk import SPEED

DEMO = paths.ROOT / "demo" / "demo.db"
node = pytest.mark.skipif(not shutil.which("node"), reason="沒有 node")
START = {"budget": 15000, "kinds": [1, 2], "city": "all", "areas": [], "walk": 10, "lift": True, "balc": True}


@pytest.fixture(scope="module")
def shown():
    return store.load(DEMO)


@pytest.fixture(scope="module")
def data(shown):
    return conditions.build(shown, DEMO)


@pytest.fixture(scope="module")
def run(tmp_path_factory, data):
    """在 node 裡跑畫面用的同一份程式。D 是送去瀏覽器的資料。"""
    folder = tmp_path_factory.mktemp("js")
    (folder / "page.mjs").write_text(frame.script("conditions"), encoding="utf-8")
    (folder / "data.json").write_text(json.dumps(data), encoding="utf-8")

    def go(code):
        text = f'import {{ readFileSync }} from "node:fs"; import * as page from "./page.mjs"; const D = JSON.parse(readFileSync("data.json", "utf8")); const {{ pick, count, facts, headline, byArea, byPing }} = page; console.log(JSON.stringify({code}))'
        out = subprocess.run(["node", "--input-type=module", "-e", text], capture_output=True, text=True, encoding="utf-8", cwd=folder)
        assert not out.returncode, out.stderr
        return json.loads(out.stdout)
    return go


def expected(fair, m):
    """用 pandas 另外算一次。"""
    ok = (fair["rent"] <= m["budget"]) & fair["kind"].isin([KINDS[i] for i in m["kinds"]])
    if m["city"] in store.CITIES:
        ok &= fair["city"] == m["city"]
    if m["walk"]:
        ok &= fair["walk_m"] <= m["walk"] * SPEED
    if m["lift"]:
        ok &= fair["has_elevator"] == 1
    if m["balc"]:
        ok &= fair["has_balcony"] == 1
    return fair[ok]


@node
@pytest.mark.parametrize("more", [{}, {"lift": False}, {"walk": 0, "balc": False}, {"budget": 30000, "kinds": [0, 1, 2, 3], "walk": 5}, {"city": "新北市", "budget": 25000, "walk": 15}, {"kinds": [3], "budget": 40000, "lift": False, "walk": 0}])
def test_the_browser_counts_the_same_homes(run, shown, more):
    m = START | more
    assert run(f"count(D, {json.dumps(m)})") == len(expected(market.fair(shown), m))


@node
def test_areas_and_sizes(run, data, shown):
    fair, m = market.fair(shown), START | {"budget": 20000}
    got, names = run(f"byArea(D, {json.dumps(m)})"), [x["n"] for x in data["areas"]]
    rooms = fair[fair["kind"].isin(conditions.ROOMS)]
    assert got["of"] == [int((rooms["district"] == n).sum()) for n in names] and got["within"] == [int(((rooms["district"] == n) & (rooms["rent"] <= 20000)).sum()) for n in names]
    assert got["left"] == [int((expected(fair, m)["district"] == n).sum()) for n in names]
    for name, low, middle, high, n in run(f"byPing(D, {json.dumps(m)})"):
        ping = rooms[(rooms["district"] == name) & rooms["rent"].between(19000, 21000)]["ping"].dropna().round(1)
        assert n == len(ping) >= 30 and [low, middle, high] == pytest.approx(ping.quantile([.25, .5, .75]).tolist())


@node
def test_picked_areas_and_their_neighbours(run, data):
    i = next(i for i, x in enumerate(data["areas"]) if x["near"])
    m = START | {"city": "pick", "areas": [i], "walk": 0, "lift": False, "balc": False, "budget": 60000}
    f = run(f"facts(D, {json.dumps(m)})")
    near = next(x for x in f["opts"] if x["name"].startswith("加入相鄰"))
    assert sorted(near["to"]["areas"]) == sorted([i, *data["areas"][i]["near"]]) and near["now"] >= f["now"] == f["base"] and not f["extra"]
    assert [x["now"] for x in f["opts"]] == sorted((x["now"] for x in f["opts"]), reverse=True)


@node
def test_the_finding_follows_the_numbers(run):
    """結論不能寫死：放寬設備較多、加預算較多、一樣多、都沒有，各有一種說法。"""
    lift, walk = {"short": "電梯", "want": "電梯", "off": "電梯"}, {"short": "近捷運", "want": "捷運步行 10 分鐘內", "off": "捷運距離"}
    base = {"base": 100, "now": 10, "extra": [walk, lift], "opts": []}
    say = lambda best, rent, m=START, **more: run(f"headline(D, {json.dumps(m)}, {json.dumps(base | {'best': {'now': best, 'off': '電梯'}, 'rent': {'now': rent}} | more)})")
    assert say(50, 12) == ["雙北有 100 間符合預算的套房，但同時符合兩項條件的僅有 10 間", "若保留捷運步行 10 分鐘內的需求，取消電梯限制可增加 40 間房源。相較之下，每月提高 1,000 元預算只能增加 2 間。"]
    assert "提高 1,000 元預算不會增加房源" in say(50, 10)[1] and "可增加 20 間房源，比取消任何一項" in say(12, 30)[1]
    assert "預算相同" in say(12, 12)[1] and "都不會增加房源" in say(10, 10)[1]
    assert "其中符合這項條件的有 90 間" in say(95, 92, now=90, extra=[lift])[0]
    assert "沒有月租" in say(0, 0, base=0)[0] and "請先選擇房型" == say(0, 0, START | {"kinds": []})[0] and "共有 100 間" in say(0, 0, extra=[])[0]


@node
def test_no_homes_left_has_its_own_words(run):
    """一間都不剩時，直接說沒有，再說放寬哪一項找得到。"""
    lift, balc = {"short": "電梯", "want": "電梯", "off": "電梯"}, {"short": "陽台", "want": "陽台", "off": "陽台"}
    say = lambda best, rent, opts=(), extra=(lift, balc): run(f"headline(D, {json.dumps(START)}, {json.dumps({'base': 9, 'now': 0, 'extra': list(extra), 'opts': list(opts), 'best': {'now': best, 'off': '電梯'}, 'rent': {'now': rent}})})")
    assert say(28, 3) == ["目前雙北沒有同時符合所有條件的套房", "若維持每月 15,000 元的預算，取消電梯限制後可找到 28 間符合其餘條件的房源。"]
    assert "可找到 28 間房源" in say(28, 3, extra=[lift])[1] and "預算則可找到 3 間" in say(0, 3)[1]
    assert "改為「加入相鄰行政區」，可找到 7 間" in say(0, 0, [{"key": "near", "name": "加入相鄰行政區", "now": 7}])[1] and "同時放寬兩項以上" in say(0, 0)[1]


def made(rows):
    return pd.DataFrame(rows, columns=["district", "kind", "rent", "walk_m", "has_elevator", "has_balcony"])


def test_scenarios_only_judge_searches_that_had_too_few():
    """大安區 60 間都沒有電梯、離捷運近，租金 9,000。要電梯就是 0 間，不限電梯就有 60 間。"""
    s = conditions.scenarios(made([("大安區", "獨立套房", 9000, 100, 0, 1)] * 60))
    got = {x["name"]: x for x in s["rows"]}
    assert (s["all"], s["few"], s["areas"]) == (35, 20, 1)                       # 5 種預算 × 7 種組合，其中 4 種要電梯
    assert got["不限電梯"] == {"name": "不限電梯", "share": 100, "done": 20, "more": 60, "of": 20}
    assert got["月租提高 10%"]["share"] == 0 and got["不限陽台"]["of"] == 10 and s["rows"][0]["name"] == "不限電梯"
    assert [x["enough"] for x in s["checked"]] == [8, 20] and all(x["rows"]["不限電梯"] == 100 for x in s["checked"])
    assert conditions.scenarios(made([("大安區", "獨立套房", 9000, 100, 0, 1)] * 49))["rows"] == []           # 不到 50 間的行政區不試算


def test_repeats_keep_the_two_rates_apart(tmp_path, shown, monkeypatch):
    with closing(sqlite3.connect(tmp_path / "a.db")) as db, db:
        db.execute("CREATE TABLE listings (district, kind, rent, is_duplicate, listed, is_outlier, is_commercial)")
        db.executemany("INSERT INTO listings VALUES (?, ?, ?, ?, ?, ?, ?)", [("大安區", "雅房", 10000, 0, 1, 0, 0)] * 20 + [("大安區", "雅房", 20000, 1, 1, 0, 0)] * 21 + [("信義區", "雅房", 9000, 0, 1, 0, 0)] * 30 + [("大安區", "雅房", 1, 0, 0, 0, 0), ("大安區", "雅房", 1, 0, 1, 1, 0)])
    monkeypatch.setattr(relax, "alike", lambda df: pd.Series([1, 1, 2]))
    r = conditions.repeats(tmp_path / "a.db", shown.head(3))
    assert (r["raw"], r["dup"], r["shown"], r["alike"], r["groups"], r["changed"], r["big"], r["most"]) == (71, 21, 3, 2, 2, 1, 1, 50.0)
    assert r["rows"] == [["大安區", "雅房", 20000, 10000, 41, 21]]


def test_only_open_market_homes_are_used(data, shown):
    assert len(data["homes"]["r"]) == len(market.fair(shown)) < len(shown) == data["repeats"]["shown"]
    assert {len(v) for v in data["homes"].values()} == {len(data["homes"]["r"])} and "id" not in data["homes"]


def test_the_four_kinds_are_counted_apart(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "MARKETING_DB", tmp_path / "m.db")
    monkeypatch.setattr(paths, "APP_DB", DEMO)
    assert frame.amounts()[REAL] == "0 位"                      # 還沒有資料庫
    with marketing.connect() as db:
        marketing.add(db, "users", [{"user_id": f"S{i}", "source": SIMULATED, "created_at": "2026-12-01"} for i in range(3)])
        marketing.add(db, "users", [{"user_id": "R-01", "source": REAL, "created_at": "2026-12-25", "pilot": 1}, {"user_id": "R-02", "source": REAL, "created_at": "2027-01-03", "pilot": 0}])
    got = frame.amounts()
    assert (got[SIMULATED], got[PILOT], got[REAL]) == ("3 位", "1 位", "1 位")
    said = frame.source(frame.HOMES, 1234)
    assert "資料來源：真實房源</b><span>1,234 則" in said and said.count("<li") == 4 and said.count("aria-current") == 1
    assert "排除 963 則" in frame.source(frame.HOMES, 1234, "排除 963 則")


def test_enough_is_one_full_page_of_results():
    """畫面說門檻是找房頁一頁的間數，兩邊要一樣。"""
    assert f"\nPAGE = {conditions.FEW}\n" in (paths.ROOT / "app.py").read_text(encoding="utf-8")
