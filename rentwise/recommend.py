"""從全站房源挑出最適合的幾間，不用先收藏。

分數和 advise.py 的「幫你選」完全一樣。避雷分析要逐間讀描述，全站都讀太慢，所以先用查得到的欄位算出
每一間「最高可能拿幾分」，由高到低逐批細算，直到剩下的都不可能超越為止。
"""

import numpy as np

from rentwise import advise, predict, store
from rentwise.social_housing import CONFIRMED
from rentwise.walk import SPEED

SHOWN = 8           # 列出幾間
BATCH = 40
MOST = 480          # 最多細算幾間，避免等太久


def eligible(df, bands):
    """可以主動推薦的房源。社會住宅要有資格；開價已扣補助的看不出真正支出；低得不合理的可能有陷阱或填錯。"""
    limit = df["kind"].map(lambda k: bands.get(k, bands["全部"])[0]).astype(float)
    return df[(df["social_housing"] != CONFIRMED) & df["monthly"].notna() & ~(df["deviation"].astype(float) < limit)]


def ceiling(df, weights, budget, aid=False):
    """不讀描述，算出每一間最高可能的總分（安心先當作滿分）。"""
    between = lambda v, worst, best: ((v - worst) / (best - worst) * 100).clip(0, 100)
    cost = df["monthly"] - (df["monthly_grant"] if aid else 0)
    price = np.where(cost > budget, between(cost, 1.3 * budget, budget) * .6, 60 + between(cost, budget, .5 * budget) * .4)
    near = between(df["walk_m"].astype(float) / SPEED, 20, 5)
    if "commute" in df:
        near = between(df["commute"].astype(float), 60, 15).fillna(near)
    space = between(df["ping"].astype(float), 2, 12)
    have = sum((df[c] == 1).astype(int) for c in advise.EQUIPMENT if c in df)
    parts = {"預算": price, "近捷運": near.fillna(50), "空間": space.fillna(50), "設備": 100 * have / len(advise.EQUIPMENT), "安心": 100}
    return sum(parts[k] * w for k, w in weights.items()) / 100


def top(df, weights, budget, aid=False, count=SHOWN):
    """df 是已經符合條件的房源。回傳和 advise.rank 一樣的清單，分數高的在前。"""
    if df.empty:
        return []
    best_case = ceiling(df, weights, budget, aid).sort_values(ascending=False, kind="stable")
    done, seen = [], set()
    for start in range(0, min(len(best_case), MOST), BATCH):
        # 各項會先四捨五入，所以留 1 分的誤差
        if len(done) >= count and best_case.iloc[start] + 1 < done[count - 1]["total"]:
            break
        homes = []
        for _, line in df.loc[best_case.index[start:start + BATCH]].iterrows():
            same = (line["lat"], line["lng"], line["kind"], line["rent"])       # 同一棟同價的只留一間，名單才不會都是同一處
            if line["lat"] == line["lat"] and same in seen:
                continue
            seen.add(same)
            homes.append(store.record(line))
        done = sorted(done + advise.rank(homes, weights, budget, aid), key=advise.order)
    return done[:count]
