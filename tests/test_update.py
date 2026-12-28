"""新房源優先、下架偵測、改價與背景更新。假網站，不連網。"""

import sqlite3
from contextlib import closing
from datetime import datetime, timedelta

import pandas as pd
import pytest

from rentwise import clean, predict, train, update
from rentwise import crawl_591 as c


def card(i, rent=12000, age="5分鐘內更新", district="士林區", kind="獨立套房"):
    return (f'<div class="item" data-id="{i}"><a class="link" title="房{i}"></a> 近捷運 {kind} 8坪 3F/5F {district}-文林路 '
            f'{age} {rent:,} 元/月</div>')


class Site:
    """homes：{編號: 租金}，都在士林區獨立套房。"""

    def __init__(self, homes, gone=()):
        self.homes, self.gone, self.details = homes, set(gone), []

    def get(self, url, params=None):
        if params is None:
            i = int(url.rsplit("/", 1)[1])
            self.details.append(i)
            if i in self.gone or i not in self.homes:
                return None
            return (f'<h1>房{i}</h1><div class="house-price"><strong>{self.homes[i]:,}</strong></div><div class="pattern"><span>8坪</span></div>')
        if "sort" in params:
            shown = self.homes if params["region"] == 1 and params["page"] == 1 else {}
        else:
            shown = self.homes if (params["section"], params["kind"]) == (8, 2) else {}
        return f"<p>找到 {len(shown)} 間</p>" + "".join(card(i, r) for i, r in shown.items())


@pytest.fixture
def db(tmp_path):
    db = c.open_db(tmp_path / "c.db")
    db.execute("PRAGMA synchronous=OFF")      # 測試不必等寫入硬碟
    yield db
    db.close()


def sweep(db, site):
    # 時間戳只到秒，把之前看到的時間往前移，模擬隔天再掃
    db.execute("UPDATE listings SET last_seen_at='2026-01-01 00:00:00'")
    c.start_sweep(db)
    c.scan_lists(db, site, None)
    return c.finish_sweep(db)


def row(db, i):
    return dict(db.execute("SELECT * FROM listings WHERE id=?", (i,)).fetchone())


def test_list_facts():
    text = "溫馨套房 近捷運 獨立套房 10坪 頂樓加蓋/3F 中山區-伊通街87巷 距松江南京 224公尺 仲介 3小時內更新 22,800 元/月 (租金含水費)"
    assert c.list_facts(text) == {"district": "中山區", "kind": "獨立套房", "age": 180, "rent": 22800}
    assert c.list_facts("看不懂") == {"district": None, "kind": None, "age": None, "rent": None}


def test_gone_only_after_two_complete_sweeps(db):
    everyone = Site({i: 12000 for i in range(1, 21)})
    sweep(db, everyone)
    c.crawl_details(db, everyone, None, None)
    without_1 = Site({i: 12000 for i in range(2, 21)})
    assert sweep(db, without_1) == 0 and row(db, 1)["listed"] == 1
    assert sweep(db, without_1) == 1
    assert (row(db, 1)["listed"], row(db, 1)["status"], row(db, 1)["rent"]) == (0, "done", 12000)      # 資料留著可訓練
    assert row(db, 2)["listed"] == 1


def test_seen_again_resets_the_count(db):
    everyone, without_1 = Site({i: 12000 for i in range(1, 21)}), Site({i: 12000 for i in range(2, 21)})
    for site in (everyone, without_1, everyone, without_1):
        sweep(db, site)
    assert row(db, 1)["listed"] == 1


def test_interrupted_sweep_does_not_count(db):
    sweep(db, Site({1: 12000, 2: 12000}))

    class Stops(Site):
        def get(self, url, params=None):
            if params["section"] == 8:
                raise c.TimeUp
            return super().get(url, params)

    for _ in range(3):
        with pytest.raises(c.TimeUp):
            sweep(db, Stops({}))
        assert c.finish_sweep(db) is None
    assert row(db, 1)["missed"] == 0


def test_broken_website_does_not_mark_everything_gone(db):
    sweep(db, Site({i: 12000 for i in range(1, 21)}))
    for _ in range(3):
        assert sweep(db, Site({})) is None
    assert row(db, 1)["listed"] == 1


def test_new_and_repriced_homes_go_first(db):
    old = Site({1: 12000, 2: 13000})
    sweep(db, old)
    db.execute("UPDATE listings SET priority=0")        # 當成之前就排著隊的舊房源
    c.crawl_details(db, old, 1, None)
    done = next(i for i in (1, 2) if row(db, i)["status"] == "done")
    now = Site({1: 12000, 2: 13000, 9: 9000} | {done: 8000})
    c.scan_new(db, now)
    c.crawl_details(db, now, None, None, fresh=True)
    assert sorted(now.details) == sorted([done, 9])
    assert row(db, done)["rent"] == 8000 and row(db, done)["previous_rent"] in (12000, 13000)
    c.scan_new(db, now)
    now.details.clear()
    c.crawl_details(db, now, None, None, fresh=True)
    assert now.details == []        # 價格沒再變就不重抓


def test_new_scan_stops_at_last_visit(db):
    pages = []

    class Paged:
        def get(self, url, params=None):
            if params["region"] == 1:
                pages.append(params["page"])
            return card(params["page"], age=f"{params['page'] * 30}分鐘內更新")
    c.set_meta(db, "new_scan_1", c.stamp(datetime.now() - timedelta(minutes=60)))
    c.scan_new(db, Paged())
    assert pages == [1, 2, 3]       # 60 + 15 分鐘以內看完，第 3 頁已超過


def test_removed_home_keeps_its_data(db):
    site = Site({1: 12000})
    sweep(db, site)
    c.crawl_details(db, site, None, None)
    db.execute("UPDATE listings SET recheck=1, priority=1")
    c.crawl_details(db, Site({1: 12000}, gone=[1]), None, None)
    assert (row(db, 1)["status"], row(db, 1)["listed"], row(db, 1)["rent"]) == ("done", 0, 12000)


def test_old_database_is_upgraded(tmp_path):
    raw = sqlite3.connect(tmp_path / "old.db")
    raw.execute("CREATE TABLE listings (id INTEGER PRIMARY KEY, status TEXT, tries INTEGER, found_at TEXT)")
    raw.execute("INSERT INTO listings VALUES (1, 'done', 0, '2026-12-21 09:00:00')")
    raw.commit()
    raw.close()
    db = c.open_db(tmp_path / "old.db")
    assert (row(db, 1)["listed"], row(db, 1)["missed"], row(db, 1)["last_seen_at"]) == (1, 0, "2026-12-21 09:00:00")
    db.close()


def test_only_one_crawler(tmp_path):
    a, b = c.OnlyOne(tmp_path / "x.lock"), c.OnlyOne(tmp_path / "x.lock")
    assert a.acquire() and not b.acquire()
    a.close()
    assert b.acquire()
    b.close()


def test_rests_after_being_blocked(db):
    c.set_meta(db, "blocked_at", c.stamp())
    c.auto_update(db, None)         # 不會碰到網站


def test_listings_found_by_sweep_do_not_jump_the_queue(db):
    sweep(db, Site({1: 12000, 2: 12000}))
    assert row(db, 1)["priority"] == 0


def test_listings_missing_from_latest_sweep_are_fetched_last(db):
    c.set_meta(db, "sweep_started", "2026-12-22 20:00:00")
    for i in range(1, 21):
        seen = "2026-12-21 09:00:00" if i % 2 else "2026-12-22 21:00:00"
        db.execute("INSERT INTO listings (id, status, district, last_seen_at) VALUES (?, 'pending', '板橋區', ?)", (i, seen))
    asked = []

    class Spy:
        def get(self, url, params=None):
            asked.append(int(url.rsplit("/", 1)[1]))
    c.crawl_details(db, Spy(), None, None)
    assert len(asked) == 20 and all(i % 2 == 0 for i in asked[:10])


def test_loop_keeps_going_until_everything_is_done(db, monkeypatch):
    rounds = []

    def one_round(db, client):
        rounds.append(client.deadline)
        if len(rounds) < 3:
            raise c.TimeUp
        db.execute("UPDATE listings SET status='done'")
        return True
    db.execute("INSERT INTO listings (id, status) VALUES (1, 'pending')")
    monkeypatch.setattr(c, "auto_update", one_round)
    c.loop(db, c.Client(2))
    assert len(rounds) == 3


def test_loop_stops_when_blocked(db):
    c.set_meta(db, "blocked_at", c.stamp())
    c.loop(db, c.Client(2))         # 被限制就結束，不會一直重試


def test_time_limit_stops_before_next_request():
    with pytest.raises(c.TimeUp):
        c.Client(2, minutes=-1).get("https://example.test")


def test_sleeping_does_not_use_up_the_time(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(c.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(c.time, "sleep", lambda s: None)
    client = c.Client(2, minutes=50)

    class Page:
        status_code, text = 200, "ok"
    client.session.get = lambda *a, **k: Page()
    clock[0] += 60
    assert client.get("x") == "ok"
    clock[0] += 7200                # 睡了兩小時
    assert client.get("x") == "ok"
    for _ in range(49):
        clock[0] += 60
        client.get("x")
    clock[0] += 60
    with pytest.raises(c.TimeUp):
        client.get("x")


def test_new_homes_get_predictions_and_old_ones_stay(tmp_path, monkeypatch):
    app = tmp_path / "app.db"
    monkeypatch.setattr(train, "APP_DB", app)
    monkeypatch.setattr(predict, "load_model", lambda path: {"bands": {"全部": [-.2, -.1, .1, .2]}})
    monkeypatch.setattr(predict, "predict_rent", lambda bundle, df: pd.Series(20000.0, df.index))
    base = dict(kind="雅房", rent=9000, is_outlier=0, is_duplicate=0, is_commercial=0, kind_conflict=None)
    with closing(sqlite3.connect(app)) as raw, raw:
        clean.replace_table(raw, "listings", pd.DataFrame([{**base, "id": 1}, {**base, "id": 2}, {**base, "id": 3, "is_outlier": 1}]))
        clean.replace_table(raw, "predictions", pd.DataFrame({"id": [1], "predicted_rent": [10000.0]}))
    assert update.fill_predictions() == 1
    with closing(sqlite3.connect(app)) as raw, raw:
        assert raw.execute("SELECT id, predicted_rent, rent_low, rent_high FROM predictions ORDER BY id").fetchall() == [
            (1, 10000, 9000, 11000), (2, 20000, 18000, 22000)]


def test_homes_without_photos_are_fetched_again_only_once(db):
    db.execute("INSERT INTO listings (id, status, listed, images) VALUES (71, 'done', 1, '[]'), (72, 'done', 1, '[\"a.jpg\"]'), (73, 'done', 0, NULL)")
    c.retry_photos(db)
    again = lambda: [r["id"] for r in db.execute("SELECT id FROM listings WHERE recheck=1 AND id > 70")]
    assert again() == [71]
    db.execute("UPDATE listings SET recheck=0")
    c.retry_photos(db)
    assert again() == []


@pytest.fixture
def steps(monkeypatch, tmp_path):
    """整輪更新，每一步都是假的，只記順序。"""
    done = []
    monkeypatch.setattr(update.crawl_591, "main", lambda args: done.append("crawl"))
    monkeypatch.setattr(update.clean, "main", lambda: done.append("clean"))
    monkeypatch.setattr(update.train, "main", lambda: done.append("train"))
    monkeypatch.setattr(update, "fill_predictions", lambda: done.append("fill") or 0)
    monkeypatch.setattr(update.store, "ready", lambda path, fresh: done.append("ready") or [])
    monkeypatch.setattr(update.live, "publish", lambda: done.append("publish"))
    monkeypatch.setattr(update, "model_age_days", lambda: 1)
    monkeypatch.setattr(update, "ROOT", tmp_path)
    monkeypatch.delenv(update.AUTO, raising=False)
    return done


def test_update_only_publishes_when_switched_on(steps, monkeypatch, tmp_path):
    update.run(1)
    assert steps == ["crawl", "clean", "fill", "ready"]
    steps.clear()
    (tmp_path / ".env").write_text(f"{update.AUTO}=1", encoding="utf-8")
    update.run(1)
    assert steps[-1] == "publish"


def test_old_model_is_trained_again(steps, monkeypatch):
    monkeypatch.setattr(update, "model_age_days", lambda: 8)
    update.run(1)
    assert "train" in steps and "fill" not in steps


def test_failed_update_is_not_published(steps, monkeypatch):
    monkeypatch.setenv(update.AUTO, "1")

    def broken():
        raise ValueError("清洗失敗")
    monkeypatch.setattr(update.clean, "main", broken)
    monkeypatch.setattr(update.sys, "argv", ["update"])
    with pytest.raises(SystemExit):
        update.main()
    assert "publish" not in steps


def test_model_age_counts_days(tmp_path, monkeypatch):
    import os
    import time
    monkeypatch.setattr(train, "MODEL_FILE", tmp_path / "m.joblib")
    assert update.model_age_days() == float("inf")
    (tmp_path / "m.joblib").touch()
    os.utime(tmp_path / "m.joblib", (time.time() - 3 * 86400,) * 2)
    assert 2.9 < update.model_age_days() < 3.1


def test_runs_without_a_window_and_logs_to_a_file(steps, monkeypatch, tmp_path):
    """排程用 pythonw 執行，沒有畫面，紀錄要寫進檔案；太大就重開一份。"""
    log = tmp_path / "data" / "update.log"
    monkeypatch.setattr(update, "LOG_FILE", log)
    monkeypatch.setattr(update.sys, "argv", ["update", "--minutes", "5"])
    errors = update.sys.stderr
    for before in ("", "舊紀錄" * 700_000):
        log.parent.mkdir(exist_ok=True)
        log.write_text(before, encoding="utf-8")
        monkeypatch.setattr(update.sys, "stdout", None)
        try:
            update.main()
        finally:
            update.sys.stdout.close()
            update.sys.stderr = errors
        text = log.read_text(encoding="utf-8")
        assert "更新完成" in text and "舊紀錄" not in text
    monkeypatch.undo()
