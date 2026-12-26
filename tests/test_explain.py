import numpy as np
import pandas as pd
import pytest

from rentwise import explain, predict, wording
from rentwise.features import make_features
from rentwise.paths import MODEL_FILE


def test_every_feature_belongs_to_one_group():
    x = make_features(pd.DataFrame({"ping": [8.0], "district": ["士林區"]}), ["士林區"])
    for column in [*x.columns, wording.COLUMN]:
        hits = [g for g, members in explain.GROUPS.items()
                if any(column == m or (m.endswith("*") and column.startswith(m[:-1])) for m in members)]
        assert len(hits) == 1, (column, hits)


def test_other_models_have_no_reasons():
    assert explain.contributions(object(), pd.DataFrame({"ping": [1.0]})) is None
    assert explain.price_reasons({"districts": ["士林區"]}, {"kind": "雅房", "district": "士林區", "ping": 5}) == (None, [])


def test_reason_text():
    r = {"類別": "捷運距離", "影響": -.081, "方向": "拉低", "依據": "走到中山站約 20 分鐘"}
    assert explain.reason_text(r) == "捷運距離（走到中山站約 20 分鐘）：拉低預估約 8%"


def test_equipment_lists_what_is_missing_when_it_lowers_the_price():
    row = {"has_ac": 1, "has_bed": 1, "has_washer": 0, "has_balcony": None}
    assert explain._facts("裝潢與設備", row, up=True) == "有冷氣、床"
    assert explain._facts("裝潢與設備", row, up=False) == "未列出洗衣機"


ROOM = {"district": "士林區", "kind": "獨立套房", "building_type": "公寓", "total_floor": 5, "floor_no": 3, "floor": "3F", "ping": 8,
        "lat": 25.093, "lng": 121.526, "walk_m": 300, "walk_station": "士林", "has_elevator": 0}


@pytest.mark.skipif(not MODEL_FILE.exists(), reason="尚未訓練模型")
def test_bigger_room_is_explained_by_size():
    bundle = predict.load_model()
    effect = lambda ping: {r["類別"]: r["影響"] for r in explain.price_reasons(bundle, {**ROOM, "ping": ping}, 99)[1]}.get("坪數與格局", 0)
    assert effect(5) < 0 < effect(14)
    peers, reasons = explain.price_reasons(bundle, ROOM)
    assert peers == "士林區的獨立套房" and not {r["類別"] for r in reasons} & explain.HIDDEN
    assert explain.price_reasons(bundle, {**ROOM, "district": "沒學過區"}) == (None, [])


@pytest.mark.skipif(not MODEL_FILE.exists(), reason="尚未訓練模型")
def test_reasons_add_up_to_the_prediction():
    bundle = predict.load_model()
    x = predict.model_input(bundle, pd.DataFrame([ROOM, {**ROOM, "ping": 12}]))
    parts, p = explain.contributions(bundle["model"], x), bundle["model"].predict(x)
    assert parts.sum(axis=1).diff().iloc[1] == pytest.approx(float(np.diff(p)[0]), abs=1e-3)
