"""行銷資料庫 data/marketing.db：匿名使用者、造訪、操作、表情統計、喜好、分群、RFM、實驗，共八張表。

模擬和真人只由 users.source 區分，其他表都透過 user_id 找到來源，不會兩邊寫得不一樣。
不存姓名、信箱、IP、照片或影片。
"""

import sqlite3
from contextlib import contextmanager

import pandas as pd

from rentwise import paths

SIMULATED, REAL = "simulated", "real"
KINDS = ["雅房", "分租套房", "獨立套房", "整層住家"]
ACTIONS = {"search": "搜尋", "click": "點擊房源", "view": "瀏覽時間", "favorite": "收藏", "unfavorite": "取消收藏",
           "compare": "加入比較", "cost": "費用試算", "risk": "AI 避雷", "open_591": "前往 591 看原頁"}
_one_of = lambda names: ", ".join(f"'{n}'" for n in names)

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS users (
  user_id TEXT PRIMARY KEY,
  source TEXT NOT NULL CHECK (source IN ('{SIMULATED}', '{REAL}')),
  created_at TEXT NOT NULL,
  consent_at TEXT,                -- 真人同意記錄行為的時間；模擬的是空的
  identity TEXT,                  -- 學生、上班族、家庭
  budget INTEGER,                 -- 每月租金上限，沒填是空的
  districts TEXT,                 -- 偏好地區，JSON 陣列
  max_walk_m INTEGER,             -- 走到捷運最多幾公尺
  needs TEXT,                     -- 需要的設備，JSON 陣列
  persona TEXT                    -- 產生模擬資料時的設定，分群不使用，只用來驗算
);
CREATE TABLE IF NOT EXISTS sessions (
  session_id INTEGER PRIMARY KEY,
  user_id TEXT NOT NULL REFERENCES users ON DELETE CASCADE,
  started_at TEXT NOT NULL,
  ended_at TEXT
);
CREATE TABLE IF NOT EXISTS events (
  event_id INTEGER PRIMARY KEY,
  session_id INTEGER NOT NULL REFERENCES sessions ON DELETE CASCADE,
  user_id TEXT NOT NULL REFERENCES users ON DELETE CASCADE,
  at TEXT NOT NULL,
  action TEXT NOT NULL CHECK (action IN ({_one_of(ACTIONS)})),
  listing_id INTEGER,             -- 搜尋沒有房源
  rent INTEGER,                   -- 當下的租金，之後改價也不變
  seconds REAL,                   -- 只有 view 有：看了幾秒
  detail TEXT                     -- 搜尋條件，JSON
);
CREATE TABLE IF NOT EXISTS emotion_logs (
  log_id INTEGER PRIMARY KEY,
  session_id INTEGER NOT NULL REFERENCES sessions ON DELETE CASCADE,
  user_id TEXT NOT NULL REFERENCES users ON DELETE CASCADE,
  at TEXT NOT NULL,
  listing_id INTEGER,             -- 記平常表情時是空的
  stage TEXT NOT NULL CHECK (stage IN ('usual', 'photo', 'rent', 'fair_rent')),
  seconds REAL NOT NULL,
  reads INTEGER NOT NULL,
  angry REAL, disgust REAL, fear REAL, happy REAL, calm REAL, sad REAL, surprise REAL
);
CREATE TABLE IF NOT EXISTS feedback (
  feedback_id INTEGER PRIMARY KEY,
  session_id INTEGER NOT NULL REFERENCES sessions ON DELETE CASCADE,
  user_id TEXT NOT NULL REFERENCES users ON DELETE CASCADE,
  at TEXT NOT NULL,
  listing_id INTEGER NOT NULL,
  liking INTEGER NOT NULL CHECK (liking BETWEEN 1 AND 5)
);
CREATE TABLE IF NOT EXISTS customer_clusters (
  user_id TEXT PRIMARY KEY REFERENCES users ON DELETE CASCADE,
  run_at TEXT NOT NULL,
  cluster INTEGER NOT NULL,
  name TEXT NOT NULL,
  pc1 REAL NOT NULL,
  pc2 REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS rfm_scores (
  user_id TEXT PRIMARY KEY REFERENCES users ON DELETE CASCADE,
  as_of TEXT NOT NULL,
  recency_days INTEGER NOT NULL,
  visit_days_30 INTEGER NOT NULL,
  budget INTEGER NOT NULL,
  budget_guessed INTEGER NOT NULL,   -- 1：沒填預算，用看過的租金中位數代替
  r INTEGER NOT NULL CHECK (r BETWEEN 1 AND 5),
  f INTEGER NOT NULL CHECK (f BETWEEN 1 AND 5),
  m INTEGER NOT NULL CHECK (m BETWEEN 1 AND 5),
  segment TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS experiments (
  record_id INTEGER PRIMARY KEY,
  session_id INTEGER NOT NULL REFERENCES sessions ON DELETE CASCADE,
  user_id TEXT NOT NULL REFERENCES users ON DELETE CASCADE,
  at TEXT NOT NULL,
  experiment TEXT NOT NULL CHECK (experiment IN ('price', 'recommend')),
  arm TEXT NOT NULL,              -- 價格揭露的階段，或推薦方式 A、B、C
  position INTEGER NOT NULL,      -- 第幾個看到，用來檢查順序的影響
  listing_id INTEGER NOT NULL,
  liking INTEGER CHECK (liking BETWEEN 1 AND 5),
  would_save INTEGER CHECK (would_save IN (0, 1)),
  detail TEXT                     -- 當下的租金、和行情差多少、設備，JSON。之後改價或下架也不變
);
CREATE INDEX IF NOT EXISTS sessions_user ON sessions (user_id, started_at);
CREATE INDEX IF NOT EXISTS events_user ON events (user_id, at);
CREATE INDEX IF NOT EXISTS events_session ON events (session_id);
CREATE INDEX IF NOT EXISTS events_listing ON events (listing_id);
CREATE INDEX IF NOT EXISTS feedback_session ON feedback (session_id);
"""
TABLES = ["users", "sessions", "events", "emotion_logs", "feedback", "customer_clusters", "rfm_scores", "experiments"]


@contextmanager
def connect(path=None):
    """開啟資料庫，沒有就建立。中途出錯會整批還原。"""
    path = path or paths.MARKETING_DB
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=30)
    try:
        db.executescript(SCHEMA)
        if "detail" not in {x[1] for x in db.execute("PRAGMA table_info(experiments)")}:       # 第 5 步建的資料庫沒有這一欄
            db.execute("ALTER TABLE experiments ADD COLUMN detail TEXT")
        db.execute("PRAGMA foreign_keys = ON")
        with db:
            yield db
    finally:
        db.close()


def add(db, table, rows):
    """一次寫入多筆。rows 是同樣欄位的 dict。"""
    if rows:
        names = list(rows[0])
        db.executemany(f"INSERT INTO {table} ({', '.join(names)}) VALUES ({', '.join(':' + n for n in names)})", rows)


def read(db, table, source):
    """讀某個來源的整張表。一定要指定模擬或真人，免得混在一起算。"""
    if table not in TABLES or source not in (SIMULATED, REAL):
        raise ValueError(f"沒有這張表或來源：{table}、{source}")
    return pd.read_sql(f"SELECT * FROM {table} WHERE user_id IN (SELECT user_id FROM users WHERE source = ?)", db, params=[source])


def homes(path=None):
    """房源資料，只讀不寫。留下可以分析的：排除價格異常、重複、商用、房型矛盾和社會住宅。"""
    from rentwise import train
    path = path or paths.APP_DB
    if not path.exists():
        raise SystemExit(f"找不到房源資料：{path}\n可以用 --listings 指定位置。")
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=30)
    try:
        df = pd.read_sql("SELECT * FROM listings", db)
    finally:
        db.close()
    return df[train.usable(df) & df["kind"].isin(KINDS)].sort_values("id").reset_index(drop=True)
