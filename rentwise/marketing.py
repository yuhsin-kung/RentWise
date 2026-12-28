"""行銷資料庫 data/marketing.db：匿名使用者、造訪、操作、表情統計、喜好、分群、RFM、實驗，加上租屋偏好探索的四張（explore_ 開頭）和推薦分數的兩張（recommend_ 開頭），共十四張表。
租屋偏好探索是新版的實驗，和舊的看房模式（experiments、emotion_logs）分開存，不混在一起算。

模擬和真人由 users.source 區分，真人再由 users.pilot 分成試測和正式；其他表都透過 user_id 找到來源，不會兩邊寫得不一樣。
讀真人資料時預設只有正式的，要看試測必須指定 PILOT。
不存姓名、信箱、IP、照片或影片。
"""

import sqlite3
from contextlib import contextmanager

import pandas as pd

from rentwise import paths

SIMULATED, REAL, PILOT = "simulated", "real", "pilot"      # 讀資料時的三種來源。REAL 只有正式的；試測在資料庫裡是 source=real、pilot=1
FORMAL_FROM = "2027-01-03"                               # 真人測試第一天，在這之前同意參加的都算試測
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
  persona TEXT,                   -- 產生模擬資料時的設定，分群不使用，只用來驗算
  pilot INTEGER NOT NULL DEFAULT 0 CHECK (pilot IN (0, 1))        -- 1：試測，保留紀錄但不列入正式研究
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
  recency_days INTEGER NOT NULL,      -- 最近一次有效看房距今幾天
  visit_days_30 INTEGER NOT NULL,     -- 近 30 天有幾天有效看房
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
CREATE TABLE IF NOT EXISTS explore_runs (
  run_id INTEGER PRIMARY KEY,
  session_id INTEGER NOT NULL REFERENCES sessions ON DELETE CASCADE,
  user_id TEXT NOT NULL REFERENCES users ON DELETE CASCADE,
  at TEXT NOT NULL,
  finished_at TEXT,               -- 看到報告的時間，中途離開是空的
  camera INTEGER NOT NULL CHECK (camera IN (0, 1)),
  needs TEXT NOT NULL,            -- 房型、預算、地區、最重要的兩件事，JSON
  seconds TEXT,                   -- 每一段花幾秒，JSON
  swaps INTEGER,                  -- 換掉幾間照片看不出房間的
  fits INTEGER CHECK (fits BETWEEN 1 AND 5),       -- 這份分析符合你的想法嗎，5 是非常符合
  confirmed TEXT,                 -- 報告提醒的可能傾向，本人說符合或不符合，JSON
  marks TEXT,                     -- 最後的條件，2 不能改、1 盡量保留、0 可以改，JSON
  applied_at TEXT                 -- 套用偏好去找房的時間
);
CREATE TABLE IF NOT EXISTS explore_homes (
  record_id INTEGER PRIMARY KEY,
  run_id INTEGER NOT NULL REFERENCES explore_runs ON DELETE CASCADE,
  user_id TEXT NOT NULL REFERENCES users ON DELETE CASCADE,
  position INTEGER NOT NULL,
  listing_id INTEGER NOT NULL,
  rent INTEGER NOT NULL, fair INTEGER NOT NULL, low INTEGER NOT NULL, high INTEGER NOT NULL,       -- 當下的開價、預估租金和行情範圍
  liked INTEGER NOT NULL CHECK (liked BETWEEN 0 AND 2),        -- 只看照片：0 不喜歡、1 普通、2 喜歡
  guess INTEGER NOT NULL,         -- 猜的房東開價，不是願付價格
  want INTEGER NOT NULL CHECK (want BETWEEN 0 AND 2),          -- 知道開價和行情後：0 不考慮、1 再想想、2 會
  recall TEXT,                    -- 回顧時說當時在想什麼
  recall_why TEXT CHECK (recall_why IN ('change', 'random'))   -- 為什麼被抽到回顧：表情變最多、隨機
);
CREATE TABLE IF NOT EXISTS explore_duels (
  record_id INTEGER PRIMARY KEY,
  run_id INTEGER NOT NULL REFERENCES explore_runs ON DELETE CASCADE,
  user_id TEXT NOT NULL REFERENCES users ON DELETE CASCADE,
  position INTEGER NOT NULL,
  first TEXT NOT NULL, second TEXT NOT NULL,                   -- 比哪兩件事
  left_id INTEGER NOT NULL, right_id INTEGER NOT NULL,
  won TEXT,                       -- 選了哪一件事，兩間都不喜歡是空的
  picked INTEGER,                 -- 選了哪一間
  over_budget INTEGER NOT NULL CHECK (over_budget IN (0, 1)),  -- 1：比較貴的那間超出預算，問的是底線，不算偏好
  again INTEGER NOT NULL CHECK (again IN (0, 1))               -- 1：同樣的取捨再問一次
);
CREATE TABLE IF NOT EXISTS explore_moods (
  log_id INTEGER PRIMARY KEY,
  run_id INTEGER NOT NULL REFERENCES explore_runs ON DELETE CASCADE,
  user_id TEXT NOT NULL REFERENCES users ON DELETE CASCADE,
  listing_id INTEGER,             -- 記平常表情時是空的
  stage TEXT NOT NULL CHECK (stage IN ('usual', 'photo', 'guess', 'reveal')),       -- reveal 是開價和行情一起揭曉，不能分開解讀
  seconds REAL NOT NULL,
  reads INTEGER NOT NULL,
  angry REAL, disgust REAL, fear REAL, happy REAL, calm REAL, sad REAL, surprise REAL
);
CREATE TABLE IF NOT EXISTS recommend_runs (
  run_id INTEGER PRIMARY KEY,
  session_id INTEGER NOT NULL REFERENCES sessions ON DELETE CASCADE,
  user_id TEXT NOT NULL REFERENCES users ON DELETE CASCADE,
  at TEXT NOT NULL,               -- 算完分數的時間，一定早於評分
  version TEXT NOT NULL,          -- 推薦規則的版本
  seed INTEGER NOT NULL,          -- 打散候選房源用的亂數，A 的抽選由它決定
  level INTEGER NOT NULL,         -- 條件放寬到第幾層，1 是全部符合
  pool INTEGER NOT NULL,          -- 候選房源幾間
  cluster INTEGER,                -- 最接近模擬資料的哪一群，沒有是空的
  emotion TEXT NOT NULL CHECK (emotion IN ('used', 'flat', 'few', 'none')),       -- 有使用、各間差異太小、有效資料太少、沒有記錄
  detail TEXT NOT NULL            -- 重現分數需要的數字，JSON：規則的份量、篩選條件、口味來源、各項平均和標準差、表情變化
);
CREATE TABLE IF NOT EXISTS recommend_scores (
  record_id INTEGER PRIMARY KEY,
  run_id INTEGER NOT NULL REFERENCES recommend_runs ON DELETE CASCADE,
  user_id TEXT NOT NULL REFERENCES users ON DELETE CASCADE,
  listing_id INTEGER NOT NULL,
  position INTEGER NOT NULL,      -- 第幾個展示
  arms TEXT NOT NULL,             -- 由哪幾種方式選出，例如 AB
  rank_a INTEGER NOT NULL,        -- A 是隨機抽取，沒有分數，只有抽到的順序
  behaviour REAL, cluster REAL, base REAL, expression REAL, final REAL,           -- 原始分數：只用行為、只用分群、B、只用表情、C。沒有資料是空的，不是 0
  behaviour_z REAL, cluster_z REAL, base_z REAL, expression_z REAL,               -- 和所有候選房源相比高幾個標準差，才能互相比較
  room TEXT NOT NULL,             -- 表情模型使用的房間特色，JSON
  UNIQUE (run_id, listing_id)
);
CREATE INDEX IF NOT EXISTS sessions_user ON sessions (user_id, started_at);
CREATE INDEX IF NOT EXISTS events_user ON events (user_id, at);
CREATE INDEX IF NOT EXISTS events_session ON events (session_id);
CREATE INDEX IF NOT EXISTS events_listing ON events (listing_id);
CREATE INDEX IF NOT EXISTS feedback_session ON feedback (session_id);
"""
TABLES = ["users", "sessions", "events", "emotion_logs", "feedback", "customer_clusters", "rfm_scores", "experiments", "explore_runs", "explore_homes", "explore_duels", "explore_moods", "recommend_runs", "recommend_scores"]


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
        if "pilot" not in {x[1] for x in db.execute("PRAGMA table_info(users)")}:              # 2026-12-28 以前的資料庫沒有這一欄，正式開始前的真人紀錄標成試測
            with db:
                db.execute("BEGIN IMMEDIATE")
                if "pilot" not in {x[1] for x in db.execute("PRAGMA table_info(users)")}:      # 等待時別的頁面可能已經加好
                    db.execute("ALTER TABLE users ADD COLUMN pilot INTEGER NOT NULL DEFAULT 0 CHECK (pilot IN (0, 1))")
                    db.execute("UPDATE users SET pilot = 1 WHERE source = ? AND created_at < ?", (REAL, FORMAL_FROM))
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
    """讀某個來源的整張表。一定要指定模擬、正式或試測，免得混在一起算。"""
    if table not in TABLES or source not in (SIMULATED, REAL, PILOT):
        raise ValueError(f"沒有這張表或來源：{table}、{source}")
    return pd.read_sql(f"SELECT * FROM {table} WHERE user_id IN (SELECT user_id FROM users WHERE source = ? AND pilot = ?)", db, params=[SIMULATED if source == SIMULATED else REAL, int(source == PILOT)])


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
