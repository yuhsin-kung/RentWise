"""推薦成效研究：四個問題的算式、人數門檻、表情打亂對照，和沒有提升時照實寫。"""

import json
import random
import shutil
import subprocess

import numpy as np
import pandas as pd
import pytest

from rentwise import effects, frame, marketing, paths, rehearsal, suggest
from rentwise.marketing import REAL, SIMULATED
from tests import people
from tests.test_app import db  # noqa: F401
from tests.test_backstage import built, ready, text, visit  # noqa: F401
from tests.test_records import MOODS, felt
from tests.test_trial import LIKES, did, empty, pool

node = pytest.mark.skipif(not shutil.which("node"), reason="沒有 node")


def crowd(count, camera=99, like=None):
    """幾位假的參與者，推薦由正式程式選，評分由 like(房源分數那一列) 決定。只有前 camera 位有表情。"""
    out = {t: [] for t in effects.TABLES}
    for i in range(count):
        who, mine = f"R-{i + 1:02d}", empty() | {"events": did((70, "favorite", None), (74, "click", None))}
        if i < camera:
            mine["emotion_logs"] = felt(MOODS)
        arms, record = suggest.choose(pool(), LIKES, mine, {1, 2, 3, 4, 5, 6}, rng=random.Random(i))
        scores = [{**x, "run_id": i, "user_id": who} for x in record["scores"]]
        out["users"].append({"user_id": who, "created_at": "2027-01-03"})
        out["recommend_runs"].append({**record["run"], "run_id": i, "user_id": who})
        out["recommend_scores"] += scores
        out["experiments"] += [{"user_id": who, "experiment": "recommend", "arm": k, "position": 1 + j, "listing_id": x["listing_id"], "liking": (like or (lambda x: 3))(x), "would_save": 0, "detail": "{}"} for j, x in enumerate(scores) for k in x["arms"]]
        if i < camera:
            out["explore_moods"] += felt(MOODS).assign(user_id=who).to_dict("records")
            out["explore_homes"] += [{"user_id": who, "listing_id": n, "liked": int(v > 0) + int(v > 10), "want": 1} for n, v in MOODS.items()]
    columns = {"events": ["user_id", "action", "listing_id"], "explore_runs": ["user_id", "finished_at"], "explore_moods": ["user_id", "log_id", "listing_id", "stage", "happy"], "explore_homes": ["user_id", "listing_id", "liked", "want"]}
    tables = {t: pd.DataFrame(v, columns=columns.get(t) if not v else None) for t, v in out.items()}
    for t in ("experiments", "explore_homes"):
        tables[t]["record_id"] = range(len(tables[t]))
    return tables


# ---------- 算式 ----------

def test_fit_counts_pairs_in_the_same_order():
    assert effects.fits([1, 2, 3], [.1, .2, .3]) == 100 and effects.fits([1, 2, 3], [3, 2, 1]) == 0
    assert effects.fits([1, 2], [5, 5]) == 50 and effects.fits([4, 4], [1, 2]) is None and effects.fits([1, 2, 5], [1, None, 3]) == 100
    assert effects.fits([1, 1, 2], [1, 9, 5]) == 50          # 一樣喜歡的那一組不算


def test_what_can_be_said_depends_on_how_many():
    assert effects.summary([1] * 4)["mean"] is None and effects.summary([1] * 4)["state"] == "few"
    early = effects.summary([1, 0, 1, 0, 1])
    assert early["state"] == "early" and early["low"] is None
    assert [effects.summary(v)["state"] for v in ([1, 0] * 10, [1, -1] * 10, [-1, 0] * 10)] == ["up", "flat", "down"]
    assert effects.summary([50, 52] * 10, 50)["state"] == "up" and effects.summary([None, 1, 2])["n"] == 2


def test_nobody_yet():
    D = effects.build(effects.load(REAL))
    json.dumps(D, allow_nan=False)
    assert D["effect"] is None and D["extra"] is None and set(D["people"].values()) == {0} and D["control"] == {"n": 0}


def test_four_people_get_counts_only():
    D = effects.build(crowd(4))
    assert D["people"]["three"] == 4 and set(D["effect"]) == {"n", "gap", "save"} and D["effect"]["gap"]["mean"] is None and "dots" not in D["faces"]["photo"] and "own" not in D["control"] and D["order"] == []
    assert all(x["mean"] is None for x in [*D["behaviour"]["all"], *D["behaviour"]["A"], *D["behaviour"]["acts"]])


def test_people_without_a_camera_are_left_out_not_zero():
    D = effects.build(crowd(8, camera=5))
    json.dumps(D, allow_nan=False)
    assert D["effect"]["n"] == 8 and D["extra"]["n"] == 5 == D["faces"]["photo"]["n"] and D["people"]["faces"] == 5
    assert D["effect"]["gap"]["mean"] == 0 and D["behaviour"]["all"][0]["n"] == 0          # 每間都給 3 分，沒有可以比的


def test_each_question_finds_what_was_put_in():
    D = effects.build(crowd(6, like=lambda x: 5 if "B" in x["arms"] else 1))
    assert D["effect"]["gap"]["mean"] > 2 and D["behaviour"]["all"][2]["mean"] > 90 and D["extra"]["gap"]["mean"] <= 0
    assert D["faces"]["photo"]["fit"]["mean"] == 100 and D["faces"]["photo"]["times"] == 36 and sum(map(sum, D["faces"]["photo"]["table"])) == 36
    assert [(x["name"], x["people"]) for x in D["behaviour"]["acts"]] == [("瀏覽", 6), ("收藏", 6), ("比較", 0), ("本人作答", 0)]


def test_shuffling_only_uses_homes_not_chosen_by_the_face():
    d = crowd(6, like=lambda x: 1 + x["listing_id"] % 5)
    before = effects.build(d)["control"]
    alone = d["recommend_scores"]["arms"] == "C"
    assert alone.any()
    d["recommend_scores"].loc[alone, "final"] = 99.0          # 只被 C 選到的怎麼改都不影響
    assert effects.build(d)["control"] == before and len(before["mixed"]) == effects.SHUFFLES


def test_each_action_is_recorded_without_changing_the_choice():
    mine = empty() | {"events": did((70, "favorite", None), (74, "click", None), (75, "compare", None))}
    arms, record = suggest.choose(pool(), LIKES, mine, {1, 2}, rng=random.Random(1))
    acts = json.loads(record["run"]["detail"])["acts"]
    chosen = {str(n) for part in arms.values() for n in part}
    assert set(acts) == {"瀏覽", "收藏", "比較"} and all(set(v) == chosen for v in acts.values())
    only = suggest.choose(pool(), LIKES, empty() | {"events": did((70, "favorite", None))}, {1, 2}, rng=random.Random(1))[1]
    assert np.allclose([acts["收藏"][str(x["listing_id"])] for x in only["scores"] if str(x["listing_id"]) in acts["收藏"]], [x["behaviour_z"] for x in only["scores"] if str(x["listing_id"]) in acts["收藏"]])


def test_rehearsal_never_reaches_the_database(ready, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(paths, "REHEARSAL_FILE", tmp_path / "r.json")

    def count():
        with marketing.connect() as link:
            return {(t, s): len(marketing.read(link, t, s)) for t in marketing.TABLES for s in (SIMULATED, REAL)}
    before = count()
    with marketing.connect() as link:
        users, events, clusters = (marketing.read(link, t, SIMULATED) for t in ("users", "events", "customer_clusters"))
    source, able = rehearsal.sources(paths.APP_DB, users, events, clusters)
    a, b = (rehearsal.study(able[:6], world, source) for world in rehearsal.WORLDS)
    assert count() == before
    assert a["explore_homes"]["liked"].equals(b["explore_homes"]["liked"]) and not a["explore_moods"]["happy"].equals(b["explore_moods"]["happy"])          # 兩種設定只差表情
    json.dumps(effects.build(a), allow_nan=False)


# ---------- 畫面 ----------

def test_page_starts_with_real_people(ready, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(paths, "REHEARSAL_FILE", tmp_path / "none.json")
    people.add(2, 0)
    import streamlit as st
    st.cache_data.clear()
    page = visit("trial")
    assert not page.exception and "真人研究" in text(page) and "還沒有演練資料" not in text(page)
    page.session_state["bo_study"] = SIMULATED
    assert "還沒有演練資料" in text(page.run())


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    folder = tmp_path_factory.mktemp("js")
    (folder / "page.mjs").write_text(frame.script("trial"), encoding="utf-8")
    (folder / "data.json").write_text(json.dumps(effects.build(crowd(6, like=lambda x: 1 + x["listing_id"] % 5)) | {"real": True}), encoding="utf-8")

    def go(code):
        line = f'import {{ readFileSync }} from "node:fs"; import {{ headline, answers, gapWords, fitWords, against }} from "./page.mjs"; const D = JSON.parse(readFileSync("data.json", "utf8")), g = (state, mean, low = null, high = null, n = 20) => ({{ state, mean, low, high, n }}); console.log(JSON.stringify({code}))'
        out = subprocess.run(["node", "--input-type=module", "-e", line], capture_output=True, text=True, encoding="utf-8", cwd=folder)
        assert not out.returncode, out.stderr
        return json.loads(out.stdout)
    return go


@node
def test_no_gain_is_said_plainly(run):
    said = run('headline({ ...D, effect: { gap: g("up", .5, .2, .8) }, extra: { gap: g("flat", .05, -.3, .4) } })')
    assert said[:2] == ["主要發現", "個人化推薦的評分高於條件篩選；加入表情後，看不出額外幫助"] and "探索性研究" in said[2]
    assert "評分反而下降" in run('headline({ ...D, effect: { gap: g("flat", 0, -.2, .2) }, extra: { gap: g("down", -.5, -.8, -.2) } })')[1]
    assert "僅為初步觀察" in run('headline({ ...D, effect: { gap: g("up", .5, .2, .8) }, extra: { gap: g("early", -.39, null, null, 18) } })')[1]


@node
def test_small_groups_are_never_a_finding(run):
    assert run("headline(D)")[0] == "初步觀察" and all(r[3] == "early" and "只列為初步觀察" in r[2] for r in run("answers(D)"))
    none = '{ ...D, people: { ...D.people, joined: 3 }, effect: { gap: g("few", null, null, null, 3) } }'
    assert run(f"headline({none})")[:2] == ["目前狀態", "目前 3 位參與，3 位完成 A、B 推薦評分，還不能下結論"]
    assert run("headline({ ...D, people: { ...D.people, joined: 0 }, effect: null })")[1] == "還沒有正式的真人資料，暫不提出結論"


@node
def test_words_for_a_gap(run):
    assert run('against("C", "B", g("early", 0.001))') == "C 和 B 平均相同，未滿 20 位，只列為初步觀察"
    assert run('against("C", "B", g("flat", -.1, -.4, .2))') == "C 比 B 平均低 0.10 分，95% 區間為 −0.40 到 ＋0.20 分，包含 0，看不出穩定差異"
    assert "包含 50%" in run('fitWords(g("flat", 52, 45, 59))')


@node
def test_rehearsal_is_never_called_a_result(run):
    said = run("headline({ real: false, goal: 20, people: { joined: 20, three: 18 }, chances: { linked: { up: 41 }, noise: { up: .2 } } })")
    assert said[0] == "演練結果，不是研究結果" and "41%" in said[1] and "0.2%" in said[2] and "不是固定的統計誤判率" in said[3] and "18 位有足夠的表情資料" in said[3]
