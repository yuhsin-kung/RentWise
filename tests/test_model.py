import numpy as np
import pandas as pd
import pytest

from rentwise import predict, train
from rentwise.features import make_features
from rentwise.paths import MODEL_FILE

BANDS = {"全部": [-.25, -.15, .2, .3], "雅房": [-.4, -.3, .3, .4]}


@pytest.mark.parametrize("rent,label", [
    (7000, 0), (8000, 1), (10000, 2), (12500, 3), (14000, 4)])
def test_rating(rent, label):
    assert predict.rate(rent, 10000, "獨立套房", BANDS) == predict.LABELS[label]


def test_rating_uses_kind_specific_band_and_handles_unknown():
    assert predict.rate(12500, 10000, "雅房", BANDS) == "接近預估行情"
    assert predict.rate(12500, np.nan, "雅房", BANDS) == predict.UNKNOWN


def test_range_matches_rating_and_handles_unknown():
    low, high = predict.rent_range(12000, "獨立套房", BANDS)
    assert (low, high) == (10200, 14400)
    assert {predict.rate(r, 12000, "獨立套房", BANDS) for r in (low, high)} == {"接近預估行情"}
    assert predict.rent_range(10000, "雅房", BANDS) == (7000, 13000)      # 各房型寬度不同
    assert predict.rent_range(np.nan, "雅房", BANDS) is None


def test_range_text_never_shows_a_single_number():
    assert predict.range_text(12000, "獨立套房", BANDS) == "預估行情約 10,200～14,400 元"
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
    train.out_of_fold(Spy, pd.DataFrame({"g": g}), np.ones(30), g)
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
