"""找房健檢：條件太多而找不到房子時，算出放寬哪幾項可以多出房源。只算，不管畫面。

每個條件排成一格一格，越後面越寬，而且寬的一定包含窄的，所以每間房源只要記「每個條件至少要放寬到第幾格」，
就能很快數出任何一種組合有幾間。使用者說不能改的一定不動；盡量保留的，改動成本算 10 倍。
"""

import json
import math
from collections import namedtuple
from functools import lru_cache
from itertools import combinations, product
from urllib.parse import parse_qs, urlencode

import numpy as np
import pandas as pd

from rentwise import costs, paths, store, transit
from rentwise.walk import to_xy

LOCK, KEEP, FREE = 2, 1, 0
IMPORTANCE = {LOCK: "必要", KEEP: "優先保留", FREE: "可放寬"}
ANY = "不限"
WALKS = {ANY: None, "5 分鐘內": 5, "10 分鐘內": 10, "15 分鐘內": 15, "20 分鐘內": 20}
PINGS = {ANY: 0, "5 坪以上": 5, "8 坪以上": 8, "10 坪以上": 10, "15 坪以上": 15, "20 坪以上": 20, "30 坪以上": 30}
LOCKED_FIRST = {"rent", "total", "kind", "want:可養寵物", "avoid:限女性", "avoid:已確認的社會住宅"}         # 一開始就設成不能改的
ENOUGH = 5              # 至少要多到幾間才算有選擇
MOST = 3                # 一次最多改幾項；真的不夠才再多
HEAVY = 10              # 盡量保留的，成本算幾倍
LIMIT = 10_000          # 組合超過這麼多就改用逐項收緊，不讓人等
NEVER = 99
SAME_PLACE = 200        # 公尺
NEXT_KIND = {"雅房": ["分租套房"], "分租套房": ["雅房", "獨立套房"], "獨立套房": ["分租套房"], "整層住家": ["獨立套房"]}
MINE = ("page", "id", "n", "pick", "was")          # 不是搜尋條件的網址參數

Level = namedtuple("Level", "text changes mask cost")           # changes：要改成什麼網址參數，None 是拿掉
Condition = namedtuple("Condition", "key name levels")
Plan = namedtuple("Plan", "kind combo homes merged also")       # homes：符合的房源，疑似同一間的只留一間；merged：合併掉幾則；also：這種改法同時也是哪一種


# ---------- 網址和搜尋條件 ----------

def _one(params, key, default=None):
    return (params.get(key) or [default])[0]


def _number(text, default):
    try:
        value = float(text)
        return int(value) if math.isfinite(value) else default
    except (TypeError, ValueError):
        return default


def read(params):
    """把網址參數讀成 store.match 的條件。看不懂的當作沒設定。"""
    several = lambda key, known: [x for x in params.get(key, []) if x in known]
    rent = [_number(x, None) for x in params.get("rent", [])]
    rent = tuple(rent) if len(rent) == 2 and None not in rent and 0 <= rent[0] <= rent[1] else (0, store.RENT_MAX)
    total, city, place = _number(_one(params, "total"), store.RENT_MAX), _one(params, "city"), _one(params, "to")
    return dict(city=city if city in store.CITIES else None, districts=several("district", areas()), kinds=several("kind", store.KINDS), rent=rent, stations=list(params.get("station", [])),
                walk_minutes=WALKS.get(_one(params, "walk")), min_ping=PINGS.get(_one(params, "ping"), 0), floor=f if (f := _one(params, "floor")) in store.FLOORS else None,
                wants=several("want", store.WANTS), avoids=several("avoid", store.AVOIDS), mates=list(params.get("mates", [])), total=total if store.TOTAL_MIN <= total < store.RENT_MAX else None,
                within=transit.STEPS.get(_one(params, "within")) if place in transit.places() else None)


def before(params):
    """套用改法前的搜尋條件，存在網址的 was。沒有就是 None。"""
    text = _one(params, "was")
    return {k: v for k, v in parse_qs(text).items() if k not in (*MINE, *costs.KEYS)} if text else None


def pack(params):
    """目前的搜尋條件存成一行字，還原時用。費用設定不算，還原時沿用當時的。"""
    return urlencode({k: v for k, v in params.items() if k not in (*MINE, *costs.KEYS)}, doseq=True)


# ---------- 地區 ----------

@lru_cache(maxsize=1)
def areas():
    """{行政區: (縣市, 相鄰的行政區)}。界線上有兩個以上同樣的點才算相鄰。"""
    shapes = json.loads(paths.DISTRICTS_FILE.read_text(encoding="utf-8"))
    points = {x["name"]: {tuple(p) for ring in x["rings"] for p in ring} for x in shapes}
    return {x["name"]: (x["city"], [b for b in points if b != x["name"] and len(points[b] & points[x["name"]]) > 1]) for x in shapes}


def _place(chosen):
    """地點的每一格：(文字, 網址參數, 條件, 成本)。一定先看相鄰的，最後才是全雙北。換地區影響通勤和生活圈，成本比少一項設備高。"""
    city, names = chosen["city"], chosen["districts"]
    everywhere = ("全雙北", {"district": None, "city": None}, {}, 4)
    if not names:
        return [(city, {}, {"city": city}, 0), everywhere] if city else []
    known, short = areas(), "、".join(names) if len(names) < 3 else f"{names[0]}等 {len(names)} 區"
    near = sorted({b for a in names for b in known[a][1]} - set(names))
    cities = {known[a][0] for a in [*names, *near]}
    out = [(short, {}, {"city": city, "districts": names}, 0)]
    if near:
        out.append((f"{short}和相鄰 {len(near)} 區", {"district": [*names, *near], "city": None}, {"districts": [*names, *near]}, 1.5))
    if len(cities) == 1:            # 相鄰的跨到另一個縣市時，全市反而比較小，直接跳到全雙北
        whole = cities.pop()
        out.append((f"全{whole}", {"district": None, "city": [whole]}, {"city": whole}, 2.5))
    return [*out, everywhere]


# ---------- 條件 ----------

def _dearer(value, step, top):
    return [x for x in dict.fromkeys(math.ceil(value * r / step) * step for r in (1.1, 1.2)) if value < x < top]


def conditions(df, params, with_words=None):
    """使用者設了哪些條件，各可以怎麼放寬。with_words：每一間有沒有搜尋框裡的字。"""
    c, everyone, out = read(params), pd.Series(True, index=df.index), []

    def add(key, name, levels):
        """levels：[(文字, 網址參數, 條件, 成本)]，第一格是原本的。"""
        kept, wider = [], ~everyone
        for text, changes, rule, cost in levels:
            wider = wider | (store.match(df, **rule) if isinstance(rule, dict) else rule)
            kept.append(Level(text, changes, wider, cost))
        out.append(Condition(key, name, kept))

    low, high = c["rent"]
    if high < store.RENT_MAX:
        words = lambda x: f"{low:,}～{x:,} 元" if low else f"{x:,} 元以下"
        add("rent", "每月租金", [(words(x), {"rent": [str(low), str(x)]} if i else {}, {"rent": (low, x)}, i) for i, x in enumerate([high, *_dearer(high, store.RENT_STEP, store.RENT_MAX)])])
    elif low:
        add("rent", "每月租金", [(f"{low:,} 元以上", {}, {"rent": c["rent"]}, 0), ("不限", {"rent": None}, {}, 1)])
    if c["total"]:
        add("total", "每月總支出", [(f"{x:,} 元以下", {"total": [str(x)]} if i else {}, {"total": x}, i) for i, x in enumerate([c["total"], *_dearer(c["total"], store.TOTAL_STEP, store.RENT_MAX)])])
    if c["kinds"]:
        more = [x for x in store.KINDS if x in {*c["kinds"], *(b for a in c["kinds"] for b in NEXT_KIND[a])}]
        add("kind", "房型", [("、".join(c["kinds"]), {}, {"kinds": c["kinds"]}, 0)] + [("、".join(more), {"kind": more}, {"kinds": more}, 1)] * (len(more) > len(c["kinds"])) + [("不限", {"kind": None}, {}, 3)])
    if place := _place(c):
        add("place", "地點", place)
    if c["within"]:
        steps = [(k, v) for k, v in transit.STEPS.items() if v >= c["within"]][:3]
        add("within", f"到{transit.short(_one(params, 'to'))}", [(k, {"within": [k]} if i else {}, {"within": v}, i) for i, (k, v) in enumerate(steps)])
    if c["min_ping"]:
        steps = [(k, v) for k, v in reversed(PINGS.items()) if 0 < v <= c["min_ping"]][:3]
        add("ping", "坪數", [(k, {"ping": [k]} if i else {}, {"min_ping": v}, i) for i, (k, v) in enumerate(steps)])
    if c["walk_minutes"]:
        steps = [(k, v) for k, v in WALKS.items() if v and v >= c["walk_minutes"]][:3]
        add("walk", "走到捷運", [(k, {"walk": [k]} if i else {}, {"walk_minutes": v}, i) for i, (k, v) in enumerate(steps)])
    if c["stations"]:
        add("station", "捷運站", [("、".join(c["stations"]), {}, {"stations": c["stations"]}, 0), ("不限", {"station": None}, {}, 2)])
    if c["floor"]:
        add("floor", "樓層", [(c["floor"], {}, {"floor": c["floor"]}, 0), ("不限", {"floor": None}, {}, 1)])
    day = store.until(df)
    for x in c["wants"]:
        add(f"want:{x}", store.called(x, day).removeprefix("有"), [("要有" if x.startswith("有") else "一定要", {}, {"wants": [x]}, 0), ("不限", {"want": [y for y in c["wants"] if y != x]}, {}, 1)])
    for x in c["avoids"]:
        add(f"avoid:{x}", x, [("不要", {}, {"avoids": [x]}, 0), ("不限", {"avoid": [y for y in c["avoids"] if y != x]}, {}, 1)])
    if c["mates"]:
        add("mates", "目前的室友", [("、".join(c["mates"]), {}, {"mates": c["mates"]}, 0), ("不限", {"mates": None}, {}, 1)])
    if with_words is not None:
        add("q", "搜尋的字", [(f"「{_one(params, 'q')}」", {}, with_words, 0), ("不限", {"q": None}, {}, 2)])
    return out


def applied(params, found, combo):
    """把某一種改法寫進網址參數。設備一次只拿掉一項，所以要一起算。"""
    out = {k: list(v) for k, v in params.items() if k not in (*MINE, "view", "near")}         # 換了地區，地圖不一定畫得出來，一律先看清單
    for c, i in zip(found, combo):
        group, _, value = c.key.partition(":")
        if i and value:
            out[group] = [x for x in out.get(group, []) if x != value]
        elif i:
            out |= {k: v or [] for k, v in c.levels[i].changes.items()}
    return {k: v for k, v in out.items() if v}


def importance(found, text=""):
    """每個條件不能改、盡量保留還是可以改。text 是網址上的一串數字，對不起來就用預設。"""
    if text and len(text) == len(found) and set(text) <= {"0", "1", "2"}:
        return [int(x) for x in text]
    return [LOCK if c.key in LOCKED_FIRST else KEEP if c.key == "want:可申請租補" else FREE for c in found]


# ---------- 疑似同一間 ----------

def alike(df):
    """每一間屬於哪一組，用組裡第一間的編號代表。

    同一條路、同樓層、同房型，相距 200 公尺內，租金差 5% 內、坪數差 10% 內的，很可能是同一間重複刊登。
    也可能是同一層的不同房間，所以只合併顯示，不刪除。
    """
    group = pd.Series(df["id"].to_numpy(), index=df.index)
    used = df.dropna(subset=["road", "floor_no", "lat", "lng", "ping"])
    used = used[used.duplicated(["district", "road", "floor_no", "kind"], keep=False)]
    for _, part in used.sort_values(["rent", "id"]).groupby(["district", "road", "floor_no", "kind"], sort=False):
        first = []
        at = to_xy(part["lat"].to_numpy(float), part["lng"].to_numpy(float))
        for i, (index, number, rent, ping) in enumerate(zip(part.index, part["id"], part["rent"], part["ping"])):
            for j, n, r, p in first:
                if rent <= r * 1.05 and abs(ping - p) <= .1 * max(ping, p) and np.hypot(*(at[i] - at[j])) <= SAME_PLACE:
                    group[index] = n
                    break
            else:
                first.append((i, number, rent, ping))
    return group


# ---------- 找改法 ----------

class Search:
    def __init__(self, df, found, same=None):
        """same：alike(df) 的結果，先算好傳進來比較快。"""
        self.df, self.found = df, found
        self.same = (alike(df) if same is None else same.reindex(df.index)).to_numpy()
        self.need = np.full((len(df), len(found)), NEVER, dtype=np.uint8)
        for j, c in enumerate(found):
            for i in reversed(range(len(c.levels))):
                self.need[c.levels[i].mask.to_numpy(bool), j] = i
        self.size = [len(c.levels) for c in found]

    def fits(self, combo):
        return (self.need <= np.array(combo, dtype=np.uint8)).all(axis=1)

    def groups(self, combo):
        """有幾間，疑似同一間的只算一間。"""
        return len(np.unique(self.same[self.fits(combo)]))

    def widest(self, marks):
        """不能改的不動，其他全部放到最寬。"""
        return tuple(0 if m == LOCK else n - 1 for m, n in zip(marks, self.size))

    def cost(self, combo, marks=None):
        """改動成本：每一格的成本加起來。給了 marks，盡量保留的算 10 倍。"""
        return sum(c.levels[i].cost * (HEAVY if marks and m == KEEP else 1) for c, i, m in zip(self.found, combo, marks or combo))

    def combos(self, marks, most):
        """最多改 most 項的所有組合，和各有幾間。組合太多回傳 None。"""
        free = [j for j, m in enumerate(marks) if m != LOCK]
        if sum(math.prod(self.size[j] - 1 for j in x) for k in range(min(most, len(free)) + 1) for x in combinations(free, k)) > LIMIT:
            return None
        rows = [np.zeros(len(marks), dtype=np.uint8)]
        for k in range(1, min(most, len(free)) + 1):
            for chosen in combinations(free, k):
                for steps in product(*(range(1, self.size[j]) for j in chosen)):
                    row = np.zeros(len(marks), dtype=np.uint8)
                    row[list(chosen)] = steps
                    rows.append(row)
        rows = np.array(rows)
        near = self.need[self.fits(self.widest(marks))]
        near = near[(near > 0).sum(axis=1) <= most]             # 要改更多項才有的，這裡用不到
        if not len(near):
            return rows, np.zeros(len(rows), dtype=int)
        kinds, times = np.unique(near, axis=0, return_counts=True)
        total = [((kinds[None] <= rows[i:i + 2000, None]).all(axis=2) @ times) for i in range(0, len(rows), 2000)]
        return rows, np.concatenate(total)

    def tighten(self, marks, enough):
        """組合太多時：先全部放到最寬，再從最想保留的開始，一項一項收回來，收到剛好還夠。"""
        combo = list(self.widest(marks))
        for j in sorted(range(len(combo)), key=lambda j: (-marks[j], -self.found[j].levels[-1].cost)):
            for i in range(combo[j]):
                if self.groups([*combo[:j], i, *combo[j + 1:]]) >= enough:
                    combo[j] = i
                    break
        return tuple(combo)


def plans(df, found, marks, same=None):
    """三種改法：(最少調整、最符合偏好、最多選擇) 裡結果真的不一樣的，和原本合併後有幾間。沒有改法是空的。"""
    search = Search(df, found, same)
    now, full = search.groups([0] * len(found)), search.groups(search.widest(marks))
    if full <= now:
        return [], now
    enough = max(now + 1, min(ENOUGH, full))
    free = sum(m != LOCK for m in marks)

    def cheapest(some, weights):
        rows, total = some
        size = (rows > 0).sum(axis=1)
        able = np.flatnonzero(total >= enough)
        order = sorted(able, key=lambda i: (search.cost(rows[i], weights), size[i], -total[i]))
        return next((tuple(int(x) for x in rows[i]) for i in order if search.groups(rows[i]) >= enough), None)

    most, some, least = MOST, None, None
    while least is None and most <= max(MOST, free):
        some = search.combos(marks, most)
        if some is None:
            break
        least, most = cheapest(some, None), most + 1
    found_by = [("least", least or search.tighten([m if m == LOCK else FREE for m in marks], enough))]
    if KEEP in marks:
        # 想保留的可能要多改幾項別的才留得住，所以這裡不限三項
        wide = search.combos(marks, free)
        found_by.append(("fit", (cheapest(wide, marks) if wide else None) or search.tighten(marks, enough)))
    if some:
        rows, total = some
        best = sorted(np.argsort(-total, kind="stable")[:12], key=lambda i: (-search.groups(rows[i]), search.cost(rows[i])))
        found_by.append(("most", tuple(int(x) for x in rows[best[0]])))
    out = []
    for kind, combo in found_by:
        fits = search.fits(combo)
        homes = df[fits][~pd.Series(search.same[fits]).duplicated().to_numpy()]
        twin = next((i for i, x in enumerate(out) if set(x.homes["id"]) == set(homes["id"])), None)
        if twin is not None:
            if kind == "fit":
                out[twin] = out[twin]._replace(also="fit")
        elif kind != "most" or len(homes) > max(len(x.homes) for x in out):
            out.append(Plan(kind, combo, homes, int(fits.sum()) - len(homes), ""))
    return out, now


def alone(df, found, marks, same=None):
    """只放寬一項時，最多會有幾間。不能改的不算。"""
    search = Search(df, found, same)
    return max([search.groups([n - 1 if i == j else 0 for i in range(len(found))]) for j, n in enumerate(search.size) if marks[j] != LOCK], default=0)


def unlock(df, found, marks, same=None):
    """不能改的太多時：只放寬其中一項，會有幾間。多的在前。回傳 [(第幾個條件, 幾間)]。"""
    search = Search(df, found, same)
    out = [(j, search.groups(search.widest([FREE if i == j else x for i, x in enumerate(marks)]))) for j, m in enumerate(marks) if m == LOCK]
    return sorted(out, key=lambda x: -x[1])


# ---------- 說明 ----------

SURE_NO = {"has_elevator": "都沒有電梯"}          # 這一欄房東會明確填「無」；其他設備沒列出來不等於沒有


ASK_FIRST = {"可養寵物": "不一定能養寵物，看房前先確認", "可開伙": "不一定能開伙，看房前先確認", "可申請租補": "不一定能申請租補，看房前先確認"}


def having(homes, want):
    """拿掉某項設備後，留下的房源裡有幾間其實有。(幾間有, 幾間確定沒有, 幾間沒寫)"""
    column = homes[store.WANTS[want]]
    yes = int((column == 1).sum())
    no = int((column == 0).sum()) if store.WANTS[want] in SURE_NO else 0
    return yes, no, len(homes) - yes - no


def price_paid(plan, found):
    """這種改法要付出什麼代價，最多三句。只寫查得到的事：沒寫的不當成沒有。"""
    out, homes = [], plan.homes
    for c, i in zip(found, plan.combo):
        if not i:
            continue
        text, (group, _, value) = c.levels[i].text, c.key.partition(":")
        if group in ("rent", "total"):
            out.append((0, f"{c.name}放寬到 {text}" if text != "不限" else f"不限{c.name}"))
        elif group == "place":
            top = "、".join(f"{k} {v} 間" for k, v in homes["district"].value_counts().head(3).items())
            out.append((1, f"包含其他地區，{top}"))
        elif group == "kind":
            out.append((1, "房型有" + "、".join(f"{k} {v} 間" for k, v in homes["kind"].value_counts().head(3).items())))
        elif group == "ping":
            out.append((2, f"房間可能比較小，中位數 {homes['ping'].median():.0f} 坪"))
        elif group in ("walk", "within"):
            out.append((2, f"步行或通勤時間較長，最多 {text.removesuffix('內')}"))
        elif group == "avoid":
            if n := int(store.AVOIDS[value](homes).sum()):
                out.append((2, f"有 {n} 間{'' if value.startswith(('限', '高')) else '是'}{value}"))
        elif group == "want" and value in ASK_FIRST:
            out.append((2, ASK_FIRST[value]))
        elif group == "want" and value.startswith("有"):
            yes, no, unknown = having(homes, value)
            thing = value.removeprefix("有")
            out.append((3, f"{len(homes)} 間裡有 {yes} 間{'寫有' if unknown else '有'}{thing}" if yes else SURE_NO[store.WANTS[value]] if no == len(homes) and no else f"刊登都沒有列出{thing}"))
    return [x for _, x in sorted(out, key=lambda x: x[0])][:3]


def headline(plan, found, marks):
    """一句話說這種改法的特色。"""
    kept = [c.name for c, i, m in zip(found, plan.combo, marks) if m == KEEP and not i]
    place = next(((c, i) for c, i in zip(found, plan.combo) if c.key == "place"), None)
    stay = f"留在{place[0].levels[0].text}" if place and not place[1] else ""
    keep = f"保留{'、'.join(kept)}" if kept else ""
    if plan.kind == "most":
        return f"擴大搜尋地區，共調整 {sum(i > 0 for i in plan.combo)} 項" if place and place[1] else f"放寬 {sum(i > 0 for i in plan.combo)} 項條件"
    first, then = (keep, stay) if plan.kind == "fit" else (stay, keep if plan.also else "")
    return "，".join(x for x in (first, then) if x) or f"只放寬 {sum(i > 0 for i in plan.combo)} 項條件"


def differences(params, then, day=None):
    """和套用前比，哪些條件不一樣：[(名稱, 原本, 現在)]。day：房源資料算到哪一天。"""
    old, new = said(then, day), said(params, day)
    return [(name, a, new.get(name, "不限")) for name, a in old.items() if a != new.get(name, "不限")] + [(name, "不限", b) for name, b in new.items() if name not in old]


def said(params, day=None):
    """目前每個條件的文字，不用查房源。"""
    c, out = read(params), {}
    low, high = c["rent"]
    if c["rent"] != (0, store.RENT_MAX):
        out["每月租金"] = f"{low:,} 元以上" if high >= store.RENT_MAX else f"{low:,}～{high:,} 元" if low else f"{high:,} 元以下"
    if c["total"]:
        out["每月總支出"] = f"{c['total']:,} 元以下"
    if c["kinds"]:
        out["房型"] = "、".join(c["kinds"])
    if c["districts"] or c["city"]:
        n = c["districts"]
        out["地點"] = ("、".join(n) if len(n) < 3 else f"{n[0]}等 {len(n)} 區") if n else f"全{c['city']}"
    for key, name in (("within", "通勤"),) * bool(c["within"]) + (("ping", "坪數"), ("walk", "走到捷運"), ("floor", "樓層"), ("q", "搜尋的字")):
        if (text := _one(params, key)) and text != ANY:
            out[name] = text
    for key, name in (("station", "捷運站"), ("mates", "目前的室友")):
        if params.get(key):
            out[name] = "、".join(params[key])
    return out | {store.called(x, day).removeprefix("有"): "要有" if x.startswith("有") else "一定要" for x in c["wants"]} | {x: "不要" for x in c["avoids"]}
