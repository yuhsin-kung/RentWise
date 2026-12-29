"""房源狀態：待確認優先核對、異動歷史、新上架與降價、收藏變動、市場動態。假網站，不連網。"""

import sqlite3
from datetime import date, datetime

import pandas as pd
import pytest

from rentwise import clean, favorites, live, paths, pulse, store, ui
from rentwise import crawl_591 as c
from test_app import db as site_db, listing, open_app, page      # noqa: F401
from test_live import rows, source      # noqa: F401
from test_update import Site, db, row, sweep      # noqa: F401

NOW = datetime(2026, 12, 27, 12, 0)


def told(db, i):
    return [x[0] for x in db.execute("SELECT event FROM events WHERE id=? ORDER BY rowid", (i,))]


@pytest.fixture
def missing(db):
    """20 間都抓過，最近一次完整清單沒看到 1 號。"""
    everyone = Site({i: 12000 for i in range(1, 21)})
    sweep(db, everyone)
    c.crawl_details(db, everyone, None, None)
    sweep(db, Site({i: 12000 for i in range(2, 21)}))
    assert (row(db, 1)["missed"], row(db, 1)["listed"]) == (1, 1)
    return db


# ---------- 核對清單上消失的 ----------

def test_missing_home_that_is_still_there_goes_back_to_normal(missing):
    site = Site({1: 12000})
    c.crawl_details(missing, site, c.ASK_MOST, None, missing=True)
    assert site.details == [1]          # 只問消失的，其他 19 間不問
    assert (row(missing, 1)["missed"], row(missing, 1)["listed"]) == (0, 1) and "gone" not in told(missing, 1)


def test_missing_home_that_is_gone_is_hidden_but_kept(missing):
    c.crawl_details(missing, Site({}), c.ASK_MOST, None, missing=True)
    assert (row(missing, 1)["listed"], row(missing, 1)["rent"]) == (0, 12000) and row(missing, 1)["gone_at"]
    assert told(missing, 1) == ["new", "gone"]


def test_page_that_says_the_home_is_gone_counts_as_gone(missing):
    class Says:
        def get(self, url, params=None):
            return "<p>物件不存在</p>"
    c.crawl_details(missing, Says(), c.ASK_MOST, None, missing=True)
    assert row(missing, 1)["listed"] == 0


def test_unreadable_page_keeps_the_state_and_waits_in_line(missing):
    class Broken:
        def get(self, url, params=None):
            return "<p>系統忙碌</p>"
    c.crawl_details(missing, Broken(), c.ASK_MOST, None, missing=True)
    assert (row(missing, 1)["listed"], row(missing, 1)["missed"], row(missing, 1)["status"]) == (1, 1, "done") and row(missing, 1)["asked_at"]
    missing.execute("UPDATE listings SET missed=1 WHERE id=2")
    site = Site({1: 12000, 2: 12000})
    c.crawl_details(missing, site, 1, None, missing=True)
    assert site.details == [2]          # 沒問過的先問


def test_each_round_asks_only_so_many(missing):
    missing.execute("UPDATE listings SET missed=1")
    site = Site({i: 12000 for i in range(1, 21)})
    c.crawl_details(missing, site, 5, None, missing=True)
    assert len(site.details) == 5


def test_round_checks_missing_after_new_homes_and_before_the_sweep(db, monkeypatch):
    steps = []
    monkeypatch.setattr(c, "scan_new", lambda *a: steps.append("new"))
    monkeypatch.setattr(c, "crawl_details", lambda db, client, limit, only, fresh=False, missing=False: steps.append("fresh" if fresh else ("missing", limit) if missing else "rest"))
    monkeypatch.setattr(c, "scan_lists", lambda *a: steps.append("sweep"))
    c.auto_update(db, None)
    assert steps == ["new", "fresh", ("missing", c.ASK_MOST), "sweep", "rest"]


# ---------- 異動歷史 ----------

def test_price_terms_and_return_are_written_down(missing, monkeypatch):
    c.crawl_details(missing, Site({}), None, None, missing=True)
    c.scan_new(missing, Site({1: 11000}))
    c.crawl_details(missing, Site({1: 11000}), None, None, fresh=True)
    assert told(missing, 1)[:3] == ["new", "gone", "back"] and told(missing, 1).count("back") == 1
    missing.execute("UPDATE listings SET recheck=1, priority=1, deposit='一個月' WHERE id=2")
    real = c.parse_detail
    monkeypatch.setattr(c, "parse_detail", lambda html, i: real(html, i) | {"deposit": "二個月"})
    c.crawl_details(missing, Site({2: 10000}), None, None, fresh=True)
    found = [tuple(x) for x in missing.execute("SELECT event, rent, old_rent, note FROM events WHERE id=2 AND event != 'new' ORDER BY rowid")]
    assert found == [("price", 10000, 12000, None), ("terms", 10000, None, "押金")]


def test_old_database_gets_what_is_already_known_once(tmp_path):
    db = c.open_db(tmp_path / "x.db")
    db.execute("DELETE FROM meta")
    db.execute("INSERT INTO listings (id, status, rent, previous_rent, price_changed_at, found_at, listed, gone_at) VALUES (1,'done',9000,10000,'2026-12-22 10:00:00','2026-12-21 10:00:00',0,'2026-12-26 10:00:00')")
    db.commit()
    db.close()
    for _ in range(2):          # 開第二次不能重複補
        db = c.open_db(tmp_path / "x.db")
        assert [tuple(x) for x in db.execute("SELECT event, rent, old_rent FROM events ORDER BY at")] == [("new", 10000, None), ("price", 9000, 10000), ("gone", 9000, None)]
        db.close()


def test_history_is_told_in_plain_words():
    events = [dict(at="2026-12-21 10:00:00", event="new", rent=13500, old_rent=None, note=None), dict(at="2026-12-25 10:00:00", event="price", rent=12800, old_rent=13500, note=None),
              dict(at="2026-12-26 10:00:00", event="terms", rent=12800, old_rent=None, note="押金")]
    out = ui.history(events, 12800)
    assert "降價 700 元" in out and "出租條件有變：押金" in out and "本站首次看到" in out
    assert ui.history(events[:1], 13500) == ""         # 沒變過就不列


# ---------- 五種狀態 ----------

def test_missing_homes_are_marked_only_while_still_shown():
    df = pd.DataFrame(dict(id=[1, 2, 3], listed=1, missed=[0, 1, 1], last_seen_at=["2026-12-27 01:00:00", "2026-12-26 12:00:00", "2026-12-22 12:00:00"]))
    out = clean.hide_missing(df, "2026-12-26 18:51:21")
    assert out["listed"].tolist() == [1, 1, 0] and out["unconfirmed"].tolist() == [0, 1, 0]


def homes():
    base = dict(last_seen_at="2026-12-27 04:00:00", found_at="2026-12-27 04:00:00")
    return pd.DataFrame([listing(1, posted_at="2026-12-27", **base), listing(2, posted_at="2026-12-25", **base), listing(3, posted_at="2026-10-01", **base),
                         listing(4, posted_at="2026-10-01", previous_rent=18000, price_changed_at="2026-12-26 10:00:00", **base),
                         listing(5, posted_at="2026-10-01", previous_rent=18000, price_changed_at="2026-11-01 10:00:00", **base), listing(6, posted_at="2026-12-27", unconfirmed=1, **base)])


def test_new_and_reduced_homes():
    df = homes()
    store.add_news(df)
    assert df["new_today"].tolist() == [True, False, False, False, False, True]          # 3 號今天才看到，但十月就刊登了
    assert df["new_3days"].tolist() == [True, True, False, False, False, True]
    assert df["price_drop"].tolist() == [False, False, False, True, False, False]
    assert [store.state(x) for x in df.to_dict("records")] == [store.NEW] + [store.LISTED] * 4 + [store.UNCONFIRMED]


def test_empty_or_old_data_has_no_news():
    df = homes().drop(columns=["last_seen_at", "price_changed_at", "unconfirmed"]).iloc[:0]
    store.add_news(df)
    assert not len(df) and "price_drop" in df


@pytest.mark.parametrize("text,said", [("2026-12-27 11:25:00", "35 分鐘前"), ("2026-12-26 18:00:00", "18 小時前"), ("2026-12-24 12:00:00", "3 天前"), ("2026-12-27 12:00:00", "1 分鐘前"), ("2026-12-28 12:00:00", ""), (None, "")])
def test_ago(text, said):
    assert ui.ago(text, NOW) == said


def test_card_says_when_it_was_last_confirmed(monkeypatch):
    f = dict(last_seen_at="2026-12-26 18:00:00", unconfirmed=False)
    assert "18 小時前確認仍在刊登" in ui.fresh(f, NOW)
    assert "請先確認" in ui.fresh(f | {"unconfirmed": True}, NOW)
    monkeypatch.setattr(paths, "FAKE", True)
    assert ui.fresh(f, NOW) == ""


def test_corner_of_the_card_shows_one_thing():
    f = dict(posted_at="2026-12-20", rent=16000, previous_rent=18000)
    assert ui.moves(f | dict(price_drop=True, new_today=True)) == '<time class="cut">近期降 2,000 元</time>'
    assert "12/20" in ui.moves(f)


# ---------- 新上架的日期：過了午夜，或資料好幾天沒更新 ----------

@pytest.fixture
def clock(monkeypatch):
    """把今天調成指定的日期。"""
    return lambda text: monkeypatch.setattr(store, "today", lambda: date.fromisoformat(text))


@pytest.mark.parametrize("now,corner,today,recent", [
    ("2026-12-27", '<time class="new">今日新上架</time>', "今日新上架", "近三天上架"),
    ("2026-12-28", '<time class="new">12/27 新上架</time>', "12/27 新上架", "12/25～12/27 上架"),          # 過了午夜還沒更新
    ("2026-12-29", "<time>12/27 刊登</time>", "12/27 新上架", "12/25～12/27 上架"),                      # 兩天沒更新
    ("2027-01-03", "<time>12/27 刊登</time>", "12/27 新上架", "12/25～12/27 上架")])
def test_new_labels_follow_the_real_date(clock, now, corner, today, recent):
    clock(now)
    df = homes()
    store.add_news(df)
    assert ui.moves(store.record(df.iloc[0])).replace(" </time>", "</time>").replace("  ", " ") == corner
    assert store.until(df) == date(2026, 12, 27)
    assert (store.called("今日新上架", store.until(df)), store.called("近三天上架", store.until(df))) == (today, recent)
    assert store.called("近期降價", store.until(df)) == "近期降價"


def test_the_day_is_right_across_the_year_and_without_new_homes(clock):
    clock("2027-01-02")
    assert store.called("近三天上架", date(2027, 1, 1)) == "12/30～1/1 上架"
    df = homes().iloc[1:5].copy()
    store.add_news(df)
    assert not df["new_today"].any() and store.until(df) == date(2026, 12, 27)          # 當天沒有新刊登，就看資料最後更新的日期
    assert store.until(df.iloc[:0]) is None and store.called("今日新上架", None) == "今日新上架"


def test_today_is_taiwan_time(monkeypatch):
    class Fixed(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromisoformat("2026-12-28T16:30:00+00:00").astimezone(tz)          # 台灣已經是 29 日凌晨
    monkeypatch.setattr(store, "datetime", Fixed)
    assert store.today() == date(2026, 12, 29)


def test_relax_uses_the_same_name(clock):
    from rentwise import relax
    clock("2026-12-28")
    df, params = homes(), {"want": ["今日新上架"]}
    store.add_news(df)
    assert "12/27 新上架" in relax.said(params, store.until(df)) and relax.said({"want": ["有電梯"]}, None) == {"電梯": "要有"}
    assert relax.differences({}, params, store.until(df)) == [("12/27 新上架", "一定要", "不限")]


# ---------- 畫面 ----------

@pytest.fixture
def site(site_db):
    with sqlite3.connect(site_db) as conn:
        homes().to_sql("listings", conn, index=False, if_exists="replace")
        pd.DataFrame([("2026-12-21 10:00:00", 4, "new", 18000, None, None), ("2026-12-26 10:00:00", 4, "price", 16000, 18000, None)], columns=["at", "id", "event", "rent", "old_rent", "note"]).to_sql("events", conn, index=False)
        pd.DataFrame([("2026-12-27", "posted", "中正區", 7), ("2026-12-26", "gone", "中正區", 3)], columns=["day", "event", "district", "total"]).to_sql("pulse", conn, index=False)
    conn.close()
    return site_db


def test_unconfirmed_homes_are_listed_last(site):
    df = store.load(site)
    for sort in store.SORTS:
        assert store.search(df.assign(commute=1), sort=sort)["id"].iloc[-1] == 6


@pytest.mark.parametrize("want,expected", [("今日新上架", {1, 6}), ("近三天上架", {1, 2, 6}), ("近期降價", {4})])
def test_filters(site, want, expected):
    assert set(store.search(store.load(site), wants=[want])["id"]) == expected
    assert f"<b>{len(expected)}</b>" in page(open_app(want=want)) or str(len(expected)) in page(open_app(want=want))


@pytest.mark.parametrize("now,names", [("2026-12-27", ["今日新上架", "近三天上架"]), ("2026-12-28", ["12/27 新上架", "12/25～12/27 上架"]), ("2027-01-03", ["12/27 新上架", "12/25～12/27 上架"])])
def test_every_place_says_the_same_day(site, clock, now, names):
    clock(now)
    app = open_app(want="今日新上架")          # 舊連結照樣能用
    row, panel = app.button_group(key="want"), app.button_group(key="want_state")
    assert row.value == panel.value == ["今日新上架"] and panel.options == names and set(names) <= set(row.options)
    html = page(app)
    assert ("今日新上架" in html) == (now == "2026-12-27")
    assert app.query_params["want"] in ("今日新上架", ["今日新上架"])          # 網址不寫日期，分享出去隔天也不會失效


def test_choice_survives_midnight(site, clock):
    clock("2026-12-27")
    app = open_app()
    app.button_group(key="want_state").set_value(["今日新上架"]).run()
    assert app.query_params["want"] in ("今日新上架", ["今日新上架"])
    clock("2026-12-28")
    app.run()
    assert not app.exception and app.button_group(key="want").value == app.button_group(key="want_state").value == ["今日新上架"]
    app.button(key="more_clear").click().run()
    assert app.button_group(key="want").value == [] and "want" not in app.query_params


def test_detail_page_shows_the_history(site):
    assert "降價 2,000 元" in page(open_app(id="4"))
    assert 'class="history"' not in page(open_app(id="3"))
    assert "最近一次核對 591 清單時沒有看到這則刊登" in page(open_app(id="6"))


def test_saved_page_tells_what_changed(site):
    favorites.toggle(4, 18000, "降價的")
    favorites.toggle(3, 16000, "沒變的")
    favorites.toggle(77, 15000, "下架的")
    out = page(open_app(page="saved"))
    news = out[out.index('class="news"'):]
    news = news[:news.index("</div>")]
    assert "收藏有 2 則變動" in news and "收藏後降了 2,000 元" in news and "已下架" in news and "沒變的" not in news
    assert "找相似房源" in out


def test_match_page_leaves_out_unconfirmed(site, monkeypatch):
    from rentwise import quiz
    given = []
    real = quiz.prepare
    monkeypatch.setattr(quiz, "prepare", lambda df, *a: given.append(set(df["id"])) or real(df, *a))
    open_app(page="match")
    assert given and all(6 not in x for x in given)


def test_app_works_with_a_file_without_history(site_db):
    assert store.history(site_db, [1]) == {} and pulse.read(site_db) is None
    open_app(id="1"), open_app(page="market")


# ---------- 市場動態 ----------

def test_tally_ignores_homes_that_vanished_long_ago():
    listings = pd.DataFrame(dict(id=[1, 2, 3], posted_at="2026-12-26", district="士林區", last_seen_at=["2026-12-26 10:00:00", "2026-12-20 10:00:00", "2026-12-27 01:00:00"], is_duplicate=0, is_outlier=0, is_commercial=0))
    events = pd.DataFrame([("2026-12-27 01:00:00", 1, "gone", 1, None, None), ("2026-12-27 01:00:00", 2, "gone", 1, None, None), ("2026-12-27 01:00:00", 3, "price", 9, 10, None), ("2026-12-27 01:00:00", 3, "price", 11, 9, None)],
                          columns=["at", "id", "event", "rent", "old_rent", "note"])
    out = pulse.tally(listings, events).set_index(["day", "event"])["total"].to_dict()
    assert out == {("2026-12-26", "posted"): 3, ("2026-12-27", "gone"): 1, ("2026-12-27", "cut"): 1}


def test_days_without_records_are_zero():
    table = pd.DataFrame([("2026-12-27", "posted", "士林區", 5)], columns=["day", "event", "district", "total"])
    assert pulse.by_day(table, "posted", "2026-12-27").tolist() == [0] * 6 + [5]
    assert pulse.areas(table, "2026-12-27").to_dict() == {"士林區": 5}


def test_share_of_reduced_homes_uses_the_rent_before():
    df = pd.DataFrame(dict(rent=[7900.0] * 30 + [7000.0] * 30, previous_rent=[8500.0] * 30 + [None] * 30, price_drop=[True] * 30 + [False] * 30))
    assert pulse.cut_share(df) == []            # 各 30 間，樣本不夠就不說
    assert pulse.cut_share(pd.concat([df, df]))[0] == ("8,000 元以下", 0, 0)


# ---------- 公開版 ----------

def test_public_file_has_history_only_for_visible_homes(source):
    with sqlite3.connect(source / "app.db") as conn:
        pd.DataFrame(dict(at="2026-12-27", id=[1, 2], event="new", rent=1, old_rent=None, note=None)).to_sql("events", conn, index=False)
        pd.DataFrame(dict(day="2026-12-27", event="gone", district="士林區", total=[3])).to_sql("pulse", conn, index=False)
    conn.close()
    live.export(source / "out.db")
    assert rows(source / "out.db", "events")["id"].tolist() == [1] and rows(source / "out.db", "pulse")["total"].tolist() == [3]
