import json

import pandas as pd

from rentwise import districts, rent_map, transit
from rentwise.social_housing import CONFIRMED


def frame(rows):
    base = dict(id=0, city="台北市", district="大安區", kind="獨立套房", rent=10000, social_housing=None, after_subsidy=False, lat=25.03, lng=121.54,
                below_market=False, above_market=False, predicted_rent=10000)
    return pd.DataFrame([{**base, "id": i, **r} for i, r in enumerate(rows)])


def test_points_are_coloured_against_similar_homes_and_skip_missing_places():
    df = frame([{"below_market": True}, {"above_market": True}, {}, {"predicted_rent": None}, {"social_housing": CONFIRMED}, {"after_subsidy": True}, {"lat": None, "lng": None}])
    data = json.loads(json.dumps(rent_map.payload(df, None, ["大安區"])))
    assert [x[4] for x in data["points"]] == [1, 2, 0, 3, 3, 3] and data["center"] is None and [a["name"] for a in data["areas"]] == ["大安區"]
    assert "1 間房源因缺少座標" in rent_map.explain(None, 1) and "缺少座標" not in rent_map.explain(None, 0) and "直線距離" not in rent_map.explain(None, 0)


def test_radius_matches_the_distance_and_the_commute_estimate():
    place = "台大（國立臺灣大學）"
    data = rent_map.payload(frame([{}]), place)
    lat, lng = data["center"]["at"]
    assert data["center"]["name"] == "台大" and not data["areas"] and "直線距離" in rent_map.explain(place, 0) and data["center"]["rings"] == [["1.5 公里", 1500]]
    assert rent_map.far(1.5) == "步行約 25 分鐘" and rent_map.far(5) == "公車或騎車約 35 分鐘"
    for minutes, meters in [(5, 300), (10, 590)]:
        edge = pd.DataFrame({"lat": [lat - meters / 111320], "lng": [lng], "walk_m": [None], "walk_station": [None]})
        assert abs(transit.commute(edge, place)["commute"][0] - minutes) <= 1 and abs(rent_map.away(edge, place)[0] * 1000 - meters) < 10
    assert not (rent_map.away(frame([{"lat": None, "lng": None}]), place) <= 5).any()


def test_map_marks_every_station_except_the_centre():
    stations = rent_map.payload(frame([{}]), "捷運公館站")["stations"]
    names = [x[0] for x in stations]
    assert "台電大樓站" in names and "公館站" not in names and len(names) == len(set(names)) > 100
    assert len(rent_map.payload(frame([{}]), None, ["大安區"])["stations"]) == len(stations) + 1


def test_all_41_districts_are_closed_shapes():
    shapes = rent_map.shapes()
    assert len({(s["city"], s["name"]) for s in shapes}) == 41 and sum(s["city"] == "台北市" for s in shapes) == 12
    assert all(ring[0] == ring[-1] for s in shapes for ring in s["rings"])


def test_simplify_drops_small_wiggles_only():
    line = [(25.0, 121.5), (25.0001, 121.51), (25.0, 121.52), (25.02, 121.53), (25.0, 121.54)]
    assert districts.simplify(line) == [line[0], line[2], line[3], line[4]]


def test_rings_join_pieces_in_any_direction():
    a, b, c = (0, 0), (0, 1), (1, 1)
    assert len(districts.rings([[a, b], [c, b], [c, a]])) == 1
    assert districts.rings([[a, b], [b, c]]) == []


def test_assemble_keeps_only_listed_towns():
    square = [(0, 0), (0, 1), (1, 1), (0, 0)]
    out = districts.assemble({1: ("大安區", [9]), 2: ("東區", [9])}, {"台北市": {1}}, {9: square})
    assert [(x["city"], x["name"]) for x in out] == [("台北市", "大安區")]


def test_around_marks_the_home_the_station_and_the_school():
    f = dict(lat=25.014, lng=121.527, walk_station="台電大樓", walk_m=800.0, commute=16.0, commute_how="公車或 YouBike")
    school = next(x for x in rent_map.transit.SCHOOLS if x.startswith("台大（"))
    marks = rent_map.around(f, school)
    assert [(x["kind"], x["name"], x["note"]) for x in marks] == [("this", "這間", ""), ("stop", "台電大樓站", "步行 10 分鐘"), ("goal", "台大", "約 16 分鐘")]
    assert [x["kind"] for x in rent_map.around(f, "捷運台電大樓站")] == ["this", "stop"]           # 目的地就是最近的站，不標兩次
    assert [x["kind"] for x in rent_map.around({**f, "walk_station": None, "walk_m": None})] == ["this"]
    assert rent_map.around({**f, "misplaced": True}) == rent_map.around({**f, "lat": None}) == []
