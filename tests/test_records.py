"""模型分數紀錄和試測標示。"""
import json
import random
import sqlite3

import numpy as np
import pandas as pd
import pytest

from rentwise import findings, insights, marketing, participants, paths, suggest, visitor
from rentwise.marketing import PILOT, REAL, SIMULATED
from tests import people
from tests.test_app import db, listing, open_app, page  # noqa: F401
from tests.test_backstage import built, ready, text, visit  # noqa: F401
from tests.test_study import guest, press, rows  # noqa: F401
from tests.test_trial import LIKES, did, empty, many, pool, toured  # noqa: F401

GROUP = pd.Series({"rent": 11000.0, "ping": 6.0, "walk_m": 500.0, "elevator": .2, "balcony": .3, "pet": .1}, name=2)


def felt(changes, usual=.2):
    """每一間看照片時比平常多幾個百分點。"""
    logs = [(1, "R-01", None, "usual", usual)] + [(i, "R-01", n, "photo", usual + v / 100) for i, (n, v) in enumerate(changes.items(), 2)]
    return pd.DataFrame(logs, columns=["log_id", "user_id", "listing_id", "stage", "happy"])


def chosen(changes=None, group=GROUP, events=((70, "favorite", None), (74, "favorite", None)), seed=1):
    mine = empty() | {"events": did(*events)} if events else empty()
    if changes is not None:
        mine["emotion_logs"] = felt(changes)
    arms, record = suggest.choose(pool(), LIKES, mine, {1, 2, 3, 4, 5, 6}, group, rng=random.Random(seed))
    return arms, record["run"], pd.DataFrame(record["scores"])


MOODS = {1: 22, 2: -8, 3: 15, 4: -3, 5: 9, 6: 1}


# ---------- 分數 ----------

def test_scores_explain_what_was_chosen():
    arms, run, scores = chosen(MOODS)
    assert set(scores["listing_id"]) == {n for part in arms.values() for n in part} and run["emotion"] == "used" and run["cluster"] == 2 and run["pool"] == 74
    for arm, by, ways in (("B", "base", False), ("C", "final", False), ("A", "rank_a", True)):
        order = list(scores.sort_values(by, ascending=ways)["listing_id"])
        assert order[:3] == arms[arm] and all(arm in x for x in scores.loc[scores["listing_id"].isin(arms[arm]), "arms"])
    assert np.allclose(scores["final"], scores["base_z"] + suggest.MOOD_SHARE * scores["expression_z"])
    assert len({tuple(scores[k]) for k in ("behaviour", "cluster", "base", "expression")}) == 4          # 行為、分群、表情分開記


def test_what_is_missing_stays_empty():
    _, run, scores = chosen()
    assert run["emotion"] == "none" and scores[["expression", "expression_z", "final"]].isna().all(axis=None) and scores[["behaviour", "cluster", "base"]].notna().all(axis=None)
    _, run, scores = chosen({1: 20, 2: -5})
    assert run["emotion"] == "few" and scores["final"].isna().all() and suggest.replay(run, scores) is None
    _, run, scores = chosen(MOODS, group=None)
    assert run["cluster"] is None and scores[["cluster", "cluster_z"]].isna().all(axis=None) and np.allclose(scores["behaviour"], scores["base"])
    _, run, scores = chosen(MOODS, events=())
    assert scores["behaviour"].isna().all() and scores["cluster"].notna().all()


def test_a_flat_face_is_not_a_missing_one():
    arms, run, scores = chosen({1: 1, 2: 2, 3: 1.5})
    assert run["emotion"] == "flat" and (scores["expression"] == 0).all() and np.allclose(scores["final"], scores["base_z"]) and set(arms["B"]) == set(arms["C"])


@pytest.mark.parametrize("seed", range(5))
def test_shuffled_faces_can_be_replayed_from_the_record(seed):
    """只用存下來的數字，算出來要和重跑一次模型一樣。"""
    _, run, scores = chosen(MOODS, seed=seed)
    run = {**run, "detail": json.dumps(json.loads(run["detail"]))}
    again = suggest.replay(run, scores)
    assert np.allclose(again["expression"], scores["expression"]) and np.allclose(again["final"], scores["final"])
    mixed = [x[1] for x in json.loads(run["detail"])["moods"]]
    random.Random(seed).shuffle(mixed)
    _, _, whole = chosen(dict(zip([x[0] for x in json.loads(run["detail"])["moods"]], mixed)), seed=seed)
    both = suggest.replay(run, scores, mixed)["final"].to_frame("a").join(whole.set_index("listing_id")["final"].rename("b"), how="inner")
    assert len(both) >= 3 and np.allclose(both["a"], both["b"])


def test_nothing_from_the_camera_is_kept():
    _, run, _ = chosen(MOODS)
    assert all(type(n) is int and isinstance(change, float) and len(z) == 5 for n, change, z in json.loads(run["detail"])["moods"]) and "http" not in run["detail"]


# ---------- 寫入 ----------

def test_scores_are_saved_before_the_first_rating(many, guest):  # noqa: F811
    for n in range(100, 105):
        visitor.log("click", n, 12000)
    toured()
    at = open_app(page="rate")
    order = visitor.plan()["homes"]
    assert rows("SELECT COUNT(*) FROM experiments WHERE experiment = 'recommend'") == [(0,)]
    saved = rows("SELECT listing_id, arms, base, expression FROM recommend_scores ORDER BY position")
    assert [x[0] for x in saved] == order and all(x[2] is not None and x[3] is None for x in saved) and rows("SELECT version, emotion FROM recommend_runs") == [(suggest.VERSION, "none")]
    assert all(set(x[1]) == {k for k, part in visitor.plan()["arms"].items() if x[0] in part} for x in saved)
    next(x for x in at.segmented_control if x.key == f"like_pick_{order[0]}").set_value("喜歡").run()
    press(at, "trial_next")
    open_app(page="rate")
    assert rows("SELECT COUNT(*) FROM recommend_runs") == [(1,)] and rows("SELECT COUNT(*) FROM recommend_scores s JOIN experiments e USING (user_id, listing_id, position)")[0][0] >= 1
    assert participants.people(REAL)[0]["gaps"] == ["評分未完成（1 間）"]
    visitor.forget()
    assert rows("SELECT (SELECT COUNT(*) FROM recommend_runs) + (SELECT COUNT(*) FROM recommend_scores)") == [(0,)]


def test_no_rating_when_scores_cannot_be_saved(many, guest, monkeypatch):  # noqa: F811
    for n in range(100, 105):
        visitor.log("click", n, 12000)
    toured()
    put = visitor._put
    monkeypatch.setattr(visitor, "_put", lambda db, table, line: (_ for _ in ()).throw(sqlite3.OperationalError("locked")) if table == "recommend_runs" else put(db, table, line))
    at = open_app(page="rate")
    assert "還沒有開始評分" in at.warning[0].value and visitor.plan() is None and not at.segmented_control
    monkeypatch.setattr(visitor, "_put", put)
    open_app(page="rate")
    assert visitor.plan() and rows("SELECT COUNT(*) FROM recommend_runs") == [(1,)]


# ---------- 試測 ----------

def test_only_people_after_the_first_day_are_formal(monkeypatch):
    monkeypatch.setattr(marketing, "FORMAL_FROM", "2027-01-03")
    for day in ("2027-01-02T23:59:59", "2027-01-03T00:00:00"):
        monkeypatch.setattr(visitor, "_now", lambda: day)
        visitor.agree()
    assert rows("SELECT user_id, pilot FROM users") == [("R-01", 1), ("R-02", 0)]


def test_old_records_become_pilot_and_nothing_is_lost(tmp_path, monkeypatch):
    monkeypatch.setattr(marketing, "FORMAL_FROM", "2027-01-03")
    file = tmp_path / "old.db"
    with sqlite3.connect(file) as old:
        old.executescript(marketing.SCHEMA)
        old.executescript("DROP TABLE recommend_scores; DROP TABLE recommend_runs; ALTER TABLE users DROP COLUMN pilot;")
        old.executemany("INSERT INTO users (user_id, source, created_at) VALUES (?, ?, ?)", [("R-01", "real", "2026-12-27T23:03:09"), ("R-02", "real", "2027-01-03T09:00:00"), ("S-1", "simulated", "2026-10-01")])
    old.close()
    for _ in range(2):                  # 再開一次不能重標
        with marketing.connect(file) as now:
            assert now.execute("SELECT user_id, pilot FROM users ORDER BY 1").fetchall() == [("R-01", 1), ("R-02", 0), ("S-1", 0)]
            assert [len(marketing.read(now, "users", s)) for s in (REAL, PILOT, SIMULATED)] == [1, 1, 1]


def test_pilot_records_are_kept_but_left_out():
    people.add(8, 1)
    participants.mark(["R-02", "R-03"])
    formal, pilot = insights.load(REAL), insights.load(PILOT)
    assert len(formal["users"]) == 6 and set(pilot["users"]["user_id"]) == {"R-02", "R-03"} == set(pilot["experiments"]["user_id"]) and not set(formal["experiments"]["user_id"]) & {"R-02", "R-03"}
    assert len(findings.arm_scores(findings.compared(formal["experiments"], ["A", "B"]))) == 6 and rows("SELECT COUNT(*) FROM users") == [(8,)]
    participants.mark(formal=["R-02"])
    assert len(insights.load(REAL)["users"]) == 7
    with pytest.raises(SystemExit, match="R-99"):
        participants.mark(["R-04"], ["R-99"])
    assert len(insights.load(REAL)["users"]) == 7


def test_pilots_still_hold_their_number_and_can_be_deleted(guest):  # noqa: F811
    participants.mark([guest])
    paths.VISITOR_FILE.write_text(json.dumps({"status": "new"}), encoding="utf-8")
    assert visitor.agree() == "R-02"
    participants.mark(["R-02"])
    visitor.forget()
    assert rows("SELECT user_id FROM users") == [("R-01",)]


def test_list_shows_both_kinds_and_what_is_missing(capsys):
    people.add(3, 1)
    participants.main(["--pilot", "R-01"])
    said = capsys.readouterr().out
    assert "正式：2 位" in said and "試測，不列入正式研究：1 位" in said and "9 間沒有模型分數" in said


def test_backstage_leaves_pilots_out(ready):  # noqa: F811
    people.add(1, 0)
    participants.mark(["R-01"])
    import streamlit as st
    st.cache_data.clear()
    assert "還沒有真人資料" in text(visit("overview", source="真人"))
