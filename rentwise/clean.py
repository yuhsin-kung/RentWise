"""資料清洗：591 原始資料 + 內政部實價登錄 → data/app.db

    uv run python -m rentwise.clean

原則：不刪除房源，只加註記（is_duplicate、maybe_duplicate、is_outlier、is_commercial、kind_conflict、social_housing）；網頁沒寫的資訊保留為空值，代表「未知」。
"""

import io
import json
import re
import sqlite3
import unicodedata
import zipfile
from contextlib import closing
from difflib import SequenceMatcher

import numpy as np
import pandas as pd

from rentwise.crawl_591 import INTERNAL, one_each
from rentwise.paths import APP_DB, CRAWL_DB, MOI_DIR, WALK_FILE
from rentwise.social_housing import CONFIRMED, POSSIBLE, classify
from rentwise.walk import WalkMap

SQM_PER_PING = 3.305785
CN_DIGITS = {c: i for i, c in enumerate("零一二三四五六七八九")}
AMENITIES = {
    "has_ac": "冷氣", "has_fridge": "冰箱", "has_washer": "洗衣機", "has_heater": "熱水器",
    "has_bed": "床", "has_wardrobe": "衣櫃", "has_tv": "電視", "has_sofa": "沙發",
    "has_internet": "網路", "has_gas": "天然瓦斯",
}


# ---------- 單一欄位 ----------

def cn_number(s):
    """「十二」→ 12、「二十」→ 20。"""
    if not s:
        return None
    if "十" in s:
        tens, _, ones = s.partition("十")
        if any(c not in CN_DIGITS for c in tens + ones):
            return None
        return (CN_DIGITS[tens] if tens else 1) * 10 + (CN_DIGITS[ones] if ones else 0)
    return CN_DIGITS.get(s)


def parse_floor(s, total=None):
    """樓層轉成數字；地下室為負數，頂加為總樓層 + 1，整棟與看不懂的為 None。"""
    s = str(s or "").strip().upper()
    if "頂" in s:
        return int(total) + 1 if total and not pd.isna(total) else None
    if m := re.match(r"(?:B|地下)(\d*)", s):
        return -int(m.group(1) or 1)
    if m := re.match(r"(\d+)", s):
        return int(m.group(1))
    return None


def parse_age(s):
    m = re.fullmatch(r"(\d+(?:\.\d+)?)年", str(s or "").strip())
    return float(m.group(1)) if m else None


def parse_electric(s):
    """每度電價。台電帳單、分攤、看不出單價的都回傳 None。"""
    s = unicodedata.normalize("NFKC", str(s or ""))
    m = re.search(r"(\d+(?:\.\d+)?)\s*元?\s*/?\s*度", s) or re.search(r"度\s*(\d+(?:\.\d+)?)", s)
    if not m:
        return None
    price = float(m.group(1))
    return price if 1 <= price <= 15 else None


def parse_monthly_fee(s):
    """固定月費。「無」是 0；沒寫是 None。"""
    s = unicodedata.normalize("NFKC", str(s or "")).strip()
    if s == "無":
        return 0.0
    m = re.fullmatch(r"([\d,]+)元/月", s)
    return float(m.group(1).replace(",", "")) if m else None


def parse_deposit(s, rent):
    s = str(s or "")
    if m := re.match(r"(半|[一二兩三四五六])個月", s):
        months = {"半": 0.5, "兩": 2}.get(m.group(1)) or CN_DIGITS.get(m.group(1))
        return months * rent
    if m := re.fullmatch(r"([\d,]+)元", s):
        return float(m.group(1).replace(",", ""))
    return None


FEE = r"(?:服務費|仲介費)"
FEE_FREE = re.compile(rf"(?:免|不用|不需|無需|無)(?:支?付|收取?|任何|另付)*(?:仲介|服務|仲介服務)費|不(?:會|另|額外|另外|需)?收取?(?:任何)?(?:仲介|仲介服務|服務)費")
VIEWING = re.compile(r"(?:帶看|看屋|看房|賞屋|諮詢)(?!\S*(?:承租|成交))[^\n,。!★⭐☆✅❤|/]{0,6}$")     # 「帶看不收服務費，成交收半個月」只有帶看免費
MONTHS = r"(半|0\.5|1\.5|[12一兩])\s*個?月"
FEE_MONTHS = re.compile(rf"(?:收取?|付)[^\n。省]{{0,6}}{MONTHS}[^。省]{{0,8}}{FEE}|{FEE}[^\n。省]{{0,12}}{MONTHS}|成交[^\n。省]{{0,4}}收[^\n。省]{{0,3}}{MONTHS}")


def fee_is_free(text):
    """描述寫明不收服務費；只說帶看免費的不算。回傳命中位置或 None。"""
    return next((m for m in FEE_FREE.finditer(text) if not VIEWING.search(text[:m.start()])), None)


def fee_months(text):
    """描述寫的服務費是幾個月租金。沒寫回傳 None。"""
    m = FEE_MONTHS.search(text)
    word = m and next(g for g in m.groups() if g)
    return {"半": .5, "一": 1.0, "兩": 2.0}.get(word) or float(word) if word else None


def parse_service_fee(field, rent, text=""):
    """591 服務費欄位 → 金額。不收 = 0；要收但沒寫多少、或沒有這個欄位（屋主、代理人）= None。"""
    field = str(field or "")
    if "不收" in field:
        return 0.0
    m = re.search(r"([\d,]+)\s*元", field)
    if m:
        return float(m.group(1).replace(",", ""))
    m = re.match(r"(半|[\d.]+)個月", field)
    months = (.5 if m.group(1) == "半" else float(m.group(1))) if m else fee_months(text) if "收取" in field and not fee_is_free(text) else None
    return round(months * rent) if months and rent == rent and rent else None


def parse_lease_months(s):
    s = str(s or "")
    if s == "半年":
        return 6
    m = re.match(r"([一二兩三四五]|\d+)\s*(年|個月)", s)
    if not m:
        return None
    n = int(m.group(1)) if m.group(1).isdigit() else {"兩": 2}.get(m.group(1)) or CN_DIGITS[m.group(1)]
    return n * (12 if m.group(2) == "年" else 1)


def text_flag(text, yes, no=None):
    """文字有提到 → 1；明確否定 → 0；沒提 → None（未知）。"""
    if no and re.search(no, text):
        return 0
    return 1 if re.search(yes, text) else None


# 只出租車位，不是「兩房+車位出租」「可另租車位」
PARKING_ONLY = re.compile(r"^\W*(?:平面|機械|坡道|機車|汽車)*(?:停車位|車位)(?:出租|招租)|(?:地下|B)\s*\d*\s*[樓F]?\s*(?:停車位|車位)")


def is_commercial(title):
    """標題以店面、辦公室、倉庫、車位招租的不是一般租屋。「近店面」「住辦皆可」仍算住宅。"""
    if PARKING_ONLY.search(title) and not re.search(r"\d房|[一二兩三四大]房|套房|雅房|另[租有]|附|[+＋]", title):
        return 1
    title = re.sub(r"(?:近|鄰近|旁)\S{0,6}店面", "", title)
    return int(bool(re.search(r"店面|辦公室|倉庫|工商登記|營業登記|商辦|攤位", title)))


def kind_mismatch(kind, title, bedrooms=None, ping=None):
    """房型欄位和標題（或房數、坪數）明顯矛盾時，回傳一句說明；看不出矛盾回傳 None。

    清洗時用來排除訓練資料，所以只看標題與坪數、不看租金：依租金挑掉房源會讓模型誤差假性變小。
    描述常提到別間房或合租，誤判太多，不採用。
    """
    title = unicodedata.normalize("NFKC", title or "")
    has = lambda pattern: re.search(pattern, title)
    if kind == "整層住家":
        if has(r"雅房|分租套房|共用(?:廚房|衛浴|浴室|客廳|客餐廳)") and not has(r"整層|整戶"):
            return "欄位是整層住家，但標題像是只租一個房間"
        if bedrooms and ping and bedrooms >= 3 and ping < bedrooms * 2.5:
            return f"欄位是整層住家 {int(bedrooms)} 房，但只有 {ping:g} 坪，像是只租一個房間"
    elif kind in ("獨立套房", "分租套房"):
        if has(r"雅房") and not has(r"套"):
            return f"欄位是{kind}，但標題寫雅房"
        if has(r"(?<![0-9A-Za-z])[2-5二兩三四五]大?房") and not has(r"另有|分租|合租|共居|共生"):
            return f"欄位是{kind}，但標題寫兩房以上"
    elif kind == "雅房" and has(r"套房") and not has(r"雅|半套|類套|共用"):
        return "欄位是雅房，但標題寫套房"
    return None


# ---------- 591 ----------

def mark_outliers(df):
    """用同房型的「每坪租金」與「坪數」找明顯填錯的資料（對數後超出 3 倍 IQR）。"""
    bad = (df["rent"] < 2500) | (df["ping"] < 1.5)
    for col in ("price_per_ping", "ping"):
        log = np.log(df[col])
        q = log.groupby(df["kind"]).quantile([.25, .75]).unstack()
        lo, hi = q[.25], q[.75]
        # 樣本少或太集中時，至少允許上下約 2.7 倍
        span = ((hi - lo) * 3).clip(lower=1.0)
        bad |= (log < df["kind"].map(lo - span)) | (log > df["kind"].map(hi + span))
    return bad.astype(int)


def _plain(s):
    return re.sub(r"[\W_]+", "", s if isinstance(s, str) else "")[:600]      # 沒寫描述時讀出來是 NaN


def photo_list(images):
    return one_each(json.loads(images)) if isinstance(images, str) and images else []


def same_listing(a, b):
    """描述幾乎相同，或用了同一張照片，才算有證據是同一間。"""
    mine, theirs = ({u.split(".com.tw")[-1] for u in photo_list(x["images"])} for x in (a, b))        # 同一張照片會放在不同主機
    if mine & theirs:
        return True
    x, y = _plain(a["description"]), _plain(b["description"])
    return bool(x and y) and SequenceMatcher(None, x, y, autojunk=False).ratio() >= .8


def mark_duplicates(df):
    """找重複刊登。回傳 (is_duplicate, maybe_duplicate)。

    路段、房型、租金、坪數、樓層、格局、座標全都相同只是「可能重複」：同一層也可能有好幾間
    規格相同的房間，不同仲介也會各拍各的照片。要再有描述或照片佐證才標為重複，並保留最近更新的一筆。
    """
    keys = ["district", "road", "kind", "rent", "ping", "floor", "total_floor", "layout", "lat", "lng"]
    sure, maybe = pd.Series(0, df.index), pd.Series(0, df.index)
    fresh = df["updated_at"].fillna(df["posted_at"])
    order = df.assign(_fresh=fresh).sort_values(["_fresh", "id"], ascending=False, na_position="last")
    for _, group in order[order.duplicated(keys, keep=False)].groupby(keys, dropna=False, sort=False):
        kept = []
        for i, row in group.iterrows():
            if any(same_listing(row, k) for k in kept):
                sure[i] = 1
            else:
                maybe[i] = int(bool(kept))
                kept.append(row)
    return sure, maybe


def clean_listings(raw):
    df = raw.copy()
    if "images" in df:
        df["images"] = [json.dumps(photo_list(x)) for x in df["images"]]
    df["price_per_ping"] = (df["rent"] / df["ping"]).round(1)
    df["floor_no"] = [parse_floor(f, t) for f, t in zip(df["floor"], df["total_floor"])]
    df["is_rooftop_addition"] = df["floor"].fillna("").str.contains("頂").astype(int)
    df["is_basement"] = (df["floor_no"] < 0).astype(int)
    df["age_years"] = df["age"].map(parse_age)
    df["electric_per_kwh"] = df["electric_fee"].map(parse_electric)
    df["management_monthly"] = df["management_fee"].map(parse_monthly_fee)
    included = df["rent_includes"].fillna("")
    df.loc[included.str.contains("管理費"), "management_monthly"] = 0.0
    for col, word in {"includes_water": "水費", "includes_internet": "網路",
                      "includes_management": "管理費", "includes_parking": "車位"}.items():
        df[col] = included.str.contains(word).astype(int)
    df["deposit_amount"] = [parse_deposit(d, r) for d, r in zip(df["deposit"], df["rent"])]
    df["min_lease_months"] = df["min_lease"].map(parse_lease_months)
    df["has_elevator"] = df["elevator"].map({"有": 1, "無": 0})
    df["can_cook"] = df["cooking"].str.startswith("可開伙").astype(float).where(df["cooking"].notna())
    df["can_pet"] = df["pets"].map(lambda s: None if pd.isna(s) or s.startswith("可議") else int(s.startswith("可")))
    listed = df["equipment"].fillna("").str.split("、")
    for col, word in AMENITIES.items():
        df[col] = listed.map(lambda items, w=word: int(w in items))
    df["has_balcony"] = listed.map(lambda items: int(any("陽台" in x for x in items)))
    df["bedrooms"] = pd.to_numeric(df["layout"].str.extract(r"(\d+)房")[0])
    df["bedrooms"] = df["bedrooms"].where(df["bedrooms"] < 10)   # 「2+1房」會被抓成 21 房，視為未知
    df["baths"] = pd.to_numeric(df["layout"].str.extract(r"(\d+)衛")[0])
    text = df["title"].fillna("") + "\n" + df["description"].fillna("")
    df["has_window"] = [text_flag(t, r"對外窗|對外大窗|採光窗|有窗", r"無對外窗|沒有?對外窗|無窗|沒有?窗") for t in text]
    df["female_only"] = [text_flag(t, r"限女|女性限定|只租女") for t in text]
    if "service_fee" in df:
        df["service_fee_amount"] = [parse_service_fee(None if pd.isna(f) else f, r, unicodedata.normalize("NFKC", t))
                                    for f, r, t in zip(df["service_fee"], df["rent"], text)]
        df["service_fee_amount"] = df["service_fee_amount"].astype(float)
    df["is_commercial"] = df["title"].fillna("").map(is_commercial)
    df["kind_conflict"] = pd.Series(
        [kind_mismatch(k, t, None if pd.isna(b) else b, None if pd.isna(p) else p)
         for k, t, b, p in zip(df["kind"], df["title"].fillna(""), df["bedrooms"], df["ping"])], df.index, dtype=object)
    tags = df["tags"] if "tags" in df else pd.Series(None, df.index, dtype=object)
    df["social_housing"] = pd.Series([classify(t, d, g) for t, d, g in zip(df["title"].fillna(""), df["description"].fillna(""), tags.fillna(""))],
                                     df.index, dtype=object)
    df["is_outlier"] = mark_outliers(df)
    df["is_duplicate"], df["maybe_duplicate"] = mark_duplicates(df)
    return df.drop(columns=list(INTERNAL), errors="ignore")


# ---------- 內政部實價登錄 ----------

MOI_KINDS = {"整棟(戶)出租": "整層住家", "獨立套房": "獨立套房", "分租套房": "分租套房", "分租雅房": "雅房"}


def roc_date(s):
    m = re.fullmatch(r"(\d{2,3})(\d{2})(\d{2})", str(s or "").strip())
    if not m:
        return pd.NaT
    return pd.to_datetime(f"{int(m[1]) + 1911}-{m[2]}-{m[3]}", errors="coerce")


def is_social_housing(service, note):
    """社會住宅：看服務欄位，也看備註，因為少數案件只寫在備註。"""
    return service.fillna("").str.contains("社會住宅") | note.fillna("").str.contains("社會住宅包租代管計畫")


def rental_service(s):
    return s.fillna("").str.strip().map(lambda v: "一般包租代管" if v else "未標示")


def clean_moi(raw):
    """只留住宅的雅房、套房、整層。車位租金從總額扣除，才能和一般房租比較。

    社會住宅有補助、租金多半低於市價，不能代表行情，全部排除。
    """
    df = raw[~is_social_housing(raw["租賃住宅服務"], raw["備註"])].copy()
    num = lambda c: pd.to_numeric(df[c], errors="coerce")
    address = df["土地位置建物門牌"].fillna("").map(lambda s: unicodedata.normalize("NFKC", s))
    contract, built = df["租賃年月日"].map(roc_date), df["建築完成年月"].map(roc_date)
    out = pd.DataFrame({
        "id": df["編號"], "city": df["縣市"], "district": df["鄉鎮市區"], "season": df["季別"],
        "kind": df["出租型態"].map(MOI_KINDS),
        "road": address.str.extract(r"區(.*?(?:路|街|大道)(?:[一二三四五六七八九十\d]+段)?)")[0],
        "rent": num("總額元") - num("車位總額元").fillna(0),
        "ping": (num("建物總面積平方公尺") / SQM_PER_PING).round(2),
        "floor_no": df["租賃層次"].map(lambda s: cn_number(str(s).split("層")[0]) if "層" in str(s) else None),
        "total_floor": num("總樓層數"),
        "building_type": df["建物型態"].str.split("(").str[0],
        "has_elevator": df["有無電梯"].map({"有": 1, "無": 0}),
        "has_furniture": df["有無附傢俱"].map({"有": 1, "無": 0}),
        "contract_date": contract.dt.strftime("%Y-%m-%d"),
        "age_years": ((contract - built).dt.days / 365.25).round(1),
        "rental_service": rental_service(df["租賃住宅服務"]),
        "note": df["備註"],
    })
    out["price_per_ping"] = (out["rent"] / out["ping"].where(out["ping"] > 0)).round(1)
    out = out[out["kind"].notna() & (out["rent"] > 0) & (out["ping"] > 0)]
    special = out["note"].fillna("").str.contains("親友|員工|特殊關係|共有人|債務|無償")
    out = out[~special].drop_duplicates("id").reset_index(drop=True)
    out["is_outlier"] = mark_outliers(out)
    return out


def add_walk(df, path=WALK_FILE):
    """沿實際道路走到最近捷運出口的路程。沒有路網檔時保留空值（未知）。"""
    if path.exists():
        found = WalkMap(path).nearest(df["lat"], df["lng"])
    else:
        print("沒有步行路網，步行距離留空。要產生請執行：uv run python -m rentwise.walk")
        found = pd.DataFrame({"walk_m": np.nan, "walk_station": None, "walk_exit": None}, index=range(len(df)))
    return df.assign(**{c: found[c].to_numpy() for c in found})


def load_moi(folder=MOI_DIR):
    frames = []
    for path in sorted(folder.glob("*.zip")):
        with zipfile.ZipFile(path) as z:
            for city, prefix in (("台北市", "a"), ("新北市", "f")):
                # 第二行是英文欄名，要略過
                df = pd.read_csv(io.BytesIO(z.read(f"{prefix}_lvr_land_c.csv")), skiprows=[1],
                                 dtype=str, encoding="utf-8-sig")
                frames.append(df.assign(縣市=city, 季別=path.stem))
    if not frames:
        raise FileNotFoundError(f"找不到實價登錄 zip：{folder}")
    return pd.concat(frames, ignore_index=True)


def load_crawl(path=CRAWL_DB):
    with closing(sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)) as db:
        df = pd.read_sql("SELECT * FROM listings WHERE status='done'", db)
        started = db.execute("SELECT value FROM meta WHERE key='sweep_started'").fetchone() if db.execute("SELECT 1 FROM sqlite_master WHERE name='meta'").fetchone() else None
    return hide_missing(df, started[0]) if started else df


def hide_missing(df, sweep):
    """最近一次完整掃描沒看到，而且在那之前就超過一天沒出現的，先不顯示。

    爬蟲要連續兩次沒看到才算下架；隔幾天才更新時，中間下架的會全部留在網站上。實際抽問 9 間，8 間已下架。
    之後掃描又看到，missed 會歸零，就會自己回來。
    """
    if "missed" not in df or "last_seen_at" not in df:
        return df
    long_ago = str(pd.Timestamp(sweep) - pd.Timedelta(days=1))
    away = (df["missed"] >= 1) & (df["last_seen_at"] < long_ago)
    listed = df["listed"].where(~away, 0)
    return df.assign(listed=listed, unconfirmed=((df["missed"] >= 1) & (listed == 1)).astype(int))          # 還顯示，但要提醒先確認


def load_events(path=CRAWL_DB):
    """異動歷史。舊的資料庫還沒有這張表時是空的。"""
    with closing(sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)) as db:
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='events'").fetchone():
            return pd.read_sql("SELECT * FROM events ORDER BY at", db)
    return pd.DataFrame(columns=["at", "id", "event", "rent", "old_rent", "note"])


def replace_table(db, name, df):
    """先寫到暫存表再一次換掉，更新途中 App 仍讀得到完整的舊資料。"""
    df.to_sql(f"{name}_new", db, if_exists="replace", index=False)
    db.commit()
    db.execute("BEGIN IMMEDIATE")
    db.execute(f"DROP TABLE IF EXISTS {name}")
    db.execute(f"ALTER TABLE {name}_new RENAME TO {name}")
    db.commit()


def main():
    from rentwise import pulse         # 它會載入畫面用的程式，單獨清洗欄位時不需要

    listings, moi = add_walk(clean_listings(load_crawl())), clean_moi(load_moi())
    APP_DB.parent.mkdir(exist_ok=True)
    with closing(sqlite3.connect(APP_DB, timeout=60)) as db:
        replace_table(db, "listings", listings)
        replace_table(db, "moi_rentals", moi)
        events = load_events()
        replace_table(db, "events", events)
        db.execute("CREATE INDEX IF NOT EXISTS events_of ON events (id)")
        replace_table(db, "pulse", pulse.tally(listings, events))
    usable = listings[(listings[["is_outlier", "is_duplicate", "is_commercial"]] == 0).all(axis=1) & listings["kind_conflict"].isna()]
    print(f"591：{len(listings):,} 筆，重複 {listings['is_duplicate'].sum():,}、"
          f"可能重複（保留）{listings['maybe_duplicate'].sum():,}、"
          f"商用 {listings['is_commercial'].sum():,}、異常 {listings['is_outlier'].sum():,}、"
          f"房型矛盾 {listings['kind_conflict'].notna().sum():,}，可用於分析 {len(usable):,}")
    print(f"社會住宅：確定 {(listings['social_housing'] == CONFIRMED).sum():,}、可能 {(listings['social_housing'] == POSSIBLE).sum():,}")
    services = "、".join(f"{k} {n:,}" for k, n in moi["rental_service"].value_counts().items())
    print(f"實價登錄：{len(moi):,} 筆（{services}），異常 {moi['is_outlier'].sum():,}")


if __name__ == "__main__":
    main()
