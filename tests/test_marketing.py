"""行銷資料庫、模擬資料、K-Means 和 RFM。房源用公開版的虛構資料。"""

import json
import sqlite3
from datetime import date

import numpy as np
import pandas as pd
import pytest

from rentwise import marketing, paths, segments, simulate
from rentwise.marketing import REAL, SIMULATED

END = date(2026, 12, 26)


@pytest.fixture(scope="module")
def homes():
    return marketing.homes(paths.ROOT / "demo" / "demo.db")


@pytest.fixture(scope="module")
def made(homes):
    return simulate.generate(homes, people=400, end=END)


@pytest.fixture
def db(tmp_path):
    with marketing.connect(tmp_path / "marketing.db") as db:
        yield db


def person(db, name, source=REAL, day="2026-12-20", budget=12000, session=None):
    marketing.add(db, "users", [{"user_id": name, "source": source, "created_at": day, "budget": budget}])
    marketing.add(db, "sessions", [{"session_id": session, "user_id": name, "started_at": f"{day}T20:00:00"}])


def test_every_table_exists_and_bad_values_are_refused(db):
    assert {x[0] for x in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")} == set(marketing.TABLES)
    with pytest.raises(sqlite3.IntegrityError):
        marketing.add(db, "users", [{"user_id": "x", "source": "不明", "created_at": "2026-12-20"}])
    with pytest.raises(sqlite3.IntegrityError):
        marketing.add(db, "sessions", [{"user_id": "沒這個人", "started_at": "2026-12-20"}])
    with pytest.raises(ValueError):
        marketing.read(db, "users", "全部")


def test_an_error_leaves_the_database_unchanged(tmp_path):
    with pytest.raises(RuntimeError), marketing.connect(tmp_path / "m.db") as db:
        person(db, "R1")
        raise RuntimeError
    with marketing.connect(tmp_path / "m.db") as db:
        assert marketing.read(db, "users", REAL).empty


def test_simulated_records_make_sense(made, homes):
    users, sessions, events = (pd.DataFrame(made[t]) for t in ("users", "sessions", "events"))
    assert len(users) == 400 and users["user_id"].is_unique and set(users["source"]) == {SIMULATED}
    assert len(events) / 400 * simulate.PEOPLE > 100_000
    assert events["at"].min() >= "2026-09-28" and max(events["at"].max(), sessions["ended_at"].max()) < "2026-12-27"
    both = events.merge(sessions, on=["session_id", "user_id"])
    assert len(both) == len(events) and (both["at"] >= both["started_at"]).all() and (both["at"] <= both["ended_at"]).all()
    assert (sessions["started_at"] > sessions.groupby("user_id")["ended_at"].shift().fillna("")).all()       # 同一人的造訪不重疊
    assert (sessions.groupby("user_id")["started_at"].min() == users.set_index("user_id")["created_at"]).all()
    assert events.loc[events["action"] != "search", "listing_id"].isin(homes["id"]).all()
    assert events.loc[events["action"] == "search", "listing_id"].isna().all()
    assert (events["action"] == "view").sum() < (events["action"] == "click").sum()      # 有些沒記到離開時間
    assert users["budget"].isna().any()


def test_same_seed_gives_the_same_data(homes):
    assert simulate.generate(homes, 20, end=END) == simulate.generate(homes, 20, end=END)


def test_rerunning_keeps_real_people(db, made):
    person(db, "R1", session=7)
    simulate.save(db, made)
    simulate.save(db, made)
    assert len(marketing.read(db, "users", SIMULATED)) == 400 and len(marketing.read(db, "events", SIMULATED)) == len(made["events"])
    assert list(marketing.read(db, "sessions", REAL)["session_id"]) == [7]
    assert not db.execute("PRAGMA foreign_key_check").fetchall()
    assert marketing.read(db, "emotion_logs", SIMULATED).empty and marketing.read(db, "experiments", SIMULATED).empty


def events_of(rows):
    return pd.DataFrame(rows, columns=["user_id", "at", "action", "listing_id", "rent", "seconds"])


def test_features_are_counted_by_hand():
    homes = pd.DataFrame({"id": range(1, 7), "ping": [10, 20, 10, 20, 10, 20], "walk_m": [100, 300, None, 300, 100, 300], "has_elevator": [1, 0, 1, 0, 1, 0], "has_balcony": 1, "can_pet": [1, 0, 0, 0, 0, None]})
    rows = [("A", f"t{i}", "click", i, 10000 + 1000 * i, None) for i in range(1, 7)]
    rows += [rows[0], ("A", "t9", "click", 1, 11000, None)]                       # 連點，以及回頭再看
    rows += [("A", "u1", "view", 1, 11000, 20), ("A", "u2", "view", 2, 12000, 40), ("A", "u3", "view", 3, 13000, 5000)]
    rows += [("A", "v1", "favorite", 1, 11000, None), ("A", "v2", "favorite", 2, 12000, None), ("A", "v3", "favorite", 2, 12000, None), ("A", "w", "compare", 1, 11000, None)]
    rows += [("B", "t1", "click", 1, 11000, None)]
    got = segments.features(pd.DataFrame({"user_id": ["A", "B"], "budget": [None, 9000]}), events_of(rows), homes)
    assert list(got.index) == ["A"]             # B 只看過一間
    a = got.loc["A"]
    assert (a["rent"], a["ping"], a["walk_m"], a["elevator"], a["balcony"]) == (13500, 15, 220, .5, 1)
    assert a["pet"] == pytest.approx(1 / 6) and a["save_rate"] == pytest.approx(2 / 6)
    assert a["seconds"] == 30 and a["compares"] == 1 and a["budget"] == 13000


def test_kmeans_finds_groups_that_are_really_there():
    rng, spots = np.random.default_rng(1), [(8000, .1, .1), (20000, .9, .1), (20000, .1, .9), (60000, .9, .9)]
    parts = [pd.DataFrame({c: rng.normal(1, .02, 60) for c in segments.FEATURES}).assign(rent=rent * rng.normal(1, .03, 60), budget=rent * rng.normal(1, .03, 60), pet=rng.normal(pet, .03, 60), elevator=rng.normal(lift, .03, 60)) for rent, pet, lift in spots]
    people, report = segments.cluster(pd.concat(parts, ignore_index=True))
    truth = np.repeat(range(4), 60)
    assert report["群數"] == 4 and segments.adjusted_rand_score(truth, people["cluster"]) > .99 and report["穩定度"] > .99
    assert people["name"].nunique() == 4 and people.loc[people["cluster"] == 1].index.max() < 60      # 編號由預算低的開始


def test_choose_uses_both_methods():
    ks, inertia = [2, 3, 4, 5, 6, 7], [100, 70, 40, 35, 31, 28]
    assert segments.elbow(ks, inertia) == 4
    assert segments.choose(ks, inertia, {2: .9, 3: .2, 4: .3, 5: .4, 6: .8, 7: .1}) == 5


def test_too_few_people_are_not_clustered(made, homes, db):
    simulate.save(db, {t: [x for x in rows if x["user_id"] <= "S00030"] for t, rows in made.items()})
    with pytest.raises(ValueError):
        segments.run(db, homes)


@pytest.mark.parametrize("last, visits, budget, first, score, segment", [
    (0, 8, 30000, 40, (5, 5, 5), "高價值活躍顧客"), (2, 5, 20000, 40, (5, 4, 4), "高價值活躍顧客"), (3, 5, 19999, 40, (4, 4, 3), "忠誠顧客"),
    (7, 4, 15000, 40, (3, 3, 3), "潛力顧客"), (13, 1, 10000, 13, (3, 2, 2), "新進顧客"), (13, 2, 10000, 14, (3, 2, 2), "潛力顧客"),
    (14, 2, 9999, 40, (2, 2, 1), "流失風險顧客"), (29, 1, 9999, 40, (2, 2, 1), "流失風險顧客"), (30, 0, 50000, 40, (1, 1, 5), "沉睡顧客")])
def test_rfm_edges(last, visits, budget, first, score, segment):
    ago = sorted({first, *range(last, last + visits)} if visits else {first, last})
    sessions = pd.DataFrame({"user_id": "A", "started_at": [f"{END - pd.Timedelta(days=d)}T23:30:00" for d in ago for _ in range(2)]})     # 一天來兩次只算一天
    got = segments.rfm(pd.DataFrame({"user_id": ["A"], "budget": [budget]}), sessions, events_of([]), END).loc["A"]
    assert (got["recency_days"], got["visit_days_30"]) == (last, visits)
    assert tuple(got[["r", "f", "m"]]) == score and got["segment"] == segment


def test_whole_run_keeps_sources_apart(db, made, homes):
    person(db, "R1", day="2026-12-25", budget=None, session=1)
    person(db, "R2", day="2026-12-25", budget=22000, session=2)
    simulate.save(db, made)
    report, scores = segments.run(db, homes)
    segments.run(db, homes)                                            # 重跑不會重複
    groups = marketing.read(db, "customer_clusters", SIMULATED)
    assert len(groups) == report["人數"] == sum(g["人數"] for g in report["各群"]) and len(groups) + report["資料太少沒分群"] == 400
    assert len(marketing.read(db, "rfm_scores", SIMULATED)) == len(scores) == 400
    assert segments.crossed(groups, marketing.read(db, "rfm_scores", SIMULATED)).to_numpy().sum() == len(groups)
    assert marketing.read(db, "rfm_scores", REAL).empty
    json.dumps(report)
    real, scores = segments.run(db, homes, REAL)
    assert real is None and list(scores.index) == ["R2"]                # R1 沒填預算也沒看過房源，算不出 M
    assert len(marketing.read(db, "customer_clusters", SIMULATED)) == len(groups)


def test_commands_write_the_files(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(paths, "MARKETING_DB", tmp_path / "marketing.db")
    monkeypatch.setattr(paths, "CLUSTERS_FILE", tmp_path / "clusters.json")
    where = ["x", "--listings", str(paths.ROOT / "demo" / "demo.db")]
    monkeypatch.setattr("sys.argv", [*where, "--people", "200", "--end", "2026-12-26"])
    simulate.main()
    monkeypatch.setattr("sys.argv", where)
    segments.main()
    assert json.loads((tmp_path / "clusters.json").read_text(encoding="utf-8"))["來源"] == SIMULATED
    assert "RFM：" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        marketing.homes(tmp_path / "沒有.db")
