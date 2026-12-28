"""從全站房源挑出最適合的幾間，不用先收藏。

分數和 advise.py 完全一樣，差別是整批一起算。比重在瀏覽器裡拉，所以先挑出不管怎麼拉都可能上榜的（contenders），
再由 ranked 或 assets/match/match.js 依比重排名。
"""

import numpy as np
import pandas as pd

from rentwise import advise, store
from rentwise.social_housing import CONFIRMED
from rentwise.walk import SPEED

SHOWN = 8           # 列出幾間


def eligible(df, bands):
    """可以主動推薦的房源。社會住宅要有資格；開價已扣補助的看不出真正支出；低得不合理的可能有陷阱或填錯；地圖位置標錯的算不出離捷運多遠。"""
    limit = df["kind"].map(lambda k: bands.get(k, bands["全部"])[0]).astype(float)
    return df[(df["social_housing"] != CONFIRMED) & ~df["misplaced"] & df["monthly"].notna() & ~(df["deviation"].astype(float) < limit)]


def scored(df, budget, aid=False):
    """每一間五項各幾分，和 advise.judge 算出來的完全一樣，但整批一起算。欄位名稱就是 advise.WEIGHTS 的五項，另有 cost。"""
    between = lambda v, worst, best: ((v - worst) / (best - worst) * 100).clip(0, 100)
    cost = (df["monthly"] - (df["monthly_grant"] if aid else 0)).round(-1)
    near = between(df["walk_m"].astype(float) / SPEED, 20, 5)
    if "commute" in df:
        near = between(df["commute"].astype(float), 60, 15).fillna(near)
    have = sum((df[c] == 1).astype(int) for c in advise.EQUIPMENT if c in df)
    if "calm" not in df:
        df = df.copy()
        store.add_calm(df)
    ping = df["ping"].astype(float) / (df["people"] if "people" in df else 1)          # 合租時看每人分到幾坪
    out = pd.DataFrame({"預算": np.where(cost > budget, between(cost, 1.3 * budget, budget) * .6, 60 + between(cost, budget, .5 * budget) * .4), "近捷運": near.fillna(50),
                        "空間": between(ping, 2, 12).fillna(50), "設備": 100 * have / len(advise.EQUIPMENT), "安心": df["calm"]}, index=df.index)
    out = out.round().astype(int)
    out["cost"], out["id"] = cost, df["id"]
    out["warnings"] = df["calm_warnings"].astype(int)
    return out


def with_costs(df, bands, settings):
    """照使用者的費用設定重算可以推薦的房源，算法和詳細頁同一套。一萬多間約需一兩秒，由 app.py 記住結果。"""
    out = distinct(eligible(df, bands)).copy()
    store.add_monthly(out, **settings)
    out["people"] = np.where(out["kind"] == "整層住家", settings["people"], 1)
    return out[["monthly", "monthly_grant", "monthly_silent", "people"]]


def distinct(df):
    """推薦名單用的：要有照片，同一棟同價的只留一間。"""
    df = df[df["images"].fillna("").str.contains("http")]
    return df[~(df.duplicated(["lat", "lng", "kind", "rent"]) & df["lat"].notna())]


def contenders(scores, count=SHOWN):
    """不管比重怎麼分都可能進前幾名的。五項都不輸、又排得更前面的已經有 count 間，就不可能上榜。"""
    parts = list(advise.WEIGHTS)
    line = scores.assign(all=scores[parts].sum(axis=1)).sort_values(["all", "cost", "id"], ascending=[False, True, True])
    values, cost, number = line[parts].to_numpy(), line["cost"].to_numpy(), line["id"].to_numpy()
    kept = []
    for i in range(len(line)):        # 能壓過第 i 間的，總和一定不比它低，所以只要往前看留下來的
        before = np.array(kept, dtype=int)
        ahead = (values[before] >= values[i]).all(axis=1) & ((cost[before] < cost[i]) | ((cost[before] == cost[i]) & (number[before] < number[i])))
        if ahead.sum() < count:
            kept.append(i)
    return line.iloc[kept].drop(columns="all")


def ranked(scores, weights, count=SHOWN):
    """依比重排名，和 match.js 的 rank 一樣：總分四捨五入，同分時便宜的在前。weights：五個整數，加起來不超過 100，沒分完就照現有的比例算。"""
    points, full = scores[list(advise.WEIGHTS)].to_numpy() @ np.array(weights), sum(weights)
    total = (2 * points + full) // (2 * full)
    return scores.assign(total=total).sort_values(["total", "cost", "id"], ascending=[False, True, True]).head(count)
