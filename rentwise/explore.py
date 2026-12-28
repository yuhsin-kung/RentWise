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
CLEAR = 10              # 揭曉後，表情比例至少變動幾個百分點才算有變化
NAMES = {"rent": "租金便宜", "walk": "離捷運近", "ping": "空間大", "lift": "有電梯", "balc": "有陽台"}
CHOSE = {"rent": "租金較低的", "walk": "離捷運站較近的", "ping": "坪數較大的", "lift": "有電梯的"}
TOPIC = {"rent": "租金", "walk": "捷運距離", "ping": "室內空間", "lift": "電梯", "balc": "陽台"}
VALUED = {"rent": "租金高低", "walk": "交通便利性", "ping": "室內空間", "lift": "電梯設備"}
GAIN = {"walk": "更近的捷運站", "ping": "更大的空間", "lift": "電梯"}
LABEL = {"rent": "每月租金", "walk": "走到捷運", "ping": "坪數", "lift": "電梯"}
TYPES = [("rent", "walk"), ("ping", "walk"), ("rent", "lift"), ("ping", "lift"), ("rent", "ping")]
FEELS = ["比想像中便宜", "比想像中貴", "覺得很意外", "正在思考", "沒有特別的感覺", "不記得", "其他"]
FITS = ["非常符合", "大致符合", "部分符合", "不太符合", "完全不符合"]          # 存成 5 到 1
CLOSE = .05                                 # 猜的和開價差這麼多以內算準
LEAST = {"rent": .12, "ping": .25, "walk": 5, "lift": 1}          # 比較的那兩項要差多少，差太少看不出取捨
MOST = {"rent": .4, "ping": .8, "walk": 14, "lift": 1}
SAME = {"rent": .06, "ping": .12, "walk": 2, "lift": 0}           # 其他項目最多差多少
OVER = 1.25                                 # 超出預算的那一題，最多超出多少
HIGH_UP = 3                                 # 比電梯時兩間都要在這一樓以上，不然有沒有電梯沒差別
TRIED = 700                                 # 一次最多拿幾間來配對
SORTS = [store.FULLEST, "租金由低到高", "坪數由大到小"]             # 帶去找房時可以選的排序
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
    """比預估範圍高、差不多、比預估範圍低各兩間，順序打散。預算附近不夠就不管預算。"""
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
    """要回顧的兩間：一間是揭曉後表情變最多的，一間隨機抽，順序打散。changes：{第幾間: 變了幾個百分點}。沒讀到或沒有明顯變化就兩間都隨機。"""
    rest = list(range(len(S["answers"])))
    out = []
    if changes and max(changes.values()) >= CLEAR:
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
    """報告的主標和一段說明。只說這次選了什麼，不替他下結論。"""
    money, says = f"{needs['budget']:,} 元", f"你一開始最重視{'和'.join(TOPIC[k] for k in needs['says'])}。"
    if not any_pick:
        return "這次還看不出你的租屋偏好", f"{says}二選一的題目你都沒有選，建議先用你填寫的條件找房。"
    if over:
        went, gain, rent = over
        if went:
            return f"有一題超出月租上限，你仍選了{CHOSE[gain]}房源", f"那間月租 {rent:,} 元，比上限多 {rent - needs['budget']:,} 元。只有一題，所以月租上限仍維持 {money}，你可以自行調整。"
        return f"你願意在月租上限內多付一些，換取{GAIN[gain]}", f"{says}在 {money}以內，你選過租金較高但{CHOSE[gain].removesuffix('的')}的房源；超過 {money}時，你選了租金較低的房源。"
    for k in needs["says"]:
        if k in t and leaning(t[k]) == "rarely":
            return "這次你優先考慮了其他條件", f"{says}這次有 {t[k]['asked']} 題比較{TOPIC[k]}，你都優先選了另一項條件。找房前可以再確認，這項條件是否需要保留。"
    often = sorted((k for k in t if leaning(t[k]) == "often"), key=lambda k: -t[k]["won"])
    if often:
        k = often[0]
        title = f"你在找房時，特別重視{VALUED[k]}" if k in needs["says"] else f"這次你優先考慮{TOPIC[k]}"
        return title, f"{says}在這次體驗中，有 {t[k]['asked']} 題需要在{TOPIC[k]}與其他條件之間取捨，你都選擇了{CHOSE[k]}房源。"
    return "你會依情況取捨不同條件", f"{says}這次的選擇還看不出明顯傾向，建議先用你填寫的條件找房。"


def gut(homes, answers):
    """猜租金的結果：標題、一句話、統計表和看完價格後的轉變。homes 依看的順序。"""
    off = [a["guess"] - f["rent"] for a, f in zip(answers, homes)]
    good = sum(abs(d) <= f["rent"] * CLOSE for d, f in zip(off, homes))
    dear = sum(d < -f["rent"] * CLOSE for d, f in zip(off, homes))
    cheap = len(off) - good - dear
    most = len(off) * 2 / 3
    title = "你的猜價和多數開價相近" if good >= most else "多數房源的開價高於你的預期" if dear >= most else "多數房源的開價低於你的預期" if cheap >= most else "你的猜價和開價互有高低"
    rows = [["猜價接近開價", f"{good} 間"], ["開價高於預期", f"{dear} 間"], ["開價低於預期", f"{cheap} 間"], ["平均猜價誤差", f"約 {round(sum(map(abs, off)) / len(off) / 50) * 50:,} 元"]]
    changed = sum(a["like"] == 2 and a["want"] == 0 for a in answers)
    turned = sum(a["like"] < 2 and a["want"] == 2 for a in answers)
    minds = [f"有 {changed} 間房源的照片你原本喜歡，看完條件和價格後決定不考慮。"] * bool(changed) + [f"有 {turned} 間房源起初沒有特別吸引你，看完條件和價格後願意考慮。"] * bool(turned)
    return {"title": title, "rows": rows, "minds": minds}


def maybe(needs, t):
    """可能的傾向，要本人確認才算數。[(哪一項, often 或 rarely, 一句話)]"""
    out = []
    for k, count in t.items():
        lean = leaning(count)
        if lean == "often" and k not in needs["says"] and k != "rent":
            out.append((k, lean, f"這次有 {count['asked']} 題比較{TOPIC[k]}，你都選擇{CHOSE[k]}房源。找房時，要優先保留這項條件嗎？"))
        if lean == "rarely" and k in needs["says"]:
            ask = "租金仍是你優先考慮的條件嗎？月租上限不會因此改變。" if k == "rent" else "找房時，還要優先保留這項條件嗎？"
            out.append((k, lean, f"你一開始重視{TOPIC[k]}，這次 {count['asked']} 題比較都優先選了其他條件。{ask}"))
    return out


def settings(needs, picks, answers, homes):
    """帶去找房的條件，順序和 relax.conditions 一樣。mark：2 必要、1 優先保留、0 暫不限；params：網址參數。

    say 是寫進建議那句話的說法；why 是數字怎麼來的，on 和 off 是有套用、沒套用時各自補充的話。
    自己填的和自己說重要的先保留；從選擇看出來的一律先不限，本人確認後才保留。
    """
    says, areas = needs["says"], needs["districts"]
    money = f"{needs['budget']:,} 元以下"
    rows = [{"key": "rent", "name": "月租上限", "value": money, "say": f"月租 {money}", "mark": relax.LOCK, "why": "只計算房租，不含管理費和水電等費用。", "params": {"rent": ["0", str(needs["budget"])]}},
            {"key": "kind", "name": "房型", "value": needs["kind"], "say": needs["kind"], "mark": relax.LOCK, "why": "你填寫的房型。", "params": {"kind": [needs["kind"]]}}]
    if areas:
        short = "、".join(areas[:3]) + (f"等 {len(areas)} 區" if len(areas) > 3 else "")
        rows.append({"key": "place", "name": "搜尋地區", "value": short, "say": short, "mark": relax.KEEP, "why": f"你選擇的地區：{'、'.join(areas)}。" if len(areas) > 3 else "你選擇的地區。", "params": {"district": areas}})
    liked = list(dict.fromkeys([p["home"] for p in picks if p["win"] and not p["over"]] + [a["id"] for a in answers if a["want"] == 2]))
    ping_row = lambda text, why: {"key": "ping", "name": "最低坪數", "value": text, "say": text, "why": why, "off": f"需要時可設為 {text}。", "params": {"ping": [text]}}
    walk_row = lambda text, why: {"key": "walk", "name": "捷運距離", "value": f"步行 {text}", "say": f"步行 {text}可抵達捷運站", "why": why, "off": f"需要時可設為步行 {text}。", "params": {"walk": [text]}}
    if liked:
        ping, walk = round(float(homes.loc[liked, "ping"].median()), 1), float(homes.loc[liked, "walk"].median())
        said = f"你選擇的 {len(liked)} 間房源中，"
        if text := next((k for k, v in reversed(relax.PINGS.items()) if 0 < v <= ping), None):
            rows.append(ping_row(text, f"{said}坪數中位數為 {ping:g} 坪。"))
        if text := next((k for k, v in relax.WALKS.items() if v and v >= walk), None):
            rows.append(walk_row(text, f"{said}步行到捷運站的時間中位數為 {walk:g} 分鐘。"))
    else:
        usual = "這次沒有選擇的房源可以參考，先用常見的設定。"
        if "ping" in says:
            rows.append(ping_row("8 坪以上", usual))
        if "walk" in says:
            rows.append(walk_row("10 分鐘內", usual))
    rows.append({"key": "lift", "name": "電梯", "value": "需要電梯", "say": "有電梯", "why": "", "on": "只列出註明有電梯的房源。", "off": "目前不限制是否有電梯。", "params": {"want": ["有電梯"]}})
    if "balc" in says:
        rows.append({"key": "balc", "name": "陽台", "value": "需要陽台", "say": "有陽台", "why": "", "on": "只列出註明有陽台的房源，未註明的不會出現。", "off": "目前不限制是否有陽台。", "params": {"want": ["有陽台"]}})
    return [{"mark": relax.KEEP if r["key"] in says else relax.FREE, "on": "", "off": "", **r} for r in rows]


def order(needs):
    """搜尋結果先怎麼排：只看自己說重視的，沒有就用網站的預設，不從選擇去猜。回傳 (排序, 為什麼)。"""
    if "rent" in needs["says"]:
        return SORTS[1], "你最重視的條件有租金，所以先從租金低的開始排。"
    if "ping" in needs["says"]:
        return SORTS[2], "你最重視的條件有室內空間，所以先從坪數大的開始排。"
    return SORTS[0], "這是網站的預設排序，不是依你的選擇決定的。"


def compared(k, count):
    """這一項條件的取捨結果，寫成一句話。"""
    asked, won = count["asked"], count["won"]
    others = "和".join(TOPIC[o] for o in count["lost"]).replace("和", "、", max(0, len(count["lost"]) - 2))
    if not asked:
        return "這次沒有比較到這項條件。"
    if not won:
        return f"{asked} 次比較中，{'分別' if len(count['lost']) > 1 else '都' if asked > 1 else ''}優先考慮了{others}。"
    if won == asked:
        return f"{asked} 次比較中，都優先選擇{CHOSE[k]}房源。" if asked > 1 else f"只比較 1 次，選擇了{CHOSE[k]}房源。"
    return f"{asked} 次比較中，有 {won} 次選擇{CHOSE[k]}房源，另 {asked - won} 次優先考慮了{others}。"


def report(S, homes):
    """homes：以編號為索引的房源表。"""
    needs, answers, picks = S["needs"], S["answers"], S["picks"]
    seen = [homes.loc[a["id"]] for a in answers]
    t, over = tally(picks), limit(picks, homes)
    title, why = headline(needs, t, over, any(p["win"] for p in picks))
    chosen = []
    for k in sorted(NAMES, key=lambda k: (k not in needs["says"], -t.get(k, {"won": 0})["won"])):
        said, count = k in needs["says"], t.get(k)
        if count:
            chosen.append({"name": TOPIC[k], "said": said, "won": count["won"], "lost": count["asked"] - count["won"], "text": compared(k, count)})
        elif said:
            chosen.append({"name": TOPIC[k], "said": True, "won": 0, "lost": 0, "text": "這次沒有比較陽台。刊登未註明，不代表沒有陽台。"})
    sort, sorted_by = order(needs)
    return {"title": title, "why": why, "gut": gut(seen, answers), "chosen": chosen, "asked": sum(1 for p in picks if p["win"] and not p["over"]),
            "homes": [{"where": f["district"], "ping": ui.ping_text(f["ping"]), "rent": int(f["rent"]), "guess": a["guess"], "photo": (store.photos(f, "300x") or [""])[0], "close": bool(abs(a["guess"] - f["rent"]) <= f["rent"] * CLOSE)} for a, f in zip(answers, seen)],
            "maybe": [{"key": k, "lean": lean, "text": text, "buttons": ["是", "不是"] if k == "rent" else ["優先保留", "暫不限"]} for k, lean, text in maybe(needs, t)],
            "rows": settings(needs, picks, answers, homes), "sort": sort, "sorted_by": sorted_by, "sorts": SORTS, "fits": FITS}


def camera(S, homes, changes):
    """報告裡的表情研究結果，有開過鏡頭才有。只說哪一間變化明顯，不猜是什麼情緒，也不影響 report。changes 和 moments 用的是同一份。"""
    if not S["asked_camera"]:
        return None
    out = {"kind": "flat" if changes else "none", "count": len(changes), "stopped": bool(S.get("stopped"))}
    top = next((m for m in S["recall"] if m["why"] == "change"), None)
    if not top:
        return out
    answer = S["answers"][top["at"]]
    f = homes.loc[answer["id"]]
    return out | {"kind": "change", "photo": (store.photos(f, "600x") or [""])[0], "where": f"{f['district']}{f['kind']}", "guess": answer["guess"], "rent": int(f["rent"]), "feel": top.get("feel")}


def suggestions(homes, duels):
    """給推薦用：從一次探索的紀錄算出 {房源編號: 份量}。會考慮 3、再想想 1、不考慮 0；二選一選到的 1。"""
    out = {int(n): 1 for n in duels["picked"].dropna()}
    for number, want in zip(homes["listing_id"], homes["want"]):
        if pd.notna(want):
            out[int(number)] = {0: 0, 1: 1, 2: 3}[int(want)]
    return out
