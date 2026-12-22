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
