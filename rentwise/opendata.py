"""臺北市開放資料：垃圾車停靠點、住宅租金指數 → data/app.db

    uv run python -m rentwise.opendata            # 下載並匯入
    uv run python -m rentwise.opendata --local    # 不下載，用 data/opendata/ 裡的檔案重新匯入

來源：臺北市資料大平臺（https://data.taipei/），政府資料開放授權條款第 1 版。
只涵蓋臺北市。其他縣市的查詢結果一律是 None（未知），不能說成「沒有」。
"""

import argparse
import sqlite3
from contextlib import closing

import numpy as np
import pandas as pd
import requests

from rentwise.clean import replace_table
from rentwise.paths import APP_DB, OPENDATA_DIR
from rentwise.walk import to_xy

DOWNLOAD = "https://data.taipei/api/frontstage/tpeod/dataset/resource.download?rid="
FILES = {
    "garbage.csv": "a6e90031-7ec4-4089-afb5-361a4efe7202",       # 環保局
    "rent_index.csv": "d7ace928-288e-4a47-9411-1ebf86d3dafb",    # 地政局
}
CITY = "台北市"


def download(folder=OPENDATA_DIR):
    """全部下載成功才覆蓋舊檔，免得網路中斷留下壞檔。"""
    folder.mkdir(parents=True, exist_ok=True)
    fresh = {}
    for name, rid in FILES.items():
        r = requests.get(DOWNLOAD + rid, timeout=60)
        r.raise_for_status()
        head = r.content[:200].decode("utf-8-sig", "replace")
        if not head.startswith(("行政區", "住宅租金指數類別")):
            raise ValueError(f"{name} 的內容和預期不同，保留舊檔")
        fresh[name] = r.content
    for name, content in fresh.items():
        (folder / name).write_bytes(content)


def clock(s):
    """「2130」→「21:30」；過了午夜的「2411」→「00:11」。"""
    s = str(s).strip()
    if len(s) != 4 or not s.isdigit() or int(s[2:]) > 59:
        return None
    return f"{int(s[:2]) % 24:02d}:{s[2:]}"


def clean_garbage(raw):
    number = lambda c: pd.to_numeric(raw[c].str.strip(" ,"), errors="coerce")   # 有些座標多了逗號
    out = pd.DataFrame({
        "district": raw["行政區"], "village": raw["里別"], "route": raw["路線"], "trip": raw["車次"],
        "place": raw["地點"], "arrive": raw["抵達時間"].map(clock), "leave": raw["離開時間"].map(clock),
        "lat": number("緯度"), "lng": number("經度"),
    })
    ok = out["lat"].between(24.9, 25.3) & out["lng"].between(121.4, 121.7) & out["arrive"].notna()
    return out[ok].drop_duplicates().reset_index(drop=True)


def clean_rent_index(raw):
    number = lambda s: pd.to_numeric(s.str.replace(",", ""), errors="coerce")
    price = next(c for c in raw.columns if c.startswith("標準租金單價"))
    out = pd.DataFrame({"kind": raw["住宅租金指數類別"], "season": raw["期別"], "rent_index": number(raw["季指數"]),
                        "change_pct": number(raw["季變動率"]), "price_per_ping": number(raw[price])})
    return out.dropna(subset=["kind", "season", "rent_index"]).reset_index(drop=True)


class Surroundings:
    """查一個位置附近的垃圾車，供房源詳細頁使用。距離是直線距離。"""

    def __init__(self, path=APP_DB):
        with closing(sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)) as db:
            self.stops = pd.read_sql("SELECT * FROM garbage_stops", db)
        self.stop_xy = to_xy(self.stops["lat"], self.stops["lng"])

    @staticmethod
    def known(city, lat, lng):
        return city == CITY and pd.notna(lat) and pd.notna(lng)

    def garbage(self, city, lat, lng, radius=300, limit=3):
        """最近的幾個停靠點，由近到遠。未知回傳 None；範圍內沒有則回傳空清單。"""
        if not self.known(city, lat, lng):
            return None
        away = np.hypot(*(self.stop_xy - to_xy([lat], [lng])[0]).T)
        near = self.stops.assign(meters=away.round().astype(int))[away <= radius].sort_values(["meters", "arrive"])
        return near.head(limit)[["place", "arrive", "leave", "route", "meters"]].to_dict("records")


def main(args=None):
    p = argparse.ArgumentParser(description="匯入臺北市開放資料")
    p.add_argument("--local", action="store_true", help="不下載，使用已有的檔案")
    if not p.parse_args(args).local:
        download(OPENDATA_DIR)
    read = lambda name: pd.read_csv(OPENDATA_DIR / name, dtype=str, encoding="utf-8-sig")
    tables = {"garbage_stops": clean_garbage(read("garbage.csv")), "rent_index": clean_rent_index(read("rent_index.csv"))}
    if any(t.empty for t in tables.values()):
        raise ValueError("有資料表是空的，保留資料庫原本的內容")
    with closing(sqlite3.connect(APP_DB, timeout=60)) as db:
        for name, table in tables.items():
            replace_table(db, name, table)
    print("垃圾車停靠點 {:,}、租金指數 {:,} 季".format(*map(len, tables.values())))


if __name__ == "__main__":
    main()
