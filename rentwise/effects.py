"""推薦成效與表情研究：把每個人的評分、模型分數和表情，整理成四個問題的答案。

一律先算每個人自己的結果，再平均，所以看得多的人不會占比較重。人數不到 FEWEST 只給人數，不給任何比例。
真人和模擬演練（rehearsal.py）用同一套算式，資料分開傳進來，不會混在一起。
"""

import json

import numpy as np
import pandas as pd
from scipy import stats

from rentwise import findings, marketing, segments, suggest
from rentwise.findings import FEWEST, PICKS

GOAL = 20               # 滿這麼多位才畫 95% 區間、說方向
SHUFFLES = 500          # 表情打亂幾次
TABLES = ["users", "events", "experiments", "explore_runs", "explore_homes", "explore_moods", "recommend_runs", "recommend_scores"]
MODELS = [("behaviour_z", "只用行為"), ("cluster_z", "只用分群"), ("base_z", "行為＋分群（B）")]
STAGES = {"photo": "liked", "reveal": "want"}       # 哪一段的表情配哪一個回答


def load(source):
    with marketing.connect() as db:
        return {t: marketing.read(db, t, source) for t in TABLES}


def summary(values, base=0):
    """平均、95% 區間和能說到哪裡。few 不下結論、early 只是初步觀察，滿 GOAL 位才看區間有沒有包含 base。"""
    v = pd.Series(values, dtype=float).dropna()
    out = {"n": len(v), "mean": None, "low": None, "high": None, "state": "few"}
    if len(v) < FEWEST:
        return out
    out |= {"mean": float(v.mean()), "state": "early"}
    if len(v) >= GOAL:
        half = float(stats.t.ppf(.975, len(v) - 1) * v.std() / np.sqrt(len(v)))
        out |= {"low": out["mean"] - half, "high": out["mean"] + half}
        out["state"] = "up" if out["low"] > base else "down" if out["high"] < base else "flat"
    return out


def fits(said, score):
    """每次拿兩間比，分數較高的正好是本人比較喜歡的，占幾 %。一樣喜歡的不算，分數一樣算一半。沒有可以比的是 None。"""
    said, score = np.asarray(said, dtype=float), np.asarray(score, dtype=float)
    keep = ~(np.isnan(said) | np.isnan(score))
    said, score = said[keep], score[keep]
    i, j = np.triu_indices(len(said), 1)
    way = np.sign(said[i] - said[j])
    return float((np.sign(score[i] - score[j]) * way + 1)[way != 0].mean() * 50) if (way != 0).any() else None


def rated(data):
    """每人每間一列：評分加上評分前存好的模型分數。只看最後一次推薦。"""
    runs = data["recommend_runs"].sort_values("run_id").drop_duplicates("user_id", keep="last")
    tests = data["experiments"][data["experiments"]["experiment"] == "recommend"]
    said = tests.sort_values("record_id").drop_duplicates(["user_id", "listing_id"], keep="last")[["user_id", "listing_id", "liking"]]
    return data["recommend_scores"][data["recommend_scores"]["run_id"].isin(runs["run_id"])].merge(said, on=["user_id", "listing_id"]), runs.set_index("user_id")


def pairs(tests, first, second):
    """同一批人對兩種推薦的評分和收藏意願。"""
    part = findings.compared(tests, [first, second])
    if not len(part):
        return None
    score = findings.arm_scores(part)[[first, second]]
    save = part.groupby(["user_id", "arm"])["would_save"].mean().unstack()[[first, second]] * 100
    out = {"n": len(score), "gap": summary(score[second] - score[first]), "save": summary(save[second] - save[first])}
    if len(score) < FEWEST:
        return out
    return out | {"scores": score.round(3).to_numpy().tolist(), "saves": save.round(1).to_numpy().tolist()}


def behaviour(homes, runs):
    """每種資訊單獨排序時，和本人喜好的吻合程度。A 是隨機抽的，沒有被模型挑過，最公平。"""
    def one(part, column):
        return [fits(x["liking"], x[column]) for _, x in part.groupby("user_id")]
    random = homes[homes["arms"].str.contains("A")]
    models = {scope: [{"name": name, **summary(one(part, column), 50)} for column, name in MODELS] for scope, part in (("all", homes), ("A", random))}
    acts, kept = [], {who: json.loads(x).get("acts", {}) for who, x in runs["detail"].items()}
    for name in suggest.ACTS:
        got = [fits(x["liking"], x["listing_id"].map(lambda n: kept[who][name].get(str(n)))) for who, x in homes.groupby("user_id") if name in kept.get(who, {})]
        acts.append({"name": name, "people": len(got), **summary(got, 50)})
    return {"n": homes["user_id"].nunique(), **models, "acts": acts}


def faces(data):
    """看照片、揭曉價格時的表情變化，和本人當下的回答。"""
    felt = findings.moods(data["explore_moods"])
    said = data["explore_homes"].sort_values("record_id").drop_duplicates(["user_id", "listing_id"], keep="last")
    out = {}
    for stage, answer in STAGES.items():
        both = said.merge(felt[felt["stage"] == stage], on=["user_id", "listing_id"])
        n = both["user_id"].nunique()
        out[stage] = {"n": n, "times": len(both)}
        if n < FEWEST:
            continue
        table = [[int(((both[answer] == a) & f).sum()) for f in (both["change"] <= -findings.MOVED, both["change"].abs() < findings.MOVED, both["change"] >= findings.MOVED)] for a in (2, 1, 0)]
        middle = [float(v.median()) if len(v := both.loc[both[answer] == a, "change"]) >= FEWEST else None for a in (0, 1, 2)]
        out[stage] |= {"dots": [[int(a), round(float(c), 1)] for a, c in zip(both[answer], both["change"])], "table": table, "middle": middle, "fit": summary([fits(x[answer], x["change"]) for _, x in both.groupby("user_id")], 50)}
    return out


def extra(homes, runs, rng):
    """加入表情後，排序有沒有更符合本人喜好；再把每個人的表情打亂重算，看是不是一樣好。

    只用 A、B 選出的房源。C 選出的本來就是依真正的表情挑的，留著會讓對照不公平。
    """
    own, base, mixed = [], [], []
    for who, part in homes[homes["arms"].str.contains("A|B")].groupby("user_id"):
        if runs["emotion"].get(who) != "used":
            continue
        run, moods = runs.loc[who], [x[1] for x in json.loads(runs.loc[who, "detail"])["moods"]]
        if (real := fits(part["liking"], part["final"])) is None:
            continue
        own.append(real)
        base.append(fits(part["liking"], part["base_z"]))
        mixed.append([fits(part["liking"], suggest.replay(run, part, rng.permutation(moods))["final"]) for _ in range(SHUFFLES)])
    out = {"n": len(own)}
    if len(own) < FEWEST:
        return out
    tries = np.mean(mixed, axis=0)
    return out | {"own": float(np.mean(own)), "base": float(np.mean(base)), "mixed": np.round(tries, 1).tolist(), "as_good": float((tries >= np.mean(own) - 1e-9).mean() * 100)}


def alike(tests):
    """B 和 C 選到的平均有幾間相同，以及三間全部相同的人數。這些人的差距一定是 0。"""
    sets = findings.compared(tests, ["B", "C"]).groupby(["user_id", "arm"])["listing_id"].agg(set).unstack()
    same = [len(b & c) for b, c in zip(sets["B"], sets["C"])] if len(sets) else []
    return {"same": float(np.mean(same)) if same else 0, "all_same": sum(x == PICKS for x in same)}


def steps(data):
    """每一步有幾人。人數本身不是結論，再少都列。"""
    now, tests = findings.progress({**data, "emotion_logs": data["explore_moods"]}), data["experiments"]
    felt = findings.moods(data["explore_moods"])
    return {"joined": len(now), "explored": int(now["explored"].sum()), "browsed": int((now["homes"] >= segments.FEWEST_HOMES).sum()), "rated": int(now["done"].sum()),
            "faces": int(felt.loc[felt["stage"] == "photo", "user_id"].nunique()), "three": findings.compared(tests)["user_id"].nunique()}


def build(data, seed=0):
    """畫面需要的全部數字。"""
    homes, runs = rated(data)
    tests = data["experiments"]
    first = findings.compared(tests, ["A", "B"])
    order = list(findings.by_position(first).items()) if first["user_id"].nunique() >= FEWEST else []
    return {"people": steps(data), "few": FEWEST, "goal": GOAL, "picks": PICKS, "moved": findings.MOVED, "shuffles": SHUFFLES,
            "effect": pairs(tests, "A", "B"), "order": order, "behaviour": behaviour(homes, runs), "faces": faces(data),
            "extra": pairs(tests, "B", "C"), "alike": alike(tests), "control": extra(homes, runs, np.random.default_rng(seed))}
