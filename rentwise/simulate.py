"""產生模擬的使用者行為，寫進 marketing.db。

    python -m rentwise.simulate                      2,000 人、90 天
    python -m rentwise.simulate --listings 路徑      房源資料在別的地方時

房源是真的，人和操作是亂數產生的。每一類人的偏好由下面的 PERSONAS 設定，所以分析結果只會反映這些設定，
不能當成真實租屋族的結論。表情和實驗不模擬，兩張表留給真人。
重跑只換掉模擬的部分，真人資料不動；亂數種子、結束日和房源都一樣，結果就一樣。
"""

import argparse
import json
from datetime import date, datetime, time, timedelta
from pathlib import Path

import numpy as np

from rentwise import marketing
from rentwise.marketing import KINDS, SIMULATED

PEOPLE, DAYS, SEED = 2000, 90, 2026
IDENTITIES = ["學生", "上班族", "家庭"]
NEEDS = {"電梯": "has_elevator", "陽台": "has_balcony", "可養寵物": "can_pet", "可開伙": "can_cook"}
# 占比、身分機率、房型比重（同 KINDS 順序）、預算中位數、預算離散、在意離捷運多近、在意坪數、在意 NEEDS 各項、每間看幾秒、每天造訪機率、平均用幾天
PERSONAS = {
    "小資學生": (.27, [.85, .15, 0], [.35, .40, .24, .01], 9500, .20, .5, .0, [.1, .1, .1, .2], 32, .20, 24),
    "通勤上班": (.25, [.05, .92, .03], [.05, .30, .60, .05], 16000, .20, 2.4, .1, [.5, .3, .1, .2], 40, .24, 22),
    "生活品質": (.16, [.02, .88, .10], [.0, .05, .60, .35], 24000, .20, .8, .8, [1.4, 1.5, .1, .5], 62, .22, 28),
    "養寵物": (.12, [.15, .70, .15], [.02, .18, .50, .30], 18000, .25, .5, .4, [.2, .7, 3.5, .4], 55, .24, 34),
    "高預算家庭": (.10, [.0, .35, .65], [.0, .0, .06, .94], 40000, .25, .7, 1.2, [1.5, .8, .3, 1.2], 70, .20, 32),
    "隨意看看": (.10, [.35, .50, .15], [.20, .25, .30, .25], 16000, .50, .6, .2, [.3, .3, .2, .2], 20, .10, 12),
}
HOURS = np.array([3, 1.5, .8, .4, .3, .4, 1, 2, 3, 4, 4.5, 5, 7, 5.5, 4.5, 4.5, 4.5, 5, 6, 7.5, 9, 10, 9.5, 6])
NO_BUDGET, LOST_VIEW, LEFT_OPEN = .08, .03, .01       # 沒填預算、沒記到離開時間、開著頁面去做別的事


def draw_person(rng, number, area):
    """一個人的偏好。同一類的人也各有差異，類別之間會重疊。"""
    names = list(PERSONAS)
    persona = names[rng.choice(len(names), p=[PERSONAS[n][0] for n in names])]
    _, identity, kinds, budget, spread, near, space, needs, dwell, visit, stay = PERSONAS[persona]
    kinds = np.array(kinds) + .02
    vary = lambda size=None: rng.lognormal(0, .35, size)
    return {"user_id": f"S{number:05d}", "persona": persona, "identity": IDENTITIES[rng.choice(3, p=identity)],
            "budget": int(round(np.clip(budget * rng.lognormal(0, spread), 5000, 120000), -2)),
            "districts": list(rng.choice(area.index, 3, replace=False, p=area.to_numpy())),
            "kinds": rng.dirichlet(kinds / kinds.sum() * 12), "near": near * vary(), "space": space * vary(), "needs": np.array(needs) * vary(4),
            "dwell": dwell * vary(), "visit": min(.9, visit * vary()), "stay": rng.exponential(stay), "saves": rng.normal(-2.3, .5)}


def liking(person, homes):
    """這個人對每一間的喜好分數，越高越可能點進去。"""
    gap = np.log(homes["rent"] / (.9 * person["budget"]))
    score = np.log(person["kinds"][homes["kind_no"]] + .01) - (gap / np.where(gap > 0, .16, .28)) ** 2 / 2
    score += 1.6 * np.isin(homes["district"], person["districts"]) - person["near"] * homes["walk"] + person["space"] * homes["size"]
    return score + homes["needs"] @ person["needs"]


def visit_days(rng, person, days, first_day):
    """哪幾天有來。第一天一定有，用一陣子就離開，週末比平日多三成。回傳 0 到 days-1。"""
    first = int(rng.integers(days))
    later = np.arange(first + 1, min(days, first + 1 + int(person["stay"])))
    return [first, *later[rng.random(len(later)) < person["visit"] * np.where((later + first_day.weekday()) % 7 >= 5, 1.3, 1)]]


def prepare(df):
    """把房源整理成計算用的陣列。沒寫的條件當作沒有，沒有步行距離的當作遠。"""
    return {"id": df["id"].to_numpy(), "rent": df["rent"].to_numpy(float), "district": df["district"].to_numpy(str),
            "kind_no": df["kind"].map(KINDS.index).to_numpy(), "walk": df["walk_m"].fillna(2500).clip(0, 2500).to_numpy() / 1000,
            "size": np.log(df["ping"].astype(float).clip(3, 60).fillna(10).to_numpy() / 10),
            "needs": (df[list(NEEDS.values())] == 1).to_numpy(float)}


def visit(rng, person, homes, picks, start):
    """一次造訪的操作。picks 是 [(第幾間, 和其他間相比有多喜歡)]。"""
    now, out, liked = start, [], []

    def log(action, i=None, seconds=None, detail=None, wait=3):
        nonlocal now
        now += timedelta(seconds=float(wait + rng.exponential(4)))
        out.append({"at": now.isoformat(timespec="seconds"), "action": action, "listing_id": None if i is None else int(homes["id"][i]),
                    "rent": None if i is None else int(homes["rent"][i]), "seconds": seconds, "detail": detail})

    chance = lambda base, love, pull=.9: rng.random() < 1 / (1 + np.exp(-(base + pull * love)))
    for _ in range(1 + rng.poisson(.6)):
        log("search", detail=json.dumps({"district": str(rng.choice(person["districts"])), "kind": KINDS[rng.choice(4, p=person["kinds"])],
                                         "max_rent": int(round(person["budget"] * rng.choice([.9, 1, 1, 1.1]), -2))}, ensure_ascii=False))
    for i, love in picks:
        log("click", i)
        stay = float(np.clip(person["dwell"] * np.exp(.3 * love) * rng.lognormal(0, .5), 2, 500))
        if chance(-2.6, love, .3):
            log("risk", i)
        if chance(-2.8, love, .5):
            log("cost", i)
        if chance(person["saves"], love):
            log("favorite", i)
            if rng.random() < .45:
                log("compare", i)
            if rng.random() < .22:
                log("open_591", i)
            if rng.random() < .06:
                log("unfavorite", i)
        if rng.random() < .12:
            liked.append({"at": now.isoformat(timespec="seconds"), "listing_id": int(homes["id"][i]), "liking": int(np.clip(round(3.2 + .8 * love + rng.normal(0, .8)), 1, 5))})
        if rng.random() < LEFT_OPEN:
            stay = float(rng.uniform(1200, 5400))
        if rng.random() >= LOST_VIEW:
            log("view", i, seconds=round(stay, 1), wait=stay)
    return out, liked, now


def generate(df, people=PEOPLE, days=DAYS, end=None, seed=SEED):
    """回傳 {表: [一筆筆]}。end 是最後一天，預設昨天。"""
    rng, end = np.random.default_rng(seed), end or date.today() - timedelta(days=1)
    first_day, limit = end - timedelta(days=days - 1), datetime.combine(end + timedelta(days=1), time())
    homes, area = prepare(df), df["district"].value_counts(normalize=True).sort_index()
    area = area[area >= .004] / area[area >= .004].sum()
    out = {"users": [], "sessions": [], "events": [], "feedback": []}
    for number in range(1, people + 1):
        person = draw_person(rng, number, area)
        starts = []
        for day in visit_days(rng, person, days, first_day):
            moment = datetime.combine(first_day + timedelta(days=int(day)), time(int(rng.choice(24, p=HOURS / HOURS.sum())), int(rng.integers(60)), int(rng.integers(60))))
            starts.append(moment)
        counts = [1 + rng.poisson(4.5) for _ in starts]
        score = liking(person, homes)
        order = np.argsort(-(score + rng.gumbel(size=len(score))))[:min(sum(counts), len(score))]     # 依喜好抽出不重複的房源
        love = (score[order] - score[order].mean()) / (score[order].std() + 1e-9)
        picks = list(zip(order[(shuffle := rng.permutation(len(order)))], love[shuffle]))
        at, joined, last = 0, None, datetime.min
        for start, count in zip(starts, counts):
            today = picks[at:at + count]
            if at and rng.random() < .35:
                today = [picks[rng.integers(at)], *today]        # 回頭再看之前看過的
            at += count
            start = max(start, last + timedelta(minutes=30))         # 前一次跨過午夜還沒結束
            events, liked, stop = visit(rng, person, homes, today, start)
            if stop >= limit:                                    # 最後一天太晚開始的，整段往前移
                back = stop - limit + timedelta(minutes=1)
                start, stop = start - back, stop - back
                for x in [*events, *liked]:
                    x["at"] = (datetime.fromisoformat(x["at"]) - back).isoformat(timespec="seconds")
            if start <= last:
                continue
            joined, last = joined or start, stop
            who = {"session_id": len(out["sessions"]) + 1, "user_id": person["user_id"]}
            out["sessions"].append({**who, "started_at": start.isoformat(timespec="seconds"), "ended_at": stop.isoformat(timespec="seconds")})
            out["events"] += [{**who, **x} for x in events]
            out["feedback"] += [{**who, **x} for x in liked]
        out["users"].append({"user_id": person["user_id"], "source": SIMULATED, "created_at": joined.isoformat(timespec="seconds"), "identity": person["identity"],
                             "budget": None if rng.random() < NO_BUDGET else person["budget"], "districts": json.dumps([str(d) for d in person["districts"]], ensure_ascii=False),
                             "max_walk_m": int(np.clip(round(1500 / (person["near"] + .5), -2), 300, 2500)),
                             "needs": json.dumps([n for n, w in zip(NEEDS, person["needs"]) if w > .9], ensure_ascii=False), "persona": person["persona"]})
    return out


def save(db, made):
    """換掉舊的模擬資料。編號接在真人的後面，不會撞到。"""
    db.execute("DELETE FROM users WHERE source = ?", (SIMULATED,))
    shift = db.execute("SELECT COALESCE(MAX(session_id), 0) FROM sessions").fetchone()[0]
    for table, rows in made.items():
        marketing.add(db, table, [{**x, "session_id": x["session_id"] + shift} for x in rows] if table != "users" else rows)


def main():
    ask = argparse.ArgumentParser(description="產生模擬的使用者行為")
    ask.add_argument("--listings", type=Path, help="房源資料 app.db 的位置")
    ask.add_argument("--people", type=int, default=PEOPLE)
    ask.add_argument("--days", type=int, default=DAYS)
    ask.add_argument("--end", type=date.fromisoformat, help="最後一天，例如 2026-12-26；預設昨天")
    ask.add_argument("--seed", type=int, default=SEED)
    a = ask.parse_args()
    made = generate(marketing.homes(a.listings), a.people, a.days, a.end, a.seed)
    with marketing.connect() as db:
        save(db, made)
    print("模擬資料：" + "、".join(f"{t} {len(rows):,} 筆" for t, rows in made.items()))


if __name__ == "__main__":
    main()
