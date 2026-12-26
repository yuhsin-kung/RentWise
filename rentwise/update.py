"""背景更新一輪：抓新房源 → 清洗 → 補上預估；模型超過 7 天才重新訓練。

    uv run python -m rentwise.update                 # 手動跑一輪（最多約 50 分鐘抓取）
    uv run python -m rentwise.update --minutes 5     # 短一點

`.env` 有 RENTWISE_AUTO_PUBLISH=1 時，更新成功後接著發布到公開網站；沒有就只更新這台電腦。

平常由 Windows 工作排程器每小時執行，見 scripts/install_task.ps1。紀錄在 data/update.log。
"""

import argparse
import os
import sqlite3
import sys
import time
import traceback
from contextlib import closing
from datetime import datetime

import numpy as np
import pandas as pd
from dotenv import dotenv_values

from rentwise import clean, crawl_591, live, predict, store, train
from rentwise.paths import ROOT

LOG_FILE = ROOT / "data" / "update.log"
RETRAIN_DAYS = 7
AUTO = "RENTWISE_AUTO_PUBLISH"          # .env 設成 1，更新完就發布到公開網站


def fill_predictions():
    """替還沒有預估的新房源算價格區間；訓練時算好的（沒看過自己的）預估保留不動。"""
    bundle = predict.load_model(train.MODEL_FILE)
    with closing(sqlite3.connect(train.APP_DB, timeout=60)) as db:
        listings = pd.read_sql("SELECT * FROM listings", db)
        known = pd.read_sql("SELECT id, predicted_rent FROM predictions", db).set_index("id")["predicted_rent"]
    df = listings[train.usable(listings)].reset_index(drop=True)
    predicted = df["id"].map(known)
    new = predicted.isna()
    if new.any():
        predicted[new] = predict.predict_rent(bundle, df[new])
    train.save_predictions(df, predicted.to_numpy(float), bundle["bands"])
    return int(new.sum())


def model_age_days():
    return (time.time() - train.MODEL_FILE.stat().st_mtime) / 86400 if train.MODEL_FILE.exists() else np.inf


def auto_publish():
    return (os.environ.get(AUTO) or dotenv_values(ROOT / ".env").get(AUTO)) == "1"


def run(minutes):
    print(f"\n===== {datetime.now():%Y-%m-%d %H:%M} 開始更新 =====", flush=True)
    crawl_591.main(["--auto", "--minutes", str(minutes)])
    clean.main()
    if model_age_days() > RETRAIN_DAYS:
        train.main()
        print("模型已重新訓練")
    else:
        print(f"補上 {fill_predictions():,} 間新房源的預估")
    print(f"網站顯示 {len(store.ready(train.APP_DB, fresh=True)):,} 間")       # 先整理好，打開網站才不用等
    print(f"===== {datetime.now():%H:%M} 更新完成 =====", flush=True)
    if auto_publish():
        live.publish()


def main():
    p = argparse.ArgumentParser(description="背景更新一輪")
    p.add_argument("--minutes", type=float, default=50, help="抓取最多幾分鐘")
    a = p.parse_args()
    if sys.stdout is None:      # pythonw 沒有視窗，改寫到紀錄檔
        LOG_FILE.parent.mkdir(exist_ok=True)
        fresh = LOG_FILE.exists() and LOG_FILE.stat().st_size > 5_000_000
        sys.stdout = sys.stderr = open(LOG_FILE, "w" if fresh else "a", encoding="utf-8", buffering=1)
    try:
        run(a.minutes)
    except Exception:
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()
