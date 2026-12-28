"""找房活躍度的數字：RFM 評分、五種類型，還有這套評分能不能看出誰仍在找房。

K-Means（groups.py）回答租客喜歡什麼、遇到什麼困難；這裡回答他們目前多活躍、是否可能仍在找房。
驗證方式：退回 30 天前評分，再看之後 30 天有沒有回來看房。評分時完全不用後來的資料。
"""

import pandas as pd

from rentwise import journey, relax, segments
from rentwise.conditions import FEW
from rentwise.segments import RECENT_DAYS, SEGMENTS

FEWEST_DAYS, FEWEST_PEOPLE = 2 * RECENT_DAYS, 30        # 要有一段評分、一段驗證；人太少比例不可靠
ACTIVE = SEGMENTS[:2]                                   # 最近 7 天內有效看房
WITHIN = [("最近 7 天內", 4, 5), ("7–13 天前", 3, 3), ("14–29 天前", 2, 2)]          # 驗證 F 有沒有額外幫助時，先固定 R
OFTEN = [("1–2 天", 0, 2), ("3–4 天", 3, 3), ("5 天以上", 4, 5)]


def enough(data):
    """(紀錄橫跨幾天, 幾位使用者)。"""
    events = data["events"]
    return (0, 0) if events.empty else ((events["day"].max() - events["day"].min()).days + 1, events["user_id"].nunique())


def share(part, whole):
    return round(float(part / whole * 100), 1) if whole else None


def looking_back(data):
    """退回 30 天前評分，看每一級的人之後 30 天有幾成再次有效看房。"""
    events, end = data["events"], data["events"]["day"].max()
    then = end - pd.Timedelta(days=RECENT_DAYS)
    known = events["day"] <= then
    scores = segments.rfm(data["users"], events[known], then)          # 只給那天以前的紀錄
    later = segments.viewings(events[~known])["user_id"].unique()
    scores["back"] = scores.index.isin(later)
    rate = lambda part: [len(part), int(part["back"].sum()), share(part["back"].sum(), len(part))]
    return {"day": then.date().isoformat(), "until": end.date().isoformat(), "all": rate(scores), "levels": {c: [rate(scores[scores[c] == n]) for n in range(1, 6)] for c in "rfm"},
            "types": [rate(scores[scores["segment"] == n]) for n in SEGMENTS], "same": [[rate(scores[scores["r"].between(a, b) & scores["f"].between(x, y)]) for _, x, y in OFTEN] for _, a, b in WITHIN]}


def short_of_homes(data, active, fair):
    """仍在看房的人，近 30 天的搜尋是不是大多不到 12 間。{使用者: 是或否}，沒搜尋的不在裡面。"""
    events, near = data["events"], relax.areas()
    events = events[(events["day"] > events["day"].max() - pd.Timedelta(days=RECENT_DAYS)) & events["user_id"].isin(active)]
    found = journey.searches(events, data["users"], near).drop_duplicates(["user_id", "areas", "kinds", "low", "budget", "walk", "needs"])
    if found.empty:
        return pd.Series(dtype=bool)
    return (journey.supply(found, fair, near)["now"] < FEW).groupby(found["user_id"]).mean() >= .5


def build(data, fair, names):
    """送到瀏覽器的全部資料。names 是 {群: (名稱, 顏色)}，沒有分群結果時是空的。"""
    events, end = data["events"], data["events"]["day"].max()
    scores = segments.rfm(data["users"], events, end)
    seen = segments.viewings(events)
    recent = seen[seen["day"] > end - pd.Timedelta(days=RECENT_DAYS)].groupby("user_id")["listing_id"].nunique().reindex(scores.index).fillna(0)
    types = [[name, len(part), int(part["budget"].median()) if len(part) else None, float(recent.loc[part.index].median()) if len(part) else None] for name in SEGMENTS for part in [scores[scores["segment"] == name]]]
    active = scores.index[scores["segment"].isin(ACTIVE)]
    short, group = short_of_homes(data, active, fair), data["customer_clusters"].set_index("user_id")["cluster"].reindex(scores.index)
    clans = []
    for n, (name, color) in names.items():
        mine = scores[group == n]
        judged = short[short.index.isin(mine.index)]
        clans.append({"name": name, "color": color, "n": len(mine), "types": [int((mine["segment"] == s).sum()) for s in SEGMENTS], "active": int(mine["segment"].isin(ACTIVE).sum()), "judged": len(judged), "short": int(judged.sum())})
    return {"n": len(scores), "all": len(data["users"]), "day": end.date().isoformat(), "days": enough(data)[0], "types": types, "levels": {c: [int((scores[c] == n).sum()) for n in range(1, 6)] for c in "rfm"},
            "grid": pd.crosstab(scores["r"], scores["f"]).reindex(index=range(5, 0, -1), columns=range(1, 6), fill_value=0).to_numpy().tolist(), "guessed": int(scores["budget_guessed"].sum()),
            "back": looking_back(data), "within": [x[0] for x in WITHIN], "often": [x[0] for x in OFTEN], "clans": clans, "judged": len(short), "short": int(short.sum()), "homes": len(fair), "enough": FEW, "glance": segments.GLANCE, "idle": segments.IDLE // 60}
