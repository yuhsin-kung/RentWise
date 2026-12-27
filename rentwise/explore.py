"""租屋偏好探索「你有多懂租？」：出題、記答案、寫報告。只算，不管畫面，也不碰攝影機和資料庫。

先猜六間房的租金，再做六題二選一。前五題兩間都在預算內，看的是取捨；會超出預算的只在第六題出現，另外算，不混在一起。
二選一只比刊登一定會寫的：租金、捷運距離、坪數、電梯。陽台沒寫不代表沒有，所以不拿來比。
"""

import random
import time

import numpy as np
import pandas as pd

from rentwise import relax, store, suggest, ui
from rentwise.walk import SPEED

HOMES, EACH = 6, 2                          # 看幾間，每一種價位幾間
RANGE = {"雅房": (2000, 25_000), "分租套房": (3000, 30_000), "獨立套房": (3000, 45_000), "整層住家": (5000, 80_000)}       # 拉桿範圍只看房型，不洩漏答案
USUAL = {"雅房": 9000, "分租套房": 12_000, "獨立套房": 15_000, "整層住家": 32_000}
STEP = 500
NAMES = {"rent": "租金便宜", "walk": "離捷運近", "ping": "空間大", "lift": "有電梯", "balc": "有陽台"}
CHOSE = {"rent": "比較便宜的", "walk": "離捷運比較近的", "ping": "比較大的", "lift": "有電梯的"}
LABEL = {"rent": "每月租金", "walk": "走到捷運", "ping": "坪數", "lift": "電梯"}
TYPES = [("rent", "walk"), ("ping", "walk"), ("rent", "lift"), ("ping", "lift"), ("rent", "ping")]
FEELS = ["比想像中便宜", "比想像中貴", "覺得很意外", "正在思考", "沒有特別的感覺", "其他"]
FITS = ["非常符合", "大致符合", "普通", "不太符合", "完全不符合"]          # 存成 5 到 1
CLOSE = .05                                 # 猜的和開價差這麼多以內算準
LEAST = {"rent": .12, "ping": .25, "walk": 5, "lift": 1}          # 比較的那兩項要差多少，差太少看不出取捨
MOST = {"rent": .4, "ping": .8, "walk": 14, "lift": 1}
SAME = {"rent": .06, "ping": .12, "walk": 2, "lift": 0}           # 其他項目最多差多少
OVER = 1.25                                 # 超出預算的那一題，最多超出多少
HIGH_UP = 3                                 # 比電梯時兩間都要在這一樓以上，不然有沒有電梯沒差別
TRIED = 700                                 # 一次最多拿幾間來配對
ENOUGH = 2                                  # 至少問過幾題而且每次都選同一邊，才提醒可能是傾向


# ---------- 出題 ----------

def ready(df):
    """可以拿來出題的房源。照片夠、有預估、位置沒問題、同棟同價只留一間。"""
    df = suggest.fit(df, set())
    df = df[df["walk_m"].notna() & df["ping"].notna() & df["kind"].isin(RANGE)]
    return df.assign(walk=(df["walk_m"] / SPEED).round().clip(lower=1).astype(int), lift=(df["has_elevator"] == 1).astype(int), balc=(df["has_balcony"] == 1).astype(int),
                     plain=df["floor_no"].fillna(0).ge(1) & (df["is_rooftop_addition"] != 1) & (df["is_basement"] != 1))


def levels(pool, needs, low, high):
    """範圍不夠就慢慢放寬：選的地區、相鄰的地區、全雙北。low 和 high 是預算的幾倍。"""
    base = pool[(pool["kind"] == needs["kind"]) & pool["rent"].between(needs["budget"] * low, needs["budget"] * high)]
    chosen = needs["districts"]
    if chosen:
        near = {*chosen, *(b for a in chosen for b in relax.areas()[a][1])}
        yield base[base["district"].isin(chosen)]
        yield base[base["district"].isin(near)]
    yield base


def band(f):
    return "high" if f["rent"] > f["rent_high"] else "low" if f["rent"] < f["rent_low"] else "near"


def six(pool, needs, used, rng):
    """比行情高、差不多、比行情低各兩間，順序打散。預算附近不夠就不管預算。"""
    wide = [*levels(pool, needs, .55, 1.45), pool[pool["kind"] == needs["kind"]]]
    bands = {"high": lambda d: d["rent"] > d["rent_high"], "near": lambda d: (d["rent"] / d["predicted_rent"] - 1).abs() <= .06, "low": lambda d: d["rent"] < d["rent_low"]}
    out = []
    for name in bands:
        mine = []
        for part in wide:
            ids = [int(x) for x in part.loc[bands[name](part), "id"] if x not in used]
            mine += rng.sample(ids, min(EACH - len(mine), len(ids)))
            used.update(mine)
            if len(mine) == EACH:
                break
        out += mine
    rng.shuffle(out)
    return out


def another(pool, needs, used, old, rng):
    """照片看不出房間時，換一間價位同類的。沒有可換的是 None。"""
    f = pool[pool["id"] == old]
    want = band(f.iloc[0]) if len(f) else "near"
    for part in [*levels(pool, needs, .55, 1.45), pool[pool["kind"] == needs["kind"]]]:
        same = part["rent"] > part["rent_high"] if want == "high" else part["rent"] < part["rent_low"] if want == "low" else part["rent"].between(part["rent_low"], part["rent_high"])
        if ids := [int(x) for x in part.loc[same, "id"] if x not in used]:
            return rng.choice(ids)
    return None


def pair(pool, needs, used, kind, rng, more=None, over=False):
    """配一題：x 的 a 比較好、y 的 b 比較好，其他差不多。more 這一項要差更多；over 是比較貴的那間超出預算。沒有就是 None。"""
    a, b = kind
    budget = needs["budget"]
    for part in levels(pool, needs, .5, OVER if over else 1):
        c = part[part["plain"] & ~part["id"].isin(used) & (part["walk"] <= 30)]
        c = c.sample(min(TRIED, len(c)), random_state=rng.randrange(2 ** 32))
        if len(c) < 2:
            continue
        rent, ping, walk, lift, floor, balc = (c[x].to_numpy(float) for x in ("rent", "ping", "walk", "lift", "floor_no", "balc"))
        gap = {"rent": rent[None] / rent[:, None] - 1, "ping": ping[:, None] / ping[None] - 1, "walk": walk[None] - walk[:, None], "lift": lift[:, None] - lift[None]}         # 列是 x、欄是 y；x 在這一項好多少
        ga, gb = gap[a], gap[b].T
        ok = (ga >= LEAST[a]) & (ga <= MOST[a]) & (gb >= LEAST[b]) & (gb <= MOST[b]) & (balc[:, None] == balc[None])
        far = np.abs(floor[:, None] - floor[None])
        off = far / 4
        if "lift" in kind:
            ok &= (floor[:, None] >= HIGH_UP) & (floor[None] >= HIGH_UP) & (far <= 1)
        else:
            ok &= (far <= 2) | (lift[:, None] == 1)
        if over:
            ok &= (rent[:, None] <= budget) & (rent[None] > budget)
        for k, most in SAME.items():
            if k not in kind:
                g = np.abs(gap[k])
                ok &= g <= most
                off = off + (g / most if most else 0)
        place = c["district"].to_numpy()
        off = off + (place[:, None] != place[None])
        if more:
            off = off - 4 * (ga / MOST[a] if more == a else gb / MOST[b])
        if ok.any():
            x, y = np.unravel_index(np.argmin(np.where(ok, off, np.inf)), ok.shape)
            homes, wins = [int(c["id"].iloc[x]), int(c["id"].iloc[y])], [a, b]
            if rng.random() < .5:
                homes, wins = homes[::-1], wins[::-1]
            used.update(homes)
            return {"type": [a, b], "homes": homes, "wins": wins, "over": over, "again": False}
    return None


def sixth(pool, needs, used, picks, rng):
    """最後一題看前面怎麼答。

    多付租金換過別的：問超出預算還願不願意。說重要卻沒選的：同樣的取捨再問一次，而且那一項差更多。都沒有就再確認最後一次的選擇。
    """
    done = [p for p in picks if p["win"]]
    paid = [p for p in done if p["lose"] == "rent"]
    odd = [p for p in done if p["lose"] in needs["says"]]
    if paid and (not odd or odd[-1]["lose"] == "rent"):
        p = next((p for p in reversed(paid) if p["win"] in needs["says"]), paid[-1])
        if found := pair(pool, needs, used, ("rent", p["win"]), rng, over=True):
            return found
    if last := (odd or done)[-1:]:
        found = pair(pool, needs, used, tuple(last[0]["type"]), rng, more=last[0]["lose"]) or pair(pool, needs, used, tuple(last[0]["type"]), rng)
        return found and {**found, "again": True}
    return pair(pool, needs, used, rng.choice(TYPES), rng)


# ---------- 進度 ----------

def new():
    return {"stage": "start", "turn": 0, "needs": {"kind": "獨立套房", "budget": USUAL["獨立套房"], "districts": [], "says": []}, "join": False, "homes": [], "answers": [], "pairs": [], "picks": [],
            "recall": [], "felt": [], "used": set(), "at": 0, "swaps": 0, "seconds": {}, "since": None}


PARTS = {"needs": "基本需求", "consent": "研究說明", "usual": "平常表情", "look": "猜租金", "guess": "猜租金", "reveal": "猜租金", "duel": "二選一", "recall": "回顧"}


def move(S, stage, now=None):
    """換到下一個畫面，順便記這一段花了幾秒。"""
    now = time.monotonic() if now is None else now
    if S["since"] is not None and (part := PARTS.get(S["stage"])):
        S["seconds"][part] = round(S["seconds"].get(part, 0) + now - S["since"], 1)
    S.update(stage=stage, turn=S["turn"] + 1, since=now)


def clean(sent):
    """瀏覽器傳來的需求。不對的回傳 None。"""
    kind, says, districts, budget = (sent.get(k) for k in ("kind", "says", "districts", "budget"))
    if kind not in RANGE or not isinstance(says, list) or not isinstance(districts, list) or type(budget) not in (int, float) or not RANGE[kind][0] <= budget <= RANGE[kind][1]:
        return None
    says, districts = [x for x in NAMES if x in says], [x for x in relax.areas() if x in districts]
    return {"kind": kind, "budget": int(budget), "districts": districts, "says": says} if len(says) == 2 else None


def begin(S, pool, seen, rng=random):
    """出好六間和前五題。seen 是已經知道租金的房源。"""
    S["used"] = set(seen)
    S["homes"] = six(pool, S["needs"], S["used"], rng)
    order = rng.sample(TYPES, len(TYPES))
    S["pairs"] = [x for t in order if (x := pair(pool, S["needs"], S["used"], t, rng))]
    for t in [p["type"] for p in S["pairs"]]:           # 有一種湊不出來，就用別種補滿五題
        if len(S["pairs"]) < len(TYPES) and (x := pair(pool, S["needs"], S["used"], tuple(t), rng)):
            S["pairs"].append(x)
    S["at"] = 0


def ask(S, pool, rng=random):
    """二選一的下一題；前五題答完才出最後一題。沒有題目了是 None。"""
    if S["at"] == len(S["pairs"]) and not S.get("last"):
        S["last"] = True
        if found := sixth(pool, S["needs"], S["used"], S["picks"], rng):
            S["pairs"].append(found)
    return S["pairs"][S["at"]] if S["at"] < len(S["pairs"]) else None


def choose(S, side):
    """選第幾間；None 是兩間都不喜歡。回傳這一題的紀錄。"""
    p = S["pairs"][S["at"]]
    win = None if side is None else p["wins"][side]
    picked = {"type": p["type"], "win": win, "lose": None if side is None else p["wins"][1 - side], "home": None if side is None else p["homes"][side], "homes": p["homes"], "over": p["over"], "again": p["again"]}
    S["picks"].append(picked)
    S["at"] += 1
    return picked


def moments(S, changes, rng=random):
    """要回顧的兩間：一間是揭曉後表情變最多的，一間隨機抽，順序打散。changes：{第幾間: 變化多少}。沒讀到表情就兩間都隨機。"""
    rest = list(range(len(S["answers"])))
    out = []
    if changes:
        top = max(changes, key=changes.get)
        rest.remove(top)
        out.append({"at": top, "why": "change"})
    out += [{"at": i, "why": "random"} for i in rng.sample(rest, min(2 - len(out), len(rest)))]
    rng.shuffle(out)
    return out


# ---------- 報告 ----------

def tally(picks):
    """每一項問過幾題、選了幾題、輸給誰。只算預算內的；兩間都不喜歡的不算。"""
    out = {k: {"asked": 0, "won": 0, "lost": {}} for k in CHOSE}
    for p in picks:
        if p["win"] and not p["over"]:
            out[p["win"]]["asked"] += 1
            out[p["win"]]["won"] += 1
            out[p["lose"]]["asked"] += 1
            out[p["lose"]]["lost"][p["win"]] = out[p["lose"]]["lost"].get(p["win"], 0) + 1
    return out


def leaning(count):
    """often：每次都選它；rarely：每次都放掉；空的是看不出來，只寫紀錄。"""
    if count["asked"] < ENOUGH:
        return ""
    return "often" if count["won"] == count["asked"] else "rarely" if not count["won"] else ""


def limit(picks, homes):
    """超出預算那一題的答案：(有沒有超出預算也要, 換到什麼, 那間的租金)。沒問或都不喜歡是 None。"""
    p = next((p for p in picks if p["over"] and p["win"]), None)
    if not p:
        return None
    gain = next(k for k in p["type"] if k != "rent")
    return p["win"] != "rent", gain, int(max(homes.loc[n, "rent"] for n in p["homes"]))


def headline(needs, t, over, any_pick):
    """最上面的一句話。只說他選了什麼，不替他下結論。"""
    money = f"{needs['budget']:,} 元"
    if not any_pick:
        return "這幾題你都沒有選", "這次看不出偏好，可以換個預算或地點再試一次。"
    if over:
        went, gain, rent = over
        if went:
            return "超出預算，你還是選了" + CHOSE[gain], f"那間要 {rent:,} 元，比你的預算多 {rent - needs['budget']:,} 元。只問過一題，找房時再想想要不要放寬。"
        return "預算內願意多付，超出預算就不要", f"在 {money}以內，你選過比較貴但{CHOSE[gain].removesuffix('的')}的房子；超過 {money}時，你選了便宜的。"
    for k in needs["says"]:
        if k in t and leaning(t[k]) == "rarely":
            return f"你說「{NAMES[k]}」重要，這次卻都沒選", f"問到它的 {t[k]['asked']} 題，你都選了別的。題目不多，先當參考。"
    often = sorted((k for k in t if leaning(t[k]) == "often"), key=lambda k: -t[k]["won"])
    if often:
        k = often[0]
        return f"每次問到，你都選了{CHOSE[k]}", f"問到「{NAMES[k]}」的 {t[k]['asked']} 題，你都選它。題目不多，先當參考。"
    return "你會看情況取捨", "每一項都有選，也有放掉，所以先照你自己說的條件找房。"


def gut(homes, answers):
    """猜租金的結果：標題和一段話。homes 依看的順序。"""
    off = [a["guess"] - f["rent"] for a, f in zip(answers, homes)]
    good = sum(abs(d) <= f["rent"] * CLOSE for d, f in zip(off, homes))
    low = sum(d < -f["rent"] * CLOSE for d, f in zip(off, homes))
    high = len(off) - good - low
    most = len(off) * 2 / 3
    title = "你猜得很準" if good >= most else "你大多猜得太低" if low >= most else "你大多猜得太高" if high >= most else "你猜得有高有低"
    tip = "預算可能要抓鬆一點，看房前先查行情。" if low >= most else "看到便宜的先比行情，便宜不一定有問題，也不一定划算。" if high >= most else "看房前先查行情，比較不會被開價帶著走。"
    parts = "、".join(f"{name} {n} 間" for name, n in (("猜得很準", good), ("低估", low), ("高估", high)) if n)
    changed = sum(a["like"] == 2 and a["want"] == 0 for a in answers)
    turned = sum(a["like"] < 2 and a["want"] == 2 for a in answers)
    minds = "；".join(x for x in (f"有 {changed} 間你喜歡，知道價格後就不考慮了" if changed else "", f"有 {turned} 間一開始沒有特別喜歡，知道價格後反而會考慮" if turned else "") if x)
    return {"title": title, "say": f"{len(off)} 間裡{parts}，平均差 {round(sum(map(abs, off)) / len(off) / 50) * 50:,} 元。{tip}", "minds": minds + "。" if minds else ""}


def maybe(needs, t):
    """可能的傾向，要本人確認才算數。[(哪一項, often 或 rarely, 一句話)]"""
    out = []
    for k, count in t.items():
        lean = leaning(count)
        if lean == "often" and k not in needs["says"] and k != "rent":
            out.append((k, lean, f"{count['asked']} 題都選了{CHOSE[k]}，所以「{NAMES[k]}」對你也很重要"))
        if lean == "rarely" and k in needs["says"]:
            out.append((k, lean, f"{count['asked']} 題都沒選{CHOSE[k]}，所以「{NAMES[k]}」其實可以讓步"))
    return out


def settings(needs, picks, answers, homes):
    """帶去找房的條件，順序和 relax.conditions 一樣。mark：2 不能改、1 盡量保留、0 可以改；why：數字怎麼來的；params：網址參數。

    自己填的和自己說重要的先保留；從選擇看出來的一律先放「可以改」，本人確認後才保留。
    """
    says = needs["says"]
    rows = [{"key": "rent", "name": "每月租金", "value": f"{needs['budget']:,} 元以下", "mark": relax.LOCK, "why": "你填的預算", "params": {"rent": ["0", str(needs["budget"])]}},
            {"key": "kind", "name": "房型", "value": needs["kind"], "mark": relax.LOCK, "why": "你填的房型", "params": {"kind": [needs["kind"]]}}]
    if areas := needs["districts"]:
        rows.append({"key": "place", "name": "地點", "value": "、".join(areas) if len(areas) < 3 else f"{areas[0]}等 {len(areas)} 區", "mark": relax.KEEP, "why": "你選的地區", "params": {"district": areas}})
    liked = list(dict.fromkeys([p["home"] for p in picks if p["win"] and not p["over"]] + [a["id"] for a in answers if a["want"] == 2]))
    if liked:
        ping, walk = round(float(homes.loc[liked, "ping"].median()), 1), float(homes.loc[liked, "walk"].median())
        said, tail = f"你選過的 {len(liked)} 間", {"ping": "往下取整", "walk": "往上取整"}
        if text := next((k for k, v in reversed(relax.PINGS.items()) if 0 < v <= ping), None):
            rows.append({"key": "ping", "name": "坪數", "value": text, "why": f"{said}，中間是 {ping:g} 坪，{tail['ping']}", "params": {"ping": [text]}})
        if text := next((k for k, v in relax.WALKS.items() if v and v >= walk), None):
            rows.append({"key": "walk", "name": "走到捷運", "value": text, "why": f"{said}，中間是走 {walk:g} 分鐘，{tail['walk']}", "params": {"walk": [text]}})
    else:
        if "ping" in says:
            rows.append({"key": "ping", "name": "坪數", "value": "8 坪以上", "why": "還沒有選過的房子可以參考，先用常見的大小", "params": {"ping": ["8 坪以上"]}})
        if "walk" in says:
            rows.append({"key": "walk", "name": "走到捷運", "value": "10 分鐘內", "why": "還沒有選過的房子可以參考，先用常見的距離", "params": {"walk": ["10 分鐘內"]}})
    rows.append({"key": "lift", "name": "電梯", "value": "要有", "why": "你說重要" if "lift" in says else "你沒有選進最重要的兩件事", "params": {"want": ["有電梯"]}})
    if "balc" in says:
        rows.append({"key": "balc", "name": "陽台", "value": "要有", "why": "你說重要。只會找到有寫陽台的房源", "params": {"want": ["有陽台"]}})
    return [{"mark": relax.KEEP if r["key"] in says else relax.FREE, **r} for r in rows]


def advice(needs, over, rows):
    """找房的順序。回傳三句話和排序方式；句子裡的條件會隨使用者改設定而變，所以優先條件由畫面組。"""
    money = f"{needs['budget']:,} 元"
    if over and over[0]:
        first = f"租金上限先設 {money}。真的找不到，再看到 {over[2]:,} 元。"
    elif over:
        first = f"租金上限留在 {money}，在這以內可以多付一點，換{CHOSE[over[1]].removesuffix('的')}的房子。"
    else:
        first = f"租金上限先設 {money}。"
    big = any(r["key"] == "ping" for r in rows) and "ping" not in needs["says"]
    return first, ("坪數由大到小", "剩下的從坪數大的開始看。") if big else ("租金由低到高", "剩下的從便宜的開始看。")


def report(S, homes):
    """homes：以編號為索引的房源表。"""
    needs, answers, picks = S["needs"], S["answers"], S["picks"]
    seen = [homes.loc[a["id"]] for a in answers]
    t, over = tally(picks), limit(picks, homes)
    title, why = headline(needs, t, over, any(p["win"] for p in picks))
    order = sorted(NAMES, key=lambda k: (k not in needs["says"], -t.get(k, {"won": 0})["won"]))
    chosen = []
    for k in order:
        count = t.get(k)
        if k == "balc":
            if k in needs["says"]:
                chosen.append({"name": NAMES[k], "said": True, "won": 0, "lost": 0, "text": "沒有出這題：刊登沒寫陽台，不代表沒有"})
            continue
        gave = "，".join(f"{n} 題選了{CHOSE[o]}" for o, n in count["lost"].items())
        text = "這次沒有比出來" if not count["asked"] else gave if not count["won"] else "只問到 1 題，選了它" if count["asked"] == 1 else f"{count['asked']} 題裡選了 {count['won']} 題" + (f"；另外 {gave}" if gave else "")
        chosen.append({"name": NAMES[k], "said": k in needs["says"], "won": count["won"], "lost": count["asked"] - count["won"], "text": text})
    rows = settings(needs, picks, answers, homes)
    first, (sort, last) = advice(needs, over, rows)
    return {"title": title, "why": why, "gut": gut(seen, answers), "chosen": chosen, "asked": sum(1 for p in picks if p["win"] and not p["over"]),
            "homes": [{"where": f["district"], "ping": ui.ping_text(f["ping"]), "rent": int(f["rent"]), "guess": a["guess"], "photo": (store.photos(f, "300x") or [""])[0], "close": bool(abs(a["guess"] - f["rent"]) <= f["rent"] * CLOSE)} for a, f in zip(answers, seen)],
            "maybe": [{"key": k, "lean": lean, "text": text} for k, lean, text in maybe(needs, t)], "rows": rows, "first": first, "sort": sort, "last": last, "fits": FITS}


def suggestions(homes, duels):
    """給推薦用：從一次探索的紀錄算出 {房源編號: 份量}。會考慮 3、再想想 1、不考慮 0；二選一選到的 1。"""
    out = {int(n): 1 for n in duels["picked"].dropna()}
    for number, want in zip(homes["listing_id"], homes["want"]):
        if pd.notna(want):
            out[int(number)] = {0: 0, 1: 1, 2: 3}[int(want)]
    return out
