import contextlib

import numpy as np
import pytest

from rentwise import walk


def pos(x, y):
    """公尺座標 → 緯度、經度。"""
    return 25.05 + y / 110_780, 121.5 + x / 100_850


@pytest.fixture
def town(tmp_path):
    """河的兩岸：直線 100 公尺，但要繞 500 公尺外的橋。出口在北岸，另有一段不相連的小路。"""
    points = [(0, 0), (500, 0), (500, 100), (0, 100), (0, 101), (3000, 0), (3000, 50)]
    np.savez(tmp_path / "w.npz", coords=np.array([pos(*p) for p in points]),
             edges=np.array([(0, 1), (1, 2), (2, 3), (3, 4), (0, 1), (5, 6)]),   # (0,1) 重複，長度不能加倍
             entrance_pos=np.array([pos(0, 101)]), entrance_name=np.array([""]), entrance_ref=np.array(["4"]),
             station_pos=np.array([pos(20, 120)]), station_name=np.array(["捷運中山站"]))
    return walk.WalkMap(tmp_path / "w.npz")


def test_walks_around_the_river(town):
    r = town.nearest([pos(0, 0)[0]], [pos(0, 0)[1]]).iloc[0]
    assert r["walk_m"] == pytest.approx(1101, abs=3)
    assert (r["walk_station"], r["walk_exit"]) == ("中山", "4")


def test_unknown_when_position_is_missing_or_far_from_roads(town):
    lat, lng = zip(pos(9000, 9000), (np.nan, np.nan), pos(0, 100))
    assert town.nearest(lat, lng)["walk_m"].isna().tolist() == [True, True, False]


@pytest.mark.parametrize("name,expected", [
    ("捷運中山站", "中山"), ("府中捷運站", "府中"), ("中山國小站", "中山國小"), ("台北車站", "台北車"), ("東門站 (信義線)", "東門"), ("", "")])
def test_station_name(name, expected):
    assert walk.station_name(name) == expected


@pytest.mark.parametrize("tags,expected", [
    ({"highway": "residential"}, True), ({"highway": "motorway"}, False), ({"highway": "service", "access": "private"}, False),
    ({"highway": "service", "access": "private", "foot": "yes"}, True), ({"highway": "footway", "foot": "no"}, False)])
def test_walkable(tags, expected):
    assert walk.walkable(tags) == expected


def test_isolated_path_nearby_does_not_cause_a_detour(tmp_path):
    """房子旁邊的步道只在很遠的地方接上馬路，但馬路就在 30 公尺外。"""
    points = [(0, 0), (300, 0), (0, 30), (0, 9000), (300, 9000)]
    np.savez(tmp_path / "w.npz", coords=np.array([pos(*p) for p in points]), edges=np.array([(0, 1), (2, 3), (3, 4), (4, 1)]),
             entrance_pos=np.array([pos(300, 0)]), entrance_name=np.array([""]), entrance_ref=np.array(["1"]),
             station_pos=np.array([pos(300, 10)]), station_name=np.array(["中山站"]))
    r = walk.WalkMap(tmp_path / "w.npz").nearest([pos(0, 28)[0]], [pos(0, 28)[1]]).iloc[0]
    assert 300 < r["walk_m"] < 360


def draw(path, nodes, ways=(), relations=()):
    """寫一張很小的地圖檔。"""
    import osmium
    path = path / "中文 資料夾"          # 網站可能放在這種路徑，一定要讀得到
    path.mkdir()
    small = tmp_file(path)
    # 地圖套件自己開不了中文路徑，所以先換到那個資料夾，只給它檔名
    with contextlib.chdir(path), osmium.SimpleWriter(small.name) as out:
        for i, (lat, lon, tags) in nodes.items():
            out.add_node(osmium.osm.mutable.Node(id=i, location=(lon, lat), tags=tags))
        for i, (refs, tags) in enumerate(ways, 1):
            out.add_way(osmium.osm.mutable.Way(id=i, nodes=refs, tags=tags))
        for i, (members, tags) in enumerate(relations, 1):
            out.add_relation(osmium.osm.mutable.Relation(id=i, members=members, tags=tags))
    return small


def tmp_file(folder):
    return folder / "town.osm.pbf"


def test_map_file_becomes_a_walkable_network(tmp_path):
    nodes = {1: (25.030, 121.530, {}), 2: (25.031, 121.530, {}), 3: (25.032, 121.530, {}), 4: (26.5, 121.530, {}),
             5: (25.0321, 121.530, {"railway": "subway_entrance", "ref": "3"}), 6: (25.0325, 121.530, {"railway": "station", "station": "subway", "name": "捷運測試站"}),
             7: (25.030, 121.531, {"railway": "station", "name": "火車站"})}
    ways = [([1, 2, 3], {"highway": "residential"}), ([1, 3], {"highway": "motorway"}), ([3, 4], {"highway": "footway"})]
    made = tmp_path / "out" / "walk.npz"
    assert walk.build(draw(tmp_path, nodes, ways), made) == (3, 2, 1, 1)          # 高速公路、範圍外的點和火車站都不算
    here = walk.WalkMap(made).nearest([25.030], [121.530]).iloc[0]
    assert here["walk_station"] == "測試" and here["walk_exit"] == "3" and 200 < here["walk_m"] < 270
