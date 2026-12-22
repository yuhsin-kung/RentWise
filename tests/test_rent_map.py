import json

import pandas as pd

from rentwise import districts, rent_map
from rentwise.social_housing import CONFIRMED


def frame(rows):
    base = dict(id=0, city="台北市", district="大安區", kind="獨立套房", rent=10000, social_housing=None, after_subsidy=False, lat=25.03, lng=121.54,
                below_market=False, above_market=False)
    return pd.DataFrame([{**base, "id": i, **r} for i, r in enumerate(rows)])


def test_median_uses_one_kind_and_skips_what_cannot_be_compared():
    df = frame([{"rent": 10000}] * 5 + [{"rent": 90000, "kind": "整層住家"}] * 5 + [{"rent": 1000, "social_housing": CONFIRMED}] * 9 + [{"rent": 1000, "after_subsidy": True}] * 9)
    stats = rent_map.district_stats(df, "獨立套房")
    assert stats["median"].tolist() == [10000] and stats["total"].tolist() == [5]


def test_too_few_listings_have_no_price():
    df = frame([{}] * (rent_map.ENOUGH - 1))
    stats = rent_map.district_stats(df, "獨立套房")
    assert stats.empty and rent_map.legend(stats) == []
    area = next(a for a in rent_map.payload(df, stats)["areas"] if a["name"] == "大安區")
    assert area["count"] == rent_map.ENOUGH - 1 and area["median"] is None and area["step"] is None


def test_steps_go_from_cheap_to_expensive():
    names = ["大安區", "中山區", "信義區", "士林區", "北投區", "文山區"]
    df = frame([{"district": n, "rent": 10000 + 1000 * i} for i, n in enumerate(names) for _ in range(5)])
    stats = rent_map.district_stats(df, "獨立套房")
    assert stats["district"].tolist() == names and stats["step"].is_monotonic_increasing
    assert set(stats["step"]) == set(range(rent_map.STEPS)) and rent_map.legend(stats)[0][1] == 10000


def test_payload_is_plain_json_and_skips_missing_places():
    df = frame([{"below_market": True}, {"above_market": True}, {}, {"lat": None, "lng": None}])
    data = json.loads(json.dumps(rent_map.payload(df, rent_map.district_stats(df, "獨立套房"), ["大安區"])))
    assert [x[4] for x in data["points"]] == [1, 2, 0] and data["focus"] == ["大安區"]
    assert "1 間房源缺少座標" in rent_map.explain("獨立套房", 1) and "缺少座標" not in rent_map.explain("獨立套房", 0)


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
