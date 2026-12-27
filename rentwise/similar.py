"""相似房源比較：找附近、同房型、條件相近的房源，直接比開價。"""

import numpy as np
import pandas as pd

from rentwise.social_housing import CONFIRMED

MAX_KM = 3
MAX_PING_GAP = .35
PER_BUILDING = 2     # 同一棟最多列幾間，避免五間都是同一位房東
# 差多少算「差一個單位」；數字越小越重視
SCALE = {"km": .6, "ping": .12, "walk": .5, "floor": 6}
MISMATCH = {"has_elevator": 1.2, "is_rooftop_addition": 2, "is_basement": 2, "bedrooms": 1.2, "can_cook": .4, "has_balcony": .3,
            "has_washer": .3, "female_only": .2}


def _value(row, key):
    value = row.get(key)
    return np.nan if value is None else value


def candidates(listings):
    """可拿來比較的房源：排除重複、異常、商用與房型矛盾的。"""
    clean = (listings[["is_outlier", "is_duplicate", "is_commercial"]] == 0).all(axis=1) & listings["kind_conflict"].isna()
    if "listed" in listings:      # 已下架的點不進去，不拿來比較
        clean &= listings["listed"] != 0
    return listings[clean & listings["lat"].notna() & listings["ping"].notna()]


def find_similar(listing, listings, count=5):
    """回傳最相近的幾間，由近似到不近似，附上 km 與 score（越小越像）。找不到就回傳空表。"""
    row = dict(listing)
    lat, lng, ping = (float(_value(row, k)) for k in ("lat", "lng", "ping"))
    if not all(map(np.isfinite, (lat, lng, ping))):
        return listings.iloc[:0].assign(km=[], score=[])
    pool = candidates(listings)
    pool = pool[(pool["kind"] == row.get("kind")) & (pool["id"] != row.get("id"))]
    if "social_housing" in pool:  # 社會住宅只和社會住宅比，一般房源也不拿它當便宜的對照
        pool = pool[(pool["social_housing"] == CONFIRMED) == (row.get("social_housing") == CONFIRMED)]
    km = np.hypot((pool["lat"] - lat) * 110.78, (pool["lng"] - lng) * 100.85)
    gap = np.log(pool["ping"] / ping).abs()
    near = (km <= MAX_KM) & (gap <= np.log1p(MAX_PING_GAP))
    pool, km, gap = pool[near], km[near], gap[near]
    score = km / SCALE["km"] + gap / SCALE["ping"]
    walk, floor = float(_value(row, "walk_m")), float(_value(row, "floor_no"))
    score += (np.log1p(pool["walk_m"].astype(float)) - np.log1p(walk)).abs().fillna(.3) / SCALE["walk"]
    score += ((pool["floor_no"].astype(float) - floor).abs() / SCALE["floor"]).clip(upper=1).fillna(.3)
    for column, cost in MISMATCH.items():
        mine, theirs = _value(row, column), pool[column].astype(float)
        unknown = theirs.isna() if mine == mine else pd.Series(True, pool.index)
        score += np.where(unknown, cost * .3, np.where(theirs == mine, 0, cost))
    ranked = pool.assign(km=km.round(2), score=score.round(2)).sort_values(["score", "id"])
    # 同一棟、同坪數、同租金多半是同一種房間重複刊登，只留一間
    spot = [ranked["lat"].round(4), ranked["lng"].round(4)]
    ranked = ranked[~pd.concat([*spot, ranked["ping"], ranked["rent"]], axis=1).duplicated()]
    spot = [ranked["lat"].round(4), ranked["lng"].round(4)]
    return ranked[ranked.groupby(spot).cumcount() < PER_BUILDING].head(count)


def compare(listing, similar):
    """一句話結論；少於 3 間不下結論。"""
    if len(similar) < 3:
        return "附近條件相近的房源較少，暫時無法比較"
    rent, others = float(listing["rent"]), similar["rent"]
    cheaper = int((others < rent).sum())
    dearer = int((others > rent).sum())
    counts = [(cheaper, "租金較低"), (len(others) - cheaper - dearer, "同價"), (dearer, "租金較高")]
    place = "開價最低" if rent < others.min() else "開價最高" if rent > others.max() else "其中 " + "、".join(f"{n} 間{word}" for n, word in counts if n)
    return f"附近 {len(similar)} 間相似房源開價 {int(others.min()):,}～{int(others.max()):,} 元，這間 {int(rent):,} 元，{place}"


def differences(listing, other):
    """和這間房源相比，另一間不同的地方。未知的不列。"""
    out = []
    both = lambda key: (listing.get(key), other.get(key))
    ok = lambda a, b: a is not None and b is not None and a == a and b == b
    a, b = both("ping")
    if ok(a, b) and abs(b - a) >= .5:
        out.append(f"{'大' if b > a else '小'} {abs(b - a):.1f} 坪".replace(".0 坪", " 坪"))
    a, b = both("walk_m")
    if ok(a, b) and abs(round(b / 80) - round(a / 80)) >= 2:
        out.append(f"步行至捷運站{'多' if b > a else '少'} {abs(round(b / 80) - round(a / 80))} 分鐘")
    for key, yes, no in (("has_elevator", "有電梯", "無電梯"), ("is_rooftop_addition", "頂樓加蓋", "非頂樓加蓋"), ("can_cook", "可開伙", "不可開伙"),
                         ("can_pet", "可養寵物", "不可養寵物")):
        a, b = both(key)
        if ok(a, b) and a != b:
            out.append(yes if b == 1 else no)
    return out
