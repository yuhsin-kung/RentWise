"""給 App 用的房源讀取、篩選與排序。只讀 app.db，不寫入。"""

import hashlib
import json
import os
import pickle
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from rentwise import costs, location, paths, risk, roommates, subsidy
from rentwise.social_housing import CONFIRMED
from rentwise.walk import SPEED

KINDS = ["整層住家", "獨立套房", "分租套房", "雅房"]
CITIES = ["台北市", "新北市"]
RENT_STEP, RENT_MAX = 1000, 80_000          # 拉到最右邊代表不設上限
TOTAL_MIN, TOTAL_STEP = 3000, 500           # 每月總支出上限；最右邊和租金一樣是 RENT_MAX，代表不限
RENT_BIN = 2000                             # 租金分布圖一格多寬

# 顯示名稱 → 欄位。未知（NaN）不算符合，因為無法保證
WANTS = {"可申請租補": "can_subsidy", "低於預估範圍": "below_market", "近捷運": "near_metro", "近期降價": "price_drop", "今日新上架": "new_today", "近三天上架": "new_3days",
         "可養寵物": "can_pet", "可開伙": "can_cook", "有電梯": "has_elevator",
         "有陽台": "has_balcony", "有洗衣機": "has_washer", "有對外窗": "has_window"}
NEAR_MINUTES = 10
CUT_DAYS = 14                               # 幾天內降過價算「近期降價」
WAIT = 600                                  # 秒；更新資料時，舊的最多再用這麼久
MADE_BY = ["store", "costs", "crawl_591", "location", "risk", "roommates", "social_housing", "subsidy", "walk"]       # 這些程式有改，整理好的檔案就要重算
# 這裡未知的會留下來，只排除確定的
AVOIDS = {"高於預估範圍": lambda d: d["above_market"], "頂樓加蓋": lambda d: d["is_rooftop_addition"] == 1, "限女性": lambda d: d["only_for"] == "限女性",
          "已確認的社會住宅": lambda d: d["social_housing"] == CONFIRMED, "開價已扣補助": lambda d: d["after_subsidy"].astype(bool)}

FLOORS = {"1 樓": (1, 1), "2～5 樓": (2, 5), "6～10 樓": (6, 10), "11 樓以上": (11, 999)}

FULLEST, NEWEST, BELOW, CHEAPEST, CLOSEST = "刊登資訊較完整優先", "最新刊登", "低於預估幅度最大", "每月總支出由低到高", "通勤時間由短到長"
SORTS = {FULLEST: ("filled", False), NEWEST: ("posted_at", False), CHEAPEST: ("monthly", True), "租金由低到高": ("rent", True), "坪數由大到小": ("ping", False), "每坪租金由低到高": ("price_per_ping", True),
         "捷運站由近到遠": ("walk_m", True), BELOW: ("deviation", True), CLOSEST: ("commute", True)}       # 通勤要先選目的地


def prepared(path):
    return path.with_name(path.name + ".ready.pkl")


def version(path):
    """目前該用哪一份房源，換了才要重新讀。

    每小時更新時，資料庫先換、整理好的檔案晚一兩分鐘才換。這段時間先用舊的，打開網站的人不用等；
    超過 WAIT 還沒換，代表更新沒做完，才自己整理。
    """
    data, file = path.stat().st_mtime_ns, prepared(path)
    ours = file.stat().st_mtime_ns if file.exists() else 0
    return ours if ours >= data or (ours and time.time() - data / 1e9 < WAIT) else data


def ready(path, fresh=False):
    """整理好的房源。整理一次要半分鐘，所以存在資料庫旁邊，直接讀不到 1 秒。

    每小時更新完會先整理好（update.py，fresh=True）。程式有改、檔案壞了或寫不進去，就重算。
    """
    file, info = prepared(path), path.stat()
    code = hashlib.sha256(b"".join((Path(__file__).parent / f"{x}.py").read_bytes() for x in MADE_BY)).hexdigest()
    mark = (info.st_mtime_ns, info.st_size, code, pd.__version__)
    try:
        with open(file, "rb") as f:
            old = pickle.load(f)
            if old == mark or (not fresh and old[2:] == mark[2:] and version(path) != info.st_mtime_ns):
                return pickle.load(f)
    except Exception:       # 沒有檔案，或是寫到一半、版本不合
        pass
    df = load(path)
    if not paths.DEMO:          # 公開版的主機比較慢，第一次打開時不多算這個，用到再算
        add_calm(df)
    draft = file.with_name(f"{file.name}.{os.getpid()}")
    try:
        with open(draft, "wb") as f:
            pickle.dump(mark, f)
            pickle.dump(df, f)
        os.replace(draft, file)
    except OSError:
        draft.unlink(missing_ok=True)
    return df


def add_calm(df):
    """避雷分析的分數和要注意的事有幾件。個人推薦要比幾千間，先算好才不會每次等好幾秒。"""
    reports = [risk.analyze(f["description"], f["title"], f) for f in map(record, df.to_dict("records"))]
    df["calm"], df["calm_warnings"] = [x.score for x in reports], [sum(y.severity >= risk.MID for y in x.findings) for x in reports]


def load(path):
    """可以顯示的房源，附上預估範圍。排除下架、重複、異常與商用。"""
    db = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=15)
    try:
        df = pd.read_sql("SELECT l.*, p.predicted_rent, p.rent_low, p.rent_high FROM listings l LEFT JOIN predictions p USING (id) "
                         "WHERE l.listed = 1 AND l.is_duplicate = 0 AND l.is_outlier = 0 AND l.is_commercial = 0", db)
    finally:
        db.close()
    df["deviation"] = np.where(df["social_housing"] == CONFIRMED, np.nan, df["rent"] / df["predicted_rent"].astype(float) - 1)
    # 地圖位置標錯的，步行和通勤時間都不能信，當成沒有位置
    df["misplaced"] = location.misplaced(df)
    df[location.USELESS] = df[location.USELESS].where(~df["misplaced"])
    # 開價是扣掉租金補助後的金額，不能和行情比，當成無法判斷
    text = df["title"].fillna("") + "\n" + df["description"].fillna("")
    df["after_subsidy"] = [("補" in t) and bool(risk.after_subsidy(t, r)) for t, r in zip(text, df["rent"])]
    df.loc[df["after_subsidy"], ["predicted_rent", "rent_low", "rent_high", "deviation"]] = np.nan
    fields = ["title", "description", "tags", "is_rooftop_addition"]
    df["subsidy"] = [subsidy.status(x)[0] for x in df[fields].astype(object).where(df[fields].notna(), None).to_dict("records")]
    people = [roommates.read(x) if x["kind"] in (*roommates.SHARED, roommates.MISLABELED) else roommates.EMPTY
              for x in df[["kind", "title", "description"]].astype(object).to_dict("records")]
    df["roommates"], df["roommates_text"] = [x["group"] for x in people], [roommates.short(x) for x in people]
    df["only_for"] = only_for(df)
    df["can_subsidy"] = df["subsidy"] == subsidy.YES
    social = df["social_housing"] == CONFIRMED          # 社會住宅的租金不能和行情比
    df["below_market"] = (df["rent"] < df["rent_low"].astype(float)) & ~social
    df["above_market"] = (df["rent"] > df["rent_high"].astype(float)) & ~social
    add_news(df)
    df["near_metro"] = df["walk_m"] <= NEAR_MINUTES * SPEED
    add_monthly(df)
    df["filled"] = filled(df)
    return df


def add_news(df):
    """新上架、近期降價、待確認。以資料最後更新的那一天為準，電腦關了幾天也不會把舊房源說成今天的。

    新上架看房東的刊登日期，不看本站第一次看到的時間，舊房源重新出現才不會被當成新的。
    """
    column = lambda name: df[name] if name in df else pd.Series(None, index=df.index, dtype=object)
    posted = pd.to_datetime(column("posted_at"), errors="coerce").dt.normalize()
    today = pd.to_datetime(column("last_seen_at"), errors="coerce").max()
    today = (posted.max() if pd.isna(today) else today).normalize() if len(df) else pd.NaT
    df["new_today"], df["new_3days"] = posted == today, posted >= today - pd.Timedelta(days=2)
    changed = pd.to_datetime(column("price_changed_at"), errors="coerce")
    df["price_drop"] = (column("previous_rent").astype(float) > df["rent"]) & (changed >= today - pd.Timedelta(days=CUT_DAYS))
    df["unconfirmed"] = column("unconfirmed").astype(float).fillna(0) == 1


TAIPEI = timezone(timedelta(hours=8))      # 公開網站的主機在國外，時間要固定用台灣的


def today():
    """台灣現在的日期。"""
    return datetime.now(TAIPEI).date()


def until(df):
    """新上架是算到哪一天的。不能用現在的日期：過了午夜還沒更新，最新的房源仍然是昨天的。"""
    posted = pd.to_datetime(df.loc[df["new_today"], "posted_at"], errors="coerce").max() if len(df) and "new_today" in df else pd.NaT
    day = pd.to_datetime(df["last_seen_at"], errors="coerce").max() if pd.isna(posted) and "last_seen_at" in df else posted
    return None if pd.isna(day) else day.date()


def called(want, day):
    """常用條件在畫面上的名稱。day：資料算到哪一天，不是今天就寫出日期。網址和篩選仍用 WANTS 的名稱，舊連結才不會失效。"""
    if WANTS.get(want) not in ("new_today", "new_3days") or day is None or day >= today():
        return want
    said = lambda x: f"{x.month}/{x.day}"
    return f"{said(day)} 新上架" if WANTS[want] == "new_today" else f"{said(day - timedelta(days=2))}～{said(day)} 上架"


UNCONFIRMED, NEW, LISTED = "待確認", "新上架", "刊登中"


def state(f):
    """房源目前的狀態。已下架的不會出現在這裡；網路或來源有問題時保留原本的狀態，不會改成下架。"""
    return UNCONFIRMED if f.get("unconfirmed") else NEW if f.get("new_today") else LISTED


def history(path, numbers):
    """這幾間的異動歷史，由舊到新。{編號: [{at, event, rent, old_rent, note}]}。舊的房源檔沒有這張表，回傳空的。"""
    out, numbers = {}, [int(n) for n in numbers]
    try:
        with closing(sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=15)) as db:
            db.row_factory = sqlite3.Row
            for start in range(0, len(numbers), 500):
                part = numbers[start:start + 500]
                for x in db.execute(f"SELECT * FROM events WHERE id IN ({','.join('?' * len(part))}) ORDER BY at, rowid", part):
                    out.setdefault(x["id"], []).append(dict(x))
    except sqlite3.Error:
        return {}
    return out


def past(path, numbers):
    """已下架房源的行政區和房型，用來找相似的。公開版沒有下架房源的資料，回傳空的。"""
    numbers = [int(n) for n in numbers]
    with closing(sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=15)) as db:
        return {x[0]: {"district": x[1], "kind": x[2]} for x in db.execute(f"SELECT id, district, kind FROM listings WHERE id IN ({','.join('?' * len(numbers))})", numbers)}


def only_for(df):
    """限女性、限男性，沒有限制是 None。591 的「性別」欄位和描述有一個寫就算；female_only 留給租金模型用，不改。"""
    field = df["extra"].fillna("") if "extra" in df else pd.Series("", index=df.index)
    women = (df["female_only"] == 1) | field.str.contains("限女生租住")
    return np.where(women, "限女性", np.where(field.str.contains("限男生租住"), "限男性", None))


def filled(df):
    """資料有多完整：照片夠多、費用都有寫、有位置、有坪數、能比行情、有寫租補，各算一項。"""
    known = [df["images"].fillna("").str.count("http") >= 5, df["monthly_silent"] == "", df["monthly"].notna(), df["walk_m"].notna(),
             df["rent_low"].notna(), df["subsidy"] != subsidy.UNKNOWN, df["ping"].notna()]
    return sum(x.astype(int) for x in known)


OWN = ["monthly", "monthly_grant", "monthly_silent", "people"]          # 跟著費用設定變的欄位


def add_monthly(df, **settings):
    """每一間的每月總支出。沒給 settings 就用一人的預設用量估算，和詳細頁一開始顯示的數字相同；給了就照使用者的費用設定算。

    monthly 是全年平均；monthly_grant 是符合資格時每月最多再少付多少；monthly_silent 是房東沒寫、還沒算進去的費用。
    開價已扣掉補助的，實際會更高，當成未知。
    """
    used = ["city", "district", "kind", "title", "description", "tags", "rent", "rent_includes", "management_monthly", "electric_fee", "electric_per_kwh", "water_fee", "has_internet",
            "has_gas", "subsidy", "social_housing", "is_rooftop_addition", "after_subsidy"]
    here = df.reindex(columns=used).astype(object)
    months = [costs.monthly(x, **settings) for x in here.where(here.notna(), None).to_dict("records")]
    known = ~df["after_subsidy"].astype(bool)
    df["monthly"] = pd.Series([round(m["average"], -1) for m in months], index=df.index, dtype=float).where(known)
    df["monthly_grant"] = pd.Series([m["grant"] for m in months], index=df.index, dtype=float)
    df["monthly_silent"] = ["、".join(m["silent"]) for m in months]


def with_costs(df, settings):
    """照使用者的費用設定重算每一間，算法和詳細頁同一套。兩萬多間要兩三秒，由 app.py 記住結果。"""
    out = df.copy()
    add_monthly(out, **settings)
    out["people"] = np.where(out["kind"] == "整層住家", settings["people"], 1)
    return out[OWN]


def match(df, city=None, districts=(), kinds=(), rent=(0, RENT_MAX), stations=(), walk_minutes=None, min_ping=0, wants=(), avoids=(), mates=(), total=None, aid=False, within=None, floor=None):
    """每一間符不符合條件。total：每月總支出上限，aid 代表先扣掉租補再比。within：通勤最多幾分鐘。floor：FLOORS 的選項，頂樓加蓋和地下室不算。"""
    keep = pd.Series(True, index=df.index)
    if city:
        keep &= df["city"] == city
    for column, chosen in (("district", districts), ("kind", kinds), ("walk_station", stations), ("roommates", mates)):
        if chosen:
            keep &= df[column].isin(chosen)
    keep &= df["rent"] >= rent[0]
    if rent[1] < RENT_MAX:
        keep &= df["rent"] <= rent[1]
    if total:
        keep &= df["monthly"] - (df["monthly_grant"] if aid else 0) <= total
    if within and "commute" in df:
        keep &= df["commute"] <= within
    if walk_minutes:
        keep &= df["walk_to" if "walk_to" in df else "walk_m"] <= walk_minutes * SPEED         # 選了捷運站就是走到那一站，不是隨便一站
    if min_ping:
        keep &= df["ping"] >= min_ping
    if floor:
        keep &= df["floor_no"].between(*FLOORS[floor]) & (df["is_rooftop_addition"] != 1) & (df["is_basement"] != 1)
    for name in wants:
        keep &= df[WANTS[name]] == 1
    for name in avoids:
        keep &= ~AVOIDS[name](df)
    return keep


def counts(df, chosen):
    """每個選項選下去會剩幾間。同一組可以複選的（房型、行政區、室友）先放開那一組再數。"""
    here = match(df, **chosen)
    group = lambda column, **free: df.loc[match(df, **{**chosen, **free}), column].value_counts().to_dict()
    return {"wants": {name: int((here & (df[column] == 1)).sum()) for name, column in WANTS.items()},
            "avoids": {name: int((here & ~rule(df)).sum()) for name, rule in AVOIDS.items()},
            "cities": group("city", city=None, districts=()), "districts": group("district", districts=()),
            "kinds": group("kind", kinds=()), "mates": group("roommates", mates=())}


def rent_bars(df, chosen):
    """不管租金條件時，每 2,000 元一格各有幾間。回傳 (各格間數, 超過上限的間數)。剛好 8,000 元算在 8,000 以下那一格。"""
    rent = df.loc[match(df, **{**chosen, "rent": (0, RENT_MAX)}), "rent"]
    bars, _ = np.histogram(rent, np.arange(0, RENT_MAX + 1, RENT_BIN) + .5)
    return bars.tolist(), int((rent > RENT_MAX).sum())


def search(df, sort=NEWEST, **chosen):
    column, ascending = SORTS[sort if SORTS[sort][0] in df else NEWEST]
    # 條件相同時，有照片的排前面
    found = df[match(df, **chosen)]
    found = found.assign(no_photo=~found["images"].fillna("").str.contains("http"))
    # 待確認的一律排在後面
    return found.sort_values(["unconfirmed", column, "no_photo", "posted_at", "id"] if column != "posted_at" else ["unconfirmed", column, "no_photo", "id"],
                             ascending=[True, ascending, True, False, False] if column != "posted_at" else [True, ascending, True, False], na_position="last").drop(columns="no_photo")


def record(row):
    """一列轉成 dict，NaN 一律變 None。"""
    return {k: None if pd.isna(v) else v for k, v in row.items()}


def photos(listing, size="1000x"):
    """591 的照片網址要帶尺寸才能開；用它頁面上帶浮水印的版本。示範版的示意照片來自 Unsplash。"""
    urls = json.loads(listing.get("images") or "[]")
    width = size.split("x")[0]
    return [f"{u}?w={width}&h={int(width) * 3 // 4}&fit=crop&auto=format&q=70" if u.startswith("https://images.unsplash.com/") else f"{u}!{size}.water2.jpg"
            for u in urls if u.startswith(("https://img", "https://images.unsplash.com/"))]
