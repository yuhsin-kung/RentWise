"""租屋族群分析：困難的原因、和預設類型的對照、寫出來的結論和建議對不對。"""

import json
import shutil
import subprocess
from datetime import date

import pandas as pd
import pytest

from rentwise import frame, groups, insights, journey, market, marketing, paths, relax, segments, simulate, store
from rentwise.marketing import KINDS, REAL, SIMULATED

DEMO = paths.ROOT / "demo" / "demo.db"
node = pytest.mark.skipif(not shutil.which("node"), reason="沒有 node")


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """400 人的模擬資料，分好群，再整理成畫面要的樣子。"""
    spot, fair = marketing.homes(DEMO), market.fair(store.load(DEMO))
    fair = fair[fair["kind"].isin(KINDS)].reset_index(drop=True)
    file = tmp_path_factory.mktemp("groups") / "marketing.db"
    with marketing.connect(file) as db:
        simulate.save(db, simulate.generate(spot, 400, end=date(2026, 12, 26)))
        report, _ = segments.run(db, spot)
        data = {t: marketing.read(db, t, SIMULATED) for t in ("users", "sessions", "events", "customer_clusters")}
    at = pd.to_datetime(data["events"]["at"])
    data["events"] = data["events"].assign(at=at, day=at.dt.normalize())
    names = {n: (name, "#2b6cb0") for n, name in insights.short_names(report["各群"]).items()}
    trips = journey.build(data, spot, fair, [n for n in relax.areas() if (fair["district"] == n).any()], {n: name for n, (name, _) in names.items()}, ["all"])["parts"]
    make = lambda r=report: groups.build(data, spot, fair, r, names, trips, [["左", "右"], ["下", "上"]])
    return data, spot, fair, report, make


def test_everyone_is_counted_once(world):
    data, _, _, report, make = world
    D = make()
    json.dumps(D, allow_nan=False)
    assert sum(g["n"] for g in D["groups"]) == D["n"] == report["人數"] and D["all"] == len(data["users"])
    assert len(D["test"]["x"]) == len(D["test"]["y"]) == D["n"] and all(len(v) == D["n"] for v in D["test"]["k"].values())
    assert sum(sum(r[1:]) for r in D["test"]["types"]) == D["n"] and {r[0] for r in D["test"]["types"]} <= set(simulate.PERSONAS)
    assert [len(D["scale"]), len(D["weights"])] == [10, 10]


def test_the_picture_uses_the_saved_groups(world):
    """採用的群數不重算，才會和其他頁的分群相同；相似度也要和報告一致。"""
    data, spot, _, report, make = world
    D, best = make(), report["群數"]
    table = segments.features(data["users"], data["events"], spot)
    saved = data["customer_clusters"].set_index("user_id")["cluster"]
    assert D["test"]["k"][best] == saved.loc[[u for u in table.index if u in saved.index]].tolist()
    assert D["test"]["match"][best] == report["和模擬設定的吻合度"]
    assert all(sorted(set(v)) == list(range(1, k + 1)) for k, v in D["test"]["k"].items())
    assert sum(e * g["n"] for e, g in zip(D["test"]["each"], D["groups"])) / D["n"] == pytest.approx(report["輪廓係數"], abs=.01)


def test_real_people_have_no_preset_types(world):
    D = world[-1](world[3] | {"來源": REAL})
    assert D["real"] and "types" not in D["test"] and "match" not in D["test"]


def test_supply_is_a_plain_share():
    fair = pd.DataFrame({"kind": ["獨立套房"] * 4 + ["整層住家"] * 2, "walk_m": [100, 200, 900, None, 100, 100], "rent": [10000, 12000, 8000, 7000, 30000, 30000],
                         "can_pet": [1, 0, None, 0, 1, 1], "has_elevator": [1, 1, 0, 0, 1, 0], "has_balcony": [1, None, 1, 0, 1, 1]})
    assert groups.supply(fair) == {"near": 11000, "far": 8000, "pet": [25, 100], "both": [25, 50]}
    assert groups.supply(fair.iloc[:0]) == {"near": None, "far": None, "pet": [None, None], "both": [None, None]}


@pytest.fixture(scope="module")
def run(tmp_path_factory, world):
    folder = tmp_path_factory.mktemp("js")
    (folder / "page.mjs").write_text(frame.script("groups"), encoding="utf-8")
    (folder / "data.json").write_text(json.dumps(world[-1]()), encoding="utf-8")

    def go(code):
        text = f'import {{ readFileSync }} from "node:fs"; import * as page from "./page.mjs"; const D = JSON.parse(readFileSync("data.json", "utf8")); const {{ headline, layers, stuck, way, advice }} = page; console.log(JSON.stringify({code}))'
        out = subprocess.run(["node", "--input-type=module", "-e", text], capture_output=True, text=True, encoding="utf-8", cwd=folder)
        assert not out.returncode, out.stderr
        return json.loads(out.stdout)
    return go


def group(n, name, steps, rows=(), **sd):
    base = dict.fromkeys(segments.FEATURES.values(), 0)
    return {"id": n, "name": name, "sd": base | sd, "mean": base, "trouble": {"of": 1000, "steps": steps, "none": 0, "rows": [{"name": a, "share": b, "of": c, "done": 1, "more": 9} for a, b, c in rows]}}


CHEAP = group(1, "預算較低", [400, 470, 470], [("加入相鄰行政區", 70, 470)], 租金預算=-1)
NEAR = group(2, "近捷運", [90, 240, 290], [("加入相鄰行政區", 64, 290)], 到捷運步行公尺=-1)
PET = group(3, "寵物", [190, 240, 640], [("不限寵物", 90, 630), ("加入相鄰行政區", 66, 640)], 看可養寵物的比例=2)
LIFT = group(4, "電梯", [20, 80, 470], [("不限開伙", 95, 40), ("不限電梯", 76, 440)], 看有電梯的比例=1.4)


@node
def test_each_group_has_its_own_difficulty(run):
    four = json.dumps([CHEAP, NEAR, PET, LIFT], ensure_ascii=False)
    assert run(f"{four}.map(layers)") == [[40, 7, 0], [9, 15, 5], [19, 5, 40], [2, 6, 39]]
    assert run(f"{four}.map(stuck)") == [0, 1, 2, 2]
    assert run(f"{four}.map((g) => way(g).name)") == ["加入相鄰行政區", "加入相鄰行政區", "加入相鄰行政區", "不限電梯"]          # 寵物不能放寬；開伙只有少數搜尋適用
    said = run(f"headline({{...D, enough: 12, groups: {four}}})")
    assert said[0] == "模擬使用者中，「寵物」的族群最難找到足夠房源，64% 的搜尋不到 12 間"
    assert said[1] == "各群遇到的困難不同：「預算較低」主要受限於地區、房型和月租；「近捷運」主要受限於捷運距離；「寵物」和「電梯」主要受限於設備和寵物條件。"
    assert "預設了 6 種租客類型" in said[2] and "不代表台灣的租客" in said[2]


@node
def test_advice_fits_the_difficulty(run):
    four = json.dumps([CHEAP, NEAR, PET, LIFT], ensure_ascii=False)
    got = run(f"advice({{...D, enough: 12, groups: {four}}}).map((x) => x.slice(1))")
    assert "不要預設使用者能提高預算" in got[0][3] and "15 分鐘" in got[1][2] and "保留寵物條件" in got[2][2] and "不限電梯" in got[3][2]
    assert not any(w in json.dumps(got, ensure_ascii=False) for w in ("廣告", "促銷", "房東付費", "成交", "不限寵物"))


@node
def test_groups_without_trouble_or_searches(run):
    easy, silent = group(1, "甲", [0, 0, 0]), group(2, "乙", [0, 0, 0])
    silent["trouble"]["of"] = 0
    pair = json.dumps([easy, silent], ensure_ascii=False)
    assert "目前都找得到足夠的房源" in run(f"headline({{...D, groups: {pair}}})")[0]
    assert run(f"advice({{...D, groups: {pair}}})") == [] and run(f"{pair}.map(stuck)") == [-1, -1]
