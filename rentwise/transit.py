"""到學校或指定捷運站大約要多久。全程在本機估算，不把房源位置傳出去。

    uv run python -m rentwise.transit     # 捷運有新路線時才需要重跑，產生 assets/transit/metro.json（約 3 分鐘）

這是用距離估的平均值，不是查時刻表：
    步行：直線距離乘上繞路倍數，每分鐘 80 公尺；到最近捷運站的路程用 walk.py 算好的實際道路距離
    捷運：各站之間依距離和各線平均速度換算，加上等車和轉乘
    公車或 YouBike：離得比較遠的路段才用，含等車，不查實際路線
車站與學校位置：© OpenStreetMap contributors，ODbL
"""

import json
from functools import lru_cache

import numpy as np
import pandas as pd
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import dijkstra

from rentwise.paths import OSM_FILE, ROOT
from rentwise.walk import BOX, SPEED, station_name, to_xy

METRO_FILE = ROOT / "assets" / "transit" / "metro.json"
DETOUR = 1.35                       # 直線距離換成實際路程
WALK_MOST = 1200                    # 超過這個距離就改搭公車或騎車（公尺）
BUS_WAIT, BUS_SPEED = 8, 250        # 等車或借還車（分鐘），公尺／分鐘（約時速 15 公里）
TRANSFER, NEARBY = 5, 9             # 站內轉乘、走出站外轉乘（分鐘）
NEARBY_METERS = 450
# 各線：(公尺／分鐘, 每站停靠分鐘, 平均等車分鐘)
FAST, SLOW, TRAM, AIRPORT = (900, .85, 3), (560, .7, 2), (450, .7, 7), (1000, .8, 7)
LINES = {"BR": SLOW, "V": TRAM, "K": TRAM, "A": AIRPORT}
STEPS = {"15 分鐘內": 15, "20 分鐘內": 20, "30 分鐘內": 30, "40 分鐘內": 40, "60 分鐘內": 60}
ON_FOOT, BY_METRO, BY_BUS = "步行", "捷運", "公車或 YouBike"

# 名稱先寫大家習慣的簡稱，打簡稱或全名都搜尋得到
SCHOOLS = {
    "台大（國立臺灣大學）": (25.01633, 121.54196), "台大醫學院（國立臺灣大學）": (25.04154, 121.52273),
    "師大（國立臺灣師範大學 和平校區）": (25.02620, 121.52770), "師大公館校區（國立臺灣師範大學）": (25.00824, 121.53605), "師大林口校區（國立臺灣師範大學）": (25.06849, 121.40186),
    "政大（國立政治大學）": (24.98760, 121.57580), "台科大（國立臺灣科技大學）": (25.01291, 121.54122), "台科大華夏校區（國立臺灣科技大學）": (24.98121, 121.50811),
    "北科大（國立臺北科技大學）": (25.04312, 121.53545), "北大三峽校區（國立臺北大學）": (24.94157, 121.36740), "北大民生校區（國立臺北大學）": (25.05887, 121.54209),
    "陽明交大陽明校區（國立陽明交通大學）": (25.12175, 121.51352), "北商大（國立臺北商業大學）": (25.04217, 121.52534), "國北教大（國立臺北教育大學）": (25.02313, 121.54502),
    "北護（國立臺北護理健康大學）": (25.11792, 121.51988), "北藝大（國立臺北藝術大學）": (25.13404, 121.47051), "台藝大（國立臺灣藝術大學）": (25.00629, 121.44922),
    "北市大博愛校區（臺北市立大學）": (25.03608, 121.51393), "北市大天母校區（臺北市立大學）": (25.11541, 121.53531), "空大（國立空中大學）": (25.08749, 121.46884),
    "戲曲學院內湖校區（國立臺灣戲曲學院）": (25.08212, 121.58620), "戲曲學院木柵校區（國立臺灣戲曲學院）": (24.98638, 121.56679), "國防醫學大學": (25.07114, 121.59643),
    "輔大（輔仁大學）": (25.03556, 121.43295), "東吳外雙溪校區（東吳大學）": (25.09519, 121.54478), "東吳城中校區（東吳大學）": (25.03843, 121.50928),
    "文化大學（中國文化大學）": (25.13591, 121.53906), "淡江（淡江大學）": (25.17499, 121.44905), "世新（世新大學）": (24.98918, 121.54627),
    "銘傳台北校區（銘傳大學）": (25.08623, 121.52841), "實踐（實踐大學）": (25.08452, 121.54551), "大同大學": (25.06708, 121.52147), "北醫（臺北醫學大學）": (25.02521, 121.56183),
    "真理大學": (25.17605, 121.43496), "華梵大學": (24.98044, 121.69142), "馬偕醫學大學": (25.25348, 121.49510), "明志科大（明志科技大學）": (25.04099, 121.42089),
    "致理科大（致理科技大學）": (25.02082, 121.46368), "德明科大（德明財經科技大學）": (25.08727, 121.56596), "中國科大（中國科技大學）": (24.99790, 121.55457),
    "中華科大（中華科技大學）": (25.03222, 121.60941), "亞東科大（亞東科技大學）": (24.99558, 121.45288), "景文科大（景文科技大學）": (24.95118, 121.50976),
    "東南科大（東南科技大學）": (25.00445, 121.60490), "醒吾科大（醒吾科技大學）": (25.08142, 121.39584), "聖約翰科大（聖約翰科技大學）": (25.22695, 121.44928),
    "宏國德霖科大（宏國德霖科技大學）": (24.97131, 121.45620), "黎明技術學院": (25.06576, 121.41917), "城市科大（臺北城市科技大學）": (25.13419, 121.46900),
    "海洋科大士林校區（台北海洋科技大學）": (25.10913, 121.47150), "海洋科大淡水校區（台北海洋科技大學）": (25.19204, 121.42621), "康寧大學台北校區": (25.07586, 121.61004)}


# ---------- 產生捷運路網 ----------

def build(source=OSM_FILE, target=METRO_FILE):
    """從地圖取出雙北捷運和輕軌的車站與相鄰關係。"""
    import osmium   # 只有建圖時需要

    raw = source.read_bytes()
    reader = lambda what: osmium.FileProcessor(osmium.io.FileBuffer(raw, "osm.pbf"), what)
    routes = []
    for o in reader(osmium.osm.RELATION).with_filter(osmium.filter.TagFilter(("route", "subway"), ("route", "light_rail"))):
        name, line = o.tags.get("name") or "", o.tags.get("ref") or ""
        if "直達車" in name or "高雄" in name or "臺中" in name:
            continue
        # 兩條支線要換車，不和主線相連
        line = "R支線" if "新北投支線" in name else "G支線" if "小碧潭支線" in name else line
        stops = [m.ref for m in o.members if m.type == "n" and "platform" not in m.role]
        if line and len(stops) > 1:
            routes.append((line, stops))
    wanted, place = {n for _, stops in routes for n in stops}, {}
    for o in reader(osmium.osm.NODE).with_filter(osmium.filter.IdFilter(wanted)):
        name = station_name(o.tags.get("name:zh") or o.tags.get("name"))
        if name and BOX[0] <= o.lon <= BOX[2] and BOX[1] <= o.lat <= BOX[3]:
            place[o.id] = name, round(o.lat, 5), round(o.lon, 5)
    stations, links = {}, set()
    for line, stops in routes:
        here = [place[n] for n in stops if n in place]
        for name, lat, lng in here:
            stations.setdefault((name, line), (lat, lng))
        links |= {(line, *sorted((a[0], b[0]))) for a, b in zip(here, here[1:]) if a[0] != b[0]}
    data = {"source": "© OpenStreetMap contributors, ODbL", "stations": [[n, line, *at] for (n, line), at in sorted(stations.items())], "links": sorted(map(list, links))}
    target.parent.mkdir(exist_ok=True)
    target.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return len(stations), len(links)


# ---------- 估算 ----------

def leg(meters):
    """一段路要幾分鐘：近的用走的，遠的搭公車或騎車。"""
    meters = np.asarray(meters, float)
    walk = meters / SPEED
    return np.where(meters <= WALK_MOST, walk, np.minimum(walk, BUS_WAIT + meters / BUS_SPEED))


@lru_cache(maxsize=1)
def network():
    """回傳 (車站名稱, 位置, 兩兩之間的分鐘數)。時間含第一次等車。"""
    data = json.loads(METRO_FILE.read_text(encoding="utf-8"))
    nodes = {(n, line): i for i, (n, line, _, _) in enumerate(data["stations"])}
    xy = to_xy([x[2] for x in data["stations"]], [x[3] for x in data["stations"]])
    gap = np.hypot(*(xy[:, None] - xy[None]).transpose(2, 0, 1))
    speed = [LINES.get(x[1], FAST) for x in data["stations"]]
    cost = {}
    for line, a, b in data["links"]:
        i, j = nodes[a, line], nodes[b, line]
        cost[i, j] = gap[i, j] * 1.08 / speed[i][0] + speed[i][1]
    for i, (a, line, _, _) in enumerate(data["stations"]):
        for j, (b, other, _, _) in enumerate(data["stations"][:i]):
            if line != other and (a == b or gap[i, j] < NEARBY_METERS):
                cost[i, j] = TRANSFER if a == b else NEARBY
    rows, columns = np.array(list(cost)).T
    time = dijkstra(coo_matrix((list(cost.values()), (rows, columns)), shape=(len(nodes),) * 2), directed=False)
    return np.array([x[0] for x in data["stations"]]), xy, time + np.array([s[2] for s in speed])[:, None]


@lru_cache(maxsize=1)
def places():
    """可以選的目的地：學校在前，捷運站在後。{名稱: (緯度, 經度)}"""
    data = json.loads(METRO_FILE.read_text(encoding="utf-8"))
    stops = {}
    for name, _, lat, lng in data["stations"]:
        stops.setdefault(f"捷運{name if name.endswith('站') else name + '站'}", (lat, lng))
    return {**SCHOOLS, **dict(sorted(stops.items()))}


POPULAR = ["台大（", "師大（", "政大（", "台科大（", "北科大（", "輔大（", "東吳外雙溪", "淡江（"]
LINE_NAMES = {"R": "淡水信義線", "BL": "板南線", "G": "松山新店線", "O": "中和新蘆線", "BR": "文湖線", "Y": "環狀線", "A": "機場線", "LB": "三鶯線", "V": "淡海輕軌", "K": "安坑輕軌"}


def popular():
    """最多人選的學校，選單先列這幾間。"""
    return [next(x for x in SCHOOLS if x.startswith(p)) for p in POPULAR]


@lru_cache(maxsize=1)
def lines():
    """各路線的車站，照行駛順序排：{路線: [地點名稱]}。支線併在主線後面。"""
    data = json.loads(METRO_FILE.read_text(encoding="utf-8"))
    at = {x[0]: x[2:] for x in data["stations"]}
    out = {}
    for code, name in LINE_NAMES.items():
        near = {x[0]: set() for x in data["stations"] if x[1].removesuffix("支線") == code}
        for line, a, b in data["links"]:
            if line.removesuffix("支線") == code:
                near[a].add(b)
                near[b].add(a)
        order, waiting = [], sorted(near, key=lambda x: (len(near[x]) != 1, x))[:1]
        while len(order) < len(near):
            here = waiting.pop() if waiting else next(x for x in near if x not in order)
            if here not in order:
                order.append(here)
                waiting += sorted(near[here] - set(order), key=lambda x: -np.hypot(*np.subtract(at[x], at[here])))      # 近的先走
        out[name] = [f"捷運{x if x.endswith('站') else x + '站'}" for x in order]
    return out


def short(place):
    """卡片上的名稱：「台大（國立臺灣大學）」→「台大」。"""
    return place.split("（")[0]


def commute(df, place):
    """每一間到目的地大約幾分鐘、怎麼去。沒有座標的為未知。目的地是捷運站時，多一欄 walk_to：走到那一站幾公尺。"""
    lat, lng = places()[place]
    names, stops, ride = network()
    out = pd.DataFrame({"commute": np.nan, "commute_how": None}, index=df.index)
    if place.startswith("捷運"):
        out["walk_to"] = np.nan
    known = df["lat"].notna() & df["lng"].notna()
    if not known.any():
        return out
    here, there = df[known], to_xy([lat], [lng])[0]
    xy = to_xy(here["lat"], here["lng"])
    meters = np.hypot(*(xy - there).T) * DETOUR
    direct = leg(meters)
    first = leg(np.hypot(*(xy[:, None] - stops[None]).transpose(2, 0, 1)) * DETOUR)
    # 最近的站已經沿實際道路算過，用那個數字；其他站不會比它更近
    walked = here["walk_m"].to_numpy(float)[:, None]
    same = here["walk_station"].fillna("").to_numpy()[:, None] == names[None]
    first = np.where(np.isnan(walked), first, np.where(same, leg(walked), np.maximum(first, leg(walked))))
    last = leg(np.hypot(*(stops - there).T) * DETOUR)
    if place.startswith("捷運"):
        last = np.where(names == station_name(place), 0, last)
    metro = (first + (ride + last).min(axis=1)[None]).min(axis=1)
    on_foot = np.minimum(metro, direct) == meters / SPEED
    if place.startswith("捷運"):
        # 最近的就是這一站時，用沿實際道路算好的距離
        to_it = (here["walk_station"].fillna("") == station_name(place)).to_numpy() & here["walk_m"].notna().to_numpy()
        out.loc[known, "walk_to"] = np.where(to_it, here["walk_m"].to_numpy(float), meters)
        on_foot |= to_it & (np.minimum(metro, direct) == here["walk_m"].to_numpy(float) / SPEED)
    out.loc[known, "commute"] = np.maximum(1, np.minimum(metro, direct).round())
    out.loc[known, "commute_how"] = np.where(on_foot, ON_FOOT, np.where(metro < direct, BY_METRO, BY_BUS))
    return out


if __name__ == "__main__":
    print("車站 {:,}、相鄰路段 {:,}".format(*build()))
