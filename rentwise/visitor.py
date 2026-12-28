"""大數據課期末：體驗者的代號、同意狀態和操作記錄。只在自己的電腦用，公開版完全不記。

一台電腦同時只有一位體驗者，現在是誰、同不同意，存在 data/visitor.json。點連結會重新開頁，所以不能只記在頁面裡。
記錄寫進 data/marketing.db，來源是真人。記不進去時只留警告，不影響找房。
"""

import json
import logging
import math
import re
import sqlite3
from datetime import datetime, timedelta

import pandas as pd

from rentwise import marketing, paths

NEW, YES, PAUSED, NO = "new", "yes", "paused", "no"         # 還沒問、記錄中、先停止、不同意
APART = timedelta(minutes=30)                                # 隔這麼久沒操作，再來就算另一次造訪
LONGEST = 86400
COLUMNS = ["angry", "disgust", "fear", "happy", "calm", "sad", "surprise"]       # 和 emotion.LABELS 同一個順序
CODE = re.compile(r"R-(\d{2,6})")
log_file = logging.getLogger(__name__)


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _read():
    try:
        kept = json.loads(paths.VISITOR_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        kept = {}
    kept = kept if isinstance(kept, dict) else {}
    status, who, number, plan = (kept.get(k) for k in ("status", "user_id", "next", "plan"))
    who = who if isinstance(who, str) and CODE.fullmatch(who) else None
    status = status if status in (YES, PAUSED) and who or status in (NEW, NO) else NEW
    return {"status": status, "user_id": who if status in (YES, PAUSED) else None, "next": number if type(number) is int and number > 0 else 1, "plan": plan if status in (YES, PAUSED) and _is_plan(plan) else None,
            **{k: n if type(n := kept.get(k)) is int and n > 0 else 0 for k in ("guest", "guests")}}          # 第幾位輪流體驗的訪客（0 是這台電腦原本的使用者）、總共到第幾位


def _is_plan(plan):
    """推薦評分的名單：{"homes": 看的順序, "arms": {"A": [編號], …}}。"""
    ids = lambda x: isinstance(x, list) and all(type(n) is int for n in x)
    return isinstance(plan, dict) and ids(plan.get("homes")) and isinstance(plan.get("arms"), dict) and all(ids(x) for x in plan["arms"].values())


def _write(**changes):
    now = {**_read(), **changes}
    paths.VISITOR_FILE.parent.mkdir(parents=True, exist_ok=True)
    spare = paths.VISITOR_FILE.with_suffix(".tmp")
    spare.write_text(json.dumps(now), encoding="utf-8")
    spare.replace(paths.VISITOR_FILE)


def status():
    return NO if paths.DEMO else _read()["status"]


def who():
    """現在這位的代號，沒有參加就是 None。"""
    return None if paths.DEMO else _read()["user_id"]


def on():
    """現在有沒有在記錄。"""
    return status() == YES


def shelf():
    """收藏和最近看過要放在誰名下：代號，或換人之後沒有參加的訪客；None 是這台電腦原本的使用者。"""
    if paths.DEMO:
        return None
    now = _read()
    return now["user_id"] or (_guest(now["guest"]) if now["guest"] else None)


def _guest(number):
    return f"guest-{number:02d}"


def _shelf_file(name):
    return paths.FAVORITES_DB.with_name(f"favorites-{name}.db") if name else paths.FAVORITES_DB


def favorites_file():
    """每位體驗者的收藏分開放；沒換過人時用原本的收藏。"""
    return _shelf_file(shelf())


def visiting():
    """現在是不是換人之後、沒有參加研究的訪客。"""
    return not paths.DEMO and who() is None and _read()["guest"] > 0


def _clear_guests(*numbers):
    """訪客沒有代號，換人後就回不去了，收藏不留。刪不掉也不影響下一位，因為編號不會重複。"""
    for number in numbers:
        if number:
            try:
                _shelf_file(_guest(number)).unlink(missing_ok=True)
            except OSError:
                log_file.warning("訪客的收藏沒有刪掉", exc_info=True)


def _empty_shelf():
    """給下一位一個空的收藏，回傳要寫進 visitor.json 的內容。原本的收藏不動。"""
    now = _read()
    number = max(now["guest"], now["guests"]) + 1
    _clear_guests(now["guest"], number)
    return {"guest": number, "guests": number}


def go_home():
    """結束輪流體驗，回到這台電腦原本的收藏。"""
    _clear_guests(_read()["guest"])
    _write(status=NO, user_id=None, plan=None, guest=0)


# ---------- 試測和正式研究 ----------

def formal():
    """現在是不是正式研究的期間。"""
    return _now() >= marketing.FORMAL_FROM


def pilot():
    """現在這位是不是試測。沒有人參加是 None。"""
    code = who()
    if not code:
        return None
    try:
        with marketing.connect() as db:
            row = db.execute("SELECT pilot FROM users WHERE user_id = ?", (code,)).fetchone()
        return bool(row[0]) if row else None
    except sqlite3.Error:
        log_file.warning("讀不到試測標示", exc_info=True)
        return None


# ---------- 同意、停止、換人、刪除 ----------

def agree():
    """同意後給一個新代號，回傳代號。用過的號碼不再用。"""
    with marketing.connect() as db:
        used = [int(m[1]) for (x,) in db.execute("SELECT user_id FROM users WHERE source = ?", (marketing.REAL,)) if (m := CODE.fullmatch(x))]
        number = max([_read()["next"], *(n + 1 for n in used)])
        code, now = f"R-{number:02d}", _now()
        marketing.add(db, "users", [{"user_id": code, "source": marketing.REAL, "created_at": now, "consent_at": now, "pilot": int(now < marketing.FORMAL_FROM)}])
    _write(status=YES, user_id=code, next=number + 1, plan=None)
    return code


def decline():
    _write(status=NO, user_id=None, plan=None)


def pause():
    if who():
        _write(status=PAUSED)


def resume():
    if who():
        _write(status=YES)


def next_person():
    """換下一位：重新問一次要不要參加，收藏從空的開始。有代號的，資料留著。"""
    _write(status=NEW, user_id=None, plan=None, **_empty_shelf())


def forget():
    """刪掉這位的全部紀錄和收藏。其他表會跟著 users 一起刪。"""
    code, own = who(), favorites_file()
    if not code:
        return
    with marketing.connect() as db:
        db.execute("DELETE FROM users WHERE user_id = ? AND source = ?", (code, marketing.REAL))
    own.unlink(missing_ok=True)
    _write(status=NO, user_id=None, plan=None, **_empty_shelf())


# ---------- 記錄 ----------

def _visit(db, code, now):
    """這次造訪的編號。離上一個操作太久就開新的。"""
    last = db.execute("SELECT session_id, COALESCE(ended_at, started_at) FROM sessions WHERE user_id = ? ORDER BY session_id DESC LIMIT 1", (code,)).fetchone()
    if last and datetime.fromisoformat(now) - datetime.fromisoformat(last[1]) < APART:
        db.execute("UPDATE sessions SET ended_at = ? WHERE session_id = ?", (now, last[0]))
        return last[0]
    return db.execute("INSERT INTO sessions (user_id, started_at, ended_at) VALUES (?, ?, ?)", (code, now, now)).lastrowid


def _save(write):
    """write(db, 共同欄位) 做實際的寫入，回傳它的結果；沒在記錄或寫不進去就是 None。"""
    if not on():
        return None
    code, now = who(), _now()
    try:
        with marketing.connect() as db:
            return write(db, {"session_id": _visit(db, code, now), "user_id": code, "at": now})
    except sqlite3.IntegrityError:          # 資料庫重建過，這個代號已經不在
        next_person()
    except sqlite3.Error as error:
        log_file.warning("操作沒有記到：%s", error)
    return None


def _put(db, table, line):
    names = list(line)
    return db.execute(f"INSERT INTO {table} ({', '.join(names)}) VALUES ({', '.join('?' * len(names))})", list(line.values())).lastrowid


def _whole(value):
    """表格裡取出來的是 numpy 數字，SQLite 不收；沒有的是 None。"""
    return None if value is None or value != value else int(value)


def log(action, listing=None, rent=None, seconds=None, detail=None):
    """記一個操作，回傳這筆的編號。"""
    return _save(lambda db, same: _put(db, "events", {**same, "action": action, "listing_id": _whole(listing), "rent": _whole(rent), "seconds": seconds, "detail": detail}))


def searched(conditions):
    """記搜尋條件。和這次造訪上一次搜尋一樣就不重複記，例如看完房源回到清單。"""
    said = json.dumps({k: v for k, v in conditions.items() if v}, ensure_ascii=False)
    if said == "{}":
        return None

    def write(db, same):
        last = db.execute("SELECT detail FROM events WHERE session_id = ? AND action = 'search' ORDER BY event_id DESC LIMIT 1", (same["session_id"],)).fetchone()
        return None if last and last[0] == said else _put(db, "events", {**same, "action": "search", "detail": said})
    return _save(write)


def watched(listing, rent, seconds, row=None):
    """看了幾秒。同一次開頁只有一筆，之後更新秒數。row 是上次回傳的編號。"""
    try:
        seconds = float(seconds)
    except (TypeError, ValueError):
        return row
    if not math.isfinite(seconds) or not 0 < seconds <= LONGEST:
        return row

    def write(db, same):
        if row and db.execute("UPDATE events SET seconds = MAX(seconds, ?) WHERE event_id = ? AND user_id = ? AND action = 'view'", (seconds, row, same["user_id"])).rowcount:
            return row
        return _put(db, "events", {**same, "action": "view", "listing_id": _whole(listing), "rent": _whole(rent), "seconds": seconds})
    return _save(write) or row


def rate(listing, liking):
    """喜好評分，5 是非常喜歡。同一次造訪改了就換成新的；None 是取消。"""
    def write(db, same):
        db.execute("DELETE FROM feedback WHERE session_id = ? AND listing_id = ?", (same["session_id"], _whole(listing)))
        return _put(db, "feedback", {**same, "listing_id": _whole(listing), "liking": int(liking)}) if liking else None
    return _save(write)


def rated(listing):
    """這位最近一次給這間幾分，沒評過是 None。"""
    if not on():
        return None
    with marketing.connect() as db:
        line = db.execute("SELECT liking FROM feedback WHERE user_id = ? AND listing_id = ? ORDER BY feedback_id DESC LIMIT 1", (who(), _whole(listing))).fetchone()
    return line and line[0]


def felt(stage, kept, listing=None):
    """一段時間的表情平均。kept 是 emotion.Watch.result() 的結果。"""
    return _save(lambda db, same: _put(db, "emotion_logs", {**same, "listing_id": _whole(listing), "stage": stage, "seconds": round(float(kept["seconds"]), 1), "reads": int(kept["reads"]),
                                                            **{c: round(float(v), 4) for c, v in zip(COLUMNS, kept["shares"])}}))


def priced(stage, position, listing, liking, would_save=None, detail=None):
    """價格揭露實驗的一次評分。"""
    return _save(lambda db, same: _put(db, "experiments", {**same, "experiment": "price", "arm": stage, "position": position, "listing_id": _whole(listing), "liking": liking,
                                                           "would_save": None if would_save is None else int(would_save), "detail": _text(detail)}))


# ---------- 租屋偏好探索 ----------

def explore_start(needs, camera):
    """開始一次探索，回傳編號；沒在記錄是 None。"""
    return _save(lambda db, same: _put(db, "explore_runs", {**same, "camera": int(camera), "needs": _text(needs)}))


def explore_add(table, run, **line):
    """記一間、一題或一段表情。run 是 explore_start 給的編號。"""
    if run:
        return _save(lambda db, same: _put(db, table, {"run_id": run, "user_id": same["user_id"], **line}))


def explore_felt(run, stage, kept, listing=None):
    return explore_add("explore_moods", run, listing_id=_whole(listing), stage=stage, seconds=round(float(kept["seconds"]), 1), reads=int(kept["reads"]), **{c: round(float(v), 4) for c, v in zip(COLUMNS, kept["shares"])})


def explore_recalled(run, position, said, why):
    if run:
        _save(lambda db, same: db.execute("UPDATE explore_homes SET recall = ?, recall_why = ? WHERE run_id = ? AND user_id = ? AND position = ?", (said, why, run, same["user_id"], position)).rowcount)


def explore_update(run, done=False, applied=False, **values):
    """更新這一次的結果。字典會存成 JSON；done 和 applied 只記第一次的時間。"""
    if not run or not set(values) <= {"seconds", "swaps", "fits", "confirmed", "marks"}:
        return
    values = {k: _text(v) if isinstance(v, dict) else v for k, v in values.items()}

    def write(db, same):
        for name, when in (("finished_at", done), ("applied_at", applied)):
            if when:
                db.execute(f"UPDATE explore_runs SET {name} = COALESCE({name}, ?) WHERE run_id = ? AND user_id = ?", (same["at"], run, same["user_id"]))
        if values:
            db.execute(f"UPDATE explore_runs SET {', '.join(f'{k} = ?' for k in values)} WHERE run_id = ? AND user_id = ?", (*values.values(), run, same["user_id"]))
    _save(write)


def explored():
    """最近一次玩完時填的需求，沒玩完過是 None。"""
    with marketing.connect() as db:
        line = db.execute("SELECT needs FROM explore_runs WHERE user_id = ? AND finished_at IS NOT NULL ORDER BY run_id DESC LIMIT 1", (who(),)).fetchone()
    return line and json.loads(line[0])


def _text(detail):
    return json.dumps(detail, ensure_ascii=False) if detail else None


def recommended(position, listing, liking, would_save, arms, detail=None):
    """推薦實驗的一次評分。同一間被幾種方式選到就記幾筆；重複按只留最後一次。"""
    def write(db, same):
        db.execute("DELETE FROM experiments WHERE user_id = ? AND experiment = 'recommend' AND listing_id = ?", (same["user_id"], _whole(listing)))
        return [_put(db, "experiments", {**same, "experiment": "recommend", "arm": arm, "position": position, "listing_id": _whole(listing), "liking": liking, "would_save": int(would_save), "detail": _text(detail)}) for arm in arms]
    return _save(write)


def plan():
    """推薦評分的名單，還沒選好是 None。存在檔案裡，中途離開再回來還是同一份。"""
    return None if paths.DEMO else _read()["plan"]


def save_plan(arms, homes, record=None):
    """存名單。record 是 suggest.choose 的計算紀錄，先存好分數才存名單；分數存不進去就不開始評分，回傳 False。"""
    def write(db, same):
        run = _put(db, "recommend_runs", {**same, **record["run"]})
        marketing.add(db, "recommend_scores", [{"run_id": run, "user_id": same["user_id"], "position": homes.index(x["listing_id"]) + 1, **x} for x in record["scores"]])
        return run
    if not who() or record and not _save(write):
        return False
    _write(plan={"arms": arms, "homes": homes})
    return True


def records():
    """這位的全部紀錄，每張表一個 DataFrame。"""
    with marketing.connect() as db:
        return {t: pd.read_sql(f"SELECT * FROM {t} WHERE user_id = ?", db, params=[who()]) for t in ("users", "events", "feedback", "emotion_logs", "experiments", "explore_runs", "explore_homes", "explore_duels", "explore_moods")}


# ---------- 偏好和紀錄 ----------

LIKES = ["identity", "budget", "districts", "max_walk_m", "needs"]


def likes():
    """租屋偏好，沒填的是 None 或空清單。"""
    with marketing.connect() as db:
        line = db.execute(f"SELECT {', '.join(LIKES)} FROM users WHERE user_id = ?", (who(),)).fetchone() or [None] * len(LIKES)
    out = dict(zip(LIKES, line))
    return {**out, "districts": json.loads(out["districts"] or "[]"), "needs": json.loads(out["needs"] or "[]")}


def save_likes(identity=None, budget=None, districts=(), max_walk_m=None, needs=()):
    texts = [json.dumps(list(x), ensure_ascii=False) if x else None for x in (districts, needs)]
    with marketing.connect() as db:
        db.execute("UPDATE users SET identity = ?, budget = ?, districts = ?, max_walk_m = ?, needs = ? WHERE user_id = ?", (identity, budget, texts[0], max_walk_m, texts[1], who()))


def seen():
    """已經知道租金的房源：點開過的，和實驗裡看過的。"""
    with marketing.connect() as db:
        return {x for (x,) in db.execute("SELECT listing_id FROM events WHERE user_id = :me AND action = 'click' UNION SELECT listing_id FROM experiments WHERE user_id = :me UNION SELECT listing_id FROM explore_homes WHERE user_id = :me UNION SELECT left_id FROM explore_duels WHERE user_id = :me UNION SELECT right_id FROM explore_duels WHERE user_id = :me", {"me": who()})}


def summary():
    """「我的紀錄」上的數字。"""
    code = who()
    with marketing.connect() as db:
        one = lambda sql: db.execute(sql, (code,)).fetchone()[0]
        return {"consent_at": one("SELECT consent_at FROM users WHERE user_id = ?") if one("SELECT COUNT(*) FROM users WHERE user_id = ?") else None,
                "homes": one("SELECT COUNT(DISTINCT listing_id) FROM (SELECT listing_id, user_id FROM events WHERE action = 'click' UNION ALL SELECT listing_id, user_id FROM experiments) WHERE user_id = ?"),
                "searches": one("SELECT COUNT(*) FROM events WHERE action = 'search' AND user_id = ?"),
                "kept": one("SELECT COUNT(*) FROM events WHERE action IN ('favorite', 'compare') AND user_id = ?"),
                "tools": one("SELECT COUNT(*) FROM events WHERE action IN ('cost', 'risk', 'open_591') AND user_id = ?"),
                "ratings": one("SELECT COUNT(*) FROM feedback WHERE user_id = ?") + one("SELECT COUNT(*) FROM (SELECT DISTINCT listing_id, CASE experiment WHEN 'price' THEN arm END, session_id FROM experiments WHERE user_id = ? AND liking IS NOT NULL)"),
                "moods": one("SELECT COUNT(DISTINCT listing_id) FROM (SELECT listing_id, user_id FROM emotion_logs UNION ALL SELECT listing_id, user_id FROM explore_moods) WHERE user_id = ?"),
                "explored": one("SELECT COUNT(*) FROM explore_runs WHERE finished_at IS NOT NULL AND user_id = ?")}
