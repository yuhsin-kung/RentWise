import pandas as pd

from rentwise import similar

HOME = dict(id=0, kind="獨立套房", rent=12000, ping=8.0, lat=25.05, lng=121.52, walk_m=300, floor_no=3, has_elevator=1, is_rooftop_addition=0,
            is_basement=0, bedrooms=None, can_cook=0, can_pet=None, has_balcony=0, has_washer=1, female_only=None, is_outlier=0, is_duplicate=0,
            is_commercial=0, kind_conflict=None)


def homes(*changes):
    return pd.DataFrame([{**HOME, "id": i + 1, "lat": 25.05 + (i + 1) / 2000, "rent": 11000 + i * 500, **c} for i, c in enumerate(changes)])


def ids(*changes, **kw):
    return similar.find_similar(HOME, homes(*changes), **kw)["id"].tolist()


def test_only_comparable_homes():
    assert ids({}, {"kind": "雅房"}, {"is_duplicate": 1}, {"kind_conflict": "矛盾"}, {"ping": 14}, {"lat": 25.2}, {"id": 0}) == [1]


def test_closer_match_comes_first():
    assert ids({"has_elevator": 0, "lat": 25.051}, {"ping": 10, "lat": 25.051}, {"lat": 25.051, "lng": 121.521})[0] == 3


def test_one_building_does_not_fill_the_list():
    same = {"lat": 25.0501}
    assert len(ids(*[same] * 4, {})) == 3
    assert len(ids({**same, "rent": 9000}, {**same, "rent": 9000})) == 1      # 同棟同坪同價只留一間


def test_missing_position_gives_nothing():
    assert similar.find_similar({**HOME, "lat": None}, homes({})).empty


def test_conclusion():
    rows = homes({}, {}, {})
    assert similar.compare(HOME, rows).endswith("開價最低") is False
    assert similar.compare(HOME, rows).endswith("其中 2 間租金較低、1 間同價")
    assert similar.compare({**HOME, "rent": 5000}, rows).endswith("開價最低")
    assert "房源較少" in similar.compare(HOME, rows.head(2))


def test_differences_skip_unknown():
    assert similar.differences(HOME, {**HOME, "ping": 10.0, "walk_m": 900, "has_elevator": 0, "can_pet": 1}) == ["大 2 坪", "步行至捷運站多 7 分鐘", "無電梯"]
