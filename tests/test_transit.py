"""通勤估算：不連網，只看數字合不合理。"""

import contextlib

import numpy as np
import pandas as pd
import pytest

from rentwise import transit, ui

NTU = "台大（國立臺灣大學）"


def homes(*rows):
    return pd.DataFrame(rows, columns=["lat", "lng", "walk_m", "walk_station"])


def test_every_line_is_connected():
    names, _, ride = transit.network()
    assert len(set(names)) > 130 and np.isfinite(ride).all()


@pytest.mark.parametrize("a,b,low,high", [("淡水", "台北車", 34, 46), ("頂埔", "南港展覽館", 44, 57), ("新店", "松山", 32, 44), ("動物園", "南港展覽館", 40, 54), ("台北車", "市政府", 10, 18)])
def test_ride_times_are_plausible(a, b, low, high):
    names, _, ride = transit.network()
    assert low <= ride[np.ix_(names == a, names == b)].min() <= high


def test_near_homes_walk_and_far_homes_ride():
    out = transit.commute(homes((25.0155, 121.5345, 60.0, "公館"), (25.1677, 121.4455, 100.0, "淡水"), (None, None, None, None)), NTU)
    assert out["commute_how"].tolist()[:2] == ["步行", "捷運"] and out["commute"][0] < 15 and 45 < out["commute"][1] < 90
    assert np.isnan(out["commute"][2])


def test_station_can_be_a_destination():
    out = transit.commute(homes((25.0143, 121.5343, 60.0, "公館")), "捷運公館站")
    assert out["commute"][0] <= 5


def test_a_farther_station_is_never_treated_as_nearer():
    """最近的站要走 1,100 公尺時，其他站不能算得比它近。"""
    slow = transit.commute(homes((25.0143, 121.5343, 1100.0, "公館")), "捷運台北車站")["commute"][0]
    fast = transit.commute(homes((25.0143, 121.5343, 60.0, "公館")), "捷運台北車站")["commute"][0]
    assert slow >= fast + 10


def test_all_places_are_in_the_area():
    for name, (lat, lng) in transit.places().items():
        assert 24.8 < lat < 25.35 and 121.2 < lng < 121.8, name
    assert transit.short(NTU) == "台大" and transit.short("捷運公館站") == "捷運公館站"


def test_missing_coordinates_do_not_crash():
    assert transit.commute(homes((None, None, None, None)), NTU)["commute"].isna().all()


def test_very_long_trips_are_not_given_false_precision():
    f = {"commute": 235.0, "commute_how": "公車或 YouBike", "commute_to": "台大"}
    assert ui.commute_text(f) == "到台大超過 2 小時" and ui.commute_text({}) == ""


def test_every_station_is_on_a_line_in_travel_order():
    lines = transit.lines()
    stops = {x for v in lines.values() for x in v}
    assert stops == set(transit.places()) - set(transit.SCHOOLS) and len(transit.popular()) == 8
    blue = lines["板南線"]
    assert {blue[0], blue[-1]} == {"捷運南港展覽館站", "捷運頂埔站"} and abs(blue.index("捷運板橋站") - blue.index("捷運府中站")) == 1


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


def test_map_file_becomes_metro_lines(tmp_path):
    import json
    stop = lambda lat, name: (lat, 121.53, {"name": name})
    nodes = {1: stop(25.03, "捷運甲站"), 2: stop(25.04, "乙"), 3: stop(25.05, "丙站"), 4: stop(26.5, "範圍外")}
    route = [([("n", n, "stop") for n in (1, 2, 3, 4)], {"type": "route", "route": "subway", "ref": "R"}), ([("n", 1, "stop")], {"type": "route", "route": "bus", "ref": "9"})]
    made = tmp_path / "out" / "metro.json"
    stations, links = transit.build(draw(tmp_path, nodes, (), route), made)
    data = json.loads(made.read_text(encoding="utf-8"))
    assert (stations, links) == (3, 2) and {x[0] for x in data["stations"]} == {"甲", "乙", "丙"} and all(x[1] == "R" for x in data["stations"])
