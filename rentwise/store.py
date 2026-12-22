"""給 App 用的房源讀取、篩選與排序。只讀 app.db，不寫入。"""

import json
import sqlite3

import numpy as np
import pandas as pd

from rentwise import costs, risk, roommates, subsidy
from rentwise.social_housing import CONFIRMED
from rentwise.walk import SPEED

KINDS = ["整層住家", "獨立套房", "分租套房", "雅房"]
CITIES = ["台北市", "新北市"]
RENT_STEP, RENT_MAX = 1000, 80_000          # 拉到最右邊代表不設上限
TOTAL_MIN, TOTAL_STEP = 3000, 500           # 每月總支出上限；最右邊和租金一樣是 RENT_MAX，代表不限
RENT_BIN = 2000                             # 租金分布圖一格多寬

# 顯示名稱 → 欄位。未知（NaN）不算符合，因為無法保證
WANTS = {"可申請租補": "can_subsidy", "低於行情": "below_market", "近捷運": "near_metro", "可養寵物": "can_pet", "可開伙": "can_cook", "有電梯": "has_elevator",
         "有陽台": "has_balcony", "有洗衣機": "has_washer", "有對外窗": "has_window"}
NEAR_MINUTES = 10
# 這裡未知的會留下來，只排除確定的
AVOIDS = {"高於行情": lambda d: d["above_market"], "頂樓加蓋": lambda d: d["is_rooftop_addition"] == 1, "限女性": lambda d: d["female_only"] == 1,
          "社會住宅": lambda d: d["social_housing"] == CONFIRMED}

NEWEST, BELOW, CHEAPEST, CLOSEST = "最新刊登", "低於行情幅度最大", "每月總支出由低到高", "通勤時間由短到長"
SORTS = {NEWEST: ("posted_at", False), CHEAPEST: ("monthly", True), "租金由低到高": ("rent", True), "坪數由大到小": ("ping", False), "每坪租金由低到高": ("price_per_ping", True),
         "捷運站由近到遠": ("walk_m", True), BELOW: ("deviation", True), CLOSEST: ("commute", True)}       # 通勤要先選目的地


def load(path):
    """可以顯示的房源，附上預估範圍。排除下架、重複、異常與商用。"""
    db = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=15)
    try:
        df = pd.read_sql("SELECT l.*, p.predicted_rent, p.rent_low, p.rent_high FROM listings l LEFT JOIN predictions p USING (id) "
                         "WHERE l.listed = 1 AND l.is_duplicate = 0 AND l.is_outlier = 0 AND l.is_commercial = 0", db)
    finally:
        db.close()
    df["deviation"] = np.where(df["social_housing"] == CONFIRMED, np.nan, df["rent"] / df["predicted_rent"].astype(float) - 1)
    # 開價是扣掉租金補助後的金額，不能和行情比，當成無法判斷
    text = df["title"].fillna("") + "\n" + df["description"].fillna("")
    df["after_subsidy"] = [("補" in t) and bool(risk.after_subsidy(t, r)) for t, r in zip(text, df["rent"])]
    df.loc[df["after_subsidy"], ["predicted_rent", "rent_low", "rent_high", "deviation"]] = np.nan
    fields = ["title", "description", "tags", "is_rooftop_addition"]
    df["subsidy"] = [subsidy.status(x)[0] for x in df[fields].astype(object).where(df[fields].notna(), None).to_dict("records")]
    people = [roommates.read(x) if x["kind"] in (*roommates.SHARED, roommates.MISLABELED) else roommates.EMPTY
              for x in df[["kind", "title", "description"]].astype(object).to_dict("records")]
    df["roommates"], df["roommates_text"] = [x["group"] for x in people], [roommates.short(x) for x in people]
    df["can_subsidy"] = df["subsidy"] == subsidy.YES
    social = df["social_housing"] == CONFIRMED          # 社會住宅的租金不能和行情比
    df["below_market"] = (df["rent"] < df["rent_low"].astype(float)) & ~social
    df["above_market"] = (df["rent"] > df["rent_high"].astype(float)) & ~social
    df["near_metro"] = df["walk_m"] <= NEAR_MINUTES * SPEED
    add_monthly(df)
    return df


def add_monthly(df):
    """每一間的每月總支出，用一人的預設用電量估算，和詳細頁一開始顯示的數字相同。

    monthly 是全年平均；monthly_grant 是符合資格時每月最多再少付多少；monthly_silent 是房東沒寫、還沒算進去的費用。
    開價已扣掉補助的，實際會更高，當成未知。
    """
    used = ["city", "district", "kind", "title", "description", "tags", "rent", "rent_includes", "management_monthly", "electric_fee", "electric_per_kwh", "water_fee", "has_internet",
            "has_gas", "subsidy", "social_housing", "is_rooftop_addition", "after_subsidy"]
    here = df.reindex(columns=used).astype(object)
    months = [costs.monthly(x) for x in here.where(here.notna(), None).to_dict("records")]
    known = ~df["after_subsidy"].astype(bool)
    df["monthly"] = pd.Series([round(m["average"], -1) for m in months], index=df.index, dtype=float).where(known)
    df["monthly_grant"] = pd.Series([m["grant"] for m in months], index=df.index, dtype=float)
    df["monthly_silent"] = ["、".join(m["silent"]) for m in months]


def match(df, city=None, districts=(), kinds=(), rent=(0, RENT_MAX), stations=(), walk_minutes=None, min_ping=0, wants=(), avoids=(), mates=(), total=None, aid=False, within=None):
    """每一間符不符合條件。total：每月總支出上限，aid 代表先扣掉租補再比。within：通勤最多幾分鐘。"""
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
        keep &= df["walk_m"] <= walk_minutes * SPEED
    if min_ping:
        keep &= df["ping"] >= min_ping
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
    return found.sort_values([column, "no_photo", "id"], ascending=[ascending, True, False], na_position="last").drop(columns="no_photo")


def record(row):
    """一列轉成 dict，NaN 一律變 None。"""
    return {k: None if pd.isna(v) else v for k, v in row.items()}


def photos(listing, size="1000x"):
    """591 的照片網址要帶尺寸才能開；用它頁面上帶浮水印的版本。示範版的示意照片來自 Unsplash。"""
    urls = json.loads(listing.get("images") or "[]")
    width = size.split("x")[0]
    return [f"{u}?w={width}&h={int(width) * 3 // 4}&fit=crop&auto=format&q=70" if u.startswith("https://images.unsplash.com/") else f"{u}!{size}.water2.jpg"
            for u in urls if u.startswith(("https://img", "https://images.unsplash.com/"))]
