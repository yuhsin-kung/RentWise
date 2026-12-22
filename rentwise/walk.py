"""步行到最近捷運出口的路程，用 OpenStreetMap 在本機計算，不把房源位置傳出去。

    uv run python -m rentwise.walk     # 地圖更新後才需要重跑，產生 data/walk_network.npz

地圖：https://download.geofabrik.de/asia/taiwan.html（© OpenStreetMap contributors，ODbL）
"""

import re

import numpy as np
import pandas as pd
from scipy.sparse import bmat, coo_matrix
from scipy.sparse.csgraph import connected_components, dijkstra
from scipy.spatial import cKDTree

from rentwise.paths import OSM_FILE, WALK_FILE

BOX = (121.25, 24.80, 122.05, 25.32)      # 雙北與鄰近車站：西、南、東、北
SPEED = 80                                # 公尺／分鐘，一般步行速度
NOT_METRO = {"烏來", "瀑布"}                # 地圖把觀光台車也標成車站
MAX_SNAP = 250                            # 離最近的路超過這個距離，視為座標有問題
# 地圖常有和旁邊馬路沒接上的小路，只對最近的一點會繞一大圈，所以附近的路口都試，取最短的
REACH = 50                                # 比最近的路口再遠這麼多公尺以內，都算「附近」
NEARBY = 60                               # 最多試幾個路口
OFF_ROAD = 1.4                            # 離開道路的直線距離乘上這個倍數，代表實際要繞的路
NO_WALK = {"motorway", "motorway_link", "trunk_link", "construction", "proposed", "raceway", "bus_guideway",
           "platform", "corridor", "elevator", "rest_area", "services", "abandoned", "razed"}


def to_xy(lat, lng):
    """經緯度轉成公尺平面座標；雙北範圍內誤差可忽略。"""
    return np.column_stack([(np.asarray(lng, float) - 121.5) * 100_850, (np.asarray(lat, float) - 25.05) * 110_780])


def walkable(tags):
    if tags.get("highway") in NO_WALK or tags.get("area") == "yes":
        return False
    foot = tags.get("foot")
    if foot in ("no", "private", "use_sidepath"):
        return False
    return foot in ("yes", "designated", "permissive") or tags.get("access") not in ("no", "private")


def build(source=OSM_FILE, target=WALK_FILE):
    """從地圖取出可步行的路與捷運出口。"""
    import osmium   # 只有建圖時需要

    # osmium 在 Windows 打不開含中文的路徑，所以由 Python 讀入
    source = osmium.io.FileBuffer(source.read_bytes(), "osm.pbf")
    west, south, east, north = BOX
    inside = lambda lon, lat: west <= lon <= east and south <= lat <= north
    nodes, coords, edges, entrances, stations = {}, [], [], [], []

    for o in osmium.FileProcessor(source, osmium.osm.NODE).with_filter(osmium.filter.KeyFilter("railway")):
        kind = o.tags.get("railway")
        if kind in ("subway_entrance", "station", "stop", "halt", "tram_stop") and inside(o.lon, o.lat):
            row = (o.lat, o.lon, o.tags.get("name:zh") or o.tags.get("name") or "", o.tags.get("ref") or "")
            if kind == "subway_entrance":
                entrances.append(row)
            elif {o.tags.get("station"), o.tags.get("subway"), o.tags.get("light_rail")} & {"subway", "light_rail", "yes"} \
                    or kind == "tram_stop":
                stations.append(row)

    ways = osmium.FileProcessor(source, osmium.osm.NODE | osmium.osm.WAY).with_locations() \
        .with_filter(osmium.filter.EntityFilter(osmium.osm.WAY)).with_filter(osmium.filter.KeyFilter("highway"))
    for way in ways:
        if not walkable(way.tags):
            continue
        previous = None
        for n in way.nodes:
            if not n.location.valid() or not inside(n.lon, n.lat):
                previous = None
                continue
            i = nodes.setdefault(n.ref, len(nodes))
            if i == len(coords):
                coords.append((n.lat, n.lon))
            if previous is not None and previous != i:
                edges.append((previous, i))
            previous = i

    coords, edges = np.array(coords), np.array(edges, dtype=np.int32)
    split = lambda rows: (np.array([r[:2] for r in rows], float).reshape(-1, 2), np.array([r[2] for r in rows]), np.array([r[3] for r in rows]))
    e_pos, e_name, e_ref = split(entrances)
    s_pos, s_name, _ = split(stations)
    target.parent.mkdir(exist_ok=True)
    np.savez_compressed(target, coords=coords, edges=edges, entrance_pos=e_pos, entrance_name=e_name, entrance_ref=e_ref,
                        station_pos=s_pos, station_name=s_name)
    return len(coords), len(edges), len(entrances), len(stations)


def station_name(name):
    """「捷運中山站」→「中山」，讓不同寫法的同一站能對上。"""
    name = re.sub(r"[(（].*?[)）]|\s|捷運", "", name or "")
    return re.sub(r"站$", "", name)


class WalkMap:
    def __init__(self, path=WALK_FILE):
        z = np.load(path)
        xy = to_xy(z["coords"][:, 0], z["coords"][:, 1])
        a, b = z["edges"].T
        length = np.maximum(np.hypot(*(xy[a] - xy[b]).T), .01)
        graph = coo_matrix((length, (a, b)), shape=(len(xy),) * 2).tocsr()
        # 同一段路被畫兩次時 coo 會把長度相加，重新填回正確長度
        rows = np.repeat(np.arange(len(xy)), np.diff(graph.indptr))
        graph.data = np.maximum(np.hypot(*(xy[rows] - xy[graph.indices]).T), .01)
        # 只留最大的連通路網，避免對到孤立的小路
        _, part = connected_components(graph, directed=False)
        self.main = np.flatnonzero(part == np.bincount(part).argmax())
        self.tree = cKDTree(xy[self.main])
        self.set_exits(z, graph)

    def set_exits(self, z, graph):
        """每個出口配上最近的車站名；沒有標出口的車站，用車站位置代替。"""
        names = np.array([station_name(n) for n in z["station_name"]])
        real = (names != "") & ~np.isin(names, list(NOT_METRO))
        s_xy, names = to_xy(*z["station_pos"].T)[real], names[real]
        e_xy = to_xy(*z["entrance_pos"].T)
        near, which = cKDTree(s_xy).query(e_xy)
        keep = near < 500
        without = ~np.isin(names, names[which[keep]])
        exit_xy = np.vstack([e_xy[keep], s_xy[without]])
        self.exit_station = np.concatenate([names[which[keep]], names[without]])
        self.exit_ref = np.concatenate([z["entrance_ref"][keep], np.full(without.sum(), "")])
        # 每個出口當成一個點，單向連到附近的路口，避免把出口當成穿越馬路的捷徑；再一次算出「每個路口到最近出口」
        node, cost = self.nearby(exit_xy)
        row, column = np.nonzero(np.isfinite(cost))
        streets = graph.maximum(graph.T)
        links = coo_matrix((np.maximum(cost[row, column], .01), (row, node[row, column])), shape=(len(exit_xy), graph.shape[0]))
        whole = bmat([[streets, None], [links, coo_matrix((len(exit_xy),) * 2)]], format="csr")
        self.dist, _, origin = dijkstra(whole, indices=graph.shape[0] + np.arange(len(exit_xy)), min_only=True, return_predecessors=True)
        self.exit_at = origin - graph.shape[0]

    def nearby(self, xy):
        """每個位置附近的路口，以及走到那裡的估計距離；太遠的為 inf。"""
        gap, at = self.tree.query(xy, k=min(NEARBY, len(self.main)))
        gap, at = gap.reshape(len(xy), -1), at.reshape(len(xy), -1)
        return self.main[at], np.where((gap <= gap[:, :1] + REACH) & (gap[:, :1] <= MAX_SNAP), gap * OFF_ROAD, np.inf)

    def nearest(self, lat, lng):
        """回傳每個位置的步行公尺數、車站與出口。座標缺漏或離路太遠時為未知。"""
        lat, lng = np.asarray(lat, float), np.asarray(lng, float)
        out = pd.DataFrame({"walk_m": np.full(len(lat), np.nan), "walk_station": None, "walk_exit": None})
        ok = np.flatnonzero(np.isfinite(lat) & np.isfinite(lng))
        if not len(ok):
            return out
        node, cost = self.nearby(to_xy(lat[ok], lng[ok]))
        total = cost + self.dist[node]
        best = total.argmin(axis=1)
        pick = np.arange(len(ok))
        node, total = node[pick, best], total[pick, best]
        good = np.isfinite(total)
        ok, exits = ok[good], self.exit_at[node[good]]
        out.loc[ok, "walk_m"] = total[good].round()
        out.loc[ok, "walk_station"] = self.exit_station[exits]
        out.loc[ok, "walk_exit"] = [r or None for r in self.exit_ref[exits]]
        return out


if __name__ == "__main__":
    print("路口 {:,}、路段 {:,}、捷運出口 {:,}、車站 {:,}".format(*build()))
