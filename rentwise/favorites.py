"""收藏和比較。存在這台電腦的 data/favorites.db，和房源資料分開，更新房源不會動到。"""

import re
import sqlite3
from contextlib import closing
from datetime import datetime

from rentwise import paths

MOST = 4            # 最多並排幾間，再多就看不清楚
FULL = f"一次最多比較 {MOST} 間房源。若想加入其他房源，請先移出一間。"
ACTION = re.compile(r"(save|compare):(\d{1,15})")


def _open():
    paths.FAVORITES_DB.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(paths.FAVORITES_DB, timeout=15)
    # rent、title 是收藏當下的樣子：改價時能比較，下架後還認得出來
    db.execute("CREATE TABLE IF NOT EXISTS favorites (id INTEGER PRIMARY KEY, saved_at TEXT NOT NULL, rent INTEGER, title TEXT, compared INTEGER NOT NULL DEFAULT 0)")
    return db


def saved():
    """{編號: {saved_at, rent, title, compared}}，最近收藏的在前。"""
    with closing(_open()) as db:
        lines = db.execute("SELECT id, saved_at, rent, title, compared FROM favorites ORDER BY saved_at DESC, id DESC").fetchall()
    return {x[0]: {"saved_at": x[1], "rent": x[2], "title": x[3], "compared": bool(x[4])} for x in lines}


def _room(db):
    return db.execute("SELECT COUNT(*) FROM favorites WHERE compared = 1").fetchone()[0] < MOST


def toggle(number, rent=None, title=None):
    """收藏或取消。新收藏的會自動放進比較，直到放滿。"""
    number = int(number)        # 表格裡取出來的是 numpy 整數，SQLite 不收
    rent = None if rent is None or rent != rent else int(rent)
    with closing(_open()) as db, db:
        if db.execute("DELETE FROM favorites WHERE id = ?", (number,)).rowcount:
            return False
        db.execute("INSERT INTO favorites VALUES (?, ?, ?, ?, ?)", (number, datetime.now().isoformat(), rent, title, _room(db)))
        return True


def toggle_compare(number):
    """放進或移出比較。已經放滿時回傳提醒文字。"""
    with closing(_open()) as db, db:
        now = db.execute("SELECT compared FROM favorites WHERE id = ?", (number,)).fetchone()
        if now is None:
            return None
        if not now[0] and not _room(db):
            return FULL
        db.execute("UPDATE favorites SET compared = ? WHERE id = ?", (not now[0], number))


def act(text, df):
    """處理畫面上按的愛心和比較鈕。text 來自瀏覽器，格式不對就不理。"""
    match = ACTION.fullmatch(str(text))
    if not match:
        return None
    number = int(match[2])
    if match[1] == "compare":
        return toggle_compare(number)
    line = df[df["id"] == number]
    if len(line):
        toggle(number, int(line.iloc[0]["rent"]), str(line.iloc[0]["title"]))
    elif number in saved():         # 已經下架，只能取消
        toggle(number)
    return None
