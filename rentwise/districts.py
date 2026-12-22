"""雙北 41 個行政區的界線，從 OpenStreetMap 取出並簡化，給租金地圖畫底色用。

    uv run python -m rentwise.districts     # 行政區界線很少變，通常不用重跑；產生 assets/map/districts.json

地圖：© OpenStreetMap contributors，ODbL
"""

import json

import numpy as np

from rentwise.paths import DISTRICTS_FILE, OSM_FILE
from rentwise.walk import to_xy

CITIES = {"臺北市": "台北市", "新北市": "新北市"}
TOLERANCE = 60          # 公尺；界線偏離不超過這個距離的點就省略


def simplify(points, tolerance=TOLERANCE):
    """Douglas–Peucker。以整條共用界線為單位簡化，相鄰兩區才不會出現縫隙。points：[(lat, lng)]"""
    xy, keep, todo = to_xy(*zip(*points)), np.zeros(len(points), bool), [(0, len(points) - 1)]
    keep[[0, -1]] = True
    while todo:
        a, b = todo.pop()
        if b - a < 2:
            continue
        line, rest = xy[b] - xy[a], xy[a + 1:b] - xy[a]
        length = np.hypot(*line)
        away = np.abs(line[0] * rest[:, 1] - line[1] * rest[:, 0]) / length if length else np.hypot(*rest.T)
        far = int(away.argmax())
        if away[far] > tolerance:
            middle = a + 1 + far
            keep[middle] = True
            todo += [(a, middle), (middle, b)]
    return [p for p, k in zip(points, keep) if k]


def rings(lines):
    """把一段一段的界線頭尾相接成封閉的圈。lines：[[(lat, lng)]]"""
    left, done = [list(x) for x in lines], []
    while left:
        ring = left.pop()
        while ring[0] != ring[-1]:
            for i, other in enumerate(left):
                if ring[-1] in (other[0], other[-1]):
                    ring += (other if other[0] == ring[-1] else other[::-1])[1:]
                    left.pop(i)
                    break
            else:
                break
        if ring[0] == ring[-1] and len(ring) > 3:
            done.append(ring)
    return sorted(done, key=len, reverse=True)


def assemble(towns, parents, lines):
    """只留雙北的區。towns：{編號: (區名, 界線編號)}；parents：{縣市: 底下的區編號}；lines：{界線編號: [(lat, lng)]}"""
    out = []
    for city, inside in parents.items():
        for number in inside & towns.keys():
            name, ways = towns[number]
            shape = rings([lines[w] for w in ways if w in lines])
            if shape:
                out.append({"city": city, "name": name, "rings": shape})
    return sorted(out, key=lambda x: (x["city"], x["name"]))


def build(source=OSM_FILE, target=DISTRICTS_FILE):
    """要把整份台灣地圖掃三遍，約 4 分鐘。"""
    import osmium   # 只有建圖時需要

    source = osmium.io.FileBuffer(source.read_bytes(), "osm.pbf")
    towns, parents, lines = {}, {}, {}
    for o in osmium.FileProcessor(source, osmium.osm.RELATION).with_filter(osmium.filter.KeyFilter("boundary")):
        name = o.tags.get("name:zh") or o.tags.get("name") or ""
        if o.tags.get("boundary") != "administrative":
            continue
        if name in CITIES:
            parents[CITIES[name]] = {m.ref for m in o.members if m.type == "r"}
        elif name.endswith("區"):
            towns[o.id] = name, [m.ref for m in o.members if m.type == "w" and m.role in ("outer", "")]
    need = {w for city in parents.values() for number in city & towns.keys() for w in towns[number][1]}
    for o in osmium.FileProcessor(source, osmium.osm.WAY).with_filter(osmium.filter.IdFilter(need)):
        lines[o.id] = [n.ref for n in o.nodes]
    wanted, places = {n for line in lines.values() for n in line}, {}
    for o in osmium.FileProcessor(source, osmium.osm.NODE).with_filter(osmium.filter.IdFilter(wanted)):
        places[o.id] = (round(o.lat, 5), round(o.lon, 5))
    lines = {k: simplify([places[n] for n in v]) for k, v in lines.items() if all(n in places for n in v)}
    save(assemble(towns, parents, lines), target)


def save(districts, target=DISTRICTS_FILE):
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(districts, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{len(districts)} 區，{target.stat().st_size / 1024:.0f} KB")


if __name__ == "__main__":
    build()
