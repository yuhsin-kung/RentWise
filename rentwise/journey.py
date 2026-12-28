"""使用者行為總覽的數字：從開始搜尋到找到值得收藏的房子，經歷了哪些過程。

找房困難的算法：把每次搜尋的地區、房型和月租，加上那個人設定的捷運距離和設備，放到目前的真實房源裡重算有幾間。
門檻、放寬方式和市場條件分析一樣，兩頁才能對照。人是模擬的，房源是真的，算出來的是目前房源的數量，不是搜尋當時的。
"""

import json

import numpy as np
import pandas as pd

from rentwise import insights, relax, segments, store
from rentwise.conditions import FEW, rescued
from rentwise.marketing import KINDS
from rentwise.walk import SPEED

FLOW = {"搜尋房源": "search", "查看房源": "click", "收藏": "favorite", "加入比較": "compare", "前往 591": "open_591"}
PERIODS = {"30": insights.RECENT, "all": insights.ALL}
NEEDS = {"電梯": "has_elevator", "陽台": "has_balcony", "可養寵物": "can_pet", "可開伙": "can_cook"}       # 困難分析會看的設備
OFF = {"電梯": "不限電梯", "陽台": "不限陽台", "可養寵物": "不限寵物", "可開伙": "不限開伙"}
WISHES = {**NEEDS, "有電梯": "has_elevator", "有陽台": "has_balcony"}                                      # 找房頁的篩選寫成「有電梯」
NEAR = 10 * SPEED                                    # 步行 10 分鐘
AREA, STATION, RAISE = "加入相鄰行政區", "不限捷運距離", "月租提高 10%"
USED = {"district": "地區", "kind": "房型", "max_rent": "月租上限", "max_total": "每月總支出上限", "walk_minutes": "捷運步行時間", "within": "通勤時間", "min_ping": "最小坪數", "wants": "設備與需求", "avoids": "排除條件", "words": "關鍵字"}
BEFORE = [*((str(i), i, i) for i in range(1, 11)), ("11–15", 11, 15), ("16–20", 16, 20), ("21+", 21, 10 ** 6)]          # 第一次收藏前看過幾間
PAIR_LEAST = 30                                      # 一種搜尋組合、一種放寬方式至少幾次才列出來
HARD = 6                                             # 最多列幾種
FEWEST_PEOPLE = 5                                    # 真人不到這麼多位，只列操作人數，不算比例


def _names(text):
    """偏好欄位存成 JSON 清單；沒填是空的。"""
    return json.loads(text) if isinstance(text, str) and text else []


# ---------- 搜尋條件 ----------

def searches(events, users, near):
    """每次搜尋一列：user_id、day、areas、kinds、picked（有沒有指定行政區）、low、budget、walk、needs、used（實際填了哪些欄位）。

    沒選行政區就是整個縣市或雙北。搜尋沒有寫捷運和設備時，用那個人的偏好設定。
    """
    about, out = users.set_index("user_id"), []
    cities = {c: tuple(n for n in near if near[n][0] == c) for c in store.CITIES}
    likes = {i: (float(x["max_walk_m"]) if pd.notna(x["max_walk_m"]) else np.nan, {WISHES[n] for n in _names(x["needs"]) if n in WISHES}) for i, x in about.iterrows()}
    for user, day, detail in events.loc[events["action"] == "search", ["user_id", "day", "detail"]].itertuples(index=False):
        said = json.loads(detail) if isinstance(detail, str) else {}
        place = said.get("district") or ""
        areas = cities.get(place) or tuple(sorted(n for n in place.split("、") if n in near)) or tuple(near)
        walk, needs = likes.get(user, (np.nan, set()))
        out.append({"user_id": user, "day": day, "areas": areas, "picked": bool(place) and place not in cities, "kinds": tuple(k for k in KINDS if k in (said.get("kind") or "").split("、")) or tuple(KINDS),
                    "low": said.get("min_rent") or 0, "budget": said.get("max_rent") or np.inf, "walk": said["walk_minutes"] * SPEED if said.get("walk_minutes") else walk,
                    "needs": tuple(sorted(needs | {WISHES[n] for n in (said.get("wants") or "").split("、") if n in WISHES})), "used": tuple(k for k in USED if said.get(k))})
    return pd.DataFrame(out, columns=["user_id", "day", "areas", "picked", "kinds", "low", "budget", "walk", "needs", "used"]).astype({"picked": bool, "low": float, "budget": float, "walk": float})


def supply(found, fair, near):
    """每次搜尋在目前房源裡有幾間：base 只看地區、房型、月租；station 加上捷運；now 再加上設備；其餘每欄是放寬一項之後。不適用的是空的。"""
    columns = list(NEEDS.values())
    out = pd.DataFrame(np.nan, index=found.index, columns=["base", "station", "now", *OFF.values(), AREA, STATION, RAISE])
    for (areas, kinds), part in found.groupby(["areas", "kinds"], sort=False):
        around = set(areas) | {b for a in areas for b in near[a][1]}
        homes = fair[fair["district"].isin(around) & fair["kind"].isin(kinds)]
        mine, rent, walk = homes["district"].isin(areas).to_numpy(), homes["rent"].to_numpy(float), homes["walk_m"].to_numpy(float)
        lacks = (homes[columns] != 1).to_numpy(int)
        want = np.array([[c in needs for c in columns] for needs in part["needs"]], int).reshape(len(part), len(columns))
        low, top, far = (part[c].to_numpy(float)[:, None] for c in ("low", "budget", "walk"))
        limited, enough, over = ~np.isnan(far), rent >= low, rent <= top
        close, missing = (walk <= far) | ~limited, want @ lacks.T
        fits, count = missing == 0, lambda *ok: np.logical_and.reduce(np.broadcast_arrays(enough, *ok)).sum(axis=1).astype(float)
        got = {"base": count(over, mine), "station": count(over, mine, close), "now": count(over, mine, close, fits), RAISE: np.where(np.isinf(top[:, 0]), np.nan, count(rent <= top * 1.1, mine, close, fits)),
               AREA: np.where(part["picked"] & (len(around) > len(areas)), count(over, close, fits), np.nan), STATION: np.where(limited[:, 0], count(over, mine, fits), np.nan)}
        for i, name in enumerate(NEEDS):
            got[OFF[name]] = np.where(want[:, i] == 1, count(over, mine, close, missing - want[:, [i]] * lacks[:, i] == 0), np.nan)
        out.loc[part.index, list(got)] = np.column_stack(list(got.values()))
    return out


# ---------- 一段期間、一群人 ----------

def _when(events, times):
    """每筆操作的那個人，在 times 裡的時間；沒有的是空的。times 可以一個人都沒有。"""
    return pd.to_datetime(events["user_id"].map(times.to_dict()))


def flow(events):
    """依時間先後走到每一步的人數：做完前一步之後，才又做了這一步。"""
    at, out = None, []
    for action in FLOW.values():
        did = events.loc[events["action"] == action, ["user_id", "at"]]
        if at is not None:
            did = did[did["at"] >= _when(did, at)]             # 沒走到前一步的人是空的，比較結果為否
        at = did.groupby("user_id")["at"].min()
        out.append(len(at))
    return out


def before_saving(events, started):
    """started 這些人（這段期間才開始用的）第一次收藏前，看過幾間不同的房源、搜尋幾次、第幾次造訪。沒收藏的不在表裡。"""
    events = events[events["user_id"].isin(started)]
    first = events[events["action"] == "favorite"].groupby("user_id")["at"].min()
    earlier = events[events["at"] <= _when(events, first)]
    by = lambda action: earlier[earlier["action"] == action].groupby("user_id")
    return pd.DataFrame({"homes": by("click")["listing_id"].nunique(), "searches": by("search").size(), "visits": earlier.groupby("user_id")["session_id"].nunique()}).reindex(first.index).fillna(0)


def liked(events, spot, fair):
    """各種房源：占目前房源幾成、占瀏覽幾成、收藏率、比較率。每人看過的每間算一次。"""
    seen = insights.pairs(events, spot).merge(spot[["id", "kind", "walk_m"]], on="id", how="left")
    compared = events.loc[events["action"] == "compare", ["user_id", "listing_id"]].drop_duplicates().assign(compared=True)
    seen = seen.merge(compared, on=["user_id", "listing_id"], how="left").assign(compared=lambda d: d["compared"].eq(True))
    seen = seen[seen["id"].notna()]
    between = lambda column, low, high: lambda d: (d[column] >= low) & (d[column] < high)
    kinds = {"租金": {n: between("rent", *x) for n, x in insights.RENTS.items()}, "房型": {k: (lambda d, k=k: d["kind"] == k) for k in KINDS},
             "捷運": {"5 分鐘內": between("walk_m", 0, 5 * SPEED + .1), "5–10 分鐘": between("walk_m", 5 * SPEED + .1, NEAR + .1), "10–15 分鐘": between("walk_m", NEAR + .1, 15 * SPEED + .1), "超過 15 分鐘": between("walk_m", 15 * SPEED + .1, 1e9)},
             "設備": {n: (lambda d, c=c: d[c] == 1) for n, c in NEEDS.items()}}
    out = {}
    for part, rules in kinds.items():
        out[part] = [[name, round(float(rule(fair).mean() * 100), 1), round(float(mine.mean() * 100), 1), round(float(seen.loc[mine, "saved"].mean() * 100), 1), round(float(seen.loc[mine, "compared"].mean() * 100), 1), int(mine.sum())]
                     for name, rule in rules.items() if (mine := rule(seen)).sum() >= insights.FEWEST]
    return out, len(seen), int(seen["saved"].sum())


def trouble(found, left, names, fair):
    """結果不足的搜尋：占幾成、放寬哪一項最有用、哪些組合最常發生。同一人相同條件只算一次。"""
    found = found.drop_duplicates(["user_id", "areas", "kinds", "low", "budget", "walk", "needs"])
    left = left.loc[found.index]
    short, hard = left["now"] < FEW, []
    one = found[(found["areas"].str.len() == 1) & (found["kinds"].str.len() == 1) & np.isfinite(found["budget"])]
    for (area, kind), part in one.groupby([one["areas"].str[0], one["kinds"].str[0]]):
        if len(part) < PAIR_LEAST or not (few := int(short[part.index].sum())):
            continue
        budget = int(np.clip(round(part["budget"].median() / 500) * 500, 5000, 60000))         # 市場頁的月租滑桿一格 500 元
        homes = int(((fair["district"] == area) & (fair["kind"] == kind) & (fair["rent"] <= budget)).sum())
        hard.append([names.index(area), KINDS.index(kind), len(part), few, budget, homes, float(left.loc[part.index, "now"].median())])
    return {"of": len(found), "steps": [int((left[c] < FEW).sum()) for c in ("base", "station", "now")], "none": int((left["now"] == 0).sum()), "rows": [x for x in rescued(left[["now", *left.columns[3:]]]) if x["of"] >= PAIR_LEAST],
            "hard": sorted(hard, key=lambda x: (-x[3] / x[2], -x[2]))[:HARD]}


def wanted(found, users):
    """各種條件有幾人用：搜尋填過的欄位、偏好設定，還有搜尋的行政區、房型和月租上限。"""
    people = users[users["user_id"].isin(found["user_id"])]
    needs = people["needs"].map(_names)
    used = found.explode("used").groupby("used")["user_id"].nunique()
    count = lambda column: found.explode(column).groupby(column)["user_id"].nunique()
    areas = found[found["picked"]].explode("areas").groupby("areas")["user_id"].nunique().sort_values(ascending=False, kind="stable")
    top = found.assign(band=pd.cut(found["budget"], [0, 7999, 11999, 15999, 19999, 29999, np.inf], labels=list(insights.RENTS)).astype(str))
    kinds, bands = count("kinds"), top[np.isfinite(top["budget"])].groupby("band")["user_id"].nunique()
    return {"people": len(people), "used": [[USED[k], int(used[k])] for k in USED if k in used], "likes": [["捷運步行 10 分鐘內", int((people["max_walk_m"] <= NEAR).sum())], *([n, int(needs.map(lambda x, n=n: n in x).sum())] for n in NEEDS)],
            "areas": [[n, int(v)] for n, v in areas.head(10).items()], "areaCount": len(areas), "kinds": [[k, int(kinds.get(k, 0))] for k in KINDS], "rents": [[n, int(bands.get(n, 0))] for n in insights.RENTS]}


def summary(events, users, found, left, spot, fair, names, started, start, end):
    """一段期間、一群人的全部數字。"""
    who, clicks = events["user_id"].nunique(), events[events["action"] == "click"]
    mean = lambda x: round(float(x.sum() / who), 1)
    homes, times, visits = clicks.groupby("user_id")["listing_id"].nunique(), events[events["action"] == "search"].groupby("user_id").size(), events.groupby("user_id")["session_id"].nunique()
    middle = lambda x: float(x.reindex(events["user_id"].unique()).fillna(0).median())
    seconds = segments.clean(events[events["action"] == "view"])["seconds"].dropna()
    new = events.loc[events["user_id"].isin(started), "user_id"].nunique()
    first, (kinds, pairs, saved) = before_saving(events, started), liked(events, spot, fair)
    span = pd.date_range(start, end)
    return {"people": who, "homes": [mean(homes), middle(homes)], "searches": [mean(times), middle(times)], "visits": [mean(visits), middle(visits)], "seconds": round(float(seconds.median())) if len(seconds) else None,
            "views": len(clicks), "start": f"{start:%Y-%m-%d}", "daily": insights.daily(events, start, end).tolist(), "dviews": clicks.groupby("day").size().reindex(span, fill_value=0).tolist(), "hours": insights.hours(events).tolist(),
            "flow": flow(events), "new": new, "first": {"n": len(first), "homes": float(first["homes"].median()) if len(first) else None, "searches": float(first["searches"].median()) if len(first) else None, "visits": float(first["visits"].median()) if len(first) else None,
                                                     "bars": [[n, int(first["homes"].between(a, b).sum())] for n, a, b in BEFORE]},
            "wanted": wanted(found, users), "kinds": kinds, "pairs": pairs, "saved": saved, "trouble": trouble(found, left, names, fair)}


def build(data, spot, fair, names, groups=None, periods=tuple(PERIODS)):
    """送到瀏覽器的全部資料。names 是市場條件分析的行政區順序，groups 是 {群: 名稱}。每個 族群-期間 一份，切換就不用等。真人研究只有幾天，只看全部期間。"""
    events, users, near = data["events"], data["users"], relax.areas()
    found = searches(events, users, near)
    left, end, born = supply(found, fair, near), events["day"].max(), events.groupby("user_id")["day"].min()
    clusters, parts = data["customer_clusters"], {}
    for number, _ in [(0, ""), *(groups or {}).items()]:
        people = clusters.loc[clusters["cluster"] == number, "user_id"] if number else None
        mine, searched = (events, found) if people is None else (events[events["user_id"].isin(people)], found[found["user_id"].isin(people)])
        for key in periods:
            period = PERIODS[key]
            now, _ = insights.window(mine, end, period)
            if now.empty:
                continue
            start = events["day"].min() if period == insights.ALL else end - pd.Timedelta(days=insights.DAYS - 1)
            parts[f"{number}-{key}"] = summary(now, users, searched[searched["day"] >= start], left, spot, fair, names, set(born[born >= start].index), start, end)
    return {"parts": parts, "groups": [[n, name] for n, name in (groups or {}).items()], "steps": list(FLOW), "enough": FEW, "asks": relax.ENOUGH, "least": PAIR_LEAST, "kinds": KINDS, "areas": names, "days": len(pd.date_range(events["day"].min(), end)), "homes": len(fair)}
