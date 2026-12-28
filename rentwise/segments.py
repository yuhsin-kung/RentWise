"""顧客分群：K-Means 和 RFM，結果寫回 marketing.db。

    python -m rentwise.segments                      兩個都做（模擬資料）
    python -m rentwise.segments --listings 路徑      房源資料在別的地方時

K-Means：清洗 → 每人十個特徵 → StandardScaler → 手肘法＋輪廓係數選群數 → K-Means → PCA 畫成平面。
RFM：R 最近一次有效看房距今幾天、F 近 30 天有幾天有效看房、M 每月租金預算（沒有成交紀錄，用預算代替，不參與分類）。
選群數的過程和各群平均存在 data/clusters.json，給後台畫圖。
"""

import argparse
import json
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.decomposition import PCA
from sklearn.metrics import adjusted_rand_score, silhouette_score
from sklearn.preprocessing import StandardScaler

from rentwise import marketing, paths
from rentwise.marketing import REAL, SIMULATED

SEED = 2026
FEWEST_HOMES = 5            # 看過的房源比這少，平均值不可靠，不分群
FEWEST_PEOPLE = 100         # 人太少分不出穩定的群
IDLE = 600                  # 一間看超過 10 分鐘，當作開著頁面離開了
TRIED = range(2, 11)        # 試這些群數

FEATURES = {"rent": "平均瀏覽租金", "ping": "平均瀏覽坪數", "seconds": "平均瀏覽秒數", "save_rate": "收藏比例", "compares": "比較次數", "walk_m": "到捷運步行公尺",
            "budget": "租金預算", "elevator": "看有電梯的比例", "balcony": "看有陽台的比例", "pet": "看可養寵物的比例"}
# 命名用：意思相近的特徵算同一件事，不然名字會重複講預算。(欄位, 比平均高怎麼說, 比平均低怎麼說)
TRAITS = [(["budget", "rent", "ping"], "高預算大坪數", "低預算小坪數"), (["elevator", "balcony"], "重視電梯陽台", "不挑電梯陽台"), (["pet"], "找可養寵物", "不養寵物"),
          (["walk_m"], "離捷運遠也看", "要離捷運近"), (["seconds"], "看得仔細", "看得快"), (["save_rate", "compares"], "常收藏比較", "少收藏比較")]
SKEWED = ["rent", "ping", "seconds", "compares", "budget"]      # 少數人特別大，先取對數

SEGMENTS = ["近期常看房", "近期偶爾看房", "一週以上未看房", "兩週以上未看房", "30 天以上未看房"]          # 活躍度類型，由活躍到久未看房
GLANCE = 10                 # 看不到 10 秒，當作點錯或只是滑過
SERIOUS = ["favorite", "compare", "cost", "risk", "open_591"]
RECENT_DAYS = 30


def clean(events):
    """去掉連點造成的重複，離開時間不合理的當作沒記到。"""
    events = events.drop_duplicates(["user_id", "at", "action", "listing_id"]).copy()
    events.loc[(events["seconds"] > IDLE) | (events["seconds"] <= 0), "seconds"] = np.nan
    return events


def budgets(users, events):
    """每人的預算；沒填的用看過的租金中位數代替。回傳 (預算, 是不是代替的)，兩者都沒有的人不在裡面。"""
    told = users.set_index("user_id")["budget"].astype(float)
    seen = events[events["action"] == "click"].groupby("user_id")["rent"].median().astype(float)
    budget = told.fillna(seen.reindex(told.index)).dropna()
    return budget, told.reindex(budget.index).isna()


def features(users, events, homes):
    """每人一列十個特徵。看過的房源太少的不算。同一間看很多次只算一間。"""
    events = clean(events)
    clicks = events[events["action"] == "click"].drop_duplicates(["user_id", "listing_id"])
    about = pd.DataFrame({"listing_id": homes["id"], "ping": homes["ping"].astype(float), "walk_m": homes["walk_m"].astype(float),
                          "elevator": homes["has_elevator"] == 1, "balcony": homes["has_balcony"] == 1, "pet": homes["can_pet"] == 1})
    seen = clicks.merge(about, on="listing_id")          # 已經不在房源資料裡的查不到條件，略過
    if seen.empty:
        return pd.DataFrame(columns=list(FEATURES), dtype=float)
    by = seen.groupby("user_id")
    out = by[["rent", "ping", "walk_m", "elevator", "balcony", "pet"]].mean()
    people = lambda action: events[events["action"] == action]
    count = lambda x: x.reindex(out.index).fillna(0)
    out["seconds"] = people("view").groupby("user_id")["seconds"].mean()
    out["save_rate"] = count(people("favorite").groupby("user_id")["listing_id"].nunique()) / clicks.groupby("user_id").size()
    out["compares"] = count(people("compare").groupby("user_id").size())
    out["budget"] = budgets(users, events)[0]
    out = out.loc[by.size() >= FEWEST_HOMES, list(FEATURES)].astype(float)
    return out.fillna(out.median())


def elbow(ks, inertia):
    """手肘：離頭尾連線最遠的那一點。"""
    x, y = (np.array(ks) - ks[0]) / (ks[-1] - ks[0]), (np.array(inertia) - inertia[-1]) / (inertia[0] - inertia[-1])
    return int(ks[int(np.argmax(1 - x - y))])


def choose(ks, inertia, outline):
    """兩種方法一起用：手肘法找大概範圍，再從前後各一群裡挑輪廓係數最高的。
    只看輪廓係數會偏向兩三個大群，把預算差很多的人混在一起。"""
    near = [k for k in ks if abs(k - elbow(ks, inertia)) <= 1 and k > 2]
    return max(near, key=outline.get)


def name_groups(centers):
    """用和平均差最多的特點命名，兩個不夠分辨就多加一個。centers 是標準化後的各群平均。"""
    ranked = []
    for _, row in centers.iterrows():
        size = [(row[columns].mean(), high, low) for columns, high, low in TRAITS]
        ranked.append([high if v > 0 else low for v, high, low in sorted(size, key=lambda t: -abs(t[0]))])
    for size in range(2, len(TRAITS) + 1):
        names = ["、".join(r[:size]) for r in ranked]
        if len(set(names)) == len(names):
            break
    return names


def scaled(table):
    """取對數再標準化，每項特徵的影響才會一樣大。"""
    ready = table.copy()
    ready[SKEWED] = np.log1p(ready[SKEWED])
    return StandardScaler().fit_transform(ready)


def fit(x, k, seed=SEED):
    return KMeans(k, n_init=10, random_state=seed).fit(x)


def numbered(labels, table):
    """編號依預算由低到高，重跑時順序才固定。"""
    order = table["budget"].groupby(labels).median().sort_values().index
    return pd.Series(labels, table.index).map({old: new for new, old in enumerate(order, 1)})


def cluster(table):
    """回傳 (每人的群和平面座標, 報告)。群數用輪廓係數決定，手肘法一起列出來對照。"""
    if len(table) < FEWEST_PEOPLE:
        raise ValueError(f"只有 {len(table)} 人的資料夠用，至少要 {FEWEST_PEOPLE} 人才分得出穩定的群。")
    x = scaled(table)
    models = {k: fit(x, k) for k in TRIED}
    inertia = [models[k].inertia_ for k in TRIED]
    outline = {k: silhouette_score(x, models[k].labels_) for k in TRIED}
    best = choose(list(TRIED), inertia, outline)

    labels = numbered(models[best].labels_, table)
    centers = pd.DataFrame(x, table.index, table.columns).groupby(labels).mean()
    names = dict(zip(centers.index, name_groups(centers)))

    # 穩不穩：每次抽八成的人重分，看同一批人是不是還在一起
    rng, same = np.random.default_rng(SEED), []
    for i in range(10):
        part = rng.choice(len(x), int(.8 * len(x)), replace=False)
        same.append(adjusted_rand_score(labels.iloc[part], fit(x[part], best, i).labels_))

    pca = PCA(2, random_state=SEED)
    flat = pca.fit_transform(x)
    people = pd.DataFrame({"cluster": labels, "name": labels.map(names), "pc1": flat[:, 0], "pc2": flat[:, 1]}, table.index)
    report = {"人數": len(table), "群數": best, "手肘法建議": elbow(list(TRIED), inertia), "輪廓係數最高": max(outline, key=outline.get), "輪廓係數": round(outline[best], 3), "穩定度": round(float(np.mean(same)), 3),
              "試過的群數": [{"k": k, "組內平方和": round(i, 1), "輪廓係數": round(outline[k], 3)} for k, i in zip(TRIED, inertia)],
              "PCA保留變異": [round(float(v), 3) for v in pca.explained_variance_ratio_],
              "PCA權重": {FEATURES[c]: [round(float(v), 3) for v in w] for c, w in zip(table.columns, pca.components_.T)},
              "各群": [{"cluster": int(n), "name": names[n], "人數": int((labels == n).sum()),
                      "平均": {FEATURES[c]: round(float(v), 3) for c, v in table[labels == n].mean().items()},
                      "和整體差幾個標準差": {FEATURES[c]: round(float(v), 2) for c, v in centers.loc[n].items()}} for n in centers.index]}
    return people, report


def viewings(events):
    """有效看房：在網站上看一間房源 10 秒到 10 分鐘，或對它收藏、比較、查費用、看避雷、前往原刊登。不是到現場看房。"""
    looked = (events["action"] == "view") & events["seconds"].between(GLANCE, IDLE)
    out = events[(looked | events["action"].isin(SERIOUS)) & events["listing_id"].notna()]
    return out.assign(day=pd.to_datetime(out["at"]).dt.normalize())


def rfm(users, events, as_of):
    """每人的 R、F、M、1 到 5 分和活躍度類型。沒有有效看房的人不在裡面。

    R 是最近一次有效看房距今幾天，F 是近 30 天有幾天有效看房。M 用月租預算代替，因為沒有成交金額；它不是消費價值，也不參與分類。
    分數用固定門檻，不和別人比，所以人少時也能用。
    """
    today = pd.Timestamp(as_of)
    seen = viewings(events)
    by = seen[seen["day"] <= today].drop_duplicates(["user_id", "day"]).groupby("user_id")["day"]
    budget, guessed = budgets(users, events)
    out = pd.DataFrame({"recency_days": (today - by.max()).dt.days, "visit_days_30": by.agg(lambda d: (d > today - pd.Timedelta(days=RECENT_DAYS)).sum()), "budget": budget, "budget_guessed": guessed.astype(float)}).dropna().astype(int)
    grade = lambda values, edges: np.searchsorted(edges, values, side="right") + 1
    out["r"] = 6 - grade(out["recency_days"], [3, 7, 14, 30])         # 2 天內 5 分、6 天內 4、13 天內 3、29 天內 2
    out["f"] = grade(out["visit_days_30"], [1, 3, 5, 8])               # 0 天 1 分、1–2 天 2、3–4 天 3、5–7 天 4、8 天以上 5
    out["m"] = grade(out["budget"], [10000, 15000, 20000, 30000])
    out["segment"] = np.select([out["r"] == 1, out["r"] == 2, out["r"] == 3, out["f"] >= 4], [SEGMENTS[4], SEGMENTS[3], SEGMENTS[2], SEGMENTS[0]], SEGMENTS[1])
    return out


def crossed(groups, scores):
    """每個 K-Means 族群裡，五種活躍度各有幾人。"""
    both = groups.set_index("user_id")[["name"]].join(scores.set_index("user_id")["segment"], how="inner")
    return pd.crosstab(both["name"], both["segment"]).reindex(columns=SEGMENTS, fill_value=0)


def replace(db, table, source, rows):
    db.execute(f"DELETE FROM {table} WHERE user_id IN (SELECT user_id FROM users WHERE source = ?)", (source,))
    marketing.add(db, table, rows.reset_index(names="user_id").to_dict("records"))


def run(db, homes, source=SIMULATED, as_of=None):
    """兩個都算好再一起寫入。as_of 預設是資料的最後一天。真人不到 100 位時只做 RFM。回傳 (分群報告或 None, RFM 表)。"""
    users, sessions, events = (marketing.read(db, t, source) for t in ("users", "sessions", "events"))
    if sessions.empty:
        raise SystemExit("還沒有造訪紀錄。模擬資料請先執行 python -m rentwise.simulate")
    as_of, report = as_of or date.fromisoformat(sessions["started_at"].max()[:10]), None
    scores = rfm(users, events, as_of)
    table = features(users, events, homes)
    if source == SIMULATED or len(table) >= FEWEST_PEOPLE:
        people, report = cluster(table)
        report = {"來源": source, "計算時間": datetime.now().isoformat(timespec="seconds"), "資料到": as_of.isoformat(), "資料太少沒分群": len(users) - len(people), **report}
        if source == SIMULATED:      # 模擬資料知道答案，可以驗算分群有沒有找回當初的設定
            report["和模擬設定的吻合度"] = round(adjusted_rand_score(users.set_index("user_id").loc[people.index, "persona"], people["cluster"]), 3)
        replace(db, "customer_clusters", source, people.assign(run_at=report["計算時間"]))
    replace(db, "rfm_scores", source, scores.assign(as_of=as_of.isoformat()))
    return report, scores


def main():
    ask = argparse.ArgumentParser(description="K-Means 分群和 RFM")
    ask.add_argument("--listings", type=Path, help="房源資料 app.db 的位置")
    ask.add_argument("--source", choices=[SIMULATED, REAL], default=SIMULATED)
    a = ask.parse_args()
    homes = marketing.homes(a.listings)
    with marketing.connect() as db:
        report, scores = run(db, homes, a.source)
        table = crossed(marketing.read(db, "customer_clusters", a.source), marketing.read(db, "rfm_scores", a.source)) if report else None
    if report:
        paths.CLUSTERS_FILE.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"K-Means：{report['人數']:,} 人分成 {report['群數']} 群（手肘法建議 {report['手肘法建議']}，單看輪廓係數最高的是 {report['輪廓係數最高']}），輪廓係數 {report['輪廓係數']}，穩定度 {report['穩定度']}")
        for g in report["各群"]:
            print(f"  {g['cluster']} {g['name']}：{g['人數']:,} 人")
    print("RFM：" + "、".join(f"{s} {(scores['segment'] == s).sum():,}" for s in SEGMENTS))
    if table is not None:
        print(table.to_string())


if __name__ == "__main__":
    main()
