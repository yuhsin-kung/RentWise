"""打開一間房源時，當場問 591 這間還在不在。只在自己的電腦使用，公開版不會問。

一次只問一間、只問一次，問過的 10 分鐘內不重問；兩次至少隔 3 秒。被 591 限制時停 6 小時，不繞過。
結果存在 data/alive.db，不動爬蟲的資料庫。已下架的馬上從列表拿掉；之後掃清單又看到，就會自己回來。
"""

import sqlite3
import threading
import time
from contextlib import closing
from datetime import datetime, timedelta

import requests

from rentwise import paths
from rentwise.crawl_591 import BASE, REST_HOURS

ALIVE_DB = paths.ROOT / "data" / "alive.db"
FRESH = 10          # 分鐘
GAP = 3             # 秒
HERE, GONE, UNSURE = "here", "gone", "unsure"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; RentWise-student-research/1.0)", "Accept-Language": "zh-TW,zh;q=0.9"}
_lock, _last = threading.Lock(), 0.0


def stamp(moment=None):
    return (moment or datetime.now()).strftime("%Y-%m-%d %H:%M:%S")


def connect():
    ALIVE_DB.parent.mkdir(exist_ok=True)
    db = sqlite3.connect(ALIVE_DB, timeout=15)
    db.execute("CREATE TABLE IF NOT EXISTS checks (id INTEGER PRIMARY KEY, state TEXT, at TEXT)")      # id 0 記被限制的時間
    return db


def read(code, html):
    """看 591 的回應判斷。看不懂就說不確定，不能當成下架。"""
    if code in (404, 410) or (code == 200 and "物件不存在" in html):
        return GONE
    return HERE if code == 200 and "house-price" in html else UNSURE


def blocked(db):
    """最近被限制過就先不問；爬蟲那邊被限制也算。"""
    since = stamp(datetime.now() - timedelta(hours=REST_HOURS))
    if db.execute("SELECT 1 FROM checks WHERE id=0 AND at>=?", (since,)).fetchone():
        return True
    try:
        with closing(sqlite3.connect(f"file:{paths.CRAWL_DB.as_posix()}?mode=ro", uri=True, timeout=5)) as crawl:
            return bool(crawl.execute("SELECT 1 FROM meta WHERE key='blocked_at' AND value>=?", (since,)).fetchone())
    except sqlite3.Error:
        return False


def check(number, get=requests.get):
    """回傳 (狀態, 幾點確認的)。"""
    global _last
    number = int(number)          # 資料表讀出來的是 numpy 整數，SQLite 不認得
    with _lock, closing(connect()) as db:
        old = db.execute("SELECT state, at FROM checks WHERE id=? AND at>=?", (number, stamp(datetime.now() - timedelta(minutes=FRESH)))).fetchone()
        if old:
            return old
        if blocked(db):
            return UNSURE, stamp()
        time.sleep(max(0, _last + GAP - time.monotonic()))
        try:
            answer = get(f"{BASE}/{number}", headers=HEADERS, timeout=8)
            code, html = answer.status_code, answer.text
        except requests.RequestException:
            code, html = 0, ""
        _last = time.monotonic()
        state, now = read(code, html), stamp()
        if code in (401, 403, 429):
            db.execute("INSERT OR REPLACE INTO checks VALUES (0, 'blocked', ?)", (now,))
        if state != UNSURE:
            db.execute("INSERT OR REPLACE INTO checks VALUES (?,?,?)", (number, state, now))
        db.commit()
        return state, now


def still_here(df, away):
    """拿掉當場確認過已下架的。確認之後掃清單又看到的，代表重新上架，要留著。away：gone() 的結果。"""
    if not away:
        return df
    asked = df["id"].map(away)
    return df[~(asked.notna() & (df["last_seen_at"].fillna("") < asked.fillna("")))] if "last_seen_at" in df else df[asked.isna()]


def gone():
    """確認過已下架的房源：{編號: 確認時間}。"""
    if paths.DEMO or not ALIVE_DB.exists():
        return {}
    with closing(connect()) as db:
        return dict(db.execute("SELECT id, at FROM checks WHERE state=?", (GONE,)))
