"""全站推薦：整批計算的分數和名次，要和逐間細算完全相同。"""

import itertools
import random

import pytest

from rentwise import advise, costs, paths, predict, quiz, recommend, store, transit
from rentwise.social_housing import CONFIRMED

DEMO_DB, DEMO_MODEL = paths.ROOT / "demo" / "demo.db", paths.ROOT / "demo" / "rent_model.joblib"
SCHOOL = "台大（國立臺灣大學）"
PARTS = list(advise.WEIGHTS)


@pytest.fixture(scope="module")
def df():
    return store.load(DEMO_DB)


@pytest.fixture(scope="module")
def bands():
    return predict.load_model(DEMO_MODEL)["bands"]


@pytest.fixture(scope="module")
def pool(df, bands):
    return recommend.eligible(df, bands)


@pytest.mark.parametrize("aid", [False, True])
@pytest.mark.parametrize("school", [False, True])
def test_batch_scores_equal_checking_one_by_one(pool, aid, school):
    if school:
        pool = pool.assign(**transit.commute(pool, SCHOOL), commute_to="台大")
    scores = recommend.scored(pool, 14000, aid)
    for i, line in pool.iterrows():
        one = advise.judge(store.record(line), 14000, aid)
        assert {k: scores.loc[i, k] for k in PARTS} == one["scores"]
        assert scores.loc[i, "cost"] == one["cost"] and scores.loc[i, "warnings"] == len(one["warnings"])


def test_no_weights_can_bring_back_a_home_that_was_dropped(pool):
    scores = recommend.scored(pool[store.match(pool, total=16000)], 16000)
    kept, pick = recommend.contenders(scores), random.Random(1)
    assert len(kept) < len(scores)
    tries = [w for w in itertools.product(range(0, 101, 20), repeat=5) if sum(w) == 100]
    for _ in range(100):
        cuts = sorted(pick.choices(range(21), k=4))
        tries.append([5 * (b - a) for a, b in zip([0, *cuts], [*cuts, 20])])
    for w in tries:
        assert list(recommend.ranked(kept, w)["id"]) == list(recommend.ranked(scores, w)["id"]), w


def test_unsuitable_homes_are_left_out(df, bands):
    kept = recommend.eligible(df, bands)
    assert len(kept) < len(df) and not (kept["social_housing"] == CONFIRMED).any() and not kept["after_subsidy"].any()


def test_same_building_is_listed_once_and_photos_are_required(pool):
    import pandas as pd
    one = pool[pool["lat"].notna()].head(1)
    twins = pd.concat([one, one.assign(id=1), one.assign(id=2, rent=1, images="[]")], ignore_index=True)
    assert len(recommend.distinct(twins)) == 1


# ---------- 畫面的資料 ----------

def test_everything_offered_fits_the_budget_and_the_counts_agree(df, bands):
    out, scores = quiz.prepare(df, bands, "", 12000, [])
    assert out["homes"] and all(x["cost"] <= 12000 for x in out["homes"]) and len(scores) == len(out["homes"])
    assert out["total"] == out["counts"][(12000 - quiz.LOW) // quiz.STEP] and out["counts"] == sorted(out["counts"])


def test_school_kind_and_subsidy_all_narrow_the_list(df, bands):
    near = df.assign(**transit.commute(df, SCHOOL), commute_to="台大")
    out, scores = quiz.prepare(near, bands, SCHOOL, 25000, [quiz.AID, "獨立套房"])
    rows = near.loc[scores.index]
    assert len(rows) and (rows["commute"] <= quiz.WITHIN).all() and (rows["kind"] == "獨立套房").all() and rows["can_subsidy"].all()
    assert all("分鐘到台大" in x["why"] and "可租補" in x["tags"] for x in out["homes"])


def test_nothing_fits_says_how_much_is_needed(df, bands):
    out, scores = quiz.prepare(df, bands, "", 3000, [])
    assert out["homes"] == [] and scores is None and "每月總支出最少約" in out["none"]


@pytest.mark.parametrize("text", [None, "", "35-25-15-10", "35-25-15-10-16", "33-27-15-10-15", "-5-55-25-10-15", "a-b-c-d-e", "³⁵-25-15-10-15"])
def test_bad_weights_in_the_address_are_ignored(text):
    assert quiz.read_weights(text) is None


def test_choices_from_the_browser_are_checked():
    assert quiz.read_weights("0-100-0-0-0") == [0, 100, 0, 0, 0]
    assert quiz.clean({"place": "<b>", "budget": "nan", "only": ["可租補", "別墅"], "weights": [50, 50, 0, 0, 0]}) == {"place": "", "budget": 15000, "only": ["可租補"], "weights": [50, 50, 0, 0, 0], "set": []}
    assert quiz.clean({"place": SCHOOL, "budget": 999999, "weights": [1] * 5}) == {"place": SCHOOL, "budget": 40000, "only": [], "weights": None, "set": []}
    assert quiz.clean("x")["budget"] == 15000


def test_weights_can_be_left_unfinished(pool):
    assert quiz.read_weights("20-65-0-0-0") == [20, 65, 0, 0, 0] and quiz.read_weights("0-0-0-0-0") is None and quiz.read_weights("60-65-0-0-0") is None
    assert quiz.read_set("1-0") == [0, 1] and quiz.read_set("9-x") == [] and quiz.read_set(None) == []
    assert quiz.clean({"weights": [20, 65, 5, 5, 5], "set": [1, 0, "<b>"]})["set"] == [0, 1]
    scores = recommend.scored(pool, 15000)
    half, full = recommend.ranked(scores, [10, 30, 0, 0, 10]), recommend.ranked(scores, [20, 60, 0, 0, 20])
    assert list(half["id"]) == list(full["id"]) and list(half["total"]) == list(full["total"])


def test_dragged_weights_stay_where_you_put_them():
    """先拉通勤到 65，再拉省錢到 20：通勤不能動。瀏覽器裡的程式用 node 跑。"""
    import json, shutil, subprocess
    if not shutil.which("node"):
        pytest.skip("沒有安裝 node")
    code = (quiz.FOLDER / "match.js").read_text(encoding="utf-8") + """
let w = [35, 25, 15, 10, 15], set = [], log = [];
for (const [i, v] of [[1, 65], [0, 20], [2, 50], [3, 0], [4, 0], [0, 5], [2, 100]]) { w = share(w, i, v, set); if (!set.includes(i)) set.push(i); log.push(w); }
let z = [0, 0, 0, 0, 5]; log.push(share(z, 4, 0, [0, 1, 2, 3, 4])); console.log(JSON.stringify(log));"""
    out = subprocess.run(["node", "--input-type=module"], input=code, capture_output=True, text=True, encoding="utf-8", check=True)
    a = json.loads(out.stdout)
    assert a[0][1] == 65 and sum(a[0]) == 100
    assert a[1][:2] == [20, 65] and sum(a[1]) == 100
    assert a[2] == [20, 65, 15, 0, 0]              # 只剩 15% 可以加，不會去搶別項
    assert a[5] == [5, 65, 15, 0, 0]               # 全部拉過又調低，留著沒分配的
    assert a[6] == [5, 65, 30, 0, 0] and a[7] == [0, 0, 0, 0, 5]


def test_needs_really_filter_the_list(df, bands):
    df = df.assign(can_cook=[1.0 if i % 3 == 0 else 0.0 if i % 3 == 1 else None for i in range(len(df))])
    out, _ = quiz.prepare(df, bands, "", 40000, ["可開伙"])
    cook = set(df.loc[df["can_cook"] == 1, "id"])
    assert out["homes"] and {h["id"] for h in out["homes"]} <= cook and all("可開伙" in h["what"] for h in out["homes"])      # 沒寫的也不列
    assert set(quiz.NEEDS.values()) <= set(store.WANTS)


# ---------- 使用者的費用設定 ----------

SHARED = {**costs.USUAL, "people": 3, "normal": 200, "summer": 420, "tap": 9, "days": 5, "fare": 80, "wash": 4, "extra": 500}


@pytest.mark.parametrize("aid", [False, True])
@pytest.mark.parametrize("settings", [SHARED, {**costs.USUAL, "people": 2}, {**costs.USUAL, "extra": 700}])
def test_own_costs_equal_checking_one_by_one(df, bands, settings, aid):
    """推薦整批算的分數和支出，要和房源詳細頁、比較頁逐間算的一樣。"""
    own = df.drop(columns=["monthly", "monthly_grant", "monthly_silent"]).join(recommend.with_costs(df, bands, settings), how="inner")
    assert (own["people"] == settings["people"]).any() and (own["people"] == 1).any()
    scores = recommend.scored(own, 14000, aid)
    for i in own.index:
        one = advise.judge(store.record(df.loc[i]), 14000, aid, settings)
        assert {k: scores.loc[i, k] for k in PARTS} == one["scores"] and scores.loc[i, "cost"] == one["cost"]


def test_usual_settings_change_nothing(df, bands):
    own = recommend.with_costs(df, bands, costs.USUAL)
    assert (own["monthly"] == df.loc[own.index, "monthly"]).all() and (own["monthly_grant"] == df.loc[own.index, "monthly_grant"]).all()
    assert costs.told(costs.USUAL) == "" and "3 人合租" in costs.told(SHARED) and "每天 80 元" in costs.told(SHARED)


def test_one_home_gets_the_same_total_everywhere(df, bands):
    weights = {k: v for k, v in zip(PARTS, [35, 25, 15, 10, 15])}
    own = df.drop(columns=["monthly", "monthly_grant", "monthly_silent"]).join(recommend.with_costs(df, bands, SHARED), how="inner")
    best = recommend.ranked(recommend.scored(own, 14000), list(weights.values()), 60)
    for i, line in best.iterrows():
        assert advise.rank([store.record(df.loc[i])], weights, 14000, False, SHARED)[0]["total"] == line["total"]
