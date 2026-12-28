"""後台的計算：依期間、地區、租金、族群篩選，再算人數、收藏率和時段。只算數字，不管畫面。"""

import numpy as np
import pandas as pd

from rentwise import marketing, segments

RECENT, ALL = "最近 30 天", "全部期間"
DAYS = 30
RENTS = {"未滿 8 千": (0, 8000), "8 千–1.2 萬": (8000, 12000), "1.2–1.6 萬": (12000, 16000), "1.6–2 萬": (16000, 20000), "2–3 萬": (20000, 30000), "3 萬以上": (30000, 10 ** 9)}
BUDGETS = {"未滿 1 萬": (0, 10000), "1–1.5 萬": (10000, 15000), "1.5–2 萬": (15000, 20000), "2–3 萬": (20000, 30000), "3 萬以上": (30000, 10 ** 9)}
EQUIPMENT = {"陽台": "has_balcony", "電梯": "has_elevator", "可開伙": "can_cook", "可養寵物": "can_pet"}
STEPS = {"看過房源": "click", "收藏": "favorite", "加入比較": "compare", "前往 591": "open_591"}
WEEK = ["週一", "週二", "週三", "週四", "週五", "週六", "週日"]
FEWEST = 30         # 看過的房源比這少，比例不可靠，不列出來


def load(source):
    """某個來源的全部資料。events 多了 day 欄。"""
    with marketing.connect() as db:
        out = {t: marketing.read(db, t, source) for t in ("users", "events", "customer_clusters", "rfm_scores", "emotion_logs", "experiments", "explore_runs", "explore_moods", "recommend_runs", "recommend_scores")}
    at = pd.to_datetime(out["events"]["at"])
    out["events"] = out["events"].assign(at=at, day=at.dt.normalize())
    return out


def among(events, homes, area=None, rent=None, people=None):
    """只留這個地區、這個租金的房源上的操作，以及這些人。選了地區或租金，搜尋就不算，因為搜尋沒有對應的房源。"""
    if area:
        events = events[events["listing_id"].isin(homes.loc[homes["district"] == area, "id"])]
    if rent:
        low, high = RENTS[rent]
        events = events[(events["rent"] >= low) & (events["rent"] < high)]
    return events if people is None else events[events["user_id"].isin(people)]


def window(events, end, period):
    """這段期間和前一段。看全部時沒有前一段，回傳 None；資料不滿兩段也是。"""
    if period == ALL:
        return events, None
    days = lambda n: end - pd.Timedelta(days=n)
    before = events[(events["day"] > days(2 * DAYS)) & (events["day"] <= days(DAYS))]
    return events[events["day"] > days(DAYS)], before if len(before) else None


def people(events, action=None):
    return (events if action is None else events[events["action"] == action])["user_id"].nunique()


def totals(events):
    """四個重點數字。收藏轉換率是看過房源的人裡，有幾成收藏過。"""
    lookers = events.loc[events["action"] == "click", "user_id"].unique()
    savers = events.loc[events["action"] == "favorite", "user_id"].unique()
    return {"people": people(events), "views": int((events["action"] == "click").sum()), "saves": int((events["action"] == "favorite").sum()),
            "rate": len(np.intersect1d(lookers, savers)) / len(lookers) * 100 if len(lookers) else None}


def daily(events, start, end):
    """每天幾人，沒人來的那天是 0。"""
    return events.groupby("day")["user_id"].nunique().reindex(pd.date_range(start, end), fill_value=0)


def funnel(events):
    """每一步都要做過前面幾步才算，所以人數只會越來越少。"""
    left, out = None, {}
    for name, action in STEPS.items():
        did = set(events.loc[events["action"] == action, "user_id"])
        left = did if left is None else left & did
        out[name] = len(left)
    return out


def areas(events, homes, count=6):
    seen = events.loc[events["action"] == "click", "listing_id"].map(homes.set_index("id")["district"])
    return seen.value_counts().head(count)


def in_bands(values, bands):
    """每個級距幾人，沒人的也列出來。"""
    return pd.Series({name: int(((values >= low) & (values < high)).sum()) for name, (low, high) in bands.items()})


def pairs(events, homes):
    """每人看過的每間房源一列：有沒有收藏、有沒有看 AI 避雷，加上設備。同一間看很多次只算一次。"""
    keys = ["user_id", "listing_id"]
    did = lambda action: pd.MultiIndex.from_frame(events.loc[events["action"] == action, keys].drop_duplicates())
    out = events[events["action"] == "click"].drop_duplicates(keys)[[*keys, "rent"]]
    index = pd.MultiIndex.from_frame(out[keys])
    out = out.assign(saved=index.isin(did("favorite")), risk=index.isin(did("risk")))
    return out.merge(homes[["id", *EQUIPMENT.values()]], left_on="listing_id", right_on="id", how="left")


def save_rate(seen):
    """收藏率（%），太少就不算。"""
    return seen["saved"].mean() * 100 if len(seen) >= FEWEST else None


def by_rent(seen):
    rates = {name: save_rate(seen[(seen["rent"] >= low) & (seen["rent"] < high)]) for name, (low, high) in RENTS.items()}
    return {k: v for k, v in rates.items() if v is not None}


def by_equipment(seen):
    """{設備: (沒有, 有)}，差最多的在前。已經不在房源資料裡的查不到設備，不算。"""
    known = seen[seen["id"].notna()]
    rates = {name: (save_rate(known[known[c] != 1]), save_rate(known[known[c] == 1])) for name, c in EQUIPMENT.items()}
    return dict(sorted(((k, v) for k, v in rates.items() if None not in v), key=lambda x: x[1][0] - x[1][1]))


def by_risk(seen):
    """(看過 AI 避雷的收藏率, 沒看過的)。"""
    return save_rate(seen[seen["risk"]]), save_rate(seen[~seen["risk"]])


def hours(events):
    """星期 × 每兩小時的造訪次數。一次造訪用第一個操作的時間。"""
    start = events.groupby("session_id")["at"].min()
    return pd.crosstab(start.dt.day_of_week, start.dt.hour // 2).reindex(index=range(7), columns=range(12), fill_value=0).to_numpy()


def clock(hour):
    """20 → 晚上 8 點"""
    part = "凌晨" if hour < 6 else "早上" if hour < 12 else "中午" if hour == 12 else "下午" if hour < 18 else "晚上"
    return f"{part} {hour if hour <= 12 else hour - 12} 點"


def between(start, end):
    """20、22 → 晚上 8 點到 10 點；跨時段才再寫一次早上、下午。"""
    a, b = clock(start), clock(end)
    return f"{a}到 {b.split(' ', 1)[1]}" if a[:2] == b[:2] else f"{a}到{b}"


def short_names(groups):
    """分群名稱取第一個特點就好；會重複時才用全名。groups 是分群報告的「各群」。"""
    short = {g["cluster"]: g["name"].split("、")[0] for g in groups}
    return short if len(set(short.values())) == len(short) else {g["cluster"]: g["name"] for g in groups}


def ends(weights):
    """平面圖的軸代表什麼：這個方向上權重最大的特點。回傳 (小的那端, 大的那端)。"""
    size = [(np.mean([weights[segments.FEATURES[c]] for c in columns]), high, low) for columns, high, low in segments.TRAITS]
    value, high, low = max(size, key=lambda x: abs(x[0]))
    return (low, high) if value > 0 else (high, low)


def recency_table(scores):
    """R × F 的人數，上面是最近來過的，左邊是來得少的。"""
    return pd.crosstab(scores["r"], scores["f"]).reindex(index=range(5, 0, -1), columns=range(1, 6), fill_value=0).to_numpy()


def crossing(clusters, scores, names):
    """每一群裡六類顧客各占多少（%）。names 是 {群: (名稱, 顏色)}。"""
    count = segments.crossed(clusters.assign(name=clusters["cluster"].map(lambda n: names[n][0])), scores)
    return (count.div(count.sum(axis=1), axis=0) * 100).reindex([name for name, _ in names.values()]).dropna()
