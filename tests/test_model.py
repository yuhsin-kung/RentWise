import numpy as np
import pandas as pd
import pytest

from rentwise import predict, train, wording
from rentwise.features import make_features
from rentwise.paths import MODEL_FILE

BANDS = {"全部": [-.25, -.15, .2, .3], "雅房": [-.4, -.3, .3, .4]}


@pytest.mark.parametrize("rent,label", [
    (7000, 0), (8000, 1), (10000, 2), (12500, 3), (14000, 4)])
def test_rating(rent, label):
    assert predict.rate(rent, 10000, "獨立套房", BANDS) == predict.LABELS[label]


def test_rating_uses_kind_specific_band_and_handles_unknown():
    assert predict.rate(12500, 10000, "雅房", BANDS) == "接近預估租金"
    assert predict.rate(12500, np.nan, "雅房", BANDS) == predict.UNKNOWN


def test_range_matches_rating_and_handles_unknown():
    low, high = predict.rent_range(12000, "獨立套房", BANDS)
    assert (low, high) == (10200, 14400)
    assert {predict.rate(r, 12000, "獨立套房", BANDS) for r in (low, high)} == {"接近預估租金"}
    assert predict.rent_range(10000, "雅房", BANDS) == (7000, 13000)      # 各房型寬度不同
    assert predict.rent_range(np.nan, "雅房", BANDS) is None


def test_range_text_never_shows_a_single_number():
    assert predict.range_text(12000, "獨立套房", BANDS) == "預估租金約 10,200～14,400 元"
    assert predict.range_text(np.nan, "獨立套房", BANDS) == predict.UNKNOWN


def test_missing_columns_become_unknown():
    x = make_features(pd.DataFrame({"ping": [8.0], "district": ["士林區"]}), ["士林區"])
    assert x["dist_士林區"].iloc[0] == 1 and np.isnan(x["has_window"].iloc[0])


def test_out_of_fold_never_trains_on_same_building():
    seen = []

    class Spy:
        def fit(self, x, y):
            self.train = set(x["g"])
            return self

        def predict(self, x):
            seen.append(self.train & set(x["g"]))
            return np.zeros(len(x))

    g = pd.Series(np.repeat(np.arange(10), 3))
    x = pd.DataFrame({"g": g})
    train.out_of_fold(Spy, np.ones(30), train.make_folds(x, np.ones(30), g))
    assert len(seen) == 5 and not any(seen)


@pytest.mark.skipif(not MODEL_FILE.exists(), reason="尚未訓練模型")
def test_trained_model_gives_sane_rents():
    room = {"district": "士林區", "kind": "獨立套房", "building_type": "公寓", "total_floor": 5, "floor_no": 3,
            "lat": 25.093, "lng": 121.526}
    df = pd.DataFrame([{**room, "ping": 6}, {**room, "ping": 14}, {**room, "ping": 8, "district": "沒學過區"}])
    p = predict.predict_rent(predict.load_model(), df)
    assert 6000 < p[0] < p[1] < 45000 and np.isnan(p[2])


def test_services_details_and_location():
    extra = '{"裝潢程度": "中檔裝潢", "建物坪數": "16坪 (不含公設)", "隔間材料": "水泥", "租金": "99,999元/月"}'
    df = pd.DataFrame({"ping": [8.0, 8.0], "district": ["士林區"] * 2, "title": ["垃圾代收獨洗", "套房"], "extra": [extra, None],
                       "lat": [25.0478, None], "lng": [121.5170, None]})
    x = make_features(df, [])
    a, b = x.iloc[0], x.iloc[1]
    assert (a["service_trash"], a["service_own_washer"], a["decoration"], a["building_ratio"], a["wall_cement"]) == (1, 1, 2, 2, 1)
    assert a["km_taipei_main"] == 0 and a["km_nearest_hub"] == 0
    assert b["service_trash"] == 0 and np.isnan(b["decoration"]) and np.isnan(b["km_taipei_main"])
    # 「更多資訊」裡也有租金，絕對不能進到特徵
    changed = make_features(df.assign(extra=[extra.replace("99,999", "10"), None]), [])
    pd.testing.assert_frame_equal(x, changed)


def test_text_clues():
    x = make_features(pd.DataFrame({"ping": [8.0], "district": ["士林區"], "title": ["全新裝潢"], "description": [None]}), [])
    assert x["text_renovated"].iloc[0] == 1 and x["text_luxury"].iloc[0] == 0


def test_same_home_joins_reposts_but_not_neighbours():
    base = dict(district="士林區", road="文林路", kind="獨立套房", ping=8.0, total_floor=5, building_type="公寓", images="[]", description="")
    long = "採光很好的房間近捷運站生活機能方便房東人很好歡迎來看房" * 4
    df = pd.DataFrame([
        {**base, "lat": 25.09, "lng": 121.52},
        {**base, "lat": 25.0901, "lng": 121.52, "ping": 8.1},                          # 同一間，另一位仲介刊登
        {**base, "lat": 25.09, "lng": 121.52, "ping": 12.0},                           # 同棟的另一間
        {**base, "lat": 25.09, "lng": 121.52, "building_type": "電梯大樓"},              # 隔壁棟
        {**base, "lat": 25.2, "lng": 121.6, "images": '["a.jpg"]', "description": long + "1"},
        {**base, "lat": 25.3, "lng": 121.6, "images": '["a.jpg"]', "ping": 20.0},      # 同一張照片
        {**base, "lat": 25.4, "lng": 121.6, "description": long + "2"},                # 描述相同
        {**base, "lat": 25.5, "lng": 121.6, "description": long, "ping": 20.0},        # 罐頭描述，坪數不同
        {**base, "lat": None, "lng": None}, {**base, "lat": None, "lng": None}])
    g = train.same_home(df).tolist()
    assert g[0] == g[1] and g[4] == g[5] == g[6] and g[8] == g[9]
    assert len({g[0], g[2], g[3], g[4], g[7], g[8]}) == 6


def test_wording_learns_words_but_never_numbers():
    df = pd.DataFrame({"title": ["豪華裝潢", "老舊簡單"] * 40, "description": [f"租金{i}元" for i in range(80)], "ping": 8.0, "kind": "雅房", "district": "士林區"})
    rent = np.array([12000.0, 8000.0] * 40)
    model = wording.Wording(["士林區"]).fit(df, rent)
    dear, cheap = model.predict(df)[:2]
    assert dear > 0 > cheap
    changed = df.assign(description=[f"租金{i * 977}元" for i in range(80)])
    np.testing.assert_allclose(model.predict(changed), model.predict(df))


def test_clue_for_unseen_homes_ignores_their_rent():
    df = pd.DataFrame({"title": ["豪華裝潢", "老舊簡單"] * 20, "ping": 8.0, "kind": "雅房", "district": "士林區"})
    x, g, words = pd.DataFrame({"ping": df["ping"]}), pd.Series(range(40)), wording.count_words(df)
    y = np.array([12000.0, 8000.0] * 20)
    a, b = np.arange(30), np.arange(30, 40)
    other = y.copy()
    other[b] = 99_999
    one, two = (train.add_clue(x, df, v, g, ["士林區"], words, a, b) for v in (y, other))
    pd.testing.assert_frame_equal(one[0], two[0])
    pd.testing.assert_frame_equal(one[1], two[1])


def test_impossible_sizes_count_as_missing():
    x = make_features(pd.DataFrame({"ping": [6.0, 6.0], "baths": [114, 1], "extra": ['{"權狀坪數": "25749坪"}', '{"權狀坪數": "30坪"}']}), [])
    assert np.isnan(x["title_ping"].iloc[0]) and x["title_ping"].iloc[1] == 30
    assert np.isnan(x["baths"].iloc[0]) and x["baths"].iloc[1] == 1
