"""真人體驗的分析：進度、價格揭露、表情和推薦實驗。只算數字，不管畫面。

人很少，所以只比同一個人前後的差別，太少的就不列，也不做顯著性檢定。
"""

import json

import numpy as np
import pandas as pd

STAGES = ["photo", "rent", "fair_rent"]             # 只看照片、知道租金、知道行情
BANDS = {"high": "高於預估範圍", "near": "在預估範圍內", "low": "低於預估範圍"}
LOOKS = ["採光好", "新裝潢", "陽台", "電梯"]
NAMES = {"A": ("A・條件篩選", "依設定的條件篩選，再隨機抽取；候選不足時會放寬條件"), "B": ("B・條件＋偏好與行為", "參考作答、瀏覽和收藏，有分群資料時一併參考"), "C": ("C・B＋照片階段表情", "以 B 為基礎，再參考看照片時的開心類別分數")}       # 三種推薦方式
ARMS = list(NAMES)
MOVED = 10              # 開心的比例差幾個百分點，才算和平常不一樣
TOURED, PICKS = 6, 3    # 看房模式幾間、每種推薦方式幾間
FEWEST = 5              # 少於這麼多次（或這麼多人），不列出來、也不下結論
CLOSE = .3              # 平均評分差不到這麼多，就說差不多
HAPPY, SAME, UNHAPPY = "開心分數上升", "變化未達門檻", "開心分數下降"


def details(experiments):
    """把 detail 裡的 JSON 攤開。沒有記到的是空的。"""
    kept = [json.loads(x) if isinstance(x, str) else {} for x in experiments["detail"]]
    out = experiments.reset_index(drop=True)
    for name in ("band", "looks", "of"):
        out[name] = pd.Series([x.get(name) for x in kept], dtype=object)
    return out


def moods(logs):
    """每段表情比自己平常多幾個百分點的開心。平常用這一段之前最近一次記的；沒記過平常的不算。"""
    logs = logs.sort_values("log_id")
    usual = logs["happy"].where(logs["stage"] == "usual").groupby(logs["user_id"]).ffill()
    out = logs.assign(change=(logs["happy"] - usual) * 100)
    return out[(out["stage"] != "usual") & out["change"].notna()].drop_duplicates(["user_id", "listing_id", "stage"], keep="last")[["user_id", "listing_id", "stage", "change"]]


def feeling(change):
    return HAPPY if change >= MOVED else UNHAPPY if change <= -MOVED else SAME


def progress(data):
    """每位體驗者一列：自己點開幾間、看房模式看完幾間、有沒有玩完租屋偏好探索、有沒有開攝影機、推薦評了幾間、共要評幾間（中途有房源下架會變少，看最後一次）、三步是不是都完成。"""
    clicks = data["events"][data["events"]["action"] == "click"].groupby("user_id")["listing_id"].nunique()
    tests = details(data["experiments"])
    toured = tests[(tests["experiment"] == "price") & (tests["arm"] == STAGES[-1])].groupby("user_id")["listing_id"].nunique()
    rated = tests[tests["experiment"] == "recommend"].groupby("user_id")
    people = data["users"].sort_values("created_at")["user_id"]
    out = pd.DataFrame({"homes": clicks, "toured": toured, "rated": rated["listing_id"].nunique(), "of": rated["of"].last()}).reindex(people)
    out["homes"], out["toured"], out["rated"] = (out[c].fillna(0).astype(int) for c in ("homes", "toured", "rated"))
    runs, felt = data.get("explore_runs"), data.get("explore_moods")
    out["explored"] = out.index.isin(runs.loc[runs["finished_at"].notna(), "user_id"]) if runs is not None else False
    out["camera"] = out.index.isin(data["emotion_logs"]["user_id"]) | (out.index.isin(felt["user_id"]) if felt is not None else False)
    out["three"] = out.index.isin(tests.loc[tests["arm"] == "C", "user_id"])
    out["done"] = (out["rated"] > 0) & (out["rated"] >= pd.to_numeric(out["of"]).fillna(np.inf))
    return out


# ---------- 價格揭露 ----------

def priced(experiments):
    """三個階段都評完的，一間一列：photo、rent、fair_rent 的評分、想不想收藏、價位、設備。"""
    tests = details(experiments[experiments["experiment"] == "price"].sort_values("record_id")).drop_duplicates(["user_id", "listing_id", "arm"], keep="last")
    if tests.empty:
        return pd.DataFrame(columns=["user_id", "listing_id", *STAGES, "would_save", "band", "looks"])
    keys = ["user_id", "listing_id"]
    out = tests.pivot(index=keys, columns="arm", values="liking").reindex(columns=STAGES).dropna()
    last = tests[tests["arm"] == STAGES[-1]].set_index(keys)[["would_save", "band", "looks"]]
    return out.join(last).reset_index()


def reveal(seen):
    """{價位: 三個階段的平均評分}，太少的價位不列。"""
    return {name: [float(v) for v in part[STAGES].mean()] for band, name in BANDS.items() if len(part := seen[seen["band"] == band]) >= FEWEST}


def biggest_change(lines):
    """知道行情後和只看照片時比，變最多的價位：(名稱, 差幾分)。都沒什麼變是 None。"""
    change = {name: v[-1] - v[0] for name, v in lines.items()}
    name = max(change, key=lambda k: abs(change[k]), default=None)
    return (name, change[name]) if name and abs(change[name]) >= CLOSE else None


# ---------- 表情 ----------

def with_moods(seen, logs):
    """只看照片那一步有讀到表情的，加上 change 和 mood。"""
    felt = moods(logs)
    out = seen.merge(felt[felt["stage"] == "photo"].drop(columns="stage"), on=["user_id", "listing_id"])
    return out.assign(mood=[feeling(x) for x in out["change"]])


def by_look(felt):
    """{特色: (沒有, 有)}，各比平常多幾個百分點的開心。兩邊都要夠多次才列，差最多的在前。"""
    known = felt[felt["looks"].map(lambda x: isinstance(x, list))]
    out = {}
    for name in LOOKS:
        have = known["looks"].map(lambda x: name in x).astype(bool)
        if min(have.sum(), (~have).sum()) >= FEWEST:
            out[name] = float(known.loc[~have, "change"].mean()), float(known.loc[have, "change"].mean())
    return dict(sorted(out.items(), key=lambda x: x[1][0] - x[1][1]))


def agreement(felt):
    """(自評 × 表情的次數表, 一致幾次, 共幾次)。喜歡配開心、普通配差不多、不喜歡配不開心算一致。"""
    said = pd.cut(felt["photo"].astype(float), [0, 2, 3, 5], labels=["不喜歡", "普通", "喜歡"]).astype(str)
    table = pd.crosstab(said, felt["mood"]).reindex(index=["喜歡", "普通", "不喜歡"], columns=[HAPPY, SAME, UNHAPPY], fill_value=0)
    return table, int(np.trace(table.to_numpy())), int(table.to_numpy().sum())


def save_by_mood(felt):
    """{表情: 想收藏的 %}，太少的不列。"""
    return {name: float(part["would_save"].astype(float).mean() * 100) for name in (HAPPY, SAME, UNHAPPY) if len(part := felt[felt["mood"] == name]) >= FEWEST}


# ---------- 推薦實驗 ----------

def compared(experiments, arms=ARMS):
    """這幾種方式都評完的人。回傳評分紀錄，一間被兩種方式選到就有兩列。"""
    tests = experiments[experiments["experiment"] == "recommend"]
    count = tests.groupby(["user_id", "arm"]).size().unstack(fill_value=0).reindex(columns=ARMS, fill_value=0)
    ready = count.index[(count[arms] >= PICKS).all(axis=1)]
    return tests[tests["user_id"].isin(ready) & tests["arm"].isin(arms)]


def arm_scores(tests):
    """每人每種方式的平均評分，一人一列。"""
    return tests.groupby(["user_id", "arm"])["liking"].mean().unstack()


def arm_saves(tests):
    return tests.groupby("arm")["would_save"].mean() * 100


def favourites(scores):
    """每種方式是幾個人的最高分，同分都算。"""
    return scores.round(6).eq(scores.round(6).max(axis=1), axis=0).sum()


def by_position(tests):
    """依看到的順序，每三間一組的平均評分。同一間只算一次。"""
    once = tests.drop_duplicates(["user_id", "listing_id"])
    group = (once["position"] - 1) // PICKS
    return {f"第 {PICKS * g + 1} 到 {PICKS * g + PICKS} 間": float(v) for g, v in once.groupby(group)["liking"].mean().items()}


def shared(tests):
    """「再加上表情」選的，平均每人有幾間和「加上偏好和行為」一樣。一樣越多，越看不出差別。"""
    sets = tests.groupby(["user_id", "arm"])["listing_id"].agg(set).unstack()
    return float(np.mean([len(b & c) for b, c in zip(sets["B"], sets["C"])]))
