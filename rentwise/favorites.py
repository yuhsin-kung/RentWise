"""收藏和比較。存在這台電腦的 data/favorites.db，和房源資料分開，更新房源不會動到。

公開示範版很多人共用同一台主機，所以改存在每位訪客自己的瀏覽器：開頁時由 actions.js 讀出來交給 restore()，
有變動再由 for_browser() 交回去存。主機上不留任何人的收藏。
"""

import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime

import streamlit as st

from rentwise import paths, visitor

MOST = 4            # 最多並排幾間，再多就看不清楚
FULL = f"一次最多比較 {MOST} 間房源。若想加入其他房源，請先移出一間。"
ACTION = re.compile(r"(save|compare):(\d{1,15})")


TABLE = "CREATE TABLE IF NOT EXISTS favorites (id INTEGER PRIMARY KEY, saved_at TEXT NOT NULL, rent INTEGER, title TEXT, compared INTEGER NOT NULL DEFAULT 0)"
MINE = "my_favorites"       # 示範版：這位訪客的收藏，[[id, saved_at, rent, title, compared]]
LIMIT = 200                 # 示範版：最多收回幾筆，免得有人塞大量資料


@contextmanager
def _open():
    """開啟收藏，離開時存檔並關閉。"""
    if paths.DEMO:
        db = sqlite3.connect(":memory:")
    else:
        file = visitor.favorites_file()
        file.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(file, timeout=15)
    try:
        # rent、title 是收藏當下的樣子：改價時能比較，下架後還認得出來
        db.execute(TABLE)
        if paths.DEMO:
            db.executemany("INSERT INTO favorites VALUES (?, ?, ?, ?, ?)", st.session_state.get(MINE, []))
        with db:
            yield db
        if paths.DEMO and MINE in st.session_state:
            st.session_state[MINE] = [list(x) for x in db.execute("SELECT * FROM favorites")]
    finally:
        db.close()


def ready():
    """示範版要等瀏覽器把收藏交過來，才知道這位訪客收藏了什麼。"""
    return not paths.DEMO or MINE in st.session_state


def for_browser():
    """要存回瀏覽器的內容；還沒讀到舊的之前給 None，避免把舊收藏蓋掉。"""
    return json.dumps(st.session_state[MINE], ensure_ascii=False) if MINE in st.session_state else None


def read(text):
    """讀瀏覽器或檔案裡的收藏。內容可能被改過，格式不對的整筆略過。回傳 {編號: 一筆}。"""
    try:
        lines = json.loads(text)
    except (TypeError, ValueError):
        lines = []
    kept = {}
    for x in (lines if isinstance(lines, list) else [])[:LIMIT]:
        if (isinstance(x, list) and len(x) == 5 and type(x[0]) is int and 0 < x[0] < 10 ** 15 and isinstance(x[1], str)
                and (x[2] is None or type(x[2]) is int and 0 <= x[2] < 10 ** 9) and (x[3] is None or isinstance(x[3], str)) and x[4] in (0, 1)):
            kept[x[0]] = [x[0], x[1][:40], x[2], x[3] and x[3][:200], int(x[4])]
    return kept


def restore(text):
    """收下瀏覽器存的收藏。"""
    kept = read(text)
    for x in [x for x in kept.values() if x[4]][MOST:]:
        x[4] = 0
    st.session_state[MINE] = list(kept.values())


def export():
    """匯出的檔案內容，另一台電腦或瀏覽器可以匯入。"""
    with _open() as db:
        return json.dumps([list(x) for x in db.execute("SELECT * FROM favorites ORDER BY saved_at DESC, id DESC")], ensure_ascii=False, indent=1)


def merge(text):
    """匯入收藏：已經有的不動，新的加進來，比較放滿了就只收藏。回傳加了幾間；檔案讀不懂是 None。"""
    new, mine = read(text), saved()
    if not new:
        return None
    added = [x for n, x in new.items() if n not in mine][:max(0, LIMIT - len(mine))]
    with _open() as db:
        for x in added:
            db.execute("INSERT INTO favorites VALUES (?, ?, ?, ?, ?)", (*x[:4], int(x[4] and _room(db))))
    return len(added)


def saved():
    """{編號: {saved_at, rent, title, compared}}，最近收藏的在前。"""
    with _open() as db:
        lines = db.execute("SELECT id, saved_at, rent, title, compared FROM favorites ORDER BY saved_at DESC, id DESC").fetchall()
    return {x[0]: {"saved_at": x[1], "rent": x[2], "title": x[3], "compared": bool(x[4])} for x in lines}


def _room(db):
    return db.execute("SELECT COUNT(*) FROM favorites WHERE compared = 1").fetchone()[0] < MOST


def toggle(number, rent=None, title=None):
    """收藏或取消。新收藏的會自動放進比較，直到放滿。"""
    number = int(number)        # 表格裡取出來的是 numpy 整數，SQLite 不收
    rent = None if rent is None or rent != rent else int(rent)
    with _open() as db:
        added = not db.execute("DELETE FROM favorites WHERE id = ?", (number,)).rowcount
        if added:
            db.execute("INSERT INTO favorites VALUES (?, ?, ?, ?, ?)", (number, datetime.now().isoformat(), rent, title, _room(db)))
    visitor.log("favorite" if added else "unfavorite", number, rent)
    return added


def remove(numbers):
    """一次拿掉好幾筆，用來清除已經看不到的收藏。"""
    with _open() as db:
        db.executemany("DELETE FROM favorites WHERE id = ?", [(int(n),) for n in numbers])


def toggle_compare(number):
    """放進或移出比較。已經放滿時回傳提醒文字。"""
    with _open() as db:
        now = db.execute("SELECT compared, rent FROM favorites WHERE id = ?", (number,)).fetchone()
        if now is None:
            return None
        if not now[0] and not _room(db):
            return FULL
        db.execute("UPDATE favorites SET compared = ? WHERE id = ?", (not now[0], number))
    if not now[0]:
        visitor.log("compare", number, now[1])


def add_to_compare(number, rent=None, title=None):
    """「加入比較」：還沒收藏的一起收藏；已經在比較裡就移出，收藏留著。放滿時回傳提醒文字。"""
    number, now = int(number), saved().get(int(number))
    if now is None:
        with _open() as db:
            if not _room(db):
                return FULL
        toggle(number, rent, title)
        visitor.log("compare", number, rent)
        return None
    return toggle_compare(number)


def act(text, df):
    """處理畫面上按的愛心和比較鈕。text 來自瀏覽器，格式不對就不理。"""
    match = ACTION.fullmatch(str(text))
    if not match:
        return None
    number = int(match[2])
    line = df[df["id"] == number]
    if match[1] == "compare":
        return add_to_compare(number, int(line.iloc[0]["rent"]), str(line.iloc[0]["title"])) if len(line) else toggle_compare(number)
    if len(line):
        toggle(number, int(line.iloc[0]["rent"]), str(line.iloc[0]["title"]))
    elif number in saved():         # 已經下架，只能取消
        toggle(number)
    return None
