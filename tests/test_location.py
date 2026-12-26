"""地圖位置標錯的房源。"""

import pandas as pd

from rentwise import advise, location, recommend, risk, ui


def homes(*rows):
    return pd.DataFrame([dict(id=i, city=c, district=d, lat=lat, lng=lng) for i, (c, d, lat, lng) in enumerate(rows, 1)])


def test_finds_only_homes_far_outside_their_district():
    df = homes(("新北市", "板橋區", 25.0151, 121.5135),      # 寫板橋，位置在永和
               ("新北市", "板橋區", 25.0137, 121.4637), ("新北市", "永和區", 25.0151, 121.5135), ("新北市", "板橋區", None, None))
    assert location.misplaced(df).tolist() == [True, False, False, False]


def test_distance_outside_a_square():
    ring = [[25.0, 121.5], [25.0, 121.51], [25.01, 121.51], [25.01, 121.5]]
    inside, near = location.outside([25.005, 25.012], [121.505, 121.505], [ring])
    assert inside == 0 and 200 < near < 240


def test_wrong_location_is_said_and_not_recommended():
    f = {"misplaced": True, "walk_m": None, "walk_station": None}
    assert ui.walk_text(f) == location.WRONG
    found = risk.analyze("近捷運，採光好", "套房", {**f, "metro": None})
    assert any("地圖位置可能標錯" in x.title for x in found.findings)
    df = pd.DataFrame(dict(id=[1, 2], kind="雅房", social_housing=None, monthly=9000.0, deviation=0.0, misplaced=[True, False]))
    assert recommend.eligible(df, {"全部": (-.25,)})["id"].tolist() == [2]
