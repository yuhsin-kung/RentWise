"""推薦研究的模擬演練：正式資料還沒進來前，先確認分析方法分得出「表情有幫助」和「表情沒有幫助」。

瀏覽紀錄來自模擬使用者，推薦由正式的 suggest.choose 從真實房源挑選，評分和表情由程式依設定產生。
設定寫死了誰該贏，所以這裡的數字只能檢查方法，不能當作推薦成效。結果存在 data/rehearsal.json，不寫進資料庫。

    uv run python -m rentwise.rehearsal
"""

import json
import random

import numpy as np
import pandas as pd

from rentwise import effects, findings, marketing, paths, segments, store, suggest
from rentwise.marketing import SIMULATED

WORLDS = {"linked": "表情反映喜好", "noise": "表情與喜好無關"}
PEOPLE, SEEN, CAMERA = 160, 6, .75      # 演練幾人、每人看幾間照片、幾成有表情資料
DRAWS = 1000                            # 從演練的人裡重抽幾次
OWN, HIDDEN, LUCK = .5, .7, .75         # 評分裡：行為看得出來的喜好、只有本人知道的喜好、當下的隨機
FACE, NOISE = 9, 8                      # 表情反映喜好時每一個標準差變幾個百分點、表情本身的隨機起伏


def levels(values, cuts):
    return np.digitize(values, cuts)


def person(who, df, about, room, events, user, group, rng, world):
    """一位演練者的全部紀錄。兩種設定用同一顆亂數，只差表情有沒有跟著喜好。"""
    mine = events[events["user_id"] == who]
    taste = suggest.profile(suggest.interest({"events": mine, "experiments": pd.DataFrame(columns=["experiment", "arm", "listing_id", "liking"]), "feedback": pd.DataFrame(columns=["listing_id", "liking"])}), about, None)
    secret = rng.normal(size=room.shape[1])
    want = OWN * suggest.even(suggest.liking(about, taste)) + HIDDEN * suggest.even(((room - room.mean()) / room.std().replace(0, 1)) @ secret)      # 這個人真正的喜好
    look = [int(x) for x in rng.choice(df.index, SEEN, replace=False)]
    feel = want.loc[look].to_numpy() + rng.normal(0, .5, SEEN)
    noise, camera, seed = rng.normal(0, NOISE, (2, SEEN)), rng.random() < CAMERA, int(rng.integers(2 ** 31))
    luck = pd.Series(rng.normal(0, LUCK, len(df)), df.index)
    change = noise + FACE * feel * (world == "linked")
    same = {"user_id": who, "run_id": 1}
    mood = lambda i, n, stage, happy: {**same, "log_id": i, "listing_id": n, "stage": stage, "happy": happy}
    logs = [mood(0, None, "usual", .3)] + [mood(1 + k * SEEN + i, n, stage, .3 + change[k, i] / 100) for k, stage in enumerate(("photo", "reveal")) for i, n in enumerate(look)] if camera else []
    said = [{**same, "record_id": i, "listing_id": n, "liked": int(levels(feel[i], (-.5, .5))), "want": int(levels(feel[i] + rng.normal(0, .5), (-.5, .5)))} for i, n in enumerate(look)]
    logs = pd.DataFrame(logs, columns=["user_id", "run_id", "log_id", "listing_id", "stage", "happy"])
    tables = {"events": mine, "feedback": pd.DataFrame(columns=["listing_id", "liking"]), "experiments": pd.DataFrame(columns=["experiment", "arm", "listing_id", "liking"]), "emotion_logs": logs, "explore_moods": logs}
    likes = {"budget": user["budget"], "districts": [], "max_walk_m": None, "needs": []}
    arms, record = suggest.choose(df.reset_index(drop=True), likes, tables, set(look) | set(mine["listing_id"].dropna().astype(int)), group, rng=random.Random(seed))
    homes, tests = suggest.shuffled(arms, random.Random(seed)), []
    for at, n in enumerate(homes, 1):
        liking = int(1 + levels(want[n] + luck[n], (-1.2, -.4, .4, 1.2)))
        tests += [{"user_id": who, "experiment": "recommend", "arm": k, "position": at, "listing_id": n, "liking": liking, "would_save": int(liking >= 4), "detail": json.dumps({"of": len(homes)})} for k in arms if n in arms[k]]
    return {"explore_moods": logs, "explore_homes": pd.DataFrame(said), "experiments": pd.DataFrame(tests), "recommend_runs": pd.DataFrame([{**record["run"], "user_id": who}]), "recommend_scores": pd.DataFrame([{**x, "user_id": who} for x in record["scores"]])}


def study(people, world, sources):
    """這些人在某一種設定下的全部資料，格式和資料庫讀出來的一樣。"""
    df, about, room, events, users, groups = sources
    parts = [person(who, df, about, room, events, users.loc[who], groups.get(who), np.random.default_rng([7, i]), world) for i, who in enumerate(people)]
    out = {t: pd.concat([x[t] for x in parts], ignore_index=True) for t in parts[0]}
    number = {who: i for i, who in enumerate(people)}
    for t in ("recommend_runs", "recommend_scores"):
        out[t]["run_id"] = out[t]["user_id"].map(number)
    out["experiments"]["record_id"] = range(len(out["experiments"]))
    out["explore_runs"] = pd.DataFrame({"user_id": list(people), "finished_at": "2026-12-01"})
    return out | {"users": users.loc[list(people)].reset_index(), "events": events[events["user_id"].isin(people)]}


def only(data, people):
    return {t: x[x["user_id"].isin(people)] for t, x in data.items()}


def sources(path, users, events, clusters):
    df = store.ready(path)
    seen = set(events["listing_id"].dropna().astype(int))
    good = suggest.fit(df, set())
    df = df[df["id"].isin(set(good["id"]) | seen) & df["predicted_rent"].notna()].set_index("id", drop=False).rename_axis(None)
    homes = marketing.homes(path)
    traits = segments.features(users, events, homes)
    place = clusters.set_index("user_id")["cluster"].reindex(traits.index)
    middle = traits.groupby(place).mean()
    groups = {who: middle.loc[k] for who, k in place.dropna().items()}
    return (df, suggest.traits(df), suggest.rooms(df), events, users.set_index("user_id"), groups), list(traits.index)


def chances(data, rng):
    """每次抽 GOAL 位，C 比 B 的平均差距會落在哪裡、幾次會得到「評分較高」。"""
    scores = findings.arm_scores(findings.compared(data["experiments"], ["B", "C"]))
    gap = (scores["C"] - scores["B"]).to_numpy()
    tries = [effects.summary(rng.choice(gap, effects.GOAL, replace=False)) for _ in range(DRAWS)]
    return {"gaps": [round(x["mean"], 3) for x in tries], **{k: sum(x["state"] == k for x in tries) / DRAWS * 100 for k in ("up", "flat", "down")}}


def make(path=None, count=PEOPLE):
    path = path or paths.APP_DB
    with marketing.connect() as db:
        users, events, clusters = (marketing.read(db, t, SIMULATED) for t in ("users", "events", "customer_clusters"))
    ready, able = sources(path, users, events, clusters)
    people = [str(x) for x in np.random.default_rng(7).choice(able, min(count, len(able)), replace=False)]
    out = {"people": len(people), "draws": DRAWS, "worlds": {}}
    for world, name in WORLDS.items():
        data = study(people, world, ready)
        out["worlds"][world] = {"name": name, **effects.build(only(data, people[:effects.GOAL])), "chance": chances(data, np.random.default_rng(1))}
    return out


def main():
    out = make()
    paths.REHEARSAL_FILE.write_text(json.dumps(out, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    for x in out["worlds"].values():
        print(f"{x['name']}：每次抽 {effects.GOAL} 位，{x['chance']['up']:.0f}% 會得到「加入表情後評分較高」。")


if __name__ == "__main__":
    main()
