"""租金預測與價格評價，供 App 使用。"""

import joblib
import numpy as np
import pandas as pd

from rentwise.features import make_features
from rentwise.paths import MODEL_FILE
from rentwise.social_housing import CONFIRMED
from rentwise.wording import COLUMN

LABELS = ["明顯低於預估租金", "低於預估租金", "接近預估租金", "高於預估租金", "明顯高於預估租金"]
UNKNOWN = "資料不足，無法判斷"
SOCIAL = "社會住宅，不比較預估租金"


def load_model(path=MODEL_FILE):
    return joblib.load(path)


def model_input(bundle, listings):
    """模型要的欄位。舊的模型檔（例如示範版）沒有文字線索，照樣能用。"""
    x = make_features(listings, bundle["districts"])
    if bundle.get("wording") is not None:
        x[COLUMN] = bundle["wording"].predict(listings)
    return x[bundle["columns"]]


def predict_rent(bundle, listings):
    """listings：DataFrame，欄位同 app.db 的 listings。缺少坪數或模型沒學過的行政區回傳 NaN。"""
    x = model_input(bundle, listings)
    p = np.exp(bundle["model"].predict(x))
    known = x["ping"].notna() & listings["district"].isin(bundle["districts"])
    return pd.Series(np.where(known, p.round(), np.nan), index=listings.index)


def rent_range(predicted, kind, bands):
    """預估租金的合理範圍，取到百元；約六成同房型房源的開價會落在裡面。

    和 rate() 用同一組門檻：落在範圍內就是「接近預估租金」。資料不足時回傳 None。
    """
    if pd.isna(predicted) or predicted <= 0:
        return None
    _, low, high, _ = bands.get(kind, bands["全部"])
    return tuple(int(round(predicted * (1 + edge), -2)) for edge in (low, high))


def range_text(predicted, kind, bands):
    """給使用者看的文字。只顯示範圍，不顯示單一預估值，免得被當成精準估價。"""
    limits = rent_range(predicted, kind, bands)
    return UNKNOWN if limits is None else f"預估租金約 {limits[0]:,}～{limits[1]:,} 元"


def deviation(rent, predicted):
    """租金偏差率 = (實際開價 - 模型預估) / 模型預估"""
    if pd.isna(rent) or pd.isna(predicted) or predicted <= 0:
        return None
    return rent / predicted - 1


def rate(rent, predicted, kind, bands, social=None):
    """依各房型的實際預測誤差分級；門檻由 train.py 算出。

    是否「接近」以 rent_range() 顯示的範圍為準，避免畫面上的範圍和評價互相矛盾。
    social：listings 的 social_housing；確定是社會住宅就不評價，便宜是因為有資格限制。
    """
    if social == CONFIRMED:
        return SOCIAL
    d, limits = deviation(rent, predicted), rent_range(predicted, kind, bands)
    if d is None:
        return UNKNOWN
    far_low, _, _, far_high = bands.get(kind, bands["全部"])
    if rent < limits[0]:
        return LABELS[0 if d <= far_low else 1]
    if rent > limits[1]:
        return LABELS[4 if d > far_high else 3]
    return LABELS[2]
