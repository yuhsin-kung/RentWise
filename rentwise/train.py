"""訓練並比較租金預測模型。

    uv run python -m rentwise.train

- 預測對象是 591「刊登租金」，不是成交價；訓練時取對數，避免豪宅主導誤差。
- 同一間（包含重複刊登）的房源只會落在訓練集或測試集其中一邊，避免洩漏。
- 模型由訓練集的交叉驗證選出，測試集只在最後用一次。
- 每間房源的預估租金都來自「沒看過它」的模型（out-of-fold），分級門檻也由此誤差決定。
"""

import json
import re
import sqlite3
import warnings
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime

import joblib
import numpy as np
import pandas as pd
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree
from sklearn.ensemble import RandomForestRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, r2_score, root_mean_squared_error
from sklearn.model_selection import GroupKFold, GroupShuffleSplit
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import XGBRegressor

from rentwise.clean import replace_table
from rentwise.explain import peer_averages
from rentwise.features import make_features
from rentwise.paths import APP_DB, MODEL_DIR, MODEL_FILE, REPORT_FILE
from rentwise.predict import rent_range
from rentwise.social_housing import CONFIRMED
from rentwise.wording import COLUMN, Wording, count_words, unseen

MAX_RENT = 150_000   # 超過的多為豪宅，不是學生租屋的範圍
SEED = 591
AT_ONCE, THREADS = 3, 6      # 同時跑幾折、每折幾條執行緒


def xgb_device():
    """能用 CUDA 就用，否則用 CPU。XGBoost 找不到顯示卡時不會報錯，所以要看它實際用了什麼。"""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            probe = XGBRegressor(device="cuda", n_estimators=1).fit(np.zeros((4, 1)), np.arange(4.0))
        used = json.loads(probe.get_booster().save_config())["learner"]["generic_param"]["device"]
        return "cuda" if used.startswith("cuda") else "cpu"
    except Exception:
        return "cpu"


def candidates(device):
    return {
        "Linear Regression": lambda: make_pipeline(
            SimpleImputer(strategy="median", keep_empty_features=True), StandardScaler(), LinearRegression()),
        "Random Forest": lambda: make_pipeline(
            SimpleImputer(strategy="median", keep_empty_features=True),
            RandomForestRegressor(300, min_samples_leaf=2, max_features=0.4, n_jobs=THREADS, random_state=SEED)),
        "XGBoost": lambda: XGBRegressor(
            n_estimators=1500, learning_rate=0.02, grow_policy="lossguide", max_depth=0, max_leaves=127, min_child_weight=8, subsample=0.8,
            colsample_bytree=0.25, reg_lambda=5, random_state=SEED, device=device, n_jobs=THREADS),
    }


def evaluate(y, p):
    error = np.abs(p / y - 1)
    return {
        "MAE": round(float(mean_absolute_error(y, p))), "RMSE": round(float(root_mean_squared_error(y, p))),
        "R2": round(float(r2_score(y, p)), 3), "誤差中位數%": round(float(np.median(error) * 100), 1),
        "誤差20%內": round(float((error <= .2).mean()), 3), "筆數": int(len(y)),
    }


def same_home(df):
    """同一間（含不同仲介重複刊登）算一組，訓練與測試不能各拿一半，否則等於抄答案。

    同一間：40 公尺內、總樓層和建物型態相同、坪數差不到 3%；或同區用了同一張照片；或同區同坪數而描述相同。
    同棟但坪數不同的是別間，可以參考：使用者看房時，這些資料本來就在資料庫裡。
    """
    df = df.reset_index(drop=True)
    column = lambda c: df[c] if c in df else pd.Series(None, df.index, dtype=object)
    placed = df["lat"].notna() & df["lng"].notna()
    building = (df["total_floor"].astype(str) + df["building_type"].astype(str)).to_numpy()
    first, pairs = {}, []
    rows = zip(placed, column("images"), column("description"), df["district"], df["road"], building, df["ping"].round())
    for i, (located, images, words, district, road, house, ping) in enumerate(rows):
        keys = [("self", i)] + [("photo", u, district) for u in (json.loads(images) if isinstance(images, str) and images else [])]
        words = re.sub(r"[\W_\d]+", "", words if isinstance(words, str) else "")[:300]
        if len(words) > 60:
            keys.append(("words", words, district, ping))
        if not located:
            keys.append(("road", district, road, house, ping))
        pairs += [(first.setdefault(k, i), i) for k in keys]
    spots = np.flatnonzero(placed)
    if len(spots):
        near = spots[cKDTree(np.c_[df["lat"] * 111_000, df["lng"] * 100_800][spots]).query_pairs(40, output_type="ndarray")]
        size = np.log(df["ping"].to_numpy(float))
        a, b = near.T
        pairs += near[(building[a] == building[b]) & (np.abs(size[a] - size[b]) < .03)].tolist()
    a, b = np.array(pairs).T
    return pd.Series(connected_components(coo_matrix((np.ones(len(a)), (a, b)), (len(df),) * 2), directed=False)[1])


def add_clue(x, df, y, groups, districts, words, a, b):
    """替 a（訓練）和 b（沒看過的）加上文字線索；b 的租金完全不會用到。"""
    train, test = x.iloc[a].copy(), x.iloc[b].copy()
    train[COLUMN] = unseen(df.iloc[a], y[a], groups.iloc[a], districts, words[a])
    test[COLUMN] = Wording(districts).fit(df.iloc[a], y[a], words[a]).predict(None, words[b])
    return train, test


def make_folds(x, y, groups, clue=lambda a, b: None, folds=5):
    """切好每一折並先算好文字線索，讓幾種模型共用。"""
    one = lambda ab: (*ab, *(clue(*ab) or (x.iloc[ab[0]], x.iloc[ab[1]])))
    with ThreadPoolExecutor(AT_ONCE) as pool:
        return list(pool.map(one, GroupKFold(folds).split(x, y, groups)))


def out_of_fold(make, y, folds):
    """每一筆都由沒看過同一間的模型預測。"""
    p = np.zeros(len(y))

    def one(fold):
        a, b, train, test = fold
        p[b] = np.exp(make().fit(train, np.log(y[a])).predict(test))

    with ThreadPoolExecutor(AT_ONCE) as pool:
        list(pool.map(one, folds))
    return p


def baseline(train, test):
    """基準：同區同房型的每坪租金中位數 × 坪數。"""
    table = train.groupby(["district", "kind"])["price_per_ping"].median()
    fallback = train.groupby("kind")["price_per_ping"].median()
    unit = [table.get((d, k), fallback[k]) for d, k in zip(test["district"], test["kind"])]
    return np.array(unit) * test["ping"].to_numpy()


def price_bands(df, predicted):
    """依房型用實際誤差的分位數當門檻：中間 60% 視為接近行情，最外側各 10% 才標為明顯偏離。"""
    ratio = df["rent"].to_numpy() / predicted - 1
    bands = {}
    for name, mask in [("全部", np.ones(len(df), bool)), *((k, (df["kind"] == k).to_numpy()) for k in df["kind"].unique())]:
        if mask.sum() >= 50:
            bands[name] = [round(float(q), 3) for q in np.quantile(ratio[mask], [.1, .2, .8, .9])]
    return bands


def usable(df):
    """可以訓練、也可以給預估的房源。確定是社會住宅的不算：租金比行情低，又有資格限制。"""
    ok = (df[["is_outlier", "is_duplicate", "is_commercial"]] == 0).all(axis=1) & (df["rent"] <= MAX_RENT)
    if "social_housing" in df:
        ok &= df["social_housing"] != CONFIRMED
    return ok & df["kind_conflict"].isna()   # 房型填錯的房源會教壞模型，也無法可靠預測


def save_predictions(df, predicted, bands):
    limits = [rent_range(p, k, bands) for p, k in zip(predicted, df["kind"])]
    with closing(sqlite3.connect(APP_DB, timeout=60)) as db:
        replace_table(db, "predictions", pd.DataFrame({
            "id": df["id"], "predicted_rent": np.round(predicted),
            "rent_low": [r and r[0] for r in limits], "rent_high": [r and r[1] for r in limits]}))


def main():
    with closing(sqlite3.connect(APP_DB)) as db, db:
        everything = pd.read_sql("SELECT * FROM listings", db)
    df = everything[usable(everything)].reset_index(drop=True)
    counts = df["district"].value_counts()
    districts = sorted(counts[counts >= 20].index)
    x, y = make_features(df, districts), df["rent"].to_numpy(float)
    groups, words = same_home(df), count_words(df)
    clue = lambda a, b: add_clue(x, df, y, groups, districts, words, a, b)

    device = xgb_device()
    models = candidates(device)
    a, b = next(GroupShuffleSplit(1, test_size=.2, random_state=SEED).split(x, y, groups))
    report = {"訓練時間": datetime.now().strftime("%Y-%m-%d %H:%M"), "XGBoost裝置": device,
              "訓練筆數": len(a), "測試筆數": len(b), "各區筆數": counts.to_dict(), "交叉驗證": {}, "測試集": {}}
    report["測試集"]["基準（同區同房型每坪中位數）"] = evaluate(y[b], baseline(df.iloc[a], df.iloc[b]))
    train_x, test_x = clue(a, b)
    inside = lambda i, j: add_clue(x.iloc[a], df.iloc[a], y[a], groups.iloc[a], districts, words[a], i, j)
    folds, test_pred = make_folds(x.iloc[a], y[a], groups.iloc[a], inside), {}
    for name, make in models.items():
        report["交叉驗證"][name] = evaluate(y[a], out_of_fold(make, y[a], folds))
        test_pred[name] = np.exp(make().fit(train_x, np.log(y[a])).predict(test_x))
        report["測試集"][name] = evaluate(y[b], test_pred[name])
    best = min(report["交叉驗證"], key=lambda n: report["交叉驗證"][n]["誤差中位數%"])
    report["採用模型"] = best
    affordable = y[b] <= 50_000
    report["採用模型_月租5萬以下"] = evaluate(y[b][affordable], test_pred[best][affordable])
    kinds = df["kind"].iloc[b].to_numpy()
    report["採用模型_各房型"] = {k: evaluate(y[b][kinds == k], test_pred[best][kinds == k])
                             for k in np.unique(kinds) if (kinds == k).sum() >= 10}

    oof = out_of_fold(models[best], y, make_folds(x, y, groups, clue))
    x[COLUMN] = unseen(df, y, groups, districts, words)
    kinds = df["kind"].to_numpy()
    report["全部房源_各由沒看過它的模型預測"] = {"全部": evaluate(y, oof), **{k: evaluate(y[kinds == k], oof[kinds == k]) for k in np.unique(kinds)}}
    report["分級門檻"] = bands = price_bands(df, oof)
    final = models[best]().fit(x, np.log(y))
    if best == "XGBoost":
        final.set_params(device="cpu")   # 交付的電腦不一定有顯示卡
        gain = final.feature_importances_
    elif best == "Random Forest":
        gain = final[-1].feature_importances_
    else:
        gain = np.abs(final[-1].coef_)
    report["重要特徵"] = {x.columns[i]: round(float(gain[i]), 3) for i in np.argsort(gain)[::-1][:12]}

    MODEL_DIR.mkdir(exist_ok=True)
    joblib.dump({"model": final, "name": best, "districts": districts, "bands": bands,
                 "columns": list(x.columns), "max_rent": MAX_RENT, "wording": Wording(districts).fit(df, y, words),
                 "peer_averages": peer_averages(final, x, df)}, MODEL_FILE, compress=3)
    REPORT_FILE.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    save_predictions(df, oof, bands)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
