"""租屋族群分析的數字：各群的輪廓、找房困難，和 K-Means 分得好不好。

分群本身在 segments.py，結果存在資料庫和 clusters.json。這裡只整理成畫面要的樣子，另外試算其他群數給散佈圖預覽。
模擬使用者是由 simulate.py 的六種預設類型產生的，所以可以驗算 K-Means 有沒有找回原本的設定，但不能說是發現了真實客群。
"""

import pandas as pd
from sklearn.metrics import adjusted_rand_score, silhouette_samples

from rentwise import journey, segments
from rentwise.conditions import FEW, ROOMS
from rentwise.marketing import SIMULATED
from rentwise.walk import SPEED

PREVIEW = range(2, 7)            # 散佈圖可以預覽的群數
WHOLE = "整層住家"


def supply(fair):
    """真實房源的供給，用來對照每一群的困難。沒有這種房源時是空的。"""
    rooms, has = fair[fair["kind"].isin(ROOMS)], lambda d, *columns: round(float((d[list(columns)] == 1).all(axis=1).mean() * 100)) if len(d) else None
    walk = lambda low, high: rooms.loc[(rooms["walk_m"] > low * SPEED) & (rooms["walk_m"] <= high * SPEED), "rent"]
    middle = lambda x: int(x.median()) if len(x) else None
    whole = fair[fair["kind"] == WHOLE]
    return {"near": middle(walk(-1, 5)), "far": middle(walk(10, 15)), "pet": [has(rooms, "can_pet"), has(whole, "can_pet")], "both": [has(rooms, "has_elevator", "has_balcony"), has(whole, "has_elevator", "has_balcony")]}


def tested(table, clusters, best, persona=None):
    """散佈圖的點、各種群數的分法、每一群的輪廓係數，以及和預設類型的對照（只有模擬資料有）。

    採用的群數用存好的結果，其他群數現場重算。編號一律依預算由低到高。
    """
    mine = clusters.set_index("user_id")
    table = table.loc[table.index.intersection(mine.index)]
    mine, x = mine.loc[table.index], segments.scaled(table)
    labels = {k: mine["cluster"].astype(int) if k == best else segments.numbered(segments.fit(x, k).labels_, table) for k in {*PREVIEW, best} if k < len(table)}
    each = pd.Series(silhouette_samples(x, mine["cluster"]), table.index).groupby(mine["cluster"])
    out = {"x": mine["pc1"].round(2).tolist(), "y": mine["pc2"].round(2).tolist(), "k": {k: v.tolist() for k, v in sorted(labels.items())}, "each": [round(float(v), 2) for v in each.mean()]}
    if persona is not None:
        real = persona.reindex(table.index)
        both = pd.crosstab(real, mine["cluster"]).reindex(columns=sorted(mine["cluster"].unique()), fill_value=0)
        order = both.sum(axis=1).sort_values(ascending=False).index
        out |= {"match": {k: round(adjusted_rand_score(real, v), 3) for k, v in sorted(labels.items())}, "types": [[name, *map(int, both.loc[name])] for name in order]}
    return out


def build(data, spot, fair, report, names, trips, axes):
    """送到瀏覽器的全部資料。names 是 {群: (名稱, 顏色)}，trips 是使用者行為總覽的數字，axes 是散佈圖兩軸兩端的說法。"""
    simulated = report["來源"] == SIMULATED
    persona = data["users"].set_index("user_id")["persona"] if simulated else None
    table = segments.features(data["users"], data["events"], spot)
    groups, total = [], report["人數"]
    overall = {c: sum(g["平均"][c] * g["人數"] for g in report["各群"]) / total for c in segments.FEATURES.values()}
    for g in report["各群"]:
        trip = trips[f"{g['cluster']}-all"]
        top = lambda key, n, trip=trip: [x[0] for x in sorted(trip["wanted"][key], key=lambda x: -x[1])[:n]]
        groups.append({"id": g["cluster"], "name": names[g["cluster"]][0], "color": names[g["cluster"]][1], "n": g["人數"], "mean": g["平均"], "sd": g["和整體差幾個標準差"], "homes": trip["homes"][1], "seconds": trip["seconds"], "kinds": top("kinds", 1), "areas": top("areas", 2), "trouble": trip["trouble"]})
    return {"real": not simulated, "groups": groups, "overall": overall, "n": total, "all": total + report["資料太少沒分群"], "least": segments.FEWEST_HOMES, "best": report["群數"], "elbow": report["手肘法建議"], "top": report["輪廓係數最高"], "outline": report["輪廓係數"], "steady": report["穩定度"],
            "tried": [[x["k"], x["組內平方和"], x["輪廓係數"]] for x in report["試過的群數"]], "kept": report["PCA保留變異"], "weights": [[n, *w] for n, w in report["PCA權重"].items()], "axes": axes, "supply": supply(fair), "homes": len(fair), "enough": FEW, "few": journey.PAIR_LEAST,
            "scale": [[segments.FEATURES[c], round(float(table[c].mean()), 3), round(float(table[c].std(ddof=0)), 3), c in segments.SKEWED] for c in table.columns],
            "test": tested(table, data["customer_clusters"], report["群數"], persona)}
