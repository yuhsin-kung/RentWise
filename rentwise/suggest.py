"""三種推薦方式，各挑三間。給推薦實驗用，和網站上的「個人推薦」分開。

三種都先用同樣的條件篩選，所以差別只在怎麼排：
A 只看條件：符合條件的隨機挑。
B 加上偏好和行為：看過、收藏、給高分的房源算出他的口味，再和所屬那一群的平均混在一起，挑最接近的。
C 再加上表情：B 的分數，加上「哪種房間讓他比平常開心」。沒開攝影機的人沒有這一種。

選好的時候就把每一項的分數記下來（choose），評分之後不重算，免得用到評分當時還沒有的資料。
"""

import json
import random

import numpy as np
import pandas as pd

from rentwise import findings, marketing, paths, segments, store, study
from rentwise.findings import PICKS

VERSION = "2026-12-28"  # 推薦規則的版本，改了下面的份量或算法就要換
FAR = .5                # 開價和預估差超過五成，多半是資料有問題
PHOTOS = 4              # 至少幾張照片
ROOM = 12               # 符合條件的不到這麼多間就放寬，不然三種方式會選到一樣的
LONG = 30               # 看超過幾秒算有興趣
LIKED = {1: 0, 2: 0, 3: .5, 4: 2, 5: 3}
GROUP = 3               # 同一群的平均，相當於自己看過幾間的份量
MOODS = 3               # 至少幾間讀到表情，才算得出 C
FLAT = 3                # 各間表情差不到幾個百分點，就當作沒有差別
MOOD_SHARE = .5         # 表情的份量，B 的分數是 1
WEIGHT = {"rent": 1, "ping": .7, "walk_m": .7, "elevator": .5, "balcony": .5, "pet": .5, **{k: .7 for k in marketing.KINDS}}
BRIGHT, RENEWED = r"(?<!無)(?<!沒)(?<!沒有)採光(?!不|差|較差|普通)", r"(?:全新|重新|新)裝潢"


def fit(df, seen):
    """可以拿來做實驗的房源：有預估、不是社會住宅、照片夠、沒看過、同棟同價只留一間。"""
    gap = df["rent"] / df["predicted_rent"] - 1
    df = df[df["predicted_rent"].notna() & df["social_housing"].isna() & (gap.abs() <= FAR) & ~df["id"].isin(seen) & (df["images"].fillna("").str.count(r"https://(?:img|images\.unsplash)") >= (3 if paths.DEMO else PHOTOS))]
    return df.drop_duplicates("images").drop_duplicates(["lat", "lng", "kind", "rent"])


def levels(df, likes):
    """偏好由嚴到寬的四層條件。"""
    everything = pd.Series(True, df.index)
    price = df["rent"] <= likes["budget"] if likes["budget"] else everything
    if likes.get("kinds"):
        price = price & df["kind"].isin(likes["kinds"])
    area = df["district"].isin(likes["districts"]) if likes["districts"] else everything
    rest = df["walk_m"] <= likes["max_walk_m"] if likes["max_walk_m"] else everything
    for name in likes["needs"]:
        rest = rest & (df[study.NEEDS[name]] == 1)
    return [price & area & rest, price & area, price, everything]


def looks(df):
    """採光和新裝潢看刊登有沒有寫，陽台和電梯看設備。"""
    text = df["title"].fillna("") + " " + (df["description"].fillna("") if "description" in df else "")
    return pd.DataFrame({"採光好": text.str.contains(BRIGHT), "新裝潢": text.str.contains(RENEWED), "陽台": df["has_balcony"] == 1, "電梯": df["has_elevator"] == 1}, df.index).astype(float)


def detail(f, **more):
    """評分時一起存的房源狀況，之後改價或下架，分析也不會變。"""
    rent, fair = f["rent"], f["predicted_rent"]
    have = looks(pd.DataFrame([f])).iloc[0]
    return {"rent": int(rent), "gap": round(float(rent / fair - 1) * 100, 1), "band": "high" if rent > f["rent_high"] else "low" if rent < f["rent_low"] else "near", "looks": [k for k in findings.LOOKS if have[k]], **more}


def traits(df):
    ping, walk = df["ping"].astype(float), df["walk_m"].astype(float)
    out = pd.DataFrame({"rent": np.log(df["rent"].astype(float)), "ping": np.log1p(ping.fillna(ping.median())), "walk_m": walk.fillna(2000).clip(upper=2000),
                        "elevator": df["has_elevator"] == 1, "balcony": df["has_balcony"] == 1, "pet": df["can_pet"] == 1}, df.index)
    for kind in marketing.KINDS:
        out[kind] = df["kind"] == kind
    return out.astype(float)


# ---------- 這個人的口味 ----------

def interest(mine):
    """{房源編號: 份量}。點開 1、看得久 1、收藏 2、比較 1，再加上自己給的評分和租屋偏好探索的選擇；評不喜歡、不考慮的不算。"""
    events, points = mine["events"], {}
    add = lambda ids, value: points.update({int(n): points.get(int(n), 0) + value for n in ids})
    did = lambda action: events.loc[events["action"] == action, "listing_id"].dropna().unique()
    add(did("click"), 1)
    long = events[events["action"] == "view"].groupby("listing_id")["seconds"].max()
    add(long.index[long >= LONG], 1)
    kept = events[events["action"].isin(["favorite", "unfavorite"])].sort_values("event_id").drop_duplicates("listing_id", keep="last")
    add(kept.loc[kept["action"] == "favorite", "listing_id"], 2)
    add(did("compare"), 1)
    tests = mine["experiments"]
    said = pd.concat([mine["feedback"][["listing_id", "liking"]], tests.loc[(tests["experiment"] == "price") & (tests["arm"] == findings.STAGES[-1]), ["listing_id", "liking"]]]).drop_duplicates("listing_id", keep="last")
    for number, liking in zip(said["listing_id"], said["liking"]):
        points[int(number)] = 0 if LIKED[int(liking)] == 0 else points.get(int(number), 0) + LIKED[int(liking)]
    if len(mine.get("explore_homes", [])) or len(mine.get("explore_duels", [])):        # 租屋偏好探索裡自己選的
        from rentwise import explore
        for number, value in explore.suggestions(mine["explore_homes"], mine["explore_duels"]).items():
            points[number] = points.get(number, 0) + value if value else 0
    return {k: v for k, v in points.items() if v > 0}


ACTS = {"瀏覽": ["click", "view"], "收藏": ["favorite", "unfavorite"], "比較": ["compare"], "本人作答": []}       # 每種行為算哪些紀錄；作答是評分和偏好探索裡的選擇


def by_act(mine):
    """每種行為單獨看時的份量。只用來分析哪種行為有幫助，不影響推薦。沒有做過的不列。"""
    none = {k: v.iloc[:0] for k, v in mine.items()}
    out = {name: interest({**none, "events": mine["events"][mine["events"]["action"].isin(actions)]} if actions else {**mine, "events": none["events"]}) for name, actions in ACTS.items()}
    return {name: points for name, points in out.items() if points}


def nearest_group(mine, homes):
    """這個人最像模擬資料裡的哪一群，回傳那一群的平均。真人太少，自己分不出穩定的群。看過的房源太少、還沒分過群都是 None。"""
    me = segments.features(mine["users"], mine["events"], homes)
    if me.empty:
        return None
    with marketing.connect() as db:
        users, events, groups = (marketing.read(db, t, marketing.SIMULATED) for t in ("users", "events", "customer_clusters"))
    if groups.empty:
        return None
    everyone = segments.features(users, events, homes)
    ready = lambda t: t.assign(**{c: np.log1p(t[c]) for c in segments.SKEWED})
    middle, spread = ready(everyone).mean(), ready(everyone).std().replace(0, 1)
    place = groups.set_index("user_id")["cluster"].reindex(everyone.index)
    centers = ((ready(everyone) - middle) / spread).groupby(place).mean()
    point = ((ready(me.astype(float)) - middle) / spread).iloc[0].fillna(0)        # 沒記到停留時間的當作和大家一樣
    return everyone.groupby(place).mean().loc[((centers - point) ** 2).sum(axis=1).idxmin()]


def profile(points, about, group):
    """口味：看過的房源依份量平均，再混進同一群的平均。都沒有是 None。"""
    known = about.index.intersection(list(points))
    weight = pd.Series(points).reindex(known).astype(float)
    own = about.loc[known].mul(weight, axis=0).sum() / weight.sum() if len(known) else None
    if group is None:
        return own
    alike = pd.Series({"rent": np.log(group["rent"]), "ping": np.log1p(group["ping"]), "walk_m": min(group["walk_m"], 2000), **{k: group[k] for k in ("elevator", "balcony", "pet")}})
    if own is None:
        return alike.reindex(about.columns)
    mixed = (own * weight.sum() + alike * GROUP) / (weight.sum() + GROUP)
    return mixed.fillna(own)[about.columns]               # 群的平均沒有房型，用自己的


def liking(about, taste):
    """越接近口味分數越高。"""
    if taste is None:
        return pd.Series(0.0, about.index)
    far = (about - taste) / about.std().replace(0, 1).fillna(1) * pd.Series(WEIGHT)
    return -np.sqrt((far.fillna(0) ** 2).sum(axis=1))


def cheer(about, seen, changes):
    """哪種房間讓他比較開心：表情比自己的平均好的房間有什麼特色，就往那邊加分。"""
    changes = pd.Series(changes, dtype=float)
    changes = changes[changes.index.isin(seen.index)]
    lift = changes - changes.mean()
    if len(changes) < MOODS or lift.abs().max() < FLAT:
        return pd.Series(0.0, about.index)
    spread = about.std().replace(0, 1).fillna(1)
    way = ((seen.loc[lift.index] - about.mean()) / spread).mul(lift, axis=0).sum() / lift.abs().sum()
    return ((about - about.mean()) / spread) @ way


# ---------- 挑房源 ----------

def best(scores, df):
    """分數最高的三間，同一棟只留一間。"""
    order = df.loc[scores.sort_values(ascending=False, kind="stable").index]
    return [int(x) for x in order.drop_duplicates(["lat", "lng"])["id"].head(PICKS)]


def even(scores):
    return (scores - scores.mean()) / (scores.std() or 1)


def rooms(df):
    """表情模型看的房間特色。"""
    return looks(df).assign(ping=traits(df)["ping"])


def number(value):
    """存進資料庫的數字，沒有的是空的。"""
    return None if value is None or pd.isna(value) else float(value)


def choose(df, likes, mine, seen, group=None, rng=random):
    """(三種推薦, 計算紀錄)。三種推薦是 {"A": 三間編號, "B": …, "C": …}；df 是全部房源，seen 是已經知道租金的。
    計算紀錄的 run 是這一次的狀況，scores 是被選到的房源在每一項的分數。"""
    pool = fit(df, seen)
    level, pool = next(((i, part) for i, keep in enumerate(levels(pool, likes), 1) if len(part := pool[keep]) >= ROOM), (4, pool))
    seed = rng.randrange(2 ** 32)
    pool = pool.sample(frac=1, random_state=seed)                          # 同分時不要永遠是編號小的
    about, everything, points = traits(pool), df.set_index("id"), interest(mine)
    known = traits(everything)
    tastes = {"behaviour": profile(points, known, None), "cluster": profile({}, known, group), "base": profile(points, known, group)}
    parts = {name: liking(about, taste) for name, taste in tastes.items()}
    base = parts["base"]
    out = {"A": best(pd.Series(0.0, pool.index), pool), "B": best(base, pool)}
    logs = mine["explore_moods"] if len(mine.get("explore_moods", [])) else mine["emotion_logs"]        # 新舊實驗不混著算，有新的就用新的
    felt = findings.moods(logs)
    felt = felt[felt["stage"] == "photo"].set_index("listing_id")["change"]
    felt = felt[felt.index.isin(everything.index)].astype(float)
    room, emotion, moods, spread = rooms(pool), "few" if len(logs) else "none", [], None
    if len(felt) >= MOODS:
        watched = rooms(everything.loc[felt.index])
        parts["expression"] = cheer(room, watched, felt)
        parts["final"] = even(base) + MOOD_SHARE * even(parts["expression"])
        out["C"] = best(parts["final"], pool)
        emotion = "flat" if (felt - felt.mean()).abs().max() < FLAT else "used"
        scale = room.std().replace(0, 1).fillna(1)
        moods = [[int(n), change, list(z)] for n, change, z in zip(felt.index, felt, ((watched - room.mean()) / scale).to_numpy().tolist())]
        spread = ((room - room.mean()) / scale).cov().fillna(0).to_numpy().tolist()
    missing = {name for name, taste in tastes.items() if taste is None}
    ids, scale, sd = pool["id"].astype(int), room.std().replace(0, 1).fillna(1), {k: number(v.std() or 1) for k, v in parts.items()}
    chosen = pool.index[ids.isin([n for part in out.values() for n in part])]
    place = pd.Series(range(1, len(pool) + 1), pool.index)
    scores = [{"listing_id": int(ids[i]), "arms": "".join(k for k in out if ids[i] in out[k]), "rank_a": int(place[i]),
               **{k: number(parts[k][i]) if k in parts and k not in missing else None for k in ("behaviour", "cluster", "base", "expression", "final")},
               **{f"{k}_z": number(even(parts[k])[i]) if k in parts and k not in missing else None for k in ("behaviour", "cluster", "base", "expression")},
               "room": json.dumps(((room.loc[i] - room.mean()) / scale).tolist())} for i in chosen]
    acts = {name: even(liking(about, taste)) for name, part in by_act(mine).items() if (taste := profile(part, known, None)) is not None}
    detail = {"acts": {name: {str(ids[i]): number(z[i]) for i in chosen} for name, z in acts.items()}, "rules": {"weight": WEIGHT, "liked": LIKED, "long": LONG, "group": GROUP, "moods": MOODS, "flat": FLAT, "mood_share": MOOD_SHARE, "picks": PICKS, "room": ROOM}, "wishes": {k: likes.get(k) for k in ("budget", "kinds", "districts", "max_walk_m", "needs")},
              "points": points, "group": None if group is None else {k: number(v) for k, v in group.items()}, "sd": sd, "mean": {k: number(v.mean()) for k, v in parts.items()},
              "room": list(room.columns), "room_cov": spread, "moods": moods}
    run = {"version": VERSION, "seed": seed, "level": level, "pool": len(pool), "cluster": None if group is None or group.name is None else int(group.name), "emotion": emotion, "detail": json.dumps(detail, ensure_ascii=False)}
    return out, {"run": run, "scores": scores}


def pick(*args, **more):
    """只要三種推薦，不要計算紀錄。"""
    return choose(*args, **more)[0]


def replay(run, scores, changes=None):
    """用存好的數字重算表情分數和 C，不需要房源資料或影像。
    changes 是看照片時每一間的表情變化，照 detail 裡 moods 的順序；不給就用本人的，打亂後再給就是對照實驗。沒有表情分數的回傳 None。"""
    kept = json.loads(run["detail"])
    if run["emotion"] not in ("used", "flat"):
        return None
    given = np.array([x[1] for x in kept["moods"]] if changes is None else changes, dtype=float)
    lift, seen, room = given - given.mean(), np.array([x[2] for x in kept["moods"]]), np.array([json.loads(x) for x in scores["room"]])
    way = lift @ seen / np.abs(lift).sum() if np.abs(lift).max() >= kept["rules"]["flat"] else np.zeros(room.shape[1])
    spread = float(np.sqrt(max(way @ np.array(kept["room_cov"]) @ way, 0))) or 1
    raw = room @ way
    return pd.DataFrame({"expression": raw, "expression_z": raw / spread, "final": scores["base_z"].fillna(0).to_numpy(dtype=float) + kept["rules"]["mood_share"] * raw / spread}, scores["listing_id"].to_numpy())


def shuffled(arms, rng=random):
    """要看的順序：重複的只看一次，打散。"""
    homes = list(dict.fromkeys(n for part in arms.values() for n in part))
    rng.shuffle(homes)
    return homes
